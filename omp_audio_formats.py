"""File readers and writers for the sound tools of OmniPixel Studio.

This module has no windows. It reads MIDI, MusicXML, SoundFont, SFZ and the
three common tracker modules, writes the extra sound types, and keeps a
session of tracks and clips.

It does not import the main program.
"""

import json
import math
import os
import shutil
import struct
import subprocess
import tempfile
import threading
import wave
from collections import OrderedDict
from xml.etree import ElementTree
from xml.sax.saxutils import escape

import numpy as np

try:
    from omp_support import (atomic_write_text as _atomic_write_text,
                             atomic_json_dump as _atomic_json_dump)
except Exception:  # a source copy without omp_support still saves
    def _atomic_write_text(path, text, encoding="utf-8"):
        with open(path, "w", encoding=encoding) as _handle:
            _handle.write(text)
        return path

    def _atomic_json_dump(path, data, indent=2):
        import json as _json
        return _atomic_write_text(path, _json.dumps(data, indent=indent))

STEPS_PER_BAR = 8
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
DRUM_KITS = ["Noise drums", "Acoustic kit", "Electro kit", "Hip hop kit",
             "808 kit"]
TRACKER_EXTS = (".mod", ".xm", ".it")
TOOL_EXTS = TRACKER_EXTS + (".mid", ".midi", ".musicxml", ".xml", ".sf2", ".sfz")


# ---------------------------------------------------------------------------
# MIDI
# ---------------------------------------------------------------------------
def instrument_for_program(program):
    """The studio sound that fits a MIDI program number."""
    program = int(program) % 128
    for name, number in MIDI_PROGRAMS.items():
        if number == program:
            return name
    if program < 8:
        return "Electric piano"
    if program < 16:
        return "Celesta"
    if program < 24:
        return "Organ lead"
    if program < 32:
        return "Nylon guitar"
    if program < 40:
        return "Sine bass"
    if program < 56:
        return "String ensemble"
    if program < 64:
        return "Saw lead"
    if program < 80:
        return "Square lead"
    if program < 88:
        return "Pulse lead"
    return "Warm pad"


def _varint(data, pos):
    value = 0
    while pos < len(data):
        byte = data[pos]
        pos += 1
        value = (value << 7) | (byte & 0x7F)
        if not byte & 0x80:
            break
    return value, pos


def parse_midi(data):
    """Read a Standard MIDI File.

    Returns {"bpm": float, "notes": {channel: [(start, note, length)]},
    "programs": {channel: program}, "ticks": int, "tempos": [(tick, bpm)],
    "markers": [(tick, text)], "channel_names": {channel: name}}.
    Start and length are in ticks. The caller turns them into steps.
    """
    if len(data) < 14 or data[:4] != b"MThd":
        raise RuntimeError("This file is not a MIDI file.")
    header_len = int.from_bytes(data[4:8], "big")
    _fmt, count, division = struct.unpack(">HHH", data[8:14])
    division = max(1, division)
    pos = 8 + header_len
    notes = {}
    programs = {}
    bpm = 120.0
    tempo_seen = False
    tempos = []
    markers = []
    channel_names = {}
    time_signature = "4/4"
    time_seen = False
    time_signatures = []
    key_signature = None
    key_seen = False
    key_signatures = []
    end_tick = 0
    for _index in range(count):
        if pos + 8 > len(data) or data[pos:pos + 4] != b"MTrk":
            break
        size = int.from_bytes(data[pos + 4:pos + 8], "big")
        track = data[pos + 8:pos + 8 + size]
        pos += 8 + size
        tick = 0
        cursor = 0
        running = 0
        open_notes = {}
        track_name = ""
        track_channels = set()
        while cursor < len(track):
            delta, cursor = _varint(track, cursor)
            tick += delta
            if cursor >= len(track):
                break
            byte = track[cursor]
            if byte < 0x80:
                if not running:
                    cursor += 1
                    continue
                byte = running
            else:
                cursor += 1
                if byte < 0xF0:
                    running = byte
            if byte == 0xFF:
                if cursor >= len(track):
                    break
                kind = track[cursor]
                cursor += 1
                length, cursor = _varint(track, cursor)
                body = track[cursor:cursor + length]
                cursor += length
                if kind == 0x51 and len(body) >= 3:
                    micros = int.from_bytes(body[:3], "big")
                    if micros:
                        value = 60_000_000.0 / micros
                        tempos.append((tick, value))
                        if not tempo_seen:
                            bpm = value
                            tempo_seen = True
                elif kind == 0x06:
                    text = body.decode("utf-8", "replace").strip()
                    if text:
                        markers.append((tick, text))
                elif kind == 0x03 and not track_name:
                    track_name = body.decode("utf-8", "replace").strip()
                elif kind == 0x58 and len(body) >= 2:
                    numerator = max(1, int(body[0]))
                    denominator = 1 << min(6, int(body[1]))
                    text = "%d/%d" % (numerator, denominator)
                    time_signatures.append((tick, text))
                    if not time_seen:
                        time_signature = text
                        time_seen = True
                elif kind == 0x59 and len(body) >= 2:
                    fifths = int(body[0])
                    if fifths > 127:
                        fifths -= 256
                    entry = {"fifths": max(-7, min(7, fifths)),
                             "minor": bool(body[1] & 1)}
                    key_signatures.append((tick, entry))
                    if not key_seen:
                        key_signature = entry
                        key_seen = True
                continue
            if byte in (0xF0, 0xF7):
                length, cursor = _varint(track, cursor)
                cursor += length
                continue
            status = byte & 0xF0
            channel = byte & 0x0F
            if status in (0xC0, 0xD0):
                value = track[cursor] if cursor < len(track) else 0
                cursor += 1
                if status == 0xC0:
                    programs[channel] = value
                continue
            first = track[cursor] if cursor < len(track) else 0
            second = track[cursor + 1] if cursor + 1 < len(track) else 0
            cursor += 2
            if status == 0x90 and second > 0:
                track_channels.add(channel)
                open_notes[(channel, first)] = tick
            elif status == 0x80 or (status == 0x90 and second == 0):
                start = open_notes.pop((channel, first), None)
                if start is not None:
                    notes.setdefault(channel, []).append(
                        (start, first, max(1, tick - start)))
        if track_name:
            for channel in track_channels:
                channel_names.setdefault(channel, track_name)
        end_tick = max(end_tick, tick)
    notes = {channel: sorted(items)
             for channel, items in notes.items() if items}
    return {"bpm": bpm, "notes": notes, "programs": programs,
            "ticks": end_tick, "division": division,
            "tempos": sorted(tempos), "markers": sorted(markers),
            "channel_names": channel_names,
            "time_signature": time_signature,
            "key_signature": key_signature,
            "time_signatures": sorted(time_signatures),
            "key_signatures": sorted(key_signatures)}


GM_DRUMS = {35: 0, 36: 0, 38: 1, 40: 1, 42: 2, 44: 2, 39: 3, 46: 4, 41: 5,
            43: 5, 45: 5, 47: 5, 48: 5, 37: 6, 49: 7, 51: 7, 52: 7, 55: 7,
            57: 7, 59: 7}


def _midi_key_scale(fifths, minor):
    """The Music Studio key and scale for a MIDI key signature."""
    tonic = (int(fifths or 0) * 7) % 12
    if minor:
        tonic = (tonic + 9) % 12
    return _SCORE_TONICS[tonic % 12], ("Minor" if minor else "Major")


def _midi_to_spec(parsed, max_tracks=8):
    """Turn parsed MIDI into the spec that the Music Studio renders."""
    bpm = round(max(40.0, min(240.0, float(parsed["bpm"] or 120.0))), 2)
    divisions = max(1, int(parsed["division"]))
    step_ticks = divisions / 2.0  # an eighth note
    changes = {}
    for tick, value in parsed.get("tempos") or []:
        change_bpm = round(max(40.0, min(240.0, float(value or 120.0))), 2)
        step = int(round(float(tick) / step_ticks))
        if step <= 0:
            bpm = change_bpm
        else:
            changes[step] = change_bpm
    step_seconds = 60.0 / bpm / 2.0
    # Read every time signature event, not only the first one.
    meter_changes = {}
    base_time = "4/4"
    time_events = parsed.get("time_signatures") or []
    if not time_events and parsed.get("time_signature"):
        time_events = [(0, parsed["time_signature"])]
    for tick, text in time_events:
        beats, beat_type, _steps = time_signature_steps(text)
        clean = "%d/%d" % (beats, beat_type)
        step = int(round(float(tick) / step_ticks))
        if step <= 0:
            base_time = clean
        else:
            meter_changes[step] = clean
    meter_map = [{"step": step, "time": meter_changes[step]}
                 for step in sorted(meter_changes)]
    # Read every key signature event, not only the first one.
    key_changes = {}
    base_key, base_scale = "C", "Major"
    have_key = False
    key_events = parsed.get("key_signatures") or []
    if not key_events and parsed.get("key_signature"):
        key_events = [(0, parsed["key_signature"])]
    for tick, info in key_events:
        key, scale = _midi_key_scale(info.get("fifths", 0),
                                      info.get("minor", False))
        step = int(round(float(tick) / step_ticks))
        if step <= 0:
            if not have_key:
                base_key, base_scale = key, scale
                have_key = True
            else:
                base_key, base_scale = key, scale
        else:
            key_changes[step] = {"step": step, "key": key, "scale": scale}
    key_map = [key_changes[step] for step in sorted(key_changes)]
    raw_markers = []
    for tick, text in parsed.get("markers") or []:
        text = str(text or "").strip()
        if not text:
            continue
        step = int(round(float(tick) / step_ticks))
        raw_markers.append((step, text))
    channels = sorted(parsed["notes"])
    chosen = channels[:max_tracks]
    dropped = sum(len(parsed["notes"][ch]) for ch in channels[max_tracks:])
    tracks = []
    highest_step = 0
    for channel in chosen:
        items = parsed["notes"][channel]
        notes = []
        drums = []
        for start_tick, midi, length_ticks in items:
            step = int(round(start_tick / step_ticks))
            length = max(1, int(round(length_ticks / step_ticks)))
            highest_step = max(highest_step, step + length)
            if channel == 9:
                drums.append((step, GM_DRUMS.get(int(midi), 0), length))
            else:
                notes.append((step, max(0, min(127, int(midi))), length, 0.85))
        if not notes and not drums:
            continue
        default_name = ("Noise drums" if channel == 9
                        else instrument_for_program(
                            parsed["programs"].get(channel, 0)))
        name = (str(parsed.get("channel_names", {}).get(channel) or "").strip()
                or default_name)
        tracks.append({
            "name": name,
            "instrument": default_name, "octave": 5, "gain": 0.55 if channel == 9 else 0.42,
            "pan": 0.0 if channel == 9 else (0.15 if len(tracks) % 2 else -0.15),
            "tone": 1.0, "reverb": 0.12, "delay": 0.0,
            "notes": notes, "drums": drums,
        })
        if channel == 9:
            tracks[-1]["kit"] = "Noise drums"
    max_step = max([0, highest_step,
                    int(round(float(parsed.get("ticks") or 0) / step_ticks))]
                   + [step + 1 for step, _text in raw_markers]
                   + [step + 1 for step in changes]
                   + [step + 1 for step in meter_changes]
                   + [step + 1 for step in key_changes])
    spans_all = meter_bar_spans(8, base_time, meter_map)
    bars = 1
    for span in spans_all:
        if span["start"] < max_step:
            bars = max(bars, span["bar"])
    bars = max(1, min(8, bars))

    def bar_for_step(step):
        for span in spans_all:
            end = span["start"] + span["steps"]
            if span["start"] <= step < end:
                return span["bar"]
        return max((span["bar"] for span in spans_all
                    if span["start"] <= step), default=8)

    markers = [{"bar": bar_for_step(step), "name": text}
               for step, text in raw_markers]
    markers.sort(key=lambda item: (item["bar"], item["name"]))
    tempo_map = [{"step": step, "bpm": changes[step]}
                 for step in sorted(changes)]
    spec = {"bpm": bpm, "bars": bars, "swing": 0.0, "humanize": 0.0,
            "master": 0.9, "reverb": 0.18, "delay": 0.0,
            "kit": "Noise drums", "tracks": tracks, "dropped": dropped,
            "step_seconds": step_seconds, "tempo_map": tempo_map,
            "markers": markers, "time": base_time,
            "meter_map": meter_map, "key_map": key_map}
    if have_key:
        spec["key"] = base_key
        spec["scale"] = base_scale
    return spec


def read_midi_spec(path):
    """Read a MIDI file as a Music Studio spec."""
    with open(path, "rb") as handle:
        data = handle.read()
    return _midi_to_spec(parse_midi(data))


