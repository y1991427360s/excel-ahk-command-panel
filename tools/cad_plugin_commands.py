# -*- coding: utf-8 -*-
r"""自动登记 CAD 插件命令，供“AI 执行 CAD 指令”挑选调用。

来源优先级：
1. 插件项目自动生成的命令索引 `命令索引.md`（命令 / 文件 / 行号 / 功能 表格，由 gen_命令索引.py 维护）；
2. 索引不存在时直接扫描 `AA整合版本.lsp` 里的 (defun c:XXX ...)，用紧挨着的 ; 注释当功能说明。

插件新增命令后重新生成索引即可，本程序每次解析时按文件修改时间自动重读，无需改代码。
登记只是让 AI 知道“有哪些命令可用”；能否免确认执行仍由 cad_ai_command.py 的安全白名单决定。
"""
import json
import os
import re
from pathlib import Path

DEFAULT_PLUGIN_DIR = Path(r"D:\Syncthing\Oracle-Sync\LISP\ZW-auto_lisp")
INDEX_NAME = "命令索引.md"
MAIN_LSP_NAME = "AA整合版本.lsp"

ROW_RE = re.compile(r"^\|\s*`([^`]+)`\s*\|\s*([^|]*)\|\s*([^|]*)\|\s*(.*?)\s*\|\s*$")
DEFUN_RE = re.compile(r"\(defun\s+c:([^\s()]+)", re.I)
CMD_NAME_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,32}$")

# 需要用户在 CAD 里继续操作（拾取点、输入数值、弹窗等）的判断：
# 1) 分析 AA整合版本.lsp 源码：命令本体或它调用的辅助函数（最多追 5 层）里出现下列等待输入的函数；
# 2) 功能说明里出现下列明确的交互字眼（不含“输入/剪贴板”这类易误判的词）。
INPUT_FUNC_RE = re.compile(
    r"\((getpoint|getcorner|getstring|getreal|getint|getdist|getangle|getorient|getkword|"
    r"entsel|nentsel|nentselp|grread|load_dialog|start_dialog)\b", re.I)
INTERACTIVE_KEYWORDS = ("拾取", "点选", "逐根", "依次点", "连续点", "连续多次选择", "空回车", "拖动预览", "对话框")
TOP_DEFUN_RE = re.compile(r"^\(defun\s+([^\s()]+)", re.M | re.I)
CALL_RE = re.compile(r"\(([A-Za-z_:\-0-9*]+)")

_CACHE = {"key": None, "commands": None}


def cache_path():
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(base) / "AutoHotkeyPanel" / "cad-plugin-commands.json"


def analyze_interactive(text):
    """返回源码里会等待用户输入的命令名集合（大写，不含 c: 前缀）。"""
    starts = [(m.start(), m.group(1).lower()) for m in TOP_DEFUN_RE.finditer(text)]
    blocks = {}
    for i, (pos, name) in enumerate(starts):
        end = starts[i + 1][0] if i + 1 < len(starts) else len(text)
        blocks[name] = re.sub(r";[^\n]*", "", text[pos:end])
    memo = {}

    def waits(name, depth, seen):
        if name in memo:
            return memo[name]
        if name in seen or name not in blocks or depth > 5:
            return False
        seen.add(name)
        body = blocks[name]
        hit = bool(INPUT_FUNC_RE.search(body))
        if not hit:
            for callee in {c.lower() for c in CALL_RE.findall(body)}:
                if callee != name and not callee.startswith("c:") and callee in blocks and waits(callee, depth + 1, seen):
                    hit = True
                    break
        memo[name] = hit
        return hit

    return {n[2:].upper() for n in blocks if n.startswith("c:") and waits(n, 0, set())}


def keyword_interactive(desc):
    return any(k in (desc or "") for k in INTERACTIVE_KEYWORDS)


def plugin_dir():
    env = os.environ.get("CAD_PLUGIN_DIR", "").strip()
    return Path(env) if env else DEFAULT_PLUGIN_DIR


def _read(path):
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def parse_index_md(text):
    cmds = {}
    for line in text.splitlines():
        m = ROW_RE.match(line.strip())
        if not m:
            continue
        name = m.group(1).strip().upper()
        if not CMD_NAME_RE.match(name) or name in cmds:
            continue
        cmds[name] = {"name": name, "file": m.group(2).strip(), "desc": m.group(4).strip()}
    return cmds


