"""PDF 转 CAD 图纸（DWG / DXF）。

只读 PDF 里的矢量内容：线条、曲线、矩形、实心填充和文字，按纸面 1:1 毫米写成 DXF，
再调用 ODA File Converter 转成 DWG（后台无窗口，不连接、不启动任何 CAD）。
扫描件（整页是图片）没有矢量内容，只能报告提示，不做识别描图。

用法：
    python pdf_to_cad.py [--format dwg|dxf] [--report 结果.txt] 文件1.pdf [文件2.pdf ...]

- 输出到 PDF 同目录同名 .dwg（或 .dxf）；先写临时文件再替换，不改源 PDF。
- 多页 PDF 的各页从左到右排在同一张图里，页间留 20 mm。
- 带图层（OCG）的 PDF（例如 AutoCAD 打印时勾选了图层信息）沿用原图层名；否则按“PDF线条 / PDF填充 / PDF文字”分层。
- 黑色转为 CAD 7 号色（白底显示黑、黑底显示白），其他颜色保留真彩色；线宽转为最接近的 CAD 线宽。
- 报告每行：OK<Tab>源文件<Tab>输出文件<Tab>备注  或  FAIL<Tab>源文件<Tab>原因
"""
import argparse
import glob
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PT = 25.4 / 72.0          # 1 pt = 0.3528 mm
PAGE_GAP = 20.0           # 多页之间的间距（mm）
DXF_VERSION = "R2013"
ODA_VERSION = "ACAD2013"  # AutoCAD 2013 及以上、中望 CAD、CAD 快速看图都能打开
LINEWEIGHTS = [0, 5, 9, 13, 15, 18, 20, 25, 30, 35, 40, 50, 53, 60, 70, 80, 90, 100, 106, 120, 140, 158, 200, 211]
TEXT_HEIGHT_RATIO = 0.72  # PDF 字号（全身高）到 CAD 文字高度的折算
BAD_LAYER_CHARS = re.compile(r'[<>/\\":;?*|=`,]')


def find_oda():
    candidates = [os.environ.get("ODA_FILE_CONVERTER")]
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidates.append(os.path.join(local, "Programs", "ODAFileConverter", "ODAFileConverter.exe"))
    for root in (r"C:\Program Files\ODA", r"C:\Program Files (x86)\ODA", r"D:\Program Files\ODA"):
        candidates += sorted(glob.glob(os.path.join(root, "ODAFileConverter*", "ODAFileConverter.exe")), reverse=True)
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return None


# ---------- 几何 ----------

def bezier_points(p0, p1, p2, p3):
    """三次贝塞尔折线化（不含起点），段数按弦长自适应。"""
    chord = math.dist(p0, p1) + math.dist(p1, p2) + math.dist(p2, p3)
    n = max(4, min(48, int(chord / 1.5) + 4))
    pts = []
    for i in range(1, n + 1):
        t = i / n
        u = 1 - t
        a, b, c, d = u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t
        pts.append((a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0],
                    a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1]))
    return pts


class Subpath:
    __slots__ = ("pts", "closed", "beziers")

    def __init__(self, start):
        self.pts = [start]
        self.closed = False
        self.beziers = []  # 原始贝塞尔控制点，用于识别整圆


def split_subpaths(items, tf, close_last):
    """把 PyMuPDF 的 items 拆成若干子路径（已变换到 CAD 毫米坐标）。"""
    subs = []
    cur = None
    tol = 0.01

    def start(p):
        nonlocal cur
        cur = Subpath(p)
        subs.append(cur)

    for item in items:
        kind = item[0]
        if kind == "re" or kind == "qu":
            if kind == "re":
                r = item[1]
                corners = [(r.x0, r.y0), (r.x1, r.y0), (r.x1, r.y1), (r.x0, r.y1)]
            else:
                q = item[1]
                corners = [(q.ul.x, q.ul.y), (q.ur.x, q.ur.y), (q.lr.x, q.lr.y), (q.ll.x, q.ll.y)]
            sp = Subpath(tf(corners[0]))
            sp.pts += [tf(c) for c in corners[1:]]
            sp.closed = True
            subs.append(sp)
            cur = None
            continue
        a = tf((item[1].x, item[1].y))
        if cur is None or cur.closed or math.dist(cur.pts[-1], a) > tol:
            start(a)
        if kind == "l":
            cur.pts.append(tf((item[2].x, item[2].y)))
        elif kind == "c":
            c1, c2, b = tf((item[2].x, item[2].y)), tf((item[3].x, item[3].y)), tf((item[4].x, item[4].y))
            cur.beziers.append((a, c1, c2, b))
            cur.pts += bezier_points(a, c1, c2, b)
    for sp in subs:
        if len(sp.pts) > 2 and math.dist(sp.pts[0], sp.pts[-1]) <= tol:
            sp.pts.pop()
            sp.closed = True
    if close_last and subs:
        subs[-1].closed = True
    return [sp for sp in subs if len(sp.pts) >= 2]


