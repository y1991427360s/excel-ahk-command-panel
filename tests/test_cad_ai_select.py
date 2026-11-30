# -*- coding: utf-8 -*-
"""cad_ai_select.py 离线单元测试：校验 LISP 括号平衡、字符转义往返、随机 token 防串台、待写回收、句柄合并与部分撤销保留，不连接 CAD。"""
import argparse
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TESTS_DIR = Path(__file__).resolve().parent
TOOLS_DIR = TESTS_DIR.parent / "tools"
sys.path.insert(0, str(TOOLS_DIR))
sys.path.insert(0, str(TESTS_DIR))

import cad_ai_select as sel_mod  # noqa: E402
from test_cad_ai_command import assert_lisp_parens_balanced, lisp_parse  # noqa: E402


class TestCadAiSelectLisp(unittest.TestCase):
    def test_build_read_lisp_balanced_with_token(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "read_out.txt"
            for allow_pick in (False, True):
                code = sel_mod.build_read_lisp(out, allow_pick=allow_pick, token="abc12345")
                assert_lisp_parens_balanced(code)
                self.assertIn("_aisel:read", code)
                self.assertIn("abc12345", code)

    def test_build_apply_and_undo_lisp_balanced_truecolor(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "apply_out.txt"
            rows = [
                ("1A", "A412", "1UIA-A412"),
                ("1B", '带"引号"与\\P换行\tTab\r\n×²Φ{\\fSimSun|b0;中文}', '新文字\\P第二行×²Φ'),
            ]
            code = sel_mod.build_apply_lisp(rows, 2, out, token="tokapply")
            assert_lisp_parens_balanced(code)
            self.assertIn("vla-StartUndoMark", code)
            self.assertIn("vla-EndUndoMark", code)
            self.assertIn("(assoc 420 _ed)", code)
            self.assertIn("tokapply", code)

            undo_code = sel_mod.build_undo_lisp(
                [["1A", "A412", "1UIA-A412", 4, 16711680]],
                Path(td) / "undo_out.txt",
                token="tokundo",
            )
            assert_lisp_parens_balanced(undo_code)
            self.assertIn("_aisel:restore-color", undo_code)
            self.assertIn("16711680", undo_code)
            self.assertIn("tokundo", undo_code)

    def test_lisp_str_and_esc_unesc_roundtrip(self):
        samples = [
            "35kV IA段1#集电线路柜",
            r"第一行\P第二行",
            r"{\fSimSun|b0;带格式\C1;中文}",
            '含"双引号"与\\反斜杠\\结尾\\',
            "含\t制表符\r\n回车换行",
            "符号×²Φ℃±Ω",
        ]
        for s in samples:
            # 1) lisp_str 生成合法 LISP 字符串字面量，经 lisp_parse 还原后与原串一致
            lit = sel_mod.lisp_str(s)
            parsed = lisp_parse(lit)[0]
            # lisp_parse 未展开 \t/\r，仅校验 unesc/esc 往返与 lisp_str 的引号/反斜杠配平
            assert_lisp_parens_balanced(f"(setq _x {lit})")
            # 2) esc -> unesc 逐字往返
            self.assertEqual(sel_mod.unesc(sel_mod.esc(s)), s)
            if "\t" not in s and "\r" not in s:
                self.assertEqual(parsed, s)

    def test_run_lisp_ignores_stale_token(self):
        with tempfile.TemporaryDirectory() as td:
            lsp = Path(td) / "x.lsp"
            out = Path(td) / "out.txt"
            lsp.write_text("(princ)", encoding="utf-8")

            class FakeDoc:
                def SendCommand(self, cmd):
                    # 模拟上一次迟到写出的旧 token 文件，随后才不写新 token
                    out.write_text("OK\tH1\t7\t-1\nEND|OK|OLDTOKEN\n", encoding="utf-8")

            with self.assertRaises(TimeoutError):
                sel_mod.run_lisp_in_cad(FakeDoc(), lsp, out, token="NEWTOKEN", timeout=0.08)

    def test_parse_read_output(self):
        lines = [
            "ITEM\t1A\tTEXT\t文字\t\t10.500\t20.250\tA412",
            "ITEM\t1B\tMTEXT\t0\t\t12.000\t20.250\t第一行\\n第二行",
            "ITEM\t1C\tATTRIB\t块层\tTAG1\t15.000\t18.000\t101",
            "OTHER\t块（读取其属性）",
            "OTHER\tLINE",
            "END|4|tok123",
        ]
        status, total, items, others = sel_mod.parse_read_output(lines)
        self.assertEqual(status, "OK")
        self.assertEqual(total, 4)
        self.assertEqual(len(items), 3)
        self.assertEqual(items[0]["type"], "单行文字")
        self.assertEqual(items[1]["type"], "多行文字")
        self.assertEqual(items[1]["text"], "第一行\n第二行")
        self.assertEqual(items[2]["type"], "块属性")
        self.assertEqual(items[2]["tag"], "TAG1")
        self.assertEqual(others["LINE"], 1)

    def test_apply_merge_two_batches_and_partial_undo_retention(self):
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            sel = {
                "app": "zwcad",
                "doc": "C:\\test.dwg",
                "count": 2,
                "items": [
                    {"id": 1, "h": "H1", "type": "单行文字", "layer": "0", "tag": "", "x": 0, "y": 10, "text": "ORIG1"},
                    {"id": 2, "h": "H2", "type": "单行文字", "layer": "0", "tag": "", "x": 0, "y": 5, "text": "ORIG2"},
                ],
                "others": {},
            }
            (work / "selection.json").write_text(json.dumps(sel, ensure_ascii=False), encoding="utf-8")
            args = argparse.Namespace(work=str(work), mark_color=2)

            # 第一批写入：H1 ORIG1 -> MID1 (原真彩色 16711680), H2 ORIG2 -> NEW2 (原 ACI 4)
            (work / "apply.tsv").write_text("H1\tORIG1\tMID1\nH2\tORIG2\tNEW2\n", encoding="utf-8")
            rep1 = sel_mod.Report(work / "r1.txt")
            with mock.patch.object(sel_mod, "open_doc", return_value=object()), \
                 mock.patch.object(sel_mod, "run_lisp_in_cad", return_value=["OK\tH1\t7\t16711680", "OK\tH2\t4\t-1", "END|OK|t1"]):
                self.assertEqual(sel_mod.cmd_apply(args, rep1), 0)

            # 第二批再次写入同一句柄 H1：MID1 -> FINAL1，应保留最早原文 ORIG1 与最早真彩色 16711680
            (work / "apply.tsv").write_text("H1\tMID1\tFINAL1\n", encoding="utf-8")
            rep2 = sel_mod.Report(work / "r2.txt")
            with mock.patch.object(sel_mod, "open_doc", return_value=object()), \
                 mock.patch.object(sel_mod, "run_lisp_in_cad", return_value=["OK\tH1\t2\t-1", "END|OK|t2"]):
                self.assertEqual(sel_mod.cmd_apply(args, rep2), 0)

            records = sel_mod.load_applied_records(work)
            self.assertEqual(records, [
                ["H1", "ORIG1", "FINAL1", 7, 16711680],
                ["H2", "ORIG2", "NEW2", 4, -1],
            ])

            # 写入 0 处时保留旧 applied.json 并明确提示
            (work / "apply.tsv").write_text("H2\tWRONG\tX\n", encoding="utf-8")
            rep0 = sel_mod.Report(work / "r0.txt")
            with mock.patch.object(sel_mod, "open_doc", return_value=object()), \
                 mock.patch.object(sel_mod, "run_lisp_in_cad", return_value=["SKIP\tH2\tchanged\tNEW2", "END|OK|t3"]):
                self.assertEqual(sel_mod.cmd_apply(args, rep0), 1)
            self.assertTrue(any("仍对应上一批" in ln for ln in rep0.lines))
            self.assertEqual(len(sel_mod.load_applied_records(work)), 2)

            # 撤销时 H1 成功、H2 因图层锁定失败 -> H1 移除，H2 保留在 applied.json 中供解锁后重试
            rep_u1 = sel_mod.Report(work / "u1.txt")
            with mock.patch.object(sel_mod, "open_doc", return_value=object()), \
                 mock.patch.object(sel_mod, "run_lisp_in_cad", return_value=["OK\tH1", "SKIP\tH2\tlocked\t图层锁定", "END|OK|u1"]):
                self.assertEqual(sel_mod.cmd_undo(args, rep_u1), 1)
            self.assertEqual(sel_mod.load_applied_records(work), [["H2", "ORIG2", "NEW2", 4, -1]])

            # 解锁后再次撤销 H2 成功 -> applied.json 自动删除
            rep_u2 = sel_mod.Report(work / "u2.txt")
            with mock.patch.object(sel_mod, "open_doc", return_value=object()), \
                 mock.patch.object(sel_mod, "run_lisp_in_cad", return_value=["OK\tH2", "END|OK|u2"]):
                self.assertEqual(sel_mod.cmd_undo(args, rep_u2), 0)
            self.assertFalse((work / "applied.json").exists())

    def test_reconcile_pending_after_timeout_or_stop(self):
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            sel = {
                "app": "zwcad",
                "doc": "C:\\test.dwg",
                "count": 1,
                "items": [{"id": 1, "h": "H9", "type": "单行文字", "layer": "0", "tag": "", "x": 0, "y": 0, "text": "OLD9"}],
                "others": {},
            }
            (work / "selection.json").write_text(json.dumps(sel, ensure_ascii=False), encoding="utf-8")
            out_p = work / "apply_out.txt"
            # 模拟上次超时/停止后 CAD 迟到写完了文件
            (work / "applied.pending.json").write_text(
                json.dumps({"token": "pendtok1", "out": str(out_p), "rows": [["H9", "OLD9", "NEW9"]]}, ensure_ascii=False),
                encoding="utf-8",
            )
            out_p.write_text("OK\tH9\t3\t-1\nEND|OK|pendtok1\n", encoding="utf-8")

            args = argparse.Namespace(work=str(work), mark_color=0)
            rep = sel_mod.Report(work / "ru.txt")
            with mock.patch.object(sel_mod, "open_doc", return_value=object()), \
                 mock.patch.object(sel_mod, "run_lisp_in_cad", return_value=["OK\tH9", "END|OK|utok"]):
                self.assertEqual(sel_mod.cmd_undo(args, rep), 0)
            self.assertFalse((work / "applied.pending.json").exists())
            self.assertFalse((work / "applied.json").exists())
            self.assertTrue(any("自动回收" in ln for ln in rep.lines))

    def test_parse_read_geoms_and_text_props(self):
        lines = [
            "ITEM\tHT1\tTEXT\t0\t\t10.5\t20.0\tA411\t2\t3.5\t90.0",
            "GEOM\tHG1\tLINE\t0\t7\t0.0,0.0,100.0,0.0",
            "GEOM\tHG2\tLWPOLYLINE\tWIRE\t3\t0;0,0;50,0;50,20",
            "GEOM\tHG3\tCIRCLE\t0\t1\t10.0,20.0,2.5",
            "END|4",
        ]
        status, total, items, others = sel_mod.parse_read_output(lines)
        self.assertEqual(status, "OK")
        self.assertEqual(total, 4)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["color"], 2)
        self.assertEqual(items[0]["height"], 3.5)
        self.assertEqual(items[0]["rot"], 90.0)

        geoms = sel_mod.parse_read_geoms(lines)
        self.assertEqual(len(geoms), 3)
        self.assertEqual(geoms[0]["type"], "直线")
        self.assertEqual(geoms[0]["coords"], {"x1": 0.0, "y1": 0.0, "x2": 100.0, "y2": 0.0})
        self.assertEqual(geoms[1]["type"], "多段线")
        self.assertFalse(geoms[1]["coords"]["closed"])
        self.assertEqual(len(geoms[1]["coords"]["pts"]), 3)
        self.assertEqual(geoms[2]["type"], "圆")
        self.assertEqual(geoms[2]["coords"]["r"], 2.5)

    def test_ledger_context_injects_notes_bus_and_cabinets(self):
        class DummyKit:
            LABEL_RE = r"^=?\d+n-"
            LOOP_RE = r"^[A-Z]\d+"
            CAB_TEXT_RE = r"(?:柜|屏)"
            CAB_IGNORE_RE = r"^$"
            CAB_LEAD_RE = r"^去"
            LAST_BUS = [{"section": "I母", "volt_no": "610", "transfer_cab": "I段电压并列柜", "bus_cab": "I母线保护柜"}]
            LAST_CABINETS = [{"panel": "101", "name": "I段母线保护柜"}]

            @staticmethod
            def get_text(it):
                return it["text"]

            @staticmethod
            def match_loops(items, lr, br):
                return []

            class CabinetBook:
                def __init__(self, cab_list, L):
                    self.cab_list = cab_list

                def match(self, txt):
                    if txt == "未知保护柜":
                        return (None, ["I段母线保护柜"])
                    return ("精确", txt)

        class DummyLedger:
            codes = {}

            @staticmethod
            def find_device(name):
                return ""

            @staticmethod
            def prefix(dv):
                return ""

        class DummyItem:
            def __init__(self, rec):
                self.rec = rec
                self._rec = rec

            def __getitem__(self, k):
                return self.rec[k]

        with tempfile.TemporaryDirectory() as td:
            pdir = Path(td)
            (pdir / "项目信息.md").write_text("重要约定：II段电压转接柜在 102 屏", encoding="utf-8")
            sel = {
                "items": [
                    {"id": 1, "h": "H1", "type": "单行文字", "layer": "0", "tag": "", "x": 0, "y": 0, "text": "未知保护柜"},
                ]
            }
            with mock.patch.object(sel_mod, "text_items", return_value=[DummyItem(sel["items"][0])]):
                ctx = sel_mod.ledger_context(DummyKit, DummyLedger, sel, func="PMU", project_dir=str(pdir))
            self.assertIn("项目工程备注", ctx)
            self.assertIn("II段电压转接柜在 102 屏", ctx)
            self.assertIn("母线段配置表", ctx)
            self.assertIn("I段电压并列柜", ctx)
            self.assertIn("屏柜清册核对", ctx)
            self.assertIn("未知保护柜", ctx)

    def test_expand_ops_moves_clones_deletes_and_lisp_balance(self):
        sel = {
            "app": "zwcad",
            "doc": "C:\\test.dwg",
            "items": [
                {"id": 1, "h": "HT1", "type": "单行文字", "layer": "TEXT", "tag": "", "x": 10.0, "y": 20.0, "text": "IIA1U-A442"},
                {"id": 2, "h": "HT2", "type": "多行文字", "layer": "TEXT", "tag": "", "x": 30.0, "y": 20.0, "text": "多余"},
            ],
            "geoms": [
                {"gid": "G1", "h": "HG1", "type": "直线", "raw_type": "LINE", "layer": "WIRE", "color": 7, "coords": {"x1": 0.0, "y1": 0.0, "x2": 100.0, "y2": 0.0}},
                {"gid": "G2", "h": "HG2", "type": "圆", "raw_type": "CIRCLE", "layer": "WIRE", "color": 1, "coords": {"cx": 5.0, "cy": 5.0, "r": 2.0}},
            ],
        }
        plan = {
            "edits": [{"id": 1, "text": "IIA1U-A452"}],
            "moves": [{"ids": [1], "geom_ids": ["G1"], "dx": 15.0, "dy": -5.0}],
            "clones": [
                {
                    "text_ids": [1],
                    "geom_ids": ["G1"],
                    "dx": 0.0,
                    "dy": -10.0,
                    "text_overrides": {"1": "IIA1U-B452"},
                    "geom_overrides": {"G1": {"x1": 0.0, "y1": -10.0, "x2": 120.0, "y2": -10.0}},
                    "desc": "复制一行并改 B 相",
                }
            ],
            "deletes": [{"ids": [2], "geom_ids": ["G2"]}],
        }
        ops, problems, hints = sel_mod.expand_ops(sel, plan)
        self.assertEqual(problems, [])
        kinds = [o["kind"] for o in ops]
        self.assertEqual(kinds, ["edit", "move", "move", "clone", "delete", "delete"])

        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            (work / "selection.json").write_text(json.dumps(sel, ensure_ascii=False), encoding="utf-8")
            sel_mod.write_plan(work, ops)
            plan_lines = (work / "plan.tsv").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(plan_lines), 6)

            # LISP 括号平衡（混合 apply & 混合 undo）
            out = work / "ops_apply.txt"
            apply_lsp = sel_mod._build_ops_apply_lisp(ops, 2, out, token="tokops")
            assert_lisp_parens_balanced(apply_lsp)
            self.assertIn("vla-Move", apply_lsp)
            self.assertIn("vla-Copy", apply_lsp)
            self.assertIn("vla-Delete", apply_lsp)

            undo_records = [
                {"kind": "edit", "h": "HT1", "old": "IIA1U-A442", "new": "IIA1U-A452", "color": 7, "tc": -1},
                {"kind": "move", "h": "HT1", "dx": 15.0, "dy": -5.0},
                {"kind": "clone", "key": "CLONE:1", "new_handles": ["NEW1", "NEW2"]},
                {"kind": "delete", "h": "HT2", "old": "多余", "type": "多行文字", "layer": "TEXT", "x": 30.0, "y": 20.0, "color": 256, "height": 2.5, "rot": 0.0},
            ]
            undo_lsp = sel_mod._build_ops_undo_lisp(undo_records, work / "ops_undo.txt", token="tokund")
            assert_lisp_parens_balanced(undo_lsp)

            # 无效编号应进入 problems 而被拒绝
            bad_ops, bad_probs, _ = sel_mod.expand_ops(sel, {"moves": [{"ids": [999], "dx": 10, "dy": 0}], "clones": [{"geom_ids": ["G2"], "dx": 0, "dy": 5, "geom_overrides": {"G2": {"x1": 0, "y1": 0, "x2": 1, "y2": 1}}}]})
            self.assertTrue(any("999" in p for p in bad_probs))
            self.assertTrue(any("暂只支持直线" in p for p in bad_probs))

    def test_ops_apply_and_undo_mock_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            sel = {
                "app": "zwcad",
                "doc": "C:\\test.dwg",
                "items": [{"id": 1, "h": "H1", "type": "单行文字", "layer": "0", "tag": "", "x": 0.0, "y": 0.0, "text": "OLD", "color": 7, "height": 2.5, "rot": 0.0}],
                "geoms": [{"gid": "G1", "h": "G1H", "type": "直线", "raw_type": "LINE", "layer": "0", "color": 7, "coords": {"x1": 0.0, "y1": 0.0, "x2": 10.0, "y2": 0.0}}],
            }
            (work / "selection.json").write_text(json.dumps(sel, ensure_ascii=False), encoding="utf-8")
            ops, probs, _ = sel_mod.expand_ops(sel, {
                "moves": [{"ids": [1], "dx": 5.0, "dy": 0.0}],
                "clones": [{"text_ids": [1], "dx": 0.0, "dy": -5.0, "text_overrides": {"1": "NEW_COPY"}}],
                "deletes": [{"geom_ids": ["G1"]}],
            })
            self.assertEqual(probs, [])
            sel_mod.write_plan(work, ops)
            # plan.tsv 第 1、4、5 列 + 第 6、7 列 转为 apply.tsv 格式 (5 列)
            apply_lines = []
            for ln in (work / "plan.tsv").read_text(encoding="utf-8").splitlines():
                cols = ln.split("\t")
                apply_lines.append("\t".join([cols[0], cols[3], cols[4], cols[5], cols[6]]))
            (work / "apply.tsv").write_text("\n".join(apply_lines) + "\n", encoding="utf-8")

            args = argparse.Namespace(work=str(work), mark_color=2)
            rep = sel_mod.Report(work / "r.txt")
            with mock.patch.object(sel_mod, "open_doc", return_value=object()), \
                 mock.patch.object(sel_mod, "run_lisp_in_cad", return_value=[
                     "OKMOVE\tH1\t5.0\t0.0\t7\t-1",
                     "OKCLONE\tCLONE:1\tHNEW1",
                     "OKDEL\tG1H",
                     "END|OK|t1",
                 ]):
                self.assertEqual(sel_mod.cmd_apply(args, rep), 0)

            records = sel_mod.load_applied_records(work)
            self.assertEqual(len(records), 3)
            self.assertEqual(records[0]["kind"], "move")
            self.assertEqual(records[1]["kind"], "clone")
            self.assertEqual(records[1]["handles"], ["HNEW1"])
            self.assertEqual(records[2]["kind"], "delete")

            rep_u = sel_mod.Report(work / "ru.txt")
            with mock.patch.object(sel_mod, "open_doc", return_value=object()), \
                 mock.patch.object(sel_mod, "run_lisp_in_cad", return_value=[
                     f"OK\t{records[0]['uid']}\tmove",
                     f"OK\t{records[1]['uid']}\tclone",
                     f"OK\t{records[2]['uid']}\tdelete",
                     "END|OK|u1",
                 ]):
                self.assertEqual(sel_mod.cmd_undo(args, rep_u), 0)
            self.assertFalse((work / "applied.json").exists())

    def test_dual_config_isolation(self):
        import cad_ai_text as txt_mod

        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / "cad-ai-config.ini"
            cfg.write_text(
                "[general]\nprovider = anthropic\nformat = anthropic\n"
                "[anthropic]\nbase_url = https://api.deepseek.com/anthropic\nmodel = deepseek-chat\n"
                "[cad_select]\nengine = antigravity\n"
                "[cad_text]\nengine = antigravity\n"
                "[antigravity]\nmodel = gemini-4-hydrogen-medium\n",
                encoding="utf-16",
            )
            # AI 执行 CAD 指令（传 None）仍读取 DeepSeek/Anthropic
            cmd_cfg = txt_mod.load_settings(cfg)
            self.assertEqual(cmd_cfg["provider"], "anthropic")
            self.assertEqual(cmd_cfg["model"], "deepseek-chat")

            # AI 改 CAD 选中 / 文字读取 Antigravity 常驻模型
            sel_cfg = txt_mod.load_settings(cfg, engine_section="cad_select")
            self.assertEqual(sel_cfg["provider"], "antigravity")
            self.assertEqual(sel_cfg["model"], "gemini-4-hydrogen-medium")

            # 显式切换回 api 时恢复原有配置
            api_cfg = txt_mod.load_settings(cfg, engine_section="cad_select", engine_override="api")
            self.assertEqual(api_cfg["provider"], "anthropic")
            self.assertEqual(api_cfg["model"], "deepseek-chat")

    def test_reconcile_pending_mixed_edit_and_move_dict_records(self):
        """严重 1：pending 含字典形式的改文字和平移记录时，回收必须保留原文/新文字/is_text 并能撤销。"""
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            sel = {
                "app": "zwcad",
                "doc": "C:\\test.dwg",
                "items": [
                    {"id": 1, "h": "H1", "type": "单行文字", "layer": "0", "tag": "", "x": 10.0, "y": 20.0, "text": "ORIG1"},
                    {"id": 2, "h": "H2", "type": "单行文字", "layer": "0", "tag": "", "x": 30.0, "y": 40.0, "text": "MV2"},
                ],
                "geoms": [
                    {"gid": "G1", "h": "HG1", "type": "直线", "raw_type": "LINE", "layer": "WIRE", "color": 7, "coords": {"x1": 0.0, "y1": 0.0, "x2": 10.0, "y2": 0.0}},
                ],
            }
            (work / "selection.json").write_text(json.dumps(sel, ensure_ascii=False), encoding="utf-8")
            out_p = work / "apply_out.txt"
            pending_rows = [
                {"kind": "edit", "h": "H1", "old": "ORIG1", "new": "NEW1"},
                {"kind": "move", "h": "H2", "is_text": True, "old": "MV2", "dx": 5.0, "dy": -3.0},
                {"kind": "move", "h": "HG1", "is_text": False, "old": "G1", "dx": 5.0, "dy": -3.0},
            ]
            (work / "applied.pending.json").write_text(
                json.dumps({"token": "tokmix1", "out": str(out_p), "rows": pending_rows}, ensure_ascii=False),
                encoding="utf-8",
            )
            out_p.write_text(
                "OK\tH1\t7\t-1\n"
                "OKMOVE\tH2\t5.000000\t-3.000000\t4\t-1\n"
                "OKMOVE\tHG1\t5.000000\t-3.000000\t7\t-1\n"
                "END|OK|tokmix1\n",
                encoding="utf-8",
            )

            rep = sel_mod.Report(work / "rec.txt")
            n = sel_mod.reconcile_pending(work, rep)
            self.assertEqual(n, 3)

            records = sel_mod.load_applied_records(work)
            self.assertEqual(records[0], ["H1", "ORIG1", "NEW1", 7, -1])
            self.assertEqual(records[1]["kind"], "move")
            self.assertTrue(records[1]["is_text"])
            self.assertEqual(records[2]["kind"], "move")
            self.assertFalse(records[2]["is_text"])

            sel_after = json.loads((work / "selection.json").read_text(encoding="utf-8"))
            self.assertEqual(sel_after["items"][0]["text"], "NEW1")
            self.assertEqual((sel_after["items"][1]["x"], sel_after["items"][1]["y"]), (35.0, 37.0))
            self.assertEqual(sel_after["geoms"][0]["coords"]["x1"], 5.0)

            args = argparse.Namespace(work=str(work), mark_color=0)
            rep_u = sel_mod.Report(work / "ru.txt")
            with mock.patch.object(sel_mod, "open_doc", return_value=object()), \
                 mock.patch.object(sel_mod, "run_lisp_in_cad", return_value=[
                     "OK\tH1\tedit",
                     f"OK\t{records[1]['uid']}\tmove",
                     f"OK\t{records[2]['uid']}\tmove",
                     "END|OK|u1",
                 ]):
                self.assertEqual(sel_mod.cmd_undo(args, rep_u), 0)
            self.assertFalse((work / "applied.json").exists())
            sel_undone = json.loads((work / "selection.json").read_text(encoding="utf-8"))
            self.assertEqual(sel_undone["items"][0]["text"], "ORIG1")
            self.assertEqual((sel_undone["items"][1]["x"], sel_undone["items"][1]["y"]), (30.0, 40.0))

    def test_delete_undo_entdel_and_failure_retention(self):
        """严重 2 + 中等 1：删除撤销支持同会话 entdel、图层锁定保留、以及图纸重开 handle_gone 清理并提示。"""
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            sel = {
                "app": "zwcad",
                "doc": "C:\\test.dwg",
                "items": [{"id": 1, "h": "HT1", "type": "单行文字", "layer": "0", "tag": "", "x": 0, "y": 0, "text": "DELME"}],
                "geoms": [],
            }
            (work / "selection.json").write_text(json.dumps(sel, ensure_ascii=False), encoding="utf-8")

            undo_lsp = sel_mod._build_ops_undo_lisp([{"kind": "delete", "uid": "u1:1", "h": "HT1", "old": "DELME"}], work / "u.txt", token="tdel")
            assert_lisp_parens_balanced(undo_lsp)
            self.assertIn("_aisel:undo-del", undo_lsp)
            self.assertIn("'entdel", undo_lsp)
            self.assertIn("handle_gone", undo_lsp)

            # apply 提示文案不再要求去 CAD 里按 U
            (work / "apply.tsv").write_text(
                "HT1\tDELME\t[删除]\tdelete\t" + sel_mod.esc(json.dumps({"kind": "delete", "h": "HT1", "is_text": True, "old": "DELME"})) + "\n",
                encoding="utf-8",
            )
            args = argparse.Namespace(work=str(work), mark_color=0)
            rep_a = sel_mod.Report(work / "ra.txt")
            with mock.patch.object(sel_mod, "open_doc", return_value=object()), \
                 mock.patch.object(sel_mod, "run_lisp_in_cad", return_value=["OKDEL\tHT1", "END|OK|a1"]):
                self.assertEqual(sel_mod.cmd_apply(args, rep_a), 0)
            self.assertFalse(any("按一次 U" in ln or "仅支持按 U" in ln for ln in rep_a.lines))
            recs = sel_mod.load_applied_records(work)
            uid = recs[0]["uid"]

            # 1) 图层锁定 -> 必须保留在 applied.json 并返回 1
            rep_fail = sel_mod.Report(work / "ruf.txt")
            with mock.patch.object(sel_mod, "open_doc", return_value=object()), \
                 mock.patch.object(sel_mod, "run_lisp_in_cad", return_value=[f"SKIP\t{uid}\tlocked\t图层锁定\tdelete", "END|OK|u1"]):
                self.assertEqual(sel_mod.cmd_undo(args, rep_fail), 1)
            self.assertEqual(len(sel_mod.load_applied_records(work)), 1)

            # 2) 同会话解锁后恢复成功 -> OK 且清出 applied.json 并恢复进 selection.json
            rep_ok = sel_mod.Report(work / "ruo.txt")
            with mock.patch.object(sel_mod, "open_doc", return_value=object()), \
                 mock.patch.object(sel_mod, "run_lisp_in_cad", return_value=[f"OK\t{uid}\tdelete", "END|OK|u2"]):
                self.assertEqual(sel_mod.cmd_undo(args, rep_ok), 0)
            self.assertFalse((work / "applied.json").exists())
            sel_restored = json.loads((work / "selection.json").read_text(encoding="utf-8"))
            self.assertEqual([r["h"] for r in sel_restored["items"]], ["HT1"])

            # 3) 图纸存盘重开后 handle_gone -> 丢弃记录并给出清晰提示
            sel_mod.save_applied_records(work, [{"kind": "delete", "uid": "old:1", "h": "HT99", "old": "OLDX"}])
            rep_gone = sel_mod.Report(work / "rug.txt")
            with mock.patch.object(sel_mod, "open_doc", return_value=object()), \
                 mock.patch.object(sel_mod, "run_lisp_in_cad", return_value=["SKIP\told:1\thandle_gone\t图纸重开后已无法恢复\tdelete", "END|OK|u3"]):
                self.assertEqual(sel_mod.cmd_undo(args, rep_gone), 1)
            self.assertFalse((work / "applied.json").exists())
            self.assertTrue(any("图纸重开后已无法恢复" in ln for ln in rep_gone.lines))

    def test_cmd_plan_resets_when_worker_killed_model_or_project_changes(self):
        """严重 3：worker 被杀、换模型、换台账项目或 turns==1 竞态时，自动回退发送完整首轮提示词。"""
        import cad_ai_text as txt_mod

        class FakeK:
            LAST_PROJECT = "proj1"

        class FakeL:
            pass

        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            cfg = work / "config.ini"
            cfg.write_text(
                "[cad_select]\nengine = antigravity\n[antigravity]\nmodel = gemini-4-hydrogen-medium\n",
                encoding="utf-16",
            )
            sel = {
                "app": "zwcad",
                "doc": "C:\\test.dwg",
                "items": [{"id": 1, "h": "H1", "type": "单行文字", "layer": "0", "tag": "", "x": 0.0, "y": 0.0, "text": "A411"}],
                "geoms": [],
            }
            (work / "selection.json").write_text(json.dumps(sel, ensure_ascii=False), encoding="utf-8")
            (work / "request.txt").write_text("把 A411 改为 A412", encoding="utf-8")

            sent_prompts = []
            live_state = {"alive": True, "pid": 1001, "model": "gemini-4-hydrogen-medium", "turns": 0, "conversation_id": "cid-1"}

            def fake_ask_ex(prompt, settings, system="", channel="select", reset=False):
                sent_prompts.append((prompt, settings["model"], reset))
                live_state["model"] = settings["model"]
                live_state["turns"] = 1 if reset or live_state["turns"] == 0 else live_state["turns"] + 1
                return json.dumps({"edits": [{"id": 1, "text": "A412"}]}), {
                    "response": "",
                    "conversation_id": live_state["conversation_id"],
                    "worker_pid": live_state["pid"],
                    "turns": live_state["turns"],
                    "model": live_state["model"],
                }

            def base_args(**kw):
                d = dict(
                    work=str(work), config=str(cfg), engine="antigravity", agy_model="",
                    new_chat=False, plan_json="", project="", function="",
                )
                d.update(kw)
                return argparse.Namespace(**d)

            with mock.patch.object(txt_mod, "ask_ai_ex", side_effect=fake_ask_ex), \
                 mock.patch.object(sel_mod, "_get_agy_channel_status", side_effect=lambda ch="select": dict(live_state)):
                # 第 1 轮：完整提示词
                self.assertEqual(sel_mod.cmd_plan(base_args(), sel_mod.Report(work / "p1.txt")), 0)
                self.assertIn("选中文字共 1 个", sent_prompts[-1][0])

                # 第 2 轮（同选区、同模型、同进程、无项目）：应走简短追问
                self.assertEqual(sel_mod.cmd_plan(base_args(), sel_mod.Report(work / "p2.txt")), 0)
                self.assertIn("补充/修正要求", sent_prompts[-1][0])

                # 情况 A：守护进程重启/worker 被杀（PID 变了）-> 回到完整提示词
                live_state["pid"] = 2002
                live_state["turns"] = 0
                self.assertEqual(sel_mod.cmd_plan(base_args(), sel_mod.Report(work / "p3.txt")), 0)
                self.assertIn("选中文字共 1 个", sent_prompts[-1][0])

                # 情况 B：换模型 -> 回到完整提示词
                cfg.write_text(
                    "[cad_select]\nengine = antigravity\n[antigravity]\nmodel = gemini-4-hydrogen-high\n",
                    encoding="utf-16",
                )
                self.assertEqual(sel_mod.cmd_plan(base_args(), sel_mod.Report(work / "p4.txt")), 0)
                self.assertIn("选中文字共 1 个", sent_prompts[-1][0])
                self.assertEqual(sent_prompts[-1][1], "gemini-4-hydrogen-high")

                # 情况 C：切换台账项目 -> 回到完整提示词并附台账上下文
                with mock.patch.object(sel_mod, "load_ledger", return_value=(FakeK, FakeL)), \
                     mock.patch.object(sel_mod, "ledger_context", return_value="\n台账测试上下文"):
                    self.assertEqual(sel_mod.cmd_plan(base_args(project="proj1"), sel_mod.Report(work / "p5.txt")), 0)
                self.assertIn("台账测试上下文", sent_prompts[-1][0])

    def test_attrib_guard_coord_sync_and_partial_undo_by_uid(self):
        """重要 9：禁止 ATTRIB 克隆/删除、平移更新坐标、同句柄按 (kind, key) 精确丢弃撤销记录。"""
        sel = {
            "app": "zwcad",
            "doc": "C:\\test.dwg",
            "items": [
                {"id": 1, "h": "HA", "type": "块属性", "layer": "0", "tag": "TITLE", "x": 0.0, "y": 0.0, "text": "图名", "height": 3.5, "rot": math.pi / 2},
                {"id": 2, "h": "H1", "type": "单行文字", "layer": "0", "tag": "", "x": 10.0, "y": 20.0, "text": "OLD", "height": 3.0, "rot": 0.0},
            ],
            "geoms": [],
        }
        ops_c, probs_c, _ = sel_mod.expand_ops(sel, {"clones": [{"text_ids": [1], "dx": 0, "dy": -10}]})
        self.assertTrue(any("块属性" in p for p in probs_c))
        ops_d, probs_d, _ = sel_mod.expand_ops(sel, {"deletes": [{"ids": [1]}]})
        self.assertTrue(any("块属性" in p for p in probs_d))

        # 同一句柄 H1 同时有一条 edit 和一条 move：edit 撤销成功、move 锁定失败 -> 只丢弃 edit、保留 move
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            (work / "selection.json").write_text(json.dumps(sel, ensure_ascii=False), encoding="utf-8")
            sel_mod.save_applied_records(work, [
                ["H1", "OLD", "NEW", 7, -1],
                {"kind": "move", "h": "H1", "is_text": True, "old": "OLD", "dx": 5.0, "dy": 0.0, "c62": 7, "c420": -1},
            ])
            args = argparse.Namespace(work=str(work), mark_color=0)
            rep = sel_mod.Report(work / "ru.txt")
            with mock.patch.object(sel_mod, "open_doc", return_value=object()), \
                 mock.patch.object(sel_mod, "run_lisp_in_cad", return_value=[
                     "OK\tH1\tedit",
                     "SKIP\tH1\tlocked\t图层锁定\tmove",
                     "END|OK|u1",
                 ]):
                self.assertEqual(sel_mod.cmd_undo(args, rep), 1)
            rem = sel_mod.load_applied_records(work)
            self.assertEqual(len(rem), 1)
            self.assertEqual(rem[0]["kind"], "move")
            self.assertEqual(rem[0]["h"], "H1")

    def test_prompt_height_rot_and_ledger_resilience(self):
        """一般：build_prompt 含字高与角度转换；ledger_context 异常兜底与长度截断。"""
        import math
        sel = {
            "items": [
                {"id": 1, "h": "H1", "type": "单行文字", "layer": "0", "tag": "", "x": 1.0, "y": 2.0, "text": "T1", "height": 3.5, "rot": math.pi / 2},
            ],
            "geoms": [],
        }
        pr = sel_mod.build_prompt(sel, "测试")
        self.assertIn("高3.5", pr)
        self.assertIn("转90°", pr)

        class BrokenK:
            LABEL_RE = r"^=?\d+n-"
            LOOP_RE = r"^[A-Z]\d+"
            CAB_TEXT_RE = r"(?:柜)"
            CAB_IGNORE_RE = r"^$"
            CAB_LEAD_RE = r"^去"
            LAST_BUS = ["bad_non_dict"]

            @staticmethod
            def get_text(it):
                raise RuntimeError("boom")

        with tempfile.TemporaryDirectory() as td:
            pdir = Path(td)
            (pdir / "项目信息.md").write_text("X" * 25000, encoding="utf-8")
            ctx = sel_mod.ledger_context(BrokenK, object(), sel, project_dir=str(pdir))
            self.assertIn("项目工程备注", ctx)
            self.assertLessEqual(len(ctx), 18100)

    def test_delete_only_apply_updates_selection_and_clears_chat(self):
        """中等 2：只做删除的写入后，selection.json 移出被删项、清空 agy_chat.json，下轮发完整提示词且不含被删对象。"""
        import cad_ai_text as txt_mod

        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            cfg = work / "config.ini"
            cfg.write_text("[cad_select]\nengine = antigravity\n[antigravity]\nmodel = gemini-4-hydrogen-medium\n", encoding="utf-16")
            sel = {
                "app": "zwcad",
                "doc": "C:\\test.dwg",
                "items": [
                    {"id": 1, "h": "H1", "type": "单行文字", "layer": "0", "tag": "", "x": 0.0, "y": 0.0, "text": "KEEP"},
                    {"id": 2, "h": "HDEL", "type": "单行文字", "layer": "0", "tag": "", "x": 10.0, "y": 0.0, "text": "GONETEXT"},
                ],
                "geoms": [],
            }
            (work / "selection.json").write_text(json.dumps(sel, ensure_ascii=False), encoding="utf-8")
            (work / "agy_chat.json").write_text(
                json.dumps({"sel_sig": sel_mod._selection_sig(sel), "engine": "antigravity", "model": "gemini-4-hydrogen-medium", "turns": 1, "worker_pid": 123, "conversation_id": "c1"}),
                encoding="utf-8",
            )
            (work / "apply.tsv").write_text(
                "HDEL\tGONETEXT\t[删除]\tdelete\t" + sel_mod.esc(json.dumps({"kind": "delete", "h": "HDEL", "is_text": True, "old": "GONETEXT"})) + "\n",
                encoding="utf-8",
            )
            args_a = argparse.Namespace(work=str(work), mark_color=0)
            with mock.patch.object(sel_mod, "open_doc", return_value=object()), \
                 mock.patch.object(sel_mod, "run_lisp_in_cad", return_value=["OKDEL\tHDEL", "END|OK|da1"]):
                self.assertEqual(sel_mod.cmd_apply(args_a, sel_mod.Report(work / "ra.txt")), 0)

            self.assertFalse((work / "agy_chat.json").exists())
            sel_after = json.loads((work / "selection.json").read_text(encoding="utf-8"))
            self.assertEqual([r["h"] for r in sel_after["items"]], ["H1"])

            (work / "request.txt").write_text("把 KEEP 改为 KEEP2", encoding="utf-8")
            captured = []

            def fake_ask(prompt, settings, system="", channel="select", reset=False):
                captured.append((prompt, reset))
                return json.dumps({"edits": [{"id": 1, "text": "KEEP2"}]}), {"worker_pid": 123, "turns": 1, "model": settings["model"], "conversation_id": "c2"}

            args_p = argparse.Namespace(work=str(work), config=str(cfg), engine="antigravity", agy_model="", new_chat=False, plan_json="", project="", function="")
            with mock.patch.object(txt_mod, "ask_ai_ex", side_effect=fake_ask):
                self.assertEqual(sel_mod.cmd_plan(args_p, sel_mod.Report(work / "rp.txt")), 0)
            self.assertIn("选中文字共 1 个", captured[0][0])
            self.assertNotIn("GONETEXT", captured[0][0])

    def test_multi_batch_clone_uids_and_summed_move_undo(self):
        """一般 1：两批 CLONE:1 具有唯一 uid，一组失败另一组成功互不误删；同句柄多次平移累加后撤销还原坐标。"""
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            sel = {
                "app": "zwcad",
                "doc": "C:\\test.dwg",
                "items": [{"id": 1, "h": "H1", "type": "单行文字", "layer": "0", "tag": "", "x": 100.0, "y": 50.0, "text": "T1"}],
                "geoms": [],
            }
            (work / "selection.json").write_text(json.dumps(sel, ensure_ascii=False), encoding="utf-8")
            sel_mod.save_applied_records(work, [
                {"kind": "clone", "uid": "b1:1", "key": "CLONE:1", "label": "批1", "handles": ["C1"]},
                {"kind": "clone", "uid": "b2:1", "key": "CLONE:1", "label": "批2", "handles": ["C2"]},
                {"kind": "move", "uid": "b1:2", "h": "H1", "is_text": True, "old": "T1", "dx": 10.0, "dy": 0.0, "c62": 7, "c420": -1},
                {"kind": "move", "uid": "b2:2", "h": "H1", "is_text": True, "old": "T1", "dx": 5.0, "dy": -3.0, "c62": 7, "c420": -1},
            ])
            undo_lsp = sel_mod.build_undo_lisp(sel_mod.load_applied_records(work), work / "u.txt", token="ub")
            assert_lisp_parens_balanced(undo_lsp)
            self.assertIn("b1:1", undo_lsp)
            self.assertIn("b2:1", undo_lsp)

            # apply 后先假设当前选区坐标已为 115, 47，撤销时 b1:1 成功、b2:1 锁定失败，且两次 move 都成功
            sel["items"][0]["x"], sel["items"][0]["y"] = 115.0, 47.0
            (work / "selection.json").write_text(json.dumps(sel, ensure_ascii=False), encoding="utf-8")
            args = argparse.Namespace(work=str(work), mark_color=0)
            rep = sel_mod.Report(work / "ru.txt")
            with mock.patch.object(sel_mod, "open_doc", return_value=object()), \
                 mock.patch.object(sel_mod, "run_lisp_in_cad", return_value=[
                     "OK\tb2:2\tmove",
                     "OK\tb1:2\tmove",
                     "SKIP\tb2:1\tlocked\t部分克隆对象删除失败\tclone",
                     "OK\tb1:1\tclone",
                     "END|OK|u1",
                 ]):
                self.assertEqual(sel_mod.cmd_undo(args, rep), 1)
            rem = sel_mod.load_applied_records(work)
            self.assertEqual(len(rem), 1)
            self.assertEqual(rem[0]["uid"], "b2:1")
            sel_end = json.loads((work / "selection.json").read_text(encoding="utf-8"))
            self.assertEqual((sel_end["items"][0]["x"], sel_end["items"][0]["y"]), (100.0, 50.0))


