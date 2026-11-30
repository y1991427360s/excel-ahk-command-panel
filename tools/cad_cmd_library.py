# -*- coding: utf-8 -*-
r"""“AI 执行 CAD 指令”的指令库：把校验通过的 JSON 指令单起名保存，下次免 AI 直接调用。

- 数据：%LOCALAPPDATA%\AutoHotkeyPanel\cad-ai-command-library.json（Python 独占读写）。
- 清单：同目录 cad-ai-command-library.tsv（名称 \t 指令原文 \t 使用次数 \t 最近使用 \t 摘要），
  每次变更后重写，供 AHK 窗口直接读取，不必为了列表启动 Python。
- 本模块只依赖标准库，AHK 端用 RunWait 调用增删改时启动很快。
- 库里的指令单调用时仍要经 cad_ai_command.validate_and_normalize_plan 重新校验，
  DELETE / 非安全命令照样二次确认，不会因为“存过”而放宽。

命令行（AHK 调用）：
  save    --work <工作目录>  [--name-file <文件>]   把工作目录里的 plan.json 存入库（同名覆盖）
  delete  --name-file <文件>                         删除（文件第一行为名称）
  rename  --name-file <文件>                         重命名（第一行旧名，第二行新名）
  export                                             只重写 TSV 清单
退出码：0 成功；1 业务失败（原因写入 --report 或标准输出）；2 参数错误。
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

MAX_ITEMS = 200
MAX_NAME_LEN = 40

FULL_DRAWING_KEYWORDS = ("全图", "整张图", "整图", "整个图", "全部图纸", "当前空间", "模型空间")


def default_library_path():
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "AutoHotkeyPanel" / "cad-ai-command-library.json"


def _clean(text, limit=None):
    s = " ".join(str(text or "").replace("\t", " ").split())
    if limit and len(s) > limit:
        s = s[:limit]
    return s


def normalize_key(text):
    """命中比较用：去掉所有空白并转小写。"""
    return "".join(str(text or "").split()).lower()


def load(path=None):
    path = Path(path or default_library_path())
    if not path.exists():
        return {"version": 1, "items": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        # 库文件损坏时不覆盖，先备份再从空库开始
        try:
            path.replace(path.with_name(path.name + f".broken-{time.strftime('%Y%m%d-%H%M%S')}"))
        except OSError:
            pass
        return {"version": 1, "items": []}
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return {"version": 1, "items": []}
    data["items"] = [x for x in data["items"] if isinstance(x, dict) and x.get("name") and isinstance(x.get("plan"), dict)]
    return data


def _atomic_write(path, text, encoding="utf-8"):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding=encoding)
    os.replace(tmp, path)


def sorted_items(data):
    """常用在前：使用次数降序，其次最近使用 / 保存时间降序。"""
    return sorted(
        data["items"],
        key=lambda x: (-int(x.get("uses") or 0), -(x.get("last_used") or x.get("created") or 0)),
    )


def save_data(data, path=None):
    path = Path(path or default_library_path())
    data["items"] = sorted_items(data)
    _atomic_write(path, json.dumps(data, ensure_ascii=False, indent=2))
    export_tsv(data, path)


def tsv_path(path=None):
    path = Path(path or default_library_path())
    return path.with_suffix(".tsv")


def export_tsv(data, path=None):
    lines = []
    for it in sorted_items(data):
        last = it.get("last_used") or 0
        last_txt = time.strftime("%Y-%m-%d %H:%M", time.localtime(last)) if last else ""
        lines.append("\t".join([
            _clean(it.get("name")),
            _clean(it.get("instruction")),
            str(int(it.get("uses") or 0)),
            last_txt,
            _clean((it.get("plan") or {}).get("summary")),
        ]))
    _atomic_write(tsv_path(path), "\n".join(lines) + ("\n" if lines else ""))


def find(data, text):
    """按名称或指令原文（忽略空白与大小写）完全匹配。"""
    key = normalize_key(text)
    if not key:
        return None
    for it in data["items"]:
        if normalize_key(it.get("name")) == key or normalize_key(it.get("instruction")) == key:
            return it
    return None


def find_by_name(data, name):
    key = normalize_key(name)
    for it in data["items"]:
        if normalize_key(it.get("name")) == key:
            return it
    return None


def plan_for_storage(plan, instruction):
    """去掉 _meta 等运行期信息；作用范围除非原话明确说全图，否则存为 auto，调用时按当时选区与面板下拉决定。"""
    clean = {k: v for k, v in plan.items() if not str(k).startswith("_")}
    clean["scope"] = "space" if any(kw in (instruction or "") for kw in FULL_DRAWING_KEYWORDS) else "auto"
    return clean


def add_or_replace(data, name, instruction, plan):
    name = _clean(name, MAX_NAME_LEN)
    if not name:
        raise ValueError("名称不能为空。")
    if str(plan.get("action") or "").upper() == "NONE":
        raise ValueError("这条指令解析结果是“暂不支持”，不能存入指令库。")
    now = time.time()
    old = find_by_name(data, name)
    item = {
        "name": name,
        "instruction": _clean(instruction),
        "plan": plan_for_storage(plan, instruction),
        "created": now,
        "last_used": 0,
        "uses": 0,
    }
    if old:
        item["created"] = old.get("created") or now
        item["uses"] = int(old.get("uses") or 0)
        item["last_used"] = old.get("last_used") or 0
        data["items"].remove(old)
    else:
        # 同一句指令换了名字再存，视为同一条，避免重复
        dup = find(data, instruction)
        if dup and normalize_key(dup.get("instruction")) == normalize_key(instruction):
            item["uses"] = int(dup.get("uses") or 0)
            item["last_used"] = dup.get("last_used") or 0
            data["items"].remove(dup)
    if len(data["items"]) >= MAX_ITEMS:
        raise ValueError(f"指令库最多保存 {MAX_ITEMS} 条，请先删除不用的。")
    data["items"].append(item)
    return item


def touch(name, path=None):
    """记录一次命中（使用次数 +1、更新最近使用时间）。失败不影响执行。"""
    try:
        data = load(path)
        it = find_by_name(data, name)
        if it:
            it["uses"] = int(it.get("uses") or 0) + 1
            it["last_used"] = time.time()
            save_data(data, path)
    except Exception:
        pass


def _read_lines(path):
    raw = Path(path).read_bytes()
    for enc in ("utf-8-sig", "gbk"):
        try:
            return [ln.strip() for ln in raw.decode(enc).splitlines()]
        except UnicodeDecodeError:
            continue
    return [ln.strip() for ln in raw.decode("utf-8", errors="replace").splitlines()]


def main():
    ap = argparse.ArgumentParser(description="AI 执行 CAD 指令：指令库")
    ap.add_argument("action", choices=["save", "delete", "rename", "export"])
    ap.add_argument("--work", help="cad_ai_command 的工作目录（save 时读取 plan.json）")
    ap.add_argument("--name-file", help="UTF-8 文本：save/delete 第一行为名称，rename 第一行旧名、第二行新名")
    ap.add_argument("--library", default=str(default_library_path()))
    ap.add_argument("--report", help="结果说明写入此文件")
    a = ap.parse_args()

    msg, code = "", 0
    try:
        data = load(a.library)
        lines = _read_lines(a.name_file) if a.name_file else []
        if a.action == "save":
            if not a.work:
                raise ValueError("缺少 --work。")
            plan_path = Path(a.work) / "plan.json"
            if not plan_path.exists():
                raise ValueError("还没有解析好的指令，请先执行或解析一次再存入指令库。")
            plan = json.loads(plan_path.read_text(encoding="utf-8-sig"))
            instruction = (plan.get("_meta") or {}).get("instruction") or ""
            name = lines[0] if lines and lines[0] else instruction
            item = add_or_replace(data, name, instruction, plan)
            save_data(data, a.library)
            msg = f"已存入指令库：{item['name']}"
        elif a.action == "delete":
            name = lines[0] if lines else ""
            it = find_by_name(data, name)
            if not it:
                raise ValueError(f"指令库里没有“{name}”。")
            data["items"].remove(it)
            save_data(data, a.library)
            msg = f"已从指令库删除：{it['name']}"
        elif a.action == "rename":
            old_name = lines[0] if len(lines) > 0 else ""
            new_name = _clean(lines[1] if len(lines) > 1 else "", MAX_NAME_LEN)
            it = find_by_name(data, old_name)
            if not it:
                raise ValueError(f"指令库里没有“{old_name}”。")
            if not new_name:
                raise ValueError("新名称不能为空。")
            other = find_by_name(data, new_name)
            if other and other is not it:
                raise ValueError(f"已有同名指令“{new_name}”。")
            it["name"] = new_name
            save_data(data, a.library)
            msg = f"已重命名为：{new_name}"
        else:
            export_tsv(data, a.library)
            msg = f"已导出 {len(data['items'])} 条。"
    except (ValueError, OSError) as err:
        msg, code = str(err), 1
    except Exception as err:  # noqa: BLE001
        msg, code = f"出错：{err}", 2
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
