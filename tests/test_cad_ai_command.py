# -*- coding: utf-8 -*-
"""cad_ai_command.py 离线单元测试：直接用离线 AutoLISP 求值器实跑生成的 LISP，不连接 CAD、不发网络请求。

说明：本文件中的 MiniCadEnv 对锁定图层行为（entmod 返回 nil、vla-Move / vla-put-Color 抛错）以及
vla-put-Color 写入 ACI 时清除真彩色 420 / 配色簿 430 均为离线模拟语义，最终以中望 CAD 实机验证为准。
"""
import json
import math
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TOOLS_DIR = Path(__file__).resolve().parent.parent / "tools"
sys.path.insert(0, str(TOOLS_DIR))
import cad_ai_command as mod  # noqa: E402

TOK_RE = re.compile(r'"(?:[^"\\]|\\.)*"|;[^\n]*|[()\'\.]|[^\s()\'";]+')


class Sym(str):
    pass


class DottedPair(tuple):
    pass


class LispErrorObj:
    def __init__(self, msg):
        self.msg = msg


class LispRuntimeError(Exception):
    pass


def lisp_parse(code):
    toks = [t for t in TOK_RE.findall(code) if not t.startswith(";")]
    pos = 0

    def datum():
        nonlocal pos
        t = toks[pos]
        pos += 1
        if t == "(":
            items = []
            while toks[pos] != ")":
                if toks[pos] == ".":
                    pos += 1
                    tail = datum()
                    if toks[pos] != ")":
                        raise SyntaxError("Expected ')' after dotted pair")
                    pos += 1
                    return DottedPair((items[0], tail))
                items.append(datum())
            pos += 1
            return items
        if t == "'":
            return [Sym("quote"), datum()]
        if t.startswith('"'):
            return t[1:-1].replace('\\"', '"').replace("\\\\", "\\").replace("\\n", "\n")
        if re.fullmatch(r"-?\d+", t):
            return int(t)
        if re.fullmatch(r"-?(?:\d+\.\d*|\.\d+|\d+[eE][+-]?\d+)(?:[eE][+-]?\d+)?", t):
            return float(t)
        return Sym(t.lower())

    exprs = []
    while pos < len(toks):
        exprs.append(datum())
    return exprs


def assert_lisp_parens_balanced(code):
    depth = 0
    in_str = False
    esc = False
    in_comment = False
    for ch in code:
        if in_comment:
            if ch == "\n":
                in_comment = False
            continue
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == ";":
            in_comment = True
        elif ch == '"':
            in_str = True
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth < 0:
                raise AssertionError("Unmatched closing parenthesis in generated LISP")
    if in_str:
        raise AssertionError("Unclosed string literal in generated LISP")
    if depth != 0:
        raise AssertionError(f"Unbalanced parentheses in generated LISP: depth={depth}")


def lisp_truthy(v):
    return v is not None and v != [] and v is not False


def autocad_wcmatch(text, pattern):
    rx = ["^"]
    i = 0
    while i < len(pattern):
        ch = pattern[i]
        if ch == "`" and i + 1 < len(pattern):
            rx.append(re.escape(pattern[i + 1]))
            i += 2
        elif ch == "*":
            rx.append(".*")
            i += 1
        elif ch == "?":
            rx.append(".")
            i += 1
        elif ch == "#":
            rx.append(r"\d")
            i += 1
        elif ch == "@":
            rx.append("[A-Za-z]")
            i += 1
        elif ch == "[" and "]" in pattern[i + 1:]:
            j = pattern.index("]", i + 1)
            body = pattern[i + 1:j]
            neg = body.startswith("~")
            if neg:
                body = body[1:]
            rx.append("[" + ("^" if neg else "") + body.replace("\\", "\\\\") + "]")
            i = j + 1
        else:
            rx.append(re.escape(ch))
            i += 1
    rx.append("$")
    return re.match("".join(rx), text) is not None