# ---------------------------------------------------------------------------
# MusicXML
# ---------------------------------------------------------------------------
_STEP_SEMITONES = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def read_musicxml_spec(path):
    """Read an uncompressed MusicXML file as a Music Studio spec."""
    try:
        tree = ElementTree.parse(path)
    except Exception as exc:
        raise RuntimeError("This file is not MusicXML: %s" % exc)
    root = tree.getroot()
    if root.tag not in ("score-partwise", "score-timewise"):
        raise RuntimeError("This file is not MusicXML.")
    bpm = 120.0
    for node in root.iter():
        if node.tag == "sound" and node.get("tempo"):
            try:
                bpm = float(node.get("tempo"))
                break
            except ValueError:
                pass
        if node.tag == "per-minute" and bpm == 120.0:
            try:
                bpm = float(node.text or 120)
            except ValueError:
                pass
    parts = []
    highest_step = 0
    measure_end_step = 0
    time_changes = {}
    key_changes = {}
    xml_tempos = {}
    for part in root.iter("part"):
        divisions = 1
        cursor = 0
        notes = []
        for measure in part.iter("measure"):
            measure_start = cursor
            for node in measure:
                tag = node.tag
                if tag == "attributes":
                    value = node.find("divisions")
                    if value is not None and value.text:
                        try:
                            divisions = max(1, int(float(value.text)))
                        except ValueError:
                            divisions = 1
                    attr_step = max(0, int(round(
                        cursor / float(divisions) * 2.0)))
                    time_node = node.find("time")
                    if time_node is not None:
                        beats_text = time_node.findtext("beats")
                        type_text = time_node.findtext("beat-type")
                        try:
                            raw = "%d/%d" % (int(beats_text),
                                             int(type_text))
                            clean = meter_info(raw)["time"]
                            time_changes.setdefault(attr_step, clean)
                        except (TypeError, ValueError):
                            pass
                    key_node = node.find("key")
                    if key_node is not None:
                        fifths_text = key_node.findtext("fifths")
                        if fifths_text is not None:
                            try:
                                fifths = max(-7, min(7, int(fifths_text)))
                                mode = (key_node.findtext("mode") or "")
                                minor = mode.strip().lower().startswith("min")
                                key_changes.setdefault(attr_step,
                                                       (fifths, minor))
                            except (TypeError, ValueError):
                                pass
                elif tag == "direction":
                    tempo_value = None
                    sound = node.find("sound")
                    if sound is not None and sound.get("tempo"):
                        try:
                            tempo_value = float(sound.get("tempo"))
                        except ValueError:
                            tempo_value = None
                    if tempo_value is None:
                        for minute in node.iter("per-minute"):
                            try:
                                tempo_value = float(minute.text or 120)
                                break
                            except (TypeError, ValueError):
                                continue
                    if tempo_value is not None:
                        offset = 0.0
                        offset_node = node.find("offset")
                        if offset_node is not None and offset_node.text:
                            try:
                                offset = float(offset_node.text)
                            except ValueError:
                                offset = 0.0
                        dir_step = int(round(
                            (measure_start + offset) / float(divisions) * 2.0))
                        dir_step = max(0, dir_step)
                        xml_tempos.setdefault(dir_step, max(
                            40.0, min(240.0, tempo_value)))
                elif tag == "backup":
                    value = node.find("duration")
                    if value is not None and value.text:
                        cursor -= int(float(value.text))
                elif tag == "forward":
                    value = node.find("duration")
                    if value is not None and value.text:
                        cursor += int(float(value.text))
                elif tag == "note":
                    duration = 0
                    value = node.find("duration")
                    if value is not None and value.text:
                        try:
                            duration = int(float(value.text))
                        except ValueError:
                            duration = 0
                    chord = node.find("chord") is not None
                    if not chord:
                        start = cursor
                        cursor += duration
                    else:
                        start = cursor - duration
                    if node.find("rest") is not None:
                        continue
                    pitch = node.find("pitch")
                    if pitch is None:
                        continue
                    step = (pitch.findtext("step") or "C").upper()
                    octave = int(float(pitch.findtext("octave") or 4))
                    alter = int(float(pitch.findtext("alter") or 0))
                    midi = 12 * (octave + 1) + _STEP_SEMITONES.get(step, 0) + alter
                    steps = max(1, int(round(duration / float(divisions) * 2.0)))
                    step_index = int(round(start / float(divisions) * 2.0))
                    highest_step = max(highest_step, step_index + steps)
                    notes.append((step_index, max(0, min(127, midi)), steps, 0.85))
            measure_end_step = max(measure_end_step, int(round(
                cursor / float(divisions) * 2.0)))
        if notes:
            parts.append(notes)
    if not parts:
        raise RuntimeError("This MusicXML file has no notes.")
    tracks = []
    for index, notes in enumerate(parts[:8]):
        pitches = [item[1] for item in notes]
        average = sum(pitches) / float(len(pitches))
        if index == 0:
            name = "Square lead" if average >= 60 else "Sine bass"
        elif average < 48:
            name = "Sine bass"
        elif average < 60:
            name = "Warm pad"
        else:
            name = "Choir pad"
        tracks.append({
            "instrument": name, "octave": 5, "gain": 0.42,
            "pan": -0.15 if index % 2 else 0.15, "tone": 0.95,
            "reverb": 0.15, "delay": 0.0, "notes": notes, "drums": [],
        })
    base_time = "4/4"
    meter_map = []
    prev_time = "4/4"
    for step in sorted(time_changes):
        text = time_changes[step]
        if step <= 0:
            base_time = text
            prev_time = text
        elif text != prev_time:
            meter_map.append({"step": step, "time": text})
            prev_time = text
    base_key, base_scale = "C", "Major"
    key_map = []
    have_key = False
    prev_key_pair = None
    for step in sorted(key_changes):
        fifths, minor = key_changes[step]
        key_name, scale_name = _midi_key_scale(fifths, minor)
        if step <= 0:
            base_key, base_scale = key_name, scale_name
            have_key = True
            prev_key_pair = (key_name, scale_name)
        else:
            if prev_key_pair is None:
                prev_key_pair = (base_key, base_scale)
            if (key_name, scale_name) != prev_key_pair:
                key_map.append({"step": step, "key": key_name,
                                "scale": scale_name})
                prev_key_pair = (key_name, scale_name)
    base_bpm = max(40.0, min(240.0, bpm))
    tempo_map = []
    for step in sorted(xml_tempos):
        value = xml_tempos[step]
        if step <= 0:
            base_bpm = value
        else:
            tempo_map.append({"step": step, "bpm": value})
    max_step = max(
        [highest_step, measure_end_step]
        + [step + 1 for step in time_changes]
        + [step + 1 for step in key_changes]
        + [step + 1 for step in xml_tempos])
    bars = 1
    spans = meter_bar_spans(bars, base_time, meter_map)
    while (bars < 512 and spans
           and spans[-1]["start"] + spans[-1]["steps"] < max_step):
        bars += 1
        spans = meter_bar_spans(bars, base_time, meter_map)
    bars = max(1, min(8, bars))
    result = {"bpm": base_bpm, "bars": bars, "swing": 0.0, "humanize": 0.0,
              "master": 0.9, "reverb": 0.2, "delay": 0.0,
              "kit": "Noise drums", "tracks": tracks, "dropped": 0,
              "time": base_time, "meter_map": meter_map,
              "tempo_map": tempo_map,
              "key": base_key, "scale": base_scale, "key_map": key_map}
    return result


_XML_STEP_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#",
                   "A", "A#", "B")


def _musicxml_step(midi):
    """The MusicXML step letter, alter and octave of a MIDI note."""
    midi = max(0, min(127, int(midi)))
    name = _XML_STEP_NAMES[midi % 12]
    return name[0], (1 if "#" in name else 0), midi // 12 - 1


def _musicxml_type(duration):
    """The note type and dot flag for a length in steps (one step is an
    eighth note), or None when one note shape does not fit."""
    return {1: ("eighth", False), 2: ("quarter", False),
            3: ("quarter", True), 4: ("half", False),
            6: ("half", True), 8: ("whole", False),
            12: ("whole", True)}.get(int(duration))


def _musicxml_note(midi, duration, voice, chord=False, drum=False,
                   instrument="", tie_stop=False, tie_start=False):
    """One MusicXML <note> element."""
    bits = ["<note>"]
    if chord:
        bits.append("<chord/>")
    if drum:
        bits.append("<unpitched><display-step>E</display-step>"
                    "<display-octave>4</display-octave></unpitched>")
    else:
        step, alter, octave = _musicxml_step(midi)
        bits.append("<pitch><step>%s</step>%s<octave>%d</octave></pitch>" % (
            step, "<alter>%d</alter>" % alter if alter else "", octave))
    bits.append("<duration>%d</duration>" % int(duration))
    if tie_stop:
        bits.append('<tie type="stop"/>')
    if tie_start:
        bits.append('<tie type="start"/>')
    if instrument:
        bits.append("<instrument id=\"%s\"/>" % instrument)
    if voice > 1:
        bits.append("<voice>%d</voice>" % int(voice))
    shape = _musicxml_type(duration)
    if shape is not None:
        bits.append("<type>%s</type>" % shape[0])
        if shape[1]:
            bits.append("<dot/>")
    if drum:
        bits.append("<notehead>x</notehead>")
    if tie_stop or tie_start:
        tied = ("<tied type=\"stop\"/>" if tie_stop else "") + (
            "<tied type=\"start\"/>" if tie_start else "")
        bits.append("<notations>%s</notations>" % tied)
    bits.append("</note>")
    return "".join(bits)


def _musicxml_voices(events):
    """Group the events of one bar into voices.

    An event is (start, key, length). Notes with the same start and length
    make a chord. A voice has no notes that sound at the same time, so every
    score program reads the bar.
    """
    chords = {}
    for start, key, length in events:
        chords.setdefault((int(start), int(length)), []).append(int(key))
    groups = sorted(((start, length, sorted(keys))
                     for (start, length), keys in chords.items()),
                    key=lambda item: (item[0], -item[1], item[2]))
    voices = []
    for start, length, keys in groups:
        placed = False
        for voice in voices:
            if all(not (start < other[0] + other[1]
                        and other[0] < start + length)
                   for other in voice):
                voice.append((start, length, keys))
                placed = True
                break
        if not placed:
            voices.append([(start, length, keys)])
    return voices


SCORE_TITLE = "Music Studio score"
SCORE_TIME_SIGNATURES = ["4/4", "3/4", "2/4", "5/4", "6/4", "2/2", "3/2",
                         "6/8", "9/8", "12/8", "7/8"]
_SCORE_TONICS = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A",
                 "A#", "B")
_SCORE_MAJOR_FIFTHS = (0, 7, 2, -3, 4, -1, 6, 1, -4, 3, -2, 5)
_SCORE_MODE_SHIFT = {"Major": 0, "Minor": 3, "Dorian": -2, "Phrygian": -4,
                     "Lydian": 7, "Mixolydian": 5, "Pentatonic major": 0,
                     "Pentatonic minor": 3, "Blues": 3}


