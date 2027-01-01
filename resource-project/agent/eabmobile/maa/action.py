"""CustomAction entry: each call runs one bounded slice of a script's session: the secret shop, the penguin nest, the
exploration (recruitment and nodes as one session), the minigame event and e7gear's judgment of the gear box. The two
that read their way into the game
and the shop (maa/entry.py) are exported here as well: this is where the agent registers its actions from."""
import json
import logging
import os
import time
from pathlib import Path

from maa.custom_action import CustomAction
from maa.pipeline import JActionType, JDoNothing, JRecognitionType

from ..game import GAME_NODES, PREFERRED_GAME_PACKAGES, _installed_packages, installed_game_package
from ..journal import Journal
from ..machine import RunState
from ..report import failure
from ..penguin.runner import PenguinRunner
from ..penguin.settings import PenguinSettings
from ..e7gear.runner import JudgeRunner, default_engine, read_request
from ..event.settings import EventSettings
from ..event.runner import EventRunner
from ..exploration.settings import ExplorationSettings
from ..exploration.runner import ExplorationRunner
from ..settings import ShopSettings
from ..shop.runner import SecretShopRunner
from .device import MaaDevice, RealClock
from .event_perception import EventScreenReader
from .entry import EnterLobby, ShopNavigate  # noqa: F401 - registered with the slices
from .perception import MaaShopPerception
from .ocr import MaaOcr
from .penguin_perception import MaaPenguinPerception
from .native import native_matcher
from .node_perception import NodePerception
from .recruitment_perception import RecruitmentPerception

logger = logging.getLogger('eabmobile')

# The host calls again the moment a slice returns (a slice's node leads into itself). A session not called for this
# long was left by a task that ended between two slices — a stop landing in the moment after one returned — and the
# next task is another one: it begins a new session of its own (the judgment: of the request on disk) rather than
# going on with what it never asked for.
IDLE_SECONDS = 60.0

# A switch or checkbox case writes to a node of its own (`attach` is free-form): patches for one node replace a top-level key whole.
OPTION_NODES = {
    'SecretShopOptBuyMystic': 'buy_mystic',
    'SecretShopOptBuyCovenant': 'buy_covenant',
    'SecretShopOptBuyFriendship': 'buy_friendship',
    'SecretShopOptFreeRefreshOnly': 'free_refresh_only',
    'SecretShopOptAutoBalance': 'auto_balance',   # v0.2.19: the only carrier that is on by default
}
BUY_FIELDS = ('buy_mystic', 'buy_covenant', 'buy_friendship')
# The exploration's options: eight selects (a hero and a rank-up priority per class) and two switches write to a node
# of their own; the target number of clears goes to the entry node.
EXPLORATION_NODES = {
    'ExplorationOptHeroKnight': 'knight',
    'ExplorationOptHeroWarrior': 'warrior',
    'ExplorationOptHeroSoulWeaver': 'soul_weaver',
    'ExplorationOptHeroThief': 'thief',
    'ExplorationOptRankKnight': 'rank_knight',
    'ExplorationOptRankWarrior': 'rank_warrior',
    'ExplorationOptRankSoulWeaver': 'rank_soul_weaver',
    'ExplorationOptRankThief': 'rank_thief',
    'ExplorationOptFallback': 'fallback',
    'ExplorationOptBuyInvestment': 'buy_investment',
}


# The event's three switches write to a node of their own; its three numbers go to the entry node.
EVENT_NODES = {
    'EventOptAutoFever': 'auto_fever',
    'EventOptAutoUpgrade': 'auto_upgrade',
    'EventOptAutoChallenge': 'auto_challenge',
}


def load_event_settings(context, param: str) -> EventSettings:
    """이벤트(아르티나 키우기): 수치 옵션은 진입 노드의 custom_action_param, 스위치 옵션은 각자 노드의 attach 에 들어 있다.
    어떤 옵션도 오지 않으면 EAB GUI 의 기본값이다. 선택지가 아닌 값은 시작 전에 거절한다(ValueError)."""
    data = entry_param(param)
    for node, field in EVENT_NODES.items():
        node_param = (context.get_node_data(node) or {}).get('attach') or {}
        if field in node_param:
            data[field] = node_param[field]
    return EventSettings.from_param(data)


