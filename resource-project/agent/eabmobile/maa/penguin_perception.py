"""Penguin perception on MaaFramework: native TemplateMatch for EAB's fixed-threshold penguin anchors.

EAB loads the egg and the Stigma icon at several scales and keeps the best match. MaaFramework has no scale
parameter, so every scale ships as its own template (tools/convert_templates.py). Only the quantity box next to +1
carries a mask, and EAB scores a masked template as min(shape, color), so the color bound from maa.perception is
applied to that one matched patch. The other anchors are scored by shape alone, as in EAB.

How it is asked (v0.2.17), with EAB's answers unchanged:
- Only the region's pixels are sent (the whole frame would be 2.7 MB a question; the penguin asks about fifty
  questions a cycle).
- The scales of one anchor go in one question: the framework answers one list for several templates, the highest
  first. For the egg, EAB asks every scale and keeps the best match centred in the left column; the list's first
  result is that match when it is in range and alone at its score, and otherwise (a better match outside the column,
  a tie) every scale is asked on its own, as EAB does. The same for the Stigma icon's three scales. Nothing in the
  list at the threshold means nothing on the screen at the threshold (a suppressed result never scores above what
  suppressed it), so a screen still waiting for the list costs the one question.
- A scale whose template does not fit the region is not asked: EAB skips it.
- The same question about the same capture is asked once (the popup's +1 is looked for by every lookup on the popup).
- The regions are EAB's. Their constants are EAB's files', as (x1, y1, x2, y2); the framework takes (x, y, w, h).
  The first version handed the constants over as they were, and the framework, clipping what lay beyond the frame,
  searched a region reaching to the screen's edge (for +1: 500x290 where EAB searches 100x90).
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


def _region(bounds):
    """EAB's (x1, y1, x2, y2) as the region the framework takes: (x, y, w, h)."""
    x1, y1, x2, y2 = bounds
    return (x1, y1, x2 - x1, y2 - y1)