class TestReplacementAndThinking(unittest.TestCase):
    def test_group_followed_by_digit_is_rewritten(self):
        self.assertEqual(sel_mod.to_py_repl(r"\18", 3), r"\g<1>8")
        self.assertEqual(sel_mod.to_py_repl(r"\18", 18), r"\18")
        self.assertEqual(sel_mod.to_py_repl("$18", 1), r"\g<1>8")
        self.assertEqual(sel_mod.to_py_repl(r"a\\18", 1), r"a\\18")
        sel = {"items": [{"id": 1, "h": "A", "type": "TEXT", "layer": "0", "text": "3-36I1D:4", "x": 0, "y": 0}]}
        changes, problems, _ = sel_mod.expand(sel, {"rules": [{"regex": r"^(\d+-36I\d+D:)4$", "replace": r"\18"}]})
        self.assertEqual(problems, [])
        self.assertEqual(changes[0]["new"] if isinstance(changes[0], dict) else changes[0][-1], "3-36I1D:8")

    def test_thinking_disabled_and_fallback_when_rejected(self):
        base = sel_mod.base
        settings = {"provider": "anthropic", "model": "m", "base_url": "https://x", "api_key": "k", "thinking": "disabled"}
        sent = []

        def fake_post(url, headers, payload, secret):
            sent.append(dict(payload))
            if "thinking" in payload and len(sent) == 1:
                raise RuntimeError('接口返回 HTTP 400（x）：unknown field "thinking"')
            return {"content": [{"type": "text", "text": "{}"}], "usage": {"output_tokens": 5}}

        with mock.patch.object(base, "post_json", side_effect=fake_post):
            text, meta = base.ask_ai_ex("p", settings, "s")
        self.assertEqual(text, "{}")
        self.assertEqual(sent[0]["thinking"], {"type": "disabled"})
        self.assertNotIn("thinking", sent[1])
        self.assertIn("输出 5 词元", base.describe_usage(meta))


