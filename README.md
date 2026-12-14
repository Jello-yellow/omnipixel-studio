# OmniPixel Studio

![OmniPixel Studio](docs/screenshot.png)

A  image editor, with a 3D object editor and an audio
editor, each in its own tab.

## What is new in 1.2.1

- **The image editor has two brush fixes.** Hardness shows only for the tools
  that use it, and the Sharpen Opacity slider ramps gently at low values.
- **The 3D toolbars move, float and dock, as in FreeCAD.** The 3D tab is now a
  main window with real `QToolBar` strips. Drag a grip to move a toolbar to
  another place in a row. Drag it off the window to float it in its own small
  window. Drop it on any side to dock it there. Change the workbench and every
  toolbar keeps its place.
- **The model tree and the property tables draw their own rows, the FreeCAD
  way.** The tree has no header, 16 px FreeCAD icons, a bold body row, and the
  FreeCAD `TreeActiveColor` block on the picked name. The property tables put
  a thin line at the right and at the bottom of each cell, and group the rows
  under bold bands: `Base`, `Dimensions`, `Placement`, `Angle` and `Shape`.
- The status bar is a real `QStatusBar`, with the `Start` button, the message,
  the engine line and the `CAD` and `Dimension` boxes.

### SolidWorks tool rows in the 3D tab

The workbench box has nine more entries: `SW Solid`,
`SW Reference`, `SW Surface`, `SW Sheet Metal`, `SW Weldments`, `SW Mold`,
`SW Assembly`, `SW Drawings` and `SW Analysis`. They carry every tool of the
SolidWorks tool list as a button: 185 buttons, on one row or two, with the
tool name and the list text as the tooltip. No button has a dead press.
Fifty tools do the work in the tab: the hole, pattern, scale, move,
delete, combine, bounding box, centre of mass, measure and mass property tools,
the six tools of the surface engine (`Planar Surface`, `Extruded Surface`,
`Revolved Surface`, `Offset Surface`, `Knit Surface`, `Thicken`), and the
engines below. Every other button writes the model to an STL file and starts
FreeCAD on it, because that tool needs an engine this tab does not have.

### Engineering engines in the 3D tab

- **Drawings:** three views, isometric, section, detail and model items on a
  white sheet, opened as an image, with a title block.
- **Sheet metal:** base flange, edge flange and a flat pattern.
- **Weldments:** a structural member, an end cap, a gusset and a cut list.
- **Mold:** a tooling split with the part as a cavity, a core body and a
  parting surface.
- **Simulation:** a static beam check and the first bending frequency, by
  formula on the picked body.
- **Flow:** pipe pressure drop with Darcy-Weisbach, and the air drag of a box.
- **CAM:** a 2.5D profile cut as a `.nc` G-code file.
- **PDM:** a vault with revisions, a history list and a document compare. The
  vault is at `%LOCALAPPDATA%\OmniPixel Studio\PDM vault`, not in the temp
  folder.

The simulation, flow and CAM windows say **estimate, not a solve**. Each one
asks if you want a real solve: Yes sends the model to FreeCAD and its FEM, CFD
or Path workbench. Every SolidWorks button has its own line picture, drawn from
the full tool name, so no button shows letters. The catalogue has 196 tools and
196 pictures, one for each: the 185 buttons use 185 of them, and the other 11
are tools the tab already has. No two tools share a shape. A bend marks a
flange, a wave marks flow and a curve marks a parting line. The buttons of one
bar share a colour, so the shape alone tells the neighbours apart.

Each engine writes a report file in `%TEMP%\omnipixel-engines`. A formula is
not a solver: the simulation and flow numbers are estimates for simple shapes.

### Surface bodies in the 3D tab

The `SW Surface` workbench builds thin skins: flat, pulled, revolved, offset,
knitted. `Thicken` turns a skin into a closed solid, so the surface tools work
with `Boolean`, `Measure` and the STL export. Surface bodies are light blue and
save with the project. The other surface tools (Swept, Lofted, Boundary, Filled,
Ruled, Trim, Extend, Untrim, Delete Hole, Mid Surface) still go to FreeCAD.

### 1.1.0

- **Audio editor** in its own tab: Mode > Audio Editor. Wave view with a time
  ruler, drag selection and a playhead. Play, pause, stop, loop the selection,
  volume and speed. Cut, copy, paste, delete, trim, silence and undo. Effects:
  gain, fades, low-pass, high-pass, bass, treble, noise gate, compressor,
  echo, reverb and speed. Opens any file that ffmpeg reads, including the
  sound of a video. Saves WAV, MP3, FLAC, OGG and M4A.
- **3D object editor** in its own tab, laid out after FreeCAD: shapes,
  sketches, pads, pockets, booleans, assemblies and STL/OBJ export.
- A **`&Audio` menu** and an audio-only toolbar while an audio tab is open.

## Download for Windows

Get any of these from the v1.2.1 release:
https://github.com/Jello-yellow/omnipixel-studio/releases/tag/v1.2.1

All builds carry PyTorch, so the card speed-up works and the files are big:
the folder build is about 2.8 GB on disk, and its zip is about 1.3 GB.

### Easiest: the installer (about 625 MB)

https://github.com/Jello-yellow/omnipixel-studio/releases/download/v1.2.1/OmniPixelStudio-Setup-1.2.1.exe

1. Download the Setup file.
2. Run it. It installs for your user account, so it needs no admin rights.
3. Start the app from the desktop shortcut or the Start menu.

The installer also adds an uninstaller to the Start menu. It holds the FreeCAD
engine, so Exact Solid works with no other install.

