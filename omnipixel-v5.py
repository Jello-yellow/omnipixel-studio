import sys
import os
import glob
import hashlib
import io
import json
import copy
import re
import struct
import time
import shutil
import subprocess
import tempfile
import traceback
import urllib.request
import zipfile

# Let the maths libraries use every CPU core. This must happen before numpy and
# OpenCV load, because they read these values once, at import time.
CPU_CORES = os.cpu_count() or 4
for _thread_var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
                    "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_thread_var, str(CPU_CORES))

# Global crash catcher so double-clicking on Windows never closes the console silently
def handle_exception(exc_type, exc_value, exc_traceback):
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc_value, exc_traceback)
        return
    print("\n" + "=" * 60)
    print("OMNIPIXEL STUDIO STARTUP / RUNTIME ERROR:")
    print("=" * 60)
    traceback.print_exception(exc_type, exc_value, exc_traceback)
    print("=" * 60)
    input("\nPress Enter to close this window...")

sys.excepthook = handle_exception

try:
    import numpy as np
    import cv2
    from PIL import Image, ImageDraw, ImageFont
    from PIL import ImageCms
    from PyQt6.QtWidgets import (
        QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
        QLabel, QSlider, QPushButton, QFileDialog, QComboBox, QGroupBox,
        QScrollArea, QMessageBox, QCheckBox, QSizePolicy, QListWidget,
        QListWidgetItem, QColorDialog, QInputDialog, QButtonGroup, QTabWidget,
        QDialog, QDialogButtonBox, QRadioButton, QSpinBox, QDoubleSpinBox, QLineEdit,
        QFormLayout, QMenu, QGridLayout, QSplitter, QProgressBar, QDockWidget,
        QTimeEdit, QTabBar, QTextBrowser, QStackedWidget, QAbstractItemView,
    QTreeWidget, QTreeWidgetItem, QTableWidget, QTableWidgetItem, QToolButton,
    QFrame, QToolBar, QStatusBar, QStyledItemDelegate, QStyle,
    QStyleOptionViewItem
    )
    from PyQt6.QtCore import (Qt, QPoint, QRect, QRectF, QPointF, QSize, QTimer,
                              QThread, pyqtSignal, QEvent, QTime, QObject, QUrl)
    from PyQt6.QtGui import (
        QImage, QPixmap, QPainter, QPen, QColor, QFont, QBrush,         QAction, QActionGroup,
        QKeySequence, QPolygonF, QPainterPath, QIcon, QLinearGradient,
        QRadialGradient, QCursor, QTransform, QShortcut, QFontMetrics, QPalette,
        QDesktopServices
    )
    from PyQt6.QtSvg import QSvgRenderer
except ImportError as e:
    print(f"\nMissing required library: {e}")
    print("Please install dependencies by running:")
    print("pip install PyQt6 Pillow numpy opencv-python")
    input("\nPress Enter to exit...")
    sys.exit(1)


def setup_engine_speed():
    """Give OpenCV every CPU core, and the graphics card when a driver allows it."""
    info = {"cores": CPU_CORES, "threads": 1, "gpu": False}
    try:
        # OpenCV reads 0 as "no threads", so ask for one thread per core.
        cv2.setNumThreads(int(CPU_CORES))
        info["threads"] = int(cv2.getNumThreads())
    except Exception:
        pass
    try:
        if cv2.ocl.haveOpenCL():
            cv2.ocl.setUseOpenCL(True)
            info["gpu"] = bool(cv2.ocl.useOpenCL())
    except Exception:
        info["gpu"] = False
    return info


ENGINE_INFO = setup_engine_speed()


def detect_ram_bytes():
    """How much memory this computer has, with no extra library."""
    try:
        if sys.platform.startswith("win"):
            import ctypes

            class _Memory(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong),
                            ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong),
                            ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong),
                            ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong),
                            ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            status = _Memory()
            status.dwLength = ctypes.sizeof(_Memory)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return int(status.ullTotalPhys)
        return int(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES"))
    except Exception:
        return 0


RAM_BYTES = detect_ram_bytes()
RAM_GB = round(RAM_BYTES / (1024.0 ** 3), 1) if RAM_BYTES else 0.0


def setup_gpu_backend():
    """Look for a graphics card that PyTorch can drive. PyTorch is optional."""
    info = {"name": "none", "device": "cpu", "version": "", "ready": False,
            "torch": None}
    try:
        import torch
    except Exception:
        return info
    info["torch"] = torch
    info["version"] = str(getattr(torch, "__version__", ""))
    try:
        if torch.cuda.is_available():
            info["name"] = str(torch.cuda.get_device_name(0))
            info["device"] = "cuda"
            info["ready"] = True
        elif getattr(torch.backends, "mps", None) is not None and \
                torch.backends.mps.is_available():
            info["name"] = "Apple graphics"
            info["device"] = "mps"
            info["ready"] = True
    except Exception:
        info.update(name="none", device="cpu", ready=False)
    return info


GPU_INFO = setup_gpu_backend()
GPU_MIN_PIXELS = 2_000_000     # small pictures are quicker on the CPU
GPU_COLOUR_ON = {"on": True}
TONE_COLOUR_NEUTRAL = {
    "exposure": 0.0, "contrast": 1.0, "highlights": 0.0, "shadows": 0.0,
    "blacks": 0.0, "whites": 0.0, "gamma": 1.0, "temperature": 0.0,
    "tint": 0.0, "hue": 0.0, "saturation": 1.0, "vibrance": 0.0,
    "lightness": 0.0,
}


def gpu_tone_colour(img, p, min_pixels=None):
    """Do the tone and colour steps on the graphics card.

    Returns None when the CPU must do them. Only steps that need no OpenCV
    call run here, so a hue turn stays on the CPU.
    """
    if not GPU_COLOUR_ON["on"]:
        return None
    torch = GPU_INFO.get("torch")
    if torch is None or not GPU_INFO.get("ready"):
        return None
    if float(p["hue"]) != 0.0:
        return None
    limit = GPU_MIN_PIXELS if min_pixels is None else float(min_pixels)
    if img.shape[0] * img.shape[1] < limit:
        return None
    device = GPU_INFO["device"]
    try:
        t = torch.from_numpy(np.ascontiguousarray(img, dtype=np.float32)).to(device)
        grey = torch.tensor([0.299, 0.587, 0.114], device=device, dtype=t.dtype)
        with torch.no_grad():
            exposure = float(p["exposure"])
            if exposure != 0.0:
                t = t * (2.0 ** exposure)
            contrast = float(p["contrast"])
            if contrast != 1.0:
                t = (t - 0.5) * contrast + 0.5
            highlights, shadows = float(p["highlights"]), float(p["shadows"])
            if highlights != 0.0 or shadows != 0.0:
                lum = (torch.clamp(t, 0.0, 1.0)[:, :, :3] * grey).sum(dim=2,
                                                                      keepdim=True)
                if highlights != 0.0:
                    t = t + lum ** 2 * (highlights * 0.6)
                if shadows != 0.0:
                    t = t + (1.0 - lum) ** 2 * (shadows * 0.6)
            blacks = float(p["blacks"])
            if blacks != 0.0:
                point = blacks * 0.2
                t = (t - point) / max(1e-3, 1.0 - point)
            whites = float(p["whites"])
            if whites != 0.0:
                t = t / max(1e-3, 1.0 - whites * 0.2)
            gamma = float(p["gamma"])
            if gamma != 1.0:
                t = torch.clamp(t, 0.0, 1.0) ** (1.0 / max(0.05, gamma))
            temperature = float(p["temperature"])
            if temperature != 0.0:
                warm = temperature * 0.15
                t = torch.stack([t[:, :, 0] + warm, t[:, :, 1],
                                 t[:, :, 2] - warm], dim=2)
            tint = float(p["tint"])
            if tint != 0.0:
                t = torch.stack([t[:, :, 0], t[:, :, 1] - tint * 0.1,
                                 t[:, :, 2]], dim=2)
            saturation = float(p["saturation"])
            if saturation != 1.0:
                g = (t[:, :, :3] * grey).sum(dim=2, keepdim=True)
                t = g + (t - g) * saturation
            vibrance = float(p["vibrance"])
            if vibrance != 0.0:
                g = (t[:, :, :3] * grey).sum(dim=2, keepdim=True)
                clipped = torch.clamp(t[:, :, :3], 0.0, 1.0)
                sat = (clipped.max(dim=2, keepdim=True).values -
                       clipped.min(dim=2, keepdim=True).values)
                t = g + (t - g) * (1.0 + vibrance * (1.0 - sat))
            lightness = float(p["lightness"])
            if lightness != 0.0:
                t = t + lightness * 0.3
        return t.detach().cpu().numpy().astype(np.float32)
    except Exception:
        return None


# The Speed choice: how many pixels the on-screen preview may hold.
PERFORMANCE_MODES = (
    ("Fast", "fast", 1_200_000, 3_000_000),
    ("Balanced", "balanced", 2_500_000, 6_000_000),
    ("Best quality", "quality", 8_000_000, 24_000_000),
)
PERFORMANCE_LABELS = {key: label for label, key, _base, _zoom in PERFORMANCE_MODES}


def default_performance_mode(cores, ram_gb):
    """Fast on a small computer, Balanced on a roomy one. A saved choice wins."""
    if cores <= 4 or (0 < ram_gb < 8):
        return "fast"
    return "balanced"


DEFAULT_PERFORMANCE = default_performance_mode(CPU_CORES, RAM_GB)

# Make rawpy optional so missing RAW DLLs never prevent the app from opening
try:
    import rawpy
    HAS_RAWPY = True
except ImportError:
    HAS_RAWPY = False


RAW_EXTS = {'.cr2', '.cr3', '.nef', '.arw', '.raf', '.orf', '.rw2', '.dng', '.srw', '.pef', '.tif'}

BLEND_MODES = [
    "Normal", "Darken", "Multiply", "Color Burn", "Linear Burn", "Darker Color",
    "Lighten", "Screen", "Color Dodge", "Linear Dodge (Add)", "Lighter Color",
    "Overlay", "Soft Light", "Hard Light", "Vivid Light", "Linear Light",
    "Pin Light", "Hard Mix", "Difference", "Exclusion", "Subtract", "Divide",
    "Hue", "Saturation", "Color", "Luminosity",
]

BRUSH_MODES = list(BLEND_MODES) + ["Erase"]

# name, size, hardness, opacity, spacing %, scatter %, paint mode,
# roundness %, angle degrees, taper %, dual size %, dual opacity %, dual distance %
BRUSH_PRESETS = [
    ("Soft Round 25", 25, 0.8, 1.0, 10, 0, "Normal", 100, 0, 0, 0, 60, 55),
    ("Hard Round 20", 20, 1.0, 1.0, 10, 0, "Normal", 100, 0, 0, 0, 60, 55),
    ("Pencil 3", 3, 1.0, 1.0, 5, 0, "Normal", 100, 0, 0, 0, 60, 55),
    ("Airbrush 80", 80, 0.0, 0.25, 6, 0, "Normal", 100, 0, 0, 0, 60, 55),
    ("Marker 30", 30, 0.9, 0.85, 10, 0, "Multiply", 100, 0, 0, 0, 60, 55),
    ("Calligraphy 18", 18, 1.0, 1.0, 5, 0, "Normal", 28, 45, 20, 0, 60, 55),
    ("Spray 60", 60, 0.1, 0.5, 8, 60, "Normal", 100, 0, 0, 0, 60, 55),
    ("Chalk 40", 40, 0.6, 0.9, 20, 40, "Normal", 100, 0, 0, 55, 65, 70),
    ("Watercolor 90", 90, 0.05, 0.4, 6, 15, "Multiply", 100, 0, 25, 0, 60, 55),
    ("Soft Light 50", 50, 0.3, 0.6, 12, 0, "Soft Light", 100, 0, 0, 0, 60, 55),
    ("Eraser 40", 40, 0.7, 1.0, 10, 0, "Erase", 100, 0, 0, 0, 60, 55),
]

DEFAULT_PARAMS = {
    "exposure": 0.0, "contrast": 1.0, "highlights": 0.0, "shadows": 0.0,
    "whites": 0.0, "blacks": 0.0, "gamma": 1.0, "temperature": 0.0,
    "tint": 0.0, "saturation": 1.0, "vibrance": 0.0, "hue": 0.0,
    "lightness": 0.0, "clarity": 0.0, "dehaze": 0.0, "sharpness": 0.0,
    "noise_reduction": 0.0, "vignette": 0.0, "grain": 0.0,
    "posterize_levels": 0.0, "relight_x": 0.5, "relight_y": 0.5,
    "relight_intensity": 0.0, "style_dna_strength": 0.0, "deblur_strength": 0.0,
    "grayscale": False, "invert": False, "sepia": False,
}

TOOL_TIPS = {
    "move": "Move Tool (V): Drag to shift the active layer.",
    "marquee": "Rectangular Marquee (M): Drag a rectangular selection. Click to clear it. Ctrl+X cuts it to a new layer.",
    "ellipse": "Elliptical Marquee (Shift+M): Drag an elliptical selection. Click to clear it. Ctrl+X cuts it to a new layer.",
    "lasso": "Lasso (L): Drag freehand to select a shape. Ctrl+X cuts it to a new layer.",
    "wand": "Magic Wand (W): Click to select a similar colored area.",
    "crop": "Crop Tool (C): Drag a box, then press Enter or Apply Crop.",
    "brush": "Brush (B): Paint on the active layer. [ and ] change size.",
    "eraser": "Eraser (E): Erase pixels to transparency.",
    "clone": "Clone Stamp (S): Alt+Click to sample, then drag to clone.",
    "heal": "Healing Brush (J): Alt+Click to sample, then drag to blend-heal.",
    "dodge": "Dodge (O): Lighten painted areas.",
    "burn": "Burn (Shift+O): Darken painted areas.",
    "text": "Text (T): Click the canvas to add a text layer.",
    "eyedropper": "Eyedropper (I): Click to pick a color as foreground.",
    "bucket": "Paint Bucket (G): Click to flood fill similar colors.",
    "gradient": "Gradient (Shift+G): Drag to fill with foreground to background.",
    "line": "Line (N): Drag to draw a straight line on the active layer.",
    "shape": "Rectangle (U): Drag to draw a filled rectangle.",
    "zoom": "Zoom (Z): Click to zoom in, Alt+Click to zoom out.",
    "pan": "Hand (H): Drag to move the view.",
    "pen": "Pen (P): Click to add points. Drag to curve. Click the first point to close.",
    "freeform_pen": "Freeform Pen (Shift+P): Drag a freehand path. Its points stay editable.",
    "path_select": "Path Select (A): Click a pen point to select it. Drag to move it. Drag a handle to change the curve. Press Delete to remove it.",
    "magic_eraser": "Magic Eraser: Click to erase a similar colored area.",
    "smudge": "Smudge: Drag to pull pixels along.",
    "blur": "Blur: Drag to soften pixels.",
    "sharpen": "Sharpen: Drag to sharpen pixels.",
    "sponge": "Sponge: Drag to boost color saturation.",
}


# ----------------------------------------------------------------------------
# Blend mode helpers (module level so both engine and merge work use them)
# ----------------------------------------------------------------------------
def _seg_dist(p, a, b):
    """Distance from point p to the line piece a-b."""
    ax, ay = a
    bx, by = b
    px, py = p
    dx, dy = bx - ax, by - ay
    span = dx * dx + dy * dy
    if span <= 1e-9:
        return float(np.hypot(px - ax, py - ay))
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / span))
    return float(np.hypot(px - (ax + dx * t), py - (ay + dy * t)))


def _lum(c):
    return 0.299 * c[..., 0:1] + 0.587 * c[..., 1:2] + 0.114 * c[..., 2:3]


def _sat(c):
    return c.max(-1, keepdims=True) - c.min(-1, keepdims=True)


def _set_sat(c, s):
    mean = c.mean(-1, keepdims=True)
    return np.clip(mean + (c - mean) * (s / np.maximum(_sat(c), 1e-6)), 0.0, 1.0)


def _set_lum(c, lum_val):
    return np.clip(c + (lum_val - _lum(c)), 0.0, 1.0)


def blend_rgb(base, top, mode):
    """Photoshop style RGB blend. Inputs and outputs are float32 in [0, 1]."""
    # Normal is the mode used most often: take the short path and skip the base.
    t = np.clip(top, 0.0, 1.0).astype(np.float32)
    if mode == "Normal":
        return t
    b = np.clip(base, 0.0, 1.0).astype(np.float32)

    if mode == "Darken":
        return np.minimum(b, t)
    if mode == "Multiply":
        return b * t
    if mode == "Color Burn":
        return np.clip(1.0 - np.minimum(1.0, (1.0 - b) / np.maximum(t, 1e-6)), 0.0, 1.0)
    if mode == "Linear Burn":
        return np.clip(b + t - 1.0, 0.0, 1.0)
    if mode == "Darker Color":
        return np.where(_lum(b) <= _lum(t), b, t)
    if mode == "Lighten":
        return np.maximum(b, t)
    if mode == "Screen":
        return 1.0 - (1.0 - b) * (1.0 - t)
    if mode == "Color Dodge":
        return np.clip(b / np.maximum(1.0 - t, 1e-6), 0.0, 1.0)
    if mode in ("Linear Dodge (Add)", "Add"):
        return np.clip(b + t, 0.0, 1.0)
    if mode == "Lighter Color":
        return np.where(_lum(b) >= _lum(t), b, t)
    if mode == "Overlay":
        return np.where(b < 0.5, 2.0 * b * t, 1.0 - 2.0 * (1.0 - b) * (1.0 - t))
    if mode == "Soft Light":
        d = np.where(b <= 0.25, ((16.0 * b - 12.0) * b + 4.0) * b, np.sqrt(np.maximum(b, 0.0)))
        return np.where(t <= 0.5, b - (1.0 - 2.0 * t) * b * (1.0 - b), b + (2.0 * t - 1.0) * (d - b))
    if mode == "Hard Light":
        return np.where(t < 0.5, 2.0 * b * t, 1.0 - 2.0 * (1.0 - b) * (1.0 - t))
    if mode == "Vivid Light":
        lo = np.clip(1.0 - np.minimum(1.0, (1.0 - b) / np.maximum(2.0 * t, 1e-6)), 0.0, 1.0)
        hi = np.clip(b / np.maximum(2.0 * (1.0 - t), 1e-6), 0.0, 1.0)
        return np.where(t <= 0.5, lo, hi)
    if mode == "Linear Light":
        return np.clip(b + 2.0 * t - 1.0, 0.0, 1.0)
    if mode == "Pin Light":
        return np.where(t <= 0.5, np.minimum(b, 2.0 * t), np.maximum(b, 2.0 * t - 1.0))
    if mode == "Hard Mix":
        return np.where(b + t >= 1.0, 1.0, 0.0)
    if mode == "Difference":
        return np.abs(b - t)
    if mode == "Exclusion":
        return b + t - 2.0 * b * t
    if mode == "Subtract":
        return np.clip(b - t, 0.0, 1.0)
    if mode == "Divide":
        return np.clip(b / np.maximum(t, 1e-6), 0.0, 1.0)
    if mode == "Hue":
        return _set_lum(_set_sat(t, _sat(b)), _lum(b))
    if mode == "Saturation":
        return _set_lum(_set_sat(b, _sat(t)), _lum(b))
    if mode == "Color":
        return _set_lum(t, _lum(b))
    if mode == "Luminosity":
        return _set_lum(b, _lum(t))
    return t


def default_effects():
    """Fresh layer style values: shadow, glow and stroke, all off."""
    return {
        "shadow": {"on": False, "color": [0, 0, 0], "opacity": 0.7,
                   "size": 12.0, "distance": 10.0, "angle": 120.0},
        "glow": {"on": False, "color": [255, 240, 120], "opacity": 0.8, "size": 14.0},
        "stroke": {"on": False, "color": [255, 255, 255], "opacity": 1.0, "width": 3},
    }


def layer_has_effects(layer):
    eff = getattr(layer, "effects", None)
    if not eff:
        return False
    return any(bool(v.get("on")) for v in eff.values() if isinstance(v, dict))


def render_layer_effects(l_rgba, effects):
    """Build one RGBA plate with the drop shadow, outer glow and stroke of a layer."""
    h, w = l_rgba.shape[:2]
    alpha = l_rgba[:, :, 3].astype(np.float32)
    rgb = np.zeros((h, w, 3), np.float32)
    acc = np.zeros((h, w, 1), np.float32)

    def add(color, part):
        nonlocal rgb, acc
        a = np.clip(part, 0.0, 1.0)[:, :, None].astype(np.float32)
        col = np.array(color, np.float32).reshape(1, 1, 3) / 255.0
        rgb = col * a + rgb * (1.0 - a)
        acc = a + acc * (1.0 - a)

    sh = effects.get("shadow") or {}
    if sh.get("on"):
        size = max(0.5, float(sh.get("size", 12.0)))
        a = cv2.GaussianBlur(alpha, (0, 0), size) * float(sh.get("opacity", 0.7))
        ang = np.deg2rad(float(sh.get("angle", 120.0)))
        dist = float(sh.get("distance", 10.0))
        dx = int(round(np.cos(ang) * dist))
        dy = int(round(-np.sin(ang) * dist))
        add(sh.get("color", [0, 0, 0]), np.roll(a, (dy, dx), axis=(0, 1)))

    gl = effects.get("glow") or {}
    if gl.get("on"):
        size = max(0.5, float(gl.get("size", 14.0)))
        a = cv2.GaussianBlur(alpha, (0, 0), size) * float(gl.get("opacity", 0.8))
        add(gl.get("color", [255, 240, 120]), np.clip((a - alpha) * 1.8, 0.0, 1.0))

    st = effects.get("stroke") or {}
    if st.get("on"):
        width = max(1, int(st.get("width", 3)))
        kern = np.ones((2 * width + 1, 2 * width + 1), np.uint8)
        dil = cv2.dilate((alpha > 0.02).astype(np.uint8), kern).astype(np.float32)
        band = np.clip(dil - alpha, 0.0, 1.0) * float(st.get("opacity", 1.0))
        add(st.get("color", [255, 255, 255]), band)

    if float(acc.max()) <= 0.0:
        return None
    return rgb, acc


class Layer:
    """A Photoshop-style RGBA layer with blend mode, opacity and an optional mask."""

    def __init__(self, name, rgba_float, visible=True, opacity=1.0,
                 blend_mode="Normal", mask=None, locked=False, effects=None):
        self.name = name
        # Stored as float32 RGBA in [0.0, 1.0], shape (H, W, 4)
        self.rgba = rgba_float
        self.visible = visible
        self.opacity = opacity
        self.blend_mode = blend_mode
        self.mask = mask       # float32 (H, W) in [0, 1] or None
        self.locked = locked
        self.effects = effects  # dict from default_effects(), or None
        self.group = None      # group name, or None
        self.clipped = False   # clip to the layer below
        self.text_info = None  # dict for editable text layers
        self._paint_version = 0  # bumped by every brush dab

    def clone(self, share_rgba=None, share_mask=None):
        """Copy the layer. Pass an array to share it instead of copying it."""
        new = Layer(self.name, self.rgba.copy() if share_rgba is None else share_rgba,
                    self.visible, self.opacity,
                    self.blend_mode,
                    (None if self.mask is None else self.mask.copy())
                    if share_mask is None else share_mask,
                    self.locked,
                    None if self.effects is None else copy.deepcopy(self.effects))
        new.group = self.group
        new.clipped = self.clipped
        new.text_info = None if self.text_info is None else copy.deepcopy(self.text_info)
        new._paint_version = getattr(self, "_paint_version", 0)
        return new


PSD_BLEND_KEYS = {
    "Normal": "norm", "Darken": "dark", "Multiply": "mul ", "Color Burn": "idiv",
    "Linear Burn": "lbrn", "Darker Color": "dkCl", "Lighten": "lite", "Screen": "scrn",
    "Color Dodge": "div ", "Linear Dodge (Add)": "lddg", "Lighter Color": "lgCl",
    "Overlay": "over", "Soft Light": "sLit", "Hard Light": "hLit", "Vivid Light": "vLit",
    "Linear Light": "lLit", "Pin Light": "pLit", "Hard Mix": "hMix",
    "Difference": "diff", "Exclusion": "smud", "Subtract": "fsub", "Divide": "fdiv",
    "Hue": "hue ", "Saturation": "sat ", "Color": "colr", "Luminosity": "lum ",
}


PSD_KEY_TO_BLEND = {v.strip(): k for k, v in PSD_BLEND_KEYS.items()}

PROJECT_VERSION = 3


def _unpack_bits(raw):
    """Decode one PackBits row that PSD files use for RLE channels."""
    out = bytearray()
    i, n = 0, len(raw)
    while i < n:
        b = raw[i]
        i += 1
        if b < 128:
            out += raw[i:i + b + 1]
            i += b + 1
        elif b > 128:
            if i < n:
                out += bytes([raw[i]]) * (257 - b)
                i += 1
    return np.frombuffer(bytes(out), np.uint8)


def read_psd_layers(path):
    """Read the layers of a PSD file. Returns (width, height, layers) or None."""
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except Exception:
        return None
    if len(data) < 40 or data[:4] != b"8BPS":
        return None
    if int.from_bytes(data[4:6], "big") != 1:
        return None
    channels = int.from_bytes(data[12:14], "big")
    height = int.from_bytes(data[14:18], "big")
    width = int.from_bytes(data[18:22], "big")
    depth = int.from_bytes(data[22:24], "big")
    mode = int.from_bytes(data[24:26], "big")
    if depth != 8 or mode != 3 or channels < 3 or width <= 0 or height <= 0:
        return None
    try:
        pos = 26
        color_len = int.from_bytes(data[pos:pos + 4], "big")
        pos += 4 + color_len
        res_len = int.from_bytes(data[pos:pos + 4], "big")
        pos += 4 + res_len
        layer_len = int.from_bytes(data[pos:pos + 4], "big")
        pos += 4
        if layer_len <= 0:
            return None
        info_len = int.from_bytes(data[pos:pos + 4], "big")
        pos += 4
        count = int.from_bytes(data[pos:pos + 2], "big", signed=True)
        pos += 2
        count = abs(count)
        records = []
        for _ in range(count):
            top = int.from_bytes(data[pos:pos + 4], "big", signed=True)
            left = int.from_bytes(data[pos + 4:pos + 8], "big", signed=True)
            bottom = int.from_bytes(data[pos + 8:pos + 12], "big", signed=True)
            right = int.from_bytes(data[pos + 12:pos + 16], "big", signed=True)
            pos += 16
            nch = int.from_bytes(data[pos:pos + 2], "big")
            pos += 2
            chans = []
            for _c in range(nch):
                cid = int.from_bytes(data[pos:pos + 2], "big", signed=True)
                clen = int.from_bytes(data[pos + 2:pos + 6], "big")
                pos += 6
                chans.append((cid, clen))
            pos += 4  # blend mode signature
            key = data[pos:pos + 4].decode("latin-1", "replace")
            pos += 4
            opacity = data[pos] / 255.0
            flags = data[pos + 2]
            pos += 4
            extra_len = int.from_bytes(data[pos:pos + 4], "big")
            pos += 4
            extra_end = pos + extra_len
            mask_len = int.from_bytes(data[pos:pos + 4], "big")
            pos += 4 + mask_len
            ranges_len = int.from_bytes(data[pos:pos + 4], "big")
            pos += 4 + ranges_len
            name_len = data[pos]
            pos += 1
            name = data[pos:pos + name_len].decode("latin-1", "replace")
            pos = extra_end
            records.append({"rect": (left, top, right, bottom), "chans": chans,
                            "key": key, "opacity": opacity, "flags": flags, "name": name})

        layers = []
        for rec in records:
            left, top, right, bottom = rec["rect"]
            lw, lh = max(0, right - left), max(0, bottom - top)
            rgba = np.zeros((height, width, 4), np.float32)
            planes = {}
            for cid, _clen in rec["chans"]:
                comp = int.from_bytes(data[pos:pos + 2], "big")
                pos += 2
                if lw <= 0 or lh <= 0:
                    continue
                if comp == 0:
                    raw = data[pos:pos + lw * lh]
                    pos += lw * lh
                    if len(raw) < lw * lh:
                        break
                    planes[cid] = np.frombuffer(raw, np.uint8).reshape(lh, lw)
                elif comp == 1:
                    counts = np.frombuffer(data[pos:pos + lh * 2], np.int16).astype(np.int64)
                    pos += lh * 2
                    rows = []
                    for cnt in counts:
                        row = _unpack_bits(data[pos:pos + cnt])
                        pos += int(cnt)
                        if len(row) < lw:
                            row = np.pad(row, (0, lw - len(row)))
                        rows.append(row[:lw])
                    planes[cid] = np.stack(rows)
                else:
                    continue
            if not planes:
                continue
            x0, y0 = max(0, left), max(0, top)
            x1, y1 = min(width, right), min(height, bottom)
            for cid, slot in ((0, 0), (1, 1), (2, 2), (-1, 3)):
                if cid not in planes or x1 <= x0 or y1 <= y0:
                    continue
                rgba[y0:y1, x0:x1, slot] = \
                    planes[cid][y0 - top:y1 - top, x0 - left:x1 - left].astype(np.float32) / 255.0
            if -1 not in planes:
                rgba[:, :, 3] = 1.0
            blend = PSD_KEY_TO_BLEND.get(rec["key"].strip(), "Normal")
            layer = Layer(rec["name"] or "Layer", rgba,
                          visible=not bool(rec["flags"] & 2),
                          opacity=float(rec["opacity"]), blend_mode=blend)
            layers.append(layer)
        if not layers:
            return None
        return width, height, layers
    except Exception:
        return None


def srgb_profile_bytes():
    try:
        return ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    except Exception:
        return None


def save_image_pil(img, path, quality=95):
    """Save with the right options for each file type, and tag sRGB."""
    ext = os.path.splitext(path)[1].lower()
    icc = srgb_profile_bytes()
    tagged = {"icc_profile": icc} if icc else {}
    if ext in (".jpg", ".jpeg"):
        img.convert("RGB").save(path, "JPEG", quality=quality, **tagged)
    elif ext == ".webp":
        keep = img if img.mode in ("RGBA", "LA") else img.convert("RGB")
        keep.save(path, "WEBP", quality=quality, **tagged)
    elif ext == ".png":
        img.save(path, "PNG", **tagged)
    elif ext in (".tif", ".tiff"):
        img.save(path, "TIFF", **tagged)
    elif ext == ".bmp":
        img.convert("RGB").save(path, "BMP")
    elif ext == ".pdf":
        img.convert("RGB").save(path, "PDF")
    elif ext == ".ico":
        img.convert("RGB").save(path, "ICO")
    elif ext == ".gif":
        img.convert("P").save(path, "GIF")
    elif ext in (".tga", ".ppm"):
        img.save(path)
    else:
        img.save(path)
    return path


def batch_process_file(src, dst, settings):
    """Resize, filter, adjust and save one file."""
    img = load_any_image(src)
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGBA")
    percent = float(settings.get("percent") or 0)
    max_w = int(settings.get("max_w") or 0)
    max_h = int(settings.get("max_h") or 0)
    if percent > 0:
        w, h = img.size
        img = img.resize((max(1, int(w * percent / 100.0)),
                          max(1, int(h * percent / 100.0))), Image.LANCZOS)
    elif max_w > 0 or max_h > 0:
        img = img.copy()
        img.thumbnail((max_w or img.width, max_h or img.height), Image.LANCZOS)
    arr = np.asarray(img.convert("RGBA"), dtype=np.float32) / 255.0
    eng = PhotoshopEngine()
    eng.canvas_size = (arr.shape[1], arr.shape[0])
    eng.layers = [Layer("Image", arr)]
    eng.params = dict(DEFAULT_PARAMS)
    for key in ("exposure", "contrast", "saturation", "sharpness", "vibrance"):
        if key in settings:
            eng.params[key] = settings[key]
    filter_key = settings.get("filter") or ""
    if filter_key:
        eng.layers[0].rgba[:, :, :3] = eng.filtered(eng.layers[0].rgba[:, :, :3], filter_key,
                                                    float(settings.get("amount", 1.0)))
    rgba = eng.render_rgba(1.0)
    if rgba is None:
        return dst
    save_image_pil(Image.fromarray(rgba, "RGBA"), dst, int(settings.get("quality", 95)))
    return dst


def _psd_pascal(name):
    raw = str(name).encode("latin-1", "replace")[:255]
    out = bytes([len(raw)]) + raw
    return out + b"\0" * ((4 - (len(out) % 4)) % 4)


def write_psd(path, canvas_size, layers, composite_rgba):
    """Write a layered PSD file (8 bit RGBA, no compression)."""
    cw, ch = int(canvas_size[0]), int(canvas_size[1])

    records = []
    channel_data = []
    for layer in layers:
        rgba = layer.rgba
        planes = [np.ascontiguousarray(
            (np.clip(rgba[:, :, c], 0.0, 1.0) * 255.0).astype(np.uint8)) for c in range(4)]
        rec = struct.pack(">4i", 0, 0, ch, cw)
        rec += struct.pack(">H", 4)
        for cid, plane in zip((0, 1, 2, -1), planes):
            rec += struct.pack(">hI", cid, plane.nbytes + 2)
        key = PSD_BLEND_KEYS.get(layer.blend_mode, "norm")
        rec += b"8BIM" + key.encode("ascii")
        rec += bytes([int(round(max(0.0, min(1.0, layer.opacity)) * 255))])
        rec += bytes([0])
        rec += bytes([0 if layer.visible else 2])
        rec += bytes([0])
        extra = struct.pack(">I", 0) + struct.pack(">I", 0) + _psd_pascal(layer.name)
        rec += struct.pack(">I", len(extra)) + extra
        records.append(rec)
        for plane in planes:
            channel_data.append(struct.pack(">H", 0) + plane.tobytes())

    layer_info = struct.pack(">h", len(layers)) + b"".join(records) + b"".join(channel_data)
    if len(layer_info) % 2:
        layer_info += b"\0"
    layer_and_mask = (struct.pack(">I", len(layer_info) + 8) +
                      struct.pack(">I", len(layer_info)) + layer_info + struct.pack(">I", 0))

    header = (b"8BPS" + struct.pack(">H", 1) + b"\0" * 6 +
              struct.pack(">HIIHH", 4, ch, cw, 8, 3))
    head = header + struct.pack(">I", 0) + struct.pack(">I", 0) + layer_and_mask

    comp = composite_rgba
    if comp.shape[0] != ch or comp.shape[1] != cw:
        comp = cv2.resize(comp, (cw, ch), interpolation=cv2.INTER_AREA)
    body = struct.pack(">H", 0)
    for c in range(4):
        plane = (np.clip(comp[:, :, c], 0.0, 1.0) * 255.0).astype(np.uint8)
        body += np.ascontiguousarray(plane).tobytes()

    with open(path, "wb") as fh:
        fh.write(head + body)


# ----------------------------------------------------------------------------
# Engine
# ----------------------------------------------------------------------------
class PhotoshopEngine:
    """Multi-layer compositing engine + non-destructive global adjustments."""

    def __init__(self):
        self.layers = []
        self.active_layer_idx = 0
        self.style_reference = None
        self.canvas_size = None  # (W, H)
        self.selection = None    # float32 (H, W) in [0, 1], None = everything
        self.params = dict(DEFAULT_PARAMS)
        self.groups = []         # [{"name": str, "visible": bool, "opacity": float}]
        self.version = 0         # bumps on every document change
        self.last_scene = None   # 3D scene read from a project file

    # ---------------- file input ----------------
    def _read_file_to_rgba(self, path):
        ext = os.path.splitext(path)[1].lower()

        if ext in RAW_EXTS and ext != '.tif':
            if not HAS_RAWPY:
                raise RuntimeError("rawpy is not installed. Run: pip install rawpy")
            with rawpy.imread(path) as raw:
                rgb = raw.postprocess(use_camera_wb=True, output_bps=16)
                rgb_f = rgb.astype(np.float32) / 65535.0
                alpha = np.ones((rgb_f.shape[0], rgb_f.shape[1], 1), dtype=np.float32)
                return np.concatenate([rgb_f, alpha], axis=2)
        img = Image.open(path)
        return self._pil_to_rgba_float(img)

    @staticmethod
    def _pil_to_rgba_float(img):
        """Make float RGBA. Convert a camera profile to sRGB first."""
        icc = None
        try:
            icc = img.info.get("icc_profile")
        except Exception:
            icc = None
        if icc:
            try:
                src = ImageCms.ImageCmsProfile(io.BytesIO(icc))
                srgb = ImageCms.createProfile("sRGB")
                # Keep the clear channel: a colour profile must not flatten it.
                clear = None
                if img.mode in ("RGBA", "LA", "PA", "RGBa", "La"):
                    clear = img.getchannel("A").copy()
                elif img.mode == "P" and "transparency" in img.info:
                    clear = img.convert("RGBA").getchannel("A").copy()
                img = ImageCms.profileToProfile(img.convert("RGB"), src, srgb,
                                                outputMode="RGB")
                if clear is not None:
                    img = img.convert("RGBA")
                    img.putalpha(clear)
            except Exception:
                pass
        return np.asarray(img.convert("RGBA"), dtype=np.float32) / 255.0

    def load_base_image(self, path):
        if os.path.splitext(path)[1].lower() == ".psd":
            parsed = read_psd_layers(path)
            if parsed is not None:
                w, h, layers = parsed
                self.canvas_size = (w, h)
                self.layers = layers
                self.active_layer_idx = len(layers) - 1
                self.selection = None
                self.groups = []
                return True
        rgba = self._read_file_to_rgba(path)
        h, w = rgba.shape[:2]
        self.canvas_size = (w, h)
        self.layers = [Layer("Background", rgba)]
        self.active_layer_idx = 0
        self.selection = None
        self.groups = []
        return True

    def add_image_layer(self, path):
        if self.canvas_size is None:
            self.load_base_image(path)
            return
        rgba = self._read_file_to_rgba(path)
        cw, ch = self.canvas_size
        ih, iw = rgba.shape[:2]
        if (iw, ih) != (cw, ch):
            rgba = cv2.resize(rgba, (cw, ch), interpolation=cv2.INTER_AREA)
        name = os.path.basename(path)
        self.layers.append(Layer(name, rgba))
        self.active_layer_idx = len(self.layers) - 1

    def add_blank_layer(self, name=None):
        if self.canvas_size is None:
            self.canvas_size = (1280, 800)
            bg = np.ones((800, 1280, 4), dtype=np.float32)
            self.layers = [Layer("Background", bg)]
            self.active_layer_idx = 0
            return
        cw, ch = self.canvas_size
        blank = np.zeros((ch, cw, 4), dtype=np.float32)
        layer_name = name or f"Layer {len(self.layers)}"
        self.layers.append(Layer(layer_name, blank))
        self.active_layer_idx = len(self.layers) - 1

    def add_solid_layer(self, color, name="Solid Color"):
        if self.canvas_size is None:
            self.add_blank_layer()
            return
        cw, ch = self.canvas_size
        arr = np.zeros((ch, cw, 4), dtype=np.float32)
        arr[..., 0] = color[0] / 255.0
        arr[..., 1] = color[1] / 255.0
        arr[..., 2] = color[2] / 255.0
        arr[..., 3] = 1.0
        self.layers.append(Layer(name, arr))
        self.active_layer_idx = len(self.layers) - 1

    @staticmethod
    def _load_font(font_name, size):
        candidates = []
        if font_name:
            candidates.append(font_name)
        candidates += ["arial.ttf", "segoeui.ttf", "times.ttf", "georgia.ttf",
                       "impact.ttf", "consola.ttf", "Verdana.ttf", "DejaVuSans.ttf"]
        for cand in candidates:
            try:
                return ImageFont.truetype(cand, int(size))
            except Exception:
                continue
        return ImageFont.load_default()

    def render_text_rgba(self, info):
        if self.canvas_size is None:
            return None
        cw, ch = self.canvas_size
        pil_layer = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        draw = ImageDraw.Draw(pil_layer)
        font = self._load_font(info.get("font"), info.get("size", 64))
        color = info.get("color", [255, 255, 255])
        pos = info.get("pos", [0, 0])
        draw.text((int(pos[0]), int(pos[1])), str(info.get("text", "")),
                  fill=(int(color[0]), int(color[1]), int(color[2]), 255), font=font)
        return np.asarray(pil_layer, dtype=np.float32) / 255.0

    def add_text_layer(self, text, color_rgb=(255, 255, 255), font_size=64,
                       pos=(100, 100), font_name=None):
        if self.canvas_size is None:
            self.add_blank_layer()
        info = {"text": str(text),
                "color": [int(color_rgb[0]), int(color_rgb[1]), int(color_rgb[2])],
                "size": int(font_size),
                "pos": [int(pos[0]), int(pos[1])], "font": font_name}
        rgba = self.render_text_rgba(info)
        layer = Layer(f"Text: {str(text)[:15]}", rgba)
        layer.text_info = info
        self.layers.append(layer)
        self.active_layer_idx = len(self.layers) - 1

    def update_text_layer(self, layer, info=None):
        """Draw a text layer again from its stored values."""
        if layer is None or not layer.text_info:
            return False
        if info:
            layer.text_info.update(info)
        rgba = self.render_text_rgba(layer.text_info)
        if rgba is None:
            return False
        layer.rgba = rgba
        layer.name = f"Text: {str(layer.text_info.get('text', ''))[:15]}"
        return True

    def load_style_reference(self, path):
        img = Image.open(path).convert("RGB")
        self.style_reference = np.asarray(img, dtype=np.float32) / 255.0

    # ---------------- layer stack ----------------
    def active_layer(self):
        if not self.layers:
            return None
        self.active_layer_idx = max(0, min(len(self.layers) - 1, self.active_layer_idx))
        return self.layers[self.active_layer_idx]

    def selection_at(self, w, h):
        """Return a selection mask for the given size, or None."""
        if self.selection is None:
            return None
        if self.selection.shape[:2] == (h, w):
            return self.selection
        return cv2.resize(self.selection, (w, h), interpolation=cv2.INTER_LINEAR)

    def group_info(self, name):
        for grp in self.groups:
            if grp.get("name") == name:
                return grp
        return None

    def add_group(self, name=None):
        name = (name or f"Group {len(self.groups) + 1}").strip() or "Group"
        base, i = name, 1
        while self.group_info(name) is not None:
            i += 1
            name = f"{base} {i}"
        self.groups.append({"name": name, "visible": True, "opacity": 1.0,
                            "blend": "Normal"})
        return name

    def rename_group(self, old, new):
        new = (new or "").strip()
        if not new or self.group_info(new) is not None:
            return False
        grp = self.group_info(old)
        if grp is None:
            return False
        grp["name"] = new
        for layer in self.layers:
            if layer.group == old:
                layer.group = new
        return True

    def delete_group(self, name):
        grp = self.group_info(name)
        if grp is None:
            return False
        self.groups.remove(grp)
        for layer in self.layers:
            if layer.group == name:
                layer.group = None
        return True

    def group_names(self):
        return [g["name"] for g in self.groups]

    def _composite_stack(self, layers, tw, th, cw, ch, rgb=None, acc=None):
        """Composite a list of layers. Returns premultiplied colour and alpha."""
        if rgb is None:
            rgb = np.zeros((th, tw, 3), dtype=np.float32)
        if acc is None:
            acc = np.zeros((th, tw, 1), dtype=np.float32)
        prev_alpha = None
        for layer in layers:
            if not layer.visible or layer.opacity <= 0.0:
                prev_alpha = None
                continue

            l_rgba = layer.rgba
            l_mask = layer.mask
            if (tw, th) != (cw, ch):
                l_rgba = cv2.resize(l_rgba, (tw, th), interpolation=cv2.INTER_AREA)
                if l_mask is not None:
                    l_mask = cv2.resize(l_mask, (tw, th), interpolation=cv2.INTER_LINEAR)

            if layer_has_effects(layer):
                plate = render_layer_effects(l_rgba, layer.effects)
                if plate is not None:
                    e_rgb, e_a = plate
                    rgb = e_rgb * e_a + rgb * (1.0 - e_a)
                    acc = e_a + acc * (1.0 - e_a)

            src_rgb = l_rgba[:, :, :3]
            own_a = l_rgba[:, :, 3:4]
            src_a = own_a * layer.opacity
            if l_mask is not None:
                src_a = src_a * l_mask[:, :, None]
            if getattr(layer, "clipped", False) and prev_alpha is not None:
                src_a = src_a * prev_alpha

            if layer.blend_mode == "Normal":
                blended_rgb = src_rgb
            else:
                blended_rgb = blend_rgb(rgb, src_rgb, layer.blend_mode)
            rgb = blended_rgb * src_a + rgb * (1.0 - src_a)
            acc = src_a + acc * (1.0 - src_a)
            prev_alpha = own_a
            if l_mask is not None:
                prev_alpha = prev_alpha * l_mask[:, :, None]

        return rgb, acc

    def _composite(self, preview_scale=1.0):
        if not self.layers or self.canvas_size is None:
            return None, None

        cw, ch = self.canvas_size
        if preview_scale < 1.0:
            tw, th = max(1, int(cw * preview_scale)), max(1, int(ch * preview_scale))
        else:
            tw, th = cw, ch

        comp_rgb = np.zeros((th, tw, 3), dtype=np.float32)
        comp_a = np.zeros((th, tw, 1), dtype=np.float32)

        segments = []
        for layer in self.layers:
            g = getattr(layer, "group", None)
            if segments and segments[-1][0] == g:
                segments[-1][1].append(layer)
            else:
                segments.append((g, [layer]))

        for gname, members in segments:
            if not gname:
                comp_rgb, comp_a = self._composite_stack(members, tw, th, cw, ch,
                                                         comp_rgb, comp_a)
                continue
            info = self.group_info(gname)
            if info is not None and not info.get("visible", True):
                continue
            opacity = 1.0 if info is None else float(info.get("opacity", 1.0))
            blend = "Normal" if info is None else info.get("blend", "Normal")
            if opacity >= 0.999 and blend == "Normal":
                # Plain group: merge the run straight into the stack.
                comp_rgb, comp_a = self._composite_stack(members, tw, th, cw, ch,
                                                         comp_rgb, comp_a)
                continue
            r_rgb, r_a = self._composite_stack(members, tw, th, cw, ch)
            straight = r_rgb / np.maximum(r_a, 1e-4)
            a = r_a * opacity
            comp_rgb = blend_rgb(comp_rgb, straight, blend) * a + comp_rgb * (1.0 - a)
            comp_a = a + comp_a * (1.0 - a)

        return comp_rgb, comp_a

    def make_preview_engine(self, scale):
        """Small copy of the document for a fast on-screen preview."""
        return build_preview_engine(preview_snapshot(self, scale))

    def layer_key(self):
        """Cheap summary of the layers. Changes when the picture changes."""
        parts = []
        for layer in self.layers:
            parts.append((id(layer.rgba), _small_signature(layer.rgba),
                          getattr(layer, "_paint_version", 0),
                          id(layer.mask), _small_signature(layer.mask),
                          layer.visible, round(layer.opacity, 3), layer.blend_mode,
                          bool(layer.clipped), layer.group,
                          bool(layer_has_effects(layer))))
        for g in self.groups:
            parts.append(("group", g.get("name"), bool(g.get("visible", True)),
                          round(float(g.get("opacity", 1.0)), 3), g.get("blend")))
        return tuple(parts)

    def composite_layers(self, preview_scale=1.0):
        # The merge is reused while the layers stay the same, so a slider drag
        # only runs the colour steps.
        key = (round(float(preview_scale), 6), self.layer_key())
        cached = getattr(self, "_cached_composite", None)
        if cached is not None and cached[0] == key:
            return cached[1]
        rgb, _a = self._composite(preview_scale)
        if rgb is not None:
            self._cached_composite = (key, rgb)
            self._cached_alpha = (key, _a)
        return rgb

    def flatten_to_layer(self):
        rgb, a = self._composite(1.0)
        if rgb is None:
            return
        rgba = np.concatenate([rgb, a], axis=2).astype(np.float32)
        self.layers = [Layer("Flattened", rgba)]
        self.active_layer_idx = 0

    def merge_down(self):
        i = self.active_layer_idx
        if len(self.layers) < 2 or i == 0:
            return False
        top = self.layers[i]
        bot = self.layers[i - 1]
        a_top = top.rgba[:, :, 3:4] * top.opacity
        if top.mask is not None:
            a_top = a_top * top.mask[:, :, None]
        blended = blend_rgb(bot.rgba[:, :, :3], top.rgba[:, :, :3], top.blend_mode)
        a_bot = bot.rgba[:, :, 3:4] * bot.opacity
        out_rgb = blended * a_top + bot.rgba[:, :, :3] * (1.0 - a_top)
        out_a = a_top + a_bot * (1.0 - a_top)
        new_rgba = np.concatenate([out_rgb, out_a], axis=2).astype(np.float32)
        bot.rgba = new_rgba
        bot.mask = None
        bot.opacity = 1.0
        bot.blend_mode = "Normal"
        bot.name = f"{bot.name} + {top.name}"
        self.layers.pop(i)
        self.active_layer_idx = i - 1
        return True

    # ---------------- adjust with selection clipping ----------------
    def _apply_to_active(self, new_rgb, new_alpha=None):
        layer = self.active_layer()
        if layer is None or layer.locked:
            return
        h, w = layer.rgba.shape[:2]
        sel = self.selection_at(w, h)
        if sel is None:
            layer.rgba[:, :, :3] = new_rgb
            if new_alpha is not None:
                layer.rgba[:, :, 3:4] = new_alpha
        else:
            m = sel[:, :, None]
            layer.rgba[:, :, :3] = new_rgb * m + layer.rgba[:, :, :3] * (1.0 - m)
            if new_alpha is not None:
                layer.rgba[:, :, 3:4] = new_alpha * m + layer.rgba[:, :, 3:4] * (1.0 - m)

    def apply_filter_to_active(self, key, amount=1.0):
        layer = self.active_layer()
        if layer is None or layer.locked:
            return
        self._apply_to_active(self.filtered(layer.rgba[:, :, :3], key, amount))

    # ---------------- non-destructive render ----------------
    def render_unadjusted(self, preview_scale=1.0):
        comp = self.composite_layers(preview_scale)
        if comp is None:
            return None
        return np.ascontiguousarray(np.clip(comp * 255.0, 0, 255).astype(np.uint8))

    def _auto_levels(self, img):
        lo = np.percentile(img, 1.0)
        hi = np.percentile(img, 99.0)
        if hi - lo < 1e-4:
            return img
        return np.clip((img - lo) / (hi - lo), 0.0, 1.0)

    def render(self, preview_scale=1.0):
        img = self.composite_layers(preview_scale)
        if img is None:
            return None
        cached = getattr(self, "_cached_composite", None)
        if cached is not None and img is cached[1]:
            img = img.copy()   # keep the cached composite clean
        img = np.asarray(img, dtype=np.float32)
        p = self.params

        # The graphics card does the tone and colour steps when it can. The
        # CPU steps below then see neutral values and leave the picture alone.
        gpu_img = gpu_tone_colour(img, p)
        if gpu_img is not None:
            img = gpu_img
            p = dict(p)
            p.update(TONE_COLOUR_NEUTRAL)

        # TONE
        if p["exposure"] != 0.0:
            img = img * (2.0 ** p["exposure"])
        if p["contrast"] != 1.0:
            img = (img - 0.5) * p["contrast"] + 0.5
        if p["highlights"] != 0.0 or p["shadows"] != 0.0:
            lum = _lum(np.clip(img, 0, 1))
            if p["highlights"] != 0.0:
                img = img + (lum ** 2) * p["highlights"] * 0.6
            if p["shadows"] != 0.0:
                img = img + ((1.0 - lum) ** 2) * p["shadows"] * 0.6
        if p["blacks"] != 0.0:
            bp = p["blacks"] * 0.2
            img = (img - bp) / max(1e-3, 1.0 - bp)
        if p["whites"] != 0.0:
            img = img / max(1e-3, 1.0 - p["whites"] * 0.2)
        if p["gamma"] != 1.0:
            img = np.power(np.clip(img, 0.0, 1.0), 1.0 / max(0.05, p["gamma"]))

        # COLOR
        if p["temperature"] != 0.0:
            w = p["temperature"] * 0.15
            img[:, :, 0] += w
            img[:, :, 2] -= w
        if p["tint"] != 0.0:
            img[:, :, 1] -= p["tint"] * 0.1
        if p["hue"] != 0.0:
            hsv = cv2.cvtColor(np.clip(img, 0, 1).astype(np.float32), cv2.COLOR_RGB2HSV)
            hsv[..., 0] = (hsv[..., 0] + p["hue"]) % 360.0
            img = cv2.cvtColor(hsv, cv2.COLOR_HSV2RGB)
        if p["saturation"] != 1.0:
            gray = np.dot(img[..., :3], [0.299, 0.587, 0.114])[..., None]
            img = gray + (img - gray) * p["saturation"]
        if p["vibrance"] != 0.0:
            gray = np.dot(img[..., :3], [0.299, 0.587, 0.114])[..., None]
            sat = np.clip(img, 0, 1).max(-1, keepdims=True) - np.clip(img, 0, 1).min(-1, keepdims=True)
            img = gray + (img - gray) * (1.0 + p["vibrance"] * (1.0 - sat))
        if p["lightness"] != 0.0:
            img = img + p["lightness"] * 0.3

        # DETAIL
        if p["clarity"] > 0.0:
            blur = cv2.GaussianBlur(img, (0, 0), sigmaX=5.0)
            img = cv2.addWeighted(img, 1.0 + p["clarity"], blur, -p["clarity"], 0)
        if p["dehaze"] > 0.0:
            maxc = np.clip(img, 0, 1).max(-1).astype(np.float32)
            dark = cv2.erode(maxc, np.ones((15, 15), np.uint8))
            air = float(np.clip(dark.mean(), 0.2, 1.0))
            trans = np.clip(1.0 - 0.9 * (dark / max(air, 1e-3)), 0.1, 1.0)[..., None]
            dehazed = np.clip((img - air) / trans + air, 0.0, 1.0)
            img = img * (1.0 - p["dehaze"]) + dehazed * p["dehaze"]
        if p["sharpness"] > 0.0:
            blur = cv2.GaussianBlur(img, (0, 0), 1.5)
            img = img + (img - blur) * p["sharpness"] * 2.0
        if p["noise_reduction"] > 0.0:
            img = cv2.bilateralFilter(np.clip(img, 0, 1).astype(np.float32), 5,
                                      20.0 + p["noise_reduction"] * 60.0, 9.0)

        # NEXT-GEN LABS
        if p["relight_intensity"] > 0.0:
            h, w = img.shape[:2]
            lum = cv2.cvtColor(np.clip(img, 0, 1), cv2.COLOR_RGB2GRAY)
            depth = cv2.GaussianBlur(lum, (0, 0), sigmaX=max(1.0, max(h, w) * 0.05))
            y_grid, x_grid = np.ogrid[0:h, 0:w]
            lx, ly = p["relight_x"] * w, p["relight_y"] * h
            dist = np.sqrt((x_grid - lx) ** 2 + (y_grid - ly) ** 2) / max(1, max(h, w))
            light_mask = (np.exp(-dist * 3.0) * (0.5 + depth)).astype(np.float32)
            img = img + (light_mask[..., None] * p["relight_intensity"] * 0.6)

        if self.style_reference is not None and p["style_dna_strength"] > 0.0:
            src_lab = cv2.cvtColor(np.clip(img, 0, 1).astype(np.float32), cv2.COLOR_RGB2LAB)
            ref_lab = cv2.cvtColor(np.clip(self.style_reference, 0, 1).astype(np.float32),
                                   cv2.COLOR_RGB2LAB)
            s_mean, s_std = cv2.meanStdDev(src_lab)
            r_mean, r_std = cv2.meanStdDev(ref_lab)
            s_mean, s_std = s_mean.flatten(), np.maximum(s_std.flatten(), 1e-5)
            r_mean, r_std = r_mean.flatten(), r_std.flatten()
            transferred = ((src_lab - s_mean) / s_std) * r_std + r_mean
            blended_lab = cv2.addWeighted(
                src_lab, 1.0 - p["style_dna_strength"],
                transferred, p["style_dna_strength"], 0
            )
            img = cv2.cvtColor(blended_lab.astype(np.float32), cv2.COLOR_LAB2RGB)

        if p["deblur_strength"] > 0.0:
            kernel = np.array([[0, -1, 0], [-1, 5, -1], [0, -1, 0]], dtype=np.float32)
            sharpened = cv2.filter2D(img, -1, kernel)
            img = cv2.addWeighted(
                img, 1.0 - p["deblur_strength"], sharpened, p["deblur_strength"], 0
            )

        # EFFECTS
        if p["vignette"] != 0.0:
            h, w = img.shape[:2]
            yy, xx = np.ogrid[0:h, 0:w]
            cx, cy = w / 2.0, h / 2.0
            r = np.sqrt(((xx - cx) / max(cx, 1)) ** 2 + ((yy - cy) / max(cy, 1)) ** 2) / np.sqrt(2.0)
            if p["vignette"] > 0:
                factor = np.clip(1.0 - p["vignette"] * 1.3 * (r ** 2), 0.0, 1.0)
            else:
                factor = 1.0 + abs(p["vignette"]) * 1.3 * (r ** 2)
            img = (img * factor[..., None].astype(np.float32)).astype(np.float32)
        if p["grain"] > 0.0:
            rng = np.random.default_rng(7)
            noise = rng.normal(0.0, p["grain"] * 0.12, (img.shape[0], img.shape[1], 1)).astype(np.float32)
            img = img + noise
        if p["posterize_levels"] >= 2.0:
            levels = max(2.0, round(p["posterize_levels"]))
            img = np.round(np.clip(img, 0, 1) * (levels - 1.0)) / (levels - 1.0)
        if p["sepia"]:
            m = np.array([[0.393, 0.769, 0.189],
                          [0.349, 0.686, 0.168],
                          [0.272, 0.534, 0.131]], dtype=np.float32)
            img = np.dot(np.clip(img, 0, 1), m.T)
        if p["grayscale"]:
            gray = np.dot(np.clip(img, 0, 1)[..., :3], [0.299, 0.587, 0.114])[..., None]
            img = np.repeat(gray, 3, axis=2)
        if p["invert"]:
            img = 1.0 - np.clip(img, 0, 1)

        return np.ascontiguousarray(np.clip(img * 255.0, 0, 255).astype(np.uint8))

    def render_rgba(self, preview_scale=1.0):
        """The finished picture with its clear parts kept (uint8 RGBA)."""
        rgb = self.render(preview_scale)
        if rgb is None:
            return None
        _, alpha = self._composite(preview_scale)
        return straight_rgba(rgb, alpha)

    # ---------------- destructive adjust / filters ----------------
    def filtered(self, rgb, key, amount=1.0):
        img = np.clip(rgb, 0.0, 1.0).astype(np.float32)
        h, w = img.shape[:2]
        u8 = (img * 255.0).astype(np.uint8)

        if key == "gaussian":
            out = cv2.GaussianBlur(img, (0, 0), max(0.3, amount * 8.0))
        elif key == "box":
            k = max(1, int(amount * 15)) | 1
            out = cv2.blur(img, (k, k))
        elif key == "motion":
            k = max(3, int(amount * 40)) | 1
            kernel = np.zeros((k, k), np.float32)
            kernel[k // 2, :] = 1.0 / k
            out = cv2.filter2D(img, -1, kernel)
        elif key == "radial":
            acc = img.copy()
            n = 8
            for i in range(1, n):
                f = 1.0 + amount * 0.4 * i / (n - 1)
                m = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), 0.0, f)
                acc += cv2.warpAffine(img, m, (w, h), borderMode=cv2.BORDER_REFLECT)
            out = acc / float(n)
        elif key == "unsharp":
            blur = cv2.GaussianBlur(img, (0, 0), 1.5)
            out = np.clip(img + (img - blur) * amount * 2.5, 0.0, 1.0)
        elif key == "sharpen":
            kernel = np.array([[0, -1, 0], [-1, 5, -1], [0, -1, 0]], dtype=np.float32)
            out = cv2.filter2D(img, -1, kernel)
        elif key == "noise":
            rng = np.random.default_rng(3)
            out = np.clip(img + rng.normal(0.0, amount * 0.15, img.shape).astype(np.float32), 0.0, 1.0)
        elif key == "median":
            k = max(3, int(amount * 9)) | 1
            out = cv2.medianBlur(u8, k).astype(np.float32) / 255.0
        elif key == "reduce_noise":
            out = cv2.bilateralFilter(img, 7, amount * 75.0 + 5.0, 9.0)
        elif key == "pixelate":
            s = max(2, int(amount * 40))
            small = cv2.resize(img, (max(1, w // s), max(1, h // s)), interpolation=cv2.INTER_AREA)
            out = cv2.resize(small, (w, h), interpolation=cv2.INTER_NEAREST)
        elif key == "ripple":
            yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
            amp = amount * 20.0
            map_x = xx + amp * np.sin(yy / 12.0)
            map_y = yy + amp * np.cos(xx / 12.0)
            out = cv2.remap(img, map_x, map_y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
        elif key == "twirl":
            yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
            cx, cy = w / 2.0, h / 2.0
            dx, dy = xx - cx, yy - cy
            r = np.sqrt(dx * dx + dy * dy) + 1e-6
            maxr = min(cx, cy) + 1e-6
            theta = amount * 4.0 * np.clip(1.0 - r / maxr, 0.0, 1.0)
            map_x = cx + dx * np.cos(theta) - dy * np.sin(theta)
            map_y = cy + dx * np.sin(theta) + dy * np.cos(theta)
            out = cv2.remap(img, map_x, map_y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
        elif key == "emboss":
            kernel = np.array([[-2, -1, 0], [-1, 1, 1], [0, 1, 2]], dtype=np.float32)
            gray = cv2.cvtColor(u8, cv2.COLOR_RGB2GRAY).astype(np.float32) / 255.0
            out = np.repeat(np.clip(cv2.filter2D(gray, -1, kernel) + 0.5, 0, 1)[..., None], 3, axis=2)
        elif key == "find_edges":
            gray = cv2.cvtColor(u8, cv2.COLOR_RGB2GRAY)
            gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
            gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
            mag = np.clip(np.sqrt(gx * gx + gy * gy), 0, 255) / 255.0
            out = np.repeat(1.0 - mag[..., None], 3, axis=2)
        elif key == "edge_enhance":
            blur = cv2.GaussianBlur(img, (0, 0), 1.2)
            out = np.clip(img + (img - blur) * 1.8, 0.0, 1.0)
        elif key == "high_pass":
            gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
            hp = gray - cv2.GaussianBlur(gray, (0, 0), max(1.0, amount * 6.0)) + 0.5
            out = np.repeat(np.clip(hp, 0, 1)[..., None], 3, axis=2)
        elif key == "oil":
            out = cv2.stylization(u8, sigma_s=max(1.0, amount * 80.0), sigma_r=0.3).astype(np.float32) / 255.0
        elif key == "cartoon":
            gray = cv2.cvtColor(u8, cv2.COLOR_RGB2GRAY)
            gray = cv2.medianBlur(gray, 5)
            edges = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C,
                                          cv2.THRESH_BINARY, 9, 9)
            color = cv2.bilateralFilter(u8, 9, 250, 250)
            cart = cv2.bitwise_and(color, cv2.cvtColor(edges, cv2.COLOR_GRAY2RGB))
            out = cart.astype(np.float32) / 255.0
        elif key == "sketch":
            gray = cv2.cvtColor(u8, cv2.COLOR_RGB2GRAY)
            inv = 255 - cv2.GaussianBlur(gray, (0, 0), max(1.0, amount * 10.0))
            dodge = cv2.divide(gray, 255 - inv, scale=256)
            out = np.repeat((dodge.astype(np.float32) / 255.0)[..., None], 3, axis=2)
        elif key == "glow":
            blur = cv2.GaussianBlur(img, (0, 0), max(2.0, amount * 18.0))
            out = 1.0 - (1.0 - img) * (1.0 - blur * 0.8)
        elif key == "vignette":
            yy, xx = np.ogrid[0:h, 0:w]
            cx, cy = w / 2.0, h / 2.0
            r = np.sqrt(((xx - cx) / max(cx, 1)) ** 2 + ((yy - cy) / max(cy, 1)) ** 2) / np.sqrt(2.0)
            out = img * np.clip(1.0 - amount * 1.3 * (r ** 2), 0, 1)[..., None]
        elif key == "grain":
            rng = np.random.default_rng(11)
            out = np.clip(img + rng.normal(0.0, amount * 0.12, img.shape).astype(np.float32), 0, 1)
        else:
            out = img
        return np.clip(out, 0.0, 1.0).astype(np.float32)

    def adjust_active_layer(self, kind, **kw):
        layer = self.active_layer()
        if layer is None or layer.locked:
            return
        img = np.clip(layer.rgba[:, :, :3], 0, 1).astype(np.float32)
        if kind == "brightness_contrast":
            b = kw.get("brightness", 0.0)
            c = kw.get("contrast", 0.0)
            img = img + b
            img = (img - 0.5) * max(0.05, 1.0 + c) + 0.5
        elif kind == "hue_sat":
            hsv = cv2.cvtColor(img, cv2.COLOR_RGB2HSV)
            hsv[..., 0] = (hsv[..., 0] + kw.get("hue", 0.0)) % 360.0
            hsv[..., 1] = np.clip(hsv[..., 1] * max(0.0, 1.0 + kw.get("sat", 0.0)), 0, 1)
            hsv[..., 2] = np.clip(hsv[..., 2] * max(0.0, 1.0 + kw.get("light", 0.0)), 0, 1)
            img = cv2.cvtColor(hsv, cv2.COLOR_HSV2RGB)
        elif kind == "color_balance":
            img = img.copy()
            img[:, :, 0] = img[:, :, 0] + kw.get("cyan_red", 0.0) * 0.2
            img[:, :, 1] = img[:, :, 1] + kw.get("magenta_green", 0.0) * 0.2
            img[:, :, 2] = img[:, :, 2] + kw.get("yellow_blue", 0.0) * 0.2
        elif kind == "posterize":
            levels = max(2, int(kw.get("levels", 6)))
            img = np.round(img * (levels - 1)) / (levels - 1)
        elif kind == "threshold":
            t = kw.get("level", 0.5)
            gray = np.dot(img, [0.299, 0.587, 0.114])
            img = np.repeat((gray >= t).astype(np.float32)[..., None], 3, axis=2)
        elif kind == "auto_tone" or kind == "auto_contrast":
            img = self._auto_levels(img)
        elif kind == "auto_color":
            for c in range(3):
                ch = img[:, :, c]
                lo, hi = np.percentile(ch, 1.0), np.percentile(ch, 99.0)
                if hi - lo > 1e-4:
                    img[:, :, c] = np.clip((ch - lo) / (hi - lo), 0, 1)
        elif kind == "desaturate":
            gray = np.dot(img, [0.299, 0.587, 0.114])[..., None]
            img = np.repeat(gray, 3, axis=2)
        elif kind == "invert":
            img = 1.0 - img
        elif kind == "sepia":
            m = np.array([[0.393, 0.769, 0.189],
                          [0.349, 0.686, 0.168],
                          [0.272, 0.534, 0.131]], dtype=np.float32)
            img = np.clip(np.dot(img, m.T), 0, 1)
        elif kind == "levels":
            black = kw.get("black", 0.0)
            white = kw.get("white", 1.0)
            if white - black > 1e-3:
                img = np.clip((img - black) / (white - black), 0, 1)
        self._apply_to_active(img)

    # ---------------- image level operations ----------------
    def resize_image(self, w, h):
        for layer in self.layers:
            layer.rgba = cv2.resize(layer.rgba, (w, h), interpolation=cv2.INTER_AREA)
            if layer.mask is not None:
                layer.mask = cv2.resize(layer.mask, (w, h), interpolation=cv2.INTER_LINEAR)
        self.canvas_size = (w, h)
        self.selection = None

    def resize_canvas(self, w, h, anchor="center"):
        cw, ch = self.canvas_size
        if anchor == "top-left":
            ox, oy = 0, 0
        else:
            ox, oy = (w - cw) // 2, (h - ch) // 2
        for layer in self.layers:
            new = np.zeros((h, w, 4), dtype=np.float32)
            sx1, sy1 = max(0, -ox), max(0, -oy)
            dx1, dy1 = max(0, ox), max(0, oy)
            copy_w = min(cw - sx1, w - dx1)
            copy_h = min(ch - sy1, h - dy1)
            if copy_w > 0 and copy_h > 0:
                new[dy1:dy1 + copy_h, dx1:dx1 + copy_w] = \
                    layer.rgba[sy1:sy1 + copy_h, sx1:sx1 + copy_w]
            layer.rgba = new
            if layer.mask is not None:
                nm = np.zeros((h, w), dtype=np.float32)
                if copy_w > 0 and copy_h > 0:
                    nm[dy1:dy1 + copy_h, dx1:dx1 + copy_w] = \
                        layer.mask[sy1:sy1 + copy_h, sx1:sx1 + copy_w]
                layer.mask = nm
        self.canvas_size = (w, h)
        self.selection = None

    def rotate_canvas(self, k):
        """Rotate the whole document by k * 90 degrees."""
        k = k % 4
        if k == 0:
            return
        for layer in self.layers:
            layer.rgba = np.ascontiguousarray(np.rot90(layer.rgba, k))
            if layer.mask is not None:
                layer.mask = np.ascontiguousarray(np.rot90(layer.mask, k))
        cw, ch = self.canvas_size
        if k in (1, 3):
            self.canvas_size = (ch, cw)
        if self.selection is not None:
            self.selection = np.ascontiguousarray(np.rot90(self.selection, k))

    def flip_canvas(self, horizontal=True):
        axis = 1 if horizontal else 0
        for layer in self.layers:
            layer.rgba = np.ascontiguousarray(np.flip(layer.rgba, axis))
            if layer.mask is not None:
                layer.mask = np.ascontiguousarray(np.flip(layer.mask, axis))
        if self.selection is not None:
            self.selection = np.ascontiguousarray(np.flip(self.selection, axis))

    def trim(self):
        rgb = self.composite_layers(1.0)
        if rgb is None:
            return
        alpha = np.zeros(rgb.shape[:2], np.uint8)
        for layer in self.layers:
            if layer.visible:
                a = layer.rgba[:, :, 3] * layer.opacity
                alpha = np.maximum(alpha, (a > 0.02).astype(np.uint8))
        if alpha.max() == 0:
            return
        ys, xs = np.where(alpha > 0)
        x1, x2 = int(xs.min()), int(xs.max()) + 1
        y1, y2 = int(ys.min()), int(ys.max()) + 1
        for layer in self.layers:
            layer.rgba = np.ascontiguousarray(layer.rgba[y1:y2, x1:x2])
            if layer.mask is not None:
                layer.mask = np.ascontiguousarray(layer.mask[y1:y2, x1:x2])
        self.canvas_size = (x2 - x1, y2 - y1)
        self.selection = None

    def transform_layer(self, scale=1.0, angle=0.0, flip_h=False, flip_v=False):
        layer = self.active_layer()
        if layer is None:
            return
        img = layer.rgba
        h, w = img.shape[:2]
        if flip_h:
            img = np.ascontiguousarray(np.flip(img, 1))
        if flip_v:
            img = np.ascontiguousarray(np.flip(img, 0))
        if scale != 1.0 or angle != 0.0:
            m = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), angle, max(0.01, scale))
            img = cv2.warpAffine(img, m, (w, h), flags=cv2.INTER_LINEAR,
                                 borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))
        layer.rgba = img.astype(np.float32)
        if layer.mask is not None and scale == 1.0 and angle == 0.0:
            if flip_h:
                layer.mask = np.ascontiguousarray(np.flip(layer.mask, 1))
            if flip_v:
                layer.mask = np.ascontiguousarray(np.flip(layer.mask, 0))

    # ---------------- selection ----------------
    def _sel_canvas(self):
        cw, ch = self.canvas_size
        return np.zeros((ch, cw), dtype=np.float32), cw, ch

    def select_all(self):
        if self.canvas_size is None:
            return
        mask, cw, ch = self._sel_canvas()
        mask[:] = 1.0
        self.selection = mask

    def clear_selection(self):
        self.selection = None

    def set_rect_selection(self, rect, ellipse=False):
        if self.canvas_size is None:
            return
        mask, cw, ch = self._sel_canvas()
        x1, y1, x2, y2 = rect
        x1, x2 = sorted((max(0, min(cw, int(x1))), max(0, min(cw, int(x2)))))
        y1, y2 = sorted((max(0, min(ch, int(y1))), max(0, min(ch, int(y2)))))
        if x2 - x1 < 1 or y2 - y1 < 1:
            self.selection = mask
            return
        if ellipse:
            cv2.ellipse(mask, ((x1 + x2) // 2, (y1 + y2) // 2),
                        ((x2 - x1) // 2, (y2 - y1) // 2), 0, 0, 360, 1.0, -1)
        else:
            mask[y1:y2, x1:x2] = 1.0
        self.selection = mask

    def set_polygon_selection(self, pts):
        if self.canvas_size is None or len(pts) < 3:
            return
        mask, cw, ch = self._sel_canvas()
        poly = np.array(pts, dtype=np.int32).reshape(-1, 1, 2)
        cv2.fillPoly(mask, [poly], 1.0)
        self.selection = mask

    def set_selection_mask(self, mask):
        self.selection = mask.astype(np.float32)

    def invert_selection(self):
        if self.canvas_size is None:
            return
        if self.selection is None:
            self.selection = np.zeros((self.canvas_size[1], self.canvas_size[0]), np.float32)
        else:
            self.selection = 1.0 - self.selection

    def feather_selection(self, radius):
        if self.selection is None or radius <= 0:
            return
        k = int(radius) * 2 + 1
        self.selection = cv2.GaussianBlur(self.selection, (k, k), 0)

    def grow_selection(self, px):
        if self.selection is None:
            return
        k = np.ones((max(1, int(px) * 2 + 1),) * 2, np.uint8)
        self.selection = cv2.dilate(self.selection, k)

    def magic_wand_selection(self, x, y, tolerance=24):
        comp = self.composite_layers(1.0)
        if comp is None:
            return
        u8 = np.ascontiguousarray((np.clip(comp, 0, 1) * 255).astype(np.uint8))
        h, w = u8.shape[:2]
        x = max(0, min(w - 1, int(x)))
        y = max(0, min(h - 1, int(y)))
        flood = np.zeros((h + 2, w + 2), np.uint8)
        mask = np.zeros((h + 2, w + 2), np.uint8)
        cv2.floodFill(u8, flood, (x, y), (0, 0, 0),
                      loDiff=(tolerance,) * 3, upDiff=(tolerance,) * 3,
                      flags=4 | (255 << 8) | cv2.FLOODFILL_MASK_ONLY)
        sel = flood[1:-1, 1:-1].astype(np.float32)
        self.selection = np.clip(sel, 0.0, 1.0)

    def select_subject(self):
        comp = self.composite_layers(1.0)
        if comp is None:
            return
        u8 = np.ascontiguousarray((np.clip(comp, 0, 1) * 255).astype(np.uint8))
        h, w = u8.shape[:2]
        rect = (int(w * 0.05), int(h * 0.05), int(w * 0.9), int(h * 0.9))
        mask = np.zeros((h, w), np.uint8)
        bgd = np.zeros((1, 65), np.float64)
        fgd = np.zeros((1, 65), np.float64)
        try:
            cv2.grabCut(u8, mask, rect, bgd, fgd, 3, cv2.GC_INIT_WITH_RECT)
            fg = np.where((mask == 2) | (mask == 0), 0.0, 1.0).astype(np.float32)
            self.selection = cv2.GaussianBlur(fg, (5, 5), 0)
        except Exception:
            self.selection = None
            raise

    def selection_bounds(self):
        if self.selection is None:
            return None
        ys, xs = np.where(self.selection > 0.5)
        if len(xs) == 0:
            return None
        return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1

    # ---------------- clipboard, fill, stroke ----------------
    def selection_patch(self):
        """Copy the selected part of the active layer. Returns a dict or None."""
        layer = self.active_layer()
        if layer is None or self.selection is None:
            return None
        h, w = layer.rgba.shape[:2]
        sel = self.selection_at(w, h)
        if sel is None:
            return None
        # Include soft edges, so a feathered selection keeps its fade.
        ys, xs = np.where(sel > 0.002)
        if len(xs) == 0:
            return None
        x1, y1 = int(xs.min()), int(ys.min())
        x2, y2 = int(xs.max()) + 1, int(ys.max()) + 1
        patch = layer.rgba[y1:y2, x1:x2].copy()
        mask = np.clip(sel[y1:y2, x1:x2], 0.0, 1.0)
        if layer.mask is not None:
            mask = mask * layer.mask[y1:y2, x1:x2]
        patch[:, :, 3] *= mask
        return {"rgba": patch.astype(np.float32), "x": x1, "y": y1,
                "name": f"{layer.name} Selection"}

    def clip_alpha_for(self, index):
        """The alpha a clipped layer is limited to, or None when it is free."""
        if index <= 0 or index >= len(self.layers):
            return None
        layer = self.layers[index]
        if not layer.clipped:
            return None
        below = self.layers[index - 1]
        if below.group != layer.group:
            return None
        start = index - 1
        while start > 0 and self.layers[start - 1].group == layer.group:
            start -= 1
        if index == start:
            return None
        if not below.visible or below.opacity <= 0.0:
            return None
        h, w = layer.rgba.shape[:2]
        alpha = below.rgba[:, :, 3]
        if below.mask is not None:
            alpha = alpha * below.mask
        if alpha.shape[:2] != (h, w):
            alpha = cv2.resize(alpha, (w, h), interpolation=cv2.INTER_LINEAR)
        return np.clip(alpha, 0.0, 1.0).astype(np.float32)

    def fill_selection(self, color, opacity=1.0):
        layer = self.active_layer()
        if layer is None or layer.locked:
            return
        h, w = layer.rgba.shape[:2]
        sel = self.selection_at(w, h)
        if sel is None:
            sel = np.ones((h, w), np.float32)
        m = (sel * opacity)[:, :, None]
        col = np.array([color[0] / 255.0, color[1] / 255.0, color[2] / 255.0], np.float32)
        layer.rgba[:, :, :3] = col * m + layer.rgba[:, :, :3] * (1.0 - m)
        layer.rgba[:, :, 3:4] = np.maximum(layer.rgba[:, :, 3:4], m)

    def stroke_selection(self, color, width=3):
        layer = self.active_layer()
        if layer is None or self.canvas_size is None or layer.locked:
            return
        h, w = layer.rgba.shape[:2]
        mask = np.zeros((h, w), np.uint8)
        if self.selection is None:
            mask[:] = 1
        else:
            mask = (self.selection_at(w, h) > 0.5).astype(np.uint8)
        cnts, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        col = (color[0] / 255.0, color[1] / 255.0, color[2] / 255.0, 1.0)
        cv2.drawContours(layer.rgba, cnts, -1, col, max(1, int(width)), cv2.LINE_AA)

    def clear_active_pixels(self):
        layer = self.active_layer()
        if layer is None or layer.locked:
            return
        h, w = layer.rgba.shape[:2]
        sel = self.selection_at(w, h)
        if sel is None:
            layer.rgba[:, :, 3] = 0.0
        else:
            layer.rgba[:, :, 3] *= (1.0 - np.clip(sel, 0, 1))

    def content_aware_fill(self):
        layer = self.active_layer()
        if layer is None or self.selection is None or layer.locked:
            return
        h, w = layer.rgba.shape[:2]
        mask = (self.selection_at(w, h) > 0.5).astype(np.uint8) * 255
        if mask.max() == 0:
            return
        u8 = (np.clip(layer.rgba[:, :, :3], 0, 1) * 255).astype(np.uint8)
        fixed = cv2.inpaint(u8, mask, 5, cv2.INPAINT_TELEA)
        new_rgb = fixed.astype(np.float32) / 255.0
        m = (mask > 0)[..., None]
        layer.rgba[:, :, :3] = np.where(m, new_rgb, layer.rgba[:, :, :3])
        layer.rgba[:, :, 3] = np.where(m[..., 0], 1.0, layer.rgba[:, :, 3])

    # ---------------- masks ----------------
    def add_mask_from_selection(self):
        layer = self.active_layer()
        if layer is None or self.canvas_size is None:
            return
        h, w = layer.rgba.shape[:2]
        sel = self.selection_at(w, h)
        layer.mask = np.ones((h, w), np.float32) if sel is None else np.clip(sel, 0, 1)

    def remove_mask(self):
        layer = self.active_layer()
        if layer is not None:
            layer.mask = None

    def apply_mask(self):
        layer = self.active_layer()
        if layer is None or layer.mask is None:
            return
        layer.rgba[:, :, 3] *= np.clip(layer.mask, 0, 1)
        layer.mask = None

    # ---------------- background removal ----------------
    def _clean_alpha(self, alpha, feather=2, shrink=1):
        """Erode the edge, then soften it."""
        a = np.clip(alpha, 0.0, 1.0).astype(np.float32)
        if shrink and shrink > 0:
            s = int(shrink) * 2 + 1
            a = cv2.erode(a, np.ones((s, s), np.uint8))
        if feather and feather > 0:
            k = int(feather) * 2 + 1
            a = cv2.GaussianBlur(a, (k, k), 0)
        return np.clip(a, 0.0, 1.0).astype(np.float32)

    def _removal_source(self, max_side=1400):
        """Small RGB picture (uint8) used to find the background.

        The active layer is used when it covers the picture; else the merge.
        """
        layer = self.active_layer()
        rgb = None
        if layer is not None and layer.rgba is not None:
            alpha = layer.rgba[:, :, 3]
            if alpha.size and float(np.count_nonzero(alpha > 0.02)) / float(alpha.size) > 0.6:
                rgb = layer.rgba[:, :, :3]
        if rgb is None:
            comp = self.composite_layers(1.0)
            if comp is None:
                return None
            rgb = comp
        h, w = rgb.shape[:2]
        scale = min(1.0, float(max_side) / float(max(h, w)))
        if scale < 1.0:
            rgb = cv2.resize(rgb, (max(1, int(round(w * scale))), max(1, int(round(h * scale)))),
                             interpolation=cv2.INTER_AREA)
        return np.ascontiguousarray(np.clip(rgb * 255.0, 0, 255).astype(np.uint8))

    @staticmethod
    def _border_colors(u8):
        """Up to three colors taken from the border of the picture."""
        h, w = u8.shape[:2]
        b = max(1, int(min(h, w) * 0.02))
        strips = (u8[:b, :].reshape(-1, 3), u8[-b:, :].reshape(-1, 3),
                  u8[:, :b].reshape(-1, 3), u8[:, -b:].reshape(-1, 3))
        px = np.concatenate(strips, axis=0).astype(np.float32)
        if px.shape[0] > 4000:
            px = px[::max(1, px.shape[0] // 4000)]
        if px.shape[0] < 8:
            return np.median(px, axis=0, keepdims=True)
        crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 10, 1.0)
        try:
            _best, labels, centers = cv2.kmeans(px, 3, None, crit, 2, cv2.KMEANS_PP_CENTERS)
            counts = np.bincount(labels.ravel(), minlength=len(centers))
            refs = centers[counts >= max(3, int(len(px) * 0.05))]
        except cv2.error:
            refs = None
        if refs is None or len(refs) == 0:
            refs = np.median(px, axis=0, keepdims=True)
        return np.asarray(refs, dtype=np.float32)

    @staticmethod
    def _border_parts(mask):
        """Keep only the parts of a mask that touch the picture border."""
        m = mask.astype(np.uint8)
        if m.max() == 0:
            return m
        num, labels = cv2.connectedComponents(m, 8)
        if num <= 1:
            return m
        edge = np.unique(np.concatenate([labels[0, :], labels[-1, :],
                                         labels[:, 0], labels[:, -1]]))
        edge = edge[edge != 0]
        if edge.size == 0:
            return np.zeros_like(m)
        return np.isin(labels, edge).astype(np.uint8)

    @classmethod
    def _auto_background_mask(cls, u8):
        """Find the plain background: colors near the border colors, joined to the border."""
        h, w = u8.shape[:2]
        smallest = min(h, w)
        work = u8
        if smallest > 700:
            f = 700.0 / smallest
            work = cv2.resize(u8, (max(1, int(w * f)), max(1, int(h * f))),
                              interpolation=cv2.INTER_AREA)
        refs = cls._border_colors(work)
        f = work.astype(np.float32)
        dist = None
        for ref in refs:
            d = np.sqrt(((f - ref) ** 2).sum(axis=2))
            dist = d if dist is None else np.minimum(dist, d)
        peak = float(dist.max())
        if peak <= 1.0:
            return np.zeros((h, w), np.uint8)
        dn8 = np.ascontiguousarray(np.clip(dist / peak * 255.0, 0, 255).astype(np.uint8))
        try:
            thr, _ = cv2.threshold(dn8, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        except cv2.error:
            thr = 40.0
        thr = float(np.clip(thr, 8.0, 150.0))
        bg = (dn8 <= thr).astype(np.uint8)
        if bg.mean() < 0.01 or bg.mean() > 0.99:
            return np.zeros((h, w), np.uint8)
        bg = cls._border_parts(bg)
        if bg.mean() < 0.005:
            return np.zeros((h, w), np.uint8)
        if work is not u8:
            bg = cv2.resize(bg, (w, h), interpolation=cv2.INTER_NEAREST)
        return bg

    def background_alpha_auto(self, feather=2, shrink=1):
        """Find the subject on a plain background. Returns alpha (1 = keep)."""
        u8 = self._removal_source()
        if u8 is None:
            return None
        bg = self._auto_background_mask(u8)
        if bg.max() == 0:
            return None
        return self._clean_alpha(1.0 - bg.astype(np.float32), feather, shrink)

    def background_alpha_color(self, color, tolerance=32, feather=2, shrink=1,
                               everywhere=False):
        """Alpha (1 = keep) that clears every pixel near the given color.

        With everywhere=True the colour goes from the whole picture, not only
        from the parts that touch the border.
        """
        u8 = self._removal_source(1600)
        if u8 is None:
            return None
        target = np.asarray([float(c) for c in color], dtype=np.float32)
        diff = np.sqrt(((u8.astype(np.float32) - target) ** 2).sum(axis=2))
        bg = (diff <= float(max(1, int(tolerance)))).astype(np.uint8)
        if bg.max() == 0:
            return None
        if not everywhere:
            bg = self._border_parts(bg)
            if bg.max() == 0:
                return None
        return self._clean_alpha(1.0 - bg.astype(np.float32), feather, shrink)

    def background_color_at_corner(self):
        """The mean color of the four corners. Used as the color preset."""
        comp = self.composite_layers(1.0)
        if comp is None:
            return None
        h, w = comp.shape[:2]
        patches = (comp[0, 0], comp[0, w - 1], comp[h - 1, 0], comp[h - 1, w - 1])
        mean = np.mean(np.array(patches, dtype=np.float32), axis=0)
        return (int(mean[0] * 255), int(mean[1] * 255), int(mean[2] * 255))

    def apply_background_alpha(self, alpha, bg_color=None):
        """Multiply the active layer alpha by the mask. Also clears color fringes."""
        layer = self.active_layer()
        if layer is None or alpha is None or layer.locked:
            return False
        h, w = layer.rgba.shape[:2]
        a = alpha
        if a.shape[:2] != (h, w):
            interp = cv2.INTER_AREA if a.shape[0] > h else cv2.INTER_LINEAR
            a = cv2.resize(a, (w, h), interpolation=interp)
        a = np.clip(a, 0.0, 1.0).astype(np.float32)
        layer.rgba[:, :, 3] *= a
        if bg_color is not None:
            self._remove_color_fringe(layer, a, bg_color)
        layer._pv_cache = None
        self._cached_composite = None
        return True

    @staticmethod
    def _remove_color_fringe(layer, a, bg_color):
        """Take the background color back out of the soft edge pixels."""
        edge = (a > 0.02) & (a < 0.98)
        if not edge.any():
            return
        c = np.asarray(bg_color, dtype=np.float32) / 255.0
        px = layer.rgba[edge]
        t = a[edge][:, None]
        fixed = (px[:, :3] - (1.0 - t) * c) / np.maximum(t, 0.25)
        px[:, :3] = np.clip(fixed, 0.0, 1.0)
        layer.rgba[edge] = px

    def export_psd(self, path):
        """Save every layer to one PSD file."""
        if not self.layers or self.canvas_size is None:
            return False
        rgb, a = self._composite(1.0)
        if rgb is None:
            return False
        comp = np.dstack([rgb, np.clip(a, 0.0, 1.0)]).astype(np.float32)
        write_psd(path, self.canvas_size, self.layers, comp)
        return True

    # ---------------- project files ----------------
    def save_project(self, path, scene=None):
        meta = {
            "version": PROJECT_VERSION,
            "scene3d": scene,
            "canvas": list(self.canvas_size) if self.canvas_size else None,
            "groups": self.groups,
            "layers": [
                {"name": l.name, "visible": bool(l.visible), "opacity": float(l.opacity),
                 "blend": l.blend_mode, "locked": bool(l.locked),
                 "mask": l.mask is not None, "effects": l.effects,
                 "group": l.group, "clipped": bool(l.clipped), "text": l.text_info}
                for l in self.layers
            ],
            "params": self.params,
        }
        payload = {"__meta__": np.array(json.dumps(meta))}
        for i, layer in enumerate(self.layers):
            payload[f"rgba_{i}"] = layer.rgba
            payload[f"mask_{i}"] = layer.mask if layer.mask is not None else np.zeros((1, 1), np.float32)
        with open(path, "wb") as fh:
            np.savez_compressed(fh, **payload)

    def load_project(self, path):
        data = np.load(path, allow_pickle=False)
        meta = json.loads(str(data["__meta__"]))
        version = int(meta.get("version", 1))
        self.last_scene = meta.get("scene3d")
        self.canvas_size = tuple(meta["canvas"]) if meta.get("canvas") else None
        self.groups = []
        for grp in meta.get("groups", []) or []:
            if isinstance(grp, dict) and grp.get("name"):
                self.groups.append({"name": str(grp["name"]),
                                    "visible": bool(grp.get("visible", True)),
                                    "opacity": float(grp.get("opacity", 1.0)),
                                    "blend": str(grp.get("blend", "Normal"))})
        self.layers = []
        for i, lm in enumerate(meta["layers"]):
            rgba = data[f"rgba_{i}"].astype(np.float32)
            mask = None
            if lm.get("mask"):
                m = data[f"mask_{i}"].astype(np.float32)
                if m.ndim == 2 and m.shape == rgba.shape[:2]:
                    mask = m
            layer = Layer(lm["name"], rgba, lm.get("visible", True),
                          lm.get("opacity", 1.0), lm.get("blend", "Normal"),
                          mask, lm.get("locked", False), lm.get("effects"))
            if version >= 3:
                gname = lm.get("group")
                layer.group = gname if self.group_info(gname) is not None else None
                layer.clipped = bool(lm.get("clipped", False))
                layer.text_info = lm.get("text")
            self.layers.append(layer)
        for layer in self.layers:
            if layer.effects:
                base = default_effects()
                for key, val in layer.effects.items():
                    if key in base and isinstance(val, dict):
                        base[key].update(val)
                layer.effects = base
        p = dict(DEFAULT_PARAMS)
        p.update({k: v for k, v in meta.get("params", {}).items() if k in DEFAULT_PARAMS})
        self.params = p
        self.active_layer_idx = 0
        self.selection = None


# ----------------------------------------------------------------------------
# Canvas
# ----------------------------------------------------------------------------
class PhotoshopCanvas(QWidget):
    """Interactive canvas: painting, selecting, cropping, zoom, pan and split view."""

    def __init__(self, app_ref):
        super().__init__()
        self.app_ref = app_ref
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.setMinimumSize(400, 300)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self.before_pixmap = None
        self.after_pixmap = None
        self.split_mode = False
        self.split_ratio = 0.5
        self.dragging_split = False
        self.show_checker = True
        self.onion_pixmaps = []

        # Quick marks drawn on top of the picture while the next preview renders
        self.stroke_overlay = None
        self._overlay_canvas = (0, 0)
        self._ruler_font = QFont("Segoe UI", 7)
        self._badge_font = QFont("Segoe UI", 9, QFont.Weight.Bold)

        # View
        self.zoom = 1.0
        self.fit_mode = True
        self.pan = QPointF(0.0, 0.0)
        self.panning = False
        self.space_down = False
        self.last_pan_pos = None
        self.view_scale = 1.0

        # Tools
        self.active_tool = "brush"
        self.brush_size = 25
        self.brush_hardness = 0.8
        self.brush_opacity = 1.0
        self.brush_roundness = 1.0
        self.brush_angle = 0.0
        self.taper = 0
        self.use_pressure = False
        self.pressure = 1.0
        self.dual_enabled = False
        self.dual_size = 50
        self.dual_opacity = 60
        self.dual_distance = 55
        self.stroke_traveled = 0.0
        self.brush_color = (59, 130, 246)
        self.bg_color = (255, 255, 255)
        self.spacing = 10
        self.scatter = 0
        self.brush_mode = "Normal"
        self.is_drawing = False
        self.last_img_pt = None
        self.drag_start_pt = None
        self.hover_pt = None

        # Clone / heal
        self.clone_source = None
        self.clone_offset = None

        # View extras
        self.rotation = 0.0
        self.show_rulers = True
        self.show_guides = True
        self.guides_h = []
        self.guides_v = []
        self.drag_guide = None
        self.drag_guide_pos = None
        self.crop_aspect = None
        self.stab_amount = 0
        self.pressure_curve = 1.0
        self._stable_pt = None

        # Pen / path: each line is a separate path. Only one path is in edit.
        self.pen_paths = []
        self.pen_active = -1
        self.pen_drag_index = None
        self.pen_selected = None
        self.pen_handle_drag = None
        self.pen_grab = (0, 0)
        self.path_points = []

        # Lasso
        self.lasso_points = []

        # Selection display
        self.selection_rect = None
        self.selection_ellipse = False
        self.image_draw_rect = QRect()
        self._checker_pix = None
        self.preview_scale = 1.0

    # ---------- view helpers ----------
    def set_pixmaps(self, before_pix, after_pix):
        self.before_pixmap = before_pix
        self.set_after_pixmap(after_pix)

    def set_after_pixmap(self, after_pix):
        """New picture from the preview thread. The drawn stroke marks are done."""
        self.after_pixmap = after_pix
        if self.app_ref.engine.canvas_size:
            cw = max(1, self.app_ref.engine.canvas_size[0])
            self.preview_scale = max(0.01, after_pix.width() / cw)
        if not getattr(self, "is_drawing", False):
            # Keep the quick marks until the stroke ends: the new picture may
            # be a few dabs behind.
            self.stroke_overlay = None
        self.update()

    def begin_stroke_overlay(self):
        """Make a clear sheet for quick brush marks."""
        if self.after_pixmap is None:
            self.stroke_overlay = None
            return
        size = self.after_pixmap.size()
        self._overlay_canvas = self.app_ref.engine.canvas_size or (0, 0)
        if self.stroke_overlay is None or self.stroke_overlay.size() != size:
            self.stroke_overlay = QImage(size, QImage.Format.Format_ARGB32_Premultiplied)
        self.stroke_overlay.fill(Qt.GlobalColor.transparent)

    def _overlay_dab(self, cx, cy, radius, color):
        """Draw one soft dot on the quick sheet. This is cheap."""
        img = self.stroke_overlay
        if img is None:
            return
        cw, ch = self._overlay_canvas
        if cw <= 0 or ch <= 0 or img.isNull():
            return
        sx = img.width() / float(cw)
        sy = img.height() / float(ch)
        px, py = cx * sx, cy * sy
        r = max(1.0, radius * max(sx, sy) * 1.05)
        alpha = int(255 * max(0.03, min(1.0, self.brush_opacity)))
        solid = QColor(int(color[0]), int(color[1]), int(color[2]), alpha)
        clear = QColor(int(color[0]), int(color[1]), int(color[2]), 0)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        grad = QRadialGradient(QPointF(px, py), r)
        hard = max(0.0, min(0.95, self.brush_hardness))
        grad.setColorAt(0.0, solid)
        grad.setColorAt(hard, solid)
        grad.setColorAt(1.0, clear)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(grad))
        p.drawEllipse(QPointF(px, py), r, r)
        p.end()
        self.update()

    def set_split_mode(self, enabled):
        self.split_mode = enabled
        self.update()
        if enabled:
            self.app_ref.update_preview(0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        app = getattr(self, "app_ref", None)
        if app is not None and app.engine.layers:
            app.update_preview(150)

    def set_zoom(self, zoom, fit=False):
        self.fit_mode = fit
        self.zoom = max(0.02, min(32.0, zoom))
        self.update()
        self.app_ref.update_zoom_label()

    def zoom_by(self, factor):
        self.set_zoom(self.view_scale * factor, fit=False)

    def zoom_at(self, widget_pos, factor):
        """Zoom and keep the image point under the mouse in place."""
        img_pt = self._widget_to_image_coords(widget_pos.toPoint())
        if img_pt is None:
            self.zoom_by(factor)
            return
        self.zoom = max(0.02, min(32.0, self.zoom * factor))
        self.fit_mode = False
        self.update()
        r = self._calc_draw_rect()
        cw, ch = self.app_ref.engine.canvas_size or (1, 1)
        if r.width() <= 0 or r.height() <= 0:
            return
        wx = r.x() + (img_pt[0] / cw) * r.width()
        wy = r.y() + (img_pt[1] / ch) * r.height()
        self.pan = QPointF(self.pan.x() + (widget_pos.x() - wx),
                           self.pan.y() + (widget_pos.y() - wy))
        self.update()
        self.app_ref.update_zoom_label()

    def rotate_view(self, degrees):
        self.rotation = (self.rotation + degrees) % 360.0
        self.update()

    def reset_view(self):
        self.rotation = 0.0
        self.pan = QPointF(0.0, 0.0)
        self.update()

    def _unrotate_point(self, pos):
        if not self.rotation:
            return QPointF(pos.x(), pos.y())
        r = self.image_draw_rect
        if r.isNull():
            return QPointF(pos.x(), pos.y())
        cx = r.x() + r.width() / 2.0
        cy = r.y() + r.height() / 2.0
        a = -np.deg2rad(self.rotation)
        dx, dy = pos.x() - cx, pos.y() - cy
        return QPointF(cx + dx * np.cos(a) - dy * np.sin(a),
                       cy + dx * np.sin(a) + dy * np.cos(a))

    def _snap(self, x, y):
        """Pull a point onto a guide when it is close."""
        if not self.show_guides:
            return x, y
        tol = max(1.0, 6.0 / max(0.05, self.view_scale))
        for gx in self.guides_v:
            if abs(x - gx) <= tol:
                x = gx
                break
        for gy in self.guides_h:
            if abs(y - gy) <= tol:
                y = gy
                break
        return x, y

    def clear_guides(self):
        self.guides_h = []
        self.guides_v = []
        self.update()

    def _stabilize(self, pt):
        if self._stable_pt is None:
            self._stable_pt = pt
            return pt
        k = max(0.05, 1.0 - min(95, int(self.stab_amount)) / 100.0)
        nx = self._stable_pt[0] + (pt[0] - self._stable_pt[0]) * k
        ny = self._stable_pt[1] + (pt[1] - self._stable_pt[1]) * k
        self._stable_pt = (int(round(nx)), int(round(ny)))
        return self._stable_pt

    def fit_to_window(self):
        self.pan = QPointF(0.0, 0.0)
        self.set_zoom(1.0, fit=True)

    def actual_size(self):
        self.pan = QPointF(0.0, 0.0)
        self.set_zoom(1.0, fit=False)

    def _calc_draw_rect(self):
        if self.after_pixmap is None:
            return QRect()
        iw = max(1, self.after_pixmap.width())
        ih = max(1, self.after_pixmap.height())
        if self.fit_mode:
            scale = min(self.width() / iw, self.height() / ih)
        else:
            # self.zoom is a true document zoom (1.0 = one screen pixel per image pixel)
            scale = self.zoom / max(0.01, self.preview_scale)
        self.view_scale = max(0.01, scale * self.preview_scale)
        w = max(1, int(iw * self.view_scale))
        h = max(1, int(ih * self.view_scale))
        x = (self.width() - w) // 2 + int(self.pan.x())
        y = (self.height() - h) // 2 + int(self.pan.y())
        return QRect(x, y, w, h)

    def _widget_to_image_coords(self, pos, clamp=False, allow_outside=False):
        """Widget point to image pixel. clamp pulls points outside onto the edge.
        allow_outside keeps a pen point past the picture edge as it is."""
        if self.after_pixmap is None or self.app_ref.engine.canvas_size is None:
            return None
        r = self.image_draw_rect
        if r.isNull():
            return None
        pos = self._unrotate_point(pos)
        if not r.contains(pos.toPoint()) and not clamp and not allow_outside:
            return None
        cw, ch = self.app_ref.engine.canvas_size
        fx = (pos.x() - r.x()) / max(1, r.width())
        fy = (pos.y() - r.y()) / max(1, r.height())
        x, y = int(fx * cw), int(fy * ch)
        if allow_outside and not clamp:
            return (x, y)
        return (max(0, min(cw - 1, x)), max(0, min(ch - 1, y)))

    # ---------- painting ----------
    def _post_stroke(self, final=False):
        if final:
            self.app_ref.refresh_layer_list()
        self.app_ref.update_preview()

    def _paint_dab(self, layer, cx, cy, color=None, erase=False, heal=False,
                   dodge=None, src_pt=None, blur=None, sponge=None):
        h, w = layer.rgba.shape[:2]
        rad = max(0.5, self.brush_size / 2.0)
        pressure = 1.0
        if self.use_pressure and self.pressure > 0.0:
            raw = max(0.0, min(1.0, self.pressure))
            pressure = max(0.05, raw ** max(0.1, float(self.pressure_curve)))
            rad = max(0.5, rad * (0.35 + 0.65 * pressure))
        if self.taper > 0:
            rad = max(0.5, rad * self._taper_scale(self.stroke_traveled))
        round_ = max(0.05, min(1.0, self.brush_roundness))
        off = 0.0
        if self.dual_enabled and self.dual_size > 0:
            off = rad * (self.dual_distance / 100.0)
        reach = rad + off
        x0, x1 = int(max(0, cx - reach - 1)), int(min(w, cx + reach + 2))
        y0, y1 = int(max(0, cy - reach - 1)), int(min(h, cy + reach + 2))
        if x1 <= x0 or y1 <= y0:
            return
        # Mark the layer so a small dab cannot be missed by the preview cache.
        layer._paint_version = getattr(layer, "_paint_version", 0) + 1
        yy, xx = np.ogrid[y0:y1, x0:x1]
        dx = xx - cx
        dy = yy - cy
        ang = float(np.deg2rad(self.brush_angle))
        ca, sa = float(np.cos(ang)), float(np.sin(ang))
        rx = dx * ca + dy * sa
        ry = -dx * sa + dy * ca
        dist = np.sqrt(rx ** 2 + (ry / round_) ** 2)
        hard = rad * max(0.0, min(1.0, self.brush_hardness))
        m = np.clip((rad - dist) / max(1e-3, rad - hard), 0.0, 1.0)
        if self.dual_enabled and self.dual_size > 0:
            r2 = max(0.5, rad * (self.dual_size / 100.0))
            d2 = np.sqrt((xx - (cx + ca * off)) ** 2 + (yy - (cy + sa * off)) ** 2)
            m2 = np.clip((r2 - d2) / max(1e-3, r2 * 0.6), 0.0, 1.0)
            m = np.maximum(m, m2 * (self.dual_opacity / 100.0))
        m = (m * self.brush_opacity * pressure).astype(np.float32)

        sel = self.app_ref.engine.selection_at(w, h)
        if sel is not None:
            m = m * sel[y0:y1, x0:x1]

        target = layer.rgba[y0:y1, x0:x1]

        if erase:
            target[:, :, 3] *= (1.0 - m)
            return

        if src_pt is not None:
            sx, sy = int(src_pt[0]), int(src_pt[1])
            sx0, sy0 = int(max(0, sx - rad - 1)), int(max(0, sy - rad - 1))
            patch = np.zeros_like(target)
            ph = min(y1 - y0, h - sy0)
            pw = min(x1 - x0, w - sx0)
            if ph > 0 and pw > 0:
                patch[:ph, :pw] = layer.rgba[sy0:sy0 + ph, sx0:sx0 + pw]
            else:
                return
            if heal:
                m_d = m[..., None]
                mean_src = patch[:, :, :3].reshape(-1, 3).mean(axis=0)
                mean_dst = target[:, :, :3].reshape(-1, 3).mean(axis=0)
                patch[:, :, :3] = np.clip(patch[:, :, :3] + (mean_dst - mean_src), 0, 1)
            target[:, :, :3] = patch[:, :, :3] * m[..., None] + target[:, :, :3] * (1.0 - m[..., None])
            target[:, :, 3:4] = np.maximum(target[:, :, 3:4],
                                           patch[:, :, 3:4] * m[..., None])
            return

        if dodge is not None:
            factor = 1.0 + m[..., None] * (0.35 if dodge else -0.35)
            target[:, :, :3] = np.clip(target[:, :, :3] * factor, 0.0, 1.0)
            return

        if blur is not None:
            patch = target[:, :, :3]
            sigma = max(0.8, min(8.0, rad * 0.25))
            soft = cv2.GaussianBlur(patch, (0, 0), sigma)
            m3 = m[..., None]
            if blur:
                res = patch * (1.0 - m3) + soft * m3
            else:
                res = patch + (patch - soft) * 0.9 * m3
            target[:, :, :3] = np.clip(res, 0.0, 1.0)
            return

        if sponge is not None:
            patch = target[:, :, :3]
            gray = np.dot(patch, [0.299, 0.587, 0.114])[..., None]
            m3 = m[..., None]
            factor = 1.0 + (0.8 if sponge else -0.8) * m3
            target[:, :, :3] = np.clip(gray + (patch - gray) * factor, 0.0, 1.0)
            return

        col = color or self.brush_color
        col_arr = np.array([col[0] / 255.0, col[1] / 255.0, col[2] / 255.0], np.float32)
        m3 = m[..., None]
        if self.brush_mode == "Erase":
            target[:, :, 3] *= (1.0 - m)
            return
        if self.brush_mode and self.brush_mode != "Normal":
            blended = blend_rgb(target[:, :, :3], col_arr, self.brush_mode)
        else:
            blended = np.broadcast_to(col_arr, target[:, :, :3].shape)
        target[:, :, :3] = blended * m3 + target[:, :, :3] * (1.0 - m3)
        target[:, :, 3:4] = np.maximum(target[:, :, 3:4], m3)
        if self.stroke_overlay is not None:
            self._overlay_dab(cx, cy, rad, col)

    def _taper_scale(self, traveled):
        """Fade the tip in over the start of a stroke."""
        taper = max(0, min(100, int(self.taper))) / 100.0
        if taper <= 0:
            return 1.0
        fade = max(1.0, self.brush_size * 3.0 * taper)
        return max(0.2, min(1.0, traveled / fade))

    def _stroke_between(self, p1, p2):
        eng = self.app_ref.engine
        layer = eng.active_layer()
        if layer is None or layer.locked or not layer.visible:
            return
        dist = float(np.hypot(p2[0] - p1[0], p2[1] - p1[1]))
        if self.active_tool == "brush":
            self.stroke_traveled += dist
        step = max(0.8, self.brush_size * max(0.02, self.spacing / 100.0))
        if dist < 1e-6:
            points = [p1]
        else:
            # Draw (p1, p2]: the last point of the previous step is p1.
            n = max(1, int(np.ceil(dist / step)))
            points = [(p1[0] + (p2[0] - p1[0]) * (i / n),
                       p1[1] + (p2[1] - p1[1]) * (i / n))
                      for i in range(1, n + 1)]
        for cx, cy in points:
            if self.scatter > 0 and self.active_tool in ("brush",):
                jitter = self.brush_size * (self.scatter / 100.0) * 0.6
                cx += float(np.random.uniform(-jitter, jitter))
                cy += float(np.random.uniform(-jitter, jitter))
            if self.active_tool == "eraser":
                self._paint_dab(layer, cx, cy, erase=True)
            elif self.active_tool in ("clone", "heal"):
                if self.clone_offset is None:
                    continue
                self._paint_dab(layer, cx, cy, heal=(self.active_tool == "heal"),
                                src_pt=(cx + self.clone_offset[0], cy + self.clone_offset[1]))
            elif self.active_tool == "smudge":
                self._paint_dab(layer, cx, cy, src_pt=p1)
            elif self.active_tool == "blur":
                self._paint_dab(layer, cx, cy, blur=True)
            elif self.active_tool == "sharpen":
                self._paint_dab(layer, cx, cy, blur=False)
            elif self.active_tool == "sponge":
                self._paint_dab(layer, cx, cy, sponge=True)
            elif self.active_tool == "dodge":
                self._paint_dab(layer, cx, cy, dodge=True)
            elif self.active_tool == "burn":
                self._paint_dab(layer, cx, cy, dodge=False)
            else:
                self._paint_dab(layer, cx, cy)

    def _draw_line(self, p1, p2):
        layer = self.app_ref.engine.active_layer()
        if layer is None or layer.locked:
            return
        h, w = layer.rgba.shape[:2]
        sel = self.app_ref.engine.selection_at(w, h)
        if sel is None:
            sel = np.ones((h, w), np.float32)
        overlay = layer.rgba.copy()
        col = (self.brush_color[0] / 255.0, self.brush_color[1] / 255.0,
               self.brush_color[2] / 255.0, 1.0)
        cv2.line(overlay, p1, p2, col, max(1, self.brush_size), cv2.LINE_AA)
        m = (sel * self.brush_opacity)[:, :, None]
        layer.rgba = (overlay * m + layer.rgba * (1.0 - m)).astype(np.float32)

    def _draw_rect_shape(self, p1, p2):
        layer = self.app_ref.engine.active_layer()
        if layer is None or layer.locked:
            return
        h, w = layer.rgba.shape[:2]
        sel = self.app_ref.engine.selection_at(w, h)
        if sel is None:
            sel = np.ones((h, w), np.float32)
        overlay = layer.rgba.copy()
        col = (self.brush_color[0] / 255.0, self.brush_color[1] / 255.0,
               self.brush_color[2] / 255.0, 1.0)
        x1, y1 = p1
        x2, y2 = p2
        cv2.rectangle(overlay, (x1, y1), (x2, y2), col, -1, cv2.LINE_AA)
        m = (sel * self.brush_opacity)[:, :, None]
        layer.rgba = (overlay * m + layer.rgba * (1.0 - m)).astype(np.float32)

    def _gradient(self, p1, p2):
        layer = self.app_ref.engine.active_layer()
        if layer is None or layer.locked:
            return
        h, w = layer.rgba.shape[:2]
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        dx, dy = float(p2[0] - p1[0]), float(p2[1] - p1[1])
        denom = dx * dx + dy * dy
        if denom < 1e-6:
            return
        t = ((xx - p1[0]) * dx + (yy - p1[1]) * dy) / denom
        t = np.clip(t, 0.0, 1.0)[..., None]
        c1 = np.array([c / 255.0 for c in self.brush_color], np.float32)
        c2 = np.array([c / 255.0 for c in self.bg_color], np.float32)
        grad = c1 * (1.0 - t) + c2 * t
        sel = self.app_ref.engine.selection_at(w, h)
        if sel is not None:
            grad = grad * sel[..., None] + layer.rgba[:, :, :3] * (1.0 - sel[..., None])
        layer.rgba[:, :, :3] = grad
        layer.rgba[:, :, 3] = np.maximum(layer.rgba[:, :, 3],
                                        1.0 if self.app_ref.engine.selection is None
                                        else np.clip(sel, 0, 1))

    def _bucket_fill(self, pt):
        layer = self.app_ref.engine.active_layer()
        if layer is None or layer.locked:
            return
        h, w = layer.rgba.shape[:2]
        u8 = np.ascontiguousarray((np.clip(layer.rgba[:, :, :3], 0, 1) * 255).astype(np.uint8))
        ff = np.zeros((h + 2, w + 2), np.uint8)
        tol = 30
        cv2.floodFill(u8, ff, (int(pt[0]), int(pt[1])), (0, 0, 0),
                      loDiff=(tol,) * 3, upDiff=(tol,) * 3,
                      flags=4 | (255 << 8) | cv2.FLOODFILL_MASK_ONLY)
        region = (ff[1:-1, 1:-1] > 0).astype(np.float32)
        sel = self.app_ref.engine.selection_at(w, h)
        if sel is not None:
            region = region * sel
        col = np.array([c / 255.0 for c in self.brush_color], np.float32)
        m = (region * self.brush_opacity)[..., None]
        layer.rgba[:, :, :3] = col * m + layer.rgba[:, :, :3] * (1.0 - m)
        layer.rgba[:, :, 3:4] = np.maximum(layer.rgba[:, :, 3:4], m)

    # ---------- pen / path ----------
    @property
    def pen_nodes(self):
        """Points of the path in edit. Old paths are not touched."""
        if 0 <= self.pen_active < len(self.pen_paths):
            return self.pen_paths[self.pen_active]["nodes"]
        return []

    @pen_nodes.setter
    def pen_nodes(self, nodes):
        nodes = list(nodes or [])
        if 0 <= self.pen_active < len(self.pen_paths):
            path = self.pen_paths[self.pen_active]
            if not path["nodes"] or not nodes:
                path["nodes"] = nodes
                return
        if nodes:
            self._start_pen_path(nodes=nodes)

    def _start_pen_path(self, nodes=None):
        """Make a fresh path active. The older paths stay on the picture."""
        nodes = list(nodes or [])
        if self.pen_active >= 0 and not self.pen_paths[self.pen_active]["nodes"]:
            if nodes:
                self.pen_paths[self.pen_active]["nodes"] = nodes
            self.pen_selected = None
            return
        self.pen_paths.append({"nodes": nodes, "closed": False, "done": False})
        self.pen_active = len(self.pen_paths) - 1
        self.pen_selected = None
        self.pen_drag_index = None
        self.pen_handle_drag = None

    def new_pen_path(self):
        """Finish the path in edit. The next click starts a new line."""
        if 0 <= self.pen_active < len(self.pen_paths):
            path = self.pen_paths[self.pen_active]
            if path["nodes"]:
                path["done"] = True
        self.pen_selected = None
        self.update()
        self.app_ref.status_label.setText(
            "New pen path. Click the picture to add points. "
            f"{len(self.pen_paths)} path(s) on the picture.")

    def _select_pen_path(self, index):
        """Make one of the finished paths the path in edit."""
        if not (0 <= index < len(self.pen_paths)):
            return False
        self.pen_active = index
        self.pen_selected = None
        self.pen_drag_index = None
        self.pen_handle_drag = None
        self.update()
        return True

    def pen_path_hit_test(self, pt):
        """Return the index of a path whose point or line is under pt."""
        tol = max(4.0, 10.0 / max(0.05, self.view_scale))
        for i, path in enumerate(self.pen_paths):
            nodes = path["nodes"]
            if not nodes:
                continue
            for node in nodes:
                if (abs(pt[0] - node["p"][0]) <= tol and
                        abs(pt[1] - node["p"][1]) <= tol):
                    return i
            closed = bool(path.get("closed"))
            count = len(nodes) if closed else len(nodes) - 1
            for k in range(max(0, count)):
                a = nodes[k]
                b = nodes[(k + 1) % len(nodes)]
                pts = self._sample_segment(a, b)
                for j in range(len(pts) - 1):
                    if _seg_dist(pt, pts[j], pts[j + 1]) <= tol:
                        return i
        return None

    def _remove_active_path(self):
        """Remove only the path in edit. The other pen lines stay."""
        if 0 <= self.pen_active < len(self.pen_paths):
            self.pen_paths.pop(self.pen_active)
        self.pen_drag_index = None
        self.pen_selected = None
        self.pen_handle_drag = None
        self.pen_active = len(self.pen_paths) - 1 if self.pen_paths else -1
        self.update()

    def _sample_pen_points(self, closed=False, nodes=None):
        nodes = self.pen_nodes if nodes is None else nodes
        if len(nodes) < 2:
            return [tuple(n["p"]) for n in nodes]
        pts = []
        count = len(nodes) if closed else len(nodes) - 1
        for i in range(count):
            a = nodes[i]
            b = nodes[(i + 1) % len(nodes)]
            p0, p3 = a["p"], b["p"]
            c1 = a["out"] or p0
            c2 = b["in"] or p3
            if not a["out"] and not b["in"]:
                pts.append((int(round(p0[0])), int(round(p0[1]))))
                continue
            for s in range(18):
                t = s / 18.0
                mt = 1.0 - t
                x = ((mt ** 3) * p0[0] + 3 * (mt ** 2) * t * c1[0] +
                     3 * mt * (t ** 2) * c2[0] + (t ** 3) * p3[0])
                y = ((mt ** 3) * p0[1] + 3 * (mt ** 2) * t * c1[1] +
                     3 * mt * (t ** 2) * c2[1] + (t ** 3) * p3[1])
                pts.append((int(round(x)), int(round(y))))
        if not closed:
            pts.append(tuple(nodes[-1]["p"]))
        return pts

    def current_path_points(self, closed=False):
        if self.pen_nodes:
            return self._sample_pen_points(closed)
        pts = [tuple(p) for p in self.path_points]
        if pts and closed:
            pts.append(pts[0])
        return pts

    def _sample_segment(self, a, b, steps=16):
        p0, p3 = a["p"], b["p"]
        p1 = a["out"] or p0
        p2 = b["in"] or p3
        out = []
        for s in range(steps + 1):
            t = s / float(steps)
            mt = 1.0 - t
            out.append(((mt ** 3) * p0[0] + 3 * (mt ** 2) * t * p1[0] +
                        3 * mt * (t ** 2) * p2[0] + (t ** 3) * p3[0],
                        (mt ** 3) * p0[1] + 3 * (mt ** 2) * t * p1[1] +
                        3 * mt * (t ** 2) * p2[1] + (t ** 3) * p3[1]))
        return out

    def pen_segment_hit_test(self, pt):
        """Return the index of the path segment under pt, or None."""
        tol = max(4.0, 10.0 / max(0.05, self.view_scale))
        if len(self.pen_nodes) < 2:
            return None
        best, best_d = None, tol
        for i in range(len(self.pen_nodes) - 1):
            pts = self._sample_segment(self.pen_nodes[i], self.pen_nodes[i + 1])
            for j in range(len(pts) - 1):
                d = _seg_dist(pt, pts[j], pts[j + 1])
                if d < best_d:
                    best, best_d = i, d
        return best

    def pen_insert_point(self, seg_index, pt):
        """Add a point on a segment and keep the curve shape."""
        if seg_index is None or not (0 <= seg_index < len(self.pen_nodes) - 1):
            return None
        a = self.pen_nodes[seg_index]
        b = self.pen_nodes[seg_index + 1]
        p0, p3 = a["p"], b["p"]
        p1 = a["out"] or p0
        p2 = b["in"] or p3
        samples = self._sample_segment(a, b, 20)
        best_t, best_d = 0.5, None
        for s, sp in enumerate(samples):
            d = (sp[0] - pt[0]) ** 2 + (sp[1] - pt[1]) ** 2
            if best_d is None or d < best_d:
                best_t, best_d = s / float(len(samples) - 1), d
        t = best_t

        def lerp(p, q, tt):
            return (p[0] + (q[0] - p[0]) * tt, p[1] + (q[1] - p[1]) * tt)

        q0 = lerp(p0, p1, t)
        q1 = lerp(p1, p2, t)
        q2 = lerp(p2, p3, t)
        r0 = lerp(q0, q1, t)
        r1 = lerp(q1, q2, t)
        s_pt = lerp(r0, r1, t)
        new_p = (int(round(s_pt[0])), int(round(s_pt[1])))
        if a["out"] is None and b["in"] is None:
            node = {"p": new_p, "in": None, "out": None}
        else:
            a["out"] = q0
            b["in"] = q2
            node = {"p": new_p, "in": r0, "out": r1}
        self.pen_nodes.insert(seg_index + 1, node)
        self.pen_selected = seg_index + 1
        self.update()
        return self.pen_selected

    def pen_toggle_smooth(self, index):
        """Switch one point between a corner and a smooth curve point."""
        if index is None or not (0 <= index < len(self.pen_nodes)):
            return False
        node = self.pen_nodes[index]
        if node.get("in") or node.get("out"):
            node["in"] = None
            node["out"] = None
            return True
        nodes = self.pen_nodes
        prev_p = nodes[max(0, index - 1)]["p"]
        next_p = nodes[min(len(nodes) - 1, index + 1)]["p"]
        dx, dy = next_p[0] - prev_p[0], next_p[1] - prev_p[1]
        ln = max(1.0, float(np.hypot(dx, dy)))
        ux, uy = dx / ln, dy / ln
        reach = max(12.0, ln * 0.25)
        px, py = node["p"]
        node["out"] = (px + ux * reach, py + uy * reach)
        node["in"] = (px - ux * reach, py - uy * reach)
        return True

    def has_path(self):
        return any(p["nodes"] for p in self.pen_paths) or bool(self.path_points)

    def _clear_path(self):
        self.pen_paths = []
        self.pen_active = -1
        self.path_points = []
        self.pen_drag_index = None
        self.pen_selected = None
        self.pen_handle_drag = None
        self.update()

    def _pen_click(self, pt):
        if self.pen_active < 0 or self.pen_paths[self.pen_active].get("done"):
            self._start_pen_path()
        if len(self.pen_nodes) > 2:
            first = self.pen_nodes[0]["p"]
            tol = max(4, int(12 / max(0.05, self.view_scale)))
            if abs(pt[0] - first[0]) <= tol and abs(pt[1] - first[1]) <= tol:
                self.finish_current_path(True)
                return
        self.app_ref._push_history()  # So Ctrl+Z can remove this point.
        self.pen_nodes.append({"p": pt, "in": None, "out": None})
        self.pen_drag_index = len(self.pen_nodes) - 1
        self.pen_selected = None
        self.pen_handle_drag = None
        self.app_ref.status_label.setText(
            "Pen: click adds a point. Drag curves it. Click the first point or press Enter to close.")
        self.update()

    def _pen_drag(self, pt):
        if self.pen_drag_index is None or self.pen_drag_index >= len(self.pen_nodes):
            return
        node = self.pen_nodes[self.pen_drag_index]
        px, py = node["p"]
        dx, dy = pt[0] - px, pt[1] - py
        if abs(dx) + abs(dy) < 1:
            node["out"] = None
            node["in"] = None
        else:
            node["out"] = (px + dx, py + dy)
            node["in"] = (px - dx, py - dy)
        self.update()

    def pen_hit_test(self, pt):
        """Return the index of the pen point under pt, or None."""
        tol = max(4.0, 9.0 / max(0.05, self.view_scale))
        best, best_d = None, None
        for i, node in enumerate(self.pen_nodes):
            dx = pt[0] - node["p"][0]
            dy = pt[1] - node["p"][1]
            d = dx * dx + dy * dy
            if d <= tol * tol and (best_d is None or d < best_d):
                best, best_d = i, d
        return best

    def pen_handle_hit_test(self, pt):
        """Return (index, "in" or "out") for a curve handle under pt."""
        tol = max(4.0, 9.0 / max(0.05, self.view_scale))
        for i, node in enumerate(self.pen_nodes):
            for side in ("in", "out"):
                hp = node.get(side)
                if not hp:
                    continue
                if abs(pt[0] - hp[0]) <= tol and abs(pt[1] - hp[1]) <= tol:
                    return (i, side)
        return None

    def pen_move_node(self, index, pt, grab=(0, 0)):
        """Move one pen point and its handles to a new place."""
        if index is None or not (0 <= index < len(self.pen_nodes)):
            return
        node = self.pen_nodes[index]
        new_p = (pt[0] - grab[0], pt[1] - grab[1])
        dx = new_p[0] - node["p"][0]
        dy = new_p[1] - node["p"][1]
        node["p"] = new_p
        for side in ("in", "out"):
            hp = node.get(side)
            if hp:
                node[side] = (hp[0] + dx, hp[1] + dy)
        self.update()

    def pen_move_handle(self, index, side, pt, mirror=True):
        """Move one curve handle. Keep the other handle opposite unless broken."""
        if index is None or not (0 <= index < len(self.pen_nodes)):
            return
        node = self.pen_nodes[index]
        px, py = node["p"]
        node[side] = (pt[0], pt[1])
        other = "out" if side == "in" else "in"
        if mirror and node.get(other):
            node[other] = (px - (pt[0] - px), py - (pt[1] - py))
        self.update()

    def pen_delete_node(self, index):
        """Remove one pen point. The path joins its neighbours."""
        if index is None or not (0 <= index < len(self.pen_nodes)):
            return False
        del self.pen_nodes[index]
        self.pen_selected = None
        self.pen_drag_index = None
        self.pen_handle_drag = None
        self.update()
        left = len(self.pen_nodes)
        self.app_ref.status_label.setText(
            f"Pen point removed. {left} point(s) left." if left else "Path removed.")
        return True

    @staticmethod
    def _thin_points(pts, min_dist=3.0):
        """Drop points that are too close together, so each point can be edited."""
        out = []
        for p in pts:
            if not out or (abs(p[0] - out[-1][0]) + abs(p[1] - out[-1][1])) >= min_dist:
                out.append(tuple(p))
        if pts and out and tuple(pts[-1]) != out[-1]:
            out.append(tuple(pts[-1]))
        return out

    def finish_current_path(self, closed=True):
        app = self.app_ref
        pts = self.current_path_points(closed)
        if len(pts) < 3:
            self._remove_active_path()
            return
        mode = app.pen_mode
        if mode == "Selection":
            app._push_history()
            app.engine.set_polygon_selection(pts)
            app.after_selection_change()
            self._remove_active_path()
            app.status_label.setText("Path turned into a selection. "
                                     f"{len(self.pen_paths)} path(s) still on the picture.")
        elif mode == "Shape":
            layer = app.engine.active_layer()
            if layer is None or layer.locked:
                app.status_label.setText("Path not filled. The layer is locked.")
                return
            app._push_history()
            self.fill_polygon(pts)
            app.refresh_layer_list()
            app.update_preview()
            self._remove_active_path()
            app.status_label.setText("Path filled with the pen color. "
                                     f"{len(self.pen_paths)} path(s) still on the picture.")
        else:
            if 0 <= self.pen_active < len(self.pen_paths):
                path = self.pen_paths[self.pen_active]
                path["closed"] = bool(closed)
                path["done"] = True
            self.pen_selected = None
            self.pen_drag_index = None
            self.pen_handle_drag = None
            app.status_label.setText(
                "Path finished. Fill it, stroke it, or click to start a new path.")
            self.update()

    def fill_polygon(self, pts):
        layer = self.app_ref.engine.active_layer()
        if layer is None or layer.locked or len(pts) < 3:
            return False
        h, w = layer.rgba.shape[:2]
        mask = np.zeros((h, w), np.uint8)
        cv2.fillPoly(mask, [np.array(pts, np.int32)], 1)
        region = mask.astype(np.float32)
        sel = self.app_ref.engine.selection_at(w, h)
        if sel is not None:
            region = region * sel
        col = np.array([c / 255.0 for c in self.brush_color], np.float32)
        m = (region * self.brush_opacity)[..., None]
        layer.rgba[:, :, :3] = col * m + layer.rgba[:, :, :3] * (1.0 - m)
        layer.rgba[:, :, 3:4] = np.maximum(layer.rgba[:, :, 3:4], m)
        return True

    def stroke_polygon(self, pts, closed=False):
        layer = self.app_ref.engine.active_layer()
        if layer is None or layer.locked or len(pts) < 2:
            return False
        h, w = layer.rgba.shape[:2]
        overlay = layer.rgba.copy()
        col = (self.brush_color[0] / 255.0, self.brush_color[1] / 255.0,
               self.brush_color[2] / 255.0, 1.0)
        cv2.polylines(overlay, [np.array(pts, np.int32)], closed, col,
                      max(1, int(self.brush_size)), cv2.LINE_AA)
        sel = self.app_ref.engine.selection_at(w, h)
        base = np.ones((h, w), np.float32) if sel is None else sel
        m = (base * self.brush_opacity)[..., None]
        layer.rgba = (overlay * m + layer.rgba * (1.0 - m)).astype(np.float32)
        return True

    def _magic_erase(self, pt):
        layer = self.app_ref.engine.active_layer()
        if layer is None or layer.locked:
            return
        h, w = layer.rgba.shape[:2]
        u8 = np.ascontiguousarray((np.clip(layer.rgba[:, :, :3], 0, 1) * 255).astype(np.uint8))
        ff = np.zeros((h + 2, w + 2), np.uint8)
        tol = 30
        cv2.floodFill(u8, ff, (int(pt[0]), int(pt[1])), (0, 0, 0),
                      loDiff=(tol,) * 3, upDiff=(tol,) * 3,
                      flags=4 | (255 << 8) | cv2.FLOODFILL_MASK_ONLY)
        region = (ff[1:-1, 1:-1] > 0).astype(np.float32)
        sel = self.app_ref.engine.selection_at(w, h)
        if sel is not None:
            region = region * sel
        layer.rgba[:, :, 3] *= (1.0 - np.clip(region, 0.0, 1.0))

    # ---------- mouse events ----------
    def _space_pan_active(self, event):
        return self.space_down or self.active_tool == "pan" or \
            event.button() == Qt.MouseButton.MiddleButton

    def mousePressEvent(self, event):
        if self.after_pixmap is None:
            return
        self.setFocus()

        if event.button() == Qt.MouseButton.RightButton:
            # The picture menu opens from contextMenuEvent.
            return

        pos0 = event.position()
        if self.show_rulers and (pos0.y() <= 18 or pos0.x() <= 18):
            self.drag_guide = "h" if pos0.y() <= 18 else "v"
            self.drag_guide_pos = pos0
            return

        if self.split_mode and self.before_pixmap is not None:
            r = self.image_draw_rect
            if abs(event.position().x() - (r.x() + r.width() * self.split_ratio)) < 24:
                self.dragging_split = True
                self._update_split_from_x(event.position().x())
                return

        if self._space_pan_active(event):
            self.panning = True
            self.last_pan_pos = event.position()
            return

        tool = self.active_tool
        img_pt = self._widget_to_image_coords(
            event.position().toPoint(),
            allow_outside=tool in ("pen", "freeform_pen", "path_select"))
        if img_pt is None:
            return

        if tool == "zoom":
            if event.modifiers() & Qt.KeyboardModifier.AltModifier:
                self.zoom_by(1 / 1.25)
            else:
                self.zoom_by(1.25)
            return

        if tool in ("pen", "path_select"):
            active_hit = (self.pen_hit_test(img_pt) is not None or
                          self.pen_handle_hit_test(img_pt) is not None or
                          self.pen_segment_hit_test(img_pt) is not None)
            if not active_hit:
                other = self.pen_path_hit_test(img_pt)
                if other is not None and other != self.pen_active:
                    self._select_pen_path(other)
                    self.app_ref.status_label.setText(
                        f"Path {other + 1} selected. Fill, stroke or edit it.")
                    return

        if tool == "eyedropper" or (event.modifiers() & Qt.KeyboardModifier.AltModifier and tool in ("brush",)):
            self.brush_color = self._sample_color(img_pt)
            self.app_ref.update_swatches()
            self.app_ref.status_label.setText(f"Picked color {self.brush_color}")
            return

        if tool in ("clone", "heal"):
            if event.modifiers() & Qt.KeyboardModifier.AltModifier:
                self.clone_source = img_pt
                self.clone_offset = None
                self.app_ref.status_label.setText(f"Clone source set at {img_pt}")
                return
            if self.clone_source is None:
                QMessageBox.information(self, "Clone Stamp",
                                        "Hold Alt + Click on the image first to sample a source point.")
                return

        if tool == "text":
            self._add_text_at(img_pt)
            return

        if tool == "wand":
            self.app_ref._push_history()
            self.app_ref.engine.magic_wand_selection(img_pt[0], img_pt[1], tolerance=30)
            self.app_ref.after_selection_change()
            return

        if tool == "bucket":
            self.app_ref._push_history()
            self._bucket_fill(img_pt)
            self._post_stroke()
            return

        if tool == "gradient":
            self.drag_start_pt = img_pt
            return

        if tool == "move":
            self.app_ref._push_history()
            self.drag_start_pt = img_pt
            self.app_ref._move_layer_start = self.app_ref.engine.active_layer().rgba.copy() \
                if self.app_ref.engine.active_layer() is not None else None
            return

        if tool in ("marquee", "ellipse", "crop"):
            img_pt = self._snap(*img_pt)
            self.drag_start_pt = img_pt
            self.selection_rect = (img_pt[0], img_pt[1], img_pt[0], img_pt[1])
            self.selection_ellipse = (tool == "ellipse")
            if tool != "crop":
                # Hide the old outline while the new box is drawn.
                self.app_ref.selection_outline = []
            self.update()
            return

        if tool == "lasso":
            self.lasso_points = [img_pt]
            return

        if tool == "pen":
            alt = bool(event.modifiers() & Qt.KeyboardModifier.AltModifier)
            handle = self.pen_handle_hit_test(img_pt)
            hit = self.pen_hit_test(img_pt)
            if alt and hit is not None:
                self.app_ref._push_history()
                self.pen_delete_node(hit)
                return
            if handle is not None:
                self.app_ref._push_history()
                self.pen_selected, self.pen_handle_drag = handle[0], handle[1]
                self.pen_drag_index = handle[0]
                self.update()
                return
            if hit is not None:
                if hit == 0 and len(self.pen_nodes) > 2:
                    self.finish_current_path(True)
                    return
                self.app_ref._push_history()
                self.pen_selected = hit
                self.pen_drag_index = hit
                self.pen_handle_drag = None
                node = self.pen_nodes[hit]
                self.pen_grab = (img_pt[0] - node["p"][0], img_pt[1] - node["p"][1])
                self.app_ref.status_label.setText(
                    f"Pen point {hit + 1} selected. Drag to move it. Press Delete to remove it.")
                self.update()
                return
            seg = self.pen_segment_hit_test(img_pt)
            if seg is not None:
                self.app_ref._push_history()
                idx = self.pen_insert_point(seg, img_pt)
                self.app_ref.status_label.setText(
                    f"Point added on the path. {len(self.pen_nodes)} point(s) now.")
                return
            self._pen_click(img_pt)
            return

        if tool == "path_select":
            alt = bool(event.modifiers() & Qt.KeyboardModifier.AltModifier)
            handle = self.pen_handle_hit_test(img_pt)
            hit = self.pen_hit_test(img_pt)
            if handle is not None:
                self.app_ref._push_history()
                self.pen_selected, self.pen_handle_drag = handle[0], handle[1]
                self.pen_drag_index = handle[0]
                self.update()
                return
            if hit is not None:
                if alt:
                    self.app_ref._push_history()
                    self.pen_delete_node(hit)
                    return
                self.app_ref._push_history()
                self.pen_selected = hit
                self.pen_drag_index = hit
                self.pen_handle_drag = None
                node = self.pen_nodes[hit]
                self.pen_grab = (img_pt[0] - node["p"][0], img_pt[1] - node["p"][1])
                self.app_ref.status_label.setText(
                    f"Pen point {hit + 1} selected. Drag to move it. Press Delete to remove it.")
                self.update()
                return
            if self.pen_selected is not None:
                self.pen_selected = None
                self.update()
            return

        if tool == "freeform_pen":
            self.path_points = [img_pt]
            self.update()
            return

        if tool == "magic_eraser":
            self.app_ref._push_history()
            self._magic_erase(img_pt)
            self._post_stroke()
            return

        if tool in ("brush", "eraser", "clone", "heal", "smudge", "blur",
                    "sharpen", "dodge", "burn", "sponge"):
            layer = self.app_ref.engine.active_layer()
            if layer is None:
                return
            if layer.locked:
                self.app_ref.status_label.setText(
                    "The layer is locked. Unlock it to paint.")
                return
            if not layer.visible:
                self.app_ref.status_label.setText(
                    "The layer is hidden. Show it to paint.")
                return
            if (tool in ("dodge", "burn", "sharpen", "blur", "sponge",
                         "smudge")
                    and float(layer.rgba[:, :, 3].max()) <= 0.002):
                self.app_ref.status_label.setText(
                    "This layer is clear. Paint some pixels first.")
                return
            self.stroke_traveled = 0.0
            self._stable_pt = None
            self.pressure = self._event_pressure(event)
            if tool in ("clone", "heal") and self.clone_source is not None:
                self.clone_offset = (self.clone_source[0] - img_pt[0],
                                     self.clone_source[1] - img_pt[1])
            self.app_ref._push_history()
            self.is_drawing = True
            self.last_img_pt = img_pt
            self.begin_stroke_overlay()
            self._stroke_between(img_pt, img_pt)
            self._post_stroke()
            return

        if tool in ("line", "shape"):
            self.drag_start_pt = img_pt

    def mouseMoveEvent(self, event):
        pos = event.position()
        self.hover_pt = pos.toPoint()

        if self.drag_guide is not None:
            self.drag_guide_pos = pos
            self.update()
            return

        if self.panning:
            if self.last_pan_pos is not None:
                d = pos - self.last_pan_pos
                self.pan = QPointF(self.pan.x() + d.x(), self.pan.y() + d.y())
                self.fit_mode = False
                self.last_pan_pos = pos
                self.update()
            return

        if self.dragging_split and self.split_mode:
            self._update_split_from_x(pos.x())
            return

        # A marquee drag keeps working past the picture edge: the box ends there.
        clamp = (self.drag_start_pt is not None and
                 self.active_tool in ("marquee", "ellipse", "crop"))
        img_pt = self._widget_to_image_coords(
            pos.toPoint(), clamp=clamp,
            allow_outside=self.active_tool in
            ("pen", "freeform_pen", "path_select"))

        if img_pt is None:
            self.update()
            return

        if self.pen_drag_index is not None and self.active_tool in ("pen", "path_select"):
            if self.pen_handle_drag is not None:
                mirror = not bool(event.modifiers() & Qt.KeyboardModifier.AltModifier)
                self.pen_move_handle(self.pen_drag_index, self.pen_handle_drag, img_pt, mirror)
            elif self.pen_selected is not None:
                self.pen_move_node(self.pen_drag_index, img_pt, self.pen_grab)
            else:
                self._pen_drag(img_pt)
            return

        if self.active_tool == "freeform_pen" and self.path_points:
            self.path_points.append(img_pt)
            self.update()
            return

        if self.is_drawing and self.last_img_pt is not None:
            self.pressure = self._event_pressure(event)
            target = img_pt
            if self.stab_amount > 0:
                target = self._stabilize(img_pt)
            self._stroke_between(self.last_img_pt, target)
            self.last_img_pt = target
            self._post_stroke()
        elif self.drag_start_pt is not None and self.active_tool in ("marquee", "ellipse", "crop"):
            img_pt = self._snap(*img_pt)
            ex, ey = img_pt
            if self.active_tool == "crop" and self.crop_aspect:
                ex, ey = self._crop_corner(self.drag_start_pt, img_pt)
            x1 = min(self.drag_start_pt[0], ex)
            y1 = min(self.drag_start_pt[1], ey)
            x2 = max(self.drag_start_pt[0], ex)
            y2 = max(self.drag_start_pt[1], ey)
            self.selection_rect = (x1, y1, x2, y2)
            self.update()
        elif self.active_tool == "lasso" and self.lasso_points:
            self.lasso_points.append(img_pt)
            self.update()
        elif self.drag_start_pt is not None and self.active_tool in ("line", "shape", "gradient"):
            self.update()
        elif self.active_tool == "move" and self.drag_start_pt is not None:
            dx = img_pt[0] - self.drag_start_pt[0]
            dy = img_pt[1] - self.drag_start_pt[1]
            layer = self.app_ref.engine.active_layer()
            start = getattr(self.app_ref, "_move_layer_start", None)
            if layer is not None and start is not None:
                shifted = np.zeros_like(start)
                h, w = start.shape[:2]
                sx1, sy1 = max(0, -dx), max(0, -dy)
                dx1, dy1 = max(0, dx), max(0, dy)
                cw_ = min(w - sx1, w - dx1)
                ch_ = min(h - sy1, h - dy1)
                if cw_ > 0 and ch_ > 0:
                    shifted[dy1:dy1 + ch_, dx1:dx1 + cw_] = \
                        start[sy1:sy1 + ch_, sx1:sx1 + cw_]
                layer.rgba = shifted
                self.app_ref.update_preview()

        self.update()

    def _crop_corner(self, start, pt):
        """Keep the crop box at the chosen width to height ratio."""
        if not self.crop_aspect:
            return pt
        aw, ah = self.crop_aspect
        ratio = aw / float(ah)
        dx, dy = pt[0] - start[0], pt[1] - start[1]
        if abs(dx) / max(1e-6, abs(dy)) > ratio:
            dy = (1 if dy >= 0 else -1) * abs(dx) / ratio
        else:
            dx = (1 if dx >= 0 else -1) * abs(dy) * ratio
        cw, ch = self.app_ref.engine.canvas_size or (1, 1)
        return (int(round(max(0, min(cw - 1, start[0] + dx)))),
                int(round(max(0, min(ch - 1, start[1] + dy)))))

    def mouseReleaseEvent(self, event):
        if self.drag_guide is not None:
            pos = event.position()
            r = self.image_draw_rect
            if not r.isNull() and r.contains(pos.toPoint()):
                cw, ch = self.app_ref.engine.canvas_size or (1, 1)
                if self.drag_guide == "h":
                    gy = (pos.y() - r.y()) / max(1, r.height()) * ch
                    self.guides_h.append(float(max(0, min(ch, gy))))
                else:
                    gx = (pos.x() - r.x()) / max(1, r.width()) * cw
                    self.guides_v.append(float(max(0, min(cw, gx))))
                self.app_ref.status_label.setText(
                    "Guide added. Clear them with View > Clear Guides.")
            self.drag_guide = None
            self.drag_guide_pos = None
            self.update()
            return

        self.panning = False
        self.last_pan_pos = None
        self.dragging_split = False

        if self.active_tool in ("pen", "path_select"):
            self.pen_drag_index = None
            self.pen_handle_drag = None

        if self.active_tool == "freeform_pen" and self.path_points:
            if len(self.path_points) > 2:
                pts = self._thin_points(self.path_points,
                                        max(3.0, 6.0 / max(0.05, self.view_scale)))
                self.path_points = []
                self.pen_nodes = [{"p": tuple(p), "in": None, "out": None} for p in pts]
                self.pen_selected = None
                self.finish_current_path(True)
            else:
                self.path_points = []
            self.update()

        if self.is_drawing:
            self.is_drawing = False
            self.last_img_pt = None
            self.clone_offset = None
            self.app_ref.refresh_layer_list()
            self.app_ref.update_preview(0)

        if self.active_tool == "lasso" and self.lasso_points:
            if len(self.lasso_points) > 2:
                self.app_ref._push_history()
                self.app_ref.engine.set_polygon_selection(self.lasso_points)
                self.app_ref.after_selection_change()
                b = self.app_ref.engine.selection_bounds()
                if b is not None:
                    self.app_ref.status_label.setText(
                        f"Lasso selection {b[2] - b[0]} x {b[3] - b[1]} px. "
                        "Ctrl+X cuts it to a new layer.")
            self.lasso_points = []
            self.update()

        if self.drag_start_pt is not None and self.active_tool in ("marquee", "ellipse", "crop"):
            # Use the release point too: a fast drag may not send a last move.
            end_pt = self._widget_to_image_coords(event.position().toPoint(), clamp=True)
            if end_pt is not None:
                end_pt = self._snap(*end_pt)
                ex, ey = end_pt
                if self.active_tool == "crop" and self.crop_aspect:
                    ex, ey = self._crop_corner(self.drag_start_pt, end_pt)
                self.selection_rect = (min(self.drag_start_pt[0], ex),
                                       min(self.drag_start_pt[1], ey),
                                       max(self.drag_start_pt[0], ex),
                                       max(self.drag_start_pt[1], ey))
            if self.selection_rect is not None:
                x1, y1, x2, y2 = self.selection_rect
                if (x2 - x1) > 2 and (y2 - y1) > 2:
                    if self.active_tool == "crop":
                        # Keep the crop box on screen until Apply Crop is used.
                        self.update()
                    else:
                        self.app_ref._push_history()
                        self.app_ref.engine.set_rect_selection(
                            self.selection_rect, ellipse=(self.active_tool == "ellipse"))
                        self.app_ref.after_selection_change()
                        self.app_ref.status_label.setText(
                            f"Selection {int(round(x2 - x1))} x "
                            f"{int(round(y2 - y1))} px. "
                            "Ctrl+X cuts it to a new layer.")
                elif self.active_tool != "crop":
                    # A click or a tiny drag clears the old selection.
                    had = self.app_ref.engine.selection is not None
                    self.app_ref._deselect()
                    if had:
                        self.app_ref.status_label.setText("Selection cleared.")
            if self.active_tool != "crop":
                self.selection_rect = None

        if self.drag_start_pt is not None and self.active_tool in ("line", "shape"):
            img_pt = self._widget_to_image_coords(event.position().toPoint())
            if img_pt is not None:
                self.app_ref._push_history()
                if self.active_tool == "line":
                    self._draw_line(self.drag_start_pt, img_pt)
                else:
                    self._draw_rect_shape(self.drag_start_pt, img_pt)
                self._post_stroke()

        if self.drag_start_pt is not None and self.active_tool == "gradient":
            img_pt = self._widget_to_image_coords(event.position().toPoint())
            if img_pt is not None:
                self.app_ref._push_history()
                self._gradient(self.drag_start_pt, img_pt)
                self._post_stroke()

        self.drag_start_pt = None
        self.update()

    def mouseDoubleClickEvent(self, event):
        if self.active_tool == "crop" and self.selection_rect is not None:
            self.app_ref._apply_crop()
            return
        if self.active_tool in ("pen", "path_select"):
            img_pt = self._widget_to_image_coords(
                event.position().toPoint(), allow_outside=True)
            if img_pt is not None:
                hit = self.pen_hit_test(img_pt)
                if hit is not None:
                    self.app_ref._push_history()
                    was_corner = not (self.pen_nodes[hit].get("in") or
                                      self.pen_nodes[hit].get("out"))
                    self.pen_toggle_smooth(hit)
                    self.pen_selected = hit
                    self.pen_drag_index = None
                    self.app_ref.status_label.setText(
                        "Point is now smooth." if was_corner else "Point is now a corner.")
                    self.update()
            return

    def contextMenuEvent(self, event):
        """Right click on the picture: a menu for the current tool."""
        img_pt = self._widget_to_image_coords(event.pos())
        if img_pt is None or not self.app_ref.engine.layers:
            event.ignore()
            return
        self.app_ref.show_canvas_context_menu(event.globalPos(), img_pt)
        event.accept()

    def wheelEvent(self, event):
        if self.after_pixmap is None:
            return
        delta = event.angleDelta().y()
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            if delta > 0:
                self.rotate_view(5.0)
            elif delta < 0:
                self.rotate_view(-5.0)
            return
        if delta > 0:
            self.zoom_at(event.position(), 1.15)
        elif delta < 0:
            self.zoom_at(event.position(), 1 / 1.15)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Space:
            self.space_down = True
            self.update()
        elif event.key() == Qt.Key.Key_BracketLeft:
            self.app_ref.set_brush_size(self.brush_size - 5)
        elif event.key() == Qt.Key.Key_BracketRight:
            self.app_ref.set_brush_size(self.brush_size + 5)
        elif event.key() == Qt.Key.Key_Escape:
            # Cancel any drag in progress: a release must not make a selection.
            # Only the path in edit goes away; finished paths stay.
            self.path_points = []
            if (0 <= self.pen_active < len(self.pen_paths) and
                    not self.pen_paths[self.pen_active].get("done")):
                self._remove_active_path()
            self.lasso_points = []
            self.drag_start_pt = None
            self.selection_rect = None
            self.app_ref._deselect()
            self.update()
        elif event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            if self.pen_selected is not None:
                self.app_ref._push_history()
                self.pen_delete_node(self.pen_selected)
            else:
                self.app_ref.status_label.setText(
                    "Pen: click a point first, then press Delete to remove it.")
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.active_tool == "crop":
                self.app_ref._apply_crop()
            elif (self.has_path() and
                  self.active_tool in ("pen", "freeform_pen", "path_select")):
                self.finish_current_path(True)
        else:
            super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if event.key() == Qt.Key.Key_Space:
            self.space_down = False
            self.update()
        super().keyReleaseEvent(event)

    # ---------- helpers ----------
    @staticmethod
    def _event_pressure(event):
        """Read pen pressure from a tablet. A mouse reports no pressure."""
        try:
            pts = event.points()
            if pts:
                val = float(pts[0].pressure())
                if val > 0.0:
                    return min(1.0, val)
        except Exception:
            pass
        return 1.0

    def _sample_color(self, pt):
        comp = self.app_ref.engine.composite_layers(1.0)
        if comp is None:
            return self.brush_color
        h, w = comp.shape[:2]
        x = max(0, min(w - 1, int(pt[0])))
        y = max(0, min(h - 1, int(pt[1])))
        px = comp[y, x]
        return (int(px[0] * 255), int(px[1] * 255), int(px[2] * 255))

    def _add_text_at(self, pt):
        text, ok = QInputDialog.getText(self, "Add Text Layer", "Enter text:")
        if not ok or not text.strip():
            return
        size, ok2 = QInputDialog.getInt(self, "Text Size", "Font size (px):",
                                        max(12, self.brush_size * 2), 6, 1200, 2)
        if not ok2:
            return
        self.app_ref._push_history()
        self.app_ref.engine.add_text_layer(text.strip(), self.brush_color, size, pt)
        self._post_stroke()

    def _update_split_from_x(self, mouse_x):
        if self.image_draw_rect.width() <= 0:
            return
        rel = (mouse_x - self.image_draw_rect.x()) / self.image_draw_rect.width()
        self.split_ratio = max(0.0, min(1.0, rel))
        self.update()

    def _checker_brush(self):
        if self._checker_pix is None:
            pix = QPixmap(16, 16)
            pix.fill(QColor("#3f3f46"))
            p = QPainter(pix)
            p.fillRect(0, 0, 8, 8, QColor("#27272a"))
            p.fillRect(8, 8, 8, 8, QColor("#27272a"))
            p.end()
            self._checker_pix = pix
        return QBrush(self._checker_pix)

    # ---------- painting the widget ----------
    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#09090b"))

        if self.after_pixmap is None:
            painter.setPen(QColor("#71717a"))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter,
                             "Open an image or create a blank canvas to start editing")
            return

        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, self.view_scale < 1.0)
        r = self._calc_draw_rect()
        self.image_draw_rect = r

        if self.rotation:
            painter.save()
            cx = r.x() + r.width() / 2.0
            cy = r.y() + r.height() / 2.0
            painter.translate(cx, cy)
            painter.rotate(self.rotation)
            painter.translate(-cx, -cy)

        if self.show_checker:
            painter.fillRect(r, self._checker_brush())

        if not self.split_mode or self.before_pixmap is None:
            painter.drawPixmap(r, self.after_pixmap)
        else:
            self.stroke_overlay = None
            split_x = r.x() + int(r.width() * self.split_ratio)
            ax = int(self.after_pixmap.width() * self.split_ratio)
            painter.drawPixmap(QRect(r.x(), r.y(), max(1, split_x - r.x()), r.height()),
                               self.before_pixmap,
                               QRect(0, 0, ax, self.before_pixmap.height()))
            painter.drawPixmap(QRect(split_x, r.y(), max(1, r.right() - split_x + 1), r.height()),
                               self.after_pixmap,
                               QRect(ax, 0, max(1, self.after_pixmap.width() - ax),
                                     self.after_pixmap.height()))
            painter.setPen(QPen(QColor("#ffffff"), 2))
            painter.drawLine(split_x, r.y(), split_x, r.y() + r.height())
            painter.setBrush(QColor("#2563eb"))
            painter.setPen(QPen(QColor("#ffffff"), 2))
            painter.drawEllipse(QPoint(split_x, r.y() + r.height() // 2), 13, 13)
            painter.setFont(self._badge_font)
            if split_x - r.x() > 75:
                painter.fillRect(r.x() + 12, r.y() + 12, 68, 24, QColor(0, 0, 0, 170))
                painter.setPen(QColor("#f4f4f5"))
                painter.drawText(r.x() + 12, r.y() + 12, 68, 24, Qt.AlignmentFlag.AlignCenter, "BEFORE")
            if r.right() - split_x > 75:
                painter.fillRect(r.right() - 76, r.y() + 12, 64, 24, QColor(37, 99, 235, 200))
                painter.setPen(QColor("#ffffff"))
                painter.drawText(r.right() - 76, r.y() + 12, 64, 24,
                                 Qt.AlignmentFlag.AlignCenter, "AFTER")

        # Onion skin: the frames around this one, faint, over this picture
        if self.onion_pixmaps and not self.split_mode:
            base_opacity = painter.opacity()
            for pix, alpha in self.onion_pixmaps:
                painter.setOpacity(base_opacity * alpha)
                painter.drawPixmap(r, pix)
            painter.setOpacity(base_opacity)

        # Quick brush marks stay on top until the new preview lands
        if self.stroke_overlay is not None:
            painter.drawImage(r, self.stroke_overlay)

        # Selection outline
        cw, ch = self.app_ref.engine.canvas_size or (1, 1)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for poly in self.app_ref.selection_outline:
            if len(poly) < 2:
                continue
            pts = [QPointF(r.x() + (p[0] / cw) * r.width(),
                           r.y() + (p[1] / ch) * r.height()) for p in poly]
            qp = QPolygonF(pts)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            # A dark line under the white dashes shows on light pictures too.
            painter.setPen(QPen(QColor(0, 0, 0, 190), 1.8))
            painter.drawPolygon(qp)
            painter.setPen(QPen(QColor(255, 255, 255, 235), 1.2, Qt.PenStyle.DashLine))
            painter.drawPolygon(qp)

        # Pen paths: every line stays on the picture. Guides show on the path in edit.
        for path in self.pen_paths:
            nodes = path["nodes"]
            if len(nodes) < 2:
                continue
            pts = self._sample_pen_points(bool(path.get("closed")), nodes=nodes)
            if len(pts) > 1:
                poly = QPolygonF([QPointF(r.x() + (p[0] / cw) * r.width(),
                                         r.y() + (p[1] / ch) * r.height()) for p in pts])
                painter.setBrush(Qt.BrushStyle.NoBrush)
                # The line shows the pen color; a dark halo keeps it visible.
                painter.setPen(QPen(QColor(0, 0, 0, 110), 3.2))
                painter.drawPolyline(poly)
                painter.setPen(QPen(QColor(*self.brush_color), 1.6))
                painter.drawPolyline(poly)
        if 0 <= self.pen_active < len(self.pen_paths):
            # The points and handles are tool guides: they show only for a pen tool.
            if self.active_tool in ("pen", "freeform_pen", "path_select"):
                for idx, node in enumerate(self.pen_nodes):
                    px, py = node["p"]
                    ax = r.x() + (px / cw) * r.width()
                    ay = r.y() + (py / ch) * r.height()
                    for side in ("in", "out"):
                        h_pt = node.get(side)
                        if h_pt:
                            hx = r.x() + (h_pt[0] / cw) * r.width()
                            hy = r.y() + (h_pt[1] / ch) * r.height()
                            painter.setPen(QPen(QColor("#f59e0b"), 1, Qt.PenStyle.DashLine))
                            painter.setBrush(Qt.BrushStyle.NoBrush)
                            painter.drawLine(QPointF(ax, ay), QPointF(hx, hy))
                            painter.drawEllipse(QPointF(hx, hy), 2.5, 2.5)
                    chosen = (self.pen_selected == idx)
                    painter.setPen(QPen(QColor("#ffffff"), 1))
                    painter.setBrush(QColor("#2563eb") if chosen else QColor("#f59e0b"))
                    half = 5.0 if chosen else 3.0
                    painter.drawRect(QRectF(ax - half, ay - half, half * 2, half * 2))

        # Lasso preview
        if self.lasso_points:
            pts = [QPointF(r.x() + (p[0] / cw) * r.width(),
                           r.y() + (p[1] / ch) * r.height()) for p in self.lasso_points]
            painter.setPen(QPen(QColor("#38bdf8"), 2))
            painter.drawPolyline(QPolygonF(pts))

        # Drag marquee preview
        if self.selection_rect is not None:
            x1, y1, x2, y2 = self.selection_rect
            sx1 = r.x() + int((x1 / cw) * r.width())
            sy1 = r.y() + int((y1 / ch) * r.height())
            sx2 = r.x() + int((x2 / cw) * r.width())
            sy2 = r.y() + int((y2 / ch) * r.height())
            painter.setBrush(Qt.BrushStyle.NoBrush)
            if self.active_tool == "crop":
                painter.setBrush(QColor(0, 0, 0, 90))
            box = QRect(QPoint(sx1, sy1), QPoint(sx2, sy2))
            painter.setPen(QPen(QColor(0, 0, 0, 170), 3))
            if self.selection_ellipse:
                painter.drawEllipse(box)
            else:
                painter.drawRect(box)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor("#38bdf8"), 2, Qt.PenStyle.DashLine))
            if self.selection_ellipse:
                painter.drawEllipse(box)
            else:
                painter.drawRect(box)

        # Line / shape / gradient preview
        if self.drag_start_pt is not None and self.hover_pt is not None and \
                self.active_tool in ("line", "shape", "gradient"):
            img_pt = self._widget_to_image_coords(self.hover_pt)
            if img_pt is not None:
                p1 = QPointF(r.x() + (self.drag_start_pt[0] / cw) * r.width(),
                             r.y() + (self.drag_start_pt[1] / ch) * r.height())
                p2 = QPointF(r.x() + (img_pt[0] / cw) * r.width(),
                             r.y() + (img_pt[1] / ch) * r.height())
                painter.setPen(QPen(QColor("#38bdf8"), 2, Qt.PenStyle.DashLine))
                if self.active_tool == "shape":
                    painter.drawRect(QRectF(p1, p2).normalized())
                else:
                    painter.drawLine(p1, p2)

        # Brush cursor
        if self.hover_pt is not None and self.active_tool in (
                "brush", "eraser", "clone", "heal", "smudge", "blur", "sharpen",
                "dodge", "burn", "sponge") and r.contains(self.hover_pt):
            radius = max(2.0, (self.brush_size / 2.0) * (r.width() / max(1, cw)))
            painter.setPen(QPen(QColor(255, 255, 255, 200), 1))
            painter.drawEllipse(QPointF(self.hover_pt), radius, radius)

        # Guides
        if self.show_guides:
            painter.setPen(QPen(QColor("#22d3ee"), 1, Qt.PenStyle.DashLine))
            for gx in self.guides_v:
                px = r.x() + (gx / cw) * r.width()
                painter.drawLine(QPointF(px, r.y()), QPointF(px, r.y() + r.height()))
            for gy in self.guides_h:
                py = r.y() + (gy / ch) * r.height()
                painter.drawLine(QPointF(r.x(), py), QPointF(r.x() + r.width(), py))
            if self.drag_guide is not None and self.drag_guide_pos is not None:
                painter.setPen(QPen(QColor("#22d3ee"), 1, Qt.PenStyle.DotLine))
                if self.drag_guide == "h":
                    painter.drawLine(QPointF(0, self.drag_guide_pos.y()),
                                     QPointF(self.width(), self.drag_guide_pos.y()))
                else:
                    painter.drawLine(QPointF(self.drag_guide_pos.x(), 0),
                                     QPointF(self.drag_guide_pos.x(), self.height()))

        if self.rotation:
            painter.restore()

        # Rulers stay straight on screen
        if self.show_rulers and not r.isNull():
            painter.fillRect(QRect(0, 0, self.width(), 18), QColor(24, 24, 27, 230))
            painter.fillRect(QRect(0, 0, 18, self.height()), QColor(24, 24, 27, 230))
            painter.setPen(QColor("#52525b"))
            step = 100
            while step * (r.width() / max(1, cw)) < 55:
                step *= 2
            painter.setFont(self._ruler_font)
            for x in range(0, int(cw) + 1, step):
                px = r.x() + (x / cw) * r.width()
                painter.drawLine(QPointF(px, 12), QPointF(px, 18))
                painter.drawText(QPointF(px + 2, 10), str(x))
            for y in range(0, int(ch) + 1, step):
                py = r.y() + (y / ch) * r.height()
                painter.drawLine(QPointF(12, py), QPointF(18, py))
                painter.drawText(QPointF(1, py - 2), str(y))


# ----------------------------------------------------------------------------
# Small dialogs
# ----------------------------------------------------------------------------
class AdjustDialog(QDialog):
    """Generic adjustment dialog built from a list of slider specs."""

    def __init__(self, title, specs, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(340)
        self.values = {}
        layout = QVBoxLayout(self)
        form = QFormLayout()
        for key, label, lo, hi, default in specs:
            spin = QDoubleSpinBox()
            spin.setRange(lo, hi)
            spin.setValue(default)
            spin.setSingleStep(0.1 if hi <= 10 else 1.0)
            spin.setDecimals(2 if hi <= 10 else 0)
            self.values[key] = spin
            form.addRow(label, spin)
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def result_values(self):
        return {k: w.value() for k, w in self.values.items()}


BATCH_FILTERS = ["None", "gaussian", "box", "motion", "radial", "unsharp", "sharpen",
                 "high_pass", "edge_enhance", "noise", "median", "reduce_noise", "grain",
                 "ripple", "twirl", "pixelate", "oil", "cartoon", "sketch", "emboss",
                 "find_edges", "glow", "vignette"]


def _unique_path(path):
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    i = 2
    while os.path.exists(f"{base}_{i}{ext}"):
        i += 1
    return f"{base}_{i}{ext}"


class TextLayerDialog(QDialog):
    """Edit the words, size, colour and place of a text layer."""

    def __init__(self, info, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Edit Text Layer")
        self.setMinimumWidth(400)
        self.info = copy.deepcopy(info)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.edit_text = QLineEdit(str(self.info.get("text", "")))
        form.addRow("Text:", self.edit_text)
        self.spin_size = QSpinBox()
        self.spin_size.setRange(6, 600)
        self.spin_size.setValue(int(self.info.get("size", 64)))
        form.addRow("Size:", self.spin_size)
        self.btn_color = QPushButton()
        self.btn_color.clicked.connect(self._pick_color)
        self._paint_color()
        form.addRow("Color:", self.btn_color)
        self.spin_x = QSpinBox()
        self.spin_x.setRange(0, 20000)
        self.spin_x.setValue(int(self.info.get("pos", [0, 0])[0]))
        self.spin_y = QSpinBox()
        self.spin_y.setRange(0, 20000)
        self.spin_y.setValue(int(self.info.get("pos", [0, 0])[1]))
        pos_row = QHBoxLayout()
        pos_row.addWidget(QLabel("X:"))
        pos_row.addWidget(self.spin_x)
        pos_row.addWidget(QLabel("Y:"))
        pos_row.addWidget(self.spin_y)
        form.addRow("Place:", pos_row)
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _paint_color(self):
        c = self.info.get("color", [255, 255, 255])
        self.btn_color.setStyleSheet(
            f"background-color: rgb({c[0]}, {c[1]}, {c[2]}); border: 1px solid #3f3f46;")
        self.btn_color.setText("%02X%02X%02X" % (c[0], c[1], c[2]))

    def _pick_color(self):
        c = self.info.get("color", [255, 255, 255])
        col = QColorDialog.getColor(QColor(c[0], c[1], c[2]), self, "Text Color")
        if col.isValid():
            self.info["color"] = [col.red(), col.green(), col.blue()]
            self._paint_color()

    def result_info(self):
        return {"text": self.edit_text.text(), "size": int(self.spin_size.value()),
                "color": self.info.get("color", [255, 255, 255]),
                "pos": [int(self.spin_x.value()), int(self.spin_y.value())],
                "font": self.info.get("font")}


class BatchDialog(QDialog):
    """Resize, filter, adjust and save many files at once."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Batch Process")
        self.setMinimumWidth(560)
        self.files = []
        self.out_dir = ""
        layout = QVBoxLayout(self)
        info = QLabel("Run the same edit on many files. Result files go to the output folder.")
        info.setWordWrap(True)
        info.setStyleSheet("color: #a1a1aa;")
        layout.addWidget(info)

        self.list = QListWidget()
        self.list.setMinimumHeight(110)
        layout.addWidget(self.list)
        file_row = QHBoxLayout()
        b_files = QPushButton("Add Files...")
        b_files.clicked.connect(self._add_files)
        b_folder = QPushButton("Add Folder...")
        b_folder.clicked.connect(self._add_folder)
        b_clear = QPushButton("Clear")
        b_clear.clicked.connect(lambda: (self.files.clear(), self.list.clear()))
        for b in (b_files, b_folder, b_clear):
            file_row.addWidget(b)
        layout.addLayout(file_row)

        form = QFormLayout()
        self.combo_format = QComboBox()
        for label, _fmt, _ext in CONVERT_FORMATS:
            self.combo_format.addItem(label)
        self.combo_format.setCurrentIndex(1)
        form.addRow("Output type:", self.combo_format)
        self.spin_quality = QSpinBox()
        self.spin_quality.setRange(40, 100)
        self.spin_quality.setValue(92)
        form.addRow("Quality:", self.spin_quality)
        self.edit_suffix = QLineEdit("_edited")
        form.addRow("Name suffix:", self.edit_suffix)
        out_row = QHBoxLayout()
        self.lbl_out = QLabel("Same folder as the input")
        self.lbl_out.setStyleSheet("color: #a1a1aa;")
        b_out = QPushButton("Choose...")
        b_out.clicked.connect(self._choose_out)
        out_row.addWidget(self.lbl_out, stretch=1)
        out_row.addWidget(b_out)
        form.addRow("Output folder:", out_row)
        self.spin_percent = QSpinBox()
        self.spin_percent.setRange(0, 400)
        self.spin_percent.setValue(0)
        self.spin_percent.setSuffix(" % (0 = off)")
        form.addRow("Resize percent:", self.spin_percent)
        self.spin_max_w = QSpinBox()
        self.spin_max_w.setRange(0, 20000)
        self.spin_max_h = QSpinBox()
        self.spin_max_h.setRange(0, 20000)
        size_row = QHBoxLayout()
        size_row.addWidget(QLabel("W:"))
        size_row.addWidget(self.spin_max_w)
        size_row.addWidget(QLabel("H:"))
        size_row.addWidget(self.spin_max_h)
        form.addRow("Max size (0 = off):", size_row)
        self.combo_filter = QComboBox()
        self.combo_filter.addItems(BATCH_FILTERS)
        form.addRow("Filter:", self.combo_filter)
        self.spin_amount = QDoubleSpinBox()
        self.spin_amount.setRange(0.05, 3.0)
        self.spin_amount.setSingleStep(0.1)
        self.spin_amount.setValue(0.5)
        form.addRow("Filter amount:", self.spin_amount)
        self.spin_exposure = QDoubleSpinBox()
        self.spin_exposure.setRange(-3.0, 3.0)
        self.spin_exposure.setSingleStep(0.1)
        form.addRow("Exposure:", self.spin_exposure)
        self.spin_sat = QDoubleSpinBox()
        self.spin_sat.setRange(0.2, 3.0)
        self.spin_sat.setSingleStep(0.1)
        self.spin_sat.setValue(1.0)
        form.addRow("Saturation:", self.spin_sat)
        self.spin_sharp = QDoubleSpinBox()
        self.spin_sharp.setRange(0.0, 3.0)
        self.spin_sharp.setSingleStep(0.1)
        form.addRow("Sharpness:", self.spin_sharp)
        layout.addLayout(form)

        self.progress = QProgressBar()
        self.progress.setValue(0)
        layout.addWidget(self.progress)
        self.lbl_result = QLabel("")
        self.lbl_result.setStyleSheet("color: #a1a1aa;")
        layout.addWidget(self.lbl_result)
        run_row = QHBoxLayout()
        b_close = QPushButton("Close")
        b_close.clicked.connect(self.accept)
        self.btn_run = QPushButton("Start")
        self.btn_run.setObjectName("primary")
        self.btn_run.clicked.connect(self.run_batch)
        run_row.addStretch()
        run_row.addWidget(b_close)
        run_row.addWidget(self.btn_run)
        layout.addLayout(run_row)

    def _add_file_paths(self, paths):
        for p in paths:
            if p not in self.files and os.path.isfile(p):
                self.files.append(p)
                self.list.addItem(os.path.basename(p))

    def _add_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Add Files", "", CONVERT_INPUT_FILTER)
        self._add_file_paths(paths)

    def _add_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Add Folder")
        if not folder:
            return
        found = []
        for name in sorted(os.listdir(folder)):
            if os.path.splitext(name)[1].lower() in CONVERT_INPUT_EXTS:
                found.append(os.path.join(folder, name))
        self._add_file_paths(found)

    def _choose_out(self):
        folder = QFileDialog.getExistingDirectory(self, "Output Folder")
        if folder:
            self.out_dir = folder
            self.lbl_out.setText(folder)

    def settings(self):
        _label, _fmt, ext = CONVERT_FORMATS[self.combo_format.currentIndex()]
        filter_key = self.combo_filter.currentText()
        return {"ext": ext, "quality": int(self.spin_quality.value()),
                "percent": int(self.spin_percent.value()),
                "max_w": int(self.spin_max_w.value()), "max_h": int(self.spin_max_h.value()),
                "filter": "" if filter_key == "None" else filter_key,
                "amount": float(self.spin_amount.value()),
                "exposure": float(self.spin_exposure.value()),
                "saturation": float(self.spin_sat.value()),
                "sharpness": float(self.spin_sharp.value())}

    def run_batch(self):
        if not self.files:
            QMessageBox.information(self, "Batch", "Add at least one file first.")
            return 0
        settings = self.settings()
        out_dir = self.out_dir or os.path.dirname(self.files[0])
        try:
            os.makedirs(out_dir, exist_ok=True)
        except Exception as e:
            QMessageBox.critical(self, "Batch", f"Cannot use that output folder:\n{e}")
            return 0
        suffix = self.edit_suffix.text().strip()
        errors = []
        done = 0
        for i, src in enumerate(self.files):
            name = os.path.splitext(os.path.basename(src))[0] + suffix + settings["ext"]
            dst = _unique_path(os.path.join(out_dir, name))
            try:
                batch_process_file(src, dst, settings)
                done += 1
            except Exception as e:
                errors.append(f"{os.path.basename(src)}: {e}")
            self.progress.setValue(int(100 * (i + 1) / len(self.files)))
            QApplication.processEvents()
        self.lbl_result.setText(f"Done: {done} of {len(self.files)} files. Folder: {out_dir}")
        if errors:
            QMessageBox.warning(self, "Batch", "Some files failed:\n" + "\n".join(errors[:5]))
        return done


class ActionsDialog(QDialog):
    """Record edits, then play them again."""

    def __init__(self, app_ref):
        super().__init__(app_ref)
        self.app_ref = app_ref
        self.setWindowTitle("Actions")
        self.setMinimumWidth(430)
        layout = QVBoxLayout(self)
        info = QLabel("Turn Record on, make your edits, then press Play on another image.")
        info.setWordWrap(True)
        info.setStyleSheet("color: #a1a1aa;")
        layout.addWidget(info)
        self.list = QListWidget()
        self.list.setMinimumHeight(150)
        layout.addWidget(self.list)
        row = QHBoxLayout()
        self.btn_record = QPushButton("Record")
        self.btn_record.setCheckable(True)
        self.btn_record.toggled.connect(self._toggle_record)
        b_play = QPushButton("Play")
        b_play.clicked.connect(self._play)
        b_clear = QPushButton("Clear")
        b_clear.clicked.connect(self._clear)
        row.addWidget(self.btn_record)
        row.addWidget(b_play)
        row.addWidget(b_clear)
        row.addStretch()
        layout.addLayout(row)
        row2 = QHBoxLayout()
        b_save = QPushButton("Save Action...")
        b_save.clicked.connect(self._save)
        b_load = QPushButton("Load Action...")
        b_load.clicked.connect(self._load)
        b_close = QPushButton("Close")
        b_close.clicked.connect(self.hide)
        row2.addWidget(b_save)
        row2.addWidget(b_load)
        row2.addStretch()
        row2.addWidget(b_close)
        layout.addLayout(row2)
        self.refresh()

    @staticmethod
    def describe(step):
        op = step.get("op")
        if op == "filter":
            return f"Filter: {step.get('key')} ({step.get('amount', 1.0)})"
        if op == "adjust":
            return f"Adjust: {step.get('kind')}"
        if op == "rotate":
            return f"Rotate image ({step.get('k')} x 90)"
        if op == "flip_canvas":
            return "Flip image " + ("horizontal" if step.get("h") else "vertical")
        if op == "flip_layer":
            return "Flip layer " + ("horizontal" if step.get("h") else "vertical")
        if op == "trim":
            return "Trim clear edges"
        return str(step)

    def refresh(self):
        self.list.clear()
        for i, step in enumerate(self.app_ref.recorded_steps):
            self.list.addItem(f"{i + 1}. {self.describe(step)}")
        self.btn_record.blockSignals(True)
        self.btn_record.setChecked(bool(self.app_ref.recording))
        self.btn_record.blockSignals(False)

    def _toggle_record(self, on):
        self.app_ref.recording = bool(on)
        self.app_ref.status_label.setText(
            "Recording actions. Make your edits now." if on else "Recording stopped.")

    def _play(self):
        count = self.app_ref.play_actions(self.app_ref.recorded_steps)
        self.refresh()
        return count

    def _clear(self):
        self.app_ref.recorded_steps = []
        self.refresh()

    def _save(self):
        if not self.app_ref.recorded_steps:
            QMessageBox.information(self, "Actions", "Record a few steps first.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save Action", "action.json",
                                              "Action (*.json)")
        if not path:
            return
        if not path.lower().endswith(".json"):
            path += ".json"
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(self.app_ref.recorded_steps, fh, indent=1)
        self.app_ref.status_label.setText(f"Action saved to {path}")

    def _load(self):
        path, _ = QFileDialog.getOpenFileName(self, "Load Action", "", "Action (*.json)")
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as fh:
                steps = json.load(fh)
            if isinstance(steps, list):
                self.app_ref.recorded_steps = steps
                self.refresh()
        except Exception as e:
            QMessageBox.critical(self, "Actions", f"Could not load:\n{e}")


class LayerStyleDialog(QDialog):
    """Drop shadow, outer glow and stroke for one layer."""

    def __init__(self, effects, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Layer Style")
        self.setMinimumWidth(430)
        self.effects = copy.deepcopy(effects or default_effects())
        layout = QVBoxLayout(self)
        tips = QLabel("These effects sit under the layer pixels. They stay editable.")
        tips.setWordWrap(True)
        tips.setStyleSheet("color: #a1a1aa;")
        layout.addWidget(tips)

        sh = self.effects["shadow"]
        self.chk_shadow = QCheckBox("Drop shadow")
        self.chk_shadow.setChecked(bool(sh["on"]))
        layout.addWidget(self.chk_shadow)
        form = QFormLayout()
        self.btn_shadow_color = self._color_button(sh["color"])
        form.addRow("Shadow color:", self.btn_shadow_color)
        self.spin_shadow_opacity = self._spin(0, 100, int(round(sh["opacity"] * 100)), "%")
        form.addRow("Shadow opacity:", self.spin_shadow_opacity)
        self.spin_shadow_size = self._spin(1, 120, int(sh["size"]), " px")
        form.addRow("Shadow softness:", self.spin_shadow_size)
        self.spin_shadow_distance = self._spin(0, 300, int(sh["distance"]), " px")
        form.addRow("Shadow distance:", self.spin_shadow_distance)
        self.spin_shadow_angle = self._spin(0, 360, int(sh["angle"]), " deg")
        form.addRow("Shadow angle:", self.spin_shadow_angle)
        layout.addLayout(form)

        gl = self.effects["glow"]
        self.chk_glow = QCheckBox("Outer glow")
        self.chk_glow.setChecked(bool(gl["on"]))
        layout.addWidget(self.chk_glow)
        gform = QFormLayout()
        self.btn_glow_color = self._color_button(gl["color"])
        gform.addRow("Glow color:", self.btn_glow_color)
        self.spin_glow_opacity = self._spin(0, 100, int(round(gl["opacity"] * 100)), "%")
        gform.addRow("Glow opacity:", self.spin_glow_opacity)
        self.spin_glow_size = self._spin(1, 150, int(gl["size"]), " px")
        gform.addRow("Glow size:", self.spin_glow_size)
        layout.addLayout(gform)

        st = self.effects["stroke"]
        self.chk_stroke = QCheckBox("Stroke")
        self.chk_stroke.setChecked(bool(st["on"]))
        layout.addWidget(self.chk_stroke)
        sform = QFormLayout()
        self.btn_stroke_color = self._color_button(st["color"])
        sform.addRow("Stroke color:", self.btn_stroke_color)
        self.spin_stroke_width = self._spin(1, 40, int(st["width"]), " px")
        sform.addRow("Stroke width:", self.spin_stroke_width)
        layout.addLayout(sform)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    @staticmethod
    def _spin(lo, hi, val, suffix=""):
        spin = QSpinBox()
        spin.setRange(lo, hi)
        spin.setValue(max(lo, min(hi, int(val))))
        if suffix:
            spin.setSuffix(suffix)
        return spin

    def _color_button(self, rgb):
        btn = QPushButton()
        btn.setFixedHeight(26)
        btn.setProperty("rgb", [int(rgb[0]), int(rgb[1]), int(rgb[2])])
        btn.clicked.connect(lambda: self._pick(btn))
        self._paint(btn)
        return btn

    @staticmethod
    def _paint(btn):
        rgb = btn.property("rgb")
        btn.setStyleSheet(f"background-color: rgb({rgb[0]}, {rgb[1]}, {rgb[2]});"
                          " border: 1px solid #3f3f46; color: #ffffff;")
        btn.setText("%02X%02X%02X" % (rgb[0], rgb[1], rgb[2]))

    def _pick(self, btn):
        rgb = btn.property("rgb")
        col = QColorDialog.getColor(QColor(rgb[0], rgb[1], rgb[2]), self, "Choose color")
        if col.isValid():
            btn.setProperty("rgb", [col.red(), col.green(), col.blue()])
            self._paint(btn)

    def result_effects(self):
        sh = self.effects["shadow"]
        sh["on"] = self.chk_shadow.isChecked()
        sh["color"] = list(self.btn_shadow_color.property("rgb"))
        sh["opacity"] = self.spin_shadow_opacity.value() / 100.0
        sh["size"] = float(self.spin_shadow_size.value())
        sh["distance"] = float(self.spin_shadow_distance.value())
        sh["angle"] = float(self.spin_shadow_angle.value())
        gl = self.effects["glow"]
        gl["on"] = self.chk_glow.isChecked()
        gl["color"] = list(self.btn_glow_color.property("rgb"))
        gl["opacity"] = self.spin_glow_opacity.value() / 100.0
        gl["size"] = float(self.spin_glow_size.value())
        st = self.effects["stroke"]
        st["on"] = self.chk_stroke.isChecked()
        st["color"] = list(self.btn_stroke_color.property("rgb"))
        st["width"] = int(self.spin_stroke_width.value())
        return self.effects


# ----------------------------------------------------------------------------
# Tool icons (drawn with QPainter, no image files needed)
# ----------------------------------------------------------------------------
def make_tool_icon(key, size=20, color="#f4f4f5"):
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    col = QColor(color)
    pen = QPen(col, 1.5)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    mid = size / 2.0
    lo, hi = 2.0, size - 2.0

    def tri(ax, ay, dx, dy, length=3.4, half=2.8):
        p.save()
        p.translate(ax, ay)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawPolygon(QPolygonF([
            QPointF(0.0, 0.0),
            QPointF(-length * dx - half * dy, -length * dy + half * dx),
            QPointF(-length * dx + half * dy, -length * dy - half * dx),
        ]))
        p.restore()

    if key == "move":
        p.drawLine(QPointF(mid, lo), QPointF(mid, hi))
        p.drawLine(QPointF(lo, mid), QPointF(hi, mid))
        tri(mid, lo, 0, -1)
        tri(mid, hi, 0, 1)
        tri(lo, mid, -1, 0)
        tri(hi, mid, 1, 0)
    elif key == "marquee":
        p.setPen(QPen(col, 1.4, Qt.PenStyle.DashLine))
        p.drawRect(QRectF(3.5, 4.0, size - 7.0, size - 8.0))
    elif key == "ellipse":
        p.drawEllipse(QRectF(3.0, 4.5, size - 6.0, size - 9.0))
    elif key == "lasso":
        path = QPainterPath()
        path.moveTo(5.0, 15.0)
        path.cubicTo(1.0, 6.0, 17.0, 1.5, 16.0, 10.0)
        path.lineTo(8.0, 16.0)
        p.drawPath(path)
    elif key == "wand":
        p.drawPolygon(QPolygonF([
            QPointF(9.0, 2.0), QPointF(10.6, 7.4), QPointF(16.0, 9.0),
            QPointF(10.6, 10.6), QPointF(9.0, 16.0), QPointF(7.4, 10.6),
            QPointF(2.0, 9.0), QPointF(7.4, 7.4),
        ]))
    elif key == "crop":
        p.drawLine(QPointF(6.0, 2.5), QPointF(6.0, 14.0))
        p.drawLine(QPointF(2.5, 6.0), QPointF(14.0, 6.0))
        p.drawLine(QPointF(14.0, 6.0), QPointF(14.0, 17.0))
        p.drawLine(QPointF(6.0, 14.0), QPointF(17.0, 14.0))
    elif key == "brush":
        p.setPen(QPen(col, 2.2))
        p.drawLine(QPointF(14.5, 4.0), QPointF(9.0, 9.5))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawPolygon(QPolygonF([QPointF(8.0, 10.0), QPointF(3.5, 16.5), QPointF(10.0, 15.0)]))
    elif key == "eraser":
        p.drawPolygon(QPolygonF([QPointF(5.0, 11.0), QPointF(11.0, 4.0),
                                 QPointF(16.5, 9.5), QPointF(10.5, 16.0)]))
        p.drawLine(QPointF(8.0, 8.0), QPointF(13.5, 13.5))
    elif key == "clone":
        p.drawEllipse(QRectF(3.0, 4.0, 10.0, 10.0))
        p.drawEllipse(QRectF(8.0, 8.0, 9.0, 9.0))
    elif key == "heal":
        p.drawEllipse(QRectF(3.5, 3.5, size - 7.0, size - 7.0))
        p.drawLine(QPointF(mid, 6.5), QPointF(mid, 13.5))
        p.drawLine(QPointF(6.5, mid), QPointF(13.5, mid))
    elif key == "dodge":
        p.drawEllipse(QRectF(6.0, 6.0, 8.0, 8.0))
        for a in ((10, 2, 10, 4.5), (10, 15.5, 10, 18),
                  (2, 10, 4.5, 10), (15.5, 10, 18, 10)):
            p.drawLine(QPointF(a[0], a[1]), QPointF(a[2], a[3]))
    elif key == "burn":
        p.setBrush(QColor(255, 138, 92))
        p.drawEllipse(QRectF(4.0, 4.0, 12.0, 12.0))
        p.setBrush(QColor(120, 40, 20, 180))
        p.drawChord(QRectF(4.0, 4.0, 12.0, 12.0), 90 * 16, 180 * 16)
    elif key == "text":
        p.setPen(QPen(col, 1.8))
        p.drawLine(QPointF(4.5, 5.0), QPointF(15.5, 5.0))
        p.drawLine(QPointF(10.0, 5.0), QPointF(10.0, 16.0))
        p.drawLine(QPointF(6.5, 16.0), QPointF(13.5, 16.0))
    elif key == "eyedropper":
        p.setPen(QPen(col, 1.8))
        p.drawLine(QPointF(14.5, 4.0), QPointF(9.0, 9.5))
        p.drawPolygon(QPolygonF([QPointF(8.0, 8.5), QPointF(11.0, 11.5), QPointF(4.0, 16.5)]))
    elif key == "bucket":
        p.drawPolygon(QPolygonF([QPointF(4.0, 9.0), QPointF(10.0, 3.0),
                                 QPointF(16.0, 9.0), QPointF(10.0, 15.0)]))
        p.drawLine(QPointF(6.5, 11.5), QPointF(13.5, 11.5))
        p.setBrush(col)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(14.0, 13.5, 3.5, 4.5))
    elif key == "gradient":
        grad = QLinearGradient(QPointF(4, 4), QPointF(16, 16))
        grad.setColorAt(0.0, QColor(255, 255, 255, 240))
        grad.setColorAt(1.0, QColor(255, 255, 255, 15))
        p.setBrush(QBrush(grad))
        p.drawRect(QRectF(3.5, 3.5, 13.0, 13.0))
    elif key == "line":
        p.drawLine(QPointF(4.5, 15.5), QPointF(15.5, 4.5))
        p.setBrush(col)
        p.drawEllipse(QRectF(3.2, 14.2, 2.6, 2.6))
        p.drawEllipse(QRectF(14.2, 3.2, 2.6, 2.6))
    elif key == "shape":
        p.setBrush(QColor(255, 255, 255, 70))
        p.drawRect(QRectF(4.0, 5.0, 12.0, 10.0))
    elif key == "zoom":
        p.drawEllipse(QRectF(3.5, 3.5, 9.5, 9.5))
        p.drawLine(QPointF(12.5, 12.5), QPointF(16.5, 16.5))
        p.drawLine(QPointF(8.2, 6.0), QPointF(8.2, 10.5))
    elif key == "pan":
        p.drawRoundedRect(QRectF(5.0, 8.0, 10.0, 8.5), 3.0, 3.0)
        for x in (7.0, 9.5, 12.0):
            p.drawLine(QPointF(x, 8.0), QPointF(x, 4.5))
        p.drawLine(QPointF(5.0, 12.0), QPointF(2.5, 10.0))
    elif key == "pen":
        p.drawPolygon(QPolygonF([QPointF(10.0, 2.5), QPointF(14.0, 10.0),
                                 QPointF(10.0, 17.0), QPointF(6.0, 10.0)]))
        p.drawLine(QPointF(10.0, 10.0), QPointF(10.0, 17.0))
        p.setBrush(col)
        p.drawEllipse(QPointF(10.0, 6.0), 1.4, 1.4)
    elif key == "freeform_pen":
        path = QPainterPath()
        path.moveTo(3.0, 14.0)
        path.cubicTo(7.0, 3.0, 13.0, 17.0, 17.0, 6.0)
        p.drawPath(path)
        p.setBrush(col)
        p.drawRect(QRectF(1.8, 12.8, 2.6, 2.6))
        p.drawRect(QRectF(15.6, 4.8, 2.6, 2.6))
    elif key == "magic_eraser":
        p.drawPolygon(QPolygonF([QPointF(4.5, 11.0), QPointF(10.5, 4.0),
                                 QPointF(16.0, 9.5), QPointF(10.0, 16.0)]))
        p.setBrush(col)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawPolygon(QPolygonF([QPointF(15.0, 2.5), QPointF(16.2, 4.3),
                                 QPointF(18.0, 4.5), QPointF(16.2, 4.8),
                                 QPointF(15.0, 6.5), QPointF(14.2, 4.8),
                                 QPointF(12.5, 4.5), QPointF(14.2, 4.3)]))
    elif key == "smudge":
        p.drawEllipse(QRectF(4.0, 7.0, 12.0, 8.0))
        p.drawLine(QPointF(4.0, 13.0), QPointF(2.0, 16.0))
        p.drawLine(QPointF(9.0, 7.0), QPointF(8.0, 3.0))
        p.drawLine(QPointF(13.0, 7.0), QPointF(13.5, 3.5))
    elif key == "blur":
        path = QPainterPath()
        path.moveTo(10.0, 2.5)
        path.cubicTo(15.0, 7.0, 15.0, 13.0, 10.0, 16.5)
        path.cubicTo(5.0, 13.0, 5.0, 7.0, 10.0, 2.5)
        p.drawPath(path)
    elif key == "sharpen":
        p.drawLine(QPointF(10.0, 3.0), QPointF(16.0, 16.0))
        p.drawLine(QPointF(10.0, 3.0), QPointF(4.0, 16.0))
        p.drawLine(QPointF(4.0, 16.0), QPointF(16.0, 16.0))
        p.drawLine(QPointF(10.0, 8.0), QPointF(10.0, 16.0))
    elif key == "sponge":
        p.drawEllipse(QRectF(3.0, 3.0, 14.0, 14.0))
        p.setBrush(col)
        p.setPen(Qt.PenStyle.NoPen)
        for spot in ((7.0, 7.0), (12.0, 8.0), (8.0, 12.0), (13.0, 12.5)):
            p.drawEllipse(QPointF(spot[0], spot[1]), 1.2, 1.2)
    elif key == "path_select":
        p.setBrush(QColor(255, 255, 255, 40))
        p.drawPolygon(QPolygonF([QPointF(4.5, 3.5), QPointF(4.5, 14.5),
                                 QPointF(8.0, 11.5), QPointF(11.0, 17.0),
                                 QPointF(13.0, 15.6), QPointF(10.2, 10.4),
                                 QPointF(15.0, 10.0)]))
        p.setBrush(col)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRect(QRectF(12.8, 2.0, 3.2, 3.2))
        p.drawRect(QRectF(2.0, 14.0, 3.2, 3.2))
    elif key == "cutout":
        p.drawPolygon(QPolygonF([
            QPointF(9.0, 2.0), QPointF(10.6, 7.4), QPointF(16.0, 9.0),
            QPointF(10.6, 10.6), QPointF(9.0, 16.0), QPointF(7.4, 10.6),
            QPointF(2.0, 9.0), QPointF(7.4, 7.4),
        ]))
        p.setPen(QPen(col, 1.1, Qt.PenStyle.DashLine))
        p.drawRect(QRectF(2.0, 2.0, size - 4.0, size - 4.0))
    elif key == "convert":
        p.drawLine(QPointF(3.5, 7.0), QPointF(14.5, 7.0))
        tri(15.5, 7.0, 1, 0, 3.0, 2.4)
        p.drawLine(QPointF(16.5, 13.0), QPointF(5.5, 13.0))
        tri(4.5, 13.0, -1, 0, 3.0, 2.4)
    p.end()
    return QIcon(pix)


# ----------------------------------------------------------------------------
# Image conversion
# ----------------------------------------------------------------------------
CONVERT_FORMATS = [
    ("PNG (keeps transparency)", "PNG", ".png"),
    ("JPEG", "JPEG", ".jpg"),
    ("WebP", "WEBP", ".webp"),
    ("TIFF", "TIFF", ".tiff"),
    ("BMP", "BMP", ".bmp"),
    ("GIF", "GIF", ".gif"),
    ("ICO Icon", "ICO", ".ico"),
    ("TGA", "TGA", ".tga"),
    ("PPM", "PPM", ".ppm"),
    ("PDF Document", "PDF", ".pdf"),
]

CONVERT_INPUT_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp",
                      ".gif", ".ico", ".tga", ".ppm", ".pgm", ".psd", ".cr2",
                      ".cr3", ".nef", ".arw", ".dng", ".raf", ".orf", ".rw2",
                      ".srw", ".pef")

CONVERT_INPUT_FILTER = (
    "Images (*.png *.jpg *.jpeg *.webp *.tif *.tiff *.bmp *.gif *.ico *.tga "
    "*.ppm *.pgm *.psd *.cr2 *.cr3 *.nef *.arw *.dng *.raf *.orf *.rw2 *.srw *.pef);;"
    "All Files (*)"
)


def load_any_image(path):
    """Open almost any image file (Pillow first, then RAW or OpenCV)."""
    try:
        im = Image.open(path)
        im.load()
        return im
    except Exception as first_error:
        ext = os.path.splitext(path)[1].lower()
        if ext in RAW_EXTS and HAS_RAWPY:
            with rawpy.imread(path) as raw:
                return Image.fromarray(raw.postprocess(use_camera_wb=True))
        arr = cv2.imread(path, cv2.IMREAD_UNCHANGED)
        if arr is None:
            raise first_error
        if arr.ndim == 2:
            return Image.fromarray(arr)
        if arr.shape[2] == 4:
            return Image.fromarray(cv2.cvtColor(arr, cv2.COLOR_BGRA2RGBA))
        if arr.shape[2] == 3:
            return Image.fromarray(cv2.cvtColor(arr, cv2.COLOR_BGR2RGB))
        return Image.fromarray(arr)


VIDEO_EXTS = (".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v", ".mpg", ".mpeg", ".wmv")

# File types a new animation can be exported as.
ANIMATION_EXPORT_TYPES = (
    ("Animated GIF (.gif)", "gif"),
    ("Animated WebP (.webp)", "webp"),
    ("MP4 Video (.mp4)", "mp4"),
    ("MOV Video (.mov)", "mov"),
    ("AVI Video (.avi)", "avi"),
    ("MKV Video (.mkv)", "mkv"),
    ("WebM Video (.webm)", "webm"),
    ("M4V Video (.m4v)", "m4v"),
    ("MPG Video (.mpg)", "mpg"),
    ("MPEG Video (.mpeg)", "mpeg"),
    ("WMV Video (.wmv)", "wmv"),
)

ANIMATION_TYPE_LABELS = {key: label for label, key in ANIMATION_EXPORT_TYPES}

VIDEO_INPUT_FILTER = ("Videos (*.mp4 *.mov *.avi *.mkv *.webm *.m4v *.mpg *.mpeg *.wmv);;"
                      "All Files (*)")


class VideoSource:
    """Read the frames of a video file, one at a time."""

    def __init__(self, path):
        self.path = path
        self.cap = cv2.VideoCapture(path)
        if not self.cap.isOpened():
            raise RuntimeError("OpenCV cannot open this video file.")
        self.count = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if self.count <= 1:
            # Some files (MPEG) do not report their length. Count the frames.
            self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            n = 0
            while n < 200000:
                ok, _frame = self.cap.read()
                if not ok:
                    break
                n += 1
            self.count = max(1, n) if n else self.count
            self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
        self.fps = float(self.cap.get(cv2.CAP_PROP_FPS) or 0.0)
        if not self.fps or self.fps > 240.0:
            self.fps = 24.0
        self.width = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        self.height = int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)

    def frame_rgba(self, index):
        """One frame as float RGBA in [0, 1], or None."""
        rgb = self.frame_rgb(index)
        if rgb is None:
            return None
        h, w = rgb.shape[:2]
        rgba = np.ones((h, w, 4), np.float32)
        rgba[:, :, :3] = rgb
        return rgba

    def frame_rgb(self, index):
        """One frame as float RGB in [0, 1], or None."""
        if index < 0 or (self.count and index >= self.count):
            return None
        self.cap.set(cv2.CAP_PROP_POS_FRAMES, int(index))
        ok, bgr = self.cap.read()
        if not ok or bgr is None:
            return None
        if bgr.ndim == 2:
            bgr = cv2.cvtColor(bgr, cv2.COLOR_GRAY2BGR)
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        return np.asarray(rgb, dtype=np.float32) / 255.0

    def close(self):
        try:
            self.cap.release()
        except Exception:
            pass


ONION_MODES = (("Onion: Off", "off"),
                ("Onion: Before", "before"),
                ("Onion: Both", "both"),
                ("Onion: Tinted", "tint"))


class AnimationSource:
    """Frames of an animated file, or a new empty animation."""

    def __init__(self, path=None):
        self.path = path or ""
        self.frames = []
        self.delays = []
        self.count = 0
        self.width = 0
        self.height = 0
        self.fps = 12.0
        if not path:
            return
        im = Image.open(path)
        total = int(getattr(im, "n_frames", 1) or 1)
        try:
            for i in range(total):
                im.seek(i)
                self.frames.append(np.asarray(im.convert("RGBA"), dtype=np.float32) / 255.0)
                self.delays.append(int(im.info.get("duration", 100) or 100))
        finally:
            im.close()
        if not self.frames:
            raise RuntimeError("This file has no frames.")
        self.count = len(self.frames)
        self.height, self.width = self.frames[0].shape[:2]
        mean_delay = (sum(self.delays) / float(len(self.delays))) if self.delays else 100.0
        self.fps = (1000.0 / mean_delay) if mean_delay > 0 else 10.0

    @classmethod
    def blank(cls, width, height, count=24, fps=12.0, transparent=False):
        """A new animation of plain frames."""
        src = cls()
        if transparent:
            frame = np.zeros((height, width, 4), np.float32)
        else:
            frame = np.ones((height, width, 4), np.float32)
        src.frames = [frame.copy() for _ in range(max(1, int(count)))]
        src.count = len(src.frames)
        src.height, src.width = int(height), int(width)
        src.fps = float(fps)
        src.delays = [max(10, int(round(1000.0 / max(1.0, float(fps)))))] * src.count
        return src

    def frame_rgba(self, index):
        """One frame as float RGBA in [0, 1], or None."""
        if index < 0 or index >= self.count:
            return None
        frame = self.frames[index]
        if frame.ndim == 3 and frame.shape[2] == 4:
            return frame
        out = np.ones(frame.shape[:2] + (4,), np.float32)
        out[:, :, :3] = frame[:, :, :3] if frame.ndim == 3 else frame
        return out

    def close(self):
        self.frames = []


def convert_image_file(src, out_dir, fmt, ext, quality=92, max_w=0, max_h=0):
    """Convert one image file to another format. Returns the output path."""
    im = load_any_image(src)
    if "A" in im.getbands():
        im = im.convert("RGBA")
    else:
        im = im.convert("RGB")
    if max_w or max_h:
        w, h = im.size
        ratio = 1.0
        if max_w and w > max_w:
            ratio = min(ratio, max_w / float(w))
        if max_h and h > max_h:
            ratio = min(ratio, max_h / float(h))
        if ratio < 1.0:
            im = im.resize((max(1, int(w * ratio)), max(1, int(h * ratio))),
                           Image.Resampling.LANCZOS)
    if fmt in ("JPEG", "PDF", "PPM", "BMP"):
        im = im.convert("RGB")
    elif fmt == "ICO":
        im = im.convert("RGBA")
        im.thumbnail((256, 256), Image.Resampling.LANCZOS)
    elif fmt == "GIF":
        im = im.convert("RGB")

    stem = os.path.splitext(os.path.basename(src))[0]
    out = os.path.join(out_dir, stem + ext)
    n = 1
    while os.path.exists(out):
        out = os.path.join(out_dir, f"{stem}_{n}{ext}")
        n += 1

    kwargs = {}
    if fmt in ("JPEG", "WEBP"):
        kwargs["quality"] = int(quality)
    if fmt == "JPEG":
        kwargs["optimize"] = True
    im.save(out, format=fmt, **kwargs)
    return out


class ConverterDialog(QDialog):
    """Convert one or many image files to another image file type."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Image Converter — any type to any type")
        self.setMinimumWidth(600)
        self.files = []

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Source images (one or many):"))

        self.file_list = QListWidget()
        self.file_list.setMinimumHeight(170)
        layout.addWidget(self.file_list)

        file_row = QHBoxLayout()
        b_files = QPushButton("Add Files...")
        b_files.clicked.connect(self._add_files)
        b_folder = QPushButton("Add Folder...")
        b_folder.clicked.connect(self._add_folder)
        b_clear = QPushButton("Clear List")
        b_clear.clicked.connect(self._clear_files)
        file_row.addWidget(b_files)
        file_row.addWidget(b_folder)
        file_row.addWidget(b_clear)
        file_row.addStretch()
        layout.addLayout(file_row)

        form = QFormLayout()
        self.combo_format = QComboBox()
        for label, fmt, ext in CONVERT_FORMATS:
            self.combo_format.addItem(f"{label}  ({ext})", (fmt, ext))
        form.addRow("Convert to:", self.combo_format)

        self.spin_quality = QSpinBox()
        self.spin_quality.setRange(1, 100)
        self.spin_quality.setValue(92)
        form.addRow("Quality (JPEG / WebP):", self.spin_quality)

        self.spin_width = QSpinBox()
        self.spin_width.setRange(0, 20000)
        self.spin_width.setValue(0)
        form.addRow("Max width (0 = keep size):", self.spin_width)

        self.spin_height = QSpinBox()
        self.spin_height.setRange(0, 20000)
        self.spin_height.setValue(0)
        form.addRow("Max height (0 = keep size):", self.spin_height)

        dir_row = QHBoxLayout()
        self.edit_dir = QLineEdit()
        self.edit_dir.setPlaceholderText("Choose an output folder")
        b_browse = QPushButton("Browse...")
        b_browse.clicked.connect(self._browse_dir)
        dir_row.addWidget(self.edit_dir, stretch=1)
        dir_row.addWidget(b_browse)
        form.addRow("Output folder:", dir_row)
        layout.addLayout(form)

        self.status = QLabel("")
        self.status.setStyleSheet("color: #a1a1aa;")
        layout.addWidget(self.status)

        buttons = QHBoxLayout()
        b_close = QPushButton("Close")
        b_close.clicked.connect(self.reject)
        b_convert = QPushButton("Convert All")
        b_convert.setObjectName("primary")
        b_convert.clicked.connect(self._convert_all)
        buttons.addStretch()
        buttons.addWidget(b_close)
        buttons.addWidget(b_convert)
        layout.addLayout(buttons)

    def _add_paths(self, paths):
        for path in paths:
            if path not in self.files:
                self.files.append(path)
                self.file_list.addItem(path)
        if self.files and not self.edit_dir.text().strip():
            self.edit_dir.setText(os.path.join(os.path.dirname(self.files[0]), "converted"))

    def _add_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Select images to convert", "",
                                                CONVERT_INPUT_FILTER)
        self._add_paths(paths)

    def _add_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Select a folder of images")
        if not folder:
            return
        try:
            names = sorted(os.listdir(folder))
        except OSError as e:
            QMessageBox.warning(self, "Image Converter", f"Cannot read the folder:\n{e}")
            return
        paths = [os.path.join(folder, n) for n in names
                 if os.path.splitext(n)[1].lower() in CONVERT_INPUT_EXTS]
        self._add_paths(paths)
        if paths:
            self.edit_dir.setText(os.path.join(folder, "converted"))

    def _clear_files(self):
        self.files = []
        self.file_list.clear()
        self.status.setText("")

    def _browse_dir(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose the output folder")
        if folder:
            self.edit_dir.setText(folder)

    def _convert_all(self):
        if not self.files:
            QMessageBox.information(self, "Image Converter", "Add at least one image first.")
            return
        out_dir = self.edit_dir.text().strip()
        if not out_dir:
            QMessageBox.information(self, "Image Converter", "Choose an output folder.")
            return
        try:
            os.makedirs(out_dir, exist_ok=True)
        except Exception as e:
            QMessageBox.critical(self, "Image Converter", f"Cannot create the folder:\n{e}")
            return

        fmt, ext = self.combo_format.currentData()
        ok_count = 0
        errors = []
        self.status.setText(f"Converting {len(self.files)} file(s)...")
        QApplication.processEvents()
        for path in self.files:
            try:
                convert_image_file(path, out_dir, fmt, ext,
                                   self.spin_quality.value(),
                                   self.spin_width.value(),
                                   self.spin_height.value())
                ok_count += 1
            except Exception as e:
                errors.append(f"{os.path.basename(path)}: {e}")
            QApplication.processEvents()

        self.status.setText(f"Done: {ok_count} file(s) saved to {out_dir}")
        if errors:
            QMessageBox.warning(self, "Image Converter",
                                f"Saved {ok_count} file(s).\n\nErrors:\n" +
                                "\n".join(errors[:8]))
        else:
            QMessageBox.information(self, "Image Converter",
                                    f"Saved {ok_count} file(s) to:\n{out_dir}")


VIDEO_STYLES = (
    ("Original colours", "none"),
    ("Black and white", "gray"),
    ("Sepia", "sepia"),
    ("Warm", "warm"),
    ("Cool", "cool"),
    ("Vivid", "vivid"),
    ("Faded film", "faded"),
    ("Night blue", "night"),
    ("Invert", "invert"),
    ("Posterize", "poster"),
    ("Soft blur", "soft"),
    ("Sharpen", "sharp"),
    ("Pixel art", "pixel"),
    ("Comic lines", "comic"),
    ("Film grain", "grain"),
    ("Vignette", "vignette"),
)


def apply_video_style(rgb, key):
    """Give one uint8 RGB frame a look. Returns uint8 RGB."""
    if key in (None, "none") or rgb is None:
        return rgb
    img = rgb.astype(np.float32)
    if key == "gray":
        return cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    if key == "sepia":
        m = np.array([[0.393, 0.769, 0.189],
                      [0.349, 0.686, 0.168],
                      [0.272, 0.534, 0.131]], np.float32)
        return np.clip(img @ m.T, 0, 255).astype(np.uint8)
    if key == "vivid":
        hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV).astype(np.float32)
        hsv[..., 1] = np.clip(hsv[..., 1] * 1.45, 0, 255)
        hsv[..., 2] = np.clip(hsv[..., 2] * 1.05, 0, 255)
        return cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2RGB)
    if key == "faded":
        hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV).astype(np.float32)
        hsv[..., 1] *= 0.5
        faded = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2RGB).astype(np.float32)
        return np.clip(faded * 0.85 + 32, 0, 255).astype(np.uint8)
    if key == "invert":
        return 255 - rgb
    if key == "poster":
        steps = 6.0
        quantized = np.round(img / 255.0 * (steps - 1.0)) * (255.0 / (steps - 1.0))
        return np.clip(quantized, 0, 255).astype(np.uint8)
    if key == "soft":
        return cv2.GaussianBlur(rgb, (0, 0), 1.8)
    if key == "sharp":
        blur = cv2.GaussianBlur(rgb, (0, 0), 1.2)
        return cv2.addWeighted(rgb, 1.6, blur, -0.7, 0)
    if key == "pixel":
        h, w = rgb.shape[:2]
        small = cv2.resize(rgb, (max(1, w // 8), max(1, h // 8)),
                           interpolation=cv2.INTER_LINEAR)
        return cv2.resize(small, (w, h), interpolation=cv2.INTER_NEAREST)
    if key == "comic":
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        edges = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C,
                                      cv2.THRESH_BINARY, 9, 9)
        colour = cv2.bilateralFilter(rgb, 9, 90, 90)
        return cv2.bitwise_and(colour, cv2.cvtColor(edges, cv2.COLOR_GRAY2RGB))
    if key == "grain":
        noise = np.random.default_rng(4).normal(0.0, 12.0, rgb.shape).astype(np.float32)
        return np.clip(img + noise, 0, 255).astype(np.uint8)
    if key == "vignette":
        h, w = rgb.shape[:2]
        yy, xx = np.ogrid[0:h, 0:w]
        r = np.sqrt(((xx - w / 2.0) / max(1.0, w / 2.0)) ** 2 +
                    ((yy - h / 2.0) / max(1.0, h / 2.0)) ** 2)
        img = img * np.clip(1.15 - 0.75 * r, 0.2, 1.0)[..., None]
    elif key == "warm":
        img = img * np.array([1.12, 1.02, 0.88], np.float32)
    elif key == "cool":
        img = img * np.array([0.88, 1.0, 1.14], np.float32)
    elif key == "night":
        img = img * np.array([0.55, 0.72, 1.15], np.float32) + 6.0
    return np.clip(img, 0, 255).astype(np.uint8)


def open_video_writer(path, width, height, fps):
    """Start a writer for one video file type. Tries a few codecs. None if all fail."""
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    codecs = {"avi": ("MJPG", "XVID", "mp4v"),
              "mov": ("mp4v", "avc1", "MJPG"),
              "webm": ("VP80", "VP90", "mp4v"),
              "wmv": ("WMV2", "mp4v"),
              "mkv": ("mp4v", "XVID", "MJPG"),
              "mpg": ("mp4v", "MJPG"),
              "mpeg": ("mp4v", "MJPG")}
    for tag in codecs.get(ext, ("mp4v", "avc1", "MJPG")):
        try:
            writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*tag), fps,
                                     (max(1, width), max(1, height)))
        except Exception:
            writer = None
        if writer is not None and writer.isOpened():
            return writer
        if writer is not None:
            writer.release()
    return None


AUDIO_CODECS = {"mp4": "aac", "mov": "aac", "m4v": "aac", "mkv": "aac",
                "webm": "libopus", "avi": "libmp3lame", "wmv": "wmav2",
                "mpg": "mp2", "mpeg": "mp2"}


def _ffmpeg_in_folder(folder):
    """An ffmpeg program in one folder or in a package folder inside it."""
    if not os.path.isdir(folder):
        return ""
    places = [folder]
    try:
        places += [os.path.join(folder, name, "binaries")
                   for name in os.listdir(folder)
                   if os.path.isdir(os.path.join(folder, name, "binaries"))]
    except OSError:
        pass
    for place in places:
        try:
            names = sorted(os.listdir(place))
        except OSError:
            continue
        for name in names:
            path = os.path.join(place, name)
            low = name.lower()
            if low.startswith("ffmpeg") and low.endswith(".exe") and os.path.isfile(path):
                return path
    return ""


def find_ffmpeg():
    """Path of an ffmpeg program, or an empty text when there is none."""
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
    roots = [os.path.dirname(os.path.abspath(sys.argv[0] or "."))]
    if getattr(sys, "frozen", False):
        roots.append(os.path.dirname(os.path.abspath(sys.executable)))
    for root in roots:
        for folder in (root, os.path.join(root, "_internal")):
            path = _ffmpeg_in_folder(folder)
            if path:
                return path
    return ""


def atempo_chain(speed):
    """ffmpeg atempo takes 0.5 to 2.0 at a time, so chain the steps."""
    parts = []
    left = float(speed)
    while left > 2.0:
        parts.append("atempo=2.0")
        left /= 2.0
    while left < 0.5:
        parts.append("atempo=0.5")
        left *= 2.0
    if abs(left - 1.0) > 1e-3:
        parts.append(f"atempo={left:.4f}")
    return parts


def mux_audio(ffmpeg, source, silent_video, out_path, start, duration,
              volume=100, fade_in=0.0, fade_out=0.0, channels=0, speed=1.0):
    """Put the sound of the source on the new video. True when it worked."""
    if not ffmpeg or not os.path.exists(source) or not os.path.exists(silent_video):
        return False
    kind = os.path.splitext(out_path)[1].lower().lstrip(".")
    codec = AUDIO_CODECS.get(kind, "aac")
    filters = []
    if abs(volume - 100) > 0.5:
        filters.append(f"volume={volume / 100.0:.3f}")
    if abs(speed - 1.0) > 1e-3:
        filters.extend(atempo_chain(speed))
    if fade_in > 0:
        filters.append(f"afade=t=in:st=0:d={fade_in:.2f}")
    if fade_out > 0:
        at = max(0.0, duration - fade_out)
        filters.append(f"afade=t=out:st={at:.2f}:d={fade_out:.2f}")
    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
           "-ss", f"{start:.3f}", "-t", f"{duration:.3f}", "-i", source,
           "-i", silent_video, "-map", "1:v:0", "-map", "0:a:0?",
           "-c:v", "copy"]
    if filters:
        cmd += ["-af", ",".join(filters)]
    cmd += ["-c:a", codec]
    if channels:
        cmd += ["-ac", str(channels)]
    cmd += ["-shortest", out_path]
    try:
        run = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
    except Exception:
        return False
    return run.returncode == 0 and os.path.exists(out_path) and os.path.getsize(out_path) > 0


# ----------------------------------------------------------------------------
# Audio conversion
# ----------------------------------------------------------------------------
# (name, file ending, ffmpeg kind)
AUDIO_CONVERT_FORMATS = [
    ("MP3", ".mp3", "mp3"),
    ("WAV (no compression)", ".wav", "wav"),
    ("FLAC (lossless compression)", ".flac", "flac"),
    ("OGG Vorbis", ".ogg", "ogg"),
    ("Opus", ".opus", "opus"),
    ("M4A (AAC)", ".m4a", "m4a"),
    ("ALAC (Apple lossless, M4A)", ".m4a", "alac"),
    ("AIFF (no compression)", ".aiff", "aiff"),
    ("WMA", ".wma", "wma"),
    ("AC3", ".ac3", "ac3"),
]

AUDIO_LOSSY_KINDS = ("mp3", "ogg", "opus", "m4a", "wma", "ac3")
AUDIO_DEPTH_KINDS = ("wav", "aiff", "flac")
AUDIO_VBR_KINDS = ("mp3", "ogg", "flac")

AUDIO_INPUT_EXTS = (".mp3", ".mp2", ".mpa", ".wav", ".flac", ".ogg", ".oga",
                    ".opus", ".m4a", ".m4b", ".aac", ".aiff", ".aif", ".aifc",
                    ".wma", ".ac3", ".amr", ".ape", ".wv", ".mpc", ".au",
                    ".mp4", ".m4v", ".mkv", ".mov", ".avi", ".webm", ".wmv",
                    ".flv", ".mpg", ".mpeg", ".ts", ".3gp")

AUDIO_INPUT_FILTER = (
    "Sound and video files (*.mp3 *.mp2 *.mpa *.wav *.flac *.ogg *.oga *.opus "
    "*.m4a *.m4b *.aac *.aiff *.aif *.aifc *.wma *.ac3 *.amr *.ape *.wv "
    "*.mpc *.au *.mp4 *.m4v *.mkv *.mov *.avi *.webm *.wmv *.flv *.mpg "
    "*.mpeg *.ts *.3gp);;Sound files (*.mp3 *.wav *.flac *.ogg *.opus *.m4a "
    "*.aac *.aiff *.wma *.ac3);;All Files (*)"
)


def probe_audio_file(ffmpeg, path):
    """Length, sample rate, channels and codec of one file. Empty when unknown."""
    info = {"seconds": 0.0, "sample_rate": 0, "channels": 0,
            "codec": "", "bitrate": 0}
    if not ffmpeg or not os.path.isfile(path):
        return info
    try:
        run = subprocess.run([ffmpeg, "-hide_banner", "-nostdin", "-i", path],
                             capture_output=True, text=True, timeout=60)
    except Exception:
        return info
    text = (run.stderr or "") + (run.stdout or "")
    found = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", text)
    if found:
        info["seconds"] = (int(found.group(1)) * 3600 + int(found.group(2)) * 60
                           + float(found.group(3)))
    found = re.search(r"Audio:\s*([A-Za-z0-9_]+)(.*)", text)
    if found:
        info["codec"] = found.group(1)
        tail = found.group(2)
        rate = re.search(r"(\d+)\s*Hz", tail)
        if rate:
            info["sample_rate"] = int(rate.group(1))
        if re.search(r"\bstereo\b", tail):
            info["channels"] = 2
        elif re.search(r"\bmono\b", tail):
            info["channels"] = 1
        else:
            count = re.search(r"\b(\d+)\s*channels?\b", tail)
            if count:
                info["channels"] = int(count.group(1))
        kbps = re.search(r"(\d+)\s*kb/s", tail)
        if kbps:
            info["bitrate"] = int(kbps.group(1))
    return info


def audio_filter_chain(settings, span=0.0):
    """The -af filters for one file, in a safe order. Empty when nothing changes."""
    parts = []
    speed = float(settings.get("speed", 1.0) or 1.0)
    if speed <= 0:
        speed = 1.0
    if abs(speed - 1.0) > 1e-3:
        parts.extend(atempo_chain(speed))
    bass = float(settings.get("bass", 0.0) or 0.0)
    treble = float(settings.get("treble", 0.0) or 0.0)
    if abs(bass) > 0.05:
        parts.append(f"bass=g={bass:.1f}")
    if abs(treble) > 0.05:
        parts.append(f"treble=g={treble:.1f}")
    if settings.get("normalize"):
        # -16 LUFS is the usual level for web sound.
        parts.append("loudnorm=I=-16:TP=-1.5:LRA=11")
        if not int(settings.get("rate", 0) or 0):
            parts.append("aresample=48000")
    volume = float(settings.get("volume", 100.0) or 100.0)
    if abs(volume - 100.0) > 0.5:
        parts.append(f"volume={volume / 100.0:.3f}")
    if settings.get("cut_silence"):
        parts.append("silenceremove=start_periods=1:start_duration=0.1:"
                     "start_threshold=-50dB:stop_periods=-1:stop_duration=0.1:"
                     "stop_threshold=-50dB")
    fade_in = max(0.0, float(settings.get("fade_in", 0.0) or 0.0))
    if fade_in > 0:
        parts.append(f"afade=t=in:st=0:d={fade_in:.2f}")
    fade_out = max(0.0, float(settings.get("fade_out", 0.0) or 0.0))
    if fade_out > 0:
        if span > 0.05:
            at = max(0.0, span - fade_out)
            parts.append(f"afade=t=out:st={at:.2f}:d={fade_out:.2f}")
        else:
            # The length is not known: play backwards, fade in, play forwards.
            parts.append(f"areverse,afade=t=in:st=0:d={fade_out:.2f},areverse")
    if settings.get("reverse"):
        parts.append("areverse")
    return parts


def build_audio_command(ffmpeg, src, out_path, settings, length=0.0):
    """The ffmpeg command line that changes one sound file."""
    start = max(0.0, float(settings.get("start", 0.0) or 0.0))
    end = max(0.0, float(settings.get("end", 0.0) or 0.0))
    speed = float(settings.get("speed", 1.0) or 1.0)
    if speed <= 0:
        speed = 1.0

    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-nostdin"]
    if start > 0:
        cmd += ["-ss", f"{start:.3f}"]
    keep = (end - start) if end > start else 0.0
    if keep > 0:
        cmd += ["-t", f"{keep:.3f}"]
    cmd += ["-i", src, "-vn", "-sn", "-dn"]

    span = (keep or float(length or 0.0)) / speed
    parts = audio_filter_chain(settings, span)
    if parts:
        cmd += ["-af", ",".join(parts)]

    kind = settings.get("kind", "mp3")
    bitrate = int(settings.get("bitrate", 192) or 192)
    vbr = int(settings.get("vbr", -1))
    depth = int(settings.get("depth", 16) or 16)
    if kind == "mp3":
        cmd += ["-c:a", "libmp3lame"]
        if vbr >= 0:
            cmd += ["-q:a", str(min(9, max(0, vbr)))]
        else:
            cmd += ["-b:a", f"{bitrate}k"]
    elif kind == "wav":
        cmd += ["-c:a", f"pcm_s{depth}le"]
    elif kind == "aiff":
        cmd += ["-c:a", f"pcm_s{depth}be"]
    elif kind == "flac":
        cmd += ["-c:a", "flac", "-sample_fmt", "s16" if depth <= 16 else "s32"]
        if vbr >= 0:
            cmd += ["-compression_level", str(min(12, max(0, 12 - vbr)))]
    elif kind == "ogg":
        cmd += ["-c:a", "libvorbis"]
        if vbr >= 0:
            cmd += ["-q:a", str(min(10, max(0, 10 - vbr)))]
        else:
            cmd += ["-b:a", f"{bitrate}k"]
    elif kind == "opus":
        cmd += ["-c:a", "libopus", "-b:a", f"{bitrate}k", "-vbr", "on"]
    elif kind == "m4a":
        cmd += ["-c:a", "aac", "-b:a", f"{bitrate}k"]
    elif kind == "alac":
        cmd += ["-c:a", "alac"]
    elif kind == "wma":
        cmd += ["-c:a", "wmav2", "-b:a", f"{bitrate}k"]
    elif kind == "ac3":
        cmd += ["-c:a", "ac3", "-b:a", f"{bitrate}k"]
    else:
        cmd += ["-c:a", kind]

    rate = int(settings.get("rate", 0) or 0)
    if rate > 0:
        cmd += ["-ar", str(rate)]
    channels = int(settings.get("channels", 0) or 0)
    if channels > 0:
        cmd += ["-ac", str(channels)]
    for tag in ("title", "artist", "album"):
        value = str(settings.get(tag, "") or "").strip()
        if value:
            cmd += ["-metadata", f"{tag}={value}"]
    cmd += [out_path]
    return cmd


def convert_audio_file(ffmpeg, src, out_dir, settings, suffix="_converted"):
    """Convert one sound file to another type. Returns the path of the new file."""
    if not ffmpeg:
        raise RuntimeError("The ffmpeg program is missing. Run: pip install imageio-ffmpeg")
    if not os.path.isfile(src):
        raise RuntimeError("The file does not exist.")
    os.makedirs(out_dir, exist_ok=True)
    ext = settings.get("ext") or "." + str(settings.get("kind", "mp3"))
    stem = os.path.splitext(os.path.basename(src))[0]
    out = os.path.join(out_dir, f"{stem}{suffix}{ext}")
    n = 1
    while os.path.exists(out):
        out = os.path.join(out_dir, f"{stem}{suffix}_{n}{ext}")
        n += 1

    length = 0.0
    needs_length = (float(settings.get("fade_out", 0.0) or 0.0) > 0
                    and not float(settings.get("end", 0.0) or 0.0))
    if needs_length:
        length = probe_audio_file(ffmpeg, src).get("seconds", 0.0)

    cmd = build_audio_command(ffmpeg, src, out, settings, length)
    try:
        run = subprocess.run(cmd, capture_output=True, text=True, timeout=7200)
    except Exception as exc:
        raise RuntimeError(str(exc))
    if run.returncode != 0 or not os.path.exists(out) or os.path.getsize(out) == 0:
        if os.path.exists(out):
            try:
                os.remove(out)
            except OSError:
                pass
        lines = (run.stderr or run.stdout or "").strip().splitlines()
        raise RuntimeError(lines[-1] if lines else "ffmpeg stopped with an error")
    return out


class AudioDropList(QListWidget):
    """The sound list of the audio converter. It takes dropped files and folders."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.drop_handler = None
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DropOnly)

    @staticmethod
    def _local_paths(event):
        """Every file and folder in the drop, as full paths."""
        data = event.mimeData()
        if not data.hasUrls():
            return []
        return [url.toLocalFile() for url in data.urls() if url.toLocalFile()]

    def dragEnterEvent(self, event):
        if self._local_paths(event):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if self._local_paths(event):
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event):
        paths = self._local_paths(event)
        if not paths:
            super().dropEvent(event)
            return
        event.acceptProposedAction()
        if self.drop_handler:
            self.drop_handler(paths)


class AudioConverterDialog(QDialog):
    """Convert one or many sound files to another sound file type."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Audio Converter — any type to any type")
        self.setMinimumSize(720, 560)
        self.resize(740, 730)
        self.ffmpeg = find_ffmpeg()
        self.files = []
        self.out_dir = ""
        self._probe = {}
        self._stop = False
        self._running = False

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Source sound files (one or many; video files work too).\n"
                               "You can also drag files and folders onto the list."))

        self.file_list = AudioDropList(self)
        self.file_list.drop_handler = self._drop_paths
        self.file_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.file_list.setMinimumHeight(96)
        self.file_list.setMaximumHeight(120)
        self.file_list.currentRowChanged.connect(self._sync_source_info)
        layout.addWidget(self.file_list)

        file_row = QHBoxLayout()
        b_files = QPushButton("Add Files...")
        b_files.clicked.connect(self._add_files)
        b_folder = QPushButton("Add Folder...")
        b_folder.clicked.connect(self._add_folder)
        b_remove = QPushButton("Remove")
        b_remove.clicked.connect(self._remove_selected)
        b_clear = QPushButton("Clear List")
        b_clear.clicked.connect(self._clear_files)
        for b in (b_files, b_folder, b_remove, b_clear):
            file_row.addWidget(b)
        file_row.addStretch()
        layout.addLayout(file_row)

        self.lbl_source = QLabel("Choose a file to see its details.")
        self.lbl_source.setStyleSheet("color: #a1a1aa;")
        self.lbl_source.setWordWrap(True)
        layout.addWidget(self.lbl_source)

        # The choices sit in a scroll area so the window fits a small screen.
        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)

        save_group = QGroupBox("Save as")
        save_form = QFormLayout(save_group)
        self.combo_format = QComboBox()
        for label, ext, kind in AUDIO_CONVERT_FORMATS:
            self.combo_format.addItem(f"{label}  ({ext})", (ext, kind))
        self.combo_format.currentIndexChanged.connect(self._sync_format)
        save_form.addRow("File type:", self.combo_format)

        self.combo_bitrate = QComboBox()
        for kbps in (48, 64, 96, 128, 160, 192, 224, 256, 320):
            self.combo_bitrate.addItem(f"{kbps} kb/s", kbps)
        for i in range(self.combo_bitrate.count()):
            if self.combo_bitrate.itemData(i) == 192:
                self.combo_bitrate.setCurrentIndex(i)
                break
        save_form.addRow("Bitrate:", self.combo_bitrate)

        self.chk_vbr = QCheckBox("Variable bitrate")
        self.chk_vbr.setToolTip("Smaller or better file at the same quality")
        self.spin_vbr = QSpinBox()
        self.spin_vbr.setRange(0, 9)
        self.spin_vbr.setValue(2)
        self.spin_vbr.setToolTip("0 is the best quality and the largest file")
        self.chk_vbr.toggled.connect(self._sync_format)
        vbr_row = QHBoxLayout()
        vbr_row.addWidget(self.chk_vbr)
        vbr_row.addWidget(self.spin_vbr)
        vbr_row.addStretch()
        save_form.addRow("Quality:", vbr_row)

        self.combo_depth = QComboBox()
        for bits in (16, 24, 32):
            self.combo_depth.addItem(f"{bits} bit", bits)
        save_form.addRow("Bit depth:", self.combo_depth)

        self.combo_rate = QComboBox()
        for text, value in (("Keep the rate", 0), ("8000 Hz", 8000),
                            ("16000 Hz", 16000), ("22050 Hz", 22050),
                            ("32000 Hz", 32000), ("44100 Hz", 44100),
                            ("48000 Hz", 48000), ("96000 Hz", 96000)):
            self.combo_rate.addItem(text, value)
        save_form.addRow("Sample rate:", self.combo_rate)

        self.combo_channels = QComboBox()
        for text, value in (("Keep the channels", 0), ("Mono", 1), ("Stereo", 2)):
            self.combo_channels.addItem(text, value)
        save_form.addRow("Channels:", self.combo_channels)
        body_layout.addWidget(save_group)

        sound_group = QGroupBox("Change the sound")
        sound_form = QFormLayout(sound_group)

        trim_row = QHBoxLayout()
        self.time_start = QTimeEdit()
        self.time_start.setDisplayFormat("HH:mm:ss")
        self.time_start.setTime(QTime(0, 0, 0))
        self.time_start.setFixedWidth(96)
        self.time_end = QTimeEdit()
        self.time_end.setDisplayFormat("HH:mm:ss")
        self.time_end.setTime(QTime(0, 0, 0))
        self.time_end.setFixedWidth(96)
        b_whole = QPushButton("Whole file")
        b_whole.setMinimumWidth(88)
        b_whole.setToolTip("Keep the file from start to end")
        b_whole.clicked.connect(self._use_whole_file)
        trim_row.addWidget(QLabel("Start"))
        trim_row.addWidget(self.time_start)
        trim_row.addWidget(QLabel("End"))
        trim_row.addWidget(self.time_end)
        trim_row.addStretch()
        trim_row.addWidget(b_whole)
        sound_form.addRow("Keep part:", trim_row)

        self.lbl_trim = QLabel("00:00:00 to 00:00:00 keeps the whole file")
        self.lbl_trim.setStyleSheet("color: #a1a1aa;")
        sound_form.addRow("", self.lbl_trim)
        self.time_start.timeChanged.connect(self._sync_trim_label)
        self.time_end.timeChanged.connect(self._sync_trim_label)

        speed_row = QHBoxLayout()
        self.spin_speed = QDoubleSpinBox()
        self.spin_speed.setRange(0.25, 4.0)
        self.spin_speed.setSingleStep(0.05)
        self.spin_speed.setDecimals(2)
        self.spin_speed.setValue(1.0)
        self.spin_speed.setSuffix(" x")
        self.spin_volume = QSpinBox()
        self.spin_volume.setRange(0, 400)
        self.spin_volume.setValue(100)
        self.spin_volume.setSuffix(" %")
        speed_row.addWidget(QLabel("Speed"))
        speed_row.addWidget(self.spin_speed)
        speed_row.addWidget(QLabel("Volume"))
        speed_row.addWidget(self.spin_volume)
        speed_row.addStretch()
        sound_form.addRow("Speed and level:", speed_row)

        shape_row = QHBoxLayout()
        self.spin_fade_in = QDoubleSpinBox()
        self.spin_fade_in.setRange(0.0, 60.0)
        self.spin_fade_in.setDecimals(1)
        self.spin_fade_in.setSuffix(" s")
        self.spin_fade_out = QDoubleSpinBox()
        self.spin_fade_out.setRange(0.0, 60.0)
        self.spin_fade_out.setDecimals(1)
        self.spin_fade_out.setSuffix(" s")
        shape_row.addWidget(QLabel("Fade in"))
        shape_row.addWidget(self.spin_fade_in)
        shape_row.addWidget(QLabel("Fade out"))
        shape_row.addWidget(self.spin_fade_out)
        shape_row.addStretch()
        sound_form.addRow("Fades:", shape_row)

        tone_row = QHBoxLayout()
        self.spin_bass = QDoubleSpinBox()
        self.spin_bass.setRange(-20.0, 20.0)
        self.spin_bass.setSingleStep(0.5)
        self.spin_bass.setDecimals(1)
        self.spin_bass.setSuffix(" dB")
        self.spin_treble = QDoubleSpinBox()
        self.spin_treble.setRange(-20.0, 20.0)
        self.spin_treble.setSingleStep(0.5)
        self.spin_treble.setDecimals(1)
        self.spin_treble.setSuffix(" dB")
        tone_row.addWidget(QLabel("Bass"))
        tone_row.addWidget(self.spin_bass)
        tone_row.addWidget(QLabel("Treble"))
        tone_row.addWidget(self.spin_treble)
        tone_row.addStretch()
        sound_form.addRow("Tone:", tone_row)

        self.chk_normalize = QCheckBox("Even level (loudness)")
        self.chk_normalize.setToolTip("Makes quiet files louder and loud files softer "
                                      "(-16 LUFS, the usual level for the web)")
        self.chk_silence = QCheckBox("Cut the silence at both ends")
        self.chk_reverse = QCheckBox("Play backwards")
        self.chk_speed_length = QCheckBox("Speed changes the length")
        self.chk_speed_length.setChecked(True)
        self.chk_speed_length.setEnabled(False)
        self.chk_speed_length.setToolTip("Speed keeps the pitch and changes the length")
        chk_grid = QGridLayout()
        chk_grid.addWidget(self.chk_normalize, 0, 0)
        chk_grid.addWidget(self.chk_silence, 0, 1)
        chk_grid.addWidget(self.chk_reverse, 1, 0)
        chk_grid.addWidget(self.chk_speed_length, 1, 1)
        sound_form.addRow(chk_grid)
        body_layout.addWidget(sound_group)

        tag_group = QGroupBox("Tags (optional)")
        tag_form = QFormLayout(tag_group)
        self.edit_title = QLineEdit()
        self.edit_title.setPlaceholderText("Song name")
        self.edit_artist = QLineEdit()
        self.edit_artist.setPlaceholderText("Who made it")
        self.edit_album = QLineEdit()
        self.edit_album.setPlaceholderText("Album name")
        tag_form.addRow("Title:", self.edit_title)
        tag_form.addRow("Artist:", self.edit_artist)
        tag_form.addRow("Album:", self.edit_album)
        body_layout.addWidget(tag_group)

        out_row = QHBoxLayout()
        self.edit_dir = QLineEdit()
        self.edit_dir.setPlaceholderText("Choose an output folder")
        b_browse = QPushButton("Browse...")
        b_browse.clicked.connect(self._browse_dir)
        out_row.addWidget(QLabel("Output folder:"))
        out_row.addWidget(self.edit_dir, stretch=1)
        out_row.addWidget(b_browse)
        body_layout.addLayout(out_row)

        name_row = QHBoxLayout()
        self.edit_suffix = QLineEdit("_converted")
        self.edit_suffix.setToolTip("Added to the end of the new file name")
        name_row.addWidget(QLabel("Name suffix:"))
        name_row.addWidget(self.edit_suffix, stretch=1)
        name_row.addStretch()
        body_layout.addLayout(name_row)
        body_layout.addStretch()

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMinimumHeight(400)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setWidget(body)
        layout.addWidget(scroll, stretch=1)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        layout.addWidget(self.progress)
        self.status = QLabel("")
        self.status.setStyleSheet("color: #a1a1aa;")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        buttons = QHBoxLayout()
        self.btn_folder = QPushButton("Open Output Folder")
        self.btn_folder.clicked.connect(self._open_folder)
        b_close = QPushButton("Close")
        b_close.clicked.connect(self.reject)
        self.btn_go = QPushButton("Convert All")
        self.btn_go.setObjectName("primary")
        self.btn_go.clicked.connect(self._start)
        buttons.addWidget(self.btn_folder)
        buttons.addStretch()
        buttons.addWidget(b_close)
        buttons.addWidget(self.btn_go)
        layout.addLayout(buttons)

        self._sync_format()
        self._sync_trim_label()
        if not self.ffmpeg:
            self.status.setText(
                "Sound conversion needs the ffmpeg program. Install it with: "
                "pip install imageio-ffmpeg")
            self.status.setStyleSheet("color: #f59e0b;")
            self.btn_go.setEnabled(False)

    # ---- the list of files -------------------------------------------------
    def _add_paths(self, paths):
        for path in paths:
            path = os.path.abspath(path)
            if path not in self.files and os.path.isfile(path):
                self.files.append(path)
                self.file_list.addItem(os.path.basename(path))
        if not self.files:
            return
        if not self.edit_dir.text().strip():
            self.edit_dir.setText(os.path.join(os.path.dirname(self.files[0]),
                                               "converted"))
        if self.file_list.currentRow() < 0:
            self.file_list.setCurrentRow(0)

    def _add_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Select sound files", "",
                                                AUDIO_INPUT_FILTER)
        self._add_paths(paths)

    def _add_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Select a folder of sound files")
        if not folder:
            return
        try:
            names = sorted(os.listdir(folder))
        except OSError as exc:
            QMessageBox.warning(self, "Audio Converter", f"Cannot read the folder:\n{exc}")
            return
        paths = [os.path.join(folder, name) for name in names
                 if os.path.splitext(name)[1].lower() in AUDIO_INPUT_EXTS]
        self._add_paths(paths)
        if paths:
            self.edit_dir.setText(os.path.join(folder, "converted"))
        else:
            self.status.setText("That folder has no sound files.")

    def _drop_paths(self, paths):
        """Add the files and folders that arrived by drag and drop."""
        before = len(self.files)
        found = []
        for path in paths:
            if os.path.isdir(path):
                try:
                    names = sorted(os.listdir(path))
                except OSError:
                    continue
                found += [os.path.join(path, name) for name in names
                          if os.path.splitext(name)[1].lower() in AUDIO_INPUT_EXTS]
            elif os.path.isfile(path):
                found.append(path)
        self._add_paths(found)
        added = self.files[before:]
        if not added:
            self.status.setStyleSheet("color: #a1a1aa;")
            self.status.setText("Nothing new was dropped. The list already has those files.")
            return

        no_sound = 0
        if self.ffmpeg:
            for path in added:
                if self._mark_if_no_sound(path):
                    no_sound += 1
        self.status.setStyleSheet("color: #a1a1aa;")
        text = f"Added {len(added)} file(s) from the drop."
        if no_sound:
            text += f" {no_sound} of them has no sound and is marked."
        if not self.ffmpeg:
            text += (" Sound conversion needs ffmpeg. Install it with: "
                     "pip install imageio-ffmpeg")
        self.status.setText(text)

    def _mark_if_no_sound(self, path):
        """Put a clear amber mark on a file with no sound. True when it has none."""
        info = self._probe.get(path)
        if info is None:
            info = probe_audio_file(self.ffmpeg, path)
            self._probe[path] = info
        if info.get("codec"):
            return False
        row = self.files.index(path) if path in self.files else -1
        item = self.file_list.item(row) if row >= 0 else None
        if item is None:
            return False
        item.setText("\u26a0 no sound  -  " + os.path.basename(path))
        item.setForeground(QBrush(QColor("#f59e0b")))
        item.setToolTip("This file has no sound track that the converter can read. "
                        "Choose a sound file or a video file with sound.")
        return True

    def _remove_selected(self):
        rows = sorted({self.file_list.row(item) for item in self.file_list.selectedItems()},
                      reverse=True)
        for row in rows:
            if 0 <= row < len(self.files):
                self.files.pop(row)
                self.file_list.takeItem(row)
        self._sync_source_info()

    def _clear_files(self):
        self.files = []
        self.file_list.clear()
        self.progress.setValue(0)
        self.status.setText("")
        self.lbl_source.setText("Choose a file to see its details.")

    def _sync_source_info(self, *args):
        """Say what the chosen file holds."""
        row = self.file_list.currentRow()
        if not (0 <= row < len(self.files)):
            return
        path = self.files[row]
        if path not in self._probe:
            self._probe[path] = probe_audio_file(self.ffmpeg, path)
        info = self._probe[path]
        bits = [os.path.basename(path)]
        if info.get("seconds"):
            bits.append(VideoConverterDialog._clock(info["seconds"]))
        if info.get("codec"):
            bits.append(info["codec"].upper())
        if info.get("sample_rate"):
            bits.append(f"{info['sample_rate']} Hz")
        if info.get("channels") == 1:
            bits.append("mono")
        elif info.get("channels", 0) >= 2:
            bits.append("stereo" if info["channels"] == 2 else f"{info['channels']} channels")
        if info.get("bitrate"):
            bits.append(f"{info['bitrate']} kb/s")
        if not info.get("codec"):
            bits.append("no sound found")
        self.lbl_source.setText("  |  ".join(bits))

    def _browse_dir(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose the output folder")
        if folder:
            self.edit_dir.setText(folder)

    def _open_folder(self):
        folder = self.edit_dir.text().strip() or self.out_dir
        if not folder or not os.path.isdir(folder):
            QMessageBox.information(self, "Audio Converter", "The output folder is not there yet.")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    # ---- settings ----------------------------------------------------------
    def _kind(self):
        return (self.combo_format.currentData() or (".mp3", "mp3"))[1]

    def _sync_format(self, *args):
        """Show only the choices that matter for the chosen file type."""
        kind = self._kind()
        lossy = kind in AUDIO_LOSSY_KINDS
        self.combo_bitrate.setEnabled(lossy and not (kind in AUDIO_VBR_KINDS
                                                     and self.chk_vbr.isChecked()))
        self.chk_vbr.setEnabled(kind in AUDIO_VBR_KINDS)
        self.spin_vbr.setEnabled(kind in AUDIO_VBR_KINDS and self.chk_vbr.isChecked())
        self.combo_depth.setEnabled(kind in AUDIO_DEPTH_KINDS)

    def _use_whole_file(self):
        self.time_start.setTime(QTime(0, 0, 0))
        self.time_end.setTime(QTime(0, 0, 0))
        self._sync_trim_label()

    @staticmethod
    def _time_seconds(edit):
        handle = edit.time()
        return (handle.hour() * 3600 + handle.minute() * 60 + handle.second()
                + handle.msec() / 1000.0)

    def _sync_trim_label(self):
        start = self._time_seconds(self.time_start)
        end = self._time_seconds(self.time_end)
        if end <= 0 or end <= start:
            self.lbl_trim.setText(f"From {self._clock(start)} to the end of the file")
        else:
            self.lbl_trim.setText(
                f"From {self._clock(start)} to {self._clock(end)} "
                f"({self._clock(end - start)} long)")

    @staticmethod
    def _clock(seconds):
        seconds = max(0.0, float(seconds))
        hours = int(seconds // 3600)
        return (f"{hours:02d}:{int(seconds % 3600 // 60):02d}:"
                f"{int(seconds % 60):02d}")

    def settings(self):
        ext, kind = self.combo_format.currentData() or (".mp3", "mp3")
        vbr = -1
        if kind in AUDIO_VBR_KINDS and self.chk_vbr.isChecked():
            vbr = int(self.spin_vbr.value())
        depth = int(self.combo_depth.currentData() or 16)
        if kind == "flac" and depth == 24:
            depth = 32          # FLAC keeps 24 bit sound in a 32 bit sample
        return {
            "ext": ext, "kind": kind,
            "bitrate": int(self.combo_bitrate.currentData() or 192),
            "vbr": vbr, "depth": depth,
            "rate": int(self.combo_rate.currentData() or 0),
            "channels": int(self.combo_channels.currentData() or 0),
            "start": self._time_seconds(self.time_start),
            "end": self._time_seconds(self.time_end),
            "speed": float(self.spin_speed.value()),
            "volume": float(self.spin_volume.value()),
            "fade_in": float(self.spin_fade_in.value()),
            "fade_out": float(self.spin_fade_out.value()),
            "bass": float(self.spin_bass.value()),
            "treble": float(self.spin_treble.value()),
            "normalize": bool(self.chk_normalize.isChecked()),
            "cut_silence": bool(self.chk_silence.isChecked()),
            "reverse": bool(self.chk_reverse.isChecked()),
            "title": self.edit_title.text().strip(),
            "artist": self.edit_artist.text().strip(),
            "album": self.edit_album.text().strip(),
        }

    # ---- the work ----------------------------------------------------------
    def _start(self):
        if self._running:
            self._stop = True
            self.btn_go.setText("Stopping...")
            return
        if not self.files:
            QMessageBox.information(self, "Audio Converter", "Add at least one sound file first.")
            return
        if not self.ffmpeg:
            QMessageBox.critical(self, "Audio Converter",
                                 "This needs the ffmpeg program.\n\n"
                                 "Run: pip install imageio-ffmpeg")
            return
        out_dir = self.edit_dir.text().strip()
        if not out_dir:
            QMessageBox.information(self, "Audio Converter", "Choose an output folder.")
            return
        try:
            os.makedirs(out_dir, exist_ok=True)
        except Exception as exc:
            QMessageBox.critical(self, "Audio Converter",
                                 f"Cannot create the folder:\n{exc}")
            return

        self.out_dir = out_dir
        settings = self.settings()
        suffix = self.edit_suffix.text().strip()
        total = len(self.files)
        self._stop = False
        self._running = True
        self.btn_go.setText("Stop")
        self.progress.setValue(0)
        ok = 0
        errors = []
        for i, path in enumerate(self.files):
            if self._stop:
                break
            self.status.setStyleSheet("color: #a1a1aa;")
            self.status.setText(f"Converting {i + 1} of {total}: {os.path.basename(path)}")
            QApplication.processEvents()
            try:
                convert_audio_file(self.ffmpeg, path, out_dir, settings, suffix)
                ok += 1
            except Exception as exc:
                errors.append(f"{os.path.basename(path)}: {exc}")
            self.progress.setValue(int(round(100.0 * (i + 1) / max(1, total))))
            QApplication.processEvents()

        self._running = False
        self.btn_go.setText("Convert All")
        if self._stop:
            self.status.setText(f"Stopped after {ok} of {total} file(s).")
            return
        self.status.setText(f"Done: {ok} file(s) saved to {out_dir}")
        if errors:
            QMessageBox.warning(self, "Audio Converter",
                                f"Saved {ok} file(s).\n\nErrors:\n"
                                + "\n".join(errors[:8]))
        elif ok:
            QMessageBox.information(self, "Audio Converter",
                                    f"Saved {ok} file(s) to:\n{out_dir}")


class VideoConverterDialog(QDialog):
    """Change the look, the size, the speed and the file type of a video."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Video Style Converter")
        self.setMinimumWidth(660)
        self.source = ""
        self.length = 0.0
        self.ffmpeg = find_ffmpeg()
        self._cancel = False
        self._running = False

        layout = QVBoxLayout(self)
        src_row = QHBoxLayout()
        self.edit_src = QLineEdit()
        self.edit_src.setPlaceholderText("Choose a video file")
        b_src = QPushButton("Choose Video...")
        b_src.clicked.connect(self._choose_source)
        src_row.addWidget(self.edit_src, stretch=1)
        src_row.addWidget(b_src)
        layout.addLayout(src_row)

        self.lbl_info = QLabel("No video chosen yet.")
        self.lbl_info.setStyleSheet("color: #a1a1aa;")
        layout.addWidget(self.lbl_info)

        form = QFormLayout()
        self.combo_type = QComboBox()
        for label, key in ANIMATION_EXPORT_TYPES:
            self.combo_type.addItem(label, key)
        for i in range(self.combo_type.count()):
            if self.combo_type.itemData(i) == "mp4":
                self.combo_type.setCurrentIndex(i)
                break
        self.combo_type.currentIndexChanged.connect(self._sync_type)
        form.addRow("Save as:", self.combo_type)

        self.combo_style = QComboBox()
        for label, key in VIDEO_STYLES:
            self.combo_style.addItem(label, key)
        form.addRow("Style:", self.combo_style)

        self.combo_turn = QComboBox()
        for label, key in (("No turn", 0), ("Turn 90° to the right", 90),
                           ("Turn 180°", 180), ("Turn 90° to the left", 270)):
            self.combo_turn.addItem(label, key)
        form.addRow("Turn:", self.combo_turn)

        self.chk_mirror = QCheckBox("Mirror (swap left and right)")
        form.addRow("", self.chk_mirror)

        size_row = QHBoxLayout()
        self.chk_keep_size = QCheckBox("Keep the size")
        self.chk_keep_size.setChecked(True)
        self.spin_w = QSpinBox()
        self.spin_w.setRange(16, 7680)
        self.spin_w.setValue(1920)
        self.spin_h = QSpinBox()
        self.spin_h.setRange(16, 4320)
        self.spin_h.setValue(1080)
        self.spin_w.setEnabled(False)
        self.spin_h.setEnabled(False)
        self.chk_keep_size.toggled.connect(self._sync_size)
        size_row.addWidget(self.chk_keep_size)
        size_row.addWidget(QLabel("W"))
        size_row.addWidget(self.spin_w)
        size_row.addWidget(QLabel("H"))
        size_row.addWidget(self.spin_h)
        form.addRow("Size:", size_row)

        time_row = QHBoxLayout()
        self.spin_fps = QDoubleSpinBox()
        self.spin_fps.setRange(1.0, 60.0)
        self.spin_fps.setDecimals(2)
        self.spin_fps.setValue(30.0)
        self.spin_speed = QDoubleSpinBox()
        self.spin_speed.setRange(0.25, 4.0)
        self.spin_speed.setSingleStep(0.25)
        self.spin_speed.setDecimals(2)
        self.spin_speed.setValue(1.0)
        self.spin_speed.setSuffix(" x")
        time_row.addWidget(QLabel("Frames a second"))
        time_row.addWidget(self.spin_fps)
        time_row.addWidget(QLabel("Speed"))
        time_row.addWidget(self.spin_speed)
        form.addRow("Time:", time_row)

        trim_row = QHBoxLayout()
        self.time_start = QTimeEdit()
        self.time_start.setDisplayFormat("HH:mm:ss")
        self.time_start.setTime(QTime(0, 0, 0))
        self.time_end = QTimeEdit()
        self.time_end.setDisplayFormat("HH:mm:ss")
        self.time_end.setTime(QTime(0, 0, 0))
        self.btn_whole = QPushButton("Whole video")
        self.btn_whole.setToolTip("Use the video from start to end")
        self.btn_whole.clicked.connect(self._use_whole_video)
        trim_row.addWidget(QLabel("Start"))
        trim_row.addWidget(self.time_start)
        trim_row.addWidget(QLabel("End"))
        trim_row.addWidget(self.time_end)
        trim_row.addWidget(self.btn_whole)
        form.addRow("Keep part:", trim_row)

        self.lbl_trim = QLabel("00:00:00 to 00:00:00 keeps the whole video")
        self.lbl_trim.setStyleSheet("color: #a1a1aa;")
        form.addRow("", self.lbl_trim)
        self.time_start.timeChanged.connect(self._sync_trim_label)
        self.time_end.timeChanged.connect(self._sync_trim_label)

        extra_row = QHBoxLayout()
        self.chk_loop = QCheckBox("Repeat for ever")
        self.spin_quality = QSpinBox()
        self.spin_quality.setRange(1, 100)
        self.spin_quality.setValue(88)
        extra_row.addWidget(self.chk_loop)
        extra_row.addWidget(QLabel("Quality for GIF / WebP"))
        extra_row.addWidget(self.spin_quality)
        form.addRow("Extra:", extra_row)

        sound_row = QHBoxLayout()
        self.combo_sound = QComboBox()
        for label, key in (("Keep the sound", "keep"), ("No sound", "mute")):
            self.combo_sound.addItem(label, key)
        self.combo_sound.currentIndexChanged.connect(self._sync_audio)
        self.chk_volume = QCheckBox("Set the volume")
        self.chk_volume.toggled.connect(self._sync_audio)
        self.spin_volume = QSpinBox()
        self.spin_volume.setRange(0, 200)
        self.spin_volume.setValue(100)
        self.spin_volume.setSuffix(" %")
        sound_row.addWidget(self.combo_sound)
        sound_row.addWidget(self.chk_volume)
        sound_row.addWidget(self.spin_volume)
        form.addRow("Sound:", sound_row)

        shape_row = QHBoxLayout()
        self.spin_fade_in = QDoubleSpinBox()
        self.spin_fade_in.setRange(0.0, 60.0)
        self.spin_fade_in.setDecimals(1)
        self.spin_fade_in.setSuffix(" s")
        self.spin_fade_out = QDoubleSpinBox()
        self.spin_fade_out.setRange(0.0, 60.0)
        self.spin_fade_out.setDecimals(1)
        self.spin_fade_out.setSuffix(" s")
        self.combo_channels = QComboBox()
        for label, key in (("Keep the channels", 0), ("Mono", 1), ("Stereo", 2)):
            self.combo_channels.addItem(label, key)
        self.chk_sound_speed = QCheckBox("Sound speeds up with the picture")
        self.chk_sound_speed.setChecked(True)
        shape_row.addWidget(QLabel("Fade in"))
        shape_row.addWidget(self.spin_fade_in)
        shape_row.addWidget(QLabel("Fade out"))
        shape_row.addWidget(self.spin_fade_out)
        shape_row.addWidget(self.combo_channels)
        form.addRow("Sound shape:", shape_row)
        form.addRow("", self.chk_sound_speed)

        self.lbl_audio = QLabel("")
        self.lbl_audio.setStyleSheet("color: #f59e0b;")
        self.lbl_audio.setWordWrap(True)
        form.addRow("", self.lbl_audio)
        layout.addLayout(form)

        layout.addWidget(QLabel("Save the new file as:"))
        out_row = QHBoxLayout()
        self.edit_out = QLineEdit()
        self.edit_out.setPlaceholderText("Where the new video goes")
        b_out = QPushButton("Browse...")
        b_out.clicked.connect(self._browse_output)
        out_row.addWidget(self.edit_out, stretch=1)
        out_row.addWidget(b_out)
        layout.addLayout(out_row)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        layout.addWidget(self.progress)
        self.status = QLabel("")
        self.status.setStyleSheet("color: #a1a1aa;")
        layout.addWidget(self.status)

        buttons = QHBoxLayout()
        b_close = QPushButton("Close")
        b_close.clicked.connect(self.reject)
        self.btn_go = QPushButton("Convert")
        self.btn_go.setObjectName("primary")
        self.btn_go.clicked.connect(self._start)
        buttons.addStretch()
        buttons.addWidget(b_close)
        buttons.addWidget(self.btn_go)
        layout.addLayout(buttons)
        self._sync_extra()
        self._sync_trim_label()

    def _sync_size(self, keeping):
        self.spin_w.setEnabled(not keeping)
        self.spin_h.setEnabled(not keeping)

    def _sync_extra(self):
        still = self.combo_type.currentData() in ("gif", "webp")
        self.chk_loop.setEnabled(still)
        self.spin_quality.setEnabled(still)
        self._sync_audio()

    def _sync_type(self):
        """Keep the file name in step with the chosen file type."""
        self._sync_extra()
        path = self.edit_out.text().strip()
        if not path:
            return
        stem, ext = os.path.splitext(path)
        kind = self.combo_type.currentData() or "mp4"
        if ext.lower() != "." + kind:
            self.edit_out.setText(stem + "." + kind)

    @staticmethod
    def _time_seconds(edit):
        """Seconds shown in one time box."""
        handle = edit.time()
        return (handle.hour() * 3600 + handle.minute() * 60 + handle.second()
                + handle.msec() / 1000.0)

    def _use_whole_video(self):
        self.time_start.setTime(QTime(0, 0, 0))
        self.time_end.setTime(QTime(0, 0, 0))
        self._sync_trim_label()

    def _sync_trim_label(self):
        """Say how much of the video will be kept."""
        start = self._time_seconds(self.time_start)
        end = self._time_seconds(self.time_end)
        if end <= 0 or end <= start:
            self.lbl_trim.setText(
                f"From {self._clock(start)} to the end of the video")
        else:
            self.lbl_trim.setText(
                f"From {self._clock(start)} to {self._clock(end)} "
                f"({self._clock(end - start)} long)")

    @staticmethod
    def _clock(seconds):
        seconds = max(0.0, float(seconds))
        return (f"{int(seconds // 3600):02d}:{int(seconds % 3600 // 60):02d}:"
                f"{int(seconds % 60):02d}")

    def _sync_audio(self):
        """Sound choices are only useful for a video file made with ffmpeg."""
        still = self.combo_type.currentData() in ("gif", "webp")
        sound = (not still) and bool(self.ffmpeg)
        keep = self.combo_sound.currentData() == "keep"
        for wid in (self.combo_sound, self.chk_volume, self.combo_channels,
                    self.spin_fade_in, self.spin_fade_out, self.chk_sound_speed):
            wid.setEnabled(sound)
        self.spin_volume.setEnabled(sound and keep and self.chk_volume.isChecked())
        self.spin_fade_in.setEnabled(sound and keep)
        self.spin_fade_out.setEnabled(sound and keep)
        self.chk_sound_speed.setEnabled(sound and keep)
        if not self.ffmpeg:
            self.lbl_audio.setText(
                "Sound needs the ffmpeg program. Without it the new file has no sound. "
                "Install it with: pip install imageio-ffmpeg")
        elif still:
            self.lbl_audio.setText("GIF and WebP files have no sound.")
        else:
            self.lbl_audio.setText("")
        self.lbl_audio.setVisible(bool(self.lbl_audio.text()))

    def _choose_source(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose a video", "", VIDEO_INPUT_FILTER)
        if not path:
            return
        self.set_source(path)

    def set_source(self, path):
        cap = cv2.VideoCapture(path)
        if not cap.isOpened():
            QMessageBox.critical(self, "Video Style Converter",
                                 "Could not open that video.")
            return
        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0) or 25.0
        count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        cap.release()
        self.source = path
        self.edit_src.setText(path)
        self.spin_fps.setValue(min(60.0, max(1.0, fps)))
        if w and h:
            self.spin_w.setValue(max(16, min(7680, w)))
            self.spin_h.setValue(max(16, min(4320, h)))
        length = count / fps if fps else 0.0
        self.length = length
        self.time_end.setTime(QTime(0, 0, 0))
        self._sync_trim_label()
        self.lbl_info.setText(
            f"{os.path.basename(path)}  —  {w} x {h}, {fps:.2f} frames a second, "
            f"{count} frames, {length:.1f} s")
        stem = os.path.splitext(os.path.basename(path))[0]
        kind = self.combo_type.currentData() or "mp4"
        self.edit_out.setText(os.path.join(os.path.dirname(path),
                                           f"{stem}_styled.{kind}"))

    def _browse_output(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save the new video as",
                                              self.edit_out.text() or "styled.mp4",
                                              "All Files (*)")
        if path:
            self.edit_out.setText(path)

    def _start(self):
        if self._running:
            self._cancel = True
            return
        if not self.source or not os.path.exists(self.source):
            QMessageBox.information(self, "Video Style Converter", "Choose a video first.")
            return
        out = self.edit_out.text().strip()
        if not out:
            QMessageBox.information(self, "Video Style Converter", "Choose where to save it.")
            return
        self._cancel = False
        self._running = True
        self.btn_go.setText("Stop")
        self.progress.setValue(0)
        try:
            self._convert(out)
        except Exception as exc:
            QMessageBox.critical(self, "Video Style Converter", f"Could not convert the video:\n{exc}")
        self._running = False
        self.btn_go.setText("Convert")

    def _convert(self, out):
        kind = self.combo_type.currentData() or "mp4"
        still = kind in ("gif", "webp")
        if not os.path.splitext(out)[1]:
            out += "." + kind
        style = self.combo_style.currentData()
        turn = int(self.combo_turn.currentData() or 0)
        mirror = self.chk_mirror.isChecked()
        keep_size = self.chk_keep_size.isChecked()
        out_fps = float(self.spin_fps.value())
        speed = max(0.05, float(self.spin_speed.value()))
        loop = self.chk_loop.isChecked()
        quality = int(self.spin_quality.value())

        cap = cv2.VideoCapture(self.source)
        if not cap.isOpened():
            QMessageBox.critical(self, "Video Style Converter", "Could not read that video.")
            return
        src_fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0) or out_fps
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        start_s = self._time_seconds(self.time_start)
        end_s = self._time_seconds(self.time_end)
        start = int(round(start_s * src_fps))
        end = total - 1 if end_s <= 0 or not total else min(total - 1, int(round(end_s * src_fps)))
        with_sound = (not still) and bool(self.ffmpeg) and self.combo_sound.currentData() == "keep"
        volume = (int(self.spin_volume.value()) if self.chk_volume.isChecked() else 100)
        fade_in = float(self.spin_fade_in.value()) if with_sound else 0.0
        fade_out = float(self.spin_fade_out.value()) if with_sound else 0.0
        channels = int(self.combo_channels.currentData() or 0) if with_sound else 0
        sound_speed = float(self.spin_speed.value()) if self.chk_sound_speed.isChecked() else 1.0
        start = max(0, min(start, max(0, end)))
        if end < start:
            end = start
        cap.set(cv2.CAP_PROP_POS_FRAMES, start)

        writer = None
        silent_file = ""
        write_to = out
        if with_sound:
            silent_file = os.path.join(
                tempfile.gettempdir(), f"omni_silent_{os.getpid()}.{kind}")
            try:
                if os.path.exists(silent_file):
                    os.remove(silent_file)
            except OSError:
                pass
            write_to = silent_file
        frames = []
        written = 0
        nxt = float(start)
        index = start - 1
        span = max(1, end - start)
        target_w = int(self.spin_w.value())
        target_h = int(self.spin_h.value())
        self.status.setText("Working...")
        QApplication.processEvents()

        while True:
            if self._cancel:
                break
            ok, bgr = cap.read()
            if not ok:
                break
            index += 1
            if index > end:
                break
            while index + 0.499 >= nxt:
                rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
                rgb = apply_video_style(rgb, style)
                if turn == 90:
                    rgb = cv2.rotate(rgb, cv2.ROTATE_90_CLOCKWISE)
                elif turn == 180:
                    rgb = cv2.rotate(rgb, cv2.ROTATE_180)
                elif turn == 270:
                    rgb = cv2.rotate(rgb, cv2.ROTATE_90_COUNTERCLOCKWISE)
                if mirror:
                    rgb = cv2.flip(rgb, 1)
                h, w = rgb.shape[:2]
                if not keep_size and (w != target_w or h != target_h):
                    shrink = target_w < w or target_h < h
                    rgb = cv2.resize(rgb, (target_w, target_h),
                                     interpolation=cv2.INTER_AREA if shrink else cv2.INTER_LINEAR)
                if still:
                    frames.append(np.ascontiguousarray(rgb))
                    if len(frames) > 3000:
                        break
                else:
                    if writer is None:
                        writer = open_video_writer(write_to, rgb.shape[1], rgb.shape[0], out_fps)
                        if writer is None:
                            cap.release()
                            self.progress.setValue(0)
                            self.status.setText("Could not start the file writer.")
                            QMessageBox.critical(self, "Video Style Converter",
                                                 "This file type could not be written. Try MP4 or AVI.")
                            return
                    writer.write(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
                written += 1
                nxt += speed
                if written > 500000:
                    break
                if written % 5 == 0:
                    self.progress.setValue(int(min(100, (index - start) / span * 100)))
                    QApplication.processEvents()
            if len(frames) > 3000 or written > 500000:
                break
        cap.release()
        if writer is not None:
            writer.release()

        if still:
            if not frames:
                self.status.setText("No frames were made.")
                return
            delay = max(10, int(round(1000.0 / max(1.0, out_fps))))
            images = [Image.fromarray(f) for f in frames]
            if kind == "webp":
                images[0].save(out, format="WEBP", save_all=True, append_images=images[1:],
                               duration=delay, loop=0 if loop else 1, quality=quality)
            else:
                images[0].save(out, format="GIF", save_all=True, append_images=images[1:],
                               duration=delay, loop=0 if loop else 1, optimize=False)
            written = len(frames)

        sound_note = ""
        if with_sound and silent_file:
            keep_sound = False
            if os.path.exists(silent_file):
                self.status.setText("Adding the sound...")
                QApplication.processEvents()
                keep_sound = mux_audio(
                    self.ffmpeg, self.source, silent_file, out, start_s,
                    max(0.1, written / max(1.0, out_fps)), volume=volume,
                    fade_in=fade_in, fade_out=fade_out, channels=channels,
                    speed=sound_speed)
            if keep_sound:
                try:
                    os.remove(silent_file)
                except OSError:
                    pass
                sound_note = " with sound"
            else:
                try:
                    shutil.move(silent_file, out)
                except Exception:
                    pass
                sound_note = " without sound"

        self.progress.setValue(100)
        if self._cancel:
            self.status.setText(f"Stopped. {written} frames are in {os.path.basename(out)}"
                                f"{sound_note}.")
        else:
            self.status.setText(f"Done: {written} frames at {out_fps:.2f} frames a second "
                                f"to {os.path.basename(out)}{sound_note}.")

class CanvasSizeDialog(QDialog):
    """Ask for a width and a height. Used by New Canvas, Image Size and Canvas Size."""

    PRESETS = [
        ("Custom", 0, 0),
        ("Default canvas", 1280, 800),
        ("HD 720p", 1280, 720),
        ("Full HD 1080p", 1920, 1080),
        ("4K UHD", 3840, 2160),
        ("Square 2048", 2048, 2048),
        ("Instagram post", 1080, 1080),
        ("Portrait 4:5", 1080, 1350),
        ("A4 at 300 DPI", 2480, 3508),
        ("Letter at 300 DPI", 2550, 3300),
    ]

    def __init__(self, title, width, height, parent=None, note=""):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(370)
        self._ratio = max(1e-6, float(width) / max(1, int(height)))
        self._updating = False

        layout = QVBoxLayout(self)
        if note:
            lbl = QLabel(note)
            lbl.setWordWrap(True)
            lbl.setStyleSheet("color: #a1a1aa;")
            layout.addWidget(lbl)

        form = QFormLayout()
        self.combo_preset = QComboBox()
        for label, pw, ph in self.PRESETS:
            self.combo_preset.addItem(label, (pw, ph))
        form.addRow("Preset:", self.combo_preset)

        self.spin_w = QSpinBox()
        self.spin_w.setRange(1, 12000)
        self.spin_w.setValue(max(1, min(12000, int(width))))
        self.spin_w.setSuffix(" px")
        form.addRow("Width:", self.spin_w)

        self.spin_h = QSpinBox()
        self.spin_h.setRange(1, 12000)
        self.spin_h.setValue(max(1, min(12000, int(height))))
        self.spin_h.setSuffix(" px")
        form.addRow("Height:", self.spin_h)

        option_row = QHBoxLayout()
        self.check_lock = QCheckBox("Keep aspect ratio")
        btn_swap = QPushButton("Swap W / H")
        btn_swap.clicked.connect(self._swap)
        option_row.addWidget(self.check_lock)
        option_row.addStretch()
        option_row.addWidget(btn_swap)
        form.addRow("", option_row)
        layout.addLayout(form)

        self.spin_w.valueChanged.connect(self._on_width)
        self.spin_h.valueChanged.connect(self._on_height)
        self.combo_preset.currentIndexChanged.connect(self._on_preset)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        start = 0
        for i, (_label, pw, ph) in enumerate(self.PRESETS):
            if (pw, ph) == (self.spin_w.value(), self.spin_h.value()):
                start = i
                break
        self.combo_preset.setCurrentIndex(start)

    def _on_width(self, value):
        if self._updating or not self.check_lock.isChecked():
            return
        self._updating = True
        self.spin_h.setValue(max(1, min(self.spin_h.maximum(), int(round(value / self._ratio)))))
        self._updating = False

    def _on_height(self, value):
        if self._updating or not self.check_lock.isChecked():
            return
        self._updating = True
        self.spin_w.setValue(max(1, min(self.spin_w.maximum(), int(round(value * self._ratio)))))
        self._updating = False

    def _on_preset(self, index):
        pw, ph = self.combo_preset.itemData(index)
        if not pw or not ph:
            return
        self._updating = True
        self.spin_w.setValue(pw)
        self.spin_h.setValue(ph)
        self._updating = False

    def _swap(self):
        w, h = self.spin_w.value(), self.spin_h.value()
        self._updating = True
        self.spin_w.setValue(h)
        self.spin_h.setValue(w)
        self._updating = False

    def size(self):
        return self.spin_w.value(), self.spin_h.value()


class BackgroundRemoverDialog(QDialog):
    """Remove the background of the active layer and keep it transparent."""

    def __init__(self, app_ref):
        super().__init__(app_ref)
        self.app_ref = app_ref
        self.setWindowTitle("Remove Background")
        self.setMinimumWidth(480)
        self.sample_color = None

        layout = QVBoxLayout(self)
        info = QLabel("This clears the background of the picture. Clear pixels show the "
                      "layers below, so use 'All layers' to cut the whole picture. "
                      "Save as PNG to keep the clear pixels.")
        info.setWordWrap(True)
        info.setStyleSheet("color: #a1a1aa;")
        layout.addWidget(info)

        form = QFormLayout()
        self.combo_mode = QComboBox()
        self.combo_mode.addItems([
            "Automatic (plain background)",
            "Color pick (remove one color)",
            "Selection (keep the selection)",
        ])
        self.combo_mode.currentIndexChanged.connect(self._update_mode_controls)
        form.addRow("Method:", self.combo_mode)

        self.spin_tolerance = QSpinBox()
        self.spin_tolerance.setRange(1, 255)
        self.spin_tolerance.setValue(48)
        self.spin_tolerance.setToolTip("Higher removes more shades around the chosen color")
        form.addRow("Color tolerance:", self.spin_tolerance)

        self.spin_feather = QSpinBox()
        self.spin_feather.setRange(0, 40)
        self.spin_feather.setValue(2)
        form.addRow("Feather edge (px):", self.spin_feather)

        self.spin_shrink = QSpinBox()
        self.spin_shrink.setRange(0, 20)
        self.spin_shrink.setValue(1)
        form.addRow("Shrink edge (px):", self.spin_shrink)

        self.combo_target = QComboBox()
        self.combo_target.addItems(["This layer", "All layers (flatten first)"])
        self.combo_target.setToolTip("Clear pixels show the layers below. "
                                     "Choose All layers to cut the ground picture.")
        form.addRow("Apply to:", self.combo_target)

        color_row = QHBoxLayout()
        self.btn_sample = QPushButton("Sample corners")
        self.btn_sample.setToolTip("Read the color of the four picture corners")
        self.btn_sample.clicked.connect(self._sample_corners)
        self.btn_pick = QPushButton("Pick color...")
        self.btn_pick.setToolTip("Choose the background color yourself")
        self.btn_pick.clicked.connect(self._pick_color)
        self.swatch = QLabel("")
        self.swatch.setFixedSize(46, 22)
        self.swatch.setStyleSheet("background-color: #27272a; border: 1px solid #3f3f46;")
        color_row.addWidget(self.btn_sample, stretch=1)
        color_row.addWidget(self.btn_pick, stretch=1)
        color_row.addWidget(self.swatch)
        form.addRow("Background color:", color_row)
        self.chk_everywhere = QCheckBox("Remove this color everywhere")
        self.chk_everywhere.setToolTip(
            "Also clear the color inside the picture, not only the parts that "
            "touch the border")
        form.addRow("", self.chk_everywhere)
        self._set_swatch(self._current_color())
        layout.addLayout(form)

        buttons = QHBoxLayout()
        b_cancel = QPushButton("Cancel")
        b_cancel.clicked.connect(self.reject)
        b_save = QPushButton("Apply and Save PNG...")
        b_save.clicked.connect(lambda: self._apply(True))
        b_apply = QPushButton("Apply")
        b_apply.setObjectName("primary")
        b_apply.clicked.connect(lambda: self._apply(False))
        buttons.addStretch()
        buttons.addWidget(b_cancel)
        buttons.addWidget(b_save)
        buttons.addWidget(b_apply)
        layout.addLayout(buttons)

        self._update_mode_controls()

    def _update_mode_controls(self):
        color_mode = self.combo_mode.currentIndex() == 1
        self.spin_tolerance.setEnabled(color_mode)
        self.btn_sample.setEnabled(color_mode)
        self.btn_pick.setEnabled(color_mode)
        self.swatch.setEnabled(color_mode)
        self.chk_everywhere.setEnabled(color_mode)

    def _current_color(self):
        """The color to remove. Corner color until the user picks one."""
        if self.sample_color is not None:
            return self.sample_color
        corner = self.app_ref.engine.background_color_at_corner()
        if corner is not None:
            return corner
        c = self.app_ref.canvas.brush_color
        return (int(c[0]), int(c[1]), int(c[2]))

    def _set_swatch(self, color):
        hexcol = "#%02x%02x%02x" % (int(color[0]), int(color[1]), int(color[2]))
        self.swatch.setStyleSheet(f"background-color: {hexcol}; border: 1px solid #3f3f46;")
        self.swatch.setToolTip(f"Remove this color: {hexcol.upper()}")

    def _pick_color(self):
        c = self._current_color()
        col = QColorDialog.getColor(QColor(c[0], c[1], c[2]), self, "Background color to remove")
        if not col.isValid():
            return
        self.sample_color = (col.red(), col.green(), col.blue())
        self._set_swatch(self.sample_color)
        self.combo_mode.setCurrentIndex(1)

    def _sample_corners(self):
        corner = self.app_ref.engine.background_color_at_corner()
        if corner is None:
            return
        self.sample_color = corner
        self._set_swatch(self.sample_color)
        self.combo_mode.setCurrentIndex(1)

    def _apply(self, save_after):
        eng = self.app_ref.engine
        if not eng.layers:
            return
        mode = self.combo_mode.currentIndex()
        feather = self.spin_feather.value()
        shrink = self.spin_shrink.value()
        if mode == 2 and eng.selection is None:
            QMessageBox.information(self, "Remove Background", "Make a selection first.")
            return

        self.app_ref._push_history()
        if self.combo_target.currentIndex() == 1:
            eng.flatten_to_layer()
        bg_color = None
        if mode == 0:
            alpha = eng.background_alpha_auto(feather, shrink)
            if alpha is None:
                QMessageBox.information(
                    self, "Remove Background",
                    "No plain background was found.\nTry 'Color pick (remove one color)'.")
                self.app_ref.undo()
                return
        elif mode == 1:
            bg_color = self._current_color()
            alpha = eng.background_alpha_color(bg_color, self.spin_tolerance.value(),
                                               feather, shrink,
                                               everywhere=self.chk_everywhere.isChecked())
            if alpha is None:
                QMessageBox.information(
                    self, "Remove Background",
                    "That color is not near the picture edge.\n"
                    "Raise the color tolerance, or pick another color.")
                self.app_ref.undo()
                return
        else:
            alpha = eng.selection

        if alpha is None or not eng.apply_background_alpha(alpha, bg_color):
            QMessageBox.warning(self, "Remove Background",
                                "Could not remove the background.\n"
                                "The active layer may be locked.")
            return

        self.app_ref._preview_composite = None
        self.app_ref.update_preview(0)
        self.app_ref.refresh_layer_list()
        self.app_ref.canvas.update()
        self.app_ref.status_label.setText(
            "Background removed. Layers and PSD files keep the clear pixels.")
        self.accept()
        if save_after:
            self.app_ref.export_image()


# ----------------------------------------------------------------------------
# Main window
# ----------------------------------------------------------------------------
def straight_rgba(rgb, alpha):
    """uint8 RGB plus a clear-channel map, as uint8 RGBA with straight colour."""
    if rgb is None:
        return None
    if alpha is None:
        a = np.ones(rgb.shape[:2], dtype=np.float32)
    else:
        a = np.clip(alpha, 0.0, 1.0)
        if a.ndim == 3:
            a = a[:, :, 0]
        if a.shape[:2] != rgb.shape[:2]:
            a = cv2.resize(a, (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_AREA)
    # The composite is premultiplied. Pictures want straight colour.
    a3 = a[:, :, None]
    straight = np.where(a3 > 1e-3,
                        (rgb.astype(np.float32) / 255.0) / np.maximum(a3, 1e-3), 0.0)
    rgb8 = np.clip(straight * 255.0, 0.0, 255.0).round().astype(np.uint8)
    return np.ascontiguousarray(
        np.dstack([rgb8, (a * 255.0).round().astype(np.uint8)]))


def _small_signature(arr):
    """Cheap summary of a pixel array. Used to spot an unchanged layer."""
    if arr is None:
        return None
    h, w = arr.shape[:2]
    return (arr.shape, float(arr[::max(1, h // 32), ::max(1, w // 32)].sum(dtype=np.float64)))


def preview_snapshot(eng, scale):
    """Light snapshot of a document. Cheap to take on the main thread."""
    return {
        "scale": scale,
        "canvas": eng.canvas_size,
        "params": dict(eng.params),
        "groups": eng.groups,
        "selection": eng.selection,
        "style_reference": eng.style_reference,
        "layers": list(eng.layers),
        "active": eng.active_layer_idx,
    }


def preview_layer_arrays(layer, tw, th):
    """Small copy of one layer. Reused while the layer does not change."""
    key = (id(layer.rgba), _small_signature(layer.rgba),
           getattr(layer, "_paint_version", 0), tw, th)
    cached = getattr(layer, "_pv_cache", None)
    if cached is not None and cached[0] == key:
        return cached[1], cached[2]
    rgba = layer.rgba
    if rgba.shape[:2] != (th, tw):
        interp = cv2.INTER_AREA if rgba.shape[0] > th else cv2.INTER_LINEAR
        rgba = cv2.resize(rgba, (tw, th), interpolation=interp)
    mask = layer.mask
    if mask is not None and mask.shape[:2] != (th, tw):
        mask = cv2.resize(mask, (tw, th), interpolation=cv2.INTER_LINEAR)
    try:
        layer._pv_cache = (key, rgba, mask)
    except Exception:
        pass
    return rgba, mask


def build_preview_engine(snap):
    """Build the small engine that the preview thread renders.

    The heavy work (resize, effect scaling) happens here, away from the window.
    """
    scale = float(snap["scale"])
    cw, ch = snap["canvas"]
    tw = max(1, int(round(cw * scale)))
    th = max(1, int(round(ch * scale)))
    eng = PhotoshopEngine()
    eng.canvas_size = (tw, th)
    eng.params = dict(snap["params"])
    eng.groups = copy.deepcopy(snap["groups"])
    sel = snap.get("selection")
    if sel is not None:
        eng.selection = cv2.resize(sel, (tw, th), interpolation=cv2.INTER_LINEAR)
    ref = snap.get("style_reference")
    if ref is not None:
        eng.style_reference = cv2.resize(ref, (tw, th), interpolation=cv2.INTER_AREA)
    eng.layers = []
    for layer in snap["layers"]:
        rgba, mask = preview_layer_arrays(layer, tw, th)
        effects = copy.deepcopy(layer.effects) if layer.effects else None
        if effects:
            for key in ("shadow", "glow"):
                if isinstance(effects.get(key), dict):
                    effects[key]["size"] = max(0.5, effects[key].get("size", 8.0) * scale)
            if isinstance(effects.get("shadow"), dict):
                effects["shadow"]["distance"] = effects["shadow"].get("distance", 0.0) * scale
            if isinstance(effects.get("stroke"), dict):
                effects["stroke"]["width"] = max(1, int(round(
                    effects["stroke"].get("width", 2) * scale)))
        new = Layer(layer.name, rgba, layer.visible, layer.opacity, layer.blend_mode,
                    mask, layer.locked, effects)
        new.group = layer.group
        new.clipped = layer.clipped
        eng.layers.append(new)
    eng.active_layer_idx = min(snap.get("active", 0), max(0, len(eng.layers) - 1))
    return eng


class WheelGuard(QObject):
    """Stop the mouse wheel from changing a control. The wheel scrolls the panel."""

    def __init__(self, scroll, parent=None):
        super().__init__(parent)
        self.scroll = scroll

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Wheel:
            bar = None if self.scroll is None else self.scroll.verticalScrollBar()
            if bar is not None:
                bar.setValue(bar.value() - event.angleDelta().y())
            return True
        return False


class PreviewWorker(QThread):
    """Render a small copy of the document away from the main window."""

    done = pyqtSignal(object, object, object, object, bool)

    def __init__(self, job, parent=None):
        super().__init__(parent)
        self.job = job
        self.cancelled = False

    def run(self):
        try:
            before, after, comp, alpha = self.job()
            ok = True
        except Exception:
            before, after, comp, alpha, ok = None, None, None, None, False
        if self.cancelled:
            return
        self.done.emit(before, after, comp, alpha, ok)


DEFAULT_TOOLS = [
    ("Move", "V", "move"), ("Marquee", "M", "marquee"),
    ("Ellipse", "Shift+M", "ellipse"), ("Lasso", "L", "lasso"),
    ("Magic Wand", "W", "wand"), ("Pen", "P", "pen"),
    ("Freeform Pen", "Shift+P", "freeform_pen"),
    ("Path Select", "A", "path_select"), ("Crop", "C", "crop"),
    ("Brush", "B", "brush"), ("Eraser", "E", "eraser"),
    ("Magic Eraser", "Shift+E", "magic_eraser"), ("Clone", "S", "clone"),
    ("Heal", "J", "heal"), ("Smudge", "", "smudge"), ("Blur", "", "blur"),
    ("Sharpen", "", "sharpen"), ("Dodge", "O", "dodge"),
    ("Burn", "Shift+O", "burn"),
    ("Sponge", "", "sponge"), ("Text", "T", "text"),
    ("Eyedropper", "I", "eyedropper"), ("Bucket", "G", "bucket"),
    ("Gradient", "Shift+G", "gradient"), ("Line", "N", "line"),
    ("Rect", "U", "shape"), ("Zoom", "Z", "zoom"), ("Hand", "H", "pan"),
]


class ToolOrderDialog(QDialog):
    """Move the tool buttons up or down, hide some, or go back to the default order."""

    def __init__(self, app_ref):
        super().__init__(app_ref)
        self.app_ref = app_ref
        self.setWindowTitle("Workstation — tool layout")
        self.setMinimumWidth(360)

        layout = QVBoxLayout(self)
        info = QLabel("Select a tool, then move it up or down. "
                      "Clear a tick to hide the tool. The shortcuts still work.")
        info.setWordWrap(True)
        info.setStyleSheet("color: #a1a1aa;")
        layout.addWidget(info)

        self.list = QListWidget()
        self.list.setMinimumHeight(320)
        layout.addWidget(self.list)
        self._fill()

        row = QHBoxLayout()
        b_up = QPushButton("Move Up")
        b_up.clicked.connect(lambda: self._move(-1))
        b_down = QPushButton("Move Down")
        b_down.clicked.connect(lambda: self._move(1))
        b_reset = QPushButton("Reset Order")
        b_reset.clicked.connect(self._reset)
        row.addWidget(b_up)
        row.addWidget(b_down)
        row.addWidget(b_reset)
        row.addStretch()
        layout.addLayout(row)

        buttons = QHBoxLayout()
        b_cancel = QPushButton("Cancel")
        b_cancel.clicked.connect(self.reject)
        b_ok = QPushButton("Apply")
        b_ok.setObjectName("primary")
        b_ok.clicked.connect(self.accept)
        buttons.addStretch()
        buttons.addWidget(b_cancel)
        buttons.addWidget(b_ok)
        layout.addLayout(buttons)

    def _fill(self, order=None, hidden=None):
        if order is None:
            order = list(self.app_ref.tool_order)
        if hidden is None:
            hidden = set(self.app_ref.tool_hidden)
        names = {t[2]: t[0] for t in DEFAULT_TOOLS}
        self.list.clear()
        for key in order:
            item = QListWidgetItem(names.get(key, key))
            item.setData(Qt.ItemDataRole.UserRole, key)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked if key in hidden
                               else Qt.CheckState.Checked)
            self.list.addItem(item)

    def _move(self, step):
        row = self.list.currentRow()
        new = row + step
        if row < 0 or new < 0 or new >= self.list.count():
            return
        item = self.list.takeItem(row)
        self.list.insertItem(new, item)
        self.list.setCurrentRow(new)

    def _reset(self):
        self._fill([t[2] for t in DEFAULT_TOOLS], set())
        self.list.setCurrentRow(0)

    def result_layout(self):
        order = []
        hidden = set()
        for i in range(self.list.count()):
            item = self.list.item(i)
            key = item.data(Qt.ItemDataRole.UserRole)
            order.append(key)
            if item.checkState() != Qt.CheckState.Checked:
                hidden.add(key)
        return order, hidden


# ---------------------------------------------------------------- updater ----
APP_VERSION = "1.2.0"
GITHUB_REPO = "Jello-yellow/omnipixel-studio"
GITHUB_LATEST = "https://api.github.com/repos/" + GITHUB_REPO + "/releases/latest"
GITHUB_RELEASES = "https://github.com/" + GITHUB_REPO + "/releases"
UPDATE_AGENT = "OmniPixelStudio/" + APP_VERSION


def parse_version(text):
    """'v1.2.3' gives (1, 2, 3, 0). Text with no number gives ()."""
    numbers = re.findall(r"\d+", str(text or ""))
    if not numbers:
        return ()
    parts = [int(n) for n in numbers[:4]]
    while len(parts) < 4:
        parts.append(0)
    return tuple(parts)


def running_from_exe():
    """True when the app runs from the packed Windows build."""
    return bool(getattr(sys, "frozen", False))


def frozen_is_folder():
    """True when the packed app is a folder that holds an _internal folder."""
    if not running_from_exe():
        return False
    root = os.path.dirname(os.path.abspath(sys.executable))
    return os.path.isdir(os.path.join(root, "_internal"))


def app_source_path():
    """The .py file of the app, or None when it runs from the packed build."""
    if running_from_exe():
        return None
    try:
        return os.path.abspath(__file__)
    except NameError:
        return None


class UpdateChecker(QThread):
    """Ask GitHub for the newest release. Runs away from the window."""

    done = pyqtSignal(object, str)

    def run(self):
        info, err = None, ""
        try:
            request = urllib.request.Request(
                GITHUB_LATEST,
                headers={"User-Agent": UPDATE_AGENT,
                         "Accept": "application/vnd.github+json"})
            with urllib.request.urlopen(request, timeout=15) as answer:
                data = json.loads(answer.read().decode("utf-8", "replace"))
            tag = str(data.get("tag_name") or "").strip()
            info = {
                "tag": tag,
                "label": tag.lstrip("vV") or "new",
                "notes": str(data.get("body") or "").strip(),
                "page": str(data.get("html_url") or GITHUB_RELEASES),
                "source": "",
                "source_name": "",
                "source_digest": "",
                "zip": "",
                "zip_name": "",
                "zip_digest": "",
                "exe": "",
                "exe_name": "",
                "exe_digest": "",
            }
            # Only files that GitHub itself lists for this release count. Each one
            # must carry a sha256 checksum, so a changed file is refused.
            for asset in data.get("assets") or []:
                name = str(asset.get("name") or "")
                url = str(asset.get("browser_download_url") or "")
                digest = str(asset.get("digest") or "").strip()
                if not name or not url or not digest.lower().startswith("sha256:"):
                    continue
                lower = name.lower()
                if lower.endswith(".zip") and not info["zip"]:
                    info["zip"] = url
                    info["zip_name"] = name
                    info["zip_digest"] = digest
                elif lower.endswith(".py") and not info["source"]:
                    info["source"] = url
                    info["source_name"] = name
                    info["source_digest"] = digest
                elif lower.endswith(".exe") and "setup" not in lower and not info["exe"]:
                    info["exe"] = url
                    info["exe_name"] = name
                    info["exe_digest"] = digest
        except Exception as exc:
            err = str(exc) or exc.__class__.__name__
            if "urlopen" in err:
                err = "No answer from GitHub. " + err
            info = None
        self.done.emit(info, err)


class UpdateDownloader(QThread):
    """Save one file from GitHub and check it against the release checksum."""

    progress = pyqtSignal(int)
    done = pyqtSignal(str, str)

    def __init__(self, url, target, digest, parent=None):
        super().__init__(parent)
        self.url = url
        self.target = target
        self.digest = str(digest or "").strip().lower()

    def _refuse(self, why):
        """Drop the file and say why. Nothing is installed."""
        try:
            os.remove(self.target)
        except OSError:
            pass
        self.done.emit("", why)

    def run(self):
        if not self.digest.startswith("sha256:"):
            self.done.emit("", "The release lists no checksum for this file, "
                              "so the update stopped.")
            return
        want = self.digest.split(":", 1)[1]
        try:
            request = urllib.request.Request(self.url, headers={"User-Agent": UPDATE_AGENT})
            hasher = hashlib.sha256()
            with urllib.request.urlopen(request, timeout=60) as answer:
                total = int(answer.headers.get("Content-Length") or 0)
                have = 0
                with open(self.target, "wb") as out:
                    while True:
                        chunk = answer.read(65536)
                        if not chunk:
                            break
                        out.write(chunk)
                        hasher.update(chunk)
                        have += len(chunk)
                        if total:
                            self.progress.emit(min(100, int(have * 100 / total)))
            if want != hasher.hexdigest():
                self._refuse("The file does not match the checksum in the release. "
                             "It was refused and deleted.")
                return
            self.progress.emit(100)
            self.done.emit(self.target, "")
        except Exception as exc:
            self._refuse("The download failed. "
                         + (str(exc) or exc.__class__.__name__))


class UpdateDialog(QDialog):
    """Show the new version, then download and install it from GitHub."""

    def __init__(self, app_ref, info):
        super().__init__(app_ref)
        self.app_ref = app_ref
        self.info = info
        self.worker = None

        self.setWindowTitle("OmniPixel Studio Update")
        self.setModal(True)
        self.setMinimumSize(620, 460)
        self.resize(720, 540)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(9)

        title = QLabel("Version " + info.get("label", "new") + " is on GitHub")
        title.setStyleSheet("font-size: 17px; font-weight: bold;")
        layout.addWidget(title)

        if running_from_exe():
            what = "program folder" if frozen_is_folder() else "program file"
        else:
            what = "Python file"
        head = QLabel(f"You have version {APP_VERSION}. The update gets the new {what} "
                      "from the release, checks it against the release checksum, "
                      "then puts it in place.")
        head.setWordWrap(True)
        head.setStyleSheet("color: #a1a1aa;")
        layout.addWidget(head)

        notes = QTextBrowser()
        notes.setPlainText(info.get("notes") or "The release page has the notes.")
        notes.setStyleSheet("QTextBrowser { border: 1px solid #3f3f46; border-radius: 6px; }")
        palette = notes.palette()
        palette.setColor(QPalette.ColorRole.Base, QColor("#1f1f23"))
        palette.setColor(QPalette.ColorRole.Text, QColor("#f4f4f5"))
        notes.setPalette(palette)
        layout.addWidget(notes, 1)

        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setVisible(False)
        layout.addWidget(self.bar)

        self.state = QLabel("")
        self.state.setWordWrap(True)
        self.state.setStyleSheet("color: #a1a1aa;")
        layout.addWidget(self.state)

        row = QHBoxLayout()
        self.page_btn = QPushButton("Release Page")
        self.page_btn.clicked.connect(self._open_page)
        row.addWidget(self.page_btn)
        row.addStretch()
        self.later_btn = QPushButton("Later")
        self.later_btn.clicked.connect(self.reject)
        row.addWidget(self.later_btn)
        self.go_btn = QPushButton("Update Now")
        self.go_btn.setObjectName("primary")
        self.go_btn.clicked.connect(self._start)
        row.addWidget(self.go_btn)
        layout.addLayout(row)

    def _open_page(self):
        QDesktopServices.openUrl(QUrl(self.info.get("page") or GITHUB_RELEASES))

    def _start(self):
        if running_from_exe() and frozen_is_folder():
            url = self.info.get("zip")
            digest = self.info.get("zip_digest")
            name = self.info.get("zip_name")
        elif running_from_exe():
            url = self.info.get("exe")
            digest = self.info.get("exe_digest")
            name = self.info.get("exe_name")
        else:
            url = self.info.get("source")
            digest = self.info.get("source_digest")
            name = self.info.get("source_name")
        if not url or not digest:
            self.state.setText("This release has no file with a checksum on GitHub, "
                               "so the update stopped. Use the Release Page button.")
            return
        self.go_btn.setEnabled(False)
        self.later_btn.setEnabled(False)
        self.page_btn.setEnabled(False)
        self.bar.setVisible(True)
        self.bar.setValue(0)
        self.state.setText("Downloading from GitHub, then checking the checksum...")
        name = name or "omnipixel_update"
        target = os.path.join(tempfile.gettempdir(), "omnipixel_update_" + os.path.basename(name))
        self.worker = UpdateDownloader(url, target, digest, self)
        self.worker.progress.connect(self.bar.setValue)
        self.worker.done.connect(self._downloaded)
        self.worker.start()

    def _unlock(self):
        self.go_btn.setEnabled(True)
        self.later_btn.setEnabled(True)
        self.page_btn.setEnabled(True)
        self.bar.setVisible(False)

    def _downloaded(self, path, err):
        if err:
            self.state.setText(err)
            self._unlock()
            return
        try:
            if running_from_exe() and frozen_is_folder():
                self._install_folder(path)
            elif running_from_exe():
                self._install_exe(path)
            else:
                self._install_file(path)
        except Exception as exc:
            self.state.setText("The update did not install. "
                               + (str(exc) or exc.__class__.__name__))
            self._unlock()

    def _install_file(self, path):
        """Put the new .py file in place, and start it again."""
        target = app_source_path()
        if not target:
            raise ValueError("The app file is not found.")
        text = io.open(path, encoding="utf-8", errors="replace").read()
        if "class OmniPixelApp" not in text or "def main(" not in text:
            raise ValueError("The downloaded file is not OmniPixel Studio.")
        found = re.search(r'^APP_VERSION\s*=\s*["\']([^"\']+)["\']', text, re.M)
        if not found:
            raise ValueError("The downloaded file has no version number.")
        if parse_version(found.group(1)) < parse_version(self.info.get("tag")):
            raise ValueError("The downloaded file is older than the release.")
        backup = target + ".bak"
        try:
            shutil.copy2(target, backup)
        except Exception:
            backup = ""
        fresh = target + ".new"
        shutil.copy2(path, fresh)
        os.replace(fresh, target)
        try:
            os.remove(path)
        except OSError:
            pass
        dirty = any(getattr(doc, "dirty", False)
                    for doc in getattr(self.app_ref, "docs", []) if doc.engine is not None)
        self.accept()
        note = ""
        if backup:
            note = "\n\nYour old file is kept as " + os.path.basename(backup) + "."
        self.state.setText("Version " + self.info.get("label", "") + " is in place.")
        if dirty:
            QMessageBox.information(
                self.app_ref, "Update Ready",
                "The new version is in place. Save your work, close the editor, "
                "then open it again to use the new version." + note)
            return
        QMessageBox.information(
            self.app_ref, "Update Ready",
            "The new version is in place. The editor starts it again now." + note)
        subprocess.Popen([sys.executable, target], cwd=os.path.dirname(target),
                         close_fds=True)
        self.app_ref.close()

    def _install_exe(self, path):
        """Swap in the new one-file program, then start it again."""
        exe = os.path.abspath(sys.executable)
        script = os.path.join(tempfile.gettempdir(), "omnipixel_update.bat")
        pid = os.getpid()
        lines = [
            "@echo off",
            "set /a tries=0",
            ":wait",
            'tasklist /FI "PID eq %d" 2>nul | find "%d" >nul' % (pid, pid),
            "if errorlevel 1 goto swap",
            "timeout /t 1 /nobreak >nul",
            "set /a tries+=1",
            "if %tries% lss 600 goto wait",
            "exit /b",
            ":swap",
            'copy /y "%s" "%s" >nul' % (path, exe),
            'del "%s" >nul 2>nul' % path,
            'start "" "%s"' % exe,
            'del "%%~f0"',
        ]
        io.open(script, "w", encoding="utf-8", newline="\r\n").write("\r\n".join(lines) + "\r\n")
        subprocess.Popen(["cmd", "/c", script], close_fds=True,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.accept()
        QMessageBox.information(
            self.app_ref, "Update Ready",
            "Version " + self.info.get("label", "") + " is ready.\n\n"
            "The editor closes now and starts again by itself in a few seconds.")
        self.app_ref.close()

    def _install_folder(self, path):
        """Unpack the new program folder, swap it in after the app closes, and start it."""
        exe = os.path.abspath(sys.executable)
        root = os.path.dirname(exe)
        exe_name = os.path.basename(exe)
        work = os.path.join(tempfile.gettempdir(), "omnipixel_update_unpack")
        shutil.rmtree(work, ignore_errors=True)
        os.makedirs(work, exist_ok=True)
        with zipfile.ZipFile(path) as archive:
            archive.extractall(work)
        source = ""
        for folder, _dirs, files in os.walk(work):
            if exe_name in files:
                source = folder
                break
        if not source:
            raise ValueError("The zip holds no " + exe_name + ".")
        script = os.path.join(tempfile.gettempdir(), "omnipixel_update.bat")
        pid = os.getpid()
        lines = [
            "@echo off",
            "set /a tries=0",
            ":wait",
            'tasklist /FI "PID eq %d" 2>nul | find "%d" >nul' % (pid, pid),
            "if errorlevel 1 goto swap",
            "timeout /t 1 /nobreak >nul",
            "set /a tries+=1",
            "if %tries% lss 600 goto wait",
            "exit /b",
            ":swap",
            'robocopy "%s" "%s" /E /R:3 /W:1 /NFL /NDL /NJH /NJS >nul' % (source, root),
            'start "" "%s"' % os.path.join(root, exe_name),
            'rmdir /s /q "%s" >nul 2>nul' % work,
            'del "%%~f0"',
        ]
        io.open(script, "w", encoding="utf-8", newline="\r\n").write("\r\n".join(lines) + "\r\n")
        subprocess.Popen(["cmd", "/c", script], close_fds=True,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            os.remove(path)
        except OSError:
            pass
        self.accept()
        QMessageBox.information(
            self.app_ref, "Update Ready",
            "Version " + self.info.get("label", "") + " is ready.\n\n"
            "The editor closes now and starts again by itself in a few seconds.")
        self.app_ref.close()


# ------------------------------------------------------------- 3D editor ----
SHAPE_KINDS = [("Box", "box"), ("Cylinder", "cylinder"), ("Sphere", "sphere"),
               ("Cone", "cone"), ("Torus", "torus"), ("Tube", "tube"),
               ("Wedge", "wedge"), ("Pyramid", "pyramid")]

WORKBENCHES_3D = ("Part Design", "Sketcher", "Part")

SHAPE_LABELS = {kind: label for label, kind in SHAPE_KINDS}

SHAPE_COLORS = {"box": "#f97316", "cylinder": "#38bdf8", "sphere": "#a3e635",
                "cone": "#f472b6", "torus": "#facc15", "tube": "#2dd4bf",
                "wedge": "#c084fc", "pyramid": "#fb7185", "prism": "#fbbf24",
                "mesh": "#e5e7eb"}


def shape_half(size):
    return [max(1e-6, float(v)) * 0.5 for v in size]


def shape_contains(kind, points, size):
    """True where local points (centred) are inside a plain shape."""
    hx, hy, hz = shape_half(size)
    x, y, z = points[:, 0], points[:, 1], points[:, 2]
    if kind == "box":
        return (np.abs(x) <= hx) & (np.abs(y) <= hy) & (np.abs(z) <= hz)
    if kind == "sphere":
        return (x / hx) ** 2 + (y / hy) ** 2 + (z / hz) ** 2 <= 1.0
    if kind == "cylinder":
        return (x ** 2 + y ** 2 <= hx ** 2) & (np.abs(z) <= hz)
    if kind == "tube":
        radius = min(hx, hy)
        ring = x ** 2 + y ** 2
        return (ring <= radius ** 2) & (ring >= (radius * 0.62) ** 2) & (np.abs(z) <= hz)
    if kind == "cone":
        rise = np.clip((z + hz) / (2.0 * hz), 0.0, 1.0)
        radius = (x / hx) ** 2 + (y / hy) ** 2
        return (radius <= (1.0 - rise) ** 2) & (np.abs(z) <= hz)
    if kind == "torus":
        big = min(hx, hy) * 0.62
        small = min(max(0.08 * min(hx, hy), 0.5), hz)
        ring = np.sqrt(x ** 2 + y ** 2) - big
        return ring ** 2 + z ** 2 <= small ** 2
    if kind == "pyramid":
        rise = np.clip((z + hz) / (2.0 * hz), 0.0, 1.0)
        shrink = 1.0 - rise
        return ((np.abs(z) <= hz) & (np.abs(x) <= hx * shrink) &
                (np.abs(y) <= hy * shrink))
    if kind == "wedge":
        ramp = (y + hy) / (2.0 * hy)
        return ((np.abs(x) <= hx) & (np.abs(y) <= hy) &
                (np.abs(z) <= hz) & (z <= hz - 2.0 * hz * ramp))
    # An imported mesh is shown for reference only, so it is never inside.
    return np.zeros(len(points), dtype=bool)


def box_local_contains(points, size, fillet=0.0, chamfer=0.0):
    """A box, with rounded (fillet) or cut (chamfer) edges."""
    hx, hy, hz = shape_half(size)
    half = np.array([hx, hy, hz])
    q = np.abs(points) - half
    if fillet > 0.0:
        r = min(float(fillet), hx * 0.98, hy * 0.98, hz * 0.98)
        outside = np.linalg.norm(np.maximum(q + r, 0.0), axis=1) - r
        inside = np.minimum(np.max(q + r, axis=1), 0.0)
        return outside + inside <= 1e-9
    inside = np.all(q <= 0.0, axis=1)
    if chamfer > 0.0:
        c = min(float(chamfer), min(hx, hy, hz) * 0.9)
        d = np.abs(points)
        edge_xy = (hx - d[:, 0]) + (hy - d[:, 1]) >= c
        edge_xz = (hx - d[:, 0]) + (hz - d[:, 2]) >= c
        edge_yz = (hy - d[:, 1]) + (hz - d[:, 2]) >= c
        inside = inside & edge_xy & edge_xz & edge_yz
    return inside


def cylinder_local_contains(points, size, pitch=0.0, depth=0.0):
    """A cylinder. A pitch and depth give it a helical thread."""
    hx, hy, hz = shape_half(size)
    radius = np.sqrt(points[:, 0] ** 2 + points[:, 1] ** 2)
    limit = min(hx, hy)
    if pitch > 0.0 and depth > 0.0:
        angle = np.arctan2(points[:, 1], points[:, 0])
        frac = (points[:, 2] / float(pitch) - angle / (2.0 * np.pi)) % 1.0
        ridge = 1.0 - np.abs(2.0 * frac - 1.0)
        limit = limit + float(depth) * ridge
    return (radius <= limit) & (np.abs(points[:, 2]) <= hz)


def prism_local_contains(points, profile, depth):
    """A shape drawn in the sketch, pulled up along Z. The profile must be convex."""
    hz = max(1e-6, float(depth)) * 0.5
    pts = np.asarray(profile, dtype=float)
    inside = np.abs(points[:, 2]) <= hz
    count = len(pts)
    for i in range(count):
        a = pts[i]
        b = pts[(i + 1) % count]
        cross = ((b[0] - a[0]) * (points[:, 1] - a[1]) -
                 (b[1] - a[1]) * (points[:, 0] - a[0]))
        inside &= cross >= -1e-9
    return inside


def object_local_contains(obj, points, ignore_shell=False):
    """Inside test for one object, including its modifiers."""
    kind = obj.kind
    if kind == "box":
        outer = box_local_contains(points, obj.size, obj.fillet, obj.chamfer)
    elif kind == "cylinder":
        outer = cylinder_local_contains(points, obj.size, obj.thread, obj.thread_depth)
    elif kind == "prism":
        outer = prism_local_contains(points, obj.profile, obj.size[2])
    else:
        outer = shape_contains(kind, points, obj.size)
    wall = 0.0 if ignore_shell else float(getattr(obj, "shell", 0.0) or 0.0)
    if wall <= 0.0:
        return outer
    inner_size = [max(0.2, float(v) - 2.0 * wall) for v in obj.size]
    if kind == "box":
        inner = box_local_contains(points, inner_size,
                                   max(0.0, obj.fillet - wall),
                                   max(0.0, obj.chamfer - wall))
    elif kind == "cylinder":
        inner = cylinder_local_contains(points, inner_size)
    elif kind == "prism":
        inner = prism_local_contains(points, inset_profile(obj.profile, wall),
                                     max(0.2, obj.size[2] - 2.0 * wall))
    else:
        inner = shape_contains(kind, points, inner_size)
    return outer & ~inner


def ring_mesh(rings, segments, radius_x, radius_y):
    """A tube between rings of points, used by the round shapes."""
    verts = []
    bands = []
    for level in range(rings + 1):
        z = -1.0 + 2.0 * level / rings
        band = []
        for i in range(segments):
            a = 2.0 * np.pi * i / segments
            band.append(len(verts))
            verts.append((radius_x * np.cos(a), radius_y * np.sin(a), z))
        bands.append(band)
    faces = []
    for level in range(rings):
        for i in range(segments):
            j = (i + 1) % segments
            faces.append((bands[level][i], bands[level][j], bands[level + 1][j]))
            faces.append((bands[level][i], bands[level + 1][j], bands[level + 1][i]))
    return np.array(verts, dtype=float), faces


def base_shape_mesh(kind, size, segments=26):
    """Crisp mesh for one plain shape, in local space."""
    hx, hy, hz = shape_half(size)
    verts = []
    faces = []

    def ring(ax, ay, z):
        first = len(verts)
        for i in range(segments):
            a = 2.0 * np.pi * i / segments
            verts.append((ax * np.cos(a), ay * np.sin(a), z))
        return first

    if kind == "box":
        verts = [(-hx, -hy, -hz), (hx, -hy, -hz), (hx, hy, -hz), (-hx, hy, -hz),
                 (-hx, -hy, hz), (hx, -hy, hz), (hx, hy, hz), (-hx, hy, hz)]
        faces = [(0, 1, 2), (0, 2, 3), (4, 6, 5), (4, 7, 6),
                 (0, 4, 5), (0, 5, 1), (1, 5, 6), (1, 6, 2),
                 (2, 6, 7), (2, 7, 3), (3, 7, 4), (3, 4, 0)]
    elif kind == "cylinder":
        bottom = ring(hx, hy, -hz)
        top = ring(hx, hy, hz)
        for i in range(segments):
            j = (i + 1) % segments
            faces.append((bottom + i, bottom + j, top + j))
            faces.append((bottom + i, top + j, top + i))
        centre_b = len(verts)
        verts.append((0.0, 0.0, -hz))
        centre_t = len(verts)
        verts.append((0.0, 0.0, hz))
        for i in range(segments):
            j = (i + 1) % segments
            faces.append((centre_b, bottom + j, bottom + i))
            faces.append((centre_t, top + i, top + j))
    elif kind == "tube":
        outer_b = ring(hx, hy, -hz)
        outer_t = ring(hx, hy, hz)
        inner_b = ring(hx * 0.62, hy * 0.62, -hz)
        inner_t = ring(hx * 0.62, hy * 0.62, hz)
        for i in range(segments):
            j = (i + 1) % segments
            faces.append((outer_b + i, outer_b + j, outer_t + j))
            faces.append((outer_b + i, outer_t + j, outer_t + i))
            faces.append((inner_b + i, inner_t + j, inner_b + j))
            faces.append((inner_b + i, inner_t + i, inner_t + j))
            faces.append((outer_b + i, inner_b + i, inner_b + j))
            faces.append((outer_b + i, inner_b + j, outer_b + j))
            faces.append((outer_t + i, outer_t + j, inner_t + j))
            faces.append((outer_t + i, inner_t + j, inner_t + i))
    elif kind == "sphere":
        rings = 14
        bands = []
        for r in range(1, rings):
            t = np.pi * r / rings
            band = []
            for i in range(segments):
                a = 2.0 * np.pi * i / segments
                band.append(len(verts))
                verts.append((hx * np.sin(t) * np.cos(a),
                              hy * np.sin(t) * np.sin(a), hz * np.cos(t)))
            bands.append(band)
        north = len(verts)
        verts.append((0.0, 0.0, hz))
        south = len(verts)
        verts.append((0.0, 0.0, -hz))
        for i in range(segments):
            j = (i + 1) % segments
            faces.append((north, bands[0][i], bands[0][j]))
            faces.append((south, bands[-1][j], bands[-1][i]))
        for r in range(len(bands) - 1):
            for i in range(segments):
                j = (i + 1) % segments
                faces.append((bands[r][i], bands[r][j], bands[r + 1][j]))
                faces.append((bands[r][i], bands[r + 1][j], bands[r + 1][i]))
    elif kind == "cone":
        base = ring(hx, hy, -hz)
        apex = len(verts)
        verts.append((0.0, 0.0, hz))
        centre = len(verts)
        verts.append((0.0, 0.0, -hz))
        for i in range(segments):
            j = (i + 1) % segments
            faces.append((base + i, base + j, apex))
            faces.append((centre, base + j, base + i))
    elif kind == "torus":
        big = min(hx, hy) * 0.62
        small = min(max(0.08 * min(hx, hy), 0.5), hz)
        rings = 16
        bands = []
        for r in range(rings):
            a = 2.0 * np.pi * r / rings
            band = []
            for i in range(segments):
                b = 2.0 * np.pi * i / segments
                band.append(len(verts))
                verts.append(((big + small * np.cos(b)) * np.cos(a),
                              (big + small * np.cos(b)) * np.sin(a),
                              small * np.sin(b)))
            bands.append(band)
        for r in range(rings):
            r2 = (r + 1) % rings
            for i in range(segments):
                j = (i + 1) % segments
                faces.append((bands[r][i], bands[r][j], bands[r2][j]))
                faces.append((bands[r][i], bands[r2][j], bands[r2][i]))
    elif kind == "pyramid":
        corners = []
        for px, py in ((-hx, -hy), (hx, -hy), (hx, hy), (-hx, hy)):
            corners.append(len(verts))
            verts.append((px, py, -hz))
        apex = len(verts)
        verts.append((0.0, 0.0, hz))
        base = len(verts)
        verts.append((0.0, 0.0, -hz))
        for i in range(4):
            j = (i + 1) % 4
            faces.append((corners[i], corners[j], apex))
            faces.append((base, corners[j], corners[i]))
    elif kind == "wedge":
        lower = [(-hx, -hy, -hz), (hx, -hy, -hz), (hx, hy, -hz), (-hx, hy, -hz)]
        upper = [(-hx, -hy, hz), (hx, -hy, hz), (hx, hy, -hz), (-hx, hy, -hz)]
        start = len(verts)
        verts.extend(lower)
        verts.extend(upper)
        faces = [(start, start + 1, start + 2), (start, start + 2, start + 3),
                 (start + 4, start + 6, start + 5), (start + 4, start + 7, start + 6),
                 (start, start + 4, start + 5), (start, start + 5, start + 1),
                 (start + 1, start + 5, start + 6), (start + 1, start + 6, start + 2),
                 (start + 3, start + 2, start + 6), (start + 3, start + 6, start + 7)]
    return np.array(verts, dtype=float), np.array(faces, dtype=int)


def radial_mesh(test, extent, segments=40, rings=20):
    """A mesh found by shooting rays out from the middle and stopping at the surface."""
    directions = []
    bands = []
    verts = []
    for level in range(rings + 1):
        t = -np.pi / 2.0 + np.pi * level / rings
        band = []
        for i in range(segments):
            a = 2.0 * np.pi * i / segments
            direction = np.array([np.cos(t) * np.cos(a),
                                  np.cos(t) * np.sin(a), np.sin(t)])
            low, high = 0.0, float(extent)
            for _ in range(26):
                mid = (low + high) * 0.5
                if bool(test((direction * mid).reshape(1, 3))[0]):
                    low = mid
                else:
                    high = mid
            band.append(len(verts))
            verts.append(direction * low)
        bands.append(band)
    faces = []
    for level in range(rings):
        for i in range(segments):
            j = (i + 1) % segments
            a, b = bands[level][i], bands[level][j]
            c, d = bands[level + 1][j], bands[level + 1][i]
            faces.append((a, b, c))
            faces.append((a, c, d))
    return np.array(verts, dtype=float), np.array(faces, dtype=int)


def prism_mesh(profile, depth, segments=None):
    """A convex profile pulled up along Z, with flat caps."""
    pts = np.asarray(profile, dtype=float)
    hz = max(1e-6, float(depth)) * 0.5
    verts = []
    for x, y in pts:
        verts.append((x, y, -hz))
    for x, y in pts:
        verts.append((x, y, hz))
    count = len(pts)
    faces = []
    for i in range(1, count - 1):
        faces.append((0, i + 1, i))
        faces.append((count, count + i, count + i + 1))
    for i in range(count):
        j = (i + 1) % count
        faces.append((i, j, count + j))
        faces.append((i, count + j, count + i))
    return np.array(verts, dtype=float), np.array(faces, dtype=int)


def threaded_cylinder_mesh(size, pitch, depth, segments=48, levels=30):
    """A cylinder with a real helical ridge on the side."""
    hx, hy, hz = shape_half(size)
    base = min(hx, hy)
    verts = []
    bands = []
    for level in range(levels + 1):
        z = -hz + 2.0 * hz * level / levels
        band = []
        for i in range(segments):
            a = 2.0 * np.pi * i / segments
            frac = (z / float(pitch) - a / (2.0 * np.pi)) % 1.0
            ridge = 1.0 - abs(2.0 * frac - 1.0)
            radius = base + float(depth) * ridge
            band.append(len(verts))
            verts.append((radius * np.cos(a), radius * np.sin(a), z))
        bands.append(band)
    faces = []
    for level in range(levels):
        for i in range(segments):
            j = (i + 1) % segments
            faces.append((bands[level][i], bands[level][j], bands[level + 1][j]))
            faces.append((bands[level][i], bands[level + 1][j], bands[level + 1][i]))
    for end, flip in ((0, True), (-1, False)):
        centre = len(verts)
        verts.append((0.0, 0.0, -hz if end == 0 else hz))
        for i in range(segments):
            j = (i + 1) % segments
            a, b = bands[end][i], bands[end][j]
            faces.append((centre, b, a) if flip else (centre, a, b))
    return np.array(verts, dtype=float), np.array(faces, dtype=int)


def object_local_mesh(obj, inner=False):
    """Mesh for one object in local space, with its round edges and threads."""
    size = obj.size
    if inner:
        wall = float(getattr(obj, "shell", 0.0) or 0.0)
        size = [max(0.2, float(v) - 2.0 * wall) for v in size]
    if obj.kind == "box" and (obj.fillet > 0 or obj.chamfer > 0):
        fillet = max(0.0, obj.fillet - (float(obj.shell) if inner else 0.0))
        chamfer = max(0.0, obj.chamfer - (float(obj.shell) if inner else 0.0))
        extent = 1.1 * float(np.linalg.norm(np.array(size)) * 0.5)
        verts, faces = radial_mesh(
            lambda pts: box_local_contains(pts, size, fillet, chamfer), extent)
        return verts, faces
    if obj.kind == "prism":
        wall = float(getattr(obj, "shell", 0.0) or 0.0) if inner else 0.0
        profile = inset_profile(obj.profile, wall) if wall > 0 else obj.profile
        return prism_mesh(profile, size[2])
    if obj.kind == "cylinder" and obj.thread > 0 and obj.thread_depth > 0:
        return threaded_cylinder_mesh(size, obj.thread, obj.thread_depth)
    if obj.kind == "mesh" and obj.mesh is not None and not inner:
        flat = np.asarray(obj.mesh, dtype=float).reshape(-1, 3)
        return flat, np.arange(len(flat)).reshape(-1, 3)
    return base_shape_mesh(obj.kind, size)


def _three_floats(value, fallback):
    """Three numbers from any input, with the fallback for a bad one."""
    numbers = []
    try:
        numbers = [float(v) for v in list(value)[:3]]
    except (TypeError, ValueError):
        numbers = []
    while len(numbers) < 3:
        numbers.append(float(fallback[len(numbers)]))
    return numbers


def inset_profile(profile, wall):
    """The sketch profile pulled in by a wall thickness, for a shell."""
    points = np.asarray(profile, dtype=float)
    span = points.max(axis=0) - points.min(axis=0)
    small = max(1e-6, float(min(span[0], span[1])))
    scale = max(0.05, 1.0 - 2.0 * float(wall) / small)
    centre = points.mean(axis=0)
    return [(float(centre[0] + (x - centre[0]) * scale),
             float(centre[1] + (y - centre[1]) * scale)) for x, y in points]


FREECAD_CMD = {"path": None}   # a test can put its own starter here


def app_folder():
    """The folder of the app, or of the exe when it is frozen."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def find_freecad_cmd():
    """The FreeCAD console program, or None when it is not installed."""
    if FREECAD_CMD["path"]:
        return FREECAD_CMD["path"]
    found = []
    base = app_folder()
    for name in ("FreeCADCmd.exe", "freecadcmd", "FreeCADCmd"):
        for folder in (os.path.join(base, "freecad"),
                       os.path.join(base, "freecad", "bin")):
            candidate = os.path.join(folder, name)
            if os.path.isfile(candidate):
                found.append(candidate)
    for name in ("FreeCADCmd", "freecadcmd"):
        located = shutil.which(name)
        if located:
            found.append(located)
    program_files = [os.environ.get("ProgramFiles"),
                     os.environ.get("ProgramFiles(x86)"),
                     os.environ.get("LOCALAPPDATA")]
    for root in program_files:
        if not root:
            continue
        for version in ("FreeCAD 1.1", "FreeCAD 1.0", "FreeCAD 0.21",
                        "FreeCAD 0.20", "FreeCAD"):
            for tail in (os.path.join("bin", "FreeCADCmd.exe"), "FreeCADCmd.exe"):
                candidate = os.path.join(root, version, tail)
                if os.path.isfile(candidate):
                    found.append(candidate)
    for candidate in ("/usr/bin/FreeCADCmd", "/usr/local/bin/FreeCADCmd",
                      "/Applications/FreeCAD.app/Contents/Resources/bin/FreeCADCmd"):
        if os.path.isfile(candidate):
            found.append(candidate)
    return found[0] if found else None


def freecad_status_text():
    """One line about the engine, for the 3D tab."""
    command = find_freecad_cmd()
    if not command:
        return "FreeCAD engine: not found. Exact Solid asks you to install it."
    path = command[0] if isinstance(command, (list, tuple)) else command
    return "FreeCAD engine: %s" % os.path.basename(str(path))


def find_freecad_gui():
    """The FreeCAD window program, or None when it is not installed."""
    found = []
    base = app_folder()
    for name in ("FreeCAD.exe", "freecad", "FreeCAD"):
        for folder in (os.path.join(base, "freecad"),
                       os.path.join(base, "freecad", "bin")):
            candidate = os.path.join(folder, name)
            if os.path.isfile(candidate):
                found.append(candidate)
    for name in ("FreeCAD", "freecad"):
        located = shutil.which(name)
        if located:
            found.append(located)
    for root in (os.environ.get("ProgramFiles"),
                 os.environ.get("ProgramFiles(x86)"),
                 os.environ.get("LOCALAPPDATA")):
        if not root:
            continue
        for version in ("FreeCAD 1.1", "FreeCAD 1.0", "FreeCAD 0.21",
                        "FreeCAD 0.20", "FreeCAD"):
            for tail in (os.path.join("bin", "FreeCAD.exe"), "FreeCAD.exe"):
                candidate = os.path.join(root, version, tail)
                if os.path.isfile(candidate):
                    found.append(candidate)
    for candidate in ("/usr/bin/freecad", "/usr/local/bin/freecad",
                      "/Applications/FreeCAD.app/Contents/MacOS/FreeCAD"):
        if os.path.isfile(candidate):
            found.append(candidate)
    return found[0] if found else None


def freecad_document_script(scene, fcstd_path):
    """A FreeCAD script that saves the pads and pockets as a FreeCAD document."""
    builder = freecad_build_script(scene, "", "")
    if builder is None:
        return None
    body = builder.split("result.exportStl", 1)[0]
    lines = [body]
    lines.append("doc = App.newDocument('OmniPixel')")
    lines.append("Part.show(result, 'Exact Solid')")
    lines.append("doc.recompute()")
    lines.append("doc.saveAs(%r)" % fcstd_path)
    lines.append("print('saved', doc.FileName)")
    lines.append("")
    return "\n".join(lines)



def freecad_build_script(scene, stl_path, step_path):
    """A FreeCAD script that rebuilds the pads and pockets as one exact solid."""
    items = [obj for obj in scene.objects
             if obj.pad_source and obj.kind == "prism"
             and scene_object_visible(scene, obj)]
    unsupported = [obj for obj in scene.objects
                   if scene_object_visible(scene, obj)
                   and (obj.hole or obj.pad_source)
                   and not (obj.pad_source and obj.kind == "prism")]
    if unsupported or not items or all(obj.hole for obj in items):
        return None
    items.sort(key=lambda obj: bool(obj.hole))
    lines = [
        "# Made by OmniPixel Studio.",
        "import FreeCAD as App",
        "import Part",
        "from FreeCAD import Vector",
        "",
        "stl_path = %r" % stl_path,
        "step_path = %r" % step_path,
        "",
    ]
    for index, obj in enumerate(items):
        depth = max(0.1, float(obj.size[2]))
        half = depth * 0.5
        profile = [(float(x), float(y)) for x, y in (obj.profile or [])]
        if len(profile) < 3:
            return None
        points = ", ".join("Vector(%.6f, %.6f, %.6f)" % (x, y, -half)
                           for x, y in profile)
        first = "Vector(%.6f, %.6f, %.6f)" % (profile[0][0], profile[0][1], -half)
        lines.append("wire_%d = Part.makePolygon([%s, %s])" % (index, points, first))
        lines.append("face_%d = Part.Face(wire_%d)" % (index, index))
        lines.append("solid_%d = face_%d.extrude(Vector(0, 0, %.6f))"
                     % (index, index, depth))
        rx, ry, rz = [float(v) for v in obj.rot]
        if rx:
            lines.append("solid_%d.rotate(Vector(0,0,0), Vector(1,0,0), %.6f)"
                         % (index, rx))
        if ry:
            lines.append("solid_%d.rotate(Vector(0,0,0), Vector(0,1,0), %.6f)"
                         % (index, ry))
        if rz:
            lines.append("solid_%d.rotate(Vector(0,0,0), Vector(0,0,1), %.6f)"
                         % (index, rz))
        lines.append("solid_%d.translate(Vector(%.6f, %.6f, %.6f))"
                     % (index, float(obj.pos[0]), float(obj.pos[1]),
                        float(obj.pos[2])))
        lines.append("cut_%d = %s" % (index, "True" if obj.hole else "False"))
    lines.append("result = None")
    for index in range(len(items)):
        lines.append("if cut_%d:" % index)
        lines.append("    if result is not None:")
        lines.append("        result = result.cut(solid_%d)" % index)
        lines.append("else:")
        lines.append("    result = solid_%d if result is None else result.fuse(solid_%d)"
                     % (index, index))
    lines.extend([
        "if hasattr(result, 'removeSplitter'):",
        "    result = result.removeSplitter()",
        "result.exportStl(stl_path)",
        "try:",
        "    result.exportStep(step_path)",
        "except Exception as exc:",
        "    print('STEP was not saved:', exc)",
        "print('volume', result.Volume)",
        "",
    ])
    return "\n".join(lines)


class Sketch2D:
    """A 2D sketch with constraints that are solved, as in FreeCAD."""

    def __init__(self, plane="xy"):
        self.plane = plane
        self.points = []
        self.lines = []
        self.circles = []
        self.constraints = []
        self.features = []
        self.solved_error = 0.0
        self.dof = 0

    # --- building ---------------------------------------------------------
    def add_point(self, u, v):
        self.points.append([float(u), float(v)])
        return len(self.points) - 1

    def add_line(self, a, b):
        self.lines.append([int(a), int(b)])

    def add_rectangle(self, width, height):
        width, height = max(0.1, float(width)), max(0.1, float(height))
        i0 = self.add_point(0.0, 0.0)
        i1 = self.add_point(width, 0.0)
        i2 = self.add_point(width, height)
        i3 = self.add_point(0.0, height)
        for a, b in ((i0, i1), (i1, i2), (i2, i3), (i3, i0)):
            self.add_line(a, b)
        self.constraints.append({"kind": "fixed", "a": i0,
                                 "value": [0.0, 0.0]})
        for a, b in ((i0, i1), (i3, i2)):
            self.constraints.append({"kind": "horizontal", "a": a, "b": b})
        for a, b in ((i1, i2), (i0, i3)):
            self.constraints.append({"kind": "vertical", "a": a, "b": b})
        self.constraints.append({"kind": "distance", "a": i0, "b": i1,
                                 "value": width})
        self.constraints.append({"kind": "distance", "a": i1, "b": i2,
                                 "value": height})
        return [i0, i1, i2, i3]

    def add_circle(self, radius):
        radius = max(0.1, float(radius))
        centre = self.add_point(0.0, 0.0)
        self.circles.append({"c": centre, "r": radius})
        self.constraints.append({"kind": "fixed", "a": centre,
                                 "value": [0.0, 0.0]})
        self.constraints.append({"kind": "radius", "circle": len(self.circles) - 1,
                                 "value": radius})
        return centre

    def add_polygon(self, sides, radius):
        sides = max(3, int(sides))
        radius = max(0.1, float(radius))
        first = len(self.points)
        for index in range(sides):
            angle = 2.0 * np.pi * index / sides
            point = self.add_point(radius * np.cos(angle), radius * np.sin(angle))
            self.constraints.append({"kind": "fixed", "a": point,
                                     "value": [float(self.points[point][0]),
                                               float(self.points[point][1])]})
        for index in range(sides):
            self.add_line(first + index, first + (index + 1) % sides)
        return list(range(first, first + sides))

    def add_loose_line(self, u1, v1, u2, v2):
        a = self.add_point(u1, v1)
        b = self.add_point(u2, v2)
        self.add_line(a, b)
        return a, b

    def delete_constraint(self, index):
        if 0 <= index < len(self.constraints):
            self.constraints.pop(index)
            return True
        return False

    # --- solving ----------------------------------------------------------
    def variables(self):
        values = []
        for point in self.points:
            values.extend([point[0], point[1]])
        for circle in self.circles:
            values.append(circle["r"])
        return np.array(values, dtype=float)

    def apply(self, values):
        values = np.asarray(values, dtype=float)
        for index in range(len(self.points)):
            self.points[index][0] = float(values[2 * index])
            self.points[index][1] = float(values[2 * index + 1])
        base = 2 * len(self.points)
        for index, circle in enumerate(self.circles):
            circle["r"] = float(values[base + index])

    def residuals(self, values):
        rows = []
        for c in self.constraints:
            kind = c.get("kind")
            if kind == "fixed":
                a = int(c["a"])
                x, y = c.get("value", [0.0, 0.0])
                rows.append(values[2 * a] - float(x))
                rows.append(values[2 * a + 1] - float(y))
            elif kind in ("horizontal", "vertical"):
                a, b = int(c["a"]), int(c["b"])
                axis = 1 if kind == "horizontal" else 0
                rows.append(values[2 * a + axis] - values[2 * b + axis])
            elif kind == "distance":
                a, b = int(c["a"]), int(c["b"])
                dx = values[2 * a] - values[2 * b]
                dy = values[2 * a + 1] - values[2 * b + 1]
                rows.append(np.hypot(dx, dy) - float(c.get("value", 0.0)))
            elif kind == "radius":
                base = 2 * len(self.points)
                rows.append(values[base + int(c["circle"])] - float(c.get("value", 0.0)))
        return np.array(rows, dtype=float)

    def solve(self, iterations=60):
        """Least-squares solve of the constraints. Returns the degrees of freedom."""
        values = self.variables()
        error = 0.0
        jacobian = None
        for _ in range(iterations):
            f = self.residuals(values)
            if f.size == 0:
                error = 0.0
                jacobian = np.zeros((0, values.size))
                break
            error = float(np.abs(f).max())
            if error < 1e-9:
                jacobian = self._jacobian(values)
                break
            jacobian = self._jacobian(values)
            step, *_ = np.linalg.lstsq(jacobian, -f, rcond=None)
            values = values + step
        self.apply(values)
        final = self.residuals(self.variables())
        self.solved_error = float(np.abs(final).max()) if final.size else 0.0
        if jacobian is None:
            jacobian = self._jacobian(values)
        self.dof = max(0, values.size - int(np.linalg.matrix_rank(jacobian)))
        return self.dof

    def _jacobian(self, values):
        step = 1e-6
        base = self.residuals(values)
        jacobian = np.zeros((base.size, values.size))
        for index in range(values.size):
            moved = values.copy()
            moved[index] += step
            jacobian[:, index] = (self.residuals(moved) - base) / step
        return jacobian

    # --- outline ----------------------------------------------------------
    def outline(self):
        """The closed outline of the sketch, as [[u, v], ...]."""
        if self.circles:
            circle = self.circles[0]
            centre = self.points[int(circle["c"])]
            radius = float(circle["r"])
            return [[float(centre[0] + radius * np.cos(2.0 * np.pi * i / 48)),
                     float(centre[1] + radius * np.sin(2.0 * np.pi * i / 48))]
                    for i in range(48)]
        if len(self.lines) < 3:
            return None
        order = [int(self.lines[0][0]), int(self.lines[0][1])]
        used = {0}
        while len(order) < len(self.lines) + 1:
            last = order[-1]
            found = False
            for index, (a, b) in enumerate(self.lines):
                if index in used:
                    continue
                if a == last:
                    order.append(int(b))
                    used.add(index)
                    found = True
                    break
                if b == last:
                    order.append(int(a))
                    used.add(index)
                    found = True
                    break
            if not found:
                break
        if len(order) < 4 or order[0] != order[-1]:
            return None
        return [[float(self.points[i][0]), float(self.points[i][1])]
                for i in order[:-1]]

    # --- files ------------------------------------------------------------
    def to_dict(self):
        return {"plane": self.plane,
                "points": [[float(u), float(v)] for u, v in self.points],
                "lines": [[int(a), int(b)] for a, b in self.lines],
                "circles": [{"c": int(c["c"]), "r": float(c["r"])}
                            for c in self.circles],
                "constraints": [dict(c) for c in self.constraints],
                "features": [dict(f) for f in self.features]}

    @classmethod
    def from_dict(cls, data):
        sketch = cls("xy")
        if not isinstance(data, dict):
            return sketch
        sketch.plane = str(data.get("plane", "xy"))
        for point in data.get("points", []):
            try:
                sketch.points.append([float(point[0]), float(point[1])])
            except (TypeError, ValueError, IndexError):
                continue
        for line in data.get("lines", []):
            try:
                sketch.lines.append([int(line[0]), int(line[1])])
            except (TypeError, ValueError, IndexError):
                continue
        for circle in data.get("circles", []):
            try:
                sketch.circles.append({"c": int(circle["c"]),
                                       "r": max(0.1, float(circle["r"]))})
            except (TypeError, ValueError, KeyError):
                continue
        for constraint in data.get("constraints", []):
            if isinstance(constraint, dict) and constraint.get("kind"):
                sketch.constraints.append(dict(constraint))
        for feature in data.get("features", []):
            if isinstance(feature, dict):
                sketch.features.append(dict(feature))
        saved_points = [[p[0], p[1]] for p in sketch.points]
        sketch.solve()
        sketch.points = saved_points
        return sketch


CONSTRAINT_NAMES = {
    "fixed": "Fixed",
    "horizontal": "Horizontal",
    "vertical": "Vertical",
    "distance": "Distance",
    "radius": "Radius",
}


def constraint_text(constraint):
    kind = CONSTRAINT_NAMES.get(constraint.get("kind"), constraint.get("kind"))
    value = constraint.get("value")
    if constraint.get("kind") == "fixed":
        return kind
    if isinstance(value, (int, float)):
        return "%s %g mm" % (kind, float(value))
    return str(kind)


def sketch_plane_map(plane):
    """Sketch (u, v, w) to world (x, y, z) for the three planes."""
    if plane == "xz":
        return lambda u, v, w: (u, w, v)
    if plane == "yz":
        return lambda u, v, w: (w, u, v)
    return lambda u, v, w: (u, v, w)


def feature_volume(obj):
    """The volume of a pad or a pocket, in mm3."""
    try:
        verts, faces = object_local_mesh(obj)
        volume = mesh_volume(np.asarray(verts)[np.asarray(faces)])
    except Exception:
        return 0.0
    return volume if volume > 1e-6 else 0.0


def mesh_volume(mesh):
    """The volume inside a closed triangle mesh, in mm3."""
    if mesh is None or len(mesh) == 0:
        return 0.0
    tris = np.asarray(mesh, dtype=float)
    a = tris[:, 0]
    b = tris[:, 1] - a
    c = tris[:, 2] - a
    return float(abs(np.einsum("ij,ij->i", np.cross(b, c), a).sum()) / 6.0)


class Obj3D:
    """One solid or hole. All numbers are millimetres."""

    def __init__(self, kind, name):
        self.kind = kind
        self.name = name
        self.pos = [0.0, 0.0, 10.0]
        self.rot = [0.0, 0.0, 0.0]
        self.size = [20.0, 20.0, 20.0]
        self.hole = False
        self.visible = True
        self.color = SHAPE_COLORS.get(kind, "#e5e7eb")
        self.fillet = 0.0
        self.chamfer = 0.0
        self.shell = 0.0
        self.thread = 0.0
        self.thread_depth = 0.0
        self.profile = None
        self.mesh = None
        self.assembly = None
        self.equal_sides = False
        self.sketch = None
        self.pad_source = None
        self.pad_depth = 0.0

    # --- position ---------------------------------------------------------
    def matrix(self):
        rx, ry, rz = [np.radians(float(a)) for a in self.rot]
        cx, sx = np.cos(rx), np.sin(rx)
        cy, sy = np.cos(ry), np.sin(ry)
        cz, sz = np.cos(rz), np.sin(rz)
        mx = np.array([[1.0, 0.0, 0.0], [0.0, cx, -sx], [0.0, sx, cx]])
        my = np.array([[cy, 0.0, sy], [0.0, 1.0, 0.0], [-sy, 0.0, cy]])
        mz = np.array([[cz, -sz, 0.0], [sz, cz, 0.0], [0.0, 0.0, 1.0]])
        return mz @ my @ mx

    def world_points(self, local):
        local = np.asarray(local, dtype=float)
        if local.size == 0:
            return local.reshape(0, 3)
        return local @ self.matrix().T + np.array(self.pos)

    def local_points(self, world):
        return (world - np.array(self.pos)) @ self.matrix()

    def contains(self, points):
        if self.kind == "mesh":
            return np.zeros(len(points), dtype=bool)
        return object_local_contains(self, self.local_points(points))

    # --- files ------------------------------------------------------------
    def to_dict(self):
        mesh = None
        if self.mesh is not None:
            mesh = [[[float(v) for v in point] for point in tri]
                    for tri in np.asarray(self.mesh).reshape(-1, 3, 3)]
        return {
            "kind": self.kind, "name": self.name,
            "pos": [float(v) for v in self.pos],
            "rot": [float(v) for v in self.rot],
            "size": [float(v) for v in self.size],
            "hole": bool(self.hole), "visible": bool(self.visible),
            "color": self.color, "fillet": float(self.fillet),
            "chamfer": float(self.chamfer), "shell": float(self.shell),
            "thread": float(self.thread), "thread_depth": float(self.thread_depth),
            "profile": [[float(x), float(y)] for x, y in self.profile]
            if self.profile else None,
            "mesh": mesh,
            "assembly": self.assembly,
            "equal_sides": bool(self.equal_sides),
            "sketch": self.sketch.to_dict() if self.sketch is not None else None,
            "pad_source": self.pad_source,
            "pad_depth": float(self.pad_depth),
        }

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict):
            data = {}
        obj = cls(str(data.get("kind", "box")), str(data.get("name", "Shape")))
        obj.pos = _three_floats(data.get("pos"), obj.pos)
        obj.rot = _three_floats(data.get("rot"), obj.rot)
        obj.size = [max(0.1, v) for v in _three_floats(data.get("size"), obj.size)]
        obj.hole = bool(data.get("hole", False))
        obj.visible = bool(data.get("visible", True))
        obj.color = str(data.get("color", SHAPE_COLORS.get(obj.kind, "#e5e7eb")))
        for key in ("fillet", "chamfer", "shell", "thread", "thread_depth"):
            try:
                setattr(obj, key, max(0.0, float(data.get(key, 0.0))))
            except (TypeError, ValueError):
                setattr(obj, key, 0.0)
        profile = data.get("profile")
        if isinstance(profile, (list, tuple)):
            points = []
            for item in profile:
                try:
                    points.append((float(item[0]), float(item[1])))
                except (TypeError, ValueError, IndexError, KeyError):
                    continue
            if len(points) >= 3:
                obj.profile = points
        mesh = data.get("mesh")
        if isinstance(mesh, np.ndarray) or mesh:
            try:
                array = np.asarray(mesh, dtype=float)
                if array.size and array.size % 9 == 0:
                    obj.mesh = array.reshape(-1, 3, 3)
            except (TypeError, ValueError):
                obj.mesh = None
        name = data.get("assembly")
        obj.assembly = str(name) if name else None
        obj.equal_sides = bool(data.get("equal_sides", False))
        if data.get("sketch") is not None:
            obj.sketch = Sketch2D.from_dict(data.get("sketch"))
        source = data.get("pad_source")
        obj.pad_source = str(source) if source else None
        try:
            obj.pad_depth = max(0.0, float(data.get("pad_depth", 0.0)))
        except (TypeError, ValueError):
            obj.pad_depth = 0.0
        return obj


class Scene3D:
    """A 3D design with its own undo history."""

    def __init__(self):
        self.objects = []
        self.selected = -1
        self.snap = 1.0
        self.version = 0
        self.counters = {}
        self.undo_stack = []
        self.redo_stack = []
        self._last_push = 0.0
        self.assemblies = {}

    # --- history ----------------------------------------------------------
    def snapshot(self):
        """A copy for undo. Meshes are shared, not copied, to keep it small."""
        data = self.to_dict()
        for record, obj in zip(data["objects"], self.objects):
            if obj.mesh is not None:
                record["mesh"] = obj.mesh
        return data

    def restore(self, data):
        self.snap = float(data.get("snap", 1.0))
        self.assemblies = _read_assemblies(data.get("assemblies"))
        self.objects = [Obj3D.from_dict(item) for item in data.get("objects", [])
                        if isinstance(item, dict)]
        self.selected = int(data.get("selected", -1))
        self.counters = {}
        for obj in self.objects:
            key = obj.kind.capitalize()
            self.counters[key] = self.counters.get(key, 0) + 1
        self.version += 1

    def begin(self, merge=False):
        """Remember the scene before a change. Close calls merge into one step."""
        now = time.time()
        if merge and (now - self._last_push) < 0.7 and self.undo_stack:
            self._last_push = now
            return
        self.undo_stack.append(self.snapshot())
        del self.undo_stack[:-80]
        self.redo_stack = []
        self._last_push = now

    def undo(self):
        if not self.undo_stack:
            return False
        self.redo_stack.append(self.snapshot())
        self.restore(self.undo_stack.pop())
        return True

    def redo(self):
        if not self.redo_stack:
            return False
        self.undo_stack.append(self.snapshot())
        self.restore(self.redo_stack.pop())
        return True

    # --- contents ---------------------------------------------------------
    def touch(self):
        self.version += 1

    def next_name(self, label):
        count = self.counters.get(label, 0) + 1
        self.counters[label] = count
        return f"{label} {count}"

    def add(self, kind, label):
        obj = Obj3D(kind, self.next_name(label))
        obj.pos = [0.0, 0.0, obj.size[2] * 0.5]
        self.objects.append(obj)
        self.selected = len(self.objects) - 1
        self.touch()
        return obj

    def current(self):
        if 0 <= self.selected < len(self.objects):
            return self.objects[self.selected]
        return None

    def remove(self, index):
        if 0 <= index < len(self.objects):
            self.objects.pop(index)
            self.selected = min(index, len(self.objects) - 1)
            self.touch()

    def total_faces(self):
        total = 0
        for obj in self.objects:
            if not scene_object_visible(self, obj):
                continue
            if obj.kind == "mesh" and obj.mesh is not None:
                total += len(obj.mesh)
            else:
                total += len(object_local_mesh(obj)[1])
        return total

    # --- files ------------------------------------------------------------
    def to_dict(self):
        return {"version": 2, "snap": float(self.snap),
                "selected": int(self.selected),
                "assemblies": {name: {
                    "visible": bool(info.get("visible", True)),
                    "rot": _three_floats(info.get("rot"), [0.0, 0.0, 0.0]),
                    "empty": bool(info.get("empty", False))}
                    for name, info in self.assemblies.items()},
                "objects": [obj.to_dict() for obj in self.objects]}

    @classmethod
    def from_dict(cls, data):
        scene = cls()
        if not isinstance(data, dict):
            return scene
        scene.snap = float(data.get("snap", 1.0))
        scene.assemblies = _read_assemblies(data.get("assemblies"))
        scene.objects = [Obj3D.from_dict(item) for item in data.get("objects", [])
                         if isinstance(item, dict)]
        scene.selected = min(int(data.get("selected", -1)), len(scene.objects) - 1)
        for obj in scene.objects:
            key = obj.kind.capitalize()
            scene.counters[key] = scene.counters.get(key, 0) + 1
            if obj.assembly and obj.assembly not in scene.assemblies:
                scene.assemblies[obj.assembly] = {"visible": True}
        scene.version += 1
        return scene

    def group(self, indices, name):
        """Put these shapes into one named assembly."""
        for index in indices:
            if 0 <= index < len(self.objects):
                self.objects[index].assembly = name
        info = self.assemblies.setdefault(
            name, {"visible": True, "rot": [0.0, 0.0, 0.0]})
        info.pop("empty", None)
        self.touch()

    def ungroup(self, name):
        """Take the shapes out of an assembly. They stay on the floor."""
        for obj in self.objects:
            if obj.assembly == name:
                obj.assembly = None
        self.assemblies.pop(name, None)
        self.touch()

    def set_assembly_visible(self, name, shown):
        if name in self.assemblies:
            self.assemblies[name]["visible"] = bool(shown)
            self.touch()

    def assembly_members(self, name):
        return [obj for obj in self.objects if obj.assembly == name]


def _read_assemblies(value):
    """Safe reading of the assembly table from a project file."""
    result = {}
    if isinstance(value, dict):
        for name, info in value.items():
            shown = True
            turn = [0.0, 0.0, 0.0]
            if isinstance(info, dict):
                shown = bool(info.get("visible", True))
                turn = _three_floats(info.get("rot"), turn)
            info_empty = bool(info.get("empty", False)) if isinstance(info, dict) else False
            result[str(name)] = {"visible": shown, "rot": turn, "empty": info_empty}
    return result


def rotate_point_about(point, pivot, degrees):
    """Turn a point around a pivot, by X, then Y, then Z degrees."""
    p = np.asarray(point, dtype=float) - np.asarray(pivot, dtype=float)
    rx, ry, rz = (np.radians(float(a)) for a in degrees)
    if abs(rx) > 1e-12:
        cos, sin = np.cos(rx), np.sin(rx)
        p = np.array([p[0], p[1] * cos - p[2] * sin, p[1] * sin + p[2] * cos])
    if abs(ry) > 1e-12:
        cos, sin = np.cos(ry), np.sin(ry)
        p = np.array([p[0] * cos + p[2] * sin, p[1], -p[0] * sin + p[2] * cos])
    if abs(rz) > 1e-12:
        cos, sin = np.cos(rz), np.sin(rz)
        p = np.array([p[0] * cos - p[1] * sin, p[0] * sin + p[1] * cos, p[2]])
    return [float(v) for v in p + np.asarray(pivot, dtype=float)]


def scene_object_visible(scene, obj):
    """False when the shape or its whole assembly is hidden."""
    if not obj.visible:
        return False
    if obj.assembly:
        info = scene.assemblies.get(obj.assembly)
        if info is not None and not info.get("visible", True):
            return False
    return True


def scale_mesh_object(obj, old_size, new_size):
    """Scale the triangles of a mesh shape, so its size numbers stay true."""
    if obj.kind != "mesh" or obj.mesh is None:
        return
    factors = np.array([float(new_size[i]) / max(1e-6, float(old_size[i]))
                        for i in range(3)])
    if float(np.abs(factors - 1.0).max()) > 1e-9:
        obj.mesh = np.asarray(obj.mesh, dtype=float) * factors


def object_bounds(obj):
    """The lowest and highest corners of the size box, in world space."""
    half = np.asarray(obj.size, dtype=float) * 0.5
    corners = np.array([[sx * half[0], sy * half[1], sz * half[2]]
                        for sx in (-1.0, 1.0) for sy in (-1.0, 1.0)
                        for sz in (-1.0, 1.0)])
    world = obj.world_points(corners)
    return world.min(axis=0), world.max(axis=0)


def fit_mesh_bounds(array, low, high):
    """Stretch a cut mesh so its corners match the solid it came from."""
    points = np.asarray(array, dtype=float).reshape(-1, 3)
    cur_low = points.min(axis=0)
    cur_high = points.max(axis=0)
    span = np.maximum(cur_high - cur_low, 1e-9)
    factor = (np.asarray(high) - np.asarray(low)) / span
    if float(np.abs(factor - 1.0).max()) > 0.2:
        return array
    moved = (points - cur_low) * factor + np.asarray(low)
    return moved.reshape(np.asarray(array).shape)


def object_bottom(obj):
    """The base of the shape, in millimetres above the work plane."""
    half = np.asarray(obj.size, dtype=float) * 0.5
    corners = np.array([[sx * half[0], sy * half[1], sz * half[2]]
                        for sx in (-1.0, 1.0) for sy in (-1.0, 1.0)
                        for sz in (-1.0, 1.0)])
    return float(obj.world_points(corners)[:, 2].min())


def set_object_bottom(obj, value):
    """Put the base of the shape at this height above the work plane."""
    obj.pos[2] = float(obj.pos[2]) + (float(value) - object_bottom(obj))


def object_draw_parts(obj):
    """Coloured parts of one object for the viewport."""
    verts, faces = object_local_mesh(obj)
    parts = [(obj.world_points(verts), faces, obj.color)]
    if float(getattr(obj, "shell", 0.0) or 0.0) > 0.0 and obj.kind != "mesh":
        inner_verts, inner_faces = object_local_mesh(obj, inner=True)
        parts.append((obj.world_points(inner_verts), inner_faces[:, ::-1], "#64748b"))
    return parts


def voxel_surface_triangles(solid, lo, hi):
    """Outer faces of a filled box grid, as one triangle list."""
    counts = solid.shape
    span = np.array([hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]], dtype=float)
    step = np.where(span > 1e-9, span / np.maximum(1, np.array(counts) - 1), 1.0)
    origin = np.array([lo[0], lo[1], lo[2]], dtype=float)
    tris = []
    for axis in range(3):
        for side in (1, -1):
            neighbour = np.zeros_like(solid)
            src = [slice(None)] * 3
            dst = [slice(None)] * 3
            if side > 0:
                src[axis] = slice(1, None)
                dst[axis] = slice(0, -1)
            else:
                src[axis] = slice(0, -1)
                dst[axis] = slice(1, None)
            neighbour[tuple(dst)] = solid[tuple(src)]
            cells = np.argwhere(solid & ~neighbour)
            if not len(cells):
                continue
            # Pick the two other axes so that du cross dv points outwards.
            u_axis, v_axis = ((1, 2), (2, 0), (0, 1))[axis]
            offset = np.zeros(3)
            offset[axis] = step[axis] * 0.5 * (1 if side > 0 else -1)
            du = np.zeros(3)
            dv = np.zeros(3)
            du[u_axis] = step[u_axis] * 0.5
            dv[v_axis] = step[v_axis] * 0.5
            for cell in cells:
                centre = origin + step * cell + offset
                p0 = centre - du - dv
                p1 = centre + du - dv
                p2 = centre + du + dv
                p3 = centre - du + dv
                if side < 0:
                    p1, p3 = p3, p1
                tris.append((p0, p1, p2))
                tris.append((p0, p2, p3))
    return tris


def build_solid_mesh(scene, resolution=72):
    """One watertight mesh of every solid, with every hole cut out of it."""
    objects = [o for o in scene.objects
               if scene_object_visible(scene, o) and o.kind != "mesh"]
    # Meshes, from a file or from Combine, are already surfaces: copy them in.
    extra = []
    for obj in scene.objects:
        if (obj.kind == "mesh" and scene_object_visible(scene, obj)
                and obj.mesh is not None and len(obj.mesh)):
            extra.extend(np.asarray(obj.mesh, dtype=float).tolist())
    if not objects:
        return extra or None
    corners = []
    for obj in objects:
        local = np.array([[x, y, z] for x in (-0.5, 0.5)
                          for y in (-0.5, 0.5) for z in (-0.5, 0.5)])
        local = local * np.array(obj.size)
        corners.append(obj.world_points(local))
    corners = np.vstack(corners)
    lo = corners.min(axis=0) - 1.0
    hi = corners.max(axis=0) + 1.0
    span = np.maximum(hi - lo, 0.001)
    counts = np.maximum(12, np.round(resolution * span / span.max()).astype(int))
    axes = [np.linspace(lo[a], hi[a], int(counts[a])) for a in range(3)]
    grid = np.stack(np.meshgrid(*axes, indexing="ij"), axis=-1).reshape(-1, 3)
    solid = np.zeros(len(grid), dtype=bool)
    holes = np.zeros(len(grid), dtype=bool)
    for obj in objects:
        inside = obj.contains(grid)
        if obj.hole:
            holes |= inside
        else:
            solid |= inside
    solid &= ~holes
    if not solid.any():
        return extra or None
    solid = solid.reshape(tuple(int(c) for c in counts))
    triangles = list(voxel_surface_triangles(solid, lo, hi))
    if extra:
        triangles.extend(extra)
    return triangles


# How many triangles the 3D view draws in one pass.
DRAW_TRIANGLE_LIMIT = 24000


def combine_objects(objects, resolution=48):
    """One triangle mesh of the solid shapes, with the hole shapes cut away."""
    scene = Scene3D()
    for obj in objects:
        if not obj.visible:
            continue
        if obj.kind == "mesh" and obj.hole:
            continue  # a mesh cannot cut; it has no inside test
        copy = Obj3D.from_dict(obj.to_dict())
        copy.visible = True
        copy.assembly = None
        scene.objects.append(copy)
    return build_solid_mesh(scene, resolution=resolution)


class NavCube(QWidget):
    """The small cube in the corner of the view, as in FreeCAD."""

    def __init__(self, editor, parent):
        super().__init__(parent)
        self.editor = editor
        self.setFixedSize(96, 96)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Press a side to look from that side")

    def faces(self):
        return (("Top", [(48, 4), (92, 28), (48, 52), (4, 28)], 0.0, 89.0),
                ("Front", [(4, 30), (46, 54), (46, 94), (4, 70)], 0.0, 0.0),
                ("Right", [(92, 30), (50, 54), (50, 94), (92, 70)], -90.0, 0.0))

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor("#3f3f46"), 1))
        for label, points, _yaw, _pitch in self.faces():
            polygon = QPolygonF([QPointF(float(x), float(y)) for x, y in points])
            painter.setBrush(QBrush(QColor("#1f2937")))
            painter.drawPolygon(polygon)
            painter.setPen(QPen(QColor("#e5e7eb")))
            painter.drawText(polygon.boundingRect(), Qt.AlignmentFlag.AlignCenter,
                             label)
            painter.setPen(QPen(QColor("#3f3f46"), 1))

    def mousePressEvent(self, event):
        point = event.position()
        for label, points, yaw, pitch in self.faces():
            polygon = QPolygonF([QPointF(float(x), float(y)) for x, y in points])
            if polygon.containsPoint(point, Qt.FillRule.WindingFill):
                self.editor.look(yaw, pitch)
                return
        self.editor.look(-38.0, 24.0)


class Viewport3D(QWidget):
    """A software 3D view: orbit, pan, zoom, flat shading, click to select."""

    picked = pyqtSignal()

    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.setMinimumSize(220, 180)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.yaw = -38.0
        self.pitch = 24.0
        self.distance = 240.0
        self.target = np.array([0.0, 0.0, 10.0])
        self._drag = ""
        self._last = None
        self._last_move = 0
        self._cache_key = None
        self._items = []
        self._scale_centre = (0.0, 0.0)
        self._scale_start = 10.0

    @property
    def scene(self):
        return self.editor.scene

    def camera(self):
        cy, sy = np.cos(np.radians(self.yaw)), np.sin(np.radians(self.yaw))
        cp, sp = np.cos(np.radians(self.pitch)), np.sin(np.radians(self.pitch))
        offset = np.array([cp * sy, -cp * cy, sp]) * self.distance
        eye = self.target + offset
        forward = self.target - eye
        forward = forward / max(1e-9, np.linalg.norm(forward))
        up_hint = np.array([0.0, 0.0, 1.0])
        right = np.cross(forward, up_hint)
        if np.linalg.norm(right) < 1e-6:
            right = np.array([1.0, 0.0, 0.0])
        right = right / np.linalg.norm(right)
        up = np.cross(right, forward)
        return eye, right, up, forward

    def project(self, points, eye, right, up, forward):
        local = np.asarray(points, dtype=float) - eye
        x = local @ right
        y = local @ up
        z = local @ forward
        scale = 0.9 * min(self.width(), self.height())
        z = np.where(z < 1.0, 1.0, z)
        sx = self.width() * 0.5 + scale * x / z
        sy = self.height() * 0.5 - scale * y / z
        return np.stack([sx, sy], axis=-1), z

    def refresh_items(self):
        scene = self.scene
        key = (scene.version, self.width(), self.height())
        if key == self._cache_key:
            return
        self._cache_key = key
        items = []
        for index, obj in enumerate(scene.objects):
            if not scene_object_visible(scene, obj):
                continue
            for verts, faces, colour in object_draw_parts(obj):
                for face in faces:
                    items.append((verts[list(face)], colour, obj.hole, index))
        self._items = items

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), QColor("#141417"))
        eye, right, up, forward = self.camera()
        self._draw_grid(painter, eye, right, up, forward)
        self.refresh_items()
        light_dir = np.array([-0.45, -0.5, 0.74])
        items = self._items
        solids = []
        holes = []
        shades = []
        screen = None
        if items:
            # Project every triangle in one vectorised pass. Big meshes stay quick.
            triangles = np.array([item[0] for item in items], dtype=float)
            points, depth = self.project(triangles.reshape(-1, 3), eye, right, up,
                                         forward)
            screen = points.reshape(-1, 3, 2)
            depth = depth.reshape(-1, 3)
            kept = depth.min(axis=1) > 1.01
            normals = np.cross(triangles[:, 1] - triangles[:, 0],
                               triangles[:, 2] - triangles[:, 0])
            lengths = np.linalg.norm(normals, axis=1)
            safe = np.where(lengths > 1e-9, lengths, 1.0)
            dot = np.abs((normals / safe[:, None] * light_dir).sum(axis=1))
            shades = np.where(lengths > 1e-9, 0.5 + 0.5 * dot, 0.62)
            order = np.argsort(-depth.mean(axis=1))
            solids = [int(i) for i in order if kept[i] and not items[i][2]]
            holes = [int(i) for i in order if kept[i] and items[i][2]]
        cut_short = len(solids) + len(holes) > DRAW_TRIANGLE_LIMIT
        for index in (solids + holes)[:DRAW_TRIANGLE_LIMIT]:
            pts = screen[index]
            colour, hole = items[index][1], items[index][2]
            shade = float(shades[index])
            base = QColor("#ef4444" if hole else colour)
            base = base.lighter(int(100 * shade))
            if hole:
                base.setAlpha(70)
            painter.setBrush(QBrush(base))
            if hole:
                painter.setPen(QPen(QColor("#ef4444"), 0.8))
            elif len(items) > 700:
                # A dense mesh reads better without a line on every triangle.
                painter.setPen(Qt.PenStyle.NoPen)
            else:
                painter.setPen(QPen(QColor("#0b0b0e"), 0.6))
            painter.drawPolygon(QPolygonF([QPointF(float(p[0]), float(p[1])) for p in pts]))
        # Sketches show as green outlines, as they do in FreeCAD.
        for obj in self.editor.scene.objects:
            if obj.kind != "sketch" or obj.sketch is None:
                continue
            if not scene_object_visible(self.editor.scene, obj):
                continue
            outline = obj.sketch.outline()
            if not outline:
                continue
            to_world = sketch_plane_map(obj.sketch.plane)
            loop = np.array([to_world(u, v, 0.0) for u, v in outline], dtype=float)
            pts, depth = self.project(loop, eye, right, up, forward)
            if float(depth.min()) <= 1.01:
                continue
            painter.setPen(QPen(QColor("#4ade80"), 2))
            path = QPainterPath()
            path.moveTo(float(pts[0][0]), float(pts[0][1]))
            for point in pts[1:]:
                path.lineTo(float(point[0]), float(point[1]))
            path.closeSubpath()
            painter.drawPath(path)

        handle = self.handle_rect()
        if handle is not None:
            painter.setPen(QPen(QColor("#ffffff"), 1))
            painter.setBrush(QBrush(QColor("#22c55e")))
            painter.drawRect(handle)
        # FreeCAD keeps the view clear. The help text sits on the view's
        # tooltip and in the Help menu instead.
        if cut_short:
            painter.drawText(12, self.height() - 12,
                             f"Large mesh: the view shows {DRAW_TRIANGLE_LIMIT} triangles.")
        painter.end()

    def _draw_grid(self, painter, eye, right, up, forward):
        step = 10.0
        extent = 100.0
        painter.setPen(QPen(QColor("#26262c"), 1))
        lines = []
        value = -extent
        while value <= extent + 0.1:
            lines.append(([value, -extent, 0.0], [value, extent, 0.0]))
            lines.append(([-extent, value, 0.0], [extent, value, 0.0]))
            value += step
        for a, b in lines:
            pts, depth = self.project(np.array([a, b]), eye, right, up, forward)
            if float(depth.min()) <= 1.01:
                continue
            painter.drawLine(QPointF(float(pts[0][0]), float(pts[0][1])),
                             QPointF(float(pts[1][0]), float(pts[1][1])))
        axes = [([0, 0, 0], [40, 0, 0], "#ef4444"),
                ([0, 0, 0], [0, 40, 0], "#22c55e"),
                ([0, 0, 0], [0, 0, 40], "#3b82f6")]
        for a, b, colour in axes:
            pts, depth = self.project(np.array([a, b]), eye, right, up, forward)
            if float(depth.min()) <= 1.01:
                continue
            painter.setPen(QPen(QColor(colour), 2))
            painter.drawLine(QPointF(float(pts[0][0]), float(pts[0][1])),
                             QPointF(float(pts[1][0]), float(pts[1][1])))

    def selection_screen_box(self):
        """The screen box around the picked shape or group, or None."""
        indices = set(self.editor.selection_indices())
        if not indices:
            return None
        eye, right, up, forward = self.camera()
        boxes = []
        for tri, _colour, _hole, index in self._items:
            if index in indices:
                pts, depth = self.project(tri, eye, right, up, forward)
                if float(depth.min()) > 1.01:
                    boxes.append(pts)
        if not boxes:
            return None
        points = np.vstack(boxes)
        return points.min(axis=0), points.max(axis=0)

    def handle_rect(self):
        """The green resize square, at the lower right of the selection box."""
        box = self.selection_screen_box()
        if box is None:
            return None
        low, high = box
        return QRectF(float(high[0]) + 6.0, float(high[1]) + 6.0, 14.0, 14.0)

    def mousePressEvent(self, event):
        self._last = event.position()
        self._last_move = 0
        if event.button() == Qt.MouseButton.LeftButton:
            self.refresh_items()
            handle = self.handle_rect()
            if handle is not None and handle.contains(event.position()):
                box = self.selection_screen_box()
                centre = ((float(box[0][0]) + float(box[1][0])) * 0.5,
                          (float(box[0][1]) + float(box[1][1])) * 0.5)
                self._scale_centre = centre
                self._scale_start = max(10.0, float(np.hypot(event.position().x() - centre[0],
                                                            event.position().y() - centre[1])))
                self.editor.begin_mouse_edit()
                self._drag = "scale"
                return
            index = self.object_at(event.position())
            if index is not None:
                obj = self.scene.objects[index]
                # Dragging a part of the picked body keeps the body picked.
                if not (self.editor.selected_group
                        and obj.assembly == self.editor.selected_group):
                    self.editor.select_index(index)
                self.editor.begin_mouse_edit()
                self._drag = "shape"
                return
            self._drag = "turn"
        elif event.button() in (Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton):
            self._drag = "move"

    def mouseMoveEvent(self, event):
        if self._last is None:
            return
        delta = event.position() - self._last
        self._last = event.position()
        self._last_move += abs(delta.x()) + abs(delta.y())
        if self._drag == "turn":
            self.yaw += delta.x() * 0.4
            self.pitch = max(-89.0, min(89.0, self.pitch + delta.y() * 0.3))
            self.update()
        elif self._drag == "move":
            eye, right, up, forward = self.camera()
            scale = self.distance / max(120.0, min(self.width(), self.height()))
            self.target = self.target - right * delta.x() * scale + up * delta.y() * scale
            self.update()
        elif self._drag == "shape":
            eye, right, up, forward = self.camera()
            scale = self.distance / max(120.0, min(self.width(), self.height()))
            step = right * delta.x() * scale - up * delta.y() * scale
            self.editor.drag_move(step)
        elif self._drag == "scale":
            cx, cy = self._scale_centre
            now = max(10.0, float(np.hypot(event.position().x() - cx,
                                           event.position().y() - cy)))
            self.editor.drag_scale(now / self._scale_start, self.editor.resize_axis())

    def mouseReleaseEvent(self, event):
        if self._drag in ("shape", "scale"):
            self.editor.end_mouse_edit()
        elif self._drag == "turn" and self._last_move < 4:
            self.pick_at(event.position())
        self._drag = ""
        self._last = None

    def wheelEvent(self, event):
        factor = 0.9 if event.angleDelta().y() > 0 else 1.1
        self.distance = max(20.0, min(6000.0, self.distance * factor))
        self.update()

    def pick_at(self, position):
        index = self.object_at(position)
        self.scene.selected = -1 if index is None else index
        self.picked.emit()
        self.update()

    def object_at(self, position):
        """The index of the shape under this point, or None."""
        self.refresh_items()
        eye, right, up, forward = self.camera()
        best = None
        best_depth = 1e18
        point = np.array([position.x(), position.y()])
        for tri, _colour, _hole, index in self._items:
            pts, depth = self.project(tri, eye, right, up, forward)
            if float(depth.min()) <= 1.01:
                continue
            area = ((pts[1][0] - pts[0][0]) * (pts[2][1] - pts[0][1]) -
                    (pts[2][0] - pts[0][0]) * (pts[1][1] - pts[0][1]))
            if abs(area) < 1e-6:
                continue
            w1 = ((pts[1][0] - point[0]) * (pts[2][1] - point[1]) -
                  (pts[2][0] - point[0]) * (pts[1][1] - point[1])) / area
            w2 = ((pts[2][0] - point[0]) * (pts[0][1] - point[1]) -
                  (pts[0][0] - point[0]) * (pts[2][1] - point[1])) / area
            w3 = 1.0 - w1 - w2
            if w1 >= 0 and w2 >= 0 and w3 >= 0 and float(depth.mean()) < best_depth:
                best_depth = float(depth.mean())
                best = index
        return best


# --- the FreeCAD start page ----------------------------------------------
CAD_SUFFIXES = (".stl", ".obj", ".step", ".stp", ".fcstd", ".iges", ".igs")

START_NEW_FILES = (
    ("body", "Parametric Body", "Creates a body with the Part Design workbench",
     "body"),
    ("assembly", "Assembly", "Creates an assembly project", "assembly"),
    ("draft", "2D Draft", "Creates a 2D draft document", "draft"),
    ("bim", "BIM/Architecture", "Creates an architectural project", "bim"),
    ("empty", "Empty File", "Creates a new empty FreeCAD file", "page"),
    ("open", "Open File", "Opens an existing CAD file or 3D model", "open"),
)

START_EXAMPLES = (
    ("Block with Hole", "60 x 40 x 20 block, 12 mm hole", "block_hole"),
    ("Plate with Boss", "A plate with a raised pad", "plate_boss"),
    ("Two Bodies", "A box and a cylinder", "two_bodies"),
    ("Round Flange", "A flange with a shaft", "flange"),
    ("Cone and Ring", "A cone on a torus", "cone_ring"),
    ("Draft Pad", "A rectangle pad on the floor", "draft_pad"),
)


# ---------------------------------------------------------------------------
# CAD toolbar icons: the FreeCAD icon files, with a drawn fallback
# ---------------------------------------------------------------------------
# Each toolbar button asks for a name. The name maps to the icon file that
# FreeCAD itself uses for that command, copied into assets/freecad-icons.
# A name with no file is drawn in this app instead.
FREECAD_ICON_FILES = {
    # Part Design
    "sketch": "Sketcher_NewSketch.svg",
    "check": "Part_CheckGeometry.svg",
    "add_box": "PartDesign_AdditiveBox.svg",
    "add_cylinder": "PartDesign_AdditiveCylinder.svg",
    "add_sphere": "PartDesign_AdditiveSphere.svg",
    "add_cone": "PartDesign_AdditiveCone.svg",
    "add_torus": "PartDesign_AdditiveTorus.svg",
    "pad": "PartDesign_Pad.svg",
    "pocket": "PartDesign_Pocket.svg",
    "exact": "Part_Feature.svg",
    "freecad": "freecad.svg",
    "hole": "PartDesign_Hole.svg",
    "boolean": "PartDesign_Boolean.svg",
    "fillet": "PartDesign_Fillet.svg",
    "chamfer": "PartDesign_Chamfer.svg",
    "thickness": "PartDesign_Thickness.svg",
    # Sketcher
    "rectangle": "Sketcher_CreateRectangle.svg",
    "circle": "Sketcher_CreateCircle.svg",
    "polygon": "Sketcher_CreateRegularPolygon.svg",
    "equal": "Constraint_EqualLength.svg",
    "constraint_off": "Sketcher_DeleteConstraints.svg",
    "close": "Sketcher_LeaveSketch.svg",
    # Part
    "part_box": "Part_Box_Parametric.svg",
    "part_cylinder": "Part_Cylinder_Parametric.svg",
    "part_sphere": "Part_Sphere_Parametric.svg",
    "part_cone": "Part_Cone_Parametric.svg",
    "part_torus": "Part_Torus_Parametric.svg",
    "cut": "Part_Cut.svg",
    # Edit, Body, View and File
    "undo": "edit-undo.svg",
    "redo": "edit-redo.svg",
    "duplicate": "Std_DuplicateSelection.svg",
    "delete": "delete.svg",
    "body": "PartDesign_Body.svg",
    "ungroup": "Unlink.svg",
    "show_body": "Std_ToggleVisibility.svg",
    "import": "Std_Import.svg",
    "export": "Std_Export.svg",
    "export_obj": "Std_Export.svg",
    "clear": "clear-selection.svg",
    "fit": "zoom-all.svg",
    "front": "view-front.svg",
    "top": "view-top.svg",
    "right": "view-right.svg",
    "iso": "view-isometric.svg",
    # The standard FreeCAD toolbars
    "new": "document-new.svg",
    "open": "document-open.svg",
    "save": "document-save.svg",
    "refresh": "view-refresh.svg",
    "fit_selection": "zoom-selection.svg",
    "view_group": "view-isometric.svg",
    "align": "align-to-selection.svg",
    "draw_style": "DrawStyleAsIs.svg",
    "measure": "umf-measurement.svg",
    "mass": "MassPropertiesIcon.svg",
    "part_container": "Geofeaturegroup.svg",
    "group": "folder.svg",
    "link": "Link.svg",
    "varset": "VarSet.svg",
    "whats_this": "WhatsThis.svg",
    # Part Design, the rest of FreeCAD's groups
    "validate": "Sketcher_ValidateSketch.svg",
    "binder": "PartDesign_SubShapeBinder.svg",
    "clone": "PartDesign_Clone.svg",
    "revolution": "PartDesign_Revolution.svg",
    "add_loft": "PartDesign_AdditiveLoft.svg",
    "add_pipe": "PartDesign_AdditivePipe.svg",
    "add_helix": "PartDesign_AdditiveHelix.svg",
    "groove": "PartDesign_Groove.svg",
    "sub_loft": "PartDesign_SubtractiveLoft.svg",
    "sub_pipe": "PartDesign_SubtractivePipe.svg",
    "sub_helix": "PartDesign_SubtractiveHelix.svg",
    "draft": "PartDesign_Draft.svg",
    "defeaturing": "PartDesign_Defeaturing.svg",
    "mirrored": "PartDesign_Mirrored.svg",
    "linear_pattern": "PartDesign_LinearPattern.svg",
    "polar_pattern": "PartDesign_PolarPattern.svg",
    "circular_pattern": "PartDesign_CircularPattern.svg",
    "path_pattern": "PartDesign_PathPattern.svg",
    "point_pattern": "PartDesign_PointPattern.svg",
    "multi_transform": "PartDesign_MultiTransform.svg",
    "sub_box": "PartDesign_SubtractiveBox.svg",
    "sub_cylinder": "PartDesign_SubtractiveCylinder.svg",
    "sub_sphere": "PartDesign_SubtractiveSphere.svg",
    "sub_cone": "PartDesign_SubtractiveCone.svg",
    "sub_torus": "PartDesign_SubtractiveTorus.svg",
}

CAD_ICON_CACHE = {}
FREECAD_ICON_DIR = {"path": None, "found": False}


def freecad_icon_folder():
    """The folder with the FreeCAD icon files, or None."""
    if FREECAD_ICON_DIR["found"]:
        return FREECAD_ICON_DIR["path"]
    bases = []
    packed = getattr(sys, "_MEIPASS", "")
    if packed:
        bases.append(packed)
    bases.append(app_folder())
    bases.append(os.path.join(app_folder(), "_internal"))
    for base in bases:
        folder = os.path.join(base, "assets", "freecad-icons")
        if os.path.isdir(folder):
            FREECAD_ICON_DIR["path"] = folder
            FREECAD_ICON_DIR["found"] = True
            return folder
    return None


def freecad_icon_pixmap(file_name, side):
    """Draw one FreeCAD svg file at the wanted size, or None."""
    folder = freecad_icon_folder()
    if not folder:
        return None
    path = os.path.join(folder, file_name)
    if not os.path.isfile(path):
        return None
    renderer = QSvgRenderer(path)
    if not renderer.isValid():
        return None
    pix = QPixmap(side, side)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    renderer.render(painter)
    painter.end()
    return pix


def cad_icon(name, side=24, color="#d4d4d8"):
    """The icon for a 3D toolbar button.

    Uses the FreeCAD icon file when there is one, at 1x and 2x for sharp
    screens. Else it draws a simple line icon inside a 20 x 20 box.
    """
    cache_key = (name, side, color)
    hit = CAD_ICON_CACHE.get(cache_key)
    if hit is not None:
        return hit
    file_name = FREECAD_ICON_FILES.get(name)
    if file_name:
        small = freecad_icon_pixmap(file_name, side)
        if small is not None:
            icon = QIcon(small)
            big = freecad_icon_pixmap(file_name, side * 2)
            if big is not None:
                icon.addPixmap(big)
            CAD_ICON_CACHE[cache_key] = icon
            return icon
    pix = QPixmap(side, side)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.scale(side / 20.0, side / 20.0)
    col = QColor(color)
    pen = QPen(col, 1.4)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    # A name with a FreeCAD file still has a drawing, for the case when the
    # icon folder is missing.
    name = {"add_box": "box", "add_cylinder": "cylinder",
            "add_sphere": "sphere", "add_cone": "cone",
            "add_torus": "torus", "part_box": "box",
            "part_cylinder": "cylinder", "part_sphere": "sphere",
            "part_cone": "cone", "part_torus": "torus",
            "cut": "boolean"}.get(name, name)
    soft = (212, 212, 216, 120)
    softer = (212, 212, 216, 70)

    def line(x1, y1, x2, y2):
        p.drawLine(QPointF(x1, y1), QPointF(x2, y2))

    def poly(points, fill=None):
        if fill is None:
            p.setBrush(Qt.BrushStyle.NoBrush)
        else:
            p.setBrush(QColor(*fill))
        p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in points]))

    def head(tip, dx, dy, length=4.6, half=2.8):
        """A solid arrow head at tip, pointing along (dx, dy)."""
        norm = (dx * dx + dy * dy) ** 0.5 or 1.0
        ux, uy = dx / norm, dy / norm
        bx, by = tip[0] - ux * length, tip[1] - uy * length
        p.save()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawPolygon(QPolygonF([
            QPointF(tip[0], tip[1]),
            QPointF(bx - uy * half, by + ux * half),
            QPointF(bx + uy * half, by - ux * half),
        ]))
        p.restore()

    def cube(front_fill=None, top_fill=None, side_fill=None):
        """A small cube: front square, top face and right face."""
        front = [(2.5, 7), (12.5, 7), (12.5, 16.5), (2.5, 16.5)]
        top = [(2.5, 7), (6, 3.5), (16, 3.5), (12.5, 7)]
        flank = [(12.5, 7), (16, 3.5), (16, 13), (12.5, 16.5)]
        for shape, fill in ((top, top_fill), (flank, side_fill),
                            (front, front_fill)):
            poly(shape, fill)
            if fill is not None:
                poly(shape)

    if name == "undo":
        line(17, 10, 5.5, 10)
        head((4.5, 10), -1, 0)
    elif name == "redo":
        line(3, 10, 14.5, 10)
        head((15.5, 10), 1, 0)
    elif name == "duplicate":
        p.drawRect(QRectF(2.5, 2.5, 10, 10))
        p.drawRect(QRectF(7.5, 7.5, 10, 10))
    elif name == "delete":
        line(3, 5, 17, 5)
        line(8, 5, 8, 2.5)
        line(12, 5, 12, 2.5)
        line(8, 2.5, 12, 2.5)
        poly([(5.5, 5), (14.5, 5), (13.5, 17.5), (6.5, 17.5)])
        line(8.5, 9, 8.5, 14)
        line(11.5, 9, 11.5, 14)
    elif name == "body":
        p.drawRect(QRectF(1, 6.5, 10.5, 10.5))
        line(1, 6.5, 4, 3.5)
        line(11.5, 6.5, 14.5, 3.5)
        line(4, 3.5, 14.5, 3.5)
        line(14.5, 3.5, 14.5, 8)
        line(16.5, 12, 16.5, 18)
        line(13.5, 15, 19.5, 15)
    elif name == "ungroup":
        p.drawRect(QRectF(1.5, 6, 7, 7))
        p.drawRect(QRectF(11.5, 6, 7, 7))
        p.setPen(QPen(col, 1.1, Qt.PenStyle.DashLine))
        line(10, 3.5, 10, 16)
        p.setPen(pen)
    elif name == "show_body":
        path = QPainterPath()
        path.moveTo(2, 10)
        path.quadTo(10, 1.5, 18, 10)
        path.quadTo(10, 18.5, 2, 10)
        p.drawPath(path)
        p.drawEllipse(QRectF(7, 7, 6, 6))
    elif name == "import":
        line(2.5, 11.5, 2.5, 17)
        line(2.5, 17, 17.5, 17)
        line(17.5, 17, 17.5, 11.5)
        line(10, 2.5, 10, 10)
        head((10, 14), 0, 1)
    elif name == "export":
        line(2.5, 11.5, 2.5, 17)
        line(2.5, 17, 17.5, 17)
        line(17.5, 17, 17.5, 11.5)
        line(10, 12.5, 10, 7)
        head((10, 3), 0, -1)
    elif name == "export_obj":
        line(2.5, 12, 2.5, 17)
        line(2.5, 17, 17.5, 17)
        line(17.5, 17, 17.5, 12)
        line(7.5, 12, 12, 7.5)
        head((14.5, 5), 1, -1)
    elif name == "clear":
        p.drawEllipse(QRectF(2, 2, 16, 16))
        line(5.5, 5.5, 14.5, 14.5)
    elif name == "fit":
        for pts in (((2.5, 7), (2.5, 2.5), (7, 2.5)),
                    ((13, 2.5), (17.5, 2.5), (17.5, 7)),
                    ((2.5, 13), (2.5, 17.5), (7, 17.5)),
                    ((13, 17.5), (17.5, 17.5), (17.5, 13))):
            line(pts[0][0], pts[0][1], pts[1][0], pts[1][1])
            line(pts[1][0], pts[1][1], pts[2][0], pts[2][1])
        p.drawRect(QRectF(7.5, 7.5, 5, 5))
    elif name == "front":
        cube(front_fill=soft)
    elif name == "top":
        cube(top_fill=soft)
    elif name == "right":
        cube(side_fill=soft)
    elif name == "iso":
        cube(top_fill=soft, side_fill=softer)
    elif name == "sketch":
        poly([(1.5, 12.5), (10, 5), (18.5, 8.5), (10, 16)], soft)
        poly([(1.5, 12.5), (10, 5), (18.5, 8.5), (10, 16)])
        line(5.5, 12.5, 14, 9.2)
        line(8.5, 14.6, 16.5, 11.4)
    elif name == "check":
        p.drawRect(QRectF(1.5, 3, 10, 10))
        line(9.5, 15.5, 12.5, 18.5)
        line(12.5, 18.5, 18.5, 7)
    elif name == "box":
        cube(front_fill=soft)
    elif name == "cylinder":
        p.drawEllipse(QRectF(4, 2.2, 12, 4.6))
        line(4, 4.5, 4, 15.2)
        line(16, 4.5, 16, 15.2)
        p.drawArc(QRectF(4, 13, 12, 4.6), 180 * 16, 180 * 16)
    elif name == "sphere":
        p.drawEllipse(QRectF(2.5, 2.5, 15, 15))
        p.drawEllipse(QRectF(2.5, 6.5, 15, 7))
    elif name == "cone":
        line(10, 2.5, 3.2, 15)
        line(10, 2.5, 16.8, 15)
        p.drawArc(QRectF(3.2, 12.4, 13.6, 5.6), 180 * 16, 180 * 16)
        p.setPen(QPen(col, 1.1, Qt.PenStyle.DashLine))
        p.drawArc(QRectF(3.2, 12.4, 13.6, 5.6), 0, 180 * 16)
        p.setPen(pen)
    elif name == "torus":
        p.drawEllipse(QRectF(2, 4.5, 16, 12))
        p.drawEllipse(QRectF(7, 8, 6, 5))
    elif name == "pad":
        p.drawRect(QRectF(2.5, 3, 15, 15))
        line(10, 15.5, 10, 8)
        poly([(10, 5), (6.3, 9.5), (13.7, 9.5)])
    elif name == "pocket":
        p.drawRect(QRectF(2.5, 3, 15, 15))
        line(10, 5, 10, 12.5)
        poly([(10, 16), (6.3, 11.5), (13.7, 11.5)])
    elif name == "exact":
        p.drawRect(QRectF(1.5, 4, 10, 10))
        line(1.5, 4, 4, 1.5)
        line(11.5, 4, 14, 1.5)
        line(4, 1.5, 14, 1.5)
        line(9.5, 15.5, 12.5, 18.5)
        line(12.5, 18.5, 18.5, 7.5)
    elif name == "freecad":
        p.drawRect(QRectF(1.5, 8.5, 8.5, 8.5))
        line(1.5, 8.5, 3.8, 6.2)
        line(10, 8.5, 12.3, 6.2)
        line(3.8, 6.2, 12.3, 6.2)
        line(8, 13, 13, 8)
        head((16, 5), 1, -1)
    elif name == "hole":
        p.drawRect(QRectF(2.5, 2.5, 15, 15))
        p.drawEllipse(QRectF(6.5, 6.5, 7, 7))
    elif name == "boolean":
        p.drawEllipse(QRectF(1.5, 5, 11, 11))
        p.drawEllipse(QRectF(7.5, 5, 11, 11))
    elif name == "fillet":
        path = QPainterPath()
        path.moveTo(3, 17.5)
        path.lineTo(3, 10)
        path.quadTo(3, 3, 10, 3)
        path.lineTo(17.5, 3)
        path.lineTo(17.5, 17.5)
        path.closeSubpath()
        p.drawPath(path)
        p.setPen(QPen(col, 1.0, Qt.PenStyle.DashLine))
        line(3, 10, 3, 3)
        line(3, 3, 10, 3)
        p.setPen(pen)
    elif name == "chamfer":
        path = QPainterPath()
        path.moveTo(3, 17.5)
        path.lineTo(3, 9)
        path.lineTo(9, 3)
        path.lineTo(17.5, 3)
        path.lineTo(17.5, 17.5)
        path.closeSubpath()
        p.drawPath(path)
        p.setPen(QPen(col, 1.0, Qt.PenStyle.DashLine))
        line(3, 9, 3, 3)
        line(3, 3, 9, 3)
        p.setPen(pen)
    elif name == "thickness":
        p.drawRect(QRectF(2.5, 2.5, 15, 15))
        p.drawRect(QRectF(6, 6, 8, 8))
    elif name == "rectangle":
        p.drawRect(QRectF(2.5, 5, 15, 10))
    elif name == "circle":
        p.drawEllipse(QRectF(2.5, 2.5, 15, 15))
        p.setBrush(col)
        p.drawEllipse(QRectF(9, 9, 2, 2))
        p.setBrush(Qt.BrushStyle.NoBrush)
    elif name == "polygon":
        poly([(10, 2.5), (16.5, 6.25), (16.5, 13.75),
              (10, 17.5), (3.5, 13.75), (3.5, 6.25)])
    elif name == "equal":
        line(4.5, 7.5, 15.5, 7.5)
        line(4.5, 12.5, 15.5, 12.5)
    elif name == "constraint_off":
        line(4.5, 7.5, 15.5, 7.5)
        line(4.5, 12.5, 15.5, 12.5)
        line(3.5, 17.5, 16.5, 2.5)
    elif name == "close":
        p.drawEllipse(QRectF(2, 2, 16, 16))
        line(6, 10.5, 9, 13.5)
        line(9, 13.5, 14.5, 6.5)
    else:
        p.drawRect(QRectF(4, 4, 12, 12))
    p.end()
    icon = QIcon(pix)
    CAD_ICON_CACHE[cache_key] = icon
    return icon


def start_icon(kind, side=44):
    """A small flat drawing for a start tile, in the FreeCAD mood."""
    pix = QPixmap(side, side)
    pix.fill(QColor(0, 0, 0, 0))
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.scale(side / 44.0, side / 44.0)

    def cube(x, y, size, top, front, flank):
        half = size * 0.5
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(top))
        painter.drawPolygon(QPolygonF([
            QPointF(x, y + half * 0.5), QPointF(x + half, y),
            QPointF(x + size, y + half * 0.5),
            QPointF(x + half, y + size * 0.5)]))
        painter.setBrush(QColor(front))
        painter.drawPolygon(QPolygonF([
            QPointF(x, y + half * 0.5), QPointF(x + half, y + size * 0.5),
            QPointF(x + half, y + size * 1.4), QPointF(x, y + size * 0.9)]))
        painter.setBrush(QColor(flank))
        painter.drawPolygon(QPolygonF([
            QPointF(x + size, y + half * 0.5), QPointF(x + half, y + size * 0.5),
            QPointF(x + half, y + size * 1.4),
            QPointF(x + size, y + size * 0.9)]))

    def page(x, y, w, h, fill="#e6e6e6"):
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(fill))
        painter.drawRect(QRectF(x, y, w, h))
        painter.setBrush(QColor("#d98b45"))
        painter.drawPolygon(QPolygonF([
            QPointF(x + w - 10, y), QPointF(x + w, y + 10),
            QPointF(x + w - 10, y + 10)]))

    if kind == "body":
        cube(5, 9, 30, "#8ab6e0", "#4c86bd", "#2f6493")
    elif kind == "assembly":
        cube(3, 5, 22, "#8ec9a6", "#57a577", "#3a7d57")
        cube(17, 19, 22, "#f0d27c", "#cfaa3f", "#9c7c24")
    elif kind == "draft":
        page(7, 5, 30, 34)
        painter.setPen(QPen(QColor("#c9871c"), 2.4))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPolyline(QPolygonF([QPointF(12, 32), QPointF(12, 15),
                                        QPointF(31, 15)]))
    elif kind == "bim":
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#8d8d8d"))
        painter.drawRect(QRectF(8, 13, 28, 26))
        painter.setBrush(QColor("#d9d9d9"))
        for row in range(3):
            for col in range(4):
                painter.drawRect(QRectF(11 + col * 6, 16 + row * 7, 4, 4))
    elif kind == "open":
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#dfb14c"))
        painter.drawRect(QRectF(6, 14, 32, 20))
        painter.setBrush(QColor("#f0cf77"))
        painter.drawPolygon(QPolygonF([QPointF(6, 14), QPointF(17, 14),
                                       QPointF(20, 9), QPointF(6, 9)]))
    else:
        page(9, 5, 26, 34)
        painter.setPen(QPen(QColor("#a9a9a9"), 1.5))
        for row in range(5):
            painter.drawLine(QPointF(13, 18 + row * 4), QPointF(31, 18 + row * 4))
    painter.end()
    return pix


def _thumb_turn(mesh):
    """Turn the triangles for a small isometric picture."""
    yaw, pitch = np.radians(-36.0), np.radians(22.0)
    points = mesh.reshape(-1, 3)
    centre = (points.min(axis=0) + points.max(axis=0)) * 0.5
    local = mesh - centre
    x = local[:, :, 0] * np.cos(yaw) - local[:, :, 1] * np.sin(yaw)
    y = local[:, :, 0] * np.sin(yaw) + local[:, :, 1] * np.cos(yaw)
    screen_x = x
    screen_y = -(local[:, :, 2] * np.cos(pitch) - y * np.sin(pitch))
    depth = y * np.cos(pitch) + local[:, :, 2] * np.sin(pitch)
    return screen_x, screen_y, depth


def start_thumb(triangles, width=112, height=78):
    """A small grey picture of a shape, as the FreeCAD cards show."""
    if triangles is None or len(triangles) == 0:
        return _blank_thumb(width, height)
    mesh = np.asarray(triangles, dtype=float).reshape(-1, 3, 3)
    if mesh.size == 0:
        return _blank_thumb(width, height)
    keep = np.isfinite(mesh).all(axis=(1, 2))
    if not keep.all():
        mesh = mesh[keep]
        if mesh.size == 0:
            return _blank_thumb(width, height)
    try:
        sx, sy, depth = _thumb_turn(mesh)
    except Exception:
        return _blank_thumb(width, height)
    # Draw twice the size and shrink, so the edges do not look jagged.
    big_w, big_h = width * 2, height * 2
    span_x = max(1e-6, float(sx.max() - sx.min()))
    span_y = max(1e-6, float(sy.max() - sy.min()))
    scale = min((big_w - 20.0) / span_x, (big_h - 20.0) / span_y)
    ox = big_w * 0.5 - (float(sx.min()) + float(sx.max())) * 0.5 * scale
    oy = big_h * 0.5 - (float(sy.min()) + float(sy.max())) * 0.5 * scale
    screen_x = ox + sx * scale
    screen_y = oy + sy * scale
    light = np.array([0.35, -0.45, 0.82])
    light = light / float(np.linalg.norm(light))
    normals = np.cross(mesh[:, 1] - mesh[:, 0], mesh[:, 2] - mesh[:, 0])
    lengths = np.linalg.norm(normals, axis=1)
    shade = np.full(len(mesh), 0.75)
    good = lengths > 1e-12
    shade[good] = 0.45 + 0.5 * np.abs((normals[good] / lengths[good, None])
                                      @ light)
    canvas = np.full((big_h, big_w, 3), 244, dtype=np.uint8)
    order = np.argsort(depth.mean(axis=1))
    for index in order:
        value = int(max(40.0, min(238.0, 208.0 * shade[index] + 22.0)))
        points = np.round(np.array([
            [screen_x[index, 0], screen_y[index, 0]],
            [screen_x[index, 1], screen_y[index, 1]],
            [screen_x[index, 2], screen_y[index, 2]]])).astype(np.int32)
        cv2.fillPoly(canvas, [points], (value, value, value), cv2.LINE_AA)
    canvas = cv2.resize(canvas, (width, height), interpolation=cv2.INTER_AREA)
    data = np.ascontiguousarray(canvas).tobytes()
    return QPixmap.fromImage(
        QImage(data, width, height, width * 3,
               QImage.Format.Format_RGB888).copy())


def _blank_thumb(width=112, height=78):
    pix = QPixmap(width, height)
    pix.fill(QColor("#f4f4f4"))
    return pix


def human_file_size(size):
    """Say the size of a file in the way the FreeCAD cards do."""
    try:
        size = float(size)
    except (TypeError, ValueError):
        return ""
    if size >= 1024 * 1024:
        return "%.1f MB" % (size / (1024.0 * 1024.0))
    if size >= 1024:
        return "%.1f kB" % (size / 1024.0)
    return "%d B" % int(size)


def build_example(key):
    """A small sample scene for the Examples row on the start page."""
    scene = Scene3D()

    def shape(kind, label, pos, size, colour=None, hole=False):
        obj = scene.add(kind, label)
        obj.pos = [float(value) for value in pos]
        obj.size = [float(value) for value in size]
        obj.hole = bool(hole)
        if colour:
            obj.color = colour
        return obj

    if key == "block_hole":
        shape("box", "Block", [0.0, 0.0, 10.0], [60.0, 40.0, 20.0], "#9aa6b2")
        shape("cylinder", "Hole", [0.0, 0.0, 10.0], [12.0, 12.0, 20.0],
              hole=True)
        scene.group([0, 1], "Body")
    elif key == "plate_boss":
        shape("box", "Plate", [0.0, 0.0, 5.0], [80.0, 50.0, 10.0], "#9aa6b2")
        shape("cylinder", "Boss", [0.0, 0.0, 18.0], [20.0, 20.0, 16.0])
        scene.group([0, 1], "Body")
    elif key == "two_bodies":
        shape("box", "Box", [-30.0, 0.0, 10.0], [40.0, 40.0, 20.0])
        shape("cylinder", "Cylinder", [35.0, 0.0, 15.0], [20.0, 20.0, 30.0])
        scene.group([0, 1], "Body")
    elif key == "flange":
        shape("cylinder", "Flange", [0.0, 0.0, 4.0], [60.0, 60.0, 8.0])
        shape("cylinder", "Shaft", [0.0, 0.0, 30.0], [18.0, 18.0, 50.0])
        scene.group([0, 1], "Body")
    elif key == "cone_ring":
        shape("torus", "Ring", [0.0, 0.0, 6.0], [50.0, 50.0, 12.0])
        shape("cone", "Cone", [0.0, 0.0, 30.0], [40.0, 40.0, 40.0])
        scene.group([0, 1], "Body")
    elif key == "draft_pad":
        shape("box", "Pad", [0.0, 0.0, 10.0], [50.0, 30.0, 20.0], "#f0cf77")
        scene.group([0], "Body")
    else:
        shape("box", "Box", [0.0, 0.0, 10.0], [30.0, 30.0, 20.0])
        scene.group([0], "Body")
    scene.touch()
    scene.selected = -1
    return scene


class StartTile(QFrame):
    """One clickable tile in the New File row."""

    clicked = pyqtSignal(str, object)

    def __init__(self, key, title, subtitle, icon, payload=None, parent=None):
        super().__init__(parent)
        self.key = key
        self.payload = payload
        self.setObjectName("startTile")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet(
            "QFrame#startTile { background: #3a3a3a; border: 1px solid #4d4d4d;"
            " border-radius: 3px; }"
            "QFrame#startTile:hover { background: #464646;"
            " border-color: #7a7a7a; }")
        self.setMinimumWidth(150)
        self.setMaximumWidth(400)
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 8, 10, 8)
        row.setSpacing(9)
        badge = QLabel()
        badge.setPixmap(start_icon(icon))
        badge.setFixedSize(44, 44)
        badge.setStyleSheet("border: none; background: transparent;")
        row.addWidget(badge)
        words = QVBoxLayout()
        words.setSpacing(1)
        name = QLabel(title)
        name.setStyleSheet("color: #f0f0f0; font-weight: 600; border: none;"
                           " background: transparent;")
        note = QLabel(subtitle)
        note.setStyleSheet("color: #b4b4b4; font-size: 11px; border: none;"
                           " background: transparent;")
        note.setWordWrap(True)
        words.addWidget(name)
        words.addWidget(note)
        row.addLayout(words)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.key, self.payload)
        super().mouseReleaseEvent(event)


class StartCard(QFrame):
    """A picture card for a recent file or an example."""

    clicked = pyqtSignal(str, object)

    def __init__(self, key, title, subtitle, pixmap, payload=None, parent=None):
        super().__init__(parent)
        self.key = key
        self.payload = payload
        self.setObjectName("startCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet(
            "QFrame#startCard { background: #3a3a3a; border: 1px solid #4d4d4d;"
            " border-radius: 3px; }"
            "QFrame#startCard:hover { background: #464646;"
            " border-color: #7a7a7a; }")
        self.setFixedWidth(134)
        column = QVBoxLayout(self)
        column.setContentsMargins(8, 8, 8, 6)
        column.setSpacing(3)
        picture = QLabel()
        picture.setPixmap(pixmap)
        picture.setFixedSize(pixmap.width(), pixmap.height())
        picture.setStyleSheet("border: 1px solid #6f6f6f; background: #f4f4f4;")
        column.addWidget(picture, alignment=Qt.AlignmentFlag.AlignHCenter)
        name = QLabel(title)
        name.setStyleSheet("color: #e8e8e8; font-size: 11px; border: none;"
                           " background: transparent;")
        name.setWordWrap(False)
        name.setToolTip(title)
        size = QLabel(subtitle)
        size.setStyleSheet("color: #a8a8a8; font-size: 10px; border: none;"
                           " background: transparent;")
        column.addWidget(name)
        column.addWidget(size)
        column.addStretch()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.key, self.payload)
        super().mouseReleaseEvent(event)


class StartPage3D(QWidget):
    """The page FreeCAD shows when no document is open."""

    picked = pyqtSignal(str, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("startPage")
        self.setStyleSheet("QWidget#startPage { background: #2b2b2b; }"
                           "QLabel { border: none; background: transparent; }")
        self._thumb_cache = {}
        self._example_pictures = {}
        self._last_recent = None
        self._built = False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 8, 16, 6)
        outer.setSpacing(6)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setStyleSheet(
            "QScrollArea { border: none; background: #2b2b2b; }"
            "QScrollBar:vertical { background: #2b2b2b; width: 12px; }")
        self.scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.inner = QWidget()
        self.column = QVBoxLayout(self.inner)
        self.column.setContentsMargins(2, 2, 8, 8)
        self.column.setSpacing(9)
        self.scroll.setWidget(self.inner)
        outer.addWidget(self.scroll, stretch=1)

        footer = QHBoxLayout()
        footer.addStretch()
        self.hide_box = QCheckBox(
            "Do not show this Start page again (start with blank screen)")
        self.hide_box.setStyleSheet("color: #c9c9c9;")
        footer.addWidget(self.hide_box)
        outer.addLayout(footer)
        self.refresh_lists([])

    def minimumSizeHint(self):
        """The page must not make the window wider than the tools need."""
        return QSize(280, 200)

    # --- the parts --------------------------------------------------------
    def _title(self, text):
        label = QLabel(text)
        font = label.font()
        font.setPointSizeF(14.0)
        font.setBold(True)
        label.setFont(font)
        label.setStyleSheet("color: #ededed;")
        return label

    def _band(self):
        frame = QFrame()
        frame.setObjectName("startBand")
        frame.setStyleSheet("QFrame#startBand { background: #2f2f2f;"
                            " border: 1px solid #3f3f3f; }")
        return frame

    def _example_picture(self, key):
        if key in self._example_pictures:
            return self._example_pictures[key]
        picture = start_thumb(None)
        try:
            scene = build_example(key)
            triangles = build_solid_mesh(scene)
            if triangles:
                picture = start_thumb(triangles)
        except Exception:
            pass
        self._example_pictures[key] = picture
        return picture

    def _file_picture(self, path):
        """A saved picture for one file, so a big mesh is read only once."""
        try:
            key = (path, os.path.getmtime(path), os.path.getsize(path))
        except OSError:
            key = (path, 0, 0)
        picture = self._thumb_cache.get(key)
        if picture is not None:
            return picture
        picture = start_thumb(None)
        try:
            triangles = read_3d_triangles(path)
            if triangles:
                picture = start_thumb(triangles)
        except Exception:
            pass
        if len(self._thumb_cache) > 32:
            self._thumb_cache.clear()
        self._thumb_cache[key] = picture
        return picture

    # --- the page ---------------------------------------------------------
    def refresh_lists(self, recent):
        """Draw the page again, with the recent files that still exist."""
        recent = [path for path in (recent or [])
                  if isinstance(path, str) and os.path.isfile(path)
                  and path.lower().endswith(CAD_SUFFIXES)]
        if self._built and recent == self._last_recent:
            return
        self._last_recent = recent
        self._built = True
        while self.column.count():
            item = self.column.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
            elif item.layout() is not None:
                self._clear_layout(item.layout())
        self.column.addWidget(self._title("New File"))
        new_band = self._band()
        new_row = QHBoxLayout(new_band)
        new_row.setContentsMargins(10, 10, 10, 10)
        new_row.setSpacing(8)
        for key, title, note, icon in START_NEW_FILES:
            tile = StartTile(key, title, note, icon)
            tile.clicked.connect(self.picked.emit)
            new_row.addWidget(tile, 1)
        new_row.addStretch()
        self.column.addWidget(new_band)

        self.column.addWidget(self._title("Recent Files"))
        recent_band = self._band()
        recent_row = QHBoxLayout(recent_band)
        recent_row.setContentsMargins(10, 10, 10, 10)
        recent_row.setSpacing(8)
        shown = recent
        for path in shown[:5]:
            card = StartCard("recent", os.path.basename(path),
                             self._size_text(path),
                             self._file_picture(path), payload=path)
            card.clicked.connect(self.picked.emit)
            recent_row.addWidget(card)
        if not shown:
            empty = QLabel("No recent files yet. Open a file and it shows here.")
            empty.setStyleSheet("color: #9a9a9a;")
            empty.setMinimumWidth(360)
            recent_row.addWidget(empty)
        recent_row.addStretch()
        self.column.addWidget(recent_band)

        self.column.addWidget(self._title("Examples"))
        example_band = self._band()
        example_row = QHBoxLayout(example_band)
        example_row.setContentsMargins(10, 10, 10, 10)
        example_row.setSpacing(8)
        for title, note, key in START_EXAMPLES:
            card = StartCard("example", title, note,
                             self._example_picture(key), payload=key)
            card.clicked.connect(self.picked.emit)
            example_row.addWidget(card)
        example_row.addStretch()
        self.column.addWidget(example_band)
        self.column.addStretch()

    @staticmethod
    def _size_text(path):
        try:
            return human_file_size(os.path.getsize(path))
        except OSError:
            return ""

    @staticmethod
    def _clear_layout(layout):
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
            elif item.layout() is not None:
                StartPage3D._clear_layout(item.layout())


# --- FreeCAD's own look for the tree and the property table ---------------
# The numbers follow FreeCAD 1.1 and its "FreeCAD Dark" theme. FreeCAD draws
# the picked tree row in a faint purple (its "TreeActiveColor"), and its
# property view puts a thin line at the right and at the bottom of each cell.
FREECAD_PANEL_BG = "#232629"
FREECAD_PANEL_TEXT = "#dcdcdc"
FREECAD_PANEL_DIM = "#7a7f84"
FREECAD_PANEL_SELECT = "#a047ff"
FREECAD_PANEL_SELECT_ALPHA = 53
FREECAD_SECTION_BG = "#1b1e20"
FREECAD_PROP_NAME = "#b9bdc1"
FREECAD_PROP_VALUE = "#e9eaeb"
FREECAD_GRID_LINE = "#2f3436"

FREECAD_TREE_STYLE = (
    "QTreeWidget { background: %(bg)s; color: %(text)s; border: none;"
    " outline: 0px; }"
    "QTreeWidget::branch { background: transparent; }"
    "QTreeWidget::item { height: 20px; }"
    % {"bg": FREECAD_PANEL_BG, "text": FREECAD_PANEL_TEXT})

FREECAD_TABLE_STYLE = (
    "QTableWidget { background: %(bg)s; color: %(text)s; border: none;"
    " gridline-color: %(line)s; }"
    "QHeaderView::section { background: #2b2e31; color: %(text)s;"
    " border: none; border-right: 1px solid %(line)s;"
    " border-bottom: 1px solid %(line)s; padding: 2px 4px; }"
    % {"bg": FREECAD_PANEL_BG, "text": FREECAD_PANEL_TEXT,
       "line": FREECAD_GRID_LINE})

TREE_KIND_ICONS = {"box": "part_box", "cylinder": "part_cylinder",
                   "sphere": "part_sphere", "cone": "part_cone",
                   "torus": "part_torus", "sketch": "sketch",
                   "prism": "pad", "loose": "sketch"}


class FreeCadTreeDelegate(QStyledItemDelegate):
    """Draw a tree row the way FreeCAD's Model tree draws it."""

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        opt.state &= ~QStyle.StateFlag.State_HasFocus
        painter.save()
        painter.setClipRect(opt.rect)
        selected = bool(opt.state & QStyle.StateFlag.State_Selected)
        hovered = bool(opt.state & QStyle.StateFlag.State_MouseOver)
        left = opt.rect.left() + 2
        icon = index.data(Qt.ItemDataRole.DecorationRole)
        has_icon = isinstance(icon, QIcon) and not icon.isNull()
        if has_icon:
            left += 19
        font = QFont(opt.font)
        painter.setFont(font)
        metrics = QFontMetrics(font)
        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        width = max(0, opt.rect.right() - left - 4)
        text = metrics.elidedText(text, Qt.TextElideMode.ElideMiddle, width)
        if selected or hovered:
            # FreeCAD marks the name with a soft block, not the whole row.
            shade = QColor(FREECAD_PANEL_SELECT)
            shade.setAlpha(FREECAD_PANEL_SELECT_ALPHA if selected else 26)
            block = QRect(left - 3, opt.rect.top() + 1,
                          min(opt.rect.width(),
                              metrics.horizontalAdvance(text) + 10),
                          opt.rect.height() - 2)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(shade)
            painter.drawRoundedRect(block, 3, 3)
            painter.setBrush(Qt.BrushStyle.NoBrush)
        if has_icon:
            icon.paint(painter, QRect(opt.rect.left() + 2, opt.rect.top() + 2,
                                      16, 16))
        colour = QColor(FREECAD_PANEL_TEXT)
        brush = index.data(Qt.ItemDataRole.ForegroundRole)
        if isinstance(brush, QBrush) and brush.color().isValid():
            colour = brush.color()
        if not (opt.state & QStyle.StateFlag.State_Enabled):
            colour = QColor(FREECAD_PANEL_DIM)
        painter.setPen(colour)
        if width > 8:
            painter.drawText(QRect(left, opt.rect.top(), width,
                                   opt.rect.height()),
                             Qt.AlignmentFlag.AlignVCenter |
                             Qt.AlignmentFlag.AlignLeft, text)
        painter.restore()

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        return QSize(size.width(), max(20, size.height()))


class FreeCadPropertyDelegate(QStyledItemDelegate):
    """Draw the property table the way FreeCAD's property view draws it."""

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        opt.state &= ~QStyle.StateFlag.State_HasFocus
        section = index.data(Qt.ItemDataRole.UserRole) == "section"
        selected = bool(opt.state & QStyle.StateFlag.State_Selected) and not section
        painter.save()
        painter.setClipRect(opt.rect)
        if section:
            painter.fillRect(opt.rect, QColor(FREECAD_SECTION_BG))
        elif selected:
            painter.fillRect(opt.rect, QColor(FREECAD_PANEL_SELECT))
        else:
            painter.fillRect(opt.rect, QColor(FREECAD_PANEL_BG))
        font = QFont(opt.font)
        font.setBold(section)
        painter.setFont(font)
        if section:
            colour = QColor("#e8e8e8")
        elif selected and index.column() == 0:
            colour = QColor("#ffffff")
        elif index.column() == 0:
            colour = QColor(FREECAD_PROP_NAME)
        else:
            colour = QColor(FREECAD_PROP_VALUE)
        if not (opt.state & QStyle.StateFlag.State_Enabled) and not section:
            colour = QColor(FREECAD_PANEL_DIM)
        painter.setPen(colour)
        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        inner = opt.rect.adjusted(4, 0, -4, 0)
        if inner.width() > 8:
            metrics = QFontMetrics(font)
            text = metrics.elidedText(text, Qt.TextElideMode.ElideRight,
                                      inner.width())
            painter.drawText(inner,
                             Qt.AlignmentFlag.AlignVCenter |
                             Qt.AlignmentFlag.AlignLeft, text)
        # FreeCAD draws a line at the right and under every cell.
        painter.setPen(QPen(QColor(FREECAD_GRID_LINE)))
        if index.column() == 1 or not section:
            painter.drawLine(opt.rect.right(), opt.rect.top(),
                             opt.rect.right(), opt.rect.bottom())
        painter.drawLine(opt.rect.left(), opt.rect.bottom(),
                         opt.rect.right(), opt.rect.bottom())
        painter.restore()

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        return QSize(size.width(), max(20, size.height() + 5))


class ObjectEditor3D(QMainWindow):
    """The 3D tab: shapes, sketches and numbers on the right, the view in the middle."""

    def __init__(self, app_ref):
        super().__init__()
        self.app_ref = app_ref
        self.setObjectName("objectEditor3D")
        self.scene = Scene3D()
        self._syncing = False
        self.selected_group = None
        self._row_data = []
        self._row_items = []
        self._drag_start = None
        self._drag_pushed = False
        self._start_hidden = False

        # The tab is a main window, as in FreeCAD: the toolbars sit in the
        # toolbar area, the tree and the view in the middle, the status bar
        # along the bottom.
        central = QWidget()
        outer = QVBoxLayout(central)
        outer.setContentsMargins(6, 2, 6, 2)
        outer.setSpacing(4)

        # The combo view holds the model tree and the task panel, as in FreeCAD.
        self.combo_panel = self._build_combo_view()

        self.toolbar_rows = []
        self.workbench_toolbars = {}

        # The workbench box sits in the first toolbar row, as in FreeCAD.
        self.workbench_combo = QComboBox()
        for name in WORKBENCHES_3D:
            self.workbench_combo.addItem(name)
        self.workbench_combo.setMinimumWidth(150)
        self.workbench_combo.setMaximumHeight(26)

        # FreeCAD keeps the standard toolbars above the workbench toolbars.
        self._build_common_toolbars()
        for name in WORKBENCHES_3D:
            self.workbench_toolbars[name] = self._build_workbench_toolbars(name)
        self.workbench_combo.currentTextChanged.connect(self._set_workbench)

        body = QHBoxLayout()
        body.setSpacing(8)
        body.addWidget(self.combo_panel)
        self.view = Viewport3D(self)
        self.view.setToolTip(
            "Drag a shape: move. Green handle: resize. Drag empty space: "
            "turn. Right drag: move the view.")
        self.view.picked.connect(self._picked_shape)
        self.nav_cube = NavCube(self, self.view)
        self.nav_cube.show()
        self.view.installEventFilter(self)
        body.addWidget(self.view, stretch=1)
        self.start_page = StartPage3D(self)
        self.start_page.picked.connect(self._start_action)
        self.start_page.hide_box.toggled.connect(self._set_start_hidden)
        body.addWidget(self.start_page, stretch=1)
        outer.addLayout(body, stretch=1)

        # The status bar, as in FreeCAD: a message on the left, the unit and
        # decimal boxes on the right.
        self.info = QLabel("Ready")
        self.info.setStyleSheet("color: #a1a1aa;")
        self.info.setWordWrap(False)
        self.info.setSizePolicy(QSizePolicy.Policy.Ignored,
                                QSizePolicy.Policy.Preferred)

        self.btn_start_tab = QToolButton()
        self.btn_start_tab.setText("Start")
        self.btn_start_tab.setToolTip("Show the Start page")
        self.btn_start_tab.setFixedHeight(22)
        self.btn_start_tab.setFixedWidth(56)
        self.btn_start_tab.clicked.connect(self._show_start_page)

        self.engine_label = QLabel(freecad_status_text())
        self.engine_label.setStyleSheet("color: #71717a; font-size: 11px;")
        self.engine_label.setToolTip(
            "Exact Solid runs FreeCADCmd.exe. The app looks beside itself, "
            "on the PATH, and in Program Files.")
        self.engine_label.setSizePolicy(QSizePolicy.Policy.Ignored,
                                        QSizePolicy.Policy.Preferred)

        self.cad_units_combo = QComboBox()
        for name, unit, factor in (("mm", "mm", 1.0),
                                   ("cm", "cm", 0.1),
                                   ("in", "in", 1.0 / 25.4)):
            self.cad_units_combo.addItem(name, (unit, factor))
        self.cad_units_combo.setToolTip(
            "The CAD unit shown for lengths: mm, cm or in.")
        self.cad_units_combo.setMaximumHeight(22)
        self.cad_units_combo.setMinimumWidth(56)
        self.cad_units_combo.setMaximumWidth(70)
        self.cad_units_combo.currentIndexChanged.connect(self._units_changed)

        self.dimension_combo = QComboBox()
        for count in (2, 3, 4):
            self.dimension_combo.addItem(str(count), count)
        self.dimension_combo.setToolTip(
            "How many decimals a length shows.")
        self.dimension_combo.setMaximumHeight(22)
        self.dimension_combo.setMinimumWidth(44)
        self.dimension_combo.setMaximumWidth(56)
        self.dimension_combo.currentIndexChanged.connect(self._units_changed)

        # The status bar of a 3D tab, as in FreeCAD: the Start button, the
        # message, the engine, and the CAD and Dimension boxes.
        cad_status = QStatusBar()
        cad_status.setObjectName("cadStatusBar")
        cad_status.setSizeGripEnabled(True)
        cad_status.setStyleSheet(
            "QStatusBar { border-top: 1px solid #3f3f46;"
            " background: #202024; }"
            "QStatusBar::item { border: none; }")
        cad_status.addWidget(self.btn_start_tab)
        cad_status.addWidget(self.info, 2)
        cad_status.addPermanentWidget(self.engine_label, 1)
        cad_status.addPermanentWidget(QLabel("CAD"))
        cad_status.addPermanentWidget(self.cad_units_combo)
        cad_status.addPermanentWidget(QLabel("Dimension"))
        cad_status.addPermanentWidget(self.dimension_combo)
        self.cad_status_bar = cad_status
        self.setStatusBar(cad_status)
        self.setCentralWidget(central)

        self.cad_unit = "mm"
        self.cad_factor = 1.0
        self.cad_decimals = 2

        self._sketch_shape_changed(0)
        self._place_nav_cube()
        self._set_workbench(WORKBENCHES_3D[0])
        self.refresh()

    # --- the FreeCAD frame -------------------------------------------------
    def _tool_button(self, label, slot, tip="", icon=None):
        button = QToolButton()
        button.setText(label)
        button.setAutoRaise(True)
        if icon:
            self._set_tool_icon(button, icon)
        else:
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        if tip:
            button.setToolTip(tip)
        button.clicked.connect(lambda _checked=False, fn=slot: fn())
        return button

    @staticmethod
    def _set_tool_icon(button, icon):
        """Show the FreeCAD icon alone, as FreeCAD toolbars do.

        The tool name stays on the button as its tooltip.
        """
        button.setIcon(cad_icon(icon))
        button.setIconSize(QSize(24, 24))
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        button.setFixedSize(32, 30)
        if not button.toolTip():
            button.setToolTip(button.text())
        return button

    def _not_yet(self, label):
        """Say that a FreeCAD tool is not in this tab yet."""
        self.info.setText(
            label + " is not in this tab yet. Use Exact Solid for the true "
            "geometry, or Open in FreeCAD to run the full program.")

    def _missing_button(self, label, icon):
        """A FreeCAD button with no tool behind it here."""
        return self._tool_button(label, lambda name=label: self._not_yet(name),
                                 label + " (not in this tab yet)", icon=icon)

    def _toolbar_separator(self):
        line = QFrame()
        line.setFrameShape(QFrame.Shape.VLine)
        line.setFrameShadow(QFrame.Shadow.Sunken)
        line.setStyleSheet("color: #3f3f46;")
        return line

    def _menu_button(self, label, icon, items):
        """A FreeCAD group button: one icon, and a menu of its tools."""
        button = QToolButton()
        button.setText(label)
        button.setAutoRaise(True)
        self._set_tool_icon(button, icon)
        button.setToolTip(label)
        menu = QMenu(button)
        for text, slot in items:
            action = menu.addAction(text)
            action.triggered.connect(lambda _checked=False, fn=slot: fn())
        button.setMenu(menu)
        button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        if items:
            # A plain click runs the first tool, as FreeCAD does.
            button.clicked.connect(
                lambda _checked=False, fn=items[0][1]: fn())
        return button

    def _view_items(self):
        """The standard views, in FreeCAD's menu order."""
        return [("Isometric", lambda: self.look(-38.0, 24.0)),
                ("Front", lambda: self.look(0.0, 0.0)),
                ("Top", lambda: self.look(0.0, 89.0)),
                ("Right", lambda: self.look(-90.0, 0.0)),
                ("Rear", lambda: self.look(180.0, 0.0)),
                ("Bottom", lambda: self.look(0.0, -89.0)),
                ("Left", lambda: self.look(90.0, 0.0))]

    def _toolbar_group(self, title, widgets):
        """One FreeCAD toolbar: a strip of buttons that you can move.

        FreeCAD makes a QToolBar for each group. The strip drags to another
        place, floats in its own window, and docks on any side of the window.
        The name of the toolbar shows as a tooltip, not as a title.
        """
        bar = QToolBar(title, self)
        bar.setObjectName("cadToolbar_" + re.sub(r"\W+", "_", title))
        bar.setWindowTitle(title)
        bar.setMovable(True)
        bar.setFloatable(True)
        bar.setAllowedAreas(Qt.ToolBarArea.AllToolBarAreas)
        bar.setIconSize(QSize(24, 24))
        bar.setToolTip("[" + title + "]")
        bar.setStyleSheet(
            "QToolBar { border: none; background: transparent;"
            " spacing: 1px; padding: 0px; }"
            "QToolBar QToolButton { padding: 0px; margin: 0px;"
            " border: none; }"
            "QToolBar QToolButton::menu-indicator {"
            " subcontrol-position: bottom right; width: 7px; height: 7px; }"
            "QToolBar::handle:horizontal { width: 9px; }")
        # Keep the strip as wide as its buttons. FreeCAD's strips do not
        # stretch across the whole row.
        bar.setSizePolicy(QSizePolicy.Policy.Maximum,
                          QSizePolicy.Policy.Fixed)
        for widget in widgets:
            bar.addWidget(widget)
        # A FreeCAD toolbar is as wide as its buttons. A main window would
        # stretch it and spread the buttons over the whole row.
        bar.setMaximumWidth(bar.sizeHint().width())
        self.toolbar_rows.append(bar)
        return bar

    def toolbar_sides(self):
        """The side of each toolbar, for a check or a message."""
        return [(bar.windowTitle(), self.toolBarArea(bar).name)
                for bar in self.toolbar_rows]

    def _shape_button(self, label, kind, name, icon=None):
        return self._tool_button(
            label, lambda: self.add_shape(kind, name),
            "Add a " + name.lower() + " on the working plane",
            icon=icon or kind)

    def _sketch_button(self, label, shape):
        def run():
            index = self.sketch_shape.findData(shape)
            if index >= 0:
                self.sketch_shape.setCurrentIndex(index)
            self.new_sketch()
        return self._tool_button(label, run, "A sketch with this outline",
                                 icon=shape)

    def _add_shape_tool(self, kind, name, subtractive=False):
        def run():
            if subtractive and not self.btn_hole.isChecked():
                self.btn_hole.setChecked(True)
            self.add_shape(kind, name)
        return run

    def _primitive_menu(self, label, icon, subtractive=False):
        """A FreeCAD primitive group button: one icon and its menu."""
        items = [(text, self._add_shape_tool(kind, text, subtractive))
                 for text, kind in (("Box", "box"), ("Cylinder", "cylinder"),
                                    ("Sphere", "sphere"), ("Cone", "cone"),
                                    ("Torus", "torus"))]
        return self._menu_button(label, icon, items)

    def _build_workbench_toolbars(self, workbench):
        """The tools of one workbench, named as in FreeCAD."""
        bars = []

        if workbench == "Part Design":
            self.btn_hole = QToolButton()
            self.btn_hole.setText("Hole")
            self.btn_hole.setCheckable(True)
            self._set_tool_icon(self.btn_hole, "hole")
            self.btn_hole.setToolTip("The shape cuts away the solids it touches")
            self.btn_hole.toggled.connect(self._set_hole)
            self.btn_combine = self._tool_button(
                "Boolean", self.combine_shapes,
                "Cut the picked shapes out of the first solid and make one new "
                "shape", icon="boolean")
            helper = self._toolbar_group(
                "Part Design Helper Features",
                [self._tool_button("Create Body", self.group_shapes,
                                   "Put the picked shapes into one named body",
                                   icon="body"),
                 self._menu_button("Create Sketch", "sketch",
                                   [("Sketch on the picked plane", self.add_sketch),
                                    ("Edit the sketch numbers", self._open_tasks)]),
                 self._missing_button("Validate Sketch", "validate"),
                 self._tool_button("Check Geometry", self.check_geometry,
                                   "Report the size and the triangle count",
                                   icon="check"),
                 self._missing_button("Create SubShapeBinder", "binder"),
                 self._tool_button("Clone", self.duplicate,
                                   "Copy the picked shapes", icon="clone")])
            modeling = self._toolbar_group(
                "Part Design Modeling Features",
                [self._tool_button("Pad", self.pad_sketch,
                                   "Add material from the picked sketch",
                                   icon="pad"),
                 self._missing_button("Revolution", "revolution"),
                 self._missing_button("Additive Loft", "add_loft"),
                 self._missing_button("Additive Pipe", "add_pipe"),
                 self._missing_button("Additive Helix", "add_helix"),
                 self._primitive_menu("Additive primitives", "add_box"),
                 self._toolbar_separator(),
                 self._tool_button("Pocket", self.pocket_sketch,
                                   "Cut material with the picked sketch",
                                   icon="pocket"),
                 self.btn_hole,
                 self._missing_button("Groove", "groove"),
                 self._missing_button("Subtractive Loft", "sub_loft"),
                 self._missing_button("Subtractive Pipe", "sub_pipe"),
                 self._missing_button("Subtractive Helix", "sub_helix"),
                 self._primitive_menu("Subtractive primitives", "sub_box",
                                      subtractive=True),
                 self._toolbar_separator(),
                 self.btn_combine])
            dress = self._toolbar_group(
                "Part Design Dress-Up Features",
                [self._tool_button("Fillet", self._open_dress_up,
                                   "Round the edges: set the size in the Tasks tab",
                                   icon="fillet"),
                 self._tool_button("Chamfer", self._open_dress_up,
                                   "Cut the edges: set the size in the Tasks tab",
                                   icon="chamfer"),
                 self._missing_button("Draft", "draft"),
                 self._tool_button("Thickness", self._open_dress_up,
                                   "Hollow the shape: set the wall in the Tasks tab",
                                   icon="thickness"),
                 self._missing_button("Defeaturing", "defeaturing")])
            transform = self._toolbar_group(
                "Part Design Transformation Features",
                [self._missing_button("Mirrored", "mirrored"),
                 self._missing_button("Linear Pattern", "linear_pattern"),
                 self._missing_button("Polar Pattern", "polar_pattern"),
                 self._missing_button("Circular Pattern", "circular_pattern"),
                 self._missing_button("Path Pattern", "path_pattern"),
                 self._missing_button("Point Pattern", "point_pattern"),
                 self._missing_button("MultiTransform", "multi_transform")])
            bars = [helper, modeling, dress, transform]
        elif workbench == "Sketcher":
            geometry = self._toolbar_group(
                "Sketcher Geometries",
                [self._sketch_button("Create Rectangle", "rect"),
                 self._sketch_button("Create Circle", "circle"),
                 self._sketch_button("Create Polygon", "polygon")])
            equal = QToolButton()
            equal.setText("Equal Sides")
            equal.setCheckable(True)
            self._set_tool_icon(equal, "equal")
            equal.setToolTip("Keep the width and the height equal")
            equal.toggled.connect(self.sketch_equal.setChecked)
            self.sketch_equal.toggled.connect(equal.setChecked)
            constraints = self._toolbar_group(
                "Sketcher Constraints",
                [equal, self._tool_button("Delete Constraint",
                                          self.delete_constraint,
                                          "Remove the picked constraint",
                                          icon="constraint_off")])
            bars = [geometry, constraints,
                    self._toolbar_group(
                        "Sketcher Tools",
                        [self._tool_button("Close Sketch", self._open_tasks,
                                           "Open the sketch numbers",
                                           icon="close")])]
        else:
            cut = self._tool_button(
                "Cut", self.combine_shapes,
                "Cut the picked shapes out of the first solid", icon="cut")
            primitives = self._toolbar_group(
                "Part Primitives",
                [self._shape_button("Box", "box", "Box", "part_box"),
                 self._shape_button("Cylinder", "cylinder", "Cylinder",
                                    "part_cylinder"),
                 self._shape_button("Sphere", "sphere", "Sphere",
                                    "part_sphere"),
                 self._shape_button("Cone", "cone", "Cone", "part_cone"),
                 self._shape_button("Torus", "torus", "Torus",
                                    "part_torus")])
            bars = [primitives,
                    self._toolbar_group("Part Booleans", [cut])]
        for bar in bars:
            self.addToolBar(Qt.ToolBarArea.TopToolBarArea, bar)
        return bars

    def _build_common_toolbars(self):
        """The toolbars that stay on every workbench, as in FreeCAD.

        FreeCAD lists File, Edit, Workbench, View, Structure and Help for
        every workbench. This app holds two rows of them, then the tools of
        the workbench below.
        """
        app = self.app_ref
        self.btn_undo = self._tool_button("Undo", self.undo, "Step back",
                                         icon="undo")
        self.btn_redo = self._tool_button("Redo", self.redo, "Step forward",
                                         icon="redo")
        self.btn_dup = self._tool_button("Duplicate", self.duplicate,
                                         icon="duplicate")
        self.btn_del = self._tool_button("Delete", self.delete, icon="delete")
        self.btn_group = self._tool_button(
            "Create Body", self.group_shapes,
            "Put the picked shapes into one named body", icon="body")
        self.btn_ungroup = self._tool_button("Ungroup", self.ungroup_shapes,
                                            icon="ungroup")
        self.btn_group_show = QToolButton()
        self.btn_group_show.setText("Show Body")
        self.btn_group_show.setCheckable(True)
        self._set_tool_icon(self.btn_group_show, "show_body")
        self.btn_group_show.setToolTip("Show or hide the picked body")
        self.btn_group_show.toggled.connect(self._toggle_group_shown)
        self.btn_import = self._tool_button(
            "Import", self.import_stl, "Open an STL or OBJ file",
            icon="import")
        self.btn_export = self._tool_button(
            "Export STL", self.export_stl, "Save the shapes as an STL file",
            icon="export")
        self.btn_export_obj = self._tool_button(
            "Export OBJ", self.export_obj, "Save the shapes as an OBJ file",
            icon="export_obj")
        self.btn_clear = self._tool_button("Clear All", self.clear,
                                          icon="clear")

        file_bar = self._toolbar_group(
            "File",
            [self._tool_button("New", lambda: app._open_object_editor(),
                               "A new empty 3D document", icon="new"),
             self._tool_button("Open", lambda: app.open_3d_object(),
                               "Open an STL or OBJ file in a new tab",
                               icon="open"),
             self._tool_button("Save", lambda: app.save_project(),
                               "Save the project", icon="save"),
             self.btn_import, self.btn_export, self.btn_export_obj,
             self.btn_clear])
        edit_bar = self._toolbar_group(
            "Edit", [self.btn_undo, self.btn_redo, self._toolbar_separator(),
                     self._tool_button("Refresh", self.refresh,
                                       "Rebuild the view", icon="refresh")])
        work_bar = self._toolbar_group("Workbench", [self.workbench_combo])
        view_bar = self._toolbar_group(
            "View",
            [self._tool_button("Fit all", self.fit_view,
                               "Fit everything in the view", icon="fit"),
             self._tool_button("Fit selection", self.fit_selection,
                               "Fit the picked shape in the view",
                               icon="fit_selection"),
             self._menu_button("Standard views", "view_group",
                               self._view_items()),
             self._missing_button("Align to selection", "align"),
             self._missing_button("Draw style", "draw_style"),
             self._missing_button("Measure", "measure"),
             self._missing_button("Mass properties", "mass")])
        structure_bar = self._toolbar_group(
            "Structure",
            [self._tool_button("Part", self.new_body,
                               "A new empty part with its Origin planes",
                               icon="part_container"),
             self._tool_button("Group", self.group_shapes,
                               "Put the picked shapes in a named group",
                               icon="group"),
             self._missing_button("Link", "link"),
             self._missing_button("Var set", "varset"),
             self.btn_group, self.btn_ungroup, self.btn_group_show])
        help_bar = self._toolbar_group(
            "Help",
            [self._tool_button("What's this?", app._show_help,
                               "Shortcuts and tool guide", icon="whats_this")])

        bars = [file_bar, edit_bar, work_bar, view_bar, structure_bar,
                help_bar]
        for bar in bars:
            self.addToolBar(Qt.ToolBarArea.TopToolBarArea, bar)
        self.common_bar = bars[0]
        return bars

    def eventFilter(self, watched, event):
        if watched is getattr(self, "view", None) and \
                event.type() == QEvent.Type.Resize:
            self._place_nav_cube()
        return super().eventFilter(watched, event)

    def _place_nav_cube(self):
        cube = getattr(self, "nav_cube", None)
        if cube is None:
            return
        cube.move(max(6, self.view.width() - cube.width() - 12), 34)
        cube.raise_()

    def _set_workbench(self, name):
        """Show the toolbars of one workbench, as FreeCAD does."""
        self.current_workbench = name
        for workbench, bars in self.workbench_toolbars.items():
            for bar in bars:
                bar.setVisible(workbench == name)

    def _show_tasks(self):
        """Show the Tasks tab, as FreeCAD does when a tool needs it."""
        self.combo_tabs.setTabVisible(1, True)
        self.combo_tabs.setCurrentIndex(1)

    def _open_tasks(self):
        self._show_tasks()

    def _open_dress_up(self):
        self._show_tasks()
        obj = self.scene.current()
        if obj is None:
            self.info.setText("Pick a shape first.")
            return
        self.info.setText("Set the dress-up size in the Dress-Up Features box, "
                          "on the Tasks tab.")

    # --- the start page ---------------------------------------------------
    def _show_start_page(self):
        """Open the Start page again from the Start button."""
        page = self.start_page
        self._start_hidden = False
        self._start_shown = True
        page.refresh_lists(getattr(self.app_ref, "recent_files", []))
        page.setVisible(True)
        self.view.setVisible(False)
        self.nav_cube.setVisible(False)
        self.info.setText("Start page. Pick a tile, a recent file or an "
                          "example.")

    def _units_changed(self, _index=0):
        """Read the CAD and Dimension boxes into the length format."""
        unit, factor = self.cad_units_combo.currentData()
        self.cad_unit = unit
        self.cad_factor = factor
        self.cad_decimals = int(self.dimension_combo.currentData() or 2)
        self.refresh()
        names = {"mm": "millimetres", "cm": "centimetres", "in": "inches"}
        self.info.setText(
            "Lengths show in %s, with %d decimal(s)."
            % (names.get(unit, unit), self.cad_decimals))

    def _fmt_mm(self, value):
        """One length in the unit and decimals the status bar shows."""
        return "%.*f %s" % (self.cad_decimals, float(value) * self.cad_factor,
                             self.cad_unit)

    def _set_start_hidden(self, hidden):
        self._start_hidden = bool(hidden)
        self._update_start_page()

    def _update_start_page(self):
        """Show the FreeCAD start page while the scene is empty."""
        page = getattr(self, "start_page", None)
        if page is None:
            return
        empty = not self.scene.objects and not self.scene.assemblies
        show = empty and not getattr(self, "_start_hidden", False)
        if getattr(self, "_start_shown", None) != show:
            self._start_shown = show
            page.setVisible(show)
            self.view.setVisible(not show)
            cube = getattr(self, "nav_cube", None)
            if cube is not None:
                cube.setVisible(not show)
        if show:
            page.refresh_lists(getattr(self.app_ref, "recent_files", []))
        else:
            self._place_nav_cube()

    def _start_action(self, key, payload=None):
        """Do what a tile, a card or the footer button asks for."""
        if key == "body":
            self.new_body("Body")
        elif key == "assembly":
            self.new_body("Assembly")
        elif key == "draft":
            index = self.sketch_plane.findData("xy")
            if index >= 0:
                self.sketch_plane.setCurrentIndex(index)
            self.sketch_shape.setCurrentIndex(0)
            self.new_sketch()
        elif key == "bim":
            self._new_wall()
        elif key == "empty":
            self._start_hidden = True
            self._update_start_page()
            self.info.setText("Blank 3D file. The toolbar is ready for a shape.")
        elif key == "open":
            self.app_ref.open_3d_object()
        elif key == "recent":
            if isinstance(payload, str) and os.path.isfile(payload):
                self.app_ref.open_3d_object(payload)
            else:
                self.info.setText("That file is not on the disk any more.")
        elif key == "example":
            self._load_example(payload)

    def new_body(self, label="Body"):
        """Make an empty body with its Origin planes, as FreeCAD does."""
        self.scene.begin()
        name = label
        if name in self.scene.assemblies:
            count = 2
            while "%s %d" % (label, count) in self.scene.assemblies:
                count += 1
            name = "%s %d" % (label, count)
        self.scene.assemblies[name] = {"visible": True,
                                       "rot": [0.0, 0.0, 0.0],
                                       "empty": True}
        self.scene.touch()
        self.scene._last_push = 0.0
        self.selected_group = name
        self.scene.selected = -1
        self.after_scene_change(True)
        self.app_ref.status_label.setText(
            "New body “%s”. Pick a plane under Origin, then press "
            "Create Sketch." % name)
        return name

    def _new_wall(self):
        """BIM needs its own workbench, so start the file with a plain wall."""
        self.scene.begin()
        wall = self.scene.add("box", "Wall")
        wall.size = [2400.0, 120.0, 2700.0]
        wall.color = "#d6cbb8"
        set_object_bottom(wall, 0.0)
        self.scene.touch()
        self.scene._last_push = 0.0
        self.selected_group = None
        self.after_scene_change(True)
        self.info.setText("A 2400 x 120 x 2700 mm wall stands on the floor. "
                          "This version has no BIM workbench, so the wall is a box.")

    def _load_example(self, key):
        """Open one of the sample scenes as a new body."""
        scene = build_example(key)
        self.scene.begin()
        self.scene.objects = scene.objects
        self.scene.assemblies = scene.assemblies
        self.scene.counters = scene.counters
        self.scene.selected = -1
        self.selected_group = None
        self.scene.touch()
        self.scene._last_push = 0.0
        self.after_scene_change(True)
        self.fit_view()
        title = {k: t for t, _note, k in START_EXAMPLES}.get(key, "Example")
        self.app_status_note(title)

    def app_status_note(self, title):
        self.app_ref.status_label.setText(
            "%s is open as a body. Press Exact Solid to rebuild it in FreeCAD."
            % title)

    def _build_combo_view(self):
        """The left panel of FreeCAD: Model and Tasks on two tabs."""
        panel = QWidget()
        panel.setFixedWidth(280)
        wrap = QVBoxLayout(panel)
        wrap.setContentsMargins(0, 0, 0, 0)
        self.combo_tabs = QTabWidget()

        model = QWidget()
        model_layout = QVBoxLayout(model)
        model_layout.setContentsMargins(2, 2, 2, 2)
        split = QSplitter(Qt.Orientation.Vertical)
        self.tree = QTreeWidget()
        # FreeCAD's tree has no header and draws its own row background.
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(14)
        self.tree.setUniformRowHeights(True)
        self.tree.setStyleSheet(FREECAD_TREE_STYLE)
        self.tree.setItemDelegate(FreeCadTreeDelegate(self.tree))
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setToolTip("Ctrl+click or Shift+click to pick several shapes, "
                             "then press Create Body.")
        self.tree.itemSelectionChanged.connect(self._tree_selection_changed)
        self.tree.itemDoubleClicked.connect(self._tree_double_clicked)
        split.addWidget(self.tree)
        self.prop_tabs = QTabWidget()
        self.prop_data = self._make_prop_table()
        self.prop_view = self._make_prop_table()
        self.prop_tabs.addTab(self.prop_data, "Data")
        self.prop_tabs.addTab(self.prop_view, "View")
        split.addWidget(self.prop_tabs)
        split.setSizes([300, 220])
        model_layout.addWidget(split)
        self.combo_tabs.addTab(model, "Model")
        self.combo_tabs.addTab(self._build_tasks_page(), "Tasks")
        # FreeCAD shows the Tasks tab only when a tool opens a task panel.
        self.combo_tabs.setTabVisible(1, False)
        wrap.addWidget(self.combo_tabs)
        return panel

    def _make_prop_table(self):
        """A property table drawn the FreeCAD way: two columns, thin lines."""
        table = QTableWidget(0, 2)
        table.setHorizontalHeaderLabels(["Property", "Value"])
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setShowGrid(False)
        table.setFrameShape(QFrame.Shape.NoFrame)
        table.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        table.setStyleSheet(FREECAD_TABLE_STYLE)
        table.setItemDelegate(FreeCadPropertyDelegate(table))
        table.verticalHeader().setDefaultSectionSize(22)
        table.horizontalHeader().setStretchLastSection(True)
        table.horizontalHeader().setHighlightSections(False)
        return table

    def _build_tasks_page(self):
        page = QScrollArea()
        page.setWidgetResizable(True)
        page.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        column = QVBoxLayout(inner)
        column.setContentsMargins(4, 4, 4, 4)
        column.setSpacing(5)

        self.fields = {}
        for group_name, keys, labels, low, high in (
                ("Placement", ("x", "y", "z"), ("X", "Y", "Z"), -500.0, 500.0),
                ("Angle", ("rx", "ry", "rz"), ("X", "Y", "Z"), -360.0, 360.0),
                ("Length, Width, Height", ("sx", "sy", "sz"), ("X", "Y", "Z"),
                 1.0, 500.0)):
            box = QGroupBox(group_name)
            row = QHBoxLayout(box)
            row.setSpacing(3)
            for key, label in zip(keys, labels):
                col = QVBoxLayout()
                tag = QLabel(label)
                tag.setStyleSheet("color: #a1a1aa;")
                spin = QDoubleSpinBox()
                spin.setRange(low, high)
                spin.setDecimals(1)
                spin.setSingleStep(1.0)
                spin.setKeyboardTracking(False)
                spin.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
                spin.setMinimumWidth(62)
                spin.valueChanged.connect(self._field_changed)
                if key == "z":
                    spin.setToolTip("Height of the bottom of the shape above the "
                                    "working plane. 0 means it stands on the plane.")
                col.addWidget(tag)
                col.addWidget(spin)
                row.addLayout(col)
                self.fields[key] = spin
            column.addWidget(box)

        resize_row = QHBoxLayout()
        resize_row.addWidget(QLabel("Handle"))
        self.resize_combo = QComboBox()
        for text, key in (("All axes", -1), ("X only", 0), ("Y only", 1),
                          ("Z only", 2)):
            self.resize_combo.addItem(text, key)
        self.resize_combo.setToolTip("The axis that the green handle changes")
        resize_row.addWidget(self.resize_combo)
        column.addLayout(resize_row)

        shape_box = QGroupBox("Dress-Up Features")
        shape_form = QGridLayout(shape_box)
        shape_form.setSpacing(3)
        self.mod_fields = {}
        for row_number, (key, label, tip) in enumerate((
                ("fillet", "Fillet", "Round the edges of a box"),
                ("chamfer", "Chamfer", "Cut the edges of a box at 45 degrees"),
                ("shell", "Thickness", "Hollow the shape, with this wall thickness"),
                ("thread", "Thread pitch", "Add a helical thread to a cylinder"),
                ("thread_depth", "Thread depth", "How deep the thread ridge is"))):
            tag = QLabel(label)
            tag.setStyleSheet("color: #a1a1aa;")
            spin = QDoubleSpinBox()
            spin.setRange(0.0, 60.0 if key != "thread_depth" else 10.0)
            spin.setDecimals(1)
            spin.setSingleStep(0.5)
            spin.setKeyboardTracking(False)
            spin.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
            spin.setMinimumWidth(62)
            spin.setToolTip(tip)
            spin.valueChanged.connect(self._mod_changed)
            shape_form.addWidget(tag, row_number, 0)
            shape_form.addWidget(spin, row_number, 1)
            self.mod_fields[key] = spin
        column.addWidget(shape_box)

        sketch_box = QGroupBox("Sketch")
        sketch_form = QGridLayout(sketch_box)
        sketch_form.setSpacing(3)
        self.sketch_plane = QComboBox()
        for text, key in (("XY floor", "xy"), ("XZ front", "xz"), ("YZ side", "yz")):
            self.sketch_plane.addItem(text, key)
        self.sketch_shape = QComboBox()
        for text, key in (("Rectangle", "rect"), ("Circle", "circle"),
                          ("Polygon", "polygon")):
            self.sketch_shape.addItem(text, key)
        self.sketch_sides = QSpinBox()
        self.sketch_sides.setRange(3, 12)
        self.sketch_sides.setValue(6)
        self.sketch_sides.setToolTip("A regular polygon keeps equal sides and "
                                     "equal angles")
        self.sketch_w = QDoubleSpinBox()
        self.sketch_h = QDoubleSpinBox()
        self.sketch_d = QDoubleSpinBox()
        for spin, value, top in ((self.sketch_w, 30.0, 300.0),
                                 (self.sketch_h, 20.0, 300.0),
                                 (self.sketch_d, 10.0, 300.0)):
            spin.setRange(1.0, top)
            spin.setDecimals(1)
            spin.setSingleStep(1.0)
            spin.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
            spin.setMinimumWidth(62)
            spin.setValue(value)
        self.sketch_shape.currentIndexChanged.connect(self._sketch_shape_changed)
        labels = (("Plane", self.sketch_plane), ("Shape", self.sketch_shape),
                  ("Sides", self.sketch_sides), ("Width", self.sketch_w),
                  ("Height", self.sketch_h), ("Pad", self.sketch_d))
        for row, (text, widget) in enumerate(labels):
            tag = QLabel(text)
            tag.setStyleSheet("color: #a1a1aa;")
            sketch_form.addWidget(tag, row, 0)
            sketch_form.addWidget(widget, row, 1)
        self.sketch_equal = QCheckBox("Equal sides")
        self.sketch_equal.setToolTip("Keep the width and the height equal")
        sketch_form.addWidget(self.sketch_equal, len(labels), 0, 1, 2)
        self.sketch_note = QLabel("The edges stay horizontal and vertical. The "
                                  "numbers set the sketch, so it stays exact.")
        self.sketch_note.setStyleSheet("color: #a1a1aa;")
        self.sketch_note.setWordWrap(True)
        sketch_form.addWidget(self.sketch_note, len(labels) + 1, 0, 1, 2)
        column.addWidget(sketch_box)

        feature_box = QGroupBox("Feature")
        feature_row = QHBoxLayout(feature_box)
        feature_row.addWidget(QLabel("Depth"))
        self.pad_depth_field = QDoubleSpinBox()
        self.pad_depth_field.setRange(0.5, 500.0)
        self.pad_depth_field.setDecimals(1)
        self.pad_depth_field.setKeyboardTracking(False)
        self.pad_depth_field.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        self.pad_depth_field.valueChanged.connect(self._pad_depth_changed)
        feature_row.addWidget(self.pad_depth_field)
        feature_row.addWidget(self._tool_button("Rebuild", self._rebuild_feature))
        column.addWidget(feature_box)

        tasks_box = QGroupBox("Sketch Constraints")
        tasks_column = QVBoxLayout(tasks_box)
        self.sketch_info = QLabel("No sketch yet. Press Create Sketch.")
        self.sketch_info.setWordWrap(True)
        self.sketch_info.setStyleSheet("color: #a1a1aa;")
        tasks_column.addWidget(self.sketch_info)
        self.constraint_list = QListWidget()
        self.constraint_list.setMinimumHeight(90)
        self.constraint_list.setToolTip("The constraints that hold the sketch. "
                                        "Pick one and press Delete Constraint.")
        tasks_column.addWidget(self.constraint_list)
        task_row = QHBoxLayout()
        task_row.addWidget(self._tool_button("Line", self.add_loose_line,
                                             "Add a line to the sketch"))
        task_row.addWidget(self._tool_button("Pad", self.pad_sketch,
                                             "Add material from the sketch"))
        task_row.addWidget(self._tool_button("Pocket", self.pocket_sketch,
                                             "Cut material with the sketch"))
        task_row.addWidget(self._tool_button("Delete Constraint",
                                             self.delete_constraint))
        tasks_column.addLayout(task_row)
        column.addWidget(tasks_box)

        snap_row = QHBoxLayout()
        snap_row.addWidget(QLabel("Snap"))
        self.snap_combo = QComboBox()
        for text, value in (("Off", 0.0), ("1 mm", 1.0), ("5 mm", 5.0),
                            ("10 mm", 10.0)):
            self.snap_combo.addItem(text, value)
        self.snap_combo.setCurrentIndex(1)
        self.snap_combo.currentIndexChanged.connect(self._snap_changed)
        snap_row.addWidget(self.snap_combo)
        column.addLayout(snap_row)
        column.addStretch()
        page.setWidget(inner)
        return page

    # --- tree and property view -------------------------------------------
    def row_count(self):
        return len(self._row_items)

    def row_text(self, row):
        if 0 <= row < len(self._row_items):
            return self._row_items[row].text(0)
        return ""

    def select_row(self, row):
        if 0 <= row < len(self._row_items):
            self.tree.setCurrentItem(self._row_items[row])

    def extend_selection(self, row):
        if 0 <= row < len(self._row_items):
            self._row_items[row].setSelected(True)

    def selected_rows(self):
        rows = []
        for item in self.tree.selectedItems():
            try:
                rows.append(self._row_data[self._row_items.index(item)])
            except ValueError:
                continue
        return rows

    def _tree_selection_changed(self):
        if self._syncing:
            return
        items = self.tree.selectedItems()
        if not items:
            return
        marker = items[0].data(0, Qt.ItemDataRole.UserRole)
        if isinstance(marker, str) and marker.startswith("plane:"):
            key = marker.split(":", 1)[1]
            index = self.sketch_plane.findData(key)
            if index >= 0:
                self.sketch_plane.setCurrentIndex(index)
            self.info.setText("%s picked. Press Create Sketch to sketch on it."
                              % items[0].text(0))
            return
        try:
            row = self._row_items.index(items[0])
        except ValueError:
            return
        self._row_clicked(row)

    def _tree_double_clicked(self, _item, _column):
        self._show_tasks()

    def _tree_changed_to_sketch(self):
        obj = self.scene.current()
        return obj is not None and obj.kind == "sketch"

    def _sync_tree_selection(self):
        row = self._row_for_selection()
        if row is None or row >= len(self._row_items):
            return
        item = self._row_items[row]
        if self.tree.currentItem() is item:
            return
        self._syncing = True
        try:
            self.tree.setCurrentItem(item)
        finally:
            self._syncing = False

    def _fill_props(self):
        """Fill the Data and View tables with FreeCAD's property groups."""
        for table in (self.prop_data, self.prop_view):
            table.setRowCount(0)
            table.clearSpans()
        group = self.selected_group
        obj = self.scene.current()
        if group is not None:
            info = self.scene.assemblies.get(group, {})
            centre = self._group_centre(group)
            rot = info.get("rot", [0.0, 0.0, 0.0])
            data = [("Base", None),
                    ("Label", group), ("Type", "Body"),
                    ("Shapes", str(len(self.scene.assembly_members(group)))),
                    ("Placement", None),
                    ("Placement.X (mm)", "%.3f" % centre[0]),
                    ("Placement.Y (mm)", "%.3f" % centre[1]),
                    ("Placement.Z (mm)", "%.3f" % self._group_bottom(group)),
                    ("Angle", None),
                    ("Angle.X (deg)", "%.3f" % float(rot[0])),
                    ("Angle.Y (deg)", "%.3f" % float(rot[1])),
                    ("Angle.Z (deg)", "%.3f" % float(rot[2]))]
            view = [("Base", None),
                    ("Visibility",
                     "true" if info.get("visible", True) else "false")]
        elif obj is not None:
            data = [("Base", None),
                    ("Label", obj.name),
                    ("Type", SHAPE_LABELS.get(obj.kind, obj.kind)),
                    ("Body", obj.assembly or "-"),
                    ("Dimensions", None),
                    ("Length (mm)", "%.3f" % obj.size[0]),
                    ("Width (mm)", "%.3f" % obj.size[1]),
                    ("Height (mm)", "%.3f" % obj.size[2]),
                    ("Placement", None),
                    ("Placement.X (mm)", "%.3f" % obj.pos[0]),
                    ("Placement.Y (mm)", "%.3f" % obj.pos[1]),
                    ("Placement.Z (mm)", "%.3f" % object_bottom(obj)),
                    ("Angle", None),
                    ("Angle.X (deg)", "%.3f" % obj.rot[0]),
                    ("Angle.Y (deg)", "%.3f" % obj.rot[1]),
                    ("Angle.Z (deg)", "%.3f" % obj.rot[2])]
            view = [("Base", None),
                    ("Visibility", "true" if obj.visible else "false"),
                    ("Pocket", "true" if obj.hole else "false"),
                    ("Shape", None),
                    ("Fillet (mm)", "%g" % obj.fillet),
                    ("Chamfer (mm)", "%g" % obj.chamfer),
                    ("Thickness (mm)", "%g" % obj.shell),
                    ("Thread (mm)", "%g" % obj.thread)]
        else:
            return
        for table, rows in ((self.prop_data, data), (self.prop_view, view)):
            table.setRowCount(len(rows))
            for index, (name, value) in enumerate(rows):
                item = QTableWidgetItem(name)
                if value is None:
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                    item.setData(Qt.ItemDataRole.UserRole, "section")
                    item.setFlags(Qt.ItemFlag.ItemIsEnabled)
                    table.setItem(index, 0, item)
                    table.setItem(index, 1, QTableWidgetItem(""))
                    table.setSpan(index, 0, 1, 2)
                    table.setRowHeight(index, 20)
                    continue
                item.setFlags(Qt.ItemFlag.ItemIsEnabled |
                              Qt.ItemFlag.ItemIsSelectable)
                value_item = QTableWidgetItem(str(value))
                value_item.setFlags(Qt.ItemFlag.ItemIsEnabled)
                table.setItem(index, 0, item)
                table.setItem(index, 1, value_item)
                table.setRowHeight(index, 22)
            table.resizeColumnToContents(0)
            table.setColumnWidth(0, max(160, min(210, table.columnWidth(0))))

    def check_geometry(self):
        """Report the size and the triangle count of the picked shape."""
        obj = self.scene.current()
        if obj is None:
            self.info.setText("Pick a shape first.")
            return
        self.info.setText("%s: %s x %s x %s, %d triangles"
                          % (obj.name, self._fmt_mm(obj.size[0]),
                             self._fmt_mm(obj.size[1]),
                             self._fmt_mm(obj.size[2]), len(obj.mesh)))

    def set_scene(self, scene):
        self.scene = scene if scene is not None else Scene3D()
        self.view._cache_key = None
        self.refresh()

    def after_scene_change(self, dirty=False):
        """Rebuild the view and the numbers after undo, redo or a change."""
        self.view._cache_key = None
        self.refresh()
        self.view.update()
        if dirty:
            self._mark_dirty()

    def _mark_dirty(self):
        """Tell the window that this tab has unsaved work."""
        marker = getattr(self.app_ref, "_mark_3d_dirty", None)
        if callable(marker):
            marker()

    def _scene_rows(self):
        """List rows: loose shapes first, then each assembly with its members."""
        rows = [("object", index) for index, obj in enumerate(self.scene.objects)
                if not obj.assembly]
        names = list(self.scene.assemblies)
        for obj in self.scene.objects:
            if obj.assembly and obj.assembly not in names:
                names.append(obj.assembly)
        for name in names:
            rows.append(("group", name))
            rows.extend(("object", index)
                        for index, obj in enumerate(self.scene.objects)
                        if obj.assembly == name)
        return rows

    def _row_for_selection(self):
        if self.selected_group:
            for row, (kind, value) in enumerate(self._row_data):
                if kind == "group" and value == self.selected_group:
                    return row
            return None
        for row, (kind, value) in enumerate(self._row_data):
            if kind == "object" and value == self.scene.selected:
                return row
        return None

    def refresh(self):
        self._validate_group()
        self._syncing = True
        try:
            self.tree.clear()
            self._row_data = self._scene_rows()
            self._row_items = []
            body_item = None
            for kind, value in self._row_data:
                if kind == "group":
                    shown = self.scene.assemblies.get(value, {}).get("visible", True)
                    count = len(self.scene.assembly_members(value))
                    item = QTreeWidgetItem([value])
                    font = item.font(0)
                    font.setBold(True)
                    item.setFont(0, font)
                    item.setIcon(0, cad_icon("body"))
                    tip = "A named body with %d shape(s)." % count
                    if not shown:
                        tip += " It is hidden."
                    item.setToolTip(0, tip)
                    self.tree.addTopLevelItem(item)
                    origin = QTreeWidgetItem(["Origin"])
                    origin.setToolTip(0, "The three base planes of this body.")
                    for plane, key in (("XY_Plane", "xy"), ("XZ_Plane", "xz"),
                                       ("YZ_Plane", "yz")):
                        child = QTreeWidgetItem([plane])
                        child.setData(0, Qt.ItemDataRole.UserRole, "plane:" + key)
                        child.setToolTip(0, "Pick this plane, then press Create Sketch.")
                        origin.addChild(child)
                    item.addChild(origin)
                    self._row_items.append(item)
                    body_item = item
                    continue
                obj = self.scene.objects[value]
                item = QTreeWidgetItem([obj.name])
                icon_key = TREE_KIND_ICONS.get(obj.kind)
                if icon_key:
                    item.setIcon(0, cad_icon(icon_key))
                item.setToolTip(0, "%s: %s x %s x %s"
                                % (obj.name, self._fmt_mm(obj.size[0]),
                                   self._fmt_mm(obj.size[1]),
                                   self._fmt_mm(obj.size[2])))
                if obj.hole:
                    item.setForeground(0, QBrush(QColor("#f87171")))
                if obj.assembly and body_item is not None:
                    body_item.addChild(item)
                else:
                    self.tree.addTopLevelItem(item)
                self._row_items.append(item)
            self.tree.expandAll()
            row = self._row_for_selection()
            if row is not None:
                self.tree.setCurrentItem(self._row_items[row])
        finally:
            self._syncing = False
        self.selection_changed()
        self._update_start_page()

    def _validate_group(self):
        """Drop a group selection that undo or a delete made invalid."""
        if self.selected_group is None:
            return
        members = self.scene.assembly_members(self.selected_group)
        if not members:
            info = self.scene.assemblies.get(self.selected_group)
            if info is None or not info.get("empty"):
                self.scene.assemblies.pop(self.selected_group, None)
                self.selected_group = None
                self.scene.selected = -1

    def _picked_shape(self):
        """A click in the view picks one shape, never a group."""
        self.selected_group = None
        self.selection_changed()

    # --- the mouse in the view -------------------------------------------
    def selection_indices(self):
        """The shapes a mouse drag should change: the group, or one shape."""
        if self.selected_group:
            return [index for index, obj in enumerate(self.scene.objects)
                    if obj.assembly == self.selected_group]
        obj = self.scene.current()
        if obj is None:
            return []
        if obj.assembly:
            return [index for index, other in enumerate(self.scene.objects)
                    if other.assembly == obj.assembly]
        return [self.scene.selected]

    def select_index(self, index):
        self.selected_group = None
        self.scene.selected = index
        self.selection_changed()

    def begin_mouse_edit(self):
        """Remember the start of a mouse drag. A plain click makes no undo step."""
        self._drag_start = []
        for index in self.selection_indices():
            obj = self.scene.objects[index]
            self._drag_start.append((index, list(obj.pos), list(obj.size),
                                     object_bottom(obj)))
        self._drag_pushed = False

    def _ensure_drag_step(self):
        if not self._drag_pushed:
            self.scene.begin()
            self._drag_pushed = True

    def drag_move(self, step):
        """Move the picked body by one small step from the mouse."""
        if not self._drag_start:
            return
        self._ensure_drag_step()
        for index in self.selection_indices():
            obj = self.scene.objects[index]
            obj.pos = [round(obj.pos[k] + float(step[k]), 3) for k in range(3)]
        self.scene.touch()
        self.view._cache_key = None
        self.view.update()

    def resize_axis(self):
        """-1 for all axes, or 0, 1, 2 for X, Y, Z."""
        value = self.resize_combo.currentData()
        return -1 if value is None else int(value)

    def drag_scale(self, factor, axis=-1):
        """Grow or shrink the picked body around its middle, on one axis or all."""
        if not self._drag_start:
            return
        self._ensure_drag_step()
        factor = max(0.1, min(10.0, float(factor)))
        axis = -1 if axis is None else int(axis)
        if axis >= 0:
            axis = min(2, axis)
        centre = [sum(pos[k] for _index, pos, _size, _bottom in self._drag_start)
                  / len(self._drag_start) for k in range(3)]
        for index, pos, size, bottom in self._drag_start:
            obj = self.scene.objects[index]
            if axis < 0:
                bigger = [max(1.0, round(value * factor, 2)) for value in size]
                scale_mesh_object(obj, obj.size, bigger)
                obj.size = bigger
                obj.pos = [round(centre[k] + (pos[k] - centre[k]) * factor, 3)
                           for k in range(3)]
            else:
                bigger = list(obj.size)
                bigger[axis] = max(1.0, round(size[axis] * factor, 2))
                scale_mesh_object(obj, obj.size, bigger)
                obj.size = bigger
                obj.pos[axis] = round(centre[axis] + (pos[axis] - centre[axis]) * factor, 3)
            if axis < 0 or axis == 2:
                # A taller or shorter shape keeps its base where it was.
                set_object_bottom(obj, bottom)
        self.scene.touch()
        self.view._cache_key = None
        self.view.update()

    def end_mouse_edit(self):
        if not self._drag_start:
            return
        if not self._drag_pushed:
            self._drag_start = None
            return
        snap = self.scene.snap
        if snap > 0:
            for index, _pos, _size, _bottom in self._drag_start:
                obj = self.scene.objects[index]
                obj.pos[0] = round(obj.pos[0] / snap) * snap
                obj.pos[1] = round(obj.pos[1] / snap) * snap
                # Snap the base, not the middle, so the shape stays on its height.
                set_object_bottom(obj, round(object_bottom(obj) / snap) * snap)
        self._drag_start = None
        self.scene._last_push = 0.0
        self.scene.touch()
        self.after_scene_change(True)

    def selection_changed(self):
        self._validate_group()
        obj = self.scene.current()
        group = self.selected_group
        self._syncing = True
        try:
            has_object = obj is not None
            for spin in list(self.fields.values()) + list(self.mod_fields.values()):
                spin.setEnabled(has_object)
            for key in ("x", "y", "z", "rx", "ry", "rz"):
                self.fields[key].setEnabled(has_object or group is not None)
            if self.btn_hole is not None:
                self.btn_hole.setEnabled(has_object)
            self.btn_dup.setEnabled(has_object)
            self.btn_del.setEnabled(has_object)
            self.btn_group.setEnabled(has_object or group is not None)
            self.btn_ungroup.setEnabled(bool(group or (has_object and obj.assembly)))
            self.btn_group_show.setEnabled(group is not None)
            if group is not None:
                centre = self._group_centre(group)
                self.fields["x"].setValue(float(centre[0]))
                self.fields["y"].setValue(float(centre[1]))
                self.fields["z"].setValue(float(self._group_bottom(group)))
                info = self.scene.assemblies.get(group, {})
                for key, value in zip(("rx", "ry", "rz"),
                                      info.get("rot", [0.0, 0.0, 0.0])):
                    self.fields[key].setValue(float(value))
                shown = self.scene.assemblies.get(group, {}).get("visible", True)
                self.btn_group_show.setChecked(shown)
                self.btn_group_show.setText("Show Group" if shown else "Hidden: Show Group")
                self.info.setText(f"Assembly \u201c{group}\u201d has "
                                  f"{len(self.scene.assembly_members(group))} shape(s). "
                                  f"X, Y and Z move them; RX, RY and RZ turn the body "
                                  f"around its middle.")
            else:
                if has_object:
                    if self.btn_hole is not None:
                        self.btn_hole.setChecked(obj.hole)
                    values = {"x": obj.pos[0], "y": obj.pos[1],
                              "z": object_bottom(obj),
                              "rx": obj.rot[0], "ry": obj.rot[1], "rz": obj.rot[2],
                              "sx": obj.size[0], "sy": obj.size[1], "sz": obj.size[2]}
                    for key, value in values.items():
                        self.fields[key].setValue(float(value))
                    for key in ("fillet", "chamfer", "shell", "thread", "thread_depth"):
                        self.mod_fields[key].setValue(float(getattr(obj, key, 0.0)))
                    self.btn_group_show.setText("Show Group")
                if self.scene.objects:
                    groups = len(self.scene.assemblies)
                    extra = f" {groups} group(s)." if groups else ""
                    self.info.setText(f"{len(self.scene.objects)} shape(s), "
                                      f"{self.scene.total_faces()} triangles.{extra} "
                                      f"Undo steps: {len(self.scene.undo_stack)}")
                else:
                    self.info.setText("Add a shape on the left.")
        finally:
            self._syncing = False
        self._sync_tree_selection()
        self._fill_props()
        if self._tree_changed_to_sketch():
            self._show_sketch_info()
        if has_object and obj is not None and obj.pad_source:
            self._syncing = True
            try:
                self.pad_depth_field.setValue(float(obj.pad_depth))
            finally:
                self._syncing = False
        self.view.update()

    # --- changes ----------------------------------------------------------
    def _row_clicked(self, row):
        if self._syncing:
            return
        if row < 0 or row >= len(self._row_data):
            return
        kind, value = self._row_data[row]
        if kind == "group":
            self.selected_group = value
            self.scene.selected = -1
        else:
            self.selected_group = None
            self.scene.selected = value
        self.selection_changed()

    def _group_centre(self, name):
        members = self.scene.assembly_members(name)
        if not members:
            return [0.0, 0.0, 0.0]
        return [sum(obj.pos[i] for obj in members) / len(members) for i in range(3)]

    def _group_bottom(self, name):
        members = self.scene.assembly_members(name)
        if not members:
            return 0.0
        return min(object_bottom(obj) for obj in members)

    def _edit_group(self):
        """Move and turn every shape of the picked body together."""
        name = self.selected_group
        members = self.scene.assembly_members(name)
        if not members:
            return
        snap = self.scene.snap

        def snapped(value):
            if snap <= 0:
                return round(float(value), 3)
            return round(float(value) / snap) * snap

        target = [snapped(self.fields[key].value()) for key in ("x", "y", "z")]
        centre = self._group_centre(name)
        step = [target[0] - centre[0], target[1] - centre[1],
                target[2] - self._group_bottom(name)]
        info = self.scene.assemblies.setdefault(
            name, {"visible": True, "rot": [0.0, 0.0, 0.0]})
        start = [float(v) for v in info.get("rot", [0.0, 0.0, 0.0])]
        wanted = [self.fields[key].value() for key in ("rx", "ry", "rz")]
        turn = [wanted[i] - start[i] for i in range(3)]
        if not any(abs(v) > 1e-9 for v in step + turn):
            return
        self.scene.begin(merge=True)
        if any(abs(v) > 1e-9 for v in turn):
            base = self._group_bottom(name)
            pivot = [sum(obj.pos[i] for obj in members) / len(members) for i in range(3)]
            for obj in members:
                obj.pos = rotate_point_about(obj.pos, pivot, turn)
                obj.rot = [round(((obj.rot[i] + turn[i]) + 180.0) % 360.0 - 180.0, 3)
                           for i in range(3)]
            info["rot"] = [round(((v + 180.0) % 360.0) - 180.0, 3) for v in wanted]
            # A turned body keeps the base it had, so nothing sinks under the plane.
            lift = base - self._group_bottom(name)
            if abs(lift) > 1e-9:
                for obj in members:
                    obj.pos[2] = round(obj.pos[2] + lift, 3)
        if any(abs(v) > 1e-9 for v in step):
            for obj in members:
                obj.pos = [round(obj.pos[i] + step[i], 3) for i in range(3)]
        self.scene.touch()
        self.view._cache_key = None
        self.view.update()
        self._mark_dirty()

    def group_shapes(self):
        """Put the picked shapes into one named body."""
        picks = []
        for kind, value in self.selected_rows():
            if kind == "object":
                picks.append(value)
        if not picks:
            obj = self.scene.current()
            if obj is None and self.selected_group:
                picks = [i for i, o in enumerate(self.scene.objects)
                         if o.assembly == self.selected_group]
            elif obj is not None:
                picks = [self.scene.selected]
        if not picks:
            self.app_ref.status_label.setText("Pick one or more shapes to group first.")
            return
        default = self.selected_group or self.scene.next_name("Assembly")
        name, ok = QInputDialog.getText(self, "Group Shapes", "Name for the body:",
                                        text=default)
        if not ok or not name.strip():
            return
        name = name.strip()
        old = self.selected_group
        if old and old != name:
            picks = sorted(set(picks) | {index for index, obj in enumerate(self.scene.objects)
                                         if obj.assembly == old})
        self.scene.begin()
        self.scene.group(picks, name)
        if old and old != name:
            self.scene.assemblies.pop(old, None)
        self.scene._last_push = 0.0
        self.selected_group = name
        self.scene.selected = -1
        self.after_scene_change(True)
        self.app_ref.status_label.setText(
            f"{len(picks)} shape(s) are now the body \u201c{name}\u201d.")

    def ungroup_shapes(self):
        name = self.selected_group
        if not name:
            obj = self.scene.current()
            name = obj.assembly if obj is not None else None
        if not name:
            self.app_ref.status_label.setText("Pick a group first.")
            return
        self.scene.begin()
        self.scene.ungroup(name)
        self.scene._last_push = 0.0
        self.selected_group = None
        self.after_scene_change(True)
        self.app_ref.status_label.setText(f"The body \u201c{name}\u201d is now loose shapes.")

    def _toggle_group_shown(self, checked):
        if self._syncing or not self.selected_group:
            return
        self.scene.begin()
        self.scene.set_assembly_visible(self.selected_group, checked)
        self.scene._last_push = 0.0
        self.after_scene_change(True)

    def _field_changed(self, *_args):
        if self._syncing:
            return
        if self.selected_group:
            self._edit_group()
            return
        obj = self.scene.current()
        if obj is None:
            return
        snap = self.scene.snap

        def snapped(value):
            if snap <= 0:
                return round(float(value), 3)
            return round(float(value) / snap) * snap

        self.scene.begin(merge=True)
        wanted_bottom = snapped(self.fields["z"].value())
        obj.pos = [snapped(self.fields["x"].value()), snapped(self.fields["y"].value()),
                   obj.pos[2]]
        obj.rot = [self.fields["rx"].value(), self.fields["ry"].value(),
                   self.fields["rz"].value()]
        old_size = list(obj.size)
        obj.size = [max(1.0, snapped(self.fields["sx"].value())),
                    max(1.0, snapped(self.fields["sy"].value())),
                    max(1.0, snapped(self.fields["sz"].value()))]
        scale_mesh_object(obj, old_size, obj.size)
        if obj.equal_sides:
            # The square constraint stays on: both sides change together.
            if obj.size[0] != old_size[0]:
                obj.size[1] = obj.size[0]
            else:
                obj.size[0] = obj.size[1]
            for key, value in (("sx", obj.size[0]), ("sy", obj.size[1])):
                if self.fields[key].value() != value:
                    self.fields[key].blockSignals(True)
                    self.fields[key].setValue(value)
                    self.fields[key].blockSignals(False)
        set_object_bottom(obj, wanted_bottom)
        self.scene.touch()
        self.view._cache_key = None
        self.info.setText(f"{len(self.scene.objects)} shape(s), "
                          f"{self.scene.total_faces()} triangles. "
                          f"Undo steps: {len(self.scene.undo_stack)}")
        self.view.update()
        self._mark_dirty()

    def _mod_changed(self, *_args):
        if self._syncing:
            return
        obj = self.scene.current()
        if obj is None:
            return
        self.scene.begin(merge=True)
        obj.fillet = self.mod_fields["fillet"].value()
        obj.chamfer = self.mod_fields["chamfer"].value()
        obj.shell = self.mod_fields["shell"].value()
        obj.thread = self.mod_fields["thread"].value()
        obj.thread_depth = self.mod_fields["thread_depth"].value()
        if obj.kind != "box":
            obj.fillet = 0.0
            obj.chamfer = 0.0
        if obj.kind != "cylinder":
            obj.thread = 0.0
            obj.thread_depth = 0.0
        self.scene.touch()
        self.view._cache_key = None
        self.refresh()
        self._mark_dirty()

    def _set_hole(self, checked):
        if self._syncing:
            return
        obj = self.scene.current()
        if obj is None:
            return
        self.scene.begin()
        obj.hole = bool(checked)
        self.scene.touch()
        self.refresh()
        self._mark_dirty()

    def _snap_changed(self, _index):
        self.scene.snap = float(self.snap_combo.currentData() or 0.0)

    def _sketch_shape_changed(self, _index):
        shape = self.sketch_shape.currentData()
        self.sketch_h.setVisible(shape == "rect")
        self.sketch_sides.setVisible(shape == "polygon")
        self.sketch_equal.setVisible(shape == "rect")
        if shape == "circle":
            self.sketch_note.setText("A circle uses the Width number as its diameter.")
        elif shape == "polygon":
            self.sketch_note.setText("A polygon keeps equal sides and equal angles. "
                                    "Width sets its across-corner size.")
        else:
            self.sketch_note.setText("Edges stay horizontal and vertical. The size "
                                     "numbers set the sketch, so it stays exact.")

    def look(self, yaw, pitch):
        self.view.yaw = yaw
        self.view.pitch = pitch
        self.view.update()

    def fit_selection(self):
        """Point the camera at the picked shape, or at everything."""
        obj = self.scene.current()
        verts, _faces = object_local_mesh(obj) if obj is not None else ([], [])
        if not len(verts):
            self.fit_view()
            return
        points = obj.world_points(verts)
        low = points.min(axis=0)
        high = points.max(axis=0)
        self.view.target = (low + high) * 0.5
        reach = float(np.linalg.norm(high - low))
        self.view.distance = max(30.0, min(6000.0, reach * 2.2))
        self.view._cache_key = None
        self.view.update()

    def fit_view(self):
        """Point the camera at everything that is shown."""
        clouds = []
        for obj in self.scene.objects:
            if not scene_object_visible(self.scene, obj):
                continue
            verts, _faces = object_local_mesh(obj)
            if len(verts):
                clouds.append(obj.world_points(verts))
        if not clouds:
            return
        points = np.vstack(clouds)
        low = points.min(axis=0)
        high = points.max(axis=0)
        self.view.target = (low + high) * 0.5
        reach = float(np.linalg.norm(high - low))
        self.view.distance = max(60.0, min(6000.0, reach * 2.2))
        self.view._cache_key = None
        self.view.update()

    def add_shape(self, kind, label):
        self.scene.begin()
        self.scene.add(kind, label)
        self.selected_group = None
        self.after_scene_change(True)
        self.app_ref.status_label.setText(f"Added a {label.lower()} to the 3D scene.")

    # --- the FreeCAD engine ------------------------------------------------
    def exact_solid(self):
        """Ask FreeCAD for the exact solid of the pads and pockets."""
        command = find_freecad_cmd()
        if not command:
            self.info.setText("FreeCAD is not installed. Get it from freecad.org, "
                              "or run the installer that carries it.")
            return None
        folder = tempfile.mkdtemp(prefix="omp_freecad_")
        stl_path = os.path.join(folder, "exact.stl")
        step_path = os.path.join(folder, "exact.step")
        script = freecad_build_script(self.scene, stl_path, step_path)
        if script is None:
            self.info.setText(
                "Exact Solid sends prism Pads and Pockets to FreeCAD. Make a Pad "
                "first, or hide the other holes and pads; a Pocket cannot stand alone.")
            return None
        script_path = os.path.join(folder, "build.py")
        with open(script_path, "w", encoding="utf-8") as handle:
            handle.write(script)
        argv = (list(command) if isinstance(command, (list, tuple))
                else [command])
        # FreeCAD owns its command line, so only the script goes on it.
        argv = argv + [script_path]
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        self.info.setText("FreeCAD is building the exact solid...")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        QApplication.processEvents()
        try:
            result = subprocess.run(argv, capture_output=True, text=True,
                                    timeout=280, creationflags=flags)
        except Exception as exc:
            self.info.setText("FreeCAD did not start: %s" % exc)
            return None
        finally:
            QApplication.restoreOverrideCursor()
        if not os.path.isfile(stl_path):
            lines = ((result.stdout or "") + (result.stderr or "")).strip().splitlines()
            tail = lines[-1] if lines else ""
            self.info.setText("FreeCAD made no solid. " + tail)
            return None
        triangles = read_stl_triangles(stl_path)
        if not triangles:
            self.info.setText("FreeCAD made a file with no triangles.")
            return None
        mesh = np.asarray(triangles, dtype=float)
        low = mesh.reshape(-1, 3).min(axis=0)
        high = mesh.reshape(-1, 3).max(axis=0)
        self.scene.begin()
        obj = Obj3D("mesh", self.scene.next_name("Exact Solid"))
        obj.mesh = mesh
        obj.size = [max(0.1, float(high[i] - low[i])) for i in range(3)]
        obj.pos = [0.0, 0.0, 0.0]
        obj.color = "#fbbf24"
        self.scene.objects.append(obj)
        self.scene.selected = len(self.scene.objects) - 1
        self.scene.touch()
        self.after_scene_change(True)
        saved_step = ("STEP: %s" % step_path if os.path.isfile(step_path) else "")
        self.info.setText("%s from FreeCAD: %.1f mm3, %d triangles. %s"
                          % (obj.name, mesh_volume(mesh), len(mesh), saved_step))
        return obj

    def open_in_freecad(self):
        """Save the pads and pockets as a FreeCAD document and open the real FreeCAD."""
        command = find_freecad_cmd()
        gui = find_freecad_gui()
        if not command or not gui:
            self.info.setText("FreeCAD is not installed. Get it from freecad.org, "
                              "or run the installer that carries it.")
            return None
        if freecad_build_script(self.scene, "", "") is None:
            self.info.setText(
                "Open in FreeCAD sends prism Pads and Pockets to FreeCAD. Make a "
                "Pad first, or hide the other holes and pads; a Pocket cannot stand alone.")
            return None
        path, _ = QFileDialog.getSaveFileName(
            self, "Save FreeCAD Document", "exact_model.FCStd",
            "FreeCAD Document (*.FCStd)")
        if not path:
            return None
        if not path.lower().endswith(".fcstd"):
            path += ".FCStd"
        folder = tempfile.mkdtemp(prefix="omp_freecad_doc_")
        script_path = os.path.join(folder, "make_doc.py")
        with open(script_path, "w", encoding="utf-8") as handle:
            handle.write(freecad_document_script(self.scene, path) or "")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        self.info.setText("FreeCAD is writing the document...")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        QApplication.processEvents()
        try:
            result = subprocess.run([command, script_path], capture_output=True,
                                    text=True, timeout=280, creationflags=flags)
        except Exception as exc:
            self.info.setText("FreeCAD did not start: %s" % exc)
            return None
        finally:
            QApplication.restoreOverrideCursor()
        if not os.path.isfile(path):
            output = ((result.stdout or "") + (result.stderr or "")).strip()
            lines = output.splitlines()
            self.info.setText("FreeCAD saved no document. "
                              + (lines[-1] if lines else ""))
            return None
        try:
            subprocess.Popen([gui, path])
        except Exception as exc:
            self.info.setText("The document is saved, but FreeCAD did not open: %s" % exc)
            return None
        self.info.setText("FreeCAD is open with %s. Save it there with File > Save."
                          % os.path.basename(path))
        return path

    # --- Sketcher ---------------------------------------------------------
    def new_sketch(self):
        """Make a sketch from the numbers and the plane that are picked."""
        plane = self.sketch_plane.currentData() or "xy"
        shape = self.sketch_shape.currentData() or "rect"
        width = float(self.sketch_w.value())
        height = float(self.sketch_h.value())
        sketch = Sketch2D(plane)
        if shape == "circle":
            sketch.add_circle(width * 0.5)
        elif shape == "polygon":
            sketch.add_polygon(self.sketch_sides.value(), width * 0.5)
        else:
            sketch.add_rectangle(width, height)
        sketch.solve()
        self.scene.begin()
        obj = Obj3D("sketch", self.scene.next_name("Sketch"))
        obj.sketch = sketch
        obj.pos = [0.0, 0.0, 0.0]
        obj.size = [max(1.0, width), max(1.0, height), 0.0]
        obj.assembly = None
        if self.selected_group:
            obj.assembly = self.selected_group
        self.scene.objects.append(obj)
        self.scene.selected = len(self.scene.objects) - 1
        self.scene.touch()
        self.selected_group = None
        self.after_scene_change(True)
        self._show_sketch_info()
        self.info.setText("Sketch made. Press Pad to add material, or Pocket to cut it.")
        return obj

    def _current_sketch(self):
        obj = self.scene.current()
        if obj is not None and obj.kind == "sketch" and obj.sketch is not None:
            return obj
        for other in reversed(self.scene.objects):
            if other.kind == "sketch" and other.sketch is not None:
                return other
        return None

    def _pad_depth_changed(self, value):
        if self._syncing:
            return
        obj = self.scene.current()
        if obj is None or not obj.pad_source:
            return
        self.scene.begin(merge=True)
        self.edit_feature_depth(float(value))
        self.scene.touch()
        self.after_scene_change(True)

    def _rebuild_feature(self):
        obj = self.scene.current()
        if obj is None or not obj.pad_source:
            self.info.setText("Pick a pad or a pocket first.")
            return
        self.scene.begin()
        self.edit_feature_depth(float(self.pad_depth_field.value()))
        self.scene.touch()
        self.after_scene_change(True)
        self.info.setText("%s built again: depth %g mm."
                          % (obj.name, self.pad_depth_field.value()))

    def _show_sketch_info(self):
        obj = self._current_sketch()
        self.constraint_list.clear()
        if obj is None:
            self.sketch_info.setText("No sketch yet. Press Create Sketch.")
            return
        sketch = obj.sketch
        for constraint in sketch.constraints:
            item = QListWidgetItem(constraint_text(constraint))
            item.setToolTip(constraint.get("kind", ""))
            self.constraint_list.addItem(item)
        self.sketch_info.setText(
            "%s: %d point(s), %d line(s), %d constraint(s), %d DoF. "
            "Error %.1e mm." % (obj.name, len(sketch.points), len(sketch.lines),
                                len(sketch.constraints), sketch.dof,
                                sketch.solved_error))

    def delete_constraint(self):
        obj = self._current_sketch()
        if obj is None:
            return
        row = self.constraint_list.currentRow()
        if row < 0:
            self.info.setText("Pick a constraint in the list first.")
            return
        self.scene.begin()
        obj.sketch.delete_constraint(row)
        obj.sketch.solve()
        self.scene.touch()
        self.after_scene_change(True)
        self._show_sketch_info()

    def add_loose_line(self):
        obj = self._current_sketch()
        if obj is None:
            obj = self.new_sketch()
        self.scene.begin()
        size = max(5.0, float(self.sketch_w.value()) * 0.5)
        obj.sketch.add_loose_line(size, 0.0, size, size)
        obj.sketch.solve()
        self.scene.touch()
        self.after_scene_change(True)
        self._show_sketch_info()

    def sketch_feature(self, sketch_obj, depth, cut, obj=None):
        """A Pad or a Pocket from a sketch, as a prism on the sketch plane."""
        outline = sketch_obj.sketch.outline()
        if not outline:
            return None
        points = np.asarray(outline, dtype=float)
        centre = points.mean(axis=0)
        low, high = points.min(axis=0), points.max(axis=0)
        plane = sketch_obj.sketch.plane
        to_world = sketch_plane_map(plane)
        base = to_world(float(centre[0]), float(centre[1]), 0.0)
        normal = {"xy": (0.0, 0.0, 1.0), "xz": (0.0, 1.0, 0.0),
                  "yz": (1.0, 0.0, 0.0)}.get(plane, (0.0, 0.0, 1.0))
        rotation = {"xy": [0.0, 0.0, 0.0], "xz": [90.0, 0.0, 0.0],
                    "yz": [0.0, 90.0, 0.0]}.get(plane, [0.0, 0.0, 0.0])
        if obj is None:
            obj = Obj3D("prism", self.scene.next_name("Pocket" if cut else "Pad"))
            self.scene.objects.append(obj)
            self.scene.selected = len(self.scene.objects) - 1
        obj.profile = [(float(x - centre[0]), float(y - centre[1]))
                       for x, y in points]
        obj.size = [max(0.1, float(high[0] - low[0])),
                    max(0.1, float(high[1] - low[1])), max(0.1, float(depth))]
        obj.rot = rotation
        obj.pos = [float(base[i] + normal[i] * float(depth) * 0.5)
                   for i in range(3)]
        obj.hole = bool(cut)
        obj.color = "#f87171" if cut else SHAPE_COLORS.get("prism", "#fbbf24")
        obj.assembly = sketch_obj.assembly
        obj.pad_source = sketch_obj.name
        obj.pad_depth = float(depth)
        return obj

    def _make_feature(self, cut):
        sketch_obj = self._current_sketch()
        if sketch_obj is None:
            self.info.setText("Make a sketch first.")
            return None
        if not sketch_obj.sketch.outline():
            self.info.setText("The sketch has no closed outline to use.")
            return None
        depth = float(self.sketch_d.value())
        self.scene.begin()
        obj = self.sketch_feature(sketch_obj, depth, cut)
        if obj is None:
            self.scene.undo_stack.pop()
            return None
        sketch_obj.sketch.features.append(
            {"kind": "pocket" if cut else "pad", "name": obj.name,
             "depth": depth})
        self.scene.touch()
        self.selected_group = None
        self.after_scene_change(True)
        self.info.setText("%s made: %.1f mm3, depth %g mm."
                          % (obj.name, feature_volume(obj), depth))
        return obj

    def pad_sketch(self):
        return self._make_feature(False)

    def pocket_sketch(self):
        return self._make_feature(True)

    def edit_feature_depth(self, value):
        """Change the depth of the picked pad or pocket and build it again."""
        obj = self.scene.current()
        if obj is None or not obj.pad_source:
            return
        source = next((o for o in self.scene.objects
                       if o.name == obj.pad_source and o.kind == "sketch"), None)
        if source is None or not source.sketch.outline():
            self.info.setText("The sketch of this feature is gone.")
            return
        self.sketch_feature(source, float(value), obj.hole, obj=obj)
        for record in source.sketch.features:
            if record.get("name") == obj.name:
                record["depth"] = float(value)
    def add_sketch(self):
        plane = self.sketch_plane.currentData()
        shape = self.sketch_shape.currentData()
        width = self.sketch_w.value()
        height = self.sketch_h.value()
        depth = self.sketch_d.value()
        if shape == "circle":
            radius = width * 0.5
            points = [(radius * np.cos(2.0 * np.pi * i / 48),
                       radius * np.sin(2.0 * np.pi * i / 48)) for i in range(48)]
            size = [width, width, depth]
            label = "Circle"
        elif shape == "polygon":
            sides = max(3, int(self.sketch_sides.value()))
            radius = width * 0.5
            points = [(radius * np.cos(2.0 * np.pi * i / sides + np.pi / 2.0),
                       radius * np.sin(2.0 * np.pi * i / sides + np.pi / 2.0))
                      for i in range(sides)]
            size = [width, width, depth]
            label = f"Polygon {sides}"
        else:
            if self.sketch_equal.isChecked():
                height = width
            hw, hh = width * 0.5, height * 0.5
            points = [(-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)]
            size = [width, height, depth]
            label = "Rectangle"
        self.scene.begin()
        base = "Polygon" if shape == "polygon" else label
        obj = Obj3D("prism", self.scene.next_name(base))
        if shape == "polygon":
            obj.name += f" ({int(self.sketch_sides.value())} sides)"
        obj.profile = points
        obj.size = size
        obj.equal_sides = shape == "rect" and self.sketch_equal.isChecked()
        obj.pos = [0.0, 0.0, depth * 0.5]
        obj.rot = {"xy": [0.0, 0.0, 0.0], "xz": [90.0, 0.0, 0.0],
                   "yz": [0.0, 90.0, 0.0]}[plane]
        self.scene.objects.append(obj)
        self.scene.selected = len(self.scene.objects) - 1
        self.selected_group = None
        self.scene.touch()
        self.after_scene_change(True)
        self.app_ref.status_label.setText(
            f"Added a {label.lower()} sketch, {depth:g} mm deep.")

    def combine_shapes(self):
        """Cut the hole shapes out of the solids, and make one new shape."""
        picks = []
        for kind, value in self.selected_rows():
            if kind == "object":
                picks.append(value)
        if not picks:
            picks = list(range(len(self.scene.objects)))
        picks = sorted(set(picks))
        if len(picks) < 2:
            self.app_ref.status_label.setText(
                "Pick at least two shapes: the solid ones and the hole ones.")
            return
        objects = [self.scene.objects[index] for index in picks]
        solids = [obj for obj in objects if obj.kind != "mesh" and not obj.hole]
        holes = [obj for obj in objects if obj.hole]
        if not solids:
            self.app_ref.status_label.setText(
                "Mark at least one picked shape as a solid, not as A Hole.")
            return
        if not holes:
            self.app_ref.status_label.setText(
                "Mark at least one picked shape as A Hole, so the cut has a shape.")
            return
        self.app_ref.status_label.setText("Building the combined shape...")
        QApplication.processEvents()
        triangles = combine_objects(objects)
        if not triangles:
            QMessageBox.information(self, "Combine",
                                    "Nothing is left after the cut.")
            self.app_ref.status_label.setText("The cut left no shape.")
            return
        name, ok = QInputDialog.getText(self, "Combine Shapes",
                                        "Name for the new shape:",
                                        text=self.scene.next_name("Combined"))
        if not ok or not name.strip():
            self.app_ref.status_label.setText("Combine cancelled.")
            return
        self.scene.begin()
        for index in reversed(picks):
            self.scene.remove(index)
        array = np.asarray(triangles, dtype=float)
        corners_low = []
        corners_high = []
        for item in objects:
            if item.hole or item.kind == "mesh":
                continue
            low_edge, high_edge = object_bounds(item)
            corners_low.append(low_edge)
            corners_high.append(high_edge)
        if corners_low:
            array = fit_mesh_bounds(array, np.min(np.vstack(corners_low), axis=0),
                                    np.max(np.vstack(corners_high), axis=0))
        low = array.reshape(-1, 3).min(axis=0)
        high = array.reshape(-1, 3).max(axis=0)
        centre = (low + high) * 0.5
        obj = Obj3D("mesh", name.strip())
        obj.mesh = array - centre
        obj.pos = [float(centre[0]), float(centre[1]), float(centre[2])]
        obj.size = [max(1.0, float(high[i] - low[i])) for i in range(3)]
        obj.color = SHAPE_COLORS.get("mesh", "#cbd5e1")
        self.scene.objects.append(obj)
        self.scene.selected = len(self.scene.objects) - 1
        self.selected_group = None
        self.scene.touch()
        self.after_scene_change(True)
        self.app_ref.status_label.setText(
            f"Made \u201c{obj.name}\u201d from the cut, with {len(obj.mesh)} triangles.")

    def duplicate(self):
        obj = self.scene.current()
        if obj is None:
            return
        self.scene.begin()
        clone = Obj3D.from_dict(obj.to_dict())
        clone.name = self.scene.next_name(obj.kind.capitalize())
        clone.pos = [obj.pos[0] + 10.0, obj.pos[1] + 10.0, obj.pos[2]]
        self.scene.objects.append(clone)
        self.scene.selected = len(self.scene.objects) - 1
        self.selected_group = None
        self.scene.touch()
        self.after_scene_change(True)

    def delete(self):
        obj = self.scene.current()
        if obj is None:
            return
        name = obj.assembly
        self.scene.begin()
        self.scene.remove(self.scene.selected)
        if name and not self.scene.assembly_members(name):
            self.scene.assemblies.pop(name, None)
            if self.selected_group == name:
                self.selected_group = None
        self.after_scene_change(True)

    def clear(self):
        if not self.scene.objects and not self.scene.assemblies:
            return
        self.scene.begin()
        self.scene.objects = []
        self.scene.assemblies = {}
        self.scene.selected = -1
        self.selected_group = None
        self.scene.touch()
        self.after_scene_change(True)

    def undo(self):
        if self.scene.undo():
            self.after_scene_change(True)
            self.app_ref.status_label.setText("3D: undo")
        else:
            self.app_ref.status_label.setText("Nothing to undo in the 3D scene.")

    def redo(self):
        if self.scene.redo():
            self.after_scene_change(True)
            self.app_ref.status_label.setText("3D: redo")
        else:
            self.app_ref.status_label.setText("Nothing to redo in the 3D scene.")

    # --- files ------------------------------------------------------------
    def export_stl(self):
        if not self.scene.objects:
            self.app_ref.status_label.setText("Add a shape before you export.")
            return
        if any(scene_object_visible(self.scene, o) and o.hole and o.kind == "mesh"
               for o in self.scene.objects):
            QMessageBox.information(
                self, "Export STL",
                "A mesh cannot cut another shape. Mark a shape as A Hole to cut, "
                "or use Combine to make a cut mesh first.")
        path, _ = QFileDialog.getSaveFileName(self, "Export STL Mesh",
                                             "3d_object.stl", "STL Mesh (*.stl)")
        if not path:
            return
        if not path.lower().endswith(".stl"):
            path += ".stl"
        self.app_ref.status_label.setText("Building the mesh, with holes cut out...")
        triangles = build_solid_mesh(self.scene)
        if not triangles:
            QMessageBox.warning(self, "Export STL",
                                "There is nothing to export. A hole alone cuts nothing.")
            return
        verts = []
        faces = []
        for tri in triangles:
            base = len(verts)
            verts.extend(tri)
            faces.append((base, base + 1, base + 2))
        try:
            write_stl_file(path, verts, faces, "OmniPixel Studio object")
        except Exception as exc:
            QMessageBox.critical(self, "Export STL", f"Could not write the file:\n{exc}")
            return
        self.app_ref.status_label.setText(
            f"Saved {len(faces)} triangles to {os.path.basename(path)}.")

    def export_obj(self):
        """Export the same solid mesh as a Wavefront OBJ file."""
        if not self.scene.objects:
            self.app_ref.status_label.setText("Add a shape before you export.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export OBJ Object",
                                              "omnipixel-object.obj",
                                              "Wavefront OBJ (*.obj)")
        if not path:
            return
        if not path.lower().endswith(".obj"):
            path += ".obj"
        self.app_ref.status_label.setText("Building the mesh, with holes cut out...")
        triangles = build_solid_mesh(self.scene)
        if not triangles:
            QMessageBox.warning(self, "Export OBJ",
                                "There is nothing to export. A hole alone cuts nothing.")
            return
        try:
            write_obj_mesh(path, triangles)
        except Exception as exc:
            QMessageBox.critical(self, "Export OBJ", f"Could not write the file:\n{exc}")
            return
        self.app_ref.status_label.setText(
            f"Saved {len(triangles)} triangles to {os.path.basename(path)}.")

    def import_stl(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import 3D File", "",
                                              "3D Object (*.stl *.obj)")
        if not path:
            return
        try:
            tris = read_3d_triangles(path)
        except Exception as exc:
            QMessageBox.critical(self, "Import 3D File", f"Could not read the file:\n{exc}")
            return
        if not tris:
            QMessageBox.warning(self, "Import STL", "The file has no triangles.")
            return
        if len(tris) > 20000:
            tris = tris[:20000]
            QMessageBox.information(self, "Import STL",
                                    "The mesh is large. The first 20000 triangles are shown.")
        self.scene.begin()
        obj = Obj3D("mesh", self.scene.next_name("Mesh"))
        obj.mesh = np.array(tris, dtype=float)
        obj.pos = [0.0, 0.0, 0.0]
        self.scene.objects.append(obj)
        self.scene.selected = len(self.scene.objects) - 1
        self.scene.touch()
        self.after_scene_change(True)
        self.app_ref.status_label.setText(
            f"Imported {len(tris)} triangles from {os.path.basename(path)}.")


def write_obj_mesh(path, triangles, name="OmniPixel Studio object"):
    """Write a triangle list as a Wavefront OBJ file."""
    lines = ["# OmniPixel Studio 3D object", f"o {name}", "s off"]
    for number, tri in enumerate(triangles):
        for point in tri:
            lines.append(f"v {float(point[0]):.5f} {float(point[1]):.5f} "
                         f"{float(point[2]):.5f}")
        base = number * 3
        lines.append(f"f {base + 1} {base + 2} {base + 3}")
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(lines) + "\n")


def read_obj_triangles(path):
    """All triangles of a Wavefront OBJ file."""
    verts = []
    tris = []
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            parts = line.split()
            if not parts:
                continue
            if parts[0] == "v" and len(parts) >= 4:
                verts.append([float(parts[1]), float(parts[2]), float(parts[3])])
            elif parts[0] == "f" and len(parts) >= 4:
                indices = []
                for token in parts[1:]:
                    piece = token.split("/")[0]
                    if not piece:
                        continue
                    number = int(piece)
                    indices.append(number - 1 if number > 0 else len(verts) + number)
                for k in range(1, len(indices) - 1):
                    a, b, c = indices[0], indices[k], indices[k + 1]
                    if max(a, b, c) < len(verts) and min(a, b, c) >= 0:
                        tris.append([verts[a], verts[b], verts[c]])
    return tris


def read_3d_triangles(path):
    """Read an STL or an OBJ file as a list of triangles."""
    if str(path).lower().endswith(".obj"):
        return read_obj_triangles(path)
    return read_stl_triangles(path)


def read_stl_triangles(path):
    """All triangles of an STL file, binary or text."""
    with open(path, "rb") as handle:
        head = handle.read(5)
        handle.seek(0)
        data = handle.read()
    if head == b"solid" and b"facet" in data[:2048]:
        numbers = []
        for line in data.decode("utf-8", "replace").splitlines():
            parts = line.split()
            if parts[:1] == ["vertex"] and len(parts) >= 4:
                numbers.append([float(parts[1]), float(parts[2]), float(parts[3])])
        return [numbers[i:i + 3] for i in range(0, len(numbers) - 2, 3)]
    if len(data) < 84:
        return []
    count = struct.unpack("<I", data[80:84])[0]
    tris = []
    offset = 84
    for _ in range(count):
        if offset + 50 > len(data):
            break
        values = struct.unpack("<12f", data[offset:offset + 48])
        tris.append([values[3:6], values[6:9], values[9:12]])
        offset += 50
    return tris


HELP_SECTIONS = [
    ("Start here",
     "Open a picture, then find your way around the window.",
     [
         ("Ctrl+O", "Open an image. Camera RAW files work too."),
         ("Ctrl+N", "New blank canvas. Pick a size or a preset."),
         ("Ctrl+Shift+O", "Import an image as a new layer on top of the stack."),
         ("File &gt; Open Recent", "The last 8 files you opened."),
         ("Tab", "Hide or show both side panels, for more room to paint."),
         ("Ctrl+0", "Fit the whole picture on the screen."),
         ("Status bar", "Shows the last action, and a hint for the active tool."),
     ]),

    ("Tools (28)",
     "A letter key picks the tool. Smudge, Blur, Sharpen and Sponge have no "
     "letter key; pick them in the Tools menu.",
     [
         ("V", "<b>Move</b> &mdash; Drag to shift the active layer, or the selected part of it."),
         ("M", "<b>Marquee</b> &mdash; Drag a rectangular selection. Click once to clear it."),
         ("Shift+M", "<b>Ellipse</b> &mdash; Drag an elliptical selection."),
         ("L", "<b>Lasso</b> &mdash; Drag freehand to select a shape."),
         ("W", "<b>Magic Wand</b> &mdash; Click to select an area of a similar color."),
         ("P", "<b>Pen</b> &mdash; Click for a corner, drag for a curve. Click the first point to close."),
         ("Shift+P", "<b>Freeform Pen</b> &mdash; Drag a freehand path. Its points stay editable."),
         ("A", "<b>Path Select</b> &mdash; Move the points and handles of a path."),
         ("C", "<b>Crop</b> &mdash; Drag a box, then press Enter or click Apply Crop."),
         ("B", "<b>Brush</b> &mdash; Paint on the active layer, or on its mask."),
         ("E", "<b>Eraser</b> &mdash; Erase pixels to clear."),
         ("Shift+E", "<b>Magic Eraser</b> &mdash; Click to erase an area of a similar color."),
         ("S", "<b>Clone</b> &mdash; Alt+Click to sample, then drag to copy that area."),
         ("J", "<b>Heal</b> &mdash; Alt+Click a clean area, then paint over the flaw."),
         ("Tools menu", "<b>Smudge</b> &mdash; Drag to pull pixels along."),
         ("Tools menu", "<b>Blur</b> &mdash; Drag to soften pixels."),
         ("Tools menu", "<b>Sharpen</b> &mdash; Drag to sharpen pixels."),
         ("O", "<b>Dodge</b> &mdash; Lighten the area you paint."),
         ("Shift+O", "<b>Burn</b> &mdash; Darken the area you paint."),
         ("Tools menu", "<b>Sponge</b> &mdash; Drag to boost or lower the color saturation."),
         ("T", "<b>Text</b> &mdash; Click the picture to add a text layer."),
         ("I", "<b>Eyedropper</b> &mdash; Click to pick a color as the foreground."),
         ("G", "<b>Bucket</b> &mdash; Click to flood fill an area of a similar color."),
         ("Shift+G", "<b>Gradient</b> &mdash; Drag to fill from the foreground to the background color."),
         ("N", "<b>Line</b> &mdash; Drag to draw a straight line."),
         ("U", "<b>Rect</b> &mdash; Drag to draw a filled rectangle."),
         ("Z", "<b>Zoom</b> &mdash; Click to zoom in. Alt+Click zooms out."),
         ("H", "<b>Hand</b> &mdash; Drag to move the view. Space+drag does the same."),
     ]),

    ("Brush and paint",
     "The brush panel sets how the paint looks and mixes.",
     [
         ("Presets", "Pencil, Hard Round, Airbrush, Marker, Calligraphy, Spray, "
                     "Chalk, Watercolor, Soft Light and Eraser."),
         ("Mode", "How the paint mixes with the layer: Normal, Multiply, Screen, "
                  "Soft Light, Erase and more."),
         ("Size", "The width of the tip, in pixels."),
         ("Hardness", "A hard tip has a crisp edge. A soft tip fades out."),
         ("Opacity", "The strength of one stroke."),
         ("Spacing", "The gap between dabs. A small gap makes a smooth line."),
         ("Scatter", "Spreads the dabs away from the stroke line."),
         ("Roundness", "Makes an oval tip instead of a round one."),
         ("Angle", "Turns that oval tip."),
         ("Taper", "Fades the tip in at the start of a stroke."),
         ("Use pen pressure", "Lets a drawing tablet change the size. A mouse has no pressure."),
         ("Dual tip", "Adds a second, smaller tip beside the main tip."),
         ("Save Preset", "Keeps all of these settings under your own name."),
         ("[ and ]", "Brush size down and up by 5 pixels."),
         ("Alt+Click", "Picks a color as the foreground. Works with most tools."),
         ("Right-click", "A menu that follows the active tool."),
     ]),

    ("Pen and paths",
     "A pen path stays editable. You can fill it, stroke it, or turn it into a selection.",
     [
         ("Click", "Adds a corner point."),
         ("Drag", "Makes a smooth curve. The handles set the shape."),
         ("Click the first point", "Closes the path."),
         ("Click a path line", "Adds a point there."),
         ("Double-click a point", "Switches it between a corner and a smooth curve."),
         ("A", "Path Select moves points and handles. Delete removes the selected point."),
         ("Pen Mode: Path", "Keeps the path open for more edits."),
         ("Pen Mode: Shape", "Fills the path with the foreground color."),
         ("Pen Mode: Selection", "Turns the path into a selection."),
         ("Fill Path / Stroke Path", "Use the tool buttons at any time."),
         ("Make Selection", "Turns the finished path into a selection."),
         ("Enter", "Finishes the path you are drawing."),
         ("Esc", "Cancels the path you are drawing. Finished paths stay."),
         ("Ctrl+Z", "Undoes a path edit, step by step."),
     ]),

    ("Selections",
     "A selection limits what an edit can change. Filters and fills apply only inside it.",
     [
         ("Ctrl+A", "Select the whole layer."),
         ("Ctrl+D", "Deselect."),
         ("Ctrl+Shift+I", "Invert the selection."),
         ("Feather", "Softens the edge of the selection."),
         ("Grow", "Makes the selection 4 pixels bigger."),
         ("Select Subject", "Finds the subject and selects it. An AI-style cutout."),
         ("Magic Cutout", "Removes the background behind the subject."),
         ("Ctrl+C", "Copies the selection, or the whole layer when nothing is selected."),
         ("Ctrl+V", "Pastes the copy as a new layer, in the same place."),
         ("Ctrl+X", "Cuts the selection to a new layer above the active layer."),
         ("Marquee click", "A click with the marquee or ellipse clears the selection."),
         ("Alt+Backspace", "Fills the selection with the foreground color."),
         ("Stroke Selection", "Draws a line around the selection."),
         ("Content-Aware Fill", "Fills the selection with the colors around it."),
     ]),

    ("Layers, masks and styles",
     "A picture is a stack of layers. The top layer covers the ones below it.",
     [
         ("Ctrl+Shift+N", "New empty layer."),
         ("Ctrl+J", "Duplicate the active layer."),
         ("Ctrl+E", "Merge the active layer down into the one below."),
         ("Ctrl+] / Ctrl+[", "Move the layer up or down one place."),
         ("Blend mode", "26 modes, such as Multiply, Screen, Overlay and Soft Light."),
         ("Opacity", "How much of the layer below shows through."),
         ("Add Mask", "Adds a mask from the selection, so the layer shows only inside it."),
         ("Apply Mask", "Keeps the mask result, and drops the mask."),
         ("Remove Mask", "Drops the mask and shows the whole layer again."),
         ("Layer Style", "Adds a drop shadow, an outer glow or a stroke. The layer list shows fx."),
         ("+ Group", "Makes a group. Group blend and opacity act on every layer in the group."),
         ("Clip to layer below", "Keeps the layer inside the shape of the layer below."),
         ("Toggle Layer Lock", "Stops edits on that layer."),
         ("Flatten Image", "Merges all layers into one."),
     ]),

    ("Tone, color and detail",
     "The tabs on the right panel change the active layer. The sliders do not "
     "destroy pixels; you can set them back to zero.",
     [
         ("Tone tab", "Exposure, Contrast, Highlights, Shadows, Whites, Blacks, Gamma, Clarity."),
         ("Color tab", "Temperature, Tint, Hue Shift, Saturation, Vibrance, Lightness, Dehaze."),
         ("Effects tab", "Sharpness, Noise Reduction, Micro De-Blur, Vignette, Film Grain, Posterize."),
         ("Labs tab", "3D Relight with a light X and Y, and Style DNA from a reference picture."),
         ("Check boxes", "Monochrome / B&amp;W, Invert Negative and Sepia Tone."),
         ("Ctrl+Shift+L", "Auto Tone. Auto Contrast and Auto Color are in the same menu."),
         ("Ctrl+U", "Hue / Saturation."),
         ("Ctrl+B", "Color Balance."),
         ("Ctrl+L", "Levels."),
         ("Ctrl+Shift+U", "Desaturate."),
         ("Ctrl+I", "Invert the colors."),
         ("Image menu", "Brightness / Contrast, Posterize, Threshold and Sepia."),
     ]),

    ("Filters",
     "A filter changes the pixels of the active layer. Inside a selection, it changes only that part.",
     [
         ("Blur", "Gaussian Blur, Box Blur, Motion Blur and Radial / Zoom Blur."),
         ("Sharpen", "Unsharp Mask, Sharpen, High Pass and Edge Enhance."),
         ("Noise", "Add Noise, Median, Reduce Noise and Film Grain."),
         ("Distort", "Ripple, Twirl and Pixelate / Mosaic."),
         ("Stylize", "Oil Paint, Cartoon, Pencil Sketch, Emboss, Find Edges and Soft Glow."),
         ("Vignette", "Darkens or lightens the edges of the picture."),
         ("Preview", "Each filter window shows the result as you move the slider."),
     ]),

    ("Text",
     "Text stays as text. You can change the words at any time.",
     [
         ("T", "Click the picture and type. The text goes on its own layer."),
         ("Layer &gt; Edit Text", "Changes the words, size, color and place of a text layer."),
     ]),

    ("Files, save and export",
     "A project keeps every layer. An export makes one flat picture.",
     [
         ("Ctrl+S", "Saves an .omp project with all layers, masks and styles."),
         ("Ctrl+Alt+O", "Opens an .omp project."),
         ("Ctrl+Shift+E", "Exports a flat picture as PNG, JPEG, WebP and more."),
         ("Ctrl+Shift+S", "Exports all layers as a layered PSD that other editors can open."),
         ("Ctrl+O", "Opens a PSD and keeps its layers, names and blend modes."),
         ("Ctrl+Shift+C", "Image Converter: changes the file type of one or many files."),
         ("Ctrl+Alt+B", "Batch Process: runs one edit on a whole folder."),
         ("Export Maps", "Normal map and height map PNG files for 3D work."),
         ("Autosave", "The editor writes a recovery copy every 2 minutes."),
         ("Ctrl+Q", "Quit. Open tabs ask before they close."),
     ]),

    ("View, zoom and guides",
     "Move the picture without moving the pixels.",
     [
         ("Space+drag", "Moves the view."),
         ("Mouse wheel", "Zooms at the mouse point."),
         ("Ctrl+wheel", "Turns the view."),
         ("Ctrl+0 / Ctrl+1", "Fit on screen, or show at 100 percent."),
         ("Ctrl++ / Ctrl+-", "Zoom in and out."),
         ("Ctrl+, / Ctrl+.", "Turn the view left and right by 15 degrees."),
         ("Ctrl+\\", "Before and after split view."),
         ("Rulers", "The top and left rulers show pixels. Drag from a ruler to add a guide."),
         ("View menu", "Shows or hides the rulers, the guides and the checker for clear pixels, "
                       "and clears all guides."),
         ("Tab", "Hides both side panels."),
     ]),

    ("Convert, video and animation",
     "The Convert menu holds the tools that work on whole files.",
     [
         ("Image Converter", "PNG, JPEG, WebP, TIFF, BMP, GIF, ICO, TGA, PPM or PDF."),
         ("Audio Converter", "MP3, WAV, FLAC, OGG, Opus, M4A, ALAC, AIFF, WMA or AC3. "
                             "It also cuts the file, changes the speed, the level, "
                             "the fades, the tone, the channels and the tags. "
                             "Ctrl+Shift+A."),
         ("Image to 3D Object", "Builds a simple 3D object from the light and dark of the picture."),
         ("Video Style Converter", "Applies a look to a video and writes a new file."),
         ("Video Mode", "Opens a video as frames you can edit."),
         ("Animation", "Opens an animation, or makes a new one."),
         ("Ctrl+Shift+B", "Remove Background: cuts out the subject, a background color, "
                          "or the selection. The background goes clear."),
     ]),

    ("Automation and the workspace",
     "Repeat an edit, or make the window fit the way you work.",
     [
         ("Ctrl+Alt+A", "Actions: records your edits, then plays them again."),
         ("Check for Updates", "Asks GitHub for a newer version, then downloads and installs it."),
         ("Check at Start", "Turns the update check at start on or off. The app keeps the choice."),
         ("Ctrl+Z / Ctrl+Shift+Z", "Undo and redo. Ctrl+Y also redoes."),
         ("Ctrl+T", "Free Transform on the active layer."),
         ("Arrange Tools", "Sets the tool order, or hides the tools you do not use."),
         ("Put the Tool Panel", "Left, right, bottom, or in a floating window."),
         ("Reset Tool Layout", "Goes back to the default tools."),
         ("New Project Tab", "A second picture in the same window. Copy and paste works between tabs."),
         ("Ctrl+Alt+I / Ctrl+Alt+C", "Image Size and Canvas Size."),
         ("Speed and Memory", "View > Speed and Memory picks Fast, Balanced or Best quality for the preview. On first start the app picks a fit for the computer: Fast on a small one. Fast uses less memory, Best quality uses more. Image maths gets every CPU core, and the graphics card through OpenCL when the driver has it. The optional PyTorch library lets a graphics card that PyTorch supports do the tone and colour steps; install it with: pip install torch"),
         ("Mode menu", "Animation, Video Mode and the 3D Object Editor live in the Mode menu."),
         ("3D Object Editor", "Mode menu. A new tab for 3D shapes, holes and STL or OBJ export."),
         ("3D Assemblies", "Ctrl+click the shapes in OBJECTS, press Group and type a name. The group row moves every shape with X, Y and Z. Show Group hides or shows the body. Groups save in the project."),
         ("Open a 3D File", "File > Open 3D Object opens an STL or OBJ in the 3D editor. An STL or OBJ picked in Open Image opens there too."),
         ("Export OBJ", "The 3D editor has Export OBJ below Export STL. Holes are cut in both files."),
         ("Sketch Constraints", "Sketch edges stay horizontal and vertical. Square keeps the sides equal. A polygon keeps equal sides and equal angles. Width, Height and Extrude are the dimension numbers."),
         ("Move and Resize in 3D", "Drag a shape with the left mouse button to move it. Drag the green square at the corner to make it bigger or smaller. Pick the axis in Resize to change one size only. A whole group moves, turns and resizes together."),
         ("Combine Shapes in 3D", "Pick a solid shape and a shape marked A Hole, then press Combine. The hole cuts the solid, and the new shape replaces both. The new shape is a mesh of small steps. Undo brings the old shapes back."),
         ("Turn a 3D Group", "Pick the group row, then set RX, RY or RZ. The body turns around its middle, every shape keeps its place in the body, and the base stays on its height."),
         ("Keep the Base on the Plane", "Turning a body or resizing a shape on Z keeps the lowest point at the height it had, so nothing sinks under the work plane."),
         ("3D Position Z", "Z is the height of the bottom of the shape above the work plane. Z = 0 stands the shape on the plane. X = 0 and Y = 0 are the middle of the plane."),
     ]),
]


class PerformanceDialog(QDialog):
    """Pick how much memory and computer power the preview may use."""

    def __init__(self, mode, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Speed and Memory")
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        if ENGINE_INFO["gpu"]:
            gpu_text = "OpenCL is on."
        else:
            gpu_text = "No OpenCL driver was found."
        memory_text = f"Memory: {RAM_GB:g} GB." if RAM_GB else ""
        info = QLabel(f"CPU cores in use: {ENGINE_INFO['cores']}. {memory_text} "
                      f"{gpu_text}")
        info.setWordWrap(True)
        layout.addWidget(info)
        box = QGroupBox("Preview")
        column = QVBoxLayout(box)
        self.buttons = []
        group = QButtonGroup(self)
        for label, key, base_cap, zoom_cap in PERFORMANCE_MODES:
            radio = QRadioButton(
                f"{label}  \u2014  up to {base_cap // 1_000_000} million pixels, "
                f"{zoom_cap // 1_000_000} million when you zoom in")
            radio.setChecked(key == mode)
            radio.setProperty("mode", key)
            group.addButton(radio)
            column.addWidget(radio)
            self.buttons.append(radio)
        layout.addWidget(box)
        card_box = QGroupBox("Graphics card")
        card_column = QVBoxLayout(card_box)
        if GPU_INFO["torch"] is None:
            card_text = ("PyTorch is not installed, so the CPU does all the work. "
                         "Install it with: pip install torch")
        elif GPU_INFO["ready"]:
            card_text = (f"Card: {GPU_INFO['name']} (PyTorch "
                         f"{GPU_INFO['version']}).")
        else:
            card_text = (f"PyTorch {GPU_INFO['version']} found no graphics card "
                         "it can use, so the CPU does all the work.")
        card_label = QLabel(card_text)
        card_label.setWordWrap(True)
        card_column.addWidget(card_label)
        self.gpu_check = QCheckBox("Use the graphics card for the tone and colour steps")
        self.gpu_check.setChecked(bool(GPU_COLOUR_ON["on"]))
        self.gpu_check.setEnabled(bool(GPU_INFO["ready"]))
        card_column.addWidget(self.gpu_check)
        layout.addWidget(card_box)
        note = QLabel("Fast uses less memory and is best on a big picture or a small "
                      "computer. Best quality uses more memory and shows a sharper "
                      "picture. The app keeps your choice.")
        note.setWordWrap(True)
        note.setStyleSheet("color: #a1a1aa;")
        layout.addWidget(note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def chosen(self):
        for radio in self.buttons:
            if radio.isChecked():
                return str(radio.property("mode"))
        return DEFAULT_PERFORMANCE

    def gpu_wanted(self):
        return bool(self.gpu_check.isChecked() and GPU_INFO["ready"])


class HelpGuideDialog(QDialog):
    """A wide, scrollable guide with a filter box.

    The height follows the free space on the screen, so the window never runs
    past the bottom edge.
    """

    def __init__(self, app_ref):
        super().__init__(app_ref)
        self.setWindowTitle("Shortcuts & Tool Guide")
        self.setModal(True)
        self.setMinimumSize(720, 430)
        self._fit_to_screen()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(9)

        title = QLabel("Shortcuts & Tool Guide")
        title.setStyleSheet("font-size: 18px; font-weight: bold;")
        layout.addWidget(title)

        sub = QLabel("Every tool, key and feature, grouped by the job you want to do. "
                     "Type in the box to find one.")
        sub.setWordWrap(True)
        sub.setStyleSheet("color: #a1a1aa;")
        layout.addWidget(sub)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Find a tool, a key or a feature...")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._render)
        layout.addWidget(self.search)

        self.view = QTextBrowser()
        self.view.setOpenLinks(False)
        self.view.setStyleSheet("QTextBrowser { border: 1px solid #3f3f46; "
                                "border-radius: 6px; padding: 6px; }")
        palette = self.view.palette()
        palette.setColor(QPalette.ColorRole.Base, QColor("#1f1f23"))
        palette.setColor(QPalette.ColorRole.Text, QColor("#f4f4f5"))
        self.view.setPalette(palette)
        self.view.document().setDefaultFont(QFont("Segoe UI", 10))
        layout.addWidget(self.view, 1)

        row = QHBoxLayout()
        self.count = QLabel("")
        self.count.setStyleSheet("color: #a1a1aa;")
        row.addWidget(self.count)
        row.addStretch()
        close_btn = QPushButton("Close")
        close_btn.setObjectName("primary")
        close_btn.clicked.connect(self.accept)
        row.addWidget(close_btn)
        layout.addLayout(row)

        self._render()
        self.search.setFocus()

    def _fit_to_screen(self):
        """Pick a size that fits the screen, with room to spare."""
        width, height = 1140, 840
        screen = QApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            width = max(720, min(width, area.width() - 70))
            height = max(430, min(height, area.height() - 80))
        self.resize(width, height)

    def _render(self, *_args):
        query = self.search.text().strip().lower()
        parts = [
            "<html><body>",
            "<p style='color:#a1a1aa; margin:0;'>OmniPixel Studio &mdash; 28 tools, "
            "26 blend modes, masks, layer styles, adjustments, filters, pen paths "
            "and PSD export.</p>",
        ]
        shown = 0
        for title, intro, rows in HELP_SECTIONS:
            hits = rows
            if query:
                hits = [r for r in rows
                        if query in r[0].lower() or query in r[1].lower()]
                if not hits and (query in title.lower() or query in intro.lower()):
                    hits = rows
                if not hits:
                    continue
            shown += len(hits)
            parts.append("<h2 style='color:#60a5fa; font-size:13pt; "
                         f"margin:15px 0 2px 0;'>{title}</h2>")
            if intro:
                parts.append(f"<p style='color:#d4d4d8; margin:0 0 6px 0;'>{intro}</p>")
            parts.append("<table width='100%' cellspacing='0' cellpadding='4' border='0'>")
            for keys, text in hits:
                parts.append("<tr><td width='160' valign='top' "
                             "style='color:#fbbf24; font-weight:bold;'>"
                             f"{keys}</td><td valign='top'>{text}</td></tr>")
            parts.append("</table>")
        if shown == 0:
            parts.append("<p style='color:#fca5a5; margin-top:16px;'>No match. "
                         "Try a shorter word, such as brush, mask or zoom.</p>")
            self.count.setText("No match")
        elif query:
            self.count.setText(f"{shown} entries match")
        else:
            self.count.setText(f"{shown} entries")
        parts.append("</body></html>")
        self.view.setHtml("".join(parts))


OBJECT_HEIGHT_SOURCES = [
    ("Brightness", "bright"), ("Darkness", "dark"),
    ("Red channel", "red"), ("Green channel", "green"), ("Blue channel", "blue"),
    ("Clear channel (transparency)", "alpha"),
]


def object_grid_size(width, height, cells):
    """Number of cells across and down for a picture of this size."""
    cols = int(max(4, min(int(cells), int(width))))
    rows = int(max(4, min(int(cells), round(cols * height / max(1, width)))))
    return cols, rows


def object_height_map(rgb, cells, source="bright", alpha=None):
    """Small grey map from the picture: one height number for each mesh corner."""
    h, w = rgb.shape[:2]
    cols, rows = object_grid_size(w, h, cells)
    small = cv2.resize(np.asarray(rgb, dtype=np.uint8), (cols, rows),
                       interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
    clear = None
    if alpha is not None:
        clear = cv2.resize(np.asarray(alpha, dtype=np.uint8), (cols, rows),
                           interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
    if source == "dark":
        grey = 1.0 - small.mean(axis=2)
    elif source == "red":
        grey = small[:, :, 0]
    elif source == "green":
        grey = small[:, :, 1]
    elif source == "blue":
        grey = small[:, :, 2]
    elif source == "alpha" and clear is not None and float(clear.max()) > 0.01:
        grey = clear
    else:
        grey = small[:, :, 0] * 0.299 + small[:, :, 1] * 0.587 + small[:, :, 2] * 0.114
    return np.clip(grey, 0.0, 1.0)


def object_cut_mask(alpha, cols, rows):
    """Cells of the picture that have paint, for the cut-out shape.

    Thin lines stay. Tiny specks go. Returns None when no shape is left.
    """
    try:
        clear = cv2.resize(np.asarray(alpha, dtype=np.uint8), (cols, rows),
                           interpolation=cv2.INTER_AREA)
    except Exception:
        return None
    mask = (clear >= 128).astype(np.uint8)
    if int(mask.sum()) == 0:
        return None
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    min_area = max(4, int(int(mask.sum()) * 0.005))
    for label in range(1, count):
        if int(stats[label, cv2.CC_STAT_AREA]) < min_area:
            mask[labels == label] = 0
    # Cells that touch only at a corner make a bad wall, so remove them.
    for _ in range(4):
        changed = False
        for mi in range(rows - 1):
            for mj in range(cols - 1):
                a = (mask[mi, mj] and mask[mi + 1, mj + 1]
                     and not mask[mi, mj + 1] and not mask[mi + 1, mj])
                b = (mask[mi, mj + 1] and mask[mi + 1, mj]
                     and not mask[mi, mj] and not mask[mi + 1, mj + 1])
                if a:
                    mask[mi + 1, mj + 1] = 0
                    changed = True
                elif b:
                    mask[mi, mj + 1] = 0
                    changed = True
        if not changed:
            break
    if int(mask.sum()) == 0:
        return None
    return mask.astype(bool)


def build_relief_mesh(rgb, cells=160, depth=20.0, width_mm=100.0, base_mm=3.0,
                      source="bright", invert=False, close_bottom=True, flat=False,
                      alpha=None, stretch=True, cutout=False, same_thickness=False):
    """Make a solid relief object from a picture.

    The picture becomes the top face. Walls and a flat bottom close the shape.
    With cutout the clear parts of the picture are removed, so the object keeps
    the outline of the picture. With same_thickness every part has the base
    thickness: the back follows the top, and a flat plate is exactly that
    thick. Units are millimetres.
    Returns (vertices, faces, texture coordinates).
    """
    grey = object_height_map(rgb, cells, source, alpha)
    if stretch and grey.size:
        low, high = float(grey.min()), float(grey.max())
        if high - low > 0.02:
            # Share the whole depth between the lightest and the darkest spot.
            grey = (grey - low) / (high - low)
    if invert:
        grey = 1.0 - grey
    if flat:
        # One height for the whole object: a flat slab, not a relief.
        grey = np.ones_like(grey)
    rows, cols = grey.shape
    keep = None
    if cutout and alpha is not None:
        keep = object_cut_mask(alpha, cols, rows)
    scale = float(width_mm) / max(1, cols)
    height_mm = rows * scale
    depth = max(0.0, float(depth))
    base = max(0.0, float(base_mm))
    # One thickness for the whole object, set by the base value.
    shell = bool(same_thickness)
    shell_mm = max(0.2, base)
    verts, uvs = [], []

    def top_z(i, j):
        if shell and flat:
            # A flat plate that is exactly one thickness tall.
            return shell_mm
        return base + float(grey[min(i, rows - 1), min(j, cols - 1)]) * depth

    def top_index(i, j):
        return i * (cols + 1) + j

    for i in range(rows + 1):
        for j in range(cols + 1):
            verts.append((j * scale, i * scale, top_z(i, j)))
            uvs.append((j / max(1, cols), 1.0 - i / max(1, rows)))
    top_count = len(verts)

    def bottom_index(i, j):
        return top_count + i * (cols + 1) + j

    for i in range(rows + 1):
        for j in range(cols + 1):
            z = top_z(i, j) - shell_mm if shell else 0.0
            verts.append((j * scale, i * scale, z))
            uvs.append((j / max(1, cols), 1.0 - i / max(1, rows)))

    faces = []
    for i in range(rows):
        for j in range(cols):
            if keep is not None and not keep[i, j]:
                continue
            a, b = top_index(i, j), top_index(i, j + 1)
            c, d = top_index(i + 1, j + 1), top_index(i + 1, j)
            faces.append((a, b, c))
            faces.append((a, c, d))
    if close_bottom:
        for i in range(rows):
            for j in range(cols):
                if keep is not None and not keep[i, j]:
                    continue
                a, b = bottom_index(i, j), bottom_index(i, j + 1)
                c, d = bottom_index(i + 1, j + 1), bottom_index(i + 1, j)
                faces.append((a, c, b))
                faces.append((a, d, c))
    # Walls: a vertical face at every outer edge, in both modes.
    def wall_left(i, j):
        faces.append((top_index(i, j), top_index(i + 1, j), bottom_index(i + 1, j)))
        faces.append((top_index(i, j), bottom_index(i + 1, j), bottom_index(i, j)))

    def wall_right(i, j):
        faces.append((top_index(i, j + 1), bottom_index(i, j + 1), bottom_index(i + 1, j + 1)))
        faces.append((top_index(i, j + 1), bottom_index(i + 1, j + 1), top_index(i + 1, j + 1)))

    def wall_front(i, j):
        faces.append((top_index(i, j), bottom_index(i, j), bottom_index(i, j + 1)))
        faces.append((top_index(i, j), bottom_index(i, j + 1), top_index(i, j + 1)))

    def wall_back(i, j):
        faces.append((top_index(i + 1, j), top_index(i + 1, j + 1), bottom_index(i + 1, j + 1)))
        faces.append((top_index(i + 1, j), bottom_index(i + 1, j + 1), bottom_index(i + 1, j)))

    for i in range(rows):
        for j in range(cols):
            if keep is not None and not keep[i, j]:
                continue
            if j == 0 or (keep is not None and not keep[i, j - 1]):
                wall_left(i, j)
            if j == cols - 1 or (keep is not None and not keep[i, j + 1]):
                wall_right(i, j)
            if i == 0 or (keep is not None and not keep[i - 1, j]):
                wall_front(i, j)
            if i == rows - 1 or (keep is not None and not keep[i + 1, j]):
                wall_back(i, j)
    # Keep only the vertices that a face uses (a cut shape leaves most unused).
    used = sorted({index for face in faces for index in face})
    remap = {old: new for new, old in enumerate(used)}
    verts = [verts[k] for k in used]
    uvs = [uvs[k] for k in used]
    faces = [(remap[a], remap[b], remap[c]) for a, b, c in faces]
    if keep is None:
        size = (cols * scale, height_mm)
    else:
        rows_used = np.where(keep.any(axis=1))[0]
        cols_used = np.where(keep.any(axis=0))[0]
        size = ((cols_used[-1] - cols_used[0] + 1) * scale,
                (rows_used[-1] - rows_used[0] + 1) * scale)
    return verts, faces, uvs, size


def mesh_normals(verts, faces):
    """One smooth normal for each vertex."""
    normals = [[0.0, 0.0, 0.0] for _ in verts]
    for face in faces:
        a, b, c = verts[face[0]], verts[face[1]], verts[face[2]]
        ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
        nx = uy * vz - uz * vy
        ny = uz * vx - ux * vz
        nz = ux * vy - uy * vx
        length = (nx * nx + ny * ny + nz * nz) ** 0.5
        if length < 1e-12:
            continue
        nx, ny, nz = nx / length, ny / length, nz / length
        for index in face:
            n = normals[index]
            n[0] += nx
            n[1] += ny
            n[2] += nz
    for n in normals:
        length = (n[0] ** 2 + n[1] ** 2 + n[2] ** 2) ** 0.5 or 1.0
        n[0] /= length
        n[1] /= length
        n[2] /= length
    return normals


def _face_normal(verts, face):
    a, b, c = verts[face[0]], verts[face[1]], verts[face[2]]
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    nx = uy * vz - uz * vy
    ny = uz * vx - ux * vz
    nz = ux * vy - uy * vx
    length = (nx * nx + ny * ny + nz * nz) ** 0.5 or 1.0
    return (nx / length, ny / length, nz / length)


def write_obj_file(path, verts, faces, uvs, texture_file=None,
                   smooth=True, object_name="OmniPixel Relief"):
    """Write a Wavefront OBJ file, with normals, texture coordinates and an MTL."""
    base = os.path.splitext(path)[0]
    mtl_name = os.path.basename(base) + ".mtl"
    lines = ["# OmniPixel Studio 3D object", f"# {len(verts)} vertices, {len(faces)} faces",
             f"mtllib {mtl_name}", f"o {object_name}"]
    lines += [f"v {v[0]:.5f} {v[1]:.5f} {v[2]:.5f}" for v in verts]
    lines += [f"vt {t[0]:.6f} {t[1]:.6f}" for t in uvs]
    lines.append("usemtl picture")
    if smooth:
        normals = mesh_normals(verts, faces)
        lines += [f"vn {n[0]:.5f} {n[1]:.5f} {n[2]:.5f}" for n in normals]
        lines.append("s 1")
        for face in faces:
            parts = [f"{index + 1}/{index + 1}/{index + 1}" for index in face]
            lines.append("f " + " ".join(parts))
    else:
        # One normal for each face keeps every corner sharp.
        lines.append("s off")
        for number, face in enumerate(faces, start=1):
            n = _face_normal(verts, face)
            lines.append(f"vn {n[0]:.5f} {n[1]:.5f} {n[2]:.5f}")
            parts = [f"{index + 1}/{index + 1}/{number}" for index in face]
            lines.append("f " + " ".join(parts))
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")
    mtl = ["# OmniPixel Studio material", "newmtl picture",
           "Ka 1.000 1.000 1.000", "Kd 1.000 1.000 1.000",
           "Ks 0.000 0.000 0.000", "Ns 10.0", "d 1.0", "illum 1"]
    if texture_file:
        mtl.append(f"map_Kd {texture_file}")
    with open(base + ".mtl", "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(mtl) + "\n")
    return path


def write_stl_file(path, verts, faces, name="OmniPixel Relief"):
    """Write a binary STL mesh."""
    with open(path, "wb") as fh:
        fh.write(name.encode("ascii", "replace")[:80].ljust(80, b" "))
        fh.write(struct.pack("<I", len(faces)))
        for face in faces:
            a, b, c = verts[face[0]], verts[face[1]], verts[face[2]]
            ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
            vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
            nx = uy * vz - uz * vy
            ny = uz * vx - ux * vz
            nz = ux * vy - uy * vx
            length = (nx * nx + ny * ny + nz * nz) ** 0.5 or 1.0
            fh.write(struct.pack("<3f", nx / length, ny / length, nz / length))
            for point in (a, b, c):
                fh.write(struct.pack("<3f", point[0], point[1], point[2]))
            fh.write(struct.pack("<H", 0))
    return path


class ObjectExportDialog(QDialog):
    """Ask how the picture becomes a 3D object file."""

    def __init__(self, width, height, has_clear=False, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Image to 3D Object")
        self.setMinimumWidth(380)
        self._has_clear = bool(has_clear)
        self._aspect = float(height) / max(1.0, float(width))
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.combo_format = QComboBox()
        self.combo_format.addItem("OBJ with texture (best for 3D apps)", "obj")
        self.combo_format.addItem("STL mesh (3D printing)", "stl")
        form.addRow("File type:", self.combo_format)
        self.combo_source = QComboBox()
        for label, key in OBJECT_HEIGHT_SOURCES:
            self.combo_source.addItem(label, key)
        self.combo_source.setToolTip("Which part of the picture becomes the height")
        form.addRow("Height from:", self.combo_source)
        self.spin_cells = QSpinBox()
        self.spin_cells.setRange(16, 400)
        self.spin_cells.setValue(160)
        self.spin_cells.setToolTip("More cells give more detail and a larger file")
        form.addRow("Detail (cells):", self.spin_cells)
        self.spin_depth = QDoubleSpinBox()
        self.spin_depth.setRange(0.0, 500.0)
        self.spin_depth.setDecimals(2)
        self.spin_depth.setValue(20.0)
        self.spin_depth.setSuffix(" mm")
        form.addRow("Height of the relief:", self.spin_depth)
        self.spin_width = QDoubleSpinBox()
        self.spin_width.setRange(1.0, 5000.0)
        self.spin_width.setDecimals(2)
        self.spin_width.setValue(100.0)
        self.spin_width.setSuffix(" mm")
        self.spin_width.valueChanged.connect(self._sync_size_label)
        form.addRow("Width:", self.spin_width)
        self.lbl_size = QLabel("")
        self.lbl_size.setStyleSheet("color: #a1a1aa; font-size: 11px;")
        form.addRow("", self.lbl_size)
        self.spin_base = QDoubleSpinBox()
        self.spin_base.setRange(0.0, 200.0)
        self.spin_base.setDecimals(2)
        self.spin_base.setValue(3.0)
        self.spin_base.setSuffix(" mm")
        self.spin_base.setToolTip("A flat floor under the relief, so the object is solid")
        self.lbl_base = QLabel("Base thickness:")
        form.addRow(self.lbl_base, self.spin_base)
        self.chk_stretch = QCheckBox("Use the full height range")
        self.chk_stretch.setChecked(True)
        self.chk_stretch.setToolTip(
            "Share the whole depth between the lightest and the darkest spot, "
            "so a low-contrast picture still makes a relief")
        form.addRow("", self.chk_stretch)
        self.chk_flat = QCheckBox("Flat top (same height everywhere)")
        self.chk_flat.setToolTip(
            "The whole object has one height. The picture shows only as a texture.")
        self.chk_flat.toggled.connect(self._sync_flat)
        form.addRow("", self.chk_flat)
        self.chk_same = QCheckBox("Same thickness")
        self.chk_same.toggled.connect(self._sync_flat)
        form.addRow("", self.chk_same)
        self.lbl_flat_note = QLabel("")
        self.lbl_flat_note.setWordWrap(True)
        self.lbl_flat_note.setStyleSheet("color: #71717a; font-size: 11px;")
        self.lbl_flat_note.setVisible(False)
        form.addRow("", self.lbl_flat_note)
        self.chk_cut = QCheckBox("Cut away the clear parts")
        self.chk_cut.setToolTip(
            "Follow the outline of the picture, so the object is the shape of "
            "the picture and not a rectangle")
        self.chk_cut.setChecked(self._has_clear)
        self.chk_cut.setEnabled(self._has_clear)
        if not self._has_clear:
            self.chk_cut.setToolTip("This picture has no clear parts")
        form.addRow("", self.chk_cut)
        self.chk_invert = QCheckBox("Invert the height")
        form.addRow("", self.chk_invert)
        self.chk_bottom = QCheckBox("Close the bottom")
        self.chk_bottom.setChecked(True)
        form.addRow("", self.chk_bottom)
        self.chk_smooth = QCheckBox("Smooth shading")
        self.chk_smooth.setChecked(True)
        self.chk_smooth.setToolTip(
            "Rounded shading. Flat top objects always keep sharp edges")
        form.addRow("", self.chk_smooth)
        self.chk_texture = QCheckBox("Write the picture as a texture (OBJ only)")
        self.chk_texture.setChecked(True)
        form.addRow("", self.chk_texture)
        layout.addLayout(form)
        note = QLabel("The object is built from the picture you see now, at full size.")
        note.setWordWrap(True)
        note.setStyleSheet("color: #71717a; font-size: 11px;")
        layout.addWidget(note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.combo_format.currentIndexChanged.connect(self._sync_format)
        self.chk_cut.toggled.connect(self._sync_flat)
        self._sync_format()
        self._sync_flat()
        self._sync_size_label()

    def _sync_format(self):
        is_obj = str(self.combo_format.currentData()) == "obj"
        self.chk_texture.setEnabled(is_obj)
        self.chk_smooth.setEnabled(is_obj)

    def _sync_flat(self):
        flat = bool(self.chk_flat.isChecked())
        same = bool(self.chk_same.isChecked())
        self.combo_source.setEnabled(not flat)
        self.chk_invert.setEnabled(not flat)
        self.chk_stretch.setEnabled(not flat)
        if flat:
            self.chk_stretch.setToolTip(
                "Flat top has one height, so the height range does not matter")
        else:
            self.chk_stretch.setToolTip(
                "Share the whole depth between the lightest and the darkest "
                "spot, so a low-contrast picture still makes a relief")
        one_plate = flat and same
        self.spin_depth.setEnabled(not one_plate)
        if one_plate:
            self.spin_depth.setToolTip(
                "The whole plate is one thickness, so the relief height is not used")
        else:
            self.spin_depth.setToolTip("How high the relief rises above the base")
        self._sync_same()

    def _sync_same(self):
        on = bool(self.chk_same.isChecked())
        self.lbl_base.setText("Thickness:" if on else "Base thickness:")
        self.spin_base.setMinimum(0.2 if on else 0.0)
        if on:
            self.chk_same.setToolTip(
                "The object has this thickness everywhere. With Flat top the "
                "plate is exactly this thick.")
            self.spin_base.setToolTip(
                "Every part of the object gets this thickness. Flat top makes "
                "a plate of this thickness. With a relief the back follows the top.")
        else:
            self.chk_same.setToolTip(
                "Keep one thickness for the whole object. Flat top makes a plate "
                "of the Thickness value. With a relief the back follows the top.")
            self.spin_base.setToolTip(
                "A flat floor under the relief, so the object is solid")
        self._sync_note()

    def _sync_note(self):
        if not self.chk_flat.isChecked():
            self.lbl_flat_note.setVisible(False)
            return
        if self.chk_same.isChecked():
            thick = "The plate is as thick as the Thickness value (0.2 mm minimum)."
        else:
            thick = ("The thickness is the Base thickness plus the Height of "
                     "the relief.")
        if self.chk_cut.isChecked():
            self.lbl_flat_note.setText(
                "Flat top: a plate in the outline of the picture. " + thick)
        else:
            self.lbl_flat_note.setText(
                "Flat top: a rectangle plate. A slicer cannot show the picture, "
                "so it looks like a plain box. " + thick)
        self.lbl_flat_note.setVisible(True)

    def _sync_size_label(self):
        height = self.spin_width.value() * self._aspect
        self.lbl_size.setText(f"The object will be {self.spin_width.value():.1f} x {height:.1f} mm")

    def result_values(self):
        return {
            "format": str(self.combo_format.currentData() or "obj"),
            "source": str(self.combo_source.currentData() or "bright"),
            "cells": int(self.spin_cells.value()),
            "depth": float(self.spin_depth.value()),
            "width": float(self.spin_width.value()),
            "base": float(self.spin_base.value()),
            "invert": bool(self.chk_invert.isChecked()),
            "flat": bool(self.chk_flat.isChecked()),
            "stretch": bool(self.chk_stretch.isChecked()),
            "bottom": bool(self.chk_bottom.isChecked()),
            "smooth": bool(self.chk_smooth.isChecked()),
            "texture": bool(self.chk_texture.isChecked()),
            "cut": bool(self.chk_cut.isChecked()) and self.chk_cut.isEnabled(),
            "same": bool(self.chk_same.isChecked()),
        }


class NewAnimationDialog(QDialog):
    """Ask for the size, frame count and rate of a new animation."""

    def __init__(self, width, height, parent=None):
        super().__init__(parent)
        self.setWindowTitle("New Animation")
        self.setMinimumWidth(340)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.spin_w = QSpinBox()
        self.spin_w.setRange(8, 8192)
        self.spin_w.setValue(int(max(8, min(8192, width))))
        form.addRow("Width:", self.spin_w)
        self.spin_h = QSpinBox()
        self.spin_h.setRange(8, 8192)
        self.spin_h.setValue(int(max(8, min(8192, height))))
        form.addRow("Height:", self.spin_h)
        self.spin_frames = QSpinBox()
        self.spin_frames.setRange(1, 2000)
        self.spin_frames.setValue(24)
        form.addRow("Frames:", self.spin_frames)
        self.spin_fps = QDoubleSpinBox()
        self.spin_fps.setRange(1.0, 60.0)
        self.spin_fps.setDecimals(2)
        self.spin_fps.setValue(12.0)
        form.addRow("Frames per second:", self.spin_fps)
        self.combo_type = QComboBox()
        for label, key in ANIMATION_EXPORT_TYPES:
            self.combo_type.addItem(label, key)
        self.combo_type.setToolTip("File type used when you export the animation")
        form.addRow("File type:", self.combo_type)
        self.chk_transparent = QCheckBox("Transparent background")
        form.addRow("", self.chk_transparent)
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def result_values(self):
        return (int(self.spin_w.value()), int(self.spin_h.value()),
                int(self.spin_frames.value()), float(self.spin_fps.value()),
                bool(self.chk_transparent.isChecked()),
                str(self.combo_type.currentData() or "gif"))


class DocumentState:
    """One open project: its picture, its history and its frame mode."""

    def __init__(self):
        self.engine = None
        self.history = []
        self.redo_stack = []
        self.doc_name = "Untitled"
        self.dirty = False
        self.selection_outline = []
        self.zoom = 1.0
        self.fit_mode = True
        self.pan = QPointF(0.0, 0.0)
        self.rotation = 0.0
        self.frame_mode = None
        self.frame_items = []
        self.video_index = 0
        self.video = None
        self.anim = None
        self.anim_export_type = "gif"
        self.fps = 12.0
        self.video_frame_version = -1
        self.autosaved_version = -1
        self.pen_paths = []
        self.pen_active = -1
        self.path_points = []
        self.kind = "image"
        self.scene = None
        self.audio = None

    def title(self):
        name = self.doc_name or "Untitled"
        if len(name) > 18:
            name = name[:17] + "…"
        return name


class LayerListWidget(QListWidget):
    """A layer list with a clickable eye at the start of each row."""

    eye_clicked = pyqtSignal(int)

    def eye_zone_width(self, item):
        """Width of this row's own eye mark, in pixels."""
        marker = str(item.data(Qt.ItemDataRole.UserRole + 1) or "[👁]")
        metrics = QFontMetrics(self.font())
        return (metrics.horizontalAdvance(marker) +
                metrics.horizontalAdvance(" ") + 8)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position().toPoint()
            item = self.itemAt(pos)
            if item is not None:
                rect = self.visualItemRect(item)
                if rect.left() <= pos.x() <= rect.left() + self.eye_zone_width(item):
                    index = item.data(Qt.ItemDataRole.UserRole)
                    if index is not None:
                        self.eye_clicked.emit(int(index))
                        return
        super().mousePressEvent(event)


# ---------------------------------------------------------------------------
# Audio editor
# ---------------------------------------------------------------------------
AUDIO_OPEN_FILTER = ("Sound files (*.wav *.mp3 *.flac *.ogg *.opus *.m4a *.aac "
                     "*.aiff *.aif *.wma *.mp4 *.mov *.mkv *.webm);;All Files (*)")
AUDIO_SAVE_TYPES = (("WAV (no compression)", ".wav"), ("MP3", ".mp3"),
                    ("FLAC (lossless)", ".flac"), ("OGG Vorbis", ".ogg"),
                    ("M4A (AAC)", ".m4a"))
_AUDIO_CLIP = {"data": None, "rate": 44100}


def fmt_clock(seconds, decimals=2):
    """A time as minutes:seconds, for the ruler and the transport."""
    seconds = max(0.0, float(seconds))
    minutes = int(seconds // 60)
    rest = seconds - minutes * 60
    text = f"{rest:.{decimals}f}"
    if len(text.split(".")[0]) < 2:
        text = "0" + text
    return f"{minutes}:{text}"


def _read_wav(path):
    """Read a PCM wave file. Returns (float32 samples shaped frames x channels, rate)."""
    import wave
    with wave.open(path, "rb") as handle:
        channels = handle.getnchannels()
        width = handle.getsampwidth()
        rate = handle.getframerate()
        raw = handle.readframes(handle.getnframes())
    if width == 1:
        data = (np.frombuffer(raw, np.uint8).astype(np.float32) - 128.0) / 128.0
    elif width == 2:
        data = np.frombuffer(raw, "<i2").astype(np.float32) / 32768.0
    elif width == 3:
        bytes3 = np.frombuffer(raw, np.uint8).reshape(-1, 3).astype(np.int32)
        value = bytes3[:, 0] | (bytes3[:, 1] << 8) | (bytes3[:, 2] << 16)
        value = np.where(value >= (1 << 23), value - (1 << 24), value)
        data = value.astype(np.float32) / float(1 << 23)
    elif width == 4:
        data = np.frombuffer(raw, "<i4").astype(np.float32) / 2147483648.0
    else:
        raise RuntimeError("This wave file uses a sample size the editor cannot read.")
    if channels < 1:
        channels = 1
    data = data.reshape(-1, channels)
    return np.ascontiguousarray(data, dtype=np.float32), int(rate)


def write_wav(path, data, rate):
    """Write samples as a 16 bit PCM wave file."""
    import wave
    data = np.asarray(data, dtype=np.float32)
    if data.ndim == 1:
        data = data[:, None]
    pcm = (np.clip(data, -1.0, 1.0) * 32767.0).astype("<i2")
    with wave.open(path, "wb") as handle:
        handle.setnchannels(max(1, int(data.shape[1])))
        handle.setsampwidth(2)
        handle.setframerate(max(1, int(rate)))
        handle.writeframes(pcm.tobytes())


def read_audio_file(path):
    """Read any sound file ffmpeg knows. Returns (samples, rate)."""
    ffmpeg = find_ffmpeg()
    if ffmpeg:
        temp_dir = tempfile.mkdtemp(prefix="omnipixel_audio_")
        out = os.path.join(temp_dir, "decode.wav")
        try:
            run = subprocess.run(
                [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-nostdin",
                 "-i", path, "-vn", "-acodec", "pcm_s16le", out],
                capture_output=True, text=True, timeout=3600)
            if run.returncode == 0 and os.path.isfile(out):
                return _read_wav(out)
            lines = [line for line in (run.stderr or "").splitlines() if line.strip()]
            raise RuntimeError(lines[-1] if lines else "ffmpeg could not read this file")
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)
    return _read_wav(path)


def export_audio_file(path, data, rate):
    """Write the samples to a file. Non-wave types go through ffmpeg."""
    ffmpeg = find_ffmpeg()
    ext = os.path.splitext(path)[1].lower()
    if not ffmpeg or ext == ".wav":
        write_wav(path, data, rate)
        return
    temp_dir = tempfile.mkdtemp(prefix="omnipixel_export_")
    source = os.path.join(temp_dir, "source.wav")
    try:
        write_wav(source, data, rate)
        run = subprocess.run(
            [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-nostdin",
             "-i", source, "-vn", "-b:a", "192k", path],
            capture_output=True, text=True, timeout=3600)
        if run.returncode != 0:
            lines = [line for line in (run.stderr or "").splitlines() if line.strip()]
            raise RuntimeError(lines[-1] if lines else "ffmpeg could not write this file")
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def audio_gain(data, db):
    return (data * float(10.0 ** (db / 20.0))).astype(np.float32)


def audio_normalize(data, peak=0.98):
    top = float(np.max(np.abs(data))) if data.size else 0.0
    if top <= 1e-9:
        return data.copy()
    return (data * (peak / top)).astype(np.float32)


def audio_fade(data, rate, seconds, fade_in=True):
    count = min(len(data), max(1, int(rate * max(0.001, seconds))))
    if count < 1:
        return data.copy()
    ramp = np.linspace(0.0, 1.0, count, dtype=np.float32) ** 2
    out = data.astype(np.float32, copy=True)
    if fade_in:
        out[:count] *= ramp[:, None]
    else:
        out[-count:] *= ramp[::-1, None]
    return out


def audio_shape_fft(data, rate, shaper):
    """Change the loudness of each pitch band with a smooth curve."""
    total = len(data)
    if total < 8:
        return data.copy()
    freqs = np.fft.rfftfreq(total, 1.0 / max(1, rate))
    curve = np.asarray(shaper(freqs), dtype=np.float32)
    out = np.empty_like(data)
    for channel in range(data.shape[1]):
        spectrum = np.fft.rfft(data[:, channel].astype(np.float64))
        out[:, channel] = np.fft.irfft(spectrum * curve, total)
    return out.astype(np.float32)


def _lowpass_curve(cutoff, order=4.0):
    cutoff = max(10.0, float(cutoff))
    return lambda f: 1.0 / np.sqrt(1.0 + (f / cutoff) ** (2.0 * order))


def _highpass_curve(cutoff, order=4.0):
    cutoff = max(10.0, float(cutoff))
    return lambda f: 1.0 / np.sqrt(1.0 + (cutoff / np.maximum(f, 0.01)) ** (2.0 * order))


def _shelf_curve(freq, db, high=True, width=0.6):
    freq = max(20.0, float(freq))
    amount = float(10.0 ** (db / 20.0))

    def curve(f):
        place = np.clip((np.log10(np.maximum(f, 1.0)) - np.log10(freq)) / width,
                        -1.0, 1.0)
        weight = (place + 1.0) * 0.5 if high else (1.0 - place) * 0.5
        return 1.0 + (amount - 1.0) * weight
    return curve


def _smooth_envelope(data, rate, window=0.02, hold=0.01):
    """A loudness envelope of the loudest channel."""
    mono = np.max(np.abs(data), axis=1) if data.ndim > 1 else np.abs(data)
    step = max(1, int(rate * hold))
    pad = (-len(mono)) % step
    folded = np.pad(mono, (0, pad)).reshape(-1, step).mean(axis=1)
    held = np.repeat(folded, step)[:len(mono)]
    size = max(1, int(rate * window))
    return np.convolve(held, np.ones(size, dtype=np.float32) / size, mode="same")


def audio_noise_gate(data, rate, threshold_db):
    threshold = float(10.0 ** (threshold_db / 20.0))
    envelope = _smooth_envelope(data, rate)
    knee = max(threshold * 0.5, 1e-6)
    gain = np.clip((envelope - knee) / knee, 0.0, 1.0)
    gain = np.convolve(gain, np.ones(max(1, int(rate * 0.03)), dtype=np.float32) /
                       max(1, int(rate * 0.03)), mode="same")
    return (data * gain[:, None]).astype(np.float32)


def audio_compress(data, rate, threshold_db, ratio):
    threshold = float(10.0 ** (threshold_db / 20.0))
    ratio = max(1.0, float(ratio))
    envelope = _smooth_envelope(data, rate, window=0.03, hold=0.005)
    gain = np.where(envelope > threshold,
                    (threshold / np.maximum(envelope, 1e-9)) ** (1.0 - 1.0 / ratio),
                    1.0)
    return (data * np.clip(gain, 0.0, 1.0)[:, None]).astype(np.float32)


def audio_echo(data, rate, delay_s, feedback, mix):
    out = data.astype(np.float32, copy=True)
    delay = max(1, int(rate * max(0.001, delay_s)))
    feedback = max(0.0, min(0.95, float(feedback)))
    mix = max(0.0, min(1.0, float(mix)))
    for tap in range(1, 6):
        step = delay * tap
        if step >= len(data):
            break
        out[step:] += data[:-step] * (feedback ** (tap - 1)) * mix
    return out


def audio_reverb(data, rate, mix, decay=0.5):
    out = data.astype(np.float32, copy=True)
    mix = max(0.0, min(1.0, float(mix)))
    for milliseconds, level in ((23, 0.55), (37, 0.42), (53, 0.32),
                                (79, 0.22), (113, 0.14)):
        step = max(1, int(rate * milliseconds / 1000.0))
        if step >= len(data):
            continue
        out[step:] += data[:-step] * mix * level * decay
    return out


def audio_change_speed(data, factor):
    """Make the sound faster or slower. The pitch changes with the speed."""
    factor = max(0.25, min(4.0, float(factor)))
    if abs(factor - 1.0) < 1e-6 or len(data) < 2:
        return data.copy()
    new_len = max(1, int(round(len(data) / factor)))
    place = np.linspace(0.0, len(data) - 1.0, new_len)
    out = np.empty((new_len, data.shape[1]), dtype=np.float32)
    for channel in range(data.shape[1]):
        out[:, channel] = np.interp(place, np.arange(len(data), dtype=np.float32),
                                    data[:, channel]).astype(np.float32)
    return out


class AudioWaveform(QWidget):
    """The sound on screen: a time ruler, the wave shape, the selection and the playhead."""

    RULER = 22

    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.setMinimumHeight(220)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setToolTip("Drag to select part of the sound. Click to move the playhead. "
                        "Use the wheel to zoom, and the middle button to move the view.")
        self._anchor = None
        self._pan_x = None
        self._pan_start = 0

    # --- mapping --------------------------------------------------------
    def _sample_at(self, x):
        width = max(1, self.width())
        ed = self.editor
        return int(ed.view_start + max(0.0, min(float(width), float(x))) /
                   width * ed.view_span)

    def _x_of(self, sample):
        width = max(1, self.width())
        return (sample - self.editor.view_start) / max(1, self.editor.view_span) * width

    # --- painting -------------------------------------------------------
    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        width, height = self.width(), self.height()
        painter.fillRect(self.rect(), QColor("#101012"))
        ed = self.editor
        painter.setPen(QColor("#3f3f46"))
        painter.drawLine(0, self.RULER, width, self.RULER)
        if ed.data is None or len(ed.data) == 0:
            painter.setPen(QColor("#71717a"))
            font = QFont("Segoe UI", 11)
            painter.setFont(font)
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter,
                             "No sound open.\nClick Open Sound to choose a file.")
            return
        total = len(ed.data)
        channels = ed.data.shape[1]
        span = max(1, ed.view_span)
        start = max(0, int(ed.view_start))

        # Time ruler. Pick a step that leaves room for each label.
        per_pixel = span / max(1, width)
        step = next((candidate for candidate in
                     (0.001, 0.005, 0.01, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10,
                      15, 30, 60, 120, 300, 600, 1800)
                     if candidate / per_pixel >= 86), 3600)
        first = int(start / ed.rate / step) * step
        last = (start + span) / ed.rate + step
        painter.setFont(QFont("Segoe UI", 8))
        mark = first
        while mark <= last:
            x = (mark * ed.rate - start) / span * width
            if -40 <= x <= width + 40:
                painter.setPen(QColor("#3f3f46"))
                painter.drawLine(int(x), self.RULER - 4, int(x), self.RULER)
                painter.setPen(QColor("#a1a1aa"))
                painter.drawText(int(x) + 3, self.RULER - 7,
                                 fmt_clock(mark, 3 if step < 1 else 0))
            mark += step

        # Selection.
        begin, end = ed.sel
        if end > begin:
            x1, x2 = self._x_of(begin), self._x_of(end)
            painter.fillRect(QRectF(x1, self.RULER, max(1.0, x2 - x1),
                                    height - self.RULER),
                             QColor(34, 211, 238, 42))
            painter.setPen(QPen(QColor("#22d3ee"), 1))
            painter.drawLine(QPointF(x1, self.RULER), QPointF(x1, height))
            painter.drawLine(QPointF(x2, self.RULER), QPointF(x2, height))

        # Wave shape, one lane for each channel.
        lane_h = (height - self.RULER - 6) / max(1, channels)
        columns = max(1, min(width, 2600))
        for channel in range(channels):
            top = self.RULER + channel * lane_h
            middle = top + lane_h / 2.0
            painter.setPen(QColor("#27272a"))
            painter.drawLine(0, int(middle), width, int(middle))
            painter.setPen(QPen(QColor("#38bdf8" if channel == 0 else "#4ade80"), 1))
            amplitude = (lane_h / 2.0 - 4.0) * ed.view_gain
            for column in range(columns):
                s0 = start + int(column * span / columns)
                s1 = start + int((column + 1) * span / columns)
                s0 = max(0, min(total - 1, s0))
                s1 = max(s0 + 1, min(total, s1))
                piece = ed.data[s0:s1, channel]
                if piece.size == 0:
                    continue
                low = float(np.min(piece)) * amplitude
                high = float(np.max(piece)) * amplitude
                x = column * width / columns
                painter.drawLine(QPointF(x, middle - high), QPointF(x, middle - low))
            label = "L" if channel == 0 else ("R" if channel == 1 else f"C{channel + 1}")
            painter.setPen(QColor("#52525b"))
            painter.drawText(6, int(top) + 12, label)

        # Playhead.
        x = self._x_of(ed.playhead)
        if -2 <= x <= width + 2:
            painter.setPen(QPen(QColor("#f43f5e"), 1.6))
            painter.drawLine(QPointF(x, self.RULER - 10), QPointF(x, height))
            painter.setBrush(QColor("#f43f5e"))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawPolygon(QPolygonF([QPointF(x - 5, self.RULER - 11),
                                           QPointF(x + 5, self.RULER - 11),
                                           QPointF(x, self.RULER - 3)]))

    # --- mouse ----------------------------------------------------------
    def mousePressEvent(self, event):
        ed = self.editor
        if ed.data is None:
            return
        position = event.position().x()
        sample = self._sample_at(position)
        if event.button() == Qt.MouseButton.MiddleButton:
            self._pan_x = position
            self._pan_start = ed.view_start
            return
        if event.button() == Qt.MouseButton.RightButton:
            self._menu(event)
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self.setFocus()
            if (event.modifiers() & Qt.KeyboardModifier.ShiftModifier
                    and ed.sel[1] > ed.sel[0]):
                self._anchor = ed.sel[0]
            else:
                self._anchor = sample
                ed.set_playhead(sample)
                ed.set_selection(sample, sample)
            self.update()

    def mouseMoveEvent(self, event):
        ed = self.editor
        if ed.data is None:
            return
        if self._anchor is not None:
            sample = self._sample_at(event.position().x())
            ed.set_selection(min(self._anchor, sample), max(self._anchor, sample))
            self.update()
            return
        if self._pan_x is not None:
            shift = int((self._pan_x - event.position().x()) *
                        ed.view_span / max(1, self.width()))
            ed.view_start = self._pan_start + shift
            ed.clamp_view()
            self.update()
            ed.sync_info()

    def mouseReleaseEvent(self, _event):
        self._anchor = None
        self._pan_x = None

    def mouseDoubleClickEvent(self, _event):
        self.editor.select_all()

    def wheelEvent(self, event):
        if self.editor.data is None:
            return
        delta = event.angleDelta().y()
        if delta == 0:
            return
        self.editor.zoom_at(event.position().x(), 1 / 1.25 if delta > 0 else 1.25)

    def _menu(self, event):
        ed = self.editor
        menu = QMenu(self)
        menu.addAction("Select All", ed.select_all)
        menu.addAction("Clear Selection", ed.clear_selection)
        menu.addAction("Play / Pause", ed.toggle_play)
        menu.addAction("Stop", ed.stop)
        menu.addSeparator()
        menu.addAction("Zoom In", lambda: ed.zoom_at(self.width() / 2, 1 / 1.5))
        menu.addAction("Zoom Out", lambda: ed.zoom_at(self.width() / 2, 1.5))
        menu.addAction("Fit the Whole Sound", ed.fit_view)
        menu.exec(event.globalPosition().toPoint())
        menu.deleteLater()

    def event(self, event):
        """Keep the editor keys when a menu shortcut uses the same keys."""
        if event.type() == QEvent.Type.ShortcutOverride and self.editor.data is not None:
            control = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
            key = event.key()
            if key in (Qt.Key.Key_Space, Qt.Key.Key_Delete, Qt.Key.Key_Home,
                       Qt.Key.Key_End, Qt.Key.Key_Left, Qt.Key.Key_Right):
                event.accept()
                return True
            if control and key in (Qt.Key.Key_A, Qt.Key.Key_C, Qt.Key.Key_X,
                                   Qt.Key.Key_V, Qt.Key.Key_Z, Qt.Key.Key_Y):
                event.accept()
                return True
        return super().event(event)

    def keyPressEvent(self, event):
        if not self.editor.handle_key(event):
            super().keyPressEvent(event)


class AudioSpectrum(QWidget):
    """A small analyzer: the loudness of each pitch band in the part on screen."""

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(84)
        self.setMaximumHeight(104)
        self.setToolTip("How loud each pitch band is in the part of the sound on screen.")
        self.bars = np.zeros(40, dtype=np.float32)

    def set_audio(self, samples, rate):
        if samples is None or len(samples) < 64 or rate <= 0:
            self.bars = np.zeros(40, dtype=np.float32)
            self.update()
            return
        block = np.asarray(samples[:65536], dtype=np.float64)
        if block.ndim > 1:
            block = block.mean(axis=1)
        block = block * np.hanning(len(block))
        spectrum = np.abs(np.fft.rfft(block))
        freqs = np.fft.rfftfreq(len(block), 1.0 / max(1, rate))
        edges = np.geomspace(30.0, max(40.0, min(16000.0, rate / 2.0)), 41)
        bars = np.zeros(40, dtype=np.float32)
        for index in range(40):
            part = spectrum[(freqs >= edges[index]) & (freqs < edges[index + 1])]
            bars[index] = float(part.mean()) if part.size else 0.0
        level = 20.0 * np.log10(bars + 1e-9)
        self.bars = np.clip((level + 62.0) / 72.0, 0.0, 1.0).astype(np.float32)
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#111113"))
        width, height = self.width(), self.height()
        count = len(self.bars)
        gap = 2.0
        bar_width = max(1.0, (width - gap * count) / count)
        gradient = QLinearGradient(0, height, 0, 0)
        gradient.setColorAt(0.0, QColor("#0369a1"))
        gradient.setColorAt(0.6, QColor("#22d3ee"))
        gradient.setColorAt(1.0, QColor("#f472b6"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(gradient))
        for index, value in enumerate(self.bars):
            x = index * (bar_width + gap)
            painter.drawRect(QRectF(x, height - height * float(value), bar_width,
                                    height * float(value)))


class AudioEditor(QWidget):
    """A whole sound studio in one tab: wave view, transport, tools and effects."""

    def __init__(self, app_ref=None):
        super().__init__()
        self.app = app_ref
        self.data = None
        self.rate = 44100
        self.path = None
        self.name = "Audio"
        self.sel = (0, 0)
        self.playhead = 0
        self.view_start = 0
        self.view_span = 44100 * 5
        self.view_gain = 1.0
        self.undo_stack = []
        self.redo_stack = []
        self.dirty = False
        self.loop = False
        self.volume = 80
        self._player = None
        self._out = None
        self._play_origin = 0
        self._play_end = 0
        self._looping = False
        self._pending_seek = None
        self._temp_dir = None
        self._play_file = None
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._tick)
        self._needs_audio = []
        # The sound tools must not make the picture workspace any wider.
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self._build_ui()

    # --- building --------------------------------------------------------
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(4)
        self.btn_open = QPushButton("Open Sound...")
        self.btn_open.setToolTip("Open a sound file, or a video file to take its sound")
        self.btn_open.clicked.connect(lambda: self.open_file())
        self.btn_save = QPushButton("Save As...")
        self.btn_save.setToolTip("Write the whole sound to a file")
        self.btn_save.clicked.connect(self.save_as)
        self.btn_export = QPushButton("Export Selection...")
        self.btn_export.setToolTip("Write only the selected part to a file")
        self.btn_export.clicked.connect(self.export_selection)
        self.btn_play = QPushButton("Play")
        self.btn_play.setToolTip("Play the sound (Space)")
        self.btn_play.clicked.connect(self.toggle_play)
        self.btn_stop = QPushButton("Stop")
        self.btn_stop.setToolTip("Stop the sound and keep the playhead") 
        self.btn_stop.clicked.connect(self.stop)
        self.chk_loop = QCheckBox("Loop Selection")
        self.chk_loop.setToolTip("Play the selected part again and again")
        self.chk_loop.toggled.connect(self._set_loop)
        self.combo_rate = QComboBox()
        for label, value in (("1.0x Speed", 1.0), ("0.5x Speed", 0.5),
                             ("0.75x Speed", 0.75), ("1.5x Speed", 1.5),
                             ("2.0x Speed", 2.0)):
            self.combo_rate.addItem(label, value)
        self.combo_rate.setToolTip("Play faster or slower without changing the pitch")
        self.combo_rate.currentIndexChanged.connect(self._set_playback_rate)
        self.slider_volume = QSlider(Qt.Orientation.Horizontal)
        self.slider_volume.setRange(0, 100)
        self.slider_volume.setValue(self.volume)
        self.slider_volume.setFixedWidth(110)
        self.slider_volume.setToolTip("Playback volume")
        self.slider_volume.valueChanged.connect(self._set_volume)
        self.lbl_clock = QLabel("0:00.00 / 0:00.00")
        self.lbl_clock.setStyleSheet("color: #a1a1aa; font-family: Consolas;")
        self.lbl_clock.setMinimumWidth(150)
        self.btn_undo = QPushButton("Undo")
        self.btn_undo.setToolTip("Undo the last sound change (Ctrl+Z)")
        self.btn_undo.clicked.connect(self.undo)
        self.btn_redo = QPushButton("Redo")
        self.btn_redo.setToolTip("Redo the last undone change")
        self.btn_redo.clicked.connect(self.redo)
        for widget in (self.btn_open, self.btn_save, self.btn_export):
            top.addWidget(widget)
        top.addSpacing(8)
        for widget in (self.btn_play, self.btn_stop, self.chk_loop, self.combo_rate):
            top.addWidget(widget)
        top.addWidget(QLabel("Vol:"))
        top.addWidget(self.slider_volume)
        top.addWidget(self.lbl_clock)
        top.addStretch(1)
        top.addWidget(self.btn_undo)
        top.addWidget(self.btn_redo)
        root.addLayout(top)

        edit_row = QHBoxLayout()
        edit_row.setSpacing(4)
        self.btn_all = QPushButton("Select All")
        self.btn_all.clicked.connect(self.select_all)
        self.btn_none = QPushButton("Clear Selection")
        self.btn_none.clicked.connect(self.clear_selection)
        self.btn_cut = QPushButton("Cut")
        self.btn_cut.setToolTip("Take the selection out and keep it (Ctrl+X)")
        self.btn_cut.clicked.connect(self.cut)
        self.btn_copy = QPushButton("Copy")
        self.btn_copy.clicked.connect(self.copy)
        self.btn_paste = QPushButton("Paste")
        self.btn_paste.setToolTip("Put the copied sound at the playhead (Ctrl+V)")
        self.btn_paste.clicked.connect(self.paste)
        self.btn_delete = QPushButton("Delete")
        self.btn_delete.setToolTip("Remove the selected sound (Delete)")
        self.btn_delete.clicked.connect(self.delete_selection)
        self.btn_trim = QPushButton("Trim to Selection")
        self.btn_trim.clicked.connect(self.trim_to_selection)
        self.btn_zero = QPushButton("Silence")
        self.btn_zero.setToolTip("Make the selected sound quiet")
        self.btn_zero.clicked.connect(self.silence)
        self.btn_loud = QPushButton("Normalize")
        self.btn_loud.setToolTip("Make the loudest peak near the top without clipping")
        self.btn_loud.clicked.connect(self.normalize)
        self.btn_reverse = QPushButton("Reverse")
        self.btn_reverse.clicked.connect(self.reverse)
        self.btn_invert = QPushButton("Invert Phase")
        self.btn_invert.setToolTip("Turn the wave upside down")
        self.btn_invert.clicked.connect(self.invert)
        for widget in (self.btn_all, self.btn_none):
            edit_row.addWidget(widget)
        edit_row.addSpacing(8)
        for widget in (self.btn_cut, self.btn_copy, self.btn_paste, self.btn_delete):
            edit_row.addWidget(widget)
        edit_row.addSpacing(8)
        for widget in (self.btn_trim, self.btn_zero, self.btn_loud,
                       self.btn_reverse, self.btn_invert):
            edit_row.addWidget(widget)
        edit_row.addStretch(1)
        root.addLayout(edit_row)

        body = QHBoxLayout()
        body.setSpacing(6)
        body.addWidget(self._build_tool_panel())

        center = QVBoxLayout()
        center.setSpacing(3)
        self.wave = AudioWaveform(self)
        center.addWidget(self.wave, stretch=1)
        self.lbl_hint = QLabel("Drag on the wave to select part of the sound. "
                               "Click to move the playhead. Wheel to zoom.")
        self.lbl_hint.setStyleSheet("color: #71717a; font-size: 11px;")
        center.addWidget(self.lbl_hint)
        self.status = QLabel("Open a sound file to start.")
        self.status.setStyleSheet("color: #a1a1aa; font-size: 11px;")
        center.addWidget(self.status)
        body.addLayout(center, stretch=1)

        body.addWidget(self._build_effect_panel())
        root.addLayout(body, stretch=1)
        self._needs_audio += [self.btn_save, self.btn_export, self.btn_play, self.btn_stop,
                              self.btn_cut, self.btn_copy, self.btn_paste, self.btn_delete,
                              self.btn_trim, self.btn_zero, self.btn_loud,
                              self.btn_reverse, self.btn_invert]
        self._sync_buttons()

    def _build_tool_panel(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFixedWidth(196)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        holder = QWidget()
        column = QVBoxLayout(holder)
        column.setContentsMargins(2, 2, 2, 2)
        column.setSpacing(6)

        selection = QGroupBox("SELECTION")
        sel_box = QVBoxLayout(selection)
        btn_all = QPushButton("Select All")
        btn_all.clicked.connect(self.select_all)
        btn_none = QPushButton("Clear Selection")
        btn_none.clicked.connect(self.clear_selection)
        btn_start = QPushButton("Playhead to Start")
        btn_start.clicked.connect(lambda: self.set_playhead(0))
        btn_end = QPushButton("Playhead to End")
        btn_end.clicked.connect(lambda: self.set_playhead(self._frames() - 1))
        for widget in (btn_all, btn_none, btn_start, btn_end):
            sel_box.addWidget(widget)
        sel_box.addWidget(QLabel("Select the time:\n"))
        self.spin_seconds = QDoubleSpinBox()
        self.spin_seconds.setRange(0.01, 3600.0)
        self.spin_seconds.setDecimals(2)
        self.spin_seconds.setValue(1.0)
        self.spin_seconds.setSuffix(" s")
        self.spin_seconds.setToolTip("Length of a timed selection or fade")
        btn_span = QPushButton("Select This Length")
        btn_span.setToolTip("Select the length above, starting at the playhead")
        btn_span.clicked.connect(self.select_seconds)
        sel_box.addWidget(self.spin_seconds)
        sel_box.addWidget(btn_span)
        column.addWidget(selection)

        edit = QGroupBox("EDIT")
        edit_box = QVBoxLayout(edit)
        self.btn_insert = QPushButton("Insert 1 s Silence")
        self.btn_insert.clicked.connect(self.insert_silence)
        self.btn_mono = QPushButton("Downmix to Mono")
        self.btn_mono.clicked.connect(self.downmix_mono)
        self.btn_stereo = QPushButton("Make Stereo")
        self.btn_stereo.setToolTip("Copy a mono sound to the left and right channels")
        self.btn_stereo.clicked.connect(self.make_stereo)
        for widget in (self.btn_insert, self.btn_mono, self.btn_stereo):
            edit_box.addWidget(widget)
        column.addWidget(edit)

        view = QGroupBox("VIEW")
        view_box = QVBoxLayout(view)
        btn_zin = QPushButton("Zoom In")
        btn_zin.clicked.connect(lambda: self.zoom_by(1 / 1.6))
        btn_zout = QPushButton("Zoom Out")
        btn_zout.clicked.connect(lambda: self.zoom_by(1.6))
        btn_fit = QPushButton("Fit the Whole Sound")
        btn_fit.clicked.connect(self.fit_view)
        self.lbl_gain = QLabel("Wave size: 100%")
        self.slider_gain = QSlider(Qt.Orientation.Horizontal)
        self.slider_gain.setRange(20, 400)
        self.slider_gain.setValue(100)
        self.slider_gain.setToolTip("Make the wave taller or shorter on screen")
        self.slider_gain.valueChanged.connect(self._set_view_gain)
        for widget in (btn_zin, btn_zout, btn_fit, self.lbl_gain, self.slider_gain):
            view_box.addWidget(widget)
        column.addWidget(view)
        column.addStretch(1)
        scroll.setWidget(holder)
        return scroll

    def _build_effect_panel(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFixedWidth(310)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        holder = QWidget()
        column = QVBoxLayout(holder)
        column.setContentsMargins(2, 2, 2, 2)
        column.setSpacing(6)

        level = QGroupBox("LEVEL && FADES")
        level_box = QVBoxLayout(level)
        self.spin_gain = QDoubleSpinBox()
        self.spin_gain.setRange(-36.0, 36.0)
        self.spin_gain.setDecimals(1)
        self.spin_gain.setSuffix(" dB")
        self.spin_gain.setValue(3.0)
        self.spin_gain.setToolTip("Add or take away loudness")
        btn_gain = QPushButton("Apply Gain")
        btn_gain.clicked.connect(self.apply_gain)
        row = QHBoxLayout()
        row.addWidget(self.spin_gain)
        row.addWidget(btn_gain)
        level_box.addLayout(row)
        self.spin_fade = QDoubleSpinBox()
        self.spin_fade.setRange(0.01, 60.0)
        self.spin_fade.setDecimals(2)
        self.spin_fade.setValue(1.0)
        self.spin_fade.setSuffix(" s")
        self.spin_fade.setToolTip("Length of a fade in or a fade out")
        level_box.addWidget(self.spin_fade)
        fade_row = QHBoxLayout()
        self.btn_fade_in = QPushButton("Fade In")
        self.btn_fade_in.clicked.connect(self.fade_in)
        self.btn_fade_out = QPushButton("Fade Out")
        self.btn_fade_out.clicked.connect(self.fade_out)
        fade_row.addWidget(self.btn_fade_in)
        fade_row.addWidget(self.btn_fade_out)
        level_box.addLayout(fade_row)
        column.addWidget(level)

        filters = QGroupBox("FILTERS && TONE")
        filter_box = QVBoxLayout(filters)
        self.spin_low = QDoubleSpinBox()
        self.spin_low.setRange(20.0, 20000.0)
        self.spin_low.setDecimals(0)
        self.spin_low.setSingleStep(100.0)
        self.spin_low.setValue(3000.0)
        self.spin_low.setSuffix(" Hz")
        self.spin_low.setToolTip("Low-pass: keep the low notes, cut the high ones")
        btn_low = QPushButton("Low-pass")
        btn_low.clicked.connect(self.low_pass)
        row = QHBoxLayout()
        row.addWidget(self.spin_low)
        row.addWidget(btn_low)
        filter_box.addLayout(row)
        self.spin_high = QDoubleSpinBox()
        self.spin_high.setRange(20.0, 20000.0)
        self.spin_high.setDecimals(0)
        self.spin_high.setSingleStep(10.0)
        self.spin_high.setValue(80.0)
        self.spin_high.setSuffix(" Hz")
        self.spin_high.setToolTip("High-pass: cut the rumble, keep the rest")
        btn_high = QPushButton("High-pass")
        btn_high.clicked.connect(self.high_pass)
        row = QHBoxLayout()
        row.addWidget(self.spin_high)
        row.addWidget(btn_high)
        filter_box.addLayout(row)
        self.spin_bass = QDoubleSpinBox()
        self.spin_bass.setRange(-24.0, 24.0)
        self.spin_bass.setDecimals(1)
        self.spin_bass.setSuffix(" dB")
        self.spin_bass.setValue(3.0)
        self.spin_bass.setToolTip("Bass amount")
        btn_bass = QPushButton("Bass")
        btn_bass.clicked.connect(self.bass)
        row = QHBoxLayout()
        row.addWidget(self.spin_bass)
        row.addWidget(btn_bass)
        filter_box.addLayout(row)
        self.spin_treble = QDoubleSpinBox()
        self.spin_treble.setRange(-24.0, 24.0)
        self.spin_treble.setDecimals(1)
        self.spin_treble.setSuffix(" dB")
        self.spin_treble.setValue(3.0)
        self.spin_treble.setToolTip("Treble amount")
        btn_treble = QPushButton("Treble")
        btn_treble.clicked.connect(self.treble)
        row = QHBoxLayout()
        row.addWidget(self.spin_treble)
        row.addWidget(btn_treble)
        filter_box.addLayout(row)
        column.addWidget(filters)

        dynamics = QGroupBox("DYNAMICS && SPACE")
        dyn_box = QVBoxLayout(dynamics)
        self.spin_gate = QDoubleSpinBox()
        self.spin_gate.setRange(-80.0, 0.0)
        self.spin_gate.setDecimals(0)
        self.spin_gate.setSuffix(" dB")
        self.spin_gate.setValue(-45.0)
        self.spin_gate.setToolTip("Quiet parts under this level become silent")
        btn_gate = QPushButton("Noise Gate")
        btn_gate.clicked.connect(self.noise_gate)
        row = QHBoxLayout()
        row.addWidget(self.spin_gate)
        row.addWidget(btn_gate)
        dyn_box.addLayout(row)
        self.spin_threshold = QDoubleSpinBox()
        self.spin_threshold.setRange(-60.0, 0.0)
        self.spin_threshold.setDecimals(0)
        self.spin_threshold.setSuffix(" dB")
        self.spin_threshold.setValue(-24.0)
        self.spin_threshold.setToolTip("Compressor: the level where it starts to work")
        self.spin_ratio = QDoubleSpinBox()
        self.spin_ratio.setRange(1.0, 20.0)
        self.spin_ratio.setDecimals(1)
        self.spin_ratio.setValue(4.0)
        self.spin_ratio.setToolTip("Compressor: how hard it holds the loud parts")
        row = QHBoxLayout()
        row.addWidget(self.spin_threshold)
        row.addWidget(self.spin_ratio)
        self.btn_compress = QPushButton("Compress")
        self.btn_compress.clicked.connect(self.compress)
        row.addWidget(self.btn_compress)
        dyn_box.addLayout(row)
        self.spin_delay = QDoubleSpinBox()
        self.spin_delay.setRange(30.0, 2000.0)
        self.spin_delay.setDecimals(0)
        self.spin_delay.setSingleStep(10.0)
        self.spin_delay.setSuffix(" ms")
        self.spin_delay.setValue(320.0)
        self.spin_delay.setToolTip("Echo: the time between the repeats")
        self.spin_feedback = QDoubleSpinBox()
        self.spin_feedback.setRange(0.0, 90.0)
        self.spin_feedback.setDecimals(0)
        self.spin_feedback.setSuffix(" %")
        self.spin_feedback.setValue(35.0)
        self.spin_feedback.setToolTip("Echo: how much of each repeat comes back")
        self.btn_echo = QPushButton("Echo")
        self.btn_echo.clicked.connect(self.echo)
        row = QHBoxLayout()
        row.addWidget(self.spin_delay)
        row.addWidget(self.spin_feedback)
        row.addWidget(self.btn_echo)
        dyn_box.addLayout(row)
        self.spin_reverb = QDoubleSpinBox()
        self.spin_reverb.setRange(0.0, 100.0)
        self.spin_reverb.setDecimals(0)
        self.spin_reverb.setSuffix(" %")
        self.spin_reverb.setValue(25.0)
        self.spin_reverb.setToolTip("Reverb mix")
        self.btn_reverb = QPushButton("Reverb")
        self.btn_reverb.clicked.connect(self.reverb)
        row = QHBoxLayout()
        row.addWidget(self.spin_reverb)
        row.addWidget(self.btn_reverb)
        dyn_box.addLayout(row)
        column.addWidget(dynamics)

        speed = QGroupBox("SPEED")
        speed_box = QVBoxLayout(speed)
        self.spin_speed = QDoubleSpinBox()
        self.spin_speed.setRange(0.25, 4.0)
        self.spin_speed.setDecimals(2)
        self.spin_speed.setSingleStep(0.05)
        self.spin_speed.setValue(1.25)
        self.spin_speed.setSuffix(" x")
        self.spin_speed.setToolTip("Changes the length and the pitch together")
        self.btn_speed = QPushButton("Change Speed")
        self.btn_speed.clicked.connect(self.change_speed)
        row = QHBoxLayout()
        row.addWidget(self.spin_speed)
        row.addWidget(self.btn_speed)
        speed_box.addLayout(row)
        column.addWidget(speed)

        analyzer = QGroupBox("ANALYZER")
        an_box = QVBoxLayout(analyzer)
        self.spectrum = AudioSpectrum()
        an_box.addWidget(self.spectrum)
        self.lbl_levels = QLabel("Peak: —   RMS: —")
        self.lbl_levels.setStyleSheet("color: #a1a1aa;")
        an_box.addWidget(self.lbl_levels)
        column.addWidget(analyzer)

        self.info = {}
        clip = QGroupBox("CLIP INFO")
        clip_box = QFormLayout(clip)
        for key, label in (("file", "File"), ("rate", "Sample rate"),
                           ("channels", "Channels"), ("length", "Length"),
                           ("part", "Selected")):
            value = QLabel("—")
            value.setWordWrap(True)
            value.setStyleSheet("color: #d4d4d8;")
            self.info[key] = value
            clip_box.addRow(label + ":", value)
        column.addWidget(clip)
        column.addStretch(1)
        scroll.setWidget(holder)
        self._needs_audio += [w for w in holder.findChildren(QPushButton)
                              if w not in self._needs_audio]
        return scroll

    # --- small helpers ---------------------------------------------------
    def _frames(self):
        return 0 if self.data is None else int(len(self.data))

    def _say(self, text):
        self.status.setText(text)

    def _notify_name(self):
        if self.app is not None:
            self.app._doc_name = self.name
            try:
                self.app._sync_tab_name()
            except Exception:
                pass

    def mark_dirty(self, dirty):
        self.dirty = bool(dirty)
        if self.app is not None:
            self.app._dirty = self.dirty
            try:
                self.app._update_title()
            except Exception:
                pass

    def _sync_buttons(self):
        ready = self.data is not None and self._frames() > 0
        for widget in getattr(self, "_needs_audio", []):
            widget.setEnabled(ready)
        if hasattr(self, "btn_undo"):
            self.btn_undo.setEnabled(bool(self.undo_stack))
            self.btn_redo.setEnabled(bool(self.redo_stack))

    def clamp_view(self):
        total = self._frames()
        if total <= 0:
            self.view_start, self.view_span = 0, 1
            return
        span = int(max(64, min(int(self.view_span), total)))
        start = int(max(0, min(int(self.view_start), total - span)))
        self.view_start, self.view_span = start, span

    def clamp_sel(self):
        total = self._frames()
        begin = int(max(0, min(total, int(self.sel[0]))))
        end = int(max(0, min(total, int(self.sel[1]))))
        self.sel = (min(begin, end), max(begin, end))
        self.playhead = int(max(0, min(max(0, total - 1), int(self.playhead))))

    def sync_info(self):
        total = self._frames()
        seconds = total / float(self.rate) if self.rate else 0.0
        position = self.playhead / float(self.rate) if self.rate else 0.0
        self.lbl_clock.setText(f"{fmt_clock(position)} / {fmt_clock(seconds)}")
        begin, end = self.sel
        if end > begin:
            part = f"{fmt_clock(begin / self.rate)} to {fmt_clock(end / self.rate)}"
            self.lbl_hint.setText(f"Selected {fmt_clock((end - begin) / self.rate)} "
                                  f"({part}). Effects use the selection.")
        else:
            self.lbl_hint.setText("No selection: effects use the whole sound. "
                                  "Drag on the wave to select part of it.")
        self.info["file"].setText(os.path.basename(self.path) if self.path else "Not saved")
        self.info["rate"].setText(f"{self.rate:,} Hz" if total else "—")
        channels = self.data.shape[1] if self.data is not None else 0
        self.info["channels"].setText("Mono" if channels == 1 else
                                      (f"Stereo ({channels} channels)" if channels else "—"))
        self.info["length"].setText(fmt_clock(seconds) if total else "—")
        self.info["part"].setText(fmt_clock((end - begin) / self.rate) if end > begin else "—")
        self.lbl_gain.setText(f"Wave size: {int(self.view_gain * 100)}%")
        if self.data is not None and total:
            peak = float(np.max(np.abs(self.data)))
            rms = float(np.sqrt(np.mean(np.square(self.data, dtype=np.float32))))
            self.lbl_levels.setText(
                f"Peak: {20 * np.log10(peak + 1e-9):.1f} dB   "
                f"RMS: {20 * np.log10(rms + 1e-9):.1f} dB")
            block = self.data[self.view_start:self.view_start + self.view_span]
            self.spectrum.set_audio(block, self.rate)
        else:
            self.lbl_levels.setText("Peak: —   RMS: —")
            self.spectrum.set_audio(None, self.rate)
        self._sync_buttons()
        if hasattr(self, "wave"):
            self.wave.update()

    def refresh(self, message=None):
        self.clamp_sel()
        self.clamp_view()
        self.sync_info()
        if message:
            self._say(message)

    # --- view ------------------------------------------------------------
    def zoom_by(self, factor):
        self.zoom_at(self.wave.width() / 2.0, factor)

    def zoom_at(self, x, factor):
        if self.data is None:
            return
        total = self._frames()
        width = max(1, self.wave.width())
        sample = self.view_start + max(0.0, min(float(width), float(x))) / width * self.view_span
        span = int(max(64, min(total, self.view_span * factor)))
        self.view_span = span
        self.view_start = int(sample - (x / width) * span)
        self.clamp_view()
        self.sync_info()

    def fit_view(self):
        total = self._frames()
        self.view_start = 0
        self.view_span = max(64, total)
        self.sync_info()

    def _set_view_gain(self, value):
        self.view_gain = max(0.2, value / 100.0)
        self.lbl_gain.setText(f"Wave size: {int(value)}%")
        self.wave.update()

    # --- selection and playhead -----------------------------------------
    def set_playhead(self, sample, select=True):
        sample = int(max(0, min(max(0, self._frames() - 1), int(sample))))
        self.playhead = sample
        if select:
            self.set_selection(sample, sample)
        if self._is_playing() and self._play_origin <= sample < self._play_end:
            self._player.setPosition(int((sample - self._play_origin) /
                                         float(self.rate) * 1000))
        self.sync_info()

    def set_selection(self, begin, end):
        total = self._frames()
        begin = int(max(0, min(total, int(begin))))
        end = int(max(0, min(total, int(end))))
        self.sel = (min(begin, end), max(begin, end))
        self.sync_info()

    def select_all(self):
        if self.data is None:
            return
        self.sel = (0, self._frames())
        self.sync_info()
        self._say("The whole sound is selected.")

    def clear_selection(self):
        self.sel = (0, 0)
        self.sync_info()
        self._say("Selection cleared. Effects now change the whole sound.")

    def select_seconds(self):
        if self.data is None:
            self._say("Open a sound file first.")
            return
        begin = self.playhead
        end = min(self._frames(), begin + int(self.rate * self.spin_seconds.value()))
        self.set_selection(begin, end)
        self._say(f"Selected {fmt_clock((end - begin) / self.rate)} from the playhead.")

    # --- files -----------------------------------------------------------
    def open_file(self, path=None):
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Open a Sound", "",
                                                  AUDIO_OPEN_FILTER)
        if not path:
            return False
        try:
            data, rate = read_audio_file(path)
        except Exception as exc:
            QMessageBox.critical(self, "Open Sound",
                                 f"Could not read this sound file:\n{exc}")
            return False
        self.load_data(data, rate, path, os.path.basename(path))
        return True

    def load_data(self, data, rate, path=None, name=None):
        self.stop()
        self.data = np.ascontiguousarray(data, dtype=np.float32)
        self.rate = max(1, int(rate))
        self.path = path
        self.name = name or (os.path.basename(path) if path else "Audio")
        self.sel = (0, 0)
        self.playhead = 0
        self.undo_stack = []
        self.redo_stack = []
        self.view_start = 0
        self.view_span = max(64, min(self._frames(), self.rate * 10))
        self.mark_dirty(False)
        self._notify_name()
        self.refresh(f"Opened {os.path.basename(path) if path else self.name}: "
                     f"{fmt_clock(self._frames() / self.rate)} at {self.rate:,} Hz.")

    def clear_all(self):
        self.stop()
        self.data = None
        self.path = None
        self.name = "Audio"
        self.sel = (0, 0)
        self.playhead = 0
        self.view_start = 0
        self.view_span = self.rate * 5
        self.undo_stack = []
        self.redo_stack = []
        self.mark_dirty(False)
        self.status.setText("Open a sound file to start.")
        self.sync_info()

    def _suggest_name(self):
        root = os.path.splitext(self.name or "Audio")[0] or "Audio"
        return root + "_edited.wav"

    def _ask_save_path(self, title):
        filters = ";;".join(f"{label} (*{ext})" for label, ext in AUDIO_SAVE_TYPES)
        path, chosen = QFileDialog.getSaveFileName(self, title, self._suggest_name(), filters)
        if not path:
            return None
        ext = next((value for label, value in AUDIO_SAVE_TYPES if label == chosen),
                   AUDIO_SAVE_TYPES[0][1])
        known = [value for _label, value in AUDIO_SAVE_TYPES]
        if os.path.splitext(path)[1].lower() not in known:
            path = os.path.splitext(path)[0] + ext
        return path

    def _write_to(self, path, data, label):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            export_audio_file(path, data, self.rate)
        except Exception as exc:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, "Save Sound", f"Could not write the file:\n{exc}")
            return False
        QApplication.restoreOverrideCursor()
        self._say(f"Wrote {os.path.basename(path)} — {label}.")
        return True

    def save_as(self):
        if self.data is None:
            self._say("Open a sound file first.")
            return
        path = self._ask_save_path("Save the Sound")
        if not path or not self._write_to(path, self.data, fmt_clock(self._frames() / self.rate)):
            return
        self.path = path
        self.name = os.path.basename(path)
        self.mark_dirty(False)
        self._notify_name()
        self.sync_info()

    def export_selection(self):
        if self.data is None:
            self._say("Open a sound file first.")
            return
        begin, end = self._target()
        if end <= begin:
            self._say("There is no sound to write.")
            return
        path = self._ask_save_path("Export the Selection")
        if not path:
            return
        self._write_to(path, self.data[begin:end],
                       fmt_clock((end - begin) / self.rate))

    # --- playback --------------------------------------------------------
    def _ensure_player(self):
        if self._player is not None:
            return self._player
        try:
            from PyQt6.QtMultimedia import QMediaPlayer, QAudioOutput
            player = QMediaPlayer(self)
            output = QAudioOutput(self)
            player.setAudioOutput(output)
            player.positionChanged.connect(self._on_position)
            player.mediaStatusChanged.connect(self._on_media_status)
            self._player, self._out = player, output
        except Exception:
            self._player = False
        return self._player

    def _is_playing(self):
        player = self._player
        if not player or player is False:
            return self._timer.isActive()
        try:
            from PyQt6.QtMultimedia import QMediaPlayer
            return player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        except Exception:
            return False

    def _play_range(self):
        begin, end = self._target()
        if self.loop and self.sel[1] > self.sel[0]:
            begin, end = self.sel
        return int(begin), int(end)

    def _write_play_file(self, begin, end):
        if self._temp_dir is None:
            self._temp_dir = tempfile.mkdtemp(prefix="omnipixel_play_")
        path = os.path.join(self._temp_dir, "play.wav")
        write_wav(path, self.data[begin:end], self.rate)
        return path

    def toggle_play(self):
        if self._is_playing():
            self.pause()
        else:
            self.play()

    def play(self):
        if self.data is None or self._frames() == 0:
            self._say("Open a sound file first.")
            return
        begin, end = self._play_range()
        if end - begin < 1:
            return
        self._play_origin, self._play_end = begin, end
        if self.playhead < begin or self.playhead >= end:
            self.playhead = begin
        player = self._ensure_player()
        if player is False or player is None:
            self._timer.start()
            self.btn_play.setText("Pause")
            self._say("Playing without sound: the sound player is not ready.")
            return
        try:
            player.stop()
            path = self._write_play_file(begin, end)
            player.setSource(QUrl.fromLocalFile(path))
            player.setPlaybackRate(float(self.combo_rate.currentData() or 1.0))
            self._pending_seek = int((self.playhead - begin) / float(self.rate) * 1000)
            player.setPosition(self._pending_seek)
            self._out.setVolume(max(0.0, min(1.0, self.volume / 100.0)))
            player.play()
            self._timer.start()
            self.btn_play.setText("Pause")
            self._say(f"Playing {fmt_clock((end - begin) / self.rate)} of sound.")
        except Exception as exc:
            self._say(f"The sound player did not start: {exc}")

    def pause(self):
        self._timer.stop()
        if self._player and self._player is not False:
            self._player.pause()
        self.btn_play.setText("Play")
        self._say("Paused. Press Play or Space to go on.")

    def stop(self):
        self._timer.stop()
        if self._player and self._player is not False:
            try:
                self._player.stop()
            except Exception:
                pass
        self.btn_play.setText("Play")
        if self.data is not None:
            self.sync_info()

    def _tick(self):
        player = self._player
        if not player or player is False:
            step = int(self.rate * 0.04 * float(self.combo_rate.currentData() or 1.0))
            self.playhead += max(1, step)
            if self.playhead >= self._play_end:
                if self.loop and self._play_end > self._play_origin:
                    self.playhead = self._play_origin
                else:
                    self.playhead = max(0, self._play_end - 1)
                    self.stop()
            self.sync_info()
            return
        if not self._is_playing():
            self._timer.stop()
            self.btn_play.setText("Play")

    def _on_position(self, milliseconds):
        if not self._play_end:
            return
        self._looping = True
        try:
            frame = self._play_origin + int(milliseconds / 1000.0 * self.rate)
            if self.loop and frame >= self._play_end - 1:
                self._player.setPosition(0)
                frame = self._play_origin
            self.playhead = int(max(0, min(self._frames() - 1, frame)))
            self.sync_info()
        finally:
            self._looping = False

    def _on_media_status(self, status):
        try:
            from PyQt6.QtMultimedia import QMediaPlayer
            if status == QMediaPlayer.MediaStatus.LoadedMedia and self._pending_seek is not None:
                self._player.setPosition(int(self._pending_seek))
                self._player.setPlaybackRate(float(self.combo_rate.currentData() or 1.0))
                self._pending_seek = None
            if status == QMediaPlayer.MediaStatus.EndOfMedia:
                if self.loop:
                    self._player.setPosition(0)
                    self._player.play()
                else:
                    self.stop()
        except Exception:
            pass

    def _set_loop(self, checked):
        self.loop = bool(checked)

    def _set_volume(self, value):
        self.volume = int(value)
        if self._out is not None:
            self._out.setVolume(max(0.0, min(1.0, self.volume / 100.0)))

    def _set_playback_rate(self, _index):
        if self._player and self._player is not False:
            try:
                self._player.setPlaybackRate(float(self.combo_rate.currentData() or 1.0))
            except Exception:
                pass

    # --- editing ---------------------------------------------------------
    def handle_key(self, event):
        key = event.key()
        control = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if self.data is None:
            return False
        if key == Qt.Key.Key_Space:
            self.toggle_play()
        elif key == Qt.Key.Key_Delete:
            self.delete_selection()
        elif key == Qt.Key.Key_Home:
            self.set_playhead(0)
        elif key == Qt.Key.Key_End:
            self.set_playhead(self._frames() - 1)
        elif key == Qt.Key.Key_Left:
            self.set_playhead(self.playhead - int(self.rate * (0.001 if shift else 0.1)))
        elif key == Qt.Key.Key_Right:
            self.set_playhead(self.playhead + int(self.rate * (0.001 if shift else 0.1)))
        elif control and key == Qt.Key.Key_A:
            self.select_all()
        elif control and key == Qt.Key.Key_C:
            self.copy()
        elif control and key == Qt.Key.Key_X:
            self.cut()
        elif control and key == Qt.Key.Key_V:
            self.paste()
        elif control and key == Qt.Key.Key_Z:
            self.undo() if not shift else self.redo()
        elif control and key == Qt.Key.Key_Y:
            self.redo()
        else:
            return False
        return True

    def keyPressEvent(self, event):
        if not self.handle_key(event):
            super().keyPressEvent(event)

    def _target(self):
        total = self._frames()
        begin, end = self.sel
        if end > begin:
            return int(begin), int(end)
        return 0, total

    def _begin_change(self):
        self.undo_stack.append((self.data, self.sel))
        if len(self.undo_stack) > 60:
            self.undo_stack.pop(0)
        self.redo_stack.clear()

    def _commit(self, data, message):
        self.data = np.ascontiguousarray(np.clip(data, -1.0, 1.0), dtype=np.float32)
        self.clamp_sel()
        self.clamp_view()
        self.mark_dirty(True)
        self.refresh(message)
        self._sync_buttons()

    def _effect(self, func, message):
        if self.data is None:
            self._say("Open a sound file first.")
            return
        begin, end = self._target()
        if end - begin < 1:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            part = func(self.data[begin:end].copy())
        except Exception as exc:
            QApplication.restoreOverrideCursor()
            self._say(f"The sound change did not run: {exc}")
            return
        QApplication.restoreOverrideCursor()
        self._begin_change()
        merged = np.concatenate([self.data[:begin], part.astype(np.float32),
                                 self.data[end:]], axis=0)
        self._commit(merged, message)

    def undo(self):
        if not self.undo_stack:
            self._say("Nothing to undo in this sound.")
            return
        self.redo_stack.append((self.data, self.sel))
        self.data, self.sel = self.undo_stack.pop()
        self.clamp_sel()
        self.mark_dirty(True)
        self.refresh("Undo.")
        self._sync_buttons()

    def redo(self):
        if not self.redo_stack:
            self._say("Nothing to redo in this sound.")
            return
        self.undo_stack.append((self.data, self.sel))
        self.data, self.sel = self.redo_stack.pop()
        self.clamp_sel()
        self.mark_dirty(True)
        self.refresh("Redo.")
        self._sync_buttons()

    def copy(self):
        if self.data is None:
            return
        begin, end = self._target()
        _AUDIO_CLIP["data"] = self.data[begin:end].copy()
        _AUDIO_CLIP["rate"] = self.rate
        length = (end - begin) / self.rate
        self._say(f"Copied {fmt_clock(length)} of sound." if end > begin else
                  "Copied the whole sound.")

    def cut(self):
        if self.data is None or self.sel[1] <= self.sel[0]:
            self._say("Select part of the sound before you cut.")
            return
        self.copy()
        self.delete_selection()

    def paste(self):
        clip = _AUDIO_CLIP.get("data")
        if clip is None or self.data is None:
            self._say("Copy part of a sound before you paste.")
            return
        if _AUDIO_CLIP.get("rate") != self.rate:
            self._say("That copy has a different sample rate, so it cannot be pasted here.")
            return
        begin, end = self._target()
        self._begin_change()
        merged = np.concatenate([self.data[:begin], clip, self.data[end:]], axis=0)
        self.sel = (begin, begin + len(clip))
        self._commit(merged, f"Pasted {fmt_clock(len(clip) / self.rate)} of sound.")

    def delete_selection(self):
        if self.data is None:
            return
        begin, end = self._target()
        if end <= begin or end - begin >= self._frames():
            self._say("Select part of the sound to delete.")
            return
        self._begin_change()
        merged = np.concatenate([self.data[:begin], self.data[end:]], axis=0)
        self.sel = (begin, begin)
        self.playhead = min(self.playhead, max(0, len(merged) - 1))
        self._commit(merged, f"Deleted {fmt_clock((end - begin) / self.rate)} of sound.")

    def trim_to_selection(self):
        if self.data is None or self.sel[1] <= self.sel[0]:
            self._say("Select the part you want to keep.")
            return
        begin, end = self.sel
        self._begin_change()
        self.sel = (0, end - begin)
        self.playhead = 0
        self._commit(self.data[begin:end], "Kept only the selected part.")

    def silence(self):
        begin, end = self._target()
        self._effect(lambda part: np.zeros_like(part),
                     f"Silenced {fmt_clock((end - begin) / self.rate)} of sound.")

    def normalize(self):
        self._effect(audio_normalize, "Normalized the sound.")

    def reverse(self):
        self._effect(lambda part: part[::-1].copy(), "Reversed the sound.")

    def invert(self):
        self._effect(lambda part: -part, "Inverted the phase.")

    def insert_silence(self):
        if self.data is None:
            self._say("Open a sound file first.")
            return
        gap = np.zeros((max(1, int(self.rate)), self.data.shape[1]), dtype=np.float32)
        at = int(self.playhead)
        self._begin_change()
        merged = np.concatenate([self.data[:at], gap, self.data[at:]], axis=0)
        self.sel = (at, at + len(gap))
        self.playhead = at + len(gap)
        self._commit(merged, "Put 1 second of silence at the playhead.")

    def downmix_mono(self):
        self._effect(lambda part: part.mean(axis=1, keepdims=True).astype(np.float32),
                     "Downmixed the sound to one channel.")

    def make_stereo(self):
        def widen(part):
            if part.shape[1] >= 2:
                return part
            return np.repeat(part, 2, axis=1)
        self._effect(widen, "Copied the sound to two channels.")

    def apply_gain(self):
        self._effect(lambda part: audio_gain(part, self.spin_gain.value()),
                     f"Applied {self.spin_gain.value():+.1f} dB of gain.")

    def fade_in(self):
        seconds = self.spin_fade.value()
        self._effect(lambda part: audio_fade(part, self.rate, seconds, True),
                     f"Faded in over {seconds:.2f} s.")

    def fade_out(self):
        seconds = self.spin_fade.value()
        self._effect(lambda part: audio_fade(part, self.rate, seconds, False),
                     f"Faded out over {seconds:.2f} s.")

    def low_pass(self):
        cutoff = self.spin_low.value()
        self._effect(lambda part: audio_shape_fft(part, self.rate, _lowpass_curve(cutoff)),
                     f"Kept the notes under {cutoff:.0f} Hz.")

    def high_pass(self):
        cutoff = self.spin_high.value()
        self._effect(lambda part: audio_shape_fft(part, self.rate, _highpass_curve(cutoff)),
                     f"Kept the notes over {cutoff:.0f} Hz.")

    def bass(self):
        amount = self.spin_bass.value()
        self._effect(lambda part: audio_shape_fft(part, self.rate,
                                                  _shelf_curve(180.0, amount, high=False)),
                     f"Changed the bass by {amount:+.1f} dB.")

    def treble(self):
        amount = self.spin_treble.value()
        self._effect(lambda part: audio_shape_fft(part, self.rate,
                                                  _shelf_curve(3200.0, amount, high=True)),
                     f"Changed the treble by {amount:+.1f} dB.")

    def noise_gate(self):
        level = self.spin_gate.value()
        self._effect(lambda part: audio_noise_gate(part, self.rate, level),
                     f"Gated the sound under {level:.0f} dB.")

    def compress(self):
        level = self.spin_threshold.value()
        ratio = self.spin_ratio.value()
        self._effect(lambda part: audio_compress(part, self.rate, level, ratio),
                     f"Compressed above {level:.0f} dB at {ratio:.1f}:1.")

    def echo(self):
        delay = self.spin_delay.value() / 1000.0
        feedback = self.spin_feedback.value() / 100.0
        self._effect(lambda part: audio_echo(part, self.rate, delay, feedback, 0.6),
                     f"Added an echo every {self.spin_delay.value():.0f} ms.")

    def reverb(self):
        mix = self.spin_reverb.value() / 100.0
        self._effect(lambda part: audio_reverb(part, self.rate, mix),
                     f"Added reverb at {self.spin_reverb.value():.0f} %.")

    def change_speed(self):
        factor = self.spin_speed.value()
        self._effect(lambda part: audio_change_speed(part, factor),
                     f"Changed the speed to {factor:.2f}x.")

    # --- tab support -----------------------------------------------------
    def snapshot(self):
        return {"data": self.data, "rate": self.rate, "path": self.path,
                "name": self.name, "sel": tuple(self.sel),
                "playhead": self.playhead, "view_start": self.view_start,
                "view_span": self.view_span, "undo": list(self.undo_stack),
                "redo": list(self.redo_stack), "dirty": self.dirty,
                "loop": self.loop, "view_gain": self.view_gain}

    def restore(self, state):
        self.stop()
        if not state:
            self.clear_all()
            return
        self.stop()
        self.data = state.get("data")
        self.rate = int(state.get("rate") or 44100)
        self.path = state.get("path")
        self.name = state.get("name") or "Audio"
        self.sel = tuple(state.get("sel") or (0, 0))
        self.playhead = int(state.get("playhead") or 0)
        self.view_start = int(state.get("view_start") or 0)
        self.view_span = int(state.get("view_span") or self.rate * 5)
        self.undo_stack = list(state.get("undo") or [])
        self.redo_stack = list(state.get("redo") or [])
        self.loop = bool(state.get("loop"))
        self.view_gain = float(state.get("view_gain") or 1.0)
        self.chk_loop.blockSignals(True)
        self.chk_loop.setChecked(self.loop)
        self.chk_loop.blockSignals(False)
        self.slider_gain.blockSignals(True)
        self.slider_gain.setValue(int(self.view_gain * 100))
        self.slider_gain.blockSignals(False)
        self.dirty = bool(state.get("dirty"))
        self.refresh()


class OmniPixelApp(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("OmniPixel Studio — Photoshop-Class Image Editor")
        self.resize(1560, 940)
        self._fit_to_screen()
        self.engine = PhotoshopEngine()
        self.sliders = {}
        self.slider_labels = {}
        self.checkboxes = {}
        self.history = []
        self.redo_stack = []
        self.selection_outline = []
        self.clip_layer = None
        self.clip_patch = None
        self._move_layer_start = None
        self.png_filter = "PNG (*.png)"
        self.brush_presets = [list(p) for p in BRUSH_PRESETS]
        self.pen_mode = "Path"
        self.recent_path = os.path.join(os.path.expanduser("~"), ".omnipixel_recent.json")
        self.recent_files = self._load_recent()
        self._preview_thread = None
        self._preview_composite = None
        self._preview_fingerprint = None
        self._preview_job_scale = 0.0
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.timeout.connect(self._run_preview_job)
        self._pending_preview = None
        self._preview_cache = None
        self.recorded_steps = []
        self.recording = False
        self.recent_colors = []
        self.docs = []
        self.current_doc = 0
        self._syncing_tabs = False
        self._autosaved_version = -1
        self._doc_name = "Untitled"
        self.autosave_path = os.path.join(os.path.expanduser("~"), ".omnipixel_autosave.omp")
        self.autosave_meta_path = self.autosave_path + ".json"
        self._dirty = False
        self.tools_path = os.path.join(os.path.expanduser("~"), ".omnipixel_tools.json")
        self.tool_order = [t[2] for t in DEFAULT_TOOLS]
        self.tool_hidden = set()
        self.tool_cols = 1
        self.tool_place = "left"
        self.auto_update = True
        self._tool_last_width = -1
        self._load_tool_layout()
        self.video = None
        self.anim = None
        self._thumb_cache = {}
        self._thumb_source = None
        self._thumb_count = -1
        self.anim_export_type = "gif"
        self.frame_mode = None
        self.video_index = 0
        self.frame_items = []
        self.strip_move_mode = False
        self.strip_sel = set()
        self.strip_drag = False
        self._strip_slot = -1
        self._strip_press_global = None
        self._strip_anchor = None
        self._strip_from_selected = False
        self._shake_phase = 0
        self.drag_ghost = None
        self._drop_slot = -1
        self.hold_timer = QTimer(self)
        self.hold_timer.setSingleShot(True)
        self.hold_timer.setInterval(400)
        self.hold_timer.timeout.connect(self._strip_enter_move)
        self.shake_timer = QTimer(self)
        self.shake_timer.setInterval(90)
        self.shake_timer.timeout.connect(self._shake_tick)
        self.play_timer = QTimer(self)
        self.play_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.play_timer.timeout.connect(self._play_next)
        self._video_slider_guard = False
        self._video_frame_version = -1

        self._setup_ui()
        self._setup_menu()
        self._apply_dark_theme()
        self._update_tool_options(getattr(self.canvas, "active_tool", "brush"))
        self._make_new_document(1280, 800)
        self.docs = [self._capture_doc()]
        self.current_doc = 0
        self.tab_bar.blockSignals(True)
        self.tab_bar.addTab(self.docs[0].title())
        self.tab_bar.blockSignals(False)
        self.tab_name_timer = QTimer(self)
        self.tab_name_timer.setInterval(400)
        self.tab_name_timer.timeout.connect(self._sync_tab_name)
        self.tab_name_timer.start()
        self.update_swatches()
        self.autosave_timer = QTimer(self)
        self.autosave_timer.setInterval(120000)
        self.autosave_timer.timeout.connect(self._autosave)
        self.autosave_timer.start()
        QTimer.singleShot(900, self._check_recovery)

    # ---------- UI ----------
    def _apply_dark_theme(self):
        self.setStyleSheet("""
            QMainWindow, QWidget { background-color: #18181b; color: #f4f4f5;
                font-family: 'Segoe UI', sans-serif; }
            QMenuBar { background-color: #18181b; }
            QMenuBar::item:selected { background-color: #27272a; }
            QMenu { background-color: #1f1f23; border: 1px solid #3f3f46; }
            QMenu::item:selected { background-color: #2563eb; }
            QPushButton { background-color: #27272a; border: 1px solid #3f3f46;
                padding: 6px 10px; border-radius: 5px; font-weight: bold; }
            QPushButton:hover { background-color: #3f3f46; }
            QPushButton:checked { background-color: #2563eb; border-color: #3b82f6; color: white; }
            QPushButton#primary { background-color: #2563eb; border: none; color: white; }
            QPushButton#primary:hover { background-color: #1d4ed8; }
            QGroupBox { border: 1px solid #27272a; border-radius: 6px; margin-top: 10px;
                padding-top: 8px; font-weight: bold; color: #a1a1aa; }
            QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; }
            QComboBox, QListWidget, QLineEdit, QSpinBox, QDoubleSpinBox {
                background-color: #27272a; border: 1px solid #3f3f46; border-radius: 4px;
                padding: 4px; }
            QTabWidget::pane { border: 1px solid #27272a; }
            QTabBar::tab { background: #27272a; padding: 6px 10px; }
            QTabBar::tab:selected { background: #2563eb; }
            QScrollArea { border: none; }
        """)

    def _setup_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root_layout = QHBoxLayout(central)
        root_layout.setContentsMargins(4, 4, 4, 4)

        # LEFT TOOL DOCK
        tool_dock = QWidget()
        self.tool_dock = tool_dock
        tool_dock.setMinimumWidth(150)
        tool_layout = QVBoxLayout(tool_dock)
        tool_layout.setContentsMargins(2, 2, 2, 2)
        tool_layout.setSpacing(3)

        lbl_tools = QLabel("TOOLS")
        lbl_tools.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl_tools.setStyleSheet("color: #a1a1aa; font-weight: bold;")
        tool_layout.addWidget(lbl_tools)

        self.tool_group = QButtonGroup(self)
        self.tool_group.setExclusive(True)
        self.tool_buttons = {}
        self.tool_buttons_box = QWidget()
        self.tool_buttons_layout = QGridLayout(self.tool_buttons_box)
        self.tool_buttons_layout.setContentsMargins(0, 0, 0, 0)
        self.tool_buttons_layout.setSpacing(3)
        for name, shortcut, key in DEFAULT_TOOLS:
            btn = QPushButton(name)
            btn.setIcon(make_tool_icon(key))
            btn.setIconSize(QSize(16, 16))
            btn.setCheckable(True)
            btn.setMinimumHeight(28)
            btn.setToolTip(f"{name} ({shortcut})" if shortcut else name)
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            btn.setStyleSheet("font-size: 11px; padding: 3px 4px; text-align: left;")
            if key == "brush":
                btn.setChecked(True)
            btn.clicked.connect(lambda checked, k=key: self._select_tool(k))
            self.tool_group.addButton(btn)
            self.tool_buttons[key] = btn
        tool_layout.addWidget(self.tool_buttons_box)
        self._apply_tool_layout()

        # Colors
        color_row = QHBoxLayout()
        self.btn_fg = QPushButton()
        self.btn_fg.setFixedSize(38, 28)
        self.btn_fg.clicked.connect(self._pick_foreground)
        self.btn_bg = QPushButton()
        self.btn_bg.setFixedSize(38, 28)
        self.btn_bg.clicked.connect(self._pick_background)
        btn_swap = QPushButton("⇄")
        btn_swap.setFixedSize(34, 28)
        btn_swap.clicked.connect(self._swap_colors)
        color_row.addWidget(self.btn_fg)
        color_row.addWidget(self.btn_bg)
        color_row.addWidget(btn_swap)
        tool_layout.addLayout(color_row)

        swatch_row = QHBoxLayout()
        swatch_row.setSpacing(2)
        for rgb in ((0, 0, 0), (255, 255, 255), (229, 57, 53), (251, 140, 0),
                    (253, 216, 53), (67, 160, 71), (30, 136, 229), (57, 73, 171),
                    (142, 36, 170), (216, 27, 96)):
            b = QPushButton()
            b.setFixedSize(16, 16)
            b.setStyleSheet(
                f"background-color: rgb({rgb[0]}, {rgb[1]}, {rgb[2]});"
                " border: 1px solid #3f3f46; border-radius: 3px;")
            b.setToolTip("%02X%02X%02X" % rgb)
            b.clicked.connect(lambda checked=False, c=rgb: self._use_swatch(c))
            swatch_row.addWidget(b)
        tool_layout.addLayout(swatch_row)

        self.recent_row = QHBoxLayout()
        self.recent_row.setSpacing(2)
        self.recent_buttons = []
        for _i in range(10):
            b = QPushButton()
            b.setFixedSize(16, 16)
            b.setStyleSheet("background-color: #27272a; border: 1px dashed #3f3f46;"
                            " border-radius: 3px;")
            b.setEnabled(False)
            b.clicked.connect(lambda checked=False, w=b: self._use_recent(w))
            self.recent_row.addWidget(b)
            self.recent_buttons.append(b)
        tool_layout.addLayout(self.recent_row)

        self.lbl_brush_size = QLabel("Size: 25px")
        self.slider_brush = QSlider(Qt.Orientation.Horizontal)
        self.slider_brush.setRange(1, 400)
        self.slider_brush.setValue(25)
        self.slider_brush.valueChanged.connect(self.set_brush_size)
        tool_layout.addWidget(self.lbl_brush_size)
        tool_layout.addWidget(self.slider_brush)

        self.lbl_hardness = QLabel("Hardness: 80%")
        self.slider_hardness = QSlider(Qt.Orientation.Horizontal)
        self.slider_hardness.setRange(0, 100)
        self.slider_hardness.setValue(80)
        self.slider_hardness.valueChanged.connect(self._change_hardness)
        tool_layout.addWidget(self.lbl_hardness)
        tool_layout.addWidget(self.slider_hardness)

        self.lbl_flow = QLabel("Opacity: 100%")
        self.slider_flow = QSlider(Qt.Orientation.Horizontal)
        self.slider_flow.setRange(1, 100)
        self.slider_flow.setValue(100)
        self.slider_flow.valueChanged.connect(self._change_flow)
        tool_layout.addWidget(self.lbl_flow)
        tool_layout.addWidget(self.slider_flow)

        brush_group = QGroupBox("BRUSH PRESET")
        brush_layout = QVBoxLayout(brush_group)
        self.combo_preset = QComboBox()
        self.combo_preset.setMinimumWidth(130)
        self.combo_preset.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.combo_preset.setMinimumContentsLength(10)
        for preset in self.brush_presets:
            self.combo_preset.addItem(preset[0])
        self.combo_preset.currentIndexChanged.connect(self.apply_brush_preset)
        brush_layout.addWidget(self.combo_preset)

        brush_layout.addWidget(QLabel("Mode:"))
        self.combo_brush_mode = QComboBox()
        self.combo_brush_mode.addItems(BRUSH_MODES)
        self.combo_brush_mode.setCurrentText("Normal")
        self.combo_brush_mode.setMinimumWidth(112)
        self.combo_brush_mode.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.combo_brush_mode.setMinimumContentsLength(8)
        self.combo_brush_mode.currentTextChanged.connect(self._change_brush_mode)
        brush_layout.addWidget(self.combo_brush_mode)

        self.lbl_spacing = QLabel("Spacing: 10%")
        self.slider_spacing = QSlider(Qt.Orientation.Horizontal)
        self.slider_spacing.setRange(1, 200)
        self.slider_spacing.setValue(10)
        self.slider_spacing.valueChanged.connect(self._change_spacing)
        brush_layout.addWidget(self.lbl_spacing)
        brush_layout.addWidget(self.slider_spacing)

        self.lbl_scatter = QLabel("Scatter: 0%")
        self.slider_scatter = QSlider(Qt.Orientation.Horizontal)
        self.slider_scatter.setRange(0, 100)
        self.slider_scatter.setValue(0)
        self.slider_scatter.valueChanged.connect(self._change_scatter)
        brush_layout.addWidget(self.lbl_scatter)
        brush_layout.addWidget(self.slider_scatter)

        self.lbl_roundness = QLabel("Roundness: 100%")
        self.slider_roundness = QSlider(Qt.Orientation.Horizontal)
        self.slider_roundness.setRange(10, 100)
        self.slider_roundness.setValue(100)
        self.slider_roundness.valueChanged.connect(self._change_roundness)
        brush_layout.addWidget(self.lbl_roundness)
        brush_layout.addWidget(self.slider_roundness)

        self.lbl_angle = QLabel("Angle: 0 deg")
        self.slider_angle = QSlider(Qt.Orientation.Horizontal)
        self.slider_angle.setRange(0, 180)
        self.slider_angle.setValue(0)
        self.slider_angle.valueChanged.connect(self._change_angle)
        brush_layout.addWidget(self.lbl_angle)
        brush_layout.addWidget(self.slider_angle)

        self.lbl_taper = QLabel("Taper: 0%")
        self.slider_taper = QSlider(Qt.Orientation.Horizontal)
        self.slider_taper.setRange(0, 100)
        self.slider_taper.setValue(0)
        self.slider_taper.valueChanged.connect(self._change_taper)
        brush_layout.addWidget(self.lbl_taper)
        brush_layout.addWidget(self.slider_taper)

        self.chk_pressure = QCheckBox("Use pen pressure")
        self.chk_pressure.toggled.connect(self._toggle_pressure)
        brush_layout.addWidget(self.chk_pressure)

        self.chk_dual = QCheckBox("Dual tip")
        self.chk_dual.toggled.connect(self._toggle_dual)
        brush_layout.addWidget(self.chk_dual)

        self.lbl_dual_size = QLabel("Dual size: 50%")
        self.slider_dual_size = QSlider(Qt.Orientation.Horizontal)
        self.slider_dual_size.setRange(5, 100)
        self.slider_dual_size.setValue(50)
        self.slider_dual_size.valueChanged.connect(self._change_dual_size)
        brush_layout.addWidget(self.lbl_dual_size)
        brush_layout.addWidget(self.slider_dual_size)

        self.lbl_dual_opacity = QLabel("Dual opacity: 60%")
        self.slider_dual_opacity = QSlider(Qt.Orientation.Horizontal)
        self.slider_dual_opacity.setRange(5, 100)
        self.slider_dual_opacity.setValue(60)
        self.slider_dual_opacity.valueChanged.connect(self._change_dual_opacity)
        brush_layout.addWidget(self.lbl_dual_opacity)
        brush_layout.addWidget(self.slider_dual_opacity)

        self.lbl_stab = QLabel("Stabilizer: 0%")
        self.slider_stab = QSlider(Qt.Orientation.Horizontal)
        self.slider_stab.setRange(0, 95)
        self.slider_stab.setValue(0)
        self.slider_stab.valueChanged.connect(self._change_stab)
        brush_layout.addWidget(self.lbl_stab)
        brush_layout.addWidget(self.slider_stab)

        self.lbl_pcurve = QLabel("Pressure curve: 1.0")
        self.slider_pcurve = QSlider(Qt.Orientation.Horizontal)
        self.slider_pcurve.setRange(30, 300)
        self.slider_pcurve.setValue(100)
        self.slider_pcurve.valueChanged.connect(self._change_pcurve)
        brush_layout.addWidget(self.lbl_pcurve)
        brush_layout.addWidget(self.slider_pcurve)

        btn_save_preset = QPushButton("Save Preset...")
        btn_save_preset.clicked.connect(self.save_brush_preset)
        brush_layout.addWidget(btn_save_preset)
        tool_layout.addWidget(brush_group)

        pen_group = QGroupBox("PEN && PATHS")
        pen_layout = QVBoxLayout(pen_group)
        pen_layout.addWidget(QLabel("Mode:"))
        self.combo_pen_mode = QComboBox()
        self.combo_pen_mode.addItems(["Path", "Shape", "Selection"])
        self.combo_pen_mode.setMinimumWidth(112)
        self.combo_pen_mode.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.combo_pen_mode.setMinimumContentsLength(8)
        self.combo_pen_mode.currentTextChanged.connect(self._change_pen_mode)
        pen_layout.addWidget(self.combo_pen_mode)
        self.btn_pen_color = QPushButton("Pen Color...")
        self.btn_pen_color.setToolTip(
            "Choose the color for the pen fill and stroke.")
        self.btn_pen_color.clicked.connect(self._pick_pen_color)
        pen_layout.addWidget(self.btn_pen_color)
        btn_pen_new = QPushButton("New Path")
        btn_pen_new.setToolTip("Finish this line and start another one.")
        btn_pen_new.clicked.connect(self.path_new)
        pen_layout.addWidget(btn_pen_new)
        btn_path_sel = QPushButton("Make Selection")
        btn_path_sel.clicked.connect(self.path_make_selection)
        btn_path_fill = QPushButton("Fill Path")
        btn_path_fill.clicked.connect(self.path_fill)
        btn_path_stroke = QPushButton("Stroke Path")
        btn_path_stroke.clicked.connect(self.path_stroke)
        btn_path_del = QPushButton("Delete Path")
        btn_path_del.clicked.connect(self.path_delete)
        btn_path_del_all = QPushButton("Delete All Paths")
        btn_path_del_all.clicked.connect(self.path_delete_all)
        for b in (btn_path_sel, btn_path_fill, btn_path_stroke, btn_path_del,
                  btn_path_del_all):
            pen_layout.addWidget(b)
        btn_pen_del_point = QPushButton("Delete Point")
        btn_pen_del_point.setToolTip("Remove the selected pen point (Delete key)")
        btn_pen_del_point.clicked.connect(self.pen_delete_point)
        pen_layout.addWidget(btn_pen_del_point)
        lbl_pen_hint = QLabel("Each line is a separate path. Press New Path or "
                              "Enter to start another. Click a line to select it.")
        lbl_pen_hint.setStyleSheet("color: #71717a; font-size: 10px;")
        lbl_pen_hint.setWordWrap(True)
        pen_layout.addWidget(lbl_pen_hint)
        tool_layout.addWidget(pen_group)

        # Options that belong to one kind of tool. They hide for other tools.
        self.brush_option_widgets = [
            self.lbl_brush_size, self.slider_brush, self.lbl_hardness,
            self.slider_hardness, self.lbl_flow, self.slider_flow, brush_group]
        self.pen_option_widgets = [pen_group]

        self.combo_crop_ratio = QComboBox()
        self.combo_crop_ratio.addItems(["Crop: Free", "Crop: 1:1", "Crop: 4:3",
                                        "Crop: 3:2", "Crop: 16:9", "Crop: 5:4"])
        self.combo_crop_ratio.currentTextChanged.connect(self._change_crop_ratio)
        tool_layout.addWidget(self.combo_crop_ratio)

        btn_apply_crop = QPushButton("Apply Crop")
        btn_apply_crop.clicked.connect(self._apply_crop)
        tool_layout.addWidget(btn_apply_crop)
        self.crop_option_widgets = [self.combo_crop_ratio, btn_apply_crop]

        btn_clear_sel = QPushButton("Deselect")
        btn_clear_sel.clicked.connect(self._deselect)
        tool_layout.addWidget(btn_clear_sel)

        btn_magic_bg = QPushButton("Magic Cutout")
        btn_magic_bg.setIcon(make_tool_icon("cutout"))
        btn_magic_bg.clicked.connect(self._magic_remove_bg)
        tool_layout.addWidget(btn_magic_bg)

        btn_remove_bg = QPushButton("Remove BG...")
        btn_remove_bg.setIcon(make_tool_icon("cutout"))
        btn_remove_bg.clicked.connect(self.remove_background)
        tool_layout.addWidget(btn_remove_bg)

        # The converters live in the menus, not in this panel.
        tool_layout.addStretch()
        tool_scroll = QScrollArea()
        tool_scroll.setWidgetResizable(True)
        tool_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        tool_scroll.setMinimumWidth(190)
        tool_scroll.setWidget(tool_dock)
        tool_layout.activate()
        self.tool_scroll = tool_scroll
        tool_scroll.viewport().installEventFilter(self)

        # The tool panel sits in a dock, so it can go left, right, bottom or float.
        self.tool_dock_widget = QDockWidget("Tools", self)
        self.tool_dock_widget.setObjectName("toolDock")
        self.tool_dock_widget.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetMovable |
            QDockWidget.DockWidgetFeature.DockWidgetFloatable)
        self.tool_dock_widget.setAllowedAreas(
            Qt.DockWidgetArea.LeftDockWidgetArea |
            Qt.DockWidgetArea.RightDockWidgetArea |
            Qt.DockWidgetArea.BottomDockWidgetArea)
        self.tool_dock_widget.setWidget(tool_scroll)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.tool_dock_widget)
        self._apply_tool_placement(self.tool_place, save=False)

        # CENTER
        center_layout = QVBoxLayout()
        # One row for every top button.
        top_bar = QHBoxLayout()
        top_bar.setSpacing(4)

        btn_open = QPushButton("Open")
        btn_open.setToolTip("Open an image or a RAW file (Ctrl+O)")
        btn_open.clicked.connect(self.open_image)
        btn_new = QPushButton("New")
        btn_new.setToolTip("Start a new blank canvas")
        btn_new.clicked.connect(self.new_blank_canvas)
        btn_add_layer = QPushButton("+ Layer")
        btn_add_layer.setToolTip("Add an image as a new layer")
        btn_add_layer.clicked.connect(self.import_image_as_layer)
        btn_size = QPushButton("Size")
        btn_size.setToolTip("Change the image size (Ctrl+Alt+I)")
        btn_size.clicked.connect(self._image_size)
        self.btn_split = QPushButton("Before/After")
        self.btn_split.setToolTip("Show the picture before and after the edits")
        self.btn_split.setCheckable(True)
        self.btn_split.toggled.connect(self.toggle_split_view)
        btn_reset = QPushButton("Reset")
        btn_reset.setToolTip("Reset all edits")
        btn_reset.clicked.connect(self.reset_edits)
        btn_undo = QPushButton("Undo")
        btn_undo.setToolTip("Undo the last change (Ctrl+Z)")
        btn_undo.clicked.connect(self.undo)
        btn_redo = QPushButton("Redo")
        btn_redo.setToolTip("Redo the change (Ctrl+Shift+Z or Ctrl+Y)")
        btn_redo.clicked.connect(self.redo)
        btn_export = QPushButton("Export...")
        btn_export.setObjectName("primary")
        btn_export.clicked.connect(self.export_image)

        for wid in (btn_open, btn_new, btn_add_layer, btn_size, self.btn_split,
                    btn_reset, btn_undo, btn_redo):
            top_bar.addWidget(wid)
        top_bar.addStretch()
        top_bar.addWidget(btn_export)
        # PROJECT TABS — one tab for each open project. Tabs stay above the buttons.
        self.tab_bar = QTabBar()
        self.tab_bar.setExpanding(False)
        self.tab_bar.setMovable(True)
        self.tab_bar.setTabsClosable(True)
        self.tab_bar.setDrawBase(False)
        self.tab_bar.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tab_bar.currentChanged.connect(self._tab_changed)
        self.tab_bar.tabCloseRequested.connect(self.close_tab)
        self.tab_bar.customContextMenuRequested.connect(self._tab_menu)
        btn_new_tab = QPushButton("+")
        btn_new_tab.setFixedWidth(36)
        btn_new_tab.setToolTip("Start another project in a new tab")
        btn_new_tab.clicked.connect(lambda: self.add_tab())

        # FreeCAD keeps the document tabs at the bottom, with a Start tab first.
        self.start_tab_bar = QTabBar()
        self.start_tab_bar.setExpanding(False)
        self.start_tab_bar.setDrawBase(False)
        self.start_tab_bar.addTab("Start")
        self.start_tab_bar.setToolTip("Show the Start page")
        self.start_tab_bar.tabBarClicked.connect(
            lambda _index: self._start_tab())
        tab_style = ("QTabBar::tab { background: #27272b; color: #d4d4d8;"
                     " padding: 4px 12px; border: 1px solid #3f3f46;"
                     " border-bottom: none; }"
                     "QTabBar::tab:selected { background: #3a3a42;"
                     " color: #ffffff; }")

        tab_row = QHBoxLayout()
        tab_row.setSpacing(2)
        tab_row.addWidget(self.start_tab_bar)
        tab_row.addWidget(self.tab_bar, stretch=1)
        tab_row.addWidget(btn_new_tab)
        self.doc_tab_row = tab_row
        self.top_bar_widget = QWidget()
        self.top_bar_widget.setLayout(top_bar)
        center_layout.addWidget(self.top_bar_widget)

        self.canvas = PhotoshopCanvas(self)
        self.view3d = ObjectEditor3D(self)
        self.audio_editor = AudioEditor(self)
        self.center_stack = QStackedWidget()
        self.center_stack.addWidget(self.canvas)
        self.center_stack.addWidget(self.view3d)
        self.center_stack.addWidget(self.audio_editor)
        center_layout.addWidget(self.center_stack, stretch=1)
        center_layout.addLayout(self.doc_tab_row)

        # VIDEO FRAME MODE
        self.video_panel = QWidget()
        panel_col = QVBoxLayout(self.video_panel)
        panel_col.setContentsMargins(0, 0, 0, 0)
        panel_col.setSpacing(2)
        video_row = QHBoxLayout()
        video_row.setContentsMargins(0, 0, 0, 0)
        video_row.setSpacing(4)
        btn_video_open = QPushButton("Open Video")
        btn_video_open.setToolTip("Open a video and edit it frame by frame")
        btn_video_open.clicked.connect(self.open_video_frames)
        self.btn_video_play = QPushButton("Play")
        self.btn_video_play.setToolTip("Play the frames at this frame rate")
        self.btn_video_play.clicked.connect(self.toggle_play)
        self.onion_combo = QComboBox()
        for text, key in ONION_MODES:
            self.onion_combo.addItem(text, key)
        self.onion_combo.setToolTip(
            "Show the frames before or after this one, faint, while you edit")
        self.onion_combo.setMinimumWidth(200)
        self.onion_combo.setCurrentIndex(1)
        self.onion_combo.setItemData(
            1, "Show the frame before this one, faint", Qt.ItemDataRole.ToolTipRole)
        self.onion_combo.setItemData(
            2, "Show the frames before and after this one, faint", Qt.ItemDataRole.ToolTipRole)
        self.onion_combo.setItemData(
            3, "As Both, with red for the frame before and green for the frame after",
            Qt.ItemDataRole.ToolTipRole)
        self.onion_combo.currentIndexChanged.connect(self._update_onion)
        self.btn_frame_add = QPushButton("Add Frame")
        self.btn_frame_add.setToolTip("Put a plain white frame after this one")
        self.btn_frame_add.clicked.connect(self.add_frame)
        self.btn_frame_copy = QPushButton("Copy Frame")
        self.btn_frame_copy.setToolTip("Copy this frame and put the copy after it")
        self.btn_frame_copy.clicked.connect(self.copy_frame)
        self.video_slider = QSlider(Qt.Orientation.Horizontal)
        self.video_slider.setRange(0, 0)
        self.video_slider.setMinimumWidth(120)
        self.video_slider.valueChanged.connect(self._video_seek)
        self.video_label = QLabel("No video open")
        self.video_label.setStyleSheet("color: #a1a1aa; font-size: 12px;")
        # A fixed width stops the bar from growing when the frame number gains a digit.
        self.video_label.setFixedWidth(170)
        self.video_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        btn_video_save = QPushButton("Save Frame...")
        btn_video_save.setToolTip("Save the frame on the canvas as a picture")
        btn_video_save.clicked.connect(self._video_save_frame)
        self.video_fps = QDoubleSpinBox()
        self.video_fps.setRange(1.0, 120.0)
        self.video_fps.setDecimals(2)
        self.video_fps.setSingleStep(1.0)
        self.video_fps.setValue(24.0)
        self.video_fps.setFixedWidth(74)
        self.video_fps.setToolTip("Frames per second of the exported video")
        btn_video_export = QPushButton("Export Video")
        btn_video_export.setToolTip("Write the video again with your edited frames")
        btn_video_export.clicked.connect(self._video_export)
        for wid in (btn_video_open, self.btn_video_play, self.onion_combo,
                    self.btn_frame_add, self.btn_frame_copy):
            video_row.addWidget(wid)
        video_row.addWidget(self.video_slider, stretch=1)
        video_row.addWidget(self.video_label)
        video_row.addWidget(QLabel("FPS:"))
        video_row.addWidget(self.video_fps)
        video_row.addWidget(btn_video_save)
        video_row.addWidget(btn_video_export)
        btn_video_close = QPushButton("Close")
        btn_video_close.setToolTip("Leave the animation or video mode")
        btn_video_close.clicked.connect(self.close_video_frames)
        video_row.addWidget(btn_video_close)
        panel_col.addLayout(video_row)

        # Frame film strip: the frames before and after the current one.
        self.filmstrip = QWidget()
        strip_row = QHBoxLayout(self.filmstrip)
        strip_row.setContentsMargins(0, 0, 0, 0)
        strip_row.setSpacing(4)
        strip_row.addStretch(1)
        self.thumb_buttons = []
        for slot in range(9):
            thumb = QPushButton()
            thumb.setFixedSize(86, 62)
            thumb.setIconSize(QSize(80, 54))
            thumb.setCheckable(True)
            thumb.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            thumb.clicked.connect(lambda checked=False, s=slot: self._filmstrip_pick(s))
            thumb.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            thumb.customContextMenuRequested.connect(
                lambda pos, s=slot: self._filmstrip_menu(s, pos))
            thumb.setMouseTracking(True)
            thumb.installEventFilter(self)
            strip_row.addWidget(thumb)
            self.thumb_buttons.append(thumb)
        strip_row.addStretch(1)
        panel_col.addWidget(self.filmstrip)
        self.video_panel.setVisible(False)
        center_layout.addWidget(self.video_panel)

        bottom_bar = QHBoxLayout()
        self.status_label = QLabel("Ready — Brush active. Alt+Click samples a color.")
        self.status_label.setStyleSheet("color: #a1a1aa; font-size: 12px;")
        self.zoom_label = QLabel("Zoom: fit")
        self.zoom_label.setStyleSheet("color: #a1a1aa; font-size: 12px;")
        btn_zoom_out = QPushButton("−")
        btn_zoom_out.setFixedWidth(34)
        btn_zoom_out.clicked.connect(lambda: self.canvas.zoom_by(1 / 1.25))
        btn_zoom_in = QPushButton("+")
        btn_zoom_in.setFixedWidth(34)
        btn_zoom_in.clicked.connect(lambda: self.canvas.zoom_by(1.25))
        btn_fit = QPushButton("Fit")
        btn_fit.setFixedWidth(58)
        btn_fit.clicked.connect(self.canvas.fit_to_window)
        bottom_bar.addWidget(self.status_label, stretch=1)
        bottom_bar.addWidget(btn_zoom_out)
        bottom_bar.addWidget(btn_zoom_in)
        bottom_bar.addWidget(self.zoom_label)
        bottom_bar.addWidget(btn_fit)
        self.bottom_bar_widget = QWidget()
        self.bottom_bar_widget.setLayout(bottom_bar)
        center_layout.addWidget(self.bottom_bar_widget)

        root_layout.addLayout(center_layout, stretch=1)

        # RIGHT PANEL
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFixedWidth(380)
        panel = QWidget()
        panel_layout = QVBoxLayout(panel)

        # LAYERS
        layer_group = QGroupBox("LAYERS && BLEND MODES")
        layer_layout = QVBoxLayout(layer_group)

        self.layer_list = LayerListWidget()
        self.layer_list.setFixedHeight(150)
        self.layer_list.setToolTip(
            "Click the eye at the start of a row to show or hide that layer")
        self.layer_list.currentRowChanged.connect(self._on_layer_selected)
        self.layer_list.eye_clicked.connect(self._toggle_layer_from_eye)
        layer_layout.addWidget(self.layer_list)

        blend_row = QHBoxLayout()
        self.combo_blend = QComboBox()
        self.combo_blend.addItems(BLEND_MODES)
        self.combo_blend.currentTextChanged.connect(self._on_blend_changed)
        blend_row.addWidget(QLabel("Blend:"))
        blend_row.addWidget(self.combo_blend, stretch=1)
        layer_layout.addLayout(blend_row)

        op_row = QHBoxLayout()
        self.lbl_layer_op = QLabel("100%")
        self.slider_layer_op = QSlider(Qt.Orientation.Horizontal)
        self.slider_layer_op.setRange(0, 100)
        self.slider_layer_op.setValue(100)
        self.slider_layer_op.sliderPressed.connect(lambda: self._push_history())
        self.slider_layer_op.valueChanged.connect(self._on_opacity_changed)
        op_row.addWidget(QLabel("Opacity:"))
        op_row.addWidget(self.slider_layer_op, stretch=1)
        op_row.addWidget(self.lbl_layer_op)
        layer_layout.addLayout(op_row)

        row1 = QHBoxLayout()
        btn_new_layer = QPushButton("+ Layer")
        btn_new_layer.clicked.connect(self._create_blank_layer)
        btn_dup_layer = QPushButton("Duplicate")
        btn_dup_layer.clicked.connect(self._duplicate_layer)
        btn_del_layer = QPushButton("Delete")
        btn_del_layer.clicked.connect(self._delete_layer)
        row1.addWidget(btn_new_layer)
        row1.addWidget(btn_dup_layer)
        row1.addWidget(btn_del_layer)
        layer_layout.addLayout(row1)

        row2 = QHBoxLayout()
        btn_vis_layer = QPushButton("Eye")
        btn_vis_layer.clicked.connect(self._toggle_layer_visibility)
        btn_up = QPushButton("▲")
        btn_up.clicked.connect(lambda: self._move_layer(1))
        btn_down = QPushButton("▼")
        btn_down.clicked.connect(lambda: self._move_layer(-1))
        btn_merge = QPushButton("Merge")
        btn_merge.setToolTip("Merge Down (Ctrl+E)")
        btn_merge.clicked.connect(self._merge_down)
        for w in (btn_vis_layer, btn_up, btn_down, btn_merge):
            row2.addWidget(w)
        layer_layout.addLayout(row2)

        row3 = QHBoxLayout()
        btn_mask = QPushButton("Mask Sel.")
        btn_mask.setToolTip("Add a layer mask from the selection")
        btn_mask.clicked.connect(self._add_mask)
        btn_rm_mask = QPushButton("Drop Mask")
        btn_rm_mask.clicked.connect(self._remove_mask)
        btn_apply_mask = QPushButton("Apply Mask")
        btn_apply_mask.clicked.connect(self._apply_mask)
        for w in (btn_mask, btn_rm_mask, btn_apply_mask):
            row3.addWidget(w)
        layer_layout.addLayout(row3)

        group_row = QHBoxLayout()
        self.combo_group = QComboBox()
        self.combo_group.addItem("No Group")
        self.combo_group.currentTextChanged.connect(self._assign_group)
        group_row.addWidget(QLabel("Group:"))
        group_row.addWidget(self.combo_group, stretch=1)
        btn_group_new = QPushButton("+ Group")
        btn_group_new.clicked.connect(self._new_group)
        group_row.addWidget(btn_group_new)
        layer_layout.addLayout(group_row)

        group_row2 = QHBoxLayout()
        btn_group_hide = QPushButton("Hide / Show")
        btn_group_hide.clicked.connect(self._toggle_group_visible)
        btn_group_rename = QPushButton("Rename")
        btn_group_rename.clicked.connect(self._rename_group)
        btn_group_del = QPushButton("Ungroup")
        btn_group_del.clicked.connect(self._delete_group)
        for b in (btn_group_hide, btn_group_rename, btn_group_del):
            group_row2.addWidget(b)
        layer_layout.addLayout(group_row2)

        self.chk_clip = QCheckBox("Clip to layer below")
        self.chk_clip.toggled.connect(self._toggle_clip)
        layer_layout.addWidget(self.chk_clip)

        gop_row = QHBoxLayout()
        gop_row.addWidget(QLabel("Group opacity:"))
        self.slider_group_op = QSlider(Qt.Orientation.Horizontal)
        self.slider_group_op.setRange(0, 100)
        self.slider_group_op.setValue(100)
        self.slider_group_op.valueChanged.connect(self._change_group_opacity)
        gop_row.addWidget(self.slider_group_op, stretch=1)
        layer_layout.addLayout(gop_row)

        gblend_row = QHBoxLayout()
        gblend_row.addWidget(QLabel("Group blend:"))
        self.combo_group_blend = QComboBox()
        self.combo_group_blend.addItems(BLEND_MODES)
        self.combo_group_blend.currentTextChanged.connect(self._change_group_blend)
        gblend_row.addWidget(self.combo_group_blend, stretch=1)
        layer_layout.addLayout(gblend_row)

        panel_layout.addWidget(layer_group)

        # ADJUSTMENT TABS
        tabs = QTabWidget()
        tone_tab = QWidget()
        tone_layout = QVBoxLayout(tone_tab)
        self._add_slider(tone_layout, "Exposure", "exposure", -300, 300, 0, 0.01)
        self._add_slider(tone_layout, "Contrast", "contrast", 20, 300, 100, 0.01)
        self._add_slider(tone_layout, "Highlights", "highlights", -100, 100, 0, 0.01)
        self._add_slider(tone_layout, "Shadows", "shadows", -100, 100, 0, 0.01)
        self._add_slider(tone_layout, "Whites", "whites", -100, 100, 0, 0.01)
        self._add_slider(tone_layout, "Blacks", "blacks", -100, 100, 0, 0.01)
        self._add_slider(tone_layout, "Gamma", "gamma", 20, 300, 100, 0.01)
        self._add_slider(tone_layout, "Clarity", "clarity", 0, 200, 0, 0.01)
        tabs.addTab(tone_tab, "Tone")

        color_tab = QWidget()
        color_layout = QVBoxLayout(color_tab)
        self._add_slider(color_layout, "Temperature", "temperature", -100, 100, 0, 0.01)
        self._add_slider(color_layout, "Tint", "tint", -100, 100, 0, 0.01)
        self._add_slider(color_layout, "Hue Shift", "hue", -180, 180, 0, 1)
        self._add_slider(color_layout, "Saturation", "saturation", 0, 300, 100, 0.01)
        self._add_slider(color_layout, "Vibrance", "vibrance", -100, 100, 0, 0.01)
        self._add_slider(color_layout, "Lightness", "lightness", -100, 100, 0, 0.01)
        self._add_slider(color_layout, "Dehaze", "dehaze", 0, 100, 0, 0.01)
        tabs.addTab(color_tab, "Color")

        detail_tab = QWidget()
        detail_layout = QVBoxLayout(detail_tab)
        self._add_slider(detail_layout, "Sharpness", "sharpness", 0, 200, 0, 0.01)
        self._add_slider(detail_layout, "Noise Reduction", "noise_reduction", 0, 100, 0, 0.01)
        self._add_slider(detail_layout, "Micro De-Blur", "deblur_strength", 0, 100, 0, 0.01)
        self._add_slider(detail_layout, "Vignette", "vignette", -100, 100, 0, 0.01)
        self._add_slider(detail_layout, "Film Grain", "grain", 0, 100, 0, 0.01)
        self._add_slider(detail_layout, "Posterize Levels", "posterize_levels", 0, 32, 0, 1)
        tabs.addTab(detail_tab, "Effects")

        labs_tab = QWidget()
        labs_layout = QVBoxLayout(labs_tab)
        self._add_slider(labs_layout, "3D Relight", "relight_intensity", 0, 150, 0, 0.01)
        self._add_slider(labs_layout, "Light X", "relight_x", 0, 100, 50, 0.01)
        self._add_slider(labs_layout, "Light Y", "relight_y", 0, 100, 50, 0.01)
        btn_style = QPushButton("Load 'Style DNA' Reference")
        btn_style.clicked.connect(self.load_style_ref)
        labs_layout.addWidget(btn_style)
        self._add_slider(labs_layout, "Style DNA Strength", "style_dna_strength", 0, 100, 0, 0.01)
        labs_layout.addStretch()
        tabs.addTab(labs_tab, "Labs")

        panel_layout.addWidget(tabs)

        # TOGGLES
        fx_group = QGroupBox("COLOR MODES && EXPORT MAPS")
        fx_layout = QVBoxLayout(fx_group)
        for key, label in (("grayscale", "Monochrome / B&W"),
                           ("invert", "Invert Negative"),
                           ("sepia", "Sepia Tone")):
            cb = QCheckBox(label)
            cb.stateChanged.connect(lambda s, k=key: self._toggle_param(k, s == 2))
            self.checkboxes[key] = cb
            fx_layout.addWidget(cb)
        btn_normal = QPushButton("Export Normal Map (.PNG)")
        btn_normal.setToolTip("Export a 3D normal map as PNG")
        btn_normal.clicked.connect(self.export_normal_map)
        btn_height = QPushButton("Export Height Map (.PNG)")
        btn_height.setToolTip("Export a height / depth map as PNG")
        btn_height.clicked.connect(self.export_height_map)
        fx_layout.addWidget(btn_normal)
        fx_layout.addWidget(btn_height)
        panel_layout.addWidget(fx_group)

        panel_layout.addStretch()
        scroll.setWidget(panel)
        panel_layout.activate()
        scroll.setFixedWidth(min(520, max(400, panel.minimumSizeHint().width() + 26)))
        root_layout.addWidget(scroll)
        self.right_scroll = scroll
        # The mouse wheel must not change the sliders, numbers or lists here.
        self.right_wheel_guard = WheelGuard(scroll, self)
        self._no_wheel_widgets = set()
        for kind in (QSlider, QSpinBox, QDoubleSpinBox, QComboBox):
            for widget in panel.findChildren(kind):
                widget.installEventFilter(self.right_wheel_guard)
                self._no_wheel_widgets.add(widget)
        QTimer.singleShot(0, self._apply_tool_layout)

    def _setup_menu(self):
        bar = self.menuBar()

        m_file = bar.addMenu("&File")
        self._action(m_file, "New Canvas", self.new_blank_canvas, "Ctrl+N")
        self._action(m_file, "Open Image / RAW...", self.open_image, "Ctrl+O")
        self._action(m_file, "Import Image as Layer...", self.import_image_as_layer, "Ctrl+Shift+O")
        self._action(m_file, "Open 3D Object (STL / OBJ)...",
                     lambda: self.open_3d_object(), "Ctrl+Shift+3")
        m_file.addSeparator()
        self.m_recent = m_file.addMenu("Open Recent")
        self._refresh_recent_menu()
        m_file.addSeparator()
        self._action(m_file, "Open Project (.omp)...", self.open_project, "Ctrl+Alt+O")
        self._action(m_file, "Save Project (.omp)...", self.save_project, "Ctrl+S")
        m_file.addSeparator()
        self._action(m_file, "Export As...", self.export_image, "Ctrl+Shift+E")
        self._action(m_file, "Export Layers as PSD...", self.export_psd, "Ctrl+Shift+S")
        self._action(m_file, "Export Normal Map...", self.export_normal_map)
        self._action(m_file, "Export Height Map...", self.export_height_map)
        self._action(m_file, "Image Converter...", self.open_converter, "Ctrl+Shift+C")
        self._action(m_file, "Batch Process...", self.open_batch, "Ctrl+Alt+B")
        m_file.addSeparator()
        self._action(m_file, "Quit", self.close, "Ctrl+Q")

        m_file = [a for a in bar.actions() if a.text() == "&File"][0].menu()
        if m_file is not None:
            m_file.addSeparator()
            self._action(m_file, "New Project Tab", self.add_tab)
            self._action(m_file, "Close This Tab", lambda: self.close_tab(self.current_doc))

        m_edit = bar.addMenu("&Edit")
        self._action(m_edit, "Undo", self.undo, "Ctrl+Z")
        self._action(m_edit, "Redo", self.redo, "Ctrl+Shift+Z")
        self._action(m_edit, "Redo (Ctrl+Y)", self.redo, "Ctrl+Y")
        m_edit.addSeparator()
        self._action(m_edit, "Cut to New Layer", self._cut_to_layer, "Ctrl+X")
        self._action(m_edit, "Copy", lambda: self.copy_layer(), "Ctrl+C")
        self._action(m_edit, "Paste", self.paste_layer, "Ctrl+V")
        m_edit.addSeparator()
        self._action(m_edit, "Fill with Foreground", self._fill_fg, "Alt+Backspace")
        self._action(m_edit, "Fill with Background", self._fill_bg)
        self._action(m_edit, "Content-Aware Fill", self._content_aware)
        self._action(m_edit, "Stroke Selection...", self._stroke_selection)
        m_edit.addSeparator()
        self._action(m_edit, "Actions...", self.open_actions, "Ctrl+Alt+A")
        self._action(m_edit, "Free Transform...", self._free_transform, "Ctrl+T")
        self._action(m_edit, "Flip Layer Horizontal", lambda: self._flip_layer(True))
        self._action(m_edit, "Flip Layer Vertical", lambda: self._flip_layer(False))

        m_image = bar.addMenu("&Image")
        m_adj = m_image.addMenu("Adjustments")
        self._action(m_adj, "Auto Tone", lambda: self._adjust("auto_tone"), "Ctrl+Shift+L")
        self._action(m_adj, "Auto Contrast", lambda: self._adjust("auto_contrast"))
        self._action(m_adj, "Auto Color", lambda: self._adjust("auto_color"))
        m_adj.addSeparator()
        self._action(m_adj, "Brightness / Contrast...", self._brightness_contrast)
        self._action(m_adj, "Hue / Saturation...", self._hue_sat, "Ctrl+U")
        self._action(m_adj, "Color Balance...", self._color_balance, "Ctrl+B")
        self._action(m_adj, "Levels...", self._levels, "Ctrl+L")
        self._action(m_adj, "Posterize...", self._posterize_dialog)
        self._action(m_adj, "Threshold...", self._threshold_dialog)
        m_adj.addSeparator()
        self._action(m_adj, "Desaturate", lambda: self._adjust("desaturate"), "Ctrl+Shift+U")
        self._action(m_adj, "Invert", lambda: self._adjust("invert"), "Ctrl+I")
        self._action(m_adj, "Sepia", lambda: self._adjust("sepia"))
        m_image.addSeparator()
        self._action(m_image, "Image Size...", self._image_size, "Ctrl+Alt+I")
        self._action(m_image, "Canvas Size...", self._canvas_size, "Ctrl+Alt+C")
        m_rot = m_image.addMenu("Image Rotation")
        self._action(m_rot, "90° Clockwise", lambda: self._rotate(3))
        self._action(m_rot, "90° Counter Clockwise", lambda: self._rotate(1))
        self._action(m_rot, "180°", lambda: self._rotate(2))
        m_image.addSeparator()
        self._action(m_image, "Flip Canvas Horizontal", lambda: self._flip_canvas(True))
        self._action(m_image, "Flip Canvas Vertical", lambda: self._flip_canvas(False))
        self._action(m_image, "Trim Transparent Edges", self._trim)
        self._action(m_image, "Crop to Selection", self._apply_crop)
        m_image.addSeparator()
        self._action(m_image, "Remove Background...", self.remove_background)

        m_layer = bar.addMenu("&Layer")
        self._action(m_layer, "New Layer", self._create_blank_layer, "Ctrl+Shift+N")
        self._action(m_layer, "New Solid Color Layer", self._solid_layer)
        self._action(m_layer, "Layer Style (Effects)...", self.layer_style)
        self._action(m_layer, "Edit Text...", self.edit_text_layer)
        self._action(m_layer, "New Group...", self._new_group)
        self._action(m_layer, "Duplicate Layer", self._duplicate_layer, "Ctrl+J")
        self._action(m_layer, "Delete Layer", self._delete_layer)
        m_layer.addSeparator()
        self._action(m_layer, "Bring Forward", lambda: self._move_layer(1), "Ctrl+]")
        self._action(m_layer, "Send Backward", lambda: self._move_layer(-1), "Ctrl+[")
        self._action(m_layer, "Merge Down", self._merge_down, "Ctrl+E")
        self._action(m_layer, "Flatten Image", self._flatten)
        m_layer.addSeparator()
        self._action(m_layer, "Add Mask from Selection", self._add_mask)
        self._action(m_layer, "Apply Mask", self._apply_mask)
        self._action(m_layer, "Remove Mask", self._remove_mask)
        self._action(m_layer, "Toggle Layer Lock", self._toggle_lock)
        m_layer.addSeparator()
        self._action(m_layer, "Remove Background...", self.remove_background, "Ctrl+Shift+B")

        m_select = bar.addMenu("&Select")
        self._action(m_select, "All", self._select_all, "Ctrl+A")
        self._action(m_select, "Deselect", self._deselect, "Ctrl+D")
        self._action(m_select, "Inverse", self._invert_selection, "Ctrl+Shift+I")
        m_select.addSeparator()
        self._action(m_select, "Feather...", self._feather_dialog)
        self._action(m_select, "Grow", lambda: self._grow(4))
        self._action(m_select, "Select Subject (AI cutout)", self._select_subject)
        self._action(m_select, "Magic Cutout (remove BG)", self._magic_remove_bg)
        self._action(m_select, "Remove Background... (dialog)", self.remove_background)

        m_filter = bar.addMenu("F&ilter")
        blur_menu = m_filter.addMenu("Blur")
        self._action(blur_menu, "Gaussian Blur...", lambda: self._filter("gaussian", True))
        self._action(blur_menu, "Box Blur...", lambda: self._filter("box", True))
        self._action(blur_menu, "Motion Blur...", lambda: self._filter("motion", True))
        self._action(blur_menu, "Radial / Zoom Blur...", lambda: self._filter("radial", True))
        focus_menu = m_filter.addMenu("Sharpen")
        self._action(focus_menu, "Unsharp Mask...", lambda: self._filter("unsharp", True))
        self._action(focus_menu, "Sharpen", lambda: self._filter("sharpen", False))
        self._action(focus_menu, "High Pass...", lambda: self._filter("high_pass", True))
        self._action(focus_menu, "Edge Enhance", lambda: self._filter("edge_enhance", False))
        noise_menu = m_filter.addMenu("Noise")
        self._action(noise_menu, "Add Noise...", lambda: self._filter("noise", True))
        self._action(noise_menu, "Median...", lambda: self._filter("median", True))
        self._action(noise_menu, "Reduce Noise...", lambda: self._filter("reduce_noise", True))
        self._action(noise_menu, "Film Grain...", lambda: self._filter("grain", True))
        dist_menu = m_filter.addMenu("Distort")
        self._action(dist_menu, "Ripple...", lambda: self._filter("ripple", True))
        self._action(dist_menu, "Twirl...", lambda: self._filter("twirl", True))
        self._action(dist_menu, "Pixelate / Mosaic...", lambda: self._filter("pixelate", True))
        stylize_menu = m_filter.addMenu("Stylize")
        self._action(stylize_menu, "Oil Paint...", lambda: self._filter("oil", True))
        self._action(stylize_menu, "Cartoon...", lambda: self._filter("cartoon", True))
        self._action(stylize_menu, "Pencil Sketch...", lambda: self._filter("sketch", True))
        self._action(stylize_menu, "Emboss", lambda: self._filter("emboss", False))
        self._action(stylize_menu, "Find Edges", lambda: self._filter("find_edges", False))
        self._action(stylize_menu, "Soft Glow...", lambda: self._filter("glow", True))
        self._action(m_filter, "Vignette...", lambda: self._filter("vignette", True))

        m_view = bar.addMenu("&View")
        self._action(m_view, "Zoom In", lambda: self.canvas.zoom_by(1.25), "Ctrl++")
        self._action(m_view, "Zoom Out", lambda: self.canvas.zoom_by(1 / 1.25), "Ctrl+-")
        self._action(m_view, "Fit on Screen", self.canvas.fit_to_window, "Ctrl+0")
        self._action(m_view, "Actual Pixels (100%)", self.canvas.actual_size, "Ctrl+1")
        self._action(m_view, "Rotate View Left", lambda: self.canvas.rotate_view(-15.0), "Ctrl+,")
        self._action(m_view, "Rotate View Right", lambda: self.canvas.rotate_view(15.0), "Ctrl+.")
        self._action(m_view, "Reset Rotation and Pan", self.canvas.reset_view)
        self._action(m_view, "Clear Guides", self.canvas.clear_guides)
        self._action(m_view, "Show Rulers", self._toggle_rulers, checkable=True, checked=True)
        self._action(m_view, "Show Guides", self._toggle_guides, checkable=True, checked=True)
        m_view.addSeparator()
        self.split_action = self._action(m_view, "Before / After Split", self.toggle_split_view,
                                         "Ctrl+\\", checkable=True)
        self._action(m_view, "Show Transparency Checker", self._toggle_checker, checkable=True,
                     checked=True)
        self._action(m_view, "Show / Hide Panels", self._toggle_panels, "Tab")
        m_sketch = bar.addMenu("&Sketch")
        self._action(m_sketch, "Create Sketch",
                     lambda: self.menu_3d("Sketcher", "new_sketch"))
        self._action(m_sketch, "Line",
                     lambda: self.menu_3d("Sketcher", "add_loose_line"))
        self._action(m_sketch, "Pad",
                     lambda: self.menu_3d("Part Design", "pad_sketch"))
        self._action(m_sketch, "Pocket",
                     lambda: self.menu_3d("Part Design", "pocket_sketch"))
        self._action(m_sketch, "Delete Constraint",
                     lambda: self.menu_3d("Sketcher", "delete_constraint"))

        m_part_design = bar.addMenu("&Part Design")
        self._action(m_part_design, "Create Body",
                     lambda: self.menu_3d("Part Design", "group_shapes"))
        self._action(m_part_design, "Additive Box",
                     lambda: self.menu_3d("Part Design",
                                          lambda: self.view3d.add_shape("box", "Box")))
        self._action(m_part_design, "Additive Cylinder",
                     lambda: self.menu_3d("Part Design",
                                          lambda: self.view3d.add_shape("cylinder",
                                                                        "Cylinder")))
        self._action(m_part_design, "Pad",
                     lambda: self.menu_3d("Part Design", "pad_sketch"))
        self._action(m_part_design, "Pocket",
                     lambda: self.menu_3d("Part Design", "pocket_sketch"))
        self._action(m_part_design, "Boolean",
                     lambda: self.menu_3d("Part Design", "combine_shapes"))
        self._action(m_part_design, "Exact Solid (FreeCAD)",
                     lambda: self.menu_3d("Part Design", "exact_solid"))
        self._action(m_part_design, "Open in FreeCAD",
                     lambda: self.menu_3d("Part Design", "open_in_freecad"))
        self._action(m_part_design, "Check Geometry",
                     lambda: self.menu_3d("Part Design", "check_geometry"))

        m_view.addSeparator()
        self._action(m_view, "Speed and Memory...", self.open_performance)

        m_tools = bar.addMenu("&Tools")
        tool_menu = [
            ("Move", "move", "V"), ("Rectangular Marquee", "marquee", "M"),
            ("Elliptical Marquee", "ellipse", "Shift+M"), ("Lasso", "lasso", "L"),
            ("Magic Wand", "wand", "W"), ("Pen", "pen", "P"),
            ("Freeform Pen", "freeform_pen", "Shift+P"),
            ("Path Select", "path_select", "A"), ("Crop", "crop", "C"),
            ("Brush", "brush", "B"), ("Eraser", "eraser", "E"),
            ("Magic Eraser", "magic_eraser", "Shift+E"), ("Clone Stamp", "clone", "S"),
            ("Healing Brush", "heal", "J"), ("Smudge", "smudge", None),
            ("Blur", "blur", None), ("Sharpen", "sharpen", None),
            ("Dodge", "dodge", "O"), ("Burn", "burn", "Shift+O"),
            ("Sponge", "sponge", None), ("Text", "text", "T"),
            ("Eyedropper", "eyedropper", "I"), ("Paint Bucket", "bucket", "G"),
            ("Gradient", "gradient", "Shift+G"), ("Line", "line", "N"),
            ("Rectangle", "shape", "U"), ("Zoom", "zoom", "Z"), ("Hand", "pan", "H"),
        ]
        for label, key, shortcut in tool_menu:
            self._action(m_tools, label,
                         lambda checked=False, k=key: self._select_tool(k), shortcut)

        m_convert = bar.addMenu("&Convert")
        self._action(m_convert, "Image File Type Converter...", self.open_converter)
        self._action(m_convert, "Audio File Type Converter...",
                     self.open_audio_converter, "Ctrl+Shift+A")
        self._action(m_convert, "Image to 3D Object...", self.open_object_converter)
        self._action(m_convert, "Video Style Converter...", self.open_video_converter)

        m_mode = bar.addMenu("&Mode")
        m_anim = m_mode.addMenu("Animation")
        self._action(m_anim, "Open Animation...", self.open_animation)
        self._action(m_anim, "New Animation...", self.new_animation)
        self._action(m_mode, "Video Mode...", self.open_video_frames)
        m_mode.addSeparator()
        self._action(m_mode, "3D Object Editor", self.open_object_editor)
        m_mode.addSeparator()
        self._action(m_mode, "Audio Editor", self.open_audio_editor, "Ctrl+Alt+E")
        self._action(m_mode, "Open Audio File...", self.open_audio_file)

        # Menu bar of the audio tab. It shows only while a sound tab is open.
        self.m_audio = bar.addMenu("&Audio")
        self._audio_actions = []
        for label, slot in (
                ("Open Sound...", self.open_audio_file),
                ("Save As...", lambda: self.audio_editor.save_as()),
                ("Export Selection...", lambda: self.audio_editor.export_selection()),
                ("Play / Pause", lambda: self.audio_editor.toggle_play()),
                ("Stop", lambda: self.audio_editor.stop()),
                ("Select All", lambda: self.audio_editor.select_all()),
                ("Clear Selection", lambda: self.audio_editor.clear_selection()),
                ("Trim to Selection", lambda: self.audio_editor.trim_to_selection()),
                ("Silence", lambda: self.audio_editor.silence()),
                ("Normalize", lambda: self.audio_editor.normalize()),
                ("Reverse", lambda: self.audio_editor.reverse()),
                ("Invert Phase", lambda: self.audio_editor.invert()),
                ("Undo", lambda: self.audio_editor.undo()),
                ("Redo", lambda: self.audio_editor.redo()),
                ("Fit the Whole Sound", lambda: self.audio_editor.fit_view())):
            self._audio_actions.append(self._action(self.m_audio, label, slot))
        self.m_audio.menuAction().setVisible(False)

        m_work = bar.addMenu("&Workstation")
        self._action(m_work, "Arrange Tools...", self.open_tool_layout)
        m_place = m_work.addMenu("Put the Tool Panel")
        self._place_group = QActionGroup(self)
        self._place_group.setExclusive(True)
        self.place_actions = {}
        for label, key in (("On the Left", "left"), ("On the Right", "right"),
                           ("At the Bottom", "bottom"),
                           ("In a Floating Window", "float")):
            act = self._action(
                m_place, label,
                lambda checked=False, p=key: bool(checked) and self._apply_tool_placement(p),
                checkable=True)
            self._place_group.addAction(act)
            self.place_actions[key] = act
        self._sync_place_actions()
        self._action(m_work, "Reset Tool Layout", self.reset_tool_layout)

        m_file = [a for a in bar.actions() if a.text() == "&File"][0].menu()
        m_view = [a for a in bar.actions() if a.text() == "&View"][0].menu()
        self._actions_3d = []
        if m_file is not None and m_view is not None:
            def add_3d(menu, label, slot):
                act = self._action(menu, label, slot)
                act.setVisible(False)
                self._actions_3d.append(act)
            add_3d(m_file, "New 3D Object", lambda: self._open_object_editor())
            add_3d(m_file, "Open 3D Object...", lambda: self.open_3d_object())
            add_3d(m_file, "Import STL / OBJ...", lambda: self.menu_3d("Part Design", "import_stl"))
            add_3d(m_file, "Export STL...", lambda: self.menu_3d("Part Design", "export_stl"))
            add_3d(m_file, "Export OBJ...", lambda: self.menu_3d("Part Design", "export_obj"))
            add_3d(m_view, "Fit All", lambda: self.menu_3d("Part Design", "fit_view"))
            add_3d(m_view, "Isometric", lambda: self.menu_3d("Part Design", lambda: self.view3d.look(-38.0, 24.0)))
            add_3d(m_view, "Front", lambda: self.menu_3d("Part Design", lambda: self.view3d.look(0.0, 0.0)))
            add_3d(m_view, "Top", lambda: self.menu_3d("Part Design", lambda: self.view3d.look(0.0, 89.0)))
            add_3d(m_view, "Right", lambda: self.menu_3d("Part Design", lambda: self.view3d.look(-90.0, 0.0)))

        m_help = bar.addMenu("&Help")
        self._action(m_help, "Shortcuts & Tool Guide", self._show_help)
        self._action(m_help, "About OmniPixel", self._show_about)
        m_help.addSeparator()
        self._action(m_help, "Check for Updates...",
                     lambda: self.check_for_updates(True))
        self._action(m_help, "Check for Updates at Start", self._set_auto_update,
                     checkable=True, checked=getattr(self, "auto_update", True))

        # FreeCAD's own menus. They show only on a 3D tab.
        self.m_3d_macro = bar.addMenu("&Macro")
        self.m_3d_macro.setVisible(False)
        self._action(self.m_3d_macro, "Open the Model in FreeCAD",
                     lambda: self.menu_3d("Part Design", "open_in_freecad"))
        self._action(self.m_3d_macro, "Build the Exact Solid",
                     lambda: self.menu_3d("Part Design", "exact_solid"))
        self._action(self.m_3d_macro, "Check Geometry",
                     lambda: self.menu_3d("Part Design", "check_geometry"))
        self.m_3d_windows = bar.addMenu("&Windows")
        self.m_3d_windows.setVisible(False)
        self._action(self.m_3d_windows, "3D Object Editor",
                     lambda: self.menu_3d("Part Design", "refresh"))
        self._action(self.m_3d_windows, "Speed and Memory...", self.open_performance)
        self._action(m_help, "FreeCAD Website",
                     lambda: __import__("webbrowser").open("https://www.freecad.org"))
        self._action(m_help, "About FreeCAD", self.show_about_freecad)
        self._set_freecad_menus(False)

    def show_about_freecad(self):
        """Say which FreeCAD the 3D tab uses."""
        command = find_freecad_cmd()
        where = str(command) if command else "not installed"
        QMessageBox.information(
            self, "About FreeCAD",
            "The 3D tab uses FreeCAD.\n\nFreeCAD is free software under the "
            "LGPL licence.\nhttps://www.freecad.org\n\nEngine: " + where)

    def _set_audio_menus(self, on):
        """The sound menu, and the picture menus that go away on an audio tab."""
        audio = getattr(self, "m_audio", None)
        if audio is not None:
            audio.menuAction().setVisible(bool(on))
        if not on:
            return
        bar = self.menuBar()
        for name in ("&Image", "&Layer", "&Select", "F&ilter"):
            action = next((a for a in bar.actions() if a.text() == name), None)
            if action is not None:
                action.setVisible(False)

    def _set_freecad_menus(self, on):
        """The menu bar order and names of FreeCAD, while a 3D tab is open."""
        bar = self.menuBar()
        audio = getattr(self, "m_audio", None)
        if audio is not None:
            audio.menuAction().setVisible(False)
        home = getattr(self, "_menu_home_order", None)
        actions = [a for a in bar.actions() if not a.isSeparator()]
        by_name = {a.text(): a for a in actions}
        for name in ("&Image", "&Layer", "&Select", "F&ilter",
                     "&Convert", "&Mode", "&Workstation"):
            if name in by_name:
                by_name[name].setVisible(not on)
        for name in ("&Macro", "&Windows", "&Sketch", "&Part Design"):
            if name in by_name:
                by_name[name].setVisible(on)
        for action in getattr(self, "_actions_3d", []):
            action.setVisible(on)
        if not on:
            if home:
                for action in home:
                    bar.removeAction(action)
                for action in home:
                    bar.addAction(action)
            self._menu_home_order = None
            return
        if home is None:
            self._menu_home_order = list(bar.actions())
        view, tools = by_name.get("&View"), by_name.get("&Tools")
        if view is not None and tools is not None:
            bar.removeAction(view)
            bar.insertAction(tools, view)
        windows = by_name.get("&Windows")
        for name in ("&Sketch", "&Part Design"):
            action = by_name.get(name)
            if action is not None and windows is not None:
                bar.removeAction(action)
                bar.insertAction(windows, action)
        help_action = by_name.get("&Help")
        if help_action is not None:
            bar.removeAction(help_action)
            bar.addAction(help_action)

    def _action(self, menu, label, slot, shortcut=None, checkable=False, checked=False):
        act = QAction(label, self)
        if shortcut:
            act.setShortcut(QKeySequence(shortcut))
        if checkable:
            act.setCheckable(True)
            act.setChecked(checked)
            act.toggled.connect(slot)
        else:
            act.triggered.connect(slot)
        menu.addAction(act)
        return act

    # ---------- right-click menu ----------
    def _pick_canvas_color(self, img_pt, background=False):
        """Take the color under a point as the foreground or background color."""
        color = self.canvas._sample_color(img_pt)
        if background:
            self.canvas.bg_color = color
        else:
            self.canvas.brush_color = color
        self.update_swatches()
        self.status_label.setText(
            f"{'Background' if background else 'Foreground'} color set to {color}")

    def _set_clone_source(self, img_pt):
        self.canvas.clone_source = img_pt
        self.canvas.clone_offset = None
        self.status_label.setText(f"Clone source set at {img_pt}")

    def _copy_color_at(self, img_pt):
        r, g, b = self.canvas._sample_color(img_pt)
        QApplication.clipboard().setText(f"#{r:02x}{g:02x}{b:02x}")
        self.status_label.setText(f"Copied color #{r:02x}{g:02x}{b:02x}.")

    def _cancel_crop(self):
        self.canvas.selection_rect = None
        self.canvas.update()
        self.status_label.setText("Crop box removed.")

    def _clear_selection_pixels(self):
        layer = self.engine.active_layer()
        if self.engine.selection is None:
            self.status_label.setText("Make a selection first.")
            return
        if layer is None or layer.locked:
            self.status_label.setText("The layer is locked. Nothing was cleared.")
            return
        self._push_history()
        self.engine.clear_active_pixels()
        self.update_preview()
        self.status_label.setText("Cleared the selected pixels.")

    def _magic_erase_here(self, img_pt):
        self._push_history()
        self.canvas._magic_erase(img_pt)
        self.update_preview()
        self.status_label.setText("Erased the similar area.")

    def _bucket_fill_here(self, img_pt):
        self._push_history()
        self.canvas._bucket_fill(img_pt)
        self.update_preview()
        self.status_label.setText("Filled the similar area.")

    def _magic_wand_here(self, img_pt):
        self._push_history()
        self.engine.magic_wand_selection(img_pt[0], img_pt[1], tolerance=30)
        self.after_selection_change()
        self.status_label.setText("Selected the similar area.")

    def build_canvas_context_menu(self, img_pt):
        """Build the right-click menu for the picture. It follows the active tool."""
        canvas = self.canvas
        menu = QMenu(self)
        menu.setToolTipsVisible(True)
        menu.setMinimumWidth(250)
        menu.setStyleSheet(
            "QMenu::item { padding: 5px 26px 5px 26px; }"
            "QMenu::separator { height: 1px; background: #3f3f46; margin: 4px 8px; }")
        tool = canvas.active_tool
        tool_label = next((t[0] for t in DEFAULT_TOOLS if t[2] == tool),
                          tool.replace("_", " ").title())
        layer = self.engine.active_layer()
        count = len(self.engine.layers)
        index = self.engine.active_layer_idx
        has_sel = self.engine.selection is not None
        has_clip = self.clip_layer is not None or self.clip_patch is not None
        locked = layer is not None and layer.locked

        def add(target, label, slot=None, enabled=True, tip=None):
            act = QAction(label, menu)
            act.setEnabled(enabled)
            if tip:
                act.setToolTip(tip)
            if slot is not None:
                act.triggered.connect(lambda _checked=False, s=slot: s())
            target.addAction(act)
            return act

        def add_check(target, label, slot, checked, tip=None):
            act = QAction(label, menu)
            act.setCheckable(True)
            act.setChecked(bool(checked))
            if tip:
                act.setToolTip(tip)
            act.toggled.connect(slot)
            target.addAction(act)
            return act

        header = QAction(f"{tool_label}  ·  {img_pt[0]}, {img_pt[1]} px", menu)
        button = self.tool_buttons.get(tool)
        if button is not None and not button.icon().isNull():
            header.setIcon(button.icon())
        header.setEnabled(False)
        header.setToolTip("This menu changes with the active tool.")
        menu.addAction(header)
        menu.addSeparator()

        add(menu, "Undo (Ctrl+Z)", self.undo, enabled=bool(self.history),
            tip="Undo the last change")
        add(menu, "Redo (Ctrl+Shift+Z)", self.redo, enabled=bool(self.redo_stack),
            tip="Redo the last undone change")
        menu.addSeparator()

        # Clipboard and fill work the same for every tool.
        add(menu, "Copy Selection (Ctrl+C)" if has_sel else "Copy Layer (Ctrl+C)",
            lambda: self.copy_layer(), enabled=layer is not None,
            tip="Copy the selected pixels. With no selection, copy the whole layer.")
        lock_tip = "The layer is locked. Unlock it in Layer > Toggle Lock."
        if has_sel:
            add(menu, "Cut to New Layer (Ctrl+X)", self._cut_to_layer,
                enabled=not locked,
                tip=lock_tip if locked else
                "Move the selected pixels to a new layer above this one.")
        if has_clip:
            add(menu, "Paste as Layer (Ctrl+V)", self.paste_layer,
                tip="Paste the copied pixels as a new layer.")
        add(menu, "Fill Selection with Foreground (Alt+Backspace)" if has_sel
            else "Fill Layer with Foreground (Alt+Backspace)", self._fill_fg,
            enabled=layer is not None and not locked,
            tip=lock_tip if locked else
            "Fill the selection or the layer with the foreground color.")
        if has_sel:
            add(menu, "Clear Selected Pixels", self._clear_selection_pixels,
                enabled=not locked,
                tip=lock_tip if locked else "Make the selected pixels clear.")
        menu.addSeparator()

        # The active tool decides this part.
        section_mark = len(menu.actions())
        if tool == "move":
            add(menu, "Free Transform... (Ctrl+T)", self._free_transform,
                enabled=layer is not None)
            add(menu, "Flip Layer Horizontal", lambda: self._flip_layer(True),
                enabled=layer is not None)
            add(menu, "Flip Layer Vertical", lambda: self._flip_layer(False),
                enabled=layer is not None)
        elif tool in ("marquee", "ellipse", "lasso", "wand"):
            if tool == "wand":
                add(menu, "Select Similar Area Here",
                    lambda: self._magic_wand_here(img_pt),
                    tip="Select the area of similar color under this point.")
            add(menu, "Select All (Ctrl+A)", self._select_all)
            add(menu, "Deselect (Ctrl+D)", self._deselect, enabled=has_sel)
            add(menu, "Invert Selection (Ctrl+Shift+I)", self._invert_selection)
            add(menu, "Feather Selection...", self._feather_dialog, enabled=has_sel)
            add(menu, "Grow Selection", lambda: self._grow(4), enabled=has_sel)
            add(menu, "Add Mask from Selection", self._add_mask, enabled=has_sel)
            add(menu, "Crop to Selection", self._apply_crop, enabled=has_sel)
            if tool == "wand":
                add(menu, "Select Subject", self._select_subject)
        elif tool == "crop":
            box = canvas.selection_rect is not None
            add(menu, "Apply Crop (Enter)", self._apply_crop, enabled=box or has_sel)
            add(menu, "Cancel Crop", self._cancel_crop, enabled=box)
            ratio_menu = menu.addMenu("Crop Ratio")
            for label, text in (("Free", "Crop: Free"), ("1:1", "Crop: 1:1"),
                                ("4:3", "Crop: 4:3"), ("3:2", "Crop: 3:2"),
                                ("16:9", "Crop: 16:9"), ("5:4", "Crop: 5:4")):
                act = QAction(label, ratio_menu)
                act.setCheckable(True)
                act.setChecked(self.combo_crop_ratio.currentText() == text)
                act.triggered.connect(
                    lambda _checked=False, t=text: self.combo_crop_ratio.setCurrentText(t))
                ratio_menu.addAction(act)
        elif tool in self.BRUSH_TOOLS:
            if tool == "magic_eraser":
                add(menu, "Erase Similar Area Here",
                    lambda: self._magic_erase_here(img_pt),
                    tip="Erase the area of similar color under this point.")
            else:
                add(menu, "Larger Brush",
                    lambda: self.set_brush_size(canvas.brush_size + 5),
                    tip="Use a brush 5 px larger.")
                add(menu, "Smaller Brush",
                    lambda: self.set_brush_size(canvas.brush_size - 5),
                    tip="Use a brush 5 px smaller.")
                presets = menu.addMenu("Brush Presets")
                for preset_index, preset in enumerate(self.brush_presets):
                    name = str(preset[0]) if preset else f"Preset {preset_index + 1}"
                    act = QAction(name, presets)
                    act.triggered.connect(
                        lambda _checked=False, i=preset_index: self.apply_brush_preset(i))
                    presets.addAction(act)
            if tool in ("clone", "heal"):
                add(menu, "Set Clone Source Here",
                    lambda: self._set_clone_source(img_pt),
                    tip="Use this point as the clone or heal source.")
        elif tool == "text":
            add(menu, "Add Text Here...", lambda: canvas._add_text_at(img_pt))
            add(menu, "Edit Text Layer...", self.edit_text_layer,
                enabled=bool(layer is not None and layer.text_info))
        elif tool in ("pen", "freeform_pen", "path_select"):
            has_path = canvas.has_path()
            add(menu, "New Path", self.path_new,
                tip="Finish this line and start another one. The first line stays.")
            add(menu, "Finish Path", self.path_finish,
                enabled=bool(canvas.pen_nodes),
                tip="Close this path. Click again to start a new line.")
            color_act = add(menu, "Pen Color...", self._pick_pen_color,
                            tip="Choose the color for the pen fill and stroke.")
            swatch = QPixmap(14, 14)
            swatch.fill(QColor(*canvas.brush_color))
            color_act.setIcon(QIcon(swatch))
            add(menu, "Pick Pen Color Here",
                lambda: self._pick_canvas_color(img_pt),
                tip="Use this pixel's color for the pen fill and stroke.")
            add(menu, "Swap Foreground and Background", self._swap_colors)
            add(menu, "Fill Path", self.path_fill, enabled=has_path,
                tip="Fill the pen path with the pen color.")
            add(menu, "Stroke Path", self.path_stroke, enabled=has_path,
                tip="Stroke the pen path with the current brush size.")
            add(menu, "Make Selection from Path", self.path_make_selection,
                enabled=has_path)
            add(menu, "Delete Path", self.path_delete, enabled=has_path)
            add(menu, "Delete All Paths", self.path_delete_all, enabled=has_path)
            mode_menu = menu.addMenu("Pen Mode")
            for label in ("Path", "Shape", "Selection"):
                act = QAction(label, mode_menu)
                act.setCheckable(True)
                act.setChecked(self.pen_mode == label)
                act.triggered.connect(
                    lambda _checked=False, t=label: self.combo_pen_mode.setCurrentText(t))
                mode_menu.addAction(act)
        elif tool == "eyedropper":
            add(menu, "Swap Foreground and Background", self._swap_colors)
            add(menu, "Copy Color as Hex", lambda: self._copy_color_at(img_pt),
                tip="Copy this pixel's color as text, like #ff8800.")
        elif tool == "bucket":
            add(menu, "Fill Similar Area Here",
                lambda: self._bucket_fill_here(img_pt),
                tip="Fill the area of similar color under this point.")
            add(menu, "Swap Foreground and Background", self._swap_colors)
        elif tool in ("gradient", "shape"):
            add(menu, "Swap Foreground and Background", self._swap_colors)
        elif tool == "line":
            add(menu, "Thicker Line",
                lambda: self.set_brush_size(canvas.brush_size + 5))
            add(menu, "Thinner Line",
                lambda: self.set_brush_size(canvas.brush_size - 5))
            add(menu, "Swap Foreground and Background", self._swap_colors)
        elif tool in ("zoom", "pan"):
            add(menu, "Zoom In", lambda: canvas.zoom_by(1.25))
            add(menu, "Zoom Out", lambda: canvas.zoom_by(1 / 1.25))
            add(menu, "Fit on Screen (Ctrl+0)", canvas.fit_to_window)
            add(menu, "Actual Pixels (Ctrl+1)", canvas.actual_size)
            add(menu, "Reset Rotation and Pan", canvas.reset_view)
        if len(menu.actions()) > section_mark:
            menu.addSeparator()

        # These commands stay in the same place for every tool.
        sel_menu = menu.addMenu("Select")
        add(sel_menu, "All (Ctrl+A)", self._select_all)
        add(sel_menu, "Deselect (Ctrl+D)", self._deselect, enabled=has_sel)
        add(sel_menu, "Inverse (Ctrl+Shift+I)", self._invert_selection)
        sel_menu.addSeparator()
        add(sel_menu, "Feather Selection...", self._feather_dialog, enabled=has_sel)
        add(sel_menu, "Grow Selection", lambda: self._grow(4), enabled=has_sel)
        add(sel_menu, "Make Selection from Path", self.path_make_selection,
            enabled=canvas.has_path())
        sel_menu.addSeparator()
        add(sel_menu, "Add Mask from Selection", self._add_mask, enabled=has_sel)
        add(sel_menu, "Select Subject", self._select_subject)

        layer_menu = menu.addMenu("Layer")
        add(layer_menu, "New Layer (Ctrl+Shift+N)", self._create_blank_layer)
        add(layer_menu, "Duplicate Layer (Ctrl+J)", self._duplicate_layer,
            enabled=layer is not None)
        add(layer_menu, "Delete Layer", self._delete_layer, enabled=count > 1)
        layer_menu.addSeparator()
        add(layer_menu, "Bring Forward (Ctrl+])", lambda: self._move_layer(1),
            enabled=layer is not None and index < count - 1)
        add(layer_menu, "Send Backward (Ctrl+[)", lambda: self._move_layer(-1),
            enabled=layer is not None and index > 0)
        add(layer_menu, "Merge Down (Ctrl+E)", self._merge_down,
            enabled=layer is not None and index > 0)
        layer_menu.addSeparator()
        add(layer_menu, "Toggle Lock", self._toggle_lock, enabled=layer is not None)
        add(layer_menu, "Show / Hide Layer", self._toggle_layer_visibility,
            enabled=layer is not None)
        layer_menu.addSeparator()
        add(layer_menu, "Layer Style...", self.layer_style, enabled=layer is not None)
        add(layer_menu, "Edit Text...", self.edit_text_layer,
            enabled=bool(layer is not None and layer.text_info))

        view_menu = menu.addMenu("View")
        add(view_menu, "Zoom In", lambda: canvas.zoom_by(1.25))
        add(view_menu, "Zoom Out", lambda: canvas.zoom_by(1 / 1.25))
        add(view_menu, "Fit on Screen", canvas.fit_to_window)
        add(view_menu, "Actual Pixels", canvas.actual_size)
        add(view_menu, "Reset Rotation and Pan", canvas.reset_view)
        view_menu.addSeparator()
        add_check(view_menu, "Show Rulers", self._toggle_rulers, canvas.show_rulers)
        add_check(view_menu, "Show Guides", self._toggle_guides, canvas.show_guides)
        add_check(view_menu, "Show Transparency Checker", self._toggle_checker,
                  canvas.show_checker)
        add(view_menu, "Clear Guides", canvas.clear_guides)

        menu.addSeparator()
        add(menu, "Pick Foreground Color Here",
            lambda: self._pick_canvas_color(img_pt, False),
            tip="Use the color under this point as the foreground color.")
        add(menu, "Pick Background Color Here",
            lambda: self._pick_canvas_color(img_pt, True),
            tip="Use the color under this point as the background color.")
        return menu

    def show_canvas_context_menu(self, global_pos, img_pt):
        """Open the picture menu. It follows the tool that is active now."""
        if not self.engine.layers or img_pt is None:
            return
        menu = self.build_canvas_context_menu(img_pt)
        try:
            menu.exec(global_pos)
        finally:
            menu.deleteLater()

    # ---------- brush presets / pen paths ----------
    @staticmethod
    def _set_slider(slider, value):
        slider.blockSignals(True)
        slider.setValue(int(max(slider.minimum(), min(slider.maximum(), value))))
        slider.blockSignals(False)

    def apply_brush_preset(self, index):
        if index < 0 or index >= len(self.brush_presets):
            return
        preset = list(self.brush_presets[index])
        while len(preset) < 13:
            preset.append(0)
        (_name, size, hardness, opacity, spacing, scatter, mode,
         roundness, angle, taper, dual_size, dual_opacity, dual_distance) = preset[:13]
        if roundness <= 0:
            roundness = 100
        if dual_opacity <= 0:
            dual_opacity = 60
        if dual_distance <= 0:
            dual_distance = 55
        c = self.canvas
        c.brush_size = int(size)
        c.brush_hardness = float(hardness)
        c.brush_opacity = float(opacity)
        c.spacing = int(spacing)
        c.scatter = int(scatter)
        c.brush_mode = mode
        c.brush_roundness = float(roundness) / 100.0
        c.brush_angle = float(angle)
        c.taper = int(taper)
        c.dual_enabled = bool(dual_size) > 0
        c.dual_size = int(dual_size) if dual_size else 50
        c.dual_opacity = int(dual_opacity)
        c.dual_distance = int(dual_distance)
        self._set_slider(self.slider_brush, int(size))
        self._set_slider(self.slider_hardness, int(round(hardness * 100)))
        self._set_slider(self.slider_flow, int(round(opacity * 100)))
        self._set_slider(self.slider_spacing, int(spacing))
        self._set_slider(self.slider_scatter, int(scatter))
        self._set_slider(self.slider_roundness, int(roundness))
        self._set_slider(self.slider_angle, int(angle))
        self._set_slider(self.slider_taper, int(taper))
        self._set_slider(self.slider_dual_size, int(c.dual_size))
        self._set_slider(self.slider_dual_opacity, int(dual_opacity))
        self.lbl_brush_size.setText(f"Size: {int(size)}px")
        self.lbl_hardness.setText(f"Hardness: {int(round(hardness * 100))}%")
        self.lbl_flow.setText(f"Opacity: {int(round(opacity * 100))}%")
        self.lbl_spacing.setText(f"Spacing: {int(spacing)}%")
        self.lbl_scatter.setText(f"Scatter: {int(scatter)}%")
        self.lbl_roundness.setText(f"Roundness: {int(roundness)}%")
        self.lbl_angle.setText(f"Angle: {int(angle)} deg")
        self.lbl_taper.setText(f"Taper: {int(taper)}%")
        self.lbl_dual_size.setText(f"Dual size: {int(c.dual_size)}%")
        self.lbl_dual_opacity.setText(f"Dual opacity: {int(dual_opacity)}%")
        self.chk_dual.blockSignals(True)
        self.chk_dual.setChecked(c.dual_enabled)
        self.chk_dual.blockSignals(False)
        self.combo_brush_mode.blockSignals(True)
        self.combo_brush_mode.setCurrentText(mode)
        self.combo_brush_mode.blockSignals(False)
        self.status_label.setText(f"Brush preset: {preset[0]} (mode {mode})")
        c.update()

    def save_brush_preset(self):
        name, ok = QInputDialog.getText(self, "Save Brush Preset", "Preset name:",
                                        text=f"Brush {len(self.brush_presets) + 1}")
        if not ok or not name.strip():
            return
        c = self.canvas
        self.brush_presets.append([name.strip(), c.brush_size, c.brush_hardness,
                                   c.brush_opacity, c.spacing, c.scatter, c.brush_mode,
                                   int(round(c.brush_roundness * 100)), int(c.brush_angle),
                                   int(c.taper),
                                   int(c.dual_size) if c.dual_enabled else 0,
                                   int(c.dual_opacity), int(c.dual_distance)])
        self.combo_preset.blockSignals(True)
        self.combo_preset.addItem(name.strip())
        self.combo_preset.setCurrentIndex(self.combo_preset.count() - 1)
        self.combo_preset.blockSignals(False)
        self.status_label.setText(f"Saved brush preset: {name.strip()}")

    def _change_spacing(self, val):
        self.canvas.spacing = int(val)
        self.lbl_spacing.setText(f"Spacing: {int(val)}%")

    def _change_scatter(self, val):
        self.canvas.scatter = int(val)
        self.lbl_scatter.setText(f"Scatter: {int(val)}%")

    def _change_brush_mode(self, text):
        self.canvas.brush_mode = text

    def _change_roundness(self, val):
        self.canvas.brush_roundness = val / 100.0
        self.lbl_roundness.setText(f"Roundness: {val}%")

    def _change_angle(self, val):
        self.canvas.brush_angle = float(val)
        self.lbl_angle.setText(f"Angle: {val} deg")

    def _change_taper(self, val):
        self.canvas.taper = int(val)
        self.lbl_taper.setText(f"Taper: {val}%")

    def _toggle_pressure(self, checked):
        self.canvas.use_pressure = bool(checked)
        self.status_label.setText("Pen pressure is on." if checked
                                  else "Pen pressure is off. The brush keeps one size.")

    def _toggle_dual(self, checked):
        self.canvas.dual_enabled = bool(checked)

    def _change_dual_size(self, val):
        self.canvas.dual_size = int(val)
        self.lbl_dual_size.setText(f"Dual size: {val}%")

    def _change_dual_opacity(self, val):
        self.canvas.dual_opacity = int(val)
        self.lbl_dual_opacity.setText(f"Dual opacity: {val}%")

    def _change_dual_distance(self, val):
        self.canvas.dual_distance = int(val)

    def _change_pen_mode(self, text):
        self.pen_mode = text

    def _current_path_or_none(self):
        pts = self.canvas.current_path_points(closed=True)
        if len(pts) < 3:
            QMessageBox.information(self, "Path", "Draw a path with the Pen tool first.")
            return None
        return pts

    def path_make_selection(self):
        pts = self._current_path_or_none()
        if pts is None:
            return
        self._push_history()
        self.engine.set_polygon_selection(pts)
        self.after_selection_change()
        self.canvas._remove_active_path()
        self.status_label.setText("Path turned into a selection. "
                                  f"{len(self.canvas.pen_paths)} path(s) still on the picture.")

    def _path_layer_ready(self, action):
        layer = self.engine.active_layer()
        if layer is None or layer.locked:
            self.status_label.setText(f"Path not {action}. The layer is locked.")
            return False
        return True

    def path_fill(self):
        pts = self._current_path_or_none()
        if pts is None or not self._path_layer_ready("filled"):
            return
        self._push_history()
        self.canvas.fill_polygon(pts)
        self.refresh_layer_list()
        self.update_preview()
        self.canvas._remove_active_path()
        self.status_label.setText("Path filled. "
                                  f"{len(self.canvas.pen_paths)} path(s) still on the picture.")

    def path_stroke(self):
        pts = self._current_path_or_none()
        if pts is None or not self._path_layer_ready("stroked"):
            return
        self._push_history()
        self.canvas.stroke_polygon(pts, closed=True)
        self.refresh_layer_list()
        self.update_preview()
        self.canvas._remove_active_path()
        self.status_label.setText("Path stroked with the current brush size. "
                                  f"{len(self.canvas.pen_paths)} path(s) still on the picture.")

    def path_new(self):
        self.canvas.new_pen_path()

    def path_finish(self):
        self.canvas.finish_current_path(True)

    def path_delete(self):
        self.canvas._remove_active_path()
        self.status_label.setText("Path deleted. "
                                  f"{len(self.canvas.pen_paths)} path(s) left.")

    def path_delete_all(self):
        self.canvas._clear_path()
        self.status_label.setText("All pen paths deleted.")

    def _toggle_panels(self):
        dock = getattr(self, "tool_dock_widget", None)
        panel = dock if dock is not None else self.tool_scroll
        show = not panel.isVisible()
        panel.setVisible(show)
        self.right_scroll.setVisible(show)
        self.status_label.setText("Panels shown." if show
                                  else "Panels hidden. Press Tab to show them.")

    # ---------- swatches and recent colours ----------
    def _use_swatch(self, rgb):
        self.canvas.brush_color = tuple(int(c) for c in rgb)
        self.update_swatches()

    def _use_recent(self, btn):
        rgb = btn.property("rgb")
        if rgb:
            self._use_swatch(tuple(rgb))

    def _push_recent_color(self, rgb):
        if not hasattr(self, "recent_buttons"):
            return
        rgb = [int(rgb[0]), int(rgb[1]), int(rgb[2])]
        if rgb in self.recent_colors:
            self.recent_colors.remove(rgb)
        self.recent_colors.insert(0, rgb)
        self.recent_colors = self.recent_colors[:len(self.recent_buttons)]
        for i, btn in enumerate(self.recent_buttons):
            if i < len(self.recent_colors):
                c = self.recent_colors[i]
                btn.setProperty("rgb", list(c))
                btn.setStyleSheet(
                    f"background-color: rgb({c[0]}, {c[1]}, {c[2]});"
                    " border: 1px solid #3f3f46; border-radius: 3px;")
                btn.setToolTip("%02X%02X%02X" % (c[0], c[1], c[2]))
                btn.setEnabled(True)
            else:
                btn.setProperty("rgb", None)
                btn.setStyleSheet("background-color: #27272a; border: 1px dashed #3f3f46;"
                                  " border-radius: 3px;")
                btn.setToolTip("")
                btn.setEnabled(False)

    # ---------- brush extras ----------
    def _change_stab(self, val):
        self.canvas.stab_amount = int(val)
        self.lbl_stab.setText(f"Stabilizer: {val}%")

    def _change_pcurve(self, val):
        self.canvas.pressure_curve = val / 100.0
        self.lbl_pcurve.setText(f"Pressure curve: {val / 100.0:.2f}")

    # ---------- groups ----------
    def _refresh_group_controls(self):
        if not hasattr(self, "combo_group"):
            return
        names = self.engine.group_names()
        layer = self.engine.active_layer()
        self.combo_group.blockSignals(True)
        self.combo_group.clear()
        self.combo_group.addItem("No Group")
        for name in names:
            self.combo_group.addItem(name)
        current = layer.group if layer is not None and layer.group in names else "No Group"
        self.combo_group.setCurrentText(current or "No Group")
        self.combo_group.blockSignals(False)
        if hasattr(self, "chk_clip"):
            self.chk_clip.blockSignals(True)
            self.chk_clip.setChecked(bool(layer is not None and layer.clipped))
            self.chk_clip.blockSignals(False)
        info = self.engine.group_info(current) if current != "No Group" else None
        if hasattr(self, "slider_group_op"):
            self.slider_group_op.blockSignals(True)
            self.slider_group_op.setEnabled(info is not None)
            self.slider_group_op.setValue(int(round(100 * (info or {}).get("opacity", 1.0))))
            self.slider_group_op.blockSignals(False)
            self.combo_group_blend.blockSignals(True)
            self.combo_group_blend.setEnabled(info is not None)
            self.combo_group_blend.setCurrentText((info or {}).get("blend", "Normal"))
            self.combo_group_blend.blockSignals(False)

    def _change_group_opacity(self, val):
        info = self.engine.group_info(self.combo_group.currentText())
        if info is None:
            return
        info["opacity"] = max(0.0, min(1.0, val / 100.0))
        self.engine.version = getattr(self.engine, "version", 0) + 1
        self.update_preview()

    def _change_group_blend(self, text):
        info = self.engine.group_info(self.combo_group.currentText())
        if info is None:
            return
        info["blend"] = text
        self.engine.version = getattr(self.engine, "version", 0) + 1
        self.update_preview()

    def _change_crop_ratio(self, text):
        ratios = {"Crop: 1:1": (1, 1), "Crop: 4:3": (4, 3), "Crop: 3:2": (3, 2),
                  "Crop: 16:9": (16, 9), "Crop: 5:4": (5, 4)}
        self.canvas.crop_aspect = ratios.get(text)
        if self.canvas.crop_aspect:
            self._select_tool("crop")

    def _assign_group(self, text):
        layer = self.engine.active_layer()
        if layer is None:
            return
        self._push_history()
        layer.group = None if text in ("", "No Group") else text
        self.refresh_layer_list()
        self.update_preview()

    def _new_group(self):
        name, ok = QInputDialog.getText(self, "New Group", "Group name:",
                                        text=f"Group {len(self.engine.groups) + 1}")
        if not ok or not name.strip():
            return
        self._push_history()
        created = self.engine.add_group(name.strip())
        layer = self.engine.active_layer()
        if layer is not None:
            layer.group = created
        self.refresh_layer_list()
        self.update_preview()

    def _toggle_group_visible(self):
        info = self.engine.group_info(self.combo_group.currentText())
        if info is None:
            self.status_label.setText("Choose a group first.")
            return
        self._push_history()
        info["visible"] = not bool(info.get("visible", True))
        self.refresh_layer_list()
        self.update_preview()

    def _rename_group(self):
        name = self.combo_group.currentText()
        if self.engine.group_info(name) is None:
            return
        new, ok = QInputDialog.getText(self, "Rename Group", "New name:", text=name)
        if not ok or not new.strip():
            return
        self._push_history()
        self.engine.rename_group(name, new.strip())
        self.refresh_layer_list()
        self.update_preview()

    def _delete_group(self):
        name = self.combo_group.currentText()
        if self.engine.group_info(name) is None:
            return
        self._push_history()
        self.engine.delete_group(name)
        self.refresh_layer_list()
        self.update_preview()

    def _toggle_clip(self, checked):
        layer = self.engine.active_layer()
        if layer is None:
            return
        self._push_history()
        layer.clipped = bool(checked)
        self.update_preview()

    # ---------- text ----------
    def edit_text_layer(self):
        layer = self.engine.active_layer()
        if layer is None or not layer.text_info:
            QMessageBox.information(self, "Edit Text", "Select a text layer first.")
            return
        dlg = TextLayerDialog(layer.text_info, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self._push_history()
        self.engine.update_text_layer(layer, dlg.result_info())
        self.refresh_layer_list()
        self.update_preview()
        self.status_label.setText("Text layer updated.")

    # ---------- view toggles ----------
    def _toggle_rulers(self, on):
        self.canvas.show_rulers = bool(on)
        self.canvas.update()

    def _toggle_guides(self, on):
        self.canvas.show_guides = bool(on)
        self.canvas.update()

    # ---------- batch ----------
    def open_batch(self):
        BatchDialog(self).exec()

    # ---------- actions ----------
    def open_actions(self):
        dlg = getattr(self, "_actions_dialog", None)
        if dlg is None:
            dlg = ActionsDialog(self)
            self._actions_dialog = dlg
        dlg.refresh()
        dlg.show()
        dlg.raise_()

    def _record(self, step):
        if not getattr(self, "recording", False):
            return
        self.recorded_steps.append(step)
        dlg = getattr(self, "_actions_dialog", None)
        if dlg is not None:
            dlg.refresh()
        self.status_label.setText(f"Recorded {len(self.recorded_steps)} step(s).")

    def play_actions(self, steps):
        if not steps or not self.engine.layers:
            return 0
        self._push_history()
        done = 0
        for step in steps:
            op = step.get("op")
            try:
                if op == "filter":
                    self.engine.apply_filter_to_active(step.get("key", "gaussian"),
                                                       float(step.get("amount", 1.0)))
                elif op == "adjust":
                    self.engine.adjust_active_layer(step.get("kind", "auto_tone"),
                                                    **step.get("args", {}))
                elif op == "rotate":
                    self.engine.rotate_canvas(int(step.get("k", 3)))
                elif op == "flip_canvas":
                    self.engine.flip_canvas(bool(step.get("h", True)))
                elif op == "flip_layer":
                    layer = self.engine.active_layer()
                    if layer is not None:
                        axis = 1 if step.get("h", True) else 0
                        layer.rgba = np.ascontiguousarray(np.flip(layer.rgba, axis))
                        if layer.mask is not None:
                            layer.mask = np.ascontiguousarray(np.flip(layer.mask, axis))
                elif op == "trim":
                    self.engine.trim()
                else:
                    continue
                done += 1
            except Exception:
                continue
        self.after_selection_change()
        self.refresh_layer_list()
        self.update_preview()
        self.status_label.setText(f"Played {done} action step(s).")
        return done

    # ---------- autosave ----------
    def _tab_autosave_path(self, index):
        """Recovery file for one tab. Tab 1 uses the old name."""
        if index <= 0:
            return self.autosave_path
        root, ext = os.path.splitext(self.autosave_path)
        return f"{root}.tab{index}{ext or '.omp'}"

    def _autosave_entries(self):
        """One entry for each tab that has a recovery file."""
        entries = []
        for index, doc in enumerate(self.docs):
            path = self._tab_autosave_path(index)
            if os.path.exists(path):
                entries.append({"index": index, "name": doc.doc_name,
                                "file": path, "active": index == self.current_doc})
        return entries

    def _write_autosave_index(self):
        entries = self._autosave_entries()
        if not entries:
            try:
                if os.path.exists(self.autosave_meta_path):
                    os.remove(self.autosave_meta_path)
            except OSError:
                pass
            return
        with open(self.autosave_meta_path, "w", encoding="utf-8") as fh:
            json.dump({"time": time.strftime("%Y-%m-%d %H:%M:%S"),
                       "count": len(entries), "entries": entries}, fh)

    def _autosave(self):
        """Save a recovery copy of every open tab."""
        if not self.docs or not hasattr(self, "tab_bar"):
            return False
        try:
            self.docs[self.current_doc] = self._capture_doc()
        except Exception:
            pass
        wrote = False
        for index, doc in enumerate(self.docs):
            if getattr(doc, "kind", "image") == "audio":
                continue
            if doc.engine is None or not doc.engine.layers:
                continue
            path = self._tab_autosave_path(index)
            version = getattr(doc.engine, "version", 0)
            if getattr(doc, "kind", "image") == "3d" and doc.scene is not None:
                version = (version, int(getattr(doc.scene, "version", 0)))
            if doc.autosaved_version == version and os.path.exists(path):
                continue
            try:
                scene = (doc.scene.to_dict()
                         if getattr(doc, "kind", "image") == "3d" and doc.scene else None)
                doc.engine.save_project(path, scene)
                doc.autosaved_version = version
                if index == self.current_doc:
                    self._autosaved_version = version
                wrote = True
            except Exception:
                pass
        try:
            self._write_autosave_index()
        except Exception:
            return False
        if wrote:
            count = len(self._autosave_entries())
            self.status_label.setText(f"Auto-saved {count} tab(s) for recovery.")
            self._update_title()
        return wrote

    def _drop_autosave(self, index):
        """Forget the recovery copy of one tab, after a real save."""
        try:
            path = self._tab_autosave_path(index)
            if os.path.exists(path):
                os.remove(path)
            self._write_autosave_index()
        except Exception:
            pass

    def _clear_autosave(self):
        paths = [self.autosave_path, self.autosave_meta_path]
        root, ext = os.path.splitext(self.autosave_path)
        paths += glob.glob(root + ".tab*" + (ext or ".omp"))
        for path in paths:
            try:
                if os.path.exists(path):
                    os.remove(path)
            except Exception:
                pass

    def _check_recovery(self):
        """Offer the recovery copies of the last session."""
        entries = []
        when = "an earlier session"
        try:
            with open(self.autosave_meta_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            when = data.get("time", when)
            entries = [e for e in data.get("entries", [])
                       if isinstance(e, dict) and os.path.exists(e.get("file", ""))]
        except Exception:
            entries = []
        if not entries and os.path.exists(self.autosave_path):
            entries = [{"name": "Auto-saved document", "file": self.autosave_path}]
        if not entries:
            return
        if len(entries) == 1:
            head = f"Found 1 auto-saved project from {when}."
        else:
            head = f"Found {len(entries)} auto-saved projects from {when}."
        names = "\n".join("• " + str(e.get("name") or "Untitled")
                          for e in entries[:6])
        ans = QMessageBox.question(
            self, "Recover Projects",
            f"{head}\n\n{names}\n\nDo you want to open them in tabs?")
        if ans == QMessageBox.StandardButton.Yes:
            self._recover_tabs(entries)
        self._clear_autosave()

    def _recover_tabs(self, entries):
        """Open each recovery copy in its own tab."""
        reused = False
        active_index = -1
        for entry in entries:
            path = entry.get("file", "")
            if not path or not os.path.exists(path):
                continue
            if not reused and not self._dirty:
                reused = True
            else:
                self.add_tab()
            self._load_project_file(path, quiet=True,
                                    doc_name=entry.get("name") or "Untitled")
            self.docs[self.current_doc] = self._capture_doc()
            self.docs[self.current_doc].dirty = False
            self._dirty = False
            if entry.get("active"):
                active_index = self.current_doc
        if 0 <= active_index < self.tab_bar.count():
            self.tab_bar.setCurrentIndex(active_index)
        self._sync_tab_name()
        self._update_title()
        self.status_label.setText(f"Recovered {self.tab_bar.count()} tab(s).")

    # ---------- recent files ----------
    def _load_recent(self):
        try:
            with open(self.recent_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, list):
                return [str(p) for p in data if isinstance(p, str)][:8]
        except Exception:
            pass
        return []

    def _save_recent(self):
        try:
            with open(self.recent_path, "w", encoding="utf-8") as fh:
                json.dump(self.recent_files[:8], fh)
        except Exception:
            pass

    def _add_recent(self, path):
        path = os.path.abspath(path)
        self.recent_files = [path] + [p for p in self.recent_files if p != path]
        self.recent_files = self.recent_files[:8]
        self._save_recent()
        self._refresh_recent_menu()

    def _refresh_recent_menu(self):
        menu = getattr(self, "m_recent", None)
        if menu is None:
            return
        menu.clear()
        live = [p for p in self.recent_files if os.path.exists(p)]
        if live != self.recent_files:
            self.recent_files = live
        if not self.recent_files:
            empty = menu.addAction("No recent files")
            empty.setEnabled(False)
            return
        for path in self.recent_files:
            act = menu.addAction(os.path.basename(path))
            act.setToolTip(path)
            act.triggered.connect(lambda checked=False, p=path: self._open_recent(p))
        menu.addSeparator()
        menu.addAction("Clear Recent").triggered.connect(self._clear_recent)

    def _clear_recent(self):
        self.recent_files = []
        self._save_recent()
        self._refresh_recent_menu()
        self.status_label.setText("Recent file list cleared.")

    def _open_recent(self, path):
        if not os.path.exists(path):
            QMessageBox.warning(self, "Open Recent", f"File not found:\n{path}")
            self._refresh_recent_menu()
            return
        self.open_path(path)

    def open_path(self, path):
        """Open an image, a PSD or a project by path."""
        if not path or not os.path.isfile(path):
            return False
        if path.lower().endswith(".omp"):
            self._load_project_file(path)
            return True
        if path.lower().endswith((".stl", ".obj")):
            return self.open_3d_object(path)
        try:
            self.engine.load_base_image(path)
            self.engine.params = dict(DEFAULT_PARAMS)
            self._doc_name = os.path.basename(path)
            self.history = []
            self.redo_stack = []
            self.canvas._clear_path()
            self._push_history()
            self._sync_controls()
            self.refresh_layer_list()
            self.after_selection_change()
            self.update_preview()
            self.canvas.fit_to_window()
            self._add_recent(path)
            layers = len(self.engine.layers)
            self.status_label.setText(
                f"Opened {os.path.basename(path)} with {layers} layer(s).")
            return True
        except Exception as e:
            QMessageBox.critical(self, "Load Error", f"Could not open file:\n{e}")
            return False

    def pen_delete_point(self):
        """Delete the selected pen point, or the last one when none is selected."""
        c = self.canvas
        idx = c.pen_selected
        if idx is None and c.pen_nodes:
            idx = len(c.pen_nodes) - 1
        if idx is None:
            self.status_label.setText("Pen: no point to delete. Draw a path first.")
            return
        c.pen_delete_node(idx)

    # ---------- workstation: tool layout ----------
    def _load_tool_layout(self):
        """Read the saved tool order and the hidden tools."""
        keys = [t[2] for t in DEFAULT_TOOLS]
        order = None
        hidden = []
        place = "left"
        auto_update = True
        performance = DEFAULT_PERFORMANCE
        gpu_colour = True
        try:
            with open(self.tools_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            order = data.get("order")
            hidden = data.get("hidden") or []
            place = data.get("place") or "left"
            auto_update = bool(data.get("auto_update", True))
            performance = str(data.get("performance") or DEFAULT_PERFORMANCE)
            gpu_colour = bool(data.get("gpu_colour", True))
        except Exception:
            pass
        if not isinstance(order, list):
            order = list(keys)
        order = [k for k in order if k in keys]
        order += [k for k in keys if k not in order]
        self.tool_order = order
        self.tool_hidden = {k for k in hidden if k in keys}
        self.tool_place = place if place in ("left", "right", "bottom", "float") else "left"
        self.auto_update = auto_update
        self.performance = (performance if performance in PERFORMANCE_LABELS
                            else DEFAULT_PERFORMANCE)
        GPU_COLOUR_ON["on"] = bool(gpu_colour)

    def _save_tool_layout(self):
        try:
            with open(self.tools_path, "w", encoding="utf-8") as f:
                json.dump({"order": list(self.tool_order),
                           "hidden": sorted(self.tool_hidden),
                           "place": getattr(self, "tool_place", "left"),
                           "auto_update": bool(getattr(self, "auto_update", True)),
                           "performance": getattr(self, "performance",
                                                 DEFAULT_PERFORMANCE),
                           "gpu_colour": bool(GPU_COLOUR_ON["on"])},
                          f, indent=1)
        except Exception:
            pass

    def _set_auto_update(self, checked):
        """Turn the update check at start on or off, and keep the choice."""
        self.auto_update = bool(checked)
        self._save_tool_layout()
        if self.auto_update:
            self.status_label.setText(
                "The app checks for an update each time it opens.")
        else:
            self.status_label.setText(
                "The app no longer checks for an update by itself. "
                "Use Help > Check for Updates.")

    def _fit_to_screen(self):
        """Keep the window inside the screen, for small laptops."""
        screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        width = min(self.width(), max(760, area.width() - 40))
        height = min(self.height(), max(520, area.height() - 60))
        self.resize(width, height)
        self.move(area.x() + max(0, (area.width() - width) // 2),
                  area.y() + max(0, (area.height() - height) // 2))

    def _tool_available_width(self):
        scroll = getattr(self, "tool_scroll", None)
        if scroll is None:
            return 0
        return max(0, int(scroll.viewport().width()))

    def _apply_tool_layout(self):
        """Put the tool buttons in the saved order.

        Short names go two in a row when the panel is wide enough;
        a long name keeps the full width so its text is not cut.
        """
        layout = getattr(self, "tool_buttons_layout", None)
        if layout is None:
            return
        for key, btn in self.tool_buttons.items():
            layout.removeWidget(btn)
            btn.setVisible(key not in self.tool_hidden)
        available = self._tool_available_width()
        self._tool_last_width = available
        spacing = layout.spacing() if layout.spacing() >= 0 else 3
        side = getattr(self, "tool_place", "left") in ("left", "right")
        if side:
            cols = 2 if available >= 120 else 1
        else:
            cols = max(1, int(getattr(self, "tool_cols", 1)))
        half = (available - spacing) / 2.0
        if available < 120:
            half = 0.0
        half -= 2
        visible = [self.tool_buttons[key] for key in self.tool_order
                   if key in self.tool_buttons and key not in self.tool_hidden]
        if cols < 2 or half <= 0:
            for row, btn in enumerate(visible):
                layout.addWidget(btn, row, 0, 1, cols)
            return
        if cols != 2:
            # Bottom panel: a plain grid of equal cells.
            for index, btn in enumerate(visible):
                layout.addWidget(btn, index // cols, index % cols)
            return
        # Freeform Pen has a long name: give it its own row at the bottom,
        # so the panel can be narrower.
        bottom = self.tool_buttons.get("freeform_pen")
        if bottom is not None and "freeform_pen" in self.tool_hidden:
            bottom = None
        if bottom is not None:
            visible = [btn for btn in visible if btn is not bottom]
        # A row holds two short names, or one long name at full width.
        row = 0
        i = 0
        while i < len(visible):
            first = visible[i]
            second = visible[i + 1] if i + 1 < len(visible) else None
            if (second is not None and first.sizeHint().width() <= half
                    and second.sizeHint().width() <= half):
                layout.addWidget(first, row, 0)
                layout.addWidget(second, row, 1)
                i += 2
            else:
                layout.addWidget(first, row, 0, 1, cols)
                i += 1
            row += 1
        if bottom is not None:
            layout.addWidget(bottom, row, 0, 1, cols)

    def _maybe_relayout_tools(self):
        """Re-check the tool grid when the tool panel changes width."""
        if abs(self._tool_available_width() - self._tool_last_width) < 2:
            return
        self._apply_tool_layout()

    def eventFilter(self, obj, event):
        thumbs = getattr(self, "thumb_buttons", None)
        if thumbs and obj in thumbs:
            handled = self._strip_event(obj, event)
            if handled is not None:
                return handled
        if (event.type() == QEvent.Type.KeyPress and self.strip_move_mode
                and event.key() == Qt.Key.Key_Escape):
            self._strip_exit_move()
            return True
        scroll = getattr(self, "tool_scroll", None)
        if (event.type() == QEvent.Type.Resize and scroll is not None
                and obj is scroll.viewport()):
            self._maybe_relayout_tools()
        return super().eventFilter(obj, event)

    def _sync_place_actions(self):
        actions = getattr(self, "place_actions", None)
        if not actions:
            return
        act = actions.get(getattr(self, "tool_place", "left"))
        if act is not None:
            act.setChecked(True)

    def _apply_tool_placement(self, place, save=True):
        """Put the tool panel on the left, right or bottom, or float it."""
        if place not in ("left", "right", "bottom", "float"):
            place = "left"
        self.tool_place = place
        self.tool_cols = 6 if place == "bottom" else 1
        dock = getattr(self, "tool_dock_widget", None)
        if dock is not None:
            self._apply_tool_layout()
            dock.setMaximumHeight(340 if place == "bottom" else 16777215)
            if place == "float":
                dock.setFloating(True)
                dock.resize(270, 640)
            else:
                dock.setFloating(False)
                area = {"left": Qt.DockWidgetArea.LeftDockWidgetArea,
                        "right": Qt.DockWidgetArea.RightDockWidgetArea,
                        "bottom": Qt.DockWidgetArea.BottomDockWidgetArea}[place]
                self.addDockWidget(area, dock)
            dock.show()
            QTimer.singleShot(0, self._apply_tool_layout)
        self._sync_place_actions()
        if save:
            self._save_tool_layout()
        label = {"left": "left side", "right": "right side",
                 "bottom": "bottom", "float": "floating window"}[place]
        if hasattr(self, "status_label"):
            self.status_label.setText(f"Tool panel moved to the {label}.")

    def open_tool_layout(self):
        dlg = ToolOrderDialog(self)
        if not dlg.exec():
            return
        order, hidden = dlg.result_layout()
        self.tool_order = order
        self.tool_hidden = set(hidden)
        self._apply_tool_layout()
        self._save_tool_layout()
        self.status_label.setText("Tool layout saved.")

    def reset_tool_layout(self):
        self.tool_order = [t[2] for t in DEFAULT_TOOLS]
        self.tool_hidden = set()
        self._apply_tool_placement("left", save=False)
        self._save_tool_layout()
        self.status_label.setText("Tool layout is back to the default order, on the left.")

    # ---------- video frames ----------
    def open_video_frames(self):
        """Open a video and edit it one frame at a time."""
        path, _ = QFileDialog.getOpenFileName(self, "Open Video for Frame Editing", "",
                                              VIDEO_INPUT_FILTER)
        if not path:
            return
        try:
            src = VideoSource(path)
        except Exception as exc:
            QMessageBox.critical(self, "Video", f"Could not open the video:\n{exc}")
            return
        self._close_video()
        self.video = src
        self.frame_mode = "video"
        self.frame_items = [("src", i) for i in range(max(1, src.count))]
        self.video_fps.setValue(min(120.0, max(1.0, src.fps)))
        self.video_slider.setRange(0, max(0, src.count - 1))
        self.video_panel.setVisible(True)
        self._video_show_frame(0)
        self.status_label.setText(
            f"Video mode: {os.path.basename(path)} — {src.count} frames at {src.fps:.0f} fps."
            " Edit the frame, then press Next.")

    def open_animation(self):
        """Open an animated picture or a video and edit it one frame at a time."""
        path, _ = QFileDialog.getOpenFileName(
            self, "Open Animation", "",
            "Animations and videos (*.gif *.webp *.apng *.png *.mp4 *.mov *.avi "
            "*.mkv *.webm *.m4v *.mpg *.mpeg *.wmv);;Animated images (*.gif *.webp *.apng "
            "*.png);;Videos (*.mp4 *.mov *.avi *.mkv *.webm *.m4v *.mpg *.mpeg *.wmv);;"
            "All Files (*)")
        if not path:
            return
        try:
            if os.path.splitext(path)[1].lower() in VIDEO_EXTS:
                src = VideoSource(path)
            else:
                src = AnimationSource(path)
        except Exception as exc:
            QMessageBox.critical(self, "Animation", f"Could not open the animation:\n{exc}")
            return
        self._close_video()
        self.anim = src
        found_ext = os.path.splitext(path)[1].lower().lstrip(".")
        self.anim_export_type = found_ext if found_ext in ANIMATION_TYPE_LABELS else "gif"
        self.frame_mode = "animation"
        self.frame_items = [("src", i) for i in range(max(1, src.count))]
        self.video_fps.setValue(min(60.0, max(1.0, src.fps)))
        self.video_slider.setRange(0, max(0, src.count - 1))
        self.video_panel.setVisible(True)
        self._video_show_frame(0)
        self.status_label.setText(
            f"Animation mode: {os.path.basename(path)} — {src.count} frames. "
            "Edit the frame, then press Next. Export writes a new GIF.")

    def new_animation(self):
        """Start a new, empty animation."""
        cw, ch = self.engine.canvas_size or (1280, 800)
        dlg = NewAnimationDialog(cw, ch, self)
        if not dlg.exec():
            return
        width, height, count, fps, transparent, kind = dlg.result_values()
        self.add_tab()  # A new animation gets its own tab.
        self._close_video()
        self.anim = AnimationSource.blank(width, height, count, fps, transparent)
        self.anim_export_type = kind
        self.frame_mode = "animation"
        self.frame_items = [("src", i) for i in range(max(1, count))]
        self.video_fps.setValue(min(60.0, max(1.0, fps)))
        self.video_slider.setRange(0, max(0, count - 1))
        self.video_panel.setVisible(True)
        self._video_show_frame(0)
        self.status_label.setText(
            f"New animation: {width} x {height}, {count} frames at {fps:.1f} fps "
            f"(.{kind}). Paint on the frame, then press Next.")
        self._sync_tab_name()

    def close_video_frames(self):
        self._close_video()
        self.status_label.setText("Frame mode closed.")

    def _close_video(self):
        self.stop_play()
        if getattr(self, "strip_move_mode", False):
            self._strip_exit_move()
        if self.video is not None:
            self.video.close()
        if self.anim is not None:
            self.anim.close()
        self.video = None
        self.anim = None
        self.frame_mode = None
        self.frame_items = []
        self._thumb_cache = {}
        self._thumb_source = None
        self._video_frame_version = -1
        if getattr(self, "canvas", None) is not None:
            self.canvas.onion_pixmaps = []
        if hasattr(self, "video_panel"):
            self.video_panel.setVisible(False)

    def _frame_source(self):
        """The video or animation that the frame bar is working on."""
        return self.video if self.video is not None else self.anim

    def _update_onion(self):
        """Draw the frames around this one, faint, over this picture."""
        canvas = getattr(self, "canvas", None)
        if canvas is None:
            return
        canvas.onion_pixmaps = []
        combo = getattr(self, "onion_combo", None)
        mode = combo.currentData() if combo is not None else "off"
        if (mode in (None, "off") or self._frame_source() is None
                or not self.frame_items):
            canvas.update()
            return
        here = self._frame_rgb_at(self.video_index)
        steps = (-1,) if mode == "before" else (-1, 1)
        tinted = mode == "tint"
        parts = []
        for step in steps:
            other = self.video_index + step
            if not 0 <= other < self._frame_count():
                continue
            ghost = self._frame_rgb_at(other)
            if ghost is None:
                continue
            if here is not None and here.shape == ghost.shape:
                # Keep the neighbour only where it differs from this frame.
                diff = np.abs(ghost.astype(np.int16) - here.astype(np.int16)).max(axis=2)
                mask = np.clip((diff.astype(np.float32) - 8.0) / 24.0, 0.0, 1.0)
            else:
                mask = np.ones(ghost.shape[:2], np.float32)
            tint = None
            if tinted:
                # Red for the frame before, green for the frame after.
                tint = (232, 64, 64) if step < 0 else (64, 208, 112)
            parts.append((ghost.astype(np.float32), mask, tint))
        if not parts:
            canvas.update()
            return
        h, w = parts[0][0].shape[:2]
        colour = parts[0][0].copy()
        if parts[0][2] is not None:
            colour[:] = parts[0][2]
        alpha = parts[0][1].copy()
        if len(parts) > 1:
            # Take the stronger mark of the two neighbours, not both at once.
            stronger = parts[1][1] > alpha
            nxt = parts[1][0] if parts[1][2] is None else np.full_like(parts[1][0], parts[1][2])
            colour[stronger] = nxt[stronger]
            alpha = np.maximum(alpha, parts[1][1])
        rgba = np.empty((h, w, 4), np.uint8)
        rgba[:, :, :3] = np.clip(colour, 0, 255).astype(np.uint8)
        rgba[:, :, 3] = (alpha * 255.0).astype(np.uint8)
        qimg = QImage(rgba.data, w, h, 4 * w, QImage.Format.Format_RGBA8888).copy()
        canvas.onion_pixmaps.append((QPixmap.fromImage(qimg), 0.4))
        canvas.update()

    def _frame_count(self):
        return len(self.frame_items)

    def _frame_rgba_at(self, index):
        """RGBA picture of a frame slot. Slots hold a file frame or a new picture."""
        if index < 0 or index >= len(self.frame_items):
            return None
        kind, value = self.frame_items[index]
        if kind == "img":
            rgba = np.ones(value.shape[:2] + (4,), np.float32)
            rgba[:, :, :3] = value.astype(np.float32) / 255.0
            return rgba
        src = self._frame_source()
        if src is None:
            return None
        return src.frame_rgba(int(value))

    def _frame_rgb_at(self, index):
        """uint8 RGB picture of a frame slot."""
        if index < 0 or index >= len(self.frame_items):
            return None
        kind, value = self.frame_items[index]
        if kind == "img":
            return value
        rgba = self._frame_rgba_at(index)
        if rgba is None:
            return None
        return np.clip(rgba[:, :, :3] * 255.0, 0, 255).astype(np.uint8)

    def _video_show_frame(self, index):
        """Put one frame on the canvas as its own picture."""
        src = self._frame_source()
        if src is None or not self.frame_items:
            return
        last = max(0, self._frame_count() - 1)
        index = max(0, min(last, int(index)))
        rgba = self._frame_rgba_at(index)
        if rgba is None:
            self.status_label.setText("Could not read that frame.")
            return
        self.video_index = index
        h, w = rgba.shape[:2]
        self.engine.canvas_size = (w, h)
        self.engine.layers = [Layer(f"Frame {index + 1}", rgba)]
        self.engine.active_layer_idx = 0
        self.engine.selection = None
        self.history = []
        self.redo_stack = []
        self._doc_name = f"{os.path.basename(getattr(src, 'path', '') or 'Animation')} frame {index + 1}"
        self._video_frame_version = getattr(self.engine, "version", 0)
        self._sync_controls()
        self.refresh_layer_list()
        self.after_selection_change()
        self.update_preview(0)
        self.canvas.fit_to_window()
        self._video_slider_guard = True
        self.video_slider.setValue(index)
        self._video_slider_guard = False
        self.video_label.setText(f"Frame {index + 1} / {self._frame_count()}")
        self.video_panel.setVisible(True)
        self._update_filmstrip()
        self._update_onion()

    def video_step(self, step):
        """Move to another frame. The edit stays with the frame you leave."""
        if self._frame_source() is None:
            return
        self.stop_play()
        self._video_keep()
        self._video_show_frame(self.video_index + int(step))

    def toggle_play(self):
        """Play the frames at the frame rate, or stop the playback."""
        if self._frame_source() is None or not self.frame_items:
            return
        if self.play_timer.isActive():
            self.stop_play()
            return
        fps = float(self.video_fps.value()) or 12.0
        fps = max(1.0, min(60.0, fps))
        self._video_keep()
        self.play_timer.start(max(16, int(round(1000.0 / fps))))
        self.btn_video_play.setText("Stop")
        self.btn_video_play.setToolTip("Stop the playback")
        self.status_label.setText(f"Playing {self._frame_count()} frames at {fps:.2f} fps.")

    def stop_play(self):
        timer = getattr(self, "play_timer", None)
        if timer is not None and timer.isActive():
            timer.stop()
        if getattr(self, "btn_video_play", None) is not None:
            self.btn_video_play.setText("Play")
            self.btn_video_play.setToolTip("Play the frames at this frame rate")

    def _play_next(self):
        """Show the next frame while playing."""
        if self._frame_source() is None or not self.frame_items:
            self.stop_play()
            return
        nxt = self.video_index + 1
        if nxt >= self._frame_count():
            nxt = 0
        self._video_keep()
        self._video_show_frame(nxt)

    def _video_seek(self, value):
        if self._frame_source() is None or self._video_slider_guard:
            return
        if int(value) == self.video_index:
            return
        self.stop_play()
        self._video_keep()
        self._video_show_frame(int(value))

    def _frame_thumb(self, index):
        """Small picture of one frame, kept for the film strip."""
        if self._frame_source() is None or index < 0 or index >= self._frame_count():
            return None
        cached = self._thumb_cache.get(index)
        if cached is not None:
            return cached
        arr = self._frame_rgb_at(index)
        if arr is None:
            return None
        pix = self._numpy_to_pixmap(np.ascontiguousarray(arr))
        pix = pix.scaled(80, 54, Qt.AspectRatioMode.KeepAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
        self._thumb_cache[index] = pix
        return pix

    def _update_filmstrip(self):
        """Show the frames around the current one, current frame in the middle."""
        src = self._frame_source()
        if src is None or not getattr(self, "thumb_buttons", None):
            return
        if self._thumb_source is not src or self._thumb_count != self._frame_count():
            self._thumb_cache = {}
            self._thumb_source = src
            self._thumb_count = self._frame_count()
        centre = len(self.thumb_buttons) // 2
        for slot, thumb in enumerate(self.thumb_buttons):
            index = self.video_index - centre + slot
            inside = 0 <= index < self._frame_count()
            pix = self._frame_thumb(index) if inside else None
            thumb.setProperty("base_pix", pix if pix is not None else QPixmap())
            if not self.strip_move_mode:
                thumb.setIcon(QIcon(pix) if pix is not None else QIcon())
            thumb.setEnabled(inside)
            thumb.setChecked(index == self.video_index)
            thumb.setToolTip(f"Frame {index + 1}" if inside else "")
        self._strip_refresh_selection()

    def _filmstrip_pick(self, slot):
        """Jump to the frame shown in that film strip slot."""
        src = self._frame_source()
        if src is None:
            return
        centre = len(self.thumb_buttons) // 2
        target = self.video_index - centre + slot
        if target < 0 or target >= self._frame_count() or target == self.video_index:
            return
        self.stop_play()
        self._video_keep()
        self._video_show_frame(target)

    def _slot_to_frame(self, slot):
        """Frame shown in a strip slot, or None if the slot is empty."""
        if slot is None or slot < 0 or not self.thumb_buttons:
            return None
        centre = len(self.thumb_buttons) // 2
        index = self.video_index - centre + slot
        if 0 <= index < self._frame_count():
            return index
        return None

    def _strip_slot_at_global(self, here):
        """Strip slot that covers one screen point, or -1."""
        for slot, thumb in enumerate(getattr(self, "thumb_buttons", [])):
            if thumb.isVisible() and thumb.rect().contains(thumb.mapFromGlobal(here)):
                return slot
        return -1

    def _strip_event(self, thumb, event):
        """Press, hold and drag on a film strip frame. None means: let it pass."""
        kind = event.type()
        if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            slot = self.thumb_buttons.index(thumb)
            index = self._slot_to_frame(slot)
            if index is None:
                return None
            self._strip_slot = slot
            self._strip_anchor = index
            self._strip_press_global = event.globalPosition().toPoint()
            self.strip_drag = False
            self._strip_from_selected = (self.strip_move_mode
                                         and index in self.strip_sel)
            if not self.strip_move_mode:
                self.hold_timer.start()
            return True if self.strip_move_mode else None
        if kind == QEvent.Type.MouseMove and self._strip_press_global is not None:
            if not self.strip_move_mode:
                self.hold_timer.stop()
                return None
            here = event.globalPosition().toPoint()
            if (here - self._strip_press_global).manhattanLength() >= 10:
                self.strip_drag = True
            if self.strip_drag and not self._strip_from_selected:
                target = self._slot_to_frame(self._strip_slot_at_global(here))
                if target is not None and self._strip_anchor is not None:
                    low, high = sorted((self._strip_anchor, target))
                    self.strip_sel = set(range(low, high + 1))
                    self._strip_refresh_selection()
            elif self.strip_drag:
                # The chosen frames follow the mouse until they are dropped.
                self._strip_carry(here)
            return True
        if kind == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            self.hold_timer.stop()
            pressed = self._strip_slot
            dragged = self.strip_drag
            just_held = getattr(self, "_strip_just_held", False)
            self._strip_just_held = False
            self._strip_press_global = None
            self.strip_drag = False
            if not self.strip_move_mode:
                return None
            slot = self._strip_slot_at_global(event.globalPosition().toPoint())
            self._strip_drop_carry()
            if dragged and self._strip_from_selected and slot >= 0:
                self._strip_reorder(self._slot_to_frame(slot))
            elif not dragged and not just_held:
                index = self._slot_to_frame(pressed)
                if index is not None:
                    if index in self.strip_sel:
                        self.strip_sel.discard(index)
                    else:
                        self.strip_sel.add(index)
                    self._strip_refresh_selection()
                    if not self.strip_sel:
                        self._strip_exit_move()
            return True
        return None

    def _strip_enter_move(self):
        """After a long press: moving mode with a small shake."""
        self.hold_timer.stop()
        if self._frame_source() is None or not self.frame_items:
            return
        self.stop_play()
        self.strip_move_mode = True
        self._strip_just_held = True
        index = self._slot_to_frame(self._strip_slot)
        if index is not None:
            self.strip_sel = {index}
        self._strip_anchor = index
        self._strip_refresh_selection()
        self.shake_timer.start()
        # Escape leaves moving mode while it is on.
        self._esc_shortcut = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        self._esc_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._esc_shortcut.activated.connect(self._strip_exit_move)
        self.status_label.setText(
            "Move mode: drag a chosen frame to move it, drag over other frames to pick more, "
            "Esc to stop.")

    def _strip_exit_move(self):
        self.hold_timer.stop()
        self.shake_timer.stop()
        self._strip_drop_carry()
        shortcut = getattr(self, "_esc_shortcut", None)
        if shortcut is not None:
            shortcut.setEnabled(False)
            shortcut.deleteLater()
            self._esc_shortcut = None
        self.strip_move_mode = False
        self.strip_sel = set()
        self.strip_drag = False
        self._strip_press_global = None
        self._strip_refresh_selection()
        self._update_filmstrip()

    def _shake_tick(self):
        """Nudge the frame pictures a little, so moving mode is easy to see."""
        if not self.strip_move_mode:
            self.shake_timer.stop()
            return
        self._shake_phase = 1 - self._shake_phase
        turn = QTransform().rotate(1.5 if self._shake_phase else -1.5)
        for thumb in self.thumb_buttons:
            base = thumb.property("base_pix")
            if isinstance(base, QPixmap) and not base.isNull():
                thumb.setIcon(QIcon(base.transformed(
                    turn, Qt.TransformationMode.SmoothTransformation)))
            else:
                thumb.setIcon(QIcon())

    def _strip_carry_pixmap(self, index):
        """Picture of the frames being carried, with a count for groups."""
        base = self._frame_thumb(index)
        canvas = QPixmap(92, 68)
        canvas.fill(QColor(24, 24, 27, 230))
        painter = QPainter(canvas)
        painter.setPen(QPen(QColor("#f59e0b"), 2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(1, 1, 89, 65)
        if base is not None:
            small = base.scaled(82, 56, Qt.AspectRatioMode.KeepAspectRatio,
                                Qt.TransformationMode.SmoothTransformation)
            painter.drawPixmap((92 - small.width()) // 2, (68 - small.height()) // 2, small)
        count = len(self.strip_sel)
        if count > 1:
            painter.setBrush(QColor("#2563eb"))
            painter.setPen(QPen(QColor("#ffffff"), 1))
            painter.drawEllipse(66, 42, 22, 20)
            painter.setPen(QColor("#ffffff"))
            painter.drawText(QRect(66, 42, 22, 20), Qt.AlignmentFlag.AlignCenter, str(count))
        painter.end()
        return canvas

    def _strip_carry(self, global_pos):
        """Move the floating picture of the chosen frames to the mouse."""
        index = self._strip_anchor
        if index is None or index >= self._frame_count():
            index = min(self.strip_sel) if self.strip_sel else None
        if index is None:
            return
        if self.drag_ghost is None:
            self.drag_ghost = QLabel(self)
            self.drag_ghost.setAttribute(
                Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            self.drag_ghost.setFixedSize(92, 68)
        self.drag_ghost.setPixmap(self._strip_carry_pixmap(index))
        spot = self.mapFromGlobal(global_pos)
        self.drag_ghost.move(spot.x() - 46, spot.y() - 40)
        self.drag_ghost.show()
        self.drag_ghost.raise_()
        self._strip_drop_marker(self._strip_slot_at_global(global_pos))

    def _strip_drop_marker(self, slot):
        """Mark the slot where the frames will land."""
        if slot == getattr(self, "_drop_slot", -1):
            return
        self._drop_slot = slot
        self._strip_refresh_selection()
        if 0 <= slot < len(self.thumb_buttons):
            self.thumb_buttons[slot].setStyleSheet(
                "QPushButton { border: 2px dashed #2563eb; background: #1e3a8a; }")

    def _strip_drop_carry(self):
        """Put the carried picture away after the drop."""
        if self.drag_ghost is not None:
            self.drag_ghost.hide()
            self.drag_ghost.deleteLater()
            self.drag_ghost = None
        self._drop_slot = -1
        self._strip_refresh_selection()

    def _strip_refresh_selection(self):
        centre = len(getattr(self, "thumb_buttons", [])) // 2
        for slot, thumb in enumerate(getattr(self, "thumb_buttons", [])):
            index = self.video_index - centre + slot
            chosen = self.strip_move_mode and index in self.strip_sel
            thumb.setStyleSheet("QPushButton { border: 2px solid #f59e0b; }" if chosen else "")

    def _strip_reorder(self, target):
        """Put the chosen frames where the cursor is."""
        sel = sorted(i for i in self.strip_sel if 0 <= i < self._frame_count())
        if not sel or target is None:
            return
        if len(sel) == 1 and sel[0] == target:
            return
        self.stop_play()
        self._video_keep()
        moving = [self.frame_items[i] for i in sel]
        chosen = set(sel)
        rest = [item for i, item in enumerate(self.frame_items) if i not in chosen]
        at = target - sum(1 for i in sel if i < target)
        at = max(0, min(at, len(rest)))
        first = at
        for item in moving:
            rest.insert(at, item)
            at += 1
        self.frame_items = rest
        self._thumb_cache = {}
        self._thumb_count = -1
        self.video_slider.setRange(0, max(0, self._frame_count() - 1))
        self._video_show_frame(first)
        self.strip_sel = set(range(first, first + len(moving)))
        self._strip_refresh_selection()
        self.status_label.setText(
            f"Moved {len(moving)} frame(s) to position {first + 1} of {self._frame_count()}.")

    def _filmstrip_menu(self, slot, pos):
        """Right-click menu for one frame in the film strip."""
        if self._frame_source() is None:
            return
        centre = len(self.thumb_buttons) // 2
        index = self.video_index - centre + slot
        if index < 0 or index >= self._frame_count():
            return
        menu = self._frame_menu(index)
        menu.exec(self.thumb_buttons[slot].mapToGlobal(pos))
        menu.deleteLater()

    def _frame_menu(self, index):
        """The actions offered for one frame."""
        menu = QMenu(self)
        edit = menu.addAction("Edit This Frame")
        edit.triggered.connect(lambda: self._filmstrip_edit(index))
        copy = menu.addAction("Copy This Frame After It")
        copy.triggered.connect(lambda: self._frame_duplicate(index))
        blank = menu.addAction("Insert Blank Frame After")
        blank.triggered.connect(lambda: self._frame_insert_after(index))
        remove = menu.addAction("Delete This Frame")
        remove.triggered.connect(lambda: self._frame_delete(index))
        menu.addSeparator()
        info = menu.addAction("Frame Info...")
        info.triggered.connect(lambda: self._show_frame_info(index))
        return menu

    def _filmstrip_edit(self, index):
        """Put that frame on the canvas so it can be changed."""
        if self._frame_source() is None or not 0 <= index < self._frame_count():
            return
        self.stop_play()
        if index != self.video_index:
            self._video_keep()
            self._video_show_frame(index)
        self.status_label.setText(
            f"Editing frame {index + 1} of {self._frame_count()}.")

    def _frame_picture(self, index):
        """uint8 RGB picture of a frame, with the canvas edit if it is that frame."""
        if index == self.video_index and getattr(self.engine, "version", 0) != self._video_frame_version:
            self._video_keep()
            return self._video_capture()
        return self._frame_rgb_at(index)

    def _frame_duplicate(self, index):
        """Copy one frame and put the copy right after it."""
        if self._frame_source() is None or not 0 <= index < self._frame_count():
            return
        self.stop_play()
        arr = self._frame_picture(index)
        if arr is None:
            return
        at = index + 1
        self.frame_items.insert(at, ("img", np.ascontiguousarray(np.array(arr, copy=True))))
        self._after_frames_change(at, f"Copied frame {index + 1}.")

    def _frame_insert_after(self, index):
        """Put a plain white frame after one frame."""
        if self._frame_source() is None or not 0 <= index < self._frame_count():
            return
        w, h = self.engine.canvas_size or (0, 0)
        if not w or not h:
            return
        self.stop_play()
        self._video_keep()
        blank = np.full((h, w, 3), 255, np.uint8)
        at = index + 1
        self.frame_items.insert(at, ("img", blank))
        self._after_frames_change(at, f"Added a frame after {index + 1}.")

    def _frame_delete(self, index):
        """Remove one frame from the animation or video."""
        if self._frame_source() is None or not 0 <= index < self._frame_count():
            return
        if self._frame_count() <= 1:
            QMessageBox.information(
                self, "Frames", "An animation must keep at least one frame.")
            return
        ans = QMessageBox.question(
            self, "Delete Frame",
            f"Delete frame {index + 1} of {self._frame_count()}?")
        if ans != QMessageBox.StandardButton.Yes:
            return
        self.stop_play()
        self._video_keep()
        del self.frame_items[index]
        at = min(index, self._frame_count() - 1)
        self._after_frames_change(at, f"Deleted frame {index + 1}.")

    def _frame_info_text(self, index):
        """Words about one frame: size, source and timing."""
        arr = self._frame_rgb_at(index)
        if arr is None:
            return None
        src = self._frame_source()
        h, w = arr.shape[:2]
        kind = self.frame_items[index][0]
        how = ("made in OmniPixel (edited, copied or new)" if kind == "img"
               else "read from the file")
        fps = float(self.video_fps.value()) if hasattr(self, "video_fps") else 0.0
        if fps <= 0:
            fps = float(getattr(src, "fps", 0) or 0)
        path = getattr(src, "path", "") or ""
        lines = [f"Frame {index + 1} of {self._frame_count()}",
                 f"Pixel size: {w} x {h}",
                 f"Picture: {how}",
                 f"Rate: {fps:.2f} fps"]
        if fps > 0:
            lines.append(f"Time in the animation: {index / fps:.2f} s")
        lines.append(f"File: {os.path.basename(path) if path else 'new animation'}")
        if kind == "img":
            kb = arr.nbytes / 1024.0
            lines.append(f"Picture memory: {kb / 1024:.1f} MB" if kb >= 1024
                         else f"Picture memory: {kb:.0f} KB")
        return "\n".join(lines)

    def _show_frame_info(self, index):
        """Show the frame facts in a small window."""
        text = self._frame_info_text(index)
        if text is None:
            QMessageBox.information(self, "Frame Info", "That frame has no picture.")
            return
        QMessageBox.information(self, "Frame Info", text)

    def _video_capture(self):
        """The picture on the canvas now, as uint8 RGB."""
        if not self.engine.layers:
            return None
        img = self.engine.render(1.0)
        if img is None:
            return None
        if img.dtype != np.uint8:
            img = np.clip(img * 255.0, 0, 255).astype(np.uint8)
        return np.ascontiguousarray(img)

    def _video_keep(self):
        """Store this frame if it was edited."""
        src = self._frame_source()
        if src is None or not self.engine.layers:
            return
        if getattr(self.engine, "version", 0) == self._video_frame_version:
            return
        arr = self._video_capture()
        if arr is None:
            return
        h, w = arr.shape[:2]
        if src.width and src.height and (h, w) != (src.height, src.width):
            arr = cv2.resize(arr, (src.width, src.height), interpolation=cv2.INTER_AREA)
        if self.video_index < len(self.frame_items):
            self.frame_items[self.video_index] = ("img", np.ascontiguousarray(arr))
        self._thumb_cache.pop(self.video_index, None)
        self._update_filmstrip()

    def add_frame(self):
        """Put a plain white frame after the current one."""
        if self._frame_source() is None or not self.frame_items:
            return
        w, h = self.engine.canvas_size or (0, 0)
        if not w or not h:
            return
        self.stop_play()
        self._video_keep()
        blank = np.full((h, w, 3), 255, np.uint8)
        at = self.video_index + 1
        self.frame_items.insert(at, ("img", blank))
        self._after_frames_change(at, "Added a frame.")

    def copy_frame(self):
        """Copy the current frame and put the copy right after it."""
        if self._frame_source() is None or not self.frame_items:
            return
        self.stop_play()
        edited = getattr(self.engine, "version", 0) != self._video_frame_version
        self._video_keep()
        arr = self._video_capture() if edited else self._frame_rgb_at(self.video_index)
        if arr is None:
            return
        at = self.video_index + 1
        self.frame_items.insert(at, ("img", np.ascontiguousarray(arr.copy())))
        self._after_frames_change(at, "Copied the frame.")

    def _after_frames_change(self, index, message):
        """Renumber the frame bar after frames are added."""
        if self.strip_move_mode:
            self._strip_exit_move()
        self._thumb_cache = {}
        self._thumb_count = -1
        self.video_slider.setRange(0, max(0, self._frame_count() - 1))
        self._video_show_frame(index)
        self.status_label.setText(
            f"{message} Frame {self.video_index + 1} of {self._frame_count()}.")

    def _video_save_frame(self):
        self.stop_play()
        if self._frame_source() is None:
            QMessageBox.information(self, "Frames", "Open an animation or a video first.")
            return
        arr = self._video_capture()
        if arr is None:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Save Frame", f"frame_{self.video_index + 1:05d}.png",
            "PNG (*.png);;JPEG (*.jpg);;WebP (*.webp)")
        if not path:
            return
        try:
            save_image_pil(Image.fromarray(arr), path)
            self.status_label.setText(f"Saved {os.path.basename(path)}")
        except Exception as exc:
            QMessageBox.critical(self, "Video", f"Could not save the frame:\n{exc}")

    def _video_export(self):
        """Write the video again, with the edited frames in their place."""
        if self.anim is not None:
            self._export_animation()
            return
        if self.video is None:
            QMessageBox.information(self, "Frames", "Open an animation or a video first.")
            return
        self.stop_play()
        path, _ = QFileDialog.getSaveFileName(self, "Export Video", "edited_video.mp4",
                                              "MP4 video (*.mp4);;AVI video (*.avi)")
        if not path:
            return
        self._video_keep()
        w, h = self.video.width, self.video.height
        if not w or not h:
            QMessageBox.warning(self, "Video", "The video size is not known.")
            return
        fps = float(self.video_fps.value())
        if fps <= 0:
            fps = self.video.fps
        writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
        if not writer.isOpened():
            writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"MJPG"), fps, (w, h))
        if not writer.isOpened():
            QMessageBox.critical(self, "Video", "Could not start the video writer.")
            return
        total = self._frame_count()
        written = 0
        for i in range(total):
            arr = self._frame_rgb_at(i)
            if arr is None:
                continue
            if arr.shape[1] != w or arr.shape[0] != h:
                arr = cv2.resize(arr, (w, h), interpolation=cv2.INTER_AREA)
            writer.write(cv2.cvtColor(arr, cv2.COLOR_RGB2BGR))
            written += 1
            if i % 25 == 0:
                QApplication.processEvents()
        writer.release()
        self.status_label.setText(
            f"Exported {written} frames at {fps:.2f} fps to {os.path.basename(path)}")

    def _export_animation(self):
        """Write the animation again in the chosen file type."""
        src = self.anim
        if src is None:
            return
        self.stop_play()
        kind = getattr(self, "anim_export_type", "gif")
        if kind not in ANIMATION_TYPE_LABELS:
            kind = "gif"
        ext = "." + kind
        path, chosen = QFileDialog.getSaveFileName(
            self, "Export Animation", "animation" + ext,
            f"{ANIMATION_TYPE_LABELS[kind]} (*{ext});;All Files (*)")
        if not path:
            return
        if not os.path.splitext(path)[1]:
            if chosen and "(" in chosen:
                guess = chosen.split("(")[-1].strip(" )").lstrip("*")
                if guess and guess.startswith("."):
                    kind = guess[1:].lower()
            path += "." + kind
        else:
            found = os.path.splitext(path)[1].lower().lstrip(".")
            if found in ANIMATION_TYPE_LABELS:
                kind = found
        self._video_keep()
        fps = float(self.video_fps.value())
        if fps <= 0:
            fps = src.fps
        delay = max(10, int(round(1000.0 / max(1.0, fps))))
        w, h = src.width, src.height
        arrays = []
        for i in range(self._frame_count()):
            arr = self._frame_rgb_at(i)
            if arr is None:
                continue
            if arr.shape[1] != w or arr.shape[0] != h:
                arr = cv2.resize(arr, (w, h), interpolation=cv2.INTER_AREA)
            arrays.append(np.ascontiguousarray(arr))
        if not arrays:
            QMessageBox.warning(self, "Animation", "No frames to write.")
            return
        if kind not in ("gif", "webp"):
            if not self._write_video_frames(path, arrays, w, h, fps):
                QMessageBox.critical(
                    self, "Animation",
                    f"Could not write a {kind.upper()} file with this codec.\n"
                    "Try MP4 or AVI.")
                return
            self.status_label.setText(
                f"Exported {len(arrays)} frames at {fps:.2f} fps to {os.path.basename(path)}")
            return
        frames = [Image.fromarray(arr) for arr in arrays]
        try:
            if kind == "webp":
                images = [f.convert("RGBA") for f in frames]
                images[0].save(path, format="WEBP", save_all=True,
                               append_images=images[1:], duration=delay, loop=0, quality=90)
            else:
                white = Image.new("RGBA", (w, h), (255, 255, 255, 255))
                images = [Image.alpha_composite(white, f.convert("RGBA")).convert("RGB")
                          for f in frames]
                images[0].save(path, format="GIF", save_all=True,
                               append_images=images[1:], duration=delay, loop=0,
                               optimize=False)
        except Exception as exc:
            QMessageBox.critical(self, "Animation", f"Could not write the animation:\n{exc}")
            return
        self.status_label.setText(
            f"Exported {len(arrays)} frames at {fps:.2f} fps to {os.path.basename(path)}")

    @staticmethod
    def _write_video_frames(path, arrays, w, h, fps):
        """Write RGB frames to a video file. Tries a few codecs."""
        ext = os.path.splitext(path)[1].lower().lstrip(".")
        codecs = {"avi": ("MJPG", "XVID", "mp4v"),
                  "mov": ("mp4v", "avc1", "MJPG"),
                  "webm": ("VP80", "VP90", "mp4v"),
                  "wmv": ("WMV2", "mp4v"),
                  "mkv": ("mp4v", "XVID", "MJPG"),
                  "mpg": ("mp4v", "MJPG"),
                  "mpeg": ("mp4v", "MJPG")}
        writer = None
        for tag in codecs.get(ext, ("mp4v", "avc1", "MJPG")):
            try:
                writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*tag), fps, (w, h))
            except Exception:
                writer = None
            if writer is not None and writer.isOpened():
                break
            if writer is not None:
                writer.release()
            writer = None
        if writer is None:
            return False
        try:
            for arr in arrays:
                if arr.shape[1] != w or arr.shape[0] != h:
                    arr = cv2.resize(arr, (w, h), interpolation=cv2.INTER_AREA)
                writer.write(cv2.cvtColor(arr, cv2.COLOR_RGB2BGR))
        finally:
            writer.release()
        return os.path.exists(path) and os.path.getsize(path) > 0

    # ---------- tool / color ----------
    BRUSH_TOOLS = {"brush", "eraser", "magic_eraser", "clone", "heal", "smudge",
                   "blur", "sharpen", "dodge", "burn", "sponge"}
    PEN_TOOLS = {"pen", "freeform_pen", "path_select"}

    def _update_tool_options(self, key):
        """Show the brush or the pen options only for tools that use them."""
        for widget in getattr(self, "brush_option_widgets", []):
            widget.setVisible(key in self.BRUSH_TOOLS)
        for widget in getattr(self, "pen_option_widgets", []):
            widget.setVisible(key in self.PEN_TOOLS)
        for widget in getattr(self, "crop_option_widgets", []):
            widget.setVisible(key == "crop")

    def _select_tool(self, key):
        self.canvas.active_tool = key
        self._update_tool_options(key)
        if key not in ("brush", "eraser", "clone", "heal", "smudge", "blur",
                       "sharpen", "dodge", "burn", "sponge", "text",
                       "bucket", "eyedropper", "gradient", "line", "shape"):
            self.canvas.selection_rect = None
        self.status_label.setText(TOOL_TIPS.get(key, ""))
        if key == "pan":
            cursor = Qt.CursorShape.OpenHandCursor
        elif key == "move":
            cursor = Qt.CursorShape.SizeAllCursor
        elif key == "path_select":
            cursor = Qt.CursorShape.ArrowCursor
        else:
            cursor = Qt.CursorShape.CrossCursor
        self.canvas.setCursor(cursor)
        self.canvas.update()

    def _pick_foreground(self):
        color = QColorDialog.getColor(QColor(*self.canvas.brush_color), self, "Foreground Color")
        if color.isValid():
            self.canvas.brush_color = (color.red(), color.green(), color.blue())
            self.update_swatches()

    def _pick_pen_color(self):
        """Choose the color that the pen fill and stroke use."""
        color = QColorDialog.getColor(QColor(*self.canvas.brush_color), self,
                                      "Pen Color")
        if color.isValid():
            self.canvas.brush_color = (color.red(), color.green(), color.blue())
            self.update_swatches()
            self.status_label.setText(
                "Pen color set to #%02x%02x%02x." % self.canvas.brush_color)

    def _pick_background(self):
        color = QColorDialog.getColor(QColor(*self.canvas.bg_color), self, "Background Color")
        if color.isValid():
            self.canvas.bg_color = (color.red(), color.green(), color.blue())
            self.update_swatches()

    def _swap_colors(self):
        self.canvas.brush_color, self.canvas.bg_color = \
            self.canvas.bg_color, self.canvas.brush_color
        self.update_swatches()

    def update_swatches(self):
        fg = "#%02x%02x%02x" % self.canvas.brush_color
        bg = "#%02x%02x%02x" % self.canvas.bg_color
        self.btn_fg.setStyleSheet(f"background-color: {fg}; border: 2px solid #f4f4f5;")
        self.btn_bg.setStyleSheet(f"background-color: {bg}; border: 1px solid #3f3f46;")
        if hasattr(self, "btn_pen_color"):
            self.btn_pen_color.setStyleSheet(
                f"QPushButton {{ border-left: 10px solid {fg}; padding-left: 8px; }}")
        if hasattr(self, "recent_buttons"):
            self._push_recent_color(self.canvas.brush_color)

    def set_brush_size(self, val):
        val = max(1, min(400, int(val)))
        self.canvas.brush_size = val
        self.slider_brush.blockSignals(True)
        self.slider_brush.setValue(val)
        self.slider_brush.blockSignals(False)
        self.lbl_brush_size.setText(f"Size: {val}px")
        self.canvas.update()

    def _change_hardness(self, val):
        self.canvas.brush_hardness = val / 100.0
        self.lbl_hardness.setText(f"Hardness: {val}%")

    def _change_flow(self, val):
        self.canvas.brush_opacity = val / 100.0
        self.lbl_flow.setText(f"Opacity: {val}%")

    def update_zoom_label(self):
        if self.canvas.fit_mode:
            self.zoom_label.setText("Zoom: fit")
        else:
            self.zoom_label.setText(f"Zoom: {int(self.canvas.view_scale * 100)}%")

    # ---------- history ----------
    def _snapshot_state(self):
        c = getattr(self, "canvas", None)
        paths = [] if c is None else [
            {"nodes": [{"p": tuple(n["p"]),
                        "in": None if n.get("in") is None else tuple(n["in"]),
                        "out": None if n.get("out") is None else tuple(n["out"])}
                       for n in path["nodes"]],
             "closed": bool(path.get("closed")),
             "done": bool(path.get("done"))}
            for path in c.pen_paths
        ]
        active_path = -1 if c is None else c.pen_active
        pts = [] if c is None else [tuple(p) for p in c.path_points]
        layers = []
        previous = self.history[-1]["layers"] if self.history else []
        share = (self.engine.canvas_size or (0, 0))[0] * (self.engine.canvas_size or (0, 0))[1] < 40_000_000
        for i, layer in enumerate(self.engine.layers):
            old = previous[i] if (share and i < len(previous)) else None
            share_rgba = share_mask = None
            if old is not None and old.name == layer.name:
                # A cheap summary is enough to tell an unchanged layer.
                if (_small_signature(old.rgba) == _small_signature(layer.rgba)
                        and getattr(old, "_paint_version", 0) ==
                        getattr(layer, "_paint_version", 0)):
                    share_rgba = old.rgba
                if _small_signature(old.mask) == _small_signature(layer.mask):
                    share_mask = old.mask
            layers.append(layer.clone(share_rgba=share_rgba, share_mask=share_mask))
        return {
            "layers": layers,
            "params": dict(self.engine.params),
            "canvas": self.engine.canvas_size,
            "active": self.engine.active_layer_idx,
            "selection": None if self.engine.selection is None else self.engine.selection.copy(),
            "pen_paths": paths,
            "pen_active": active_path,
            "path_points": pts,
        }

    def _push_history(self):
        """Remember the current document state before a change is made."""
        if not self.engine.layers:
            return
        self.history.append(self._snapshot_state())
        if len(self.history) > 40:
            self.history.pop(0)
        self.redo_stack.clear()
        self.engine.version = getattr(self.engine, "version", 0) + 1
        self._dirty = True

    def _restore(self, state):
        self.engine.layers = [l.clone() for l in state["layers"]]
        self.engine.params = dict(state["params"])
        self.engine.canvas_size = state["canvas"]
        self.engine.active_layer_idx = min(state["active"], max(0, len(self.engine.layers) - 1))
        self.engine.version = getattr(self.engine, "version", 0) + 1
        self.engine.selection = None if state["selection"] is None else state["selection"].copy()
        c = getattr(self, "canvas", None)
        if c is not None:
            raw_paths = state.get("pen_paths")
            if raw_paths is None:
                old = state.get("pen", [])
                raw_paths = ([{"nodes": old, "closed": False, "done": False}]
                             if old else [])
            c.pen_paths = [
                {"nodes": [{"p": tuple(n["p"]),
                            "in": None if n.get("in") is None else tuple(n["in"]),
                            "out": None if n.get("out") is None else tuple(n["out"])}
                           for n in path.get("nodes", [])],
                 "closed": bool(path.get("closed")),
                 "done": bool(path.get("done"))}
                for path in raw_paths]
            active = state.get("pen_active", -1)
            if not (isinstance(active, int) and 0 <= active < len(c.pen_paths)):
                active = len(c.pen_paths) - 1 if c.pen_paths else -1
            c.pen_active = active
            c.path_points = [tuple(p) for p in state.get("path_points", [])]
            c.pen_selected = None
            c.pen_drag_index = None
            c.pen_handle_drag = None
        self._sync_controls()
        self.refresh_layer_list()
        self.after_selection_change()
        self.update_preview()

    def _mark_3d_dirty(self):
        """A change in the 3D tab means the tab has unsaved work."""
        self._dirty = True
        if self.docs and 0 <= self.current_doc < len(self.docs):
            self.docs[self.current_doc].dirty = True
        self._update_title()

    def _show_loaded_scene(self):
        """A project file can hold a 3D scene. Show it, or show the picture."""
        scene_data = getattr(self.engine, "last_scene", None)
        if scene_data:
            self._doc_kind = "3d"
            self.view3d.set_scene(Scene3D.from_dict(scene_data))
            self.center_stack.setCurrentWidget(self.view3d)
        else:
            self._doc_kind = "image"
            self.center_stack.setCurrentWidget(self.canvas)
        is_3d = self._doc_kind == "3d"
        for widget in (getattr(self, "tool_dock_widget", None),
                       getattr(self, "tool_dock", None),
                       getattr(self, "top_bar_widget", None),
                       getattr(self, "right_scroll", None)):
            if widget is not None:
                widget.setVisible(not is_3d)

    def undo(self):
        if getattr(self, "_doc_kind", "image") == "3d":
            self.view3d.undo()
            return
        if getattr(self, "_doc_kind", "image") == "audio":
            self.audio_editor.undo()
            return
        if not self.history:
            return
        self.redo_stack.append(self._snapshot_state())
        self._restore(self.history.pop())
        self.status_label.setText("Undo")

    def redo(self):
        if getattr(self, "_doc_kind", "image") == "3d":
            self.view3d.redo()
            return
        if getattr(self, "_doc_kind", "image") == "audio":
            self.audio_editor.redo()
            return
        if not self.redo_stack:
            return
        self.history.append(self._snapshot_state())
        self._restore(self.redo_stack.pop())
        self.status_label.setText("Redo")

    def _sync_controls(self):
        for key, (slider, default, scale) in self.sliders.items():
            val = int(round(self.engine.params.get(key, default * scale) / scale))
            slider.blockSignals(True)
            slider.setValue(max(slider.minimum(), min(slider.maximum(), val)))
            slider.blockSignals(False)
            label = self.slider_labels.get(key)
            if label is not None:
                label.setText(f"{label._base_text}: {val * scale:.2f}")
        for key, cb in self.checkboxes.items():
            cb.blockSignals(True)
            cb.setChecked(bool(self.engine.params.get(key, False)))
            cb.blockSignals(False)

    # ---------- sliders ----------
    def _add_slider(self, layout, label_text, key, min_v, max_v, default_v, scale):
        lbl = QLabel(f"{label_text}: {default_v * scale:.2f}")
        lbl._base_text = label_text
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setMinimum(min_v)
        slider.setMaximum(max_v)
        slider.setValue(default_v)
        slider.sliderPressed.connect(self._push_history)

        def on_change(val, k=key, s=scale, lb=lbl, name=label_text):
            real_val = val * s
            lb.setText(f"{name}: {real_val:.2f}")
            self.engine.params[k] = real_val
            self.update_preview()

        slider.valueChanged.connect(on_change)
        self.sliders[key] = (slider, default_v, scale)
        self.slider_labels[key] = lbl
        layout.addWidget(lbl)
        layout.addWidget(slider)

    def _toggle_param(self, key, state):
        self.engine.params[key] = state
        self.update_preview()

    def reset_edits(self):
        self._push_history()
        for key, (slider, default_v, scale) in self.sliders.items():
            slider.setValue(default_v)
        for key, cb in self.checkboxes.items():
            cb.setChecked(False)
        self.engine.params = dict(DEFAULT_PARAMS)
        self._sync_controls()
        self.update_preview()

    # ---------- layers ----------
    @staticmethod
    def _layer_row_text(layer, eye):
        mask_tag = " ◐" if layer.mask is not None else ""
        lock_tag = " 🔒" if layer.locked else ""
        fx_tag = " fx" if layer_has_effects(layer) else ""
        clip_tag = " ↳" if layer.clipped else ""
        group_tag = f" [{layer.group}]" if layer.group else ""
        return (f"{eye} {layer.name}{mask_tag}{lock_tag}{fx_tag}{clip_tag}{group_tag} "
                f"({layer.blend_mode})")

    def refresh_layer_list(self):
        self.layer_list.blockSignals(True)
        self.layer_list.clear()
        for idx in range(len(self.engine.layers) - 1, -1, -1):
            layer = self.engine.layers[idx]
            eye = "[👁]" if layer.visible else "[  ]"
            item = QListWidgetItem(self._layer_row_text(layer, eye))
            item.setData(Qt.ItemDataRole.UserRole, idx)
            item.setData(Qt.ItemDataRole.UserRole + 1, eye)
            self.layer_list.addItem(item)
            if idx == self.engine.active_layer_idx:
                self.layer_list.setCurrentItem(item)
        self.layer_list.blockSignals(False)
        self._refresh_group_controls()

    def _on_layer_selected(self, row):
        item = self.layer_list.item(row)
        if item is None:
            return
        idx = item.data(Qt.ItemDataRole.UserRole)
        if idx is None or idx >= len(self.engine.layers):
            return
        self.engine.active_layer_idx = idx
        layer = self.engine.layers[idx]
        self.combo_blend.blockSignals(True)
        self.combo_blend.setCurrentText(layer.blend_mode)
        self.combo_blend.blockSignals(False)
        self.slider_layer_op.blockSignals(True)
        self.slider_layer_op.setValue(int(layer.opacity * 100))
        self.lbl_layer_op.setText(f"{int(layer.opacity * 100)}%")
        self.slider_layer_op.blockSignals(False)
        self._refresh_group_controls()

    def _on_blend_changed(self, mode):
        if not self.engine.layers:
            return
        self.engine.active_layer().blend_mode = mode
        self.refresh_layer_list()
        self.update_preview()

    def _on_opacity_changed(self, val):
        if not self.engine.layers:
            return
        self.engine.active_layer().opacity = val / 100.0
        self.lbl_layer_op.setText(f"{val}%")
        self.update_preview()

    def _create_blank_layer(self):
        self._push_history()
        self.engine.add_blank_layer()
        self.refresh_layer_list()
        self.update_preview()

    def _solid_layer(self):
        color = QColorDialog.getColor(QColor(*self.canvas.brush_color), self, "Solid Color Layer")
        if color.isValid():
            self._push_history()
            self.engine.add_solid_layer((color.red(), color.green(), color.blue()))
            self.refresh_layer_list()
            self.update_preview()

    def _duplicate_layer(self):
        layer = self.engine.active_layer()
        if layer is None:
            return
        self._push_history()
        dup = layer.clone()
        dup.name = f"{layer.name} copy"
        self.engine.layers.insert(self.engine.active_layer_idx + 1, dup)
        self.engine.active_layer_idx += 1
        self.refresh_layer_list()
        self.update_preview()

    def _set_layer_visible(self, layer):
        """Flip one layer and let undo bring the old state back."""
        self._push_history()
        layer.visible = not layer.visible
        self.update_preview()
        self.status_label.setText(
            f"{layer.name}: {'shown' if layer.visible else 'hidden'}")

    def _toggle_layer_visibility(self):
        layer = self.engine.active_layer()
        if layer is None:
            return
        self._set_layer_visible(layer)
        self.refresh_layer_list()

    def _toggle_layer_from_eye(self, index):
        """Click on a layer eye: show or hide that layer, keep the selection."""
        if not (0 <= index < len(self.engine.layers)):
            return
        layer = self.engine.layers[index]
        self._set_layer_visible(layer)
        # Change only this row, so the list keeps its place and scroll position.
        eye = "[👁]" if layer.visible else "[  ]"
        for row in range(self.layer_list.count()):
            item = self.layer_list.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == index:
                item.setData(Qt.ItemDataRole.UserRole + 1, eye)
                item.setText(self._layer_row_text(layer, eye))
                break

    def _delete_layer(self):
        if len(self.engine.layers) <= 1:
            return
        self._push_history()
        self.engine.layers.pop(self.engine.active_layer_idx)
        self.engine.active_layer_idx = max(0, self.engine.active_layer_idx - 1)
        self.refresh_layer_list()
        self.update_preview()

    def _move_layer(self, direction):
        i = self.engine.active_layer_idx
        j = i + direction
        if 0 <= j < len(self.engine.layers):
            self._push_history()
            self.engine.layers[i], self.engine.layers[j] = \
                self.engine.layers[j], self.engine.layers[i]
            self.engine.active_layer_idx = j
            self.refresh_layer_list()
            self.update_preview()

    def _merge_down(self):
        self._push_history()
        if self.engine.merge_down():
            self.refresh_layer_list()
            self.update_preview()
            self.status_label.setText("Merged layer down.")
        else:
            QMessageBox.information(self, "Merge Down", "Select a layer above the background.")

    def _flatten(self):
        self._push_history()
        self.engine.flatten_to_layer()
        self.refresh_layer_list()
        self.update_preview()

    def _add_mask(self):
        self._push_history()
        self.engine.add_mask_from_selection()
        self.refresh_layer_list()
        self.update_preview()

    def _remove_mask(self):
        self._push_history()
        self.engine.remove_mask()
        self.refresh_layer_list()
        self.update_preview()

    def _apply_mask(self):
        self._push_history()
        self.engine.apply_mask()
        self.refresh_layer_list()
        self.update_preview()

    def _toggle_lock(self):
        layer = self.engine.active_layer()
        if layer is not None:
            layer.locked = not layer.locked
            self.refresh_layer_list()

    # ---------- selection helpers ----------
    def after_selection_change(self):
        self.selection_outline = []
        if self.engine.selection is not None:
            mask = (self.engine.selection > 0.5).astype(np.uint8) * 255
            try:
                cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                for c in cnts:
                    if cv2.contourArea(c) < 3:
                        continue
                    approx = cv2.approxPolyDP(c, 1.5, True).reshape(-1, 2)
                    self.selection_outline.append(approx.tolist())
            except Exception:
                pass
        self.canvas.selection_rect = None
        self.canvas.update()

    def _select_all(self):
        self.engine.select_all()
        self.after_selection_change()
        self.status_label.setText("Selected all pixels.")

    def _deselect(self):
        self.engine.clear_selection()
        self.after_selection_change()

    def _invert_selection(self):
        self.engine.invert_selection()
        self.after_selection_change()

    def _feather_dialog(self):
        val, ok = QInputDialog.getInt(self, "Feather Selection", "Radius (px):", 5, 1, 200)
        if ok and self.engine.selection is not None:
            self._push_history()
            self.engine.feather_selection(val)
            self.after_selection_change()

    def _grow(self, px):
        if self.engine.selection is not None:
            self._push_history()
            self.engine.grow_selection(px)
            self.after_selection_change()

    def _select_subject(self):
        if not self.engine.layers:
            return
        self._push_history()
        self.status_label.setText("Selecting subject... please wait.")
        QApplication.processEvents()
        try:
            self.engine.select_subject()
            self.after_selection_change()
            self.status_label.setText("Subject selected.")
        except Exception as e:
            QMessageBox.warning(self, "Select Subject", f"Could not select subject:\n{e}")

    def _apply_crop(self):
        rect = self.canvas.selection_rect
        if rect is None:
            bounds = self.engine.selection_bounds()
            rect = bounds
        if rect is None:
            QMessageBox.information(self, "Crop",
                                    "Drag a box with the Crop tool or make a selection first.")
            return
        x1, y1, x2, y2 = [int(v) for v in rect]
        if x2 - x1 < 5 or y2 - y1 < 5:
            return
        self._push_history()
        cw, ch = self.engine.canvas_size
        x1, x2 = max(0, x1), min(cw, x2)
        y1, y2 = max(0, y1), min(ch, y2)
        for layer in self.engine.layers:
            layer.rgba = np.ascontiguousarray(layer.rgba[y1:y2, x1:x2])
            if layer.mask is not None:
                layer.mask = np.ascontiguousarray(layer.mask[y1:y2, x1:x2])
        self.engine.canvas_size = (x2 - x1, y2 - y1)
        self.engine.selection = None
        self.canvas.selection_rect = None
        self.after_selection_change()
        self.update_preview()

    def _magic_remove_bg(self):
        if not self.engine.layers:
            return
        self._push_history()
        layer = self.engine.active_layer()
        rgb_u8 = (np.clip(layer.rgba[:, :, :3], 0, 1) * 255).astype(np.uint8)
        h, w = rgb_u8.shape[:2]
        bounds = self.canvas.selection_rect or self.engine.selection_bounds()
        if bounds is not None:
            x1, y1, x2, y2 = [int(v) for v in bounds]
            rect = (max(0, x1), max(0, y1), max(1, x2 - x1), max(1, y2 - y1))
        else:
            rect = (int(w * 0.05), int(h * 0.05), int(w * 0.9), int(h * 0.9))
        mask = np.zeros((h, w), np.uint8)
        bgd_model = np.zeros((1, 65), np.float64)
        fgd_model = np.zeros((1, 65), np.float64)
        cv2.grabCut(rgb_u8, mask, rect, bgd_model, fgd_model, 3, cv2.GC_INIT_WITH_RECT)
        fg_mask = np.where((mask == 2) | (mask == 0), 0.0, 1.0).astype(np.float32)
        fg_mask = cv2.GaussianBlur(fg_mask, (5, 5), 0)
        sel = self.engine.selection_at(h, w)
        if sel is not None:
            fg_mask *= np.clip(sel, 0, 1)
        layer.rgba[:, :, 3] *= fg_mask
        self.update_preview()
        self.status_label.setText("Magic Cutout applied to the active layer.")

    def open_converter(self):
        ConverterDialog(self).exec()

    def open_audio_converter(self):
        AudioConverterDialog(self).exec()

    def open_video_converter(self):
        VideoConverterDialog(self).exec()

    def open_object_converter(self):
        """Turn the picture into a 3D object file (OBJ with texture, or STL)."""
        if not self.engine.layers:
            return
        cw, ch = self.engine.canvas_size
        try:
            probe = self.engine.render_rgba(preview_scale=0.25)
            # A soft photo edge must not count: ask for a real share of clear pixels.
            clear_share = float((probe[:, :, 3] < 250).mean()) if probe is not None else 0.0
            has_clear = clear_share >= 0.02
        except Exception:
            has_clear = False
        dlg = ObjectExportDialog(cw, ch, has_clear=has_clear, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        values = dlg.result_values()
        if values["format"] == "stl":
            filters = "STL Mesh (*.stl)"
            start = "omnipixel_object.stl"
        else:
            filters = "Wavefront OBJ (*.obj)"
            start = "omnipixel_object.obj"
        path, _ = QFileDialog.getSaveFileName(self, "Save 3D Object", start, filters)
        if not path:
            return
        want = ".stl" if values["format"] == "stl" else ".obj"
        if not path.lower().endswith(want):
            path += want
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            rgba = self.engine.render_rgba(preview_scale=1.0)
            if rgba is None:
                return
            rgb = rgba[:, :, :3]
            source = values["source"]
            if source == "bright" and not values.get("flat", False) and rgba[:, :, 3].min() < 250:
                # A one-colour picture with clear parts: the clear shape is the height.
                probe = object_height_map(rgb, values["cells"], "bright", rgba[:, :, 3])
                if float(probe.max() - probe.min()) < 0.02:
                    source = "alpha"
            cut_lost = False
            if values.get("cut", False):
                grid_cols, grid_rows = object_grid_size(rgb.shape[1], rgb.shape[0], values["cells"])
                cut_lost = object_cut_mask(rgba[:, :, 3], grid_cols, grid_rows) is None
            verts, faces, uvs, size = build_relief_mesh(
                rgb, cells=values["cells"], depth=values["depth"],
                width_mm=values["width"], base_mm=values["base"],
                source=source, invert=values["invert"],
                close_bottom=values["bottom"], flat=values.get("flat", False),
                alpha=rgba[:, :, 3], stretch=values.get("stretch", True),
                cutout=values.get("cut", False),
                same_thickness=values.get("same", False))
            if want == ".stl":
                write_stl_file(path, verts, faces)
                made = [path]
            else:
                texture_name = None
                if values["texture"]:
                    base = os.path.splitext(path)[0]
                    texture_name = os.path.basename(base) + "_texture.png"
                    folder = os.path.dirname(path) or "."
                    Image.fromarray(np.ascontiguousarray(rgba)).save(
                        os.path.join(folder, texture_name))
                # A flat slab needs sharp edges, so it never uses smooth shading.
                write_obj_file(path, verts, faces, uvs, texture_file=texture_name,
                               smooth=values["smooth"] and not values.get("flat", False))
                made = [path, os.path.splitext(path)[0] + ".mtl"]
                if texture_name:
                    made.append(os.path.join(os.path.dirname(path) or ".", texture_name))
        except Exception as exc:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, "3D Object", f"Could not write the object:\n{exc}")
            return
        QApplication.restoreOverrideCursor()
        names = "\n".join(os.path.basename(p) for p in made)
        self.status_label.setText(
            f"3D object: {len(verts)} vertices, {len(faces)} faces, "
            f"{size[0]:.1f} x {size[1]:.1f} mm.")
        shape_note = ""
        if values.get("flat", False):
            if values.get("cut", False) and not cut_lost:
                shape_note = "\n\nThe object is a plate in the outline of the picture."
            else:
                shape_note = ("\n\nThe object is a flat rectangle plate. A slicer "
                              "shows it as a plain box. Untick Flat top for a relief.")
        if values.get("same", False):
            if values.get("flat", False):
                shape_note += ("\n\nThe plate has the same thickness everywhere: "
                               "the Thickness value.")
            else:
                shape_note += ("\n\nThe object has the same thickness everywhere. "
                               "The back follows the top.")
        elif values.get("flat", False):
            shape_note += (f"\n\nThe plate is "
                           f"{values['base'] + values['depth']:.2f} mm thick.")
        if values.get("cut", False) and cut_lost:
            shape_note += ("\n\nThis picture has no clear shape to cut away, so the "
                           "object is the full rectangle.")
        QMessageBox.information(
            self, "3D Object Saved",
            f"Wrote {len(verts)} vertices and {len(faces)} faces.\n\n{names}\n\n"
            f"Size: {size[0]:.1f} x {size[1]:.1f} mm.{shape_note}")

    def remove_background(self):
        if not self.engine.layers:
            return
        BackgroundRemoverDialog(self).exec()

    def _fill_fg(self):
        self._push_history()
        self.engine.fill_selection(self.canvas.brush_color)
        self.update_preview()

    def _fill_bg(self):
        self._push_history()
        self.engine.fill_selection(self.canvas.bg_color)
        self.update_preview()

    def _content_aware(self):
        if self.engine.selection is None:
            QMessageBox.information(self, "Content-Aware Fill", "Make a selection first.")
            return
        self._push_history()
        self.engine.content_aware_fill()
        self.update_preview()
        self.status_label.setText("Content-aware fill applied.")

    def _stroke_selection(self):
        width, ok = QInputDialog.getInt(self, "Stroke Selection", "Width (px):", 3, 1, 100)
        if ok:
            self._push_history()
            self.engine.stroke_selection(self.canvas.brush_color, width)
            self.update_preview()

    def _patch_on_canvas(self, patch, name=None):
        """Make a full-canvas layer from a patch, at the patch's own place."""
        if patch is None or self.engine.canvas_size is None:
            return None
        cw, ch = self.engine.canvas_size
        rgba = patch["rgba"]
        x, y = int(patch["x"]), int(patch["y"])
        ph, pw = rgba.shape[:2]
        dx1, dy1 = max(0, x), max(0, y)
        dx2, dy2 = min(cw, x + pw), min(ch, y + ph)
        if dx2 <= dx1 or dy2 <= dy1:
            return None
        full = np.zeros((ch, cw, 4), dtype=np.float32)
        full[dy1:dy2, dx1:dx2] = rgba[dy1 - y:dy2 - y, dx1 - x:dx2 - x]
        return Layer(name or patch.get("name") or "Pasted Selection", full)

    def _cut_to_layer(self):
        """Cut the selected pixels from the layer and put them on a new layer."""
        layer = self.engine.active_layer()
        if layer is None:
            return
        if self.engine.selection is None:
            self.status_label.setText(
                "Select an area with the marquee, ellipse or lasso first. "
                "Ctrl+X then cuts it to a new layer.")
            return
        if layer.locked:
            self.status_label.setText("The layer is locked. Nothing was cut.")
            return
        patch = self.engine.selection_patch()
        if patch is None or float(patch["rgba"][:, :, 3].max()) <= 0.002:
            self.status_label.setText("The selected area is clear. Nothing was cut.")
            return
        # A clipped layer shows only the part that the layer below lets through.
        # Keep that part, so the cut cannot reveal hidden pixels.
        clip_a = self.engine.clip_alpha_for(self.engine.active_layer_idx)
        if clip_a is not None:
            ph, pw = patch["rgba"].shape[:2]
            x, y = int(patch["x"]), int(patch["y"])
            patch["rgba"][:, :, 3] *= clip_a[y:y + ph, x:x + pw]
            if float(patch["rgba"][:, :, 3].max()) <= 0.002:
                self.status_label.setText(
                    "None of the selected pixels are visible. Nothing was cut.")
                return
        src_name = layer.name[6:] if layer.name.startswith("Text: ") else layer.name
        new = self._patch_on_canvas(patch, name=f"{src_name} Cut")
        if new is None:
            self.status_label.setText("The selection is outside the canvas. Nothing was cut.")
            return
        # Keep the pixels for Ctrl+V, as a normal cut does.
        self.clip_layer = None
        self.clip_patch = patch
        self._push_history()
        self.engine.clear_active_pixels()
        if layer.text_info is not None:
            # The text layer is now raster: a later text edit must not fill the hole.
            layer.text_info = None
            layer.name = f"{src_name} (raster)"
        new.visible = layer.visible
        new.opacity = layer.opacity
        new.blend_mode = layer.blend_mode
        new.group = layer.group
        if layer.effects is not None:
            new.effects = copy.deepcopy(layer.effects)
        idx = self.engine.active_layer_idx + 1
        self.engine.layers.insert(idx, new)
        self.engine.active_layer_idx = idx
        self.refresh_layer_list()
        self.update_preview()
        self.status_label.setText(
            f"Cut the selection to a new layer, '{new.name}'. "
            "Use the Move tool to shift it.")

    def copy_layer(self, quiet=False):
        """Copy the selection, or the whole layer when nothing is selected."""
        layer = self.engine.active_layer()
        if layer is None:
            return False
        if self.engine.selection is not None:
            patch = self.engine.selection_patch()
            if patch is None:
                if not quiet:
                    self.status_label.setText("The selection has no pixels to copy.")
                return False
            self.clip_layer = None
            self.clip_patch = patch
            if not quiet:
                h, w = patch["rgba"].shape[:2]
                self.status_label.setText(
                    f"Copied the selection ({w} x {h} px). "
                    "Ctrl+V puts it back in the same place.")
            return True
        self.clip_layer = layer.clone()
        self.clip_patch = None
        if not quiet:
            self.status_label.setText(f"Copied {layer.name}")
        return True

    def paste_layer(self):
        """Paste the clipboard as a new layer. A selection goes back in place."""
        if not self.engine.layers or self.engine.canvas_size is None:
            return
        if self.clip_patch is not None:
            new = self._patch_on_canvas(self.clip_patch)
            if new is None:
                self.status_label.setText(
                    "The copied part is outside this canvas. Nothing was pasted.")
                return
            self._push_history()
            self.engine.layers.append(new)
            self.engine.active_layer_idx = len(self.engine.layers) - 1
            self.refresh_layer_list()
            self.update_preview()
            self.status_label.setText(
                f"Pasted the selection as '{new.name}'. The Move tool can shift it.")
            return
        if self.clip_layer is None:
            return
        self._push_history()
        new = self.clip_layer.clone()
        new.name = f"{new.name} (pasted)"
        cw, ch = self.engine.canvas_size
        if new.rgba.shape[:2] != (ch, cw):
            new.rgba = cv2.resize(new.rgba, (cw, ch), interpolation=cv2.INTER_AREA)
            new.mask = None
        self.engine.layers.append(new)
        self.engine.active_layer_idx = len(self.engine.layers) - 1
        self.refresh_layer_list()
        self.update_preview()
        self.status_label.setText(f"Pasted {new.name}.")

    # ---------- image ops ----------
    def _image_size(self):
        if not self.engine.layers:
            return
        cw, ch = self.engine.canvas_size
        dlg = CanvasSizeDialog("Image Size", cw, ch, self,
                               note="The whole image resizes. All layers change.")
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        w, h = dlg.size()
        if (w, h) == (cw, ch):
            return
        if w * h > 120_000_000:
            QMessageBox.warning(self, "Image Size",
                                "That size is too large. Use 12000 x 10000 or less.")
            return
        self._push_history()
        self.engine.resize_image(w, h)
        self.refresh_layer_list()
        self.canvas.fit_to_window()
        self.update_preview()
        self.status_label.setText(f"Image size: {w} x {h} px")

    def _canvas_size(self):
        if not self.engine.layers:
            return
        cw, ch = self.engine.canvas_size
        dlg = CanvasSizeDialog("Canvas Size", cw, ch, self,
                               note="The canvas changes. The pixels keep their size.")
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        w, h = dlg.size()
        if (w, h) == (cw, ch):
            return
        if w * h > 120_000_000:
            QMessageBox.warning(self, "Canvas Size",
                                "That size is too large. Use 12000 x 10000 or less.")
            return
        self._push_history()
        self.engine.resize_canvas(w, h)
        self.refresh_layer_list()
        self.canvas.fit_to_window()
        self.update_preview()
        self.status_label.setText(f"Canvas size: {w} x {h} px")

    def _rotate(self, k):
        if not self.engine.layers:
            return
        self._push_history()
        self.engine.rotate_canvas(k)
        self._record({"op": "rotate", "k": int(k)})
        self.after_selection_change()
        self.update_preview()

    def _flip_canvas(self, horizontal):
        if not self.engine.layers:
            return
        self._push_history()
        self.engine.flip_canvas(horizontal)
        self._record({"op": "flip_canvas", "h": bool(horizontal)})
        self.after_selection_change()
        self.update_preview()

    def _flip_layer(self, horizontal):
        layer = self.engine.active_layer()
        if layer is None:
            return
        self._push_history()
        axis = 1 if horizontal else 0
        layer.rgba = np.ascontiguousarray(np.flip(layer.rgba, axis))
        if layer.mask is not None:
            layer.mask = np.ascontiguousarray(np.flip(layer.mask, axis))
        self._record({"op": "flip_layer", "h": bool(horizontal)})
        self.update_preview()

    def _trim(self):
        self._push_history()
        self.engine.trim()
        self._record({"op": "trim"})
        self.refresh_layer_list()
        self.update_preview()

    def _free_transform(self):
        layer = self.engine.active_layer()
        if layer is None:
            return
        dlg = AdjustDialog("Free Transform", [
            ("scale", "Scale (%)", 5.0, 400.0, 100.0),
            ("angle", "Rotate (degrees)", -180.0, 180.0, 0.0),
        ], self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            vals = dlg.result_values()
            self._push_history()
            self.engine.transform_layer(vals["scale"] / 100.0, vals["angle"])
            self.update_preview()

    # ---------- adjustments ----------
    def _adjust(self, kind):
        self._push_history()
        self.engine.adjust_active_layer(kind)
        self._record({"op": "adjust", "kind": kind})
        self.update_preview()

    def _brightness_contrast(self):
        dlg = AdjustDialog("Brightness / Contrast", [
            ("brightness", "Brightness (-1..1)", -1.0, 1.0, 0.0),
            ("contrast", "Contrast (-1..1)", -1.0, 1.0, 0.0),
        ], self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._push_history()
            self.engine.adjust_active_layer("brightness_contrast", **dlg.result_values())
            self.update_preview()

    def _hue_sat(self):
        dlg = AdjustDialog("Hue / Saturation", [
            ("hue", "Hue shift (deg)", -180.0, 180.0, 0.0),
            ("sat", "Saturation (-1..2)", -1.0, 2.0, 0.0),
            ("light", "Lightness (-1..2)", -1.0, 2.0, 0.0),
        ], self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._push_history()
            self.engine.adjust_active_layer("hue_sat", **dlg.result_values())
            self.update_preview()

    def _color_balance(self):
        dlg = AdjustDialog("Color Balance", [
            ("cyan_red", "Cyan ← → Red", -1.0, 1.0, 0.0),
            ("magenta_green", "Magenta ← → Green", -1.0, 1.0, 0.0),
            ("yellow_blue", "Yellow ← → Blue", -1.0, 1.0, 0.0),
        ], self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._push_history()
            self.engine.adjust_active_layer("color_balance", **dlg.result_values())
            self.update_preview()

    def _levels(self):
        dlg = AdjustDialog("Levels", [
            ("black", "Black point (0..1)", 0.0, 0.98, 0.0),
            ("white", "White point (0.02..1)", 0.02, 1.0, 1.0),
        ], self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._push_history()
            self.engine.adjust_active_layer("levels", **dlg.result_values())
            self.update_preview()

    def _posterize_dialog(self):
        levels, ok = QInputDialog.getInt(self, "Posterize", "Levels:", 6, 2, 64)
        if ok:
            self._push_history()
            self.engine.adjust_active_layer("posterize", levels=levels)
            self.update_preview()

    def _threshold_dialog(self):
        level, ok = QInputDialog.getDouble(self, "Threshold", "Threshold (0..1):", 0.5, 0.0, 1.0, 2)
        if ok:
            self._push_history()
            self.engine.adjust_active_layer("threshold", level=level)
            self.update_preview()

    # ---------- filters ----------
    def _filter(self, key, ask_amount):
        if not self.engine.layers:
            return
        amount = 1.0
        if ask_amount:
            default = {"oil": 0.4, "cartoon": 7.0, "sketch": 0.6, "pixelate": 0.25,
                       "noise": 0.3, "median": 0.4, "reduce_noise": 0.5}.get(key, 0.5)
            amount, ok = QInputDialog.getDouble(self, "Filter Amount", "Amount (0.1 - 2.0):",
                                                default, 0.05, 3.0, 2)
            if not ok:
                return
        self._push_history()
        self.status_label.setText(f"Applying filter: {key}...")
        QApplication.processEvents()
        self.engine.apply_filter_to_active(key, amount)
        self._record({"op": "filter", "key": key, "amount": float(amount)})
        self.update_preview()
        self.status_label.setText(f"Filter applied: {key}")

    # ---------- view ----------
    def toggle_split_view(self, checked):
        self.canvas.set_split_mode(checked)
        self.btn_split.blockSignals(True)
        self.btn_split.setChecked(checked)
        self.btn_split.blockSignals(False)
        if hasattr(self, "split_action"):
            self.split_action.blockSignals(True)
            self.split_action.setChecked(checked)
            self.split_action.blockSignals(False)

    def _toggle_checker(self, checked):
        self.canvas.show_checker = checked
        self.canvas.update()

    # ---------- files ----------
    def new_blank_canvas(self):
        dlg = CanvasSizeDialog("New Canvas", 1280, 800, self,
                               note="Choose the width and height of the new canvas.")
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        width, height = dlg.size()
        self._make_new_document(width, height)

    # ---------- project tabs ----------
    def _capture_doc(self):
        """Take a copy of the state of the project on screen."""
        doc = DocumentState()
        doc.engine = self.engine
        doc.history = self.history
        doc.redo_stack = self.redo_stack
        doc.doc_name = self._doc_name
        doc.dirty = self._dirty
        doc.selection_outline = self.selection_outline
        canvas = getattr(self, "canvas", None)
        if canvas is not None:
            doc.zoom = canvas.zoom
            doc.fit_mode = canvas.fit_mode
            doc.pan = QPointF(canvas.pan)
            doc.rotation = getattr(canvas, "rotation", 0.0)
            doc.pen_paths = copy.deepcopy(canvas.pen_paths)
            doc.pen_active = canvas.pen_active
            doc.path_points = [tuple(p) for p in canvas.path_points]
        doc.frame_mode = self.frame_mode
        doc.frame_items = self.frame_items
        doc.video_index = self.video_index
        doc.video = self.video
        doc.anim = self.anim
        doc.anim_export_type = self.anim_export_type
        doc.fps = float(self.video_fps.value()) if hasattr(self, "video_fps") else 12.0
        doc.video_frame_version = self._video_frame_version
        doc.autosaved_version = getattr(self, "_autosaved_version", -1)
        doc.kind = getattr(self, "_doc_kind", "image")
        if doc.kind == "3d" and hasattr(self, "view3d"):
            doc.scene = self.view3d.scene
        elif doc.kind == "audio" and hasattr(self, "audio_editor"):
            doc.audio = self.audio_editor.snapshot()
            doc.dirty = self.audio_editor.dirty
        return doc

    def _apply_doc(self, doc):
        """Put one project back on screen."""
        self.stop_play()
        kind = getattr(doc, "kind", "image")
        self._doc_kind = kind
        self._set_freecad_menus(kind == "3d")
        self._set_audio_menus(kind == "audio")
        stack = getattr(self, "center_stack", None)
        if stack is not None:
            if kind == "3d" and hasattr(self, "view3d"):
                self.view3d.set_scene(getattr(doc, "scene", None))
                stack.setCurrentWidget(self.view3d)
            elif kind == "audio" and hasattr(self, "audio_editor"):
                self.audio_editor.restore(getattr(doc, "audio", None))
                stack.setCurrentWidget(self.audio_editor)
            else:
                stack.setCurrentWidget(self.canvas)
        for widget, show in ((getattr(self, "tool_dock_widget", None), kind == "image"),
                             (getattr(self, "tool_dock", None), kind == "image"),
                             (getattr(self, "top_bar_widget", None), kind == "image"),
                             (getattr(self, "right_scroll", None), kind == "image"),
                             (getattr(self, "bottom_bar_widget", None), kind == "image")):
            if widget is not None:
                widget.setVisible(show)
        self.engine = doc.engine
        self.history = doc.history
        self.redo_stack = doc.redo_stack
        self._doc_name = doc.doc_name
        self._dirty = doc.dirty
        self.selection_outline = doc.selection_outline
        self.frame_mode = doc.frame_mode
        self.frame_items = doc.frame_items
        self.video_index = doc.video_index
        self.video = doc.video
        self.anim = doc.anim
        self.anim_export_type = doc.anim_export_type
        self._video_frame_version = doc.video_frame_version
        self._autosaved_version = getattr(doc, "autosaved_version", -1)
        self._thumb_cache = {}
        self._thumb_source = None
        self._thumb_count = -1
        self.canvas.selection_rect = None
        self.canvas.rotation = getattr(doc, "rotation", 0.0)
        self.canvas.zoom = max(0.02, min(32.0, doc.zoom))
        self.canvas.fit_mode = doc.fit_mode
        self.canvas.pan = QPointF(doc.pan)
        self.canvas.pen_paths = copy.deepcopy(
            getattr(doc, "pen_paths", []) or [])
        self.canvas.pen_active = getattr(doc, "pen_active", -1)
        if not (0 <= self.canvas.pen_active < len(self.canvas.pen_paths)):
            self.canvas.pen_active = (len(self.canvas.pen_paths) - 1
                                      if self.canvas.pen_paths else -1)
        self.canvas.path_points = [tuple(p) for p in
                                   (getattr(doc, "path_points", []) or [])]
        self.canvas.pen_selected = None
        self.canvas.pen_drag_index = None
        self.canvas.pen_handle_drag = None
        self.video_fps.setValue(min(60.0, max(1.0, doc.fps)))
        self._sync_controls()
        self.refresh_layer_list()
        self.after_selection_change()
        if kind == "image" and self._frame_source() is not None and self.frame_items:
            self.video_slider.setRange(0, max(0, self._frame_count() - 1))
            self.video_slider.setValue(min(self.video_index, self._frame_count() - 1))
            self.video_label.setText(
                f"Frame {self.video_index + 1} / {self._frame_count()}")
            self.video_panel.setVisible(True)
            self._update_filmstrip()
            self._update_onion()
        else:
            self.video_panel.setVisible(False)
            self.canvas.onion_pixmaps = []
        self.update_preview(0)
        self.canvas.update()
        self.update_zoom_label()
        self._sync_tab_name()
        self._update_title()

    def _blank_doc(self, width=1280, height=800):
        """A fresh, empty project."""
        doc = DocumentState()
        engine = PhotoshopEngine()
        engine.canvas_size = (int(width), int(height))
        bg = np.ones((int(height), int(width), 4), dtype=np.float32)
        engine.layers = [Layer("Background", bg)]
        engine.active_layer_idx = 0
        engine.groups = []
        engine.params = dict(DEFAULT_PARAMS)
        engine.selection = None
        doc.engine = engine
        return doc

    def menu_3d(self, workbench, command):
        """Run a 3D command from the menu bar, on the 3D tab."""
        try:
            if not hasattr(self, "view3d"):
                self.status_label.setText("The 3D editor is not ready yet.")
                return
            doc = None
            if getattr(self, "docs", None):
                doc = self.docs[self.current_doc]
            if doc is None or getattr(doc, "kind", "image") != "3d":
                self._open_object_editor()
            self.center_stack.setCurrentWidget(self.view3d)
            self.view3d.workbench_combo.setCurrentText(workbench)
            command() if callable(command) else getattr(self.view3d, command)()
        except Exception as exc:
            self.status_label.setText(f"The 3D command did not run: {exc}")

    def open_object_editor(self):
        """Open the 3D object editor in a new tab."""
        return self._open_object_editor()

    def open_audio_editor(self):
        """Open an empty audio editor in a new tab."""
        return self._open_audio_editor()

    def open_audio_file(self):
        """Choose a sound file and open it in a new audio tab."""
        path, _ = QFileDialog.getOpenFileName(self, "Open a Sound", "",
                                              AUDIO_OPEN_FILTER)
        if not path:
            return None
        return self._open_audio_editor(path)

    def _open_audio_editor(self, path=None):
        """Open the audio editor with a sound, or an empty one."""
        if getattr(self, "tab_bar", None) is None or not self.docs:
            return None
        data = rate = None
        if path:
            try:
                data, rate = read_audio_file(path)
            except Exception as exc:
                QMessageBox.critical(self, "Open Sound",
                                     f"Could not read this sound file:\n{exc}")
                return None
        self.docs[self.current_doc] = self._capture_doc()
        doc = self._blank_doc(640, 480)
        doc.kind = "audio"
        doc.audio = None
        count = sum(1 for d in self.docs
                    if getattr(d, "kind", "image") == "audio") + 1
        doc.doc_name = os.path.basename(path) if path else f"Audio {count}"
        self.docs.append(doc)
        index = len(self.docs) - 1
        self.tab_bar.blockSignals(True)
        self.tab_bar.addTab(doc.title())
        self.tab_bar.blockSignals(False)
        self.tab_bar.setCurrentIndex(index)
        self.tab_bar.setTabText(index, doc.title())
        if data is not None:
            self.audio_editor.load_data(data, rate, path, doc.doc_name)
        else:
            self.audio_editor.clear_all()
        self.status_label.setText(
            "Audio editor. Open a sound on the left, drag on the wave to select, "
            "then use the effects on the right.")
        return self.audio_editor

    def _start_tab(self):
        """The Start tab at the bottom: show the start page, as FreeCAD does."""
        for index, doc in enumerate(self.docs):
            if getattr(doc, "kind", "image") == "3d" and not doc.scene.objects:
                self.tab_bar.setCurrentIndex(index)
                self.view3d._show_start_page()
                return
        self._open_object_editor(None, None)

    def _open_object_editor(self, scene=None, name=None):
        """Open the 3D editor with a scene, or an empty one."""
        if getattr(self, "tab_bar", None) is None or not self.docs:
            return None
        self.docs[self.current_doc] = self._capture_doc()
        doc = self._blank_doc(640, 480)
        doc.kind = "3d"
        doc.scene = scene if scene is not None else Scene3D()
        count = sum(1 for d in self.docs
                    if getattr(d, "kind", "image") == "3d") + 1
        doc.doc_name = name or f"3D Object {count}"
        self.docs.append(doc)
        index = len(self.docs) - 1
        self.tab_bar.blockSignals(True)
        self.tab_bar.addTab(doc.title())
        self.tab_bar.blockSignals(False)
        self.tab_bar.setCurrentIndex(index)
        self.tab_bar.setTabText(index, doc.title())
        self._set_freecad_menus(True)
        self.status_label.setText(
            "3D object editor. Add a shape on the left, then export an STL or OBJ file.")
        return self.view3d

    def open_3d_object(self, path=None):
        """Open an STL or OBJ file in a new 3D tab."""
        if path is None:
            path, _ = QFileDialog.getOpenFileName(
                self, "Open 3D Object", "",
                "3D Object (*.stl *.obj);;STL Mesh (*.stl);;"
                "Wavefront OBJ (*.obj);;All Files (*)")
        if not path:
            return False
        try:
            tris = read_3d_triangles(path)
        except Exception as exc:
            QMessageBox.critical(self, "Open 3D Object",
                                 f"Could not read the file:\n{exc}")
            return False
        if not tris:
            QMessageBox.warning(self, "Open 3D Object",
                                "The file has no triangles to show.")
            return False
        note = ""
        if len(tris) > 20000:
            tris = tris[:20000]
            note = " The mesh is large, so the first 20000 triangles are shown."
        scene = Scene3D()
        obj = Obj3D("mesh", "Mesh")
        obj.mesh = np.array(tris, dtype=float)
        scene.objects.append(obj)
        scene.selected = 0
        scene.touch()
        name = os.path.basename(path) or "3D Object"
        editor = self._open_object_editor(scene, name)
        if editor is not None:
            editor.fit_view()
        self._add_recent(path)
        self.status_label.setText(
            f"Opened {os.path.basename(path)} with {len(tris)} triangles in the 3D editor."
            + note)
        return True

    def add_tab(self):
        """Open another project in a new tab."""
        if getattr(self, "tab_bar", None) is None or not self.docs:
            return
        self.docs[self.current_doc] = self._capture_doc()
        self.docs.append(self._blank_doc())
        index = len(self.docs) - 1
        self.tab_bar.blockSignals(True)
        self.tab_bar.addTab(self.docs[index].title())
        self.tab_bar.blockSignals(False)
        self.tab_bar.setCurrentIndex(index)
        self.status_label.setText(
            "New project tab. Copy and paste work in every tab.")

    def _tab_changed(self, index):
        if self._syncing_tabs or index < 0 or index >= len(self.docs):
            return
        if index == self.current_doc:
            return
        self._syncing_tabs = True
        try:
            self.docs[self.current_doc] = self._capture_doc()
            self.current_doc = index
            self._apply_doc(self.docs[index])
        finally:
            self._syncing_tabs = False

    def _ask_unsaved(self, names, title, subject):
        """Ask before unsaved work is lost. True when the user says yes."""
        if not names:
            return True
        if len(names) == 1:
            head = f"\"{names[0]}\" has unsaved work."
        else:
            head = "These projects have unsaved work:\n" + "\n".join(
                "• " + str(name) for name in names[:6])
            if len(names) > 6:
                head += f"\n… and {len(names) - 6} more"
        ans = QMessageBox.question(
            self, title, f"{head}\n\nClose {subject} and lose the changes?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        return ans == QMessageBox.StandardButton.Yes

    def close_tab(self, index):
        if index < 0 or index >= len(self.docs):
            return
        if len(self.docs) <= 1:
            self.status_label.setText(
                "A project must stay open. Use New Canvas to clear it.")
            return
        if index == self.current_doc:
            self.docs[index] = self._capture_doc()
        doc = self.docs[index]
        if doc.dirty and not self._ask_unsaved([doc.doc_name or "Untitled"],
                                               "Close Project", "this project"):
            return
        if getattr(doc, "kind", "image") == "audio" and index == self.current_doc:
            self.audio_editor.stop()
        if doc.video is not None:
            doc.video.close()
        if doc.anim is not None:
            doc.anim.close()
        self.docs.pop(index)
        self.tab_bar.blockSignals(True)
        self.tab_bar.removeTab(index)
        self.tab_bar.blockSignals(False)
        if index < self.current_doc:
            # A tab to the left went away, so the shown project moved down one.
            self.current_doc -= 1
        elif index == self.current_doc:
            self.current_doc = min(index, len(self.docs) - 1)
        self.current_doc = max(0, self.current_doc)
        self.tab_bar.blockSignals(True)
        self.tab_bar.setCurrentIndex(self.current_doc)
        self.tab_bar.blockSignals(False)
        self._apply_doc(self.docs[self.current_doc])

    def _tab_menu(self, pos):
        index = self.tab_bar.tabAt(pos)
        if index < 0:
            return
        menu = QMenu(self)
        act_close = menu.addAction("Close This Tab")
        act_close.triggered.connect(lambda: self.close_tab(index))
        act_new = menu.addAction("New Tab")
        act_new.triggered.connect(lambda: self.add_tab())
        menu.exec(self.tab_bar.mapToGlobal(pos))
        menu.deleteLater()

    def _sync_tab_name(self):
        bar = getattr(self, "tab_bar", None)
        if bar is None or self.current_doc < 0 or self.current_doc >= bar.count():
            return
        name = self._doc_name or "Untitled"
        if len(name) > 18:
            name = name[:17] + "…"
        if bar.tabText(self.current_doc) != name:
            bar.setTabText(self.current_doc, name)
        self._update_title()

    def _update_title(self):
        """Window title: the current project and a mark for unsaved work."""
        name = self._doc_name or "Untitled"
        mark = " • unsaved" if getattr(self, "_dirty", False) else ""
        self.setWindowTitle(f"{name}{mark} — OmniPixel Studio")

    def _make_new_document(self, width, height):
        if width * height > 120_000_000:
            QMessageBox.warning(self, "New Canvas",
                                "That canvas is too large. Use 12000 x 10000 or less.")
            return
        self.engine.canvas_size = (int(width), int(height))
        self.engine.selection = None
        self.engine.style_reference = None
        self.engine.params = dict(DEFAULT_PARAMS)
        bg = np.ones((int(height), int(width), 4), dtype=np.float32)
        self.engine.layers = [Layer("Background", bg)]
        self.engine.active_layer_idx = 0
        self.engine.groups = []
        self.engine.version = getattr(self.engine, "version", 0) + 1
        self._doc_name = "Untitled"
        self.selection_outline = []
        self.history = []
        self.redo_stack = []
        self.canvas.selection_rect = None
        self.canvas._clear_path()
        self._sync_controls()
        self.refresh_layer_list()
        self.canvas.fit_to_window()
        self.update_preview()
        self.status_label.setText(f"New canvas: {int(width)} x {int(height)} px")

    def open_image(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Open Photo or RAW", "",
            "All Supported (*.jpg *.jpeg *.png *.webp *.tiff *.tif *.bmp *.gif *.psd "
            "*.cr2 *.cr3 *.nef *.arw *.dng *.raf *.orf *.rw2);;"
            "3D Object (*.stl *.obj);;All Files (*)"
        )
        if path and path.lower().endswith((".stl", ".obj")):
            self.open_3d_object(path)
            return
        if path:
            try:
                self.engine.load_base_image(path)
                self.engine.params = dict(DEFAULT_PARAMS)
                self._doc_name = os.path.basename(path)
                self.history = []
                self.redo_stack = []
                self.canvas._clear_path()
                self._push_history()
                self._sync_controls()
                self.refresh_layer_list()
                self.after_selection_change()
                self.update_preview()
                self.canvas.fit_to_window()
                self._add_recent(path)
            except Exception as e:
                QMessageBox.critical(self, "Load Error", f"Could not open file:\n{e}")

    def import_image_as_layer(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Import Image as Layer", "",
            "All Supported (*.jpg *.jpeg *.png *.webp *.tiff *.tif *.bmp *.gif);;All Files (*)"
        )
        if path:
            try:
                self._push_history()
                self.engine.add_image_layer(path)
                self.refresh_layer_list()
                self.update_preview()
            except Exception as e:
                QMessageBox.critical(self, "Layer Error", f"Could not add layer:\n{e}")

    def save_project(self):
        if getattr(self, "_doc_kind", "image") == "audio":
            self.audio_editor.save_as()
            return
        if not self.engine.layers:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save Project", "omnipixel_project.omp",
                                              "OmniPixel Project (*.omp)")
        if not path:
            return
        if not path.lower().endswith(".omp"):
            path += ".omp"
        try:
            scene = (self.view3d.scene.to_dict()
                     if getattr(self, "_doc_kind", "image") == "3d" else None)
            self.engine.save_project(path, scene)
            self._doc_name = os.path.basename(path)
            self._dirty = False
            self.docs[self.current_doc] = self._capture_doc()
            self._drop_autosave(self.current_doc)
            self._sync_tab_name()
            self._update_title()
            self._add_recent(path)
            QMessageBox.information(self, "Project Saved", f"Project saved to:\n{path}")
        except Exception as e:
            QMessageBox.critical(self, "Save Error", f"Could not save project:\n{e}")

    def open_project(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open Project", "",
                                              "OmniPixel Project (*.omp);;All Files (*)")
        if not path:
            return
        self._load_project_file(path)

    def _load_project_file(self, path, quiet=False, doc_name=None):
        try:
            self.engine.load_project(path)
            self._show_loaded_scene()
            self._doc_name = doc_name or os.path.basename(path)
            self.history = []
            self.redo_stack = []
            self.canvas._clear_path()
            self._push_history()
            self._sync_controls()
            self.refresh_layer_list()
            self.after_selection_change()
            self.update_preview()
            self.canvas.fit_to_window()
            if not quiet:
                self._add_recent(path)
                self.status_label.setText(f"Opened {os.path.basename(path)}")
            self._sync_tab_name()
            self._update_title()
        except Exception as e:
            QMessageBox.critical(self, "Open Error", f"Could not open project:\n{e}")

    def load_style_ref(self):
        path, _ = QFileDialog.getOpenFileName(self, "Select Style DNA Reference", "",
                                              "Images (*.jpg *.jpeg *.png *.webp)")
        if path:
            self.engine.load_style_reference(path)
            QMessageBox.information(self, "Style DNA Loaded",
                                    "Reference color & tone DNA extracted!")

    def _numpy_to_pixmap(self, arr):
        h, w, ch = arr.shape
        fmt = QImage.Format.Format_RGBA8888 if ch == 4 else QImage.Format.Format_RGB888
        qimg = QImage(np.ascontiguousarray(arr).data, w, h, ch * w, fmt).copy()
        return QPixmap.fromImage(qimg)

    def update_preview(self, delay=None):
        """Ask the preview thread for a new picture. Quick calls are merged."""
        if not self.engine.layers or not hasattr(self, "canvas"):
            return
        if delay is None:
            delay = 70 if self.canvas.is_drawing else 16
        self._preview_timer.start(max(0, int(delay)))

    def _layer_fingerprint(self):
        """Cheap summary of every layer. Tells if the picture itself changed."""
        parts = []
        for layer in self.engine.layers:
            parts.append((id(layer.rgba), layer.visible, round(layer.opacity, 3),
                          layer.blend_mode, bool(layer.clipped), layer.group,
                          _small_signature(layer.rgba), _small_signature(layer.mask),
                          getattr(layer, "_paint_version", 0),
                          bool(layer_has_effects(layer))))
        for g in self.engine.groups:
            parts.append(("group", g.get("name"), bool(g.get("visible", True)),
                          round(float(g.get("opacity", 1.0)), 3), g.get("blend")))
        return tuple(parts)

    def _run_preview_job(self):
        if not self.engine.layers or not hasattr(self, "canvas"):
            return
        scale = self._preview_scale()
        snap = preview_snapshot(self.engine, scale)
        finger = self._layer_fingerprint()
        cached = self._preview_composite
        if (cached is not None and cached[0] == finger
                and abs(cached[1] - scale) < 1e-6):
            # Same pixels, only the sliders moved: skip the layer merge.
            snap["composite"] = cached[2]
            snap["alpha"] = cached[3] if len(cached) > 3 else None
        self._preview_fingerprint = finger
        self._preview_job_scale = scale
        self._pending_preview = snap
        self._start_preview_job()

    def _start_preview_job(self):
        if self._preview_thread is not None and self._preview_thread.isRunning():
            return
        if self._pending_preview is None:
            return
        snap = self._pending_preview
        self._pending_preview = None
        want_before = bool(getattr(self.canvas, "split_mode", False))

        def job():
            prev = build_preview_engine(snap)
            if snap.get("composite") is not None:
                key = (round(1.0, 6), prev.layer_key())
                prev._cached_composite = (key, snap["composite"])
                prev._cached_alpha = (key, snap.get("alpha"))
            after = prev.render(1.0)
            before = prev.render_unadjusted(1.0) if want_before else None
            comp = getattr(prev, "_cached_composite", None)
            alpha = None
            cached_alpha = getattr(prev, "_cached_alpha", None)
            if cached_alpha is not None:
                alpha = cached_alpha[1]
            return (straight_rgba(before, alpha) if before is not None else None,
                    straight_rgba(after, alpha), None if comp is None else comp[1], alpha)

        self._preview_thread = PreviewWorker(job, self)
        self._preview_thread.done.connect(self._on_preview_done)
        self._preview_thread.start()

    def _on_preview_done(self, before, after, comp, alpha, ok):
        if ok and after is not None and hasattr(self, "canvas"):
            if comp is not None:
                self._preview_composite = (self._preview_fingerprint,
                                           self._preview_job_scale, comp, alpha)
            if before is not None:
                self.canvas.before_pixmap = self._numpy_to_pixmap(before)
            self.canvas.set_after_pixmap(self._numpy_to_pixmap(after))
        self._start_preview_job()

    def render_preview_now(self):
        """Render the preview on this thread. Used by tests and exports."""
        if not self.engine.layers or not hasattr(self, "canvas"):
            return
        scale = self._preview_scale()
        before_arr = self.engine.render_unadjusted(preview_scale=scale)
        after_arr = self.engine.render(preview_scale=scale)
        _, alpha = self.engine._composite(scale)
        if before_arr is not None and after_arr is not None:
            self.canvas.set_pixmaps(self._numpy_to_pixmap(straight_rgba(before_arr, alpha)),
                                    self._numpy_to_pixmap(straight_rgba(after_arr, alpha)))

    def wait_for_previews(self):
        """Finish the waiting preview job now. Used by tests and exports."""
        if self._preview_timer.isActive():
            self._preview_timer.stop()
            self._run_preview_job()
        t = getattr(self, "_preview_thread", None)
        if t is not None and t.isRunning():
            t.wait(5000)

    def closeEvent(self, event):
        try:
            self.docs[self.current_doc] = self._capture_doc()
        except Exception:
            pass
        names = [doc.doc_name or "Untitled" for doc in self.docs
                 if doc.dirty and doc.engine is not None and doc.engine.layers]
        if not self._ask_unsaved(names, "Close OmniPixel Studio", "the app"):
            event.ignore()
            return
        if names:
            # The user chose to lose the work, so do not bring it back later.
            self._clear_autosave()
        self._close_video()
        t = getattr(self, "_preview_thread", None)
        if t is not None and t.isRunning():
            t.cancelled = True
            t.wait(3000)
        super().closeEvent(event)

    def export_image(self):
        if not self.engine.layers:
            return
        rgba = self.engine.render_rgba(preview_scale=1.0)
        if rgba is None:
            return
        clear_parts = bool(rgba[:, :, 3].min() < 250)
        if clear_parts:
            # Clear pixels need a file type that keeps them.
            filters = (
                "PNG Lossless (*.png);;WebP (*.webp);;TIFF (*.tiff);;"
                "JPEG (*.jpg);;PDF Document (*.pdf);;BMP (*.bmp);;ICO Icon (*.ico)"
            )
            start = "omnipixel_export.png"
        else:
            filters = (
                "JPEG (*.jpg);;PNG Lossless (*.png);;WebP (*.webp);;TIFF (*.tiff);;"
                "PDF Document (*.pdf);;BMP (*.bmp);;ICO Icon (*.ico)"
            )
            start = "omnipixel_export"
        path, chosen = QFileDialog.getSaveFileName(self, "Universal Export", start, filters)
        if not path:
            return
        try:
            ext = os.path.splitext(path)[1].lower()
            if not ext:
                path += ".png" if clear_parts else ".jpg"
                ext = os.path.splitext(path)[1].lower()
            keeps_alpha = ext in (".png", ".webp", ".tif", ".tiff", ".tga", ".ppm")
            if keeps_alpha:
                img = Image.fromarray(rgba)
            else:
                # No clear pixels in these files, so lay the picture on white.
                flat = rgba[:, :, :3].astype(np.float32) / 255.0
                a = rgba[:, :, 3:4].astype(np.float32) / 255.0
                flat = flat * a + (1.0 - a)
                img = Image.fromarray(
                    np.clip(flat * 255.0, 0, 255).round().astype(np.uint8))
            kwargs = {}
            if ext in (".jpg", ".jpeg", ".webp"):
                q, ok = QInputDialog.getInt(self, "Export Quality", "Quality (1-100):", 95, 1, 100)
                kwargs["quality"] = q if ok else 95
            save_image_pil(img, path, kwargs.get("quality", 95))
            QMessageBox.information(self, "Export Complete",
                                    f"Saved full-resolution file to:\n{path}")
        except Exception as e:
            QMessageBox.critical(self, "Export Error", f"Could not export:\n{e}")

    def _preview_scale(self):
        """Preview size follows the canvas on screen, so big images stay quick."""
        cw, ch = self.engine.canvas_size or (0, 0)
        if not cw or not ch:
            return 0.5
        c = getattr(self, "canvas", None)
        view_w = 900.0
        zoomed = False
        if c is not None:
            if c.width() > 50:
                view_w = float(c.width())
            if not c.fit_mode:
                zoomed = True
                view_w = max(view_w, cw * c.view_scale)
        scale = max(0.1, min(1.0, view_w / float(cw)))
        pixels = float(cw) * float(ch)
        base_cap, zoom_cap = 2_500_000.0, 6_000_000.0
        for _label, key, mode_base, mode_zoom in PERFORMANCE_MODES:
            if key == getattr(self, "performance", DEFAULT_PERFORMANCE):
                base_cap, zoom_cap = float(mode_base), float(mode_zoom)
                break
        cap = zoom_cap if zoomed else base_cap
        if pixels * scale * scale > cap:
            scale = max(0.1, (cap / pixels) ** 0.5)
        return scale

    def open_performance(self):
        """Let the user pick how much memory the preview may use."""
        dlg = PerformanceDialog(getattr(self, "performance", DEFAULT_PERFORMANCE), self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self.performance = dlg.chosen()
        GPU_COLOUR_ON["on"] = dlg.gpu_wanted()
        self._save_tool_layout()
        self.update_preview(0)
        self.status_label.setText(
            f"Speed: {PERFORMANCE_LABELS.get(self.performance, 'Balanced')}. "
            "The app keeps this choice.")

    def layer_style(self):
        layer = self.engine.active_layer()
        if layer is None:
            QMessageBox.information(self, "Layer Style", "Select a layer first.")
            return
        dlg = LayerStyleDialog(layer.effects, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self._push_history()
        layer.effects = dlg.result_effects()
        self.refresh_layer_list()
        self.update_preview()
        self.status_label.setText("Layer style applied." if layer_has_effects(layer)
                                  else "Layer style removed.")

    def export_psd(self):
        if not self.engine.layers:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export Layers as PSD",
                                              "omnipixel_layers.psd", "Photoshop PSD (*.psd)")
        if not path:
            return
        if not path.lower().endswith(".psd"):
            path += ".psd"
        try:
            self.engine.export_psd(path)
            self._add_recent(path)
            QMessageBox.information(self, "PSD Saved", f"Saved a layered PSD to:\n{path}")
        except Exception as e:
            QMessageBox.critical(self, "PSD Error", f"Could not save PSD:\n{e}")

    def export_normal_map(self):
        if not self.engine.layers:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save 3D Normal Map", "normal_map.png",
                                              "PNG (*.png)")
        if path:
            rendered = self.engine.render(preview_scale=1.0).astype(np.float32) / 255.0
            gray = cv2.cvtColor(rendered, cv2.COLOR_RGB2GRAY)
            dx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
            dy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
            dz = np.ones_like(gray) * 0.5
            norm = np.sqrt(dx ** 2 + dy ** 2 + dz ** 2)
            normal_map = np.dstack((-dx / norm, -dy / norm, dz / norm))
            normal_rgb = ((normal_map + 1.0) * 0.5 * 255.0).astype(np.uint8)
            Image.fromarray(normal_rgb).save(path)
            QMessageBox.information(self, "3D Map Exported", f"Normal map saved to:\n{path}")

    def export_height_map(self):
        if not self.engine.layers:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save Height / Depth Map",
                                              "height_map.png", "PNG (*.png)")
        if path:
            rendered = self.engine.render(preview_scale=1.0).astype(np.float32) / 255.0
            gray = cv2.cvtColor(rendered, cv2.COLOR_RGB2GRAY)
            blur = cv2.GaussianBlur(gray, (0, 0), 2.0)
            height = np.clip(0.5 + (gray - blur) * 3.0, 0, 1)
            Image.fromarray((height * 255).astype(np.uint8)).save(path)
            QMessageBox.information(self, "Height Map Exported", f"Height map saved to:\n{path}")

    # ---------- help ----------
    def _show_help(self):
        HelpGuideDialog(self).exec()

    def check_for_updates(self, manual=True):
        """Ask GitHub for the newest release. The window never waits for it."""
        worker = getattr(self, "_update_worker", None)
        if worker is not None and worker.isRunning():
            if manual:
                self.status_label.setText("Already looking for an update...")
            return
        if manual:
            self.status_label.setText("Looking for an update on GitHub...")
        worker = UpdateChecker(self)
        worker.done.connect(
            lambda info, err: self._update_checked(info, err, manual))
        self._update_worker = worker
        worker.start()

    def _update_checked(self, info, err, manual):
        """Decide what to say after the GitHub answer arrives."""
        if err or not info:
            if manual:
                QMessageBox.warning(self, "Check for Updates",
                                    "Could not reach GitHub.\n\n"
                                    + (err or "GitHub gave no answer."))
                self.status_label.setText("The update check failed.")
            return
        newest = parse_version(info.get("tag"))
        if newest and newest > parse_version(APP_VERSION):
            self.status_label.setText("Version " + info.get("label", "") + " is ready to install.")
            UpdateDialog(self, info).exec()
        elif manual:
            QMessageBox.information(self, "Check for Updates",
                                    f"You have the newest version ({APP_VERSION}).")
            self.status_label.setText("You have the newest version.")

    def _show_about(self):
        QMessageBox.information(
            self, "About OmniPixel",
            f"OmniPixel Studio {APP_VERSION}\n\n"
            "A Photoshop-class layer editor built with PyQt6, NumPy, OpenCV and Pillow.\n\n"
            "Layer stack with 26 blend modes, masks and layer styles, non-destructive\n"
            "tone, color and detail adjustments, selection tools, 25 filters, editable\n"
            "pen paths, brush presets with angle and dual tip, undo history, RAW import,\n"
            "project save/load, layered PSD export and 3D map export.\n\n"
            "Note: this is an independent editor that follows Photoshop's workflow.\n"
            "It does not include Adobe code or cloud services."
        )


def run_selfcheck(out_path):
    """Check the built app from the inside: menu bar, plane pick, Exact Solid."""
    app = QApplication.instance() or QApplication(sys.argv[:1])
    win = OmniPixelApp()
    win.resize(1400, 900)
    win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    win.show()
    app.processEvents()
    result = {"menus": [], "plane": None, "engine": None, "volume": None,
              "info": "", "stage": "start", "start_page": False}
    try:
        starter = win._open_object_editor(Scene3D(), "Self Check Start")
        app.processEvents()
        result["start_page"] = not starter.start_page.isHidden()
        result["stage"] = "start page"
        scene = Scene3D()
        for hole, name in ((False, "Pad"), (True, "Pocket")):
            size = 30.0 if hole else 60.0
            obj = Obj3D("prism", name)
            obj.profile = [(-size / 2.0, -size / 2.0), (size / 2.0, -size / 2.0),
                           (size / 2.0, size / 2.0), (-size / 2.0, size / 2.0)]
            obj.size = [size, size, 20.0]
            obj.pos = [0.0, 0.0, 10.0]
            obj.pad_source = "Sketch"
            obj.pad_depth = 20.0
            obj.hole = hole
            obj.assembly = "Body"
            scene.objects.append(obj)
        scene.assemblies["Body"] = {"visible": True}
        scene.touch()
        result["engine"] = str(find_freecad_cmd())
        editor = win._open_object_editor(scene, "Self Check")
        editor.refresh()
        app.processEvents()
        result["stage"] = "menus"
        result["menus"] = [a.text() for a in win.menuBar().actions()
                           if a.isVisible() and not a.isSeparator()]
        result["stage"] = "plane"
        plane = None
        for top_index in range(editor.tree.topLevelItemCount()):
            top = editor.tree.topLevelItem(top_index)
            for child_index in range(top.childCount()):
                node = top.child(child_index)
                for sub_index in range(node.childCount()):
                    if node.child(sub_index).text(0) == "XZ_Plane":
                        plane = node.child(sub_index)
                        top.setExpanded(True)
                        node.setExpanded(True)
        if plane is not None:
            editor.tree.setCurrentItem(plane)
            plane.setSelected(True)
            editor._tree_selection_changed()
        result["plane"] = editor.sketch_plane.currentData()
        result["stage"] = "icons"
        result["icon_folder"] = freecad_icon_folder()
        result["missing_icons"] = sorted(
            name for name, file_name in FREECAD_ICON_FILES.items()
            if freecad_icon_pixmap(file_name, 24) is None)
        result["stage"] = "exact solid"
        made = editor.exact_solid()
        if made is not None:
            result["volume"] = round(float(mesh_volume(made.mesh)), 1)
        result["info"] = editor.info.text()
        result["stage"] = "image tab"
        win.tab_bar.setCurrentIndex(0)
        for _ in range(4):
            app.processEvents()
        result["image_menus"] = [a.text() for a in win.menuBar().actions()
                                 if a.isVisible() and not a.isSeparator()]
        result["stage"] = "done"
    except Exception as exc:
        result["error"] = "%s: %s" % (type(exc).__name__, exc)
    wanted = ["&File", "&Edit", "&View", "&Tools", "&Macro", "&Sketch",
              "&Part Design", "&Windows", "&Help"]
    image_menus = result.get("image_menus") or []
    result["ok"] = (result.get("error") is None
                    and result["menus"] == wanted
                    and "&Image" in image_menus
                    and "&Sketch" not in image_menus
                    and "&Part Design" not in image_menus
                    and result.get("start_page")
                    and result["plane"] == "xz"
                    and not result.get("missing_icons")
                    and result["volume"] is not None)
    try:
        with open(out_path, "w", encoding="utf-8") as handle:
            json.dump(result, handle, indent=1)
    except Exception as exc:
        print("self check could not write the report:", exc)
        result["ok"] = False
        result["error"] = str(exc)
    # A plain exit is not reliable after a 3D tab is torn down, so leave hard.
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0 if result["ok"] else 2)


def main():
    if "--selfcheck" in sys.argv:
        index = sys.argv.index("--selfcheck")
        target = sys.argv[index + 1] if len(sys.argv) > index + 1 else "selfcheck.json"
        sys.exit(0 if run_selfcheck(target) else 2)
    app = QApplication(sys.argv)
    window = OmniPixelApp()
    window.show()
    if window.auto_update and not os.environ.get("OMNIPIXEL_NO_UPDATE"):
        QTimer.singleShot(6000, lambda: window.check_for_updates(False))
    if len(sys.argv) > 1 and os.path.isfile(sys.argv[1]):
        path = sys.argv[1]
        QTimer.singleShot(400, lambda: window.open_path(path))
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
