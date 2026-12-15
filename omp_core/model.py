"""The layer model: one RGBA layer and its change markers.

This is the small, dependency-free core that the file formats and the engine
both use.
"""

from __future__ import annotations

import copy
from typing import Any, Optional

import numpy as np


class Layer:
    """A Photoshop-style RGBA layer with blend mode, opacity and an optional mask."""

    def __init__(self, name: str, rgba_float: np.ndarray,
                 visible: bool = True, opacity: float = 1.0,
                 blend_mode: str = "Normal",
                 mask: Optional[np.ndarray] = None, locked: bool = False,
                 effects: Optional[dict[str, Any]] = None,
                 adjust: Optional[dict[str, Any]] = None) -> None:
        self.name = name
        # Stored as float32 RGBA in [0.0, 1.0], shape (H, W, 4)
        self.rgba = rgba_float
        self.visible = visible
        self.opacity = opacity
        self.blend_mode = blend_mode
        self.mask = mask       # float32 (H, W) in [0, 1] or None
        self.locked = locked
        self.effects = effects  # dict from default_effects(), or None
        self.adjust = adjust    # dict for an adjustment layer, or None
        self.group = None      # group name, or None
        self.clipped = False   # clip to the layer below
        self.text_info = None  # dict for editable text layers
        self._paint_version = 0  # bumped by every pixel or mask change
        self.version = 0         # exact change counter for cache keys
        self.dirty_rect = None   # (x0, y0, x1, y1) changed since last use
        self.dirty_full = False  # True when the change has no small box
        self._pv_cache = None    # preview size cache (see omp_preview_cache)
        self._pv_pyramid = None  # small-size pyramid for previews

    def clone(self, share_rgba: Optional[np.ndarray] = None,
              share_mask: Optional[np.ndarray] = None) -> "Layer":
        """Copy the layer. Pass an array to share it instead of copying it."""
        new = Layer(self.name, self.rgba.copy() if share_rgba is None else share_rgba,
                    self.visible, self.opacity,
                    self.blend_mode,
                    (None if self.mask is None else self.mask.copy())
                    if share_mask is None else share_mask,
                    self.locked,
                    None if self.effects is None else copy.deepcopy(self.effects),
                    None if self.adjust is None else copy.deepcopy(self.adjust))
        new.group = self.group
        new.clipped = self.clipped
        new.text_info = None if self.text_info is None else copy.deepcopy(self.text_info)
        new._paint_version = getattr(self, "_paint_version", 0)
        new.version = int(getattr(self, "version", 0))
        return new


def touch_layer(layer: Optional[Layer],
                rect: Optional[tuple[int, int, int, int]] = None,
                full: Optional[bool] = None) -> None:
    """Mark a layer as changed, for the exact cache keys and partial preview.

    rect is (x0, y0, x1, y1) in layer pixels for a small in-place change.
    With no rect, or full=True, the whole layer counts as changed.
    """
    if layer is None:
        return
    layer.version = int(getattr(layer, "version", 0)) + 1
    layer._paint_version = int(getattr(layer, "_paint_version", 0)) + 1
    if full is None:
        full = rect is None
    if full:
        layer.dirty_full = True
        layer.dirty_rect = None
        return
    try:
        x0, y0, x1, y1 = [int(v) for v in rect]
    except Exception:
        layer.dirty_full = True
        layer.dirty_rect = None
        return
    if x1 <= x0 or y1 <= y0:
        return
    if bool(getattr(layer, "dirty_full", False)):
        return
    old = getattr(layer, "dirty_rect", None)
    if old is None:
        layer.dirty_rect = (x0, y0, x1, y1)
    else:
        layer.dirty_rect = (min(old[0], x0), min(old[1], y0),
                            max(old[2], x1), max(old[3], y1))


def consume_dirty(layer: Optional[Layer], version: Optional[int] = None) -> None:
    """Clear the dirty box after a cache has taken the pixels at this version."""
    if layer is None:
        return
    if version is not None and int(getattr(layer, "version", 0)) != int(version):
        return
    layer.dirty_rect = None
    layer.dirty_full = False
