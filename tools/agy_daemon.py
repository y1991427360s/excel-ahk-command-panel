# -*- coding: utf-8 -*-
r"""常驻 Antigravity (agy) 本地代理服务：消灭每次调用的冷启动开销，并支持按通道保持多轮上下文。

特性：
- 使用官方 stream-json 双向流协议常驻运行 `agy --input-format stream-json --output-format stream-json`，
  进程保活不退出，后续请求直接复用温态会话。
- 按 channel（如 "select" / "text"）隔离独立会话，互不串上下文；支持随时 warm / reset / shutdown。
- 仅使用 Python 标准库；支持通过 AGY_DAEMON_STATE（状态文件）与 AGY_CMD_JSON（测试替身命令）做离线回归。

命令行用法：
  python agy_daemon.py warm   [--channel select] [--model gemini-4-hydrogen-medium]
  python agy_daemon.py reset  [--channel select] [--model gemini-4-hydrogen-medium] [--no-prewarm]
  python agy_daemon.py status
  python agy_daemon.py stop
  python agy_daemon.py serve  [--state path] [--port 0]
"""
import argparse
import collections
import contextlib
import ctypes
import json
import msvcrt
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DEFAULT_MODEL = "gemini-4-hydrogen-medium"
AVAILABLE_MODELS = [
    "gemini-4-hydrogen-medium",
    "gemini-4-hydrogen-high",
    "gemini-4-hydrogen-low",
    "gemini-4-neon-medium",
    "gemini-4-neon-high",
    "gemini-3.8-flash-medium",
    "gemini-3.8-flash-high",
    "claude-sonnet-5-5-medium",
    "claude-sonnet-5-5-high",
    "claude-opus-5-5-medium",
    "claude-opus-5-5-high",
]

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
DETACHED_PROCESS = getattr(subprocess, "DETACHED_PROCESS", 0)
CREATE_NEW_PROCESS_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
DEFAULT_INIT_TIMEOUT = 45.0
DEFAULT_ASK_TIMEOUT = 180.0
DEFAULT_IDLE_TIMEOUT = 1800.0
_SPAWNED_DAEMON_PROCS = []


def default_state_path():
    env_p = os.environ.get("AGY_DAEMON_STATE", "").strip()
    if env_p:
        return Path(env_p)
    base = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "AutoHotkeyPanel"
    return base / "agy-daemon.json"


def isolated_workdir(channel="default", state_path=None):
    sp = Path(state_path) if state_path else default_state_path()
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", str(channel or "default")).strip("_") or "default"
    d = sp.resolve().parent / "agy-sandbox" / safe
    d.mkdir(parents=True, exist_ok=True)
    return str(d)


def _pid_exists(pid):
    if not pid or int(pid) <= 0:
        return False
    if os.name != "nt":
        try:
            os.kill(int(pid), 0)
            return True
        except OSError:
            return False
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    STILL_ACTIVE = 259
    h = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not h:
        return False
    try:
        code = ctypes.c_ulong(0)
        if ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code)):
            return code.value == STILL_ACTIVE
        return False
    finally:
        ctypes.windll.kernel32.CloseHandle(h)


def _kill_proc_tree(proc_or_pid):
    pid = int(proc_or_pid.pid) if hasattr(proc_or_pid, "pid") else int(proc_or_pid or 0)
    if pid <= 0:
        return
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=CREATE_NO_WINDOW,
                timeout=5.0,
                check=False,
            )
        except Exception:
            pass
    if hasattr(proc_or_pid, "kill"):
        try:
            if proc_or_pid.poll() is None:
                proc_or_pid.kill()
        except Exception:
            pass


def _try_acquire_lock(lock_path):
    lock_path = Path(lock_path)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(lock_path, "a+b")
    try:
        fh.seek(0, os.SEEK_END)
        if fh.tell() == 0:
            fh.write(b"\0")
            fh.flush()
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        return fh
    except OSError:
        fh.close()
        return None


