"""离线单元测试：tools/agy_daemon.py 常驻会话池、预热复用、并发锁、异常不残留、空闲回收与中止重问。"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import agy_daemon  # noqa: E402


MOCK_AGY_SCRIPT = r"""import json, os, sys, time

model = ""
args = sys.argv[1:]
for i, a in enumerate(args):
    if a == "--model" and i + 1 < len(args):
        model = args[i + 1]

if os.environ.get("MOCK_AGY_WRITE_PID"):
    Path = __import__("pathlib").Path
    Path(os.environ["MOCK_AGY_WRITE_PID"]).write_text(str(os.getpid()), encoding="utf-8")

if os.environ.get("MOCK_AGY_FAIL_INIT") == "1":
    sys.stderr.write("mock init boom\n")
    sys.stderr.flush()
    time.sleep(0.05)
    sys.exit(2)

sys.stdout.write(json.dumps({"event": "init", "session_id": f"mock-{os.getpid()}", "model": model}) + "\n")
sys.stdout.flush()

turn = 0
for raw in sys.stdin:
    line = raw.strip()
    if not line:
        continue
    msg = json.loads(line)
    content = msg.get("message", {}).get("content", "")
    if "[SLOW]" in content:
        time.sleep(15.0)
    turn += 1
    reply = {
        "pid": os.getpid(),
        "turn": turn,
        "model": model,
        "cwd": os.getcwd(),
        "gogc": os.environ.get("GOGC", ""),
        "echo": content,
    }
    out = {
        "event": "result",
        "result": {
            "status": "SUCCESS",
            "response": json.dumps(reply, ensure_ascii=False),
        },
    }
    sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
    sys.stdout.flush()
