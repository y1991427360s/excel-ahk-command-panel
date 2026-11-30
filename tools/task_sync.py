"""2号面板任务同步桥接；凭据只用当前 Windows 用户的 DPAPI 保存。"""
from __future__ import annotations

import argparse
import configparser
import ctypes
import http.cookies
import ipaddress
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request

COOKIE_NAME = "sen_task_session"
MAX_RESPONSE = 8 * 1024 * 1024
TIMEOUT = 20


class TaskError(Exception):
    def __init__(self, message, status="error"):
        super().__init__(message)
        self.status = status


def atomic_write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def origin_for(url):
    try:
        value = str(url).strip()
        if re.search(r'[\x00-\x20\x7f\\"]', value):
            raise ValueError()
        parts = urllib.parse.urlsplit(value)
        host = parts.hostname
        if not host or parts.username is not None or parts.password is not None:
            raise ValueError()
        host = host.lower().encode("idna").decode("ascii")
        port = parts.port
        if port is not None and not 1 <= port <= 65535:
            raise ValueError()
        try:
            loopback = ipaddress.ip_address(host).is_loopback
        except ValueError:
            loopback = host == "localhost"
        if parts.scheme != "https" and not (parts.scheme == "http" and loopback):
            raise ValueError()
        display_host = "[" + host + "]" if ":" in host else host
        default = 443 if parts.scheme == "https" else 80
        return parts.scheme + "://" + display_host + (":" + str(port) if port and port != default else "")
    except (ValueError, UnicodeError):
        raise TaskError("待办网址无效：请使用 HTTPS，本机测试可使用 HTTP。") from None


def configured_origin(root):
    config = configparser.ConfigParser(interpolation=None)
    try:
        raw = (root / "panel2-services.ini").read_bytes()
        encoding = "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
        config.read_string(raw.decode(encoding))
        url = config.get("tasks", "url", fallback="")
    except (OSError, configparser.Error, UnicodeError):
        raise TaskError("无法读取待办网址，请重新设置。") from None
    if not url:
        raise TaskError("请先设置待办网址。")
    return origin_for(url)