class MiniCadEnv:
    """模拟 CAD 内存数据库、图层表、选择集、UndoMark 与文件输出，直接执行生成的 LISP。

    - entmod 采用按组码合并语义（只更新传入列表中存在的组码，不删除未传入的旧组码）；
    - vla-put-color 模拟 ActiveX 写入 ACI 颜色并清除组码 420/430；
    - 锁定图层上的 entmod 返回 nil、vla-Move / vla-put-color 抛错（均为模拟语义）。
    """

    def __init__(self, entities, layers, selected_ids=None, locked_layers=None, fail_on_entmod_id=None):
        self.entities = {e["id"]: e for e in entities}
        self.layers = list(layers)
        self.layer_idx = 0
        self.locked_layers = {x.upper() for x in (locked_layers or set())}
        self.fail_on_entmod_id = fail_on_entmod_id
        self.pickfirst = list(selected_ids if selected_ids is not None else [e["id"] for e in entities])
        self.highlighted = []
        self.undo_events = []
        self.files = {}
        self.g = {"t": True, "nil": None, "pi": math.pi, "*aicmd:ss*": list(self.pickfirst)}
        self.funs = {}

    def run(self, code):
        exprs = lisp_parse(code)
        env = {}
        for ex in exprs:
            self._eval(ex, env)

    def _lookup(self, name, env):
        return env[name] if name in env else self.g.get(name)

    def _assign(self, name, val, env):
        if name in env:
            env[name] = val
        else:
            self.g[name] = val

    def _call_fn(self, fn_spec, args, caller_env):
        if isinstance(fn_spec, Sym):
            name = str(fn_spec).lower()
            if name in self.funs:
                return self._invoke_user_fn(self.funs[name], args, caller_env)
            return self._call_builtin(name, args, caller_env)
        if callable(fn_spec):
            return fn_spec(*args)
        if isinstance(fn_spec, list) and fn_spec and isinstance(fn_spec[0], Sym) and fn_spec[0] == "lambda":
            params = [str(p).lower() for p in fn_spec[1]]
            body = fn_spec[2:]
            local = dict(caller_env)
            for p, v in zip(params, args):
                local[p] = v
            res = None
            for b in body:
                res = self._eval(b, local)
            return res
        raise LispRuntimeError(f"Not callable: {fn_spec}")

    def _invoke_user_fn(self, fn_def, args, caller_env):
        params, locals_list, body = fn_def
        local = dict(caller_env)
        for p, v in zip(params, args):
            local[p] = v
        for l in locals_list:
            local[l] = None
        old_err = self.funs.get("*error*")
        try:
            res = None
            for b in body:
                res = self._eval(b, local)
            return res
        except LispRuntimeError as err:
            err_fn = local.get("*error*") or self.funs.get("*error*")
            if err_fn:
                self._invoke_user_fn(err_fn, [str(err)], local)
                return None
            raise
        finally:
            if "*error*" in locals_list:
                if old_err is not None:
                    self.funs["*error*"] = old_err
                else:
                    self.funs.pop("*error*", None)

    def _eval(self, expr, env):
        if isinstance(expr, Sym):
            if expr == "t":
                return True
            if expr == "nil":
                return None
            return self._lookup(str(expr), env)
        if not isinstance(expr, list):
            return expr
        if not expr:
            return None
        head = expr[0]
        hname = str(head).lower() if isinstance(head, Sym) else ""

        if hname == "quote":
            return expr[1]
        if hname == "progn":
            res = None
            for e in expr[1:]:
                res = self._eval(e, env)
            return res
        if hname == "setq":
            res = None
            it = iter(expr[1:])
            for k in it:
                v = self._eval(next(it), env)
                self._assign(str(k).lower(), v, env)
                res = v
            return res
        if hname == "if":
            cond = self._eval(expr[1], env)
            if lisp_truthy(cond):
                return self._eval(expr[2], env)
            return self._eval(expr[3], env) if len(expr) > 3 else None
        if hname == "cond":
            for clause in expr[1:]:
                cval = self._eval(clause[0], env)
                if lisp_truthy(cval):
                    res = cval
                    for b in clause[1:]:
                        res = self._eval(b, env)
                    return res
            return None
        if hname == "and":
            for e in expr[1:]:
                if not lisp_truthy(self._eval(e, env)):
                    return None
            return True
        if hname == "or":
            for e in expr[1:]:
                if lisp_truthy(self._eval(e, env)):
                    return True
            return None
        if hname == "while":
            res = None
            while lisp_truthy(self._eval(expr[1], env)):
                for b in expr[2:]:
                    res = self._eval(b, env)
            return res
        if hname == "foreach":
            var = str(expr[1]).lower()
            seq = self._eval(expr[2], env) or []
            res = None
            for item in seq:
                env[var] = item
                for b in expr[3:]:
                    res = self._eval(b, env)
            return res
        if hname == "defun":
            fname = str(expr[1]).lower()
            raw_sig = expr[2] or []
            params, locs, in_loc = [], [], False
            for s in raw_sig:
                sn = str(s).lower()
                if sn == "/":
                    in_loc = True
                elif in_loc:
                    locs.append(sn)
                else:
                    params.append(sn)
            fn_def = (params, locs, expr[3:])
            if fname == "*error*" and "*error*" in env:
                env["*error*"] = fn_def
            self.funs[fname] = fn_def
            return Sym(fname)

        args = [self._eval(a, env) for a in expr[1:]]
        return self._call_fn(head, args, env)

    def _call_builtin(self, name, a, env):
        if name in ("vl-load-com", "princ"):
            return None
        if name in ("not", "null"):
            return not lisp_truthy(a[0])
        if name == "car":
            return a[0][0] if a[0] else None
        if name == "cdr":
            if isinstance(a[0], DottedPair):
                return a[0][1]
            return a[0][1:] if a[0] else None
        if name == "cadr":
            return a[0][1] if a[0] and len(a[0]) > 1 else None
        if name == "caddr":
            return a[0][2] if a[0] and len(a[0]) > 2 else None
        if name == "cons":
            if a[1] is None:
                return [a[0]]
            if isinstance(a[1], list):
                return [a[0]] + a[1]
            return DottedPair((a[0], a[1]))
        if name == "list":
            return list(a)
        if name == "append":
            out = []
            for x in a:
                if x:
                    out.extend(x)
            return out
        if name == "reverse":
            return list(reversed(a[0] or []))
        if name == "length":
            return len(a[0] or [])
        if name == "assoc":
            key, alist = a[0], a[1] or []
            for item in alist:
                if item[0] == key:
                    return item
            return None
        if name == "subst":
            new_item, old_item, lst = a[0], a[1], a[2] or []
            return [new_item if x == old_item else x for x in lst]
        if name == "member":
            item, lst = a[0], a[1] or []
            return lst[lst.index(item):] if item in lst else None
        if name == "vl-remove-if":
            pred, lst = a[0], a[1] or []
            return [x for x in lst if not lisp_truthy(self._call_fn(pred, [x], env))]
        if name == "=":
            return a[0] == a[1]
        if name == "/=":
            return a[0] != a[1]
        if name == "<":
            return a[0] < a[1]
        if name == ">":
            return a[0] > a[1]
        if name == "<=":
            return a[0] <= a[1]
        if name == ">=":
            return a[0] >= a[1]
        if name == "+":
            return sum(a)
        if name == "-":
            return -a[0] if len(a) == 1 else a[0] - sum(a[1:])
        if name == "*":
            return math.prod(a)
        if name == "/":
            return a[0] / a[1]
        if name == "1+":
            return a[0] + 1
        if name == "abs":
            return abs(a[0])
        if name == "sqrt":
            return math.sqrt(a[0])
        if name == "strcase":
            if a[0] is None:
                raise LispRuntimeError("bad argument type: stringp nil")
            return str(a[0]).upper()
        if name == "strcat":
            return "".join(str(x) for x in a)
        if name == "itoa":
            return str(int(a[0]))
        if name == "strlen":
            return len(str(a[0]))
        if name == "substr":
            s, start = str(a[0]), int(a[1]) - 1
            return s[start:start + int(a[2])] if len(a) > 2 else s[start:]
        if name == "vl-string-search":
            idx = str(a[1]).find(str(a[0]))
            return idx if idx >= 0 else None
        if name == "wcmatch":
            return autocad_wcmatch(str(a[0]), str(a[1]))
        if name == "chr":
            return chr(int(a[0]))
        if name == "vl-string-trim":
            return str(a[1]).strip(str(a[0]))
        if name == "getvar":
            return "Model" if str(a[0]).upper() == "CTAB" else 0
        if name == "tblnext":
            if len(a) > 1 and lisp_truthy(a[1]):
                self.layer_idx = 0
            if self.layer_idx >= len(self.layers):
                return None
            lname, lcol = self.layers[self.layer_idx]
            self.layer_idx += 1
            return [DottedPair((2, lname)), DottedPair((62, lcol))]
        if name == "tblsearch":
            want = str(a[1]).upper()
            for lname, lcol in self.layers:
                if lname.upper() == want:
                    return [DottedPair((2, lname)), DottedPair((62, lcol))]
            return None
        if name == "ssget":
            if a[0] == "_I":
                return list(self.pickfirst) if self.pickfirst else None
            return list(self.entities.keys())
        if name == "sslength":
            return len(a[0] or [])
        if name == "ssname":
            return a[0][a[1]]
        if name == "ssadd":
            if not a:
                return []
            if len(a) == 2:
                a[1].append(a[0])
                return a[1]
            return [a[0]]
        if name == "sssetfirst":
            self.highlighted = list(a[1] or [])
            return None
        if name == "entget":
            ent = self.entities.get(a[0])
            if not ent or ent.get("deleted"):
                return None
            return [DottedPair(p) if not isinstance(p[1], list) else [p[0]] + list(p[1]) for p in ent["dxf"]]
        if name == "entmod":
            # 按组码合并语义：仅更新传入列表里存在的组码，不移除未传入的旧组码（如 420/430）
            ed = a[0]
            eid = next((p[1] for p in ed if p[0] == -1), None)
            if self.fail_on_entmod_id and eid == self.fail_on_entmod_id:
                raise LispRuntimeError("Simulated fatal error inside UndoMark")
            ent = self.entities.get(eid)
            if not ent:
                return None
            lay = next((p[1] for p in ent["dxf"] if p[0] == 8), "0")
            if str(lay).upper() in self.locked_layers:
                return None
            incoming = {p[0]: (p[1] if isinstance(p, DottedPair) else p[1:]) for p in ed}
            merged = []
            seen = set()
            for code, val in ent["dxf"]:
                if code in incoming:
                    merged.append((code, incoming[code]))
                    seen.add(code)
                else:
                    merged.append((code, val))
            for code, val in incoming.items():
                if code not in seen:
                    merged.append((code, val))
            ent["dxf"] = merged
            return ed
        if name == "entdel":
            ent = self.entities.get(a[0])
            if not ent:
                return None
            ent["deleted"] = True
            return a[0]
        if name == "vlax-get-acad-object":
            return "ACAD"
        if name == "vla-get-activedocument":
            return "DOC"
        if name == "vla-startundomark":
            self.undo_events.append("START")
            return None
        if name == "vla-endundomark":
            self.undo_events.append("END")
            return None
        if name == "vlax-ename->vla-object":
            return a[0]
        if name == "vlax-3d-point":
            return tuple(a[0])
        if name == "vlax-safearray->list":
            return list(a[0])
        if name == "vla-getboundingbox":
            ent = self.entities[a[0]]
            env[str(a[1]).lower()] = ent["bbox"][0]
            env[str(a[2]).lower()] = ent["bbox"][1]
            return None
        if name == "vla-put-color":
            ent = self.entities.get(a[0])
            if not ent or ent.get("deleted"):
                raise LispRuntimeError("Object erased")
            lay = next((p[1] for p in ent["dxf"] if p[0] == 8), "0")
            if str(lay).upper() in self.locked_layers:
                raise LispRuntimeError("Object is on a locked layer")
            # ActiveX 写 ACI 颜色时清除 420 / 430
            new_dxf = [(c, v) for c, v in ent["dxf"] if c not in (62, 420, 430)]
            new_dxf.append((62, int(a[1])))
            ent["dxf"] = new_dxf
            return None
        if name == "vla-put-rotation":
            ent = self.entities.get(a[0])
            lay = next((p[1] for p in ent["dxf"] if p[0] == 8), "0")
            if str(lay).upper() in self.locked_layers:
                raise LispRuntimeError("Object is on a locked layer")
            ent["dxf"] = [(c, v) for c, v in ent["dxf"] if c != 50] + [(50, float(a[1]))]
            return None
        if name == "vla-move":
            ent = self.entities[a[0]]
            lay = next((p[1] for p in ent["dxf"] if p[0] == 8), "0")
            if str(lay).upper() in self.locked_layers:
                raise LispRuntimeError("Object is on a locked layer")
            dx, dy = a[2][0] - a[1][0], a[2][1] - a[1][1]
            ent.setdefault("moved", []).append((dx, dy))
            return None
        if name == "vl-catch-all-apply":
            fn_sym, fn_args = a[0], a[1]
            try:
                return self._call_fn(fn_sym, fn_args, env)
            except Exception as err:
                return LispErrorObj(str(err))
        if name == "vl-catch-all-error-p":
            return isinstance(a[0], LispErrorObj)
        if name == "open":
            path = str(a[0])
            self.files[path] = []
            return path
        if name == "write-line":
            self.files[a[1]].append(str(a[0]))
            return a[0]
        if name == "close":
            return None
        raise LispRuntimeError(f"Unsupported builtin in test evaluator: {name}")


class FakeReport:
    def __init__(self):
        self.lines = []

    def add(self, *lines):
        self.lines.extend(lines)


