"""Secret shop cycle loop, ported from EAB v1.7.8 SecretShopBot.run.

Differences from upstream (docs/superpowers/specs/2026-11-27-m1-foundation-design.md §6): no input after a
stop, no blind tap after a failed purchase, a journal record before the spending tap, gold and skystone caps
(read from the shop's header), and bounded slices because the host limits one CustomAction call to ten minutes.

Waits (v0.2.2). EAB waits a fixed time after every tap and scroll, long enough for the slowest device. Here the
screen is looked at as soon as it can have changed (`_poll`) and the wait ends when it shows the change, within
the time EAB's fixed waits took at the most; every reading of the screen is the one EAB makes. The one reading
that may not be taken early is "the listing is still for sale" after the buy tap: it counts only once
`verify_settle` has passed, and a purchase that shows as sold at first sight is not waited for.

Refresh (v0.3.14, EAB v1.8.11 `_refresh_shop`). The refresh button is looked for three times, 0.4 s apart — for a
popup's or an animation's frames —; when the screen has gone dark under a server's loading it is waited for (15 s
at the most) and the button is looked for once more; a confirmation that showed late from a tap before is
confirmed. The time left is said from the average of the cycles done.
"""
import logging
import time
import uuid
from dataclasses import replace
from typing import Callable, Optional

from ..errors import EabError, Reason
from ..journal import Journal, TxStatus
from ..machine import RunState, RunStatus
from ..ports import Clock, Device, Frame
from ..session import SessionRunner
from ..settings import (BUTTONS_SHOWN_MIN, DISMISS_POINT, ITEMS, SKYSTONES_PER_REFRESH, SCROLL_CHECK_ROI,
                        SCROLL_CHANGED_MEAN, SCROLL_DOWN, SCROLL_UP, ShopSettings, Timings)
from .perception import Baseline, Match, ShopPerception

logger = logging.getLogger('eabmobile.shop')

PAID_SLICE_SECONDS = 240.0
FREE_WAIT_SECONDS = 60.0
FREE_CYCLE_SECONDS = 15 * 60.0
ETA_LOG_INTERVAL = 600.0   # EAB _eta_log_interval: the time left is said at the fifth refresh done, then this often


def _contains(box, point) -> bool:
    x, y, w, h = box
    return x <= point[0] < x + w and y <= point[1] < y + h


def _duration(seconds: int) -> str:
    """EAB _format_duration_ko: a length of time in words, to the unit it fits."""
    seconds = max(0, int(seconds))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f'{hours}시간 {minutes}분' if minutes else f'{hours}시간'
    return f'{minutes}분' if minutes else f'{secs}초'


