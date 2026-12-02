"""Cross-platform 24/7 background worker loop for Windows (python/pythonw), Linux, and Docker."""
from __future__ import annotations

import argparse
import atexit
import ctypes
import json
import logging
from logging.handlers import RotatingFileHandler
import os
import signal
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import brand_config as bc

LOCK_PATH = bc.CACHE_DIR / "worker.lock"
LOG_PATH = bc.CACHE_DIR / "worker.log"

INTERVAL_TELEGRAM = 30
INTERVAL_DRAFT = 15 * 60
INTERVAL_PUBLISH = 15 * 60
INTERVAL_INSIGHTS = 6 * 60 * 60
INTERVAL_TOKENS = 24 * 60 * 60

_RUNNING = True
_LOGGER: logging.Logger | None = None


class _StreamToLogger:
    """Safely capture print()/stdout/stderr under pythonw.exe (where sys.stdout/stderr are None)."""

    encoding = "utf-8"
    errors = "replace"

    def __init__(self, logger: logging.Logger, level: int, passthrough) -> None:
        self._logger = logger
        self._level = level
        self._passthrough = passthrough
        self._buf = ""

    def isatty(self) -> bool:
        return False

    def writable(self) -> bool:
        return True

    def write(self, data: str) -> int:
        if not data:
            return 0
        text = str(data)
        if self._passthrough is not None:
            try:
                self._passthrough.write(text)
            except Exception:
                pass
        self._buf += text
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            cleaned = line.rstrip("\r")
            if cleaned:
                self._logger.log(self._level, "%s", cleaned)
        return len(text)

    def writelines(self, lines) -> None:
        for line in lines:
            self.write(line)

    def flush(self) -> None:
        if self._buf.strip():
            self._logger.log(self._level, "%s", self._buf.rstrip("\r\n"))
            self._buf = ""
        if self._passthrough is not None:
            try:
                self._passthrough.flush()
            except Exception:
                pass


def _configure_logging() -> logging.Logger:
    global _LOGGER
    if _LOGGER is not None:
        return _LOGGER
    bc.ensure_dirs()
    logger = logging.getLogger("ig_agent.worker")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    logger.propagate = False

    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
    file_handler = RotatingFileHandler(
        LOG_PATH, maxBytes=1_000_000, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(fmt)
    logger.addHandler(file_handler)

    orig_out = sys.stdout
    orig_err = sys.stderr
    sys.stdout = _StreamToLogger(logger, logging.INFO, orig_out)  # type: ignore[assignment]
    sys.stderr = _StreamToLogger(logger, logging.ERROR, orig_err)  # type: ignore[assignment]
    _LOGGER = logger
    return logger


def _win_process_exe_name(handle: int) -> str:
    size = ctypes.c_ulong(512)
    buf = ctypes.create_unicode_buffer(512)
    ok = ctypes.windll.kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size))
    if not ok:
        return ""
    return Path(buf.value).name.lower()


def _pid_is_live_worker(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            if not ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            if code.value != STILL_ACTIVE:
                return False
            exe_name = _win_process_exe_name(handle)
            # Ignore recycled non-Python PIDs left over from before a PC reboot
            if exe_name and not exe_name.startswith("python"):
                return False
            return True
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    cmdline_path = Path(f"/proc/{pid}/cmdline")
    if cmdline_path.exists():
        cmd = cmdline_path.read_bytes().decode("utf-8", errors="ignore")
        if "python" not in cmd.lower() and "run_worker" not in cmd.lower():
            return False
    return True


def _read_lock_pid() -> int:
    try:
        raw = LOCK_PATH.read_text(encoding="utf-8").strip()
        if not raw:
            return 0
        if raw.startswith("{"):
            data = json.loads(raw)
            return int(data.get("pid", 0))
        return int(raw.splitlines()[0])
    except Exception:
        return 0


def _acquire_lock() -> None:
    bc.ensure_dirs()
    if LOCK_PATH.exists():
        old_pid = _read_lock_pid()
        if old_pid and old_pid != os.getpid() and _pid_is_live_worker(old_pid):
            raise RuntimeError(f"Another run_worker.py instance is already running (PID {old_pid}).")
        LOCK_PATH.unlink(missing_ok=True)

    payload = {
        "pid": os.getpid(),
        "started_at": datetime.now(timezone.utc).isoformat(),
        "script": "run_worker.py",
    }
    LOCK_PATH.write_text(json.dumps(payload) + "\n", encoding="utf-8")
    atexit.register(_release_lock)


def _release_lock() -> None:
    try:
        if LOCK_PATH.exists() and _read_lock_pid() == os.getpid():
            LOCK_PATH.unlink(missing_ok=True)
    except OSError:
        pass


def _handle_signal(signum, _frame) -> None:
    global _RUNNING
    print(f"[run_worker] Received signal {signum}; shutting down cleanly...")
    _RUNNING = False


def _run_safe(label: str, fn) -> None:
    try:
        fn()
    except Exception as exc:
        print(f"[run_worker] {label} error: {exc}")


def run_loop(once: bool = False) -> int:
    _configure_logging()
    import auto_draft
    import check_tokens
    import publish_ig
    import sync_insights
    import telegram_approval

    _acquire_lock()
    signal.signal(signal.SIGINT, _handle_signal)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_signal)

    print(f"[run_worker] Started (PID {os.getpid()}, root={bc.ROOT})")
    # Initialize in the past so every task runs on startup even right after a PC reboot
    last_tg: float | None = None
    last_draft: float | None = None
    last_publish: float | None = None
    last_insights: float | None = None
    last_tokens: float | None = None

    while _RUNNING:
        now = time.monotonic()

        if last_tg is None or (now - last_tg) >= INTERVAL_TELEGRAM:
            _run_safe("telegram_approval", lambda: telegram_approval.check_approvals_once(poll_timeout=0))
            last_tg = time.monotonic()

        if last_draft is None or (now - last_draft) >= INTERVAL_DRAFT:
            for b in bc.active_brands():
                _run_safe(f"auto_draft:{b}", lambda brand=b: auto_draft.run_brand(brand))
            last_draft = time.monotonic()

        if last_publish is None or (now - last_publish) >= INTERVAL_PUBLISH:
            for b in bc.active_brands():
                _run_safe(f"publish_ig:{b}", lambda brand=b: publish_ig.publish_brand(brand))
            last_publish = time.monotonic()

        if last_insights is None or (now - last_insights) >= INTERVAL_INSIGHTS:
            for b in bc.active_brands():
                _run_safe(f"sync_insights:{b}", lambda brand=b: sync_insights.sync_brand(brand))
            last_insights = time.monotonic()

        if last_tokens is None or (now - last_tokens) >= INTERVAL_TOKENS:
            _run_safe("check_tokens", lambda: check_tokens.run_all(ping_r2=False, rebuild=True))
            last_tokens = time.monotonic()

        if once:
            break

        for _ in range(5):
            if not _RUNNING:
                break
            time.sleep(1)

    _release_lock()
    print("[run_worker] Stopped cleanly.")
    sys.stdout.flush()
    sys.stderr.flush()
    return 0


def main() -> int:
    _configure_logging()
    parser = argparse.ArgumentParser(description="24/7 cross-platform IG_Agent background worker.")
    parser.add_argument("--once", action="store_true", help="Run one full pass of all tasks and exit")
    args = parser.parse_args()
    try:
        return run_loop(once=args.once)
    except RuntimeError as exc:
        print(f"[run_worker] {exc}")
        sys.stdout.flush()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
