import os
import sys
import glob
import logging
import datetime
import threading
import traceback
from typing import Optional, Union

from src.core.errors import DocumentError

_SESSION_LOCK = threading.Lock()
_SESSION_LOGGING_INITIALIZED = False
_SESSION_LOG_FILE = None


def get_log_dir() -> str:
    """Returns the persistent logs directory path inside AppData or fallback local directory."""
    if sys.platform == "win32":
        app_data = os.getenv("APPDATA")
        if app_data:
            log_dir = os.path.join(app_data, "DocConvert", "logs")
        else:
            log_dir = os.path.abspath("logs")
    else:
        log_dir = os.path.abspath("logs")

    os.makedirs(log_dir, exist_ok=True)
    return log_dir


def cleanup_old_logs(max_days: int = 30):
    """Purges log files older than max_days to keep disk footprint minimal."""
    try:
        log_dir = get_log_dir()
        cutoff_date = datetime.datetime.now() - datetime.timedelta(days=max_days)
        log_files = glob.glob(os.path.join(log_dir, "*.log"))
        
        for file_path in log_files:
            try:
                mtime = datetime.datetime.fromtimestamp(os.path.getmtime(file_path))
                if mtime < cutoff_date:
                    os.remove(file_path)
                    print(f"[LOGGER] Purged old log file: {os.path.basename(file_path)}")
            except Exception as e:
                print(f"[LOGGER] Failed to delete old log {file_path}: {e}")
    except Exception as exc:
        print(f"[LOGGER] Error during log retention cleanup: {exc}")


def log_error(err: Union[DocumentError, Exception], context_info: str = "") -> str:
    """
    Appends an error entry to today's log file.
    
    Returns:
        The formatted log string.
    """
    cleanup_old_logs()
    log_dir = get_log_dir()
    today_str = datetime.datetime.now().strftime("%Y-%m-%d")
    log_path = os.path.join(log_dir, f"{today_str}.log")

    if isinstance(err, DocumentError):
        entry_text = err.to_log_string()
    else:
        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        tb_str = "".join(traceback.format_exception(type(err), err, err.__traceback__))
        entry_text = f"Time: {now_str}\nException: {type(err).__name__}: {err}\nDetail:\n{tb_str}"

    if context_info:
        entry_text = f"Context: {context_info}\n" + entry_text

    full_entry = f"========================================\n{entry_text}\n========================================\n\n"

    try:
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(full_entry)
    except Exception as e:
        print(f"[LOGGER] Unable to write to log file {log_path}: {e}")

    return entry_text


def log_info(msg: str):
    """Appends an info entry to today's log file."""
    log_dir = get_log_dir()
    today_str = datetime.datetime.now().strftime("%Y-%m-%d")
    log_path = os.path.join(log_dir, f"{today_str}.log")
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    entry = f"[{now_str}] [INFO] {msg}\n"
    try:
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(entry)
    except Exception:
        pass


class _TeeStream:
    """Thread-safe stream wrapper duplicating stdout/stderr to output.log."""

    def __init__(self, original_stream, log_file):
        self._original = original_stream
        self._log_file = log_file
        self.encoding = getattr(original_stream, "encoding", "utf-8") or "utf-8"

    def write(self, data: str) -> int:
        if not data:
            return 0
        with _SESSION_LOCK:
            if self._original is not None:
                try:
                    self._original.write(data)
                except Exception:
                    pass
            if self._log_file is not None:
                try:
                    self._log_file.write(data)
                    self._log_file.flush()
                except Exception:
                    pass
        return len(data)

    def flush(self):
        with _SESSION_LOCK:
            if self._original is not None:
                try:
                    self._original.flush()
                except Exception:
                    pass
            if self._log_file is not None:
                try:
                    self._log_file.flush()
                except Exception:
                    pass

    def isatty(self) -> bool:
        if self._original is not None:
            try:
                return bool(self._original.isatty())
            except Exception:
                pass
        return False

    def fileno(self) -> int:
        if self._original is not None:
            return self._original.fileno()
        raise OSError("Stream has no underlying file descriptor")


def setup_session_logging(max_bytes: int = 5 * 1024 * 1024) -> Optional[str]:
    """
    Redirects stdout, stderr, and Python root logging to `<log_dir>/output.log`
    while preserving console output when a terminal is attached.
    Safe for PyInstaller GUI builds where sys.stdout/sys.stderr may be None.
    """
    global _SESSION_LOGGING_INITIALIZED, _SESSION_LOG_FILE
    if _SESSION_LOGGING_INITIALIZED:
        return os.path.join(get_log_dir(), "output.log")

    try:
        log_dir = get_log_dir()
        log_path = os.path.join(log_dir, "output.log")

        # Rotate output.log if it grows beyond max_bytes
        if os.path.exists(log_path) and os.path.getsize(log_path) > max_bytes:
            backup_path = log_path + ".1"
            try:
                if os.path.exists(backup_path):
                    os.remove(backup_path)
                os.replace(log_path, backup_path)
            except Exception:
                pass

        _SESSION_LOG_FILE = open(log_path, "a", encoding="utf-8", errors="replace")
        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        _SESSION_LOG_FILE.write(f"\n=== DocConvert Session Started: {now_str} ===\n")
        _SESSION_LOG_FILE.flush()

        sys.stdout = _TeeStream(sys.stdout, _SESSION_LOG_FILE)
        sys.stderr = _TeeStream(sys.stderr, _SESSION_LOG_FILE)

        root_logger = logging.getLogger()
        if not root_logger.handlers:
            logging.basicConfig(
                level=logging.INFO,
                format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
                stream=sys.stdout,
            )
        else:
            handler = logging.StreamHandler(sys.stdout)
            handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
            root_logger.addHandler(handler)

        _SESSION_LOGGING_INITIALIZED = True
        print(f"[LOGGER] Session output logging initialized: {log_path}")
        return log_path
    except Exception as e:
        try:
            print(f"[LOGGER] Failed to initialize session output.log: {e}")
        except Exception:
            pass
        return None
