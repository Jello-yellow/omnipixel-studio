# Graphics card support

This note says which card path the app uses, why, and when to look again.

## The choice

The app has three card paths, tried in this order:

1. **ONNX Runtime with DirectML** (`omp_card.py`). This is the main path.
2. **PyTorch** with CUDA or Apple Metal. This is the backup path.
3. **The CPU** with numpy and OpenCV. This always works.

The CPU path is never removed. A user with no card, an old driver or a missing
package still gets a working app.

## Why ONNX Runtime

| Reason | Detail |
| --- | --- |
| It covers every card | DirectML runs on any DirectX 12 card: AMD, Intel and NVIDIA. |
| It works on Windows 10 and 11 | Microsoft says CPU and GPU through DirectML work on all supported Windows versions. |
| It is small | 26 MB to download, about 73 MB on disk. PyTorch was 490 MB in the build. |
| It fits the build | It is a normal pip package with a Python 3.14 wheel, so PyInstaller carries it. |
| It can ship in the ZIP | The Windows ML team confirmed that `onnxruntime.dll` and `DirectML.dll` may be included in your package. |
| It does not touch PyTorch | Installing it never replaces another package. |

## Why not the other paths

- **torch-directml.** It pins an exact torch version and replaces the installed
  torch. That silently removes CUDA support on an NVIDIA machine. Bad for a
  public installer.
- **Windows ML.** This is the best future path, but for Python it is
  framework-dependent only. Every user would need the Windows App SDK runtime
  installed first. That is a support burden today.
- **ROCm.** AMD's own stack. Linux only in practice.
- **OpenVINO.** Intel only.

## The graph

`assets/omp_tone_colour.onnx` holds the tone, colour and detail steps as one
graph. It is built by `tools/build_card_graph.py`, which needs PyTorch. Run it
again after a change to those steps:

```bash
python tools/build_card_graph.py
```

The graph takes the picture and a list of numbers, so one file serves every
slider position. The hue turn is always worked out and then blended by a 0 or 1
weight, so the graph needs no branch and a hue of 0 gives the picture back
exactly.

The steps run in the same order as the CPU steps in `render()`, so the result
matches. The test suite checks this: the card and the CPU agree to within 1
step of 255.

## The blend graph

`assets/omp_blend.onnx` holds one graph for all 26 blend modes and the
source-over step. It takes four inputs: the base picture RGB, the layer RGB,
one alpha map (layer opacity, layer alpha and layer mask folded together) and
a one-hot blend-mode list. It is built by `tools/build_blend_graph.py`, which
needs PyTorch:

```bash
python tools/build_blend_graph.py
```

The graph matches `blend_rgb()` in `omp_blend.py` for every mode. The app uses
it only for the expensive modes (Hue, Saturation, Color, Luminosity, Color
Burn, Color Dodge, Vivid Light, Soft Light, Pin Light, Hard Mix, Divide,
Darker Color and Lighter Color) and only when a band is big enough. The simple
modes stay on the CPU kernel, where a card copy costs more than the sum. The
switch is `BLEND_CARD_ON` in `omp_card.py`. Small pictures stay on the CPU
(`BLEND_MIN_PIXELS`).

A card path failure logs to `OmniPixel\logs\app.log` and the CPU does the
work. The CPU path is never removed.

## The risk, and when to look again

Microsoft marks DirectML as **maintenance mode**. It stays supported and gets
security fixes, but no new features. The DirectML package is at 1.24.4 while
plain ONNX Runtime is at 1.32.0.

Look at Windows ML again when either of these happens:

- The app moves off Python, so the self-contained Windows ML package can be
  used.
- The Windows App SDK runtime ships with Windows by default.

The code is ready for that move. `omp_card.py` is the only file that knows
about the card library, and `gpu_tone_colour()` in `omnipixel-v5.py` is the only
caller. A new backend is one file and one line.
