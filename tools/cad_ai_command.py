# -*- coding: utf-8 -*-
r"""AI 执行 CAD 指令（自动化面板）：自然语言 → AI 输出白名单 JSON 指令单 → 校验 → CAD 进程内 LISP 极速执行。

复用 cad_ai_text.py 的 AI 设置（cad-ai-config.ini，支持 DeepSeek 等 OpenAI 兼容 / Anthropic / Claude Code）
与 cad_ai_select.py 的 CAD COM 连接工具。

架构与安全边界：
- Python 端零跨进程图元遍历：上下文捕获、只计数预检与指令执行均由 Python 按白名单确定性生成临时 .lsp 文件，
  通过 SendCommand 让 CAD 在进程内部原生执行，全流程在局部 *error* 保护下运行。
- AI 永远只输出白名单 JSON 指令单，绝不让 AI 直接生成 LISP 代码；文字前缀/后缀/通配符/简单正则筛选
  一律在 Python 端校验并编译成 wcmatch 模式后交给 LISP 匹配，不支持分组、量词等复杂正则。
- 实际作用范围在 plan 阶段即固化为 _meta.eff_scope，exec 严格按固化范围执行（selection 刷新后为空直接拒绝，绝不扩大到全图）。
- RUN_COMMAND 采用严格白名单机制：系统/文件/删层/回退等禁令直接拒绝，仅安全插件与安全原生命令免确认放行，
  其余命令（含 ERASE/BURST/XPLODE/DEK 及未知命令）与 DELETE 一律在 run/exec 全路径强制二次确认（退出码 3），
  并在弹窗前只计数预检出实际影响对象数写入 confirm_info.txt。

退出码：
  0 成功
  1 业务失败 / 不支持 / 无匹配对象
  2 参数或接口错误
  3 需要用户二次确认（DELETE 或非安全白名单的 RUN_COMMAND，未传 --confirmed 或刷新后选区数量变化）
"""
import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cad_ai_select as sel_mod  # noqa: E402
import cad_ai_text as base  # noqa: E402
import cad_cmd_library as cmd_lib  # noqa: E402
import cad_plugin_commands as plugin_mod  # noqa: E402
import cad_programs as prog_mod  # noqa: E402

# 内置动作（执行代码在本文件）；说明文字统一放在 tools/cad_programs/<名称>.json。
# 指令集里的模板型小程序（kind=lisp）在运行时并入，见 programs() / allowed_actions()。
BUILTIN_ACTIONS = {
    "SELECT",
    "RUN_COMMAND",
    "SET_COLOR",
    "SET_HEIGHT",
    "SET_WIDTH",
    "SET_LAYER",
    "ALIGN",
    "ARRANGE",
    "MOVE",
    "REPLACE_TEXT",
    "LINE_EDIT",
    "DELETE",
    "NONE",
}
ALLOWED_ACTIONS = BUILTIN_ACTIONS


def programs():
    """读取指令集（tools/cad_programs），返回 {名称: 规格}，按文件修改时间缓存。"""
    return prog_mod.load_programs(BUILTIN_ACTIONS - {"NONE"})


def allowed_actions():
    return set(programs()) | {"NONE"}


def lisp_program(action):
    spec = programs().get(action)
    return spec if spec and spec["kind"] == "lisp" else None


def is_direct_modify(action):
    if action in DIRECT_MODIFY_ACTIONS:
        return True
    spec = lisp_program(action)
    return bool(spec and spec["modify"])


def action_label(action):
    if action in ACTION_LABELS:
        return ACTION_LABELS[action]
    spec = programs().get(action)
    return spec["title"] if spec else action


def program_locals():
    out = []
    for spec in programs().values():
        for loc in spec["locals"]:
            if loc not in out:
                out.append(loc)
    return (" " + " ".join(out)) if out else ""

ALIGN_TO_PLUGIN_CMD = {
    "LEFT": "ZUO",
    "RIGHT": "YOU",
    "TOP": "SHANG",
    "BOTTOM": "XIA",
    "CENTER": "ZHONG",
}

CMD_NAME_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,32}$")

# 去掉前导 . _ - 后一律直接拒绝的系统/文件/删层/回退级高危命令
FORBIDDEN_COMMANDS = {
    "QUIT", "EXIT", "CLOSE", "CLOSEALL",
    "SAVE", "SAVEALL", "QSAVE", "SAVEAS",
    "NEW", "QNEW", "OPEN",
    "EXPORT", "EXPORTTOAUTOCAD", "PUBLISH", "PLOT", "WBLOCK", "XATTACH",
    "SHELL", "SH", "AI_EDITCUSTFILE",
    "APPLOAD", "NETLOAD", "ARX", "SCRIPT", "SCR",
    "VBALOAD", "VBARUN", "VLIDE",
    "UNDO", "U", "REDO",
    "RENAME", "LAYMRG", "LAYDEL",
}

# 人工精选免二次确认白名单：仅放行确定安全、无删除/拆解/清空风险的常用插件命令与安全原生命令
# （不再从 menu.csv 全量导入，避免误放行 YSSX0/BHG/HE/WWW/QE 等高影响命令，且不依赖本机盘符）
SAFE_PLUGIN_COMMANDS = {
    "ZUO", "YOU", "SHANG", "XIA", "ZHONG", "H", "T", "Z0", "WI",
    "QW", "QW2", "QW3", "Y", "SXC", "SYAN", "XYAN", "SJ", "XJ",
    "HS", "ZS", "SC3", "PAI", "HBBG", "TJK", "XIN", "SOU",
}

SAFE_NATIVE_COMMANDS = {
    "REGEN", "RE", "ZOOM", "Z", "PAN",
    "MATCHPROP", "MA", "COPY", "CO", "CP", "MOVE", "M",
    "ROTATE", "RO", "SCALE", "SC", "MIRROR", "MI", "OFFSET", "O",
    "DRAWORDER", "DR",
    "LIST", "LI", "DIST", "DI", "AREA", "AA", "ID",
    "PROPERTIES", "PR", "CHPROP", "TEXTEDIT", "FIND",
    "LAYISO", "LAYUNISO", "LAYOFF", "LAYON", "LAYLCK", "LAYULK", "LAYCUR", "LAYMCUR",
}

SAFE_RUN_COMMANDS = SAFE_PLUGIN_COMMANDS | SAFE_NATIVE_COMMANDS

ALLOWED_SCOPES = {"auto", "selection", "space"}
ALLOWED_ALIGN = {"LEFT", "RIGHT", "TOP", "BOTTOM", "CENTER"}
ALLOWED_SIDES = {"LEFT", "RIGHT", "UP", "DOWN"}
ALLOWED_LINE_MODES = {"EXTEND", "SHORTEN"}
MAX_STEPS = 10
DIRECT_MODIFY_ACTIONS = {
    "SET_COLOR",
    "SET_HEIGHT",
    "SET_WIDTH",
    "SET_LAYER",
    "ARRANGE",
    "MOVE",
    "REPLACE_TEXT",
    "LINE_EDIT",
    "DELETE",
}

COLOR_NAME_TO_ACI = {
    "红": 1, "红色": 1, "red": 1,
    "黄": 2, "黄色": 2, "yellow": 2,
    "绿": 3, "绿色": 3, "green": 3,
    "青": 4, "青色": 4, "蓝绿": 4, "蓝绿色": 4, "浅蓝": 4, "cyan": 4,
    "蓝": 5, "蓝色": 5, "深蓝": 5, "blue": 5,
    "品红": 6, "洋红": 6, "紫": 6, "紫色": 6, "粉": 6, "粉色": 6, "magenta": 6, "pink": 6, "purple": 6,
    "白": 7, "白色": 7, "黑": 7, "黑色": 7, "黑白": 7, "white": 7, "black": 7,
    "灰": 8, "灰色": 8, "深灰": 8, "gray": 8, "grey": 8,
    "浅灰": 9, "淡灰": 9,
    "随层": 256, "bylayer": 256,
}

ACI_TO_NAME = {
    1: "红色(1)",
    2: "黄色(2)",
    3: "绿色(3)",
    4: "青色(4)",
    5: "蓝色(5)",
    6: "品红/紫色(6)",
    7: "白色(7)",
    8: "灰色(8)",
    9: "浅灰(9)",
    256: "随层(ByLayer)",
}

TYPE_ALIASES = {
    "TEXT": ["TEXT"],
    "ACDBTEXT": ["TEXT"],
    "单行文字": ["TEXT"],
    "MTEXT": ["MTEXT"],
    "ACDBMTEXT": ["MTEXT"],
    "多行文字": ["MTEXT"],
    "文字": ["TEXT", "MTEXT"],
    "文本": ["TEXT", "MTEXT"],
    "字": ["TEXT", "MTEXT"],
    "ALL_TEXT": ["TEXT", "MTEXT"],
    "LINE": ["LINE"],
    "ACDBLINE": ["LINE"],
    "直线": ["LINE"],
    "LWPOLYLINE": ["LWPOLYLINE"],
    "ACDBPOLYLINE": ["LWPOLYLINE"],
    "POLYLINE": ["POLYLINE", "LWPOLYLINE"],
    "ACDB2DPOLYLINE": ["POLYLINE"],
    "多段线": ["LWPOLYLINE", "POLYLINE"],
    "线": ["LINE", "LWPOLYLINE", "POLYLINE"],
    "线条": ["LINE", "LWPOLYLINE", "POLYLINE"],
    "ALL_LINE": ["LINE", "LWPOLYLINE", "POLYLINE"],
    "CIRCLE": ["CIRCLE"],
    "ACDBCIRCLE": ["CIRCLE"],
    "圆": ["CIRCLE"],
    "ARC": ["ARC"],
    "ACDBARC": ["ARC"],
    "圆弧": ["ARC"],
    "INSERT": ["INSERT"],
    "BLOCK": ["INSERT"],
    "ACDBBLOCKREFERENCE": ["INSERT"],
    "块": ["INSERT"],
    "块参照": ["INSERT"],
    "DIMENSION": ["DIMENSION"],
    "标注": ["DIMENSION"],
    "HATCH": ["HATCH"],
    "填充": ["HATCH"],
    "SPLINE": ["SPLINE"],
    "样条曲线": ["SPLINE"],
}

TYPE_TO_DXF = {
    "TEXT": "TEXT",
    "MTEXT": "MTEXT",
    "LINE": "LINE",
    "LWPOLYLINE": "LWPOLYLINE",
    "POLYLINE": "POLYLINE",
    "CIRCLE": "CIRCLE",
    "ARC": "ARC",
    "INSERT": "INSERT",
    "DIMENSION": "*DIMENSION",
    "HATCH": "HATCH",
    "SPLINE": "SPLINE",
}

ACTION_LABELS = {
    "SELECT": "高亮选中对象",
    "RUN_COMMAND": "选中并执行 CAD/插件命令",
    "SET_COLOR": "修改颜色",
    "SET_HEIGHT": "修改字高",
    "SET_WIDTH": "修改宽度比例",
    "SET_LAYER": "修改图层",
    "ALIGN": "文字对齐（插件命令）",
    "ARRANGE": "文字等距排列",
    "MOVE": "平移对象",
    "REPLACE_TEXT": "查找替换文字",
    "LINE_EDIT": "直线延长/缩短",
    "DELETE": "删除对象",
    "NONE": "暂不支持",
}

ALIGN_LABELS = {
    "LEFT": "左对齐",
    "RIGHT": "右对齐",
    "TOP": "上对齐",
    "BOTTOM": "下对齐",
    "CENTER": "居中对齐",
}

SIDE_LABELS = {"LEFT": "左侧", "RIGHT": "右侧", "UP": "上侧", "DOWN": "下侧"}

FULL_DRAWING_KEYWORDS = ("全图", "整张图", "整图", "整个图", "全部图纸", "当前空间", "模型空间")
DXF_WILDCARD_CHARS = set(",#@.~[]`?*")

