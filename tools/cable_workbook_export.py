"""按 XLSX 模板导出电缆清册，精确保留封面、签名页及其图片部件。"""
from __future__ import annotations
import argparse
import csv
from decimal import Decimal, InvalidOperation, ROUND_CEILING
from pathlib import Path, PurePosixPath
import re
import sys
import tempfile
import zipfile
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape, quoteattr

NS = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
HEADERS = ['分类','序号','安装单位名称','电缆编号','所用芯数','电缆型号及截面','起点','终点','电缆长度']
ROWS_PER_PAGE = 40

def tag(name):
    return '{' + NS + '}' + name

def read_rows(path):
    with Path(path).open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.reader(stream)
        if next(reader, None) != HEADERS:
            raise ValueError('导出数据表头不正确，应为：' + '、'.join(HEADERS))
        rows, identifiers = [], set()
        for line, fields in enumerate(reader, 2):
            if not any(fields):
                continue
            if len(fields) != 9:
                raise ValueError(f'第 {line} 行应有 9 列。')
            fields = [value.strip() for value in fields]
            if any(any(ord(c) < 32 and c not in chr(9)+chr(10)+chr(13) for c in value) for value in fields):
                raise ValueError(f'第 {line} 行含非法控制字符。')
            for index in (3, 5, 6, 7):
                if not fields[index]:
                    raise ValueError(f'电缆 {fields[3]} 缺少 {HEADERS[index]}。')
            if re.match(r'^[0-9]', fields[5]):
                raise ValueError(f'电缆 {fields[3]} 只有截面，请先设置电缆型号。')
            identity = re.sub(r'\s+', '', fields[3]).upper()
            if identity in identifiers:
                raise ValueError(f'电缆编号重复：{fields[3]}，请先核对以免重复汇总。')
            identifiers.add(identity)
            if fields[8]:
                try:
                    length = Decimal(fields[8])
                except InvalidOperation:
                    raise ValueError(f'第 {line} 行电缆 {fields[3]} 长度必须是米数或留空。') from None
                if not length.is_finite() or length < 0 or length > Decimal('100000000'):
                    raise ValueError(f'第 {line} 行电缆 {fields[3]} 长度超出有效范围。')
                fields[8] = length
            else:
                fields[8] = None
            rows.append(fields)
    if not rows:
        raise ValueError('没有可导出的电缆。')
    if len(rows) > 100000:
        raise ValueError('单次最多导出 100000 条电缆。')
    return rows

def element_text(element, strings):
    if element is None:
        return ''
    if element.get('t') == 's':
        return strings[int(element.findtext(tag('v'), '0'))]
    if element.get('t') == 'inlineStr':
        return ''.join(element.itertext())
    return element.findtext(tag('v'), '')

def styles_for_row(root, number, columns):
    row = root.find(f"{tag('sheetData')}/{tag('row')}[@r='{number}']")
    if row is None:
        raise ValueError('模板缺少所需的数据样式行。')
    styles = {}
    for column in columns:
        cell = row.find(f"{tag('c')}[@r='{column}{number}']")
        styles[column] = cell.get('s', '0') if cell is not None else '0'
    return styles

def cell_xml(ref, value, style, formula=None, cached=None):
    attrs = f'r={quoteattr(ref)} s={quoteattr(style)}'
    if formula is not None:
        cache = '' if cached is None else str(cached)
        kind = ' t="str"' if cached is None else ''
        return f'<c {attrs}{kind}><f>{escape(formula)}</f><v>{cache}</v></c>'
    if value is None or value == '':
        return f'<c {attrs}/>'
    if isinstance(value, (Decimal, int)):
        return f'<c {attrs}><v>{value}</v></c>'
    return f'<c {attrs} t="inlineStr"><is><t xml:space="preserve">{escape(str(value))}</t></is></c>'

def replace_element(xml, name, replacement):
    pattern = rf'<{name}\b[^>]*(?:/>|>.*?</{name}>)'
    xml, count = re.subn(pattern, lambda _: replacement, xml, count=1, flags=re.S)
    if not count and replacement:
        raise ValueError(f'模板缺少 {name} 节点。')
    return xml

