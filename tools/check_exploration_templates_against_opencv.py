"""Check the converted exploration templates against EAB's loader arithmetic, run with EAB's own OpenCV. Development only.

Usage: /path/to/opencv-4.8.1-python tools/check_exploration_templates_against_opencv.py --eab /path/to/EAB

EAB reads every template with cv2.imdecode(..., IMREAD_COLOR), takes the marker's crop, and turns its `exclude`
rectangles into a mask (NodeObserver, RecruitmentObserver, template_masks.apply_exclusions). This does the same
with OpenCV 4.8.1, the version EAB pins, for every entry tools/convert_exploration.py ships, and compares with
exploration_templates.npz value by value. OpenCV must be 4.8.1. Exit code 1 on any difference.
Never imports or runs EAB code: it reads EAB's layout files and images.
"""
import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / 'resource-project' / 'agent' / 'eabmobile' / 'maa' / 'data' / 'exploration_templates.npz'


def read_bgr(path):
    """EAB's read_image with IMREAD_COLOR."""
    return cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR)


def load(source, definition):
    """EAB's loader: the crop, then the exclusions as a 0/255 mask stacked as a fourth channel."""
    if 'crop' in definition:
        x, y, w, h = definition['crop']
        source = source[y:y + h, x:x + w]
    if not definition.get('exclude'):
        return source, None
    height, width = source.shape[:2]
    mask = np.full((height, width), 255, np.uint8)
    for x, y, w, h in definition['exclude']:
        mask[y:y + h, x:x + w] = 0
    return source[:, :, :3], mask


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--eab', required=True, help='path to a checkout of pelierze/EAB')
    args = parser.parse_args()
    if not cv2.__version__.startswith('4.8.1'):
        raise SystemExit(f'OpenCV 4.8.1 required (EAB requirements.txt); this interpreter has {cv2.__version__}')
    eab = Path(args.eab)
    node = json.loads((eab / 'src/chaos/node_layout.json').read_text(encoding='utf-8'))
    recruit = json.loads((eab / 'src/chaos/recruitment_layout.json').read_text(encoding='utf-8'))
    heroes = eab / 'images/chaos/hero_selection'
    loaded = {}  # entry -> (bgr, mask or None)
    for name, definition in node['markers'].items():
        loaded['n_' + name] = load(read_bgr(eab / definition['file']), definition)
    for name, definition in recruit['markers'].items():
        bgr, mask = load(read_bgr(heroes / definition['file']), definition)
        loaded['r_' + name] = (bgr, mask)
        for index, filename in enumerate(definition.get('alternate_files', []), 1):
            loaded[f'r_{name}__alt{index}'] = (read_bgr(heroes / filename), None)
    for path in sorted((eab / 'images/chaos/node_progression/templates/blocked_choices').glob('*.png')):
        source = read_bgr(path)
        crop = node.get('blocked_choice_crops', {}).get(path.name)
        if crop:
            x, y, w, h = crop
            source = source[y:y + h, x:x + w]
        loaded['blocked_' + path.stem] = (source, None)
    for path in sorted((eab / 'images/chaos/node_progression/templates/classes').glob('class_*.png')):
        loaded['class_' + path.stem[len('class_'):]] = (read_bgr(path), None)
    for card in ('select_supply_1', 'select_supply_2'):
        loaded['theme_' + card] = (read_bgr(heroes / 'templates/themes' / f'{card}.png'), None)

    with np.load(ARCHIVE) as archive:
        shipped = {name: archive[name] for name in archive.files}
    problems = []
    if {name[:-4] for name in shipped if name.endswith('_bgr')} != set(loaded):
        problems.append('the entries differ from the layouts')
    values = masks = 0
    for key, (bgr, mask) in loaded.items():
        mine = shipped[key + '_bgr']
        if mine.shape != bgr.shape:
            problems.append(f'{key}: shape {mine.shape} vs OpenCV {bgr.shape}')
            continue
        values += mine.size
        if not (mine == bgr).all():
            problems.append(f'{key}: {(mine != bgr).sum()} differing values')
        if mask is not None:
            masks += mask.size
            if not (shipped[key + '_mask'] == (mask > 0)).all():
                problems.append(f'{key}: mask differs')
    markers = len(node['markers']) + len(recruit['markers'])
    print(f'markers {markers} (node {len(node["markers"])}, recruitment {len(recruit["markers"])}), entries {len(loaded)}')
    print(f'BGR values compared {values:,} in {len(loaded)} entries; mask values {masks:,} in '
          f'{sum(1 for _, mask in loaded.values() if mask is not None)} entries')
    if problems:
        for problem in problems:
            print('DIFFERS:', problem)
        raise SystemExit(1)
    print(f'all {values:,} values identical to what EAB\'s loader reads with OpenCV {cv2.__version__}')


if __name__ == '__main__':
    main()
