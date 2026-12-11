"""Make docs/frame-3d.png: the 3D tab with the FreeCAD menu bar and a plane picked.

Run from the repo root:
    python tools/screenshot_3d.py

The window never shows on screen. It is grabbed as a picture.
The picture is the client area only: no title bar and no window border.
"""

import importlib.util
import os
import sys

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "docs", "frame-3d.png")

spec = importlib.util.spec_from_file_location("omp", os.path.join(ROOT, "omnipixel-v5.py"))
omp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(omp)

app = QApplication(sys.argv)
win = omp.OmniPixelApp()

scene = omp.Scene3D()
pad = omp.Obj3D("prism", "Pad")
pad.profile = [(-30.0, -30.0), (30.0, -30.0), (30.0, 30.0), (-30.0, 30.0)]
pad.size = [60.0, 60.0, 20.0]
pad.pos = [0.0, 0.0, 10.0]
pad.pad_source = "Sketch 1"
pad.pad_depth = 20.0
pad.assembly = "Body"
pad.color = "#93c5fd"
scene.objects.append(pad)

pocket = omp.Obj3D("prism", "Pocket")
pocket.profile = [(-10.0, -10.0), (10.0, -10.0), (10.0, 10.0), (-10.0, 10.0)]
pocket.size = [20.0, 20.0, 20.0]
pocket.pos = [0.0, 0.0, 10.0]
pocket.pad_source = "Sketch 1"
pocket.pad_depth = 20.0
pocket.hole = True
pocket.assembly = "Body"
scene.objects.append(pocket)

scene.assemblies["Body"] = {"visible": True}
scene.selected = 0
scene.touch()

editor = win._open_object_editor(scene, "Body Demo")
win.resize(1500, 980)
win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
win.show()
for _ in range(8):
    app.processEvents()

editor.refresh()
plane = None
for top_index in range(editor.tree.topLevelItemCount()):
    top = editor.tree.topLevelItem(top_index)
    for child_index in range(top.childCount()):
        node = top.child(child_index)
        for sub_index in range(node.childCount()):
            if node.child(sub_index).text(0) == "XZ_Plane":
                plane = node.child(sub_index)
                top.setExpanded(True)
                node.setExpanded(True)
if plane is not None:
    editor.tree.setCurrentItem(plane)
    plane.setSelected(True)
    editor._tree_selection_changed()
for _ in range(8):
    app.processEvents()

win.grab().save(OUT)
print("saved:", OUT, os.path.getsize(OUT))
print("info:", editor.info.text())
