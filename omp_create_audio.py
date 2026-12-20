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
import time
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
    """Open a Music Studio sample, or a Standard MIDI file as a sample."""
    import json
    ext = os.path.splitext(path)[1].lower()
    if ext in (".mid", ".midi"):
        return audio_formats.read_midi_spec(path)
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


def render_track_audio(spec, rate=44100, names=None):
    """One dry sound for each track: a list of (label, data, rate).

    A stem stays dry: it keeps the track's own sound, level, pan and sends,
    but has no loudness aim, glue or width, so the parts keep their balance.
    "names" can give each result a label; else the track or sound name is used.
    """
    labels = list(names or [])
    stems = []
    for index, track in enumerate(spec.get("tracks") or []):
        single = dict(spec)
        single["tracks"] = [track]
        single["drums"] = []
        single["loudness"] = None
        single["glue"] = 0.0
        single["width"] = 1.0
        data, actual = render_song(single, rate)
        label = ""
        if index < len(labels) and labels[index]:
            label = str(labels[index])
        label = label or str(track.get("name") or
                             track.get("instrument") or "Track")
        stems.append((label, data, actual))
    return stems


def render_stems(spec, folder, rate=44100):
    """One WAV file for each track. Returns the paths."""
    os.makedirs(folder, exist_ok=True)
    paths = []
    for index, (name, data, actual) in enumerate(
            render_track_audio(spec, rate)):
        safe = "".join(ch if ch.isalnum() or ch in " -_" else "_"
                       for ch in name).strip()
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
    # A soft drawbar organ with a slow swell: a pad, not the reed harmonium.
    "Organ pad": "Tonewheel Organ",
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
# The GM drum keys: kick, snare, closed hat, clap, open hat, tom, rim, crash.
# The two GM2 kits do not use them all. In the Orchestral kit 42/46/49 are
# timpani and the real hats sit at 27/29, with the concert cymbal at 59. The
# SFX kit has no drum notes at all, so each piece takes the closest sound
# effect (door slam, slap, sticks, applause, windchime, punch, click,
# explosion).
KIT_DRUM_NOTES = {
    "Orchestral kit": {0: 36, 1: 38, 2: 27, 3: 39, 4: 29, 5: 45, 6: 37, 7: 59},
    "SFX kit": {0: 60, 1: 40, 2: 43, 3: 58, 4: 62, 5: 54, 6: 44, 7: 75},
}
# Some GM2 kit pieces arrive far quieter or louder than the rest of the kit.
# These trims keep each piece usable next to the others.
KIT_PIECE_GAIN = {
    "Orchestral kit": {3: 2.5},
    "SFX kit": {1: 1.2, 4: 0.55, 5: 1.4, 6: 3.5, 7: 1.6},
}
# A slow fade turns the drawbar organ into a soft organ pad.
INSTRUMENT_SHAPE = {
    "Organ pad": {"fade_in": 0.30},
}


def drum_note(kit, piece):
    """The sound bank key that plays one piece of a drum kit."""
    piece = int(piece) % len(DRUM_NAMES)
    return KIT_DRUM_NOTES.get(str(kit), {}).get(
        piece, MIDI_DRUMS.get(piece, 36))

# A real instrument whose studio name is the preset name plays itself.
for _family, _names in INSTRUMENT_GROUPS:
    for _name in _names:
        if _name not in DRUM_KITS:
            INSTRUMENT_SOUNDFONTS.setdefault(_name, _name)
_BUILTIN_BANK = None
_BUILTIN_BANK_READ = False
_BUILTIN_BANK_TRIES = 0
_SOUNDFONT_LEVELS = {}
# Each preset is set to the same loudness (RMS) for a test note, not just
# the same peak. A bright sound with one tall spike used to play much more
# quietly than a steady one. A peak limit keeps every hit below clipping.
SOUNDFONT_TARGET = 0.085
SOUNDFONT_PEAK_LIMIT = 0.62
SOUNDFONT_DRUM_TARGET = 0.075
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
        # The presets arrive at very different levels and timbres. Give
        # each one the same loudness for a test note, then make sure the
        # loudest probe stays under the peak limit so nothing clips.
        rate = 44100
        if is_drum_sound(name):
            probes = []
            for piece in range(len(DRUM_NAMES)):
                probes.append(bank.note(drum_note(name, piece),
                                        int(1.0 * rate), rate, 1.0,
                                        None, False))
            kick = probes[0] if probes else np.zeros(1, np.float32)
            rms = (float(np.sqrt(np.mean(np.square(kick, dtype=np.float64))))
                   if len(kick) else 0.0)
            peak = max((float(np.max(np.abs(part))) for part in probes
                        if len(part)), default=0.0)
            scale = (SOUNDFONT_DRUM_TARGET / rms if rms > 1e-4 else 1.0)
            if peak > 1e-4:
                scale = min(scale, SOUNDFONT_PEAK_LIMIT / peak)
            scale = max(0.02, min(scale, 50.0))
        else:
            voice = bank.note(60, int(0.55 * rate), rate, 1.0,
                              int(0.35 * rate), False)
            rms = (float(np.sqrt(np.mean(np.square(voice, dtype=np.float64))))
                   if len(voice) else 0.0)
            peak = float(np.max(np.abs(voice))) if len(voice) else 0.0
            if rms > 1e-4:
                scale = SOUNDFONT_TARGET / rms
            elif peak > 1e-4:
                scale = SOUNDFONT_PEAK_LIMIT / peak
            else:
                scale = 1.0
            if peak > 1e-4:
                scale = min(scale, SOUNDFONT_PEAK_LIMIT / peak)
            scale = max(0.02, min(scale, 50.0))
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


def _waveshape(kind, x, duty=0.5, partials=None, ratios=None):
    """One wave shape. A list of partials makes an additive tone, like
    the harmonics of a clarinet (odd only) or a bell (inharmonic)."""
    if partials:
        total = np.zeros(len(x), np.float32)
        for index, amp in enumerate(partials):
            if not amp:
                continue
            ratio = (float(ratios[index]) if ratios and index < len(ratios)
                     else float(index + 1))
            total += float(amp) * np.sin(ratio * x).astype(np.float32)
        norm = sum(abs(float(amp)) for amp in partials) or 1.0
        return (total / norm).astype(np.float32)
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
                 detune=0.0, duty=0.5, partials=None, ratios=None,
                 vibrato_rate=5.5):
    """A wave with an optional wobble and two detuned copies."""
    t = np.arange(count, dtype=np.float32) / float(rate)
    base = 2.0 * math.pi * float(frequency) * t + float(phase) * 2.0 * math.pi
    if vibrato:
        wobble = max(0.5, float(vibrato_rate or 5.5))
        base = base - (float(frequency) * (float(vibrato) / 1200.0) /
                       wobble) * np.cos(2.0 * math.pi * wobble * t)
    offsets = (-float(detune), 0.0, float(detune)) if detune else (0.0,)
    total = np.zeros(count, np.float32)
    for offset in offsets:
        x = base * (2.0 ** (float(offset) / 1200.0))
        total += _waveshape(kind, x, duty, partials, ratios)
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


def _tone(partials, attack, decay, sustain, release, cutoff, amp, **extra):
    """An additive tone from a list of harmonic strengths."""
    return _sound("partials", attack, decay, sustain, release, cutoff, amp,
                  partials=list(partials), **extra)


# The built-in synth recipes, used when the GeneralUser GS bank is missing
# or unreadable. Each one follows how the real instrument or waveform makes
# its sound: which harmonics are strong, how fast it starts, whether it
# rings away while held or holds steady, its vibrato or tremolo, and the
# breath or attack noise that gives it its character.
SOUNDS = {
    # --- Synth leads ---
    "Square lead": _sound("square", 0.006, 0.09, 0.55, 0.09, 7000, 0.8),
    "Saw lead": _sound("saw", 0.010, 0.10, 0.62, 0.10, 8500, 0.7,
                       detune=7.0, vibrato=5.0),
    "Pulse lead": _sound("pulse", 0.006, 0.08, 0.58, 0.08, 7500, 0.8,
                         duty=0.30),
    "Sine lead": _sound("sine", 0.010, 0.14, 0.72, 0.12, 12000, 0.9,
                        vibrato=9.0),
    "Triangle lead": _sound("triangle", 0.010, 0.12, 0.66, 0.10, 10000, 0.9),
    "Whistle lead": _sound("sine", 0.050, 0.10, 0.88, 0.18, 14000, 0.75,
                           vibrato=22.0, breath=0.08),
    "Organ lead": _tone([1.0, 0.55, 0.35, 0.22, 0.12, 0.08],
                        0.010, 0.10, 0.90, 0.08, 6500, 1.2,
                        chiff=0.06, chiff_decay=160.0, tremolo=0.05,
                        tremolo_rate=6.0),
    # --- Basses ---
    "Saw bass": _sound("saw", 0.004, 0.12, 0.48, 0.07, 1500, 0.95),
    "Sine bass": _sound("sine", 0.005, 0.10, 0.80, 0.08, 1200, 1.0),
    "Square bass": _sound("square", 0.004, 0.11, 0.55, 0.07, 1100, 0.9),
    "Sub bass": _sound("sine", 0.010, 0.10, 0.92, 0.10, 500, 1.0,
                       shift=-12),
    "Acid bass": _sound("pulse", 0.004, 0.16, 0.30, 0.06, 2200, 0.85,
                        duty=0.25),
    "Pluck bass": _sound("pluck", 0.002, 0.05, 1.0, 0.05, 1400, 0.9,
                         ring=0.7, brightness=0.35),
    # --- Keys and bells ---
    "Electric piano": _sound("fm", 0.005, 0.25, 0.35, 0.12, 6000, 0.8,
                             ratio=2.0, index=2.6, mod_decay=9.0),
    "Bell": _sound("fm", 0.004, 0.90, 0.0, 0.35, 12000, 0.75,
                   ratio=3.5, index=3.2, mod_decay=2.5, tail=0.5),
    "Music box": _sound("fm", 0.003, 0.45, 0.0, 0.20, 12000, 0.8,
                        ratio=7.0, index=2.0, mod_decay=6.0, tail=0.3),
    "Marimba": _tone([1.0, 0.35, 0.08], 0.003, 0.35, 0.0, 0.10,
                     5000, 0.9, ratios=[1.0, 3.95, 9.0],
                     chiff=0.18, chiff_decay=90.0),
    "Harpsichord": _sound("pulse", 0.002, 0.18, 0.20, 0.06, 9000, 0.75,
                          duty=0.18, chiff=0.30, chiff_decay=70.0),
    "Celesta": _sound("fm", 0.004, 0.50, 0.0, 0.25, 11000, 0.7,
                      ratio=5.0, index=1.6, mod_decay=8.0, tail=0.3),
    # --- Pads and strings ---
    "Warm pad": _sound("saw", 0.35, 0.20, 0.80, 0.50, 2600, 0.55,
                       detune=9.0),
    "Choir pad": _tone([1.0, 0.45, 0.25, 0.15, 0.08],
                       0.28, 0.20, 0.85, 0.45, 3800, 0.65,
                       vibrato=5.0, detune=6.0, breath=0.06,
                       breath_cutoff=2600.0),
    "String ensemble": _sound("saw", 0.16, 0.18, 0.85, 0.35, 5200, 0.5,
                              detune=12.0, vibrato=4.0),
    "Organ pad": _tone([0.30, 1.0, 0.25, 0.45, 0.20, 0.10],
                       0.26, 0.20, 0.88, 0.45, 4200, 0.7,
                       ratios=[0.5, 1.0, 1.5, 2.0, 3.0, 4.0],
                       detune=5.0),
    "Glass pad": _sound("fm", 0.30, 0.25, 0.78, 0.45, 10000, 0.55,
                        ratio=2.0, index=0.9, mod_decay=1.5),
    # --- Plucks and guitars ---
    "Pluck": _sound("pluck", 0.002, 0.06, 1.0, 0.08, 8000, 0.9,
                    ring=0.9, brightness=0.6),
    "Pluck lead": _sound("pluck", 0.003, 0.06, 1.0, 0.08, 4500, 0.9,
                         ring=0.8, brightness=0.6, detune=4.0),
    "Nylon guitar": _sound("pluck", 0.003, 0.06, 1.0, 0.10, 4200, 0.9,
                           ring=1.6, brightness=0.35),
    "Steel guitar": _sound("pluck", 0.002, 0.05, 1.0, 0.09, 7000, 0.85,
                           ring=1.2, brightness=0.7),
    "Harp": _sound("pluck", 0.002, 0.05, 1.0, 0.14, 6000, 0.85,
                   ring=2.5, brightness=0.5, tail=0.4),
    # --- Pianos and organs ---
    "Grand Piano": _tone([1.0, 0.55, 0.32, 0.20, 0.12, 0.07, 0.04],
                         0.004, 2.4, 0.0, 0.14, 5200, 0.9,
                         ratios=[1.0, 2.003, 3.008, 4.016, 5.027, 6.04, 7.06],
                         chiff=0.22, chiff_decay=70.0, tail=0.25),
    "Bright Grand Piano": _tone([1.0, 0.70, 0.50, 0.35, 0.25, 0.17, 0.12, 0.08],
                                0.003, 2.0, 0.0, 0.12, 7500, 0.9,
                                chiff=0.28, chiff_decay=80.0, tail=0.25),
    "Honky-Tonk Piano": _tone([1.0, 0.60, 0.40, 0.25, 0.16, 0.10],
                              0.004, 2.0, 0.0, 0.12, 6000, 0.9,
                              detune=14.0, chiff=0.25, chiff_decay=70.0,
                              tail=0.25),
    "Electric Grand Piano": _tone([1.0, 0.50, 0.28, 0.14, 0.08],
                                  0.003, 1.6, 0.05, 0.12, 6000, 0.85,
                                  vibrato=3.0, chiff=0.18, chiff_decay=80.0,
                                  tail=0.2),
    "Tonewheel Organ": _tone([0.35, 1.0, 0.30, 0.50, 0.20, 0.28, 0.10, 0.14, 0.08],
                             0.004, 0.05, 0.92, 0.08, 6500, 0.7,
                             ratios=[0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0, 6.0, 8.0],
                             chiff=0.08, chiff_decay=150.0,
                             tremolo=0.05, tremolo_rate=6.0),
    "Percussive Organ": _tone([0.25, 0.90, 0.55, 0.35, 0.25],
                              0.003, 0.30, 0.55, 0.08, 6500, 0.75,
                              ratios=[0.5, 1.0, 2.0, 3.0, 4.0],
                              chiff=0.10, chiff_decay=110.0),
    "Pipe Organ": _tone([1.0, 0.50, 0.35, 0.20, 0.14, 0.10, 0.07, 0.05],
                        0.025, 0.05, 0.93, 0.20, 5500, 0.75,
                        detune=3.0, chiff=0.12, chiff_decay=90.0),
    "Reed Organ": _tone([1.0, 0.80, 0.60, 0.35, 0.25, 0.15, 0.10],
                        0.03, 0.06, 0.88, 0.12, 3400, 0.8,
                        vibrato=4.0, breath=0.025, breath_cutoff=2400.0),
    "Accordion": _tone([1.0, 0.65, 0.45, 0.30, 0.18, 0.12],
                       0.03, 0.06, 0.88, 0.10, 4500, 0.75,
                       detune=8.0, vibrato=5.0, breath=0.03,
                       breath_cutoff=2500.0),
    "Harmonica": _tone([1.0, 0.70, 0.55, 0.35, 0.25, 0.15, 0.10],
                       0.02, 0.08, 0.80, 0.10, 6500, 0.7,
                       vibrato=7.0, breath=0.07, breath_cutoff=3000.0),
    # --- Orchestral ---
    "Violin": _tone([1.0, 0.75, 0.55, 0.40, 0.30, 0.22, 0.16, 0.12, 0.09, 0.07],
                    0.045, 0.10, 0.88, 0.12, 5200, 0.7,
                    vibrato=12.0, vibrato_rate=5.8, breath=0.03,
                    breath_cutoff=3500.0, chiff=0.06, chiff_decay=60.0),
    "Viola": _tone([1.0, 0.70, 0.50, 0.35, 0.25, 0.18, 0.12, 0.08],
                   0.05, 0.10, 0.88, 0.13, 3800, 0.7,
                   vibrato=10.0, vibrato_rate=5.6, breath=0.035,
                   breath_cutoff=3000.0, chiff=0.06, chiff_decay=60.0),
    "Cello": _tone([1.0, 0.80, 0.60, 0.45, 0.32, 0.24, 0.17, 0.12, 0.08],
                   0.05, 0.10, 0.88, 0.14, 4200, 0.75,
                   vibrato=9.0, vibrato_rate=5.4, breath=0.03,
                   breath_cutoff=3200.0, chiff=0.08, chiff_decay=60.0),
    "Double Bass": _tone([1.0, 0.65, 0.42, 0.26, 0.16, 0.10, 0.06],
                         0.05, 0.10, 0.86, 0.16, 2000, 0.8,
                         vibrato=5.0, breath=0.03, breath_cutoff=2200.0,
                         chiff=0.08, chiff_decay=60.0),
    "Tremolo Strings": _sound("saw", 0.05, 0.10, 0.86, 0.16, 4800, 0.55,
                              detune=10.0, vibrato=6.0, tremolo=0.4,
                              tremolo_rate=9.5),
    "Orchestra Hit": _tone([1.0, 0.80, 0.62, 0.48, 0.36, 0.26, 0.18, 0.12],
                           0.004, 0.32, 0.10, 0.16, 5200, 0.8,
                           detune=11.0, chiff=0.35, chiff_decay=35.0,
                           tail=0.2),
    "Timpani": _tone([1.0, 0.35, 0.22, 0.12, 0.08],
                     0.003, 0.85, 0.0, 0.20, 900, 0.95,
                     ratios=[1.0, 1.5, 2.0, 2.5, 3.0],
                     chiff=0.2, chiff_decay=100.0, tail=0.25),
    "Trumpet": _tone([1.0, 0.85, 0.70, 0.55, 0.42, 0.30, 0.22, 0.16, 0.10],
                     0.025, 0.08, 0.85, 0.10, 6500, 0.75,
                     vibrato=5.0, breath=0.025, breath_cutoff=4000.0,
                     chiff=0.06, chiff_decay=60.0),
    "Trombone": _tone([1.0, 0.80, 0.55, 0.38, 0.25, 0.16, 0.10],
                      0.03, 0.08, 0.85, 0.10, 4200, 0.75,
                      vibrato=4.0, breath=0.025, breath_cutoff=3500.0,
                      chiff=0.06, chiff_decay=60.0),
    "Tuba": _tone([1.0, 0.65, 0.40, 0.25, 0.15, 0.10],
                  0.04, 0.08, 0.85, 0.12, 1800, 0.8,
                  vibrato=3.0, breath=0.03, breath_cutoff=2200.0,
                  chiff=0.05, chiff_decay=60.0),
    "Muted Trumpet": _tone([1.0, 0.90, 0.80, 0.65, 0.50, 0.35, 0.20],
                           0.02, 0.06, 0.80, 0.08, 7500, 0.65,
                           vibrato=5.0, breath=0.03, breath_cutoff=4500.0,
                           chiff=0.06, chiff_decay=70.0),
    "French Horns": _tone([1.0, 0.70, 0.50, 0.32, 0.20, 0.12, 0.07],
                          0.06, 0.10, 0.88, 0.15, 2600, 0.75,
                          detune=5.0, vibrato=4.0, breath=0.025,
                          breath_cutoff=2500.0, chiff=0.05, chiff_decay=60.0),
    "Brass Section": _tone([1.0, 0.80, 0.62, 0.48, 0.36, 0.26, 0.18, 0.12],
                           0.03, 0.08, 0.86, 0.10, 5500, 0.7,
                           detune=7.0, vibrato=4.0, breath=0.02,
                           breath_cutoff=4000.0, chiff=0.05, chiff_decay=60.0),
    "Soprano Sax": _tone([1.0, 0.80, 0.65, 0.45, 0.30, 0.20, 0.12],
                         0.03, 0.07, 0.85, 0.10, 5200, 0.7,
                         vibrato=8.0, breath=0.045, breath_cutoff=3500.0,
                         chiff=0.05, chiff_decay=70.0),
    "Alto Sax": _tone([1.0, 0.75, 0.55, 0.40, 0.30, 0.20, 0.14, 0.10, 0.07],
                      0.035, 0.07, 0.85, 0.10, 3600, 0.72,
                      vibrato=7.0, breath=0.055, breath_cutoff=3200.0,
                      chiff=0.05, chiff_decay=70.0),
    "Tenor Sax": _tone([1.0, 0.80, 0.60, 0.45, 0.35, 0.25, 0.18, 0.12, 0.08, 0.06],
                       0.035, 0.07, 0.85, 0.11, 3000, 0.75,
                       vibrato=6.0, breath=0.055, breath_cutoff=2800.0,
                       chiff=0.06, chiff_decay=70.0),
    "Baritone Sax": _tone([1.0, 0.85, 0.65, 0.50, 0.38, 0.28, 0.20, 0.14,
                           0.10, 0.07, 0.05],
                          0.04, 0.07, 0.85, 0.12, 2200, 0.78,
                          vibrato=5.0, breath=0.06, breath_cutoff=2400.0,
                          chiff=0.06, chiff_decay=70.0),
    "Oboe": _tone([1.0, 0.25, 0.70, 0.20, 0.45, 0.15, 0.25, 0.10],
                  0.03, 0.06, 0.85, 0.08, 3500, 0.62,
                  vibrato=10.0, breath=0.04, breath_cutoff=3000.0,
                  chiff=0.06, chiff_decay=80.0),
    "English Horn": _tone([1.0, 0.22, 0.60, 0.16, 0.35, 0.12, 0.16, 0.06],
                          0.035, 0.06, 0.85, 0.09, 2200, 0.68,
                          vibrato=8.0, breath=0.045, breath_cutoff=2400.0,
                          chiff=0.06, chiff_decay=80.0),
    "Bassoon": _tone([1.0, 0.60, 0.50, 0.45, 0.30, 0.25, 0.15, 0.12, 0.08,
                      0.06, 0.04],
                     0.04, 0.07, 0.85, 0.11, 1700, 0.75,
                     vibrato=5.0, breath=0.065, breath_cutoff=2000.0,
                     chiff=0.07, chiff_decay=80.0),
    "Clarinet": _tone([1.0, 0.05, 0.55, 0.04, 0.28, 0.03, 0.15, 0.02, 0.08],
                      0.03, 0.06, 0.88, 0.08, 3000, 0.75,
                      vibrato=3.0, breath=0.03, breath_cutoff=2600.0,
                      chiff=0.05, chiff_decay=80.0),
    "Piccolo": _tone([1.0, 0.15, 0.25, 0.05, 0.10],
                     0.025, 0.08, 0.85, 0.08, 8000, 0.7,
                     vibrato=10.0, vibrato_rate=5.8, breath=0.075,
                     breath_cutoff=5000.0, chiff=0.08, chiff_decay=80.0),
    "Flute": _tone([1.0, 0.35, 0.18, 0.10, 0.06, 0.03],
                   0.035, 0.08, 0.86, 0.10, 5000, 0.75,
                   vibrato=8.0, vibrato_rate=5.5, breath=0.09,
                   breath_cutoff=3500.0, chiff=0.09, chiff_decay=70.0),
    "Recorder": _tone([1.0, 0.20, 0.12, 0.04, 0.03],
                      0.02, 0.07, 0.86, 0.08, 5500, 0.8,
                      vibrato=4.0, breath=0.08, breath_cutoff=4200.0,
                      chiff=0.08, chiff_decay=90.0),
    "Pan Flute": _tone([1.0, 0.10, 0.08, 0.03],
                       0.04, 0.08, 0.84, 0.10, 4500, 0.8,
                       vibrato=7.0, breath=0.12, breath_cutoff=3200.0,
                       chiff=0.12, chiff_decay=60.0),
    "Shakuhachi": _tone([1.0, 0.25, 0.15, 0.08, 0.04],
                        0.05, 0.10, 0.82, 0.12, 6000, 0.8,
                        vibrato=12.0, breath=0.15, breath_cutoff=3800.0,
                        chiff=0.15, chiff_decay=55.0),
    "Ocarina": _tone([1.0, 0.08, 0.06, 0.02],
                     0.03, 0.08, 0.86, 0.10, 3500, 0.85,
                     vibrato=6.0, breath=0.08, breath_cutoff=3000.0,
                     chiff=0.06, chiff_decay=90.0),
    # --- Guitars and folk ---
    "Jazz Guitar": _sound("pluck", 0.004, 0.08, 1.0, 0.10, 2200, 0.9,
                           ring=1.4, brightness=0.3),
    "Clean Guitar": _sound("pluck", 0.003, 0.06, 1.0, 0.09, 5000, 0.8,
                            ring=1.5, brightness=0.65, detune=4.0),
    "Muted Guitar": _sound("pluck", 0.002, 0.04, 1.0, 0.05, 1800, 0.9,
                            ring=0.25, brightness=0.5),
    "Overdrive Guitar": _tone([1.0, 0.80, 0.65, 0.50, 0.40, 0.30, 0.22, 0.15],
                              0.004, 0.25, 0.60, 0.12, 3200, 0.75,
                              detune=4.0, chiff=0.25, chiff_decay=55.0),
    "Distortion Guitar": _tone([1.0, 0.90, 0.80, 0.70, 0.60, 0.50, 0.40,
                                0.30, 0.22, 0.15, 0.10],
                               0.004, 0.30, 0.70, 0.14, 4500, 0.65,
                               detune=5.0, chiff=0.30, chiff_decay=60.0),
    "12-String Guitar": _sound("pluck", 0.003, 0.06, 1.0, 0.09, 6500, 0.8,
                               ring=1.5, brightness=0.65, detune=9.0),
    "Hawaiian Guitar": _sound("pluck", 0.004, 0.07, 1.0, 0.10, 2600, 0.85,
                              ring=1.8, brightness=0.4, vibrato=10.0),
    "Mandolin": _sound("pluck", 0.002, 0.04, 1.0, 0.07, 6000, 0.85,
                        ring=0.5, brightness=0.75, detune=8.0),
    "Ukulele": _sound("pluck", 0.003, 0.04, 1.0, 0.07, 3200, 0.9,
                       ring=0.45, brightness=0.45),
    "Banjo": _sound("pluck", 0.002, 0.04, 1.0, 0.07, 8500, 0.85,
                     ring=0.35, brightness=0.9, detune=4.0),
    "Sitar": _sound("pluck", 0.003, 0.06, 1.0, 0.10, 6000, 0.85,
                     ring=2.0, brightness=0.85, vibrato=6.0),
    "Koto": _sound("pluck", 0.002, 0.05, 1.0, 0.08, 4200, 0.9,
                    ring=1.2, brightness=0.7, vibrato=8.0),
    "Kalimba": _sound("fm", 0.002, 0.55, 0.0, 0.12, 5000, 0.85,
                       ratio=6.0, index=1.5, mod_decay=12.0,
                       chiff=0.12, chiff_decay=120.0, tail=0.15),
    "Steel Drums": _tone([1.0, 0.45, 0.25, 0.20, 0.10],
                         0.003, 0.50, 0.0, 0.12, 5000, 0.85,
                         ratios=[1.0, 2.0, 3.0, 4.0, 6.0],
                         chiff=0.12, chiff_decay=100.0, tail=0.15),
    "Fiddle": _tone([1.0, 0.78, 0.60, 0.45, 0.34, 0.26, 0.20, 0.15, 0.11, 0.08],
                    0.04, 0.09, 0.88, 0.11, 5500, 0.7,
                    vibrato=13.0, vibrato_rate=6.0, breath=0.03,
                    breath_cutoff=3800.0, chiff=0.08, chiff_decay=55.0),
    "Bagpipes": _tone([0.35, 1.0, 0.30, 0.60, 0.40, 0.25],
                      0.07, 0.05, 0.94, 0.20, 3500, 0.7,
                      ratios=[0.5, 1.0, 1.5, 2.0, 3.0, 4.0],
                      detune=6.0, vibrato=4.0, breath=0.09,
                      breath_cutoff=3000.0, chiff=0.06, chiff_decay=40.0),
    # --- Synth and bass ---
    "Acoustic Bass": _sound("pluck", 0.003, 0.10, 1.0, 0.09, 1200, 0.95,
                             ring=1.0, brightness=0.3, tail=0.12),
    "Finger Bass": _sound("pluck", 0.003, 0.09, 1.0, 0.08, 1500, 0.95,
                           ring=1.0, brightness=0.4),
    "Slap Bass 1": _sound("pluck", 0.002, 0.06, 1.0, 0.07, 4500, 0.9,
                           ring=0.7, brightness=0.85, chiff=0.3,
                           chiff_decay=60.0),
    "Fretless Bass": _tone([1.0, 0.35, 0.15, 0.08],
                           0.02, 0.12, 0.75, 0.12, 1300, 0.9,
                           vibrato=12.0, vibrato_rate=5.0),
    "Synth Strings 1": _sound("saw", 0.18, 0.18, 0.85, 0.35, 4500, 0.5,
                              detune=14.0, vibrato=5.0),
    "Synth Brass 1": _tone([1.0, 0.80, 0.62, 0.48, 0.36, 0.26, 0.18, 0.12],
                           0.05, 0.12, 0.80, 0.12, 4200, 0.7,
                           detune=10.0, vibrato=4.0),
    "Polysynth": _tone([1.0, 0.60, 0.45, 0.30, 0.20, 0.15, 0.10],
                       0.02, 0.12, 0.75, 0.15, 3800, 0.7, detune=6.0),
    "Charang": _tone([1.0, 0.80, 0.65, 0.50, 0.40, 0.30, 0.20, 0.15, 0.10],
                     0.004, 0.18, 0.55, 0.10, 5000, 0.7,
                     detune=6.0, chiff=0.22, chiff_decay=50.0),
    "Chiffer Lead": _tone([1.0, 0.30, 0.15, 0.08],
                          0.015, 0.12, 0.75, 0.10, 5000, 0.85,
                          vibrato=6.0, chiff=0.16, chiff_decay=28.0),
    "5th Saw Wave": _tone([1.0, 0.70, 0.50, 0.33, 0.25, 0.22, 0.20, 0.16, 0.12],
                          0.008, 0.10, 0.65, 0.10, 6500, 0.65,
                          ratios=[1.0, 1.5, 2.0, 3.0, 4.0, 4.5, 5.0, 6.0, 8.0],
                          detune=5.0),
    "Bass & Lead": _tone([0.50, 1.0, 0.70, 0.50, 0.40, 0.30, 0.22, 0.15, 0.10],
                         0.01, 0.10, 0.70, 0.10, 3500, 0.75,
                         ratios=[0.5, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0],
                         detune=5.0),
    # --- Voices and pads ---
    "Concert Choir": _tone([1.0, 0.70, 0.50, 0.40, 0.25, 0.18, 0.12, 0.08, 0.05],
                           0.10, 0.15, 0.85, 0.25, 4200, 0.65,
                           detune=10.0, vibrato=5.0, breath=0.09,
                           breath_cutoff=2800.0),
    "Synth Voice": _tone([1.0, 0.50, 0.30, 0.20, 0.10],
                         0.05, 0.15, 0.80, 0.20, 3600, 0.7,
                         detune=6.0, vibrato=12.0, breath=0.04,
                         breath_cutoff=2400.0),
    "Space Voice": _tone([1.0, 0.20, 0.15, 0.10, 0.05],
                         0.25, 0.20, 0.80, 0.40, 5000, 0.65,
                         detune=10.0, vibrato=8.0, breath=0.12,
                         breath_cutoff=3000.0),
    "Crystal": _sound("fm", 0.01, 0.80, 0.20, 0.40, 9000, 0.65,
                      ratio=3.5, index=1.5, mod_decay=2.0, tail=0.45),
    "Halo Pad": _sound("saw", 0.30, 0.20, 0.82, 0.40, 3000, 0.55,
                       detune=10.0, vibrato=5.0),
    "Sweep Pad": _tone([1.0, 0.40, 0.25, 0.12],
                       0.40, 0.30, 0.80, 0.45, 1800, 0.7,
                       detune=12.0, vibrato=4.0),
    "Metal Pad": _tone([1.0, 0.40, 0.50, 0.25, 0.30, 0.15],
                       0.20, 0.20, 0.75, 0.40, 7000, 0.6,
                       ratios=[1.0, 1.41, 2.0, 2.83, 4.0, 5.2],
                       detune=8.0),
    "Atmosphere": _tone([1.0, 0.30, 0.25, 0.10],
                        0.30, 0.20, 0.80, 0.50, 5000, 0.65,
                        ratios=[1.0, 1.5, 2.0, 3.0],
                        detune=12.0, vibrato=6.0, breath=0.10,
                        breath_cutoff=2800.0),
    "Soundtrack": _sound("saw", 0.25, 0.20, 0.85, 0.50, 2600, 0.55,
                         detune=16.0, vibrato=5.0),
    # --- Mallets and bells ---
    "Vibraphone": _tone([1.0, 0.0, 0.02, 0.30],
                        0.003, 2.2, 0.0, 0.40, 8000, 0.8,
                        tremolo=0.4, tremolo_rate=5.5,
                        chiff=0.10, chiff_decay=110.0, tail=0.3),
    "Glockenspiel": _tone([1.0, 0.45, 0.25],
                          0.002, 0.90, 0.0, 0.25, 11000, 0.7,
                          ratios=[1.0, 2.76, 5.4],
                          chiff=0.10, chiff_decay=120.0, tail=0.35),
    "Xylophone": _tone([1.0, 0.35],
                       0.002, 0.35, 0.0, 0.10, 8000, 0.85,
                       ratios=[1.0, 3.0], chiff=0.14, chiff_decay=110.0),
    "Dulcimer": _sound("pluck", 0.003, 0.06, 1.0, 0.10, 6500, 0.85,
                       ring=1.8, brightness=0.65, detune=7.0, tail=0.2),
    "Tinker Bell": _sound("fm", 0.002, 0.50, 0.0, 0.20, 12000, 0.65,
                          ratio=2.7, index=2.5, mod_decay=2.5,
                          vibrato=8.0, tail=0.25),
}


