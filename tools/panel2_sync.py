"""2号面板 WebDAV 双向同步。远端单快照以 ETag 条件写提交，凭据仅本机 DPAPI 保存。"""
import argparse
import base64
import contextlib
import ctypes
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import socket
import ssl
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET

FILES = ("panel2-shortcuts.tsv", "panel2-prompts.tsv", "panel2-services.ini")
MAX_BYTES = 16 * 1024 * 1024
CONFIG = "panel2-webdav.json"
STATE = "panel2-sync-state.json"


class SyncError(Exception):
    pass


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def atomic_write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def json_write(path, data):
    atomic_write(path, json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"))


def json_read(path, default=None):
    if not Path(path).exists():
        return {} if default is None else default
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        raise SyncError("本机配置或同步记录无法读取，请保留文件后检查。") from None


def protect(text, decrypt=False):
    if os.name != "nt":
        raise SyncError("密码加密仅支持 Windows DPAPI。")
    class Blob(ctypes.Structure):
        _fields_ = [("size", ctypes.c_ulong), ("data", ctypes.POINTER(ctypes.c_char))]
    raw = base64.b64decode(text, validate=True) if decrypt else text.encode("utf-8")
    buf = ctypes.create_string_buffer(raw)
    src, dst = Blob(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), Blob()
    fn = ctypes.windll.crypt32.CryptUnprotectData if decrypt else ctypes.windll.crypt32.CryptProtectData
    if not fn(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(dst)):
        raise SyncError("无法读取本机保存的密码，请在这台设备重新填写。")
    try:
        result = ctypes.string_at(dst.data, dst.size)
        return result.decode("utf-8") if decrypt else base64.b64encode(result).decode("ascii")
    finally:
        ctypes.windll.kernel32.LocalFree(dst.data)


def normalize_url(url, allow_http=False):
    try:
        parts = urllib.parse.urlsplit(str(url).strip())
        _ = parts.port
    except ValueError:
        raise SyncError("WebDAV 地址格式无效。") from None
    if not parts.hostname or parts.username is not None or parts.password is not None or parts.query or parts.fragment:
        raise SyncError("请填写不含账号、密码、查询参数或片段的 WebDAV 文件夹地址。")
    local = parts.hostname.lower() in ("localhost", "127.0.0.1", "::1")
    if parts.scheme != "https" and not (parts.scheme == "http" and (allow_http or local)):
        raise SyncError("请使用 HTTPS；确需明文 HTTP 时请勾选允许 HTTP。")
    path = urllib.parse.quote(urllib.parse.unquote(parts.path), safe="/")
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, path.rstrip("/") + "/", "", ""))


def load_config(root):
    data = json_read(root / CONFIG)
    if not data.get("url"):
        raise SyncError("请先填写并保存 WebDAV 地址、账号和密码。")
    data["url"] = normalize_url(data["url"], data.get("allow_http", False))
    return data


def save_config(root, values):
    old = json_read(root / CONFIG)
    url = normalize_url(values.get("url", ""), values.get("allow_http", False))
    username = str(values.get("username", "")).strip()
    password = str(values.get("password", ""))
    if not username:
        raise SyncError("请填写 WebDAV 账号。")
    encrypted = protect(password) if password else old.get("password_dpapi", "")
    if not encrypted:
        raise SyncError("首次配置请填写 WebDAV 密码或应用专用密码。")
    json_write(root / CONFIG, dict(url=url, username=username, password_dpapi=encrypted,
                                   allow_http=bool(values.get("allow_http", False))))
    return dict(ok=True, message="WebDAV 设置已保存，密码已在本机加密。")


