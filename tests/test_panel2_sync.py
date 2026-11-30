"""离线 WebDAV 回归：不连接真实服务，不读取真实面板配置。"""
import base64
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest import mock
from xml.sax.saxutils import escape

spec = importlib.util.spec_from_file_location("panel2_sync", Path(__file__).resolve().parents[1] / "tools" / "panel2_sync.py")
syncmod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(syncmod)


class Handler(BaseHTTPRequestHandler):
    files = {}
    auth = "Basic " + base64.b64encode("测试用户:应用密码".encode()).decode()
    reject_next_put = False
    no_etag = False
    ignore_conditions = False
    get_etag_mode = "strong"
    prop_mode = "disabled"
    prop_calls = {}
    property_mutations = 0
    mutation_generation = 0

    def log_message(self, *args):
        pass

    def response(self, status, body=b"", etag=None):
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        if etag and not Handler.no_etag:
            self.send_header("ETag", etag)
        self.end_headers()
        self.wfile.write(body)

    def authorized(self):
        if self.headers.get("Authorization") != self.auth:
            self.response(401)
            return False
        return True

    def do_MKCOL(self):
        if self.authorized():
            self.response(405)

    def do_GET(self):
        if not self.authorized():
            return
        value = self.files.get(self.path)
        if value is None:
            self.response(404)
        else:
            tag = '"' + hashlib.sha256(value).hexdigest() + '"'
            if Handler.get_etag_mode == "weak":
                tag = "W/" + tag
            elif Handler.get_etag_mode == "none":
                tag = None
            self.response(200, value, tag)

    def do_PROPFIND(self):
        query = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if not self.authorized():
            return
        if Handler.prop_mode == "disabled":
            return self.response(405)
        if self.headers.get("Depth") != "0" or b"getetag" not in query:
            return self.response(400)
        if self.path not in self.files:
            return self.response(404)
        count = Handler.prop_calls.get(self.path, 0) + 1
        Handler.prop_calls[self.path] = count
        if self.path.endswith("state.json") and count % 2 == 0 and Handler.property_mutations:
            Handler.mutation_generation += 1
            state = json.loads(self.files[self.path])
            state["test_generation"] = Handler.mutation_generation
            self.files[self.path] = json.dumps(state).encode()
            if Handler.property_mutations > 0:
                Handler.property_mutations -= 1
        tag = '"' + hashlib.sha256(self.files[self.path]).hexdigest() + '"'
        href = self.path
        status = "HTTP/1.1 200 OK"
        mode = Handler.prop_mode
        if mode == "bad_xml":
            return self.response(207, b"<broken")
        if mode == "wrong_href":
            href += ".unrelated"
        if mode == "wrong_origin":
            href = "https://unrelated.invalid" + href
        if mode == "bad_status":
            status = "HTTP/1.1 404 Not Found"
        if mode == "weak":
            tag = "W/" + tag
        if mode == "unquoted":
            tag = tag.strip('"')
        props = "<d:getetag>" + escape(tag) + "</d:getetag>"
        if mode == "missing":
            props = ""
        if mode == "duplicate":
            props += props
        body = ('<d:multistatus xmlns:d="DAV:"><d:response><d:href>' + escape(href)
                + '</d:href><d:propstat><d:prop>' + props + '</d:prop><d:status>' + status
                + '</d:status></d:propstat></d:response></d:multistatus>')
        if mode == "doctype":
            body = '<!DOCTYPE d:multistatus [<!ENTITY bad "bad">]>' + body
        self.response(207, body.encode())

    def do_PUT(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if not self.authorized():
            return
        current = self.files.get(self.path)
        tag = '"' + hashlib.sha256(current).hexdigest() + '"' if current is not None else None
        if Handler.reject_next_put and self.path.endswith("state.json"):
            Handler.reject_next_put = False
            return self.response(412)
        if not Handler.ignore_conditions and self.headers.get("If-None-Match") == "*" and current is not None:
            return self.response(412)
        if not Handler.ignore_conditions and self.headers.get("If-Match") and self.headers["If-Match"] != tag:
            return self.response(412)
        self.files[self.path] = raw
        self.response(201)

    def do_DELETE(self):
        if self.authorized():
            self.files.pop(self.path, None)
            self.response(204)


@unittest.skipUnless(os.name == "nt", "凭据测试使用 Windows DPAPI")
class WebDAVTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/webdav/"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="panel2-sync-test-")
        self.root = Path(self.temp.name) / "A"
        self.other = Path(self.temp.name) / "B"
        Handler.files = {}
        Handler.auth = "Basic " + base64.b64encode("测试用户:应用密码".encode()).decode()
        Handler.reject_next_put = Handler.no_etag = Handler.ignore_conditions = False
        Handler.get_etag_mode = "strong"
        Handler.prop_mode = "disabled"
        Handler.prop_calls = {}
        Handler.property_mutations = Handler.mutation_generation = 0
        for root in (self.root, self.other):
            syncmod.save_config(root, dict(url=self.url, username="测试用户", password="应用密码"))

    def tearDown(self):
        self.temp.cleanup()

    def write(self, root, content, name="panel2-prompts.tsv"):
        (root / name).write_text(content, encoding="utf-8-sig")

    def read(self, root, name="panel2-prompts.tsv"):
        return (root / name).read_text(encoding="utf-8-sig")

    def test_password_encrypted_and_connection_probe(self):
        config = (self.root / syncmod.CONFIG).read_text(encoding="utf-8")
        self.assertNotIn("应用密码", config)
        self.assertNotIn("password_dpapi", json.dumps(syncmod.status(self.root)))
        old = syncmod.json_read(self.root / syncmod.CONFIG)["password_dpapi"]
        syncmod.save_config(self.root, dict(url=self.url, username="测试用户", password=""))
        self.assertEqual(old, syncmod.json_read(self.root / syncmod.CONFIG)["password_dpapi"])
        self.assertTrue(syncmod.test_connection(self.root)["ok"])
        self.assertFalse(Handler.files)

    def test_two_devices_upload_download_and_allowlist(self):
        self.write(self.root, "多行提示词\n第二行\t正文")
        self.write(self.root, "禁止上传", "panel2-hotkeys.ini")
        self.write(self.root, "private-key", "secret.txt")
        syncmod.sync(self.root)
        syncmod.sync(self.other)
        self.assertEqual(self.read(self.root), self.read(self.other))
        self.assertFalse((self.other / "secret.txt").exists())
        remote = next(iter(Handler.files.values())).decode()
        self.assertNotIn("password_dpapi", remote)
        self.assertNotIn("panel2-hotkeys.ini", remote)
        self.write(self.other, "B修改")
        syncmod.sync(self.other)
        syncmod.sync(self.root)
        self.assertEqual(self.read(self.root), "B修改")
        self.assertTrue(list((self.root / "panel2-sync-backups").rglob("panel2-prompts.tsv")))

    def test_simultaneous_changes_preserve_both_versions(self):
        self.write(self.root, "初始")
        syncmod.sync(self.root)
        syncmod.sync(self.other)
        self.write(self.root, "A修改")
        self.write(self.other, "B修改")
        syncmod.sync(self.root)
        report = syncmod.sync(self.other)
        self.assertTrue(report["conflicts"])
        self.assertEqual(self.read(self.other), "A修改")
        conflicts = list((self.other / "panel2-sync-conflicts").rglob("panel2-prompts.tsv"))
        self.assertEqual(conflicts[0].read_text(encoding="utf-8-sig"), "B修改")
        syncmod.sync(self.root)
        self.assertTrue(list((self.root / "panel2-sync-conflicts").rglob("panel2-prompts.tsv")))
        self.assertFalse(syncmod.sync(self.other)["conflicts"])

    def test_delete_propagates_with_backup(self):
        self.write(self.root, "删除前")
        syncmod.sync(self.root)
        syncmod.sync(self.other)
        (self.root / "panel2-prompts.tsv").unlink()
        syncmod.sync(self.root)
        syncmod.sync(self.other)
        self.assertFalse((self.other / "panel2-prompts.tsv").exists())
        backup = next((self.other / "panel2-sync-backups").rglob("panel2-prompts.tsv"))
        self.assertEqual(backup.read_text(encoding="utf-8-sig"), "删除前")

    def test_delete_edit_conflict_keeps_edit(self):
        self.write(self.root, "初始")
        syncmod.sync(self.root)
        syncmod.sync(self.other)
        (self.root / "panel2-prompts.tsv").unlink()
        self.write(self.other, "不能丢")
        syncmod.sync(self.root)
        result = syncmod.sync(self.other)
        self.assertTrue(result["conflicts"])
        self.assertEqual(self.read(self.other), "不能丢")
        syncmod.sync(self.root)
        self.assertEqual(self.read(self.root), "不能丢")

    def test_initial_existing_versions_keep_conflict(self):
        self.write(self.root, "已有A")
        self.write(self.other, "已有B")
        syncmod.sync(self.root)
        self.assertTrue(syncmod.sync(self.other)["conflicts"])
        self.assertEqual(self.read(self.other), "已有A")

    def test_same_url_different_username_starts_fresh_merge(self):
        self.write(self.root, "旧账号基线")
        syncmod.sync(self.root)
        self.write(self.root, "本机后来编辑")
        # 第二账号的云端内容恰好等于第一账号的旧基线，仍不能沿用第一账号的覆盖判断。
        syncmod.save_config(self.root, dict(url=self.url, username="第二账号", password="应用密码"))
        Handler.auth = "Basic " + base64.b64encode("第二账号:应用密码".encode()).decode()
        self.assertEqual(syncmod.status(self.root)["last_sync"], "")
        result = syncmod.sync(self.root)
        self.assertTrue(result["conflicts"])
        self.assertEqual(self.read(self.root), "旧账号基线")
        kept = next((self.root / "panel2-sync-conflicts").rglob("panel2-prompts.tsv"))
        self.assertEqual(kept.read_text(encoding="utf-8-sig"), "本机后来编辑")
        self.assertEqual(syncmod.json_read(self.root / syncmod.STATE)["username"], "第二账号")

    def test_same_url_new_username_does_not_propagate_old_account_delete(self):
        self.write(self.root, "另账号仍保留")
        syncmod.sync(self.root)
        (self.root / "panel2-prompts.tsv").unlink()
        syncmod.save_config(self.root, dict(url=self.url, username="第二账号", password="应用密码"))
        Handler.auth = "Basic " + base64.b64encode("第二账号:应用密码".encode()).decode()
        syncmod.sync(self.root)
        self.assertEqual(self.read(self.root), "另账号仍保留")

    def test_cas_failure_leaves_local_and_baseline(self):
        self.write(self.root, "A")
        syncmod.sync(self.root)
        syncmod.sync(self.other)
        old_state = (self.other / syncmod.STATE).read_bytes()
        self.write(self.root, "更新")
        syncmod.sync(self.root)
        Handler.reject_next_put = True
        with self.assertRaises(syncmod.SyncError):
            syncmod.sync(self.other)
        self.assertEqual(self.read(self.other), "A")
        self.assertEqual((self.other / syncmod.STATE).read_bytes(), old_state)

    def test_missing_etag_and_bad_snapshot_rejected(self):
        self.write(self.root, "A")
        syncmod.sync(self.root)
        Handler.no_etag = True
        with self.assertRaises(syncmod.SyncError):
            syncmod.sync(self.other)
        Handler.no_etag = False
        key = next(iter(Handler.files))
        Handler.files[key] = b'{"version":1,"files":{"../secret":"YQ=="},"conflicts":{}}'
        with self.assertRaises(syncmod.SyncError):
            syncmod.sync(self.other)

    def test_weak_get_etag_with_strong_dav_property_syncs(self):
        Handler.get_etag_mode = "weak"
        Handler.prop_mode = "valid"
        self.write(self.root, "弱GET标签兼容")
        self.assertTrue(syncmod.test_connection(self.root)["ok"])
        syncmod.sync(self.root)
        syncmod.sync(self.other)
        self.assertEqual(self.read(self.other), "弱GET标签兼容")
        self.assertTrue(any(path.endswith("state.json") for path in Handler.prop_calls))

    def test_missing_get_etag_with_strong_dav_property_syncs(self):
        Handler.get_etag_mode = "none"
        Handler.prop_mode = "valid"
        self.write(self.root, "无GET标签兼容")
        syncmod.sync(self.root)
        syncmod.sync(self.other)
        self.write(self.other, "第二设备修改")
        syncmod.sync(self.other)
        syncmod.sync(self.root)
        self.assertEqual(self.read(self.root), "第二设备修改")

    def test_dav_property_change_retries_consistent_body(self):
        self.write(self.root, "远端原始")
        syncmod.sync(self.root)
        Handler.get_etag_mode = "weak"
        Handler.prop_mode = "valid"
        Handler.property_mutations = 1
        client = syncmod.WebDAV(syncmod.load_config(self.root))
        snapshot, tag = client.read()
        self.assertEqual(snapshot["test_generation"], 1)
        state_path = next(path for path in Handler.files if path.endswith("state.json"))
        self.assertEqual(Handler.prop_calls[state_path], 4)
        self.assertEqual(tag, '"' + hashlib.sha256(Handler.files[state_path]).hexdigest() + '"')

    def test_dav_property_change_exhaustion_keeps_local_and_baseline(self):
        self.write(self.root, "稳定本机")
        syncmod.sync(self.root)
        syncmod.sync(self.other)
        before = (self.other / syncmod.STATE).read_bytes()
        Handler.get_etag_mode = "none"
        Handler.prop_mode = "valid"
        Handler.property_mutations = -1
        with self.assertRaises(syncmod.SyncError) as caught:
            syncmod.sync(self.other)
        self.assertIn("读取期间发生变化", str(caught.exception))
        self.assertEqual(self.read(self.other), "稳定本机")
        self.assertEqual((self.other / syncmod.STATE).read_bytes(), before)
        state_path = next(path for path in Handler.files if path.endswith("state.json"))
        self.assertEqual(Handler.prop_calls[state_path], 6)

    def test_invalid_dav_properties_rejected(self):
        self.write(self.root, "稳定数据")
        syncmod.sync(self.root)
        Handler.get_etag_mode = "none"
        for mode in ("wrong_href", "wrong_origin", "bad_status", "bad_xml",
                     "weak", "unquoted", "missing", "duplicate", "doctype"):
            with self.subTest(mode=mode):
                Handler.prop_mode = mode
                client = syncmod.WebDAV(syncmod.load_config(self.root))
                with self.assertRaises(syncmod.SyncError):
                    client.read()
    def test_auth_failure_sanitized(self):
        syncmod.save_config(self.root, dict(url=self.url, username="测试用户", password="wrong-secret"))
        with self.assertRaises(syncmod.SyncError) as caught:
            syncmod.sync(self.root)
        self.assertNotIn("wrong-secret", str(caught.exception))
        self.assertNotIn(self.url, str(caught.exception))

    def test_shared_config_lock_excludes_and_releases(self):
        with syncmod.config_lock(self.root):
            with self.assertRaises(syncmod.SyncError):
                with syncmod.config_lock(self.root, timeout=0.05):
                    self.fail("锁重复获取不应成功")
        with syncmod.config_lock(self.root, timeout=0.05):
            self.assertTrue((self.root / "panel2-config.lock").exists())

    def test_sync_holds_config_lock_only_for_local_apply(self):
        self.write(self.root, "A")
        client = syncmod.WebDAV(syncmod.load_config(self.root))
        original_write, original_apply = client.write, syncmod.apply_local
        seen = []
        def unlocked_write(snapshot, tag):
            with syncmod.config_lock(self.root, timeout=0.05):
                seen.append("network-unlocked")
            return original_write(snapshot, tag)
        def locked_apply(*args):
            with self.assertRaises(syncmod.SyncError):
                with syncmod.config_lock(self.root, timeout=0.05):
                    self.fail("写回必须持锁")
            seen.append("local-locked")
            return original_apply(*args)
        client.write = unlocked_write
        with mock.patch.object(syncmod, "apply_local", side_effect=locked_apply):
            syncmod.sync(self.root, client)
        self.assertEqual(seen, ["network-unlocked", "local-locked"])

    def test_ignored_conditional_writes_rejected(self):
        self.write(self.root, "A")
        Handler.ignore_conditions = True
        with self.assertRaises(syncmod.SyncError):
            syncmod.sync(self.root)
        self.assertFalse(any(key.endswith("state.json") for key in Handler.files))
        self.assertEqual(self.read(self.root), "A")

    def test_edit_during_remote_commit_not_overwritten(self):
        self.write(self.root, "原始")
        syncmod.sync(self.root)
        syncmod.sync(self.other)
        old_state = (self.other / syncmod.STATE).read_bytes()
        self.write(self.root, "云端新版")
        syncmod.sync(self.root)
        client = syncmod.WebDAV(syncmod.load_config(self.other))
        original_write = client.write
        def write_and_edit(snapshot, tag):
            original_write(snapshot, tag)
            self.write(self.other, "同步时刚编辑")
        client.write = write_and_edit
        with self.assertRaises(syncmod.SyncError):
            syncmod.sync(self.other, client)
        self.assertEqual(self.read(self.other), "同步时刚编辑")
        self.assertEqual((self.other / syncmod.STATE).read_bytes(), old_state)
        self.assertTrue(syncmod.sync(self.other)["conflicts"])
        kept = next((self.other / "panel2-sync-conflicts").rglob("panel2-prompts.tsv"))
        self.assertEqual(kept.read_text(encoding="utf-8-sig"), "同步时刚编辑")

    def test_edit_before_remote_commit_aborts(self):
        self.write(self.root, "初始")
        original = syncmod.reconcile
        def reconcile_and_edit(*args):
            result = original(*args)
            self.write(self.root, "新编辑")
            return result
        with mock.patch.object(syncmod, "reconcile", side_effect=reconcile_and_edit):
            with self.assertRaises(syncmod.SyncError):
                syncmod.sync(self.root)
        self.assertFalse(any(key.endswith("state.json") for key in Handler.files))
        self.assertEqual(self.read(self.root), "新编辑")


class ValidationTests(unittest.TestCase):
    def test_url_validation(self):
        for url in ("https://u:p@example.com/dav", "https://example.com/dav?q=secret",
                    "https://example.com/dav#fragment", "http://example.com/dav", "file:///tmp/a"):
            with self.assertRaises(syncmod.SyncError):
                syncmod.normalize_url(url)
        self.assertEqual(syncmod.normalize_url("https://example.com/我的文件"),
                         "https://example.com/%E6%88%91%E7%9A%84%E6%96%87%E4%BB%B6/")
        self.assertEqual(syncmod.normalize_url("http://example.com/dav", True), "http://example.com/dav/")


if __name__ == "__main__":
    unittest.main(verbosity=2)
