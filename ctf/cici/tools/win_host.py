"""常驻 PowerShell UIA 后端的 Python 端：懒启动、串行请求、自动重启。

协议：每行一个 JSON。
  Python -> PS: {"id": 7, "op": "tree", "args": {"hwnd": 123, "max": 120}}
  PS -> Python: {"type":"ready","protocol":1,"pid":...}          (启动第一条)
                {"id": 7, "ok": true, "result": {...}}
                {"id": 7, "ok": false, "error": "WCU_E_…: 消息"}

一次请求一把锁（串行）；请求 id 递增。后端空转 idle_close 秒自动关闭；
超时杀掉并重启（当前请求报错）；进程异常退出自动重启一次再重试。
"""
from __future__ import annotations

import atexit
import json
import os
import queue
import subprocess
import threading
import time
from pathlib import Path

IS_WIN = os.name == "nt"
HOST_SCRIPT = Path(__file__).with_name("win_uia_host.ps1")


class WinUnsupported(RuntimeError):
    """当前平台不支持 window 工具。"""


class WinError(RuntimeError):
    """后端返回 ok=false / 超时 / 启动失败 / 崩溃。"""


class _Timeout(Exception):
    pass


class _Dead(Exception):
    pass


def find_window(host, *, hwnd=None, title=None) -> dict:
    """用 host.request("list") 的结果按 hwnd 或标题子串找窗口（Python 端匹配）。"""
    if hwnd is not None:
        try:
            want = int(hwnd)
        except (TypeError, ValueError):
            raise WinError(f"WCU_E_ARG: hwnd 不是整数：{hwnd!r}")
        wins = _list_windows(host)
        for w in wins:
            try:
                if int(w.get("hwnd", -1)) == want:
                    return w
            except (TypeError, ValueError):
                pass
        return {"hwnd": want, "title": ""}
    t = str(title or "").strip()
    if not t:
        raise WinError("WCU_E_ARG: 需要 hwnd 或 title（先用 list 看窗口）")
    low = t.lower()
    wins = _list_windows(host)
    for w in wins:
        if low in str(w.get("title") or "").lower():
            return w
    titles = [str(w.get("title") or "") for w in wins[:8]]
    hint = "；候选：" + ", ".join(titles) if titles else ""
    raise WinError(f"WCU_E_NOWIN: 找不到标题含 {t!r} 的窗口{hint}")


def _list_windows(host) -> list[dict]:
    res = host.request("list") or {}
    wins = res.get("windows") if isinstance(res, dict) else res
    return [w for w in (wins or []) if isinstance(w, dict)]


