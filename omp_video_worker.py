"""Worker processes for video export frames.

Source runs use ``ProcessPoolExecutor`` with ``initialize`` and ``render_frame``.
A built app cannot load the app from a .py path. It starts the exe again with
``--omp-video-worker`` and talks to each small worker over a loopback socket.
The parent still writes every frame in order.
"""

import concurrent.futures
import importlib.util
import os
import pickle
import queue
import secrets
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time

_WORKER = {"mod": None, "project": None, "lock": None}

_FRAME_HEADER = struct.Struct(">qdii")
_REPLY_HEADER = struct.Struct(">BQ")
_MAX_FRAME_BYTES = 512 * 1024 * 1024


def initialize(main_path, project_data, project_fps):
    """Start one worker: load the app module and build the project copy."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    # Frame work does not use the graphics card maths, and loading PyTorch
    # in every worker would cost seconds and hundreds of megabytes. Stop the
    # app module from importing it in a child process.
    sys.modules.setdefault("torch", None)
    root = os.path.dirname(os.path.abspath(main_path))
    if root and root not in sys.path:
        sys.path.insert(0, root)
    spec = importlib.util.spec_from_file_location(
        "omp_video_worker_main", main_path)
    if spec is None or spec.loader is None:
        raise RuntimeError("Cannot load the app module for frame export.")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    # One worker already uses every core for its own resize work. Keep the
    # nested OpenCV thread pools small so workers do not fight each other.
    try:
        module.cv2.setNumThreads(1)
    except Exception:
        pass
    project = module.VideoProject.from_dict(project_data)
    _WORKER["mod"] = module
    _WORKER["project"] = project
    _WORKER["fps"] = float(project_fps or project.fps or 30.0)
    _WORKER["lock"] = threading.Lock()
    return os.getpid()


def render_frame(index, fps, width, height):
    """Draw one export frame and return it as an RGB uint8 array."""
    project = _WORKER["project"]
    if project is None:
        raise RuntimeError("The frame worker was not started.")
    lock = _WORKER["lock"]
    if lock is None:
        lock = threading.Lock()
    with lock:
        project_frame = int(index * project.fps / float(fps))
        return project.render_frame(project_frame,
                                    (int(width), int(height)))


def worker_pid():
    """The number of this worker process."""
    return os.getpid()


def _recv_exact(conn, size, allow_eof=False):
    chunks = []
    got = 0
    while got < size:
        try:
            part = conn.recv(size - got)
        except (ConnectionError, OSError) as exc:
            if allow_eof and got == 0:
                return None
            raise ConnectionError("The frame worker connection closed.") from exc
        if not part:
            if allow_eof and got == 0:
                return None
            raise ConnectionError("The frame worker connection closed.")
        chunks.append(part)
        got += len(part)
    return b"".join(chunks)


def _serve_worker(conn, project, fps):
    while True:
        header = _recv_exact(conn, _FRAME_HEADER.size, allow_eof=True)
        if header is None:
            return
        index, request_fps, width, height = _FRAME_HEADER.unpack(header)
        width = int(width)
        height = int(height)
        try:
            if width <= 0 or height <= 0 or width > 16384 or height > 16384:
                raise ValueError("Bad frame size.")
            project_frame = int(index * project.fps / float(request_fps))
            rgb = project.render_frame(project_frame, (width, height))
            import numpy as np
            data = np.ascontiguousarray(rgb, dtype=np.uint8).tobytes()
            if len(data) > _MAX_FRAME_BYTES:
                raise RuntimeError("The frame is too large for a worker reply.")
            conn.sendall(_REPLY_HEADER.pack(0, len(data)) + data)
        except Exception as exc:
            text = ("%s: %s" % (type(exc).__name__, exc)).encode(
                "utf-8", "replace")
            try:
                conn.sendall(_REPLY_HEADER.pack(1, len(text)) + text)
            except Exception:
                return


def run_worker_process(argv, project_class):
    """Run one frozen-exe worker started with ``--omp-video-worker``."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    sys.modules.setdefault("torch", None)
    try:
        position = argv.index("--omp-video-worker")
        args = argv[position + 1:position + 4]
    except ValueError:
        raise RuntimeError("The video worker flag is missing.")
    if len(args) < 3:
        raise RuntimeError("The video worker arguments are missing.")
    job_path, port_text, token_text = args
    with open(job_path, "rb") as handle:
        job = pickle.load(handle)
    project = project_class.from_dict(job.get("project") or {})
    fps = float(job.get("fps") or getattr(project, "fps", 30.0) or 30.0)
    try:
        import cv2
        cv2.setNumThreads(1)
    except Exception:
        pass
    port = int(port_text)
    token = token_text.encode("ascii")
    with socket.create_connection(("127.0.0.1", port), timeout=60.0) as conn:
        conn.sendall(token)
        ack = _recv_exact(conn, 1)
        if ack != b"K":
            raise RuntimeError("The video worker handshake failed.")
        conn.settimeout(None)
        _serve_worker(conn, project, fps)
    return 0


