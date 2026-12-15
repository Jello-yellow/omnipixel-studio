"""Build the card graph that omp_card.py runs for layer compositing.

Run:  python tools/build_blend_graph.py

It writes assets/omp_blend.onnx. The graph blends a top layer over a base
layer for all 26 blend modes, then lays the top over the base with a per-pixel
alpha. One file serves every mode: the mode is a one-hot vector, so the graph
needs no branch. PyTorch is needed here only, never at run time.

The maths matches the CPU path in omnipixel-v5.py (blend_rgb and _stack_band)
step for step.
"""

import os
import sys

import numpy as np
import torch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "assets", "omp_blend.onnx")

# The order must match omp_card.BLEND_MODES and the app's BLEND_MODES.
BLEND_MODES = (
    "Normal", "Darken", "Multiply", "Color Burn", "Linear Burn", "Darker Color",
    "Lighten", "Screen", "Color Dodge", "Linear Dodge (Add)", "Lighter Color",
    "Overlay", "Soft Light", "Hard Light", "Vivid Light", "Linear Light",
    "Pin Light", "Hard Mix", "Difference", "Exclusion", "Subtract", "Divide",
    "Hue", "Saturation", "Color", "Luminosity",
)


def _lum(c):
    """Luminance of (1, 3, H, W), kept as one channel."""
    return (0.299 * c[:, 0:1] + 0.587 * c[:, 1:2] + 0.114 * c[:, 2:3])


def _sat(c):
    """Spread between the highest and lowest channel."""
    return c.max(dim=1, keepdim=True).values - c.min(dim=1, keepdim=True).values


def _set_sat(c, s):
    mean = c.mean(dim=1, keepdim=True)
    return torch.clamp(mean + (c - mean) * (s / torch.clamp(_sat(c), min=1e-6)),
                       0.0, 1.0)


def _set_lum(c, lum_val):
    return torch.clamp(c + (lum_val - _lum(c)), 0.0, 1.0)


def _safe(x):
    """A denominator floor, as np.maximum(x, 1e-6)."""
    return torch.clamp(x, min=1e-6)


