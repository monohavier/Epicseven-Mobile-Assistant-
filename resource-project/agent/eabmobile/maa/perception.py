"""Shop perception on MaaFramework: native TemplateMatch for shape, NumPy for the color bound and glyphs.

EAB scores a match as min(shape, color): shape is masked TM_CCOEFF_NORMED, color bounds the absolute
color error. MaaFramework's TemplateMatch with green_mask is the same OpenCV call, so the shape score is
taken from it and only the color bound is recomputed here on the small matched patch.
"""
import logging
from pathlib import Path
from typing import Optional

import numpy as np
from maa.pipeline import JRecognitionType, JTemplateMatch

from ..errors import EabError, Reason
from ..ports import Box, Frame
from ..settings import (BALANCE_ROI, BUTTON_MARGIN, BUTTON_STRIP, DIMMED_MEAN, HALF_SHIFTS, HEIGHT, ITEMS, NEAR_MISS,
                        RELOCATE_RADIUS, ROW_Y_TOLERANCE, SCROLL_CHANGED_MEAN, SCROLL_CHECK_ROI, SETTLED_MEAN,
                        THRESHOLDS, WIDTH)
from ..shop.perception import Baseline, Listing, Match
from . import cv, glyph
from .ocr import KOREAN, MaaOcr

logger = logging.getLogger('eabmobile.maa')

DATA = Path(__file__).resolve().parent / 'data'
ITEM_TEMPLATES = {key: f'shop/item_{key}.png' for key in ITEMS}
# The same icons at half resolution: a resized capture blurs the fine detail of an icon and takes its full-size
# score to about the 0.95 threshold, while the half-size score stays above it (docs/TEST_REPORT.md).
ITEM_HALF_TEMPLATES = {key: f'shop/itemhalf_{key}.png' for key in ITEMS}
BUTTON_TEMPLATES = {'buy': 'shop/btn_buy.png', 'confirm': 'shop/btn_confirm.png',
                    'refresh': 'shop/btn_refresh.png'}
PURCHASE_TEMPLATES = ('shop/btn_purchase.png', 'shop/btn_purchase_disabled.png')
COUNTER_TEXT = {'1/1': 'available', '0/1': 'sold'}  # EAB counter_state(allow_ocr=True)


def crop(image, box):
    """BGR patch at `box`, or None outside the frame. Always three channels: a device capture may carry alpha."""
    x, y, w, h = box
    if min(x, y) < 0 or x + w > image.shape[1] or y + h > image.shape[0]:
        return None
    return image[y:y + h, x:x + w, :3]


def _counter(text: str):
    """A counter as the screen shows it (2,985,147), as an int; None for anything that is not digits and commas."""
    digits = ''.join(text.replace(',', '').split())
    return int(digits) if digits.isdigit() else None


def _same_button(one, other) -> bool:
    """Whether two boxes name one button: the for-sale and the sold template can both take a button for theirs."""
    x, y, w, h = one
    overlap = max(0, min(x + w, other[0] + other[2]) - max(x, other[0])) * max(0, min(y + h, other[1] + other[3]) - max(y, other[1]))
    return overlap > 0.5 * w * h


def dilated(box, radius):
    x, y, w, h = box
    left, top = max(0, x - radius), max(0, y - radius)
    return (left, top, min(WIDTH, x + w + radius) - left, min(HEIGHT, y + h + radius) - top)


def color_bound(patch, template, mask):
    """EAB: color = 1 - sqrt(SQDIFF / (mask pixel count x 3)) / 255. Identical pixels score 1."""
    if patch is None or patch.shape != template.shape:
        return 0.0
    difference = patch.astype(np.int64) - template.astype(np.int64)
    squared = int(np.sum(difference ** 2 * mask[..., None]))
    return 1.0 - (squared / (int(np.count_nonzero(mask)) * 3)) ** 0.5 / 255.0