"""


class AgyDaemonTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.mock_script = self.tmp / "mock_agy.py"
        self.mock_script.write_text(MOCK_AGY_SCRIPT, encoding="utf-8")
        self.state_path = self.tmp / "agy-daemon.json"
        self._saved_env = {k: os.environ.get(k) for k in (
            "AGY_CMD_JSON", "AGY_DAEMON_STATE", "AGY_IDLE_TIMEOUT", "MOCK_AGY_FAIL_INIT", "MOCK_AGY_WRITE_PID"
        )}
        os.environ["AGY_CMD_JSON"] = json.dumps([sys.executable, "-u", str(self.mock_script), "--model", "{model}"])
        os.environ["AGY_DAEMON_STATE"] = str(self.state_path)
        os.environ.pop("AGY_IDLE_TIMEOUT", None)
        os.environ.pop("MOCK_AGY_FAIL_INIT", None)
        os.environ.pop("MOCK_AGY_WRITE_PID", None)

    def tearDown(self) -> None:
        try:
            agy_daemon.stop_daemon(state_path=self.state_path)
        finally:
            for k, old in self._saved_env.items():
                if old is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = old
            self._tmp.cleanup()

    def test_persistent_turns_warm_reset_and_sandbox_env(self) -> None:
        state = agy_daemon.ensure_daemon(state_path=self.state_path, timeout=10.0)
        self.assertIn("port", state)
        self.assertTrue(self.state_path.exists())

        warm_info = agy_daemon.warm_antigravity(
            model="gemini-4-hydrogen-medium", channel="select", state_path=self.state_path
        )
        self.assertTrue(warm_info.get("ok"))
        warm_pid = warm_info["channel"]["pid"]
        self.assertTrue(warm_info["channel"]["alive"])

        # 重要 5：预热后首问（即使 reset=True）当 turns==0 时直接复用预热 worker，不白重启
        r1 = json.loads(
            agy_daemon.ask_antigravity(
                "first turn",
                model="gemini-4-hydrogen-medium",
                system="SYS",
                channel="select",
                reset=True,
                state_path=self.state_path,
            )
        )
        self.assertEqual(r1["pid"], warm_pid)
        self.assertEqual(r1["turn"], 1)
        self.assertEqual(r1["model"], "gemini-4-hydrogen-medium")
        self.assertEqual(r1["gogc"], "off")
        self.assertEqual(
            Path(r1["cwd"]).resolve(),
            Path(agy_daemon.isolated_workdir("select", state_path=self.state_path)).resolve(),
        )

        r2 = json.loads(
            agy_daemon.ask_antigravity(
                "second turn",
                model="gemini-4-hydrogen-medium",
                system="SYS",
                channel="select",
                reset=False,
                state_path=self.state_path,
            )
        )
        self.assertEqual(r2["pid"], r1["pid"])
        self.assertEqual(r2["turn"], 2)

        # turns > 0 时带 reset=True 会开启全新对话与子进程
        r3 = json.loads(
            agy_daemon.ask_antigravity(
                "reset after turns",
                model="gemini-4-hydrogen-medium",
                channel="select",
                reset=True,
                state_path=self.state_path,
            )
        )
        self.assertEqual(r3["turn"], 1)
        self.assertNotEqual(r3["pid"], r1["pid"])

        # 停服后 serve 与 worker 均不残留
        serve_pid = int(state["pid"])
        self.assertTrue(agy_daemon.stop_daemon(state_path=self.state_path))
        self.assertFalse(self.state_path.exists())
        self.assertFalse(agy_daemon._pid_exists(serve_pid))
        self.assertFalse(agy_daemon._pid_exists(r3["pid"]))

    def test_concurrent_ensure_single_instance(self) -> None:
        results = []
        errors = []

        def _worker():
            try:
                results.append(agy_daemon.ensure_daemon(state_path=self.state_path, timeout=15.0))
            except Exception as err:
                errors.append(err)

        threads = [threading.Thread(target=_worker) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=20.0)
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 5)
        pids = {int(r["pid"]) for r in results}
        ports = {int(r["port"]) for r in results}
        self.assertEqual(len(pids), 1)
        self.assertEqual(len(ports), 1)

    def test_spawn_init_failure_cleans_up_child(self) -> None:
        pid_file = self.tmp / "failed_child.pid"
        os.environ["MOCK_AGY_FAIL_INIT"] = "1"
        os.environ["MOCK_AGY_WRITE_PID"] = str(pid_file)
        worker = agy_daemon.AgyWorker(
            model="gemini-4-hydrogen-medium",
            cwd=agy_daemon.isolated_workdir("failtest", state_path=self.state_path),
        )
        with self.assertRaises(RuntimeError):
            worker.ensure_ready()
        self.assertFalse(worker.is_alive())
        if pid_file.exists():
            child_pid = int(pid_file.read_text(encoding="utf-8").strip())
            self.assertFalse(agy_daemon._pid_exists(child_pid))

    def test_idle_timeout_auto_shutdown(self) -> None:
        os.environ["AGY_IDLE_TIMEOUT"] = "1.2"
        st = agy_daemon.ensure_daemon(state_path=self.state_path, timeout=10.0)
        warm = agy_daemon.warm_antigravity(channel="select", state_path=self.state_path)
        serve_pid = int(st["pid"])
        worker_pid = int(warm["channel"]["pid"])
        deadline = time.time() + 6.0
        while time.time() < deadline and agy_daemon.get_status(state_path=self.state_path) is not None:
            time.sleep(0.2)
        self.assertIsNone(agy_daemon.get_status(state_path=self.state_path))
        time.sleep(0.3)
        self.assertFalse(agy_daemon._pid_exists(serve_pid))
        self.assertFalse(agy_daemon._pid_exists(worker_pid))

    def test_reset_interrupts_slow_ask_quickly(self) -> None:
        agy_daemon.warm_antigravity(channel="select", state_path=self.state_path)
        err_box = []

        def _slow():
            try:
                agy_daemon.ask_antigravity("[SLOW] stuck", channel="select", timeout=30.0, state_path=self.state_path)
            except Exception as err:
                err_box.append(err)

        t = threading.Thread(target=_slow, daemon=True)
        t.start()
        time.sleep(0.35)
        t0 = time.time()
        agy_daemon.reset_antigravity(channel="select", prewarm=False, state_path=self.state_path)
        t.join(timeout=4.0)
        self.assertFalse(t.is_alive())
        self.assertTrue(len(err_box) == 1)

        r_next = json.loads(
            agy_daemon.ask_antigravity("fast again", channel="select", state_path=self.state_path)
        )
        self.assertEqual(r_next["turn"], 1)
        self.assertLess(time.time() - t0, 5.0)

    def test_if_running_reset_skips_when_daemon_stopped(self) -> None:
        self.assertIsNone(agy_daemon.get_status(state_path=self.state_path))
        res = agy_daemon.reset_antigravity(
            channel="select", prewarm=False, state_path=self.state_path, if_running=True
        )
        self.assertTrue(res.get("skipped"))
        self.assertFalse(self.state_path.exists())
        self.assertIsNone(agy_daemon.get_status(state_path=self.state_path))

    def test_stale_serve_lock_recovered_when_state_missing(self) -> None:
        st1 = agy_daemon.ensure_daemon(state_path=self.state_path, timeout=10.0)
        old_pid = int(st1["pid"])
        self.assertTrue(agy_daemon._pid_exists(old_pid))
        # 模拟状态文件丢失但旧 serve 仍占着 .serve.lock
        self.state_path.unlink(missing_ok=True)
        st2 = agy_daemon.ensure_daemon(state_path=self.state_path, timeout=10.0)
        new_pid = int(st2["pid"])
        self.assertNotEqual(new_pid, old_pid)
        self.assertFalse(agy_daemon._pid_exists(old_pid))
        self.assertIsNotNone(agy_daemon.get_status(state_path=self.state_path))

    def test_test_channel_reset_does_not_interrupt_text_channel(self) -> None:
        w_text = agy_daemon.warm_antigravity(channel="text", state_path=self.state_path)
        text_pid = int(w_text["channel"]["pid"])
        res_box = []

        def _text_slow():
            # 触发 15s 慢响应前无需真睡 15s，用正常对话后在途中测 test 通道 reset 即可验证进程未被误杀
            res_box.append(json.loads(agy_daemon.ask_antigravity(
                "text-1", channel="text", state_path=self.state_path
            )))

        _text_slow()
        agy_daemon.warm_antigravity(channel="test", state_path=self.state_path)
        agy_daemon.reset_antigravity(channel="test", prewarm=False, state_path=self.state_path, if_running=True)
        r_text2 = json.loads(agy_daemon.ask_antigravity("text-2", channel="text", state_path=self.state_path))
        self.assertEqual(r_text2["pid"], text_pid)
        self.assertEqual(r_text2["turn"], 2)


if __name__ == "__main__":
    unittest.main()