def status(root):
    cfg = json_read(root / CONFIG)
    state = json_read(root / STATE)
    same_identity = state.get("url") == cfg.get("url") and state.get("username") == cfg.get("username")
    return dict(ok=True, configured=bool(cfg.get("url") and cfg.get("password_dpapi")),
                url=cfg.get("url", ""), username=cfg.get("username", ""),
                has_password=bool(cfg.get("password_dpapi")), allow_http=cfg.get("allow_http", False),
                last_sync=state.get("last_sync", "") if same_identity else "", message="设置仅保存在本机。")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise SyncError("WebDAV 返回重定向，请填写最终文件夹地址后重试。")


class WebDAV:
    def __init__(self, config):
        self.base = normalize_url(config["url"], config.get("allow_http", False)) + "panel2-sync/"
        secret = config["username"] + ":" + protect(config["password_dpapi"], decrypt=True)
        self.auth = "Basic " + base64.b64encode(secret.encode("utf-8")).decode("ascii")
        self.opener = urllib.request.build_opener(NoRedirect())

    def request(self, method, suffix="", data=None, headers=None, allowed=()):
        req = urllib.request.Request(self.base + suffix, data=data, method=method,
                                     headers={"Authorization": self.auth, "User-Agent": "Panel2Sync/1",
                                              "Cache-Control": "no-cache",
                                              **(headers or {})})
        try:
            with self.opener.open(req, timeout=25) as response:
                body = response.read(MAX_BYTES + 1)
                if len(body) > MAX_BYTES:
                    raise SyncError("云端同步数据过大，已停止同步。")
                return response.status, body, response.headers
        except urllib.error.HTTPError as exc:
            code, error_headers = exc.code, exc.headers
            exc.close()
            if code in allowed:
                return code, b"", error_headers
            if code in (409, 412):
                raise SyncError("云端内容刚被其他设备修改，请再次同步；本机文件尚未替换。") from None
            if code in (401, 403):
                raise SyncError("WebDAV 认证失败或没有访问权限，请检查账号、密码和文件夹权限。") from None
            raise SyncError(f"WebDAV 请求失败（HTTP {code}），请检查地址与服务状态。") from None
        except (urllib.error.URLError, TimeoutError, OSError, ssl.SSLError):
            raise SyncError("无法连接 WebDAV，请检查网络、地址、证书或代理设置。") from None

    def ensure_collection(self):
        self.request("MKCOL", allowed=(405,))

    @staticmethod
    def strong_tag(tag):
        return (isinstance(tag, str) and len(tag) > 2 and tag[0] == tag[-1] == '"'
                and all(ord(c) >= 33 and c != '"' and ord(c) != 127 for c in tag[1:-1]))

    def property_tag(self, suffix):
        query = b'<d:propfind xmlns:d="DAV:"><d:prop><d:getetag/></d:prop></d:propfind>'
        code, raw, _ = self.request("PROPFIND", suffix, query,
                                    {"Depth": "0", "Content-Type": "application/xml"},
                                    allowed=(404, 405, 501))
        try:
            if code != 207 or b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
                raise ValueError()
            target = urllib.parse.urlsplit(self.base + suffix)
            tags = []
            for response in ET.fromstring(raw).findall("{DAV:}response"):
                href = response.findtext("{DAV:}href", "")
                actual = urllib.parse.urlsplit(urllib.parse.urljoin(self.base + suffix, href))
                if (actual.scheme, actual.netloc, urllib.parse.unquote(actual.path), actual.query) != (
                        target.scheme, target.netloc, urllib.parse.unquote(target.path), target.query):
                    continue
                for propstat in response.findall("{DAV:}propstat"):
                    status = propstat.findtext("{DAV:}status", "").split()
                    if len(status) >= 2 and status[1] == "200":
                        tags.extend(node.text for node in propstat.findall("{DAV:}prop/{DAV:}getetag"))
            if len(tags) == 1 and self.strong_tag(tags[0]):
                return tags[0]
        except (ET.ParseError, ValueError):
            pass
        raise SyncError("无法取得 WebDAV 文件的有效版本标识，已停止同步并保留本机资料。")

    def read_resource(self, suffix):
        code, raw, headers = self.request("GET", suffix, allowed=(404,))
        if code == 404:
            return code, raw, None
        tag = headers.get("ETag")
        if self.strong_tag(tag):
            return code, raw, tag
        # 压缩代理可能把 GET ETag 改成弱标签。DAV 属性保留源版本；
        # 必须重新读取正文并核对前后标签，不能给旧正文配上随后读取的新标签。
        for _ in range(3):
            before = self.property_tag(suffix)
            code, raw, _ = self.request("GET", suffix, allowed=(404,))
            if code == 404:
                continue
            after = self.property_tag(suffix)
            if before == after:
                return code, raw, after
        raise SyncError("云端内容在读取期间发生变化，请稍后再次同步；本机资料已保留。")

    def read(self):
        code, raw, tag = self.read_resource("state.json")
        if code == 404:
            return dict(version=1, files={}, conflicts={}), None
        try:
            snapshot = json.loads(raw.decode("utf-8-sig"))
            validate_snapshot(snapshot)
        except (ValueError, TypeError, KeyError):
            raise SyncError("云端同步数据格式不正确，已停止同步。") from None
        return snapshot, tag

    def write(self, snapshot, tag):
        raw = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(raw) > MAX_BYTES:
            raise SyncError("同步数据与冲突副本总量过大，已停止同步。")
        condition = {"If-Match": tag} if tag else {"If-None-Match": "*"}
        self.request("PUT", "state.json", raw, {"Content-Type": "application/json", **condition})

    def check_conditional_writes(self):
        # 部分网盘虽返回 ETag 却忽略 If-Match。先用独立探针验证，绝不拿正式数据冒险。
        probe = "probe-" + uuid.uuid4().hex + ".txt"
        created = False
        try:
            self.request("PUT", probe, b"panel2-sync-test", {"If-None-Match": "*"})
            created = True
            _, data, tag = self.read_resource(probe)
            if data != b"panel2-sync-test" or not tag:
                raise SyncError("WebDAV 读写校验失败，无法安全同步。")
            code, _, _ = self.request("PUT", probe, b"rejected",
                                      {"If-Match": '"panel2-invalid-' + uuid.uuid4().hex + '"'}, allowed=(412,))
            if code != 412:
                raise SyncError("此 WebDAV 不支持 If-Match 条件写，无法安全处理多设备并发。")
            self.request("PUT", probe, b"panel2-sync-updated", {"If-Match": tag})
            _, data, updated_tag = self.read_resource(probe)
            if data != b"panel2-sync-updated" or not updated_tag or updated_tag == tag:
                raise SyncError("WebDAV 版本更新校验失败，已停止同步。")
            code, _, _ = self.request("PUT", probe, b"rejected", {"If-Match": tag}, allowed=(412,))
            if code != 412:
                raise SyncError("WebDAV 未拒绝过期版本写入，已停止同步。")
            code, _, _ = self.request("PUT", probe, b"rejected", {"If-None-Match": "*"}, allowed=(412,))
            if code != 412:
                raise SyncError("此 WebDAV 不支持 If-None-Match 条件写，无法安全初始化同步。")
        finally:
            if created:
                self.request("DELETE", probe, allowed=(404,))


