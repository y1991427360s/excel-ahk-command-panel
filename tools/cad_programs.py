# -*- coding: utf-8 -*-
r"""AI 执行 CAD 指令的“指令集”：tools\cad_programs\ 下一个小程序一个文件。

每个小程序是一个 <名称>.json 描述文件，AI 的说明（可用动作、参数格式）全部从这里自动生成：
- kind = "builtin"：内置动作，执行代码在 cad_ai_command.py 里，JSON 只提供名称、用途、参数说明和示例；
- kind = "lisp"：模板型小程序，同目录 <名称>.lsp 是作用于已筛选对象 _matched 的 LISP 片段，
  参数按 JSON 里声明的类型校验后再以字面量代入 {{参数名}}，AI 只能填参数，不能改代码。

新增小程序 = 在目录里加 <名称>.json（模板型再加 <名称>.lsp），主程序无需改动。
"""
import json
import re
from pathlib import Path

PROGRAMS_DIR = Path(__file__).resolve().parent / "cad_programs"

NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,31}$")
LOCAL_RE = re.compile(r"^_[A-Za-z][A-Za-z0-9_\-]{0,30}$")
PLACEHOLDER_RE = re.compile(r"\{\{([A-Za-z_][A-Za-z0-9_]*)\}\}")
PARAM_TYPES = {"number", "integer", "color", "string", "enum", "boolean"}
KINDS = {"builtin", "lisp"}

# 模板型小程序禁止出现的 LISP 函数：发命令、读写文件、起外部进程、加载代码、改系统变量等
FORBIDDEN_LISP_SYMBOLS = {
    "command", "command-s", "vl-cmdf", "vla-sendcommand", "startapp", "vl-file-delete", "vl-file-rename",
    "vl-file-copy", "open", "load", "vl-load-all", "eval", "read", "vlax-create-object",
    "vlax-get-or-create-object", "vla-save", "vla-saveas", "vla-close", "setvar", "vla-delete",
    "entdel", "vl-registry-write", "vl-registry-delete", "arxload", "vl-vbarun", "vla-runmacro",
}

_CACHE = {"key": None, "programs": None}


def _dir_key(folder):
    try:
        return tuple(sorted((p.name, p.stat().st_mtime_ns) for p in folder.iterdir() if p.suffix in (".json", ".lsp")))
    except OSError:
        return ()


def _check_param_spec(prog, pname, spec):
    if not re.match(r"^[A-Za-z_][A-Za-z0-9_]{0,31}$", pname):
        raise ValueError(f"小程序 {prog} 的参数名无效：{pname}")
    if not isinstance(spec, dict):
        raise ValueError(f"小程序 {prog} 的参数 {pname} 说明必须是对象。")
    ptype = spec.get("type")
    if ptype not in PARAM_TYPES:
        raise ValueError(f"小程序 {prog} 的参数 {pname} 类型无效：{ptype}")
    if ptype == "enum" and not (isinstance(spec.get("choices"), list) and spec["choices"]):
        raise ValueError(f"小程序 {prog} 的参数 {pname} 是 enum，必须给 choices。")


def check_lisp_template(name, body, params, locals_):
    """静态检查模板：只允许声明过的占位符，禁止危险函数。"""
    for ph in PLACEHOLDER_RE.findall(body):
        if ph not in params:
            raise ValueError(f"小程序 {name} 的 LISP 用了未声明的参数 {{{{{ph}}}}}")
    code = re.sub(r'"(?:[^"\\]|\\.)*"', '""', body)
    code = re.sub(r";[^\n]*", "", code)
    for sym in re.findall(r"\(\s*([^\s()'\";]+)", code):
        if sym.lower() in FORBIDDEN_LISP_SYMBOLS:
            raise ValueError(f"小程序 {name} 的 LISP 使用了禁止的函数：{sym}")
    if code.count("(") != code.count(")"):
        raise ValueError(f"小程序 {name} 的 LISP 括号不配对。")
    for loc in locals_:
        if not LOCAL_RE.match(loc):
            raise ValueError(f"小程序 {name} 的局部变量名无效（需以 _ 开头）：{loc}")


def _load_one(path, builtin_names):
    spec = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(spec, dict):
        raise ValueError(f"{path.name} 不是 JSON 对象。")
    name = str(spec.get("name") or path.stem).strip().upper()
    if not NAME_RE.match(name):
        raise ValueError(f"{path.name} 名称无效：{name}")
    kind = spec.get("kind")
    if kind not in KINDS:
        raise ValueError(f"小程序 {name} 的 kind 无效：{kind}")
    if kind == "builtin" and name not in builtin_names:
        raise ValueError(f"小程序 {name} 标为 builtin，但主程序没有这个内置动作。")
    if kind == "lisp" and name in builtin_names:
        raise ValueError(f"小程序 {name} 与内置动作重名。")
    params = spec.get("params") or {}
    if not isinstance(params, dict):
        raise ValueError(f"小程序 {name} 的 params 必须是对象。")
    if kind == "lisp":
        for pname, pspec in params.items():
            _check_param_spec(name, pname, pspec)
    locals_ = [str(x) for x in spec.get("locals") or []]
    lisp = ""
    if kind == "lisp":
        lsp = path.with_suffix(".lsp")
        if not lsp.exists():
            raise ValueError(f"小程序 {name} 缺少同名 LISP 文件 {lsp.name}")
        lisp = lsp.read_text(encoding="utf-8-sig")
        check_lisp_template(name, lisp, params, locals_)
    return {
        "name": name,
        "kind": kind,
        "title": str(spec.get("title") or name),
        "description": str(spec.get("description") or ""),
        "prompt": str(spec.get("prompt") or ""),
        "params": params,
        "examples": [str(x) for x in spec.get("examples") or []],
        "force_types": [str(x).upper() for x in spec.get("force_types") or []],
        "modify": bool(spec.get("modify", kind == "lisp")),
        "confirm": bool(spec.get("confirm", False)),
        "order": int(spec.get("order", 100)),
        "locals": locals_,
        "lisp": lisp,
        "file": path.name,
    }


