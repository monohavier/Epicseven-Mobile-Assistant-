"""The event screens of the exploration: EAB event_flow.py and the event handlers of NodeProgressionBot
(src/chaos/exploration.py) as flows. Mixed into NodeProgression (progression.py).

An event is a bounded flow over the observed screens, never over event names: each step observes, one handler does
one verified job, and the flow observes again. It ends on the map (the node is done), on a terminal screen, after
`event_max_steps` steps, `event_timeout_seconds`, or when the same screen repeats `event_same_page_limit` times.
A choice is random among the cards that are not forbidden, not dimmed and not already rejected by a warning,
confirmed on a second look; a warning is cancelled, and its choice remembered as rejected.
"""
import logging

from ..errors import EabError, Reason
from .errors import RecognitionTimeout
from .flow import POLL

logger = logging.getLogger('eabmobile.exploration')

TERMINALS = {'defeat', 'expedition_summary', 'exploration_entry'}
EVENT_STATES = {'event_hero_menu', 'hero_departure', 'event_intro', 'event', 'unknown_event', 'event_result',
                'unknown_event_result', 'event_loot_consume', 'event_warning', 'unclaimed_reward', 'battle_unclaimed_reward',
                'rank_reward', 'rank_menu', 'rank_result', 'event_loot_popup', 'loot', 'recruit_reward', 'levelup', 'victory',
                'story', 'story_confirm', 'battle_setup', 'battle', 'battle_rank_complete'}
EVENT_FOLLOWUPS = {'event_hero_menu', 'hero_departure', 'event_intro', 'map', 'battle_setup', 'battle', 'story', 'story_confirm',
                   'rank_menu', 'rank_result', 'rank_reward', 'event', 'unknown_event', 'event_result', 'unknown_event_result',
                   'loot', 'event_loot_popup', 'event_loot_consume', 'recruit_reward', 'unclaimed_reward',
                   'battle_unclaimed_reward', 'event_warning', 'levelup', 'victory', 'battle_rank_complete'} | TERMINALS
REWARD_POPUPS = {'rank_result': 'rank_close', 'event_loot_popup': 'event_loot_close', 'levelup': 'level_close'}
POPUP_FOLLOWUPS = EVENT_FOLLOWUPS | {'rest', 'supply', 'shop'}
STORY_FOLLOWUPS = {'map', 'battle_setup', 'battle', 'story', 'levelup', 'victory', 'battle_rank_complete', 'rank_reward',
                   'recruit_reward', 'loot', 'rank_result', 'event_loot_popup', 'event', 'unknown_event', 'event_result',
                   'unknown_event_result'} | TERMINALS