def _release_lock(fh):
    if fh is None:
        return
    try:
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
    except OSError:
        pass
    try:
        fh.close()
    except Exception:
        pass


@contextlib.contextmanager
def _file_lock(lock_path, timeout=15.0):
    deadline = time.time() + float(timeout)
    fh = None
    while True:
        fh = _try_acquire_lock(lock_path)
        if fh is not None:
            break
        if time.time() >= deadline:
            raise TimeoutError(f"等待守护进程锁超时：{lock_path}")
        time.sleep(0.05)
    try:
        yield fh
    finally:
        _release_lock(fh)


def find_agy():
    env_exe = os.environ.get("AGY_EXE", "").strip()
    if env_exe and Path(env_exe).is_file():
        return env_exe
    found = shutil.which("agy")
    if found:
        return found
    for cand in (
        Path.home() / "AppData" / "Local" / "agy" / "bin" / "agy.exe",
        Path.home() / "AppData" / "Local" / "agy" / "agy.exe",
    ):
        if cand.is_file():
            return str(cand)
    raise RuntimeError("找不到 agy.exe，请确认 Antigravity CLI 已安装并登录。")


def build_agy_cmd(model, cwd=None):
    override = os.environ.get("AGY_CMD_JSON", "").strip()
    if override:
        raw = json.loads(override)
        return [str(x).replace("{model}", model) for x in raw]
    return [
        find_agy(),
        "--input-format", "stream-json",
        "--output-format", "stream-json",
        "--model", model or DEFAULT_MODEL,
        "--disable-slash-commands",
        "--mode", "plan",
    ]


