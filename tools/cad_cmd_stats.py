# -*- coding: utf-8 -*-
r"""“AI 执行 CAD 指令”的使用统计：分析 cad-ai-command-stats.jsonl，找出最常用、最费 AI 的指令，并能把它们固定成免 AI 流程。

- 数据：%LOCALAPPDATA%\AutoHotkeyPanel\cad-ai-command-stats.jsonl（cad_ai_command.py 每次运行追加一行，超过 5MB 轮换为 .jsonl.old）。
- “固定”：取这句指令最近一次执行成功时的指令单存进解析结果库（cad_cmd_library），并加进常用指令清单；
  以后输入同一句原话或点常用按钮都免 AI，指令单调用时仍重新走白名单校验。
- 只依赖标准库，AHK 端用 RunWait 调用。

命令行：
  report --out <报告.txt> [--tsv <建议清单.tsv>] [--min 2]   生成统计报告与建议清单
  fix    --name-file <文件>                               固定文件里每行一句指令
退出码：0 成功；1 业务失败（原因写入 --report 或标准输出）；2 参数错误。
"""
import argparse
import json
import os
import sys
import time
from collections import OrderedDict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cad_cmd_library as cmd_lib  # noqa: E402

PARSE_ACTIONS = ("plan", "run")
SOURCE_ZH = {"library": "已存解析", "fast": "本地极速解析", "ai": "调用 AI", "offline": "离线测试", "": "未解析"}


def panel_dir():
    root = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(root) / "AutoHotkeyPanel"


def stats_path():
    return panel_dir() / "cad-ai-command-stats.jsonl"


def favorites_path():
    return panel_dir() / "cad-ai-command-favorites.tsv"


def load_records(path=None):
    path = Path(path or stats_path())
    records = []
    for p in (path.with_suffix(".jsonl.old"), path):
        if not p.exists():
            continue
        for line in p.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if isinstance(rec, dict) and rec.get("instruction"):
                records.append(rec)
    return records


def import_text_log(log_path=None, stats=None):
    """统计文件还不存在时，从旧的文字日志 cad-ai-command.log（及 .log.old）导入历史：时间、动作、退出码、原话、来源、AI 次数。
    旧日志没有词元；执行成功（run 退出码 0）且有 AI 原始返回的，记下最后一次返回的 JSON（raw_plan），
    固定时再经 cad_ai_command 的白名单校验后才存。返回导入条数。"""
    import re
    stats = Path(stats or stats_path())
    log_path = Path(log_path or (panel_dir() / "cad-ai-command.log"))
    if stats.exists():
        return 0
    head_re = re.compile(r"^===== (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) \| (\w+) \| 退出码 (\d+) =====$")
    recs = []

    def finish(rec):
        raw = rec.pop("_raw", None)
        if raw and rec["action"] == "run" and rec["code"] == 0:
            rec["raw_plan"] = raw
        if rec.get("instruction"):
            recs.append(rec)

    for p in (log_path.with_suffix(".log.old"), log_path):
        if not p.exists():
            continue
        cur = None
        raw_lines = None
        for line in p.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            m = head_re.match(line.strip())
            if m:
                if cur:
                    if raw_lines is not None:
                        cur["_raw"] = "\n".join(raw_lines)
                    finish(cur)
                raw_lines = None
                cur = {"time": m[1], "action": m[2], "code": int(m[3]), "source": "", "ai_calls": 0,
                       "input_tokens": 0, "output_tokens": 0, "imported": True}
                continue
            if cur is None:
                continue
            is_ai_head = "次 AI 原始返回" in line and line.startswith("第 ")
            if raw_lines is not None:
                if line.startswith("解析结果：") or line.startswith("结果：") or is_ai_head:
                    cur["_raw"] = "\n".join(raw_lines)
                    raw_lines = None
                else:
                    raw_lines.append(line)
                    continue
            if line.startswith("指令原文：") and not cur.get("instruction"):
                cur["instruction"] = line[len("指令原文："):].strip()
            elif is_ai_head:
                cur["ai_calls"] += 1
                cur["source"] = "ai"
                raw_lines = []
            elif line.startswith("解析完成（") or line.startswith("暂不支持该指令（"):
                inner = line.split("（", 1)[1]
                if inner.startswith("指令库"):
                    cur["source"] = "library"
                elif inner.startswith("本地极速解析"):
                    cur["source"] = "fast"
                elif not cur["source"]:
                    cur["source"] = "ai"
                if "）：" in line:
                    cur["summary"] = line.split("）：", 1)[1].strip()
        if cur:
            if raw_lines is not None:
                cur["_raw"] = "\n".join(raw_lines)
            finish(cur)
    if recs:
        stats.parent.mkdir(parents=True, exist_ok=True)
        stats.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in recs), encoding="utf-8")
    return len(recs)


