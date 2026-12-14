OmniPixel Studio 1.2.1 adds the SolidWorks workbenches and the engineering engines to the 3D tab. It also fixes two controls in the image editor.

## What is new

- **SolidWorks tool rows.** Nine workbench entries carry 185 SolidWorks tools as buttons, each with its own line picture and tooltip. Fifty tools do the work in the tab. The other buttons send the model to FreeCAD.
- **Engineering engines.** Drawings, sheet metal, weldments, mold, simulation, flow, CAM and PDM each write a result or a report file. The simulation, flow and CAM windows say "estimate, not a solve" and offer a real FreeCAD solve.
- **Surface bodies.** Flat, pulled, revolved, offset and knitted skins, and `Thicken` to turn a skin into a closed solid.
- **Discord.** **Help > Discord** opens the community server.
- **Hardness.** The Hardness slider shows only for the tools that use it: brush, eraser, clone, heal, smudge, blur, sharpen, dodge, burn and sponge. It hides for Magic Eraser and for every tool without a brush tip.
- **Sharpen.** The Opacity slider now ramps gently at low values. At 50% the sharpen boost is about a quarter of the 100% boost.
- **FreeCAD toolbars.** The 3D toolbars move, float and dock as in FreeCAD. The model tree and the property tables draw the FreeCAD way.

## Downloads

| File | Use it for |
| --- | --- |
| `OmniPixelStudio-Setup-1.2.1.exe` | Installer for Windows. It brings the FreeCAD engine with it. |
| `OmniPixelStudio-v1.2.1-win64.zip` | The same app as a folder you can unpack and run. |
| `OmniPixelStudio.exe` | One file, no install. It takes longer to start. |
| `omnipixel-v5.py` | The source file. Run it with Python 3 and PyQt6. |

The installer and the zip hold the FreeCAD engine, so they are large. Keep about 3 GB free.

## Notes

- Windows only.
- The test suite of the 3D tab and the editor passes: 184 of 184 checks.