def decode_blob(value):
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("blob")
    return base64.b64decode(value, validate=True)


def encode_blob(value):
    return None if value is None else base64.b64encode(value).decode("ascii")


def validate_snapshot(data):
    if not isinstance(data, dict) or data.get("version") != 1:
        raise ValueError("version")
    if not isinstance(data.get("files"), dict) or not isinstance(data.get("conflicts"), dict):
        raise ValueError("files")
    if any(name not in FILES for name in data["files"]):
        raise ValueError("filename")
    for value in data["files"].values():
        decode_blob(value)
    for key, value in data["conflicts"].items():
        if not isinstance(key, str) or len(key) != 32 or any(c not in "0123456789abcdef" for c in key):
            raise ValueError("conflict id")
        if value["name"] not in FILES:
            raise ValueError("filename")
        decode_blob(value["content"])


def digest(value):
    return None if value is None else hashlib.sha256(value).hexdigest()


def local_files(root):
    result = {}
    for name in FILES:
        path = root / name
        if path.is_symlink():
            raise SyncError("同步文件不能是符号链接。")
        value = path.read_bytes() if path.exists() else None
        if value is not None and len(value) > MAX_BYTES // 2:
            raise SyncError("本机同步文件过大，已停止同步。")
        result[name] = value
    return result