_DRUM_DEFAULTS = {
    "kick_start": 150.0, "kick_end": 48.0, "kick_decay": 9.0,
    "kick_len": 0.28, "kick_click": 0.45,
    "snare_tone_hz": 190.0, "snare_noise": 0.55, "snare_decay": 22.0,
    "snare_len": 0.22,
    "hat_bright": 6500.0, "hat_decay": 60.0,
    "open_hat_decay": 0.0, "open_hat_len": 0.42,
    "clap_decay": 14.0, "clap_len": 0.30,
    "clap_offsets": (0.0, 0.012, 0.024, 0.040),
    "clap_short": 200.0, "clap_bright": 1400.0,
    "tom_hz": 170.0, "tom_decay": 9.0, "tom_len": 0.40,
    "tom_sweep": 12.0, "tom_floor": 0.62,
    "rim_hz": 900.0, "rim_decay": 95.0, "rim_len": 0.07,
    "crash_decay": 2.4, "crash_len": 1.6, "crash_bright": 5000.0,
}

# Each kit changes the same eight drum parts, the way real kits differ:
# an 808 has a long sub kick, brushes hiss, orchestral timpani ring, and the
# SFX kit turns the eight parts into effects. See the notes above.
KIT_SOUNDS = {
    "Noise drums": {},
    "Acoustic kit": {"kick_decay": 8.0, "kick_len": 0.30,
                     "kick_click": 0.5, "snare_tone_hz": 190.0,
                     "hat_decay": 55.0, "tom_hz": 150.0,
                     "crash_decay": 2.0, "crash_len": 1.9},
    "Electro kit": {"kick_start": 210.0, "kick_end": 55.0,
                    "kick_decay": 20.0, "kick_click": 0.7,
                    "snare_tone_hz": 240.0, "snare_noise": 0.7,
                    "hat_decay": 95.0, "hat_bright": 7500.0,
                    "tom_hz": 260.0, "clap_decay": 18.0,
                    "crash_decay": 3.2, "crash_bright": 6500.0},
    "Hip hop kit": {"kick_decay": 5.0, "kick_end": 38.0,
                    "kick_len": 0.5, "snare_tone_hz": 205.0,
                    "clap_decay": 11.0, "hat_decay": 40.0,
                    "tom_hz": 140.0, "crash_decay": 2.6},
    "808 kit": {"kick_start": 120.0, "kick_end": 42.0,
                "kick_decay": 3.4, "kick_len": 0.9, "kick_click": 0.25,
                "snare_tone_hz": 200.0, "snare_decay": 16.0,
                "hat_decay": 70.0, "hat_bright": 8000.0,
                "open_hat_decay": 3.6, "open_hat_len": 0.62,
                "clap_decay": 8.0, "tom_hz": 120.0, "tom_len": 0.6,
                "tom_decay": 7.0, "rim_hz": 1100.0, "rim_decay": 160.0,
                "crash_decay": 3.8, "crash_len": 0.9,
                "crash_bright": 8000.0},
    "Room kit": {"kick_decay": 7.0, "kick_len": 0.32,
                 "snare_decay": 15.0, "hat_decay": 45.0,
                 "tom_hz": 160.0, "crash_decay": 1.5, "crash_len": 2.3},
    "Power kit": {"kick_start": 170.0, "kick_end": 50.0,
                  "kick_decay": 10.0, "kick_len": 0.36,
                  "kick_click": 0.8, "snare_tone_hz": 200.0,
                  "snare_noise": 0.65, "snare_decay": 16.0,
                  "hat_decay": 50.0, "tom_hz": 160.0,
                  "crash_decay": 1.8, "crash_len": 2.1},
    "Jazz kit": {"kick_start": 130.0, "kick_end": 50.0,
                 "kick_decay": 7.0, "kick_len": 0.34, "kick_click": 0.35,
                 "snare_tone_hz": 210.0, "snare_noise": 0.45,
                 "snare_decay": 26.0, "hat_decay": 50.0,
                 "clap_decay": 14.0, "tom_hz": 150.0,
                 "crash_decay": 1.5, "crash_len": 2.5},
    "Brush kit": {"kick_decay": 7.0, "kick_len": 0.34,
                  "kick_click": 0.3, "snare_tone_hz": 180.0,
                  "snare_noise": 0.95, "snare_decay": 11.0,
                  "snare_len": 0.28, "hat_decay": 45.0, "tom_hz": 140.0,
                  "clap_decay": 10.0, "crash_decay": 2.0,
                  "crash_len": 2.1},
    "Orchestral kit": {"kick_start": 110.0, "kick_end": 38.0,
                       "kick_decay": 4.5, "kick_len": 0.75,
                       "kick_click": 0.25, "snare_tone_hz": 200.0,
                       "snare_noise": 0.7, "snare_decay": 24.0,
                       "hat_decay": 55.0, "open_hat_decay": 5.0,
                       "clap_offsets": (0.0, 0.028), "clap_short": 260.0,
                       "clap_bright": 2600.0, "clap_len": 0.14,
                       "clap_decay": 24.0, "tom_hz": 125.0,
                       "tom_sweep": 4.0, "tom_floor": 0.9,
                       "tom_decay": 5.0, "tom_len": 1.2,
                       "crash_decay": 1.4, "crash_len": 2.3,
                       "crash_bright": 6500.0},
    "SFX kit": {"kick_start": 110.0, "kick_end": 42.0,
                "kick_decay": 7.0, "kick_len": 0.46,
                "kick_click": 0.35, "snare_tone_hz": 260.0,
                "snare_noise": 0.9, "snare_decay": 18.0,
                "snare_len": 0.26, "hat_bright": 6000.0,
                "hat_decay": 120.0, "open_hat_decay": 4.0,
                "open_hat_len": 1.1,
                "clap_offsets": (0.0, 0.022, 0.045, 0.07, 0.10, 0.13),
                "clap_short": 40.0, "clap_len": 0.6, "clap_decay": 7.0,
                "tom_hz": 120.0, "tom_sweep": 20.0, "tom_floor": 0.5,
                "tom_decay": 14.0, "tom_len": 0.3,
                "rim_hz": 1500.0, "rim_decay": 160.0, "rim_len": 0.04,
                "crash_decay": 1.6, "crash_len": 2.1,
                "crash_bright": 2600.0},
    "Standard 3 kit": {"kick_start": 160.0, "kick_end": 50.0,
                       "kick_decay": 8.5, "kick_click": 0.65,
                       "snare_tone_hz": 195.0, "snare_noise": 0.65,
                       "snare_decay": 20.0, "hat_decay": 58.0,
                       "tom_hz": 155.0, "crash_decay": 2.2,
                       "crash_len": 1.9},
    "CM-64 kit": {"kick_start": 180.0, "kick_end": 50.0,
                  "kick_decay": 14.0, "snare_tone_hz": 230.0,
                  "snare_noise": 0.55, "snare_decay": 26.0,
                  "hat_decay": 85.0, "clap_decay": 18.0, "tom_hz": 200.0,
                  "crash_decay": 3.0, "crash_len": 1.8,
                  "crash_bright": 6500.0},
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
    rng = np.random.default_rng(
        11 + kind * 17 + sum(ord(ch) for ch in str(kit)))
    if kind == 0:  # kick: low thump with a short beater click
        length = max(1, int(float(p["kick_len"]) * rate))
        t = np.arange(length, dtype=np.float32) / rate
        frequency = (float(p["kick_start"]) * np.exp(-t * 28.0) +
                     float(p["kick_end"]))
        phase = 2.0 * math.pi * np.cumsum(frequency) / rate
        body = np.sin(phase) * np.exp(-t * float(p["kick_decay"]))
        click = float(p.get("kick_click", 0.0))
        if click > 0.0:
            burst = (rng.standard_normal(length).astype(np.float32) *
                     np.exp(-t * 900.0))
            body = body + click * 0.35 * _bright(burst, 1800.0, rate)
        fade = min(length, max(1, int(rate * 0.012)))
        body[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)
        return body.astype(np.float32)
    if kind == 1:  # snare: low shell tone plus bright wire buzz
        length = max(1, int(float(p.get("snare_len", 0.22)) * rate))
        t = np.arange(length, dtype=np.float32) / rate
        noise = rng.standard_normal(length).astype(np.float32)
        wires = _bright(_soften(noise, 9000.0, rate), 1400.0, rate)
        tone = np.sin(2.0 * math.pi * float(p["snare_tone_hz"]) * t
                      ).astype(np.float32)
        mix = float(p["snare_noise"])
        body = (mix * wires * np.exp(-t * float(p["snare_decay"])) +
                (1.0 - mix) * tone * np.exp(-t * 30.0))
        fade = min(length, max(1, int(rate * 0.01)))
        body[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)
        return body.astype(np.float32)
    if kind == 2:  # closed hat: bright metallic tick, very short
        length = max(1, int(0.09 * rate))
        t = np.arange(length, dtype=np.float32) / rate
        noise = rng.standard_normal(length).astype(np.float32)
        metal = _bright(noise, float(p["hat_bright"]), rate)
        return (0.55 * metal * np.exp(-t * float(p["hat_decay"]))
                ).astype(np.float32)
    if kind == 3:  # clap (or castanets / crowd claps): short bursts
        length = max(1, int(float(p.get("clap_len", 0.30)) * rate))
        t = np.arange(length, dtype=np.float32) / rate
        noise = rng.standard_normal(length).astype(np.float32)
        gate = np.zeros(length, np.float32)
        short = float(p.get("clap_short", 200.0))
        for offset in p.get("clap_offsets", (0.0, 0.012, 0.024, 0.040)):
            start = min(length - 1, int(float(offset) * rate))
            gate[start:] += np.exp(-t[:length - start] * short).astype(np.float32)
        body = _soften(_bright(noise, float(p.get("clap_bright", 1400.0)),
                               rate), 9000.0, rate)
        return (0.75 * body * np.minimum(gate, 2.5) *
                np.exp(-t * float(p["clap_decay"]) / 2.0)).astype(np.float32)
    if kind == 4:  # open hat: the same metal, left to ring
        decay = (float(p.get("open_hat_decay", 0.0)) or
                 float(p["hat_decay"]) * 0.18)
        length = max(1, int(float(p.get("open_hat_len", 0.42)) * rate))
        t = np.arange(length, dtype=np.float32) / rate
        noise = rng.standard_normal(length).astype(np.float32)
        metal = _bright(noise, float(p["hat_bright"]), rate)
        return (0.5 * metal * np.exp(-t * decay)).astype(np.float32)
    if kind == 5:  # tom: pitched drum with a stick hit
        length = max(1, int(float(p.get("tom_len", 0.40)) * rate))
        t = np.arange(length, dtype=np.float32) / rate
        sweep = float(p.get("tom_sweep", 12.0))
        floor = float(p.get("tom_floor", 0.62))
        hz = float(p["tom_hz"])
        frequency = hz * np.exp(-t * sweep) + hz * floor
        phase = 2.0 * math.pi * np.cumsum(frequency) / rate
        body = np.sin(phase) * np.exp(-t * float(p["tom_decay"]))
        stick = (rng.standard_normal(length).astype(np.float32) *
                 np.exp(-t * 600.0))
        body = body + 0.12 * _bright(stick, 1500.0, rate)
        fade = min(length, max(1, int(rate * 0.015)))
        body[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)
        return body.astype(np.float32)
    if kind == 6:  # rim: a dry wooden click
        length = max(1, int(float(p.get("rim_len", 0.07)) * rate))
        t = np.arange(length, dtype=np.float32) / rate
        noise = rng.standard_normal(length).astype(np.float32)
        hz = float(p.get("rim_hz", 900.0))
        decay = float(p.get("rim_decay", 95.0))
        return (0.65 * np.sin(2.0 * math.pi * hz * t) * np.exp(-t * decay) +
                0.35 * _bright(noise, 3500.0, rate) *
                np.exp(-t * decay * 1.3)).astype(np.float32)
    # crash: a long bright wash that fades
    length = max(1, int(float(p.get("crash_len", 1.6)) * rate))
    t = np.arange(length, dtype=np.float32) / rate
    noise = rng.standard_normal(length).astype(np.float32)
    wash = _bright(noise, float(p.get("crash_bright", 5000.0)), rate)
    out = (0.5 * wash * np.exp(-t * float(p["crash_decay"]))).astype(np.float32)
    fade = min(length, max(1, int(rate * 0.02)))
    out[:fade] *= np.linspace(0.0, 1.0, fade, dtype=np.float32)
    return out


def _pan_gains(pan):
    pan = max(-1.0, min(1.0, float(pan)))
    angle = (pan + 1.0) * math.pi / 4.0
    return math.cos(angle), math.sin(angle)


def _voice(settings, frequency, count, rate, phase=0.0, velocity=1.0):
    """One note of one sound, shaped by the envelope of the sound."""
    count = max(1, int(count))
    kind = settings.get("wave", "sine")
    partials = settings.get("partials")
    ratios = settings.get("ratios")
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
                            duty=_number(settings.get("duty", 0.5), 0.5),
                            partials=partials, ratios=ratios,
                            vibrato_rate=_number(
                                settings.get("vibrato_rate", 5.5), 5.5))
    base = np.asarray(base, np.float32)
    t = np.arange(count, dtype=np.float32) / float(rate)
    rms = float(np.sqrt(np.mean(base.astype(np.float64) ** 2)))
    breath = _number(settings.get("breath", 0.0))
    chiff = _number(settings.get("chiff", 0.0))
    if rms > 1e-6 and (breath > 0.0 or chiff > 0.0):
        seed = int(abs(float(frequency)) * 13.0) % 100003 + 31
        rng = np.random.default_rng(seed)
        noise = rng.standard_normal(count).astype(np.float32)
        if breath > 0.0:
            # The air of a wind instrument: soft high noise.
            band = _bright(noise, 320.0, rate)
            cap = _number(settings.get("breath_cutoff", 0.0), 0.0)
            if cap > 0.0:
                band = _soften(band, cap, rate)
            level = float(np.sqrt(np.mean(band.astype(np.float64) ** 2)))
            if level > 1e-7:
                base = base + (band * (rms * breath / level)
                               ).astype(np.float32)
        if chiff > 0.0:
            # A short noisy onset: the bow, pick, hammer or key click.
            decay = _number(settings.get("chiff_decay", 50.0), 50.0)
            burst = noise * np.exp(-t * decay).astype(np.float32)
            burst = _soften(_bright(burst, 600.0, rate), 7000.0, rate)
            level = float(np.sqrt(np.mean(burst.astype(np.float64) ** 2)))
            if level > 1e-7:
                base = base + (burst * (rms * chiff / level)
                               ).astype(np.float32)
    base = base * _envelope(count, rate,
                            _number(settings.get("attack", 0.008), 0.008),
                            _number(settings.get("decay", 0.09), 0.09),
                            _number(settings.get("sustain", 0.65), 0.65),
                            _number(settings.get("release", 0.10), 0.10))
    tremolo = _number(settings.get("tremolo", 0.0))
    if tremolo:
        # The motor of a vibraphone or the bow of tremolo strings.
        trem_rate = _number(settings.get("tremolo_rate", 5.5), 5.5)
        base = base * (1.0 + tremolo * np.sin(
            2.0 * math.pi * trem_rate * t)).astype(np.float32)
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


