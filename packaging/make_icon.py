"""Génère packaging/photobooth.ico (icône de l'application et de l'installeur). Usage : python packaging/make_icon.py"""
import os
from PIL import Image, ImageDraw


def draw(size: int = 512) -> Image.Image:
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    grad = Image.new("RGBA", (size, size))
    gp = grad.load()
    for y in range(size):
        for x in range(size):
            t = (x + y) / (2 * size)
            gp[x, y] = (int(255 - 0 * t), int(95 + 60 * t), int(126 - 34 * t), 255)      # corail -> orange
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1), radius=int(size * 0.22), fill=255)
    im.paste(grad, (0, 0), mask)
    d = ImageDraw.Draw(im)
    s = size / 512
    d.rounded_rectangle((76 * s, 160 * s, 436 * s, 380 * s), radius=int(36 * s), fill="white")        # boîtier
    d.rounded_rectangle((176 * s, 124 * s, 270 * s, 176 * s), radius=int(14 * s), fill="white")       # prisme
    d.ellipse((186 * s, 186 * s, 326 * s, 326 * s), fill=(40, 40, 60, 255))                          # objectif
    d.ellipse((208 * s, 208 * s, 304 * s, 304 * s), fill=(255, 95, 126, 255))
    d.ellipse((234 * s, 234 * s, 262 * s, 262 * s), fill="white")
    d.ellipse((364 * s, 190 * s, 400 * s, 226 * s), fill=(255, 154, 92, 255))                        # flash
    return im


if __name__ == "__main__":
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "photobooth.ico")
    draw().save(out, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("écrit :", out)
