"""面板的 Markdown 转 Word / PDF：输出到源文件同目录同名 .docx / .pdf，源文件不修改。

Markdown 按 GitHub 风格解析（表格、任务列表、删除线、代码块），开头的 YAML front matter 不进正文，
单个换行在中文之间不插空格；图片等相对路径按 .md 所在文件夹解析。

- 转 Word：优先 pandoc（找 PATH 和 WinGet 安装目录）生成 .docx，再用 python-docx 把中文字体设为微软雅黑、
  表格加细框线；没有 pandoc 时先转 HTML，再让 Word（COM）另存为 .docx。
- 转 PDF：先转成带排版样式的 HTML（pandoc，没有时用 python-markdown），再交给同目录 html_to_pdf.py
  用本机 Edge 打印（A4）。

用法：
  markdown_convert.py --to docx|pdf --report 结果.txt 文档1.md 文档2.markdown ...
结果文件每行：OK<TAB>源文件<TAB>输出文件  或  FAIL<TAB>源文件<TAB>原因。全部成功退出 0，否则 1。
每个输出先写临时文件，成功后再替换目标。
"""
import argparse
import glob
import html
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

PANDOC_FROM = "gfm+east_asian_line_breaks+yaml_metadata_block"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CJK_FONT = "微软雅黑"

PDF_CSS = """
@page { size: A4; margin: 16mm 15mm 18mm 15mm; }
html { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
body { font-family: "Segoe UI", "Microsoft YaHei UI", "Microsoft YaHei", sans-serif; font-size: 10.5pt;
       line-height: 1.7; color: #1F2329; margin: 0; padding: 0; max-width: none; }
header#title-block-header { margin-bottom: 1.2em; }
h1, h2, h3, h4, h5, h6 { color: #111827; line-height: 1.35; margin: 1.3em 0 0.55em; font-weight: 600;
       page-break-after: avoid; break-after: avoid; }
h1 { font-size: 20pt; padding-bottom: 0.25em; border-bottom: 1px solid #E4E6EB; }
h2 { font-size: 15pt; padding-bottom: 0.2em; border-bottom: 1px solid #ECEEF1; }
h3 { font-size: 12.5pt; } h4 { font-size: 11pt; } h5, h6 { font-size: 10.5pt; color: #6B7280; }
body > :first-child, header + * { margin-top: 0; }
p, ul, ol, blockquote, pre, table { margin: 0 0 0.85em; }
a { color: #2563EB; text-decoration: none; }
strong { font-weight: 600; }
code { font-family: "Cascadia Mono", Consolas, "Microsoft YaHei", monospace; font-size: 0.9em;
       background: #F3F4F6; border-radius: 4px; padding: 0.1em 0.35em; }
pre { background: #F7F8FA; border: 1px solid #E4E6EB; border-radius: 6px; padding: 0.7em 0.9em;
      white-space: pre-wrap; word-wrap: break-word; page-break-inside: avoid; break-inside: avoid; }
pre code { background: none; padding: 0; font-size: 0.88em; }
blockquote { margin-left: 0; padding: 0.2em 1em; color: #4B5563; border-left: 3px solid #D1D5DB; background: #F9FAFB; }
table { border-collapse: collapse; width: auto; max-width: 100%; font-size: 0.95em; }
th, td { border: 1px solid #D1D5DB; padding: 0.35em 0.7em; vertical-align: top; }
th { background: #F3F4F6; font-weight: 600; }
tr { page-break-inside: avoid; break-inside: avoid; }
img { max-width: 100%; }
hr { border: none; border-top: 1px solid #E4E6EB; margin: 1.4em 0; }
ul.task-list, ul.contains-task-list { list-style: none; padding-left: 0.4em; }
ul.task-list li input[type=checkbox], input[type=checkbox] { -webkit-appearance: none; appearance: none; display: inline-block; width: 0.95em; height: 0.95em;
       margin: 0 0.45em 0 0 !important; vertical-align: -0.12em !important; border: 1px solid #9CA3AF; border-radius: 3px; background: #FFFFFF; }
ul.task-list li input[type=checkbox]:checked, input[type=checkbox]:checked { border-color: #3B82F6; background: #3B82F6 url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'><path d='M3.5 8.5l3 3 6-7' fill='none' stroke='white' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'/></svg>") center / 100% no-repeat; }
"""


def output_path(source, ext):
    return os.path.splitext(source)[0] + "." + ext