def row_xml(number, values, styles, height=15, formulas=None):
    cells = []
    for col, value in zip(styles, values):
        formula, cached = formulas.get(col, (None, None)) if formulas else (None, None)
        cells.append(cell_xml(f'{col}{number}', value, styles[col], formula, cached))
    return f'<row r="{number}" ht="{height}" customHeight="1" spans="1:{len(styles)}">' + ''.join(cells) + '</row>'

def build_detail(xml, rows, project_name=None):
    root = ET.fromstring(xml)
    columns = list('ABCDEFGHI')
    styles = styles_for_row(root, 2, columns)
    styles.update({column: styles['D'] for column in 'ABC'})
    header = styles_for_row(root, 1, columns)
    data, merges = [row_xml(1, HEADERS, header, 30)], []
    for page_start in range(0, len(rows), ROWS_PER_PAGE):
        page_end = min(page_start + ROWS_PER_PAGE, len(rows))
        merged_positions = set()
        for column_index in range(3):
            start = page_start
            while start < page_end:
                end = start + 1
                key = tuple(rows[start][:column_index + 1])
                while end < page_end and tuple(rows[end][:column_index + 1]) == key:
                    end += 1
                if end - start > 1 and rows[start][column_index] != '':
                    column = columns[column_index]
                    merges.append(f'<mergeCell ref="{column}{start + 2}:{column}{end + 1}"/>')
                    merged_positions.update((i, column_index) for i in range(start + 1, end))
                start = end
        for index in range(page_start, page_end):
            values = rows[index].copy()
            for col_index in range(3):
                if (index, col_index) in merged_positions:
                    values[col_index] = None
            for col_index in (1, 4):
                if values[col_index] is not None and str(values[col_index]).isdigit():
                    values[col_index] = int(values[col_index])
            data.append(row_xml(index + 2, values, styles))
    xml = replace_element(xml, 'sheetData', '<sheetData>' + ''.join(data) + '</sheetData>')
    xml = replace_element(xml, 'dimension', f'<dimension ref="A1:I{len(rows) + 1}"/>')
    xml = replace_element(xml, 'autoFilter', f'<autoFilter ref="A1:I{len(rows) + 1}"/>')
    xml = replace_element(xml, 'mergeCells', f'<mergeCells count="{len(merges)}">' + ''.join(merges) + '</mergeCells>' if merges else '')
    xml = replace_element(xml, 'rowBreaks', '')
    breaks = [f'<brk id="{i + 1}" min="0" max="16383" man="1"/>' for i in range(ROWS_PER_PAGE, len(rows), ROWS_PER_PAGE)]
    if breaks:
        xml = xml.replace('</worksheet>', f'<rowBreaks count="{len(breaks)}" manualBreakCount="{len(breaks)}">' + ''.join(breaks) + '</rowBreaks></worksheet>')
    xml = xml.replace('view="pageBreakPreview"', 'view="normal"')
    if project_name:
        header_text = '&L' + project_name.replace('&', '&&') + '&C电缆清册&R施工图  阶段'
        xml = re.sub(r'(<oddHeader>).*?(</oddHeader>)', lambda m: m[1] + escape(header_text) + m[2], xml, flags=re.S)
    return xml

def spec_key(spec):
    match = re.search(r'(\d+)[×xX*](\d+(?:\.\d+)?)(?:\+(\d+)[×xX*](\d+(?:\.\d+)?))?', spec)
    if not match:
        return (1, Decimal(0), 0, spec)
    cores, section = int(match[1]), Decimal(match[2])
    if match[3]:
        cores += int(match[3])
    if re.fullmatch(r'3[×xX*]50\+1[×xX*]25', match[0]):
        section = Decimal(25)
    return (0, section, cores, spec)

