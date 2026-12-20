"""Run the tone, colour and detail steps on a graphics card.

ONNX Runtime with the DirectML provider reaches AMD, Intel and NVIDIA cards on
Windows 10 and Windows 11. The graphs are built once by
tools/build_card_graph.py and shipped in assets/.

The full graph is kept as a fallback. Four compact graphs skip the hue and
detail steps when a picture does not use them, so the card starts sooner.

When ONNX Runtime or a graph is missing, every function here says "no" and
the app does the work on the CPU. Nothing here is required for the app to run.
"""

from __future__ import annotations

import os
import sys
import threading
from typing import Any, Mapping, Optional

import numpy as np

GRAPH_NAME = "omp_tone_colour.onnx"

# Compact graphs, selected by the steps that are in use.
GRAPH_VARIANTS = {
    "light": "omp_tone_colour_light.onnx",
    "hue": "omp_tone_colour_hue.onnx",
    "detail": "omp_tone_colour_detail.onnx",
    "hue_detail": "omp_tone_colour_hue_detail.onnx",
}

# The order of the numbers in the "params" input of the full graph.
PARAM_KEYS = ("exposure", "contrast", "highlights", "shadows", "blacks", "whites",
              "gamma", "temperature", "tint", "hue", "hue_on", "saturation",
              "vibrance", "lightness", "clarity", "dehaze", "sharpness",
              "deblur_strength")

# The order of the numbers in the compact graphs.
BASE_KEYS = ("exposure", "contrast", "highlights", "shadows", "blacks", "whites",
             "gamma", "temperature", "tint", "saturation", "vibrance",
             "lightness")
HUE_KEYS = ("hue", "hue_on")
DETAIL_CARD_KEYS = ("clarity", "sharpness", "deblur_strength")

# The values that leave a step alone.
NEUTRAL = {"contrast": 1.0, "gamma": 1.0, "saturation": 1.0}

# The steps the full graph does.
TONE_KEYS = ("exposure", "contrast", "highlights", "shadows", "blacks", "whites",
             "gamma", "temperature", "tint", "hue", "saturation", "vibrance",
             "lightness")
DETAIL_KEYS = ("clarity", "dehaze", "sharpness", "deblur_strength")

# The haze reading needs the mean of the whole picture. The graph sees the
# border it was given, so its mean is a little different. When haze is on, the
# CPU does these three steps instead, in the same order as always.
HAZE_TAIL = ("dehaze", "sharpness", "deblur_strength")

# The card providers to try, best first. The CPU provider is not in this list:
# numpy is quicker than ONNX Runtime on the CPU, so the app uses numpy there.
CARD_PROVIDERS = ("DmlExecutionProvider", "CUDAExecutionProvider",
                  "ROCMExecutionProvider", "MIGraphXExecutionProvider")

_LOCK = threading.RLock()
_STATE = {"checked": False, "session": None, "provider": "", "reason": "",
          "version": "", "graph": ""}
_SESSIONS: dict[str, dict[str, Any]] = {}


def _graph_folder_path(name: str) -> str:
    """Where a shipped graph file is, or "" when it is missing."""
    here = os.path.dirname(os.path.abspath(__file__))
    frozen = getattr(sys, "_MEIPASS", "") or ""
    for folder in (os.path.join(here, "assets"), here,
                   os.path.join(frozen, "assets"), frozen):
        if not folder:
            continue
        path = os.path.join(folder, name)
        if os.path.isfile(path):
            return path
    return ""


def graph_path() -> str:
    """Where the full graph file is, or "" when it is missing."""
    return _graph_folder_path(GRAPH_NAME)


def variant_graph_path(name: str) -> str:
    """Where one compact graph file is, or "" when it is missing."""
    return _graph_folder_path(GRAPH_VARIANTS.get(name, name))


def _primary_graph_name() -> str:
    """The graph used for the status text: the fastest one present."""
    light = GRAPH_VARIANTS["light"]
    return light if _graph_folder_path(light) else GRAPH_NAME