class EventHandlers:
    """The event half of NodeProgression. Everything it uses of the other half is defined there."""

    # ---- the flow ---------------------------------------------------------------------------------------------
    def event_flow(self):
        """EAB run_event_flow: re-observe after every handler; only a stable map completes the node."""
        self.event_context = True
        starting_nodes = self.stats.nodes
        clock, config = self.r.clock, self.config
        deadline = clock.now() + config.get('event_timeout_seconds', 1200)
        limit = config.get('event_max_steps', 100)
        visits = {}
        for step in range(1, limit + 1):
            self.r._guard()
            if clock.now() >= deadline:
                raise RecognitionTimeout('이벤트 전체 진행 시간 초과')
            state = yield from self._state('이벤트 현재 화면 재판별', EVENT_STATES | TERMINALS | {'map'})
            self.stats.event_step = step
            self.stats.phase = '이벤트: ' + state
            logger.info('이벤트 흐름 %d: %s', step, state)
            if state == 'map':
                self.stats.nodes = starting_nodes + 1
                self.event_context = False
                self._event_intro_pending = False
                self.pending_event_id = None
                self.rejected_event_choices.clear()
                self._last_event_choice_bounds = None
                logger.info('이벤트 완료: 지도 복귀 확인')
                return state
            if state in TERMINALS:
                return state
            signature = self.see.event_signature(self._capture())
            visits[state, signature] = visits.get((state, signature), 0) + 1
            if visits[state, signature] > config.get('event_same_page_limit', 6):
                raise RecognitionTimeout('동일 이벤트 화면 반복 — 추가 입력 없이 중지')
            yield from self.dispatch_event_screen(state)
        raise RecognitionTimeout('이벤트 화면 처리 횟수 제한 초과')

    def dispatch_event_screen(self, state):
        """A handler performs one verified task; the flow then observes again."""
        if state == 'hero_departure':
            return (yield from self.event_hero_menu())
        if state == 'event_hero_menu':
            return (yield from self.event_hero_menu())
        if state == 'event_intro':
            return (yield from self.event_intro())
        if state in ('event', 'unknown_event'):
            return (yield from self.event())
        if state in ('event_result', 'unknown_event_result'):
            return (yield from self.event_result())
        if state in ('story', 'story_confirm'):
            yield from self.story(state)
            return (yield from self._state('스크립트 이후 화면 확인', EVENT_FOLLOWUPS))
        if state == 'loot':
            return (yield from self.loot())
        if state == 'event_loot_consume':
            return (yield from self.handle_loot_consume())
        if state == 'recruit_reward':
            return (yield from self.skip_recruit_reward())
        if state == 'rank_reward':
            return (yield from self.event_rank_reward())
        if state == 'rank_menu':
            yield from self.rankup()
            after = yield from self._state('랭크업 이후 화면 확인', EVENT_FOLLOWUPS)
            return (yield from self.leave_used_rank_reward(after))
        if state in ('rank_result', 'event_loot_popup', 'levelup'):
            marker = {'rank_result': 'rank_close', 'event_loot_popup': 'event_loot_close', 'levelup': 'level_close'}[state]
            return (yield from self.close_event_popup(state, marker))
        if state in ('event_warning', 'unclaimed_reward'):
            return (yield from self.handle_event_confirm(self._last_event_choice_bounds))
        if state == 'battle_setup':
            yield from self._guarded_tap('이벤트 전투 시작', state, 'battle_start')
            return (yield from self._state('이벤트 전투 시작 후 화면', EVENT_FOLLOWUPS - {'battle_setup'}))
        if state == 'battle':
            return (yield from self.battle())
        if state == 'victory':
            return (yield from self.victory())
        if state == 'battle_unclaimed_reward':
            yield from self._guarded_tap('미수령 전투 보상 경고 취소', state, 'battle_warning_cancel', exiting=True)
            return (yield from self._state('남은 전투 보상 재확인', {'victory', 'battle_rank_complete'}))
        if state == 'battle_rank_complete':
            screen = self._capture()
            if self.see.find(screen, 'battle_unresolved_reward'):
                raise RecognitionTimeout('종류를 확인하지 못한 전투 보상이 있어 계속 탐사를 중지했습니다.')
            if self.see.find(screen, 'loot_reward'):
                yield from self._guarded_tap('랭크업 후 남은 전리품 보상 열기', state, 'loot_reward')
                return (yield from self._state('추가 전투 보상 확인', EVENT_FOLLOWUPS - {state}))
            skip_hero = bool(self.see.find(screen, 'reward_hero'))
            if (yield from self._guarded_tap('전투 랭크업 완료 후 계속 탐사', state, 'continue', exiting=True,
                                             defer_markers=('loot_reward', 'battle_unresolved_reward'))) == state:
                return state
            allowed = EVENT_FOLLOWUPS - {state}
            if skip_hero:
                return (yield from self.wait_skipped_hero(allowed))
            return (yield from self._state('전투 랭크업 완료 후속 화면', allowed))
        raise RecognitionTimeout('지원하지 않는 이벤트 화면: ' + state)

    def leave_used_rank_reward(self, state):
        if state == 'rank_reward':
            yield from self._guarded_tap('랭크업 완료 보상에서 계속 탐사', state, 'event_reward_continue', exiting=True)
            return (yield from self._state('랭크업 완료 후속 화면', EVENT_FOLLOWUPS - {'rank_reward'}))
        return state

    def close_event_popup(self, state, marker):
        after = yield from self._dismiss_popup('이벤트 보상 결과 닫기', state, marker, POPUP_FOLLOWUPS)
        if state == 'rank_result':
            after = yield from self.leave_used_rank_reward(after)
        return after

    def accept_event_page(self, state):
        """A warning can return to the same choices; any other confirmed page starts a new step, even when the
        cards have not moved."""
        if state not in ('event_warning', 'unclaimed_reward'):
            self.pending_event_id = None
            self.rejected_event_choices.clear()
            self._last_event_choice_bounds = None

    # ---- loot consumption and warnings ------------------------------------------------------------------------
    def handle_loot_consume(self):
        """Fill the empty slots with distinct items (the forbidden thumbnails are offered first), then tap the
        active confirm; the reward that follows is read from the screen, never assumed from the event's text."""
        see = self.see

        def layout(screen):
            if self.classify(screen) != 'event_loot_consume':
                return None
            slots = see.loot_consume_slots(screen)
            return tuple(slots) if slots else None
        initial = yield from self._wait('소모 슬롯 개수와 위치 확인', layout)
        screen = self._capture()
        if layout(screen) != initial:
            raise RecognitionTimeout('소모 슬롯 배치 변경')

        def same_slots(frame):
            current = layout(frame)
            return current if current and len(current) == len(initial) and all(
                abs(a[0] - b[0]) <= 4 and abs(a[1] - b[1]) <= 4 for a, b in zip(initial, current)) else None
        filled = [slot for slot in initial if slot[4]]
        icons = [screen[y + 20:y + 64, x + 20:x + 64].copy() for x, y, _, _, _ in filled]
        targets = []
        for point in see.loot_consume_targets(screen):
            x, y = point
            icon = screen[y - 22:y + 22, x - 22:x + 22].copy()
            # On a resume, an item already in a filled slot is never toggled.
            if not any(see.loot_consume_icon_in_slot(screen, icon, slot) for slot in filled):
                targets.append((point, icon))
        needed = len(initial) - len(filled)
        logger.info('전리품 소모 슬롯 확인: 총 %d개, 이미 선택 %d개, 추가 선택 %d개', len(initial), len(filled), needed)
        if len(targets) < needed:
            raise RecognitionTimeout('필요한 수의 서로 다른 소모 전리품을 확인하지 못했습니다.')
        for (x, y), icon in targets[:needed]:
            screen = self._capture()
            if (not same_slots(screen) or not see.loot_consume_selection_matches(screen, icons)
                    or not see.matches(screen, icon, None, (x - 22, y - 22, 44, 44), .90, .15)):
                raise RecognitionTimeout('소모 전리품 선택 전 슬롯 또는 후보 변경')
            before_icons = list(icons)
            yield from self._tap((x, y, 0, 0), again=lambda f, prev=before_icons, ix=x, iy=y, ic=icon: (
                bool(same_slots(f)) and see.loot_consume_selection_matches(f, prev)
                and bool(see.matches(f, ic, None, (ix - 22, iy - 22, 44, 44), .90, .15))))
            icons.append(icon)

            def selected(frame, icons=icons):
                current = same_slots(frame)
                if current and see.loot_consume_selection_matches(frame, icons):
                    return current
                return None
            selection = yield from self._wait('소모 슬롯에 선택한 아이콘 추가 확인', selected)
            if selected(self._capture()) != selection:
                raise RecognitionTimeout('소모 전리품 선택 직후 슬롯 변경')

        def all_selected(frame):
            if same_slots(frame) and see.loot_consume_selection_matches(frame, icons, require_full=True):
                return see.loot_consume_confirm(frame)
            return None
        confirm = yield from self._wait('모든 소모 슬롯 아이콘 및 활성 확정 버튼 확인', all_selected)
        if all_selected(self._capture()) != confirm:
            raise RecognitionTimeout('전리품 소모 확정 직전 선택 상태 변경')
        yield from self._tap(confirm)
        return (yield from self._state('전리품 소모 후 실제 보상 종류 확인', EVENT_FOLLOWUPS - {'event_loot_consume'}))

    def handle_event_confirm(self, failed_target=None, available_cards=None, *, choice_warning=False):
        """Cancel the warning in front of an event (a generic Confirm does not say what it confirms), remember the
        choice it rejected, and hand back to the common policy."""
        see = self.see

        def cancel_ready(screen):
            if choice_warning:
                controls = see.event_choice_warning_controls(screen)
                return controls['cancel'] if isinstance(controls, dict) else None
            if self.classify(screen) not in ('event_warning', 'unclaimed_reward'):
                return None
            controls = see.event_warning_controls(screen)
            if isinstance(controls, dict):
                return controls['cancel']
            return see.find(screen, 'story_cancel')
        cancel = yield from self._wait('이벤트 경고 취소 버튼 확인', cancel_ready)
        if cancel_ready(self._capture()) != cancel:
            raise RecognitionTimeout('이벤트 경고 화면 변경')
        if failed_target is not None:
            self.rejected_event_choices.add(tuple(failed_target))
        yield from self._tap(cancel, again=lambda s, c=cancel: cancel_ready(s) == c)
        # Back to the common policy: never a random choice inside a popup handler.
        allowed = EVENT_FOLLOWUPS - {'event_warning', 'unclaimed_reward'}
        if choice_warning:
            def cancelled(frame):
                if see.event_choice_warning_controls(frame):
                    return None
                state = self.classify(frame)
                return (state,) if state in allowed else None
            state = (yield from self._wait('이벤트 경고 취소 후 화면 확인', cancelled))[0]
        else:
            state = yield from self._state('이벤트 경고 취소 후 화면 확인', allowed)
        if state not in ('event', 'unknown_event'):
            self.accept_event_page(state)
        return state

    # ---- choices ----------------------------------------------------------------------------------------------
    def event(self):
        return (yield from self.unknown_event())

    def event_transition(self, previous_signature=None, *, choice_warning=False):
        see = self.see

        def changed(screen):
            if choice_warning and see.event_choice_warning_controls(screen):
                return ('event_warning',)
            state = self.classify(screen)
            if state in ('unknown_event', 'event') and previous_signature is not None:
                if see.event_signature(screen) == previous_signature:
                    return None
            return (state,) if state in EVENT_FOLLOWUPS else None
        state = (yield from self._wait('이벤트 선택 결과 확인', changed))[0]
        self.accept_event_page(state)
        return state

    def unknown_event(self):
        """A random choice among the available cards, confirmed on a second look; then the warning, loot
        consumption and result screens it leads to."""
        see = self.see

        def ready(screen):
            state = self.classify(screen)
            if state in ('event_result', 'unknown_event_result') or (
                    state is None and not see.event_cards(screen) and see.find(screen, 'event_advance')):
                return ('result', None)
            if state in EVENT_FOLLOWUPS - {'event', 'unknown_event'}:
                return ('followup', state)
            if state not in ('event', 'unknown_event'):
                return None
            cards = see.event_cards(screen)
            return (tuple(cards), see.event_signature(screen)) if cards else None

        for attempt in range(3):
            if attempt:
                logger.warning('이벤트 선택지 변경 감지 — 입력 없이 1초 대기 후 새 후보 확인 (%d/3)', attempt + 1)
                self.r._sleep(1)
            # The wait needs consecutive stable observations; a retry starts afresh and never reuses the previous
            # cards or the previous target.
            ready_value = yield from self._wait('이벤트 선택지 확인', ready)
            if ready_value[0] == 'followup':
                self.accept_event_page(ready_value[1])
                return ready_value[1]
            if ready_value[0] == 'result':
                logger.info('자동 탐사 [미등록 이벤트]: 대기 중 결과/대화 화면 감지 — 결과 닫기 진행')
                return (yield from self.event_result())
            cards, signature = ready_value
            screen = self._capture()
            if ready(screen) != (cards, signature):
                continue
            available = [card for card in see.available_event_cards(screen, cards)
                         if tuple(card) not in self.rejected_event_choices]
            if not available:
                raise EabError(Reason.ERR_RECOGNITION, '금지/비활성 선택지 제외 후 후보 없음')
            target = self.rng.choice(available)
            fresh = self._capture()
            if ready(fresh) != (cards, signature) or target not in see.available_event_cards(fresh, cards):
                continue
            break
        else:
            raise RecognitionTimeout('이벤트 선택지가 계속 변경됩니다 — 추가 입력 없이 중지')
        logger.info('이벤트 선택 확정: 후보=%d개, 위치=%s', len(available), target)
        self._last_event_choice_bounds = target
        yield from self._tap(target, again=lambda s, cs=cards, sig=signature, t=target: (
            not see.event_choice_warning_controls(s) and ready(s) == (cs, sig)
            and t in see.available_event_cards(s, cs)))
        state = yield from self.event_transition(signature, choice_warning=True)
        choice_warning = True
        while state in ('event_loot_consume', 'event_warning', 'unclaimed_reward'):
            if state == 'event_loot_consume':
                choice_warning = False
                state = yield from self.handle_loot_consume()
            else:
                state = yield from self.handle_event_confirm(target, available, choice_warning=choice_warning)
                choice_warning = False
        if state == 'map':
            self.stats.nodes += 1
        return state

    # ---- heroes, narration and results ------------------------------------------------------------------------
    def event_hero_menu(self):
        """Pick a hero row at random, tap it, and run it when its action is active; a dimmed action is passed
        over for the next candidate."""
        see = self.see

        def candidates(screen):
            cards = see.event_hero_candidates(screen)
            return tuple(cards) if cards else None
        cards = yield from self._wait('이벤트 영웅 목록의 직업·랭크 마크 확인', candidates)
        remaining = list(cards)
        while remaining:
            screen = self._capture()
            if candidates(screen) != cards:
                raise RecognitionTimeout('이벤트 영웅 목록 변경 — 입력 없이 중지')
            target = self.rng.choice(remaining)
            remaining.remove(target)
            _, y, _, _ = target
            portrait = screen[y + 6:y + 71, 510:630].copy()
            logger.info('이벤트 영웅 무작위 선택: 남은 후보=%d명, 카드=%s', len(remaining) + 1, target)
            yield from self._tap(target, again=lambda f, t=target, p=portrait: (
                candidates(f) == cards and see.event_hero_selected(f, t, p) is None))

            def selected(frame):
                return see.event_hero_selected(frame, target, portrait)
            selection = yield from self._wait('이벤트 영웅 선택 테두리 및 실행 상태 확인', selected)
            if selected(self._capture()) != selection:
                raise RecognitionTimeout('이벤트 영웅 선택 상태 변경 — 실행 없이 중지')
            if selection[0] == 'disabled':
                logger.info('이벤트 영웅 실행 비활성 — 해당 후보 제외 후 다른 영웅 확인')
                continue
            yield from self._tap(selection[1])
            break
        else:
            raise RecognitionTimeout('실행 가능한 이벤트 영웅 없음 — 추가 입력 없이 중지')
        allowed = EVENT_FOLLOWUPS - {'hero_departure', 'event_hero_menu', 'rank_menu'}

        def outcome(frame):
            # Only this verified hero action authorizes its textless confirmation.
            buttons = see.event_choice_warning_controls(frame)
            if buttons:
                return ('confirm', buttons['confirm'])
            state = self.classify(frame)
            if state in ('event_warning', 'story_confirm', 'unclaimed_reward'):
                return None
            return ('followup', state) if state in allowed else None
        action, value = yield from self._wait('이벤트 영웅 실행 이후 실제 결과 확인', outcome)
        if action == 'confirm':
            if outcome(self._capture()) != (action, value):
                raise RecognitionTimeout('이벤트 영웅 확인창 변경 — 승인 없이 중지')
            yield from self._tap(value)

            def confirmed(frame):
                if see.event_choice_warning_controls(frame):
                    return None
                state = self.classify(frame)
                return (state,) if state in allowed - {'event_warning', 'story_confirm', 'unclaimed_reward'} else None
            value = (yield from self._wait('이벤트 영웅 승인 후 다음 화면', confirmed))[0]
        self.stats.event_hero_actions += 1
        self.accept_event_page(value)
        logger.info('이벤트 영웅 실행 완료 — 다음 화면: %s', value)
        return value

    def event_intro(self):
        """The narration panel: one tap on its body, then a changed page (the text mask moved)."""
        screen = self._capture()
        if self.classify(screen) != 'event_intro':
            raise RecognitionTimeout('이벤트 설명 입력 전 화면 변경')
        text = self.see.event_intro_text_mask(screen)
        logger.info('이벤트 진입 설명창 확인 — 본문을 한 번 눌러 다음 화면 확인')
        yield from self._tap((640, 490, 0, 0), again=lambda f: (
            self.classify(f) == 'event_intro' and int((self.see.event_intro_text_mask(f) != text).sum()) < 200))

        def changed(frame):
            state = self.classify(frame)
            if state == 'event_intro':
                current = self.see.event_intro_text_mask(frame)
                if int((current != text).sum()) < 200:
                    return None
            return (state,) if state in EVENT_FOLLOWUPS else None
        return (yield from self._wait('이벤트 설명 다음 화면 확인', changed))[0]

    def event_result(self):
        """Turn one page of the result by its arrow, taken from the frame it is tapped on; the next page must
        differ by its marker or by the caption's strokes."""

        def ready(screen):
            state = self.classify(screen)
            if state not in ('event_result', 'unknown_event_result'):
                if state in EVENT_FOLLOWUPS:
                    return ('followup', state)
                return None
            if self.see.event_cards(screen):
                return None
            advance = self.see.find(screen, 'event_advance')
            if not advance:
                return None
            return ('ready',)

        def completed(state):
            self.pending_event_id = None
            if state == 'map':
                self.stats.nodes += 1
            return state
        for _ in range(self.config.get('recognition_attempts', 3)):
            target = yield from self._wait('확인된 이벤트 결과 닫기', ready)
            if target[0] == 'followup':
                return completed(target[1])
            screen = self._capture()
            if ready(screen) == ('ready',):
                # The arrow on this fresh frame, not its previous position.
                advance = self.see.find(screen, 'event_advance')
                if advance:
                    break
            self.r._guard()
            logger.info('이벤트 결과 클릭 전 화면 변화 — 입력 없이 재판별')
        else:
            raise RecognitionTimeout('이벤트 결과 화면 변경 반복 — 입력 없이 중지')
        identity = self.see.event_result_marker(screen)
        yield from self._tap(advance, again=lambda f: (
            ready(f) == ('ready',)
            and not ((identity and (cur := self.see.event_result_marker(f)) and identity != cur)
                     or self.see.event_result_page_changed(screen, f))))

        def changed(frame):
            state = self.classify(frame)
            if state in ('event_result', 'unknown_event_result'):
                if ready(frame) != ('ready',):
                    return None
                current = self.see.event_result_marker(frame)
                if not ((identity and current and identity != current) or self.see.event_result_page_changed(screen, frame)):
                    return None
            return (state,) if state in EVENT_FOLLOWUPS else None
        # One page per dispatch: loot, heroes, new choices and text each go through their own validation.
        state = (yield from self._wait('이벤트 결과 다음 화면', changed))[0]
        return completed(state)

    def event_rank_reward(self):
        """Use the rank-up reward: open it, rank up, and leave the card only after the new rank is verified."""
        self.event_context = True
        yield from self._guarded_tap('이벤트 랭크업 보상 사용', 'rank_reward', 'event_rank_reward_button')
        state = yield from self._state('이벤트 랭크업 영웅 목록 또는 후속 화면', EVENT_FOLLOWUPS - {'rank_reward'})
        if state != 'rank_menu':
            return state
        yield from self.rankup()
        state = yield from self._state('이벤트 랭크업 보상 결과', EVENT_FOLLOWUPS)
        if state == 'rank_reward':
            yield from self._guarded_tap('이벤트 랭크업 후 계속 탐사', 'rank_reward', 'event_reward_continue', exiting=True)
            state = yield from self._state('이벤트 랭크업 후속 화면', EVENT_FOLLOWUPS - {'rank_reward'})
        if state == 'map':
            self.stats.nodes += 1
        return state

    # ---- victory and hero rewards -----------------------------------------------------------------------------
    def victory(self):
        """The battle's rewards, loot first: an unreadable reward card stops the run; a rank reward opens the
        rank menu; a hero reward is skipped, never recruited (it is not the configured party)."""
        self.stats.outcome = 'victory'
        see = self.see
        # Battle reward cards have a different layout from event reward cards.
        screen = self._capture()
        if see.find(screen, 'battle_unresolved_reward'):
            raise RecognitionTimeout('종류를 확인하지 못한 전투 보상이 있어 계속 탐사를 중지했습니다.')
        if see.find(screen, 'battle_rank_reward') and not see.find(screen, 'loot_reward'):
            yield from self._guarded_tap('전투 보상 영웅 랭크업 열기', 'victory', 'battle_rank_reward')
            state = yield from self._state('전투 랭크업 보상 다음 화면', EVENT_FOLLOWUPS - {'victory'})
            if state == 'rank_menu':
                yield from self.rankup()
                state = yield from self._state('전투 랭크업 완료 후 보상 재확인', EVENT_FOLLOWUPS)
            return state
        if self.event_context:
            screen = self._capture()
            if see.find(screen, 'loot_reward'):
                yield from self._guarded_tap('이벤트 전투 전리품 보상 열기', 'victory', 'loot_reward')
                return (yield from self._state('전투 보상 종류 재확인', EVENT_FOLLOWUPS - {'victory'}))
            skip_hero = bool(see.find(screen, 'reward_hero'))
            if (yield from self._guarded_tap('이벤트 전투 후 계속 탐사', 'victory', 'continue', exiting=True,
                                             defer_markers=('loot_reward', 'battle_rank_reward', 'battle_unresolved_reward'))) == 'victory':
                return 'victory'
            allowed = EVENT_FOLLOWUPS - {'victory'}
            if skip_hero:
                return (yield from self.wait_skipped_hero(allowed))
            return (yield from self._state('전투 이후 이벤트 화면 확인', allowed))
        if see.find(self._capture(), 'loot_reward'):
            yield from self._guarded_tap('전투 보상 전리품 선택', 'victory', 'loot_reward')
            yield from self._state('전투 보상 전리품 목록', {'loot'})
            state = yield from self.settle_reward_popups((yield from self.loot()), EVENT_FOLLOWUPS)
            if state != 'victory':
                if state == 'map':
                    self.stats.nodes += 1
                return state
            return 'victory'
        # A hero reward is not part of the configured party: it is not recruited.
        skip_hero = bool(see.find(self._capture(), 'reward_hero'))
        if (yield from self._guarded_tap('계속 탐사하기', 'victory', 'continue', exiting=True,
                                         defer_markers=('loot_reward', 'battle_rank_reward', 'battle_unresolved_reward'))) == 'victory':
            return 'victory'
        allowed = (EVENT_FOLLOWUPS | {'expedition_summary', 'exploration_entry'}) - {'victory'}
        state = yield from (self.wait_skipped_hero(allowed) if skip_hero else self._state('승리 후 다음 화면 확인', allowed))
        if state in ('event_loot_popup', 'rank_result'):
            # A resumed event battle has no event context yet: the outer loop handles this reward, and every
            # later one, exactly as a run that saw the event entrance does.
            return state
        if state == 'expedition_summary':
            yield from self.finish_results()
        elif state == 'exploration_entry':
            self.status, self.reason = 'stopped', '초기 화면 복귀 — 최종 클리어 정산 미확인'
        elif state == 'map' or (not self.event_context and state in ('story', 'story_confirm')):
            self.stats.nodes += 1
        return state

    def skip_recruit_reward(self):
        yield from self._guarded_tap('영웅 영입 건너뛰기 버튼 확인', 'recruit_reward', 'recruit_continue', exiting=True)
        return (yield from self.wait_skipped_hero(EVENT_FOLLOWUPS - {'recruit_reward'}))

    def wait_skipped_hero(self, allowed):
        """Only after a guarded continue input with a verified hero reward: the bot's own skip input is what
        authorizes reading the generic confirm and cancel buttons as its confirmation, and the permission never
        leaks into a later event warning."""
        see = self.see
        self._recruit_skip_confirmation_pending = True
        try:

            def ready(screen):
                if not self._recruit_skip_confirmation_pending:
                    return None
                confirm, cancel = see.find(screen, 'story_confirm'), see.find(screen, 'story_cancel')
                if not (confirm and cancel):
                    buttons = see.recruit_skip_buttons(screen)
                    if isinstance(buttons, dict):
                        confirm, cancel = buttons['confirm'], buttons['cancel']
                if confirm and cancel:
                    return ('confirm', *confirm, *cancel)
                state = self.classify(screen)
                if state in allowed - {'unclaimed_reward', 'event_warning'}:
                    return ('followup', state)
                return None
            for _ in range(self.config.get('recognition_attempts', 3)):
                result = yield from self._wait('추가 영웅 보상 건너뛰기 후 확인', ready)
                if ready(self._capture()) != result:
                    self.r._guard()
                    continue
                if result[0] == 'followup':
                    return result[1]
                logger.info('추가 영웅 보상 건너뛰기 직후 확인·취소 버튼 확인 — 확인을 눌러 계속 탐사')
                confirm_box = result[1:5]

                def skip_confirm_still_open(s, c=confirm_box):
                    if see.find(s, 'story_confirm') == c and see.find(s, 'story_cancel'):
                        return True
                    buttons = see.recruit_skip_buttons(s)
                    return isinstance(buttons, dict) and buttons.get('confirm') == c
                yield from self._tap(confirm_box, again=skip_confirm_still_open)
                self._recruit_skip_confirmation_pending = False
                return (yield from self._state('영웅 보상 건너뛰기 이후 화면', allowed - {'unclaimed_reward', 'event_warning'}))
            raise RecognitionTimeout('영웅 영입 건너뛰기 확인창 변경 — 입력 없이 중지')
        finally:
            self._recruit_skip_confirmation_pending = False