def build_summary(xml, rows, strings, round_to, project_name=None):
    root = ET.fromstring(xml)
    old_title = element_text(root.find(f"{tag('sheetData')}/{tag('row')}/{tag('c')}[@r='A1']"), strings)
    title_styles = styles_for_row(root, 1, list('ABCD'))
    header_styles = styles_for_row(root, 2, list('ABCD'))
    styles = styles_for_row(root, 3, list('ABCD'))
    groups = {}
    for row in rows:
        groups.setdefault(row[5], []).append(row[8])
    left = sorted((spec for spec in groups if not re.search(r'(?:^|-)YJV', spec, re.I)), key=spec_key)
    right = sorted((spec for spec in groups if spec not in left), key=spec_key)
    data = [row_xml(1, [project_name or old_title, None, None, None], title_styles, 28.5), row_xml(2, ['电缆型号及截面', '电缆长度(m)'] * 2, header_styles, 17.1)]
    last, count = len(rows) + 1, max(len(left), len(right))
    for index in range(count):
        values, formulas = [None] * 4, {}
        for specs, column, total_column, offset in ((left, 'A', 'B', 0), (right, 'C', 'D', 2)):
            if index >= len(specs):
                continue
            spec = specs[index]
            values[offset] = spec
            key_cell = f'{column}{index + 3}'
            criterion = f'SUBSTITUTE(SUBSTITUTE(SUBSTITUTE({key_cell},"~","~~"),"*","~*"),"?","~?")'
            spec_range, length_range = "'电缆清册'!$F$2:$F$" + str(last), "'电缆清册'!$I$2:$I$" + str(last)
            formula = f'IF(COUNTIFS({spec_range},{criterion},{length_range},"")>0,"",CEILING(SUMIF({spec_range},{criterion},{length_range}),{round_to}))'
            lengths = groups[spec]
            cached = None if any(value is None for value in lengths) else (sum(lengths) / round_to).to_integral_value(rounding=ROUND_CEILING) * round_to
            formulas[total_column] = (formula, cached)
        data.append(row_xml(index + 3, values, styles, 14.25, formulas))
    xml = replace_element(xml, 'sheetData', '<sheetData>' + ''.join(data) + '</sheetData>')
    xml = replace_element(xml, 'dimension', f'<dimension ref="A1:D{count + 2}"/>')
    for name in ('pivotTableParts', 'pivotParts', 'autoFilter', 'rowBreaks'):
        xml = replace_element(xml, name, '')
    return xml, max(20, count + 2), len(groups)

