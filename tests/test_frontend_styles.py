"""风格库扫描离线验证；不读取真实凭据、不更改源库。"""
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest import mock

spec = importlib.util.spec_from_file_location("frontend_styles", Path(__file__).resolve().parents[1] / "tools/frontend_styles.py")
styles = importlib.util.module_from_spec(spec)
spec.loader.exec_module(styles)


class FrontendStylesTest(unittest.TestCase):
    def test_discovery_and_sensitive_file_exclusion(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "源库"
            root.mkdir()
            (root / "README.md").write_text("# 风格索引", encoding="utf-8")
            (root / "WebDAV muse.md").write_text("TOP_SECRET", encoding="utf-8")
            for name in ("沉稳灰白风格", "桌宠风格", "气泡星图风格", "柔彩卡片风格"):
                folder = root / name
                folder.mkdir()
                (folder / "README.md").write_text("# " + name + "\n\n## 一句话\n\n**白底和浅灰。**\n\n色值：#E4E6EB\n", encoding="utf-8")
                (folder / "凭据.md").write_text("TOP_SECRET", encoding="utf-8")
            reference = root / "前端库"
            reference.mkdir()
            (reference / "00-总览与选型速查.md").write_text("# 组件库\n\n组件参考。", encoding="utf-8")
            (reference / "前端库全景图.html").write_text("<html></html>", encoding="utf-8")
            original_read = styles.read_text
            reads = []
            def record(path):
                reads.append(path.name)
                return original_read(path)
            with mock.patch.object(styles, "read_text", side_effect=record):
                rows = styles.scan(root, Path(directory) / "缓存")
            self.assertEqual(len(rows), 6)
            self.assertEqual(sum(row["kind"] == "style" for row in rows), 4)
            self.assertNotIn("WebDAV muse.md", reads)
            self.assertNotIn("凭据.md", reads)
            self.assertTrue(all("TOP_SECRET" not in row["prompt"] for row in rows))
            self.assertIn("#E4E6EB", rows[0]["prompt"])
            self.assertIn("README.md", rows[0]["prompt"])
            self.assertIn("不要自行编造", rows[0]["prompt"])
            library = next(row for row in rows if row["kind"] == "library")
            self.assertTrue(all(name in library["prompt"] for name in ("沉稳灰白风格", "桌宠风格", "气泡星图风格", "柔彩卡片风格")))

    def test_report_preserves_multiline_and_tabs(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "report.tsv"
            row = {field: "" for field in styles.FIELDS}
            row.update(name="中文", prompt="路径 C:\\test\n第二行\t制表\r末尾")
            styles.write_report([row], output)
            content = output.read_bytes()
            self.assertTrue(content.startswith(b"\xef\xbb\xbf"))
            line = content.decode("utf-8-sig").splitlines()
            self.assertEqual(len(line), 1)
            self.assertEqual(len(line[0].split("\t")), 7)
            self.assertIn(r"\n第二行\t制表\r末尾", line[0])

    def test_missing_library_is_error(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(FileNotFoundError):
                styles.scan(Path(directory) / "不存在", Path(directory) / "缓存")

    def test_thumbnail_letterbox_preserves_ratio(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("未安装 Pillow")
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.png"
            Image.new("RGB", (100, 200), "red").save(source)
            original = source.read_bytes()
            target = styles.thumbnail(source, Path(directory) / "缓存")
            with Image.open(target) as image:
                self.assertEqual(image.size, (640, 360))
                self.assertEqual(image.getpixel((0, 0)), (255, 255, 255))
                self.assertEqual(image.getpixel((320, 180)), (255, 0, 0))
            self.assertEqual(source.read_bytes(), original)
            self.assertEqual(styles.thumbnail(source, Path(directory) / "缓存"), target)


if __name__ == "__main__":
    unittest.main()
