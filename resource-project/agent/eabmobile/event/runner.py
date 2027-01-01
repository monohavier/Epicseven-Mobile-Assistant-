"""One run of the minigame event on the host: EAB's MinigameEventBot (src/event/events/minigame/bot.py) as a flow.

EAB's bot is a loop that blocks on its waits. Here every wait is a generator that yields before it sleeps, so that
the runner hands control back to the host when a slice's time is up and resumes where it was: the host limits one
call to ten minutes, and a stop is seen within 0.1 seconds. A tap is never sent right after a yield: what follows a
yield is a sleep or another look, so handing control back costs a run nothing in freshness. The one place EAB taps
without looking first is kept as it is — the mission box, five times on the frame that showed the main screen.

The run ends by a stop or by an error, never by a decision (EAB's MinigameAction.STOP is never decided). The one way
it differs from EAB is how long a screen that cannot be named is looked at (UNKNOWN_AFTER_SEEN). Nothing here reads
the clock or the screen by itself: the session's device and clock do.
"""
import logging
import uuid
from dataclasses import dataclass

from ..errors import EabError, Reason
from ..journal import Journal
from ..machine import RunState, RunStatus
from ..ports import Clock, Device
from ..session import SessionRunner
from .layout import event_config, event_layout
from .perception import Action, EventPerception, ScreenState
from .policy import MAIN_STATES, EventPolicy
from .settings import EventSettings

logger = logging.getLogger('eabmobile.event')

SLICE_SECONDS = 240.0  # the host allows ten minutes a call; four leaves room for the job in hand
# EAB ends a run after `max_consecutive_unknown` looks at a screen it cannot name (its event_config.json: five, two
# seconds apart). That is kept for a run that has not yet seen the minigame: started somewhere else, it ends at once.
# Once the minigame has been seen, a screen that cannot be named is most often something over it that goes by itself
# (a reconnecting notice, an animation), so nothing is pressed and the run keeps looking this many times before it ends.
UNKNOWN_AFTER_SEEN = 90
UPGRADE_SETTLE = 1.0   # EAB UPGRADE_SETTLE_DELAY_SEC: after an upgrade took, before the drawer is read again
A_POPUP = (ScreenState.REWARD_POPUP, ScreenState.CONFIRM_POPUP)
AFTER_THE_BAG_TAP = (ScreenState.BAG_OPEN,) + A_POPUP
AFTER_THE_ANVIL_TAP = (ScreenState.UPGRADE_OPEN,) + A_POPUP
AFTER_THE_CHALLENGE_TAP = (ScreenState.CHALLENGE_OPEN,) + A_POPUP
BACK_FROM_A_POPUP = MAIN_STATES + A_POPUP
CHALLENGE_BEGUN = (ScreenState.CHALLENGE_RUNNING, ScreenState.CHALLENGE_RESULT, ScreenState.CHALLENGE_FAILED) \
    + A_POPUP + MAIN_STATES


@dataclass(frozen=True)
class EventTimings:
    """Waits in seconds. EAB's."""
    capture_retries: int = 3
    capture_retry_interval: float = 0.3
    tap_delay: float = 0.5   # after every tap (EAB ADBController.tap)
    poll: float = 0.4        # between two looks at a screen that is changing (EAB TRANSITION_POLL_SLICE_SEC)
    mission_tap_delay: float = 0.0   # EAB tap_mission has no delay of its own; two taps are mission_tap_interval apart


