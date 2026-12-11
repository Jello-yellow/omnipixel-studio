# The 3D tab, laid out after FreeCAD

The 3D tab copies the FreeCAD window and its main workflow. These FreeCAD
files were read:

```
src/Mod/PartDesign/Gui/Workbench.cpp   toolbars and menus of Part Design
src/Mod/PartDesign/Gui/Command.cpp     the commands behind each tool
src/Mod/Sketcher/Gui/Workbench.cpp     the Sketcher toolbars
src/Gui/ComboView.cpp                  the Model and Tasks panel
```

## Copied

| FreeCAD | In the 3D tab |
| --- | --- |
| Workbench picker in the toolbar area | `Workbench:` box: Part Design, Sketcher, Part |
| Toolbars per workbench | one toolbar page per workbench, with the FreeCAD toolbar names |
| "Part Design Helper Features" | Create Sketch, Check Geometry |
| "Part Design Modeling Features" | Additive Box, Cylinder, Sphere, Cone, Torus, Pad, Pocket, Hole, Boolean |
| "Part Design Dress-Up Features" | Fillet, Chamfer, Thickness |
| "Part Booleans" | Cut |
| The `Part Design` and `Sketch` menus | two menus in the main menu bar, shown only while a 3D tab is open |
| Combo view: Model and Tasks | left panel with `Model` and `Tasks` |
| Model tree: Body, features, Origin planes | tree with the body, its shapes, `Origin` > `XY_Plane`, `XZ_Plane`, `YZ_Plane` |
| Property view, Data and View tabs | `Data` and `View` tables |
| Task panel with the numbers of the tool | `Tasks` tab: Placement, Angle, Length, Dress-Up, Feature depth, Sketch, Snap |
| Sketch curves drawn in the view | green sketch outlines in the 3D view |
| Sketcher constraints and degrees of freedom | a constraint list, a solver, and a DoF line with the solve error |
| Pad and Pocket from a sketch | Pad adds a prism from the sketch outline; Pocket cuts it in the built solid |
| Double-click a feature to edit it | double-click opens the Tasks tab; the depth box builds a pad again |
| Navigation cube | a small cube in the top-right corner; press Top, Front or Right |
| Status line | status line: shapes, triangles, bodies, undo steps |

## How the Sketcher works

`Sketch2D` holds points, lines, circles and constraints. `solve()` runs a
least-squares fit of the constraints and reports the degrees of freedom.

Constraints: fixed point, horizontal, vertical, distance, radius.

A rectangle gets a fixed corner, two horizontal and two vertical constraints,
and two distance constraints, so it solves to 0 DoF. A circle gets a fixed
centre and a radius constraint. A polygon is fixed point by point.

The Tasks tab lists every constraint. Pick one and press **Delete Constraint**:
the sketch solves again with fewer constraints and the DoF line goes up. Add a
line with **Line** for extra geometry.

**Pad** and **Pocket** use the closed outline of the sketch on its plane
(XY, XZ or YZ) and extrude it by the **Pad** number. A Pad is a solid, a Pocket
is a hole. The volume is reported in the status line.

The view shows the pad and the pocket as two shapes. The cut is made when the
solid is built for STL or OBJ export, with the same voxel cut that Combine uses.
A test checks the exported volume: a 30 x 20 x 16 pad with a 12 mm hole gives
7697 mm3 against 7790 mm3 ideal, a 1.2 % difference from the voxel size.

## The FreeCAD engine

**Exact Solid** in the Part Design toolbar (and in the Part Design menu) sends
pads and pockets to FreeCAD itself. The app writes a small Python script, runs
`FreeCADCmd.exe` on it, and takes the STL back into the 3D tab. The script also
saves a STEP file beside the script.

- The app finds FreeCAD in this order: a `freecad` folder beside the app, then
  `FreeCADCmd` on the PATH, then `Program Files` (FreeCAD 1.1, 1.0, 0.21, 0.20)
  and the usual Linux and macOS places.
- When FreeCAD is missing, the status line says so and nothing else changes.
- The installer copies a `freecad` folder from the build folder when it exists
  (`skipifsourcedoesntexist`). Put a FreeCAD install there before building to
  ship the engine with the app.
- The app shows the engine state on the tab: "FreeCAD engine: FreeCADCmd.exe",
  or "not found" with the advice to install it.
- Measured with FreeCAD 1.1 on Windows: a 60 x 60 x 20 pad with a 20 x 20 pocket
  came back as 32 triangles and **64000.0 mm3** (the exact answer), with a
  11864-byte STEP file. The check is in the suite and runs when an engine is
  present.
