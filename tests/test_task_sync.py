"""任务桥接离线测试：假会话库与模拟 HTTP，不访问真实网站。"""
import contextlib
from email.message import Message
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock
import urllib.error
import urllib.request

SPEC = importlib.util.spec_from_file_location("task_sync", Path(__file__).resolve().parents[1] / "tools" / "task_sync.py")
sync = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sync)

ORIGIN = "https://tasks.example.test"
TOKEN = "1795600000:0123456789abcdef:0123456789abcdef0123456789abcdef"


class FakeVault:
    def __init__(self, origin=ORIGIN, cookie=TOKEN):
        self.origin, self.cookie = origin, cookie
        self.saved = None

    def load(self, origin):
        return self.cookie if origin == self.origin else None

    def save(self, origin, cookie):
        self.origin, self.cookie = origin, cookie
        self.saved = (origin, cookie)


class Response:
    def __init__(self, data, *, url=ORIGIN + "/api/tasks", cookie=None, raw=None):
        self.raw = json.dumps(data).encode() if raw is None else raw
        self.url = url
        self.headers = Message()
        if cookie is not None:
            self.headers.add_header("Set-Cookie", sync.COOKIE_NAME + "=" + cookie + "; HttpOnly; Path=/")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def geturl(self):
        return self.url

    def read(self, limit):
        return self.raw[:limit]


class Opener:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []

    def open(self, request, timeout):
        self.requests.append(request)
        if timeout != sync.TIMEOUT:
            raise AssertionError("缺少请求超时")
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def task(task_id=1, completed=0, **kwargs):
    return {"id": task_id, "parent_id": None, "title": "任务", "due_date": "2026-11-25", "due_time": "09:30", "is_completed": completed, "list_name": "工作", **kwargs}


