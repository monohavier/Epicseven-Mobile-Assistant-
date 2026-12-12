"""What the event runner needs to see: EAB's observation of a minigame screen (src/event/events/minigame/models.py).
Tests answer from scripts; EventScreenReader (maa/event_perception.py) answers from the screen. Standard library only."""
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, Protocol, Tuple

Point = Tuple[int, int]


class ScreenState(str, Enum):
    """The screens inside the minigame event, told apart without their lettering."""
    UNKNOWN = 'unknown'
    MAIN_ACTIVE = 'main_active'
    MAIN_RESTING = 'main_resting'
    MAIN_FEVER_ACTIVE = 'main_fever_active'
    BAG_FULL = 'bag_full'
    BAG_OPEN = 'bag_open'
    UPGRADE_OPEN = 'upgrade_open'
    CHALLENGE_OPEN = 'challenge_open'
    CHALLENGE_RUNNING = 'challenge_running'
    CHALLENGE_RESULT = 'challenge_result'
    CHALLENGE_FAILED = 'challenge_failed'
    CONFIRM_POPUP = 'confirm_popup'
    REWARD_POPUP = 'reward_popup'


class Action(str, Enum):
    """What the policy asks of the runner (EAB MinigameAction, without STOP: a run ends by a stop or an error)."""
    WAIT = 'wait'
    CHECK_BAG = 'check_bag'
    CLEAR_BAG = 'clear_bag'
    ACTIVATE_FEVER = 'activate_fever'
    OPEN_UPGRADE = 'open_upgrade'
    PERFORM_UPGRADE = 'perform_upgrade'
    OPEN_CHALLENGE = 'open_challenge'
    START_CHALLENGE = 'start_challenge'
    CLOSE_POPUP = 'close_popup'


@dataclass
class Observation:
    """One frame, in 1280x720 pixels. The positions are where what was seen lies (EAB leaves them None unless seen)."""
    screen_state: ScreenState = ScreenState.UNKNOWN
    fever_ready: bool = False
    is_resting: bool = False
    bag_full_indicator: bool = False
    upgrade_available: bool = False
    upgrade_new_badge: bool = False
    challenge_ready: bool = False
    fever_button_pos: Optional[Point] = None
    bag_button_pos: Optional[Point] = None
    upgrade_button_pos: Optional[Point] = None
    challenge_button_pos: Optional[Point] = None
    confirm_button_pos: Optional[Point] = None
    details: dict = field(default_factory=dict)


class EventPerception(Protocol):
    def classify(self, image) -> Observation: ...

    def first_upgrade_card(self, image): ...

    def card_changed(self, before, after) -> bool: ...