_PROMPT_TEMPLATE = """你是 CAD（中望 CAD / AutoCAD）操作指令解析助手。用户用一句中文或英文描述想对图纸做的操作，你只输出一个合法 JSON 指令单，由程序校验后执行。只输出 JSON，不要代码块，不要多余解释。

单步指令 JSON 结构（只有一个动作时使用）：
{
  "summary": "一句简短中文说明本次要做什么",
  "scope": "auto | selection | space",
  "filter": {
    "types": ["TEXT", "MTEXT"],
    "colors": [4],
    "not_colors": [],
    "layers": [],
    "text_contains": "",
    "text_prefix": [],
    "text_suffix": [],
    "text_wildcard": [],
    "text_not_contains": [],
    "height": null
  },
  "action": "__ACTIONS__",
  "params": {},
  "notes": []
}

多步指令 JSON 结构（当需求包含多个不同筛选条件或先后多个动作时使用，例如“把青色的文字上对齐，白色的文字下对齐”或“把青色文字改成黄色并把字高改 3”）：
{
  "summary": "一句简短中文概括全部操作",
  "scope": "auto | selection | space",
  "steps": [
    {
      "summary": "第 1 步简短说明",
      "filter": {
        "types": ["TEXT", "MTEXT"],
        "colors": [4],
        "layers": [],
        "text_contains": "",
        "height": null
      },
      "action": "ALIGN",
      "params": {"direction": "TOP"}
    },
    {
      "summary": "第 2 步简短说明",
      "filter": {
        "types": ["TEXT", "MTEXT"],
        "colors": [7],
        "layers": [],
        "text_contains": "",
        "height": null
      },
      "action": "ALIGN",
      "params": {"direction": "BOTTOM"}
    }
  ],
  "notes": []
}

规则：
1. action 只能从上述白名单选一个；如果整体需求无法用白名单表达（如需要分组、量词等复杂正则表达式筛选），返回单步格式且 action="NONE"（不要使用 steps），在 summary 和 notes 里说明原因。多步模式下 steps 数量为 2~10 步，且每一步的 action 都不能为 "NONE"。
2. 不要把“先选中再操作”拆成两步（如“选中青色字上对齐”只需 1 步 ALIGN 即可，无需先 SELECT）。
3. 多步指令中某一步要作用于“上一步命中的同一批对象”时（例如“把青色文字改成白色，再把它们字高改 3”“选中红色的字，再把这些字左对齐”），该步 filter 写 {"from_previous": true}，还可以再加其他条件进一步缩小范围；第 1 步不能用 from_previous。用了 from_previous 就不必为了避开前一步的修改去调整步骤顺序。
   多步指令的 scope 写在顶层并作用于所有步骤；在 "selection" 模式下，每一步都会从最初预选的对象集合中按各自 filter 筛选执行。后续步骤会看到前面步骤修改后的图纸状态：对同一批对象同时改多个属性时（如“把青色文字改成黄色并把字高改 3”），先放不改变筛选条件的步骤（先 SET_HEIGHT 再 SET_COLOR），或按修改后的新条件筛选。
4. AutoCAD / 中望常用 ACI 颜色编号：1=红，2=黄，3=绿，4=青，5=蓝，6=品红/紫，7=白，8=灰，256=随层(ByLayer)。
   - filter.colors 为“只选这些颜色”；filter.not_colors 为“排除这些颜色”（对象实际显示颜色等于其中任一就不选，随层对象按图层颜色判断）。用户说“除了红色的 / 不是红色的 / 红色以外 / 非红色 / 其他颜色都”时写 not_colors [1]，例如“除了红色的，其他都改成白色”写单步 {"filter": {"types": [], "not_colors": [1]}, "action": "SET_COLOR", "params": {"color_index": 7}}，不要返回 NONE。
5. filter.types 常用值："TEXT"、"MTEXT"、"LINE"、"LWPOLYLINE"、"POLYLINE"、"CIRCLE"、"ARC"、"INSERT"、"DIMENSION"、"HATCH"。用户说“字/文字/文本”时写 ["TEXT", "MTEXT"]；说“直线”写 ["LINE"]；说“线”写 ["LINE", "LWPOLYLINE", "POLYLINE"]；不限类型时留空数组 []。
6. scope 选择原则（非常重要！）：
   - 如果上下文显示“当前 CAD 预选对象 > 0”，且用户**没有**明确说“全图 / 整张图 / 模型空间”，scope 必须写 "selection"！严禁忽略用户已经框选的对象去扫全图。
   - 只有当“当前 CAD 预选对象 == 0”，或者用户明确说了“全图 / 整张图”时，才写 "space"。
   - 拿不准时写 "auto"（程序会在有预选时优先用预选，无预选时用当前空间）。
7. 各 action 的 params 要求（内置动作优先；指令集小程序同样可以用在 steps 里）：
__PARAMS__
8. filter.height 可以是单个正数（匹配该字高）或 [min, max] 范围，不需要则填 null。
9. 文字内容筛选（只作用于 TEXT/MTEXT，比较时不区分大小写、忽略 MTEXT 格式码和首尾空格）：
   - text_contains：包含某段文字（单个字符串）。
   - text_prefix：以其中任一字符串开头，例如“以 1ZK 开头”写 ["1ZK"]。
   - text_suffix：以其中任一字符串结尾，例如“最后一位是 1 或 2 或 3”写 ["1", "2", "3"]。
   - text_wildcard：CAD 通配符，任一匹配即可；* 任意多字符、? 任意一个字符、# 一个数字、@ 一个字母、[123] 其中一个字符、[~123] 除这些之外的一个字符，其余字符按字面量匹配。例如“最后一位是数字”写 ["*#"]，“共 4 位且以 A 开头”写 ["A???"]。
   - text_regex：仅在上面写不出时才用，只支持 ^ $ . .* .+ \\d [..] [^..] 与顶层 a|b，不支持分组和量词。
   - 前缀、后缀、通配符、正则之间是“满足任一即可”，与 text_contains、颜色、图层等其他条件是“同时满足”。
   - 排除条件（否定）：text_not_contains 为字符串数组，文字包含其中任一项就排除，例如“不选含 N 的文字 / 不要带 N 的 / 除了 N 以外”写 ["N"]；text_not_wildcard 为 CAD 通配符数组，匹配任一项就排除，例如“不要以 N 结尾的”写 ["*N"]、“排除正好是 N 的”写 ["N"]。排除条件与其他条件同时生效，遇到“不选/不要/排除/除了/不含”这类否定说法时必须使用它们，不要返回 NONE。
   - 电力图纸里“ABC 的文字 / A、B、C 相 / ABC 三相”一般指含 A 或 B 或 C 任一相别的文字（如 2UT-A441、1UIIB-C421、A640I-B），不是字面连续的“ABC”：写 text_wildcard ["*A*", "*B*", "*C*"]，不要写 text_contains "ABC"；只有用户明确说“包含 ABC 这串字”时才用 text_contains。“不选 N 的 / 不要 N 相”写 text_not_contains ["N"]。
10. 不要编造不存在的字段或动作。
"""


def build_base_prompt():
    """由指令集（tools/cad_programs）生成 AI 说明：可用动作清单与各动作参数格式。"""
    progs = programs()
    names = list(progs) + ["NONE"]
    lines = []
    for name, spec in progs.items():
        if spec["kind"] == "builtin":
            lines.append(f"   - {name}: {spec['prompt']}")
        else:
            ex = "；例：" + "、".join(f"“{x}”" for x in spec["examples"][:3]) if spec["examples"] else ""
            ft = f"（只作用于 {'/'.join(spec['force_types'])}）" if spec["force_types"] else ""
            lines.append(f"   - {name}: {prog_mod.param_prompt(spec)}。{spec['title']}：{spec['description']}{ft}{ex}")
    return _PROMPT_TEMPLATE.replace("__ACTIONS__", " | ".join(names)).replace("__PARAMS__", "\n".join(lines))


PLUGIN_PROMPT_LIMIT = 25


PLUGIN_FULL_DESC_LIMIT = 40


def build_system_prompt(instruction="", full=False):
    """基础说明 + 插件命令清单（来自插件命令索引，自动登记）。
    full=False 只附按本次指令挑出的相关命令；full=True 附全部命令（说明截短），用于 AI 先答“不支持”后的重问。"""
    prompt = build_base_prompt()
    try:
        cmds = plugin_mod.load_commands()
        if full:
            picked = [c for n, c in sorted(cmds.items()) if n not in FORBIDDEN_COMMANDS]
        else:
            picked = plugin_mod.pick_relevant(cmds, instruction, limit=PLUGIN_PROMPT_LIMIT, exclude=FORBIDDEN_COMMANDS)
    except Exception:  # 插件目录不可用时不影响解析
        picked = []
    if picked:
        rows = "\n".join(plugin_mod.prompt_row(c, PLUGIN_FULL_DESC_LIMIT if full else 0) for c in picked)
        head = ("全部插件命令清单（从用户的插件命令索引自动登记；名称：功能，说明过长已截短）"
                if full else "插件命令清单（从用户的插件命令索引自动登记，按本次指令挑出相关的；名称：功能）")
        prompt += (
            f"11. {head}：\n"
            + rows
            + "\n   内置动作或指令集小程序能做到的优先用它们（可一次撤销、结果可核对）；只有清单里的插件命令才能做到时，"
            "用 RUN_COMMAND 调用，command 填清单里的命令名。标【需交互】的命令运行后要用户在 CAD 里继续点选或输入，"
            "只能放在 steps 的最后一步（或单步使用）。不要调用清单和上文都没有出现过的命令名。\n"
        )
    return prompt


def plugin_is_interactive(cmd):
    try:
        return plugin_mod.is_interactive(normalize_cmd_base(cmd))
    except Exception:
        return False


def write_text(path, text):
    Path(path).write_text(text, encoding="utf-8")