def as_circle(sp):
    """4 段贝塞尔组成、端点和中点都在同一半径上的闭合子路径视为整圆，返回 (圆心, 半径)。"""
    if len(sp.beziers) != 4 or not sp.closed:
        return None
    ends = [bz[0] for bz in sp.beziers]
    cx = sum(p[0] for p in ends) / 4
    cy = sum(p[1] for p in ends) / 4
    # 贝塞尔 t=0.5 处的点
    mids = [((a[0] + 3 * b[0] + 3 * c[0] + d[0]) / 8, (a[1] + 3 * b[1] + 3 * c[1] + d[1]) / 8) for a, b, c, d in sp.beziers]
    probes = ends + mids
    radii = [math.dist((cx, cy), p) for p in probes]
    r = sum(radii) / len(radii)
    if r <= 0 or max(abs(x - r) for x in radii) > max(0.02 * r, 0.01):
        return None
    return (cx, cy), r


# ---------- 样式 ----------

def is_white(rgb):
    return rgb is not None and min(rgb) >= 0.98


def color_attribs(rgb):
    if rgb is None or max(rgb) <= 0.08:
        return {"color": 7}
    from ezdxf import colors
    return {"true_color": colors.rgb2int(tuple(int(round(c * 255)) for c in rgb[:3]))}


def lineweight(width_pt):
    if not width_pt:
        return 0
    target = width_pt * PT * 100
    return min(LINEWEIGHTS, key=lambda v: abs(v - target))


class Styles:
    def __init__(self, doc):
        self.doc = doc
        self.layers = {}
        self.linetypes = {}
        self.text_styles = {}
        self.fonts = {}

    def layer(self, name):
        name = BAD_LAYER_CHARS.sub("_", (name or "").strip())[:200] or "0"
        if name not in self.layers:
            if name not in self.doc.layers:
                self.doc.layers.add(name)
            self.layers[name] = name
        return name

    def linetype(self, dashes):
        """'[3 2] 0' -> 自定义线型名；实线返回 None。"""
        if not dashes:
            return None
        m = re.match(r"\[\s*([^\]]*)\]", dashes)
        if not m or not m.group(1).strip():
            return None
        try:
            values = [float(v) * PT for v in m.group(1).split()]
        except ValueError:
            return None
        if len(values) % 2:
            values *= 2
        values = [max(v, 0.0) for v in values]
        if sum(values) <= 0:
            return None
        key = tuple(round(v, 3) for v in values)
        if key not in self.linetypes:
            name = "PDF_DASH_%d" % (len(self.linetypes) + 1)
            pattern = [sum(key)]
            for i, v in enumerate(key):
                pattern.append(v if i % 2 == 0 else -v)
            self.doc.linetypes.add(name, pattern=pattern, description="PDF dash " + " ".join("%g" % v for v in key))
            self.linetypes[key] = name
        return self.linetypes[key]

    def text_style(self, font_name):
        low = (font_name or "").lower()
        if "fang" in low or "仿宋" in low:
            font = "simfang.ttf"
        elif "hei" in low or "黑" in low:
            font = "simhei.ttf"
        elif "kai" in low or "楷" in low:
            font = "simkai.ttf"
        elif "arial" in low or "helvetica" in low:
            font = "arial.ttf"
        elif "times" in low:
            font = "times.ttf"
        else:
            font = "simsun.ttc"
        if font not in self.text_styles:
            name = "PDF_" + Path(font).stem.upper()
            if name not in self.doc.styles:
                self.doc.styles.add(name, font=font)
            self.text_styles[font] = name
        return self.text_styles[font], font

    def width_factor(self, font, height, text, target):
        """按真实字体测量文字宽度，返回让 CAD 文字与 PDF 等宽的宽度因子（0.4~2.5，测不了返回 1）。"""
        if target <= 0:
            return 1.0
        try:
            from ezdxf.fonts import fonts
            key = (font, round(height, 4))
            if key not in self.fonts:
                self.fonts[key] = fonts.make_font(font, height)
            measured = self.fonts[key].text_width(text)
        except Exception:
            return 1.0
        if measured <= 0:
            return 1.0
        return max(0.4, min(2.5, target / measured))


