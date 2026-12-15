"""Time the three speed fixes on a real photo.

Run:  python tools/speed_check.py [photo]

Each part prints the time with the new code off and on, so the change is easy
to see. Nothing is written into the project.
"""

import importlib.util
import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import numpy as np

spec = importlib.util.spec_from_file_location(
    "omp", os.path.join(ROOT, "omnipixel-v5.py"))
omp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(omp)

from PyQt6.QtWidgets import QApplication

APP = QApplication.instance() or QApplication([])

PHOTO = os.path.join(ROOT, "docs", "demo-photo.jpg")


def best_of(run, times=3):
    """The fastest of a few runs, in seconds."""
    best = None
    for _ in range(times):
        start = time.perf_counter()
        run()
        spent = time.perf_counter() - start
        best = spent if best is None else min(best, spent)
    return best


def say(label, before, after, note=""):
    """One line of the table."""
    gain = (before / after) if after else 0.0
    line = f"{label:<34} {before:8.3f} s {after:8.3f} s {gain:6.2f}x"
    print(line + ("  " + note if note else ""))


def build_document(path):
    """A document with the photo and five copies over it."""
    engine = omp.PhotoshopEngine()
    engine.load_base_image(path)
    base = engine.layers[0].rgba
    for i, mode in enumerate(("Multiply", "Screen", "Overlay", "Soft Light",
                              "Normal")):
        engine.layers.append(omp.Layer(f"Copy {i + 1}", base.copy(), True,
                                       0.55, mode))
    engine.params = dict(omp.DEFAULT_PARAMS)
    return engine


def part_merge(engine):
    """The preview merge, one thread against bands of rows."""
    print("\n1. Preview layer merge")
    scale = 0.5
    omp.PARALLEL_BANDS["on"] = False
    slow = best_of(lambda: engine._composite(scale))
    slow_rgb, _slow_a = engine._composite(scale)
    omp.PARALLEL_BANDS["on"] = True
    fast = best_of(lambda: engine._composite(scale))
    fast_rgb, _fast_a = engine._composite(scale)
    gap = 0.0 if slow_rgb is None else float(np.abs(slow_rgb - fast_rgb).max())
    say("merge, one thread -> bands", slow, fast, f"same pixels: {gap == 0.0}")


def part_card(engine):
    """The tone, colour, hue and detail steps, CPU against the card."""
    print("\n2. Tone, colour, hue and detail")
    engine.params = dict(omp.DEFAULT_PARAMS)
    engine.params.update(exposure=0.35, contrast=1.2, highlights=-0.2,
                         shadows=0.25, gamma=0.95, temperature=0.2,
                         saturation=1.25, vibrance=0.3, hue=25.0,
                         clarity=0.5, sharpness=0.4, deblur_strength=0.3,
                         dehaze=0.25)
    saved_on = omp.GPU_COLOUR_ON["on"]
    saved_limit = omp.GPU_MIN_PIXELS
    omp.GPU_COLOUR_ON["on"] = False
    cpu_time = best_of(lambda: engine.render(1.0), 2)
    cpu_rgb = engine.render(1.0)
    if not omp.card_ready():
        print("   no card backend is installed, so the CPU does all the work")
        omp.GPU_COLOUR_ON["on"] = saved_on
        return
    omp.GPU_COLOUR_ON["on"] = True
    omp.GPU_MIN_PIXELS = 0
    card_time = best_of(lambda: engine.render(1.0), 2)
    card_rgb = engine.render(1.0)
    gap = int(np.abs(cpu_rgb.astype(np.int32) - card_rgb.astype(np.int32)).max())
    say("tone, colour, hue, detail", cpu_time, card_time,
        f"largest step {gap} of 255")
    print("   Card path: " + omp.picture_work_text())
    omp.GPU_COLOUR_ON["on"] = saved_on
    omp.GPU_MIN_PIXELS = saved_limit


class CountingWriter:
    """A writer that only counts frames, so the timing is about the render."""

    rgb_frames = True

    def __init__(self):
        self.frames = 0
        self.total = 0

    def write(self, frame):
        self.frames += 1
        self.total += int(np.asarray(frame).sum(dtype=np.int64))

    def release(self):
        return True


def _export(project, writer, frames, width, height):
    project._render_frames_to(writer, frames, project.fps, width, height, None)


def part_export(path, frames=60, width=1920, height=1080):
    """The export frames, one at a time against several at once."""
    print("\n3. Video export frames")
    project = omp.VideoProject(width=width, height=height, fps=30.0)
    project.add_image_clip(path, seconds=frames / 30.0)
    omp.PARALLEL_EXPORT["on"] = False
    slow_writer = CountingWriter()
    slow = best_of(lambda: _export(project, slow_writer, frames, width, height), 1)
    omp.PARALLEL_EXPORT["on"] = True
    fast_writer = CountingWriter()
    fast = best_of(lambda: _export(project, fast_writer, frames, width, height), 1)
    same = (slow_writer.frames == fast_writer.frames
            and slow_writer.total == fast_writer.total)
    say(f"{frames} frames at {width}x{height}", slow, fast,
        f"same frames: {same}")


def main():
    photo = sys.argv[1] if len(sys.argv) > 1 else PHOTO
    if not os.path.isfile(photo):
        print(f"No photo at {photo}. Give a photo path.")
        return 1
    print(f"Photo: {photo}")
    print(f"CPU cores: {omp.CPU_CORES}.  Memory: {omp.RAM_GB:g} GB.")
    print("Picture work: " + omp.picture_work_text())
    engine = build_document(photo)
    width, height = engine.canvas_size
    print(f"Document: {width} x {height}, {len(engine.layers)} layers.")
    print(f"\n{'step':<34} {'before':>9} {'after':>9} {'gain':>7}")
    part_merge(engine)
    part_card(engine)
    part_export(photo)
    return 0


if __name__ == "__main__":
    sys.exit(main())
