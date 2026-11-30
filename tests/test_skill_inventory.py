import csv
import importlib.util
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SPEC = importlib.util.spec_from_file_location("skill_inventory", Path(__file__).parents[1] / "tools/skill_inventory.py")
inventory = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(inventory)


class SkillInventoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.home = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def skill(self, relative, name="sample", description="中文技能说明"):
        root = self.home / relative
        root.mkdir(parents=True, exist_ok=True)
        (root / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {description}\n---\n正文", encoding="utf-8")
        return root

    def config(self, content):
        path = self.home / ".codex/config.toml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def test_host_absence_is_explicit_and_not_enabled(self):
        self.skill(".claude/skills/sample")
        rows = inventory.scan(self.home)
        self.assertEqual(len(rows), 4)
        self.assertEqual(next(r for r in rows if r["host"] == "Claude")["status"], "可发现")
        codex = next(r for r in rows if r["host"] == "Codex")
        self.assertEqual(codex["status"], "未接入")
        self.assertEqual(codex["path"], "")

    def test_codex_last_rule_and_real_path(self):
        root = self.skill(".codex/skills/sample")
        self.config(f"[[skills.config]]\nname = 'sample'\nenabled = true\n[[skills.config]]\npath = '{root / 'SKILL.md'}'\nenabled = false\n")
        self.assertEqual(next(r for r in inventory.scan(self.home) if r["host"] == "Codex")["status"], "已禁用")
        with (self.home / ".codex/config.toml").open("a", encoding="utf-8") as stream:
            stream.write("[[skills.config]]\nname = 'sample'\nenabled = true\n")
        self.assertEqual(next(r for r in inventory.scan(self.home) if r["host"] == "Codex")["status"], "可发现")

    def test_bundled_and_disabled_storage(self):
        self.skill(".codex/skills/.system/system", "system")
        self.skill(".agents/skills/.disabled/retired", "retired")
        self.config("[skills.bundled]\nenabled = false\n")
        rows = [r for r in inventory.scan(self.home) if r["host"] == "Codex"]
        self.assertTrue(all(r["status"] == "已禁用" for r in rows))

    def test_cli_reads_shared_and_compatibility_directories(self):
        self.skill(".gemini/config/skills/shared", "shared")
        self.skill(".gemini/skills/compatibility", "compatibility")
        rows = [r for r in inventory.scan(self.home) if r["host"] == "Antigravity CLI"]
        self.assertEqual({r["name"] for r in rows if r["status"] == "可发现"}, {"shared", "compatibility"})

    def test_antigravity_personal_excludes_are_exact_and_cli_private_is_exempt(self):
        self.skill(".gemini/config/skills/shared", "shared")
        self.skill(".gemini/config/skills/database/migrate", "migrate")
        self.skill(".gemini/config/skills/load-test", "load-test")
        self.skill(".gemini/antigravity-cli/skills/shared", "shared")
        self.skill(".gemini/skills/migrate", "migrate")
        manifest = self.home / ".gemini/config/skills.json"
        manifest.write_text(json.dumps({"exclude": ["shared", "database/migrate", "load-*"]}), encoding="utf-8")
        rows = inventory.scan(self.home)
        shared = [r for r in rows if r["source"] in ("桌面版技能目录", "桌面与命令行共享目录")]
        self.assertEqual({r["status"] for r in shared if r["name"] in ("shared", "migrate")}, {"已禁用"})
        self.assertEqual({r["status"] for r in shared if r["name"] == "load-test"}, {"可发现"})
        private = [r for r in rows if r["host"] == "Antigravity CLI" and r["source"] in ("命令行技能目录", "命令行兼容目录")]
        self.assertEqual({r["status"] for r in private}, {"可发现"})

    def test_invalid_antigravity_manifest_is_uncertain_for_shared_skills(self):
        self.skill(".gemini/config/skills/shared", "shared")
        self.skill(".gemini/antigravity-cli/skills/private", "private")
        manifest = self.home / ".gemini/config/skills.json"
        for content in ("{bad", '{"exclude": "shared"}', '{"exclude": [2]}'):
            with self.subTest(content=content):
                manifest.write_text(content, encoding="utf-8")
                rows = inventory.scan(self.home)
                shared = [r for r in rows if r["name"] == "shared" and r["path"]]
                self.assertEqual({r["status"] for r in shared}, {"待确认"})
                private = next(r for r in rows if r["name"] == "private" and r["path"])
                self.assertEqual(private["status"], "可发现")

    def test_skill_override_does_not_enable_disabled_plugin_or_invalid_skill(self):
        self.skill(".codex/plugins/cache/market/plugin/1.0.0/skills/sample")
        invalid = self.skill(".codex/skills/invalid", "invalid", "")
        self.config("[plugins.'plugin@market']\nenabled = false\n[[skills.config]]\nname = 'sample'\nenabled = true\n[[skills.config]]\nname = 'invalid'\nenabled = false\n[[skills.config]]\nname = 'invalid'\nenabled = true\n")
        rows = [r for r in inventory.scan(self.home) if r["host"] == "Codex"]
        self.assertEqual(next(r for r in rows if r["name"] == "sample")["status"], "已禁用")
        self.assertEqual(next(r for r in rows if r["name"] == "invalid")["status"], "待确认")

    def test_malformed_config_never_claims_enabled(self):
        self.skill(".codex/skills/sample")
        self.config("bad [ =")
        row = next(r for r in inventory.scan(self.home) if r["host"] == "Codex")
        self.assertEqual(row["status"], "待确认")

    def test_metadata_multiline_and_tsv_bom(self):
        self.skill(".claude/skills/sample", description=">-\n  第一行\n  第二行")
        rows = inventory.scan(self.home)
        self.assertEqual(rows[0]["description"], "第一行 第二行")
        report = self.home / "inventory.tsv"
        inventory.write_report(report, rows)
        self.assertTrue(report.read_bytes().startswith(b"\xef\xbb\xbf"))
        with report.open(encoding="utf-8-sig", newline="") as stream:
            self.assertEqual(list(csv.DictReader(stream, delimiter="\t", quoting=csv.QUOTE_NONE)), rows)
        rows[0]["description"] = '含有 "双引号" 的说明'
        inventory.write_report(report, rows)
        raw = report.read_text(encoding="utf-8-sig").splitlines()[1].split("\t")
        self.assertEqual(raw[3], rows[0]["description"])

    def test_cached_but_unregistered_plugin_is_not_installed(self):
        self.skill(".codex/plugins/cache/market/plugin/1.0.0/skills/sample")
        self.assertEqual(inventory.scan(self.home), [])
        self.config("[plugins.'plugin@market']\nenabled = false\n")
        row = next(r for r in inventory.scan(self.home) if r["host"] == "Codex")
        self.assertEqual(row["status"], "已禁用")

    def test_malformed_plugin_manifest_does_not_claim_absence(self):
        self.skill(".codex/skills/sample")
        path = self.home / ".claude/plugins/installed_plugins.json"
        path.parent.mkdir(parents=True)
        path.write_text('{"plugins": []}', encoding="utf-8")
        row = next(r for r in inventory.scan(self.home) if r["host"] == "Claude")
        self.assertEqual(row["status"], "待确认")

    def test_real_directory_deduplication(self):
        root = self.skill(".codex/skills/sample")
        link = self.home / ".agents/skills/sample"
        link.parent.mkdir(parents=True)
        try:
            link.symlink_to(root, target_is_directory=True)
        except OSError:
            if os.name != "nt":
                self.skipTest("当前账户不允许创建符号链接")
            result = subprocess.run(["cmd.exe", "/c", "mklink", "/J", str(link), str(root)], capture_output=True)
            if result.returncode:
                self.skipTest("当前账户不允许创建目录联接")
        rows = [r for r in inventory.scan(self.home) if r["host"] == "Codex"]
        self.assertEqual(len(rows), 1)
        self.config(f"[[skills.config]]\npath = '{root / 'SKILL.md'}'\nenabled = false\n")
        rows = [r for r in inventory.scan(self.home) if r["host"] == "Codex"]
        self.assertEqual(rows[0]["status"], "已禁用")

    def test_broken_directory_link_is_reported(self):
        root = self.skill("source")
        link = self.home / ".claude/skills/sample"
        link.parent.mkdir(parents=True)
        try:
            link.symlink_to(root, target_is_directory=True)
        except OSError:
            if os.name != "nt":
                self.skipTest("当前账户不允许创建符号链接")
            result = subprocess.run(["cmd.exe", "/c", "mklink", "/J", str(link), str(root)], capture_output=True)
            if result.returncode:
                self.skipTest("当前账户不允许创建目录联接")
        (root / "SKILL.md").unlink()
        root.rmdir()
        row = next(r for r in inventory.scan(self.home) if r["host"] == "Claude")
        self.assertEqual(row["status"], "目录失效")


if __name__ == "__main__":
    unittest.main()