def reconcile(local, baseline, snapshot):
    remote = {name: decode_blob(snapshot["files"].get(name)) for name in FILES}
    merged, conflicts, actions = {}, dict(snapshot["conflicts"]), []
    new_conflicts = []
    for name in FILES:
        left, right = local[name], remote[name]
        base = baseline.get(name)
        if left == right:
            chosen = left
        elif digest(left) == base:
            chosen = right
            actions.append("下载：" + name if right is not None else "云端删除：" + name)
        elif digest(right) == base:
            chosen = left
            actions.append("上传：" + name if left is not None else "本机删除：" + name)
        else:
            # 双方均变动：现存内容优先，双方都有内容则云端作主版，本机版本永久保留。
            chosen = right if right is not None else left
            key = uuid.uuid4().hex
            other = left if right is not None else None
            conflicts[key] = dict(name=name, content=encode_blob(other), created=now(),
                                  device=socket.gethostname(), note="双方同时修改" if other is not None else "删除与修改冲突，保留修改版")
            new_conflicts.append(name)
            actions.append("保留冲突副本：" + name)
        merged[name] = chosen
    return dict(version=1, updated=now(), files={n: encode_blob(v) for n, v in merged.items()},
                conflicts=conflicts), merged, actions, new_conflicts


@contextlib.contextmanager
def local_lock(root):
    root.mkdir(parents=True, exist_ok=True)
    stream = (root / "panel2-sync.lock").open("a+b")
    try:
        stream.seek(0)
        if os.name == "nt":
            import msvcrt
            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                raise SyncError("本机已有同步正在进行，请稍后重试。") from None
        else:
            import fcntl
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise SyncError("本机已有同步正在进行，请稍后重试。") from None
        yield
    finally:
        stream.close()


@contextlib.contextmanager
def config_lock(root, timeout=5):
    """与 AHK 编辑器共用的短期文件锁；不在网络请求期间占用。"""
    root.mkdir(parents=True, exist_ok=True)
    path = root / "panel2-config.lock"
    deadline = time.monotonic() + timeout
    if os.name == "nt":
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateFileW.argtypes = (ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32,
                                      ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p)
        kernel.CreateFileW.restype = ctypes.c_void_p
        kernel.CloseHandle.argtypes = (ctypes.c_void_p,)
        kernel.CloseHandle.restype = ctypes.c_int
        invalid = ctypes.c_void_p(-1).value
        while True:
            handle = kernel.CreateFileW(str(path), 0xC0000000, 0, None, 4, 128, None)
            if handle != invalid:
                break
            code = ctypes.get_last_error()
            if code not in (32, 33):
                raise SyncError("无法锁定面板配置文件，请检查本机文件权限。")
            if time.monotonic() >= deadline:
                raise SyncError("面板资料正在保存，等待配置锁超时，请稍后再次同步。")
            time.sleep(0.05)
        try:
            yield
        finally:
            kernel.CloseHandle(handle)
    else:
        import fcntl
        with path.open("a+b") as stream:
            while True:
                try:
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise SyncError("面板资料正在保存，等待配置锁超时，请稍后再次同步。") from None
                    time.sleep(0.05)
            try:
                yield
            finally:
                fcntl.flock(stream, fcntl.LOCK_UN)


