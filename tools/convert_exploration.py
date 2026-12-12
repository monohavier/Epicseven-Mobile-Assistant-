"""Convert EAB's exploration templates for this project.

Usage: python tools/convert_exploration.py --eab /path/to/EAB [--out resource-project/resource] [--part all|templates|outline]

EAB cuts its exploration markers out of screenshots when it loads them (NodeObserver and RecruitmentObserver): the
file is read as BGR with its alpha ignored, `crop` is taken, and every `exclude` rectangle becomes a hole in a mask.
This writes that result once, so that the agent needs no image decoder:
  resource-project/agent/eabmobile/maa/data/exploration_templates.npz   <entry>_bgr (HxWx3 uint8) per entry, <entry>_mask
                                                                        (bool) where a marker has exclusions, menu_outline
  resource-project/agent/eabmobile/exploration/data/*.json               EAB's two layout files, unchanged
  <out>/image/exploration/<entry>.png                                   the same pixels for MaaFramework TemplateMatch;
                                                                        an excluded rectangle is pure green (green_mask)
Entries: n_<marker> for node_layout.json, r_<marker> for recruitment_layout.json, r_<marker>__alt<k> for a portrait's
alternate files, blocked_<name> for the blocked-item icons, class_<role> for the class icons, theme_<card> for the
two theme cards.

`--part outline` draws EAB's menu outline model (noncombat._outline: cv2.line and cv2.ellipse, which are not
reproduced in NumPy) and needs OpenCV 4.8.1, the version EAB pins, in the interpreter. Run the whole tool with
opencv-python-headless==4.8.1.78 (docs/BUILD.md, "템플릿 다시 만들기"); `--part templates` needs numpy and Pillow only.
Reads EAB data files only; never imports or runs EAB code.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

try:
    import cv2
except ImportError:  # the templates do not need it
    cv2 = None

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / 'resource-project' / 'agent' / 'eabmobile' / 'maa' / 'data' / 'exploration_templates.npz'
LAYOUTS = ROOT / 'resource-project' / 'agent' / 'eabmobile' / 'exploration' / 'data'
GREEN = np.array([0, 255, 0], np.uint8)  # BGR: what MaaFramework's green_mask leaves out of a template
THEME_CARDS = ('select_supply_1', 'select_supply_2')


def read_bgr(path):
    """EAB's read_image with IMREAD_COLOR: 8-bit BGR, the alpha channel dropped."""
    with Image.open(path) as image:
        rgb = np.asarray(image.convert('RGB'))
    return np.ascontiguousarray(rgb[:, :, ::-1])


def cut(source, definition, name):
    """EAB's loader for one marker: the crop, then the exclusion rectangles as holes of a mask."""
    if 'crop' in definition:
        x, y, w, h = definition['crop']
        if min(x, y) < 0 or min(w, h) <= 0 or x + w > source.shape[1] or y + h > source.shape[0]:
            raise SystemExit(f'crop outside the image: {name}')
        source = source[y:y + h, x:x + w]
    mask = np.ones(source.shape[:2], bool)
    height, width = source.shape[:2]
    for x, y, w, h in definition.get('exclude', []):
        if min(x, y) < 0 or min(w, h) <= 0 or x + w > width or y + h > height:
            raise SystemExit(f'exclusion outside the marker: {name}')
        mask[y:y + h, x:x + w] = False
    if not mask.any():
        raise SystemExit(f'empty mask: {name}')
    return source, mask


def ship(arrays, image_dir, key, bgr, mask):
    """The array pair for the agent and the PNG for MaaFramework. The PNG is written only when its pixels differ
    from the file that is there: run again with another Pillow, the same pixels came in other bytes (every one of
    the 306 files, v0.3.10), and a change of two markers would have shown as a change of all of them."""
    rgb = np.where(mask[..., None], bgr, GREEN)[:, :, ::-1]
    path = image_dir / f'{key}.png'
    arrays[f'{key}_bgr'] = bgr
    if not mask.all():
        arrays[f'{key}_mask'] = mask
    if path.exists():
        try:
            with Image.open(path) as image:
                if np.array_equal(np.asarray(image.convert('RGB')), rgb):
                    print(f'{key}: {bgr.shape[1]}x{bgr.shape[0]} (unchanged)' + ('' if mask.all() else f', excluded {1 - mask.mean():.0%}'))
                    return
        except OSError:  # not an image: written again below
            pass
    Image.fromarray(np.ascontiguousarray(rgb)).save(path)
    print(f'{key}: {bgr.shape[1]}x{bgr.shape[0]}' + ('' if mask.all() else f', excluded {1 - mask.mean():.0%}'))