class TaskSyncTests(unittest.TestCase):
    def test_origin_normalizes_and_drops_view_path(self):
        self.assertEqual(sync.origin_for("https://Tasks.Example.Test:443/view?tab=all#calendar"), ORIGIN)
        self.assertEqual(sync.origin_for("http://127.0.0.1:8123/"), "http://127.0.0.1:8123")
        self.assertEqual(sync.origin_for("http://[::1]:8123/"), "http://[::1]:8123")

    def test_ahk_utf16_ini_and_utf8_bom_configurations(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for encoding in ("utf-16", "utf-8-sig", "utf-8"):
                (root / "panel2-services.ini").write_text("[tasks]\nurl=" + ORIGIN + "/\n", encoding=encoding)
                self.assertEqual(sync.configured_origin(root), ORIGIN)

    def test_reject_insecure_or_credential_urls(self):
        for url in ("http://example.test/", "file:///tmp/tasks", "https://user:pass@example.test/", "https://example.test/a\nb", "https://example.test:99999/", "https://example.test\\@evil.test"):
            with self.subTest(url=url), self.assertRaises(sync.TaskError):
                sync.origin_for(url)

    def test_flatten_keeps_completed_and_subtasks(self):
        data = [task(1, 1, title="父\t任务\n第二行", subtasks=[task(2, 0, parent_id=1, title="子任务", list_name="")]), task(3, 0)]
        rows = sync.flatten_tasks(data)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0], ["1", "", "父 任务 第二行", "2026-11-25", "09:30", "1", "工作"])
        self.assertEqual(rows[1][1], "1")
        self.assertEqual(rows[1][-1], "工作")

    def test_reject_invalid_and_duplicate_tasks(self):
        for data in (None, [task(0)], [task(1), task(1)], [task(1, 9)], [task(subtasks={})]):
            with self.subTest(data=data), self.assertRaises(sync.TaskError):
                sync.flatten_tasks(data)

    def test_fetch_cookie_and_all_view(self):
        opener = Opener(Response({"tasks": [task()]}))
        client = sync.TaskClient(ORIGIN, FakeVault(), opener)
        client.restore()
        self.assertEqual(len(client.fetch()), 1)
        request = opener.requests[0]
        self.assertEqual(request.full_url, ORIGIN + "/api/tasks?view=all")
        self.assertEqual(request.get_header("Cookie"), sync.COOKIE_NAME + "=" + TOKEN)

    def test_origin_change_does_not_send_saved_cookie(self):
        opener = Opener()
        client = sync.TaskClient("https://different.example.test", FakeVault(), opener)
        client.restore()
        with self.assertRaises(sync.TaskError) as caught:
            client.fetch()
        self.assertEqual(caught.exception.status, "auth_required")
        self.assertEqual(opener.requests, [])

    def test_login_sends_password_only_in_body_and_saves_cookie(self):
        opener = Opener(Response({"success": True}, cookie=TOKEN), Response({"tasks": [task()]}))
        vault = FakeVault(cookie=None)
        client = sync.TaskClient(ORIGIN, vault, opener)
        rows = client.login("假密码只供离线测试")
        self.assertEqual(len(rows), 1)
        self.assertEqual(opener.requests[0].method, "POST")
        self.assertEqual(opener.requests[0].full_url, ORIGIN + "/api/auth/login")
        self.assertIsNone(opener.requests[0].get_header("Cookie"))
        self.assertEqual(json.loads(opener.requests[0].data), {"password": "假密码只供离线测试"})
        self.assertEqual(vault.saved, (ORIGIN, TOKEN))

    def test_login_missing_cookie_does_not_save(self):
        vault = FakeVault(cookie=None)
        client = sync.TaskClient(ORIGIN, vault, Opener(Response({"success": True})))
        with self.assertRaises(sync.TaskError):
            client.login("fake-password")
        self.assertIsNone(vault.saved)

    def test_complete_put_and_verified_get(self):
        opener = Opener(Response({"task": task(2, 1)}), Response({"tasks": [task(1, subtasks=[task(2, 1, parent_id=1)])]}))
        client = sync.TaskClient(ORIGIN, FakeVault(), opener)
        client.restore()
        self.assertEqual(len(client.complete(2, 1)), 2)
        self.assertEqual(opener.requests[0].full_url, ORIGIN + "/api/tasks/2")
        self.assertEqual(opener.requests[0].method, "PUT")
        self.assertEqual(json.loads(opener.requests[0].data), {"is_completed": 1})
        self.assertEqual(opener.requests[1].method, "GET")

    def test_complete_can_restore_uncompleted(self):
        opener = Opener(Response({}), Response({"tasks": [task(1, 0)]}))
        client = sync.TaskClient(ORIGIN, FakeVault(), opener)
        client.restore()
        self.assertEqual(client.complete(1, 0)[0][5], "0")

    def test_complete_reports_unconfirmed_state(self):
        opener = Opener(Response({}), Response({"tasks": [task(1, 0)]}))
        client = sync.TaskClient(ORIGIN, FakeVault(), opener)
        client.restore()
        with self.assertRaises(sync.TaskError):
            client.complete(1, 1)

    def test_auth_errors_are_redacted(self):
        for code, expected in ((401, "auth_required"), (403, "auth_required"), (500, "error")):
            opener = Opener(urllib.error.HTTPError(ORIGIN, code, TOKEN, {}, None))
            client = sync.TaskClient(ORIGIN, FakeVault(), opener)
            client.restore()
            with self.assertRaises(sync.TaskError) as caught:
                client.fetch()
            self.assertEqual(caught.exception.status, expected)
            self.assertNotIn(TOKEN, str(caught.exception))

    def test_transport_exception_does_not_expose_cookie_or_response(self):
        client = sync.TaskClient(ORIGIN, FakeVault(), Opener(urllib.error.URLError(TOKEN)))
        client.restore()
        with self.assertRaises(sync.TaskError) as caught:
            client.fetch()
        self.assertNotIn(TOKEN, str(caught.exception))

    def test_redirect_rejects_other_origin_before_follow(self):
        handler = sync.OriginRedirectHandler(ORIGIN)
        request = urllib.request.Request(ORIGIN + "/api/tasks", headers={"Cookie": TOKEN})
        with self.assertRaises(sync.TaskError):
            handler.redirect_request(request, None, 302, "", {}, "https://evil.example.test/api/tasks")
        same = handler.redirect_request(request, None, 302, "", {}, ORIGIN + "/api/tasks/")
        self.assertEqual(same.full_url, ORIGIN + "/api/tasks/")

    def test_rejects_changed_final_origin_and_oversized_response(self):
        for response in (Response({}, url="https://evil.example.test"), Response({}, raw=b" " * (sync.MAX_RESPONSE + 1))):
            client = sync.TaskClient(ORIGIN, FakeVault(), Opener(response))
            client.restore()
            with self.assertRaises(sync.TaskError):
                client.fetch()

    def test_protocol_bom_atomic_sanitized(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "output.tsv"
            sync.write_protocol(target, "ok", [["1", "", "甲\t乙\r\n丙", "", "", "0", "工作\u2028清单"]])
            raw = target.read_bytes()
            self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
            lines = raw.decode("utf-8-sig").splitlines()
            self.assertEqual(lines[0], "status\tok\t")
            self.assertEqual(len(lines[1].split("\t")), 8)
            self.assertEqual(lines[1].split("\t")[3], "甲 乙 丙")
            self.assertEqual(list(Path(directory).iterdir()), [target])

    def test_main_login_accepts_stdin_and_stdout_contains_only_summary(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "panel2-services.ini").write_text("[tasks]\nurl=" + ORIGIN, encoding="utf-8-sig")
            target = root / "result.tsv"
            opener = Opener(Response({"success": True}, cookie=TOKEN), Response({"tasks": [task(title="私人任务内容")]}))
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                code = sync.main(["--output", str(target), "login"], root=root, vault=FakeVault(cookie=None), opener=opener, stdin=io.StringIO("fake-password\n"))
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(stdout.getvalue()), {"status": "ok", "count": 1})
            self.assertNotIn(TOKEN, target.read_text(encoding="utf-8-sig"))
            self.assertNotIn("fake-password", target.read_text(encoding="utf-8-sig"))

    def test_main_no_session_writes_auth_required_without_request(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "panel2-services.ini").write_text("[tasks]\nurl=" + ORIGIN, encoding="utf-8-sig")
            target = root / "result.tsv"
            opener = Opener()
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                code = sync.main(["fetch", "--output", str(target)], root=root, vault=FakeVault(cookie=None), opener=opener)
            self.assertEqual(code, 2)
            self.assertTrue(target.read_text(encoding="utf-8-sig").startswith("status\tauth_required\t"))
            self.assertEqual(opener.requests, [])

    def test_main_pythonw_without_stdout_writes_result(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "panel2-services.ini").write_text("[tasks]\nurl=" + ORIGIN, encoding="utf-8-sig")
            target = root / "任务结果.tsv"
            with mock.patch.object(sync.sys, "stdout", None):
                code = sync.main(["fetch", "--output", str(target)], root=root, vault=FakeVault(), opener=Opener(Response({"tasks": []})))
            self.assertEqual(code, 0)
            self.assertEqual(target.read_text(encoding="utf-8-sig"), "status\tok\t\n")

    def test_expected_origin_change_blocks_complete_before_network(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "panel2-services.ini").write_text("[tasks]\nurl=https://changed.example.test/\n", encoding="utf-16")
            target = root / "result.tsv"
            opener = Opener()
            with contextlib.redirect_stdout(io.StringIO()):
                code = sync.main(["--output", str(target), "complete", "--expected-origin", ORIGIN, "--id", "1", "--completed", "1"], root=root, vault=FakeVault(origin="https://changed.example.test"), opener=opener)
            self.assertEqual(code, 1)
            self.assertEqual(opener.requests, [])
            self.assertIn("status\terror\t", target.read_text(encoding="utf-8-sig"))

    def test_expected_origin_normalizes_default_port(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "panel2-services.ini").write_text("[tasks]\nurl=" + ORIGIN, encoding="utf-8-sig")
            target = root / "result.tsv"
            opener = Opener(Response({"tasks": []}))
            with contextlib.redirect_stdout(io.StringIO()):
                code = sync.main(["--output", str(target), "--expected-origin", "https://TASKS.EXAMPLE.TEST:443", "fetch"], root=root, vault=FakeVault(), opener=opener)
            self.assertEqual(code, 0)
            self.assertEqual(len(opener.requests), 1)

    @unittest.skipUnless(os.name == "nt", "仅 Windows 验证 DPAPI")
    def test_dpapi_current_user_roundtrip_without_real_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "task-session.dat"
            vault = sync.DpapiVault(path)
            vault.save(ORIGIN, TOKEN)
            self.assertNotIn(TOKEN.encode(), path.read_bytes())
            self.assertNotIn(ORIGIN.encode(), path.read_bytes())
            self.assertEqual(vault.load(ORIGIN), TOKEN)
            self.assertIsNone(vault.load("https://other.example.test"))


if __name__ == "__main__":
    unittest.main()
