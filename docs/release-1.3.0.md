OmniPixel Studio 1.3.0 adds live adjustment layers, a keyframe timeline and
microphone recording. It also fixes the project tabs.

## What is new

- **Adjustment layers.** Curves, Levels and Hue / Saturation sit above the
  picture as live layers. They change the layers under them and add no pixels
  of their own, so the picture below stays as it is. Double-click a layer in the
  list to change it, or use **Layer > Edit Adjustment**. Undo, redo and the
  `.omp` project keep every curve.
- **Curves.** A master curve and one curve for each colour, drawn in a graph
  you drag points on, with four presets.
- **Keyframe timeline.** **Mode > Animation > Keyframe Timeline** (Ctrl+Alt+T)
  puts keys on the position, scale, rotation and opacity of a layer. The values
  glide in a straight line between keys. Press **Play** to see the motion,
  **Add Key** to write a pose, and **Make Frames** to build every frame in a new
  Animation tab for export.
- **One timeline for each tab.** Keys stay with the project that made them. A
  new tab and a new canvas start with an empty timeline, and the keys are saved
  in the `.omp` project.
- **Microphone recording.** **Record...** in the audio editor takes sound from
  the default microphone, with a level bar and a clock. The take goes in at the
  playhead and replaces the selection, and a take at another rate is stretched
  to the sound's rate. The builds carry the `sounddevice` package and its
  PortAudio library, so a fresh install can record.
- **The tabs.** **File > New Canvas** opens the picture in its own tab, so the
  open picture stays as it is. Every tab gets a name of its own in place of
  several tabs all called "Untitled", and the tab style is applied, because the
  tabs were easy to miss before.

## Downloads

| File | Use it for |
| --- | --- |
| `OmniPixelStudio-Setup-1.3.0.exe` | Installer for Windows. It brings the FreeCAD engine with it. |
| `OmniPixelStudio-v1.3.0-win64.zip` | The same app as a folder you can unpack and run. |
| `OmniPixelStudio.exe` | One file, no install. It takes longer to start. |
| `omnipixel-v5.py` | The source file. Run it with Python 3 and PyQt6. |

The installer and the zip hold the FreeCAD engine, so they are large. Keep
about 3 GB free.

## Notes

- Windows only.
- The test suite of the editor, the 3D tab and the audio editor passes:
  222 of 222 checks.
- The project file is now version 4, because it holds the adjustment layers and
  the timeline. The app reads older project files.