def read_favorites(path=None):
    path = Path(path or favorites_path())
    items = []
    if not path.exists():
        return items
    for line in path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        f = line.split("\t")
        if len(f) >= 2 and f[1].strip():
            items.append({"name": f[0].strip(), "instruction": f[1].strip(), "mode": (f[2].strip() if len(f) > 2 else "run")})
    return items


def _tokens(rec):
    return int(rec.get("input_tokens") or 0) + int(rec.get("output_tokens") or 0)


def analyze(records, library=None, favorites=None, min_ai=2):
    """按原话（去空白、忽略大小写）分组统计；返回 (概况, 各指令统计列表, 同一流程多种说法)。"""
    library = library if library is not None else cmd_lib.load()
    favorites = favorites if favorites is not None else read_favorites()
    fav_keys = {cmd_lib.normalize_key(f["instruction"]) for f in favorites} | {cmd_lib.normalize_key(f["name"]) for f in favorites}
    parses = [r for r in records if r.get("action") in PARSE_ACTIONS]
    groups = OrderedDict()
    for r in records:
        key = cmd_lib.normalize_key(r["instruction"])
        g = groups.setdefault(key, {"instruction": r["instruction"], "uses": 0, "ai": 0, "free": 0, "failed": 0,
                                    "tokens": 0, "ai_seconds": 0.0, "last": "", "plan": None, "summary": ""})
        if r.get("action") in PARSE_ACTIONS:
            g["uses"] += 1
            if r.get("source") == "ai":
                g["ai"] += 1
            elif r.get("source") in ("library", "fast"):
                g["free"] += 1
            if r.get("code") not in (0, 3):
                g["failed"] += 1
            g["tokens"] += _tokens(r)
            g["ai_seconds"] += float(r.get("ai_seconds") or 0)
        g["last"] = max(g["last"], r.get("time", ""))
        g["instruction"] = r["instruction"]
        if r.get("plan") or r.get("raw_plan"):
            g["plan"] = r.get("plan") or r.get("raw_plan")
            g["summary"] = r.get("summary", "") or g["summary"]
        elif r.get("summary") and not g["summary"]:
            g["summary"] = r["summary"]
    items = []
    for key, g in groups.items():
        if not g["uses"]:
            continue
        fixed = cmd_lib.find(library, g["instruction"]) is not None
        if fixed:
            status = "已固定"
        elif g["ai"] == 0 and g["free"]:
            status = "本地规则免 AI"
        elif g["plan"]:
            status = "可固定"
        else:
            status = "需先执行成功一次"
        g.update(key=key, fixed=fixed, favorite=key in fav_keys, status=status,
                 suggest=(not fixed and g["ai"] >= min_ai))
        items.append(g)
    items.sort(key=lambda g: (-g["uses"], -g["tokens"], g["instruction"]))
    # 同一流程（指令单指纹相同）出现了多种说法：适合加进本地极速解析规则
    sig_groups = OrderedDict()
    for r in parses:
        sig = r.get("signature")
        if not sig or r.get("source") != "ai":
            continue
        entry = sig_groups.setdefault(sig, {"summary": r.get("summary", ""), "wordings": OrderedDict(), "ai": 0, "tokens": 0})
        entry["wordings"][cmd_lib.normalize_key(r["instruction"])] = r["instruction"]
        entry["ai"] += 1
        entry["tokens"] += _tokens(r)
    flows = [v for v in sig_groups.values() if len(v["wordings"]) >= 2]
    flows.sort(key=lambda v: (-v["ai"], -len(v["wordings"])))
    overview = {
        "records": len(records),
        "parses": len(parses),
        "first": min((r.get("time", "") for r in records), default=""),
        "last": max((r.get("time", "") for r in records), default=""),
        "by_source": {src: sum(1 for r in parses if r.get("source") == src) for src in ("library", "fast", "ai")},
        "ai_calls": sum(int(r.get("ai_calls") or 0) for r in parses),
        "input_tokens": sum(int(r.get("input_tokens") or 0) for r in parses),
        "output_tokens": sum(int(r.get("output_tokens") or 0) for r in parses),
        "ai_seconds": round(sum(float(r.get("ai_seconds") or 0) for r in parses), 1),
    }
    return overview, items, flows