def tempo_map_step(item):
    """Absolute step of a tempo_map entry, or None if it is not valid.

    A new entry has {"step": n, "bpm": value}; an old entry with
    {"bar": n, "bpm": value} maps to the first step of that bar.
    """
    try:
        if isinstance(item, dict):
            if "step" in item:
                return max(0, int(item["step"]))
            if "bar" in item:
                return max(0, (int(item["bar"]) - 1) * STEPS_PER_BAR)
            return None
        return max(0, (int(item[0]) - 1) * STEPS_PER_BAR)
    except (TypeError, ValueError, IndexError):
        return None


def tempo_map_bpm(item, default=120.0):
    """The tempo value of a tempo_map entry, or None if it is not valid."""
    try:
        if isinstance(item, dict):
            return _number(item.get("bpm", default), default)
        return _number(item[1], default)
    except (TypeError, ValueError, IndexError):
        return None


def tempo_map_ramp(item):
    """True when a tempo entry ramps smoothly from the previous tempo."""
    return bool(isinstance(item, dict) and item.get("ramp"))


def meter_map_step(item, spec=None):
    """Absolute step of a meter_map entry, or None if it is not valid."""
    try:
        if isinstance(item, dict):
            if "step" in item:
                return max(0, int(item["step"]))
            if "bar" in item:
                if spec is not None:
                    return song_step_for_bar(spec, item["bar"])
                return max(0, (int(item["bar"]) - 1) * STEPS_PER_BAR)
            return None
        if isinstance(item, (tuple, list)) and len(item) >= 2:
            if spec is not None:
                return song_step_for_bar(spec, item[0])
            return max(0, (int(item[0]) - 1) * STEPS_PER_BAR)
    except (TypeError, ValueError, IndexError):
        return None
    return None


def meter_map_time(item):
    """The normal time signature text of a meter_map entry."""
    try:
        if isinstance(item, dict):
            raw = (item.get("time") or item.get("time_signature")
                   or item.get("meter") or item.get("value"))
        else:
            raw = item[1]
    except (TypeError, ValueError, IndexError):
        return None
    if raw is None:
        return None
    return audio_formats.meter_info(raw)["time"]


def key_map_step(item, spec=None):
    """Absolute step of a key_map entry, or None if it is not valid."""
    try:
        if isinstance(item, dict):
            if "step" in item:
                return max(0, int(item["step"]))
            if "bar" in item:
                if spec is not None:
                    return song_step_for_bar(spec, item["bar"])
                return max(0, (int(item["bar"]) - 1) * STEPS_PER_BAR)
            return None
        if isinstance(item, (tuple, list)) and len(item) >= 2:
            if len(item) >= 3:
                return max(0, int(item[0]))
            if spec is not None:
                return song_step_for_bar(spec, item[0])
            return max(0, (int(item[0]) - 1) * STEPS_PER_BAR)
    except (TypeError, ValueError, IndexError):
        return None
    return None


def song_bar_spans(spec):
    """The bars of the song, with their start step and meter."""
    bars = max(1, min(8, int(_number(spec.get("bars", 2), 2))))
    base_time = (spec.get("time") or spec.get("time_signature")
                 or spec.get("meter") or "4/4")
    return audio_formats.meter_bar_spans(bars, base_time,
                                          spec.get("meter_map") or [])


def song_total_steps(spec):
    return sum(span["steps"] for span in song_bar_spans(spec))


def song_step_for_bar(spec, bar):
    """The first step of a bar (1-based)."""
    try:
        bar = int(bar)
    except (TypeError, ValueError):
        bar = 1
    spans = song_bar_spans(spec)
    for span in spans:
        if span["bar"] == bar:
            return span["start"]
    if bar <= 1:
        return 0
    return spans[-1]["start"] + spans[-1]["steps"]


def song_bar_for_step(spec, step):
    """The bar number (1-based) that holds a step."""
    try:
        step = max(0, int(step))
    except (TypeError, ValueError):
        step = 0
    spans = song_bar_spans(spec)
    for span in spans:
        if span["start"] <= step < span["start"] + span["steps"]:
            return span["bar"]
    return spans[-1]["bar"] if spans else 1


def _valid_key_name(value, default="C"):
    text = str(value or "").strip()
    return text if text in SEMITONES else default


def _valid_scale_name(value, default="Major"):
    text = str(value or "").strip()
    return text if text in SCALES else default


def song_key_changes(spec):
    """Sorted [(step, key, scale)] with the base key at step 0."""
    base_key = _valid_key_name(spec.get("key"), "C")
    base_scale = _valid_scale_name(spec.get("scale"), "Major")
    changes = {0: (base_key, base_scale)}
    for item in spec.get("key_map") or []:
        try:
            if isinstance(item, dict):
                if "step" in item:
                    step = max(0, int(item["step"]))
                elif "bar" in item:
                    step = song_step_for_bar(spec, item["bar"])
                else:
                    continue
                key = _valid_key_name(item.get("key", base_key), base_key)
                scale = _valid_scale_name(
                    item.get("scale", item.get("mode", base_scale)),
                    base_scale)
            elif isinstance(item, (tuple, list)) and len(item) >= 2:
                if len(item) >= 3:
                    step = max(0, int(item[0]))
                    key = _valid_key_name(item[1], base_key)
                    scale = _valid_scale_name(item[2], base_scale)
                else:
                    step = song_step_for_bar(spec, item[0])
                    key, scale = base_key, base_scale
            else:
                continue
        except (TypeError, ValueError, IndexError):
            continue
        changes[step] = (key, scale)
    return sorted((step, key, scale)
                  for step, (key, scale) in changes.items())


def song_key_at_step(spec, step):
    """The key and scale that play at a step."""
    changes = song_key_changes(spec)
    key, scale = changes[0][1], changes[0][2]
    try:
        step = int(step)
    except (TypeError, ValueError):
        step = 0
    for change_step, change_key, change_scale in changes:
        if change_step <= step:
            key, scale = change_key, change_scale
        else:
            break
    return key, scale


def song_tempo_changes(spec):
    """Sorted [(step, bpm)] with the base tempo at step 0, ramps expanded."""
    base = _clamp(_number(spec.get("bpm", 120), 120), 30.0, 320.0)
    points = {0: [base, False]}
    for entry in spec.get("tempo_map") or []:
        step = tempo_map_step(entry)
        value = tempo_map_bpm(entry, base)
        if step is None or value is None:
            continue
        points[step] = [_clamp(value, 30.0, 320.0), tempo_map_ramp(entry)]
    out = []
    prev_step = 0
    prev_bpm = points[0][0] if 0 in points else base
    out.append((0, prev_bpm))
    for step in sorted(points):
        bpm, ramp = points[step]
        if step <= 0:
            prev_step = 0
            prev_bpm = bpm
            out[0] = (0, bpm)
            continue
        if ramp and step > prev_step:
            span = step - prev_step
            for offset in range(1, span + 1):
                value = prev_bpm + (bpm - prev_bpm) * (
                    float(offset) / float(span))
                if out and out[-1][0] == prev_step + offset:
                    out[-1] = (prev_step + offset, value)
                else:
                    out.append((prev_step + offset, value))
        else:
            if out and out[-1][0] == step:
                out[-1] = (step, bpm)
            else:
                out.append((step, bpm))
        prev_step = step
        prev_bpm = bpm
    return out


def song_step_times(spec):
    """The start time in seconds of each step, plus the time after it."""
    bpm = _clamp(_number(spec.get("bpm", 120), 120), 30.0, 320.0)
    steps = song_total_steps(spec)
    changes = song_tempo_changes(spec)
    times = [0.0]
    index = 0
    value = bpm
    for step in range(steps):
        while index < len(changes) and changes[index][0] <= step:
            value = changes[index][1]
            index += 1
        times.append(times[-1] + (60.0 / value / 2.0))
    return times


def song_loop_frames(spec, rate=44100):
    """The exact number of samples in one full cycle of the song."""
    rate = max(8000, min(96000, int(rate)))
    return int(math.ceil(song_step_times(spec)[-1] * rate))


def render_song(spec, rate=44100, tail_seconds=None):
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
    steps = song_total_steps(spec)
    step_seconds = 60.0 / bpm / 2.0
    step_times = song_step_times(spec)
    loop_frames = int(math.ceil(step_times[-1] * rate))
    if tail_seconds is None:
        extra = rate // 4
    else:
        extra = max(0, int(round(max(0.0, float(tail_seconds)) * rate)))
    total = loop_frames + extra
    mix = np.zeros((total, 2), np.float32)
    swing = _clamp(_number(spec.get("swing", 0.0)), 0.0, 0.75)
    human = _clamp(_number(spec.get("humanize", 0.0)), 0.0, 1.0)
    rng = np.random.default_rng(2024)
    reverb_send = np.zeros((total, 2), np.float32)
    delay_send = np.zeros((total, 2), np.float32)
    kit_name = spec.get("kit") or DRUM_KITS[0]

    def hit_start(step):
        step = int(step)
        if step < 0:
            return -1
        if step >= steps:
            return total
        this_step = step_times[step + 1] - step_times[step]
        offset = this_step * (swing * 0.5 if step % 2 else 0.0)
        if human:
            offset += float(rng.normal(0.0, 0.004 * human))
        return int(round((step_times[step] + offset) * rate))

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
                hold = int(round((step_times[step + length]
                                  - step_times[step]) * rate))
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
                   "shape": INSTRUMENT_SHAPE.get(name), "notes": notes}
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
            trims = KIT_PIECE_GAIN.get(sound_kit) or {}
            for start, piece, loud in job["hits"]:
                if drum_bank is not None:
                    note = drum_note(sound_kit, piece)
                    voice = _bank_note(drum_bank, note, int(2.0 * rate), rate,
                                       1.0, None, True)
                    count = min(len(voice), total - start)
                    if count <= 0:
                        continue
                    loud_piece = loud * float(trims.get(int(piece), 1.0))
                    bus[start:start + count, 0] += (voice[:count, 0] *
                                                    loud_piece * left)
                    bus[start:start + count, 1] += (voice[:count, 1] *
                                                    loud_piece * right)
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
                    shape = job.get("shape")
                    if shape:
                        fade = _number(shape.get("fade_in", 0.0))
                        if fade > 0.0:
                            voice = np.array(voice, copy=True)
                            span = min(count, max(1, int(fade * rate)))
                            voice[:span] *= np.linspace(
                                0.0, 1.0, span, dtype=np.float32)[:, None]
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


def render_loop_song(spec, rate=44100):
    """Render one exact cycle, with the tail folded back to the start.

    The loop has no extra silence at the end. Room and echo tails that run
    past the last beat wrap around into the first beat, so the end joins the
    start without a gap or a click.
    """
    rate = max(8000, min(96000, int(rate)))
    bpm = _clamp(_number(spec.get("bpm", 120), 120), 30.0, 320.0)
    step_seconds = 60.0 / bpm / 2.0
    tail_seconds = min(4.0, max(2.0, 3.0 * step_seconds + 0.75))
    data, rate = render_song(spec, rate, tail_seconds=tail_seconds)
    loop_frames = song_loop_frames(spec, rate)
    if loop_frames <= 0:
        return np.ascontiguousarray(data, np.float32), rate
    loop = np.array(data[:loop_frames], np.float32, copy=True)
    tail = np.array(data[loop_frames:], np.float32, copy=True)
    if len(tail):
        # Fade the far end of the spare tail so its cutoff cannot click.
        fade = min(len(tail), max(1, int(rate * 0.02)))
        tail[-fade:] *= np.linspace(1.0, 0.0, fade,
                                    dtype=np.float32)[:, None]
        full_cycles = len(tail) // loop_frames
        if full_cycles:
            chunks = tail[:full_cycles * loop_frames].reshape(
                full_cycles, loop_frames, -1)
            loop += chunks.sum(axis=0)
        rest = tail[full_cycles * loop_frames:]
        if len(rest):
            loop[:len(rest)] += rest
    over = float(np.max(np.abs(loop))) if loop.size else 0.0
    if over > 1.0:
        loop *= 1.0 / over
    return np.ascontiguousarray(loop, np.float32), rate


def song_seconds(spec):
    return song_step_times(spec)[-1]


def add_metronome_clicks(spec, data, rate=44100, loop=False):
    """Add a click on each beat to preview audio, with a strong beat 1."""
    out = np.array(data, dtype=np.float32, copy=True)
    if out.ndim == 1:
        out = np.repeat(out[:, None], 2, axis=1)
    spans = song_bar_spans(spec)
    times = song_step_times(spec)
    total_steps = max(0, len(times) - 1)
    clicks = []
    for span in spans:
        beat_steps = max(1, int(span.get("beat_steps") or STEPS_PER_BAR))
        for offset in range(0, int(span["steps"]), beat_steps):
            step = int(span["start"]) + offset
            if 0 <= step < total_steps:
                clicks.append((step, offset == 0))
    for step, accent in clicks:
        start = int(round(times[step] * rate))
        length = max(1, int(rate * 0.03))
        t = np.arange(length, dtype=np.float32) / float(rate)
        freq = 1600.0 if accent else 1000.0
        env = np.exp(-t * 150.0).astype(np.float32)
        wave = (np.sin(2.0 * np.pi * freq * t) * env *
                (0.20 if accent else 0.11)).astype(np.float32)
        stereo = np.repeat(wave[:, None], 2, axis=1)
        if loop and len(out) > 0:
            idx = (start + np.arange(length)) % len(out)
            for channel in (0, 1):
                out[idx, channel] += stereo[:, channel]
        else:
            end = min(len(out), start + length)
            if end > start:
                out[start:end] += stereo[:end - start]
    np.clip(out, -1.0, 1.0, out=out)
    return np.ascontiguousarray(out, np.float32)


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


def _track_chunk(events, end_tick=None):
    events = sorted(events, key=lambda item: (item[0], item[1]))
    data = bytearray()
    last = 0
    for tick, _order, payload in events:
        tick = max(last, int(tick))
        data += _varint(tick - last)
        data += payload
        last = tick
    target = max(last, int(end_tick or 0))
    data += _varint(target - last) + b"\xff\x2f\x00"
    return b"MTrk" + len(data).to_bytes(4, "big") + bytes(data)


def _note_events(notes, channel, step_ticks, max_steps=None):
    events = []
    for note in notes:
        try:
            step, midi, length = [int(v) for v in note[:3]]
        except (TypeError, ValueError, IndexError):
            continue
        if max_steps is not None:
            if step < 0 or step >= int(max_steps):
                continue
            length = min(max(1, length), int(max_steps) - step)
        velocity = 100
        if len(note) > 3:
            velocity = int(_clamp(_number(note[3], 1.0) * 112, 10, 127))
        start = step * step_ticks
        end = (step + max(1, length)) * step_ticks
        events.append((start, 2, bytes([0x90 | channel, midi & 0x7F, velocity])))
        events.append((end, 1, bytes([0x80 | channel, midi & 0x7F, 0])))
    return events


def _drum_events(hits, step_ticks, max_steps=None):
    events = []
    for hit in hits:
        try:
            step, piece = int(hit[0]), int(hit[1])
            length = int(hit[2]) if len(hit) > 2 else 1
        except (TypeError, ValueError, IndexError):
            continue
        if max_steps is not None:
            if step < 0 or step >= int(max_steps):
                continue
            length = min(max(1, length), int(max_steps) - step)
        note = MIDI_DRUMS.get(piece % len(DRUM_NAMES), 36)
        start = step * step_ticks
        end = (step + max(1, length)) * step_ticks
        events.append((start, 2, bytes([0x99, note, 110])))
        events.append((end, 1, bytes([0x89, note, 0])))
    return events


def _midi_text(kind, text):
    """A MIDI meta event that holds text, as UTF-8 bytes."""
    data = str(text or "").encode("utf-8", "replace")
    return bytes([0xFF, kind]) + _varint(len(data)) + data


def midi_time_signature(spec):
    """The song meter as (beats per bar, power-of-two denominator)."""
    raw = (spec.get("time") or spec.get("time_signature")
           or spec.get("meter") or "4/4")
    if isinstance(raw, (tuple, list)) and len(raw) >= 2:
        raw = "%d/%d" % (int(raw[0]), int(raw[1]))
    beats, beat_type, _steps = audio_formats.time_signature_steps(raw)
    if beat_type > 0 and beat_type & (beat_type - 1) == 0:
        exponent = beat_type.bit_length() - 1
    else:
        exponent = max(0, min(6, int(round(math.log2(max(1, beat_type))))))
    return beats, min(6, exponent)


def midi_meter_exponent(beat_type):
    beat_type = max(1, int(beat_type))
    if beat_type & (beat_type - 1) == 0:
        return beat_type.bit_length() - 1
    return max(0, min(6, int(round(math.log2(beat_type)))))


def midi_key_signature(spec):
    """The song key as (fifths, minor flag) for the MIDI key event."""
    key_name = str(spec.get("key") or "C")
    scale_name = str(spec.get("scale") or "Major")
    if scale_name == "Off":
        fifths = 0
    else:
        fifths = audio_formats.key_signature_fifths(key_name, scale_name)
    fifths = max(-7, min(7, int(fifths)))
    minor = 1 if scale_name in ("Minor", "Dorian", "Phrygian",
                                "Pentatonic minor", "Blues") else 0
    return fifths, minor


def track_display_name(track, index=0):
    """The name of a studio track, for the MIDI track name event."""
    name = str(track.get("name") or "").strip()
    if name:
        return name
    instrument = str(track.get("instrument") or "").strip()
    if instrument:
        return instrument
    if is_drum_sound(instrument):
        return "Drums"
    return "Track %d" % (index + 1)


def midi_bytes(spec):
    """A Standard MIDI File (format 1) of the song, for other programs.

    One MIDI track for each studio track with its track name, the drums on
    channel 10, and a conductor track that holds the tempo map, time
    signature, key signature and markers.
    """
    ppq = 480
    step_ticks = ppq // 2  # an eighth note
    conductor = []
    for step, value in song_tempo_changes(spec):
        tick = max(0, step * step_ticks)
        tempo = max(1, int(round(60_000_000.0 / value)))
        conductor.append((tick, 1, b"\xff\x51\x03" +
                          tempo.to_bytes(3, "big")))
    previous_meter = None
    for span in song_bar_spans(spec):
        meter = (span["beats"], span["beat_type"])
        if meter == previous_meter:
            continue
        previous_meter = meter
        tick = max(0, int(span["start"]) * step_ticks)
        conductor.append((tick, 1, bytes([
            0xFF, 0x58, 0x04, span["beats"],
            midi_meter_exponent(span["beat_type"]), 24, 8])))
    previous_key = None
    for step, key_name, scale_name in song_key_changes(spec):
        fifths, minor = midi_key_signature({"key": key_name,
                                            "scale": scale_name})
        if (fifths, minor) == previous_key:
            continue
        previous_key = (fifths, minor)
        tick = max(0, int(step) * step_ticks)
        conductor.append((tick, 1, bytes([0xFF, 0x59, 0x02,
                                            fifths & 0xFF, minor])))
    for marker in spec.get("markers") or []:
        try:
            if isinstance(marker, dict):
                if "step" in marker:
                    step = max(0, int(marker["step"]))
                else:
                    step = song_step_for_bar(spec, marker.get("bar", 1))
                text = str(marker.get("name") or "").strip()
            else:
                step = song_step_for_bar(spec, marker[0])
                text = str(marker[1] or "").strip()
        except (TypeError, ValueError, IndexError):
            continue
        if not text:
            continue
        tick = step * step_ticks
        conductor.append((tick, 2, _midi_text(0x06, text)))
    total_steps = song_total_steps(spec)
    chunks = [_track_chunk(conductor,
                           end_tick=total_steps * step_ticks)]
    for index, track in enumerate(spec.get("tracks", [])[:MAX_TRACKS]):
        instrument_name = track.get("instrument", "")
        label = track_display_name(track, index)
        name_event = (0, 0, _midi_text(0x03, label))
        if is_drum_sound(instrument_name):
            hits = list(track.get("drums") or [])
            for note in track.get("notes") or []:
                try:
                    hits.append((int(note[0]), int(note[1])))
                except (TypeError, ValueError, IndexError):
                    continue
            events = [name_event] + _drum_events(
                hits, step_ticks, max_steps=total_steps)
            chunks.append(_track_chunk(events))
            continue
        channel = index if index < 9 else 9
        program = MIDI_PROGRAMS.get(instrument_name)
        if program is None:
            bank = soundfont_preset(instrument_name)
            program = (bank.program if bank is not None and
                       getattr(bank, "bank", 0) == 0 else 0)
        program = int(_clamp(program, 0, 127))
        events = [name_event, (0, 1, bytes([0xC0 | channel, program]))]
        events += _note_events(track.get("notes") or [], channel,
                               step_ticks, max_steps=total_steps)
        chunks.append(_track_chunk(events))
    legacy = spec.get("drums") or []
    if legacy:
        events = [(0, 0, _midi_text(0x03, "Drums"))]
        events += _drum_events(legacy, step_ticks, max_steps=total_steps)
        chunks.append(_track_chunk(events))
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
    QBuffer, QByteArray, QEvent, QIODevice, QPointF, QRectF, Qt, QUrl,
    pyqtSignal,
)
from PyQt6.QtGui import (  # noqa: E402
    QColor, QFont, QFontMetricsF, QGuiApplication, QImage, QPainter, QPen,
)
from PyQt6.QtWidgets import (  # noqa: E402
    QApplication, QCheckBox, QComboBox, QCompleter, QDialog, QDialogButtonBox,
    QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea,
    QSpinBox, QTabWidget, QVBoxLayout, QWidget,
)
from omp_core.widgets import FlowLayout  # noqa: E402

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


def bar_chords_from_cells(cells, base, rows, bars, spans=None):
    """The chord of each bar from the cells of a track: [dict or None]."""
    by_bar = {}
    for row, step in cells:
        step = int(step)
        if spans:
            bar = None
            for index, span in enumerate(spans):
                if span["start"] <= step < span["start"] + span["steps"]:
                    bar = index
                    break
            if bar is None:
                continue
        else:
            bar = step // STEPS_PER_BAR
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


def check_notes(notes, scale, key=0, chords=None, spans=None):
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
        bar_start = 0
        if spans:
            bar = len(spans)
            for index, span in enumerate(spans):
                if span["start"] <= step < span["start"] + span["steps"]:
                    bar = index
                    bar_start = span["start"]
                    break
        else:
            bar = step // STEPS_PER_BAR
            bar_start = bar * STEPS_PER_BAR
        chord = chords[bar] if chords and 0 <= bar < len(chords) else None
        pc = midi % 12
        strong = (step - bar_start) % 4 == 0
        if key_pcs and pc not in key_pcs:
            allowed = set(chord["pcs"]) if chord else set(key_pcs)
            issues.append({"step": step, "midi": midi, "bar": bar,
                           "reason": "out of key", "allowed": allowed})
        elif chord is not None and strong and pc not in chord["pcs"]:
            issues.append({"step": step, "midi": midi, "bar": bar,
                           "reason": "not in the chord",
                           "allowed": set(chord["pcs"])})
    return issues


