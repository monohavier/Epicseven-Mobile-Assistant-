"""Compare eabmobile.maa.cv with OpenCV itself. Development only: needs an interpreter that has OpenCV.

Usage: python tools/check_cv_against_opencv.py [--eab /path/to/EAB]

OpenCV must be 4.8.1, the version EAB pins. Without --eab, random images are used; with it, EAB's real
exploration captures and blocked-item templates are added. Exit code 1 when a bit-exact function differs or
a function that is only required to agree on decisions differs on more than a stated share of pixels.

Two facts about the comparison (docs/TEST_REPORT.md, "영상 도구"):
- An arm64 OpenCV build uses vector code whose rounding differs from its own scalar code by one level now and
  then (resize, saturation). The scalar path is what cv.py follows; this script compares the resize with that
  path, one row or column at a time.
- cv.contour_boxes('external') returns every 8-connected component. OpenCV merges two parts that touch at a
  corner into one outer border and reports neither on their own.
"""
import argparse
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'resource-project' / 'agent'))
from eabmobile.maa import cv  # noqa: E402

failures = []


def check(name, bad, total, limit=0):
    share = bad / max(total, 1)
    verdict = 'ok' if bad <= limit else 'DIFFERS'
    if bad > limit:
        failures.append(name)
    print(f'{name:38s} {bad:>10,} of {total:>12,} differ ({share:.2e})  {verdict}')


def read(path):
    return cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR)


def random_image(rng):
    noise = rng.integers(0, 256, (720, 1280, 3), dtype=np.uint8)
    blocks = rng.integers(0, 256, (45, 80, 3), dtype=np.uint8)
    mix = rng.random((720, 1280, 1)) < 0.5
    return np.where(mix, noise, np.repeat(np.repeat(blocks, 16, 0), 16, 1)).astype(np.uint8)


def load_images(eab):
    rng = np.random.default_rng(7)
    images = [random_image(rng) for _ in range(3)]
    if eab:
        for path in sorted(eab.glob('images/chaos/node_progression/raw/*_live.png'))[:40]:
            images.append(read(path))
        for path in sorted(eab.glob('tests/fixtures/exploration/*.npz'))[:10]:
            with np.load(path, allow_pickle=False) as fixture:
                images.append(fixture[fixture.files[0]])
    return images


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--eab', help='path to a checkout of pelierze/EAB (adds real captures)')
    args = parser.parse_args()
    if not cv2.__version__.startswith('4.8.1'):
        raise SystemExit(f'OpenCV 4.8.1 required (EAB requirements.txt); this interpreter has {cv2.__version__}')
    images = load_images(Path(args.eab) if args.eab else None)

    bad = total = 0
    for image in images:
        mine, reference = cv.bgr2gray(image), cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        bad += int((mine != reference).sum())
        total += mine.size
    check('bgr2gray', bad, total)

    bad = total = 0
    for image in images:
        mine, reference = cv.bgr2hsv(image), cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
        bad += int((mine[..., 0] != reference[..., 0]).sum())
        total += mine.shape[0] * mine.shape[1]
    check('bgr2hsv hue', bad, total)

    bad = total = 0
    for image in images:
        mine, reference = cv.bgr2hsv(image), cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
        bad += int((mine[..., 1] != reference[..., 1]).sum())
        total += mine.shape[0] * mine.shape[1]
    check('bgr2hsv saturation (vector code)', bad, total, limit=total // 100)

    bad = total = 0
    for image in images:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        dx, dy = cv.sobel3(gray)
        bad += int((dx != cv2.Sobel(gray, cv2.CV_16S, 1, 0, ksize=3, borderType=cv2.BORDER_REPLICATE)).sum())
        bad += int((dy != cv2.Sobel(gray, cv2.CV_16S, 0, 1, ksize=3, borderType=cv2.BORDER_REPLICATE)).sum())
        total += 2 * dx.size
    check('sobel3', bad, total)

    for low, high in ((20, 50), (10, 30)):
        bad = total = 0
        for image in images:
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
            bad += int((cv.canny(gray, low, high) != cv2.Canny(gray, low, high)).sum())
            total += gray.size
        check(f'canny({low}, {high})', bad, total)

    bad = total = 0
    for image in images[:12]:
        edges = cv2.Canny(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), 20, 50)
        for size in (3, 5):
            bad += int((cv.dilate(edges, size) != cv2.dilate(edges, np.ones((size, size), np.uint8))).sum())
            total += edges.size
    check('dilate 3x3 and 5x5', bad, total)

    eab = Path(args.eab) if args.eab else None
    templates = [read(path) for path in sorted(eab.glob('images/chaos/node_progression/templates/blocked_choices/*.png'))] \
        if eab else [random_image(np.random.default_rng(3))[:80, :70]]
    bad = total = 0
    for template in templates:
        for grey in (template, cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)):
            for scale in (0.5, 0.6, 0.7, 0.8, 0.85, 0.9, 0.95, 1.05, 1.1, 1.2, 2.25, 2.625):
                # One row at a time with fy = 1 (only the horizontal pass), one column at a time with fx = 1.
                rows = [cv2.resize(np.ascontiguousarray(grey[y:y + 1]), None, fx=scale, fy=1.0)[0]
                        for y in range(grey.shape[0])]
                bad += int((cv.resize_linear(grey, scale, 1.0) != np.stack(rows)).sum())
                total += grey.shape[0] * len(rows[0])
                columns = [cv2.resize(np.ascontiguousarray(grey[:, x:x + 1]), None, fx=1.0, fy=scale)[:, 0]
                           for x in range(grey.shape[1])]
                bad += int((cv.resize_linear(grey, 1.0, scale) != np.stack(columns, axis=1)).sum())
                total += len(columns[0]) * grey.shape[1]
    check('resize_linear (scalar path)', bad, total)

    bad = total = 0
    for image in images[:12]:
        bad += int((cv.resize_area_half(image) != cv2.resize(image, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)).sum())
        total += (image.shape[0] // 2) * (image.shape[1] // 2) * 3
    check('resize_area_half', bad, total)

    boxes = differing = bad_ad = total_ad = 0
    for image in images:
        grey = cv2.cvtColor(image[145:470, 650:1140], cv2.COLOR_BGR2GRAY)
        bad_ad += int((cv.adaptive_threshold(grey) != cv2.adaptiveThreshold(
            grey, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 11, 2)).sum())
        total_ad += grey.size
        for mask in (cv2.adaptiveThreshold(grey, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 11, 2) > 0,
                     cv2.Canny(grey, 20, 50) > 0):
            _, _, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
            boxes += len(stats) - 1
            mine = sorted(box[:4] for box in cv.component_boxes(mask, 8))
            differing += mine != sorted(tuple(int(v) for v in stat[:4]) for stat in stats[1:])
            contours, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
            mine = sorted(cv.contour_boxes(mask, 'tree'))
            differing += mine != sorted(cv2.boundingRect(contour) for contour in contours)
    check('adaptive_threshold', bad_ad, total_ad)
    check('component and hole boxes (masks)', differing, boxes * 4)

    rng = np.random.default_rng(1)
    image, template = rng.random((126, 362)).astype(np.float32), rng.random((94, 330)).astype(np.float32)
    mine, reference = cv.correlate(image, template), cv2.matchTemplate(image, template, cv2.TM_CCORR)
    print(f'{"correlate (largest difference)":38s} {float(np.abs(mine - reference).max()):.2e} of values up to {reference.max():.0f}')

    if failures:
        raise SystemExit('DIFFERS: ' + ', '.join(failures))
    print('all comparisons within their limits')


if __name__ == '__main__':
    main()
