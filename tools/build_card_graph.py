"""Build the card graphs that omp_card.py runs.

Run:  python tools/build_card_graph.py

It writes the tone, colour and detail graphs into assets/:

* omp_tone_colour.onnx - the full graph, kept as the fallback.
* omp_tone_colour_light.onnx - tone and colour, with no hue or detail.
* omp_tone_colour_hue.onnx - tone and colour, with a hue turn.
* omp_tone_colour_detail.onnx - tone and colour, with detail steps.
* omp_tone_colour_hue_detail.onnx - all of the above steps.

The smaller graphs skip the expensive blur and hue steps when they are not
used, so a slider drag on a picture starts and finishes on the card sooner.
PyTorch is needed here only, never at run time.
"""

import os
import sys

import numpy as np
import torch
import torch.nn.functional as F

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(ROOT, "assets")

# The order must match omp_card.PARAM_KEYS.
PARAM_KEYS = ("exposure", "contrast", "highlights", "shadows", "blacks", "whites",
              "gamma", "temperature", "tint", "hue", "hue_on", "saturation",
              "vibrance", "lightness", "clarity", "dehaze", "sharpness",
              "deblur_strength")

# The compact graphs put the base steps first, then hue, then detail.
BASE_KEYS = ("exposure", "contrast", "highlights", "shadows", "blacks", "whites",
             "gamma", "temperature", "tint", "saturation", "vibrance",
             "lightness")
HUE_KEYS = ("hue", "hue_on")
DETAIL_KEYS = ("clarity", "sharpness", "deblur_strength")


def gaussian(sigma):
    """A 1D gaussian kernel, wide enough for the sigma."""
    radius = max(1, int(round(float(sigma) * 4.0)))
    xs = torch.arange(-radius, radius + 1, dtype=torch.float32)
    kernel = torch.exp(-(xs * xs) / (2.0 * float(sigma) ** 2))
    return kernel / kernel.sum()


