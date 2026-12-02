"""One exploration session on the host: EAB's ExplorationBot facade (src/chaos/exploration.py) as slices.

A session is rounds. A round is the recruitment of the party (skipped when the four class icons say it is already
complete), the tap on Enter, and the node stage up to the expedition summary. A round with three bosses on the
summary is a clear; a defeat or fewer bosses is a failure that the next round retries (always: EAB's GUI never
turns that off). The session ends when `target_clears` clears are reached, by a stop, or by an error.

The whole session is one flow (exploration/flow.py): a slice runs it for at most SLICE_SECONDS of steps and hands
control back to the host, which calls again.
"""
import logging
import uuid

from ..errors import EabError, Reason
from ..journal import Journal
from ..machine import RunState, RunStatus
from ..ports import Clock, Device
from .errors import RecognitionTimeout
from .flow import SLICE_SECONDS, FlowRunner
from .layout import node_layout, recruitment_layout
from .progression import NodeProgression, exploration_screen
from .recruitment import PartyRecruitment

logger = logging.getLogger('eabmobile.exploration')


class ExplorationRunner(FlowRunner):
    """`perception` is the node observer and `recruit_perception` the recruitment observer (EAB keeps two)."""

    def __init__(self, settings, device: Device, perception, recruit_perception, journal: Journal, clock: Clock,
                 status=None, timings=None, recruit_config=None, node_config=None, rng=None, overlap=False):
        super().__init__(device, perception, journal, clock,
                         status or RunStatus(session=uuid.uuid4().hex[:12], kind='exploration'), timings, recruit_perception,
                         overlap)
        self.settings = settings
        self.recruit_config, self.node_config = recruit_config or recruitment_layout(), node_config or node_layout()
        self.rng = rng
        self.recruit = self.nodes = None
        self._flow = None

    def _new_round(self):
        """Fresh flows keep the round's progress and drop what the handlers remembered of positions and timers."""
        self.recruit = PartyRecruitment(self, auto_fallback=self.settings.fallback)
        self.nodes = NodeProgression(self, self.recruit, self.settings, self.rng)

    def _slice(self):
        if self.status.state is RunState.IDLE:
            self._begin()
        if self.run_flow(self._flow, self.clock.now() + SLICE_SECONDS):
            self.status.finish(Reason.TARGET_REACHED)   # the rounds reached the target: the flow ended

    def _begin(self):
        self.status.state = RunState.INITIALIZING
        stale = self.journal.start_session(self.status.session, self.settings.as_dict())
        if stale:
            logger.warning('이전 세션에서 끝내지 못한 거래 %d건을 uncertain로 기록했습니다.', stale)
        self._new_round()
        self._flow = self._run()

    def _run(self):
        """EAB ExplorationBot._run: rounds until the target number of clears."""
        started = self.clock.now()
        status = yield from self._stages()
        while status in ('round_cleared', 'round_failed'):
            stats = self.status.stats
            took = round(self.clock.now() - started)
            if status == 'round_cleared':
                stats.clears += 1
                logger.info('탐사 회차 결과: %d회차 완주 (완주 %d/%d회, 패배·미완주 %d회, %d초)', stats.attempt, stats.clears,
                            self.settings.target_clears, stats.failed_rounds, took)
                if stats.clears >= self.settings.target_clears:
                    return
            else:
                stats.failed_rounds += 1
                logger.info('탐사 회차 결과: %d회차 실패 (완주 %d/%d회, 패배·미완주 %d회, %d초)', stats.attempt, stats.clears,
                            self.settings.target_clears, stats.failed_rounds, took)
            self._guard()   # a stop that arrived with the last round prevents the next one
            stats.attempt += 1
            carried = self.nodes.auto_verified, self.nodes.auto_tapped, self.nodes.event_context
            self._new_round()
            self.nodes.auto_verified, self.nodes.auto_tapped, self.nodes.event_context = carried
            self.nodes._event_intro_pending = carried[2]
            started = self.clock.now()
            status = yield from self._stages()
        if status == 'running':   # a round cannot end without naming its outcome
            raise EabError(Reason.ERR_AGENT, '탐사 회차가 결과 없이 끝났습니다')
        raise EabError(Reason.ERR_RECOGNITION, self.nodes.reason)   # the round stopped before the summary

    def _stages(self):
        """EAB _run_stages: find where the game is, recruit unless the party is complete, enter, run the nodes."""
        see = self.perception
        screen = self._capture_image()
        state = see.classify(screen)
        if state == 'exploration_entry':
            state = None
        if state is None and self.recruit.entry(screen) is None:
            try:
                entry = yield from self.nodes._wait('현재 탐사 화면 안정화 대기',
                                                    lambda frame: exploration_screen(see, self.recruit.see, frame))
            except RecognitionTimeout as exc:
                # v0.2.13: nothing walks into the exploration any more, so this is where a run started elsewhere ends.
                raise EabError(Reason.ERR_RECOGNITION,
                               '탐사 시작 화면이 아닙니다. 차원탐사 시작 화면("탐사 시작" 버튼이 보이는 화면)을 미리보기에 열어 둔 뒤 실행해 주세요.') from exc
            state = entry[1] if entry[0] == 'nodes' else None
            if entry[0] == 'resume_node':
                # A node the bot was in when the run was interrupted: its symbols and button layout vouch for it.
                state = entry[1]
                self.nodes._verified_noncombat_node = state
                self.nodes.current_node_kind = state
                self.nodes.event_context = state == 'event'
                logger.info('중간 탐사 화면 복구: 상징 이미지·버튼 배치 확인 (%s)', state)
        if state == 'exploration_entry':
            state = None
        if state is None:
            started = self.clock.now()
            yield from self.recruit.run()
            logger.info('영웅 모집 완료 — %d초', round(self.clock.now() - started))
            yield from self.nodes._wait('네 영웅 구성 및 입장 확인',
                                        lambda s: see.find(s, 'enter') if self.recruit.see.completed(s) else None)
            screen = self._capture_image()
            if not self.recruit.see.completed(screen):
                raise EabError(Reason.ERR_RECOGNITION, '영웅 구성 상태가 변경됐습니다.')
            bounds = see.find(screen, 'enter')
            if not bounds:
                raise EabError(Reason.ERR_RECOGNITION, '탐사 입장 버튼 없음')
            yield from self.nodes._tap(bounds, again=lambda s, b=bounds: self.recruit.see.completed(s) and see.find(s, 'enter') == b)
            self.account(reset=True)   # from here a line is written for each node
        if state in ('rest', 'supply', 'shop', 'event', 'unknown_event'):
            kind = 'event' if state == 'unknown_event' else state
            self.nodes._verified_noncombat_node = kind
            self.nodes.current_node_kind = kind
            self.nodes.event_context = kind == 'event'
        return (yield from self.nodes.run())
