"""Keep one FreeCAD console process alive between jobs.

FreeCAD starts slowly. Running ``FreeCADCmd.exe`` for each Exact Solid or
Open in FreeCAD click pays that start cost again and again. This module starts
one worker for each FreeCAD command and sends it jobs through small files in a
private temp folder. The worker is restarted if it stops, and every failure
falls back to the old one-shot ``subprocess.run`` path, so the app still works
when a worker cannot run.

Public API:
    run_freecad(command, script_text, timeout=280) -> FreeCADResult
    shutdown_freecad_workers()
    reset_pool_state()          (for checks and tests)
    pool_supported(command)

Set ``OMNIPIXEL_FREECAD_POOL=0`` to turn the worker off. Set it to ``1`` to
force the worker for any command (used by checks with Python as the command).
"""

import atexit
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time

# How long the first start of a worker may take before we give up on it.
READY_TIMEOUT = 45.0
# How often the parent and the worker look at the handshake files.
POLL_SECONDS = 0.02

_LOCK = threading.RLock()
_SESSIONS = {}
_DISABLED = set()


class FreeCADResult:
    """The same three fields ``subprocess.run`` gives the callers."""

    def __init__(self, returncode=0, stdout="", stderr="", pooled=False):
        self.returncode = int(returncode)
        self.stdout = stdout or ""
        self.stderr = stderr or ""
        self.pooled = bool(pooled)

    @property
    def ok(self):
        return self.returncode == 0


def _argv(command):
    """The command as a list, or an empty list when there is none."""
    if not command:
        return []
    if isinstance(command, (list, tuple)):
        return [str(part) for part in command]
    return [str(command)]


def _env_wanted():
    value = os.environ.get("OMNIPIXEL_FREECAD_POOL", "").strip().lower()
    if value in ("0", "off", "no", "false"):
        return False
    if value in ("1", "on", "yes", "true", "force"):
        return True
    return None


def pool_supported(command):
    """True when this command should use the kept-alive worker."""
    argv = _argv(command)
    if not argv:
        return False
    wanted = _env_wanted()
    if wanted is False:
        return False
    if wanted is True:
        return True
    base = os.path.basename(argv[0]).lower()
    # Only the real FreeCAD console program speaks the worker protocol.
    # A faked command in a check (a Python list like [python, stub.py]) keeps
    # the old one-shot path.
    return base in ("freecadcmd.exe", "freecadcmd")


_SERVER_TEMPLATE = r'''# OmniPixel FreeCAD worker. Runs one job script at a time from files.
import io
import json
import os
import sys
import time
import traceback

BASE = __BASE__
JOB = os.path.join(BASE, "job.py")
CLAIMED = os.path.join(BASE, "running.py")
RESULT = os.path.join(BASE, "result.json")
READY = os.path.join(BASE, "ready")
STOP = os.path.join(BASE, "stop")


def _write(name, text):
    tmp = name + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.replace(tmp, name)


try:
    _write(READY, str(os.getpid()))
except Exception:
    pass

while True:
    if os.path.exists(STOP):
        break
    if not os.path.exists(JOB):
        time.sleep(0.02)
        continue
    try:
        os.replace(JOB, CLAIMED)
    except OSError:
        time.sleep(0.02)
        continue
    try:
        with open(CLAIMED, "r", encoding="utf-8") as handle:
            source = handle.read()
    except Exception as exc:
        _write(RESULT, json.dumps({"returncode": 1,
                                   "output": "The job file was not read: %s" % exc}))
        continue
    buf = io.StringIO()
    code = 0
    old_out, old_err = sys.stdout, sys.stderr
    sys.stdout = buf
    sys.stderr = buf
    try:
        scope = {"__name__": "__main__", "__file__": CLAIMED}
        exec(compile(source, "<omnipixel-job>", "exec"), scope)
    except SystemExit as exc:
        try:
            code = int(exc.code or 0)
        except Exception:
            code = 1
        if code:
            buf.write("\nThe FreeCAD script stopped with code %s.\n" % code)
    except BaseException:
        code = 1
        buf.write("\n" + traceback.format_exc())
    finally:
        sys.stdout, sys.stderr = old_out, old_err
    try:
        _write(RESULT, json.dumps({"returncode": code,
                                   "output": buf.getvalue()}))
    except Exception:
        pass
'''