def read_text_auto(path):
    raw = Path(path).read_bytes()
    for enc in ("utf-8-sig", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def color_label(aci):
    return ACI_TO_NAME.get(aci, f"颜色 {aci}")


def normalize_cmd_base(cmd):
    """去掉 CAD 命令前导 . _ - 修饰符并转大写，防止 _.ERASE / -LAYDEL 绕过安全检查。"""
    return str(cmd or "").strip().lstrip("._-").upper()


def is_step_confirm_required(step):
    """DELETE 以及任何不在人工精选安全白名单内的 RUN_COMMAND 均强制二次确认（退出码 3）。"""
    action = str(step.get("action") or "").upper()
    if action == "DELETE":
        return True
    spec = lisp_program(action)
    if spec and spec["confirm"]:
        return True
    if action == "RUN_COMMAND":
        cmd = (step.get("params") or {}).get("command") or ""
        return normalize_cmd_base(cmd) not in SAFE_RUN_COMMANDS
    return False


def is_multi_step(plan):
    return bool(plan.get("steps") and len(plan["steps"]) > 1)


def get_plan_steps(plan):
    if is_multi_step(plan):
        return plan["steps"]
    return [{
        "summary": plan.get("summary", ""),
        "filter": plan.get("filter") or {},
        "action": plan.get("action", ""),
        "params": plan.get("params") or {},
    }]


def is_confirm_required(plan):
    """任意一步包含 DELETE 或非安全白名单 RUN_COMMAND 即强制二次确认（退出码 3）。"""
    return any(is_step_confirm_required(step) for step in get_plan_steps(plan))


def parse_color_value(val):
    if isinstance(val, bool):
        raise ValueError(f"无效颜色值：{val}")
    if isinstance(val, int):
        if 1 <= val <= 256:
            return val
        raise ValueError(f"ACI 颜色编号超出范围 (1~256)：{val}")
    text = str(val).strip()
    if not text:
        raise ValueError("颜色不能为空。")
    if text.isdigit():
        num = int(text)
        if 1 <= num <= 256:
            return num
        raise ValueError(f"ACI 颜色编号超出范围 (1~256)：{num}")
    key = text.lower()
    if key in COLOR_NAME_TO_ACI:
        return COLOR_NAME_TO_ACI[key]
    raise ValueError(f"无法识别的颜色：{val}")


def normalize_types(raw_types):
    if not raw_types:
        return []
    if isinstance(raw_types, str):
        raw_types = [raw_types]
    out = []
    for item in raw_types:
        key = str(item).strip()
        if not key:
            continue
        mapped = TYPE_ALIASES.get(key) or TYPE_ALIASES.get(key.upper())
        if mapped:
            for t in mapped:
                if t not in out:
                    out.append(t)
        else:
            upper = key.upper()
            if upper not in out:
                out.append(upper)
    return out


MAX_TEXT_PATTERNS = 30
MAX_TEXT_PATTERN_LEN = 200
WCMATCH_SPECIAL = set("#@.*?~[]-,`")


def _str_list(raw, name):
    """把字符串或字符串数组规范成去重后的非空字符串列表。"""
    if raw is None or raw == "":
        return []
    if isinstance(raw, (str, int, float)) and not isinstance(raw, bool):
        raw = [raw]
    if not isinstance(raw, list):
        raise ValueError(f"{name} 必须是字符串或字符串数组。")
    out = []
    for item in raw:
        s = str(item)
        if not s.strip():
            continue
        if len(s) > MAX_TEXT_PATTERN_LEN:
            raise ValueError(f"{name} 单项过长（最多 {MAX_TEXT_PATTERN_LEN} 字符）。")
        if s not in out:
            out.append(s)
    if len(out) > MAX_TEXT_PATTERNS:
        raise ValueError(f"{name} 最多 {MAX_TEXT_PATTERNS} 项。")
    return out


def escape_wcmatch_all(text):
    """把普通文字整体转义成 wcmatch 字面量。"""
    return "".join("`" + ch if ch in WCMATCH_SPECIAL else ch for ch in text)


def _collapse_stars(pat):
    while "**" in pat:
        pat = pat.replace("**", "*")
    return pat


def wildcard_to_wcmatch(pattern):
    """校验并转换 CAD 通配符：保留 * ? # @ 与 [..]/[~..] 字符集，其余特殊字符按字面量转义。"""
    out = []
    i, n = 0, len(pattern)
    while i < n:
        ch = pattern[i]
        if ch == "`":
            if i + 1 >= n:
                raise ValueError(f"通配符末尾的反引号无效：{pattern}")
            out.append("`" + pattern[i + 1])
            i += 2
            continue
        if ch == "[":
            j = pattern.find("]", i + 1)
            if j < 0:
                raise ValueError(f"通配符方括号未闭合：{pattern}")
            body = pattern[i + 1:j]
            if not body or body == "~" or "[" in body or "`" in body:
                raise ValueError(f"通配符字符集无效：{pattern}")
            out.append("[" + body + "]")
            i = j + 1
            continue
        if ch == "]":
            raise ValueError(f"通配符方括号不匹配：{pattern}")
        if ch in "*?#@":
            out.append(ch)
        elif ch in WCMATCH_SPECIAL:
            out.append("`" + ch)
        else:
            out.append(ch)
        i += 1
    return _collapse_stars("".join(out))


def regex_to_wcmatch(rx):
    """把常见的简单正则（^ $ . .* .+ \\d [..] [^..] a|b 与字面量）转成 wcmatch 模式列表；
    含分组、量词等复杂语法时报错，交给用户改写。"""
    results = []
    for alt in _split_top_alternation(rx):
        s = alt
        start = s.startswith("^")
        if start:
            s = s[1:]
        end = s.endswith("$") and not s.endswith("\\$")
        if end:
            s = s[:-1]
        out = []
        i, n = 0, len(s)
        while i < n:
            ch = s[i]
            nxt = s[i + 1] if i + 1 < n else ""
            if ch == ".":
                if nxt == "*":
                    out.append("*")
                    i += 2
                elif nxt == "+":
                    out.append("?*")
                    i += 2
                elif nxt in ("?", "{"):
                    raise ValueError(f"正则暂不支持该量词写法：{rx}")
                else:
                    out.append("?")
                    i += 1
                continue
            if ch == "\\":
                if not nxt:
                    raise ValueError(f"正则末尾的反斜杠无效：{rx}")
                if nxt == "d":
                    out.append("#")
                elif nxt.isalnum():
                    raise ValueError(f"正则暂不支持 \\{nxt}：{rx}")
                else:
                    out.append(escape_wcmatch_all(nxt))
                i += 2
            elif ch == "[":
                j = s.find("]", i + 1)
                if j < 0:
                    raise ValueError(f"正则方括号未闭合：{rx}")
                body = s[i + 1:j]
                if body.startswith("^"):
                    body = "~" + body[1:]
                body = body.replace("\\d", "0-9")
                if not body or body == "~" or "\\" in body or "[" in body or "`" in body:
                    raise ValueError(f"正则字符集暂不支持：{rx}")
                out.append("[" + body + "]")
                i = j + 1
            elif ch in "()|{}^$":
                raise ValueError(f"正则暂不支持分组/量词等复杂写法（{ch}）：{rx}")
            else:
                if ch in "*+?":
                    raise ValueError(f"正则暂不支持对单个字符使用量词 {ch}：{rx}")
                out.append(escape_wcmatch_all(ch))
                i += 1
            if i < n and s[i] in "*+?{":
                raise ValueError(f"正则暂不支持对单个字符/字符集使用量词：{rx}")
        pat = "".join(out)
        if not start:
            pat = "*" + pat
        if not end:
            pat = pat + "*"
        results.append(_collapse_stars(pat))
    return results


def _split_top_alternation(rx):
    parts, buf, depth, i = [], [], 0, 0
    while i < len(rx):
        ch = rx[i]
        if ch == "\\" and i + 1 < len(rx):
            buf.append(rx[i:i + 2])
            i += 2
            continue
        if ch == "[":
            depth = 1
        elif ch == "]":
            depth = 0
        if ch == "|" and depth == 0:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
        i += 1
    parts.append("".join(buf))
    if any(not p.strip("^$") for p in parts):
        raise ValueError(f"正则存在空分支：{rx}")
    return parts


def build_exclude_patterns(flt):
    """把排除条件（不包含 / 不匹配通配符）编译成大写 wcmatch 模式列表，命中任一即排除。"""
    pats = []
    for p in flt.get("text_not_contains") or []:
        pats.append(_collapse_stars("*" + escape_wcmatch_all(p) + "*"))
    for p in flt.get("text_not_wildcard") or []:
        pats.append(wildcard_to_wcmatch(p))
    out = []
    for p in pats:
        up = p.upper()
        if up not in out:
            out.append(up)
    return out


def build_text_patterns(flt):
    """把前缀/后缀/通配符/简单正则统一编译成大写 wcmatch 模式列表（满足任一即可）。"""
    pats = []
    for p in flt.get("text_prefix") or []:
        pats.append(escape_wcmatch_all(p) + "*")
    for p in flt.get("text_suffix") or []:
        pats.append("*" + escape_wcmatch_all(p))
    for p in flt.get("text_wildcard") or []:
        pats.append(wildcard_to_wcmatch(p))
    for p in flt.get("text_regex") or []:
        pats.extend(regex_to_wcmatch(p))
    out = []
    for p in pats:
        up = p.upper()
        if up not in out:
            out.append(up)
    return out


class SafetyRejectionError(ValueError):
    """安全白名单/禁令拒绝，不进行 AI 重试以免模型改换偏离用户原意的动作。"""


def _validate_step(raw_step, allow_none=False):
    if not isinstance(raw_step, dict):
        raise ValueError("指令步骤必须是 JSON 对象。")
    action = str(raw_step.get("action") or "").strip().upper()
    if action not in allowed_actions():
        raise SafetyRejectionError(f"不在白名单内的指令动作：{action or '（空）'}")
    if not allow_none and action == "NONE":
        raise ValueError("多步指令的每一步动作都必须明确，不能为 NONE。")

    raw_filter = raw_step.get("filter") or {}
    if not isinstance(raw_filter, dict):
        raise ValueError("filter 必须是 JSON 对象。")

    text_prefix = _str_list(raw_filter.get("text_prefix"), "text_prefix")
    text_suffix = _str_list(raw_filter.get("text_suffix"), "text_suffix")
    text_wildcard = _str_list(raw_filter.get("text_wildcard"), "text_wildcard")
    text_regex = _str_list(raw_filter.get("text_regex"), "text_regex")
    text_not_contains = _str_list(raw_filter.get("text_not_contains"), "text_not_contains")
    text_not_wildcard = _str_list(raw_filter.get("text_not_wildcard"), "text_not_wildcard")
    for w in text_wildcard + text_not_wildcard:
        wildcard_to_wcmatch(w)  # 提前校验，格式不对直接报错
    for rx in text_regex:
        regex_to_wcmatch(rx)

    types = normalize_types(raw_filter.get("types") or [])
    if action == "ALIGN":
        types = ["TEXT", "MTEXT"]
    prog_spec = lisp_program(action)
    if prog_spec and prog_spec["force_types"]:
        types = [t for t in types if t in prog_spec["force_types"]] or list(prog_spec["force_types"])

    raw_colors = raw_filter.get("colors") or []
    if isinstance(raw_colors, (int, str)):
        raw_colors = [raw_colors]
    colors = []
    for c in raw_colors:
        aci = parse_color_value(c)
        if aci not in colors:
            colors.append(aci)

    raw_not_colors = raw_filter.get("not_colors") or raw_filter.get("exclude_colors") or []
    if isinstance(raw_not_colors, (int, str)):
        raw_not_colors = [raw_not_colors]
    not_colors = []
    for c in raw_not_colors:
        aci = parse_color_value(c)
        if aci not in not_colors:
            not_colors.append(aci)
    if colors and not_colors and set(colors) <= set(not_colors):
        raise ValueError("颜色筛选互相矛盾：要选的颜色全部被排除了。")

    raw_layers = raw_filter.get("layers") or []
    if isinstance(raw_layers, str):
        raw_layers = [raw_layers]
    layers = [str(x).strip() for x in raw_layers if str(x).strip()]

    text_contains = str(raw_filter.get("text_contains") or "")

    raw_height = raw_filter.get("height", None)
    height_filter = None
    if raw_height is not None and raw_height != "":
        if isinstance(raw_height, (int, float)) and not isinstance(raw_height, bool):
            val = float(raw_height)
            if val <= 0:
                raise ValueError(f"筛选字高必须大于 0：{val}")
            height_filter = val
        elif isinstance(raw_height, list) and len(raw_height) == 2:
            lo, hi = float(raw_height[0]), float(raw_height[1])
            if lo <= 0 or hi <= 0 or lo > hi:
                raise ValueError(f"筛选字高范围无效：{raw_height}")
            height_filter = [lo, hi]
        else:
            raise ValueError(f"筛选字高格式无效：{raw_height}")

    flt = {
        "from_previous": bool(raw_filter.get("from_previous")) and raw_filter.get("from_previous") not in ("false", "0"),
        "types": types,
        "colors": colors,
        "not_colors": not_colors,
        "layers": layers,
        "text_contains": text_contains,
        "text_prefix": text_prefix,
        "text_suffix": text_suffix,
        "text_wildcard": text_wildcard,
        "text_regex": text_regex,
        "text_not_contains": text_not_contains,
        "text_not_wildcard": text_not_wildcard,
        "height": height_filter,
    }
    if (text_prefix or text_suffix or text_wildcard or text_regex or text_not_contains or text_not_wildcard) and not flt["types"]:
        flt["types"] = ["TEXT", "MTEXT"]

    raw_params = raw_step.get("params") or {}
    if not isinstance(raw_params, dict):
        raise ValueError("params 必须是 JSON 对象。")
    params = {}

    if action == "RUN_COMMAND":
        cmd = str(raw_params.get("command") or raw_params.get("cmd") or "").strip().upper()
        if not CMD_NAME_RE.match(cmd):
            raise ValueError(f"RUN_COMMAND 的 command 无效（只允许字母/数字/下划线/点/短横线）：{cmd or '（空）'}")
        base_cmd = normalize_cmd_base(cmd)
        if not base_cmd or base_cmd in FORBIDDEN_COMMANDS:
            raise SafetyRejectionError(f"出于安全限制，禁止通过 AI 自动执行该命令：{cmd}")
        params["command"] = cmd
    elif action == "SET_COLOR":
        val = raw_params["color"] if ("color_index" not in raw_params and "color" in raw_params) else raw_params.get("color_index")
        if val is None:
            raise ValueError("SET_COLOR 缺少 color_index 参数。")
        params["color_index"] = parse_color_value(val)
    elif action == "SET_HEIGHT":
        h = float(raw_params.get("height", 0))
        if h <= 0:
            raise ValueError("SET_HEIGHT 的 height 必须大于 0。")
        params["height"] = h
    elif action == "SET_WIDTH":
        w = float(raw_params.get("width_factor", 0))
        if w <= 0:
            raise ValueError("SET_WIDTH 的 width_factor 必须大于 0。")
        params["width_factor"] = w
    elif action == "SET_LAYER":
        layer = str(raw_params.get("layer") or "").strip()
        if not layer:
            raise ValueError("SET_LAYER 缺少 layer 参数。")
        params["layer"] = layer
    elif action == "ALIGN":
        direction = str(raw_params.get("direction") or "").strip().upper()
        if direction not in ALLOWED_ALIGN:
            raise ValueError(f"ALIGN 的 direction 无效：{direction}")
        params["direction"] = direction
    elif action == "ARRANGE":
        spacing = float(raw_params.get("spacing", 5.0))
        if spacing <= 0:
            raise ValueError("ARRANGE 的 spacing 必须大于 0。")
        params["spacing"] = spacing
    elif action == "MOVE":
        if "dx" not in raw_params and "dy" not in raw_params:
            raise ValueError("MOVE 缺少 dx/dy 参数。")
        dx = float(raw_params.get("dx", 0.0))
        dy = float(raw_params.get("dy", 0.0))
        if dx == 0.0 and dy == 0.0:
            raise ValueError("MOVE 的位移 dx 和 dy 不能同时为 0。")
        params["dx"] = dx
        params["dy"] = dy
    elif action == "REPLACE_TEXT":
        pairs = raw_params.get("replacements")
        if not pairs and "search" in raw_params:
            pairs = [{"search": raw_params.get("search"), "replace": raw_params.get("replace", "")}]
        if not isinstance(pairs, list) or not pairs:
            raise ValueError("REPLACE_TEXT 缺少 replacements 列表。")
        clean_pairs = []
        for p in pairs:
            if not isinstance(p, dict):
                raise ValueError("replacements 条目必须是对象。")
            s = str(p.get("search") if p.get("search") is not None else p.get("search_text") or "")
            r = str(p.get("replace") if p.get("replace") is not None else p.get("replace_text") or "")
            if s == "":
                raise ValueError("REPLACE_TEXT 的 search 不能为空。")
            clean_pairs.append({"search": s, "replace": r})
        params["replacements"] = clean_pairs
    elif action == "LINE_EDIT":
        mode = str(raw_params.get("mode") or "").strip().upper()
        side = str(raw_params.get("side") or "").strip().upper()
        dist = float(raw_params.get("distance", 0))
        if mode not in ALLOWED_LINE_MODES:
            raise ValueError(f"LINE_EDIT 的 mode 无效：{mode}")
        if side not in ALLOWED_SIDES:
            raise ValueError(f"LINE_EDIT 的 side 无效：{side}")
        if dist <= 0:
            raise ValueError("LINE_EDIT 的 distance 必须大于 0。")
        params["mode"] = mode
        params["side"] = side
        params["distance"] = dist

    if prog_spec:
        params = prog_mod.validate_params(prog_spec, raw_params, parse_color_value)

    summary = str(raw_step.get("summary") or "").strip() or action_label(action)
    return {
        "summary": summary,
        "filter": flt,
        "action": action,
        "params": params,
    }


def validate_and_normalize_plan(raw, forced_scope="auto", instruction="", has_selection=False):
    """校验 AI 返回的指令单（支持单步及 steps 多步）并规范化，非法动作或禁令直接抛出 ValueError。"""
    if not isinstance(raw, dict):
        raise ValueError("AI 返回的不是 JSON 对象。")

    scope = str(raw.get("scope") or "auto").strip().lower()
    if scope not in ALLOWED_SCOPES:
        scope = "auto"
    if forced_scope in ("selection", "space"):
        scope = forced_scope
    elif forced_scope == "auto" and has_selection and scope == "space":
        if not any(kw in instruction for kw in FULL_DRAWING_KEYWORDS):
            scope = "selection"

    raw_notes = raw.get("notes") or []
    if isinstance(raw_notes, str):
        raw_notes = [raw_notes]
    notes = [str(x).strip() for x in raw_notes if str(x).strip()]

    raw_steps = raw.get("steps")
    if raw_steps is not None:
        if not isinstance(raw_steps, list):
            raise ValueError("steps 必须是 JSON 数组。")
        if len(raw_steps) == 0:
            if str(raw.get("action") or "").strip().upper() != "NONE":
                raise ValueError("steps 列表不能为空。")
        else:
            if len(raw_steps) > MAX_STEPS:
                raise ValueError(f"多步指令最多支持 {MAX_STEPS} 步，当前为 {len(raw_steps)} 步。")
            norm_steps = [_validate_step(st, allow_none=False) for st in raw_steps]
            norm_steps[0]["filter"]["from_previous"] = False
            for k, st in enumerate(norm_steps[:-1], 1):
                if st["action"] == "RUN_COMMAND" and plugin_is_interactive(st["params"]["command"]):
                    raise ValueError(
                        f"第 {k} 步的插件命令 {st['params']['command']} 需要在 CAD 里继续点选或输入，只能放在最后一步。")
            if len(norm_steps) == 1:
                only = norm_steps[0]
                top_summary = str(raw.get("summary") or "").strip() or only["summary"]
                return {
                    "summary": top_summary,
                    "scope": scope,
                    "filter": only["filter"],
                    "action": only["action"],
                    "params": only["params"],
                    "notes": notes,
                }
            top_summary = str(raw.get("summary") or "").strip() or "；".join(s["summary"] for s in norm_steps)
            return {
                "summary": top_summary,
                "scope": scope,
                "action": "MULTI",
                "steps": norm_steps,
                "notes": notes,
            }

    step = _validate_step(raw, allow_none=True)
    step["filter"]["from_previous"] = False
    return {
        "summary": step["summary"],
        "scope": scope,
        "filter": step["filter"],
        "action": step["action"],
        "params": step["params"],
        "notes": notes,
    }


def has_filter_conditions(flt):
    return bool(
        flt.get("from_previous")
        or flt.get("types")
        or flt.get("colors")
        or flt.get("not_colors")
        or flt.get("layers")
        or flt.get("text_contains")
        or flt.get("text_prefix")
        or flt.get("text_suffix")
        or flt.get("text_wildcard")
        or flt.get("text_regex")
        or flt.get("text_not_contains")
        or flt.get("text_not_wildcard")
        or flt.get("height") is not None
    )


def resolve_effective_scope(plan, has_selection):
    scope = plan["scope"]
    if scope in ("selection", "space"):
        return scope
    if has_selection:
        return "selection"
    if any(not has_filter_conditions(s["filter"]) and s["action"] != "SELECT" for s in get_plan_steps(plan)):
        return "selection"
    return "space"


def _format_filter_text(flt):
    conds = []
    if flt.get("from_previous"):
        conds.append("沿用上一步命中的对象")
    if flt.get("types"):
        conds.append("类型=" + "/".join(flt["types"]))
    if flt.get("colors"):
        conds.append("颜色=" + "、".join(color_label(c) for c in flt["colors"]))
    if flt.get("not_colors"):
        conds.append("排除颜色=" + "、".join(color_label(c) for c in flt["not_colors"]))
    if flt.get("layers"):
        conds.append("图层=" + "、".join(flt["layers"]))
    if flt.get("text_contains"):
        conds.append(f"文字包含“{flt['text_contains']}”")
    pat_conds = []
    if flt.get("text_prefix"):
        pat_conds.append("开头为" + "/".join(f"“{x}”" for x in flt["text_prefix"]))
    if flt.get("text_suffix"):
        pat_conds.append("结尾为" + "/".join(f"“{x}”" for x in flt["text_suffix"]))
    if flt.get("text_wildcard"):
        pat_conds.append("通配符" + "/".join(f"“{x}”" for x in flt["text_wildcard"]))
    if flt.get("text_regex"):
        pat_conds.append("正则" + "/".join(f"“{x}”" for x in flt["text_regex"]))
    if pat_conds:
        conds.append("文字" + " 或 ".join(pat_conds) + f"（wcmatch：{'，'.join(build_text_patterns(flt))}）")
    ex_conds = []
    if flt.get("text_not_contains"):
        ex_conds.append("包含" + "/".join(f"“{x}”" for x in flt["text_not_contains"]))
    if flt.get("text_not_wildcard"):
        ex_conds.append("匹配通配符" + "/".join(f"“{x}”" for x in flt["text_not_wildcard"]))
    if ex_conds:
        conds.append("排除文字" + " 或 ".join(ex_conds) + "的对象")
    if flt.get("height") is not None:
        h = flt["height"]
        conds.append(f"字高={h[0]}~{h[1]}" if isinstance(h, list) else f"字高={h}")
    return "；".join(conds) if conds else "（不限条件，直接作用于范围内对象）"


def _format_action_text(step):
    action = step["action"]
    p = step["params"]
    act_desc = action_label(action)
    prog_spec = lisp_program(action)
    if prog_spec:
        act_desc += prog_mod.format_params(prog_spec, p)
        if prog_spec["confirm"]:
            act_desc += "（需二次确认）"
        return act_desc
    if action == "RUN_COMMAND":
        act_desc += f" → {p['command']}"
        try:
            plug = plugin_mod.load_commands().get(normalize_cmd_base(p["command"]))
        except Exception:
            plug = None
        if plug and plug.get("desc"):
            act_desc += f"（{plug['desc']}）"
        if plug and plug.get("interactive"):
            act_desc += "【需在 CAD 中继续点选或输入】"
        if is_step_confirm_required(step):
            act_desc += "（不在安全白名单内，需二次确认）"
    elif action == "SET_COLOR":
        act_desc += f" → {color_label(p['color_index'])}"
    elif action == "SET_HEIGHT":
        act_desc += f" → {p['height']}"
    elif action == "SET_WIDTH":
        act_desc += f" → {p['width_factor']}"
    elif action == "SET_LAYER":
        act_desc += f" → {p['layer']}"
    elif action == "ALIGN":
        cmd = ALIGN_TO_PLUGIN_CMD.get(p["direction"], "")
        act_desc += f" → {ALIGN_LABELS.get(p['direction'], p['direction'])}（调用命令 {cmd}）"
    elif action == "ARRANGE":
        act_desc += f"（行距 {p['spacing']}）"
    elif action == "MOVE":
        act_desc += f"（dx={p['dx']}, dy={p['dy']}）"
    elif action == "REPLACE_TEXT":
        pairs = "；".join(f"“{x['search']}”→“{x['replace']}”" for x in p["replacements"])
        act_desc += f"（{pairs}）"
    elif action == "LINE_EDIT":
        mode_zh = "延长" if p["mode"] == "EXTEND" else "缩短"
        act_desc += f"（{SIDE_LABELS.get(p['side'], p['side'])}{mode_zh} {p['distance']}）"
    elif action == "DELETE":
        act_desc += "（需二次确认）"
    return act_desc


def format_plan_text(plan, eff_scope=None):
    lines = [f"指令摘要：{plan['summary']}"]
    scope_val = eff_scope or (plan.get("_meta") or {}).get("eff_scope") or plan["scope"]
    scope_map = {"auto": "自动判断", "selection": "仅当前选中对象", "space": "当前空间全部"}
    lines.append(f"作用范围：{scope_map.get(scope_val, scope_val)}")

    if is_multi_step(plan):
        steps = plan["steps"]
        lines.append(f"执行步骤（共 {len(steps)} 步，按顺序执行）：")
        for idx, step in enumerate(steps, 1):
            lines.append(f"  {idx}. {step['summary']}")
            lines.append(f"     筛选：{_format_filter_text(step['filter'])}")
            lines.append(f"     动作：{_format_action_text(step)}")
    else:
        lines.append("筛选条件：" + _format_filter_text(plan["filter"]))
        lines.append(f"执行动作：{_format_action_text(plan)}")

    if plan.get("notes"):
        lines.append("备注：" + "；".join(plan["notes"]))
    return "\r\n".join(lines)


# ---------------- CAD 进程内 AutoLISP 代码生成器（确定性白名单） ----------------
def lisp_str(s):
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"').replace("\r", "").replace("\n", "\\n") + '"'


def lisp_path(p):
    return lisp_str(str(p).replace("\\", "/"))


def lisp_list_str(items):
    return "'(" + " ".join(lisp_str(x) for x in items) + ")" if items else "nil"


def lisp_list_int(items):
    return "'(" + " ".join(str(int(x)) for x in items) + ")" if items else "nil"


def lisp_num(v):
    s = f"{float(v):.6f}".rstrip("0").rstrip(".")
    if s in ("", "-0"):
        return "0.0"
    if "." not in s:
        s += ".0"
    if s.startswith("."):
        s = "0" + s
    elif s.startswith("-."):
        s = "-0" + s[1:]
    return s


def escape_wcmatch_keep_wildcards(pattern):
    """保留 * 与 ? 通配符，转义其余 wcmatch 特殊字符（# @ . ~ [ ] , `）。"""
    out = []
    for ch in pattern:
        if ch in "#@.~[],`":
            out.append("`" + ch)
        else:
            out.append(ch)
    return "".join(out)


def build_capture_lisp(out_file):
    """生成 0.01 秒级预选捕获 LISP：在 CAD 进程内把 (ssget "_I") 存入 *aicmd:ss* 并输出数量，零 COM 遍历。"""
    return f"""(progn
  (setq *aicmd:ss* (ssget "_I"))
  (if *aicmd:ss* (sssetfirst nil *aicmd:ss*))
  (setq _f (open {lisp_path(out_file)} "w"))
  (if _f
    (progn
      (write-line (itoa (if *aicmd:ss* (sslength *aicmd:ss*) 0)) _f)
      (close _f)
    )
  )
  (princ)
)
"""


def _build_filter_args(flt):
    types_upper = [t.upper() for t in flt["types"]]
    colors = [int(c) for c in flt["colors"]]
    not_colors = [int(c) for c in flt.get("not_colors") or []]
    exact_layers = [x.upper() for x in flt["layers"] if "*" not in x and "?" not in x]
    wild_layers = [escape_wcmatch_keep_wildcards(x.upper()) for x in flt["layers"] if "*" in x or "?" in x]
    text_contains = flt["text_contains"].upper()
    text_patterns = build_text_patterns(flt)
    exclude_patterns = build_exclude_patterns(flt)
    height_flt = flt["height"]
    if isinstance(height_flt, list):
        h_min, h_max = float(height_flt[0]), float(height_flt[1])
    elif height_flt is not None:
        h_min = h_max = float(height_flt)
    else:
        h_min = h_max = -1.0

    dxf_filter_parts = ['(cons 410 (getvar "CTAB"))']
    dxf_types = [TYPE_TO_DXF[t] for t in types_upper if t in TYPE_TO_DXF]
    if dxf_types and len(dxf_types) == len(types_upper):
        dxf_filter_parts.append(f'(cons 0 {lisp_str(",".join(dxf_types))})')
    if flt["layers"] and all(not (set(x) & DXF_WILDCARD_CHARS) for x in flt["layers"]):
        dxf_filter_parts.append(f'(cons 8 {lisp_str(",".join(flt["layers"]))})')
    ssget_x_expr = f'(ssget "_X" (list {" ".join(dxf_filter_parts)}))'
    return types_upper, colors, not_colors, exact_layers, wild_layers, text_contains, text_patterns, exclude_patterns, h_min, h_max, ssget_x_expr


def _build_action_body(action, params, count_only=False, wrap_undo=True):
    undo_start = "(vla-StartUndoMark _doc)\n      (setq _undo-open T)\n" if wrap_undo else ""
    undo_end = "(vla-EndUndoMark _doc)\n      (setq _undo-open nil)\n" if wrap_undo else ""
    if count_only:
        return """
      (setq _done (length _matched))
      (setq _msg (strcat "COUNT|" (itoa _done)))
"""
    prog_spec = lisp_program(action)
    if prog_spec:
        body = prog_mod.render_lisp(prog_spec, params, lisp_str, lisp_num)
        body = "\n".join("      " + ln if ln.strip() else ln for ln in body.splitlines())
        u0 = undo_start if prog_spec["modify"] else ""
        u1 = undo_end if prog_spec["modify"] else ""
        return f"""
      {u0}      ;; 指令集小程序 {prog_spec['name']}（{prog_spec['file']}）
{body}
      {u1}      (setq _msg (strcat "OK|" (itoa _done) "|" (itoa _skip)))
"""
    if action in ("SELECT", "RUN_COMMAND", "ALIGN"):
        return """
      (setq _sel (ssadd))
      (foreach _e _matched (ssadd _e _sel))
      (sssetfirst nil _sel)
      (setq _done (length _matched))
      (setq _msg (strcat "SELECTED|" (itoa _done)))
"""
    if action == "SET_COLOR":
        aci = int(params["color_index"])
        # 使用 vla-put-Color 写入 ACI 颜色（ActiveX 写 Color 会同步清除真彩色 420 与配色簿 430）
        return f"""
      {undo_start}      (foreach _e _matched
        (if (vl-catch-all-error-p
              (vl-catch-all-apply 'vla-put-Color (list (vlax-ename->vla-object _e) {aci})))
          (setq _skip (1+ _skip))
          (setq _done (1+ _done))
        )
      )
      {undo_end}      (setq _msg (strcat "OK|" (itoa _done) "|" (itoa _skip)))
"""
    if action == "SET_HEIGHT":
        h = lisp_num(params["height"])
        return f"""
      {undo_start}      (foreach _e _matched
        (setq _ed (entget _e))
        (if (and _ed (member (strcase (cdr (assoc 0 _ed))) '("TEXT" "MTEXT")))
          (if (entmod (subst (cons 40 {h}) (assoc 40 _ed) _ed))
            (setq _done (1+ _done))
            (setq _skip (1+ _skip))
          )
          (setq _skip (1+ _skip))
        )
      )
      {undo_end}      (setq _msg (strcat "OK|" (itoa _done) "|" (itoa _skip)))
"""
    if action == "SET_WIDTH":
        wf = lisp_num(params["width_factor"])
        return f"""
      {undo_start}      (foreach _e _matched
        (setq _ed (entget _e))
        (if (and _ed (= (strcase (cdr (assoc 0 _ed))) "TEXT"))
          (progn
            (if (assoc 41 _ed)
              (setq _ed (subst (cons 41 {wf}) (assoc 41 _ed) _ed))
              (setq _ed (append _ed (list (cons 41 {wf}))))
            )
            (if (entmod _ed) (setq _done (1+ _done)) (setq _skip (1+ _skip)))
          )
          (setq _skip (1+ _skip))
        )
      )
      {undo_end}      (setq _msg (strcat "OK|" (itoa _done) "|" (itoa _skip)))
"""
    if action == "SET_LAYER":
        lay = lisp_str(params["layer"])
        return f"""
      (if (not (tblsearch "LAYER" {lay}))
        (setq _msg (strcat "ERR|目标图层不存在: " {lay}))
        (progn
          {undo_start}          (foreach _e _matched
            (setq _ed (entget _e))
            (if (and _ed (entmod (subst (cons 8 {lay}) (assoc 8 _ed) _ed)))
              (setq _done (1+ _done))
              (setq _skip (1+ _skip))
            )
          )
          {undo_end}          (setq _msg (strcat "OK|" (itoa _done) "|" (itoa _skip)))
        )
      )
"""
    if action == "MOVE":
        dx, dy = lisp_num(params["dx"]), lisp_num(params["dy"])
        return f"""
      {undo_start}      (setq _p0 (vlax-3d-point '(0.0 0.0 0.0)) _p1 (vlax-3d-point (list {dx} {dy} 0.0)))
      (foreach _e _matched
        (if (vl-catch-all-error-p (vl-catch-all-apply 'vla-Move (list (vlax-ename->vla-object _e) _p0 _p1)))
          (setq _skip (1+ _skip))
          (setq _done (1+ _done))
        )
      )
      {undo_end}      (setq _msg (strcat "OK|" (itoa _done) "|" (itoa _skip)))
"""
    if action == "REPLACE_TEXT":
        pairs_lisp = "'(" + " ".join(f'({lisp_str(p["search"])} . {lisp_str(p["replace"])})' for p in params["replacements"]) + ")"
        return f"""
      {undo_start}      (setq _pairs {pairs_lisp})
      (foreach _e _matched
        (setq _ed (entget _e))
        (if (and _ed (member (strcase (cdr (assoc 0 _ed))) '("TEXT" "MTEXT")))
          (progn
            (setq _obj (vlax-ename->vla-object _e))
            (setq _old (vl-catch-all-apply 'vla-get-TextString (list _obj)))
            (if (not (vl-catch-all-error-p _old))
              (progn
                (setq _new _old)
                (foreach _pr _pairs
                  (setq _new (_aicmd:replace-all _new (car _pr) (cdr _pr)))
                )
                (if (/= _new _old)
                  (if (vl-catch-all-error-p (vl-catch-all-apply 'vla-put-TextString (list _obj _new)))
                    (setq _skip (1+ _skip))
                    (setq _done (1+ _done))
                  )
                )
              )
              (setq _skip (1+ _skip))
            )
          )
          (setq _skip (1+ _skip))
        )
      )
      {undo_end}      (setq _msg (strcat "OK|" (itoa _done) "|" (itoa _skip)))
"""
    if action == "ARRANGE":
        sp = lisp_num(params["spacing"])
        return f"""
      (setq _items nil)
      (foreach _e _matched
        (setq _ed (entget _e))
        (if (and _ed (member (strcase (cdr (assoc 0 _ed))) '("TEXT" "MTEXT")))
          (progn
            (setq _bb (_aicmd:bbox _e))
            (if _bb (setq _items (cons (list _e (car _bb) (cadr _bb)) _items)) (setq _skip (1+ _skip)))
          )
          (setq _skip (1+ _skip))
        )
      )
      (if (< (length _items) 2)
        (setq _msg "ERR|至少需要 2 个文字对象才能等距排列。")
        (progn
          (setq _sorted (_aicmd:sort-top _items))
          (setq _bx (car (cadr (car _sorted))) _btop (cadr (caddr (car _sorted))) _idx 0)
          {undo_start}          (foreach _it _sorted
            (setq _dx (- _bx (car (cadr _it))) _dy (- (- _btop (* _idx {sp})) (cadr (caddr _it))))
            (if (or (> (abs _dx) 1e-6) (> (abs _dy) 1e-6))
              (if (vl-catch-all-error-p
                    (vl-catch-all-apply 'vla-Move
                      (list (vlax-ename->vla-object (car _it))
                            (vlax-3d-point '(0.0 0.0 0.0))
                            (vlax-3d-point (list _dx _dy 0.0)))))
                (setq _skip (1+ _skip))
                (setq _done (1+ _done))
              )
              (setq _done (1+ _done))
            )
            (setq _idx (1+ _idx))
          )
          {undo_end}          (setq _msg (strcat "OK|" (itoa _done) "|" (itoa _skip)))
        )
      )
"""
    if action == "LINE_EDIT":
        sign = "1.0" if params["mode"] == "EXTEND" else "-1.0"
        dist = lisp_num(params["distance"])
        side = params["side"]
        cond_expr = {
            "RIGHT": "(>= (car _ep) (car _sp))",
            "LEFT": "(<= (car _ep) (car _sp))",
            "UP": "(>= (cadr _ep) (cadr _sp))",
            "DOWN": "(<= (cadr _ep) (cadr _sp))",
        }[side]
        return f"""
      {undo_start}      (foreach _e _matched
        (setq _ed (entget _e))
        (if (and _ed (= (strcase (cdr (assoc 0 _ed))) "LINE"))
          (progn
            (setq _sp (cdr (assoc 10 _ed)) _ep (cdr (assoc 11 _ed)))
            (setq _dx (- (car _ep) (car _sp)) _dy (- (cadr _ep) (cadr _sp)))
            (setq _len (sqrt (+ (* _dx _dx) (* _dy _dy))))
            (if (and (> _len 1e-6) (or (> {sign} 0.0) (< {dist} _len)))
              (progn
                (setq _ux (/ _dx _len) _uy (/ _dy _len) _d (* {sign} {dist}))
                (if {cond_expr}
                  (setq _ed (subst (list 11 (+ (car _ep) (* _ux _d)) (+ (cadr _ep) (* _uy _d)) (caddr _ep)) (assoc 11 _ed) _ed))
                  (setq _ed (subst (list 10 (- (car _sp) (* _ux _d)) (- (cadr _sp) (* _uy _d)) (caddr _sp)) (assoc 10 _ed) _ed))
                )
                (if (entmod _ed) (setq _done (1+ _done)) (setq _skip (1+ _skip)))
              )
              (setq _skip (1+ _skip))
            )
          )
          (setq _skip (1+ _skip))
        )
      )
      {undo_end}      (setq _msg (strcat "OK|" (itoa _done) "|" (itoa _skip)))
"""
    if action == "DELETE":
        return f"""
      {undo_start}      (foreach _e _matched
        (if (entdel _e) (setq _done (1+ _done)) (setq _skip (1+ _skip)))
      )
      {undo_end}      (setq _msg (strcat "OK|" (itoa _done) "|" (itoa _skip)))
"""
    return '(setq _msg "ERR|不支持的动作")'


def _lisp_common_helpers(out_file):
    return f"""  (defun _aicmd:lay-colors (/ _tbl _res _c)
    (setq _tbl (tblnext "LAYER" T) _res nil)
    (while _tbl
      (setq _c (cdr (assoc 62 _tbl)))
      (setq _res (cons (cons (strcase (cdr (assoc 2 _tbl))) (if _c (abs _c) 7)) _res))
      (setq _tbl (tblnext "LAYER"))
    )
    _res
  )
  (defun _aicmd:plain-text (_ed / _tp _s _p)
    (setq _tp (strcase (cdr (assoc 0 _ed))) _s "")
    (if (= _tp "MTEXT")
      (foreach _p _ed (if (or (= (car _p) 3) (= (car _p) 1)) (setq _s (strcat _s (cdr _p)))))
      (if (assoc 1 _ed) (setq _s (cdr (assoc 1 _ed))))
    )
    _s
  )
  (defun _aicmd:match-text (_ed / _s _n _i _c _nx _out _bs)
    ;; 去掉 MTEXT 格式码（花括号、反斜杠 f/C/H..; 与 P 换行等）并去首尾空白，供前缀/后缀/通配符匹配
    (setq _s (_aicmd:plain-text _ed) _n (strlen _s) _i 1 _out "" _bs (chr 92))
    (if (= (strcase (cdr (assoc 0 _ed))) "MTEXT")
      (while (<= _i _n)
        (setq _c (substr _s _i 1))
        (cond
          ((member _c (list (chr 123) (chr 125))) (setq _i (1+ _i)))
          ((= _c _bs)
            (setq _nx (substr _s (1+ _i) 1))
            (cond
              ((member _nx (list _bs (chr 123) (chr 125))) (setq _out (strcat _out _nx) _i (+ _i 2)))
              ((member (strcase _nx) '("P" "~")) (setq _out (strcat _out " ") _i (+ _i 2)))
              ((member (strcase _nx) '("L" "O" "K" "")) (setq _i (+ _i 2)))
              (T
                (setq _i (+ _i 2))
                (while (and (<= _i _n) (/= (substr _s _i 1) ";")) (setq _i (1+ _i)))
                (setq _i (1+ _i))
              )
            )
          )
          (T (setq _out (strcat _out _c) _i (1+ _i)))
        )
      )
      (setq _out _s)
    )
    (strcase (vl-string-trim (strcat " " (chr 9)) _out))
  )
  (defun _aicmd:replace-all (_str _old _new / _pos _olen _out)
    (setq _olen (strlen _old) _out "")
    (if (= _olen 0) _str
      (progn
        (while (setq _pos (vl-string-search _old _str))
          (setq _out (strcat _out (substr _str 1 _pos) _new))
          (setq _str (substr _str (+ _pos _olen 1)))
        )
        (strcat _out _str)
      )
    )
  )
  (defun _aicmd:bbox (_e / _v _mn _mx _res)
    (setq _v (vlax-ename->vla-object _e))
    (setq _res (vl-catch-all-apply 'vla-GetBoundingBox (list _v '_mn '_mx)))
    (if (vl-catch-all-error-p _res)
      nil
      (list (vlax-safearray->list _mn) (vlax-safearray->list _mx))
    )
  )
  (defun _aicmd:sort-top (_lst / _res _x _y _placed _out)
    (setq _res nil)
    (foreach _x _lst
      (setq _placed nil _out nil)
      (foreach _y _res
        (if (and (not _placed) (> (cadr (caddr _x)) (cadr (caddr _y))))
          (setq _out (cons _x _out) _placed T)
        )
        (setq _out (cons _y _out))
      )
      (if (not _placed) (setq _out (cons _x _out)))
      (setq _res (reverse _out))
    )
    _res
  )
  (defun _aicmd:filter (_src _lcols _want-types _want-colors _not-colors _want-exact-layers _want-wild-layers _want-sub _want-pats _want-xpats _hmin _hmax
                        / _scanned _matched _i _e _ed _ok _tp _layu _lm _rc _ec _cm _hh _pt _pm)
    (setq _scanned (if _src (sslength _src) 0) _matched nil _i 0)
    (while (< _i _scanned)
      (setq _e (ssname _src _i) _ed (if _e (entget _e) nil) _ok (not (null _ed)))
      (if _ok
        (progn
          (setq _tp (strcase (cdr (assoc 0 _ed))))
          (if (and _ok _want-types)
            (if (not (or (member _tp _want-types) (and (member "DIMENSION" _want-types) (wcmatch _tp "*DIMENSION"))))
              (setq _ok nil)
            )
          )
          (if (and _ok (or _want-exact-layers _want-wild-layers))
            (progn
              (setq _layu (strcase (cdr (assoc 8 _ed))) _lm nil)
              (if (and _want-exact-layers (member _layu _want-exact-layers)) (setq _lm T))
              (if (and (not _lm) _want-wild-layers)
                (foreach _lp _want-wild-layers (if (wcmatch _layu _lp) (setq _lm T)))
              )
              (if (not _lm) (setq _ok nil))
            )
          )
          (if (and _ok _want-colors)
            (if (assoc 420 _ed)
              (setq _ok nil)
              (progn
                (setq _rc (cdr (assoc 62 _ed)))
                (if (null _rc) (setq _rc 256))
                (setq _ec (if (= _rc 256) (cond ((cdr (assoc (strcase (cdr (assoc 8 _ed))) _lcols))) (T 7)) _rc))
                (setq _cm nil)
                (foreach _wc _want-colors
                  (if (if (= _wc 256) (= _rc 256) (= _ec _wc)) (setq _cm T))
                )
                (if (not _cm) (setq _ok nil))
              )
            )
          )
          (if (and _ok _not-colors (not (assoc 420 _ed)))
            (progn
              ;; 排除颜色：按实际显示颜色（随层取图层色）判断，命中任一即排除；真彩色对象不按 ACI 排除
              (setq _rc (cdr (assoc 62 _ed)))
              (if (null _rc) (setq _rc 256))
              (setq _ec (if (= _rc 256) (cond ((cdr (assoc (strcase (cdr (assoc 8 _ed))) _lcols))) (T 7)) _rc))
              (foreach _wc _not-colors
                (if (and _ok (if (= _wc 256) (= _rc 256) (= _ec _wc))) (setq _ok nil))
              )
            )
          )
          (if (and _ok (/= _want-sub ""))
            (if (member _tp '("TEXT" "MTEXT"))
              (if (null (vl-string-search _want-sub (strcase (_aicmd:plain-text _ed)))) (setq _ok nil))
              (setq _ok nil)
            )
          )
          (if (and _ok _want-pats)
            (if (member _tp '("TEXT" "MTEXT"))
              (progn
                (setq _pt (_aicmd:match-text _ed) _pm nil)
                (foreach _wp _want-pats (if (and (not _pm) (wcmatch _pt _wp)) (setq _pm T)))
                (if (not _pm) (setq _ok nil))
              )
              (setq _ok nil)
            )
          )
          (if (and _ok _want-xpats)
            (if (member _tp '("TEXT" "MTEXT"))
              (progn
                (setq _pt (_aicmd:match-text _ed))
                (foreach _wp _want-xpats (if (and _ok (wcmatch _pt _wp)) (setq _ok nil)))
              )
              (setq _ok nil)
            )
          )
          (if (and _ok (> _hmin 0.0))
            (if (member _tp '("TEXT" "MTEXT"))
              (progn
                (setq _hh (cdr (assoc 40 _ed)))
                (if (or (null _hh) (< _hh (- _hmin 0.01)) (> _hh (+ _hmax 0.01))) (setq _ok nil))
              )
              (setq _ok nil)
            )
          )
          (if _ok (setq _matched (cons _e _matched)))
        )
      )
      (setq _i (1+ _i))
    )
    (reverse _matched)
  )
  (defun _aicmd:list->ss (_lst / _ss)
    (setq _ss (ssadd))
    (foreach _e _lst (if (and _e (entget _e)) (ssadd _e _ss)))
    (if (> (sslength _ss) 0) _ss nil)
  )
  (defun _aicmd:write-result (_line / _f)
    (setq _f (open {lisp_path(out_file)} "w"))
    (if _f
      (progn
        (write-line _line _f)
        (close _f)
      )
    )
  )
  (defun _aicmd:write-lines (_lines / _f _ln)
    (setq _f (open {lisp_path(out_file)} "w"))
    (if _f
      (progn
        (foreach _ln _lines (write-line _ln _f))
        (close _f)
      )
    )
  )"""


def _source_ss_code(flt, eff_scope, ssget_x_expr):
    """本步的候选集合：沿用上一步命中（*aicmd:prev*），或当前预选，或当前空间。"""
    if flt.get("from_previous"):
        return '(setq _src (_aicmd:list->ss *aicmd:prev*))'
    if eff_scope == "selection":
        return '(setq _src (if *aicmd:ss* *aicmd:ss* (ssget "_I")))'
    return f'(setq _src {ssget_x_expr})'


def build_exec_lisp(plan, eff_scope, out_file, count_only=False):
    """根据白名单校验后的单步 plan（或 step）生成 CAD 进程内原生执行 LISP，含局部 *error* 与 UndoMark 兜底。
    当 count_only=True 时只做过滤计数、不修改任何图元，返回 COUNT|<matched>|<scanned>|<matched>。
    """
    types_upper, colors, not_colors, exact_layers, wild_layers, text_contains, text_patterns, exclude_patterns, h_min, h_max, ssget_x_expr = _build_filter_args(plan["filter"])
    action_body = _build_action_body(plan["action"], plan["params"], count_only=count_only, wrap_undo=True)
    source_ss_code = _source_ss_code(plan["filter"], eff_scope, ssget_x_expr)
    # 记住本步命中的对象，供后续“沿用上一步对象”的步骤使用；只计数预检不覆盖
    remember_code = "" if count_only else "(setq *aicmd:prev* _matched)"

    return f"""(progn
  (vl-load-com)
{_lisp_common_helpers(out_file)}
  (defun _aicmd:main (/ *error* _undo-open _doc _lcols
                        _src _scanned _matched _ed
                        _done _skip _msg _sel _p0 _p1 _pairs _obj _old _new _pr
                        _items _bb _sorted _bx _btop _idx _dx _dy _sp _ep _len _ux _uy _d{program_locals()})
    (setq _undo-open nil)
    (defun *error* (_err)
      (if (and _undo-open _doc)
        (progn
          (vl-catch-all-apply 'vla-EndUndoMark (list _doc))
          (setq _undo-open nil)
        )
      )
      (_aicmd:write-result (strcat "ERR|" (if _err _err "执行中断") "|0|0"))
      (princ)
    )
    (setq _doc (vla-get-ActiveDocument (vlax-get-acad-object)))
    (setq _lcols (_aicmd:lay-colors))
    {source_ss_code}
    (setq _scanned (if _src (sslength _src) 0))
    (setq _matched (_aicmd:filter _src _lcols {lisp_list_str(types_upper)} {lisp_list_int(colors)} {lisp_list_int(not_colors)} {lisp_list_str(exact_layers)} {lisp_list_str(wild_layers)} {lisp_str(text_contains)} {lisp_list_str(text_patterns)} {lisp_list_str(exclude_patterns)} {lisp_num(h_min)} {lisp_num(h_max)}))
    {remember_code}
    (setq _done 0 _skip 0 _msg "")
    (if (null _matched)
      (setq _msg "EMPTY|0|0")
      (progn
        {action_body}
      )
    )
    (_aicmd:write-result (strcat _msg "|" (itoa _scanned) "|" (itoa (length _matched))))
    (princ)
  )
  (_aicmd:main)
  (princ)
)
"""


def build_multi_exec_lisp(steps, eff_scope, out_file):
    """为纯属性/几何修改类多步指令生成单次 LISP：全过程包在单个 UndoMark 与局部 *error* 内，一次 U 全部恢复。"""
    step_blocks = []
    for idx, step in enumerate(steps, 1):
        types_upper, colors, not_colors, exact_layers, wild_layers, text_contains, text_patterns, exclude_patterns, h_min, h_max, ssget_x_expr = _build_filter_args(step["filter"])
        source_ss_code = _source_ss_code(step["filter"], eff_scope, ssget_x_expr)
        action_body = _build_action_body(step["action"], step["params"], count_only=False, wrap_undo=False)
        step_blocks.append(f"""    (if (not _abort)
      (progn
        {source_ss_code}
        (setq _scanned (if _src (sslength _src) 0))
        (setq _matched (_aicmd:filter _src _lcols {lisp_list_str(types_upper)} {lisp_list_int(colors)} {lisp_list_int(not_colors)} {lisp_list_str(exact_layers)} {lisp_list_str(wild_layers)} {lisp_str(text_contains)} {lisp_list_str(text_patterns)} {lisp_list_str(exclude_patterns)} {lisp_num(h_min)} {lisp_num(h_max)}))
        (setq *aicmd:prev* _matched)
        (setq _done 0 _skip 0 _msg "")
        (if (null _matched)
          (setq _results (cons (strcat "STEP|{idx}|EMPTY|0|0|" (itoa _scanned) "|0") _results))
          (progn
            {action_body}
            (if (= (substr _msg 1 4) "ERR|") (setq _abort T))
            (setq _results (cons (strcat "STEP|{idx}|" _msg "|" (itoa _scanned) "|" (itoa (length _matched))) _results))
          )
        )
      )
    )""")

    steps_code = "\n".join(step_blocks)
    return f"""(progn
  (vl-load-com)
{_lisp_common_helpers(out_file)}
  (defun _aicmd:main (/ *error* _undo-open _doc _lcols _results _abort
                        _src _scanned _matched _ed
                        _done _skip _msg _sel _p0 _p1 _pairs _obj _old _new _pr
                        _items _bb _sorted _bx _btop _idx _dx _dy _sp _ep _len _ux _uy _d{program_locals()})
    (setq _undo-open nil _results nil _abort nil)
    (defun *error* (_err)
      (if (and _undo-open _doc)
        (progn
          (vl-catch-all-apply 'vla-EndUndoMark (list _doc))
          (setq _undo-open nil)
        )
      )
      (_aicmd:write-lines (append (reverse _results) (list (strcat "ERR|" (if _err _err "执行中断")) "END|ERR")))
      (princ)
    )
    (setq _doc (vla-get-ActiveDocument (vlax-get-acad-object)))
    (setq _lcols (_aicmd:lay-colors))
    (vla-StartUndoMark _doc)
    (setq _undo-open T)
{steps_code}
    (vla-EndUndoMark _doc)
    (setq _undo-open nil)
    (_aicmd:write-lines (append (reverse _results) (list (if _abort "END|ERR" "END|OK"))))
    (princ)
  )
  (_aicmd:main)
  (princ)
)
"""


def run_lisp_in_cad(doc, lsp_path, out_path, timeout=20.0, wait_end_marker=None):
    """把临时 LISP 发送给 CAD 进程内执行，20ms 轮询等待结果文件，零跨进程图元遍历。"""
    out_p = Path(out_path)
    out_p.unlink(missing_ok=True)
    escaped = str(lsp_path).replace("\\", "/")
    sel_mod.com_retry(lambda: doc.SendCommand(f'(load "{escaped}")\n'))
    deadline = time.time() + timeout
    while time.time() < deadline:
        if out_p.exists() and out_p.stat().st_size > 0:
            time.sleep(0.02)
            text = read_text_auto(out_p)
            if wait_end_marker is None or wait_end_marker in text:
                return text.strip()
        time.sleep(0.02)
    raise TimeoutError("等待 CAD 执行超时（请检查 CAD 命令行是否在等待输入或有未关闭的弹窗）。")


def capture_cad_context(app_name, work_dir, app=None, doc=None):
    """极速获取图纸名与预选对象数量（< 0.05 秒），并将预选集缓存在 CAD 内存 *aicmd:ss*。"""
    if app is None or doc is None:
        name, app = sel_mod.connect(app_name)
        doc = sel_mod.com_retry(lambda: app.ActiveDocument)
    else:
        name = app_name
    doc_name = str(sel_mod.com_retry(lambda: doc.FullName) or sel_mod.com_retry(lambda: doc.Name))
    if not sel_mod.wait_idle(doc, seconds=4):
        raise RuntimeError("CAD 当前正在执行其他命令，请先在 CAD 里按 Esc 结束当前命令再试。")
    cap_lsp = Path(work_dir) / "capture.lsp"
    cap_out = Path(work_dir) / "capture_out.txt"
    write_text(cap_lsp, build_capture_lisp(cap_out))
    raw = run_lisp_in_cad(doc, cap_lsp, cap_out, timeout=8.0)
    sel_count = int(raw.splitlines()[0].strip()) if raw.strip().isdigit() else 0
    return {"app": name, "doc": doc_name, "selected_count": sel_count}, app, doc


def preflight_count_in_cad(doc, plan, eff_scope, work_dir):
    """只计数预检：在不修改任何图元的前提下，返回 (matched_count, scanned_count)。"""
    cnt_lsp = Path(work_dir) / "count.lsp"
    cnt_out = Path(work_dir) / "count_out.txt"
    write_text(cnt_lsp, build_exec_lisp(plan, eff_scope, cnt_out, count_only=True))
    raw = run_lisp_in_cad(doc, cnt_lsp, cnt_out, timeout=15.0)
    parts = raw.split("|")
    if parts and parts[0] == "COUNT":
        return int(parts[1]), int(parts[2])
    if parts and parts[0] == "EMPTY":
        return 0, int(parts[3]) if len(parts) > 3 else 0
    return -1, 0


# ---------------- 命令入口：plan / exec / run ----------------
def build_user_prompt(instruction, ctx, forced_scope):
    lines = [f"用户指令：{instruction}"]
    if forced_scope != "auto":
        lines.append(f"用户已强制指定作用范围：{forced_scope}")
    if ctx:
        lines.append(f"当前图纸：{Path(ctx['doc']).name}")
        if ctx["selected_count"] > 0:
            lines.append(f"当前 CAD 预选对象：{ctx['selected_count']} 个。除非用户明确说全图，否则请作用于当前预选对象（scope 写 selection）。")
        else:
            lines.append("当前 CAD 预选对象：0 个（未预先选中）")
    return "\n".join(lines)


# ---------------- 常见高频指令零 AI 极速本地解析（仍走白名单校验与 LISP 引擎） ----------------
_FAST_COLOR_PAT = r"(红|黄|绿|青|蓝绿|浅蓝|蓝|深蓝|品红|洋红|紫|粉|白|黑|灰|深灰|浅灰|淡灰|随层)色?"
_FAST_TYPE_PAT = r"(单行文字|多行文字|文字|文本|字|直线|多段线|线条|线|圆弧|圆|块参照|块|标注|填充)"
_FAST_ALIGN_MAP = {"左": "LEFT", "右": "RIGHT", "上": "TOP", "下": "BOTTOM", "居中": "CENTER", "中": "CENTER"}


def try_fast_parse(instruction):
    """对 100% 无歧义的高频 CAD 指令做本地秒级解析，免去 AI 网络往返；不匹配则返回 None 交由 AI 解析。"""
    s = re.sub(r"\s+", " ", (instruction or "").strip()).rstrip("。！!.")
    if not s:
        return None
    scope = "space" if any(kw in s for kw in FULL_DRAWING_KEYWORDS) else "auto"
    core = s
    for kw in ("把当前空间", "把全图", "全图里", "全图", "整张图里", "整张图", "整图", "当前空间"):
        core = core.replace(kw, "").strip()

    # 1) 选中[颜色][的][类型] (+ 然后用/执行 CMD)
    m = re.fullmatch(rf"(?:选中|选择|找|查找){_FAST_COLOR_PAT}的?{_FAST_TYPE_PAT}(?:(?:然后|再)?(?:用|执行|运行)\s*([A-Za-z0-9_.\-]+))?", core)
    if m:
        col = COLOR_NAME_TO_ACI.get(m.group(1))
        types = TYPE_ALIASES.get(m.group(2))
        cmd = m.group(3)
        if col and types:
            if cmd:
                return {
                    "summary": f"选中{m.group(1)}色{m.group(2)}并执行 {cmd.upper()}",
                    "scope": scope,
                    "filter": {"types": types, "colors": [col]},
                    "action": "RUN_COMMAND",
                    "params": {"command": cmd.upper()},
                    "notes": [],
                }
            return {
                "summary": f"选中{m.group(1)}色{m.group(2)}",
                "scope": scope,
                "filter": {"types": types, "colors": [col]},
                "action": "SELECT",
                "params": {},
                "notes": [],
            }

    # 2a) 除了[颜色][的][类型][以外/之外]，其他[的][类型]都改成[目标颜色]
    m = re.fullmatch(rf"(?:除了|除去|除)?{_FAST_COLOR_PAT}(?:的|色)?{_FAST_TYPE_PAT}?(?:以外|之外)?的?[，,、 ]?(?:把)?(?:其他|其余|剩下|别)的?{_FAST_TYPE_PAT}?(?:全?部?|都)?(?:颜色)?(?:改成|改为|变成|改|设成|设为){_FAST_COLOR_PAT}", core)
    if m and (core.startswith(("除", m.group(1))) and ("除" in core or "以外" in core or "之外" in core)):
        ex_col = COLOR_NAME_TO_ACI.get(m.group(1))
        tname = m.group(2) or m.group(3)
        types = TYPE_ALIASES.get(tname) if tname else []
        dst_col = COLOR_NAME_TO_ACI.get(m.group(4))
        if ex_col and dst_col and ex_col != dst_col:
            return {
                "summary": f"除{m.group(1)}色外，其他{tname or '对象'}改为{m.group(4)}色",
                "scope": scope,
                "filter": {"types": types, "not_colors": [ex_col]},
                "action": "SET_COLOR",
                "params": {"color_index": dst_col},
                "notes": [],
            }

    # 2) [把[颜色][类型]] 改成 [目标颜色]
    m = re.fullmatch(rf"(?:把(?:{_FAST_COLOR_PAT}的?)?{_FAST_TYPE_PAT}?)?(?:全?部?)?(?:颜色)?(?:改成|改为|变成|变成|改|设成|设为){_FAST_COLOR_PAT}", core)
    if m and (m.group(1) or m.group(2) or core.startswith(("改", "变", "设", "颜色"))):
        src_col = COLOR_NAME_TO_ACI.get(m.group(1)) if m.group(1) else None
        types = TYPE_ALIASES.get(m.group(2)) if m.group(2) else []
        dst_col = COLOR_NAME_TO_ACI.get(m.group(3))
        if dst_col:
            flt = {"types": types, "colors": [src_col] if src_col else []}
            return {
                "summary": f"修改颜色为{m.group(3)}色",
                "scope": scope,
                "filter": flt,
                "action": "SET_COLOR",
                "params": {"color_index": dst_col},
                "notes": [],
            }

    # 3) 字高改 N
    m = re.fullmatch(r"(?:把)?(?:文字|字)?字高(?:改成|改为|设成|设为|改|设为|=)?\s*(\d+(?:\.\d+)?)", core)
    if m:
        h = float(m.group(1))
        if h > 0:
            return {
                "summary": f"修改字高为 {h:g}",
                "scope": scope,
                "filter": {"types": ["TEXT", "MTEXT"]},
                "action": "SET_HEIGHT",
                "params": {"height": h},
                "notes": [],
            }

    # 4) 宽比 / 宽度比例改 N
    m = re.fullmatch(r"(?:把)?(?:文字|字)?宽(?:度比例|度因子|比)(?:改成|改为|设成|设为|改|=)?\s*(\d+(?:\.\d+)?)", core)
    if m:
        w = float(m.group(1))
        if w > 0:
            return {
                "summary": f"修改宽度比例为 {w:g}",
                "scope": scope,
                "filter": {"types": ["TEXT"]},
                "action": "SET_WIDTH",
                "params": {"width_factor": w},
                "notes": [],
            }

    # 5) 左/右/上/下/居中对齐
    m = re.fullmatch(r"(?:文字)?(左|右|上|下|居中|中)对齐", core)
    if m:
        direction = _FAST_ALIGN_MAP[m.group(1)]
        return {
            "summary": f"文字{m.group(1)}对齐",
            "scope": scope,
            "filter": {"types": ["TEXT", "MTEXT"]},
            "action": "ALIGN",
            "params": {"direction": direction},
            "notes": [],
        }

    return None


def _plan_core(a, rep):
    _reset_run_stats()
    work = Path(a.work)
    req_path = work / "request.txt"
    if not req_path.exists():
        rep.add("没有找到指令输入文件 request.txt。")
        return 2, None, None, None
    instruction = req_path.read_text(encoding="utf-8-sig").strip()
    if not instruction:
        rep.add("指令为空，请先输入要执行的操作。")
        return 1, None, None, None

    ctx = None
    app = doc = None
    if not a.offline:
        try:
            ctx, app, doc = capture_cad_context(a.app, work)
        except Exception as err:
            rep.add(f"连接 CAD 失败：{err}")
            return 2, None, None, None

    t0 = time.time()
    has_sel = bool(ctx and ctx["selected_count"] > 0)
    retried = False
    full_retried = False
    if a.plan_json:
        raw_plan = json.loads(Path(a.plan_json).read_text(encoding="utf-8-sig"))
        provider_desc = "离线测试指令单"
        _RUN_STATS.update(source="offline")
        try:
            plan = validate_and_normalize_plan(raw_plan, forced_scope=a.scope, instruction=instruction, has_selection=has_sel)
        except ValueError as err:
            rep.add(f"AI 返回的指令单未通过校验：{err}")
            return 1, None, app, doc
    else:
        plan = None
        lib_item = None
        if getattr(a, "library", None) and not getattr(a, "no_library", False):
            try:
                lib_item = cmd_lib.find(cmd_lib.load(a.library), instruction)
            except Exception:
                lib_item = None
        if lib_item is not None:
            provider_desc = f"指令库「{lib_item['name']}」（免 AI）"
            _RUN_STATS.update(source="library", library_name=lib_item["name"])
            try:
                plan = validate_and_normalize_plan(lib_item["plan"], forced_scope=a.scope, instruction=instruction, has_selection=has_sel)
                cmd_lib.touch(lib_item["name"], a.library)
            except SafetyRejectionError as err:
                rep.add(f"指令库条目「{lib_item['name']}」未通过安全校验：{err}")
                return 1, None, app, doc
            except ValueError as err:
                rep.add(f"指令库条目「{lib_item['name']}」已不符合当前校验规则（{err}），改为调用 AI 重新解析。")
                plan = None

        fast_raw = try_fast_parse(instruction) if plan is None else None
        if plan is not None:
            pass
        elif fast_raw is not None:
            provider_desc = "本地极速解析（免 AI）"
            _RUN_STATS.update(source="fast", library_name="")
            try:
                plan = validate_and_normalize_plan(fast_raw, forced_scope=a.scope, instruction=instruction, has_selection=has_sel)
            except SafetyRejectionError as err:
                rep.add(f"指令未通过安全校验：{err}")
                return 1, None, app, doc
            except ValueError:
                plan = None
        else:
            plan = None

        if plan is None:
            settings = base.load_settings(a.config)
            provider_desc = base.describe_settings(settings)
            base_prompt = build_user_prompt(instruction, ctx, a.scope)
            prompt = base_prompt
            last_err = ""
            _RUN_STATS.update(source="ai", library_name="", provider=provider_desc)
            for attempt in (1, 2):
                ai_text, usage = base.ask_ai_ex(prompt, settings, build_system_prompt(instruction))
                _record_ai_usage(usage)
                _AI_RAW_LOG.append(f"第 {attempt} 次 AI 原始返回（{provider_desc}）：\n{ai_text}")
                try:
                    raw_plan = base.extract_json(ai_text)
                    plan = validate_and_normalize_plan(raw_plan, forced_scope=a.scope, instruction=instruction, has_selection=has_sel)
                    retried = (attempt == 2)
                    break
                except SafetyRejectionError as err:
                    last_err = str(err)
                    break
                except (ValueError, json.JSONDecodeError) as err:
                    last_err = str(err)
                    if attempt == 2:
                        break
                    prompt = base_prompt + f"\n\n上一次返回的指令单未通过校验：{last_err}\n请严格按白名单 JSON 格式修正后重新输出完整 JSON。"
            if plan is None:
                rep.add(f"AI 返回的指令单未通过校验：{last_err}")
                return 1, None, app, doc
            if plan["action"] == "NONE":
                full_sys = build_system_prompt(instruction, full=True)
                if full_sys != build_system_prompt(instruction):
                    ai_text, usage = base.ask_ai_ex(
                        base_prompt + "\n\n上一次你判断无法完成。现在已附上全部插件命令清单，请再判断一次："
                        "能用内置动作、指令集小程序或清单里的插件命令完成就输出对应指令单，确实做不到再返回 NONE。",
                        settings, full_sys)
                    _record_ai_usage(usage)
                    _AI_RAW_LOG.append(f"带全部插件命令重问的 AI 原始返回（{provider_desc}）：\n{ai_text}")
                    try:
                        plan2 = validate_and_normalize_plan(base.extract_json(ai_text), forced_scope=a.scope,
                                                            instruction=instruction, has_selection=has_sel)
                        if plan2["action"] != "NONE":
                            plan = plan2
                            full_retried = True
                    except (ValueError, json.JSONDecodeError):
                        pass

    # 在 plan 阶段即固化实际作用范围，防止后续 exec 刷新选区丢失时被扩大到全图
    eff_scope = resolve_effective_scope(plan, has_sel)
    plan["_meta"] = {
        "instruction": instruction,
        "provider": provider_desc,
        "elapsed": round(time.time() - t0, 2),
        "doc": ctx["doc"] if ctx else "",
        "selected_count": ctx["selected_count"] if ctx else 0,
        "eff_scope": eff_scope,
    }
    (work / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    write_text(work / "plan_preview.txt", format_plan_text(plan, eff_scope=eff_scope))

    retry_note = ("，校验重问 1 次" if retried else "") + ("，带全部插件命令重问 1 次" if full_retried else "")
    _RUN_STATS["summary"] = plan.get("summary", "")
    if plan["action"] == "NONE":
        rep.add(f"暂不支持该指令（{provider_desc}，用时 {plan['_meta']['elapsed']} 秒{retry_note}）：{plan['summary']}")
        return 1, plan, app, doc

    rep.add(f"解析完成（{provider_desc}，用时 {plan['_meta']['elapsed']} 秒{retry_note}）：{plan['summary']}")
    if _RUN_STATS["ai_calls"] and (_RUN_STATS["input_tokens"] or _RUN_STATS["output_tokens"]):
        rep.add(f"本次 AI 用量：调用 {_RUN_STATS['ai_calls']} 次，输入 {_RUN_STATS['input_tokens']} 词元，"
                f"输出 {_RUN_STATS['output_tokens']} 词元。收藏这条指令后再用可免 AI。")
    return 0, plan, app, doc


def cmd_plan(a, rep):
    code, *_ = _plan_core(a, rep)
    return code


def _prepare_confirm_return(work, plan, eff_scope, doc, rep, extra_reason=""):
    scope_zh = "当前选中" if eff_scope == "selection" else "当前空间"
    if not is_multi_step(plan):
        act_name = plan["params"].get("command", "DELETE") if plan["action"] == "RUN_COMMAND" else "DELETE"
        info_line = f"高危操作（{act_name}），作用范围：{scope_zh}"
        if doc is not None:
            try:
                matched_cnt, scanned_cnt = preflight_count_in_cad(doc, plan, eff_scope, work)
                if matched_cnt == 0:
                    rep.add(f"在{scope_zh}（共检查 {scanned_cnt} 个候选图元）中没有找到符合条件的对象，无需确认。")
                    return 1
                if matched_cnt > 0:
                    info_line = f"将作用于 {matched_cnt} 个对象（动作：{act_name}，范围：{scope_zh}，共检查 {scanned_cnt} 个）"
            except Exception:
                pass
        if extra_reason:
            info_line = f"{extra_reason}\r\n{info_line}"
        write_text(work / "confirm_info.txt", info_line)
        rep.add(f"需要二次确认：{info_line}")
        return 3

    steps = get_plan_steps(plan)
    risky = [(i, st) for i, st in enumerate(steps, 1) if is_step_confirm_required(st)]
    detail_lines = []
    for idx, st in risky:
        act_name = st["params"].get("command", "DELETE") if st["action"] == "RUN_COMMAND" else "DELETE"
        line = f"第 {idx} 步：{act_name}（{st['summary']}）"
        if st["filter"].get("from_previous"):
            line += " — 作用于上一步命中的对象，数量以执行时为准"
        elif doc is not None:
            try:
                matched_cnt, scanned_cnt = preflight_count_in_cad(doc, st, eff_scope, work)
                if matched_cnt >= 0:
                    line += f" — 当前预计命中 {matched_cnt} 个对象（共检查 {scanned_cnt} 个）"
            except Exception:
                pass
        detail_lines.append(line)
    if any(i > 1 for i, _ in risky):
        detail_lines.append("注：上述数量基于当前图纸预检；若前面步骤会修改对象属性，实际执行时可能变化。")
    info_line = f"多步指令包含高危操作（作用范围：{scope_zh}）：\r\n" + "\r\n".join(detail_lines)
    if extra_reason:
        info_line = f"{extra_reason}\r\n{info_line}"
    write_text(work / "confirm_info.txt", info_line)
    rep.add("需要二次确认：" + info_line.replace("\r\n", " | "))
    return 3


def _wait_after_cad_command(doc, seconds=15.0):
    time.sleep(0.15)
    return sel_mod.wait_idle(doc, seconds=seconds)


def _bring_cad_foreground(app):
    try:
        import win32gui
        hwnd = app.HWND
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, 9)
        win32gui.SetForegroundWindow(hwnd)
    except Exception:
        pass


def _exec_multi_pure_modify(work, steps, eff_scope, doc, cur_doc, t0, rep):
    exec_lsp = work / "exec_multi.lsp"
    exec_out = work / "exec_multi_out.txt"
    write_text(exec_lsp, build_multi_exec_lisp(steps, eff_scope, exec_out))
    raw = run_lisp_in_cad(doc, exec_lsp, exec_out, timeout=30.0, wait_end_marker="END|")
    elapsed = time.time() - t0
    scope_zh = "当前选中" if eff_scope == "selection" else "当前空间"

    step_logs = []
    err_lines = []
    total_done = 0
    had_error = False
    for raw_line in raw.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        parts = line.split("|")
        if parts[0] == "STEP" and len(parts) >= 6:
            s_idx = int(parts[1]) if parts[1].isdigit() else 0
            title = steps[s_idx - 1]["summary"] if 1 <= s_idx <= len(steps) else f"第 {s_idx} 步"
            tag = parts[2]
            scanned = parts[-2]
            if tag == "EMPTY":
                step_logs.append(f"  {s_idx}. {title}：未找到符合条件的对象（候选 {scanned}），已跳过")
            elif tag == "ERR":
                err_text = "|".join(parts[3:-2]) or "执行失败"
                step_logs.append(f"  {s_idx}. {title}：失败（{err_text}）")
                had_error = True
            elif tag == "OK":
                done = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 0
                skip = int(parts[4]) if len(parts) > 4 and parts[4].isdigit() else 0
                total_done += done
                msg = f"  {s_idx}. {title}：处理 {done} 个"
                if skip:
                    msg += f"，跳过 {skip} 个"
                msg += f"（候选 {scanned}）"
                step_logs.append(msg)
        elif parts[0] == "ERR":
            err_lines.append(parts[1] if len(parts) > 1 else line)
            had_error = True
        elif parts[0] == "END" and len(parts) > 1 and parts[1] != "OK":
            had_error = True

    if had_error:
        rep.add("多步修改执行未完成，已停止后续步骤：" + ("；".join(err_lines) if err_lines else "详见各步结果。"))
        if step_logs:
            rep.add(*step_logs)
        rep.add(f"图纸：{Path(cur_doc).name} | 范围：{scope_zh} | 执行用时 {elapsed:.2f} 秒")
        return 1

    if total_done == 0:
        rep.add(f"在{scope_zh}中没有找到任何符合条件的对象。用时 {elapsed:.2f} 秒。")
        if step_logs:
            rep.add(*step_logs)
        return 1

    rep.add(f"已执行多步修改（共 {len(steps)} 步，累计处理 {total_done} 个对象）。（本次多步修改已合并为单个撤销组，在 CAD 里按一次 U 即可全部恢复。）")
    rep.add(*step_logs)
    rep.add(f"图纸：{Path(cur_doc).name} | 范围：{scope_zh} | 执行用时 {elapsed:.2f} 秒")
    return 0


def _exec_multi_sequence(work, steps, eff_scope, app, doc, cur_doc, t0, rep):
    scope_zh = "当前选中" if eff_scope == "selection" else "当前空间"
    step_logs = []
    total_done = 0
    had_error = False
    used_plugin_cmd = False

    for idx, step in enumerate(steps, 1):
        step_lsp = work / f"exec_step_{idx}.lsp"
        step_out = work / f"exec_step_{idx}_out.txt"
        write_text(step_lsp, build_exec_lisp(step, eff_scope, step_out))
        raw = run_lisp_in_cad(doc, step_lsp, step_out, timeout=25.0)
        parts = raw.split("|")
        tag = parts[0] if parts else "ERR"

        if tag == "EMPTY":
            scanned = parts[3] if len(parts) > 3 else "0"
            step_logs.append(f"  {idx}. {step['summary']}：未找到符合条件的对象（候选 {scanned}），已跳过")
            continue

        if tag == "ERR":
            err_msg = parts[1] if len(parts) > 1 else f"执行失败：{raw}"
            step_logs.append(f"  {idx}. {step['summary']}：失败（{err_msg}）")
            had_error = True
            break

        if tag == "SELECTED":
            done = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
            scanned = parts[2] if len(parts) > 2 else "0"
            follow_cmd = ""
            if step["action"] == "RUN_COMMAND":
                follow_cmd = step["params"]["command"]
            elif step["action"] == "ALIGN":
                follow_cmd = ALIGN_TO_PLUGIN_CMD.get(step["params"]["direction"], "")
            if follow_cmd:
                used_plugin_cmd = True
                sel_mod.wait_idle(doc, seconds=4)
                sel_mod.com_retry(lambda cmd=follow_cmd: doc.SendCommand(f"{cmd}\n"))
                if idx < len(steps) and not _wait_after_cad_command(doc, seconds=15.0):
                    step_logs.append(
                        f"  {idx}. {step['summary']}：已选中 {done} 个对象并发送命令「{follow_cmd}」，但 CAD 仍在等待交互或未空闲，已暂停后续步骤。"
                    )
                    had_error = True
                    total_done += done
                    break
                wait_note = "，请到 CAD 里按命令行提示继续点选或输入" if plugin_is_interactive(follow_cmd) else ""
                step_logs.append(f"  {idx}. {step['summary']}：已选中 {done} 个对象并调用「{follow_cmd}」（候选 {scanned}）{wait_note}")
            else:
                step_logs.append(f"  {idx}. {step['summary']}：已高亮选中 {done} 个对象（候选 {scanned}）")
            total_done += done
        else:
            done = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
            skip = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0
            scanned = parts[3] if len(parts) > 3 else "0"
            total_done += done
            msg = f"  {idx}. {step['summary']}：处理 {done} 个"
            if skip:
                msg += f"，跳过 {skip} 个"
            msg += f"（候选 {scanned}）"
            step_logs.append(msg)

    _bring_cad_foreground(app)
    elapsed = time.time() - t0

    if had_error:
        rep.add(f"多步指令执行未全部完成（已完成/命中 {total_done} 个对象）。")
        rep.add(*step_logs)
        rep.add(f"图纸：{Path(cur_doc).name} | 范围：{scope_zh} | 执行用时 {elapsed:.2f} 秒")
        return 1

    if total_done == 0:
        rep.add(f"在{scope_zh}中没有找到任何符合条件的对象。用时 {elapsed:.2f} 秒。")
        if step_logs:
            rep.add(*step_logs)
        return 1

    undo_note = (
        "（含 CAD/插件命令步骤，各步撤销以对应命令自身撤销组为准。）"
        if used_plugin_cmd
        else "（修改类操作按步各为一个撤销组。）"
    )
    rep.add(f"已执行多步指令（共 {len(steps)} 步，累计命中/处理 {total_done} 个对象）。{undo_note}")
    rep.add(*step_logs)
    rep.add(f"图纸：{Path(cur_doc).name} | 范围：{scope_zh} | 执行用时 {elapsed:.2f} 秒")
    return 0


def _exec_core(a, rep, app=None, doc=None, from_run=False):
    work = Path(a.work)
    plan_path = work / "plan.json"
    if not plan_path.exists():
        rep.add("还没有解析好的指令单，请先解析。")
        return 1
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    if plan.get("action") == "NONE":
        rep.add(f"暂不支持该指令：{plan.get('summary', '')}")
        return 1

    meta = plan.get("_meta") or {}
    # 严格按 plan 阶段固化的 eff_scope 执行，绝不因选区丢失而降级扩大到全图
    eff_scope = meta.get("eff_scope") or resolve_effective_scope(plan, int(meta.get("selected_count") or 0) > 0)
    offline = getattr(a, "offline", False)

    if offline:
        if is_confirm_required(plan) and not getattr(a, "confirmed", False):
            return _prepare_confirm_return(work, plan, eff_scope, None, rep)
        rep.add("离线模式下不连接 CAD 执行。")
        return 1

    t0 = time.time()
    if app is None or doc is None:
        _, app = sel_mod.connect(a.app)
        doc = sel_mod.com_retry(lambda: app.ActiveDocument)

    cur_doc = str(sel_mod.com_retry(lambda: doc.FullName) or sel_mod.com_retry(lambda: doc.Name))
    expected_doc = meta.get("doc") or ""
    if expected_doc and cur_doc != expected_doc:
        rep.add(f"当前 CAD 活动图纸已切换（解析时：{Path(expected_doc).name}，现在：{Path(cur_doc).name}），已停止执行，请重新执行。")
        return 1

    if not sel_mod.wait_idle(doc, seconds=4):
        rep.add("CAD 当前正在执行其他命令，请先在 CAD 里按 Esc 结束当前命令再试。")
        return 1

    sel_count = int(meta.get("selected_count") or 0)
    selection_changed = False
    old_count = sel_count
    if not from_run and eff_scope == "selection":
        fresh_ctx, app, doc = capture_cad_context(a.app, work, app=app, doc=doc)
        sel_count = int(fresh_ctx["selected_count"])
        if sel_count != old_count:
            selection_changed = True
            meta["selected_count"] = sel_count
            plan["_meta"] = meta
            plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

    if eff_scope == "selection" and sel_count == 0:
        rep.add("该指令已锁定作用于当前选中对象，但 CAD 中当前没有选中任何内容（可能选区已取消），已停止执行，不会自动扩大到全图。")
        return 1

    if is_confirm_required(plan):
        if not getattr(a, "confirmed", False):
            return _prepare_confirm_return(work, plan, eff_scope, doc, rep)
        if selection_changed:
            return _prepare_confirm_return(
                work, plan, eff_scope, doc, rep,
                extra_reason=f"注意：CAD 预选数量已从 {old_count} 个变为 {sel_count} 个，请按最新选区再次确认！",
            )
    elif selection_changed:
        rep.add(f"提示：CAD 预选数量已从解析时的 {old_count} 个变为最新的 {sel_count} 个，已按最新选区执行。")

    if is_multi_step(plan):
        steps = get_plan_steps(plan)
        if all(is_direct_modify(s["action"]) for s in steps):
            return _exec_multi_pure_modify(work, steps, eff_scope, doc, cur_doc, t0, rep)
        return _exec_multi_sequence(work, steps, eff_scope, app, doc, cur_doc, t0, rep)

    exec_lsp = work / "exec.lsp"
    exec_out = work / "exec_out.txt"
    write_text(exec_lsp, build_exec_lisp(plan, eff_scope, exec_out))
    raw = run_lisp_in_cad(doc, exec_lsp, exec_out, timeout=25.0)
    parts = raw.split("|")
    tag = parts[0] if parts else "ERR"
    elapsed = time.time() - t0

    if tag == "EMPTY":
        scanned = parts[3] if len(parts) > 3 else "0"
        scope_zh = "当前选中对象" if eff_scope == "selection" else "当前空间"
        rep.add(f"在{scope_zh}（共检查 {scanned} 个候选图元）中没有找到符合条件的对象。用时 {elapsed:.2f} 秒。")
        return 1

    if tag == "ERR":
        rep.add(parts[1] if len(parts) > 1 else f"执行失败：{raw}")
        return 1

    if tag == "SELECTED":
        done = parts[1] if len(parts) > 1 else "0"
        scanned = parts[2] if len(parts) > 2 else "0"
        follow_cmd = ""
        if plan["action"] == "RUN_COMMAND":
            follow_cmd = plan["params"]["command"]
        elif plan["action"] == "ALIGN":
            follow_cmd = ALIGN_TO_PLUGIN_CMD.get(plan["params"]["direction"], "")
        if follow_cmd:
            sel_mod.wait_idle(doc, seconds=4)
            sel_mod.com_retry(lambda: doc.SendCommand(f"{follow_cmd}\n"))
        _bring_cad_foreground(app)
        if follow_cmd and plugin_is_interactive(follow_cmd):
            rep.add(f"已选中 {done} 个对象并调用 CAD 命令「{follow_cmd}」。这个命令需要你到 CAD 里按命令行提示继续点选或输入，"
                    "完成后以 CAD 中的结果为准。（撤销以该命令自身撤销组为准）")
        elif follow_cmd:
            rep.add(f"已选中 {done} 个对象并调用 CAD 命令「{follow_cmd}」执行。（撤销以该命令自身撤销组为准）")
        else:
            rep.add(f"已在 CAD 中高亮选中 {done} 个对象。")
        rep.add(f"图纸：{Path(cur_doc).name} | 范围：{'当前选中' if eff_scope == 'selection' else '当前空间'}（候选 {scanned}，命中 {done}）| 执行用时 {elapsed:.2f} 秒")
        return 0

    done = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
    skip = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0
    scanned = parts[3] if len(parts) > 3 else "0"
    matched = parts[4] if len(parts) > 4 else str(done)
    msg = f"已执行「{action_label(plan['action'])}」：处理 {done} 个对象"
    if skip:
        msg += f"，跳过 {skip} 个不适用对象"
    msg += "。（本次操作为一个撤销组，在 CAD 里按一次 U 即可恢复。）"
    rep.add(msg)
    rep.add(f"图纸：{Path(cur_doc).name} | 范围：{'当前选中' if eff_scope == 'selection' else '当前空间'}（候选 {scanned}，命中 {matched}）| 执行用时 {elapsed:.2f} 秒")
    return 0 if done > 0 else 1


def cmd_exec(a, rep):
    return _exec_core(a, rep, from_run=False)


def cmd_run(a, rep):
    code, plan, app, doc = _plan_core(a, rep)
    if code != 0:
        return code
    return _exec_core(a, rep, app=app, doc=doc, from_run=True)


_AI_RAW_LOG = []
RUN_LOG_MAX_BYTES = 2 * 1024 * 1024


def run_log_path():
    root = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(root) / "AutoHotkeyPanel" / "cad-ai-command.log"


def append_run_log(a, code, rep, t_start=0.0):
    """每次运行追加一条持久日志（指令原文、AI 原始返回、解析结果、执行结果），超过 2MB 轮换为 .old。"""
    try:
        log = run_log_path()
        log.parent.mkdir(parents=True, exist_ok=True)
        if log.exists() and log.stat().st_size > RUN_LOG_MAX_BYTES:
            old = log.with_suffix(".log.old")
            if old.exists():
                old.unlink()
            log.rename(old)
        work = Path(a.work)
        parts = [f"===== {time.strftime('%Y-%m-%d %H:%M:%S')} | {a.action} | 退出码 {code} ====="]
        req = work / "request.txt"
        if req.exists():
            parts.append("指令原文：" + req.read_text(encoding="utf-8-sig").strip())
        parts.extend(_AI_RAW_LOG)
        if a.action in ("plan", "run"):
            preview = work / "plan_preview.txt"
            if preview.exists() and preview.stat().st_mtime >= t_start - 1:
                parts.append("解析结果：\n" + read_text_auto(preview).strip())
        parts.append("结果：\n" + "\n".join(rep.lines))
        with open(log, "a", encoding="utf-8-sig") as f:
            f.write("\n".join(parts) + "\n\n")
    except Exception:
        pass


# ---------- 使用统计（结构化，一行一条 JSON，供 tools/cad_cmd_stats.py 分析哪些指令最常用、该固定成免 AI） ----------
STATS_LOG_MAX_BYTES = 5 * 1024 * 1024
_RUN_STATS = {"source": "", "library_name": "", "provider": "", "summary": "",
              "ai_calls": 0, "input_tokens": 0, "output_tokens": 0, "thinking_tokens": 0, "ai_seconds": 0.0}


def _reset_run_stats():
    _RUN_STATS.update(source="", library_name="", provider="", summary="",
                      ai_calls=0, input_tokens=0, output_tokens=0, thinking_tokens=0, ai_seconds=0.0)


def stats_log_path():
    root = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(root) / "AutoHotkeyPanel" / "cad-ai-command-stats.jsonl"


def _record_ai_usage(usage):
    usage = usage or {}
    _RUN_STATS["ai_calls"] += 1
    for key in ("input_tokens", "output_tokens", "thinking_tokens"):
        value = usage.get(key)
        if isinstance(value, (int, float)):
            _RUN_STATS[key] += int(value)
    if isinstance(usage.get("elapsed"), (int, float)):
        _RUN_STATS["ai_seconds"] += float(usage["elapsed"])


def _source_from_provider(provider):
    provider = provider or ""
    if provider.startswith("指令库"):
        return "library"
    if provider.startswith("本地极速解析"):
        return "fast"
    if provider.startswith("离线测试"):
        return "offline"
    return "ai" if provider else ""


def plan_signature(plan):
    """同一流程的指纹：去掉摘要、备注、作用范围和运行期信息后的指令单（不同说法解析成同一流程时指纹相同）。"""
    if not isinstance(plan, dict):
        return ""
    core = {k: v for k, v in plan.items() if not str(k).startswith("_") and k not in ("summary", "notes", "scope")}
    if isinstance(core.get("steps"), list):
        core["steps"] = [{k: v for k, v in st.items() if k not in ("summary", "notes")} if isinstance(st, dict) else st
                         for st in core["steps"]]
    return json.dumps(core, ensure_ascii=False, sort_keys=True)


def append_stats_log(a, code, t_start):
    """每次运行追加一行 JSON：时间、动作、退出码、指令原文、来源（library/fast/ai）、AI 调用次数与词元、指令单指纹。
    run / exec 成功时连同（去掉运行期信息的）指令单一起记下，之后可直接“固定”为免 AI。失败不影响执行。"""
    try:
        work = Path(a.work)
        rec = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "action": a.action, "code": code,
               "seconds": round(time.time() - t_start, 2)}
        req = work / "request.txt"
        instruction = req.read_text(encoding="utf-8-sig").strip() if req.exists() else ""
        plan = None
        plan_path = work / "plan.json"
        if plan_path.exists():
            try:
                plan = json.loads(plan_path.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                plan = None
        meta = (plan or {}).get("_meta") or {}
        if a.action == "exec":
            # exec 用的是之前解析好的指令单：原文与来源以 plan.json 为准
            instruction = meta.get("instruction") or instruction
            rec["source"] = _source_from_provider(meta.get("provider"))
            rec["provider"] = meta.get("provider", "")
        else:
            rec["source"] = _RUN_STATS["source"]
            rec["provider"] = _RUN_STATS["provider"] or meta.get("provider", "")
            if a.action in ("plan", "run") and plan is not None and plan_path.stat().st_mtime < t_start - 1:
                plan = None  # 这次没解析成功，留下的是旧单子
        rec["instruction"] = instruction
        rec["library_name"] = _RUN_STATS["library_name"]
        for key in ("ai_calls", "input_tokens", "output_tokens", "thinking_tokens"):
            rec[key] = _RUN_STATS[key]
        rec["ai_seconds"] = round(_RUN_STATS["ai_seconds"], 2)
        if plan is not None:
            rec["summary"] = plan.get("summary", "")
            rec["signature"] = plan_signature(plan)
            if a.action in ("run", "exec") and code == 0 and str(plan.get("action", "")).upper() != "NONE":
                rec["plan"] = {k: v for k, v in plan.items() if not str(k).startswith("_")}
        rec["doc"] = meta.get("doc", "")
        log = stats_log_path()
        log.parent.mkdir(parents=True, exist_ok=True)
        if log.exists() and log.stat().st_size > STATS_LOG_MAX_BYTES:
            old = log.with_suffix(".jsonl.old")
            if old.exists():
                old.unlink()
            log.rename(old)
        with open(log, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


def main():
    ap = argparse.ArgumentParser(description="AI 执行 CAD 指令（自动化面板）")
    ap.add_argument("action", choices=["plan", "exec", "run"])
    ap.add_argument("--work", required=True)
    ap.add_argument("--config", default=str(base.CONFIG_PATH))
    ap.add_argument("--scope", default="auto", choices=["auto", "selection", "space"])
    ap.add_argument("--app", default="zwcad", choices=["zwcad", "autocad", "auto"])
    ap.add_argument("--plan-json", help="离线测试：直接读取 JSON 指令单而不调用 AI")
    ap.add_argument("--offline", action="store_true", help="离线测试：plan 阶段不连接 CAD")
    ap.add_argument("--confirmed", action="store_true", help="用户已确认高危操作（DELETE / 非安全白名单 RUN_COMMAND）")
    ap.add_argument("--library", default=str(cmd_lib.default_library_path()), help="指令库 JSON 路径")
    ap.add_argument("--no-library", action="store_true", help="不查指令库，强制调用 AI 重新解析")
    a = ap.parse_args()
    t_start = time.time()
    Path(a.work).mkdir(parents=True, exist_ok=True)
    rep = sel_mod.Report(Path(a.work) / "report.txt")
    try:
        code = {"plan": cmd_plan, "exec": cmd_exec, "run": cmd_run}[a.action](a, rep)
    except Exception as err:
        rep.add(f"出错：{err}")
        code = 2
    rep.save()
    append_run_log(a, code, rep, t_start)
    append_stats_log(a, code, t_start)
    write_text(Path(a.work) / "status.txt", str(code))
    print("\n".join(rep.lines))
    sys.exit(code)


# 不含插件清单的基础说明（实际调用 AI 时用 build_system_prompt(指令) 按指令附上相关插件命令）
SYSTEM_PROMPT = build_base_prompt()


if __name__ == "__main__":
    main()