def status() -> dict[str, Any]:
    """What the card path found. The answer is kept after the first look."""
    with _LOCK:
        if not _STATE["checked"]:
            state = _open_named_session(_primary_graph_name())
            _STATE.update(state)
            _STATE["checked"] = True
        return dict(_STATE)


def _open_named_session(name: str) -> dict[str, Any]:
    """Open one graph on the best card provider this computer has."""
    with _LOCK:
        state = _SESSIONS.get(name)
        if state is not None:
            return state
        state = {"checked": True, "session": None, "provider": "", "reason": "",
                 "version": "", "graph": ""}
        _SESSIONS[name] = state
        try:
            import onnxruntime as ort
        except Exception as exc:
            state["reason"] = f"ONNX Runtime is not installed ({exc})."
            return state
        state["version"] = str(getattr(ort, "__version__", ""))
        path = _graph_folder_path(name)
        if not path:
            state["reason"] = f"The card graph file {name} is missing."
            return state
        state["graph"] = path
        try:
            have = set(ort.get_available_providers())
        except Exception:
            have = set()
        wanted = [provider for provider in CARD_PROVIDERS if provider in have]
        if not wanted:
            state["reason"] = ("ONNX Runtime found no graphics card provider. "
                               "Update the graphics card driver.")
            return state
        try:
            options = ort.SessionOptions()
            options.log_severity_level = 3
        except Exception:
            options = None
        for provider in wanted:
            try:
                if options is not None:
                    session = ort.InferenceSession(
                        path, sess_options=options, providers=[provider])
                else:
                    session = ort.InferenceSession(path, providers=[provider])
            except Exception:
                continue
            used = list(session.get_providers() or [])
            if not used or used[0] == "CPUExecutionProvider":
                continue
            state["session"] = session
            state["provider"] = used[0]
            state["reason"] = ""
            return state
        state["reason"] = ("The graphics card driver would not open the card "
                           "graph. Update the driver.")
        return state


def _open_session():
    """Legacy helper: open the full graph and update the status record."""
    _STATE.update(_open_named_session(GRAPH_NAME))
    _STATE["checked"] = True
    return _STATE


def provider_label(name: Any) -> str:
    """A short name a person can read."""
    return {
        "DmlExecutionProvider": "DirectML",
        "CUDAExecutionProvider": "NVIDIA CUDA",
        "ROCMExecutionProvider": "AMD ROCm",
        "MIGraphXExecutionProvider": "AMD MIGraphX",
    }.get(str(name or ""), str(name or ""))


def handled_keys(p: Mapping[str, Any]) -> tuple[str, ...]:
    """The steps the full graph does for these values. The CPU skips them."""
    keys = list(TONE_KEYS) + list(DETAIL_KEYS)
    if float(p.get("dehaze", 0.0) or 0.0) > 0.0:
        keys = [key for key in keys if key not in HAZE_TAIL]
    return tuple(keys)


def _param(p, key):
    """One number for the graph, with the neutral value when it is missing."""
    if key == "hue_on":
        return 1.0 if float(p.get("hue", 0.0) or 0.0) != 0.0 else 0.0
    return float(p.get(key, NEUTRAL.get(key, 0.0)) or 0.0)


# The widest blur in the detail graphs reaches 20 pixels. The picture gets a
# border of real pixels that wide, so a graph never has to invent an edge. The
# result then matches the CPU, edge included. The light and hue graphs do no
# spatial work, so they need no border.
PAD = 20


def _variant_name(use_hue: bool, use_detail: bool) -> str:
    if use_hue and use_detail:
        return "hue_detail"
    if use_hue:
        return "hue"
    if use_detail:
        return "detail"
    return "light"


def _use_hue(p: Mapping[str, Any]) -> bool:
    return float(p.get("hue", 0.0) or 0.0) != 0.0