def convert_templates(eab, out):
    node = json.loads((eab / 'src/chaos/node_layout.json').read_text(encoding='utf-8'))
    recruit = json.loads((eab / 'src/chaos/recruitment_layout.json').read_text(encoding='utf-8'))
    image_dir = out / 'image' / 'exploration'
    image_dir.mkdir(parents=True, exist_ok=True)
    arrays, whole, shipped = {}, None, set()

    def kept(shape):
        return np.ones(shape[:2], bool)

    def ship_entry(key, bgr, mask):
        shipped.add(key)
        ship(arrays, image_dir, key, bgr, mask)

    for name, definition in node['markers'].items():
        ship_entry('n_' + name, *cut(read_bgr(eab / definition['file']), definition, name))
    heroes = eab / 'images/chaos/hero_selection'
    for name, definition in recruit['markers'].items():
        bgr, mask = cut(read_bgr(heroes / definition['file']), definition, name)
        ship_entry('r_' + name, bgr, mask)
        for index, filename in enumerate(definition.get('alternate_files', []), 1):
            alternate = read_bgr(heroes / filename)  # a portrait's other look, already cut like the portrait
            if alternate.shape != bgr.shape:
                raise SystemExit(f'alternate of another size: {name}: {filename}')
            ship_entry(f'r_{name}__alt{index}', alternate, kept(alternate.shape))
    # Registries EAB loads by directory: every blocked-item icon (cropped to the icon where the layout says so),
    # every class icon, and the two theme cards.
    for path in sorted((eab / 'images/chaos/node_progression/templates/blocked_choices').glob('*.png')):
        source = read_bgr(path)
        crop = node.get('blocked_choice_crops', {}).get(path.name)
        if crop:
            x, y, w, h = crop
            if min(x, y) < 0 or min(w, h) <= 0 or x + w > source.shape[1] or y + h > source.shape[0]:
                raise SystemExit(f'crop outside the image: {path.name}')
            source = source[y:y + h, x:x + w]
        ship_entry('blocked_' + path.stem, source, kept(source.shape))
    for path in sorted((eab / 'images/chaos/node_progression/templates/classes').glob('class_*.png')):
        source = read_bgr(path)
        ship_entry('class_' + path.stem[len('class_'):], source, kept(source.shape))
    for card in THEME_CARDS:
        source = read_bgr(heroes / 'templates/themes' / f'{card}.png')
        ship_entry('theme_' + card, source, kept(source.shape))
    # After the entries, not before: a PNG that is there already shows the same pixels as its entry (ship).
    for stale in image_dir.glob('*.png'):
        if stale.stem not in shipped:  # an entry EAB no longer has
            print(f'{stale.stem}: removed')
            stale.unlink()
    LAYOUTS.mkdir(parents=True, exist_ok=True)
    for name in ('node_layout.json', 'recruitment_layout.json'):
        data = (eab / 'src/chaos' / name).read_bytes()
        if not (LAYOUTS / name).exists() or (LAYOUTS / name).read_bytes() != data:
            (LAYOUTS / name).write_bytes(data)
    return arrays


def menu_outline():
    """EAB's noncombat._outline(330, 94): a one-pixel rounded frame, drawn with OpenCV as EAB draws it."""
    if cv2 is None:
        raise SystemExit('the menu outline needs OpenCV: run with an interpreter that has opencv-python-headless '
                         '(EAB pins 4.8.1.78), or pass --part templates')
    if not cv2.__version__.startswith('4.8.1'):
        raise SystemExit(f'OpenCV 4.8.1 required (EAB requirements.txt); this interpreter has {cv2.__version__}')
    width, height, radius = 330, 94, 16
    model = np.zeros((height, width), np.float32)
    cv2.line(model, (radius, 2), (width - radius - 1, 2), 1)
    cv2.line(model, (radius, height - 3), (width - radius - 1, height - 3), 1)
    cv2.line(model, (2, radius), (2, height - radius - 1), 1)
    cv2.line(model, (width - 3, radius), (width - 3, height - radius - 1), 1)
    for center, start, end in (((radius, radius), 180, 270), ((width - radius - 1, radius), 270, 360),
                               ((radius, height - radius - 1), 90, 180), ((width - radius - 1, height - radius - 1), 0, 90)):
        cv2.ellipse(model, center, (radius - 2, radius - 2), 0, start, end, 1, 1)
    model[30:66, width - 20:width] = 0  # the sparkle on the right edge moves
    return model


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--eab', required=True, help='path to a checkout of pelierze/EAB')
    parser.add_argument('--out', default=str(ROOT / 'resource-project' / 'resource'))
    parser.add_argument('--part', choices=('all', 'templates', 'outline'), default='all')
    args = parser.parse_args()
    if args.part == 'outline':
        with np.load(ARCHIVE) as archive:
            arrays = {name: archive[name] for name in archive.files}
    else:
        arrays = convert_templates(Path(args.eab), Path(args.out))
    if args.part in ('all', 'outline'):
        arrays['menu_outline'] = menu_outline()
    np.savez_compressed(ARCHIVE, **arrays)
    print('wrote', ARCHIVE.relative_to(ROOT), f'({len(arrays)} arrays, {ARCHIVE.stat().st_size // 1024} KB)')


if __name__ == '__main__':
    main()
