"""Fast pixel blending for the layer stack.

Two paths give the same result:

* a NumPy path that always works, with fewer copies than the old code;
* an optional compiled path (Numba). It is loaded the first time a big
  picture needs it, and only when Numba is installed. Set OMNIPIXEL_NO_JIT=1
  to turn it off. Without Numba the app uses the NumPy path and still runs.

The mode names and the maths match the old ``blend_rgb`` in omnipixel-v5.py,
so pictures keep their look.
"""

from __future__ import annotations

import os
import threading
from typing import Any, Optional

import numpy as np

# The 26 modes, in the same order as BLEND_MODES in omnipixel-v5.py.
MODES = (
    "Normal", "Darken", "Multiply", "Color Burn", "Linear Burn", "Darker Color",
    "Lighten", "Screen", "Color Dodge", "Linear Dodge (Add)", "Lighter Color",
    "Overlay", "Soft Light", "Hard Light", "Vivid Light", "Linear Light",
    "Pin Light", "Hard Mix", "Difference", "Exclusion", "Subtract", "Divide",
    "Hue", "Saturation", "Color", "Luminosity",
)
MODE_CODES = {name: index for index, name in enumerate(MODES)}
MODE_CODES["Add"] = MODE_CODES["Linear Dodge (Add)"]
_ALIASES = {"Add": "Linear Dodge (Add)"}

# Pictures smaller than this stay on NumPy: the compiled kernel is not worth
# the switch for a small picture.
JIT_MIN_PIXELS = 120_000

# One compiled kernel handles every mode through a mode number.
_JIT = {"state": "idle", "blend": None, "over": None, "reason": ""}
_JIT_LOCK = threading.Lock()


def mode_code(mode: str) -> int:
    """A number for a blend mode name. Unknown names act as Normal."""
    return MODE_CODES.get(mode, 0)


def _no_jit():
    value = os.environ.get("OMNIPIXEL_NO_JIT", "")
    return value.strip().lower() in ("1", "true", "yes", "on")


def has_numba() -> bool:
    """True when the compiled path is loaded and ready."""
    return _JIT["blend"] is not None


def jit_state() -> dict[str, Any]:
    """A small report about the compiled path, for Speed and Memory."""
    return {"state": _JIT["state"], "reason": _JIT["reason"],
            "ready": has_numba()}


