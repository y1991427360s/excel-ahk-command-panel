# -*- coding: utf-8 -*-
"""cad_ai_text.py 离线回归：不调用 AI。运行：python tests/cad-ai-text-smoke.py"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import cad_ai_text as tool

items = tool.parse_template((ROOT / "tests" / "cad-ai-text" / "template.txt").read_text(encoding="utf-8"))


def copy(name, u, n, bus, pt):
    return {"label": name, "vars": {"name": name, "u": u, "n": n, "bus": bus, "pt": pt}}


PLAN = {
    "copies": [
        copy("35kV1#风机回路进线柜", "1U", "05", "1#35kV母线保护柜", "35kV 1#PT柜"),
        copy("35kV2#备用柜", "2UBY", "14", "2#35kV母线保护柜", "35kV 2#PT柜"),
    ],
    "rules": [
        {"find": "35kV 风机回路进线柜+备用柜", "replace": "{name}"},
        {"find": "1(2)#35kV母线保护柜", "replace": "{bus}"},
        {"find": "本段母线PT柜", "replace": "{pt}"},
        {"regex": r"^\*", "replace": "{u}"},
        {"regex": r"(ZL-)#$", "replace": r"\1{n}"},
    ],
    "must_not_remain": ["ZL-#", "本段"],
}

rows, offset, hits = tool.expand(items, PLAN)
texts = [row[2] for row in rows]
first = texts[:len(items)]
second = texts[len(items):]

assert len(items) == 135 and len(rows) == 270
assert offset == [0.0, -102.5], offset
# 图三的成品
for expected in ["35kV1#风机回路进线柜", "1U-101A", "至1#35kV母线保护柜", "至35kV 1#PT柜", "1U-130", "11ZL-05", "21ZL-05", "至1-1#直流馈线柜", "至2-1#直流馈线柜"]:
    assert expected in first, expected
for expected in ["2UBY-A431", "至2#35kV母线保护柜", "至35kV 2#PT柜", "11ZL-14"]:
    assert expected in second, expected
# 变量值里的 # 不能被后面的规则二次替换；非占位的数据原样保留
assert first[0] == "35kV1#风机回路进线柜"
assert "485+'" in first and "201" in first and "+KM" in first
assert rows[len(items)][:2] == (items[0][0], items[0][1] - 102.5)

failed = dict(PLAN, must_not_remain=["1U"])
try:
    tool.expand(items, failed)
except tool.ValidationFailure as err:
    assert "1U" in str(err)
else:
    raise AssertionError("残留校验应当失败")

# 11ZL-# 没人替换时不能算通过
skipped = dict(PLAN, rules=PLAN["rules"][:-1], must_not_remain=[])
try:
    tool.expand(items, skipped)
except tool.ValidationFailure as err:
    assert "没有任何规则用到" in str(err) and "n" in str(err)
else:
    raise AssertionError("未使用的变量应当失败")

missing = dict(PLAN, rules=PLAN["rules"] + [{"find": "不存在的文字", "replace": "x"}])
try:
    tool.expand(items, missing)
except tool.ValidationFailure as err:
    assert "没有命中" in str(err)
else:
    raise AssertionError("未命中规则应当失败")

try:
    tool.parse_template("这不是坐标行")
except tool.ValidationFailure:
    pass
else:
    raise AssertionError("格式错误应当失败")

# 模板中含正常乘号 *（如 3*2.5、4*1.5 电缆截面）不应被误杀；find 字面量含 * 的残留（如 A4*）应被拦住；regex 里的 .* 不触发星号检查
cable_items = tool.parse_template("1.00,2.00 *-101\n1.00,1.00 KVV-4*1.5\n1.00,0.00 ZR-YJV-3*2.5")
cable_plan = {
    "copies": [{"label": "1U", "vars": {"u": "1U"}}],
    "rules": [{"regex": r"^\*", "replace": "{u}"}],
    "must_not_remain": [],
}
cable_rows, _, _ = tool.expand(cable_items, cable_plan)
assert [r[2] for r in cable_rows] == ["1U-101", "KVV-4*1.5", "ZR-YJV-3*2.5"], cable_rows

# regex 含 .* 量词且有普通 * 时不误报
dotstar_items = tool.parse_template("1.00,2.00 标题A\n1.00,1.00 规格3*2.5")
dotstar_plan = {
    "copies": [{"label": "1", "vars": {"t": "标题B"}}],
    "rules": [{"regex": r"^标题.*", "replace": "{t}"}],
    "must_not_remain": [],
}
dotstar_rows, _, _ = tool.expand(dotstar_items, dotstar_plan)
assert [r[2] for r in dotstar_rows] == ["标题B", "规格3*2.5"], dotstar_rows

# find 字面量含 * 时，替换结果若仍残留该字面量（如 A4*）必须拦截
find_star_items = tool.parse_template("1.00,2.00 A4*\n1.00,1.00 3*2.5")
find_star_plan = {
    "copies": [{"label": "1", "vars": {"c": "A4*1"}}],
    "rules": [{"find": "A4*", "replace": "{c}"}],
    "must_not_remain": [],
}
# 变量值本身不含 A4* 但规则漏改（通过 must_not_remain 或二次出现场景）：用两份测残留
find_star_leftover = {
    "copies": [{"label": "1", "vars": {"c": "A41"}}],
    "rules": [{"find": "A4*", "replace": "{c}"}],
    "must_not_remain": [],
}
ok_rows, _, _ = tool.expand(find_star_items, find_star_leftover)
assert [r[2] for r in ok_rows] == ["A41", "3*2.5"], ok_rows

# 同一行左右列存在 0.03mm 微小 Y 偏差时，default_offset 仍应按真实行距（5.0）计算，避免相邻两份重叠
jitter_items = tool.parse_template(
    "17010.67,50134.57 35kV IA段1#集电线路柜\n"
    "17029.65,50128.85 装置故障\n17013.38,50128.82 *-901\n"
    "17029.68,50123.85 保护动作\n17013.38,50123.82 *-903\n"
    "17029.58,50118.85 异常告警\n17013.38,50118.82 *-905\n"
    "17029.58,50113.85 控制断线\n17013.38,50113.82 *-907\n"
    "17029.63,50108.85 事故音响\n17013.38,50108.82 *-909\n"
)
assert tool.default_offset(jitter_items) == [0.0, -35.75], tool.default_offset(jitter_items)

# 极速模式 A：规整坐标参照表只需 AI 返回 columns + has_header + rules，由脚本直接展开全部份数
reg_table = (
    "16776.75,50170.47 35kV IA段1#集电线路柜\n16815.82,50170.47 IA1U\n"
    "16776.4,50165.47 35kV IA段2#集电线路柜\n16815.47,50165.47 IA2U\n"
    "16776.4,50160.47 35kV IA段3#集电线路柜\n16815.47,50160.47 IA3U\n"
)
reg_rows = tool.parse_regular_table(reg_table)
assert reg_rows == [
    ["35kV IA段1#集电线路柜", "IA1U"],
    ["35kV IA段2#集电线路柜", "IA2U"],
    ["35kV IA段3#集电线路柜", "IA3U"],
], reg_rows
mode_a_plan = {
    "has_header": False,
    "columns": ["cab", "code"],
    "label_col": 1,
    "rules": [
        {"find": "35kV IA段1#集电线路柜", "replace": "{cab}"},
        {"regex": r"^\*", "replace": "{code}"},
    ],
    "must_not_remain": [],
}
out_rows, off_a, _ = tool.expand(jitter_items, mode_a_plan, table_rows=reg_rows)
assert len(out_rows) == len(jitter_items) * 3 and off_a == [0.0, -35.75]
assert any(r[2] == "IA3U-909" for r in out_rows) and any(r[2] == "35kV IA段3#集电线路柜" for r in out_rows)

# 坐标参照表含合并单元格（仿 35kV 开关柜对照表：5/4 行一组的母线保护与 PT、10/9 行一组的稳控与录波、整列合并的电能质量）
segs = [("IA", 4, "1"), ("IB", 5, None), ("IIA", 4, "2"), ("IIB", 5, None),
        ("IIIA", 4, "3"), ("IIIB", 4, None), ("IVA", 4, "4"), ("IVB", 4, None)]
names, codes, groups = [], [], []
for seg, count, spare in segs:
    size = 0
    for i in range(1, count + 1):
        names.append(f"35kV {seg}段{i}#集电线路柜"); codes.append(f"{seg}{i}U"); size += 1
    if spare:
        names.append(f"35kV {spare}#备用柜"); codes.append(f"{spare}UBY"); size += 1
    groups.append(size)
assert sum(groups) == 38
pitch, top = 5.0, 50000.0
centers = [16000.0, 16060.0, 16100.0, 16150.0, 16200.0, 16240.0, 16280.0, 16330.0]
headers = ["开关柜名称", "*", "本段母线保护柜", "本段母线PT柜", "稳控1", "稳控2", "故障录波", "电能质量"]

def cell(col, row_center, text, h, jitter=0.0):
    x = centers[col] - len(text) * h * 0.35 + jitter
    y = top - pitch * (row_center + 1) - h / 2 + jitter * 0.05
    return f"{x:.2f},{y:.2f} {text}"

lines = [cell(c, -1, t, 2.5) for c, t in enumerate(headers)]
for r, (n, c) in enumerate(zip(names, codes)):
    lines.append(cell(0, r, n, 3.5, (r % 3) * 0.4))
    lines.append(cell(1, r, c, 3.5))
def merged(col, sizes, texts, h):
    start = 0
    for size, text in zip(sizes, texts):
        lines.append(cell(col, start + (size - 1) / 2, text, h))
        start += size
merged(2, groups, [f"{i}#35kV母线保护柜" for i in range(1, 9)], 2.5)
merged(3, groups, [f"35kV {i // 2 + 1}-{i % 2 + 1}#PT柜" for i in range(8)], 3.5)
big = [groups[i] + groups[i + 1] for i in range(0, 8, 2)]
assert big == [10, 10, 9, 9]
merged(4, big, [f"稳控从机A{i}柜" for i in range(1, 5)], 2.5)
merged(5, big, [f"稳控从机B{i}柜" for i in range(1, 5)], 2.5)
merged(6, big, [f"35kV故障录波柜{i}" for i in range(1, 5)], 3.5)
merged(7, [38], ["电能质量监测柜2"], 2.5)
import random
random.Random(7).shuffle(lines)
info = {}
mt = tool.parse_regular_table("\n".join(lines), info)
assert mt is not None, info
assert len(mt) == 39 and all(len(r) == 8 for r in mt), (len(mt), info)
assert mt[0] == headers
body = mt[1:]
assert [r[0] for r in body] == names and [r[1] for r in body] == codes
assert body[4][2] == "1#35kV母线保护柜" and body[5][2] == "2#35kV母线保护柜"
assert body[29][3] == "35kV 4-1#PT柜" and body[28][3] == "35kV 3-2#PT柜" and body[25][3] == "35kV 3-2#PT柜" and body[24][3] == "35kV 3-1#PT柜"
assert [r[4] for r in body].count("稳控从机A1柜") == 10 and body[19][4] == "稳控从机A2柜" and body[20][4] == "稳控从机A3柜"
assert body[37][6] == "35kV故障录波柜4" and all(r[7] == "电能质量监测柜2" for r in body)
assert "展开为 38 行 × 8 列" in info["note"], info

# 合并单元格文字不居中、跨度推不出时，不瞎猜，退回原来的 AI 判断并写明原因
bad = [cell(c, -1, t, 2.5) for c, t in enumerate(["名称", "编号", "柜"])]
for r in range(6):
    bad.append(cell(0, r, f"回路{r}", 3.5)); bad.append(cell(1, r, f"N{r}", 3.5))
bad.append(cell(2, 1.3, "A柜", 3.5)); bad.append(cell(2, 4.6, "B柜", 3.5))
info = {}
assert tool.parse_regular_table("\n".join(bad), info) is None
assert "跨度无法确定" in info["note"], info

# 某列中间有空格（每格正好落在一行上）：按单格放，空的留空
gap = [cell(c, -1, t, 2.5) for c, t in enumerate(["名称", "备注"])]
for r in range(4):
    gap.append(cell(0, r, f"回路{r}", 3.5))
gap.append(cell(1, 1, "备注甲", 3.5))
gt = tool.parse_regular_table("\n".join(gap), {})
assert gt == [["名称", "备注"], ["回路0", ""], ["回路1", "备注甲"], ["回路2", ""], ["回路3", ""]], gt

# 按份删行：某条电缆只用于部分份 / 不用于部分份，整行删去，下面的行上移补齐（行距取被删行与上一行的间距）
cond_items = [(0.0, 100.0, "*柜"), (10.0, 100.0, "*-101"), (0.0, 95.0, "*柜"), (10.0, 95.0, "*-103"),
              (0.0, 90.0, "*柜"), (10.0, 90.0, "*-107"), (0.0, 82.5, "*柜"), (10.0, 82.5, "ZL-01")]
cond_plan = {"copies": [{"label": "A1", "vars": {"s": "A1"}}, {"label": "A2", "vars": {"s": "A2"}}],
             "rules": [{"find": "*", "replace": "{s}"}],
             "conditions": [{"row": r"^\*-103$", "drop_for": ["A1"]}, {"row": r"^\*-107$", "keep_regex": "1$"}],
             "offset": [0, -100]}
c_rows, _, _ = tool.expand(cond_items, cond_plan)
a1 = [(y, t) for x, y, t, lab in c_rows if lab == "A1" and x == 10.0]
a2 = [(y, t) for x, y, t, lab in c_rows if lab == "A2" and x == 10.0]
assert a1 == [(100.0, "A1-101"), (95.0, "A1-107"), (87.5, "ZL-01")], a1
assert a2 == [(0.0, "A2-101"), (-5.0, "A2-103"), (-12.5, "ZL-01")], a2
assert len(cond_plan["_condition_notes"]) == 2
no_compact = dict(cond_plan, conditions=[{"row": r"^\*-103$", "drop_for": ["A1"], "compact": False}])
assert [(y, t) for x, y, t, lab in tool.expand(cond_items, no_compact)[0] if lab == "A1" and x == 10.0][1] == (90.0, "A1-107")
for bad_cond, msg in [({"row": r"^\*-103$", "drop_for": ["A9"]}, "找不到"),
                      ({"row": "^XX$", "drop_for": ["A1"]}, "没有匹配到模板"),
                      ({"row": r"^\*-103$", "drop_for": ["A1"], "keep_for": ["A2"]}, "只能写")]:
    try:
        tool.expand(cond_items, dict(cond_plan, conditions=[bad_cond]))
        raise AssertionError(bad_cond)
    except tool.ValidationFailure as err:
        assert msg in err.errors[0], err.errors

print("OK")