def sheet_paths(workbook, relationships):
    rels = {item.get('Id'): item.get('Target') for item in ET.fromstring(relationships)}
    paths = {}
    for index, sheet in enumerate(ET.fromstring(workbook).find(tag('sheets'))):
        target = rels[sheet.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')]
        path = target.lstrip('/') if target.startswith('/') else str(PurePosixPath('xl') / target)
        paths[sheet.get('name')] = (path, index)
    for name in ('封面及说明', '签名页', '汇总表', '电缆清册'):
        if name not in paths:
            raise ValueError('模板缺少工作表：' + name)
    return paths

def update_defined_names(xml, detail_index, summary_index, last, summary_last):
    def rewrite(match):
        attrs, value = match[1], match[2]
        index = re.search(r'localSheetId="(\d+)"', attrs)
        name = re.search(r'name="([^"]+)"', attrs)
        if not index or not name:
            return match[0]
        if int(index[1]) == detail_index and name[1] in ('_xlnm.Print_Area', '_xlnm._FilterDatabase'):
            value = '电缆清册!$A$1:$I$' + str(last)
        elif int(index[1]) == summary_index and name[1] == '_xlnm.Print_Area':
            value = '汇总表!$A$1:$D$' + str(summary_last)
        return '<definedName' + attrs + '>' + value + '</definedName>'
    xml = re.sub(r'<definedName\b([^>]*)>(.*?)</definedName>', rewrite, xml, flags=re.S)
    xml = replace_element(xml, 'pivotCaches', '')
    return replace_element(xml, 'calcPr', '<calcPr calcId="191029" fullCalcOnLoad="1" forceFullCalc="1"/>')

def export_workbook(template, input_path, output, round_to=Decimal(10), project_name=None):
    template, output = Path(template).resolve(), Path(output).resolve()
    if output in (template, Path(input_path).resolve()):
        raise ValueError('输出路径不能覆盖模板或输入数据。')
    if output.suffix.lower() != '.xlsx':
        raise ValueError('输出文件必须为 .xlsx。')
    if not round_to.is_finite() or round_to <= 0:
        raise ValueError('汇总取整单位必须大于 0。')
    rows = read_rows(input_path)
    with zipfile.ZipFile(template) as source:
        workbook = source.read('xl/workbook.xml').decode('utf-8')
        relationships = source.read('xl/_rels/workbook.xml.rels').decode('utf-8')
        paths = sheet_paths(workbook, relationships)
        strings = []
        if 'xl/sharedStrings.xml' in source.namelist():
            strings = [''.join(item.itertext()) for item in ET.fromstring(source.read('xl/sharedStrings.xml'))]
        detail_path, detail_index = paths['电缆清册']
        summary_path, summary_index = paths['汇总表']
        detail = build_detail(source.read(detail_path).decode('utf-8'), rows, project_name)
        summary, summary_last, groups = build_summary(source.read(summary_path).decode('utf-8'), rows, strings, round_to, project_name)
        workbook = update_defined_names(workbook, detail_index, summary_index, len(rows) + 1, summary_last)
        relationships = re.sub(r'<Relationship\b(?=[^>]*Type="[^"]*/pivotCacheDefinition")[^>]*/>', '', relationships)
        content_types = source.read('[Content_Types].xml').decode('utf-8')
        content_types = re.sub(r'<Override\b(?=[^>]*PartName="/xl/pivot(?:Cache|Tables)/)[^>]*/>', '', content_types)
        patches = {detail_path: detail, summary_path: summary, 'xl/workbook.xml': workbook, 'xl/_rels/workbook.xml.rels': relationships, '[Content_Types].xml': content_types}
        # Keep indices used by untouched sheets, but remove orphaned original cable data.
        # Existing cover/signature XML therefore remains byte-for-byte unchanged.
        if 'xl/sharedStrings.xml' in source.namelist():
            used_strings = set()
            for name in source.namelist():
                if name.startswith('xl/worksheets/') and name.endswith('.xml') and name not in (detail_path, summary_path):
                    for cell in ET.fromstring(source.read(name)).iter(tag('c')):
                        if cell.get('t') == 's':
                            used_strings.add(int(cell.findtext(tag('v'), '0')))
            shared = source.read('xl/sharedStrings.xml').decode('utf-8')
            string_index = -1
            def clean_string(match):
                nonlocal string_index
                string_index += 1
                return match[0] if string_index in used_strings else '<si><t></t></si>'
            patches['xl/sharedStrings.xml'] = re.sub(r'<si\b[^>]*(?:/>|>.*?</si>)', clean_string, shared, flags=re.S)
        removed = {name for name in source.namelist() if name.startswith(('xl/pivotCache/', 'xl/pivotTables/'))}
        summary_rel = str(PurePosixPath(summary_path).parent / '_rels' / (PurePosixPath(summary_path).name + '.rels'))
        if summary_rel in source.namelist():
            rel_xml = source.read(summary_rel).decode('utf-8')
            patches[summary_rel] = re.sub(r'<Relationship\b(?=[^>]*Type="[^"]*/pivotTable")[^>]*/>', '', rel_xml)
        for xml in patches.values():
            ET.fromstring(xml)
        output.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(prefix='.cable-', suffix='.xlsx', dir=output.parent, delete=False) as stream:
                temporary = Path(stream.name)
            with zipfile.ZipFile(temporary, 'w', zipfile.ZIP_DEFLATED) as target:
                for info in source.infolist():
                    if info.filename in removed:
                        continue
                    payload = patches.get(info.filename)
                    target.writestr(info, payload.encode('utf-8') if payload is not None else source.read(info.filename))
            with zipfile.ZipFile(temporary) as check:
                if check.testzip() is not None:
                    raise ValueError('输出工作簿完整性校验失败。')
            temporary.replace(output)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    return {'output':str(output),'count':len(rows),'missing':sum(row[8] is None for row in rows),'groups':groups}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--template', required=True)
    parser.add_argument('--input', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--report', required=True)
    parser.add_argument('--round-to', type=Decimal, default=Decimal(10))
    parser.add_argument('--project-name')
    args = parser.parse_args()
    try:
        result = export_workbook(args.template, args.input, args.output, args.round_to, args.project_name)
        text = f"OK\t{result['output']}\t{result['count']}\t{result['missing']}\n"
        exit_code = 0
    except Exception as error:
        text = 'ERROR\t' + str(error).replace('\t',' ').replace('\r',' ').replace('\n',' ') + '\n'
        exit_code = 1
    report = Path(args.report)
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(text, encoding='utf-8-sig')
    if sys.stdout is not None:
        print(text, end='')
    return exit_code

if __name__ == '__main__':
    raise SystemExit(main())