class AgyWorker:
    """管理单个常驻 agy stream-json 子进程。"""

    def __init__(self, model=DEFAULT_MODEL, cwd=None, cmd_factory=None):
        self.model = (model or DEFAULT_MODEL).strip() or DEFAULT_MODEL
        self.cwd = cwd or isolated_workdir("default")
        self.cmd_factory = cmd_factory or build_agy_cmd
        self.lock = threading.Lock()
        self._proc_lock = threading.Lock()
        self.proc = None
        self._out_q = None
        self._stderr_tail = collections.deque(maxlen=60)
        self.conversation_id = ""
        self.turns = 0
        self.last_used = 0.0

    def is_alive(self):
        with self._proc_lock:
            p = self.proc
        return p is not None and p.poll() is None

    def _spawn(self):
        self._close_unlocked()
        workdir = self.cwd or isolated_workdir("default")
        Path(workdir).mkdir(parents=True, exist_ok=True)
        cmd = self.cmd_factory(self.model, workdir)
        self._stderr_tail.clear()
        self._out_q = queue.Queue()
        self.conversation_id = ""
        self.turns = 0
        env = os.environ.copy()
        env["GOGC"] = "off"
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            cwd=workdir,
            env=env,
            creationflags=CREATE_NO_WINDOW,
        )
        with self._proc_lock:
            self.proc = proc

        def _pump_stdout(p, q):
            try:
                for line in p.stdout:
                    q.put(line)
            except Exception:
                pass
            finally:
                q.put(None)

        def _pump_stderr(p, tail):
            try:
                for line in p.stderr:
                    s = line.rstrip("\r\n")
                    if s:
                        tail.append(s)
            except Exception:
                pass

        try:
            threading.Thread(target=_pump_stdout, args=(proc, self._out_q), daemon=True).start()
            threading.Thread(target=_pump_stderr, args=(proc, self._stderr_tail), daemon=True).start()
            self._wait_init(timeout=DEFAULT_INIT_TIMEOUT)
        except Exception:
            self._close_unlocked()
            raise

    def _read_event(self, deadline):
        while True:
            rem = deadline - time.time()
            if rem <= 0:
                raise TimeoutError("等待 Antigravity 响应超时。")
            try:
                line = self._out_q.get(timeout=min(rem, 0.5))
            except queue.Empty:
                if not self.is_alive():
                    err = " | ".join(list(self._stderr_tail)[-5:])
                    raise RuntimeError(f"Antigravity 进程已退出（code={self.proc.returncode if self.proc else '?'}）：{err}")
                continue
            if line is None:
                err = " | ".join(list(self._stderr_tail)[-5:])
                raise RuntimeError(f"Antigravity 输出流结束：{err}")
            s = line.strip()
            if not s:
                continue
            try:
                return json.loads(s)
            except ValueError:
                continue

    def _wait_init(self, timeout=DEFAULT_INIT_TIMEOUT):
        deadline = time.time() + timeout
        while True:
            ev = self._read_event(deadline)
            etype = ev.get("event")
            if etype == "init":
                self.conversation_id = str(ev.get("conversation_id") or "")
                return
            if etype == "result":
                res = ev.get("result") or {}
                if res.get("status") == "ERROR":
                    raise RuntimeError(res.get("error") or "Antigravity 初始化失败。")
                self.conversation_id = str(res.get("conversation_id") or "")
                return

    def ensure_ready(self, model=None):
        want = (model or self.model or DEFAULT_MODEL).strip() or DEFAULT_MODEL
        with self.lock:
            if not self.is_alive() or want != self.model:
                self.model = want
                self._spawn()
            return self.status_unlocked()

    def ask(self, prompt, system="", model=None, reset=False, timeout=DEFAULT_ASK_TIMEOUT):
        want = (model or self.model or DEFAULT_MODEL).strip() or DEFAULT_MODEL
        with self.lock:
            # 已预热但尚未对话过（turns == 0）且模型一致时直接复用，不因 reset 白重启一次
            if (not self.is_alive()) or (want != self.model) or (reset and self.turns > 0):
                self.model = want
                self._spawn()
            content = f"{system.strip()}\n\n{prompt}" if (self.turns == 0 and system.strip()) else prompt
            payload = json.dumps({"event": "user", "message": {"content": content}}, ensure_ascii=False)
            try:
                self.proc.stdin.write(payload + "\n")
                self.proc.stdin.flush()
            except Exception:
                # 管道意外断开时重启再重试一次
                self._spawn()
                content = f"{system.strip()}\n\n{prompt}" if system.strip() else prompt
                payload = json.dumps({"event": "user", "message": {"content": content}}, ensure_ascii=False)
                self.proc.stdin.write(payload + "\n")
                self.proc.stdin.flush()

            deadline = time.time() + float(timeout or DEFAULT_ASK_TIMEOUT)
            try:
                while True:
                    ev = self._read_event(deadline)
                    if ev.get("event") == "result":
                        res = ev.get("result") or {}
                        status = str(res.get("status") or "")
                        if status != "SUCCESS":
                            err = res.get("error") or f"Antigravity 返回状态 {status}"
                            raise RuntimeError(err)
                        self.turns += 1
                        self.last_used = time.time()
                        if res.get("conversation_id"):
                            self.conversation_id = str(res["conversation_id"])
                        return {
                            "ok": True,
                            "response": res.get("response") or "",
                            "conversation_id": self.conversation_id,
                            "turns": self.turns,
                            "model": self.model,
                            "worker_pid": self.proc.pid if self.proc else 0,
                            "cwd": self.cwd,
                            "duration_seconds": res.get("duration_seconds", 0.0),
                        }
            except Exception:
                self._close_unlocked()
                raise

    def reset(self, model=None, prewarm=True):
        want = (model or self.model or DEFAULT_MODEL).strip() or DEFAULT_MODEL
        # 先从锁外强行中断卡住/慢响应中的子进程，让 ask() 立刻退出 _read_event 并释放 self.lock
        with self._proc_lock:
            cur = self.proc
        if cur is not None and cur.poll() is None:
            try:
                if cur.stdin:
                    cur.stdin.close()
            except Exception:
                pass
            _kill_proc_tree(cur)
        with self.lock:
            self.model = want
            self._close_unlocked()
            if prewarm:
                self._spawn()
            return self.status_unlocked()

    def _close_unlocked(self):
        with self._proc_lock:
            proc = self.proc
            self.proc = None
        self.conversation_id = ""
        self.turns = 0
        if proc is None:
            return
        try:
            if proc.stdin:
                proc.stdin.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=1.5)
        except Exception:
            _kill_proc_tree(proc)
            try:
                proc.wait(timeout=1.5)
            except Exception:
                pass

    def close(self):
        with self._proc_lock:
            cur = self.proc
        if cur is not None and cur.poll() is None:
            _kill_proc_tree(cur)
        with self.lock:
            self._close_unlocked()

    def status_unlocked(self):
        return self.status()

    def status(self):
        # /health 不得等待耗时 ask() 持有的 self.lock，仅用微秒级 _proc_lock 读状态
        with self._proc_lock:
            p = self.proc
            alive = p is not None and p.poll() is None
            pid = p.pid if alive else 0
            model = self.model
            turns = self.turns
            cid = self.conversation_id
            cwd = self.cwd
        return {
            "alive": alive,
            "pid": pid,
            "model": model,
            "turns": turns,
            "conversation_id": cid,
            "cwd": cwd,
        }


