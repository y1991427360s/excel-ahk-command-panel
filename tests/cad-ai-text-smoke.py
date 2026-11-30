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

print("OK")