def warm_up() -> bool:
    """Compile the kernels now. Safe to call again and from any thread.

    Returns True when the compiled path is ready. Never raises.
    """
    if _JIT["state"] == "ready":
        return True
    if _JIT["state"] == "failed" or _no_jit():
        return False
    with _JIT_LOCK:
        if _JIT["state"] == "ready":
            return True
        if _JIT["state"] == "failed" or _no_jit():
            return False
        try:
            from numba import njit
        except Exception as exc:  # Numba is not installed
            _JIT["state"] = "failed"
            _JIT["reason"] = "Numba is not installed (%s)." % exc
            return False
        try:
            @njit(cache=False, nogil=True)
            def pixel_blend(br, bg, bb, tr, tg, tb, code):
                """One pixel, same maths as the NumPy helpers."""
                one = np.float32(1.0)
                zero = np.float32(0.0)
                # Inputs are clipped, as np.clip(base/top, 0, 1) does.
                if br < zero:
                    br = zero
                elif br > one:
                    br = one
                if bg < zero:
                    bg = zero
                elif bg > one:
                    bg = one
                if bb < zero:
                    bb = zero
                elif bb > one:
                    bb = one
                if tr < zero:
                    tr = zero
                elif tr > one:
                    tr = one
                if tg < zero:
                    tg = zero
                elif tg > one:
                    tg = one
                if tb < zero:
                    tb = zero
                elif tb > one:
                    tb = one
                if code == 0:  # Normal
                    return tr, tg, tb
                if code == 1:  # Darken
                    return (min(br, tr), min(bg, tg), min(bb, tb))
                if code == 2:  # Multiply
                    return br * tr, bg * tg, bb * tb
                if code == 3:  # Color Burn
                    c0 = one - min(one, (one - br) / max(tr, np.float32(1e-6)))
                    c1 = one - min(one, (one - bg) / max(tg, np.float32(1e-6)))
                    c2 = one - min(one, (one - bb) / max(tb, np.float32(1e-6)))
                    if c0 < zero:
                        c0 = zero
                    if c0 > one:
                        c0 = one
                    if c1 < zero:
                        c1 = zero
                    if c1 > one:
                        c1 = one
                    if c2 < zero:
                        c2 = zero
                    if c2 > one:
                        c2 = one
                    return c0, c1, c2
                if code == 4:  # Linear Burn
                    c0 = br + tr - one
                    c1 = bg + tg - one
                    c2 = bb + tb - one
                    return (min(one, max(zero, c0)), min(one, max(zero, c1)),
                            min(one, max(zero, c2)))
                if code == 5:  # Darker Color
                    lb = np.float32(0.299) * br + np.float32(0.587) * bg + np.float32(0.114) * bb
                    lt = np.float32(0.299) * tr + np.float32(0.587) * tg + np.float32(0.114) * tb
                    if lb <= lt:
                        return br, bg, bb
                    return tr, tg, tb
                if code == 6:  # Lighten
                    return (max(br, tr), max(bg, tg), max(bb, tb))
                if code == 7:  # Screen
                    return (one - (one - br) * (one - tr),
                            one - (one - bg) * (one - tg),
                            one - (one - bb) * (one - tb))
                if code == 8:  # Color Dodge
                    c0 = br / max(one - tr, np.float32(1e-6))
                    c1 = bg / max(one - tg, np.float32(1e-6))
                    c2 = bb / max(one - tb, np.float32(1e-6))
                    return (min(one, max(zero, c0)), min(one, max(zero, c1)),
                            min(one, max(zero, c2)))
                if code == 9:  # Linear Dodge (Add)
                    c0 = br + tr
                    c1 = bg + tg
                    c2 = bb + tb
                    return (min(one, max(zero, c0)), min(one, max(zero, c1)),
                            min(one, max(zero, c2)))
                if code == 10:  # Lighter Color
                    lb = np.float32(0.299) * br + np.float32(0.587) * bg + np.float32(0.114) * bb
                    lt = np.float32(0.299) * tr + np.float32(0.587) * tg + np.float32(0.114) * tb
                    if lb >= lt:
                        return br, bg, bb
                    return tr, tg, tb
                if code == 11:  # Overlay
                    c0 = 2.0 * br * tr if br < 0.5 else 1.0 - 2.0 * (one - br) * (one - tr)
                    c1 = 2.0 * bg * tg if bg < 0.5 else 1.0 - 2.0 * (one - bg) * (one - tg)
                    c2 = 2.0 * bb * tb if bb < 0.5 else 1.0 - 2.0 * (one - bb) * (one - tb)
                    return np.float32(c0), np.float32(c1), np.float32(c2)
                if code == 12:  # Soft Light
                    if br <= 0.25:
                        db = ((16.0 * br - 12.0) * br + 4.0) * br
                    else:
                        db = np.sqrt(max(br, zero))
                    if bg <= 0.25:
                        dg = ((16.0 * bg - 12.0) * bg + 4.0) * bg
                    else:
                        dg = np.sqrt(max(bg, zero))
                    if bb <= 0.25:
                        dc = ((16.0 * bb - 12.0) * bb + 4.0) * bb
                    else:
                        dc = np.sqrt(max(bb, zero))
                    if tr <= 0.5:
                        c0 = br - (one - 2.0 * tr) * br * (one - br)
                    else:
                        c0 = br + (2.0 * tr - one) * (db - br)
                    if tg <= 0.5:
                        c1 = bg - (one - 2.0 * tg) * bg * (one - bg)
                    else:
                        c1 = bg + (2.0 * tg - one) * (dg - bg)
                    if tb <= 0.5:
                        c2 = bb - (one - 2.0 * tb) * bb * (one - bb)
                    else:
                        c2 = bb + (2.0 * tb - one) * (dc - bb)
                    return np.float32(c0), np.float32(c1), np.float32(c2)
                if code == 13:  # Hard Light
                    c0 = 2.0 * br * tr if tr < 0.5 else 1.0 - 2.0 * (one - br) * (one - tr)
                    c1 = 2.0 * bg * tg if tg < 0.5 else 1.0 - 2.0 * (one - bg) * (one - tg)
                    c2 = 2.0 * bb * tb if tb < 0.5 else 1.0 - 2.0 * (one - bb) * (one - tb)
                    return np.float32(c0), np.float32(c1), np.float32(c2)
                if code == 14:  # Vivid Light
                    if tr <= 0.5:
                        c0 = one - min(one, (one - br) / max(2.0 * tr, np.float32(1e-6)))
                    else:
                        c0 = br / max(2.0 * (one - tr), np.float32(1e-6))
                    if tg <= 0.5:
                        c1 = one - min(one, (one - bg) / max(2.0 * tg, np.float32(1e-6)))
                    else:
                        c1 = bg / max(2.0 * (one - tg), np.float32(1e-6))
                    if tb <= 0.5:
                        c2 = one - min(one, (one - bb) / max(2.0 * tb, np.float32(1e-6)))
                    else:
                        c2 = bb / max(2.0 * (one - tb), np.float32(1e-6))
                    return (np.float32(min(one, max(zero, c0))),
                            np.float32(min(one, max(zero, c1))),
                            np.float32(min(one, max(zero, c2))))
                if code == 15:  # Linear Light
                    c0 = br + 2.0 * tr - one
                    c1 = bg + 2.0 * tg - one
                    c2 = bb + 2.0 * tb - one
                    return (np.float32(min(one, max(zero, c0))),
                            np.float32(min(one, max(zero, c1))),
                            np.float32(min(one, max(zero, c2))))
                if code == 16:  # Pin Light
                    c0 = min(br, 2.0 * tr) if tr <= 0.5 else max(br, 2.0 * tr - one)
                    c1 = min(bg, 2.0 * tg) if tg <= 0.5 else max(bg, 2.0 * tg - one)
                    c2 = min(bb, 2.0 * tb) if tb <= 0.5 else max(bb, 2.0 * tb - one)
                    return np.float32(c0), np.float32(c1), np.float32(c2)
                if code == 17:  # Hard Mix
                    s0 = br + tr
                    s1 = bg + tg
                    s2 = bb + tb
                    return (one if s0 >= one else zero, one if s1 >= one else zero,
                            one if s2 >= one else zero)
                if code == 18:  # Difference
                    return (abs(br - tr), abs(bg - tg), abs(bb - tb))
                if code == 19:  # Exclusion
                    return (br + tr - 2.0 * br * tr, bg + tg - 2.0 * bg * tg,
                            bb + tb - 2.0 * bb * tb)
                if code == 20:  # Subtract
                    c0 = br - tr
                    c1 = bg - tg
                    c2 = bb - tb
                    return (np.float32(min(one, max(zero, c0))),
                            np.float32(min(one, max(zero, c1))),
                            np.float32(min(one, max(zero, c2))))
                if code == 21:  # Divide
                    c0 = br / max(tr, np.float32(1e-6))
                    c1 = bg / max(tg, np.float32(1e-6))
                    c2 = bb / max(tb, np.float32(1e-6))
                    return (np.float32(min(one, max(zero, c0))),
                            np.float32(min(one, max(zero, c1))),
                            np.float32(min(one, max(zero, c2))))
                # Hue, Saturation, Color, Luminosity
                lb = np.float32(0.299) * br + np.float32(0.587) * bg + np.float32(0.114) * bb
                lt = np.float32(0.299) * tr + np.float32(0.587) * tg + np.float32(0.114) * tb
                if code == 22:  # Hue: set the hue of top, keep sat and lum of base
                    sb = max(br, bg, bb) - min(br, bg, bb)
                    mean_t = (tr + tg + tb) / 3.0
                    sat_t = max(tr, tg, tb) - min(tr, tg, tb)
                    f = sb / max(sat_t, np.float32(1e-6))
                    r0 = min(one, max(zero, mean_t + (tr - mean_t) * f))
                    g0 = min(one, max(zero, mean_t + (tg - mean_t) * f))
                    b0 = min(one, max(zero, mean_t + (tb - mean_t) * f))
                    lum0 = np.float32(0.299) * r0 + np.float32(0.587) * g0 + np.float32(0.114) * b0
                    return (min(one, max(zero, r0 + (lb - lum0))),
                            min(one, max(zero, g0 + (lb - lum0))),
                            min(one, max(zero, b0 + (lb - lum0))))
                if code == 23:  # Saturation: set the sat of top, keep lum of base
                    st = max(tr, tg, tb) - min(tr, tg, tb)
                    mean_b = (br + bg + bb) / 3.0
                    sat_b = max(br, bg, bb) - min(br, bg, bb)
                    f = st / max(sat_b, np.float32(1e-6))
                    r0 = min(one, max(zero, mean_b + (br - mean_b) * f))
                    g0 = min(one, max(zero, mean_b + (bg - mean_b) * f))
                    b0 = min(one, max(zero, mean_b + (bb - mean_b) * f))
                    lum0 = np.float32(0.299) * r0 + np.float32(0.587) * g0 + np.float32(0.114) * b0
                    return (min(one, max(zero, r0 + (lb - lum0))),
                            min(one, max(zero, g0 + (lb - lum0))),
                            min(one, max(zero, b0 + (lb - lum0))))
                if code == 24:  # Color: hue and sat of top, lum of base
                    lum0 = lt
                    return (min(one, max(zero, tr + (lb - lum0))),
                            min(one, max(zero, tg + (lb - lum0))),
                            min(one, max(zero, tb + (lb - lum0))))
                # Luminosity: lum of top, hue and sat of base
                return (min(one, max(zero, br + (lt - lb))),
                        min(one, max(zero, bg + (lt - lb))),
                        min(one, max(zero, bb + (lt - lb))))

            @njit(cache=False, nogil=True)
            def blend_into(base, top, out, code):
                h, w, _c = out.shape
                for y in range(h):
                    for x in range(w):
                        r, g, b = pixel_blend(base[y, x, 0], base[y, x, 1],
                                              base[y, x, 2], top[y, x, 0],
                                              top[y, x, 1], top[y, x, 2], code)
                        out[y, x, 0] = r
                        out[y, x, 1] = g
                        out[y, x, 2] = b

            @njit(cache=False, nogil=True)
            def blend_over(rgb, acc, top, alpha, code):
                h, w, _c = rgb.shape
                for y in range(h):
                    for x in range(w):
                        b0 = rgb[y, x, 0]
                        b1 = rgb[y, x, 1]
                        b2 = rgb[y, x, 2]
                        t0 = top[y, x, 0]
                        t1 = top[y, x, 1]
                        t2 = top[y, x, 2]
                        a = alpha[y, x, 0]
                        if code == 0:
                            v0 = t0
                            v1 = t1
                            v2 = t2
                        else:
                            v0, v1, v2 = pixel_blend(b0, b1, b2, t0, t1, t2, code)
                        one = np.float32(1.0)
                        inv = one - a
                        rgb[y, x, 0] = v0 * a + b0 * inv
                        rgb[y, x, 1] = v1 * a + b1 * inv
                        rgb[y, x, 2] = v2 * a + b2 * inv
                        acc[y, x, 0] = a + acc[y, x, 0] * inv

            # Compile the shared picture shapes now, not on the first edit.
            # Layer slices are strided views of an RGBA array, so both a
            # packed RGB array and a strided view get a build right here.
            z = np.zeros((4, 4, 3), np.float32)
            rgba4 = np.zeros((4, 4, 4), np.float32)
            o = np.empty_like(z)
            blend_into(z, z, o, 2)
            blend_into(z, rgba4[:, :, :3], o, 12)
            acc4 = np.zeros((4, 4, 1), np.float32)
            a4 = np.ones((4, 4, 1), np.float32)
            blend_over(z.copy(), acc4.copy(), rgba4[:, :, :3], a4, 12)
            blend_over(z.copy(), acc4.copy(), z.copy(), a4, 2)
            _JIT["blend"] = blend_into
            _JIT["over"] = blend_over
            _JIT["state"] = "ready"
            _JIT["reason"] = ""
            return True
        except Exception as exc:
            _JIT["state"] = "failed"
            _JIT["reason"] = "The compiled kernel did not build (%s)." % exc
            _JIT["blend"] = None
            _JIT["over"] = None
            return False


