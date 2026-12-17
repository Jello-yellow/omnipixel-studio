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
| Workbench picker in the toolbar area | a box in the first toolbar row: Part Design, Sketcher, Part |
| Toolbars per workbench | one set of toolbars per workbench, with the FreeCAD toolbar names |
| Toolbars that move, float and dock | each strip is a `QToolBar`: drag it, float it in its own window, dock it on any side |
| Toolbar buttons: icon only, tool name in a tooltip | the FreeCAD icon alone; the tool name shows as a tooltip |
| "File" toolbar | New, Open, Save, then Import, Export STL, Export OBJ, Clear All |
| "Edit" toolbar | Undo, Redo, a separator, Refresh |
| "View" toolbar | Fit all, Fit selection, Standard views, Align to selection, Draw style, Measure, Mass properties |
| "Structure" toolbar | Part, Group, Link, Var set, then Create Body, Ungroup, Show Body |
| "Help" toolbar | What's this? |
| "Part Design Helper Features" | Create Body, Create Sketch, Validate Sketch, Check Geometry, Create SubShapeBinder, Clone |
| "Part Design Modeling Features" | Pad, Revolution, Additive Loft, Additive Pipe, Additive Helix, Additive primitives, Pocket, Hole, Groove, Subtractive Loft, Subtractive Pipe, Subtractive Helix, Subtractive primitives, Boolean |
| "Part Design Dress-Up Features" | Fillet, Chamfer, Draft, Thickness, Defeaturing |
| "Part Design Transformation Features" | Mirrored, Linear Pattern, Polar Pattern, Circular Pattern, Path Pattern, Point Pattern, MultiTransform |
| Group buttons with a menu (primitives, sketches, views) | one icon with a menu of its tools, as in FreeCAD |
| "Part Booleans" | Cut |
| The `Part Design` and `Sketch` menus | two menus in the main menu bar, shown only while a 3D tab is open |
| Combo view: Model and Tasks | left panel 280 px wide with `Model`; `Tasks` appears only when a tool needs it |
| Document tabs at the bottom, with a `Start` tab | the tabs sit under the view; a fixed `Start` tab comes first and shows the start page |
| Model tree: Body, features, Origin planes | tree with the body, its shapes, `Origin` > `XY_Plane`, `XZ_Plane`, `YZ_Plane` |
| Property view, Data and View tabs | `Data` and `View` tables |
| Task panel with the numbers of the tool | `Tasks` tab: Placement, Angle, Length, Dress-Up, Feature depth, Sketch, Snap |
| Sketch curves drawn in the view | green sketch outlines in the 3D view |
| Sketcher constraints and degrees of freedom | a constraint list, a solver, and a DoF line with the solve error |
| Pad and Pocket from a sketch | Pad adds a prism from the sketch outline; Pocket cuts it in the built solid |
| Double-click a feature to edit it | double-click opens the Tasks tab; the depth box builds a pad again |
| Navigation cube | a small cube in the top-right corner; press Top, Front or Right |
| Status bar | a `Start` button, the message (shapes, triangles, bodies, undo steps), the FreeCAD engine line, and the `CAD` and `Dimension` boxes |
| Toolbar grip | a small dotted handle at the left of each toolbar; drag it to move the toolbar |
| Model tree look | FreeCAD colours, 16 px icons, bold body row, `TreeActiveColor` selection, no header |
| Property view look | two columns with thin lines, bold group rows `Base`, `Dimensions`, `Placement`, `Angle`, the picked row in the accent colour |
| Start page with New File, Recent Files and Examples | Start page on an empty 3D tab, with the same parts and dark look |

## The start page

An empty 3D tab shows the FreeCAD start page. It has three parts:

| Part | What it does |
| --- | --- |
| New File | `Parametric Body` makes an empty body with its Origin planes; `Assembly` makes an empty assembly; `2D Draft` makes a rectangle sketch on the floor; `BIM/Architecture` starts the file with a wall block; `Empty File` clears the page; `Open File` opens an STL or OBJ file |
| Recent Files | the last files you opened, with a small grey picture, the name and the size; a click opens the file in a new tab |
| Examples | six sample bodies, ready to look at and to send to FreeCAD |

The page goes away as soon as the scene has a body, and it comes back when
`Clear All` empties the scene. `Do not show this Start page again` hides it on
every 3D tab until you untick the box or start the app again; the box is not
saved.

The `Start` button in the status bar shows the page again, even when the
scene is not empty.

The Recent Files row lists CAD files only: STL, OBJ, STEP, IGES and FCStd. A
file's picture is drawn once and kept, so a large mesh does not slow the page.

![The 3D tab start page](start-page-3d.png)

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

## Toolbar icons