def _write_atomic(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        handle.write(text)
        handle.flush()
        try:
            os.fsync(handle.fileno())
        except OSError:
            pass
    os.replace(tmp, path)


class _Worker:
    """One kept-alive FreeCAD console process and its job folder."""

    def __init__(self, argv):
        self.argv = list(argv)
        self.base = tempfile.mkdtemp(prefix="omp_fc_pool_")
        self.result_path = os.path.join(self.base, "result.json")
        self.job_path = os.path.join(self.base, "job.py")
        self.ready_path = os.path.join(self.base, "ready")
        self.stop_path = os.path.join(self.base, "stop")
        self.log_path = os.path.join(self.base, "worker.log")
        self.log_handle = None
        self.proc = None
        self.pid = None

    def start(self, timeout=READY_TIMEOUT):
        """Start the worker and wait for its ready file. True when ready."""
        server = os.path.join(self.base, "server.py")
        _write_atomic(server, _SERVER_TEMPLATE.replace(
            "__BASE__", repr(self.base)))
        flags = (getattr(subprocess, "CREATE_NO_WINDOW", 0)
                 if os.name == "nt" else 0)
        try:
            self.log_handle = open(self.log_path, "ab")
            self.proc = subprocess.Popen(
                self.argv + [server],
                stdin=subprocess.DEVNULL, stdout=self.log_handle,
                stderr=subprocess.STDOUT, creationflags=flags)
        except Exception:
            self.close()
            return False
        deadline = time.monotonic() + max(1.0, float(timeout))
        while time.monotonic() < deadline:
            if os.path.isfile(self.ready_path):
                try:
                    text = open(self.ready_path, "r", encoding="utf-8").read().strip()
                    self.pid = int(text)
                except Exception:
                    self.pid = self.proc.pid if self.proc else None
                return True
            if self.proc is not None and self.proc.poll() is not None:
                break
            time.sleep(POLL_SECONDS)
        self.close()
        return False

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def log_tail(self, limit=400):
        """The last lines of the worker's own output, for messages."""
        try:
            with open(self.log_path, "rb") as handle:
                handle.seek(0, os.SEEK_END)
                size = handle.tell()
                handle.seek(max(0, size - 4000))
                text = handle.read().decode("utf-8", "replace")
        except Exception:
            return ""
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        tail = " | ".join(lines[-3:])
        return tail[-limit:] if tail else ""

    def run(self, script, timeout):
        """Run one job. Returns (FreeCADResult, crashed)."""
        try:
            if os.path.exists(self.result_path):
                os.remove(self.result_path)
        except OSError:
            pass
        try:
            _write_atomic(self.job_path, script)
        except Exception as exc:
            return FreeCADResult(1, "", "The job file was not written: %s" % exc,
                                 pooled=True), True
        deadline = time.monotonic() + max(1.0, float(timeout))
        while True:
            if os.path.isfile(self.result_path):
                try:
                    with open(self.result_path, "r", encoding="utf-8") as handle:
                        data = json.load(handle)
                except Exception:
                    time.sleep(POLL_SECONDS)
                    continue
                return (FreeCADResult(int(data.get("returncode", 0)),
                                      str(data.get("output") or ""), "",
                                      pooled=True), False)
            if not self.alive():
                # The process ended before a result. It may have written one
                # just before it went away, so look once more.
                time.sleep(0.05)
                if os.path.isfile(self.result_path):
                    try:
                        with open(self.result_path, "r", encoding="utf-8") as handle:
                            data = json.load(handle)
                        return (FreeCADResult(int(data.get("returncode", 0)),
                                              str(data.get("output") or ""), "",
                                              pooled=True), False)
                    except Exception:
                        pass
                tail = self.log_tail()
                return FreeCADResult(-1, "", tail or "FreeCAD stopped.",
                                     pooled=True), True
            if time.monotonic() >= deadline:
                tail = self.log_tail()
                self.close(kill=True)
                return (FreeCADResult(-1, "", "FreeCAD took too long." +
                                      ((" " + tail) if tail else ""), pooled=True),
                        True)
            time.sleep(POLL_SECONDS)

    def close(self, kill=False):
        """Stop the worker and remove its temp folder. Never raises."""
        proc = self.proc
        self.proc = None
        if proc is not None:
            try:
                if kill:
                    # A timed-out job may be busy in FreeCAD, so stop it now.
                    if proc.poll() is None:
                        proc.kill()
                    try:
                        proc.wait(timeout=1.5)
                    except Exception:
                        pass
                else:
                    if proc.poll() is None:
                        try:
                            _write_atomic(self.stop_path, "stop")
                        except Exception:
                            pass
                        try:
                            proc.wait(timeout=1.5)
                        except Exception:
                            pass
                    if proc.poll() is None:
                        proc.terminate()
                        try:
                            proc.wait(timeout=1.0)
                        except Exception:
                            pass
                    if proc.poll() is None:
                        proc.kill()
                        try:
                            proc.wait(timeout=2.0)
                        except Exception:
                            pass
            except Exception:
                pass
        try:
            if self.log_handle is not None:
                self.log_handle.close()
        except Exception:
            pass
        self.log_handle = None
        if self.base:
            shutil.rmtree(self.base, ignore_errors=True)


def _one_shot(command, script_text, timeout, start_time=None):
    """Run FreeCAD the old way: one process for one script."""
    argv = _argv(command)
    folder = tempfile.mkdtemp(prefix="omp_freecad_job_")
    script_path = os.path.join(folder, "build.py")
    try:
        with open(script_path, "w", encoding="utf-8") as handle:
            handle.write(script_text)
        flags = (getattr(subprocess, "CREATE_NO_WINDOW", 0)
                 if os.name == "nt" else 0)
        left = max(1.0, float(timeout))
        if start_time is not None:
            left = max(1.0, float(timeout) - (time.monotonic() - start_time))
        run = subprocess.run(argv + [script_path], capture_output=True,
                             text=True, timeout=left, creationflags=flags)
        return FreeCADResult(run.returncode, run.stdout or "", run.stderr or "",
                             pooled=False)
    except subprocess.TimeoutExpired:
        return FreeCADResult(-1, "", "FreeCAD took too long.", pooled=False)
    except Exception as exc:
        return FreeCADResult(-1, "", "FreeCAD did not start: %s" % exc,
                             pooled=False)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _session_for(argv):
    """The live worker for this command, started on first use. Or None."""
    key = tuple(argv)
    if key in _DISABLED:
        return None
    worker = _SESSIONS.get(key)
    if worker is not None and worker.alive():
        return worker
    if worker is not None:
        worker.close()
        _SESSIONS.pop(key, None)
    worker = _Worker(argv)
    if not worker.start(READY_TIMEOUT):
        # This FreeCAD does not keep a script alive (or would not start).
        # Use the one-shot path for the rest of the session.
        _DISABLED.add(key)
        return None
    _SESSIONS[key] = worker
    return worker


def run_freecad(command, script_text, timeout=280):
    """Run one FreeCAD script, reusing a kept-alive worker when possible.

    Always returns a FreeCADResult. Never raises for a normal tool failure.
    """
    argv = _argv(command)
    if not argv:
        return FreeCADResult(-1, "", "FreeCAD command is empty.")
    timeout = max(1.0, float(timeout))
    if not pool_supported(command):
        return _one_shot(argv, script_text, timeout)
    started = time.monotonic()
    got_lock = _LOCK.acquire(timeout=timeout)
    if not got_lock:
        # Another job holds the worker too long. Do this one on its own.
        return _one_shot(argv, script_text, timeout)
    try:
        worker = _session_for(argv)
        if worker is not None:
            result, crashed = worker.run(script_text, timeout)
            if not crashed:
                return result
            # The worker died during the job. Drop it; try the old path once.
            try:
                worker.close()
            except Exception:
                pass
            _SESSIONS.pop(tuple(argv), None)
            if "took too long" in (result.stderr or "").lower():
                return result
            if result.stderr and "The job file was not written" in result.stderr:
                return result
            return _one_shot(argv, script_text, timeout, start_time=started)
        return _one_shot(argv, script_text, timeout, start_time=started)
    except Exception as exc:
        return _one_shot(argv, script_text, timeout, start_time=started) \
            if time.monotonic() - started < timeout - 1 else \
            FreeCADResult(-1, "", str(exc))
    finally:
        _LOCK.release()


def worker_info():
    """A small report about the live workers. Used by checks."""
    with _LOCK:
        return [{"argv": list(key), "pid": worker.pid,
                 "alive": worker.alive()}
                for key, worker in _SESSIONS.items()]


def reset_pool_state():
    """Stop every worker and clear the disabled list. For checks only."""
    shutdown_freecad_workers()
    with _LOCK:
        _DISABLED.clear()


def shutdown_freecad_workers():
    """Stop every worker and remove its temp folder. Never raises."""
    with _LOCK:
        for key, worker in list(_SESSIONS.items()):
            try:
                worker.close()
            except Exception:
                pass
        _SESSIONS.clear()


atexit.register(shutdown_freecad_workers)