# ---------- 转换 ----------

def convert_page(page, msp, styles, x_offset, stats):
    try:
        page.remove_rotation()  # 只改内存里的页面：让线条和文字都落在“看到的方向”上
    except Exception:
        pass
    height = page.rect.height

    def tf(p):
        return (x_offset + (p[0] - page.rect.x0) * PT, (height - (p[1] - page.rect.y0)) * PT)

    vector_count = 0
    for path in page.get_drawings():
        kind = path.get("type") or ""
        stroke = path.get("color") if "s" in kind else None
        fill = path.get("fill") if "f" in kind else None
        if fill is not None and is_white(fill):
            fill = None
        if stroke is not None and is_white(stroke):
            stroke = None
        if stroke is None and fill is None:
            continue
        subs = split_subpaths(path["items"], tf, bool(path.get("closePath")))
        if not subs:
            continue
        ocg = path.get("layer") or ""
        if fill is not None:
            rings = [sp for sp in subs if len(sp.pts) >= 3]
            if rings:
                layer = styles.layer(ocg or "PDF填充")
                hatch = msp.add_hatch(dxfattribs={"layer": layer, **color_attribs(fill)})
                hatch.set_solid_fill(**({"color": 7} if "color" in color_attribs(fill) else
                                        {"rgb": tuple(int(round(c * 255)) for c in fill[:3])}))
                for sp in rings:
                    hatch.paths.add_polyline_path(sp.pts, is_closed=True)
                stats["hatch"] += 1
                vector_count += 1
        if stroke is not None:
            layer = styles.layer(ocg or "PDF线条")
            attribs = {"layer": layer, "lineweight": lineweight(path.get("width")), **color_attribs(stroke)}
            lt = styles.linetype(path.get("dashes"))
            if lt:
                attribs["linetype"] = lt
            for sp in subs:
                circle = as_circle(sp)
                if circle:
                    msp.add_circle(circle[0], circle[1], dxfattribs=attribs)
                    stats["circle"] += 1
                elif len(sp.pts) == 2 and not sp.closed:
                    msp.add_line(sp.pts[0], sp.pts[1], dxfattribs=attribs)
                    stats["line"] += 1
                else:
                    msp.add_lwpolyline(sp.pts, close=sp.closed, dxfattribs=attribs)
                    stats["polyline"] += 1
                vector_count += 1

    text_count = 0
    data = page.get_text("dict", flags=0)
    for block in data.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            cos, sin = line.get("dir", (1, 0))
            angle = math.degrees(math.atan2(-sin, cos))
            for span in line.get("spans", []):
                text = span.get("text", "").replace("\r", " ").replace("\n", " ").rstrip()
                if not text.strip():
                    continue
                size = span.get("size") or 0
                if size <= 0:
                    continue
                c = span.get("color", 0)
                rgb = ((c >> 16 & 255) / 255, (c >> 8 & 255) / 255, (c & 255) / 255)
                if is_white(rgb):
                    continue
                ox, oy = span.get("origin", (span["bbox"][0], span["bbox"][3]))
                bx0, by0, bx1, by1 = span["bbox"]
                span_len = (bx1 - bx0) / abs(cos) if abs(cos) >= 0.7 else (by1 - by0) / abs(sin)
                style, font = styles.text_style(span.get("font"))
                h = size * TEXT_HEIGHT_RATIO * PT
                attribs = {
                    "layer": styles.layer("PDF文字"),
                    "height": h,
                    "rotation": angle,
                    "style": style,
                    "width": round(styles.width_factor(font, h, text, span_len * PT), 3),
                    **color_attribs(rgb),
                }
                msp.add_text(text, dxfattribs=attribs).set_placement(tf((ox, oy)))
                text_count += 1
    stats["text"] += text_count
    images = len(page.get_images(full=False))
    return vector_count, text_count, images


