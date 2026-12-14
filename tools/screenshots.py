"""Make the README pictures of the image tab and the audio tab.

Run from the repo root:
    python tools/screenshots.py

The window never shows on screen. Each picture is the client area only:
no title bar and no window border. The app draws its own dark theme.
"""

import importlib.util
import os
import sys
import tempfile
import time
import wave

import numpy as np
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtGui import QPainter
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PHOTO = os.path.join(ROOT, "docs", "demo-photo.jpg")
SHOT_IMAGE = os.path.join(ROOT, "docs", "screenshot.png")
SHOT_AUDIO = os.path.join(ROOT, "docs", "audio-editor.png")


def pump(app, rounds=12):
    for _ in range(rounds):
        app.processEvents()
        time.sleep(0.02)


def save_shot(win, path):
    """Save the window. The tab row and the zoom label paint on their own,
    so paste their own pictures over the window picture."""
    picture = win.grab()
    painter = QPainter(picture)
    for widget in (win.start_tab_bar, win.tab_bar, win.zoom_label):
        corner = widget.mapTo(win, QPoint(0, 0))
        painter.drawPixmap(corner, widget.grab())
    painter.end()
    picture.save(path)
    print("saved:", path, os.path.getsize(path))


def make_sound():
    """Write a short tune to a WAV file and return its path."""
    rate = 44100
    seconds = 9.0
    count = int(rate * seconds)
    t = np.arange(count) / rate
    out = np.zeros(count, dtype=np.float64)

    chords = [(261.63, 329.63, 392.00), (220.00, 261.63, 329.63),
              (174.61, 220.00, 261.63), (196.00, 246.94, 293.66)]
    for index, chord in enumerate(chords):
        start = int(index * seconds / 4 * rate)
        end = int((index + 1) * seconds / 4 * rate)
        local = t[start:end] - t[start]
        envelope = np.exp(-1.6 * local)
        for freq in chord:
            out[start:end] += 0.12 * envelope * (
                np.sin(2 * np.pi * freq * local)
                + 0.35 * np.sin(4 * np.pi * freq * local))

    melody = [523.25, 659.25, 783.99, 659.25, 587.33, 698.46,
              880.00, 698.46, 523.25, 659.25, 783.99, 1046.50]
    step = seconds / len(melody)
    for index, freq in enumerate(melody):
        start = int(index * step * rate)
        end = min(count, int((index + 2.2 * step) * rate))
        local = t[start:end] - t[start]
        out[start:end] += 0.28 * np.exp(-4.0 * local) * np.sin(
            2 * np.pi * freq * local)

    out /= max(1e-9, float(np.max(np.abs(out))))
    out *= 0.85
    stereo = np.stack([out, np.roll(out, 40) * 0.95], axis=1)
    pcm = (stereo * 32767).astype("<i2")
    path = os.path.join(tempfile.gettempdir(), "sunrise-theme.wav")
    with wave.open(path, "wb") as handle:
        handle.setnchannels(2)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(pcm.tobytes())
    return path


def main():
    spec = importlib.util.spec_from_file_location(
        "omp", os.path.join(ROOT, "omnipixel-v5.py"))
    omp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(omp)

    app = QApplication(sys.argv)
    win = omp.OmniPixelApp()
    # The autosave recovery check at 0.9 s would replace the open tab.
    win._check_recovery = lambda: None
    win.docs[0].doc_name = "lake-sunrise.jpg"
    win._doc_name = "lake-sunrise.jpg"
    win.tab_bar.setTabText(0, "lake-sunrise.jpg")
    win.resize(1680, 1000)
    win.move(-4000, -4000)
    win.show()
    pump(app)

    # --- The image tab: a photo open, the Brush tool, layers and colour panel.
    win.engine.load_base_image(PHOTO)
    win._doc_name = "lake-sunrise.jpg"
    win.history = []
    win.redo_stack = []
    win.canvas._clear_path()
    win._push_history()
    win._sync_controls()
    win.refresh_layer_list()
    win.after_selection_change()
    win._select_tool("brush")
    win._update_tool_options("brush")
    win.canvas.fit_to_window()
    win.render_preview_now()
    pump(app, 16)
    win.canvas.set_zoom(1.3)
    win.update_zoom_label()
    win.docs[win.current_doc].doc_name = "lake-sunrise.jpg"
    win._doc_name = "lake-sunrise.jpg"
    win._sync_tab_name()
    pump(app, 10)
    win.hide()
    win.show()
    QTest.qWait(600)
    win.update_zoom_label()
    save_shot(win, SHOT_IMAGE)

    # --- The audio tab: a tune open, with a part of the wave selected.
    editor = win._open_audio_editor(make_sound())
    pump(app, 12)
    if editor is not None:
        editor.fit_view()
        editor.set_selection(int(editor.rate * 2.0), int(editor.rate * 4.6))
        editor.set_playhead(int(editor.rate * 2.0))
        editor.wave.update()
    win.hide()
    win.show()
    QTest.qWait(600)
    save_shot(win, SHOT_AUDIO)


if __name__ == "__main__":
    main()