The buttons of the 3D toolbars show a FreeCAD icon above the tool name, as in
FreeCAD. Each button uses the icon file that FreeCAD itself uses for that
command. The files are in `assets/freecad-icons/`, copied without a change
from the FreeCAD source, and `assets/freecad-icons/README.txt` lists every
file with the FreeCAD path and the button it belongs to.

`FREECAD_ICON_FILES` in `omnipixel-v5.py` maps a button name to its file.
`cad_icon(name)` renders the file with `QSvgRenderer` at 24 px, plus a 48 px
copy for sharp screens, and caches it. Two buttons, `Ungroup` and `Clear All`,
have no exact FreeCAD command; they use the closest FreeCAD icons, `Unlink`
and `clear-selection`.

A FreeCAD group button, such as `Additive primitives` or `Create Sketch`, is
one button with a menu: a plain click runs the first tool, and the arrow opens
the rest. FreeCAD draws a group the same way.

## Toolbar size and rows

The rows copy FreeCAD's toolbar sizes and shape. A toolbar is a flat strip with
no box and no title. A button is a 24 px icon, FreeCAD's default
`ToolbarIconSize`, with no text beside it. The tool name shows as a tooltip, and
the toolbar name too. A strip is as wide as its buttons, about 30 px high. The
rows fill from the left and break to a new row when the window is too narrow.
The workbench box sits inside the first row, as in FreeCAD, and has no text
label in front of it.

Each strip starts with a small dotted grip. The 3D tab is a main window, as in
FreeCAD, and each group is a real `QToolBar`. Drag the grip to move the toolbar
to another place in a row. Drag it off the window to float it in its own small
window. Drop it on any side to dock it there, where it turns to a column. A
picked toolbar keeps its place when you change the workbench.

The tree and the property tables draw their own rows, the FreeCAD way. The tree
has no header and 16 px FreeCAD icons. A body row is bold. The picked row uses
FreeCAD's translucent `TreeActiveColor` from its `FreeCAD Dark` theme, over the
tree colour `#232629`. The property tables put a thin line at the right and at
the bottom of each cell. Group rows such as `Base`, `Dimensions`, `Placement`
and `Angle` are bold, on a darker band, and span both columns, as the free
space above a FreeCAD property group does.

The 3D view keeps no help text of its own; the help is on the view's tooltip.
The status bar at the bottom holds the `Start` button, the message, the engine
line, and the `CAD` and `Dimension` boxes. The `CAD` box picks mm, cm or in. The
`Dimension` box picks 2, 3 or 4 decimals. Both change the lengths in the tree
tooltips.

If the icon folder is missing, `cad_icon` draws a simple line icon for the
button instead, so the toolbars still show a picture. The two `.spec` files
copy the folder into the build.

The FreeCAD icons are under the FreeCAD licence, LGPL-2.1-or-later. See the
README in that folder.

The picture below shows the icons in place. Make it again with
`python tools/screenshot_3d.py`.

## Menu bar and Origin planes

On a 3D tab the menu bar takes FreeCAD's names and order, from the source
(`src/Gui/Workbench.cpp` and `src/Mod/PartDesign/Gui/Workbench.cpp`):

`File, Edit, View, Tools, Macro, Sketch, Part Design, Windows, Help`

- The image menus (`Image`, `Layer`, `Select`, `Filter`, `Convert`, `Mode`)
  hide on a 3D tab and come back on an image tab. The `Workstation` menu
  stays on every tab; on a 3D tab it holds `Workbench`, `CAD Units` and
  `Decimals`.