def _unit_f32(arr):
    """Float32 in [0, 1], one copy when it is already float32."""
    a = np.asarray(arr)
    if a.dtype == np.float32:
        return np.clip(a, 0.0, 1.0)
    return np.clip(a, 0.0, 1.0).astype(np.float32)


def _lum_scalar(c):
    return 0.299 * c[..., 0:1] + 0.587 * c[..., 1:2] + 0.114 * c[..., 2:3]


def _sat(c):
    return c.max(-1, keepdims=True) - c.min(-1, keepdims=True)


def _set_sat(c, s):
    mean = c.mean(-1, keepdims=True)
    return np.clip(mean + (c - mean) * (s / np.maximum(_sat(c), 1e-6)), 0.0, 1.0)


def _set_lum(c, lum_val):
    return np.clip(c + (lum_val - _lum_scalar(c)), 0.0, 1.0)


def _blend_numpy(base, top, mode):
    """NumPy path. Same maths as the old blend_rgb, fewer array copies."""
    t = _unit_f32(top)
    if mode == "Normal":
        return t
    b = _unit_f32(base)
    if mode == "Darken":
        return np.minimum(b, t)
    if mode == "Multiply":
        return b * t
    if mode == "Color Burn":
        return np.clip(1.0 - np.minimum(1.0, (1.0 - b) / np.maximum(t, 1e-6)), 0.0, 1.0)
    if mode == "Linear Burn":
        return np.clip(b + t - 1.0, 0.0, 1.0)
    if mode == "Darker Color":
        return np.where(_lum_scalar(b) <= _lum_scalar(t), b, t)
    if mode == "Lighten":
        return np.maximum(b, t)
    if mode == "Screen":
        return 1.0 - (1.0 - b) * (1.0 - t)
    if mode == "Color Dodge":
        return np.clip(b / np.maximum(1.0 - t, 1e-6), 0.0, 1.0)
    if mode in ("Linear Dodge (Add)", "Add"):
        return np.clip(b + t, 0.0, 1.0)
    if mode == "Lighter Color":
        return np.where(_lum_scalar(b) >= _lum_scalar(t), b, t)
    if mode == "Overlay":
        return np.where(b < 0.5, 2.0 * b * t, 1.0 - 2.0 * (1.0 - b) * (1.0 - t))
    if mode == "Soft Light":
        d = np.where(b <= 0.25, ((16.0 * b - 12.0) * b + 4.0) * b,
                     np.sqrt(np.maximum(b, 0.0)))
        return np.where(t <= 0.5, b - (1.0 - 2.0 * t) * b * (1.0 - b),
                        b + (2.0 * t - 1.0) * (d - b))
    if mode == "Hard Light":
        return np.where(t < 0.5, 2.0 * b * t, 1.0 - 2.0 * (1.0 - b) * (1.0 - t))
    if mode == "Vivid Light":
        lo = np.clip(1.0 - np.minimum(1.0, (1.0 - b) / np.maximum(2.0 * t, 1e-6)), 0.0, 1.0)
        hi = np.clip(b / np.maximum(2.0 * (1.0 - t), 1e-6), 0.0, 1.0)
        return np.where(t <= 0.5, lo, hi)
    if mode == "Linear Light":
        return np.clip(b + 2.0 * t - 1.0, 0.0, 1.0)
    if mode == "Pin Light":
        return np.where(t <= 0.5, np.minimum(b, 2.0 * t),
                        np.maximum(b, 2.0 * t - 1.0))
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
        return _set_lum(_set_sat(t, _sat(b)), _lum_scalar(b))
    if mode == "Saturation":
        return _set_lum(_set_sat(b, _sat(t)), _lum_scalar(b))
    if mode == "Color":
        return _set_lum(t, _lum_scalar(b))
    if mode == "Luminosity":
        return _set_lum(b, _lum_scalar(t))
    return t


