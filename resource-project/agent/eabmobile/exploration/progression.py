"""The exploration's node stage: EAB NodeProgressionBot (src/chaos/exploration.py) as a flow.

From the map the bot chooses a node (the first kind of the layout's priority that is reachable and holds no
forbidden item), enters it, and handles what is inside one verified job at a time: a battle (auto is switched on
at most once, and only when the portraits show it is off), a rest (a rank-up, then leave), a supply (claim the
loot, leave, confirm leaving the rest), a shop (the one purchase of a run, Future Investment, then leave), or an
event (a bounded flow of its own over the observed screens). After the last boss the expedition summary is read
(bosses 0-3, by OCR) and closed; three bosses make the round a clear.

Every input is preceded by a fresh look at the screen, and a screen that changed in between is not tapped: the
control is looked up again (guarded taps, up to three looks). A warning is always cancelled, never confirmed,
unless the bot's own previous input is what the confirmation belongs to (a story skip, a hero reward skipped, a
shop or supply exit). The event handlers are in events.py.
"""
import logging
import random

from ..errors import EabError, Reason
from ..journal import TxStatus
from .errors import RecognitionPending, RecognitionTimeout
from .events import EVENT_FOLLOWUPS, EVENT_STATES, POPUP_FOLLOWUPS, REWARD_POPUPS, STORY_FOLLOWUPS, TERMINALS, EventHandlers
from .flow import POLL
from .recruitment import PartyRecruitment

logger = logging.getLogger('eabmobile.exploration')

NONCOMBAT = ('rest', 'supply', 'shop', 'event')
UNSUPPORTED_LABEL = {'elite': '정예 전투', 'shop': '상점', 'supply': '보급', 'event': '랜덤 이벤트', 'boss': '보스'}


def exploration_screen(see, party, frame):
    """Where in the exploration a screen is when nothing has been done yet: ('nodes', kind) for a screen the node
    observer names (the start screen too), ('resume_node', kind) for a noncombat node that its symbols and button
    layout vouch for, ('recruitment',) for a screen of the recruitment's own; None away from the exploration.
    `see` is the node observer, `party` the recruitment observer. The run's first look (ExplorationRunner._stages).
    (From v0.2.1 to v0.2.12 the walk in from the lobby asked the same question first, so that it never tapped
    inside the exploration.)"""
    kind = see.classify(frame)
    if kind:
        return ('nodes', kind)
    candidate = see.noncombat_kind(frame)
    if candidate in NONCOMBAT and isinstance(see.noncombat_controls(frame, candidate), dict):
        return ('resume_node', candidate)
    return ('recruitment',) if PartyRecruitment.entry_of(party, frame) else None