def _use_detail(p: Mapping[str, Any]) -> bool:
    """True when a compact graph can do a detail step that is switched on."""
    clarity = float(p.get("clarity", 0.0) or 0.0)
    if clarity > 0.0:
        return True
    if float(p.get("dehaze", 0.0) or 0.0) > 0.0:
        # The CPU does dehaze, sharpness and deblur together after the card.
        return False
    return any(float(p.get(key, 0.0) or 0.0) > 0.0
               for key in ("sharpness", "deblur_strength"))


def _variant_params(p: Mapping[str, Any], use_hue: bool,
                    use_detail: bool) -> np.ndarray:
    values = [_param(p, key) for key in BASE_KEYS]
    if use_hue:
        values.extend(_param(p, key) for key in HUE_KEYS)
    if use_detail:
        dehaze = float(p.get("dehaze", 0.0) or 0.0)
        values.append(_param(p, "clarity"))
        if dehaze > 0.0:
            # The CPU does these two steps with dehaze, so the card leaves
            # them alone here.
            values.extend((0.0, 0.0))
        else:
            values.append(_param(p, "sharpness"))
            values.append(_param(p, "deblur_strength"))
    return np.array(values, dtype=np.float32)


def _variant_handled(p: Mapping[str, Any], use_hue: bool,
                     use_detail: bool) -> tuple[str, ...]:
    keys = list(BASE_KEYS)
    if use_hue:
        keys.append("hue")
    if use_detail:
        keys.append("clarity")
        if float(p.get("dehaze", 0.0) or 0.0) <= 0.0:
            keys.extend(("sharpness", "deblur_strength"))
    return tuple(keys)


def _run_graph(session, rgb: np.ndarray, params: np.ndarray,
               pad: int) -> Optional[np.ndarray]:
    height, width = rgb.shape[:2]
    if pad:
        if height <= pad or width <= pad:
            return None
        work = np.pad(rgb, ((pad, pad), (pad, pad), (0, 0)), mode="reflect")
    else:
        work = rgb
    batch = np.ascontiguousarray(np.transpose(work, (2, 0, 1))[None],
                                 dtype=np.float32)
    out = session.run(None, {"image": batch, "params": params})[0]
    out = np.transpose(out[0], (1, 2, 0))
    if pad:
        out = out[pad:pad + height, pad:pad + width]
    return np.ascontiguousarray(out, dtype=np.float32)


def _log_card_error(context, exc=None):
    try:
        import omp_support
        omp_support.log_error(context, exc)
    except Exception:
        pass


def tone_colour_with_keys(img: np.ndarray,
                          p: Mapping[str, Any]):
    """Do the tone, colour and detail steps on a card.

    Returns (image, handled). handled names the steps the card did, so the CPU
    can skip them. Returns (None, ()) when the CPU must do all of them.
    """
    rgb = img[:, :, :3]
    height, width = rgb.shape[:2]
    if height < 1 or width < 1:
        return None, ()
    use_hue = _use_hue(p)
    use_detail = _use_detail(p)
    name = _variant_name(use_hue, use_detail)
    state = _open_named_session(GRAPH_VARIANTS[name])
    session = state.get("session")
    if session is not None:
        try:
            params = _variant_params(p, use_hue, use_detail)
            out = _run_graph(session, rgb, params, PAD if use_detail else 0)
            if out is not None:
                return out, _variant_handled(p, use_hue, use_detail)
        except Exception as exc:
            _log_card_error("Compact card graph %s" % name, exc)
    # Fall back to the full graph when a compact file is missing or will not
    # run. It does every step in one pass.
    state = _open_named_session(GRAPH_NAME)
    session = state.get("session")
    if session is not None:
        try:
            params = np.array([_param(p, key) for key in PARAM_KEYS],
                              dtype=np.float32)
            if float(p.get("dehaze", 0.0) or 0.0) > 0.0:
                for key in HAZE_TAIL:
                    params[PARAM_KEYS.index(key)] = 0.0
            out = _run_graph(session, rgb, params, PAD)
            if out is not None:
                return out, handled_keys(p)
        except Exception as exc:
            _log_card_error("Full card graph", exc)
    return None, ()