class SecretShopRunner(SessionRunner):
    """One session. advance() runs a bounded slice and returns True when another slice should follow. `wall` is the
    clock of the day, for the hour the run is estimated to end (EAB time.time); the waits use `clock`."""

    def __init__(self, settings: ShopSettings, device: Device, perception: ShopPerception,
                 journal: Journal, clock: Clock, status: RunStatus = None, wall: Callable[[], float] = time.time):
        self.settings = settings
        super().__init__(device, perception, journal, clock, status or RunStatus(session=uuid.uuid4().hex[:12]),
                         Timings())
        self._wall = wall
        self._started_at = None                  # the run's first cycle began: what the time left is counted from
        self._eta_said_at = None                 # when the time left was last said
        self._refresh_tapped = False
        self._next_free_scan_at = None
        self._free_cycle_started_at = 0.0

    def _slice(self) -> None:
        if self.status.state is RunState.IDLE:
            self._begin()
        self.status.state = RunState.RUNNING
        deadline = self.clock.now() + PAID_SLICE_SECONDS
        frame = None   # the list as the previous cycle's refresh left it: a cycle starts by scanning it
        while not self.terminal:
            if self.settings.free_refresh_only:
                if not self._free_wait():
                    return
            else:
                self._guard()
            frame = self._cycle(frame)
            # Hand back only at a cycle boundary, after at least one cycle: a slice always makes progress.
            if self.settings.free_refresh_only or self.clock.now() >= deadline:
                return

    def _begin(self) -> None:
        self.status.state = RunState.CHECKING
        self._started_at = self.clock.now()
        frame = self._capture()
        if self.perception.find_button(frame, 'refresh') is None:
            raise EabError(Reason.ERR_UNKNOWN_SCREEN, '상점 화면(갱신 버튼)을 찾지 못했습니다. 비밀상점 화면을 열어 두세요.')
        self._read_balances(frame)
        self.status.state = RunState.INITIALIZING
        stale = self.journal.start_session(self.status.session, self.settings.as_dict())
        if stale:
            logger.warning('이전 세션에서 끝내지 못한 거래 %d건을 uncertain로 기록했습니다.', stale)
        self.status.state = RunState.READY

    def _read_balances(self, frame: Frame) -> None:
        """A limit that was not given is what the shop's header shows as the run starts: the gold and the skystone
        counters (user, 2026-11-28: no limits are typed any more, only the count). The header is looked at again
        while it cannot be read; a run that never reads it ends here, before anything is spent."""
        settings = self.settings
        if settings.max_gold is not None and settings.max_skystones is not None:
            if not settings.auto_balance:
                logger.info('비밀상점 한도(옵션에서 직접 정함): 골드 %s · 하늘석 %s — 화면의 잔액은 읽지 않습니다.',
                            f'{settings.max_gold:,}', f'{settings.max_skystones:,}')
            return
        for attempt in range(self.timings.balance_attempts):
            self._guard()
            read = self.perception.balances(frame)
            if read is not None:
                gold, skystones = read
                logger.info('비밀상점 잔액(화면에서 읽음): 골드 %s · 하늘석 %s — 이번 실행의 한도입니다.', f'{gold:,}', f'{skystones:,}')
                self.settings = replace(settings,
                                        max_gold=settings.max_gold if settings.max_gold is not None else gold,
                                        max_skystones=settings.max_skystones if settings.max_skystones is not None else skystones)
                return
            if attempt < self.timings.balance_attempts - 1:
                self._sleep(self.timings.balance_retry_interval)
                frame = self._capture()
        raise EabError(Reason.ERR_RECOGNITION, '비밀상점 화면 위쪽의 골드·하늘석 잔액을 읽지 못했습니다. '
                                               '아이콘 옆 숫자가 보이는지 확인한 뒤 다시 실행하거나, 옵션에서 잔액 자동 인식을 끄고 '
                                               '사용 하늘석·사용 골드를 직접 적어 주세요.')

    def _free_wait(self) -> bool:
        """다음 스캔 시각까지 최대 FREE_WAIT_SECONDS 기다린다. 스캔할 시간이 되면 True."""
        now = self.clock.now()
        if self._next_free_scan_at is None:
            self._next_free_scan_at = now
        wait_until = min(self._next_free_scan_at, now + FREE_WAIT_SECONDS)
        while True:
            self._guard()
            left = wait_until - self.clock.now()
            if left <= 0:
                break
            self.clock.sleep(min(0.2, left))
        if self.clock.now() < self._next_free_scan_at:
            return False
        self._free_cycle_started_at = self.clock.now()
        return True

    def _poll(self, look, limit):
        """Captures now and then, `poll_interval` apart, until `look(frame)` gives something that is not None; at the
        most for `limit` seconds (a function when what has been seen so far can lengthen the wait: asked again
        after every look). Returns (frame, what `look` gave): the last frame and None when it never did."""
        started = self.clock.now()
        while True:
            self._guard()
            frame = self._capture()
            found = look(frame)
            if found is not None or self.clock.now() - started >= (limit() if callable(limit) else limit):
                return frame, found
            self._sleep(self.timings.poll_interval)

    def _not_ready(self, frame, previous, before) -> str:
        """'' once the list has shown that it is ready to be looked at for items; else what is missing. Four signs,
        each of which a screen shown too early fails in its own way: the refresh confirmation is gone, the list's
        purchase buttons are on show (a list shown blank or covered while a refresh goes on has none), it is
        another list than `before` (the old one can stay on show a moment after the confirmation), and it is still
        (icons that are still coming on are not)."""
        see = self.perception
        if see.refresh_confirmation_shown(frame):
            return '갱신 확인창'
        if see.buttons_shown(frame) < BUTTONS_SHOWN_MIN:
            return '구입 단추'
        if before is not None and not see.region_changed(before, frame):
            return '헌 목록 그대로'
        if previous is not None and not see.settled(previous, frame):
            return '움직임'
        return ''

    def _wait_list(self, limit: float, before: Optional[Frame] = None, settle: Optional[float] = None) -> Frame:
        """The list once it has shown itself ready to be looked at for items, and for `settle` seconds (EAB's fixed
        wait after a swipe, and after a refresh a margin over what the user's device was measured to need; the
        signs are what a slower device needs). Looked at every `poll_interval`. Not ready within `settle + limit`: the last frame
        and a warning, and the run goes on as EAB's would have. Leaves `list_ready_at` (when the list showed itself
        ready — the start of the looks that found it ready up to the end of the wait, seconds after the wait began;
        None if it never did) and `list_missing` for the log."""
        timing = self.timings
        settle = timing.scroll_settle if settle is None else settle
        started = self.clock.now()
        previous, looks, missing, ready_since, held = None, 0, '', None, False
        self.list_ready_at, self.list_missing = None, ''

        def stopped(frame):
            nonlocal previous, looks, missing, ready_since, held
            looks += 1
            missing = self._not_ready(frame, previous, before)
            previous = frame
            now = self.clock.now()
            if missing == '갱신 확인창':
                held = True
            # A first look has nothing to be still against, and a list can look arrived for a moment: what is
            # remembered is the run of ready looks that lasts to the end of the wait.
            ready_since = None if missing else now if ready_since is None else ready_since
            self.list_missing = missing
            if missing or now - started < settle:
                return None
            return frame

        def ends():
            # The confirmation still on show after its tap means the tap has not taken yet, and on a lagging device
            # that can take seconds: the wait is then as long as the button's was, and stays so for the rest of it
            # (the list that comes on after the dialog closes needs its own looks), not `settle + limit` and then
            # gone on with the dialog on the screen.
            return self.timings.dialog_wait if held else settle + limit

        frame, found = self._poll(stopped, ends)
        if found is not None:
            self.list_ready_at = ready_since - started
        if found is None:
            if missing == '움직임':
                logger.warning('스크롤 후 %d회 확인 동안 상품 목록이 계속 움직입니다.', looks)
            else:
                logger.warning('%d초를 기다렸지만 목록 준비 신호(%s)를 보지 못했습니다. 그래도 진행합니다.',
                               int(self.clock.now() - started), missing or '없음')
        return frame

    def _cycle(self, frame: Optional[Frame]) -> Optional[Frame]:
        """One cycle; returns the list as its refresh left it for the next one to scan (None when the run ended)."""
        free = self.settings.free_refresh_only
        if free:
            self._swipe(self._capture(), *SCROLL_UP, 0.0)
            frame = self._wait_list(self.timings.scroll_wait)
        elif frame is None:
            # The run began a moment ago, right after the walk reached the shop: the list may still be coming on.
            frame = self._wait_list(self.timings.scroll_wait)
        self._buy_from(self._scan(frame))
        if self.terminal:
            return None
        frame = self._scroll_to_page2(frame)
        self._buy_from(self._scan(frame))
        if self.terminal:
            return None
        self.status.stats.cycles += 1
        if free:
            self._next_free_scan_at = self._free_cycle_started_at + FREE_CYCLE_SECONDS
            return None
        if self.status.stats.cycles >= self.settings.refresh_count:
            self.status.finish(Reason.TARGET_REACHED)
            return None
        if self.status.stats.refreshes >= self.settings.paid_refresh_budget:
            self.status.finish(Reason.SKYSTONE_LIMIT)
            return None
        frame = self._refresh()
        self._say_time_left()
        return frame

    def _scan(self, frame: Frame) -> dict:
        """Every wanted item on this frame. The frame is one the list was seen still on: nothing is waited for here."""
        found = {}
        for item in self.settings.items:
            hit = self.perception.find_item(frame, item)
            if hit is not None:
                found[item] = hit
                logger.info('%s 발견 (매칭률 %.1f%%)', ITEMS[item].label, hit.score * 100)
        return found

    def _buy_from(self, found: dict) -> None:
        for item, hit in found.items():
            self._guard()
            self._purchase(item, hit)
            if self.terminal:
                return

    def _purchase(self, item: str, hit: Match) -> None:
        settings, stats, timing = self.settings, self.status.stats, self.timings
        label, price = ITEMS[item].label, ITEMS[item].gold
        if stats.gold + price > settings.max_gold:
            self.status.finish(Reason.GOLD_LIMIT)
            logger.info('골드 상한 도달 (%d + %d > %d)', stats.gold, price, settings.max_gold)
            return
        # The item's row is looked at until its button and counter can be read (EAB: three looks 0.7 s apart).
        frame, listing = self._poll(lambda f: self.perception.find_listing(f, item, hit.box), timing.listing_wait)
        if listing is None:
            raise EabError(Reason.ERR_RECOGNITION, f'{label} 행의 구입 버튼 또는 수량을 확인하지 못했습니다.')
        if listing.state == 'sold':
            stats.skipped += 1
            logger.info('이미 구매한 %s 건너뜀 (수량 0/1)', label)
            return
        tapped_at = self.clock.now()
        self._tap(frame, listing.button_center, timing.dialog_settle)
        frame, buy = self._wait_for_buy_button(label, listing.button_box, tapped_at)
        # The record is on disk before the tap that spends gold.
        tx = self.journal.open_transaction(self.status.session, 'purchase', item, frame.seq, price, 0)
        self._pending = tx
        self._tap(frame, buy.center, 0.0)
        self._verify(item, listing.baseline, tx, self.clock.now())

    def _await_button(self, what: str, look, tapped_at: float):
        """A button that a tap opens, looked for at once (every `poll_interval`) for up to `dialog_wait`, and acted
        on only on the frame it is found on. Nothing is spent while it is waited for, so a device that lags is
        given the time it needs; one that showed the button late says so in the log."""
        frame, hit = self._poll(look, self.timings.dialog_wait)
        if hit is not None:
            late = self.clock.now() - tapped_at
            if late >= self.timings.dialog_late:
                logger.info('%s이(를) 누른 뒤 %.1f초 만에 보았습니다.', what, late)
        return frame, hit

    def _wait_for_buy_button(self, label: str, avoid, tapped_at: float):
        """Find the buy button only outside `avoid`, the purchase button we just tapped: its counter box
        matches the buy-button template above 0.92, and would start a bogus transaction if no dialog opened."""
        def opened(frame):
            buy = self.perception.find_button(frame, 'buy')
            return buy if buy is not None and not _contains(avoid, buy.center) else None

        frame, buy = self._await_button('구매 버튼', opened, tapped_at)
        if buy is None:
            self._dismiss(frame)  # we opened this dialog; closing it spends nothing
            raise EabError(Reason.ERR_UNKNOWN_SCREEN, f'{label} 구매 버튼이 나타나지 않았습니다.')
        return frame, buy

    def _verify(self, item: str, baseline: Baseline, tx: str, tapped_at: float) -> None:
        """The purchase's result on the same row: sold once the counter reads 0/1 and has changed. `verify_retries`
        readings may end in "still for sale" (the game refused it) and `obscured_rechecks` more in "cannot be read"
        (we do not know whether it happened), as in EAB; a reading of "still for sale" counts only once
        `verify_settle` has passed since the buy tap, and is believed only once `verify_reject_after` has passed
        (EAB's whole window: a result that shows late is not a refusal); "sold" is taken at first sight."""
        timing, stats = self.timings, self.status.stats
        attempts = self.settings.verify_retries
        maximum = attempts + timing.obscured_rechecks
        outcome, readings, refusal = 'unknown', 0, 0
        self._sleep(timing.verify_first_read)
        while True:
            self._guard()
            frame = self._capture()
            outcome = self.perception.purchase_outcome(frame, baseline)
            if outcome == 'sold':
                self.journal.close_transaction(tx, TxStatus.CONFIRMED)
                self._pending = None
                stats.confirm_purchase(item)
                logger.info('%s 구매 완료 (수량 1/1 → 0/1, 확인 %d회)', ITEMS[item].label, readings + 1)
                self._dismiss(frame)
                return
            if self.clock.now() - tapped_at < timing.verify_settle:
                self._sleep(timing.poll_interval)   # too soon to believe that the listing is still for sale
                continue
            readings += 1
            if outcome == 'unknown':
                # cannot be read: more looks, further apart, at most `maximum` in all
                if readings >= maximum:
                    break
                self._sleep(timing.obscured_interval if readings >= attempts else timing.verify_interval)
            else:
                # still for sale: believed only once EAB's whole window has passed since the tap, and not before
                # `attempts` readings. A result that shows late on a lagging device is not a refusal.
                refusal += 1
                if refusal >= attempts and self.clock.now() - tapped_at >= timing.verify_reject_after:
                    break
                self._sleep(timing.verify_interval)
        # Still listed: the game refused it. Unreadable: we do not know whether it happened.
        final = TxStatus.REJECTED if outcome == 'available' else TxStatus.UNCERTAIN
        self.journal.close_transaction(tx, final)
        self._pending = None
        if final is TxStatus.UNCERTAIN:
            stats.uncertain += 1
        raise EabError(Reason.ERR_TRANSACTION_UNKNOWN,
                       f'{ITEMS[item].label} 구매 결과를 확인하지 못했습니다 ({final.value}). 잔액과 구매 내역을 확인하세요.')

    def _scroll_to_page2(self, before: Frame) -> Frame:
        """EAB _scroll...: swipe down, then the list once it has moved and stopped; a list that did not move is
        swiped again (down twice, then up). The scroll's wait (EAB's 0.8 s) is kept whole: the user's device has
        not been measured for it yet, so one line says how long the list took to show itself ready."""
        timing = self.timings
        # Purchases above captured newer frames; an input must always ride on the latest one.
        swiped_at = self.clock.now()
        self._swipe(self._last, *SCROLL_DOWN, 0.0)
        waited_from = self.clock.now()
        after = self._wait_list(timing.scroll_wait, before)
        if self.list_ready_at is None:
            logger.info('스크롤 — 목록 준비 신호 없음(%s)', self.list_missing)
        else:
            logger.info('스크롤 — 목록은 %.1f초에 준비됨', waited_from - swiped_at + self.list_ready_at)
        for retry in range(timing.scroll_retries):
            if self.perception.region_changed(before, after):
                return after
            self._guard()
            down = retry < 2
            logger.warning('스크롤 후 화면 변화가 없어 %s 다시 스크롤합니다 (%d/%d)',
                           '아래로' if down else '위로', retry + 1, timing.scroll_retries)
            self._swipe(after, *(SCROLL_DOWN if down else SCROLL_UP), 0.0)
            after = self._wait_list(timing.scroll_wait, before)
        if not self.perception.region_changed(before, after):
            logger.warning('재스크롤 %d회 후에도 화면 이동이 없습니다.', timing.scroll_retries)
        return after

    def _refresh(self) -> Frame:
        """Refreshes the shop; returns the list as the refresh left it (moved and still) for the next cycle."""
        self._refresh_tapped = False
        frame = self._refresh_once()
        if frame is not None:
            return frame
        if self._refresh_tapped:
            # The dialog state is unknown: a second tap could land anywhere.
            raise EabError(Reason.ERR_UNKNOWN_SCREEN, '갱신 확인 버튼을 찾지 못했습니다. 갱신 대화상자 상태를 확인하세요.')
        # EAB _refresh_shop_with_recovery: before the scroll is reset, the confirmation of a tap before is looked for
        # once more, on a frame taken for it — one that showed after the last look for the button is confirmed where it
        # stands, not swiped over first (v0.3.15).
        delayed = self._delayed_confirmation()
        if delayed is not None:
            return self._confirm_refresh(*delayed)
        logger.warning('갱신 버튼을 찾지 못해 스크롤 위치를 되돌리고 다시 시도합니다.')
        self._swipe(self._last, *SCROLL_UP, 0.0)
        self._wait_list(self.timings.refresh_recovery_wait)
        frame = self._refresh_once()
        if frame is None:
            raise EabError(Reason.ERR_UNKNOWN_SCREEN, '상점 갱신 복구 실패.')
        return frame

    def _refresh_once(self) -> Optional[Frame]:
        """EAB _refresh_shop (v1.8.11): the refresh button — looked for again, and once more when a screen gone dark
        under a loading has cleared —, the confirmation (also one that showed late from a tap before), then the new
        list. None when no button is to be found."""
        timing = self.timings
        frame, refresh = self._find_refresh_button()
        if refresh is None:
            # the button is nowhere: perhaps the confirmation of a tap before is what is on show (EAB
            # _confirm_delayed_refresh_dialog). It is confirmed as any refresh is, its record written first.
            confirm = self.perception.find_button(frame, 'confirm')
            if confirm is None:
                return None
            logger.info('늦게 뜬 갱신 확인창을 확인해 상점을 갱신합니다.')
            return self._confirm_refresh(frame, confirm)
        tapped_at = self.clock.now()
        self._tap(frame, refresh.center, timing.dialog_settle)
        self._refresh_tapped = True
        frame, confirm = self._await_button('갱신 확인 버튼', lambda f: self.perception.find_button(f, 'confirm'), tapped_at)
        if confirm is None:
            return None
        return self._confirm_refresh(frame, confirm)

    def _delayed_confirmation(self):
        """EAB _confirm_delayed_refresh_dialog: the confirmation of a tap before, looked for on a frame taken now.
        The frame and the button, or None when none is on show."""
        frame = self._capture()
        confirm = self.perception.find_button(frame, 'confirm')
        if confirm is None:
            return None
        logger.info('늦게 뜬 갱신 확인창을 확인해 상점을 갱신합니다.')
        return frame, confirm

    def _confirm_refresh(self, frame: Frame, confirm: Match) -> Frame:
        """The confirmation's tap — its record written first —, then the new list: EAB _refresh_shop's second half."""
        timing, stats = self.timings, self.status.stats
        tx = self.journal.open_transaction(self.status.session, 'refresh', None, frame.seq, 0, SKYSTONES_PER_REFRESH)
        self._pending = tx
        self._tap(frame, confirm.center, timing.dialog_settle)
        self.journal.close_transaction(tx, TxStatus.CONFIRMED)
        self._pending = None
        stats.confirm_refresh()
        # A minimum of 1.3 s after the tap (EAB's fixed 1.8 s, cut to 30 % over the 1.0 s the user's device needed
        # at its slowest): a refresh shows an intermediate, still picture of the list for a moment, and the first
        # page was missed when nothing was waited. The list must also show itself ready (four signs), and is waited
        # for longer when it has not by then (the confirmation still on show: as long as the button was).
        frame = self._wait_list(timing.refresh_wait, frame, settle=timing.refresh_settle)
        if self.list_ready_at is None:
            logger.info('상점 갱신 %d회 (하늘석 %d) — 목록 준비 신호 없음(%s)', stats.refreshes, stats.skystones, self.list_missing)
        else:
            logger.info('상점 갱신 %d회 (하늘석 %d) — 목록은 %.1f초에 준비됨', stats.refreshes, stats.skystones,
                        timing.dialog_settle + self.list_ready_at)
        return frame

    def _find_refresh_button(self):
        """The refresh button on the frame it is found on. Looked for up to `refresh_button_attempts` times,
        `refresh_button_retry_interval` apart and each on a new frame (EAB v1.8.11: "팝업 전환/애니메이션 프레임
        대비 재시도" — a popup's closing or an animation can hide it for a frame or two); and when it was not, once
        more if the screen had gone dark under a loading and has cleared. The last frame and None when it never is."""
        timing = self.timings
        frame, refresh = self._capture(), None
        for attempt in range(max(1, timing.refresh_button_attempts)):
            refresh = self.perception.find_button(frame, 'refresh')
            if refresh is not None:
                return frame, refresh
            if attempt < timing.refresh_button_attempts - 1:
                self._sleep(timing.refresh_button_retry_interval)
                frame = self._capture()
        if self._wait_for_loading_to_clear(frame):
            frame = self._capture()
            refresh = self.perception.find_button(frame, 'refresh')
        return frame, refresh

    def _wait_for_loading_to_clear(self, frame: Frame) -> bool:
        """EAB v1.8.11 _wait_for_loading_screen_to_clear: a screen gone dark under a server's loading (its buttons
        darkened with it) is waited for, a look every `loading_poll_interval` and `loading_wait` at the most. True
        once the screen is light again. Nothing is pressed while it is dark."""
        if not self.perception.dimmed(frame):
            return False
        logger.info('⏳ 게임 서버 로딩 또는 어두운 화면이 감지되어 해제를 대기합니다...')
        deadline = self.clock.now() + max(0.0, self.timings.loading_wait)
        while True:
            left = deadline - self.clock.now()
            if left <= 0:
                break
            self._sleep(min(max(0.2, self.timings.loading_poll_interval), left))
            frame = self._capture()
            if not self.perception.dimmed(frame):
                logger.info('✅ 로딩 화면이 해제되어 상점 갱신을 다시 시도합니다.')
                return True
        logger.warning('⚠️ 로딩 대기 시간(%d초)이 지나도 어두운 화면이 유지됩니다.', int(self.timings.loading_wait))
        return False

    def _say_time_left(self) -> None:
        """EAB v1.8.11 _update_eta: the time to the count asked for, from the average of the cycles done — said
        once five are done, then every ETA_LOG_INTERVAL. (EAB leaves out the time it was paused; there is no pause
        here.) Only said: the host's status has no room for it."""
        done, wanted = self.status.stats.cycles, self.settings.refresh_count
        left = max(0, wanted - done)
        if left == 0 or self._started_at is None:          # (EAB also keeps its figures from three on: no log before five)
            return
        average = (self.clock.now() - self._started_at) / done
        if average <= 0:
            return
        seconds = int(round(average * left))
        now = self.clock.now()
        first = self._eta_said_at is None and done >= 5
        again = self._eta_said_at is not None and now - self._eta_said_at >= ETA_LOG_INTERVAL
        if not (first or again):
            return
        self._eta_said_at = now
        logger.info('⏱️ 예상 남은 시간: 약 %s (예상 완료: %s, 진행 %d/%d회, 남은 하늘석 약 %s개)', _duration(seconds),
                    time.strftime('%H:%M', time.localtime(self._wall() + seconds)), done, wanted,
                    f'{left * SKYSTONES_PER_REFRESH:,}')

    def _swipe(self, frame: Frame, start, end, delay: float) -> None:
        self._guard()
        self.device.swipe(start[0], start[1], end[0], end[1], self.timings.scroll_ms, frame)
        self._sleep(delay)

    def _dismiss(self, frame: Frame) -> None:
        self._tap(frame, DISMISS_POINT, self.timings.close_popup_delay)
