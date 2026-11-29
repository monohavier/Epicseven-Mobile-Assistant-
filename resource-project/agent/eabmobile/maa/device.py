"""Device over a MaaFramework controller reached through the running task's context."""
import time

from ..errors import EabError, Reason, StopRequested
from ..ports import Frame


class MaaDevice:
    """Inputs are refused after a stop and on any frame other than the latest capture."""

    def __init__(self, controller, stopping):
        self._controller = controller
        self._stopping = stopping
        self._seq = 0
        self._latest = None

    def bind(self, controller, stopping) -> None:
        """Each CustomAction call gets a new context; point the device at it."""
        self._controller = controller
        self._stopping = stopping

    def capture(self) -> Frame:
        job = self._controller.post_screencap()
        job.wait()
        if not job.succeeded:
            raise RuntimeError('캡처 실패')
        image = job.get()
        if image is None or image.ndim != 3:
            raise RuntimeError('캡처 결과가 없거나 형식이 다릅니다')
        self._seq += 1
        self._latest = Frame(self._seq, time.monotonic(), int(image.shape[1]), int(image.shape[0]), image)
        return self._latest

    def _admit(self, frame: Frame) -> None:
        if self._stopping():
            raise StopRequested()
        if self._latest is None or frame.seq != self._latest.seq:
            raise EabError(Reason.ERR_AGENT, '오래된 프레임에 대한 입력을 거부했습니다.')

    def tap(self, x: int, y: int, frame: Frame) -> None:
        self._admit(frame)
        job = self._controller.post_click(int(x), int(y))
        job.wait()
        self._require(job, f'클릭 실패 ({x}, {y})')

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int, frame: Frame) -> None:
        self._admit(frame)
        job = self._controller.post_swipe(int(x1), int(y1), int(x2), int(y2), int(duration_ms))
        job.wait()
        self._require(job, f'스와이프 실패 ({x1}, {y1}) → ({x2}, {y2})')

    def _require(self, job, message: str) -> None:
        """프레임워크는 중지가 요청된 뒤의 입력을 버린다. 그 경우는 컨트롤러 오류가 아니라 중지다."""
        if job.succeeded:
            return
        if self._stopping():
            raise StopRequested()
        raise EabError(Reason.ERR_CONTROLLER, message)

    def stop_requested(self) -> bool:
        return bool(self._stopping())


class RealClock:
    now = staticmethod(time.monotonic)
    sleep = staticmethod(time.sleep)
