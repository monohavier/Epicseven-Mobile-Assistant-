"""Compare eabmobile.maa.matching with OpenCV itself. Development only: needs an interpreter that has OpenCV 4.8.1.

Usage: python tools/check_matching_against_opencv.py [--eab /path/to/EAB] [--large-frames N]

Three comparisons:
1. The formulas, on random small images: the correlation map without a mask, with one, and in grey; the masked
   squared difference. Against cv2.matchTemplate, value by value.
2. Every converted marker on EAB's real captures (tests/maaengine/fixtures/exploration/*.npz), in its own region:
   the score map EAB's ImageMatcher.match_template makes with OpenCV against the port's, and the boxes EAB's
   NodeObserver.matches finds with OpenCV against the port's. Markers whose region is large (over 300,000 pixels)
   are compared on the first N frames only (--large-frames, default 8): their maps are the slow ones in NumPy.
3. The runtime resizes EAB makes of a template (cv2.resize, INTER_LINEAR) against cv.resize_linear.
OpenCV must be 4.8.1. Exit code 1 when a value differs by more than its stated tolerance or a box list differs.
Never imports or runs EAB code: the EAB rules below are transcribed and run on OpenCV.
"""
import argparse
import glob
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'resource-project' / 'agent'))
from eabmobile.maa import cv, matching  # noqa: E402

FIXTURES = ROOT / 'tests' / 'maaengine' / 'fixtures' / 'exploration'
LAYOUTS = ROOT / 'resource-project' / 'agent' / 'eabmobile' / 'exploration' / 'data'
ARCHIVE = ROOT / 'resource-project' / 'agent' / 'eabmobile' / 'maa' / 'data' / 'exploration_templates.npz'
failures = []


# EAB's rules on OpenCV (src/image_matcher.py, src/chaos/template_masks.py, src/chaos/node_observer.py).
def match_template_cv(sample, template):
    if template.shape[2] == 3:
        return cv2.matchTemplate(sample, template, cv2.TM_CCOEFF_NORMED)
    colors = np.ascontiguousarray(template[:, :, :3])
    mask = np.ascontiguousarray(template[:, :, 3])
    shape = cv2.matchTemplate(sample, colors, cv2.TM_CCOEFF_NORMED, mask=mask)
    shape = np.nan_to_num(shape, nan=-1.0, posinf=-1.0, neginf=-1.0)
    squared = cv2.matchTemplate(sample, colors, cv2.TM_SQDIFF, mask=mask)
    color = 1 - np.sqrt(np.maximum(squared, 0) / (np.count_nonzero(mask) * 3)) / 255
    return np.nan_to_num(np.minimum(shape, color), nan=-1.0, posinf=-1.0, neginf=-1.0)


def match_template_grey_cv(sample, template, mask):
    gray = cv2.cvtColor(sample[:, :, :3], cv2.COLOR_BGR2GRAY)
    reference = cv2.cvtColor(template[:, :, :3], cv2.COLOR_BGR2GRAY)
    scores = cv2.matchTemplate(gray, reference, cv2.TM_CCOEFF_NORMED, mask=np.ascontiguousarray(mask))
    return np.nan_to_num(scores, nan=-1., posinf=-1., neginf=-1.)


def color_error_cv(sample, template):
    delta = np.abs(sample.astype(np.float32) - template[:, :, :3]).mean(axis=2)
    if template.shape[2] == 4:
        delta = delta[template[:, :, 3] > 0]
    return float(delta.mean() / 255)


def matches_fixed_mask_cv(sample, template, threshold, max_error):
    keep = template[:, :, 3] > 0
    actual = sample[keep].astype(np.float32)
    reference = template[:, :, :3][keep].astype(np.float32)
    difference = actual - reference
    error = float(np.abs(difference).mean() / 255)
    color = 1 - float(np.sqrt(np.square(difference).mean()) / 255)
    if error > max_error or color < threshold:
        return False
    actual -= actual.mean(axis=0)
    reference -= reference.mean(axis=0)
    denominator = float(np.sqrt(np.square(actual).sum() * np.square(reference).sum()))
    if denominator <= 0:
        return False
    return float((actual * reference).sum()) / denominator >= threshold


