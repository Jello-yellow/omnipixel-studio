"""Creator studio helpers for OmniPixel Studio.

Channel profiles, starter templates, vertical safe zones, platform limits,
voice clean-up, a small sound effect pack, caption styles and a publish
checklist. The module does not import the main program.
"""

import copy
import json
import math
import os
import re
import wave

import numpy as np
from PIL import Image, ImageDraw, ImageFont

try:
    from omp_support import atomic_json_dump as _atomic_json_dump
    from omp_support import atomic_write_text as _atomic_write_text
except Exception:  # a source copy without omp_support still saves
    def _atomic_json_dump(path, data, indent=2):
        folder = os.path.dirname(path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        temp = path + ".tmp"
        with open(temp, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=indent)
        os.replace(temp, path)
        return path

    def _atomic_write_text(path, text, encoding="utf-8"):
        folder = os.path.dirname(path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        temp = path + ".tmp"
        with open(temp, "w", encoding=encoding) as handle:
            handle.write(text)
        os.replace(temp, path)
        return path


try:
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QColor, QFont, QPainter, QPen
    from PyQt6.QtWidgets import (
        QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox,
        QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
        QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSpinBox,
        QVBoxLayout, QWidget,
    )
except Exception:  # pure helpers still work without Qt
    Qt = None


# ---------------------------------------------------------------------------
# Channel profiles
# ---------------------------------------------------------------------------
PROFILE_SIZE_CHOICES = (
    ("9:16 Vertical - Shorts, Reels, TikTok (1080 x 1920)", 1080, 1920),
    ("16:9 Wide - YouTube, Vimeo (1920 x 1080)", 1920, 1080),
    ("1:1 Square - feed post (1080 x 1080)", 1080, 1080),
    ("4:5 Tall post - Instagram and Facebook (1080 x 1350)",
     1080, 1350),
)
PROFILE_FONTS = ("segoeuib.ttf", "segoeui.ttf", "arialbd.ttf", "arial.ttf",
                 "impact.ttf", "georgiab.ttf", "georgia.ttf", "Verdana.ttf",
                 "consolab.ttf", "consola.ttf")
PROFILE_BRAND_KEYS = (
    "studio", "handle", "tagline", "website", "primary", "accent",
    "background", "font", "font_pair", "body_font", "logo",
    "watermark_preset", "voice_title", "voice_subtitle", "voice_cta",
    "voice_hashtag",
)
DEFAULT_PROFILE = {
    "key": "my-channel",
    "name": "My Channel",
    "studio": "Your Studio",
    "handle": "@yourhandle",
    "tagline": "Make something great",
    "website": "yourstudio.example",
    "primary": [37, 99, 235],
    "accent": [250, 204, 21],
    "background": [15, 17, 24],
    "font": "segoeuib.ttf",
    "font_pair": "Segoe Clean",
    "body_font": "segoeui.ttf",
    "logo": "",
    "watermark_preset": "Bottom right, small",
    "voice_title": "Your next video",
    "voice_subtitle": "A short line under the title",
    "voice_cta": "Follow for more",
    "voice_hashtag": "#yourstudio",
    "width": 1080,
    "height": 1920,
    "export_folder": "",
}


def _clean_colour(value, fallback):
    try:
        if isinstance(value, (list, tuple)) and len(value) >= 3:
            return [max(0, min(255, int(v))) for v in value[:3]]
        text = str(value or "").strip().lstrip("#")
        if len(text) == 3:
            text = "".join(ch * 2 for ch in text)
        if len(text) == 6:
            return [int(text[i:i + 2], 16) for i in (0, 2, 4)]
    except Exception:
        pass
    return list(fallback)


def profile_key(name, used=None):
    """A stable key for a channel profile name."""
    base = re.sub(r"[^a-z0-9]+", "-", str(name or "channel").strip().lower())
    base = base.strip("-") or "channel"
    used = set(used or [])
    key = base
    number = 2
    while key in used:
        key = "%s-%d" % (base, number)
        number += 1
    return key


def normalise_profile(raw, fallback=None):
    """Fill the missing fields of one profile with safe values."""
    base = copy.deepcopy(DEFAULT_PROFILE)
    if isinstance(fallback, dict):
        for key in base:
            if key in fallback:
                base[key] = copy.deepcopy(fallback[key])
    raw = raw if isinstance(raw, dict) else {}
    for key in ("name", "studio", "handle", "tagline", "website", "font",
                "font_pair", "body_font", "logo", "watermark_preset",
                "voice_title", "voice_subtitle", "voice_cta",
                "voice_hashtag", "export_folder"):
        if isinstance(raw.get(key), str):
            base[key] = raw[key]
    for key in ("primary", "accent", "background"):
        if key in raw:
            base[key] = _clean_colour(raw.get(key), base[key])
    for key, low, high in (("width", 64, 7680), ("height", 64, 4320)):
        try:
            base[key] = max(low, min(high, int(raw.get(key, base[key]))))
        except (TypeError, ValueError):
            pass
    base["name"] = (base["name"] or "My Channel").strip() or "My Channel"
    if base["font"] not in PROFILE_FONTS:
        base["font"] = DEFAULT_PROFILE["font"]
    if base["body_font"] not in PROFILE_FONTS:
        base["body_font"] = DEFAULT_PROFILE["body_font"]
    key = str(raw.get("key") or "").strip().lower()
    base["key"] = re.sub(r"[^a-z0-9-]+", "-", key).strip("-") or \
        profile_key(base["name"])
    return base


def brand_from_profile(profile, enabled=True):
    """The brand kit values of a channel profile."""
    profile = normalise_profile(profile)
    brand = {}
    for key in PROFILE_BRAND_KEYS:
        value = profile.get(key)
        brand[key] = copy.deepcopy(value)
    brand["enabled"] = bool(enabled)
    return brand


def profile_from_brand(brand, profile=None):
    """Put the look of a brand kit into a channel profile."""
    profile = normalise_profile(profile)
    brand = brand if isinstance(brand, dict) else {}
    for key in PROFILE_BRAND_KEYS:
        if key in brand:
            if key in ("primary", "accent", "background"):
                profile[key] = _clean_colour(brand.get(key), profile[key])
            elif isinstance(brand.get(key), str):
                profile[key] = brand[key]
    if not profile.get("studio") and profile.get("name"):
        profile["studio"] = profile["name"]
    return profile


def default_profiles(brand=None):
    """The starting profile store, with one channel."""
    profile = profile_from_brand(brand) if isinstance(brand, dict) else \
        normalise_profile(DEFAULT_PROFILE)
    return {"version": 1, "active": 0, "profiles": [profile]}


def normalise_profiles(data):
    """Read any saved profile store and return a full, valid one."""
    if isinstance(data, list):
        data = {"profiles": data}
    data = data if isinstance(data, dict) else {}
    profiles = []
    used = set()
    for raw in data.get("profiles") or []:
        if not isinstance(raw, dict):
            continue
        item = normalise_profile(raw)
        if item["key"] in used:
            item["key"] = profile_key(item["name"] or item["key"], used)
        used.add(item["key"])
        profiles.append(item)
    if not profiles:
        profiles = [normalise_profile(DEFAULT_PROFILE)]
    try:
        active = int(data.get("active", 0))
    except (TypeError, ValueError):
        active = 0
    active = max(0, min(active, len(profiles) - 1))
    return {"version": 1, "active": active, "profiles": profiles}


def load_profiles(path):
    """Read the channel profiles from a JSON file."""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return normalise_profiles(data)
    except Exception:
        return default_profiles()


def save_profiles(data, path):
    """Write the channel profile store."""
    data = normalise_profiles(data)
    _atomic_json_dump(path, data, indent=2)
    return data


def active_profile(data):
    """The channel profile in use now."""
    data = normalise_profiles(data)
    return data["profiles"][int(data["active"])]


def find_profile(data, key_or_index):
    """The index of a profile by key or list index, or -1."""
    data = normalise_profiles(data)
    if isinstance(key_or_index, int):
        return key_or_index if 0 <= key_or_index < len(data["profiles"]) else -1
    wanted = str(key_or_index or "").strip().lower()
    for index, profile in enumerate(data["profiles"]):
        if profile.get("key") == wanted:
            return index
    for index, profile in enumerate(data["profiles"]):
        if str(profile.get("name") or "").strip().lower() == wanted:
            return index
    return -1


def switch_profile(data, key_or_index):
    """Make another profile active. Returns (data, brand) or (None, None)."""
    data = normalise_profiles(data)
    index = find_profile(data, key_or_index)
    if index < 0:
        return None, None
    data["active"] = index
    return data, brand_from_profile(data["profiles"][index],
                                    enabled=True)


def upsert_profile(data, profile):
    """Add a profile or replace the one with the same key."""
    data = normalise_profiles(data)
    item = normalise_profile(profile)
    for index, old in enumerate(data["profiles"]):
        if old.get("key") == item["key"]:
            data["profiles"][index] = item
            return data, index
    used = {p.get("key") for p in data["profiles"]}
    item["key"] = profile_key(item.get("name") or item.get("key"), used)
    data["profiles"].append(item)
    return data, len(data["profiles"]) - 1


def delete_profile(data, key_or_index):
    """Remove a profile. The last profile cannot be removed."""
    data = normalise_profiles(data)
    if len(data["profiles"]) <= 1:
        return data, False
    index = find_profile(data, key_or_index)
    if index < 0:
        return data, False
    data["profiles"].pop(index)
    if data["active"] >= len(data["profiles"]):
        data["active"] = len(data["profiles"]) - 1
    elif index < data["active"]:
        data["active"] -= 1
    return data, True


# ---------------------------------------------------------------------------
# Platform limits and export preset warnings
# ---------------------------------------------------------------------------
PLATFORM_LIMITS = {
    "YouTube": {"max_seconds": 43200, "max_mbps": 20, "aspect": "16:9",
                "note": "Long videos allowed. H.264 in MP4 with AAC sound."},
    "YouTube Shorts": {"max_seconds": 180, "max_mbps": 16, "aspect": "9:16",
                       "note": "Up to 3 minutes. 1080 x 1920 vertical."},
    "TikTok": {"max_seconds": 600, "max_mbps": 16, "aspect": "9:16",
               "note": "1080 x 1920. MP4 with H.264 is safest."},
    "Instagram Reels": {"max_seconds": 180, "max_mbps": 25, "aspect": "9:16",
                        "note": "Up to 3 minutes, up to 25 Mb/s."},
    "Instagram Post": {"max_seconds": 90, "max_mbps": 25, "aspect": "4:5",
                       "note": "4:5 post. A vertical video shows as a Reel."},
    "X (Twitter)": {"max_seconds": 140, "max_mbps": 5, "aspect": "16:9",
                    "note": "About 2 minutes 20 seconds. Around 5 Mb/s."},
    "Facebook Reels": {"max_seconds": 90, "max_mbps": 10, "aspect": "9:16",
                       "note": "Up to 90 seconds. AAC stereo."},
    "LinkedIn": {"max_seconds": 900, "max_mbps": 10, "aspect": "16:9",
                 "note": "Up to 15 minutes, under 5 GB."},
    "Vimeo": {"max_seconds": 86400, "max_mbps": 20, "aspect": "16:9",
              "note": "10 to 20 Mb/s, AAC 320 kb/s."},
    "Pinterest": {"max_seconds": 300, "max_mbps": 10, "aspect": "9:16",
                  "note": "4 seconds to 5 minutes. Vertical 9:16."},
    "Podcast audio": {"max_seconds": None, "max_mbps": None,
                      "aspect": "audio", "bitrate_kbps": 192,
                      "note": "MP3 or M4A at 128 to 320 kb/s. Add chapters."},
}


def platform_limits(name):
    """The limit row of a platform, or None."""
    return PLATFORM_LIMITS.get(str(name or ""))


def _clock_text(seconds):
    seconds = max(0.0, float(seconds or 0.0))
    if seconds >= 3600:
        return "%d h %02d min" % (int(seconds // 3600),
                                  int((seconds % 3600) // 60))
    if seconds >= 60:
        return "%d min %02d s" % (int(seconds // 60), int(seconds % 60))
    return "%d s" % int(round(seconds))


def platform_limit_text(name):
    """The limit and bit rate text shown beside a platform preset."""
    row = platform_limits(name)
    if not row:
        return ""
    parts = []
    if row.get("aspect") == "audio":
        parts.append("Sound only")
    else:
        parts.append("Best as %s" % row.get("aspect"))
    if row.get("max_seconds"):
        parts.append("up to %s" % _clock_text(row["max_seconds"]))
    if row.get("max_mbps"):
        parts.append("about %s Mb/s" % row["max_mbps"])
    if row.get("bitrate_kbps"):
        parts.append("%s kb/s" % row["bitrate_kbps"])
    text = ", ".join(parts) + "."
    if row.get("note"):
        text += " " + row["note"]
    return text


def platform_warnings(name, duration_seconds=0.0, width=None, height=None):
    """Warnings for a video that breaks the limits of a platform."""
    row = platform_limits(name)
    if not row:
        return []
    warnings = []
    duration = max(0.0, float(duration_seconds or 0.0))
    limit = row.get("max_seconds")
    if limit and duration > float(limit):
        over = duration - float(limit)
        warnings.append(
            "This video is %s. %s takes up to %s, so it is %s too long."
            % (_clock_text(duration), name, _clock_text(limit),
               _clock_text(over)))
    aspect = row.get("aspect")
    try:
        width = int(width) if width is not None else 0
        height = int(height) if height is not None else 0
    except (TypeError, ValueError):
        width = height = 0
    if aspect and aspect != "audio" and width > 0 and height > 0:
        wanted = {"16:9": (16.0, 9.0), "9:16": (9.0, 16.0),
                  "4:5": (4.0, 5.0)}.get(aspect)
        if wanted and abs((width / float(height)) /
                          (wanted[0] / wanted[1]) - 1.0) > 0.04:
            warnings.append(
                "%s wants %s. This video is %d x %d."
                % (name, aspect, width, height))
    return warnings


# ---------------------------------------------------------------------------
# Vertical safe zones for 9:16 previews
# ---------------------------------------------------------------------------
VERTICAL_SAFE_ZONE = {"top": 0.14, "bottom": 0.20, "right": 0.12}


def is_vertical_size(width, height):
    try:
        return int(height) > int(width)
    except (TypeError, ValueError):
        return False


def safe_zone_rects(width, height, top=0.14, bottom=0.20, right=0.12):
    """The covered parts of a vertical frame, in pixels.

    They mark the areas where app buttons and text sit over a 9:16 video:
    the top bar, the bottom caption and buttons, and the right-side buttons.
    """
    width = max(1, int(width))
    height = max(1, int(height))
    top_h = int(round(height * max(0.0, min(0.5, float(top)))))
    bottom_h = int(round(height * max(0.0, min(0.5, float(bottom)))))
    right_w = int(round(width * max(0.0, min(0.5, float(right)))))
    middle_h = max(0, height - top_h - bottom_h)
    rects = [
        {"name": "top", "x": 0, "y": 0, "w": width, "h": top_h},
        {"name": "bottom", "x": 0, "y": height - bottom_h,
         "w": width, "h": bottom_h},
        {"name": "right", "x": width - right_w, "y": top_h,
         "w": right_w, "h": middle_h},
    ]
    return rects


def draw_safe_zones(pixmap, width, height):
    """Paint the 9:16 overlay areas on a copy of a preview pixmap."""
    if Qt is None or pixmap is None or pixmap.isNull():
        return pixmap
    out = pixmap.copy()
    painter = QPainter(out)
    try:
        for rect in safe_zone_rects(width, height):
            if rect["w"] <= 0 or rect["h"] <= 0:
                continue
            painter.fillRect(rect["x"], rect["y"], rect["w"], rect["h"],
                             QColor(17, 24, 39, 120))
            pen = QPen(QColor(250, 204, 21, 190))
            pen.setStyle(Qt.PenStyle.DashLine)
            pen.setWidth(1)
            painter.setPen(pen)
            painter.drawRect(rect["x"], rect["y"],
                             max(0, rect["w"] - 1), max(0, rect["h"] - 1))
    finally:
        painter.end()
    return out


# ---------------------------------------------------------------------------
# Voice clean-up chain
# ---------------------------------------------------------------------------
def _clean_envelope(data, rate, window=0.02, hold=0.01):
    mono = np.max(np.abs(data), axis=1) if data.ndim > 1 else np.abs(data)
    step = max(1, int(rate * hold))
    pad = (-len(mono)) % step
    folded = np.pad(mono, (0, pad)).reshape(-1, step).mean(axis=1)
    held = np.repeat(folded, step)[:len(mono)]
    size = max(1, int(rate * window))
    return np.convolve(held, np.ones(size, dtype=np.float32) / size,
                       mode="same")


def _clean_highpass(data, rate, cutoff=80.0):
    total = len(data)
    if total < 8:
        return data.copy()
    freqs = np.fft.rfftfreq(total, 1.0 / max(1, int(rate)))
    curve = 1.0 / np.sqrt(1.0 + (float(cutoff) / np.maximum(freqs, 0.01)) ** 8.0)
    out = np.empty_like(data, dtype=np.float32)
    for channel in range(data.shape[1]):
        spectrum = np.fft.rfft(data[:, channel].astype(np.float64))
        out[:, channel] = np.fft.irfft(spectrum * curve, total)
    return out


def _clean_gate(data, rate, gate_db=-45.0):
    threshold = float(10.0 ** (float(gate_db) / 20.0))
    envelope = _clean_envelope(data, rate)
    knee = max(threshold * 0.5, 1e-6)
    gain = np.clip((envelope - knee) / knee, 0.0, 1.0)
    width = max(1, int(rate * 0.03))
    gain = np.convolve(gain, np.ones(width, dtype=np.float32) / width,
                       mode="same")
    return (data * gain[:, None]).astype(np.float32)


def _clean_compress(data, rate, threshold_db=-24.0, ratio=3.0):
    threshold = float(10.0 ** (float(threshold_db) / 20.0))
    ratio = max(1.0, float(ratio))
    envelope = _clean_envelope(data, rate, window=0.03, hold=0.005)
    gain = np.where(
        envelope > threshold,
        (threshold / np.maximum(envelope, 1e-9)) ** (1.0 - 1.0 / ratio),
        1.0)
    return (data * np.clip(gain, 0.0, 1.0)[:, None]).astype(np.float32)


def _clean_loudness(data, rate, target=-14.0, ceiling=0.89):
    """Bring a sound near the target loudness and stop the peak clipping."""
    square = np.mean(np.square(data.astype(np.float64)), axis=0)
    total = float(np.mean(square))
    if total <= 1e-12:
        return data.copy()
    current = -0.691 + 10.0 * math.log10(total)
    gain = 10.0 ** ((float(target) - current) / 20.0)
    out = data * gain
    peak = float(np.max(np.abs(out))) if out.size else 0.0
    if peak > ceiling:
        out = out * (float(ceiling) / peak)
    return np.ascontiguousarray(np.clip(out, -1.0, 1.0), np.float32)


def clean_voice(data, rate, target=-14.0):
    """One pass that helps a voice sound clear.

    It cuts rumble under 80 Hz, closes the noise gate on quiet background
    sound, compresses the loud parts and sets the level near -14 LUFS.
    Returns (sound, report). The sound uses the same channel count.
    """
    sound = np.asarray(data, np.float32)
    if sound.ndim == 1:
        sound = sound[:, None]
    if not sound.size:
        return sound.copy(), {"seconds": 0.0, "steps": 4}
    work = np.ascontiguousarray(sound, np.float32)
    work = _clean_highpass(work, rate, 80.0)
    work = _clean_gate(work, rate, -45.0)
    work = _clean_compress(work, rate, -24.0, 3.0)
    work = _clean_loudness(work, rate, float(target))
    report = {"seconds": len(work) / float(max(1, int(rate))),
              "steps": 4, "target_lufs": float(target)}
    return work, report


# ---------------------------------------------------------------------------
# Sound effects library
# ---------------------------------------------------------------------------
SOUND_EFFECTS = (
    ("Whoosh", "whoosh", 0.7),
    ("Click", "click", 0.12),
    ("Pop", "pop", 0.18),
    ("Riser", "riser", 1.8),
    ("Ding", "ding", 1.2),
    ("Boom", "boom", 1.0),
    ("Swipe", "swipe", 0.35),
    ("Success chime", "success", 1.1),
)


def sound_effect_names():
    return [(label, key) for label, key, _seconds in SOUND_EFFECTS]


def make_sound_effect(key, rate=44100, gain=0.8):
    """Make one built-in sound effect. Returns stereo float32 samples."""
    rate = max(1000, int(rate))
    key = str(key or "").lower()
    entry = next((item for item in SOUND_EFFECTS if item[1] == key),
                 SOUND_EFFECTS[0])
    key, seconds = entry[1], float(entry[2])
    count = max(8, int(round(rate * seconds)))
    t = np.arange(count, dtype=np.float64) / float(rate)
    rng = np.random.default_rng(1000 + sum(ord(ch) for ch in key))
    left = np.zeros(count, np.float64)
    right = np.zeros(count, np.float64)
    noise = rng.normal(0.0, 1.0, count)
    if key == "whoosh":
        sweep = 180.0 + 1400.0 * (t / max(1e-6, seconds)) ** 1.5
        phase = 2.0 * np.pi * np.cumsum(sweep) / rate
        env = np.sin(np.pi * np.clip(t / seconds, 0.0, 1.0)) ** 2
        body = 0.55 * np.sin(phase) + 0.45 * noise * env
        left = body * env
        right = np.roll(body, max(1, int(rate * 0.012))) * env
    elif key == "click":
        env = np.exp(-t * 55.0)
        left = (0.7 * noise + 0.5 * np.sin(2 * np.pi * 1800 * t)) * env
        right = (0.65 * np.roll(noise, 1) +
                 0.5 * np.sin(2 * np.pi * 2100 * t)) * env
    elif key == "pop":
        sweep = 520.0 * np.exp(-t * 14.0) + 95.0
        phase = 2.0 * np.pi * np.cumsum(sweep) / rate
        env = np.exp(-t * 20.0)
        left = np.sin(phase) * env
        right = np.roll(left, max(1, int(rate * 0.004)))
    elif key == "riser":
        sweep = 90.0 * (30.0 ** np.clip(t / max(1e-6, seconds), 0.0, 1.0))
        phase = 2.0 * np.pi * np.cumsum(sweep) / rate
        env = np.clip(t / max(1e-6, seconds), 0.0, 1.0) ** 1.4
        tone = 0.5 * np.sin(phase) + 0.25 * np.sin(phase * 1.5)
        left = (tone + 0.22 * noise * env) * env
        right = (0.5 * np.sin(phase * 1.01 + 0.3) +
                 0.25 * np.sin(phase * 1.5 + 0.2) +
                 0.22 * np.roll(noise, 7) * env) * env
    elif key == "ding":
        env = np.exp(-t * 4.2)
        partials = ((880, 1.0, 1.0), (1760, 0.45, 1.7), (2640, 0.25, 2.4),
                    (1320, 0.30, 1.3))
        for freq, level, decay in partials:
            left += level * np.sin(2 * np.pi * freq * t) * np.exp(-t * 4.2 * decay)
            right += level * np.sin(2 * np.pi * freq * 1.002 * t + 0.2) * \
                np.exp(-t * 4.2 * decay)
        left *= env * 0.5
        right *= env * 0.5
    elif key == "boom":
        env = np.exp(-t * 5.0)
        sweep = 42.0 + 70.0 * np.exp(-t * 9.0)
        phase = 2.0 * np.pi * np.cumsum(sweep) / rate
        left = (np.sin(phase) + 0.25 * noise * np.exp(-t * 18.0)) * env
        right = (np.sin(phase * 1.01) +
                 0.25 * np.roll(noise, 5) * np.exp(-t * 18.0)) * env
    elif key == "swipe":
        env = np.exp(-t * 12.0)
        filtered = noise - np.roll(noise, 2)
        left = filtered * env * 0.5
        right = np.roll(filtered, max(1, int(rate * 0.006))) * env * 0.5
    else:  # success
        notes = ((523.25, 0.0), (659.25, 0.16), (783.99, 0.32),
                 (1046.5, 0.48))
        for freq, offset in notes:
            local = np.clip(t - offset, 0.0, None)
            active = (t >= offset).astype(np.float64)
            tone = (np.sin(2 * np.pi * freq * local) +
                    0.25 * np.sin(2 * np.pi * freq * 2.0 * local)) * \
                np.exp(-local * 7.0) * active
            left += 0.34 * tone
            right += 0.34 * np.sin(2 * np.pi * freq * 1.003 * local) * \
                np.exp(-local * 7.0) * active
    peak = max(float(np.max(np.abs(left))), float(np.max(np.abs(right))), 1e-9)
    scale = float(gain) / peak
    stereo = np.stack([left, right], axis=1) * scale
    # A short fade at both ends stops clicks.
    fade = min(count // 2, max(1, int(rate * 0.004)))
    ramp = np.linspace(0.0, 1.0, fade, dtype=np.float64)[:, None]
    stereo[:fade] *= ramp
    stereo[-fade:] *= ramp[::-1]
    return np.ascontiguousarray(np.clip(stereo, -1.0, 1.0), np.float32)


def write_sound_effect(path, key, rate=44100):
    """Write one sound effect as a 16-bit WAV file."""
    sound = make_sound_effect(key, rate)
    folder = os.path.dirname(str(path))
    if folder:
        os.makedirs(folder, exist_ok=True)
    pcm = np.clip(sound * 32767.0, -32768, 32767).astype("<i2")
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(2)
        handle.setsampwidth(2)
        handle.setframerate(int(rate))
        handle.writeframes(pcm.tobytes())
    return path


# ---------------------------------------------------------------------------
# Caption styles
# ---------------------------------------------------------------------------
CAPTION_STYLE_PRESETS = (
    ("Bold Pop", "bold_pop"),
    ("Boxed", "boxed"),
    ("Word Highlight", "words"),
)


def caption_style_look(style, accent="#facc15"):
    """The look values of one creator caption style."""
    accent = str(accent or "#facc15")
    if style == "boxed":
        return {"background": "solid", "text_color": "#ffffff",
                "box_color": "#000000", "box_opacity": 100, "align": "center",
                "place": "bottom", "outline": 0, "shadow": False,
                "bold": True, "uppercase": False, "square": True,
                "rule": False, "width": 88}
    if style == "words":
        return {"background": "solid", "text_color": "#ffffff",
                "box_color": accent, "box_opacity": 100, "align": "center",
                "place": "bottom", "outline": 2, "shadow": True,
                "bold": True, "uppercase": True, "square": False,
                "rule": False, "width": 70}
    return {"background": "none", "text_color": "#ffffff",
            "box_color": "#000000", "box_opacity": 0, "align": "center",
            "place": "bottom", "outline": 5, "shadow": True, "bold": True,
            "uppercase": True, "square": False, "rule": False, "width": 92}


def word_chunks(text, start, end, chunk=2):
    """Split one caption into small timed word chunks."""
    words = str(text or "").split()
    if not words:
        return []
    chunk = max(1, int(chunk))
    groups = [words[index:index + chunk]
              for index in range(0, len(words), chunk)]
    start = max(0.0, float(start))
    end = max(start + 0.2, float(end))
    weights = [max(1, sum(len(word) for word in group) + len(group))
               for group in groups]
    total = float(sum(weights))
    out = []
    cursor = start
    for group, weight in zip(groups, weights):
        length = (end - start) * (weight / total)
        out.append({"text": " ".join(group), "start": round(cursor, 4),
                    "end": round(cursor + length, 4)})
        cursor += length
    return out


def apply_caption_style(project, style, accent="#facc15"):
    """Restyle every caption of a video project. Returns the caption count."""
    if project is None:
        return 0
    style = style if style in ("bold_pop", "boxed", "words") else "bold_pop"
    look = caption_style_look(style, accent)
    caps = list(getattr(project, "captions", []) or [])
    if not caps:
        return 0
    if style == "words":
        rebuilt = []
        for cap in caps:
            original = dict(cap)
            for part in word_chunks(original.get("text", ""),
                                    original.get("start", 0.0),
                                    original.get("end", 2.5)):
                item = copy.deepcopy(original)
                item.update(part)
                item.update(look)
                rebuilt.append(item)
        project.captions[:] = rebuilt
    else:
        for cap in caps:
            cap.update(look)
            cap["size"] = 108 if style == "bold_pop" else 100
    try:
        project.captions.sort(key=lambda c: float(c.get("start", 0)))
    except Exception:
        pass
    try:
        project.touch()
    except Exception:
        pass
    return len(project.captions)


# ---------------------------------------------------------------------------
# Publish checklist
# ---------------------------------------------------------------------------
def publish_checklist(project, platform=None):
    """The checks to do before an export. Returns a dict with items."""
    items = []

    def add(label, ok, detail):
        items.append({"label": label, "ok": bool(ok), "detail": str(detail)})

    if project is None:
        add("Project", False, "No video project is open.")
        return {"items": items, "warnings": [], "ready": False}
    title = str(getattr(project, "title", "") or "").strip()
    add("Title", bool(title) and title != "Untitled Video",
        title or "Give the video a title.")
    has_content = bool(getattr(project, "has_content", lambda: False)())
    add("Clips", has_content,
        "Clips or pictures are on the timeline." if has_content
        else "Add a clip or a picture.")
    captions = list(getattr(project, "captions", []) or [])
    add("Captions", bool(captions),
        "%d text item(s) on the timeline." % len(captions)
        if captions else "No captions yet. Add text or auto transcribe.")
    music = str(getattr(project, "music_path", "") or "")
    audio_clips = list(getattr(project, "audio_clips", []) or [])
    clips = list(getattr(project, "clips", []) or [])
    has_sound = bool(music or audio_clips or clips)
    add("Audio", has_sound,
        "Music or clip sound is present." if has_sound
        else "Add music, a voice take or a clip with sound.")
    duration = 0.0
    try:
        duration = float(project.duration_seconds())
    except Exception:
        pass
    target = float(getattr(project, "target_seconds", 0.0) or 0.0)
    if target > 0:
        add("Target length", duration <= target + 0.5,
            "%s of %s." % (_clock_text(duration), _clock_text(target)))
    else:
        add("Length", duration > 0.0, _clock_text(duration))
    warnings = []
    if platform:
        try:
            width, height = int(project.width), int(project.height)
        except Exception:
            width, height = None, None
        warnings = platform_warnings(platform, duration, width, height)
    for text in warnings:
        add("Platform limit", False, text)
    required = {"Title", "Clips"}
    ready = all(item["ok"] for item in items
                if item["label"] in required) and not warnings
    return {"items": items, "warnings": warnings, "ready": ready}


# ---------------------------------------------------------------------------
# Starter templates
# ---------------------------------------------------------------------------
STARTER_TEMPLATES = (
    ("short", "Short (9:16, 30 s)"),
    ("reel", "Reel (9:16, 45 s)"),
    ("longform", "Long-form video (16:9)"),
    ("podcast", "Podcast clip (square)"),
    ("thumbnail", "Thumbnail (1280 x 720)"),
    ("carousel", "Carousel (3 square slides)"),
)


def starter_recipe(key, brand=None, profile=None):
    """The plan of one starter template: frame, rows and text."""
    brand = brand if isinstance(brand, dict) else {}
    profile = profile if isinstance(profile, dict) else {}
    key = str(key or "short").lower()
    title = str(brand.get("voice_title") or profile.get("voice_title") or
                "Your next video").strip() or "Your next video"
    subtitle = str(brand.get("voice_subtitle") or
                   profile.get("voice_subtitle") or
                   "A short line under the title").strip()
    cta = str(brand.get("voice_cta") or profile.get("voice_cta") or
              "Follow for more").strip()
    handle = str(brand.get("handle") or profile.get("handle") or "").strip()
    studio = str(brand.get("studio") or profile.get("studio") or "").strip()
    accent = brand.get("accent") or profile.get("accent") or [250, 204, 21]
    if key == "reel":
        return {
            "key": key, "kind": "video", "name": "Reel",
            "title": "Reel", "width": 1080, "height": 1920, "fps": 30.0,
            "target_seconds": 45.0, "genre": "normal",
            "audio_rows": 2, "overlay_rows": 1,
            "row_names": {"1": "VOICE", "2": "MUSIC"},
            "captions": [
                {"text": title, "start": 0.0, "end": 2.5, "style": "title"},
                {"text": "Hook line here", "start": 2.5, "end": 5.0,
                 "style": "caption"},
                {"text": subtitle, "start": 8.0, "end": 11.0,
                 "style": "caption"},
                {"text": cta, "start": 38.0, "end": 43.0,
                 "style": "lower"},
            ],
            "accent": accent, "handle": handle,
        }
    if key == "longform":
        return {
            "key": key, "kind": "video", "name": "Long-form video",
            "title": "Long-form video", "width": 1920, "height": 1080,
            "fps": 30.0, "target_seconds": 600.0, "genre": "normal",
            "audio_rows": 2, "overlay_rows": 1,
            "row_names": {"1": "VOICE", "2": "MUSIC"},
            "captions": [
                {"text": title, "start": 0.0, "end": 4.0, "style": "title"},
                {"text": "INTRO", "start": 5.0, "end": 8.0,
                 "style": "lower"},
                {"text": "CHAPTER 1", "start": 45.0, "end": 49.0,
                 "style": "lower"},
                {"text": "CHAPTER 2", "start": 180.0, "end": 184.0,
                 "style": "lower"},
                {"text": cta, "start": 585.0, "end": 595.0,
                 "style": "lower"},
            ],
            "accent": accent, "handle": handle,
        }
    if key == "podcast":
        return {
            "key": key, "kind": "video", "name": "Podcast clip",
            "title": "Podcast clip", "width": 1080, "height": 1080,
            "fps": 30.0, "target_seconds": 90.0, "genre": "normal",
            "audio_rows": 3, "overlay_rows": 2,
            "row_names": {"1": "HOST", "2": "GUEST", "3": "MUSIC"},
            "captions": [
                {"text": title, "start": 0.0, "end": 3.0, "style": "title"},
                {"text": "HOST", "start": 3.0, "end": 12.0, "style": "lower"},
                {"text": "GUEST", "start": 12.0, "end": 24.0,
                 "style": "lower"},
                {"text": "Key quote here", "start": 24.0, "end": 30.0,
                 "style": "caption"},
            ],
            "accent": accent, "handle": handle, "studio": studio,
        }
    if key == "thumbnail":
        return {
            "key": key, "kind": "picture", "name": "Thumbnail",
            "title": title, "width": 1280, "height": 720,
            "headline": title, "footer": cta, "handle": handle,
            "accent": accent, "studio": studio,
        }
    if key == "carousel":
        return {
            "key": key, "kind": "carousel", "name": "Carousel",
            "title": title, "width": 1080, "height": 1080,
            "headline": title, "footer": cta, "handle": handle,
            "accent": accent, "studio": studio,
            "slides": [
                {"kicker": studio or "NEW POST", "headline": title,
                 "body": subtitle},
                {"kicker": "THE MAIN IDEA", "headline": "One clear point",
                 "body": "Show a picture, a number or a short story."},
                {"kicker": "LAST SLIDE", "headline": cta,
                 "body": handle},
            ],
        }
    return {
        "key": "short", "kind": "video", "name": "Short",
        "title": "Short", "width": 1080, "height": 1920, "fps": 30.0,
        "target_seconds": 30.0, "genre": "normal",
        "audio_rows": 2, "overlay_rows": 1,
        "row_names": {"1": "VOICE", "2": "MUSIC"},
        "captions": [
            {"text": title, "start": 0.0, "end": 2.0, "style": "title"},
            {"text": "Hook line here", "start": 2.0, "end": 4.5,
             "style": "caption"},
            {"text": subtitle, "start": 6.0, "end": 9.0,
             "style": "caption"},
            {"text": cta, "start": 25.0, "end": 29.0, "style": "lower"},
        ],
        "accent": accent, "handle": handle,
    }


def _starter_font(size, name=None):
    size = max(8, int(size))
    for candidate in (name, "segoeuib.ttf", "arialbd.ttf", "impact.ttf",
                      "DejaVuSans-Bold.ttf"):
        if not candidate:
            continue
        try:
            return ImageFont.truetype(candidate, size)
        except Exception:
            continue
    return ImageFont.load_default()


def _fit_text(draw, text, font, max_width, max_lines=2):
    words = str(text or "").split()
    if not words:
        return [""]
    lines = []
    line = words[0]
    for word in words[1:]:
        test = line + " " + word
        try:
            width = draw.textlength(test, font=font)
        except Exception:
            width = len(test) * font.size * 0.6
        if width <= max_width:
            line = test
        else:
            lines.append(line)
            line = word
    lines.append(line)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1].rstrip() + "…"
    return lines


def _colour_tuple(value, fallback):
    return tuple(_clean_colour(value, fallback))


def build_starter_picture(recipe, slide=None):
    """Draw one starter picture as an RGBA float array from 0 to 1."""
    recipe = recipe if isinstance(recipe, dict) else {}
    width = max(64, int(recipe.get("width", 1280)))
    height = max(64, int(recipe.get("height", 720)))
    background = _colour_tuple(recipe.get("background"), [15, 17, 24])
    accent = _colour_tuple(recipe.get("accent"), [250, 204, 21])
    primary = _colour_tuple(recipe.get("primary"), [37, 99, 235])
    font_name = recipe.get("font") or "segoeuib.ttf"
    slide = slide if isinstance(slide, dict) else {}
    kicker = str(slide.get("kicker") or recipe.get("kicker") or "").strip()
    headline = str(slide.get("headline") or recipe.get("headline") or
                   recipe.get("title") or "Your title").strip()
    body = str(slide.get("body") or recipe.get("body") or
               recipe.get("footer") or "").strip()
    handle = str(recipe.get("handle") or "").strip()
    image = Image.new("RGB", (width, height), background)
    draw = ImageDraw.Draw(image)
    # Accent band and a soft block of the primary colour.
    band = max(8, int(height * 0.018))
    draw.rectangle([0, height - band, width, height], fill=accent)
    draw.polygon([(int(width * 0.62), 0), (width, 0),
                  (width, int(height * 0.48))], fill=primary)
    margin = int(width * 0.07)
    if kicker:
        kfont = _starter_font(max(16, int(height * 0.040)), font_name)
        draw.text((margin, int(height * 0.10)), kicker.upper(),
                  font=kfont, fill=accent)
    base = int(height * (0.145 if height >= width else 0.17))
    hfont = _starter_font(max(28, base), font_name)
    lines = _fit_text(draw, headline, hfont, width - 2 * margin,
                      max_lines=3 if height >= width else 2)
    y = int(height * 0.30) if height > width else int(height * 0.20)
    for line in lines:
        draw.text((margin + 4, y + 5), line, font=hfont, fill=(0, 0, 0))
        draw.text((margin, y), line, font=hfont, fill=(255, 255, 255))
        y += int(base * 1.16)
    if body:
        bfont = _starter_font(max(16, int(height * 0.048)), font_name)
        blines = _fit_text(draw, body, bfont, width - 2 * margin, 3)
        y = max(y + int(height * 0.03), int(height * 0.68))
        for line in blines:
            draw.text((margin, y), line, font=bfont, fill=accent)
            y += int(height * 0.064)
    if handle:
        ffont = _starter_font(max(14, int(height * 0.036)), font_name)
        draw.text((margin, height - band - int(height * 0.075)), handle,
                  font=ffont, fill=(255, 255, 255))
    rgb = np.asarray(image, np.float32) / 255.0
    alpha = np.ones((height, width, 1), np.float32)
    return np.ascontiguousarray(np.concatenate([rgb, alpha], axis=2))


def build_carousel_slides(brand=None, profile=None):
    """The pictures of the carousel starter, one per slide."""
    recipe = starter_recipe("carousel", brand, profile)
    slides = []
    for index, slide in enumerate(recipe.get("slides") or [], start=1):
        picture = build_starter_picture(recipe, slide)
        slides.append({"name": "Carousel %d - %s"
                       % (index, str(slide.get("kicker") or "Slide").title()),
                       "width": recipe["width"], "height": recipe["height"],
                       "rgba": picture})
    return slides


# ---------------------------------------------------------------------------
# Talking-head helpers
# ---------------------------------------------------------------------------
def silence_ranges(data, rate, threshold_db=-40.0, min_silence=0.35, pad=0.08):
    """Find silent gaps in a sound, in seconds.

    Quiet blocks below threshold_db longer than min_silence are returned as
    (start, end) pairs. A little pad of sound stays on each side so words
    keep their full start and end. Leading and trailing silence is removed
    fully.
    """
    samples = np.asarray(data, dtype=np.float32)
    if samples.ndim > 1:
        samples = np.max(np.abs(samples), axis=1)
    else:
        samples = np.abs(samples)
    if samples.size == 0:
        return []
    rate = max(1, int(rate or 1))
    total = len(samples) / float(rate)
    block = max(1, int(round(rate * 0.02)))
    count = int(len(samples) // block)
    if count < 1:
        return []
    folded = samples[:count * block].reshape(count, block).astype(np.float64)
    rms = np.sqrt(np.mean(folded ** 2, axis=1)) + 1e-12
    db = 20.0 * np.log10(rms)
    quiet = db <= float(threshold_db)
    step = block / float(rate)
    need = max(1, int(math.ceil(max(0.0, float(min_silence)) / step)))
    found = []
    i = 0
    while i < count:
        if not quiet[i]:
            i += 1
            continue
        j = i
        while j < count and quiet[j]:
            j += 1
        if j - i >= need:
            start = 0.0 if i == 0 else min(total, i * step + max(0.0, float(pad)))
            end = total if j >= count else max(start, j * step - max(0.0, float(pad)))
            if end - start >= 0.05:
                found.append((start, end))
        i = j
    merged = []
    for start, end in found:
        if merged and start <= merged[-1][1] + 0.03:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def scene_cut_positions(frames, threshold=0.28):
    """Indexes where a new shot starts, judged by frame-to-frame change."""
    cuts = []
    previous = None
    for index, frame in enumerate(frames or []):
        arr = np.asarray(frame, dtype=np.float32)
        if arr.ndim == 3:
            arr = arr.mean(axis=2)
        if arr.ndim != 2 or arr.size == 0:
            previous = None
            continue
        if float(arr.max()) > 1.5:
            arr = arr / 255.0
        if previous is not None and previous.shape == arr.shape:
            change = float(np.mean(np.abs(arr - previous)))
            if change >= float(threshold):
                cuts.append(index)
        previous = arr
    return cuts


_face_cascade_cache = {"tried": False, "cascade": None}


def _face_cascade():
    """Load the OpenCV frontal-face detector once, or return None."""
    if _face_cascade_cache["tried"]:
        return _face_cascade_cache["cascade"]
    _face_cascade_cache["tried"] = True
    cascade = None
    try:
        import cv2
        path = os.path.join(cv2.data.haarcascades,
                            "haarcascade_frontalface_default.xml")
        loaded = cv2.CascadeClassifier(path)
        if loaded is not None and not loaded.empty():
            cascade = loaded
    except Exception:
        cascade = None
    _face_cascade_cache["cascade"] = cascade
    return cascade


def _face_focus_x(frame):
    """The horizontal center of the largest face, or None."""
    cascade = _face_cascade()
    if cascade is None:
        return None
    try:
        import cv2
        arr = np.asarray(frame)
        if arr.ndim == 3 and arr.shape[2] >= 3:
            rgb = arr[:, :, :3]
            if rgb.dtype != np.uint8:
                data = rgb.astype(np.float32)
                if float(data.max()) <= 1.5:
                    data = data * 255.0
                rgb = np.clip(data, 0, 255).astype(np.uint8)
            gray = cv2.cvtColor(np.ascontiguousarray(rgb), cv2.COLOR_RGB2GRAY)
        elif arr.ndim == 2:
            gray = arr
            if gray.dtype != np.uint8:
                data = gray.astype(np.float32)
                if float(data.max()) <= 1.5:
                    data = data * 255.0
                gray = np.clip(data, 0, 255).astype(np.uint8)
        else:
            return None
        height, width = gray.shape[:2]
        if width < 20 or height < 20:
            return None
        side = max(20, int(min(width, height) * 0.08))
        faces = cascade.detectMultiScale(gray, scaleFactor=1.1,
                                         minNeighbors=5, minSize=(side, side))
        if faces is None or len(faces) == 0:
            return None
        best = max(faces, key=lambda row: int(row[2]) * int(row[3]))
        x, _y, face_w, _face_h = [float(value) for value in best]
        return max(0.05, min(0.95, (x + face_w / 2.0) / float(width)))
    except Exception:
        return None


def estimate_subject_x(frame):
    """Estimate where the speaker is across a frame, from 0 (left) to 1 (right).

    OpenCV face detection is tried first. Warm skin-like tones are used next.
    If none are found, the most detailed part of the picture is used. A plain
    frame gives 0.5.
    """
    face_x = _face_focus_x(frame)
    if face_x is not None:
        return max(0.05, min(0.95, float(face_x)))
    arr = np.asarray(frame)
    if arr.ndim != 3 or arr.shape[2] < 3 or arr.size == 0:
        return 0.5
    rgb = arr[:, :, :3].astype(np.float32)
    if float(rgb.max()) > 1.5:
        rgb = rgb / 255.0
    width = rgb.shape[1]
    if width < 2:
        return 0.5
    red, green, blue = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
    high = rgb.max(axis=2)
    low = rgb.min(axis=2)
    skin = ((red > 0.25) & (green > 0.12) & (blue > 0.05)
            & (red > green) & (green > blue * 0.85)
            & ((red - green) > 0.04) & ((high - low) > 0.08))
    if float(skin.mean()) >= 0.004:
        columns = skin.astype(np.float32).sum(axis=0)
        size = max(1, int(round(width * 0.02)))
        columns = np.convolve(columns, np.ones(size, np.float32) / size,
                              mode="same")
        total = float(columns.sum())
        if total > 0.0:
            xs = np.arange(width, dtype=np.float32) + 0.5
            point = float((columns * xs).sum() / total) / float(width)
            return max(0.05, min(0.95, point))
    gray = 0.299 * red + 0.587 * green + 0.114 * blue
    columns = gray.std(axis=0)
    total = float(columns.sum())
    if total > 1e-5:
        xs = np.arange(width, dtype=np.float32) + 0.5
        point = float((columns * xs).sum() / total) / float(width)
        return max(0.05, min(0.95, point))
    return 0.5


# ---------------------------------------------------------------------------
# Dialogs
# ---------------------------------------------------------------------------
if Qt is not None:
    def _rgb_hex(colour):
        r, g, b = _colour_tuple(colour, [0, 0, 0])
        return "#%02x%02x%02x" % (r, g, b)

    class ChannelProfilesDialog(QDialog):
        """Manage one profile for each channel: look, size and export folder."""

        def __init__(self, profiles_data, parent=None):
            super().__init__(parent)
            self.setWindowTitle("Channel Profiles")
            self.setMinimumWidth(860)
            self.data = normalise_profiles(profiles_data)
            self._loading = False
            root = QVBoxLayout(self)
            note = QLabel(
                "Each channel keeps its own name, handle, colours, font, "
                "logo, default video size and export folder. Switch profiles "
                "and every template, caption, thumbnail and export uses that "
                "channel's look.")
            note.setWordWrap(True)
            note.setStyleSheet("color: #a1a1aa;")
            root.addWidget(note)

            body = QHBoxLayout()
            left = QVBoxLayout()
            self.list_profiles = QListWidget()
            self.list_profiles.setFixedWidth(210)
            self.list_profiles.currentRowChanged.connect(self._row_changed)
            left.addWidget(QLabel("Channels"))
            left.addWidget(self.list_profiles, 1)
            row = QHBoxLayout()
            self.btn_new = QPushButton("New Channel")
            self.btn_new.clicked.connect(self._new_profile)
            self.btn_delete = QPushButton("Delete")
            self.btn_delete.clicked.connect(self._delete_profile)
            row.addWidget(self.btn_new)
            row.addWidget(self.btn_delete)
            left.addLayout(row)
            self.btn_active = QPushButton("Make This the Active Channel")
            self.btn_active.clicked.connect(self._make_active)
            left.addWidget(self.btn_active)
            body.addLayout(left)

            form_box = QGroupBox("CHANNEL")
            form = QFormLayout(form_box)
            self.edit_name = QLineEdit()
            self.edit_studio = QLineEdit()
            self.edit_handle = QLineEdit()
            self.edit_tagline = QLineEdit()
            self.edit_website = QLineEdit()
            form.addRow("Profile name:", self.edit_name)
            form.addRow("Studio name:", self.edit_studio)
            form.addRow("Handle:", self.edit_handle)
            form.addRow("Tagline:", self.edit_tagline)
            form.addRow("Website:", self.edit_website)
            self.hex_edits = {}
            self._colour_values = {}
            for key, label in (("primary", "Primary colour"),
                               ("accent", "Accent colour"),
                               ("background", "Background colour")):
                line = QHBoxLayout()
                edit = QLineEdit()
                edit.setFixedWidth(96)
                edit.setMaxLength(7)
                edit.textEdited.connect(
                    lambda text, k=key: self._hex_typed(k, text))
                btn = QPushButton("Pick...")
                btn.clicked.connect(lambda checked=False, k=key: self._pick_colour(k))
                line.addWidget(btn)
                line.addWidget(edit)
                line.addStretch(1)
                form.addRow(label + ":", line)
                self.hex_edits[key] = edit
            self.combo_font = QComboBox()
            self.combo_font.addItems(list(PROFILE_FONTS))
            form.addRow("Font:", self.combo_font)
            self.combo_size = QComboBox()
            for label, w, h in PROFILE_SIZE_CHOICES:
                self.combo_size.addItem(label, (w, h))
            form.addRow("Default video size:", self.combo_size)
            logo_row = QHBoxLayout()
            self.edit_logo = QLineEdit()
            btn_logo = QPushButton("Browse...")
            btn_logo.clicked.connect(self._pick_logo)
            logo_row.addWidget(self.edit_logo, 1)
            logo_row.addWidget(btn_logo)
            form.addRow("Logo:", logo_row)
            folder_row = QHBoxLayout()
            self.edit_folder = QLineEdit()
            self.edit_folder.setPlaceholderText("Default export folder")
            btn_folder = QPushButton("Browse...")
            btn_folder.clicked.connect(self._pick_folder)
            folder_row.addWidget(self.edit_folder, 1)
            folder_row.addWidget(btn_folder)
            form.addRow("Export folder:", folder_row)
            body.addWidget(form_box, 1)
            root.addLayout(body)

            self.lbl_active = QLabel("")
            self.lbl_active.setStyleSheet("color: #facc15;")
            root.addWidget(self.lbl_active)
            buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                       QDialogButtonBox.StandardButton.Cancel)
            buttons.accepted.connect(self._accept)
            buttons.rejected.connect(self.reject)
            root.addWidget(buttons)
            self._reload_list(self.data["active"])

        def _reload_list(self, select=0):
            self._loading = True
            self.list_profiles.clear()
            for index, profile in enumerate(self.data["profiles"]):
                mark = "  (active)" if index == self.data["active"] else ""
                self.list_profiles.addItem(
                    QListWidgetItem(str(profile.get("name") or "Channel")
                                    + mark))
            self._loading = False
            select = max(0, min(int(select), len(self.data["profiles"]) - 1))
            self.list_profiles.setCurrentRow(select)
            self._load_profile(select)

        def _row_changed(self, row):
            if self._loading or row < 0:
                return
            self._store_current()
            self._load_profile(row)

        def _current_row(self):
            return max(0, self.list_profiles.currentRow())

        def _store_current(self):
            row = self._current_row()
            if row >= len(self.data["profiles"]):
                return
            profile = self.data["profiles"][row]
            profile["name"] = self.edit_name.text().strip() or "Channel"
            profile["studio"] = self.edit_studio.text().strip()
            profile["handle"] = self.edit_handle.text().strip()
            profile["tagline"] = self.edit_tagline.text().strip()
            profile["website"] = self.edit_website.text().strip()
            for key in ("primary", "accent", "background"):
                profile[key] = _clean_colour(
                    self.hex_edits[key].text(), profile.get(key))
            profile["font"] = self.combo_font.currentText() or \
                DEFAULT_PROFILE["font"]
            pair = self.combo_size.currentData() or (1080, 1920)
            profile["width"], profile["height"] = int(pair[0]), int(pair[1])
            profile["logo"] = self.edit_logo.text().strip()
            profile["export_folder"] = self.edit_folder.text().strip()

        def _load_profile(self, row):
            if not (0 <= row < len(self.data["profiles"])):
                return
            self._loading = True
            profile = normalise_profile(self.data["profiles"][row])
            self.edit_name.setText(profile["name"])
            self.edit_studio.setText(profile["studio"])
            self.edit_handle.setText(profile["handle"])
            self.edit_tagline.setText(profile["tagline"])
            self.edit_website.setText(profile["website"])
            for key in ("primary", "accent", "background"):
                self.hex_edits[key].setText(_rgb_hex(profile[key]))
            index = self.combo_font.findText(profile["font"])
            self.combo_font.setCurrentIndex(max(0, index))
            index = self.combo_size.findData((int(profile["width"]),
                                              int(profile["height"])))
            if index < 0:
                self.combo_size.addItem(
                    "Custom (%d x %d)" % (profile["width"], profile["height"]),
                    (int(profile["width"]), int(profile["height"])))
                index = self.combo_size.count() - 1
            self.combo_size.setCurrentIndex(index)
            self.edit_logo.setText(profile["logo"])
            self.edit_folder.setText(profile["export_folder"])
            active = row == self.data["active"]
            self.btn_active.setEnabled(not active)
            self.lbl_active.setText(
                "This channel is active. Its look is in use now." if active
                else "Press the button to switch every studio to this channel.")
            self.btn_delete.setEnabled(len(self.data["profiles"]) > 1)
            self._loading = False

        def _hex_typed(self, key, text):
            if self._loading:
                return
            self._colour_values[key] = _clean_colour(
                text, self._colour_values.get(key, [0, 0, 0]))

        def _pick_colour(self, key):
            current = _rgb_hex(self._colour_values.get(key))
            chosen = QColorDialog.getColor(QColor(current), self,
                                           "Pick a colour")
            if chosen.isValid():
                self.hex_edits[key].setText(chosen.name())
                self._colour_values[key] = [chosen.red(), chosen.green(),
                                            chosen.blue()]

        def _pick_logo(self):
            path, _ = QFileDialog.getOpenFileName(
                self, "Choose a logo", "",
                "Pictures (*.png *.jpg *.jpeg *.webp *.bmp);;All Files (*)")
            if path:
                self.edit_logo.setText(path)

        def _pick_folder(self):
            folder = QFileDialog.getExistingDirectory(
                self, "Choose the default export folder",
                self.edit_folder.text().strip() or os.path.expanduser("~"))
            if folder:
                self.edit_folder.setText(folder)

        def _new_profile(self):
            self._store_current()
            used = {p.get("key") for p in self.data["profiles"]}
            name = "Channel %d" % (len(self.data["profiles"]) + 1)
            new = normalise_profile(dict(DEFAULT_PROFILE, name=name,
                                         key=profile_key(name, used)))
            self.data["profiles"].append(new)
            self._reload_list(len(self.data["profiles"]) - 1)
            self.edit_name.setFocus()
            self.edit_name.selectAll()

        def _delete_profile(self):
            if len(self.data["profiles"]) <= 1:
                return
            row = self._current_row()
            self.data, _ok = delete_profile(self.data, row)
            self._reload_list(self.data["active"])

        def _make_active(self):
            self._store_current()
            row = self._current_row()
            if 0 <= row < len(self.data["profiles"]):
                self.data["active"] = row
                self._reload_list(row)

        def _accept(self):
            self._store_current()
            self.data = normalise_profiles(self.data)
            self.accept()

        def values(self):
            self._store_current()
            return normalise_profiles(self.data)

    class SoundEffectsDialog(QDialog):
        """Pick one of the built-in sound effects and where to put it."""

        def __init__(self, parent=None, rate=44100):
            super().__init__(parent)
            self.setWindowTitle("Sound Effects")
            self.setMinimumWidth(420)
            self.rate = int(rate or 44100)
            self.choice = ("whoosh", "current")
            layout = QVBoxLayout(self)
            note = QLabel(
                "A small built-in pack: whooshes, clicks, pops, risers and "
                "chimes. Insert one at the playhead of this tab, or open it "
                "in a new sound tab.")
            note.setWordWrap(True)
            note.setStyleSheet("color: #a1a1aa;")
            layout.addWidget(note)
            form = QFormLayout()
            self.combo_effect = QComboBox()
            for label, key in sound_effect_names():
                self.combo_effect.addItem(label, key)
            form.addRow("Effect:", self.combo_effect)
            layout.addLayout(form)
            self.lbl_preview = QLabel("")
            self.lbl_preview.setStyleSheet("color: #a1a1aa;")
            layout.addWidget(self.lbl_preview)
            self.combo_effect.currentIndexChanged.connect(self._preview)
            buttons = QDialogButtonBox()
            btn_here = buttons.addButton(
                "Insert at Playhead", QDialogButtonBox.ButtonRole.AcceptRole)
            btn_here.setObjectName("primary")
            btn_new = buttons.addButton(
                "Open in New Tab", QDialogButtonBox.ButtonRole.AcceptRole)
            buttons.addButton("Cancel", QDialogButtonBox.ButtonRole.RejectRole)
            btn_here.clicked.connect(lambda: self._choose("current"))
            btn_new.clicked.connect(lambda: self._choose("new"))
            buttons.rejected.connect(self.reject)
            layout.addWidget(buttons)
            self._preview()

        def _preview(self, *_args):
            self.lbl_preview.setText(
                "A short, ready-made stereo sound. No extra files are needed.")

        def _choose(self, target):
            self.choice = (str(self.combo_effect.currentData() or "whoosh"),
                           target)
            self.accept()

        def values(self):
            key = str(self.combo_effect.currentData() or "whoosh")
            return {"key": key, "target": self.choice[1]}

    class PublishChecklistDialog(QDialog):
        """Shows the checks to do before an export."""

        def __init__(self, report, parent=None):
            super().__init__(parent)
            self.setWindowTitle("Publish Checklist")
            self.setMinimumWidth(540)
            self.report = report if isinstance(report, dict) else {}
            layout = QVBoxLayout(self)
            head = QLabel(
                "Ready to publish." if self.report.get("ready")
                else "Fix the items marked No before you publish.")
            head.setStyleSheet(
                "font-weight: bold; color: %s;"
                % ("#4ade80" if self.report.get("ready") else "#facc15"))
            layout.addWidget(head)
            for item in self.report.get("items") or []:
                line = QLabel(("YES  " if item.get("ok") else "NO   ")
                              + str(item.get("label"))
                              + " — " + str(item.get("detail")))
                line.setWordWrap(True)
                line.setStyleSheet(
                    "color: %s;" % ("#d4d4d8" if item.get("ok")
                                    else "#fca5a5"))
                layout.addWidget(line)
            buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
            buttons.rejected.connect(self.reject)
            buttons.accepted.connect(self.accept)
            layout.addWidget(buttons)