def tone_colour(img: np.ndarray,
                p: Mapping[str, Any]) -> Optional[np.ndarray]:
    """Do the tone, colour and detail steps on a card.

    img is float32 (H, W, 3 or 4). Returns float32 RGB (H, W, 3), or None
    when the CPU must do the work.
    """
    out, _done = tone_colour_with_keys(img, p)
    return out


# ----------------------------------------------------------------------------
# Layer compositing on the card
# ----------------------------------------------------------------------------
# The graph in assets/omp_blend.onnx blends a top layer over the base layer
# for every blend mode, then lays the top over the base with a per-pixel
# alpha. One graph serves all 26 modes: the mode is a one-hot input.
#
# The caller folds the layer opacity, the layer alpha and the layer mask into
# one alpha array. The graph does not touch anything else: the app still owns
# the layer order, groups, adjustment layers and layer effects.
GRAPH_BLEND_NAME = "omp_blend.onnx"

# Must match the order in tools/build_blend_graph.py.
BLEND_MODES = (
    "Normal", "Darken", "Multiply", "Color Burn", "Linear Burn", "Darker Color",
    "Lighten", "Screen", "Color Dodge", "Linear Dodge (Add)", "Lighter Color",
    "Overlay", "Soft Light", "Hard Light", "Vivid Light", "Linear Light",
    "Pin Light", "Hard Mix", "Difference", "Exclusion", "Subtract", "Divide",
    "Hue", "Saturation", "Color", "Luminosity",
)

# The app can turn the card blend off, like GPU_COLOUR_ON. Small pictures and
# small previews stay on the CPU, where there is no card transfer cost.
BLEND_CARD_ON = {"on": True}
BLEND_MIN_PIXELS = 2_000_000

_BLEND_LOCK = threading.RLock()
_BLEND_RUN_LOCK = threading.RLock()
_BLEND_SESSIONS = {}


def _blend_graph_path():
    """Where the shipped blend graph file is, or "" when it is missing."""
    return _graph_folder_path(GRAPH_BLEND_NAME)


def _log_blend_error(context, exc=None):
    """Write a card blend failure to the app log. Never raises."""
    _log_card_error(context, exc)


def _open_blend_session(allow_cpu=False):
    """Open the blend graph once. The answer is kept for this session.

    allow_cpu is for checks and tests only: the app never sends layer work to
    the CPU provider, because numpy is quicker there.
    """
    key = "cpu" if allow_cpu else "gpu"
    with _BLEND_LOCK:
        state = _BLEND_SESSIONS.get(key)
        if state is not None:
            return state
        state = {"checked": True, "session": None, "provider": "",
                 "reason": "", "version": "", "graph": ""}
        _BLEND_SESSIONS[key] = state
        try:
            import onnxruntime as ort
        except Exception as exc:
            state["reason"] = f"ONNX Runtime is not installed ({exc})."
            return state
        state["version"] = str(getattr(ort, "__version__", ""))
        path = _blend_graph_path()
        if not path:
            state["reason"] = f"The blend graph file {GRAPH_BLEND_NAME} is missing."
            return state
        state["graph"] = path
        if allow_cpu:
            wanted = ["CPUExecutionProvider"]
        else:
            try:
                have = set(ort.get_available_providers())
            except Exception:
                have = set()
            wanted = [name for name in CARD_PROVIDERS if name in have]
            if not wanted:
                state["reason"] = ("ONNX Runtime found no graphics card provider. "
                                   "Update the graphics card driver.")
                return state
        for name in wanted:
            try:
                session = ort.InferenceSession(path, providers=[name])
            except Exception as exc:
                _log_blend_error("Card blend session with %s" % name, exc)
                continue
            used = list(session.get_providers() or [])
            if not used or used[0] != name:
                continue
            if not allow_cpu and used[0] == "CPUExecutionProvider":
                continue
            state["session"] = session
            state["provider"] = used[0]
            state["reason"] = ""
            return state
        if not allow_cpu:
            state["reason"] = ("The graphics card driver would not open the "
                               "blend graph. Update the driver.")
        else:
            state["reason"] = "The blend graph would not open on the CPU."
        return state