class ToneColour(torch.nn.Module):
    """The full tone, colour and detail graph, as one graph."""

    def __init__(self):
        super().__init__()
        self.register_buffer("k5", gaussian(5.0))
        self.register_buffer("k15", gaussian(1.5))
        self.register_buffer("k3", torch.tensor(
            [[0.0, -1.0, 0.0], [-1.0, 5.0, -1.0], [0.0, -1.0, 0.0]]))
        self.register_buffer("grey", torch.tensor([0.299, 0.587, 0.114]))

    def blur(self, x, kernel):
        """Blur every channel with a gaussian, as OpenCV does."""
        taps = int(kernel.numel())
        radius = (taps - 1) // 2
        padded = F.pad(x, (radius, radius, radius, radius), mode="reflect")
        across = F.conv2d(padded, kernel.view(1, 1, 1, taps).repeat(3, 1, 1, 1),
                          groups=3)
        down = F.conv2d(across, kernel.view(1, 1, taps, 1).repeat(3, 1, 1, 1),
                        groups=3)
        return down

    def forward(self, x, p):
        exposure, contrast, highlights, shadows = p[0], p[1], p[2], p[3]
        blacks, whites, gamma, temperature = p[4], p[5], p[6], p[7]
        tint, hue, hue_on, saturation = p[8], p[9], p[10], p[11]
        vibrance, lightness, clarity = p[12], p[13], p[14]
        dehaze, sharpness, deblur = p[15], p[16], p[17]
        grey = self.grey.view(1, 3, 1, 1)

        # TONE
        x = x * torch.pow(torch.tensor(2.0), exposure)
        x = (x - 0.5) * contrast + 0.5
        lum = (torch.clamp(x, 0.0, 1.0) * grey).sum(dim=1, keepdim=True)
        x = x + lum ** 2 * (highlights * 0.6) + (1.0 - lum) ** 2 * (shadows * 0.6)
        point = blacks * 0.2
        x = (x - point) / torch.clamp(1.0 - point, min=1e-3)
        x = x / torch.clamp(1.0 - whites * 0.2, min=1e-3)
        # The CPU clips and applies gamma only when gamma is not 1. Keep the
        # tone values when gamma is neutral, so both paths clip at the end.
        gamma_safe = torch.clamp(gamma, min=0.05)
        powered = torch.pow(torch.clamp(x, 0.0, 1.0), 1.0 / gamma_safe)
        x = torch.where(torch.abs(gamma_safe - 1.0) > 1e-6, powered, x)

        # COLOUR
        warm = temperature * 0.15
        x = torch.cat([x[:, 0:1] + warm, x[:, 1:2], x[:, 2:3] - warm], dim=1)
        x = torch.cat([x[:, 0:1], x[:, 1:2] - tint * 0.1, x[:, 2:3]], dim=1)

        # The hue turn is always worked out, then blended by hue_on. A hue of 0
        # gives the picture back exactly, so the graph needs no branch.
        clipped = torch.clamp(x, 0.0, 1.0)
        red, green, blue = clipped[:, 0:1], clipped[:, 1:2], clipped[:, 2:3]
        high = torch.maximum(torch.maximum(red, green), blue)
        low = torch.minimum(torch.minimum(red, green), blue)
        delta = high - low
        safe = torch.clamp(delta, min=1e-12)
        hue_now = torch.where(high == red, torch.remainder((green - blue) / safe, 6.0),
                              torch.where(high == green, (blue - red) / safe + 2.0,
                                          (red - green) / safe + 4.0))
        hue_now = torch.where(delta > 1e-12, hue_now * 60.0, torch.zeros_like(hue_now))
        sat_now = torch.where(high > 0.0, delta / torch.clamp(high, min=1e-12),
                              torch.zeros_like(high))
        turned = torch.remainder(hue_now + hue, 360.0) / 60.0
        sector = torch.floor(turned)
        frac = turned - sector
        low_c = high * (1.0 - sat_now)
        down_c = high * (1.0 - sat_now * frac)
        up_c = high * (1.0 - sat_now * (1.0 - frac))
        index = torch.remainder(sector.to(torch.int64), 6)
        out_r = torch.where(index == 0, high, torch.where(
            index == 1, down_c, torch.where(index == 2, low_c, torch.where(
                index == 3, low_c, torch.where(index == 4, up_c, high)))))
        out_g = torch.where(index == 0, up_c, torch.where(
            index == 1, high, torch.where(index == 2, high, torch.where(
                index == 3, down_c, torch.where(index == 4, low_c, low_c)))))
        out_b = torch.where(index == 0, low_c, torch.where(
            index == 1, low_c, torch.where(index == 2, up_c, torch.where(
                index == 3, high, torch.where(index == 4, high, down_c)))))
        turned_rgb = torch.cat([out_r, out_g, out_b], dim=1)
        x = x + (turned_rgb - x) * hue_on

        grey_now = (x * grey).sum(dim=1, keepdim=True)
        x = grey_now + (x - grey_now) * saturation
        grey_now = (x * grey).sum(dim=1, keepdim=True)
        clipped = torch.clamp(x, 0.0, 1.0)
        spread = (clipped.max(dim=1, keepdim=True).values -
                  clipped.min(dim=1, keepdim=True).values)
        x = grey_now + (x - grey_now) * (1.0 + vibrance * (1.0 - spread))
        x = x + lightness * 0.3

        # DETAIL, in the same order as the CPU steps
        x = x + (x - self.blur(x, self.k5)) * clarity
        maxc = torch.clamp(x, 0.0, 1.0).max(dim=1, keepdim=True).values
        dark = -F.max_pool2d(-maxc, 15, stride=1, padding=7)
        air = torch.clamp(dark.mean(), 0.2, 1.0)
        trans = torch.clamp(1.0 - 0.9 * (dark / torch.clamp(air, min=1e-3)), 0.1, 1.0)
        dehazed = torch.clamp((x - air) / trans + air, 0.0, 1.0)
        x = x + (dehazed - x) * dehaze
        x = x + (x - self.blur(x, self.k15)) * sharpness * 2.0
        padded = F.pad(x, (1, 1, 1, 1), mode="reflect")
        sharp = F.conv2d(padded, self.k3.view(1, 1, 3, 3).repeat(3, 1, 1, 1),
                         groups=3)
        x = x + (sharp - x) * deblur
        return x


