"""File formats: read and write Photoshop PSD layers.

These functions need NumPy and OpenCV only. They do not import the app.
"""

from __future__ import annotations

import os
import struct
from typing import Any, Optional, Sequence, Union

import numpy as np

from omp_core.model import Layer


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


def _unpack_bits(raw: Union[bytes, bytearray, memoryview]) -> np.ndarray:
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


def read_psd_layers(path: Union[str, os.PathLike[str]]) -> Optional[tuple[int, int, list[Layer]]]:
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


def _psd_pascal(name: str) -> bytes:
    raw = str(name).encode("latin-1", "replace")[:255]
    out = bytes([len(raw)]) + raw
    return out + b"\0" * ((4 - (len(out) % 4)) % 4)


def write_psd(path: Union[str, os.PathLike[str]],
              canvas_size: Sequence[int], layers: Sequence[Layer],
              composite_rgba: np.ndarray) -> None:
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
        import cv2  # imported on use, so the module stays cheap to import
        comp = cv2.resize(comp, (cw, ch), interpolation=cv2.INTER_AREA)
    body = struct.pack(">H", 0)
    for c in range(4):
        plane = (np.clip(comp[:, :, c], 0.0, 1.0) * 255.0).astype(np.uint8)
        body += np.ascontiguousarray(plane).tobytes()

    with open(path, "wb") as fh:
        fh.write(head + body)
