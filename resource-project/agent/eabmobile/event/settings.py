"""Validated, immutable event settings: EAB's "이벤트" tab (gui.py _create_event_widgets, _start_event_bot). The waits
and retries EAB keeps in event_config.json are not options there and are not here (layout.event_config)."""
import math
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class EventSettings:
    bag_check_minutes: float = 5.0     # "가방 확인 주기" (분); EAB takes any number above 0
    auto_fever: bool = True            # "피버 버튼 자동 사용 (휴식 중 자동 대기)"
    auto_upgrade: bool = True          # "자동 업그레이드 (가능 시 왼쪽부터 진행)"
    upgrade_retry_sells: int = 3       # "업그레이드 재시도 판매 횟수" (회); 0: never tried again
    auto_challenge: bool = True        # "자동 도전하기 (초록불 4개 시 진입)"
    challenge_retry_upgrades: int = 1  # "도전 재시도 업그레이드 사이클"; 0: not challenged again after a failure

    def __post_init__(self):
        minutes = self.bag_check_minutes
        if (isinstance(minutes, bool) or not isinstance(minutes, (int, float)) or not math.isfinite(minutes)
                or minutes <= 0):
            raise ValueError('가방 확인 주기는 0보다 큰 숫자여야 합니다.')
        for name in ('upgrade_retry_sells', 'challenge_retry_upgrades'):
            value = getattr(self, name)
            if type(value) is not int or not 0 <= value <= 999:
                raise ValueError(f'{name}: 0~999 정수 필요')
        for name in ('auto_fever', 'auto_upgrade', 'auto_challenge'):
            if type(getattr(self, name)) is not bool:
                raise ValueError(f'{name}: boolean 필요')

    @property
    def bag_check_interval_sec(self) -> float:
        return self.bag_check_minutes * 60.0

    def as_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_param(cls, data) -> 'EventSettings':
        """The settings as the host sends them: the numbers as strings from the input boxes (minutes may have a
        decimal point), JSON booleans or their words from the switches. Anything else is refused (ValueError)."""
        data = data or {}
        if not isinstance(data, dict) or set(data) - set(cls().__dict__):
            raise ValueError('알 수 없는 이벤트 옵션이 있습니다.')
        values = {}
        if 'bag_check_minutes' in data:
            minutes = data['bag_check_minutes']
            if isinstance(minutes, bool) or isinstance(minutes, str) and not minutes.strip():
                raise ValueError('가방 확인 주기는 0보다 큰 숫자여야 합니다.')
            try:
                values['bag_check_minutes'] = float(minutes)
            except (TypeError, ValueError):
                raise ValueError('가방 확인 주기는 0보다 큰 숫자여야 합니다.') from None
        for name in ('upgrade_retry_sells', 'challenge_retry_upgrades'):
            if name in data:
                value = data[name]
                if isinstance(value, bool) or isinstance(value, float) or not str(value).strip().isdigit() or int(value) > 999:
                    raise ValueError(f'{name}: 0~999 정수 필요')
                values[name] = int(value)
        for name in ('auto_fever', 'auto_upgrade', 'auto_challenge'):
            if name in data:
                values[name] = cls._switch(data[name])
        return cls(**values)

    @staticmethod
    def _switch(value) -> bool:
        """A switch as the host sends it: a JSON boolean, or yes/no, on/off, true/false."""
        if isinstance(value, bool):
            return value
        words = {'true': True, 'yes': True, 'on': True, 'false': False, 'no': False, 'off': False}
        if isinstance(value, str) and value.strip().lower() in words:
            return words[value.strip().lower()]
        raise ValueError('스위치 값은 예/아니요여야 합니다.')