class AgySessionPool:
    """管理多通道常驻 AgyWorker（例如 select、text 各自独立）。"""

    def __init__(self, cmd_factory=None, state_path=None):
        self.cmd_factory = cmd_factory
        self.state_path = state_path
        self._lock = threading.Lock()
        self._workers = {}

    def _get(self, channel, model=DEFAULT_MODEL):
        ch = (channel or "default").strip() or "default"
        with self._lock:
            w = self._workers.get(ch)
            if w is None:
                w = AgyWorker(
                    model=model or DEFAULT_MODEL,
                    cwd=isolated_workdir(ch, state_path=self.state_path),
                    cmd_factory=self.cmd_factory,
                )
                self._workers[ch] = w
            return w

    def warm(self, channel="select", model=DEFAULT_MODEL):
        return self._get(channel, model).ensure_ready(model=model)

    def ask(self, prompt, system="", channel="select", model=DEFAULT_MODEL, reset=False, timeout=DEFAULT_ASK_TIMEOUT):
        return self._get(channel, model).ask(prompt, system=system, model=model, reset=reset, timeout=timeout)

    def reset(self, channel="select", model=DEFAULT_MODEL, prewarm=True):
        return self._get(channel, model).reset(model=model, prewarm=prewarm)

    def status(self):
        with self._lock:
            items = list(self._workers.items())
        return {ch: w.status() for ch, w in items}

    def close_all(self):
        with self._lock:
            workers = list(self._workers.values())
            self._workers.clear()
        for w in workers:
            w.close()


