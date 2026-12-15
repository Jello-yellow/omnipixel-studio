"""Picture creation tools for OmniPixel Studio.

Layout studio, mockup studio, comic pages, pixel art, sprite sheets,
pattern charts and procedural patterns. The tools return plain arrays, so
the main program owns the tabs and the history.

This module does not import the main program.
"""

import base64
import io
import math
import os
import random

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def rgb(value, fallback=(255, 255, 255)):
    """A colour as an (r, g, b) tuple of 0..255."""
    try:
        if isinstance(value, str):
            value = value.strip().lstrip("#")
            if len(value) == 3:
                value = "".join(c * 2 for c in value)
            return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))
        if len(value) >= 3:
            return tuple(max(0, min(255, int(v))) for v in value[:3])
    except Exception:
        pass
    return tuple(fallback)


def hex_colour(value):
    return "#%02x%02x%02x" % rgb(value)


def load_font(name, size):
    candidates = []
    if name:
        candidates.append(str(name))
    candidates += ["segoeui.ttf", "arial.ttf", "DejaVuSans.ttf",
                  "georgia.ttf", "impact.ttf", "consola.ttf"]
    for candidate in candidates:
        try:
            return ImageFont.truetype(candidate, max(1, int(size)))
        except Exception:
            continue
    return ImageFont.load_default()


def to_pil(rgba):
    array = np.asarray(rgba, dtype=np.float32)
    if array.ndim == 3 and array.shape[2] == 3:
        array = np.concatenate(
            [array, np.ones(array.shape[:2] + (1,), np.float32)], axis=2)
    return Image.fromarray(np.clip(array * 255.0, 0, 255).astype(np.uint8),
                           "RGBA")


def to_rgba_float(pil):
    return np.asarray(pil.convert("RGBA"), dtype=np.float32) / 255.0


def blank_rgba(width, height, colour=(255, 255, 255, 255)):
    array = np.empty((int(height), int(width), 4), np.float32)
    array[:, :, :] = np.array([c / 255.0 for c in colour[:4]], np.float32)
    return array