def blend_rgb(base: Any, top: Any, mode: str) -> np.ndarray:
    """Photoshop style RGB blend. Inputs and outputs are float32 in [0, 1].

    Returns a new array. The inputs are not changed.
    """
    top_a = np.asarray(top)
    if (_JIT["blend"] is None and not _no_jit()
            and top_a.size >= JIT_MIN_PIXELS * 3):
        warm_up()
    if _JIT["blend"] is not None:
        try:
            out = np.empty(np.broadcast_shapes(top_a.shape, np.asarray(base).shape),
                           dtype=np.float32)
            b = np.broadcast_to(base, out.shape)
            t = np.broadcast_to(top_a, out.shape)
            _JIT["blend"](b, t, out, mode_code(mode))
            return out
        except Exception:
            pass
    return _blend_numpy(base, top, mode)


def _as_alpha3(alpha, h, w):
    """Alpha as float32 (h, w, 1), C-contiguous. None means full cover."""
    if alpha is None:
        return None
    a = np.asarray(alpha, dtype=np.float32)
    if a.ndim == 3 and a.shape[2] == 1:
        pass
    elif a.ndim == 2:
        a = a[:, :, None]
    elif a.ndim == 3 and a.shape[2] > 1:
        a = a[:, :, :1]
    elif a.ndim == 0:
        a = np.full((h, w, 1), float(a), dtype=np.float32)
        return a
    else:
        raise ValueError("alpha shape %r does not fit the picture" % (a.shape,))
    if a.shape[0] != h or a.shape[1] != w:
        if a.shape[0] == 1 and a.shape[1] == 1:
            a = np.broadcast_to(a, (h, w, 1))
    if not a.flags["C_CONTIGUOUS"]:
        a = np.ascontiguousarray(a)
    return a


