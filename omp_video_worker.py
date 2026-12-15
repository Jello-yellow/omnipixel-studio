"""Worker process for video export frames.

The parent process starts a small pool of these workers. Each worker loads the
app's video project code once, builds a copy of the project from a dictionary
and draws frames on request. The parent writes the frames in order.

This module only imports the Python standard library at the top, so starting
it is cheap. The app module is loaded inside ``initialize`` after the offscreen
Qt setting is in place.
"""

import importlib.util
import os
import sys
import threading

_WORKER = {"mod": None, "project": None, "lock": None}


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