def _write_state(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".tmp.{os.getpid()}")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def serve_forever(state_path=None, port=0, idle_timeout=None):
    state_path = Path(state_path) if state_path else default_state_path()
    serve_lock_path = Path(str(state_path) + ".serve.lock")
    serve_pid_path = Path(str(state_path) + ".serve.pid")
    serve_lock_fh = _try_acquire_lock(serve_lock_path)
    if serve_lock_fh is None:
        return  # 已有活跃守护进程在跑，避免覆盖状态文件
    try:
        serve_pid_path.write_text(str(os.getpid()), encoding="utf-8")
    except Exception:
        pass

    token = uuid.uuid4().hex
    pool = AgySessionPool(state_path=state_path)
    stop_event = threading.Event()
    idle = float(idle_timeout) if idle_timeout is not None else float(os.environ.get("AGY_IDLE_TIMEOUT") or DEFAULT_IDLE_TIMEOUT)
    act_lock = threading.Lock()
    act_state = {"last": time.time(), "in_flight": 0}

    def _mark_enter():
        with act_lock:
            act_state["in_flight"] += 1
            act_state["last"] = time.time()

    def _mark_exit():
        with act_lock:
            act_state["in_flight"] = max(0, act_state["in_flight"] - 1)
            act_state["last"] = time.time()

    class Handler(BaseHTTPRequestHandler):
        def _send_json(self, code, obj):
            raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _auth_ok(self):
            return self.headers.get("X-Token", "") == token

        def _read_body(self):
            n = int(self.headers.get("Content-Length") or "0")
            if n <= 0:
                return {}
            return json.loads(self.rfile.read(n).decode("utf-8"))

        def do_GET(self):
            if not self._auth_ok():
                self._send_json(403, {"ok": False, "error": "forbidden"})
                return
            if self.path == "/health":
                self._send_json(200, {
                    "ok": True,
                    "pid": os.getpid(),
                    "port": server.server_address[1],
                    "channels": pool.status(),
                })
                return
            self._send_json(404, {"ok": False, "error": "not found"})

        def do_POST(self):
            if not self._auth_ok():
                self._send_json(403, {"ok": False, "error": "forbidden"})
                return
            try:
                body = self._read_body()
            except Exception as err:
                self._send_json(400, {"ok": False, "error": f"bad json: {err}"})
                return
            _mark_enter()
            try:
                if self.path == "/warm":
                    st = pool.warm(channel=body.get("channel", "select"), model=body.get("model") or DEFAULT_MODEL)
                    self._send_json(200, {"ok": True, "channel": st})
                elif self.path == "/ask":
                    res = pool.ask(
                        prompt=body.get("prompt", ""),
                        system=body.get("system", ""),
                        channel=body.get("channel", "select"),
                        model=body.get("model") or DEFAULT_MODEL,
                        reset=bool(body.get("reset", False)),
                        timeout=float(body.get("timeout") or DEFAULT_ASK_TIMEOUT),
                    )
                    self._send_json(200, res)
                elif self.path == "/reset":
                    st = pool.reset(
                        channel=body.get("channel", "select"),
                        model=body.get("model") or DEFAULT_MODEL,
                        prewarm=bool(body.get("prewarm", True)),
                    )
                    self._send_json(200, {"ok": True, "channel": st})
                elif self.path == "/shutdown":
                    self._send_json(200, {"ok": True})
                    stop_event.set()
                    threading.Thread(target=server.shutdown, daemon=True).start()
                else:
                    self._send_json(404, {"ok": False, "error": "not found"})
            except Exception as err:
                self._send_json(500, {"ok": False, "error": str(err)})
            finally:
                _mark_exit()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", int(port)), Handler)
    server.daemon_threads = True
    actual_port = server.server_address[1]
    _write_state(state_path, {
        "pid": os.getpid(),
        "port": actual_port,
        "token": token,
        "started": time.time(),
    })

    def _idle_watchdog():
        if idle <= 0:
            return
        step = min(30.0, max(0.2, idle / 4.0))
        while not stop_event.wait(step):
            with act_lock:
                busy = act_state["in_flight"] > 0
                elapsed = time.time() - act_state["last"]
            if not busy and elapsed >= idle:
                stop_event.set()
                pool.close_all()
                threading.Thread(target=server.shutdown, daemon=True).start()
                return

    if idle > 0:
        threading.Thread(target=_idle_watchdog, daemon=True).start()

    try:
        server.serve_forever(poll_interval=0.25)
    finally:
        stop_event.set()
        pool.close_all()
        server.server_close()
        try:
            if state_path.exists():
                cur = json.loads(state_path.read_text(encoding="utf-8"))
                if cur.get("pid") == os.getpid():
                    state_path.unlink(missing_ok=True)
        except Exception:
            pass
        try:
            if serve_pid_path.is_file() and serve_pid_path.read_text(encoding="utf-8").strip() == str(os.getpid()):
                serve_pid_path.unlink(missing_ok=True)
        except Exception:
            pass
        _release_lock(serve_lock_fh)