class DpapiVault:
    def __init__(self, path):
        self.path = Path(path)

    @staticmethod
    def transform(raw, decrypt=False):
        if os.name != "nt":
            raise TaskError("本机会话加密需要 Windows，请在 Windows 面板中登录。", "auth_required")

        class Blob(ctypes.Structure):
            _fields_ = [("size", ctypes.c_ulong), ("data", ctypes.POINTER(ctypes.c_ubyte))]

        crypt = ctypes.WinDLL("crypt32", use_last_error=True)
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        function = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
        function.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(Blob)]
        function.restype = ctypes.c_int
        kernel.LocalFree.argtypes = [ctypes.c_void_p]
        kernel.LocalFree.restype = ctypes.c_void_p
        buffer = (ctypes.c_ubyte * len(raw)).from_buffer_copy(raw)
        source, target = Blob(len(raw), buffer), Blob()
        # CRYPTPROTECT_UI_FORBIDDEN；不使用 LOCAL_MACHINE，只有当前用户可以解密。
        if not function(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
            raise TaskError("无法读取或保存本机会话，请重新登录。", "auth_required")
        try:
            return ctypes.string_at(target.data, target.size)
        finally:
            kernel.LocalFree(target.data)

    def load(self, origin):
        try:
            if not self.path.exists():
                return None
            if self.path.stat().st_size > 65536:
                raise ValueError()
            payload = json.loads(self.transform(self.path.read_bytes(), True).decode("utf-8"))
            if payload.get("origin") != origin:
                return None
            cookie = payload.get("cookie")
            if not isinstance(cookie, str) or not re.fullmatch(r"[A-Za-z0-9._~:-]{1,4096}", cookie):
                return None
            return cookie
        except (OSError, ValueError, UnicodeError, AttributeError):
            raise TaskError("本机会话无法读取，请重新登录。", "auth_required") from None

    def save(self, origin, cookie):
        raw = json.dumps({"origin": origin, "cookie": cookie}, separators=(",", ":")).encode("utf-8")
        atomic_write(self.path, self.transform(raw))


class OriginRedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(self, origin):
        self.origin = origin

    def redirect_request(self, request, fp, code, msg, headers, newurl):
        if origin_for(newurl) != self.origin:
            raise TaskError("服务器重定向到了其他网站，已停止同步。")
        return super().redirect_request(request, fp, code, msg, headers, newurl)


class TaskClient:
    def __init__(self, origin, vault, opener=None):
        self.origin = origin_for(origin)
        self.vault = vault
        self.opener = opener or urllib.request.build_opener(OriginRedirectHandler(self.origin))
        self.cookie = None

    def request(self, path, method="GET", data=None, authenticated=True):
        headers = {"Accept": "application/json", "User-Agent": "AutoHotkeyPanel-TaskSync/1"}
        if authenticated:
            if not self.cookie:
                raise TaskError("请登录待办网站以同步任务。", "auth_required")
            headers["Cookie"] = COOKIE_NAME + "=" + self.cookie
        body = None
        if data is not None:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        request = urllib.request.Request(self.origin + path, body, headers, method=method)
        try:
            with self.opener.open(request, timeout=TIMEOUT) as response:
                if origin_for(response.geturl()) != self.origin:
                    raise TaskError("服务器地址发生变化，已停止同步。")
                raw = response.read(MAX_RESPONSE + 1)
                if len(raw) > MAX_RESPONSE:
                    raise TaskError("任务数据过大，无法同步。")
                result = json.loads(raw.decode("utf-8-sig"))
                if not isinstance(result, dict):
                    raise TaskError("服务器返回的任务格式无效。")
                return result, response.headers
        except urllib.error.HTTPError as error:
            if error.code in (401, 403):
                raise TaskError("登录已过期或密码不正确，请重新登录。", "auth_required") from None
            raise TaskError("服务器暂时无法处理请求，请稍后重试。") from None
        except (urllib.error.URLError, OSError, TimeoutError, ValueError, UnicodeError):
            raise TaskError("无法连接待办网站或返回格式无效，请检查网络后重试。") from None

    def login(self, password):
        if not password or len(password) > 4096:
            raise TaskError("请输入有效的待办网站密码。", "auth_required")
        result, headers = self.request("/api/auth/login", "POST", {"password": password}, False)
        if result.get("success") is not True:
            raise TaskError("登录未成功，请重新输入密码。", "auth_required")
        cookies = http.cookies.SimpleCookie()
        try:
            for header in headers.get_all("Set-Cookie", []):
                cookies.load(header)
            value = cookies[COOKIE_NAME].value
            if not re.fullmatch(r"[A-Za-z0-9._~:-]{1,4096}", value):
                raise ValueError()
        except (KeyError, ValueError, http.cookies.CookieError):
            raise TaskError("服务器没有返回有效会话，请重新登录。", "auth_required") from None
        self.vault.save(self.origin, value)
        self.cookie = value
        return self.fetch()

    def restore(self):
        self.cookie = self.vault.load(self.origin)

    def fetch(self):
        result, _ = self.request("/api/tasks?view=all")
        return flatten_tasks(result.get("tasks"))

    def complete(self, task_id, completed):
        task_id = positive_id(task_id)
        if completed not in (0, 1):
            raise TaskError("完成状态必须为 0 或 1。")
        self.request("/api/tasks/" + task_id, "PUT", {"is_completed": completed})
        rows = self.fetch()
        if not any(row[0] == task_id and row[5] == str(completed) for row in rows):
            raise TaskError("未能确认任务状态已更新，请刷新后检查。")
        return rows


def safe_cell(value):
    return re.sub(r"[\x00-\x1f\x7f\u2028\u2029]+", " ", "" if value is None else str(value)).strip()


def positive_id(value):
    text = str(value)
    if not re.fullmatch(r"[1-9][0-9]{0,17}", text):
        raise TaskError("任务编号无效。")
    return text


def flatten_tasks(tasks):
    if not isinstance(tasks, list):
        raise TaskError("服务器返回的任务列表无效。")
    result, seen = [], set()

    def append(task, parent="", list_name="", depth=0):
        if not isinstance(task, dict) or depth > 8:
            raise TaskError("服务器返回的任务格式无效。")
        task_id = positive_id(task.get("id"))
        if task_id in seen:
            raise TaskError("服务器返回了重复任务编号。")
        seen.add(task_id)
        actual_parent = task.get("parent_id")
        parent_id = positive_id(actual_parent) if actual_parent is not None else parent
        name = task.get("list_name") or list_name
        completed = task.get("is_completed", 0)
        if completed not in (0, 1, "0", "1"):
            raise TaskError("服务器返回的完成状态无效。")
        result.append([task_id, parent_id, safe_cell(task.get("title")), safe_cell(task.get("due_date")), safe_cell(task.get("due_time")), "1" if completed in (1, "1") else "0", safe_cell(name)])
        children = task.get("subtasks", [])
        if not isinstance(children, list):
            raise TaskError("服务器返回的子任务格式无效。")
        for child in children:
            append(child, task_id, name, depth + 1)

    for task in tasks:
        append(task)
    return result


def write_protocol(path, status, rows=(), message=""):
    lines = ["status\t" + status + "\t" + safe_cell(message)]
    for row in rows:
        lines.append("task\t" + "\t".join(safe_cell(value) for value in row))
    atomic_write(path, ("\n".join(lines) + "\n").encode("utf-8-sig"))


def main(argv=None, *, root=None, vault=None, opener=None, stdin=None):
    parser = argparse.ArgumentParser(description="2号面板任务同步")
    parser.add_argument("--output")
    parser.add_argument("--expected-origin")
    subs = parser.add_subparsers(dest="command", required=True)
    for command in ("fetch", "login", "complete"):
        sub = subs.add_parser(command)
        sub.add_argument("--output", default=argparse.SUPPRESS)
        sub.add_argument("--expected-origin", default=argparse.SUPPRESS)
        if command == "complete":
            sub.add_argument("--id", required=True)
            sub.add_argument("--completed", type=int, choices=(0, 1), required=True)
    args = parser.parse_args(argv)
    if not args.output or not Path(args.output).is_absolute():
        parser.error("--output 必须为绝对路径")
    status, rows, message = "ok", [], ""
    try:
        root = Path(root) if root is not None else Path(os.environ["LOCALAPPDATA"]) / "AutoHotkeyPanel"
        origin = configured_origin(root)
        if args.expected_origin and origin_for(args.expected_origin) != origin:
            raise TaskError("待办网址在同步期间已变化，请重新同步。")
        client = TaskClient(origin, vault or DpapiVault(root / "task-session.dat"), opener)
        if args.command == "login":
            if stdin is None and hasattr(sys.stdin, "reconfigure"):
                sys.stdin.reconfigure(encoding="utf-8")
            password = (stdin or sys.stdin).readline(4098).rstrip("\r\n")
            rows = client.login(password)
        else:
            client.restore()
            rows = client.fetch() if args.command == "fetch" else client.complete(args.id, args.completed)
    except TaskError as error:
        status, message = error.status, str(error)
    except Exception:
        # 不输出异常原文：底层异常有可能包含地址、请求体或会话信息。
        status, message = "error", "同步未完成，请检查配置或重新登录。"
    try:
        write_protocol(args.output, status, rows, message)
    except OSError:
        status, rows = "error", []
    if sys.stdout is not None:
        print(json.dumps({"status": status, "count": len(rows)}, ensure_ascii=True))
    return 0 if status == "ok" else 2 if status == "auth_required" else 1


if __name__ == "__main__":
    raise SystemExit(main())
