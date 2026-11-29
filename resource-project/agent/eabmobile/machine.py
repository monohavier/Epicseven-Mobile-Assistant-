"""Run state and statistics for one session."""
from dataclasses import asdict, dataclass
from enum import Enum
from typing import Optional

from .errors import Reason
from .settings import ITEMS, SKYSTONES_PER_REFRESH


class RunState(str, Enum):
    IDLE = 'IDLE'
    CHECKING = 'CHECKING'
    INITIALIZING = 'INITIALIZING'
    READY = 'READY'
    RUNNING = 'RUNNING'
    STOPPING = 'STOPPING'
    COMPLETED = 'COMPLETED'
    CANCELLED = 'CANCELLED'
    FAILED = 'FAILED'


TERMINAL = (RunState.COMPLETED, RunState.CANCELLED, RunState.FAILED)


@dataclass
class Stats:
    cycles: int = 0
    refreshes: int = 0
    skystones: int = 0
    gold: int = 0
    mystic: int = 0
    covenant: int = 0
    friendship: int = 0
    skipped: int = 0
    uncertain: int = 0

    def confirm_purchase(self, item: str) -> None:
        setattr(self, ITEMS[item].stat, getattr(self, ITEMS[item].stat) + 1)
        self.gold += ITEMS[item].gold

    def confirm_refresh(self) -> None:
        self.refreshes += 1
        self.skystones += SKYSTONES_PER_REFRESH


@dataclass
class PenguinStats:
    """펭귄런: 확정 구매, 목록에서 누른 구매 버튼, 결과를 읽지 못한 구매."""
    purchased: int = 0
    attempts: int = 0
    uncertain: int = 0


@dataclass
class ExplorationStats:
    """차원탐사 (EAB stats, audit section 11): 누른 입력, 영입한 영웅, 마친 노드, 완주·실패 회차, 시도 회차,
    자동 전투 확인, 전투 결과, 이벤트 걸음, 상점 구매, 정산의 보스 수. phase is the step in words."""
    clicks: int = 0
    recruited: int = 0
    nodes: int = 0
    clears: int = 0
    failed_rounds: int = 0
    attempt: int = 1
    auto_verified: bool = False
    outcome: str = ''
    event_step: int = 0
    event_hero_actions: int = 0
    shop_purchases: int = 0
    uncertain: int = 0   # a shop purchase whose outcome could not be read
    summary_boss_count: Optional[int] = None
    phase: str = '준비'


STATS = {'shop': Stats, 'penguin': PenguinStats, 'exploration': ExplorationStats}


@dataclass
class RunStatus:
    session: str
    state: RunState = RunState.IDLE
    reason: Optional[Reason] = None
    stats: object = None
    kind: str = 'shop'  # which script runs and so which statistics it keeps
    detail: str = ''  # what a failure came to, in words (the reason is the category)

    def __post_init__(self):
        if self.stats is None:
            self.stats = STATS[self.kind]()

    @property
    def terminal(self) -> bool:
        return self.state in TERMINAL

    def finish(self, reason: Reason) -> None:
        self.reason = reason
        self.state = RunState(reason.outcome())

    def summary(self) -> str:
        s = self.stats
        reason = self.reason.value if self.reason else '-'
        if self.kind == 'penguin':
            return (f'{self.state.value} {reason} · 펭귄 구매 {s.purchased}회 · 구매 시도 {s.attempts}회 · '
                    f'미확인 {s.uncertain}')
        if self.kind == 'exploration':
            return (f'{self.state.value} {reason} · 완주 {s.clears}회 · 패배·미완주 {s.failed_rounds}회 · 노드 {s.nodes} · '
                    f'영입 {s.recruited}명 · 상점 구매 {s.shop_purchases}회 · 입력 {s.clicks}회'
                    + (f' · {self.detail}' if self.detail else ''))
        return (f'{self.state.value} {reason} · 회차 {s.cycles} · 갱신 {s.refreshes} · 하늘석 {s.skystones} · '
                f'골드 {s.gold:,} · 신비의 메달 {s.mystic} · 성약의 책갈피 {s.covenant} · 우정 포인트 {s.friendship} · '
                f'건너뜀 {s.skipped} · 미확인 {s.uncertain}')

    def as_dict(self) -> dict:
        return {'session': self.session, 'kind': self.kind, 'state': self.state.value,
                'reason': self.reason.value if self.reason else None, 'stats': asdict(self.stats), 'detail': self.detail}