def format_report(overview, items, flows, top=15):
    if not overview["parses"]:
        return "还没有使用记录。每次执行或解析指令后都会自动记一条，用过一阵再来看。"
    src = overview["by_source"]
    free = src["library"] + src["fast"]
    lines = [
        f"统计区间：{overview['first']} ~ {overview['last']}，共解析 {overview['parses']} 次。",
        f"免 AI {free} 次（已存解析 {src['library']}、本地极速解析 {src['fast']}），调用 AI {src['ai']} 次"
        f"（共请求 {overview['ai_calls']} 次" + (
            f"，输入 {overview['input_tokens']} 词元、输出 {overview['output_tokens']} 词元，等待 AI 合计 {overview['ai_seconds']} 秒）。"
            if overview["input_tokens"] or overview["output_tokens"] else "；早期记录来自旧日志，没有词元数据）。"),
        "",
        f"最常用的指令（前 {min(top, len(items))} 条）：",
    ]
    for i, g in enumerate(items[:top], 1):
        extra = (f"，AI {g['ai']} 次" + (f"、{g['tokens']} 词元" if g["tokens"] else "")) if g["ai"] else ""
        lines.append(f"{i:>2}. {g['instruction']} —— {g['uses']} 次{extra}【{g['status']}】")
    suggest = [g for g in items if g["suggest"]]
    if suggest:
        tokens = sum(g["tokens"] for g in suggest)
        spent = f"，过去共花了 {tokens} 词元" if tokens else ""
        lines += ["", f"建议固定（反复调用 AI 的 {len(suggest)} 条{spent}）：固定后点按钮或输入原话直接执行，不再调用 AI。"]
        for g in suggest:
            lines.append(f"- {g['instruction']}（AI {g['ai']} 次）【{g['status']}】")
    if flows:
        lines += ["", "同一个流程有多种说法（可请开发者加进“本地极速解析”规则，任何说法都免 AI）："]
        for v in flows[:10]:
            lines.append(f"- {v['summary'] or '（无摘要）'}：" + " / ".join(v["wordings"].values()) + f"（AI {v['ai']} 次）")
    return "\n".join(lines)


def write_tsv(items, path):
    rows = []
    for g in items:
        rows.append("\t".join([
            " ".join(g["instruction"].split()), str(g["uses"]), str(g["ai"]), str(g["tokens"]), g["status"],
            "是" if g["suggest"] else "", " ".join((g["summary"] or "").split()), g["last"],
        ]))
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text("\n".join(rows) + ("\n" if rows else ""), encoding="utf-8")


def validate_raw_plan(raw_text, instruction):
    import cad_ai_command as cmd_mod
    raw = cmd_mod.base.extract_json(raw_text)
    plan = cmd_mod.validate_and_normalize_plan(raw, forced_scope="auto", instruction=instruction, has_selection=True)
    if str(plan.get("action", "")).upper() == "NONE":
        raise ValueError("解析结果是“暂不支持”")
    return {k: v for k, v in plan.items() if not str(k).startswith("_")}