def blend_status() -> dict[str, Any]:
    """What the card blend path found. The answer is kept after the first look."""
    return dict(_open_blend_session(False))


def blend_card_ready(allow_cpu: bool = False) -> bool:
    """True when the blend graph has a working session."""
    state = _open_blend_session(bool(allow_cpu))
    return state["session"] is not None


def _alpha_array(alpha, height, width):
    """One alpha map, shape (H, W, 1), float32."""
    a = np.asarray(alpha, dtype=np.float32)
    if a.ndim == 0:
        a = np.full((height, width, 1), float(a), dtype=np.float32)
    elif a.ndim == 2:
        a = a[:, :, None]
    elif a.ndim == 3:
        if a.shape[2] == 1:
            pass
        elif a.shape[2] >= 3:
            a = a[:, :, 3:4]
        else:
            return None
    else:
        return None
    if a.ndim == 2:
        a = a[:, :, None]
    if a.shape[0] != height or a.shape[1] != width:
        return None
    return np.ascontiguousarray(a, dtype=np.float32)


def blend_layer_card(base_rgb: np.ndarray, top_rgb: np.ndarray,
                     alpha: Any, mode: str, allow_cpu: bool = False,
                     min_pixels: Optional[int] = None) -> Optional[np.ndarray]:
    """Blend one layer over the picture, on the card.

    base_rgb: float32 (H, W, 3), the picture under the layer, in [0, 1]
    top_rgb:  float32 (H, W, 3), the layer colour, in [0, 1]
    alpha:    float32 (H, W) or (H, W, 1), or a scalar. Fold the layer opacity,
              the layer alpha and the layer mask into this one array first.
    mode:     one of BLEND_MODES

    Returns the new picture as float32 (H, W, 3), equal to
    blend(base, top) * alpha + base * (1 - alpha), or None when the card path
    cannot do the work and the CPU must do it.
    """
    if not BLEND_CARD_ON["on"]:
        return None
    if mode not in BLEND_MODES:
        return None
    try:
        base = np.asarray(base_rgb, dtype=np.float32)
        top = np.asarray(top_rgb, dtype=np.float32)
        if base.ndim != 3 or base.shape[2] != 3 or top.shape != base.shape:
            return None
        height, width = int(base.shape[0]), int(base.shape[1])
        if height < 1 or width < 1:
            return None
        limit = BLEND_MIN_PIXELS if min_pixels is None else int(min_pixels)
        if not allow_cpu and height * width < limit:
            return None
        a = _alpha_array(alpha, height, width)
        if a is None:
            return None
        state = _open_blend_session(bool(allow_cpu))
        session = state["session"]
        if session is None:
            return None
        one_hot = np.zeros((1, len(BLEND_MODES)), dtype=np.float32)
        one_hot[0, BLEND_MODES.index(mode)] = 1.0
        base_b = np.ascontiguousarray(np.transpose(base, (2, 0, 1))[None],
                                      dtype=np.float32)
        top_b = np.ascontiguousarray(np.transpose(top, (2, 0, 1))[None],
                                     dtype=np.float32)
        alpha_b = np.ascontiguousarray(np.transpose(a, (2, 0, 1))[None],
                                       dtype=np.float32)
        # One inference at a time: the DirectML driver can crash when two
        # threads run the same card session together.
        with _BLEND_RUN_LOCK:
            out = session.run(None, {"base": base_b, "top": top_b,
                                     "alpha": alpha_b, "mode": one_hot})[0]
        out = np.transpose(out[0], (1, 2, 0))
        return np.ascontiguousarray(out, dtype=np.float32)
    except Exception as exc:
        _log_blend_error("Card blend for mode %s" % (mode,), exc)
        return None