def bass_lock_line(chords, bars, base=36, spans=None):
    """Root notes on the strong beats (beats 1 and 3) of each bar."""
    out = []
    base = int(base)
    for bar in range(int(bars)):
        chord = chords[bar] if chords and bar < len(chords) else None
        if chord is None:
            continue
        span = spans[bar] if spans and bar < len(spans) else None
        start = span["start"] if span else bar * STEPS_PER_BAR
        width = span["steps"] if span else STEPS_PER_BAR
        root = base + (int(chord["root"]) - base) % 12
        for step in (0, 4):
            if step < width:
                out.append((start + step, root, 3))
    return out


def walking_bass_line(chords, bars, base=36, scale=None, key=0, spans=None):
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
        span = spans[bar] if spans and bar < len(spans) else None
        start = span["start"] if span else bar * STEPS_PER_BAR
        width = span["steps"] if span else STEPS_PER_BAR
        beats = list(range(0, max(2, width), 2))
        if len(beats) == 4:
            lifts = [low, low + third, low + 7, approach]
        else:
            lifts = []
            for index, offset in enumerate(beats):
                if offset == 0:
                    lifts.append(low)
                elif index == len(beats) - 1 and len(beats) > 2:
                    lifts.append(approach)
                elif index == 1:
                    lifts.append(low + third)
                else:
                    lifts.append(low + 7)
        for step, note in zip(beats, lifts):
            out.append((start + step, max(0, min(127, note)), 2))
    return out


def harmonise_notes(notes, scale, key=0, bars=None, base=60, spans=None):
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
        span = spans[bar] if spans and bar < len(spans) else None
        start = span["start"] if span else bar * STEPS_PER_BAR
        width = span["steps"] if span else STEPS_PER_BAR
        pcs = {midi % 12 for step, midi in notes
               if start <= step < start + width}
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
        length = min(7, width)
        for note in voicing:
            out.append((start, max(0, min(127, note)), length))
    return out


def drum_style_hits(name, bars, spans=None):
    """One drum style as hits (step, piece) for each bar."""
    pattern = DRUM_STYLES.get(name, DRUM_STYLES["Backbeat"])
    out = []
    for bar in range(max(1, int(bars))):
        span = spans[bar] if spans and bar < len(spans) else None
        start = span["start"] if span else bar * STEPS_PER_BAR
        width = span["steps"] if span else STEPS_PER_BAR
        for step, piece in pattern:
            if step < width:
                out.append((start + step, piece))
    return out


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
        self.allowed_by_step = None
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
        allowed = None
        if self.allowed_by_step is not None:
            if 0 <= col < len(self.allowed_by_step):
                allowed = self.allowed_by_step[col]
        else:
            allowed = self.allowed_rows
        if allowed and row not in allowed:
            row = min(allowed, key=lambda r: (abs(r - row), r))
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


