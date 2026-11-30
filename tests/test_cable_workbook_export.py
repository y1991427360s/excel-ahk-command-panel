"""模板导出回归；真实用户模板仅在本机可用时运行，不随仓库分发。"""
import csv
from decimal import Decimal
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile

SPEC = importlib.util.spec_from_file_location('cable_workbook_export', Path(__file__).parents[1] / 'tools' / 'cable_workbook_export.py')
tool = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(tool)
TEMPLATE = Path(os.environ.get('CABLE_WORKBOOK_TEST_TEMPLATE',
    str(Path(os.environ.get('LOCALAPPDATA', tempfile.gettempdir())) / 'AutoHotkeyPanel' / 'templates' / 'cable-ledger.xlsx')))


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='cable-workbook-test-')
        self.directory = Path(self.temp.name)
        self.input = self.directory / 'input.csv'

    def tearDown(self):
        self.temp.cleanup()

    def write(self, rows):
        with self.input.open('w', encoding='utf-8-sig', newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow(tool.HEADERS)
            writer.writerows(rows)

    def row(self, number=1, spec='ZC-KVVP2-22-4×2.5', length='12.5'):
        return ['公用部分', '1', '控制柜', f'A-{number:03d}', '2', spec, '控制柜', '端子箱', length]

    def test_length_blank_numeric_and_reject_invalid(self):
        self.write([self.row(length='')])
        self.assertIsNone(tool.read_rows(self.input)[0][8])
        for value in ('485+', 'NaN', '-1', 'Infinity'):
            with self.subTest(value=value):
                self.write([self.row(length=value)])
                with self.assertRaises(ValueError):
                    tool.read_rows(self.input)
        self.write([self.row(length='0')])
        self.assertEqual(tool.read_rows(self.input)[0][8], Decimal(0))

    def test_missing_model_and_duplicate(self):
        for spec in ('4×2.5', '4x4', ' 4×2.5 mm² '):
            self.write([self.row(spec=spec)])
            with self.assertRaisesRegex(ValueError, 'A-001'):
                tool.read_rows(self.input)
        self.write([self.row(), self.row()])
        with self.assertRaisesRegex(ValueError, '重复'):
            tool.read_rows(self.input)

    def test_spec_sort_exception(self):
        self.assertEqual(tool.spec_key('ZC-YJV22-3×50+1×25')[1], Decimal(25))
        self.assertEqual(tool.spec_key('ZC-YJV22-3×25+1×16')[1], Decimal(25))

    @unittest.skipUnless(TEMPLATE.exists(), '本机用户模板不可用')
    def test_real_template_small_preserves_untouched_parts(self):
        self.write([self.row(), self.row(2, length='')])
        output = self.directory / 'output.xlsx'
        report = tool.export_workbook(TEMPLATE, self.input, output, project_name='导出回归测试项目')
        self.assertEqual((report['count'], report['missing']), (2, 1))
        with zipfile.ZipFile(TEMPLATE) as original, zipfile.ZipFile(output) as result:
            for name in ('xl/worksheets/sheet1.xml', 'xl/worksheets/sheet2.xml', 'xl/worksheets/_rels/sheet2.xml.rels', 'xl/drawings/drawing1.xml', 'xl/styles.xml', 'xl/media/image1.png', 'xl/media/image2.png', 'xl/media/image3.png'):
                self.assertEqual(original.read(name), result.read(name), name)
            for name in result.namelist():
                self.assertFalse(name.startswith(('xl/pivotCache/', 'xl/pivotTables/')))
                if name.endswith('.xml') or name.endswith('.rels'):
                    ET.fromstring(result.read(name))
            detail = ET.fromstring(result.read('xl/worksheets/sheet4.xml'))
            self.assertEqual(detail.find(tool.tag('dimension')).get('ref'), 'A1:I3')
            self.assertEqual(len(detail.find(tool.tag('sheetData'))), 3)
            self.assertNotIn('TX-01', result.read('xl/worksheets/sheet4.xml').decode())
            summary = ET.fromstring(result.read('xl/worksheets/sheet3.xml'))
            self.assertEqual(summary.find(tool.tag('dimension')).get('ref'), 'A1:D3')
            self.assertEqual(summary.find('.//' + tool.tag('f')).text.count('COUNTIFS'), 1)
            self.assertEqual(summary.find('.//' + tool.tag('c') + "[@r='B3']").get('t'), 'str')
            self.assertIn('电缆清册!$A$1:$I$3', result.read('xl/workbook.xml').decode())

    @unittest.skipUnless(TEMPLATE.exists(), '本机用户模板不可用')
    def test_pagination_merge_boundaries_and_cached_totals(self):
        self.write([self.row(i) for i in range(1, 84)] + [self.row(84, 'ZC-YJV22-2×4', '102')])
        output = self.directory / 'output.xlsx'
        tool.export_workbook(TEMPLATE, self.input, output)
        with zipfile.ZipFile(output) as result:
            detail = ET.fromstring(result.read('xl/worksheets/sheet4.xml'))
            self.assertEqual([int(x.get('id')) for x in detail.find(tool.tag('rowBreaks'))], [41, 81])
            refs = [x.get('ref') for x in detail.find(tool.tag('mergeCells'))]
            self.assertIn('A2:A41', refs)
            self.assertIn('A42:A81', refs)
            self.assertIn('A82:A85', refs)
            for item in refs:
                a, b = [int(''.join(filter(str.isdigit, x))) for x in item.split(':')]
                self.assertEqual((a-2)//40, (b-2)//40)
            summary = ET.fromstring(result.read('xl/worksheets/sheet3.xml'))
            self.assertEqual(summary.find('.//' + tool.tag('c') + "[@r='B3']/" + tool.tag('v')).text, '1040')
            self.assertEqual(summary.find('.//' + tool.tag('c') + "[@r='D3']/" + tool.tag('v')).text, '110')


if __name__ == '__main__':
    unittest.main()