class BlendLayer(torch.nn.Module):
    """Blend a top RGB layer over a base RGB layer, then source-over by alpha.

    Inputs:
      base  float32 (1, 3, H, W)  the picture under the layer
      top   float32 (1, 3, H, W)  the layer colour
      alpha float32 (1, 1, H, W)  opacity * layer alpha * mask (0 to 1)
      mode  float32 (1, 26)       one-hot blend mode, in BLEND_MODES order
    Output:
      out   float32 (1, 3, H, W)  blend(base, top) * alpha + base * (1 - alpha)
    """

    def forward(self, base, top, alpha, mode):
        # The reference clips both colours for the blend step.
        b = torch.clamp(base, 0.0, 1.0)
        t = torch.clamp(top, 0.0, 1.0)
        lum_b = _lum(b)
        lum_t = _lum(t)

        modes = []
        # 0 Normal
        modes.append(t)
        # 1 Darken
        modes.append(torch.minimum(b, t))
        # 2 Multiply
        modes.append(b * t)
        # 3 Color Burn
        modes.append(torch.clamp(
            1.0 - torch.minimum(torch.ones_like(b), (1.0 - b) / _safe(t)),
            0.0, 1.0))
        # 4 Linear Burn
        modes.append(torch.clamp(b + t - 1.0, 0.0, 1.0))
        # 5 Darker Color
        modes.append(torch.where(lum_b <= lum_t, b, t))
        # 6 Lighten
        modes.append(torch.maximum(b, t))
        # 7 Screen
        modes.append(1.0 - (1.0 - b) * (1.0 - t))
        # 8 Color Dodge
        modes.append(torch.clamp(b / _safe(1.0 - t), 0.0, 1.0))
        # 9 Linear Dodge (Add)
        modes.append(torch.clamp(b + t, 0.0, 1.0))
        # 10 Lighter Color
        modes.append(torch.where(lum_b >= lum_t, b, t))
        # 11 Overlay
        modes.append(torch.where(b < 0.5, 2.0 * b * t,
                                 1.0 - 2.0 * (1.0 - b) * (1.0 - t)))
        # 12 Soft Light
        d = torch.where(b <= 0.25,
                        ((16.0 * b - 12.0) * b + 4.0) * b,
                        torch.sqrt(torch.clamp(b, min=0.0)))
        modes.append(torch.where(
            t <= 0.5, b - (1.0 - 2.0 * t) * b * (1.0 - b),
            b + (2.0 * t - 1.0) * (d - b)))
        # 13 Hard Light
        modes.append(torch.where(t < 0.5, 2.0 * b * t,
                                 1.0 - 2.0 * (1.0 - b) * (1.0 - t)))
        # 14 Vivid Light
        lo = torch.clamp(
            1.0 - torch.minimum(torch.ones_like(b), (1.0 - b) / _safe(2.0 * t)),
            0.0, 1.0)
        hi = torch.clamp(b / _safe(2.0 * (1.0 - t)), 0.0, 1.0)
        modes.append(torch.where(t <= 0.5, lo, hi))
        # 15 Linear Light
        modes.append(torch.clamp(b + 2.0 * t - 1.0, 0.0, 1.0))
        # 16 Pin Light
        modes.append(torch.where(t <= 0.5, torch.minimum(b, 2.0 * t),
                                 torch.maximum(b, 2.0 * t - 1.0)))
        # 17 Hard Mix
        modes.append(torch.where(b + t >= 1.0, torch.ones_like(b),
                                 torch.zeros_like(b)))
        # 18 Difference
        modes.append(torch.abs(b - t))
        # 19 Exclusion
        modes.append(b + t - 2.0 * b * t)
        # 20 Subtract
        modes.append(torch.clamp(b - t, 0.0, 1.0))
        # 21 Divide
        modes.append(torch.clamp(b / _safe(t), 0.0, 1.0))
        # 22 Hue
        modes.append(_set_lum(_set_sat(t, _sat(b)), lum_b))
        # 23 Saturation
        modes.append(_set_lum(_set_sat(b, _sat(t)), lum_b))
        # 24 Color
        modes.append(_set_lum(t, lum_b))
        # 25 Luminosity
        modes.append(_set_lum(b, lum_t))

        # One-hot pick. The mode weights are 0 or 1, so the sum is the pick.
        stacked = torch.stack(modes, dim=0)               # (26, 1, 3, H, W)
        weights = mode.view(len(BLEND_MODES), 1, 1, 1, 1)
        blended = (stacked * weights).sum(dim=0)          # (1, 3, H, W)

        # Source-over. The reference keeps the raw base in this step.
        return blended * alpha + base * (1.0 - alpha)


def main():
    model = BlendLayer().eval()
    h, w = 48, 64
    generator = torch.Generator().manual_seed(7)
    base = torch.rand((1, 3, h, w), generator=generator, dtype=torch.float32)
    top = torch.rand((1, 3, h, w), generator=generator, dtype=torch.float32)
    alpha = torch.rand((1, 1, h, w), generator=generator, dtype=torch.float32)
    mode = torch.zeros((1, len(BLEND_MODES)), dtype=torch.float32)
    mode[0, 2] = 1.0
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    torch.onnx.export(
        model, (base, top, alpha, mode), OUT,
        input_names=["base", "top", "alpha", "mode"],
        output_names=["out"],
        dynamic_axes={"base": {2: "h", 3: "w"},
                      "top": {2: "h", 3: "w"},
                      "alpha": {2: "h", 3: "w"},
                      "out": {2: "h", 3: "w"}},
        opset_version=17, dynamo=False)
    print("Wrote %s (%d bytes)." % (OUT, os.path.getsize(OUT)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
