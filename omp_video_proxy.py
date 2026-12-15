"""Low-size proxy files for the video preview.

A video preview is drawn in a small box on screen. Decoding and scaling a 4K
source for every preview frame is slow. This module makes one small copy of a
source file with ffmpeg, keeps it in the app data folder and reuses it for
every preview frame afterwards.

The proxy is only used for previews. Exports always read the full source.
The work runs in a background thread, so the first preview draws from the full
source at once and the proxy is picked up on a later preview draw.
"""

import hashlib
import os
import shutil
import subprocess
import sys
import threading
import time

# A switch for tests and for a user who wants the full source every time.
PREVIEW_PROXIES = {"on": True}

# Proxy sizes, in pixels along the long side. The smallest size that is still
# larger than the preview box and clearly smaller than the source is picked.
PROXY_STEPS = (480, 720, 960, 1280)

# A source is only copied when its long side is at least this many pixels ...
MIN_SOURCE_LONG_SIDE = 1280
# ... and at least 1.5 times the long side of the picture on screen.
MIN_SHRINK_RATIO = 1.5

_LOCK = threading.Lock()
_PENDING = set()
_FAILED = set()
_THREADS = []


def log_error(context, exc=None):
    """Write an error to the app log when omp_support is there. Never raises."""
    try:
        import omp_support
        omp_support.log_error(context, exc)
    except Exception:
        pass


def cache_folder():
    """The folder that holds the proxy files."""
    try:
        import omp_support
        base = omp_support.data_folder()
    except Exception:
        base = os.path.join(os.path.expanduser("~"), "OmniPixel")
    folder = os.path.join(base, "cache", "video proxies")
    try:
        os.makedirs(folder, exist_ok=True)
    except OSError:
        pass
    return folder


def _find_ffmpeg():
    """An ffmpeg program, or an empty text when there is none."""
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg
        path = imageio_ffmpeg.get_ffmpeg_exe()
        if path and os.path.exists(path):
            return path
    except Exception:
        pass
    return ""


def choose_side(source_width, source_height, render_width, render_height):
    """The proxy long side for a preview box, or None when no proxy helps."""
    try:
        sw, sh = int(source_width), int(source_height)
        rw, rh = int(render_width), int(render_height)
    except (TypeError, ValueError):
        return None
    if sw <= 0 or sh <= 0 or rw <= 0 or rh <= 0:
        return None
    source_long = max(sw, sh)
    render_long = max(rw, rh)
    if source_long < MIN_SOURCE_LONG_SIDE:
        return None
    for side in PROXY_STEPS:
        if side >= render_long and source_long >= side * MIN_SHRINK_RATIO:
            return side
    return None


def proxy_dimensions(source_width, source_height, side):
    """The even width and height of the proxy file.

    The short side is rounded to an even number of pixels first, then the
    long side follows the true aspect ratio. That keeps the picture in the
    same place as the full source when the preview crops it to fit.
    """
    sw, sh = max(1, int(source_width)), max(1, int(source_height))
    source_long = max(sw, sh)
    scale = float(side) / float(source_long)
    if sw >= sh:
        height = max(2, int(round(sh * scale / 2.0)) * 2)
        width = max(2, int(round(height * (sw / float(sh)) / 2.0)) * 2)
    else:
        width = max(2, int(round(sw * scale / 2.0)) * 2)
        height = max(2, int(round(width * (sh / float(sw)) / 2.0)) * 2)
    return min(sw, width), min(sh, height)


def proxy_path(source, side):
    """The cache path for one source file at one size."""
    source = os.path.abspath(str(source))
    try:
        stat = os.stat(source)
        stamp = (int(stat.st_mtime_ns), int(stat.st_size))
    except OSError:
        stamp = (0, 0)
    key = "%s|%d|%d|%d" % (source.lower(), stamp[0], stamp[1], int(side))
    digest = hashlib.sha1(key.encode("utf-8", "ignore")).hexdigest()[:20]
    return os.path.join(cache_folder(), "proxy_%s.mp4" % digest)


def _valid_proxy(path, want_w, want_h, expected_count):
    """True when the file opens and has the right size and frame count."""
    try:
        if not os.path.isfile(path) or os.path.getsize(path) <= 0:
            return False
        import cv2
        cap = cv2.VideoCapture(path)
        try:
            if not cap.isOpened():
                return False
            width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
            height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
            count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        finally:
            try:
                cap.release()
            except Exception:
                pass
        if abs(width - int(want_w)) > 2 or abs(height - int(want_h)) > 2:
            return False
        if expected_count and expected_count > 0:
            if count <= 0 or abs(count - int(expected_count)) > 0:
                return False
        return True
    except Exception:
        return False


