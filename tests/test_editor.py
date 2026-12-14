"""Headless checks for OmniPixel Studio.

Run:  python tests/test_editor.py

Every test prints PASS or FAIL. The script exits with code 1 if one test fails.
The window is never shown; Qt runs in the "offscreen" mode.
"""

import ast
import os
import subprocess
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import importlib.util

spec = importlib.util.spec_from_file_location("omp", os.path.join(ROOT, "omnipixel-v5.py"))
omp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(omp)
sys.excepthook = sys.__excepthook__

import numpy as np
from PIL import Image
from PyQt6.QtCore import Qt, QPoint, QEvent, QBuffer
from PyQt6.QtGui import QKeyEvent, QContextMenuEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import (QApplication, QComboBox, QFileDialog, QInputDialog,
                             QMessageBox, QPushButton)

TMP = tempfile.mkdtemp(prefix="omp_tests_")
RESULTS = []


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

    app = QApplication(sys.argv)
    win = omp.OmniPixelApp()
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

    check("a small computer starts in Fast mode, a roomy one in Balanced",
          omp.default_performance_mode(2, 4.0) == "fast"
          and omp.default_performance_mode(8, 4.0) == "fast"
          and omp.default_performance_mode(16, 32.0) == "balanced"
          and omp.DEFAULT_PERFORMANCE in omp.PERFORMANCE_LABELS,
          (omp.DEFAULT_PERFORMANCE, omp.RAM_GB, omp.CPU_CORES))

    saved_gpu = dict(omp.GPU_INFO)
    saved_gpu_on = omp.GPU_COLOUR_ON["on"]
    saved_gpu_limit = omp.GPU_MIN_PIXELS
    if omp.GPU_INFO["torch"] is None:
        check("no PyTorch means the CPU does the colour work",
              omp.gpu_tone_colour(np.zeros((8, 8, 4), np.float32),
                                  dict(omp.DEFAULT_PARAMS)) is None)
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
        hue_stays_cpu = omp.gpu_tone_colour(shot, hue_params, min_pixels=0) is None
        omp.GPU_INFO.clear()
        omp.GPU_INFO.update(saved_gpu)
        omp.GPU_MIN_PIXELS = saved_gpu_limit
        level_gap = int(np.abs(cpu_result.astype(np.int32) -
                               card_result.astype(np.int32)).max())
        check("the card does the tone and colour like the CPU",
              level_gap <= 1, f"largest step {level_gap} of 255")
        check("a hue turn stays on the CPU", hue_stays_cpu)

    omp.GPU_COLOUR_ON["on"] = False
    win._save_tool_layout()
    omp.GPU_COLOUR_ON["on"] = True
    win._load_tool_layout()
    kept_gpu = omp.GPU_COLOUR_ON["on"] is False
    omp.GPU_COLOUR_ON["on"] = saved_gpu_on
    win._save_tool_layout()
    check("the graphics card choice is kept", kept_gpu, omp.GPU_INFO["ready"])

    speed_dialog = omp.PerformanceDialog("quality")
    check("the speed dialog offers three choices",
          len(speed_dialog.buttons) == 3 and speed_dialog.chosen() == "quality",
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
    hidden_names = {"&Image", "&Layer", "&Select", "F&ilter", "&Convert",
                    "&Mode", "&Workstation", "&Audio"}
    shown = [name for name in names_3d if name not in hidden_names]
    order_ok = shown == ["&File", "&Edit", "&View", "&Tools", "&Macro",
                         "&Sketch", "&Part Design", "&Windows", "&Help"]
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
          order_ok and drawn_3d == ["&File", "&Edit", "&View", "&Tools",
                                    "&Macro", "&Sketch", "&Part Design",
                                    "&Windows", "&Help"]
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
    record_window = omp.RecordDialog()
    wanted = ("pip install sounddevice" if omp.audio_input_backend() is None
              else "Microphone library")
    check("Recorder: the window tells the user what is needed",
          wanted in record_window.message.text(), record_window.message.text()[:40])
    record_window.close()

    win.audio_editor.clear_all()
    win.audio_editor.insert_recording(take, 22050)
    check("Audio: a take fills an empty sound",
          win.audio_editor.data is not None and len(win.audio_editor.data) == 200)
    win.audio_editor.clear_all()
    win.audio_editor.load_data(np.zeros((400, 1), np.float32), 22050, None, "Take test")
    win.audio_editor.sel = (100, 200)
    made = win.audio_editor.insert_recording(take, 22050)
    check("Audio: a take replaces the selection",
          made == 200 and len(win.audio_editor.data) == 500
          and win.audio_editor.sel == (100, 300),
          (made, len(win.audio_editor.data), win.audio_editor.sel))
    win.audio_editor.clear_all()
    check("Audio: the editor has a Record button",
          hasattr(win.audio_editor, "btn_record"))

    bar_menus = {a.text(): a.menu() for a in win.menuBar().actions()
                 if a.menu() is not None}
    layer_labels = [a.text() for a in all_actions(bar_menus["&Layer"])]
    check("Menu: the Layer menu offers adjustment layers",
          "Curves..." in layer_labels and "Edit Adjustment..." in layer_labels)
    mode_labels = [a.text() for a in all_actions(bar_menus["&Mode"])]
    check("Menu: Mode offers the keyframe timeline",
          "Keyframe Timeline..." in mode_labels)
    audio_labels = [a.text() for a in all_actions(bar_menus["&Audio"])]
    check("Menu: the Audio menu offers recording",
          "Record from Microphone..." in audio_labels)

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

    failed = [name for name, ok in RESULTS if not ok]
    print()
    print(f"{len(RESULTS) - len(failed)} of {len(RESULTS)} checks passed.")
    if failed:
        print("Failed: " + "; ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    code = main()
    sys.exit(code)
