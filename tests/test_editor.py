"""Headless checks for OmniPixel Studio.

Run:  python tests/test_editor.py

Every test prints PASS or FAIL. The script exits with code 1 if one test fails.
The window is never shown; Qt runs in the "offscreen" mode.
"""

import ast
import inspect
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import wave

os.environ["QT_QPA_PLATFORM"] = "offscreen"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import importlib.util

spec = importlib.util.spec_from_file_location("omp", os.path.join(ROOT, "omnipixel-v5.py"))
omp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(omp)
sys.excepthook = sys.__excepthook__

import omp_create_image as create_image
import omp_create_font as create_font
import omp_create_codes as create_codes
import omp_create_3d as create_3d
import omp_create_audio as create_audio
import omp_audio_formats as audio_formats
import omp_audio_dialogs as audio_dialogs

import numpy as np
from PIL import Image, ImageFont
from PyQt6.QtCore import Qt, QPoint, QPointF, QEvent, QBuffer, QRect
from PyQt6.QtGui import QKeyEvent, QContextMenuEvent, QMouseEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import (QApplication, QComboBox, QFileDialog, QInputDialog,
                             QMessageBox, QPushButton)

TMP = tempfile.mkdtemp(prefix="omp_tests_")
RESULTS = []

# The test screen is 1920 x 1080, as on a full HD monitor.
TEST_SCREEN = {"screens": [{"name": "Test screen", "x": 0, "y": 0,
                            "width": 1920, "height": 1080,
                            "logicalDpi": 96, "logicalBaseDpi": 96,
                            "dpr": 1}]}


def make_app(argv):
    """Make the Qt app on a 1920 x 1080 offscreen screen."""
    with open(os.path.join(TMP, "screen_1920.json"), "w",
              encoding="utf-8") as handle:
        json.dump(TEST_SCREEN, handle)
    here = os.getcwd()
    try:
        # The offscreen plugin reads the path from its own folder: a drive
        # letter would split the platform argument list.
        os.chdir(TMP)
        os.environ["QT_QPA_PLATFORM"] = "offscreen:configfile=screen_1920.json"
        app = QApplication(argv)
    finally:
        os.chdir(here)
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
    return app


def sync(win, app):
    """Draw the preview now and paint the canvas, so hit tests have a rect."""
    win.render_preview_now()
    app.processEvents()
    win.canvas.repaint()
    app.processEvents()


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok)))
    text = "" if detail is None else str(detail)
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  {text}" if text else ""))


def check_sites():
    """Every check() call in this file, so a check that does not run is named."""
    with open(__file__, encoding="utf-8") as handle:
        tree = ast.parse(handle.read())
    sites = []
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == "check" and node.args):
            first = node.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                sites.append((node.lineno, first.value))
    return sites


def make_mod_file(path):
    """A tiny one-note MOD module for the tracker reader."""
    title = b"test".ljust(20, b"\0")
    samples = b""
    for index in range(31):
        name = (b"sample" if index == 0 else b"").ljust(22, b"\0")
        if index == 0:
            samples += (name + (16).to_bytes(2, "big") + bytes([0, 64]) +
                        (0).to_bytes(2, "big") + (16).to_bytes(2, "big"))
        else:
            samples += name + bytes(8)
    body = bytearray(title + samples)
    body += bytes([2, 0])
    body += bytes(128)
    body += b"M.K."
    for row in range(64):
        for channel in range(4):
            if row == 0 and channel == 0:
                body += bytes([0x00, 0x01, 0x10, 0xAC])
            else:
                body += bytes(4)
    body += bytes([(index * 4) % 256 for index in range(32)])
    with open(path, "wb") as handle:
        handle.write(bytes(body))
    return path


def all_actions(menu):
    """Every action in a menu, including its submenus."""
    out = []
    for act in menu.actions():
        out.append(act)
        if act.menu() is not None:
            out += all_actions(act.menu())
    return out


def main():
    QMessageBox.question = lambda *a, **k: QMessageBox.StandardButton.No
    QMessageBox.information = lambda *a, **k: QMessageBox.StandardButton.Ok
    QMessageBox.warning = lambda *a, **k: QMessageBox.StandardButton.Ok
    QMessageBox.critical = lambda *a, **k: QMessageBox.StandardButton.Ok

    app = make_app(sys.argv)
    screen_box = app.primaryScreen().availableGeometry()
    check("the test screen is 1920 x 1080",
          screen_box.width() == 1920 and screen_box.height() == 1080,
          (screen_box.width(), screen_box.height()))
    win = omp.OmniPixelApp()
    # Tests call _autosave directly; the two-minute timer would touch the
    # real recovery folder and can still run when the suite ends.
    win.autosave_timer.stop()
    win.open_full_screen()
    for _ in range(4):
        app.processEvents()
    opened = win.size()
    main_source = inspect.getsource(omp.main)
    in_full = (win.isFullScreen() and opened.width() == 1920
               and opened.height() == 1080 and win.geometry() == screen_box
               and win.full_screen_action.isChecked()
               and "window.open_full_screen()" in main_source
               and "window.show()" not in main_source)
    QTest.keyClick(win, Qt.Key.Key_F11)
    for _ in range(4):
        app.processEvents()
    left_full = not win.isFullScreen() and not win.full_screen_action.isChecked()
    QTest.keyClick(win, Qt.Key.Key_F11)
    for _ in range(4):
        app.processEvents()
    back_full = win.isFullScreen() and win.full_screen_action.isChecked()
    win.showNormal()
    for _ in range(4):
        app.processEvents()
    check("the app window opens in fullscreen on a 1920 x 1080 screen",
          omp.DEFAULT_WINDOW_SIZE == (1920, 1080)
          and in_full and left_full and back_full,
          (omp.DEFAULT_WINDOW_SIZE, in_full, left_full, back_full,
           opened.width(), opened.height()))
    win.recent_path = os.path.join(TMP, "recent.json")
    win.autosave_path = os.path.join(TMP, "auto.omp")
    win.autosave_meta_path = win.autosave_path + ".json"
    win.recent_files = []
    win.resize(1600, 940)
    win.show()
    win._make_new_document(320, 240)
    sync(win, app)
    canvas = win.canvas

    check("app builds with 28 tools", len(win.tool_group.buttons()) == 28,
          len(win.tool_group.buttons()))

    # --- pen points -------------------------------------------------------
    win._select_tool("pen")

    def wp(px, py):
        r = canvas.image_draw_rect
        cw, ch = win.engine.canvas_size
        return QPoint(int(r.x() + px / cw * r.width()), int(r.y() + py / ch * r.height()))

    for pt in [(40, 40), (200, 40), (240, 180)]:
        QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, wp(*pt))
    check("pen adds three points", len(canvas.pen_nodes) == 3, len(canvas.pen_nodes))
    if len(canvas.pen_nodes) < 3:
        print("  canvas rect:", canvas.image_draw_rect)
        win.close()
        return 1
    canvas.pen_selected = 1
    canvas.pen_move_node(1, (210, 60), (0, 0))
    check("pen moves one point", abs(canvas.pen_nodes[1]["p"][0] - 210) <= 2,
          canvas.pen_nodes[1]["p"])
    seg = canvas.pen_segment_hit_test((125, 50))
    idx = canvas.pen_insert_point(seg, (125, 50))
    check("click on a segment adds a point", idx == 1 and len(canvas.pen_nodes) == 4, len(canvas.pen_nodes))
    win._push_history()
    canvas.pen_delete_node(1)
    win.undo()
    check("undo brings a deleted point back", len(canvas.pen_nodes) == 4, len(canvas.pen_nodes))
    smooth = canvas.pen_toggle_smooth(0)
    check("double-click makes a smooth point", smooth and canvas.pen_nodes[0]["out"] is not None)
    win.path_stroke()
    check("stroke path clears the pen helper",
          not canvas.pen_nodes and not canvas.path_points)
    canvas.pen_nodes = [{"p": (12, 12), "in": None, "out": None},
                        {"p": (140, 12), "in": None, "out": None},
                        {"p": (140, 96), "in": None, "out": None}]
    win.path_fill()
    check("fill path clears the pen helper", not canvas.pen_nodes)
    win.pen_mode = "Shape"
    canvas.pen_nodes = [{"p": (20, 20), "in": None, "out": None},
                        {"p": (150, 20), "in": None, "out": None},
                        {"p": (150, 110), "in": None, "out": None}]
    canvas.finish_current_path(True)
    check("shape mode clears the pen helper", not canvas.pen_nodes)
    win.pen_mode = "Path"
    canvas.pen_nodes = [{"p": (30, 30), "in": None, "out": None},
                        {"p": (100, 30), "in": None, "out": None},
                        {"p": (100, 90), "in": None, "out": None}]
    win._select_tool("brush")
    hidden_kept = len(canvas.pen_nodes) == 3
    win._select_tool("pen")
    check("leaving the pen tool keeps the path",
          hidden_kept and len(canvas.pen_nodes) == 3)
    layer = win.engine.active_layer()
    layer.locked = True
    win.path_stroke()
    stroke_kept = len(canvas.pen_nodes) == 3
    win.pen_mode = "Shape"
    canvas.finish_current_path(True)
    shape_kept = len(canvas.pen_nodes) == 3
    locked_msg = "locked" in win.status_label.text()
    layer.locked = False
    canvas._clear_path()
    win.pen_mode = "Path"
    check("a locked layer keeps the pen path",
          stroke_kept and shape_kept and locked_msg,
          (stroke_kept, shape_kept, locked_msg))
    win.pen_mode = "Shape"
    canvas.pen_nodes = [{"p": (40, 40), "in": None, "out": None},
                        {"p": (110, 40), "in": None, "out": None},
                        {"p": (110, 100), "in": None, "out": None}]
    win._select_tool("brush")
    canvas.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return,
                                   Qt.KeyboardModifier.NoModifier))
    check("Enter does not fill a hidden path", len(canvas.pen_nodes) == 3)
    win.pen_mode = "Path"
    canvas._clear_path()
    win._select_tool("pen")
    rect = canvas.image_draw_rect
    if rect.top() > 60:
        off_widget = QPoint(rect.center().x(), rect.top() - 40)
        off_x = False
    else:
        off_widget = QPoint(rect.left() - 40, rect.center().y())
        off_x = True
    off_pt = canvas._widget_to_image_coords(off_widget, allow_outside=True)
    blocked = canvas._widget_to_image_coords(off_widget)
    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, off_widget)
    off_ok = off_pt is not None and ((off_pt[0] < 0) if off_x else (off_pt[1] < 0))
    check("pen can place a point off the picture",
          off_ok and blocked is None and len(canvas.pen_nodes) == 1
          and ((canvas.pen_nodes[0]["p"][0] < 0) if off_x
               else (canvas.pen_nodes[0]["p"][1] < 0)),
          (off_pt, blocked, canvas.pen_nodes[:1]))
    canvas._clear_path()

    # --- separate pen lines -----------------------------------------------
    win._select_tool("pen")
    win.pen_mode = "Path"
    canvas._clear_path()
    canvas.pen_nodes = [{"p": (10, 10), "in": None, "out": None},
                        {"p": (60, 10), "in": None, "out": None},
                        {"p": (60, 60), "in": None, "out": None}]
    canvas.finish_current_path(True)
    first_done = len(canvas.pen_paths) == 1 and canvas.pen_paths[0]["done"]
    canvas._pen_click((100, 100))
    canvas._pen_click((150, 100))
    canvas._pen_click((150, 150))
    second_ok = (len(canvas.pen_paths) == 2
                 and len(canvas.pen_paths[0]["nodes"]) == 3
                 and len(canvas.pen_nodes) == 3)
    check("a new pen line keeps the first line", first_done and second_ok,
          (first_done, [len(p["nodes"]) for p in canvas.pen_paths]))
    win.path_fill()
    check("filling one line keeps the other lines",
          len(canvas.pen_paths) == 1 and len(canvas.pen_paths[0]["nodes"]) == 3,
          [len(p["nodes"]) for p in canvas.pen_paths])
    canvas._clear_path()
    canvas.pen_nodes = [{"p": (10, 10), "in": None, "out": None},
                        {"p": (60, 10), "in": None, "out": None},
                        {"p": (60, 60), "in": None, "out": None}]
    win.path_new()
    canvas._pen_click((100, 100))
    check("New Path starts a second line", len(canvas.pen_paths) == 2,
          [len(p["nodes"]) for p in canvas.pen_paths])
    canvas._clear_path()
    canvas.pen_nodes = [{"p": (10, 10), "in": None, "out": None},
                        {"p": (60, 10), "in": None, "out": None},
                        {"p": (60, 60), "in": None, "out": None}]
    canvas.pen_nodes = [{"p": (200, 200), "in": None, "out": None},
                        {"p": (260, 200), "in": None, "out": None},
                        {"p": (260, 260), "in": None, "out": None}]
    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, wp(35, 10))
    check("clicking a line selects it",
          canvas.pen_active == 0 and len(canvas.pen_nodes) == 3,
          (canvas.pen_active, len(canvas.pen_nodes)))
    canvas._clear_path()

    # --- brush ------------------------------------------------------------
    win._select_tool("brush")
    layer = win.engine.active_layer()
    canvas.brush_size = 40
    canvas.brush_hardness = 1.0
    canvas.brush_opacity = 1.0
    canvas.brush_roundness = 0.3
    canvas.brush_angle = 0
    layer.rgba[:] = 0.0
    canvas._paint_dab(layer, 150, 120)
    ys, xs = np.where(layer.rgba[:, :, 3] > 0.2)
    check("roundness makes an oval tip", (xs.max() - xs.min()) > 2 * (ys.max() - ys.min()),
          (xs.max() - xs.min(), ys.max() - ys.min()))
    canvas.brush_roundness = 1.0
    canvas.dual_enabled = True
    layer.rgba[:] = 0.0
    canvas._paint_dab(layer, 150, 120)
    check("dual tip paints", layer.rgba[:, :, 3].max() > 0.2)
    canvas.dual_enabled = False
    canvas.taper = 100
    check("taper fades the start of a stroke", canvas._taper_scale(0.0) < 0.5)
    canvas.taper = 0
    check("calligraphy preset sets a flat tip",
          win.brush_presets[5][7] < 60, win.brush_presets[5][7])

    # --- hardness option --------------------------------------------------
    hardness_tools = {"brush", "eraser", "clone", "heal", "smudge", "blur",
                      "sharpen", "dodge", "burn", "sponge"}
    miss_hardness = []
    extra_hardness = []
    for _name, _shortcut, tool_key in omp.DEFAULT_TOOLS:
        win._select_tool(tool_key)
        if win.slider_hardness.isHidden():
            if tool_key in hardness_tools:
                miss_hardness.append(tool_key)
        elif tool_key not in hardness_tools:
            extra_hardness.append(tool_key)
    win._select_tool("magic_eraser")
    magic_ok = (win.slider_hardness.isHidden()
                and win.lbl_hardness.isHidden()
                and not win.slider_brush.isHidden())
    win._select_tool("move")
    hidden_after_move = win.slider_hardness.isHidden() and win.lbl_hardness.isHidden()
    win._select_tool("brush")
    back_again = (not win.slider_hardness.isHidden()
                  and not win.lbl_hardness.isHidden())
    check("hardness slider hides for tools that do not use it and returns",
          not miss_hardness and not extra_hardness and magic_ok
          and hidden_after_move and back_again,
          (miss_hardness, extra_hardness, magic_ok,
           hidden_after_move, back_again))

    # --- dodge, burn, sharpen ---------------------------------------------
    layer = win.engine.active_layer()
    canvas.brush_size = 30
    canvas.brush_hardness = 1.0
    canvas.brush_opacity = 1.0
    canvas.brush_roundness = 1.0
    win._select_tool("dodge")
    layer.rgba[:] = [0.4, 0.4, 0.4, 1.0]
    canvas._stroke_between((150, 120), (150, 120))
    dodge_v = float(layer.rgba[120, 150, 0])
    win._select_tool("burn")
    layer.rgba[:] = [0.4, 0.4, 0.4, 1.0]
    canvas._stroke_between((150, 120), (150, 120))
    burn_v = float(layer.rgba[120, 150, 0])
    check("dodge lightens and burn darkens",
          dodge_v > 0.45 and burn_v < 0.35, (dodge_v, burn_v))
    win._select_tool("dodge")
    hits = []
    real_dab = canvas._paint_dab

    def count_dab(*_args, **_kwargs):
        hits.append(1)

    canvas._paint_dab = count_dab
    try:
        canvas._stroke_between((150, 120), (150, 120))
    finally:
        canvas._paint_dab = real_dab
    check("a dodge click paints one dab", len(hits) == 1, len(hits))
    win._select_tool("sharpen")
    layer.rgba[:] = [0.5, 0.5, 0.5, 1.0]
    layer.rgba[:, :150] = [0.2, 0.2, 0.2, 1.0]
    before = layer.rgba.copy()
    canvas._stroke_between((150, 120), (150, 120))
    left = float(layer.rgba[120, 149, 0])
    right = float(layer.rgba[120, 151, 0])
    check("sharpen increases the edge contrast",
          (right - left) > 0.31 and not np.allclose(before, layer.rgba),
          (left, right))
    layer.rgba[:] = [0.5, 0.5, 0.5, 1.0]
    layer.rgba[:, :150] = [0.2, 0.2, 0.2, 1.0]
    canvas.brush_opacity = 1.0
    canvas._paint_dab(layer, 150, 120, blur=False)
    full_edge = (float(layer.rgba[120, 151, 0])
                 - float(layer.rgba[120, 149, 0]))
    layer.rgba[:] = [0.5, 0.5, 0.5, 1.0]
    layer.rgba[:, :150] = [0.2, 0.2, 0.2, 1.0]
    canvas.brush_opacity = 0.5
    canvas._paint_dab(layer, 150, 120, blur=False)
    half_edge = (float(layer.rgba[120, 151, 0])
                 - float(layer.rgba[120, 149, 0]))
    check("sharpen opacity ramps gently",
          full_edge - 0.3 > 0.1
          and (half_edge - 0.3) < 0.4 * (full_edge - 0.3),
          (full_edge, half_edge))
    canvas.brush_opacity = 1.0
    win._make_new_document(200, 200)
    canvas.fit_to_window()
    sync(win, app)
    layer = win.engine.active_layer()
    layer.rgba[:] = [0.4, 0.4, 0.4, 1.0]
    win._select_tool("dodge")
    press_pt = wp(100, 100)
    QTest.mousePress(canvas, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, press_pt)
    QTest.mouseMove(canvas, QPoint(press_pt.x() + 30, press_pt.y()))
    QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton,
                       Qt.KeyboardModifier.NoModifier,
                       QPoint(press_pt.x() + 30, press_pt.y()))
    mouse_dodge = float(layer.rgba[100, 110, 0])
    check("dodge works with the mouse", mouse_dodge > 0.45, mouse_dodge)
    win._make_new_document(200, 200)
    canvas.fit_to_window()
    sync(win, app)
    layer = win.engine.active_layer()
    win._select_tool("dodge")
    layer.locked = True
    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, wp(50, 50))
    locked_hint = "locked" in win.status_label.text()
    layer.locked = False
    layer.rgba[:] = 0.0
    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, wp(60, 60))
    clear_hint = "clear" in win.status_label.text()
    check("dodge explains a locked or clear layer",
          locked_hint and clear_hint, (locked_hint, clear_hint))
    win._make_new_document(1000, 1000)
    sync(win, app)
    layer = win.engine.active_layer()
    layer.rgba[:] = [0.4, 0.4, 0.4, 1.0]
    win._select_tool("dodge")
    canvas.brush_size = 2
    before_fp = win._layer_fingerprint()
    canvas._paint_dab(layer, 303, 303, dodge=True)
    after_fp = win._layer_fingerprint()
    check("a small dodge dab refreshes the preview",
          before_fp != after_fp)
    win._make_new_document(200, 200)
    sync(win, app)

    # --- layer effects ----------------------------------------------------
    win._make_new_document(120, 120)
    sync(win, app)
    lay = win.engine.active_layer()
    lay.rgba[:] = 0.0
    lay.rgba[40:80, 40:80] = [1.0, 0.0, 0.0, 1.0]
    eff = omp.default_effects()
    eff["stroke"]["on"] = True
    eff["stroke"]["width"] = 3
    eff["stroke"]["color"] = [0, 0, 255]
    lay.effects = eff
    shot = win.engine.render(1.0)
    check("stroke draws outside the layer",
          shot[38, 60][2] > 150 and shot[35, 60][2] < 60, shot[38, 60])

    # --- groups and clipping ---------------------------------------------
    base = np.zeros((120, 120, 4), np.float32)
    base[30:90, 30:90] = [1.0, 0.0, 0.0, 1.0]
    win.engine.layers = [omp.Layer("Base", base)]
    top = np.zeros((120, 120, 4), np.float32)
    top[:, :] = [0.0, 1.0, 0.0, 1.0]
    win.engine.layers.append(omp.Layer("Top", top))
    win.engine.layers[1].clipped = True
    clipped = win.engine.render(1.0)
    check("clipping keeps the top inside the base",
          clipped[60, 60][1] > 200 and clipped[5, 5][1] < 20, clipped[5, 5])
    win.engine.layers[1].clipped = False
    grp = win.engine.add_group("Test")
    win.engine.layers[1].group = grp
    win.engine.group_info(grp)["opacity"] = 0.5
    half = win.engine.render(1.0)
    check("group opacity halves the result", 100 < half[60, 60][1] < 160, half[60, 60])
    win.engine.group_info(grp)["visible"] = False
    hidden = win.engine.render(1.0)
    check("a hidden group is not drawn", hidden[60, 60][1] < 20, hidden[60, 60])

    # --- text -------------------------------------------------------------
    win.engine.add_text_layer("Test", (255, 255, 0), 40, (10, 10))
    text_layer = win.engine.active_layer()
    before = text_layer.rgba.copy()
    ok = win.engine.update_text_layer(text_layer, {"text": "Changed"})
    check("text layer can be edited", ok and text_layer.text_info["text"] == "Changed"
          and not np.array_equal(before, text_layer.rgba))
    dlg = omp.TextLayerDialog(text_layer.text_info)
    check("text dialog returns the values", dlg.result_info()["text"] == "Changed")
    dlg.deleteLater()

    # --- PSD round trip ---------------------------------------------------
    psd_path = os.path.join(TMP, "round.psd")
    win.engine.layers[0].name = "Square"
    win.engine.layers[1].blend_mode = "Screen"
    win.engine.export_psd(psd_path)
    parsed = omp.read_psd_layers(psd_path)
    check("PSD export makes a readable file",
          parsed is not None and parsed[0] == 120 and parsed[1] == 120,
          None if parsed is None else (parsed[0], parsed[1]))
    if parsed:
        names = [l.name for l in parsed[2]]
        check("PSD keeps layer names and blend mode",
              "Square" in names and parsed[2][1].blend_mode == "Screen", names)
        check("PSD keeps layer pixels",
              np.array_equal(parsed[2][0].rgba, win.engine.layers[0].rgba))

    # --- project file -----------------------------------------------------
    proj = os.path.join(TMP, "project.omp")
    win.engine.save_project(proj)
    before_render = win.engine.render(1.0).copy()
    win.engine.layers = []
    win.engine.groups = []
    win.engine.load_project(proj)
    check("project keeps groups, styles and pixels",
          win.engine.group_names() == ["Test"] and
          np.array_equal(before_render, win.engine.render(1.0)))

    # --- preview thread ---------------------------------------------------
    win.update_preview()
    win.wait_for_previews()
    for _ in range(20):
        app.processEvents()
    check("background preview sets the canvas",
          canvas.after_pixmap is not None and canvas.after_pixmap.width() > 0)

    # The preview merge is cached: a slider must still change the picture,
    # and a pixel edit must drop the cache.
    win._make_new_document(160, 160)
    sync(win, app)
    flat = win.engine.layers[0]
    flat.rgba[:, :, :] = [0.4, 0.4, 0.4, 1.0]
    win.engine.params["exposure"] = 0.0
    win.render_preview_now()
    base_px = canvas.after_pixmap.toImage().pixelColor(20, 20).getRgb()
    win.engine.params["exposure"] = 1.5
    win.render_preview_now()
    bright_px = canvas.after_pixmap.toImage().pixelColor(20, 20).getRgb()
    check("a slider change shows a new picture", bright_px[0] > base_px[0] + 20,
          (base_px, bright_px))
    win.engine.params["exposure"] = 0.0
    win.render_preview_now()
    flat.rgba[:, :, :3] = [0.0, 0.0, 0.9]
    win.render_preview_now()
    blue_px = canvas.after_pixmap.toImage().pixelColor(20, 20).getRgb()
    check("a pixel edit drops the cached merge", blue_px[2] > base_px[2] + 20,
          (base_px, blue_px))

    # --- batch ------------------------------------------------------------
    srcs = []
    for i in range(2):
        path = os.path.join(TMP, f"batch_{i}.png")
        Image.fromarray(np.full((60, 80, 3), 30 + i * 40, np.uint8)).save(path)
        srcs.append(path)
    batch = omp.BatchDialog()
    batch._add_file_paths(srcs)
    batch.out_dir = os.path.join(TMP, "out")
    batch.spin_percent.setValue(50)
    done = batch.run_batch()
    check("batch writes every file", done == 2 and len(os.listdir(batch.out_dir)) == 2, done)
    size = Image.open(os.path.join(batch.out_dir, sorted(os.listdir(batch.out_dir))[0])).size
    check("batch resizes", size == (40, 30), size)
    batch.deleteLater()

    # --- actions ----------------------------------------------------------
    win.recording = True
    win.engine.active_layer_idx = 0
    win._filter("sharpen", False)
    win.recording = False
    check("actions record a step", len(win.recorded_steps) == 1, win.recorded_steps)
    played = win.play_actions(win.recorded_steps)
    check("actions play back", played == 1, played)

    # --- history ----------------------------------------------------------
    win._make_new_document(80, 80)
    win._push_history()
    win._push_history()
    check("history shares unchanged layers",
          win.history[0]["layers"][0].rgba is win.history[1]["layers"][0].rgba)
    for _ in range(60):
        win._push_history()
    check("history keeps at most 40 steps", len(win.history) == 40, len(win.history))

    # --- autosave ---------------------------------------------------------
    win._dirty = True
    saved = win._autosave()
    check("autosave writes a recovery file", saved and os.path.exists(win.autosave_path))
    win._clear_autosave()
    check("autosave can be cleared", not os.path.exists(win.autosave_path))

    # --- canvas view ------------------------------------------------------
    canvas.fit_to_window()
    canvas.guides_v = [40.0]
    canvas.guides_h = [20.0]
    canvas.view_scale = 1.0
    check("guides snap a point", canvas._snap(42, 18) == (40.0, 20.0), canvas._snap(42, 18))
    canvas.crop_aspect = (1, 1)
    cx, cy = canvas._crop_corner((10, 10), (50, 20))
    check("crop ratio keeps a square", abs((cx - 10) - (cy - 10)) <= 1, (cx, cy))
    canvas.crop_aspect = None
    canvas.stab_amount = 80
    canvas._stable_pt = None
    canvas._stabilize((0, 0))
    check("stabilizer lags the cursor", canvas._stabilize((100, 0))[0] < 100)
    canvas.stab_amount = 0
    canvas.rotate_view(90)
    check("view rotation is stored", canvas.rotation == 90.0, canvas.rotation)
    canvas.reset_view()

    # --- layout -----------------------------------------------------------
    bad = []
    for b in win.findChildren(QPushButton):
        if b.isVisible() and b.text() and b.sizeHint().width() - b.width() > 2:
            bad.append(("button", b.text()))
    for cb in win.findChildren(QComboBox):
        if cb.isVisible() and cb.sizeHint().width() - cb.width() > 2:
            bad.append(("combo", cb.currentText()))
    check("no clipped controls", not bad, bad[:4])

    # --- layer eye ---------------------------------------------------------
    win._make_new_document(200, 150)
    win._create_blank_layer()
    win.refresh_layer_list()
    top_index = win.engine.active_layer_idx
    lower = win.layer_list.item(1)
    lower_index = lower.data(Qt.ItemDataRole.UserRole)
    rect = win.layer_list.visualItemRect(lower)
    QTest.mouseClick(win.layer_list.viewport(), Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier,
                     QPoint(rect.left() + 6, rect.center().y()))
    eye_hid = (not win.engine.layers[lower_index].visible
               and win.engine.active_layer_idx == top_index
               and win.layer_list.item(1).text().startswith("[  ]"))
    rect = win.layer_list.visualItemRect(win.layer_list.item(1))
    eye_edge = rect.left() + win.layer_list.eye_zone_width(win.layer_list.item(1)) - 2
    QTest.mouseClick(win.layer_list.viewport(), Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier,
                     QPoint(eye_edge, rect.center().y()))
    check("eye click shows and hides a layer",
          eye_hid and win.engine.layers[lower_index].visible
          and win.engine.active_layer_idx == top_index,
          (eye_hid, win.engine.layers[lower_index].visible))
    rect = win.layer_list.visualItemRect(win.layer_list.item(1))
    QTest.mouseClick(win.layer_list.viewport(), Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier,
                     QPoint(rect.left() + 70, rect.center().y()))
    check("a layer name click still selects the layer",
          win.engine.active_layer_idx == lower_index,
          win.engine.active_layer_idx)
    for _ in range(12):
        win.engine.add_blank_layer()
    win.refresh_layer_list()
    app.processEvents()
    bar = win.layer_list.verticalScrollBar()
    bar.setValue(bar.maximum())
    before_scroll = bar.value()
    last_item = win.layer_list.item(win.layer_list.count() - 1)
    rect = win.layer_list.visualItemRect(last_item)
    QTest.mouseClick(win.layer_list.viewport(), Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier,
                     QPoint(rect.left() + 6, rect.center().y()))
    check("eye click keeps the list scroll position",
          before_scroll > 0 and bar.value() == before_scroll,
          (before_scroll, bar.value()))
    bar.setValue(0)
    top_visible = win.engine.layers[-1].visible
    rect = win.layer_list.visualItemRect(win.layer_list.item(0))
    QTest.mouseClick(win.layer_list.viewport(), Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier,
                     QPoint(rect.left() + 6, rect.center().y()))
    win.undo()
    check("undo restores layer visibility",
          win.engine.layers[-1].visible == top_visible
          and len(win.engine.layers) == 14,
          (win.engine.layers[-1].visible, len(win.engine.layers)))

    # --- marquee, cut and paste -------------------------------------------
    win._make_new_document(120, 120)
    sync(win, app)
    canvas.fit_to_window()
    app.processEvents()
    canvas.repaint()
    app.processEvents()
    win._select_tool("marquee")
    base_layer = win.engine.active_layer()
    base_layer.rgba[:] = 0.0
    base_layer.rgba[30:90, 30:90] = [1.0, 0.0, 0.0, 1.0]
    r = canvas.image_draw_rect

    def mwp(px, py):
        return QPoint(int(r.x() + px / 120.0 * r.width()),
                      int(r.y() + py / 120.0 * r.height()))

    QTest.mousePress(canvas, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, mwp(40, 40))
    QTest.mouseMove(canvas, mwp(80, 80))
    QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton,
                       Qt.KeyboardModifier.NoModifier, mwp(80, 80))
    app.processEvents()
    bounds = win.engine.selection_bounds()
    drag_ok = bounds is not None and all(abs(a - b) <= 2 for a, b in
                                         zip(bounds, (40, 40, 80, 80)))
    check("marquee drag makes a selection",
          drag_ok and "Selection" in win.status_label.text()
          and ".0" not in win.status_label.text(),
          (bounds, win.status_label.text()))
    sel_w = bounds[2] - bounds[0]
    sel_h = bounds[3] - bounds[1]
    sel_x, sel_y = (bounds[0] + bounds[2]) // 2, (bounds[1] + bounds[3]) // 2

    win.copy_layer()
    patch = win.clip_patch
    patch_ok = (patch is not None and patch["x"] == bounds[0]
                and patch["y"] == bounds[1]
                and patch["rgba"].shape[:2] == (sel_h, sel_w)
                and float(patch["rgba"][:, :, 3].min()) > 0.5)
    check("copy takes only the selection", patch_ok,
          None if patch is None else (patch["x"], patch["y"], patch["rgba"].shape))

    layers_before = len(win.engine.layers)
    win._cut_to_layer()
    base_layer = win.engine.layers[0]
    cut_layer = win.engine.active_layer()
    cut_ok = (len(win.engine.layers) == layers_before + 1
              and cut_layer is not base_layer
              and win.engine.active_layer_idx == 1
              and "Cut" in cut_layer.name
              and base_layer.rgba[sel_y, sel_x, 3] < 0.01
              and base_layer.rgba[35, 35, 3] > 0.99
              and cut_layer.rgba[sel_y, sel_x, 3] > 0.99
              and cut_layer.rgba[sel_y, sel_x, 0] > 0.9
              and cut_layer.rgba[35, 35, 3] < 0.01
              and win.clip_patch is not None)
    check("cut moves the selection to a new layer", cut_ok,
          (cut_layer.name, base_layer.rgba[sel_y, sel_x, 3],
           cut_layer.rgba[sel_y, sel_x]))

    before_layers = len(win.engine.layers)
    win.paste_layer()
    top = win.engine.active_layer()
    paste_ok = (len(win.engine.layers) == before_layers + 1
                and "Selection" in top.name
                and top.rgba[sel_y, sel_x, 3] > 0.99
                and top.rgba[sel_y, sel_x, 0] > 0.9
                and top.rgba[35, 35, 3] < 0.01)
    check("paste puts the selection back as a new layer", paste_ok,
          (top.name, top.rgba[sel_y, sel_x], top.rgba[35, 35]))

    win.undo()
    win.undo()
    restored = win.engine.layers[0]
    check("undo brings the cut pixels back",
          restored.rgba[sel_y, sel_x, 3] > 0.99,
          restored.rgba[sel_y, sel_x])

    win.engine.set_rect_selection((20, 20, 60, 60))
    win.after_selection_change()
    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, mwp(10, 10))
    app.processEvents()
    check("a marquee click clears the selection",
          win.engine.selection is None, win.engine.selection is None)

    win.engine.set_rect_selection((10, 10, 30, 30))
    win.after_selection_change()
    QTest.mousePress(canvas, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, mwp(40, 40))
    QTest.mouseMove(canvas, mwp(90, 90))
    canvas.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape,
                                   Qt.KeyboardModifier.NoModifier))
    QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton,
                       Qt.KeyboardModifier.NoModifier, mwp(90, 90))
    app.processEvents()
    check("Escape cancels a marquee drag", win.engine.selection is None,
          win.engine.selection_bounds())

    far = canvas._widget_to_image_coords(QPoint(r.left() - 80, r.top() - 80), clamp=True)
    inside = canvas._widget_to_image_coords(QPoint(r.left() - 80, r.top() - 80))
    check("a marquee drag can reach the picture edge",
          far == (0, 0) and inside is None, (far, inside))

    win.engine.clear_selection()
    win.copy_layer()
    whole_ok = win.clip_layer is not None and win.clip_patch is None
    n_layers = len(win.engine.layers)
    win.paste_layer()
    check("copy and paste without a selection uses the layer",
          whole_ok and len(win.engine.layers) == n_layers + 1,
          len(win.engine.layers))

    win.engine.active_layer_idx = 0
    win.engine.layers[0].locked = True
    win.engine.set_rect_selection((20, 20, 50, 50))
    n_layers = len(win.engine.layers)
    win._cut_to_layer()
    locked_ok = (win.engine.layers[0].rgba[35, 35, 3] > 0.99
                 and "locked" in win.status_label.text()
                 and len(win.engine.layers) == n_layers)
    win.engine.layers[0].locked = False
    check("cut on a locked layer changes nothing", locked_ok,
          (win.engine.layers[0].rgba[35, 35, 3], win.status_label.text()))

    win.engine.clear_selection()
    n_layers = len(win.engine.layers)
    win.engine.active_layer_idx = 0
    win._cut_to_layer()
    check("cut without a selection asks for one",
          len(win.engine.layers) == n_layers
          and "marquee" in win.status_label.text(),
          win.status_label.text())

    win.engine.layers[0].rgba[:] = 0.0
    win.engine.set_rect_selection((20, 20, 60, 60))
    canvas.brush_size = 20
    canvas._paint_dab(win.engine.layers[0], 30, 30)
    canvas._paint_dab(win.engine.layers[0], 80, 80)
    check("brush paint stays inside the marquee",
          win.engine.layers[0].rgba[30, 30, 3] > 0.2
          and win.engine.layers[0].rgba[80, 80, 3] < 0.01,
          (win.engine.layers[0].rgba[30, 30, 3],
           win.engine.layers[0].rgba[80, 80, 3]))
    win.engine.clear_selection()
    win.after_selection_change()

    # --- lasso cuts to a new layer ---------------------------------------
    win._make_new_document(120, 120)
    sync(win, app)
    canvas.fit_to_window()
    app.processEvents()
    canvas.repaint()
    app.processEvents()
    lasso_base = win.engine.active_layer()
    lasso_base.rgba[:] = 0.0
    lasso_base.rgba[20:100, 20:100] = [0.0, 0.0, 1.0, 1.0]
    win._select_tool("lasso")
    r = canvas.image_draw_rect

    def lwp(px, py):
        return QPoint(int(r.x() + px / 120.0 * r.width()),
                      int(r.y() + py / 120.0 * r.height()))

    QTest.mousePress(canvas, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, lwp(40, 40))
    QTest.mouseMove(canvas, lwp(80, 40))
    QTest.mouseMove(canvas, lwp(80, 80))
    QTest.mouseMove(canvas, lwp(40, 80))
    QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton,
                       Qt.KeyboardModifier.NoModifier, lwp(40, 80))
    app.processEvents()
    lasso_ok = (win.engine.selection_bounds() is not None
                and "Lasso selection" in win.status_label.text())
    win._cut_to_layer()
    lasso_top = win.engine.active_layer()
    lasso_ok = (lasso_ok and len(win.engine.layers) == 2
                and "Cut" in lasso_top.name
                and lasso_top.rgba[60, 60, 3] > 0.99
                and lasso_top.rgba[60, 60, 2] > 0.9
                and win.engine.layers[0].rgba[60, 60, 3] < 0.01)
    check("lasso selection cuts to a new layer", lasso_ok,
          (win.status_label.text(), len(win.engine.layers)))

    # --- clipped layer cut keeps the look --------------------------------
    win._make_new_document(120, 120)
    sync(win, app)
    cbase = win.engine.active_layer()
    cbase.rgba[:] = 0.0
    cbase.rgba[30:70, 30:70] = [1.0, 0.0, 0.0, 1.0]
    ctop_rgba = np.zeros((120, 120, 4), np.float32)
    ctop_rgba[20:80, 20:80] = [0.0, 1.0, 0.0, 1.0]
    ctop = omp.Layer("Clipped", ctop_rgba)
    ctop.clipped = True
    win.engine.layers.append(ctop)
    win.engine.active_layer_idx = 1
    before_clip = win.engine.render(1.0).copy()
    win.engine.set_rect_selection((20, 20, 80, 80))
    win.after_selection_change()
    win._cut_to_layer()
    after_clip = win.engine.render(1.0)
    clip_diff = int(np.abs(before_clip.astype(int) - after_clip.astype(int)).max())
    check("cut on a clipped layer keeps the look",
          clip_diff == 0 and len(win.engine.layers) == 3
          and not win.engine.active_layer().clipped,
          (clip_diff, len(win.engine.layers)))

    # --- text layer becomes raster on cut --------------------------------
    win._make_new_document(120, 120)
    sync(win, app)
    win.engine.add_text_layer("AB", (255, 255, 0), 40, (5, 5))
    tex = win.engine.active_layer()
    win.engine.set_rect_selection((0, 0, 120, 120))
    win.after_selection_change()
    win._cut_to_layer()
    check("cut on a text layer makes it a raster layer",
          tex.text_info is None and tex.name.endswith("(raster)")
          and len(win.engine.layers) == 3,
          (tex.name, tex.text_info is None, len(win.engine.layers)))

    # --- right-click menu -------------------------------------------------
    win._make_new_document(120, 120)
    sync(win, app)
    canvas.fit_to_window()
    app.processEvents()
    canvas.repaint()
    app.processEvents()
    menu_doc = win.engine.active_layer()
    menu_doc.rgba[:] = 0.0
    menu_doc.rgba[30:90, 30:90] = [1.0, 0.0, 0.0, 1.0]
    win._select_tool("brush")
    menu = win.build_canvas_context_menu((60, 70))
    acts = all_actions(menu)
    texts = [a.text() for a in acts]
    pick_act = next((a for a in acts if a.text() == "Pick Foreground Color Here"), None)
    if pick_act is not None:
        pick_act.trigger()
    brush_ok = (texts and "Brush" in texts[0] and "60, 70 px" in texts[0]
                and "Larger Brush" in texts and "Smaller Brush" in texts
                and "Brush Presets" in texts
                and "Select" in texts and "Layer" in texts and "View" in texts
                and "Pick Background Color Here" in texts
                and pick_act is not None
                and win.canvas.brush_color == (255, 0, 0))
    menu.deleteLater()
    app.processEvents()
    check("right-click menu follows the brush tool", brush_ok,
          (texts[:4], win.canvas.brush_color))

    win._select_tool("marquee")
    win.engine.set_rect_selection((40, 40, 80, 80))
    win.after_selection_change()
    menu = win.build_canvas_context_menu((60, 60))
    acts = all_actions(menu)
    cut_act = next((a for a in acts if a.text().startswith("Cut to New Layer")), None)
    copy_act = next((a for a in acts if a.text().startswith("Copy Selection")), None)
    crop_act = next((a for a in acts if a.text().startswith("Crop to Selection")), None)
    deselect_act = next((a for a in acts if a.text().startswith("Deselect")), None)
    marquee_ok = (cut_act is not None and cut_act.isEnabled()
                  and copy_act is not None and copy_act.isEnabled()
                  and crop_act is not None and crop_act.isEnabled()
                  and deselect_act is not None and deselect_act.isEnabled())
    layers_before = len(win.engine.layers)
    if cut_act is not None:
        cut_act.trigger()
    marquee_ok = marquee_ok and len(win.engine.layers) == layers_before + 1
    menu.deleteLater()
    app.processEvents()
    check("right-click menu follows the marquee tool", marquee_ok,
          (layers_before, len(win.engine.layers)))

    win._select_tool("pen")
    win.canvas.pen_nodes = [{"p": (10, 10), "in": None, "out": None},
                            {"p": (50, 10), "in": None, "out": None},
                            {"p": (50, 50), "in": None, "out": None}]
    menu = win.build_canvas_context_menu((20, 20))
    acts = all_actions(menu)
    fill_on = next((a for a in acts if a.text() == "Fill Path"), None)
    pen_ok = fill_on is not None and fill_on.isEnabled()
    menu.deleteLater()
    win.canvas._clear_path()
    menu = win.build_canvas_context_menu((20, 20))
    acts = all_actions(menu)
    fill_off = next((a for a in acts if a.text() == "Fill Path"), None)
    pen_ok = pen_ok and fill_off is not None and not fill_off.isEnabled()
    menu.deleteLater()
    app.processEvents()
    check("right-click pen menu follows the path", pen_ok)
    menu = win.build_canvas_context_menu((20, 20))
    acts = all_actions(menu)
    color_act = next((a for a in acts if a.text() == "Pen Color..."), None)
    pick_act = next((a for a in acts if a.text() == "Pick Pen Color Here"), None)
    new_act = next((a for a in acts if a.text() == "New Path"), None)
    check("pen menu has a color picker",
          color_act is not None and pick_act is not None and new_act is not None)
    menu.deleteLater()
    pen_btn = getattr(win, "btn_pen_color", None)
    old_color = canvas.brush_color
    canvas.brush_color = (0, 255, 0)
    win.update_swatches()
    check("pen options have a color button",
          pen_btn is not None and "#00ff00" in pen_btn.styleSheet(),
          None if pen_btn is None else pen_btn.styleSheet())
    canvas.brush_color = old_color
    win.update_swatches()

    win._select_tool("text")
    win.engine.add_text_layer("Menu", (255, 255, 0), 30, (10, 10))
    menu = win.build_canvas_context_menu((30, 40))
    acts = all_actions(menu)
    add_text = next((a for a in acts if a.text().startswith("Add Text Here")), None)
    edit_text = next((a for a in acts if a.text().startswith("Edit Text Layer")), None)
    text_ok = (add_text is not None and add_text.isEnabled()
               and edit_text is not None and edit_text.isEnabled())
    menu.deleteLater()
    app.processEvents()
    check("right-click menu follows the text tool", text_ok)

    win._select_tool("crop")
    win.canvas.selection_rect = (20, 20, 80, 80)
    menu = win.build_canvas_context_menu((50, 50))
    acts = all_actions(menu)
    apply_act = next((a for a in acts if a.text().startswith("Apply Crop")), None)
    cancel_act = next((a for a in acts if a.text() == "Cancel Crop"), None)
    ratio_act = next((a for a in acts if a.text() == "Crop Ratio"), None)
    crop_ok = (apply_act is not None and apply_act.isEnabled()
               and cancel_act is not None and cancel_act.isEnabled()
               and ratio_act is not None)
    menu.deleteLater()
    win.canvas.selection_rect = None
    app.processEvents()
    check("right-click menu follows the crop tool", crop_ok)

    win._select_tool("zoom")
    menu = win.build_canvas_context_menu((60, 60))
    acts = all_actions(menu)
    fit_act = next((a for a in acts if a.text().startswith("Fit on Screen")), None)
    actual_act = next((a for a in acts if a.text().startswith("Actual Pixels")), None)
    zoom_ok = fit_act is not None and actual_act is not None
    menu.deleteLater()
    app.processEvents()
    check("right-click menu follows the zoom tool", zoom_ok)

    win._select_tool("clone")
    menu = win.build_canvas_context_menu((60, 60))
    acts = all_actions(menu)
    clone_act = next((a for a in acts if a.text() == "Set Clone Source Here"), None)
    if clone_act is not None:
        clone_act.trigger()
    clone_ok = clone_act is not None and win.canvas.clone_source == (60, 60)
    menu.deleteLater()
    app.processEvents()
    check("right-click clone menu sets the source", clone_ok)

    win._make_new_document(120, 120)
    sync(win, app)
    click_layer = win.engine.active_layer()
    click_layer.rgba[:] = 0.0
    click_layer.rgba[30:90, 30:90] = [1.0, 0.0, 0.0, 1.0]
    win.canvas.brush_color = (0, 255, 0)
    win._select_tool("bucket")
    menu = win.build_canvas_context_menu((60, 60))
    acts = all_actions(menu)
    fill_here = next((a for a in acts if a.text() == "Fill Similar Area Here"), None)
    if fill_here is not None:
        fill_here.trigger()
    menu.deleteLater()
    bucket_ok = (fill_here is not None
                 and click_layer.rgba[60, 60, 3] > 0.9
                 and click_layer.rgba[60, 60, 1] > 0.9
                 and click_layer.rgba[20, 20, 1] < 0.1)
    check("right-click bucket fills the area", bucket_ok,
          None if fill_here is None else click_layer.rgba[60, 60])

    win._select_tool("wand")
    menu = win.build_canvas_context_menu((60, 60))
    acts = all_actions(menu)
    select_here = next((a for a in acts if a.text() == "Select Similar Area Here"), None)
    if select_here is not None:
        select_here.trigger()
    menu.deleteLater()
    wand_bounds = win.engine.selection_bounds()
    wand_ok = (select_here is not None and wand_bounds is not None
               and all(abs(a - b) <= 2 for a, b in
                       zip(wand_bounds, (30, 30, 90, 90))))
    check("right-click wand selects the area", wand_ok, wand_bounds)

    win._select_tool("magic_eraser")
    menu = win.build_canvas_context_menu((60, 60))
    acts = all_actions(menu)
    erase_here = next((a for a in acts if a.text() == "Erase Similar Area Here"), None)
    if erase_here is not None:
        erase_here.trigger()
    menu.deleteLater()
    erase_ok = erase_here is not None and click_layer.rgba[60, 60, 3] < 0.01
    check("right-click magic eraser erases the area", erase_ok,
          None if erase_here is None else click_layer.rgba[60, 60])

    win._select_tool("marquee")
    sent = []
    old_show = win.show_canvas_context_menu
    win.show_canvas_context_menu = lambda gp, pt: sent.append((gp, pt))
    r = canvas.image_draw_rect
    pos = QPoint(int(r.x() + 60 / 120.0 * r.width()),
                 int(r.y() + 70 / 120.0 * r.height()))
    gpos = canvas.mapToGlobal(pos)
    event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, pos, gpos)
    QApplication.sendEvent(canvas, event)
    bg_before = canvas.bg_color
    QTest.mousePress(canvas, Qt.MouseButton.RightButton,
                     Qt.KeyboardModifier.NoModifier, pos)
    press_ok = canvas.bg_color == bg_before and canvas.drag_start_pt is None
    QTest.mouseRelease(canvas, Qt.MouseButton.RightButton,
                       Qt.KeyboardModifier.NoModifier, pos)
    win.show_canvas_context_menu = old_show
    app.processEvents()
    dispatch_ok = bool(sent) and all(abs(pt[0] - 60) <= 2 and abs(pt[1] - 70) <= 2
                                     for gp, pt in sent)
    check("right-click opens the tool menu on the image",
          dispatch_ok and press_ok, (sent, canvas.bg_color, bg_before))

    # Every tool must offer at least one of its own actions, with no double lines.
    tool_bad = []
    for tool_key in [t[2] for t in omp.DEFAULT_TOOLS]:
        win._select_tool(tool_key)
        menu = win.build_canvas_context_menu((40, 40))
        acts = menu.actions()
        common_exact = {"Select", "Layer", "View",
                        "Pick Foreground Color Here", "Pick Background Color Here"}
        common_prefix = ("Undo (", "Redo (", "Copy Selection", "Copy Layer",
                         "Cut to New Layer", "Paste as Layer",
                         "Fill Selection", "Fill Layer", "Clear Selected Pixels")
        own = [a for a in acts[1:]
               if not a.isSeparator() and a.text()
               and a.text() not in common_exact
               and not a.text().startswith(common_prefix)]
        doubles = any(acts[i].isSeparator() and acts[i + 1].isSeparator()
                      for i in range(len(acts) - 1))
        if not own or doubles:
            tool_bad.append((tool_key, len(own), doubles))
        menu.deleteLater()
    app.processEvents()
    check("every tool has its own right-click actions", not tool_bad, tool_bad)

    # --- pen line stays after a tool change ------------------------------
    win._make_new_document(160, 160)
    canvas.fit_to_window()
    app.processEvents()
    win.engine.active_layer().rgba[:] = [0.0, 0.0, 0.0, 1.0]
    win.engine.selection = None
    win.after_selection_change()
    sync(win, app)
    canvas.pen_nodes = [{"p": (20, 80), "in": None, "out": None},
                        {"p": (140, 80), "in": None, "out": None}]
    canvas.pen_selected = None
    win._select_tool("brush")
    canvas.brush_color = (255, 0, 0)
    canvas.repaint()
    app.processEvents()
    r = canvas.image_draw_rect

    def cpt(px, py):
        return QPoint(int(r.x() + px / 160.0 * r.width()),
                      int(r.y() + py / 160.0 * r.height()))

    def scan_px(image, cx, cy, rad, pred):
        dpr = max(1.0, float(image.devicePixelRatio()))
        n = 0
        for yy in range(int((cy - rad) * dpr), int((cy + rad) * dpr) + 1):
            for xx in range(int((cx - rad) * dpr), int((cx + rad) * dpr) + 1):
                if 0 <= xx < image.width() and 0 <= yy < image.height():
                    c = image.pixelColor(xx, yy)
                    if pred(c):
                        n += 1
        return n

    mid = cpt(80, 80)
    node = cpt(20, 80)
    img = canvas.grab().toImage()

    def is_red(c):
        return c.red() > 200 and c.green() < 80 and c.blue() < 80

    line_px = scan_px(img, mid.x(), mid.y(), 3, is_red)
    guide_px = scan_px(img, node.x(), node.y(), 5,
                       lambda c: c.red() > 230 and c.green() > 230
                       and c.blue() > 230)
    check("pen line stays and uses the pen color",
          line_px > 0 and guide_px == 0, (line_px, guide_px))
    win._select_tool("pen")
    canvas.repaint()
    app.processEvents()
    img = canvas.grab().toImage()
    guide_pen = scan_px(img, node.x(), node.y(), 5,
                        lambda c: c.red() > 230 and c.green() > 230
                        and c.blue() > 230)
    check("pen guides show only for the pen tool", guide_pen > 0, guide_pen)
    canvas.pen_nodes = [{"p": (20, 20), "in": None, "out": None},
                        {"p": (140, 20), "in": None, "out": None}]
    canvas.repaint()
    app.processEvents()
    img = canvas.grab().toImage()
    mid2 = cpt(80, 20)
    first_line = scan_px(img, mid.x(), mid.y(), 3, is_red)
    second_line = scan_px(img, mid2.x(), mid2.y(), 3, is_red)
    check("both pen lines show on the picture",
          first_line > 0 and second_line > 0, (first_line, second_line))
    canvas._clear_path()
    win._make_new_document(120, 120)
    check("a new canvas clears the pen path", not canvas.has_path(),
          len(canvas.pen_nodes))
    canvas.pen_nodes = [{"p": (10, 10), "in": None, "out": None},
                        {"p": (50, 10), "in": None, "out": None}]
    doc = win._capture_doc()
    canvas._clear_path()
    win._apply_doc(doc)
    check("a tab keeps its own pen path", len(canvas.pen_nodes) == 2,
          len(canvas.pen_nodes))
    canvas._clear_path()

    # --- pen color reaches the picture -----------------------------------
    win._make_new_document(120, 120)
    win.canvas._clear_path()
    layer = win.engine.active_layer()
    layer.rgba[:] = [0.0, 0.0, 0.0, 1.0]
    win.canvas.pen_nodes = [{"p": (20, 20), "in": None, "out": None},
                            {"p": (100, 20), "in": None, "out": None},
                            {"p": (100, 100), "in": None, "out": None}]
    win.canvas.brush_color = (255, 0, 0)
    win.canvas.brush_size = 10
    win.canvas.brush_opacity = 1.0
    win.path_stroke()
    stroke_rgb = [round(float(v), 3) for v in layer.rgba[20, 60, :3]]
    check("pen stroke uses the pen color",
          stroke_rgb[0] > 0.9 and stroke_rgb[1] < 0.1 and stroke_rgb[2] < 0.1,
          stroke_rgb)
    layer.rgba[:] = [0.0, 0.0, 0.0, 1.0]
    win.canvas.pen_nodes = [{"p": (20, 20), "in": None, "out": None},
                            {"p": (100, 20), "in": None, "out": None},
                            {"p": (100, 100), "in": None, "out": None}]
    win.canvas.brush_color = (0, 255, 0)
    win.path_fill()
    fill_rgb = [round(float(v), 3) for v in layer.rgba[50, 80, :3]]
    check("pen fill uses the pen color",
          fill_rgb[1] > 0.9 and fill_rgb[0] < 0.1 and fill_rgb[2] < 0.1,
          fill_rgb)

    # --- converter --------------------------------------------------------
    src = os.path.join(TMP, "conv.png")
    Image.fromarray(np.full((30, 30, 3), 120, np.uint8)).save(src)
    wrote = 0
    for fmt, ext in (("JPEG", ".jpg"), ("WEBP", ".webp"), ("TIFF", ".tiff")):
        try:
            out = omp.convert_image_file(src, TMP, fmt, ext, quality=90)
            wrote += 1 if out and os.path.exists(out) else 0
        except Exception as exc:
            print("  converter error:", exc)
    check("converter writes three formats", wrote == 3, wrote)

    # --- image to 3D -----------------------------------------------------
    dlg = omp.ObjectExportDialog(320, 240, has_clear=True)
    label_before = dlg.lbl_base.text()
    dlg.chk_same.setChecked(True)
    same_on = dlg.result_values()["same"]
    dlg.chk_flat.setChecked(True)
    same_flat = dlg.result_values()["same"]
    note = dlg.lbl_flat_note.text()
    depth_off = not dlg.spin_depth.isEnabled()
    stretch_off = not dlg.chk_stretch.isEnabled()
    dlg.spin_base.setValue(0.0)
    min_thick = dlg.spin_base.minimum()
    check("same thickness works with flat top",
          same_on and same_flat and dlg.chk_same.isEnabled()
          and label_before == "Base thickness:"
          and dlg.lbl_base.text() == "Thickness:"
          and "as thick as" in note and depth_off and stretch_off
          and abs(min_thick - 0.2) < 1e-9,
          (same_on, same_flat, note, depth_off, stretch_off, min_thick))

    # --- speed and memory -------------------------------------------------
    check("all CPU cores are offered",
          omp.ENGINE_INFO["cores"] == (os.cpu_count() or 1)
          and omp.ENGINE_INFO["threads"] == omp.CPU_CORES,
          omp.ENGINE_INFO)

    check("a small computer starts in Fast mode, a strong one in Maximum",
          omp.default_performance_mode(2, 4.0) == "fast"
          and omp.default_performance_mode(8, 4.0) == "fast"
          and omp.default_performance_mode(8, 16.0) == "balanced"
          and omp.default_performance_mode(16, 32.0) == "maximum"
          and omp.default_performance_mode(16, 16.0) == "maximum"
          and omp.default_performance_mode(8, 32.0) == "maximum"
          and omp.DEFAULT_PERFORMANCE in omp.PERFORMANCE_LABELS,
          (omp.DEFAULT_PERFORMANCE, omp.RAM_GB, omp.CPU_CORES))

    small_scale = omp.performance_multiplier(4, 8.0)
    big_scale = omp.performance_multiplier(64, 128.0)
    expected_max = tuple(int(value * omp.performance_multiplier())
                         for value in (32_000_000, 64_000_000))
    check("preview caps grow with a strong computer and never shrink",
          small_scale == 1.0 and big_scale > 2.0
          and omp.performance_multiplier(16, 16.0) >= 1.0
          and omp.performance_caps("maximum") == expected_max
          and omp.performance_caps("fast")[0] < omp.performance_caps("maximum")[0],
          (small_scale, big_scale, expected_max, omp.performance_caps("maximum")))

    saved_ram = omp.RAM_GB
    saved_cores = omp.CPU_CORES
    try:
        omp.RAM_GB = 8.0
        small_budget = omp.export_memory_budget()
        omp.RAM_GB = 128.0
        big_budget = omp.export_memory_budget()
        omp.CPU_CORES = 4
        small_work = omp.process_export_min_work()
        omp.CPU_CORES = 64
        big_work = omp.process_export_min_work()
    finally:
        omp.RAM_GB = saved_ram
        omp.CPU_CORES = saved_cores
    check("export memory and process work follow the computer",
          small_budget == 1024 ** 3 and big_budget == 16 * 1024 ** 3
          and small_work == 120_000_000 and big_work == 1_920_000_000,
          (small_budget, big_budget, small_work, big_work))

    old_worker = omp._GPU_SPEED_THREAD.get("thread")
    if old_worker is not None and old_worker.is_alive():
        old_worker.join(2.0)
    saved_speed = dict(omp.GPU_SPEED)
    try:
        omp.GPU_SPEED.update(cpu=2.0, base=0.5, hue=3.0, detail=4.0,
                             checked=True, busy=False)
        scaled_params = dict(omp.TONE_COLOUR_NEUTRAL)
        scaled_params.update(saturation=1.2, hue=15.0, clarity=0.4)
        use_hue, use_detail, _handled, cpu_cost, card_cost = \
            omp.gpu_planned_steps(scaled_params)
        want_cpu = 2.0 * (omp.GPU_CPU_COST["saturation"]
                          + omp.GPU_CPU_COST["hue"]
                          + omp.GPU_CPU_COST["clarity"])
        want_card = (omp.GPU_BASE_COST * 0.5 + omp.GPU_HUE_COST * 3.0
                     + omp.GPU_DETAIL_COST * 4.0)
        check("the cost model scales the CPU and card with the computer",
              use_hue and use_detail
              and abs(cpu_cost - want_cpu) < 1e-12
              and abs(card_cost - want_card) < 1e-12,
              (cpu_cost, want_cpu, card_cost, want_card))

        sat_params = dict(omp.TONE_COLOUR_NEUTRAL)
        sat_params["saturation"] = 1.2
        omp.GPU_SPEED.update(cpu=0.5, base=2.0, hue=1.0, detail=1.0)
        slow_route = omp.gpu_work_is_faster(sat_params)
        omp.GPU_SPEED.update(cpu=2.0, base=0.5, hue=1.0, detail=1.0)
        fast_route = omp.gpu_work_is_faster(sat_params)
        check("the measured scales change the card route",
              not slow_route and fast_route, (slow_route, fast_route))

        omp.GPU_SPEED.update(cpu=1.0, base=1.0, hue=1.0, detail=1.0)
        normal_limit = omp.gpu_min_pixels()
        omp.GPU_SPEED.update(cpu=1.0, base=0.25, hue=1.0, detail=1.0)
        fast_card_limit = omp.gpu_min_pixels()
        omp.GPU_SPEED.update(cpu=1.0, base=4.0, hue=1.0, detail=1.0)
        slow_card_limit = omp.gpu_min_pixels()
        check("the automatic card size follows the speed scales",
              fast_card_limit < normal_limit < slow_card_limit,
              (fast_card_limit, normal_limit, slow_card_limit))
    finally:
        omp.GPU_SPEED.clear()
        omp.GPU_SPEED.update(saved_speed)

    saved_test = omp._measure_gpu_speed_unlocked
    started = {}

    def slow_test():
        started["ran"] = True
        time.sleep(0.3)
        omp.GPU_SPEED["checked"] = True
        omp.GPU_SPEED["busy"] = False
        return dict(omp.GPU_SPEED)

    omp.GPU_SPEED.update(cpu=1.0, base=1.0, hue=1.0, detail=1.0,
                         checked=False, busy=False)
    omp._measure_gpu_speed_unlocked = slow_test
    try:
        before = time.perf_counter()
        worker = omp.start_gpu_speed_test()
        wait = time.perf_counter() - before
        alive = bool(worker and worker.is_alive())
        if worker is not None:
            worker.join(2.0)
    finally:
        omp._measure_gpu_speed_unlocked = saved_test
    check("the speed test runs in the background and does not hold the first preview",
          wait < 0.1 and alive and started.get("ran")
          and omp.GPU_SPEED["checked"] and not omp.GPU_SPEED["busy"],
          (round(wait, 3), alive, started, omp.GPU_SPEED))
    omp.GPU_SPEED.clear()
    omp.GPU_SPEED.update(saved_speed)

    saved_mode = dict(omp.GPU_RENDER_MODE)
    saved_on = omp.GPU_COLOUR_ON["on"]
    saved_start = omp.start_gpu_speed_test
    started_first = {"count": 0}

    def mark_start():
        started_first["count"] += 1
        return None

    omp.GPU_RENDER_MODE["mode"] = "auto"
    omp.GPU_COLOUR_ON["on"] = True
    omp.GPU_SPEED.update(cpu=1.0, base=1.0, hue=1.0, detail=1.0,
                         checked=False, busy=False)
    omp.start_gpu_speed_test = mark_start
    try:
        before = time.perf_counter()
        first_out = omp.gpu_tone_colour(
            np.zeros((500, 500, 4), np.float32), dict(omp.DEFAULT_PARAMS))[0]
        first_wait = time.perf_counter() - before
    finally:
        omp.start_gpu_speed_test = saved_start
        omp.GPU_RENDER_MODE.clear()
        omp.GPU_RENDER_MODE.update(saved_mode)
        omp.GPU_COLOUR_ON["on"] = saved_on
        omp.GPU_SPEED.clear()
        omp.GPU_SPEED.update(saved_speed)
    check("the first preview starts the speed test and does not wait",
          first_out is None and started_first["count"] == 1
          and first_wait < 0.2,
          (first_out is None, started_first, round(first_wait, 3)))

    saved_mode = dict(omp.GPU_RENDER_MODE)
    saved_on = omp.GPU_COLOUR_ON["on"]
    busy_params = dict(omp.DEFAULT_PARAMS)
    busy_params["saturation"] = 1.2
    busy_shot = np.zeros((500, 500, 4), np.float32)
    omp.GPU_COLOUR_ON["on"] = True
    omp.GPU_SPEED.update(cpu=2.0, base=0.5, hue=1.0, detail=1.0,
                         checked=True, busy=False)
    omp._CARD_TONE_RUN_LOCK.acquire()
    try:
        omp.GPU_RENDER_MODE["mode"] = "auto"
        before = time.perf_counter()
        auto_busy = omp.gpu_tone_colour(busy_shot, busy_params)[0]
        auto_wait = time.perf_counter() - before
        omp.GPU_RENDER_MODE["mode"] = "gpu"
        before = time.perf_counter()
        gpu_busy = omp.gpu_tone_colour(busy_shot, busy_params)[0]
        gpu_wait = time.perf_counter() - before
    finally:
        omp._CARD_TONE_RUN_LOCK.release()
        omp.GPU_RENDER_MODE.clear()
        omp.GPU_RENDER_MODE.update(saved_mode)
        omp.GPU_COLOUR_ON["on"] = saved_on
        omp.GPU_SPEED.clear()
        omp.GPU_SPEED.update(saved_speed)
    check("a busy card falls back to the CPU in both picture modes",
          auto_busy is None and gpu_busy is None
          and auto_wait < 0.2 and gpu_wait < 0.2,
          (auto_busy is None, gpu_busy is None,
           round(auto_wait, 3), round(gpu_wait, 3)))

    saved_gpu = dict(omp.GPU_INFO)
    saved_gpu_on = omp.GPU_COLOUR_ON["on"]
    saved_gpu_limit = omp.GPU_MIN_PIXELS
    omp.GPU_SPEED.update(checked=True, busy=False)
    if not omp.card_ready():
        check("no card backend means the CPU does the colour work",
              omp.gpu_tone_colour(np.zeros((8, 8, 4), np.float32),
                                  dict(omp.DEFAULT_PARAMS))[0] is None)
    else:
        rng = np.random.default_rng(5)
        shot = np.ones((48, 64, 4), np.float32)
        shot[..., :3] = rng.random((48, 64, 3), dtype=np.float32)
        colour_engine = omp.PhotoshopEngine()
        colour_engine.canvas_size = (64, 48)
        colour_engine.layers = [omp.Layer("Shot", shot)]
        colour_engine.params = dict(omp.DEFAULT_PARAMS)
        colour_engine.params.update(exposure=0.3, contrast=1.25, highlights=-0.2,
                                    shadows=0.3, blacks=0.15, whites=-0.1,
                                    gamma=0.9, temperature=0.25, tint=-0.15,
                                    saturation=1.3, vibrance=0.4, lightness=0.05)
        omp.GPU_COLOUR_ON["on"] = False
        cpu_result = colour_engine.render(1.0)
        omp.GPU_COLOUR_ON["on"] = True
        omp.GPU_INFO.update(ready=True, device="cpu")
        omp.GPU_MIN_PIXELS = 0
        card_result = colour_engine.render(1.0)
        hue_params = dict(colour_engine.params)
        hue_params["hue"] = 30.0
        colour_engine.params = dict(hue_params)
        card_hue_result = colour_engine.render(1.0)
        omp.GPU_COLOUR_ON["on"] = False
        cpu_hue_result = colour_engine.render(1.0)
        detail_params = dict(hue_params)
        detail_params.update(hue=0.0, clarity=0.6, sharpness=0.5,
                             deblur_strength=0.4, dehaze=0.3)
        colour_engine.params = dict(detail_params)
        cpu_detail_result = colour_engine.render(1.0)
        omp.GPU_COLOUR_ON["on"] = True
        card_detail_result = colour_engine.render(1.0)
        omp.GPU_INFO.clear()
        omp.GPU_INFO.update(saved_gpu)
        omp.GPU_MIN_PIXELS = saved_gpu_limit
        level_gap = int(np.abs(cpu_result.astype(np.int32) -
                               card_result.astype(np.int32)).max())
        hue_gap = int(np.abs(cpu_hue_result.astype(np.int32) -
                             card_hue_result.astype(np.int32)).max())
        detail_gap = int(np.abs(cpu_detail_result.astype(np.int32) -
                                card_detail_result.astype(np.int32)).max())
        check("the card does the tone and colour like the CPU",
              level_gap <= 1, f"largest step {level_gap} of 255")
        check("the card does a hue turn like the CPU", hue_gap <= 2,
              f"largest step {hue_gap} of 255")
        check("the card does the detail steps like the CPU", detail_gap <= 3,
              f"largest step {detail_gap} of 255")
    omp.GPU_SPEED.clear()
    omp.GPU_SPEED.update(saved_speed)

    omp.GPU_COLOUR_ON["on"] = False
    win._save_tool_layout()
    omp.GPU_COLOUR_ON["on"] = True
    win._load_tool_layout()
    kept_gpu = omp.GPU_COLOUR_ON["on"] is False
    omp.GPU_COLOUR_ON["on"] = saved_gpu_on
    win._save_tool_layout()
    check("the graphics card choice is kept", kept_gpu, omp.GPU_INFO["ready"])

    speed_dialog = omp.PerformanceDialog("quality")
    check("the speed dialog offers four choices",
          len(speed_dialog.buttons) == 4 and speed_dialog.chosen() == "quality",
          [radio.text()[:8] for radio in speed_dialog.buttons])
    speed_dialog.deleteLater()

    win.performance = "fast"
    win._save_tool_layout()
    win.performance = "balanced"
    win._load_tool_layout()
    kept = win.performance == "fast"
    win.performance = "balanced"
    win._save_tool_layout()
    check("the speed choice is kept", kept, win.performance)

    # --- encoding and rendering --------------------------------------------
    saved_choice = dict(omp.VIDEO_ENCODER_CHOICE)
    saved_mode = dict(omp.GPU_RENDER_MODE)
    saved_colour = omp.GPU_COLOUR_ON["on"]
    saved_results = dict(omp.HARDWARE_RESULTS,
                         encoders=dict(omp.HARDWARE_RESULTS.get("encoders") or {}))
    saved_video_info = dict(omp.VIDEO_GPU_INFO)
    has_ffmpeg = bool(omp.find_ffmpeg())

    results = omp.test_card_encoders(again=True)
    every_card = {name for name, _label in omp.VIDEO_GPU_CANDIDATES}
    check("a new install asks every card encoder",
          (set(results) == every_card
           and all(isinstance(works, bool) for works in results.values()))
          if has_ffmpeg else results == {},
          results)

    working = [name for name, _label in omp.VIDEO_GPU_CANDIDATES
               if results.get(name)]
    omp.VIDEO_ENCODER_CHOICE["name"] = "auto"
    omp.VIDEO_GPU_INFO["checked"] = False
    auto_pick = omp.find_video_encoder()
    check("Automatic picks the best card that answered",
          auto_pick == (working[0] if working else ""), (auto_pick, working))

    omp.VIDEO_ENCODER_CHOICE["name"] = "cpu"
    omp.VIDEO_GPU_INFO["checked"] = False
    cpu_args = omp.video_encode_args(omp.find_ffmpeg() or "ffmpeg", 23)
    check("CPU only makes the files with no card encoder",
          omp.find_video_encoder() == "" and cpu_args[:2] == ["-c:v", "libx264"],
          cpu_args[:4])

    named = "h264_nvenc"
    omp.VIDEO_ENCODER_CHOICE["name"] = named
    omp.VIDEO_GPU_INFO["checked"] = False
    named_pick = omp.find_video_encoder()
    check("a named card is used only when it answered",
          named_pick == (named if results.get(named) else ""),
          (named_pick, results.get(named)))

    hardware = omp.HardwareDialog()
    encoder_items = [hardware.combo_encoder.itemData(i)
                     for i in range(hardware.combo_encoder.count())]
    check("Encoding and Rendering lists Automatic, each card that answered, and CPU only",
          encoder_items == ["auto"] + working + ["cpu"],
          [hardware.combo_encoder.itemText(i)
           for i in range(hardware.combo_encoder.count())])
    found_text = hardware.lbl_found.text()
    check("Encoding and Rendering shows what the test found",
          ("works" in found_text or "No graphics card answered" in found_text
           or "ffmpeg is missing" in found_text), found_text)
    check("Encoding and Rendering offers three picture work choices",
          [radio.property("mode") for radio in hardware.render_buttons]
          == ["auto", "gpu", "cpu"],
          [radio.text()[:20] for radio in hardware.render_buttons])
    check("the card-only picture choice is off without a usable card",
          hardware.render_buttons[1].isEnabled() == omp.card_ready(),
          (hardware.render_buttons[1].isEnabled(), omp.card_ready()))
    report = omp.card_report()
    check("the card report lists the cards and what the app can do",
          "Picture work:" in report and "Video files:" in report,
          report[:120])

    hardware.combo_encoder.setCurrentIndex(hardware.combo_encoder.findData("cpu"))
    hardware.render_buttons[2].setChecked(True)
    hardware.apply()
    check("the window keeps CPU only for the files and the picture",
          omp.VIDEO_ENCODER_CHOICE["name"] == "cpu"
          and omp.GPU_RENDER_MODE["mode"] == "cpu"
          and omp.GPU_COLOUR_ON["on"] is False
          and omp.find_video_encoder() == "",
          (omp.VIDEO_ENCODER_CHOICE, omp.GPU_RENDER_MODE, omp.GPU_COLOUR_ON["on"]))

    hardware.chk_no_accel.setChecked(True)
    boxes_off = (not hardware.enc_box.isEnabled()
                 and not hardware.render_box.isEnabled())
    hardware.apply()
    check("one tick turns off hardware acceleration for files and pictures",
          boxes_off and hardware.accel_off()
          and omp.VIDEO_ENCODER_CHOICE["name"] == "cpu"
          and omp.VIDEO_GPU_ON["on"] is False
          and omp.GPU_RENDER_MODE["mode"] == "cpu"
          and omp.GPU_COLOUR_ON["on"] is False
          and omp.find_video_encoder() == "",
          (boxes_off, omp.VIDEO_ENCODER_CHOICE, omp.GPU_RENDER_MODE))
    hardware.chk_no_accel.setChecked(False)
    check("clearing the tick gives the two boxes back",
          hardware.enc_box.isEnabled() and hardware.render_box.isEnabled(),
          (hardware.enc_box.isEnabled(), hardware.render_box.isEnabled()))

    hardware.combo_encoder.setCurrentIndex(0)
    hardware.render_buttons[0].setChecked(True)
    hardware.apply()
    check("the window goes back to Automatic for both",
          omp.VIDEO_ENCODER_CHOICE["name"] == "auto"
          and omp.GPU_RENDER_MODE["mode"] == "auto"
          and omp.GPU_COLOUR_ON["on"] is True
          and omp.find_video_encoder() == auto_pick,
          (omp.VIDEO_ENCODER_CHOICE["name"], omp.GPU_RENDER_MODE["mode"], auto_pick))

    if omp.card_ready():
        hardware.render_buttons[1].setChecked(True)
        hardware.apply()
        # 64 x 64 is far below the pixels the automatic mode wants.
        small_shot = omp.gpu_tone_colour(np.zeros((64, 64, 4), np.float32),
                                         dict(omp.DEFAULT_PARAMS))[0]
        check("the card for every picture lets a small picture use the card",
              omp.GPU_RENDER_MODE["mode"] == "gpu"
              and omp.GPU_COLOUR_ON["on"] is True
              and small_shot is not None, omp.GPU_RENDER_MODE)

    cards_before = dict(omp.HARDWARE_RESULTS.get("encoders") or {})
    hardware._test_again()
    cards_after = dict(omp.HARDWARE_RESULTS.get("encoders") or {})
    check("Test Again asks the cards and shows the new answer",
          cards_after == cards_before
          and hardware.lbl_found.text() == hardware._found_text(),
          (cards_after, hardware.lbl_found.text()))

    omp.VIDEO_ENCODER_CHOICE["name"] = "cpu"
    omp.GPU_RENDER_MODE["mode"] = "gpu"
    omp.GPU_COLOUR_ON["on"] = True
    win._save_tool_layout()
    omp.VIDEO_ENCODER_CHOICE["name"] = "auto"
    omp.GPU_RENDER_MODE["mode"] = "auto"
    omp.GPU_COLOUR_ON["on"] = True
    omp.HARDWARE_RESULTS.update(tested=False, encoders={}, ffmpeg="")
    win._load_tool_layout()
    check("the file and picture choices come back after a save and load",
          omp.VIDEO_ENCODER_CHOICE["name"] == "cpu"
          and omp.GPU_RENDER_MODE["mode"] == "gpu"
          and omp.GPU_COLOUR_ON["on"] is True,
          (omp.VIDEO_ENCODER_CHOICE, omp.GPU_RENDER_MODE, omp.GPU_COLOUR_ON["on"]))
    check("the hardware answers come back after a save and load",
          omp.HARDWARE_RESULTS["tested"] is True
          and (omp.HARDWARE_RESULTS.get("encoders") or {}) == results
          and omp.HARDWARE_RESULTS["ffmpeg"] == (omp.find_ffmpeg() or ""),
          omp.HARDWARE_RESULTS)

    hardware.deleteLater()
    omp.VIDEO_ENCODER_CHOICE.clear()
    omp.VIDEO_ENCODER_CHOICE.update(saved_choice)
    omp.GPU_RENDER_MODE.clear()
    omp.GPU_RENDER_MODE.update(saved_mode)
    omp.GPU_COLOUR_ON["on"] = saved_colour
    omp.HARDWARE_RESULTS.clear()
    omp.HARDWARE_RESULTS.update(saved_results)
    omp.VIDEO_GPU_INFO.clear()
    omp.VIDEO_GPU_INFO.update(saved_video_info)
    win._save_tool_layout()

    saved_size = win.engine.canvas_size
    saved_fit = win.canvas.fit_mode
    saved_zoom = win.canvas.view_scale
    win.engine.canvas_size = (4000, 3000)
    win.canvas.fit_mode = False
    win.canvas.view_scale = 1.0
    win.performance = "fast"
    fast_scale = win._preview_scale()
    win.performance = "quality"
    quality_scale = win._preview_scale()
    win.performance = "balanced"
    win.engine.canvas_size = saved_size
    win.canvas.fit_mode = saved_fit
    win.canvas.view_scale = saved_zoom
    check("Best quality draws a bigger preview than Fast",
          quality_scale > fast_scale >= 0.1,
          (round(fast_scale, 3), round(quality_scale, 3)))

    # --- 3D object editor --------------------------------------------------
    win.open_object_editor()
    app.processEvents()
    editor = win.view3d
    check("3D editor opens in its own tab",
          win.docs[win.current_doc].kind == "3d"
          and win.center_stack.currentWidget() is editor)

    editor.add_shape("box", "Box")
    app.processEvents()
    check("3D: add a shape", len(editor.scene.objects) == 1
          and editor.scene.current() is not None
          and editor.scene.current().kind == "box", len(editor.scene.objects))

    win.undo()
    app.processEvents()
    gone = len(editor.scene.objects) == 0
    win.redo()
    app.processEvents()
    check("3D: undo and redo a shape", gone and len(editor.scene.objects) == 1,
          (gone, len(editor.scene.objects)))

    check("3D: a new shape rests on the work plane",
          abs(editor.fields["z"].value()) < 1e-6
          and abs(omp.object_bottom(editor.scene.current())) < 1e-6,
          (editor.fields["z"].value(), omp.object_bottom(editor.scene.current())))

    editor.fields["z"].setValue(12.0)
    app.processEvents()
    lifted = omp.object_bottom(editor.scene.current())
    editor.fields["z"].setValue(0.0)
    app.processEvents()
    check("3D: Z is the height of the base",
          abs(lifted - 12.0) < 1e-6
          and abs(omp.object_bottom(editor.scene.current())) < 1e-6,
          (lifted, omp.object_bottom(editor.scene.current())))

    editor.fields["rx"].setValue(30.0)
    app.processEvents()
    turned = omp.object_bottom(editor.scene.current())
    editor.fields["rx"].setValue(0.0)
    app.processEvents()
    check("3D: turning a shape keeps its base on the plane",
          abs(turned) < 1e-6, turned)

    editor.add_shape("box", "Box")
    editor.fields["x"].setValue(20.0)
    app.processEvents()
    editor.select_row(0)
    editor.extend_selection(1)
    app.processEvents()
    QInputDialog.getText = staticmethod(lambda *a, **k: ("Test Body", True))
    editor.group_shapes()
    app.processEvents()
    rows = [editor.row_text(i) for i in range(editor.row_count())]
    check("3D: group two shapes",
          list(editor.scene.assemblies) == ["Test Body"]
          and len(editor.scene.assembly_members("Test Body")) == 2
          and any("Test Body" in row for row in rows), rows)

    check("3D: the model tree shows the body",
          any(editor.row_text(i) == "Test Body" for i in range(editor.row_count()))
          and editor.tree.topLevelItemCount() >= 1,
          [editor.row_text(i) for i in range(editor.row_count())])

    editor.workbench_combo.setCurrentText("Sketcher")
    app.processEvents()
    sketcher_page = all(not bar.isHidden()
                        for bar in editor.workbench_toolbars["Sketcher"])
    part_design_hidden = all(bar.isHidden()
                             for bar in editor.workbench_toolbars["Part Design"])
    editor.workbench_combo.setCurrentText("Part Design")
    app.processEvents()
    check("3D: the workbench picker changes the toolbars",
          sketcher_page and part_design_hidden
          and all(not bar.isHidden()
                  for bar in editor.workbench_toolbars["Part Design"]),
          (sketcher_page, part_design_hidden, editor.workbench_combo.currentText()))

    group_row = next((i for i, row in enumerate(editor._row_data) if row[0] == "group"), -1)
    editor.select_row(group_row)
    app.processEvents()
    before = [list(obj.pos) for obj in editor.scene.assembly_members("Test Body")]
    editor.fields["x"].setValue(editor.fields["x"].value() + 25.0)
    app.processEvents()
    after = [list(obj.pos) for obj in editor.scene.assembly_members("Test Body")]
    check("3D: move the group",
          len(before) == 2
          and all(abs(a[0] - b[0] - 25.0) < 1e-6 for a, b in zip(after, before)),
          (before, after))

    turned_before = [list(obj.pos) for obj in editor.scene.assembly_members("Test Body")]
    editor.fields["rz"].setValue(30.0)
    app.processEvents()
    turned_pos = [list(obj.pos) for obj in editor.scene.assembly_members("Test Body")]
    turned_rot = [round(obj.rot[2], 3) for obj in editor.scene.assembly_members("Test Body")]
    check("3D: turn the whole group",
          all(abs(value - 30.0) < 1e-6 for value in turned_rot)
          and any(abs(a[0] - b[0]) > 0.5 or abs(a[1] - b[1]) > 0.5
                  for a, b in zip(turned_pos, turned_before))
          and abs(editor.scene.assemblies["Test Body"]["rot"][2] - 30.0) < 1e-6,
          (turned_rot, turned_before, turned_pos))
    editor.fields["rz"].setValue(0.0)
    app.processEvents()

    # Mouse: drag a shape to move it, drag the green handle to resize it.
    view = editor.view
    view.refresh_items()
    box = view.selection_screen_box()
    cx = int((box[0][0] + box[1][0]) / 2)
    cy = int((box[0][1] + box[1][1]) / 2)
    start = [list(obj.pos) for obj in editor.scene.assembly_members("Test Body")]
    QTest.mousePress(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(cx, cy))
    QTest.mouseMove(view, QPoint(cx + 60, cy))
    app.processEvents()
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                       QPoint(cx + 60, cy))
    app.processEvents()
    moved = [list(obj.pos) for obj in editor.scene.assembly_members("Test Body")]
    check("3D: the mouse drags the group",
          len(moved) == 2 and all(abs(a[0] - b[0]) > 1.0 for a, b in zip(moved, start)),
          (start, moved))

    view.refresh_items()
    handle = view.handle_rect()
    sizes = [list(obj.size) for obj in editor.scene.assembly_members("Test Body")]
    hx, hy = int(handle.center().x()), int(handle.center().y())
    QTest.mousePress(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(hx, hy))
    QTest.mouseMove(view, QPoint(hx + 40, hy + 40))
    app.processEvents()
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                       QPoint(hx + 40, hy + 40))
    app.processEvents()
    bigger = [list(obj.size) for obj in editor.scene.assembly_members("Test Body")]
    check("3D: the handle makes the group bigger",
          len(bigger) == 2 and all(b[0] > s[0] for b, s in zip(bigger, sizes)),
          (sizes, bigger))

    win.undo()
    app.processEvents()
    check("3D: undo puts the size back",
          all(abs(obj.size[0] - s[0]) < 1e-6
              for obj, s in zip(editor.scene.assembly_members("Test Body"), sizes)))

    editor.resize_combo.setCurrentIndex(1)  # X only
    view.refresh_items()
    handle = view.handle_rect()
    one_before = [list(obj.size) for obj in editor.scene.assembly_members("Test Body")]
    hx, hy = int(handle.center().x()), int(handle.center().y())
    QTest.mousePress(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(hx, hy))
    QTest.mouseMove(view, QPoint(hx + 50, hy + 20))
    app.processEvents()
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                       QPoint(hx + 50, hy + 20))
    app.processEvents()
    one_after = [list(obj.size) for obj in editor.scene.assembly_members("Test Body")]
    check("3D: the handle can change one axis only",
          all(b[0] > s[0] and abs(b[1] - s[1]) < 1e-9 and abs(b[2] - s[2]) < 1e-9
              for b, s in zip(one_after, one_before)),
          (one_before, one_after))

    # Z only: the base stays at the height it had, so nothing sinks through.
    editor.fields["z"].setValue(10.0)
    app.processEvents()
    base_before = editor._group_bottom("Test Body")
    editor.resize_combo.setCurrentIndex(editor.resize_combo.findData(2))  # Z only
    view.refresh_items()
    handle = view.handle_rect()
    hx, hy = int(handle.center().x()), int(handle.center().y())
    QTest.mousePress(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(hx, hy))
    QTest.mouseMove(view, QPoint(hx + 40, hy + 40))
    app.processEvents()
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                       QPoint(hx + 40, hy + 40))
    app.processEvents()
    base_after = editor._group_bottom("Test Body")
    z_sizes = [round(obj.size[2], 2) for obj in editor.scene.assembly_members("Test Body")]
    check("3D: a Z resize keeps the base on its height",
          abs(base_after - base_before) < 1e-6
          and all(abs(value - 20.0) > 0.5 for value in z_sizes),
          (base_before, base_after, z_sizes))

    editor.resize_combo.setCurrentIndex(0)
    editor.fields["rx"].setValue(35.0)
    app.processEvents()
    turned_base = editor._group_bottom("Test Body")
    check("3D: turning a group keeps its base on the plane",
          abs(turned_base - base_before) < 1e-3, (base_before, turned_base))
    editor.fields["rx"].setValue(0.0)
    app.processEvents()

    # Combine: a hole cuts a solid, and the cut makes one new shape.
    editor.add_shape("box", "Box")
    box_index = editor.scene.selected
    editor.fields["sx"].setValue(40.0)
    editor.fields["sy"].setValue(40.0)
    editor.fields["sz"].setValue(40.0)
    editor.add_shape("cylinder", "Cylinder")
    hole_index = editor.scene.selected
    editor.fields["sx"].setValue(16.0)
    editor.fields["sy"].setValue(16.0)
    editor.fields["sz"].setValue(40.0)
    editor.btn_hole.setChecked(True)
    app.processEvents()
    rows = {value: row for row, (kind, value) in enumerate(editor._row_data)
            if kind == "object"}
    editor.select_row(rows[box_index])
    editor.extend_selection(rows[hole_index])
    app.processEvents()
    count_before = len(editor.scene.objects)
    QInputDialog.getText = staticmethod(lambda *a, **k: ("Cut Box", True))
    editor.combine_shapes()
    app.processEvents()
    cut = editor.scene.objects[-1]
    cut_volume = 0.0
    if cut.kind == "mesh" and cut.mesh is not None and len(cut.mesh):
        cut_volume = abs(float(np.einsum("ij,ij->i", cut.mesh[:, 0],
                                         np.cross(cut.mesh[:, 1], cut.mesh[:, 2])).sum() / 6.0))
    check("3D: a hole cuts a solid into a new shape",
          cut.kind == "mesh" and cut.name == "Cut Box"
          and len(editor.scene.objects) == count_before - 1
          and 45000 < cut_volume < 64000
          and abs(cut.size[0] - 40.0) < 0.05
          and abs(omp.object_bottom(cut)) < 1e-6,
          (cut.kind, cut.name, len(editor.scene.objects), round(cut_volume),
           [round(v, 1) for v in cut.size]))

    solo = omp.Scene3D()
    solo.objects = [cut]
    exported = omp.build_solid_mesh(solo)
    check("3D: the cut shape goes into an export",
          exported is not None and len(exported) == len(cut.mesh),
          (None if exported is None else len(exported), len(cut.mesh)))

    win.undo()
    app.processEvents()
    check("3D: undo brings the cut shapes back",
          len(editor.scene.objects) == count_before
          and any(obj.hole for obj in editor.scene.objects),
          len(editor.scene.objects))

    scene_path = os.path.join(TMP, "scene3d.omp")
    QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (scene_path, ""))
    win.save_project()
    second = omp.OmniPixelApp()
    second.recent_path = os.path.join(TMP, "recent2.json")
    second.autosave_path = os.path.join(TMP, "auto2.omp")
    second.autosave_meta_path = second.autosave_path + ".json"
    second.recent_files = []
    second.show()
    QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (scene_path, ""))
    second.open_project()
    app.processEvents()
    loaded = second.view3d.scene
    check("3D: save and load the scene",
          len(loaded.objects) == len(editor.scene.objects)
          and loaded.objects[0].assembly == "Test Body"
          and abs(loaded.objects[0].size[0] - editor.scene.objects[0].size[0]) < 1e-6
          and second.center_stack.currentWidget() is second.view3d,
          (len(loaded.objects), list(loaded.assemblies)))
    second.close()

    # --- Sketcher, Pad and Pocket -----------------------------------------
    sk = omp.Sketch2D("xy")
    sk.add_rectangle(30.0, 20.0)
    sk.solve()
    sk.points[1][0] += 5.0
    sk.solve()
    width = abs(sk.points[1][0] - sk.points[0][0])
    check("Sketcher: the solver holds the rectangle at 30 mm",
          abs(width - 30.0) < 1e-6 and sk.dof == 0,
          (round(width, 6), sk.dof))

    sk2 = omp.Sketch2D("xy")
    sk2.add_circle(9.0)
    sk2.solve()
    sk2.circles[0]["r"] = 4.0
    sk2.solve()
    check("Sketcher: the radius constraint holds",
          abs(sk2.circles[0]["r"] - 9.0) < 1e-6, sk2.circles[0]["r"])

    sk3 = omp.Sketch2D("xy")
    a, b = sk3.add_loose_line(0.0, 0.0, 10.0, 0.0)
    sk3.constraints.append({"kind": "distance", "a": a, "b": b, "value": 10.0})
    free_dof = sk3.solve()
    check("Sketcher: a line with one constraint keeps 3 DoF", free_dof == 3, free_dof)

    ed = win.view3d
    ed.sketch_shape.setCurrentIndex(0)
    ed.sketch_w.setValue(30.0)
    ed.sketch_h.setValue(20.0)
    ed.sketch_d.setValue(12.0)
    sketch_obj = ed.new_sketch()
    ed.scene.selected = ed.scene.objects.index(sketch_obj)
    pad = ed.pad_sketch()
    pad_volume = omp.feature_volume(pad)
    ed.scene.selected = ed.scene.objects.index(sketch_obj)
    pocket = ed.pocket_sketch()
    check("Sketcher: Pad and Pocket come from the sketch",
          abs(pad_volume - 7200.0) < 1.0 and pocket.hole
          and pad.kind == "prism" and pocket.kind == "prism"
          and pad.pad_source == sketch_obj.name
          and any(o.kind == "sketch" for o in ed.scene.objects)
          and sum(1 for o in ed.scene.objects if o.pad_source) == 2,
          (pad_volume, pocket.hole, pad.kind))

    ed.scene.selected = ed.scene.objects.index(pad)
    ed.pad_depth_field.setValue(20.0)
    app.processEvents()
    deeper = omp.feature_volume(pad)
    check("Sketcher: a new depth builds the pad again",
          abs(deeper - 12000.0) < 1.0 and abs(pad.size[2] - 20.0) < 1e-6,
          (deeper, pad.size[2]))

    scene_data = ed.scene.to_dict()
    again = omp.Scene3D.from_dict(scene_data)
    kept_sketch = next(o for o in again.objects if o.kind == "sketch")
    check("Sketcher: the sketch is kept in the project file",
          len(kept_sketch.sketch.points) == 4
          and len(kept_sketch.sketch.constraints) == 7
          and abs(kept_sketch.sketch.points[1][0] - 30.0) < 1e-6,
          len(kept_sketch.sketch.constraints))

    check("Sketcher: the navigation cube and its three sides",
          hasattr(ed, "nav_cube") and len(ed.nav_cube.faces()) == 3,
          [f[0] for f in ed.nav_cube.faces()])

    menu_titles = [action.text() for action in win.menuBar().actions()]
    check("Sketcher: the Part Design and Sketch menus are there",
          "&Part Design" in menu_titles and "&Sketch" in menu_titles,
          menu_titles)

    saved_scene = ed.scene
    ed.scene = omp.Scene3D()
    ed.sketch_shape.setCurrentIndex(0)
    ed.sketch_w.setValue(30.0)
    ed.sketch_h.setValue(20.0)
    ed.sketch_d.setValue(16.0)
    cut_sketch = ed.new_sketch()
    ed.scene.selected = ed.scene.objects.index(cut_sketch)
    ed.pad_sketch()
    ed.sketch_shape.setCurrentIndex(1)
    ed.sketch_w.setValue(12.0)
    ed.sketch_d.setValue(40.0)
    hole_sketch = ed.new_sketch()
    for rule in hole_sketch.sketch.constraints:
        if rule.get("kind") == "fixed":
            rule["value"] = [15.0, 10.0]
    hole_sketch.sketch.solve()
    ed.scene.selected = ed.scene.objects.index(hole_sketch)
    ed.pocket_sketch()
    solid = omp.build_solid_mesh(ed.scene)
    cut_volume = omp.mesh_volume(np.asarray(solid)) if solid is not None else 0.0
    ideal = 30.0 * 20.0 * 16.0 - np.pi * 6.0 * 6.0 * 16.0
    check("Sketcher: the pocket cuts the pad in the exported solid",
          0.85 * ideal < cut_volume < 1.15 * ideal,
          (round(cut_volume, 1), round(ideal, 1)))

    ed.scene = saved_scene
    ed.scene.selected = -1
    ed.after_scene_change()
    app.processEvents()

    legacy = omp.Scene3D()
    prism = omp.Obj3D("prism", "Prism 1")
    prism.profile = [(-5.0, -5.0), (5.0, -5.0), (5.0, 5.0), (-5.0, 5.0)]
    prism.size = [10.0, 10.0, 10.0]
    legacy.objects.append(prism)
    old_solid = omp.build_solid_mesh(legacy)
    check("3D: an old prism shape still builds",
          legacy.total_faces() > 0 and old_solid is not None
          and abs(omp.mesh_volume(np.asarray(old_solid)) - 1000.0) < 120.0,
          legacy.total_faces())

    # --- the FreeCAD engine ------------------------------------------------
    scene_for_script = omp.Scene3D()
    for depth, cut in ((16.0, False), (10.0, True)):
        piece = omp.Obj3D("prism", "F %d" % len(scene_for_script.objects))
        piece.profile = [(-5.0, -5.0), (5.0, -5.0), (5.0, 5.0), (-5.0, 5.0)]
        piece.size = [10.0, 10.0, depth]
        piece.pos = [0.0, 0.0, depth * 0.5]
        piece.pad_source = "Sketch 1"
        piece.pad_depth = depth
        piece.hole = cut
        scene_for_script.objects.append(piece)
    script_text = omp.freecad_build_script(scene_for_script, "a.stl", "a.step")
    check("FreeCAD: the script builds, cuts and exports",
          script_text is not None and "Part.Face" in script_text
          and "extrude" in script_text and ".cut(" in script_text
          and "result.exportStl(stl_path)" in script_text,
          None if script_text is None else len(script_text.splitlines()))

    empty_script = omp.freecad_build_script(omp.Scene3D(), "a.stl", "a.step")
    pockets_only = omp.Scene3D()
    only_hole = omp.Obj3D("prism", "Pocket 9")
    only_hole.profile = [(-5.0, -5.0), (5.0, -5.0), (5.0, 5.0), (-5.0, 5.0)]
    only_hole.size = [10.0, 10.0, 10.0]
    only_hole.pad_source = "Sketch 1"
    only_hole.hole = True
    pockets_only.objects.append(only_hole)
    hole_script = omp.freecad_build_script(pockets_only, "a.stl", "a.step")
    check("FreeCAD: no pad means no script",
          empty_script is None and hole_script is None,
          (empty_script, hole_script))

    stub_folder = tempfile.mkdtemp(prefix="omp_fakecad_")
    stub = os.path.join(stub_folder, "fake_freecad.py")
    with open(stub, "w", encoding="utf-8") as handle:
        handle.write('import re, sys\n'
                     'text = open(sys.argv[1], encoding="utf-8").read()\n'
                     'out = re.search(r"stl_path = \'(.+?)\'", text).group(1)\n'
                     'step = re.search(r"step_path = \'(.+?)\'", text).group(1)\n'
                     'v = [(0,0,0),(10,0,0),(10,10,0),(0,10,0),'
                     '(0,0,10),(10,0,10),(10,10,10),(0,10,10)]\n'
                     'f = [(0,2,1),(0,3,2),(4,5,6),(4,6,7),(0,1,5),(0,5,4),'
                     '(1,2,6),(1,6,5),(2,3,7),(2,7,6),(3,0,4),(3,4,7)]\n'
                     'lines = ["solid cube"]\n'
                     'for a, b, c in f:\n'
                     '    lines.append(" facet normal 0 0 1")\n'
                     '    lines.append("  outer loop")\n'
                     '    for i in (a, b, c):\n'
                     '        lines.append("   vertex %g %g %g" % v[i])\n'
                     '    lines.append("  endloop")\n'
                     '    lines.append(" endfacet")\n'
                     'lines.append("endsolid cube")\n'
                     'open(out, "w").write("\\n".join(lines))\n'
                     'open(step, "w").write("ISO-10303-21;\\n")\n')
    saved_visible = [(obj, obj.visible) for obj in ed.scene.objects]
    for obj in ed.scene.objects:
        obj.visible = False
    stub_pad = omp.Obj3D("prism", "Stub Pad")
    stub_pad.profile = [(-5.0, -5.0), (5.0, -5.0), (5.0, 5.0), (-5.0, 5.0)]
    stub_pad.size = [10.0, 10.0, 10.0]
    stub_pad.pad_source = "Sketch"
    ed.scene.objects.append(stub_pad)
    saved_cmd = omp.FREECAD_CMD["path"]
    omp.FREECAD_CMD["path"] = [omp.sys.executable, stub]
    made = ed.exact_solid()
    omp.FREECAD_CMD["path"] = saved_cmd
    ed.scene.objects.remove(stub_pad)
    if made is not None and made in ed.scene.objects:
        ed.scene.objects.remove(made)
    for obj, was_visible in saved_visible:
        obj.visible = was_visible
    ed.after_scene_change(True)
    check("FreeCAD: the exact solid comes back into the 3D tab",
          made is not None and made.kind == "mesh" and len(made.mesh) == 12
          and abs(omp.mesh_volume(made.mesh) - 1000.0) < 1.0,
          None if made is None else (len(made.mesh),
                                     round(omp.mesh_volume(made.mesh), 1)))

    saved_finder = omp.find_freecad_cmd
    omp.find_freecad_cmd = lambda: None
    missing = ed.exact_solid()
    omp.find_freecad_cmd = saved_finder
    check("FreeCAD: a missing FreeCAD is reported",
          missing is None and "not installed" in ed.info.text(), ed.info.text()[:60])

    real_engine = omp.find_freecad_cmd()
    if real_engine:
        box_scene = omp.Scene3D()
        pad = omp.Obj3D("prism", "Real Pad")
        pad.profile = [(-30.0, -30.0), (30.0, -30.0), (30.0, 30.0), (-30.0, 30.0)]
        pad.size = [60.0, 60.0, 20.0]
        pad.pos = [0.0, 0.0, 10.0]
        pad.pad_source = "Sketch"
        box_scene.objects.append(pad)
        hole = omp.Obj3D("prism", "Real Pocket")
        hole.profile = [(-10.0, -10.0), (10.0, -10.0), (10.0, 10.0), (-10.0, 10.0)]
        hole.size = [20.0, 20.0, 20.0]
        hole.pos = [0.0, 0.0, 10.0]
        hole.pad_source = "Sketch"
        hole.hole = True
        box_scene.objects.append(hole)
        real_folder = tempfile.mkdtemp(prefix="omp_real_")
        real_stl = os.path.join(real_folder, "exact.stl")
        real_step = os.path.join(real_folder, "exact.step")
        real_script = omp.freecad_build_script(box_scene, real_stl, real_step)
        script_path = os.path.join(real_folder, "build.py")
        with open(script_path, "w", encoding="utf-8") as handle:
            handle.write(real_script or "")
        run_argv = ([real_engine] if isinstance(real_engine, str)
                    else list(real_engine)) + [script_path]
        done = subprocess.run(run_argv, capture_output=True, text=True, timeout=280)
        real_triangles = (omp.read_stl_triangles(real_stl)
                          if os.path.isfile(real_stl) else [])
        real_volume = omp.mesh_volume(real_triangles) if real_triangles else 0.0
        check("FreeCAD: the real engine cuts the pocket",
              done.returncode == 0 and len(real_triangles) > 0
              and abs(real_volume - 64000.0) < 1.0
              and os.path.getsize(real_step) > 1000,
              (done.returncode, len(real_triangles), round(real_volume, 1),
               os.path.basename(str(real_engine))))

        doc_path = os.path.join(real_folder, "exact.FCStd")
        doc_script = omp.freecad_document_script(box_scene, doc_path)
        doc_script_path = os.path.join(real_folder, "make_doc.py")
        with open(doc_script_path, "w", encoding="utf-8") as handle:
            handle.write(doc_script or "")
        doc_done = subprocess.run(
            ([real_engine] if isinstance(real_engine, str)
             else list(real_engine)) + [doc_script_path],
            capture_output=True, text=True, timeout=280)
        reopen_path = os.path.join(real_folder, "read_doc.py")
        with open(reopen_path, "w", encoding="utf-8") as handle:
            handle.write("import FreeCAD as App\n"
                         "doc = App.openDocument(r'%s')\n"
                         "total = 0.0\n"
                         "for item in doc.Objects:\n"
                         "    if hasattr(item, 'Shape'):\n"
                         "        total += item.Shape.Volume\n"
                         "print('docvolume', round(total, 1))\n" % doc_path)
        reopen = subprocess.run(
            ([real_engine] if isinstance(real_engine, str)
             else list(real_engine)) + [reopen_path],
            capture_output=True, text=True, timeout=280)
        check("FreeCAD: the document opens with the right volume",
              doc_done.returncode == 0 and os.path.isfile(doc_path)
              and os.path.getsize(doc_path) > 1000
              and "docvolume 64000.0" in reopen.stdout,
              (os.path.getsize(doc_path) if os.path.isfile(doc_path) else 0,
               [line for line in reopen.stdout.splitlines() if "docvolume" in line]))

        gui = omp.find_freecad_gui()
        check("FreeCAD: the window program is found",
              gui is None or os.path.basename(str(gui)) == "FreeCAD.exe", gui)
    else:
        check("FreeCAD: the real engine cuts the pocket (skipped, no engine)", True)

    tricky_path = os.path.join(tempfile.mkdtemp(prefix="omp_quote_"), "it's a mödel.FCStd")
    tricky_script = omp.freecad_document_script(scene_for_script, tricky_path)
    try:
        ast.parse(tricky_script or "")
        tricky_ok = True
    except SyntaxError:
        tricky_ok = False
    check("FreeCAD: a path with a quote still makes a valid script", tricky_ok,
          tricky_path[-30:])

    # --- FreeCAD frame: menus, plane picking -------------------------------
    def menu_names():
        return [a.text() for a in win.menuBar().actions() if not a.isSeparator()]

    def drawn_names():
        return [a.text() for a in win.menuBar().actions()
                if a.isVisible() and not a.isSeparator()]

    win.setAttribute(omp.Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    win.show()
    for _ in range(4):
        omp.QApplication.processEvents()
    win._set_freecad_menus(False)
    full_before = [a.text() for a in win.menuBar().actions()]
    drawn_before = drawn_names()
    names_before = menu_names()
    win._set_freecad_menus(True)
    names_3d = menu_names()
    drawn_3d = drawn_names()
    hidden_names = {"&Image", "&Layer", "&Select", "F&ilter", "&Tools",
                    "&Convert", "&Audio", "&Video"}
    shown = [name for name in names_3d if name not in hidden_names]
    brand_title = win.m_brand.title()
    order_ok = shown == ["&File", "&Edit", "&View", "&Mode", "&Workstation",
                         "&Macro", "&Sketch", "&Part Design", "&Windows",
                         "&Help", brand_title]
    file_menu = [a for a in win.menuBar().actions() if a.text() == "&File"][0].menu()
    view_menu = [a for a in win.menuBar().actions() if a.text() == "&View"][0].menu()
    file_has_3d = any(a.text() == "New 3D Object" for a in file_menu.actions())
    view_has_3d = any(a.text() == "Fit All" for a in view_menu.actions())
    win._set_freecad_menus(False)
    full_after = [a.text() for a in win.menuBar().actions()]
    drawn_after = drawn_names()
    check("FreeCAD frame: the image menu order comes back",
          full_after == full_before and drawn_after == drawn_before
          and "&Image" in drawn_after and "&Macro" not in drawn_after
          and "&Sketch" not in drawn_after and "&Part Design" not in drawn_after
          and file_has_3d and view_has_3d,
          (len(drawn_before), len(drawn_after), "&Image" in drawn_after))
    names_after = menu_names()
    check("FreeCAD frame: the menu bar takes the FreeCAD order on a 3D tab",
          order_ok and drawn_3d == ["&File", "&Edit", "&View", "&Mode",
                                    "&Workstation", "&Macro", "&Sketch",
                                    "&Part Design", "&Windows", "&Help",
                                    brand_title]
          and "&Sketch" in drawn_3d and "&Part Design" in drawn_3d
          and "&Image" in names_before and "&Image" in names_after, drawn_3d)

    help_action = next((a for a in win.menuBar().actions()
                        if a.text() == "&Help"), None)
    discord_action = None
    if help_action is not None and help_action.menu() is not None:
        discord_action = next((a for a in help_action.menu().actions()
                               if a.text() == "Discord"), None)
    discord_picture = None
    if discord_action is not None and not discord_action.icon().isNull():
        discord_picture = discord_action.icon().pixmap(32, 32).toImage()
    discord_colours = set()
    if discord_picture is not None and not discord_picture.isNull():
        for x in range(discord_picture.width()):
            for y in range(discord_picture.height()):
                colour = discord_picture.pixelColor(x, y)
                if colour.alpha() > 0:
                    discord_colours.add(colour.name().lower())
    discord_ink = (omp.DISCORD_ICON_COLOUR.lower() in discord_colours
                   and "#ffffff" in discord_colours)
    help_items = help_action.menu().actions() if help_action is not None else []
    discord_first = bool(discord_action is not None and help_items
                         and help_items[0] is discord_action
                         and len(help_items) > 1 and help_items[1].isSeparator())
    opened = []

    class FakeDesktopServices:
        @staticmethod
        def openUrl(url):
            opened.append(url.toString())
            return True

    real_desktop = omp.QDesktopServices
    omp.QDesktopServices = FakeDesktopServices
    try:
        if discord_action is not None:
            discord_action.trigger()
    finally:
        omp.QDesktopServices = real_desktop
    check("Help menu: Discord has its icon and the invite",
          discord_action is not None and discord_first
          and omp.DISCORD_URL == "https://discord.gg/jbq9EU5cDc"
          and discord_action.toolTip() == omp.DISCORD_URL
          and discord_action.statusTip() == omp.DISCORD_URL
          and discord_ink and opened == [omp.DISCORD_URL],
          (None if discord_action is None else discord_action.text(),
           omp.DISCORD_URL, discord_ink, discord_first, opened))

    search_action = next((a for a in help_items if a.text() == "Search Tools..."),
                         None)
    commands = win.searchable_commands()
    check("Help menu: Search Tools lists every menu and toolbar command",
          search_action is not None
          and search_action.shortcut().toString() == "Ctrl+Shift+F"
          and len(commands) > 300
          and any(c["name"] == "Add Video..." and c["path"] == "Video"
                  for c in commands)
          and any(c["kind"] == "menu" for c in commands)
          and any(c["kind"] == "button" for c in commands),
          (len(commands), None if search_action is None
           else search_action.shortcut().toString()))
    search_dialog = omp.ToolSearchDialog(win)
    search_dialog.search.setText("add video")
    add_rows = [search_dialog.results.topLevelItem(i).text(0)
                for i in range(search_dialog.results.topLevelItemCount())]
    add_first = search_dialog.results.topLevelItem(0)
    check("Help menu: the search finds Add Video",
          add_first is not None and add_first.text(0) == "Add Video..."
          and add_first.text(1) == "Video" and "Add Video..." in add_rows,
          add_rows[:5])
    before_zoom = win.canvas.zoom
    search_dialog.search.setText("Zoom In")
    search_dialog._open_first()
    for _ in range(5):
        omp.QApplication.processEvents()
    check("Help menu: the chosen search result runs",
          win.canvas.zoom > before_zoom, (before_zoom, win.canvas.zoom))
    win.canvas.zoom = before_zoom
    search_dialog.close()

    body = omp.Obj3D("box", "Body Box")
    body.assembly = "Body"
    ed.scene.objects.append(body)
    ed.scene.assemblies["Body"] = {"visible": True}
    ed.scene.selected = len(ed.scene.objects) - 1
    ed.refresh()
    plane_item = None
    for index in range(ed.tree.topLevelItemCount()):
        top = ed.tree.topLevelItem(index)
        for child in range(top.childCount()):
            node = top.child(child)
            for sub in range(node.childCount()):
                if node.child(sub).text(0) == "XZ_Plane":
                    plane_item = node.child(sub)
    if plane_item is not None:
        ed.tree.setCurrentItem(plane_item)
        plane_item.setSelected(True)
        ed._tree_selection_changed()
    picked = (plane_item is not None
              and ed.sketch_plane.currentData() == "xz"
              and "XZ_Plane" in ed.info.text())
    check("FreeCAD frame: an Origin plane is a pickable object",
          picked, None if plane_item is None else ed.info.text()[:40])
    ed.scene.objects.remove(body)
    ed.scene.assemblies.pop("Body", None)
    ed.scene.selected = -1
    ed.refresh()

    engine_text = omp.freecad_status_text()
    check("FreeCAD: the 3D tab shows the engine state",
          engine_text.startswith("FreeCAD engine: ")
          and ed.engine_label.text() == engine_text,
          engine_text[:60])

    win.resize(4000, 3000)
    win._fit_to_screen()
    area = (win.screen() or QApplication.primaryScreen()).availableGeometry()
    hint = win.minimumSizeHint()
    fits = win.width() <= area.width() and win.height() <= area.height()
    at_minimum = (win.width() <= max(area.width(), hint.width())
                  and win.height() <= max(area.height(), hint.height()))
    check("the window fits the screen, or is as small as the tools allow",
          fits or at_minimum,
          (win.width(), win.height(), area.width(), area.height(), hint.width()))

    # --- the FreeCAD start page -------------------------------------------
    editor = win.view3d
    win._open_object_editor(omp.Scene3D(), "Start page")
    page = editor.start_page
    blank = win._open_object_editor(omp.Scene3D(), "Status bar")
    blank.dimension_combo.setCurrentIndex(2)
    blank.cad_units_combo.setCurrentIndex(2)
    check("Status bar: the CAD and Dimension boxes change the length format",
          (blank._fmt_mm(25.4) == "1.0000 in"
           and "inches" in blank.info.text()),
          (blank.cad_units_combo.currentText(),
           blank.dimension_combo.currentText(), blank._fmt_mm(25.4)))
    blank.dimension_combo.setCurrentIndex(0)
    blank.cad_units_combo.setCurrentIndex(0)
    movable = [bar for bar in blank.toolbar_rows
               if bar.isMovable() and bar.isFloatable()]
    areas = all(bar.allowedAreas() == omp.Qt.ToolBarArea.AllToolBarAreas
                for bar in blank.toolbar_rows)
    check("Toolbar dock: every toolbar can move, float and dock",
          len(blank.toolbar_rows) >= 9 and len(movable) == len(blank.toolbar_rows)
          and areas, (len(blank.toolbar_rows), len(movable)))
    first_bar = blank.toolbar_rows[0]
    blank.addToolBar(omp.Qt.ToolBarArea.LeftToolBarArea, first_bar)
    moved = blank.toolBarArea(first_bar) == omp.Qt.ToolBarArea.LeftToolBarArea
    blank.addToolBar(omp.Qt.ToolBarArea.TopToolBarArea, first_bar)
    back = blank.toolBarArea(first_bar) == omp.Qt.ToolBarArea.TopToolBarArea
    check("Toolbar dock: a toolbar really moves to another side and back",
          moved and back, (moved, back))
    check("Model tree: the rows use the FreeCAD tree drawing",
          editor.tree.itemDelegate().__class__.__name__ == "FreeCadTreeDelegate"
          and editor.tree.isHeaderHidden(),
          (editor.tree.itemDelegate(), editor.tree.isHeaderHidden()))
    blank._show_start_page()
    check("Status bar: the Start button shows the Start page",
          blank.start_page.isVisible() and not blank.view.isVisible(),
          (blank.start_page.isVisible(), blank.view.isVisible()))

    bar_y = win.tab_bar.mapTo(win, win.tab_bar.rect().topLeft()).y()
    stack_y = win.center_stack.mapTo(
        win, win.center_stack.rect().topLeft()).y()
    check("FreeCAD frame: the document tabs sit under the view",
          bar_y > stack_y, (stack_y, bar_y))
    check("FreeCAD frame: a Start tab comes first",
          (win.start_tab_bar.count() == 1
           and win.start_tab_bar.tabText(0) == "Start"),
          win.start_tab_bar.tabText(0))
    check("FreeCAD frame: the Tasks tab stays hidden until a tool asks",
          not editor.combo_tabs.isTabVisible(1)
          and editor.combo_panel.width() == 280,
          (editor.combo_tabs.isTabVisible(1), editor.combo_panel.width()))
    editor._open_tasks()
    check("FreeCAD frame: a tool shows the Tasks tab",
          editor.combo_tabs.isTabVisible(1)
          and editor.combo_tabs.currentIndex() == 1)

    check("Start page: an empty 3D tab shows the start page",
          not page.isHidden() and editor.view.isHidden(),
          (page.isHidden(), editor.view.isHidden()))

    editor._start_action("body")
    check("Start page: Parametric Body makes an empty body with Origin planes",
          editor.row_count() == 1 and editor.row_text(0) == "Body"
          and page.isHidden(), (editor.row_count(), page.isHidden()))

    editor._start_action("example", "block_hole")
    names = [editor.row_text(row) for row in range(editor.row_count())]
    check("Start page: an example opens as a body with its shapes",
          names[:1] == ["Body"] and "Block 1" in names and "Hole 1" in names
          and page.isHidden(), names)

    editor.select_row(0)
    editor._fill_props()
    app.processEvents()
    check("Property view: the rows are grouped as in FreeCAD",
          (editor.prop_data.item(0, 0) is not None
           and editor.prop_data.item(0, 0).text() == "Base"
           and editor.prop_data.item(0, 0).data(
               omp.Qt.ItemDataRole.UserRole) == "section"
           and editor.prop_data.itemDelegate().__class__.__name__
           == "FreeCadPropertyDelegate"),
          (editor.prop_data.rowCount(),
           editor.prop_data.itemDelegate()))

    editor.clear()
    check("Start page: Clear All brings the start page back",
          not page.isHidden() and editor.row_count() == 0,
          (page.isHidden(), editor.row_count()))

    editor._start_action("empty")
    check("Start page: Empty File gives a blank view",
          page.isHidden() and not editor.view.isHidden(),
          (page.isHidden(), editor.view.isHidden()))

    editor._start_action("draft")
    check("Start page: 2D Draft makes a sketch",
          editor.row_count() == 1 and editor.row_text(0).startswith("Sketch"),
          [editor.row_text(row) for row in range(editor.row_count())])

    picture = page._example_picture("flange")
    check("Start page: an example card has a picture",
          not picture.isNull() and picture.width() > 40,
          (picture.isNull(), picture.width()))

    # --- the toolbar icons ------------------------------------------------
    # Only the toolbar rows count: the Tasks panel has plain buttons too.
    bars = list(editor.toolbar_rows)
    buttons = [b for area in bars
               for b in area.findChildren(omp.QToolButton) if b.text()]
    no_icon = [b.text() for b in buttons if b.icon().isNull()]
    beside = [b.text() for b in buttons
              if b.toolButtonStyle() !=
              omp.Qt.ToolButtonStyle.ToolButtonIconOnly]
    names = {b.text() for b in buttons}
    wanted = {"New", "Open", "Save", "Import", "Export STL", "Export OBJ",
              "Clear All", "Undo", "Redo", "Refresh", "Fit all",
              "Fit selection", "Standard views", "Align to selection",
              "Draw style", "Measure", "Mass properties", "Part", "Group",
              "Link", "Var set", "Create Body", "Ungroup", "What's this?",
              "Create Sketch", "Validate Sketch", "Check Geometry",
              "Create SubShapeBinder", "Clone", "Pad", "Revolution",
              "Additive Loft", "Additive Pipe", "Additive Helix",
              "Additive primitives", "Pocket", "Hole", "Groove",
              "Subtractive Loft", "Subtractive Pipe", "Subtractive Helix",
              "Subtractive primitives", "Boolean", "Fillet", "Chamfer",
              "Draft", "Thickness", "Defeaturing", "Mirrored",
              "Linear Pattern", "Polar Pattern", "Circular Pattern",
              "Path Pattern", "Point Pattern", "MultiTransform",
              "Create Rectangle", "Create Circle", "Equal Sides",
              "Close Sketch"}
    show_body = editor.btn_group_show
    check("Toolbar icons: every tool button is an icon with its name as tip",
          len(buttons) > 30 and not no_icon and not beside
          and not (wanted - names) and not show_body.icon().isNull()
          and bool(show_body.text()),
          (len(buttons), no_icon[:4], beside[:4], sorted(wanted - names),
           show_body.text(), show_body.icon().isNull()))

    def icon_has_ink(key):
        icon = omp.cad_icon(key)
        img = omp.QImage(24, 24, omp.QImage.Format.Format_ARGB32)
        img.fill(0)
        painter = omp.QPainter(img)
        icon.paint(painter, 0, 0, 24, 24)
        painter.end()
        return any(img.pixelColor(x, y).alpha()
                   for x in range(24) for y in range(24))

    keys = tuple(omp.FREECAD_ICON_FILES)
    blank = [key for key in keys if not icon_has_ink(key)]
    check("Toolbar icons: each icon puts lines on the canvas",
          not blank and omp.cad_icon("add_box") is omp.cad_icon("add_box"),
          blank)

    prim = [b for b in buttons if b.menu() is not None
            and b.text() == "Additive primitives"]
    items = [] if not prim else [a.text() for a in prim[0].menu().actions()]
    check("Toolbar icons: a group button opens its menu of tools",
          items == ["Box", "Cylinder", "Sphere", "Cone", "Torus"], items)

    # --- the SolidWorks rows ---------------------------------------------
    # SW Sketching shares the Sketcher workbench, so its bars sit there.
    sw_home = {label: ("Sketcher" if label == "SW Sketching" else label)
               for label, _m, _g in omp.SOLIDWORKS_MODULES}
    sw_missing = []
    sw_count = 0
    for module_label, _module, groups in omp.SOLIDWORKS_MODULES:
        bars = editor.workbench_toolbars.get(sw_home[module_label], [])
        texts = {b.text() for bar in bars
                 for b in bar.findChildren(omp.QToolButton) if b.text()}
        for _title, tools in groups:
            for tool, _text in tools:
                if tool in omp.SOLIDWORKS_HAVE:
                    continue
                sw_count += 1
                if tool not in texts:
                    sw_missing.append(tool)
    check("SolidWorks rows: every tool of the list has its button",
          sw_count > 150 and not sw_missing
          and len(editor.workbench_toolbars) >= 11
          and all(editor.workbench_toolbars.get(label)
                  for label, _m, _g in omp.SOLIDWORKS_MODULES
                  if label != "SW Sketching"),
          (sw_count, sw_missing[:4], len(editor.workbench_toolbars)))
    combo_items = [editor.workbench_combo.itemText(index)
                   for index in range(editor.workbench_combo.count())]
    sketch_titles = {bar.windowTitle()
                     for bar in editor.workbench_toolbars.get("Sketcher", [])}
    sw_sketch_titles = {title for title, _tools in
                        omp.SOLIDWORKS_BY_WORKBENCH["SW Sketching"]}
    check("Workbenches: Sketcher and SW Sketching are one entry",
          "SW Sketching" not in combo_items and "Sketcher" in combo_items
          and "Sketcher Geometries" in sketch_titles
          and bool(sketch_titles & sw_sketch_titles),
          (len(sketch_titles), sorted(sw_sketch_titles)[:2],
           "SW Sketching" in combo_items))
    sw_buttons = [b for module_label, _m, _g in omp.SOLIDWORKS_MODULES
                  for bar in editor.workbench_toolbars.get(
                      sw_home[module_label], [])
                  for b in bar.findChildren(omp.QToolButton) if b.text()]
    no_picture = [b.text() for b in sw_buttons if b.icon().isNull()]
    editor.scene.objects.append(omp.Obj3D("box", "Tool Box"))
    editor.scene.selected = len(editor.scene.objects) - 1
    app.processEvents()
    before = len(editor.scene.objects)
    boxes = [b for b in sw_buttons if b.text() == "Bounding Box"]
    if boxes:
        boxes[0].click()
    app.processEvents()
    check("SolidWorks rows: a button has a picture and a real tool adds a shape",
          not no_picture and bool(boxes)
          and len(editor.scene.objects) == before + 1,
          (no_picture[:3], before, len(editor.scene.objects),
           editor.info.text()[:60]))

    flat = omp.surface_planar("rect", 40.0, 30.0, "xy")
    wall = omp.surface_thicken(flat, 2.0)
    tube = omp.surface_revolved(40.0, 15.0)
    check("Surface engine: a skin thickens into a closed solid",
          len(flat) == 2 and len(tube) == 72 and len(wall) == 12
          and abs(omp.mesh_volume(wall) - 2400.0) < 1.0,
          (len(flat), len(tube), len(wall), round(omp.mesh_volume(wall), 1)))

    beam = omp.beam_check([40.0, 30.0, 15.0], 500.0)
    image, _summary = omp.drawing_image(
        omp.surface_planar("rect", 40.0, 30.0, "xy"), "Test", "3view")
    code = omp.cam_profile_gcode([40.0, 30.0, 15.0])
    check("Engines: the beam, the drawing sheet and the G-code agree",
          abs(beam["stress"] - 17.8) < 0.2
          and abs(beam["deflection"] - 0.006) < 0.001
          and image.width() == 1680 and image.height() == 1188
          and image.pixelColor(5, 5).red() == 255
          and code.startswith("; OmniPixel CAM") and "M30" in code
          and "G1 Z" in code,
          (round(beam["stress"], 2), round(beam["deflection"], 4),
           image.width(), image.height()))

    vault = omp.pdm_vault()
    temp_folder = tempfile.gettempdir().lower()
    check("Engines: the PDM vault is on the disk, not in the temp folder",
          "omnipixel-engines" not in vault.lower()
          and not vault.lower().startswith(temp_folder), vault)
    sw_names = [name for _l, _m, groups in omp.SOLIDWORKS_MODULES
                for _t, items in groups for name, _txt in items
                if name not in omp.SOLIDWORKS_HAVE]
    all_names = []
    for _l, _m, groups in omp.SOLIDWORKS_MODULES:
        for _t, items in groups:
            for name, _txt in items:
                if name not in all_names:
                    all_names.append(name)
    pictures = set()
    grey_pictures = set()
    for name in all_names:
        for colour, bucket in ((None, pictures), ("#d4d4d8", grey_pictures)):
            image = omp.sw_icon(name, 24, color=colour).pixmap(48, 48).toImage()
            buffer = QBuffer()
            buffer.open(QBuffer.OpenModeFlag.WriteOnly)
            image.save(buffer, "PNG")
            bucket.add(bytes(buffer.data()))
    check("Toolbar icons: every tool button has its own picture",
          len(pictures) == len(all_names) and len(sw_names) > 180
          and len(grey_pictures) == len(all_names),
          (len(pictures), len(grey_pictures), len(all_names), len(sw_names)))
    plan = omp.sw_icon_plan()
    shape_names = [plan[name][0] for name in all_names]
    named = [name for name in all_names if name in omp.SW_ICON_EXACT]
    check("Toolbar icons: the shape is different, not only the colour",
          len(set(shape_names)) == len(all_names) == len(named),
          (len(all_names), len(set(shape_names)), len(named)))
    family_draws = []
    original_family = omp._sw_paint_family
    omp._sw_paint_family = lambda painter, family, s: family_draws.append(family)
    try:
        canvas = omp.QImage(48, 48, omp.QImage.Format.Format_ARGB32)
        canvas.fill(0)
        painter = omp.QPainter(canvas)
        for shape_name in set(shape_names):
            omp._sw_paint_shape(painter, shape_name, 2.0)
        painter.end()
    finally:
        omp._sw_paint_family = original_family
    check("Toolbar icons: every shape has its own painter",
          not family_draws, family_draws[:5])

    def ink(name):
        image = omp.sw_icon(name, 24, color="#d4d4d8").pixmap(32, 32).toImage()
        pixels = set()
        for y in range(image.height()):
            for x in range(image.width()):
                if image.pixelColor(x, y).alpha() > 0:
                    pixels.add((x, y))
        return pixels

    masks = {}
    worst = (0.0, "", "")
    for _module, _unused, bars in omp.SOLIDWORKS_MODULES:
        for _title, items in bars:
            names = [name for name, _text in items]
            for first, second in zip(names, names[1:]):
                if first not in masks:
                    masks[first] = ink(first)
                if second not in masks:
                    masks[second] = ink(second)
                union = len(masks[first] | masks[second]) or 1
                score = len(masks[first] & masks[second]) / union
                if score > worst[0]:
                    worst = (score, first, second)
    check("Toolbar icons: neighbours in one bar have their own shape",
          worst[0] < 0.8, (round(worst[0], 3), worst[1], worst[2]))
    wants = {"Fillet": "fillet", "Corner Rectangle": "rectangle_corner",
             "Cut with Surface": "cut_surface", "Circle": "circle",
             "Point": "point_shape", "Line": "line_shape",
             "Planar Surface": "surface_plane", "Hem": "sheet_hem",
             "Detail View": "drawing_detail", "Core": "mold_core",
             "Edge Flange": "edge_flange", "Knit Surface": "surface_knit",
             "Fully Define Sketch": "define_sketch",
             "SOLIDWORKS Flow Simulation": "cfd"}
    wrong = [name for name, shape in wants.items()
             if omp.sw_icon_family(name) != shape]
    sketch_items = [item for _title, items in
                    omp.SOLIDWORKS_BY_WORKBENCH["SW Sketching"]
                    for item in items]
    sketch_shapes = {omp.sw_icon_family(tool) for tool, _text in sketch_items}
    check("Toolbar icons: the picture follows the words of the tool",
          not wrong and len(sketch_shapes) == len(sketch_items),
          (wrong[:3], len(sketch_shapes), len(sketch_items)))

    folder = omp.freecad_icon_folder()
    missing = sorted({omp.FREECAD_ICON_FILES[key] for key in omp.FREECAD_ICON_FILES
                      if not os.path.isfile(os.path.join(folder or "",
                                                         omp.FREECAD_ICON_FILES[key]))})
    check("Toolbar icons: the FreeCAD icon files are in the project",
          folder is not None and not missing, (folder, missing[:4]))
    check("Toolbar icons: the buttons use the FreeCAD files",
          omp.FREECAD_ICON_FILES.get("add_box") == "PartDesign_AdditiveBox.svg"
          and omp.FREECAD_ICON_FILES.get("fillet") == "PartDesign_Fillet.svg"
          and omp.FREECAD_ICON_FILES.get("fit") == "zoom-all.svg"
          and len(omp.FREECAD_ICON_FILES) > 35,
          len(omp.FREECAD_ICON_FILES))

    clipped = [b.text() for b in buttons
               if b.isVisible() and b.sizeHint().width() - b.width() > 2]
    check("Toolbar icons: the labelled buttons keep their full width",
          not clipped, clipped[:4])

    win.close()
    # --- curves and adjustment layers -------------------------------------
    check("Curves: a straight line leaves the tone alone",
          np.allclose(omp.curve_lut([[0, 0], [255, 255]]),
                      np.linspace(0, 1, 256), atol=0.01))
    pulled = omp.curve_lut([[0, 0], [128, 160], [255, 255]])
    check("Curves: a pulled point lifts the midtones",
          float(pulled[128]) > 0.6 and float(pulled[0]) == 0.0
          and abs(float(pulled[255]) - 1.0) < 1e-6, round(float(pulled[128]), 3))
    flat = np.full((8, 8, 3), 0.5, np.float32)
    lift_curve = omp.default_adjustment("curves")
    lift_curve["curves"]["master"] = [[0, 0], [128, 190], [255, 255]]
    lifted_mean = float(omp.apply_adjustment(flat, lift_curve).mean())
    check("Curves: the adjustment lifts a flat grey", lifted_mean > 0.6,
          round(lifted_mean, 3))

    win._make_new_document(64, 48)
    win.engine.layers[0].rgba[:, :, :3] = 0.25
    win.engine.layers[0].rgba[:, :, 3] = 1.0
    plain = float(win.engine.render(1.0).astype(np.float32).mean())
    win._push_history()
    live = win.engine.add_adjustment_layer("curves")
    live.adjust["curves"]["master"] = [[0, 0], [128, 190], [255, 255]]
    bright = float(win.engine.render(1.0).astype(np.float32).mean())
    check("Adjustment layer: it brightens the picture under it",
          bright > plain + 5, (round(plain, 1), round(bright, 1)))
    check("Adjustment layer: it has no pixels of its own",
          omp.is_adjustment(live) and live.rgba.shape[0] == 1)
    live.adjust["curves"]["master"] = [[0, 0], [255, 255]]
    back = float(win.engine.render(1.0).astype(np.float32).mean())
    check("Adjustment layer: a new curve shows at once", abs(back - plain) < 1.0,
          round(back, 1))
    win.undo()
    check("Adjustment layer: undo takes it back",
          not any(omp.is_adjustment(l) for l in win.engine.layers))
    win.redo()
    check("Adjustment layer: redo brings it back",
          any(omp.is_adjustment(l) for l in win.engine.layers))
    small_engine = omp.build_preview_engine(omp.preview_snapshot(win.engine, 0.5))
    check("Preview: the small copy keeps the adjustment layer",
          any(omp.is_adjustment(l) for l in small_engine.layers))

    line = omp.AnimationTimeline(12.0, 24)
    line.set_pose("Box", 0, pos=[0, 0], scale=1.0, rot=0.0, opacity=1.0)
    project_path = os.path.join(TMP, "adjust_layers.omp")
    win.engine.save_project(project_path, None, line.to_dict())
    reader = omp.PhotoshopEngine()
    reader.load_project(project_path)
    check("Project: an adjustment layer keeps its curve",
          any(omp.is_adjustment(l) and "curves" in l.adjust for l in reader.layers))
    check("Project: the keyframe timeline is saved",
          reader.last_timeline is not None
          and omp.AnimationTimeline.from_dict(reader.last_timeline).length == 24)

    # --- keyframe timeline -------------------------------------------------
    line = omp.AnimationTimeline(12.0, 24)
    line.set_pose("Sky", 0, pos=[0, 0], scale=1.0, rot=0.0, opacity=1.0)
    line.set_pose("Sky", 10, pos=[100, 0], scale=2.0, rot=90.0, opacity=0.5)
    middle = line.values("Sky", 5)
    check("Timeline: a pose writes four keys",
          len(line.keys("Sky", "pos")) == 2 and len(line.key_frames("Sky")) == 2)
    check("Timeline: the values glide between two keys",
          abs(middle["pos"][0] - 50.0) < 1e-6 and abs(middle["scale"] - 1.5) < 1e-6
          and abs(middle["rot"] - 45.0) < 1e-6
          and abs(middle["opacity"] - 0.75) < 1e-6, middle)
    check("Timeline: after the last key the value stays",
          line.values("Sky", 20)["opacity"] == 0.5)
    check("Timeline: a value with no keys is normal",
          line.values("Other", 3)["scale"] == 1.0)
    check("Timeline: it saves and loads",
          abs(omp.AnimationTimeline.from_dict(line.to_dict())
              .values("Sky", 5)["scale"] - 1.5) < 1e-6)
    check("Timeline: it deletes a key",
          line.remove_pose("Sky", 10) and len(line.keys("Sky", "rot")) == 1,
          line.keys("Sky", "rot"))

    win._make_new_document(64, 48)
    win.engine.layers[0].rgba[:] = 1.0
    box = omp.Layer("Box", np.zeros((48, 64, 4), np.float32))
    box.rgba[10:20, 5:15, :3] = 0.0
    box.rgba[10:20, 5:15, 3] = 1.0
    win.engine.layers.append(box)
    slide = omp.AnimationTimeline(12.0, 24)
    slide.set_pose("Box", 0, pos=[0, 0])
    slide.set_pose("Box", 10, pos=[30, 0])
    first = omp.timeline_frame_image(win.engine, slide, 0, 1.0)
    moved = omp.timeline_frame_image(win.engine, slide, 10, 1.0)
    check("Timeline: a frame moves the layer it keys",
          first is not None and moved is not None
          and int(first[15, 8].mean()) < 60 and int(moved[15, 38].mean()) < 60
          and int(moved[15, 8].mean()) > 200,
          (int(first[15, 8].mean()), int(moved[15, 38].mean())))

    win.timeline = omp.AnimationTimeline(12.0, 12)
    timeline_window = omp.TimelineDialog(win)
    timeline_window.write_key(0)
    timeline_window.write_key(6)
    check("Timeline window: Add Key writes on the open layer",
          len(timeline_window.timeline().key_frames("Background")) == 2,
          timeline_window.timeline().key_frames("Background"))
    timeline_window.show_frame(6)
    check("Timeline window: the playhead draws the frame",
          timeline_window.frame == 6
          and not timeline_window.preview.pixmap().isNull())
    timeline_window.close()

    # --- microphone recording ---------------------------------------------
    class FakeMic:
        opened = []

        @staticmethod
        def InputStream(**options):
            FakeMic.opened.append(options)

            class FakeStream:
                def start(self):
                    pass

                def stop(self):
                    pass

                def close(self):
                    pass

            return FakeStream()

    FakeMic.__name__ = "sounddevice"
    recorder = omp.AudioRecorder(22050, 1, module=FakeMic)
    started = recorder.start()
    recorder._push(np.full((120, 1), 0.5, np.float32))
    recorder._push(np.full((80, 1), -0.25, np.float32))
    take = recorder.stop()
    check("Recorder: it opens the microphone library and keeps the sound",
          started and len(take) == 200 and abs(float(take[0]) - 0.5) < 1e-6
          and bool(FakeMic.opened), (len(take), FakeMic.opened[:1]))
    raw = omp.wav_bytes(take, 22050)
    check("Recorder: a take becomes a 16-bit WAV",
          raw[:4] == b"RIFF" and len(raw) > 200, len(raw))
    class FakeSoundDevice:
        __name__ = 'sounddevice'

        class default:
            device = (1, 0)

        @staticmethod
        def query_hostapis():
            return [{'name': 'MME'}, {'name': 'WASAPI'}]

        @staticmethod
        def query_devices():
            return [{'name': 'Speakers', 'max_input_channels': 0, 'hostapi': 0,
                     'default_samplerate': 44100.0},
                    {'name': 'Headset Mic', 'max_input_channels': 2, 'hostapi': 1,
                     'default_samplerate': 48000.0},
                    {'name': 'USB Mic', 'max_input_channels': 1, 'hostapi': 0,
                     'default_samplerate': 44100.0}]

    FakeSoundDevice.__name__ = "sounddevice"
    found = omp.audio_input_devices(FakeSoundDevice)
    check("Recorder: the window can list the input devices",
          [d['name'] for d in found] == ['Headset Mic', 'USB Mic']
          and found[0]['default'] and found[0]['channels'] == 2
          and found[0]['api'] == 'WASAPI', [d['name'] for d in found])
    label = omp.device_label(found[0])
    check("Recorder: a device line shows the name, the API and the rate",
          label.startswith('* Headset Mic') and 'WASAPI' in label
          and '48,000 Hz' in label, label)

    FakeMic.opened = []
    tuned = omp.AudioRecorder(48000, 2, module=FakeMic, device=2)
    tuned.start()
    tuned._push(np.zeros((10, 2), np.float32))
    tuned.stop()
    check("Recorder: the chosen device goes to the microphone library",
          FakeMic.opened[-1].get('device') == 2
          and FakeMic.opened[-1].get('channels') == 2, FakeMic.opened[-1])

    pauser = omp.AudioRecorder(8000, 1, module=FakeMic)
    pauser.start()
    pauser._push(np.ones((10, 1), np.float32))
    pauser.pause()
    pauser._push(np.ones((40, 1), np.float32))
    held = pauser.frames
    pauser.resume()
    pauser._push(np.ones((10, 1), np.float32))
    pauser.stop()
    check("Recorder: Pause drops the sound and Resume brings it back",
          held == 10 and pauser.frames == 20, (held, pauser.frames))

    tailer = omp.AudioRecorder(1000, 1, module=FakeMic)
    tailer.start()
    tailer._push(np.full((900, 1), 0.1, np.float32))
    tailer._push(np.full((100, 1), 0.9, np.float32))
    tail = tailer.tail(0.2)
    tailer.stop()
    check("Recorder: the wave view can ask for the last seconds only",
          len(tail) == 200 and abs(float(tail[-1]) - 0.9) < 1e-6, len(tail))

    louder = omp.apply_record_gain(np.full(8, 0.5, np.float32), 6.0)
    hot = omp.apply_record_gain(np.full(8, 0.9, np.float32), 12.0)
    check("Recorder: the input gain lifts the take and stops at full scale",
          float(louder[0]) > 0.98 and float(hot.max()) <= 1.0,
          (float(louder[0]), float(hot.max())))
    check("Recorder: a peak becomes a dB number",
          abs(omp.record_dbfs(0.5) + 6.02) < 0.05, omp.record_dbfs(0.5))

    record_window = omp.RecordDialog()
    wanted = ("pip install sounddevice" if omp.audio_input_backend() is None
              else "Microphone library")
    check("Recorder: the window tells the user what is needed",
          wanted in record_window.message.text(), record_window.message.text()[:40])
    check("Recorder: the window has a device picker, a meter and a wave view",
          hasattr(record_window, "combo_device")
          and record_window.btn_refresh.isEnabled()
          and hasattr(record_window, "meter") and hasattr(record_window, "scope"),
          record_window.combo_device.count())
    check("Recorder: the window offers a countdown, a name and Pause",
          record_window.combo_countdown.count() == 4
          and record_window.take_name() == "Recording"
          and not record_window.btn_ok.isEnabled()
          and not record_window.btn_pause.isEnabled(),
          (record_window.combo_countdown.count(), record_window.take_name()))
    check("Recorder: the window shows the device list it found",
          record_window.combo_device.isEnabled() == bool(record_window.devices),
          len(record_window.devices))
    record_window.close()

    win.audio_editor.clear_all()
    win.audio_editor.insert_recording(take, 22050, name="Mic test")
    check("Audio: a take fills an empty sound",
          win.audio_editor.data is not None and len(win.audio_editor.data) == 200)
    check("Audio: the take keeps the name from the record window",
          win.audio_editor.name == "Mic test", win.audio_editor.name)
    win.audio_editor.clear_all()
    win.audio_editor.load_data(np.zeros((400, 1), np.float32), 22050, None, "Take test")
    win.audio_editor.sel = (100, 200)
    made = win.audio_editor.insert_recording(take, 22050)
    check("Audio: a take replaces the selection",
          made == 200 and len(win.audio_editor.data) == 500
          and win.audio_editor.sel == (100, 300),
          (made, len(win.audio_editor.data), win.audio_editor.sel))
    win.audio_editor.clear_all()
    win.audio_editor.load_data(np.full((1000, 1), 0.25, np.float32), 22050,
                               None, "Paste test")
    win.audio_editor.sel = (0, 100)
    win.audio_editor.copy()
    win.audio_editor.sel = (0, 0)
    win.audio_editor.playhead = 400
    win.audio_editor.paste()
    check("Audio: paste with no selection inserts at the cursor",
          len(win.audio_editor.data) == 1100
          and win.audio_editor.sel == (400, 500)
          and win.audio_editor.playhead == 500,
          (len(win.audio_editor.data), win.audio_editor.sel, win.audio_editor.playhead))
    check("Audio: paste keeps the sound after the cursor",
          abs(float(win.audio_editor.data[499, 0]) - 0.25) < 1e-6
          and len(win.audio_editor.data) - 500 == 600)
    win.audio_editor.load_data(np.zeros((400, 1), np.float32), 22050, None, "Insert test")
    win.audio_editor.sel = (0, 0)
    win.audio_editor.playhead = 0
    made = win.audio_editor.insert_recording(take, 22050)
    check("Audio: a take with no selection adds to the sound",
          made == 200 and len(win.audio_editor.data) == 600,
          (made, len(win.audio_editor.data)))
    win.audio_editor.load_data(np.zeros((900, 1), np.float32), 22050, None, "Cut test")
    win.audio_editor.sel = (200, 300)
    win.audio_editor.cut()
    check("Audio: a cut leaves the cursor where the sound was taken out",
          len(win.audio_editor.data) == 800 and win.audio_editor.playhead == 200,
          (len(win.audio_editor.data), win.audio_editor.playhead))
    win.audio_editor.paste()
    check("Audio: a paste after a cut goes back in at the same place",
          len(win.audio_editor.data) == 900 and win.audio_editor.sel == (200, 300),
          (len(win.audio_editor.data), win.audio_editor.sel))
    win.audio_editor.clear_all()
    check("Audio: the editor has a Record button",
          hasattr(win.audio_editor, "btn_record"))

    stereo_take = np.stack([np.full(1000, 0.8, np.float32),
                            np.full(1000, 0.4, np.float32)], axis=1)
    win.audio_editor.load_data(stereo_take, 44100, None, "Stereo take")
    win.audio_editor.sel = (200, 600)
    win.audio_editor.downmix_mono()
    mono_take = win.audio_editor.data
    downmix_ok = (mono_take.shape == (1000, 1)
                  and abs(float(mono_take[100, 0]) - 0.6) < 1e-4
                  and abs(float(mono_take[400, 0]) - 0.6) < 1e-4)
    win.audio_editor.load_data(np.full((1000, 1), 0.3, np.float32),
                               44100, None, "Mono take")
    win.audio_editor.sel = (200, 600)
    win.audio_editor.make_stereo()
    made_stereo = win.audio_editor.data
    check("Audio: Downmix Mono and Make Stereo work on part of a track",
          downmix_ok and made_stereo.shape == (1000, 2)
          and abs(float(made_stereo[400, 1]) - 0.3) < 1e-4
          and abs(float(made_stereo[100, 1]) - 0.3) < 1e-4,
          (mono_take.shape, made_stereo.shape))

    wave_editor = win.audio_editor
    stereo_wave = np.stack([np.full(1000, 0.4, np.float32),
                            np.full(1000, 0.2, np.float32)], axis=1)
    wave_editor.clear_all()
    wave_editor.load_data(stereo_wave, 44100, None, "Stereo lanes")
    wave_editor.wave.resize(700, 260)
    stereo_buttons = (wave_editor.channel_buttons["both"].isEnabled()
                      and wave_editor.channel_buttons["left"].isEnabled()
                      and wave_editor.channel_buttons["right"].isEnabled()
                      and wave_editor.channel_buttons["both"].isChecked())

    def wave_drag(x1, y1, x2, y2):
        wave_editor.wave.mousePressEvent(QMouseEvent(
            QEvent.Type.MouseButtonPress, QPointF(x1, y1), QPointF(x1, y1),
            Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier))
        wave_editor.wave.mouseMoveEvent(QMouseEvent(
            QEvent.Type.MouseMove, QPointF(x2, y2), QPointF(x2, y2),
            Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier))
        wave_editor.wave.mouseReleaseEvent(QMouseEvent(
            QEvent.Type.MouseButtonRelease, QPointF(x2, y2), QPointF(x2, y2),
            Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier))

    left_y, right_y = 86, 200
    wave_editor.spin_gain.setValue(6.0)
    gain_factor = 10.0 ** (6.0 / 20.0)
    wave_drag(100, left_y, 500, left_y)
    left_pick = (wave_editor.channel_mode == "left"
                 and wave_editor.channel_buttons["left"].isChecked()
                 and 100 < wave_editor.sel[0] < wave_editor.sel[1] < 800)
    left_before = float(wave_editor.data[50, 0])
    right_before = float(wave_editor.data[400, 1])
    wave_editor.apply_gain()
    left_gain_ok = (
        abs(float(wave_editor.data[50, 0]) - left_before) < 1e-4
        and abs(float(wave_editor.data[400, 0]) - 0.4 * gain_factor) < 1e-3
        and abs(float(wave_editor.data[400, 1]) - right_before) < 1e-4
        and abs(float(wave_editor.data[900, 0]) - 0.4) < 1e-4)
    wave_editor.load_data(stereo_wave, 44100, None, "Stereo lanes")
    wave_drag(100, right_y, 500, right_y)
    right_pick = wave_editor.channel_mode == "right"
    wave_editor.apply_gain()
    right_gain_ok = (
        abs(float(wave_editor.data[400, 1]) - 0.2 * gain_factor) < 1e-3
        and abs(float(wave_editor.data[400, 0]) - 0.4) < 1e-4
        and abs(float(wave_editor.data[50, 1]) - 0.2) < 1e-4)
    wave_editor.load_data(stereo_wave, 44100, None, "Stereo lanes")
    wave_drag(100, left_y, 500, right_y)
    both_pick = (wave_editor.channel_mode == "both"
                 and wave_editor.channel_buttons["both"].isChecked())
    wave_editor.apply_gain()
    both_gain_ok = (
        abs(float(wave_editor.data[400, 0]) - 0.4 * gain_factor) < 1e-3
        and abs(float(wave_editor.data[400, 1]) - 0.2 * gain_factor) < 1e-3
        and abs(float(wave_editor.data[50, 0]) - 0.4) < 1e-4
        and abs(float(wave_editor.data[50, 1]) - 0.2) < 1e-4)
    wave_editor.load_data(stereo_wave, 44100, None, "Stereo lanes")
    wave_editor.set_channel_mode("left")
    wave_editor.set_selection(200, 600)
    wave_editor.delete_selection()
    delete_left_ok = (
        len(wave_editor.data) == 1000
        and float(np.max(np.abs(wave_editor.data[200:600, 0]))) < 1e-6
        and abs(float(wave_editor.data[400, 1]) - 0.2) < 1e-4
        and abs(float(wave_editor.data[50, 0]) - 0.4) < 1e-4)
    wave_editor.clear_all()
    wave_editor.load_data(np.full((1000, 1), 0.3, np.float32),
                          44100, None, "Mono take")
    mono_ok = (not wave_editor.channel_buttons["left"].isEnabled()
               and not wave_editor.channel_buttons["right"].isEnabled()
               and wave_editor.channel_buttons["both"].isChecked()
               and wave_editor.channel_mode == "both")
    check("Audio: a stereo wave picks left, right or both channels",
          stereo_buttons and left_pick and left_gain_ok and right_pick
          and right_gain_ok and both_pick and both_gain_ok
          and delete_left_ok and mono_ok,
          (stereo_buttons, left_pick, left_gain_ok, right_pick,
           right_gain_ok, both_pick, both_gain_ok, delete_left_ok, mono_ok))

    wave_editor.clear_all()
    two_takes = np.full((1000, 2), 0.3, np.float32)
    wave_editor.load_data(two_takes, 44100, None, "First take")
    wave_editor.add_track(np.full((1000, 2), 0.2, np.float32), 44100, None,
                          "Second take")
    wave_editor.wave.resize(700, 360)
    row_height = wave_editor.wave.row_height()
    first_top = wave_editor.wave.RULER + row_height
    first_wave_top = first_top + 3
    first_lane = max(6.0, row_height - 6) / 2.0

    def lane_rects_ok(rects, row_top, lanes):
        if not rects:
            return False
        allowed_top = row_top + 3
        allowed_bottom = row_top + row_height - 3 + 0.01
        return all(allowed_top - 0.01 <= rect.top()
                   and rect.bottom() <= allowed_bottom for rect in rects) \
            and len(rects) == lanes

    wave_editor.set_channel_mode("left")
    wave_editor.set_selection(100, 500)
    left_rects = wave_editor.wave._selection_rects()
    left_row_ok = (lane_rects_ok(left_rects, first_top, 1)
                   and left_rects[0].top() >= first_wave_top - 0.01
                   and left_rects[0].bottom() <= first_wave_top + first_lane + 0.01)
    wave_editor.set_channel_mode("both")
    both_rects = wave_editor.wave._selection_rects()
    both_row_ok = lane_rects_ok(both_rects, first_top, 2)
    wave_drag(200, 29 + 30, 600, 29 + 30)
    top_left_pick = (wave_editor.active == 0
                     and wave_editor.channel_mode == "left")
    top_left_rects = wave_editor.wave._selection_rects()
    top_left_ok = (lane_rects_ok(top_left_rects, wave_editor.wave.RULER, 1)
                   and all(rect.bottom() <= wave_editor.wave.RULER + row_height
                           for rect in top_left_rects))
    check("Audio: the highlight stays on the picked lanes of one track",
          left_row_ok and both_row_ok and top_left_pick and top_left_ok,
          (left_row_ok, both_row_ok, top_left_pick, top_left_ok,
           [(round(r.top(), 1), round(r.bottom(), 1)) for r in both_rects]))

    # --- highlight several tracks at once ----------------------------------
    editor_multi = win.audio_editor
    first_multi = np.stack([np.full(1000, 0.4, np.float32),
                            np.full(1000, 0.2, np.float32)], axis=1)
    second_multi = np.stack([np.full(1000, 0.3, np.float32),
                             np.full(1000, 0.1, np.float32)], axis=1)

    def load_pair():
        editor_multi.clear_all()
        editor_multi.load_data(first_multi, 44100, None, "First take")
        editor_multi.add_track(second_multi, 44100, None, "Second take")
        editor_multi.set_active(0)
        editor_multi.wave.resize(700, 360)

    def drag_multi(x1, y1, x2, y2):
        editor_multi.wave.mousePressEvent(QMouseEvent(
            QEvent.Type.MouseButtonPress, QPointF(x1, y1), QPointF(x1, y1),
            Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier))
        editor_multi.wave.mouseMoveEvent(QMouseEvent(
            QEvent.Type.MouseMove, QPointF(x2, y2), QPointF(x2, y2),
            Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier))
        editor_multi.wave.mouseReleaseEvent(QMouseEvent(
            QEvent.Type.MouseButtonRelease, QPointF(x2, y2), QPointF(x2, y2),
            Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier))

    load_pair()
    wave_m = editor_multi.wave
    row_h = wave_m.row_height()
    lane_h = max(6.0, row_h - 6.0) / 2.0
    y0_left = wave_m.RULER + 3 + lane_h * 0.5
    y1_left = wave_m.RULER + row_h + 3 + lane_h * 0.5
    y1_right = wave_m.RULER + row_h + 3 + lane_h * 1.5
    drag_multi(300, y0_left, 600, y1_left)
    picked_left = (editor_multi.active == 0
                   and editor_multi.channel_mode == "left"
                   and editor_multi.selected_track_indexes() == [0, 1])
    rects_left = wave_m._selection_rects()
    want_left_tops = [wave_m.RULER + 3, wave_m.RULER + row_h + 3]
    left_lanes_ok = (len(rects_left) == 2
                     and all(any(abs(rect.top() - want) < 0.1
                                 for rect in rects_left)
                             for want in want_left_tops))
    load_pair()
    drag_multi(300, y0_left, 600, y1_right)
    picked_both = (editor_multi.channel_mode == "both"
                   and editor_multi.selected_track_indexes() == [0, 1])
    rects_both = wave_m._selection_rects()
    both_lanes_ok = (len(rects_both) == 4
                     and len({round(rect.top(), 1)
                              for rect in rects_both}) == 4)
    editor_multi.highlight_all_tracks()
    menu_multi = wave_m._build_menu()
    labels_multi = ([act.text() for act in all_actions(menu_multi)]
                    if menu_multi is not None else [])
    if menu_multi is not None:
        menu_multi.deleteLater()
    menu_multi_ok = all(label in labels_multi for label in
                        ("Highlight Tracks", "This Track Only", "All Tracks"))

    load_pair()
    drag_multi(300, y0_left, 600, y1_left)
    editor_multi.spin_gain.setValue(6.0)
    gain_factor = 10.0 ** (6.0 / 20.0)
    span = editor_multi.sel
    editor_multi.apply_gain()
    data0 = editor_multi.tracks[0]["data"]
    data1 = editor_multi.tracks[1]["data"]
    middle = (span[0] + span[1]) // 2
    multi_gain_ok = (
        abs(float(data0[middle, 0]) - 0.4 * gain_factor) < 1e-3
        and abs(float(data0[middle, 1]) - 0.2) < 1e-4
        and abs(float(data1[middle, 0]) - 0.3 * gain_factor) < 1e-3
        and abs(float(data1[middle, 1]) - 0.1) < 1e-4
        and abs(float(data0[10, 0]) - 0.4) < 1e-4
        and abs(float(data1[10, 0]) - 0.3) < 1e-4)
    multi_undo_ok = False
    multi_redo_ok = False
    if multi_gain_ok:
        editor_multi.undo()
        undo0 = editor_multi.tracks[0]["data"]
        undo1 = editor_multi.tracks[1]["data"]
        multi_undo_ok = (abs(float(undo0[middle, 0]) - 0.4) < 1e-4
                         and abs(float(undo1[middle, 0]) - 0.3) < 1e-4
                         and not editor_multi.tracks[0]["undo"]
                         and not editor_multi.tracks[1]["undo"])
        editor_multi.redo()
        redo0 = editor_multi.tracks[0]["data"]
        redo1 = editor_multi.tracks[1]["data"]
        multi_redo_ok = (
            abs(float(redo0[middle, 0]) - 0.4 * gain_factor) < 1e-3
            and abs(float(redo1[middle, 0]) - 0.3 * gain_factor) < 1e-3
            and len(editor_multi.tracks[0]["undo"]) == 1
            and len(editor_multi.tracks[1]["undo"]) == 1)

    load_pair()
    drag_multi(300, y0_left, 600, y1_right)
    del_span = editor_multi.sel[1] - editor_multi.sel[0]
    editor_multi.delete_selection()
    deleted0 = editor_multi.tracks[0]["data"]
    deleted1 = editor_multi.tracks[1]["data"]
    multi_delete_ok = (
        del_span > 0
        and len(deleted0) == len(deleted1) == 1000 - del_span
        and abs(float(deleted0[10, 0]) - 0.4) < 1e-4
        and abs(float(deleted1[10, 0]) - 0.3) < 1e-4
        and len(editor_multi.tracks[0]["undo"]) == 1
        and len(editor_multi.tracks[1]["undo"]) == 1)
    check("Audio: drag across rows to highlight and edit several tracks",
          picked_left and left_lanes_ok and picked_both and both_lanes_ok
          and menu_multi_ok and multi_gain_ok and multi_undo_ok
          and multi_redo_ok and multi_delete_ok,
          (picked_left, left_lanes_ok, picked_both, both_lanes_ok,
           menu_multi_ok, multi_gain_ok, multi_undo_ok, multi_redo_ok,
           multi_delete_ok))

    # --- trim, paste and insert silence on several highlighted tracks ------
    load_pair()
    editor_multi.set_channel_mode("both")
    editor_multi.set_selection(200, 600)
    editor_multi.set_track_selection([0, 1])
    editor_multi.trim_to_selection()
    trim0 = editor_multi.tracks[0]["data"]
    trim1 = editor_multi.tracks[1]["data"]
    trim_ok = (len(trim0) == len(trim1) == 400
               and abs(float(trim0[0, 0]) - 0.4) < 1e-4
               and abs(float(trim0[0, 1]) - 0.2) < 1e-4
               and abs(float(trim1[0, 0]) - 0.3) < 1e-4
               and abs(float(trim1[0, 1]) - 0.1) < 1e-4
               and editor_multi.sel == (0, 400)
               and editor_multi.playhead == 0
               and len(editor_multi.tracks[0]["undo"]) == 1
               and len(editor_multi.tracks[1]["undo"]) == 1)
    editor_multi.undo()
    trim_undo_ok = (
        len(editor_multi.tracks[0]["data"]) == 1000
        and len(editor_multi.tracks[1]["data"]) == 1000
        and abs(float(editor_multi.tracks[1]["data"][900, 1]) - 0.1) < 1e-4
        and not editor_multi.tracks[0]["undo"]
        and not editor_multi.tracks[1]["undo"])
    check("Audio: trim changes all highlighted tracks and undo restores them",
          trim_ok and trim_undo_ok,
          (trim_ok, trim_undo_ok, len(editor_multi.tracks[1]["data"])))

    load_pair()
    editor_multi.set_channel_mode("both")
    editor_multi.set_selection(0, 100)
    editor_multi.copy()
    editor_multi.sel = (0, 0)
    editor_multi.playhead = 400
    editor_multi.set_track_selection([0, 1])
    editor_multi.paste()
    paste0 = editor_multi.tracks[0]["data"]
    paste1 = editor_multi.tracks[1]["data"]
    paste_ok = (len(paste0) == len(paste1) == 1100
                and abs(float(paste0[450, 1]) - 0.2) < 1e-4
                and abs(float(paste1[450, 1]) - 0.2) < 1e-4
                and abs(float(paste1[100, 1]) - 0.1) < 1e-4
                and abs(float(paste1[550, 1]) - 0.1) < 1e-4
                and editor_multi.sel == (400, 500)
                and editor_multi.playhead == 500
                and len(editor_multi.tracks[0]["undo"]) == 1
                and len(editor_multi.tracks[1]["undo"]) == 1)
    editor_multi.undo()
    paste_undo_ok = (
        len(editor_multi.tracks[0]["data"]) == 1000
        and len(editor_multi.tracks[1]["data"]) == 1000
        and abs(float(editor_multi.tracks[1]["data"][450, 1]) - 0.1) < 1e-4
        and not editor_multi.tracks[0]["undo"]
        and not editor_multi.tracks[1]["undo"])
    check("Audio: paste changes all highlighted tracks and undo restores them",
          paste_ok and paste_undo_ok,
          (paste_ok, paste_undo_ok, len(editor_multi.tracks[1]["data"])))

    load_pair()
    editor_multi.set_channel_mode("both")
    editor_multi.set_track_selection([0, 1])
    editor_multi.sel = (0, 0)
    editor_multi.playhead = 400
    gap = max(1, int(editor_multi.rate))
    editor_multi.insert_silence()
    sil0 = editor_multi.tracks[0]["data"]
    sil1 = editor_multi.tracks[1]["data"]
    silence_ok = (gap == 44100
                  and len(sil0) == len(sil1) == 1000 + gap
                  and abs(float(sil0[400, 0])) < 1e-7
                  and abs(float(sil1[400, 1])) < 1e-7
                  and abs(float(sil1[399, 1]) - 0.1) < 1e-4
                  and abs(float(sil1[400 + gap, 1]) - 0.1) < 1e-4
                  and abs(float(sil0[400 + gap, 0]) - 0.4) < 1e-4
                  and editor_multi.sel == (400, 400 + gap)
                  and editor_multi.playhead == 400 + gap
                  and len(editor_multi.tracks[0]["undo"]) == 1
                  and len(editor_multi.tracks[1]["undo"]) == 1)
    editor_multi.undo()
    silence_undo_ok = (
        len(editor_multi.tracks[0]["data"]) == 1000
        and len(editor_multi.tracks[1]["data"]) == 1000
        and abs(float(editor_multi.tracks[1]["data"][400, 1]) - 0.1) < 1e-4
        and abs(float(editor_multi.tracks[0]["data"][400, 0]) - 0.4) < 1e-4
        and not editor_multi.tracks[0]["undo"]
        and not editor_multi.tracks[1]["undo"])
    check("Audio: insert silence changes all highlighted tracks and undo restores them",
          silence_ok and silence_undo_ok,
          (silence_ok, silence_undo_ok, len(editor_multi.tracks[1]["data"])))

    # --- several tracks and stems in the audio editor ----------------------
    editor = win.audio_editor
    editor.clear_all()
    ramp = np.linspace(0.1, 0.2, 1000, dtype=np.float32)[:, None]
    editor.load_data(ramp, 22050, None, "Stem A")
    editor.add_track(np.full((1000, 1), 0.5, np.float32), 22050, None,
                     "Stem B")
    check("Audio: a second track joins the tab",
          len(editor.tracks) == 2 and editor.active == 1
          and editor.tracks[1]["name"] == "Stem B",
          (len(editor.tracks), editor.active))
    check("Audio: the active track is the one the tools change",
          abs(float(editor.data[0, 0]) - 0.5) < 1e-6
          and abs(float(editor.tracks[0]["data"][0, 0]) - 0.1) < 1e-6,
          (float(editor.data[0, 0]), float(editor.tracks[0]["data"][0, 0])))
    track_menu = editor.wave._build_menu()
    track_acts = all_actions(track_menu) if track_menu is not None else []
    track_texts = [act.text() for act in track_acts]
    needed_track_items = ("Rename Track...", "Track Level...", "Mute Track",
                          "Solo Track", "New Track", "Add Files...",
                          "Duplicate Track", "Remove Track",
                          "Move Track Up", "Move Track Down", "Mix Down",
                          "Export Stems...")
    check("Audio: the right-click menu has the track commands",
          not hasattr(editor, "table_tracks")
          and "Track: Stem B" in track_texts
          and all(item in track_texts for item in needed_track_items),
          [item for item in needed_track_items if item not in track_texts])
    mute_act = next((act for act in track_acts
                     if act.text() == "Mute Track"), None)
    if mute_act is not None:
        mute_act.trigger()
    muted_by_menu = editor.tracks[1]["mute"]
    editor.toggle_track_mute(1)
    editor.set_track_level(1, 50)
    level_by_menu = editor.tracks[1]["level"]
    editor.set_track_level(1, 100)
    editor.rename_track(1, "Second")
    renamed_by_menu = editor.tracks[1]["name"]
    editor.rename_track(1, "Stem B")
    editor.toggle_track_solo(1)
    solo_by_menu = editor.tracks[1]["solo"]
    editor.toggle_track_solo(1)
    if track_menu is not None:
        track_menu.deleteLater()
    check("Audio: the track menu Mute, Solo, Level and Rename work",
          muted_by_menu and solo_by_menu and level_by_menu == 50
          and renamed_by_menu == "Second"
          and editor.tracks[1]["name"] == "Stem B"
          and editor.tracks[1]["level"] == 100
          and not editor.tracks[1]["mute"]
          and not editor.tracks[1]["solo"],
          (muted_by_menu, solo_by_menu, level_by_menu, renamed_by_menu))

    editor.set_active(0)
    editor.sel = (0, 100)
    editor.reverse()
    check("Audio: an edit changes only the active track",
          abs(float(editor.data[0, 0]) - float(ramp[99, 0])) < 1e-6
          and abs(float(editor.tracks[1]["data"][0, 0]) - 0.5) < 1e-6
          and len(editor.undo_stack) == 1,
          (float(editor.data[0, 0]), len(editor.undo_stack)))
    editor.undo()
    check("Audio: undo belongs to its own track",
          not editor.undo_stack and abs(float(editor.data[0, 0]) - 0.1) < 0.01,
          float(editor.data[0, 0]))

    mix = editor.mix_audible()
    check("Audio: the mix adds the tracks",
          mix is not None and abs(float(mix[0, 0]) - 0.6) < 0.01,
          None if mix is None else float(mix[0, 0]))
    editor.tracks[0]["mute"] = True
    check("Audio: a muted track leaves the mix",
          abs(float(editor.mix_audible()[0, 0]) - 0.5) < 1e-6)
    editor.tracks[0]["mute"] = False
    editor.tracks[0]["solo"] = True
    check("Audio: Solo plays that track alone",
          abs(float(editor.mix_audible()[0, 0]) - 0.1) < 0.01)
    editor.tracks[0]["solo"] = False
    editor.tracks[1]["level"] = 50
    check("Audio: the level sets the place of a track in the mix",
          abs(float(editor.mix_audible()[0, 0]) - 0.35) < 0.01)
    editor.tracks[1]["level"] = 100

    editor.toggle_track_mute(0)
    muted_ok = editor.tracks[0]["mute"]
    editor.toggle_track_mute(0)
    editor.toggle_track_solo(1)
    solo_ok = editor.tracks[1]["solo"]
    editor.toggle_track_solo(1)
    check("Audio: the track commands mute and solo a track",
          muted_ok and solo_ok and not editor.tracks[0]["mute"]
          and not editor.tracks[1]["solo"]
          and abs(float(editor.mix_audible()[0, 0]) - 0.6) < 0.01)

    count = len(editor.tracks)
    editor.mix_down()
    check("Audio: Mix Down adds the mix as a new track",
          len(editor.tracks) == count + 1
          and editor.tracks[-1]["name"] == "Mix"
          and abs(float(editor.tracks[-1]["data"][0, 0]) - 0.6) < 0.01,
          (len(editor.tracks), float(editor.tracks[-1]["data"][0, 0])))
    stems = editor.export_stems(os.path.join(TMP, "editor_stems"))
    check("Audio: Export Stems writes one file for each track",
          len(stems) == count + 1
          and all(os.path.getsize(p) > 44 for p in stems),
          [os.path.basename(p) for p in stems])
    check("Audio: each stem file has the name of its track",
          os.path.basename(stems[1]).startswith("02_Stem B"),
          os.path.basename(stems[1]))

    editor.duplicate_track()
    check("Audio: Duplicate copies the active track",
          len(editor.tracks) == count + 2
          and editor.tracks[-1]["data"] is not editor.tracks[-2]["data"]
          and np.allclose(editor.tracks[-1]["data"],
                          editor.tracks[-2]["data"]))
    editor.move_track(-1)
    check("Audio: Move Up changes the order of the tracks",
          editor.active == len(editor.tracks) - 2, editor.active)
    editor.remove_track(confirm=False)
    check("Audio: Remove takes the track out",
          len(editor.tracks) == count + 1, len(editor.tracks))

    state = editor.snapshot()
    tab_copy = omp.AudioEditor()
    tab_copy.restore(state)
    check("Audio: a tab copy keeps every track and its sound",
          len(tab_copy.tracks) == len(editor.tracks)
          and tab_copy.active == editor.active
          and tab_copy.tracks[0]["name"] == editor.tracks[0]["name"]
          and np.allclose(tab_copy.tracks[0]["data"],
                          editor.tracks[0]["data"]),
          (len(tab_copy.tracks), tab_copy.active))

    editor.clear_all()
    editor.load_data(np.zeros((900, 1), np.float32), 22050, None, "Clock")
    editor.new_track()
    editor.insert_recording(np.full((200, 1), 0.2, np.float32), 22050,
                            name="Take 2")
    editor.select_all()
    check("Audio: a new empty track takes a recording",
          len(editor.tracks) == 2 and editor.active == 1
          and len(editor.data) == 200, (len(editor.tracks), editor.active))
    check("Audio: Select All covers the longest track",
          editor.sel == (0, 900), editor.sel)
    editor.remove_track(confirm=False)

    editor.clear_all()
    editor.load_data(np.full((600, 2), 0.2, np.float32), 22050, None,
                     "Lane A")
    editor.add_track(np.full((600, 2), 0.3, np.float32), 22050, None,
                     "Lane B")
    editor.wave.resize(700, 260)
    drawn = editor.wave.grab().toImage()
    first_row = editor.wave._row_at(editor.wave.RULER + 4)
    last_row = editor.wave._row_at(editor.wave.height() - 4)
    check("Audio: the wave view has a row for each track",
          not drawn.isNull() and first_row is editor.tracks[0]
          and last_row is editor.tracks[-1]
          and editor.wave.header_width() > 0,
          (drawn.size(), editor.wave.row_height()))
    editor.wave.mousePressEvent(QMouseEvent(
        QEvent.Type.MouseButtonPress, QPointF(150, 80), QPointF(150, 80),
        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier))
    check("Audio: a click on a row picks that track", editor.active == 0,
          editor.active)
    editor.remove_track(confirm=False)
    editor.wave.update()
    check("Audio: one track fills the wave like before",
          editor.wave.header_width() == 0, editor.wave.header_width())
    editor.clear_all()
    opened_dialog = []
    saved_open_dialog = QFileDialog.getOpenFileName
    QFileDialog.getOpenFileName = staticmethod(
        lambda *a, **k: (opened_dialog.append(a[1] if len(a) > 1 else "")
                         or ("", "")))
    editor.wave.mousePressEvent(QMouseEvent(
        QEvent.Type.MouseButtonPress, QPointF(200, 120),
        QPointF(200, 120), Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    wave_clicks = len(opened_dialog)
    editor.wave.mousePressEvent(QMouseEvent(
        QEvent.Type.MouseButtonPress, QPointF(200, 8), QPointF(200, 8),
        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier))
    ruler_clicks = len(opened_dialog) - wave_clicks
    QFileDialog.getOpenFileName = saved_open_dialog
    check("Audio: a click on the empty wave opens the Open Sound dialog",
          wave_clicks == 1 and ruler_clicks == 0
          and bool(opened_dialog) and opened_dialog[0] == "Open a Sound",
          (wave_clicks, ruler_clicks, opened_dialog))

    bar_menus = {a.text(): a.menu() for a in win.menuBar().actions()
                 if a.menu() is not None}
    layer_labels = [a.text() for a in all_actions(bar_menus["&Layer"])]
    check("Menu: the Layer menu offers adjustment layers",
          "Curves..." in layer_labels and "Edit Adjustment..." in layer_labels)
    mode_labels = [a.text() for a in all_actions(bar_menus["&Mode"])]
    check("Menu: Mode offers the keyframe timeline",
          "Keyframe Timeline..." in mode_labels)
    audio_labels = [a.text() for a in all_actions(bar_menus["&Audio"])]
    check("Menu: the Audio menu offers recording and the Music Studio",
          "Record from Microphone..." in audio_labels
          and "Music Studio..." in audio_labels)

    # --- brand kit: own menu right of Help, and an on/off switch -----------
    top_names = [a.text() for a in win.menuBar().actions()
                 if not a.isSeparator()]
    brand_title = win.m_brand.title()
    check("Brand kit: its own menu sits right of Help at the top",
          "&Help" in top_names and brand_title in top_names
          and brand_title == ("&Brand Kit: On"
                              if win.brand.get("enabled", True)
                              else "&Brand Kit: Off")
          and top_names.index(brand_title) == top_names.index("&Help") + 1,
          top_names[-4:])
    file_labels_now = [a.text() for a in all_actions(bar_menus["&File"])]
    brand_menu_labels = [a.text() for a in all_actions(win.m_brand)]
    brand_search = [c["name"] for c in win.searchable_commands()
                    if c["path"] == "Brand Kit"]
    check("Brand kit: the brand tools sit in the Brand Kit menu, not in File",
          not {"Brand Kit...", "Template Studio...", "Export Social Pack..."}
          & set(file_labels_now)
          and all(name in brand_menu_labels for name in (
              "Use Brand Kit", "Edit Brand Kit...", "Template Studio...",
              "Export Social Pack..."))
          and "Media Bin..." in file_labels_now
          and all(name in brand_search for name in (
              "Edit Brand Kit...", "Template Studio...",
              "Export Social Pack...")),
          (file_labels_now[-8:], brand_menu_labels, brand_search))

    # Brand Kit exports show only when the shown tab has content.
    export_names = ("Export Social Pack...", "Export App Icons...",
                    "Export Brand Kit...")
    old_ask_exports = win._ask_unsaved
    docs_before_exports = len(win.docs)
    try:
        win._ask_unsaved = lambda *a, **k: True
        win.add_tab()
        win._make_new_document(64, 48)
        win._dirty = False
        win._doc_kind = "image"
        win._update_brand_export_actions()
        blank_exports = {a.text(): a.isVisible()
                         for a in win.m_brand.actions()
                         if a.text() in export_names}
        win.engine.layers.append(
            omp.Layer("Dot", np.zeros((48, 64, 4), np.float32)))
        win._update_brand_export_actions()
        content_exports = {a.text(): a.isVisible()
                           for a in win.m_brand.actions()
                           if a.text() in export_names}
    finally:
        win._dirty = False
        while len(win.docs) > docs_before_exports:
            win.close_tab(len(win.docs) - 1)
        win._ask_unsaved = old_ask_exports
    check("Brand kit: exports show only when the tab has something to export",
          len(blank_exports) == 3 and not any(blank_exports.values())
          and len(content_exports) == 3 and all(content_exports.values()),
          (blank_exports, content_exports))
    social_results = {}
    old_ask_social = win._ask_unsaved
    docs_before_social = len(win.docs)
    saved_social_project = win.video_workspace.project
    saved_social_scene = getattr(win.view3d, "scene", None)
    saved_social_audio = getattr(win.audio_editor, "data", None)
    saved_social_kind = getattr(win, "_doc_kind", "image")
    social_project = None
    try:
        win._ask_unsaved = lambda *a, **k: True
        win.add_tab()
        win._make_new_document(64, 48)
        win._dirty = False
        social = win._brand_social_pack_action
        win._doc_kind = "image"
        win._update_brand_export_actions()
        social_results["image_blank"] = social.isVisible()
        win.engine.layers.append(
            omp.Layer("Dot", np.zeros((48, 64, 4), np.float32)))
        win._update_brand_export_actions()
        social_results["image_ready"] = social.isVisible()
        win._doc_kind = "video"
        win.video_workspace.project = omp.VideoProject()
        win._update_brand_export_actions()
        social_results["video_blank"] = social.isVisible()
        social_project = omp.VideoProject()
        social_project.add_caption("Hi", 0.0, 1.0)
        win.video_workspace.project = social_project
        win._update_brand_export_actions()
        social_results["video_ready"] = social.isVisible()
        asked_social_folder = []
        old_social_dir = omp.QFileDialog.getExistingDirectory
        win.status_label.setText("")
        omp.QFileDialog.getExistingDirectory = lambda *a, **k: (
            asked_social_folder.append(True) or "")
        try:
            win.export_social_pack()
        finally:
            omp.QFileDialog.getExistingDirectory = old_social_dir
        social_results["video_refused"] = (
            not asked_social_folder
            and "image" in win.status_label.text().lower())
        win._doc_kind = "audio"
        win.audio_editor.data = None
        win._update_brand_export_actions()
        social_results["audio_blank"] = social.isVisible()
        win.audio_editor.data = np.zeros((64, 2), np.float32)
        win._update_brand_export_actions()
        social_results["audio_ready"] = social.isVisible()
        win._doc_kind = "3d"
        social_scene = omp.Scene3D()
        win.view3d.scene = social_scene
        win._update_brand_export_actions()
        social_results["3d_blank"] = social.isVisible()
        social_scene.objects.append(omp.Obj3D("box", "Box"))
        win._update_brand_export_actions()
        social_results["3d_ready"] = social.isVisible()
    finally:
        if social_project is not None:
            social_project.close()
        win.audio_editor.data = saved_social_audio
        win.video_workspace.project = saved_social_project
        win.view3d.scene = saved_social_scene
        win._doc_kind = saved_social_kind
        win._dirty = False
        while len(win.docs) > docs_before_social:
            win.close_tab(len(win.docs) - 1)
        win._ask_unsaved = old_ask_social
        win._update_brand_export_actions()
    check("Brand kit: Export Social Pack shows only for a picture with content",
          all(social_results.get(key) is False for key in (
              "image_blank", "video_blank", "video_ready", "audio_blank",
              "audio_ready", "3d_blank", "3d_ready"))
          and social_results.get("image_ready") is True
          and social_results.get("video_refused") is True,
          social_results)

    brand_dir = tempfile.mkdtemp(prefix="omp_brand_")
    brand_path = os.path.join(brand_dir, "brand.json")
    logo_path = os.path.join(brand_dir, "mark.png")
    Image.fromarray(np.full((40, 60, 4), 255, np.uint8)).save(logo_path)
    real_brand_file = omp.BRAND_FILE
    saved_app_brand = win.brand
    omp.BRAND_FILE = brand_path
    kit = {"studio": "Test Studio", "handle": "@teststudio",
           "primary": [200, 30, 30], "accent": [10, 200, 90],
           "font": "impact.ttf", "logo": logo_path, "enabled": True}
    win.brand = dict(kit)
    omp.save_brand_kit(win.brand)
    win._sync_brand_toggle()
    toggle = win.brand_toggle_action
    brand_items = [a.text() for a in win.m_brand.actions()
                   if not a.isSeparator()]
    preview_calls = []
    real_update_preview = win.video_workspace.update_preview
    saved_preview_project = win.video_workspace.project
    saved_doc_kind_for_brand = getattr(win, "_doc_kind", "image")
    win.video_workspace.project = omp.VideoProject()
    win._doc_kind = "video"
    win.video_workspace.update_preview = lambda: preview_calls.append(
        bool(win.brand.get("enabled", True)))
    toggle.trigger()
    off_saved = omp.load_brand_kit()
    off_brand = win._brand_for_studio()
    off_project = omp.VideoProject()
    off_view = (off_project.brand_logo(), off_project.brand_accent(),
                off_project.brand_font())
    off_engine = omp.PhotoshopEngine()
    omp.build_template_picture(off_engine, 640, 360,
                               {"brand": off_brand, "title": "Test",
                                "style": "Bold Title"})
    off_texts = [str((layer.text_info or {}).get("text", ""))
                 for layer in off_engine.layers if layer.text_info]
    off_layer_names = [layer.name for layer in off_engine.layers]

    def accent_of(engine):
        for layer in engine.layers:
            if layer.name == "Accent shape":
                rgba = np.asarray(layer.rgba)
                mask = rgba[:, :, 3] > 0.9
                if mask.any():
                    sample = rgba[mask][0]
                    return tuple(int(round(float(v) * 255))
                                 for v in sample[:3])
        return None

    off_accent = accent_of(off_engine)
    off_frame = off_project.render_frame(0, (320, 180))
    check("Brand kit: the menu switches it off and keeps its values",
          toggle.isCheckable() and toggle.text() == "Use Brand Kit"
          and "Edit Brand Kit..." in brand_items
          and not toggle.isChecked()
          and win.m_brand.title() == "&Brand Kit: Off"
          and off_saved.get("enabled") is False
          and off_saved.get("handle") == "@teststudio"
          and win.status_label.text() == "The brand kit is off.",
          (toggle.isChecked(), off_saved.get("enabled"), brand_items,
           win.m_brand.title()))
    check("Brand kit: off leaves out the logo, handle and colours",
          off_view == ("", (250, 204, 21), "segoeui.ttf")
          and off_brand.get("handle") == "" and off_brand.get("logo") == ""
          and "@teststudio" not in off_texts
          and "Logo" not in off_layer_names
          and off_accent == (250, 204, 21)
          and int(off_frame.max()) == 0,
          (off_view, off_texts[-2:], off_layer_names[-2:], off_accent,
           int(off_frame.max())))

    toggle.trigger()
    on_saved = omp.load_brand_kit()
    on_brand = win._brand_for_studio()
    on_project = omp.VideoProject()
    on_engine = omp.PhotoshopEngine()
    omp.build_template_picture(on_engine, 640, 360,
                               {"brand": on_brand, "title": "Test",
                                "style": "Bold Title"})
    on_texts = [str((layer.text_info or {}).get("text", ""))
                for layer in on_engine.layers if layer.text_info]
    on_layer_names = [layer.name for layer in on_engine.layers]
    on_accent = accent_of(on_engine)
    on_frame = on_project.render_frame(0, (320, 180))
    check("Brand kit: the menu switches it on again",
          toggle.isChecked() and on_saved.get("enabled") is True
          and win.m_brand.title() == "&Brand Kit: On"
          and on_project.brand_logo() == logo_path
          and on_project.brand_accent() == (10, 200, 90)
          and on_project.brand_font() == "impact.ttf"
          and on_brand.get("handle") == "@teststudio"
          and "@teststudio" in on_texts and "Logo" in on_layer_names
          and on_accent == (10, 200, 90)
          and int(on_frame.max()) >= 200
          and win.status_label.text() == "The brand kit is on.",
          (toggle.isChecked(), on_saved.get("enabled"),
           win.m_brand.title(), on_project.brand_logo(),
           "@teststudio" in on_texts, "Logo" in on_layer_names, on_accent,
           int(on_frame.max())))
    win.video_workspace.update_preview = real_update_preview
    win.video_workspace.project = saved_preview_project
    win._doc_kind = saved_doc_kind_for_brand
    check("Brand kit: turning it off or on draws the open video frame again",
          preview_calls == [False, True], preview_calls)

    class OffBrandDialog(omp.BrandKitDialog):
        def exec(self):
            self.check_enabled.setChecked(False)
            return omp.QDialog.DialogCode.Accepted

    real_brand_dialog = omp.BrandKitDialog
    omp.BrandKitDialog = OffBrandDialog
    try:
        win.open_brand_kit()
    finally:
        omp.BrandKitDialog = real_brand_dialog
    dialog_brand = omp.BrandKitDialog(win.brand)
    check("Brand kit: the Brand Kit window has the switch and saves it",
          dialog_brand.check_enabled.isChecked() is False
          and not toggle.isChecked()
          and win.m_brand.title() == "&Brand Kit: Off"
          and omp.load_brand_kit().get("enabled") is False
          and win.status_label.text() == "Brand kit saved. It is off.",
          (dialog_brand.check_enabled.isChecked(), toggle.isChecked(),
           win.m_brand.title(), omp.load_brand_kit().get("enabled")))
    dialog_brand.close()
    read_only_ready = False
    before_text = ""
    try:
        os.chmod(brand_path, 0o444)
        before_text = open(brand_path, encoding="utf-8").read()
        read_only_ready = True
    except OSError:
        pass
    after_text = before_text
    kept_off = omp.load_brand_kit()
    if read_only_ready:
        try:
            toggle.trigger()
            after_text = open(brand_path, encoding="utf-8").read()
            kept_off = omp.load_brand_kit()
        finally:
            os.chmod(brand_path, 0o666)
    check("Brand kit: a failed save keeps the kit and the switch as they were",
          (not read_only_ready)
          or (toggle.isChecked() is False
              and win.brand.get("enabled") is False
              and kept_off.get("enabled") is False
              and after_text == before_text
              and win.status_label.text() == "The brand kit could not be written."),
          (read_only_ready, toggle.isChecked(), win.brand.get("enabled"),
           kept_off.get("enabled"), after_text == before_text,
           win.status_label.text()))
    omp.BRAND_FILE = real_brand_file
    win.brand = saved_app_brand
    win._sync_brand_toggle()

    # --- brand kit: colour tools, live preview, sheet, logo and kit files ---
    check("Brand kit: the menu holds the brand tools",
          all(name in brand_items for name in (
              "Make a Brand Sheet", "Make a Logo Mark", "Copy Brand Colours",
              "Export Brand Kit...", "Import Brand Kit...", "Reset Brand Kit")),
          brand_items)
    check("Brand kit: a hex colour reads both ways and contrast has a grade",
          omp.rgb_to_hex((37, 99, 235)) == "#2563eb"
          and omp.hex_to_rgb("#2563eb") == [37, 99, 235]
          and omp.hex_to_rgb("#abc") == [170, 187, 204]
          and omp.hex_to_rgb("nope") is None
          and abs(omp.contrast_ratio((255, 255, 255), (0, 0, 0)) - 21.0) < 0.01
          and abs(omp.contrast_ratio((10, 10, 10), (10, 10, 10)) - 1.0) < 0.01
          and omp.contrast_grade(8.0) == "AAA"
          and omp.contrast_grade(5.0) == "AA"
          and omp.contrast_grade(3.5) == "AA Large"
          and omp.contrast_grade(1.5) == "Low"
          and omp.readable_ink((250, 204, 21)) == (18, 18, 20)
          and omp.readable_ink((20, 20, 30)) == (255, 255, 255),
          (omp.rgb_to_hex((37, 99, 235)), omp.hex_to_rgb("#abc")))
    harmony_colours = [omp.brand_harmony((37, 99, 235), mode)
                       for mode in omp.BRAND_HARMONIES]
    check("Brand kit: each harmony rule gives a valid second colour",
          all(isinstance(v, list) and len(v) == 3
              and all(0 <= int(c) <= 255 for c in v)
              for v in harmony_colours)
          and omp.brand_harmony((255, 0, 0), "Complementary") != [255, 0, 0]
          and len(omp.BRAND_PALETTES) >= 8,
          harmony_colours)

    rich = omp.BrandKitDialog(kit)
    check("Brand kit window: it has live preview, hex fields and helpers",
          rich.lbl_preview.pixmap() is not None
          and not rich.lbl_preview.pixmap().isNull()
          and rich.edit_tagline.text() == omp.DEFAULT_BRAND["tagline"]
          and rich.edit_website.text() == omp.DEFAULT_BRAND["website"]
          and rich.hex_edits["primary"].text() == "#c81e1e"
          and rich.combo_palette.count() == len(omp.BRAND_PALETTES) + 1
          and rich.combo_harmony.count() == len(omp.BRAND_HARMONIES)
          and "Primary and accent" in rich.lbl_contrast.text(),
          (rich.lbl_contrast.text(), rich.hex_edits["primary"].text()))
    rich.edit_studio.setText("New Name")
    rich.hex_edits["accent"].setText("#123456")
    rich.hex_edits["accent"].textEdited.emit("#123456")
    hex_applied = rich.values()["accent"] == [18, 52, 86]
    rich.hex_edits["primary"].setText("zz")
    rich.hex_edits["primary"].textEdited.emit("zz")
    bad_rejected = (rich.values()["primary"] == [200, 30, 30]
                    and "ef4444" in rich.hex_edits["primary"].styleSheet())
    rich.edit_studio.setText("Your Studio")
    live_studio = rich.values()["studio"]
    rich.edit_studio.setText("Test Studio")
    rich.combo_palette.setCurrentIndex(1)
    palette_now = rich.values()
    rich.combo_harmony.setCurrentText("Complementary")
    rich.btn_harmony.click()
    harmony_now = rich.values()["accent"]
    check("Brand kit window: the fields change the colours live",
          hex_applied and bad_rejected and live_studio == "Your Studio"
          and palette_now["primary"] == list(omp.BRAND_PALETTES[0][1])
          and palette_now["accent"] == list(omp.BRAND_PALETTES[0][2])
          and palette_now["background"] == list(omp.BRAND_PALETTES[0][3])
          and harmony_now == omp.brand_harmony(palette_now["primary"],
                                               "Complementary"),
          (hex_applied, bad_rejected, palette_now, harmony_now))
    kit_export = os.path.join(brand_dir, "exported-kit.json")
    rich.edit_tagline.setText("Fresh tagline")
    exported_ok = rich._export_to(kit_export)
    fresh = omp.BrandKitDialog(dict(omp.DEFAULT_BRAND))
    fresh._import_from(kit_export)
    check("Brand kit window: Export Kit and Import Kit keep every field",
          exported_ok and os.path.isfile(kit_export)
          and fresh.values()["tagline"] == "Fresh tagline"
          and fresh.values()["handle"] == rich.values()["handle"]
          and fresh.values()["primary"] == rich.values()["primary"]
          and fresh.values()["background"] == rich.values()["background"],
          fresh.values())
    fresh._reset()
    check("Brand kit window: Reset to Defaults puts the starting kit back",
          fresh.values()["studio"] == omp.DEFAULT_BRAND["studio"]
          and fresh.values()["primary"] == list(omp.DEFAULT_BRAND["primary"])
          and fresh.values()["enabled"] is True, fresh.values())
    rich.close()
    fresh.close()

    sheet_brand = {"studio": "Test Studio", "handle": "@teststudio",
                   "tagline": "Fresh tagline", "website": "test.example",
                   "primary": [200, 30, 30], "accent": [10, 200, 90],
                   "background": [15, 17, 24], "font": "impact.ttf",
                   "logo": logo_path, "enabled": True}
    sheet = omp.build_brand_sheet(sheet_brand, 800, 500)
    sheet_array = np.asarray(sheet)
    red_found = bool((np.abs(sheet_array.astype(int)
                             - np.array([200, 30, 30])).sum(axis=2) < 6).any())
    mark = omp.build_brand_logo_mark(sheet_brand, 256)
    mark_array = np.asarray(mark)
    check("Brand kit: the brand sheet and the logo mark use the brand colours",
          sheet.size == (800, 500) and red_found
          and mark.size == (256, 256) and mark_array.shape[2] == 4
          and int(mark_array[0, 0, 3]) == 0
          and int(mark_array[:, :, 3].max()) == 255,
          (sheet.size, red_found, mark.size, int(mark_array[0, 0, 3])))
    tabs_before_sheet = win.tab_bar.count()
    win.make_brand_sheet()
    sheet_ok = (win.tab_bar.count() == tabs_before_sheet + 1
                and win.engine.canvas_size == (1600, 1000)
                and bool(win.engine.layers))
    win.make_brand_logo()
    logo_ok = (win.engine.canvas_size == (1024, 1024)
               and bool(win.engine.layers)
               and float(np.asarray(win.engine.layers[0].rgba)[..., 3].max()) > 0.9)
    win.copy_brand_colours()
    copied = omp.QApplication.clipboard().text()
    check("Brand kit: the menu makes a brand sheet, a logo mark and copies colours",
          sheet_ok and logo_ok and "#" in copied
          and win.status_label.text().startswith("Brand colours copied"),
          (sheet_ok, logo_ok, copied, win.status_label.text()))

    # --- brand kit: fifteen tools: watermark, gradient, fonts, voice, check --
    brand_tool_names = [a.text() for a in all_actions(win.m_brand)]
    check("Brand kit: the menu holds the new brand tools",
          all(name in brand_tool_names for name in (
              "Make a Brand Card", "Make a Brand Pattern", "Make a Brand Gradient",
              "Copy Brand Voice", "Apply Brand Watermark", "Batch Watermark...",
              "Palette from Picture...", "Colour-Blind Preview...",
              "Brand Check...", "Make Video Intro and Outro",
              "Export App Icons...", "Starter Kits"))
          and all(name in brand_tool_names
                  for name, _preset in omp.BRAND_PRESETS),
          brand_tool_names)

    wm_brand = dict(sheet_brand)
    wm_brand.update({"watermark_preset": "Bottom right, small",
                     "voice_title": "Brand voice title",
                     "voice_subtitle": "Brand voice subtitle",
                     "voice_cta": "Try it today",
                     "voice_hashtag": "#brandvoice"})
    wm_base = Image.new("RGB", (400, 240), (30, 40, 50))
    wm_overlays = [omp.watermark_overlay_rgba(400, 240, wm_brand, label,
                                              "@teststudio", logo_path="")
                   for label, *_rest in omp.WATERMARK_PRESETS]
    wm_marked = omp.draw_brand_watermark(wm_base, wm_brand, "Tiled, faint",
                                         "@teststudio", logo_path="")
    wm_diff = bool((np.asarray(wm_marked.convert("RGB"))
                    != np.asarray(wm_base)).any())
    check("Brand kit: watermark presets place the words and logo",
          len(omp.WATERMARK_PRESETS) >= 5
          and all(float(overlay[:, :, 3].max()) > 0.05
                  for overlay in wm_overlays)
          and wm_diff
          and omp.watermark_preset("Centre, large")["key"] == "center"
          and omp.watermark_preset("missing")["name"]
          == omp.WATERMARK_PRESETS[0][0],
          [float(overlay[:, :, 3].max()) for overlay in wm_overlays])
    wm_project = omp.VideoProject(320, 180, 10.0)
    wm_project.watermark_text = "@teststudio"
    wm_project.watermark_preset = "Top left, small"
    wm_frame = wm_project.render_frame(0, (320, 180))
    check("Brand kit: the video watermark follows the preset and saves it",
          wm_project.watermark_preset == "Top left, small"
          and wm_project.to_dict().get("watermark_preset") == "Top left, small"
          and int(wm_frame.max()) > 0,
          (wm_project.to_dict().get("watermark_preset"), int(wm_frame.max())))
    cached_project = omp.VideoProject(320, 180, 10.0)
    cached_project.watermark_logo = logo_path
    cached_project.watermark_preset = "Bottom right, small"
    real_load_any = omp.load_any_image
    logo_load_calls = []

    def counting_load_any(path_arg, *args, **kwargs):
        logo_load_calls.append(str(path_arg))
        return real_load_any(path_arg, *args, **kwargs)

    omp.load_any_image = counting_load_any
    try:
        cached_project.render_frame(0, (320, 180))
        cached_key, cached_mark = cached_project._logo_cache
        cached_project.render_frame(1, (320, 180))
    finally:
        omp.load_any_image = real_load_any
    brand_after = omp.load_brand_kit()
    cached_overlay = omp.watermark_overlay_rgba(
        320, 180, brand_after, "Bottom right, small", text="",
        logo_image=cached_mark)
    uncached_overlay = omp.watermark_overlay_rgba(
        320, 180, brand_after, "Bottom right, small", text="",
        logo_path=logo_path)
    wide_logo_path = os.path.join(brand_dir, "wide-logo.png")
    Image.fromarray(np.full((20, 120, 4), 255, np.uint8)).save(wide_logo_path)
    wide_project = omp.VideoProject(320, 180, 10.0)
    wide_mark = wide_project._cached_watermark_logo(wide_logo_path, 31)
    wide_cached = omp.watermark_overlay_rgba(
        320, 180, brand_after, "Centre, large", text="",
        logo_image=wide_mark)
    wide_uncached = omp.watermark_overlay_rgba(
        320, 180, brand_after, "Centre, large", text="",
        logo_path=wide_logo_path)
    check("Video watermark: the resized logo is cached between frames",
          len(logo_load_calls) == 1 and cached_mark is not None
          and cached_key[0] == logo_path and cached_key[1] == 64
          and cached_mark.height == 40
          and bool(np.array_equal(cached_overlay, uncached_overlay))
          and wide_mark is not None and wide_mark.width == 64
          and bool(np.array_equal(wide_cached, wide_uncached)),
          (len(logo_load_calls), cached_key,
           getattr(cached_mark, "size", None),
           bool(np.array_equal(cached_overlay, uncached_overlay)),
           bool(np.array_equal(wide_cached, wide_uncached))))

    old_brand_file_tools = omp.BRAND_FILE
    tool_brand_file = os.path.join(brand_dir, "brand-tools.json")
    omp.BRAND_FILE = tool_brand_file
    try:
        win.brand = dict(wm_brand)
        win._sync_brand_toggle()
        win._new_picture_tab(
            np.full((180, 320, 4), 0.2, np.float32), "Watermark test")
        layer_count_before = len(win.engine.layers)
        wm_layer_ok = win.apply_brand_watermark()
        wm_layer = win.engine.layers[-1] if win.engine.layers else None
        check("Brand kit: Apply Brand Watermark adds a layer to the picture",
              wm_layer_ok and len(win.engine.layers) == layer_count_before + 1
              and wm_layer is not None and wm_layer.name == "Brand Watermark"
              and float(np.asarray(wm_layer.rgba)[:, :, 3].max()) > 0.05
              and win.status_label.text().startswith("Brand watermark added"),
              (wm_layer_ok, len(win.engine.layers),
               getattr(wm_layer, "name", ""), win.status_label.text()))

        grad = omp.build_brand_gradient(wm_brand, 320, 200, "Diagonal")
        grad_arr = np.asarray(grad).astype(int)
        check("Brand kit: Brand Gradient blends the primary and accent",
              grad.size == (320, 200)
              and grad_arr[0, 0, 0] > grad_arr[-1, -1, 0]
              and grad_arr[-1, -1, 1] > grad_arr[0, 0, 1]
              and all(omp.build_brand_gradient(wm_brand, 96, 64, style).size
                      == (96, 64)
                      for style in ("Linear", "Radial", "Bands")),
              (grad.size, grad_arr[0, 0], grad_arr[-1, -1]))
        tabs_before_grad = win.tab_bar.count()
        win.make_brand_gradient()
        win.make_brand_card()
        card_ok = (win.engine.canvas_size == (1200, 630)
                   and bool(win.engine.layers))
        win.make_brand_pattern()
        pattern_ok = (win.engine.canvas_size == (1600, 1000)
                      and bool(win.engine.layers))
        check("Brand kit: the menu makes a gradient, a card and a pattern",
              win.tab_bar.count() == tabs_before_grad + 3
              and card_ok and pattern_ok,
              (win.tab_bar.count(), win.engine.canvas_size))

        pair_brand = omp.brand_with_preset(wm_brand, "Gaming")
        tool_dialog = omp.BrandKitDialog(kit)
        check("Brand kit: the font pairs fill the heading and body fonts",
              len(omp.BRAND_FONT_PAIRS) >= 5
              and omp.brand_fonts(pair_brand) == ("impact.ttf", "arial.ttf")
              and omp.brand_fonts(sheet_brand)[0] == "impact.ttf"
              and tool_dialog.combo_font_pair.count()
              == len(omp.BRAND_FONT_PAIRS) + 1
              and tool_dialog.combo_body_font.count() >= 5,
              omp.brand_fonts(pair_brand))
        tool_dialog.combo_font_pair.setCurrentText("Georgia Editorial")
        pair_now = tool_dialog.values()
        tool_dialog.edit_voice_title.setText("A new voice")
        voice_now = tool_dialog.values()["voice_title"]
        tool_dialog.combo_watermark.setCurrentText("Centre, large")
        wm_now = tool_dialog.values()["watermark_preset"]
        check("Brand kit window: font pair, voice defaults and preset are saved",
              pair_now["font"] == "georgiab.ttf"
              and pair_now["body_font"] == "georgia.ttf"
              and pair_now["font_pair"] == "Georgia Editorial"
              and voice_now == "A new voice"
              and wm_now == "Centre, large",
              (pair_now["font"], pair_now["body_font"], voice_now, wm_now))
        tool_dialog.combo_starter.setCurrentText("Gaming")
        starter_now = tool_dialog.values()
        check("Brand kit window: a starter kit fills colours, fonts and voice",
              starter_now["primary"] == [6, 182, 212]
              and starter_now["accent"] == [244, 63, 94]
              and starter_now["font"] == "impact.ttf"
              and starter_now["body_font"] == "arial.ttf"
              and starter_now["voice_title"] == "New run"
              and starter_now["voice_hashtag"] == "#gaming",
              (starter_now["primary"], starter_now["font"],
               starter_now["voice_title"]))

        pal_arr = np.zeros((60, 90, 3), np.uint8)
        pal_arr[:30, :45] = (220, 40, 40)
        pal_arr[:30, 45:] = (20, 190, 90)
        pal_arr[30:] = (15, 15, 20)
        pal_image = Image.fromarray(pal_arr)
        pal_path = os.path.join(brand_dir, "palette.png")
        pal_image.save(pal_path)
        pal_colours = omp.palette_from_image(pal_image, 3)
        pal_pick = omp.palette_to_brand(pal_colours)
        dialog_palette_ok = tool_dialog._palette_from_picture(pal_path)
        dialog_palette_now = tool_dialog.values()
        check("Brand kit: Palette from Picture takes three colours",
              len(pal_colours) >= 2
              and pal_pick["primary"] != pal_pick["accent"]
              and pal_pick["background"]
              == min(pal_colours, key=omp.colour_luminance)
              and dialog_palette_ok
              and dialog_palette_now["primary"] == pal_pick["primary"]
              and dialog_palette_now["accent"] == pal_pick["accent"],
              (pal_colours, pal_pick, dialog_palette_now["primary"]))
        win.brand = dict(wm_brand)
        win._sync_brand_toggle()
        if win.palette_from_picture(pal_path):
            palette_app_ok = (win.brand["primary"] == pal_pick["primary"]
                              and win.brand["accent"] == pal_pick["accent"])
        else:
            palette_app_ok = False
        check("Brand kit: the menu takes the colours from a picture file",
              palette_app_ok
              and win.status_label.text().startswith(
                  "Brand colours taken from the picture"),
              (win.brand.get("primary"), win.status_label.text()))
        tool_dialog.close()

        normal_px = omp.simulate_colour_blind(
            np.array([[[255, 0, 0]]], np.uint8), "Normal")
        deut_px = omp.simulate_colour_blind(
            np.array([[[255, 0, 0]]], np.uint8), "Deuteranopia")
        achro_px = omp.simulate_colour_blind(
            np.array([[[255, 0, 0]]], np.uint8), "Achromatopsia")
        cb_dialog = omp.ColourBlindDialog(wm_brand)
        cb_preview = cb_dialog.lbl_preview.pixmap()
        cb_dialog.combo_vision.setCurrentText("Tritanopia")
        cb_note = cb_dialog.lbl_note.text()
        check("Brand kit: the colour-blind check changes colours and shows it",
              tuple(normal_px[0, 0]) == (255, 0, 0)
              and tuple(deut_px[0, 0]) != (255, 0, 0)
              and int(achro_px[0, 0, 0]) == int(achro_px[0, 0, 1])
              == int(achro_px[0, 0, 2])
              and cb_dialog.combo_vision.count()
              == len(omp.COLOUR_BLIND_TYPES)
              and cb_preview is not None and not cb_preview.isNull()
              and "Tritanopia" in cb_note,
              (tuple(deut_px[0, 0]), cb_dialog.combo_vision.count(), cb_note))
        cb_dialog.close()

        batch_in = os.path.join(brand_dir, "batch_in")
        batch_out = os.path.join(brand_dir, "batch_out")
        os.makedirs(batch_in, exist_ok=True)
        Image.fromarray(np.full((60, 80, 3), 80, np.uint8)).save(
            os.path.join(batch_in, "one.png"))
        Image.fromarray(np.full((60, 80, 3), 120, np.uint8)).save(
            os.path.join(batch_in, "two.jpg"))
        with open(os.path.join(batch_in, "note.txt"), "w", encoding="utf-8") as fh:
            fh.write("not a picture")
        win.brand = dict(wm_brand)
        win._sync_brand_toggle()
        batch_written = win.batch_watermark(batch_in, batch_out)
        batch_names = sorted(os.path.basename(p) for p in batch_written)
        batch_changed = False
        if os.path.isfile(os.path.join(batch_out, "one_wm.png")):
            marked_one = np.asarray(Image.open(
                os.path.join(batch_out, "one_wm.png")).convert("RGB"))
            batch_changed = bool((marked_one != 80).any())
        check("Brand kit: Batch Watermark marks every picture in a folder",
              len(batch_written) == 2
              and batch_names == ["one_wm.png", "two_wm.jpg"]
              and batch_changed
              and win.status_label.text().startswith("Watermarked 2"),
              (batch_names, batch_changed, win.status_label.text()))

        tmpl = omp.TemplateStudioDialog(wm_brand)
        tmpl_preview = tmpl.lbl_preview.pixmap()
        tmpl_default_title = tmpl.edit_title.text()
        tmpl_default_subtitle = tmpl.edit_subtitle.text()
        tmpl.combo_style.setCurrentText("Quote Card")
        tmpl.combo_format.setCurrentIndex(2)
        tmpl.check_gradient.setChecked(True)
        tmpl_second = tmpl.lbl_preview.pixmap()
        grad_spec = {"brand": wm_brand, "title": "Gradient title",
                     "subtitle": "Body words", "style": "Bold Title",
                     "gradient": True, "handle": "@teststudio"}
        tmpl_engine = omp.PhotoshopEngine()
        omp.build_template_picture(tmpl_engine, 640, 360, grad_spec)
        text_fonts = {str((layer.text_info or {}).get("text", "")):
                      (layer.text_info or {}).get("font")
                      for layer in tmpl_engine.layers if layer.text_info}
        check("Brand kit: Template Studio previews the live brand and voice",
              tmpl_preview is not None and not tmpl_preview.isNull()
              and tmpl_second is not None and not tmpl_second.isNull()
              and tmpl_default_title == "Brand voice title"
              and tmpl_default_subtitle == "Brand voice subtitle"
              and tmpl.values()["gradient"] is True
              and any("Gradient" in key for key in text_fonts.keys())
              and text_fonts.get("Gradient title") == "impact.ttf"
              and text_fonts.get("Body words") == "arial.ttf",
              (tmpl_default_title, tmpl_default_subtitle,
               tmpl.combo_format.currentText(), text_fonts))
        tmpl.close()

        card = omp.build_brand_card(wm_brand, 600, 315)
        pattern = omp.build_brand_pattern(wm_brand, 320, 200)
        intro = omp.build_brand_title_card(wm_brand, 320, 180, "intro")
        outro = omp.build_brand_title_card(wm_brand, 320, 180, "outro")
        check("Brand kit: the brand card, pattern and title cards are drawn",
              card.size == (600, 315) and pattern.size == (320, 200)
              and intro.size == (320, 180) and outro.size == (320, 180)
              and int(np.asarray(card).max()) > 40
              and int(np.asarray(pattern).max()) > 40
              and bool((np.asarray(intro) != np.asarray(outro)).any()),
              (card.size, pattern.size, intro.size, outro.size))

        check_notes = omp.brand_check(sheet_brand, pal_image)
        empty_notes = omp.brand_check({"enabled": True})
        check_dialog = omp.BrandCheckDialog(sheet_brand, pal_image)
        check("Brand kit: Brand Check reports missing fields and picture colour",
              any("Colours in this picture" in note for note in check_notes)
              and any("Add a handle" in note for note in empty_notes)
              and check_dialog.notes == check_notes
              and "Colours in this picture" in check_dialog.text(),
              (check_notes, empty_notes))
        check_dialog.close()

        icon_dir = os.path.join(brand_dir, "icons")
        icon_paths = win.export_brand_icons(icon_dir)
        icon_names = sorted(os.path.basename(p) for p in icon_paths)
        check("Brand kit: Export App Icons writes the PNG sizes and the ICO",
              os.path.isfile(os.path.join(icon_dir, "brand-icon-16.png"))
              and os.path.isfile(os.path.join(icon_dir, "brand-icon-256.png"))
              and os.path.isfile(os.path.join(icon_dir, "brand-icon.ico"))
              and len(icon_paths) >= 7 and "brand-icon.ico" in icon_names,
              icon_names)

        win.brand = dict(wm_brand)
        win._sync_brand_toggle()
        win.copy_brand_voice()
        copied_voice = omp.QApplication.clipboard().text()
        check("Brand kit: Copy Brand Voice puts the default words on the clipboard",
              "Brand voice title" in copied_voice
              and "Try it today" in copied_voice
              and "#brandvoice" in copied_voice
              and win.status_label.text().startswith("Brand voice copied"),
              copied_voice)

        preset_ok = win.use_brand_preset("Business")
        check("Brand kit: a starter kit from the menu changes the live kit",
              preset_ok and win.brand.get("primary") == [15, 76, 129]
              and win.brand.get("voice_cta") == "Learn more"
              and win.status_label.text().startswith(
                  "Brand kit changed to the Business"),
              (preset_ok, win.brand.get("primary"), win.status_label.text()))

        win.brand = dict(wm_brand)
        win._sync_brand_toggle()
        video_folder = os.path.join(brand_dir, "video")
        os.makedirs(video_folder, exist_ok=True)
        intro_pic = os.path.join(video_folder, "clip.png")
        Image.fromarray(np.full((90, 160, 3), 120, np.uint8)).save(intro_pic)
        intro_project = omp.VideoProject(320, 180, 10.0)
        intro_project.add_image_clip(intro_pic, 1.0, "main", start=0)
        saved_ws_project = win.video_workspace.project
        saved_ws_kind = getattr(win, "_doc_kind", "image")
        saved_ws_refresh = win.video_workspace.refresh
        win.video_workspace.project = intro_project
        win._doc_kind = "video"
        win.video_workspace.refresh = lambda: None
        try:
            intro_paths = win.make_brand_intro_outro(video_folder)
        finally:
            win.video_workspace.refresh = saved_ws_refresh
            win.video_workspace.project = saved_ws_project
            win._doc_kind = saved_ws_kind
        clip_paths = [os.path.basename(c.path) for c in intro_project.clips]
        check("Brand kit: Make Video Intro and Outro adds both cards to the video",
              len(intro_paths) == 2
              and all(os.path.isfile(p) for p in intro_paths)
              and "brand-intro.png" in clip_paths
              and "brand-outro.png" in clip_paths
              and clip_paths[0] == "brand-intro.png"
              and clip_paths[-1] == "brand-outro.png"
              and intro_project.clips[1].start == 20
              and win.status_label.text().startswith(
                  "Brand intro and outro made"),
              (clip_paths, [c.start for c in intro_project.clips],
               win.status_label.text()))
        intro_project.close()
    finally:
        omp.BRAND_FILE = old_brand_file_tools
        win.brand = saved_app_brand
        win._sync_brand_toggle()

    # --- one keyframe timeline for each tab --------------------------------
    win._make_new_document(64, 48)
    win.timeline.set_pose("Background", 0, pos=[0, 0])
    first_tab = win.current_doc
    win.add_tab()
    check("Timeline: a new tab starts with no keys", not win.timeline.tracks,
          win.timeline.tracks)
    win.timeline.set_pose("Background", 3, pos=[10, 0])
    second_tab = win.current_doc
    win.tab_bar.setCurrentIndex(first_tab)
    check("Timeline: each tab keeps its own keys",
          win.current_doc == first_tab
          and win.timeline.key_frames("Background") == [0],
          (win.current_doc, win.timeline.key_frames("Background")))
    win.tab_bar.setCurrentIndex(second_tab)
    check("Timeline: the keys stay in the tab that made them",
          win.timeline.key_frames("Background") == [3],
          win.timeline.key_frames("Background"))
    win._make_new_document(64, 48)
    check("Timeline: a new canvas starts with an empty timeline",
          not win.timeline.tracks, win.timeline.tracks)
    window = omp.TimelineDialog(win)
    window.show()
    app.processEvents()
    win.add_tab()
    check("Timeline window: it follows the tab that is open",
          window.timeline() is win.timeline)
    window.close()

    # --- New Canvas opens its own tab --------------------------------------
    class FakeSizeDialog:
        def __init__(self, *args, **kwargs):
            pass

        def exec(self):
            return omp.QDialog.DialogCode.Accepted

        def size(self):
            return (300, 200)

    real_size_dialog = omp.CanvasSizeDialog
    omp.CanvasSizeDialog = FakeSizeDialog
    try:
        tabs_before = win.tab_bar.count()
        names_before = {win.tab_bar.tabText(i) for i in range(tabs_before)}
        win.new_blank_canvas()
    finally:
        omp.CanvasSizeDialog = real_size_dialog
    check("New Canvas: the picture opens in its own tab",
          win.tab_bar.count() == tabs_before + 1
          and win.engine.canvas_size == (300, 200)
          and win.tab_bar.currentIndex() == tabs_before
          and win.center_stack.currentWidget() is win.canvas,
          (win.tab_bar.count(), win.engine.canvas_size))
    check("New Canvas: the tab has a name of its own",
          win.tab_bar.tabText(win.current_doc) not in names_before,
          win.tab_bar.tabText(win.current_doc))
    win.add_tab()
    check("New tab: the tab bar shows it with its own name",
          win.tab_bar.count() == tabs_before + 2
          and win.tab_bar.tabText(win.current_doc) == win._doc_name
          and win.tab_bar.isVisible(),
          (win.tab_bar.count(), win.tab_bar.tabText(win.current_doc)))
    check("New tab: its name is not used by another tab",
          [win.tab_bar.tabText(i) for i in range(win.tab_bar.count())].count(
              win.tab_bar.tabText(win.current_doc)) == 1,
          [win.tab_bar.tabText(i) for i in range(win.tab_bar.count())])

    # --- one window for screen and webcam recording -----------------------
    record_window = omp.CaptureDialog(None)
    check("Record: one window offers a Screen page and a Webcam page",
          record_window.tabs.count() == 2
          and record_window.tabs.tabText(0) == "Screen"
          and record_window.tabs.tabText(1) == "Webcam",
          [record_window.tabs.tabText(i) for i in range(record_window.tabs.count())])
    check("Record: the screen picker lists All screens and each screen",
          record_window.combo_screen.count() == len(omp.record_monitors()) + 1,
          record_window.combo_screen.count())
    check("Record: the webcam page has a camera, sizes and a mirror",
          record_window.combo_camera.count() >= 1
          and record_window.combo_camera_size.count() == len(omp.RECORD_SIZES)
          and record_window.check_mirror is not None,
          (record_window.combo_camera.count(), record_window.combo_camera_size.count()))
    monitor = record_window.combo_screen.itemData(1) or {
        "x": 0, "y": 0, "w": 1920, "h": 1080, "scale_x": 1.0, "scale_y": 1.0,
        "screen": None}
    base = {"path": "C:/tmp/record-check.mp4", "mode": "screen",
            "screen": monitor, "area": "custom", "region": (10, 20, 640, 360),
            "screen_height": 0, "cursor": True, "fps": 30, "quality": "Balanced",
            "fixed": True, "seconds": 2, "mic": "", "system": ""}
    command = " ".join(omp.build_record_command(omp.find_ffmpeg() or "ffmpeg", base))
    check("Record: a custom area records the screen offset and the pointer",
          "-offset_x 10" in command and "-offset_y 20" in command
          and "-video_size 640x360" in command and "-draw_mouse 1" in command,
          command)
    wide = dict(base, screen=None, area="full", region=None, screen_height=720)
    wide_command = " ".join(omp.build_record_command(omp.find_ffmpeg() or "ffmpeg", wide))
    check("Record: all screens scale to the chosen output height",
          "scale=-2:720" in wide_command and "-offset_x" not in wide_command,
          wide_command)
    webcam = dict(base, mode="webcam", camera="Test Camera", size=(1280, 720),
                  mirror=True)
    webcam_command = " ".join(omp.build_record_command(
        omp.find_ffmpeg() or "ffmpeg", webcam))
    check("Record: the webcam uses its size, mirror and frame rate",
          "video=Test Camera" in webcam_command and "hflip" in webcam_command
          and "1280x720" in webcam_command and "-framerate 30" in webcam_command,
          webcam_command)
    check("Record: the window says what it found and can scan again",
          record_window.btn_scan.isEnabled()
          and "Found" in record_window.lbl_scan.text(),
          record_window.lbl_scan.text())
    screens_before = record_window.combo_screen.count()
    record_window._rescan()
    check("Record: Scan Again keeps the screen choices",
          record_window.combo_screen.count() == screens_before
          and "Found" in record_window.lbl_scan.text(),
          record_window.lbl_scan.text())
    labels = [lbl.text() for lbl in record_window.findChildren(omp.QLabel)]
    check("Record: the picture size is called Output definition",
          "Output definition:" in labels and "Output height:" not in labels,
          labels)
    check("Record: the output definition has many sizes",
          record_window.combo_screen_size.count() == len(omp.RECORD_DEFINITIONS)
          and record_window.combo_screen_size.findData(2160) >= 0
          and record_window.combo_screen_size.findData(0) >= 0,
          record_window.combo_screen_size.count())
    check("Record: the webcam output definition is there too",
          record_window.combo_camera_definition.count() == len(omp.RECORD_DEFINITIONS),
          record_window.combo_camera_definition.count())
    fps_values = [record_window.combo_fps.itemData(i)
                  for i in range(record_window.combo_fps.count())]
    check("Record: frame rates go from 10 to 144",
          record_window.combo_fps.count() == len(omp.RECORD_FPS)
          and 144 in fps_values and 23.976 in fps_values and 60 in fps_values,
          fps_values)
    smooth = dict(base, fps=59.94)
    smooth_command = " ".join(omp.build_record_command(
        omp.find_ffmpeg() or "ffmpeg", smooth))
    check("Record: a frame rate with a fraction goes into the command",
          "-framerate 59.94" in smooth_command and "-r 59.94" in smooth_command,
          smooth_command)
    check("Record: the window offers five video file types",
          record_window.combo_record_format.count() == len(omp.RECORD_FORMATS)
          and len(omp.RECORD_FORMATS) >= 5,
          record_window.combo_record_format.count())
    webm = dict(base, path="C:/tmp/take.webm")
    webm_command = " ".join(omp.build_record_command(
        omp.find_ffmpeg() or "ffmpeg", dict(webm, mic="Test Mic")))
    check("Record: a WebM file gets a WebM picture and sound codec",
          "libvpx-vp9" in webm_command and "libopus" in webm_command
          and "-c:v libx264" not in webm_command
          and "-movflags" not in webm_command,
          webm_command)
    mov = dict(base, path="C:/tmp/take.mov")
    mov_command = " ".join(omp.build_record_command(
        omp.find_ffmpeg() or "ffmpeg", mov))
    check("Record: a MOV file keeps an H.264 picture and fast start",
          any(name in mov_command for name in ("libx264", "h264_amf", "h264_nvenc",
                                              "h264_qsv", "h264_videotoolbox"))
          and "+faststart" in mov_command, mov_command)
    soundy = dict(base, mic="Test Mic", audio_rate=44100, audio_bitrate=256)
    sound_command = " ".join(omp.build_record_command(
        omp.find_ffmpeg() or "ffmpeg", soundy))
    check("Record: the sound rate and quality reach the file",
          "-ar 44100" in sound_command and "-b:a 256k" in sound_command,
          sound_command)
    record_window.combo_record_format.setCurrentIndex(3)
    check("Record: a new file type changes the file name",
          record_window.edit_path.text().lower().endswith(".webm"),
          record_window.edit_path.text())
    record_window.combo_screen.setCurrentIndex(0)
    record_window.combo_screen_size.setCurrentIndex(
        record_window.combo_screen_size.findData(1080))
    summary = record_window.lbl_summary.text()
    check("Record: the window says the picture size and a file estimate",
          "x 1080" in summary and "MB" in summary and "fps" in summary, summary)
    check("Record: the window hands the output definition to the recorder",
          record_window.values().get("definition") == 1080,
          record_window.values().get("definition"))
    record_window.combo_mic.setCurrentIndex(0)
    check("Record: the sound extras are off when no microphone is picked",
          not record_window.combo_audio_bitrate.isEnabled()
          and not record_window.combo_audio_rate.isEnabled(),
          record_window.combo_mic.currentText())
    record_window.close()
    video_buttons = [btn.text() for btn in win.video_workspace.findChildren(QPushButton)]
    check("Video: the media button says Add Video, not Open Video",
          "Add Video..." in video_buttons and "Open Video..." not in video_buttons,
          video_buttons)
    check("Video: the preview plays sound instead of staying silent",
          "silent" not in win.video_workspace.lbl_sound.text().lower(),
          win.video_workspace.lbl_sound.text())

    # --- subtitle looks ---------------------------------------------------
    flat = np.full((200, 320, 3), 40, np.uint8)
    transparent = omp.draw_text_block(flat, "Hello there", "caption", None, None,
                                      1.0, {"background": "none",
                                            "text_color": "#ffffff",
                                            "place": "bottom"})
    change = int(np.abs(transparent.astype(int) - flat.astype(int)).max())
    check("Text: a transparent background keeps the picture behind the words",
          abs(int(transparent[2, 2].mean()) - 40) <= 2 and change > 40,
          (transparent[2, 2].tolist(), change))
    solid = omp.draw_text_block(flat, "Hello there", "caption", None, None, 1.0,
                                {"background": "solid", "box_color": "#112233",
                                 "box_opacity": 100, "place": "bottom"})
    box_pixels = int((np.abs(solid.astype(int) - np.array([0x11, 0x22, 0x33])).max(axis=2)
                      <= 3).sum())
    check("Text: a solid background paints the box colour", box_pixels > 400,
          box_pixels)
    clear = np.full((200, 320, 3), 250, np.uint8)
    dark = omp.draw_text_block(clear, "AB", "caption", None, None, 1.0,
                               {"background": "solid", "box_color": "#ffffff",
                                "box_opacity": 100, "text_color": "#000000",
                                "place": "bottom"})
    ink = int((dark.reshape(-1, 3).max(axis=1) < 30).sum())
    check("Text: the text colour is used", ink > 20, ink)
    stripes = ((np.arange(320)[None, :, None] // 6 % 2) * 190 + 25).astype(np.uint8)
    stripes = np.repeat(stripes, 200, axis=0) * np.ones((200, 1, 3), np.uint8)
    blurred = omp.draw_text_block(stripes, ".", "caption", None, None, 1.0,
                                  {"background": "blur", "box_opacity": 0,
                                   "text_color": "#ffffff", "place": "bottom"})
    diff = np.abs(blurred.astype(int) - stripes.astype(int)).max(axis=2)
    rows, cols = np.where(diff > 2)
    soft_note = "the bar made no change"
    soft_ok = False
    if len(rows):
        before = float(stripes[rows.min():rows.max() + 1,
                               cols.min():cols.max() + 1, 0].std())
        after = float(blurred[rows.min():rows.max() + 1,
                              cols.min():cols.max() + 1, 0].std())
        soft_ok = after < before * 0.9
        soft_note = (round(after, 1), round(before, 1))
    check("Text: a blurred bar softens the picture under the words",
          soft_ok and int(blurred[2, 2, 0]) == int(stripes[2, 2, 0]),
          soft_note)
    top_text = omp.draw_text_block(flat, "Top", "caption", None, None, 1.0,
                                   {"background": "none", "place": "top"})
    check("Text: the place choice moves the words to the top",
          int(np.abs(top_text[:80].astype(int) - 40).max()) > 40
          and int(np.abs(top_text[180:].astype(int) - 40).max()) <= 2,
          int(np.abs(top_text[180:].astype(int) - 40).max()))
    check("Text: each style starts with its own look",
          omp.caption_defaults("title")["background"] == "none"
          and omp.caption_defaults("caption")["background"] == "box"
          and omp.caption_look_of({"text": "x", "style": "caption"})["place"] == "bottom",
          omp.caption_defaults("title"))
    text_project = omp.VideoProject()
    made_caption = text_project.add_caption(
        "Plain words", 0.0, 2.0, "caption", 100,
        {"background": "none", "text_color": "#facc15", "place": "top",
         "align": "left", "outline": 4, "bogus": 1})
    check("Text: a caption keeps its look and drops a wrong key",
          made_caption.get("background") == "none"
          and made_caption.get("text_color") == "#facc15"
          and made_caption.get("align") == "left" and "bogus" not in made_caption,
          made_caption)
    check("Text: a caption fills in the rest of its look",
          omp.caption_look_of(made_caption)["box_opacity"] == 55
          and omp.caption_look_of(made_caption)["bold"] is True,
          omp.caption_look_of(made_caption))
    check("Text: the look is kept in the project file",
          text_project.to_dict()["captions"][0].get("background") == "none",
          text_project.to_dict()["captions"][0])
    text_window = omp.CaptionDialog()
    check("Text: the window offers a background, colours, place and line",
          text_window.combo_background.count() == len(omp.CAPTION_BACKGROUNDS)
          and text_window.combo_place.count() == 3
          and text_window.combo_align.count() == 3
          and text_window.spin_outline.maximum() == 14
          and text_window.btn_text_color.text().startswith("#"),
          (text_window.combo_background.count(), text_window.btn_text_color.text()))
    preview = text_window.lbl_preview.pixmap()
    check("Text: the window draws a preview picture",
          preview is not None and not preview.isNull(),
          preview.size() if preview is not None else None)
    text_window.combo_background.setCurrentIndex(
        text_window.combo_background.findData("none"))
    text_window.spin_outline.setValue(6)
    text_window.combo_place.setCurrentIndex(text_window.combo_place.findData("top"))
    text_window.combo_align.setCurrentIndex(text_window.combo_align.findData("right"))
    text_window.check_shadow.setChecked(True)
    text_window.edit_text.setPlainText("Two\nlines")
    text_values = text_window.values()
    check("Text: the window hands the whole look to the caption",
          text_values["background"] == "none" and text_values["outline"] == 6
          and text_values["place"] == "top" and text_values["align"] == "right"
          and text_values["shadow"] is True and text_values["text"] == "Two\nlines",
          text_values)
    text_window.close()

    # --- linked video sound -----------------------------------------------
    check("Video: a linked sound gets its own WAV file",
          omp.linked_sound_path("C:/tmp/take.mp4").lower().endswith(".wav")
          and omp.linked_sound_path("C:/tmp/take.mp4")
          == omp.linked_sound_path("c:\\tmp\\take.mp4"),
          omp.linked_sound_path("C:/tmp/take.mp4"))
    check("Video: the same file is found however it is written",
          omp.same_media_path("C:/tmp/take.mp4", "c:\\tmp\\take.mp4")
          and not omp.same_media_path("C:/tmp/take.mp4", "C:/tmp/other.mp4"))
    link_video = "C:/tmp/no-such-video.mp4"
    link_project = omp.VideoProject(width=640, height=360, fps=30.0)
    link_clip = omp.VideoClip(path=link_video, kind="video")
    link_clip.fps = 30.0
    link_clip.timeline_fps = 30.0
    link_clip.out_frame = 60
    link_project.clips.append(link_clip)
    link_doc = win._blank_doc(640, 360)
    link_doc.kind = "video"
    link_doc.video_project = link_project
    link_doc.doc_name = "Link test"
    win.docs.append(link_doc)
    link_data = np.full((2000, 1), 0.3, np.float32)
    linked_file = win._push_linked_sound(link_video, link_data, 22050,
                                         "Link test (sound)")
    linked_item = link_project.audio_clips[0] if link_project.audio_clips else {}
    check("Video: the sound of a video shows on an audio row",
          bool(linked_file) and os.path.isfile(linked_file)
          and len(link_project.audio_clips) == 1
          and linked_item.get("linked_video") == link_video
          and link_project.audio_rows >= 2,
          (linked_file, linked_item))
    check("Video: the linked row is as long as the sound",
          abs(float(linked_item.get("end", 0)) - 2000 / 22050.0) < 0.01
          and "(linked)" in str(linked_item.get("label", "")),
          (linked_item.get("start"), linked_item.get("end")))
    win._push_linked_sound(link_video, link_data[:1000], 22050, "Link test (sound)")
    check("Video: a shorter sound shortens its row",
          len(link_project.audio_clips) == 1
          and abs(float(link_project.audio_clips[0].get("end", 0)) - 1000 / 22050.0) < 0.01,
          link_project.audio_clips[0].get("end"))
    old_project = win.video_workspace.project
    win.video_workspace.project = link_project
    row_item = win.video_workspace._linked_item(1)
    check("Video: the video window finds the linked row",
          row_item is not None and row_item is link_project.audio_clips[0], row_item)
    timeline_view = omp.VideoTimelineView()
    timeline_view.resize(900, 420)
    timeline_view.set_project(link_project)
    drawn = timeline_view.grab()
    check("Video: the timeline draws the linked audio row",
          not drawn.isNull(), drawn.size())
    win.audio_editor.load_data(link_data, 22050, None, "Link test (sound)",
                               linked_video=link_video)
    check("Audio: a linked tab writes the sound to the video row",
          abs(float(link_project.audio_clips[0].get("end", 0))
              - 2000 / 22050.0) < 0.01,
          link_project.audio_clips[0].get("end"))
    win.audio_editor.apply_gain_db(-6.0)
    check("Audio: a gain in the sound tab reaches the video row",
          abs(float(win.audio_editor.data[0, 0]) - 0.3 * 0.5012) < 0.02
          and os.path.isfile(str(link_project.audio_clips[0].get("path"))),
          float(win.audio_editor.data[0, 0]))
    saved_kind = getattr(win, "_doc_kind", "image")
    saved_workspace = win.video_workspace.project
    saved_doc_project = getattr(win.docs[win.current_doc], "video_project", None)
    win._doc_kind = "video"
    win.video_workspace.project = link_project
    win.docs[win.current_doc].video_project = None
    if link_doc in win.docs:
        win.docs.remove(link_doc)
    open_row = win._push_linked_sound(link_video, link_data, 22050, "Link test")
    check("Video: an open video tab gets the audio row too",
          bool(open_row) and len(link_project.audio_clips) == 1,
          (open_row, len(link_project.audio_clips)))
    win._doc_kind = saved_kind
    win.video_workspace.project = saved_workspace
    win.docs[win.current_doc].video_project = saved_doc_project
    win.docs.append(link_doc)
    win.audio_editor.clear_all()
    win.video_workspace.project = old_project
    if link_doc in win.docs:
        win.docs.remove(link_doc)
    if linked_file and os.path.isfile(linked_file):
        try:
            os.remove(linked_file)
        except OSError:
            pass

    # --- adding a video takes its sound to an audio row and a linked tab ---
    add_work = tempfile.mkdtemp(prefix="omp_addvideo_")
    add_pic = os.path.join(add_work, "shot.png")
    Image.fromarray(np.full((90, 160, 3), 120, np.uint8)).save(add_pic)
    add_wav = os.path.join(add_work, "tone.wav")
    add_tone = (0.4 * np.sin(np.linspace(0.0, 6.0, 48000,
                                        dtype=np.float32)))[:, None]
    omp.write_wav(add_wav, np.repeat(add_tone, 2, axis=1), 48000)
    add_stem = "omp add video %d" % os.getpid()
    add_video = os.path.join(add_work, add_stem + ".mp4")
    add_ffmpeg = omp.find_ffmpeg()
    add_made = False
    if add_ffmpeg:
        for codec in ("libx264", "mpeg4"):
            add_run = subprocess.run(
                [add_ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                 "-loop", "1", "-framerate", "10", "-i", add_pic,
                 "-i", add_wav, "-shortest", "-c:v", codec, "-pix_fmt",
                 "yuv420p", "-c:a", "aac", "-t", "1.0", add_video],
                capture_output=True, text=True)
            if add_run.returncode == 0 and os.path.isfile(add_video):
                add_made = True
                break
    add_project = omp.VideoProject(width=320, height=180, fps=10.0)
    add_saved_project = win.video_workspace.project
    add_saved_kind = getattr(win, "_doc_kind", "image")
    add_saved_remember = win._remember_media
    add_saved_dirty = bool(getattr(win, "_dirty", False))
    add_saved_doc_name = getattr(win, "_doc_name", "")
    add_old_count = len(win.docs)
    add_old_index = win.current_doc
    add_old_doc = win.docs[add_old_index]
    add_old_doc_kind = getattr(add_old_doc, "kind", "image")
    add_old_doc_project = getattr(add_old_doc, "video_project", None)
    add_old_doc_dirty = bool(getattr(add_old_doc, "dirty", False))
    add_old_tab = win.tab_bar.tabText(add_old_index)
    win._remember_media = lambda path: None
    win._doc_kind = "video"
    win.docs[add_old_index].kind = "video"
    win.video_workspace.project = add_project
    add_added = bool(win.video_workspace.add_media(add_video)) if add_made else False
    add_item = add_project.audio_clips[0] if add_project.audio_clips else {}
    add_file = str(add_item.get("path") or "")
    check("Video: adding a video puts its sound on an audio row",
          (not add_made)
          or (add_added and len(add_project.audio_clips) == 1
              and omp.same_media_path(add_item.get("linked_video"), add_video)
              and os.path.isfile(add_file) and add_project.audio_rows >= 2
              and abs(float(add_item.get("end", 0)) - 1.0) < 0.25),
          (add_made, add_added, add_item))
    add_editor = win.open_video_sound_tab(add_video) if add_made else None
    check("Video: the sound of a new video opens in a linked audio tab",
          (not add_made)
          or (add_editor is not None and win._doc_kind == "audio"
              and win.docs[win.current_doc].kind == "audio"
              and omp.same_media_path(win.audio_editor.linked_video, add_video)
              and len(add_project.audio_clips) == 1),
          (add_editor is not None, getattr(win, "_doc_kind", ""),
           getattr(win.audio_editor, "linked_video", "")))
    add_peak_before = 0.0
    if add_made and add_file and os.path.isfile(add_file):
        add_before, _ = omp._read_wav(add_file)
        add_peak_before = float(np.max(np.abs(add_before)))
    if add_made:
        win.audio_editor.apply_gain_db(-6.0)
    add_peak_after = 0.0
    if add_made and add_file and os.path.isfile(add_file):
        add_after, _ = omp._read_wav(add_file)
        add_peak_after = float(np.max(np.abs(add_after)))
    check("Video: an edit in the linked audio tab changes the linked row",
          (not add_made)
          or (add_peak_before > 0.05 and len(add_project.audio_clips) == 1
              and abs(add_peak_after / add_peak_before - 0.5012) < 0.05),
          (add_peak_before, add_peak_after))
    if add_made:
        win.audio_editor.sel = (0, int(win.audio_editor.rate * 0.2))
        win.audio_editor.trim_to_selection()
    add_trim_end = 0.0
    if add_project.audio_clips:
        add_trim_end = float(add_project.audio_clips[0].get("end", 0))
    check("Video: a shorter linked tab shortens the audio row it feeds",
          (not add_made)
          or (abs(add_trim_end - 0.2) < 0.02
              and len(add_project.audio_clips) == 1),
          add_trim_end)
    # put the window back the way it was before these checks
    if add_made and len(win.docs) > add_old_count:
        win.audio_editor.clear_all()
        for drop_index in range(len(win.docs) - 1, add_old_count - 1, -1):
            win.docs.pop(drop_index)
            win.tab_bar.blockSignals(True)
            win.tab_bar.removeTab(drop_index)
            win.tab_bar.blockSignals(False)
        win.current_doc = add_old_index
        win.tab_bar.blockSignals(True)
        win.tab_bar.setCurrentIndex(add_old_index)
        win.tab_bar.setTabText(add_old_index, add_old_tab)
        win.tab_bar.blockSignals(False)
        win.docs[add_old_index].kind = add_old_doc_kind
        win.docs[add_old_index].video_project = add_old_doc_project
        win.docs[add_old_index].dirty = add_old_doc_dirty
    win._doc_kind = add_saved_kind
    win.video_workspace.project = add_saved_project
    if add_saved_project is not None:
        win.video_workspace.timeline.set_project(add_saved_project)
    win._remember_media = add_saved_remember
    win._dirty = add_saved_dirty
    win._doc_name = add_saved_doc_name
    win._update_title()
    for add_clean in (add_video, add_pic, add_wav, add_file,
                      omp.linked_sound_path(add_video),
                      os.path.join(omp.data_subfolder("video sound"),
                                   omp.safe_file_name(add_stem) + ".wav")):
        if add_clean and os.path.isfile(add_clean):
            try:
                os.remove(add_clean)
            except OSError:
                pass

    # --- the film-kind picker in the Workstation menu ---------------------
    work_menu = next((a.menu() for a in win.menuBar().actions()
                      if a.text() == "&Workstation"), None)
    picker_action = getattr(win, "_mode_action", None)
    picker_line = getattr(win, "_mode_sep", None)
    picker_widget = getattr(win.video_workspace, "mode_widget", None)
    check("Workstation: the film-kind picker sits at the top of the menu",
          work_menu is not None and picker_action is not None
          and picker_widget is not None
          and bool(work_menu.actions())
          and work_menu.actions()[0] is picker_action
          and picker_action.defaultWidget() is picker_widget,
          work_menu.actions()[:2] if work_menu is not None else None)
    picker_keys = [win.video_workspace.combo_mode.itemData(i)
                   for i in range(win.video_workspace.combo_mode.count())]
    check("Workstation: every genre and form is in the picker",
          [key for key in picker_keys if key]
          == [mode["key"] for mode in omp.GENRE_MODES]
          and picker_keys[0] == "normal",
          (len(picker_keys), [key for key in picker_keys if key][:4]))
    saved_kind_for_picker = getattr(win, "_doc_kind", "image")
    win._set_video_menus(False)
    hidden_off = (picker_action.isVisible() is False
                  and picker_line is not None
                  and picker_line.isVisible() is False
                  and picker_widget.isVisible() is False)
    win._set_video_menus(True)
    shown_on = (picker_action.isVisible() is True
                and picker_line.isVisible() is True)
    win._set_video_menus(saved_kind_for_picker == "video")
    win._set_freecad_menus(saved_kind_for_picker == "3d")
    win._apply_kind_menus(saved_kind_for_picker)
    check("Workstation: the picker and its line show only on a video tab",
          hidden_off and shown_on, (hidden_off, shown_on))

    # --- the menu bar keeps only the menus of the active tab -----------------
    def menu_drawn():
        return [a.text() for a in win.menuBar().actions()
                if a.isVisible() and not a.isSeparator()]

    saved_menu_kind = getattr(win, "_doc_kind", "image")
    win._apply_kind_menus("audio")
    audio_menus = menu_drawn()
    win._apply_kind_menus("video")
    video_menus = menu_drawn()
    win._apply_kind_menus("3d")
    three_menus = menu_drawn()
    win._apply_kind_menus("image")
    picture_menus = menu_drawn()
    win._set_video_menus(saved_kind_for_picker == "video")
    win._set_freecad_menus(saved_kind_for_picker == "3d")
    win._apply_kind_menus(saved_kind_for_picker)
    check("Audio tab: the menu bar drops the picture-only menus",
          "&Audio" in audio_menus and "&Workstation" in audio_menus
          and not {"&Image", "&Layer", "&Select", "F&ilter", "&Tools",
                   "&Video"} & set(audio_menus)
          and "&View" in audio_menus and "&Mode" in audio_menus,
          audio_menus)
    check("Video tab: the menu bar keeps its own menus only",
          "&Video" in video_menus and "&Workstation" in video_menus
          and not {"&Image", "&Tools", "&Audio"} & set(video_menus)
          and "&View" in video_menus and "&Mode" in video_menus,
          video_menus)
    check("3D tab: the drawing Tools menu goes, View and Mode stay",
          "&View" in three_menus and "&Mode" in three_menus
          and "&Sketch" in three_menus and "&Workstation" in three_menus
          and "&Tools" not in three_menus and "&Image" not in three_menus,
          three_menus)
    check("Picture tab: the tools and workstation menus come back",
          "&Tools" in picture_menus and "&Workstation" in picture_menus
          and "&View" in picture_menus and "&Audio" not in picture_menus,
          picture_menus)

    # --- the Workstation menu holds controls for every editor ----------------
    ws_drawn = {}
    ws_picker = {}
    for ws_kind in ("image", "audio", "video", "3d"):
        win._apply_kind_menus(ws_kind)
        ws_menu_now = next((a.menu() for a in win.menuBar().actions()
                            if a.text() == "&Workstation"), None)
        ws_drawn[ws_kind] = [
            a.text() for a in (ws_menu_now.actions()
                               if ws_menu_now is not None else [])
            if not a.isSeparator() and a.isVisible() and a.text()]
        picker_action = getattr(win, "_mode_action", None)
        ws_picker[ws_kind] = bool(picker_action is not None
                                  and picker_action.isVisible())
    ws_action = next((a for a in win.menuBar().actions()
                      if a.text() == "&Workstation"), None)
    ws_menu = ws_action.menu() if ws_action is not None else None
    ws_by_text = {a.text(): a for a in (ws_menu.actions()
                                        if ws_menu is not None else [])
                  if a.text()}
    ws_layout = {"Arrange Tools...", "Put the Tool Panel",
                 "Reset Tool Layout"}
    ws_sound = {"Listen Through", "Show Tool Panel", "Show Effects Panel"}
    ws_three = {"Workbench", "CAD Units", "Decimals"}
    ws_common = {"Keyboard Shortcuts..."}
    ws_menus_ok = (
        ws_action is not None and ws_action.isVisible()
        and ws_layout <= set(ws_drawn["image"])
        and not (ws_sound | ws_three) & set(ws_drawn["image"])
        and ws_layout <= set(ws_drawn["video"])
        and not (ws_sound | ws_three) & set(ws_drawn["video"])
        and ws_sound <= set(ws_drawn["audio"])
        and not (ws_layout | ws_three) & set(ws_drawn["audio"])
        and ws_three <= set(ws_drawn["3d"])
        and not (ws_layout | ws_sound) & set(ws_drawn["3d"])
        and all(ws_common <= set(ws_drawn[k]) for k in ws_drawn)
        and ws_picker == {"image": False, "audio": False, "video": True,
                          "3d": False})
    tool_act = ws_by_text.get("Show Tool Panel")
    effects_act = ws_by_text.get("Show Effects Panel")
    ws_panel_ok = False
    if tool_act is not None and effects_act is not None:
        tool_act.setChecked(False)
        effects_act.setChecked(False)
        panels_hidden = (win.audio_editor.tool_panel.isHidden()
                         and win.audio_editor.effect_panel.isHidden())
        tool_act.setChecked(True)
        effects_act.setChecked(True)
        panels_shown = (not win.audio_editor.tool_panel.isHidden()
                        and not win.audio_editor.effect_panel.isHidden())
        ws_panel_ok = panels_hidden and panels_shown
    out_menu = (ws_by_text["Listen Through"].menu()
                if "Listen Through" in ws_by_text else None)
    win._fill_audio_output_menu()
    out_combo = getattr(win.audio_editor, "combo_output", None)
    ws_output_ok = False
    if out_menu is not None and out_combo is not None:
        out_actions = [a for a in out_menu.actions() if not a.isSeparator()]
        out_count = out_combo.count()
        out_current = out_combo.currentIndex()
        ws_output_ok = (
            len(out_actions) == out_count
            and all(out_actions[i].text() == out_combo.itemText(i)
                    for i in range(out_count))
            and all(a.isCheckable() for a in out_actions)
            and (out_count == 0
                 or (0 <= out_current < len(out_actions)
                     and out_actions[out_current].isChecked())))
    wb_menu = (ws_by_text["Workbench"].menu()
               if "Workbench" in ws_by_text else None)
    ws_workbench_ok = False
    if wb_menu is not None:
        saved_wb = win.view3d.workbench_combo.currentText()
        wb_action = next((a for a in wb_menu.actions()
                          if a.text() == "Sketcher"), None)
        if wb_action is not None:
            wb_action.trigger()
            win._sync_workbench_actions()
            wb_checked = next((a for a in wb_menu.actions()
                               if a.isChecked()), None)
            ws_workbench_ok = (
                win.view3d.workbench_combo.currentText() == "Sketcher"
                and win.view3d.current_workbench == "Sketcher"
                and wb_checked is wb_action)
            win.view3d.workbench_combo.setCurrentText(saved_wb)
    units_menu = (ws_by_text["CAD Units"].menu()
                  if "CAD Units" in ws_by_text else None)
    ws_units_ok = False
    if units_menu is not None:
        saved_units = win.view3d.cad_units_combo.currentText()
        cm_action = next((a for a in units_menu.actions()
                          if a.text() == "cm"), None)
        if cm_action is not None:
            cm_action.trigger()
            win._sync_cad_unit_actions()
            unit_checked = next((a for a in units_menu.actions()
                                 if a.isChecked()), None)
            ws_units_ok = (
                win.view3d.cad_unit == "cm"
                and win.view3d.cad_units_combo.currentText() == "cm"
                and unit_checked is cm_action)
            win.view3d.cad_units_combo.setCurrentText(saved_units)
    decimals_menu = (ws_by_text["Decimals"].menu()
                     if "Decimals" in ws_by_text else None)
    ws_decimals_ok = False
    if decimals_menu is not None:
        saved_dec = win.view3d.dimension_combo.currentText()
        dec_action = next((a for a in decimals_menu.actions()
                           if a.text() == "4"), None)
        if dec_action is not None:
            dec_action.trigger()
            win._sync_cad_decimal_actions()
            dec_checked = next((a for a in decimals_menu.actions()
                                if a.isChecked()), None)
            ws_decimals_ok = (
                win.view3d.cad_decimals == 4
                and win.view3d.dimension_combo.currentText() == "4"
                and dec_checked is dec_action)
            win.view3d.dimension_combo.setCurrentText(saved_dec)
    check("Workstation menu: every editor has controls that fit its tab",
          ws_menus_ok and ws_panel_ok and ws_output_ok and ws_workbench_ok
          and ws_units_ok and ws_decimals_ok,
          (ws_drawn, ws_picker, ws_panel_ok, ws_output_ok, ws_workbench_ok,
           ws_units_ok, ws_decimals_ok))
    win._set_video_menus(saved_kind_for_picker == "video")
    win._set_freecad_menus(saved_kind_for_picker == "3d")
    win._apply_kind_menus(saved_kind_for_picker)

    # --- File and Edit change with the editor tab ----------------------------
    def file_edit_drawn():
        found = {}
        for name in ("&File", "&Edit"):
            menu = next(a.menu() for a in win.menuBar().actions()
                        if a.text() == name)
            found[name] = [a.text() for a in menu.actions()
                           if a.isVisible() and not a.isSeparator()]
        return found

    win._apply_kind_menus("audio")
    audio_items = file_edit_drawn()
    win._apply_kind_menus("video")
    video_items = file_edit_drawn()
    win._apply_kind_menus("3d")
    three_items = file_edit_drawn()
    win._apply_kind_menus("image")
    picture_items = file_edit_drawn()
    win._set_video_menus(saved_kind_for_picker == "video")
    win._set_freecad_menus(saved_kind_for_picker == "3d")
    win._apply_kind_menus(saved_kind_for_picker)
    check("Audio tab: File and Edit hold the sound commands",
          "Open Sound..." in audio_items["&File"]
          and "Save Sound As..." in audio_items["&File"]
          and "New Canvas" not in audio_items["&File"]
          and "Select All" in audio_items["&Edit"]
          and "Chord Names" in audio_items["&Edit"]
          and "Free Transform..." not in audio_items["&Edit"]
          and "Undo" in audio_items["&Edit"],
          audio_items)
    check("Video tab: File and Edit hold the video commands",
          "New Video Project" in video_items["&File"]
          and "Export Video..." in video_items["&File"]
          and "Open Sound..." not in video_items["&File"]
          and "Split at Playhead" in video_items["&Edit"]
          and "Delete Clip" in video_items["&Edit"]
          and "Undo" not in video_items["&Edit"],
          video_items)
    check("3D tab: File and Edit hold the 3D commands",
          "New 3D Object" in three_items["&File"]
          and "Export STL..." in three_items["&File"]
          and "New Canvas" not in three_items["&File"]
          and "Undo" in three_items["&Edit"]
          and "Cut to New Layer" not in three_items["&Edit"],
          three_items)
    check("Picture tab: File and Edit hold the picture commands",
          "New Canvas" in picture_items["&File"]
          and "Export Layers as PSD..." in picture_items["&File"]
          and "Open Sound..." not in picture_items["&File"]
          and "Cut to New Layer" in picture_items["&Edit"]
          and "Chord Names" not in picture_items["&Edit"],
          picture_items)

    # --- View changes with the editor tab and keeps the encoder options ----
    def view_drawn():
        menu = next(a.menu() for a in win.menuBar().actions()
                    if a.text() == "&View")
        return [a.text() for a in menu.actions()
                if a.isVisible() and not a.isSeparator()]

    win._apply_kind_menus("audio")
    audio_view = view_drawn()
    win._apply_kind_menus("video")
    video_view = view_drawn()
    win._apply_kind_menus("3d")
    three_view = view_drawn()
    win._apply_kind_menus("image")
    picture_view = view_drawn()
    win._set_video_menus(saved_kind_for_picker == "video")
    win._set_freecad_menus(saved_kind_for_picker == "3d")
    win._apply_kind_menus(saved_kind_for_picker)
    check("Audio tab: View zooms the wave and keeps the encoder options",
          "Zoom In" in audio_view and "Zoom Out" in audio_view
          and "Fit on Screen" in audio_view
          and not {"Actual Pixels (100%)", "Show Rulers", "Play / Pause"}
          & set(audio_view)
          and "Encoding and Rendering..." in audio_view,
          audio_view)
    check("Video tab: View holds the preview and the encoder options",
          "Play / Pause" in video_view and "Stop" in video_view
          and "Zoom In" not in video_view
          and "Speed and Memory..." in video_view
          and "Encoding and Rendering..." in video_view,
          video_view)
    check("3D tab: View holds the 3D views and the encoder options",
          "Fit All" in three_view and "Isometric" in three_view
          and "Zoom In" not in three_view
          and "Encoding and Rendering..." in three_view,
          three_view)
    check("Picture tab: View holds the canvas views and the encoder options",
          "Zoom In" in picture_view and "Pixel Grid" in picture_view
          and "Play / Pause" not in picture_view
          and "Encoding and Rendering..." in picture_view,
          picture_view)

    # --- each tab has its own keyboard shortcuts ---------------------------
    def tab_shortcuts(kind):
        """The shortcuts shown on a tab, and any key used twice there."""
        win._apply_kind_menus(kind)
        found = {}
        clashes = []

        def walk(menu):
            for act in menu.actions():
                if act.isSeparator() or not act.isVisible():
                    continue
                sub = act.menu()
                if sub is not None:
                    walk(sub)
                    continue
                key = act.shortcut().toString()
                if not key:
                    continue
                name = str(act.text())
                if key in found:
                    clashes.append((key, found[key], name))
                else:
                    found[key] = name

        for top in win.menuBar().actions():
            if top.isSeparator() or not top.isVisible():
                continue
            if top.menu() is not None:
                walk(top.menu())
        return found, clashes

    tab_keys = {}
    key_clashes = {}
    for kind in ("image", "audio", "video", "3d"):
        tab_keys[kind], key_clashes[kind] = tab_shortcuts(kind)
    wanted_keys = {
        "image": {"New Canvas": "Ctrl+N", "Open Image / RAW...": "Ctrl+O",
                  "Export As...": "Ctrl+Shift+E",
                  "Export Layers as PSD...": "Ctrl+Shift+S",
                  "Import Image as Layer...": "Ctrl+Shift+O",
                  "New Layer": "Ctrl+Shift+N", "Brush": "B",
                  "Deselect": "Ctrl+D", "Fit on Screen": "Ctrl+0",
                  "Full Screen": "F11"},
        "audio": {"Open Sound...": "Ctrl+O",
                  "Record from Microphone...": "Ctrl+R",
                  "Save Sound As...": "Ctrl+Shift+S",
                  "Export Selection...": "Ctrl+Shift+E",
                  "Export Stems...": "Ctrl+Shift+M",
                  "Select All": "Ctrl+A", "Clear Selection": "Ctrl+D",
                  "Trim to Selection": "Ctrl+T", "Silence": "Ctrl+L",
                  "Reverse": "Ctrl+Shift+R",
                  "New Empty Track": "Ctrl+N",
                  "Add Tracks...": "Ctrl+Shift+O",
                  "Music Studio...": "Ctrl+Alt+M",
                  "Publish for Podcast or Audiobook...": "Ctrl+Alt+P",
                  "Play / Pause": "Space", "Stop": "Shift+Space",
                  "Normalize": "Ctrl+Alt+N",
                  "Invert Phase": "Ctrl+Shift+I", "Fit on Screen": "Ctrl+0",
                  "Undo": "Ctrl+Z"},
        "video": {"New Video Project": "Ctrl+N",
                  "Open Video Project...": "Ctrl+O",
                  "Export Video...": "Ctrl+Shift+E",
                  "Save Video As...": "Ctrl+Shift+S",
                  "Split at Playhead": "Ctrl+K", "Delete Clip": "Delete",
                  "Play / Pause": "Space", "Stop": "Shift+Space",
                  "Add Video...": "Ctrl+Alt+V",
                  "Add Image...": "Ctrl+I", "Add Music...": "Ctrl+M",
                  "Add Text or Caption...": "Ctrl+T",
                  "Auto Transcribe (Whisper)...": "Ctrl+Shift+T",
                  "Import Captions (SRT)...": "Ctrl+Shift+O",
                  "Export Captions (SRT)...": "Ctrl+Shift+C",
                  "Add Audio Row": "Ctrl+Shift+N",
                  "Add PIP Row": "Ctrl+Shift+P",
                  "Record...": "Ctrl+R",
                  "Save As (Any Format)...": "Ctrl+Alt+S",
                  "Publish...": "Ctrl+Alt+P"},
        "3d": {"New 3D Object": "Ctrl+N", "Open 3D Object...": "Ctrl+O",
               "Import STL / OBJ...": "Ctrl+Shift+O",
               "Export STL...": "Ctrl+Shift+E",
               "Export OBJ...": "Ctrl+Shift+S", "Fit All": "Ctrl+0",
               "Isometric": "0", "Front": "1", "Top": "2",
               "Right": "3", "Create Sketch": "S", "Line": "L",
               "Delete Constraint": "Delete",
               "Create Body": "B", "Additive Box": "A",
               "Additive Cylinder": "Shift+A", "Pad": "P",
               "Pocket": "Shift+P", "Boolean": "Shift+B",
               "Exact Solid (FreeCAD)": "E", "Open in FreeCAD": "F",
               "Check Geometry": "G", "Texture Painter...": "T",
               "Print Prep (Slicer)...": "Ctrl+P",
               "World Builder...": "W"},
    }
    key_mismatches = []
    for kind, wanted in wanted_keys.items():
        have = {name: key for key, name in tab_keys[kind].items()}
        for name, key in wanted.items():
            shown = omp.QKeySequence(key).toString()
            if have.get(name) != shown:
                key_mismatches.append((kind, name, key, have.get(name)))
    shared_ok = (
        tab_keys["image"].get("Ctrl+N") == "New Canvas"
        and tab_keys["audio"].get("Ctrl+N") == "New Empty Track"
        and tab_keys["video"].get("Ctrl+N") == "New Video Project"
        and tab_keys["3d"].get("Ctrl+N") == "New 3D Object"
        and all(tab_keys[k].get("Ctrl+O") for k in tab_keys)
        and all(tab_keys[k].get("Ctrl+Shift+O") for k in tab_keys)
        and all(tab_keys[k].get("Ctrl+Shift+E") for k in tab_keys)
        and all(tab_keys[k].get("Ctrl+Shift+S") for k in tab_keys)
        and all(tab_keys[k].get("F11") == "Full Screen" for k in tab_keys)
        and tab_keys["image"].get("B") == "Brush"
        and "B" not in tab_keys["audio"] and "B" not in tab_keys["video"]
        and tab_keys["3d"].get("B") == "Create Body"
        and tab_keys["audio"].get("Space") == "Play / Pause"
        and tab_keys["video"].get("Space") == "Play / Pause")
    check("Every tab has its own shortcuts and no key clashes",
          not any(key_clashes.values()) and not key_mismatches and shared_ok,
          (key_clashes, key_mismatches[:8], shared_ok))

    saved_tool = win.canvas.active_tool
    old_silence = win.audio_editor.silence
    old_new_track = win.audio_editor.new_track
    old_stop = win.audio_editor.stop
    old_video_new = win._open_video_editor
    old_video_call = win._video_call
    old_menu_3d = win.menu_3d
    old_new_3d = win._open_object_editor
    hits = []
    win.audio_editor.silence = lambda: hits.append("silence")
    win.audio_editor.new_track = lambda *a, **k: hits.append("new track")
    win.audio_editor.stop = lambda: hits.append("stop")
    win._open_video_editor = lambda *a, **k: hits.append("new video")
    win._video_call = lambda method, *a: hits.append("video:" + str(method))
    win.menu_3d = lambda work, command: hits.append(
        "3d:%s:%s" % (work, "view" if callable(command) else command))
    win._open_object_editor = lambda *a, **k: hits.append("new 3d")
    win.activateWindow()
    app.setActiveWindow(win)
    win.setFocus()
    app.processEvents()

    def press_keys(kind, presses):
        win._apply_kind_menus(kind)
        app.processEvents()
        hits.clear()
        for key, mod in presses:
            QTest.keyClick(win, key, mod)
            app.processEvents()
        return list(hits)

    ctrl = Qt.KeyboardModifier.ControlModifier
    shift = Qt.KeyboardModifier.ShiftModifier
    none = Qt.KeyboardModifier.NoModifier
    audio_hits = press_keys("audio", [
        (Qt.Key.Key_L, ctrl), (Qt.Key.Key_N, ctrl),
        (Qt.Key.Key_B, none), (Qt.Key.Key_Space, shift)])
    video_hits = press_keys("video", [
        (Qt.Key.Key_N, ctrl), (Qt.Key.Key_K, ctrl),
        (Qt.Key.Key_Delete, none), (Qt.Key.Key_Space, none),
        (Qt.Key.Key_Space, shift), (Qt.Key.Key_T, ctrl),
        (Qt.Key.Key_O, ctrl | shift)])
    three_hits = press_keys("3d", [
        (Qt.Key.Key_N, ctrl), (Qt.Key.Key_P, none),
        (Qt.Key.Key_F, none), (Qt.Key.Key_2, none),
        (Qt.Key.Key_Delete, none)])
    win.audio_editor.silence = old_silence
    win.audio_editor.new_track = old_new_track
    win.audio_editor.stop = old_stop
    win._open_video_editor = old_video_new
    win._video_call = old_video_call
    win.menu_3d = old_menu_3d
    win._open_object_editor = old_new_3d
    win._set_video_menus(saved_kind_for_picker == "video")
    win._set_freecad_menus(saved_kind_for_picker == "3d")
    win._apply_kind_menus(saved_kind_for_picker)
    check("Tab shortcuts run the command of the shown tab only",
          audio_hits == ["silence", "new track", "stop"]
          and video_hits == ["new video", "video:split_selected",
                             "video:delete_selected", "video:toggle_play",
                             "video:stop_play", "video:_caption_add",
                             "video:import_captions"]
          and three_hits == ["new 3d", "3d:Part Design:pad_sketch",
                             "3d:Part Design:open_in_freecad",
                             "3d:Part Design:view",
                             "3d:Sketcher:delete_constraint"]
          and win.canvas.active_tool == saved_tool,
          (audio_hits, video_hits, three_hits))

    # --- remap, save and reset the keyboard shortcuts ----------------------
    work_shortcut_menu = next(
        (a.menu() for a in win.menuBar().actions()
         if a.text() == "&Workstation"), None)
    work_shortcut_items = (work_shortcut_menu.actions()
                           if work_shortcut_menu is not None else [])
    work_shortcuts_action = next(
        (a for a in work_shortcut_items
         if a.text() == "Keyboard Shortcuts..."), None)
    help_shortcut_menu = next(
        (a.menu() for a in win.menuBar().actions() if a.text() == "&Help"),
        None)
    help_has_shortcuts = any(
        a.text() == "Keyboard Shortcuts..."
        for a in (help_shortcut_menu.actions()
                  if help_shortcut_menu is not None else []))
    entries = win.shortcut_entries()
    entries_by_id = {entry["id"]: entry for entry in entries}
    shortcut_menu_ok = (
        work_shortcuts_action is not None
        and not help_has_shortcuts
        and bool(work_shortcut_items)
        and work_shortcut_items[-1] is work_shortcuts_action
        and work_shortcuts_action.shortcut().toString() == "Ctrl+Alt+K"
        and entries_by_id.get("Workstation > Keyboard Shortcuts...", {}).get(
            "default") == "Ctrl+Alt+K"
        and entries_by_id.get("Workstation > Keyboard Shortcuts...", {}).get(
            "kinds") == ("image", "audio", "video", "3d")
        and len(entries) > 100
        and not win._shortcut_clash_map(
            {entry["id"]: entry["key"] for entry in entries})
        and entries_by_id.get("Edit > Silence", {}).get("default") == "Ctrl+L"
        and entries_by_id.get("Edit > Silence", {}).get("kinds") == ("audio",)
        and entries_by_id.get("Video > Add Text or Caption...", {}).get(
            "default") == "Ctrl+T"
        and entries_by_id.get("Sketch > Create Sketch", {}).get("default")
        == "S"
        and entries_by_id.get("File > Open Image / RAW...", {}).get("kinds")
        == ("image",))
    saved_shortcuts_path = win.shortcuts_path
    test_shortcuts_path = os.path.join(TMP, "shortcuts.json")
    export_shortcuts_path = os.path.join(TMP, "shortcuts_export.json")
    for shortcut_file in (test_shortcuts_path, export_shortcuts_path):
        if os.path.isfile(shortcut_file):
            os.remove(shortcut_file)
    win.shortcuts_path = test_shortcuts_path
    editor = omp.ShortcutEditorDialog(win)
    tab_labels = [editor.tab_combo.itemText(i)
                  for i in range(editor.tab_combo.count())]
    editor.set_tab_filter("audio")
    app.processEvents()
    audio_ids = editor.listed_ids()
    editor.set_search("Silence")
    app.processEvents()
    silence_rows = [(editor.results.topLevelItem(i).text(0),
                     editor.results.topLevelItem(i).text(3),
                     editor.results.topLevelItem(i).text(4))
                    for i in range(editor.results.topLevelItemCount())]
    editor.set_search("")
    editor.set_tab_filter("all")
    editor.set_only_changed(True)
    app.processEvents()
    changed_before = editor.listed_ids()
    editor.set_only_changed(False)
    app.processEvents()
    swap_ok = (editor.set_key("Edit > Silence", "Ctrl+Alt+Shift+L",
                              policy="replace")
               and editor.set_key("Edit > Reverse", "Ctrl+Alt+Shift+L",
                                  policy="swap")
               and editor._keys["Edit > Reverse"] == "Ctrl+Alt+Shift+L"
               and editor._keys["Edit > Silence"] == "Ctrl+Shift+R")
    cancel_ok = (editor.set_key("Audio > Normalize", "Ctrl+Alt+Shift+L",
                                policy="cancel") is False
                 and editor._keys["Audio > Normalize"] == "Ctrl+Alt+N")
    reset_one_ok = (editor.reset_key("Edit > Silence")
                    and editor._keys["Edit > Silence"] == "Ctrl+L"
                    and editor._keys["Edit > Reverse"] == "Ctrl+Alt+Shift+L")
    reset_tab_ok = (editor.reset_tab("audio") == 1
                    and editor._keys["Edit > Reverse"] == "Ctrl+Shift+R")
    check("Keyboard Shortcuts: the editor lists each tab, searches and swaps clashes",
          shortcut_menu_ok
          and tab_labels == ["All tabs", "Image", "Sound", "Video", "3D"]
          and "Edit > Silence" in audio_ids
          and "File > Open Image / RAW..." not in audio_ids
          and len(audio_ids) < len(entries)
          and silence_rows == [("Silence", "Ctrl+L", "Ctrl+L")]
          and changed_before == []
          and swap_ok and cancel_ok and reset_one_ok and reset_tab_ok,
          (shortcut_menu_ok, tab_labels, len(audio_ids), silence_rows,
           swap_ok, cancel_ok, reset_one_ok, reset_tab_ok))

    editor.set_key("Edit > Silence", "Ctrl+Alt+Shift+L", policy="replace")
    exported_ok = editor.export_keys(export_shortcuts_path)
    with open(export_shortcuts_path, "r", encoding="utf-8") as handle:
        exported_data = json.load(handle)
    applied_ok = editor.apply_changes()
    with open(test_shortcuts_path, "r", encoding="utf-8") as handle:
        saved_data = json.load(handle)
    silence_action = win._shortcut_actions.get("Edit > Silence")
    silence_key_after_apply = (silence_action.shortcut().toString()
                               if silence_action is not None else "")
    search_commands = win.searchable_commands()
    search_dialog2 = omp.ToolSearchDialog(win)
    search_dialog2.search.setText("Ctrl+Alt+Shift+L")
    app.processEvents()
    found_rows = [(search_dialog2.results.topLevelItem(i).text(0),
                   search_dialog2.results.topLevelItem(i).text(2))
                  for i in range(search_dialog2.results.topLevelItemCount())]
    search_button = getattr(search_dialog2, "shortcuts_btn", None)
    search_button_text = (search_button.text()
                          if search_button is not None else "")
    search_dialog2.close()
    guide = omp.HelpGuideDialog(win)
    guide_text = guide.view.toPlainText()
    guide.search.setText("Ctrl+Alt+Shift+L")
    app.processEvents()
    guide_filtered = guide.view.toPlainText()
    guide_button = getattr(guide, "shortcuts_btn", None)
    guide_button_text = (guide_button.text()
                         if guide_button is not None else "")
    guide.close()
    editor2 = omp.ShortcutEditorDialog(win)
    imported_ok = editor2.import_keys(export_shortcuts_path) == (1, 0)
    reset_all_ok = (
        editor2.reset_all() == 1 and editor2.apply_changes()
        and win._shortcut_actions["Edit > Silence"].shortcut().toString()
        == "Ctrl+L")
    with open(test_shortcuts_path, "r", encoding="utf-8") as handle:
        reset_data = json.load(handle)
    with open(test_shortcuts_path, "w", encoding="utf-8") as handle:
        json.dump({"version": 1, "overrides": {
            "Edit > Silence": "Ctrl+Alt+Shift+L",
            "Video > Add Text or Caption...": "Ctrl+Alt+T"}}, handle)
    win._load_shortcuts()
    loaded_ok = (
        win._shortcut_actions["Edit > Silence"].shortcut().toString()
        == "Ctrl+Alt+Shift+L"
        and win._shortcut_actions["Video > Add Text or Caption..."].shortcut()
        .toString() == "Ctrl+T")
    with open(test_shortcuts_path, "w", encoding="utf-8") as handle:
        handle.write("{not json")
    win._load_shortcuts()
    broken_ok = (win._shortcut_actions["Edit > Silence"].shortcut().toString()
                 == "Ctrl+L")
    check("Keyboard Shortcuts: Apply saves, tools and guide follow, Reset All restores",
          exported_ok
          and exported_data.get("overrides", {}).get("Edit > Silence")
          == "Ctrl+Alt+Shift+L"
          and applied_ok
          and saved_data.get("overrides", {}).get("Edit > Silence")
          == "Ctrl+Alt+Shift+L"
          and silence_action is not None
          and silence_key_after_apply == "Ctrl+Alt+Shift+L"
          and any(c["name"] == "Silence" and c["path"] == "Edit"
                  and c["shortcut"] == "Ctrl+Alt+Shift+L"
                  for c in search_commands)
          and ("Silence", "Ctrl+Alt+Shift+L") in found_rows
          and search_button_text == "Keyboard Shortcuts..."
          and "Ctrl+Alt+Shift+L" in guide_filtered
          and "Silence" in guide_filtered
          and "Image tab keys" in guide_text
          and "Change the keys" in guide_text
          and "changed; default Ctrl+L" in guide_text
          and "Keyboard Shortcuts..." in guide_text
          and guide_button_text == "Change Shortcuts..."
          and imported_ok
          and reset_all_ok
          and reset_data.get("overrides") == {}
          and loaded_ok and broken_ok,
          (exported_ok, applied_ok, saved_data, found_rows,
           guide_button_text, imported_ok, reset_all_ok, reset_data,
           loaded_ok, broken_ok))
    with open(test_shortcuts_path, "w", encoding="utf-8") as handle:
        json.dump({"version": 1, "overrides": {
            "Edit > Silence": "Ctrl+Shift+R",
            "Edit > Reverse": "Ctrl+L"}}, handle)
    win._load_shortcuts()
    swap_load_ok = (
        win._shortcut_actions["Edit > Silence"].shortcut().toString()
        == "Ctrl+Shift+R"
        and win._shortcut_actions["Edit > Reverse"].shortcut().toString()
        == "Ctrl+L")
    with open(test_shortcuts_path, "w", encoding="utf-8") as handle:
        json.dump({"version": 1, "overrides": {
            "Edit > Silence": "Ctrl+Shift+R",
            "Edit > Reverse": ""}}, handle)
    win._load_shortcuts()
    replace_load_ok = (
        win._shortcut_actions["Edit > Silence"].shortcut().toString()
        == "Ctrl+Shift+R"
        and win._shortcut_actions["Edit > Reverse"].shortcut().toString()
        == "")
    with open(test_shortcuts_path, "w", encoding="utf-8") as handle:
        json.dump({"version": 1, "overrides": {}}, handle)
    win._load_shortcuts()
    editor3 = omp.ShortcutEditorDialog(win)
    editor3.set_key("Edit > Silence", "Ctrl+Shift+R", policy="swap")
    swap_file = os.path.join(TMP, "shortcuts_swap.json")
    if os.path.isfile(swap_file):
        os.remove(swap_file)
    editor3.export_keys(swap_file)
    editor4 = omp.ShortcutEditorDialog(win)
    imported_swap = editor4.import_keys(swap_file)
    swap_import_ok = (
        imported_swap == (2, 0)
        and editor4._keys["Edit > Silence"] == "Ctrl+Shift+R"
        and editor4._keys["Edit > Reverse"] == "Ctrl+L")
    editor4.set_key("Audio > Normalize", "Ctrl+Alt+Shift+J",
                    policy="replace")
    win.shortcuts_path = TMP
    save_fail_ok = (
        editor4.apply_changes() is False
        and editor4.result() == 0
        and "Could not save" in editor4.status_label.text()
        and win._shortcut_actions["Audio > Normalize"].shortcut().toString()
        == "Ctrl+Alt+N")
    win.shortcuts_path = saved_shortcuts_path
    tab_editor = omp.ShortcutEditorDialog(win)
    tab_editor.set_search("Silence")
    app.processEvents()
    tab_editor._select_command("Edit > Silence")
    tab_editor.key_edit.setFocus()
    QTest.keyClick(tab_editor.key_edit, Qt.Key.Key_Tab)
    app.processEvents()
    tab_capture_ok = (
        tab_editor.key_edit.keySequence().toString() == "Tab"
        and tab_editor.apply_key_btn.isEnabled())
    tab_editor.close()
    check("Keyboard Shortcuts: swaps reload, import round-trips, save errors stay open",
          swap_load_ok and replace_load_ok and swap_import_ok
          and save_fail_ok and tab_capture_ok,
          (swap_load_ok, replace_load_ok, imported_swap, swap_import_ok,
           save_fail_ok, tab_capture_ok,
           tab_editor.key_edit.keySequence().toString()))
    win.apply_shortcut_keys(
        {entry["id"]: entry["default"] for entry in win.shortcut_entries()},
        save=False)
    for shortcut_file in (test_shortcuts_path, export_shortcuts_path,
                          swap_file):
        try:
            os.remove(shortcut_file)
        except OSError:
            pass
    picker_project = omp.VideoProject()
    saved_picker_project = win.video_workspace.project
    win.video_workspace.set_project(picker_project)
    win.video_workspace.combo_mode.setCurrentIndex(
        win.video_workspace.combo_mode.findData("horror"))
    check("Workstation: a genre sets the workbench",
          picker_project.genre == "horror"
          and picker_project.music_volume == 10
          and picker_project.duck_music is False
          and picker_project.audio_rows >= 2
          and picker_project.cut_guide == 4.0,
          (picker_project.genre, picker_project.music_volume,
           picker_project.audio_rows, picker_project.cut_guide))
    win.video_workspace.apply_mode("ad")
    vertical_ok = (picker_project.width, picker_project.height) == (1080, 1920)
    win.video_workspace.combo_mode.setCurrentIndex(
        win.video_workspace.combo_mode.findData("normal"))
    check("Workstation: Normal mode restores the 16:9 frame",
          vertical_ok and picker_project.genre == "normal"
          and (picker_project.width, picker_project.height) == (1920, 1080)
          and picker_project.cut_guide == 0.0
          and picker_project.default_transition == "none"
          and picker_project.to_dict().get("genre") == "normal",
          (vertical_ok, picker_project.width, picker_project.height,
           picker_project.genre))
    empty_plans = [mode["key"] for mode in omp.GENRE_MODES
                   if not omp.mode_profile(mode["key"])["aim"]
                   or not omp.mode_profile(mode["key"])["delivery"]
                   or len(omp.mode_profile(mode["key"])["checks"]) < 3]
    check("Workstation: every mode carries an aim, a delivery line and a check list",
          not empty_plans, empty_plans[:5])
    win.video_workspace.apply_mode("documentary")
    row_labels = [win.video_workspace.timeline._row_label(key)
                  for key in ("audio0", "audio1", "audio2")]
    check("Workstation: a mode names its sound rows and its text style",
          picker_project.row_names == {"1": "PLACE", "2": "STOCK"}
          and picker_project.audio_rows >= 3
          and picker_project.caption_style == "lower"
          and row_labels == ["AUDIO", "PLACE", "STOCK"],
          (picker_project.row_names, picker_project.audio_rows, row_labels))
    picker_project.mode_checks["Keep a source for every claim."] = True
    packed_plan = picker_project.to_dict()
    check("Workstation: the row names and the ticks stay in the project file",
          packed_plan.get("row_names") == {"1": "PLACE", "2": "STOCK"}
          and packed_plan.get("mode_checks", {}).get(
              "Keep a source for every claim.") is True
          and packed_plan.get("caption_style") == "lower",
          (packed_plan.get("row_names"), packed_plan.get("caption_style")))
    win.video_workspace.apply_mode("normal")
    check("Workstation: Normal mode takes the names and the ticks away",
          picker_project.row_names == {} and picker_project.mode_checks == {}
          and picker_project.caption_style == "caption"
          and win.video_workspace.timeline._row_label("audio1") == "AUDIO 2",
          (picker_project.row_names, picker_project.caption_style))
    plan_gaps = [mode["key"] for mode in omp.GENRE_MODES
                 if len(omp.mode_profile(mode["key"])["shots"]) != 4
                 or (mode["key"] != "normal"
                     and (omp.mode_profile(mode["key"])["target"] <= 0
                          or not omp.mode_profile(mode["key"])["cues"]))]
    check("Workstation: every mode has four starter shots, a target and a cue",
          not plan_gaps, plan_gaps[:5])
    win.video_workspace.apply_mode("trailer")
    target_ok = picker_project.target_seconds == 120.0
    win.video_workspace.make_mode_music()
    music_path = str(picker_project.music_path or "")
    music_ok = (bool(music_path) and os.path.isfile(music_path)
                and picker_project.music_volume == 90)
    captions_before = len(picker_project.captions)
    win.video_workspace.add_mode_shots()
    win.video_workspace.add_mode_title()
    shot_captions = [cap for cap in picker_project.captions
                     if str(cap.get("text", "")).startswith("SHOT ")]
    title_captions = [cap for cap in picker_project.captions
                      if str(cap.get("text", ""))
                      == (picker_project.title or "Untitled").upper()]
    check("Workstation: the mode writes its music cue, its shot list and a title",
          target_ok and music_ok and len(shot_captions) == 4
          and bool(title_captions)
          and len(picker_project.captions) == captions_before + 5,
          (target_ok, music_ok, len(shot_captions), len(title_captions)))
    if music_path and os.path.isfile(music_path):
        try:
            os.remove(music_path)
        except OSError:
            pass
    picker_project.music_path = ""
    win.video_workspace.project = saved_picker_project
    if saved_picker_project is not None:
        win.video_workspace.timeline.set_project(saved_picker_project)

    # --- Save As: any size, quality and sound -----------------------------
    wanted_sizes = {"YouTube": (1920, 1080), "YouTube Shorts": (1080, 1920),
                    "TikTok": (1080, 1920), "Instagram Reels": (1080, 1920),
                    "Instagram Post": (1080, 1350), "X (Twitter)": (1280, 720),
                    "Facebook Reels": (1080, 1920), "LinkedIn": (1920, 1080),
                    "Vimeo": (1920, 1080), "Pinterest": (1080, 1920)}
    platform_sizes = {name: (row[0], row[1])
                      for name, row in omp.PLATFORM_PRESETS.items()}
    check("Publish: every platform asks for the right pixel size",
          all(platform_sizes.get(name) == pair
              for name, pair in wanted_sizes.items())
          and all(len(row) == 4 for row in omp.PLATFORM_PRESETS.values())
          and all(w % 2 == 0 and h % 2 == 0 for w, h in platform_sizes.values()),
          platform_sizes)
    save_dialog = omp.VideoSaveAsDialog(omp.VideoProject())
    save_start = save_dialog.values()
    check("Save As: the window starts on MP4, 1080p, H.264 and AAC",
          save_start["ext"] == ".mp4"
          and (save_start["width"], save_start["height"]) == (1920, 1080)
          and save_start["options"]["codec"] == "h264"
          and save_start["options"]["audio_codec"] == "aac"
          and save_start["options"]["audio_rate"] == 48000,
          (save_start["ext"], save_start["width"], save_start["options"]))
    save_dialog.combo_container.setCurrentIndex(3)
    webm_ok = (save_dialog.combo_codec.currentData() == "vp9"
               and save_dialog.values()["path"].endswith(".webm"))
    save_dialog.combo_container.setCurrentIndex(0)
    save_dialog.combo_size.setCurrentIndex(3)
    portrait = (save_dialog.spin_width.value(), save_dialog.spin_height.value())
    save_dialog.combo_scale.setCurrentIndex(3)
    doubled = save_dialog._final_size()
    save_dialog.combo_scale.setCurrentIndex(1)
    save_dialog.spin_width.setValue(1080)
    save_dialog.combo_ratio.setCurrentIndex(4)
    tall = save_dialog._final_size()
    check("Save As: the size, the ratio and the pixel scale follow each other",
          webm_ok and portrait == (1080, 1920) and doubled == (2160, 3840)
          and tall == (1080, 1350), (webm_ok, portrait, doubled, tall))
    # Keep the settings, then open the window again: it starts there.
    save_dialog.combo_container.setCurrentIndex(3)
    save_dialog.combo_quality.setCurrentIndex(1)
    save_dialog.combo_size.setCurrentIndex(0)
    save_dialog.combo_scale.setCurrentIndex(1)
    save_dialog.spin_width.setValue(1280)
    save_dialog.spin_height.setValue(720)
    save_dialog.combo_fps.setCurrentIndex(5)
    save_dialog.check_audio.setChecked(True)
    save_dialog.combo_audio_codec.setCurrentIndex(2)
    save_dialog.combo_audio_rate.setCurrentIndex(1)
    save_dialog.combo_audio_channels.setCurrentIndex(1)
    save_dialog.combo_audio_bitrate.setCurrentIndex(4)
    save_dialog.combo_loudness.setCurrentIndex(1)
    save_dialog.check_variants.setChecked(True)
    save_dialog.check_poster.setChecked(True)
    save_dialog.check_faststart.setChecked(True)
    saved_plan = omp.VideoWorkspace._remembered_export(save_dialog.values())
    keep_project = omp.VideoProject()
    keep_project.export_options = saved_plan
    kept_dialog = omp.VideoSaveAsDialog(keep_project)
    keep_again = kept_dialog.values()
    check("Save As: the window starts with the settings kept in the project",
          keep_again["ext"] == ".webm"
          and keep_again["width"] == 1280 and keep_again["height"] == 720
          and abs(keep_again["fps"] - 30.0) < 0.01
          and keep_again["options"]["codec"] == "vp9"
          and keep_again["options"]["crf"] == 18
          and keep_again["options"]["audio_codec"] == "opus"
          and keep_again["options"]["audio_rate"] == 44100
          and keep_again["options"]["audio_channels"] == 1
          and keep_again["options"]["audio_bitrate"] == 256
          and keep_again["options"]["loudness"] == -14.0
          and keep_again["variants"] is True and keep_again["poster"] is True,
          (keep_again["ext"], keep_again["width"], keep_again["height"],
           keep_again["fps"], keep_again["options"]))
    kept_dialog.close()
    save_dialog.close()
    save_work = tempfile.mkdtemp(prefix="omp_saveas_")
    save_pic = os.path.join(save_work, "shot.png")
    Image.fromarray(np.full((90, 160, 3), 120, np.uint8)).save(save_pic)
    tiny_project = omp.VideoProject(width=320, height=180, fps=10.0)
    tiny_project.add_media(save_pic, seconds=0.5)
    tiny_project.music_path = os.path.join(save_work, "bed.wav")
    omp.write_wav(tiny_project.music_path,
                  np.tile(np.linspace(-0.2, 0.2, 4410, dtype=np.float32)[:, None],
                          (1, 2)), 44100)
    tiny_workspace = omp.VideoWorkspace()
    tiny_workspace.set_project(tiny_project)
    save_out = os.path.join(save_work, "tiny.mp4")
    save_opts = {"codec": "h264", "crf": 30, "speed": "veryfast",
                 "audio_codec": "aac", "audio_rate": 44100,
                 "audio_channels": 2, "audio_bitrate": 128,
                 "loudness": None, "faststart": True}
    has_ffmpeg = omp.find_ffmpeg() is not None
    wrote = has_ffmpeg and tiny_workspace._run_export(
        save_out, 320, 180, 10.0, True, save_opts)
    check("Save As: a real file is written with the chosen codec and sound",
          (not has_ffmpeg)
          or (wrote and os.path.isfile(save_out)
              and os.path.getsize(save_out) > 800),
          os.path.getsize(save_out) if os.path.isfile(save_out) else None)
    tiny_project.close()

    # --- creation studios -------------------------------------------------
    studio_names = ["Layout and Vector Studio...", "Mockup Studio...",
                    "Comic and Storyboard...", "Pixel Art Studio...",
                    "Sprite Sheet from Layers...", "Tile Set from Picture...",
                    "Pattern Maker (Stitch Chart)...", "Pattern Lab...",
                    "Font Maker...", "QR Code and Barcode Maker...",
                    "Export Pen Paths as SVG..."]
    file_labels = [a.text() for a in all_actions(bar_menus["&File"])]
    check("Create menu: every studio is in the File menu",
          all(name in file_labels for name in studio_names), file_labels[-14:])
    mode_labels = [a.text() for a in all_actions(bar_menus["&Mode"])]
    check("Menu: Mode does not offer the Music Studio or the recorder",
          "Music Studio..." not in mode_labels
          and "Record from Microphone..." not in mode_labels, mode_labels)
    top_row = win.audio_editor.layout().itemAt(0).layout()
    row_widgets = [top_row.itemAt(i).widget() for i in range(top_row.count())]
    studio_at = [i for i, w in enumerate(row_widgets)
                 if w is win.audio_editor.btn_studio]
    play_at = [i for i, w in enumerate(row_widgets)
               if w is win.audio_editor.btn_play]
    session_at = [i for i, w in enumerate(row_widgets)
                  if w is win.audio_editor.btn_session]
    publish_at = [i for i, w in enumerate(row_widgets)
                  if w is win.audio_editor.btn_publish]
    check("Audio: the Music Studio buttons sit left of Play",
          bool(studio_at) and bool(play_at) and bool(session_at)
          and bool(publish_at)
          and studio_at[0] < session_at[0] < publish_at[0] < play_at[0],
          (studio_at, session_at, publish_at, play_at))
    row_editor = omp.AudioEditor()
    row_editor.resize(1400, 620)
    row_editor.show()
    app.processEvents()
    track_boxes = []
    for button in row_editor._track_buttons:
        corner = button.mapTo(row_editor, QPoint(0, 0))
        track_boxes.append((button.text(),
                            QRect(corner.x(), corner.y(),
                                  button.width(), button.height())))
    track_overlaps = [(one[0], two[0])
                      for index, (one, one_box) in enumerate(track_boxes)
                      for two, two_box in track_boxes[index + 1:]
                      if one_box.intersects(two_box)]
    check("Audio: the TRACKS buttons fill one row when the panel is wide",
          len(row_editor._track_buttons) == 8
          and len({box.y() for _name, box in track_boxes}) == 1
          and not track_overlaps
          and all(button.isVisible()
                  for button in row_editor._track_buttons),
          [(name, box.x(), box.y(), box.width())
           for name, box in track_boxes])
    row_editor.close()
    part_labels = [a.text() for a in all_actions(
        bar_menus["&Part Design"])] if "&Part Design" in bar_menus else []
    check("Menu: Part Design offers the three 3D studios",
          "Texture Painter..." in part_labels
          and "Print Prep (Slicer)..." in part_labels
          and "World Builder..." in part_labels, part_labels[-6:])

    gradient = np.zeros((120, 160, 3), np.uint8)
    gradient[:, :, 0] = np.linspace(20, 240, 160)[None, :]
    gradient[:, :, 1] = np.linspace(30, 210, 120)[:, None]
    gradient[:, :, 2] = 90
    gradient_img = Image.fromarray(gradient, "RGB")
    gradient_rgba = np.asarray(gradient_img.convert("RGBA"), np.float32) / 255.0

    layout_plan = create_image.make_layout_plan({
        "width": 900, "height": 1200, "title": "Studio Test",
        "kicker": "NEW", "subtitle": "A line under the title",
        "body": "A short paragraph for the page. " * 4,
        "footer": "omni.example", "accent": (250, 204, 21),
        "has_image": True})
    layout_rgba = create_image.draw_layout(layout_plan, gradient_img)
    layout_svg = create_image.layout_svg(layout_plan, gradient_img)
    check("Layout studio: the page has its size and its words",
          layout_rgba.shape == (1200, 900, 4)
          and len(create_image.plan_texts(layout_plan)) >= 5,
          (layout_rgba.shape, len(create_image.plan_texts(layout_plan))))
    check("Layout studio: the SVG keeps real text and the page box",
          layout_svg.startswith("<?xml") and "<text" in layout_svg
          and 'viewBox="0 0 900 1200"' in layout_svg
          and "data:image/png;base64" in layout_svg, len(layout_svg))
    check("Layout studio: an empty page is still a picture",
          float(np.ptp(create_image.draw_layout(
              create_image.make_layout_plan(
                  {"width": 400, "height": 500}), None))) > 0.02)

    mockup = create_image.build_mockup("App screen", gradient_img, 640, 800)
    mockup_html = create_image.build_mockup_html(
        {"label": "Test App"}, gradient_img, {"accent": (250, 204, 21)})
    check("Mockup studio: a screen mockup is drawn",
          mockup.shape == (800, 640, 4) and float(mockup[:, :, :3].std()) > 0.05,
          (mockup.shape, round(float(mockup[:, :, :3].std()), 3)))
    check("Mockup studio: the HTML page holds the picture and a button",
          "<html" in mockup_html and "data:image/png;base64" in mockup_html
          and "class=\"button primary\"" in mockup_html
          and "#facc15" in mockup_html, len(mockup_html))
    check("Mockup studio: every frame makes a picture",
          all(create_image.build_mockup(name, gradient_img, 320, 240).shape
              == (240, 320, 4) for name in create_image.MOCKUPS),
          create_image.MOCKUPS)

    plain_comic, _ = create_image.build_comic(800, 1100, 2, 3)
    comic_rgba, comic_panels = create_image.build_comic(
        800, 1100, 2, 3, caption="It began", bubble="Hello")
    comic_change = int(np.abs(np.asarray(comic_rgba, int)
                              - np.asarray(plain_comic, int)).sum())
    check("Comic studio: the grid makes panels, a caption and a bubble",
          len(comic_panels) == 6 and comic_rgba.shape == (1100, 800, 4)
          and comic_change > 8000, (len(comic_panels), comic_change))

    chart_grid, chart_palette = create_image.photo_to_chart(
        gradient_rgba, 40, 8, True)
    chart_rgba, chart_size = create_image.render_chart(
        chart_grid, chart_palette, 10)
    chart_counts = sum(item["count"] for item in chart_palette)
    check("Pattern maker: every stitch has a colour",
          chart_grid.shape == (30, 40) and chart_counts == 1200
          and len(chart_palette) <= 8, (chart_grid.shape, chart_counts,
                                        len(chart_palette)))
    chart_legend = create_image.chart_text(chart_grid, chart_palette)
    check("Pattern maker: the chart shows a symbol, a thread and a count",
          chart_rgba.shape[0] > 300
          and all(item["symbol"] and item["code"] and item["count"] > 0
                  for item in chart_palette)
          and "stitches" in chart_legend
          and any(item["code"] in chart_legend for item in chart_palette),
          (chart_rgba.shape, len(chart_palette), chart_legend.count("\n")))

    first_pattern = create_image.procedural(
        "Truchet tiles", 200, 120, [(20, 20, 24), (250, 204, 21)], 6, 9)
    again = create_image.procedural(
        "Truchet tiles", 200, 120, [(20, 20, 24), (250, 204, 21)], 6, 9)
    other = create_image.procedural(
        "Truchet tiles", 200, 120, [(20, 20, 24), (250, 204, 21)], 6, 10)
    check("Pattern Lab: the same seed makes the same pattern",
          np.array_equal(first_pattern, again)
          and not np.array_equal(first_pattern, other)
          and first_pattern.shape == (120, 200, 4), first_pattern.shape)

    quant = create_image.quantize_to_palette(gradient_rgba,
                                             create_image.PALETTES["PICO-8"])
    pixel_colours = len(np.unique(quant[:, :, :3].reshape(-1, 3), axis=0))
    pixel_rgba = create_image.pixelate(gradient_rgba, 16, 12, 8)
    check("Pixel art: the palette bounds the colours",
          pixel_colours <= 16 and pixel_rgba.shape == (12, 16, 4),
          (pixel_colours, pixel_rgba.shape))
    sheet_rgba, sheet_cols, sheet_rows = create_image.make_sprite_sheet(
        [gradient_rgba] * 3, 32, 32, 2)
    check("Pixel art: the sprite sheet holds every frame",
          sheet_cols == 2 and sheet_rows == 2
          and sheet_rgba.shape == (64, 64, 4),
          (sheet_cols, sheet_rows, sheet_rgba.shape))
    tiles, tile_cols, tile_rows = create_image.tile_set(gradient_rgba, 16, 16)
    tile_json = create_image.tile_manifest("tileset.png", 16, 16, tile_cols,
                                           tile_rows, tiles)
    tile_files = create_image.tile_manifest("tileset.png", 16, 16, tile_cols,
                                            tile_rows, tiles, "tiles")
    check("Pixel art: the tile set has a sheet, a grid and a manifest",
          tile_cols == 10 and tile_rows == 7 and len(tiles) == 70
          and '"tile_width": 16' in tile_json and '"index": 0' in tile_json
          and '"file": ""' in tile_json
          and '"file": "tiles/tile_000.png"' in tile_files,
          (tile_cols, tile_rows, len(tiles)))

    font_path = os.path.join(TMP, "studio_test.ttf")
    font_bytes = create_font.save_font(font_path, create_font.default_glyphs(),
                                       "Studio Test", 6)
    loaded_font = ImageFont.truetype(font_path, 40)
    font_a = loaded_font.getbbox("A")
    check("Font maker: the TTF file loads and has letter shapes",
          font_bytes > 5000 and font_a is not None and font_a[2] > 5
          and loaded_font.getlength("ABC") > 30, (font_bytes, font_a))

    cube = create_3d.box_triangles((20, 20, 20), (0, 0, 10))
    sliced = create_3d.slice_mesh(cube, layer_height=0.2, infill=20,
                                  walls=2, supports=False)
    slice_lines = sliced["gcode"].splitlines()
    check("Print prep: the slicer writes the layers and the moves",
          sliced["layers"] == 100 and "G28" in sliced["gcode"]
          and slice_lines.count("M83 ; relative extrusion") == 1
          and sum(1 for line in slice_lines
                  if line.startswith("G1 ") and " E" in line) > 100,
          (sliced["layers"], sliced["filament_mm"]))
    overhang = np.concatenate([create_3d.box_triangles((8, 8, 10), (0, 0, 5)),
                               create_3d.box_triangles((24, 24, 6),
                                                       (0, 0, 13))])
    supported = create_3d.slice_mesh(overhang, layer_height=0.4, infill=10,
                                     walls=1, supports=True)
    check("Print prep: a wide top gets support pillars",
          supported["supports"] > 0 and "; simple support" not in
          supported["gcode"], supported["supports"])

    maps = create_3d.texture_maps(cube, size=96, base_colour=(120, 180, 255),
                                  pattern="Checker", scale=4)
    covered = maps["albedo"][:, :, 3] > 0.5
    normal_length = np.linalg.norm(
        maps["normal"][:, :, :3] * 2 - 1, axis=2)[covered]
    check("Texture painter: the maps cover the front of the model",
          0.1 < maps["coverage"] <= 1.0 and covered.sum() > 200
          and float(np.median(normal_length)) > 0.8
          and float(maps["height"][covered, 0].max()) > 0.5,
          (round(maps["coverage"], 3), int(covered.sum())))
    paint_layer = np.zeros((96, 96, 3), np.float32)
    paint_layer[:] = (0.95, 0.15, 0.2)
    paint_mask = np.zeros((96, 96), bool)
    paint_mask[40:56, 40:56] = True
    painted = create_3d.texture_maps(cube, 96, (120, 180, 255), "Plain", 4.0,
                                     paint=(paint_layer, paint_mask, covered))
    painted_rgb = painted["albedo"]
    bare = np.where(covered & ~paint_mask)
    bare_x, bare_y = int(bare[1][len(bare[1]) // 2]), int(bare[0][len(bare[0]) // 2])
    check("Texture painter: painted pixels replace the colour map",
          covered[48, 48] and float(painted_rgb[48, 48, 0]) > 0.9
          and float(painted_rgb[48, 48, 2]) < 0.25
          and float(painted_rgb[bare_y, bare_x, 2])
          > float(painted_rgb[bare_y, bare_x, 0])
          and float(painted_rgb[48, 48, 3]) == 1.0,
          (painted_rgb[48, 48].round(2).tolist(),
           painted_rgb[bare_y, bare_x].round(2).tolist()))

    preview, preview_mask = create_3d.paint_preview(cube, 96)
    brush_canvas = create_3d.PaintCanvas(preview, preview_mask)
    rows, cols = np.where(preview_mask)
    cx, cy = int(cols.mean()), int(rows.mean())
    brush_canvas.set_brush(6)
    brush_canvas.colour = (255, 0, 0)
    brush_canvas.stamp(cx, cy)
    marks = int(brush_canvas.painted.sum())
    outside = int((brush_canvas.painted & ~preview_mask).sum())
    check("Texture painter: the brush paints inside the model only",
          0 < marks < 400 and outside == 0
          and float(brush_canvas.layer[cy, cx, 0]) > 0.9,
          (marks, outside))
    brush_canvas.paint_line(cx, cy, cx + 28, cy)
    stroke_marks = int(brush_canvas.painted.sum())
    brush_canvas.erase = True
    brush_canvas.stamp(cx, cy)
    erased_marks = int(brush_canvas.painted.sum())
    check("Texture painter: a drag paints a stroke and erase takes it back",
          stroke_marks > marks and erased_marks < stroke_marks,
          (marks, stroke_marks, erased_marks))
    brush_canvas.reset()
    check("Texture painter: clear paint puts the model back",
          not brush_canvas.painted.any()
          and np.allclose(brush_canvas.layer, brush_canvas.base))
    undo_canvas = create_3d.PaintCanvas(preview, preview_mask)
    undo_canvas.set_brush(6)
    undo_canvas.colour = (10, 220, 30)
    undo_canvas.paint_line(cx - 20, cy, cx + 20, cy)
    first_stroke = int(undo_canvas.painted.sum())
    undo_canvas.colour = (220, 10, 30)
    undo_canvas.paint_line(cx, cy - 20, cx, cy - 20)
    second_stroke = int(undo_canvas.painted.sum())
    undid = undo_canvas.undo()
    after_undo = int(undo_canvas.painted.sum())
    redid = undo_canvas.redo()
    after_redo = int(undo_canvas.painted.sum())
    check("Texture painter: undo and redo step through brush strokes",
          undid and redid and first_stroke < second_stroke
          and after_undo == first_stroke and after_redo == second_stroke,
          (first_stroke, after_undo, after_redo))
    paint_scene = omp.Scene3D()
    stored_paint = undo_canvas.state()
    stored_paint["brush"] = 21
    stored_paint["colour"] = (12, 34, 56)
    stored_paint["base_colour"] = (180, 40, 40)
    paint_scene.paint = stored_paint
    paint_data = paint_scene.to_dict()
    paint_restored = omp.Scene3D.from_dict(paint_data)
    check("Texture paint: the scene saves and loads the painted layer",
          isinstance(paint_data.get("paint"), dict)
          and paint_restored.paint is not None
          and np.array_equal(paint_restored.paint["painted"],
                             stored_paint["painted"])
          and np.allclose(paint_restored.paint["layer"],
                          stored_paint["layer"], atol=0.01)
          and paint_restored.paint["brush"] == 21
          and paint_restored.paint["base_colour"] == (180, 40, 40),
          (paint_restored.paint is not None,
           bool(paint_restored.paint["painted"].any())
           if paint_restored.paint else False))
    check("Texture paint: a shape undo does not throw the paint away",
          "paint" not in paint_scene.snapshot())
    reopened_window = create_3d.TexturePainterDialog(
        cube, ["Box 1"], None, stored_paint)
    check("Texture window: reopening keeps the paint, brush and base",
          bool(reopened_window.canvas.painted.any())
          and reopened_window.spin_brush.value() == 21
          and reopened_window.btn_brush_colour.value() == (12, 34, 56)
          and reopened_window.btn_colour.value() == (180, 40, 40)
          and reopened_window.canvas.base_colour == (180, 40, 40),
          (reopened_window.spin_brush.value(),
           reopened_window.btn_colour.value()))
    reopened_window.close()
    key_window = create_3d.TexturePainterDialog(cube, ["Box 1"])
    key_window.canvas.set_brush(8)
    key_window.canvas.colour = (0, 0, 0)
    key_window.canvas.paint_line(40, 48, 60, 48)
    key_marks = int(key_window.canvas.painted.sum())
    QTest.keyClick(key_window, Qt.Key.Key_Z,
                   Qt.KeyboardModifier.ControlModifier)
    key_undone = int(key_window.canvas.painted.sum())
    QTest.keyClick(key_window, Qt.Key.Key_Z,
                   Qt.KeyboardModifier.ControlModifier
                   | Qt.KeyboardModifier.ShiftModifier)
    key_redone = int(key_window.canvas.painted.sum())
    QTest.keyClick(key_window, Qt.Key.Key_Z,
                   Qt.KeyboardModifier.ControlModifier)
    key_undone2 = int(key_window.canvas.painted.sum())
    QTest.keyClick(key_window, Qt.Key.Key_Y,
                   Qt.KeyboardModifier.ControlModifier)
    key_y = int(key_window.canvas.painted.sum())
    check("Texture window: Ctrl+Z, Ctrl+Y and Ctrl+Shift+Z work",
          key_marks > 0 and key_undone == 0 and key_redone == key_marks
          and key_undone2 == 0 and key_y == key_marks,
          (key_marks, key_undone, key_redone, key_undone2, key_y))
    key_window.close()
    brush_canvas.resize(800, 420)
    square = brush_canvas._image_rect()
    middle = brush_canvas._to_picture(square.center())
    check("Texture painter: the model view stays square in a wide window",
          abs(square.width() - square.height()) < 1.0
          and abs(square.width() - 420.0) < 1.0
          and middle is not None and abs(middle[0] - 48) <= 1
          and abs(middle[1] - 48) <= 1,
          (square.width(), square.height(), middle))
    mouse_canvas = create_3d.PaintCanvas(preview, preview_mask)
    mouse_canvas.resize(500, 500)
    mouse_canvas.colour = (0, 200, 0)
    mouse_canvas.set_brush(10)
    QTest.mousePress(mouse_canvas, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, QPoint(250, 250))
    QTest.mouseRelease(mouse_canvas, Qt.MouseButton.LeftButton,
                       Qt.KeyboardModifier.NoModifier, QPoint(250, 250))
    check("Texture painter: a real mouse press paints on the model",
          bool(mouse_canvas.painted.any())
          and float(mouse_canvas.layer[48, 48, 1]) > 0.5,
          int(mouse_canvas.painted.sum()))
    offset_cube = create_3d.box_triangles((20, 20, 20), (40, 12, 10))
    _, offset_mask = create_3d.paint_preview(offset_cube, 192)
    offset_rows, offset_cols = np.where(offset_mask)
    check("Texture painter: a model away from the origin stays centred",
          abs(float(offset_cols.mean()) - 96) < 8
          and abs(float(offset_rows.mean()) - 96) < 8
          and offset_cols.min() > 4 and offset_cols.max() < 188,
          (round(float(offset_cols.mean()), 1),
           round(float(offset_rows.mean()), 1)))
    edge_layer = np.zeros((96, 96, 3), np.float32)
    edge_layer[:] = (0.1, 0.85, 0.2)
    edge_mask = np.zeros((96, 96), bool)
    edge_mask[8:20, 8:20] = True
    edge_maps = create_3d.texture_maps(
        cube, 96, (120, 180, 255), "Plain", 4.0,
        paint=(edge_layer, edge_mask, covered))
    edge_alpha = edge_maps["albedo"][:, :, 3] > 0.5
    edge_rows, edge_cols = np.where(edge_alpha)
    corner = edge_maps["albedo"][edge_rows.min() + 2, edge_cols.min() + 2]
    check("Texture painter: paint at the model edge stays at the edge",
          float(corner[1]) > float(corner[0]) + 0.3
          and float(corner[1]) > float(corner[2]) + 0.3,
          corner.round(2).tolist())

    world_parts = [(cube, "#d6c3a1"),
                   (create_3d.box_triangles((10, 10, 26), (30, 10, 13)),
                    "#94a3b8")]
    world_rgba = create_3d.render_world(world_parts, 320, 180,
                                        sky="#bfdbfe", ground="#9ca3af")
    top = world_rgba[3, 3]
    bottom = world_rgba[-3, 3]
    check("World builder: sky above, ground below, objects in the middle",
          world_rgba.shape == (180, 320, 3) and top[2] > top[0]
          and abs(float(bottom[0]) - float(top[0])) > 0.08
          and float(np.std(world_rgba[70:120, 120:220])) > 0.01,
          (top.tolist(), bottom.tolist()))
    check("World builder: the scenes put objects on the ground",
          all(create_3d.world_objects(name, 4, 3)
              for name in ("Village", "Garden", "City", "Abstract")))

    tune, tune_rate = create_audio.render_song(create_audio.demo_song())
    midi_bytes = create_audio.midi_bytes(create_audio.demo_song())
    check("Music studio: the mix is stereo and inside the range",
          tune.ndim == 2 and tune.shape[1] == 2 and tune_rate == 44100
          and 0.05 < float(np.max(np.abs(tune))) <= 1.0
          and abs(len(tune) - create_audio.song_seconds(
              create_audio.demo_song()) * tune_rate) < tune_rate * 0.3,
          (tune.shape, round(float(np.max(np.abs(tune))), 3)))
    def one_sound(name):
        if create_audio.is_drum_sound(name):
            spec = {"bpm": 120, "bars": 1, "tracks": [],
                    "drums": [(0, 0, 1)]}
        else:
            spec = {"bpm": 120, "bars": 1, "tracks": [
                {"instrument": name, "octave": 4, "gain": 0.8,
                 "pan": 0.0, "notes": [(0, 60, 1)]}], "drums": []}
        return float(np.max(np.abs(create_audio.render_song(spec)[0])))
    check("Music studio: each instrument makes a sound",
          all(one_sound(name) > 0.01 for name in create_audio.INSTRUMENTS),
          len(create_audio.INSTRUMENTS))
    midi_events = midi_bytes[midi_bytes.index(b"MTrk"):]
    check("Music studio: the MIDI file has a header and note events",
          midi_bytes[:4] == b"MThd" and b"MTrk" in midi_bytes
          and any(0x90 <= byte <= 0x9F for byte in midi_events)
          and len(midi_bytes) > 100, len(midi_bytes))

    kit_peaks = {}
    for kit_name in create_audio.DRUM_KITS:
        kit_data, _ = create_audio.render_song({
            "bpm": 120, "bars": 1, "tracks": [
                {"instrument": kit_name, "octave": 2, "gain": 0.8,
                 "pan": 0.0, "notes": [],
                 "drums": [(piece, piece, 1) for piece in range(8)]}]})
        kit_peaks[kit_name] = round(float(np.max(np.abs(kit_data))), 3)
    check("Music studio: the drum kits make a sound",
          len(kit_peaks) == len(create_audio.DRUM_KITS)
          and all(peak > 0.01 for peak in kit_peaks.values()), kit_peaks)

    bank_path = create_audio.bundled_soundfont_path()
    unmapped = [name for name in create_audio.INSTRUMENTS
                if create_audio.soundfont_preset(name) is None]
    check("Music studio: every sound uses a real instrument of the sound bank",
          bool(create_audio.builtin_bank())
          and bank_path.replace("\\", "/").endswith(
              "assets/soundfonts/GeneralUser-GS.sf2")
          and not unmapped and create_audio.soundfont_preset("Pluck lead")
          is not None,
          (bank_path, unmapped))
    switch_spec = {"bpm": 120, "bars": 1, "reverb": 0.0, "delay": 0.0,
                   "loudness": None, "tracks": [
                       {"instrument": "Electric piano", "octave": 4,
                        "gain": 0.8, "pan": 0.0, "tone": 1.0,
                        "notes": [(0, 60, 4)]}], "drums": []}
    piano_take, _ = create_audio.render_song(switch_spec)
    harp_spec = dict(switch_spec, tracks=[
        dict(switch_spec["tracks"][0], instrument="Harp")])
    harp_take, _ = create_audio.render_song(harp_spec)
    take_len = min(len(piano_take), len(harp_take))
    take_diff = float(np.mean(np.abs(piano_take[:take_len] -
                                     harp_take[:take_len])))
    check("Music studio: a new sound plays a different instrument",
          take_diff > 0.01, round(take_diff, 4))

    def note_pitch(sound, midi):
        take, take_rate = create_audio.render_song({
            "bpm": 120, "bars": 1, "reverb": 0.0, "delay": 0.0,
            "loudness": None, "tracks": [
                {"instrument": sound, "octave": 4, "gain": 0.8,
                 "pan": 0.0, "tone": 1.0, "notes": [(0, midi, 4)]}],
            "drums": []})
        mono = take.mean(axis=1)[:take_rate].astype(np.float64)
        mono -= mono.mean()
        size = 1 << int(np.ceil(np.log2(len(mono) * 2)))
        spectrum = np.fft.rfft(mono, size)
        echo = np.fft.irfft(spectrum * np.conj(spectrum), size)[:len(mono)]
        low_lag, high_lag = int(take_rate / 1200.0), int(take_rate / 40.0)
        lag = low_lag + int(np.argmax(echo[low_lag:high_lag]))
        return float(take_rate) / lag

    harp_low = note_pitch("Harp", 57)
    harp_high = note_pitch("Harp", 69)
    check("Music studio: a sampled note plays at its note pitch",
          abs(harp_low - 220.0) < 8.0 and abs(harp_high - 440.0) < 12.0,
          (round(harp_low, 1), round(harp_high, 1)))
    extra_sounds = ("Grand Piano", "Violin", "Cello", "Flute", "Trumpet",
                    "Clarinet", "Sitar", "Banjo", "Vibraphone", "Jazz kit",
                    "Brush kit")
    check("Music studio: the sound list adds real named instruments",
          all(name in create_audio.INSTRUMENTS for name in extra_sounds)
          and len(create_audio.INSTRUMENTS) >= 100
          and len(create_audio.DRUM_KITS) >= 13
          and all(create_audio.soundfont_preset(name) is not None
                  for name in extra_sounds),
          len(create_audio.INSTRUMENTS))
    piano_spec = {"bpm": 120, "bars": 1, "reverb": 0.0, "delay": 0.0,
                  "loudness": None, "tracks": [
                      {"instrument": "Grand Piano", "octave": 4,
                       "gain": 0.8, "pan": 0.0, "tone": 1.0,
                       "notes": [(0, 60, 4)]}], "drums": []}
    piano_audio, _ = create_audio.render_song(piano_spec)
    piano_early = float(np.sqrt(np.mean(piano_audio[:4410] ** 2)))
    piano_late = float(np.sqrt(np.mean(piano_audio[44100:88200] ** 2)))
    check("Music studio: a piano note dies away while the key is held",
          piano_early > 0.02 and piano_late < piano_early * 0.4,
          (round(piano_early, 4), round(piano_late, 4)))
    bank = create_audio.builtin_bank()
    check("Music studio: the synth basses use bass presets of the bank",
          create_audio.soundfont_preset("Square bass") is
          bank.get("Synth Bass 1")
          and create_audio.soundfont_preset("Saw bass") is
          bank.get("Mean Saw Bass")
          and create_audio.soundfont_preset("Sub bass") is
          bank.get("Sine Wave"),
          (create_audio.INSTRUMENT_SOUNDFONTS.get("Square bass"),
           create_audio.INSTRUMENT_SOUNDFONTS.get("Saw bass"),
           create_audio.INSTRUMENT_SOUNDFONTS.get("Sub bass")))
    acid_zone = bank["Acid Bass"].zone_for(60, 1.0)
    check("Music studio: the bank plays layers, filters and modulation",
          len(bank["Saw Lead"].zones_for(60, 1.0)) >= 2
          and len(bank["French Horns"].zones_for(60, 1.0)) >= 3
          and abs(bank["Vibraphone"].zone_for(60, 1.0).get(
              "mod_lfo_to_vol", 0)) >= 20
          and any(mod[1] in (8, 11) for mod in acid_zone.get("mods", [])),
          (len(bank["Saw Lead"].zones_for(60, 1.0)),
           len(bank["French Horns"].zones_for(60, 1.0))))
    mallet_spec = {"bpm": 120, "bars": 1, "reverb": 0.0, "delay": 0.0,
                   "loudness": None, "tracks": [
                       {"instrument": "Marimba", "octave": 4, "gain": 0.8,
                        "pan": 0.0, "tone": 1.0,
                        "notes": [(0, 60, 4)]}], "drums": []}
    mallet_audio, mallet_rate = create_audio.render_song(mallet_spec)
    mallet_mono = mallet_audio.mean(axis=1).astype(np.float64)
    mallet_early = float(np.sqrt(np.mean(
        mallet_mono[int(0.05 * mallet_rate):int(0.15 * mallet_rate)] ** 2)))
    mallet_late = float(np.sqrt(np.mean(
        mallet_mono[int(0.5 * mallet_rate):int(0.6 * mallet_rate)] ** 2)))
    check("Music studio: a marimba note keeps its strike and dies away",
          mallet_early > 0.02 and mallet_late < mallet_early * 0.5,
          (round(mallet_early, 4), round(mallet_late, 4)))
    acid_spec = dict(mallet_spec, tracks=[
        dict(mallet_spec["tracks"][0], instrument="Acid bass",
             notes=[(0, 48, 4)])])
    acid_audio, acid_rate = create_audio.render_song(acid_spec)
    acid_mono = acid_audio.mean(axis=1).astype(np.float64)

    def _brightness(part):
        spectrum = np.abs(np.fft.rfft(part * np.hanning(len(part))))
        freqs = np.fft.rfftfreq(len(part), 1.0 / acid_rate)
        return float((spectrum * freqs).sum() / (spectrum.sum() + 1e-9))

    acid_open = _brightness(acid_mono[int(0.02 * acid_rate):
                                       int(0.12 * acid_rate)])
    acid_shut = _brightness(acid_mono[int(0.5 * acid_rate):
                                       int(0.7 * acid_rate)])
    check("Music studio: the acid bass filter closes after the attack",
          acid_open > acid_shut * 1.5,
          (round(acid_open), round(acid_shut)))
    vib_spec = dict(mallet_spec, tracks=[
        dict(mallet_spec["tracks"][0], instrument="Vibraphone",
             notes=[(0, 60, 3)])])
    vib_audio, vib_rate = create_audio.render_song(vib_spec)
    vib_mono = vib_audio.mean(axis=1).astype(np.float64)
    vib_window = int(0.02 * vib_rate)
    vib_start = int(0.35 * vib_rate)
    vib_rms = np.array([float(np.sqrt(np.mean(
        vib_mono[vib_start + i * vib_window:
                 vib_start + (i + 1) * vib_window] ** 2)))
        for i in range(15)])
    vib_depth = float((vib_rms.max() - vib_rms.min()) /
                      (vib_rms.mean() + 1e-9))
    check("Music studio: a vibraphone note has its tremolo",
          vib_depth > 0.15, round(vib_depth, 3))

    def velocity_attenuation(velocity):
        mods = audio_formats._sf2_zone_modulators([], [])
        return audio_formats._sf2_mod_offsets(mods, velocity, 60).get(48, 0.0)

    check("Music studio: the velocity curve follows the SoundFont rule",
          velocity_attenuation(127) == 0.0
          and abs(velocity_attenuation(111) - 23.4) < 0.2
          and abs(velocity_attenuation(64) - 119.0) < 1.0,
          (round(velocity_attenuation(111), 1),
           round(velocity_attenuation(64), 1)))
    plain_play, _ = create_audio.render_song(dict(piano_spec, humanize=0.0))
    human_play, _ = create_audio.render_song(dict(piano_spec, humanize=0.4))
    plain_level = float(np.sqrt(np.mean(plain_play[:44100] ** 2)))
    human_level = float(np.sqrt(np.mean(human_play[:44100] ** 2)))
    check("Music studio: Human keeps the notes close to full level",
          plain_level > 0.01 and plain_level * 0.55 < human_level
          and human_level < plain_level * 1.6,
          (round(plain_level, 4), round(human_level, 4)))

    kit_problems = []
    for kit_name in create_audio.DRUM_KITS:
        kit_bank = create_audio.soundfont_preset(kit_name)
        for piece in range(len(create_audio.DRUM_NAMES)):
            key = create_audio.drum_note(kit_name, piece)
            if not any(zone["low"] <= key <= zone["high"]
                       for zone in kit_bank.zones):
                kit_problems.append((kit_name, piece, key))
    check("Music studio: every drum kit piece plays a real drum sample",
          not kit_problems
          and create_audio.drum_note("Orchestral kit", 2) == 27
          and create_audio.drum_note("Orchestral kit", 7) == 59
          and create_audio.drum_note("SFX kit", 0) == 60
          and create_audio.drum_note("SFX kit", 3) == 58,
          kit_problems)

    missing_recipes = [name for name in create_audio.INSTRUMENTS
                       if not create_audio.is_drum_sound(name)
                       and name not in create_audio.SOUNDS]
    missing_kits = [name for name in create_audio.DRUM_KITS
                    if name not in create_audio.KIT_SOUNDS]
    fallback_peaks = {}
    soundfont_was2 = create_audio.SOUNDFONT_ON["on"]
    create_audio.SOUNDFONT_ON["on"] = False
    try:
        for fallback_name in ("Triangle lead", "Clarinet", "Flute",
                              "Violin", "Grand Piano", "808 kit"):
            if create_audio.is_drum_sound(fallback_name):
                fb_spec = {"bpm": 120, "bars": 1, "tracks": [
                    {"instrument": fallback_name, "octave": 2,
                     "gain": 0.8, "pan": 0.0, "notes": [],
                     "drums": [(0, 0, 1), (4, 1, 1)]}]}
            else:
                fb_spec = {"bpm": 120, "bars": 1, "tracks": [
                    {"instrument": fallback_name, "octave": 4,
                     "gain": 0.8, "pan": 0.0,
                     "notes": [(0, 60, 2)]}], "drums": []}
            fb_data, _ = create_audio.render_song(fb_spec)
            fallback_peaks[fallback_name] = round(
                float(np.max(np.abs(fb_data))), 3)
    finally:
        create_audio.SOUNDFONT_ON["on"] = soundfont_was2
    check("Music studio: the built-in synth has a studied recipe for each sound",
          not missing_recipes and not missing_kits
          and all(level > 0.02 for level in fallback_peaks.values())
          and bool(create_audio.SOUNDS["Clarinet"].get("partials"))
          and create_audio.SOUNDS["Flute"].get("breath", 0) > 0
          and create_audio.SOUNDS["Vibraphone"].get("tremolo", 0) > 0,
          (missing_recipes, missing_kits, fallback_peaks))
    loudness_levels = []
    for name in create_audio.INSTRUMENTS:
        if create_audio.is_drum_sound(name):
            continue
        probe_voice = create_audio.soundfont_preset(name).note(
            60, 22050, 44100, 1.0, 15435, False)
        loudness_levels.append(float(np.sqrt(np.mean(
            probe_voice.astype(np.float64) ** 2))))
    check("Music studio: the sampled instruments have a close loudness",
          min(loudness_levels) > 0.03 and max(loudness_levels) < 0.11
          and max(loudness_levels) / min(loudness_levels) < 2.5,
          (round(min(loudness_levels), 3), round(max(loudness_levels), 3)))
    audition_window = create_audio.MusicStudioDialog()
    audition_window.tracks[0]["combo"].setCurrentText("Violin")
    audition_buffer = audition_window._preview_buffer
    check("Music studio: picking a sound plays a short riff at once",
          audition_buffer is not None and audition_buffer.size() > 1000
          and audition_window.tracks[0]["combo"].currentText() == "Violin",
          audition_buffer.size() if audition_buffer is not None else None)
    audition_window._preview_playing = True
    audition_window.tracks[1]["combo"].setCurrentText("Flute")
    check("Music studio: a new sound stops the old preview for its riff",
          not audition_window._preview_playing
          and audition_window._preview_role == "riff",
          (audition_window._preview_playing,
           audition_window._preview_role))
    audition_window.close()

    def first_loud(data, level=0.02):
        rows = np.abs(data).max(axis=1)
        return int(np.argmax(rows > level))

    swing_note = {"bpm": 120, "bars": 1, "tracks": [
        {"instrument": "Pluck", "octave": 4, "gain": 0.8, "pan": 0.0,
         "notes": [(1, 60, 1)]}]}
    plain_mix, _ = create_audio.render_song(dict(swing_note, swing=0.0))
    swung_mix, _ = create_audio.render_song(dict(swing_note, swing=0.6))
    plain_start = first_loud(plain_mix)
    swing_start = first_loud(swung_mix)
    check("Music studio: swing moves an off step later",
          swing_start > plain_start + 1000, (plain_start, swing_start))

    one_note = {"bpm": 120, "bars": 1, "reverb": 0.0, "tracks": [
        {"instrument": "Pluck", "octave": 4, "gain": 0.8, "pan": 0.0,
         "reverb": 0.0, "notes": [(0, 60, 1)]}]}
    dry_mix, _ = create_audio.render_song(one_note)
    wet_mix, _ = create_audio.render_song(dict(
        one_note, reverb=0.9,
        tracks=[dict(one_note["tracks"][0], reverb=0.9)]))
    # The real sampled note rings after the key. Measure the room sound
    # after that dry note has ended.
    loud_rows = np.abs(dry_mix).max(axis=1) > 1e-5
    dry_end = int(np.nonzero(loud_rows)[0][-1]) if loud_rows.any() else 0
    tail = slice(dry_end + 2000, dry_end + 2000 + 44100)
    dry_tail = float(np.sqrt(np.mean(dry_mix[tail] ** 2)))
    wet_tail = float(np.sqrt(np.mean(wet_mix[tail] ** 2)))
    check("Music studio: the master reverb adds a tail after the note",
          dry_tail < 0.0005 and wet_tail > dry_tail * 5
          and wet_tail > 0.001, (round(dry_tail, 5), round(wet_tail, 5)))

    tone_time = np.arange(44100 * 3, dtype=np.float32) / 44100.0
    tone_mix = np.stack([0.1 * np.sin(2 * np.pi * 1000 * tone_time)] * 2,
                        axis=1)
    tone_lufs = create_audio.loudness_lufs(tone_mix, 44100)
    check("Mastering: a 1 kHz tone reads its loudness in LUFS",
          abs(tone_lufs + 20.0) < 1.0, round(tone_lufs, 2))

    target_mix, _ = create_audio.render_song(
        dict(create_audio.demo_song(), loudness=-14.0))
    target_lufs = create_audio.loudness_lufs(target_mix, 44100)
    target_peak = create_audio.true_peak_db(target_mix)
    check("Mastering: the master aims at -14 LUFS under a -1 dB peak",
          abs(target_lufs + 14.0) < 1.0 and target_peak <= -0.9,
          (round(target_lufs, 2), round(target_peak, 2)))

    mono_mix, _ = create_audio.render_song(
        dict(create_audio.demo_song(), width=0.0))
    check("Mastering: width 0 % makes the mix mono",
          bool(np.allclose(mono_mix[:, 0], mono_mix[:, 1])))

    def crest_of(mix):
        env = np.abs(mix).max(axis=1)
        return 20.0 * np.log10(float(np.max(env)) /
                               max(1e-9, float(np.sqrt(np.mean(env ** 2)))))

    plain = dict(create_audio.demo_song(), loudness=None)
    # The sound bank and the synth give different levels, so pin the synth for
    # a number that does not move between runs.
    soundfont_was = create_audio.SOUNDFONT_ON["on"]
    create_audio.SOUNDFONT_ON["on"] = False
    try:
        plain_mix, _ = create_audio.render_song(plain)
        squashed_spec = dict(plain, tracks=[dict(track, compress=1.0)
                                            for track in plain["tracks"]])
        squashed_mix, _ = create_audio.render_song(squashed_spec)
    finally:
        create_audio.SOUNDFONT_ON["on"] = soundfont_was
    check("Mastering: track compression lowers the crest factor",
          crest_of(squashed_mix) < crest_of(plain_mix) - 0.3,
          (round(crest_of(plain_mix), 2), round(crest_of(squashed_mix), 2)))

    meter_tune, _ = create_audio.render_song(create_audio.demo_song())
    editor_meter = omp.measure_lufs(meter_tune, 44100)
    studio_meter = create_audio.loudness_lufs(meter_tune, 44100)
    mono_meter = omp.measure_lufs(tone_mix[:, 0], 44100)
    check("Loudness: the editor and the Music Studio share one meter",
          abs(editor_meter - studio_meter) < 0.001
          and abs(mono_meter - create_audio.loudness_lufs(
              tone_mix[:, 0], 44100)) < 0.001
          and abs(editor_meter + 14.0) < 1.0,
          (round(editor_meter, 2), round(studio_meter, 2),
           round(mono_meter, 2)))
    _, before, after = omp.normalize_loudness(meter_tune, 44100, -16.0)
    check("Loudness: Normalize reads and writes with that same meter",
          abs(before - studio_meter) < 0.001 and after <= before
          and abs(after + 16.0) < 1.5, (round(before, 2), round(after, 2)))

    # --- the real windows open and give their settings ---------------------
    layout_window = create_image.LayoutStudioDialog(
        {"handle": "@studio", "accent": (250, 204, 21)})
    theme = layout_window.combo_theme.currentData()
    layout_values = layout_window.values()
    check("Layout window: the page colour gives a background and ink",
          len(theme) == 6 and layout_values["bg"] == tuple(theme[:3])
          and layout_values["ink"] == tuple(theme[3:])
          and layout_values["handle"] == "@studio",
          (theme, layout_values["bg"], layout_values["ink"]))
    layout_window.close()
    mockup_window = create_image.MockupStudioDialog()
    mockup_window.combo_kind.setCurrentText("Laptop")
    laptop_html = mockup_window.values()["html"]
    laptop_off = not mockup_window.check_html.isEnabled()
    mockup_window.combo_kind.setCurrentText("App screen")
    mockup_window.check_html.setChecked(True)
    app_html = mockup_window.values()["html"]
    mockup_window.combo_kind.setCurrentText("Phone")
    phone_html = mockup_window.values()["html"]
    check("Mockup window: the web page is for the app screen only",
          not laptop_html and laptop_off and app_html and not phone_html,
          (laptop_html, app_html, phone_html))
    mockup_window.close()
    comic_window = create_image.ComicStudioDialog()
    comic_window.edit_caption.setText("It began")
    comic_window.edit_bubble.setText("Hello")
    comic_values = comic_window.values()
    comic_window.close()
    check("Comic window: the page comes with panels and words",
          1 <= comic_values["rows"] <= 6 and 1 <= comic_values["cols"] <= 6
          and comic_values["caption"] == "It began"
          and comic_values["bubble"] == "Hello",
          (comic_values["rows"], comic_values["cols"],
           comic_values["caption"]))
    pixel_window = create_image.PixelArtStudioDialog(
        list(create_image.PALETTES) + ["Brand colours"])
    pixel_ui = pixel_window.values()
    pixel_window.close()
    check("Pixel window: a new canvas starts at 32 x 32",
          (pixel_ui["width"], pixel_ui["height"]) == (32, 32)
          and pixel_ui["palette"] == "" and pixel_ui["source"] == "picture",
          pixel_ui)
    sprite_window = create_image.SpriteSheetDialog()
    sprite_values = sprite_window.values()
    sprite_window.close()
    check("Sprite window: the cells have a size and a column count",
          sprite_values["cell_w"] == 128 and sprite_values["columns"] == 4,
          sprite_values)
    tile_window = create_image.TileSetDialog()
    tile_ui = tile_window.values()
    tile_window.close()
    check("Tile window: each tile is a file by default",
          tile_ui["each"] is True and tile_ui["tile_w"] == 16, tile_ui)
    pattern_window = create_image.PatternMakerDialog()
    pattern_ui = pattern_window.values()
    pattern_window.close()
    check("Pattern window: the chart has a width, colours and symbols",
          pattern_ui["stitches"] == 60 and pattern_ui["colours"] == 16
          and pattern_ui["symbols"] and pattern_ui["dmc"], pattern_ui)
    procedural_window = create_image.ProceduralDialog()
    procedural_ui = procedural_window.values()
    procedural_window.close()
    check("Pattern Lab window: the rule and the seed are set",
          procedural_ui["kind"] == "Truchet tiles"
          and procedural_ui["seed"] == 7
          and len(procedural_ui["colours"]) == 3, procedural_ui)
    code_window = create_codes.CodeMakerDialog()
    code_qr_ui = code_window.values()
    code_window.combo_kind.setCurrentText("EAN-13")
    code_window.edit_data.setText("590123412345")
    code_ean_ui = code_window.values()
    code_window.close()
    check("Code maker window: a QR code starts at 512 px, black on white",
          code_qr_ui["kind"] == "QR code" and code_qr_ui["size"] == 512
          and code_qr_ui["error"] == "m" and code_qr_ui["fg"] == (0, 0, 0)
          and code_qr_ui["bg"] == (255, 255, 255), code_qr_ui)
    check("Code maker window: EAN-13 shows the bar size, not the QR size",
          code_ean_ui["kind"] == "EAN-13"
          and not code_window.combo_size.isVisibleTo(code_window)
          and code_window.spin_width.isVisibleTo(code_window),
          code_ean_ui)
    code_qr = create_codes.render_qr("https://example.com", 256,
                                     (0, 0, 0), (255, 255, 255), "m")
    corner_white = bool(np.all(code_qr[:12, :12, :3] > 0.99))
    has_dark = bool(np.any(code_qr[:, :, :3] < 0.01))
    check("Code maker: a QR code is the chosen size with a clear edge",
          code_qr.shape == (256, 256, 4) and corner_white and has_dark,
          (code_qr.shape, corner_white, has_dark))
    ean_bits, ean_text = create_codes.barcode_bits("EAN-13",
                                                   "590123412345")
    check("Code maker: EAN-13 adds the check digit and the guard bars",
          ean_text == "5901234123457" and len(ean_bits) == 95
          and ean_bits.startswith("101") and ean_bits.endswith("101")
          and ean_bits[45:50] == "01010", ean_text)
    bad_check = ""
    try:
        create_codes.barcode_bits("EAN-13", "5901234123459")
    except ValueError as exc:
        bad_check = str(exc)
    check("Code maker: a wrong EAN-13 check digit is refused",
          "should be 7" in bad_check, bad_check)
    c128_bits, c128_text = create_codes.barcode_bits("Code 128",
                                                     "ORDER-2026-001")
    c39_bits, c39_text = create_codes.barcode_bits("Code 39", "hello 123")
    check("Code maker: Code 128 and Code 39 keep the text visible",
          c128_text == "ORDER-2026-001" and c39_text == "HELLO 123"
          and c128_bits.startswith("11010010000")
          and c128_bits.endswith("1100011101011")
          and (len(c39_bits) - 15) % 16 == 0,
          (c128_text, c39_text, len(c39_bits)))
    code_pic = create_codes.render_barcode("UPC-A", "03600029145", 600, 90)
    check("Code maker: a UPC-A barcode picture is wide and has white edges",
          code_pic.shape[0] > 90 and code_pic.shape[1] == 600
          and bool(np.all(code_pic[0:4, 0:4, :3] > 0.99)), code_pic.shape)
    music_window = create_audio.MusicStudioDialog()
    music_window.resize(1200, 800)
    music_window.show()
    app.processEvents()
    music_ui = music_window.spec()
    check("Music window: four tracks open without a fault",
          len(music_ui["tracks"]) == 4
          and music_ui["tracks"][0]["instrument"] == "Square lead"
          and music_ui["bpm"] == 112,
          (music_ui["bpm"], len(music_ui["tracks"])))

    def paint_cell(grid_widget, row, col, erase=False):
        cell_w = (grid_widget.width() - 54) / float(grid_widget.steps)
        cell_h = (grid_widget.height() - 6) / float(grid_widget.rows)
        grid_widget._last = None
        grid_widget._paint(QPoint(int(50 + (col + 0.5) * cell_w),
                                  int(3 + (row + 0.5) * cell_h)), erase)

    bass_ui = music_window.tracks[1]
    bass_ui["grid"].set_cells(set())
    bass_ui["octave"].setValue(3)
    bass_ui["length"].setValue(3)
    bass_ui["chord"].setCurrentIndex(3)  # Major triad
    bass_row = bass_ui["grid"].rows - 1 - 38
    paint_cell(bass_ui["grid"], bass_row, 2)
    held = music_window.spec()["tracks"][1]["notes"]
    check("Music window: a long note with a chord writes three held notes",
          held == [(2, 38, 3), (2, 42, 3), (2, 45, 3)], held)
    check("Music window: the piano roll covers the full MIDI range",
          all(track["grid"].rows == 128 and track["grid"].base == 0
              for track in music_window.tracks
              if not track["grid"].drums)
          and all(track["grid"].rows == 8 for track in music_window.tracks
                  if track["grid"].drums),
          [(track["grid"].rows, track["grid"].drums)
           for track in music_window.tracks])

    music_window.combo_preset.setCurrentText("House")
    house = music_window.spec()
    check("Music window: a preset loads its tempo and tracks",
          house["bpm"] == 124 and len(house["tracks"]) == 4
          and house["tracks"][0]["instrument"] == "Pulse lead"
          and house["tracks"][3]["instrument"] == "Electro kit"
          and sum(len(track["drums"]) for track in house["tracks"]) >= 8,
          (house["bpm"], [track["instrument"] for track in house["tracks"]]))

    music_window.check_snap.setChecked(True)
    snap_track = music_window.tracks[0]
    snap_grid = snap_track["grid"]
    allowed = set(snap_grid.allowed_rows or ())
    base = snap_grid.base
    in_scale = {(base + (snap_grid.rows - 1 - row)) % 12
                in (0, 2, 4, 5, 7, 9, 11) for row in allowed}
    snap_grid.set_cells(set())
    paint_cell(snap_grid, 8, 0)
    snapped = {row for row, _step in snap_grid.cells}
    check("Music window: key snap keeps new notes in the scale",
          len(allowed) == 75 and in_scale == {True} and bool(snapped)
          and snapped <= allowed, (len(allowed), sorted(snapped)))

    before_tracks = len(music_window.tracks)
    music_window._add_track({})
    music_window.tracks[-1]["combo"].setCurrentText("Bell")
    music_window.tracks[-1]["octave"].setValue(6)
    paint_cell(music_window.tracks[-1]["grid"], 7, 4)
    added_spec = music_window.spec()
    check("Music window: Add Track adds a track to the mix",
          len(music_window.tracks) == before_tracks + 1
          and music_window.tabs.count() == len(music_window.tracks) + 1
          and music_window.tabs.tabText(
              music_window.tabs.count() - 1) == "Music Score"
          and added_spec["tracks"][-1]["instrument"] == "Bell"
          and bool(added_spec["tracks"][-1]["notes"]),
          (before_tracks, len(added_spec["tracks"])))

    live_spec = music_window.spec()
    live_sound, live_rate = create_audio.render_song(live_spec)
    live_peak = float(np.max(np.abs(live_sound)))
    check("Music window: the spec from the window renders",
          live_sound.ndim == 2 and live_sound.shape[1] == 2
          and live_rate == 44100 and 0.01 < live_peak <= 1.0
          and bool(np.isfinite(live_sound).all()),
          (live_sound.shape, round(live_peak, 3)))
    check("Music window: the master has width, glue and a loudness aim",
          music_window.spin_width.value() == 100
          and music_window.spin_glue.value() == 0
          and music_window.combo_loud.currentText() in create_audio.LOUDNESS_TARGETS
          and music_ui["width"] == 1.0 and music_ui["glue"] == 0.0
          and music_ui["loudness"] == -14.0
          and "compress" in music_ui["tracks"][0],
          (music_ui.get("width"), music_ui.get("glue"),
           music_ui.get("loudness")))
    music_window._show_meter(live_sound, live_rate)
    check("Music window: the meter shows loudness and peak",
          "LUFS" in music_window.label_meter.text()
          and "Peak" in music_window.label_meter.text(),
          music_window.label_meter.text())
    to_editor_at = music_window.btn_tracks_to_editor.mapTo(
        music_window, QPoint(0, 0))
    loop_at = music_window.check_loop.mapTo(music_window, QPoint(0, 0))
    check("Music window: the Tracks to Audio Editor button is at the bottom right",
          music_window.btn_tracks_to_editor.isVisible()
          and "own track" in music_window.btn_tracks_to_editor.toolTip().lower()
          and music_window.btn_tracks_to_editor.isEnabled()
          and to_editor_at.x() > max(music_window.width() // 2,
                                     loop_at.x())
          and to_editor_at.y() > music_window.height() * 0.75,
          (to_editor_at.x(), to_editor_at.y(),
           music_window.width(), music_window.height()))
    music_window.spin_width.setValue(0)
    music_window.check_loop.setChecked(True)
    master_spec = music_window.spec()
    check("Music window: the master controls reach the spec",
          master_spec["width"] == 0.0 and master_spec["glue"] == 0.0
          and master_spec["loudness"] == -14.0
          and master_spec["tracks"][0]["compress"] == 0.0, master_spec["width"])
    music_window.close()

    # --- every sample name of the studio ----------------------------------
    sample_window = create_audio.MusicStudioDialog()
    sample_cells = {}
    sample_peaks = {}
    for name in create_audio.PRESET_NAMES:
        sample_window._clear_all()
        sample_window.combo_preset.setCurrentText(name)
        app.processEvents()
        sample_cells[name] = sum(len(track["grid"].cells)
                                 for track in sample_window.tracks)
        try:
            sound, sound_rate = create_audio.render_song(sample_window.spec())
        except Exception as exc:
            sample_peaks[name] = ("error", str(exc))
            continue
        sample_peaks[name] = (round(float(np.max(np.abs(sound))), 3),
                              sound.shape[1], sound_rate)
    sample_window.close()
    missing = [name for name in create_audio.PRESET_NAMES
               if sample_cells.get(name, 0) <= 0]
    check("Music studio: every sample name loads notes into the grid",
          len(create_audio.PRESET_NAMES) >= 12 and not missing,
          (len(create_audio.PRESET_NAMES), sample_cells, missing))
    weak = {name: value for name, value in sample_peaks.items()
            if not (isinstance(value[0], float) and 0.05 < value[0] <= 1.0
                    and value[1] == 2 and value[2] == 44100)}
    check("Music studio: every sample name renders a non-silent sound",
          not weak, (weak, sample_peaks))

    # A new sample must not keep the tracks that only the old sample used.
    old_window = create_audio.MusicStudioDialog()
    old_window.combo_preset.setCurrentText("Rock")
    rock_tracks = len(old_window.tracks)
    old_window.combo_preset.setCurrentText("Chill")
    old_left = [len(track["grid"].cells) for track in old_window.tracks[4:]]
    old_window._apply_spec({"bpm": 120, "bars": 1, "drums": [], "tracks": [
        {"instrument": "Grand Piano", "octave": 4, "gain": 0.6,
         "notes": [(0, 60, 2)]}]})
    single_left = [len(track["grid"].cells) for track in old_window.tracks[1:]]
    old_window.close()
    check("Music studio: a new sample clears the tracks it does not use",
          rock_tracks == 5 and old_left == [0]
          and single_left == [0, 0, 0, 0],
          (rock_tracks, old_left, single_left))

    # --- chords, bass, key check, swing, drums and arrangement ------------
    tool_window = create_audio.MusicStudioDialog()
    tool_window.spin_bars.setValue(4)
    loop_names = tool_window.add_loop("I V vi IV", 0, "Major")
    tool_window.update_chord_names()
    tool_window.combo_key.setCurrentText("C")
    tool_window.combo_scale.setCurrentText("Major")
    letter_loop = tool_window.combo_loop.currentText()
    letter_buttons = [button.text() for button in tool_window._chord_buttons]
    tool_window.combo_style.setCurrentText("Numbers")
    number_loop = tool_window.combo_loop.currentText()
    number_buttons = [button.text() for button in tool_window._chord_buttons]
    tool_window.combo_style.setCurrentText("Roman numerals")
    roman_loop = tool_window.combo_loop.currentText()
    tool_window.combo_style.setCurrentText("Letters")
    check("Music studio: chords read as letters, numbers or Roman numerals",
          (letter_loop, number_loop, roman_loop) == ("C G Am F", "1 5 6m 4",
                                                     "I V vi IV")
          and letter_buttons == ["C", "Dm", "Em", "F", "G", "Am", "B°"]
          and number_buttons == ["1", "2m", "3m", "4", "5", "6m", "7°"],
          (letter_loop, number_loop, roman_loop, number_buttons))
    tool_window.combo_key.setCurrentText("G")
    g_loop = tool_window.combo_loop.currentText()
    tool_window.combo_key.setCurrentText("C")
    check("Music studio: the letter names in the loop follow the key",
          g_loop == "G D Em C"
          and create_audio.chord_name_style() == "letters", g_loop)
    check("Music studio: a loop can be asked for by its letter names",
          tool_window.add_loop("C G Am F") == ["C", "G", "Am", "F"]
          and tool_window.add_loop("not a loop") == ["C", "G", "Am", "F"],
          tool_window._loop_name_for("C G Am F"))
    check("Music studio: a chord loop fills the bars in the key",
          loop_names == ["C", "G", "Am", "F"]
          and tool_window.label_chords.text().startswith(
              "Chords over the bars:")
          and "Am" in tool_window.label_chords.text(),
          (loop_names, tool_window.label_chords.text()))
    blues = create_audio.loop_chords(
        "12-bar blues", 2, create_audio.SCALES["Major"], 12)
    check("Music studio: the 12-bar blues loop works in any key",
          len(blues) == 12 and blues[0][2] == "D7" and blues[4][2] == "G7"
          and blues[8][2] == "A7" and blues[9][2] == "G7"
          and blues[11][2] == "A7", [name for _pc, _iv, name in blues])
    tool_window.combo_key.setCurrentIndex(9)
    tool_window.combo_scale.setCurrentText("Minor")
    tool_window.combo_style.setCurrentText("Roman numerals")
    minor_roman = [b.text() for b in tool_window._chord_buttons]
    tool_window.combo_style.setCurrentText("Letters")
    minor_letters = [b.text() for b in tool_window._chord_buttons]
    check("Music studio: the chord buttons follow the key and the mode",
          minor_roman == ["i", "ii°", "III", "iv", "v", "VI", "VII"]
          and minor_letters == ["Am", "B°", "C", "Dm", "Em", "F", "G"],
          (minor_roman, minor_letters))
    tool_window.combo_key.setCurrentIndex(0)
    tool_window.combo_scale.setCurrentText("Major")
    tool_window.add_loop("I V vi IV", 0, "Major")
    lock_notes = tool_window.bass_lock()
    lock_lows = [n[1] for n in lock_notes if n[0] % 8 == 0]
    check("Music studio: Bass Lock puts each chord root on beat 1",
          lock_lows == [36, 43, 45, 41]
          and all(n[0] % 8 in (0, 4) for n in lock_notes),
          [(n[0], n[1]) for n in lock_notes])
    walk = tool_window.walking_bass()
    walk_bar = [n[1] for n in walk[:4]]
    check("Music studio: Walking Bass writes root, third, fifth and a step",
          len(walk) == 16 and walk_bar[:3] == [36, 40, 43]
          and all(0 <= n[1] <= 127 for n in walk), walk_bar)
    lead = tool_window.tracks[0]
    tool_window.tabs.setCurrentIndex(0)
    tool_window._write_notes(lead, [(0, 76, 1), (2, 79, 1)])
    lead_grid = lead["grid"]
    bad_cells = set(lead_grid.cells)
    bad_cells.add((lead_grid.rows - 1 - 61, 0))
    lead_grid.set_cells(bad_cells)
    issues = tool_window.check_key()
    check("Music studio: Check Key lists the note out of the key",
          any(61 == issue["midi"] and issue["reason"] == "out of key"
              for _track, items in issues for issue in items),
          [(t["combo"].currentText(),
            [(i["midi"], i["reason"]) for i in items])
           for t, items in issues])
    fixed = tool_window.check_key(fix=True)
    left = {n[1] for n in create_audio.cells_to_notes(
        lead_grid.cells, lead_grid.base, lead_grid.rows)}
    check("Music studio: Check Key moves the note to the nearest chord tone",
          fixed >= 1 and 61 not in left, (fixed, sorted(left)))
    chords_track = next(t for t in tool_window.tracks
                        if t["name"] == "Chords")
    chords_track["grid"].set_cells(set())
    tool_window._write_notes(lead, [(0, 76, 1), (2, 79, 1), (8, 74, 1),
                                    (10, 79, 1), (16, 72, 1), (18, 76, 1),
                                    (24, 77, 1), (26, 81, 1)])
    harmony = tool_window.harmonise()
    bar_one = {n[1] % 12 for n in harmony or [] if n[0] == 0}
    bar_four = {n[1] % 12 for n in harmony or [] if n[0] == 24}
    check("Music studio: Harmonise adds smooth chords under the melody",
          bool(harmony) and bar_one == {0, 4, 7}
          and bar_four == {2, 5, 9}
          and all(n[1] % 12 in {0, 2, 4, 5, 7, 9, 11} for n in harmony),
          (sorted(bar_one), sorted(bar_four)))
    check("Music studio: the five drum styles are there",
          set(create_audio.DRUM_STYLES) == {"Four on the floor", "Backbeat",
                                            "One-drop", "Boom-bap",
                                            "Swing ride"})
    hits = tool_window.fill_drums("One-drop")
    kicks = [step for step, piece in hits if piece == 0]
    check("Music studio: a drum style fills the drum track",
          len(hits) == 16 and kicks == [4, 12, 20, 28], kicks)
    tool_window.combo_swing_name.setCurrentText("Triplet 66/33")
    triplet = tool_window.spin_swing.value()
    tool_window.combo_swing_name.setCurrentText("Light 55/45")
    light = tool_window.spin_swing.value()
    tool_window.combo_swing_name.setCurrentText("Straight")
    straight = tool_window.spin_swing.value()
    check("Music studio: the named swing feels set the swing amount",
          (straight, light, triplet) == (0, 20, 64),
          (straight, light, triplet))
    drums_track = next(t for t in tool_window.tracks if t["grid"].drums)
    tool_window.fill_drums("Backbeat")
    drums_before = len(drums_track["grid"].cells)
    repeated = tool_window.repeat_bars()
    check("Music studio: Repeat Bars doubles the bars and the notes",
          repeated and tool_window.spin_bars.value() == 8
          and len(drums_track["grid"].cells) == drums_before * 2,
          (tool_window.spin_bars.value(),
           len(drums_track["grid"].cells)))
    added_fill = tool_window.add_fill()
    check("Music studio: Add Fill puts hits on the last bar",
          len(added_fill) == 4
          and all(step >= 7 * 8 for step, _piece in added_fill),
          added_fill)
    removed = tool_window.build_drop()
    middle = [step for _row, step in drums_track["grid"].cells
              if 1 <= step // 8 <= 6]
    check("Music studio: Build and Drop takes the drums out of the middle",
          removed > 0 and not middle, removed)
    layer_text = " | ".join(tool_window.layer_map())
    check("Music studio: the layer map names the layers",
          all(word in layer_text for word in ("Lead:", "Bass:",
                                             "Chords:", "Drums:")),
          layer_text)
    tool_window.combo_key.setCurrentIndex(2)
    tool_window.combo_scale.setCurrentText("Minor")
    tool_window.spin_bars.setValue(2)
    tool_window._surprise()
    surprise_spec = tool_window.spec()
    melody_notes = surprise_spec["tracks"][0]["notes"]
    surprise_chords = tool_window.chord_dicts()
    key_pcs = {(2 + step) % 12 for step in create_audio.SCALES["Minor"]}
    strong_ok = all(
        (note[1] % 12) in (surprise_chords[note[0] // 8]["pcs"]
                           if surprise_chords[note[0] // 8] else key_pcs)
        for note in melody_notes if note[0] % 2 == 0)
    check("Music studio: Surprise lands on chord tones in the key and mode",
          bool(melody_notes) and strong_ok
          and all(note[1] % 12 in key_pcs for note in melody_notes)
          and all(chord is not None and chord["root"] in
                  {(2 + r) % 12 for r in (0, 2, 3, 5, 7, 8, 10)}
                  for chord in surprise_chords),
          (len(melody_notes),
           [c["name"] if c else None for c in surprise_chords]))
    tool_window.close()

    # --- the Music Studio window: every control is inside and none overlap --
    layout_window = create_audio.MusicStudioDialog()
    layout_window.show()
    app.processEvents()
    window_rect = layout_window.rect()
    new_widgets = [layout_window.combo_loop, layout_window.label_chords,
                   layout_window.combo_swing_name,
                   layout_window.btn_bass_lock, layout_window.btn_bass_walk,
                   layout_window.btn_harmonise, layout_window.btn_check,
                   layout_window.combo_drum_style, layout_window.btn_repeat,
                   layout_window.btn_fill, layout_window.btn_build,
                   layout_window.btn_layers, layout_window.check_snap]
    new_widgets += list(layout_window._chord_buttons)
    clipped = []
    for widget in new_widgets:
        point = widget.mapTo(layout_window, QPoint(0, 0))
        box = QRect(point.x(), point.y(), widget.width(), widget.height())
        if not (widget.isVisible() and box.width() > 20 and box.height() > 8
                and window_rect.contains(box)):
            clipped.append((getattr(widget, "text", lambda: "")(),
                            box.x(), box.y(), box.x() + box.width(),
                            box.y() + box.height()))
    controls = []
    for kind in (create_audio.QPushButton, create_audio.QComboBox,
                 create_audio.QSpinBox, create_audio.QCheckBox):
        for widget in layout_window.findChildren(kind):
            if widget.isVisible():
                point = widget.mapTo(layout_window, QPoint(0, 0))
                controls.append((widget, QRect(point.x(), point.y(),
                                               widget.width(), widget.height())))
    overlaps = []
    cut_off = []
    for index, (first, one) in enumerate(controls):
        if not window_rect.contains(one):
            cut_off.append(getattr(first, "text", lambda: "")())
        for second, two in controls[index + 1:]:
            if one.intersects(two):
                overlaps.append((getattr(first, "text", lambda: "")(),
                                 getattr(second, "text", lambda: "")()))
    check("Music studio: the window shows every control and none overlap",
          not clipped and not overlaps and not cut_off
          and len(layout_window._chord_buttons) == 7
          and layout_window.width() >= 960
          and layout_window.height() >= 660,
          (clipped[:4], overlaps[:4], cut_off[:4],
           layout_window.width(), layout_window.height()))
    box_titles = [box.title() for box in
                  layout_window.findChildren(create_audio.QGroupBox)
                  if box.isVisible()]
    tab_top = layout_window.tabs.mapTo(layout_window, QPoint(0, 0)).y()
    check("Music studio: the controls sit in four boxes above a tall grid",
          all(title in box_titles for title in
              ("SONG", "MIX && MASTER", "SAMPLE && FILES",
               "CHORDS && TOOLS"))
          and tab_top < layout_window.height() * 0.45,
          (box_titles, tab_top, layout_window.height()))
    rolls = []
    for index in range(len(layout_window.tracks)):
        layout_window.tabs.setCurrentIndex(index)
        app.processEvents()
        track = layout_window.tracks[index]
        rolls.append((track["grid"].width(),
                      track["scroll"].viewport().width(),
                      track["grid"].minimumWidth()))
    music = layout_window
    music.spin_bars.setValue(8)
    app.processEvents()
    track = music.tracks[music.tabs.currentIndex()]
    wide = (track["grid"].width(), track["scroll"].viewport().width(),
            track["grid"].minimumWidth(),
            track["scroll"].horizontalScrollBar().maximum())
    music.spin_bars.setValue(1)
    app.processEvents()
    narrow = (track["grid"].width(), track["scroll"].viewport().width(),
              track["grid"].minimumWidth(),
              track["scroll"].horizontalScrollBar().maximum())
    check("Music studio: the window opens taller and wider and the roll fills it",
          music.width() >= 1100 and music.height() >= 720
          and all(width == max(minimum, view)
                  for width, view, minimum in rolls)
          and wide[0] == max(wide[2], wide[1]) and wide[3] > 0
          and narrow[0] == narrow[1] and narrow[2] < narrow[0]
          and narrow[3] == 0,
          (music.width(), music.height(), rolls, wide, narrow))
    music.close()

    # --- MIDI, MusicXML, SFZ, tracker, song project, stems ----------------
    midi_path = os.path.join(TMP, "import.mid")
    create_audio.write_midi(midi_path, create_audio.demo_song())
    midi_spec = audio_formats.read_midi_spec(midi_path)
    midi_window = create_audio.MusicStudioDialog()
    midi_window._apply_spec(midi_spec)
    midi_notes = midi_window.spec()["tracks"][0]["notes"]
    check("Music window: a MIDI file fills the grid",
          abs(midi_spec["bpm"] - 112) < 1 and len(midi_spec["tracks"]) == 4
          and any(note[1] == 72 and note[0] == 0 for note in midi_notes),
          (midi_spec["bpm"], len(midi_spec["tracks"]), midi_notes[:3]))
    midi_window.close()
    xml_path = os.path.join(TMP, "notes.musicxml")
    with open(xml_path, "w", encoding="utf-8") as handle:
        handle.write(
            '<?xml version="1.0"?><score-partwise><part-list><score-part '
            'id="P1"><part-name>Piano</part-name></score-part></part-list>'
            '<part id="P1"><measure number="1"><attributes><divisions>2'
            '</divisions></attributes><note><pitch><step>C</step><octave>4'
            '</octave></pitch><duration>2</duration></note><sound tempo="100"/>'
            '</measure></part></score-partwise>')
    xml_spec = audio_formats.read_musicxml_spec(xml_path)
    check("MusicXML: the tempo and the note are read",
          abs(xml_spec["bpm"] - 100) < 1
          and xml_spec["tracks"][0]["notes"][0][:3] == (0, 60, 2),
          (xml_spec["bpm"], xml_spec["tracks"][0]["notes"]))
    sample_path = os.path.join(TMP, "sfz_tone.wav")
    tone = (np.sin(2 * np.pi * 440 * np.arange(4410) / 44100.0) * 0.4)
    audio_formats.write_pcm_wav(sample_path, tone, 44100, bit_depth=16)
    sfz_path = os.path.join(TMP, "test.sfz")
    with open(sfz_path, "w", encoding="utf-8") as handle:
        handle.write("<region> sample=sfz_tone.wav key=60 pitch_keycenter=60 "
                     "loop_mode=loop_continuous loop_start=0 loop_end=4000\n")
    bank_label, _bank = create_audio.load_sample_bank(sfz_path)
    bank_audio, _rate = create_audio.render_song({
        "bpm": 100, "bars": 1, "master": 0.9, "reverb": 0.0, "delay": 0.0,
        "tracks": [{"instrument": bank_label, "octave": 5, "gain": 0.5,
                     "pan": 0.0, "tone": 1.0, "reverb": 0.0, "delay": 0.0,
                     "notes": [(0, 60, 2)], "drums": []}]})
    check("Music window: an SFZ instrument plays its sample",
          bank_label.startswith("SFZ:") and bank_label in create_audio.SAMPLE_BANKS
          and float(np.max(np.abs(bank_audio))) > 0.01,
          (bank_label, float(np.max(np.abs(bank_audio)))))
    mod_path = make_mod_file(os.path.join(TMP, "tiny.mod"))
    mod_audio, mod_rate = audio_formats.read_tracker(mod_path)
    check("Audio: a tracker module is rendered",
          mod_audio.shape[1] == 2 and mod_rate == 44100
          and float(np.max(np.abs(mod_audio))) > 0.1,
          (mod_audio.shape, float(np.max(np.abs(mod_audio)))))
    song_path = os.path.join(TMP, "song.omms")
    create_audio.save_song(song_path, create_audio.demo_song(), "Demo")
    loaded_song = create_audio.load_song(song_path)
    check("Music window: the song file keeps the tracks and the notes",
          os.path.isfile(song_path) and len(loaded_song["tracks"]) == 4
          and loaded_song["tracks"][0]["notes"][0][:3] == (0, 72, 1),
          loaded_song["tracks"][0]["notes"][:2])
    score_window = create_audio.MusicStudioDialog()
    score_window._apply_spec(create_audio.demo_song())
    app.processEvents()
    score_spec_out = score_window.spec()
    score_names = [track["name"] for track in score_window.tracks]
    score_parts = create_audio.score_parts(score_spec_out, score_names)
    score_page = create_audio.score_layout(score_spec_out, 1200, score_names)
    score_picture = create_audio.score_image(score_spec_out, 1200, score_names)
    ink_pixels = 0
    for sample_y in range(0, score_picture.height(), 12):
        for sample_x in range(0, score_picture.width(), 12):
            colour = score_picture.pixelColor(sample_x, sample_y)
            if (abs(colour.red() - 251) > 20
                    or abs(colour.green() - 250) > 20
                    or abs(colour.blue() - 245) > 20):
                ink_pixels += 1
    check("Music score: every track is on a staff with its notes",
          len(score_parts) == 4
          and [part["clef"] for part in score_parts] ==
          ["treble", "bass", "treble", "percussion"]
          and len(score_page["systems"]) == 4
          and all(len(system["notes"]) > 0
                  for system in score_page["systems"])
          and score_picture.width() == 1200
          and score_picture.height() > 250 and ink_pixels > 80,
          (len(score_parts), [part["clef"] for part in score_parts],
           len(score_page["systems"]), score_picture.height(), ink_pixels))
    score_xml_path = os.path.join(TMP, "score.musicxml")
    audio_formats.write_musicxml(score_xml_path, score_spec_out)
    score_read = audio_formats.read_musicxml_spec(score_xml_path)
    check("Music score: the MusicXML keeps the tempo and the notes",
          os.path.getsize(score_xml_path) > 400
          and abs(score_read["bpm"] - 112) < 1
          and len(score_read["tracks"]) == 3
          and any(note[:3] == (0, 72, 1)
                  for note in score_read["tracks"][0]["notes"])
          and any(note[:3] == (0, 36, 2)
                  for note in score_read["tracks"][1]["notes"]),
          (score_read["bpm"],
           [len(track["notes"]) for track in score_read["tracks"]]))
    score_window.show()
    app.processEvents()
    score_tabs_before = [score_window.tabs.tabText(index)
                         for index in range(score_window.tabs.count())]
    score_window.tabs.setCurrentIndex(score_window.tabs.count() - 1)
    app.processEvents()
    score_page = score_window.score_page
    score_window.spin_bpm.setValue(90)
    score_window.spin_bars.setValue(8)
    app.processEvents()
    score_png_path = os.path.join(TMP, "score.png")
    score_page.save_png(score_png_path)
    score_after_edit = score_page.view._layout
    extra_track = score_window._add_track({})
    app.processEvents()
    score_tabs_after = [score_window.tabs.tabText(index)
                        for index in range(score_window.tabs.count())]
    check("Music studio: Music Score is one of the window tabs",
          score_tabs_before == ["Lead", "Bass", "Chords", "Drums",
                                "Music Score"]
          and score_tabs_after == ["Lead", "Bass", "Chords", "Drums",
                                   "Track 5", "Music Score"]
          and extra_track is not None
          and score_window.tabs.currentWidget() is score_page
          and score_page.save_png_button.isVisible()
          and score_page.save_xml_button.isVisible()
          and not hasattr(score_window, "btn_score")
          and score_after_edit is not None
          and score_after_edit["bars"] == 8
          and "90 BPM" in score_after_edit["info"]
          and len(score_after_edit["systems"]) == 8
          and score_page.view._layout is not None
          and score_page.view._layout["bars"] == 8
          and os.path.isfile(score_png_path)
          and os.path.getsize(score_png_path) > 2000,
          (score_tabs_before, score_tabs_after,
           score_after_edit["info"] if score_after_edit else None))
    score_window.close()

    # --- Music Score options: time signature, clef, title and more ---------
    option_spec = create_audio.demo_song()
    option_spec["key"] = "G"
    option_spec["scale"] = "Major"
    option_names = ["Lead", "Bass", "Chords", "Drums"]
    waltz = {"time": "3/4", "title": "Waltz in G",
             "composer": "Ada Lovelace", "clef": "bass", "transpose": 2,
             "per_row": 2, "note_names": True, "bar_numbers": True,
             "key_sig": True}
    plain_layout = create_audio.score_layout(create_audio.demo_song(), 1200,
                                             option_names)
    waltz_layout = create_audio.score_layout(option_spec, 1200,
                                             option_names, options=waltz)
    base_parts = create_audio.score_parts(option_spec, option_names)
    transposed_ok = all(
        [midi for _step, midi, _length in part["notes"]] ==
        [min(127, midi + 2) for _step, midi, _length in base["notes"]]
        for part, base in zip(
            [part for part in waltz_layout["parts"]
             if part["kind"] == "pitched"], base_parts))
    check("Music score: time signature, title, composer, clef and transpose work",
          plain_layout["bars"] == 2 and waltz_layout["bars"] == 3
          and "4/4 time" in plain_layout["info"]
          and "3/4 time" in waltz_layout["info"]
          and waltz_layout["title"] == "Waltz in G"
          and waltz_layout["composer"] == "Ada Lovelace"
          and waltz_layout["steps"] == 6
          and waltz_layout["options"]["fifths"] == 1
          and [part["clef"] for part in waltz_layout["parts"]] ==
          ["bass", "bass", "bass", "percussion"]
          and transposed_ok
          and len(waltz_layout["systems"]) == 8
          and waltz_layout["key_span"] > 0
          and plain_layout["key_span"] == 0,
          (plain_layout["bars"], waltz_layout["bars"], waltz_layout["info"],
           [part["clef"] for part in waltz_layout["parts"]],
           len(waltz_layout["systems"])))
    waltz_png = os.path.join(TMP, "score_waltz.png")
    waltz_picture = create_audio.score_image(option_spec, 1200,
                                             option_names, options=waltz)
    waltz_picture.save(waltz_png)
    waltz_xml_path = os.path.join(TMP, "waltz.musicxml")
    audio_formats.write_musicxml(waltz_xml_path, option_spec, options=waltz)
    with open(waltz_xml_path, encoding="utf-8") as handle:
        waltz_xml = handle.read()
    waltz_read = audio_formats.read_musicxml_spec(waltz_xml_path)
    check("Music score: options reach the picture and the MusicXML file",
          waltz_picture.width() == 1200 and waltz_picture.height() > 300
          and os.path.getsize(waltz_png) > 2000
          and "<work-title>Waltz in G</work-title>" in waltz_xml
          and '<creator type="composer">Ada Lovelace</creator>' in waltz_xml
          and "<beats>3</beats><beat-type>4</beat-type>" in waltz_xml
          and "<fifths>1</fifths>" in waltz_xml
          and "<sign>F</sign>" in waltz_xml
          and abs(waltz_read["bpm"] - 112) < 1
          and len(waltz_read["tracks"]) == 3,
          (waltz_picture.size(), os.path.getsize(waltz_png),
           len(waltz_read["tracks"])))
    score_pdf_path = os.path.join(TMP, "score.pdf")
    option_window = create_audio.MusicStudioDialog()
    option_window._apply_spec(create_audio.demo_song())
    option_window.show()
    app.processEvents()
    option_window.tabs.setCurrentIndex(option_window.tabs.count() - 1)
    app.processEvents()
    option_page = option_window.score_page
    option_page.combo_time.setCurrentText("3/4")
    option_page.combo_bars_row.setCurrentIndex(
        option_page.combo_bars_row.findText("2 bars"))
    option_page.edit_title.setText("Bells and Whistles")
    option_page.edit_composer.setText("A. Tester")
    option_page.combo_clef.setCurrentIndex(
        option_page.combo_clef.findData("bass"))
    option_page.spin_transpose.setValue(1)
    option_page.check_note_names.setChecked(True)
    app.processEvents()
    option_layout = option_page.view._layout
    option_page.save_pdf(score_pdf_path)
    with open(score_pdf_path, "rb") as handle:
        score_pdf_bytes = handle.read()
    check("Music score: the page options redraw the score and save a PDF",
          option_layout["title"] == "Bells and Whistles"
          and option_layout["composer"] == "A. Tester"
          and option_layout["bars"] == 3
          and "3/4 time" in option_layout["info"]
          and option_layout["steps"] == 6
          and option_layout["parts"][0]["clef"] == "bass"
          and option_layout["per_row"] == 2
          and option_layout["options"]["note_names"]
          and option_layout["options"]["transpose"] == 1
          and option_page.save_pdf_button.isVisible()
          and score_pdf_bytes[:5] == b"%PDF-"
          and len(score_pdf_bytes) > 5000,
          (option_layout["title"], option_layout["bars"],
           option_layout["info"], len(score_pdf_bytes)))
    tall_bars = 8
    tall_notes = ([(step, 36, 2) for step in range(0, tall_bars * 8, 8)]
                  + [(step, 96, 2) for step in range(0, tall_bars * 8, 8)])
    tall_spec = {"bpm": 120, "bars": tall_bars,
                 "tracks": [{"name": "Wide", "instrument": "Square lead",
                             "notes": list(tall_notes), "drums": []}
                            for _index in range(3)]}
    tall_pdf = os.path.join(TMP, "score_tall.pdf")
    create_audio.write_score_pdf(tall_pdf, tall_spec,
                                 ["One", "Two", "Three"],
                                 options={"per_row": 2})
    with open(tall_pdf, "rb") as handle:
        tall_bytes = handle.read()
    page_count = (tall_bytes.count(b"/Type /Page")
                  - tall_bytes.count(b"/Type /Pages"))
    check("Music score: a long score makes a PDF with more than one page",
          tall_bytes[:5] == b"%PDF-" and page_count >= 2, page_count)
    option_window.close()

    stem_paths = create_audio.render_stems(
        create_audio.demo_song(), os.path.join(TMP, "music_stems"))
    check("Music window: Export Stems writes one file for each track",
          len(stem_paths) == 4
          and all(os.path.getsize(path) > 44 for path in stem_paths),
          [os.path.basename(path) for path in stem_paths])
    stem_labels = ["Lead (Square lead)", "Bass (Saw bass)",
                   "Chords (Warm pad)", "Drums (Noise drums)"]
    track_audio = create_audio.render_track_audio(
        create_audio.demo_song(), 44100, stem_labels)
    track_peaks = [round(float(np.max(np.abs(data))), 3)
                   for _label, data, _rate in track_audio]
    check("Music window: each track makes its own dry sound",
          len(track_audio) == 4
          and [label for label, _data, _rate in track_audio] == stem_labels
          and all(data.ndim == 2 and data.shape[1] == 2
                  and rate == 44100 and 0.01 < peak <= 1.0
                  for (_label, data, rate), peak
                  in zip(track_audio, track_peaks))
          and not np.array_equal(track_audio[0][1], track_audio[1][1]),
          track_peaks)

    # --- the track and clip session ---------------------------------------
    clip_path = os.path.join(TMP, "clip.wav")
    audio_formats.write_pcm_wav(
        clip_path, np.ones((4410, 1), np.float32) * 0.2, 44100, bit_depth=16)
    session = audio_formats.AudioSession(44100)
    voice = session.add_track("Voice")
    voice.clips.append(audio_formats.AudioClip(clip_path, 0.0, 0.0, 0.2))
    music = session.add_track("Music", 0.8)
    music.clips.append(audio_formats.AudioClip(clip_path, 0.1, 0.0, 0.2))
    session_mix, session_rate = session.render()
    check("Session: two tracks with clips make one mix",
          session_mix.shape[1] == 2 and session_rate == 44100
          and abs(len(session_mix) - int(0.3 * 44100)) < 200
          and float(np.max(np.abs(session_mix))) > 0.1,
          (session_mix.shape, float(np.max(np.abs(session_mix)))))
    project_path = os.path.join(TMP, "session.ompa")
    session.save(project_path)
    reopened = audio_formats.AudioSession.load(project_path)
    check("Session: the project file keeps the tracks and the clips",
          os.path.isfile(project_path) and len(reopened.tracks) == 2
          and len(reopened.tracks[1].clips) == 1
          and reopened.tracks[1].clips[0].source == clip_path,
          [track.name for track in reopened.tracks])
    session_stems = session.stems(os.path.join(TMP, "session_stems"))
    check("Session: Export Stems writes one file for each track",
          len(session_stems) == 2
          and all(os.path.getsize(path) > 44 for path in session_stems),
          [os.path.basename(path) for path in session_stems])
    session_window = audio_dialogs.SessionDialog()
    session_window.session = session
    session_window._fill()
    session_window.show()
    app.processEvents()
    timeline = session_window.timeline
    check("Session window: the time line draws the clips",
          len(timeline.tracks) == 2
          and sum(len(track["clips"]) for track in timeline.tracks) == 2
          and timeline.span_seconds() >= 8.0
          and len(timeline._clip_rects()) == 2,
          (len(timeline.tracks), len(timeline._clip_rects())))
    def drag_on_timeline(x, y, dx):
        def glob(px):
            return QPointF(timeline.mapToGlobal(QPoint(int(px), int(y))))
        QApplication.sendEvent(timeline, QMouseEvent(
            QEvent.Type.MouseButtonPress, QPointF(x, y), glob(x),
            Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier))
        QApplication.sendEvent(timeline, QMouseEvent(
            QEvent.Type.MouseMove, QPointF(x + dx, y), glob(x + dx),
            Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier))
        QApplication.sendEvent(timeline, QMouseEvent(
            QEvent.Type.MouseButtonRelease, QPointF(x + dx, y), glob(x + dx),
            Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier))
        app.processEvents()

    clip_row, clip_rect = timeline._clip_rects()[0]
    start_x, start_y = clip_rect.center().x(), clip_rect.center().y()
    before_start = float(session_window.table_clips.item(clip_row, 2).text())
    drag_on_timeline(start_x, start_y, 60)
    after_start = float(session_window.table_clips.item(clip_row, 2).text())
    moved_start = timeline.tracks[0]["clips"][0]["start"]
    check("Session window: a dragged clip moves in time",
          after_start > before_start + 0.1
          and abs(after_start - moved_start) < 0.02,
          (before_start, after_start, moved_start))
    edge_row, edge_rect = timeline._clip_rects()[0]
    right_before = float(session_window.table_clips.item(edge_row, 3).text())
    right_start_before = float(session_window.table_clips.item(edge_row, 2).text())
    drag_on_timeline(edge_rect.right() - 3, edge_rect.center().y(), 40)
    right_after = float(session_window.table_clips.item(edge_row, 3).text())
    right_start_after = float(session_window.table_clips.item(edge_row, 2).text())
    drawn_length = timeline.tracks[0]["clips"][0]["length"]
    check("Session window: the right edge changes the length",
          right_after > right_before + 0.1
          and abs(right_start_after - right_start_before) < 0.001
          and abs(right_after - drawn_length) < 0.02,
          (right_before, right_after, right_start_before, right_start_after,
           drawn_length))
    edge_row, edge_rect = timeline._clip_rects()[0]
    left_start_before = float(session_window.table_clips.item(edge_row, 2).text())
    left_length_before = float(session_window.table_clips.item(edge_row, 3).text())
    left_end_before = left_start_before + left_length_before
    drag_on_timeline(edge_rect.left() + 3, edge_rect.center().y(), 20)
    left_start_after = float(session_window.table_clips.item(edge_row, 2).text())
    left_length_after = float(session_window.table_clips.item(edge_row, 3).text())
    left_offset = float(session_window.table_clips.item(edge_row, 3)
                        .data(Qt.ItemDataRole.UserRole) or 0.0)
    left_end_after = left_start_after + left_length_after
    check("Session window: the left edge trims the start of the sound",
          left_start_after > left_start_before + 0.05
          and left_offset > 0.01
          and abs(left_end_after - left_end_before) < 0.06
          and abs(left_length_after -
                  timeline.tracks[0]["clips"][0]["length"]) < 0.02,
          (left_start_before, left_start_after, left_length_before,
           left_length_after, left_offset, left_end_after))
    edge_row, edge_rect = timeline._clip_rects()[0]
    drag_on_timeline(edge_rect.left() + 3, edge_rect.center().y(), -10)
    undo_start = float(session_window.table_clips.item(edge_row, 2).text())
    undo_length = float(session_window.table_clips.item(edge_row, 3).text())
    undo_offset = float(session_window.table_clips.item(edge_row, 3)
                        .data(Qt.ItemDataRole.UserRole) or 0.0)
    check("Session window: dragging the edge back undoes only that part",
          undo_start < left_start_after - 0.05
          and undo_offset < left_offset - 0.05
          and abs((undo_start + undo_length) - left_end_after) < 0.06,
          (left_start_after, undo_start, left_offset, undo_offset,
           left_end_after, undo_start + undo_length))
    edge_row, edge_rect = timeline._clip_rects()[0]
    drag_on_timeline(edge_rect.right() - 3, edge_rect.center().y(), -40)
    narrow_length = float(session_window.table_clips.item(edge_row, 3).text())
    narrow_start = float(session_window.table_clips.item(edge_row, 2).text())
    edge_row, edge_rect = timeline._clip_rects()[0]
    narrow_width = edge_rect.width()
    drag_on_timeline(edge_rect.right() - 3, edge_rect.center().y(), 20)
    grown_length = float(session_window.table_clips.item(edge_row, 3).text())
    grown_start = float(session_window.table_clips.item(edge_row, 2).text())
    check("Session window: a narrow clip still has a usable edge",
          narrow_length <= 0.2 and narrow_width < 22
          and grown_length > narrow_length + 0.1
          and abs(grown_start - narrow_start) < 0.001,
          (narrow_length, narrow_width, grown_length, narrow_start,
           grown_start))
    rename_item = session_window.table_tracks.item(0, 0)
    old_track_name = rename_item.text()
    rename_item.setText("Narrator")
    app.processEvents()
    renamed = session_window._session_from_tables()
    renamed_names = [track.name for track in renamed.tracks]
    timeline_names = [track["name"] for track in timeline.tracks]
    renamed_clip_track = session_window.table_clips.item(clip_row, 0).text()
    check("Session window: a renamed track keeps its clips",
          old_track_name != "Narrator"
          and renamed_clip_track == "Narrator"
          and renamed_names[:2] == ["Narrator", "Music"]
          and [len(track.clips) for track in renamed.tracks] == [1, 1]
          and "Narrator" in timeline_names
          and sum(len(track["clips"]) for track in timeline.tracks) == 2,
          (renamed_clip_track, renamed_names, timeline_names,
           [len(track.clips) for track in renamed.tracks]))
    session_window.accept()
    check("Session window: Open the Mix renders the tracks",
          session_window.sound is not None
          and session_window.sound.shape[1] == 2
          and session_window.table_tracks.rowCount() == 2
          and session_window.table_clips.rowCount() == 2,
          (session_window.table_tracks.rowCount(),
           session_window.table_clips.rowCount()))
    session_window.close()

    # --- publish and the new save types -----------------------------------
    publish_window = audio_dialogs.PublishAudioDialog(
        playhead=1.5, chapters=[(0.0, "Intro")], title="Episode 2")
    publish_window.edit_artist.setText("The Studio")
    publish_window.combo_format.setCurrentText("M4B audiobook")
    publish_window._add_here()
    publish_values = publish_window.values()
    check("Publish window: tags, chapters and an M4B file",
          publish_values["kind"] == "m4b"
          and publish_values["path"].endswith(".m4b")
          and publish_values["chapters"][0] == (0.0, "Intro")
          and len(publish_values["chapters"]) == 2,
          (publish_values["kind"], publish_values["chapters"]))
    publish_window.close()
    labels = {label for label, _ext in omp.AUDIO_SAVE_TYPES}
    check("Audio: Save As offers the new types",
          {"WAV 32-bit float", "Opus", "M4A (ALAC)", "AIFF", "WMA",
           "AC3", "CAF", "WavPack", "M4B audiobook"} <= labels,
          sorted(labels))
    float_path = os.path.join(TMP, "float.wav")
    omp.export_audio_file(float_path, np.ones((1000, 1), np.float32) * 0.1,
                          44100, kind="float", bit_depth=32)
    float_back, _float_rate = audio_formats._basic_read(float_path)
    check("Audio: a 32-bit float WAV is written and read",
          float_back.shape[0] == 1000
          and abs(float(float_back[0, 0]) - 0.1) < 0.001,
          float_back.shape)
    feed_path = os.path.join(TMP, "feed.xml")
    audio_formats.write_podcast_rss(
        feed_path, {"title": "Show", "link": "https://example.test",
                    "author": "Me"},
        [{"title": "Episode 1", "url": "https://example.test/1.mp3",
          "bytes": 123, "seconds": 5, "date": "Tue, 01 Jan 2030 00:00:00 +0000"}])
    feed_text = open(feed_path, encoding="utf-8").read()
    check("Audio: the podcast feed holds the episode and the enclosure",
          "<title>Show</title>" in feed_text
          and "https://example.test/1.mp3" in feed_text
          and "<itunes:duration>5</itunes:duration>" in feed_text, len(feed_text))
    chapters_text = audio_formats.chapter_text([(0, "One"), (5, "Two")])
    check("Audio: the chapter list is ffmetadata",
          "TIMEBASE=1/1000" in chapters_text
          and "START=5000" in chapters_text and "title=Two" in chapters_text,
          chapters_text.replace("\n", "|"))

    prep_window = create_3d.PrintPrepDialog()
    prep_ui = prep_window.values()
    prep_window.close()
    check("Print window: the layer height and the bed are set",
          0.1 <= prep_ui["layer_height"] <= 0.3 and prep_ui["bed"] >= 200,
          (prep_ui["layer_height"], prep_ui["bed"]))
    texture_window = create_3d.TexturePainterDialog(cube, ["Box 1"])
    texture_ui = texture_window.values()
    texture_window.close()
    check("Texture window: the object, brush and pattern are set",
          texture_ui["object"] == "Box 1"
          and texture_ui["pattern"] == "Plain"
          and texture_ui["size"] == 512
          and texture_ui["brush"] == 18
          and texture_ui["paint"][0].shape == (384, 384, 3)
          and not texture_ui["painted"], texture_ui["object"])
    world_window = create_3d.WorldBuilderDialog()
    world_ui = world_window.values()
    world_window.close()
    check("World window: a village of seven objects is ready",
          world_ui["style"] == "Village" and world_ui["count"] == 7,
          (world_ui["style"], world_ui["count"]))
    font_window = create_font.FontMakerDialog()
    font_window.close()
    check("Font window: the letter grid opens", font_window.glyphs is not None
          and len(font_window.glyphs) > 40, len(font_window.glyphs))

    # --- the studios inside the app ---------------------------------------
    class RealLayoutDialog(create_image.LayoutStudioDialog):
        def exec(self):
            self.edit_title.setText("App Page")
            self.edit_kicker.setText("NEW")
            self.edit_subtitle.setText("Subtitle")
            self.edit_body.setPlainText("Body words " * 10)
            self.edit_footer.setText("Studio")
            self.edit_handle.setText("@studio")
            self.combo_page.setCurrentIndex(0)
            self.check_svg.setChecked(True)
            return omp.QDialog.DialogCode.Accepted

    page_path = os.path.join(TMP, "app_page.svg")
    real_layout = omp.create_image.LayoutStudioDialog
    real_save = omp.QFileDialog.getSaveFileName
    omp.create_image.LayoutStudioDialog = RealLayoutDialog
    omp.QFileDialog.getSaveFileName = staticmethod(
        lambda *args, **kwargs: (page_path, ""))
    tabs_before = win.tab_bar.count()
    try:
        win.open_layout_studio()
    finally:
        omp.create_image.LayoutStudioDialog = real_layout
        omp.QFileDialog.getSaveFileName = real_save
    check("Layout studio: the app makes a tab with editable words",
          win.tab_bar.count() == tabs_before + 1
          and win.engine.canvas_size == (1240, 1754)
          and sum(1 for layer in win.engine.layers if layer.text_info) >= 5,
          (win.tab_bar.count(), win.engine.canvas_size))
    page_svg = open(page_path, encoding="utf-8").read()
    check("Layout studio: the app writes the SVG beside the tab",
          os.path.isfile(page_path) and "<text" in page_svg
          and 'font-family="Segoe UI"' in page_svg, len(page_svg))

    class RealMusicDialog(create_audio.MusicStudioDialog):
        def exec(self):
            stop_seen.append(win.audio_editor.btn_play.text() == "Play"
                             and not win.audio_editor._timer.isActive())
            self._load_demo()
            self.sound, self.rate = create_audio.render_song(self.spec())
            return omp.QDialog.DialogCode.Accepted

    stop_seen = []
    win.audio_editor.load_data(np.zeros((4410, 2), np.float32), 44100,
                               None, "Old take")
    win.audio_editor.play()
    was_playing = win.audio_editor._timer.isActive()
    real_music = omp.create_audio.MusicStudioDialog
    omp.create_audio.MusicStudioDialog = RealMusicDialog
    try:
        win.open_music_studio()
    finally:
        omp.create_audio.MusicStudioDialog = real_music
    check("Music studio: the app opens the mix in a sound tab",
          getattr(win, "_doc_kind", "") == "audio"
          and win.audio_editor.data is not None
          and win.audio_editor.data.shape[1] == 2
          and abs(len(win.audio_editor.data) - len(tune)) < 4410,
          getattr(win.audio_editor, "data", None).shape
          if win.audio_editor.data is not None else None)
    check("Music studio: opening the studio stops the old sound tab",
          was_playing and stop_seen == [True], (was_playing, stop_seen))

    class StemMusicDialog(create_audio.MusicStudioDialog):
        def exec(self):
            self._load_demo()
            self._tracks_to_editor()
            return self.result()

    real_music = omp.create_audio.MusicStudioDialog
    omp.create_audio.MusicStudioDialog = StemMusicDialog
    try:
        win.open_music_studio()
    finally:
        omp.create_audio.MusicStudioDialog = real_music
    stem_editor = win.audio_editor
    stem_names = [track["name"] for track in stem_editor.tracks]
    stem_data = [track["data"] for track in stem_editor.tracks]
    stem_peaks = [round(float(np.max(np.abs(data))), 3)
                  for data in stem_data if data is not None]
    check("Music studio: each track opens as its own track in the audio editor",
          getattr(win, "_doc_kind", "") == "audio"
          and stem_names == stem_labels
          and len(stem_data) == 4
          and all(data is not None and data.ndim == 2
                  and data.shape[1] == 2 and len(data) > 44100
                  and len(data) <= len(tune) + 44100
                  for data in stem_data)
          and all(peak > 0.01 for peak in stem_peaks)
          and not np.array_equal(stem_data[0], stem_data[1])
          and stem_editor.active == 0
          and getattr(win, "_doc_name", "") == "Music Studio tracks"
          and win.docs[win.current_doc].doc_name == "Music Studio tracks",
          (getattr(win, "_doc_kind", ""), stem_names, stem_peaks,
           [len(data) if data is not None else None for data in stem_data],
           getattr(win, "_doc_name", "")))

    # --- Play starts the player for a sample -------------------------------
    house_sound, house_rate = create_audio.render_song(
        create_audio.preset_song("House"))
    sample_editor = win.audio_editor
    sample_editor.load_data(house_sound, house_rate, None, "House")
    sample_editor.playhead = 0
    sample_editor.play()
    player = sample_editor._player
    for _ in range(25):
        if player not in (None, False) and int(player.duration()) > 0:
            break
        QTest.qWait(100)
        app.processEvents()
    source = player.source().toLocalFile() if player not in (None, False) else ""
    played, played_rate = None, 0
    if source and os.path.isfile(source):
        played, played_rate = omp.read_audio_file(source)
    check("Audio: Play starts the player for a Music Studio sample",
          player not in (None, False)
          and bool(source) and os.path.isfile(source)
          and sample_editor.btn_play.text() == "Pause"
          and sample_editor.status.text().startswith("Playing")
          and player.errorString() == ""
          and int(player.duration()) > 0
          and played is not None and played.shape[1] == 2
          and abs(len(played) - len(house_sound)) < 4410
          and float(np.max(np.abs(played))) > 0.05,
          (sample_editor.status.text(), os.path.basename(source),
           None if played is None else played.shape,
           int(player.duration()) if player not in (None, False) else 0,
           sample_editor.btn_play.text(),
           player.errorString() if player not in (None, False) else "",
           0.0 if played is None else round(float(np.max(np.abs(played))), 3),
           -1 if played is None else abs(len(played) - len(house_sound))))
    sample_editor.stop()

    # --- the speed slider sets the player speed ----------------------------
    sample_editor.slider_rate.setValue(150)
    speed = sample_editor.playback_speed()
    sample_editor.slider_rate.setValue(100)
    check("Audio: the speed slider gives a speed from 0.25x to 2x",
          abs(speed - 1.5) < 1e-6 and sample_editor.playback_speed() == 1.0,
          speed)
    win.audio_editor.clear_all()

    # --- sound analysis: key, tempo, chords, stretch and pitch match ------
    ballad_sound, ballad_rate = create_audio.render_song(
        create_audio.preset_song("Ballad"))
    analysis = omp.analyse_audio(ballad_sound, ballad_rate)
    check("Audio analysis: the key and the tempo of a sample are found",
          ("major" in analysis["key"] or "minor" in analysis["key"])
          and 66 <= analysis["bpm"] <= 78
          and len(analysis["chords"]) >= 3,
          (analysis["key"], analysis["bpm"], analysis["chords"]))
    expected_audio = {"Chill": ("C major", 84), "House": ("C minor", 124),
                      "Chiptune": ("C major", 140), "Rock": ("A major", 120),
                      "Ballad": ("C major", 72), "Epic": ("C minor", 96),
                      "Lo-fi": ("C major", 72), "Funk": ("E minor", 104),
                      "Jazz": ("C major", 96), "Ambient": ("C major", 64),
                      "Reggae": ("C major", 76),
                      "Synthwave": ("C minor", 110)}
    # A made-up track has one clear key and one clear beat, so the analyser
    # must name both exactly. The sample songs are dense mixes: there the
    # check asks for a key, a tempo and chords, not for one exact label.
    def chord_track(bpm, bars=8):
        rate = 44100
        beat = 60.0 / bpm
        bar = beat * 4
        chords = ((60, 64, 67), (65, 69, 72), (67, 71, 74), (60, 64, 67))
        out = np.zeros(int(round(bar * bars * rate)), np.float32)
        for index in range(bars):
            start = int(round(index * bar * rate))
            length = int(round(bar * rate))
            t = np.arange(length, dtype=np.float32) / rate
            env = np.clip(np.minimum(t / 0.02, (bar - t) / 0.05), 0.0, 1.0)
            for midi in chords[index % len(chords)]:
                hz = 440.0 * (2.0 ** ((midi - 69) / 12.0))
                out[start:start + length] += 0.18 * env * np.sin(
                    2 * np.pi * hz * t)
            for step in range(4):
                at = start + int(round(step * beat * rate))
                click = np.linspace(0.5, 0.0, int(0.03 * rate),
                                    dtype=np.float32)
                out[at:at + click.size] += click
        return np.repeat(out[:, None], 2, axis=1), rate

    made, made_rate = chord_track(120.0)
    heard = omp.analyse_audio(made, made_rate)
    check("Audio analysis: a made-up track gives its key, tempo and chords",
          heard["key"] == "C major" and abs(heard["bpm"] - 120.0) <= 1.0
          and list(heard["chords"][:4]) == ["C", "F", "G", "C"],
          (heard["key"], heard["bpm"], heard["chords"][:4]))
    wrong_audio = []
    # The samples must give the same key with the real instruments of the
    # sound bank and with the built-in synth, when the bank is missing.
    for bank_on in (True, False):
        if bank_on and not create_audio.builtin_bank():
            continue
        soundfont_was = create_audio.SOUNDFONT_ON["on"]
        create_audio.SOUNDFONT_ON["on"] = bank_on
        try:
            for preset_name, (want_key, want_bpm) in expected_audio.items():
                preset_sound, preset_rate = create_audio.render_song(
                    create_audio.preset_song(preset_name))
                found = omp.analyse_audio(preset_sound, preset_rate)
                if (found["key"] != want_key
                        or abs(found["bpm"] - want_bpm) > 1.0):
                    wrong_audio.append((preset_name, bank_on, found["key"],
                                        found["bpm"], want_key, want_bpm))
        finally:
            create_audio.SOUNDFONT_ON["on"] = soundfont_was
    check("Audio analysis: the key and the tempo are right for all 12 samples",
          bool(create_audio.builtin_bank())
          and len(expected_audio) == len(create_audio.PRESET_NAMES)
          and not wrong_audio, wrong_audio)
    sample_editor.load_data(ballad_sound, ballad_rate, None, "Ballad")
    shown = sample_editor.analyse_sound()
    check("Audio analysis: the editor lists the key, tempo and chords",
          shown is not None
          and "BPM" in sample_editor.lbl_analyse.text()
          and "Chords:" in sample_editor.lbl_analyse.text()
          and "Key:" in sample_editor.lbl_analyse.text(),
          sample_editor.lbl_analyse.text())
    tone = (0.4 * np.sin(2 * np.pi * 440.0 *
                         np.arange(ballad_rate, dtype=np.float32) /
                         ballad_rate)).astype(np.float32)[:, None]
    shifted, shifted_rate = omp.audio_pitch_shift(tone, ballad_rate, 2.0)
    spectrum = np.abs(np.fft.rfft(shifted[:, 0] * np.hanning(len(shifted))))
    freqs = np.fft.rfftfreq(len(shifted), 1.0 / shifted_rate)
    peak_hz = float(freqs[int(np.argmax(spectrum))])
    check("Audio analysis: pitch shift moves the note and keeps the length",
          abs(peak_hz - 493.9) < 4.0
          and abs(len(shifted) - len(tone)) < ballad_rate * 0.05,
          (round(peak_hz, 1), len(shifted), len(tone)))
    longer, longer_rate = omp.audio_tempo_change(tone, ballad_rate, 0.5)
    spectrum = np.abs(np.fft.rfft(longer[:, 0] * np.hanning(len(longer))))
    freqs = np.fft.rfftfreq(len(longer), 1.0 / longer_rate)
    peak_hz = float(freqs[int(np.argmax(spectrum))])
    check("Audio analysis: stretch changes the length and keeps the pitch",
          abs(len(longer) - len(tone) * 2) < ballad_rate * 0.1
          and abs(peak_hz - 440.0) < 4.0,
          (round(peak_hz, 1), len(longer), len(tone)))
    before_seconds = len(sample_editor.data) / float(sample_editor.rate)
    target_pc = (analysis["root"] + 3) % 12
    sample_editor.combo_target_key.setCurrentIndex(target_pc)
    pitch_ok = sample_editor.pitch_to_key()
    check("Audio analysis: Pitch to Key changes the sound",
          pitch_ok is True
          and abs(len(sample_editor.data) / float(sample_editor.rate)
                  - before_seconds) < 0.05,
          sample_editor.status.text())
    stretch_ok = sample_editor.stretch_to_tempo(96)
    check("Audio analysis: Stretch to Tempo changes the sound",
          stretch_ok is True and "BPM" in sample_editor.status.text(),
          sample_editor.status.text())
    win.audio_editor.clear_all()

    # --- paint on the model, then bake from the paint ----------------------
    paint_scene = omp.Scene3D()
    win._open_object_editor(paint_scene, "Paint test")
    win.view3d.add_shape("box", "Paint Box")
    app.processEvents()
    paint_dir = tempfile.mkdtemp(prefix="omp_paint_")

    class PaintedDialog(create_3d.TexturePainterDialog):
        def exec(self):
            rows, cols = np.where(self.canvas.mask)
            cx, cy = int(cols.mean()), int(rows.mean())
            self.canvas.colour = (250, 204, 21)
            self.canvas.set_brush(24)
            self.canvas.paint_line(cx - 20, cy, cx + 20, cy)
            return omp.QDialog.DialogCode.Accepted

    real_texture = omp.create_3d.TexturePainterDialog
    real_folder = omp.QFileDialog.getExistingDirectory
    omp.create_3d.TexturePainterDialog = PaintedDialog
    omp.QFileDialog.getExistingDirectory = staticmethod(
        lambda *args, **kwargs: paint_dir)
    try:
        win.open_texture_painter()
    finally:
        omp.create_3d.TexturePainterDialog = real_texture
        omp.QFileDialog.getExistingDirectory = real_folder
    baked_path = os.path.join(paint_dir, "texture_albedo.png")
    baked = np.asarray(Image.open(baked_path).convert("RGBA"))
    middle = baked[baked.shape[0] // 2, baked.shape[1] // 2]
    check("Texture painter: the app bakes the colour from the brush",
          baked.shape == (512, 512, 4)
          and middle[0] > 200 and middle[1] > 150 and middle[2] < 90
          and os.path.isfile(os.path.join(paint_dir, "texture_normal.png"))
          and os.path.isfile(os.path.join(paint_dir, "texture_height.png")),
          middle.tolist())
    check("Texture painter: the app keeps the paint on the model",
          win.view3d.scene.paint is not None
          and bool(win.view3d.scene.paint["painted"].any()),
          win.view3d.scene.paint is not None)
    reopened = create_3d.TexturePainterDialog(
        omp.scene_triangles(win.view3d.scene), ["Paint Box"], win,
        win.view3d.scene.paint)
    check("Texture painter: opening it again shows the old paint",
          bool(reopened.canvas.painted.any()))
    reopened.close()
    project_path = os.path.join(TMP, "painted_scene.omp")
    win.engine.save_project(project_path, win.view3d.scene.to_dict(), None)
    reloaded_engine = omp.PhotoshopEngine()
    reloaded_engine.load_project(project_path)
    reloaded_scene = omp.Scene3D.from_dict(reloaded_engine.last_scene)
    check("Texture paint: the project file keeps the painted layer",
          reloaded_scene.paint is not None
          and bool(reloaded_scene.paint["painted"].any())
          and np.allclose(reloaded_scene.paint["layer"],
                          win.view3d.scene.paint["layer"], atol=0.01),
          reloaded_scene.paint is not None)
    wrapper_path = os.path.join(TMP, "paint_wrapper.omp")
    real_save = omp.QFileDialog.getSaveFileName
    omp.QFileDialog.getSaveFileName = staticmethod(
        lambda *args, **kwargs: (wrapper_path, ""))
    try:
        win.save_project()
    finally:
        omp.QFileDialog.getSaveFileName = real_save
    wrapper_engine = omp.PhotoshopEngine()
    wrapper_engine.load_project(wrapper_path)
    wrapper_scene = omp.Scene3D.from_dict(wrapper_engine.last_scene)
    check("Texture paint: File > Save Project keeps the paint",
          os.path.isfile(wrapper_path) and wrapper_scene.paint is not None
          and bool(wrapper_scene.paint["painted"].any()),
          os.path.isfile(wrapper_path))

    # --- preview sound clock, worker preview and source timing ------------
    class _TestSignal:
        def connect(self, *_args, **_kwargs):
            return None

    class _TestSink:
        instances = []

        def __init__(self, device=None, fmt=None, parent=None):
            self.device = device
            self.format = fmt
            self.parent = parent
            self.stateChanged = _TestSignal()
            self.clock_ms = 0.0
            self.state = "StoppedState"
            self.error_value = "NoError"
            self.started = 0
            self.stopped = 0
            self.suspended = 0
            self.resumed = 0
            self.stream = None
            self.buffer_frames = 0
            _TestSink.instances.append(self)

        def setBufferFrameCount(self, count):
            self.buffer_frames = int(count)

        def start(self, stream=None):
            self.stream = stream
            self.started += 1
            self.state = "ActiveState"
            self.clock_ms = 0.0

        def stop(self):
            self.stopped += 1
            self.state = "StoppedState"
            self.clock_ms = 0.0

        def suspend(self):
            self.suspended += 1
            self.state = "SuspendedState"

        def resume(self):
            self.resumed += 1
            self.state = "ActiveState"

        def processedUSecs(self):
            return int(round(self.clock_ms * 1000.0))

        def error(self):
            return self.error_value

        def deleteLater(self):
            pass

    fade_samples = np.full((1000, 2), 0.5, np.float32)
    fade_stream = omp.PreviewAudioStream(fade_samples, 48000, fade_ms=2.0)
    fade_stream.seek_sample(0, fade=True)
    first_raw = fade_stream.readData(2 * fade_stream.fade_frames * 4)
    first_pcm = np.frombuffer(first_raw, "<i2").reshape(-1, 2)
    full_level = int(round(0.5 * 32767))
    fade_ok = (abs(int(first_pcm[0, 0])) <= 1
               and abs(int(first_pcm[fade_stream.fade_frames, 0]) - full_level) <= 2)
    fade_stream.seek_sample(500, fade=True)
    seek_level_before = fade_stream.current_sample()
    seek_bytes_before = fade_stream.bytesAvailable()
    seek_raw = fade_stream.readData(2 * fade_stream.fade_frames * 4)
    seek_pcm = np.frombuffer(seek_raw, "<i2").reshape(-1, 2)
    seek_fade_ok = (seek_level_before == 500
                    and seek_bytes_before == 500 * 4
                    and abs(int(seek_pcm[0, 0])) <= 1
                    and abs(int(seek_pcm[fade_stream.fade_frames, 0]) - full_level) <= 2)
    check("Sound stream: a seek moves by sample and fades the start",
          fade_ok and seek_fade_ok, (fade_ok, seek_fade_ok))

    # The picture clock obeys the sound time and holds for a slow sound start.
    clock_now = [1.0]
    clock_audio = [100.0]
    sound_clock = omp.PreviewClock(now_fn=lambda: clock_now[0])
    sound_clock.start(250.0, lambda: clock_audio[0])
    clock_now[0] += 0.20
    held = sound_clock.position_ms()
    clock_audio[0] += 40.0
    clock_now[0] += 0.016
    started = sound_clock.position_ms()
    check("Clock: the picture waits for a late sound start",
          abs(held - 250.0) < 1e-6 and abs(started - 290.0) < 1e-6
          and not sound_clock.is_waiting(), (held, started))

    clock_now = [0.0]
    clock_audio = [0.0]
    drift_clock = omp.PreviewClock(now_fn=lambda: clock_now[0])
    drift_clock.start(0.0, lambda: clock_audio[0])
    for _step in range(10):
        clock_now[0] += 0.05
        clock_audio[0] += 45.0
        drift_clock.position_ms()
    drift_end = drift_clock.position_ms()
    clock_now[0] += 0.020
    drift_between = drift_clock.position_ms()
    check("Clock: the picture follows a drifting sound clock and smooths between updates",
          abs(drift_end - 450.0) < 0.01 and abs(drift_between - 470.0) < 0.5,
          (round(drift_end, 2), round(drift_between, 2)))

    clock_now = [0.0]
    wall_clock = omp.PreviewClock(now_fn=lambda: clock_now[0])
    wall_clock.start(0.0, None)
    clock_now[0] = 0.010
    early_frame = wall_clock.frame_index(30, 30)
    clock_now[0] = 0.020
    late_frame = wall_clock.frame_index(30, 30)
    check("Clock: the wall fallback runs and holds a frame inside the half-frame step",
          early_frame == 0 and late_frame == 1 and not wall_clock.uses_audio(),
          (early_frame, late_frame))

    seek_now = [2.0]
    seek_audio = [50.0]
    seek_clock = omp.PreviewClock(now_fn=lambda: seek_now[0])
    seek_clock.start(0.0, lambda: seek_audio[0])
    seek_audio[0] = 80.0
    seek_now[0] += 0.030
    before_seek = seek_clock.position_ms()
    seek_audio[0] = 0.0
    seek_clock.seek(1000.0, wait_for_audio=True)
    seek_now[0] += 0.050
    held_seek = seek_clock.position_ms()
    seek_audio[0] = 12.0
    seek_now[0] += 0.012
    moved_seek = seek_clock.position_ms()
    seek_clock.pause()
    seek_now[0] += 0.200
    paused_hold = seek_clock.position_ms()
    seek_audio[0] = 500.0
    seek_clock.resume()
    seek_now[0] += 0.016
    resume_hold = seek_clock.position_ms()
    seek_audio[0] = 516.0
    seek_now[0] += 0.016
    resume_moved = seek_clock.position_ms()
    seek_clock.stop()
    seek_now[0] += 0.100
    stopped_hold = seek_clock.position_ms()
    check("Clock: seek, pause, resume and stop keep the picture time",
          abs(before_seek - 30.0) < 1e-6 and abs(held_seek - 1000.0) < 1e-6
          and abs(moved_seek - 1012.0) < 1e-6
          and abs(paused_hold - 1012.0) < 1e-6
          and abs(resume_hold - 1012.0) < 1e-6
          and abs(resume_moved - 1028.0) < 1e-6
          and abs(stopped_hold - 1028.0) < 1e-6,
          (before_seek, held_seek, moved_seek, paused_hold,
           resume_hold, resume_moved, stopped_hold))

    fall_now = [0.0]
    fall_audio = [0.0]
    fall_clock = omp.PreviewClock(now_fn=lambda: fall_now[0])
    fall_clock.start(0.0, lambda: fall_audio[0])
    fall_now[0] = 0.05
    fall_audio[0] = 30.0
    fall_clock.position_ms()
    fall_now[0] = 0.08
    fall_audio[0] = None
    fall_start = fall_clock.position_ms()
    fall_now[0] = 0.10
    fall_later = fall_clock.position_ms()
    check("Clock: a stalled sound device falls back to wall time",
          abs(fall_start - 30.0) < 1e-6 and abs(fall_later - 50.0) < 1e-6
          and not fall_clock.uses_audio(), (fall_start, fall_later))

    # The workspace playback uses QAudioSink and the sound clock.
    motion_work = tempfile.mkdtemp(prefix="omp_motion_")
    motion_pic = os.path.join(motion_work, "shot.png")
    Image.fromarray(np.full((90, 160, 3), 120, np.uint8)).save(motion_pic)
    real_output_devices = create_audio.audio_output_devices
    old_sink_class = omp.QAudioSink
    old_output_pref = create_audio.preferred_audio_output()
    old_app_output = getattr(win, "audio_output_id", "")
    test_device = object()

    def _test_devices():
        return [{"id": "test-speakers", "name": "Test Speakers",
                 "default": True, "device": test_device}]

    create_audio.audio_output_devices = _test_devices
    omp.QAudioSink = _TestSink
    motion_ws = None
    worker_ws = None
    old_render_frame = omp.VideoProject.render_frame
    try:
        motion_project = omp.VideoProject(width=320, height=180, fps=10.0)
        motion_project.add_media(motion_pic, seconds=2.0)
        motion_project.build_audio = (
            lambda total, rate=48000: (
                np.zeros((max(1, int(round(float(total) * rate))), 2), np.float32),
                int(rate)))
        motion_ws = omp.VideoWorkspace()
        motion_ws.update_preview = lambda: None
        motion_ws.set_project(motion_project)
        motion_now = [0.0]
        motion_ws._play_clock = omp.PreviewClock(now_fn=lambda: motion_now[0])
        motion_ws.toggle_play()
        if motion_ws.timer.isActive():
            motion_ws.timer.stop()
        sink = motion_ws._preview_sink
        play_started = (isinstance(sink, _TestSink) and sink.started == 1
                        and sink.stream is motion_ws._preview_stream
                        and sink.buffer_frames == max(1, int(48000 * 0.030))
                        and not hasattr(motion_ws, "_preview_player")
                        and motion_ws._preview_mix is not None)
        motion_now[0] += 0.20
        motion_ws._tick()
        waited_ok = (motion_ws.playhead == 0
                     and motion_ws._play_clock.is_waiting())
        sink.clock_ms = 120.0
        motion_now[0] += 0.016
        motion_ws._tick()
        moved_ok = motion_ws.playhead == 1
        check("Preview sound: the sink plays the memory mix and the picture waits for it",
              play_started and waited_ok and moved_ok,
              (play_started, waited_ok, moved_ok, motion_ws.playhead))

        motion_ws.toggle_play()
        paused_frame = motion_ws.playhead
        motion_now[0] += 0.500
        paused_hold = motion_ws._play_clock.position_ms()
        pause_ok = (motion_ws._play_clock.is_paused()
                    and motion_ws.btn_play.text() == "Play"
                    and sink.suspended == 1
                    and abs(paused_hold - 120.0) < 1e-6)
        motion_ws.toggle_play()
        if motion_ws.timer.isActive():
            motion_ws.timer.stop()
        motion_now[0] += 0.050
        motion_ws._tick()
        resume_wait_ok = (motion_ws.playhead == paused_frame
                          and sink.resumed == 1)
        sink.clock_ms = 300.0
        motion_now[0] += 0.020
        motion_ws._tick()
        resume_ok = (resume_wait_ok and motion_ws.playhead == 3
                     and motion_ws.btn_play.text() == "Pause")
        check("Preview sound: pause and resume continue from the same place",
              pause_ok and resume_ok,
              (pause_ok, resume_ok, paused_frame, motion_ws.playhead,
               sink.suspended, sink.resumed))

        starts_before = sink.started
        motion_ws.seek(10)
        seek_ok = (motion_ws.playhead == 10
                   and motion_ws._preview_stream.current_sample() == 48000
                   and sink.started == starts_before + 1)
        motion_now[0] += 0.025
        motion_ws._tick()
        seek_hold = motion_ws.playhead == 10
        sink.clock_ms = 240.0
        motion_now[0] += 0.020
        motion_ws._tick()
        seek_ok = seek_ok and seek_hold and motion_ws.playhead == 12
        check("Preview sound: a click seeks the stream by sample and restarts the sink",
              seek_ok, (motion_ws.playhead, motion_ws._preview_stream.current_sample(),
                        sink.started - starts_before))

        sink.clock_ms = 2600.0
        motion_now[0] += 0.030
        motion_ws._tick()
        end_ok = (motion_ws.playhead == 19
                  and motion_ws.btn_play.text() == "Play"
                  and not motion_ws._play_clock.is_running())
        motion_ws.playhead = 0
        motion_ws.toggle_play()
        if motion_ws.timer.isActive():
            motion_ws.timer.stop()
        sink_again = motion_ws._preview_sink
        motion_ws.stop_play()
        stop_ok = (not motion_ws._play_clock.is_running()
                   and motion_ws.btn_play.text() == "Play"
                   and sink_again.stopped >= 1)
        check("Preview sound: the end and the Stop button stop the clock and the sink",
              end_ok and stop_ok, (end_ok, stop_ok, motion_ws.playhead))

        # A real sink goes idle before processedUSecs reaches the end.
        motion_now[0] = 100.0
        motion_ws.playhead = 0
        motion_ws.toggle_play()
        if motion_ws.timer.isActive():
            motion_ws.timer.stop()
        sink_idle = motion_ws._preview_sink
        motion_now[0] += 0.020
        sink_idle.clock_ms = 300.0
        motion_ws._tick()
        sink_idle.state = "IdleState"
        motion_ws._preview_stream.seek_sample(
            motion_ws._preview_stream.frame_count, fade=False)
        motion_now[0] += 0.016
        motion_ws._tick()
        wall_switched = (not motion_ws._play_clock.uses_audio()
                         and motion_ws._play_clock.is_running())
        motion_now[0] += 1.800
        motion_ws._tick()
        idle_end_ok = (wall_switched
                       and not motion_ws._play_clock.is_running()
                       and motion_ws.btn_play.text() == "Play"
                       and motion_ws.playhead == 19)
        check("Preview sound: an idle sink ends on wall time when sound time trails",
              idle_end_ok, (wall_switched, motion_ws.playhead,
                            motion_ws._play_clock.is_running()))

        silent_project = omp.VideoProject(width=320, height=180, fps=10.0)
        silent_project.add_media(motion_pic, seconds=2.0)
        motion_ws.stop_play()
        motion_ws.set_project(silent_project)
        motion_ws._play_clock = omp.PreviewClock(now_fn=lambda: motion_now[0])
        motion_now[0] = 50.0
        motion_ws.playhead = 0
        motion_ws.toggle_play()
        if motion_ws.timer.isActive():
            motion_ws.timer.stop()
        motion_now[0] += 0.220
        motion_ws._tick()
        no_sound_ok = (not motion_ws._play_clock.uses_audio()
                       and motion_ws._preview_sink is None
                       and motion_ws.playhead == 2
                       and "No clip sound" in motion_ws.lbl_sound.text())
        check("Preview sound: a project with no sound uses the wall clock",
              no_sound_ok, (motion_ws.playhead, motion_ws.lbl_sound.text(),
                            motion_ws._preview_sink is None))
        motion_ws.stop_play()

        # Worker preview: one slow frame is dropped for the latest request.
        worker_project = omp.VideoProject(width=320, height=180, fps=10.0)
        worker_project.add_media(motion_pic, seconds=1.0)
        worker_ws = omp.VideoWorkspace()
        real_update = worker_ws.update_preview
        worker_ws.update_preview = lambda: None
        worker_ws.set_project(worker_project)
        worker_ws.update_preview = real_update
        stall_entered = threading.Event()
        stall_release = threading.Event()
        render_calls = []

        def _slow_render(self, frame, size=None, *_args, **_kwargs):
            frame = int(frame)
            render_calls.append(frame)
            if frame == 0 and len(render_calls) == 1:
                stall_entered.set()
                stall_release.wait(3.0)
            width, height = ((int(size[0]), int(size[1])) if size
                             else (self.width, self.height))
            picture = np.zeros((height, width, 3), np.uint8)
            picture[:, :, 0] = min(255, 20 + frame * 10)
            return picture

        omp.VideoProject.render_frame = _slow_render
        worker_ws.playhead = 0
        worker_ws.update_preview()
        entered_ok = stall_entered.wait(2.0)
        worker_ws.playhead = 5
        worker_ws.update_preview()
        worker_ws.playhead = 7
        worker_ws.update_preview()
        stall_release.set()
        deadline = time.time() + 4.0
        while time.time() < deadline:
            app.processEvents()
            if (worker_ws._preview_worker is None
                    and worker_ws._preview_pending is None
                    and worker_ws._preview_running is None):
                app.processEvents()
                if not worker_ws.preview.pixmap().isNull():
                    break
            time.sleep(0.005)
        app.processEvents()
        shown = worker_ws.preview.pixmap()
        shown_red = shown.toImage().pixelColor(0, 0).red() if not shown.isNull() else -1
        latest_ok = (entered_ok and 0 in render_calls and 7 in render_calls
                     and 5 not in render_calls and shown_red == 90
                     and worker_ws._preview_snapshot is not worker_ws.project)
        check("Preview worker: a slow frame is dropped and the latest request wins",
              latest_ok, (entered_ok, render_calls, shown_red))

        generation_before = worker_ws._preview_generation
        worker_ws.set_preview_quality("low")
        deadline = time.time() + 4.0
        while time.time() < deadline:
            app.processEvents()
            if (worker_ws._preview_worker is None
                    and worker_ws._preview_pending is None
                    and worker_ws._preview_running is None):
                break
            time.sleep(0.005)
        app.processEvents()
        low_size = worker_ws._preview_render_size(400, 240)
        quality_ok = (worker_ws._preview_generation > generation_before
                      and worker_ws._preview_snapshot is not None
                      and worker_ws._preview_snapshot.sources.cache_limit == 1
                      and worker_ws._preview_snapshot.preview_quality == "low"
                      and low_size == (100, 60)
                      and worker_ws._preview_cache_limit("full") == 4
                      and worker_ws._preview_cache_limit("medium") == 2)
        check("Preview worker: low quality uses a smaller picture and a smaller frame cache",
              quality_ok, (worker_ws._preview_generation, generation_before,
                           low_size,
                           getattr(worker_ws._preview_snapshot, "preview_quality", None)))

        calls_before = len(render_calls)
        worker_ws._tick_seek = True
        worker_ws._preview_last_request = time.monotonic()
        worker_ws.playhead = 1
        worker_ws.update_preview()
        worker_ws._tick_seek = False
        skipped_ok = (worker_ws._preview_pending is None
                      and worker_ws._preview_worker is None
                      and worker_ws._preview_running is None
                      and len(render_calls) == calls_before)
        worker_ws._preview_last_request = 0.0
        worker_ws.playhead = 2
        worker_ws.update_preview()
        deadline = time.time() + 4.0
        while time.time() < deadline:
            app.processEvents()
            if (worker_ws._preview_worker is None
                    and worker_ws._preview_pending is None
                    and worker_ws._preview_running is None):
                break
            time.sleep(0.005)
        app.processEvents()
        throttled_ok = (skipped_ok and 2 in render_calls
                        and worker_ws._preview_min_interval("full") == 0.0
                        and worker_ws._preview_min_interval("low") > 0.05)
        check("Preview worker: low quality skips extra decode work while playing",
              throttled_ok, (skipped_ok, render_calls,
                             worker_ws._preview_min_interval("low")))
    finally:
        omp.VideoProject.render_frame = old_render_frame
        if motion_ws is not None:
            try:
                motion_ws.stop_play()
                motion_ws.shutdown_preview()
                motion_ws._discard_preview_audio()
                motion_ws.deleteLater()
            except Exception:
                pass
        if worker_ws is not None:
            try:
                worker_ws.stop_play()
                worker_ws.shutdown_preview()
                worker_ws.deleteLater()
            except Exception:
                pass
        create_audio.audio_output_devices = real_output_devices
        create_audio.remember_audio_output(old_output_pref)
        win.audio_output_id = old_app_output
        omp.QAudioSink = old_sink_class
        shutil.rmtree(motion_work, ignore_errors=True)

    # A VFR clip uses its frame times for the preview and for the export.
    fake_path = "fake_vfr_clip.mp4"
    fake_colors = [(20, 0, 0), (60, 0, 0), (100, 0, 0),
                   (140, 0, 0), (180, 0, 0)]

    class _FakeVfrSource:
        def __init__(self):
            self.count = len(fake_colors)

        def frame_uint8(self, index):
            if index < 0 or index >= self.count:
                return None
            frame = np.zeros((18, 32, 3), np.uint8)
            frame[:, :, 0] = fake_colors[index][0]
            return frame

        def frame_rgb(self, index):
            frame = self.frame_uint8(index)
            return None if frame is None else frame.astype(np.float32) / 255.0

    vfr_times = [0.0, 0.1, 0.5, 0.6, 1.0]
    vfr_map = {"video_start": 0.2, "audio_start": 0.1,
               "frame_times": vfr_times, "duration": 1.2,
               "fps": 10.0, "vfr": True, "probed": True}
    vfr_clip = omp.VideoClip(fake_path, "video", start=0, in_frame=0,
                             out_frame=5, label="vfr")
    vfr_clip.fps = 10.0
    vfr_clip.timeline_fps = 10.0
    vfr_clip.source_count = 5
    vfr_clip.source_width = 32
    vfr_clip.source_height = 18
    vfr_clip.time_map = dict(vfr_map)
    vfr_project = omp.VideoProject(width=32, height=18, fps=10.0)
    vfr_project.clips = [vfr_clip]
    vfr_project.sources.videos[fake_path] = _FakeVfrSource()
    vfr_expected = [20, 60, 60, 60, 60, 100, 140, 140, 140, 140, 180, 180]
    rendered = [int(vfr_project.render_frame(i, (32, 18))[0, 0, 0])
                for i in range(12)]

    class _CaptureWriter:
        rgb_frames = True

        def __init__(self):
            self.reds = []

        def write(self, rgb):
            self.reds.append(int(rgb[0, 0, 0]))

    capture_writer = _CaptureWriter()
    vfr_project._render_frames_to(capture_writer, 12, 10.0, 32, 18, None)
    restored_vfr = omp.VideoProject.from_dict(vfr_project.to_dict())
    restored_clip = restored_vfr.clips[0]
    vfr_ok = (vfr_clip.length() == 12 and rendered == vfr_expected
              and capture_writer.reds == rendered
              and restored_clip.time_map.get("frame_times") == vfr_times
              and restored_clip.time_map.get("vfr") is True
              and abs(restored_clip.frame_time(2) - 0.7) < 1e-6)
    check("Source timing: VFR frames come from the time map for preview and export",
          vfr_ok, (vfr_clip.length(), rendered, capture_writer.reds,
                   restored_clip.time_map))

    cut_clip = omp.VideoClip.from_dict(vfr_clip.to_dict())
    cut_clip.in_frame = 2
    cut_clip.out_frame = 5
    cut_project = omp.VideoProject(width=32, height=18, fps=10.0)
    cut_project.clips = [cut_clip]
    cut_project.sources.videos[fake_path] = _FakeVfrSource()
    captured_commands = []
    real_test_run = omp.subprocess.run

    class _FailRun:
        returncode = 1
        stdout = ""
        stderr = ""

    def _capture_run(cmd, **_kwargs):
        captured_commands.append(list(cmd))
        return _FailRun()

    omp.subprocess.run = _capture_run
    try:
        cut_project.build_audio(2.0, 48000)
    finally:
        omp.subprocess.run = real_test_run

    def _arg_value(cmd, flag):
        if flag in cmd:
            at = cmd.index(flag)
            if at + 1 < len(cmd):
                return str(cmd[at + 1])
        return ""

    cut_cmd = next((cmd for cmd in captured_commands if "-ss" in cmd), [])
    cut_ok = (abs(cut_clip.length() - 7) == 0
              and _arg_value(cut_cmd, "-ss") == "0.700000"
              and _arg_value(cut_cmd, "-t") == "0.700000"
              and _arg_value(cut_cmd, "-af") == "aresample=async=1:first_pts=0")
    check("Source timing: a VFR sound cut uses the source seconds",
          cut_ok, (cut_clip.length(), cut_cmd))

    # A real file with delayed sound checks the ffmpeg probe and audio pad.
    timing_work = tempfile.mkdtemp(prefix="omp_timing_")
    offset_video = os.path.join(timing_work, "offset.mp4")
    offset_ffmpeg = omp.find_ffmpeg()
    offset_made = False
    if offset_ffmpeg:
        offset_run = subprocess.run(
            [offset_ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
             "-f", "lavfi", "-i", "testsrc=size=64x48:rate=10:duration=1",
             "-itsoffset", "0.2", "-f", "lavfi",
             "-i", "sine=frequency=440:duration=0.6",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
             "-shortest", offset_video],
            capture_output=True, text=True)
        offset_made = offset_run.returncode == 0 and os.path.isfile(offset_video)
    offset_probe = omp.probe_video_timing(offset_video) if offset_made else {}
    frames_probe = offset_probe.get("frame_times") or []
    offset_probe_ok = (not offset_made) or (
        offset_probe.get("probed") is True and len(frames_probe) == 8
        and abs(float(offset_probe.get("video_start", 99.0))) < 0.02
        and offset_probe.get("audio_start") is not None
        and 0.12 <= float(offset_probe.get("audio_start")) <= 0.24
        and abs(float(frames_probe[1]) - 0.1) < 0.01
        and abs(float(frames_probe[-1]) - 0.7) < 0.01
        and offset_probe.get("vfr") is False)
    check("Source timing: the ffmpeg probe finds stream offsets and frame times",
          offset_probe_ok, offset_probe if offset_made else "no ffmpeg")

    offset_mix_ok = not offset_made
    if offset_made:
        offset_project = omp.VideoProject(width=64, height=48, fps=10.0)
        offset_clip = offset_project.add_media(offset_video)
        offset_mix = offset_project.build_audio(1.0, 48000)
        if offset_mix is not None and offset_clip is not None:
            mono = np.abs(offset_mix[0]).mean(axis=1)
            early = mono[:int(0.12 * 48000)]
            tone = mono[int(0.30 * 48000):int(0.55 * 48000)]
            early_rms = float(np.sqrt(np.mean(early * early))) if early.size else 1.0
            tone_rms = float(np.sqrt(np.mean(tone * tone))) if tone.size else 0.0
            offset_mix_ok = (early_rms < 0.01 and tone_rms > 0.05
                             and offset_clip.time_map.get("audio_start") is not None
                             and len(offset_clip.time_map.get("frame_times") or []) == 8)
        offset_project.close()
    check("Source timing: delayed clip sound keeps its silence before the tone",
          offset_mix_ok, (offset_made, offset_mix_ok))

    # A real VFR file must use the container end, not an oversized last packet.
    vfr_probe = {}
    vfr_made = False
    if offset_ffmpeg:
        vfr_video = os.path.join(
            timing_work, "vfr_probe_%s.mp4" % os.getpid())
        vfr_run = subprocess.run(
            [offset_ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
             "-f", "lavfi", "-i", "testsrc=size=64x48:rate=10:duration=1.1",
             "-vf",
             "select='eq(n,0)+eq(n,1)+eq(n,5)+eq(n,6)+eq(n,10)'",
             "-fps_mode", "vfr", "-c:v", "libx264", "-pix_fmt", "yuv420p",
             vfr_video], capture_output=True, text=True)
        vfr_made = vfr_run.returncode == 0 and os.path.isfile(vfr_video)
        if vfr_made:
            vfr_probe = omp.probe_video_timing(vfr_video)
    vfr_probe_times = vfr_probe.get("frame_times") or []
    vfr_probe_ok = (not vfr_made) or (
        vfr_probe.get("probed") is True and vfr_probe.get("vfr") is True
        and len(vfr_probe_times) == 5
        and abs(float(vfr_probe_times[0])) < 0.01
        and abs(float(vfr_probe_times[2]) - 0.5) < 0.02
        and abs(float(vfr_probe_times[-1]) - 1.0) < 0.02
        and abs(float(vfr_probe.get("duration", 0.0)) - 1.1) < 0.06)
    check("Source timing: a real VFR file uses the container end time",
          vfr_probe_ok, vfr_probe if vfr_made else "no ffmpeg")

    # Extracted linked sound must start at the first video frame, not earlier.
    late_video = ""
    late_out = ""
    late_extract_ok = not offset_ffmpeg
    if offset_ffmpeg:
        late_stem = "late_video_%s" % os.getpid()
        late_video = os.path.join(timing_work, late_stem + ".mp4")
        late_out = os.path.join(omp.data_subfolder("video sound"),
                                omp.safe_file_name(late_stem) + ".wav")
        for old_path in (late_video, late_out):
            if os.path.isfile(old_path):
                os.remove(old_path)
        late_run = subprocess.run(
            [offset_ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
             "-f", "lavfi", "-i", "sine=frequency=440:duration=1.0",
             "-itsoffset", "0.4", "-f", "lavfi",
             "-i", "testsrc=size=64x48:rate=10:duration=0.6",
             "-map", "0:a", "-map", "1:v", "-c:v", "libx264",
             "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
             late_video], capture_output=True, text=True)
        if late_run.returncode == 0 and os.path.isfile(late_video):
            late_map = omp.probe_video_timing(late_video)
            extracted = omp.extract_video_sound(late_video)
            extracted_ok = bool(extracted) and os.path.isfile(extracted)
            seconds = 0.0
            rms = 0.0
            if extracted_ok:
                with wave.open(extracted, "rb") as handle:
                    rate = max(1, handle.getframerate())
                    seconds = handle.getnframes() / float(rate)
                    raw = handle.readframes(handle.getnframes())
                samples = np.frombuffer(raw, "<i2").astype(np.float32) / 32768.0
                if samples.size:
                    rms = float(np.sqrt(np.mean(samples * samples)))
            late_extract_ok = (
                abs(float(late_map.get("video_start", 0.0)) - 0.4) < 0.03
                and abs(float(late_map.get("audio_start", 0.0))) < 0.03
                and extracted_ok
                and 0.55 <= seconds <= 0.68 and rms > 0.05)
    check("Source timing: linked sound is trimmed to the first video frame",
          late_extract_ok,
          (late_extract_ok, os.path.basename(late_video) if late_video else ""))
    for late_clean in (late_video, late_out):
        if late_clean and os.path.isfile(late_clean):
            try:
                os.remove(late_clean)
            except OSError:
                pass
    shutil.rmtree(timing_work, ignore_errors=True)

    # --- Listen through: audio, music and video editors --------------------
    from PyQt6 import QtMultimedia as qt_multimedia

    class _FakeSignal:
        def connect(self, *_args, **_kwargs):
            return None

    class _FakeAudioOutput:
        def __init__(self, *_args, **_kwargs):
            self.selected = None
            self.volume = 1.0

        def setDevice(self, device):
            self.selected = device

        def setVolume(self, value):
            self.volume = value

        def device(self):
            return self.selected

    class _FakeMediaPlayer:
        def __init__(self, *_args, **_kwargs):
            self.audio_output = None
            self.mediaStatusChanged = _FakeSignal()
            self.positionChanged = _FakeSignal()
            self.errorOccurred = _FakeSignal()

        def setAudioOutput(self, output):
            self.audio_output = output

        def setSource(self, *_args):
            pass

        def setPosition(self, *_args):
            pass

        def setPlaybackRate(self, *_args):
            pass

        def stop(self):
            pass

        def play(self):
            pass

    class _FakeSink:
        def __init__(self, device=None, fmt=None, parent=None):
            self.device = device
            self.format = fmt
            self.parent = parent
            self.stateChanged = _FakeSignal()
            self.buffer_frames = 0
            self.started = 0
            self.stopped = 0
            self.stream = None

        def setBufferFrameCount(self, count):
            self.buffer_frames = int(count)

        def start(self, stream=None):
            self.stream = stream
            self.started += 1

        def stop(self):
            self.stopped += 1

        def suspend(self):
            pass

        def resume(self):
            pass

        def processedUSecs(self):
            return 0

        def error(self):
            return None

        def deleteLater(self):
            pass

    _fake_speakers = object()
    _fake_headphones = object()
    _fake_outputs = [
        {"id": "fake-speakers", "name": "Test Speakers",
         "default": True, "device": _fake_speakers},
        {"id": "fake-headphones", "name": "Test Headphones",
         "default": False, "device": _fake_headphones},
    ]
    _output_scans = []

    def _fake_audio_output_devices():
        _output_scans.append(1)
        return [dict(item) for item in _fake_outputs]

    _real_audio_devices = create_audio.audio_output_devices
    _old_output_pref = create_audio.preferred_audio_output()
    _old_app_output = getattr(win, "audio_output_id", "")
    _old_tools_path = win.tools_path
    _old_qt_audio_out = qt_multimedia.QAudioOutput
    _old_qt_player = qt_multimedia.QMediaPlayer
    _old_omp_audio_out = omp.QAudioOutput
    _old_omp_player = omp.QMediaPlayer
    _old_omp_audio_sink = omp.QAudioSink
    _old_audio_player = win.audio_editor._player
    _old_audio_out = win.audio_editor._out
    _old_video_sink = win.video_workspace._preview_sink
    _old_video_stream = win.video_workspace._preview_stream
    _old_video_mix = win.video_workspace._preview_mix
    _old_video_key = win.video_workspace._preview_audio_key
    _old_video_missing = win.video_workspace._preview_audio_missing
    _old_video_device = win.video_workspace._preview_device_id
    _listen_tools = os.path.join(TMP, "tools_listen_through.json")
    _music = None
    try:
        create_audio.audio_output_devices = _fake_audio_output_devices
        qt_multimedia.QAudioOutput = _FakeAudioOutput
        qt_multimedia.QMediaPlayer = _FakeMediaPlayer
        omp.QAudioOutput = _FakeAudioOutput
        omp.QMediaPlayer = _FakeMediaPlayer
        omp.QAudioSink = _FakeSink
        win.tools_path = _listen_tools

        # Audio editor
        create_audio.remember_audio_output("")
        win.audio_output_id = ""
        audio_ed = win.audio_editor
        audio_ed.stop()
        audio_ed._player = None
        audio_ed._out = None
        scans_before = len(_output_scans)
        win._open_audio_editor()
        for _ in range(4):
            app.processEvents()
        audio_pick = audio_ed.combo_output.findText("Test Headphones")
        check("Listen through: the audio editor scans when a tab opens",
              len(_output_scans) > scans_before and audio_pick >= 0,
              (len(_output_scans) - scans_before, audio_ed.combo_output.count()))
        audio_player = audio_ed._ensure_player()
        audio_default = (isinstance(audio_ed._out, _FakeAudioOutput)
                         and audio_ed._out.selected is _fake_speakers)
        audio_ed.combo_output.setCurrentIndex(audio_pick)
        app.processEvents()
        saved_audio = False
        if os.path.isfile(_listen_tools):
            with open(_listen_tools, encoding="utf-8") as _fh:
                saved_audio = json.load(_fh).get("audio_output") == "fake-headphones"
        check("Listen through: the audio editor saves the picked device",
              win.audio_output_id == "fake-headphones"
              and create_audio.preferred_audio_output() == "fake-headphones"
              and saved_audio,
              (win.audio_output_id, saved_audio))
        check("Listen through: the audio editor sends playback to the picked device",
              audio_default and isinstance(audio_player, _FakeMediaPlayer)
              and audio_ed._out.selected is _fake_headphones
              and audio_player.audio_output is audio_ed._out,
              (audio_default, audio_ed._out.selected is _fake_headphones,
               audio_player.audio_output is audio_ed._out))

        # Music Studio
        create_audio.remember_audio_output("")
        win.audio_output_id = ""
        scans_before = len(_output_scans)
        _music = create_audio.MusicStudioDialog(win)
        _music.show()
        for _ in range(3):
            app.processEvents()
        music_pick = _music.combo_output.findText("Test Headphones")
        check("Listen through: the music editor scans when it opens",
              len(_output_scans) > scans_before and music_pick >= 0,
              (len(_output_scans) - scans_before, _music.combo_output.count()))
        music_player = _music._ensure_player()
        music_default = (isinstance(_music._audio_out, _FakeAudioOutput)
                         and _music._audio_out.selected is _fake_speakers)
        _music.combo_output.setCurrentIndex(music_pick)
        app.processEvents()
        saved_music = False
        if os.path.isfile(_listen_tools):
            with open(_listen_tools, encoding="utf-8") as _fh:
                saved_music = json.load(_fh).get("audio_output") == "fake-headphones"
        check("Listen through: the music editor saves the picked device",
              win.audio_output_id == "fake-headphones"
              and create_audio.preferred_audio_output() == "fake-headphones"
              and saved_music,
              (win.audio_output_id, saved_music))
        check("Listen through: the music editor sends playback to the picked device",
              music_default and isinstance(music_player, _FakeMediaPlayer)
              and _music._audio_out.selected is _fake_headphones
              and music_player.audio_output is _music._audio_out,
              (music_default, _music._audio_out.selected is _fake_headphones,
               music_player.audio_output is _music._audio_out))

        # Video editor
        create_audio.remember_audio_output("")
        win.audio_output_id = ""
        video_ed = win.video_workspace
        video_ed.stop_play()
        video_ed._discard_preview_audio()
        scans_before = len(_output_scans)
        win._open_video_editor()
        for _ in range(4):
            app.processEvents()
        video_pick = video_ed.combo_output.findText("Test Headphones")
        check("Listen through: the video editor scans when a tab opens",
              len(_output_scans) > scans_before and video_pick >= 0,
              (len(_output_scans) - scans_before,
               video_ed.combo_output.count()))
        video_ed._preview_stream = omp.PreviewAudioStream(
            np.zeros((4800, 2), np.float32), 48000)
        video_ready = video_ed._ensure_audio_sink()
        video_sink = video_ed._preview_sink
        video_default = (isinstance(video_sink, _FakeSink)
                         and video_sink.device is _fake_speakers)
        video_ed.combo_output.setCurrentIndex(video_pick)
        app.processEvents()
        saved_video = False
        if os.path.isfile(_listen_tools):
            with open(_listen_tools, encoding="utf-8") as _fh:
                saved_video = json.load(_fh).get("audio_output") == "fake-headphones"
        video_changed = (isinstance(video_ed._preview_sink, _FakeSink)
                         and video_ed._preview_sink is not video_sink
                         and video_ed._preview_sink.device is _fake_headphones
                         and video_ed._preview_device_id == "fake-headphones")
        check("Listen through: the video editor saves the picked device",
              win.audio_output_id == "fake-headphones"
              and create_audio.preferred_audio_output() == "fake-headphones"
              and saved_video,
              (win.audio_output_id, saved_video))
        check("Listen through: the video editor sends playback to the picked device",
              video_ready and video_default and video_changed,
              (video_ready, video_default, video_changed,
               video_ed._preview_device_id,
               getattr(video_ed._preview_sink, "device", None) is _fake_headphones))
    finally:
        if _music is not None:
            _music.close()
        try:
            win.audio_editor.stop()
        except Exception:
            pass
        win.audio_editor._player = _old_audio_player
        win.audio_editor._out = _old_audio_out
        try:
            win.video_workspace.stop_play()
        except Exception:
            pass
        win.video_workspace._discard_preview_audio()
        win.video_workspace._preview_sink = _old_video_sink
        win.video_workspace._preview_stream = _old_video_stream
        win.video_workspace._preview_mix = _old_video_mix
        win.video_workspace._preview_audio_key = _old_video_key
        win.video_workspace._preview_audio_missing = _old_video_missing
        win.video_workspace._preview_device_id = _old_video_device
        win.tools_path = _old_tools_path
        win.audio_output_id = _old_app_output
        create_audio.audio_output_devices = _real_audio_devices
        create_audio.remember_audio_output(_old_output_pref)
        qt_multimedia.QAudioOutput = _old_qt_audio_out
        qt_multimedia.QMediaPlayer = _old_qt_player
        omp.QAudioOutput = _old_omp_audio_out
        omp.QMediaPlayer = _old_omp_player
        omp.QAudioSink = _old_omp_audio_sink

    # --- creator studio: profiles, starters, workspace, safe zones -------
    creator = omp.creator
    creator_dir = tempfile.mkdtemp(prefix="omp_creator_")
    old_ask_unsaved = win._ask_unsaved
    old_brand_file = omp.BRAND_FILE
    old_profiles = win.profiles
    old_profiles_path = win.profiles_path
    old_brand = copy_brand = win.brand
    old_user_prefs = None

    # --- channel profiles: save, switch, auto-apply -----------------------
    prof_file = os.path.join(creator_dir, "profiles.json")
    omp.BRAND_FILE = os.path.join(creator_dir, "brand.json")
    win.profiles_path = prof_file
    win.profiles = creator.default_profiles(dict(win.brand, enabled=True))
    win._apply_brand(dict(win.brand, enabled=True))
    folder_two = os.path.join(creator_dir, "channel-two")
    second = creator.normalise_profile({
        "name": "Second Channel", "studio": "Second Studio",
        "handle": "@second", "tagline": "Two is better",
        "primary": [16, 185, 129], "accent": [255, 64, 64],
        "background": [8, 12, 20], "font": "impact.ttf",
        "width": 1080, "height": 1350, "export_folder": folder_two,
        "logo": os.path.join(creator_dir, "logo.png")})
    win.profiles, second_index = creator.upsert_profile(win.profiles, second)
    win.profiles, _saved_ok = win.profiles, win._save_profiles()
    switch_ok = win.switch_channel_profile("second-channel")
    loaded_profiles = creator.load_profiles(prof_file)
    applied = win._brand_for_studio()
    check("Channel profiles: a profile is saved and switched on",
          switch_ok and loaded_profiles["active"] == second_index
          and len(loaded_profiles["profiles"]) == 2
          and loaded_profiles["profiles"][second_index]["name"]
          == "Second Channel"
          and loaded_profiles["profiles"][second_index]["accent"]
          == [255, 64, 64],
          (switch_ok, loaded_profiles.get("active"), len(loaded_profiles.get("profiles", []))))
    check("Channel profiles: switching applies the look and export folder",
          applied.get("studio") == "Second Studio"
          and applied.get("handle") == "@second"
          and applied.get("accent") == [255, 64, 64]
          and applied.get("font") == "impact.ttf"
          and win.brand.get("enabled") is True
          and win._profile_export_folder() == folder_two,
          (applied.get("studio"), applied.get("accent"),
           win._profile_export_folder()))
    profile_dialog = creator.ChannelProfilesDialog(loaded_profiles, win)
    profile_dialog.edit_name.setText("Renamed Channel")
    profile_dialog.edit_folder.setText(os.path.join(creator_dir, "out"))
    profile_dialog.hex_edits["accent"].setText("#00ff00")
    profile_dialog.combo_font.setCurrentText("georgiab.ttf")
    dialog_values = profile_dialog.values()
    check("Channel profiles: the manager dialog edits every field",
          dialog_values["profiles"][second_index]["name"] == "Renamed Channel"
          and dialog_values["profiles"][second_index]["export_folder"]
          == os.path.join(creator_dir, "out")
          and dialog_values["profiles"][second_index]["accent"]
          == [0, 255, 0]
          and dialog_values["profiles"][second_index]["font"]
          == "georgiab.ttf",
          dialog_values["profiles"][second_index])
    profile_dialog.close()
    folder_project = omp.VideoProject(1080, 1920)
    folder_project.title = "Channel Export"
    save_dialog = omp.VideoSaveAsDialog(folder_project, win.video_workspace)
    save_default = save_dialog.edit_path.text()
    save_dialog.close()
    export_dialog = omp.VideoExportDialog(folder_project, win.video_workspace)
    export_default = export_dialog.edit_path.text()
    export_dialog.close()
    pub_calls = []
    real_get_dir = omp.QFileDialog.getExistingDirectory
    omp.QFileDialog.getExistingDirectory = staticmethod(
        lambda *a, **k: (pub_calls.append(a), "")[1])
    try:
        pub_dialog = omp.PublishDialog(folder_project, win.video_workspace)
        pub_default = pub_dialog.values()
        pub_dialog.close()
    finally:
        omp.QFileDialog.getExistingDirectory = real_get_dir
    folder_project.close()
    check("Channel profiles: every video export dialog starts in the channel folder",
          os.path.dirname(save_default) == folder_two
          and os.path.dirname(export_default) == folder_two
          and pub_default is None and bool(pub_calls)
          and pub_calls[0][2] == folder_two,
          (save_default, export_default, pub_calls))
    brand_items_now = [a.text() for a in win.m_brand.actions()
                       if not a.isSeparator()]
    switch_items = [a.text() for a in win._profile_switch_menu.actions()
                    if not a.isSeparator()]
    check("Channel profiles: the Brand Kit menu has the profile tools",
          "Channel Profiles..." in brand_items_now
          and "Switch Channel" in brand_items_now
          and "Second Channel" in switch_items,
          (brand_items_now, switch_items))
    # The active profile accent reaches a caption style.
    try:
        win._ask_unsaved = lambda *a, **k: True
        starter_docs = len(win.docs)
        prof_project = win.open_starter_template("short")
        for _ in range(3):
            app.processEvents()
        styled_count = win.video_workspace.set_caption_style("words")
        accent_hex = creator.caption_style_look(
            "words", "#ff4040")["box_color"]
        box_colours = {str(cap.get("box_color", "")).lower()
                       for cap in prof_project.captions}
        check("Channel profiles: captions take the profile accent colour",
              styled_count > 0 and accent_hex.lower() in box_colours,
              (styled_count, accent_hex, box_colours))
        # The profile's default size is used by a new video starter.
        check("Channel profiles: the thumbnail starter is a 1280 x 720 picture",
              creator.starter_recipe("thumbnail", applied, second)["width"] == 1280
              and creator.starter_recipe("thumbnail", applied, second)["height"] == 720)
        while len(win.docs) > starter_docs:
            win.close_tab(len(win.docs) - 1)
    finally:
        win._ask_unsaved = old_ask_unsaved

    # --- starter templates: all six build with rows and text ------------
    starter_ok = True
    starter_notes = []
    expected_sizes = {
        "short": (1080, 1920, "video"),
        "reel": (1080, 1920, "video"),
        "longform": (1920, 1080, "video"),
        "podcast": (1080, 1080, "video"),
        "thumbnail": (1280, 720, "picture"),
        "carousel": (1080, 1080, "carousel")}
    for key, _label in creator.STARTER_TEMPLATES:
        recipe = creator.starter_recipe(key, applied, second)
        want = expected_sizes[key]
        if recipe.get("kind") != want[2]:
            starter_ok = False
            starter_notes.append((key, "kind", recipe.get("kind")))
        if (recipe.get("width"), recipe.get("height")) != want[:2]:
            starter_ok = False
            starter_notes.append((key, recipe.get("width"), recipe.get("height")))
        if key in ("short", "reel", "longform", "podcast"):
            if not recipe.get("captions") or not recipe.get("row_names"):
                starter_ok = False
                starter_notes.append((key, "no captions or rows"))
        if key == "picture" or key == "thumbnail":
            picture = creator.build_starter_picture(recipe)
            if picture.shape[:2] != (want[1], want[0]) or picture.shape[2] != 4:
                starter_ok = False
                starter_notes.append((key, picture.shape))
    check("Starter templates: six starters have frames, rows and text",
          starter_ok and len(creator.STARTER_TEMPLATES) == 6,
          starter_notes)
    carousel_slides = creator.build_carousel_slides(applied, second)
    check("Starter templates: the carousel makes three square slides",
          len(carousel_slides) == 3
          and all(slide["rgba"].shape[:2] == (1080, 1080)
                  for slide in carousel_slides)
          and [s["name"] for s in carousel_slides][0].startswith("Carousel 1"),
          [s["name"] for s in carousel_slides])
    try:
        win._ask_unsaved = lambda *a, **k: True
        starter_docs = len(win.docs)
        recorded_pictures = []
        real_new_picture_tab = win._new_picture_tab

        def _fake_picture_tab(rgba, name="Picture"):
            recorded_pictures.append((name, np.asarray(rgba).shape))

        win._new_picture_tab = _fake_picture_tab
        try:
            win.open_starter_template("thumbnail")
            win.open_starter_template("carousel")
        finally:
            win._new_picture_tab = real_new_picture_tab
        check("Starter templates: thumbnail and carousel open in picture tabs",
              len(recorded_pictures) == 4
              and recorded_pictures[0][1][:2] == (720, 1280)
              and all(shape[:2] == (1080, 1080)
                      for _n, shape in recorded_pictures[1:]),
              recorded_pictures)
        win_video_starter = win.open_starter_template("short")
        for _ in range(3):
            app.processEvents()
        menu_all = []
        for menu_name in ("&File",):
            files_item = [a for a in win.menuBar().actions()
                          if a.text() == menu_name][0].menu()
            create_item = [a for a in files_item.actions()
                           if a.text() == "Create"][0].menu()
            starters_menu = [a for a in create_item.actions()
                             if a.text() == "Creator Starters"][0].menu()
            menu_all = [a.text() for a in starters_menu.actions()
                        if not a.isSeparator()]
        check("Starter templates: File > Create lists all six starters",
              len(menu_all) == 6
              and "Short (9:16, 30 s)" in menu_all
              and "Carousel (3 square slides)" in menu_all,
              menu_all)
        check("Starter templates: a video starter opens with its text and rows",
              win_video_starter.width == 1080 and win_video_starter.height == 1920
              and len(win_video_starter.captions) >= 3
              and win_video_starter.row_names.get("1") == "VOICE"
              and getattr(win.video_workspace.project, "title", "")
              == win_video_starter.title,
              (win_video_starter.width, win_video_starter.height,
               len(win_video_starter.captions), win_video_starter.row_names,
               getattr(win.video_workspace.project, "title", "")))
        while len(win.docs) > starter_docs:
            win.close_tab(len(win.docs) - 1)
    finally:
        win._ask_unsaved = old_ask_unsaved

    # --- vertical safe zones ---------------------------------------------
    zones = creator.safe_zone_rects(1080, 1920)
    zmap = {z["name"]: z for z in zones}
    check("Safe zones: a 9:16 frame has top, bottom and right areas",
          creator.is_vertical_size(1080, 1920)
          and not creator.is_vertical_size(1920, 1080)
          and len(zones) == 3
          and zmap["top"]["h"] == int(round(1920 * 0.14))
          and zmap["bottom"]["h"] == int(round(1920 * 0.20))
          and zmap["right"]["x"] + zmap["right"]["w"] == 1080
          and zmap["right"]["y"] == zmap["top"]["h"]
          and zmap["right"]["y"] + zmap["right"]["h"]
          == zmap["bottom"]["y"]
          and all(0 <= z["x"] and 0 <= z["y"]
                  and z["x"] + z["w"] <= 1080
                  and z["y"] + z["h"] <= 1920 for z in zones),
          zones)
    zone_pix = omp.QPixmap(108, 192)
    zone_pix.fill(omp.QColor(0, 0, 0))
    zone_drawn = creator.draw_safe_zones(zone_pix, 108, 192)
    top_pixel = zone_drawn.toImage().pixelColor(54, 2)
    centre_pixel = zone_drawn.toImage().pixelColor(54, 80)
    top_rgb = top_pixel.getRgb()[:3]
    centre_rgb = centre_pixel.getRgb()[:3]
    check("Safe zones: the overlay marks the covered areas on a preview",
          top_rgb != (0, 0, 0) and centre_rgb == (0, 0, 0)
          and top_rgb[2] > centre_rgb[2]
          and win.video_workspace.check_safe_zones.isChecked(),
          (top_rgb, centre_rgb,
           win.video_workspace.check_safe_zones.isChecked()))
    win.video_workspace._toggle_safe_zones(False)
    zones_off = win.video_workspace.show_safe_zones
    win.video_workspace._toggle_safe_zones(True)
    win.video_workspace.check_safe_zones.blockSignals(True)
    win.video_workspace.check_safe_zones.setChecked(True)
    win.video_workspace.check_safe_zones.blockSignals(False)
    check("Safe zones: the preview switch turns the overlay off and on",
          zones_off is False and win.video_workspace.show_safe_zones is True,
          (zones_off, win.video_workspace.show_safe_zones))

    # --- platform export presets and limits ------------------------------
    limits_ok = all(platform in omp.PLATFORM_LIMITS
                    and "max_seconds" in omp.PLATFORM_LIMITS[platform]
                    for platform in omp.PLATFORM_PRESETS)
    check("Export presets: every platform has size and limit details",
          limits_ok and "Podcast audio" in omp.PLATFORM_LIMITS
          and "3 min" in omp.platform_limit_text("YouTube Shorts")
          and "16:9" in omp.platform_limit_text("YouTube")
          and not omp.platform_warnings("YouTube Shorts", 60, 1080, 1920),
          (limits_ok, omp.platform_limit_text("YouTube Shorts")))
    short_warn = omp.platform_warnings("YouTube Shorts", 400, 1080, 1920)
    aspect_warn = omp.platform_warnings("TikTok", 30, 1920, 1080)
    check("Export presets: over-length and wrong-shape videos are warned",
          any("too long" in text for text in short_warn)
          and any("wants 9:16" in text for text in aspect_warn)
          and not omp.platform_warnings("Vimeo", 600, 1920, 1080),
          (short_warn, aspect_warn))

    class _WarnProject:
        title = "Too long"
        width = 1080
        height = 1920

        def duration_seconds(self):
            return 400.0

    warn_dialog = omp.PublishDialog(_WarnProject(), win.video_workspace)
    warn_dialog.combo_platform.setCurrentText("YouTube Shorts")
    warn_dialog._update_name()
    warn_text = warn_dialog.lbl_warning.text()
    warn_limits = warn_dialog.lbl_limits.text()
    warn_visible = not warn_dialog.lbl_warning.isHidden()
    warn_dialog.close()
    clean_dialog = omp.PublishDialog(_WarnProject(), win.video_workspace)
    clean_dialog.combo_platform.setCurrentText("YouTube")
    clean_dialog._update_name()
    clean_warn = clean_dialog.lbl_warning.text()
    clean_visible = not clean_dialog.lbl_warning.isHidden()
    clean_dialog.close()
    check("Export presets: the Publish window shows limits and the warning",
          "3 min" in warn_limits and "too long" in warn_text
          and warn_visible and clean_warn == "" and not clean_visible,
          (warn_limits, warn_text, warn_visible, clean_warn, clean_visible))

    # --- voice clean-up chain --------------------------------------------
    rate_test = 44100
    tt = np.arange(rate_test * 2, dtype=np.float64) / rate_test
    noise = np.random.default_rng(7).normal(0, 0.01, len(tt))
    voice_in = (0.20 * np.sin(2 * np.pi * 220.0 * tt)
                + 0.18 * np.sin(2 * np.pi * 30.0 * tt) + noise)
    voice_in = np.stack([voice_in, voice_in], axis=1).astype(np.float32)
    voice_out, clean_report = creator.clean_voice(voice_in, rate_test)
    def _band_level(data, freq):
        mono = np.asarray(data, np.float64)[:, 0]
        spectrum = np.abs(np.fft.rfft(mono))
        freqs = np.fft.rfftfreq(len(mono), 1.0 / rate_test)
        band = (freqs > freq * 0.8) & (freqs < freq * 1.2)
        return float(spectrum[band].max())
    in_rumble = _band_level(voice_in, 30.0)
    out_rumble = _band_level(voice_out, 30.0)
    check("Voice clean-up: one pass cuts rumble, keeps the voice and limits the peak",
          voice_out.shape == voice_in.shape
          and clean_report.get("steps") == 4
          and out_rumble < in_rumble * 0.2
          and _band_level(voice_out, 220.0) > 1.0
          and float(np.max(np.abs(voice_out))) <= 0.895,
          (in_rumble, out_rumble, float(np.max(np.abs(voice_out)))))
    clean_editor = omp.AudioEditor()
    clean_editor.load_data(voice_in.copy(), rate_test, None, "Voice take")
    before_clean = clean_editor.data.copy()
    clean_ok = clean_editor.clean_voice()
    audio_buttons = [b.text() for b in clean_editor.findChildren(omp.QPushButton)]
    check("Voice clean-up: the audio editor has the one-click button",
          clean_ok and len(clean_editor.undo_stack) == 1
          and not np.array_equal(before_clean, clean_editor.data)
          and "Clean Up Voice" in audio_buttons
          and "Sound Effects..." in audio_buttons,
          (clean_ok, len(clean_editor.undo_stack),
           "Clean Up Voice" in audio_buttons))
    clean_label = clean_editor.lbl_loudness.text()
    clean_editor.measure_current_loudness()
    measured_label = clean_editor.lbl_loudness.text()
    measured_now = omp.measure_lufs(clean_editor.data, rate_test)
    check("Voice clean-up: the result matches the Measure Loudness meter",
          clean_label == measured_label and "Loudness:" in clean_label
          and abs(measured_now - (-14.0)) <= 2.0,
          (clean_label, measured_label, measured_now))
    clean_editor.close()

    # --- sound effects library -------------------------------------------
    sfx_names = [key for _label, key in creator.sound_effect_names()]
    sfx_ok = all(tag in sfx_names
                 for tag in ("whoosh", "click", "pop", "riser"))
    sfx_shapes = {}
    for tag in sfx_names:
        sound = creator.make_sound_effect(tag, 44100)
        sfx_shapes[tag] = sound.shape
        if (sound.ndim != 2 or sound.shape[1] != 2 or sound.shape[0] < 100
                or not np.all(np.isfinite(sound))
                or float(np.max(np.abs(sound))) < 0.1):
            sfx_ok = False
    check("Sound effects: whooshes, clicks, pops and risers are built in",
          sfx_ok and len(sfx_names) >= 4, sfx_shapes)
    sfx_dialog = creator.SoundEffectsDialog(None)
    pop_index = sfx_dialog.combo_effect.findData("pop")
    sfx_dialog.combo_effect.setCurrentIndex(pop_index)
    sfx_dialog._choose("new")
    sfx_values = sfx_dialog.values()
    sfx_dialog.close()
    sfx_editor = omp.AudioEditor()
    real_sfx_dialog = creator.SoundEffectsDialog

    class _FakeSfxDialog:
        def __init__(self, *a, **k):
            pass

        def exec(self):
            return omp.QDialog.DialogCode.Accepted

        def values(self):
            return {"key": "click", "target": "current"}

    creator.SoundEffectsDialog = _FakeSfxDialog
    try:
        sfx_label = sfx_editor.open_sound_effects()
    finally:
        creator.SoundEffectsDialog = real_sfx_dialog
    check("Sound effects: the picker returns an effect and inserts it",
          sfx_values == {"key": "pop", "target": "new"}
          and sfx_label == "Click" and sfx_editor.data is not None
          and len(sfx_editor.data) > 100
          and sfx_editor.data.shape[1] == 2,
          (sfx_values, sfx_label,
           None if sfx_editor.data is None else sfx_editor.data.shape))
    sfx_editor.close()

    # --- caption styles --------------------------------------------------
    style_project = omp.VideoProject(1080, 1920)
    style_project.title = "Style test"
    style_project.add_caption("hello there friends today", 1.0, 5.0, "caption")
    style_project.add_caption("second line", 6.0, 8.0, "caption")
    words_count = creator.apply_caption_style(style_project, "words", "#facc15")
    words_caps = [dict(cap) for cap in style_project.captions]
    boxed_count = creator.apply_caption_style(style_project, "boxed", "#facc15")
    boxed_caps = [dict(cap) for cap in style_project.captions]
    check("Caption styles: Word Highlight splits a line into word chunks",
          words_count == 3 and len(words_caps) == 3
          and words_caps[0]["text"] == "hello there"
          and words_caps[1]["text"] == "friends today"
          and words_caps[2]["text"] == "second line"
          and words_caps[0]["start"] == 1.0
          and abs(words_caps[-1]["end"] - 8.0) < 0.01
          and all(cap.get("box_color") == "#facc15"
                  for cap in words_caps),
          (words_count, [c.get("text") for c in words_caps]))
    check("Caption styles: Boxed and Bold Pop update every caption",
          boxed_count == 3
          and all(cap.get("background") == "solid"
                  and cap.get("box_color") == "#000000"
                  and cap.get("bold") for cap in boxed_caps)
          and creator.apply_caption_style(style_project, "bold_pop") == 3
          and all(cap.get("outline") == 5 and cap.get("uppercase")
                  for cap in style_project.captions),
          [(c.get("background"), c.get("outline"))
           for c in style_project.captions])
    caption_menu = [a.text() for a in win.m_video.actions()
                    if a.text() == "Caption Styles"]
    check("Caption styles: the Video menu lists the three styles",
          bool(caption_menu) and all(
              label in [a.text() for a in win.m_video.actions()]
              for label in ("Publish Checklist...", "Caption Styles"))
          and [label for label, _k in creator.CAPTION_STYLE_PRESETS]
          == ["Bold Pop", "Boxed", "Word Highlight"],
          creator.CAPTION_STYLE_PRESETS)

    # --- talking-head helpers --------------------------------------------
    th_audio_rate = 8000
    th_t = np.arange(int(th_audio_rate * 4.0)) / float(th_audio_rate)
    th_audio = 0.2 * np.sin(2 * np.pi * 220.0 * th_t)
    th_audio[int(th_audio_rate * 1.0):int(th_audio_rate * 2.0)] = 0.0
    th_gaps = creator.silence_ranges(th_audio, th_audio_rate,
                                     threshold_db=-40.0, min_silence=0.35,
                                     pad=0.08)
    check("Silence trim: quiet gaps longer than the minimum are found",
          len(th_gaps) == 1 and abs(th_gaps[0][0] - 1.08) < 0.06
          and abs(th_gaps[0][1] - 1.92) < 0.06,
          th_gaps)
    th_frames = ([np.zeros((18, 32), np.float32) for _ in range(5)]
                 + [np.ones((18, 32), np.float32) for _ in range(5)])
    th_cuts = creator.scene_cut_positions(th_frames, threshold=0.3)
    check("Jump cuts: a fast picture change marks a cut point",
          th_cuts == [5], th_cuts)
    head_arr = np.zeros((90, 160, 3), np.uint8)
    head_arr[:, :] = (20, 40, 90)
    head_arr[25:70, 100:135] = (218, 165, 132)
    head_path = os.path.join(creator_dir, "head.png")
    Image.fromarray(head_arr).save(head_path)
    subject_x = creator.estimate_subject_x(head_arr)
    check("Auto reframe: the speaker point is found from the picture",
          abs(subject_x - 0.734) < 0.08, subject_x)
    # The focus point sits in the middle of the crop and clamps at the edges.
    focus_arr = np.zeros((90, 160, 3), np.uint8)
    focus_arr[:, :] = (0, 0, 40)
    focus_arr[:, 112:124] = (240, 40, 20)
    focus_crop = omp.fit_frame_cover_focus(
        focus_arr, 90, 160, 118.0 / 160.0)
    focus_weights = np.clip(
        focus_crop[:, :, 0].astype(np.float32) - 40.0, 0.0, None).mean(axis=0)
    focus_middle = float((focus_weights * np.arange(90)).sum()
                         / max(1e-6, float(focus_weights.sum())))
    edge_arr = np.zeros((90, 160, 3), np.uint8)
    edge_arr[:, :80] = (220, 40, 40)
    edge_arr[:, 80:] = (40, 40, 220)
    left_crop = omp.fit_frame_cover_focus(edge_arr, 90, 160, 0.0)
    right_crop = omp.fit_frame_cover_focus(edge_arr, 90, 160, 1.0)
    left_clamped = np.array_equal(
        left_crop, omp.fit_frame_cover_focus(edge_arr, 90, 160, -2.0))
    right_clamped = np.array_equal(
        right_crop, omp.fit_frame_cover_focus(edge_arr, 90, 160, 2.0))
    left_px = [int(v) for v in left_crop[80, 45]]
    right_px = [int(v) for v in right_crop[80, 45]]
    check("Auto reframe: the focus point is centered in the crop and clamped",
          abs(focus_middle - 45.0) <= 1.5
          and left_px[0] > 150 and left_px[2] < 100
          and right_px[2] > 150 and right_px[0] < 100
          and left_clamped and right_clamped,
          (focus_middle, left_px, right_px, left_clamped, right_clamped))
    # OpenCV face detection is tried first; the colour estimate is the fallback.
    class _FakeCascade:
        def detectMultiScale(self, gray, **kwargs):
            return np.array([[100, 20, 30, 30], [10, 20, 10, 10]])
    real_cascade = creator._face_cascade
    creator._face_cascade = lambda: _FakeCascade()
    try:
        face_x = creator.estimate_subject_x(head_arr)
        creator._face_cascade = lambda: None
        fallback_x = creator.estimate_subject_x(head_arr)
    finally:
        creator._face_cascade = real_cascade
    check("Auto reframe: face detection runs before the fallback estimate",
          abs(face_x - 0.71875) < 0.01 and abs(fallback_x - 0.734) < 0.08,
          (face_x, fallback_x))
    # Trim the silence from an image timeline and close the holes.
    trim_project = omp.VideoProject(1920, 1080)
    trim_project.title = "Trim test"
    trim_project.add_image_clip(head_path, seconds=3.0)
    trim_project.add_caption("after silence", 2.2, 2.9)
    overlay_clip = trim_project.add_image_clip(head_path, seconds=0.5,
                                               track="overlay", start=75)
    trim_t = np.arange(int(th_audio_rate * 3.0)) / float(th_audio_rate)
    trim_audio = 0.2 * np.sin(2 * np.pi * 220.0 * trim_t)
    trim_audio[int(th_audio_rate * 1.0):int(th_audio_rate * 2.0)] = 0.0
    trim_stereo = np.stack([trim_audio, trim_audio], axis=1).astype(np.float32)
    trim_project.build_audio = lambda total_seconds, rate=48000: (
        trim_stereo, th_audio_rate)
    trim_report = trim_project.trim_silence(threshold_db=-40.0,
                                            min_silence=0.35, pad=0.08)
    trim_clips = list(trim_project.clips)
    trim_ok = (trim_report.get("cuts") == 1
               and 0.7 < trim_report.get("removed_seconds", 0.0) < 1.0
               and len(trim_clips) == 2
               and trim_clips[1].start == trim_clips[0].end_frame()
               and 60 <= trim_project.end_frame() <= 68
               and bool(trim_project.captions)
               and trim_project.captions[0]["start"] < 2.0
               and overlay_clip.start == 49)
    check("Silence trim: silent gaps are cut and clips, text and PIP are moved",
          trim_ok,
          (trim_report, [(c.start, c.length()) for c in trim_clips],
           trim_project.end_frame(), trim_project.captions,
           overlay_clip.start))
    trim_project.close()
    # Jump cuts split a clip when the picture changes fast.
    cut_clip = omp.VideoClip("fake-take.mp4", "video", start=0, in_frame=0,
                             out_frame=60, label="Take 1", track="main")
    cut_clip.fps = 30.0
    cut_clip.timeline_fps = 30.0
    cut_clip.source_count = 60
    cut_clip.source_width = 160
    cut_clip.source_height = 90
    cut_clip.focus_x = 0.7
    cut_clip.background_blur = 25.0
    cut_project = omp.VideoProject(640, 360)
    cut_project.fps = 30.0
    cut_project.clips = [cut_clip]

    def _fake_cut_frame(clip, local, size=None):
        arr = np.zeros((90, 160, 3), np.uint8)
        if local >= 30:
            arr[:] = 255
        return arr

    cut_project._source_frame = _fake_cut_frame
    cut_marks = cut_project.detect_jump_cuts(threshold=0.3, samples=90)
    cut_pieces = list(cut_project.clips)
    check("Jump cuts: the main clip splits where the picture changes",
          cut_marks == [30] and len(cut_pieces) == 2
          and cut_pieces[0].length() == 30
          and cut_pieces[1].start == 30
          and cut_pieces[1].length() == 30
          and all(abs(c.focus_x - 0.7) < 0.001
                  and abs(c.background_blur - 25.0) < 0.001
                  for c in cut_pieces),
          (cut_marks, [(c.start, c.length()) for c in cut_pieces]))
    cut_project.close()
    # Auto 9:16 reframe finds the speaker and crops around them.
    reframe_project = omp.VideoProject(1920, 1080)
    reframe_project.title = "Reframe test"
    reframe_project.add_image_clip(head_path, seconds=1.0)
    reframe_focus = reframe_project.auto_reframe_916()
    reframe_clip = reframe_project.clips[0]
    reframe_frame = reframe_project.render_frame(
        0, (180, 320), with_captions=False, with_watermark=False)
    centre_rgb = [int(v) for v in reframe_frame[160, 90]]
    check("Auto reframe: a vertical frame is made and follows the speaker",
          (reframe_project.width, reframe_project.height) == (1080, 1920)
          and abs(reframe_clip.focus_x - 0.734375) < 0.03
          and bool(reframe_focus)
          and reframe_frame.shape[:2] == (320, 180)
          and centre_rgb[0] > centre_rgb[1] > centre_rgb[2]
          and centre_rgb[0] > 140,
          ((reframe_project.width, reframe_project.height),
           reframe_clip.focus_x, reframe_frame.shape, centre_rgb))
    reframe_project.close()
    # Background blur fills the empty sides with a soft copy of the picture.
    yy, xx = np.indices((90, 160))
    tiles = ((xx // 2 + yy // 2) % 2)[:, :, None]
    checker = np.where(tiles == 0, 30, 230).astype(np.uint8)
    checker = np.repeat(checker, 3, axis=2)
    blur_path = os.path.join(creator_dir, "checker.png")
    Image.fromarray(checker).save(blur_path)
    blur_project = omp.VideoProject(1080, 1920)
    blur_project.title = "Blur test"
    blur_clip = blur_project.add_image_clip(blur_path, seconds=1.0)
    sharp_render = blur_project._render_clip(blur_clip, 0, (360, 640))
    blur_applied = blur_project.blur_background(70)
    soft_render = blur_project._render_clip(blur_clip, 0, (360, 640))
    sharp_edge = float(np.mean(np.abs(np.diff(
        sharp_render[2:6].astype(np.float32), axis=1))))
    soft_edge = float(np.mean(np.abs(np.diff(
        soft_render[2:6].astype(np.float32), axis=1))))
    check("Background blur: the side bars show a soft copy of the picture",
          blur_applied == 1 and abs(blur_clip.background_blur - 70.0) < 0.001
          and soft_render.shape == sharp_render.shape == (640, 360, 3)
          and soft_edge < sharp_edge * 0.6
          and not np.array_equal(sharp_render, soft_render),
          (blur_applied, sharp_edge, soft_edge))
    same_project = omp.VideoProject(160, 90)
    same_project.title = "Same shape blur test"
    same_clip = same_project.add_image_clip(blur_path, seconds=1.0)
    same_sharp = same_project._render_clip(same_clip, 0, (160, 90))
    same_clip.background_blur = 70.0
    same_soft = same_project._render_clip(same_clip, 0, (160, 90))
    same_project.close()
    same_clear = (same_sharp.shape == same_soft.shape == (90, 160, 3)
                  and np.array_equal(same_sharp, same_soft))
    check("Background blur: a clip with the project frame shape stays sharp",
          same_clear, (same_sharp.shape, same_soft.shape,
                       float(np.mean(np.abs(
                           same_sharp.astype(np.float32)
                           - same_soft.astype(np.float32))))))
    blur_project.close()
    head_menu = next((a.menu() for a in win.m_video.actions()
                      if a.text() == "Talking-Head Helpers"), None)
    head_labels = ([a.text() for a in head_menu.actions()]
                   if head_menu is not None else [])
    check("Talking-head helpers: the Video menu lists the four tools",
          all(label in head_labels for label in (
              "Jump Cuts", "Trim Silence", "Auto Reframe to 9:16",
              "Blur Background"))
          and all(callable(getattr(win.video_workspace, name, None))
                  for name in ("helper_jump_cuts", "helper_trim_silence",
                               "helper_auto_reframe", "helper_blur_background")),
          head_labels)

    # --- publish checklist -----------------------------------------------
    check_project = omp.VideoProject(1080, 1920)
    empty_report = creator.publish_checklist(check_project)
    check_project.title = "My Short"
    picture_path = os.path.join(creator_dir, "still.png")
    Image.fromarray(np.full((90, 160, 3), 120, np.uint8)).save(picture_path)
    check_project.add_image_clip(picture_path, seconds=4.0)
    check_project.add_caption("Hello", 0.0, 2.0)
    ready_report = creator.publish_checklist(check_project)
    labels = [item["label"] for item in ready_report["items"]]
    over_report = creator.publish_checklist(None, "YouTube Shorts")
    check_project.close()
    check("Publish checklist: title, clips, captions, sound and length are checked",
          len(empty_report["items"]) >= 5
          and dict((item["label"], item["ok"]) for item in empty_report["items"])["Clips"] is False
          and ready_report["ready"] is True
          and all(name in labels for name in ("Title", "Clips", "Captions",
                                               "Audio", "Length"))
          and any("No video project" in item["detail"]
                  for item in over_report["items"]),
          (labels, ready_report["ready"], empty_report["items"]))
    check_project2 = omp.VideoProject(1080, 1920)
    check_project2.title = "Over length"
    check_project2.add_image_clip(picture_path, seconds=400.0)
    over_ready = creator.publish_checklist(check_project2, "YouTube Shorts")
    check_project2.close()
    check("Publish checklist: an over-length video is not ready to publish",
          over_ready["ready"] is False
          and any("too long" in text for text in over_ready["warnings"]),
          over_ready["warnings"])

    # --- resume workspace -------------------------------------------------
    old_ws_index = win.workspace_index_path
    old_ws_dir = win.workspace_dir
    old_resume = win.resume_workspace
    try:
        win.workspace_index_path = os.path.join(creator_dir, "workspace.json")
        win.workspace_dir = os.path.join(creator_dir, "workspace")
        win.resume_workspace = True
        file_menu = [a for a in win.menuBar().actions()
                     if a.text() == "&File"][0].menu()
        file_items = [a.text() for a in file_menu.actions()
                      if not a.isSeparator()]
        win._set_resume_tabs(False)
        pref_off = (win.resume_workspace is False
                    and win._workspace_resume_enabled() is False) if os.path.exists(win.workspace_index_path) else (win.resume_workspace is False)
        win._set_resume_tabs(True)
        check("Resume workspace: the File menu and start-up choice are there",
              "Resume Last Workspace" in file_items
              and "Reopen Tabs at Start" in file_items
              and pref_off and win.resume_workspace is True,
              (file_items[-8:], pref_off, win.resume_workspace))
        docs_before_ws = len(win.docs)
        win._ask_unsaved = lambda *a, **k: True
        ws_video = win.open_starter_template("short")
        for _ in range(3):
            app.processEvents()
        ws_saved = win._save_workspace()
        entries = win._workspace_entries()
        kinds = {entry.get("kind") for entry in entries}
        check("Resume workspace: all open tabs are saved with their snapshots",
              ws_saved and len(entries) >= 2
              and "video" in kinds
              and all(os.path.isfile(entry["file"]) for entry in entries)
              and os.path.isfile(win.workspace_index_path),
              (ws_saved, len(entries), kinds))
        docs_before_restore = len(win.docs)
        restored_ws = win._restore_workspace(quiet=True)
        restored_status = win.status_label.text()
        for _ in range(4):
            app.processEvents()
        restored_kinds = [getattr(d, "kind", "image") for d in win.docs[
            docs_before_restore:]]
        check("Resume workspace: the saved tabs open again",
              restored_ws
              and len(win.docs) >= docs_before_restore + len(entries) - 1
              and len(restored_kinds) >= len(entries) - 1
              and "video" in restored_kinds
              and restored_status.startswith("Workspace restored:"),
              (restored_ws, len(entries), len(restored_kinds),
               restored_kinds, restored_status))
        while len(win.docs) > docs_before_ws:
            win.close_tab(len(win.docs) - 1)
    finally:
        win._ask_unsaved = old_ask_unsaved
        win.workspace_index_path = old_ws_index
        win.workspace_dir = old_ws_dir
        win.resume_workspace = old_resume
        win._refresh_profile_menu()
        win.profiles = old_profiles
        win.profiles_path = old_profiles_path
        omp.BRAND_FILE = old_brand_file
        win.brand = old_brand
        win._sync_brand_toggle()

    done = {name for name, _ok in RESULTS}
    missing = [(line, label) for line, label in check_sites()
               if label not in done]
    for line, label in missing:
        print(f"SKIP  {label}  (line {line}, not run here)")
    failed = [name for name, ok in RESULTS if not ok]
    total = len(RESULTS) + len(missing)
    print()
    print(f"{len(RESULTS) - len(failed)} of {total} checks passed"
          + (f", {len(missing)} skipped." if missing else "."))
    if failed:
        print("Failed: " + "; ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    code = main()
    sys.exit(code)
