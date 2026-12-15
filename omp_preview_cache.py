"""Preview caches for the layer stack: a mip pyramid and a patch cache.

A layer is kept at full size. The preview only needs a smaller copy, so this
module keeps:

* a small pyramid of half, quarter and eighth sizes. A zoom change then costs
  one small resize, not one big resize;
* the last resized copy for the size on screen. When a brush dab changes a
  small rect, only that rect is resized again and pasted into the copy.

All caches sit on the layer object and are cleared when the layer changes in a
way that a patch cannot follow (new array, new size, mask change).
"""

from __future__ import annotations

import math
from typing import Any, Optional

import cv2
import numpy as np

# A layer needs to be at least this many times bigger than the target before
# the pyramid is worth using. Nearby sizes resize straight from the layer.
PYRAMID_FACTOR = 2.0
MIN_LEVEL = 16
# A dirty rect gets a small border so the resized patch blends cleanly.
PATCH_MARGIN = 2


def _version(layer):
    return int(getattr(layer, "version", 0))


def _sig(arr):
    """Cheap summary of a pixel array: catches edits that skip touch_layer."""
    if arr is None:
        return None
    h, w = arr.shape[:2]
    return (arr.shape,
            float(arr[::max(1, h // 32), ::max(1, w // 32)].sum(dtype=np.float64)))


def _resize(src, tw, th):
    """Resize one array the way the preview has always done it."""
    if src.shape[1] == tw and src.shape[0] == th:
        return src
    interp = cv2.INTER_AREA if src.shape[0] > th or src.shape[1] > tw else cv2.INTER_LINEAR
    out = cv2.resize(src, (tw, th), interpolation=interp)
    if out.dtype != np.float32:
        out = out.astype(np.float32)
    return out


def _pyramid_for(layer):
    """The small pyramid for a layer, or None when it is not worth it."""
    src = layer.rgba
    sig = _sig(src)
    state = getattr(layer, "_pv_pyramid", None)
    if (state is not None and state.get("id") == id(src)
            and state.get("shape") == src.shape
            and state.get("version") == _version(layer)
            and state.get("sig") == sig):
        return state
    state = {"id": id(src), "shape": src.shape, "version": _version(layer),
             "sig": sig, "levels": {}}
    try:
        layer._pv_pyramid = state
    except Exception:
        pass
    return state


def _pow2_ratio(w, h, tw, th):
    """The power of two when the target is an exact halving, else 0."""
    if tw <= 0 or th <= 0 or w <= 0 or h <= 0:
        return 0
    if w == tw and h == th:
        return 1
    if w % tw != 0 or h % th != 0 or (w // tw) != (h // th):
        return 0
    ratio = w // tw
    if ratio < 2 or (ratio & (ratio - 1)) != 0:
        return 0
    return ratio


def _pyramid_level(state, src, ratio):
    """Build or fetch the exact halving levels down to ``ratio``."""
    w, h = src.shape[1], src.shape[0]
    built = state["levels"]
    cur_w, cur_h, cur = w, h, src
    step = 1
    while step < ratio:
        nw = max(1, cur_w // 2)
        nh = max(1, cur_h // 2)
        key = (nw, nh)
        arr = built.get(key)
        if arr is None:
            arr = cv2.resize(cur, (nw, nh), interpolation=cv2.INTER_AREA)
            if arr.dtype != np.float32:
                arr = arr.astype(np.float32)
            built[key] = arr
        cur_w, cur_h, cur = nw, nh, arr
        step *= 2
    return cur


def _resize_pyramid(layer, src, tw, th):
    """Resize the full layer to the target, using the pyramid when exact."""
    h, w = src.shape[:2]
    ratio = _pow2_ratio(w, h, tw, th)
    if ratio >= 2 and (w >= max(tw, MIN_LEVEL) or h >= max(th, MIN_LEVEL)):
        state = _pyramid_for(layer)
        level = _pyramid_level(state, src, ratio)
        if level is not None and level.shape[1] == tw and level.shape[0] == th:
            # The cache patches its own copy, so the pyramid stays clean.
            return level.copy()
    return _resize(src, tw, th)


def map_rect(rect: Optional[tuple[int, int, int, int]], src_w: int,
             src_h: int, tw: int, th: int,
             margin: int = 0) -> Optional[tuple[int, int, int, int]]:
    """Map a rect in layer pixels to a rect in preview pixels."""
    if not rect or src_w <= 0 or src_h <= 0:
        return None
    x0, y0, x1, y1 = rect
    sx = float(tw) / float(src_w)
    sy = float(th) / float(src_h)
    tx0 = max(0, int(math.floor(x0 * sx)) - margin)
    ty0 = max(0, int(math.floor(y0 * sy)) - margin)
    tx1 = min(tw, int(math.ceil(x1 * sx)) + margin)
    ty1 = min(th, int(math.ceil(y1 * sy)) + margin)
    if tx1 <= tx0 or ty1 <= ty0:
        return None
    return (tx0, ty0, tx1, ty1)


def _consume_dirty(layer, version):
    """Clear the dirty box when the cache has taken these pixels."""
    if int(getattr(layer, "version", 0)) == int(version):
        try:
            layer.dirty_rect = None
            layer.dirty_full = False
        except Exception:
            pass


def _integer_ratio(w, h, tw, th):
    """The exact whole-pixel ratio when the target divides the source."""
    if tw <= 0 or th <= 0 or w <= 0 or h <= 0:
        return 0
    if w % tw != 0 or h % th != 0:
        return 0
    rw, rh = w // tw, h // th
    if rw != rh or rw < 1:
        return 0
    return rw


def _aligned_patch(layer, cached, tw, th, rect):
    """Patch an exact whole-pixel small copy: blocks line up with the full resize."""
    src = layer.rgba
    h, w = src.shape[:2]
    ratio = _integer_ratio(w, h, tw, th)
    if ratio < 2 or not rect:
        return False
    x0, y0, x1, y1 = [int(v) for v in rect]
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(w, x1), min(h, y1)
    if x1 <= x0 or y1 <= y0:
        return False
    # Snap the source box to whole blocks of the ratio, so every block in the
    # patch is the same block as in a full-image resize.
    rx0 = (x0 // ratio) * ratio
    ry0 = (y0 // ratio) * ratio
    rx1 = min(w, ((x1 + ratio - 1) // ratio) * ratio)
    ry1 = min(h, ((y1 + ratio - 1) // ratio) * ratio)
    tx0, ty0 = rx0 // ratio, ry0 // ratio
    tx1, ty1 = rx1 // ratio, ry1 // ratio
    if tx1 <= tx0 or ty1 <= ty0 or tx1 > tw or ty1 > th:
        return False
    try:
        patch = src[ry0:ry1, rx0:rx1]
        if patch.size == 0:
            return False
        small = cv2.resize(patch, (tx1 - tx0, ty1 - ty0),
                           interpolation=cv2.INTER_AREA)
        if small.dtype != np.float32:
            small = small.astype(np.float32)
        cached[ty0:ty1, tx0:tx1] = small
        return True
    except Exception:
        return False


def preview_arrays(layer: Any, tw: int,
                   th: int) -> tuple[np.ndarray, Optional[np.ndarray]]:
    """Small copy of one layer and its mask, reusing the patch cache."""
    src = layer.rgba
    mask = layer.mask
    sh, sw = src.shape[:2]
    version = _version(layer)
    src_sig = _sig(src)
    cache = getattr(layer, "_pv_cache", None)
    if not isinstance(cache, dict):
        cache = None

    same_target = (cache is not None
                   and cache.get("tw") == tw and cache.get("th") == th)
    same_src = (cache is not None
                and cache.get("id") == id(src)
                and cache.get("shape") == src.shape
                and cache.get("mask_id") == id(mask)
                and cache.get("mask_shape") == (None if mask is None else mask.shape))

    # 1. Nothing changed: hand back the cached arrays.
    if (same_target and same_src and cache.get("version") == version
            and cache.get("sig") == src_sig):
        return cache["rgba"], cache["mask"]

    # 2. Only pixels inside a dirty rect changed: patch the cached copy.
    dirty = getattr(layer, "dirty_rect", None)
    dirty_full = bool(getattr(layer, "dirty_full", False))
    if (same_target and same_src and not dirty_full and dirty is not None
            and cache.get("version") != version):
        cached = cache.get("rgba")
        if cached is src:
            # The small copy is the layer itself: nothing to resize.
            cache["version"] = version
            cache["sig"] = src_sig
            cache["mask_version"] = version
            _consume_dirty(layer, version)
            return cached, cache.get("mask")
        # The mask array did not change (a new mask brings a new id), so its
        # small copy stays valid while only the rgba box is patched. This works
        # exactly when the small copy is a whole-pixel ratio of the layer.
        if _aligned_patch(layer, cached, tw, th, dirty):
            cache["version"] = version
            cache["sig"] = src_sig
            cache["mask_version"] = version
            cache["painted"] = True
            layer._pv_cache = cache
            _consume_dirty(layer, version)
            return cached, cache.get("mask")

    # 3. Full resize. Use the pyramid when the target is much smaller.
    out = _resize_pyramid(layer, src, tw, th)
    out_mask = None
    if mask is not None:
        out_mask = cv2.resize(mask, (tw, th), interpolation=cv2.INTER_LINEAR)
        if out_mask.dtype != np.float32:
            out_mask = out_mask.astype(np.float32)
    cache = {
        "id": id(src), "shape": src.shape, "version": version,
        "sig": src_sig,
        "mask_id": id(mask), "mask_shape": (None if mask is None else mask.shape),
        "mask_version": version,
        "tw": tw, "th": th, "rgba": out, "mask": out_mask,
    }
    try:
        layer._pv_cache = cache
    except Exception:
        pass
    _consume_dirty(layer, version)
    return out, out_mask


def clear_layer_cache(layer: Any) -> None:
    """Drop the preview caches of one layer."""
    try:
        layer._pv_cache = None
    except Exception:
        pass
    try:
        layer._pv_pyramid = None
    except Exception:
        pass
