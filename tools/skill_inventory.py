"""只读扫描本机技能目录；不把静态可发现状态当作会话加载状态。"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import tempfile
import tomllib
from pathlib import Path

FIELDS = ("host", "name", "status", "description", "path", "source", "reason")
HOSTS = ("Codex", "Claude", "Antigravity", "Antigravity CLI")


def read_text(path: Path) -> str:
    for encoding in ("utf-8-sig", "gbk", "utf-16"):
        try:
            return path.read_text(encoding=encoding)
        except UnicodeError:
            pass
    raise ValueError("文件编码无法识别")


def clean(value: object) -> str:
    return re.sub(r"[\t\r\n]+", " ", str(value)).strip()


def scalar(value: str) -> str:
    value = value.strip()
    if value.startswith('"') and value.endswith('"'):
        try:
            return json.loads(value)
        except ValueError:
            return value[1:-1]
    if value.startswith("'") and value.endswith("'"):
        return value[1:-1].replace("''", "'")
    return value


def metadata(path: Path) -> dict[str, str]:
    text = read_text(path)
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    result = {}
    for index, line in enumerate(lines[1:], 1):
        if line.strip() == "---":
            break
        match = re.match(r"^(name|description):\s*(.*)$", line)
        if not match:
            continue
        key, value = match.groups()
        # 本机技能使用普通标量、带引号标量，以及 YAML 折行/块标量。
        pieces = []
        for following in lines[index + 1:]:
            if not following.strip():
                pieces.append("")
            elif following[:1].isspace():
                pieces.append(following.strip())
            else:
                break
        stripped = value.strip()
        if stripped in (">", "|", ">-", "|-", ">+", "|+"):
            value = " ".join(pieces)
        elif pieces and (not stripped or not (len(stripped) >= 2 and stripped.startswith(('"', "'")) and stripped[-1:] == stripped[:1])):
            value += " " + " ".join(pieces)
        result[key] = clean(scalar(value))
    return result


def children(path: Path) -> list[Path]:
    try:
        return sorted(path.iterdir(), key=lambda p: p.name.casefold())
    except OSError:
        return []


def canonical(path: Path) -> str:
    try:
        return os.path.normcase(str(path.resolve()))
    except (OSError, RuntimeError):
        return os.path.normcase(str(path.absolute()))


def load_config(path: Path, kind: str) -> tuple[dict, str]:
    if not path.exists():
        return {}, ""
    try:
        text = read_text(path)
        parsed = tomllib.loads(text) if kind == "toml" else json.loads(text)
        if not isinstance(parsed, dict):
            raise ValueError("配置不是对象")
        return parsed, ""
    except (OSError, ValueError):
        return {}, "配置无法读取或解析，启用状态待确认"


def scan(home: Path) -> list[dict[str, str]]:
    home = home.absolute()
    rows = []
    codex, codex_error = load_config(home / ".codex/config.toml", "toml")
    claude, claude_error = load_config(home / ".claude/settings.json", "json")
    ag_manifest, ag_error = load_config(home / ".gemini/config/skills.json", "json")
    ag_excludes = ag_manifest.get("exclude", [])
    if not isinstance(ag_excludes, list) or any(not isinstance(value, str) for value in ag_excludes):
        ag_error = "Antigravity 用户级 skills.json 的 exclude 必须是字符串数组，启用状态待确认"
        ag_excludes = []
    skill_config = codex.get("skills", {})
    rules = skill_config.get("config", []) if isinstance(skill_config, dict) else []
    plugin_config = codex.get("plugins", {})
    plugin_flags = claude.get("enabledPlugins", {})
    if not isinstance(skill_config, dict) or not isinstance(rules, list) or not isinstance(plugin_config, dict):
        codex_error = "Codex 技能或插件配置结构异常，启用状态待确认"
    if not isinstance(plugin_flags, dict):
        claude_error = "Claude 插件配置结构异常，启用状态待确认"

    def add(host: str, skill: Path, source: str, status="可发现", reason="位于该宿主技能目录；是否已加载取决于新会话与任务匹配"):
        path = skill / "SKILL.md"
        name = skill.name
        description = ""
        if not path.is_file():
            if skill.is_symlink() or getattr(skill, "is_junction", lambda: False)():
                status, reason = "目录失效", "目录联接或符号链接的目标缺失，或目标没有 SKILL.md"
            else:
                return
        else:
            try:
                info = metadata(path)
                name = info.get("name", name)
                description = info.get("description", "")
                if not info.get("name") or not description:
                    status, reason = "待确认", "SKILL.md 缺少有效的 name 或 description 元数据"
            except (OSError, ValueError):
                status, reason = "待确认", "SKILL.md 无法读取或编码无法识别"
        error = codex_error if host == "Codex" else claude_error if host == "Claude" else ""
        if error and status == "可发现":
            status, reason = "待确认", error
        if source in ("桌面版技能目录", "桌面与命令行共享目录"):
            # 官方发现规则：顶层 exclude 精确匹配文件夹名或相对路径，不支持通配符。
            # CLI 的两个专用目录优先于 manifest，不能在这里应用排除。
            relative = skill.relative_to(home / ".gemini/config/skills").as_posix()
            if ag_error and status == "可发现":
                status, reason = "待确认", ag_error
            elif path.is_file() and (skill.name in ag_excludes or relative in ag_excludes):
                status, reason = "已禁用", "Antigravity 用户级 skills.json 顶层 exclude 明确排除此技能"
        if host == "Codex" and path.is_file():
            # 单技能覆盖规则不能重新启用被禁用的整个插件，也不能修复无效元数据。
            base_status, base_reason = status, reason
            bundled = skill_config.get("bundled", {}) if isinstance(skill_config, dict) else {}
            bundled_disabled = source == "系统内置" and isinstance(bundled, dict) and bundled.get("enabled") is False
            if bundled_disabled:
                status, reason = "已禁用", "Codex 配置 skills.bundled.enabled=false"
            for rule in rules if isinstance(rules, list) else []:
                if not isinstance(rule, dict):
                    continue
                configured_path = rule.get("path")
                path_match = False
                if isinstance(configured_path, str):
                    if configured_path == "~":
                        configured = home
                    elif configured_path.startswith(("~/", "~\\")):
                        configured = home / configured_path[2:]
                    else:
                        configured = Path(configured_path)
                    if not configured.is_absolute():
                        configured = home / ".codex" / configured
                    path_match = canonical(configured) in (canonical(path), canonical(skill))
                if path_match or rule.get("name") == name:
                    if rule.get("enabled") is False:
                        status, reason = "已禁用", "Codex skills.config 明确设置 enabled=false（含真实路径匹配）"
                    elif rule.get("enabled") is True and not bundled_disabled:
                        status, reason = base_status, base_reason
        rows.append(dict(zip(FIELDS, map(clean, (host, name, status, description, path, source, reason)))))

    def directory(host: str, root: Path, source: str, status="可发现", reason="位于该宿主技能目录；是否已加载取决于新会话与任务匹配", containers=()):
        seen = set()
        def walk(folder: Path, depth: int):
            key = canonical(folder)
            if key in seen or depth > 4:
                return
            seen.add(key)
            for child in children(folder):
                if child.name in containers:
                    walk(child, depth + 1)
                elif child.name.startswith("."):
                    continue
                elif child.is_dir() or child.is_symlink() or getattr(child, "is_junction", lambda: False)():
                    if (child / "SKILL.md").is_file() or not child.exists():
                        add(host, child, source, status, reason)
                    elif depth < 3:
                        # synced 及技能合集可含下一层 SKILL.md；限定深度和真实路径去重。
                        walk(child, depth + 1)
        walk(root, 0)

    directory("Codex", home / ".codex/skills", "用户目录")
    directory("Codex", home / ".codex/skills/.system", "系统内置")
    directory("Codex", home / ".agents/skills", "通用技能目录")
    directory("Codex", home / ".agents/skills/.disabled", "隔离目录", "已禁用", "已移到 .disabled 隔离目录，不在正常发现目录内")
    directory("Claude", home / ".claude/skills", "用户目录")
    directory("Antigravity", home / ".gemini/config/skills", "桌面版技能目录")
    directory("Antigravity CLI", home / ".gemini/antigravity-cli/skills", "命令行技能目录")
    directory("Antigravity CLI", home / ".gemini/config/skills", "桌面与命令行共享目录")
    directory("Antigravity CLI", home / ".gemini/skills", "命令行兼容目录")
    directory("Antigravity", home / ".antigravity/skills", "历史备用目录", "未接入", "历史备用位置，不能作为当前桌面版已接入的证据")

    # Codex 插件缓存只枚举 市场/插件/版本，不扫描其它插件代码。
    for market in children(home / ".codex/plugins/cache"):
        for plugin in children(market):
            versions = [p for p in children(plugin) if p.is_dir()]
            if not versions:
                continue
            versions.sort(key=lambda p: tuple(int(n) for n in re.findall(r"\d+", p.name)))
            selected = versions[-1]
            key = f"{plugin.name}@{market.name}"
            # cache 中含市场预下载包；仅配置登记的插件才算本机安装库存。
            if not isinstance(plugin_config, dict) or key not in plugin_config:
                continue
            entry = plugin_config.get(key, {}) if isinstance(plugin_config, dict) else {}
            enabled = entry.get("enabled") if isinstance(entry, dict) else None
            status = "可发现" if enabled is True else "已禁用" if enabled is False else "待确认"
            reason = ("插件配置 enabled=true；展示本机最新缓存版本，实际加载版本以宿主为准" if enabled is True else "插件配置 enabled=false" if enabled is False else "仅发现插件缓存，没有明确启用设置")
            directory("Codex", selected / "skills", f"插件：{key}", status, reason)

    installed, installed_error = load_config(home / ".claude/plugins/installed_plugins.json", "json")
    installed_plugins = installed.get("plugins", {})
    if not isinstance(installed_plugins, dict):
        installed_plugins = {}
        installed_error = "Claude 插件安装清单结构异常，插件状态待确认"
    for key, entries in installed_plugins.items():
        for entry in entries if isinstance(entries, list) else []:
            if not isinstance(entry, dict) or entry.get("scope") not in (None, "user"):
                continue
            path = entry.get("installPath")
            if not isinstance(path, str):
                continue
            enabled = plugin_flags.get(key) if isinstance(plugin_flags, dict) else None
            status = "可发现" if enabled is True else "已禁用" if enabled is False else "待确认"
            reason = "用户设置明确启用此插件" if enabled is True else "用户设置明确禁用此插件" if enabled is False else "已安装插件，但用户设置没有明确启用；项目级设置可能覆盖"
            directory("Claude", Path(path) / "skills", f"插件：{key}", status, reason)

    # 以同名技能为一项库存，保留每个来源；缺席的宿主生成空路径行。
    unique = {}
    for row in rows:
        key = (row["host"], canonical(Path(row["path"])), row["status"])
        unique.setdefault(key, row)
    rows = list(unique.values())
    descriptions = {}
    for row in rows:
        if row["description"]:
            descriptions.setdefault(row["name"], row["description"])
    names = sorted({r["name"] for r in rows}, key=str.casefold)
    present = {(r["host"], r["name"]) for r in rows}
    for name in names:
        for host in HOSTS:
            if (host, name) not in present:
                error = codex_error if host == "Codex" else (claude_error or installed_error) if host == "Claude" else ag_error if host in ("Antigravity", "Antigravity CLI") else ""
                status = "待确认" if error else "未接入"
                reason = error or "在本次扫描的该宿主用户级目录和已安装插件中未发现；不包含项目级技能与会话动态目录"
                rows.append(dict(zip(FIELDS, (host, name, status, descriptions.get(name, ""), "", "未发现", reason))))
    return sorted(rows, key=lambda r: (r["name"].casefold(), HOSTS.index(r["host"]), r["path"].casefold()))


def write_report(path: Path, rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8-sig", newline="", dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            writer = csv.DictWriter(stream, fieldnames=FIELDS, delimiter="\t", lineterminator="\n", quoting=csv.QUOTE_NONE, quotechar=None)
            writer.writeheader()
            writer.writerows(rows)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=Path.home())
    parser.add_argument("--report", type=Path)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    rows = scan(args.home)
    if args.report:
        write_report(args.report, rows)
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    if not args.report and not args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