def convert(pdf_path, out_path, fmt, oda):
    import fitz
    import ezdxf

    doc = fitz.open(pdf_path)
    if doc.needs_pass:
        raise RuntimeError("PDF 有打开密码，无法读取")
    dxf = ezdxf.new(DXF_VERSION, setup=True)
    dxf.header["$INSUNITS"] = 4      # 毫米
    dxf.header["$MEASUREMENT"] = 1
    dxf.header["$LWDISPLAY"] = 1     # 打开线宽显示
    msp = dxf.modelspace()
    styles = Styles(dxf)
    stats = {"line": 0, "polyline": 0, "circle": 0, "hatch": 0, "text": 0}
    x = 0.0
    scanned_pages = []
    for index, page in enumerate(doc):
        vectors, texts, images = convert_page(page, msp, styles, x, stats)
        if vectors + texts == 0:
            scanned_pages.append(index + 1)
        x += page.rect.width * PT + PAGE_GAP
    pages = doc.page_count
    doc.close()

    total = stats["line"] + stats["polyline"] + stats["circle"] + stats["hatch"] + stats["text"]
    if total == 0:
        raise RuntimeError("PDF 里没有矢量线条或文字（可能是扫描件 / 整页图片），无法转换成 CAD 图形")

    out_path = Path(out_path)
    with tempfile.TemporaryDirectory(prefix="pdf2cad_") as tmp:
        tin = Path(tmp, "in")
        tout = Path(tmp, "out")
        tin.mkdir()
        tout.mkdir()
        dxf_tmp = tin / "drawing.dxf"
        dxf.saveas(dxf_tmp)
        if fmt == "dwg":
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = 0
            result = subprocess.run([oda, str(tin), str(tout), ODA_VERSION, "DWG", "0", "1", "*.DXF"],
                                    startupinfo=si, capture_output=True, timeout=1800,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            produced = tout / "drawing.dwg"
            if not produced.is_file():
                err = "".join(p.read_text(encoding="utf-8", errors="replace") for p in tout.glob("*.err"))
                raise RuntimeError("ODA 转 DWG 失败（返回码 %s）%s" % (result.returncode, ("：" + err.strip()) if err.strip() else ""))
        else:
            produced = dxf_tmp
        part = out_path.with_name(out_path.name + ".part")
        shutil.copyfile(produced, part)
        try:
            os.replace(part, out_path)
        except PermissionError:
            part.unlink(missing_ok=True)
            raise RuntimeError("目标文件被占用（可能正在 CAD 里打开），请关闭后重试：" + str(out_path))
        except BaseException:
            part.unlink(missing_ok=True)
            raise

    note = "%d 页；线 %d、多段线 %d、圆 %d、填充 %d、文字 %d" % (
        pages, stats["line"], stats["polyline"], stats["circle"], stats["hatch"], stats["text"])
    if scanned_pages:
        note += "；第 %s 页没有矢量内容（可能是扫描图片），已跳过" % "、".join(map(str, scanned_pages))
    return note


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass
    ap = argparse.ArgumentParser(description="PDF 转 CAD 图纸（DWG / DXF）")
    ap.add_argument("files", nargs="+")
    ap.add_argument("--format", choices=("dwg", "dxf"), default="dwg")
    ap.add_argument("--report", help="结果报告文件（UTF-8，每行一个 PDF）")
    a = ap.parse_args()

    fmt = a.format
    oda = None
    fallback_note = ""
    if fmt == "dwg":
        oda = find_oda()
        if not oda:
            fmt = "dxf"
            fallback_note = "；本机没有 ODA File Converter，已改为输出 DXF（CAD 可直接打开）"

    lines = []
    for f in a.files:
        src = Path(f).resolve()
        out = src.with_suffix("." + fmt)
        try:
            note = convert(src, out, fmt, oda) + fallback_note
            lines.append("OK\t%s\t%s\t%s" % (src, out, note))
            print("已转换：%s -> %s（%s）" % (src.name, out.name, note))
        except Exception as e:
            msg = str(e).replace("\t", " ").replace("\n", " ") or type(e).__name__
            lines.append("FAIL\t%s\t%s" % (src, msg))
            print("失败：%s：%s" % (src.name, msg), file=sys.stderr)
    if a.report:
        Path(a.report).write_text("\n".join(lines) + "\n", encoding="utf-8")
    sys.exit(0 if all(l.startswith("OK") for l in lines) else 1)


if __name__ == "__main__":
    main()
