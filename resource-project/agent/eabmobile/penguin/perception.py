"""What the penguin runner needs to see. Tests answer from scripts; MaaPenguinPerception answers from the screen."""
from dataclasses import dataclass
from typing import Optional, Protocol

from ..ports import Box, Frame


@dataclass(frozen=True)
class Hit:
    """A recognised anchor: its box in 1280x720 pixels, EAB's score, and the template that matched."""
    box: Box
    score: float
    template: str = ''

    @property
    def center(self):
        x, y, w, h = self.box
        return (x + w // 2, y + h // 2)


class PenguinPerception(Protocol):
    def find_egg(self, frame: Frame) -> Optional[Hit]: ...

    def find_buy_button(self, frame: Frame, egg: Hit) -> Optional[Hit]: ...

    def plus_one(self, frame: Frame) -> Optional[Hit]: ...

    def max_box(self, frame: Frame) -> Optional[Hit]: ...

    def at_maximum(self, frame: Frame) -> bool: ...

    def final_buy(self, frame: Frame) -> Optional[Hit]: ...

    def find_close(self, frame: Frame) -> Optional[Hit]: ...