class TestAutoReadSelection(unittest.TestCase):
    """生成修改单 / 台账前自动读取 CAD 选择（--auto-read）。"""

    def _run(self, work, results, doc="D:/a.dwg", allow_pick=True):
        """results：依次返回的 parse_read_output 结果；第一次是预选读取，第二次是现场框选。"""
        doc_obj = mock.Mock(FullName=doc, Name=doc)
        app = mock.Mock(ActiveDocument=doc_obj)
        seq = list(results)
        rep = mock.Mock()
        rep.lines = []
        rep.add.side_effect = lambda *ls: rep.lines.extend(ls)
        with mock.patch.object(sel_mod, "connect", return_value=("zwcad", app)), \
             mock.patch.object(sel_mod, "wait_idle", return_value=True), \
             mock.patch.object(sel_mod, "write_lsp"), \
             mock.patch.object(sel_mod, "run_lisp_in_cad", return_value=[]), \
             mock.patch.object(sel_mod, "parse_read_geoms", return_value=[]), \
             mock.patch.object(sel_mod, "_bring_cad_front") as front, \
             mock.patch.object(sel_mod, "parse_read_output", side_effect=lambda lines: seq.pop(0)):
            a = argparse.Namespace(work=str(work), app="zwcad", pick=False)
            code = sel_mod.read_selection(a, rep, allow_pick=allow_pick, auto=True)
        return code, rep.lines, front.called, seq

    @staticmethod
    def _items(*handles):
        return [{"h": h, "type": "TEXT", "layer": "0", "text": f"T{h}", "x": 0.0, "y": float(i)} for i, h in enumerate(handles)]

    def test_preselection_same_handles_keeps_chat_and_undo(self):
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            code, _, _, _ = self._run(work, [("OK", 2, self._items("A1", "A2"), {})])
            self.assertEqual(code, 0)
            for f in ("apply.tsv", "agy_chat.json", "plan.tsv"):
                (work / f).write_text("x", encoding="utf-8")
            code, lines, _, _ = self._run(work, [("OK", 2, self._items("A2", "A1"), {})])
            self.assertEqual(code, 0)
            self.assertTrue((work / "apply.tsv").exists())
            self.assertTrue((work / "agy_chat.json").exists())
            self.assertFalse((work / "plan.tsv").exists())
            self.assertIn("与上次选区相同", "".join(lines))
            # 换了选区：撤销记录和对话都清掉
            code, _, _, _ = self._run(work, [("OK", 1, self._items("B1"), {})])
            self.assertFalse((work / "apply.tsv").exists())
            self.assertFalse((work / "agy_chat.json").exists())

    def test_no_preselection_reuses_cached_same_doc_else_picks(self):
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            self._run(work, [("OK", 2, self._items("A1", "A2"), {})])
            code, lines, picked, left = self._run(work, [("EMPTY", 0, [], {}), ("OK", 1, self._items("Z"), {})])
            self.assertEqual(code, 0)
            self.assertFalse(picked)
            self.assertEqual(len(left), 1)  # 没有走现场框选
            self.assertIn("沿用上次读取的选区", "".join(lines))
            # 换了图纸：不沿用，改为到 CAD 现场框选
            code, lines, picked, left = self._run(work, [("EMPTY", 0, [], {}), ("OK", 1, self._items("Z"), {})], doc="D:/b.dwg")
            self.assertEqual(code, 0)
            self.assertTrue(picked)
            self.assertEqual(left, [])
            self.assertFalse((work / "waiting_pick.flag").exists())
            sel = json.loads((work / "selection.json").read_text(encoding="utf-8"))
            self.assertEqual(sel["doc"], "D:/b.dwg")

    def test_plan_without_selection_and_without_auto_read_reports(self):
        with tempfile.TemporaryDirectory() as td:
            a = argparse.Namespace(work=td, auto_read=False)
            rep = mock.Mock()
            self.assertEqual(sel_mod.ensure_selection(a, rep), 1)


if __name__ == "__main__":
    unittest.main()
