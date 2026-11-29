"""Convert EAB's secret-shop and penguin templates for this project.

Usage: python tools/convert_templates.py --eab /path/to/EAB [--out resource-project/resource] [--part all|shop|penguin]

Writes, per template, a green-masked PNG for MaaFramework TemplateMatch (green_mask=True) under
<out>/image/shop/ and <out>/image/penguin/, plus one NPZ of BGR pixels and masks for the NumPy color bound and
glyph reader at resource-project/agent/eabmobile/maa/data/{shop,penguin}_templates.npz.
The shop items also ship at half resolution (itemhalf_*): when the capture was resized, the full-size score of
an icon drops to about the 0.95 threshold while the half-size score stays above it.
Reads EAB image files only; never imports or runs EAB code.

The penguin egg and Stigma icon ship at several scales, resized exactly as EAB does it (cv2.resize: INTER_AREA
below 1, INTER_CUBIC above). OpenCV's INTER_AREA is not an area average at these scales, so it cannot be
reproduced in NumPy: `--part penguin` and `--part all` need OpenCV. Run them with an interpreter that has
opencv-python-headless (EAB pins 4.8.1.78), numpy and Pillow. The shop part needs numpy and Pillow only.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

try:
    import cv2
except ImportError:  # the shop part does not need it
    cv2 = None

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'resource-project' / 'agent'))
from eabmobile.maa import cv, glyph  # noqa: E402

# output stem -> EAB file relative to the EAB root
SOURCES = {
    'item_mystic_medal': 'images/items/mystic_medal.png',
    'item_covenant_bookmark': 'images/items/covenant_bookmark.PNG',
    'item_friendship_point': 'images/items/friendship_point.png',
    'btn_buy': 'images/buttons/buy_button.png',
    'btn_confirm': 'images/buttons/confirm_button.png',
    'btn_purchase': 'images/buttons/purchase_button.png',
    'btn_purchase_disabled': 'images/buttons/purchase_button_disabled.png',
    'btn_refresh': 'images/buttons/refresh_button.png',
}
EGG_SCALES = (0.55, 0.6, 0.65, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95, 1.0)  # EAB PenguinBot.EGG_MATCH_SCALES
STIGMA_SCALES = (0.95, 1.0, 1.05)  # EAB PenguinBot.STIGMA_MATCH_SCALES
# output stem -> (EAB file under images/penguin, scales it ships at)
PENGUIN = {
    'egg': ('egg.png', EGG_SCALES),
    'stigma': ('stigma.png', STIGMA_SCALES),
    'plus_one': ('+1.png', (1.0,)),
    'max_box': ('quantity_button.png', (1.0,)),
    'fifty': ('50check.png', (1.0,)),
    'close': ('close.png', (1.0,)),
}
GREEN = np.array([0, 255, 0], dtype=np.uint8)  # BGR: skipped by MaaFramework when green_mask is on
DATA = ROOT / 'resource-project' / 'agent' / 'eabmobile' / 'maa' / 'data'


def load_bgr(path):
    """PIL decodes RGB; MaaFramework reads PNG as BGR, so BGR is what we keep everywhere."""
    with Image.open(path) as image:
        rgba = np.asarray(image.convert('RGBA'))
    return rgba[:, :, 2::-1].copy(), rgba[:, :, 3] > 0


def mask_of(filename, alpha, excludes):
    """Mask = opaque pixels minus the label rectangles EAB cuts out of its button templates."""
    definition = excludes.get(filename) or {}
    mask = alpha.copy()
    for x, y, w, h in definition.get('exclude', []):
        mask[y:y + h, x:x + w] = False
    if not mask.any():
        raise SystemExit(f'empty mask: {filename}')
    return mask


def inner_crop(bgr, mask):
    """EAB's stable_inner crop: keep x 12%~88% and y 12%~80% of the slot."""
    height, width = bgr.shape[:2]
    left, top = max(1, round(width * 0.12)), max(1, round(height * 0.12))
    right, bottom = round(width * 0.88), round(height * 0.80)
    core, core_mask = bgr[top:bottom, left:right], mask[top:bottom, left:right]
    if min(core.shape[:2]) < 12 or core.shape[0] * core.shape[1] < width * height * 0.40:
        return None
    return core, core_mask, np.array([left, top])


