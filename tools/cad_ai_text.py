# -*- coding: utf-8 -*-
"""CAD 文字批量复制改写：AI 只出替换规则，展开和校验由本脚本完成。

输入是中望 QW2 导出的“x,y 文字”：一份模板、一份参照表（可空）、一段要求。
AI 返回 JSON 规则，本脚本逐份套用，输出同样的“x,y 文字”，由中望 QW2P 写回图纸。
这样几百上千行文字不经 AI 重打，不会出现漏行、抄错坐标；校验不过时带着错误重问一次。

用法：
  python cad_ai_text.py --template t.txt --table a.txt --request r.txt --out o.txt --report p.txt
  python cad_ai_text.py --template t.txt --rules rules.json --out o.txt --report p.txt   # 不调用 AI
退出码：0 成功；1 校验不通过（report 里有原因）；2 AI 调用或参数错误。
"""
import argparse
import base64
import configparser
import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import time
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

LINE_RE = re.compile(r"^\s*(-?\d+(?:\.\d*)?),(-?\d+(?:\.\d*)?) (.*)$")
AI_TIMEOUT_SECONDS = 180
OFFSET_GAP_ROWS = 2
# 带思考的模型会把额度先花在思考上，上限要留够；个别接口不接受大值时退回 ANTHROPIC_MIN_TOKENS
ANTHROPIC_MAX_TOKENS = 32000
ANTHROPIC_MIN_TOKENS = 8192
TABLE_ROW_TOLERANCE = 0.3
DEFAULT_REQUEST = "模板复制成参照表的每一行一份，模板里的占位符和待定文字按表头含义换成这一行的值。"
AGY_DEFAULT_MODEL = "gemini-4-hydrogen-medium"
CONFIG_PATH = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "AutoHotkeyPanel" / "cad-ai-config.ini"
PROVIDER_DEFAULTS = {
    "antigravity": {"label": "Antigravity 常驻", "base_url": "", "model": AGY_DEFAULT_MODEL},
    "claude_code": {"label": "Claude Code 登录", "base_url": "", "model": "sonnet"},
    "anthropic": {"label": "Anthropic 兼容接口", "base_url": "https://api.anthropic.com", "model": "claude-sonnet-5-5"},
    "openai": {"label": "OpenAI 兼容接口", "base_url": "https://api.openai.com/v1", "model": ""},
}

SYSTEM_PROMPT = """你是电气二次图纸的文字批量处理助手。用户给出一份模板文字、一张参照表和修改要求，模板要复制多份，每份按参照表的一行改写。

你不重打文字，只输出一个 JSON 规则对象，由程序逐份套用。禁止调用任何工具、命令或读写文件，只输出 JSON，不要代码块，不要解释。

JSON 格式（两种模式二选一，参照表规整时**优先模式 A**，输出极短、速度最快）：

模式 A（参照表每行列数相同、无合并单元格时优先使用，**不要**抄写 copies）：
{
  "has_header": true,
  "columns": ["变量名1", "变量名2"],
  "label_col": 0,
  "rules": [
    {"find": "要替换的字面文字", "replace": "含 {变量名} 的新文字"},
    {"regex": "Python 正则", "replace": "含 {变量名} 的新文字，可用 \\\\1"}
  ],
  "must_not_remain": ["改完后任何一行都不允许再匹配的 Python 正则"],
  "conditions": [],
  "offset": null,
  "notes": []
}
说明：columns 长度必须等于参照表列数，用不上的列填 null；若参照表第一行本身就是数据（无表头），has_header 填 false。程序会自动把参照表全部行展开为 copies。

模式 B（无参照表，或参照表有合并单元格/各行列数不一致时使用）：
{
  "copies": [{"label": "这一份的名字", "vars": {"变量名": "值"}}],
  "rules": [
    {"find": "要替换的字面文字", "replace": "含 {变量名} 的新文字"},
    {"regex": "Python 正则", "replace": "含 {变量名} 的新文字，可用 \\\\1"}
  ],
  "must_not_remain": ["改完后任何一行都不允许再匹配的 Python 正则"],
  "conditions": [],
  "offset": null,
  "notes": []
}

要求：
1. 模板给的是去重后的文字，每行一条。参照表是整理好的表格，第一行是表头，单元格用制表符或“|”分隔。
2. 单元格写在“y=数值：”后面时，表示图纸里同一行的文字，从左到右排列。某行的单元格比其他行多，或者某行只有几个单元格，多出来的就是合并单元格：它只出现一次，纵坐标在它跨越的若干行的中间，要分配给它跨越的每一行。例如 5 行一组时它在第 3 行，每组的合并单元格各管一组。
3. copies 的份数和顺序与参照表的数据行一一对应。值照抄表格原文，不要改写、补零或去零。
4. 占位符的范围要写准：同一符号在模板里可能既是占位符又是普通文字。例如 # 在“11ZL-#”里是占位符，在“至1-1#直流馈线柜”里是普通文字，这时要用带上下文的正则，不能全局替换。
5. rules 按顺序作用在每一行上，已被替换出来的文字不会再被后面的规则改动，所以不用担心变量值里的 # 或 * 被二次替换。
6. 占位符改完不得残留，把它们写进 must_not_remain。
7. offset 是相邻两份之间的 [dx, dy] 偏移；要求里没有说就写 null，程序默认向下依次排列。
8. 用户要求与参照表有出入，或者看不准时，按最合理的理解写规则，并在 notes 里说明。
9. 用户的要求可能只有一句话。这时根据表头判断对应关系：表头是 * 或 # 这类符号时，就是模板里同样的占位符；表头是名称时，替换模板里表示同一含义的文字，例如“开关柜名称”对应“35kV 风机回路进线柜+备用柜”，“本段母线保护柜”对应“1(2)#35kV母线保护柜”，“本段母线PT”对应“本段母线PT柜”里的“本段母线PT”。没有对应列的文字保持不变。
10. 参照表的每一列都要在模板里找到要替换的地方。列名是符号时，模板里有这个符号的文字就是替换位置，哪怕只出现在个别文字里。确实用不上的列不要放进 vars，并写进 notes。
11. 判断清楚后立即输出，不要反复推敲；不确定的写进 notes。
12. 要求里说某条电缆（某行）“仅适用于 / 只用于 / 只有”某些份，或“不适用于 / 不用于 / 去掉”某些份时，写进 conditions，由程序删去整行（模板里同一 y 坐标的全部文字），不要写进 notes 让人手动删：
    {"row": "匹配模板原文某一条文字的 Python 正则，如 ^\\*-103$", "keep_for": ["份名", ...]}   只在这些份里保留这一行
    {"row": "...", "drop_for": ["份名", ...]}   在这些份里删去这一行
    份名必须与参照表标签列（模式 A 的 label_col，模式 B 的 label）的原文完全一致；也可用 keep_regex / drop_regex 写一个匹配份名的正则。row 写替换前的模板原文。删掉的行下面的文字默认上移补齐；要求里说留空、不要上移时，在该条件里加 "compact": false。"""


