"""Small shared helpers: an app log, and crash-safe file writes.

These helpers have no windows and no heavy imports, so any part of the app can
use them: the main window, the worker threads, the audio modules and the 3D
tools.

The log goes to ``<OmniPixel data folder>/logs/app.log``. A worker thread that
hits an error writes the full trace there instead of dropping it.
"""

from __future__ import annotations

import logging
import os
import shutil
import threading
import time
import traceback
from typing import Any, Optional, Union

PathLike = Union[str, os.PathLike[str]]

DATA_FOLDER_NAME = "OmniPixel"
_LOG_LOCK = threading.RLock()
_LOGGER = {"obj": None}


def data_folder() -> str:
    """The one folder that holds the app's own data."""
    folder = os.path.join(os.path.expanduser("~"), DATA_FOLDER_NAME)
    try:
        os.makedirs(folder, exist_ok=True)
    except OSError:
        fallback = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        folder = os.path.join(fallback, DATA_FOLDER_NAME)
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError:
            pass
    return folder


def log_path() -> str:
    """The path of the app log file."""
    return os.path.join(data_folder(), "logs", "app.log")


def get_logger() -> logging.Logger:
    """The app logger. One rotating text file, never raises."""
    with _LOG_LOCK:
        if _LOGGER["obj"] is not None:
            return _LOGGER["obj"]
        logger = logging.getLogger("omnipixel")
        logger.setLevel(logging.INFO)
        logger.propagate = False
        try:
            path = log_path()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            # Keep the log small: one old copy is enough for a bug report.
            try:
                if os.path.getsize(path) > 2 * 1024 * 1024:
                    old = path + ".1"
                    if os.path.exists(old):
                        os.remove(old)
                    os.replace(path, old)
            except OSError:
                pass
            handler = logging.FileHandler(path, encoding="utf-8")
            handler.setFormatter(logging.Formatter(
                "%(asctime)s %(levelname)s [%(threadName)s] %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S"))
            logger.addHandler(handler)
        except Exception:
            logger.addHandler(logging.NullHandler())
        _LOGGER["obj"] = logger
        return logger


def log_error(context: str, exc: Optional[BaseException] = None) -> None:
    """Write one error and its traceback to the app log. Never raises."""
    try:
        logger = get_logger()
        if exc is None:
            logger.error("%s\n%s", context, traceback.format_exc().rstrip())
        else:
            logger.error("%s: %s: %s\n%s", context, type(exc).__name__, exc,
                         "".join(traceback.format_exception(
                             type(exc), exc, exc.__traceback__)).rstrip())
    except Exception:
        pass


def log_info(context: str) -> None:
    """Write one line of information to the app log. Never raises."""
    try:
        get_logger().info("%s", context)
    except Exception:
        pass


def _temp_name(path):
    """A free temp name beside the target, so the replace is on one disk."""
    folder = os.path.dirname(os.path.abspath(path))
    base = os.path.basename(path)
    return os.path.join(folder, ".%s.%d.%d.tmp" % (
        base, os.getpid(), int(time.time() * 1e6) % 1000000))


def atomic_write_bytes(path: PathLike, data: bytes) -> str:
    """Write bytes so the old file stays whole if the write is cut off."""
    path = os.fspath(path)
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    tmp = _temp_name(path)
    try:
        with open(tmp, "wb") as handle:
            handle.write(data)
            handle.flush()
            try:
                os.fsync(handle.fileno())
            except OSError:
                pass
        os.replace(tmp, path)
        return path
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def atomic_write_text(path: PathLike, text: str,
                      encoding: str = "utf-8") -> str:
    """Write text so the old file stays whole if the write is cut off."""
    return atomic_write_bytes(path, str(text).encode(encoding))


class _AtomicHandle:
    """A temporary file that takes the target name when it closes well."""

    def __init__(self, path: PathLike) -> None:
        self.path = os.fspath(path)
        folder = os.path.dirname(os.path.abspath(self.path))
        os.makedirs(folder, exist_ok=True)
        self.tmp = _temp_name(self.path)
        self.handle = open(self.tmp, "wb")

    def __enter__(self):
        return self.handle

    def __exit__(self, exc_type, exc, tb):
        try:
            if exc_type is None:
                self.handle.flush()
                try:
                    os.fsync(self.handle.fileno())
                except OSError:
                    pass
        finally:
            try:
                self.handle.close()
            except Exception:
                pass
        if exc_type is None:
            try:
                os.replace(self.tmp, self.path)
                return False
            except Exception:
                # The save did not happen. Remove the temp file and tell the
                # caller, so a failed save is never reported as a success.
                try:
                    os.remove(self.tmp)
                except OSError:
                    pass
                raise
        try:
            os.remove(self.tmp)
        except OSError:
            pass
        return False


def atomic_binary_file(path: PathLike) -> _AtomicHandle:
    """Open a binary temp file; it replaces ``path`` only when the block ends."""
    return _AtomicHandle(path)


def atomic_json_dump(path: PathLike, data: Any, indent: int = 2) -> str:
    """Write JSON to a file in a crash-safe way."""
    import json
    text = json.dumps(data, indent=indent)
    return atomic_write_text(path, text)


def copy_file_atomic(source: PathLike, target: PathLike) -> str:
    """Copy one file over another in a crash-safe way."""
    target = os.fspath(target)
    folder = os.path.dirname(os.path.abspath(target))
    os.makedirs(folder, exist_ok=True)
    tmp = _temp_name(target)
    try:
        shutil.copyfile(source, tmp)
        os.replace(tmp, target)
        return target
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise

