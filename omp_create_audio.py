"""A music studio for OmniPixel Studio.

Four tracks (up to eight), a step grid, 33 sounds in five families and five
drum kits, plus note lengths, chords, swing, reverb and delay. Every sound
plays real sampled notes from the GeneralUser GS sound bank that comes with
the app (in assets/soundfonts). When that file is missing, a small built-in
synthesiser makes the same sounds.

The module does not import the main program.
"""

import concurrent.futures
import io
import math
import os
import random
import threading
import wave
from collections import OrderedDict

import numpy as np

import omp_audio_formats as audio_formats

try:
    from omp_support import atomic_json_dump as _atomic_json_dump
except Exception:  # a source copy without omp_support still saves
    def _atomic_json_dump(path, data, indent=2):
        import json as _json
        with open(path, "w", encoding="utf-8") as _handle:
            _json.dump(data, _handle, indent=indent)
        return path


# Sample banks that the user has loaded, by the name shown in the track.
SAMPLE_BANKS = {}

# Rendered SoundFont notes, shared by every render of a song sample.
# The same note, length, touch and hold gives the same samples, and the filter
# and envelope work is the slow part of a song render. The cache is bounded by
# bytes, so a long session cannot fill the memory. A cached array is read-only.
NOTE_CACHE_BYTES = 128 * 1024 * 1024
_REVERB_IR_CACHE = {}
_DRUM_CACHE = {}
_DRUM_CACHE_LIMIT = 64
# Tracks render side by side. A test can force one at a time.
PARALLEL_TRACKS = {"on": True}


class _NoteCache:
    """Least-recently-used cache of rendered note arrays, in a byte budget."""

    def __init__(self, limit):
        self.limit = int(limit)
        self._items = OrderedDict()
        self._bytes = 0
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    def clear(self):
        with self._lock:
            self._items.clear()
            self._bytes = 0

    def size_bytes(self):
        with self._lock:
            return self._bytes

    def get(self, key):
        with self._lock:
            item = self._items.get(key)
            if item is None:
                self.misses += 1
                return None
            self._items.move_to_end(key)
            self.hits += 1
            return item[1]

    def put(self, key, owner, value):
        size = int(getattr(value, "nbytes", 0))
        if size > self.limit:
            return
        with self._lock:
            old = self._items.pop(key, None)
            if old is not None:
                self._bytes -= int(getattr(old[1], "nbytes", 0))
            self._items[key] = (owner, value)
            self._bytes += size
            while self._bytes > self.limit and self._items:
                _key, dropped = self._items.popitem(last=False)
                self._bytes -= int(getattr(dropped[1], "nbytes", 0))


_NOTE_CACHE = _NoteCache(NOTE_CACHE_BYTES)


def clear_note_cache():
    """Forget every rendered note. Used by tests and by a sound reload."""
    _NOTE_CACHE.clear()
    _REVERB_IR_CACHE.clear()
    _DRUM_CACHE.clear()


def _bank_note(bank, midi, count, rate, velocity=1.0, hold=None, stereo=True):
    """One SoundFont note, from the cache when the same note was made before.

    The returned array belongs to the cache and must only be read. The caller
    mixes it with bus[start:start + count] += voice * gain, which reads it.
    """
    key = (id(bank), int(midi), int(count), int(rate), float(velocity),
           None if hold is None else int(hold), bool(stereo))
    cached = _NOTE_CACHE.get(key)
    if cached is not None:
        return cached
    voice = bank.note(midi, count, rate, velocity, hold=hold, stereo=stereo)
    _NOTE_CACHE.put(key, bank, voice)
    return voice


def load_sample_bank(path):
    """Load a SoundFont or SFZ file and keep it for this session."""
    bank = audio_formats.read_bank(path)
    ext = os.path.splitext(str(path))[1].lower()
    label = ("SF2: " if ext == ".sf2" else "SFZ: ") + bank.label
    SAMPLE_BANKS[label] = bank
    return label, bank


def song_to_dict(spec):
    """A song spec that JSON can hold."""
    out = {key: value for key, value in spec.items() if key != "tracks"}
    tracks = []
    for track in spec.get("tracks", []):
        entry = {key: value for key, value in track.items()
                 if key not in ("notes", "drums")}
        entry["notes"] = [list(note) for note in track.get("notes") or []]
        entry["drums"] = [list(hit) for hit in track.get("drums") or []]
        tracks.append(entry)
    out["tracks"] = tracks
    return out


def save_song(path, spec, name=""):
    values = {"kind": "omnipixel-song", "version": 1, "name": name,
              "song": song_to_dict(spec)}
    _atomic_json_dump(path, values, indent=2)
    return path


def load_song(path):
    import json
    with open(path, "r", encoding="utf-8") as handle:
        values = json.load(handle)
    if values.get("kind") != "omnipixel-song":
        raise RuntimeError("This file is not a Music Studio sample.")
    spec = values.get("song") or {}
    for track in spec.get("tracks", []):
        track["notes"] = [tuple(note) for note in track.get("notes") or []]
        track["drums"] = [tuple(hit) for hit in track.get("drums") or []]
        sample = track.get("sample")
        name = track.get("instrument", "")
        if sample and name not in SAMPLE_BANKS and os.path.isfile(sample):
            try:
                label, _bank = load_sample_bank(sample)
                track["instrument"] = label
            except Exception:
                pass
    return spec


def render_stems(spec, folder, rate=44100):
    """One WAV file for each track. Returns the paths."""
    os.makedirs(folder, exist_ok=True)
    paths = []
    for index, track in enumerate(spec.get("tracks") or []):
        single = dict(spec)
        single["tracks"] = [track]
        single["drums"] = []
        # A stem stays dry: no loudness aim, glue or width, so the parts
        # keep their balance and another program can mix them again.
        single["loudness"] = None
        single["glue"] = 0.0
        single["width"] = 1.0
        data, actual = render_song(single, rate)
        safe = "".join(ch if ch.isalnum() or ch in " -_" else "_"
                       for ch in str(track.get("name") or
                                     track.get("instrument") or "Track")).strip()
        path = os.path.join(folder, "%02d_%s.wav" % (index + 1, safe or "Track"))
        audio_formats.write_pcm_wav(path, data, actual, bit_depth=24)
        paths.append(path)
    return paths


TRACK_NAMES = ["Lead", "Bass", "Chords", "Drums"]
MAX_TRACKS = 8
STEPS_PER_BAR = 8
SEMITONES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
DRUM_NAMES = ["Kick", "Snare", "Closed hat", "Clap", "Open hat", "Tom",
              "Rim", "Crash"]
DRUM_KITS = ["Noise drums", "Acoustic kit", "Electro kit", "Hip hop kit",
             "808 kit", "Room kit", "Power kit", "Jazz kit", "Brush kit",
             "Orchestral kit", "SFX kit", "Standard 3 kit", "CM-64 kit"]
INSTRUMENT_GROUPS = [
    ("Leads", ["Square lead", "Saw lead", "Pulse lead", "Sine lead",
               "Triangle lead", "Whistle lead", "Organ lead"]),
    ("Basses", ["Saw bass", "Sine bass", "Square bass", "Sub bass",
                "Acid bass", "Pluck bass"]),
    ("Keys and bells", ["Electric piano", "Bell", "Music box", "Marimba",
                        "Harpsichord", "Celesta"]),
    ("Pads and strings", ["Warm pad", "Choir pad", "String ensemble",
                         "Organ pad", "Glass pad"]),
    ("Plucks and guitars", ["Pluck", "Nylon guitar", "Steel guitar", "Harp"]),
    ("Pianos and organs", ["Grand Piano", "Bright Grand Piano",
                           "Honky-Tonk Piano", "Electric Grand Piano",
                           "Tonewheel Organ", "Percussive Organ",
                           "Pipe Organ", "Reed Organ", "Accordion",
                           "Harmonica"]),
    ("Orchestral", ["Violin", "Viola", "Cello", "Double Bass",
                    "Tremolo Strings", "Orchestra Hit", "Timpani",
                    "Trumpet", "Trombone", "Tuba", "Muted Trumpet",
                    "French Horns", "Brass Section", "Soprano Sax",
                    "Alto Sax", "Tenor Sax", "Baritone Sax", "Oboe",
                    "English Horn", "Bassoon", "Clarinet", "Piccolo",
                    "Flute", "Recorder", "Pan Flute", "Shakuhachi",
                    "Ocarina"]),
    ("Guitars and folk", ["Jazz Guitar", "Clean Guitar", "Muted Guitar",
                          "Overdrive Guitar", "Distortion Guitar",
                          "12-String Guitar", "Hawaiian Guitar",
                          "Mandolin", "Ukulele", "Banjo", "Sitar", "Koto",
                          "Kalimba", "Steel Drums", "Fiddle", "Bagpipes"]),
    ("Synth and bass", ["Acoustic Bass", "Finger Bass", "Slap Bass 1",
                        "Fretless Bass", "Synth Strings 1",
                        "Synth Brass 1", "Polysynth", "Charang",
                        "Chiffer Lead", "5th Saw Wave", "Bass & Lead"]),
    ("Voices and pads", ["Concert Choir", "Synth Voice", "Space Voice",
                         "Crystal", "Halo Pad", "Sweep Pad", "Metal Pad",
                         "Atmosphere", "Soundtrack"]),
    ("Mallets and bells", ["Vibraphone", "Glockenspiel", "Xylophone",
                           "Dulcimer", "Tinker Bell"]),
    ("Drum kits", DRUM_KITS),
]
INSTRUMENTS = [name for _family, names in INSTRUMENT_GROUPS for name in names]


def is_drum_sound(name):
    """True for a drum kit name."""
    return name in DRUM_KITS


# ---------------------------------------------------------------------------
# Real instrument samples
# ---------------------------------------------------------------------------

SOUNDFONT_FILE = "GeneralUser-GS.sf2"
SOUNDFONT_CREDIT = ("GeneralUser GS v2.0.3 by S. Christian Collins, "
                    "GeneralUser GS License v2.0")
# The studio sound and the real instrument that plays it.
INSTRUMENT_SOUNDFONTS = {
    "Square lead": "Square Lead",
    "Saw lead": "Saw Lead",
    "Pulse lead": "Square Lead 2",
    "Sine lead": "Sine Wave",
    "Triangle lead": "Synth Calliope",
    "Whistle lead": "Whistle",
    "Organ lead": "Rock Organ",
    "Saw bass": "Mean Saw Bass",
    "Sine bass": "Synth Bass 2",
    "Square bass": "Synth Bass 1",
    "Sub bass": "Sine Wave",
    "Acid bass": "Acid Bass",
    "Pluck bass": "Pick Bass",
    "Electric piano": "Tine Electric Piano",
    "Bell": "Tubular Bells",
    "Music box": "Music Box",
    "Marimba": "Marimba",
    "Harpsichord": "Harpsichord",
    "Celesta": "Celeste",
    "Warm pad": "Warm Pad",
    "Choir pad": "Voice Oohs",
    "String ensemble": "Fast Strings",
    "Organ pad": "Reed Organ",
    "Glass pad": "Bowed Glass",
    "Pluck": "Pizzicato Strings",
    "Nylon guitar": "Nylon Guitar",
    "Steel guitar": "Steel Guitar",
    "Harp": "Orchestral Harp",
    "Pluck lead": "Funk Guitar",
}
KIT_SOUNDFONTS = {
    "Noise drums": "Standard 1",
    "Acoustic kit": "Standard 2",
    "Electro kit": "Electronic",
    "Hip hop kit": "Dance",
    "808 kit": "808/909",
    "Room kit": "Room",
    "Power kit": "Power",
    "Jazz kit": "Jazz",
    "Brush kit": "Brush",
    "Orchestral kit": "Orchestral",
    "SFX kit": "SFX",
    "Standard 3 kit": "Standard 3",
    "CM-64 kit": "CM-64/32L",
}
# A real instrument whose studio name is the preset name plays itself.
for _family, _names in INSTRUMENT_GROUPS:
    for _name in _names:
        if _name not in DRUM_KITS:
            INSTRUMENT_SOUNDFONTS.setdefault(_name, _name)
_BUILTIN_BANK = None
_BUILTIN_BANK_READ = False
_BUILTIN_BANK_TRIES = 0
_SOUNDFONT_LEVELS = {}
SOUNDFONT_TARGET = 0.5
# A test can pin the instrument set: off means the built-in synth only.
SOUNDFONT_ON = {"on": True}


def bundled_soundfont_path():
    """The file with the real instruments that come with the app."""
    try:
        import sys
        here = os.path.dirname(os.path.abspath(__file__))
        roots = [getattr(sys, "_MEIPASS", "") or "", here,
                 os.path.dirname(here)]
    except Exception:
        roots = [os.path.dirname(os.path.abspath(__file__))]
    for root in roots:
        if not root:
            continue
        path = os.path.join(root, "assets", "soundfonts", SOUNDFONT_FILE)
        if os.path.isfile(path):
            return path
    return ""


def builtin_bank():
    """Every preset of the sound bank that comes with the app, or None.

    A read can fail once when the memory is full or the file is busy. The
    next sound tries again, up to three times, then the app stays with the
    built-in synth for the rest of the session.
    """
    global _BUILTIN_BANK, _BUILTIN_BANK_READ, _BUILTIN_BANK_TRIES
    if not SOUNDFONT_ON["on"]:
        return None
    if _BUILTIN_BANK is not None:
        return _BUILTIN_BANK
    if _BUILTIN_BANK_READ:
        return None
    path = bundled_soundfont_path()
    if not path:
        _BUILTIN_BANK_READ = True
        return None
    _BUILTIN_BANK_TRIES += 1
    try:
        _BUILTIN_BANK = audio_formats.read_soundfont(path)
        # A new bank has its own zones, so the levels of the old one do not
        # apply to it.
        _SOUNDFONT_LEVELS.clear()
    except Exception:
        _BUILTIN_BANK = None
        if _BUILTIN_BANK_TRIES >= 3:
            _BUILTIN_BANK_READ = True
        return None
    _BUILTIN_BANK_READ = True
    return _BUILTIN_BANK


def soundfont_preset(name):
    """The real instrument that plays a studio sound or a drum kit."""
    banks = builtin_bank()
    if not banks:
        return None
    label = (KIT_SOUNDFONTS.get(name) if is_drum_sound(name)
             else INSTRUMENT_SOUNDFONTS.get(name))
    bank = banks.get(label) if label else None
    if bank is None:
        return None
    if label not in _SOUNDFONT_LEVELS:
        # The presets arrive at very different levels. Give each one the
        # same peak for a test note, so a new sound is not far louder or
        # softer than the last one.
        probe = 36 if is_drum_sound(name) else 60
        voice = bank.note(probe, 22050, 44100, 1.0)
        peak = float(np.max(np.abs(voice))) if len(voice) else 0.0
        scale = SOUNDFONT_TARGET / peak if peak > 1e-4 else 1.0
        for zone in bank.zones:
            zone["gain"] = float(zone.get("gain", 1.0)) * scale
        _SOUNDFONT_LEVELS[label] = scale
    return bank


def note_name(midi):
    midi = int(midi)
    return "%s%d" % (SEMITONES[midi % 12], midi // 12 - 1)


def midi_hz(midi):
    return 440.0 * (2.0 ** ((float(midi) - 69.0) / 12.0))


def _number(value, default=0.0):
    """A float from anything, or the default."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def _clamp(value, low, high):
    return max(float(low), min(float(high), float(value)))


def _envelope(count, rate, attack=0.008, decay=0.08, sustain=0.65,
              release=0.10):
    """A short ADSR shape for one note."""
    count = max(1, int(count))
    attack_n = max(1, int(attack * rate))
    decay_n = max(1, int(decay * rate))
    release_n = max(1, int(release * rate))
    total = attack_n + decay_n + release_n
    if total > count:
        scale = count / float(total)
        attack_n = max(1, int(attack_n * scale))
        decay_n = max(1, int(decay_n * scale))
        release_n = max(1, count - attack_n - decay_n)
    hold = max(0, count - attack_n - decay_n - release_n)
    shape = np.ones(count, np.float32)
    if attack_n:
        shape[:attack_n] = np.linspace(0.0, 1.0, attack_n, endpoint=False)
    start = attack_n
    if decay_n:
        shape[start:start + decay_n] = np.linspace(1.0, sustain, decay_n,
                                                   endpoint=False)
    start += decay_n
    shape[start:start + hold] = sustain
    start += hold
    end = min(count, start + release_n)
    if end > start:
        shape[start:end] = np.linspace(sustain, 0.0, end - start,
                                       endpoint=True)
    if end < count:
        shape[end:] = 0.0
    return shape


def _soften(data, cutoff, rate):
    """A gentle low pass: dull the top end of a sound."""
    cutoff = float(cutoff)
    if cutoff >= 15000.0 or not len(data):
        return data
    tau = 1.0 / (2.0 * math.pi * max(60.0, cutoff))
    length = int(min(len(data) // 3 + 1, max(2, tau * rate * 3.0)))
    if length < 2:
        return data
    t = np.arange(length, dtype=np.float32) / float(rate)
    kernel = np.exp(-t / tau).astype(np.float32)
    kernel /= max(1e-6, float(kernel.sum()))
    data = np.asarray(data, np.float32)
    if len(data) * len(kernel) <= 200_000:
        return np.convolve(data, kernel, mode="same").astype(np.float32)
    # A long sound and a long kernel: one FFT is far quicker than the direct
    # sum. The result is the same convolution, centred the same way.
    size = len(data) + len(kernel) - 1
    nfft = 1 << max(4, int(size - 1).bit_length())
    full = np.fft.irfft(np.fft.rfft(data, nfft) * np.fft.rfft(kernel, nfft),
                        nfft)[:size]
    start = (len(kernel) - 1) // 2
    return full[start:start + len(data)].astype(np.float32)


def _bright(data, cutoff, rate):
    """A bright copy of a sound: the low part taken away."""
    return (np.asarray(data, np.float32) - _soften(data, cutoff, rate)
            ).astype(np.float32)


def _waveshape(kind, x, duty=0.5):
    cycle = np.mod(x / (2.0 * math.pi), 1.0)
    if kind == "square":
        return np.sign(np.sin(x)).astype(np.float32)
    if kind == "pulse":
        shape = np.where(cycle < float(duty), 1.0, -1.0).astype(np.float32)
        return (shape - float(shape.mean())).astype(np.float32)
    if kind == "saw":
        return (2.0 * cycle - 1.0).astype(np.float32)
    if kind == "triangle":
        return (2.0 * np.abs(2.0 * cycle - 1.0) - 1.0).astype(np.float32)
    if kind == "organ":
        return (0.60 * np.sin(x) + 0.25 * np.sin(2.0 * x) +
                0.12 * np.sin(3.0 * x) + 0.06 * np.sin(4.0 * x)
                ).astype(np.float32)
    return np.sin(x).astype(np.float32)


def _smooth_wave(kind, frequency, count, rate, phase=0.0, vibrato=0.0,
                 detune=0.0, duty=0.5):
    """A wave with an optional wobble and two detuned copies."""
    t = np.arange(count, dtype=np.float32) / float(rate)
    base = 2.0 * math.pi * float(frequency) * t + float(phase) * 2.0 * math.pi
    if vibrato:
        base = base - (float(frequency) * (float(vibrato) / 1200.0) / 5.5) * \
            np.cos(2.0 * math.pi * 5.5 * t)
    offsets = (-float(detune), 0.0, float(detune)) if detune else (0.0,)
    total = np.zeros(count, np.float32)
    for offset in offsets:
        x = base * (2.0 ** (float(offset) / 1200.0))
        total += _waveshape(kind, x, duty)
    if len(offsets) > 1:
        total *= 1.0 / math.sqrt(float(len(offsets)))
    return total.astype(np.float32)


def _fm(frequency, count, rate, phase=0.0, ratio=2.0, index=2.0,
        mod_decay=6.0):
    """Two-operator FM: the sound of bells, electric pianos and glass."""
    t = np.arange(count, dtype=np.float32) / float(rate)
    mod = (float(index) * np.exp(-t * float(mod_decay)) *
           np.sin(2.0 * math.pi * float(frequency) * float(ratio) * t +
                  float(phase) * 2.0 * math.pi))
    return np.sin(2.0 * math.pi * float(frequency) * t + mod).astype(np.float32)


def _pluck(frequency, count, rate, ring=1.0, brightness=0.6):
    """A plucked string by Karplus and Strong: noise, then a short echo."""
    period = max(2, int(round(float(rate) / max(20.0, float(frequency)))))
    rng = np.random.default_rng(int(max(20.0, float(frequency))) % 9973)
    noise = rng.uniform(-1.0, 1.0, period).astype(np.float32)
    buf = ((float(brightness) * noise +
            (1.0 - float(brightness)) * _soften(noise, 2500.0, rate))
           ).astype(np.float32)
    gain = math.exp(-6.9 * (period / float(rate)) / max(0.05, float(ring)))
    out = np.zeros(int(count), np.float32)
    for start in range(0, len(out), period):
        block = min(period, len(out) - start)
        out[start:start + block] = buf[:block]
        if start + period < len(out):
            buf = (0.5 * (buf + np.roll(buf, -1)) * gain).astype(np.float32)
    return out


def _sound(kind, attack=0.008, decay=0.09, sustain=0.65, release=0.10,
           cutoff=9000.0, amp=1.0, **extra):
    settings = {"wave": kind, "attack": attack, "decay": decay,
                "sustain": sustain, "release": release, "cutoff": cutoff,
                "amp": amp}
    settings.update(extra)
    return settings


SOUNDS = {
    "Square lead": _sound("square", 0.006, 0.09, 0.55, 0.09, 7000, 0.8),
    "Saw lead": _sound("saw", 0.010, 0.10, 0.62, 0.10, 8500, 0.7,
                       detune=7.0, vibrato=5.0),
    "Pulse lead": _sound("pulse", 0.006, 0.08, 0.58, 0.08, 7500, 0.8,
                         duty=0.30),
    "Sine lead": _sound("sine", 0.010, 0.14, 0.72, 0.12, 12000, 0.9,
                        vibrato=9.0),
    "Triangle lead": _sound("triangle", 0.010, 0.12, 0.66, 0.10, 10000, 0.9),
    "Whistle lead": _sound("sine", 0.060, 0.10, 0.88, 0.18, 14000, 0.75,
                           vibrato=22.0),
    "Organ lead": _sound("organ", 0.012, 0.10, 0.90, 0.08, 9000, 0.75),
    "Saw bass": _sound("saw", 0.004, 0.12, 0.48, 0.07, 1500, 0.95),
    "Sine bass": _sound("sine", 0.005, 0.10, 0.80, 0.08, 1200, 1.0),
    "Square bass": _sound("square", 0.004, 0.11, 0.55, 0.07, 1100, 0.9),
    "Sub bass": _sound("sine", 0.010, 0.10, 0.92, 0.10, 500, 1.0, shift=-12),
    "Acid bass": _sound("pulse", 0.004, 0.16, 0.30, 0.06, 2200, 0.85,
                        duty=0.25),
    "Pluck bass": _sound("pluck", 0.002, 0.05, 1.0, 0.05, 1400, 0.9,
                         ring=0.7, brightness=0.35),
    "Electric piano": _sound("fm", 0.005, 0.25, 0.35, 0.12, 6000, 0.8,
                             ratio=2.0, index=2.6, mod_decay=9.0),
    "Bell": _sound("fm", 0.004, 0.90, 0.0, 0.35, 12000, 0.75,
                   ratio=3.5, index=3.2, mod_decay=2.5, tail=0.5),
    "Music box": _sound("fm", 0.003, 0.45, 0.0, 0.20, 12000, 0.8,
                        ratio=7.0, index=2.0, mod_decay=6.0, tail=0.3),
    "Marimba": _sound("fm", 0.003, 0.22, 0.0, 0.10, 7000, 0.85,
                      ratio=4.0, index=1.4, mod_decay=14.0),
    "Harpsichord": _sound("pulse", 0.002, 0.18, 0.20, 0.06, 9000, 0.75,
                          duty=0.18),
    "Celesta": _sound("fm", 0.004, 0.50, 0.0, 0.25, 11000, 0.7,
                      ratio=5.0, index=1.6, mod_decay=8.0, tail=0.3),
    "Warm pad": _sound("saw", 0.35, 0.20, 0.80, 0.50, 2600, 0.55,
                       detune=9.0),
    "Choir pad": _sound("triangle", 0.28, 0.20, 0.85, 0.45, 3800, 0.6,
                        vibrato=5.0, detune=5.0),
    "String ensemble": _sound("saw", 0.16, 0.18, 0.85, 0.35, 5200, 0.5,
                              detune=12.0, vibrato=4.0),
    "Organ pad": _sound("organ", 0.22, 0.15, 0.90, 0.40, 8000, 0.65),
    "Glass pad": _sound("fm", 0.30, 0.25, 0.78, 0.45, 10000, 0.55,
                        ratio=2.0, index=0.9, mod_decay=1.5),
    "Pluck": _sound("pluck", 0.002, 0.06, 1.0, 0.08, 8000, 0.9,
                    ring=0.9, brightness=0.6),
    "Nylon guitar": _sound("pluck", 0.003, 0.06, 1.0, 0.10, 4200, 0.9,
                           ring=1.6, brightness=0.35),
    "Steel guitar": _sound("pluck", 0.002, 0.05, 1.0, 0.09, 7000, 0.85,
                           ring=1.2, brightness=0.7),
    "Harp": _sound("pluck", 0.002, 0.05, 1.0, 0.14, 6000, 0.85,
                   ring=2.5, brightness=0.5, tail=0.4),
}


_DRUM_DEFAULTS = {"kick_start": 150.0, "kick_end": 46.0,
                  "kick_decay": 9.0, "kick_len": 0.26,
                  "snare_tone_hz": 185.0, "snare_noise": 0.55,
                  "snare_decay": 22.0, "hat_decay": 60.0,
                  "clap_decay": 14.0, "tom_hz": 170.0}

KIT_SOUNDS = {
    "Noise drums": {},
    "Acoustic kit": {"kick_decay": 8.0, "snare_tone_hz": 190.0,
                     "hat_decay": 55.0, "tom_hz": 150.0},
    "Electro kit": {"kick_start": 210.0, "kick_end": 55.0,
                    "kick_decay": 20.0, "snare_tone_hz": 240.0,
                    "snare_noise": 0.65, "hat_decay": 95.0, "tom_hz": 260.0},
    "Hip hop kit": {"kick_decay": 5.0, "kick_end": 38.0, "kick_len": 0.5,
                    "snare_tone_hz": 205.0, "clap_decay": 11.0,
                    "hat_decay": 40.0},
    "808 kit": {"kick_decay": 3.4, "kick_end": 42.0, "kick_len": 0.9,
                "kick_start": 120.0, "snare_tone_hz": 200.0,
                "hat_decay": 70.0, "tom_hz": 120.0},
}


def _drum(kind, rate, kit="Noise drums"):
    """One drum hit of the built-in kit, kept for the next same hit."""
    key = (int(kind) % len(DRUM_NAMES), int(rate), str(kit))
    cached = _DRUM_CACHE.get(key)
    if cached is not None:
        return cached
    voice = _drum_uncached(kind, rate, kit)
    if len(_DRUM_CACHE) >= _DRUM_CACHE_LIMIT:
        _DRUM_CACHE.pop(next(iter(_DRUM_CACHE)))
    _DRUM_CACHE[key] = voice
    return voice


def _drum_uncached(kind, rate, kit="Noise drums"):
    """One drum hit as a short mono sound. The kit changes the sound."""
    kind = int(kind) % len(DRUM_NAMES)
    p = dict(_DRUM_DEFAULTS)
    p.update(KIT_SOUNDS.get(kit) or {})
    rng = np.random.default_rng(11 + kind)
    if kind == 0:  # kick
        length = int(float(p["kick_len"]) * rate)
        t = np.arange(length, dtype=np.float32) / rate
        frequency = float(p["kick_start"]) * np.exp(-t * 28.0) + float(p["kick_end"])
        phase = 2.0 * math.pi * np.cumsum(frequency) / rate
        return (np.sin(phase) * np.exp(-t * float(p["kick_decay"]))).astype(np.float32)
    if kind == 1:  # snare
        length = int(0.20 * rate)
        t = np.arange(length, dtype=np.float32) / rate
        noise = rng.standard_normal(length).astype(np.float32)
        tone = np.sin(2.0 * math.pi * float(p["snare_tone_hz"]) * t).astype(np.float32)
        mix = float(p["snare_noise"])
        return (mix * noise * np.exp(-t * float(p["snare_decay"])) +
                (1.0 - mix) * tone * np.exp(-t * 30.0)).astype(np.float32)
    if kind == 2:  # closed hat
        length = int(0.09 * rate)
        t = np.arange(length, dtype=np.float32) / rate
        noise = rng.standard_normal(length).astype(np.float32)
        return (0.5 * _bright(noise, 6000.0, rate) *
                np.exp(-t * float(p["hat_decay"]))).astype(np.float32)
    if kind == 3:  # clap
        length = int(0.30 * rate)
        t = np.arange(length, dtype=np.float32) / rate
        noise = rng.standard_normal(length).astype(np.float32)
        gate = np.zeros(length, np.float32)
        for offset in (0.0, 0.012, 0.024, 0.040):
            start = int(offset * rate)
            gate[start:] += np.exp(-t[:length - start] * 200.0).astype(np.float32)
        body = _bright(noise, 1200.0, rate)
        return (0.6 * body * gate *
                np.exp(-t * float(p["clap_decay"]) / 2.0)).astype(np.float32)
    if kind == 4:  # open hat
        length = int(0.38 * rate)
        t = np.arange(length, dtype=np.float32) / rate
        noise = rng.standard_normal(length).astype(np.float32)
        return (0.45 * _bright(noise, 6000.0, rate) *
                np.exp(-t * float(p["hat_decay"]) * 0.18)).astype(np.float32)
    if kind == 5:  # tom
        length = int(0.35 * rate)
        t = np.arange(length, dtype=np.float32) / rate
        frequency = float(p["tom_hz"]) * np.exp(-t * 12.0) + float(p["tom_hz"]) * 0.62
        phase = 2.0 * math.pi * np.cumsum(frequency) / rate
        return (np.sin(phase) * np.exp(-t * 9.0)).astype(np.float32)
    if kind == 6:  # rim
        length = int(0.07 * rate)
        t = np.arange(length, dtype=np.float32) / rate
        noise = rng.standard_normal(length).astype(np.float32)
        return (0.6 * np.sin(2.0 * math.pi * 900.0 * t) * np.exp(-t * 90.0) +
                0.4 * _bright(noise, 4000.0, rate) * np.exp(-t * 120.0)
                ).astype(np.float32)
    length = int(1.1 * rate)  # crash
    t = np.arange(length, dtype=np.float32) / rate
    noise = rng.standard_normal(length).astype(np.float32)
    return (0.5 * _bright(noise, 5000.0, rate) * np.exp(-t * 2.4)).astype(np.float32)


def _pan_gains(pan):
    pan = max(-1.0, min(1.0, float(pan)))
    angle = (pan + 1.0) * math.pi / 4.0
    return math.cos(angle), math.sin(angle)


def _voice(settings, frequency, count, rate, phase=0.0, velocity=1.0):
    """One note of one sound, shaped by the envelope of the sound."""
    kind = settings.get("wave", "sine")
    if kind == "pluck":
        base = _pluck(frequency, count, rate,
                      ring=_number(settings.get("ring", 1.0), 1.0),
                      brightness=_number(settings.get("brightness", 0.6), 0.6))
    elif kind == "fm":
        base = _fm(frequency, count, rate, phase,
                   ratio=_number(settings.get("ratio", 2.0), 2.0),
                   index=_number(settings.get("index", 2.0), 2.0),
                   mod_decay=_number(settings.get("mod_decay", 6.0), 6.0))
    else:
        base = _smooth_wave(kind, frequency, count, rate, phase,
                            vibrato=_number(settings.get("vibrato", 0.0)),
                            detune=_number(settings.get("detune", 0.0)),
                            duty=_number(settings.get("duty", 0.5), 0.5))
    base = base * _envelope(count, rate,
                            _number(settings.get("attack", 0.008), 0.008),
                            _number(settings.get("decay", 0.09), 0.09),
                            _number(settings.get("sustain", 0.65), 0.65),
                            _number(settings.get("release", 0.10), 0.10))
    cutoff = _number(settings.get("cutoff", 16000.0), 16000.0)
    if cutoff < 15000.0:
        base = _soften(base, cutoff, rate)
    return (base * _number(settings.get("amp", 1.0), 1.0) * float(velocity)
            ).astype(np.float32)


def _reverb_ir(rate, seed=7, seconds=1.4):
    """The echo cloud of a room, made from noise that fades away."""
    key = (int(rate), int(seed), float(seconds))
    cached = _REVERB_IR_CACHE.get(key)
    if cached is not None:
        return cached
    length = int(seconds * rate)
    t = np.arange(length, dtype=np.float32) / float(rate)
    rng = np.random.default_rng(int(seed))
    noise = rng.standard_normal(length).astype(np.float32)
    ir = noise * np.exp(-t * 3.2).astype(np.float32)
    ir = _soften(ir, 5000.0, rate)
    fade = max(1, int(0.01 * rate))
    ir[:fade] *= np.linspace(0.0, 1.0, fade).astype(np.float32)
    energy = float(np.sqrt(np.sum(ir * ir)))
    ir = (ir / max(1e-6, energy)).astype(np.float32)
    if len(_REVERB_IR_CACHE) >= 16:
        _REVERB_IR_CACHE.clear()
    _REVERB_IR_CACHE[key] = ir
    return ir


def _reverb(signal, send, amount, rate, seed=7):
    """Add the room sound to the dry mix."""
    amount = _clamp(amount, 0.0, 1.5)
    if amount <= 0.0 or not np.any(send):
        return signal
    out = np.array(signal, np.float32)
    for channel in (0, 1):
        ir = _reverb_ir(rate, seed=seed + channel * 4)
        size = len(signal) + len(ir) - 1
        n = 1 << max(8, int(size - 1).bit_length())
        wet = np.fft.irfft(np.fft.rfft(send[:, channel], n) *
                           np.fft.rfft(ir, n), n)[:len(signal)]
        out[:, channel] += amount * wet.astype(np.float32)
    return out


def _delay(signal, amount, seconds, rate, feedback=0.35, taps=4):
    """A tempo-timed echo: the sound comes back a few times."""
    amount = _clamp(amount, 0.0, 0.9)
    if amount <= 0.0 or seconds <= 0.0 or not np.any(signal):
        return signal
    out = np.array(signal, np.float32)
    gap = max(1, int(seconds * rate))
    gain = amount
    for _tap in range(int(taps)):
        if gap >= len(signal):
            break
        out[gap:] += signal[:-gap] * gain
        gain *= feedback
    return out


LOUDNESS_TARGETS = {
    "Streaming (-14 LUFS)": -14.0,
    "Apple Music (-16 LUFS)": -16.0,
    "Loud (-11 LUFS)": -11.0,
    "Club (-8 LUFS)": -8.0,
    "Off (peak only)": None,
}
MIX_BUS_CEILING_DB = -6.0
TRUE_PEAK_CEILING_DB = -1.0
_K_SHELF = ((1.53512485958697, -2.69169618940638, 1.19839281085285),
            (1.0, -1.69065929318241, 0.73248077421585))
_K_HIGH = ((1.0, -2.0, 1.0),
           (1.0, -1.99004745483398, 0.99007225036621))


def _db(level):
    return 20.0 * math.log10(max(float(level), 1e-9))


def _undb(value):
    return 10.0 ** (float(value) / 20.0)


def _biquad(signal, rate, b, a):
    """Run a biquad over a whole block with the FFT, so no sample loop."""
    count = signal.shape[0]
    spectrum = np.fft.rfft(signal, axis=0)
    w = np.exp(-2j * np.pi * np.fft.rfftfreq(count))
    h = (b[0] + b[1] * w + b[2] * w * w) / (a[0] + a[1] * w + a[2] * w * w)
    if signal.ndim > 1:
        h = h[:, None]
    spectrum *= h
    return np.fft.irfft(spectrum, n=count, axis=0)


def loudness_lufs(signal, rate=44100):
    """The loudness of the sound in LUFS, as streaming services measure it.

    It follows ITU-R BS.1770: a weighting that follows the ear, 400 ms
    blocks, and a gate that skips the quiet parts. Programmes around -14 LUFS
    play at a normal level on Spotify, YouTube and Amazon Music.
    """
    data = np.asarray(signal, np.float64)
    if data.ndim == 1:
        data = data[:, None]
    if data.size == 0:
        return -70.0
    weighted = _biquad(_biquad(data, rate, *_K_SHELF), rate, *_K_HIGH)
    power = np.sum(weighted ** 2, axis=1)
    block = max(1, int(0.4 * rate))
    hop = max(1, int(0.1 * rate))
    if len(power) < block:
        block, hop = len(power), max(1, len(power) // 4)
    starts = range(0, len(power) - block + 1, hop)
    if len(power) >= block:
        # Every 400 ms window that starts on the 100 ms grid, in one call.
        windows = np.lib.stride_tricks.sliding_window_view(power, block)
        energies = np.asarray(windows[::hop].mean(axis=1), dtype=np.float64)
    else:
        energies = np.array([float(np.mean(power[s:s + block])) for s in starts])
    if not energies.size:
        return -70.0
    levels = -0.691 + 10.0 * np.log10(np.maximum(energies, 1e-12))
    loud = levels > -70.0
    if not loud.any():
        return -70.0
    level = -0.691 + 10.0 * np.log10(
        max(1e-12, float(np.mean(energies[loud]))))
    loud = levels > level - 10.0
    if loud.any():
        level = -0.691 + 10.0 * np.log10(
            max(1e-12, float(np.mean(energies[loud]))))
    return float(level)


def true_peak_db(signal):
    """The highest peak between the samples too, as a dB number."""
    data = np.asarray(signal, np.float32)
    if data.size == 0:
        return -120.0
    if data.ndim == 1:
        data = data[:, None]
    peak = float(np.max(np.abs(data)))
    count = data.shape[0]
    up = np.fft.irfft(np.fft.rfft(data, axis=0), n=count * 4, axis=0) * 4.0
    peak = max(peak, float(np.max(np.abs(up))))
    return _db(peak)


def _release_scan(values, release, start):
    """Run y[n] = max(v[n], release*y[n-1] + (1-release)*v[n]) over an array.

    The same loop is a Python `for` over every block. This form composes the
    per-block maps in a prefix scan, so numpy does the work in C. It gives the
    same numbers to within 1e-15.
    """
    v = np.asarray(values, dtype=np.float64)
    count = v.shape[0]
    if count == 0:
        return np.empty(0, np.float64)
    release = float(release)
    a = v.copy()
    b = np.full(count, release, np.float64)
    c = (1.0 - release) * v
    shift = 1
    while shift < count:
        a2 = np.maximum(a[shift:], b[shift:] * a[:-shift] + c[shift:])
        b2 = b[shift:] * b[:-shift]
        c2 = b[shift:] * c[:-shift] + c[shift:]
        a[shift:] = a2
        b[shift:] = b2
        c[shift:] = c2
        shift <<= 1
    return np.maximum(a, b * float(start) + c)


def _compress(signal, rate, amount=1.0, threshold_db=-18.0, ratio=3.0):
    """Turn down the loud parts and bring the whole part back up."""
    amount = _clamp(amount, 0.0, 1.0)
    if amount <= 0.0 or signal.size == 0:
        return signal
    peak = np.max(np.abs(signal), axis=1).astype(np.float64)
    step = max(16, int(rate * 0.001))
    frames = int(math.ceil(len(peak) / float(step)))
    padded = np.zeros(frames * step, np.float64)
    padded[:len(peak)] = peak
    blocks = padded.reshape(frames, step).max(axis=1)
    release = math.exp(-float(step) / (0.100 * float(rate)))
    hold = _release_scan(blocks, release, 0.0)
    level_db = 20.0 * np.log10(np.maximum(hold, 1e-9))
    over = np.maximum(0.0, level_db - float(threshold_db))
    reduce_db = over * (1.0 - 1.0 / max(1.0, float(ratio))) * amount
    gain = 10.0 ** (-reduce_db / 20.0)
    makeup = 10.0 ** (float(np.mean(reduce_db)) / 20.0)
    centers = (np.arange(frames) + 0.5) * step
    curve = np.interp(np.arange(len(peak)), centers, gain).astype(np.float32)
    curve *= np.float32(makeup)
    return (signal * curve[:, None]).astype(np.float32, copy=False)


def _width(signal, width):
    """Stereo width: 0 is mono, 1 keeps the mix, 2 is extra wide."""
    width = _clamp(width, 0.0, 2.0)
    mid = (signal[:, 0] + signal[:, 1]) * 0.5
    side = (signal[:, 0] - signal[:, 1]) * 0.5 * float(width)
    return np.stack([mid + side, mid - side], axis=1).astype(np.float32)


def _limit(signal, rate, ceiling_db=TRUE_PEAK_CEILING_DB):
    """A look-ahead limiter: hold the peaks under the ceiling, keep it clean."""
    ceiling = _undb(ceiling_db)
    if signal.size == 0:
        return signal
    peak = np.max(np.abs(signal), axis=1)
    step = max(32, int(rate // 1000))
    frames = int(math.ceil(len(peak) / float(step)))
    # The largest peak of each block, in one numpy call.
    padded = np.zeros(frames * step, np.float32)
    padded[:len(peak)] = peak
    block_max = padded.reshape(frames, step).max(axis=1)
    need = np.minimum(1.0, ceiling / np.maximum(block_max.astype(np.float64), 1e-9))
    # Use the lowest gain of the frame before, so a peak cannot slip through.
    held = np.minimum(need, np.roll(need, 1))
    held[0] = need[0]
    release = math.exp(-float(step) / (0.12 * float(rate)))
    # gain[n] = min(want[n], release*gain[n-1] + (1-release)*want[n]).
    # Work on -gain, which has the same shape as the release scan above.
    envelope = -_release_scan(-held, release, -1.0)
    curve = np.interp(np.arange(len(peak)), np.arange(frames) * step,
                      envelope).astype(np.float32)
    return np.clip(signal * curve[:, None], -ceiling, ceiling).astype(
        np.float32, copy=False)


def master_mix(mix, rate, spec):
    """The master: headroom, glue, width, a loudness target and a limiter."""
    out = np.array(mix, np.float32)
    if out.size == 0:
        return out
    ceiling = _undb(MIX_BUS_CEILING_DB)
    peak = float(np.max(np.abs(out)))
    if peak > ceiling:
        out *= ceiling / peak
    glue = _clamp(_number(spec.get("glue", 0.0), 0.0), 0.0, 1.0)
    if glue > 0.0:
        out = _compress(out, rate, glue, threshold_db=-20.0, ratio=2.0)
    width = _clamp(_number(spec.get("width", 1.0), 1.0), 0.0, 2.0)
    if abs(width - 1.0) > 1e-6:
        out = _width(out, width)
    target = spec.get("loudness", -14.0)
    if target is not None:
        try:
            target = float(target)
        except (TypeError, ValueError):
            target = -14.0
        for _pass in range(3):
            level = loudness_lufs(out, rate)
            step = target - level
            if not np.isfinite(step) or abs(step) < 0.2:
                break
            out = out * _undb(step)
            out = _limit(out, rate)
    out = _limit(out, rate)
    over = true_peak_db(out) - TRUE_PEAK_CEILING_DB
    if over > 0.05:
        out *= _undb(-over)
    return out.astype(np.float32)


def render_song(spec, rate=44100):
    """Render a song to stereo float32 samples.

    spec = {"bpm": 120, "bars": 2, "swing": 0.0, "humanize": 0.0,
            "reverb": 0.2, "delay": 0.0, "master": 0.9,
            "glue": 0.0, "width": 1.0, "loudness": -14.0,
            "tracks": [{"instrument": "...", "octave": 5, "gain": 0.7,
                        "pan": 0.0, "tone": 1.0, "reverb": 0.0,
                        "delay": 0.0, "compress": 0.0,
                        "notes": [(step, midi, length)],
                        "drums": [(step, drum, length)]}],
            "drums": [(step, drum, length)], "kit": "Noise drums"}
    """
    rate = max(8000, min(96000, int(rate)))
    bpm = _clamp(_number(spec.get("bpm", 120), 120), 30.0, 320.0)
    bars = max(1, min(8, int(_number(spec.get("bars", 2), 2))))
    steps = bars * STEPS_PER_BAR
    step_seconds = 60.0 / bpm / 2.0
    total = int(math.ceil(steps * step_seconds * rate)) + rate // 4
    mix = np.zeros((total, 2), np.float32)
    swing = _clamp(_number(spec.get("swing", 0.0)), 0.0, 0.75)
    human = _clamp(_number(spec.get("humanize", 0.0)), 0.0, 1.0)
    rng = np.random.default_rng(2024)
    reverb_send = np.zeros((total, 2), np.float32)
    delay_send = np.zeros((total, 2), np.float32)
    kit_name = spec.get("kit") or DRUM_KITS[0]

    def hit_start(step):
        offset = step_seconds * (swing * 0.5 if int(step) % 2 else 0.0)
        if human:
            offset += float(rng.normal(0.0, 0.004 * human))
        return int(round((step * step_seconds + offset) * rate))

    def plan_hits(hits, sound_kit, level, pan):
        """Draw every random value a drum row needs, in the serial order."""
        left, right = _pan_gains(pan)
        drum_bank = soundfont_preset(sound_kit)
        planned = []
        for hit in hits:
            try:
                step, piece = int(hit[0]), int(hit[1])
            except (TypeError, ValueError, IndexError):
                continue
            if step < 0 or step >= steps:
                continue
            piece = piece % len(DRUM_NAMES)
            start = hit_start(step)
            if start < 0 or start >= total:
                continue
            loud = level * (float(rng.uniform(0.88, 1.0)) if human else 1.0)
            planned.append((start, piece, loud))
        return {"type": "drums", "drum_bank": drum_bank, "hits": planned,
                "sound_kit": sound_kit, "left": left, "right": right}

    def plan_track(track):
        """Draw the random values for one track and list what it plays."""
        name = track.get("instrument", "Square lead")
        gain = _clamp(_number(track.get("gain", 0.7), 0.7), 0.0, 2.0)
        pan = _number(track.get("pan", 0.0))
        left, right = _pan_gains(pan)
        cutoff = 500.0 * (40.0 ** _clamp(_number(track.get("tone", 1.0), 1.0),
                                         0.0, 1.0))
        squeeze = _clamp(_number(track.get("compress", 0.0), 0.0), 0.0, 1.0)
        room = _clamp(_number(track.get("reverb", 0.0)), 0.0, 1.0)
        echo = _clamp(_number(track.get("delay", 0.0)), 0.0, 1.0)
        if is_drum_sound(name):
            hits = list(track.get("drums") or [])
            for note in track.get("notes") or []:
                try:
                    hits.append((int(note[0]),
                                 int(note[1]) % len(DRUM_NAMES), 1))
                except (TypeError, ValueError, IndexError):
                    continue
            job = plan_hits(hits, name, gain * 0.9, pan)
        else:
            bank = SAMPLE_BANKS.get(name)
            if bank is None:
                bank = soundfont_preset(name)
            settings = SOUNDS.get(name, SOUNDS["Square lead"])
            shift = int(_number(settings.get("shift", 0), 0))
            notes = []
            for note in track.get("notes", []):
                try:
                    step, midi, length = [int(v) for v in note[:3]]
                except (TypeError, ValueError, IndexError):
                    continue
                if step < 0 or step >= steps:
                    continue
                length = max(1, min(length, steps - step))
                midi = max(0, min(127, midi + shift))
                start = hit_start(step)
                if start < 0 or start >= total:
                    continue
                velocity = 1.0
                if len(note) > 3:
                    velocity = _clamp(_number(note[3], 1.0), 0.1, 1.0)
                if human:
                    velocity *= float(rng.uniform(0.86, 1.0))
                hold = int(round(length * step_seconds * rate))
                extra = int(_number(settings.get("tail", 0.12), 0.12) * rate)
                if bank is not None:
                    release = (bank.release_time(midi, velocity)
                               if hasattr(bank, "release_time") else None)
                    if release is not None:
                        # Use the release time of the sound itself.
                        extra = int(min(4.0, max(0.02, release)) * rate)
                    else:
                        extra = max(extra, int(0.35 * rate))
                count = min(hold + extra, total - start)
                if count <= 0:
                    continue
                notes.append((start, midi, count, min(hold, count),
                              velocity, step))
            job = {"type": "synth", "bank": bank, "settings": settings,
                   "notes": notes}
        job.update(gain=gain, left=left, right=right, cutoff=cutoff,
                   squeeze=squeeze, room=room, echo=echo)
        return job

    def render_job(job):
        """Make one track (or the global drum row) as a stereo bus."""
        bus = np.zeros((total, 2), np.float32)
        gain = job["gain"]
        left = job["left"]
        right = job["right"]
        if job["type"] == "drums":
            drum_bank = job["drum_bank"]
            sound_kit = job["sound_kit"]
            for start, piece, loud in job["hits"]:
                if drum_bank is not None:
                    note = MIDI_DRUMS.get(piece, 36)
                    voice = _bank_note(drum_bank, note, int(1.6 * rate), rate,
                                       1.0, None, True)
                    count = min(len(voice), total - start)
                    if count <= 0:
                        continue
                    bus[start:start + count, 0] += voice[:count, 0] * loud * left
                    bus[start:start + count, 1] += voice[:count, 1] * loud * right
                    continue
                voice = _drum(piece, rate, sound_kit)
                count = min(len(voice), total - start)
                if count <= 0:
                    continue
                bus[start:start + count, 0] += voice[:count] * loud * left
                bus[start:start + count, 1] += voice[:count] * loud * right
        else:
            bank = job["bank"]
            settings = job["settings"]
            for start, midi, count, hold, velocity, step in job["notes"]:
                if bank is not None:
                    voice = _bank_note(bank, midi, count, rate, velocity,
                                       hold, True)
                    bus[start:start + count, 0] += voice[:, 0] * gain * left
                    bus[start:start + count, 1] += voice[:, 1] * gain * right
                else:
                    voice = _voice(settings, midi_hz(midi), count, rate,
                                   phase=(step * 0.17) % 1.0, velocity=velocity)
                    bus[start:start + count, 0] += voice * gain * left
                    bus[start:start + count, 1] += voice * gain * right
        cutoff = job["cutoff"]
        if cutoff < 15000.0:
            bus[:, 0] = _soften(bus[:, 0], cutoff, rate)
            bus[:, 1] = _soften(bus[:, 1], cutoff, rate)
        squeeze = job["squeeze"]
        if squeeze > 0.0:
            # Squash the loudest part of this track, whatever its level is.
            bus_peak = float(np.max(np.abs(bus))) if bus.size else 0.0
            threshold = (20.0 * math.log10(bus_peak) - 6.0
                         if bus_peak > 1e-6 else -18.0)
            bus = _compress(bus, rate, squeeze, threshold_db=threshold,
                            ratio=8.0)
        return bus

    # Draw every random value first, in the same order as a serial render,
    # so the tracks can then render side by side with the same result.
    track_jobs = [plan_track(track)
                  for track in spec.get("tracks", [])[:MAX_TRACKS]]
    global_job = None
    global_hits = spec.get("drums") or []
    if global_hits:
        global_job = plan_hits(global_hits, kit_name, 0.75, 0.0)
        global_job.update(gain=0.0, cutoff=20000.0, squeeze=0.0, room=0.0,
                          echo=0.0)
    all_jobs = track_jobs + ([global_job] if global_job is not None else [])
    buses = [None] * len(all_jobs)
    workers = min(len(all_jobs), max(1, os.cpu_count() or 1))
    if PARALLEL_TRACKS["on"] and len(all_jobs) >= 2 and workers > 1:
        try:
            with concurrent.futures.ThreadPoolExecutor(
                    max_workers=workers,
                    thread_name_prefix="omp-music") as pool:
                futures = [pool.submit(render_job, job) for job in all_jobs]
                for index, future in enumerate(futures):
                    buses[index] = future.result()
        except Exception:
            buses = [None] * len(all_jobs)
    for index, job in enumerate(all_jobs):
        if buses[index] is None:
            buses[index] = render_job(job)
    for index, job in enumerate(track_jobs):
        bus = buses[index]
        mix += bus
        room = job["room"]
        echo = job["echo"]
        if room:
            reverb_send += bus * room
        if echo:
            delay_send += bus * echo
    if global_job is not None:
        mix += buses[len(track_jobs)]

    mix = _reverb(mix, reverb_send,
                  _clamp(_number(spec.get("reverb", 0.2), 0.2), 0.0, 1.5), rate)
    mix += _delay(delay_send, _clamp(_number(spec.get("delay", 0.0)), 0.0, 0.9),
                  step_seconds, rate)
    mix *= _clamp(_number(spec.get("master", 0.9), 0.9), 0.0, 1.5)
    mix = master_mix(mix, rate, spec)
    return np.ascontiguousarray(mix, np.float32), rate


def song_seconds(spec):
    bpm = max(30.0, min(240.0, float(spec.get("bpm", 120))))
    bars = max(1, min(8, int(spec.get("bars", 2))))
    return bars * STEPS_PER_BAR * (60.0 / bpm / 2.0)


def write_song(path, spec, rate=44100):
    data, rate = render_song(spec, rate)
    pcm = (np.clip(data, -1.0, 1.0) * 32767.0).astype("<i2")
    with wave.open(path, "wb") as handle:
        handle.setnchannels(2)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(pcm.tobytes())
    return float(data.shape[0]) / rate


def wav_bytes(data, rate=44100):
    """The sound as the bytes of a WAV file, for the preview player."""
    pcm = (np.clip(np.asarray(data, np.float32), -1.0, 1.0) * 32767.0
           ).astype("<i2")
    out = io.BytesIO()
    with wave.open(out, "wb") as handle:
        handle.setnchannels(2 if pcm.ndim > 1 else 1)
        handle.setsampwidth(2)
        handle.setframerate(int(rate))
        handle.writeframes(pcm.tobytes())
    return out.getvalue()


MIDI_PROGRAMS = {
    "Square lead": 80, "Saw lead": 81, "Pulse lead": 80, "Sine lead": 73,
    "Triangle lead": 73, "Whistle lead": 72, "Organ lead": 16,
    "Saw bass": 38, "Sine bass": 38, "Square bass": 38, "Sub bass": 39,
    "Acid bass": 87, "Pluck bass": 38,
    "Electric piano": 4, "Bell": 14, "Music box": 10, "Marimba": 12,
    "Harpsichord": 6, "Celesta": 8,
    "Warm pad": 89, "Choir pad": 91, "String ensemble": 48,
    "Organ pad": 19, "Glass pad": 92,
    "Pluck": 45, "Nylon guitar": 24, "Steel guitar": 25, "Harp": 46,
}
MIDI_DRUMS = {0: 36, 1: 38, 2: 42, 3: 39, 4: 46, 5: 45, 6: 37, 7: 49}


def _varint(value):
    value = max(0, int(value))
    out = [value & 0x7F]
    value >>= 7
    while value:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    return bytes(reversed(out))


def _track_chunk(events):
    events = sorted(events, key=lambda item: (item[0], item[1]))
    data = bytearray()
    last = 0
    for tick, _order, payload in events:
        tick = max(last, int(tick))
        data += _varint(tick - last)
        data += payload
        last = tick
    data += _varint(0) + b"\xff\x2f\x00"
    return b"MTrk" + len(data).to_bytes(4, "big") + bytes(data)


def _note_events(notes, channel, step_ticks):
    events = []
    for note in notes:
        try:
            step, midi, length = [int(v) for v in note[:3]]
        except (TypeError, ValueError, IndexError):
            continue
        velocity = 100
        if len(note) > 3:
            velocity = int(_clamp(_number(note[3], 1.0) * 112, 10, 127))
        start = step * step_ticks
        end = (step + max(1, length)) * step_ticks
        events.append((start, 2, bytes([0x90 | channel, midi & 0x7F, velocity])))
        events.append((end, 1, bytes([0x80 | channel, midi & 0x7F, 0])))
    return events


def _drum_events(hits, step_ticks):
    events = []
    for hit in hits:
        try:
            step, piece = int(hit[0]), int(hit[1])
            length = int(hit[2]) if len(hit) > 2 else 1
        except (TypeError, ValueError, IndexError):
            continue
        note = MIDI_DRUMS.get(piece % len(DRUM_NAMES), 36)
        start = step * step_ticks
        end = (step + max(1, length)) * step_ticks
        events.append((start, 2, bytes([0x99, note, 110])))
        events.append((end, 1, bytes([0x89, note, 0])))
    return events


def midi_bytes(spec):
    """A Standard MIDI File of the song, for other music programs.

    One MIDI track for each studio track, the drums on channel 10, and a
    conductor track that holds the tempo.
    """
    bpm = _clamp(_number(spec.get("bpm", 120), 120), 30.0, 320.0)
    ppq = 480
    step_ticks = ppq // 2  # an eighth note
    tempo = int(60_000_000.0 / bpm)
    conductor = [(0, 0, b"\xff\x51\x03" + tempo.to_bytes(3, "big"))]
    chunks = [_track_chunk(conductor)]
    for index, track in enumerate(spec.get("tracks", [])[:MAX_TRACKS]):
        name = track.get("instrument", "")
        if is_drum_sound(name):
            hits = list(track.get("drums") or [])
            for note in track.get("notes") or []:
                try:
                    hits.append((int(note[0]), int(note[1])))
                except (TypeError, ValueError, IndexError):
                    continue
            chunks.append(_track_chunk(_drum_events(hits, step_ticks)))
            continue
        channel = index if index < 9 else 9
        program = MIDI_PROGRAMS.get(name)
        if program is None:
            bank = soundfont_preset(name)
            program = (bank.program if bank is not None and
                       getattr(bank, "bank", 0) == 0 else 0)
        program = int(_clamp(program, 0, 127))
        events = [(0, 1, bytes([0xC0 | channel, program]))]
        events += _note_events(track.get("notes") or [], channel, step_ticks)
        chunks.append(_track_chunk(events))
    legacy = spec.get("drums") or []
    if legacy:
        chunks.append(_track_chunk(_drum_events(legacy, step_ticks)))
    return (b"MThd" + (6).to_bytes(4, "big") + (1).to_bytes(2, "big") +
            len(chunks).to_bytes(2, "big") + ppq.to_bytes(2, "big") +
            b"".join(chunks))


def write_midi(path, spec):
    data = midi_bytes(spec)
    with open(path, "wb") as handle:
        handle.write(data)
    return len(data)



def demo_song():
    """A short pattern that shows the studio at once."""
    lead = [(0, 72, 1), (2, 76, 1), (4, 79, 2), (8, 74, 1), (10, 77, 1),
            (12, 81, 2)]
    bass = [(0, 36, 2), (4, 43, 2), (8, 41, 2), (12, 38, 2)]
    chords = [(0, 60, 4), (0, 64, 4), (0, 67, 4),
              (8, 65, 4), (8, 69, 4)]
    drums = [(0, 0, 1), (2, 2, 1), (4, 1, 1), (6, 2, 1),
             (8, 0, 1), (10, 2, 1), (12, 1, 1), (14, 4, 1)]
    return {
        "bpm": 112, "bars": 2, "swing": 0.0, "humanize": 0.0,
        "master": 0.9, "reverb": 0.2, "delay": 0.0, "kit": "Noise drums",
        "tracks": [
            {"instrument": "Square lead", "octave": 6, "gain": 0.45,
             "pan": 0.15, "tone": 1.0, "reverb": 0.3, "delay": 0.2,
             "notes": lead},
            {"instrument": "Saw bass", "octave": 3, "gain": 0.65,
             "pan": 0.0, "tone": 0.55, "reverb": 0.0, "delay": 0.0,
             "notes": bass},
            {"instrument": "Warm pad", "octave": 5, "gain": 0.30,
             "pan": -0.2, "tone": 0.8, "reverb": 0.4, "delay": 0.0,
             "notes": chords},
            {"instrument": "Noise drums", "octave": 2, "gain": 0.5,
             "pan": 0.0, "tone": 1.0, "notes": [], "drums": drums},
        ],
    }


PRESET_NAMES = ["Chill", "House", "Chiptune", "Rock", "Ballad", "Epic",
                "Lo-fi", "Funk", "Jazz", "Ambient", "Reggae", "Synthwave"]


def _repeat(items, bars):
    return [(step + bar * STEPS_PER_BAR, midi, length)
            for bar in range(bars) for step, midi, length in items]


def _bar_hits(pattern, bars):
    """Drum hits: a one-bar pattern of (step, piece, length), for each bar."""
    return [(bar * STEPS_PER_BAR + step, piece, length)
            for bar in range(bars) for step, piece, length in pattern]


def _chord_notes(roots, intervals, base, length=6):
    return [(bar * STEPS_PER_BAR, base + root + interval, length)
            for bar, root in enumerate(roots) for interval in intervals]


def _chords(chords, base, length=6):
    """Chords as notes. Each chord is (root, intervals from a base note)."""
    return [(bar * STEPS_PER_BAR, base + root + interval, length)
            for bar, (root, intervals) in enumerate(chords)
            for interval in intervals]


def preset_song(name):
    """A ready-made sample for the Sample list of the studio.

    Each sample keeps the notes of docs/music-theory.md: chords that fit the
    key, a bass that plays the chord roots, swing that fits the style, and
    four clear layers (lead, bass, chords, drums).
    """
    if name == "Chill":
        # C major, I V vi IV: Cmaj7, G, Am7, Fmaj7.
        chords = [(0, (0, 4, 7, 11)), (7, (0, 4, 7)),
                  (9, (0, 3, 7, 10)), (5, (0, 4, 7, 11))]
        return {
            "bpm": 84, "bars": 4, "swing": 0.12, "humanize": 0.18,
            "master": 0.9, "reverb": 0.35, "delay": 0.12,
            "tracks": [
                {"instrument": "Electric piano", "octave": 5, "gain": 0.45,
                 "pan": -0.1, "tone": 0.8, "reverb": 0.3, "delay": 0.15,
                 "notes": _chords(chords, 48)},
                {"instrument": "Sine bass", "octave": 3, "gain": 0.6,
                 "pan": 0.0, "tone": 0.5,
                 "notes": [(bar * STEPS_PER_BAR, 36 + root, 8)
                           for bar, (root, _intervals) in enumerate(chords)]},
                {"instrument": "Bell", "octave": 6, "gain": 0.3,
                 "pan": 0.2, "tone": 0.9, "reverb": 0.5, "delay": 0.3,
                 "notes": [(bar * STEPS_PER_BAR + step,
                            60 + root + note, 1)
                           for bar, (root, intervals) in enumerate(chords)
                           for step, note in ((0, intervals[1]),
                                              (2, intervals[2]),
                                              (5, 12))]},
                {"instrument": "Hip hop kit", "octave": 2, "gain": 0.5,
                 "pan": 0.0, "tone": 0.8, "notes": [],
                 "drums": _bar_hits([(0, 0, 1), (6, 0, 1), (2, 1, 1),
                                     (6, 1, 1), (1, 2, 1), (3, 2, 1),
                                     (5, 2, 1), (7, 2, 1)], 4)},
            ],
        }
    if name == "House":
        # C minor, i VI III VII: Cm, Ab, Eb, Bb. Kick on every beat.
        chords = [(0, (0, 3, 7)), (8, (0, 4, 7)),
                  (3, (0, 4, 7)), (10, (0, 4, 7))]
        drums = [(step, 0, 1) for step in range(0, 32, 2)]
        drums += [(step, 2, 1) for step in range(1, 32, 2)]
        drums += [(step, 3, 1) for step in range(2, 32, 4)]
        return {
            "bpm": 124, "bars": 4, "swing": 0.0, "humanize": 0.05,
            "master": 0.92, "reverb": 0.2, "delay": 0.1,
            "tracks": [
                {"instrument": "Pulse lead", "octave": 6, "gain": 0.32,
                 "pan": 0.15, "tone": 0.9, "reverb": 0.25, "delay": 0.25,
                 "notes": _repeat([(0, 72, 1), (2, 75, 1), (4, 79, 1),
                                   (6, 75, 1)], 4)},
                {"instrument": "Square bass", "octave": 3, "gain": 0.65,
                 "pan": 0.0, "tone": 0.5,
                 "notes": [(step, 36 + chords[step // STEPS_PER_BAR][0], 1)
                           for step in range(0, 32, 2)]},
                {"instrument": "Warm pad", "octave": 5, "gain": 0.25,
                 "pan": -0.15, "tone": 0.8, "reverb": 0.3,
                 "notes": _chords(chords, 48, 8)},
                {"instrument": "Electro kit", "octave": 2, "gain": 0.55,
                 "pan": 0.0, "tone": 1.0, "notes": [], "drums": drums},
            ],
        }
    if name == "Chiptune":
        # C major, I V vi IV: C, G, Am, F. The lead stays in C pentatonic.
        chords = [(0, (0, 4, 7)), (7, (0, 4, 7)),
                  (9, (0, 3, 7)), (5, (0, 4, 7))]
        melody = _repeat([(0, 72, 1), (1, 76, 1), (2, 79, 1), (3, 84, 1),
                          (4, 79, 1), (5, 76, 1), (6, 72, 1), (7, 67, 1)], 4)
        drums = _bar_hits([(0, 0, 1), (4, 0, 1), (2, 1, 1), (6, 1, 1),
                           (1, 2, 1), (3, 2, 1), (5, 2, 1), (7, 2, 1)], 4)
        return {
            "bpm": 140, "bars": 4, "swing": 0.0, "humanize": 0.0,
            "master": 0.85, "reverb": 0.08, "delay": 0.12,
            "tracks": [
                {"instrument": "Square lead", "octave": 6, "gain": 0.35,
                 "pan": 0.1, "tone": 1.0, "reverb": 0.1, "delay": 0.2,
                 "notes": melody},
                {"instrument": "Pulse lead", "octave": 3, "gain": 0.5,
                 "pan": 0.0, "tone": 0.6,
                 "notes": [(bar * STEPS_PER_BAR + step, 48 + root, 2)
                           for bar, (root, _intervals) in enumerate(chords)
                           for step in (0, 4)]},
                {"instrument": "Harpsichord", "octave": 5, "gain": 0.22,
                 "pan": -0.2, "tone": 0.8,
                 "notes": _chords(chords, 60, 4)},
                {"instrument": "Noise drums", "octave": 2, "gain": 0.45,
                 "pan": 0.0, "notes": [], "drums": drums},
            ],
        }
    if name == "Rock":
        # A major, I IV V I: A, D, E, A. Power chords on the riff.
        chords = [(0, (0, 4, 7)), (5, (0, 4, 7)),
                  (7, (0, 4, 7)), (0, (0, 4, 7))]
        drums = _bar_hits([(0, 0, 1), (4, 0, 1), (2, 1, 1), (6, 1, 1),
                           (1, 2, 1), (3, 2, 1), (5, 2, 1), (7, 2, 1)], 4)
        return {
            "bpm": 120, "bars": 4, "swing": 0.0, "humanize": 0.08,
            "master": 0.9, "reverb": 0.25, "delay": 0.0,
            "tracks": [
                {"instrument": "Saw lead", "octave": 5, "gain": 0.4,
                 "pan": 0.1, "tone": 0.75, "reverb": 0.25,
                 "notes": [(bar * STEPS_PER_BAR + step,
                            69 + root + note, 2)
                           for bar, (root, intervals) in enumerate(chords)
                           for step, note in ((0, 0), (2, intervals[1]),
                                              (4, intervals[2]),
                                              (6, intervals[1]))]},
                {"instrument": "Steel guitar", "octave": 3, "gain": 0.5,
                 "pan": -0.1, "tone": 0.7,
                 "notes": [(bar * STEPS_PER_BAR + step,
                            45 + root + note, 2)
                           for bar, (root, _intervals) in enumerate(chords)
                           for step in (0, 3, 6) for note in (0, 7)]},
                {"instrument": "Organ pad", "octave": 4, "gain": 0.28,
                 "pan": 0.15, "tone": 0.8, "reverb": 0.3,
                 "notes": _chords(chords, 57, 8)},
                {"instrument": "Saw bass", "octave": 2, "gain": 0.6,
                 "pan": 0.0, "tone": 0.55,
                 "notes": [(bar * STEPS_PER_BAR + step, 33 + root, 3)
                           for bar, (root, _intervals) in enumerate(chords)
                           for step in (0, 4)]},
                {"instrument": "Acoustic kit", "octave": 2, "gain": 0.6,
                 "pan": 0.0, "notes": [], "drums": drums + [(0, 7, 1)]},
            ],
        }
    if name == "Ballad":
        # C major, I V vi IV: C, G, Am, F.
        chords = [(0, (0, 4, 7)), (7, (0, 4, 7)),
                  (9, (0, 3, 7)), (5, (0, 4, 7))]
        melody = [(0, 76, 1), (2, 79, 1), (4, 84, 2),
                  (8, 74, 1), (10, 79, 1), (12, 83, 2),
                  (16, 84, 1), (18, 81, 1), (20, 76, 2),
                  (24, 77, 1), (26, 81, 1), (28, 84, 2)]
        drums = _bar_hits([(0, 0, 1), (4, 0, 1), (2, 1, 1), (6, 1, 1),
                           (1, 2, 1), (3, 2, 1), (5, 2, 1), (7, 2, 1)], 4)
        return {
            "bpm": 72, "bars": 4, "swing": 0.0, "humanize": 0.12,
            "master": 0.88, "reverb": 0.5, "delay": 0.1,
            "tracks": [
                {"instrument": "Music box", "octave": 6, "gain": 0.35,
                 "pan": 0.2, "tone": 0.9, "reverb": 0.5, "delay": 0.2,
                 "notes": melody},
                {"instrument": "String ensemble", "octave": 4, "gain": 0.3,
                 "pan": -0.2, "tone": 0.8, "reverb": 0.4,
                 "notes": _chords(chords, 48, 8)},
                {"instrument": "Sine bass", "octave": 3, "gain": 0.55,
                 "pan": 0.0, "tone": 0.5,
                 "notes": [(bar * STEPS_PER_BAR, 36 + root, 8)
                           for bar, (root, _intervals) in enumerate(chords)]},
                {"instrument": "Acoustic kit", "octave": 2, "gain": 0.4,
                 "pan": 0.0, "tone": 0.7, "notes": [], "drums": drums},
            ],
        }
    if name == "Epic":
        # C minor, i VI III VII: Cm, Ab, Eb, Bb. The lead rises G4 to C6.
        chords = [(0, (0, 3, 7)), (8, (0, 4, 7)),
                  (3, (0, 4, 7)), (10, (0, 4, 7))]
        pads = [(root, intervals + (12,)) for root, intervals in chords]
        melody = [(0, 67, 2), (2, 72, 2), (4, 75, 4),
                  (8, 72, 2), (10, 75, 2), (12, 80, 4),
                  (16, 75, 2), (18, 79, 2), (20, 82, 4),
                  (24, 77, 2), (26, 82, 2), (28, 84, 4)]
        drums = _bar_hits([(0, 0, 1), (4, 0, 1), (2, 5, 1), (6, 5, 1)], 4)
        return {
            "bpm": 96, "bars": 4, "swing": 0.0, "humanize": 0.06,
            "master": 0.92, "reverb": 0.45, "delay": 0.05,
            "tracks": [
                {"instrument": "Organ lead", "octave": 5, "gain": 0.35,
                 "pan": 0.0, "tone": 0.9, "reverb": 0.4,
                 "notes": melody},
                {"instrument": "String ensemble", "octave": 4, "gain": 0.35,
                 "pan": -0.15, "tone": 0.85, "reverb": 0.4,
                 "notes": _chords(pads, 48, 8)},
                {"instrument": "Sub bass", "octave": 2, "gain": 0.6,
                 "pan": 0.0, "tone": 0.5,
                 "notes": [(bar * STEPS_PER_BAR, 36 + root, 8)
                           for bar, (root, _intervals) in enumerate(chords)]},
                {"instrument": "808 kit", "octave": 2, "gain": 0.55,
                 "pan": 0.0, "notes": [], "drums": drums + [(0, 7, 1)]},
            ],
        }
    if name == "Lo-fi":
        # C major, I vi ii V: Cmaj7, Am7, Dm7, G7. Swing 0.4 is about 60/40.
        chords = [(0, (0, 4, 7, 11)), (9, (0, 3, 7, 10)),
                  (2, (0, 3, 7, 10)), (7, (0, 4, 7, 10))]
        melody = [(0, 76, 1), (2, 79, 1), (5, 83, 1), (6, 79, 1),
                  (8, 76, 1), (10, 81, 1), (13, 84, 1), (14, 81, 1),
                  (16, 77, 1), (18, 81, 1), (21, 86, 1), (22, 81, 1),
                  (24, 79, 1), (26, 83, 1), (29, 86, 1), (30, 83, 1)]
        return {
            "bpm": 72, "bars": 4, "swing": 0.4, "humanize": 0.22,
            "master": 0.86, "reverb": 0.35, "delay": 0.15,
            "tracks": [
                {"instrument": "Electric piano", "octave": 5, "gain": 0.4,
                 "pan": -0.15, "tone": 0.6, "reverb": 0.35, "delay": 0.1,
                 "notes": _chords(chords, 48)},
                {"instrument": "Sine bass", "octave": 3, "gain": 0.55,
                 "pan": 0.0, "tone": 0.45,
                 "notes": [(bar * STEPS_PER_BAR + step, 36 + root, 3)
                           for bar, (root, _intervals) in enumerate(chords)
                           for step in (0, 4)]},
                {"instrument": "Marimba", "octave": 6, "gain": 0.28,
                 "pan": 0.25, "tone": 0.7, "reverb": 0.4, "delay": 0.25,
                 "notes": melody},
                {"instrument": "Hip hop kit", "octave": 2, "gain": 0.45,
                 "pan": 0.0, "tone": 0.7, "notes": [],
                 "drums": _bar_hits([(0, 0, 1), (3, 0, 1), (2, 1, 1),
                                     (6, 1, 1), (1, 2, 1), (3, 2, 1),
                                     (5, 2, 1), (7, 2, 1)], 4)},
            ],
        }
    if name == "Funk":
        # E minor 7 on one chord (E G B D): the bass riff, the stabs and the
        # lead all use the notes of Em7, with syncopation.
        riff = [(0, 40, 1), (1, 40, 1), (3, 43, 1), (4, 40, 1),
                (6, 47, 1), (7, 40, 1)]
        drums = _bar_hits([(0, 0, 1), (3, 0, 1), (2, 1, 1), (6, 1, 1),
                           (1, 2, 1), (3, 2, 1), (5, 2, 1), (7, 2, 1),
                           (7, 1, 1)], 4)
        return {
            "bpm": 104, "bars": 4, "swing": 0.0, "humanize": 0.08,
            "master": 0.9, "reverb": 0.18, "delay": 0.08,
            "tracks": [
                {"instrument": "Pluck lead", "octave": 5, "gain": 0.34,
                 "pan": 0.2, "tone": 0.85, "reverb": 0.2, "delay": 0.15,
                 "notes": _repeat([(0, 64, 1), (1, 67, 1), (2, 71, 1),
                                   (3, 67, 1), (4, 74, 1), (5, 71, 1),
                                   (6, 67, 1), (7, 64, 1)], 4)},
                {"instrument": "Pluck bass", "octave": 2, "gain": 0.65,
                 "pan": 0.0, "tone": 0.6, "notes": _repeat(riff, 4)},
                {"instrument": "Electric piano", "octave": 4, "gain": 0.26,
                 "pan": -0.25, "tone": 0.7, "reverb": 0.15,
                 "notes": _repeat([(2, 55, 1), (2, 59, 1), (2, 62, 1),
                                   (2, 64, 1), (6, 59, 1), (6, 62, 1),
                                   (6, 64, 1), (6, 67, 1)], 4)},
                {"instrument": "Acoustic kit", "octave": 2, "gain": 0.55,
                 "pan": 0.0, "notes": [], "drums": drums},
            ],
        }
    if name == "Jazz":
        # C major, ii V I vi: Dm7, G7, Cmaj7, Am7. Swing 0.6 is about 65/35.
        chords = [(2, (0, 3, 7, 10)), (7, (0, 4, 7, 10)),
                  (0, (0, 4, 7, 11)), (9, (0, 3, 7, 10))]
        return {
            "bpm": 96, "bars": 4, "swing": 0.6, "humanize": 0.18,
            "master": 0.88, "reverb": 0.28, "delay": 0.08,
            "tracks": [
                {"instrument": "Electric piano", "octave": 4, "gain": 0.34,
                 "pan": -0.1, "tone": 0.7, "reverb": 0.3,
                 "notes": _chords(chords, 48, 4)},
                {"instrument": "Nylon guitar", "octave": 4, "gain": 0.26,
                 "pan": 0.25, "tone": 0.75, "reverb": 0.2,
                 "notes": [(bar * STEPS_PER_BAR + step,
                            60 + root + note, 1)
                           for bar, (root, intervals) in enumerate(chords)
                           for step in (2, 6)
                           for note in (intervals[1], intervals[-1])]},
                {"instrument": "Sine bass", "octave": 3, "gain": 0.55,
                 "pan": 0.0, "tone": 0.5,
                 "notes": [(bar * STEPS_PER_BAR + step,
                            36 + root + note, 2)
                           for bar, (root, intervals) in enumerate(chords)
                           for step, note in ((0, 0), (2, 7),
                                              (4, 0), (6, intervals[1]))]},
                {"instrument": "Acoustic kit", "octave": 2, "gain": 0.42,
                 "pan": 0.0, "notes": [],
                 "drums": _bar_hits([(0, 0, 1), (2, 1, 1), (6, 1, 1),
                                     (0, 2, 1), (2, 2, 1), (4, 2, 1),
                                     (6, 2, 1), (3, 2, 1), (7, 2, 1)], 4)},
            ],
        }
    if name == "Ambient":
        # C major over a pedal C: Cadd9, Csus2, Fmaj9, Gsus4.
        chords = [(0, (0, 4, 7, 14)), (0, (0, 2, 7, 12)),
                  (5, (0, 4, 7, 11, 14)), (7, (0, 5, 7, 12))]
        return {
            "bpm": 64, "bars": 4, "swing": 0.0, "humanize": 0.1,
            "master": 0.85, "reverb": 0.55, "delay": 0.2,
            "tracks": [
                {"instrument": "Warm pad", "octave": 4, "gain": 0.32,
                 "pan": -0.2, "tone": 0.7, "reverb": 0.5,
                 "notes": _chords(chords, 48, 8)},
                {"instrument": "Glass pad", "octave": 6, "gain": 0.22,
                 "pan": 0.3, "tone": 0.85, "reverb": 0.6, "delay": 0.3,
                 "notes": [(bar * STEPS_PER_BAR + step,
                            72 + root + note, 4)
                           for bar, (root, intervals) in enumerate(chords)
                           for step, note in ((0, intervals[2]),
                                              (4, intervals[-1]))]},
                {"instrument": "Sine lead", "octave": 5, "gain": 0.24,
                 "pan": 0.0, "tone": 0.6, "reverb": 0.45, "delay": 0.25,
                 "notes": [(bar * STEPS_PER_BAR, 60 + root, 6)
                           for bar, (root, _intervals) in enumerate(chords)]},
                {"instrument": "Sub bass", "octave": 2, "gain": 0.4,
                 "pan": 0.0, "tone": 0.4,
                 "notes": [(bar * STEPS_PER_BAR, 36, 8)
                           for bar in range(4)]},
            ],
        }
    if name == "Reggae":
        # C major, I IV V IV: C, F, G, F. Skank on beats 2 and 4.
        chords = [(0, (0, 4, 7)), (5, (0, 4, 7)),
                  (7, (0, 4, 7)), (5, (0, 4, 7))]
        return {
            "bpm": 76, "bars": 4, "swing": 0.0, "humanize": 0.12,
            "master": 0.9, "reverb": 0.2, "delay": 0.14,
            "tracks": [
                {"instrument": "Organ lead", "octave": 4, "gain": 0.3,
                 "pan": -0.2, "tone": 0.7, "reverb": 0.2,
                 "notes": [(bar * STEPS_PER_BAR + step,
                            48 + root + note, 1)
                           for bar, (root, intervals) in enumerate(chords)
                           for step in (2, 6)
                           for note in intervals]},
                {"instrument": "Pluck bass", "octave": 3, "gain": 0.62,
                 "pan": 0.0, "tone": 0.5,
                 "notes": [(bar * STEPS_PER_BAR + step, 36 + root, 2)
                           for bar, (root, _intervals) in enumerate(chords)
                           for step in (0, 3, 4, 7)]},
                {"instrument": "Steel guitar", "octave": 5, "gain": 0.24,
                 "pan": 0.25, "tone": 0.8, "reverb": 0.25,
                 "notes": [(bar * STEPS_PER_BAR + step,
                            60 + root + note, 1)
                           for bar, (root, intervals) in enumerate(chords)
                           for step, note in ((1, intervals[2]),
                                              (3, 12),
                                              (5, intervals[1] + 12),
                                              (7, 12))]},
                {"instrument": "Hip hop kit", "octave": 2, "gain": 0.5,
                 "pan": 0.0, "tone": 0.7, "notes": [],
                 "drums": _bar_hits([(0, 0, 1), (4, 0, 1), (4, 1, 1),
                                     (2, 2, 1), (6, 2, 1)], 4)},
            ],
        }
    if name == "Synthwave":
        # C minor, i VI III VII: Cm, Ab, Eb, Bb. The arp follows the chords.
        chords = [(0, (0, 3, 7)), (8, (0, 4, 7)),
                  (3, (0, 4, 7)), (10, (0, 4, 7))]
        arp = [(bar * STEPS_PER_BAR + step, 60 + root + note, 1)
               for bar, (root, intervals) in enumerate(chords)
               for step, note in ((0, 0), (1, intervals[1]),
                                  (2, intervals[2]), (3, 12),
                                  (4, intervals[2]), (5, intervals[1]))]
        return {
            "bpm": 110, "bars": 4, "swing": 0.0, "humanize": 0.05,
            "master": 0.92, "reverb": 0.3, "delay": 0.22,
            "tracks": [
                {"instrument": "Saw lead", "octave": 5, "gain": 0.32,
                 "pan": 0.15, "tone": 0.8, "reverb": 0.3, "delay": 0.25,
                 "notes": arp},
                {"instrument": "Sub bass", "octave": 2, "gain": 0.6,
                 "pan": 0.0, "tone": 0.5,
                 "notes": [(bar * STEPS_PER_BAR + step, 36 + root, 1)
                           for bar, (root, _intervals) in enumerate(chords)
                           for step in range(STEPS_PER_BAR)]},
                {"instrument": "Warm pad", "octave": 4, "gain": 0.24,
                 "pan": -0.25, "tone": 0.8, "reverb": 0.4,
                 "notes": _chords(chords, 48, 8)},
                {"instrument": "Electro kit", "octave": 2, "gain": 0.55,
                 "pan": 0.0, "notes": [],
                 "drums": _bar_hits([(0, 0, 1), (4, 0, 1), (2, 1, 1),
                                     (6, 1, 1), (1, 2, 1), (3, 2, 1),
                                     (5, 2, 1), (7, 2, 1)], 4)},
            ],
        }
    return {}

def surprise_song(rng, key_index=0, scale=(0, 2, 4, 5, 7, 9, 11), bars=2):
    """A new sample in the key and the mode.

    The chords and the bass come from the scale. The melody lands on a chord
    tone on every strong beat (steps 0, 2, 4 and 6) and uses scale notes
    between the beats.
    """
    scale = tuple(int(v) for v in (scale or (0, 2, 4, 5, 7, 9, 11)))
    bars = max(1, int(bars))
    bpm = int(rng.choice([92, 100, 108, 116, 124]))
    key = int(key_index) % 12
    chords = diatonic_chords(scale)
    progression = rng.choice([(0, 4, 5, 3), (5, 3, 0, 4), (0, 5, 1, 4),
                              (1, 4, 0), (0, 3, 4, 0), (0, 4, 0, 4)])
    lead_sound = rng.choice(["Square lead", "Saw lead", "Pulse lead",
                             "Pluck", "Electric piano", "Marimba",
                             "Whistle lead"])
    bass_sound = rng.choice(["Saw bass", "Sine bass", "Square bass",
                             "Sub bass", "Pluck bass"])
    pad_sound = rng.choice(["Warm pad", "String ensemble", "Choir pad",
                            "Glass pad"])
    kit = rng.choice(DRUM_KITS)
    melody, chord_notes, bass = [], [], []
    for bar in range(bars):
        _roman, root, intervals, _quality = chords[
            progression[bar % len(progression)] % len(chords)]
        pc = (int(root) + key) % 12
        chord_notes += [(bar * STEPS_PER_BAR, 48 + pc + iv, 6)
                        for iv in intervals]
        for step in (0, 4):
            bass.append((bar * STEPS_PER_BAR + step, 36 + pc, 4))
        for step in range(STEPS_PER_BAR):
            if step % 2 == 0:
                iv = intervals[rng.randrange(len(intervals))]
                melody.append((bar * STEPS_PER_BAR + step,
                               72 + (int(root) + key + iv) % 12, 1))
            elif rng.random() < 0.4:
                note = scale[rng.randrange(len(scale))]
                melody.append((bar * STEPS_PER_BAR + step,
                               72 + (key + note) % 12, 1))
    drums = []
    for bar in range(bars):
        for step, piece in ((0, 0), (4, 0), (2, 1), (6, 1),
                            (1, 2), (3, 2), (5, 2), (7, 2)):
            drums.append((bar * STEPS_PER_BAR + step, piece, 1))
    return {
        "bpm": bpm, "bars": bars,
        "swing": rng.choice([0.0, 0.0, 0.08, 0.16]),
        "humanize": rng.choice([0.0, 0.1, 0.2]),
        "master": 0.9, "reverb": rng.choice([0.1, 0.2, 0.3]),
        "delay": rng.choice([0.0, 0.1, 0.2]),
        "tracks": [
            {"instrument": lead_sound, "octave": 6, "gain": 0.38,
             "pan": 0.1, "tone": 0.9, "reverb": 0.3, "delay": 0.2,
             "notes": melody},
            {"instrument": bass_sound, "octave": 3, "gain": 0.6,
             "pan": 0.0, "tone": 0.5, "notes": bass},
            {"instrument": pad_sound, "octave": 5, "gain": 0.26,
             "pan": -0.2, "tone": 0.8, "reverb": 0.4,
             "notes": chord_notes},
            {"instrument": kit, "octave": 2, "gain": 0.5, "pan": 0.0,
             "notes": [], "drums": drums},
        ],
    }


# ---------------------------------------------------------------------------
# Window
# ---------------------------------------------------------------------------

from PyQt6.QtCore import (  # noqa: E402
    QBuffer, QByteArray, QEvent, QIODevice, QRectF, Qt, QUrl, pyqtSignal,
)
from PyQt6.QtGui import QColor, QGuiApplication, QPainter, QPen  # noqa: E402
from PyQt6.QtWidgets import (  # noqa: E402
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel,
    QPushButton, QScrollArea, QSpinBox, QTabWidget, QVBoxLayout, QWidget,
)

CHORD_CHOICES = [("Single note", ()), ("Octave", (12,)), ("Power chord", (7,)),
                 ("Major triad", (4, 7)), ("Minor triad", (3, 7)),
                 ("Seventh", (4, 7, 10)), ("Minor seventh", (3, 7, 10))]
SCALES = {"Off": (), "Major": (0, 2, 4, 5, 7, 9, 11),
          "Minor": (0, 2, 3, 5, 7, 8, 10),
          "Dorian": (0, 2, 3, 5, 7, 9, 10),
          "Phrygian": (0, 1, 3, 5, 7, 8, 10),
          "Lydian": (0, 2, 4, 6, 7, 9, 11),
          "Mixolydian": (0, 2, 4, 5, 7, 9, 10),
          "Pentatonic major": (0, 2, 4, 7, 9),
          "Pentatonic minor": (0, 3, 5, 7, 10),
          "Blues": (0, 3, 5, 6, 7, 10)}
KEYS = list(SEMITONES)
DEFAULT_TRACKS = [
    {"name": "Lead", "instrument": "Square lead", "octave": 6,
     "gain": 0.45, "pan": 0.15, "tone": 1.0, "reverb": 0.3, "delay": 0.2},
    {"name": "Bass", "instrument": "Saw bass", "octave": 3, "gain": 0.65,
     "pan": 0.0, "tone": 0.55},
    {"name": "Chords", "instrument": "Warm pad", "octave": 5,
     "gain": 0.30, "pan": -0.2, "tone": 0.8, "reverb": 0.4},
    {"name": "Drums", "instrument": "Noise drums", "octave": 2,
     "gain": 0.50, "pan": 0.0},
]


def cells_to_notes(cells, base, rows=128):
    """Join cells that sit side by side into long notes."""
    by_row = {}
    for row, step in cells:
        by_row.setdefault(int(row), set()).add(int(step))
    notes = []
    for row, steps in by_row.items():
        midi = int(base) + (int(rows) - 1 - row)
        ordered = sorted(steps)
        start = previous = ordered[0]
        for step in ordered[1:]:
            if step == previous + 1:
                previous = step
                continue
            notes.append((start, midi, previous - start + 1))
            start = previous = step
        notes.append((start, midi, previous - start + 1))
    notes.sort(key=lambda item: (item[0], item[1]))
    return notes


# --- music theory helpers --------------------------------------------------
NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A",
              "A#", "B"]
ROMAN_DEGREES = ("I", "II", "III", "IV", "V", "VI", "VII")
CHORD_TEMPLATES = (
    ("maj", (0, 4, 7)), ("min", (0, 3, 7)), ("dim", (0, 3, 6)),
    ("aug", (0, 4, 8)), ("sus2", (0, 2, 7)), ("sus4", (0, 5, 7)),
    ("5", (0, 7)), ("maj7", (0, 4, 7, 11)), ("min7", (0, 3, 7, 10)),
    ("7", (0, 4, 7, 10)), ("m7b5", (0, 3, 6, 10)), ("add9", (0, 2, 4, 7)),
)
CHORD_SUFFIX = {"maj": "", "min": "m", "dim": "°", "aug": "+",
                "sus2": "sus2", "sus4": "sus4", "5": "5",
                "maj7": "maj7", "min7": "m7", "7": "7",
                "m7b5": "m7b5", "add9": "add9"}
CHORD_THIRDS = {"maj": 4, "min": 3, "dim": 3, "aug": 4, "maj7": 4,
                "min7": 3, "7": 4, "m7b5": 3, "sus2": 2, "sus4": 5,
                "5": 7, "add9": 4}
CHORD_LOOPS = [("I V vi IV", (0, 4, 5, 3)),
               ("vi IV I V", (5, 3, 0, 4)),
               ("ii V I", (1, 4, 0)),
               ("I vi ii V", (0, 5, 1, 4)),
               ("12-bar blues", (0, 0, 0, 0, 3, 3, 0, 0, 4, 3, 0, 4)),
               ("i VI III VII", (0, 5, 2, 6))]
DRUM_STYLES = {
    "Four on the floor": [(0, 0), (2, 0), (4, 0), (6, 0), (1, 2), (3, 2),
                          (5, 2), (7, 2), (2, 3), (6, 3)],
    "Backbeat": [(0, 0), (4, 0), (2, 1), (6, 1), (1, 2), (3, 2), (5, 2),
                 (7, 2)],
    "One-drop": [(4, 0), (4, 1), (2, 2), (6, 2)],
    "Boom-bap": [(0, 0), (3, 0), (2, 1), (6, 1), (1, 2), (3, 2), (5, 2),
                 (7, 2)],
    "Swing ride": [(0, 0), (0, 2), (2, 1), (2, 2), (4, 2), (6, 1), (6, 2),
                   (3, 2), (7, 2)],
}


def chord_name(root_pc, quality):
    """The name of a chord: C, Am, G7, Dm7, Csus4 and so on."""
    return NOTE_NAMES[int(root_pc) % 12] + CHORD_SUFFIX.get(quality, "")


def detect_chord(midis):
    """The chord that a group of notes makes, or None. Returns a dict."""
    pcs = {int(midi) % 12 for midi in midis}
    if not pcs:
        return None
    best = None
    for root in range(12):
        for quality, intervals in CHORD_TEMPLATES:
            tones = {(root + step) % 12 for step in intervals}
            score = (len(pcs & tones) - 0.5 * len(pcs - tones)
                     - 0.5 * len(tones - pcs))
            if best is None or score > best[0] + 1e-9:
                best = (score, root, quality, tones)
    if best is None or best[0] < 1.0:
        return None
    _score, root, quality, tones = best
    return {"root": root, "quality": quality,
            "name": chord_name(root, quality), "pcs": tones}


def diatonic_chords(scale):
    """The triads that fit a scale: [(roman, root_pc, intervals, quality)]."""
    notes = tuple(int(v) for v in (scale or (0, 2, 4, 5, 7, 9, 11)))
    count = len(notes)
    out = []
    for degree in range(min(7, count)):
        root = notes[degree]
        third = notes[(degree + 2) % count] + (12 if degree + 2 >= count else 0)
        fifth = notes[(degree + 4) % count] + (12 if degree + 4 >= count else 0)
        intervals = (0, third - root, fifth - root)
        if intervals[1:] == (4, 7):
            quality = "maj"
        elif intervals[1:] == (3, 7):
            quality = "min"
        elif intervals[1:] == (3, 6):
            quality = "dim"
        elif intervals[1:] == (4, 8):
            quality = "aug"
        else:
            quality = "maj" if intervals[1] >= 4 else "min"
        numeral = ROMAN_DEGREES[degree]
        if quality == "maj":
            roman = numeral
        else:
            roman = numeral.lower()
            if quality == "dim":
                roman += "°"
            elif quality == "aug":
                roman += "+"
        out.append((roman, root, intervals, quality))
    return out


def loop_chords(name, key_index=0, scale=(0, 2, 4, 5, 7, 9, 11), bars=None):
    """The chords of a named loop in a key: [(root_pc, intervals, name)]."""
    notes = tuple(int(v) for v in (scale or (0, 2, 4, 5, 7, 9, 11)))
    chords = diatonic_chords(notes)
    degrees = next((tuple(deg) for label, deg in CHORD_LOOPS
                    if label == name), None)
    if degrees is None:
        degrees = (0, 4, 5, 3)
    if bars is None:
        bars = len(degrees)
    key = int(key_index) % 12
    blues = name == "12-bar blues"
    out = []
    for index in range(max(1, int(bars))):
        degree = degrees[index % len(degrees)] % len(chords)
        _roman, root, intervals, quality = chords[degree]
        if blues and degree in (0, 3, 4):
            intervals, quality = (0, 4, 7, 10), "7"
        pc = (int(root) + key) % 12
        out.append((pc, tuple(intervals), chord_name(pc, quality)))
    return out


CHORD_STYLES = {"Letters": "letters", "Numbers": "numbers",
                "Roman numerals": "roman"}
_chord_style = "letters"


def chord_name_style():
    """How chords are named: letters, numbers or Roman numerals."""
    return _chord_style


def set_chord_name_style(style):
    """Choose how chords are named, at any time. Returns the choice."""
    global _chord_style
    text = str(style or "").strip()
    key = CHORD_STYLES.get(text) or text.lower()
    if key not in ("letters", "numbers", "roman"):
        key = "letters"
    _chord_style = key
    return key


def _degree_number(degree, quality):
    """A chord as a number: 1, 4, 6m or 7°."""
    number = str(int(degree) + 1)
    if quality in ("min", "min7", "m7b5"):
        number += "m"
    elif quality == "dim":
        number += "°"
    return number


def _degree_text(degree, roman, root, quality, key_index=0):
    """One chord of the key as text, in the chosen style."""
    style = chord_name_style()
    if style == "numbers":
        return _degree_number(degree, quality)
    if style == "roman":
        return roman
    return chord_name((int(root) + int(key_index)) % 12, quality)


def loop_labels(name, key_index=0, scale=None, bars=None):
    """The chords of a named loop as a list, in the chosen style.

    The same loop reads C G Am F as letters, 1 4 6m 5 as numbers and
    I V vi IV as Roman numerals.
    """
    notes = tuple(int(v) for v in (scale or (0, 2, 4, 5, 7, 9, 11)))
    chords = diatonic_chords(notes)
    degrees = next((tuple(deg) for label, deg in CHORD_LOOPS
                    if label == name), None)
    if degrees is None:
        degrees = (0, 4, 5, 3)
    if bars is None:
        bars = len(degrees)
    blues = name == "12-bar blues"
    labels = []
    for index in range(max(1, int(bars))):
        degree = degrees[index % len(degrees)] % len(chords)
        roman, root, _intervals, quality = chords[degree]
        if blues and degree in (0, 3, 4):
            quality = "7"
        text = _degree_text(degree, roman, root, quality, key_index)
        if not labels or labels[-1] != text:
            labels.append(text)
    return labels


def loop_text(name, key_index=0, scale=None, bars=None):
    """The chords of a named loop as one line, in the chosen style."""
    return " ".join(loop_labels(name, key_index, scale, bars))


def bar_chords_from_cells(cells, base, rows, bars):
    """The chord of each bar from the cells of a track: [dict or None]."""
    by_bar = {}
    for row, step in cells:
        bar = int(step) // STEPS_PER_BAR
        midi = int(base) + (int(rows) - 1 - int(row))
        by_bar.setdefault(bar, []).append(midi)
    return [detect_chord(by_bar.get(bar, [])) for bar in range(int(bars))]


def nearest_allowed(midi, allowed_pcs):
    """The nearest note with a pitch class in allowed_pcs, or None."""
    allowed = {int(v) % 12 for v in (allowed_pcs or ())}
    if not allowed or int(midi) % 12 in allowed:
        return int(midi)
    for distance in range(1, 7):
        for sign in (1, -1):
            candidate = int(midi) + sign * distance
            if 0 <= candidate <= 127 and candidate % 12 in allowed:
                return candidate
    return None


def check_notes(notes, scale, key=0, chords=None):
    """Find notes out of the key or that fight the chord on a strong beat.

    notes: [(step, midi, length)]; chords: one dict (or None) for each bar.
    Returns [{"step", "midi", "bar", "reason", "allowed"}].
    """
    scale = tuple(int(v) for v in (scale or ()))
    key = int(key)
    key_pcs = {(key + step) % 12 for step in scale} if scale else set()
    issues = []
    for entry in notes:
        step, midi = int(entry[0]), int(entry[1])
        bar = step // STEPS_PER_BAR
        chord = chords[bar] if chords and 0 <= bar < len(chords) else None
        pc = midi % 12
        strong = step % 4 == 0
        if key_pcs and pc not in key_pcs:
            allowed = set(chord["pcs"]) if chord else set(key_pcs)
            issues.append({"step": step, "midi": midi, "bar": bar,
                           "reason": "out of key", "allowed": allowed})
        elif chord is not None and strong and pc not in chord["pcs"]:
            issues.append({"step": step, "midi": midi, "bar": bar,
                           "reason": "not in the chord",
                           "allowed": set(chord["pcs"])})
    return issues


def bass_lock_line(chords, bars, base=36):
    """Root notes on the strong beats (beats 1 and 3) of each bar."""
    out = []
    base = int(base)
    for bar in range(int(bars)):
        chord = chords[bar] if chords and bar < len(chords) else None
        if chord is None:
            continue
        root = base + (int(chord["root"]) - base) % 12
        for step in (0, 4):
            out.append((bar * STEPS_PER_BAR + step, root, 3))
    return out


def walking_bass_line(chords, bars, base=36, scale=None, key=0):
    """A walking bass in quarter notes: root, third, fifth, then a step to
    the next root. The step stays in the scale when a scale is given."""
    out = []
    base = int(base)
    bars = int(bars)
    allowed = ({(int(key) + int(v)) % 12 for v in scale}
               if scale else set())
    roots = []
    for bar in range(bars):
        chord = chords[bar] if chords and bar < len(chords) else None
        roots.append(int(chord["root"]) if chord else None)
    for bar in range(bars):
        pc = roots[bar]
        if pc is None:
            continue
        chord = chords[bar]
        third = CHORD_THIRDS.get(chord["quality"], 4)
        low = base + (pc - base) % 12
        next_pc = next((roots[i] for i in range(bar + 1, bars)
                        if roots[i] is not None), pc)
        next_low = base + (next_pc - base) % 12
        if next_low == low:
            approach = low + 7
        else:
            up = next_low > low
            approach = next_low - 1 if up else next_low + 1
            if allowed:
                step_dir = -1 if up else 1
                for _ in range(6):
                    if (approach % 12 in allowed
                            and approach != next_low):
                        break
                    approach += step_dir
        for step, note in ((0, low), (2, low + third), (4, low + 7),
                           (6, approach)):
            out.append((bar * STEPS_PER_BAR + step,
                        max(0, min(127, note)), 2))
    return out


def harmonise_notes(notes, scale, key=0, bars=None, base=60):
    """Add smooth chords under a melody: one chord per bar, the chord that
    fits the bar best, with the inversion that moves the least."""
    notes = [(int(entry[0]), int(entry[1])) for entry in notes]
    if not notes:
        return []
    if bars is None:
        bars = max(step // STEPS_PER_BAR for step, _midi in notes) + 1
    chords = diatonic_chords(scale)
    if not chords:
        return []
    out = []
    previous = None
    for bar in range(max(1, int(bars))):
        pcs = {midi % 12 for step, midi in notes
               if step // STEPS_PER_BAR == bar}
        best = None
        for _roman, root, intervals, _quality in chords:
            tones = {(int(key) + root + iv) % 12 for iv in intervals}
            score = len(pcs & tones)
            if best is None or score > best[0]:
                best = (score, root, intervals)
        if best is None:
            continue
        _score, root, intervals = best
        low = int(base) + (int(root) + int(key)) % 12
        triad = [low + iv for iv in intervals]
        options = [[note + shift for note in triad] for shift in (-12, 0, 12)]
        if previous is not None:
            voicing = min(options, key=lambda chord: sum(
                abs(a - b) for a, b in zip(chord, previous)))
        else:
            voicing = options[1]
        previous = voicing
        for note in voicing:
            out.append((bar * STEPS_PER_BAR, max(0, min(127, note)), 7))
    return out


def drum_style_hits(name, bars):
    """One drum style as hits (step, piece) for each bar."""
    pattern = DRUM_STYLES.get(name, DRUM_STYLES["Backbeat"])
    return [(bar * STEPS_PER_BAR + step, piece)
            for bar in range(max(1, int(bars))) for step, piece in pattern]


class NoteGrid(QWidget):
    """A piano-roll grid over the full MIDI range: click or drag to place notes."""

    ROW_HEIGHT = 16
    changed = pyqtSignal()

    def __init__(self, rows=128, steps=16, drums=False, base=0, parent=None):
        super().__init__(parent)
        self.rows = int(rows)
        self.steps = int(steps)
        self.drums = bool(drums)
        self.base = int(base)
        self.cells = set()
        self.note_length = 1
        self.chord_rows = ()
        self.allowed_rows = None
        self._last = None
        self._erase = False
        self.setMinimumSize(self.steps * 22 + 54,
                            self.rows * self.ROW_HEIGHT + 8)
        self.setMouseTracking(True)

    def set_cells(self, cells):
        cells = set(cells)
        if cells == self.cells:
            return
        self.cells = cells
        self.update()
        self.changed.emit()

    def resize_steps(self, steps):
        self.steps = max(1, int(steps))
        kept = {(row, step) for row, step in self.cells
                if step < self.steps}
        lost = kept != self.cells
        self.cells = kept
        self.setMinimumWidth(self.steps * 22 + 54)
        self.update()
        if lost:
            self.changed.emit()

    def _cell_at(self, x, y):
        cell_w = max(6.0, (self.width() - 54) / float(self.steps))
        cell_h = max(6.0, (self.height() - 6) / float(self.rows))
        col = int((x - 50) // cell_w)
        row = int((y - 3) // cell_h)
        if 0 <= col < self.steps and 0 <= row < self.rows:
            return row, col
        return None

    def _row_label(self, row):
        if self.drums:
            piece = self.rows - 1 - row
            return DRUM_NAMES[piece] if 0 <= piece < len(DRUM_NAMES) else ""
        midi = self.base + (self.rows - 1 - row)
        return SEMITONES[midi % 12] + str(midi // 12 - 1)

    def _row_midi(self, row):
        return self.base + (self.rows - 1 - row)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), QColor("#18181b"))
        cell_w = (self.width() - 54) / float(self.steps)
        cell_h = (self.height() - 6) / float(self.rows)
        painter.setFont(self.font())
        for row in range(self.rows):
            y = 3 + row * cell_h
            midi = self._row_midi(row)
            black = (not self.drums) and (midi % 12) in (1, 3, 6, 8, 10)
            label = self._row_label(row)
            painter.setPen(QColor("#d4d4d8") if not self.drums and midi % 12 == 0
                          else QColor("#8a8a93"))
            painter.drawText(QRectF(2, y, 46, cell_h),
                             Qt.AlignmentFlag.AlignVCenter |
                             Qt.AlignmentFlag.AlignRight, label)
            for col in range(self.steps):
                x = 50 + col * cell_w
                dark = (col // 4) % 2 == 0
                if black:
                    base = QColor("#17171a") if dark else QColor("#1d1d21")
                else:
                    base = QColor("#202024") if dark else QColor("#27272b")
                painter.fillRect(QRectF(x, y, cell_w, cell_h), base)
                if (row, col) in self.cells:
                    painter.fillRect(QRectF(x + 1, y + 1, cell_w - 2,
                                            cell_h - 2),
                                     QColor("#facc15"))
            if not self.drums and midi % 12 == 0:
                painter.setPen(QPen(QColor("#3f3f46"), 1))
                painter.drawLine(50, int(y), int(self.width()), int(y))
        painter.setPen(QPen(QColor("#3f3f46"), 1))
        for col in range(self.steps + 1):
            x = 50 + col * cell_w
            painter.drawLine(int(x), 3, int(x), int(3 + self.rows * cell_h))

    def _paint(self, pos, erase=False):
        cell = self._cell_at(pos.x(), pos.y())
        if cell is None:
            return
        row, col = cell
        if self._last == cell:
            return
        self._last = cell
        before = len(self.cells)
        if erase or cell in self.cells:
            self.cells.discard(cell)
            self.update()
            if len(self.cells) != before:
                self.changed.emit()
            return
        if self.allowed_rows and row not in self.allowed_rows:
            row = min(self.allowed_rows, key=lambda r: (abs(r - row), r))
        offsets = (0,) if self.drums else (0,) + tuple(self.chord_rows)
        for offset in offsets:
            target = row - int(offset)
            if 0 <= target < self.rows:
                for add in range(max(1, int(self.note_length))):
                    if col + add < self.steps:
                        self.cells.add((target, col + add))
        self.update()
        if len(self.cells) != before:
            self.changed.emit()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._last = None
            self._erase = bool(event.modifiers() &
                               Qt.KeyboardModifier.ShiftModifier)
            self._paint(event.position(), self._erase)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._paint(event.position(), self._erase)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._last = None
        super().mouseReleaseEvent(event)


SWING_FEELS = (("Straight", 0), ("Light 55/45", 20),
               ("Triplet 66/33", 64))


# ---------------------------------------------------------------------------
# Speakers and headphones for preview playback
# ---------------------------------------------------------------------------

_AUDIO_OUTPUT_ID = ""


def audio_output_devices():
    """Read the speakers and headphones that this computer has now."""
    try:
        from PyQt6.QtMultimedia import QMediaDevices
        raw = QMediaDevices.audioOutputs()
    except Exception:
        return []
    devices = []
    for device in raw:
        try:
            if device.isNull():
                continue
            ident = bytes(device.id()).decode("utf-8", "replace")
            name = str(device.description() or "").strip() or "Audio output"
            devices.append({"id": ident, "name": name,
                            "default": bool(device.isDefault()),
                            "device": device})
        except Exception:
            continue
    return devices


def remember_audio_output(device_id):
    """Keep the picked speaker for the next editor that opens."""
    global _AUDIO_OUTPUT_ID
    _AUDIO_OUTPUT_ID = str(device_id or "")


def preferred_audio_output():
    """The saved output id, or an empty string for the system default."""
    return _AUDIO_OUTPUT_ID


def audio_output_device(device_id):
    """The live Qt output with this id, or None when it is not present."""
    wanted = str(device_id or "")
    if not wanted:
        return None
    for item in audio_output_devices():
        if item["id"] == wanted:
            return item["device"]
    return None


def apply_audio_output(output, device_id):
    """Send a sound player to the picked output, or to the system default."""
    if output is None:
        return False
    try:
        from PyQt6.QtMultimedia import QMediaDevices
        if device_id:
            device = audio_output_device(device_id)
            if device is None:
                return False
        else:
            device = QMediaDevices.defaultAudioOutput()
            if device is None or device.isNull():
                return False
        output.setDevice(device)
        return True
    except Exception:
        return False


def fill_audio_output_combo(combo, wanted_id=""):
    """Scan the outputs again and fill the picker.

    Keep wanted_id when it still exists. Otherwise select the system default.
    Return the devices that were found.
    """
    wanted = str(wanted_id or _AUDIO_OUTPUT_ID or "")
    devices = audio_output_devices()
    combo.blockSignals(True)
    try:
        combo.clear()
        if not devices:
            combo.addItem("System default", "")
            combo.setCurrentIndex(0)
            return []
        default_row = 0
        picked_row = -1
        for row, item in enumerate(devices):
            label = item["name"]
            if item["default"]:
                label += "  (Default)"
                default_row = row
            combo.addItem(label, item["id"])
            if wanted and item["id"] == wanted:
                picked_row = row
        combo.setCurrentIndex(picked_row if picked_row >= 0 else default_row)
    finally:
        combo.blockSignals(False)
    return devices


class MusicStudioDialog(QDialog):
    """Tracks, a grid for each, and a mix that opens in the audio tab."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Music Studio")
        self.setMinimumSize(1100, 720)
        self.sound = None
        self.rate = 44100
        self.spec_result = None
        self.tracks = []
        self._loading = False
        self._surprise_seed = 5
        self._player = None
        self._audio_out = None
        self._output_devices = []
        self._preview_buffer = None
        self._preview_playing = False
        # What the player holds now: "preview" for Play, "riff" for a new
        # sound, or "" when it is stopped.
        self._preview_role = ""
        root = QVBoxLayout(self)
        note = QLabel(
            "Click a grid to put notes in. Drag to draw a run, hold Shift to "
            "rub notes out. Length holds a note for more steps, and Chord "
            "adds the other notes of a chord. The mix opens in the audio "
            "editor, where you can cut it, add effects and save it.")
        note.setWordWrap(True)
        note.setStyleSheet("color: #a1a1aa;")
        root.addWidget(note)

        top = QHBoxLayout()
        self.spin_bpm = QSpinBox()
        self.spin_bpm.setRange(40, 240)
        self.spin_bpm.setValue(112)
        self.spin_bars = QSpinBox()
        self.spin_bars.setRange(1, 8)
        self.spin_bars.setValue(2)
        self.spin_bars.valueChanged.connect(self._bars_changed)
        self.spin_swing = QSpinBox()
        self.spin_swing.setRange(0, 70)
        self.spin_swing.setSuffix(" %")
        self.spin_swing.setToolTip("Push every second step a little later")
        self.spin_human = QSpinBox()
        self.spin_human.setRange(0, 100)
        self.spin_human.setSuffix(" %")
        self.spin_human.setToolTip("Tiny changes in time and touch, like a player")
        top.addWidget(QLabel("Tempo (BPM):"))
        top.addWidget(self.spin_bpm)
        top.addWidget(QLabel("Bars:"))
        top.addWidget(self.spin_bars)
        top.addWidget(QLabel("Swing:"))
        top.addWidget(self.spin_swing)
        top.addWidget(QLabel("Human:"))
        top.addWidget(self.spin_human)
        top.addStretch(1)
        root.addLayout(top)

        mix_row = QHBoxLayout()
        self.spin_master = QSpinBox()
        self.spin_master.setRange(0, 120)
        self.spin_master.setValue(90)
        self.spin_master.setSuffix(" %")
        self.spin_master.setToolTip(
            "The level that goes into the master chain")
        self.spin_reverb = QSpinBox()
        self.spin_reverb.setRange(0, 100)
        self.spin_reverb.setValue(20)
        self.spin_reverb.setSuffix(" %")
        self.spin_reverb.setToolTip("The room around the whole sample")
        self.spin_delay = QSpinBox()
        self.spin_delay.setRange(0, 90)
        self.spin_delay.setSuffix(" %")
        self.spin_delay.setToolTip("An echo timed to the tempo")
        self.combo_key = QComboBox()
        self.combo_key.addItems(KEYS)
        self.combo_scale = QComboBox()
        self.combo_scale.addItems(list(SCALES))
        self.combo_scale.setCurrentText("Major")
        self.check_snap = QCheckBox("Snap new notes to the key")
        mix_row.addWidget(QLabel("Master:"))
        mix_row.addWidget(self.spin_master)
        mix_row.addWidget(QLabel("Reverb:"))
        mix_row.addWidget(self.spin_reverb)
        mix_row.addWidget(QLabel("Delay:"))
        mix_row.addWidget(self.spin_delay)
        mix_row.addWidget(QLabel("Key:"))
        mix_row.addWidget(self.combo_key)
        mix_row.addWidget(self.combo_scale)
        mix_row.addStretch(1)
        root.addLayout(mix_row)

        snap_row = QHBoxLayout()
        snap_row.addWidget(self.check_snap)
        snap_row.addStretch(1)
        root.addLayout(snap_row)

        master_row = QHBoxLayout()
        self.spin_width = QSpinBox()
        self.spin_width.setRange(0, 200)
        self.spin_width.setValue(100)
        self.spin_width.setSuffix(" %")
        self.spin_width.setToolTip("Stereo width: 0 % is mono, 200 % is wide")
        self.spin_glue = QSpinBox()
        self.spin_glue.setRange(0, 100)
        self.spin_glue.setSuffix(" %")
        self.spin_glue.setToolTip(
            "A gentle compressor on the whole tune that holds it together")
        self.combo_loud = QComboBox()
        self.combo_loud.addItems(list(LOUDNESS_TARGETS))
        self.combo_loud.setToolTip(
            "The loudness the master aims for. A streaming service turns a "
            "louder tune down to this same level, so more is not better.")
        self.label_meter = QLabel("Loudness: --")
        self.label_meter.setToolTip(
            "The loudness and the peak of the tune that was made last")
        master_row.addWidget(QLabel("Width:"))
        master_row.addWidget(self.spin_width)
        master_row.addWidget(QLabel("Glue:"))
        master_row.addWidget(self.spin_glue)
        master_row.addWidget(QLabel("Master aim:"))
        master_row.addWidget(self.combo_loud)
        master_row.addStretch(1)
        master_row.addWidget(self.label_meter)
        root.addLayout(master_row)

        tools = QHBoxLayout()
        self.combo_preset = QComboBox()
        self.combo_preset.addItems(["(choose a sample)"] + PRESET_NAMES)
        self.combo_preset.currentTextChanged.connect(self._load_preset)
        tools.addWidget(QLabel("Sample:"))
        tools.addWidget(self.combo_preset)
        b_demo = QPushButton("Demo Sample")
        b_demo.clicked.connect(self._load_demo)
        b_surprise = QPushButton("Surprise Me")
        b_surprise.setToolTip("A new sample in the key and the scale")
        b_surprise.clicked.connect(self._surprise)
        b_clear = QPushButton("Clear Track")
        b_clear.clicked.connect(self._clear_track)
        b_clear_all = QPushButton("Clear All")
        b_clear_all.clicked.connect(self._clear_all)
        for button in (b_demo, b_surprise, b_clear, b_clear_all):
            tools.addWidget(button)
        tools.addStretch(1)
        root.addLayout(tools)

        chord_row = QHBoxLayout()
        self.combo_style = QComboBox()
        self.combo_style.addItems(list(CHORD_STYLES))
        self.combo_style.setToolTip(
            "How the chords are written: letter names, numbers or Roman "
            "numerals")
        self.combo_style.currentTextChanged.connect(self._style_changed)
        self.combo_loop = QComboBox()
        self.combo_loop.setToolTip(
            "A chord loop for the bars, in the key and the scale")
        self._fill_loop_list()
        btn_loop = QPushButton("Add Loop")
        btn_loop.setToolTip("Put the chord loop in the chords track")
        btn_loop.clicked.connect(self._add_loop)
        chord_row.addWidget(QLabel("Chords as:"))
        chord_row.addWidget(self.combo_style)
        chord_row.addWidget(QLabel("Chord loop:"))
        chord_row.addWidget(self.combo_loop)
        chord_row.addWidget(btn_loop)
        chord_row.addStretch(1)
        root.addLayout(chord_row)

        chord_pick_row = QHBoxLayout()
        chord_pick_row.addWidget(QLabel("Chord:"))
        self.chord_button_row = QHBoxLayout()
        self.chord_button_row.setSpacing(3)
        chord_pick_row.addLayout(self.chord_button_row)
        chord_pick_row.addStretch(1)
        root.addLayout(chord_pick_row)
        self.label_chords = QLabel("Chords over the bars: —")
        self.label_chords.setStyleSheet("color: #a1a1aa;")
        self.label_chords.setToolTip("The chord name of each bar")
        root.addWidget(self.label_chords)

        swing_row = QHBoxLayout()
        self.combo_swing_name = QComboBox()
        self.combo_swing_name.addItems([label for label, _value in SWING_FEELS])
        self.combo_swing_name.setToolTip("A named swing feel")
        self.combo_swing_name.currentTextChanged.connect(
            self._swing_name_changed)
        swing_row.addWidget(QLabel("Swing feel:"))
        swing_row.addWidget(self.combo_swing_name)
        swing_row.addSpacing(8)
        self.btn_bass_lock = QPushButton("Bass Lock")
        self.btn_bass_lock.setToolTip(
            "Put the root of each chord on the strong beats of the bass")
        self.btn_bass_lock.clicked.connect(
            lambda: self.bass_lock())
        self.btn_bass_walk = QPushButton("Walking Bass")
        self.btn_bass_walk.setToolTip(
            "Root, third, fifth, then a step to the next root, in quarter notes")
        self.btn_bass_walk.clicked.connect(
            lambda: self.walking_bass())
        self.btn_harmonise = QPushButton("Harmonise")
        self.btn_harmonise.setToolTip(
            "Add smooth chords under the melody of the active track")
        self.btn_harmonise.clicked.connect(lambda: self.harmonise())
        self.btn_check = QPushButton("Check Key")
        self.btn_check.setToolTip(
            "List notes out of the key or not in the chord, and move them")
        self.btn_check.clicked.connect(self._check_key)
        for widget in (self.btn_bass_lock, self.btn_bass_walk,
                       self.btn_harmonise, self.btn_check):
            swing_row.addWidget(widget)
        swing_row.addStretch(1)
        root.addLayout(swing_row)

        arrange_row = QHBoxLayout()
        self.combo_drum_style = QComboBox()
        self.combo_drum_style.addItems(list(DRUM_STYLES))
        self.combo_drum_style.setToolTip("A one-click drum pattern")
        btn_drums = QPushButton("Fill Drums")
        btn_drums.setToolTip(
            "Put the drum style in the drum track for all the bars")
        btn_drums.clicked.connect(lambda: self.fill_drums())
        self.btn_repeat = QPushButton("Repeat Bars")
        self.btn_repeat.setToolTip(
            "Double the bars and copy every note into the new half")
        self.btn_repeat.clicked.connect(lambda: self.repeat_bars())
        self.btn_fill = QPushButton("Add Fill")
        self.btn_fill.setToolTip("Add a drum fill on the last bar")
        self.btn_fill.clicked.connect(lambda: self.add_fill())
        self.btn_build = QPushButton("Build && Drop")
        self.btn_build.setToolTip(
            "Take the drums out of the middle bars so the last bar drops in")
        self.btn_build.clicked.connect(lambda: self.build_drop())
        self.btn_layers = QPushButton("Layer Map")
        self.btn_layers.setToolTip("Show the layers and which one is missing")
        self.btn_layers.clicked.connect(self._show_layer_map)
        arrange_row.addWidget(QLabel("Drum style:"))
        arrange_row.addWidget(self.combo_drum_style)
        arrange_row.addWidget(btn_drums)
        for widget in (self.btn_repeat, self.btn_fill, self.btn_build):
            arrange_row.addWidget(widget)
        arrange_row.addStretch(1)
        root.addLayout(arrange_row)

        files_row = QHBoxLayout()
        b_import = QPushButton("Import Notes...")
        b_import.setToolTip("Read a MIDI or MusicXML file into the grid")
        b_import.clicked.connect(self._import_notes)
        b_bank = QPushButton("Load SoundFont / SFZ...")
        b_bank.setToolTip("Use the sounds of an .sf2 or .sfz file on a new track")
        b_bank.clicked.connect(self._load_instrument)
        b_open = QPushButton("Open Sample...")
        b_open.setToolTip("Open a saved Music Studio sample")
        b_open.clicked.connect(self._open_song)
        b_save = QPushButton("Save Sample...")
        b_save.setToolTip("Save the tracks and notes as a project file")
        b_save.clicked.connect(self._save_song)
        b_stems = QPushButton("Export Stems...")
        b_stems.setToolTip("Write one WAV file for each track")
        b_stems.clicked.connect(self._export_stems)
        files_row.addWidget(b_import)
        files_row.addWidget(b_bank)
        files_row.addWidget(b_open)
        files_row.addStretch(1)
        root.addLayout(files_row)

        stems_row = QHBoxLayout()
        stems_row.addWidget(b_save)
        stems_row.addWidget(b_stems)
        stems_row.addStretch(1)
        root.addLayout(stems_row)

        tabs_row = QHBoxLayout()
        self.tabs = QTabWidget()
        tabs_row.addWidget(self.tabs, 1)
        b_add = QPushButton("Add Track")
        b_add.setToolTip("Add another track, up to eight")
        b_add.clicked.connect(lambda: self._add_track({}))
        tabs_row.addWidget(b_add, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(tabs_row, 1)

        buttons = QDialogButtonBox()
        self.preview_button = buttons.addButton(
            "Play", QDialogButtonBox.ButtonRole.ActionRole)
        self.preview_button.setToolTip(
            "Hear the sample now, without making a sound tab")
        self.preview_button.clicked.connect(self._toggle_preview)
        self.check_loop = QCheckBox("Loop")
        self.check_loop.setToolTip(
            "Play the sample again and again until you press Stop")
        self.check_loop.toggled.connect(self._loop_changed)
        self.combo_output = QComboBox()
        self.combo_output.setMinimumWidth(190)
        self.combo_output.setMaximumWidth(270)
        self.combo_output.setToolTip(
            "Pick the speakers or headphones for preview sound. "
            "The list is read again each time Music Studio opens.")
        parent = self.parent()
        wanted_output = str(getattr(parent, "audio_output_id", "") or "")
        self._output_devices = fill_audio_output_combo(
            self.combo_output, wanted_output)
        self.combo_output.currentIndexChanged.connect(self._output_changed)
        cancel = buttons.addButton("Cancel",
                                   QDialogButtonBox.ButtonRole.RejectRole)
        cancel.clicked.connect(self.reject)
        make = buttons.addButton("Make the Sound",
                                 QDialogButtonBox.ButtonRole.AcceptRole)
        make.setObjectName("primary")
        make.clicked.connect(self._accept)
        self.save_button = buttons.addButton(
            "Save WAV...", QDialogButtonBox.ButtonRole.ActionRole)
        self.save_button.clicked.connect(self._save_wav)
        self.midi_button = buttons.addButton(
            "Save MIDI...", QDialogButtonBox.ButtonRole.ActionRole)
        self.midi_button.clicked.connect(self._save_midi)
        foot = QHBoxLayout()
        foot.addWidget(self.check_loop)
        foot.addWidget(self.btn_layers)
        foot.addSpacing(10)
        foot.addWidget(QLabel("Listen through:"))
        foot.addWidget(self.combo_output)
        foot.addStretch(1)
        foot.addWidget(buttons)
        root.addLayout(foot)

        self.check_snap.toggled.connect(self._snap_changed)
        self.combo_key.currentIndexChanged.connect(self._snap_changed)
        self.combo_scale.currentIndexChanged.connect(self._snap_changed)
        for settings in DEFAULT_TRACKS:
            self._add_track(settings)
        for control in (self.spin_bpm, self.spin_bars, self.spin_swing,
                        self.spin_human, self.spin_master, self.spin_reverb,
                        self.spin_delay, self.spin_width, self.spin_glue):
            control.valueChanged.connect(self._stop_preview)
        self.combo_loud.currentIndexChanged.connect(self._stop_preview)
        self._rebuild_chord_buttons()
        self.update_chord_names()
        self._size_for_screen()

    def _size_for_screen(self):
        """Open tall and wide, but never past the screen."""
        width, height = 1400, 940
        screen = QGuiApplication.primaryScreen()
        area = screen.availableGeometry() if screen is not None else None
        if area is not None and area.width() > 0 and area.height() > 0:
            width = min(width, int(area.width() * 0.80))
            height = min(height, int(area.height() * 0.88))
        self.resize(max(1100, width), max(720, height))

    def _fit_grid(self, track):
        """Make the roll as wide as its view, so a wider window shows more."""
        grid, scroll = track["grid"], track["scroll"]
        want = max(grid.minimumWidth(), scroll.viewport().width())
        if grid.width() != want:
            grid.resize(want, grid.height())

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Resize:
            for track in getattr(self, "tracks", []):
                if track["scroll"].viewport() is watched:
                    self._fit_grid(track)
                    break
        return super().eventFilter(watched, event)

    # --- tracks ---------------------------------------------------------
    def _add_track(self, settings=None):
        if len(self.tracks) >= MAX_TRACKS:
            return None
        settings = dict(settings or {})
        index = len(self.tracks)
        name = settings.get("name") or "Track %d" % (index + 1)
        page = QWidget()
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(6, 6, 6, 6)

        row1 = QHBoxLayout()
        combo = QComboBox()
        for _family, names in INSTRUMENT_GROUPS:
            combo.addItems(names)
        wanted = str(settings.get("instrument") or "Square lead")
        if combo.findText(wanted) < 0:
            combo.addItem(wanted)
        combo.setCurrentText(wanted)
        combo.setMinimumWidth(170)
        combo.setToolTip(
            "Each sound plays real sampled notes from the GeneralUser GS "
            "instrument file that comes with OmniPixel Studio")
        row1.addWidget(QLabel("Sound:"))
        row1.addWidget(combo)
        octave = QSpinBox()
        octave.setRange(1, 7)
        octave.setValue(int(settings.get("octave", 5)))
        row1.addWidget(QLabel("Octave:"))
        row1.addWidget(octave)
        gain = QSpinBox()
        gain.setRange(0, 150)
        gain.setValue(int(round(float(settings.get("gain", 0.6)) * 100)))
        gain.setSuffix(" %")
        row1.addWidget(QLabel("Level:"))
        row1.addWidget(gain)
        pan = QSpinBox()
        pan.setRange(-100, 100)
        pan.setValue(int(round(float(settings.get("pan", 0.0)) * 100)))
        pan.setSuffix(" L/R")
        row1.addWidget(QLabel("Pan:"))
        row1.addWidget(pan)
        row1.addStretch(1)
        page_layout.addLayout(row1)

        row2 = QHBoxLayout()
        tone = QSpinBox()
        tone.setRange(0, 100)
        tone.setValue(int(round(float(settings.get("tone", 1.0)) * 100)))
        tone.setSuffix(" %")
        tone.setToolTip("0 % is dark, 100 % is bright")
        row2.addWidget(QLabel("Tone:"))
        row2.addWidget(tone)
        compress = QSpinBox()
        compress.setRange(0, 100)
        compress.setValue(int(round(float(settings.get("compress", 0.0)) * 100)))
        compress.setSuffix(" %")
        compress.setToolTip(
            "Turn down the loud notes so the track sits even in the mix")
        row2.addWidget(QLabel("Comp:"))
        row2.addWidget(compress)
        reverb = QSpinBox()
        reverb.setRange(0, 100)
        reverb.setValue(int(round(float(settings.get("reverb", 0.0)) * 100)))
        reverb.setSuffix(" %")
        reverb.setToolTip("How much of this track goes to the room")
        row2.addWidget(QLabel("Reverb:"))
        row2.addWidget(reverb)
        delay = QSpinBox()
        delay.setRange(0, 100)
        delay.setValue(int(round(float(settings.get("delay", 0.0)) * 100)))
        delay.setSuffix(" %")
        delay.setToolTip("How much of this track goes to the echo")
        row2.addWidget(QLabel("Delay:"))
        row2.addWidget(delay)
        length = QSpinBox()
        length.setRange(1, 8)
        length.setValue(int(settings.get("length", 1)))
        length.setSuffix(" steps")
        length.setToolTip("How long a new note is")
        row2.addStretch(1)
        page_layout.addLayout(row2)

        row3 = QHBoxLayout()
        row3.addWidget(QLabel("Length:"))
        row3.addWidget(length)
        chord = QComboBox()
        chord.addItems([label for label, _rows in CHORD_CHOICES])
        row3.addWidget(QLabel("Chord:"))
        row3.addWidget(chord)
        row3.addStretch(1)
        page_layout.addLayout(row3)

        drums = is_drum_sound(combo.currentText())
        grid = NoteGrid(len(DRUM_NAMES) if drums else 128,
                        self.spin_bars.value() * STEPS_PER_BAR,
                        drums=drums, base=0)
        grid.note_length = length.value()
        grid.chord_rows = CHORD_CHOICES[chord.currentIndex()][1]
        scroll = QScrollArea()
        scroll.setWidget(grid)
        scroll.setWidgetResizable(False)
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        scroll.viewport().installEventFilter(self)
        page_layout.addWidget(scroll, 1)

        track = {"name": name, "page": page, "combo": combo,
                 "octave": octave, "gain": gain, "pan": pan, "tone": tone,
                 "compress": compress, "reverb": reverb, "delay": delay,
                 "length": length, "chord": chord, "grid": grid,
                 "scroll": scroll,
                 "sample": str(settings.get("sample") or "")}
        self.tracks.append(track)
        self.tabs.addTab(page, name)
        combo.currentTextChanged.connect(
            lambda text, i=index: self._set_instrument(i, text))
        combo.currentTextChanged.connect(
            lambda _text, i=index: self._audition(i))
        octave.valueChanged.connect(
            lambda value, i=index: self._set_octave(i, value))
        length.valueChanged.connect(
            lambda value, i=index: self._set_length(i, value))
        chord.currentIndexChanged.connect(
            lambda value, i=index: self._set_chord(i, value))
        for control in (octave, gain, pan, tone, compress, reverb, delay,
                        length):
            control.valueChanged.connect(self._stop_preview)
        # A new sound stops the preview itself, then plays its short riff.
        chord.currentIndexChanged.connect(self._stop_preview)
        grid.changed.connect(self._stop_preview)
        grid.changed.connect(self.update_chord_names)
        grid.allowed_rows = self._allowed_rows(grid)
        if settings.get("cells"):
            grid.set_cells({(int(row), int(step))
                            for row, step in settings["cells"]})
        if not drums:
            self._scroll_octave(index)
        return track

    def _bars_changed(self, value):
        for track in self.tracks:
            track["grid"].resize_steps(int(value) * STEPS_PER_BAR)
            self._fit_grid(track)
        if hasattr(self, "label_chords"):
            self.update_chord_names()

    def _clear_track(self):
        index = self.tabs.currentIndex()
        if 0 <= index < len(self.tracks):
            self.tracks[index]["grid"].set_cells(set())

    def _clear_all(self):
        for track in self.tracks:
            track["grid"].set_cells(set())

    def _set_instrument(self, index, text):
        if not 0 <= index < len(self.tracks):
            return
        track = self.tracks[index]
        grid = track["grid"]
        drums = is_drum_sound(text)
        rows = len(DRUM_NAMES) if drums else 128
        if grid.drums == drums and grid.rows == rows:
            return
        cells = {(row, step) for row, step in grid.cells if row < rows}
        new_grid = NoteGrid(rows, grid.steps, drums=drums, base=0)
        new_grid.cells = cells
        new_grid.note_length = grid.note_length
        new_grid.chord_rows = grid.chord_rows
        new_grid.allowed_rows = self._allowed_rows(new_grid)
        new_grid.changed.connect(self._stop_preview)
        new_grid.changed.connect(self.update_chord_names)
        old = track["scroll"].takeWidget()
        if old is not None:
            old.deleteLater()
        track["scroll"].setWidget(new_grid)
        track["grid"] = new_grid
        self._fit_grid(track)

    def _set_octave(self, index, value):
        if not 0 <= index < len(self.tracks):
            return
        grid = self.tracks[index]["grid"]
        grid.allowed_rows = self._allowed_rows(grid)
        grid.update()
        self._scroll_octave(index)

    def _scroll_octave(self, index):
        """Show the octave of the track in the middle of the roll."""
        from PyQt6.QtCore import QTimer
        self._scroll_octave_now(index)
        QTimer.singleShot(0, lambda: self._scroll_octave_now(index))

    def _scroll_octave_now(self, index):
        if not 0 <= index < len(self.tracks):
            return
        track = self.tracks[index]
        grid, scroll = track["grid"], track["scroll"]
        if grid.drums:
            return
        octave = int(track["octave"].value())
        row = grid.rows - 1 - (octave * 12)
        y = 3 + row * grid.ROW_HEIGHT
        bar = scroll.verticalScrollBar()
        height = max(120, scroll.viewport().height())
        bar.setValue(max(0, int(y - height * 0.45)))

    def _set_length(self, index, value):
        if 0 <= index < len(self.tracks):
            self.tracks[index]["grid"].note_length = int(value)

    def _set_chord(self, index, value):
        if 0 <= index < len(self.tracks):
            self.tracks[index]["grid"].chord_rows = CHORD_CHOICES[
                max(0, int(value))][1]

    def _allowed_rows(self, grid):
        if not self.check_snap.isChecked() or grid.drums:
            return None
        scale = SCALES.get(self.combo_scale.currentText(), ())
        if not scale:
            return None
        key = max(0, self.combo_key.currentIndex())
        allowed = set()
        for row in range(grid.rows):
            midi = grid.base + (grid.rows - 1 - row)
            if (midi - key) % 12 in scale:
                allowed.add(row)
        return allowed or None

    def _snap_changed(self, _value=None):
        for track in self.tracks:
            track["grid"].allowed_rows = self._allowed_rows(track["grid"])
        self._rebuild_chord_buttons()
        self._fill_loop_list()

    def _style_changed(self, text=None):
        """Write the chords as letters, numbers or Roman numerals."""
        set_chord_name_style(CHORD_STYLES.get(str(text), "letters"))
        self._fill_loop_list()
        self._rebuild_chord_buttons()

    def _fill_loop_list(self, *_ignored):
        """Fill the Chord loop list with the chords in the chosen style."""
        if not hasattr(self, "combo_loop"):
            return []
        style = chord_name_style()
        if hasattr(self, "combo_style"):
            label = next((text for text, key in CHORD_STYLES.items()
                          if key == style), "Letters")
            if self.combo_style.currentText() != label:
                self.combo_style.blockSignals(True)
                self.combo_style.setCurrentText(label)
                self.combo_style.blockSignals(False)
        key = self._key_pc()
        scale = self._scale_notes() or SCALES["Major"]
        index = self.combo_loop.currentIndex()
        texts = []
        self.combo_loop.blockSignals(True)
        self.combo_loop.clear()
        for name, _degrees in CHORD_LOOPS:
            text = loop_text(name, key, scale)
            self.combo_loop.addItem(text, name)
            self.combo_loop.setItemData(self.combo_loop.count() - 1,
                                        "%s in this key" % name,
                                        Qt.ItemDataRole.ToolTipRole)
            texts.append(text)
        if 0 <= index < self.combo_loop.count():
            self.combo_loop.setCurrentIndex(index)
        self.combo_loop.blockSignals(False)
        return texts


        self.update_chord_names()

    # --- chords, bass, key check and arrangement --------------------------
    def _scale_notes(self):
        return SCALES.get(self.combo_scale.currentText(), ())

    def _key_pc(self):
        return max(0, self.combo_key.currentIndex()) % 12

    def _chord_cells(self, grid):
        """True when the grid holds chords (three or more notes on a step)."""
        counts = {}
        for _row, step in grid.cells:
            counts[step] = counts.get(step, 0) + 1
        return any(count >= 3 for count in counts.values())

    def _track_role(self, track):
        """'drums', 'bass', 'chords' or 'lead' for a track."""
        if is_drum_sound(track["combo"].currentText()):
            return "drums"
        if ("bass" in track["combo"].currentText().lower()
                or "bass" in str(track["name"]).lower()):
            return "bass"
        label = (str(track["name"]) + " " +
                 track["combo"].currentText()).lower()
        if "drum" in str(track["name"]).lower():
            return "drums"
        if "chord" in label or self._chord_cells(track["grid"]):
            return "chords"
        return "lead"

    def _track_with_role(self, role):
        for track in self.tracks:
            if self._track_role(track) == role:
                return track
        return None

    def _ensure_track(self, role):
        """The track of a role. Makes one when the sample has none."""
        track = self._track_with_role(role)
        if track is not None:
            return track
        defaults = {"chords": ("Chords", "Warm pad", 4, 0.28, -0.2),
                    "bass": ("Bass", "Sine bass", 3, 0.6, 0.0),
                    "drums": ("Drums", "Noise drums", 2, 0.5, 0.0)}
        name, instrument, octave, gain, pan = defaults.get(
            role, ("Track", "Warm pad", 4, 0.3, 0.0))
        return self._add_track({"name": name, "instrument": instrument,
                                "octave": octave, "gain": gain, "pan": pan})

    def _write_notes(self, track, notes):
        """Set the track grid from notes [(step, midi, length)]."""
        if track is None:
            return
        grid = track["grid"]
        cells = set()
        for step, midi, length in notes:
            row = grid.rows - 1 - (int(midi) - grid.base)
            if 0 <= row < grid.rows:
                for add in range(max(1, int(length))):
                    if 0 <= int(step) + add < grid.steps:
                        cells.add((row, int(step) + add))
        grid.set_cells(cells)

    def chord_dicts(self):
        """The chord of each bar, from the chords track: [dict or None]."""
        track = self._track_with_role("chords")
        bars = int(self.spin_bars.value())
        if track is None:
            return [None] * bars
        grid = track["grid"]
        return bar_chords_from_cells(grid.cells, grid.base, grid.rows, bars)

    def chord_names_now(self):
        """The chord name of each bar, or None."""
        return [None if chord is None else chord["name"]
                for chord in self.chord_dicts()]

    def update_chord_names(self, *_ignored):
        """Show the chord name of each bar above the grid."""
        if not hasattr(self, "label_chords"):
            return []
        names = self.chord_names_now()
        parts = ["%d: %s" % (bar + 1, name or "—")
                 for bar, name in enumerate(names)]
        self.label_chords.setText("Chords over the bars:  " +
                                  "  |  ".join(parts))
        return names

    def _rebuild_chord_buttons(self):
        layout = self.chord_button_row
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._chord_buttons = []
        chords = diatonic_chords(self._scale_notes() or SCALES["Major"])
        key = self._key_pc()
        for index, (roman, root, _intervals, quality) in enumerate(chords):
            button = QPushButton(_degree_text(index, roman, root, quality, key))
            button.setFixedWidth(48)
            button.setToolTip(
                "Add the %s chord of the key to the chords track" % roman)
            button.clicked.connect(
                lambda _checked=False, i=index: self.add_chord_button(i))
            layout.addWidget(button)
            self._chord_buttons.append(button)

    def add_chord_button(self, degree):
        """Put one chord of the key (I, ii, iii ...) in the next free bar."""
        chords = diatonic_chords(self._scale_notes() or SCALES["Major"])
        if not chords:
            return None
        _roman, root, intervals, quality = chords[int(degree) % len(chords)]
        track = self._ensure_track("chords")
        grid = track["grid"]
        bars = int(self.spin_bars.value())
        bar_chords = bar_chords_from_cells(grid.cells, grid.base, grid.rows,
                                          bars)
        free = next((bar for bar, chord in enumerate(bar_chords)
                     if chord is None), 0)
        pc = (self._key_pc() + int(root)) % 12
        cells = {(row, step) for row, step in grid.cells
                 if step // STEPS_PER_BAR != free}
        for interval in intervals:
            midi = 48 + pc + interval
            row = grid.rows - 1 - (midi - grid.base)
            if 0 <= row < grid.rows:
                for add in range(6):
                    step = free * STEPS_PER_BAR + add
                    if step < grid.steps:
                        cells.add((row, step))
        grid.set_cells(cells)
        return chord_name(pc, quality)

    def _loop_name_for(self, name):
        """The loop name for a Roman numeral or for a shown label."""
        text = str(name or "")
        if any(label == text for label, _degrees in CHORD_LOOPS):
            return text
        key = self._key_pc()
        scale = self._scale_notes() or SCALES["Major"]
        for label, _degrees in CHORD_LOOPS:
            if loop_text(label, key, scale) == text:
                return label
        return "I V vi IV"

    def add_loop(self, name=None, key_index=None, scale_name=None):
        """Put a chord loop in the chords track, in the key and the scale."""
        if name is None:
            name = self.combo_loop.currentData() or "I V vi IV"
        else:
            name = self._loop_name_for(name)
        key = self._key_pc() if key_index is None else int(key_index)
        scale = (SCALES.get(scale_name or self.combo_scale.currentText(), ())
                 or SCALES["Major"])
        bars = int(self.spin_bars.value())
        chords = loop_chords(name, key, scale, bars)
        track = self._ensure_track("chords")
        notes = []
        for bar, (pc, intervals, _label) in enumerate(chords):
            low = 48 + pc
            for interval in intervals:
                notes.append((bar * STEPS_PER_BAR, low + interval, 7))
        self._write_notes(track, notes)
        return [label for _pc, _intervals, label in chords]

    def _add_loop(self):
        labels = self.add_loop()
        return labels

    def bass_lock(self):
        """Put the root of each chord on the strong beats of the bass."""
        chords = self.chord_dicts()
        if not any(chords):
            return None
        track = self._ensure_track("bass")
        notes = bass_lock_line(chords, int(self.spin_bars.value()))
        self._write_notes(track, notes)
        return notes

    def walking_bass(self):
        """Write a walking bass under the chords: root, third, fifth,
        then a step to the next root."""
        chords = self.chord_dicts()
        if not any(chords):
            return None
        track = self._ensure_track("bass")
        notes = walking_bass_line(chords, int(self.spin_bars.value()),
                                  scale=self._scale_notes(),
                                  key=self._key_pc())
        self._write_notes(track, notes)
        return notes

    def check_key(self, fix=False):
        """List the notes out of the key or not in the chord of the bar.

        With fix=True, move them to the nearest chord tone (or the nearest
        note of the scale when there is no chord).
        """
        scale = self._scale_notes()
        key = self._key_pc()
        chords = self.chord_dicts()
        report = []
        for track in self.tracks:
            grid = track["grid"]
            if grid.drums:
                continue
            notes = cells_to_notes(grid.cells, grid.base, grid.rows)
            issues = check_notes(notes, scale, key, chords)
            if issues:
                report.append((track, issues))
        if fix:
            for track, issues in report:
                self._fix_issues(track["grid"], issues)
            return sum(len(issues) for _track, issues in report)
        return report

    def _fix_issues(self, grid, issues):
        cells = set(grid.cells)
        for issue in issues:
            old_midi, step = int(issue["midi"]), int(issue["step"])
            new_midi = nearest_allowed(old_midi, issue["allowed"])
            if new_midi is None or new_midi == old_midi:
                continue
            old_row = grid.rows - 1 - (old_midi - grid.base)
            new_row = grid.rows - 1 - (new_midi - grid.base)
            if not 0 <= new_row < grid.rows:
                continue
            end = step
            while end < grid.steps and (old_row, end) in cells:
                end += 1
            for col in range(step, max(step + 1, end)):
                if (old_row, col) in cells:
                    cells.discard((old_row, col))
                    cells.add((new_row, col))
        grid.set_cells(cells)

    def _check_key(self):
        from PyQt6.QtWidgets import QMessageBox
        report = self.check_key(fix=False)
        if not report:
            QMessageBox.information(
                self, "Check the key",
                "All the notes fit the key and the chords of the bars.")
            return
        lines = []
        for track, issues in report:
            name = track["combo"].currentText()
            for issue in issues[:3]:
                lines.append("%s, bar %d, %s: %s %s" % (
                    name, issue["bar"] + 1,
                    SEMITONES[issue["midi"] % 12] +
                    str(issue["midi"] // 12 - 1), issue["reason"],
                    "at step %d" % issue["step"]))
        answer = QMessageBox.question(
            self, "Check the key",
            "Notes that do not fit:\n" + "\n".join(lines[:12]) +
            "\n\nMove them to the nearest chord tone?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes)
        if answer == QMessageBox.StandardButton.Yes:
            self.check_key(fix=True)

    def harmonise(self):
        """Add smooth chords under the melody of the active track."""
        index = self.tabs.currentIndex()
        if not 0 <= index < len(self.tracks):
            return None
        track = self.tracks[index]
        grid = track["grid"]
        if grid.drums:
            return None
        notes = cells_to_notes(grid.cells, grid.base, grid.rows)
        if not notes:
            return None
        scale = self._scale_notes() or SCALES["Major"]
        chords = harmonise_notes(notes, scale, self._key_pc(),
                                 int(self.spin_bars.value()), base=60)
        if not chords:
            return None
        target = next((item for item in self.tracks
                       if item is not track
                       and self._track_role(item) == "chords"), None)
        if target is None:
            target = self._ensure_track("chords")
        self._write_notes(target, chords)
        return chords

    def fill_drums(self, style=None):
        """Put a drum style in the drum track for all the bars."""
        style = style or self.combo_drum_style.currentText()
        track = self._ensure_track("drums")
        if track is None:
            return None
        grid = track["grid"]
        hits = drum_style_hits(style, int(self.spin_bars.value()))
        cells = set()
        for step, piece in hits:
            row = grid.rows - 1 - int(piece)
            if 0 <= row < grid.rows and 0 <= step < grid.steps:
                cells.add((row, step))
        grid.set_cells(cells)
        return hits

    def repeat_bars(self):
        """Double the bars and copy every note into the new half."""
        bars = int(self.spin_bars.value())
        if bars >= 8:
            return False
        saved = [(track, set(track["grid"].cells)) for track in self.tracks]
        self.spin_bars.setValue(bars * 2)
        shift = bars * STEPS_PER_BAR
        for track, old in saved:
            grid = track["grid"]
            cells = set(old)
            for row, step in old:
                if step + shift < grid.steps:
                    cells.add((row, step + shift))
            grid.set_cells(cells)
        return True

    def add_fill(self):
        """Add a drum fill on the last bar of the drum track."""
        track = self._ensure_track("drums")
        if track is None:
            return None
        grid = track["grid"]
        bars = int(self.spin_bars.value())
        last = (bars - 1) * STEPS_PER_BAR
        cells = set(grid.cells)
        added = []
        for step, piece in ((4, 1), (5, 5), (6, 5), (7, 1)):
            row = grid.rows - 1 - piece
            if 0 <= row < grid.rows and last + step < grid.steps:
                cells.add((row, last + step))
                added.append((last + step, piece))
        grid.set_cells(cells)
        return added

    def build_drop(self):
        """Take the drums out of the middle bars so the last bar drops in."""
        track = self._track_with_role("drums")
        bars = int(self.spin_bars.value())
        if track is None or bars < 3:
            return 0
        grid = track["grid"]
        cells = {(row, step) for row, step in grid.cells
                 if not (1 <= step // STEPS_PER_BAR <= bars - 2)}
        removed = len(grid.cells) - len(cells)
        grid.set_cells(cells)
        return removed

    def layer_map(self):
        """The layers of the sample and the one that is missing."""
        roles = {"lead": [], "bass": [], "chords": [], "drums": []}
        for track in self.tracks:
            grid = track["grid"]
            role = self._track_role(track)
            if role == "drums":
                count, unit = len(grid.cells), "hits"
            else:
                count = len(cells_to_notes(grid.cells, grid.base, grid.rows))
                unit = "notes"
            if count:
                roles[role].append("%s (%d %s)" % (
                    track["combo"].currentText(), count, unit))
        lines = []
        for role in ("lead", "bass", "chords", "drums"):
            text = ", ".join(roles[role]) or "missing"
            lines.append("%s: %s" % (role.capitalize(), text))
        return lines

    def _show_layer_map(self):
        from PyQt6.QtWidgets import QMessageBox
        QMessageBox.information(self, "Layer map",
                                "\n".join(self.layer_map()))

    def _swing_name_changed(self, text):
        value = dict(SWING_FEELS).get(text)
        if value is not None and int(self.spin_swing.value()) != int(value):
            self.spin_swing.setValue(int(value))

    def _load_preset(self, name):
        if not name or name.startswith("("):
            return
        spec = preset_song(name)
        if spec:
            self._apply_spec(spec)

    def _load_demo(self):
        self._apply_spec(demo_song())

    def _surprise(self):
        self._surprise_seed += 1
        rng = random.Random(self._surprise_seed * 7919)
        scale = SCALES.get(self.combo_scale.currentText(), ())
        spec = surprise_song(rng, self.combo_key.currentIndex(),
                             scale or SCALES["Major"],
                             int(self.spin_bars.value()))
        self._apply_spec(spec)

    def _apply_spec(self, spec):
        self._stop_preview()
        self._loading = True
        tracks = spec.get("tracks") or []
        while len(self.tracks) < len(tracks) and len(self.tracks) < MAX_TRACKS:
            self._add_track({})
        self.spin_bpm.setValue(int(spec.get("bpm", 112)))
        self.spin_bars.setValue(int(spec.get("bars", 2)))
        self._bars_changed(self.spin_bars.value())
        self.spin_swing.setValue(int(round(float(spec.get("swing", 0.0)) * 100)))
        self.spin_human.setValue(
            int(round(float(spec.get("humanize", 0.0)) * 100)))
        self.spin_master.setValue(
            int(round(float(spec.get("master", 0.9)) * 100)))
        self.spin_reverb.setValue(
            int(round(float(spec.get("reverb", 0.2)) * 100)))
        self.spin_delay.setValue(
            int(round(float(spec.get("delay", 0.0)) * 100)))
        self.spin_width.setValue(
            int(round(float(spec.get("width", 1.0)) * 100)))
        self.spin_glue.setValue(
            int(round(float(spec.get("glue", 0.0)) * 100)))
        aim = spec.get("loudness", -14.0)
        label = "Off (peak only)"
        if aim is not None:
            for name, value in LOUDNESS_TARGETS.items():
                if value is not None and abs(value - float(aim)) < 0.01:
                    label = name
                    break
        self.combo_loud.setCurrentText(label)
        for index, entry in enumerate(tracks[:len(self.tracks)]):
            track = self.tracks[index]
            name = entry.get("instrument", "Square lead")
            sample = str(entry.get("sample") or "")
            track["sample"] = sample
            if sample and name not in SAMPLE_BANKS and os.path.isfile(sample):
                try:
                    label, _bank = load_sample_bank(sample)
                    name = label
                except Exception:
                    pass
            if track["combo"].findText(name) < 0:
                track["combo"].addItem(name)
            track["combo"].setCurrentText(name)
            self._set_instrument(index, name)
            track["octave"].setValue(int(entry.get("octave", 5)))
            self._set_octave(index, track["octave"].value())
            track["gain"].setValue(
                int(round(float(entry.get("gain", 0.6)) * 100)))
            track["pan"].setValue(
                int(round(float(entry.get("pan", 0.0)) * 100)))
            track["tone"].setValue(
                int(round(float(entry.get("tone", 1.0)) * 100)))
            track["compress"].setValue(
                int(round(float(entry.get("compress", 0.0)) * 100)))
            track["reverb"].setValue(
                int(round(float(entry.get("reverb", 0.0)) * 100)))
            track["delay"].setValue(
                int(round(float(entry.get("delay", 0.0)) * 100)))
            grid = track["grid"]
            base = grid.base
            cells = set()
            for note in entry.get("notes") or []:
                try:
                    step, midi, length = [int(v) for v in note[:3]]
                except (TypeError, ValueError, IndexError):
                    continue
                row = grid.rows - 1 - (midi - base)
                if 0 <= row < grid.rows:
                    for add in range(max(1, length)):
                        if 0 <= step + add < grid.steps:
                            cells.add((row, step + add))
            for hit in entry.get("drums") or []:
                try:
                    step, piece = int(hit[0]), int(hit[1])
                except (TypeError, ValueError, IndexError):
                    continue
                row = grid.rows - 1 - piece
                if 0 <= row < grid.rows and 0 <= step < grid.steps:
                    cells.add((row, step))
            grid.set_cells(cells)
        # A track that the new sample does not use must be empty, or the
        # notes of the old sample keep playing with the new one.
        for track in self.tracks[len(tracks):]:
            track["grid"].set_cells(set())
            track["sample"] = ""
        self._rebuild_chord_buttons()
        self.update_chord_names()
        self.tabs.setCurrentIndex(0)
        self._loading = False

    # --- files ----------------------------------------------------------
    def _import_notes(self):
        """Read MIDI or MusicXML into the grid."""
        from PyQt6.QtWidgets import QFileDialog, QMessageBox
        path, _ = QFileDialog.getOpenFileName(
            self, "Import notes", "",
            "Notes (*.mid *.midi *.musicxml *.xml);;MIDI (*.mid *.midi);;"
            "MusicXML (*.musicxml *.xml);;All Files (*)")
        if not path:
            return
        ext = os.path.splitext(path)[1].lower()
        try:
            if ext in (".musicxml", ".xml"):
                spec = audio_formats.read_musicxml_spec(path)
            else:
                spec = audio_formats.read_midi_spec(path)
        except Exception as exc:
            QMessageBox.critical(self, "Import notes",
                                 "The notes were not read:\n%s" % exc)
            return
        self._apply_spec(spec)
        dropped = int(spec.get("dropped") or 0)
        message = ("%d track(s) at %.0f BPM over %d bar(s)." %
                   (len(spec.get("tracks") or []), float(spec.get("bpm", 120)),
                    int(spec.get("bars", 1))))
        if dropped:
            message += ("\n\n%d note(s) were left out: the studio keeps "
                        "eight tracks." % dropped)
        QMessageBox.information(self, "Import notes", message)

    def _load_instrument(self):
        """Add a track that plays a SoundFont or an SFZ file."""
        from PyQt6.QtWidgets import QFileDialog, QMessageBox
        path, _ = QFileDialog.getOpenFileName(
            self, "Open a SoundFont or SFZ", "",
            "Instruments (*.sf2 *.sfz);;SoundFont 2 (*.sf2);;SFZ (*.sfz);;"
            "All Files (*)")
        if not path:
            return
        try:
            label, _bank = load_sample_bank(path)
        except Exception as exc:
            QMessageBox.critical(self, "Open an instrument",
                                 "The instrument was not read:\n%s" % exc)
            return
        track = self._add_track({"name": os.path.basename(path),
                                 "instrument": label, "sample": path,
                                 "octave": 5, "gain": 0.6})
        if track is None:
            QMessageBox.information(self, "Open an instrument",
                                    "The studio keeps eight tracks.")
            return
        self.tabs.setCurrentIndex(len(self.tracks) - 1)
        self._audition(len(self.tracks) - 1)

    def _open_song(self):
        """Open a saved song file."""
        from PyQt6.QtWidgets import QFileDialog, QMessageBox
        path, _ = QFileDialog.getOpenFileName(
            self, "Open a sample", "", "Music Studio sample (*.omms);;All Files (*)")
        if not path:
            return
        try:
            spec = load_song(path)
        except Exception as exc:
            QMessageBox.critical(self, "Open a sample",
                                 "The sample was not read:\n%s" % exc)
            return
        self._apply_spec(spec)

    def _save_song(self):
        """Save the tracks and the notes as a song file."""
        from PyQt6.QtWidgets import QFileDialog, QMessageBox
        path, _ = QFileDialog.getSaveFileName(
            self, "Save the sample",
            os.path.join(os.path.expanduser("~"), "omnipixel_sample.omms"),
            "Music Studio sample (*.omms)")
        if not path:
            return
        if not path.lower().endswith(".omms"):
            path += ".omms"
        try:
            save_song(path, self.spec(), os.path.splitext(
                os.path.basename(path))[0])
        except Exception as exc:
            QMessageBox.critical(self, "Save a sample",
                                 "The sample was not written:\n%s" % exc)
            return
        QMessageBox.information(self, "Save a sample",
                                "The tracks and the notes are in:\n%s" % path)

    def _export_stems(self):
        """Write one WAV file for each track."""
        from PyQt6.QtWidgets import QFileDialog, QMessageBox
        folder = QFileDialog.getExistingDirectory(
            self, "Where to put the stems", os.path.expanduser("~"))
        if not folder:
            return
        try:
            paths = render_stems(self.spec(), folder)
        except Exception as exc:
            QMessageBox.critical(self, "Export stems",
                                 "The stems were not written:\n%s" % exc)
            return
        QMessageBox.information(
            self, "Export stems",
            "Wrote %d file(s):\n%s" % (len(paths),
                                       "\n".join(os.path.basename(p) for p in paths)))

    # --- result ---------------------------------------------------------
    def spec(self):
        tracks = []
        kit = DRUM_KITS[0]
        for track in self.tracks:
            grid = track["grid"]
            name = track["combo"].currentText()
            octave = int(track["octave"].value())
            entry = {"instrument": name, "octave": octave,
                     "gain": track["gain"].value() / 100.0,
                     "pan": track["pan"].value() / 100.0,
                     "tone": track["tone"].value() / 100.0,
                     "compress": track["compress"].value() / 100.0,
                     "reverb": track["reverb"].value() / 100.0,
                     "delay": track["delay"].value() / 100.0,
                     "sample": track.get("sample", ""),
                     "notes": [], "drums": []}
            if is_drum_sound(name):
                kit = name
                entry["drums"] = [
                    (step, len(DRUM_NAMES) - 1 - row, 1)
                    for row, step in sorted(grid.cells,
                                            key=lambda cell: (cell[1], cell[0]))
                    if 0 <= row < len(DRUM_NAMES)]
            else:
                entry["notes"] = cells_to_notes(grid.cells, grid.base,
                                                grid.rows)
            tracks.append(entry)
        return {"bpm": int(self.spin_bpm.value()),
                "bars": int(self.spin_bars.value()),
                "swing": self.spin_swing.value() / 100.0,
                "humanize": self.spin_human.value() / 100.0,
                "master": self.spin_master.value() / 100.0,
                "reverb": self.spin_reverb.value() / 100.0,
                "delay": self.spin_delay.value() / 100.0,
                "width": self.spin_width.value() / 100.0,
                "glue": self.spin_glue.value() / 100.0,
                "loudness": LOUDNESS_TARGETS[self.combo_loud.currentText()],
                "kit": kit, "tracks": tracks, "drums": []}

    # --- preview --------------------------------------------------------
    def _output_changed(self, _index=None):
        """Use the picked speakers or headphones for the next preview."""
        device_id = str(self.combo_output.currentData() or "")
        remember_audio_output(device_id)
        parent = self.parent()
        if parent is not None and hasattr(parent, "_remember_audio_output"):
            try:
                parent._remember_audio_output(device_id)
            except Exception:
                pass
        if self._preview_playing:
            self._stop_preview()
        if self._audio_out is not None:
            apply_audio_output(self._audio_out, device_id)

    def _ensure_player(self):
        """Make the preview player and send it to the picked output."""
        if self._player is None:
            try:
                from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer
            except Exception:
                return None
            self._player = QMediaPlayer(self)
            self._audio_out = QAudioOutput(self)
            self._audio_out.setVolume(0.9)
            self._player.setAudioOutput(self._audio_out)
            self._player.mediaStatusChanged.connect(self._preview_status)
        apply_audio_output(self._audio_out,
                           str(self.combo_output.currentData() or ""))
        return self._player

    def _stop_preview(self, *_ignored):
        # Clear the state first: a stop can send an end-of-media status, and
        # the loop must not start the old sound again.
        self._preview_playing = False
        self._preview_role = ""
        self.preview_button.setText("Play")
        player = self._player
        if player is not None:
            try:
                player.stop()
            except Exception:
                pass

    def _audition(self, index):
        """Play a short riff of the picked sound, so a change is heard."""
        self._stop_preview()
        if self._loading or not 0 <= index < len(self.tracks):
            return
        track = self.tracks[index]
        name = track["combo"].currentText()
        if not name:
            return
        try:
            from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer
        except Exception:
            return
        entry = {"instrument": name,
                 "octave": int(track["octave"].value()),
                 "gain": track["gain"].value() / 100.0,
                 "pan": track["pan"].value() / 100.0,
                 "tone": track["tone"].value() / 100.0,
                 "compress": 0.0, "reverb": 0.0, "delay": 0.0,
                 "sample": track.get("sample", ""), "notes": [],
                 "drums": []}
        if is_drum_sound(name):
            entry["drums"] = [(step, piece, 1)
                              for step, piece in enumerate(
                                  range(len(DRUM_NAMES)))]
        else:
            base = max(24, min(96, int(track["octave"].value()) * 12))
            entry["notes"] = [(0, base, 2), (2, base + 4, 2),
                              (4, base + 7, 2), (6, base + 12, 2)]
        spec = {"bpm": 120, "bars": 1, "swing": 0.0, "humanize": 0.0,
                "master": 0.9, "reverb": 0.08, "delay": 0.0, "width": 1.0,
                "glue": 0.0, "loudness": None, "kit": DRUM_KITS[0],
                "tracks": [entry], "drums": []}
        try:
            data, rate = render_song(spec)
            payload = wav_bytes(data, rate)
        except Exception:
            return
        player = self._ensure_player()
        if player is None:
            return
        try:
            player.setLoops(1)
        except Exception:
            pass
        buffer = QBuffer(self)
        buffer.setData(QByteArray(payload))
        buffer.open(QIODevice.OpenModeFlag.ReadOnly)
        self._preview_buffer = buffer
        self._preview_role = "riff"
        player.setSourceDevice(buffer, QUrl())
        player.play()

    def _toggle_preview(self):
        """Play the sample, or stop it when it is already playing."""
        if self._preview_playing:
            self._stop_preview()
            return
        try:
            from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer
        except Exception:
            from PyQt6.QtWidgets import QMessageBox
            QMessageBox.information(
                self, "Music Studio",
                "The play button needs the sound part of PyQt6.\n"
                "Install it with: pip install PyQt6")
            return
        self._stop_preview()
        try:
            data, rate = render_song(self.spec())
            payload = wav_bytes(data, rate)
        except Exception as exc:
            from PyQt6.QtWidgets import QMessageBox
            QMessageBox.critical(self, "Music Studio",
                                 "The sample was not made:\n%s" % exc)
            return
        player = self._ensure_player()
        if player is None:
            return
        self._set_player_loops()
        buffer = QBuffer(self)
        buffer.setData(QByteArray(payload))
        buffer.open(QIODevice.OpenModeFlag.ReadOnly)
        self._preview_buffer = buffer
        self._preview_role = "preview"
        player.setSourceDevice(buffer, QUrl())
        player.play()
        self._show_meter(data, rate)
        self._preview_playing = True
        self.preview_button.setText("Stop")

    def _show_meter(self, data, rate):
        """Show the loudness and the peak of the last render, like a studio."""
        try:
            self.label_meter.setText(
                "Loudness: %.1f LUFS   Peak: %.1f dB" %
                (loudness_lufs(data, rate), true_peak_db(data)))
        except Exception:
            self.label_meter.setText("Loudness: --")

    def _set_player_loops(self):
        try:
            from PyQt6.QtMultimedia import QMediaPlayer
            self._player.setLoops(
                QMediaPlayer.Loops.Infinite
                if self.check_loop.isChecked() else 1)
            return True
        except Exception:
            return False

    def _loop_changed(self, _on):
        """Change the loop of a sample that is playing right now."""
        if self._player is None or not self._preview_playing:
            return
        self._set_player_loops()

    def _preview_status(self, status):
        try:
            from PyQt6.QtMultimedia import QMediaPlayer
            ended = status == QMediaPlayer.MediaStatus.EndOfMedia
            broken = status == QMediaPlayer.MediaStatus.InvalidMedia
        except Exception:
            return
        if not self._preview_role:
            # A status of the sound that was stopped: let it go.
            return
        if broken:
            if self._preview_role == "preview":
                self._stop_preview()
            else:
                self._preview_role = ""
            return
        if not ended:
            return
        if self._preview_role != "preview":
            # A short riff just ends. It never loops or stops the preview.
            self._preview_role = ""
            return
        if self._preview_playing and self.check_loop.isChecked():
            try:
                self._player.setPosition(0)
                self._player.play()
            except Exception:
                self._stop_preview()
            return
        self._stop_preview()

    def done(self, result):
        self._stop_preview()
        super().done(result)

    def _accept(self):
        spec = self.spec()
        try:
            self.sound, self.rate = render_song(spec)
        except Exception as exc:
            from PyQt6.QtWidgets import QMessageBox
            QMessageBox.critical(self, "Music Studio",
                                 "The sound was not made:\n%s" % exc)
            return
        self._show_meter(self.sound, self.rate)
        self.spec_result = spec
        self.accept()

    def _save_midi(self):
        from PyQt6.QtWidgets import QFileDialog, QMessageBox
        path, _ = QFileDialog.getSaveFileName(
            self, "Save the MIDI", os.path.join(os.path.expanduser("~"),
                                                 "omnipixel_sample.mid"),
            "MIDI File (*.mid)")
        if not path:
            return
        if not path.lower().endswith((".mid", ".midi")):
            path += ".mid"
        try:
            size = write_midi(path, self.spec())
        except Exception as exc:
            QMessageBox.critical(self, "Music Studio",
                                 "The file was not written:\n%s" % exc)
            return
        QMessageBox.information(self, "Music Studio",
                                "Wrote %d bytes of MIDI to:\n%s" % (size, path))

    def _save_wav(self):
        from PyQt6.QtWidgets import QFileDialog, QMessageBox
        path, _ = QFileDialog.getSaveFileName(
            self, "Save the Sound", os.path.join(os.path.expanduser("~"),
                                                 "omnipixel_sample.wav"),
            "Wave Sound (*.wav)")
        if not path:
            return
        try:
            seconds = write_song(path, self.spec())
        except Exception as exc:
            QMessageBox.critical(self, "Music Studio",
                                 "The file was not written:\n%s" % exc)
            return
        QMessageBox.information(self, "Music Studio",
                                "Wrote %.1f seconds to:\n%s" % (seconds, path))