def load_programs(builtin_names, folder=None):
    """读取整个指令集，返回按 order 排序的 {名称: 规格}；单个文件出错会抛出，避免带病运行。"""
    folder = Path(folder) if folder else PROGRAMS_DIR
    key = (str(folder), _dir_key(folder), tuple(sorted(builtin_names)))
    if _CACHE["key"] == key and _CACHE["programs"] is not None:
        return _CACHE["programs"]
    progs = {}
    for path in sorted(folder.glob("*.json")):
        spec = _load_one(path, builtin_names)
        if spec["name"] in progs:
            raise ValueError(f"指令集里有重名小程序：{spec['name']}")
        progs[spec["name"]] = spec
    missing = set(builtin_names) - set(progs)
    if missing:
        raise ValueError("指令集缺少内置动作的说明文件：" + "、".join(sorted(missing)))
    ordered = dict(sorted(progs.items(), key=lambda kv: (kv[1]["order"], kv[0])))
    _CACHE.update(key=key, programs=ordered)
    return ordered


def param_prompt(spec):
    """模板型小程序的参数格式说明（给 AI 看）。"""
    parts = []
    for pname, p in spec["params"].items():
        t = p["type"]
        if t == "enum":
            desc = " | ".join(f'"{c}"' for c in p["choices"])
        elif t == "color":
            desc = "ACI 颜色 1~256"
        elif t in ("number", "integer"):
            rng = ""
            if "min" in p or "max" in p:
                rng = f" {p.get('min', '')}~{p.get('max', '')}"
            desc = ("整数" if t == "integer" else "数值") + rng
        elif t == "boolean":
            desc = "true | false"
        else:
            desc = "字符串"
        extra = p.get("desc") or p.get("label") or ""
        opt = "" if p.get("required", True) else "，可省略"
        parts.append(f'"{pname}": {desc}' + (f"（{extra}{opt}）" if extra or opt else ""))
    return "{" + ", ".join(parts) + "}"


def validate_params(spec, raw_params, parse_color):
    """按 JSON 声明的类型校验并规范化模板型小程序的参数。"""
    out = {}
    for pname, p in spec["params"].items():
        val = raw_params.get(pname, p.get("default"))
        label = p.get("label") or pname
        if val is None or val == "":
            if p.get("required", True):
                raise ValueError(f"{spec['name']} 缺少参数 {pname}（{label}）。")
            continue
        t = p["type"]
        if t in ("number", "integer"):
            if isinstance(val, bool):
                raise ValueError(f"{spec['name']} 的 {label} 必须是数值。")
            try:
                num = float(val)
            except (TypeError, ValueError):
                raise ValueError(f"{spec['name']} 的 {label} 必须是数值：{val}")
            if t == "integer":
                if num != int(num):
                    raise ValueError(f"{spec['name']} 的 {label} 必须是整数：{val}")
                num = int(num)
            if "min" in p and num < p["min"]:
                raise ValueError(f"{spec['name']} 的 {label} 不能小于 {p['min']}：{num}")
            if "max" in p and num > p["max"]:
                raise ValueError(f"{spec['name']} 的 {label} 不能大于 {p['max']}：{num}")
            out[pname] = num
        elif t == "color":
            out[pname] = parse_color(val)
        elif t == "enum":
            sval = str(val).strip()
            choices = [str(c) for c in p["choices"]]
            match = next((c for c in choices if c.upper() == sval.upper()), None)
            if match is None:
                raise ValueError(f"{spec['name']} 的 {label} 只能是 {'/'.join(choices)}：{val}")
            out[pname] = match
        elif t == "boolean":
            if isinstance(val, bool):
                out[pname] = val
            else:
                out[pname] = str(val).strip().lower() in ("1", "true", "yes", "是")
        else:
            sval = str(val)
            if len(sval) > int(p.get("max_len", 200)):
                raise ValueError(f"{spec['name']} 的 {label} 过长。")
            out[pname] = sval
    return out


def render_lisp(spec, params, lisp_str, lisp_num):
    """把已校验参数以 LISP 字面量代入模板。"""
    def lit(m):
        pname = m.group(1)
        p = spec["params"][pname]
        val = params.get(pname)
        t = p["type"]
        if val is None:
            return "nil"
        if t == "number":
            return lisp_num(val)
        if t in ("integer", "color"):
            return str(int(val))
        if t == "boolean":
            return "T" if val else "nil"
        return lisp_str(val)
    return PLACEHOLDER_RE.sub(lit, spec["lisp"])


def format_params(spec, params):
    items = []
    for pname, p in spec["params"].items():
        if pname in params:
            items.append(f"{p.get('label') or pname}={params[pname]}")
    return "（" + "，".join(items) + "）" if items else ""
