"""Make omnipixel.ico, the icon used by the Windows app build.

Run:  python make_icon.py
"""

from PIL import Image, ImageDraw


def draw_icon(size):
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pad = max(1, size // 10)
    d.rounded_rectangle([pad, pad, size - pad - 1, size - pad - 1],
                        radius=max(2, size // 5), fill=(23, 37, 84, 255))
    d.rounded_rectangle([pad, pad, size - pad - 1, size - pad - 1],
                        radius=max(2, size // 5), outline=(37, 99, 235, 255),
                        width=max(1, size // 24))
    ring = max(2, int(size * 0.28))
    cx = cy = size // 2
    d.ellipse([cx - ring, cy - ring, cx + ring, cy + ring],
              outline=(255, 255, 255, 255), width=max(1, size // 12))
    dot = max(1, size // 12)
    d.ellipse([cx + ring - dot, cy - ring - dot, cx + ring + dot, cy - ring + dot],
              fill=(56, 189, 248, 255))
    return img


def main():
    sizes = [256, 128, 64, 48, 32, 16]
    base = draw_icon(sizes[0])
    base.save("omnipixel.ico", format="ICO", sizes=[(s, s) for s in sizes])
    print("Wrote omnipixel.ico")


if __name__ == "__main__":
    main()
