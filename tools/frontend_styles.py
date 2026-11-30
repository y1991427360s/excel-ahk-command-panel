"""只读整理本地风格库，给个人面板生成预览索引与自包含提示词。"""
from __future__ import annotations

import argparse
import hashlib
import re
from pathlib import Path

FIELDS = ("name", "kind", "description", "path", "preview", "prompt", "source_preview")
DEFAULT_ROOT = Path(r"D:\Syncthing\Oracle-Sync\tools\前端风格")


def read_text(path: Path) -> str:
    for encoding in ("utf-8-sig", "gbk", "utf-16"):
        try:
            return path.read_text(encoding=encoding)
        except UnicodeError:
            pass
    raise ValueError(f"无法识别文档编码：{path.name}")


def escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\t", "\\t").replace("\r", "\\r").replace("\n", "\\n")


def description(text: str) -> str:
    match = re.search(r"(?m)^## 一句话\s*\n+([^\n]+)", text)
    if match:
        return match.group(1).replace("**", "").strip()
    for line in text.splitlines():
        if line.strip() and not line.startswith(("#", ">", "|")):
            return line.strip().replace("**", "")
    return "查看说明与参考预览"


def find_preview(folder: Path) -> Path | None:
    preferred = ["设计稿.png", "实现截图-常用软件.png", "预览/menu.png",
                 "Oracle-Sync同步链路图-20261111-1540.png", "前端库全景图.html", "演示项目/index.html"]
    for name in preferred:
        candidate = folder / name
        if candidate.is_file() and not candidate.is_symlink():
            return candidate
    # 只选图像和 HTML，不读取库里的其他文本（尤其是凭据）。
    for candidate in sorted(folder.iterdir(), key=lambda p: p.name):
        if candidate.is_file() and not candidate.is_symlink() and candidate.suffix.lower() in (".png", ".jpg", ".jpeg", ".html"):
            return candidate
    return None


def thumbnail(source: Path | None, cache: Path) -> str:
    if source is None or source.suffix.lower() not in (".png", ".jpg", ".jpeg"):
        return ""
    try:
        from PIL import Image, ImageOps
        stat = source.stat()
        key = hashlib.sha256(f"{source}|{stat.st_mtime_ns}|{stat.st_size}|v1".encode()).hexdigest()[:24]
        target = cache / (key + ".png")
        if not target.exists():
            cache.mkdir(parents=True, exist_ok=True)
            with Image.open(source) as original:
                image = ImageOps.exif_transpose(original).convert("RGBA")
                image.thumbnail((640, 360), Image.Resampling.LANCZOS)
                canvas = Image.new("RGBA", (640, 360), "white")
                canvas.alpha_composite(image, ((640 - image.width) // 2, (360 - image.height) // 2))
                canvas.convert("RGB").save(target, "PNG")
        return str(target)
    except (ImportError, OSError, ValueError):
        return str(source)


def make_prompt(name: str, kind: str, doc: Path, text: str, preview: Path | None) -> str:
    action = ("请根据我随后补充的具体需求，严格按照以下界面风格构建。"
              if kind == "style" else "请根据我随后补充的具体需求，参考以下本地前端资料选择合适的组件与交互。组件参考不代表指定界面风格。")
    return (f"{action}\n风格／资料：{name}\n本地说明：{doc}\n"
            + (f"本地参考预览：{preview}\n" if preview else "")
            + "请先阅读下面的完整规范，并在能访问本机文件时打开参考图或源码。保持现有项目的技术栈，按规范落实配色、字体、间距、布局和交互；不得把参考资料中的示例业务、路径或服务器数据当成我的新需求。\n"
            + "如尚未给出具体任务，请先询问要构建的页面或功能，不要自行编造。\n\n【规范原文】\n" + text.strip())


def scan(root: Path, cache: Path) -> list[dict[str, str]]:
    root = root.resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"风格库目录不存在：{root}")
    rows = []
    for folder in sorted(root.iterdir(), key=lambda p: p.name):
        if not folder.is_dir() or folder.is_symlink():
            continue
        doc = folder / "README.md"
        kind = "style"
        if not doc.is_file() and folder.name == "前端库":
            doc = folder / "00-总览与选型速查.md"
            kind = "reference"
        if not doc.is_file() or doc.is_symlink():
            continue
        text = read_text(doc)
        preview = find_preview(folder)
        rows.append(dict(zip(FIELDS, [folder.name, kind, description(text), str(folder),
                    thumbnail(preview, cache), make_prompt(folder.name, kind, doc, text, preview),
                    str(preview) if preview else ""])))
    rows.sort(key=lambda row: (row["kind"] != "style", row["name"]))
    index = root / "README.md"
    if index.is_file() and not index.is_symlink():
        index_text = read_text(index)
        parts = ["请根据我随后补充的具体需求，从以下本地风格中选择最适合的一种，先说明选择，再按规范构建。不要在同一界面任意混用不同风格；组件库仅作参考。\n"
                 f"风格库：{root}\n索引：{index}\n\n【索引】\n{index_text.strip()}"]
        parts.extend(row["prompt"] for row in rows if row["kind"] == "style")
        rows.append(dict(zip(FIELDS, ["风格库总览", "library", "按任务选择风格，一次复制完整规范", str(root), "",
                                     "\n\n".join(parts), ""])))
    return rows


def write_report(rows: list[dict[str, str]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8-sig", newline="") as stream:
        for row in rows:
            stream.write("\t".join(escape(row[field]) for field in FIELDS) + "\n")
    temporary.replace(path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args()
    try:
        rows = scan(args.root, args.report.parent / "frontend-style-thumbnails")
        write_report(rows, args.report)
    except (OSError, ValueError) as error:
        # 避免失败后继续显示上一次扫描的陈旧报告。
        args.report.unlink(missing_ok=True)
        print(str(error))
        return 1
    print(f"已整理 {len(rows)} 项本地风格与参考资料")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