def scan_lsp(text, file_name=MAIN_LSP_NAME):
    cmds = {}
    lines = text.splitlines()
    for i, line in enumerate(lines):
        for m in DEFUN_RE.finditer(line):
            name = m.group(1).strip().upper()
            if not CMD_NAME_RE.match(name) or name in cmds:
                continue
            desc = ""
            j = i - 1
            while j >= 0 and lines[j].strip().startswith(";"):
                c = lines[j].strip().lstrip(";").strip(" -=*")
                if c:
                    desc = c
                    break
                j -= 1
            cmds[name] = {"name": name, "file": file_name, "desc": desc}
    return cmds


def load_commands(folder=None, disk_cache=None):
    """返回 {命令名: {name, file, desc, interactive}}；按索引/主文件修改时间缓存（内存 + 磁盘）。
    找不到插件目录时返回空字典。"""
    use_default = folder is None
    folder = Path(folder) if folder else plugin_dir()
    index = folder / INDEX_NAME
    main = folder / MAIN_LSP_NAME
    src = index if index.exists() else (main if main.exists() else None)
    if src is None:
        return {}
    try:
        key = [str(src), src.stat().st_mtime_ns, main.stat().st_mtime_ns if main.exists() else 0]
    except OSError:
        return {}
    if _CACHE["key"] == key:
        return _CACHE["commands"]
    disk = Path(disk_cache) if disk_cache else (cache_path() if use_default else None)
    if disk is not None:
        try:
            cached = json.loads(disk.read_text(encoding="utf-8"))
            if cached.get("key") == key and isinstance(cached.get("commands"), dict):
                _CACHE.update(key=key, commands=cached["commands"])
                return cached["commands"]
        except (OSError, ValueError):
            pass
    try:
        main_text = _read(main) if main.exists() else ""
        cmds = parse_index_md(_read(index)) if src == index else scan_lsp(main_text)
    except OSError:
        cmds, main_text = {}, ""
    waiting = analyze_interactive(main_text) if main_text else set()
    for name, c in cmds.items():
        c["interactive"] = name in waiting or keyword_interactive(c["desc"])
    _CACHE.update(key=key, commands=cmds)
    if disk is not None:
        try:
            disk.parent.mkdir(parents=True, exist_ok=True)
            disk.write_text(json.dumps({"key": key, "commands": cmds}, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
    return cmds


def is_interactive(name, commands=None):
    cmds = commands if commands is not None else load_commands()
    c = cmds.get(str(name or "").strip().lstrip("._-").upper())
    return bool(c and c.get("interactive"))


def prompt_row(c, max_desc=0):
    desc = c["desc"] or "（无说明）"
    if max_desc and len(desc) > max_desc:
        desc = desc[:max_desc] + "…"
    tag = "【需交互】" if c.get("interactive") else ""
    return f"   - {c['name']}{tag}：{desc}"


def _grams(text):
    s = re.sub(r"\s+", "", str(text or "").lower())
    out = set()
    for i in range(len(s) - 1):
        g = s[i:i + 2]
        if re.search(r"[\u4e00-\u9fff]", g):
            out.add(g)
    return out


_STOP_GRAMS = {"选中", "所选", "对象", "文字", "指定", "选择", "一个", "其他", "然后", "全部", "所有", "改成", "执行"}


def pick_relevant(commands, instruction, limit=25, exclude=()):
    """按指令挑出相关插件命令：指令里直接写了命令名的最优先，其余按功能说明的中文双字重合度排序。"""
    text = str(instruction or "")
    upper = text.upper()
    want = _grams(text) - _STOP_GRAMS
    scored = []
    exclude = {str(x).upper() for x in exclude}
    for name, c in commands.items():
        if name in exclude:
            continue
        score = 0
        if re.search(r"(?<![A-Z0-9_])" + re.escape(name) + r"(?![A-Z0-9_])", upper) and re.search(r"[A-Z]", name):
            score += 100
        overlap = len(want & (_grams(c["desc"]) - _STOP_GRAMS))
        if overlap >= 2:
            score += overlap
        if score > 0:
            scored.append((score, name))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [commands[n] for _, n in scored[:limit]]