class SoundCombo(QComboBox):
    """A sound picker. Roll or open the list, or double-click to search."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self._opened_at = 0.0
        self._opened_pos = None
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)

    def start_search(self):
        """Turn the picker into a search box with the sound list behind it."""
        if not self.isEditable():
            self.setEditable(True)
            edit = self.lineEdit()
            if edit is not None:
                # Keep the typed words clear of the dark theme and large enough.
                edit.setStyleSheet(
                    "QLineEdit { background-color: #27272a; color: #f4f4f5; "
                    "border: none; border-radius: 0px; padding: 0px; "
                    "margin: 0px; selection-background-color: #2563eb; "
                    "selection-color: #ffffff; }")
                edit.setClearButtonEnabled(True)
                edit.setPlaceholderText("Type to search sounds")
                edit.editingFinished.connect(self.finish_search)
        edit = self.lineEdit()
        completer = self.completer()
        if completer is not None:
            completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
            completer.setFilterMode(Qt.MatchFlag.MatchContains)
            completer.setCompletionMode(
                QCompleter.CompletionMode.PopupCompletion)
            completer.setMaxVisibleItems(12)
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        if edit is not None:
            edit.setFocus(Qt.FocusReason.MouseFocusReason)
            edit.selectAll()

    def mousePressEvent(self, event):
        if (event.button() == Qt.MouseButton.LeftButton
                and not self.isEditable()):
            self._opened_at = time.monotonic()
            self._opened_pos = event.globalPosition().toPoint()
        super().mousePressEvent(event)

    def eventFilter(self, watched, event):
        # The first click opens the sound list. Catch the second click of a
        # double-click while that list has the mouse, then start the search.
        if (not self.isEditable() and self._opened_at
                and event.type() in (QEvent.Type.MouseButtonPress,
                                     QEvent.Type.MouseButtonDblClick)
                and event.button() == Qt.MouseButton.LeftButton):
            point = event.globalPosition().toPoint()
            inside = self.rect().contains(self.mapFromGlobal(point))
            near = (self._opened_pos is not None
                    and abs(point.x() - self._opened_pos.x()) <= 8
                    and abs(point.y() - self._opened_pos.y()) <= 8)
            interval = QApplication.doubleClickInterval() / 1000.0
            if (inside and near
                    and time.monotonic() - self._opened_at <= interval):
                self._opened_at = 0.0
                self._opened_pos = None
                self.hidePopup()
                self.start_search()
                event.accept()
                return True
        return super().eventFilter(watched, event)

    def hidePopup(self):
        self._opened_at = 0.0
        self._opened_pos = None
        super().hidePopup()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.start_search()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def _row_for_text(self, text):
        """The exact sound row, or the first one that holds the words typed."""
        wanted = str(text or "").strip().lower()
        if not wanted:
            return -1
        for row in range(self.count()):
            if self.itemText(row).strip().lower() == wanted:
                return row
        for row in range(self.count()):
            if wanted in self.itemText(row).lower():
                return row
        return -1

    def finish_search(self):
        """Pick the sound that matches what was typed, or keep the old one."""
        edit = self.lineEdit()
        if edit is None or not self.isEditable():
            return
        row = self._row_for_text(edit.text())
        if row < 0:
            row = self.currentIndex()
        if row >= 0:
            canonical = self.itemText(row)
            if row != self.currentIndex():
                self.setCurrentIndex(row)
            elif edit.text() != canonical:
                self.blockSignals(True)
                edit.setText(canonical)
                self.blockSignals(False)


class TempoMapDialog(QDialog):
    """Edit tempo changes at any step, with optional ramps."""

    def __init__(self, parent=None, bars=2, tempo_map=None, base_bpm=120,
                 total_steps=None, bar_starts=None):
        super().__init__(parent)
        self.setWindowTitle("Tempo Map")
        self.setMinimumWidth(560)
        self._bars = max(1, int(bars))
        self._steps = max(1, int(total_steps if total_steps is not None
                                 else self._bars * STEPS_PER_BAR))
        if bar_starts:
            starts = sorted({max(0, int(value)) for value in bar_starts
                             if 0 <= int(value) < self._steps})
        else:
            starts = list(range(0, self._steps, STEPS_PER_BAR))
        if not starts or starts[0] != 0:
            starts.insert(0, 0)
        self._bar_starts = starts
        self._base_bpm = int(_clamp(_number(base_bpm, 120), 40, 240))
        self._rows = []
        layout = QVBoxLayout(self)
        intro = QLabel(
            "The tempo at step 0, the start of the song, is set in the "
            "SONG box. Add a change at any later step. Mark Ramp to move "
            "smoothly from the previous tempo to this one.")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.rows_widget = QWidget()
        self.rows_layout = QVBoxLayout(self.rows_widget)
        self.rows_layout.setContentsMargins(0, 0, 0, 0)
        self.rows_layout.setSpacing(4)
        self.rows_layout.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.rows_widget)
        scroll.setMinimumHeight(130)
        layout.addWidget(scroll, 1)
        self.check_snap_bars = QCheckBox("Snap changes to bar starts")
        self.check_snap_bars.setToolTip(
            "Keep every tempo change on the first step of a bar")
        self.check_snap_bars.toggled.connect(self._snap_changed)
        layout.addWidget(self.check_snap_bars)
        self.btn_add = QPushButton("Add Tempo Change")
        self.btn_add.setToolTip("Set a new tempo at a step")
        self.btn_add.clicked.connect(self.add_row)
        self.btn_add.setEnabled(self._steps > 1)
        layout.addWidget(self.btn_add)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        for item in tempo_map or []:
            step = tempo_map_step(item)
            bpm = tempo_map_bpm(item, self._base_bpm)
            if step is None or bpm is None:
                continue
            if 1 <= step < self._steps:
                self.add_row(step, round(bpm), ramp=tempo_map_ramp(item))

    def _bar_number(self, step):
        number = 1
        for index, start in enumerate(self._bar_starts):
            if start <= int(step):
                number = index + 1
            else:
                break
        return number

    def _snap_value(self, step):
        if not self.check_snap_bars.isChecked():
            return step
        candidates = [value for value in self._bar_starts
                      if 1 <= value < self._steps]
        if not candidates:
            return max(1, min(self._steps - 1, int(step)))
        return min(candidates, key=lambda value: (abs(value - int(step)), value))

    def _snap_changed(self, _on=False):
        for row in self._rows:
            spin = row["step"]
            value = self._snap_value(int(spin.value()))
            if value != int(spin.value()):
                spin.blockSignals(True)
                spin.setValue(value)
                spin.blockSignals(False)

    def add_row(self, step=None, bpm=None, bar=None, ramp=False):
        """Add one step and tempo row. A bar value means its first step."""
        if self._steps <= 1:
            return None
        if step is None and bar is not None:
            index = max(1, int(bar)) - 1
            if index < len(self._bar_starts):
                step = self._bar_starts[index]
            else:
                step = index * STEPS_PER_BAR
        if step is None:
            used = {int(row["step"].value()) for row in self._rows}
            if self.check_snap_bars.isChecked():
                choices = [value for value in self._bar_starts
                           if 1 <= value < self._steps]
            else:
                choices = list(range(1, self._steps))
            step = next((value for value in choices
                         if value not in used), choices[0] if choices else 1)
        if self.check_snap_bars.isChecked():
            step = self._snap_value(step)
        if bpm is None:
            bpm = self._base_bpm
        holder = QWidget()
        line = QHBoxLayout(holder)
        line.setContentsMargins(0, 0, 0, 0)
        step_spin = QSpinBox()
        step_spin.setRange(1, max(1, self._steps - 1))
        step_spin.setValue(max(1, min(self._steps - 1, int(step))))
        step_spin.setPrefix("Step ")
        step_spin.setToolTip(
            "Step 0 is the start of the song.")
        bar_hint = QLabel("Bar %d" % self._bar_number(step_spin.value()))
        step_spin.valueChanged.connect(
            lambda value, spin=step_spin, label=bar_hint:
            self._step_edited(spin, label, value))
        bpm_spin = QSpinBox()
        bpm_spin.setRange(40, 240)
        bpm_spin.setValue(int(_clamp(_number(bpm, self._base_bpm), 40, 240)))
        bpm_spin.setSuffix(" BPM")
        ramp_check = QCheckBox("Ramp")
        ramp_check.setChecked(bool(ramp))
        ramp_check.setToolTip(
            "Move smoothly from the previous tempo to this tempo")
        remove = QPushButton("Remove")
        remove.clicked.connect(lambda _checked=False, row=holder:
                               self.remove_row(row))
        line.addWidget(step_spin)
        line.addWidget(bar_hint)
        line.addWidget(bpm_spin)
        line.addWidget(ramp_check)
        line.addStretch(1)
        line.addWidget(remove)
        self.rows_layout.insertWidget(self.rows_layout.count() - 1, holder)
        self._rows.append({"widget": holder, "step": step_spin,
                           "bpm": bpm_spin, "ramp": ramp_check})
        return holder

    def _step_edited(self, spin, label, value):
        value = int(value)
        if self.check_snap_bars.isChecked():
            snapped = self._snap_value(value)
            if snapped != value:
                spin.blockSignals(True)
                spin.setValue(snapped)
                spin.blockSignals(False)
                value = snapped
        label.setText("Bar %d" % self._bar_number(value))

    def remove_row(self, holder):
        for index, row in enumerate(self._rows):
            if row["widget"] is holder:
                self._rows.pop(index)
                holder.setParent(None)
                holder.deleteLater()
                return True
        return False

    def values(self):
        """The tempo changes as [{"step": step, "bpm": bpm}], sorted."""
        changes = {}
        for row in self._rows:
            step = int(row["step"].value())
            if 1 <= step < self._steps:
                changes[step] = (int(row["bpm"].value()),
                                 bool(row["ramp"].isChecked()))
        out = []
        for step in sorted(changes):
            bpm, ramp = changes[step]
            entry = {"step": step, "bpm": float(bpm)}
            if ramp:
                entry["ramp"] = True
            out.append(entry)
        return out


class SongMarkersDialog(QDialog):
    """Edit the song markers: a bar and the name of that part."""

    def __init__(self, parent=None, bars=2, markers=None):
        super().__init__(parent)
        self.setWindowTitle("Song Markers")
        self.setMinimumWidth(520)
        self._bars = max(1, int(bars))
        self._rows = []
        layout = QVBoxLayout(self)
        intro = QLabel(
            "Markers name the parts of the song, like Intro, Verse or Chorus. "
            "They are saved in the project and in the MIDI file.")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.rows_widget = QWidget()
        self.rows_layout = QVBoxLayout(self.rows_widget)
        self.rows_layout.setContentsMargins(0, 0, 0, 0)
        self.rows_layout.setSpacing(4)
        self.rows_layout.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.rows_widget)
        scroll.setMinimumHeight(150)
        layout.addWidget(scroll, 1)
        self.btn_add = QPushButton("Add Marker")
        self.btn_add.setToolTip("Put a marker at a bar")
        self.btn_add.clicked.connect(self.add_row)
        layout.addWidget(self.btn_add)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        for item in markers or []:
            try:
                if isinstance(item, dict):
                    bar = int(item.get("bar", 1))
                    name = str(item.get("name") or item.get("text") or "")
                else:
                    bar = int(item[0])
                    name = str(item[1] or "")
            except (TypeError, ValueError, IndexError):
                continue
            self.add_row(bar, name)

    def add_row(self, bar=None, name=""):
        """Add one marker row."""
        if bar is None:
            bar = 1
        holder = QWidget()
        line = QHBoxLayout(holder)
        line.setContentsMargins(0, 0, 0, 0)
        bar_spin = QSpinBox()
        bar_spin.setRange(1, max(1, self._bars))
        bar_spin.setValue(max(1, min(self._bars, int(bar))))
        bar_spin.setPrefix("Bar ")
        name_edit = QLineEdit(str(name or ""))
        name_edit.setPlaceholderText("Intro, Verse, Chorus...")
        name_edit.setMaximumWidth(280)
        remove = QPushButton("Remove")
        remove.clicked.connect(lambda _checked=False, row=holder:
                               self.remove_row(row))
        line.addWidget(bar_spin)
        line.addWidget(name_edit)
        line.addStretch(1)
        line.addWidget(remove)
        self.rows_layout.insertWidget(self.rows_layout.count() - 1, holder)
        self._rows.append({"widget": holder, "bar": bar_spin, "name": name_edit})
        return holder

    def remove_row(self, holder):
        for index, row in enumerate(self._rows):
            if row["widget"] is holder:
                self._rows.pop(index)
                holder.setParent(None)
                holder.deleteLater()
                return True
        return False

    def values(self):
        """The markers as [{"bar": bar, "name": name}], sorted."""
        markers = []
        for row in self._rows:
            name = str(row["name"].text() or "").strip()
            if not name:
                continue
            bar = int(row["bar"].value())
            if 1 <= bar <= self._bars:
                markers.append({"bar": bar, "name": name})
        markers.sort(key=lambda item: item["bar"])
        return markers


class MeterMapDialog(QDialog):
    """Edit time signature changes on any step."""

    def __init__(self, parent=None, bars=2, meter_map=None, spec=None):
        super().__init__(parent)
        self.setWindowTitle("Meter Map")
        self.setMinimumWidth(480)
        self._bars = max(1, int(bars))
        self._spec = dict(spec or {})
        self._spec["bars"] = self._bars
        self._spec["time"] = (self._spec.get("time")
                              or self._spec.get("time_signature") or "4/4")
        self._spec["meter_map"] = list(
            meter_map if meter_map is not None
            else self._spec.get("meter_map") or [])
        self._rows = []
        self._steps = max(1, song_total_steps(self._spec))
        layout = QVBoxLayout(self)
        intro = QLabel(
            "The time signature at step 0 is set on the Music Score tab. "
            "Add a change at any later step. A bar uses the meter that "
            "starts it.")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.rows_widget = QWidget()
        self.rows_layout = QVBoxLayout(self.rows_widget)
        self.rows_layout.setContentsMargins(0, 0, 0, 0)
        self.rows_layout.setSpacing(4)
        self.rows_layout.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.rows_widget)
        scroll.setMinimumHeight(130)
        layout.addWidget(scroll, 1)
        self.btn_add = QPushButton("Add Meter Change")
        self.btn_add.setToolTip("Change the time signature at a step")
        self.btn_add.clicked.connect(self.add_row)
        self.btn_add.setEnabled(self._steps > 1)
        layout.addWidget(self.btn_add)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        for item in self._spec.get("meter_map") or []:
            step = meter_map_step(item, self._spec)
            text = meter_map_time(item)
            if step is None or text is None:
                continue
            if 1 <= step < self._steps:
                self.add_row(step, text)

    def add_row(self, step=None, time=None, bar=None):
        if self._steps <= 1:
            return None
        if step is None and bar is not None:
            step = song_step_for_bar(self._spec, bar)
        if step is None:
            used = {int(row["step"].value()) for row in self._rows}
            step = next((value for value in range(1, self._steps)
                         if value not in used), 1)
        holder = QWidget()
        line = QHBoxLayout(holder)
        line.setContentsMargins(0, 0, 0, 0)
        step_spin = QSpinBox()
        step_spin.setRange(1, max(1, self._steps - 1))
        step_spin.setValue(max(1, min(self._steps - 1, int(step))))
        step_spin.setPrefix("Step ")
        meter_combo = QComboBox()
        meter_combo.addItems(audio_formats.SCORE_TIME_SIGNATURES)
        if time:
            row = meter_combo.findText(str(time))
            if row >= 0:
                meter_combo.setCurrentIndex(row)
        remove = QPushButton("Remove")
        remove.clicked.connect(lambda _checked=False, row=holder:
                               self.remove_row(row))
        line.addWidget(step_spin)
        line.addWidget(meter_combo)
        line.addStretch(1)
        line.addWidget(remove)
        self.rows_layout.insertWidget(self.rows_layout.count() - 1, holder)
        self._rows.append({"widget": holder, "step": step_spin,
                           "meter": meter_combo})
        return holder

    def remove_row(self, holder):
        for index, row in enumerate(self._rows):
            if row["widget"] is holder:
                self._rows.pop(index)
                holder.setParent(None)
                holder.deleteLater()
                return True
        return False

    def values(self):
        changes = {}
        for row in self._rows:
            step = int(row["step"].value())
            if 1 <= step < self._steps:
                changes[step] = row["meter"].currentText()
        return [{"step": step, "time": changes[step]}
                for step in sorted(changes)]


class KeyMapDialog(QDialog):
    """Edit key changes on any step."""

    def __init__(self, parent=None, bars=2, key_map=None, base_key="C",
                 base_scale="Major", spec=None):
        super().__init__(parent)
        self.setWindowTitle("Key Map")
        self.setMinimumWidth(560)
        self._bars = max(1, int(bars))
        self._spec = dict(spec or {})
        self._spec["bars"] = self._bars
        self._spec["key"] = _valid_key_name(base_key, "C")
        self._spec["scale"] = _valid_scale_name(base_scale, "Major")
        self._spec["key_map"] = list(
            key_map if key_map is not None else self._spec.get("key_map") or [])
        self._rows = []
        self._steps = max(1, song_total_steps(self._spec))
        layout = QVBoxLayout(self)
        intro = QLabel(
            "The key at step 0 is set in the SONG box. Add a change at any "
            "later step. New notes can snap to the key of their bar.")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.rows_widget = QWidget()
        self.rows_layout = QVBoxLayout(self.rows_widget)
        self.rows_layout.setContentsMargins(0, 0, 0, 0)
        self.rows_layout.setSpacing(4)
        self.rows_layout.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.rows_widget)
        scroll.setMinimumHeight(130)
        layout.addWidget(scroll, 1)
        self.btn_add = QPushButton("Add Key Change")
        self.btn_add.setToolTip("Change the key at a step")
        self.btn_add.clicked.connect(self.add_row)
        self.btn_add.setEnabled(self._steps > 1)
        layout.addWidget(self.btn_add)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        for item in self._spec.get("key_map") or []:
            step = key_map_step(item, self._spec)
            if step is None or not 1 <= step < self._steps:
                continue
            if isinstance(item, dict):
                key = item.get("key") or self._spec["key"]
                scale = item.get("scale") or item.get("mode") or self._spec["scale"]
            else:
                key, scale = self._spec["key"], self._spec["scale"]
            self.add_row(step, key, scale)

    def add_row(self, step=None, key=None, scale=None, bar=None):
        if self._steps <= 1:
            return None
        if step is None and bar is not None:
            step = song_step_for_bar(self._spec, bar)
        if step is None:
            used = {int(row["step"].value()) for row in self._rows}
            step = next((value for value in range(1, self._steps)
                         if value not in used), 1)
        holder = QWidget()
        line = QHBoxLayout(holder)
        line.setContentsMargins(0, 0, 0, 0)
        step_spin = QSpinBox()
        step_spin.setRange(1, max(1, self._steps - 1))
        step_spin.setValue(max(1, min(self._steps - 1, int(step))))
        step_spin.setPrefix("Step ")
        step_spin.setToolTip("Step 0 is the start of the song.")
        bar_spin = QSpinBox()
        bar_spin.setRange(1, max(1, self._bars))
        bar_spin.setPrefix("Bar ")
        bar_spin.setToolTip("The bar that holds the chosen step")
        bar_spin.setValue(song_bar_for_step(self._spec, step_spin.value()))
        key_combo = QComboBox()
        key_combo.addItems(KEYS)
        key_combo.setCurrentText(_valid_key_name(key, self._spec["key"]))
        scale_combo = QComboBox()
        scale_combo.addItems(list(SCALES))
        scale_combo.setCurrentText(
            _valid_scale_name(scale, self._spec["scale"]))
        remove = QPushButton("Remove")
        remove.clicked.connect(lambda _checked=False, row=holder:
                               self.remove_row(row))
        line.addWidget(bar_spin)
        line.addWidget(step_spin)
        line.addWidget(key_combo)
        line.addWidget(scale_combo)
        line.addStretch(1)
        line.addWidget(remove)
        row = {"widget": holder, "bar": bar_spin, "step": step_spin,
               "key": key_combo, "scale": scale_combo}
        step_spin.valueChanged.connect(
            lambda value, item=row: self._key_step_edited(item, value))
        bar_spin.valueChanged.connect(
            lambda value, item=row: self._key_bar_edited(item, value))
        self.rows_layout.insertWidget(self.rows_layout.count() - 1, holder)
        self._rows.append(row)
        return holder

    def _key_step_edited(self, row, value):
        bar = song_bar_for_step(self._spec, int(value))
        row["bar"].blockSignals(True)
        row["bar"].setValue(max(1, min(self._bars, int(bar))))
        row["bar"].blockSignals(False)

    def _key_bar_edited(self, row, value):
        step = song_step_for_bar(self._spec, int(value))
        step = max(1, min(max(1, self._steps - 1), int(step)))
        row["step"].blockSignals(True)
        row["step"].setValue(step)
        row["step"].blockSignals(False)

    def remove_row(self, holder):
        for index, row in enumerate(self._rows):
            if row["widget"] is holder:
                self._rows.pop(index)
                holder.setParent(None)
                holder.deleteLater()
                return True
        return False

    def values(self):
        changes = {}
        for row in self._rows:
            step = int(row["step"].value())
            if 1 <= step < self._steps:
                changes[step] = (row["key"].currentText(),
                                 row["scale"].currentText())
        return [{"step": step, "key": changes[step][0],
                 "scale": changes[step][1]} for step in sorted(changes)]


class CopyMapsDialog(QDialog):
    """Pick a step range and where to copy its map changes."""

    def __init__(self, parent=None, total_steps=16):
        super().__init__(parent)
        self.setWindowTitle("Copy Maps")
        self.setMinimumWidth(440)
        self._total = max(1, int(total_steps))
        layout = QVBoxLayout(self)
        intro = QLabel(
            "Copy tempo, meter, key changes and markers from one range of "
            "steps to another. Use this to repeat a section.")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.spin_start = QSpinBox()
        self.spin_start.setRange(0, max(0, self._total - 1))
        self.spin_end = QSpinBox()
        self.spin_end.setRange(1, self._total)
        self.spin_target = QSpinBox()
        self.spin_target.setRange(0, max(0, self._total - 1))
        middle = max(1, self._total // 2)
        self.spin_start.setPrefix("Step ")
        self.spin_end.setPrefix("Step ")
        self.spin_target.setPrefix("Step ")
        self.spin_start.setValue(0)
        self.spin_end.setValue(middle)
        self.spin_target.setValue(middle if middle < self._total else 0)
        for text, widget in (("From:", self.spin_start),
                             ("To (not included):", self.spin_end),
                             ("Copy to:", self.spin_target)):
            line = QHBoxLayout()
            line.addWidget(QLabel(text))
            line.addWidget(widget)
            line.addStretch(1)
            layout.addLayout(line)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self):
        start = int(self.spin_start.value())
        end = max(start + 1, int(self.spin_end.value()))
        return start, end, int(self.spin_target.value())


class SongTimeline(QWidget):
    """A strip over the grid with tempo, meter, key and marker marks."""

    COLORS = {"tempo": QColor("#facc15"), "meter": QColor("#38bdf8"),
              "key": QColor("#c084fc"), "marker": QColor("#4ade80")}

    def __init__(self, dialog):
        super().__init__(dialog)
        self._dialog = dialog
        self._drag = None
        self.setMinimumHeight(28)
        self.setMaximumHeight(30)
        self.setMouseTracking(True)
        self.setToolTip(
            "Click the strip to jump to a step. Drag a mark to move it. "
            "Double-click a mark to edit it, or double-click a clear spot "
            "to add a tempo change.")

    def _total_steps(self):
        return max(1, int(self._dialog._total_steps()))

    def _x_for_step(self, step):
        margin = 6.0
        return margin + (self.width() - 2 * margin) * (
            float(step) / float(max(1, self._total_steps() - 1)))

    def _step_for_x(self, x):
        margin = 6.0
        width = max(1.0, self.width() - 2 * margin)
        ratio = max(0.0, min(1.0, (float(x) - margin) / width))
        return int(round(ratio * max(1, self._total_steps() - 1)))

    def _hit(self, pos):
        best = None
        for item in self._dialog._timeline_events():
            distance = abs(pos.x() - self._x_for_step(item["step"]))
            if distance <= 9 and (best is None or distance < best[0]):
                best = (distance, item)
        return best[1] if best else None

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), QColor("#18181b"))
        painter.setPen(QPen(QColor("#3f3f46"), 1))
        painter.drawRect(self.rect().adjusted(0, 0, -1, -1))
        spans = self._dialog._bar_spans_for_display()
        total = self._total_steps()
        for index, span in enumerate(spans):
            x1 = self._x_for_step(span["start"])
            x2 = self._x_for_step(max(0, span["start"] + span["steps"] - 1))
            if index % 2:
                painter.fillRect(QRectF(x1, 1, max(1.0, x2 - x1), self.height() - 2),
                                 QColor("#1f1f23"))
            painter.setPen(QPen(QColor("#52525b"), 1))
            painter.drawLine(QPointF(x1, 1), QPointF(x1, self.height() - 1))
            painter.setPen(QColor("#a1a1aa"))
            painter.setFont(self.font())
            painter.drawText(QRectF(x1 + 3, 1, max(18.0, x2 - x1 - 4),
                                    12), Qt.AlignmentFlag.AlignLeft,
                             "%d:%s" % (span["bar"], span["time"]))
        # The tempo line: low tempo near the bottom, high tempo near the top.
        spec = self._dialog._song_state()
        tempo = song_tempo_changes(spec)
        if tempo:
            x1 = 6.0
            curve = []
            for step, value in tempo:
                bpm = max(30.0, min(320.0, float(value)))
                y = 24.0 - 16.0 * ((bpm - 30.0) / 290.0)
                curve.append(QPointF(self._x_for_step(min(total - 1, step)),
                                     max(6.0, min(24.0, y))))
            if len(curve) == 1:
                curve.append(QPointF(self.width() - 6.0, curve[0].y()))
            painter.setPen(QPen(QColor("#facc1580"), 1.2))
            for index in range(len(curve) - 1):
                painter.drawLine(curve[index], curve[index + 1])
        for item in self._dialog._timeline_events():
            x = self._x_for_step(item["step"])
            colour = self.COLORS.get(item["kind"], QColor("#e4e4e7"))
            painter.setPen(QPen(colour, 1))
            painter.drawLine(QPointF(x, 4), QPointF(x, self.height() - 3))
            painter.setBrush(colour)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QPointF(x, 5), 2.5, 2.5)
            painter.setPen(colour)
            painter.setFont(self.font())
            painter.drawText(QRectF(x + 3, 13, 70, 14),
                             Qt.AlignmentFlag.AlignLeft, item["label"][:10])

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            hit = self._hit(event.position())
            if hit is not None:
                self._dialog._timeline_drag_started()
                self._drag = dict(hit)
                self._dialog._timeline_jump(hit["step"])
            else:
                self._dialog._timeline_jump(self._step_for_x(event.position().x()))
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag is not None and event.buttons() & Qt.MouseButton.LeftButton:
            step = self._step_for_x(event.position().x())
            new_index = self._dialog._timeline_event_moved(
                self._drag["kind"], self._drag["index"], step)
            if new_index is not None:
                self._drag["index"] = new_index
                self._drag["step"] = step
            self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._drag is not None:
            self._drag = None
            self._dialog._timeline_drag_finished()
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            hit = self._hit(event.position())
            if hit is not None:
                self._dialog._timeline_edit(hit["kind"], hit["index"])
            else:
                self._dialog._timeline_add(
                    self._step_for_x(event.position().x()))
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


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
        self.stem_result = None
        self.tracks = []
        self._active_track = 0
        self._loading = False
        self._surprise_seed = 5
        self._player = None
        self._audio_out = None
        self._output_devices = []
        self._preview_buffer = None
        self._preview_playing = False
        self._preview_spec = None
        # What the player holds now: "preview" for Play, "riff" for a new
        # sound, or "" when it is stopped.
        self._preview_role = ""
        self.tempo_map = []
        self.meter_map = []
        self.key_map = []
        self.markers = []
        self._map_history = []
        self._timeline_step = 0
        self._dragging_snapshot = False
        root = QVBoxLayout(self)
        root.setSpacing(4)
        note = QLabel(
            "Click a grid to put notes in. Drag to draw, Shift to rub out. "
            "The map strip shows tempo, meter, key and markers.")
        note.setToolTip(
            "Length holds a note for more steps, and Chord adds the other "
            "notes of a chord. The mix opens in the audio editor, where you "
            "can cut it, add effects and save it.")
        note.setWordWrap(True)
        note.setStyleSheet("color: #a1a1aa;")
        root.addWidget(note)

        def group(title):
            box = QGroupBox(title)
            outer = QVBoxLayout(box)
            outer.setContentsMargins(8, 4, 8, 4)
            outer.setSpacing(3)
            return box, outer

        def pair(text, widget):
            holder = QWidget()
            line = QHBoxLayout(holder)
            line.setContentsMargins(0, 0, 0, 0)
            line.setSpacing(4)
            line.addWidget(QLabel(text))
            line.addWidget(widget)
            return holder

        # Each group of controls fills its row before it wraps, so the
        # window stays short and the grid below gets more room.
        song_box, song_box_layout = group("SONG")
        song_row = FlowLayout()
        song_box_layout.addLayout(song_row)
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
        self.combo_key = QComboBox()
        self.combo_key.addItems(KEYS)
        self.combo_scale = QComboBox()
        self.combo_scale.addItems(list(SCALES))
        self.combo_scale.setCurrentText("Major")
        self.check_snap = QCheckBox("Snap new notes to the key")
        self.btn_tempo_map = QPushButton("Tempo Map...")
        self.btn_tempo_map.setToolTip(
            "Set a different tempo at any step, for a tempo change")
        self.btn_tempo_map.clicked.connect(self.edit_tempo_map)
        self.btn_markers = QPushButton("Markers...")
        self.btn_markers.setToolTip(
            "Name the parts of the song, like Intro, Verse or Chorus")
        self.btn_markers.clicked.connect(self.edit_markers)
        self.label_song_map = QLabel(
            "Tempo: 0   Meter: 0   Key: 0   Markers: 0")
        self.label_song_map.setStyleSheet("color: #a1a1aa;")
        song_row.addWidget(pair("Tempo (BPM):", self.spin_bpm))
        song_row.addWidget(pair("Bars:", self.spin_bars))
        song_row.addWidget(pair("Swing:", self.spin_swing))
        song_row.addWidget(pair("Human:", self.spin_human))
        song_row.addWidget(pair("Key:", self.combo_key))
        song_row.addWidget(self.combo_scale)
        song_row.addWidget(self.check_snap)
        song_row.addWidget(self.btn_tempo_map)
        song_row.addWidget(self.btn_markers)
        song_row.addWidget(self.label_song_map)
        root.addWidget(song_box)

        mix_box, mix_box_layout = group("MIX && MASTER")
        mix_row = FlowLayout()
        mix_box_layout.addLayout(mix_row)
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
        mix_row.addWidget(pair("Master:", self.spin_master))
        mix_row.addWidget(pair("Reverb:", self.spin_reverb))
        mix_row.addWidget(pair("Delay:", self.spin_delay))
        mix_row.addWidget(pair("Width:", self.spin_width))
        mix_row.addWidget(pair("Glue:", self.spin_glue))
        mix_row.addWidget(pair("Master aim:", self.combo_loud))
        mix_row.addWidget(self.label_meter)
        root.addWidget(mix_box)

        files_box, files_box_layout = group("SAMPLE && FILES")
        files_row = FlowLayout()
        files_box_layout.addLayout(files_row)
        self.combo_preset = QComboBox()
        self.combo_preset.addItems(["(choose a sample)"] + PRESET_NAMES)
        self.combo_preset.currentTextChanged.connect(self._load_preset)
        b_demo = QPushButton("Demo Sample")
        b_demo.clicked.connect(self._load_demo)
        b_surprise = QPushButton("Surprise Me")
        b_surprise.setToolTip("A new sample in the key and the scale")
        b_surprise.clicked.connect(self._surprise)
        b_clear = QPushButton("Clear Track")
        b_clear.clicked.connect(self._clear_track)
        b_clear_all = QPushButton("Clear All")
        b_clear_all.clicked.connect(self._clear_all)
        b_import = QPushButton("Import Notes...")
        b_import.setToolTip("Read a MIDI or MusicXML file into the grid")
        b_import.clicked.connect(self._import_notes)
        b_bank = QPushButton("Load SoundFont / SFZ...")
        b_bank.setToolTip("Use the sounds of an .sf2 or .sfz file on a new track")
        b_bank.clicked.connect(self._load_instrument)
        b_open = QPushButton("Open Sample...")
        b_open.setToolTip("Open a saved Music Studio sample or a MIDI file")
        b_open.clicked.connect(self._open_song)
        b_save = QPushButton("Save Sample...")
        b_save.setToolTip("Save the tracks and notes as a project file")
        b_save.clicked.connect(self._save_song)
        b_stems = QPushButton("Export Stems...")
        b_stems.setToolTip("Write one WAV file for each track")
        b_stems.clicked.connect(self._export_stems)
        files_row.addWidget(pair("Sample:", self.combo_preset))
        for button in (b_demo, b_surprise, b_clear, b_clear_all, b_import,
                       b_bank, b_open, b_save, b_stems):
            files_row.addWidget(button)
        root.addWidget(files_box)

        tools_box, tools_box_layout = group("CHORDS && TOOLS")
        chord_row = FlowLayout()
        tools_box_layout.addLayout(chord_row)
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
        chord_row.addWidget(pair("Chords as:", self.combo_style))
        chord_row.addWidget(pair("Chord loop:", self.combo_loop))
        chord_row.addWidget(btn_loop)
        chord_pick = QWidget()
        chord_pick_line = QHBoxLayout(chord_pick)
        chord_pick_line.setContentsMargins(0, 0, 0, 0)
        chord_pick_line.setSpacing(4)
        chord_pick_line.addWidget(QLabel("Chord:"))
        self.chord_button_row = QHBoxLayout()
        self.chord_button_row.setSpacing(3)
        chord_pick_line.addLayout(self.chord_button_row)
        chord_row.addWidget(chord_pick)
        self.label_chords = QLabel("Chords over the bars: \u2014")
        self.label_chords.setStyleSheet("color: #a1a1aa;")
        self.label_chords.setToolTip("The chord name of each bar")
        tools_box_layout.addWidget(self.label_chords)
        tools_row = FlowLayout()
        tools_box_layout.addLayout(tools_row)
        self.combo_swing_name = QComboBox()
        self.combo_swing_name.addItems([label for label, _value in SWING_FEELS])
        self.combo_swing_name.setToolTip("A named swing feel")
        self.combo_swing_name.currentTextChanged.connect(
            self._swing_name_changed)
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
        tools_row.addWidget(pair("Swing feel:", self.combo_swing_name))
        for widget in (self.btn_bass_lock, self.btn_bass_walk,
                       self.btn_harmonise, self.btn_check):
            tools_row.addWidget(widget)
        tools_row.addWidget(pair("Drum style:", self.combo_drum_style))
        for widget in (btn_drums, self.btn_repeat, self.btn_fill,
                       self.btn_build, self.btn_layers):
            tools_row.addWidget(widget)
        root.addWidget(tools_box)

        timeline_row = QHBoxLayout()
        timeline_row.setSpacing(4)
        self.timeline = SongTimeline(self)
        timeline_row.addWidget(self.timeline, 1)
        self.btn_meter_map = QPushButton("Meter Map...")
        self.btn_meter_map.setToolTip(
            "Change the time signature at any bar or step")
        self.btn_meter_map.clicked.connect(self.edit_meter_map)
        self.btn_key_map = QPushButton("Key Map...")
        self.btn_key_map.setToolTip(
            "Change the key at any bar or step, with key snap by section")
        self.btn_key_map.clicked.connect(self.edit_key_map)
        self.btn_undo_maps = QPushButton("Undo")
        self.btn_undo_maps.setToolTip(
            "Undo the last tempo, meter, key or marker change")
        self.btn_undo_maps.clicked.connect(self.undo_song_maps)
        self.btn_reset_maps = QPushButton("Reset")
        self.btn_reset_maps.setToolTip(
            "Clear the tempo, meter and key changes, and the markers")
        self.btn_reset_maps.clicked.connect(self.reset_song_maps)
        self.btn_copy_maps = QPushButton("Copy...")
        self.btn_copy_maps.setToolTip(
            "Copy map changes from one range of steps to another")
        self.btn_copy_maps.clicked.connect(self._copy_maps_dialog)
        self.check_metronome = QCheckBox("Metronome")
        self.check_metronome.setToolTip(
            "Play a click on each beat during preview, with a stronger "
            "click on beat 1")
        self.check_metronome.toggled.connect(self._metronome_changed)
        self.check_click = self.check_metronome
        for widget in (self.btn_meter_map, self.btn_key_map,
                       self.btn_undo_maps, self.btn_reset_maps,
                       self.btn_copy_maps, self.check_metronome):
            timeline_row.addWidget(widget)
        root.addLayout(timeline_row)

        tabs_row = QHBoxLayout()
        self.tabs = QTabWidget()
        self.tabs.currentChanged.connect(self._tab_changed)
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
            "Play the sample again and again without a gap until you "
            "press Stop")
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
        self.btn_tracks_to_editor = QPushButton("Tracks to Audio Editor")
        self.btn_tracks_to_editor.setToolTip(
            "Open each track as its own track in a new audio editor tab")
        self.btn_tracks_to_editor.clicked.connect(self._tracks_to_editor)
        foot = QHBoxLayout()
        foot.addWidget(self.check_loop)
        foot.addSpacing(10)
        foot.addWidget(QLabel("Listen through:"))
        foot.addWidget(self.combo_output)
        foot.addStretch(1)
        foot.addWidget(buttons)
        foot.addSpacing(8)
        foot.addWidget(self.btn_tracks_to_editor)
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
        # The Music Score tab sits at the right of the track tabs.
        self.score_page = MusicScorePage(self.spec, self._score_names,
                                         self.tabs)
        self.tabs.addTab(self.score_page, "Music Score")
        self.tabs.setTabToolTip(
            self.tabs.count() - 1,
            "The notes on a staff, saved as a picture or a MusicXML file")
        self.spin_bpm.valueChanged.connect(self._score_changed)
        self.combo_key.currentIndexChanged.connect(self._score_changed)
        self.combo_scale.currentIndexChanged.connect(self._score_changed)
        self.score_page.combo_time.currentIndexChanged.connect(
            self._time_changed)
        self._rebuild_chord_buttons()
        self.update_chord_names()
        self._size_for_screen()

    def _score_names(self):
        return [track["name"] for track in self.tracks]

    def _score_changed(self, *_ignored):
        """Draw the score again when Music Score is the shown tab."""
        page = getattr(self, "score_page", None)
        if page is not None and self.tabs.currentWidget() is page:
            page.refresh()

    def _tab_changed(self, index):
        """Remember the last track tab, and draw the score when it shows."""
        if not hasattr(self, "score_page"):
            return
        if 0 <= index < len(self.tracks):
            self._active_track = index
        elif self.tabs.widget(index) is self.score_page:
            self.score_page.refresh()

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
        name_edit = QLineEdit(name)
        name_edit.setMaximumWidth(100)
        name_edit.setToolTip(
            "The track name, saved in the project and as the MIDI track name")
        row1.addWidget(QLabel("Name:"))
        row1.addWidget(name_edit)
        combo = SoundCombo()
        for _family, names in INSTRUMENT_GROUPS:
            combo.addItems(names)
        wanted = str(settings.get("instrument") or "Square lead")
        if combo.findText(wanted) < 0:
            combo.addItem(wanted)
        combo.setCurrentText(wanted)
        combo.setMinimumWidth(170)
        combo.setToolTip(
            "Pick a sound from the list or roll the wheel to change it. "
            "Double-click the box to type and search for a sound. "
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
                        self._total_steps(), drums=drums, base=0)
        grid.note_length = length.value()
        grid.chord_rows = CHORD_CHOICES[chord.currentIndex()][1]
        scroll = QScrollArea()
        scroll.setWidget(grid)
        scroll.setWidgetResizable(False)
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        scroll.viewport().installEventFilter(self)
        page_layout.addWidget(scroll, 1)

        track = {"name": name, "name_edit": name_edit, "page": page,
                 "combo": combo,
                 "octave": octave, "gain": gain, "pan": pan, "tone": tone,
                 "compress": compress, "reverb": reverb, "delay": delay,
                 "length": length, "chord": chord, "grid": grid,
                 "scroll": scroll,
                 "sample": str(settings.get("sample") or "")}
        self.tracks.append(track)
        # A new track tab goes before the Music Score tab, at its index.
        score_at = (self.tabs.indexOf(self.score_page)
                    if hasattr(self, "score_page") else -1)
        if score_at >= 0:
            self.tabs.insertTab(score_at, page, name)
        else:
            self.tabs.addTab(page, name)
        name_edit.textChanged.connect(
            lambda text, i=index: self._set_track_name(i, text))
        name_edit.editingFinished.connect(
            lambda i=index: self._name_finished(i))
        combo.currentTextChanged.connect(
            lambda text, i=index: self._sound_picked(i, text))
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
        grid.changed.connect(self._score_changed)
        self._set_grid_snap(grid)
        if settings.get("cells"):
            grid.set_cells({(int(row), int(step))
                            for row, step in settings["cells"]})
        if not drums:
            self._scroll_octave(index)
        return track

    def _set_track_name(self, index, text):
        """Keep the track name, the tab and the score names in step."""
        if not 0 <= index < len(self.tracks):
            return
        name = str(text or "").strip() or "Track %d" % (index + 1)
        self.tracks[index]["name"] = name
        if hasattr(self, "tabs"):
            self.tabs.setTabText(index, name)
        self._score_changed()

    def _name_finished(self, index):
        if not 0 <= index < len(self.tracks):
            return
        edit = self.tracks[index].get("name_edit")
        if edit is not None and not edit.text().strip():
            edit.blockSignals(True)
            edit.setText(self.tracks[index]["name"])
            edit.blockSignals(False)

    def _base_time(self):
        if hasattr(self, "score_page"):
            return self.score_page.combo_time.currentText() or "4/4"
        return "4/4"

    def _song_state(self):
        """A small spec with the current song maps for shared helpers."""
        return {
            "bpm": int(self.spin_bpm.value()),
            "bars": int(self.spin_bars.value()),
            "time": self._base_time(),
            "meter_map": list(self.meter_map or []),
            "tempo_map": list(self.tempo_map or []),
            "key": self.combo_key.currentText(),
            "scale": self.combo_scale.currentText(),
            "key_map": list(self.key_map or []),
            "markers": list(self.markers or []),
        }

    def _total_steps(self):
        return max(1, song_total_steps(self._song_state()))

    def _bar_spans_for_display(self):
        return song_bar_spans(self._song_state())

    def _copy_map_items(self, items):
        return [dict(item) if isinstance(item, dict) else item
                for item in (items or [])]

    def _map_snapshot(self):
        return {"tempo_map": self._copy_map_items(self.tempo_map),
                "meter_map": self._copy_map_items(self.meter_map),
                "key_map": self._copy_map_items(self.key_map),
                "markers": self._copy_map_items(self.markers)}

    def _push_map_snapshot(self):
        self._map_history.append(self._map_snapshot())
        self._map_history = self._map_history[-50:]

    def _update_song_extras(self):
        """Show how many tempo, meter, key changes and markers exist."""
        if not hasattr(self, "label_song_map"):
            return
        self.label_song_map.setText(
            "Tempo: %d   Meter: %d   Key: %d   Markers: %d" %
            (len(self.tempo_map), len(self.meter_map),
             len(self.key_map), len(self.markers)))
        state = self._song_state()
        tempo_parts = []
        for item in self.tempo_map:
            step = tempo_map_step(item)
            bpm = tempo_map_bpm(item, 120.0)
            if step is None or bpm is None:
                continue
            tempo_parts.append("step %d (bar %d) = %g BPM%s" % (
                step, song_bar_for_step(state, step), bpm,
                " ramp" if tempo_map_ramp(item) else ""))
        meter_parts = []
        for item in self.meter_map:
            step = meter_map_step(item, state)
            text = meter_map_time(item)
            if step is not None and text:
                meter_parts.append("step %d = %s" % (step, text))
        key_parts = []
        for item in self.key_map:
            step = key_map_step(item, state)
            if step is None:
                continue
            key = item.get("key", self.combo_key.currentText()) if isinstance(item, dict) else self.combo_key.currentText()
            scale = item.get("scale", self.combo_scale.currentText()) if isinstance(item, dict) else self.combo_scale.currentText()
            key_parts.append("step %d = %s %s" % (step, key, scale))
        marker_tip = ", ".join(
            "bar %d: %s" % (item["bar"], item["name"])
            for item in self.markers) or "No markers"
        self.label_song_map.setToolTip("\n".join((
            ", ".join(tempo_parts) or "No tempo changes",
            ", ".join(meter_parts) or "No meter changes",
            ", ".join(key_parts) or "No key changes",
            marker_tip)))

    def _set_grid_snap(self, grid):
        """Set the key-snap rows of a grid, step by step from the key map."""
        if not self.check_snap.isChecked() or grid.drums:
            grid.allowed_rows = None
            grid.allowed_by_step = None
            return
        grid.allowed_rows = self._allowed_rows(grid)
        changes = song_key_changes(self._song_state())
        allowed_steps = []
        index = 0
        key_name, scale_name = changes[0][1], changes[0][2]
        for step in range(grid.steps):
            while index < len(changes) and changes[index][0] <= step:
                key_name, scale_name = changes[index][1], changes[index][2]
                index += 1
            scale = SCALES.get(scale_name, ())
            if not scale:
                allowed_steps.append(None)
                continue
            key_pc = KEYS.index(key_name) if key_name in KEYS else 0
            rows = set()
            for row in range(grid.rows):
                midi = grid.base + (grid.rows - 1 - row)
                if (midi - key_pc) % 12 in scale:
                    rows.add(row)
            allowed_steps.append(rows or None)
        grid.allowed_by_step = allowed_steps

    def _update_snap_all(self):
        for track in self.tracks:
            self._set_grid_snap(track["grid"])

    def _maps_changed(self):
        """Keep every song map valid for the bars and refresh the views."""
        state = self._song_state()
        meter_steps = {}
        for item in self.meter_map or []:
            step = meter_map_step(item, state)
            text = meter_map_time(item)
            if step is None or text is None or step <= 0:
                continue
            meter_steps[step] = text
        self.meter_map = [{"step": step, "time": meter_steps[step]}
                          for step in sorted(meter_steps)]
        total_steps = self._total_steps()
        bars = int(self.spin_bars.value())
        tempo_steps = {}
        for item in self.tempo_map or []:
            step = tempo_map_step(item)
            bpm = tempo_map_bpm(item, int(self.spin_bpm.value()))
            if step is None or bpm is None:
                continue
            if not 1 <= step < total_steps:
                continue
            entry = {"step": step,
                     "bpm": float(_clamp(bpm, 40.0, 240.0))}
            if tempo_map_ramp(item):
                entry["ramp"] = True
            tempo_steps[step] = entry
        self.tempo_map = [tempo_steps[step] for step in sorted(tempo_steps)]
        self.meter_map = [item for item in self.meter_map
                          if 1 <= int(item["step"]) < total_steps]
        key_steps = {}
        for item in self.key_map or []:
            step = key_map_step(item, state)
            if step is None or step <= 0 or step >= total_steps:
                continue
            if isinstance(item, dict):
                key_name = _valid_key_name(
                    item.get("key", self.combo_key.currentText()),
                    self.combo_key.currentText())
                scale_name = _valid_scale_name(
                    item.get("scale", item.get("mode",
                                             self.combo_scale.currentText())),
                    self.combo_scale.currentText())
            else:
                key_name = self.combo_key.currentText()
                scale_name = self.combo_scale.currentText()
            key_steps[step] = {"step": step, "key": key_name,
                               "scale": scale_name}
        self.key_map = [key_steps[step] for step in sorted(key_steps)]
        markers = []
        for item in self.markers or []:
            try:
                bar = int(item.get("bar", 1))
                text = str(item.get("name") or "").strip()
            except (AttributeError, TypeError, ValueError):
                continue
            if text and 1 <= bar <= bars:
                markers.append({"bar": bar, "name": text})
        markers.sort(key=lambda entry: entry["bar"])
        self.markers = markers
        resized = False
        for track in self.tracks:
            grid = track["grid"]
            if grid.steps != total_steps:
                grid.resize_steps(total_steps)
                resized = True
            self._fit_grid(track)
            self._set_grid_snap(grid)
        if hasattr(self, "label_chords"):
            self.update_chord_names()
        self._update_song_extras()
        self._score_changed()
        if hasattr(self, "timeline"):
            self.timeline.update()
        if resized and hasattr(self, "preview_button"):
            self._stop_preview()

    def edit_tempo_map(self):
        """Open the tempo map editor for any step after step 0."""
        spans = self._bar_spans_for_display()
        dialog = TempoMapDialog(
            self, int(self.spin_bars.value()), self.tempo_map,
            int(self.spin_bpm.value()), total_steps=self._total_steps(),
            bar_starts=[span["start"] for span in spans])
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._push_map_snapshot()
            self.tempo_map = dialog.values()
            self._maps_changed()
        return self.tempo_map

    def edit_meter_map(self):
        """Open the meter map editor for any bar or step."""
        dialog = MeterMapDialog(self, int(self.spin_bars.value()),
                                self.meter_map, spec=self._song_state())
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._push_map_snapshot()
            self.meter_map = dialog.values()
            self._maps_changed()
        return self.meter_map

    def edit_key_map(self):
        """Open the key change editor for any bar or step."""
        dialog = KeyMapDialog(
            self, int(self.spin_bars.value()), self.key_map,
            self.combo_key.currentText(), self.combo_scale.currentText(),
            spec=self._song_state())
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._push_map_snapshot()
            self.key_map = dialog.values()
            self._maps_changed()
        return self.key_map

    def edit_markers(self):
        """Open the song markers editor."""
        dialog = SongMarkersDialog(self, int(self.spin_bars.value()),
                                   self.markers)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._push_map_snapshot()
            self.markers = dialog.values()
            self._maps_changed()
        return self.markers

    def undo_song_maps(self):
        """Go back to the map state before the last change."""
        if not self._map_history:
            return False
        snapshot = self._map_history.pop()
        self.tempo_map = self._copy_map_items(snapshot.get("tempo_map"))
        self.meter_map = self._copy_map_items(snapshot.get("meter_map"))
        self.key_map = self._copy_map_items(snapshot.get("key_map"))
        self.markers = self._copy_map_items(snapshot.get("markers"))
        self._maps_changed()
        return True

    def reset_song_maps(self):
        """Clear the tempo, meter, key changes and the markers."""
        if (self.tempo_map or self.meter_map or self.key_map
                or self.markers):
            self._push_map_snapshot()
        self.tempo_map = []
        self.meter_map = []
        self.key_map = []
        self.markers = []
        self._maps_changed()
        return True

    def copy_song_maps(self, start_step=0, end_step=None, target_step=None):
        """Copy map changes from a step range to another step."""
        total = self._total_steps()
        start = max(0, min(total - 1, int(start_step or 0)))
        end = total if end_step is None else max(
            start + 1, min(total, int(end_step)))
        target = end if target_step is None else max(
            0, min(total - 1, int(target_step)))
        self._push_map_snapshot()
        state = self._song_state()
        copied = 0
        # Tempo changes, plus the base tempo when the range starts at 0.
        tempo_by = {}
        for item in self.tempo_map or []:
            step = tempo_map_step(item)
            if step is not None:
                tempo_by[step] = item
        new_tempo = dict(tempo_by)
        if start == 0 and target > 0 and end > 0:
            new_tempo[target] = {"step": target,
                                 "bpm": float(self.spin_bpm.value())}
            copied += 1
        for step, item in tempo_by.items():
            if start <= step < end:
                pos = target + (step - start)
                if 0 < pos < total:
                    entry = dict(item) if isinstance(item, dict) else {}
                    if "bpm" not in entry:
                        entry["bpm"] = tempo_map_bpm(
                            item, int(self.spin_bpm.value())) or 120.0
                    entry["step"] = pos
                    new_tempo[pos] = entry
                    copied += 1
        self.tempo_map = [new_tempo[step] for step in sorted(new_tempo)]
        # Meter changes and the base meter.
        meter_by = {}
        for item in self.meter_map or []:
            step = meter_map_step(item, state)
            text = meter_map_time(item)
            if step is not None and text:
                meter_by[step] = text
        new_meter = dict(meter_by)
        if start == 0 and target > 0 and end > 0:
            new_meter[target] = self._base_time()
            copied += 1
        for step, text in meter_by.items():
            if start <= step < end:
                pos = target + (step - start)
                if 0 < pos < total:
                    new_meter[pos] = text
                    copied += 1
        self.meter_map = [{"step": step, "time": new_meter[step]}
                          for step in sorted(new_meter)]
        # Key changes and the base key.
        key_by = {}
        for item in self.key_map or []:
            step = key_map_step(item, state)
            if step is not None and isinstance(item, dict):
                key_by[step] = (_valid_key_name(
                    item.get("key", self.combo_key.currentText()),
                    self.combo_key.currentText()),
                    _valid_scale_name(
                        item.get("scale", item.get("mode",
                                                  self.combo_scale.currentText())),
                        self.combo_scale.currentText()))
        new_key = dict(key_by)
        if start == 0 and target > 0 and end > 0:
            new_key[target] = (self.combo_key.currentText(),
                               self.combo_scale.currentText())
            copied += 1
        for step, pair in key_by.items():
            if start <= step < end:
                pos = target + (step - start)
                if 0 < pos < total:
                    new_key[pos] = pair
                    copied += 1
        self.key_map = [{"step": step, "key": new_key[step][0],
                         "scale": new_key[step][1]}
                        for step in sorted(new_key)]
        # Markers by their bar, found from the source step.
        new_markers = list(self.markers or [])
        for item in self.markers or []:
            try:
                bar = int(item.get("bar", 1))
                name = str(item.get("name") or "").strip()
            except (AttributeError, TypeError, ValueError):
                continue
            source_step = song_step_for_bar(state, bar)
            if not name or not start <= source_step < end:
                continue
            pos = target + (source_step - start)
            if 0 <= pos < total:
                target_bar = song_bar_for_step(state, pos)
                if not any(int(m.get("bar", 0)) == target_bar
                           and m.get("name") == name for m in new_markers):
                    new_markers.append({"bar": target_bar, "name": name})
                    copied += 1
        self.markers = sorted(new_markers,
                              key=lambda entry: int(entry.get("bar", 1)))
        self._maps_changed()
        return copied

    def _copy_maps_dialog(self):
        dialog = CopyMapsDialog(self, self._total_steps())
        if dialog.exec() == QDialog.DialogCode.Accepted:
            start, end, target = dialog.values()
            self.copy_song_maps(start, end, target)

    def _timeline_events(self):
        state = self._song_state()
        events = []
        for index, item in enumerate(self.tempo_map or []):
            step = tempo_map_step(item)
            bpm = tempo_map_bpm(item, 120.0)
            if step is None or bpm is None:
                continue
            label = "%d BPM" % int(round(bpm))
            if tempo_map_ramp(item):
                label += " ramp"
            events.append({"kind": "tempo", "index": index,
                           "step": step, "label": label})
        for index, item in enumerate(self.meter_map or []):
            step = meter_map_step(item, state)
            text = meter_map_time(item)
            if step is not None and text:
                events.append({"kind": "meter", "index": index,
                               "step": step, "label": text})
        for index, item in enumerate(self.key_map or []):
            step = key_map_step(item, state)
            if step is None:
                continue
            key = item.get("key", self.combo_key.currentText()) if isinstance(item, dict) else self.combo_key.currentText()
            scale = item.get("scale", self.combo_scale.currentText()) if isinstance(item, dict) else self.combo_scale.currentText()
            events.append({"kind": "key", "index": index,
                           "step": step, "label": "%s %s" % (key, scale)})
        for index, item in enumerate(self.markers or []):
            try:
                step = song_step_for_bar(state, item.get("bar", 1))
                name = str(item.get("name") or "")
            except (AttributeError, TypeError, ValueError):
                continue
            events.append({"kind": "marker", "index": index,
                           "step": step, "label": name})
        events.sort(key=lambda entry: (entry["step"], entry["kind"]))
        return events

    def _timeline_jump(self, step):
        step = max(0, min(max(0, self._total_steps() - 1), int(step)))
        self._timeline_step = step
        for track in self.tracks:
            scroll = track["scroll"]
            x = 50.0 + step * 22.0
            scroll.horizontalScrollBar().setValue(
                max(0, int(x - scroll.viewport().width() / 2.0)))
        if hasattr(self, "timeline"):
            self.timeline.update()
        return step

    def _timeline_drag_started(self):
        if not self._dragging_snapshot:
            self._push_map_snapshot()
            self._dragging_snapshot = True

    def _timeline_drag_finished(self):
        self._dragging_snapshot = False

    def _timeline_edit(self, kind, index):
        if kind == "tempo":
            return self.edit_tempo_map()
        if kind == "meter":
            return self.edit_meter_map()
        if kind == "key":
            return self.edit_key_map()
        if kind == "marker":
            return self.edit_markers()
        return None

    def _timeline_add(self, step):
        total = self._total_steps()
        step = max(1, min(max(1, total - 1), int(step)))
        self._push_map_snapshot()
        entry = {"step": step, "bpm": float(int(self.spin_bpm.value()))}
        items = [item for item in (self.tempo_map or [])
                 if tempo_map_step(item) != step]
        items.append(entry)
        self.tempo_map = sorted(
            items, key=lambda item: tempo_map_step(item) or 0)
        self._maps_changed()
        return entry

    def _timeline_event_moved(self, kind, index, step):
        total = self._total_steps()
        step = max(0, min(max(0, total - 1), int(step)))
        attr = {"tempo": "tempo_map", "meter": "meter_map",
                "key": "key_map", "marker": "markers"}.get(kind)
        if attr is None:
            return None
        items = self._copy_map_items(getattr(self, attr))
        if not 0 <= index < len(items):
            return None
        if not self._dragging_snapshot:
            self._push_map_snapshot()
        state = self._song_state()
        if kind == "marker":
            item = dict(items[index])
            item["bar"] = song_bar_for_step(state, step)
            items[index] = item
            items.sort(key=lambda entry: int(entry.get("bar", 1)))
        else:
            step = max(1, step)
            item = items[index]
            if kind == "tempo":
                entry = {"step": step,
                         "bpm": float(_clamp(tempo_map_bpm(
                             item, int(self.spin_bpm.value())) or 120.0,
                             40.0, 240.0))}
                if tempo_map_ramp(item):
                    entry["ramp"] = True
            elif kind == "meter":
                entry = {"step": step,
                         "time": meter_map_time(item) or self._base_time()}
            else:
                if isinstance(item, dict):
                    key = item.get("key", self.combo_key.currentText())
                    scale = item.get("scale", self.combo_scale.currentText())
                else:
                    key = self.combo_key.currentText()
                    scale = self.combo_scale.currentText()
                entry = {"step": step, "key": key, "scale": scale}
            items[index] = entry
            if kind == "tempo":
                items.sort(key=lambda entry: tempo_map_step(entry) or 0)
            elif kind == "meter":
                items.sort(key=lambda entry: meter_map_step(entry, state) or 0)
            else:
                items.sort(key=lambda entry: key_map_step(entry, state) or 0)
            item = entry
        setattr(self, attr, items)
        self._maps_changed()
        try:
            return items.index(item)
        except ValueError:
            return None

    def _time_changed(self, _index=None):
        if self._loading:
            return
        new_total = self._total_steps()
        for track in self.tracks:
            grid = track["grid"]
            extra = {(row, step) for row, step in grid.cells
                     if step >= new_total}
            if extra:
                track["overflow_cells"] = extra
            else:
                track.pop("overflow_cells", None)
        self._maps_changed()

    def _bars_changed(self, value):
        self._maps_changed()

    def _clear_track(self):
        index = self._active_track
        if 0 <= index < len(self.tracks):
            self.tracks[index]["grid"].set_cells(set())

    def _clear_all(self):
        for track in self.tracks:
            track["grid"].set_cells(set())

    def _sound_picked(self, index, text):
        """Use a sound name only when the box holds a real sound."""
        if not 0 <= index < len(self.tracks):
            return
        combo = self.tracks[index]["combo"]
        row = next((row for row in range(combo.count())
                    if combo.itemText(row).strip().lower()
                    == str(text or "").strip().lower()), -1)
        if row < 0:
            return
        canonical = combo.itemText(row)
        if combo.currentText() != canonical or combo.currentIndex() != row:
            combo.blockSignals(True)
            combo.setCurrentIndex(row)
            if combo.lineEdit() is not None:
                combo.lineEdit().setText(canonical)
            combo.blockSignals(False)
        self._set_instrument(index, canonical)
        self._audition(index)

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
        new_grid.changed.connect(self._stop_preview)
        new_grid.changed.connect(self.update_chord_names)
        new_grid.changed.connect(self._score_changed)
        old = track["scroll"].takeWidget()
        if old is not None:
            old.deleteLater()
        track["scroll"].setWidget(new_grid)
        track["grid"] = new_grid
        self._set_grid_snap(new_grid)
        self._fit_grid(track)

    def _set_octave(self, index, value):
        if not 0 <= index < len(self.tracks):
            return
        grid = self.tracks[index]["grid"]
        self._set_grid_snap(grid)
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
        self._update_snap_all()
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
        return bar_chords_from_cells(grid.cells, grid.base, grid.rows, bars,
                                     spans=self._bar_spans_for_display())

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
        spans = self._bar_spans_for_display()
        bar_chords = bar_chords_from_cells(grid.cells, grid.base, grid.rows,
                                          bars, spans=spans)
        free = next((bar for bar, chord in enumerate(bar_chords)
                     if chord is None), 0)
        pc = (self._key_pc() + int(root)) % 12
        span = spans[free] if free < len(spans) else None
        start = span["start"] if span else free * STEPS_PER_BAR
        width = span["steps"] if span else STEPS_PER_BAR
        cells = {(row, step) for row, step in grid.cells
                 if not start <= step < start + width}
        for interval in intervals:
            midi = 48 + pc + interval
            row = grid.rows - 1 - (midi - grid.base)
            if 0 <= row < grid.rows:
                for add in range(min(6, width)):
                    step = start + add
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
        spans = self._bar_spans_for_display()
        notes = []
        for bar, (pc, intervals, _label) in enumerate(chords):
            span = spans[bar] if bar < len(spans) else None
            start = span["start"] if span else bar * STEPS_PER_BAR
            length = min(7, span["steps"] if span else STEPS_PER_BAR)
            low = 48 + pc
            for interval in intervals:
                notes.append((start, low + interval, length))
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
        notes = bass_lock_line(chords, int(self.spin_bars.value()),
                               spans=self._bar_spans_for_display())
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
                                  key=self._key_pc(),
                                  spans=self._bar_spans_for_display())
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
            issues = check_notes(notes, scale, key, chords,
                                 spans=self._bar_spans_for_display())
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
        index = self._active_track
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
                                 int(self.spin_bars.value()), base=60,
                                 spans=self._bar_spans_for_display())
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
        hits = drum_style_hits(style, int(self.spin_bars.value()),
                               spans=self._bar_spans_for_display())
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
        shift = sum(span["steps"] for span in self._bar_spans_for_display())
        self.spin_bars.setValue(bars * 2)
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
        spans = self._bar_spans_for_display()
        span = spans[-1] if spans else None
        last = span["start"] if span else 0
        width = span["steps"] if span else STEPS_PER_BAR
        tail = max(0, width - 4)
        cells = set(grid.cells)
        added = []
        for offset, piece in ((tail, 1), (tail + 1, 5), (tail + 2, 5),
                              (tail + 3, 1)):
            row = grid.rows - 1 - piece
            step = last + offset
            if 0 <= row < grid.rows and 0 <= offset < width and step < grid.steps:
                cells.add((row, step))
                added.append((step, piece))
        grid.set_cells(cells)
        return added

    def build_drop(self):
        """Take the drums out of the middle bars so the last bar drops in."""
        track = self._track_with_role("drums")
        bars = int(self.spin_bars.value())
        if track is None or bars < 3:
            return 0
        grid = track["grid"]
        spans = self._bar_spans_for_display()
        middle_start = spans[1]["start"] if len(spans) > 1 else 0
        middle_end = (spans[bars - 2]["start"]
                      + spans[bars - 2]["steps"]
                      if len(spans) >= bars - 1 else grid.steps)
        cells = {(row, step) for row, step in grid.cells
                 if not middle_start <= step < middle_end}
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
        for track in self.tracks:
            track.pop("overflow_cells", None)
        tracks = spec.get("tracks") or []
        while len(self.tracks) < len(tracks) and len(self.tracks) < MAX_TRACKS:
            self._add_track({})
        try:
            base_bpm = float(spec.get("bpm", 112) or 112)
        except (TypeError, ValueError):
            base_bpm = 112.0
        tempo_changes = {}
        for item in spec.get("tempo_map") or []:
            step = tempo_map_step(item)
            value = tempo_map_bpm(item, base_bpm)
            if step is None or value is None:
                continue
            value = _clamp(value, 40.0, 240.0)
            if step <= 0:
                base_bpm = value
            else:
                entry = {"step": step, "bpm": float(value)}
                if tempo_map_ramp(item):
                    entry["ramp"] = True
                tempo_changes[step] = entry
        self.spin_bpm.setValue(int(round(_clamp(base_bpm, 40.0, 240.0))))
        base_key = (spec.get("key") if spec.get("key") in KEYS
                    else self.combo_key.currentText())
        base_scale = (spec.get("scale") if spec.get("scale") in SCALES
                      else self.combo_scale.currentText())
        self.combo_key.setCurrentText(str(base_key))
        self.combo_scale.setCurrentText(str(base_scale))
        raw_time = (spec.get("time") or spec.get("time_signature")
                    or spec.get("meter") or "4/4")
        if isinstance(raw_time, (tuple, list)) and len(raw_time) >= 2:
            raw_time = "%d/%d" % (int(raw_time[0]), int(raw_time[1]))
        base_time = audio_formats.meter_info(raw_time)["time"]
        meter_changes = {}
        for item in spec.get("meter_map") or []:
            raw = meter_map_time(item)
            step = meter_map_step(item, spec)
            if raw is None or step is None:
                continue
            if step <= 0:
                base_time = raw
            else:
                meter_changes[step] = raw
        if hasattr(self, "score_page"):
            row = self.score_page.combo_time.findText(base_time)
            if row >= 0:
                self.score_page.combo_time.setCurrentIndex(row)
        self.meter_map = [{"step": step, "time": meter_changes[step]}
                          for step in sorted(meter_changes)]
        key_changes = {}
        key_spec = {"bars": int(spec.get("bars", 2)) or 2,
                    "time": base_time, "meter_map": self.meter_map}
        for item in spec.get("key_map") or []:
            step = key_map_step(item, key_spec)
            if step is None:
                continue
            if isinstance(item, dict):
                key_name = _valid_key_name(item.get("key", base_key),
                                           base_key)
                scale_name = _valid_scale_name(
                    item.get("scale", item.get("mode", base_scale)),
                    base_scale)
            else:
                key_name, scale_name = base_key, base_scale
            if step <= 0:
                base_key, base_scale = key_name, scale_name
            else:
                key_changes[step] = {"step": step, "key": key_name,
                                     "scale": scale_name}
        self.combo_key.setCurrentText(str(base_key))
        self.combo_scale.setCurrentText(str(base_scale))
        self.key_map = [key_changes[step] for step in sorted(key_changes)]
        self.tempo_map = [tempo_changes[step]
                          for step in sorted(tempo_changes)]
        markers = []
        for item in spec.get("markers") or []:
            try:
                if isinstance(item, dict):
                    bar = int(item.get("bar", 1))
                    text = str(item.get("name") or item.get("text") or "")
                else:
                    bar = int(item[0])
                    text = str(item[1] or "")
            except (TypeError, ValueError, IndexError):
                continue
            text = text.strip()
            if text and bar >= 1:
                markers.append({"bar": bar, "name": text})
        markers.sort(key=lambda entry: entry["bar"])
        self.markers = markers
        self.spin_bars.setValue(int(spec.get("bars", 2)))
        self._maps_changed()
        bars_now = int(self.spin_bars.value())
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
            default_name = (TRACK_NAMES[index] if index < len(TRACK_NAMES)
                            else "Track %d" % (index + 1))
            track_name = str(entry.get("name") or default_name).strip()
            track_name = track_name or default_name
            self._set_track_name(index, track_name)
            name_edit = track.get("name_edit")
            if name_edit is not None:
                name_edit.blockSignals(True)
                name_edit.setText(track_name)
                name_edit.blockSignals(False)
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
        """Open a saved song file or a MIDI file."""
        from PyQt6.QtWidgets import QFileDialog, QMessageBox
        path, _ = QFileDialog.getOpenFileName(
            self, "Open a sample or MIDI", "",
            "Music Studio sample (*.omms);;MIDI (*.mid *.midi);;All Files (*)")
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

    def _tracks_to_editor(self):
        """Open each track as its own track in a new audio editor tab."""
        from PyQt6.QtWidgets import QMessageBox
        spec = self.spec()
        indexed = [(index, track) for index, track in
                   enumerate(spec.get("tracks") or [])
                   if track.get("notes") or track.get("drums")]
        if not indexed:
            QMessageBox.information(
                self, "Tracks to Audio Editor",
                "Put some notes or drum hits in a track first.")
            return False
        labels = []
        for index, _track in indexed:
            name = str(self.tracks[index].get("name") or "").strip()
            instrument = self.tracks[index]["combo"].currentText().strip()
            if name and instrument and name != instrument:
                labels.append("%s (%s)" % (name, instrument))
            else:
                labels.append(instrument or name or "Track")
        single = dict(spec)
        single["tracks"] = [track for _index, track in indexed]
        try:
            stems = render_track_audio(single, 44100, labels)
        except Exception as exc:
            QMessageBox.critical(
                self, "Tracks to Audio Editor",
                "The tracks were not made:\n%s" % exc)
            return False
        self.stem_result = stems
        self._stop_preview()
        self.accept()
        return True

    # --- result ---------------------------------------------------------
    def spec(self):
        tracks = []
        kit = DRUM_KITS[0]
        for index, track in enumerate(self.tracks):
            grid = track["grid"]
            name = track["combo"].currentText()
            octave = int(track["octave"].value())
            track_name = str(track.get("name") or "").strip()
            if not track_name:
                track_name = "Track %d" % (index + 1)
            entry = {"name": track_name,
                     "instrument": name, "octave": octave,
                     "gain": track["gain"].value() / 100.0,
                     "pan": track["pan"].value() / 100.0,
                     "tone": track["tone"].value() / 100.0,
                     "compress": track["compress"].value() / 100.0,
                     "reverb": track["reverb"].value() / 100.0,
                     "delay": track["delay"].value() / 100.0,
                     "sample": track.get("sample", ""),
                     "notes": [], "drums": []}
            all_cells = set(grid.cells) | set(
                track.get("overflow_cells") or ())
            if is_drum_sound(name):
                kit = name
                entry["drums"] = [
                    (step, len(DRUM_NAMES) - 1 - row, 1)
                    for row, step in sorted(all_cells,
                                            key=lambda cell: (cell[1], cell[0]))
                    if 0 <= row < len(DRUM_NAMES)]
            else:
                entry["notes"] = cells_to_notes(all_cells, grid.base,
                                                grid.rows)
            tracks.append(entry)
        time_text = "4/4"
        if hasattr(self, "score_page"):
            time_text = self.score_page.combo_time.currentText() or "4/4"
        state = self._song_state()
        bars_value = int(self.spin_bars.value())
        total_steps = self._total_steps()
        tempo_steps = {}
        for item in self.tempo_map or []:
            step = tempo_map_step(item)
            bpm = tempo_map_bpm(item, int(self.spin_bpm.value()))
            if (step is None or bpm is None
                    or not 1 <= step < total_steps):
                continue
            entry = {"step": step, "bpm": float(bpm)}
            if tempo_map_ramp(item):
                entry["ramp"] = True
            tempo_steps[step] = entry
        tempo_out = [tempo_steps[step] for step in sorted(tempo_steps)]
        meter_steps = {}
        for item in self.meter_map or []:
            step = meter_map_step(item, state)
            text = meter_map_time(item)
            if step is not None and text and 1 <= step < total_steps:
                meter_steps[step] = text
        meter_out = [{"step": step, "time": meter_steps[step]}
                     for step in sorted(meter_steps)]
        key_steps = {}
        for item in self.key_map or []:
            step = key_map_step(item, state)
            if step is None or not 1 <= step < total_steps:
                continue
            if isinstance(item, dict):
                key_name = _valid_key_name(
                    item.get("key", self.combo_key.currentText()),
                    self.combo_key.currentText())
                scale_name = _valid_scale_name(
                    item.get("scale", item.get("mode",
                                             self.combo_scale.currentText())),
                    self.combo_scale.currentText())
            else:
                key_name = self.combo_key.currentText()
                scale_name = self.combo_scale.currentText()
            key_steps[step] = {"step": step, "key": key_name,
                               "scale": scale_name}
        key_out = [key_steps[step] for step in sorted(key_steps)]
        return {"bpm": int(self.spin_bpm.value()),
                "bars": int(self.spin_bars.value()),
                "time": time_text,
                "swing": self.spin_swing.value() / 100.0,
                "humanize": self.spin_human.value() / 100.0,
                "master": self.spin_master.value() / 100.0,
                "reverb": self.spin_reverb.value() / 100.0,
                "delay": self.spin_delay.value() / 100.0,
                "width": self.spin_width.value() / 100.0,
                "glue": self.spin_glue.value() / 100.0,
                "loudness": LOUDNESS_TARGETS[self.combo_loud.currentText()],
                "kit": kit, "tracks": tracks, "drums": [],
                "tempo_map": tempo_out,
                "meter_map": meter_out,
                "key_map": key_out,
                "markers": [
                    {"bar": int(item["bar"]),
                     "name": str(item["name"]).strip()}
                    for item in sorted(self.markers,
                                       key=lambda entry: entry["bar"])
                    if 1 <= int(item["bar"]) <= bars_value
                    and str(item["name"]).strip()],
                "key": self.combo_key.currentText(),
                "scale": self.combo_scale.currentText()}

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
        spec = self.spec()
        self._preview_spec = spec
        try:
            data, rate = self._render_preview_sound(spec)
        except Exception as exc:
            from PyQt6.QtWidgets import QMessageBox
            QMessageBox.critical(self, "Music Studio",
                                 "The sample was not made:\n%s" % exc)
            return
        player = self._ensure_player()
        if player is None:
            return
        self._set_player_loops()
        self._set_preview_source(data, rate)
        player.play()
        self._show_meter(data, rate)
        self._preview_playing = True
        self.preview_button.setText("Stop")

    def _render_preview_sound(self, spec):
        """The sound to preview: one exact loop when Loop is on."""
        loop = self.check_loop.isChecked()
        if loop:
            data, rate = render_loop_song(spec, 44100)
        else:
            data, rate = render_song(spec, 44100)
        if (hasattr(self, "check_metronome")
                and self.check_metronome.isChecked()):
            data = add_metronome_clicks(spec, data, rate, loop=loop)
        return data, rate

    def _metronome_changed(self, _on=False):
        """Refresh a preview that is playing when the click is turned on or off."""
        if (self._player is None or not self._preview_playing
                or self._preview_role != "preview"
                or self._preview_spec is None):
            return
        try:
            data, rate = self._render_preview_sound(self._preview_spec)
            self._set_preview_source(data, rate)
            self._player.play()
        except Exception:
            pass

    def _set_preview_source(self, data, rate):
        """Give the preview player a new in-memory sound to play."""
        payload = wav_bytes(data, rate)
        buffer = QBuffer(self)
        buffer.setData(QByteArray(payload))
        buffer.open(QIODevice.OpenModeFlag.ReadOnly)
        self._preview_buffer = buffer
        self._preview_role = "preview"
        self._player.setSourceDevice(buffer, QUrl())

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
        if self._preview_role != "preview" or self._preview_spec is None:
            return
        try:
            data, rate = self._render_preview_sound(self._preview_spec)
            self._set_preview_source(data, rate)
            self._player.play()
        except Exception:
            pass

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


# ---------------------------------------------------------------------------
# Music Score: the notes of the Music Studio on a staff
# ---------------------------------------------------------------------------
SCORE_TITLE = "Music Studio score"
SCORE_MARGIN = 26.0
SCORE_LEFT = 150.0
SCORE_LINE_GAP = 8.0
SCORE_BARS_PER_ROW = 4
SCORE_CLEFS = (("auto", "Auto"), ("treble", "Treble"), ("bass", "Bass"))
SCORE_ROWS = [("Auto", 0), ("2 bars", 2), ("3 bars", 3), ("4 bars", 4),
              ("5 bars", 5), ("6 bars", 6), ("8 bars", 8)]
_SCORE_LETTER = (0, 0, 1, 1, 2, 3, 3, 4, 4, 5, 5, 6)
_SCORE_SHARP = (False, True, False, True, False, False, True, False, True,
                False, True, False)
_SCORE_PAPER = QColor("#fbfaf5")
_SCORE_INK = QColor("#18181b")
_SCORE_SOFT = QColor("#6b6b74")
_SCORE_GRID = QColor("#c9c7bd")
_SCORE_CLEF_GLYPHS = {"treble": "\U0001D11E", "bass": "\U0001D122"}
_SCORE_CLEF_LABELS = {"treble": "Treble clef", "bass": "Bass clef",
                      "percussion": "Percussion"}
# Where a sharp or a flat sits on the staff, in half-steps above the
# bottom line. The order is the order they are written after the clef.
_SCORE_SHARP_STEPS = {"treble": (8, 5, 9, 6, 3, 7, 4),
                      "bass": (6, 3, 7, 4, 1, 5, 2)}
_SCORE_FLAT_STEPS = {"treble": (4, 7, 3, 6, 2, 5, 1),
                     "bass": (2, 5, 1, 4, 0, 3, -1)}
_SCORE_SHARP_PCS = (5, 0, 7, 2, 9, 4, 11)
_SCORE_LETTER_NAMES = "CDEFGAB"


def _score_diatonic(midi):
    """The staff step of a MIDI note: C4 is 28, E4 is 30."""
    midi = max(0, min(127, int(midi)))
    return (midi // 12 - 1) * 7 + _SCORE_LETTER[midi % 12]


def _score_clef(notes):
    """A bass clef for low notes, a treble clef for the rest."""
    average = sum(int(note[1]) for note in notes) / float(max(1, len(notes)))
    return "bass" if average < 60 else "treble"


def score_parts(spec, names=None):
    """The parts of a Music Studio spec: pitched tracks first, then drums.

    Each part has a name, a kind ('pitched' or 'drums'), its clef, its notes
    and, for a drum track, its hits. Empty tracks make no part.
    """
    pitched, drum_parts = [], []
    names = list(names or [])
    for index, entry in enumerate(spec.get("tracks") or []):
        label = str(names[index]).strip() if index < len(names) else ""
        name = label or str(entry.get("name") or entry.get("instrument")
                            or "Track")
        notes = []
        for item in entry.get("notes") or []:
            try:
                notes.append((max(0, int(item[0])),
                              max(0, min(127, int(item[1]))),
                              max(1, int(item[2]))))
            except (TypeError, ValueError, IndexError):
                continue
        hits = []
        for item in entry.get("drums") or []:
            try:
                hits.append((max(0, int(item[0])), int(item[1])))
            except (TypeError, ValueError, IndexError):
                continue
        if notes:
            notes.sort(key=lambda note: (note[0], -note[2], note[1]))
            pitched.append({"name": name, "kind": "pitched", "notes": notes,
                            "hits": [], "clef": _score_clef(notes)})
        elif hits:
            drum_parts.append({"name": name, "kind": "drums", "notes": [],
                               "hits": sorted(set(hits)),
                               "clef": "percussion"})
    return pitched + drum_parts


def _score_bars(spec, parts, steps_per_bar=None, base_time=None,
                meter_map=None):
    """How many bars the score needs: the studio bars or the last note."""
    last_step = 0
    for part in parts:
        for step, _midi, length in part["notes"]:
            last_step = max(last_step, step + length)
        for step, _piece in part["hits"]:
            last_step = max(last_step, step + 1)
    if base_time is None and not meter_map:
        steps_per_bar = int(steps_per_bar or STEPS_PER_BAR)
        studio_steps = max(1, int(spec.get("bars") or 1)) * STEPS_PER_BAR
        bars = max(1, (studio_steps + steps_per_bar - 1) // steps_per_bar)
        if steps_per_bar:
            bars = max(bars, (last_step + steps_per_bar - 1)
                       // steps_per_bar)
        return min(bars, 64)
    base_time = base_time or spec.get("time") or "4/4"
    meter_map = meter_map if meter_map is not None else (
        spec.get("meter_map") or [])
    bars = max(1, int(spec.get("bars") or 1))
    for item in (spec.get("meter_map") or []) + (spec.get("key_map") or []):
        if isinstance(item, dict) and "step" in item:
            try:
                last_step = max(last_step, int(item["step"]) + 1)
            except (TypeError, ValueError):
                pass
        elif isinstance(item, dict) and "bar" in item:
            try:
                bars = max(bars, int(item["bar"]))
            except (TypeError, ValueError):
                pass
    spans = audio_formats.meter_bar_spans(bars, base_time, meter_map)
    while (bars < 64 and spans
           and spans[-1]["start"] + spans[-1]["steps"] < last_step):
        bars += 1
        spans = audio_formats.meter_bar_spans(bars, base_time, meter_map)
    return min(bars, 64)


def _score_key_events(spec, spans, opts):
    """Normalized key changes for the score: step, bar, key, scale, fifths."""
    events = []
    for step, key_name, scale_name in song_key_changes(spec):
        fifths = 0
        if opts.get("key_sig", True) and scale_name != "Off":
            fifths = int(audio_formats.key_signature_fifths(key_name,
                                                             scale_name))
        bar = 1
        for span in spans:
            if span["start"] <= int(step) < span["start"] + span["steps"]:
                bar = span["bar"]
                break
        else:
            if spans:
                bar = spans[-1]["bar"]
        events.append({"step": int(step), "bar": int(bar),
                       "key": key_name, "scale": scale_name,
                       "fifths": fifths})
    return events


def _score_info(spec, parts, bars, opts):
    bpm = int(round(float(spec.get("bpm") or 112)))
    pitched = sum(1 for part in parts if part["kind"] == "pitched")
    drums = sum(1 for part in parts if part["kind"] == "drums")
    made = []
    if pitched:
        made.append("%d pitched" % pitched)
    if drums:
        made.append("%d drum" % drums)
    return "Tempo: %d BPM   ·   Bars: %d   ·   %s time   ·   %s" % (
        bpm, bars, opts["time"], ", ".join(made) or "no notes")


def score_layout(spec, width=1100, names=None, title=None, options=None):
    """Place the score on a page of the given width.

    Options change the time signature, clef, key signature, title, composer,
    transpose, bar numbers, note names and how many bars share a row.
    Returns a dict with the width, the height, the header and the systems.
    A system is one row of one part: a staff, its bar lines and its notes.
    """
    opts = audio_formats.score_options(spec, options)
    if title is not None and not (options or {}).get("title"):
        wanted = str(title).strip()
        if wanted:
            opts["title"] = wanted
    parts = score_parts(spec, names)
    shift = opts["transpose"]
    for part in parts:
        if part["kind"] != "pitched":
            continue
        if shift:
            part["notes"] = [(step, max(0, min(127, midi + shift)), length)
                             for step, midi, length in part["notes"]]
        if opts["clef"] in ("treble", "bass"):
            part["clef"] = opts["clef"]
        else:
            part["clef"] = _score_clef(part["notes"])
    steps = opts["steps"]
    bars = _score_bars(spec, parts, steps, opts["time"],
                       spec.get("meter_map") or [])
    spans = audio_formats.meter_bar_spans(
        bars, opts["time"], spec.get("meter_map") or [])
    width = float(max(560, width))
    staff_x = SCORE_MARGIN + SCORE_LEFT
    clef_w = 54.0
    key_events = _score_key_events(spec, spans, opts)
    max_fifths = max([abs(event["fifths"]) for event in key_events]
                     or [abs(int(opts.get("fifths") or 0))])
    has_key = bool(opts["key_sig"] and max_fifths
                   and any(part["kind"] == "pitched" for part in parts))
    key_span = (10.0 * max_fifths + 4.0) if has_key else 0.0
    ts_x = staff_x + 35.0 + key_span
    bar_x0 = staff_x + clef_w + key_span
    per_row = opts["per_row"] or SCORE_BARS_PER_ROW
    per_row = min(per_row, bars)
    usable = max(180.0, width - bar_x0 - SCORE_MARGIN)
    bar_w = usable / float(per_row)
    spacing = SCORE_LINE_GAP
    bottom_ref = {"treble": 4 * 7 + 2, "bass": 2 * 7 + 4}

    def key_event_at(step):
        chosen = (key_events[0] if key_events else
                  {"step": 0, "bar": 1, "key": opts.get("key", "C"),
                   "scale": opts.get("scale", "Major"),
                   "fifths": int(opts.get("fifths") or 0)})
        for event in key_events:
            if event["step"] <= int(step):
                chosen = event
            else:
                break
        return chosen

    systems = []
    header = 78.0 if parts else 36.0
    y = SCORE_MARGIN + header
    for part in parts:
        rows = (bars + per_row - 1) // per_row
        for row_index in range(rows):
            first_bar = row_index * per_row
            last_bar = min(bars, first_bar + per_row)
            step_a = spans[first_bar]["start"]
            step_b = (spans[last_bar - 1]["start"]
                      + spans[last_bar - 1]["steps"])
            if part["kind"] == "pitched":
                chosen = [note for note in part["notes"]
                          if step_a <= note[0] < step_b]
                ref = bottom_ref[part["clef"]]
                rels = [-(_score_diatonic(midi) - ref) * spacing / 2.0
                        for _step, midi, _length in chosen]
            else:
                chosen = [hit for hit in part["hits"]
                          if step_a <= hit[0] < step_b]
                rels = [-max(0, min(8, piece)) * spacing / 2.0
                        for _step, piece in chosen]
            min_rel = min([-4.0 * spacing] + rels)
            max_rel = max([0.0] + rels)
            top_pad = max(24.0, -min_rel + 14.0)
            bottom_pad = max(16.0, max_rel + 14.0)
            row_height = top_pad + 4.0 * spacing + bottom_pad
            staff_top = y + top_pad
            staff_bottom = staff_top + 4.0 * spacing
            placed = []
            seen = {}
            for step, midi, length in (chosen if part["kind"] == "pitched"
                                       else []):
                bar_index, offset, bar_steps = first_bar, 0, steps
                for index in range(first_bar, last_bar):
                    span = spans[index]
                    if span["start"] <= step < span["start"] + span["steps"]:
                        bar_index = index - first_bar
                        offset = step - span["start"]
                        bar_steps = span["steps"]
                        break
                x = (bar_x0 + bar_index * bar_w
                     + (offset + 0.5) * (bar_w / float(max(1, bar_steps))))
                diatonic = _score_diatonic(midi)
                letter = _SCORE_LETTER_NAMES[diatonic % 7]
                y_note = staff_bottom - (diatonic - bottom_ref[part["clef"]]) \
                    * spacing / 2.0
                key = (step, diatonic)
                shift_x = seen.get(key, 0)
                seen[key] = shift_x + 1
                if shift_x:
                    x += 8.0 * shift_x
                note_key = key_event_at(step)
                note_fifths = int(note_key["fifths"])
                sig_pcs = (_SCORE_SHARP_PCS[:note_fifths]
                           if 0 < note_fifths <= len(_SCORE_SHARP_PCS)
                           else ())
                sharp = (_SCORE_SHARP[midi % 12]
                         and (midi % 12) not in sig_pcs)
                placed.append({"x": x, "y": y_note, "step": step,
                               "midi": midi, "length": length, "drum": False,
                               "letter": letter, "sharp": sharp,
                               "key": note_key["key"],
                               "scale": note_key["scale"],
                               "key_fifths": note_fifths})
            for step, piece in (chosen if part["kind"] == "drums" else []):
                bar_index, offset, bar_steps = first_bar, 0, steps
                for index in range(first_bar, last_bar):
                    span = spans[index]
                    if span["start"] <= step < span["start"] + span["steps"]:
                        bar_index = index - first_bar
                        offset = step - span["start"]
                        bar_steps = span["steps"]
                        break
                x = (bar_x0 + bar_index * bar_w
                     + (offset + 0.5) * (bar_w / float(max(1, bar_steps))))
                y_note = staff_bottom - max(0, min(8, piece)) * spacing / 2.0
                key = (step, piece)
                shift_x = seen.get(key, 0)
                seen[key] = shift_x + 1
                if shift_x:
                    x += 8.0 * shift_x
                placed.append({"x": x, "y": y_note, "step": step,
                               "midi": piece, "length": 1, "drum": True,
                               "letter": "", "sharp": False})
            key_sigs = []
            start_key = key_event_at(step_a)
            if opts["key_sig"] and part["kind"] == "pitched":
                if int(start_key["fifths"]):
                    key_sigs.append({
                        "step": int(start_key["step"]),
                        "bar": int(start_key["bar"]),
                        "x": staff_x + 35.0,
                        "fifths": int(start_key["fifths"]),
                        "key": start_key["key"],
                        "scale": start_key["scale"],
                        "start": True, "bar_index": 0, "offset": 0,
                        "cancel": 0})
                prev_fifths = int(start_key["fifths"])
                for event in key_events:
                    if not (step_a < event["step"] < step_b):
                        continue
                    if event["fifths"] == prev_fifths:
                        continue
                    loc_index = None
                    loc_span = None
                    for index in range(first_bar, last_bar):
                        span = spans[index]
                        if (span["start"] <= event["step"]
                                < span["start"] + span["steps"]):
                            loc_index, loc_span = index, span
                            break
                    if loc_index is None or loc_span is None:
                        continue
                    offset = event["step"] - loc_span["start"]
                    if offset <= 0:
                        x = bar_x0 + (loc_index - first_bar) * bar_w + 4.0
                    else:
                        x = (bar_x0 + (loc_index - first_bar) * bar_w
                             + (offset / float(loc_span["steps"]))
                             * (bar_w - 8.0) + 2.0)
                    key_sigs.append({
                        "step": event["step"], "bar": event["bar"],
                        "x": x, "fifths": event["fifths"],
                        "key": event["key"], "scale": event["scale"],
                        "start": False,
                        "bar_index": loc_index - first_bar,
                        "offset": offset,
                        "cancel": (prev_fifths
                                   if event["fifths"] == 0 else 0)})
                    prev_fifths = int(event["fifths"])
            systems.append({
                "part": part, "first_bar": first_bar, "last_bar": last_bar,
                "row_top": y, "row_height": row_height,
                "staff_top": staff_top, "staff_bottom": staff_bottom,
                "staff_x": staff_x, "bar_x0": bar_x0, "bar_w": bar_w,
                "spacing": spacing, "notes": placed,
                "key_sigs": key_sigs,
                "key_fifths": int(start_key["fifths"])
                if part["kind"] == "pitched" else 0,
                "key": start_key["key"] if part["kind"] == "pitched" else "",
                "scale": start_key["scale"]
                if part["kind"] == "pitched" else ""})
            y += row_height + 10.0
    height = y - 10.0 + SCORE_MARGIN if systems else y + 40.0
    return {"width": width, "height": height, "systems": systems,
            "parts": parts, "bars": bars, "header": header,
            "steps": steps, "per_row": per_row, "spans": spans,
            "key_events": key_events,
            "key_changes": [event for event in key_events
                            if event["step"] > 0],
            "key_map": key_events,
            "key_span": key_span, "ts_x": ts_x,
            "title": opts["title"], "composer": opts["composer"],
            "options": opts,
            "info": _score_info(spec, parts, bars, opts)}


def _score_font(size, bold=False):
    font = QFont("Segoe UI")
    font.setPixelSize(int(size))
    if bold:
        font.setBold(True)
    return font


def _score_clef_font(size=36):
    """A font that has the clef glyphs, or None when no font has them."""
    try:
        for family in ("Segoe UI Symbol", "Noto Music", "FreeSerif",
                       "DejaVu Sans", "Arial Unicode MS"):
            font = QFont(family)
            font.setPixelSize(int(size))
            if QFontMetricsF(font).inFontUcs4(0x1D11E):
                return font
    except Exception:
        pass
    return None


def _draw_score_stem(painter, x, y, staff_top, spacing, up, flag):
    stem = 3.2 * spacing
    end_y = y - stem if up else y + stem
    painter.drawLine(QPointF(x, y), QPointF(x, end_y))
    if flag:
        side = 8.0 if up else -8.0
        painter.drawLine(QPointF(x, end_y), QPointF(x + 8.0, end_y + side))


def _draw_score_key_signature(painter, staff_x, staff_bottom, spacing, clef,
                              fifths, base_x=None, cancel=0):
    """Draw the sharps or flats of a key, at the clef or at a new bar."""
    if not fifths and not cancel:
        return
    origin = (staff_x + 35.0) if base_x is None else float(base_x)
    painter.setPen(_SCORE_INK)
    if cancel:
        steps = _SCORE_SHARP_STEPS if cancel > 0 else _SCORE_FLAT_STEPS
        marks = steps.get(clef, steps["treble"])
        count = min(len(marks), abs(int(cancel)))
        painter.setFont(_score_font(13, True))
        for index in range(count):
            x = origin + index * 10.0
            y = staff_bottom - marks[index] * spacing / 2.0
            painter.drawText(QRectF(x - 5, y - 9, 10, 18),
                             Qt.AlignmentFlag.AlignCenter, "n")
        origin += count * 10.0
    if not fifths:
        return
    steps = _SCORE_SHARP_STEPS if fifths > 0 else _SCORE_FLAT_STEPS
    marks = steps.get(clef, steps["treble"])
    count = min(len(marks), abs(int(fifths)))
    for index in range(count):
        x = origin + index * 10.0
        y = staff_bottom - marks[index] * spacing / 2.0
        if fifths > 0:
            painter.setFont(_score_font(13, True))
            painter.drawText(QRectF(x - 5, y - 9, 10, 18),
                             Qt.AlignmentFlag.AlignCenter, "#")
        else:
            painter.setFont(_score_font(15, True))
            painter.drawText(QRectF(x - 5, y - 10, 10, 20),
                             Qt.AlignmentFlag.AlignCenter, "b")


def _draw_score_header(painter, layout, width):
    """The title, the composer and the facts line at the top."""
    ink, soft = _SCORE_INK, _SCORE_SOFT
    align_left = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
    align_right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
    painter.setPen(ink)
    painter.setFont(_score_font(22, True))
    painter.drawText(QRectF(SCORE_MARGIN, SCORE_MARGIN - 4,
                            width - 2 * SCORE_MARGIN, 30),
                     align_left, str(layout.get("title") or SCORE_TITLE))
    composer = str(layout.get("composer") or "")
    if composer:
        painter.setPen(soft)
        painter.setFont(_score_font(13))
        painter.drawText(QRectF(SCORE_MARGIN, SCORE_MARGIN - 2,
                                width - 2 * SCORE_MARGIN, 26),
                         align_right, composer)
    painter.setPen(soft)
    painter.setFont(_score_font(12))
    painter.drawText(QRectF(SCORE_MARGIN, SCORE_MARGIN + 26,
                            width - 2 * SCORE_MARGIN, 20),
                     align_left, str(layout.get("info") or ""))


def _draw_score_system(painter, layout, system):
    """Draw one row of one part: its staff, bar lines, clef and notes."""
    ink, soft, grid = _SCORE_INK, _SCORE_SOFT, _SCORE_GRID
    align_left = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
    align_center = Qt.AlignmentFlag.AlignCenter
    opts = layout["options"]
    part = system["part"]
    staff_top, staff_bottom = system["staff_top"], system["staff_bottom"]
    spacing = system["spacing"]
    staff_x = system["staff_x"]
    bar_x0, bar_w = system["bar_x0"], system["bar_w"]
    first_bar, last_bar = system["first_bar"], system["last_bar"]
    rows_bars = last_bar - first_bar
    staff_right = bar_x0 + rows_bars * bar_w + 6.0
    row_top = system["row_top"]
    # Name of the part and its clef, in the left column.
    painter.setPen(ink)
    painter.setFont(_score_font(13, True))
    painter.drawText(QRectF(SCORE_MARGIN, row_top, SCORE_LEFT - 8, 18),
                     align_left, str(part["name"]))
    painter.setPen(soft)
    painter.setFont(_score_font(10))
    painter.drawText(QRectF(SCORE_MARGIN, row_top + 17, SCORE_LEFT - 8, 16),
                     align_left,
                     _SCORE_CLEF_LABELS.get(part["clef"], "Treble clef"))
    if first_bar > 0 and not opts["bar_numbers"]:
        painter.drawText(QRectF(SCORE_MARGIN, staff_top - 19,
                                SCORE_LEFT - 8, 14), align_left,
                         "Bar %d" % (first_bar + 1))
    # The five staff lines.
    painter.setPen(QPen(grid, 1))
    for line_index in range(5):
        line_y = staff_top + line_index * spacing
        painter.drawLine(QPointF(staff_x, line_y),
                         QPointF(staff_right, line_y))
    # Clef glyph, or a letter when the font has no clef.
    painter.setPen(ink)
    glyph = _SCORE_CLEF_GLYPHS.get(part["clef"])
    if part["clef"] == "percussion":
        # The percussion clef: two short upright strokes.
        painter.setPen(QPen(ink, 1.8))
        painter.drawLine(QPointF(staff_x + 13, staff_top + spacing),
                         QPointF(staff_x + 13, staff_bottom - spacing))
        painter.drawLine(QPointF(staff_x + 19, staff_top + spacing),
                         QPointF(staff_x + 19, staff_bottom - spacing))
    else:
        clef_font = _score_clef_font(38)
        if glyph is not None and clef_font is not None:
            painter.setFont(clef_font)
            painter.drawText(QRectF(staff_x + 1, staff_top - spacing * 1.35,
                                    32, 4 * spacing + spacing * 2.7),
                             align_center, glyph)
        else:
            painter.setFont(_score_font(30, True))
            fallback = "F" if part["clef"] == "bass" else "G"
            painter.drawText(QRectF(staff_x + 6, staff_top - 2,
                                    24, 4 * spacing + 4),
                             align_center, fallback)
    # Key signatures: at the start of each row and at every key change.
    key_sigs = system.get("key_sigs")
    if key_sigs is None:
        key_sigs = []
        if opts["key_sig"] and opts["fifths"] and part["kind"] == "pitched":
            key_sigs.append({"x": staff_x + 35.0, "fifths": opts["fifths"],
                             "cancel": 0})
    if opts["key_sig"] and part["kind"] == "pitched":
        for signature in key_sigs:
            _draw_score_key_signature(
                painter, staff_x, staff_bottom, spacing, part["clef"],
                signature["fifths"], base_x=signature.get("x"),
                cancel=signature.get("cancel", 0))
    # Time signature: the beats over the note that takes one beat.
    painter.setPen(ink)
    painter.setFont(_score_font(15, True))
    ts_x = layout["ts_x"]
    painter.drawText(QRectF(ts_x, staff_top - 1, 20, 2 * spacing),
                     align_center, str(opts["beats"]))
    painter.drawText(QRectF(ts_x, staff_top + 2 * spacing - 1, 20,
                            2 * spacing), align_center,
                     str(opts["beat_type"]))
    # The bar number above the first bar of the row.
    if opts["bar_numbers"]:
        painter.setPen(soft)
        painter.setFont(_score_font(9, True))
        painter.drawText(QRectF(bar_x0 - 1, staff_top - 21, 40, 14),
                         align_left, str(first_bar + 1))
    # Bar lines. The end of the part gets a double bar.
    for bar_index in range(rows_bars + 1):
        bx = bar_x0 + bar_index * bar_w
        end_of_part = (bar_index == rows_bars
                       and last_bar >= layout["bars"])
        painter.setPen(QPen(ink, 1.4))
        painter.drawLine(QPointF(bx, staff_top), QPointF(bx, staff_bottom))
        if end_of_part:
            painter.setPen(QPen(ink, 3.4))
            painter.drawLine(QPointF(bx + 5, staff_top),
                             QPointF(bx + 5, staff_bottom))
    # Ledger lines, accidentals, note heads, stems, flags and names.
    for note in system["notes"]:
        nx, ny = float(note["x"]), float(note["y"])
        length = max(1, int(note["length"]))
        drum = bool(note["drum"])
        if drum:
            painter.setPen(QPen(ink, 1.6))
            painter.drawLine(QPointF(nx - 4.5, ny - 4.5),
                             QPointF(nx + 4.5, ny + 4.5))
            painter.drawLine(QPointF(nx - 4.5, ny + 4.5),
                             QPointF(nx + 4.5, ny - 4.5))
            continue
        ledger = staff_top - spacing
        while ledger >= ny - 0.1:
            painter.setPen(QPen(ink, 1.0))
            painter.drawLine(QPointF(nx - 10, ledger),
                             QPointF(nx + 10, ledger))
            ledger -= spacing
        ledger = staff_bottom + spacing
        while ledger <= ny + 0.1:
            painter.setPen(QPen(ink, 1.0))
            painter.drawLine(QPointF(nx - 10, ledger),
                             QPointF(nx + 10, ledger))
            ledger += spacing
        if note.get("sharp"):
            painter.setPen(ink)
            painter.setFont(_score_font(12, True))
            painter.drawText(QRectF(nx - 20, ny - 9, 12, 18),
                             align_center, "#")
        if length <= 1:
            hollow, has_stem, flag, dot = False, True, True, False
        elif length == 2:
            hollow, has_stem, flag, dot = False, True, False, False
        elif length == 3:
            hollow, has_stem, flag, dot = False, True, False, True
        elif length < 8:
            hollow, has_stem, flag, dot = True, True, False, True
        else:
            hollow, has_stem, flag, dot = True, False, False, False
        head_w, head_h = 5.6, 4.0
        painter.setPen(QPen(ink, 1.3))
        if hollow:
            painter.setBrush(Qt.BrushStyle.NoBrush)
        else:
            painter.setBrush(ink)
        painter.drawEllipse(QRectF(nx - head_w, ny - head_h * 0.75,
                                   head_w * 2, head_h * 1.5))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if has_stem:
            up = ny > staff_top + 2 * spacing
            stem_x = nx + head_w - 0.6 if up else nx - head_w + 0.6
            painter.setPen(QPen(ink, 1.4))
            _draw_score_stem(painter, stem_x, ny, staff_top, spacing,
                             up, flag)
        if dot:
            on_line = abs((staff_top - ny) % spacing) < 1.0
            dot_y = ny - spacing / 2.0 if on_line else ny
            painter.setPen(QPen(ink, 1.0))
            painter.setBrush(ink)
            painter.drawEllipse(QPointF(nx + head_w + 5.0, dot_y), 1.7, 1.7)
            painter.setBrush(Qt.BrushStyle.NoBrush)
        if opts["note_names"] and note.get("letter"):
            painter.setPen(_SCORE_INK if hollow else _SCORE_PAPER)
            painter.setFont(_score_font(7, True))
            painter.drawText(QRectF(nx - 6, ny - 5, 12, 10),
                             align_center, str(note["letter"]))


def draw_score(painter, layout, width=None, height=None):
    """Draw a score layout on the painter. White paper, dark ink."""
    width = float(layout["width"] if width is None else width)
    height = float(layout["height"] if height is None else height)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    painter.fillRect(QRectF(0, 0, width, height), _SCORE_PAPER)
    _draw_score_header(painter, layout, width)
    if not layout["systems"]:
        align_left = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        painter.setPen(_SCORE_INK)
        painter.setFont(_score_font(14))
        painter.drawText(QRectF(SCORE_MARGIN, SCORE_MARGIN + 84,
                                width - 2 * SCORE_MARGIN, 30), align_left,
                         "No notes yet. Put notes on a grid, then come "
                         "back to this tab.")
        return
    for system in layout["systems"]:
        _draw_score_system(painter, layout, system)


def score_image(spec, width=1200, names=None, title=None, options=None):
    """The score as a picture, at a fixed width, for Save PNG."""
    layout = score_layout(spec, width, names, title, options)
    w = int(math.ceil(layout["width"]))
    h = int(math.ceil(layout["height"]))
    image = QImage(w, h, QImage.Format.Format_ARGB32)
    image.fill(_SCORE_PAPER)
    painter = QPainter(image)
    try:
        draw_score(painter, layout, w, h)
    finally:
        painter.end()
    return image


def write_score_pdf(path, spec, names=None, title=None, options=None):
    """Write the score as an A4 PDF file, one or more pages long."""
    from PyQt6.QtGui import QPageSize, QPdfWriter
    writer = QPdfWriter(path)
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    writer.setResolution(150)
    page_w, page_h = float(writer.width()), float(writer.height())
    if page_w <= 0 or page_h <= 0:
        raise RuntimeError("The PDF page has no size.")
    layout = score_layout(spec, page_w - 2 * SCORE_MARGIN, names, title,
                          options)
    systems = layout["systems"]
    align_left = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
    painter = QPainter(writer)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        painter.fillRect(QRectF(0, 0, page_w, page_h), _SCORE_PAPER)
        if not systems:
            _draw_score_header(painter, layout, page_w)
            painter.setPen(_SCORE_INK)
            painter.setFont(_score_font(14))
            painter.drawText(QRectF(SCORE_MARGIN, SCORE_MARGIN + 84,
                                    page_w - 2 * SCORE_MARGIN, 30),
                             align_left,
                             "No notes yet. Put notes on a grid, then come "
                             "back to this tab.")
            return path
        index = 0
        page = 0
        while index < len(systems):
            if page > 0:
                writer.newPage()
                painter.fillRect(QRectF(0, 0, page_w, page_h), _SCORE_PAPER)
            if page == 0:
                _draw_score_header(painter, layout, page_w)
                y = SCORE_MARGIN + layout["header"]
            else:
                painter.setPen(_SCORE_SOFT)
                painter.setFont(_score_font(10))
                painter.drawText(QRectF(SCORE_MARGIN, SCORE_MARGIN - 12,
                                        page_w - 2 * SCORE_MARGIN, 16),
                                 align_left,
                                 "%s  ·  page %d" % (layout["title"],
                                                     page + 1))
                y = SCORE_MARGIN + 16.0
            bottom = page_h - SCORE_MARGIN
            placed = 0
            while index < len(systems):
                system = systems[index]
                gap = 10.0 if placed else 0.0
                if placed and y + gap + system["row_height"] > bottom:
                    break
                painter.save()
                painter.translate(0.0, y + gap - system["row_top"])
                _draw_score_system(painter, layout, system)
                painter.restore()
                y += gap + system["row_height"]
                placed += 1
                index += 1
            page += 1
    finally:
        painter.end()
    return path


class ScoreView(QWidget):
    """The drawn score page. It follows its width and grows taller for bars."""

    def __init__(self, spec=None, names=None, parent=None, options=None):
        super().__init__(parent)
        self.spec = spec or {}
        self.names = names
        self.options = options if isinstance(options, dict) else None
        self._layout = None
        self._width = 0
        self.setStyleSheet("background: #fbfaf5;")

    def set_score(self, spec, names=None, options=None):
        """Show another spec, or the same one after the notes changed."""
        self.spec = spec or {}
        self.names = names
        if isinstance(options, dict):
            self.options = options
        self._layout = None
        self._width = 0
        self._relayout(max(560, self.width() or 900))

    def _relayout(self, width):
        width = max(560, int(width))
        opts = self.options if isinstance(self.options, dict) else None
        self._layout = score_layout(self.spec, width, self.names,
                                    options=opts)
        height = int(math.ceil(self._layout["height"]))
        self._width = width
        self.setMinimumSize(width, height)
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        width = max(560, self.width())
        if self._layout is None or width != self._width:
            self._relayout(width)

    def paintEvent(self, _event):
        if self._layout is None or self._width != max(560, self.width()):
            self._relayout(max(560, self.width() or 900))
        painter = QPainter(self)
        try:
            draw_score(painter, self._layout,
                       max(self.width(), self._layout["width"]),
                       max(self.height(), self._layout["height"]))
        finally:
            painter.end()


class MusicScorePage(QWidget):
    """The Music Score page: options, the staff and the buttons to save it.

    The spec and the track names can be a dict and a list, or callables that
    return them now, so the page follows the Music Studio notes.
    """

    def __init__(self, spec, names=None, parent=None):
        super().__init__(parent)
        self._spec = spec
        self._names = names
        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        note = QLabel(
            "The notes from the grids, written on a staff: one row for each "
            "track. One step is an eighth note. Pick the time signature, "
            "clef, title and more here; the score follows the notes, the "
            "tempo and these choices.")
        note.setWordWrap(True)
        note.setStyleSheet("color: #a1a1aa;")
        root.addWidget(note)

        setup_box = QGroupBox("SCORE SETUP")
        setup_outer = QVBoxLayout(setup_box)
        setup_outer.setContentsMargins(8, 4, 8, 4)
        setup_outer.setSpacing(3)
        setup = FlowLayout()
        setup_outer.addLayout(setup)
        self.edit_title = QLineEdit(SCORE_TITLE)
        self.edit_title.setMinimumWidth(170)
        self.edit_title.setToolTip("The title at the top of the score")
        self.edit_composer = QLineEdit()
        self.edit_composer.setPlaceholderText("Composer")
        self.edit_composer.setMinimumWidth(130)
        self.edit_composer.setToolTip(
            "The name at the top right of the score")
        self.combo_time = QComboBox()
        self.combo_time.addItems(audio_formats.SCORE_TIME_SIGNATURES)
        self.combo_time.setToolTip(
            "The time signature of the score: beats in a bar and the note "
            "that takes one beat")
        self.combo_bars_row = QComboBox()
        for label, value in SCORE_ROWS:
            self.combo_bars_row.addItem(label, value)
        self.combo_bars_row.setToolTip(
            "How many bars fit in one row of the score")
        self.combo_clef = QComboBox()
        for data, label in SCORE_CLEFS:
            self.combo_clef.addItem(label, data)
        self.combo_clef.setToolTip(
            "Auto picks a bass clef for low notes, a treble clef for the rest")
        self.spin_transpose = QSpinBox()
        self.spin_transpose.setRange(-24, 24)
        self.spin_transpose.setSuffix(" st")
        self.spin_transpose.setToolTip(
            "Show and save the score higher or lower, in semitones; the "
            "tune does not change")
        self.check_key_sig = QCheckBox("Key signature")
        self.check_key_sig.setChecked(True)
        self.check_key_sig.setToolTip(
            "Show the sharps or flats of the Key and scale at the start of "
            "each staff")
        self.check_bar_numbers = QCheckBox("Bar numbers")
        self.check_bar_numbers.setChecked(True)
        self.check_bar_numbers.setToolTip(
            "Write the bar number above each row")
        self.check_note_names = QCheckBox("Note names")
        self.check_note_names.setToolTip(
            "Write the letter of each note in its head")

        def field(text, widget):
            holder = QWidget()
            line = QHBoxLayout(holder)
            line.setContentsMargins(0, 0, 0, 0)
            line.setSpacing(4)
            line.addWidget(QLabel(text))
            line.addWidget(widget)
            return holder

        setup.addWidget(field("Title:", self.edit_title))
        setup.addWidget(field("Composer:", self.edit_composer))
        setup.addWidget(field("Time:", self.combo_time))
        setup.addWidget(field("Bars per row:", self.combo_bars_row))
        setup.addWidget(field("Clef:", self.combo_clef))
        setup.addWidget(field("Transpose:", self.spin_transpose))
        setup.addWidget(self.check_key_sig)
        setup.addWidget(self.check_bar_numbers)
        setup.addWidget(self.check_note_names)
        root.addWidget(setup_box)

        self.view = ScoreView(*self._current(), parent=self,
                              options=self.options())
        self.scroll = QScrollArea()
        self.scroll.setWidget(self.view)
        self.scroll.setWidgetResizable(True)
        self.scroll.setAlignment(Qt.AlignmentFlag.AlignLeft
                                 | Qt.AlignmentFlag.AlignTop)
        self.scroll.setStyleSheet(
            "QScrollArea { background: #fbfaf5; border: 1px solid #3f3f46; }")
        root.addWidget(self.scroll, 1)
        row = QHBoxLayout()
        self.save_png_button = QPushButton("Save PNG...")
        self.save_png_button.setToolTip(
            "Write the score page as a picture")
        self.save_png_button.clicked.connect(self._save_png)
        self.save_pdf_button = QPushButton("Save PDF...")
        self.save_pdf_button.setToolTip(
            "Write the score as an A4 PDF file, with as many pages as it "
            "needs")
        self.save_pdf_button.clicked.connect(self._save_pdf)
        self.save_xml_button = QPushButton("Save MusicXML...")
        self.save_xml_button.setToolTip(
            "Write a score file that other music programs and Import "
            "Notes read")
        self.save_xml_button.clicked.connect(self._save_xml)
        row.addWidget(self.save_png_button)
        row.addWidget(self.save_pdf_button)
        row.addWidget(self.save_xml_button)
        row.addStretch(1)
        root.addLayout(row)
        for edit in (self.edit_title, self.edit_composer):
            edit.textChanged.connect(self._options_changed)
        for combo in (self.combo_time, self.combo_bars_row,
                      self.combo_clef):
            combo.currentIndexChanged.connect(self._options_changed)
        self.spin_transpose.valueChanged.connect(self._options_changed)
        for box in (self.check_key_sig, self.check_bar_numbers,
                    self.check_note_names):
            box.toggled.connect(self._options_changed)

    def options(self):
        """The Music Score choices from the controls on this page."""
        return {
            "title": self.edit_title.text(),
            "composer": self.edit_composer.text(),
            "time": self.combo_time.currentText(),
            "per_row": int(self.combo_bars_row.currentData() or 0),
            "clef": str(self.combo_clef.currentData() or "auto"),
            "transpose": int(self.spin_transpose.value()),
            "key_sig": self.check_key_sig.isChecked(),
            "bar_numbers": self.check_bar_numbers.isChecked(),
            "note_names": self.check_note_names.isChecked(),
        }

    def _options_changed(self, *_ignored):
        """Draw the score again with the new choice."""
        if hasattr(self, "view"):
            self.refresh()

    def _current(self):
        spec = self._spec() if callable(self._spec) else self._spec
        names = self._names() if callable(self._names) else self._names
        return spec or {}, names

    def refresh(self):
        """Draw the score with the notes, the names and the choices it has now."""
        spec, names = self._current()
        self.view.set_score(spec, names, self.options())

    def save_png(self, path):
        """Write the score page as a PNG picture of 1400 px width."""
        spec, names = self._current()
        image = score_image(spec, 1400, names, options=self.options())
        if not image.save(path):
            raise RuntimeError("The picture was not written: %s" % path)
        return path

    def save_pdf(self, path):
        """Write the score as an A4 PDF file."""
        spec, names = self._current()
        return write_score_pdf(path, spec, names, options=self.options())

    def _save_png(self):
        from PyQt6.QtWidgets import QFileDialog, QMessageBox
        path, _ = QFileDialog.getSaveFileName(
            self, "Save the score picture",
            os.path.join(os.path.expanduser("~"), "omnipixel_score.png"),
            "PNG Picture (*.png)")
        if not path:
            return
        if not path.lower().endswith(".png"):
            path += ".png"
        try:
            self.save_png(path)
        except Exception as exc:
            QMessageBox.critical(self, "Save the score",
                                 "The picture was not written:\n%s" % exc)
            return
        QMessageBox.information(self, "Save the score",
                                "The score picture is in:\n%s" % path)

    def _save_pdf(self):
        from PyQt6.QtWidgets import QFileDialog, QMessageBox
        path, _ = QFileDialog.getSaveFileName(
            self, "Save the score PDF",
            os.path.join(os.path.expanduser("~"), "omnipixel_score.pdf"),
            "PDF Document (*.pdf)")
        if not path:
            return
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        try:
            self.save_pdf(path)
        except Exception as exc:
            QMessageBox.critical(self, "Save the score",
                                 "The PDF file was not written:\n%s" % exc)
            return
        QMessageBox.information(self, "Save the score",
                                "The score PDF is in:\n%s" % path)

    def _save_xml(self):
        from PyQt6.QtWidgets import QFileDialog, QMessageBox
        path, _ = QFileDialog.getSaveFileName(
            self, "Save the score file",
            os.path.join(os.path.expanduser("~"),
                         "omnipixel_score.musicxml"),
            "MusicXML (*.musicxml)")
        if not path:
            return
        if not path.lower().endswith((".musicxml", ".xml")):
            path += ".musicxml"
        try:
            spec, _names = self._current()
            audio_formats.write_musicxml(path, spec,
                                         options=self.options())
        except Exception as exc:
            QMessageBox.critical(self, "Save the score",
                                 "The score file was not written:\n%s" % exc)
            return
        QMessageBox.information(self, "Save the score",
                                "The score file is in:\n%s" % path)