class _FrozenWorker:
    """One worker process and the thread that sends its frames."""

    def __init__(self, proc, conn):
        self.proc = proc
        self.conn = conn
        self.jobs = queue.Queue()
        self.alive = True
        self.thread = threading.Thread(target=self._run,
                                       name="omp-frame-worker", daemon=True)
        self.thread.start()

    def submit(self, index, fps, width, height):
        future = concurrent.futures.Future()
        if not self.alive:
            future.set_exception(RuntimeError("A video frame worker stopped."))
            return future
        self.jobs.put((int(index), float(fps), int(width), int(height), future))
        return future

    def _fail_waiting(self, message):
        while True:
            try:
                job = self.jobs.get_nowait()
            except queue.Empty:
                break
            if job is not None and not job[4].done():
                job[4].set_exception(RuntimeError(message))

    def _run(self):
        try:
            while True:
                job = self.jobs.get()
                if job is None:
                    return
                index, fps, width, height, future = job
                if future.cancelled():
                    continue
                try:
                    self.conn.sendall(_FRAME_HEADER.pack(
                        index, fps, width, height))
                    reply = _recv_exact(self.conn, _REPLY_HEADER.size)
                    status, length = _REPLY_HEADER.unpack(reply)
                    if length > _MAX_FRAME_BYTES:
                        raise RuntimeError("The worker reply is too large.")
                    data = _recv_exact(self.conn, length)
                    if status != 0:
                        raise RuntimeError(
                            data.decode("utf-8", "replace")
                            or "The video frame worker failed.")
                    import numpy as np
                    frame = np.frombuffer(data, dtype=np.uint8).reshape(
                        (height, width, 3)).copy()
                    if not future.done():
                        future.set_result(frame)
                except Exception as exc:
                    if not future.done():
                        future.set_exception(exc)
                    self._fail_waiting("A video frame worker stopped.")
                    return
        finally:
            self.alive = False
            try:
                self.conn.close()
            except Exception:
                pass


class FrozenWorkerPool:
    """Small pool of worker processes for the built exe (and tests)."""

    def __init__(self, count, project_data, project_fps, timeout=240.0):
        self._count = max(1, int(count))
        self._processes = {}
        self._workers = []
        self._conns = []
        self._next = 0
        self._closed = False
        fd, job_path = tempfile.mkstemp(prefix="omp_video_job_",
                                        suffix=".pkl")
        try:
            with os.fdopen(fd, "wb") as handle:
                pickle.dump({"project": project_data,
                             "fps": float(project_fps)}, handle,
                            protocol=pickle.HIGHEST_PROTOCOL)
            listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                listener.bind(("127.0.0.1", 0))
                listener.listen(self._count)
                port = listener.getsockname()[1]
                token = secrets.token_hex(16).encode("ascii")
                procs = []
                try:
                    for slot in range(self._count):
                        proc = subprocess.Popen(
                            self._worker_command(job_path, port, token),
                            stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            env=self._worker_env(),
                            creationflags=self._creation_flags())
                        self._processes[slot] = proc
                        procs.append(proc)
                    listener.settimeout(1.0)
                    deadline = time.monotonic() + float(timeout)
                    while len(self._conns) < self._count:
                        if time.monotonic() > deadline:
                            raise RuntimeError(
                                "Video frame workers did not start in time.")
                        for proc in procs:
                            if proc.poll() is not None:
                                raise RuntimeError(
                                    "A video frame worker stopped before it "
                                    "connected (code %s)." % proc.returncode)
                        try:
                            conn, _address = listener.accept()
                        except socket.timeout:
                            continue
                        try:
                            conn.settimeout(30.0)
                            got = _recv_exact(conn, len(token))
                        except Exception:
                            conn.close()
                            continue
                        if got != token:
                            conn.close()
                            continue
                        try:
                            conn.sendall(b"K")
                            conn.settimeout(None)
                        except Exception:
                            conn.close()
                            continue
                        self._conns.append(conn)
                    for proc, conn in zip(procs, self._conns):
                        self._workers.append(_FrozenWorker(proc, conn))
                except Exception:
                    for proc in procs:
                        try:
                            if proc.poll() is None:
                                proc.terminate()
                        except Exception:
                            pass
                    for conn in self._conns:
                        try:
                            conn.close()
                        except Exception:
                            pass
                    raise
            finally:
                listener.close()
        finally:
            try:
                os.unlink(job_path)
            except OSError:
                pass

    def _worker_command(self, job_path, port, token):
        args = ["--omp-video-worker", job_path, str(port),
                token.decode("ascii")]
        if getattr(sys, "frozen", False):
            return [sys.executable] + args
        main_script = os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "omnipixel-v5.py")
        if not os.path.isfile(main_script):
            raise RuntimeError("Cannot find omnipixel-v5.py for a worker.")
        return [sys.executable, main_script] + args

    @staticmethod
    def _worker_env():
        env = os.environ.copy()
        env["QT_QPA_PLATFORM"] = "offscreen"
        return env

    @staticmethod
    def _creation_flags():
        if os.name == "nt":
            return getattr(subprocess, "CREATE_NO_WINDOW", 0)
        return 0

    def submit(self, index, fps, width, height):
        if self._closed or not self._workers:
            raise RuntimeError("The video frame pool is closed.")
        worker = self._workers[self._next % len(self._workers)]
        self._next += 1
        return worker.submit(index, fps, width, height)

    def shutdown(self, wait=True, cancel_futures=False):
        if self._closed:
            return
        self._closed = True
        for worker in self._workers:
            if cancel_futures:
                while True:
                    try:
                        job = worker.jobs.get_nowait()
                    except queue.Empty:
                        break
                    if job is not None and not job[4].done():
                        job[4].cancel()
            try:
                worker.jobs.put(None)
            except Exception:
                pass
        if wait:
            for worker in self._workers:
                worker.thread.join(timeout=5.0)
                try:
                    worker.conn.close()
                except Exception:
                    pass
            for worker in self._workers:
                try:
                    worker.proc.wait(timeout=5.0)
                except Exception:
                    pass
        else:
            for worker in self._workers:
                try:
                    worker.conn.close()
                except Exception:
                    pass
        for worker in self._workers:
            try:
                if worker.proc.poll() is None:
                    worker.proc.terminate()
            except Exception:
                pass
