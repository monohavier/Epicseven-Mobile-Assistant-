"""Menu geometry once a node's scene symbols have been verified (EAB src/chaos/noncombat.py).

Only the perimeter of a menu row contributes: text, translucency and the central sparkle carry no weight. Every
corner, and the outline as a whole, are required, and the rows of a menu must form one stack. A menu's active
state is told by comparing its active and inactive references where the row was found.
"""
from pathlib import Path

import numpy as np

from . import cv

OUTLINE_SOURCE = Path(__file__).resolve().parent / 'data' / 'exploration_templates.npz'
ROW = (330, 94)  # every menu row EAB looks for


def menu_outline():
    """The model of a row's perimeter (EAB's MENU_OUTLINE, drawn by tools/convert_exploration.py)."""
    with np.load(OUTLINE_SOURCE) as archive:
        return archive['menu_outline']


def menu_bounds(screen, expected, outline):
    """The menu row near `expected` (x, y, 330, 94) on the screen, as (x, y, w, h); None when no complete outline
    is found there. The search covers a 16-pixel margin around the expected place; of the candidates that pass,
    the one closest to the expected place wins."""
    x, y, width, height = expected
    if (width, height) != ROW:
        return None
    pad = 16
    x0, y0 = max(0, x - pad), max(0, y - pad)
    sample = screen[y0:min(screen.shape[0], y + height + pad), x0:min(screen.shape[1], x + width + pad), :3]
    if sample.shape[0] < height or sample.shape[1] < width:
        return None
    nearby = (cv.dilate(cv.canny(cv.bgr2gray(sample), 20, 50), 5) > 0).astype(np.float32)
    scores = cv.correlate(nearby, outline) / outline.sum()
    candidates = sorted((np.argwhere(scores >= .93)).tolist(),
                        key=lambda p: (abs(x0 + int(p[1]) - x) + abs(y0 + int(p[0]) - y), -float(scores[p[0], p[1]])))
    corners = ((0, 0), (width - 18, 0), (0, height - 18), (width - 18, height - 18))
    for my, mx in candidates:
        area = nearby[my:my + height, mx:mx + width]
        if all(float((area[cy:cy + 18, cx:cx + 18] * outline[cy:cy + 18, cx:cx + 18]).sum())
               / float(outline[cy:cy + 18, cx:cx + 18].sum()) >= .8 for cx, cy in corners):
            return (x0 + int(mx), y0 + int(my), width, height)
    return None


def menu_stack(screen, expected_rows, outline):
    """The bounds of every row when they line up as one menu (within 4 pixels), else None."""
    bounds = [menu_bounds(screen, row, outline) for row in expected_rows]
    if not all(bounds):
        return None
    if max(b[0] for b in bounds) - min(b[0] for b in bounds) > 4:
        return None
    if any(abs((b[1] - a[1]) - (ey[1] - ex[1])) > 4
           for a, b, ex, ey in zip(bounds, bounds[1:], expected_rows, expected_rows[1:])):
        return None
    return bounds


def active_menu(screen, bounds, active, inactive):
    """Whether the row at `bounds` shows its active state: the active reference fits (mean error .08 at most) and
    fits better than the inactive one by .008, each compared under its mask, at the best offset within 2 pixels.
    `active` and `inactive` are (BGR, mask) pairs. An ambiguous state is not active."""
    x, y, w, h = bounds
    best = None
    for dy in range(-2, 3):
        for dx in range(-2, 3):
            sample = screen[y + dy:y + dy + h, x + dx:x + dx + w, :3].astype(np.float32)
            if sample.shape[:2] != (h, w):
                continue
            errors = [float(np.abs(sample - bgr)[mask].mean() / 255) for bgr, mask in (active, inactive)]
            if best is None or errors[0] < best[0]:
                best = errors
    return bool(best and best[0] <= .08 and best[1] - best[0] >= .008)