class MaaShopPerception:
    """`recognize` runs one TemplateMatch. Bind a fresh one on every CustomAction call."""

    def __init__(self, recognize=None, data=DATA, recognize_ocr=None):
        with np.load(data / 'shop_templates.npz') as arrays:
            self._arrays = {name: arrays[name] for name in arrays.files}
        self._references = (self._arrays['glyph_active'], self._arrays['glyph_sold'])
        self._seen = {}   # button name -> where it was last found on this screen
        self._column = None   # (x, width) of the column the purchase buttons sit in, once one has been seen
        self._recognize = recognize
        self._ocr = MaaOcr(recognize_ocr)

    def bind(self, recognize, recognize_ocr=None) -> None:
        """`recognize(param, image)` runs a TemplateMatch; `recognize_ocr(param, image)` an OCR (EAB's allow_ocr path)."""
        self._recognize = recognize
        self._ocr.bind(recognize_ocr)

    def _counter_state(self, patch):
        """EAB reads the quantity label (1/1 or 0/1) by glyph shape and, where it allows OCR, reads it again with
        OCR when the glyph rule cannot: a resized capture blurs the label until the glyph score falls below 0.80.
        The OCR counts only when it reads exactly 1/1 or 0/1 with a score of at least 0.90."""
        if patch is None:
            return None
        return glyph.counter_state(patch, self._references, reread=self._reread_counter)

    def _reread_counter(self, button):
        text = self._ocr.text_line(glyph.counter_crop(button), COUNTER_TEXT, 0.90)
        if text is not None:
            logger.info('구입 버튼 수량을 OCR 로 읽음: %s', text)
        return None if text is None else COUNTER_TEXT[text]

    def _match(self, image, template, threshold, roi=None):
        """(box, score) 목록. MaaFramework는 점수 0.5 이상 후보를 NMS로 묶어 돌려주고, 없으면 최고 점수 하나만 준다."""
        if self._recognize is None:
            raise EabError(Reason.ERR_AGENT, '인식기를 연결하지 않았습니다.')
        param = JTemplateMatch(template=[template], threshold=[float(threshold)], green_mask=True,
                               roi=tuple(int(v) for v in roi) if roi else (0, 0, 0, 0), order_by='Score')
        detail = self._recognize(param, image)
        return [(tuple(int(v) for v in result.box), float(result.score))
                for result in detail.all_results] if detail is not None else []

    def _best(self, image, template, threshold, roi=None):
        """(Match or None, the best score). The score is reported even below the threshold, for the log."""
        results = self._match(image, template, threshold, roi)
        if not results:
            return None, 0.0
        box, shape = results[0]
        stem = Path(template).stem
        score = min(shape, color_bound(crop(image, box), self._arrays[f'{stem}_bgr'], self._arrays[f'{stem}_mask']))
        return (Match(box, score) if score >= threshold else None), score

    def _half(self, image, item, roi=None):
        """The item at half resolution, its box mapped back to the full frame.

        Averaging 2x2 blocks pairs an icon's pixels correctly only when its left and top edges are even; on an
        odd edge the icon comes out shifted by half a (half-size) pixel and falls below the threshold. The four
        possible pairings are tried and the best score wins.
        """
        best = None
        height, width = self._arrays[f'item_{item}_bgr'].shape[:2]
        for shift_x, shift_y in HALF_SHIFTS:
            small = cv.resize_area_half(image[shift_y:, shift_x:])
            half_roi = None
            if roi is not None:
                half_roi = (max(0, roi[0] - shift_x) // 2, max(0, roi[1] - shift_y) // 2,
                            -(-roi[2] // 2) + 1, -(-roi[3] // 2) + 1)
            hit, _ = self._best(small, ITEM_HALF_TEMPLATES[item], THRESHOLDS['item'], half_roi)
            if hit is not None and (best is None or hit.score > best.score):
                left, top = 2 * hit.box[0] + shift_x, 2 * hit.box[1] + shift_y
                best = Match((left, top, width, height), hit.score)
        return best

    def find_item(self, frame: Frame, item: str, around: Optional[Box] = None) -> Optional[Match]:
        roi = dilated(around, RELOCATE_RADIUS) if around else None
        hit, shape = self._best(frame.image, ITEM_TEMPLATES[item], THRESHOLDS['item'], roi)
        if hit is not None or around is not None:
            return hit
        # Not found at full size. A capture that MaaFramework resized to 720P blurs an icon's fine detail, and
        # the score lands on both sides of the threshold from one frame to the next; half size is steadier. Only a
        # near miss is worth that search: far below NEAR_MISS nothing like the item is on the screen.
        if shape < NEAR_MISS:
            return None
        hit = self._half(frame.image, item)
        if hit is not None:
            logger.info('%s 을(를) 반 해상도 비교로 찾음 (전체 크기 유사도 %.1f%%, 반 해상도 %.1f%%)',
                        ITEMS[item].label, shape * 100, hit.score * 100)
        elif shape >= NEAR_MISS:
            logger.info('%s 후보 유사도 %.1f%% (임계값 %.0f%% 미달, 반 해상도 %.0f%% 미달)', ITEMS[item].label,
                        shape * 100, THRESHOLDS['item'] * 100, THRESHOLDS['item'] * 100)
        return hit

    def find_button(self, frame: Frame, name: str, roi: Optional[Box] = None) -> Optional[Match]:
        """Where EAB looks for a button, over the whole frame, with one shortcut: a button of this screen does not
        move, so once it has been seen it is looked for in a window around that place first (a masked match costs
        what its search area costs, and a dialog's button is a large template). Not there, and the whole frame is
        searched as before, so what is found is what EAB finds."""
        template, threshold = BUTTON_TEMPLATES[name], THRESHOLDS['button']
        if roi is None:
            seen = self._seen.get(name)
            if seen is not None:
                hit = self._best(frame.image, template, threshold, dilated(seen, BUTTON_MARGIN))[0]
                if hit is not None:
                    self._seen[name] = hit.box
                    return hit
        hit = self._best(frame.image, template, threshold, roi)[0]
        if hit is not None and roi is None:
            self._seen[name] = hit.box
        return hit

    def find_listing(self, frame: Frame, item: str, around: Box) -> Optional[Listing]:
        image = frame.image
        current = self._locate_item(image, item, around)
        if current is None:
            return None
        x, y, w, h = current
        center_y = y + h / 2
        left, top = x + w, max(0, int(center_y - ROW_Y_TOLERANCE - 27))
        row = (left, top, WIDTH - left, min(HEIGHT, int(center_y + ROW_Y_TOLERANCE + 27)) - top)
        candidates = self._purchase_buttons(image, row)
        # Nearest to the row center first, then the better score: the order EAB tries candidates in.
        ranked = sorted((abs(box[1] + box[3] / 2 - center_y), -score, box) for box, score in candidates)
        for _, _, box in ranked:
            patch = crop(image, box)
            state = self._counter_state(patch)
            if state is None:
                continue
            self._column = (box[0], box[2])
            baseline = Baseline(item, current, box, glyph.counter_mask(patch)) if state == 'available' else None
            return Listing(item, current, box, state, baseline)
        return None

    def _purchase_buttons(self, image, row):
        """Candidate purchase buttons in the row (from the item's right edge to the screen's), as EAB collects them,
        with one shortcut: every purchase button sits in one column, so once one has been seen the row is searched
        in a window around that column first, and whole when nothing is there. The templates are large and a masked
        match costs what its area costs."""
        seen = self._column
        if seen is not None:
            left = max(row[0], seen[0] - BUTTON_MARGIN)
            right = min(row[0] + row[2], seen[0] + seen[1] + BUTTON_MARGIN)
            if right > left:
                candidates = self._purchase_templates(image, (left, row[1], right - left, row[3]))
                if candidates:
                    return candidates
        return self._purchase_templates(image, row)

    def _purchase_templates(self, image, roi):
        candidates = []
        for template in PURCHASE_TEMPLATES:
            candidates += self._match(image, template, THRESHOLDS['purchase_candidate'], roi)
        return candidates

    def _locate_item(self, image, item, around, threshold=None):
        """EAB locate_item: the whole icon first, then its inner crop. Slot origins stay within +-24 px."""
        threshold = THRESHOLDS['item'] if threshold is None else threshold
        roi = dilated(around, RELOCATE_RADIUS)
        results = [hit for hit in self._match(image, ITEM_TEMPLATES[item], threshold, roi) if hit[1] >= threshold]
        if results:
            return results[0][0]
        inner = f'iteminner_{item}'
        origin = self._arrays[f'{inner}_origin']
        height, width = self._arrays[f'{inner}_bgr'].shape[:2]
        left = max(0, around[0] - RELOCATE_RADIUS + int(origin[0]))
        top = max(0, around[1] - RELOCATE_RADIUS + int(origin[1]))
        roi = (left, top,
               min(WIDTH, around[0] + RELOCATE_RADIUS + int(origin[0]) + width) - left,
               min(HEIGHT, around[1] + RELOCATE_RADIUS + int(origin[1]) + height) - top)
        for box, score in self._match(image, f'shop/{inner}.png', threshold, roi):
            if score < threshold:
                continue
            x, y = box[0] - int(origin[0]), box[1] - int(origin[1])
            if abs(x - around[0]) <= RELOCATE_RADIUS and abs(y - around[1]) <= RELOCATE_RADIUS:
                return (x, y, around[2], around[3])
        if threshold == THRESHOLDS['item']:
            # The same fallback as find_item, so that an item found at half size can be found again after a
            # fresh capture.
            hit = self._half(image, item, roi)
            if hit is not None and abs(hit.box[0] - around[0]) <= RELOCATE_RADIUS \
                    and abs(hit.box[1] - around[1]) <= RELOCATE_RADIUS:
                return (hit.box[0], hit.box[1], around[2], around[3])
        return None

    def balances(self, frame: Frame):
        """The gold and the skystone counters at the top of the secret shop, as (gold, skystones), or None when
        they are not both read: exactly two numbers in that strip, the gold one on the left (BALANCE_ROI). Nothing
        is guessed: a number read without confidence, a third number, or one of the two missing gives None."""
        for model in (KOREAN, ''):
            # The Korean model first: every other number of the port is read with it, and it is the one seen
            # working on Android. The default (English) model is tried only when that reading is not two counters.
            numbers = sorted((line.box[0], value) for line in self._ocr.lines(frame.image, BALANCE_ROI, model=model)
                             if line.score >= 0.9 and (value := _counter(line.text)) is not None)
            if len(numbers) == 2:
                return numbers[0][1], numbers[1][1]
        return None

    def buttons_shown(self, frame: Frame) -> int:
        """How many purchase buttons (for sale or sold) are on show in the list's button column. They are looked for
        in BUTTON_STRIP until the column has been seen, then in a window around it. A list that is shown blank or
        covered while a refresh goes on shows none, which is what tells it from the list."""
        image = frame.image
        seen = self._column
        roi = BUTTON_STRIP
        if seen is not None:
            left = max(BUTTON_STRIP[0], seen[0] - BUTTON_MARGIN)
            right = min(BUTTON_STRIP[0] + BUTTON_STRIP[2], seen[0] + seen[1] + BUTTON_MARGIN)
            if right > left:
                roi = (left, BUTTON_STRIP[1], right - left, BUTTON_STRIP[3])
        found = []
        for template in PURCHASE_TEMPLATES:
            for box, score in self._match(image, template, THRESHOLDS['purchase_candidate'], roi):
                if score >= THRESHOLDS['purchase_candidate'] and not any(_same_button(box, other) for other in found):
                    found.append(box)
        if found and seen is None:
            left = min(box[0] for box in found)
            self._column = (left, max(box[0] + box[2] for box in found) - left)
        return len(found)

    def refresh_confirmation_shown(self, frame: Frame) -> bool:
        """Whether the refresh confirmation is on show. Looked for only once it has been seen (then in a window
        around where it was): before the first refresh of a run a whole-frame search would cost more than the wait
        it guards, and a run starts on a shop screen the walk has just seen the refresh button on."""
        seen = self._seen.get('confirm')
        if seen is None:
            return False
        return self._best(frame.image, BUTTON_TEMPLATES['confirm'], THRESHOLDS['button'], dilated(seen, BUTTON_MARGIN))[0] is not None

    def purchase_outcome(self, frame: Frame, baseline: Baseline) -> str:
        image = frame.image
        item = self._locate_item(image, baseline.item, baseline.item_box, THRESHOLDS['item_verify'])
        if item is None:
            return 'sold' if self._exact_transition(image, baseline) else 'unknown'
        button = (baseline.button_box[0] + item[0] - baseline.item_box[0],
                  baseline.button_box[1] + item[1] - baseline.item_box[1],
                  baseline.button_box[2], baseline.button_box[3])
        near = self._button_near(image, button)
        if near is None:
            return 'sold' if self._exact_transition(image, baseline) else 'unknown'
        patch = crop(image, near)
        state = self._counter_state(patch)
        if state != 'sold':
            if state is None and self._exact_transition(image, baseline):
                return 'sold'
            return 'available' if state == 'available' else 'unknown'
        return 'sold' if self._changed_enough(patch, baseline) else 'unknown'

    def _button_near(self, image, button, radius=3):
        """버튼 모양 점수가 가장 높은 위치를 기록된 위치 +-3px 에서 찾는다. 0.80 미만이면 None."""
        best = None
        roi = dilated(button, radius)
        for template in PURCHASE_TEMPLATES:
            for box, score in self._match(image, template, THRESHOLDS['verify_button'], roi):
                if best is None or score > best[1]:
                    best = (box, score)
        return best[0] if best else None

    def _changed_enough(self, patch, baseline) -> bool:
        """수량 표시 픽셀이 max(6, 1.5%) 이상 바뀌었는지."""
        mask = None if patch is None else glyph.counter_mask(patch)
        if mask is None or mask.shape != baseline.counter_mask.shape:
            return False
        changed = int(np.count_nonzero(mask != baseline.counter_mask))
        return changed >= max(6, baseline.counter_mask.size * 0.015)

    def _exact_transition(self, image, baseline) -> bool:
        """EAB fallback: 아이콘을 못 찾아도 기록된 버튼 위치의 수량이 sold 로 바뀌었으면 성공으로 본다."""
        # EAB's fallback reads the recorded row without OCR and never searches another row.
        patch = crop(image, baseline.button_box)
        if patch is None or glyph.counter_state(patch, self._references) != 'sold':
            return False
        return self._changed_enough(patch, baseline)

    @staticmethod
    def _difference(before: Frame, after: Frame) -> float:
        x, y, w, h = SCROLL_CHECK_ROI
        first = before.image[y:y + h, x:x + w, :3].astype(np.int16)
        second = after.image[y:y + h, x:x + w, :3].astype(np.int16)
        return float(np.abs(first - second).mean())

    def region_changed(self, before: Frame, after: Frame) -> bool:
        return self._difference(before, after) >= SCROLL_CHANGED_MEAN

    def settled(self, before: Frame, after: Frame) -> bool:
        """두 프레임의 상품 영역이 같은 화면인지 (아직 스크롤 중이 아닌지)."""
        return self._difference(before, after) < SETTLED_MEAN

    def dimmed(self, frame: Frame) -> bool:
        """EAB v1.8.11 _is_dimmed_or_loading_screen: 화면 전체의 평균 밝기 — 서버 로딩이 화면을 어둡게 덮으면 단추도
        함께 어두워져 보이지 않는다."""
        return float(frame.image.mean()) < DIMMED_MEAN
