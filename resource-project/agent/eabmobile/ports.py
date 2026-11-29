"""Ports the shop runner depends on. The core never imports numpy or maa."""
from dataclasses import dataclass
from typing import Any, Protocol, Tuple

EXPECTED_SIZE = (1280, 720)
Box = Tuple[int, int, int, int]


@dataclass(frozen=True)
class Frame:
    seq: int
    captured_at: float
    width: int
    height: int
    image: Any


class Device(Protocol):
    def capture(self) -> Frame: ...

    def tap(self, x: int, y: int, frame: Frame) -> None: ...

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int, frame: Frame) -> None: ...

    def stop_requested(self) -> bool: ...


class Clock(Protocol):
    def now(self) -> float: ...

    def sleep(self, seconds: float) -> None: ...