def load_exploration_settings(context, param: str) -> ExplorationSettings:
    """차원탐사: 목표 완주 횟수는 진입 노드의 custom_action_param, 선택·스위치 옵션은 각자 노드의 attach 에 들어 있다.
    어떤 옵션도 오지 않으면 EAB GUI 의 기본값이다. 선택지가 아닌 값은 시작 전에 거절한다(ValueError)."""
    data = entry_param(param)
    for node, field in EXPLORATION_NODES.items():
        node_param = (context.get_node_data(node) or {}).get('attach') or {}
        if field in node_param:
            data[field] = node_param[field]
    return ExplorationSettings.from_param(data)


def entry_param(param: str) -> dict:
    """진입 노드의 custom_action_param (JSON 객체). 비었거나 'null'이면 빈 객체."""
    if not param or param == 'null':
        return {}
    parsed = json.loads(param)
    if not isinstance(parsed, dict):
        raise ValueError('custom_action_param은 객체여야 합니다')
    return parsed


def _whole_number(value, field: str) -> int:
    """A typed limit as the host sends it: a number, or the string of its box."""
    if type(value) is int:
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    raise ValueError(f'{field}: 0 이상의 정수 필요')


def load_settings(context, param: str) -> ShopSettings:
    """숫자 옵션은 진입 노드의 custom_action_param, 스위치 옵션은 각자 노드의 attach 에 들어 있다.
    잔액 자동 인식(v0.2.19, 켜진 것이 기본)이 켜져 있으면 한도는 화면에서 읽고 직접 적은 두 수는 쓰지 않는다;
    꺼져 있으면 적은 두 수가 이번 실행의 한도다. 아무것도 적혀 있지 않으면(옵션을 보내지 않는 호스트) 전처럼 화면에서 읽는다."""
    data = entry_param(param)
    data.pop('verify_retries', None)   # no longer an option: the retries have one default
    typed = {field: data.pop(field, None) for field in ('max_skystones', 'max_gold')}
    for node, field in OPTION_NODES.items():
        node_param = (context.get_node_data(node) or {}).get('attach') or {}
        if field in node_param:
            data[field] = node_param[field]
    # The purchase-target checkbox sends only the boxes that are checked. If nothing is checked at all,
    # no option was ever applied (a client that ignores options), so fall back to the default targets.
    if not any(data.get(field) for field in BUY_FIELDS):
        for field in BUY_FIELDS:
            data.pop(field, None)
    if data.get('auto_balance', True) is False:
        data.update({field: _whole_number(value, field) for field, value in typed.items() if value not in (None, '')})
    return ShopSettings.from_param(data)


class GamePrepare(CustomAction):
    """StartApp 앞에서 게임 패키지를 찾아 넣고 캡처를 720P 로 맞춘다. 실패해도 기본값으로 계속한다."""

    def run(self, context, argv):
        try:
            package = installed_game_package(_installed_packages())
            if package:
                logger.info('게임 패키지: %s', package)
                context.override_pipeline({node: {'package': package} for node in GAME_NODES})
            else:
                logger.info('설치된 에픽세븐을 찾지 못해 기본 패키지(%s)를 씁니다.', PREFERRED_GAME_PACKAGES[0])
            # Recognition templates are 1280x720; MaaFramework scales captures and maps taps back.
            context.tasker.controller.set_screenshot_target_short_side(720)
        except Exception as exc:  # noqa: BLE001 - preparing must never be what stops a run
            failure('게임 준비 실패 (기본값으로 계속)', exc)
        return True