def temp_path(target):
    root, ext = os.path.splitext(target)
    return f"{root}.tmp-{os.getpid()}{ext}"


def first_line(exc):
    text = str(exc).strip()
    return text.splitlines()[0] if text else type(exc).__name__


def find_pandoc():
    found = shutil.which("pandoc")
    if found:
        return found
    local = os.environ.get("LOCALAPPDATA", "")
    patterns = [
        os.path.join(local, "Microsoft", "WinGet", "Packages", "JohnMacFarlane.Pandoc*", "pandoc-*", "pandoc.exe"),
        os.path.join(local, "Microsoft", "WinGet", "Links", "pandoc.exe"),
        os.path.join(local, "Pandoc", "pandoc.exe"),
        os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Pandoc", "pandoc.exe"),
    ]
    for pattern in patterns:
        matches = sorted(glob.glob(pattern), reverse=True)
        if matches:
            return matches[0]
    return None


def run_pandoc(pandoc, args, cwd):
    proc = subprocess.run([pandoc, *args], cwd=cwd, capture_output=True, timeout=180, creationflags=NO_WINDOW)
    if proc.returncode != 0:
        message = proc.stderr.decode("utf-8", "replace").strip() or f"pandoc 退出代码 {proc.returncode}"
        raise RuntimeError("pandoc：" + message.splitlines()[-1])