def fix_instructions(instructions, records=None, library_path=None, fav_path=None):
    """把每句指令最近一次执行成功的指令单存进解析结果库，并加进常用指令清单。返回 (成功条数, 说明行)。"""
    records = records if records is not None else load_records()
    data = cmd_lib.load(library_path)
    fav_path = Path(fav_path or favorites_path())
    favorites = read_favorites(fav_path)
    fav_by_key = {cmd_lib.normalize_key(f["instruction"]): f for f in favorites}
    done, msgs, new_favs = 0, [], []
    for text in instructions:
        text = " ".join(str(text).split())
        if not text:
            continue
        key = cmd_lib.normalize_key(text)
        latest = None
        for r in records:
            if cmd_lib.normalize_key(r.get("instruction")) == key and (r.get("plan") or r.get("raw_plan")):
                latest = r
        if latest is None:
            msgs.append(f"“{text}”还没有执行成功的记录，先执行成功一次再固定。")
            continue
        plan = latest.get("plan")
        if not plan:
            # 旧文字日志导入的 AI 原始返回：按当前白名单规则重新校验，通过才存
            try:
                plan = validate_raw_plan(latest["raw_plan"], latest["instruction"])
            except Exception as err:  # noqa: BLE001
                msgs.append(f"“{text}”的历史解析结果不符合当前校验规则（{err}），请重新执行一次再固定。")
                continue
        fav = fav_by_key.get(key)
        name = fav["name"] if fav else text[:16]
        try:
            cmd_lib.add_or_replace(data, name, latest["instruction"], plan)
        except ValueError as err:
            msgs.append(f"“{text}”固定失败：{err}")
            continue
        if not fav:
            entry = {"name": name, "instruction": latest["instruction"], "mode": "run"}
            fav_by_key[key] = entry
            new_favs.append(entry)
        done += 1
        msgs.append(f"已固定“{name}”：以后免 AI 直接执行。")
    if done:
        cmd_lib.save_data(data, library_path)
    # 常用清单还没建（主窗口从没打开过）时不抢先建：打开时会从解析结果库自动并入
    if new_favs and fav_path.exists():
        text = fav_path.read_text(encoding="utf-8-sig") if fav_path.exists() else ""
        if text and not text.endswith("\n"):
            text += "\n"
        text += "".join(f"{f['name']}\t{f['instruction']}\t{f['mode']}\n" for f in new_favs)
        fav_path.parent.mkdir(parents=True, exist_ok=True)
        fav_path.write_text(text, encoding="utf-8")
    return done, msgs


def main():
    ap = argparse.ArgumentParser(description="AI 执行 CAD 指令：使用统计")
    ap.add_argument("action", choices=["report", "fix"])
    ap.add_argument("--out", help="report：报告文本输出路径")
    ap.add_argument("--tsv", help="report：各指令统计清单（指令/次数/AI 次数/词元/状态/建议/摘要/最近）")
    ap.add_argument("--min", type=int, default=2, help="report：调用 AI 达到几次算“建议固定”")
    ap.add_argument("--name-file", help="fix：UTF-8 文本，每行一句要固定的指令")
    ap.add_argument("--report", help="结果说明写入此文件")
    a = ap.parse_args()
    code, msg = 0, ""
    try:
        if a.action == "report":
            import_text_log()
            overview, items, flows = analyze(load_records(), min_ai=a.min)
            text = format_report(overview, items, flows)
            if a.out:
                Path(a.out).parent.mkdir(parents=True, exist_ok=True)
                Path(a.out).write_text(text, encoding="utf-8")
            if a.tsv:
                write_tsv(items, a.tsv)
            msg = f"已统计 {overview['parses']} 次解析、{len(items)} 种指令。"
        else:
            if not a.name_file:
                raise ValueError("缺少 --name-file。")
            lines = [ln.strip() for ln in Path(a.name_file).read_text(encoding="utf-8-sig").splitlines() if ln.strip()]
            done, msgs = fix_instructions(lines)
            msg = "\n".join(msgs) if msgs else "没有要固定的指令。"
            code = 0 if done else 1
    except (ValueError, OSError) as err:
        code, msg = 1, str(err)
    except Exception as err:  # noqa: BLE001
        code, msg = 2, f"出错：{err}"
    if a.report:
        try:
            Path(a.report).parent.mkdir(parents=True, exist_ok=True)
            Path(a.report).write_text(msg, encoding="utf-8")
        except OSError:
            pass
    print(msg)
    sys.exit(code)


if __name__ == "__main__":
    main()