class WinHost:
    """常驻 PowerShell 后端（懒启动，串行请求，崩溃/超时/空转处理）。"""

    def __init__(self, *, popen_factory=None, timeout: float = 20.0,
                 idle_close: float = 300.0):
        if not IS_WIN:
            raise WinUnsupported("window: 仅 Windows 支持（需要 PowerShell + UIAutomation）")
        self.popen_factory = popen_factory
        self.timeout = float(timeout)
        self.idle_close = float(idle_close)
        self._lock = threading.RLock()
        self._proc = None
        self._q: queue.Queue | None = None
        self._next_id = 0
        self._stash: dict[int, dict] = {}
        self._last_used = time.time()
        self._idle_stop: threading.Event | None = None
        atexit.register(self.close)

    # ---------- 启动 / 读循环
    @staticmethod
    def _cmd() -> list[str]:
        return ["powershell", "-NoLogo", "-NoProfile", "-Sta",
                "-ExecutionPolicy", "Bypass", "-File", str(HOST_SCRIPT),
                "-Persistent"]

    def _spawn(self) -> None:
        cmd = self._cmd()
        kw = dict(stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                  stderr=subprocess.PIPE, text=True, encoding="utf-8",
                  errors="replace", bufsize=1)
        if IS_WIN:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            if flags:
                kw["creationflags"] = flags
        factory = self.popen_factory
        if factory is None:
            proc = subprocess.Popen(cmd, **kw)
        else:
            try:
                proc = factory(cmd, **kw)
            except TypeError:
                proc = factory()
        q: queue.Queue = queue.Queue()
        self._proc = proc
        self._q = q
        self._stash = {}
        threading.Thread(target=self._reader, args=(proc, q), daemon=True).start()
        self._idle_stop = threading.Event()
        if self.idle_close and self.idle_close > 0:
            threading.Thread(target=self._idle_loop,
                             args=(proc, self._idle_stop), daemon=True).start()
        # 起手读 ready（超时 self.timeout）
        try:
            line = q.get(timeout=self.timeout)
        except queue.Empty:
            self._reset()
            raise WinError("WCU_E_READY: PowerShell 后端启动超时")
        obj = self._parse(line)
        if not obj or obj.get("type") != "ready":
            self._reset()
            txt = str(line).strip()[:200] if line else "EOF"
            raise WinError(f"WCU_E_READY: 后端未就绪：{txt}")

    @staticmethod
    def _reader(proc, q: queue.Queue) -> None:
        try:
            for line in proc.stdout:
                q.put(line)
        except Exception:
            pass
        finally:
            q.put(None)

    @staticmethod
    def _parse(line) -> dict | None:
        if line is None:
            return None
        if isinstance(line, (bytes, bytearray)):
            line = line.decode("utf-8", "replace")
        if not isinstance(line, str):
            return None
        line = line.strip()
        if not line:
            return None
        try:
            obj = json.loads(line)
        except (ValueError, TypeError):
            return None
        return obj if isinstance(obj, dict) else None

    # ---------- 空闲回收
    def _idle_loop(self, proc, stop: threading.Event) -> None:
        step = max(0.05, min(5.0, self.idle_close / 2.0))
        while not stop.wait(step):
            if self._proc is not proc:
                return
            if time.time() - self._last_used >= self.idle_close:
                with self._lock:
                    if (self._proc is proc
                            and time.time() - self._last_used >= self.idle_close):
                        self._reset()
                return

    # ---------- 进程清理
    @staticmethod
    def _kill(proc) -> None:
        if proc is None:
            return
        try:
            stdin = getattr(proc, "stdin", None)
            if stdin is not None and hasattr(stdin, "close"):
                stdin.close()
        except Exception:
            pass
        try:
            fn = getattr(proc, "terminate", None)
            if fn is not None:
                fn()
        except Exception:
            pass
        wait = getattr(proc, "wait", None)
        poll = getattr(proc, "poll", None)
        alive = True
        if wait is not None:
            try:
                wait(timeout=1.0)
            except Exception:
                pass
        if poll is not None:
            try:
                alive = poll() is None
            except Exception:
                alive = True
        if alive:
            try:
                fn = getattr(proc, "kill", None)
                if fn is not None:
                    fn()
            except Exception:
                pass

    def _reset(self) -> None:
        proc = self._proc
        stop = self._idle_stop
        self._proc = None
        self._q = None
        self._stash = {}
        self._idle_stop = None
        if stop is not None:
            stop.set()
        self._kill(proc)

    # ---------- 请求
    def _write(self, req: dict) -> None:
        if self._proc is None:
            raise OSError("no process")
        stdin = getattr(self._proc, "stdin", None)
        if stdin is None or not hasattr(stdin, "write"):
            raise OSError("no stdin")
        line = json.dumps(req, ensure_ascii=False, separators=(",", ":")) + "\n"
        try:
            stdin.write(line)
        except TypeError:
            stdin.write(line.encode("utf-8"))
        flush = getattr(stdin, "flush", None)
        if flush is not None:
            flush()

    def _wait(self, rid: int, timeout: float) -> dict:
        deadline = time.monotonic() + timeout
        q = self._q
        if q is None:
            raise _Dead()
        while True:
            if rid in self._stash:
                return self._stash.pop(rid)
            remain = deadline - time.monotonic()
            if remain <= 0:
                raise _Timeout()
            try:
                line = q.get(timeout=remain)
            except queue.Empty:
                raise _Timeout()
            if line is None:
                raise _Dead()
            obj = self._parse(line)
            if obj is None:
                continue
            if obj.get("type") == "ready":
                continue
            oid = obj.get("id")
            if oid is None:
                continue
            try:
                oid = int(oid)
            except (TypeError, ValueError):
                continue
            if oid == rid:
                return obj
            # 其它 id 的响应（噪声 / 已超时的旧响应）：忽略，避免污染后续请求
            continue

    def request(self, op: str, args: dict | None = None,
                timeout: float | None = None) -> dict:
        """线程安全（一把锁串行）；返回 result dict。

        ok=false → raise WinError(error)；超时 → 杀进程并重启后 raise；
        进程死了 → 自动重启一次再试。
        """
        if not IS_WIN:
            raise WinUnsupported("window: 仅 Windows 支持（需要 PowerShell + UIAutomation）")
        to = self.timeout if timeout is None else float(timeout)
        with self._lock:
            self._last_used = time.time()
            restart_tried = False
            while True:
                if self._proc is None:
                    try:
                        self._spawn()
                    except WinError:
                        raise
                    except Exception as e:
                        raise WinError(
                            f"WCU_E_SPAWN: {type(e).__name__}: {e}") from e
                self._next_id += 1
                rid = self._next_id
                req = {"id": rid, "op": str(op), "args": args or {}}
                try:
                    self._write(req)
                except Exception:
                    self._reset()
                    if not restart_tried:
                        restart_tried = True
                        continue
                    raise WinError("WCU_E_DEAD: PowerShell 后端写入失败（重启后仍失败）")
                try:
                    resp = self._wait(rid, to)
                except _Timeout:
                    self._reset()
                    try:
                        self._spawn()          # 杀掉后立刻重启，当前请求报错
                    except Exception:
                        pass
                    raise WinError(f"WCU_E_TIMEOUT: {op} 超时（{to:g}s）")
                except _Dead:
                    self._reset()
                    if not restart_tried:
                        restart_tried = True
                        continue
                    raise WinError("WCU_E_DEAD: PowerShell 后端异常退出（重启后仍失败）")
                if not resp.get("ok"):
                    raise WinError(str(resp.get("error") or "WCU_E_UNKNOWN"))
                self._last_used = time.time()
                res = resp.get("result")
                if isinstance(res, dict):
                    return res
                if res is None:
                    return {}
                return {"value": res}

    def close(self) -> None:
        """关 stdin → terminate → kill 兜底；可重复调用。"""
        with self._lock:
            self._reset()


_host: WinHost | None = None
_lock = threading.Lock()


def get_host() -> WinHost:
    """全局单例（懒启动）；非 Windows 抛 WinUnsupported。"""
    global _host
    if not IS_WIN:
        raise WinUnsupported("window: 仅 Windows 支持（需要 PowerShell + UIAutomation）")
    with _lock:
        if _host is None:
            _host = WinHost()
        return _host
