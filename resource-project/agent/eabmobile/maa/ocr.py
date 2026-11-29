"""Text recognition through MaaFramework's own recognizer (PPOCRv4 models under resource/model/ocr).

EAB reads three kinds of small text with RapidOCR: a shop price or balance, the boss count on an expedition
summary, and a hero's rank. It upscales the crop 3~4x and reads it without detection. MaaFramework instead
detects and recognizes lines inside an roi of the full frame, which is what these helpers take.

The models are read from resource/model/ocr. The default ones (an English recognition model) read prices and
counts; a recognition may name another folder of that directory as its `model`, which is how lines() reads Korean
with model/ocr/ko (the lobby's shop entries; maa/entry.py).
"""
import re
from dataclasses import dataclass
from typing import Optional, Tuple

from maa.pipeline import JOCR, JRecognitionType

from ..errors import EabError, Reason
from ..ports import Box


KOREAN = 'ko'  # resource/model/ocr/ko: the one model EAB reads with, and the one every number of the port is read with


@dataclass(frozen=True)
class TextLine:
    """One line of text as read: its text, its box in the frame, and the recognizer's score."""
    text: str
    box: Box
    score: float

    @property
    def center(self):
        x, y, w, h = self.box
        return (x + w // 2, y + h // 2)


class MaaOcr:
    """`recognize(kind, param, image)` runs one recognition of that kind. Bind a fresh one on every call."""

    def __init__(self, recognize=None):
        self._recognize = recognize

    def bind(self, recognize) -> None:
        self._recognize = recognize

    def read(self, image, roi: Optional[Box] = None) -> list:
        """(text, score) 목록. MaaFramework 줄 단위 점수다(RapidOCR 의 신뢰도와 값이 다르다)."""
        if self._recognize is None:
            raise EabError(Reason.ERR_AGENT, '인식기를 연결하지 않았습니다.')
        param = JOCR(expected=[], roi=tuple(int(v) for v in roi) if roi else (0, 0, 0, 0), threshold=0.3)
        detail = self._recognize(JRecognitionType.OCR, param, image)
        return [(result.text, float(result.score)) for result in detail.all_results] if detail is not None else []

    def lines(self, image, roi: Optional[Box] = None, model: str = '') -> list:
        """Every line of text in `roi` (the whole frame by default), each with its box, as the model named `model`
        reads it: '' is the default (English) model, 'ko' the one under model/ocr/ko, which reads Korean too."""
        if self._recognize is None:
            raise EabError(Reason.ERR_AGENT, '인식기를 연결하지 않았습니다.')
        param = JOCR(expected=[], roi=tuple(int(v) for v in roi) if roi else (0, 0, 0, 0), threshold=0.3, model=model)
        detail = self._recognize(JRecognitionType.OCR, param, image)
        if detail is None:
            return []
        return [TextLine(result.text, tuple(int(v) for v in result.box), float(result.score))
                for result in detail.all_results]

    def line(self, image, model: str = '') -> Optional[Tuple[str, float]]:
        """EAB's `ocr(crop, use_det=False, use_cls=False)`: the one line of text `image` holds, as (text, score), or
        None when nothing legible is read as exactly one line. Recognition only, no detection. `model` names the
        model folder as lines() does: '' reads Latin letters and digits, 'ko' Korean as well."""
        if self._recognize is None:
            raise EabError(Reason.ERR_AGENT, '인식기를 연결하지 않았습니다.')
        param = JOCR(expected=[], roi=(0, 0, 0, 0), threshold=0.3, only_rec=True, model=model)
        detail = self._recognize(JRecognitionType.OCR, param, image)
        lines = [(result.text, float(result.score)) for result in detail.all_results] if detail is not None else []
        return lines[0] if len(lines) == 1 and lines[0][0].strip() else None

    def text_line(self, image, allowed, min_score: float) -> Optional[str]:
        """EAB counter_state(allow_ocr=True): the image is one line of text; it counts only when it is exactly
        one of `allowed` (white space removed) with a score of at least `min_score`."""
        line = self.line(image)
        if line is None:
            return None
        text = ''.join(line[0].split())
        return text if line[1] >= min_score and text in allowed else None

    def number(self, image, roi: Box, max_digits: int = 5, min_score: float = 0.9) -> Optional[int]:
        """EAB shop_number: 한 줄에 숫자만 있어야 한다(쉼표는 무시). 아니면 None."""
        lines = [(text.strip().replace(',', ''), score) for text, score in self.read(image, roi)]
        if len(lines) != 1:
            return None
        text, score = lines[0]
        return int(text) if score >= min_score and re.fullmatch(rf'[0-9]{{1,{max_digits}}}', text) else None

    def one_of(self, image, roi: Box, allowed, min_score: float) -> Optional[str]:
        """EAB summary_boss_count: 한 줄이 allowed 가운데 하나여야 한다. 아니면 None."""
        lines = [(text.strip(), score) for text, score in self.read(image, roi)]
        if len(lines) != 1:
            return None
        text, score = lines[0]
        return text if score >= min_score and text in allowed else None