- `Macro` has the FreeCAD engine commands. `Windows` has the 3D editor and the
  speed dialog. `Help` has `Search Tools...`, `Discord` (it opens
  https://discord.gg/jbq9EU5cDc), `FreeCAD Website` and `About FreeCAD`.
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

Items still missing in the tab: the property editor's unit dropdowns and the
`X_Axis`, `Y_Axis` and `Z_Axis` children of `Origin`.

Some FreeCAD toolbar buttons are on the rows but have no tool behind them yet:
Revolution, Additive Loft, Additive Pipe, Additive Helix, Groove, Subtractive
Loft, Subtractive Pipe, Subtractive Helix, Draft, Defeaturing, the seven
transformation tools, Validate Sketch, Create SubShapeBinder, Link, Var set,
Align to selection, Draw style, Measure and Mass properties. Press one and the
info line says it is not in this tab yet, and points at Exact Solid or Open in
FreeCAD. The buttons are there because the rows copy the FreeCAD workbench.

On a 3D tab the `File` menu holds `New 3D Object`, `Open 3D Object...`,
`Import STL / OBJ...`, `Export STL...` and `Export OBJ...`. The `View` menu holds
`Fit All`, `Isometric`, `Front`, `Top` and `Right`. Both hide again on an image
tab, and the image menu order comes back.

## The SolidWorks rows

The workbench box has one entry for each module of
`SOLIDWORKS_Complete_Tools_Breakdown.csv`: `SW Solid`, `SW Reference`,
`SW Surface`, `SW Sheet Metal`, `SW Weldments`, `SW Mold`, `SW Assembly`,
`SW Drawings`, `SW Analysis`.

The module `SW Sketching` is not an entry of its own. Its bars sit in the
`Sketcher` entry, after the FreeCAD sketch bars, so the two sketching tool sets
share one workbench, as they do in the real thing. `_sw_module_bars` builds the
bars of a module, and `_build_workbench_toolbars` adds them to `Sketcher`.

Each entry holds one button for each tool of the list, and one toolbar for each
category of the list.

`_pack_toolbars` fills the rows: it puts a bar after the bar before it until
the next one would not fit, then it starts a new row with a toolbar break.
This is the way a row looks after a toolbar is dragged into place by hand, and
it is the way FreeCAD fills its rows. A filled row is not squeezed, so no
button hides in the chevron menu. The rows are made again when the workbench
changes and when the tab changes size, so a wide tab shows two rows and a
narrow tab shows more rows, with every button still on screen.

This fills the rows of every workbench, not only the SolidWorks ones: the
FreeCAD rows use the same fit. Every button has the tool name as its tooltip and the
description from the list.

Every SolidWorks button has a picture, and no button shows letters. `sw_icon`
draws a small line picture from the exact tool name. There are 196 pictures for
196 tools, so no two tools share a shape. Some examples:

- `Extruded Boss/Base` is a block with an arrow up, and `Extruded Cut` is a
  block with a notch. `Revolved Boss/Base` has a turned part next to an axis,
  and `Swept Boss/Base` has a curved path with a round profile at its start.
- `Planar Surface` is a slanted sheet, `Knit Surface` is two arcs that meet,
  and `Thicken` is an arc with a second arc under it.
- `Base Flange/Tab` is a flat plate, `Edge Flange` is a plate with a wall up,
  and `Hem` is a plate with a rolled end.
- `Tooling Split` is a block split in two, `Core` is a block in a block, and
  `Parting Lines` is a block with a curve across it.
- `Standard 3 View` is a sheet with three small views, `Detail View` is a sheet
  with a magnifier, and `Model Items` is a part with a dimension pulled out.
- `SOLIDWORKS Simulation` is a triangle mesh, `Flow` is a set of waves,
  `CAM` is a path with a cutter, and `PDM` is a folder with a clock.

`SW_ICON_EXACT` gives each tool its own picture by its full name.
`SW_ICON_RULES` and `SW_ICON_FAMILIES` are the fallback for a name that is not
in that table. `sw_icon_plan` gives the buttons of one bar the same colour, so
neighbours differ by shape and not by colour. A test draws all 196 pictures in
one colour, checks that every picture differs, and checks that two buttons next
to each other in a bar do not share the same drawing.

A press writes what the tool does on the status line and points at **Exact
Solid** or **Open in FreeCAD**. The eleven tools the tab really has (Line,
Point, Circle, Polygon, Corner Rectangle, Extruded Boss/Base, Extruded Cut,
Fillet, Chamfer, Shell, Thread) stay on the FreeCAD rows and get no second
button. The list is `SOLIDWORKS_MODULES` in `omnipixel-v5.py`;
`SOLIDWORKS_HAVE` names the tools that already work there.

## What every button does

No button has a dead press. A press does one of two things.

**The work happens in this tab** for these tools, with the numbers in the
`Pattern` and `Dress-Up` boxes of the Tasks tab:

- `Hole Wizard` and `Advanced Hole` put a real lined hole in the tree; press
  `Boolean` to cut it out of the solid.
- `Linear Pattern`, `Circular Pattern`, `Polar Pattern`, `Mirror`, `Mirrored`,
  `Point Pattern` and `MultiTransform` make real copies of the picked shapes.
  `Copies`, `Spacing` and `Step` set the count, the distance and the angle.
- `Scale`, `Move/Copy Bodies`, `Delete/Keep Body` and `Combine` change the
  shapes for real.
- `Bounding Box` adds a box around the picked shape, and `Center of Mass` adds
  a small marker at its centre.
- `Measure` and `Mass Properties & Measure` report the size, the distance, the
  volume, the area, the centre and the box of a shape.
- `Planar Surface`, `Extruded Surface`, `Revolved Surface`, `Offset Surface`,
  `Knit Surface` and `Thicken` make a real surface body. See **Surface bodies**
  below.
- `Align to selection` fits the view to the picked shape, `Validate Sketch`
  shows the constraints and the degrees of freedom, and `Link` and
  `Create SubShapeBinder` copy the picked shapes. `_sw_actions` and
  `_cad_actions` hold the names.

**FreeCAD does the work** for every other tool: the tab writes the model to an
STL file in a temporary folder and starts FreeCAD on that file. This covers the
surface, sheet metal, weldment, mold, drawing, simulation, flow, CAM and PDM
tools, which need an engine that this tab does not have. The status line says
that the model is open in FreeCAD.

## Surface bodies

The tab has its own surface engine. A surface body is a thin skin: it has
triangles, but no solid inside. Six buttons make one:

- `Planar Surface` puts a flat skin on the plane and the outline of the Sketch
  box.
- `Extruded Surface` pulls that outline along the plane normal and leaves both
  ends open.
- `Revolved Surface` turns a line around the Z axis into a tube.
- `Offset Surface` copies a picked surface at a distance, along its normals.
- `Knit Surface` joins two or more picked surfaces into one body.
- `Thicken` gives a picked surface a wall. This makes a real solid, so you can
  press `Boolean`, measure it or export it.

A surface body has the light blue colour. The code is `surface_planar`,
`surface_extruded`, `surface_revolved`, `surface_offset` and
`surface_thicken`; the buttons are in `_sw_actions`.

`Thicken` uses the averaged triangle normals. A surface with sharp folds can
leave a small gap at the fold. The other surface tools, such as Swept, Lofted,
Boundary, Filled, Ruled, Trim, Extend, Untrim, Delete Hole and Mid Surface, are
still handed to FreeCAD.

## The engineering engines

Each button below runs a small engine inside the tab. A press writes a report
file in `%USERPROFILE%\OmniPixel\engine reports` and shows the numbers in a window.

The simulation, flow and CAM reports say **estimate, not a solve** in the title
and in the first line. Those numbers are one formula each, not a solver. After
the report, the window asks **do you want a real solve?**. If you press Yes, the
model goes to FreeCAD and its FEM, CFD or Path workbench does the work. If you
press No, the estimate is all you get.

- **Drawings.** `Standard 3 View & Model View`, `Projected & Auxiliary View`,
  `Section & Aligned Section View`, `Detail View` and `Model Items` draw a white
  sheet with the front, top, right and isometric views of the model, and open it
  as an image. The sheet has a title block with the model size. The section view
  cuts the model at the XZ plane, and the detail view enlarges the front view.
  The views are flat silhouettes: there are no hidden lines and no dimensions.
- **Sheet metal.** `Base Flange/Tab` makes a plate, `Edge Flange` bends a wall up
  from the picked plate, and `Flatten` hides the bent bodies and makes one flat
  plate. The bend radius, the bend allowance and the bend relief are not in the
  flat length.
- **Weldments.** `Structural Member` makes a square tube along X, `End Cap` puts a
  plate on its end, `Gusset` adds a triangular plate, and `Cut List Management`
  groups the picked members by length.
- **Mold.** `Tooling Split` makes a block with the part as a hole in it, `Core`
  makes a 98 % copy of the part, and `Parting Lines` puts a thin surface at the
  mid height of the part. There is no draft angle and no parting surface.
- **Simulation.** `SOLIDWORKS Simulation & Motion` runs a static check with beam
  formulas on the picked body: bending stress, tip deflection and mass, with a
  pass or fail against 235 N/mm2. A body that is short and thick gives a rough
  number, because this is not a finite element study. `simulation_modal` gives
  the first bending frequency for the same body.
- **Flow.** `SOLIDWORKS Flow Simulation` gives the pressure drop of water in a
  straight pipe with Darcy-Weisbach: speed, Reynolds number, friction factor and
  drop in kPa. `flow_drag` gives the air drag of a box in a stream.
- **CAM.** `SOLIDWORKS CAM, Plastics & Inspection` writes a 2.5D profile cut as
  G-code: a 3 mm tool, a 2 mm step down and a 300 mm/min feed, around the
  bounding box. The file is `<name>.nc`. It is a profile, not a pocket.
- **PDM.** `Visualize, Composer & PDM` saves a revision of the scene in a vault
  folder, with a history list and the object count. `Compare Documents` lists
  the bodies that are new or gone against the last revision. `pdm_history_action`
  shows the list. The vault is at
  `%USERPROFILE%\OmniPixel\PDM vault`. It is not in the temp folder, so Windows
  does not clean it up. A vault that is still in the old temp or LOCALAPPDATA
  place moves across on the first press.

The code is in the `engine_*` helpers and the methods from `drawing_sheet_view`
to `pdm_compare_action` in `omnipixel-v5.py`.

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
