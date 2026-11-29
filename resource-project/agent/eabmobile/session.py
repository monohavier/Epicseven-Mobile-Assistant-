"""What a script session shares: its state and journal, stop handling, capture retries and frame-safe input."""
import logging

from .errors import EabError, Reason, StopRequested
from .report import failure
from .journal import Journal, TxStatus
from .machine import RunState, RunStatus
from .ports import EXPECTED_SIZE, Clock, Device, Frame

logger = logging.getLogger('eabmobile')


class SessionRunner:
    """One session. advance() runs a bounded slice and returns True when another slice should follow.
    A script runner supplies _slice() and sets `timings` with capture_retries and capture_retry_interval."""

    def __init__(self, device: Device, perception, journal: Journal, clock: Clock, status: RunStatus, timings):
        self.device = device
        self.perception = perception
        self.journal = journal
        self.clock = clock
        self.status = status
        self.timings = timings
        self._pending = None
        self._last = None

    @property
    def terminal(self) -> bool:
        return self.status.terminal

    def advance(self) -> bool:
        """Run one slice. True when the host should call again."""
        if self.terminal:
            return False
        try:
            self._slice()
        except StopRequested:
            self._abandon_pending()
            self.status.state = RunState.STOPPING
            self.status.finish(Reason.USER_STOP)
            logger.info('사용자 중지')
        except EabError as exc:
            self._abandon_pending()
            self.status.detail = exc.detail
            self.status.finish(exc.reason)
            logger.error('%s', exc)
        except Exception as exc:  # noqa: BLE001 - anything unexpected must still end the run
            self._abandon_pending()
            self.status.detail = str(exc)
            self.status.finish(Reason.ERR_AGENT)
            failure('내부 오류', exc)   # one line: the host hides an agent's output after 15 lines in 2 seconds
        if self.terminal:
            self.journal.finish_session(self.status.session, self.status.as_dict())
            logger.info('종료: %s', self.status.summary())
        return not self.terminal

    def _slice(self) -> None:
        raise NotImplementedError

    def _abandon_pending(self) -> None:
        if self._pending is not None:
            self.journal.close_transaction(self._pending, TxStatus.UNCERTAIN)
            self.status.stats.uncertain += 1
            logger.warning('확인되지 못한 거래 %s를 uncertain로 기록했습니다.', self._pending)
            self._pending = None

    def _capture(self) -> Frame:
        failure = None
        for _ in range(self.timings.capture_retries):
            try:
                frame = self.device.capture()
            except Exception as exc:  # noqa: BLE001 - a capture changes nothing, so retrying it is safe
                failure = exc
                self._sleep(self.timings.capture_retry_interval)
                continue
            if (frame.width, frame.height) != EXPECTED_SIZE:
                raise EabError(Reason.ERR_DISPLAY, f'화면 크기가 {frame.width}x{frame.height}입니다. '
                                                  f'{EXPECTED_SIZE[0]}x{EXPECTED_SIZE[1]}이 필요합니다.')
            self._last = frame
            return frame
        raise EabError(Reason.ERR_CAPTURE, f'캡처 실패: {failure}')

    def _guard(self) -> None:
        if self.device.stop_requested():
            self.status.state = RunState.STOPPING
            raise StopRequested()

    def _sleep(self, seconds: float) -> None:
        """대기 중에도 0.1초마다 중지를 확인한다. 긴 대기가 중지 반응을 늦추지 않게 한다."""
        deadline = self.clock.now() + seconds
        while True:
            self._guard()
            left = deadline - self.clock.now()
            if left <= 0:
                return
            self.clock.sleep(min(0.1, left))

    def _tap(self, frame: Frame, point, delay: float) -> None:
        self._guard()
        self.device.tap(point[0], point[1], frame)
        self._sleep(delay)