def save_png(path, bgr):
    Image.fromarray(bgr[:, :, ::-1]).save(path)


def ship(arrays, image_dir, name, pixels, mask):
    save_png(image_dir / f'{name}.png', np.where(mask[..., None], pixels, GREEN))
    arrays[f'{name}_bgr'], arrays[f'{name}_mask'] = pixels, mask
    print(f'{name}: {pixels.shape[1]}x{pixels.shape[0]}, mask {mask.mean():.0%}')


def convert_shop(eab, out):
    excludes = json.loads((eab / 'images' / 'buttons' / 'template_masks.json').read_text(encoding='utf-8'))
    image_dir = out / 'image' / 'shop'
    image_dir.mkdir(parents=True, exist_ok=True)
    arrays = {}
    for stem, source in SOURCES.items():
        bgr, alpha = load_bgr(eab / source)
        mask = mask_of(Path(source).name, alpha, excludes)
        ship(arrays, image_dir, stem, bgr, mask)
        if stem.startswith('item_'):
            core = inner_crop(bgr, mask)
            if core is not None:
                inner = f'iteminner_{stem[len("item_"):]}'
                ship(arrays, image_dir, inner, core[0], core[1])
                arrays[f'{inner}_origin'] = core[2]
                print(f'{inner}: at {tuple(int(v) for v in core[2])}')
                # Half resolution by 2x2 averaging, as the capture side does it (cv.resize_area_half).
                half = f'itemhalf_{stem[len("item_"):]}'
                ship(arrays, image_dir, half, cv.resize_area_half(bgr), cv.half_mask(mask))
    arrays['glyph_active'], arrays['glyph_sold'] = glyph.references(
        arrays['btn_purchase_bgr'], arrays['btn_purchase_disabled_bgr'])
    np.savez_compressed(DATA / 'shop_templates.npz', **arrays)
    print('wrote', (DATA / 'shop_templates.npz').relative_to(ROOT))


def scaled(stem, scale, count):
    """egg -> egg_s055 ... egg_s100 when the template ships at several scales, egg otherwise."""
    return f'{stem}_s{round(scale * 100):03d}' if count > 1 else stem


def resize(bgr, scale):
    """EAB PenguinBot._load_template for a three-channel template."""
    interpolation = cv2.INTER_CUBIC if scale > 1.0 else cv2.INTER_AREA
    return cv2.resize(bgr, None, fx=scale, fy=scale, interpolation=interpolation)


def convert_penguin(eab, out):
    if cv2 is None:
        raise SystemExit('the penguin scales need OpenCV: run with an interpreter that has opencv-python-headless '
                         '(EAB pins 4.8.1.78), or pass --part shop')
    excludes = json.loads((eab / 'images' / 'penguin' / 'template_masks.json').read_text(encoding='utf-8'))
    image_dir = out / 'image' / 'penguin'
    image_dir.mkdir(parents=True, exist_ok=True)
    arrays = {}
    for stem, (filename, scales) in PENGUIN.items():
        bgr, alpha = load_bgr(eab / 'images' / 'penguin' / filename)
        mask = mask_of(filename, alpha, excludes)
        for scale in scales:
            # Only the unscaled templates carry a mask; the scaled ones (egg, Stigma icon) never do.
            pixels = bgr if scale == 1.0 else resize(bgr, scale)
            pixels_mask = mask if scale == 1.0 else np.ones(pixels.shape[:2], dtype=bool)
            ship(arrays, image_dir, scaled(stem, scale, len(scales)), pixels, pixels_mask)
    np.savez_compressed(DATA / 'penguin_templates.npz', **arrays)
    print('wrote', (DATA / 'penguin_templates.npz').relative_to(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--eab', required=True, help='path to a checkout of pelierze/EAB')
    parser.add_argument('--out', default=str(ROOT / 'resource-project' / 'resource'))
    parser.add_argument('--part', choices=('all', 'shop', 'penguin'), default='all')
    args = parser.parse_args()
    eab, out = Path(args.eab), Path(args.out)
    if args.part in ('all', 'shop'):
        convert_shop(eab, out)
    if args.part in ('all', 'penguin'):
        convert_penguin(eab, out)


if __name__ == '__main__':
    main()