class ToneColourVariant(torch.nn.Module):
    """A compact graph: tone and colour, plus optional hue and detail."""

    def __init__(self, hue=False, detail=False):
        super().__init__()
        self.hue = bool(hue)
        self.detail = bool(detail)
        if self.detail:
            self.register_buffer("k5", gaussian(5.0))
            self.register_buffer("k15", gaussian(1.5))
            self.register_buffer("k3", torch.tensor(
                [[0.0, -1.0, 0.0], [-1.0, 5.0, -1.0], [0.0, -1.0, 0.0]]))

    @staticmethod
    def blur(x, kernel):
        taps = int(kernel.numel())
        radius = (taps - 1) // 2
        padded = F.pad(x, (radius, radius, radius, radius), mode="reflect")
        across = F.conv2d(padded, kernel.view(1, 1, 1, taps).repeat(3, 1, 1, 1),
                          groups=3)
        down = F.conv2d(across, kernel.view(1, 1, taps, 1).repeat(3, 1, 1, 1),
                        groups=3)
        return down

    def forward(self, x, p):
        exposure, contrast, highlights, shadows = p[0], p[1], p[2], p[3]
        blacks, whites, gamma, temperature = p[4], p[5], p[6], p[7]
        tint, saturation, vibrance, lightness = p[8], p[9], p[10], p[11]
        grey = torch.tensor([0.299, 0.587, 0.114]).view(1, 3, 1, 1)

        # TONE
        x = x * torch.pow(torch.tensor(2.0), exposure)
        x = (x - 0.5) * contrast + 0.5
        lum = (torch.clamp(x, 0.0, 1.0) * grey).sum(dim=1, keepdim=True)
        x = x + lum ** 2 * (highlights * 0.6) + (1.0 - lum) ** 2 * (shadows * 0.6)
        point = blacks * 0.2
        x = (x - point) / torch.clamp(1.0 - point, min=1e-3)
        x = x / torch.clamp(1.0 - whites * 0.2, min=1e-3)
        # The CPU clips and applies gamma only when gamma is not 1. Keep the
        # tone values when gamma is neutral, so both paths clip at the end.
        gamma_safe = torch.clamp(gamma, min=0.05)
        powered = torch.pow(torch.clamp(x, 0.0, 1.0), 1.0 / gamma_safe)
        x = torch.where(torch.abs(gamma_safe - 1.0) > 1e-6, powered, x)

        # COLOUR
        warm = temperature * 0.15
        x = torch.cat([x[:, 0:1] + warm, x[:, 1:2], x[:, 2:3] - warm], dim=1)
        x = torch.cat([x[:, 0:1], x[:, 1:2] - tint * 0.1, x[:, 2:3]], dim=1)

        index = 12
        if self.hue:
            hue, hue_on = p[index], p[index + 1]
            index += 2
            clipped = torch.clamp(x, 0.0, 1.0)
            red, green, blue = clipped[:, 0:1], clipped[:, 1:2], clipped[:, 2:3]
            high = torch.maximum(torch.maximum(red, green), blue)
            low = torch.minimum(torch.minimum(red, green), blue)
            delta = high - low
            safe = torch.clamp(delta, min=1e-12)
            hue_now = torch.where(
                high == red, torch.remainder((green - blue) / safe, 6.0),
                torch.where(high == green, (blue - red) / safe + 2.0,
                            (red - green) / safe + 4.0))
            hue_now = torch.where(delta > 1e-12, hue_now * 60.0,
                                  torch.zeros_like(hue_now))
            sat_now = torch.where(high > 0.0, delta / torch.clamp(high, min=1e-12),
                                  torch.zeros_like(high))
            turned = torch.remainder(hue_now + hue, 360.0) / 60.0
            sector = torch.floor(turned)
            frac = turned - sector
            low_c = high * (1.0 - sat_now)
            down_c = high * (1.0 - sat_now * frac)
            up_c = high * (1.0 - sat_now * (1.0 - frac))
            idx = torch.remainder(sector.to(torch.int64), 6)
            out_r = torch.where(idx == 0, high, torch.where(
                idx == 1, down_c, torch.where(idx == 2, low_c, torch.where(
                    idx == 3, low_c, torch.where(idx == 4, up_c, high)))))
            out_g = torch.where(idx == 0, up_c, torch.where(
                idx == 1, high, torch.where(idx == 2, high, torch.where(
                    idx == 3, down_c, torch.where(idx == 4, low_c, low_c)))))
            out_b = torch.where(idx == 0, low_c, torch.where(
                idx == 1, low_c, torch.where(idx == 2, up_c, torch.where(
                    idx == 3, high, torch.where(idx == 4, high, down_c)))))
            turned_rgb = torch.cat([out_r, out_g, out_b], dim=1)
            x = x + (turned_rgb - x) * hue_on

        grey_now = (x * grey).sum(dim=1, keepdim=True)
        x = grey_now + (x - grey_now) * saturation
        grey_now = (x * grey).sum(dim=1, keepdim=True)
        clipped = torch.clamp(x, 0.0, 1.0)
        spread = (clipped.max(dim=1, keepdim=True).values -
                  clipped.min(dim=1, keepdim=True).values)
        x = grey_now + (x - grey_now) * (1.0 + vibrance * (1.0 - spread))
        x = x + lightness * 0.3

        if self.detail:
            clarity, sharpness, deblur = p[index], p[index + 1], p[index + 2]
            x = x + (x - self.blur(x, self.k5)) * clarity
            x = x + (x - self.blur(x, self.k15)) * sharpness * 2.0
            padded = F.pad(x, (1, 1, 1, 1), mode="reflect")
            sharp = F.conv2d(padded, self.k3.view(1, 1, 3, 3).repeat(3, 1, 1, 1),
                             groups=3)
            x = x + (sharp - x) * deblur
        return x