### One file, no install (about 346 MB)

https://github.com/Jello-yellow/omnipixel-studio/releases/download/v1.2.1/OmniPixelStudio.exe

Download the single exe and double-click it. It unpacks itself at each start,
so the window takes about 5 seconds to show. Exact Solid in this file needs
FreeCAD installed on the PC.

### Folder build (about 1.3 GB zip)

https://github.com/Jello-yellow/omnipixel-studio/releases/download/v1.2.1/OmniPixelStudio-v1.2.1-win64.zip

1. Unpack the zip.
2. Run `OmniPixelStudio.exe` from the `OmniPixelStudio` folder.

Keep the `_internal` folder beside the exe. The app needs it. The `freecad`
folder gives the 3D tab its Exact Solid and Open in FreeCAD buttons.

## Community

**Help > Discord** opens the community Discord server:
https://discord.gg/jbq9EU5cDc

The menu item has the Discord picture.

## Updates

The app asks GitHub for a newer release 6 seconds after it opens. Help >
Check for Updates does the same on demand.

Every file it downloads must match the `sha256` checksum that GitHub reports
for the release. A file that does not match is refused and deleted, and
nothing is installed.

Set `OMNIPIXEL_NO_UPDATE=1` to stop the start-up check.

All releases: https://github.com/Jello-yellow/omnipixel-studio/releases

## Run from source

1. Install Python 3.10 or newer. Use 64-bit Python on Windows.
2. Install the packages:

   ```
   pip install PyQt6 numpy opencv-python pillow imageio-ffmpeg
   ```

3. Start the app:

   ```
   python omnipixel-v5.py
   ```

`rawpy` is optional. Install it to open camera RAW files:

```
pip install rawpy
```

### Graphics card (optional)

The app uses every CPU core and one thread per core by itself. PyTorch is
optional. With it, a supported graphics card does the tone and colour steps of
the preview:

```
pip install torch
```

The same is in `requirements-gpu.txt`.

- Supported by PyTorch: NVIDIA cards on Windows and Linux, and Apple Silicon
  on macOS.
- Not supported by PyTorch: AMD and Intel cards on Windows. The app stays on the
  CPU there.
- Without PyTorch the app runs on the CPU as before.
- View > Speed and Memory shows the card it found and has a switch for it.
- The card is used only on pictures of 2 million pixels or more. Smaller
  pictures are quicker on the CPU.

Both exe builds in `dist\` carry PyTorch, so the card speed-up works there too.
This makes them much bigger: the folder build is about 925 MB. The one-file exe
unpacks that folder at every start, so it needs longer to show its window.

If you build with the CUDA copy of PyTorch, for NVIDIA cards, the builds grow
much bigger again.

## Build for Windows

You need Windows and PyInstaller.

1. Install PyInstaller:

   ```
   pip install pyinstaller
   ```

2. Run the build script from the repo folder:

   ```
   powershell -NoProfile -ExecutionPolicy Bypass -File build_exe.ps1
   ```

3. Find the results in `dist\`:
   - `OmniPixelStudio\OmniPixelStudio.exe`: folder build
   - `OmniPixelStudioOneFile.exe`: one-file build
   - `OmniPixelStudio-Setup-<version>.exe`: installer

The script makes `omnipixel.ico` first if the file is missing.

The installer needs Inno Setup 6. Get it from https://jrsoftware.org/isdl.php.
Without it the script still makes the two exe builds and says so.

### Check the built app

Run the exe with a self check. It opens a 3D tab in a hidden window, reads the
menu bar, clicks `XZ_Plane`, runs `Exact Solid`, writes a JSON report and exits.

```
dist\OmniPixelStudio\OmniPixelStudio.exe --selfcheck report.json
```

A good report has nine menus from `&File` to `&Help` in FreeCAD's order,
`"plane": "xz"`, the engine path beside the exe, and a volume in mm3.

### Carry the FreeCAD engine

Run the build with the engine folder:

```
powershell -NoProfile -ExecutionPolicy Bypass -File build_exe.ps1 -FreeCAD "C:\Program Files\FreeCAD 1.1"
```

The script copies FreeCAD into the build and the installer, so the 3D tab has
**Exact Solid** and **Open in FreeCAD** with no other install. Without the
parameter the buttons ask the user to install FreeCAD from
https://www.freecad.org. The engine is 2.2 GB on disk, so the build and the
setup file grow by that amount.

The build also copies the app source to `dist\OmniPixelStudio\source\`, next to
the exe, and the installer puts it in `{app}\source`. The program is open
source, so users can read and rebuild it.

With FreeCAD, the last build on Windows 11 made:

| File | Size |
| --- | --- |
| `dist\OmniPixelStudio-Setup-1.2.1.exe` | 625 MB |
| `dist\OmniPixelStudio\` (folder build with source and engine) | 2.8 GB |
| `dist\OmniPixelStudioOneFile.exe` | 318 MB |

The one-file exe has no folder for the engine. `Exact Solid` in that file needs
FreeCAD installed on the PC. The Setup and the folder build have the engine
inside them.

## Speed

View > Speed and Memory has three preview sizes: Fast, Balanced and Best
quality. The app picks one for the computer on first start: Fast on a small
computer, Balanced otherwise. Your choice is kept.

## Tests

The tests run without a screen:

```
QT_QPA_PLATFORM=offscreen python tests/test_editor.py < /dev/null
```

In PowerShell:

```
$env:QT_QPA_PLATFORM="offscreen"; python tests/test_editor.py
```
