"""3D creation tools for OmniPixel Studio.

A slicer that writes G-code for a 3D printer, a texture painter that paints
and bakes colour, normal and height maps, and a small world builder that
renders a scene to a picture.

Every function takes triangles as a float array of shape (N, 3, 3) in
millimetres. The module does not import the main program.
"""

import base64
import io
import math
import os
import struct

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont


def rgb(value, fallback=(220, 220, 220)):
    try:
        if isinstance(value, str):
            value = value.strip().lstrip("#")
            if len(value) == 3:
                value = "".join(c * 2 for c in value)
            return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))
        return tuple(max(0, min(255, int(v))) for v in list(value)[:3])
    except Exception:
        return tuple(fallback)


def load_font(name, size):
    for candidate in (name, "segoeui.ttf", "arial.ttf", "DejaVuSans.ttf"):
        try:
            if candidate:
                from PIL import ImageFont
                return ImageFont.truetype(candidate, max(1, int(size)))
        except Exception:
            continue
    from PIL import ImageFont
    return ImageFont.load_default()


def box_triangles(size=(20, 20, 20), centre=(0, 0, 10)):
    """The 12 triangles of a closed box, in world millimetres."""
    (sx, sy, sz), (cx, cy, cz) = size, centre
    x0, x1 = cx - sx / 2, cx + sx / 2
    y0, y1 = cy - sy / 2, cy + sy / 2
    z0, z1 = cz - sz / 2, cz + sz / 2
    corners = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
               (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
    faces = [(0, 3, 2), (0, 2, 1), (4, 5, 6), (4, 6, 7),
             (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5),
             (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]
    return np.array([[corners[a], corners[b], corners[c]] for a, b, c in faces],
                    float)


# ---------------------------------------------------------------------------
# Slicer
# ---------------------------------------------------------------------------


def _plane_points(tri, z):
    """Where a triangle cuts a horizontal plane. Two points, or none."""
    points = []
    for index in range(3):
        a = tri[index]
        b = tri[(index + 1) % 3]
        za, zb = a[2] - z, b[2] - z
        if za == 0.0 and zb == 0.0:
            continue
        if (za < 0.0) != (zb < 0.0) or za == 0.0 or zb == 0.0:
            if abs(zb - za) < 1e-12:
                continue
            t = (z - a[2]) / (b[2] - a[2])
            if -1e-9 <= t <= 1.0 + 1e-9:
                points.append((a[0] + t * (b[0] - a[0]),
                               a[1] + t * (b[1] - a[1])))
    if len(points) < 2:
        return None
    if len(points) > 2:
        points = points[:2]
    return points


def _stitch(segments, quantum=0.001):
    """Join loose segments into closed loops."""
    if not segments:
        return []
    graph = {}
    coords = {}
    # The key lookup is inlined here: it is called twice per segment on every
    # layer, and a function call per point was a large part of the slice.
    q = quantum
    for index, (a, b) in enumerate(segments):
        ka = (round(float(a[0]) / q), round(float(a[1]) / q))
        kb = (round(float(b[0]) / q), round(float(b[1]) / q))
        if ka == kb:
            continue
        entry = graph.get(ka)
        if entry is None:
            graph[ka] = [(kb, index)]
        else:
            entry.append((kb, index))
        entry = graph.get(kb)
        if entry is None:
            graph[kb] = [(ka, index)]
        else:
            entry.append((ka, index))
        if ka not in coords:
            coords[ka] = (float(a[0]), float(a[1]))
        if kb not in coords:
            coords[kb] = (float(b[0]), float(b[1]))
    used = set()
    loops = []
    for start in graph:
        for _neighbour, first_edge in graph[start]:
            if first_edge in used:
                continue
            loop = [start]
            used.add(first_edge)
            # Move to the far end of the first segment before looking for
            # the next one.
            current = None
            for neighbour, segment in graph.get(start, []):
                if segment == first_edge:
                    current = neighbour
                    break
            if current is None or current == start:
                continue
            loop.append(current)
            closed = False
            while True:
                options = [(n, s) for n, s in graph.get(current, [])
                           if s not in used]
                if not options:
                    closed = current == start
                    break
                nxt, edge = options[0]
                used.add(edge)
                if nxt == start:
                    closed = True
                    break
                current = nxt
                loop.append(current)
            if closed and len(loop) >= 3:
                loops.append(np.array([coords[k] for k in loop], float))
    return loops


def _signed_area(loop):
    if len(loop) < 3:
        return 0.0
    x, y = loop[:, 0], loop[:, 1]
    return 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def _offset_loop(loop, distance):
    """Move a loop inward by a distance, using the average of its normals.

    The whole ring is worked in one NumPy pass. The arithmetic order is the
    same as the old point-by-point loop, so the G-code stays the same.
    """
    count = len(loop)
    if count < 3:
        return loop
    area = _signed_area(loop)
    sign = 1.0 if area > 0 else -1.0
    out = np.empty_like(loop)
    out[...] = loop
    prev = np.roll(loop, 1, axis=0)
    nxt = np.roll(loop, -1, axis=0)
    tangent = nxt - prev
    length = np.hypot(tangent[:, 0], tangent[:, 1])
    good = length >= 1e-9
    if good.any():
        normal = np.empty_like(tangent)
        normal[:, 0] = -tangent[:, 1]
        normal[:, 1] = tangent[:, 0]
        step = normal / length[:, None]
        step = step * sign
        step = step * distance
        out[good] = loop[good] + step[good]
    return out


def _scanline(loops, spacing, angle):
    """Infill lines at an angle, clipped to the loops.

    The edges of every loop sit in one table. Each scan row then finds all
    its crossings in one NumPy step. The row values are still stepped one
    addition at a time, which keeps the same floats as the old loop.
    """
    spacing = max(0.05, float(spacing))
    ca, sa = math.cos(angle), math.sin(angle)
    rotated = []
    for loop in loops:
        if len(loop) < 3:
            continue
        x = loop[:, 0] * ca + loop[:, 1] * sa
        y = -loop[:, 0] * sa + loop[:, 1] * ca
        rotated.append(np.column_stack([x, y]))
    if not rotated:
        return []
    joined = np.vstack(rotated)
    low_y, high_y = joined[:, 1].min(), joined[:, 1].max()
    ax = np.concatenate([r[:, 0] for r in rotated])
    ay = np.concatenate([r[:, 1] for r in rotated])
    bx = np.concatenate([np.roll(r[:, 0], -1) for r in rotated])
    by = np.concatenate([np.roll(r[:, 1], -1) for r in rotated])
    dx = bx - ax
    dy = by - ay
    lines = []
    row = math.ceil(low_y / spacing) * spacing
    while row <= high_y:
        across = (ay <= row) != (by <= row)
        if across.any():
            idx = np.nonzero(across)[0]
            t = (row - ay[idx]) / dy[idx]
            crossings = ax[idx] + t * dx[idx]
            ordered = sorted(crossings.tolist())
            for index in range(0, len(ordered) - 1, 2):
                x0, x1 = ordered[index], ordered[index + 1]
                if x1 - x0 <= 1e-6:
                    continue
                # Leave a gap from the wall, so the infill is not glued to it.
                x0 += spacing * 0.25
                x1 -= spacing * 0.25
                if x1 <= x0:
                    continue
                p0 = (x0 * ca - row * sa, x0 * sa + row * ca)
                p1 = (x1 * ca - row * sa, x1 * sa + row * ca)
                lines.append((p0, p1))
        row += spacing
    return lines


def _layer_segments(tris, z_min, layer_height, layers):
    """Cut every layer plane at once.

    Returns a dict of layer -> list of segment pairs, in the same order as one
    ``_plane_points`` call for each triangle and each layer. The triangle and
    layer loop runs in NumPy; the arithmetic order is the same, so every
    coordinate is the same float as before.
    """
    out = {}
    count = len(tris)
    if not count or layers <= 0:
        return out
    zs = tris[:, :, 2]
    first = np.ceil((zs.min(axis=1) - z_min) / layer_height).astype(np.int64)
    np.maximum(first, 0, out=first)
    last = np.floor((zs.max(axis=1) - z_min) / layer_height).astype(np.int64)
    np.minimum(last, layers - 1, out=last)
    counts = last - first + 1
    np.maximum(counts, 0, out=counts)
    chunk_limit = 2_000_000
    start = 0
    while start < count:
        # One chunk of triangles stays inside the memory budget.
        csum = np.cumsum(counts[start:])
        take = int(np.searchsorted(csum, chunk_limit, side="right"))
        take = max(1, min(count - start, take))
        stop = start + take
        cnt = counts[start:stop]
        total = int(cnt.sum())
        if total:
            tri_idx = np.repeat(np.arange(start, stop, dtype=np.int64), cnt)
            offs = np.cumsum(cnt) - cnt
            pos = np.arange(total, dtype=np.int64) - np.repeat(offs, cnt)
            layer_idx = np.repeat(first[start:stop], cnt) + pos
            z = z_min + (layer_idx + 0.5) * layer_height
            active = tris[tri_idx]
            nxt = np.roll(active, -1, axis=1)
            za = active[:, :, 2] - z[:, None]
            zb = nxt[:, :, 2] - z[:, None]
            both_zero = (za == 0.0) & (zb == 0.0)
            across = ((za < 0.0) != (zb < 0.0)) | (za == 0.0) | (zb == 0.0)
            dz = nxt[:, :, 2] - active[:, :, 2]
            small = np.abs(dz) < 1e-12
            valid = (~both_zero) & across & (~small)
            t = np.zeros_like(za)
            np.divide(z[:, None] - active[:, :, 2], dz, out=t, where=valid)
            valid &= (t >= -1e-9) & (t <= 1.0 + 1e-9)
            good = np.nonzero(valid.sum(axis=1) >= 2)[0]
            if len(good):
                v = valid[good]
                tg = t[good]
                ag = active[good]
                bg = nxt[good]
                rank = np.cumsum(v, axis=1)
                idx1 = np.argmax(v & (rank == 1), axis=1)
                idx2 = np.argmax(v & (rank == 2), axis=1)
                rows = np.arange(len(good))
                a1 = ag[rows, idx1]
                a2 = ag[rows, idx2]
                b1 = bg[rows, idx1]
                b2 = bg[rows, idx2]
                t1 = tg[rows, idx1]
                t2 = tg[rows, idx2]
                px1 = a1[:, 0] + t1 * (b1[:, 0] - a1[:, 0])
                py1 = a1[:, 1] + t1 * (b1[:, 1] - a1[:, 1])
                px2 = a2[:, 0] + t2 * (b2[:, 0] - a2[:, 0])
                py2 = a2[:, 1] + t2 * (b2[:, 1] - a2[:, 1])
                chosen = layer_idx[good]
                for k in range(len(good)):
                    layer = int(chosen[k])
                    pair = ((float(px1[k]), float(py1[k])),
                            (float(px2[k]), float(py2[k])))
                    entry = out.get(layer)
                    if entry is None:
                        out[layer] = [pair]
                    else:
                        entry.append(pair)
        start = stop
    return out


def _path_length(points):
    if len(points) < 2:
        return 0.0
    array = np.asarray(points, float)
    return float(np.sum(np.hypot(*np.diff(array, axis=0).T)))


def slice_mesh(triangles, layer_height=0.2, infill=20, walls=2,
               nozzle=0.4, filament=1.75, bed=220, supports=False,
               speed=40, first_layer_speed=15, temperatures=(200, 60)):
    """Slice a triangle mesh into 3D printer G-code.

    Returns a dict with the code, the layer count and an estimate.
    """
    tris = np.asarray(triangles, float).reshape(-1, 3, 3)
    if not len(tris):
        raise ValueError("There is no model to slice.")
    layer_height = max(0.05, min(0.6, float(layer_height)))
    infill = max(0.0, min(100.0, float(infill)))
    walls = max(1, min(6, int(walls)))
    nozzle = max(0.2, min(1.0, float(nozzle)))
    filament = max(1.0, min(3.0, float(filament)))
    low = tris.reshape(-1, 3).min(axis=0)
    high = tris.reshape(-1, 3).max(axis=0)
    size = high - low
    if max(size[0], size[1]) > bed:
        raise ValueError("The model is wider than the bed.")
    z_min = float(low[2])
    z_max = float(high[2])
    layers = max(1, int(math.ceil((z_max - z_min) / layer_height)))
    filament_area = math.pi * (filament / 2.0) ** 2
    layer_segments = _layer_segments(tris, z_min, layer_height, layers)
    layer_loops = []
    for layer in range(layers):
        loops = _stitch(layer_segments.get(layer, []))
        layer_loops.append([loop for loop in loops
                            if abs(_signed_area(loop)) > 0.02])
    support_columns = []
    if supports:
        for layer in range(1, layers):
            if layer_loops[layer] and layer_loops[layer - 1]:
                for point in _overhang_points(layer_loops[layer],
                                              layer_loops[layer - 1]):
                    support_columns.append((point[0], point[1], layer))
            if len(support_columns) >= 240:
                support_columns = support_columns[:240]
                break
    gcode = []
    total_filament = 0.0
    total_seconds = 0.0
    gcode.append("; OmniPixel Studio slicer")
    gcode.append("; model %.2f x %.2f x %.2f mm" % tuple(size))
    gcode.append("; layer height %.2f mm, %d layers" % (layer_height, layers))
    gcode.append("; infill %d%%, %d walls, nozzle %.2f mm" % (infill, walls,
                                                              nozzle))
    gcode.append("; G-code is a plan. Check it in a slicer preview first.")
    gcode.append("G21 ; millimetres")
    gcode.append("G90 ; absolute moves")
    gcode.append("M83 ; relative extrusion")
    gcode.append("M140 S%d ; bed heat" % temperatures[1])
    gcode.append("M104 S%d ; nozzle heat" % temperatures[0])
    gcode.append("M190 S%d" % temperatures[1])
    gcode.append("M109 S%d" % temperatures[0])
    gcode.append("G28 ; home")
    gcode.append("G92 E0")
    gcode.append("M107 ; fan off at the start")

    def extrude(p0, p1, width, height, feed):
        nonlocal total_filament, total_seconds
        length = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
        if length <= 1e-9:
            return ""
        volume = length * width * height
        amount = volume / filament_area
        total_filament += amount
        total_seconds += length / max(1.0, feed / 60.0)
        return "G1 X%.3f Y%.3f E%.5f F%d" % (p1[0], p1[1], amount,
                                              int(feed))

    for layer in range(layers):
        z = z_min + layer * layer_height + layer_height
        gcode.append(";LAYER:%d" % layer)
        gcode.append("G0 Z%.3f F600" % z)
        loops = layer_loops[layer]
        feed = (first_layer_speed if layer == 0 else speed) * 60.0
        if loop_ok(loops):
            inset = nozzle * 0.5
            for _wall in range(walls):
                for loop in loops:
                    ring = _offset_loop(loop, inset) if inset else loop
                    points = [(float(x), float(y)) for x, y in ring]
                    if len(points) < 3:
                        continue
                    gcode.append("G0 X%.3f Y%.3f F9000" % points[0])
                    for index in range(1, len(points)):
                        gcode.append(extrude(points[index - 1], points[index],
                                             nozzle, layer_height, feed))
                    gcode.append(extrude(points[-1], points[0], nozzle,
                                         layer_height, feed))
                inset += nozzle
            if infill > 0 and loops:
                angle = 0.0 if layer % 2 == 0 else math.pi / 2.0
                spacing = nozzle * 100.0 / max(0.5, infill)
                inner = [_offset_loop(loop, nozzle * (walls + 0.5))
                         for loop in loops]
                inner = [loop for loop in inner if len(loop) >= 3]
                for p0, p1 in _scanline(inner, spacing, angle):
                    gcode.append("G0 X%.3f Y%.3f F9000" % p0)
                    gcode.append(extrude(p0, p1, nozzle, layer_height, feed))
        if supports and support_columns:
            for x, y, top in support_columns:
                if layer <= top:
                    half = 1.2
                    gcode.append("G0 X%.3f Y%.3f F9000" % (x - half, y - half))
                    gcode.append(extrude((x - half, y - half),
                                         (x + half, y - half), nozzle,
                                         layer_height, feed))
                    gcode.append(extrude((x + half, y - half),
                                         (x + half, y + half), nozzle,
                                         layer_height, feed))
                    gcode.append(extrude((x + half, y + half),
                                         (x - half, y + half), nozzle,
                                         layer_height, feed))
                    gcode.append(extrude((x - half, y + half),
                                         (x - half, y - half), nozzle,
                                         layer_height, feed))
        if layer == 1:
            gcode.append("M106 S180 ; fan on")
    gcode.append("M107")
    gcode.append("M104 S0")
    gcode.append("M140 S0")
    gcode.append("G1 Z%.1f F600" % (z_max + 15.0))
    gcode.append("M84 ; motors off")
    minutes = total_seconds / 60.0
    return {"gcode": "\n".join(gcode) + "\n", "layers": layers,
            "triangles": int(len(tris)),             "filament_mm": total_filament,
            "filament_g": total_filament * filament_area * 1.24e-3,
            "minutes": minutes, "size": tuple(float(v) for v in size),
            "supports": len(support_columns)}


def loop_ok(loops):
    return bool(loops) and all(len(loop) >= 3 for loop in loops)


def _point_in_loops(point, loops):
    inside = False
    x, y = point
    for loop in loops:
        if len(loop) < 3:
            continue
        for index in range(len(loop)):
            a = loop[index]
            b = loop[(index + 1) % len(loop)]
            if (a[1] > y) != (b[1] > y):
                cross = (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) + a[0]
                if x < cross:
                    inside = not inside
    return inside


def _loops_inside_mask(gx, gy, loops):
    """Even-odd inside test for every point of a grid at once.

    This is the same ray rule and the same arithmetic as _point_in_loops,
    worked over an array of points, so the support pillars do not move.
    """
    inside = np.zeros(gx.shape, bool)
    for loop in loops:
        if len(loop) < 3:
            continue
        count = len(loop)
        for index in range(count):
            a = loop[index]
            b = loop[(index + 1) % count]
            ay, by = a[1], b[1]
            if ay == by:
                continue
            across = (ay > gy) != (by > gy)
            if not across.any():
                continue
            cross = (b[0] - a[0]) * (gy - ay) / (by - ay) + a[0]
            inside ^= across & (gx < cross)
    return inside


def _overhang_points(loops, below, spacing=8.0):
    """Points in this layer that have no material just under them."""
    if not below:
        return []
    joined = np.vstack([loop for loop in loops if len(loop) >= 3])
    low = joined.min(axis=0)
    high = joined.max(axis=0)
    xs = []
    x = low[0]
    while x <= high[0]:
        xs.append(x)
        x += spacing
    ys = []
    y = low[1]
    while y <= high[1]:
        ys.append(y)
        y += spacing
    if not xs or not ys:
        return []
    # Row-major points, the same order as the old y-then-x loops.
    gx, gy = np.meshgrid(np.array(xs, float), np.array(ys, float))
    inside_here = _loops_inside_mask(gx, gy, loops)
    inside_below = _loops_inside_mask(gx, gy, below)
    keep = inside_here & ~inside_below
    found = []
    for row, col in np.argwhere(keep):
        found.append((xs[int(col)], ys[int(row)]))
    return found


def write_gcode(path, result):
    with open(path, "w", encoding="ascii", newline="\n") as handle:
        handle.write(result["gcode"])
    return len(result["gcode"])


# ---------------------------------------------------------------------------
# Texture baker
# ---------------------------------------------------------------------------


def _fit_paint(paint_rgb, paint_mask, model_mask, target_mask):
    """Fit a painted front view onto the model box of the bake map.

    The paint canvas and the bake render at different sizes, so the model box
    is the common frame. The paint is cropped to the model box of its own
    canvas and scaled to the model box of the bake.
    """
    paint_rgb = np.asarray(paint_rgb, np.float32)
    paint_mask = np.asarray(paint_mask, bool)
    model_mask = np.asarray(model_mask, bool)
    ys, xs = np.where(model_mask)
    tys, txs = np.where(target_mask)
    if not len(ys) or not len(tys):
        return None, None
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    ty0, ty1 = tys.min(), tys.max() + 1
    tx0, tx1 = txs.min(), txs.max() + 1
    width, height = tx1 - tx0, ty1 - ty0
    if width < 1 or height < 1:
        return None, None
    data = np.clip(paint_rgb[y0:y1, x0:x1] * 255.0, 0, 255).astype(np.uint8)
    layer = Image.fromarray(data, "RGB").resize(
        (width, height), Image.Resampling.LANCZOS)
    marks = Image.fromarray(
        (paint_mask[y0:y1, x0:x1] * 255).astype(np.uint8), "L").resize(
        (width, height), Image.Resampling.NEAREST)
    out_rgb = np.zeros(target_mask.shape + (3,), np.float32)
    out_mask = np.zeros(target_mask.shape, bool)
    out_rgb[ty0:ty1, tx0:tx1] = np.asarray(layer, np.float32) / 255.0
    out_mask[ty0:ty1, tx0:tx1] = np.asarray(marks) > 127
    return out_rgb, out_mask


def texture_maps(triangles, size=512, base_colour=(200, 200, 205),
                 pattern="Plain", scale=4.0, light=(0.4, -0.6, 0.7),
                 paint=None):
    """Bake colour, normal and height maps from the model.

    The camera looks at the model from the front (-Y), so the maps match the
    front view of the 3D tab. ``paint`` is an optional pair
    ``(colour_layer, mask)`` in the same front view; the painted pixels
    replace the base colour and keep the baked normal and height.
    """
    tris = np.asarray(triangles, float).reshape(-1, 3, 3)
    if not len(tris):
        raise ValueError("There is no model to bake.")
    size = max(64, min(2048, int(size)))
    low = tris.reshape(-1, 3).min(axis=0)
    high = tris.reshape(-1, 3).max(axis=0)
    span = np.maximum(high - low, 1e-6)
    zoom = (size - 12) / max(span[0], span[2])
    ox = (size - span[0] * zoom) / 2.0 - low[0] * zoom
    oy = (size - span[2] * zoom) / 2.0
    # Screen x is world x; screen y is -world z.
    proj = np.empty((len(tris), 3, 2))
    proj[:, :, 0] = tris[:, :, 0] * zoom + ox
    proj[:, :, 1] = (high[2] - tris[:, :, 2]) * zoom + oy
    depth = tris[:, :, 1]
    zbuf = np.full((size, size), np.inf, np.float32)
    normal = np.zeros((size, size, 3), np.float32)
    normal[:, :, 2] = 1.0
    world = np.zeros((size, size, 3), np.float32)
    mask = np.zeros((size, size), bool)
    light = np.array(light, float)
    light = light / max(1e-9, float(np.linalg.norm(light)))
    # Face normals for every triangle, once. A degenerate triangle makes no
    # pixels, so it is left out before the raster loop.
    faces = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    lengths = np.linalg.norm(faces, axis=1)
    keep = lengths >= 1e-12
    unit_faces = np.zeros_like(faces)
    safe_len = np.where(keep, lengths, 1.0)
    unit_faces[keep] = faces[keep] / safe_len[keep, None]
    flip_faces = unit_faces[:, 1] > 0
    unit_faces[flip_faces] = -unit_faces[flip_faces]
    for index in np.nonzero(keep)[0]:
        p = proj[index]
        d = depth[index]
        x_min = max(0, int(math.floor(p[:, 0].min())))
        x_max = min(size - 1, int(math.ceil(p[:, 0].max())))
        y_min = max(0, int(math.floor(p[:, 1].min())))
        y_max = min(size - 1, int(math.ceil(p[:, 1].max())))
        if x_max < x_min or y_max < y_min:
            continue
        # Barycentric coordinates, and a tiny padding for clean edges.
        a, b, c = p
        denominator = ((b[1] - c[1]) * (a[0] - c[0]) +
                       (c[0] - b[0]) * (a[1] - c[1]))
        if abs(denominator) < 1e-9:
            continue
        xs = np.arange(x_min, x_max + 1) + 0.5
        ys = np.arange(y_min, y_max + 1) + 0.5
        # The arithmetic runs on 1D vectors across and down the box, so no
        # full meshgrid arrays are made. Values match the old grid exactly.
        dx = xs - c[0]
        dy = ys - c[1]
        w0 = ((b[1] - c[1]) * dx[None, :] +
              (c[0] - b[0]) * dy[:, None]) / denominator
        w1 = ((c[1] - a[1]) * dx[None, :] +
              (a[0] - c[0]) * dy[:, None]) / denominator
        w2 = 1.0 - w0 - w1
        inside = (w0 >= -0.02) & (w1 >= -0.02) & (w2 >= -0.02)
        if not inside.any():
            continue
        z = w0 * d[0] + w1 * d[1] + w2 * d[2]
        sub_z = zbuf[y_min:y_max + 1, x_min:x_max + 1]
        update = inside & (z < sub_z)
        if not update.any():
            continue
        sub_z[update] = z[update]
        sub_n = normal[y_min:y_max + 1, x_min:x_max + 1]
        sub_n[update] = unit_faces[index]
        tri = tris[index]
        u0 = w0[update]
        u1 = w1[update]
        u2 = w2[update]
        wx = u0 * tri[0][0] + u1 * tri[1][0] + u2 * tri[2][0]
        wy = u0 * tri[0][1] + u1 * tri[1][1] + u2 * tri[2][1]
        wz = u0 * tri[0][2] + u1 * tri[1][2] + u2 * tri[2][2]
        sub_w = world[y_min:y_max + 1, x_min:x_max + 1]
        sub_w[update, 0] = wx
        sub_w[update, 1] = wy
        sub_w[update, 2] = wz
        mask[y_min:y_max + 1, x_min:x_max + 1] |= update
    base = np.array(rgb(base_colour), np.float32) / 255.0
    shade = np.clip(np.abs(np.sum(normal * light, axis=2)), 0.0, 1.0)
    tone = 0.55 + 0.45 * shade
    albedo = base[None, None, :] * tone[:, :, None]
    scale = max(0.1, float(scale))
    if pattern == "Checker":
        check = ((np.floor(world[:, :, 0] / scale) +
                  np.floor(world[:, :, 2] / scale)) % 2).astype(bool)
        albedo[check] = albedo[check] * 0.55 + 0.12
    elif pattern == "Stripes":
        stripe = (np.floor(world[:, :, 0] / scale) % 2).astype(bool)
        albedo[stripe] = albedo[stripe] * 0.55 + 0.12
    elif pattern == "Noise":
        rng = np.random.default_rng(3)
        noise = rng.random((size, size)).astype(np.float32)
        albedo = albedo * (0.75 + 0.45 * noise[:, :, None])
    elif pattern == "Grid":
        grid = ((np.abs(world[:, :, 0] % scale) < scale * 0.06) |
                (np.abs(world[:, :, 2] % scale) < scale * 0.06))
        albedo[grid] = albedo[grid] * 0.4 + 0.1
    if paint is not None and len(paint) >= 3:
        paint_rgb, paint_mask, model_mask = paint[0], paint[1], paint[2]
        paint_rgb, paint_mask = _fit_paint(paint_rgb, paint_mask,
                                           model_mask, mask)
        if paint_rgb is not None and paint_mask is not None:
            use = paint_mask & mask
            if use.any():
                albedo = np.where(use[:, :, None], paint_rgb, albedo)
    albedo = np.clip(albedo, 0.0, 1.0)
    rgba = np.zeros((size, size, 4), np.float32)
    rgba[:, :, :3] = np.where(mask[:, :, None], albedo, 0.0)
    rgba[:, :, 3] = mask.astype(np.float32)
    normal_rgba = np.zeros((size, size, 4), np.float32)
    normal_rgba[:, :, :3] = np.clip(normal * 0.5 + 0.5, 0.0, 1.0)
    normal_rgba[:, :, 3] = mask.astype(np.float32)
    finite = np.isfinite(zbuf)
    if finite.any():
        low_z, high_z = float(zbuf[finite].min()), float(zbuf[finite].max())
    else:
        low_z = high_z = 0.0
    height = np.zeros((size, size), np.float32)
    span_z = max(1e-6, high_z - low_z)
    height[finite] = 1.0 - (zbuf[finite] - low_z) / span_z
    height_rgba = np.zeros((size, size, 4), np.float32)
    height_rgba[:, :, 0] = height
    height_rgba[:, :, 1] = height
    height_rgba[:, :, 2] = height
    height_rgba[:, :, 3] = mask.astype(np.float32)
    return {"albedo": rgba, "normal": normal_rgba, "height": height_rgba,
            "coverage": float(mask.mean())}


def paint_preview(triangles, size=384, base_colour=(200, 200, 205)):
    """The shaded front view of the model, and the pixels it covers."""
    maps = texture_maps(triangles, size, base_colour, "Plain", 4.0)
    return maps["albedo"][:, :, :3], maps["albedo"][:, :, 3] > 0.5


def _png_base64(array, mode):
    image = Image.fromarray(np.clip(array * 255.0, 0, 255).astype(np.uint8),
                            mode)
    buffer = io.BytesIO()
    image.save(buffer, "PNG", optimize=True)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def _png_from_base64(text, mode):
    raw = base64.b64decode(str(text).encode("ascii"))
    image = Image.open(io.BytesIO(raw)).convert(mode)
    return np.asarray(image, np.float32) / 255.0


def paint_to_dict(paint):
    """A paint state as PNG text, for a project file."""
    if not isinstance(paint, dict):
        return None
    try:
        layer = np.asarray(paint["layer"], np.float32)
        painted = np.asarray(paint["painted"], bool)
        model = np.asarray(paint["model"], bool)
    except Exception:
        return None
    if (layer.ndim != 3 or layer.shape[2] != 3
            or painted.shape != layer.shape[:2]
            or model.shape != painted.shape):
        return None
    return {"size": int(layer.shape[0]),
            "layer": _png_base64(layer, "RGB"),
            "painted": _png_base64(painted.astype(np.float32), "L"),
            "model": _png_base64(model.astype(np.float32), "L"),
            "brush": int(paint.get("brush", 18)),
            "colour": list(rgb(paint.get("colour", (250, 204, 21)))),
            "base_colour": list(rgb(paint.get("base_colour",
                                            (199, 210, 254))))}


def paint_from_dict(data):
    """Read a paint state from a project file."""
    if not isinstance(data, dict):
        return None
    try:
        layer = _png_from_base64(data["layer"], "RGB")
        painted = _png_from_base64(data["painted"], "L") > 0.5
        model = _png_from_base64(data["model"], "L") > 0.5
    except Exception:
        return None
    if (layer.ndim != 3 or layer.shape[2] != 3
            or painted.shape != layer.shape[:2]
            or model.shape != painted.shape):
        return None
    return {"layer": layer, "painted": painted, "model": model,
            "brush": int(data.get("brush", 18)),
            "colour": tuple(rgb(data.get("colour", (250, 204, 21)))),
            "base_colour": tuple(rgb(data.get("base_colour",
                                          (199, 210, 254))))}


def save_map(path, rgba):
    array = np.clip(np.asarray(rgba) * 255.0, 0, 255).astype(np.uint8)
    Image.fromarray(array, "RGBA").save(path, "PNG")
    return path


# ---------------------------------------------------------------------------
# World builder
# ---------------------------------------------------------------------------


def world_objects(style="Village", count=6, seed=3):
    """A list of simple objects for the 3D tab: kind, name, pos, size, colour."""
    rng = np.random.default_rng(int(seed) & 0x7FFFFFFF)
    items = []
    if style == "Abstract":
        palette = ["#f59e0b", "#38bdf8", "#f472b6", "#a3e635", "#c084fc"]
        for index in range(max(3, count)):
            size = (float(rng.uniform(6, 22)), float(rng.uniform(6, 22)),
                    float(rng.uniform(8, 40)))
            items.append({"kind": "box" if index % 2 == 0 else "cylinder",
                          "name": "Shape", "color": palette[index % len(palette)],
                          "pos": (float(rng.uniform(-45, 45)),
                                  float(rng.uniform(-45, 45)), size[2] / 2),
                          "size": size})
    elif style == "Garden":
        for index in range(max(3, count)):
            x = float(rng.uniform(-50, 50))
            y = float(rng.uniform(-50, 50))
            trunk = (2.2, 2.2, float(rng.uniform(14, 24)))
            items.append({"kind": "cylinder", "name": "Trunk",
                          "color": "#8b5e3c", "pos": (x, y, trunk[2] / 2),
                          "size": trunk})
            crown = float(rng.uniform(10, 18))
            items.append({"kind": "sphere", "name": "Crown",
                          "color": "#4d7c0f",
                          "pos": (x, y, trunk[2] + crown * 0.35),
                          "size": (crown, crown, crown)})
    elif style == "City":
        for index in range(max(3, count)):
            width = float(rng.uniform(8, 20))
            depth = float(rng.uniform(8, 20))
            height = float(rng.uniform(18, 70))
            items.append({"kind": "box", "name": "Tower",
                          "color": ["#64748b", "#7c8798", "#94a3b8"][index % 3],
                          "pos": (float(rng.uniform(-48, 48)),
                                  float(rng.uniform(-48, 48)), height / 2),
                          "size": (width, depth, height)})
            if index % 3 == 0:
                items.append({"kind": "box", "name": "Kiosk",
                              "color": "#b45309",
                              "pos": (float(rng.uniform(-45, 45)),
                                      float(rng.uniform(-45, 45)), 2.0),
                              "size": (6, 4, 4)})
    else:  # Village
        for index in range(max(3, count)):
            x = float(rng.uniform(-45, 45))
            y = float(rng.uniform(-45, 45))
            width = float(rng.uniform(10, 18))
            depth = float(rng.uniform(10, 16))
            height = float(rng.uniform(8, 15))
            items.append({"kind": "box", "name": "House",
                          "color": ["#d6c3a1", "#c9b08a", "#e2d3b8"][index % 3],
                          "pos": (x, y, height / 2), "size": (width, depth, height)})
            items.append({"kind": "pyramid", "name": "Roof",
                          "color": "#9f4f3f",
                          "pos": (x, y, height + 3.2),
                          "size": (width * 1.12, depth * 1.12, 6.4)})
            items.append({"kind": "cylinder", "name": "Tree",
                          "color": "#5b7d3a",
                          "pos": (x + width, y - depth, 3.0),
                          "size": (2.0, 2.0, 6.0)})
    return items


def _to_camera(points, eye, right, up, forward):
    local = np.asarray(points, float) - eye
    return np.stack([local @ right, local @ up, local @ forward], axis=-1)


def _clip_near(points, near=2.0):
    """Clip a camera-space polygon to the near plane."""
    if len(points) < 3:
        return None
    out = []
    for index in range(len(points)):
        a = points[index]
        b = points[(index + 1) % len(points)]
        a_in, b_in = a[2] >= near, b[2] >= near
        if a_in:
            out.append(a)
        if a_in != b_in:
            t = (near - a[2]) / (b[2] - a[2])
            out.append(a + t * (b - a))
    if len(out) < 3:
        return None
    return np.array(out, float)


def _project_camera(points, width, height, fov=54.0):
    focal = (height * 0.5) / math.tan(math.radians(fov) * 0.5)
    safe = np.maximum(points[:, 2], 1e-6)
    return np.stack([width * 0.5 + focal * points[:, 0] / safe,
                     height * 0.5 - focal * points[:, 1] / safe], axis=-1)


def _mix(a, b, amount):
    amount = float(max(0.0, min(1.0, amount)))
    return tuple(int(a[i] * (1 - amount) + b[i] * amount) for i in range(3))


def render_world(parts, width=1600, height=900, sky="#dbeafe",
                 ground="#9ca3af", sun_angle=38.0, sun_azimuth=135.0,
                 yaw=-38.0, pitch=16.0, distance=190.0, target=(0, 0, 14),
                 fog=0.35, ground_on=True, grid_lines=True):
    """Render a scene with flat shading. parts is [(triangles, colour)]."""
    width, height = int(width), int(height)
    sky_rgb = np.array(rgb(sky), np.float32)
    ground_rgb = np.array(rgb(ground), np.float32)
    # Sky gradient with a sun.
    yy = np.linspace(0, 1, height, dtype=np.float32)[:, None]
    canvas = (sky_rgb[None, None, :] * (1.0 - 0.35 * yy[:, :, None]) +
              np.array([250, 230, 200], np.float32)[None, None, :] *
              0.35 * yy[:, :, None])
    canvas = np.repeat(canvas, width, axis=1)
    image = Image.fromarray(np.clip(canvas, 0, 255).astype(np.uint8), "RGB")
    draw = ImageDraw.Draw(image)
    sun = (width * 0.5 + math.cos(math.radians(sun_azimuth)) * width * 0.36,
           height * 0.5 - math.sin(math.radians(sun_angle)) * height * 0.42)
    sun_size = max(6.0, height * 0.045)
    for radius, amount in ((sun_size * 4.0, 0.12), (sun_size * 2.4, 0.25),
                           (sun_size * 1.5, 0.55), (sun_size, 0.95)):
        colour = _mix(rgb(sky), (255, 250, 225), amount)
        draw.ellipse((sun[0] - radius, sun[1] - radius,
                      sun[0] + radius, sun[1] + radius),
                     fill=tuple(int(v) for v in colour))
    # Camera.
    target = np.array(target, float)
    cy, sy = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
    cp, sp = math.cos(math.radians(pitch)), math.sin(math.radians(pitch))
    offset = np.array([cp * sy, -cp * cy, sp]) * float(distance)
    eye = target + offset
    forward = target - eye
    forward /= max(1e-9, np.linalg.norm(forward))
    right = np.cross(forward, np.array([0.0, 0.0, 1.0]))
    if np.linalg.norm(right) < 1e-6:
        right = np.array([1.0, 0.0, 0.0])
    right /= np.linalg.norm(right)
    up = np.cross(right, forward)
    light = np.array([math.cos(math.radians(sun_azimuth)) *
                      math.cos(math.radians(sun_angle)),
                      math.sin(math.radians(sun_azimuth)) *
                      math.cos(math.radians(sun_angle)),
                      math.sin(math.radians(sun_angle))])
    if ground_on:
        # The ground is a screen-space fill below the horizon of the camera.
        # This always covers the frame, however close the camera stands.
        focal = (height * 0.5) / math.tan(math.radians(54.0) * 0.5)
        level = forward.copy()
        level[2] = 0.0
        if np.linalg.norm(level) > 1e-9:
            level /= np.linalg.norm(level)
            horizon = height * 0.5 - focal * float(level @ up) / max(
                1e-6, float(level @ forward))
        else:
            horizon = height * 0.5
        horizon = max(-height, min(height * 2.0, horizon))
        top = max(0, int(horizon))
        if top < height:
            rows = height - top
            for row in range(rows):
                amount = row / max(1.0, rows - 1.0)
                colour = _mix(_mix(rgb(ground), rgb(sky), 0.45), rgb(ground),
                              amount)
                draw.line((0, top + row, width, top + row), fill=colour)
            draw.line((0, top, width, top), fill=_mix(rgb(ground), rgb(sky),
                                                      0.55), width=2)
    # Every triangle is moved to the camera and shaded in NumPy passes. A
    # triangle that crosses the near plane still uses the slow clip helper.
    tri_parts = []
    colours = []
    for _part_index, (tris, colour) in enumerate(parts):
        arr = np.asarray(tris, float).reshape(-1, 3, 3)
        if len(arr):
            tri_parts.append(arr)
            colours.extend([rgb(colour)] * len(arr))
    all_tris = (np.concatenate(tri_parts, axis=0) if tri_parts
                else np.empty((0, 3, 3), float))
    count = len(all_tris)
    if count:
        local = all_tris - eye
        cam = np.empty((count, 3, 3), float)
        cam[:, :, 0] = local @ right
        cam[:, :, 1] = local @ up
        cam[:, :, 2] = local @ forward
        normals = np.cross(all_tris[:, 1] - all_tris[:, 0],
                           all_tris[:, 2] - all_tris[:, 0])
        lengths = np.linalg.norm(normals, axis=1)
        good = lengths >= 1e-12
        unit = np.zeros_like(normals)
        safe_length = np.where(good, lengths, 1.0)
        unit[good] = normals[good] / safe_length[good, None]
        towards = eye - all_tris.mean(axis=1)
        facing = (unit[:, 0] * towards[:, 0] +
                  unit[:, 1] * towards[:, 1] +
                  unit[:, 2] * towards[:, 2])
        flip = facing < 0.0
        unit[flip] = -unit[flip]
        lit = (unit[:, 0] * light[0] + unit[:, 1] * light[1] +
               unit[:, 2] * light[2])
        shade = 0.42 + 0.58 * np.maximum(0.0, lit)
        in_front = np.all(cam[:, :, 2] >= 2.0, axis=1)
        clipped_far = {}
        for index in np.nonzero(~in_front)[0]:
            clipped = _clip_near(cam[index], 2.0)
            if clipped is not None:
                clipped_far[int(index)] = clipped
        keep = []
        depths = []
        for index in range(count):
            if not good[index]:
                continue
            if in_front[index]:
                clipped = cam[index]
            else:
                clipped = clipped_far.get(index)
                if clipped is None:
                    continue
            keep.append(index)
            depths.append(float(clipped[:, 2].mean()))
        if keep:
            keep_arr = np.array(keep)
            depth_arr = np.array(depths, float)
            fog_limit = max(0.0, min(0.85, fog))
            fog_arr = fog_limit * np.minimum(
                1.0, 0.30 + np.maximum(0.0, depth_arr) / 420.0)
            sky_tuple = rgb(sky)
            sky_arr = np.array(sky_tuple, float)
            col_arr = np.array([colours[i] for i in keep], float)
            shaded = np.trunc(col_arr * shade[keep_arr][:, None])
            amount = np.clip(fog_arr, 0.0, 1.0)[:, None]
            tone_arr = np.trunc(shaded * (1.0 - amount) +
                                sky_arr[None, :] * amount)
            focal = (height * 0.5) / math.tan(math.radians(54.0) * 0.5)
            front_mask = in_front[keep_arr]
            projected = [None] * len(keep)
            if front_mask.any():
                pts = cam[keep_arr[front_mask]]
                safe_z = np.maximum(pts[:, :, 2], 1e-6)
                px = width * 0.5 + focal * pts[:, :, 0] / safe_z
                py = height * 0.5 - focal * pts[:, :, 1] / safe_z
                packed = np.stack([px, py], axis=-1)
                for n, slot in enumerate(np.nonzero(front_mask)[0]):
                    projected[int(slot)] = packed[n]
            for slot in range(len(keep)):
                if projected[slot] is None:
                    projected[slot] = _project_camera(
                        clipped_far[int(keep[slot])], width, height)
            order = np.argsort(-depth_arr, kind="stable")
            for slot in order:
                slot = int(slot)
                tone = tuple(int(v) for v in tone_arr[slot])
                points = [(float(p[0]), float(p[1]))
                          for p in projected[slot]]
                draw.polygon(points, fill=tone)
    # Soft vignette.
    vignette = Image.new("L", (width, height), 0)
    vdraw = ImageDraw.Draw(vignette)
    vdraw.ellipse((-width * 0.18, -height * 0.30, width * 1.18, height * 1.30),
                  fill=255)
    vignette = vignette.filter(ImageFilter.GaussianBlur(width * 0.06))
    dark = Image.new("RGB", (width, height), (0, 0, 0))
    image = Image.composite(image, dark, vignette.point(lambda v: 190 + v // 4))
    return np.asarray(image.convert("RGB"), np.float32) / 255.0


# ---------------------------------------------------------------------------
# Windows
# ---------------------------------------------------------------------------

from PyQt6.QtCore import QPointF, QRectF, QTimer, Qt, pyqtSignal  # noqa: E402
from PyQt6.QtGui import QColor, QImage, QPainter, QPen  # noqa: E402
from PyQt6.QtWidgets import (  # noqa: E402
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
    QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSpinBox,
    QVBoxLayout, QWidget,
)


def _colour_button(colour, parent):
    from omp_create_image import ColourButton as ImageColourButton
    return ImageColourButton(colour, parent)


class _Window(QDialog):
    def __init__(self, title, note, parent=None, ok_text="Continue"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(520)
        root = QVBoxLayout(self)
        label = QLabel(note)
        label.setWordWrap(True)
        label.setStyleSheet("color: #a1a1aa;")
        root.addWidget(label)
        self.form = QFormLayout()
        root.addLayout(self.form)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText(ok_text)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        root.addWidget(self.buttons)

    def add(self, text, widget):
        self.form.addRow(text, widget)
        return widget


class PrintPrepDialog(_Window):
    """Settings for the slicer."""

    def __init__(self, parent=None):
        super().__init__(
            "3D Print Prep",
            "Turn the model on this tab into G-code for a filament printer. "
            "The plan is simple: walls, infill and optional support pillars. "
            "Look at the G-code in a printer preview before you print.",
            parent, "Save G-code...")
        self.spin_layer = self.add("Layer height (mm)", QDoubleSpinBox())
        self.spin_layer.setRange(0.06, 0.5)
        self.spin_layer.setSingleStep(0.02)
        self.spin_layer.setValue(0.20)
        self.spin_infill = self.add("Infill (%)", QSpinBox())
        self.spin_infill.setRange(0, 100)
        self.spin_infill.setValue(20)
        self.spin_walls = self.add("Wall lines", QSpinBox())
        self.spin_walls.setRange(1, 6)
        self.spin_walls.setValue(2)
        self.spin_nozzle = self.add("Nozzle (mm)", QDoubleSpinBox())
        self.spin_nozzle.setRange(0.2, 1.0)
        self.spin_nozzle.setSingleStep(0.05)
        self.spin_nozzle.setValue(0.4)
        self.spin_bed = self.add("Bed size (mm)", QSpinBox())
        self.spin_bed.setRange(100, 1000)
        self.spin_bed.setValue(220)
        self.spin_speed = self.add("Print speed (mm/s)", QSpinBox())
        self.spin_speed.setRange(10, 150)
        self.spin_speed.setValue(40)
        self.check_support = self.add("", QCheckBox(
            "Add simple support pillars under overhangs"))
        self.spin_nozzle_t = self.add("Nozzle heat (C)", QSpinBox())
        self.spin_nozzle_t.setRange(150, 300)
        self.spin_nozzle_t.setValue(200)
        self.spin_bed_t = self.add("Bed heat (C)", QSpinBox())
        self.spin_bed_t.setRange(0, 120)
        self.spin_bed_t.setValue(60)

    def values(self):
        return {"layer_height": float(self.spin_layer.value()),
                "infill": int(self.spin_infill.value()),
                "walls": int(self.spin_walls.value()),
                "nozzle": float(self.spin_nozzle.value()),
                "bed": int(self.spin_bed.value()),
                "speed": int(self.spin_speed.value()),
                "supports": bool(self.check_support.isChecked()),
                "temperatures": (int(self.spin_nozzle_t.value()),
                                 int(self.spin_bed_t.value()))}


class PaintCanvas(QWidget):
    """The front view of the model. Drag the mouse to paint on it."""

    changed = pyqtSignal()

    def __init__(self, preview, mask, base_colour=(200, 200, 205),
                 brush_colour=(250, 204, 21), parent=None):
        super().__init__(parent)
        self.preview = np.asarray(preview, np.float32)
        self.mask = np.asarray(mask, bool)
        if not self.mask.any():
            raise ValueError("The model has no front view to paint on.")
        self.map_h, self.map_w = self.mask.shape
        self.base_colour = rgb(base_colour)
        self.base = np.tile(np.array(self.base_colour, np.float32) / 255.0,
                            (self.map_h, self.map_w, 1))
        self.layer = self.base.copy()
        self.painted = np.zeros((self.map_h, self.map_w), bool)
        self.colour = rgb(brush_colour)
        self.brush = 18
        self.erase = False
        self._last = None
        self._hover = None
        self._stroke_before = None
        self.undo_stack = []
        self.redo_stack = []
        self.setMinimumSize(380, 380)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setToolTip("Drag to paint. The brush stops at the edge of the "
                        "model. Use Erase or Clear paint to take it away.")

    def _snapshot(self):
        return self.layer.copy(), self.painted.copy()

    def _push_history(self, before):
        """Keep only the rectangle that the stroke changed."""
        if before is None:
            return
        layer, painted = before
        changed = (self.layer != layer).any(axis=2) | (self.painted != painted)
        if not changed.any():
            return
        rows, cols = np.where(changed)
        y0, y1 = int(rows.min()), int(rows.max()) + 1
        x0, x1 = int(cols.min()), int(cols.max()) + 1
        box = (x0, x1, y0, y1)
        self.undo_stack.append({
            "box": box,
            "before": (layer[y0:y1, x0:x1].copy(),
                       painted[y0:y1, x0:x1].copy()),
            "after": (self.layer[y0:y1, x0:x1].copy(),
                      self.painted[y0:y1, x0:x1].copy())})
        del self.undo_stack[:-40]
        self.redo_stack.clear()

    def _apply_patch(self, entry, side):
        x0, x1, y0, y1 = entry["box"]
        layer, painted = entry[side]
        self.layer[y0:y1, x0:x1] = layer
        self.painted[y0:y1, x0:x1] = painted

    def undo(self):
        if not self.undo_stack:
            return False
        entry = self.undo_stack.pop()
        self._apply_patch(entry, "before")
        self.redo_stack.append(entry)
        self._last = None
        self.update()
        self.changed.emit()
        return True

    def redo(self):
        if not self.redo_stack:
            return False
        entry = self.redo_stack.pop()
        self._apply_patch(entry, "after")
        self.undo_stack.append(entry)
        self._last = None
        self.update()
        self.changed.emit()
        return True

    def state(self):
        """Everything the window needs to open again with this paint."""
        return {"layer": self.layer.copy(), "painted": self.painted.copy(),
                "model": self.mask.copy(), "brush": int(self.brush),
                "colour": tuple(self.colour),
                "base_colour": tuple(self.base_colour)}

    def restore(self, state):
        """Put a saved paint layer back on the canvas."""
        if not isinstance(state, dict):
            return False
        try:
            layer = np.asarray(state["layer"], np.float32)
            painted = np.asarray(state["painted"], bool)
        except Exception:
            return False
        if not np.isfinite(layer).all():
            return False
        if layer.shape != self.layer.shape or painted.shape != self.painted.shape:
            model = np.asarray(state.get("model"), bool)
            if model.shape != painted.shape:
                return False
            layer, painted = _fit_paint(layer, painted, model, self.mask)
            if layer is None or painted is None:
                return False
        self.layer = np.clip(layer, 0.0, 1.0)
        self.painted = painted & self.mask
        if "base_colour" in state:
            try:
                self.base_colour = rgb(state["base_colour"])
            except Exception:
                pass
        self.undo_stack.clear()
        self.redo_stack.clear()
        self._stroke_before = None
        self.update()
        self.changed.emit()
        return True

    def reset(self):
        before = self._snapshot()
        self.layer[...] = self.base
        self.painted[:] = False
        self._last = None
        self._push_history(before)
        self.update()
        self.changed.emit()

    def set_base(self, preview, mask, base_colour):
        """A new base colour, while the painted marks stay."""
        self.preview = np.asarray(preview, np.float32)
        self.mask = np.asarray(mask, bool)
        self.base_colour = rgb(base_colour)
        self.base = np.tile(np.array(self.base_colour, np.float32) / 255.0,
                            (self.map_h, self.map_w, 1))
        self.layer[~self.painted] = self.base[~self.painted]
        self.update()
        self.changed.emit()

    def set_brush(self, size):
        self.brush = max(1, int(size))
        self.update()

    def stamp(self, x, y):
        """Paint one round mark at a picture pixel. Returns the count."""
        radius = max(1, int(self.brush))
        x0, x1 = max(0, x - radius), min(self.map_w, x + radius + 1)
        y0, y1 = max(0, y - radius), min(self.map_h, y + radius + 1)
        if x1 <= x0 or y1 <= y0:
            return 0
        disc = self._disc_for(radius)
        dx0 = x0 - (x - radius)
        dy0 = y0 - (y - radius)
        allowed = disc[dy0:dy0 + (y1 - y0), dx0:dx0 + (x1 - x0)]
        allowed = allowed & self.mask[y0:y1, x0:x1]
        count = int(allowed.sum())
        if not count:
            return 0
        self._apply_allowed(x0, x1, y0, y1, allowed)
        return count

    _DISC_CACHE = {}

    @classmethod
    def _disc_for(cls, radius):
        """One reusable round mask for a brush size, shape (2r+1, 2r+1)."""
        key = int(radius)
        disc = cls._DISC_CACHE.get(key)
        if disc is None:
            axis = np.arange(-key, key + 1, dtype=np.int64)
            disc = ((axis[None, :] * axis[None, :]) +
                    (axis[:, None] * axis[:, None])) <= key * key
            if len(cls._DISC_CACHE) >= 12:
                cls._DISC_CACHE.clear()
            cls._DISC_CACHE[key] = disc
        return disc

    def _apply_allowed(self, x0, x1, y0, y1, allowed):
        """Write the brush colour, or erase, on the allowed pixels."""
        if self.erase:
            layer = self.layer[y0:y1, x0:x1]
            layer[allowed] = self.base[y0:y1, x0:x1][allowed]
            painted = self.painted[y0:y1, x0:x1]
            painted[allowed] = False
        else:
            colour = np.array(self.colour, np.float32) / 255.0
            layer = self.layer[y0:y1, x0:x1]
            layer[allowed] = colour
            painted = self.painted[y0:y1, x0:x1]
            painted[allowed] = True

    def _stroke_line(self, x0, y0, x1, y1):
        """Paint every step of a stroke with one merged round mask.

        The old loop stamped the brush at every step. A solid round brush
        gives the same result as one union of those discs, so the boxes are
        merged with OR and written once. A 256 px brush stroke no longer
        stamps a 500 x 500 disc on every pixel of the line.
        """
        steps = max(1, int(np.hypot(x1 - x0, y1 - y0)))
        radius = max(1, int(self.brush))
        centres = []
        seen = set()
        for step in range(steps + 1):
            t = step / float(steps)
            cx = int(round(x0 + (x1 - x0) * t))
            cy = int(round(y0 + (y1 - y0) * t))
            key = (cx, cy)
            if key not in seen:
                seen.add(key)
                centres.append(key)
        if len(centres) == 1:
            self.stamp(centres[0][0], centres[0][1])
            return
        xs = [c[0] for c in centres]
        ys = [c[1] for c in centres]
        bx0 = max(0, min(xs) - radius)
        bx1 = min(self.map_w, max(xs) + radius + 1)
        by0 = max(0, min(ys) - radius)
        by1 = min(self.map_h, max(ys) + radius + 1)
        if bx1 <= bx0 or by1 <= by0:
            return
        cover = np.zeros((by1 - by0, bx1 - bx0), bool)
        disc = self._disc_for(radius)
        for cx, cy in centres:
            sx0 = max(0, cx - radius)
            sx1 = min(self.map_w, cx + radius + 1)
            sy0 = max(0, cy - radius)
            sy1 = min(self.map_h, cy + radius + 1)
            if sx1 <= sx0 or sy1 <= sy0:
                continue
            di = sx0 - (cx - radius)
            dj = sy0 - (cy - radius)
            cover[sy0 - by0:sy1 - by0, sx0 - bx0:sx1 - bx0] |= disc[
                dj:dj + (sy1 - sy0), di:di + (sx1 - sx0)]
        allowed = cover & self.mask[by0:by1, bx0:bx1]
        if allowed.any():
            self._apply_allowed(bx0, bx1, by0, by1, allowed)

    def paint_line(self, x0, y0, x1, y1):
        """Paint one stroke from a picture pixel to another."""
        before = self._snapshot()
        self._stroke_line(x0, y0, x1, y1)
        self._push_history(before)
        self.update()
        self.changed.emit()

    def _display(self):
        picture = self.preview.copy()
        picture[~self.mask] = np.array([0.11, 0.11, 0.13], np.float32)
        if self.painted.any():
            tone = np.clip(0.62 + 0.65 * self.preview.mean(axis=2), 0.5, 1.25)
            painted = self.painted
            picture[painted] = np.clip(
                self.layer[painted] * tone[painted, None], 0.0, 1.0)
        return picture

    def _image_rect(self):
        """The square part of the widget that holds the picture."""
        side = min(self.width(), self.height())
        return QRectF((self.width() - side) / 2.0,
                      (self.height() - side) / 2.0, side, side)

    def _to_picture(self, position):
        rect = self._image_rect()
        if rect.width() < 1 or not rect.contains(position):
            return None
        x = int((position.x() - rect.x()) * self.map_w / rect.width())
        y = int((position.y() - rect.y()) * self.map_h / rect.height())
        return x, y

    def paintEvent(self, event):
        data = np.ascontiguousarray(
            (np.clip(self._display(), 0.0, 1.0) * 255).astype(np.uint8))
        image = QImage(data.data, self.map_w, self.map_h,
                       3 * self.map_w, QImage.Format.Format_RGB888).copy()
        rect = self._image_rect()
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#0f0f12"))
        painter.drawImage(rect, image)
        painter.setPen(QPen(QColor("#3f3f46"), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(rect)
        if self._hover is not None and rect.contains(self._hover):
            radius = self.brush * rect.width() / max(1, self.map_w)
            painter.setPen(QPen(QColor("#ffffff"), 1.2))
            painter.drawEllipse(QPointF(self._hover), radius, radius)
        painter.end()

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        point = self._to_picture(event.position())
        if point is None:
            return
        self._last = point
        self._stroke_before = self._snapshot()
        self.stamp(point[0], point[1])
        self.update()

    def mouseMoveEvent(self, event):
        self._hover = event.position()
        if self._last is None or not (event.buttons() & Qt.MouseButton.LeftButton):
            self.update()
            return
        point = self._to_picture(event.position())
        if point is None:
            return
        self._stroke_line(self._last[0], self._last[1], point[0], point[1])
        self._last = point
        self.update()

    def mouseReleaseEvent(self, event):
        if self._last is not None and event.button() == Qt.MouseButton.LeftButton:
            self._last = None
            self._push_history(self._stroke_before)
            self._stroke_before = None
            self.update()
            self.changed.emit()

    def leaveEvent(self, event):
        self._hover = None
        self.update()


class TexturePainterDialog(_Window):
    """Paint the model, then bake colour, normal and height maps."""

    def __init__(self, triangles, object_names, parent=None, stored=None):
        super().__init__(
            "Texture Painter",
            "Paint on the model with the mouse, then bake the colour, normal "
            "and height maps from what you painted. Drag to paint a stroke. "
            "Ctrl+Z undoes a stroke and Ctrl+Y puts it back. This is a "
            "front-view bake, not a UV unwrap.",
            parent, "Bake Texture Maps...")
        self.triangles = np.asarray(triangles, np.float32).reshape(-1, 3, 3)
        base = (rgb(stored.get("base_colour", (199, 210, 254)))
                if stored else (199, 210, 254))
        preview, mask = paint_preview(self.triangles, 384, base)
        self.canvas = PaintCanvas(preview, mask, base, (250, 204, 21))
        if stored:
            self.canvas.restore(stored)
        self.form.addRow(self.canvas)
        brush_row = QWidget()
        brush_layout = QHBoxLayout(brush_row)
        brush_layout.setContentsMargins(0, 0, 0, 0)
        self.btn_brush_colour = _colour_button("#facc15", self)
        self.btn_brush_colour.setToolTip("The colour of the brush.")
        self.btn_brush_colour.clicked.connect(
            lambda: QTimer.singleShot(0, self._brush_colour_changed))
        self.spin_brush = QSpinBox()
        self.spin_brush.setRange(2, 120)
        self.spin_brush.setValue(18)
        self.spin_brush.setSuffix(" px")
        self.spin_brush.valueChanged.connect(self.canvas.set_brush)
        self.check_erase = QCheckBox("Erase")
        self.check_erase.toggled.connect(
            lambda checked: setattr(self.canvas, "erase", bool(checked)))
        clear = QPushButton("Clear paint")
        clear.clicked.connect(self.canvas.reset)
        self.undo_button = QPushButton("Undo")
        self.undo_button.setToolTip("Undo the last brush stroke (Ctrl+Z)")
        self.undo_button.clicked.connect(self.canvas.undo)
        self.redo_button = QPushButton("Redo")
        self.redo_button.setToolTip("Put the stroke back (Ctrl+Y)")
        self.redo_button.clicked.connect(self.canvas.redo)
        brush_layout.addWidget(QLabel("Colour"))
        brush_layout.addWidget(self.btn_brush_colour)
        brush_layout.addWidget(QLabel("Size"))
        brush_layout.addWidget(self.spin_brush)
        brush_layout.addWidget(self.check_erase)
        brush_layout.addWidget(clear)
        brush_layout.addWidget(self.undo_button)
        brush_layout.addWidget(self.redo_button)
        brush_layout.addStretch(1)
        self.form.addRow("Brush", brush_row)
        self.canvas.changed.connect(self._refresh_history_buttons)
        if stored:
            try:
                self.spin_brush.setValue(
                    max(2, min(120, int(stored.get("brush", 18)))))
                self.btn_brush_colour.set_colour(
                    stored.get("colour", (250, 204, 21)))
                self.canvas.colour = rgb(self.btn_brush_colour.value())
            except Exception:
                pass
        self._refresh_history_buttons()
        self.combo_object = self.add("Object", QComboBox())
        for name in object_names or []:
            self.combo_object.addItem(name)
        self.btn_colour = self.add("Base colour", _colour_button(base, self))
        self.btn_colour.clicked.connect(
            lambda: QTimer.singleShot(0, self._base_colour_changed))
        self.combo_pattern = self.add("Pattern (unpainted)", QComboBox())
        self.combo_pattern.addItems(["Plain", "Checker", "Stripes", "Grid",
                                     "Noise"])
        self.spin_scale = self.add("Pattern size (mm)", QDoubleSpinBox())
        self.spin_scale.setRange(0.5, 60.0)
        self.spin_scale.setValue(4.0)
        self.spin_size = self.add("Map size (px)", QComboBox())
        for value in (256, 512, 1024, 2048):
            self.spin_size.addItem("%d x %d" % (value, value), value)
        self.spin_size.setCurrentIndex(1)

    def _brush_colour_changed(self):
        self.canvas.colour = rgb(self.btn_brush_colour.value())
        self.canvas.update()

    def _base_colour_changed(self):
        colour = self.btn_colour.value()
        try:
            preview, mask = paint_preview(self.triangles, 384, colour)
        except Exception:
            return
        self.canvas.set_base(preview, mask, colour)

    def _refresh_history_buttons(self):
        self.undo_button.setEnabled(bool(self.canvas.undo_stack))
        self.redo_button.setEnabled(bool(self.canvas.redo_stack))

    def keyPressEvent(self, event):
        ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if ctrl and event.key() in (Qt.Key.Key_Z, Qt.Key.Key_Y):
            if event.key() == Qt.Key.Key_Y or shift:
                self.canvas.redo()
            else:
                self.canvas.undo()
            event.accept()
            return
        super().keyPressEvent(event)

    def paint_state(self):
        """The paint layer and brush settings, to keep with the model."""
        state = self.canvas.state()
        state["brush"] = int(self.spin_brush.value())
        state["colour"] = tuple(self.btn_brush_colour.value())
        state["base_colour"] = tuple(self.btn_colour.value())
        return state

    def values(self):
        return {"object": self.combo_object.currentText(),
                "colour": self.btn_colour.value(),
                "pattern": self.combo_pattern.currentText(),
                "scale": float(self.spin_scale.value()),
                "size": int(self.spin_size.currentData()),
                "brush": int(self.spin_brush.value()),
                "paint": (self.canvas.layer.copy(),
                          self.canvas.painted.copy(),
                          self.canvas.mask.copy()),
                "painted": bool(self.canvas.painted.any())}


class WorldBuilderDialog(_Window):
    """A small room, street or garden with light and a camera."""

    def __init__(self, parent=None):
        super().__init__(
            "World Builder",
            "Build a scene from simple objects, set the light and the camera, "
            "then render a picture or put the objects on the 3D tab.",
            parent, "Render Picture")
        self.combo_style = self.add("Scene", QComboBox())
        self.combo_style.addItems(["Village", "Garden", "City", "Abstract"])
        self.spin_count = self.add("Objects", QSpinBox())
        self.spin_count.setRange(3, 30)
        self.spin_count.setValue(7)
        self.btn_sky = self.add("Sky", _colour_button("#bfdbfe", self))
        self.btn_ground = self.add("Ground", _colour_button("#9ca3af", self))
        self.spin_sun = self.add("Sun height (deg)", QSpinBox())
        self.spin_sun.setRange(5, 85)
        self.spin_sun.setValue(38)
        self.spin_azimuth = self.add("Sun side (deg)", QSpinBox())
        self.spin_azimuth.setRange(0, 359)
        self.spin_azimuth.setValue(135)
        self.spin_yaw = self.add("Camera turn (deg)", QSpinBox())
        self.spin_yaw.setRange(-180, 180)
        self.spin_yaw.setValue(-38)
        self.spin_pitch = self.add("Camera height (deg)", QSpinBox())
        self.spin_pitch.setRange(2, 70)
        self.spin_pitch.setValue(16)
        self.spin_seed = self.add("Seed", QSpinBox())
        self.spin_seed.setRange(1, 9999)
        self.spin_seed.setValue(3)
        self.check_shadow = self.add("", QCheckBox("Ground and horizon line"))
        self.check_shadow.setChecked(True)
        self.combo_place = self.add("Result", QComboBox())
        self.combo_place.addItem("A picture in a new tab", "picture")
        self.combo_place.addItem("Objects on the 3D tab", "scene")
        self.combo_size = self.add("Picture size", QComboBox())
        for label, w, h in (("1600 x 900", 1600, 900),
                            ("1920 x 1080", 1920, 1080),
                            ("1080 x 1080", 1080, 1080)):
            self.combo_size.addItem(label, (w, h))

    def values(self):
        width, height = self.combo_size.currentData()
        return {"style": self.combo_style.currentText(),
                "count": int(self.spin_count.value()),
                "sky": self.btn_sky.value(),
                "ground": self.btn_ground.value(),
                "sun": int(self.spin_sun.value()),
                "azimuth": int(self.spin_azimuth.value()),
                "yaw": int(self.spin_yaw.value()),
                "pitch": int(self.spin_pitch.value()),
                "seed": int(self.spin_seed.value()),
                "ground_on": bool(self.check_shadow.isChecked()),
                "place": self.combo_place.currentData(),
                "width": width, "height": height}