def sync(root, client=None):
    with local_lock(root):
        cfg = load_config(root)
        client = client or WebDAV(cfg)
        client.ensure_collection()
        client.check_conditional_writes()
        snapshot, tag = client.read()
        validate_snapshot(snapshot)
        with config_lock(root):
            state = json_read(root / STATE)
            local = local_files(root)
        # 地址或账号改变都视为新设备；不同账号可在同一 URL 下看到完全不同的云端目录。
        # 旧版本记录没有 username 时也从保守的首次合并开始，不能猜测删除基线。
        same_identity = state.get("url") == cfg["url"] and state.get("username") == cfg["username"]
        baseline = state.get("hashes", {}) if same_identity else {}
        updated, merged, actions, conflicts = reconcile(local, baseline, snapshot)
        # 网络期间本机被用户改动时停止，避免写回旧版本。
        if local_files(root) != local:
            raise SyncError("同步期间本机内容发生变化，请再次同步。")
        client.write(updated, tag)
        with config_lock(root):
            apply_local(root, local, merged, updated, cfg)
        message = "同步完成。" if not conflicts else "同步完成，有冲突版本已保留，请检查冲突副本。"
        return dict(ok=True, message=message, actions=actions, conflicts=conflicts,
                    conflict_dir=str(root / "panel2-sync-conflicts"), last_sync=now())


def apply_local(root, local, merged, updated, cfg):
    """调用方必须持有 config_lock，检查、备份、写回和基线更新为同一临界区。"""
    # 提交期间又被改动，保留本机内容，下次按原基线处理。
    if local_files(root) != local:
        raise SyncError("云端已提交，但本机内容刚被修改；已保留本机内容，请再次同步。")
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:8]
    for name, value in merged.items():
        if local[name] == value:
            continue
        current = (root / name).read_bytes() if (root / name).exists() else None
        if current != local[name]:
            raise SyncError("本机文件刚被修改，已停止后续写回并保留备份，请再次同步。")
        if local[name] is not None:
            atomic_write(root / "panel2-sync-backups" / stamp / name, local[name])
        if value is None:
            (root / name).unlink(missing_ok=True)
        else:
            atomic_write(root / name, value)
    for key, entry in updated["conflicts"].items():
        data = decode_blob(entry["content"])
        folder = root / "panel2-sync-conflicts" / key
        if data is not None and not (folder / entry["name"]).exists():
            atomic_write(folder / entry["name"], data)
        if not (folder / "说明.json").exists():
            json_write(folder / "说明.json", {k: v for k, v in entry.items() if k != "content"})
    json_write(root / STATE, dict(url=cfg["url"], username=cfg["username"],
                                 hashes={n: digest(v) for n, v in merged.items()}, last_sync=now()))


def test_connection(root):
    client = WebDAV(load_config(root))
    client.ensure_collection()
    client.read()
    client.check_conditional_writes()
    return dict(ok=True, message="连接成功，WebDAV 读写及并发保护校验通过。")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("save", "status", "test", "sync"))
    parser.add_argument("--input")
    parser.add_argument("--report")
    parser.add_argument("--root", default=str(Path(os.environ.get("LOCALAPPDATA", Path.home())) / "AutoHotkeyPanel"))
    args = parser.parse_args(argv)
    root = Path(args.root)
    try:
        if args.action == "save":
            values = json_read(args.input) if args.input else json.load(sys.stdin)
            result = save_config(root, values)
        elif args.action == "status":
            result = status(root)
        elif args.action == "test":
            result = test_connection(root)
        else:
            result = sync(root)
    except SyncError as exc:
        result = dict(ok=False, message=str(exc))
    except Exception:
        # 不输出异常 URL、服务器响应体或输入参数，防止认证材料进入报告。
        result = dict(ok=False, message="操作未完成，请检查本机文件权限、配置和服务状态。")
    if args.report:
        json_write(args.report, result)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
