"""What the shop runner needs to see. Tests answer from scripts; MaaShopPerception answers from the screen."""
from dataclasses import dataclass
from typing import Any, Optional, Protocol

from ..ports import Box, Frame

BUTTONS = ('buy', 'confirm', 'refresh')


@dataclass(frozen=True)
class Match:
    box: Box
    score: float

    @property
    def center(self):
        x, y, w, h = self.box
        return (x + w // 2, y + h // 2)


@dataclass(frozen=True)
class Baseline:
    """구매 직전의 상품 행. 완료 확인은 이 기준과 현재 화면을 비교한다."""
    item: str
    item_box: Box
    button_box: Box
    counter_mask: Any


@dataclass(frozen=True)
class Listing:
    item: str
    item_box: Box
    button_box: Box
    state: str  # 'available' 또는 'sold'
    baseline: Optional[Baseline] = None

    @property
    def button_center(self):
        x, y, w, h = self.button_box
        return (x + w // 2, y + h // 2)


class ShopPerception(Protocol):
    def find_item(self, frame: Frame, item: str, around: Optional[Box] = None) -> Optional[Match]: ...

    def find_button(self, frame: Frame, name: str, roi: Optional[Box] = None) -> Optional[Match]: ...

    def find_listing(self, frame: Frame, item: str, around: Box) -> Optional[Listing]: ...

    def purchase_outcome(self, frame: Frame, baseline: Baseline) -> str: ...

    def balances(self, frame: Frame) -> Optional[tuple]: ...

    def buttons_shown(self, frame: Frame) -> int: ...

    def refresh_confirmation_shown(self, frame: Frame) -> bool: ...

    def region_changed(self, before: Frame, after: Frame) -> bool: ...

    def settled(self, before: Frame, after: Frame) -> bool: ...

    def dimmed(self, frame: Frame) -> bool: ...
