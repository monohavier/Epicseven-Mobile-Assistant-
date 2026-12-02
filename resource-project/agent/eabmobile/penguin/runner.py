"""Penguin purchase cycles, ported from EAB v1.7.8 PenguinBot._run_single_cycle (src/penguin_bot.py).

Differences from upstream: no input after a stop; a journal record before the tap that spends Stigma; a purchase
whose result popup cannot be read is recorded as uncertain and ends the run instead of being retried (a retry
would tap the list again without knowing what the previous one bought); bounded slices because the host limits
one CustomAction call to ten minutes; and no fixed wait after a tap (v0.2.9): what the tap should bring is looked
for at once and tapped once it has stood still for two looks. A completion popup that outlives its close tap (the
game did not take the tap) is closed again, on the looks that wait for the list (v0.2.22): nothing else is waited for.
"""
import logging
import uuid
from typing import NoReturn

from ..errors import EabError, Reason
from ..journal import Journal, TxStatus
from ..machine import RunState, RunStatus
from ..ports import Clock, Device, Frame
from ..session import SessionRunner
from .perception import PenguinPerception
from .settings import EGG_MAX_X, EGG_MIN_X, PenguinSettings, PenguinTimings

logger = logging.getLogger('eabmobile.penguin')

SLICE_SECONDS = 240.0
ITEM = 'penguin_egg'  # EAB never reads the Stigma price, so a purchase record carries no amount


def _near(a, b, pixels: int) -> bool:
    """Two centres at the most `pixels` apart, either way: the same element on two looks in a row."""
    return abs(a[0] - b[0]) <= pixels and abs(a[1] - b[1]) <= pixels