class NodeProgression(EventHandlers):
    """`runner` supplies the device, the clock, the perception (EAB NodeObserver's methods) and node_config (EAB
    node_layout.json); `recruit` is the party (its observer's completion marks); `settings` the run's choices."""

    def __init__(self, runner, recruit, settings, rng=None):
        self.r, self.see, self.recruit = runner, runner.perception, recruit
        self.config = runner.node_config
        self.rank_priority = settings.rank_priority()
        self.buy_investment = settings.buy_investment
        self.hero_names = {hero['id']: hero['name'] for hero in recruit.see.heroes}
        self.rng = rng or random.Random()   # EAB's random.choice; a seeded one makes a replay the same
        self.event_context = False
        self._event_intro_pending = False
        self.auto_verified = False
        self.auto_tapped = False
        self.current_node_kind = None
        self._verified_noncombat_node = None
        self.pending_event_id = None
        self.rejected_event_choices = set()
        self._last_event_choice_bounds = None
        self._story_skip_confirmation_pending = False
        self._shop_exit_confirmation_pending = False
        self._supply_exit_confirmation_pending = False
        self._recruit_skip_confirmation_pending = False
        self.status, self.reason = 'running', ''
        self._counted = runner.status.stats.nodes   # the node counter as last reported (a round's flows are made anew)

    @property
    def stats(self):
        return self.r.status.stats

    def _capture(self):
        return self.r._capture_image()

    def _report_node(self):
        """One line once a node is done (the counter moved): where its time went, for the user's device to show
        whether its reading or its waiting is what is slow (v0.2.9)."""
        if self.stats.nodes != self._counted:
            self._counted = self.stats.nodes
            logger.info('노드 %d 처리: %s', self.stats.nodes, self.r.account(reset=True))

    # ---- what the screen is ----------------------------------------------------------------------------------
    def classify(self, screen):
        """EAB _classify_observed: the observer's kind of screen, with the labels that depend on where the bot is
        (an event, a node it verified, a confirmation its own input is waiting for)."""
        if screen is None:
            return None
        see = self.see
        if self.event_context:
            cards = see.event_hero_candidates(screen)
            if isinstance(cards, list) and cards:
                return 'event_hero_menu'
        state = see.classify(screen)
        expected = self._verified_noncombat_node
        if (expected in NONCOMBAT and state in NONCOMBAT + ('unknown_event',)
                and ('event' if state == 'unknown_event' else state) != expected):
            return None
        if state is None:
            scene = self.noncombat_scene(screen)
            if scene:
                state = scene['state']
        if (self._story_skip_confirmation_pending and state in ('story_confirm', 'event_warning')
                and see.find(screen, 'story_confirm') and see.find(screen, 'story_cancel')):
            return 'story_confirm'
        if self._shop_exit_confirmation_pending and see.find(screen, 'story_confirm') and see.find(screen, 'story_cancel'):
            return 'shop_exit_confirm'
        if self._shop_exit_confirmation_pending and isinstance(see.recruit_skip_buttons(screen), dict):
            return 'shop_exit_confirm'
        if self._supply_exit_confirmation_pending and isinstance(see.recruit_skip_buttons(screen), dict):
            return 'unclaimed_reward'
        if state == 'event':
            known = see.known_event(screen)
            if known:
                self.pending_event_id = known
        if state is not None:
            if state in EVENT_FOLLOWUPS:
                self._event_intro_pending = False
            return state
        if self.event_context:
            if see.event_cards(screen):
                self._event_intro_pending = False
                return 'event' if self.pending_event_id or see.known_event_candidates(screen) else 'unknown_event'
            if see.find(screen, 'event_advance'):
                self._event_intro_pending = False
                return 'unknown_event_result'
            if self._event_intro_pending and see.event_intro_panel(screen):
                return 'event_intro'
        return None

    def noncombat_scene(self, screen):
        """The controls of the node the bot verified it is in, read from the scene's symbols and layout."""
        kind = self._verified_noncombat_node
        if kind not in NONCOMBAT:
            return None
        scene = self.see.noncombat_controls(screen, kind)
        return scene if isinstance(scene, dict) else None

    def find_control(self, screen, marker):
        """Where a control is now. The generic confirm and cancel frames name themselves only while the bot waits
        for the confirmation of its own shop or supply exit; a node's own controls come from its scene."""
        see = self.see
        if (marker in ('story_confirm', 'story_cancel')
                and (self._shop_exit_confirmation_pending or self._supply_exit_confirmation_pending)):
            existing = see.find(screen, marker)
            if existing:
                return existing
            buttons = see.recruit_skip_buttons(screen)
            if isinstance(buttons, dict):
                return buttons['confirm' if marker == 'story_confirm' else 'cancel']
        if marker in ('detail_rest', 'rest_done', 'supply_loot', 'supply_done', 'leave', 'shop_exit'):
            scene = self.noncombat_scene(screen)
            if scene and marker in scene['controls']:
                return scene['controls'][marker]
        return see.find(screen, marker)

    # ---- the primitives every state uses ----------------------------------------------------------------------
    def _wait(self, phase, predicate):
        """EAB NodeProgressionBot._wait: the base wait, up to `recognition_attempts` times with no input in between.
        A stable `map` outcome (also as the follow-up of a closed popup) forgets the verified node."""
        config = self.config
        attempts = config.get('recognition_attempts', 3)
        for attempt in range(1, attempts + 1):
            try:
                result = yield from self.r._wait(f'{phase} ({attempt}/{attempts})', predicate, config)
                if isinstance(result, tuple) and result and isinstance(result[0], str):
                    if result[0] == 'map' or (result[0] in ('closed', 'followup') and len(result) == 2 and result[1] == 'map'):
                        self._verified_noncombat_node = None
                return result
            except RecognitionTimeout:
                if attempt == attempts:
                    raise
                logger.warning('%s: 화면 인식 재시도 %d/%d (입력 없음)', phase, attempt + 1, attempts)
                self.r._sleep(config.get('recognition_retry_seconds', 1))

    def _tap(self, bounds, *, again=None):
        if again is None:
            yield from self.r._tap(bounds, self.config)
        else:
            yield from self.r._tap(bounds, self.config, again=again)

    def _state(self, phase, allowed):
        """The next screen in `allowed`. A recognition retry never replays a previous screen's coordinates."""
        state = (yield from self._wait(phase, lambda screen: (kind,) if (kind := self.classify(screen)) in allowed else None))[0]
        if state == 'map':
            self._verified_noncombat_node = None
        return state

    def _guarded_tap(self, phase, state, marker, *, exiting=False, followups=None, defer_markers=(), watch=True):
        """Tap `marker` on the screen `state`, once the screen has been seen to be exactly that with the control at
        the same place twice, and no forbidden item on it (a forbidden item stops everything unless the tap is the
        way out). A screen that turned into a follow-up, or still shows a deferred marker, is left to the loop.
        Returns None after a tap, else the follow-up state."""
        see = self.see

        def ready(screen):
            kind = self.classify(screen)
            if followups and kind in followups:
                return ('followup', kind)
            if kind != state:
                return None
            if any(see.find(screen, name) for name in defer_markers):
                return ('followup', kind)
            blocked = see.forbidden(screen)
            if blocked and not exiting:
                raise EabError(Reason.ERR_RECOGNITION, '금지 항목이 발견되어 입력을 중지했습니다.')
            return self.find_control(screen, marker)
        for _ in range(self.config.get('recognition_attempts', 3)):
            bounds = yield from self._wait(phase, ready)
            if ready(self._capture()) == bounds:
                if bounds[0] == 'followup':
                    if bounds[1] == state:
                        logger.info('%s: 남은 보상 확인 — 계속 탐사 입력 보류, 보상 재검사', phase)
                    else:
                        logger.info('%s: 닫기 전 화면 전환 확인 (%s → %s), 새 화면 처리', phase, state, bounds[1])
                    return bounds[1]
                if watch and followups is None:
                    yield from self._tap(bounds, again=lambda s, b=bounds: ready(s) == b)
                else:
                    yield from self._tap(bounds)
                return None
            self.r._guard()
            logger.warning('%s: 클릭 직전 화면 변경, 입력 없이 재확인', phase)
        if followups:
            # The last look before an input may already show the destination: let it settle.
            return (yield from self._state(phase + ' 입력 취소 후 후속 화면 확인', followups))
        raise RecognitionTimeout('클릭 직전 화면 변경이 반복되어 중지했습니다.')

    def _dismiss_popup(self, phase, state, marker, allowed, max_retries=2, wait_seconds=3, after_input=None):
        """Close the popup `state` with `marker` and wait for one of `allowed`. Only a freshly recognized close
        control is ever retried (at most `max_retries` times, `wait_seconds` apart), never a previous click."""
        clock = self.r.clock
        allowed = allowed - {state}
        next_state = yield from self._guarded_tap(phase, state, marker, exiting=True, followups=allowed)
        if next_state in allowed:
            return next_state
        if after_input:
            after_input()
        sent_at = clock.now()
        retries = changed_before_retry = 0

        def outcome(screen):
            kind = self.classify(screen)
            if kind in allowed:
                return ('closed', kind)
            if kind == state and retries < max_retries and clock.now() - sent_at >= wait_seconds:
                bounds = self.find_control(screen, marker)
                if bounds:
                    return ('retry', bounds)
            return None

        while True:
            try:
                action, value = yield from self._wait(phase + ' 후속 화면 확인', outcome)
            except RecognitionTimeout as exc:
                screen = self._capture()
                observed = self.classify(screen)
                if observed in allowed:
                    logger.info('%s: 시간 초과 직후 기대 화면 확인 (%s), 안정화 확인 진행', phase, observed)
                    return (yield from self._state(phase + ' 시간 초과 후 화면 확인', allowed))
                logger.warning('%s: 후속 화면 확인 실패, 현재 화면=%s, 기대 화면=%s', phase, observed or '미인식', ', '.join(sorted(allowed)))
                if observed == state and self.find_control(screen, marker):
                    raise RecognitionTimeout(f'{phase}: 닫기 입력 후에도 결과창이 남아 있습니다.') from exc
                raise
            if action == 'closed':
                return value
            # A transition can start after stable retry frames: the source screen and its control are looked at
            # again right before any input.
            screen = self._capture()
            if self.classify(screen) != state or self.find_control(screen, marker) != value:
                changed_before_retry += 1
                if changed_before_retry >= max_retries + 1:
                    return (yield from self._state(phase + ' 재입력 취소 후 화면 확인', allowed))
                continue
            retries += 1
            logger.warning('%s: 결과창과 닫기 버튼 재확인, 닫기 재입력 %d/%d', phase, retries, max_retries)
            yield from self._tap(value)
            if after_input:
                after_input()
            sent_at = clock.now()

    def _tap_with_verify(self, bounds, phase, predicate, max_retries=3, wait_seconds=1.2, expected_state=None, again=None):
        """Tap once on a verified screen and wait until `predicate(after, before)` says it took."""
        before = self._capture()
        state = self.classify(before)
        if state is None or (expected_state is not None and state != expected_state):
            raise RecognitionTimeout(f'{phase}: 입력 전 화면 미확인')
        yield from self._tap(bounds, again=again)

        def confirmed(after):
            if self.classify(after) is None:
                return None
            ok, result = predicate(after, before)
            return (result,) if ok else None
        return (yield from self._wait(phase, confirmed))[0]

    def story(self, state):
        """Skip a story: each skip tap arms the permission to confirm it; a confirm screen with no skip of the
        bot's own behind it is left alone."""
        try:
            if state == 'story_confirm' and not self._story_skip_confirmation_pending:
                raise RecognitionTimeout('스토리 스킵 입력 이력이 없어 확인 입력을 보류합니다.')
            allowed = set(STORY_FOLLOWUPS)
            verified_node = self._verified_noncombat_node
            if verified_node in ('rest', 'supply', 'shop'):
                allowed.add(verified_node)
            if self.event_context:
                allowed |= EVENT_FOLLOWUPS - {'story_confirm', 'event_warning', 'unclaimed_reward', 'battle_unclaimed_reward'}
            wait_seconds = self.config.get('story_retry_seconds', 3)
            if state == 'story':
                self._story_skip_confirmation_pending = False

                def skipped():
                    self._story_skip_confirmation_pending = True
                state = yield from self._dismiss_popup('스토리 건너뛰기', 'story', 'skip', allowed | {'story_confirm'},
                                                       after_input=skipped, wait_seconds=wait_seconds)
                if state != 'story_confirm':
                    return state
            return (yield from self._dismiss_popup('스토리 건너뛰기 확인', 'story_confirm', 'story_confirm', allowed, wait_seconds=wait_seconds))
        finally:
            self._story_skip_confirmation_pending = False

    def settle_reward_popups(self, state, allowed):
        """Close up to three result popups in a row; a fourth means the popups repeat and nothing more is tapped."""
        for _ in range(3):
            if state not in REWARD_POPUPS:
                return state
            state = yield from self._dismiss_popup('획득 결과 닫기', state, REWARD_POPUPS[state], allowed | set(REWARD_POPUPS))
        if state in REWARD_POPUPS:
            raise RecognitionTimeout('획득 결과창 반복 — 추가 입력 없이 중지')
        return state

    # ---- battle ----------------------------------------------------------------------------------------------
    def battle(self):
        """Wait for the battle to end by itself. Auto is switched on when nothing has progressed for
        `initial_stall_seconds` and the portraits show no auto controls; if that tap took no notice (no progress and
        still no auto controls for `retap_after` seconds), it is retried up to `retaps` times more (3 in all,
        v0.2.23). Once auto controls appear on the portraits, auto is never tapped again. `battle_stall_seconds`
        without progress, or `battle_timeout_seconds` in all, end the run."""
        self.stats.phase = '전투 진행 확인'
        clock, config, see = self.r.clock, self.config, self.see
        start = last_progress = clock.now()
        reference = None
        progress_hits = 0
        auto_taps = 0
        auto_tapped_at = None
        auto_on_seen = False
        while clock.now() - start < config['battle_timeout_seconds']:
            screen = self._capture()
            state = self.classify(screen)
            if state == 'defeat':
                self.stats.outcome = 'defeat'
                return None
            if state == 'expedition_summary':
                # The final boss can skip the ordinary victory and reward pages entirely.
                if see.summary_boss_count(screen) == 3:
                    self.stats.outcome = 'victory'
                return None
            if self.event_context and state in ('event', 'unknown_event'):
                # An event battle can return straight to another choice page: the event flow looks again.
                logger.info('이벤트 전투 후 선택 화면 복귀: %s', state)
                return None
            if state in ('event_hero_menu', 'victory', 'battle_rank_complete', 'levelup', 'event_loot_popup', 'rank_result', 'rank_reward',
                         'rank_menu', 'recruit_reward', 'loot', 'event_result', 'unknown_event_result', 'map'):
                self.auto_verified = self.stats.auto_verified = True
                return None
            if state in ('story', 'story_confirm'):
                next_state = yield from self.story(state)
                if next_state != 'battle':
                    return next_state   # reward, terminal and setup screens belong to the dispatcher
                last_progress = clock.now()
                reference = None
                continue
            now = clock.now()
            if state == 'battle':
                signature = see.progress_signature(screen)
                if reference is None:
                    reference = signature
                    last_progress = now
                elif float(abs(reference - signature).mean()) > config['progress_difference']:
                    reference = signature
                    last_progress = now
                    progress_hits += 1
                    if progress_hits >= 2:
                        self.auto_verified = self.stats.auto_verified = True
                if auto_taps > 0 and not self.auto_verified and not auto_on_seen and see.find(screen, 'auto_controls'):
                    auto_on_seen = True
                    self.stats.phase = '자동 전투 진행 신호 대기'
                first_due = not self.auto_verified and not self.auto_tapped and now - last_progress >= config['initial_stall_seconds']
                retry_due = (not self.auto_verified and 0 < auto_taps < 1 + self.r.timings.retaps and not auto_on_seen
                             and now - auto_tapped_at >= self.r.timings.retap_after
                             and now - last_progress >= self.r.timings.retap_after)
                if first_due or retry_due:
                    # The portrait controls are a second protection against switching an active auto off.
                    if not see.find(screen, 'auto_controls'):
                        if first_due:
                            # For the log (v0.2.9): when the screen stood still on this device, and how long was waited.
                            logger.info('첫 전투: 전투 시작 %.1f초 뒤부터 화면 변화가 없어 %d초 더 기다린 뒤 자동 전투를 켭니다',
                                        last_progress - start, int(now - last_progress))
                        else:
                            logger.warning('첫 전투: 자동 전투 표시가 보이지 않아 다시 누릅니다 (%d/%d)',
                                           auto_taps, self.r.timings.retaps)
                        yield from self._guarded_tap('첫 전투 정체: 자동 전투 한 번 켜기', 'battle', 'auto', watch=False)
                        self.auto_tapped = True
                        auto_taps += 1
                        auto_tapped_at = last_progress = clock.now()
                    else:
                        auto_on_seen = True
                        self.stats.phase = '자동 전투 진행 신호 대기'
                if now - last_progress >= config['battle_stall_seconds']:
                    raise EabError(Reason.ERR_RECOGNITION, '전투 진행 신호 없음 — 자동 전투를 다시 누르지 않고 중지합니다.')
            else:
                # Loading screens and cutscenes never trigger the first auto toggle.
                reference = None
                last_progress = now
            yield POLL
            self.r._sleep(2)
        raise EabError(Reason.ERR_RECOGNITION, '전투 제한 시간 초과')

    # ---- rank-up ---------------------------------------------------------------------------------------------
    def rank_target(self, screen):
        """The first hero of the rank priority that is below rank 5, as (hero, rank, bounds). A hero whose rank
        cannot be read counts as MAX when a lower-priority hero is below 5, else the reading is pending."""
        see = self.see
        if see.classify(screen) != 'rank_menu':
            return None
        if see.forbidden(screen):
            raise EabError(Reason.ERR_RECOGNITION, '랭크업 화면에서 금지 항목 발견')
        for index, target in enumerate(self.rank_priority):
            rank = see.rank(screen, target)
            if rank is None:
                sub_rank = None
                for next_target in self.rank_priority[index + 1:]:
                    try:
                        value = see.rank(screen, next_target)
                        if value is not None and value < 5:
                            sub_rank = value
                            break
                    except Exception:  # noqa: BLE001 - another hero's unreadable rank is not this one's answer
                        pass
                if sub_rank is not None:
                    name = self.hero_names.get(target, target)
                    logger.info('%s 랭크 판독 불가 — %s 5랭크(MAX)로 판단하여 다음 우선순위 영웅으로 전환합니다.', name, name)
                    rank = 5
                else:
                    raise RecognitionPending(f'{self.hero_names.get(target, target)} 랭크를 확실하게 읽지 못했습니다.')
            if rank < 5:
                bounds = see.find(screen, target)
                return (target, rank, *bounds) if bounds else None
        last_hero = self.rank_priority[-1] if self.rank_priority else '영웅'
        raise EabError(Reason.ERR_RECOGNITION, f'{self.hero_names.get(last_hero, last_hero)} 랭크업 가능 여부를 확인하지 못했습니다.')

    def rankup(self):
        """Rank up the hero the priority names: tap the row, see its gold outline and the active button, tap
        the button, close the result."""
        for _ in range(self.config.get('recognition_attempts', 3)):
            target = yield from self._wait('우선순위 랭크 확인', self.rank_target)
            try:
                if self.rank_target(self._capture()) == target:
                    break
            except RecognitionPending as exc:
                logger.info('아직 확정되지 않은 관찰 (우선순위 랭크 확인): %s', exc)
                self.r._guard()
                continue
            raise EabError(Reason.ERR_RECOGNITION, '랭크업 대상이 변경됐습니다.')
        else:
            raise RecognitionTimeout('우선순위 랭크 확인: 클릭 직전 판독 보류가 반복되어 중지했습니다.')
        hero, old_rank, *bounds = target
        see = self.see
        yield from self._tap(bounds, again=lambda s, h=hero, b=tuple(bounds): (
            see.classify(s) == 'rank_menu' and not see.forbidden(s)
            and not see.rank_hero_selected(s, h) and see.find(s, h) == b))

        def selected(screen):
            if see.classify(screen) != 'rank_menu':
                return None
            if see.forbidden(screen):
                raise EabError(Reason.ERR_RECOGNITION, '금지 항목 발견')
            return see.find(screen, 'rank_button') if see.rank_hero_selected(screen, hero) else None
        button = yield from self._wait('선택 영웅과 랭크업 버튼 확인', selected)
        if selected(self._capture()) != button:
            raise EabError(Reason.ERR_RECOGNITION, '랭크업 선택 상태 변경')
        yield from self._tap(button)
        state = yield from self._state('랭크업 결과 대기', {'rank_result', 'battle_rank_complete'})
        if state == 'battle_rank_complete':
            return state
        # The result is told by the shared rank marks and arrow, whatever the hero's art and rank digits.
        return (yield from self._dismiss_popup('랭크업 결과 닫기', 'rank_result', 'rank_close', EVENT_FOLLOWUPS | {'rest'}))

    # ---- rest, loot, supply -----------------------------------------------------------------------------------
    def rest(self):
        """A rest node: the rank-up option unless the rest is used up, then leave."""
        screen = self._capture()
        if not self.find_control(screen, 'rest_done'):
            yield from self._guarded_tap('휴식: 랭크업 선택', 'rest', 'detail_rest')
            yield from self._state('랭크업 영웅 목록 대기', {'rank_menu'})
            state = yield from self.rankup()
            state = yield from self.settle_reward_popups(state, {'rest', 'map'})
            state = yield from self._state('휴식 랭크업 결과 닫힘 및 복귀 확인', {'rest', 'map'})
            if state == 'map':
                self.stats.nodes += 1
                return

            def used_up(s):
                if self.classify(s) != 'rest':
                    return None
                if self.find_control(s, 'rest_done'):
                    return self.find_control(s, 'leave')
                return None
            yield from self._wait('휴식 랭크업 비활성화(완료표시) 및 떠나기 확인', used_up)
        else:
            yield from self._wait('휴식 떠나기 확인', lambda s: self.find_control(s, 'leave') if self.classify(s) == 'rest' else None)
        yield from self._guarded_tap('휴식 떠나기', 'rest', 'leave', exiting=True)
        yield from self._state('휴식 후 지도 복귀', {'map'})
        self.stats.nodes += 1

    def loot(self):
        """Claim the left-most loot card that holds no forbidden item."""
        see = self.see

        def choice(screen):
            if see.classify(screen) != 'loot':
                return None
            allowed = see.loot_choices(screen)
            if not allowed:
                raise EabError(Reason.ERR_RECOGNITION, '모든 전리품이 금지 항목입니다. 선택 없이 중지합니다.')
            return allowed[0]
        for _ in range(self.config.get('recognition_attempts', 3)):
            target = yield from self._wait('금지 전리품 제외 후 선택', choice)
            screen = self._capture()
            try:
                if choice(screen) == target:
                    break
            except RecognitionPending as exc:
                logger.info('아직 확정되지 않은 관찰 (전리품 선택 확인): %s', exc)
                self.r._guard()
                continue
            raise EabError(Reason.ERR_RECOGNITION, '전리품 후보가 변경됐습니다.')
        else:
            raise RecognitionTimeout('전리품 선택 확인: 클릭 직전 판독 보류가 반복되어 중지했습니다.')
        if see.selected_loot(screen) != target:
            yield from self._tap(target, again=lambda s, t=target: (
                see.classify(s) == 'loot' and t in see.loot_choices(s) and see.selected_loot(s) != t))

        def confirmed(screen):
            if see.classify(screen) != 'loot':
                return None
            allowed = see.loot_choices(screen)
            if target not in allowed:
                raise EabError(Reason.ERR_RECOGNITION, '선택 전리품이 금지 항목으로 확인됐습니다.')
            if see.selected_loot(screen) != target:
                return None
            return see.find(screen, 'loot_button')
        for _ in range(self.config.get('recognition_attempts', 3)):
            button = yield from self._wait('허용 전리품 선택 상태 확인', confirmed)
            try:
                if confirmed(self._capture()) == button:
                    break
            except RecognitionPending as exc:
                logger.info('아직 확정되지 않은 관찰 (전리품 수령 확인): %s', exc)
                self.r._guard()
                continue
            raise EabError(Reason.ERR_RECOGNITION, '전리품 확정 직전 화면 변경')
        else:
            raise RecognitionTimeout('전리품 수령 확인: 클릭 직전 판독 보류가 반복되어 중지했습니다.')
        yield from self._tap(button, again=lambda s, b=button: confirmed(s) == b)

        def after_claim(frame):
            state = self.classify(frame)
            if state == 'loot' and see.selected_loot(frame) is not None:
                return None   # a card still selected has not acknowledged the claim
            return (state,) if state in ({'supply', 'victory'} | EVENT_FOLLOWUPS) else None
        return (yield from self._wait('전리품 수령 후 다음 화면 확인', after_claim))[0]

    def supply(self):
        """A supply node: claim the loot (cancelling an unclaimed-loot warning first), then leave and confirm
        leaving the rest behind."""
        screen = self._capture()
        if screen is not None and (self.classify(screen) in ('unclaimed_reward', 'story_confirm') or self.find_control(screen, 'story_confirm')):
            logger.info('보급 노드: 진입 시 미획득 알림 팝업 감지 — 취소 버튼으로 닫고 전리품 획득 시도')
            cancel = self.find_control(screen, 'story_cancel')
            if not cancel:
                buttons = self.see.recruit_skip_buttons(screen)
                cancel = buttons.get('cancel') if isinstance(buttons, dict) else None
            if not cancel:
                raise RecognitionTimeout('보급 경고 취소 버튼 미확인 — 고정 좌표 입력 없이 중지')
            yield from self._tap(cancel, again=lambda s, c=cancel: (
                self.find_control(s, 'story_cancel') == c
                and (self.classify(s) in ('unclaimed_reward', 'story_confirm') or bool(self.find_control(s, 'story_confirm')))))
            self.r._sleep(0.5)
            screen = self._capture()

        loot_button = self.find_control(screen, 'supply_loot') if screen is not None else None
        done_marker = self.find_control(screen, 'supply_done') if screen is not None else None
        if not done_marker or loot_button:

            def find_loot_button(s):
                if self.find_control(s, 'supply_done'):
                    return ('already_done',)
                button = self.find_control(s, 'supply_loot')
                return ('btn', *button) if button else None
            result = yield from self._wait('보급: 전리품 획득 버튼 확인', find_loot_button)
            if result[0] == 'btn':
                target = result[1:]
                verified = self._capture()
                if (self.classify(verified) != 'supply' or self.find_control(verified, 'supply_loot') != target
                        or self.find_control(verified, 'supply_done')):
                    raise RecognitionTimeout('보급 전리품 클릭 직전 화면 변경 — 입력 없이 중지')
                yield from self._tap(target)
                loot_entered = False
                for attempt in range(1, 4):
                    fresh = self._capture()
                    fresh_state = self.classify(fresh)
                    if fresh_state == 'loot':
                        loot_entered = True
                        break
                    # A late transition, or an unrecognized loot page, never replays supply coordinates.
                    if fresh_state != 'supply' or self.find_control(fresh, 'supply_done'):
                        break
                    if attempt < 3:
                        self.r._sleep(3)
                        fresh = self._capture()
                        fresh_state = self.classify(fresh)
                        if fresh_state == 'loot':
                            loot_entered = True
                            break
                        if fresh_state != 'supply' or self.find_control(fresh, 'supply_done'):
                            break
                        retry = self.find_control(fresh, 'supply_loot')
                        verified = self._capture()
                        if (not retry or self.classify(verified) != 'supply' or self.find_control(verified, 'supply_done')
                                or self.find_control(verified, 'supply_loot') != retry):
                            break
                        logger.warning('보급 전리품 획득: 현재 버튼 재확인 후 재입력 %d/2', attempt)
                        yield from self._tap(retry)
                if loot_entered or self.classify(self._capture()) == 'loot':
                    state = 'loot'
                else:
                    state = yield from self._state('보급 전리품 목록 진입 대기', {'loot', 'supply', 'map'} | set(REWARD_POPUPS))
                state = yield from self.settle_reward_popups(state, {'loot', 'supply', 'map'})
                if state == 'map':
                    self.stats.nodes += 1
                    return state
                if state == 'loot':
                    state = yield from self.settle_reward_popups((yield from self.loot()), {'supply', 'map'})
                    if state == 'map':
                        self.stats.nodes += 1
                        return state
                    if state != 'supply':
                        return state

        leave = yield from self._wait('보급 완료 체크 및 떠나기 확인', lambda s: self.find_control(s, 'leave')
                                      if self.classify(s) == 'supply' and self.find_control(s, 'supply_done') else None)
        verified = self._capture()
        if (self.classify(verified) != 'supply' or not self.find_control(verified, 'supply_done')
                or self.find_control(verified, 'leave') != leave):
            raise RecognitionTimeout('보급 떠나기 직전 화면 변경 — 입력 없이 중지')
        self._supply_exit_confirmation_pending = True
        try:
            yield from self._tap(leave, again=lambda s, l=leave: (
                self.classify(s) == 'supply' and bool(self.find_control(s, 'supply_done'))
                and self.find_control(s, 'leave') == l
                and not self.find_control(s, 'unclaimed_dialog') and not self.find_control(s, 'story_confirm')))

            def after_leave(s):
                state = self.classify(s)
                if state in ('map', 'unclaimed_reward', 'story_confirm'):
                    return (state,)
                if self.find_control(s, 'unclaimed_dialog') or self.find_control(s, 'story_confirm'):
                    return ('unclaimed_reward',)
                return None
            state = (yield from self._wait('보급 떠나기 후 결과(지도 또는 미획득 팝업) 확인', after_leave))[0]
            if state == 'unclaimed_reward':
                logger.info('보급 노드: 미획득 전리품 팝업 감지 — 확인 버튼 클릭하여 퇴장 진행')
                confirm = yield from self._wait('미획득 전리품 팝업 확인 버튼', lambda s: self.find_control(s, 'story_confirm'))

                def popup_closed(after, before):
                    return (self.classify(after) == 'map' or not self.find_control(after, 'story_confirm')), None
                yield from self._tap_with_verify(confirm, '미획득 전리품 팝업 확인', popup_closed,
                                                 again=lambda s, c=confirm: self.find_control(s, 'story_confirm') == c)
                yield from self._state('팝업 확인 후 지도 복귀', {'map'})
        finally:
            self._supply_exit_confirmation_pending = False
        self.stats.nodes += 1

    # ---- shop -------------------------------------------------------------------------------------------------
    def shop(self):
        """A shop node: a resumed purchase confirmation is cancelled first, then the one purchase, then leave
        (confirming the exit)."""
        if self.classify(self._capture()) == 'shop_purchase_confirm':
            # A resumed confirmation has no verified originating selection.
            yield from self._dismiss_popup('기존 상점 구매 확인 취소', 'shop_purchase_confirm', 'shop_purchase_cancel', {'shop'})
        if self.buy_investment:
            yield from self.purchase_future_investment()
        yield from self._guarded_tap('상점 나가기', 'shop', 'shop_exit', exiting=True)
        # The generic buttons are believed only after the bot's own verified shop exit input.
        self._shop_exit_confirmation_pending = True
        try:
            state = yield from self._state('상점 퇴장 확인', {'map', 'shop_exit_confirm'})
            if state == 'shop_exit_confirm':
                logger.info('상점 나가기 직후 확인·취소 버튼 확인 — 확인을 눌러 퇴장')
                yield from self.shop_confirm()
            else:
                self.stats.nodes += 1
        finally:
            self._shop_exit_confirmation_pending = False

    def purchase_future_investment(self):
        """The one purchase of a run (EAB _purchase_future_investment), with a journal record: `purchase` is
        written before the tap that confirms it, CONFIRMED once the balance's digits have changed and settled,
        UNCERTAIN when the outcome cannot be read (never tapped again)."""
        see, clock, config = self.see, self.r.clock, self.config
        for _ in range(self.config.get('recognition_attempts', 3)):
            offer = yield from self._wait('미래 투자 상품·가격·재화 확인', see.shop_investment_offer)
            if offer[0] == 'skip':
                logger.info('미래 투자 구매 생략: 미진열·구매 완료·금지·재화 부족')
                return
            before = self._capture()
            try:
                if see.shop_investment_offer(before) == offer:
                    break
            except RecognitionPending as exc:
                logger.info('아직 확정되지 않은 관찰 (미래 투자 선택 확인): %s', exc)
                self.r._guard()
                continue
            raise RecognitionTimeout('미래 투자 선택 직전 상품 또는 재화 변경')
        else:
            raise RecognitionTimeout('미래 투자 선택 확인: 클릭 직전 판독 보류가 반복되어 중지했습니다.')
        currency_before = see.shop_currency_mask(before)
        if currency_before is None:
            raise RecognitionTimeout('구매 전 파편 숫자 표시 미확인 — 구매 입력 없이 중지')
        _, price, balance, x, y, *button = offer
        yield from self._tap(button, again=lambda s, o=offer: (
            self.classify(s) == 'shop' and not see.find(s, 'shop_insufficient_notice')
            and see.shop_investment_offer(s) == o))

        def opened(screen):
            state = self.classify(screen)
            if state == 'shop' and see.find(screen, 'shop_insufficient_notice'):
                return ('insufficient',)
            return ('confirm',) if state == 'shop_purchase_confirm' else None
        if (yield from self._wait('상품 구매 확인 창 또는 재화 부족 안내', opened))[0] == 'insufficient':
            logger.info('미래 투자 구매 생략: 게임의 재화 부족 안내 확인')
            return

        def confirm(screen):
            if self.classify(screen) != 'shop_purchase_confirm':
                return None
            if not see.find(screen, 'shop_investment_confirm_item'):
                return ('cancel', '미래 투자 아이콘 미확인')
            for _, (bx, by, bw, bh) in see.forbidden(screen):
                if 300 <= by + bh / 2 <= 415 and 480 <= bx + bw / 2 <= 800:
                    return ('cancel', '금지 상품 감지')
            rules = config['shop_purchase']
            if see.shop_price_unaffordable(screen, rules['confirm_price_region']):
                return ('cancel', '구매 금액 재화 부족')
            actual = see.shop_number(screen, rules['confirm_price_region'])
            if actual != price:
                return ('cancel', f'구매 금액 변경: {price} → {actual}')
            found = see.find(screen, 'shop_purchase_button')
            return ('confirm', *found) if found else None
        action = yield from self._wait('미래 투자 아이콘·구매 금액 재확인', confirm)
        if confirm(self._capture()) != action:
            raise RecognitionTimeout('구매 확정 직전 화면 변경')
        if action[0] == 'cancel':
            logger.info('미래 투자 구매 취소: %s', action[1])
            yield from self._dismiss_popup('상품 불일치 구매 취소', 'shop_purchase_confirm', 'shop_purchase_cancel', {'shop'})
            return
        last = {'pixels': None, 'state': None, 'digits': None}
        logger.info('미래 투자 구매 확정: 보유 파편 %d, 가격 %d — 구매 후 숫자 표시 변화로 확인', balance, price)
        self.r.open_purchase('future_investment', detail=f'파편 {price}')
        yield from self._tap(action[1:])

        def completed(screen):
            state = self.classify(screen)
            last['state'] = state
            if state in REWARD_POPUPS:
                return ('popup', state)
            if state != 'shop':
                last['digits'] = None
                return None
            if see.find(screen, 'shop_insufficient_notice'):
                return ('insufficient',)
            digits = see.shop_currency_mask(screen)
            if digits is None:
                last['pixels'] = last['digits'] = None
                return None
            last['pixels'] = int((currency_before != digits).sum())
            if not see.shop_currency_changed(currency_before, digits):
                last['digits'] = None
                return None
            if last['digits'] is None or not see.shop_currency_stable(last['digits'], digits):
                last['digits'] = digits.copy()
            return ('done', last['digits'].tobytes())
        try:
            for _ in range(4):
                outcome = yield from self._wait('미래 투자 상점 복귀·숫자 표시 변화 확인', completed)
                if outcome[0] != 'popup':
                    break
                yield from self.settle_reward_popups(outcome[1], {'shop'})
            else:
                raise RecognitionTimeout('구매 후 결과창 반복')
        except RecognitionTimeout as exc:
            self.r.abandon_purchase()
            raise RecognitionTimeout(f'미래 투자 구매 성공 여부 미확인: 숫자 표시 변화 {last["pixels"] if last["pixels"] is not None else "미확인"}픽셀, '
                                     f'화면 {last["state"] or "미인식"} — 구매 재입력 없이 중지') from exc
        if outcome[0] == 'insufficient':
            self.r.reject_purchase()
            logger.info('미래 투자 구매 실패: 재화 부족 안내 — 재클릭 없이 퇴장')
            return
        self.r.confirm_purchase()
        self.stats.shop_purchases += 1
        logger.info('미래 투자 구매 완료: 상점 복귀 및 파편 숫자 표시 변화 안정 확인 (변화 %d픽셀)', last['pixels'])

    def shop_confirm(self):
        yield from self._dismiss_popup('상점 구매 없이 퇴장 확인', 'shop_exit_confirm', 'story_confirm', {'map'})
        self.stats.nodes += 1

    # ---- defeat and the summary -------------------------------------------------------------------------------
    def defeat(self):
        self.stats.outcome = 'defeat'
        yield from self._guarded_tap('패배 결과 정산으로 이동', 'defeat', 'defeat', exiting=True)
        yield from self._state('탐사 정산 화면 대기', {'expedition_summary'})

    def finish_results(self):
        """Read the boss count on the expedition summary (unless the battle was lost), close the summary, and
        name the round: cleared with three bosses, failed otherwise."""
        cleared, bosses = False, None
        if self.stats.outcome != 'defeat':
            bosses = (yield from self._wait('정산 보스 처치 횟수 확인',
                                            lambda frame: (value,) if (value := self.see.summary_boss_count(frame)) is not None else None))[0]
            self.stats.summary_boss_count = bosses
            cleared = bosses == 3
            logger.info('탐사 정산 판정: 보스 처치 %d/3, 완주=%s', bosses, cleared)
            self.stats.outcome = 'victory' if cleared else 'incomplete'
            if not cleared:
                logger.info('탐사 미완주 정산: 보스 처치 %d/3 — 완주 횟수에 포함하지 않습니다.', bosses)
        yield from self._guarded_tap('탐사 정산 닫기', 'expedition_summary', 'summary_close', exiting=True)
        yield from self._state('탐사 초기 화면 복귀', {'exploration_entry'})
        if self.stats.outcome == 'defeat':
            self.status, self.reason = 'round_failed', '패배 결과 처리 및 초기 화면 복귀 완료'
        elif cleared:
            self.status, self.reason = 'round_cleared', '탐사 완료 및 초기 화면 복귀 완료'
        else:
            self.status, self.reason = 'round_failed', f'미완주 정산 처리 및 초기 화면 복귀 완료 (보스 {bosses}/3)'

    # ---- the map ---------------------------------------------------------------------------------------------
    def select_node(self):
        """Choose the node to enter (the same choice twice), tap it, and enter it from its detail pane.
        False when the node is of a kind the port does not handle (the round then stops before entering)."""
        see = self.see

        def choose(screen):
            if see.classify(screen) != 'map':
                return None
            kind, bounds = see.choose_node(screen)
            return (kind, *bounds)
        for _ in range(self.config.get('recognition_attempts', 3)):
            target = yield from self._wait('진입 가능한 노드와 금지 이미지 확인', choose)
            kind = target[0]
            if kind not in self.config['supported_nodes']:
                label = UNSUPPORTED_LABEL.get(kind, kind)
                self.status, self.reason = 'stopped', f'{label} 노드 내부 규칙 미구현 — 진입 전 중지'
                self.stats.phase = '지원 범위 끝'
                return False
            try:
                current = choose(self._capture())
                if not current:
                    self.r._sleep(0.2)
                    current = choose(self._capture())
            except RecognitionPending as exc:
                logger.info('아직 확정되지 않은 관찰 (노드 선택 확인): %s', exc)
                self.r._guard()
                continue
            if not current or current[0] != kind or abs(current[1] - target[1]) > 10 or abs(current[2] - target[2]) > 10:
                raise EabError(Reason.ERR_RECOGNITION, '노드 후보 변경')
            break
        else:
            raise RecognitionTimeout('진입 가능한 노드 확인: 클릭 직전 판독 보류가 반복되어 중지했습니다.')
        self.current_node_kind = kind
        logger.info('차원탐사 선택 노드: %s', kind)
        self.event_context = kind == 'event'
        yield from self._tap(target[1:], again=lambda s, k=kind, t=target: (
            (c := choose(s)) is not None and c[0] == k and abs(c[1] - t[1]) <= 10 and abs(c[2] - t[2]) <= 10))
        yield from self._state('노드 상세 대기', {kind + '_detail'})
        return (yield from self.enter_confirmed_node(kind))

    def enter_confirmed_node(self, kind):
        """The same checked entry for a chosen node and for a detail pane the run resumes on."""
        if kind not in self.config['supported_nodes']:
            raise RecognitionTimeout('지원하지 않는 상세 노드 — 진입 없이 중지')
        self.current_node_kind = kind
        self.event_context = kind == 'event'

        def entry(screen):
            if self.classify(screen) != kind + '_detail':
                return None
            return self.see.find(screen, 'enter_node')
        enter = yield from self._wait('노드 진입 버튼 확인', entry)
        if entry(self._capture()) != enter:
            raise RecognitionTimeout('노드 진입 직전 상세 종류 또는 버튼 위치 변경')
        self._verified_noncombat_node = kind if kind in NONCOMBAT else None
        yield from self._tap(enter, again=lambda s, e=enter: entry(s) == e)
        self._event_intro_pending = kind == 'event'
        target_state = {'battle': 'battle_setup', 'elite': 'battle_setup', 'boss': 'battle_setup', 'rest': 'rest',
                        'supply': 'supply', 'shop': 'shop', 'event': 'event'}[kind]
        allowed = {target_state, 'story', 'story_confirm'}
        if kind == 'event':
            allowed.update(EVENT_FOLLOWUPS - {'map'})
        if kind == 'supply':
            allowed.add('unclaimed_reward')
        yield from self._state('노드 내부 진입 확인', allowed)
        return True

    # ---- the loop --------------------------------------------------------------------------------------------
    def run(self):
        """EAB NodeProgressionBot.run: observe, do one verified job, observe again, until the round ends."""
        self.status, self.reason = 'running', ''
        while True:
            self.r._guard()
            if self.status in ('round_cleared', 'round_failed', 'stopped'):
                break
            self._report_node()
            state = (yield from self._wait('탐사 화면 확인', lambda s: (v,) if (v := self.classify(s)) else None))[0]
            self.stats.phase = state
            if state in EVENT_STATES and (self.event_context or state in (
                    'event', 'unknown_event', 'event_result', 'unknown_event_result', 'event_loot_consume', 'event_warning',
                    'battle_unclaimed_reward', 'rank_reward', 'recruit_reward', 'battle_rank_complete', 'hero_departure')):
                yield from self.event_flow()
                continue
            if state == 'defeat':
                yield from self.defeat()
                continue
            if state == 'expedition_summary':
                yield from self.finish_results()
                break
            if state == 'exploration_entry':
                if self.stats.outcome == 'defeat':
                    self.status, self.reason = 'round_failed', '패배 결과 처리 및 초기 화면 복귀 완료'
                else:
                    self.status, self.reason = 'stopped', '초기 화면 복귀 — 최종 클리어 정산 미확인'
                break
            if state == 'map':
                self._verified_noncombat_node = None
                self.event_context = False
                self.pending_event_id = None
                self.rejected_event_choices.clear()
                if not (yield from self.select_node()):
                    break
            elif state in DETAIL_KINDS:
                yield from self.enter_confirmed_node(state[:-len('_detail')])
            elif state == 'battle_setup':
                yield from self._guarded_tap('전투 시작', state, 'battle_start')
                yield from self._state('전투 화면 대기', {'battle', 'story', 'story_confirm'})
            elif state == 'battle':
                yield from self.battle()
            elif state in ('story', 'story_confirm'):
                yield from self.story(state)
            elif state == 'rest':
                yield from self.rest()
            elif state == 'supply':
                yield from self.supply()
            elif state == 'loot':
                yield from self.loot()
            elif state in ('shop', 'shop_purchase_confirm'):
                yield from self.shop()
            elif state == 'shop_exit_confirm':
                yield from self.shop_confirm()
            elif state == 'rank_reward':
                yield from self.event_rank_reward()
            elif state == 'rank_menu':
                yield from self.rankup()
                yield from self._state('이벤트 랭크업 후 결과', EVENT_FOLLOWUPS)
            elif state in ('event', 'unknown_event'):
                self.event_context = True
                yield from self.event()
            elif state in ('event_result', 'unknown_event_result'):
                self.event_context = True
                yield from self.event_result()
            elif state in ('event_loot_popup', 'rank_result'):
                close = 'rank_close' if state == 'rank_result' else 'event_loot_close'
                next_state = yield from self._dismiss_popup('전리품/결과 닫기', state, close, POPUP_FOLLOWUPS)
                if state == 'rank_result' and next_state == 'rank_reward':
                    # Resuming on a finished rank result must not spend the same reward a second time.
                    yield from self._guarded_tap('랭크업 완료 보상에서 계속 탐사', 'rank_reward', 'event_reward_continue', exiting=True)
                    next_state = yield from self._state('랭크업 완료 후속 화면', EVENT_FOLLOWUPS - {'rank_reward'})
                if next_state == 'map':
                    self.stats.nodes += 1
            elif state == 'event_loot_consume':
                yield from self.handle_loot_consume()
            elif state == 'levelup':
                yield from self._dismiss_popup('레벨업 팝업 닫기', state, 'level_close', POPUP_FOLLOWUPS)
            elif state == 'victory':
                yield from self.victory()
            elif state == 'recruit_reward':
                yield from self.skip_recruit_reward()
            elif state in ('unclaimed_reward', 'event_warning'):
                if self.event_context:
                    yield from self.handle_event_confirm()
                elif state == 'unclaimed_reward':
                    confirm = yield from self._wait('미획득 보상 확인 버튼',
                                                    lambda s: self.see.find(s, 'story_confirm')
                                                    if self.classify(s) in ('unclaimed_reward', 'story_confirm') or self.see.find(s, 'story_confirm') else None)

                    def closed(after, before):
                        return (self.see.find(after, 'story_confirm') is None), None
                    yield from self._tap_with_verify(confirm, '미획득 보상 확인', closed,
                                                     again=lambda s, c=confirm: self.see.find(s, 'story_confirm') == c)
                    yield from self._state('보상 확인 후 복귀', {'map', 'story', 'story_confirm', 'expedition_summary', 'exploration_entry',
                                                             'event', 'unknown_event', 'event_result', 'unknown_event_result', 'event_loot_popup',
                                                             'recruit_reward', 'rank_result', 'levelup', 'event_loot_consume'})
                else:
                    raise RecognitionTimeout('미등록 확인창의 의미를 확인하지 못했습니다.')
            else:
                raise EabError(Reason.ERR_RECOGNITION, f'{state}: 중간 화면에서 재개할 수 없습니다. 지도에서 시작해 주세요.')
        return self.status


DETAIL_KINDS = frozenset({'battle_detail', 'rest_detail', 'supply_detail', 'elite_detail', 'boss_detail', 'event_detail', 'shop_detail'})