- A stand-in program tests the app side without FreeCAD: 12 triangles,
  1000.0 mm3.
- `build_exe.ps1 -FreeCAD "C:\Program Files\FreeCAD 1.1"` copies the engine into
  the build and the installer. The engine is 2.2 GB on disk.

## Open in FreeCAD

**Open in FreeCAD** in the Part Design toolbar and menu takes the next step: it
saves the pads and pockets as a real `.FCStd` document with the FreeCAD engine,
then starts FreeCAD's own window on that file. From there every FreeCAD tool
works as in FreeCAD: fillets, patterns, the Sketcher, STEP export, the TechDraw
workbenches, and all 33 workbenches.

- The app finds the window program (`FreeCAD.exe`) beside itself, on the PATH,
  or in Program Files, in the same order as the console program.
- The document opening was measured: 2431 bytes, and a second FreeCAD session
  read back `docvolume 64000.0` for the 60 x 60 x 20 pad with its pocket.
- The window itself was not opened during a check, because that would take over
  the user's screen. The call is one `subprocess.Popen` with the saved file.
- To come back after you edit in FreeCAD: in FreeCAD use **File > Export > STL**,
  then press **Import** in this app. STL is a mesh, so the app shows the finished
  shape, not the pad and pocket history.

![The 3D tab after a click on XZ_Plane](frame-3d.png)

*The 3D tab on a 3D document: FreeCAD menu bar, FreeCAD toolbar groups, and
`XZ_Plane` picked after a click in the tree. Client area only; no title bar.
Make it again with `python tools/screenshot_3d.py`.*

## Menu bar and Origin planes

On a 3D tab the menu bar takes FreeCAD's names and order, from the source
(`src/Gui/Workbench.cpp` and `src/Mod/PartDesign/Gui/Workbench.cpp`):

`File, Edit, View, Tools, Macro, Sketch, Part Design, Windows, Help`

- The image menus (`Image`, `Layer`, `Select`, `Filter`, `Convert`, `Mode`,
  `Workstation`) hide on a 3D tab and come back on an image tab.
- `Macro` has the FreeCAD engine commands. `Windows` has the 3D editor and the
  speed dialog. `Help` has `FreeCAD Website` and `About FreeCAD`.
- A Body's `Origin` has `XY_Plane`, `XZ_Plane` and `YZ_Plane` as picks. A pick
  sets the sketch plane, and the status line says what to press next.
- Toolbar groups use FreeCAD's names from
  `src/Mod/PartDesign/Gui/Workbench.cpp`: `Part Design Helper Features`,
  `Part Design Modeling Features`, `Part Design Dress-Up Features`; from the
  Sketcher: `Sketcher Geometries`, `Sketcher Constraints`, `Sketcher Tools`;
  from Part: `Part Primitives`, `Part Booleans`.

## How close the tab is to FreeCAD

The tab copies FreeCAD's frame and its common tools. It is not a copy of the
FreeCAD program. Read and edit in the tab, then use **Exact Solid** for the true
geometry, or **Open in FreeCAD** for the full program.

Items still missing in the tab: icons, the property editor's unit dropdowns, the
`X_Axis`, `Y_Axis` and `Z_Axis` children of `Origin`, and the
`Part Design Transformation Features` group (Mirrored, LinearPattern,
PolarPattern, MultiTransform), because the tab has no pattern tools.

On a 3D tab the `File` menu holds `New 3D Object`, `Open 3D Object...`,
`Import STL / OBJ...`, `Export STL...` and `Export OBJ...`. The `View` menu holds
`Fit All`, `Isometric`, `Front`, `Top` and `Right`. Both hide again on an image
tab, and the image menu order comes back.

## Not copied yet

- **Dragging sketch points in the view with the mouse.** The numbers and the
  solver set the sketch.
- **The full constraint set** of FreeCAD: parallel, perpendicular, tangent,
  symmetric, angle, equality, block. We have fixed, horizontal, vertical,
  distance and radius.
- **Loft, Pipe, Helix, Mirrored, Linear and Polar patterns, MultiTransform,
  Datum planes and lines, ShapeBinder, Clone, Hole with a thread table.**
- **One task dialog per command with OK and Cancel.** All numbers sit in one
  Tasks panel, with Rebuild for the picked pad.
- **Bodies that stack features in order.** A pad and a pocket are separate
  shapes in the body; FreeCAD applies them one after the other.
