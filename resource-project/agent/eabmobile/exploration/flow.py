"""Running EAB's exploration bots as flows: what the recruitment and the node progression share.

EAB's bots are a call stack of blocking waits (`_wait` loops until a screen shows something twice, `_tap` sends an
input). The host limits one CustomAction call to ten minutes, and a stop must be seen at once, so here every wait
and every input is a generator that yields:

  POLL  an observation was made and nothing was done about it: any moment to hand control back;
  STEP  an input was sent and its wait is over: the boundary EAB's own loops hand back at, after one whole job.

A flow is written with `yield from` through the whole call stack, so it keeps its place when the runner hands
control back to the host and resumes with the next slice. StopRequested raised at a guard leaves the flow for good.
Nothing here reads the clock or the screen by itself: the runner's device and clock do.
"""
import logging
import re
from collections import deque

from ..errors import EabError, Reason, StopRequested
from ..journal import TxStatus
from ..machine import RunState
from ..ports import Clock, Device, Frame
from ..session import SessionRunner
from .errors import PartyCostExceededError, RecognitionPending, RecognitionTimeout

logger = logging.getLogger('eabmobile.exploration')

POLL = 'poll'
STEP = 'step'
SLICE_SECONDS = 240.0  # the host allows ten minutes a call; four leaves room for the job in hand


class ExplorationTimings:
    capture_retries: int = 3
    capture_retry_interval: float = 0.3
    # v0.2.9, the port's own: neither is a rule of recognition (those are the layout's: a value counts once it is
    # the same on two frames poll_seconds apart). The layouts are EAB's files and are not added to.
    after_tap_seconds: float = 0.3   # before the screen is looked at after an input (EAB: poll_seconds, 0.5 in the node stage)
    idle_seconds: float = 0.2        # between two looks at a screen that has not changed yet (EAB: poll_seconds)
    # v0.2.23: an opted-in tap whose screen stays unchanged for `retap_after` seconds (EAB's popup/recruit retry wait)
    # across two consecutive looks is sent again up to `retaps` extra times (3 taps in all). Nothing is checked earlier.
    retap_after: float = 3.0
    retaps: int = 2