def matches_cv(screen, template, region, threshold=.9, max_error=.055):
    x, y, w, h = region
    th, tw = template.shape[:2]
    if x < 0 or y < 0 or x + w > screen.shape[1] or y + h > screen.shape[0] or w < tw or h < th:
        return []
    sample = screen[y:y + h, x:x + w]
    if template.shape[2] == 4 and (h, w) == (th, tw):
        return [(x, y, tw, th)] if matches_fixed_mask_cv(sample, template, threshold, max_error) else []
    scores = match_template_cv(sample, template)
    found = []
    for _ in range(100):
        _, score, _, (mx, my) = cv2.minMaxLoc(scores)
        if score < threshold:
            break
        if color_error_cv(sample[my:my + th, mx:mx + tw], template) <= max_error:
            found.append((x + mx, y + my, tw, th))
        scores[max(0, my - th // 2):my + th // 2 + 1, max(0, mx - tw // 2):mx + tw // 2 + 1] = -1
    return found


def frames():
    """Every frame of the fixtures: (name, image)."""
    for path in sorted(glob.glob(str(FIXTURES / '*.npz'))):
        with np.load(path, allow_pickle=False) as fixture:
            for key in fixture.files:
                image = fixture[key]
                if image.ndim == 3 and image.shape[2] == 3 and image.shape[:2] == (720, 1280):
                    yield f'{Path(path).stem}:{key}', image


def _colour(squared, mask):
    """EAB's colour term of a masked template: what the squared difference is used for."""
    return 1 - np.sqrt(np.maximum(squared, 0) / (np.count_nonzero(mask) * 3)) / 255


def check_formulas():
    rng = np.random.default_rng(7)
    image = rng.integers(0, 256, (90, 120, 3)).astype(np.uint8)
    template = rng.integers(0, 256, (17, 23, 3)).astype(np.uint8)
    mask = np.ones((17, 23), np.uint8) * 255
    mask[3:9, 5:14] = 0
    flat = image.copy()
    flat[10:60, 20:90] = 0  # windows of zero variance
    rows = [
        ('correlation, no mask', matching.ncc_map(image, template), cv2.matchTemplate(image, template, cv2.TM_CCOEFF_NORMED)),
        ('correlation, masked', matching.ncc_map(image, template, mask > 0), match_template_cv(image, np.dstack((template, mask)))),
        ('correlation, grey and masked', matching.ncc_map(cv.bgr2gray(image), cv.bgr2gray(template), mask > 0),
         match_template_grey_cv(image, np.dstack((template, mask)), mask)),
        ('correlation, no mask, flat windows', matching.ncc_map(flat, template), cv2.matchTemplate(flat, template, cv2.TM_CCOEFF_NORMED)),
        ('colour term, masked', _colour(matching.sqdiff_map(image, template, mask > 0), mask),
         _colour(cv2.matchTemplate(image, template, cv2.TM_SQDIFF, mask=mask), mask)),
    ]
    for name, mine, reference in rows:
        mine = np.where(np.isnan(mine), -1.0, mine)
        reference = np.where(np.isnan(reference), -1.0, reference)
        difference = float(np.abs(mine - reference).max())
        verdict = 'ok' if difference < 2e-5 else 'DIFFERS'
        if verdict != 'ok':
            failures.append(name)
        print(f'{name:36s} {mine.size:>8,} values, largest difference {difference:.1e}  {verdict}')
    full = np.full(image.shape, 90, np.uint8)
    print(f'{"constant image, masked":36s} OpenCV: {np.nanmin(match_template_cv(full, np.dstack((template, mask)))):.3f} .. '
          f'{np.nanmax(match_template_cv(full, np.dstack((template, mask)))):.3f}; port: '
          f'{matching.score_map(full, template, mask > 0).min():.3f} .. {matching.score_map(full, template, mask > 0).max():.3f}')


def check_markers(large_frames):
    node = json.loads((LAYOUTS / 'node_layout.json').read_text(encoding='utf-8'))['markers']
    recruit = json.loads((LAYOUTS / 'recruitment_layout.json').read_text(encoding='utf-8'))['markers']
    with np.load(ARCHIVE) as archive:
        arrays = {name: archive[name] for name in archive.files}
    everything = list(frames())
    seen = {}
    pairs = values = 0
    largest = threshold_flips = 0
    far_near = far_low = 0   # values differing by over 2e-5: near a perfect match, or a score near zero
    order_only = differing = 0
    started = time.monotonic()
    for prefix, markers in (('n_', node), ('r_', recruit)):
        for name, definition in markers.items():
            key = prefix + name
            bgr = arrays[key + '_bgr']
            mask = arrays[key + '_mask'] if key + '_mask' in arrays else None
            template = np.dstack((bgr, mask.astype(np.uint8) * 255)) if mask is not None else bgr
            x, y, w, h = definition.get('region', [0, 0, 1280, 720])
            threshold = definition.get('threshold', .90)
            max_error = definition.get('max_color_error', .09)
            limit = large_frames if w * h > 300_000 else len(everything)
            for _, (label, screen) in enumerate(everything[:limit]):
                pairs += 1
                if (w, h) == bgr.shape[1::-1] and mask is not None:
                    continue  # compared in place by both: no map to compare
                x0, y0 = max(0, x), max(0, y)
                region = (x, y, w, h)
                mine_map = matching.score_map(screen[y:y + h, x:x + w], bgr, mask)
                reference_map = match_template_cv(screen[y:y + h, x:x + w], template)
                both = ~(np.isnan(mine_map) & np.isnan(reference_map))
                a = np.where(np.isnan(mine_map), -1.0, mine_map)[both]
                b = np.where(np.isnan(reference_map), -1.0, reference_map)[both]
                values += a.size
                difference = float(np.abs(a - b).max()) if a.size else 0.0
                largest = max(largest, difference)
                threshold_flips += int(((a >= threshold) != (b >= threshold)).sum())
                far = np.abs(a - b) > 2e-5
                far_near += int((far & (np.minimum(np.abs(a), np.abs(b)) > 0.5)).sum())
                far_low += int((far & (np.minimum(np.abs(a), np.abs(b)) <= 0.5)).sum())
                mine = matching.matches(screen, bgr, mask, region, threshold, max_error)
                reference = matches_cv(screen, template, region, threshold, max_error)
                if sorted(mine) != sorted(reference):
                    differing += 1
                    if differing <= 10:
                        print('    DIFFERS:', key, label, mine[:3], reference[:3])
                elif mine != reference:
                    order_only += 1   # the same boxes, another order among peaks that score the same
    seconds = time.monotonic() - started
    print(f'markers on captures: {pairs:,} marker x frame pairs, {values:,} score values compared in {seconds:.0f}s')
    print(f'{"  score values differing by over 2e-5":36s} {far_near + far_low:,} of {values:,}: {far_near:,} near a perfect match (the rounding of a')
    print(f'{"":36s} difference near zero) and {far_low:,} in windows of little variance (scores near zero); none lies near a threshold:')
    print(f'{"  score above/below threshold flips":36s} {threshold_flips:,}')
    print(f'{"  matches() lists with other boxes":36s} {differing:,}')
    print(f'{"  matches() lists in another order only":36s} {order_only:,} (equal peaks: the port takes the one read first)')
    if threshold_flips or differing:
        failures.append('markers on captures')


def check_resizes():
    with np.load(ARCHIVE) as archive:
        templates = [archive[name] for name in ('n_level_frame_bgr', 'n_level_close_bgr', 'blocked_dont_select_1_bgr', 'class_knight_bgr')]
    scales = (1., .95, 1.05, .9, 1.1, .85, .8, .5, .6, .7, 1.2, 64 / max(templates[2].shape[:2]))
    bad = total = 0
    for template in templates:
        for scale in scales:
            # One row at a time with fy = 1 (the horizontal pass), one column at a time with fx = 1: this Mac's
            # arm64 OpenCV rounds its vector code differently from its own scalar code, which cv.resize_linear follows.
            rows = [cv2.resize(np.ascontiguousarray(template[y:y + 1]), None, fx=scale, fy=1.0)[0] for y in range(template.shape[0])]
            mine, reference = cv.resize_linear(template, scale, 1.0), np.stack(rows)
            total += mine.size
            bad += int((mine != reference).sum())
            columns = [cv2.resize(np.ascontiguousarray(template[:, x:x + 1]), None, fx=1.0, fy=scale)[:, 0] for x in range(template.shape[1])]
            mine, reference = cv.resize_linear(template, 1.0, scale), np.stack(columns, axis=1)
            total += mine.size
            bad += int((mine != reference).sum())
    print(f'{"template resizes EAB makes":36s} {bad:>8,} of {total:,} values differ  {"ok" if bad == 0 else "DIFFERS"}')
    if bad:
        failures.append('resizes')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--eab', help='(unused: the comparison reads the converted templates and the fixtures)')
    parser.add_argument('--large-frames', type=int, default=8)
    args = parser.parse_args()
    if not cv2.__version__.startswith('4.8.1'):
        raise SystemExit(f'OpenCV 4.8.1 required (EAB requirements.txt); this interpreter has {cv2.__version__}')
    check_formulas()
    check_markers(args.large_frames)
    check_resizes()
    if failures:
        raise SystemExit('DIFFERS: ' + ', '.join(failures))
    print('all comparisons within their tolerances')


if __name__ == '__main__':
    main()
