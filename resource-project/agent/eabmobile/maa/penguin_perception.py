"""Penguin perception on MaaFramework: native TemplateMatch for EAB's fixed-threshold penguin anchors.

EAB loads the egg and the Stigma icon at several scales and keeps the best match. MaaFramework has no scale
parameter, so every scale ships as its own template (tools/convert_templates.py) and one TemplateMatch runs per
scale. Only the quantity box next to +1 carries a mask, and EAB scores a masked template as min(shape, color), so
the color bound from maa.perception is applied to that one matched patch. The other anchors are scored by shape
alone, as in EAB.
"""
from pathlib import Path
from typing import Optional

import numpy as np
from maa.pipeline import JTemplateMatch

from ..errors import EabError, Reason
from ..penguin.perception import Hit
from ..penguin.settings import (BUY_BUTTON_BELOW, BUY_BUTTON_REACH, EGG_MAX_X, EGG_MIN_X, EGG_SCALES,
                                FIFTY_ROI, FINAL_BUY_ROI, MAX_BOX_AROUND, MAX_BOX_RIGHT, PLUS_ONE_ROI,
                                STIGMA_SCALES, THRESHOLD)
from ..ports import Box, Frame
from ..settings import HEIGHT, WIDTH
from .perception import color_bound, crop

DATA = Path(__file__).resolve().parent / 'data'


def _scaled(stem, scales):
    return tuple(f'penguin/{stem}_s{round(scale * 100):03d}.png' for scale in scales)


EGG_TEMPLATES = _scaled('egg', EGG_SCALES)
STIGMA_TEMPLATES = _scaled('stigma', STIGMA_SCALES)
PLUS_ONE_TEMPLATE = 'penguin/plus_one.png'
MAX_TEMPLATE = 'penguin/max_box.png'
FIFTY_TEMPLATE = 'penguin/fifty.png'
CLOSE_TEMPLATE = 'penguin/close.png'
EGG_AT_ONE = 'egg_s100'  # the largest egg template


class MaaPenguinPerception:
    """`recognize` runs one TemplateMatch. Bind a fresh one on every CustomAction call."""

    def __init__(self, recognize=None, data=DATA):
        with np.load(data / 'penguin_templates.npz') as arrays:
            self._arrays = {name: arrays[name] for name in arrays.files}
        # EAB searches the whole screen and keeps matches centred in EGG_MIN_X..EGG_MAX_X. Such a match starts at or
        # right of EGG_MIN_X - half an egg and ends before EGG_MAX_X + half an egg, so this strip finds all of them.
        self._egg_roi = (0, 0, EGG_MAX_X + self._arrays[f'{EGG_AT_ONE}_bgr'].shape[1], HEIGHT)
        self._recognize = recognize

    def bind(self, recognize, recognize_ocr=None) -> None:
        """Every CustomAction call gets a new context. The second argument is unused here: penguins need no OCR."""
        self._recognize = recognize

    def _match(self, image, template: str, roi: Optional[Box] = None):
        """(box, score) 목록. MaaFramework는 점수 0.5 이상 후보를 NMS로 묶어 돌려주고, 없으면 최고 점수 하나만 준다."""
        if self._recognize is None:
            raise EabError(Reason.ERR_AGENT, '인식기를 연결하지 않았습니다.')
        param = JTemplateMatch(template=[template], threshold=[float(THRESHOLD)], green_mask=True,
                               roi=tuple(int(v) for v in roi) if roi else (0, 0, 0, 0), order_by='Score')
        detail = self._recognize(param, image)
        return [(tuple(int(v) for v in result.box), float(result.score))
                for result in detail.all_results] if detail is not None else []

    def _found(self, image, template: str, roi: Optional[Box] = None) -> Optional[Hit]:
        """The best match at or above the threshold. A masked template is scored min(shape, color)."""
        results = [hit for hit in self._match(image, template, roi) if hit[1] >= THRESHOLD]
        if not results:
            return None
        box, score = results[0]
        stem = Path(template).stem
        mask = self._arrays[f'{stem}_mask']
        if not mask.all():
            score = min(score, color_bound(crop(image, box), self._arrays[f'{stem}_bgr'], mask))
        return Hit(box, score, template) if score >= THRESHOLD else None

    def _best_of(self, image, templates, roi=None) -> Optional[Hit]:
        best = None
        for template in templates:
            hit = self._found(image, template, roi)
            if hit is not None and (best is None or hit.score > best.score):
                best = hit
        return best

    def _shape_at(self, image, hit: Hit) -> float:
        """The shape score at exactly `hit`'s box, as EAB's _match_score_for_box."""
        results = self._match(image, hit.template, hit.box)
        return results[0][1] if results else 0.0

    def find_egg(self, frame: Frame) -> Optional[Hit]:
        candidates = []
        for template in EGG_TEMPLATES:
            for box, score in self._match(frame.image, template, self._egg_roi):
                if score >= THRESHOLD and EGG_MIN_X <= box[0] + box[2] // 2 <= EGG_MAX_X:
                    candidates.append(Hit(box, score, template))
        # EAB keeps the best-scoring in-range match across scales; its overlap filter only removes lesser ones.
        return max(candidates, key=lambda hit: hit.score) if candidates else None

    def find_buy_button(self, frame: Frame, egg: Hit) -> Optional[Hit]:
        image = frame.image
        # Recheck the anchor on this capture. A dimmed egg behind a popup must not send a stale list
        # coordinate to another product's button.
        if self._shape_at(image, egg) < THRESHOLD:
            return None
        x, y, w, h = egg.box
        centre_x, bottom = x + w // 2, y + h
        left, top = max(EGG_MIN_X, centre_x - BUY_BUTTON_REACH), bottom + BUY_BUTTON_BELOW[0]
        right = min(EGG_MAX_X, centre_x + BUY_BUTTON_REACH)
        bottom = min(HEIGHT, bottom + BUY_BUTTON_BELOW[1])
        if left >= right or top >= bottom:
            return None
        return self._best_of(image, STIGMA_TEMPLATES, (left, top, right - left, bottom - top))

    def plus_one(self, frame: Frame) -> Optional[Hit]:
        return self._found(frame.image, PLUS_ONE_TEMPLATE, PLUS_ONE_ROI)

    def max_box(self, frame: Frame) -> Optional[Hit]:
        """The dark quantity box right of +1, found by its border: its localized text is masked out.
        None when +1 is not on the frame: EAB anchors Max on +1, so an identical box elsewhere is never Max."""
        plus = self.plus_one(frame)
        if plus is None:
            return None
        x, y, w, h = plus.box
        left, right = x + w, min(WIDTH, x + w + MAX_BOX_RIGHT)
        top, bottom = max(0, y - MAX_BOX_AROUND[0]), min(HEIGHT, y + h + MAX_BOX_AROUND[1])
        if left >= right or top >= bottom:
            return None
        return self._found(frame.image, MAX_TEMPLATE, (left, top, right - left, bottom - top))

    def at_maximum(self, frame: Frame) -> bool:
        return self._found(frame.image, FIFTY_TEMPLATE, FIFTY_ROI) is not None

    def final_buy(self, frame: Frame) -> Optional[Hit]:
        if self.plus_one(frame) is None:
            return None
        return self._best_of(frame.image, STIGMA_TEMPLATES, FINAL_BUY_ROI)

    def find_close(self, frame: Frame) -> Optional[Hit]:
        return self._found(frame.image, CLOSE_TEMPLATE)