def _run_ffmpeg(command, timeout=1800):
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        run = subprocess.run(command, capture_output=True, text=True,
                             timeout=timeout, creationflags=flags)
        return run.returncode == 0
    except Exception:
        return False


def _make_proxy(source, target, want_w, want_h, expected_count, ffmpeg):
    """Make one proxy file and put it at its cache path. True on success."""
    folder = os.path.dirname(target)
    try:
        os.makedirs(folder, exist_ok=True)
    except OSError:
        return False
    tmp = os.path.join(
        folder, "%s.%d.%d.tmp.mp4"
        % (os.path.basename(target)[:-4], os.getpid(), threading.get_ident()))
    base = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-nostdin",
            "-i", str(source), "-an",
            "-vf", "scale=%d:%d:flags=bicubic" % (want_w, want_h),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-pix_fmt", "yuv420p"]
    made = _run_ffmpeg(base + ["-fps_mode", "passthrough", tmp])
    if not made:
        try:
            if os.path.isfile(tmp):
                os.remove(tmp)
        except OSError:
            pass
        # An older ffmpeg has no -fps_mode. Try the plain command.
        made = _run_ffmpeg(base + [tmp])
    if not made or not _valid_proxy(tmp, want_w, want_h, expected_count):
        try:
            if os.path.isfile(tmp):
                os.remove(tmp)
        except OSError:
            pass
        return False
    try:
        os.replace(tmp, target)
        return True
    except OSError as exc:
        log_error("Could not move the video proxy into place", exc)
        try:
            if os.path.isfile(tmp):
                os.remove(tmp)
        except OSError:
            pass
        return False


def _build_in_background(source, target, want_w, want_h, expected_count,
                         ffmpeg):
    try:
        ok = _make_proxy(source, target, want_w, want_h, expected_count,
                         ffmpeg)
        if not ok:
            with _LOCK:
                _FAILED.add(target)
    except Exception as exc:
        log_error("Video proxy failed for %s" % source, exc)
        with _LOCK:
            _FAILED.add(target)
    finally:
        with _LOCK:
            _PENDING.discard(target)


def _start_builder(source, target, want_w, want_h, expected_count, ffmpeg):
    thread = threading.Thread(
        target=_build_in_background,
        args=(source, target, want_w, want_h, expected_count, ffmpeg),
        name="omp-video-proxy", daemon=True)
    with _LOCK:
        _PENDING.add(target)
    thread.start()
    with _LOCK:
        _THREADS.append(thread)
        # Drop finished threads from the list.
        _THREADS[:] = [item for item in _THREADS if item.is_alive()]


def proxy_for_preview(source, render_size, source_width=None,
                      source_height=None, expected_count=0, ffmpeg="",
                      background=True):
    """The proxy path to use now, or None while it is being made.

    source_width and source_height are the full source size. expected_count is
    the frame count of the source, or 0 when unknown. With background=False
    the proxy is made on this thread (for tests and command line tools).
    """
    if not PREVIEW_PROXIES["on"] or not source:
        return None
    source = str(source)
    if not os.path.isfile(source):
        return None
    try:
        rw, rh = int(render_size[0]), int(render_size[1])
    except (TypeError, ValueError, IndexError):
        return None
    if not source_width or not source_height:
        return None
    side = choose_side(source_width, source_height, rw, rh)
    if not side:
        return None
    target = proxy_path(source, side)
    if os.path.isfile(target) and os.path.getsize(target) > 0:
        return target
    want_w, want_h = proxy_dimensions(source_width, source_height, side)
    ffmpeg = ffmpeg or _find_ffmpeg()
    if not ffmpeg:
        return None
    if not background:
        # Make it here and now.
        ok = _make_proxy(source, target, want_w, want_h, expected_count,
                         ffmpeg)
        if not ok:
            with _LOCK:
                _FAILED.add(target)
        if os.path.isfile(target) and os.path.getsize(target) > 0:
            return target
        return None
    with _LOCK:
        if target in _PENDING or target in _FAILED:
            return None
        _PENDING.add(target)
    _start_builder(source, target, want_w, want_h, expected_count, ffmpeg)
    return None


def wait_for_proxies(timeout=30.0):
    """Wait for proxy jobs that are running. True when all have ended."""
    deadline = time.monotonic() + max(0.0, float(timeout))
    while True:
        with _LOCK:
            threads = [item for item in _THREADS if item.is_alive()]
        if not threads:
            return True
        left = deadline - time.monotonic()
        if left <= 0:
            return False
        threads[0].join(min(0.1, left))


def clear_session_memory():
    """Forget failed and pending paths. Used by tests."""
    with _LOCK:
        _FAILED.clear()
        _PENDING.clear()
        _THREADS[:] = []
