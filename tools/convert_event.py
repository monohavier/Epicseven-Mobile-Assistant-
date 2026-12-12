"""Convert EAB's minigame event templates for this project.

Usage: python tools/convert_event.py --eab /path/to/EAB

EAB's event observer (src/event/events/minigame/observer.py) reads each marker of its screen layout as BGR with its
alpha ignored, and turns the marker's `exclusions` into holes of a mask (src/chaos/template_masks.py
apply_exclusions). This writes that result once, so that the agent needs no image decoder:
  resource-project/agent/eabmobile/maa/data/event_templates.npz   <marker>_bgr (HxWx3 uint8) per marker, <marker>_mask
                                                                   (bool) where a marker has exclusions
  resource-project/agent/eabmobile/event/data/event_layout.json   EAB's screen_layout.json, unchanged
  resource-project/agent/eabmobile/event/data/event_config.json   EAB's event_config.json, unchanged
The markers are matched in NumPy only (their regions are small), so no PNG is written for MaaFramework.
Reads EAB data files only; never imports or runs EAB code. Needs numpy and Pillow.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / 'resource-project' / 'agent' / 'eabmobile' / 'maa' / 'data' / 'event_templates.npz'
DATA = ROOT / 'resource-project' / 'agent' / 'eabmobile' / 'event' / 'data'
PACKAGE = Path('src/event/events/minigame')


def read_bgr(path):
    """EAB's read_image with IMREAD_COLOR: 8-bit BGR, the alpha channel dropped."""
    with Image.open(path) as image:
        rgb = np.asarray(image.convert('RGB'))
    return np.ascontiguousarray(rgb[:, :, ::-1])


def cut(source, definition, name):
    """EAB's loader for one event marker: the image as it is, the exclusion rectangles as holes of a mask."""
    height, width = source.shape[:2]
    mask = np.ones((height, width), bool)
    for x, y, w, h in definition.get('exclusions', []):
        if min(x, y) < 0 or min(w, h) <= 0 or x + w > width or y + h > height:
            raise SystemExit(f'exclusion outside the marker: {name}')
        mask[y:y + h, x:x + w] = False
    if not mask.any():
        raise SystemExit(f'empty mask: {name}')
    return source, mask


def convert(eab):
    """The arrays of the archive; the two layout files are copied as they are."""
    layout = json.loads((eab / PACKAGE / 'screen_layout.json').read_text(encoding='utf-8'))
    arrays = {}
    for name, marker in layout['markers'].items():
        bgr, mask = cut(read_bgr(eab / marker['file']), marker, name)
        arrays[f'{name}_bgr'] = bgr
        if not mask.all():
            arrays[f'{name}_mask'] = mask
        print(f'{name}: {bgr.shape[1]}x{bgr.shape[0]}' + ('' if mask.all() else f', excluded {1 - mask.mean():.0%}'))
    DATA.mkdir(parents=True, exist_ok=True)
    for source, target in (('screen_layout.json', 'event_layout.json'), ('event_config.json', 'event_config.json')):
        data = (eab / PACKAGE / source).read_bytes()
        if not (DATA / target).exists() or (DATA / target).read_bytes() != data:
            (DATA / target).write_bytes(data)
    return arrays


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--eab', required=True, help='path to a checkout of pelierze/EAB')
    args = parser.parse_args()
    arrays = convert(Path(args.eab))
    np.savez_compressed(ARCHIVE, **arrays)
    print('wrote', ARCHIVE.relative_to(ROOT), f'({len(arrays)} arrays, {ARCHIVE.stat().st_size // 1024} KB)')


if __name__ == '__main__':
    main()