def cover(pil, width, height):
    """Crop and scale a picture to fill a box, keeping its shape."""
    width, height = max(1, int(width)), max(1, int(height))
    img = pil.convert("RGBA")
    if img.width <= 0 or img.height <= 0:
        return Image.new("RGBA", (width, height), (0, 0, 0, 255))
    scale = max(width / img.width, height / img.height)
    size = (max(1, int(round(img.width * scale))),
            max(1, int(round(img.height * scale))))
    img = img.resize(size, Image.LANCZOS)
    left = max(0, (img.width - width) // 2)
    top = max(0, (img.height - height) // 2)
    return img.crop((left, top, left + width, top + height))


def contain(pil, width, height):
    width, height = max(1, int(width)), max(1, int(height))
    img = pil.convert("RGBA")
    scale = min(width / max(1, img.width), height / max(1, img.height))
    size = (max(1, int(round(img.width * scale))),
            max(1, int(round(img.height * scale))))
    img = img.resize(size, Image.LANCZOS)
    box = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    box.alpha_composite(img, ((width - img.width) // 2,
                              (height - img.height) // 2))
    return box


def wrap_lines(draw, text, font, max_width):
    """Break a paragraph into lines that fit a width."""
    lines = []
    for paragraph in str(text or "").splitlines() or [""]:
        words = paragraph.split()
        if not words:
            lines.append("")
            continue
        line = words[0]
        for word in words[1:]:
            trial = line + " " + word
            if draw.textlength(trial, font=font) <= max_width:
                line = trial
            else:
                lines.append(line)
                line = word
        lines.append(line)
    return lines


def fit_font(draw, text, name, max_width, start_size, min_size=10,
             max_lines=3):
    """The largest font size that keeps a short text inside a width."""
    size = max(min_size, int(start_size))
    while size > min_size:
        font = load_font(name, size)
        lines = wrap_lines(draw, text, font, max_width)
        if len(lines) <= max_lines and all(
                draw.textlength(line, font=font) <= max_width for line in lines):
            return font, lines
        size -= 2
    font = load_font(name, min_size)
    return font, wrap_lines(draw, text, font, max_width)


# ---------------------------------------------------------------------------
# Layout and vector studio
# ---------------------------------------------------------------------------

LAYOUT_PAGES = [
    ("A4 portrait", 1240, 1754),
    ("A4 landscape", 1754, 1240),
    ("US Letter", 1275, 1650),
    ("Square post", 1080, 1080),
    ("Story 9:16", 1080, 1920),
    ("Poster 18 x 24 in", 2700, 3600),
    ("Presentation 16:9", 1920, 1080),
]


def make_layout_plan(spec):
    """Turn a set of words and colours into placed page elements."""
    width = max(200, int(spec.get("width", 1240)))
    height = max(200, int(spec.get("height", 1754)))
    margin = max(20, int(spec.get("margin", min(width, height) * 0.075)))
    bg = rgb(spec.get("bg", (18, 18, 20)))
    ink = rgb(spec.get("ink", (245, 245, 245)))
    accent = rgb(spec.get("accent", (250, 204, 21)))
    font_name = spec.get("font") or "segoeui.ttf"
    elements = [{"kind": "rect", "box": (0, 0, width, height), "fill": bg},
                {"kind": "rect", "box": (0, 0, width, max(6, int(height * 0.012))),
                 "fill": accent}]
    measure = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    inner = width - margin * 2
    cursor = margin + int(height * 0.015)

    kicker = str(spec.get("kicker", "") or "").strip()
    if kicker:
        size = max(14, int(margin * 0.30))
        font = load_font(font_name, size)
        lines = wrap_lines(measure, kicker.upper(), font, inner)
        for line in lines[:2]:
            elements.append({"kind": "text", "text": line, "xy": (margin, cursor),
                             "size": size, "fill": accent, "font": font_name,
                             "spacing": 0})
            cursor += int(size * 1.25)
        cursor += int(size * 0.45)

    title = str(spec.get("title", "") or "").strip()
    if title:
        start = int(height * (0.055 if height > width else 0.075))
        font, lines = fit_font(measure, title, font_name, inner, start,
                               max(12, int(start * 0.45)), 3)
        size = font.size
        for line in lines[:3]:
            elements.append({"kind": "text", "text": line, "xy": (margin, cursor),
                             "size": size, "fill": ink, "font": font_name,
                             "spacing": max(2, int(size * 0.06))})
            cursor += int(size * 1.08)
        cursor += int(size * 0.30)

    subtitle = str(spec.get("subtitle", "") or "").strip()
    if subtitle:
        size = max(13, int(margin * 0.24))
        font = load_font(font_name, size)
        lines = wrap_lines(measure, subtitle, font, inner)
        for line in lines[:3]:
            elements.append({"kind": "text", "text": line, "xy": (margin, cursor),
                             "size": size, "fill": _mix(ink, bg, 0.25),
                             "font": font_name, "spacing": 0})
            cursor += int(size * 1.35)
        cursor += int(size * 0.55)

    footer_height = int(height * 0.10)
    body = str(spec.get("body", "") or "").strip()
    body_bottom = height - margin - footer_height
    if spec.get("image_first"):
        image_box = (margin + int(inner * 0.52), cursor,
                     int(inner * 0.48), max(40, int(height * 0.34)))
        cursor = image_box[1] + image_box[3] + int(margin * 0.6)
    else:
        image_box = None
    if body and cursor < body_bottom - 20:
        size = max(13, int(margin * 0.22))
        font = load_font(font_name, size)
        lines = wrap_lines(measure, body, font, inner)
        line_height = int(size * 1.55)
        room = max(1, (body_bottom - cursor) // line_height)
        lines = lines[:room]
        for index, line in enumerate(lines):
            elements.append({"kind": "text", "text": line,
                             "xy": (margin, cursor + index * line_height),
                             "size": size, "fill": _mix(ink, bg, 0.12),
                             "font": font_name, "spacing": 0})
        cursor += len(lines) * line_height + int(size * 0.7)

    if image_box is None:
        room = height - cursor - margin - footer_height
        if spec.get("has_image") and room > height * 0.16:
            image_box = (margin, cursor, inner, room)

    footer = str(spec.get("footer", "") or "").strip()
    handle = str(spec.get("handle", "") or "").strip()
    footer_y = height - margin - int(footer_height * 0.45)
    elements.append({"kind": "rect",
                     "box": (margin, footer_y - int(margin * 0.35),
                             inner, max(1, int(height * 0.004))),
                     "fill": _mix(ink, bg, 0.75)})
    if footer:
        size = max(11, int(margin * 0.17))
        elements.append({"kind": "text", "text": footer,
                         "xy": (margin, footer_y), "size": size,
                         "fill": _mix(ink, bg, 0.35), "font": font_name,
                         "spacing": 0})
    if handle:
        size = max(11, int(margin * 0.17))
        elements.append({"kind": "text", "text": handle,
                         "xy": (width - margin, footer_y), "size": size,
                         "fill": accent, "font": font_name, "spacing": 0,
                         "align": "right"})
    plan = {"width": width, "height": height, "bg": bg, "ink": ink,
            "accent": accent, "elements": elements}
    if image_box and spec.get("has_image"):
        plan["image_box"] = image_box
    return plan


def _mix(a, b, amount):
    amount = max(0.0, min(1.0, float(amount)))
    return tuple(int(round(a[i] * (1.0 - amount) + b[i] * amount))
                 for i in range(3))


def draw_layout(plan, picture=None, background_only=False):
    """Draw a plan to an RGBA picture. The picture goes in the image box."""
    width, height = plan["width"], plan["height"]
    canvas = Image.new("RGBA", (width, height), tuple(plan["bg"]) + (255,))
    draw = ImageDraw.Draw(canvas)
    for item in plan["elements"]:
        if item["kind"] != "rect":
            continue
        x, y, w, h = item["box"]
        draw.rectangle((x, y, x + w, y + h), fill=tuple(item["fill"]) + (255,))
    box = plan.get("image_box")
    if picture is not None and box:
        x, y, w, h = [int(v) for v in box]
        canvas.alpha_composite(cover(picture, w, h), (x, y))
        draw.rectangle((x, y, x + w - 1, y + h - 1),
                       outline=(255, 255, 255, 60), width=2)
    if background_only:
        return to_rgba_float(canvas)
    for item in plan["elements"]:
        if item["kind"] != "text":
            continue
        font = load_font(item.get("font"), item["size"])
        text = item["text"]
        x, y = item["xy"]
        if item.get("align") == "right":
            x = x - draw.textlength(text, font=font)
        draw.text((int(x), int(y)), text, font=font,
                  fill=tuple(item["fill"]) + (255,),
                  spacing=int(item.get("spacing", 0)))
    return to_rgba_float(canvas)


def layout_svg(plan, picture=None):
    """The page as real SVG: rectangles, text and an embedded picture."""
    width, height = plan["width"], plan["height"]
    parts = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<svg xmlns="http://www.w3.org/2000/svg" '
             'xmlns:xlink="http://www.w3.org/1999/xlink" '
             'width="%d" height="%d" viewBox="0 0 %d %d">' %
             (width, height, width, height)]
    for item in plan["elements"]:
        if item["kind"] == "rect":
            x, y, w, h = item["box"]
            parts.append('<rect x="%d" y="%d" width="%d" height="%d" '
                         'fill="%s"/>' % (x, y, w, h, hex_colour(item["fill"])))
    box = plan.get("image_box")
    if picture is not None and box:
        x, y, w, h = [int(v) for v in box]
        buf = io.BytesIO()
        cover(picture, w, h).save(buf, "PNG")
        data = base64.b64encode(buf.getvalue()).decode("ascii")
        parts.append('<image x="%d" y="%d" width="%d" height="%d" '
                     'xlink:href="data:image/png;base64,%s"/>' %
                     (x, y, w, h, data))
    for item in plan["elements"]:
        if item["kind"] != "text":
            continue
        x, y = item["xy"]
        anchor = "end" if item.get("align") == "right" else "start"
        parts.append(
            '<text x="%d" y="%d" font-family="%s" font-size="%d" '
            'fill="%s" text-anchor="%s">%s</text>' %
            (int(x), int(y) + int(item["size"] * 0.98),
             _xml(font_family(item.get("font"))), int(item["size"]),
             hex_colour(item["fill"]), anchor, _xml(item["text"])))
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


FONT_FAMILIES = {
    "segoeui.ttf": "Segoe UI", "arial.ttf": "Arial",
    "calibri.ttf": "Calibri", "georgia.ttf": "Georgia",
    "times.ttf": "Times New Roman", "cour.ttf": "Courier New",
    "verdana.ttf": "Verdana", "trebuc.ttf": "Trebuchet MS",
    "impact.ttf": "Impact", "consola.ttf": "Consolas",
}


def font_family(font):
    """A CSS and SVG font family for a font file name."""
    name = str(font or "").strip()
    key = name.lower().replace("\\", "/").rsplit("/", 1)[-1]
    if key in FONT_FAMILIES:
        return FONT_FAMILIES[key]
    if not key.endswith((".ttf", ".otf")):
        return name or "Segoe UI"
    return key.rsplit(".", 1)[0].replace("_", " ").title()


def _xml(text):
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def plan_texts(plan):
    """The text elements of a plan, in drawing order."""
    return [item for item in plan["elements"] if item["kind"] == "text"]


# ---------------------------------------------------------------------------
# Mockup studio
# ---------------------------------------------------------------------------

MOCKUPS = ["Laptop", "Phone", "Browser window", "Poster on a wall",
           "Business card", "App screen"]


def build_mockup(kind, picture, width=1600, height=1200,
                 bg=(24, 24, 27), shadow=True, label="",
                 accent=(37, 99, 235)):
    """Place a picture in a device or print frame."""
    scale = 2
    w, h = int(width) * scale, int(height) * scale
    canvas = Image.new("RGBA", (w, h), rgb(bg) + (255,))
    draw = ImageDraw.Draw(canvas)
    art = picture.convert("RGBA")
    centre_x, centre_y = w // 2, h // 2

    def soft_shadow(box, radius=28, spread=18, alpha=90):
        if not shadow:
            return
        layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        ImageDraw.Draw(layer).rounded_rectangle(
            (box[0] - spread, box[1] - spread + radius,
             box[2] + spread, box[3] + spread + radius),
            radius=radius, fill=(0, 0, 0, alpha))
        canvas.alpha_composite(layer.filter(ImageFilter.GaussianBlur(radius)))

    if kind == "Laptop":
        body_w, body_h = int(w * 0.62), int(h * 0.40)
        left, top = centre_x - body_w // 2, centre_y - body_h // 2 - int(h * 0.02)
        screen = (left, top, left + body_w, top + body_h)
        soft_shadow(screen, 24, 24, 110)
        draw.rounded_rectangle(screen, radius=18, fill=(38, 38, 42, 255),
                               outline=(70, 70, 78, 255), width=3 * scale)
        inner = (left + 14 * scale, top + 14 * scale,
                 left + body_w - 14 * scale, top + body_h - 14 * scale)
        canvas.alpha_composite(cover(art, inner[2] - inner[0],
                                     inner[3] - inner[1]), (inner[0], inner[1]))
        draw.rounded_rectangle(inner, radius=6, outline=(12, 12, 14, 255),
                               width=2 * scale)
        base_y = screen[3] + 6 * scale
        draw.polygon([(left - 34 * scale, base_y),
                      (left + body_w + 34 * scale, base_y),
                      (left + body_w + 68 * scale, base_y + 22 * scale),
                      (left - 68 * scale, base_y + 22 * scale)],
                     fill=(52, 52, 58, 255))
        draw.rounded_rectangle((centre_x - 46 * scale, base_y + 2 * scale,
                                centre_x + 46 * scale, base_y + 8 * scale),
                               radius=4, fill=(28, 28, 32, 255))
    elif kind == "Phone":
        body_w, body_h = int(h * 0.34), int(h * 0.72)
        left, top = centre_x - body_w // 2, centre_y - body_h // 2
        body = (left, top, left + body_w, top + body_h)
        soft_shadow(body, int(body_w * 0.14), 22, 120)
        draw.rounded_rectangle(body, radius=int(body_w * 0.13),
                               fill=(22, 22, 24, 255),
                               outline=(72, 72, 80, 255), width=3 * scale)
        inset = int(body_w * 0.055)
        inner = (left + inset, top + inset, left + body_w - inset,
                 top + body_h - inset)
        canvas.alpha_composite(cover(art, inner[2] - inner[0],
                                     inner[3] - inner[1]), (inner[0], inner[1]))
        draw.rounded_rectangle(inner, radius=int(body_w * 0.09),
                               outline=(8, 8, 10, 255), width=2 * scale)
        notch_w = int(body_w * 0.30)
        draw.rounded_rectangle((centre_x - notch_w // 2, top + inset,
                                centre_x + notch_w // 2,
                                top + inset + int(body_w * 0.045)),
                               radius=int(body_w * 0.025), fill=(8, 8, 10, 255))
    elif kind == "Browser window":
        win_w, win_h = int(w * 0.74), int(h * 0.66)
        left, top = centre_x - win_w // 2, centre_y - win_h // 2
        win = (left, top, left + win_w, top + win_h)
        soft_shadow(win, 18, 22, 110)
        draw.rounded_rectangle(win, radius=14 * scale, fill=(32, 32, 36, 255),
                               outline=(64, 64, 72, 255), width=2 * scale)
        bar = int(win_h * 0.11)
        draw.rounded_rectangle((left, top, left + win_w, top + bar),
                               radius=14 * scale, fill=(45, 45, 52, 255))
        draw.rectangle((left, top + bar - 14 * scale, left + win_w,
                        top + bar), fill=(45, 45, 52, 255))
        for index, colour in enumerate(((255, 95, 86), (255, 189, 46),
                                        (39, 201, 63))):
            cx = left + (26 + index * 26) * scale
            cy = top + bar // 2
            draw.ellipse((cx - 6 * scale, cy - 6 * scale, cx + 6 * scale,
                          cy + 6 * scale), fill=colour + (255,))
        url_w = int(win_w * 0.48)
        draw.rounded_rectangle((centre_x - url_w // 2, top + int(bar * 0.22),
                                centre_x + url_w // 2, top + int(bar * 0.78)),
                               radius=int(bar * 0.28), fill=(24, 24, 28, 255))
        content = (left + 3 * scale, top + bar + 2 * scale,
                   left + win_w - 3 * scale, top + win_h - 3 * scale)
        canvas.alpha_composite(cover(art, content[2] - content[0],
                                     content[3] - content[1]),
                               (content[0], content[1]))
    elif kind == "Poster on a wall":
        wall = (28, 30, 34, 255)
        draw.rectangle((0, 0, w, h), fill=wall)
        for y in range(0, h, 6 * scale):
            draw.line((0, y, w, y), fill=(34, 36, 41, 255), width=1)
        poster_w = int(w * 0.40)
        poster_h = int(poster_w * 1.414)
        left = centre_x - poster_w // 2
        top = centre_y - poster_h // 2
        soft_shadow((left, top, left + poster_w, top + poster_h), 4, 26, 130)
        draw.rectangle((left, top, left + poster_w, top + poster_h),
                       fill=(250, 250, 248, 255))
        border = int(poster_w * 0.055)
        inner = (left + border, top + border, left + poster_w - border,
                 top + poster_h - border)
        canvas.alpha_composite(cover(art, inner[2] - inner[0],
                                     inner[3] - inner[1]), (inner[0], inner[1]))
    elif kind == "App screen":
        body_w, body_h = int(h * 0.36), int(h * 0.78)
        left, top = centre_x - body_w // 2, centre_y - body_h // 2
        body = (left, top, left + body_w, top + body_h)
        soft_shadow(body, int(body_w * 0.12), 24, 130)
        draw.rounded_rectangle(body, radius=int(body_w * 0.12),
                               fill=(20, 20, 24, 255),
                               outline=(76, 76, 86, 255), width=3 * scale)
        inset = int(body_w * 0.05)
        screen = (left + inset, top + inset, left + body_w - inset,
                  top + body_h - inset)
        draw.rounded_rectangle(screen, radius=int(body_w * 0.085),
                               fill=(248, 248, 246, 255))
        inner_w = screen[2] - screen[0]
        inner_h = screen[3] - screen[1]
        bar = int(inner_h * 0.085)
        draw.rectangle((screen[0], screen[1], screen[2],
                        screen[1] + bar), fill=(24, 24, 28, 255))
        font = load_font("segoeui.ttf", max(8, int(bar * 0.42)))
        draw.text((screen[0] + 12 * scale, screen[1] + int(bar * 0.30)),
                  label or "Your App", font=font, fill=(245, 245, 245, 255))
        hero_top = screen[1] + bar + int(inner_h * 0.03)
        hero_h = int(inner_h * 0.46)
        hero = (screen[0] + int(inner_w * 0.05), hero_top,
                screen[2] - int(inner_w * 0.05), hero_top + hero_h)
        canvas.alpha_composite(cover(art, hero[2] - hero[0],
                                     hero[3] - hero[1]),
                               (hero[0], hero[1]))
        draw.rounded_rectangle(hero, radius=10 * scale,
                               outline=(210, 210, 206, 255), width=2)
        button_y = hero[3] + int(inner_h * 0.06)
        button_h = int(inner_h * 0.065)
        accent = rgb(accent)
        for index, word in enumerate(("Get started", "Learn more")):
            y = button_y + index * int(button_h * 1.5)
            rect = (hero[0], y, hero[2], y + button_h)
            fill = accent + (255,) if index == 0 else (236, 236, 232, 255)
            ink = (255, 255, 255, 255) if index == 0 else (30, 30, 34, 255)
            draw.rounded_rectangle(rect, radius=button_h // 2, fill=fill)
            small = load_font("segoeui.ttf", max(8, int(button_h * 0.38)))
            draw.text((rect[0] + 16 * scale,
                       y + int(button_h * 0.31)), word, font=small, fill=ink)
        nav_y = screen[3] - int(inner_h * 0.07)
        for index in range(4):
            cx = screen[0] + int(inner_w * (0.20 + index * 0.20))
            colour = accent if index == 0 else (188, 188, 184)
            draw.ellipse((cx - 5 * scale, nav_y - 5 * scale,
                          cx + 5 * scale, nav_y + 5 * scale),
                         fill=colour + (255,))
    else:  # Business card
        card_w = int(w * 0.56)
        card_h = int(card_w * 0.56)
        left, top = centre_x - card_w // 2, centre_y - card_h // 2
        soft_shadow((left, top, left + card_w, top + card_h), 12, 20, 120)
        draw.rounded_rectangle((left, top, left + card_w, top + card_h),
                               radius=12 * scale, fill=(250, 250, 248, 255))
        band = int(card_w * 0.38)
        canvas.alpha_composite(
            cover(art, band, card_h - 24 * scale),
            (left + 12 * scale, top + 12 * scale))
        font = load_font("segoeui.ttf", 26 * scale)
        draw.text((left + band + 34 * scale, top + card_h * 0.30),
                  label or "Your Name", font=font, fill=(24, 24, 28, 255))
        small = load_font("segoeui.ttf", 15 * scale)
        draw.text((left + band + 34 * scale, top + card_h * 0.30 + 44 * scale),
                  "Design studio", font=small, fill=(110, 110, 118, 255))
    canvas = canvas.resize((int(width), int(height)), Image.LANCZOS)
    return to_rgba_float(canvas)


def build_mockup_html(spec, picture, brand=None):
    """An HTML page that matches an app-screen mockup."""
    brand = brand or {}
    accent = hex_colour(brand.get("accent") or (37, 99, 235))
    name = _xml(spec.get("label") or "Your App")
    buf = io.BytesIO()
    cover(picture, 1200, 800).save(buf, "PNG")
    data = base64.b64encode(buf.getvalue()).decode("ascii")
    return """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>%s</title>
<style>
  :root { --accent: %s; }
  * { box-sizing: border-box; }
  body { margin: 0; font-family: 'Segoe UI', system-ui, sans-serif;
         background: #f4f4f2; color: #18181b; }
  .phone { max-width: 420px; margin: 40px auto; background: #fff;
           border-radius: 34px; box-shadow: 0 24px 60px rgba(0,0,0,.22);
           overflow: hidden; border: 10px solid #17171b; }
  .bar { background: #18181c; color: #fff; padding: 16px 22px;
         font-weight: 700; letter-spacing: .2px; }
  .hero { width: 100%%; display: block; aspect-ratio: 3 / 2;
          object-fit: cover; }
  main { padding: 22px; }
  h1 { font-size: 26px; margin: 4px 0 8px; }
  p { color: #52525b; line-height: 1.5; margin: 0 0 20px; }
  .button { display: block; text-align: center; padding: 14px 18px;
            border-radius: 999px; text-decoration: none; font-weight: 600;
            margin-bottom: 12px; }
  .primary { background: var(--accent); color: #fff; }
  .secondary { background: #ececea; color: #18181b; }
  nav { display: flex; justify-content: space-around; padding: 14px 0 20px;
        border-top: 1px solid #ececea; }
  nav span { width: 10px; height: 10px; border-radius: 50%%;
             background: #bdbdb8; }
  nav span:first-child { background: var(--accent); }
</style>
</head>
<body>
  <div class="phone">
    <div class="bar">%s</div>
    <img class="hero" src="data:image/png;base64,%s" alt="App picture">
    <main>
      <h1>Make something today</h1>
      <p>This page matches the app-screen mockup. Change the words and the
         colours, then use it as the first screen of a real app.</p>
      <a class="button primary" href="#">Get started</a>
      <a class="button secondary" href="#">Learn more</a>
    </main>
    <nav><span></span><span></span><span></span><span></span></nav>
  </div>
</body>
</html>
""" % (name, accent, name, data)


# ---------------------------------------------------------------------------
# Comic and storyboard pages
# ---------------------------------------------------------------------------

COMIC_PAGES = [
    ("A4 portrait", 1240, 1754),
    ("US Letter", 1275, 1650),
    ("Square", 1400, 1400),
    ("Storyboard 16:9", 1920, 1080),
    ("Strip 1 x 4", 800, 2400),
]

COMIC_GRIDS = [(1, 4), (2, 2), (2, 3), (3, 2), (3, 3), (2, 4), (4, 2)]


def build_comic(width, height, rows, cols, gutter=26, border=8,
                bg=(250, 250, 248), panel=(255, 255, 255),
                caption="", bubble="", ink=(16, 16, 18)):
    """A page of empty panels with an optional caption and speech bubble."""
    width, height = int(width), int(height)
    rows = max(1, int(rows))
    cols = max(1, int(cols))
    canvas = Image.new("RGBA", (width, height), rgb(bg) + (255,))
    draw = ImageDraw.Draw(canvas)
    outer = max(18, int(min(width, height) * 0.035))
    usable_w = width - outer * 2 - gutter * (cols - 1)
    usable_h = height - outer * 2 - gutter * (rows - 1)
    panel_w = usable_w / float(cols)
    panel_h = usable_h / float(rows)
    panels = []
    for row in range(rows):
        for col in range(cols):
            x1 = int(outer + col * (panel_w + gutter))
            y1 = int(outer + row * (panel_h + gutter))
            x2 = int(x1 + panel_w)
            y2 = int(y1 + panel_h)
            panels.append((x1, y1, x2, y2))
            draw.rectangle((x1, y1, x2, y2), fill=rgb(panel) + (255,),
                           outline=rgb(ink) + (255,), width=max(1, int(border)))
    if caption:
        font = load_font("segoeui.ttf", max(14, int(height * 0.020)))
        box = panels[0]
        pad = int(height * 0.012)
        text = " ".join(str(caption).split())
        lines = wrap_lines(draw, text, font, box[2] - box[0] - pad * 4)
        lines = lines[:2]
        box_h = int((len(lines) * font.size * 1.3) + pad * 2)
        rect = (box[0] + pad, box[3] - box_h - pad,
                box[0] + pad + int((box[2] - box[0]) * 0.72), box[3] - pad)
        draw.rectangle(rect, fill=(255, 241, 170, 245),
                       outline=(20, 20, 22, 255), width=max(1, border // 2))
        for index, line in enumerate(lines):
            draw.text((rect[0] + pad, rect[1] + pad + index * font.size * 1.3),
                      line, font=font, fill=(20, 20, 22, 255))
    if bubble:
        box = panels[min(1, len(panels) - 1)]
        draw_speech_bubble(canvas, bubble, box, ink=ink)
    return to_rgba_float(canvas), panels


def draw_speech_bubble(canvas, text, panel, ink=(16, 16, 18)):
    """Draw a white speech bubble with a tail in the top right of a panel."""
    draw = ImageDraw.Draw(canvas)
    x1, y1, x2, y2 = panel
    width = int((x2 - x1) * 0.46)
    height = int((y2 - y1) * 0.24)
    left = x2 - width - int((x2 - x1) * 0.06)
    top = y1 + int((y2 - y1) * 0.07)
    box = (left, top, left + width, top + height)
    draw.rounded_rectangle(box, radius=int(height * 0.45),
                           fill=(255, 255, 255, 255),
                           outline=rgb(ink) + (255,), width=3)
    tail = [(left + int(width * 0.22), box[3] - 2),
            (left + int(width * 0.16), box[3] + int(height * 0.42)),
            (left + int(width * 0.40), box[3] - 2)]
    draw.polygon(tail, fill=(255, 255, 255, 255), outline=rgb(ink) + (255,))
    font = load_font("segoeui.ttf", max(12, int(height * 0.20)))
    lines = wrap_lines(draw, text, font, width - 24)[:2]
    total = len(lines) * font.size * 1.25
    y = top + (height - total) / 2
    for line in lines:
        draw.text((left + 12, y), line, font=font, fill=rgb(ink) + (255,))
        y += font.size * 1.25


# ---------------------------------------------------------------------------
# Pixel art and sprite sheets
# ---------------------------------------------------------------------------

PALETTES = {
    "PICO-8": [(0, 0, 0), (29, 43, 83), (126, 37, 83), (0, 135, 81),
               (171, 82, 54), (95, 87, 79), (194, 195, 199), (255, 241, 232),
               (255, 0, 77), (255, 163, 0), (255, 236, 39), (0, 228, 54),
               (41, 173, 255), (131, 118, 156), (255, 119, 168), (255, 204, 170)],
    "Game Boy": [(15, 56, 15), (48, 98, 48), (139, 172, 15), (155, 188, 15)],
    "Game Boy Pocket": [(0, 0, 0), (85, 85, 85), (170, 170, 170),
                        (255, 255, 255)],
    "NES": [(0, 0, 0), (252, 252, 252), (188, 188, 188), (124, 124, 124),
            (124, 0, 0), (220, 0, 0), (0, 124, 0), (0, 220, 0),
            (0, 0, 124), (0, 0, 220), (124, 124, 0), (220, 220, 0),
            (124, 0, 124), (220, 0, 220), (0, 124, 124), (0, 220, 220)],
    "1-bit": [(24, 24, 28), (245, 245, 245)],
    "CGA": [(0, 0, 0), (85, 255, 255), (255, 85, 255), (255, 255, 255)],
}


def pixelate(rgba, width, height, colours=None, dither=False):
    """Make a picture out of big square pixels, with an optional palette."""
    source = to_pil(rgba)
    small = source.resize((max(1, int(width)), max(1, int(height))),
                          Image.BOX)
    if colours:
        rgb_img = small.convert("RGB")
        method = (Image.Quantize.FASTOCTREE if dither
                  else Image.Quantize.MEDIANCUT)
        try:
            quant = rgb_img.quantize(
                colors=max(2, min(256, int(colours))), method=method,
                dither=(Image.Dither.FLOYDSTEINBERG if dither
                        else Image.Dither.NONE))
        except Exception:
            quant = rgb_img.quantize(colors=max(2, min(256, int(colours))))
        small = quant.convert("RGBA")
    return to_rgba_float(small)


def quantize_to_palette(rgba, palette):
    """Snap every pixel to the nearest colour of a fixed palette."""
    image = np.asarray(to_pil(rgba), dtype=np.int16)[:, :, :3]
    palette = np.array([rgb(c) for c in palette], np.int16)
    flat = image.reshape(-1, 3)
    best = np.zeros(len(flat), np.int16)
    distance = np.full(len(flat), 1 << 30, np.int64)
    for index, colour in enumerate(palette):
        delta = flat - colour
        value = (delta * delta).sum(axis=1)
        take = value < distance
        best[take] = index
        distance[take] = value[take]
    out = palette[best].reshape(image.shape).astype(np.uint8)
    alpha = np.asarray(to_pil(rgba))[:, :, 3:4]
    return np.concatenate([out, alpha], axis=2).astype(np.uint8)


def make_sprite_sheet(frames, cell_w, cell_h, columns=4,
                      bg=(0, 0, 0, 0), labels=True):
    """Lay frames out in a grid. Returns (rgba, columns_used, rows_used)."""
    frames = [f for f in frames if f is not None]
    if not frames:
        frames = [blank_rgba(cell_w, cell_h, (0, 0, 0, 0))]
    columns = max(1, int(columns))
    rows = int(math.ceil(len(frames) / float(columns)))
    sheet = Image.new("RGBA", (cell_w * columns, cell_h * rows),
                      tuple(bg[:4]) if bg else (0, 0, 0, 0))
    font = load_font("consola.ttf", max(10, int(cell_h * 0.10)))
    for index, frame in enumerate(frames):
        cell = contain(to_pil(frame), cell_w, cell_h)
        x = (index % columns) * cell_w
        y = (index // columns) * cell_h
        sheet.alpha_composite(cell, (x, y))
        if labels:
            draw = ImageDraw.Draw(sheet)
            draw.rectangle((x, y, x + cell_w - 1, y + cell_h - 1),
                           outline=(255, 255, 255, 36), width=1)
            draw.text((x + 4, y + 2), str(index), font=font,
                      fill=(255, 255, 255, 130))
    return to_rgba_float(sheet), columns, rows


# ---------------------------------------------------------------------------
# Pattern maker: pictures to stitch charts
# ---------------------------------------------------------------------------

DMC = [
    ("B5200", "Snow White", (255, 255, 255)),
    ("3865", "Winter White", (249, 247, 241)),
    ("3866", "Mocha Beige Light", (250, 246, 240)),
    ("415", "Pearl Grey", (211, 211, 214)),
    ("317", "Pewter Grey", (108, 108, 108)),
    ("413", "Pewter Grey Dark", (86, 86, 86)),
    ("3799", "Pewter Grey Very Dark", (66, 66, 66)),
    ("310", "Black", (0, 0, 0)),
    ("3371", "Black Brown", (30, 25, 25)),
    ("838", "Beige Brown Dark", (81, 57, 41)),
    ("839", "Beige Brown Darker", (103, 79, 58)),
    ("840", "Beige Brown Medium", (156, 124, 96)),
    ("841", "Beige Brown Light", (181, 150, 123)),
    ("842", "Beige Brown Very Light", (209, 182, 156)),
    ("666", "Bright Red", (227, 29, 66)),
    ("321", "Red", (187, 67, 79)),
    ("815", "Garnet Medium", (143, 29, 61)),
    ("963", "Baby Pink Ultra Light", (255, 190, 203)),
    ("819", "Baby Pink Light", (255, 238, 235)),
    ("741", "Tangerine Medium", (255, 139, 50)),
    ("742", "Tangerine Light", (255, 163, 91)),
    ("743", "Yellow Medium", (254, 211, 120)),
    ("726", "Topaz Light", (253, 215, 130)),
    ("745", "Yellow Pale Light", (255, 233, 173)),
    ("3820", "Straw Dark", (247, 187, 76)),
    ("3821", "Straw", (243, 206, 85)),
    ("3819", "Moss Green Light", (224, 228, 110)),
    ("471", "Avocado Green Very Light", (174, 191, 121)),
    ("469", "Avocado Green", (110, 127, 74)),
    ("935", "Avocado Green Dark", (68, 74, 54)),
    ("986", "Forest Green Very Dark", (64, 110, 63)),
    ("987", "Forest Green Dark", (56, 121, 56)),
    ("702", "Kelly Green", (71, 167, 47)),
    ("700", "Bright Green", (7, 115, 44)),
    ("904", "Parrot Green Very Dark", (46, 139, 50)),
    ("909", "Emerald Green Very Dark", (26, 115, 58)),
    ("3846", "Turquoise Bright Light", (6, 190, 183)),
    ("3844", "Turquoise Bright Dark", (18, 174, 168)),
    ("807", "Peacock Blue", (85, 157, 164)),
    ("3766", "Peacock Blue Light", (91, 164, 190)),
    ("996", "Electric Blue Medium", (0, 168, 222)),
    ("3843", "Electric Blue", (20, 167, 207)),
    ("798", "Delft Blue Dark", (70, 108, 168)),
    ("797", "Royal Blue", (19, 71, 125)),
    ("796", "Royal Blue Dark", (17, 65, 109)),
    ("550", "Violet Very Dark", (79, 0, 63)),
    ("552", "Violet", (128, 0, 82)),
    ("553", "Violet", (163, 52, 112)),
    ("3609", "Plum Ultra Light", (207, 105, 192)),
    ("554", "Lavender Light", (219, 158, 212)),
    ("210", "Lavender Medium", (217, 160, 199)),
    ("3837", "Lavender Dark", (108, 59, 157)),
    ("3840", "Lavender Blue Light", (184, 197, 236)),
    ("3756", "Baby Blue Ultra Very Light", (238, 252, 252)),
]

SYMBOLS = ("ABCDEFGHJKLMNPQRSTUVWXYZabcdefghjkmnpqrstuvwxyz"
           "0123456789@#$%&*+=?<>")


def nearest_dmc(colour):
    best = None
    distance = 1 << 30
    red, green, blue = rgb(colour)
    for code, name, value in DMC:
        dr, dg, db = red - value[0], green - value[1], blue - value[2]
        # The eye is more sensitive to green, so weight the channels.
        score = dr * dr * 2 + dg * dg * 4 + db * db * 3
        if score < distance:
            distance = score
            best = (code, name, value)
    return best or DMC[-1]


def photo_to_chart(rgba, stitches_w=60, colours=16, dmc=True):
    """Reduce a picture to a stitch grid. Returns (grid, palette, counts)."""
    stitches_w = max(8, min(300, int(stitches_w)))
    source = to_pil(rgba).convert("RGB")
    stitches_h = max(4, int(round(stitches_w * source.height /
                                 max(1, source.width))))
    small = source.resize((stitches_w, stitches_h), Image.LANCZOS)
    quant = small.quantize(
        colors=max(2, min(60, int(colours))),
        method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    grid = np.asarray(quant, dtype=np.int16)
    raw = quant.getpalette() or []
    used = sorted(set(int(v) for v in grid.reshape(-1)))
    palette = []
    remap = {}
    for index in used:
        colour = tuple(raw[index * 3:index * 3 + 3])
        if dmc:
            code, name, value = nearest_dmc(colour)
        else:
            code, name, value = "", "", rgb(colour)
        key = (code, name, value)
        if key not in remap:
            remap[key] = len(palette)
            palette.append({"code": code, "name": name, "rgb": value,
                            "count": 0})
        grid[grid == index] = remap[key]
    for item_index in range(len(palette)):
        palette[item_index]["count"] = int((grid == item_index).sum())
    letter = "ABCDEFGHJKLMNPQRSTUVWXYZ0123456789!?@#$%&*+=<>"
    for number, item in enumerate(palette):
        item["symbol"] = letter[number % len(letter)]
    return grid, palette


def render_chart(grid, palette, cell=14, title="Stitch chart",
                 symbols=True, grid_lines=True):
    """Draw a chart with a symbol in each stitch and a legend."""
    grid = np.asarray(grid, np.int16)
    height, width = grid.shape
    cell = max(6, int(cell))
    legend_w = max(220, int(cell * 16))
    top = 62
    chart_w = width * cell
    legend_row = max(20, int(cell * 1.45))
    legend_h = len(palette) * legend_row + 30
    out_w = chart_w + legend_w + 40
    out_h = max(top + height * cell + 36, top + legend_h + 20)
    canvas = Image.new("RGBA", (out_w, out_h), (250, 250, 248, 255))
    draw = ImageDraw.Draw(canvas)
    font = load_font("segoeui.ttf", 20)
    small = load_font("segoeui.ttf", max(10, int(cell * 0.78)))
    draw.text((20, 16), title, font=font, fill=(24, 24, 28, 255))
    big_grid = np.repeat(np.repeat(grid, cell, axis=0), cell, axis=1)
    colour = np.zeros((height * cell, width * cell, 3), np.uint8)
    for index, item in enumerate(palette):
        colour[big_grid == index] = item["rgb"]
    chart = Image.fromarray(colour, "RGB").convert("RGBA")
    if grid_lines:
        lines = ImageDraw.Draw(chart)
        step = cell * 5
        for x in range(0, chart.width, step):
            lines.line((x, 0, x, chart.height), fill=(0, 0, 0, 28), width=1)
        for y in range(0, chart.height, step):
            lines.line((0, y, chart.width, y), fill=(0, 0, 0, 28), width=1)
        for x in range(0, chart.width, cell * 10):
            lines.line((x, 0, x, chart.height), fill=(0, 0, 0, 80), width=2)
        for y in range(0, chart.height, cell * 10):
            lines.line((0, y, chart.width, y), fill=(0, 0, 0, 80), width=2)
    canvas.alpha_composite(chart, (20, top))
    if symbols and cell >= 9:
        for row in range(height):
            for col in range(width):
                item = palette[int(grid[row, col]) % max(1, len(palette))]
                ink = (255, 255, 255, 210) if sum(item["rgb"]) < 320 \
                    else (0, 0, 0, 210)
                draw.text((20 + col * cell + 2, top + row * cell + 1),
                          item["symbol"], font=small, fill=ink)
    lx = 20 + chart_w + 20
    draw.text((lx, top), "Colours: %d   Stitches: %d" %
              (len(palette), int((grid >= 0).sum())), font=small,
              fill=(60, 60, 66, 255))
    for index, item in enumerate(palette):
        y = top + 24 + index * legend_row
        draw.rectangle((lx, y, lx + legend_row - 6, y + legend_row - 8),
                       fill=tuple(item["rgb"]) + (255,),
                       outline=(30, 30, 34, 255))
        draw.text((lx + legend_row + 2, y + 1),
                  "%s %s  %d" % (item["symbol"], item["code"] or item["name"],
                                 item["count"]),
                  font=small, fill=(30, 30, 34, 255))
    draw.text((20, out_h - 26), "Made by OmniPixel Studio. One square is one stitch.",
              font=small, fill=(110, 110, 118, 255))
    return to_rgba_float(canvas), (width, height)


def chart_text(grid, palette, title="Stitch chart"):
    """A plain text legend that a spreadsheet or a shop can read."""
    height, width = np.asarray(grid).shape
    lines = [title, "%d stitches wide, %d stitches high" % (width, height),
             "Colours: %d" % len(palette), ""]
    for item in palette:
        code = item.get("code") or "-"
        lines.append("%s  %s %s  %s  %d stitches" %
                     (item.get("symbol", "?"), code,
                      item.get("name", ""),
                      "#%02x%02x%02x" % tuple(item["rgb"]),
                      item.get("count", 0)))
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Procedural patterns
# ---------------------------------------------------------------------------

PROCEDURAL_TYPES = ["Truchet tiles", "Waves", "Rings", "Diagonal stripes",
                    "Checker", "Dots", "Maze", "Clouds", "Concentric arcs",
                    "Scales"]


def procedural(kind, width=1600, height=1000, colours=None, scale=8,
               seed=1, invert=False):
    """Make a tiling or pattern picture. The same seed makes the same art."""
    width, height = max(16, int(width)), max(16, int(height))
    palette = [rgb(c) for c in (colours or [(24, 24, 28), (250, 204, 21),
                                            (245, 245, 245)])]
    if len(palette) == 1:
        palette.append(_mix(palette[0], (255, 255, 255), 0.5))
    if len(palette) == 2:
        palette.append(_mix(palette[0], palette[1], 0.5))
    rng = np.random.default_rng(int(seed) & 0x7FFFFFFF)
    canvas = Image.new("RGB", (width, height), palette[0])
    draw = ImageDraw.Draw(canvas)
    step = max(6, int(scale) * 2)
    if kind == "Truchet tiles":
        draw.rectangle((0, 0, width, height), fill=palette[0])
        for y in range(0, height + step, step):
            for x in range(0, width + step, step):
                corner = int(rng.integers(0, 4))
                direction = rng.integers(0, 2)
                box_xy = [(x, y), (x + step, y), (x, y + step),
                          (x + step, y + step)][corner]
                if direction:
                    draw.pieslice((box_xy[0] - step, box_xy[1] - step,
                                   box_xy[0] + step, box_xy[1] + step),
                                  0, 360, fill=palette[1])
                else:
                    draw.pieslice((box_xy[0] - step, box_xy[1] - step,
                                   box_xy[0] + step, box_xy[1] + step),
                                  0, 360, fill=palette[2])
    elif kind in ("Waves", "Concentric arcs"):
        draw.rectangle((0, 0, width, height), fill=palette[0])
        for band in range(max(1, int(scale))):
            colour = palette[band % len(palette)]
            offset = band * 8
            points = []
            for x in range(-10, width + 10, 4):
                if kind == "Waves":
                    y = height / 2 + math.sin(
                        (x + offset * 3) / max(6.0, scale * 2.4)) * (
                        height * 0.32) + (band - scale / 2) * scale * 1.6
                else:
                    y = height / 2 + math.sin(
                        (x + offset * 2) / max(4.0, scale * 1.2)) * (
                        height * 0.42) + (band - scale / 2) * scale * 2.0
                points.append((x, y))
            if len(points) > 1:
                draw.line(points, fill=colour, width=max(2, int(scale)))
    elif kind == "Rings":
        cx, cy = width / 2, height / 2
        longest = int(math.hypot(width, height) / 2) + step
        for radius in range(longest, 0, -max(4, step)):
            colour = palette[(radius // max(4, step)) % len(palette)]
            draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius),
                         fill=colour)
    elif kind == "Diagonal stripes":
        draw.rectangle((0, 0, width, height), fill=palette[0])
        band = max(6, int(scale) * 3)
        for offset in range(-height, width + height, band * 2):
            draw.line((offset, 0, offset + height, height),
                      fill=palette[1], width=band)
            draw.line((offset + band, 0, offset + band + height, height),
                      fill=palette[2], width=max(1, band // 3))
    elif kind == "Checker":
        cell = max(4, int(scale) * 3)
        for row in range(0, height // cell + 2):
            for col in range(0, width // cell + 2):
                colour = palette[(row + col) % 2]
                draw.rectangle((col * cell, row * cell, (col + 1) * cell,
                                (row + 1) * cell), fill=colour)
    elif kind == "Dots":
        draw.rectangle((0, 0, width, height), fill=palette[0])
        cell = max(8, int(scale) * 4)
        radius = int(cell * 0.33)
        for row in range(-1, height // cell + 2):
            for col in range(-1, width // cell + 2):
                cx = col * cell + (cell // 2 if row % 2 else 0)
                cy = row * cell
                colour = palette[(row * 3 + col) % len(palette)]
                draw.ellipse((cx - radius, cy - radius, cx + radius,
                              cy + radius), fill=colour)
    elif kind == "Maze":
        cell = max(8, int(scale) * 2)
        cols = max(2, width // cell)
        rows = max(2, height // cell)
        draw.rectangle((0, 0, width, height), fill=palette[0])
        # Depth-first maze on a grid, then draw the open cells as floors.
        visited = np.zeros((rows, cols), bool)
        stack = [(0, 0)]
        visited[0, 0] = True
        openings = {}

        def key(a, b):
            return (min(a, b), max(a, b))

        while stack:
            row, col = stack[-1]
            neighbours = []
            for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                nr, nc = row + dr, col + dc
                if 0 <= nr < rows and 0 <= nc < cols and not visited[nr, nc]:
                    neighbours.append((nr, nc))
            if not neighbours:
                stack.pop()
                continue
            nr, nc = neighbours[int(rng.integers(0, len(neighbours)))]
            openings[key((row, col), (nr, nc))] = True
            visited[nr, nc] = True
            stack.append((nr, nc))
        for row in range(rows):
            for col in range(cols):
                x, y = col * cell, row * cell
                draw.rectangle((x, y, x + cell, y + cell), fill=palette[1])
                if col + 1 < cols and not openings.get(
                        key((row, col), (row, col + 1))):
                    draw.line((x + cell, y, x + cell, y + cell),
                              fill=palette[0], width=max(2, cell // 10))
                if row + 1 < rows and not openings.get(
                        key((row, col), (row + 1, col))):
                    draw.line((x, y + cell, x + cell, y + cell),
                              fill=palette[0], width=max(2, cell // 10))
    elif kind == "Clouds":
        grid = rng.random((max(2, height // max(8, step)),
                           max(2, width // max(8, step)))).astype(np.float32)
        noise = np.array(Image.fromarray(
            (grid * 255).astype(np.uint8), "L").resize((width, height),
                                                       Image.BICUBIC),
            np.float32) / 255.0
        noise = (noise - noise.min()) / max(1e-6, np.ptp(noise))
        bands = np.zeros((height, width), np.int16)
        bands[noise > 0.44] = 1
        bands[noise > 0.66] = 2
        array = np.zeros((height, width, 3), np.uint8)
        for index, colour in enumerate(palette[:3]):
            array[bands == index] = colour
        canvas = Image.fromarray(array, "RGB")
    else:  # Scales
        draw.rectangle((0, 0, width, height), fill=palette[0])
        cell = max(10, int(scale) * 4)
        for row in range(-1, height // cell + 2):
            for col in range(-1, width // cell + 2):
                x = col * cell + (cell // 2 if row % 2 else 0)
                y = row * int(cell * 0.6)
                colour = palette[(row + col) % len(palette)]
                draw.arc((x, y, x + cell, y + int(cell * 1.2)),
                         0, 180, fill=colour, width=max(2, cell // 10))
    if invert:
        array = 255 - np.asarray(canvas.convert("RGB"))
        canvas = Image.fromarray(array.astype(np.uint8), "RGB")
    out = np.concatenate(
        [np.asarray(canvas.convert("RGB"), dtype=np.float32) / 255.0,
         np.ones((height, width, 1), np.float32)], axis=2)
    return out


# ---------------------------------------------------------------------------
# Windows
# ---------------------------------------------------------------------------

from PyQt6.QtCore import Qt  # noqa: E402  (kept with the windows below)
from PyQt6.QtGui import QColor  # noqa: E402
from PyQt6.QtWidgets import (  # noqa: E402
    QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox,
    QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit,
    QPushButton, QSpinBox, QVBoxLayout,
)


def _image_sizes():
    return [("1600 x 1000", 1600, 1000), ("1920 x 1080", 1920, 1080),
            ("1080 x 1080", 1080, 1080), ("1080 x 1920", 1080, 1920),
            ("2560 x 1440", 2560, 1440), ("800 x 1200", 800, 1200)]


class ColourButton(QPushButton):
    """A button that shows a colour and opens the colour picker."""

    def __init__(self, colour, parent=None):
        super().__init__(parent)
        self.colour = rgb(colour)
        self.setFixedHeight(26)
        self.setMinimumWidth(70)
        self.clicked.connect(self._pick)
        self._paint()

    def _paint(self):
        tone = "#111" if sum(self.colour) > 380 else "#eee"
        self.setText(hex_colour(self.colour))
        self.setStyleSheet(
            "QPushButton { background-color: %s; color: %s; "
            "border: 1px solid #52525b; border-radius: 4px; }" %
            (hex_colour(self.colour), tone))

    def _pick(self):
        picked = QColorDialog.getColor(QColor(*self.colour), self,
                                       "Pick a colour")
        if picked.isValid():
            self.colour = (picked.red(), picked.green(), picked.blue())
            self._paint()

    def set_colour(self, colour):
        self.colour = rgb(colour)
        self._paint()

    def value(self):
        return tuple(self.colour)


class _ToolWindow(QDialog):
    """Shared frame: a short note, a form and an OK / Cancel row."""

    def __init__(self, title, note, parent=None, ok_text="Create"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(520)
        self.root = QVBoxLayout(self)
        label = QLabel(note)
        label.setWordWrap(True)
        label.setStyleSheet("color: #a1a1aa;")
        self.root.addWidget(label)
        self.form = QFormLayout()
        self.root.addLayout(self.form)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText(ok_text)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.root.addWidget(self.buttons)

    def add(self, label, widget):
        self.form.addRow(label, widget)
        return widget


class LayoutStudioDialog(_ToolWindow):
    """A page of text and a picture, with an SVG file beside it."""

    def __init__(self, brand=None, parent=None):
        super().__init__(
            "Layout and Vector Studio",
            "Make a poster, a flyer or a page. Every text line stays editable "
            "in its own layer, and the page can also be saved as SVG.",
            parent, "Make the Page")
        brand = brand or {}
        self.combo_page = self.add("Page", QComboBox())
        for label, w, h in LAYOUT_PAGES:
            self.combo_page.addItem(label, (w, h))
        self.spin_margin = self.add("Margin (px)", QSpinBox())
        self.spin_margin.setRange(20, 400)
        self.spin_margin.setValue(92)
        self.edit_kicker = self.add("Small line above", QLineEdit())
        self.edit_kicker.setPlaceholderText("NEW COLLECTION")
        self.edit_title = self.add("Title", QLineEdit())
        self.edit_title.setText(str(brand.get("name", "") or "Your title"))
        self.edit_subtitle = self.add("Subtitle", QLineEdit())
        self.edit_body = self.add("Body", QPlainTextEdit())
        self.edit_body.setFixedHeight(92)
        self.edit_body.setPlaceholderText(
            "A short paragraph. It is wrapped to the page and kept as "
            "editable text layers.")
        self.edit_footer = self.add("Footer (left)", QLineEdit())
        self.edit_footer.setPlaceholderText("Studio name")
        self.edit_handle = self.add("Handle (right)", QLineEdit())
        self.edit_handle.setText(str(brand.get("handle", "") or ""))
        self.btn_accent = self.add("Accent", ColourButton(
            brand.get("accent", (250, 204, 21))))
        self.combo_theme = self.add("Page colour", QComboBox())
        self.combo_theme.addItem("Dark", (18, 18, 20, 245, 245, 245))
        self.combo_theme.addItem("Light", (247, 247, 244, 20, 20, 24))
        self.check_image = self.add("", QCheckBox(
            "Put the open picture on the page"))
        self.check_image.setChecked(True)
        self.check_editable = self.add("", QCheckBox(
            "Keep every line as an editable text layer"))
        self.check_editable.setChecked(True)
        self.check_svg = self.add("", QCheckBox(
            "Also save a vector SVG file"))

    def values(self):
        width, height = self.combo_page.currentData()
        data = self.combo_theme.currentData()
        bg, ink = tuple(data[:3]), tuple(data[3:])
        body = self.edit_body.toPlainText().strip()
        return {
            "width": width, "height": height,
            "margin": int(self.spin_margin.value()),
            "kicker": self.edit_kicker.text().strip(),
            "title": self.edit_title.text().strip(),
            "subtitle": self.edit_subtitle.text().strip(),
            "body": body,
            "footer": self.edit_footer.text().strip(),
            "handle": self.edit_handle.text().strip(),
            "accent": self.btn_accent.value(), "bg": bg, "ink": ink,
            "font": "segoeui.ttf",
            "has_image": bool(self.check_image.isChecked()),
            "editable": bool(self.check_editable.isChecked()),
            "save_svg": bool(self.check_svg.isChecked()),
            "image_first": height < width * 0.8,
        }


def tile_set(rgba, tile_w, tile_h):
    """Cut a picture into tiles. Returns (tiles, columns, rows)."""
    image = to_pil(rgba).convert("RGBA")
    tile_w = max(4, int(tile_w))
    tile_h = max(4, int(tile_h))
    columns = max(1, image.width // tile_w)
    rows = max(1, image.height // tile_h)
    tiles = []
    for row in range(rows):
        for col in range(columns):
            box = (col * tile_w, row * tile_h,
                   col * tile_w + tile_w, row * tile_h + tile_h)
            tile = image.crop(box)
            array = to_rgba_float(tile)
            tiles.append({"col": col, "row": row, "rgba": array,
                          "empty": float(np.max(array[:, :, 3])) <= 0.001,
                          "index": row * columns + col})
    return tiles, columns, rows


def tile_manifest(path_name, tile_w, tile_h, columns, rows, tiles,
                  tile_dir=None):
    """A small JSON file that a game engine can read.

    ``tile_dir`` is the folder name of the single tile files. Leave it empty
    when the tool did not write those files, so no record points at nothing.
    """
    import json
    records = []
    for item in tiles:
        file_name = ("%s/tile_%03d.png" % (tile_dir, item["index"])
                     if tile_dir else "")
        records.append({"index": item["index"], "col": item["col"],
                        "row": item["row"],
                        "x": item["col"] * tile_w,
                        "y": item["row"] * tile_h,
                        "w": tile_w, "h": tile_h,
                        "file": file_name,
                        "empty": bool(item["empty"])})
    return json.dumps({"image": path_name, "tile_width": tile_w,
                       "tile_height": tile_h, "columns": columns,
                       "rows": rows, "tiles": records}, indent=2) + "\n"


class MockupStudioDialog(_ToolWindow):
    """Put the open picture in a device or print frame."""

    def __init__(self, parent=None):
        super().__init__(
            "Mockup Studio",
            "Place the open picture on a laptop, a phone, a browser window, "
            "a wall poster or a business card.", parent, "Make the Mockup")
        self.combo_kind = self.add("Frame", QComboBox())
        self.combo_kind.addItems(MOCKUPS)
        self.combo_size = self.add("Picture size", QComboBox())
        for label, w, h in (("1600 x 1200", 1600, 1200),
                            ("1920 x 1080", 1920, 1080),
                            ("1080 x 1350", 1080, 1350),
                            ("2048 x 1536", 2048, 1536)):
            self.combo_size.addItem(label, (w, h))
        self.combo_bg = self.add("Background", QComboBox())
        self.combo_bg.addItem("Dark studio", (24, 24, 27))
        self.combo_bg.addItem("Light studio", (232, 232, 228))
        self.combo_bg.addItem("Brand colour", (30, 40, 70))
        self.edit_label = self.add("Card name", QLineEdit())
        self.edit_label.setPlaceholderText("Your Name")
        self.check_shadow = self.add("", QCheckBox("Add a soft shadow"))
        self.check_shadow.setChecked(True)
        self.check_html = self.add("", QCheckBox(
            "Also write a matching web page (app screen only)"))
        self.combo_kind.currentTextChanged.connect(self._kind_changed)
        self._kind_changed(self.combo_kind.currentText())

    def _kind_changed(self, kind):
        is_app = kind == "App screen"
        self.check_html.setEnabled(is_app)
        if not is_app:
            self.check_html.setChecked(False)

    def values(self):
        width, height = self.combo_size.currentData()
        is_app = self.combo_kind.currentText() == "App screen"
        return {"kind": self.combo_kind.currentText(), "width": width,
                "height": height, "bg": self.combo_bg.currentData(),
                "shadow": bool(self.check_shadow.isChecked()),
                "label": self.edit_label.text().strip(),
                "html": bool(is_app and self.check_html.isChecked())}


class ComicStudioDialog(_ToolWindow):
    """An empty comic or storyboard page, ready for pictures."""

    def __init__(self, parent=None):
        super().__init__(
            "Comic and Storyboard",
            "Make a page of empty panels. Put pictures on it as layers, then "
            "add text with the Text tool. A caption and a speech bubble can "
            "come on the page.", parent, "Make the Page")
        self.combo_page = self.add("Page", QComboBox())
        for label, w, h in COMIC_PAGES:
            self.combo_page.addItem(label, (w, h))
        self.spin_rows = self.add("Rows", QSpinBox())
        self.spin_rows.setRange(1, 6)
        self.spin_rows.setValue(2)
        self.spin_cols = self.add("Columns", QSpinBox())
        self.spin_cols.setRange(1, 6)
        self.spin_cols.setValue(2)
        self.spin_gutter = self.add("Gutter (px)", QSpinBox())
        self.spin_gutter.setRange(4, 120)
        self.spin_gutter.setValue(28)
        self.spin_border = self.add("Panel line (px)", QSpinBox())
        self.spin_border.setRange(0, 30)
        self.spin_border.setValue(8)
        self.edit_caption = self.add("Caption in panel 1", QLineEdit())
        self.edit_bubble = self.add("Speech bubble in panel 2", QLineEdit())

    def values(self):
        width, height = self.combo_page.currentData()
        return {"width": width, "height": height,
                "rows": int(self.spin_rows.value()),
                "cols": int(self.spin_cols.value()),
                "gutter": int(self.spin_gutter.value()),
                "border": int(self.spin_border.value()),
                "caption": self.edit_caption.text().strip(),
                "bubble": self.edit_bubble.text().strip()}


class PixelArtStudioDialog(_ToolWindow):
    """A small pixel canvas, or a picture turned into pixel art."""

    def __init__(self, palette_names, parent=None):
        super().__init__(
            "Pixel Art Studio",
            "Start a small canvas for a sprite, or turn the open picture "
            "into pixel art. A limited palette makes the art look calm.",
            parent, "Make the Canvas")
        self.combo_source = self.add("Start from", QComboBox())
        self.combo_source.addItem("The open picture", "picture")
        self.combo_source.addItem("An empty pixel canvas", "empty")
        self.spin_w = self.add("Width (pixels)", QSpinBox())
        self.spin_w.setRange(4, 512)
        self.spin_w.setValue(32)
        self.spin_h = self.add("Height (pixels)", QSpinBox())
        self.spin_h.setRange(4, 512)
        self.spin_h.setValue(32)
        self.combo_palette = self.add("Palette", QComboBox())
        self.combo_palette.addItem("Keep the picture colours", "")
        for name in palette_names:
            self.combo_palette.addItem(name, name)
        self.check_dither = self.add("", QCheckBox(
            "Dither when the colours change"))

    def values(self):
        return {"source": self.combo_source.currentData(),
                "width": int(self.spin_w.value()),
                "height": int(self.spin_h.value()),
                "palette": self.combo_palette.currentData(),
                "dither": bool(self.check_dither.isChecked())}


class TileSetDialog(_ToolWindow):
    """Cut the open picture into tiles for a game map."""

    def __init__(self, parent=None):
        super().__init__(
            "Tile Set from Picture",
            "Cut the open picture into equal tiles. The tool writes the sheet, "
            "a JSON list of the tiles, and a PNG for each tile if you ask.",
            parent, "Export the Tiles")
        self.spin_w = self.add("Tile width (px)", QSpinBox())
        self.spin_w.setRange(4, 1024)
        self.spin_w.setValue(16)
        self.spin_h = self.add("Tile height (px)", QSpinBox())
        self.spin_h.setRange(4, 1024)
        self.spin_h.setValue(16)
        self.check_each = self.add("", QCheckBox("Write each tile as a file"))
        self.check_each.setChecked(True)
        self.check_empty = self.add("", QCheckBox(
            "Write a tile that is fully clear"))

    def values(self):
        return {"tile_w": int(self.spin_w.value()),
                "tile_h": int(self.spin_h.value()),
                "each": bool(self.check_each.isChecked()),
                "keep_empty": bool(self.check_empty.isChecked())}


class SpriteSheetDialog(_ToolWindow):
    """Lay the open layers out as animation frames."""

    def __init__(self, parent=None):
        super().__init__(
            "Sprite Sheet from Layers",
            "Each visible layer becomes one frame, in the order of the layer "
            "list. Use this for a game character or an animation strip.",
            parent, "Make the Sheet")
        self.spin_w = self.add("Cell width", QSpinBox())
        self.spin_w.setRange(8, 2048)
        self.spin_w.setValue(128)
        self.spin_h = self.add("Cell height", QSpinBox())
        self.spin_h.setRange(8, 2048)
        self.spin_h.setValue(128)
        self.spin_cols = self.add("Columns", QSpinBox())
        self.spin_cols.setRange(1, 32)
        self.spin_cols.setValue(4)
        self.check_labels = self.add("", QCheckBox("Number each frame"))
        self.check_labels.setChecked(True)
        self.combo_bg = self.add("Background", QComboBox())
        self.combo_bg.addItem("Clear", (0, 0, 0, 0))
        self.combo_bg.addItem("White", (255, 255, 255, 255))
        self.combo_bg.addItem("Dark", (24, 24, 27, 255))

    def values(self):
        return {"cell_w": int(self.spin_w.value()),
                "cell_h": int(self.spin_h.value()),
                "columns": int(self.spin_cols.value()),
                "labels": bool(self.check_labels.isChecked()),
                "bg": self.combo_bg.currentData()}


class PatternMakerDialog(_ToolWindow):
    """Turn a picture into a counted cross-stitch chart."""

    def __init__(self, parent=None):
        super().__init__(
            "Pattern Maker",
            "Turn the open picture into a counted chart for cross-stitch, "
            "knitting, perler beads or diamond painting. The chart shows a "
            "symbol and a count for every colour.", parent, "Make the Chart")
        self.spin_stitches = self.add("Width in stitches", QSpinBox())
        self.spin_stitches.setRange(16, 240)
        self.spin_stitches.setValue(60)
        self.spin_colours = self.add("Colours", QSpinBox())
        self.spin_colours.setRange(4, 40)
        self.spin_colours.setValue(16)
        self.spin_cell = self.add("Square size (px)", QSpinBox())
        self.spin_cell.setRange(8, 30)
        self.spin_cell.setValue(14)
        self.check_dmc = self.add("", QCheckBox(
            "Name the nearest DMC thread colour"))
        self.check_dmc.setChecked(True)
        self.check_symbols = self.add("", QCheckBox(
            "Put a symbol in each stitch"))
        self.check_symbols.setChecked(True)
        self.check_text = self.add("", QCheckBox(
            "Save a legend text file beside the chart"))

    def values(self):
        return {"stitches": int(self.spin_stitches.value()),
                "colours": int(self.spin_colours.value()),
                "cell": int(self.spin_cell.value()),
                "dmc": bool(self.check_dmc.isChecked()),
                "symbols": bool(self.check_symbols.isChecked()),
                "text": bool(self.check_text.isChecked())}


class ProceduralDialog(_ToolWindow):
    """A pattern made from a rule, not from a picture."""

    def __init__(self, brand=None, parent=None):
        super().__init__(
            "Pattern Lab",
            "Make a pattern from a rule. The same seed always makes the same "
            "picture, so a pattern can be made again.", parent, "Make It")
        brand = brand or {}
        self.combo_kind = self.add("Pattern", QComboBox())
        self.combo_kind.addItems(PROCEDURAL_TYPES)
        self.combo_size = self.add("Size", QComboBox())
        for label, w, h in _image_sizes():
            self.combo_size.addItem(label, (w, h))
        self.combo_palette = self.add("Colours", QComboBox())
        self.combo_palette.addItem("Brand and ink", 0)
        self.combo_palette.addItem("Accent only", 1)
        self.combo_palette.addItem("Black and white", 2)
        self.combo_palette.addItem("Dark and gold", 3)
        self.btn_accent = self.add("Accent", ColourButton(
            brand.get("accent", (250, 204, 21))))
        self.spin_scale = self.add("Scale", QSpinBox())
        self.spin_scale.setRange(2, 40)
        self.spin_scale.setValue(8)
        self.spin_seed = self.add("Seed", QSpinBox())
        self.spin_seed.setRange(1, 99999)
        self.spin_seed.setValue(7)
        self.check_invert = self.add("", QCheckBox("Invert the colours"))
        self.combo_place = self.add("Put it", QComboBox())
        self.combo_place.addItem("In a new tab", "tab")
        self.combo_place.addItem("As a new layer here", "layer")

    def values(self):
        width, height = self.combo_size.currentData()
        accent = self.btn_accent.value()
        choice = self.combo_palette.currentData()
        palettes = {
            0: [(24, 24, 28), accent, (245, 245, 245)],
            1: [(18, 18, 20), accent, (245, 245, 245)],
            2: [(16, 16, 18), (245, 245, 245)],
            3: [(20, 20, 24), accent, (120, 120, 130)],
        }
        return {"kind": self.combo_kind.currentText(), "width": width,
                "height": height, "colours": palettes.get(choice),
                "scale": int(self.spin_scale.value()),
                "seed": int(self.spin_seed.value()),
                "invert": bool(self.check_invert.isChecked()),
                "place": self.combo_place.currentData()}