# ---------------- 校验、白名单与范围固化测试 ----------------
class TestPlanValidationAndSecurity(unittest.TestCase):
    def test_reject_text_regex(self):
        with self.assertRaises(ValueError):
            mod.validate_and_normalize_plan({
                "action": "DELETE",
                "filter": {"types": ["TEXT"], "text_regex": r"^A\d+"},
            })

    def test_run_command_rejects_all_forbidden_commands(self):
        forbidden_cases = (
            "QUIT", ".QUIT", "_CLOSE", "_.SHELL", "NETLOAD", "APPLOAD", "SCRIPT",
            "LAYDEL", "-LAYDEL", "SAVE", "SAVEALL", "QNEW", "EXPORT", "-EXPORT",
            "EXPORTTOAUTOCAD", "PUBLISH", "PLOT", "XATTACH", "UNDO", "RENAME", "LAYMRG",
        )
        for bad in forbidden_cases:
            with self.assertRaises(ValueError, msg=f"Should reject {bad}"):
                mod.validate_and_normalize_plan({"action": "RUN_COMMAND", "params": {"command": bad}})

    def test_run_command_whitelist_vs_confirm(self):
        # 菜单里的高影响命令、破坏类原生命令以及任意未知命令一律要求二次确认（返回 3）
        for risky in (
            "YSSX0", "BHG", "HE", "WWW", "QE", "XX",
            "ERASE", "_.ERASE", "-PURGE", "DEK", "EXPLODE", "BURST", "XPLODE", "UNKNOWN_CMD_XYZ",
        ):
            plan = mod.validate_and_normalize_plan({"action": "RUN_COMMAND", "params": {"command": risky}})
            self.assertTrue(mod.is_confirm_required(plan), msg=f"Should require confirm for {risky}")
        # 人工精选安全插件命令免确认放行
        for safe_cmd in ("ZUO", "TJK", "H", "T", "YOU", "Z0"):
            plan = mod.validate_and_normalize_plan({"action": "RUN_COMMAND", "params": {"command": safe_cmd}})
            self.assertFalse(mod.is_confirm_required(plan), msg=f"Should allow safe cmd {safe_cmd}")

    def test_safe_plugin_commands_and_prompt_examples_exist_in_zwcad_lisp(self):
        """离线核对：人工精选安全插件命令与 SYSTEM_PROMPT 示例命令均真实存在于 AA整合版本.lsp。"""
        candidates = [
            Path(r"D:\Syncthing\Oracle-Sync\LISP\ZW-auto_lisp\AA整合版本.lsp"),
            Path(r"E:\Syncthing\Oracle-Sync\LISP\ZW-auto_lisp\AA整合版本.lsp"),
        ]
        lsp_path = next((p for p in candidates if p.is_file()), None)
        if lsp_path is None:
            self.skipTest("本机未找到中望 AA整合版本.lsp，跳过插件命令存在性核对")
        lsp_text = lsp_path.read_text(encoding="utf-8")
        actual = {m.group(1).upper() for m in re.finditer(r"^\(defun\s+c:([^\s()]+)", lsp_text, re.I | re.M)}
        missing = sorted(mod.SAFE_PLUGIN_COMMANDS - actual)
        self.assertEqual(missing, [], f"SAFE_PLUGIN_COMMANDS 存在未定义命令：{missing}")
        self.assertIsNone(re.search(r"\bHEI\b", mod.SYSTEM_PROMPT))
        self.assertNotIn("HEI", mod.SAFE_RUN_COMMANDS)

    def test_align_forces_text_types(self):
        plan = mod.validate_and_normalize_plan({
            "action": "ALIGN",
            "filter": {"colors": [4]},
            "params": {"direction": "LEFT"},
        })
        self.assertEqual(plan["filter"]["types"], ["TEXT", "MTEXT"])

    def test_scope_auto_with_selection_never_expands_to_full_space_when_selection_lost(self):
        """走完整 cmd_plan → cmd_exec 流程：解析时选中 5 个、scope=auto，刷新后为 0 时执行 DELETE 必须返回 1，绝不扫全图。"""
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "request.txt").write_text("删除青色文字", encoding="utf-8")
            mock_json = work / "ai_out.json"
            mock_json.write_text(json.dumps({
                "summary": "删除青色文字", "scope": "auto",
                "filter": {"types": ["TEXT", "MTEXT"], "colors": [4]}, "action": "DELETE",
            }), encoding="utf-8")
            fake_doc = mock.MagicMock()
            fake_doc.FullName = "C:\\a.dwg"
            fake_doc.GetVariable.return_value = 0
            fake_app = mock.MagicMock(ActiveDocument=fake_doc, HWND=0)
            # 第一步：真实走 cmd_plan（解析时选中 5 个）
            with mock.patch.object(mod, "capture_cad_context", return_value=({"doc": "C:\\a.dwg", "selected_count": 5}, fake_app, fake_doc)):
                plan_args = mock.MagicMock(
                    work=str(work), config="", scope="auto", app="zwcad",
                    plan_json=str(mock_json), offline=False,
                )
                self.assertEqual(mod.cmd_plan(plan_args, FakeReport()), 0)
            saved_plan = json.loads((work / "plan.json").read_text(encoding="utf-8"))
            self.assertEqual(saved_plan["_meta"]["eff_scope"], "selection")
            # 第二步：真实走 cmd_exec（刷新后选区丢成 0 个），即使 confirmed=True 也必须返回 1 且不调 LISP
            rep = FakeReport()
            with mock.patch.object(mod.sel_mod, "connect", return_value=("zwcad", fake_app)), \
                 mock.patch.object(mod, "capture_cad_context", return_value=({"doc": "C:\\a.dwg", "selected_count": 0}, fake_app, fake_doc)), \
                 mock.patch.object(mod, "run_lisp_in_cad") as lisp_mock:
                exec_args = mock.MagicMock(work=str(work), app="zwcad", confirmed=True, offline=False)
                code = mod.cmd_exec(exec_args, rep)
            self.assertEqual(code, 1)
            lisp_mock.assert_not_called()
            self.assertTrue(any("不会自动扩大到全图" in line for line in rep.lines))

    def test_confirm_required_writes_count_info_and_reconfirms_on_selection_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            plan = mod.validate_and_normalize_plan({
                "summary": "删青字", "scope": "selection",
                "filter": {"types": ["TEXT"], "colors": [4]}, "action": "DELETE",
            })
            plan["_meta"] = {"doc": "C:\\a.dwg", "selected_count": 5, "eff_scope": "selection"}
            (work / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
            fake_doc = mock.MagicMock()
            fake_doc.FullName = "C:\\a.dwg"
            fake_doc.GetVariable.return_value = 0
            fake_app = mock.MagicMock(ActiveDocument=fake_doc, HWND=0)
            # 1) 未确认：应先计数返回 3，并在 confirm_info.txt 写入具体数量
            with mock.patch.object(mod.sel_mod, "connect", return_value=("zwcad", fake_app)), \
                 mock.patch.object(mod, "capture_cad_context", return_value=({"doc": "C:\\a.dwg", "selected_count": 5}, fake_app, fake_doc)), \
                 mock.patch.object(mod, "preflight_count_in_cad", return_value=(4, 5)):
                code = mod.cmd_exec(mock.MagicMock(work=str(work), app="zwcad", confirmed=False, offline=False), FakeReport())
            self.assertEqual(code, 3)
            self.assertIn("4 个对象", (work / "confirm_info.txt").read_text(encoding="utf-8"))
            # 2) 已传 confirmed=True 但选区从 5 变成 8：要求再次确认（返回 3）
            with mock.patch.object(mod.sel_mod, "connect", return_value=("zwcad", fake_app)), \
                 mock.patch.object(mod, "capture_cad_context", return_value=({"doc": "C:\\a.dwg", "selected_count": 8}, fake_app, fake_doc)), \
                 mock.patch.object(mod, "preflight_count_in_cad", return_value=(6, 8)):
                code2 = mod.cmd_exec(mock.MagicMock(work=str(work), app="zwcad", confirmed=True, offline=False), FakeReport())
            self.assertEqual(code2, 3)
            self.assertIn("6 个对象", (work / "confirm_info.txt").read_text(encoding="utf-8"))


# ---------------- 实跑生成 LISP 的行为测试 ----------------
class TestGeneratedLispExecution(unittest.TestCase):
    def test_bylayer_and_truecolor_filtering_in_real_lisp(self):
        entities = [
            {"id": "E1", "dxf": [(-1, "E1"), (0, "TEXT"), (8, "CYAN_LAY"), (1, "A412")]},
            {"id": "E2", "dxf": [(-1, "E2"), (0, "MTEXT"), (8, "0"), (62, 4), (1, "B412")]},
            {"id": "E3", "dxf": [(-1, "E3"), (0, "TEXT"), (8, "0"), (62, 7), (1, "WHITE")]},
            {"id": "E4", "dxf": [(-1, "E4"), (0, "TEXT"), (8, "CYAN_LAY"), (62, 4), (420, 65535), (1, "TRUECOLOR")]},
            {"id": "E5", "dxf": [(-1, "E5"), (0, "LINE"), (8, "CYAN_LAY")]},
        ]
        env = MiniCadEnv(entities, layers=[("0", 7), ("CYAN_LAY", -4)])
        plan = mod.validate_and_normalize_plan({
            "action": "SELECT", "scope": "selection",
            "filter": {"types": ["TEXT", "MTEXT"], "colors": [4]},
        })
        env.run(mod.build_exec_lisp(plan, "selection", "C:/tmp/out.txt"))
        self.assertEqual(env.highlighted, ["E1", "E2"])

    def test_text_suffix_wildcard_regex_filter_in_real_lisp(self):
        entities = [
            {"id": "E1", "dxf": [(-1, "E1"), (0, "TEXT"), (8, "0"), (1, "1ZK-A1")]},
            {"id": "E2", "dxf": [(-1, "E2"), (0, "TEXT"), (8, "0"), (1, "B412 ")]},
            {"id": "E3", "dxf": [(-1, "E3"), (0, "TEXT"), (8, "0"), (1, "C415")]},
            {"id": "E4", "dxf": [(-1, "E4"), (0, "MTEXT"), (8, "0"), (1, "{\\C1;X\\PY23}")]},
            {"id": "E5", "dxf": [(-1, "E5"), (0, "TEXT"), (8, "0"), (1, "ABC")]},
            {"id": "E6", "dxf": [(-1, "E6"), (0, "LINE"), (8, "0")]},
        ]
        cases = [
            ({"text_suffix": ["1", "2", "3"]}, ["E1", "E2", "E4"]),
            ({"text_regex": ["[123]$"]}, ["E1", "E2", "E4"]),
            ({"text_wildcard": ["*#"]}, ["E1", "E2", "E3", "E4"]),
            ({"text_wildcard": ["*[~0-9]"]}, ["E5"]),
            ({"text_prefix": ["1zk"]}, ["E1"]),
            ({"text_prefix": ["X"], "text_suffix": ["5"]}, ["E3", "E4"]),
        ]
        for flt, expected in cases:
            env = MiniCadEnv(entities, layers=[("0", 7)])
            plan = mod.validate_and_normalize_plan({"action": "SELECT", "scope": "selection", "filter": flt})
            env.run(mod.build_exec_lisp(plan, "selection", "C:/tmp/out.txt"))
            self.assertEqual(env.highlighted, expected, flt)

    def test_text_exclude_filter_in_real_lisp(self):
        # 用户原话：筛选青色的，ABC 的文字，不选 N 的文字
        entities = [
            {"id": "E1", "dxf": [(-1, "E1"), (0, "TEXT"), (8, "0"), (62, 4), (1, "ABC-1")]},
            {"id": "E2", "dxf": [(-1, "E2"), (0, "TEXT"), (8, "0"), (62, 4), (1, "ABC-N2")]},
            {"id": "E3", "dxf": [(-1, "E3"), (0, "MTEXT"), (8, "0"), (62, 4), (1, "{\\C4;abc\\Pn}")]},
            {"id": "E4", "dxf": [(-1, "E4"), (0, "TEXT"), (8, "0"), (62, 7), (1, "ABC")]},
            {"id": "E5", "dxf": [(-1, "E5"), (0, "TEXT"), (8, "0"), (62, 4), (1, "XYZ")]},
            {"id": "E6", "dxf": [(-1, "E6"), (0, "TEXT"), (8, "0"), (62, 4), (1, "ABC*")]},
        ]
        cases = [
            ({"colors": [4], "text_contains": "ABC", "text_not_contains": ["N"]}, ["E1", "E6"]),
            ({"text_not_contains": ["n", "XYZ"]}, ["E1", "E4", "E6"]),
            ({"text_not_wildcard": ["*#"]}, ["E3", "E4", "E5", "E6"]),
            ({"text_contains": "ABC", "text_not_contains": ["*"]}, ["E1", "E2", "E3", "E4"]),
        ]
        for flt, expected in cases:
            env = MiniCadEnv(entities, layers=[("0", 7)])
            plan = mod.validate_and_normalize_plan({"action": "SELECT", "scope": "selection", "filter": flt})
            env.run(mod.build_exec_lisp(plan, "selection", "C:/tmp/out.txt"))
            self.assertEqual(env.highlighted, expected, flt)
        plan = mod.validate_and_normalize_plan({"action": "SELECT", "scope": "selection",
                                                "filter": {"text_not_contains": ["N"]}})
        self.assertEqual(plan["filter"]["types"], ["TEXT", "MTEXT"])
        self.assertIn("排除文字包含“N”", mod.format_plan_text(plan))

    def test_exclude_colors_filter_in_real_lisp(self):
        # 用户原话：除了红色的，其他都改成白色
        entities = [
            {"id": "E1", "dxf": [(-1, "E1"), (0, "TEXT"), (8, "0"), (62, 4), (1, "IA1U-101")]},
            {"id": "E2", "dxf": [(-1, "E2"), (0, "TEXT"), (8, "0"), (62, 1), (1, "ZL-01")]},
            {"id": "E3", "dxf": [(-1, "E3"), (0, "TEXT"), (8, "RED_LAY"), (1, "ZL-02")]},
            {"id": "E4", "dxf": [(-1, "E4"), (0, "LINE"), (8, "0"), (62, 4)]},
            {"id": "E5", "dxf": [(-1, "E5"), (0, "MTEXT"), (8, "RED_LAY"), (62, 3), (1, "X")]},
        ]
        layers = [("0", 7), ("RED_LAY", 1)]
        cases = [
            ({"not_colors": [1]}, ["E1", "E4", "E5"]),
            ({"types": ["TEXT", "MTEXT"], "not_colors": ["红"]}, ["E1", "E5"]),
            ({"not_colors": [256]}, ["E1", "E2", "E4", "E5"]),
            ({"colors": [4, 1], "not_colors": [1]}, ["E1", "E4"]),
        ]
        for flt, expected in cases:
            env = MiniCadEnv(entities, layers=layers)
            plan = mod.validate_and_normalize_plan({"action": "SELECT", "scope": "selection", "filter": flt})
            env.run(mod.build_exec_lisp(plan, "selection", "C:/tmp/out.txt"))
            self.assertEqual(env.highlighted, expected, flt)
        with self.assertRaises(ValueError):
            mod.validate_and_normalize_plan({"action": "SELECT", "scope": "selection",
                                             "filter": {"colors": [1], "not_colors": [1]}})
        p = mod.try_fast_parse("除了红色的，其他都改成白色")
        self.assertEqual(p["action"], "SET_COLOR")
        self.assertEqual(p["filter"]["not_colors"], [1])
        self.assertEqual(p["params"]["color_index"], 7)
        plan = mod.validate_and_normalize_plan(p, has_selection=True)
        self.assertIn("排除颜色=", mod.format_plan_text(plan))
        self.assertEqual(mod.try_fast_parse("除了红色的字，其他字都改成白色")["filter"]["types"], ["TEXT", "MTEXT"])

    def test_abc_phase_without_n_on_user_sample(self):
        texts = ("N600、A640I-B、B640I-B、C640I-B、6-36U1D:2、6-36U4D:1、6-36U2D:8、2UT-A441、2UT-N441、"
                 "1UIIA-A421、1UIIA-N421、2UBY-C421、2UBY-N421、2SVG-B421、5UIIB-A421、5UIIB-N421").split("、")
        entities = [{"id": f"E{i}", "dxf": [(-1, f"E{i}"), (0, "TEXT"), (8, "0"), (62, 4), (1, t)]}
                    for i, t in enumerate(texts)]
        env = MiniCadEnv(entities, layers=[("0", 7)])
        plan = mod.validate_and_normalize_plan({"action": "SELECT", "scope": "selection", "filter": {
            "colors": [4], "text_wildcard": ["*A*", "*B*", "*C*"], "text_not_contains": ["N"]}})
        env.run(mod.build_exec_lisp(plan, "selection", "C:/tmp/out.txt"))
        got = [texts[int(e[1:])] for e in env.highlighted]
        self.assertEqual(got, ["A640I-B", "B640I-B", "C640I-B", "2UT-A441", "1UIIA-A421",
                               "2UBY-C421", "2SVG-B421", "5UIIB-A421"])

    def test_simple_regex_conversion_and_rejection(self):
        self.assertEqual(mod.regex_to_wcmatch(r".*[123]$"), ["*[123]"])
        self.assertEqual(mod.regex_to_wcmatch(r"^1ZK"), ["1ZK*"])
        self.assertEqual(mod.regex_to_wcmatch(r"\d$"), ["*#"])
        self.assertEqual(mod.regex_to_wcmatch(r"A\.B$"), ["*A`.B"])
        for bad in [r"(1|2)$", r"\d+$", r"a?b", r"\w$", "[12"]:
            with self.assertRaises(ValueError, msg=bad):
                mod.regex_to_wcmatch(bad)

    def test_count_only_lisp_does_not_modify_entities(self):
        entities = [
            {"id": "E1", "dxf": [(-1, "E1"), (0, "TEXT"), (8, "0"), (62, 4)]},
            {"id": "E2", "dxf": [(-1, "E2"), (0, "TEXT"), (8, "0"), (62, 7)]},
        ]
        env = MiniCadEnv(entities, layers=[("0", 7)])
        plan = mod.validate_and_normalize_plan({
            "action": "DELETE", "scope": "selection", "filter": {"colors": [4]},
        })
        env.run(mod.build_exec_lisp(plan, "selection", "C:/tmp/cnt.txt", count_only=True))
        self.assertFalse(env.entities["E1"].get("deleted", False))
        self.assertEqual(env.undo_events, [])
        self.assertTrue(env.files["C:/tmp/cnt.txt"][0].startswith("COUNT|1|2|1"))

    def test_set_color_via_vla_put_color_clears_420_430_under_merge_entmod(self):
        entities = [
            {"id": "E1", "dxf": [(-1, "E1"), (0, "TEXT"), (8, "0"), (62, 7), (420, 16711680), (430, "RAL$1")]},
            {"id": "E_LOCK", "dxf": [(-1, "E_LOCK"), (0, "TEXT"), (8, "LOCKED"), (62, 7)]},
            {"id": "E_DEL", "dxf": [(-1, "E_DEL"), (0, "TEXT"), (8, "0")], "deleted": True},
        ]
        env = MiniCadEnv(entities, layers=[("0", 7), ("LOCKED", 7)],
                         selected_ids=["E1", "E_LOCK", "E_DEL"], locked_layers={"LOCKED"})
        plan = mod.validate_and_normalize_plan({
            "action": "SET_COLOR", "scope": "selection", "params": {"color_index": 2},
        })
        env.run(mod.build_exec_lisp(plan, "selection", "C:/tmp/out.txt"))
        dxf_map = dict(env.entities["E1"]["dxf"])
        self.assertEqual(dxf_map[62], 2)
        self.assertNotIn(420, dxf_map)
        self.assertNotIn(430, dxf_map)
        self.assertEqual(env.undo_events, ["START", "END"])
        self.assertTrue(env.files["C:/tmp/out.txt"][0].startswith("OK|1|1|3|2"))

    def test_special_layer_names_exact_match(self):
        entities = [
            {"id": "E1", "dxf": [(-1, "E1"), (0, "TEXT"), (8, "A#1")]},
            {"id": "E2", "dxf": [(-1, "E2"), (0, "TEXT"), (8, "A91")]},
            {"id": "E3", "dxf": [(-1, "E3"), (0, "TEXT"), (8, "a,b")]},
            {"id": "E4", "dxf": [(-1, "E4"), (0, "TEXT"), (8, "a")]},
        ]
        env = MiniCadEnv(entities, layers=[("A#1", 7), ("A91", 7), ("a,b", 7), ("a", 7)])
        plan = mod.validate_and_normalize_plan({
            "action": "SELECT", "scope": "selection", "filter": {"layers": ["A#1", "a,b"]},
        })
        env.run(mod.build_exec_lisp(plan, "selection", "C:/tmp/out.txt"))
        self.assertEqual(env.highlighted, ["E1", "E3"])

    def test_arrange_skips_locked_layer_and_closes_undo_mark(self):
        entities = [
            {"id": "E1", "dxf": [(-1, "E1"), (0, "TEXT"), (8, "0")], "bbox": ((0.0, 20.0, 0.0), (10.0, 23.0, 0.0))},
            {"id": "E2", "dxf": [(-1, "E2"), (0, "TEXT"), (8, "LOCKED")], "bbox": ((2.0, 10.0, 0.0), (12.0, 13.0, 0.0))},
        ]
        env = MiniCadEnv(entities, layers=[("0", 7), ("LOCKED", 7)], locked_layers={"LOCKED"})
        plan = mod.validate_and_normalize_plan({"action": "ARRANGE", "scope": "selection", "params": {"spacing": 5}})
        env.run(mod.build_exec_lisp(plan, "selection", "C:/tmp/out.txt"))
        self.assertEqual(env.undo_events, ["START", "END"])
        self.assertTrue(env.files["C:/tmp/out.txt"][0].startswith("OK|1|1|2|2"))

    def test_error_handler_closes_undo_mark_and_writes_err(self):
        entities = [{"id": "E1", "dxf": [(-1, "E1"), (0, "TEXT"), (8, "0"), (40, 3.0)]}]
        env = MiniCadEnv(entities, layers=[("0", 7)], fail_on_entmod_id="E1")
        plan = mod.validate_and_normalize_plan({"action": "SET_HEIGHT", "scope": "selection", "params": {"height": 5.0}})
        env.run(mod.build_exec_lisp(plan, "selection", "C:/tmp/out.txt"))
        self.assertEqual(env.undo_events, ["START", "END"])
        self.assertTrue(env.files["C:/tmp/out.txt"][0].startswith("ERR|"))

    def test_all_whitelist_actions_generate_balanced_lisp_with_error_guard(self):
        cases = [
            {"action": "SELECT", "filter": {"types": ["TEXT", "MTEXT"], "colors": [4]}},
            {"action": "RUN_COMMAND", "filter": {"types": ["TEXT", "MTEXT"], "colors": [4]}, "params": {"command": "ZUO"}},
            {"action": "SET_COLOR", "filter": {"colors": [7]}, "params": {"color_index": 2}},
            {"action": "SET_HEIGHT", "params": {"height": 3.5}},
            {"action": "SET_WIDTH", "params": {"width_factor": 0.7}},
            {"action": "SET_LAYER", "params": {"layer": "TEXT_LAYER"}},
            {"action": "ALIGN", "filter": {"colors": [4]}, "params": {"direction": "RIGHT"}},
            {"action": "ARRANGE", "params": {"spacing": 5}},
            {"action": "MOVE", "params": {"dx": 10, "dy": -5}},
            {"action": "REPLACE_TEXT", "params": {"replacements": [{"search": 'A"1', "replace": "B\\2"}]}},
            {"action": "LINE_EDIT", "params": {"mode": "EXTEND", "side": "RIGHT", "distance": 5}},
            {"action": "DELETE", "filter": {"colors": [1]}},
        ]
        for raw in cases:
            plan = mod.validate_and_normalize_plan(raw)
            for scope in ("selection", "space"):
                code = mod.build_exec_lisp(plan, scope, r"C:\Temp\out.txt")
                assert_lisp_parens_balanced(code)
                self.assertIn("defun *error*", code)
                if plan["action"] in ("SELECT", "RUN_COMMAND", "ALIGN"):
                    self.assertIn("sssetfirst", code)
                else:
                    self.assertIn("vla-StartUndoMark", code)
                    self.assertIn("vla-EndUndoMark", code)

    def test_safety_rejection_does_not_retry_ai(self):
        import argparse
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            (work / "request.txt").write_text("关闭 CAD", encoding="utf-8")
            args = argparse.Namespace(
                work=str(work), config="", scope="auto", app="zwcad",
                plan_json=None, offline=True,
            )
            rep = mod.sel_mod.Report(work / "report.txt")
            fake_settings = {"provider": "openai", "base_url": "http://x", "model": "m", "api_key": "k"}
            forbidden_reply = json.dumps({"action": "RUN_COMMAND", "params": {"command": "QUIT"}})
            with mock.patch.object(mod.base, "load_settings", return_value=fake_settings), \
                 mock.patch.object(mod.base, "ask_ai_ex", return_value=(forbidden_reply, {})) as mock_ask:
                code, plan, _, _ = mod._plan_core(args, rep)
            self.assertEqual(code, 1)
            self.assertIsNone(plan)
            self.assertEqual(mock_ask.call_count, 1)
            self.assertTrue(any("出于安全限制" in ln for ln in rep.lines))

    def test_fast_local_parse_skips_ai_and_keeps_safety(self):
        p1 = mod.try_fast_parse("选中青色的字")
        self.assertEqual(p1["action"], "SELECT")
        self.assertEqual(p1["filter"]["colors"], [4])
        self.assertEqual(p1["filter"]["types"], ["TEXT", "MTEXT"])

        p2 = mod.try_fast_parse("选中青色的字然后用ZUO")
        self.assertEqual(p2["action"], "RUN_COMMAND")
        self.assertEqual(p2["params"]["command"], "ZUO")

        p3 = mod.try_fast_parse("改成黄色")
        self.assertEqual(p3["action"], "SET_COLOR")
        self.assertEqual(p3["params"]["color_index"], 2)

        p4 = mod.try_fast_parse("字高改 3")
        self.assertEqual(p4["action"], "SET_HEIGHT")
        self.assertEqual(p4["params"]["height"], 3.0)

        p5 = mod.try_fast_parse("左对齐")
        self.assertEqual(p5["action"], "ALIGN")
        self.assertEqual(p5["params"]["direction"], "LEFT")

        # 本地解析命中的禁令命令同样被安全拦截且不调 AI
        import argparse
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            (work / "request.txt").write_text("选中青色的字然后用QUIT", encoding="utf-8")
            args = argparse.Namespace(
                work=str(work), config="", scope="auto", app="zwcad",
                plan_json=None, offline=True,
            )
            rep = mod.sel_mod.Report(work / "report.txt")
            with mock.patch.object(mod.base, "ask_ai_ex") as mock_ask:
                code, plan, _, _ = mod._plan_core(args, rep)
            self.assertEqual(code, 1)
            self.assertIsNone(plan)
            self.assertEqual(mock_ask.call_count, 0)


# ---------------- 多步指令（steps）校验、LISP 实跑与端到端离线回归 ----------------
class TestMultiStepCommands(unittest.TestCase):
    def test_validate_multi_step_align_and_single_step_unwrap(self):
        plan = mod.validate_and_normalize_plan({
            "summary": "青色文字上对齐，白色文字下对齐",
            "scope": "selection",
            "steps": [
                {
                    "summary": "青色文字上对齐",
                    "filter": {"colors": [4]},
                    "action": "ALIGN",
                    "params": {"direction": "TOP"},
                },
                {
                    "summary": "白色文字下对齐",
                    "filter": {"colors": [7]},
                    "action": "ALIGN",
                    "params": {"direction": "BOTTOM"},
                },
            ],
        })
        self.assertTrue(mod.is_multi_step(plan))
        self.assertEqual(plan["action"], "MULTI")
        self.assertEqual(len(plan["steps"]), 2)
        self.assertEqual(plan["steps"][0]["filter"]["types"], ["TEXT", "MTEXT"])
        self.assertEqual(plan["steps"][1]["params"]["direction"], "BOTTOM")
        self.assertFalse(mod.is_confirm_required(plan))

        preview = mod.format_plan_text(plan, eff_scope="selection")
        self.assertIn("执行步骤（共 2 步，按顺序执行）：", preview)
        self.assertIn("1. 青色文字上对齐", preview)
        self.assertIn("调用命令 SHANG", preview)
        self.assertIn("2. 白色文字下对齐", preview)
        self.assertIn("调用命令 XIA", preview)

        # 只有 1 步时自动解包为标准单步结构
        unwrapped = mod.validate_and_normalize_plan({
            "summary": "青色字改黄色",
            "steps": [{
                "filter": {"types": ["TEXT"], "colors": [4]},
                "action": "SET_COLOR",
                "params": {"color_index": 2},
            }],
        })
        self.assertFalse(mod.is_multi_step(unwrapped))
        self.assertEqual(unwrapped["action"], "SET_COLOR")
        self.assertEqual(unwrapped["params"]["color_index"], 2)

    def test_validate_multi_step_rejections_and_safety_no_retry(self):
        # 空 steps（非 NONE）
        with self.assertRaises(ValueError):
            mod.validate_and_normalize_plan({"summary": "空", "steps": []})
        # 超过 MAX_STEPS
        too_many = [{"filter": {}, "action": "SELECT", "params": {}} for _ in range(mod.MAX_STEPS + 1)]
        with self.assertRaises(ValueError):
            mod.validate_and_normalize_plan({"steps": too_many})
        # steps 内含 NONE
        with self.assertRaises(ValueError):
            mod.validate_and_normalize_plan({
                "steps": [
                    {"filter": {"colors": [4]}, "action": "SELECT", "params": {}},
                    {"filter": {}, "action": "NONE", "params": {}},
                ]
            })
        # steps 内含分组等复杂 text_regex（简单正则已支持，分组/量词仍拒绝）
        with self.assertRaises(ValueError):
            mod.validate_and_normalize_plan({
                "steps": [
                    {"filter": {"colors": [4]}, "action": "SELECT", "params": {}},
                    {"filter": {"text_regex": "^(A|B)"}, "action": "DELETE", "params": {}},
                ]
            })
        # steps 内含禁止命令不触发 AI 重试
        import argparse
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            (work / "request.txt").write_text("选中青字然后关闭 CAD", encoding="utf-8")
            args = argparse.Namespace(
                work=str(work), config="", scope="auto", app="zwcad",
                plan_json=None, offline=True,
            )
            rep = mod.sel_mod.Report(work / "report.txt")
            fake_settings = {"provider": "openai", "base_url": "http://x", "model": "m", "api_key": "k"}
            bad_reply = json.dumps({
                "steps": [
                    {"filter": {"colors": [4]}, "action": "SELECT", "params": {}},
                    {"filter": {}, "action": "RUN_COMMAND", "params": {"command": "QUIT"}},
                ]
            })
            with mock.patch.object(mod.base, "load_settings", return_value=fake_settings), \
                 mock.patch.object(mod.base, "ask_ai_ex", return_value=(bad_reply, {})) as mock_ask:
                code, plan, _, _ = mod._plan_core(args, rep)
            self.assertEqual(code, 1)
            self.assertIsNone(plan)
            self.assertEqual(mock_ask.call_count, 1)
            self.assertTrue(any("出于安全限制" in ln for ln in rep.lines))

    def test_multi_step_scope_and_confirm_required(self):
        plan = mod.validate_and_normalize_plan({
            "scope": "auto",
            "steps": [
                {"filter": {"colors": [4]}, "action": "SET_HEIGHT", "params": {"height": 3.5}},
                {"filter": {}, "action": "DELETE", "params": {}},
            ],
        })
        self.assertTrue(mod.is_confirm_required(plan))
        self.assertEqual(mod.resolve_effective_scope(plan, has_selection=False), "selection")

    def test_multi_exec_lisp_single_undomark_and_sequential_mutations(self):
        entities = [
            {"id": "E1", "dxf": [(-1, "E1"), (0, "TEXT"), (8, "0"), (62, 4), (40, 2.5)]},
            {"id": "E2", "dxf": [(-1, "E2"), (0, "TEXT"), (8, "0"), (62, 7), (40, 2.5)]},
        ]
        env = MiniCadEnv(entities, layers=[("0", 7)])
        plan = mod.validate_and_normalize_plan({
            "scope": "selection",
            "steps": [
                {"summary": "青色字高改 4", "filter": {"types": ["TEXT"], "colors": [4]}, "action": "SET_HEIGHT", "params": {"height": 4.0}},
                {"summary": "青色字改黄", "filter": {"types": ["TEXT"], "colors": [4]}, "action": "SET_COLOR", "params": {"color_index": 2}},
                {"summary": "白色字改红", "filter": {"types": ["TEXT"], "colors": [7]}, "action": "SET_COLOR", "params": {"color_index": 1}},
            ],
        })
        code = mod.build_multi_exec_lisp(plan["steps"], "selection", "C:/tmp/multi.txt")
        assert_lisp_parens_balanced(code)
        env.run(code)
        self.assertEqual(env.undo_events, ["START", "END"])
        self.assertEqual(dict(env.entities["E1"]["dxf"])[40], 4.0)
        self.assertEqual(dict(env.entities["E1"]["dxf"])[62], 2)
        self.assertEqual(dict(env.entities["E2"]["dxf"])[62], 1)
        lines = env.files["C:/tmp/multi.txt"]
        self.assertEqual(lines[-1], "END|OK")
        self.assertTrue(lines[0].startswith("STEP|1|OK|1|0|2|1"))
        self.assertTrue(lines[1].startswith("STEP|2|OK|1|0|2|1"))
        self.assertTrue(lines[2].startswith("STEP|3|OK|1|0|2|1"))

    def test_multi_exec_lisp_empty_step_continues_and_error_aborts_cleanly(self):
        # 1) 第 1 步 EMPTY 不影响第 2 步执行
        entities = [
            {"id": "E2", "dxf": [(-1, "E2"), (0, "TEXT"), (8, "0"), (62, 7), (40, 2.5)]},
        ]
        env = MiniCadEnv(entities, layers=[("0", 7)])
        plan = mod.validate_and_normalize_plan({
            "scope": "selection",
            "steps": [
                {"filter": {"colors": [4]}, "action": "SET_HEIGHT", "params": {"height": 5.0}},
                {"filter": {"colors": [7]}, "action": "SET_COLOR", "params": {"color_index": 2}},
            ],
        })
        env.run(mod.build_multi_exec_lisp(plan["steps"], "selection", "C:/tmp/multi_empty.txt"))
        self.assertEqual(dict(env.entities["E2"]["dxf"])[62], 2)
        self.assertEqual(env.files["C:/tmp/multi_empty.txt"][0], "STEP|1|EMPTY|0|0|1|0")
        self.assertEqual(env.files["C:/tmp/multi_empty.txt"][-1], "END|OK")

        # 2) 第 1 步图层不存在时中止第 2 步且正常闭合 UndoMark
        env2 = MiniCadEnv([{"id": "E1", "dxf": [(-1, "E1"), (0, "TEXT"), (8, "0"), (62, 4)]}], layers=[("0", 7)])
        plan_err = mod.validate_and_normalize_plan({
            "scope": "selection",
            "steps": [
                {"filter": {"colors": [4]}, "action": "SET_LAYER", "params": {"layer": "NO_SUCH_LAYER"}},
                {"filter": {"colors": [4]}, "action": "SET_COLOR", "params": {"color_index": 2}},
            ],
        })
        env2.run(mod.build_multi_exec_lisp(plan_err["steps"], "selection", "C:/tmp/multi_abort.txt"))
        self.assertEqual(env2.undo_events, ["START", "END"])
        self.assertEqual(dict(env2.entities["E1"]["dxf"])[62], 4)
        self.assertEqual(env2.files["C:/tmp/multi_abort.txt"][-1], "END|ERR")

        # 3) 第 2 步内部异常由 *error* 闭合 UndoMark 并输出 ERR + END|ERR
        env3 = MiniCadEnv(
            [{"id": "E1", "dxf": [(-1, "E1"), (0, "TEXT"), (8, "0"), (62, 4), (40, 2.5)]}],
            layers=[("0", 7)],
            fail_on_entmod_id="E1",
        )
        plan_boom = mod.validate_and_normalize_plan({
            "scope": "selection",
            "steps": [
                {"filter": {"colors": [4]}, "action": "SET_COLOR", "params": {"color_index": 2}},
                {"filter": {"colors": [2]}, "action": "SET_HEIGHT", "params": {"height": 5.0}},
            ],
        })
        env3.run(mod.build_multi_exec_lisp(plan_boom["steps"], "selection", "C:/tmp/multi_boom.txt"))
        self.assertEqual(env3.undo_events, ["START", "END"])
        self.assertTrue(any(ln.startswith("ERR|") for ln in env3.files["C:/tmp/multi_boom.txt"]))
        self.assertEqual(env3.files["C:/tmp/multi_boom.txt"][-1], "END|ERR")

    def test_end_to_end_cyan_top_white_bottom_align_and_edge_cases(self):
        import argparse
        # 1) 完整复现用户截图场景：“把青色的文字上对齐，白色的文字下对齐”
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            (work / "request.txt").write_text("把青色的文字上对齐，白色的文字下对齐", encoding="utf-8")
            ai_reply = json.dumps({
                "summary": "青色文字上对齐，白色文字下对齐",
                "scope": "selection",
                "steps": [
                    {"summary": "青色文字上对齐", "filter": {"types": ["TEXT", "MTEXT"], "colors": [4]}, "action": "ALIGN", "params": {"direction": "TOP"}},
                    {"summary": "白色文字下对齐", "filter": {"types": ["TEXT", "MTEXT"], "colors": [7]}, "action": "ALIGN", "params": {"direction": "BOTTOM"}},
                ],
            })
            fake_doc = mock.MagicMock()
            fake_doc.FullName = "C:\\a.dwg"
            fake_doc.GetVariable.return_value = 0
            fake_app = mock.MagicMock(ActiveDocument=fake_doc, HWND=0)
            fake_settings = {"provider": "anthropic", "base_url": "http://x", "model": "deepseek-flash", "api_key": "k"}
            run_args = argparse.Namespace(
                work=str(work), config="", scope="auto", app="zwcad",
                plan_json=None, offline=False, confirmed=False,
            )
            rep = mod.sel_mod.Report(work / "report.txt")
            with mock.patch.object(mod, "capture_cad_context", return_value=({"app": "zwcad", "doc": "C:\\a.dwg", "selected_count": 6}, fake_app, fake_doc)), \
                 mock.patch.object(mod.base, "load_settings", return_value=fake_settings), \
                 mock.patch.object(mod.base, "describe_settings", return_value="Anthropic 兼容接口 · deepseek-flash"), \
                 mock.patch.object(mod.base, "ask_ai_ex", return_value=(ai_reply, {"input_tokens": 1200, "output_tokens": 90, "elapsed": 1.5})), \
                 mock.patch.object(mod, "run_lisp_in_cad", side_effect=["SELECTED|3|6|3", "SELECTED|3|6|3"]) as mock_lisp, \
                 mock.patch.object(mod, "_wait_after_cad_command", return_value=True) as mock_wait, \
                 mock.patch.object(mod, "_bring_cad_foreground"):
                code = mod.cmd_run(run_args, rep)
            self.assertEqual(code, 0)
            self.assertEqual(mock_lisp.call_count, 2)
            mock_wait.assert_called_once()
            sent_cmds = [c.args[0] for c in fake_doc.SendCommand.call_args_list]
            self.assertEqual(sent_cmds, ["SHANG\n", "XIA\n"])
            preview = (work / "plan_preview.txt").read_text(encoding="utf-8")
            self.assertIn("1. 青色文字上对齐", preview)
            self.assertIn("2. 白色文字下对齐", preview)
            self.assertTrue(any("SHANG" in ln for ln in rep.lines))
            self.assertTrue(any("XIA" in ln for ln in rep.lines))

        # 2) 第 1 步 EMPTY、第 2 步命中：只发送 XIA，不发送 SHANG
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            plan = mod.validate_and_normalize_plan({
                "scope": "selection",
                "steps": [
                    {"summary": "青色文字上对齐", "filter": {"colors": [4]}, "action": "ALIGN", "params": {"direction": "TOP"}},
                    {"summary": "白色文字下对齐", "filter": {"colors": [7]}, "action": "ALIGN", "params": {"direction": "BOTTOM"}},
                ],
            })
            plan["_meta"] = {"doc": "C:\\a.dwg", "selected_count": 3, "eff_scope": "selection"}
            (work / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
            fake_doc = mock.MagicMock()
            fake_doc.FullName = "C:\\a.dwg"
            fake_doc.GetVariable.return_value = 0
            fake_app = mock.MagicMock(ActiveDocument=fake_doc, HWND=0)
            rep = mod.sel_mod.Report(work / "report.txt")
            with mock.patch.object(mod.sel_mod, "connect", return_value=("zwcad", fake_app)), \
                 mock.patch.object(mod, "capture_cad_context", return_value=({"doc": "C:\\a.dwg", "selected_count": 3}, fake_app, fake_doc)), \
                 mock.patch.object(mod, "run_lisp_in_cad", side_effect=["EMPTY|0|0|3|0", "SELECTED|3|3|3"]), \
                 mock.patch.object(mod, "_bring_cad_foreground"):
                code = mod.cmd_exec(argparse.Namespace(work=str(work), app="zwcad", confirmed=False, offline=False), rep)
            self.assertEqual(code, 0)
            self.assertEqual([c.args[0] for c in fake_doc.SendCommand.call_args_list], ["XIA\n"])

        # 3) 第 1 步命令执行后 CAD 未空闲时暂停第 2 步
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            plan = mod.validate_and_normalize_plan({
                "scope": "selection",
                "steps": [
                    {"summary": "青色文字上对齐", "filter": {"colors": [4]}, "action": "ALIGN", "params": {"direction": "TOP"}},
                    {"summary": "白色文字下对齐", "filter": {"colors": [7]}, "action": "ALIGN", "params": {"direction": "BOTTOM"}},
                ],
            })
            plan["_meta"] = {"doc": "C:\\a.dwg", "selected_count": 4, "eff_scope": "selection"}
            (work / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
            fake_doc = mock.MagicMock()
            fake_doc.FullName = "C:\\a.dwg"
            fake_doc.GetVariable.return_value = 0
            fake_app = mock.MagicMock(ActiveDocument=fake_doc, HWND=0)
            rep = mod.sel_mod.Report(work / "report.txt")
            with mock.patch.object(mod.sel_mod, "connect", return_value=("zwcad", fake_app)), \
                 mock.patch.object(mod, "capture_cad_context", return_value=({"doc": "C:\\a.dwg", "selected_count": 4}, fake_app, fake_doc)), \
                 mock.patch.object(mod, "run_lisp_in_cad", return_value="SELECTED|2|4|2") as mock_lisp, \
                 mock.patch.object(mod, "_wait_after_cad_command", return_value=False), \
                 mock.patch.object(mod, "_bring_cad_foreground"):
                code = mod.cmd_exec(argparse.Namespace(work=str(work), app="zwcad", confirmed=False, offline=False), rep)
            self.assertEqual(code, 1)
            self.assertEqual(mock_lisp.call_count, 1)
            self.assertEqual([c.args[0] for c in fake_doc.SendCommand.call_args_list], ["SHANG\n"])

        # 4) 含 DELETE 的多步指令：未确认先返回 3，确认后一次执行；选区丢成 0 时拒绝不扩全图
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            plan = mod.validate_and_normalize_plan({
                "scope": "auto",
                "steps": [
                    {"summary": "青色字改黄色", "filter": {"colors": [4]}, "action": "SET_COLOR", "params": {"color_index": 2}},
                    {"summary": "删除红色字", "filter": {"colors": [1]}, "action": "DELETE", "params": {}},
                ],
            }, has_selection=True)
            plan["_meta"] = {"doc": "C:\\a.dwg", "selected_count": 5, "eff_scope": "selection"}
            (work / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
            fake_doc = mock.MagicMock()
            fake_doc.FullName = "C:\\a.dwg"
            fake_doc.GetVariable.return_value = 0
            fake_app = mock.MagicMock(ActiveDocument=fake_doc, HWND=0)
            with mock.patch.object(mod.sel_mod, "connect", return_value=("zwcad", fake_app)), \
                 mock.patch.object(mod, "capture_cad_context", return_value=({"doc": "C:\\a.dwg", "selected_count": 5}, fake_app, fake_doc)), \
                 mock.patch.object(mod, "preflight_count_in_cad", return_value=(2, 5)), \
                 mock.patch.object(mod, "run_lisp_in_cad") as lisp_mock:
                code_unconfirmed = mod.cmd_exec(argparse.Namespace(work=str(work), app="zwcad", confirmed=False, offline=False), FakeReport())
            self.assertEqual(code_unconfirmed, 3)
            lisp_mock.assert_not_called()
            self.assertIn("第 2 步：DELETE", (work / "confirm_info.txt").read_text(encoding="utf-8"))

            rep_confirmed = FakeReport()
            with mock.patch.object(mod.sel_mod, "connect", return_value=("zwcad", fake_app)), \
                 mock.patch.object(mod, "capture_cad_context", return_value=({"doc": "C:\\a.dwg", "selected_count": 5}, fake_app, fake_doc)), \
                 mock.patch.object(mod, "run_lisp_in_cad", return_value="STEP|1|OK|3|0|5|3\nSTEP|2|OK|2|0|5|2\nEND|OK"):
                code_ok = mod.cmd_exec(argparse.Namespace(work=str(work), app="zwcad", confirmed=True, offline=False), rep_confirmed)
            self.assertEqual(code_ok, 0)
            self.assertTrue(any("单个撤销组" in ln for ln in rep_confirmed.lines))

            # 选区丢成 0 时拒绝执行
            rep_lost = FakeReport()
            with mock.patch.object(mod.sel_mod, "connect", return_value=("zwcad", fake_app)), \
                 mock.patch.object(mod, "capture_cad_context", return_value=({"doc": "C:\\a.dwg", "selected_count": 0}, fake_app, fake_doc)), \
                 mock.patch.object(mod, "run_lisp_in_cad") as lisp_mock:
                code_lost = mod.cmd_exec(argparse.Namespace(work=str(work), app="zwcad", confirmed=True, offline=False), rep_lost)
            self.assertEqual(code_lost, 1)
            lisp_mock.assert_not_called()


class TestCommandLibrary(unittest.TestCase):
    def _args(self, work, library, plan_json=None):
        import argparse
        return argparse.Namespace(work=str(work), config=str(Path(work) / "missing.ini"), scope="auto", app="zwcad",
                                  plan_json=plan_json, offline=True, library=str(library), no_library=False)

    def test_save_hit_and_touch_without_ai(self):
        lib = mod.cmd_lib
        with tempfile.TemporaryDirectory() as td:
            work, library = Path(td), Path(td) / "lib.json"
            raw = work / "raw.json"
            raw.write_text(json.dumps({"summary": "末位123", "scope": "selection", "action": "DELETE",
                                       "filter": {"text_suffix": ["1", "2", "3"]}}, ensure_ascii=False), encoding="utf-8")
            (work / "request.txt").write_text("删除最后一位是1或2或3的文字", encoding="utf-8")
            self.assertEqual(mod.cmd_plan(self._args(work, library, str(raw)), FakeReport()), 0)

            data = lib.load(library)
            plan = json.loads((work / "plan.json").read_text(encoding="utf-8"))
            lib.add_or_replace(data, "删末位123", plan["_meta"]["instruction"], plan)
            lib.save_data(data, library)
            stored = lib.load(library)["items"][0]
            self.assertNotIn("_meta", stored["plan"])
            self.assertEqual(stored["plan"]["scope"], "auto")
            self.assertIn("删末位123\t删除最后一位是1或2或3的文字\t0", library.with_suffix(".tsv").read_text(encoding="utf-8"))

            # 名称与原话（忽略空白）都能命中，且绝不调用 AI；DELETE 仍需二次确认
            for text in ["删末位123", " 删除最后一位是1或2或3的文字 "]:
                (work / "plan.json").unlink()
                (work / "request.txt").write_text(text, encoding="utf-8")
                rep = FakeReport()
                with mock.patch.object(mod.base, "ask_ai_ex", side_effect=AssertionError("不应调用 AI")):
                    self.assertEqual(mod.cmd_plan(self._args(work, library), rep), 0)
                self.assertIn("指令库「删末位123」", "\n".join(rep.lines))
                hit = json.loads((work / "plan.json").read_text(encoding="utf-8"))
                self.assertTrue(mod.is_confirm_required(hit))
            self.assertEqual(lib.load(library)["items"][0]["uses"], 2)

    def test_none_plan_and_tampered_entry_are_rejected(self):
        lib = mod.cmd_lib
        with tempfile.TemporaryDirectory() as td:
            work, library = Path(td), Path(td) / "lib.json"
            data = lib.load(library)
            with self.assertRaises(ValueError):
                lib.add_or_replace(data, "x", "x", {"summary": "不支持", "action": "NONE"})
            # 手工篡改库文件塞进禁止命令：命中后按安全校验拒绝，不调用 AI 也不执行
            library.write_text(json.dumps({"version": 1, "items": [{
                "name": "坏", "instruction": "关掉CAD", "uses": 0,
                "plan": {"summary": "x", "action": "RUN_COMMAND", "filter": {}, "params": {"command": "QUIT"}}}]},
                ensure_ascii=False), encoding="utf-8")
            (work / "request.txt").write_text("关掉CAD", encoding="utf-8")
            rep = FakeReport()
            with mock.patch.object(mod.base, "ask_ai_ex", side_effect=AssertionError("不应调用 AI")):
                self.assertEqual(mod.cmd_plan(self._args(work, library), rep), 1)
            self.assertFalse((work / "plan.json").exists())
            self.assertIn("未通过安全校验", "\n".join(rep.lines))



# ---------------- 指令集（tools/cad_programs）与插件命令自动登记 ----------------
class TestProgramRegistry(unittest.TestCase):
    def test_registry_covers_builtins_and_prompt_is_generated(self):
        progs = mod.programs()
        for name in mod.BUILTIN_ACTIONS - {"NONE"}:
            self.assertIn(name, progs)
            self.assertEqual(progs[name]["kind"], "builtin")
            self.assertIn(f"   - {name}: ", mod.SYSTEM_PROMPT)
        self.assertIn("SET_ROTATION", mod.allowed_actions())
        self.assertIn("SET_ROTATION", mod.SYSTEM_PROMPT)
        self.assertNotIn("__ACTIONS__", mod.SYSTEM_PROMPT)
        self.assertNotIn("__PARAMS__", mod.SYSTEM_PROMPT)

    def test_lisp_program_validation_and_real_lisp(self):
        plan = mod.validate_and_normalize_plan({"action": "SET_ROTATION", "scope": "selection",
                                                "filter": {"colors": [4]}, "params": {"angle": "90"}})
        self.assertEqual(plan["params"], {"angle": 90.0})
        self.assertEqual(plan["filter"]["types"], ["TEXT", "MTEXT"])
        self.assertIn("修改文字旋转角度（角度=90.0）", mod.format_plan_text(plan))
        self.assertTrue(mod.is_direct_modify("SET_ROTATION"))
        for bad in ({}, {"angle": 999}, {"angle": "abc"}):
            with self.assertRaises(ValueError):
                mod.validate_and_normalize_plan({"action": "SET_ROTATION", "params": bad})
        entities = [
            {"id": "E1", "dxf": [(-1, "E1"), (0, "TEXT"), (8, "0"), (62, 4), (1, "A")]},
            {"id": "E2", "dxf": [(-1, "E2"), (0, "TEXT"), (8, "LOCK"), (62, 4), (1, "B")]},
            {"id": "E3", "dxf": [(-1, "E3"), (0, "TEXT"), (8, "0"), (62, 7), (1, "C")]},
        ]
        env = MiniCadEnv(entities, layers=[("0", 7), ("LOCK", 7)], locked_layers={"LOCK"})
        env.run(mod.build_exec_lisp(plan, "selection", "C:/tmp/out.txt"))
        self.assertEqual(env.files["C:/tmp/out.txt"], ["OK|1|1|3|2"])
        self.assertAlmostEqual(dict(env.entities["E1"]["dxf"])[50], math.pi / 2)
        self.assertNotIn(50, dict(env.entities["E3"]["dxf"]))
        self.assertEqual(env.undo_events, ["START", "END"])
        # 多步：内置动作 + 指令集小程序，走同一个撤销组
        multi = mod.validate_and_normalize_plan({"scope": "selection", "steps": [
            {"action": "SET_ROTATION", "filter": {}, "params": {"angle": 0}},
            {"action": "SET_COLOR", "filter": {"colors": [4]}, "params": {"color_index": 7}}]})
        self.assertTrue(all(mod.is_direct_modify(s["action"]) for s in multi["steps"]))
        code = mod.build_multi_exec_lisp(multi["steps"], "selection", "C:/tmp/m.txt")
        self.assertEqual(code.count("("), code.count(")"))

    def test_lisp_template_safety_checks(self):
        import cad_programs as prog_mod
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            for name in mod.BUILTIN_ACTIONS - {"NONE"}:
                (d / f"{name}.json").write_text(json.dumps({"name": name, "kind": "builtin"}), encoding="utf-8")
            spec = {"name": "BAD_ONE", "kind": "lisp", "params": {"n": {"type": "number"}}}
            (d / "BAD_ONE.json").write_text(json.dumps(spec), encoding="utf-8")
            for body in ('(command "_.ERASE" _e "")', "(setq _x {{m}})", "(setq _x (1+ 1)"):
                (d / "BAD_ONE.lsp").write_text(body, encoding="utf-8")
                prog_mod._CACHE.update(key=None, programs=None)
                with self.assertRaises(ValueError):
                    prog_mod.load_programs(mod.BUILTIN_ACTIONS - {"NONE"}, folder=d)
            (d / "BAD_ONE.lsp").write_text('(princ "command (open x)") (setq _x {{n}})', encoding="utf-8")
            prog_mod._CACHE.update(key=None, programs=None)
            progs = prog_mod.load_programs(mod.BUILTIN_ACTIONS - {"NONE"}, folder=d)
            self.assertIn("BAD_ONE", progs)
            (d / "SET_COLOR.json").unlink()
            prog_mod._CACHE.update(key=None, programs=None)
            with self.assertRaises(ValueError):
                prog_mod.load_programs(mod.BUILTIN_ACTIONS - {"NONE"}, folder=d)
        prog_mod._CACHE.update(key=None, programs=None)

    def test_plugin_index_parse_scan_and_pick(self):
        import cad_plugin_commands as plug
        md = "| 命令 | 文件 | 行号 | 功能 |\n|---|---|---|---|\n" \
             "| `AB` | AA整合版本.lsp | 19384 | 在每个选中文字末尾增加文字（空输入使用剪贴板）。 |\n" \
             "| `0` | AA整合版本.lsp | 22413 | 将所选对象中的文字旋转角度统一改为 0 度。 |\n" \
             "| `YT` | AA整合版本.lsp | 1 | 把选中对象里的单行/多行文字改为青色，只改文字颜色。 |\n"
        cmds = plug.parse_index_md(md)
        self.assertEqual(sorted(cmds), ["0", "AB", "YT"])
        picked = [c["name"] for c in plug.pick_relevant(cmds, "每个文字末尾增加一个A")]
        self.assertEqual(picked[0], "AB")
        self.assertNotIn("YT", picked)
        self.assertEqual([c["name"] for c in plug.pick_relevant(cmds, "选中后执行 yt")], ["YT"])
        self.assertEqual(plug.pick_relevant(cmds, "随便说点什么"), [])
        lsp = ";; 统计同名块数量\n(defun c:TJK (/ a) (princ))\n(defun C:zz () nil)\n"
        scanned = plug.scan_lsp(lsp)
        self.assertEqual(scanned["TJK"]["desc"], "统计同名块数量")
        self.assertIn("ZZ", scanned)
        with mock.patch.object(mod.plugin_mod, "load_commands", return_value=cmds):
            sp = mod.build_system_prompt("每个文字末尾增加一个A")
            self.assertIn("   - AB：在每个选中文字末尾增加文字", sp)
            plan = mod.validate_and_normalize_plan({"action": "RUN_COMMAND", "params": {"command": "ab"}})
            self.assertIn("在每个选中文字末尾增加文字", mod.format_plan_text(plan))
            self.assertTrue(mod.is_confirm_required(plan))
        with mock.patch.object(mod.plugin_mod, "load_commands", side_effect=OSError("x")):
            self.assertEqual(mod.build_system_prompt("x"), mod.SYSTEM_PROMPT)

    def test_interactive_detection_from_source_and_keywords(self):
        import cad_plugin_commands as plug
        lsp = "\n".join([
            "(defun _pick (/ p) (setq p (getpoint \"\\n点\")) p)",
            "(defun _mid () (_pick))",
            "(defun c:AA () (_mid) (princ))",
            "(defun c:BB (/ ss) (setq ss (ssget)) ; getreal 只是注释\n (princ \"getreal\"))",
            "(defun c:CC () (setq x (getreal)) (princ))",
        ])
        self.assertEqual(plug.analyze_interactive(lsp), {"AA", "CC"})
        self.assertTrue(plug.keyword_interactive("连续多次选择对象（空回车结束）"))
        self.assertFalse(plug.keyword_interactive("提取选中文字并复制到剪贴板"))
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / "AA整合版本.lsp").write_text(lsp, encoding="utf-8")
            (d / "命令索引.md").write_text(
                "| `AA` | AA整合版本.lsp | 3 | 甲 |\n| `BB` | AA整合版本.lsp | 4 | 乙 |\n| `DD` | x.lsp | 1 | 点选两条线 |\n",
                encoding="utf-8")
            cache = d / "cache.json"
            plug._CACHE.update(key=None, commands=None)
            cmds = plug.load_commands(folder=d, disk_cache=cache)
            self.assertEqual({n for n, c in cmds.items() if c["interactive"]}, {"AA", "DD"})
            self.assertTrue(cache.exists())
            plug._CACHE.update(key=None, commands=None)
            self.assertEqual(plug.load_commands(folder=d, disk_cache=cache), cmds)
            self.assertIn("AA【需交互】：甲", plug.prompt_row(cmds["AA"]))
        plug._CACHE.update(key=None, commands=None)

    def test_interactive_plugin_only_allowed_as_last_step(self):
        cmds = {"TJK": {"name": "TJK", "file": "", "desc": "点选块统计同名块", "interactive": True},
                "ZUO": {"name": "ZUO", "file": "", "desc": "左对齐", "interactive": False}}
        with mock.patch.object(mod.plugin_mod, "load_commands", return_value=cmds):
            with self.assertRaises(ValueError):
                mod.validate_and_normalize_plan({"steps": [
                    {"action": "RUN_COMMAND", "params": {"command": "TJK"}},
                    {"action": "SET_COLOR", "params": {"color_index": 1}}]})
            ok = mod.validate_and_normalize_plan({"steps": [
                {"action": "RUN_COMMAND", "params": {"command": "ZUO"}},
                {"action": "RUN_COMMAND", "params": {"command": "TJK"}}]})
            self.assertEqual(len(ok["steps"]), 2)
            self.assertIn("需在 CAD 中继续点选或输入", mod.format_plan_text(ok))
            self.assertIn("TJK【需交互】", mod.build_system_prompt("统计 TJK"))

    def test_from_previous_keeps_original_targets(self):
        # 用户原话：把青色文字改成白色，再把它们字高改 3（第 2 步不能按“青色”重新筛）
        entities = [
            {"id": "E1", "dxf": [(-1, "E1"), (0, "TEXT"), (8, "0"), (62, 4), (40, 2.5), (1, "A")]},
            {"id": "E2", "dxf": [(-1, "E2"), (0, "TEXT"), (8, "0"), (62, 7), (40, 2.5), (1, "B")]},
            {"id": "E3", "dxf": [(-1, "E3"), (0, "TEXT"), (8, "0"), (62, 4), (40, 2.5), (1, "C")]},
        ]
        plan = mod.validate_and_normalize_plan({"scope": "selection", "steps": [
            {"action": "SET_COLOR", "filter": {"types": ["TEXT"], "colors": [4], "from_previous": True},
             "params": {"color_index": 7}},
            {"action": "SET_HEIGHT", "filter": {"from_previous": True}, "params": {"height": 3}}]})
        self.assertFalse(plan["steps"][0]["filter"]["from_previous"])
        self.assertTrue(plan["steps"][1]["filter"]["from_previous"])
        self.assertIn("沿用上一步命中的对象", mod.format_plan_text(plan))
        # 一次 LISP 执行（纯修改多步）
        import copy
        env = MiniCadEnv(copy.deepcopy(entities), layers=[("0", 7)])
        env.run(mod.build_multi_exec_lisp(plan["steps"], "selection", "C:/tmp/m.txt"))
        heights = {k: dict(e["dxf"])[40] for k, e in env.entities.items()}
        self.assertEqual(heights, {"E1": 3.0, "E2": 2.5, "E3": 3.0})
        self.assertEqual({k: dict(e["dxf"])[62] for k, e in env.entities.items()}, {"E1": 7, "E2": 7, "E3": 7})
        # 逐步执行（含插件命令时的顺序路径）：上一步命中跨 LISP 调用保留；只计数预检不覆盖
        env2 = MiniCadEnv(copy.deepcopy(entities), layers=[("0", 7)])
        env2.run(mod.build_exec_lisp(plan["steps"][0], "selection", "C:/tmp/1.txt"))
        env2.run(mod.build_exec_lisp(plan["steps"][0], "selection", "C:/tmp/c.txt", count_only=True))
        env2.run(mod.build_exec_lisp(plan["steps"][1], "selection", "C:/tmp/2.txt"))
        self.assertEqual(env2.files["C:/tmp/2.txt"], ["OK|2|0|2|2"])
        # 单步指令不允许沿用上一步
        single = mod.validate_and_normalize_plan({"action": "SET_HEIGHT", "filter": {"from_previous": True},
                                                  "params": {"height": 3}})
        self.assertFalse(single["filter"]["from_previous"])

    def test_none_answer_retries_once_with_full_plugin_list(self):
        import argparse
        cmds = {f"P{i}": {"name": f"P{i}", "file": "", "desc": f"功能{i}", "interactive": False} for i in range(40)}
        cmds["BK"] = {"name": "BK", "file": "", "desc": "只保留最后一对括号内的内容", "interactive": False}
        replies = [
            (json.dumps({"action": "NONE", "summary": "做不到"}), {}),
            (json.dumps({"action": "RUN_COMMAND", "params": {"command": "BK"}, "summary": "去括号"}), {}),
        ]
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            (work / "request.txt").write_text("去掉文字两边多余的东西", encoding="utf-8")
            args = argparse.Namespace(work=str(work), config="", scope="auto", app="zwcad",
                                      plan_json=None, offline=True, no_library=True)
            rep = mod.sel_mod.Report(work / "report.txt")
            fake_settings = {"provider": "openai", "base_url": "http://x", "model": "m", "api_key": "k"}
            with mock.patch.object(mod.base, "load_settings", return_value=fake_settings), \
                 mock.patch.object(mod.plugin_mod, "load_commands", return_value=cmds), \
                 mock.patch.object(mod.base, "ask_ai_ex", side_effect=replies) as mock_ask:
                code, plan, _, _ = mod._plan_core(args, rep)
            self.assertEqual(code, 0)
            self.assertEqual(plan["params"]["command"], "BK")
            self.assertEqual(mock_ask.call_count, 2)
            self.assertNotIn("全部插件命令清单", mock_ask.call_args_list[0].args[2])
            self.assertIn("全部插件命令清单", mock_ask.call_args_list[1].args[2])
            self.assertIn("   - P39：功能39", mock_ask.call_args_list[1].args[2])
            self.assertTrue(any("带全部插件命令重问 1 次" in ln for ln in rep.lines))
        # 重问仍是 NONE：保留“不支持”结论，不再继续调用
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            (work / "request.txt").write_text("帮我画一只猫", encoding="utf-8")
            args = argparse.Namespace(work=str(work), config="", scope="auto", app="zwcad",
                                      plan_json=None, offline=True, no_library=True)
            rep = mod.sel_mod.Report(work / "report.txt")
            none = (json.dumps({"action": "NONE", "summary": "做不到"}), {})
            with mock.patch.object(mod.base, "load_settings", return_value=fake_settings), \
                 mock.patch.object(mod.plugin_mod, "load_commands", return_value=cmds), \
                 mock.patch.object(mod.base, "ask_ai_ex", side_effect=[none, none]) as mock_ask:
                code, plan, _, _ = mod._plan_core(args, rep)
            self.assertEqual(code, 1)
            self.assertEqual(plan["action"], "NONE")
            self.assertEqual(mock_ask.call_count, 2)

if __name__ == "__main__":
    unittest.main()