class ScriptSlice(CustomAction):
    """True: call again. COMPLETED/CANCELLED: stop the task cleanly. FAILED: return False, the task fails.

    A script is one such action and keeps its session across the host's calls — for as long as the task that runs it
    goes on: the host calls again the moment a slice returns, and a session not called for [IDLE_SECONDS] was left by
    a task that ended between two slices, so the next task begins a session of its own. Every call arrives with a new
    context, so the device and the recognizer the runner holds are re-bound on each one.
    """

    script = ''

    def __init__(self, data_dir=None, log_path=None):
        super().__init__()
        self._runner = None
        self._device = None
        self._perception = None
        self._data_dir = Path(data_dir) if data_dir else None
        self._log_path = Path(log_path) if log_path else None
        self._called_at = None   # when the last call left the session going

    def run(self, context, argv):
        try:
            return self._slice(context, argv)
        except Exception as exc:  # noqa: BLE001 - an exception escaping run() leaves the task running as if it succeeded
            failure(f'{self.script} 조각 실행 실패', exc)
            return False

    def _left_behind(self) -> bool:
        """Whether the session going on was not called for [IDLE_SECONDS]: the task that ran it ended between two
        slices, and whoever calls now is another task."""
        return self._called_at is not None and time.monotonic() - self._called_at > IDLE_SECONDS

    def _slice(self, context, argv):
        if self._runner is not None and (self._runner.terminal or self._left_behind()):
            self._runner = None  # the task was started again: begin a new session
        if self._runner is None:
            self._start(context, argv)
        # Every call arrives with a new context, so the adapters kept by the runner must follow it.
        self._device.bind(context.tasker.controller, lambda: context.tasker.stopping)
        self._perception.bind(
            lambda param, image: context.run_recognition_direct(JRecognitionType.TemplateMatch, param, image),
            lambda kind, param, image: context.run_recognition_direct(kind, param, image))
        going = self._runner.advance()
        self._called_at = time.monotonic() if going else None
        if going:
            return True
        result = self._runner.status
        line = f'[EAB] {result.summary()}'
        logger.info(line)
        self._log(line)
        if result.state is RunState.FAILED:
            return False
        context.run_action_direct(JActionType.StopTask, JDoNothing())
        return True

    def _start(self, context, argv) -> None:
        raise NotImplementedError

    def _journal(self) -> Journal:
        data_dir = self._data_dir or Path(os.environ.get('PI_USER_DATA_DIR') or Path.cwd())
        return Journal(data_dir / 'config' / 'eabmobile' / 'journal.jsonl')

    def _log(self, line: str) -> None:
        """결과 한 줄을 debug/eabmobile.log 에 남긴다 (호스트 로그 내보내기에 포함)."""
        append_line(self._log_path or Path('debug') / 'eabmobile.log', line)