def time_signature_steps(text):
    """Read a time signature like '3/4': beats, beat type and steps per bar.

    One step is an eighth note, so a 4/4 bar holds 8 steps and a 3/4 bar 6.
    """
    beats, beat_type = 4, 4
    try:
        left, right = str(text or "").split("/", 1)
        beats, beat_type = int(left), int(right)
    except (ValueError, AttributeError):
        beats, beat_type = 4, 4
    beats = max(1, min(16, beats))
    beat_type = max(1, min(16, beat_type))
    steps = max(1, beats * STEPS_PER_BAR // beat_type)
    return beats, beat_type, steps


def key_signature_fifths(key_name, scale_name):
    """How many sharps (more than 0) or flats (less than 0) the key needs."""
    name = str(key_name or "C")
    if name not in _SCORE_TONICS:
        name = "C"
    tonic = _SCORE_TONICS.index(name)
    shift = _SCORE_MODE_SHIFT.get(str(scale_name or "Major"), 0)
    return _SCORE_MAJOR_FIFTHS[(tonic + shift) % 12]


def meter_info(raw):
    """Read a meter as its time text, beats, beat type and steps."""
    if isinstance(raw, (tuple, list)) and len(raw) >= 2:
        raw = "%d/%d" % (int(raw[0]), int(raw[1]))
    beats, beat_type, steps = time_signature_steps(raw)
    return {"time": "%d/%d" % (beats, beat_type), "beats": beats,
            "beat_type": beat_type, "steps": max(1, int(steps)),
            "beat_steps": max(1, STEPS_PER_BAR // beat_type)}


def meter_bar_spans(bars, base_time="4/4", meter_map=None):
    """Bar spans with their start step, length and time signature.

    A meter_map entry may use "step" for any step, or "bar" for the
    first step of that bar. A change inside a bar ends that bar early.
    """
    bars = max(1, min(512, int(bars or 2)))
    base = meter_info(base_time)
    step_changes = {0: base}
    bar_changes = {}
    for item in meter_map or []:
        try:
            if isinstance(item, dict):
                raw = (item.get("time") or item.get("time_signature")
                       or item.get("meter") or item.get("value"))
                if raw is None:
                    continue
                info = meter_info(raw)
                if "step" in item:
                    step_changes[max(0, int(item["step"]))] = info
                elif "bar" in item:
                    bar_changes[max(1, int(item["bar"]))] = info
            elif isinstance(item, (tuple, list)) and len(item) >= 2:
                bar_changes[max(1, int(item[0]))] = meter_info(item[1])
        except (TypeError, ValueError, IndexError):
            continue
    spans = []
    active = step_changes[0]
    step = 0
    bar_number = 1
    keys = sorted(key for key in step_changes if key > 0)
    key_index = 0
    while len(spans) < bars:
        if bar_number in bar_changes:
            active = bar_changes[bar_number]
        while key_index < len(keys) and keys[key_index] <= step:
            active = step_changes[keys[key_index]]
            key_index += 1
        natural_end = step + active["steps"]
        next_change = keys[key_index] if key_index < len(keys) else None
        if next_change is not None and next_change < natural_end:
            length = max(1, next_change - step)
            partial = True
        else:
            length = active["steps"]
            partial = False
        spans.append({"bar": bar_number, "start": step, "steps": length,
                      "time": active["time"], "beats": active["beats"],
                      "beat_type": active["beat_type"],
                      "meter_steps": active["steps"],
                      "beat_steps": active["beat_steps"],
                      "partial": partial})
        step += length
        bar_number += 1
    return spans


def score_options(spec, options=None):
    """Read the Music Score options and fill the missing ones with defaults."""
    opts = dict(options or {})
    spec = spec or {}
    time_raw = (opts.get("time") or spec.get("time")
                or spec.get("time_signature") or spec.get("meter") or "4/4")
    beats, beat_type, steps = time_signature_steps(time_raw)
    title = opts.get("title")
    title = SCORE_TITLE if title is None else str(title).strip()
    if not title:
        title = SCORE_TITLE
    clef = str(opts.get("clef") or "auto")
    if clef not in ("auto", "treble", "bass"):
        clef = "auto"
    try:
        per_row = int(opts.get("per_row") or 0)
    except (TypeError, ValueError):
        per_row = 0
    if not 2 <= per_row <= 12:
        per_row = 0
    try:
        transpose = int(opts.get("transpose") or 0)
    except (TypeError, ValueError):
        transpose = 0
    transpose = max(-24, min(24, transpose))
    key_name = str(spec.get("key") or "C")
    scale_name = str(spec.get("scale") or "Major")
    fifths = 0 if scale_name == "Off" else key_signature_fifths(
        key_name, scale_name)
    spans = meter_bar_spans(1, "%d/%d" % (beats, beat_type),
                            spec.get("meter_map") or [])
    return {"time": "%d/%d" % (beats, beat_type), "beats": beats,
            "beat_type": beat_type, "steps": steps,
            "meter_map": list(spec.get("meter_map") or []),
            "bar_steps": spans[0]["steps"],
            "title": title,
            "composer": str(opts.get("composer") or "").strip(),
            "clef": clef, "per_row": per_row, "transpose": transpose,
            "key_sig": bool(opts.get("key_sig", True)),
            "bar_numbers": bool(opts.get("bar_numbers", True)),
            "note_names": bool(opts.get("note_names", False)),
            "key": key_name, "scale": scale_name, "fifths": fifths}


def _xml_item_step(item, spans):
    """Step of a map entry that uses a step or a 1-based bar."""
    try:
        if isinstance(item, dict):
            if "step" in item:
                return max(0, int(item["step"]))
            if "bar" in item:
                bar = max(1, int(item["bar"]))
                for span in spans:
                    if span["bar"] == bar:
                        return span["start"]
                if spans:
                    return spans[-1]["start"] + spans[-1]["steps"]
    except (TypeError, ValueError):
        pass
    return None


def _musicxml_tempo_events(spec, spans):
    """Sorted (step, bpm) tempo events, with ramps expanded per step."""
    try:
        base = max(30.0, min(320.0, float(spec.get("bpm") or 120)))
    except (TypeError, ValueError):
        base = 120.0
    points = {0: [base, False]}
    for item in spec.get("tempo_map") or []:
        step = _xml_item_step(item, spans)
        try:
            if isinstance(item, dict):
                bpm = float(item.get("bpm", base))
                ramp = bool(item.get("ramp"))
            else:
                bpm = float(item[1])
                ramp = False
        except (TypeError, ValueError, IndexError):
            continue
        if step is None:
            continue
        points[step] = [max(30.0, min(320.0, bpm)), ramp]
    out = [(0, points[0][0])]
    prev_step, prev_bpm = 0, points[0][0]
    for step in sorted(points):
        if step <= 0:
            continue
        bpm, ramp = points[step]
        if ramp and step > prev_step:
            for index in range(prev_step + 1, step + 1):
                frac = float(index - prev_step) / float(step - prev_step)
                out.append((index, prev_bpm + (bpm - prev_bpm) * frac))
        else:
            out.append((step, bpm))
        prev_step, prev_bpm = step, bpm
    return out


def _musicxml_key_map(spec, opts, spans):
    """Step -> fifths key signatures, including the base key at step 0."""
    base = opts["fifths"] if opts.get("key_sig", True) else 0
    changes = {0: base}
    for item in spec.get("key_map") or []:
        step = _xml_item_step(item, spans)
        if step is None:
            continue
        try:
            if isinstance(item, dict):
                key_name = str(item.get("key") or opts.get("key") or "C")
                scale_name = str(item.get("scale") or item.get("mode")
                                 or opts.get("scale") or "Major")
            elif isinstance(item, (tuple, list)) and len(item) >= 3:
                key_name = str(item[1] or "C")
                scale_name = str(item[2] or "Major")
            else:
                continue
        except (TypeError, ValueError, IndexError):
            continue
        fifths = (0 if scale_name == "Off"
                  or not opts.get("key_sig", True)
                  else key_signature_fifths(key_name, scale_name))
        changes[step] = fifths
    return changes


def musicxml_text(spec, title=None, options=None):
    """The notes of a Music Studio spec as a MusicXML partwise score.

    The options (time signature, key signature, title, composer, clef and
    transpose) are the same ones the Music Score page uses. Meter, key and
    tempo changes in the song are written as score events too.
    """
    opts = score_options(spec, options)
    if title is not None and not (options or {}).get("title"):
        wanted = str(title).strip()
        if wanted:
            opts["title"] = wanted
    shift = opts["transpose"]
    parts = []
    last_step = 0
    for entry in spec.get("tracks") or []:
        name = str(entry.get("name") or entry.get("instrument") or "Track")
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
            if shift:
                notes = [(step, max(0, min(127, midi + shift)), length)
                         for step, midi, length in notes]
            for step, _midi, length in notes:
                last_step = max(last_step, step + length)
            parts.append({"name": name, "notes": notes, "hits": [],
                          "drum": False})
        elif hits:
            for step, _piece in hits:
                last_step = max(last_step, step + 1)
            parts.append({"name": name, "notes": [], "hits": hits,
                          "drum": True})
    bars = max(1, int(spec.get("bars") or 1))
    spans = meter_bar_spans(bars, opts["time"],
                            spec.get("meter_map") or [])
    while (bars < 512 and spans
           and spans[-1]["start"] + spans[-1]["steps"] < last_step):
        bars += 1
        spans = meter_bar_spans(bars, opts["time"],
                                spec.get("meter_map") or [])
    bars = len(spans)
    key_steps = _musicxml_key_map(spec, opts, spans)
    tempo_events = _musicxml_tempo_events(spec, spans)
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 3.1 '
           'Partwise//EN" "http://www.musicxml.org/dtds/partwise.dtd">',
           '<score-partwise version="3.1">',
           '<work><work-title>%s</work-title></work>' % escape(opts["title"]),
           '<identification>'
           + ('<creator type="composer">%s</creator>' %
              escape(opts["composer"]) if opts["composer"] else "")
           + '<encoding><software>OmniPixel Studio</software>'
           '</encoding></identification>',
           '<part-list>']
    for index, part in enumerate(parts, 1):
        pid = "P%d" % index
        bits = ['<score-part id="%s"><part-name>%s</part-name>' % (
            pid, escape(part["name"]))]
        if part["drum"]:
            bits.append(
                '<score-instrument id="%s-I1"><instrument-name>%s'
                '</instrument-name></score-instrument>'
                '<midi-instrument id="%s-I1"><midi-channel>10</midi-channel>'
                '<midi-program>1</midi-program></midi-instrument>' % (
                    pid, escape(part["name"]), pid))
        bits.append("</score-part>")
        out.append("".join(bits))
    out.append("</part-list>")
    for index, part in enumerate(parts, 1):
        pid = "P%d" % index
        out.append('<part id="%s">' % pid)
        if part["drum"]:
            clef = "<clef><sign>percussion</sign><line>2</line></clef>"
        elif opts["clef"] == "bass":
            clef = "<clef><sign>F</sign><line>4</line></clef>"
        elif opts["clef"] == "treble":
            clef = "<clef><sign>G</sign><line>2</line></clef>"
        else:
            pitches = [midi for _step, midi, _length in part["notes"]]
            average = sum(pitches) / float(len(pitches))
            if average < 60:
                clef = "<clef><sign>F</sign><line>4</line></clef>"
            else:
                clef = "<clef><sign>G</sign><line>2</line></clef>"
        prev_key = key_steps.get(0, 0)
        for bar in range(bars):
            span = spans[bar]
            bar_start = span["start"]
            bar_end = bar_start + span["steps"]
            measure_len = span["steps"]
            out.append('<measure number="%d">' % (bar + 1))
            time_text = span["time"]
            beats, beat_type, _unused_steps = time_signature_steps(time_text)
            time_changed = (bar > 0
                            and span["time"] != spans[bar - 1]["time"])
            key_changed = (bar > 0 and bar_start in key_steps
                           and key_steps[bar_start] != prev_key)
            if bar == 0:
                out.append(
                    '<attributes><divisions>2</divisions><key><fifths>%d'
                    '</fifths></key><time><beats>%d</beats><beat-type>%d'
                    '</beat-type></time>%s</attributes>'
                    % (prev_key, beats, beat_type, clef))
            elif time_changed or key_changed:
                bits = []
                if key_changed:
                    bits.append('<key><fifths>%d</fifths></key>'
                                % key_steps[bar_start])
                if time_changed:
                    bits.append('<time><beats>%d</beats><beat-type>%d'
                                '</beat-type></time>' % (beats, beat_type))
                out.append('<attributes>%s</attributes>' % "".join(bits))
            active_key = key_steps.get(bar_start, prev_key)
            mid_key_changes = []
            for key_step in sorted(key_steps):
                if bar_start < key_step < bar_end:
                    if key_steps[key_step] != active_key:
                        mid_key_changes.append(
                            (key_step, key_steps[key_step]))
                        active_key = key_steps[key_step]
            prev_key = active_key
            if index == 1:
                for tempo_step, tempo_value in tempo_events:
                    if not bar_start <= tempo_step < bar_end:
                        continue
                    offset = tempo_step - bar_start
                    pretty = ("%d" % int(round(tempo_value))
                              if abs(tempo_value - round(tempo_value)) < 0.005
                              else ("%.2f" % tempo_value).rstrip("0").rstrip("."))
                    out.append(
                        '<direction placement="above"><direction-type>'
                        '<metronome><beat-unit>quarter</beat-unit>'
                        '<per-minute>%d</per-minute></metronome>'
                        '</direction-type>%s<sound tempo="%s"/></direction>'
                        % (int(round(tempo_value)),
                           '<offset>%d</offset>' % offset if offset > 0 else "",
                           pretty))
            events = []
            if part["drum"]:
                for step, piece in part["hits"]:
                    if bar_start <= step < bar_end:
                        events.append((step - bar_start, piece, 1))
            else:
                for step, midi, length in part["notes"]:
                    start = max(step, bar_start)
                    end = min(step + length, bar_end)
                    if start < end:
                        events.append((start - bar_start, midi, end - start))
            voices = _musicxml_voices(events)
            if not voices:
                cursor = 0
                for change_step, change_fifths in mid_key_changes:
                    if change_step > cursor:
                        out.append(
                            '<note><rest/><duration>%d</duration></note>'
                            % (change_step - cursor))
                        cursor = change_step
                    out.append(
                        '<attributes><key><fifths>%d</fifths></key>'
                        '</attributes>' % change_fifths)
                if cursor < measure_len:
                    out.append(
                        '<note><rest/><duration>%d</duration></note>'
                        % (measure_len - cursor))
            for voice_index, voice in enumerate(voices):
                voice_number = voice_index + 1
                changes = mid_key_changes if voice_index == 0 else []
                pending = [item[0] for item in changes]
                change_at = dict(changes)
                change_index = 0
                cursor = 0
                if changes:
                    items = []
                    for start, length, keys in voice:
                        cuts = [item for item in pending
                                if start < item < start + length]
                        points = [start] + cuts + [start + length]
                        for point_index in range(len(points) - 1):
                            items.append((
                                points[point_index],
                                points[point_index + 1]
                                - points[point_index],
                                keys, point_index > 0,
                                point_index < len(points) - 2))
                else:
                    items = [(start, length, keys, False, False)
                             for start, length, keys in voice]
                for start, length, keys, tie_stop, tie_start in items:
                    while (change_index < len(pending)
                           and pending[change_index] <= start):
                        change_step = pending[change_index]
                        if change_step > cursor:
                            out.append(
                                '<forward><duration>%d</duration></forward>'
                                % (change_step - cursor))
                            cursor = change_step
                        out.append(
                            '<attributes><key><fifths>%d</fifths></key>'
                            '</attributes>' % change_at[change_step])
                        change_index += 1
                    if start > cursor:
                        out.append('<forward><duration>%d</duration></forward>'
                                   % (start - cursor))
                        cursor = start
                    for key_index, key in enumerate(keys):
                        out.append(_musicxml_note(
                            key, length, voice_number,
                            chord=(key_index > 0), drum=part["drum"],
                            instrument=(pid + "-I1") if part["drum"] else "",
                            tie_stop=tie_stop, tie_start=tie_start))
                    cursor = start + length
                while change_index < len(pending):
                    change_step = pending[change_index]
                    if change_step > cursor:
                        out.append(
                            '<forward><duration>%d</duration></forward>'
                            % (change_step - cursor))
                        cursor = change_step
                    out.append(
                        '<attributes><key><fifths>%d</fifths></key>'
                        '</attributes>' % change_at[change_step])
                    change_index += 1
                if cursor < measure_len:
                    out.append('<forward><duration>%d</duration></forward>'
                               % (measure_len - cursor))
                if voice_index < len(voices) - 1:
                    out.append('<backup><duration>%d</duration></backup>'
                               % measure_len)
            out.append("</measure>")
        out.append("</part>")
    out.append("</score-partwise>")
    return "\n".join(out) + "\n"


def write_musicxml(path, spec, title=None, options=None):
    """Write a MusicXML file that other score programs can open."""
    text = musicxml_text(spec, title, options)
    _atomic_write_text(path, text, encoding="utf-8")
    return len(text.encode("utf-8"))


# ---------------------------------------------------------------------------
# Samples: SoundFont 2 and SFZ
# ---------------------------------------------------------------------------
def _read_sample_file(path):
    """Read a WAV sample as (mono float32, rate)."""
    with open(path, "rb") as handle:
        data = handle.read()
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise RuntimeError("This sample is not a WAV file: %s" % path)
    pos = 12
    fmt = None
    raw = b""
    while pos + 8 <= len(data):
        chunk = data[pos:pos + 4]
        size = int.from_bytes(data[pos + 4:pos + 8], "little")
        body = data[pos + 8:pos + 8 + size]
        if chunk == b"fmt ":
            fmt = body
        elif chunk == b"data":
            raw = body
        pos += 8 + size + (size & 1)
    if fmt is None or not raw:
        raise RuntimeError("This sample has no sound data: %s" % path)
    tag, channels, rate, _brate, _align, bits = struct.unpack("<HHIIHH", fmt[:16])
    channels = max(1, channels)
    if tag == 3 and bits == 32:
        values = np.frombuffer(raw, "<f4").astype(np.float32)
    elif bits == 16:
        values = np.frombuffer(raw, "<i2").astype(np.float32) / 32768.0
    elif bits == 24:
        bytes3 = np.frombuffer(raw[:len(raw) // 3 * 3], np.uint8).reshape(-1, 3)
        value = (bytes3[:, 0].astype(np.int32) |
                 (bytes3[:, 1].astype(np.int32) << 8) |
                 (bytes3[:, 2].astype(np.int32) << 16))
        value = np.where(value >= (1 << 23), value - (1 << 24), value)
        values = value.astype(np.float32) / float(1 << 23)
    elif bits == 8:
        values = (np.frombuffer(raw, np.uint8).astype(np.float32) - 128.0) / 128.0
    elif bits == 32:
        values = np.frombuffer(raw, "<i4").astype(np.float32) / 2147483648.0
    else:
        raise RuntimeError("This sample size is not supported: %d bits" % bits)
    values = values.reshape(-1, channels).mean(axis=1).astype(np.float32)
    return values, int(rate)


def _sf_seconds(timecents, longest=20.0):
    """A SoundFont time in seconds, from a timecents value."""
    tc = max(-12000.0, float(timecents))
    return max(0.0005, min(float(longest), 2.0 ** (tc / 1200.0)))


def _sf2_mod_value(source, velocity, key):
    """The output (-1 to 1) of one SoundFont modulator source."""
    source = int(source) & 0xFFFF
    index = source & 0x7F
    is_cc = (source >> 7) & 1
    direction = (source >> 8) & 1
    polarity = (source >> 9) & 1
    curve = (source >> 10) & 0x3F
    if curve not in (0, 1, 2, 3):
        return None
    if is_cc:
        if index in (7, 11):
            value = 127.0
        elif index == 10:
            value = 64.0
        else:
            value = 0.0
        span = 127.0
    elif index == 0:
        value, span = 1.0, 1.0
    elif index == 2:
        value, span = float(velocity), 127.0
    elif index == 3:
        value, span = float(key), 127.0
    elif index in (10, 13, 14):
        value, span = 0.0, 127.0
    else:
        return None
    x = max(0.0, min(1.0, value / span))
    # The direction bit comes before the curve. The default velocity to
    # attenuation modulator (0x0502: concave, negative) then gives 2.34 dB
    # less at velocity 111 than at 127, as the SoundFont 2 test asks.
    if direction:
        x = 1.0 - x
    if curve == 1:
        # Concave: 0 dB at 0 and 96 dB (the SoundFont peak attenuation)
        # at 1. A plain square curve made notes at velocity 110 too quiet.
        if x >= 1.0:
            x = 1.0
        else:
            x = max(0.0, min(1.0, -(40.0 / 96.0) * math.log10(1.0 - x)))
    elif curve == 2:
        # Convex: the concave curve with the start and end reversed.
        if x <= 0.0:
            x = 0.0
        elif x >= 1.0:
            x = 1.0
        else:
            x = 1.0 - max(0.0, min(1.0, -(40.0 / 96.0) * math.log10(x)))
    elif curve == 3:
        x = 0.0 if x < 0.5 else 1.0
    if polarity:
        return 2.0 * x - 1.0
    return x


def _sf2_mod_offsets(mods, velocity, key):
    """What each modulator of a zone adds to its generators for a note."""
    offsets = {}
    for source, dest, amount, amount_source, transform in mods or ():
        if not amount or dest & 0x8000:
            continue
        if transform not in (0, 2):
            continue
        primary = _sf2_mod_value(source, velocity, key)
        if primary is None or primary == 0.0:
            continue
        if int(amount_source) & 0xFFFF == 0:
            second = 1.0
        else:
            second = _sf2_mod_value(amount_source, velocity, key)
            if second is None:
                continue
        value = float(amount) * primary * second
        if transform == 2:
            value = abs(value)
        dest = int(dest) & 0x7FFF
        offsets[dest] = offsets.get(dest, 0.0) + value
    return offsets


def _sf2_zone_modulators(inst_mods, preset_mods):
    """Mix the instrument modulators, the preset modulators and defaults."""
    mods = {(0x0502, 48, 0): [960.0, 0],
            (0x0102, 8, 0): [-2400.0, 0]}
    for group, add in ((inst_mods, False), (preset_mods, True)):
        for source, dest, amount, amount_source, transform in group or ():
            if dest & 0x8000 or transform not in (0, 2):
                continue
            key = (int(source) & 0xFFFF, int(dest) & 0x7FFF,
                   int(amount_source) & 0xFFFF)
            if add:
                if key in mods:
                    mods[key][0] += float(amount)
                else:
                    mods[key] = [float(amount), transform]
            elif key in mods:
                mods[key][0] = float(amount)
            else:
                mods[key] = [float(amount), transform]
    return [(key[0], key[1], value[0], key[2], value[1])
            for key, value in mods.items() if value[0] != 0.0]


def _sf2_triangle(count, rate, delay, freq):
    """The modulation LFO: silence until the delay, then a triangle wave."""
    t = np.arange(int(count), dtype=np.float64) / float(rate)
    x = t - max(0.0, float(delay))
    phase = np.mod(x * max(0.01, min(200.0, float(freq))), 1.0)
    tri = np.where(phase < 0.25, phase * 4.0,
                   np.where(phase < 0.75, 2.0 - phase * 4.0,
                            phase * 4.0 - 4.0))
    return np.where(x >= 0.0, tri, 0.0).astype(np.float32)


def _sf2_lowpass_magnitude(freqs, cutoff_hz, rate, q):
    """The size of a 2-pole resonant low pass at each frequency."""
    fc = np.clip(np.asarray(cutoff_hz, np.float64), 20.0, 19000.0)
    w0 = 2.0 * np.pi * fc / float(rate)
    qq = max(0.5, min(24.0, float(q)))
    alpha = np.sin(w0) / (2.0 * qq)
    cos_w = np.cos(w0)
    b0 = (1.0 - cos_w) * 0.5
    b1 = 1.0 - cos_w
    a0 = 1.0 + alpha
    a1 = -2.0 * cos_w
    a2 = 1.0 - alpha
    z = np.exp(-1j * 2.0 * np.pi * np.asarray(freqs, np.float64) /
               float(rate))
    top = b0 + b1 * z + b0 * z * z
    bottom = a0 + a1 * z + a2 * z * z
    return np.abs(top / bottom).astype(np.float32)


def _sf2_filter_voice(voice, rate, cutoff_cents, q):
    """Apply the SoundFont low pass, with a moving cutoff if it changes."""
    n = len(voice)
    if n == 0:
        return voice
    cutoff_cents = np.asarray(cutoff_cents, dtype=np.float64)
    if cutoff_cents.ndim == 0:
        cc = max(1500.0, min(13500.0, float(cutoff_cents)))
        if cc >= 13450.0 and q <= 0.5:
            return voice
        size = 1 << max(10, int(np.ceil(np.log2(max(2, n + 256)))))
        spectrum = np.fft.rfft(voice, size)
        freqs = np.fft.rfftfreq(size, 1.0 / float(rate))
        fc = 8.176 * 2.0 ** (cc / 1200.0)
        spectrum *= _sf2_lowpass_magnitude(freqs, fc, rate, q)
        return np.fft.irfft(spectrum, size)[:n].astype(np.float32)
    if (float(cutoff_cents.min()) >= 13450.0 and q <= 0.5):
        return voice
    size, hop = 1024, 256
    window = (0.5 - 0.5 * np.cos(2.0 * np.pi * np.arange(size) /
                                size)).astype(np.float32)
    padded = np.zeros(n + 2 * size, np.float32)
    padded[size:size + n] = voice
    frames_count = int(np.ceil((n + size) / float(hop)))
    need = (frames_count - 1) * hop + size
    if len(padded) < need:
        padded = np.pad(padded, (0, need - len(padded)))
    starts = np.arange(frames_count) * hop
    frames = padded[starts[:, None] + np.arange(size)[None, :]] * window
    spectrum = np.fft.rfft(frames, axis=1)
    centers = starts - size + size / 2.0
    cc = np.interp(centers, np.arange(n), cutoff_cents) if n > 1 else \
        np.full(frames_count, float(cutoff_cents[0]))
    cc = np.clip(cc, 1500.0, 13500.0)
    fc = 8.176 * 2.0 ** (cc / 1200.0)
    freqs = np.fft.rfftfreq(size, 1.0 / float(rate))[None, :]
    response = _sf2_lowpass_magnitude(freqs, fc[:, None], rate, q)
    frames = np.fft.irfft(spectrum * response, size, axis=1) * window
    out = np.zeros(need, np.float64)
    for index in range(frames_count):
        out[starts[index]:starts[index] + size] += frames[index]
    out /= 1.5
    return out[size:size + n].astype(np.float32)


class SampleBank:
    """A set of sampled notes: SoundFont presets or SFZ regions."""

    def __init__(self, label, zones, presets=None, bank=0, program=0):
        self.label = label
        self.zones = list(zones)
        self.presets = presets or {}
        self.bank = int(bank)
        self.program = int(program)

    def zones_for(self, midi, velocity=None):
        """All zones that sound for this key and velocity."""
        midi = int(midi)
        if not self.zones:
            return []
        matches = [zone for zone in self.zones
                   if zone["low"] <= midi <= zone["high"]]
        if not matches:
            # A key outside every range gets the nearest range, not the
            # first zone in the file (which could be any instrument).
            def key_gap(zone):
                if midi < zone["low"]:
                    return zone["low"] - midi
                if midi > zone["high"]:
                    return midi - zone["high"]
                return 0
            matches = [min(self.zones, key=key_gap)]
        if velocity is not None:
            level = int(round(max(0.0, min(1.0, float(velocity))) * 127.0))
            chosen = [zone for zone in matches
                      if zone.get("vel_low", 0) <= level <=
                      zone.get("vel_high", 127)]
            if chosen:
                return chosen
            # No layer covers this touch: use the nearest layer, not all
            # the layers at once.
            def vel_gap(zone):
                low = zone.get("vel_low", 0)
                high = zone.get("vel_high", 127)
                if level < low:
                    return low - level
                if level > high:
                    return level - high
                return 0
            return [min(matches, key=vel_gap)]
        return matches

    def zone_for(self, midi, velocity=None):
        zones = self.zones_for(midi, velocity)
        return zones[0] if zones else None

    def release_time(self, midi, velocity=1.0):
        """Seconds a note rings after key up, or None for a plain sample."""
        releases = []
        for zone in self.zones_for(midi, velocity):
            if zone.get("envelope"):
                releases.append(_sf_seconds(zone.get("vol_release", -12000),
                                            6.0))
        return max(releases) if releases else None

    def _envelope(self, zone, midi, count, rate, hold, offsets=None):
        """The SoundFont volume envelope of one note, as gain per sample."""
        if not zone.get("envelope"):
            return None
        offsets = offsets or {}
        key = int(midi)
        delay = _sf_seconds(zone.get("vol_delay", -12000) + offsets.get(33, 0.0))
        attack = _sf_seconds(zone.get("vol_attack", -12000) +
                             offsets.get(34, 0.0))
        hold_time = _sf_seconds(
            zone.get("vol_hold", -12000) + offsets.get(35, 0.0) +
            (zone.get("key_hold", 0) + offsets.get(39, 0.0)) * (60 - key))
        decay = _sf_seconds(
            zone.get("vol_decay", -12000) + offsets.get(36, 0.0) +
            (zone.get("key_decay", 0) + offsets.get(40, 0.0)) * (60 - key))
        sustain = max(0.0, min(1440.0, float(zone.get("vol_sustain", 0)) +
                               offsets.get(37, 0.0)))
        release = _sf_seconds(zone.get("vol_release", -12000) +
                              offsets.get(38, 0.0))
        t = np.arange(count, dtype=np.float64) / float(rate)
        gain = np.ones(count, np.float64)
        attack_end = delay + attack
        hold_end = attack_end + hold_time
        gain[t < delay] = 0.0
        rise = (t >= delay) & (t < attack_end)
        gain[rise] = (t[rise] - delay) / max(attack, 1e-6)
        # The decay falls at 1000 centibels per decay time, towards the
        # sustain level. It is a straight line in decibels.
        fall = t >= hold_end
        if sustain > 0.0:
            atten = np.minimum(sustain, (t[fall] - hold_end) *
                               (1000.0 / max(decay, 1e-6)))
            gain[fall] = 10.0 ** (-atten / 200.0)
        if hold is not None:
            keyup = max(0, min(count, int(hold)))
            if keyup < count:
                level = float(gain[keyup - 1]) if keyup > 0 else 1.0
                start_cb = (960.0 if level <= 1e-5 else
                            min(960.0, -200.0 * float(np.log10(level))))
                ramp = (np.arange(count - keyup, dtype=np.float64) /
                        float(rate)) * (1000.0 / max(release, 1e-6))
                atten = np.minimum(960.0, start_cb + ramp)
                gain[keyup:] = 10.0 ** (-atten / 200.0)
        return gain.astype(np.float32)

    def _mod_envelope(self, zone, midi, count, rate, hold, offsets):
        """The SoundFont modulation envelope (for filter and pitch)."""
        key = int(midi)
        delay = _sf_seconds(zone.get("mod_delay", -12000) + offsets.get(25, 0.0))
        attack = _sf_seconds(zone.get("mod_attack", -12000) +
                             offsets.get(26, 0.0))
        hold_time = _sf_seconds(
            zone.get("mod_hold", -12000) + offsets.get(27, 0.0) +
            (zone.get("mod_key_hold", 0) + offsets.get(31, 0.0)) * (60 - key))
        decay = _sf_seconds(
            zone.get("mod_decay", -12000) + offsets.get(28, 0.0) +
            (zone.get("mod_key_decay", 0) + offsets.get(32, 0.0)) * (60 - key))
        sustain = max(0.0, min(1000.0, float(zone.get("mod_sustain", 0)) +
                               offsets.get(29, 0.0)))
        release = _sf_seconds(zone.get("mod_release", -12000) +
                              offsets.get(30, 0.0))
        level_end = 1.0 - sustain / 1000.0
        t = np.arange(count, dtype=np.float64) / float(rate)
        level = np.zeros(count, np.float64)
        rise_end = delay + attack
        hold_end = rise_end + hold_time
        rise = (t >= delay) & (t < rise_end)
        level[rise] = (t[rise] - delay) / max(attack, 1e-6)
        level[(t >= rise_end) & (t < hold_end)] = 1.0
        fall = t >= hold_end
        part = np.clip((t[fall] - hold_end) / max(decay, 1e-6), 0.0, 1.0)
        level[fall] = 1.0 + (level_end - 1.0) * part
        if hold is not None:
            keyup = max(0, min(count, int(hold)))
            if keyup < count:
                start = float(level[keyup - 1]) if keyup > 0 else 0.0
                ramp = np.clip(
                    np.arange(count - keyup, dtype=np.float64) /
                    max(1.0, release * float(rate)), 0.0, 1.0)
                level[keyup:] = start * (1.0 - ramp)
        return level.astype(np.float32)

    def _note_zone(self, zone, midi, count, rate, velocity, hold):
        """One zone of one note, as mono float32 samples and its offsets."""
        sample = zone.get("sample")
        if sample is None or not len(sample):
            return None
        key = int(midi)
        offsets = (_sf2_mod_offsets(zone.get("mods"), float(velocity) * 127.0,
                                    key) if zone.get("mods") else {})
        root = float(zone.get("root", 60))
        scale = float(zone.get("scale_tuning", 100)) + offsets.get(56, 0.0)
        tune = float(zone.get("tune", 0.0))
        base_ratio = (2.0 ** ((key - root) * scale / 1200.0 + tune / 1200.0) *
                      float(zone.get("rate", rate)) / float(rate))
        mod_env_filter = (float(zone.get("mod_env_to_filter", 0.0)) +
                          offsets.get(11, 0.0))
        mod_lfo_filter = (float(zone.get("mod_lfo_to_filter", 0.0)) +
                          offsets.get(10, 0.0))
        mod_env_pitch = (float(zone.get("mod_env_to_pitch", 0.0)) +
                         offsets.get(7, 0.0))
        mod_lfo_pitch = (float(zone.get("mod_lfo_to_pitch", 0.0)) +
                         offsets.get(5, 0.0))
        vib_pitch = (float(zone.get("vib_lfo_to_pitch", 0.0)) +
                     offsets.get(6, 0.0))
        mod_lfo_vol = (float(zone.get("mod_lfo_to_vol", 0.0)) +
                       offsets.get(13, 0.0))
        need_env = abs(mod_env_filter) > 1e-6 or abs(mod_env_pitch) > 1e-6
        mod_env = (self._mod_envelope(zone, midi, count, rate, hold, offsets)
                   if need_env else None)
        lfo_freq = 8.176 * 2.0 ** (
            max(-16000.0, min(4500.0, float(zone.get("lfo_freq", 0)) +
                              offsets.get(22, 0.0))) / 1200.0)
        vib_freq = 8.176 * 2.0 ** (
            max(-16000.0, min(4500.0, float(zone.get("vib_freq", 0)) +
                              offsets.get(24, 0.0))) / 1200.0)
        lfo = (_sf2_triangle(count, rate,
                             _sf_seconds(zone.get("lfo_delay", -12000) +
                                         offsets.get(21, 0.0)), lfo_freq)
               if (mod_lfo_filter or mod_lfo_pitch or mod_lfo_vol) else None)
        vib = (_sf2_triangle(count, rate,
                             _sf_seconds(zone.get("vib_delay", -12000) +
                                         offsets.get(23, 0.0)), vib_freq)
               if vib_pitch else None)
        pitch_cents = None
        if mod_env is not None and mod_env_pitch:
            pitch_cents = mod_env * mod_env_pitch
        if lfo is not None and mod_lfo_pitch:
            part = lfo * mod_lfo_pitch
            pitch_cents = part if pitch_cents is None else pitch_cents + part
        if vib is not None and vib_pitch:
            part = vib * vib_pitch
            pitch_cents = part if pitch_cents is None else pitch_cents + part
        start = int(zone.get("start", 0))
        end = int(zone.get("end", len(sample)))
        end = max(start + 2, min(len(sample), end))
        loop_start = int(zone.get("loop_start", start))
        loop_end = int(zone.get("loop_end", 0))
        loop = bool(zone.get("loop")) and loop_end - loop_start > 4
        loop_start = max(start, min(end - 2, loop_start))
        loop_end = max(loop_start + 2, min(end, loop_end))
        if pitch_cents is None or float(np.max(np.abs(pitch_cents))) < 0.05:
            index = start + np.arange(count, dtype=np.float64) * base_ratio
        else:
            steps = base_ratio * (2.0 ** (pitch_cents.astype(np.float64) /
                                         1200.0))
            index = start + np.concatenate(
                ([0.0], np.cumsum(steps[:-1], dtype=np.float64)))
        played = np.ones(count, bool)
        if loop:
            # Play the attack first, then go round the loop at its end.
            loop_length = loop_end - loop_start
            wrapped = loop_start + np.mod(index - loop_start, loop_length)
            index = np.where(index < loop_start, index, wrapped)
        else:
            played = index < end - 1
            index = np.minimum(index, end - 1)
        low = np.clip(index.astype(np.int64), 0, len(sample) - 1)
        high = np.clip(low + 1, 0, len(sample) - 1)
        frac = (index - low).astype(np.float32)
        values = sample[low] * (1.0 - frac) + sample[high] * frac
        if not loop:
            values = np.where(played, values, 0.0)
        values = values.astype(np.float32)
        filter_fc = (float(zone.get("filter_fc", 13500.0)) + offsets.get(8, 0.0))
        filter_q = max(0.0, float(zone.get("filter_q", 0.0)) +
                       offsets.get(9, 0.0))
        if not (filter_fc >= 13450.0 and mod_env_filter == 0.0 and
                mod_lfo_filter == 0.0 and filter_q <= 0.5):
            cutoff = filter_fc
            varying = False
            if mod_env is not None and mod_env_filter:
                cutoff = filter_fc + mod_env * mod_env_filter
                varying = True
            if lfo is not None and mod_lfo_filter:
                part = lfo * mod_lfo_filter
                cutoff = cutoff + part if varying else filter_fc + part
                varying = True
            if varying:
                cutoff = np.clip(cutoff, 1500.0, 13500.0)
                if not (float(cutoff.min()) >= 13450.0 and filter_q <= 0.5):
                    values = _sf2_filter_voice(values, rate, cutoff, filter_q)
            else:
                cc = max(1500.0, min(13500.0, float(cutoff)))
                if not (cc >= 13450.0 and filter_q <= 0.5):
                    values = _sf2_filter_voice(values, rate, cc, filter_q)
        loud = float(zone.get("gain", 1.0))
        if not zone.get("sf2"):
            loud *= float(velocity)
        else:
            loud *= 10.0 ** (-offsets.get(48, 0.0) / 200.0)
        values = values * loud
        envelope = self._envelope(zone, midi, count, rate, hold, offsets)
        if envelope is not None:
            values = values * envelope
        if lfo is not None and mod_lfo_vol:
            values = values * (10.0 ** (mod_lfo_vol * lfo / 200.0)).astype(
                np.float32)
        fade = min(count, max(1, int(rate * 0.004)))
        values[:fade] *= np.linspace(0.0, 1.0, fade, dtype=np.float32)
        tail = min(count, max(1, int(rate * 0.02)))
        values[-tail:] *= np.linspace(1.0, 0.0, tail, dtype=np.float32)
        return values.astype(np.float32), offsets

    def note(self, midi, count, rate, velocity=1.0, hold=None, stereo=False):
        """One note as float32 samples. hold is the key time in samples."""
        count = max(1, int(count))
        zones = self.zones_for(midi, velocity)
        if stereo:
            out = np.zeros((count, 2), np.float32)
        else:
            out = np.zeros(count, np.float32)
        for zone in zones:
            result = self._note_zone(zone, midi, count, rate, velocity, hold)
            if result is None:
                continue
            values, offsets = result
            if stereo:
                pan = max(-1.0, min(1.0, float(zone.get("pan", 0.0)) +
                                    offsets.get(17, 0.0) / 500.0))
                angle = (pan + 1.0) * math.pi / 4.0
                out[:, 0] += values * math.cos(angle)
                out[:, 1] += values * math.sin(angle)
            else:
                out += values
        return out


def _riff_chunks(data, start, end):
    pos = start
    while pos + 8 <= end:
        chunk = data[pos:pos + 4]
        size = int.from_bytes(data[pos + 4:pos + 8], "little")
        body = pos + 8
        yield chunk, body, size
        pos = body + size + (size & 1)


def read_soundfont(path):
    """Read a SoundFont 2 file. Returns {preset name: SampleBank}."""
    with open(path, "rb") as handle:
        data = handle.read()
    if data[:4] != b"RIFF" or data[8:12] != b"sfbk":
        raise RuntimeError("This file is not a SoundFont 2 file.")
    pdta = {}
    smpl = None
    for chunk, body, size in _riff_chunks(data, 12, len(data)):
        if chunk != b"LIST" or size < 4:
            continue
        kind = data[body:body + 4]
        inner = body + 4
        if kind == b"pdta":
            for sub, sub_body, sub_size in _riff_chunks(data, inner, body + size):
                pdta[sub] = (sub_body, sub_size)
        elif kind == b"sdta":
            for sub, sub_body, sub_size in _riff_chunks(data, inner, body + size):
                if sub == b"smpl":
                    smpl = np.frombuffer(data[sub_body:sub_body + sub_size - (sub_size % 2)],
                                         "<i2").astype(np.float32) / 32768.0
    if smpl is None or not pdta:
        raise RuntimeError("This SoundFont has no sound data.")
    tables = {}
    for table in (b"shdr", b"inst", b"ibag", b"igen", b"phdr", b"pbag",
                  b"pgen", b"imod", b"pmod"):
        at, size = pdta.get(table, (0, 0))
        if not at or not size:
            raise RuntimeError("This SoundFont is missing a table.")
        tables[table] = (at, size)

    def signed16(value):
        """A generator amount read as a signed 16-bit number."""
        value = int(value) & 0xFFFF
        return value - 65536 if value >= 32768 else value

    def key_range(gens, oper):
        packed = int(gens.get(oper, 0x7F00))
        low, high = packed & 0xFF, (packed >> 8) & 0xFF
        return min(low, high), max(low, high)

    def read_records(at, size, width):
        out = []
        for offset in range(0, size - width + 1, width):
            out.append(data[at + offset:at + offset + width])
        return out

    def read_pairs(at, size):
        pairs = []
        for offset in range(0, size - 3, 4):
            pairs.append(struct.unpack("<HH", data[at + offset:at + offset + 4]))
        return pairs

    def read_mods(at, size):
        mods = []
        for offset in range(0, size - 9, 10):
            mods.append(struct.unpack_from("<HHhHH", data, at + offset))
        return mods

    def bag_mods(bags, mods, index):
        if index < 0 or index >= len(bags):
            return []
        first = bags[index][1]
        last = bags[index + 1][1] if index + 1 < len(bags) else len(mods)
        return mods[first:last]

    def gen(values, oper, default=0):
        value = values.get(oper)
        return signed16(value) if value is not None else default

    def bag_gens(bags, gens, index):
        if index < 0 or index >= len(bags):
            return {}
        first = bags[index][0]
        last = bags[index + 1][0] if index + 1 < len(bags) else len(gens)
        values = {}
        for oper, amount in gens[first:last]:
            values[oper] = amount
        return values

    shdr_at, shdr_size = tables[b"shdr"]
    samples = []
    for record in read_records(shdr_at, shdr_size, 46):
        name = record[:20].split(b"\0")[0].decode("latin-1", "ignore")
        if not name:
            break
        start, end, loop_start, loop_end, rate, pitch, correction = struct.unpack(
            "<IIIIIBb", record[20:42])
        if end <= start:
            samples.append(None)
            continue
        samples.append({
            "start": start, "end": min(end, len(smpl)),
            "loop_start": loop_start, "loop_end": min(loop_end, len(smpl)),
            "rate": rate or 44100, "pitch": pitch,
            "correction": correction})
    if not samples:
        raise RuntimeError("This SoundFont has no samples.")

    # The global zone of an instrument or preset gives the values that every
    # zone of that instrument or preset starts from.
    inst_at, inst_size = tables[b"inst"]
    ibags = read_pairs(*tables[b"ibag"])
    igens = read_pairs(*tables[b"igen"])
    imods = read_mods(*tables[b"imod"])
    inst_bags = []
    for record in read_records(inst_at, inst_size, 22):
        name = record[:20].split(b"\0")[0].decode("latin-1", "ignore")
        if name in ("", "EOI"):
            break
        inst_bags.append(struct.unpack("<H", record[20:22])[0])
    if not inst_bags:
        raise RuntimeError("This SoundFont has no instruments.")
    zone_sets = []
    for number in range(len(inst_bags)):
        first = inst_bags[number]
        last = (inst_bags[number + 1] if number + 1 < len(inst_bags)
                else len(ibags) - 1)
        shared = {}
        shared_mods = []
        zones = []
        for bag in range(first, min(last, len(ibags) - 1)):
            values = bag_gens(ibags, igens, bag)
            zone_mods = bag_mods(ibags, imods, bag)
            if 53 not in values:
                shared.update(values)
                shared_mods.extend(zone_mods)
                continue
            merged = dict(shared)
            merged.update(values)
            inst_mods = list(shared_mods) + list(zone_mods)
            sample_id = int(merged[53])
            if not 0 <= sample_id < len(samples) or samples[sample_id] is None:
                continue
            info = samples[sample_id]
            low, high = key_range(merged, 43)
            vel_low, vel_high = key_range(merged, 44)
            root = merged.get(58)
            if root is None or root > 127:
                root = 60 if info["pitch"] >= 128 else int(info["pitch"])
            start = (info["start"] + signed16(merged.get(0, 0)) +
                     signed16(merged.get(4, 0)) * 32768)
            end = (info["end"] + signed16(merged.get(1, 0)) +
                   signed16(merged.get(12, 0)) * 32768)
            start = max(0, min(len(smpl) - 2, start))
            end = max(start + 2, min(len(smpl), end))
            loop_start = (info["loop_start"] + signed16(merged.get(2, 0)) +
                          signed16(merged.get(45, 0)) * 32768)
            loop_end = (info["loop_end"] + signed16(merged.get(3, 0)) +
                        signed16(merged.get(50, 0)) * 32768)
            loop_start = max(start, min(end - 2, loop_start))
            loop_end = max(loop_start + 2, min(end, loop_end))
            tune = (signed16(merged.get(52, 0)) +
                    signed16(merged.get(51, 0)) * 100 + info["correction"])
            atten = float(signed16(merged.get(48, 0)))
            zones.append({
                "low": low, "high": high, "vel_low": vel_low,
                "vel_high": vel_high, "root": root, "tune": tune,
                "sample": smpl, "start": start, "end": end,
                "loop_start": loop_start, "loop_end": loop_end,
                "loop": int(merged.get(54, 0)) in (1, 3),
                "rate": info["rate"], "atten": atten,
                "gain": 10.0 ** (-atten / 200.0),
                "pan": signed16(merged.get(17, 0)) / 500.0,
                "envelope": True, "sf2": True,
                "vol_delay": gen(merged, 33, -12000),
                "vol_attack": gen(merged, 34, -12000),
                "vol_hold": gen(merged, 35, -12000),
                "vol_decay": gen(merged, 36, -12000),
                "vol_sustain": max(0, min(1440, gen(merged, 37, 0))),
                "vol_release": gen(merged, 38, -12000),
                "key_hold": gen(merged, 39, 0),
                "key_decay": gen(merged, 40, 0),
                "filter_fc": gen(merged, 8, 13500),
                "filter_q": gen(merged, 9, 0),
                "mod_lfo_to_pitch": gen(merged, 5, 0),
                "vib_lfo_to_pitch": gen(merged, 6, 0),
                "mod_env_to_pitch": gen(merged, 7, 0),
                "mod_lfo_to_filter": gen(merged, 10, 0),
                "mod_env_to_filter": gen(merged, 11, 0),
                "mod_lfo_to_vol": gen(merged, 13, 0),
                "lfo_delay": gen(merged, 21, -12000),
                "lfo_freq": gen(merged, 22, 0),
                "vib_delay": gen(merged, 23, -12000),
                "vib_freq": gen(merged, 24, 0),
                "mod_delay": gen(merged, 25, -12000),
                "mod_attack": gen(merged, 26, -12000),
                "mod_hold": gen(merged, 27, -12000),
                "mod_decay": gen(merged, 28, -12000),
                "mod_sustain": max(0, gen(merged, 29, 0)),
                "mod_release": gen(merged, 30, -12000),
                "mod_key_hold": gen(merged, 31, 0),
                "mod_key_decay": gen(merged, 32, 0),
                "scale_tuning": gen(merged, 56, 100),
                "mods": inst_mods})
        zone_sets.append(zones)
    if not any(zone_sets):
        raise RuntimeError("This SoundFont has no instruments.")

    phdr_at, phdr_size = tables[b"phdr"]
    pbags = read_pairs(*tables[b"pbag"])
    pgens = read_pairs(*tables[b"pgen"])
    pmods = read_mods(*tables[b"pmod"])
    presets = []
    for record in read_records(phdr_at, phdr_size, 38):
        name = record[:20].split(b"\0")[0].decode("latin-1", "ignore")
        if name in ("", "EOP"):
            break
        preset, bank, bag = struct.unpack("<HHH", record[20:26])
        presets.append({"name": name, "preset": preset, "bank": bank,
                        "bag": bag})
    if not presets:
        raise RuntimeError("This SoundFont has no presets.")

    banks = {}
    for number, entry in enumerate(presets):
        first = entry["bag"]
        last = (presets[number + 1]["bag"] if number + 1 < len(presets)
                else len(pbags) - 1)
        shared = {}
        shared_mods = []
        zones = []
        for bag in range(first, min(last, len(pbags) - 1)):
            values = bag_gens(pbags, pgens, bag)
            zone_mods = bag_mods(pbags, pmods, bag)
            if 41 not in values:
                shared.update(values)
                shared_mods.extend(zone_mods)
                continue
            merged = dict(shared)
            merged.update(values)
            preset_mods = list(shared_mods) + list(zone_mods)
            instrument = int(merged[41])
            if not 0 <= instrument < len(zone_sets):
                continue
            p_low, p_high = key_range(merged, 43)
            p_vel_low, p_vel_high = key_range(merged, 44)
            p_tune = (signed16(merged.get(52, 0)) +
                      signed16(merged.get(51, 0)) * 100)
            p_atten = float(signed16(merged.get(48, 0)))
            p_pan = signed16(merged.get(17, 0)) / 500.0
            for zone in zone_sets[instrument]:
                low = max(zone["low"], p_low)
                high = min(zone["high"], p_high)
                if low > high:
                    continue
                combined = dict(zone)
                combined["low"] = low
                combined["high"] = high
                combined["vel_low"] = max(zone.get("vel_low", 0),
                                          p_vel_low)
                combined["vel_high"] = min(zone.get("vel_high", 127),
                                           p_vel_high)
                combined["tune"] = zone.get("tune", 0) + p_tune
                combined["atten"] = zone.get("atten", 0.0) + p_atten
                combined["gain"] = 10.0 ** (-combined["atten"] / 200.0)
                combined["pan"] = zone.get("pan", 0.0) + p_pan
                if 54 in merged:
                    combined["loop"] = int(merged[54]) in (1, 3)
                # Preset envelope values add to the instrument ones.
                for oper, name in ((33, "vol_delay"), (34, "vol_attack"),
                                   (35, "vol_hold"), (36, "vol_decay"),
                                   (38, "vol_release"), (39, "key_hold"),
                                   (40, "key_decay")):
                    if oper in merged:
                        combined[name] = (combined.get(name, 0) +
                                          signed16(merged[oper]))
                if 37 in merged:
                    combined["vol_sustain"] = max(0, min(1440, int(
                        combined.get("vol_sustain", 0)) + int(merged[37])))
                # Preset tune, filter, LFO and modulation values add too.
                for oper, name in ((5, "mod_lfo_to_pitch"),
                                   (6, "vib_lfo_to_pitch"),
                                   (7, "mod_env_to_pitch"),
                                   (8, "filter_fc"), (9, "filter_q"),
                                   (10, "mod_lfo_to_filter"),
                                   (11, "mod_env_to_filter"),
                                   (13, "mod_lfo_to_vol"),
                                   (21, "lfo_delay"), (22, "lfo_freq"),
                                   (23, "vib_delay"), (24, "vib_freq"),
                                   (25, "mod_delay"), (26, "mod_attack"),
                                   (27, "mod_hold"), (28, "mod_decay"),
                                   (30, "mod_release"), (31, "mod_key_hold"),
                                   (32, "mod_key_decay"),
                                   (56, "scale_tuning")):
                    if oper in merged:
                        combined[name] = (combined.get(name, 0) +
                                          signed16(merged[oper]))
                if 29 in merged:
                    combined["mod_sustain"] = max(0, min(1000, int(
                        combined.get("mod_sustain", 0)) +
                        signed16(merged[29])))
                combined["mods"] = _sf2_zone_modulators(
                    combined.get("mods") or [], preset_mods)
                zones.append(combined)
        if zones:
            banks[entry["name"]] = SampleBank(
                entry["name"], zones, bank=entry["bank"],
                program=entry["preset"])
    if not banks:
        raise RuntimeError("This SoundFont has no playable presets.")
    return banks


def read_sfz(path):
    """Read an SFZ file and its samples."""
    folder = os.path.dirname(os.path.abspath(path))
    try:
        text = open(path, "r", encoding="utf-8", errors="ignore").read()
    except Exception as exc:
        raise RuntimeError("This SFZ file was not read: %s" % exc)
    zones = []
    current = {}
    cache = {}

    def finish(values):
        sample_name = values.get("sample")
        if not sample_name:
            return
        sample_path = os.path.join(folder, sample_name.replace("\\", "/"))
        if sample_path not in cache:
            try:
                cache[sample_path] = _read_sample_file(sample_path)
            except Exception:
                cache[sample_path] = None
        loaded = cache[sample_path]
        if not loaded:
            return
        sample, rate = loaded
        low = int(values.get("lokey", values.get("key", 0)) or 0)
        high = int(values.get("hikey", values.get("key", 127)) or 127)
        if "key" in values:
            low = high = int(values["key"])
        root = int(values.get("pitch_keycenter", values.get("key", 60)) or 60)
        tune = float(values.get("tune", 0) or 0)
        gain = float(values.get("volume", 0) or 0)
        loop = str(values.get("loop_mode", "")).lower() in ("loop_continuous",
                                                            "loop_sustain")
        start = 0
        end = len(sample)
        loop_start = int(values.get("loop_start", 0) or 0)
        loop_end = int(values.get("loop_end", 0) or 0)
        if "end" in values:
            try:
                end = int(values["end"])
            except ValueError:
                pass
        zones.append({
            "low": min(low, high), "high": max(low, high), "root": root,
            "tune": tune, "sample": sample, "start": start,
            "end": max(2, min(len(sample), end)),
            "loop_start": max(0, loop_start),
            "loop_end": max(2, min(len(sample), loop_end or len(sample))),
            "loop": loop, "rate": rate,
            "gain": 10.0 ** (gain / 20.0),
        })

    for raw in text.splitlines():
        line = raw.split("//", 1)[0].strip()
        if not line:
            continue
        if line.startswith("<"):
            if current:
                finish(current)
            current = {}
            end = line.find(">")
            line = line[end + 1:].strip() if end >= 0 else ""
        for part in line.split():
            if "=" in part:
                key, value = part.split("=", 1)
                current[key.strip().lower()] = value.strip()
    if current:
        finish(current)
    if not zones:
        raise RuntimeError("This SFZ file has no playable samples.")
    return SampleBank(os.path.splitext(os.path.basename(path))[0], zones)


def read_bank(path, preset=None):
    """Read a SoundFont or an SFZ file as one bank."""
    ext = os.path.splitext(str(path))[1].lower()
    if ext == ".sfz":
        return read_sfz(path)
    banks = read_soundfont(path)
    if preset and preset in banks:
        return banks[preset]
    return banks[next(iter(banks))]


# ---------------------------------------------------------------------------
# Tracker modules
# ---------------------------------------------------------------------------
MOD_PERIODS = [1712, 1616, 1524, 1440, 1356, 1280, 1208, 1140, 1076, 1016,
               960, 907, 856, 808, 762, 720, 678, 640, 604, 570, 538, 508,
               480, 453, 428, 404, 381, 360, 339, 320, 302, 285, 269, 254,
               240, 226, 214, 202, 190, 180, 170, 160, 151, 143, 135, 127,
               120, 113, 107, 101, 95, 90, 85, 80, 75, 71, 67, 63, 59, 56,
               53, 50, 47, 44, 41, 39, 36, 34, 32, 30, 28, 26, 24, 22, 20,
               19, 17, 16, 15, 14, 13, 12]
TRACKER_LIMIT = 300.0


class _TrackerVoice:
    __slots__ = ("sample", "pos", "step", "vol", "start", "end", "loop_start",
                 "loop_end", "loop", "on")

    def __init__(self):
        self.sample = None
        self.pos = 0.0
        self.step = 1.0
        self.vol = 0.0
        self.start = 0
        self.end = 0
        self.loop_start = 0
        self.loop_end = 0
        self.loop = False
        self.on = False

    def start_sample(self, sample, loop, loop_start, loop_end):
        self.sample = sample
        self.start = 0
        self.end = max(2, len(sample))
        self.loop = bool(loop) and loop_end - loop_start > 2
        self.loop_start = max(0, min(len(sample) - 2, int(loop_start)))
        self.loop_end = max(self.loop_start + 2, min(len(sample), int(loop_end)))


def _advance(voices, frames):
    """Add one tick of every voice into a mono block."""
    out = np.zeros(frames, np.float32)
    for voice in voices:
        if not voice.on or voice.sample is None:
            continue
        index = voice.pos + np.arange(frames, dtype=np.float64) * voice.step
        if voice.loop and voice.loop_end - voice.loop_start > 2:
            index = voice.loop_start + np.mod(
                index - voice.loop_start, voice.loop_end - voice.loop_start)
        else:
            index = np.minimum(index, voice.end - 1)
        low = np.clip(index.astype(np.int64), 0, len(voice.sample) - 1)
        high = np.clip(low + 1, 0, len(voice.sample) - 1)
        frac = (index - low).astype(np.float32)
        out += (voice.sample[low] * (1.0 - frac) +
                voice.sample[high] * frac) * voice.vol
        voice.pos += frames * voice.step
        if not voice.loop and voice.pos >= voice.end:
            voice.on = False
    return out


def _to_stereo(mono):
    mono = np.asarray(mono, np.float32)
    return np.stack([mono, mono], axis=1).astype(np.float32)


def _finish(chunks, rate):
    audio = np.concatenate(chunks) if chunks else np.zeros(1, np.float32)
    peak = float(np.max(np.abs(audio))) if audio.size else 0.0
    if peak > 0.95:
        audio = audio * (0.95 / peak)
    return _to_stereo(audio), int(rate)


def _period_frequency(period, finetune=0):
    frequency = 7093789.2 / (2.0 * max(1, int(period)))
    if finetune:
        frequency *= 2.0 ** (float(finetune) / 96.0)
    return frequency


def _read_mod(data, rate):
    if len(data) < 1084:
        raise RuntimeError("This file is too short for a MOD module.")
    signature = data[1080:1084]
    channels = 4
    if signature in (b"6CHN", b"FLT6"):
        channels = 6
    elif signature in (b"8CHN", b"FLT8", b"OKTA", b"CD81", b"OKT", b"OCTA"):
        channels = 8
    samples = []
    pos = 20
    for _index in range(31):
        header = data[pos:pos + 30]
        if len(header) < 30:
            break
        length_words = int.from_bytes(header[22:24], "big")
        samples.append({
            "bytes": length_words * 2, "finetune": header[24] & 0x0F,
            "volume": min(64, header[25]),
            "loop_start": int.from_bytes(header[26:28], "big") * 2,
            "loop_len": int.from_bytes(header[28:30], "big") * 2,
        })
        pos += 30
    song_len = data[950] if len(data) > 950 else 1
    orders = [b for b in data[952:952 + max(1, song_len)] if b < 128]
    if not orders:
        orders = [0]
    pattern_count = max(orders) + 1
    patterns = []
    pos = 1084
    for _index in range(pattern_count):
        rows = []
        if pos + 64 * channels * 4 > len(data):
            break
        for _row in range(64):
            cells = []
            for _channel in range(channels):
                b0, b1, b2, b3 = data[pos:pos + 4]
                pos += 4
                instrument = (b0 & 0xF0) | (b2 >> 4)
                period = (b1 & 0x0F) << 8 | b3
                effect = b2 & 0x0F
                param = b1
                cells.append((instrument, period, effect, param))
            rows.append(cells)
        patterns.append(rows)
    if not patterns:
        raise RuntimeError("This module has no patterns.")
    for sample in samples:
        size = sample["bytes"]
        if size <= 0:
            sample["data"] = np.zeros(0, np.float32)
            continue
        raw = data[pos:pos + size]
        pos += size
        values = np.frombuffer(raw, np.uint8).astype(np.float32)
        sample["data"] = np.where(values >= 128, values - 256.0, values) / 128.0
    voices = [_TrackerVoice() for _ in range(channels)]
    current = [0] * channels
    chunks = []
    filled = 0
    total_frames = int(rate * TRACKER_LIMIT)
    speed = 6
    bpm = 125.0
    order = 0
    row = 0
    tick = 0
    guard = 0
    while order < len(orders) and guard < 500000:
        guard += 1
        if orders[order] >= len(patterns):
            order += 1
            row = 0
            continue
        pattern = patterns[orders[order]]
        if row >= len(pattern):
            row = 0
            order += 1
            continue
        jump = None
        if tick == 0:
            for index, (instrument, period, effect, param) in enumerate(pattern[row]):
                voice = voices[index % channels]
                if 0 < instrument <= len(samples) and samples[instrument - 1]["data"].size:
                    current[index % channels] = instrument
                    chosen = samples[instrument - 1]
                    voice.start_sample(chosen["data"], chosen["loop_len"] > 2,
                                       chosen["loop_start"],
                                       chosen["loop_start"] + chosen["loop_len"])
                    voice.vol = chosen["volume"] / 64.0
                if period:
                    chosen = samples[current[index % channels] - 1] \
                        if 0 < current[index % channels] <= len(samples) else None
                    finetune = chosen["finetune"] if chosen else 0
                    voice.step = _period_frequency(period, finetune) / rate
                    voice.pos = 0.0
                    voice.on = voice.sample is not None
                if effect == 0x0F and param:
                    if param < 32:
                        speed = param
                    else:
                        bpm = float(param)
                elif effect == 0x0C:
                    voice.vol = min(1.0, param / 64.0)
                elif effect == 0x0B:
                    jump = (param, 0)
                elif effect == 0x0D:
                    jump = (order + 1,
                            (param >> 4) * 10 + (param & 0x0F) if param else 0)
        frames = max(1, int(rate * 2.5 / max(1.0, bpm)))
        if filled + frames > total_frames:
            break
        filled += frames
        chunks.append(_advance(voices, frames))
        if jump is not None:
            order, row = jump
            tick = 0
            continue
        tick += 1
        if tick >= speed:
            tick = 0
            row += 1
            if row >= 64:
                row = 0
                order += 1
    return _finish(chunks, rate)


def _read_xm(data, rate):
    if data[:17] != b"Extended Module: " or len(data) < 80:
        raise RuntimeError("This file is not an XM module.")
    header_size = int.from_bytes(data[60:64], "little")
    song_len = int.from_bytes(data[64:66], "little")
    channels = max(1, int.from_bytes(data[68:70], "little"))
    pattern_count = int.from_bytes(data[70:72], "little")
    instrument_count = int.from_bytes(data[72:74], "little")
    speed = int.from_bytes(data[76:78], "little") or 6
    bpm = int.from_bytes(data[78:80], "little") or 125
    orders = list(data[80:80 + song_len])
    if not orders:
        raise RuntimeError("This XM module has no song order.")
    pos = 60 + header_size
    patterns = []
    for _index in range(pattern_count):
        if pos + 9 > len(data):
            break
        rows = int.from_bytes(data[pos + 5:pos + 7], "little")
        size = int.from_bytes(data[pos + 7:pos + 9], "little")
        pos += 9
        body = data[pos:pos + size]
        pos += size
        cursor = 0
        pattern = []
        for _row in range(rows):
            cells = []
            for _channel in range(channels):
                if cursor >= len(body):
                    cells.append((0, 0, 0, 0, 0))
                    continue
                value = body[cursor]
                cursor += 1
                note = instrument = vol = effect = param = 0
                if value & 0x80:
                    if value & 0x01 and cursor < len(body):
                        note = body[cursor]; cursor += 1
                    if value & 0x02 and cursor < len(body):
                        instrument = body[cursor]; cursor += 1
                    if value & 0x04 and cursor < len(body):
                        vol = body[cursor]; cursor += 1
                    if value & 0x08 and cursor < len(body):
                        effect = body[cursor]; cursor += 1
                    if value & 0x10 and cursor < len(body):
                        param = body[cursor]; cursor += 1
                elif cursor + 3 < len(body):
                    note = value
                    instrument = body[cursor]
                    vol = body[cursor + 1]
                    effect = body[cursor + 2]
                    param = body[cursor + 3]
                    cursor += 4
                cells.append((instrument, note, vol, effect, param))
            pattern.append(cells)
        if rows:
            patterns.append(pattern)
    instruments = []
    for _index in range(instrument_count):
        if pos + 29 > len(data):
            break
        size = int.from_bytes(data[pos:pos + 4], "little")
        count_samples = int.from_bytes(data[pos + 27:pos + 29], "little")
        pos += size
        headers = []
        for _sample in range(count_samples):
            header = data[pos:pos + 40]
            pos += 40
            if len(header) < 40:
                break
            headers.append({
                "bytes": int.from_bytes(header[4:8], "little"),
                "loop_start": int.from_bytes(header[8:12], "little"),
                "loop_len": int.from_bytes(header[12:16], "little"),
                "volume": header[16],
                "bits": 16 if header[14] & 0x10 else 8,
                "loop": bool(header[14] & 0x03),
                "finetune": struct.unpack("b", header[13:14])[0],
            })
        loaded = []
        for header in headers:
            raw = data[pos:pos + header["bytes"]]
            pos += header["bytes"]
            if header["bits"] == 16:
                deltas = np.frombuffer(raw[:len(raw) // 2 * 2], "<i2").astype(np.int32)
                values = np.cumsum(deltas) & 0xFFFF
                values = values.astype(np.uint16).view(np.int16).astype(np.float32) / 32768.0
            else:
                deltas = np.frombuffer(raw, np.int8).astype(np.int32)
                values = np.cumsum(deltas) & 0xFF
                values = ((values.astype(np.uint8).astype(np.int16) << 8)
                          .astype(np.float32) / 32768.0)
            loop = header["loop"] and header["loop_len"] > 2
            loaded.append({
                "data": values.astype(np.float32),
                "loop": loop,
                "loop_start": header["loop_start"],
                "loop_end": min(len(values), header["loop_start"] + header["loop_len"]),
                "volume": min(1.0, header["volume"] / 64.0),
            })
        instruments.append(loaded)
    if not patterns or not any(instruments):
        raise RuntimeError("This XM module has no playable data.")
    voices = [_TrackerVoice() for _ in range(channels)]
    current = [0] * channels
    chunks = []
    filled = 0
    total_frames = int(rate * TRACKER_LIMIT)
    order = 0
    row = 0
    tick = 0
    guard = 0
    while order < len(orders) and guard < 500000:
        guard += 1
        pattern_index = orders[order]
        if pattern_index >= len(patterns):
            order += 1
            row = 0
            continue
        pattern = patterns[pattern_index]
        if row >= len(pattern):
            row = 0
            order += 1
            continue
        jump = None
        if tick == 0:
            for index, (instrument, note, vol, effect, param) in enumerate(pattern[row]):
                voice = voices[index]
                if 0 < instrument <= len(instruments):
                    samples = instruments[instrument - 1]
                    if samples:
                        chosen = samples[0]
                        voice.start_sample(chosen["data"], chosen["loop"],
                                           chosen["loop_start"], chosen["loop_end"])
                        voice.vol = chosen["volume"]
                        current[index] = instrument
                if note and note < 97 and current[index]:
                    samples = instruments[current[index] - 1]
                    if samples:
                        frequency = 8363.0 * (2.0 ** ((note + 11 - 48) / 12.0))
                        voice.step = frequency / rate
                        voice.pos = 0.0
                        voice.on = True
                elif note == 97:
                    voice.on = False
                if vol:
                    voice.vol = min(1.0, vol / 64.0)
                if effect == 0x0F and param:
                    if param < 32:
                        speed = max(1, param)
                    else:
                        bpm = param
                elif effect == 0x0B:
                    jump = (param, 0)
                elif effect == 0x0D:
                    jump = (order + 1,
                            (param >> 4) * 10 + (param & 0x0F) if param else 0)
        frames = max(1, int(rate * 2.5 / max(1.0, bpm)))
        if filled + frames > total_frames:
            break
        filled += frames
        chunks.append(_advance(voices, frames))
        if jump is not None:
            order, row = jump
            tick = 0
            continue
        tick += 1
        if tick >= speed:
            tick = 0
            row += 1
    return _finish(chunks, rate)


def _it215(raw, length, bits=8):
    """Unpack an IT215 compressed sample into float32 samples."""
    out = np.zeros(max(0, int(length)), np.float32)
    width = 8 if bits == 8 else 16
    pos = 0
    written = 0
    while written < len(out) and pos + (6 if bits == 8 else 9) <= len(raw):
        value = int.from_bytes(raw[pos:pos + 2], "little", signed=True)
        pos += 2
        out[written] = value
        written += 1
        if bits == 8:
            packed = int.from_bytes(raw[pos:pos + 4], "little")
            pos += 4
            for count in range(7):
                if written >= len(out):
                    break
                delta = (packed >> (4 * count)) & 0x0F
                if delta >= 8:
                    delta -= 16
                value = ((value + delta + 128) & 0xFF) - 128
                out[written] = value
                written += 1
        else:
            for _count in range(7):
                if written >= len(out):
                    break
                delta = int.from_bytes(raw[pos:pos + 1], "little", signed=True)
                pos += 1
                value = ((value + delta + 32768) & 0xFFFF) - 32768
                out[written] = value
                written += 1
    if bits == 8:
        return (out / 128.0).astype(np.float32)
    return (out / 32768.0).astype(np.float32)


def _read_it(data, rate):
    if data[:4] != b"IMPM" or len(data) < 0xC0:
        raise RuntimeError("This file is not an IT module.")
    song_len = int.from_bytes(data[0x20:0x22], "little")
    instrument_count = int.from_bytes(data[0x22:0x24], "little")
    sample_count = int.from_bytes(data[0x24:0x26], "little")
    pattern_count = int.from_bytes(data[0x26:0x28], "little")
    flags = int.from_bytes(data[0x2C:0x2E], "little")
    speed = data[0x32] or 6
    bpm = data[0x33] or 125
    has_instruments = bool(flags & 4)
    orders = list(data[0x40:0x40 + song_len])
    orders = [value for value in orders if value < 254]
    if not orders:
        orders = [0]
    pos = 0x140
    pattern_offsets = []
    for index in range(pattern_count):
        pattern_offsets.append(int.from_bytes(data[pos + index * 4:pos + index * 4 + 4],
                                              "little"))
    pos += pattern_count * 4
    instrument_offsets = []
    for index in range(instrument_count):
        instrument_offsets.append(int.from_bytes(
            data[pos + index * 4:pos + index * 4 + 4], "little"))
    pos += instrument_count * 4
    sample_offsets = []
    for index in range(sample_count):
        sample_offsets.append(int.from_bytes(
            data[pos + index * 4:pos + index * 4 + 4], "little"))
    note_map = {}
    for index, at in enumerate(instrument_offsets):
        if at and at + 0x40 + 120 <= len(data):
            table = data[at + 0x40:at + 0x40 + 120]
            first = next((value for value in table if value), 0)
            if first:
                note_map[index] = first - 1
    samples = []
    for at in sample_offsets:
        if not at or at + 0x50 > len(data):
            samples.append(None)
            continue
        body = data[at:at + 0x50]
        sflags = body[0x11]
        if not sflags & 1:
            samples.append(None)
            continue
        length = int.from_bytes(body[0x2F:0x33], "little")
        loop_start = int.from_bytes(body[0x33:0x37], "little")
        loop_end = int.from_bytes(body[0x37:0x3B], "little")
        c5speed = int.from_bytes(body[0x3B:0x3F], "little") or 8363
        pointer = int.from_bytes(body[0x47:0x4B], "little")
        bits = 16 if sflags & 2 else 8
        compressed = bool(sflags & 8)
        loop = bool(sflags & 16)
        frames = length // (2 if bits == 16 else 1)
        raw = data[pointer:pointer + length]
        try:
            if compressed:
                values = _it215(raw, frames, bits)
            elif bits == 16:
                values = (np.frombuffer(raw[:len(raw) // 2 * 2], "<i2")
                          .astype(np.float32) / 32768.0)
            else:
                values = (np.frombuffer(raw, np.int8).astype(np.float32) / 128.0)
        except Exception:
            values = np.zeros(0, np.float32)
        if not values.size:
            samples.append(None)
            continue
        samples.append({"data": values, "loop": loop,
                        "loop_start": min(loop_start, len(values) - 1),
                        "loop_end": min(loop_end, len(values)),
                        "c5speed": c5speed, "volume": 0.7})
    patterns = []
    for at in pattern_offsets:
        if not at or at + 8 > len(data):
            patterns.append([])
            continue
        size = int.from_bytes(data[at:at + 2], "little")
        rows = int.from_bytes(data[at + 2:at + 4], "little")
        body = data[at + 8:at + 8 + size]
        cursor = 0
        remembered = {}
        pattern = []
        for _row in range(rows):
            cells = []
            for _channel in range(64):
                if cursor >= len(body):
                    break
                mask = body[cursor]
                cursor += 1
                if mask == 0:
                    break
                channel = (mask & 0x7F) - 1
                if mask & 0x80:
                    if cursor >= len(body):
                        break
                    bits = body[cursor]
                    cursor += 1
                    remembered[channel] = bits
                else:
                    bits = remembered.get(channel, 0)
                note = instrument = vol = effect = param = None
                if bits & 1 and cursor < len(body):
                    note = body[cursor]; cursor += 1
                if bits & 2 and cursor < len(body):
                    instrument = body[cursor]; cursor += 1
                if bits & 4 and cursor < len(body):
                    vol = body[cursor]; cursor += 1
                if bits & 8 and cursor + 1 < len(body):
                    command = body[cursor]
                    effect = command - 1 if command else 0
                    param = body[cursor + 1]
                    cursor += 2
                if bits & 16 and cursor < len(body):
                    param = body[cursor]; cursor += 1
                cells.append((channel, instrument, note, vol, effect, param))
            pattern.append(cells)
        patterns.append(pattern)
    if not patterns:
        raise RuntimeError("This IT module has no patterns.")
    channel_count = max([chip[0] for pattern in patterns for row in pattern
                         for chip in row] + [3]) + 1
    channel_count = max(1, min(64, channel_count))
    voices = [_TrackerVoice() for _ in range(channel_count)]
    current = [0] * channel_count
    chunks = []
    filled = 0
    total_frames = int(rate * TRACKER_LIMIT)
    order = 0
    row = 0
    tick = 0
    guard = 0
    while order < len(orders) and guard < 500000:
        guard += 1
        pattern_index = orders[order]
        if pattern_index >= len(patterns):
            order += 1
            row = 0
            continue
        pattern = patterns[pattern_index]
        if row >= len(pattern):
            row = 0
            order += 1
            continue
        jump = None
        if tick == 0:
            for channel, instrument, note, vol, effect, param in pattern[row]:
                voice = voices[channel % channel_count]
                if instrument:
                    slot = instrument - 1
                    sample_index = note_map.get(slot, slot) if has_instruments else slot
                    if 0 <= sample_index < len(samples) and samples[sample_index]:
                        chosen = samples[sample_index]
                        voice.start_sample(chosen["data"], chosen["loop"],
                                           chosen["loop_start"], chosen["loop_end"])
                        voice.vol = chosen["volume"]
                        current[channel % channel_count] = instrument
                if note and note < 120:
                    slot = current[channel % channel_count] - 1
                    sample_index = note_map.get(slot, slot) if has_instruments else slot
                    if 0 <= sample_index < len(samples) and samples[sample_index]:
                        c5speed = samples[sample_index]["c5speed"]
                        voice.step = (c5speed * 2.0 ** ((note - 60) / 12.0)) / rate
                        voice.pos = 0.0
                        voice.on = True
                elif note == 255:
                    voice.on = False
                if vol is not None:
                    voice.vol = min(1.0, vol / 64.0)
                if effect == 1 and param:
                    speed = max(1, param)
                elif effect == 2:
                    jump = (param, 0)
                elif effect == 3:
                    jump = (order + 1,
                            (param >> 4) * 10 + (param & 0x0F) if param else 0)
        frames = max(1, int(rate * 2.5 / max(1.0, bpm)))
        if filled + frames > total_frames:
            break
        filled += frames
        chunks.append(_advance(voices, frames))
        if jump is not None:
            order, row = jump
            tick = 0
            continue
        tick += 1
        if tick >= speed:
            tick = 0
            row += 1
    return _finish(chunks, rate)


def read_tracker(path, rate=44100):
    """Render a MOD, XM or IT module to stereo samples."""
    with open(path, "rb") as handle:
        data = handle.read()
    ext = os.path.splitext(str(path))[1].lower()
    if ext == ".xm" or data[:17] == b"Extended Module: ":
        return _read_xm(data, rate)
    if ext == ".it" or data[:4] == b"IMPM":
        return _read_it(data, rate)
    return _read_mod(data, rate)


# ---------------------------------------------------------------------------
# Extra sound types
# ---------------------------------------------------------------------------
AUDIO_EXPORTS = {
    # label, ext, kind, bit depth
    "WAV (16-bit)": (".wav", "wav", 16),
    "WAV 24-bit": (".wav", "wav", 24),
    "WAV 32-bit float": (".wav", "float", 32),
    "MP3": (".mp3", "mp3", 16),
    "FLAC (lossless)": (".flac", "flac", 24),
    "OGG Vorbis": (".ogg", "ogg", 16),
    "Opus": (".opus", "opus", 16),
    "M4A (AAC)": (".m4a", "m4a", 16),
    "M4A (ALAC)": (".m4a", "alac", 16),
    "AIFF": (".aiff", "aiff", 16),
    "WMA": (".wma", "wma", 16),
    "AC3": (".ac3", "ac3", 16),
    "CAF": (".caf", "caf", 16),
    "WavPack": (".wv", "wv", 16),
    "M4B audiobook": (".m4b", "m4b", 16),
}
AUDIO_SAVE_TYPES = [(label, value[0]) for label, value in AUDIO_EXPORTS.items()]


def _pcm24_bytes(data):
    values = np.clip(np.asarray(data, np.float32), -1.0, 1.0) * 8388607.0
    flat = np.round(values).astype(np.int32).reshape(-1)
    raw = np.empty(flat.size * 3, dtype=np.uint8)
    raw[0::3] = (flat & 0xFF).astype(np.uint8)
    raw[1::3] = ((flat >> 8) & 0xFF).astype(np.uint8)
    raw[2::3] = ((flat >> 16) & 0xFF).astype(np.uint8)
    return raw.tobytes()


def write_float_wav(path, data, rate):
    """Write a 32-bit IEEE float WAV file."""
    data = np.asarray(data, np.float32)
    if data.ndim == 1:
        data = data[:, None]
    frames, channels = data.shape
    raw = np.ascontiguousarray(data, "<f4").tobytes()
    header = bytearray(b"RIFF")
    header += (36 + len(raw)).to_bytes(4, "little") + b"WAVEfmt "
    header += (16).to_bytes(4, "little")
    header += (3).to_bytes(2, "little")  # IEEE float
    header += channels.to_bytes(2, "little")
    header += int(rate).to_bytes(4, "little")
    header += (int(rate) * channels * 4).to_bytes(4, "little")
    header += (channels * 4).to_bytes(2, "little")
    header += (32).to_bytes(2, "little")
    header += b"data" + len(raw).to_bytes(4, "little")
    with open(path, "wb") as handle:
        handle.write(bytes(header) + raw)
    return path


def write_pcm_wav(path, data, rate, bit_depth=24):
    """Write a 16-bit or 24-bit WAV without ffmpeg."""
    data = np.asarray(data, np.float32)
    if data.ndim == 1:
        data = data[:, None]
    with wave.open(path, "wb") as handle:
        handle.setnchannels(max(1, int(data.shape[1])))
        handle.setframerate(max(1, int(rate)))
        if int(bit_depth) == 24:
            handle.setsampwidth(3)
            handle.writeframes(_pcm24_bytes(data))
        else:
            handle.setsampwidth(2)
            pcm = (np.clip(data, -1.0, 1.0) * 32767.0).astype("<i2")
            handle.writeframes(pcm.tobytes())
    return path


CODECS = {
    "mp3": ["-c:a", "libmp3lame"],
    "ogg": ["-c:a", "libvorbis"],
    "opus": ["-c:a", "libopus"],
    "m4a": ["-c:a", "aac"],
    "m4b": ["-c:a", "aac"],
    "alac": ["-c:a", "alac"],
    "flac": ["-c:a", "flac"],
    "aiff": ["-c:a", "pcm_s24be"],
    "wma": ["-c:a", "wmav2"],
    "ac3": ["-c:a", "ac3"],
    "caf": ["-c:a", "pcm_s24le"],
    "wv": ["-c:a", "wavpack"],
}
LOSSY = ("mp3", "ogg", "opus", "m4a", "m4b", "wma", "ac3")


def chapter_text(chapters, title="", artist=""):
    """The ffmetadata text for chapters."""
    lines = [";FFMETADATA1"]
    if title:
        lines.append("title=" + str(title).replace("\n", " "))
    if artist:
        lines.append("artist=" + str(artist).replace("\n", " "))
    ordered = sorted(chapters or [], key=lambda item: float(item[0]))
    for index, (start, name) in enumerate(ordered):
        start_ms = int(max(0.0, float(start)) * 1000)
        if index + 1 < len(ordered):
            end_ms = int(max(0.0, float(ordered[index + 1][0])) * 1000)
        else:
            end_ms = start_ms + 1000
        end_ms = max(start_ms + 200, end_ms)
        lines.append("[CHAPTER]")
        lines.append("TIMEBASE=1/1000")
        lines.append("START=%d" % start_ms)
        lines.append("END=%d" % end_ms)
        lines.append("title=" + str(name).replace("\n", " "))
    return "\n".join(lines) + "\n"


def export_audio(path, data, rate, kind=None, bit_depth=16, bitrate="192k",
                 tags=None, cover=None, chapters=None, ffmpeg=None,
                 title=""):
    """Write a sound in one of many types, with tags, cover and chapters."""
    kind = (kind or os.path.splitext(str(path))[1].lstrip(".").lower()).lower()
    if kind in ("aif", "aiff"):
        kind = "aiff"
    if kind in ("wave", "wav"):
        kind = "wav"
    if kind == "float":
        return write_float_wav(path, data, rate)
    if kind == "wav" and int(bit_depth or 16) == 32:
        return write_float_wav(path, data, rate)
    if kind == "wav" or not ffmpeg:
        if kind != "wav" and not ffmpeg:
            raise RuntimeError("This file type needs ffmpeg. Install the "
                               "imageio-ffmpeg package.")
        write_pcm_wav(path, data, rate, bit_depth=bit_depth)
        return path
    temp_dir = tempfile.mkdtemp(prefix="omnipixel_export_")
    source = os.path.join(temp_dir, "source.wav")
    try:
        write_pcm_wav(source, data, rate, bit_depth=24)
        command = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                   "-nostdin", "-i", source]
        cover_index = None
        meta_index = None
        next_index = 1
        if cover and os.path.isfile(cover):
            cover_index = next_index
            next_index += 1
            command += ["-i", cover]
        if chapters:
            meta_path = os.path.join(temp_dir, "chapters.txt")
            with open(meta_path, "w", encoding="utf-8") as handle:
                handle.write(chapter_text(chapters, title=title))
            meta_index = next_index
            command += ["-i", meta_path]
        if cover_index is None or kind not in ("mp3", "m4a", "m4b", "flac"):
            command += ["-vn"]
        command += ["-map", "0:a:0"]
        if cover_index is not None and kind in ("mp3", "m4a", "m4b", "flac"):
            command += ["-map", "%d:v:0" % cover_index]
        if meta_index is not None:
            command += ["-map_metadata", str(meta_index)]
        command += list(CODECS.get(kind, []))
        if kind == "flac" and int(bit_depth or 24) == 24:
            command += ["-sample_fmt", "s32"]
        if cover_index is not None and kind in ("mp3", "m4a", "m4b", "flac"):
            command += ["-c:v", "copy", "-disposition:v:0", "attached_pic"]
            if kind == "mp3":
                command += ["-id3v2_version", "3",
                            "-metadata:s:v", "title=Cover",
                            "-metadata:s:v", "comment=Cover (front)"]
        if kind in LOSSY and bitrate:
            command += ["-b:a", str(bitrate)]
        for key, value in (tags or {}).items():
            if value:
                command += ["-metadata", "%s=%s" % (key, value)]
        if kind == "m4b":
            command += ["-f", "mp4"]
        command.append(path)
        run = subprocess.run(command, capture_output=True, text=True,
                             timeout=3600)
        if run.returncode != 0:
            lines = [line for line in (run.stderr or "").splitlines() if line.strip()]
            raise RuntimeError(lines[-1] if lines else "ffmpeg could not write this file")
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)
    return path


def write_podcast_rss(path, feed, episodes):
    """Write an RSS feed for a podcast or an audiobook."""
    feed = feed or {}
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd">',
             "<channel>",
             "<title>%s</title>" % escape(str(feed.get("title") or "My Podcast")),
             "<link>%s</link>" % escape(str(feed.get("link") or "")),
             "<description>%s</description>" % escape(str(feed.get("description") or "")),
             "<language>%s</language>" % escape(str(feed.get("language") or "en")),
             "<itunes:author>%s</itunes:author>" % escape(str(feed.get("author") or ""))]
    if feed.get("cover_url"):
        lines.append('<itunes:image href="%s"/>' % escape(str(feed["cover_url"])))
    for episode in episodes or []:
        lines.append("<item>")
        lines.append("<title>%s</title>" % escape(str(episode.get("title") or "")))
        lines.append("<description>%s</description>" % escape(
            str(episode.get("description") or "")))
        if episode.get("url"):
            length = int(episode.get("bytes") or 0)
            lines.append('<enclosure url="%s" length="%d" type="%s"/>' % (
                escape(str(episode["url"])), length,
                escape(str(episode.get("mime") or "audio/mpeg"))))
        if episode.get("date"):
            lines.append("<pubDate>%s</pubDate>" % escape(str(episode["date"])))
        if episode.get("seconds"):
            lines.append("<itunes:duration>%d</itunes:duration>" %
                         int(float(episode["seconds"])))
        lines.append("</item>")
    lines += ["</channel>", "</rss>", ""]
    _atomic_write_text(path, "\n".join(lines))
    return path


# ---------------------------------------------------------------------------
# A session with tracks and clips
# ---------------------------------------------------------------------------
def _basic_read(path):
    """Read a WAV file without the main program."""
    data = open(path, "rb").read()
    if data[:4] != b"RIFF":
        raise RuntimeError("This file is not a WAV file: %s" % path)
    pos = 12
    fmt = None
    raw = b""
    while pos + 8 <= len(data):
        chunk = data[pos:pos + 4]
        size = int.from_bytes(data[pos + 4:pos + 8], "little")
        body = data[pos + 8:pos + 8 + size]
        if chunk == b"fmt ":
            fmt = body
        elif chunk == b"data":
            raw = body
        pos += 8 + size + (size & 1)
    if not fmt:
        raise RuntimeError("This WAV file has no format: %s" % path)
    tag, channels, rate, _brate, _align, bits = struct.unpack("<HHIIHH", fmt[:16])
    channels = max(1, channels)
    if tag == 3 and bits == 32:
        values = np.frombuffer(raw, "<f4").astype(np.float32)
    elif bits == 16:
        values = np.frombuffer(raw, "<i2").astype(np.float32) / 32768.0
    elif bits == 24:
        bytes3 = np.frombuffer(raw[:len(raw) // 3 * 3], np.uint8).reshape(-1, 3)
        value = (bytes3[:, 0].astype(np.int32) |
                 (bytes3[:, 1].astype(np.int32) << 8) |
                 (bytes3[:, 2].astype(np.int32) << 16))
        value = np.where(value >= (1 << 23), value - (1 << 24), value)
        values = value.astype(np.float32) / float(1 << 23)
    else:
        values = (np.frombuffer(raw, np.uint8).astype(np.float32) -
                  128.0) / 128.0 if bits == 8 else np.zeros(0, np.float32)
    values = values.reshape(-1, channels).astype(np.float32)
    return values, int(rate)


# Resampled clip slices, kept for the next mix or stem export. The key holds
# the file path, its time stamp and size, the slice in the source and both
# rates. Gain, fades, offset and the track level are applied after the cache,
# so a copied clip with other values still reuses the samples.
_RESAMPLE_CACHE = OrderedDict()
_RESAMPLE_CACHE_BYTES = 0
_RESAMPLE_CACHE_LIMIT = 128 * 1024 * 1024
_RESAMPLE_LOCK = threading.Lock()


def clear_resample_cache():
    """Forget every resampled clip slice. Used by tests and a reload."""
    global _RESAMPLE_CACHE_BYTES
    with _RESAMPLE_LOCK:
        _RESAMPLE_CACHE.clear()
        _RESAMPLE_CACHE_BYTES = 0


def _resample_stamp(path):
    """(modified time, size) of a sound file, or None when it is no file."""
    try:
        info = os.stat(os.fspath(path))
        return (int(info.st_mtime_ns), int(info.st_size))
    except (OSError, TypeError, ValueError):
        return None


def _resample_linear(take, source_rate, target_rate):
    """Resample one slice between two rates with straight lines."""
    ratio = float(target_rate) / float(source_rate)
    index = np.arange(int(len(take) * ratio)) / ratio
    low = np.clip(index.astype(np.int64), 0, len(take) - 1)
    high = np.clip(low + 1, 0, len(take) - 1)
    frac = (index - low).astype(np.float32)
    if take.ndim == 1:
        return take[low] * (1.0 - frac) + take[high] * frac
    return (take[low] * (1.0 - frac[:, None]) +
            take[high] * frac[:, None])


def _resample_cached(source, take, source_rate, target_rate, begin, use_cache):
    """The resampled slice, from the bounded cache when it is still valid."""
    global _RESAMPLE_CACHE_BYTES
    key = None
    if use_cache:
        stamp = _resample_stamp(source)
        if stamp is not None:
            key = (str(source), stamp, int(begin), int(len(take)),
                   int(source_rate), int(target_rate))
            with _RESAMPLE_LOCK:
                cached = _RESAMPLE_CACHE.get(key)
                if cached is not None:
                    _RESAMPLE_CACHE.move_to_end(key)
                    return cached
    out = np.ascontiguousarray(_resample_linear(take, source_rate, target_rate),
                               dtype=np.float32)
    if key is not None:
        size = int(out.nbytes)
        if size <= _RESAMPLE_CACHE_LIMIT:
            with _RESAMPLE_LOCK:
                old = _RESAMPLE_CACHE.pop(key, None)
                if old is not None:
                    _RESAMPLE_CACHE_BYTES -= int(old.nbytes)
                _RESAMPLE_CACHE[key] = out
                _RESAMPLE_CACHE_BYTES += size
                while (_RESAMPLE_CACHE_BYTES > _RESAMPLE_CACHE_LIMIT
                       and _RESAMPLE_CACHE):
                    _old_key, dropped = _RESAMPLE_CACHE.popitem(last=False)
                    _RESAMPLE_CACHE_BYTES -= int(dropped.nbytes)
    return out


class AudioClip:
    """One part of a sound file that sits in a track."""

    def __init__(self, source, start=0.0, offset=0.0, length=None,
                 gain=1.0, fade_in=0.0, fade_out=0.0):
        self.source = str(source)
        self.start = max(0.0, float(start))
        self.offset = max(0.0, float(offset))
        self.length = None if length is None else max(0.0, float(length))
        self.gain = float(gain)
        self.fade_in = max(0.0, float(fade_in))
        self.fade_out = max(0.0, float(fade_out))

    def to_dict(self):
        return {"source": self.source, "start": self.start, "offset": self.offset,
                "length": self.length, "gain": self.gain,
                "fade_in": self.fade_in, "fade_out": self.fade_out}

    @classmethod
    def from_dict(cls, values):
        return cls(values.get("source", ""), values.get("start", 0.0),
                   values.get("offset", 0.0), values.get("length"),
                   values.get("gain", 1.0), values.get("fade_in", 0.0),
                   values.get("fade_out", 0.0))


class AudioTrack:
    """A track with clips, a level and a place."""

    def __init__(self, name="Track", gain=1.0, pan=0.0, mute=False, clips=None):
        self.name = str(name)
        self.gain = float(gain)
        self.pan = float(pan)
        self.mute = bool(mute)
        self.clips = list(clips or [])

    def to_dict(self):
        return {"name": self.name, "gain": self.gain, "pan": self.pan,
                "mute": self.mute, "clips": [clip.to_dict() for clip in self.clips]}

    @classmethod
    def from_dict(cls, values):
        return cls(values.get("name", "Track"), values.get("gain", 1.0),
                   values.get("pan", 0.0), values.get("mute", False),
                   [AudioClip.from_dict(item) for item in values.get("clips", [])])


class AudioSession:
    """Tracks and clips, and the mix they make."""

    def __init__(self, rate=44100, tracks=None):
        self.rate = max(8000, min(192000, int(rate)))
        self.tracks = list(tracks or [])

    def add_track(self, name="Track", gain=1.0, pan=0.0):
        track = AudioTrack(name, gain, pan)
        self.tracks.append(track)
        return track

    def to_dict(self):
        return {"kind": "omnipixel-audio-session", "version": 1,
                "rate": self.rate,
                "tracks": [track.to_dict() for track in self.tracks]}

    def save(self, path):
        _atomic_json_dump(path, self.to_dict(), indent=2)
        return path

    @classmethod
    def load(cls, path):
        with open(path, "r", encoding="utf-8") as handle:
            values = json.load(handle)
        if values.get("kind") != "omnipixel-audio-session":
            raise RuntimeError("This file is not an audio session.")
        return cls(values.get("rate", 44100),
                   [AudioTrack.from_dict(item)
                    for item in values.get("tracks", [])])

    def _loaded(self, loader, cache):
        loader = loader or _basic_read
        for track in self.tracks:
            for clip in track.clips:
                if clip.source not in cache:
                    cache[clip.source] = loader(clip.source)
        return cache

    def seconds(self, cache=None):
        end = 0.0
        for track in self.tracks:
            for clip in track.clips:
                length = clip.length
                if length is None and cache and clip.source in cache:
                    data, rate = cache[clip.source]
                    length = len(data) / float(rate) - clip.offset
                end = max(end, clip.start + (length or 0.0))
        return end

    def render(self, loader=None):
        """Mix all tracks to stereo float32 samples."""
        cache = {}
        try:
            self._loaded(loader, cache)
        except Exception as exc:
            raise RuntimeError("A sound in the session was not read: %s" % exc)
        length = self.seconds(cache)
        frames = max(1, int(math.ceil(length * self.rate)))
        mix = np.zeros((frames, 2), np.float32)
        for track in self.tracks:
            if track.mute or not track.clips:
                continue
            bus = np.zeros((frames, 2), np.float32)
            for clip in track.clips:
                if clip.source not in cache:
                    continue
                data, rate = cache[clip.source]
                begin = int(round(clip.offset * rate))
                if clip.length is None:
                    take = data[begin:]
                else:
                    take = data[begin:begin + int(round(clip.length * rate))]
                if not len(take):
                    continue
                if rate != self.rate:
                    take = _resample_cached(clip.source, take, rate,
                                            self.rate, begin,
                                            use_cache=(loader is None))
                if take.ndim == 1:
                    take = take[:, None]
                if take.shape[1] == 1:
                    take = np.repeat(take, 2, axis=1)
                elif take.shape[1] > 2:
                    take = take[:, :2]
                take = take.astype(np.float32) * float(clip.gain)
                count = len(take)
                if clip.fade_in > 0:
                    fade = min(count, max(1, int(clip.fade_in * self.rate)))
                    take[:fade] *= np.linspace(0.0, 1.0, fade,
                                               dtype=np.float32)[:, None]
                if clip.fade_out > 0:
                    fade = min(count, max(1, int(clip.fade_out * self.rate)))
                    take[-fade:] *= np.linspace(1.0, 0.0, fade,
                                                dtype=np.float32)[:, None]
                start = int(round(clip.start * self.rate))
                end = min(frames, start + count)
                if end > start:
                    bus[start:end] += take[:end - start]
            angle = (max(-1.0, min(1.0, track.pan)) + 1.0) * math.pi / 4.0
            bus[:, 0] *= track.gain * math.cos(angle)
            bus[:, 1] *= track.gain * math.sin(angle)
            mix += bus
        peak = float(np.max(np.abs(mix))) if mix.size else 0.0
        if peak > 1.0:
            mix *= 0.99 / peak
        return mix.astype(np.float32), self.rate

    def stems(self, folder, loader=None, bit_depth=24):
        """Write one WAV file for each track. Returns the paths."""
        cache = {}
        self._loaded(loader, cache)
        os.makedirs(folder, exist_ok=True)
        paths = []
        whole = AudioSession(self.rate, self.tracks)
        for index, track in enumerate(self.tracks):
            if not track.clips:
                continue
            solo = AudioSession(self.rate, [track])
            data, rate = solo.render(loader)
            safe = "".join(ch if ch.isalnum() or ch in " -_" else "_"
                           for ch in track.name).strip() or "Track"
            path = os.path.join(folder, "%02d_%s.wav" % (index + 1, safe))
            write_pcm_wav(path, data, rate, bit_depth=bit_depth)
            paths.append(path)
        return paths