IMAGE_PROMPT = """你负责把图片里的表格逐字转写成纯文本。只输出表格本身，不要解释，不要代码块。

要求：
1. 第一行是表头，之后每行一条记录，列之间用制表符分隔。
2. 合并单元格的内容填到它跨越的每一行，不留空。
3. 文字照抄，不改写、不补零、不去零，# 和 * 等符号保留原样。注意区分 U 和 V、0 和 O、1 和 I。
4. 看不清的字写成 [?]，不要猜。"""
IMAGE_MAX_BYTES = 3750000


class ValidationFailure(Exception):
    def __init__(self, errors):
        super().__init__("\n".join(errors))
        self.errors = errors


def read_text(path):
    return Path(path).read_text(encoding="utf-8-sig")


def parse_template(text):
    items = []
    errors = []
    for number, raw in enumerate(text.splitlines(), 1):
        if not raw.strip():
            continue
        match = LINE_RE.match(raw)
        if not match:
            errors.append(f"第 {number} 行不是“x,y 文字”格式：{raw[:40]}")
            continue
        items.append((float(match[1]), float(match[2]), match[3]))
    if errors:
        raise ValidationFailure(errors)
    if not items:
        raise ValidationFailure(["模板是空的。"])
    return items


def default_offset(items):
    """默认向下排列：相邻两份之间空出 2 倍最常见的行距（忽略同一行左右列微小 Y 偏差）。"""
    ys = sorted({item[1] for item in items}, reverse=True)
    row_ys = []
    for y in ys:
        if not row_ys or row_ys[-1] - y > 0.5:
            row_ys.append(y)
    gaps = [round(a - b, 2) for a, b in zip(row_ys, row_ys[1:])]
    pitch = max(set(gaps), key=gaps.count) if gaps else 10.0
    return [0.0, -round(ys[0] - ys[-1] + pitch * OFFSET_GAP_ROWS, 2)]


def fill_vars(template, variables):
    def replace(match):
        name = match[1]
        return variables[name] if name in variables else match[0]
    return re.sub(r"\{([^{}]+)\}", replace, template)


def apply_rule(segments, rule, variables, hits):
    """segments 是 [(文字, 是否已替换)]，已替换的部分不再参与后面的规则。"""
    replacement = rule.get("replace", "")
    if "regex" in rule:
        pattern = re.compile(rule["regex"])
        # 先展开分组再填变量，否则 \1 紧跟变量值 05 会被读成 \105
        expand = lambda match: fill_vars(match.expand(replacement), variables)
    else:
        pattern = re.compile(re.escape(rule["find"]))
        expand = lambda match: fill_vars(replacement, variables)

    result = []
    for text, frozen in segments:
        if frozen:
            result.append((text, True))
            continue
        position = 0
        for match in pattern.finditer(text):
            if match.end() == match.start():
                continue
            if match.start() > position:
                result.append((text[position:match.start()], False))
            result.append((expand(match), True))
            position = match.end()
            hits[0] += 1
        if position < len(text):
            result.append((text[position:], False))
    return result


def rewrite_line(text, rules, variables, rule_hits):
    segments = [(text, False)]
    for index, rule in enumerate(rules):
        segments = apply_rule(segments, rule, variables, rule_hits[index])
    return "".join(part for part, _ in segments)


MERGE_SNAP_TOLERANCE = 0.35