def export_graph(model, params, path):
    """Write one graph with image and params inputs."""
    image = torch.from_numpy(np.random.default_rng(1).random(
        (1, 3, 96, 128), dtype=np.float32))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    torch.onnx.export(
        model, (image, torch.from_numpy(params)), path,
        input_names=["image", "params"], output_names=["out"],
        dynamic_axes={"image": {2: "h", 3: "w"}, "out": {2: "h", 3: "w"}},
        opset_version=17, dynamo=False)
    print(f"Wrote {path} ({os.path.getsize(path)} bytes).")


def main():
    full_params = np.zeros(len(PARAM_KEYS), dtype=np.float32)
    full_params[PARAM_KEYS.index("contrast")] = 1.0
    full_params[PARAM_KEYS.index("gamma")] = 1.0
    full_params[PARAM_KEYS.index("saturation")] = 1.0
    export_graph(ToneColour().eval(), full_params,
                 os.path.join(ASSETS, "omp_tone_colour.onnx"))

    base = np.zeros(len(BASE_KEYS), dtype=np.float32)
    base[BASE_KEYS.index("contrast")] = 1.0
    base[BASE_KEYS.index("gamma")] = 1.0
    base[BASE_KEYS.index("saturation")] = 1.0
    hue_values = np.array([25.0, 1.0], dtype=np.float32)
    detail_values = np.array([0.5, 0.4, 0.3], dtype=np.float32)
    variants = (
        ("omp_tone_colour_light.onnx", False, False, base),
        ("omp_tone_colour_hue.onnx", True, False, np.concatenate([base, hue_values])),
        ("omp_tone_colour_detail.onnx", False, True,
         np.concatenate([base, detail_values])),
        ("omp_tone_colour_hue_detail.onnx", True, True,
         np.concatenate([base, hue_values, detail_values])),
    )
    for name, hue, detail, params in variants:
        export_graph(ToneColourVariant(hue=hue, detail=detail).eval(), params,
                     os.path.join(ASSETS, name))
    return 0


if __name__ == "__main__":
    sys.exit(main())
