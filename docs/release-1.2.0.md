OmniPixel Studio 1.2.0 makes the 3D Object Editor act and look like FreeCAD.

## What is new

- **The 3D toolbars really move, float and dock.** The 3D tab is now a main
  window with real `QToolBar` strips, as FreeCAD has. Drag the dotted grip to
  move a toolbar along a row. Drag it off the window to float it in its own
  small window and put it back. Drop it on any side to dock it there, where it
  turns into a column. The toolbar row wraps when the window is narrow.
- **The model tree draws the FreeCAD way.** No header, 16 px FreeCAD icons, a
  bold body row, and FreeCAD's translucent `TreeActiveColor` block on the
  picked name.
- **The property tables draw the FreeCAD way.** A thin line at the right and at
  the bottom of each cell, and the rows grouped under bold bands: `Base`,
  `Dimensions`, `Placement`, `Angle` and `Shape`. Long names stay readable.
- **The status bar is a real `QStatusBar`**, with the `Start` button, the
  message, the engine line and the `CAD` and `Dimension` boxes.
- The 3D toolbars keep their place when you change the workbench.

## Notes

- The FreeCAD icons are in `assets/freecad-icons/`.
- The test suite of the 3D tab and the editor passes: 170 of 170 checks.
- Windows only. The installer has the FreeCAD engine inside it.
