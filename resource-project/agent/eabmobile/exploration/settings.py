"""What the player chooses for an exploration run: EAB's "자동 탐사" tab (docs/EAB_EXPLORATION_AUDIT.md section 2).

One hero per class, a rank-up priority per class (1 to 4, or excluded), whether a hero missing or over the party
cost is replaced by the fallback hero, whether the shop's Future Investment is bought (the one purchase of a run),
and how many clears the run aims at. EAB's other two settings are not options here: the random event choice is
what EAB always does, and the unrecognized-event saving is left out (design 15.1).
"""
from dataclasses import asdict, dataclass
from typing import Optional

from .layout import heroes_of

CLASSES = ('knight', 'warrior', 'soul_weaver', 'thief')  # EAB class_order
RANKS = (1, 2, 3, 4)
EXCLUDED = 'exclude'


@dataclass(frozen=True)
class ExplorationSettings:
    knight: str = 'shadow_rose'
    warrior: str = 'wukong'
    soul_weaver: str = 'destina'
    thief: str = 'savior_adin'  # the GUI's default (src/gui.py 1110); the layout's own default hero is jenua
    rank_knight: Optional[int] = 3
    rank_warrior: Optional[int] = 1
    rank_soul_weaver: Optional[int] = None
    rank_thief: Optional[int] = 2
    fallback: bool = True
    buy_investment: bool = True  # the GUI's default (the bot constructors' own is False)
    target_clears: int = 1

    def heroes(self) -> list:
        """The party, in the class order EAB recruits in."""
        return [getattr(self, class_id) for class_id in CLASSES]

    def rank_priority(self) -> list:
        """The heroes to rank up, the first first: EAB gui.py 1946-1959. A class may share a rank with another
        (the class order then decides); when no class is ranked at all, the whole party in class order is."""
        ranked = sorted((getattr(self, 'rank_' + class_id), hero)
                        for class_id, hero in zip(CLASSES, self.heroes()) if getattr(self, 'rank_' + class_id) is not None)
        return [hero for _, hero in ranked] or self.heroes()

    def as_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_param(cls, data: dict) -> 'ExplorationSettings':
        """The settings as the host sends them: strings from the number and select inputs (a select's excluded
        rank is 'exclude'), JSON booleans or their words from the switches. Anything else is refused (ValueError):
        a hero must be of its class, a rank 1 to 4, the target a whole number of one or more."""
        data = data or {}
        if not isinstance(data, dict) or set(data) - set(cls().__dict__):
            raise ValueError('알 수 없는 차원탐사 옵션이 있습니다.')
        values = {}
        for class_id in CLASSES:
            hero = data.get(class_id, getattr(cls(), class_id))
            if hero not in heroes_of(class_id):
                raise ValueError(f'각 직업의 영웅을 선택해 주세요. ({class_id}: {hero})')
            values[class_id] = hero
            if 'rank_' + class_id in data:
                rank = data['rank_' + class_id]
                values['rank_' + class_id] = cls._rank(rank)
        for name in ('fallback', 'buy_investment'):
            if name in data:
                values[name] = cls._switch(data[name])
        if 'target_clears' in data:
            target = data['target_clears']
            if isinstance(target, bool) or not str(target).strip().isdigit() or int(target) < 1:
                raise ValueError('목표 완주 횟수는 1 이상의 정수여야 합니다.')
            values['target_clears'] = int(target)
        return cls(**values)

    @staticmethod
    def _rank(value) -> Optional[int]:
        """1순위 to 4순위 as 1 to 4, 제외 as None (EAB ui_values.selected_priority)."""
        if value is None or value == EXCLUDED:
            return None
        if isinstance(value, int) and value in RANKS:
            return value
        if isinstance(value, str) and value.strip() in tuple(str(rank) for rank in RANKS):
            return int(value)
        raise ValueError('Select a rank-up priority for each class.')

    @staticmethod
    def _switch(value) -> bool:
        """A switch as the host sends it: a JSON boolean, or yes/no, on/off, true/false."""
        if isinstance(value, bool):
            return value
        words = {'true': True, 'yes': True, 'on': True, 'false': False, 'no': False, 'off': False}
        if isinstance(value, str) and value.strip().lower() in words:
            return words[value.strip().lower()]
        raise ValueError('스위치 값은 예/아니요여야 합니다.')
