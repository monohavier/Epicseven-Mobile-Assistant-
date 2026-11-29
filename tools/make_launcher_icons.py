"""Make the launcher icons of the host app from one square artwork.

Usage: .venv/bin/python tools/make_launcher_icons.py [--source host-overlay/icon/epic-seven-assistant.png]

Writes, under host-overlay/app/src/main/res/, the files the host (MaaFwApp) already ships, with the same names
and pixel sizes, so that the build's plain copy of the overlay replaces them:
  mipmap-<density>/ic_launcher_foreground.webp   the adaptive icon's foreground on the 108dp canvas: the artwork
                                                 at 64% over the same artwork enlarged to the canvas and
                                                 blurred. A launcher masks an adaptive icon to a circle
                                                 (two thirds of the canvas at the least) or a rounded square;
                                                 the lettering, which spans the artwork's width, stays whole
                                                 inside the smallest of them, and the blurred copy fills
                                                 whatever else the mask shows
  mipmap-<density>/ic_launcher.webp              the artwork inset to 70%: the Android 12 splash screen clips this
                                                 bitmap to a circle, and a square of side 0.707 fits in one
  mipmap-<density>/ic_launcher_round.webp        the artwork inset to 70% and clipped to a circle
  values/ic_launcher_background.xml              the adaptive background and splash colour: the artwork's top edge
The adaptive icon XML and the splash theme are the host's own and are left alone.
"""
import argparse
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
RES = ROOT / 'host-overlay' / 'app' / 'src' / 'main' / 'res'
LEGACY = {'mdpi': 48, 'hdpi': 72, 'xhdpi': 96, 'xxhdpi': 144, 'xxxhdpi': 192}   # launcher icon, px
INSET = 0.70   # share of the square the artwork occupies in the splash and round bitmaps
FOREGROUND = 0.64  # share of the adaptive canvas the artwork occupies
BACKDROP_BLUR = 16  # the backdrop is the artwork blurred with a radius of the canvas side divided by this


def foreground(artwork, size, background):
    """The artwork at FOREGROUND of the canvas over the same artwork enlarged to the canvas and blurred."""
    enlarged = artwork.resize((size, size), Image.LANCZOS)
    # The artwork has transparent corners; lay it on the background colour first, so that the blur has no
    # transparent fringe to smear.
    flat = Image.new('RGBA', (size, size), background)
    flat.alpha_composite(enlarged)
    out = flat.filter(ImageFilter.GaussianBlur(size / BACKDROP_BLUR))
    side = int(round(size * FOREGROUND))
    layer = artwork.resize((side, side), Image.LANCZOS)
    out.paste(layer, ((size - side) // 2, (size - side) // 2), layer)
    return out


def inset(artwork, size, circular):
    """The artwork shrunk to INSET of the square, centred, on a transparent square."""
    side = int(round(size * INSET))
    layer = artwork.resize((side, side), Image.LANCZOS)
    canvas = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    canvas.paste(layer, ((size - side) // 2, (size - side) // 2))
    if circular:
        mask = Image.new('L', (size * 4, size * 4), 0)
        from PIL import ImageDraw
        ImageDraw.Draw(mask).ellipse((0, 0, size * 4 - 1, size * 4 - 1), fill=255)
        canvas.putalpha(mask.resize((size, size), Image.LANCZOS))
    return canvas


def top_colour(artwork):
    """The average opaque colour of the artwork's top rows, as #rrggbb."""
    pixels = np.asarray(artwork).astype(np.float64)
    rows = pixels[:max(1, pixels.shape[0] // 20), :, :3]
    alpha = pixels[:max(1, pixels.shape[0] // 20), :, 3]
    mean = (rows * alpha[..., None]).sum(axis=(0, 1)) / max(alpha.sum(), 1)
    return '#%02x%02x%02x' % tuple(int(round(value)) for value in mean)


def save(image, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, 'WEBP', lossless=True)
    print(f'{path.relative_to(ROOT)}  {image.size[0]}x{image.size[1]}  {path.stat().st_size // 1024} KB')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--source', default=str(ROOT / 'host-overlay' / 'icon' / 'epic-seven-assistant.png'))
    args = parser.parse_args()
    with Image.open(args.source) as image:
        artwork = image.convert('RGBA')
    if artwork.size[0] != artwork.size[1]:
        raise SystemExit('the artwork must be square')
    colour = top_colour(artwork)
    for density, size in LEGACY.items():
        folder = RES / f'mipmap-{density}'
        save(foreground(artwork, size * 9 // 4, colour), folder / 'ic_launcher_foreground.webp')   # 108dp at this density
        save(inset(artwork, size, circular=False), folder / 'ic_launcher.webp')
        save(inset(artwork, size, circular=True), folder / 'ic_launcher_round.webp')
    (RES / 'values').mkdir(parents=True, exist_ok=True)
    (RES / 'values' / 'ic_launcher_background.xml').write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n<resources>\n'
        f'    <color name="ic_launcher_background">{colour}</color>\n</resources>\n', encoding='utf-8')
    print(f'values/ic_launcher_background.xml  {colour}')


if __name__ == '__main__':
    main()