class FlowRunner(SessionRunner):
    """One exploration session, on top of the session every script shares. A subclass supplies `_flow()`, the whole
    run as one flow (recruitment, then the nodes), and calls run_flow from its slices."""

    def __init__(self, device: Device, perception, journal, clock: Clock, status=None, timings=None, recruit_perception=None,
                 overlap=False):
        super().__init__(device, perception, journal, clock, status, timings or ExplorationTimings())
        self.recruit_perception = recruit_perception   # EAB keeps a recruitment observer and a node observer apart
        # v0.2.18 (tried as 차원탐사v2; 차원탐사's since v0.2.21, overlap): the time spent judging a look counts towards the wait that follows
        # it, so that two looks are a poll apart in time, not a poll and a judging. What counts as seen does not change.
        self.overlap = overlap
        self._judged = 0.0   # seconds spent judging looks since the session began (with overlap)
        self.reads = 0   # the frames the flows have read; a journal record names the one a spend was decided on
        self.wobbles = 0   # values seen once that changed or vanished before the look that would have confirmed them
        self.wobble_phases = {}   # which waits wobbled (the phase without its attempt counter), for the log
        self.reused = 0   # waits that began from two looks already made instead of two new ones
        # The last three looks at the screen, (seconds passed by then without an input, inputs made by then, what was
        # seen, seconds slept by then): a wait that begins right after another, with no input and no sleep in between,
        # judges two of them poll_seconds apart instead of looking twice more. Time is counted by sleeps only: a clock
        # is not read for this — unless the runner overlaps, when the judging of looks counts too (the first number).
        self._looks = deque(maxlen=3)
        self._slept = 0.0
        self._reuse_worth = True   # False once judging an old look cost as much as the poll a reuse would save
        self._untaken = None       # [bounds, tapped_at, made, again, seen, config] while watching an opted-in tap
        self._account()

    @property
    def untaken(self):
        return self._untaken

    def run_flow(self, flow, deadline: float) -> bool:
        """Run `flow` until it ends or a step boundary falls at or after `deadline`. True when the flow ended."""
        while True:
            try:
                marker = next(flow)
            except StopIteration:
                return True
            except (RecognitionTimeout, PartyCostExceededError) as exc:
                raise EabError(Reason.ERR_RECOGNITION, str(exc)) from exc
            if marker == STEP and self.clock.now() >= deadline:
                return False

    def open_purchase(self, item: str, cost_gold: int = 0, cost_skystones: int = 0, detail: str = '') -> str:
        """A spend is on disk (status pending) before the tap that makes it, on the frame last read."""
        frame = self.reads
        self._pending = self.journal.open_transaction(self.status.session, 'purchase', item, frame, cost_gold, cost_skystones, detail)
        return self._pending

    def confirm_purchase(self) -> None:
        if self._pending is None:
            raise EabError(Reason.ERR_AGENT, '확정할 거래 기록이 없습니다.')
        self.journal.close_transaction(self._pending, TxStatus.CONFIRMED)
        self._pending = None

    def abandon_purchase(self) -> None:
        """The spend's outcome could not be read: it stays in the journal as uncertain and is never repeated."""
        self._abandon_pending()

    def reject_purchase(self) -> None:
        """The game itself showed its "not enough" notice: nothing was spent. The record ends rejected."""
        if self._pending is not None:
            self.journal.close_transaction(self._pending, TxStatus.REJECTED)
            self._pending = None

    def _remembered(self) -> int:
        """The observer's count of lookups it answered from what the region showed before (v0.2.15); 0 without one."""
        count = getattr(self.perception, 'remembered', None)
        return count if isinstance(count, int) else 0

    def account(self, reset: bool = False) -> str:
        """Where the time since the last reset went, as the log says it: the readings (and what judging them took,
        which is all that was not waited), the waits, the inputs, the wobbles. `reset` starts a fresh account."""
        now = self.clock.now()
        total, waited = now - self._from, self._waited
        phases = ', '.join(f'{phase} {times}' for phase, times in self.wobble_phases.items())
        line = (f'{total:.1f}초 — 화면 읽기 {self._read}회(판단 {total - waited:.1f}초, 재사용 {self.reused}, '
                f'기억 {self._remembered() - self._remembered_from}회) · '
                f'대기 {waited:.1f}초 · 입력 {self.status.stats.clicks - self._clicks}회 · 흔들림 {self.wobbles}회'
                + (f'({phases})' if phases else ''))
        if reset:
            self._account()
        return line

    def _account(self):
        self._from, self._waited, self._read = self.clock.now(), 0.0, 0
        self._clicks = self.status.stats.clicks
        self.wobbles, self.wobble_phases, self.reused = 0, {}, 0
        self._remembered_from = self._remembered()
        self._reuse_worth = True

    def _capture_image(self):
        self.reads += 1
        self._read += 1
        image = self._capture().image
        self._shot(image)
        return image

    def _shot(self, image) -> None:
        """A look at what the screen shows now is remembered (the last three are kept)."""
        self._looks.append((self._slept + self._judged, self.status.stats.clicks, image, self._slept))

    def _wobble(self, phase: str) -> None:
        self.wobbles += 1
        phase = re.sub(r' \(\d+/\d+\)$', '', phase)   # the attempt counter is not part of a phase's name
        self.wobble_phases[phase] = self.wobble_phases.get(phase, 0) + 1

    def _reused_looks(self, phase, predicate, config):
        """What a wait may start from (v0.2.12). When the wait before it ended, the screen had just been seen the
        same on two frames `poll_seconds` apart; with no input and no sleep since, it is still that screen. This
        wait's own predicate is run on those two looks; if both give the same value, one fresh look that gives it
        too is all the wait needs (three looks where EAB's rule asks for two, half a second less). Not used: after
        an input or a sleep, when no two kept looks are a poll apart, when a look cannot be judged yet, when the
        two disagree under this predicate (a wobble, and the wait looks for itself), or when judging one look takes
        as long as the poll a reuse would save (then not again until the next node is accounted). Time is counted
        by sleeps only, and no clock is read on a wait that cannot reuse. Returns (the value counted so far, or None)."""
        poll = config['poll_seconds']
        looks = [look for look in self._looks if look[1] == self.status.stats.clicks]
        if not self._reuse_worth or not looks or looks[-1][3] != self._slept:
            return None, 0
        # the latest look a poll or more before the newest one (slept seconds are sums of floats: a hair of slack)
        pair = next(((older[2], looks[-1][2]) for older in reversed(looks[:-1]) if looks[-1][0] - older[0] >= poll - 1e-9), None)
        if pair is None or poll <= 0:
            return None, 0
        try:
            started = self.clock.now()
            first = predicate(pair[0])
            if self.clock.now() - started >= poll:
                self._reuse_worth = False
                return None, 0
            second = predicate(pair[1])
        except RecognitionPending:
            return None, 0
        if first is None or first != second:
            if first is not None:
                self._wobble(phase)   # seen on the older look, changed or gone on the newer: not the screen of a moment ago
            return None, 0
        self.reused += 1
        return first, config['stable_frames'] - 1

    def _sleep(self, seconds: float) -> None:
        started = self.clock.now()
        super()._sleep(seconds)
        self._slept += seconds
        self._waited += self.clock.now() - started

    def _watch_untaken(self, phase, screen):
        """If the last tap was opted in and `retap_after` seconds have passed with `again(screen)` holding on two
        consecutive looks, send the same tap again (at most `retaps` extra times). Nothing is evaluated before
        `retap_after` elapses, so a tap the game takes pays nothing. Returns True when a re-tap was sent."""
        record = self._untaken
        if record is None:
            return False
        bounds, tapped_at, made, again, seen, tap_config = record
        if self.clock.now() - tapped_at < self.timings.retap_after:
            record[4] = 0
            return False
        try:
            stayed = bool(again(screen))
        except StopRequested:
            raise
        except Exception:  # noqa: BLE001 - an unreadable or changed screen is not a screen that stayed
            stayed = False
        if not stayed:
            record[4] = 0
            return False
        record[4] = seen + 1
        if record[4] < 2:
            return False
        base = re.sub(r' \(\d+/\d+\)$', '', phase)
        limit = self.timings.retaps
        if made >= limit:
            logger.warning('%s: %d번 눌렀지만 화면이 바뀌지 않아 더 누르지 않고 기다립니다.', base, 1 + limit)
            self._untaken = None
            return False
        record[2] = made + 1
        record[4] = 0
        logger.warning('%s: 누른 화면이 그대로여 다시 누릅니다 (%d/%d)', base, record[2], limit)
        yield from self._send(bounds, tap_config)
        record[1] = self.clock.now()
        return True

    def _wait(self, phase, predicate, config, until=None, within=None):
        """EAB _wait, as a flow: the first value `predicate` returns the same way on `stable_frames` frames in a
        row (a stable outcome must be at the same position, not just any match). RecognitionPending is nothing
        seen. With `until`, a stable value that is not what is being waited for (the screen an input was to change,
        seen before it did) is gone on looking for for `within` seconds from the start, and is returned as it is
        after that. The phase is noted in the statistics and the log. Nothing seen yet: the next look comes
        `idle_seconds` later; something seen, or not settled yet: `poll_seconds` later, as in EAB."""
        self.status.stats.phase = phase
        logger.info('차원탐사: %s', phase)
        started = self.clock.now()
        deadline = started + config['timeout_seconds']
        settle_by = None if within is None else started + within
        poll = config['poll_seconds']
        idle = min(self.timings.idle_seconds, poll)   # never longer than EAB's poll
        previous, count = (None, 0) if within is not None else self._reused_looks(phase, predicate, config)
        while self.clock.now() < deadline:
            pending = False
            looked = self.clock.now() if self.overlap else None
            screen = None
            try:
                screen = self._capture_image()
                value = predicate(screen)
            except RecognitionPending as exc:
                value, pending = None, True
                logger.info('아직 확정되지 않은 관찰 (%s): %s', phase, exc)
            self._guard()
            # With overlap (v0.2.18) the look was taken at `looked`: what the wait still owes is the poll or the idle
            # less the time spent judging it, and that time counts towards the distance between two looks.
            judged = max(0.0, self.clock.now() - looked) if self.overlap else 0.0
            self._judged += judged
            if value is not None:
                if self._untaken is not None:
                    self._untaken[4] = 0
                if value == previous:
                    count += 1
                else:
                    if previous is not None:
                        self._wobble(phase)
                    previous, count = value, 1
                if count >= config['stable_frames'] and (until is None or until(value)
                                                         or settle_by is not None and self.clock.now() >= settle_by):
                    self._untaken = None
                    return value
            else:
                if previous is not None:
                    self._wobble(phase)
                previous, count = None, 0
                if not pending and (yield from self._watch_untaken(phase, screen)):
                    deadline = self.clock.now() + config['timeout_seconds']
                    continue
            yield POLL
            self._sleep(max(0.0, (poll if value is not None or pending else idle) - judged))
        self._untaken = None
        raise RecognitionTimeout(f'{phase}: 대기 시간 초과. 화면 또는 대상 영웅을 확인해 주세요.')

    def _send(self, bounds, config):
        """Send one tap at the centre of `bounds` on the frame last captured, then wait `after_tap_seconds`."""
        self._guard()
        x, y, w, h = bounds
        px, py = int(x + w // 2), int(y + h // 2)
        if not (0 <= px < 1280 and 0 <= py < 720):
            raise EabError(Reason.ERR_AGENT, '클릭 좌표가 화면 밖입니다.')
        self.device.tap(px, py, self._last)
        self.status.stats.clicks += 1
        logger.info('차원탐사 입력: (%d, %d)', px, py)
        # What the tap brings is looked for until it is there; this is only the moment of the first look.
        self._sleep(min(self.timings.after_tap_seconds, config.get('poll_seconds', self.timings.after_tap_seconds)))
        yield STEP

    def _tap(self, bounds, config, *, again=None):
        """EAB _tap, as a flow: the centre of `bounds`, once, on the frame last captured. A tap without `again` is
        never repeated; an opted-in tap (`again(screen)` true iff the screen still shows what was tapped) may be
        sent again if the following wait sees no change for `retap_after` seconds across two consecutive looks."""
        self._untaken = None
        yield from self._send(bounds, config)
        if again is not None:
            self._untaken = [tuple(bounds), self.clock.now(), 0, again, 0, config]

    def _point(self, name, config, *, again=None):
        """A fixed point of the layout (x, y), tapped as a box of nothing."""
        x, y = config[name]
        yield from self._tap((x, y, 0, 0), config, again=again)

    def _swipe(self, start, end, duration_ms, settle, what):
        """One swipe on the frame last captured, then the time the layout gives the screen to settle."""
        self._untaken = None
        self._guard()
        self.device.swipe(int(start[0]), int(start[1]), int(end[0]), int(end[1]), int(duration_ms), self._last)
        self.status.stats.clicks += 1
        logger.info('차원탐사 %s', what)
        self._sleep(settle)
        yield STEP
