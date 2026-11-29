"""Read the purchase button's quantity label (1/1 or 0/1) by glyph shape, as EAB does. NumPy only."""
import numpy as np

from . import cv

BUTTON_SIZE = (53, 183)          # rows, cols
COUNTER = (23, 10, 53, 30)       # x, y, w, h inside the button
GLYPH = (20, 28)                 # cols, rows
MIN_SCORE, MIN_MARGIN = 0.80, 0.12
X_RANGES = ((8, 24), (20, 33), (29, 45))


def to_gray(bgr):
    """cv2.cvtColor(bgr, COLOR_BGR2GRAY)."""
    return cv.bgr2gray(bgr)


def otsu(gray):
    """cv2.threshold(..., THRESH_BINARY + THRESH_OTSU)와 같은 이진 마스크."""
    hist = np.bincount(gray.ravel(), minlength=256).astype(np.float64)
    weight = np.cumsum(hist)
    background = gray.size - weight
    summed = np.cumsum(np.arange(256, dtype=np.float64) * hist)
    valid = (weight > 0) & (background > 0)
    with np.errstate(divide='ignore', invalid='ignore'):
        mean = np.where(valid, summed / weight, 0.0)
        mean_back = np.where(valid, (summed[-1] - summed) / background, 0.0)
        between = np.where(valid, weight * background * (mean - mean_back) ** 2, -1.0)
    return gray > int(np.argmax(between))


def components(mask):
    """8-연결 성분 (x, y, w, h, area). cv2.connectedComponentsWithStats가 주는 정보와 같다."""
    height, width = mask.shape
    seen = np.zeros_like(mask, dtype=bool)
    found = []
    for y in range(height):
        for x in range(width):
            if not mask[y, x] or seen[y, x]:
                continue
            stack = [(y, x)]
            seen[y, x] = True
            top = left = 10 ** 9
            bottom = right = -1
            area = 0
            while stack:
                cy, cx = stack.pop()
                area += 1
                top, bottom, left, right = min(top, cy), max(bottom, cy), min(left, cx), max(right, cx)
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        ny, nx = cy + dy, cx + dx
                        if 0 <= ny < height and 0 <= nx < width and mask[ny, nx] and not seen[ny, nx]:
                            seen[ny, nx] = True
                            stack.append((ny, nx))
            found.append((left, top, right - left + 1, bottom - top + 1, area))
    return found


def counter_crop(button):
    """버튼 잘라내기의 수량 표시 영역 (BGR). 버튼 크기가 다르면 None."""
    if button.shape[:2] != BUTTON_SIZE:
        return None
    x, y, w, h = COUNTER
    return button[y:y + h, x:x + w, :3]


def counter_mask(button):
    """수량 표시 영역의 Otsu 이진 마스크."""
    crop = counter_crop(button)
    return otsu(to_gray(crop)) if crop is not None else None


def _nearest(mask):
    """cv2.resize(..., GLYPH, interpolation=INTER_NEAREST)."""
    height, width = mask.shape
    rows = np.floor((np.arange(GLYPH[1]) + 0.5) * height / GLYPH[1]).astype(int)
    cols = np.floor((np.arange(GLYPH[0]) + 0.5) * width / GLYPH[0]).astype(int)
    return mask[rows[:, None], cols[None, :]]


def glyphs(button):
    """수량 표시의 글리프 세 개를 20x28 불리언 배열로. 형식이 다르면 None."""
    mask = counter_mask(button)
    if mask is None:
        return None
    found = sorted((part for part in components(mask) if part[4] >= 5), key=lambda part: part[0])
    if len(found) != 3:
        return None
    result = []
    for index, (x, y, w, h, _) in enumerate(found):
        if not (2 <= w <= 15 and 10 <= h <= 24 and 3 <= y <= 12):
            return None
        low, high = X_RANGES[index]
        if not low <= x <= high:
            return None
        result.append(_nearest(mask[y:y + h, x:x + w]))
    return result


def glyph_score(a, b):
    """Dice 계수."""
    return 2.0 * np.count_nonzero(a & b) / max(1, np.count_nonzero(a) + np.count_nonzero(b))


def references(active_button, sold_button):
    """활성(1/1)과 판매 완료(0/1) 구입 버튼 템플릿에서 기준 글리프를 만든다."""
    pair = (glyphs(active_button), glyphs(sold_button))
    if None in pair:
        raise ValueError('구입 버튼 수량 영역을 읽을 수 없습니다')
    return tuple(np.stack(parts) for parts in pair)


def counter_state(button, reference, reread=None):
    """'available', 'sold' 또는 None. reference는 references()의 결과.

    EAB counter_state: 글리프 규칙이 못 읽으면 None. `reread`가 있으면 버튼을 넘기고 그 결과를 돌려준다
    (EAB 는 allow_ocr=True 일 때 OCR 으로 다시 읽는다)."""
    current = glyphs(button)
    if current is not None:
        scores = [min(glyph_score(a, b) for a, b in zip(current, each)) for each in reference]
        winner = int(scores[1] > scores[0])
        if scores[winner] >= MIN_SCORE and scores[winner] - scores[1 - winner] >= MIN_MARGIN:
            return ('available', 'sold')[winner]
    return reread(button) if reread is not None else None