def append_line(path: Path, line: str) -> None:
    """결과 한 줄을 그 파일의 끝에 덧붙인다. 쓰지 못하면 경고만 남긴다(결과를 기록하는 일이 실행을 막지는 않는다)."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('a', encoding='utf-8') as handle:
            handle.write(f'{line}\n')
    except OSError:
        logger.warning('결과 로그를 쓰지 못했습니다: %s', path)


class SecretShopSlice(ScriptSlice):
    script = '비밀상점'

    def _start(self, context, argv):
        settings = load_settings(context, argv.custom_action_param)
        self._device = MaaDevice(context.tasker.controller, lambda: context.tasker.stopping)
        self._perception = MaaShopPerception()
        self._runner = SecretShopRunner(settings, self._device, self._perception, self._journal(), RealClock())


class ExplorationSlice(ScriptSlice):
    """차원탐사 한 세션: 모집과 노드 진행을 하나의 흐름으로(exploration/runner.py). 조각마다 최대 240초.

    Since v0.2.21 the one exploration script runs the ways that were tried beside it as 차원탐사v2 (v0.2.18 to
    v0.2.20, on the user's phone): the map's searches asked the quick way and the classification hinted
    (NodePerception), the waits overlapping the judging of their looks (ExplorationRunner). The user had the plain
    script taken off."""

    script = '차원탐사'

    def _start(self, context, argv):
        settings = load_exploration_settings(context, argv.custom_action_param)
        self._device = MaaDevice(context.tasker.controller, lambda: context.tasker.stopping)
        # The observers' searches go to MaaFramework's own matcher where the device can run it, and to NumPy for what
        # it cannot answer; the node observer's OCR reader follows each call's context. One matcher serves both.
        matcher = native_matcher()
        self._perception = NodePerception(ocr=MaaOcr(), matcher=matcher, quick=True, hint=True)
        party = RecruitmentPerception(hero_ids=settings.heroes(), matcher=matcher)
        self._runner = ExplorationRunner(settings, self._device, self._perception, party, self._journal(), RealClock(), overlap=True)
        logger.info('차원탐사: 지도 찾기는 반 해상도로 먼저 찾고, 화면을 판단하는 동안의 시간을 다음 보기의 대기에 겹치며, '
                    '같은 화면을 다시 읽을 때는 이벤트 마커를 나중에 봅니다.')
        if matcher is None:
            logger.info('차원탐사: 이 기기에서는 MaaFramework의 매처를 쓰지 않아 지도 찾기는 화면 전체에서 찾습니다.')


class EventSlice(ScriptSlice):
    """이벤트(아르티나 키우기) 한 세션, EAB 의 이벤트 봇을 조각마다 최대 240초씩(event/runner.py). 사용자가 미니게임의
    메인 화면을 열어 둔 곳에서 시작한다: 차원탐사처럼 들어가는 길은 누르지 않는다(EAB 도 그렇다)."""

    script = '이벤트'

    def _start(self, context, argv):
        settings = load_event_settings(context, argv.custom_action_param)
        self._device = MaaDevice(context.tasker.controller, lambda: context.tasker.stopping)
        self._perception = EventScreenReader()
        self._runner = EventRunner(settings, self._device, self._perception, self._journal(), RealClock())
        logger.info('이벤트: 가방 확인 주기 %s분, 피버 %s, 업그레이드 %s(재시도 판매 %d회), 도전하기 %s(재시도 업그레이드 %d사이클)',
                    settings.bag_check_minutes, '켬' if settings.auto_fever else '끔', '켬' if settings.auto_upgrade else '끔',
                    settings.upgrade_retry_sells, '켬' if settings.auto_challenge else '끔', settings.challenge_retry_upgrades)
        logger.info('이벤트: 미니게임(아르티나 키우기) 메인 화면이 아니면 아무것도 누르지 않고 끝납니다.')


class PenguinSlice(ScriptSlice):
    script = '펭귄런'

    def _start(self, context, argv):
        settings = PenguinSettings.from_param(entry_param(argv.custom_action_param))
        self._device = MaaDevice(context.tasker.controller, lambda: context.tasker.stopping)
        self._perception = MaaPenguinPerception()
        self._runner = PenguinRunner(settings, self._device, self._perception, self._journal(), RealClock())


class GearJudgeSlice(CustomAction):
    """e7gear 의 "보유 장비 일괄 판별" 한 조각(e7gear/runner.py): 조각마다 최대 200초씩 판별하고 진행을 파일에 적은 뒤
    돌아온다. True: 또 부른다. 끝나면(COMPLETED·CANCELLED) StopTask 로 작업을 끝낸다. FAILED: False, 작업은 실패한다.
    장비 탭이 요청을 PI 루트의 e7gear/request.json 에 두고, 진행과 결과를 같은 폴더의 progress.json·results.jsonl 에
    남긴다. 화면도 입력도 없다: 게임을 건드리지 않는다."""

    def __init__(self, data_dir=None, log_path=None, engine=None, clock=None):
        super().__init__()
        self._runner = None
        self._data_dir = Path(data_dir) if data_dir else None
        self._log_path = Path(log_path) if log_path else None
        self._engine, self._clock = engine, clock
        self._called_at = None   # when the last call left the judgment going

    def run(self, context, argv):
        try:
            return self._slice(context)
        except Exception as exc:  # noqa: BLE001 - an exception escaping run() leaves the task running as if it succeeded
            failure('장비 판별 조각 실행 실패', exc)
            return False

    def _left_behind(self) -> bool:
        """Whether the judgment going on was not called for [IDLE_SECONDS]: the task that ran it ended between two
        slices, and whoever calls now is another task."""
        return self._called_at is not None and (self._clock or time.monotonic)() - self._called_at > IDLE_SECONDS

    def _slice(self, context):
        if self._runner is not None and (self._runner.terminal or self._left_behind()):
            self._runner = None  # the task was started again: begin a new judgment
        if self._runner is None:
            self._start()
        self._runner.stopping = lambda: context.tasker.stopping
        going = self._runner.advance()
        self._called_at = (self._clock or time.monotonic)() if going else None
        if going:
            return True
        result = self._runner.status
        line = f'[EAB] {result.summary()}'
        logger.info(line)
        append_line(self._log_path or Path('debug') / 'eabmobile.log', line)
        if result.state is RunState.FAILED:
            return False
        context.run_action_direct(JActionType.StopTask, JDoNothing())
        return True

    def _start(self) -> None:
        data_dir = self._data_dir or Path(os.environ.get('PI_USER_DATA_DIR') or Path.cwd())
        folder = data_dir / 'e7gear'
        request = read_request((folder / 'request.json').read_text(encoding='utf-8'))
        self._runner = JudgeRunner(request, folder, engine=self._engine or default_engine(), clock=self._clock or time.monotonic)