def _read_state(state_path):
    p = Path(state_path) if state_path else default_state_path()
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def _http_call(state, method, path, body=None, timeout=10.0):
    url = f"http://127.0.0.1:{int(state['port'])}{path}"
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    headers = {"X-Token": state["token"]}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    # 绕过系统代理，确保本地 127.0.0.1 直连
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def get_status(state_path=None):
    st = _read_state(state_path)
    if not st:
        return None
    try:
        res = _http_call(st, "GET", "/health", timeout=2.0)
        return res if res.get("ok") else None
    except Exception:
        return None


def _prune_spawned_procs():
    global _SPAWNED_DAEMON_PROCS
    _SPAWNED_DAEMON_PROCS = [p for p in _SPAWNED_DAEMON_PROCS if p.poll() is None]


def ensure_daemon(state_path=None, timeout=15.0):
    sp = Path(state_path) if state_path else default_state_path()
    st = _read_state(sp)
    if st:
        try:
            res = _http_call(st, "GET", "/health", timeout=2.0)
            if res.get("ok"):
                return st
        except Exception:
            pass

    sp.parent.mkdir(parents=True, exist_ok=True)
    lock_path = Path(str(sp) + ".start.lock")
    serve_lock_path = Path(str(sp) + ".serve.lock")
    serve_pid_path = Path(str(sp) + ".serve.pid")
    with _file_lock(lock_path, timeout=max(float(timeout), 15.0)):
        st = _read_state(sp)
        if st:
            try:
                res = _http_call(st, "GET", "/health", timeout=2.0)
                if res.get("ok"):
                    return st
            except Exception:
                pass
            old_pid = int(st.get("pid") or 0)
            if old_pid and not _pid_exists(old_pid):
                sp.unlink(missing_ok=True)

        # 状态文件丢失/损坏或不健康，但旧 serve 仍占着 .serve.lock 时，按 .serve.pid 清理旧进程避免新 serve 静默退出
        probe = _try_acquire_lock(serve_lock_path)
        if probe is not None:
            _release_lock(probe)
        else:
            stale_pid = 0
            for cand_txt in (
                serve_pid_path.read_text(encoding="utf-8").strip() if serve_pid_path.is_file() else "",
                str((st or {}).get("pid") or ""),
            ):
                if cand_txt.isdigit() and int(cand_txt) > 0:
                    stale_pid = int(cand_txt)
                    break
            if stale_pid and _pid_exists(stale_pid):
                _kill_proc_tree(stale_pid)
            wait_end = time.time() + 2.0
            while time.time() < wait_end:
                probe = _try_acquire_lock(serve_lock_path)
                if probe is not None:
                    _release_lock(probe)
                    break
                time.sleep(0.05)
            sp.unlink(missing_ok=True)
            serve_pid_path.unlink(missing_ok=True)

        _prune_spawned_procs()
        cmd = [sys.executable, str(Path(__file__).resolve()), "serve", "--state", str(sp)]
        flags = CREATE_NO_WINDOW | DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            creationflags=flags,
            cwd=str(Path(__file__).resolve().parent),
        )
        _SPAWNED_DAEMON_PROCS.append(proc)
        deadline = time.time() + float(timeout)
        while time.time() < deadline:
            st = _read_state(sp)
            if st:
                try:
                    res = _http_call(st, "GET", "/health", timeout=1.5)
                    if res.get("ok"):
                        return st
                except Exception:
                    pass
            if proc.poll() is not None:
                # 另一并发 serve 可能抢先持锁并写好状态，再试读一次
                st = _read_state(sp)
                if st:
                    try:
                        res = _http_call(st, "GET", "/health", timeout=1.5)
                        if res.get("ok"):
                            return st
                    except Exception:
                        pass
                break
            time.sleep(0.15)
    raise RuntimeError("启动 Antigravity 常驻服务超时。")


def warm_antigravity(model=DEFAULT_MODEL, channel="select", state_path=None):
    st = ensure_daemon(state_path=state_path)
    return _http_call(st, "POST", "/warm", {"channel": channel, "model": model or DEFAULT_MODEL}, timeout=60.0)


