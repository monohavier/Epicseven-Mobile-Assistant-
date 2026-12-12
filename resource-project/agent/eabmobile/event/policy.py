"""The decisions of the event runner: EAB MinigamePolicy (src/event/events/minigame/policy.py). Standard library only.
EAB's STOP is not made here: a run ends by a stop or by an error, never by a decision."""
from typing import NamedTuple

from .perception import Action, Observation, ScreenState
from .settings import EventSettings

MAIN_STATES = (ScreenState.MAIN_ACTIVE, ScreenState.MAIN_RESTING, ScreenState.MAIN_FEVER_ACTIVE, ScreenState.BAG_FULL)


class Decision(NamedTuple):
    """What to do next, and why (the reason goes to the log)."""
    action: Action
    reason: str


class EventPolicy:
    """Schedules the bag checks, the fever, the upgrades and the challenges; each with its waits."""

    def __init__(self, settings: EventSettings, start_time=None):
        self.config = settings
        self.last_bag_check_at = start_time
        self.fever_backoff_until = None
        self.upgrade_waiting_for_sells = False
        self.sells_since_upgrade_close = 0
        self.upgrade_new_checked = False
        self.challenge_backoff_until = None
        self.challenge_waiting_for_upgrades = False
        self.upgrade_cycles_since_challenge_fail = 0

    def is_bag_check_due(self, now: float) -> bool:
        """EAB: the periodic bag check is due once its interval has passed since the last check. Before the first
        decision it is not due (last_bag_check_at may still be None; decide sets it)."""
        if self.last_bag_check_at is None:
            return False
        return (now - self.last_bag_check_at) >= self.config.bag_check_interval_sec

    def seconds_until_next_bag_check(self, now: float) -> float:
        if self.last_bag_check_at is None:
            return self.config.bag_check_interval_sec
        return max(0.0, self.config.bag_check_interval_sec - (now - self.last_bag_check_at))

    def mark_bag_checked(self, now: float) -> None:
        self.last_bag_check_at = now

    def is_fever_in_backoff(self, now: float) -> bool:
        return self.fever_backoff_until is not None and now < self.fever_backoff_until

    def mark_fever_no_effect(self, now: float, seconds: float) -> None:
        """A tap that did not activate the fever (the character rests): no tap again for `seconds`."""
        self.fever_backoff_until = now + seconds

    def clear_fever_backoff(self) -> None:
        self.fever_backoff_until = None

    def is_upgrade_in_backoff(self) -> bool:
        """EAB: the upgrade drawer is not opened again until enough bag sells were made since it was closed."""
        return self.upgrade_waiting_for_sells

    def mark_upgrade_unavailable(self) -> None:
        self.upgrade_waiting_for_sells = True
        self.sells_since_upgrade_close = 0

    def record_bag_sell(self) -> bool:
        """A bag sell was made. True when the upgrade's wait is over (the drawer is looked at again)."""
        if not self.upgrade_waiting_for_sells:
            return False
        if self.config.upgrade_retry_sells <= 0:
            return False
        self.sells_since_upgrade_close += 1
        if self.sells_since_upgrade_close >= self.config.upgrade_retry_sells:
            self.upgrade_waiting_for_sells = False
            self.sells_since_upgrade_close = 0
            self.upgrade_new_checked = False
            return True
        return False

    def clear_upgrade_backoff(self) -> None:
        self.upgrade_waiting_for_sells = False
        self.sells_since_upgrade_close = 0
        self.upgrade_new_checked = False

    def mark_upgrade_new_checked(self) -> None:
        """The drawer was opened for the N badge: not again while the badge stays."""
        self.upgrade_new_checked = True

    def is_challenge_in_backoff(self, now: float) -> bool:
        """EAB: no challenge again while the wait after the last one lasts, nor after a failure until the upgrades."""
        return self.challenge_waiting_for_upgrades or (
            self.challenge_backoff_until is not None and now < self.challenge_backoff_until)

    def mark_challenge_backoff(self, now: float, seconds: float) -> None:
        self.challenge_backoff_until = now + seconds

    def mark_challenge_failed(self, now: float, seconds: float) -> None:
        """The promotion challenge failed: none again until the configured number of upgrade cycles was completed."""
        self.challenge_waiting_for_upgrades = True
        self.upgrade_cycles_since_challenge_fail = 0
        self.challenge_backoff_until = now + seconds

    def record_upgrade_cycle_completed(self) -> bool:
        """A visit to the drawer with at least one upgrade ended. True when a failed challenge may be tried again."""
        if not self.challenge_waiting_for_upgrades:
            return False
        if self.config.challenge_retry_upgrades <= 0:
            return False
        self.upgrade_cycles_since_challenge_fail += 1
        if self.upgrade_cycles_since_challenge_fail >= self.config.challenge_retry_upgrades:
            self.challenge_waiting_for_upgrades = False
            self.upgrade_cycles_since_challenge_fail = 0
            self.challenge_backoff_until = None
            return True
        return False

    def clear_challenge_backoff(self) -> None:
        self.challenge_backoff_until = None
        self.challenge_waiting_for_upgrades = False
        self.upgrade_cycles_since_challenge_fail = 0

    def decide(self, observation: Observation, now: float) -> Decision:
        """EAB MinigamePolicy.decide: the next action, the first of EAB's rules that holds."""
        if self.last_bag_check_at is None:
            self.last_bag_check_at = now

        state = observation.screen_state

        if state in (ScreenState.CONFIRM_POPUP, ScreenState.REWARD_POPUP, ScreenState.CHALLENGE_RESULT,
                     ScreenState.CHALLENGE_FAILED):
            return Decision(Action.CLOSE_POPUP, state.value)

        if state == ScreenState.BAG_OPEN:
            return Decision(Action.CLEAR_BAG, 'bag_open')

        if state == ScreenState.UPGRADE_OPEN:
            return Decision(Action.PERFORM_UPGRADE, 'upgrade_open')

        if state == ScreenState.CHALLENGE_OPEN:
            return Decision(Action.START_CHALLENGE, 'challenge_open')

        if state == ScreenState.CHALLENGE_RUNNING:
            return Decision(Action.WAIT, 'challenge_running')

        if state == ScreenState.UNKNOWN:
            return Decision(Action.WAIT, 'unknown_screen')

        if state in MAIN_STATES and not observation.upgrade_new_badge:
            self.upgrade_new_checked = False

        if (self.config.auto_upgrade and observation.upgrade_new_badge
                and state in (ScreenState.MAIN_ACTIVE, ScreenState.MAIN_RESTING, ScreenState.BAG_FULL)
                and not self.upgrade_new_checked and not self.is_upgrade_in_backoff()):
            return Decision(Action.OPEN_UPGRADE, 'upgrade_new_badge')

        if state == ScreenState.BAG_FULL or observation.bag_full_indicator:
            return Decision(Action.CHECK_BAG, 'bag_full_detected')

        if self.is_bag_check_due(now):
            return Decision(Action.CHECK_BAG, 'periodic_bag_check')

        if self.config.auto_fever and observation.fever_ready and state != ScreenState.MAIN_FEVER_ACTIVE:
            if observation.is_resting or state == ScreenState.MAIN_RESTING:
                return Decision(Action.WAIT, 'resting_skip_fever')
            if self.is_fever_in_backoff(now):
                return Decision(Action.WAIT, 'fever_backoff')
            return Decision(Action.ACTIVATE_FEVER, 'fever_ready')

        if (self.config.auto_challenge and observation.challenge_ready
                and state in (ScreenState.MAIN_ACTIVE, ScreenState.MAIN_RESTING) and not self.is_challenge_in_backoff(now)):
            return Decision(Action.OPEN_CHALLENGE, 'challenge_ready')

        if (self.config.auto_upgrade and observation.upgrade_available
                and state in (ScreenState.MAIN_ACTIVE, ScreenState.MAIN_RESTING) and not self.is_upgrade_in_backoff()):
            return Decision(Action.OPEN_UPGRADE, 'upgrade_available')

        return Decision(Action.WAIT, 'idle')
