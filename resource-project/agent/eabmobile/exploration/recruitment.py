"""Hero recruitment before the exploration starts: EAB PartyRecruitmentBot (src/chaos/bot.py) as a flow.

One verified recruitment for each of the four classes. The entry screen and the theme card come first. Each class
is recruited from its own card: the element filter is set to the hero's element (the filter is opened from a
verified closed menu, and a click that does not apply is retried from what the screen shows), the hero's portrait is
found in the list (scrolling right, then all the way back left before it is declared missing), the card's gold
selection outline and the active recruit button are verified before the recruit tap, and the completion marker is
waited for. A recruit tap that did not apply may be repeated at most twice, three seconds apart, and only while
the same hero is still verified selected. A hero that is missing or over the party cost either switches to the
fallback hero or ends the run with a notice (auto_fallback).

Nothing here is EAB's KnightRecruitmentBot single-hero milestone: the port runs the party only.
"""
import logging

from ..ports import Clock, Device, Frame  # noqa: F401 - the protocols the runner is used through
from .errors import PartyCostExceededError, RecognitionTimeout
from .flow import POLL, STEP

logger = logging.getLogger('eabmobile.exploration')


class PartyRecruitment:
    """`runner` supplies the device, the clock, the perception (EAB RecruitmentObserver's methods) and
    recruit_config (EAB recruitment_layout.json)."""

    def __init__(self, runner, auto_fallback=True):
        self.r = runner
        self.see = runner.recruit_perception   # EAB RecruitmentObserver's methods
        self.auto_fallback = auto_fallback
        if len(self.see.heroes) != 4:
            raise ValueError('기사·전사·정령사·도적을 각각 한 명씩 선택해 주세요.')
        self.active_hero = self.see.heroes[0]
        self.hero_name = self.active_hero['name']
        self._selection_target = None

    @property
    def config(self):
        return self.r.recruit_config

    # ---- what the screen shows (each is a function of one frame) -------------------------------------------
    @staticmethod
    def entry_of(see, screen):
        """done, start with its box, the theme card, or cards (resume only from a verified card screen: an
        occupied slot is never replaced). A function of the observer alone."""
        if see.completed(screen):
            return ('done',)
        button = see.find(screen, 'start')
        if button:
            return ('start', *button)
        theme = see.theme.observe(screen)
        if theme.state in ('unselected', 'selected') and theme.bounds:
            return ('theme',)
        if any(see.class_button(screen, hero) for hero in see.heroes):
            return ('cards',)
        return None

    def entry(self, screen):
        return self.entry_of(self.see, screen)

    def theme_ready(self, screen):
        if self.see.find(screen, 'unlock'):
            return ('popup',)
        theme = self.see.theme.observe(screen)
        return (theme.state, *theme.bounds) if theme.bounds else None

    def theme_confirm(self, screen):
        if self.see.theme.observe(screen).state == 'selected':
            return self.see.find(screen, 'confirm_theme')
        return None

    def filter_button(self, screen):
        if self.see.header(screen, self.active_hero) and not self.see.find(screen, 'filter_panel'):
            return self.see.find(screen, 'filter')
        return None

    def element_state(self, screen):
        if not self.see.find(screen, 'filter_panel'):
            return None
        element = self.active_hero['element']
        for other in ('dark', 'fire', 'ice', 'forest', 'light'):
            if other != element and self.see.find(screen, other + '_2'):
                raise RuntimeError('다른 속성이 이미 선택되어 있습니다. 필터를 초기화해 주세요.')
        selected = self.see.find(screen, element + '_2')
        plain = self.see.find(screen, element + '_1')
        if selected and not plain:
            return ('selected', *selected)
        if plain and not selected:
            return ('unselected', *plain)
        return None

    def target_portrait(self, screen):
        if self.see.header(screen, self.active_hero) and not self.see.find(screen, 'filter_panel'):
            return self.see.find(screen, self.active_hero['portrait'])
        return None

    def selected_portrait(self, screen):
        """The portrait of the hero that was clicked, verified by the gold outline on its card."""
        target = self._selection_target
        if target is None:
            portrait = self.target_portrait(screen)
        else:
            # Verify the copy that was clicked even when several copies are visible.
            if self.see.find(screen, 'filter_panel'):
                return None
            x, y, w, h = target
            x1, y1 = max(0, x - 12), max(0, y - 12)
            x2, y2 = min(1280, x + w + 12), min(720, y + h + 12)
            portrait = self.see.find(screen, self.active_hero['portrait'], (x1, y1, x2 - x1, y2 - y1))
        if portrait and self.see.hero_selected(screen, portrait):
            return portrait
        return None

    def recruit(self, screen):
        if self.selected_portrait(screen):
            return self.see.find(screen, 'recruit_active')
        return None

    def class_button(self, screen):
        return self.see.class_button(screen, self.active_hero)

    def current_completed(self, screen):
        return self.see.hero_completed(screen, self.active_hero)

    # ---- the flows -----------------------------------------------------------------------------------------
    def configure_element_filter(self):
        """EAB _configure_element_filter: set the filter to the active hero's element, up to three attempts.
        The class is verified while the list is visible; the popup may hide every list icon, so from then on only
        the popup and its element buttons are believed. Every click is followed by a fresh look before the next."""
        yield from self.r._wait(f'{self.hero_name}: 목록 및 필터 버튼 확인', self.filter_button, self.config)

        def menu_state(screen):
            if self.see.find(screen, 'filter_panel'):
                return ('open',)
            button = self.filter_button(screen)
            return ('closed', *button) if button else None

        def element_state(screen):
            value = self.element_state(screen)
            if value is not None:
                return value
            menu = menu_state(screen)
            return menu if menu and menu[0] == 'closed' else None

        # EAB gave the menu `filter_settle_seconds` and two frames; the change is now waited for this long in all,
        # and a wait for it cannot time out sooner than that.
        within = self.config.get('filter_change_seconds', 3.0)
        change_config = dict(self.config, timeout_seconds=max(self.config.get('timeout_seconds', 30), within))

        def open(value):
            return value[0] == 'open'

        def selected(value):
            return value[0] == 'selected'
        for attempt in range(1, 4):
            try:
                menu = yield from self.r._wait('속성 필터 메뉴 상태 확인', menu_state, self.config)
                if menu[0] == 'closed':
                    if menu_state(self.r._capture_image()) != menu:
                        continue
                    yield from self.r._tap(menu[1:], self.config)
                    # Waited for to open, not slept for (v0.2.9: EAB slept `settle` and read the menu once, so a
                    # device slower than that spent an attempt on a "변화 없음" that was not one).
                    menu = yield from self.r._wait('속성 필터 열림 확인', menu_state, change_config, until=open, within=within)
                    if menu[0] != 'open':
                        logger.warning('필터 열림 변화 없음 — 현재 상태 재확인 (%d/3)', attempt)
                        continue
                before = yield from self.r._wait('속성 버튼 상태 확인', element_state, self.config)
                if before[0] == 'closed':
                    continue
                if before[0] == 'selected':
                    logger.info('차원탐사: 속성 선택 완료 확인 — 이미 선택되어 있어 입력 생략')
                    return
                if self.element_state(self.r._capture_image()) != before:
                    continue
                yield from self.r._tap(before[1:], self.config)
                after = yield from self.r._wait('속성 선택 완료 확인', element_state, change_config, until=selected,
                                                within=within)
                if after[0] == 'selected':
                    _, x, y, w, h = after
                    _, ox, oy, ow, oh = before
                    if abs(x + w / 2 - ox - ow / 2) < 10 and abs(y + h / 2 - oy - oh / 2) < 10:
                        return
                logger.warning('속성 버튼 선택 변화 미확인 — 현재 상태 재확인 (%d/3)', attempt)
            except RecognitionTimeout:
                logger.warning('필터/속성 상태 확인 지연 — 현재 상태 재확인 (%d/3)', attempt)
        raise RecognitionTimeout('필터/속성 선택을 3회 확인하지 못했습니다 — 추가 입력 없이 중지합니다.')

    def confirm_recruitment(self):
        """EAB _confirm_recruitment: wait for the completion marker; the recruit tap is repeated at most twice,
        three seconds apart, and only while the same hero is still verified selected with an active button. A
        fresh look that no longer shows exactly that prevents a stale click."""
        clock = self.r.clock
        sent_at = clock.now()
        retries = 0

        def outcome(screen):
            if self.current_completed(screen):
                return ('done',)
            if retries < 2 and clock.now() - sent_at >= 3:
                button = self.recruit(screen)
                if button:
                    return ('retry', *button)
            return None

        while True:
            state = yield from self.r._wait(f'{self.hero_name} 영입 완료 확인', outcome, self.config)
            if state[0] == 'done':
                return
            fresh = self.r._capture_image()
            if self.current_completed(fresh) or self.recruit(fresh) != state[1:]:
                continue
            retries += 1
            logger.warning('%s 영입 완료 미확인 — 같은 영웅 선택 및 활성 버튼 확인 후 재입력 (%d/2)', self.hero_name, retries)
            yield from self.r._tap(state[1:], self.config)
            sent_at = clock.now()

    def return_to_cards(self):
        """Dismiss a hero detail or list back to the class cards with the back button, at most six times."""
        back = self.config.get('back_button_point', [42, 35])
        for _ in range(6):
            if self.class_button(self.r._capture_image()) is not None:
                return True
            yield from self.r._tap((*back, 0, 0), self.config)
        return self.class_button(self.r._capture_image()) is not None

    def wait_recruit_action(self):
        """The active recruit button, or the cost over the party's limit: the hero's card is verified selected
        and the button stays disabled three checks long."""
        self.r.status.stats.phase = f'{self.hero_name} 선택 및 영입 버튼 확인'
        logger.info('차원탐사: %s', self.r.status.stats.phase)
        clock, config = self.r.clock, self.config
        deadline = clock.now() + config.get('timeout_seconds', 30)
        disabled = active = 0
        previous = None
        while clock.now() < deadline:
            screen = self.r._capture_image()
            self.r._guard()
            button = self.recruit(screen)
            if button:
                active = active + 1 if button == previous else 1
                previous, disabled = button, 0
                if active >= config.get('stable_frames', 2):
                    self.r._untaken = None
                    logger.info('차원탐사: %s 카드 금색 선택 테두리 및 영입 버튼 확인 완료', self.hero_name)
                    return ('active', button)
            elif self.selected_portrait(screen):
                active, previous = 0, None
                disabled += 1
                if disabled >= 3:
                    self.r._untaken = None
                    logger.warning("영웅 '%s' 선택 확인되었으나 영입 버튼 비활성화 (파티 코스트 초과 감지)", self.hero_name)
                    return ('cost_exceeded', None)
            else:
                disabled = 0
                active, previous = 0, None
                if (yield from self.r._watch_untaken(f'{self.hero_name} 선택 및 영입 버튼 확인', screen)):
                    deadline = clock.now() + config.get('timeout_seconds', 30)
                    continue
            yield POLL
            self.r._sleep(config.get('poll_seconds', 0.3))
        self.r._untaken = None
        raise RecognitionTimeout(f'{self.hero_name} 선택 및 영입 버튼 확인: 대기 시간 초과.')

    def _switch_to_fallback(self, fallback, why):
        logger.warning("%s '%s'(으)로 자동 전환합니다.", why, fallback['name'])
        self.r.status.stats.phase = why
        yield from self.return_to_cards()
        old = self.active_hero
        self.active_hero = fallback
        self.hero_name = fallback['name']
        self.see.replace_hero(old['id'], fallback)
        yield from self.recruit_one()

    def handle_cost_exceeded(self):
        """The party cost is over the limit: the fallback hero, or the end of the run."""
        fallback = self.see.get_fallback_hero(self.active_hero)
        if self.auto_fallback and fallback and fallback['id'] != self.active_hero['id']:
            yield from self._switch_to_fallback(fallback, f"파티 코스트 초과: '{self.hero_name}' 영입 불가")
            return
        yield from self.return_to_cards()
        raise PartyCostExceededError(self.hero_name, self.active_hero.get('class'), fallback)

    def scroll_hero_list(self, reverse=False):
        """Reveal later columns; the reverse sweep goes back towards the first."""
        config = self.config.get('hero_list_scroll', {})
        start, end = config.get('start', [1170, 335]), config.get('end', [650, 335])
        if reverse:
            start, end = end, start
        yield from self.r._swipe(start, end, config.get('duration_ms', 350), config.get('settle_seconds', .5),
                                 f'{self.hero_name} 목록 {"왼쪽" if reverse else "오른쪽"} 탐색')

    def wait_hero_portrait(self):
        """EAB _wait_hero_portrait: the hero's portrait in the list, on stable pages; the list is scrolled right
        up to the limit, then all the way back left, before the hero is declared missing. A loading or unknown
        screen never establishes that (RecognitionTimeout), and nothing is scrolled without the class header."""
        self.r.status.stats.phase = f'{self.hero_name} 찾기 (가로 목록 탐색)'
        logger.info('차원탐사: %s', self.r.status.stats.phase)
        config, clock = self.config, self.r.clock
        deadline = clock.now() + config.get('timeout_seconds', 30)
        stable = config.get('stable_frames', 2)
        limit = config.get('hero_list_scroll', {}).get('max_swipes_per_direction', 8)
        directions = [False] * limit + [True] * (2 * limit)   # starting partway through a list needs a longer way back
        previous, count, missing, swipes = None, 0, 0, 0
        while clock.now() < deadline:
            screen = self.r._capture_image()
            self.r._guard()
            portrait = self.target_portrait(screen)
            if portrait:
                count = count + 1 if portrait == previous else 1
                previous, missing = portrait, 0
                if count >= stable:
                    self.r._untaken = None
                    return portrait
            else:
                previous, count = None, 0
                if self.see.header(screen, self.active_hero) and not self.see.find(screen, 'filter_panel'):
                    missing += 1
                    if missing >= max(3, stable):
                        if swipes >= len(directions):
                            self.r._untaken = None
                            return None
                        yield from self.scroll_hero_list(reverse=directions[swipes])
                        swipes += 1
                        deadline = clock.now() + config.get('timeout_seconds', 30)
                        missing = 0
                else:
                    missing = 0
                    if (yield from self.r._watch_untaken(f'{self.hero_name} 목록 탐색', screen)):
                        deadline = clock.now() + config.get('timeout_seconds', 30)
                        continue
            yield POLL
            self.r._sleep(config.get('poll_seconds', 0.3))
        self.r._untaken = None
        raise RecognitionTimeout(f'{self.hero_name} 목록 탐색: 대기 시간 초과.')

    def handle_hero_not_found(self):
        """The hero is not in the list (not owned, or hidden by the party cost): the fallback hero, or the end."""
        fallback = self.see.get_fallback_hero(self.active_hero)
        notice = f"'{self.hero_name}' 영웅을 목록에서 찾을 수 없습니다. (영웅 미소지 또는 파티 코스트 초과로 미노출)"
        if self.auto_fallback and fallback and fallback['id'] != self.active_hero['id']:
            yield from self._switch_to_fallback(fallback, notice)
            return
        raise PartyCostExceededError(self.hero_name, self.active_hero.get('class'), fallback,
                                    message=f'{notice} — 영웅 보유 여부 또는 스킬트리 코스트 확장을 확인해 주세요.')

    def recruit_one(self):
        """EAB _recruit_one: one class, from its card to the completion marker."""
        self._selection_target = None
        card = yield from self.r._wait(f'{self.hero_name}: 직업 영입권 확인', self.class_button, self.config)
        yield from self.r._tap(card, self.config, again=lambda s, c=card: self.class_button(s) == c and not self.current_completed(s))
        yield from self.configure_element_filter()
        yield from self.r._point('filter_dismiss_point', self.config, again=lambda s: bool(self.see.find(s, 'filter_panel')))
        portrait = yield from self.wait_hero_portrait()
        if portrait is None:
            yield from self.handle_hero_not_found()
            return
        self._selection_target = portrait
        yield from self.r._tap(portrait, self.config, again=lambda s, p=portrait: self.target_portrait(s) == p and not self.selected_portrait(s))
        action = yield from self.wait_recruit_action()
        if action[0] == 'cost_exceeded':
            yield from self.handle_cost_exceeded()
            return
        yield from self.r._tap(action[1], self.config)
        yield from self.confirm_recruitment()

    def recruit_all(self):
        """Each class in turn; one already verified completed is skipped."""
        for hero in list(self.see.heroes):
            current = next((h for h in self.see.heroes if h['class'] == hero['class']), hero)
            self.active_hero = current
            self.hero_name = current['name']

            def card_state(screen):
                if self.current_completed(screen):
                    return ('done',)
                button = self.class_button(screen)
                return ('available', *button) if button else None
            state = yield from self.r._wait(f'{self.hero_name}: 영입 상태 확인', card_state, self.config)
            if state[0] != 'done':
                yield from self.recruit_one()
            self.r.status.stats.recruited += 1
        yield from self.r._wait('네 영웅 영입 완료 확인', lambda screen: ('done',) if self.see.completed(screen) else None, self.config)

    def run(self):
        """EAB PartyRecruitmentBot.run: the entry, the theme card, then the four classes."""
        entry = yield from self.r._wait('탐사 시작 화면 확인', self.entry, self.config)
        if entry[0] != 'done':
            if entry[0] in ('start', 'theme'):
                if entry[0] == 'start':
                    yield from self.r._tap(entry[1:], self.config, again=lambda s, e=entry: self.entry(s) == e)
                theme = yield from self.r._wait('고용 서약서 화면 대기', self.theme_ready, self.config)
                if theme[0] == 'popup':
                    yield from self.r._point('popup_dismiss_point', self.config, again=lambda s: bool(self.see.find(s, 'unlock')))
                    theme = yield from self.r._wait('해금 팝업 닫힘 확인',
                                                    lambda screen: None if self.see.find(screen, 'unlock') else self.theme_ready(screen),
                                                    self.config)
                if theme[0] == 'unselected':
                    yield from self.r._tap(theme[1:], self.config, again=lambda s, t=theme: self.theme_ready(s) == t)
                confirm = yield from self.r._wait('고용 서약서 선택 완료 확인', self.theme_confirm, self.config)
                yield from self.r._tap(confirm, self.config, again=lambda s, c=confirm: self.theme_confirm(s) == c)
            yield from self.recruit_all()
        self.r.status.stats.recruited = len(self.see.heroes)
        self.r.status.stats.phase = '영웅 4명 영입 완료'