def _numpy_over(rgb, acc, top, alpha, mode):
    """NumPy fallback for blend + source-over, in place on rgb and acc."""
    if mode == "Normal":
        blended = top
    else:
        blended = _blend_numpy(rgb, top, mode)
    a = alpha
    inv = 1.0 - a
    out = blended * a + rgb * inv
    rgb[...] = out
    if acc is not None:
        acc[...] = a + acc * inv


def compose_layer(rgb: np.ndarray, acc: Optional[np.ndarray],
                  top_rgb: Any, src_alpha: Any,
                  mode: str) -> tuple[np.ndarray, Optional[np.ndarray]]:
    """Blend one layer into ``rgb`` (and ``acc``) in place.

    rgb: float32 (h, w, 3); acc: float32 (h, w, 1) or None;
    top_rgb: (h, w, 3) layer colours; src_alpha: (h, w, 1), (h, w) or scalar.
    mode: blend mode name ("Normal" takes the fast path).
    Returns (rgb, acc).
    """
    if rgb.shape[0] == 0 or rgb.shape[1] == 0:
        return rgb, acc
    if not np.issubdtype(rgb.dtype, np.floating):
        rgb = rgb.astype(np.float32)
    if not np.issubdtype(acc.dtype, np.floating):
        acc = acc.astype(np.float32)
    h, w = rgb.shape[:2]
    mode = _ALIASES.get(mode, mode)
    code = mode_code(mode)
    top = np.asarray(top_rgb, dtype=np.float32)
    alpha = _as_alpha3(src_alpha, h, w)
    if alpha is None:
        alpha = None
    if (_JIT["over"] is None and not _no_jit()
            and h * w >= JIT_MIN_PIXELS):
        warm_up()
    if _JIT["over"] is not None and alpha is not None and acc is not None:
        try:
            _JIT["over"](rgb, acc, top, alpha, code)
            return rgb, acc
        except Exception:
            pass
    if alpha is None:
        # Full cover: the result is just the blended colours.
        if mode == "Normal":
            rgb[...] = top
        else:
            rgb[...] = _blend_numpy(rgb, top, mode)
        if acc is not None:
            acc[...] = 1.0
        return rgb, acc
    _numpy_over(rgb, acc, top, alpha, mode)
    return rgb, acc