class EventRunner(SessionRunner):
    """`perception` classifies the frames (EventPerception); `config` is EAB's event_config.json (the waits)."""

    def __init__(self, settings: EventSettings, device: Device, perception: EventPerception, journal: Journal, clock: Clock,
                 status=None, timings=None, config=None):
        super().__init__(device, perception, journal, clock,
                         status or RunStatus(session=uuid.uuid4().hex[:12], kind='event'), timings or EventTimings())
        self.settings = settings
        self.config = config or event_config()
        self.points = event_layout()['points']
        self.policy = EventPolicy(self.settings)
        self._flow = None
        self._upgrades_in_cycle = 0
        self._mission_claim_pending = False
        self._rest_skip_said = False

    def _slice(self):
        if self.status.state is RunState.IDLE:
            self._begin()
        if self._hand(self._flow, self.clock.now() + SLICE_SECONDS):
            self.status.finish(Reason.USER_STOP)   # the loop ends by a stop only

    def _begin(self):
        self.status.state = RunState.RUNNING
        stale = self.journal.start_session(self.status.session, self.settings.as_dict())
        if stale:
            logger.warning('이전 세션에서 끝내지 못한 거래 %d건을 uncertain로 기록했습니다.', stale)
        logger.info('이벤트(아르티나 키우기) 자동화를 시작합니다.')
        self._flow = self._run()

    def _hand(self, flow, deadline):
        """Run `flow` until it ends or a yield falls at or after `deadline`. True when the flow ended."""
        while True:
            try:
                next(flow)
            except StopIteration:
                return True
            if self.clock.now() >= deadline:
                return False

    def _look(self):
        """EAB _observe: a capture, and what the reader makes of it: (the observation, its frame)."""
        frame = self._capture()
        self._guard()
        return self.perception.classify(frame.image), frame

    def _tap(self, frame, point, delay=None):
        """A tap at `point` on the frame just captured, then EAB's delay. Every input is counted."""
        self._guard()
        if point is None:
            raise EabError(Reason.ERR_AGENT, '탭할 좌표가 없습니다.')
        x, y = int(point[0]), int(point[1])
        if not (0 <= x < 1280 and 0 <= y < 720):
            raise EabError(Reason.ERR_AGENT, f'탭 좌표가 화면 밖입니다: ({x}, {y})')
        self.device.tap(x, y, frame)
        self.status.stats.clicks += 1
        self._sleep(self.timings.tap_delay if delay is None else delay)

    def _point(self, key):
        """A fixed point of EAB's layout."""
        coords = self.points.get(key)
        if not coords or len(coords) != 2:
            raise EabError(Reason.ERR_AGENT, f'레이아웃 좌표가 없습니다: {key}')
        return (int(coords[0]), int(coords[1]))

    # ---- the loop (EAB run) ----

    def _run(self):
        unknown = 0
        seen = False                           # whether the minigame has been seen in this run
        pending = None
        while True:
            self._guard()
            if pending is None:
                observation, frame = self._look()
                self._guard()
            else:
                observation, frame = pending       # what a wait ended on, moments ago
            pending = None
            state = observation.screen_state
            if state is ScreenState.UNKNOWN:
                unknown += 1
                self.status.stats.unknown += 1
                eabs = self.config['max_consecutive_unknown']
                if seen and unknown == eabs + 1:
                    logger.info('알 수 없는 화면이 %d번 이어지고 있습니다. 아무것도 누르지 않고 %d번까지 기다립니다.',
                                unknown, UNKNOWN_AFTER_SEEN)
                # the minigame not yet seen: EAB's limit. Seen: what cannot be named is waited for (UNKNOWN_AFTER_SEEN)
                if unknown > (max(eabs, UNKNOWN_AFTER_SEEN) if seen else eabs):
                    logger.error('미니게임 화면을 연속으로 판별하지 못해 중지합니다.')
                    raise EabError(Reason.ERR_UNKNOWN_SCREEN,
                                   f'미니게임 화면을 연속으로 {unknown}번 판별하지 못했습니다. 아르티나 키우기 메인 화면이 맞는지 '
                                   f'확인해 주세요.')
            else:
                unknown = 0
                seen = True
                if state in MAIN_STATES:
                    self._complete_upgrade_cycle()
            action, reason = self.policy.decide(observation, self.clock.now())

            if action is Action.CLOSE_POPUP:
                self._rest_skip_said = False
                pending = yield from self._close_popup(observation, frame, reason)
            elif action is Action.CLEAR_BAG:
                self._rest_skip_said = False
                pending = yield from self._clear_bag(observation, frame)
            elif action is Action.CHECK_BAG:
                self._rest_skip_said = False
                pending = yield from self._check_bag(observation, frame)
            elif action is Action.OPEN_UPGRADE:
                self._rest_skip_said = False
                pending = yield from self._open_upgrade(observation, frame, reason)
            elif action is Action.PERFORM_UPGRADE:
                self._rest_skip_said = False
                pending = yield from self._perform_upgrade(observation, frame)
            elif action is Action.OPEN_CHALLENGE:
                self._rest_skip_said = False
                pending = yield from self._open_challenge(observation, frame)
            elif action is Action.START_CHALLENGE:
                self._rest_skip_said = False
                pending = yield from self._start_challenge(observation, frame)
            elif action is Action.ACTIVATE_FEVER:
                self._rest_skip_said = False
                yield from self._activate_fever(observation, frame)
            elif reason == 'resting_skip_fever':
                self.status.stats.fever_rest_skips += 1
                if not self._rest_skip_said:
                    logger.info('캐릭터 휴식 상태가 감지되어 피버 버튼 클릭을 건너뜁니다.')
                    self._rest_skip_said = True
                pending = yield from self._idle(observation)
            else:
                self._rest_skip_said = False
                pending = yield from self._idle(observation)

    def _idle(self, observation):
        """EAB: the mission box if a claim is owed, else EAB's wait between two looks."""
        if self._claim_mission_due(observation, self.clock.now()):
            yield from self._claim_mission()
            return None
        yield
        self._sleep(self.config['poll_interval_sec'])
        return None

    def _wait_for_states(self, targets, timeout):
        """EAB _wait_for_states, as a flow: the last look — one that shows a screen of `targets`, or the one taken
        when the time was up. Two looks are EAB's 0.4 seconds apart."""
        deadline = self.clock.now() + max(0.0, float(timeout))
        while True:
            latest = self._look()
            if latest[0].screen_state in targets:
                return latest
            now = self.clock.now()
            if now >= deadline:
                return latest
            yield
            self._sleep(min(self.timings.poll, max(0.0, deadline - now)))

    def _after_a_tap(self, shown):
        """What EAB does with what followed one of its opening taps: it is looked at where it stands; a screen that
        is none of those gets EAB's 0.4 seconds first."""
        following = yield from self._wait_for_states(shown, self.config['bag_transition_timeout_sec'])
        if following[0].screen_state not in shown:
            yield
            self._sleep(self.timings.poll)
        return following

    # ---- the handlers (EAB _handle_*) ----

    def _check_bag(self, observation, frame):
        self.status.stats.bag_checks += 1
        self._tap(frame, observation.bag_button_pos or self._point('bag_area'))
        return (yield from self._after_a_tap(AFTER_THE_BAG_TAP))

    def _clear_bag(self, observation, frame):
        """Sell All; a storage that is empty is closed without selling."""
        sell_active = observation.details.get('sell_button_active', True)
        if not sell_active:
            yield
            self._sleep(self.timings.poll)
            self._guard()
            recheck = self._look()
            if recheck[0].screen_state in MAIN_STATES:
                self.policy.mark_bag_checked(self.clock.now())
                return recheck
            if recheck[0].screen_state is not ScreenState.BAG_OPEN:
                return recheck
            observation, frame = recheck
            sell_active = observation.details.get('sell_button_active', True)

        if not sell_active:
            logger.info('보관함이 비어 있어 일괄 판매 없이 창을 닫습니다.')
            self._tap(frame, self._point('modal_close'))
            following = yield from self._wait_for_states(MAIN_STATES, self.config['bag_transition_timeout_sec'])
            self.policy.mark_bag_checked(self.clock.now())
            return following

        self._tap(frame, observation.confirm_button_pos or self._point('sell_all_button'))
        following = yield from self._wait_for_states(MAIN_STATES, self.config['bag_transition_timeout_sec'])
        if following[0].screen_state in MAIN_STATES:
            self.status.stats.bag_clears += 1
            self.policy.mark_bag_checked(self.clock.now())
            if self.policy.record_bag_sell():
                logger.info('장비 일괄 판매 %d회가 누적되어 업그레이드 확인을 다시 활성화합니다.',
                            self.config['upgrade_retry_sell_count'])
            self._mission_claim_pending = True
            logger.info('보관함 일괄 판매 완료 후 메인 화면으로 복귀했습니다.')
            return following

        if following[0].screen_state is ScreenState.BAG_OPEN:
            logger.info('일괄 판매 후 보관함 창이 남아 있어 닫기 영역을 누릅니다.')
            self._tap(following[1], self._point('modal_close'))
            following = yield from self._wait_for_states(MAIN_STATES, self.config['bag_transition_timeout_sec'])
        self.policy.mark_bag_checked(self.clock.now())
        return following

    def _activate_fever(self, observation, frame):
        """The fever button, then whether the fever came on. A tap that did nothing holds the next one back."""
        self.status.stats.fever_attempts += 1
        self._tap(frame, observation.fever_button_pos or self._point('fever_button'))
        if (yield from self._verify_fever(self.config['fever_verify_timeout_sec'])):
            self.status.stats.fever_activations += 1
            self.policy.clear_fever_backoff()
            self._mission_claim_pending = True
            logger.info('피버 버튼을 발동했습니다.')
        else:
            self.status.stats.fever_no_effect_backoffs += 1
            self.policy.mark_fever_no_effect(self.clock.now(), self.config['fever_rest_backoff_sec'])
            logger.info('피버 발동이 확인되지 않아 휴식/미발동 상태로 판단하고 %s초 동안 재시도를 보류합니다.',
                        self.config['fever_rest_backoff_sec'])

    def _verify_fever(self, timeout):
        """EAB verify_fever_activated: True once the fever runs, or once the button went out; False at the timeout."""
        deadline = self.clock.now() + max(0.0, float(timeout))
        while True:
            observation, _ = self._look()
            state = observation.screen_state
            if state is ScreenState.MAIN_FEVER_ACTIVE:
                return True
            if state in (ScreenState.MAIN_ACTIVE, ScreenState.MAIN_RESTING) and not observation.fever_ready:
                return True
            now = self.clock.now()
            if now >= deadline:
                return False
            yield
            self._sleep(min(self.timings.poll, max(0.0, deadline - now)))

    def _close_popup(self, observation, frame, reason):
        """A reward, a level-up, a challenge's result or its failure: the button that was seen, else the close area."""
        if reason == 'challenge_failed':
            logger.info('승급 도전 실패 팝업이 감지되어 돌아가기 버튼을 누릅니다.')
            self.status.stats.challenges_failed += 1
        elif reason == 'challenge_result':
            logger.info('승급 도전 성공 팝업을 닫습니다.')
        else:
            logger.info('안내/레벨업 팝업을 닫습니다.')
        self._tap(frame, observation.confirm_button_pos or self._point('modal_close'))
        following = yield from self._wait_for_states(BACK_FROM_A_POPUP, self.config['bag_transition_timeout_sec'])
        if reason == 'challenge_failed':
            self.policy.mark_challenge_failed(self.clock.now(), self.config['challenge_backoff_sec'])
            if self.config['challenge_retry_upgrade_count'] == 0:
                logger.info('도전 재시도 업그레이드 사이클이 0회로 설정되어 이후 자동 도전하기를 재시도하지 않습니다.')
            else:
                logger.info('업그레이드 사이클 %d회 완료 전까지 자동 도전하기를 보류합니다.',
                            self.config['challenge_retry_upgrade_count'])
        elif reason == 'challenge_result':
            self.policy.clear_challenge_backoff()
        return following

    def _open_upgrade(self, observation, frame, reason):
        if reason == 'upgrade_new_badge':
            self.policy.mark_upgrade_new_checked()
            logger.info('새 업그레이드 표시(N)가 감지되어 작업 전 업그레이드 창 진입을 시도합니다.')
        else:
            logger.info('업그레이드 가능 화살표가 감지되어 업그레이드 창을 엽니다.')
        self._tap(frame, observation.upgrade_button_pos or self._point('upgrade_icon'))
        return (yield from self._after_a_tap(AFTER_THE_ANVIL_TAP))

    def _complete_upgrade_cycle(self):
        """A look at a main screen ends a visit in which at least one upgrade was made (EAB)."""
        if self._upgrades_in_cycle <= 0:
            return
        self._upgrades_in_cycle = 0
        if self.policy.record_upgrade_cycle_completed():
            logger.info('업그레이드 사이클 %d회가 완료되어 자동 도전하기를 다시 활성화합니다.',
                        self.config['challenge_retry_upgrade_count'])

    def _close_upgrade_and_backoff(self):
        self._tap(self._last, self._point('upgrade_close'))
        following = yield from self._wait_for_states(MAIN_STATES, self.config['bag_transition_timeout_sec'])
        self.policy.mark_upgrade_unavailable()
        self._complete_upgrade_cycle()
        if self.config['upgrade_retry_sell_count'] == 0:
            logger.info('업그레이드 재시도 판매 횟수가 0회로 설정되어 이후 자동 업그레이드를 재시도하지 않습니다.')
        else:
            logger.info('장비 일괄 판매 %d회 완료 후 업그레이드를 다시 확인합니다.', self.config['upgrade_retry_sell_count'])
        return following

    def _perform_upgrade(self, observation, frame):
        """The leftmost card, as often as it takes, at the most EAB's number per visit. A tap counts as an upgrade
        only when its card's change is still there a second after it was first seen (EAB v1.8.12: a change seen
        once was counted, and a cost in red closed the drawer). A tap with no lasting change closes the drawer at
        EAB's deadline, and so does the end of the visit."""
        current = observation
        for _ in range(self.config['max_upgrades_per_visit']):
            before = self.perception.first_upgrade_card(self._last.image)
            self._tap(frame, current.confirm_button_pos or self._point('upgrade_first_button'))
            deadline = self.clock.now() + self.config['upgrade_effect_timeout_sec']
            confirm_at = None                 # when a change first seen may count: a second after it was first seen
            while True:
                latest, latest_frame = self._look()
                state = latest.screen_state
                now = self.clock.now()
                if state is ScreenState.UPGRADE_OPEN:
                    changed = self.perception.card_changed(before, self.perception.first_upgrade_card(latest_frame.image))
                    if not changed:
                        confirm_at = None
                    elif confirm_at is None:
                        confirm_at = now + UPGRADE_SETTLE
                    elif now >= confirm_at:
                        self.status.stats.upgrades_completed += 1
                        self._upgrades_in_cycle += 1
                        logger.info('업그레이드 1회를 완료했습니다. (누적 %d회)', self.status.stats.upgrades_completed)
                        current, frame = latest, latest_frame
                        break
                elif state is ScreenState.UNKNOWN:
                    confirm_at = None         # what came over the drawer tells nothing: the change must show itself again
                else:
                    # a popup, or the main screen: the loop's to deal with, and nothing is counted for it
                    if state in MAIN_STATES:
                        self._complete_upgrade_cycle()
                    return latest, latest_frame
                # A change first seen near the deadline still needs its full second to settle (EAB).
                if confirm_at is not None:
                    yield
                    self._sleep(confirm_at - now)
                elif now >= deadline:
                    if state is not ScreenState.UPGRADE_OPEN:
                        return latest, latest_frame
                    logger.info('업그레이드 카드 변화가 유지되지 않아 창을 닫습니다.')
                    return (yield from self._close_upgrade_and_backoff())
                else:
                    yield
                    self._sleep(min(self.timings.poll, deadline - now))
        return (yield from self._close_upgrade_and_backoff())

    def _open_challenge(self, observation, frame):
        logger.info('도전하기 버튼(초록불 4개)이 활성화되어 도전하기 팝업을 엽니다.')
        self._tap(frame, observation.challenge_button_pos or self._point('challenge_top_button'))
        following = yield from self._wait_for_states(AFTER_THE_CHALLENGE_TAP, self.config['bag_transition_timeout_sec'])
        if following[0].screen_state not in AFTER_THE_CHALLENGE_TAP:
            self.policy.mark_challenge_backoff(self.clock.now(), self.config['challenge_backoff_sec'])
            yield
            self._sleep(self.timings.poll)
        return following

    def _start_challenge(self, observation, frame):
        """The popup's own button, and only with its four lights on. A challenge that does not begin is not pressed
        again at once (EAB's wait)."""
        popup_ready = bool(observation.details.get('popup_challenge_ready', observation.challenge_ready))
        backoff = self.config['challenge_backoff_sec']
        if not popup_ready:
            logger.info('도전하기 팝업의 초록불 4개가 확인되지 않아 팝업을 닫습니다.')
            self._tap(frame, observation.confirm_button_pos or self._point('modal_close'))
            following = yield from self._wait_for_states(MAIN_STATES, self.config['bag_transition_timeout_sec'])
            self.policy.mark_challenge_backoff(self.clock.now(), backoff)
            return following

        logger.info('도전하기 팝업에서 하단 도전하기 버튼(초록불 4개 확인)을 클릭합니다.')
        self._tap(frame, observation.confirm_button_pos or self._point('challenge_popup_button'))
        started_at = self.clock.now()
        deadline = started_at + self.config['challenge_start_timeout_sec']
        saw_leave = False
        while True:
            latest, latest_frame = self._look()
            state = latest.screen_state
            if state is not ScreenState.CHALLENGE_OPEN:
                saw_leave = True
            if state in CHALLENGE_BEGUN:
                self.status.stats.challenges_started += 1
                self.policy.mark_challenge_backoff(self.clock.now(), backoff)
                if state is ScreenState.CHALLENGE_RUNNING:
                    logger.info('도전하기가 시작되었습니다. 완료될 때까지 대기합니다.')
                else:
                    logger.info('도전하기 진입 요청을 완료했습니다. (누적 %d회)', self.status.stats.challenges_started)
                return latest, latest_frame
            now = self.clock.now()
            if not saw_leave and (now - started_at) >= self.config['bag_transition_timeout_sec']:
                break
            if now >= deadline:
                if saw_leave:
                    self.status.stats.challenges_started += 1
                    self.policy.mark_challenge_backoff(now, backoff)
                    logger.info('도전하기 시작 후 화면 전환을 계속 확인합니다.')
                    return None
                break
            yield
            self._sleep(min(self.timings.poll, max(0.0, deadline - now)))

        logger.info('도전하기 버튼 클릭 후 화면 전환이 확인되지 않아 팝업을 닫습니다.')
        self._tap(self._last, self._point('modal_close'))
        following = yield from self._wait_for_states(MAIN_STATES, self.config['bag_transition_timeout_sec'])
        self.policy.mark_challenge_backoff(self.clock.now(), backoff)
        return following

    def _claim_mission_due(self, observation, now) -> bool:
        """EAB _should_claim_mission_now: a claim is owed (after a sale or a fever) and the screen is a main one; not
        when the fever could be used instead."""
        if not self._mission_claim_pending or self.config['mission_tap_count'] <= 0:
            return False
        if observation.screen_state not in (ScreenState.MAIN_ACTIVE, ScreenState.MAIN_RESTING):
            return False
        fever_imminent = (self.settings.auto_fever and observation.fever_ready
                          and not self.policy.is_fever_in_backoff(now))
        return not fever_imminent

    def _claim_mission(self):
        """EAB _handle_claim_mission: the top-right mission box, EAB's number of taps, on the frame that showed the
        main screen (EAB does not look between the taps either)."""
        self._mission_claim_pending = False
        count = self.config['mission_tap_count']
        for index in range(count):
            self._tap(self._last, self._point('mission_box'), self.timings.mission_tap_delay)
            if index + 1 < count:
                yield
                self._sleep(self.config['mission_tap_interval_sec'])
        self.status.stats.mission_claims += 1
        logger.info('우상단 미션 박스를 %d회 클릭했습니다.', count)