def group_rows_by_y(cells):
    """cells: [(y, x, text)]，按 y 从上到下分行（容差为行距的 TABLE_ROW_TOLERANCE 倍）。返回 [(y, [cell...])]。"""
    ys = sorted({c[0] for c in cells}, reverse=True)
    gaps = sorted(a - b for a, b in zip(ys, ys[1:]) if a - b > 0.05)
    pitch = gaps[len(gaps) // 2] if gaps else 1.0
    grouped = []
    for c in sorted(cells, key=lambda item: -item[0]):
        if grouped and grouped[-1][0] - c[0] <= pitch * TABLE_ROW_TOLERANCE:
            grouped[-1][1].append(c)
        else:
            grouped.append((c[0], [c]))
    return grouped


def _row_index(y, base_ys):
    """把 y 换算成以数据行为单位的小数行号（base_ys 从上到下递减，0 为第一行），两端按相邻行距外推。"""
    n = len(base_ys)
    if n == 1:
        return 0.0
    if y >= base_ys[0]:
        return (base_ys[0] - y) / (base_ys[0] - base_ys[1])
    if y <= base_ys[-1]:
        return n - 1 + (base_ys[-1] - y) / (base_ys[-2] - base_ys[-1])
    for i in range(n - 1):
        if base_ys[i] >= y >= base_ys[i + 1]:
            return i + (base_ys[i] - y) / (base_ys[i] - base_ys[i + 1])
    return 0.0


def _snap(value):
    r = round(value)
    return r if abs(value - r) <= MERGE_SNAP_TOLERANCE else None


def rebuild_merged_coord_table(cells):
    """坐标表（QW2 的“x,y 文字”）含合并单元格时，按坐标展开成规整二维表。

    思路：最上面一行是表头，定列数；所有文字的 x 按最大的若干个间隙切成同样多的列；
    文字最多的列定数据行；其余列里，合并单元格的文字在它跨越的若干行中间，
    从第一行往下推：跨度终点 = 2 × 中心行号 − 起点，取整后作为下一格的起点。
    返回 (rows, 合并单元格数, 说明)；无法可靠还原时 rows 为 None，说明写原因。
    """
    grouped = group_rows_by_y(cells)
    if len(grouped) < 3:
        return None, 0, "行数太少"
    header = sorted(grouped[0][1], key=lambda c: c[1])
    width = len(header)
    if width < 2:
        return None, 0, "表头只有一列"
    xs = sorted({c[1] for c in cells})
    if len(xs) < width:
        return None, 0, "文字的横坐标种类少于表头列数"
    gaps = sorted(((xs[i + 1] - xs[i], i) for i in range(len(xs) - 1)), reverse=True)[:width - 1]
    cuts = sorted((xs[i] + xs[i + 1]) / 2 for _, i in gaps)

    def column_of(x):
        return sum(1 for cut in cuts if x > cut)

    if sorted(column_of(c[1]) for c in header) != list(range(width)):
        return None, 0, "表头各格与按横坐标分出的列对不上"
    body = [c for _, row in grouped[1:] for c in row]
    columns = [[] for _ in range(width)]
    for c in body:
        columns[column_of(c[1])].append(c)
    key = max(range(width), key=lambda k: len(columns[k]))
    key_rows = group_rows_by_y(columns[key])
    if any(len(row) != 1 for _, row in key_rows):
        return None, 0, f"第 {key + 1} 列同一行里有多段文字"
    base_ys = [sum(c[0] for c in row) / len(row) for _, row in key_rows]
    n = len(base_ys)
    if n < 2:
        return None, 0, "数据行太少"
    pitches = sorted(a - b for a, b in zip(base_ys, base_ys[1:]))
    median = pitches[len(pitches) // 2]
    if median <= 0 or any(p < median * 0.6 or p > median * 1.6 for p in pitches):
        return None, 0, f"第 {key + 1} 列的行距不均匀，可能有空行或合并格"
    rows = [[""] * width for _ in range(n)]
    for _, row in key_rows:
        rows[round(_row_index(row[0][0], base_ys))][key] = row[0][2]
    merged = 0
    for k in range(width):
        if k == key or not columns[k]:
            continue
        col = sorted(columns[k], key=lambda c: -c[0])
        centers = [_row_index(c[0], base_ys) for c in col]
        spans = []
        start = 0
        ok = True
        for center in centers:
            end = _snap(2 * center - start)
            if end is None or end < start or end > n - 1:
                ok = False
                break
            spans.append((start, end))
            start = end + 1
        if not ok or start != n:
            # 不能从头到尾连续覆盖：只接受每格都正好落在某一行上的情况（中间有空格）
            singles = [_snap(center) for center in centers]
            if any(s is None or s < 0 or s > n - 1 for s in singles) or len(set(singles)) != len(singles):
                return None, 0, f"第 {k + 1} 列（{header[k][2]}）的合并单元格跨度无法确定"
            spans = [(s, s) for s in singles]
        for (a, b), c in zip(spans, col):
            if b > a:
                merged += 1
            for r in range(a, b + 1):
                rows[r][k] = c[2]
    table = [[c[2] for c in header]] + rows
    return table, merged, f"参照表含 {merged} 个合并单元格，已按坐标展开为 {n} 行 × {width} 列（第一行为表头）。"


def parse_regular_table(table, info=None):
    """若参照表每行列数一致（坐标表、制表符表或 | 表格），返回二维列表 [[c0, c1, ...], ...]；否则返回 None。
    坐标表含合并单元格时先按坐标展开；info（dict）会写入 note 说明展开结果或无法展开的原因。"""
    text = (table or "").strip()
    if not text:
        return None
    raw_lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(raw_lines) < 2:
        return None
    # 1) 坐标表（x,y 文字）
    cells = []
    all_coord = True
    for line in raw_lines:
        m = LINE_RE.match(line)
        if not m:
            all_coord = False
            break
        cells.append((float(m[2]), float(m[1]), m[3]))
    if all_coord and cells:
        grouped = group_rows_by_y(cells)
        rows = [[c[2] for c in sorted(row, key=lambda item: item[1])] for _, row in grouped]
        if len(rows) >= 2 and any(len(r) != len(rows[0]) for r in rows):
            merged_rows, _, note = rebuild_merged_coord_table(cells)
            if info is not None:
                info["note"] = note if merged_rows else f"参照表列数不一致，未能按坐标展开合并单元格（{note}），改由 AI 判断，请重点核对。"
            if merged_rows:
                return merged_rows
    else:
        # 2) 制表符或 | 分隔表
        sep = "\t" if any("\t" in ln for ln in raw_lines) else ("|" if all("|" in ln for ln in raw_lines) else None)
        if not sep:
            return None
        rows = []
        for ln in raw_lines:
            if sep == "|" and re.fullmatch(r"[|:\-\s]+", ln.strip()):
                continue
            parts = ln.strip("|").split("|") if sep == "|" else ln.split("\t")
            rows.append([p.strip() for p in parts])
    if len(rows) < 2:
        return None
    width = len(rows[0])
    if width < 1 or any(len(r) != width for r in rows):
        return None
    return rows


def materialize_copies(plan, table_rows):
    """当 AI 返回模式 A（columns + has_header）时，由脚本把规整参照表极速展开为 copies。"""
    if plan.get("copies") or not plan.get("columns") or not table_rows:
        return plan
    columns = plan.get("columns")
    width = len(table_rows[0])
    if not isinstance(columns, list) or len(columns) != width:
        raise ValidationFailure([f"columns 长度（{len(columns) if isinstance(columns, list) else '无效'}）与参照表列数（{width}）不一致。"])
    has_header = bool(plan.get("has_header", True))
    data_rows = table_rows[1:] if has_header else table_rows
    if not data_rows:
        raise ValidationFailure(["参照表去掉表头后没有数据行。"])
    label_col = plan.get("label_col")
    copies = []
    for idx, row in enumerate(data_rows, 1):
        vars_dict = {}
        for col, val in zip(columns, row):
            if col is not None and str(col).strip():
                vars_dict[str(col).strip()] = val
        if isinstance(label_col, int) and 0 <= label_col < len(row):
            label = row[label_col]
        else:
            label = next(iter(vars_dict.values()), f"第{idx}份")
        copies.append({"label": label, "vars": vars_dict})
    out = dict(plan)
    out["copies"] = copies
    return out


def template_row_keys(items):
    """把模板按 y 分行（相差 0.5 以内算同一行），返回 (每条文字的行号, 各行 y 从上到下)。"""
    ys = sorted({item[1] for item in items}, reverse=True)
    row_ys = []
    for y in ys:
        if not row_ys or row_ys[-1] - y > 0.5:
            row_ys.append(y)
    keys = []
    for _, y, _ in items:
        keys.append(min(range(len(row_ys)), key=lambda i: abs(row_ys[i] - y)))
    return keys, row_ys


def resolve_conditions(items, plan, copies):
    """把 conditions 换算成每份要删的模板行号集合，并返回 (每份删行集合, 是否上移, 报告文字, 错误)。"""
    conditions = plan.get("conditions") or []
    labels = [str(c.get("label", "")) for c in copies]
    keys, row_ys = template_row_keys(items)
    drops = [set() for _ in copies]
    compact = [True for _ in copies]
    notes, errors = [], []
    if not isinstance(conditions, list):
        return drops, compact, notes, ["conditions 必须是数组。"]
    for cond in conditions:
        desc = json.dumps(cond, ensure_ascii=False)
        if not isinstance(cond, dict) or not cond.get("row"):
            errors.append(f"条件缺少 row：{desc}")
            continue
        try:
            row_re = re.compile(cond["row"])
        except re.error as err:
            errors.append(f"条件 row 正则无效：{cond['row']}（{err}）")
            continue
        rows = sorted({keys[i] for i, item in enumerate(items) if row_re.search(item[2])})
        if not rows:
            errors.append(f"条件 row 没有匹配到模板里的任何文字：{cond['row']}")
            continue
        modes = [k for k in ("keep_for", "drop_for", "keep_regex", "drop_regex") if cond.get(k)]
        if len(modes) != 1:
            errors.append(f"条件必须且只能写 keep_for / drop_for / keep_regex / drop_regex 之一：{desc}")
            continue
        mode = modes[0]
        if mode.endswith("_for"):
            wanted = [str(v) for v in (cond[mode] if isinstance(cond[mode], list) else [cond[mode]])]
            missing = [w for w in wanted if w not in labels]
            if missing:
                errors.append(f"条件里的份名在参照表里找不到：{'、'.join(missing)}（份名要与标签列原文一致）")
                continue
            hit = [lab in wanted for lab in labels]
        else:
            try:
                lab_re = re.compile(cond[mode])
            except re.error as err:
                errors.append(f"条件 {mode} 正则无效：{cond[mode]}（{err}）")
                continue
            hit = [bool(lab_re.search(lab)) for lab in labels]
            if not any(hit):
                errors.append(f"条件 {mode} 没有匹配任何一份：{cond[mode]}")
                continue
        keep = mode.startswith("keep")
        dropped = []
        for n, h in enumerate(hit):
            if h != keep:
                drops[n].update(rows)
                dropped.append(labels[n])
                if cond.get("compact") is False:
                    compact[n] = False
        sample = "、".join(dict.fromkeys(items[i][2] for i, k in enumerate(keys) if k == rows[0]))
        kept = len(copies) - len(dropped)
        notes.append(f"{cond['row']}（{len(rows)} 行，如“{sample[:40]}”）：保留 {kept} 份，删去 {len(dropped)} 份"
                     + (f"：{'、'.join(dropped)}" if 0 < len(dropped) <= 12 else ""))
    return drops, compact, notes, errors


def row_shifts(row_ys, dropped):
    """删去若干行后，每行需要上移的距离：被删行占用的高度取它与上一行的间距（第一行取与下一行的间距）。"""
    heights = []
    for i, y in enumerate(row_ys):
        if i > 0:
            heights.append(row_ys[i - 1] - y)
        else:
            heights.append(row_ys[0] - row_ys[1] if len(row_ys) > 1 else 0.0)
    shifts, acc = [], 0.0
    for i in range(len(row_ys)):
        shifts.append(acc)
        if i in dropped:
            acc += heights[i]
    return shifts


def expand(items, plan, table_rows=None):
    plan = materialize_copies(plan, table_rows)
    copies = plan.get("copies") or []
    rules = plan.get("rules") or []
    forbidden = plan.get("must_not_remain") or []
    errors = []

    if not copies:
        errors.append("规则里没有 copies。")
    if not rules:
        errors.append("规则里没有 rules。")
    for rule in rules:
        if not ("find" in rule or "regex" in rule) or "replace" not in rule:
            errors.append(f"规则缺少 find/regex 或 replace：{json.dumps(rule, ensure_ascii=False)}")
        if "regex" in rule:
            try:
                re.compile(rule["regex"])
            except re.error as err:
                errors.append(f"正则无效：{rule['regex']}（{err}）")
    used_names = set()
    for rule in rules:
        used_names |= set(re.findall(r"\{([^{}]+)\}", rule.get("replace", "")))
    for number, copy in enumerate(copies, 1):
        missing = used_names - set((copy.get("vars") or {}).keys())
        if missing:
            errors.append(f"第 {number} 份缺少变量：{'、'.join(sorted(missing))}")
    # 从参照表取了值却没有规则用它，多半是漏了替换，比如 11ZL-# 原样留下
    unused = set().union(*[set((copy.get("vars") or {}).keys()) for copy in copies]) - used_names if copies else set()
    if unused:
        errors.append(f"这些变量没有任何规则用到，模板里对应的文字没有替换：{'、'.join(sorted(unused))}")
    drops, compact, cond_notes, cond_errors = resolve_conditions(items, plan, copies) if copies else ([], [], [], [])
    errors.extend(cond_errors)
    if errors:
        raise ValidationFailure(errors)
    plan["_condition_notes"] = cond_notes

    offset = plan.get("offset") or default_offset(items)
    keys, row_ys = template_row_keys(items)
    rule_hits = [[0] for _ in rules]
    output = []
    for number, copy in enumerate(copies):
        variables = {key: str(value) for key, value in copy["vars"].items()}
        shifts = row_shifts(row_ys, drops[number]) if compact[number] else [0.0] * len(row_ys)
        for (x, y, text), key in zip(items, keys):
            if key in drops[number]:
                continue
            new_text = rewrite_line(text, rules, variables, rule_hits)
            output.append((x + offset[0] * number, y + shifts[key] + offset[1] * number, new_text, copy.get("label", "")))

    for index, rule in enumerate(rules):
        if rule_hits[index][0] == 0:
            errors.append(f"规则一次也没有命中：{rule.get('find') or rule.get('regex')}")
    check_patterns = list(forbidden)
    # 仅对 find 字面量本身含 * 的规则自动检查该字面量是否残留（不碰 regex 量词如 .*，也不误杀 3*2.5 等正常截面）
    var_values = [str(v) for c in copies for v in (c.get("vars") or {}).values()]
    for rule in rules:
        lit = rule.get("find")
        if lit and "*" in lit and not any(lit in v for v in var_values):
            pat = re.escape(lit)
            if pat not in check_patterns:
                check_patterns.append(pat)
    for pattern in check_patterns:
        try:
            regex = re.compile(pattern)
        except re.error as err:
            errors.append(f"must_not_remain 正则无效：{pattern}（{err}）")
            continue
        leftovers = [row[2] for row in output if regex.search(row[2])]
        if leftovers:
            errors.append(f"改完仍有 {len(leftovers)} 行匹配 {pattern}，例如：{leftovers[0]}")
    if errors:
        raise ValidationFailure(errors)
    return output, offset, [hit[0] for hit in rule_hits]


def extract_json(text):
    # 部分 OpenAI 兼容模型会把思考过程写在 <think> 里，其中也可能出现花括号
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("AI 没有返回 JSON。")
    return json.loads(text[start:end + 1])


def find_claude():
    found = shutil.which("claude")
    if found:
        return found
    fallback = Path.home() / ".local" / "bin" / "claude.exe"
    if fallback.exists():
        return str(fallback)
    raise RuntimeError("找不到 claude 命令，请确认 Claude Code 已安装并登录。")


def dpapi_decrypt(encoded):
    """解开面板用 CryptProtectData 加密的 API Key；只有同一台电脑的同一账户能解开。"""
    class Blob(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.POINTER(ctypes.c_char))]

    raw = base64.b64decode(encoded)
    buffer = ctypes.create_string_buffer(raw, len(raw))
    source = Blob(len(raw), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    target = Blob()
    if not ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
        raise RuntimeError("API Key 解密失败，请在“AI 设置”里重新填写。")
    try:
        return ctypes.string_at(target.data, target.size).decode("utf-8")
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(target.data, ctypes.c_void_p))


def load_settings(path, engine_section=None, engine_override=""):
    parser = configparser.RawConfigParser()
    if Path(path).exists():
        parser.read(path, encoding="utf-16")
    ov = (engine_override or "").strip().lower()
    if not ov and engine_section:
        ov = parser.get(engine_section, "engine", fallback="api").strip().lower()
    if ov == "antigravity":
        agy_model = parser.get("antigravity", "model", fallback="").strip() or AGY_DEFAULT_MODEL
        return {
            "provider": "antigravity",
            "base_url": "",
            "model": agy_model,
            "api_key": "",
        }
    provider = parser.get("general", "provider", fallback="claude_code")
    if provider not in PROVIDER_DEFAULTS:
        raise RuntimeError(f"未知的接口类型：{provider}")
    defaults = PROVIDER_DEFAULTS[provider]
    encrypted = parser.get(provider, "api_key_dpapi", fallback="")
    return {
        "provider": provider,
        "base_url": parser.get(provider, "base_url", fallback="").strip() or defaults["base_url"],
        "model": parser.get(provider, "model", fallback="").strip() or defaults["model"],
        "api_key": dpapi_decrypt(encrypted) if encrypted else "",
    }


def describe_settings(settings):
    label = PROVIDER_DEFAULTS[settings["provider"]]["label"]
    return f"{label} · {settings['model']}"


def has_version_path(url):
    return re.search(r"/v\d+[a-z0-9]*$", urllib.parse.urlsplit(url).path) is not None


def anthropic_endpoint(base_url):
    url = base_url.rstrip("/")
    if url.endswith("/messages"):
        return url
    return url + ("/messages" if has_version_path(url) else "/v1/messages")


def openai_endpoint(base_url):
    url = base_url.rstrip("/")
    if url.endswith("/chat/completions"):
        return url
    # 只有域名时补 /v1；带路径的中转地址按用户填写的来
    if not urllib.parse.urlsplit(url).path.strip("/"):
        url += "/v1"
    return url + "/chat/completions"


def post_json(url, headers, payload, secret):
    def hide(text):
        return text.replace(secret, "***") if secret else text

    request = urllib.request.Request(url, json.dumps(payload).encode("utf-8"), method="POST", headers={
        "Content-Type": "application/json", "User-Agent": "cad-ai-text/1.0", **headers})
    try:
        with urllib.request.urlopen(request, timeout=AI_TIMEOUT_SECONDS) as response:
            body = response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", "replace").strip()
        raise RuntimeError(f"接口返回 HTTP {err.code}（{url}）：{hide(detail)[:500]}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as err:
        raise RuntimeError(f"连接失败（{url}）：{hide(str(getattr(err, 'reason', err)))}") from None
    try:
        return json.loads(body)
    except ValueError:
        raise RuntimeError(f"接口返回的不是 JSON，请检查请求地址（{url}）：{hide(body)[:200]}") from None


def _thinking_rejected(err):
    """接口不认识 thinking 参数时（HTTP 400 且报错提到 thinking），去掉该参数重发。"""
    text = str(err)
    return "HTTP 400" in text and "thinking" in text.lower()


def _usage_meta(usage, elapsed):
    usage = usage or {}
    details = usage.get("output_tokens_details") or usage.get("completion_tokens_details") or {}
    return {
        "elapsed": round(elapsed, 2),
        "input_tokens": usage.get("input_tokens", usage.get("prompt_tokens")),
        "output_tokens": usage.get("output_tokens", usage.get("completion_tokens")),
        "thinking_tokens": details.get("thinking_tokens", details.get("reasoning_tokens")),
    }


def describe_usage(meta):
    """给报告用的一行：思考了多少、输出多少（接口没返回就不写）。"""
    if not meta or meta.get("output_tokens") is None:
        return ""
    think = meta.get("thinking_tokens")
    think_txt = "已关闭思考" if meta.get("thinking_off") and not think else (f"思考 {think} 词元" if think else "未思考")
    return f"（{think_txt}，输出 {meta['output_tokens']} 词元）"


def ask_anthropic_ex(prompt, settings, system):
    """返回 (文字, 用量信息)。settings["thinking"] == "disabled" 时请求关闭模型思考（DeepSeek 等支持），
    接口不认识该参数则自动去掉重发。"""
    want_off = settings.get("thinking") == "disabled"

    def send(max_tokens, thinking_off):
        payload = {"model": settings["model"], "max_tokens": max_tokens, "system": system,
                   "messages": [{"role": "user", "content": prompt}]}
        if thinking_off:
            payload["thinking"] = {"type": "disabled"}
        return post_json(anthropic_endpoint(settings["base_url"]),
                         {"x-api-key": settings["api_key"], "anthropic-version": "2023-06-01"},
                         payload, settings["api_key"])

    t0 = time.time()
    max_tokens, thinking_off = ANTHROPIC_MAX_TOKENS, want_off
    for _ in range(3):
        try:
            result = send(max_tokens, thinking_off)
            break
        except RuntimeError as err:
            if thinking_off and _thinking_rejected(err):
                thinking_off = False
            elif max_tokens != ANTHROPIC_MIN_TOKENS and "HTTP 400" in str(err) and "max_tokens" in str(err):
                max_tokens = ANTHROPIC_MIN_TOKENS
            else:
                raise
    if result.get("stop_reason") == "max_tokens":
        # ValueError 由 plan_with_ai 重问一次
        raise ValueError("AI 输出超过长度上限，规则不完整。")
    text = "".join(block.get("text", "") for block in result.get("content", []) if block.get("type") == "text")
    meta = _usage_meta(result.get("usage"), time.time() - t0)
    meta["thinking_off"] = thinking_off
    return text, meta


def ask_anthropic(prompt, settings, system):
    return ask_anthropic_ex(prompt, settings, system)[0]


def ask_openai_ex(prompt, settings, system):
    """返回 (文字, 用量信息)；关闭思考的处理同 ask_anthropic_ex。"""
    thinking_off = settings.get("thinking") == "disabled"

    def send(off):
        payload = {"model": settings["model"],
                   "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}
        if off:
            payload["thinking"] = {"type": "disabled"}
        return post_json(openai_endpoint(settings["base_url"]),
                         {"Authorization": "Bearer " + settings["api_key"]}, payload, settings["api_key"])

    t0 = time.time()
    try:
        result = send(thinking_off)
    except RuntimeError as err:
        if not (thinking_off and _thinking_rejected(err)):
            raise
        thinking_off = False
        result = send(False)
    choices = result.get("choices") or []
    if not choices:
        raise RuntimeError(f"接口没有返回 choices：{json.dumps(result, ensure_ascii=False)[:300]}")
    if choices[0].get("finish_reason") == "length":
        raise ValueError("AI 输出超过长度上限，规则不完整。")
    content = choices[0].get("message", {}).get("content") or ""
    if isinstance(content, list):
        content = "".join(part.get("text", "") for part in content)
    meta = _usage_meta(result.get("usage"), time.time() - t0)
    meta["thinking_off"] = thinking_off
    return content, meta


def ask_openai(prompt, settings, system):
    return ask_openai_ex(prompt, settings, system)[0]


def read_image(path):
    data = Path(path).read_bytes()
    if len(data) > IMAGE_MAX_BYTES:
        raise RuntimeError("图片超过 3.75MB，请裁剪或缩小后再试。")
    if data.startswith(b"\x89PNG"):
        return data, "image/png", "png"
    if data.startswith(b"\xff\xd8"):
        return data, "image/jpeg", "jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return data, "image/webp", "webp"
    raise RuntimeError("只支持 PNG、JPG、WEBP 图片。")


def ask_image(path, settings):
    if settings["provider"] == "antigravity":
        raise RuntimeError("图片识别请切回“原有 API”（OpenAI / Anthropic 兼容或 Claude Code）。")
    data, media_type, extension = read_image(path)
    instruction = "转写这张图片里的表格。"
    if settings["provider"] == "claude_code":
        with tempfile.TemporaryDirectory(prefix="cad-ai-image-") as folder:
            target = Path(folder) / f"table.{extension}"
            target.write_bytes(data)
            return ask_claude_code(f"{instruction}图片文件：{target}", settings["model"], IMAGE_PROMPT, "Read", folder)
    encoded = base64.b64encode(data).decode("ascii")
    if settings["provider"] == "anthropic":
        content = [{"type": "image", "source": {"type": "base64", "media_type": media_type, "data": encoded}},
                   {"type": "text", "text": instruction}]
    else:
        content = [{"type": "text", "text": instruction},
                   {"type": "image_url", "image_url": {"url": f"data:{media_type};base64,{encoded}"}}]
    return ask_ai(content, settings, IMAGE_PROMPT)


def clean_table(text):
    """收拾模型的输出：去掉思考段和代码块，Markdown 表格转成制表符。"""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("```") or re.fullmatch(r"[|:\-\s]+", line):
            continue
        if "\t" not in line and "|" in line:
            line = "\t".join(cell.strip() for cell in line.strip("|").split("|"))
        rows.append(line)
    return rows


def table_report(rows):
    counts = [len(row.split("\t")) for row in rows]
    columns = max(set(counts), key=counts.count)
    lines = [f"已识别 {len(rows) - 1} 行数据、{columns} 列，已填入参照表。图片识别可能认错字，请逐项核对后再让 AI 处理。"]
    unclear = sum(row.count("[?]") for row in rows)
    if unclear:
        lines.append(f"有 {unclear} 处看不清，已标成 [?]，请手动改正。")
    uneven = [number for number, count in enumerate(counts, 1) if count != columns]
    if uneven:
        lines.append("这些行的列数不一致，可能漏了合并单元格：第 " + "、".join(map(str, uneven)) + " 行。")
    return "\r\n".join(lines)


def ask_ai_ex(prompt, settings, system=SYSTEM_PROMPT, channel="text", reset=False):
    provider = settings["provider"]
    if provider == "antigravity":
        sys_dir = str(Path(__file__).resolve().parent)
        if sys_dir not in sys.path:
            sys.path.insert(0, sys_dir)
        import agy_daemon
        res = agy_daemon.ask_antigravity_ex(
            prompt,
            model=settings.get("model") or AGY_DEFAULT_MODEL,
            system=system,
            channel=channel,
            reset=reset,
            timeout=AI_TIMEOUT_SECONDS,
        )
        return res["response"], res
    if provider == "claude_code":
        return ask_claude_code(prompt, settings["model"], system), {}
    if not settings["api_key"]:
        raise RuntimeError("还没有填写 API Key，请打开“AI 设置”。")
    if not settings["model"]:
        raise RuntimeError("还没有填写模型名称，请打开“AI 设置”。")
    if provider == "anthropic":
        return ask_anthropic_ex(prompt, settings, system)
    return ask_openai_ex(prompt, settings, system)


def ask_ai(prompt, settings, system=SYSTEM_PROMPT, channel="text", reset=False):
    return ask_ai_ex(prompt, settings, system=system, channel=channel, reset=reset)[0]


def ask_claude_code(prompt, model, system, tools="", image_folder=None):
    # 不读用户/项目设置：免得每次调用都触发 Stop 钩子发通知，也避免全局记忆干扰规则输出
    command = [find_claude(), "-p", "--model", model, "--tools", tools, "--no-session-persistence",
               "--setting-sources", "local", "--system-prompt", system]
    if image_folder:
        command += ["--allowedTools", "Read", "--add-dir", image_folder]
    with tempfile.TemporaryDirectory(prefix="cad-ai-") as workdir:
        env = {key: value for key, value in os.environ.items() if key != "CLAUDECODE"}
        result = subprocess.run(command, input=prompt.encode("utf-8"), capture_output=True, cwd=workdir,
                                timeout=AI_TIMEOUT_SECONDS, env=env,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    stdout = result.stdout.decode("utf-8", "replace")
    if result.returncode != 0:
        detail = (stdout + result.stderr.decode("utf-8", "replace")).strip()
        raise RuntimeError(f"Claude 调用失败（退出码 {result.returncode}）：{detail[:500]}")
    return stdout


def format_table(table):
    """把“x,y 文字”的参照表按 y 分行、按 x 排序，免得 AI 自己还原表格结构。其他格式原样返回。"""
    cells = []
    for line in table.splitlines():
        if not line.strip():
            continue
        match = LINE_RE.match(line)
        if not match:
            return table
        cells.append((float(match[2]), float(match[1]), match[3]))
    if not cells:
        return table
    rows = group_rows_by_y(cells)
    lines = []
    for y, row in rows:
        lines.append(f"y={y:.2f}：" + " | ".join(cell[2] for cell in sorted(row, key=lambda item: item[1])))
    return "\n".join(lines)


def unique_texts(items):
    return "\n".join(dict.fromkeys(item[2] for item in items))


def build_prompt(items, table, request, table_rows=None):
    if table_rows:
        sample_n = min(4, len(table_rows))
        sample_lines = [f"第 {i} 行：" + " | ".join(r) for i, r in enumerate(table_rows[:sample_n], 1)]
        table_block = (
            f"参照表（结构规整：共 {len(table_rows)} 行、每行 {len(table_rows[0])} 列；请用模式 A 只返回 columns/has_header/rules，不要抄写 copies！以下展示前 {sample_n} 行）：\n"
            + "\n".join(sample_lines)
        )
    else:
        table_block = f"参照表：\n{format_table(table).strip() or '（无）'}"
    return (f"修改要求：\n{request.strip() or DEFAULT_REQUEST}\n\n模板文字（已去重）：\n{unique_texts(items)}\n\n"
            f"{table_block}\n")


LOG_KEEP_RUNS = 30
SUMMARY_LOG_MAX_BYTES = 2 * 1024 * 1024
# 本次运行的 AI 往来（提示词、原始返回、耗时、出错原因），写日志用
_AI_EXCHANGES = []


def log_root():
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "AutoHotkeyPanel"


def write_run_log(kind, args, started, code, report_text, settings=None, plan=None, out_text=None, error=""):
    """每次运行留一份日志：汇总一段追加到 cad-ai-text.log，输入、AI 原始返回、规则和结果存进
    cad-ai-text-logs 下按时间建的子文件夹，只保留最近 LOG_KEEP_RUNS 次。写日志出错不影响主流程。"""
    try:
        root = log_root()
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(started))
        folder = root / "cad-ai-text-logs" / stamp
        suffix = 1
        while folder.exists():
            suffix += 1
            folder = root / "cad-ai-text-logs" / f"{stamp}-{suffix}"
        folder.mkdir(parents=True)

        def save(name, text):
            if text is not None:
                (folder / name).write_text(text, encoding="utf-8-sig", newline="")

        for name in ("template", "table", "request"):
            path = getattr(args, name, None)
            if path and Path(path).exists():
                save(f"{name}.txt", read_text(path))
        if getattr(args, "read_image", None) and Path(args.read_image).exists():
            shutil.copyfile(args.read_image, folder / ("table-image" + Path(args.read_image).suffix))
        for n, ex in enumerate(_AI_EXCHANGES, 1):
            save(f"ai-{n}.txt", f"耗时 {ex.get('elapsed', 0):.1f} 秒{ex.get('usage', '')}\n"
                 + (f"校验/解析失败：{ex['error']}\n" if ex.get("error") else "")
                 + "\n===== 发给 AI 的提示词 =====\n" + str(ex.get("prompt", ""))
                 + "\n\n===== AI 原始返回 =====\n" + str(ex.get("response", "")))
        if plan is not None:
            save("plan.json", json.dumps({k: v for k, v in plan.items() if k != "copies"}, ensure_ascii=False, indent=2))
        save("out.txt", out_text)
        save("report.txt", report_text)

        runs = sorted((d for d in folder.parent.iterdir() if d.is_dir()), key=lambda d: d.name)
        for old in runs[:-LOG_KEEP_RUNS]:
            shutil.rmtree(old, ignore_errors=True)

        summary = root / "cad-ai-text.log"
        if summary.exists() and summary.stat().st_size > SUMMARY_LOG_MAX_BYTES:
            old = summary.with_suffix(".log.old")
            if old.exists():
                old.unlink()
            summary.rename(old)
        result = {0: "成功", 1: "校验不通过", 2: "失败"}.get(code, str(code))
        head = [ln for ln in (report_text or "").splitlines() if ln.strip() and not ln.startswith("使用 AI")]
        lines = [f"===== {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(started))}  {kind}  {result}"
                 f"  用时 {time.time() - started:.1f} 秒",
                 f"AI：{describe_settings(settings) if settings else '未调用'}；AI 请求 {len(_AI_EXCHANGES)} 次"]
        if error:
            lines.append(f"原因：{error[:500]}")
        lines.extend(head[:6])
        lines.append(f"详细：{folder}")
        with open(summary, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n\n")
        return folder
    except Exception:
        return None


def plan_with_ai(items, table, request, settings):
    info = {}
    table_rows = parse_regular_table(table, info)
    prompt = build_prompt(items, table, request, table_rows=table_rows)
    last_error = ""
    for attempt in range(2):
        try:
            exchange = {"prompt": prompt, "response": ""}
            _AI_EXCHANGES.append(exchange)
            t0 = time.time()
            try:
                raw, meta = ask_ai_ex(prompt, settings, channel="text", reset=(attempt == 0))
            finally:
                exchange["elapsed"] = time.time() - t0
            exchange["response"] = raw
            exchange["usage"] = describe_usage(meta) if isinstance(meta, dict) else ""
            plan = extract_json(raw)
            plan = materialize_copies(plan, table_rows)
            if info.get("note"):
                plan["notes"] = [info["note"]] + list(plan.get("notes") or [])
            return plan, expand(items, plan, table_rows=table_rows)
        except (ValueError, ValidationFailure, re.error, IndexError, TypeError, KeyError, AttributeError) as err:
            last_error = str(err)
            if _AI_EXCHANGES:
                _AI_EXCHANGES[-1]["error"] = last_error
            prompt = build_prompt(items, table, request, table_rows=table_rows) + f"\n上一次的规则校验没有通过：\n{last_error}\n请修正后重新输出完整 JSON。"
    raise ValidationFailure([last_error])


def format_output(rows):
    return "\r\n".join(f"{x:.2f},{y:.2f} {text}" for x, y, text, _ in rows)


def format_report(items, plan, rows, offset, hits):
    copies = plan["copies"]
    lines = [f"共 {len(copies)} 份，模板 {len(items)} 行，合计 {len(rows)} 行；相邻两份偏移 {offset[0]:g},{offset[1]:g}。"]
    cond_notes = plan.get("_condition_notes") or []
    if cond_notes:
        lines.append("")
        lines.append("按份删行：")
        lines.extend(f"- {note}" for note in cond_notes)
    notes = plan.get("notes") or []
    if notes:
        lines.append("")
        lines.append("需要核对：")
        lines.extend(f"- {note}" for note in notes)
    lines.append("")
    lines.append("规则命中：")
    for rule, hit in zip(plan["rules"], hits):
        lines.append(f"- {rule.get('find') or rule.get('regex')} → {rule['replace']}（{hit} 处）")
    lines.append("")
    lines.append("各份内容：")
    for copy in copies:
        lines.append(f"- {copy.get('label', '')}：" + "、".join(f"{key}={value}" for key, value in copy["vars"].items()))
    return "\r\n".join(lines)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--template")
    parser.add_argument("--table")
    parser.add_argument("--request")
    parser.add_argument("--rules", help="已有规则 JSON，不调用 AI")
    parser.add_argument("--out")
    parser.add_argument("--report", required=True)
    parser.add_argument("--config", default=str(CONFIG_PATH))
    parser.add_argument("--engine", default="", choices=["", "api", "antigravity"], help="引擎覆盖：api 或 antigravity")
    parser.add_argument("--agy-model", default="", help="Antigravity 模型名称覆盖")
    parser.add_argument("--test", action="store_true", help="只测试 AI 接口能否连通")
    parser.add_argument("--read-image", help="把图片里的表格识别成制表符分隔的文字")
    args = parser.parse_args()

    report_path = Path(args.report)
    started = time.time()
    kind = "测试接口" if args.test else ("图片识别" if args.read_image else ("套用已有规则" if args.rules else "批量生成"))
    state = {"settings": None, "plan": None}

    def finish(code, report_text, out_text=None, error=""):
        folder = write_run_log(kind, args, started, code, report_text, state["settings"], state["plan"], out_text, error)
        if folder and kind != "测试接口":
            report_text = (report_text or "") + f"\r\n\r\n本次日志：{folder}"
        report_path.write_text(report_text, encoding="utf-8", newline="")
        return code

    try:
        if args.test:
            settings = load_settings(args.config, engine_section="cad_text", engine_override=args.engine)
            if args.agy_model and settings["provider"] == "antigravity":
                settings["model"] = args.agy_model
            state["settings"] = settings
            answer = ask_ai("只回答 OK", settings, "你是接口连通性测试，禁止调用任何工具，只回答 OK。", channel="test", reset=True).strip()
            return finish(0, f"连接成功：{describe_settings(settings)}\r\n模型回复：{answer[:100]}")
        if args.read_image:
            settings = load_settings(args.config, engine_section="cad_text", engine_override=args.engine)
            state["settings"] = settings
            rows = clean_table(ask_image(args.read_image, settings))
            if len(rows) < 2:
                raise RuntimeError("没有从图片里识别出表格，所选模型可能不支持图片。")
            Path(args.out).write_text("\r\n".join(rows), encoding="utf-8", newline="")
            return finish(0, f"使用 AI：{describe_settings(settings)}\r\n" + table_report(rows), "\r\n".join(rows))
        template = read_text(args.template)
        items = parse_template(template)
        settings = None
        if args.rules:
            plan = json.loads(read_text(args.rules))
            result = expand(items, plan)
        else:
            table = read_text(args.table) if args.table else ""
            request = read_text(args.request) if args.request else ""
            settings = load_settings(args.config, engine_section="cad_text", engine_override=args.engine)
            if args.agy_model and settings["provider"] == "antigravity":
                settings["model"] = args.agy_model
            state["settings"] = settings
            plan, result = plan_with_ai(items, table, request, settings)
        state["plan"] = plan
    except ValidationFailure as err:
        return finish(1, "校验没有通过，未生成结果：\r\n" + "\r\n".join(err.errors), error="；".join(err.errors))
    except Exception as err:
        return finish(2, f"处理失败：{err}", error=str(err))

    rows, offset, hits = result
    out_text = format_output(rows)
    Path(args.out).write_text(out_text, encoding="utf-8", newline="")
    used = f"使用 AI：{describe_settings(settings)}\r\n" if settings else ""
    return finish(0, used + format_report(items, plan, rows, offset, hits), out_text)


if __name__ == "__main__":
    sys.exit(main())
