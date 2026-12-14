# OmniPixel Studio

OmniPixel Studio is an open-source editor for pictures, 3D objects and sound.
The three editors share one window, and each open project has its own tab.

- **Image editor:** layers, masks, selections, brushes, filters and colour
  tools.
- **3D tab:** a window laid out after FreeCAD, with nine SolidWorks tool rows
  and an exact solid from FreeCAD.
- **Audio editor:** a wave view, edits, effects and export.

This is version **1.3.0**, for 64-bit Windows.

![The image editor with a photo open](docs/screenshot.png)

*The image editor. The tools are on the left, the brush settings sit below
them, and the layers and colour controls are on the right.*

## Contents

1. [What is new in 1.3.0](#what-is-new-in-130)
2. [The image editor](#the-image-editor)
3. [The 3D tab](#the-3d-tab)
4. [The audio editor](#the-audio-editor)
5. [Video and animation](#video-and-animation)
6. [Download for Windows](#download-for-windows)
7. [Updates](#updates)
8. [Community](#community)
9. [Run from source](#run-from-source)
10. [Graphics card](#graphics-card)
11. [Build for Windows](#build-for-windows)
12. [Speed](#speed)
13. [Tests](#tests)
14. [Where the app keeps its files](#where-the-app-keeps-its-files)

## What is new in 1.3.0

- **Adjustment layers.** Curves, Levels and Hue / Saturation sit above the
  picture as live layers. They change the layers under them and add no pixels
  of their own. Double-click one in the list to change it.
- **Curves.** A master curve and one curve for each colour, drawn in a graph
  you drag points on, with four presets.
- **Keyframe timeline.** **Mode > Animation > Keyframe Timeline** puts keys on
  the position, scale, rotation and opacity of a layer, with a playhead,
  playback and **Make Frames** for export.
- **One timeline for each tab.** Keys stay with the project that made them, and
  a new tab or a new canvas starts with an empty timeline.
- **Microphone recording.** **Record...** in the audio editor takes sound from
  the microphone and puts it at the playhead. The builds carry the
  `sounddevice` package.
- **The tabs.** **File > New Canvas** opens the picture in its own tab, every
  tab has a name of its own, and the tab style is applied, because the tabs
  were easy to miss before.

The full notes are in [docs/release-1.3.0.md](docs/release-1.3.0.md).

## The image editor

The image editor opens a new 1280 x 800 canvas at start, or a photo from
**File > Open Image / RAW**. It keeps full-resolution layers and shows a fast
preview while you work. The window size sets the preview size; **View >
Speed and Memory** changes it.

### Tools

There are 28 tools. A key in brackets is a shortcut.

| Group | Tools |
| --- | --- |
| Select | Move (V), Rectangular Marquee (M), Elliptical Marquee (Shift+M), Lasso (L), Magic Wand (W) |
| Path | Pen (P), Freeform Pen (Shift+P), Path Select (A) |
| Crop | Crop (C) |
| Paint | Brush (B), Eraser (E), Magic Eraser (Shift+E), Paint Bucket (G), Gradient (Shift+G), Line (N), Rectangle (U), Text (T) |
| Retouch | Clone Stamp (S), Healing Brush (J), Smudge, Blur, Sharpen, Dodge (O), Burn (Shift+O), Sponge |
| Colour | Eyedropper (I) |
| View | Zoom (Z), Hand (H) |

The brush has 11 presets, from Pencil 3 to Watercolor 90. Set the size, feather,
hardness, opacity, spacing, scatter and roundness, and pick a paint mode. The
Hardness slider shows only for the tools that use it: brush, eraser, clone,
heal, smudge, blur, sharpen, dodge, burn and sponge.

A brush stroke, a filter and an adjustment all go into the undo history. Use
**Ctrl+Z** and **Ctrl+Shift+Z**.

### Layers

The layer list has **26 blend modes**, from Normal and Multiply to Luminosity.
Each layer has its own opacity, visibility eye and lock. You can also:

- Put layers in groups, with a group opacity and a group blend mode.
- Add a layer mask from a selection, apply it or remove it.
- Clip one layer to the layer below.
- Add a solid colour layer, a text layer, or layer effects.
- Add a live **adjustment layer**: Curves, Levels or Hue / Saturation. It
  changes the layers under it and the pixels stay as they are. Double-click
  it in the list to change it, or use **Layer > Edit Adjustment**.
- Duplicate, move, merge down and flatten.
- Export every layer to a PSD file with **File > Export Layers as PSD**.

**Layer > Edit Text** changes the words of a text layer. **Edit > Free
Transform** scales, turns and skews the layer.

### Colour and tone

The right panel has sliders for exposure, contrast, highlights, shadows,
whites, blacks, gamma and clarity, with more on the **Color** and **Effects**
tabs. The **Image > Adjustments** menu adds:

- Auto Tone, Auto Contrast, Auto Color
- Brightness / Contrast, Hue / Saturation, Color Balance, Levels
- Curves, with a master curve and one curve for each colour, and four presets
- Posterize, Threshold
- Desaturate, Invert, Sepia

### Filters

| Group | Filters |
| --- | --- |
| Blur | Gaussian Blur, Box Blur, Motion Blur, Radial / Zoom Blur |
| Sharpen | Unsharp Mask, Sharpen, High Pass, Edge Enhance |
| Noise | Add Noise, Median, Reduce Noise, Film Grain |
| Distort | Ripple, Twirl, Pixelate / Mosaic |
| Stylize | Oil Paint, Cartoon, Pencil Sketch, Emboss, Find Edges, Soft Glow |
| Light | Vignette |

Most filters ask for an amount first. The filter works on the active layer, and **Ctrl+Z** takes it back.

### Selections

Make a selection with the marquee, the ellipse, the lasso or the magic wand.
Then feather it, grow it, fill it, stroke it, or cut it to a new layer with
**Ctrl+X**. **Select > Select Subject** finds the main subject. **Select >
Magic Cutout** and **Image > Remove Background** cut the background away.
**Edit > Content-Aware Fill** fills a hole with the pixels around it.

### Canvas and files

- **File > New Canvas** opens a new picture in its own tab, so the open
  picture stays as it is. The project tabs sit under the picture, and the **+**
  button starts another one.
- **Image > Image Size** and **Canvas Size** change the picture size.
- **Image Rotation** turns the canvas by 90, 180 or 270 degrees. The flip
  commands mirror the canvas or one layer.
- **Trim Transparent Edges** and **Crop to Selection** cut the canvas down.
- **View > Before / After Split** shows the original and the edited picture
  side by side.
- **Open Recent** lists the last files.
- **File > Save Project** writes an `.omp` project with every layer. **Open
  Project** reads it back.
- **Export As** writes PNG, JPEG, WebP, TIFF, BMP, PDF or ICO. A picture with
  clear pixels keeps them in PNG, WebP and TIFF.
- **Export Normal Map** and **Export Height Map** write a map for 3D work.
- **File > Image Converter** changes the file type of one picture.
- **File > Batch Process** runs one resize, filter, colour change and file
  type on many pictures at once.
- **Edit > Actions** records a set of edits and plays it again on another
  picture.

The app reads JPEG, PNG, WebP, TIFF, BMP, GIF and PSD. With the optional
`rawpy` package it also reads camera RAW files: CR2, CR3, NEF, ARW, DNG, RAF,
ORF and RW2.

## The 3D tab

**Mode > 3D Object Editor** opens the 3D tab. The tab copies the FreeCAD
window: its menu bar, its toolbars in named groups, the model tree on the left,
the property tables below it, and a start page on an empty tab.

![The 3D tab after a click on XZ_Plane](docs/frame-3d.png)

*The 3D tab on a 3D document: FreeCAD menu bar, FreeCAD toolbar groups, and
`XZ_Plane` picked in the tree.*

![The start page of a new 3D tab](docs/start-page-3d.png)

*An empty 3D tab shows the start page, with a new file, recent files and six
examples.*

What the tab does:

- **Sketcher:** points, lines, circles and five constraints (fixed point,
  horizontal, vertical, distance, radius). A least-squares solver reports the
  degrees of freedom. **Pad** and **Pocket** extrude a closed sketch on the XY,
  XZ or YZ plane.
- **Shapes:** primitives, booleans, groups and assemblies. **Import STL / OBJ**
  and **Export STL / OBJ** move a mesh in and out.
- **Exact Solid:** sends the pads and pockets to FreeCAD, takes the exact STL
  back, and saves a STEP file.
- **Open in FreeCAD:** saves a real `.FCStd` document and starts FreeCAD on it.
- **SolidWorks rows:** nine workbenches with 185 tool buttons and one picture
  for each tool. Fifty tools work in the tab. The others hand the model to
  FreeCAD.
- **Engineering engines:** a drawing sheet with three views and a title block,
  sheet metal flanges and a flat pattern, weldment members and a cut list, a
  mold split with a core, a beam check and its first bending frequency, a pipe
  pressure drop and a box drag number, a 2.5D profile cut as G-code, and a PDM
  vault with revisions.
- **Surface bodies:** flat, extruded, revolved, offset and knitted surfaces,
  and `Thicken` to make a solid.

The simulation, flow and CAM windows print **estimate, not a solve**. Each one
offers a real FreeCAD solve as the next step. The engines write a report file
in `%TEMP%\omnipixel-engines`.

The tab copies the FreeCAD frame and its common tools. It is not a copy of the
FreeCAD program. [docs/3d-freecad-layout.md](docs/3d-freecad-layout.md) lists
what is the same, what is missing, and how each engine works.

## The audio editor

**Mode > Audio Editor** opens an audio tab. Open a sound, or the sound track of
a video file, and edit it on the wave.

![The audio editor with a tune open](docs/audio-editor.png)

*The audio editor: transport and edits at the top, selection tools on the
left, effects on the right, and the wave in the middle.*

- **View:** time ruler, drag selection, playhead, wheel zoom, a level meter and
  a clip warning.
- **Transport:** play, pause, stop, loop the selection, volume and speed from
  0.5x to 2x.
- **Edit:** cut, copy, paste, delete, trim to selection, silence, normalize,
  reverse and invert phase. **Select the time** picks a length in seconds.
- **Effects:** apply gain, fade in, fade out, low-pass, high-pass, bass,
  treble, noise gate, compressor, echo, reverb and change speed.
- **Record:** press **Record...** to take sound from the microphone. The take
  goes in at the playhead and replaces the selection. The builds carry the
  `sounddevice` package, which brings the PortAudio library with it.
- **More:** insert one second of silence, duplicate to mono, make stereo, undo
  and redo.
- **Files:** open MP3, WAV, FLAC, OGG, Opus, M4A, AAC, AIFF, WMA and the sound
  of MP4, MOV, MKV and WebM files with ffmpeg. Save WAV, MP3, FLAC, OGG or
  M4A. **Export Selection** writes only the selected part.

The **&Audio** menu holds the same commands while an audio tab is open.

## Video and animation

- **Mode > Video Mode** opens a video as frames. You can step through the
  frames and edit each one.
- **Mode > Animation** opens or makes a frame animation. Export it as an
  animated GIF, an animated WebP, or a video file: MP4, MOV, AVI, MKV, WebM,
  M4V or MPG.
- **Convert > Video Style Converter** gives a video a new look.
- **Mode > Animation > Keyframe Timeline** (Ctrl+Alt+T) keys a layer's
  position, scale, rotation and opacity. Move the playhead to see the frame,
  press **Add Key**, and **Make Frames** builds every frame in a new Animation
  tab. Each tab keeps its own timeline, and the keys are saved in the `.omp`
  project. A new canvas starts with an empty timeline.
- **Convert > Image to 3D Object** builds an STL or OBJ relief from the light
  or the clear shape of a picture.

## Download for Windows

Get a file from the v1.3.0 release:

https://github.com/Jello-yellow/omnipixel-studio/releases/tag/v1.3.0

All builds carry PyTorch, so the files are large. The folder build is about
2.9 GB on disk.

| File | Size | Use it for |
| --- | --- | --- |
| `OmniPixelStudio-Setup-1.3.0.exe` | 629 MB | The installer. It holds the FreeCAD engine. |
| `OmniPixelStudio-v1.3.0-win64.zip` | 1000 MB | The folder build, as a zip. |
| `OmniPixelStudio.exe` | 349 MB | One file, no install. |

### Easiest: the installer

https://github.com/Jello-yellow/omnipixel-studio/releases/download/v1.3.0/OmniPixelStudio-Setup-1.3.0.exe

1. Download the Setup file.
2. Run it. It installs for your user account, so it needs no admin rights.
3. Start the app from the desktop shortcut or the Start menu.

The installer adds an uninstaller to the Start menu. It holds the FreeCAD
engine, so **Exact Solid** and **Open in FreeCAD** work with no other install.
Keep about 3 GB free.

### One file, no install

https://github.com/Jello-yellow/omnipixel-studio/releases/download/v1.3.0/OmniPixelStudio.exe

1. Download the single exe.
2. Double-click it.

It unpacks itself at each start, so the window takes longer to show. **Exact
Solid** in this file needs FreeCAD installed on the PC.

### Folder build

https://github.com/Jello-yellow/omnipixel-studio/releases/download/v1.3.0/OmniPixelStudio-v1.3.0-win64.zip

1. Unpack the zip.
2. Run `OmniPixelStudio.exe` from the `OmniPixelStudio` folder.

Keep the `_internal` folder beside the exe. The app needs it. The `freecad`
folder gives the 3D tab its **Exact Solid** and **Open in FreeCAD** buttons.

## Updates

The app asks GitHub for a newer release 6 seconds after it opens. **Help >
Check for Updates** does the same on demand. **Help > Check for Updates at
Start** turns the start-up check on and off.

Every file the updater downloads must match the `sha256` checksum that GitHub
reports for the release. A file that does not match is refused and deleted,
and nothing is installed.

Set `OMNIPIXEL_NO_UPDATE=1` to stop the start-up check.

All releases: https://github.com/Jello-yellow/omnipixel-studio/releases

## Community

**Help > Discord** opens the community Discord server:

https://discord.gg/jbq9EU5cDc

The menu item has the Discord picture. **Help > Shortcuts & Tool Guide** lists
the keys and what each tool does. **Help > About OmniPixel** shows the version.

## Run from source

1. Install Python 3.10 or newer. Use 64-bit Python.
2. Install the packages:

   ```bash
   pip install -r requirements.txt
   ```

   Or name the packages yourself:

   ```bash
   pip install PyQt6 numpy opencv-python pillow imageio-ffmpeg sounddevice
   ```

3. Start the app:

   ```bash
   python omnipixel-v5.py
   ```

`imageio-ffmpeg` gives the audio editor its video and sound support.
`sounddevice` gives it the microphone. `rawpy`
is optional. Install it to open camera RAW files:

```bash
pip install rawpy
```

PyTorch is optional too. See [Graphics card](#graphics-card).

## Graphics card

The app uses every CPU core by itself. It also uses OpenCL when the graphics
driver has it. **View > Speed and Memory** shows what it found.

For more speed, install PyTorch:

```bash
pip install torch
```

The same line is in `requirements-gpu.txt`. With PyTorch, a supported graphics
card does the tone and colour steps of the preview.

- Supported by PyTorch: NVIDIA cards on Windows and Linux, and Apple Silicon
  on macOS.
- Not supported by PyTorch: AMD and Intel cards on Windows. The app stays on
  the CPU there.
- The card works only on pictures of 2 million pixels or more. Smaller
  pictures are quicker on the CPU.
- **View > Speed and Memory** has a switch for the card.

The Windows builds in `dist\` carry PyTorch, so the card speed-up works there
too. That is why the files are large. A build with the CUDA copy of PyTorch,
for NVIDIA cards, grows much bigger again.

## Build for Windows

You need Windows, Python and PyInstaller.

1. Install PyInstaller:

   ```bash
   pip install pyinstaller
   ```

2. Run the build script from the repo folder:

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File build_exe.ps1
   ```

3. Find the results in `dist\`:
   - `OmniPixelStudio\OmniPixelStudio.exe`: the folder build
   - `OmniPixelStudioOneFile.exe`: the one-file build
   - `OmniPixelStudio-Setup-<version>.exe`: the installer

The script makes `omnipixel.ico` first if the file is missing. It reads the
version from `APP_VERSION` in `omnipixel-v5.py`.

The installer needs Inno Setup 6. Get it from
https://jrsoftware.org/isdl.php. Without it the script still makes the two exe
builds and says so.

The build also copies the app source to `dist\OmniPixelStudio\source\`, next to
the exe. The installer puts it in `{app}\source`, so users can read and rebuild
the program.

With FreeCAD on Windows 11, the 1.2.1 build made:

| File | Size |
| --- | --- |
| `dist\OmniPixelStudio-Setup-1.2.1.exe` | 627 MB |
| `dist\OmniPixelStudio\` (folder build with source and engine) | 2.9 GB |
| `dist\OmniPixelStudioOneFile.exe` | 348 MB |

The one-file exe has no folder for the engine. **Exact Solid** in that file
needs FreeCAD installed on the PC. The Setup and the folder build have the
engine inside them.

### Check the built app

Run the exe with a self check. It opens a 3D tab in a hidden window, reads the
menu bar, clicks `XZ_Plane`, runs **Exact Solid**, writes a JSON report and
exits.

```bash
dist\OmniPixelStudio\OmniPixelStudio.exe --selfcheck report.json
```

A good report has nine menus from `&File` to `&Help` in FreeCAD's order,
`"plane": "xz"`, the engine path beside the exe, and a volume in mm3.

### Carry the FreeCAD engine

Run the build with the engine folder:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File build_exe.ps1 -FreeCAD "C:\Program Files\FreeCAD 1.1"
```

The script copies FreeCAD into the build and the installer, so the 3D tab has
**Exact Solid** and **Open in FreeCAD** with no other install. Without the
parameter the buttons ask the user to install FreeCAD from
https://www.freecad.org.

## Speed

**View > Speed and Memory** has three preview sizes: Fast, Balanced and Best
quality.

| Size | Use it for |
| --- | --- |
| Fast | A big picture or a small computer. It uses less memory. |
| Balanced | The normal choice. |
| Best quality | A sharper preview on a roomy computer. It uses more memory. |

The app picks a size for the computer on first start: Fast on a small
computer, Balanced otherwise. Your choice is kept.

Big pictures get a smaller preview and a full-resolution export. The picture
maths runs on every CPU core.

## Tests

The test suite covers the image editor, the 3D tab, the engines and the audio
editor. The last run passed **213 of 213 checks**.

Run the tests without a screen:

```bash
QT_QPA_PLATFORM=offscreen python tests/test_editor.py < /dev/null
```

In PowerShell:

```powershell
$env:QT_QPA_PLATFORM="offscreen"; python tests/test_editor.py
```

## Where the app keeps its files

| File or folder | What it holds |
| --- | --- |
| `~/.omnipixel_recent.json` | The list in **Open Recent** |
| `~/.omnipixel_tools.json` | The tool order, hidden tools and tool panel place |
| `~/.omnipixel_autosave.omp` | The autosave copy. The app offers it after a crash. |
| `%TEMP%\omnipixel-engines\` | The reports of the 3D engines |
| `%LOCALAPPDATA%\OmniPixel Studio\PDM vault\` | The PDM revisions and history |

Your own projects, pictures, sounds and videos go where you save them.
