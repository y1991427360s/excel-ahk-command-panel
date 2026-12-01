# -*- coding: utf-8 -*-
"""“AI 执行 CAD 指令”使用统计：结构化日志写入、旧文字日志导入、分析与“固定为免 AI”。全离线，不连 CAD、不调 AI。"""
import argparse
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parent.parent / "tools"
sys.path.insert(0, str(TOOLS))
import cad_ai_command as cmd_mod  # noqa: E402
import cad_cmd_library as cmd_lib  # noqa: E402
import cad_cmd_stats as stats  # noqa: E402

PLAN_YELLOW = {"summary": "黄字改白", "scope": "selection", "filter": {"types": ["TEXT", "MTEXT"], "colors": [2]},
               "action": "SET_COLOR", "params": {"color_index": 7}}


class StatsTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.root)})
        self.env.start()
        (self.root / "AutoHotkeyPanel").mkdir()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()


class TestStatsLogWriting(StatsTestBase):
    def test_ai_run_records_tokens_signature_and_plan(self):
        work = self.root / "work"
        work.mkdir()
        (work / "request.txt").write_text("黄色的文字改成白色", encoding="utf-8")
        plan = cmd_mod.validate_and_normalize_plan(dict(PLAN_YELLOW), forced_scope="auto", instruction="黄色的文字改成白色", has_selection=True)
        plan["_meta"] = {"instruction": "黄色的文字改成白色", "provider": "OpenAI 兼容接口 · m", "doc": "a.dwg"}
        t0 = time.time()
        (work / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
        cmd_mod._reset_run_stats()
        cmd_mod._RUN_STATS.update(source="ai", provider="OpenAI 兼容接口 · m")
        cmd_mod._record_ai_usage({"input_tokens": 1500, "output_tokens": 80, "thinking_tokens": 0, "elapsed": 2.0})
        cmd_mod.append_stats_log(argparse.Namespace(work=str(work), action="run"), 0, t0)
        rec = json.loads(cmd_mod.stats_log_path().read_text(encoding="utf-8").strip())
        self.assertEqual(rec["instruction"], "黄色的文字改成白色")
        self.assertEqual(rec["source"], "ai")
        self.assertEqual((rec["ai_calls"], rec["input_tokens"], rec["output_tokens"]), (1, 1500, 80))
        self.assertIn("SET_COLOR", rec["signature"])
        self.assertNotIn("summary", json.loads(rec["signature"]))
        self.assertEqual(rec["plan"]["action"], "SET_COLOR")
        self.assertNotIn("_meta", rec["plan"])

    def test_failed_plan_does_not_store_plan_and_exec_uses_meta(self):
        work = self.root / "work"
        work.mkdir()
        (work / "request.txt").write_text("新指令", encoding="utf-8")
        plan = dict(PLAN_YELLOW, _meta={"instruction": "旧指令", "provider": "本地极速解析（免 AI）"})
        (work / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
        old = time.time() - 100
        os.utime(work / "plan.json", (old, old))
        cmd_mod._reset_run_stats()
        cmd_mod.append_stats_log(argparse.Namespace(work=str(work), action="run"), 1, time.time())
        cmd_mod.append_stats_log(argparse.Namespace(work=str(work), action="exec"), 0, time.time())
        recs = [json.loads(x) for x in cmd_mod.stats_log_path().read_text(encoding="utf-8").splitlines()]
        self.assertNotIn("plan", recs[0])          # 解析失败：旧 plan.json 不能算这次的
        self.assertEqual(recs[1]["instruction"], "旧指令")
        self.assertEqual(recs[1]["source"], "fast")
        self.assertIn("plan", recs[1])


class TestAnalyzeAndFix(StatsTestBase):
    def _records(self):
        plan = cmd_mod.validate_and_normalize_plan(dict(PLAN_YELLOW), forced_scope="auto", instruction="x", has_selection=True)
        sig = cmd_mod.plan_signature(plan)
        clean = {k: v for k, v in plan.items() if not k.startswith("_")}
        return [
            {"time": "2026-11-30 10:00:00", "action": "run", "code": 0, "instruction": "黄色的文字改成白色", "source": "ai",
             "ai_calls": 1, "input_tokens": 1000, "output_tokens": 50, "signature": sig, "plan": clean, "summary": "黄字改白"},
            {"time": "2026-11-30 11:00:00", "action": "run", "code": 0, "instruction": "黄色的文字 改成白色", "source": "ai",
             "ai_calls": 1, "input_tokens": 1000, "output_tokens": 50, "signature": sig, "plan": clean, "summary": "黄字改白"},
            {"time": "2026-11-30 12:00:00", "action": "run", "code": 0, "instruction": "把黄字变白", "source": "ai",
             "ai_calls": 1, "input_tokens": 900, "output_tokens": 40, "signature": sig, "summary": "黄字改白"},
            {"time": "2026-11-30 12:30:00", "action": "run", "code": 0, "instruction": "选中青色的字", "source": "fast"},
            {"time": "2026-11-30 12:40:00", "action": "plan", "code": 1, "instruction": "画个圆", "source": "ai", "ai_calls": 2},
            {"time": "2026-11-30 12:41:00", "action": "plan", "code": 1, "instruction": "画个圆", "source": "ai", "ai_calls": 2},
        ]

    def test_analyze_groups_by_wording_and_suggests(self):
        overview, items, flows = stats.analyze(self._records(), library={"items": []}, favorites=[])
        self.assertEqual(overview["parses"], 6)
        self.assertEqual(overview["by_source"], {"library": 0, "fast": 1, "ai": 5})
        self.assertEqual(overview["input_tokens"], 2900)
        first = items[0]
        self.assertEqual((first["instruction"], first["uses"], first["ai"], first["tokens"]), ("黄色的文字 改成白色", 2, 2, 2100))
        self.assertEqual(first["status"], "可固定")
        self.assertTrue(first["suggest"])
        by = {g["key"]: g for g in items}
        self.assertEqual(by["选中青色的字"]["status"], "本地规则免 AI")
        self.assertEqual(by["画个圆"]["status"], "需先执行成功一次")
        self.assertTrue(by["画个圆"]["suggest"])
        self.assertEqual(len(flows), 1)
        self.assertEqual(len(flows[0]["wordings"]), 2)
        text = stats.format_report(overview, items, flows)
        self.assertIn("建议固定", text)
        self.assertIn("多种说法", text)

    def test_fix_saves_library_and_favorites(self):
        fav = stats.favorites_path()
        fav.write_text("选中青色的字\t选中青色的字\tfill\n", encoding="utf-8")
        done, msgs = stats.fix_instructions(["黄色的文字改成白色", "画个圆"], records=self._records())
        self.assertEqual(done, 1, msgs)
        self.assertTrue(any("还没有执行成功" in m for m in msgs))
        data = cmd_lib.load()
        it = cmd_lib.find(data, "黄色的文字改成白色")
        self.assertIsNotNone(it)
        self.assertEqual(it["plan"]["action"], "SET_COLOR")
        self.assertEqual(it["plan"]["scope"], "auto")
        lines = fav.read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines[-1].split("\t")[1], "黄色的文字 改成白色")
        # 已固定后状态变为“已固定”、不再建议
        _, items, _ = stats.analyze(self._records(), favorites=[])
        self.assertEqual(items[0]["status"], "已固定")
        self.assertFalse(items[0]["suggest"])

    def test_fix_without_favorites_file_does_not_create_it(self):
        done, _ = stats.fix_instructions(["黄色的文字改成白色"], records=self._records())
        self.assertEqual(done, 1)
        self.assertFalse(stats.favorites_path().exists())


class TestImportTextLog(StatsTestBase):
    LOG = """===== 2026-11-30 14:30:10 | run | 退出码 0 =====
指令原文：黄色的文字改成白色
第 1 次 AI 原始返回（Anthropic 兼容接口 · deepseek-flash）：
{
  "summary": "黄字改白",
  "scope": "selection",
  "filter": {"types": ["TEXT", "MTEXT"], "colors": [2]},
  "action": "SET_COLOR",
  "params": {"color_index": 7}
}
解析结果：
指令摘要：黄字改白
结果：
解析完成（Anthropic 兼容接口 · deepseek-flash，用时 1.2 秒）：黄字改白
已执行「修改颜色」：处理 3 个对象。

===== 2026-11-30 14:39:47 | run | 退出码 0 =====
指令原文：选中青色的字
解析结果：
指令摘要：选中青色字
结果：
解析完成（本地极速解析（免 AI），用时 0.0 秒）：选中青色字

===== 2026-11-30 14:40:00 | plan | 退出码 1 =====
指令原文：画个圆
第 1 次 AI 原始返回（X）：
{"action": "NONE"}
第 2 次 AI 原始返回（X）：
{"action": "NONE"}
结果：
暂不支持该指令（X，用时 2 秒）：画个圆
"""

    def test_import_and_fix_from_raw_json(self):
        log = stats.panel_dir() / "cad-ai-command.log"
        log.write_text(self.LOG, encoding="utf-8-sig")
        self.assertEqual(stats.import_text_log(), 3)
        self.assertEqual(stats.import_text_log(), 0)    # 只导入一次
        recs = stats.load_records()
        self.assertEqual([r["source"] for r in recs], ["ai", "fast", "ai"])
        self.assertEqual(recs[2]["ai_calls"], 2)
        self.assertIn("raw_plan", recs[0])
        self.assertNotIn("raw_plan", recs[2])           # 失败的不留
        _, items, _ = stats.analyze(recs, library={"items": []}, favorites=[])
        self.assertEqual({g["key"]: g["status"] for g in items}["黄色的文字改成白色"], "可固定")
        done, msgs = stats.fix_instructions(["黄色的文字改成白色"], records=recs)
        self.assertEqual(done, 1, msgs)
        it = cmd_lib.find(cmd_lib.load(), "黄色的文字改成白色")
        self.assertEqual(it["plan"]["params"]["color_index"], 7)

    def test_unsafe_raw_plan_is_rejected_on_fix(self):
        recs = [{"time": "t", "action": "run", "code": 0, "instruction": "退出", "source": "ai",
                 "raw_plan": json.dumps({"summary": "退出", "scope": "selection", "filter": {}, "action": "RUN_COMMAND",
                                         "params": {"command": "QUIT"}})}]
        done, msgs = stats.fix_instructions(["退出"], records=recs)
        self.assertEqual(done, 0)
        self.assertIn("不符合当前校验规则", msgs[0])


if __name__ == "__main__":
    unittest.main()
