"""The errors an exploration observation raises (EAB src/chaos/errors.py, src/chaos/bot.py)."""


class RecognitionPending(RuntimeError):
    """A fresh frame may resolve this observation; no input is authorized yet."""


class RecognitionTimeout(RuntimeError):
    """A read-only observation window expired, rather than a policy failure."""


class PartyCostExceededError(RuntimeError):
    """Hero recruitment could not finish: the hero is not in the list (not owned, or hidden by the party cost)."""

    def __init__(self, hero_name, class_id=None, fallback_hero=None, message=None):
        self.hero_name, self.class_id, self.fallback_hero = hero_name, class_id, fallback_hero
        super().__init__(message or f"'{hero_name}' 목록 미노출 (영웅 미소지 또는 파티 코스트 초과)")