def reset_antigravity(model=DEFAULT_MODEL, channel="select", prewarm=True, state_path=None, if_running=False):
    if if_running:
        if not get_status(state_path=state_path):
            return {"ok": True, "skipped": True, "reason": "not running"}
    st = ensure_daemon(state_path=state_path)
    return _http_call(
        st,
        "POST",
        "/reset",
        {"channel": channel, "model": model or DEFAULT_MODEL, "prewarm": bool(prewarm)},
        timeout=60.0 if prewarm else 10.0,
    )


def ask_antigravity_ex(prompt, model=DEFAULT_MODEL, system="", channel="select", reset=False,
                       timeout=DEFAULT_ASK_TIMEOUT, state_path=None):
    st = ensure_daemon(state_path=state_path)
    try:
        res = _http_call(
            st,
            "POST",
            "/ask",
            {
                "channel": channel,
                "model": model or DEFAULT_MODEL,
                "prompt": prompt,
                "system": system,
                "reset": bool(reset),
                "timeout": float(timeout),
            },
            timeout=float(timeout) + 60.0,
        )
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", "replace")
        try:
            msg = json.loads(detail).get("error") or detail
        except Exception:
            msg = detail
        raise RuntimeError(f"Antigravity 调用失败：{msg}") from None
    if not res.get("ok"):
        raise RuntimeError(f"Antigravity 调用失败：{res.get('error', '未知错误')}")
    return res


def ask_antigravity(prompt, model=DEFAULT_MODEL, system="", channel="select", reset=False,
                    timeout=DEFAULT_ASK_TIMEOUT, state_path=None):
    return ask_antigravity_ex(
        prompt,
        model=model,
        system=system,
        channel=channel,
        reset=reset,
        timeout=timeout,
        state_path=state_path,
    )["response"]


def stop_daemon(state_path=None):
    sp = Path(state_path) if state_path else default_state_path()
    st = _read_state(sp)
    if not st:
        _prune_spawned_procs()
        return False
    pid = int(st.get("pid") or 0)
    stopped = False
    try:
        _http_call(st, "POST", "/shutdown", {}, timeout=3.0)
        deadline = time.time() + 4.0
        while time.time() < deadline and (sp.exists() or _pid_exists(pid)):
            time.sleep(0.1)
        stopped = not _pid_exists(pid)
    except Exception:
        stopped = False
    if pid and _pid_exists(pid):
        _kill_proc_tree(pid)
        time.sleep(0.2)
        stopped = not _pid_exists(pid)
    sp.unlink(missing_ok=True)
    _prune_spawned_procs()
    return stopped


def main():
    ap = argparse.ArgumentParser(description="Antigravity (agy) 常驻会话服务")
    ap.add_argument("cmd", choices=["serve", "ensure", "warm", "reset", "status", "stop"])
    ap.add_argument("--channel", default="select")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--no-prewarm", action="store_true")
    ap.add_argument("--if-running", action="store_true")
    ap.add_argument("--state", default="")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--idle-timeout", type=float, default=None)
    a = ap.parse_args()
    sp = Path(a.state) if a.state else None

    if a.cmd == "serve":
        serve_forever(state_path=sp, port=a.port, idle_timeout=a.idle_timeout)
        return 0
    if a.cmd == "ensure":
        st = ensure_daemon(state_path=sp)
        print(json.dumps(st, ensure_ascii=False))
        return 0
    if a.cmd == "warm":
        res = warm_antigravity(model=a.model, channel=a.channel, state_path=sp)
        print(json.dumps(res, ensure_ascii=False))
        return 0
    if a.cmd == "reset":
        res = reset_antigravity(
            model=a.model, channel=a.channel, prewarm=not a.no_prewarm, state_path=sp, if_running=a.if_running
        )
        print(json.dumps(res, ensure_ascii=False))
        return 0
    if a.cmd == "status":
        res = get_status(state_path=sp)
        print(json.dumps(res or {"ok": False}, ensure_ascii=False))
        return 0 if res else 1
    if a.cmd == "stop":
        ok = stop_daemon(state_path=sp)
        print("stopped" if ok else "not running")
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