def read_markdown(source):
    raw = Path(source).read_bytes()
    for encoding in ("utf-8-sig", "gbk", "utf-16"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def split_front_matter(text):
    match = re.match(r"\A---[ \t]*\r?\n(.*?)\r?\n(?:---|\.\.\.)[ \t]*(?:\r?\n|\Z)", text, re.S)
    if not match:
        return "", text
    title = ""
    title_match = re.search(r"^title:[ \t]*(.+?)[ \t]*$", match.group(1), re.M)
    if title_match:
        title = title_match.group(1).strip("'\"")
    return title, text[match.end():]


def utf8_copy(source, workdir):
    """pandoc 只认 UTF-8：GBK 等编码的文档先转存一份 UTF-8 副本。"""
    raw = Path(source).read_bytes()
    try:
        raw.decode("utf-8")
        return source
    except UnicodeDecodeError:
        copy = os.path.join(workdir, "source.md")
        Path(copy).write_text(read_markdown(source), encoding="utf-8")
        return copy


def markdown_to_html(source, pandoc, workdir):
    """生成完整的 HTML 文件（含排版样式，<base> 指向 .md 所在文件夹），返回路径。"""
    base_uri = Path(os.path.dirname(source)).resolve().as_uri() + "/"
    stem = Path(source).stem
    target = os.path.join(workdir, "page.html")
    if pandoc:
        header = os.path.join(workdir, "header.html")
        Path(header).write_text(f'<base href="{html.escape(base_uri)}">\n<style>{PDF_CSS}</style>\n', encoding="utf-8")
        run_pandoc(pandoc, ["-f", PANDOC_FROM, "-t", "html5", "--standalone", "-V", "document-css=false",
                            "--metadata", f"pagetitle={stem}", "-H", header, "-o", target,
                            utf8_copy(source, workdir)], cwd=os.path.dirname(source))
        return target

    import markdown  # 没有 pandoc 时的退路
    title, body = split_front_matter(read_markdown(source))
    content = markdown.markdown(body, extensions=["extra", "sane_lists", "toc"], output_format="html5")
    title_html = f'<header id="title-block-header"><h1 class="title">{html.escape(title)}</h1></header>\n' if title else ""
    page = (f'<!DOCTYPE html>\n<html lang="zh-CN"><head><meta charset="utf-8"><title>{html.escape(stem)}</title>'
            f'<base href="{html.escape(base_uri)}"><style>{PDF_CSS}</style></head>\n'
            f"<body>\n{title_html}{content}\n</body></html>\n")
    Path(target).write_text(page, encoding="utf-8")
    return target


# ---------------------------------------------------------------- Word

def polish_docx(path):
    """中文字体设为微软雅黑，表格加细框线。python-docx 不可用时保持 pandoc 原样。"""
    try:
        from docx import Document
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
    except ImportError:
        return
    doc = Document(path)
    for style in doc.styles:
        element = getattr(style, "element", None)
        if element is None:
            continue
        rpr = element.get_or_add_rPr()
        fonts = rpr.find(qn("w:rFonts"))
        if fonts is None:
            fonts = OxmlElement("w:rFonts")
            rpr.insert(0, fonts)
        fonts.set(qn("w:eastAsia"), CJK_FONT)
        for attr in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme"):
            fonts.attrib.pop(qn(attr), None)
    for table in doc.tables:
        tbl_pr = table._tbl.tblPr
        borders = tbl_pr.find(qn("w:tblBorders"))
        if borders is None:
            borders = OxmlElement("w:tblBorders")
            tbl_pr.append(borders)
        for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
            node = borders.find(qn(f"w:{edge}"))
            if node is None:
                node = OxmlElement(f"w:{edge}")
                borders.append(node)
            node.set(qn("w:val"), "single")
            node.set(qn("w:sz"), "4")
            node.set(qn("w:space"), "0")
            node.set(qn("w:color"), "BFBFBF")
    doc.save(path)


def docx_with_word(html_path, target):
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    word = None
    doc = None
    try:
        word = win32com.client.DispatchEx("Word.Application")  # 独立实例，不碰正在用的 Word
        word.Visible = False
        word.DisplayAlerts = 0
        doc = word.Documents.Open(html_path, False, True, False)  # ConfirmConversions, ReadOnly, AddToRecentFiles
        doc.SaveAs2(target, 16)  # wdFormatDocumentDefault
        doc.Close(False)
        doc = None
    finally:
        if doc is not None:
            try:
                doc.Close(False)
            except Exception:
                pass
        if word is not None:
            try:
                word.Quit()
            except Exception:
                pass
        pythoncom.CoUninitialize()


def convert_docx(sources, results):
    pandoc = find_pandoc()
    for source in sources:
        target = output_path(source, "docx")
        temp = temp_path(target)
        workdir = tempfile.mkdtemp(prefix="md-convert-")
        try:
            if pandoc:
                run_pandoc(pandoc, ["-f", PANDOC_FROM, "-t", "docx", "--resource-path", os.path.dirname(source),
                                    "-o", temp, utf8_copy(source, workdir)], cwd=os.path.dirname(source))
                polish_docx(temp)
            else:
                docx_with_word(markdown_to_html(source, None, workdir), temp)
            if not os.path.isfile(temp) or os.path.getsize(temp) == 0:
                raise RuntimeError("没有生成 Word 文件。")
            os.replace(temp, target)
            results.append(("OK", source, target))
        except Exception as exc:
            if os.path.exists(temp):
                os.remove(temp)
            results.append(("FAIL", source, first_line(exc)))
        finally:
            shutil.rmtree(workdir, ignore_errors=True)


# ---------------------------------------------------------------- PDF

def convert_pdf(sources, results):
    import html_to_pdf

    pandoc = find_pandoc()
    workroot = tempfile.mkdtemp(prefix="md-convert-")
    try:
        pages = {}   # 临时 HTML → 源文件
        for index, source in enumerate(sources):
            workdir = os.path.join(workroot, str(index))
            os.makedirs(workdir)
            try:
                pages[markdown_to_html(source, pandoc, workdir)] = source
            except Exception as exc:
                results.append(("FAIL", source, first_line(exc)))
        if not pages:
            return
        printed = []
        try:
            import playwright  # noqa: F401
            html_to_pdf.convert_with_playwright(list(pages), printed)
        except ImportError:
            html_to_pdf.convert_with_edge_cli(list(pages), printed)
        for status, page, detail in printed:
            source = pages[page]
            if status != "OK":
                results.append(("FAIL", source, detail))
                continue
            target = output_path(source, "pdf")
            try:
                shutil.move(detail, target)
                results.append(("OK", source, target))
            except Exception as exc:
                results.append(("FAIL", source, first_line(exc)))
    finally:
        shutil.rmtree(workroot, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--to", choices=["docx", "pdf"], required=True)
    parser.add_argument("--report", required=True)
    parser.add_argument("sources", nargs="+")
    args = parser.parse_args()
    sources = [os.path.abspath(source) for source in args.sources]

    results = []
    try:
        (convert_docx if args.to == "docx" else convert_pdf)(sources, results)
    except Exception as exc:
        done = {item[1] for item in results}
        for source in sources:
            if source not in done:
                results.append(("FAIL", source, first_line(exc)))
    order = {source: index for index, source in enumerate(sources)}
    results.sort(key=lambda item: order.get(item[1], len(order)))

    with open(args.report, "w", encoding="utf-8") as handle:
        handle.write("\n".join("\t".join(item) for item in results))
    return 0 if results and all(item[0] == "OK" for item in results) else 1


if __name__ == "__main__":
    sys.exit(main())