class PenguinRunner(SessionRunner):
    """One session. advance() runs a bounded slice and returns True when another slice should follow."""

    def __init__(self, settings: PenguinSettings, device: Device, perception: PenguinPerception,
                 journal: Journal, clock: Clock, status: RunStatus = None, timings: PenguinTimings = None):
        self.settings = settings
        super().__init__(device, perception, journal, clock,
                         status or RunStatus(session=uuid.uuid4().hex[:12], kind='penguin'),
                         timings or PenguinTimings())
        self._tapped_at = None   # when the last tap went out: what it brings is waited for from there
        self._completion_open = False   # v0.2.22: a purchase's completion popup was closed a tap ago and the list is not back yet
        self._closes_made = 0   # v0.2.22: how many times that popup's close arrow has been tapped again

    def _slice(self) -> None:
        if self.status.state is RunState.IDLE:
            self._begin()
        self.status.state = RunState.RUNNING
        deadline = self.clock.now() + SLICE_SECONDS
        while not self.terminal:
            self._cycle()
            # Hand back only at a cycle boundary, after at least one cycle: a slice always makes progress.
            if self.clock.now() >= deadline:
                return

    def _begin(self) -> None:
        self.status.state = RunState.CHECKING
        frame = self._capture()
        if self.perception.find_egg(frame) is None:
            raise EabError(Reason.ERR_UNKNOWN_SCREEN,
                           '펭귄 알을 찾지 못했습니다. 상점의 펭귄 둥지 화면을 열어 두세요.')
        self.status.state = RunState.INITIALIZING
        stale = self.journal.start_session(self.status.session, self.settings.as_dict())
        if stale:
            logger.warning('이전 세션에서 끝내지 못한 거래 %d건을 uncertain로 기록했습니다.', stale)
        self.status.state = RunState.READY

    def _cycle(self) -> None:
        """EAB _run_single_cycle_with_retry. A cycle that spent nothing is retried; see _purchase for the rest."""
        timing, stats = self.timings, self.status.stats
        for attempt in range(1, timing.cycle_attempts + 1):
            self._guard()
            logger.info('펭귄런 %d/%d회차', stats.purchased + 1, self.settings.cycle_count)
            started = self.clock.now()
            failure = self._purchase()
            if failure is None:
                stats.purchased += 1
                logger.info('펭귄 구매 완료 (%d/%d, %.1f초)', stats.purchased, self.settings.cycle_count,
                            self.clock.now() - started)
                if stats.purchased >= self.settings.cycle_count:
                    self.status.finish(Reason.TARGET_REACHED)
                return
            if attempt < timing.cycle_attempts:
                logger.warning('펭귄런 진행에 실패해 %d/%d회 재시도합니다: %s', attempt, timing.cycle_attempts - 1,
                               failure)
                self._sleep(timing.cycle_retry_delay)
        raise EabError(Reason.ERR_RECOGNITION,
                       f'{failure} {timing.cycle_attempts}회 재시도 후에도 진행하지 못해 중지합니다.')

    def _purchase(self):
        """EAB _run_single_cycle. None when a penguin was bought, else why not. Raises once Stigma may be spent."""
        timing, stats, see = self.timings, self.status.stats, self.perception
        # Each look at a state that is settled sees the same thing twice: an element that is tapped is not tapped
        # where it was caught while still coming on. The list is looked at once more for the button under the egg,
        # on a frame after the egg had stood still.
        found = self._wait_for_list()
        if found is None:
            return f'지정한 X축 범위({EGG_MIN_X}~{EGG_MAX_X}) 안에서 펭귄 알을 찾지 못했습니다.'
        egg = found[1]
        logger.info('펭귄 알 발견 %s (유사도 %.1f%%)', egg.box, egg.score * 100)
        found = self._wait_for('펭귄 알 아래의 구매 버튼', lambda frame: see.find_buy_button(frame, egg), timing.list_wait,
                               timing.list_looks)
        if found is None:
            return '펭귄이 있는 칸 아래의 구매 버튼을 찾지 못했습니다.'
        logger.info('펭귄 칸의 구매 버튼 발견 %s (유사도 %.1f%%)', found[1].box, found[1].score * 100)
        self._guard()
        stats.attempts += 1
        self._tap_hit(found, 0.0)
        popup = self._wait_for('구매 팝업', see.final_buy, timing.popup_wait, timing.popup_looks, settled=True)
        if popup is None:
            return '구매 팝업을 확인하지 못했습니다.'
        if not see.at_maximum(popup[0]):
            logger.info('수량이 50/50이 아니라 최대 버튼을 누릅니다.')
            found = self._max_button(popup[0])
            if found is None:
                return '최대 버튼을 찾지 못했습니다.'
            self._tap_hit(found, 0.0)
            popup = self._wait_for('최대 수량의 구매 팝업', see.final_buy, timing.max_wait, timing.max_looks,
                                   ready=see.at_maximum, settled=True)
            if popup is None:
                return '최대 버튼을 누른 뒤 50/50 구매 팝업을 다시 확인하지 못했습니다.'
        final = see.final_buy(popup[0])
        if final is None:
            popup = self._wait_for('구매 팝업', see.final_buy, timing.popup_wait, timing.popup_looks, settled=True)
            if popup is None:
                return '팝업 안에서 최종 구매 버튼을 찾지 못했습니다.'
            final = popup[1]
        # The record is on disk before the tap that spends Stigma.
        frame = popup[0]
        self._pending = self.journal.open_transaction(self.status.session, 'purchase', ITEM, frame.seq, 0, 0)
        self._tap(frame, final.center, 0.0)
        result = self._wait_for('구매 완료 팝업', see.find_close, timing.result_wait, timing.result_looks, settled=True)
        if result is None:
            return self._unconfirmed('구매 완료 팝업의 아래 화살표를 찾지 못했습니다.')
        self.journal.close_transaction(self._pending, TxStatus.CONFIRMED)
        self._pending = None
        self._tap_hit(result, 0.0)
        self._completion_open, self._closes_made = True, 0
        return None

    def _wait_for_list(self):
        """The list with its egg. After a purchase it is what the close tap brings, and the looks that wait for it
        watch the completion popup too, on the same captures (v0.2.22; user: the run stopped at that touch when the
        game had not taken it, and the speed must not suffer for the fix). Only when the list's own wait has passed
        and the popup is still there, its arrow at its place on the last two looks, is the arrow tapped again — the
        time every tap is given, so a game that is merely slow is never tapped twice — at most `close_attempts` taps
        in all, as EAB retries a cycle three times; a popup that will not close ends the run with what was bought
        counted. Nothing is waited for beyond the list's own wait."""
        timing, see = self.timings, self.perception
        if not self._completion_open:
            return self._wait_for('펭귄 알', see.find_egg, timing.list_wait, timing.list_looks, settled=True)
        while True:
            last = {}   # the arrow as the last look showed it: its place, whether it stood where the look before had it, the capture
            def find(frame):
                egg = see.find_egg(frame)
                if egg is not None:
                    return egg
                arrow = see.find_close(frame)   # the same capture: is the completion popup still there?
                same = arrow is not None and bool(last) and _near(last['hit'].center, arrow.center, timing.settle_px)
                last.clear()
                if arrow is not None:
                    last.update(hit=arrow, frame=frame, same=same)
                return None
            found = self._wait_for('펭귄 알', find, timing.list_wait, timing.list_looks, settled=True)
            if found is not None:
                self._completion_open = False
                return found
            if not last.get('same'):
                # no popup there any more: the list is missing for a reason of its own — a cycle like any other, and
                # what it does is the cycle's own retry
                self._completion_open = False
                return None
            if self._closes_made >= timing.close_attempts - 1:
                raise EabError(Reason.ERR_RECOGNITION,
                               f'구매 완료 팝업이 닫히지 않아 중지합니다. 팝업을 직접 닫은 뒤 다시 실행하세요. (펭귄 구매 {self.status.stats.purchased}회)')
            self._closes_made += 1
            logger.warning('구매 완료 팝업이 닫히지 않아 닫기를 다시 누릅니다 (%d/%d).', self._closes_made, timing.close_attempts - 1)
            self._tap_hit((last['frame'], last['hit']), 0.0)

    def _unconfirmed(self, failure: str) -> NoReturn:
        """The tap that spent Stigma went out and its result could not be read. Never retry: stop with the record."""
        tx = self._pending
        self._pending = None
        self.journal.close_transaction(tx, TxStatus.UNCERTAIN)
        self.status.stats.uncertain += 1
        logger.warning('확인되지 못한 거래 %s를 uncertain로 기록했습니다.', tx)
        raise EabError(Reason.ERR_TRANSACTION_UNKNOWN, f'{failure} 구매 내역과 스티그마 잔액을 확인하세요.')

    def _max_button(self, frame: Frame):
        """EAB looks for Max on the popup it has, then once more on a freshly captured one."""
        see = self.perception
        found = see.max_box(frame)
        if found is not None:
            return frame, found
        popup = self._wait_for('구매 팝업', see.final_buy, self.timings.popup_wait, self.timings.popup_looks, settled=True)
        if popup is None:
            return None
        found = see.max_box(popup[0])
        return (popup[0], found) if found is not None else None

    def _wait_for(self, label: str, find, seconds: float, looks: int, ready=None, settled: bool = False):
        """What a tap should bring: looked for every `poll_interval`, for up to `seconds` and at least `looks` times,
        as long as EAB waited in all (a fixed sleep, then three to five looks 0.7 s apart), so that the time goes
        where the device needs it. Returns the frame and what was found on it, so that a tap rides on the frame it
        was found on. With `settled` only once it has been seen at the same place on two looks in a row: a look can
        catch a popup while it is still coming on, its buttons lower than they end. Nothing is written per look (the
        host hides an agent's output after 15 lines in 2 seconds); what showed itself later than `late_seconds`
        after the tap gets one line."""
        timing = self.timings
        since = self._tapped_at if self._tapped_at is not None else self.clock.now()
        deadline, previous, made = self.clock.now() + seconds, None, 0
        while True:
            self._guard()
            frame = self._capture()
            made += 1
            hit = find(frame)
            if hit is not None and (ready is None or ready(frame)):
                if not settled or (previous is not None and _near(previous.center, hit.center, timing.settle_px)):
                    break
                previous = hit
            else:
                previous = None
            if made >= looks and self.clock.now() >= deadline:
                return None
            self._sleep(timing.poll_interval)
        late = self.clock.now() - since
        if settled and late >= timing.late_seconds:   # what a tap brings; a lookup on the frame after it is not news
            logger.info('%s이(를) 누른 뒤 %.1f초 만에 확인했습니다.', label, late)
        return frame, hit

    def _tap(self, frame: Frame, point, delay: float) -> None:
        logger.info('클릭 (%d, %d)', *point)
        self._tapped_at = self.clock.now()
        # Every EAB tap waits tap_delay inside ADBController.tap before the cycle's own wait.
        super()._tap(frame, point, self.timings.tap_delay + delay)

    def _tap_hit(self, found, delay: float) -> None:
        frame, hit = found
        self._tap(frame, hit.center, delay)