def _in_range(box):
    return EGG_MIN_X <= box[0] + box[2] // 2 <= EGG_MAX_X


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
        self._size = {f'penguin/{name[:-4]}.png': (self._arrays[name].shape[1], self._arrays[name].shape[0])
                      for name in self._arrays if name.endswith('_bgr')}   # (width, height) of every template
        self._plus_roi, self._fifty_roi, self._final_roi = _region(PLUS_ONE_ROI), _region(FIFTY_ROI), _region(FINAL_BUY_ROI)
        self._recognize = recognize
        self._frame, self._found = None, {}   # the image last read, and what each question about it answered

    def bind(self, recognize, recognize_ocr=None) -> None:
        """Every CustomAction call gets a new context. The second argument is unused here: penguins need no OCR."""
        self._recognize = recognize

    def _template_of(self, width, templates):
        """The template of `templates` that is `width` wide. A result tells its box, not its template, and every
        scale has a width of its own — an egg's may equal a Stigma's, so it is read among the templates asked."""
        return next((template for template in templates if self._size[template][0] == width), None)

    def _ask(self, image, templates: tuple, roi: Box):
        """(box, score) on the screen of every result the framework gives for `templates` over `roi` (x, y, w, h), the
        highest first. MaaFramework returns the candidates at 0.5 or more after its suppression, and the best one alone
        when there is none. Only the region's pixels are sent, and the region is the whole of the image sent; the same
        question about the same image is asked once. A template too large for the region is not asked (EAB skips it)."""
        if self._recognize is None:
            raise EabError(Reason.ERR_AGENT, '인식기를 연결하지 않았습니다.')
        key = (templates, tuple(int(value) for value in roi))
        if image is not self._frame:
            self._frame, self._found = image, {}
        found = self._found.get(key)
        if found is None:
            x, y, w, h = key[1]
            asking = tuple(template for template in templates if self._size[template][0] <= w and self._size[template][1] <= h)
            found = []
            if asking:
                region = np.ascontiguousarray(image[y:y + h, x:x + w, :3])
                param = JTemplateMatch(template=list(asking), threshold=[float(THRESHOLD)], green_mask=True,
                                       roi=(0, 0, region.shape[1], region.shape[0]), order_by='Score')
                detail = self._recognize(param, region)
                found = [] if detail is None else [((x + int(result.box[0]), y + int(result.box[1]),
                                                    int(result.box[2]), int(result.box[3])), float(result.score))
                                                  for result in detail.all_results]
            self._found[key] = found
        return list(found)

    def _match(self, image, template: str, roi: Optional[Box] = None):
        """(box, score) 목록. MaaFramework는 점수 0.5 이상 후보를 NMS로 묶어 돌려주고, 없으면 최고 점수 하나만 준다."""
        return self._ask(image, (template,), roi if roi is not None else (0, 0, WIDTH, HEIGHT))

    def _scored(self, image, box, score, template: str) -> Optional[Hit]:
        """A match at or above the threshold as EAB scores it: a masked template as min(shape, color)."""
        if score < THRESHOLD:
            return None
        mask = self._arrays[f'{Path(template).stem}_mask']
        if not mask.all():
            score = min(score, color_bound(crop(image, box), self._arrays[f'{Path(template).stem}_bgr'], mask))
        return Hit(box, score, template) if score >= THRESHOLD else None

    def _found_one(self, image, template: str, roi: Optional[Box] = None) -> Optional[Hit]:
        """The best match of one template. A masked template is scored min(shape, color)."""
        results = self._match(image, template, roi)
        return self._scored(image, results[0][0], results[0][1], template) if results else None

    def _best_of(self, image, templates, roi=None) -> Optional[Hit]:
        """EAB _find_in_roi with scales: the best match over the scales, the first scale at a tie. The scales go in one
        question when the list's first result is at the threshold and alone at its score (it is the best of all the
        scales then); a tie, and every scale is asked on its own, as EAB does."""
        results = self._ask(image, tuple(templates), roi if roi is not None else (0, 0, WIDTH, HEIGHT))
        if not results or results[0][1] < THRESHOLD:
            return None   # the list's first is the best of all the scales: under the threshold, so is every scale
        top = results[0]
        if sum(1 for result in results if result[1] == top[1]) == 1:
            template = self._template_of(top[0][2], templates)
            if template is not None and self._arrays[f'{Path(template).stem}_mask'].all():   # a masked one is scored scale by scale
                return Hit(top[0], top[1], template)
        best = None
        for template in templates:
            hit = self._found_one(image, template, roi)
            if hit is not None and (best is None or hit.score > best.score):
                best = hit
        return best

    def _shape_at(self, image, hit: Hit) -> float:
        """The shape score at exactly `hit`'s box, as EAB's _match_score_for_box."""
        results = self._match(image, hit.template, hit.box)
        return results[0][1] if results else 0.0

    def find_egg(self, frame: Frame) -> Optional[Hit]:
        """EAB _find_egg_match: the best match at or above the threshold centred in the left column, over the scales."""
        image = frame.image
        results = self._ask(image, EGG_TEMPLATES, self._egg_roi)
        if not results or results[0][1] < THRESHOLD:
            return None   # the list's first is the best of all the scales: under the threshold, so is every scale
        top = results[0]
        if _in_range(top[0]) and sum(1 for result in results if result[1] == top[1]) == 1:
            template = self._template_of(top[0][2], EGG_TEMPLATES)
            if template is not None and self._arrays[f'{Path(template).stem}_mask'].all():   # a masked one is scored scale by scale
                return Hit(top[0], top[1], template)
        candidates = []
        for template in EGG_TEMPLATES:
            for box, score in self._ask(image, (template,), self._egg_roi):
                if score >= THRESHOLD and _in_range(box):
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
        return self._found_one(frame.image, PLUS_ONE_TEMPLATE, self._plus_roi)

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
        return self._found_one(frame.image, MAX_TEMPLATE, (left, top, right - left, bottom - top))

    def at_maximum(self, frame: Frame) -> bool:
        return self._found_one(frame.image, FIFTY_TEMPLATE, self._fifty_roi) is not None

    def final_buy(self, frame: Frame) -> Optional[Hit]:
        if self.plus_one(frame) is None:
            return None
        return self._best_of(frame.image, STIGMA_TEMPLATES, self._final_roi)

    def find_close(self, frame: Frame) -> Optional[Hit]:
        return self._found_one(frame.image, CLOSE_TEMPLATE)
