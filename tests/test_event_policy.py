"""The event's decisions (eabmobile/event/policy.py): EAB's MinigamePolicy, rule by rule. Standard library only."""
import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'resource-project' / 'agent'))
from eabmobile.event.perception import Action, Observation, ScreenState as S
from eabmobile.event.policy import EventPolicy
from eabmobile.event.settings import EventSettings

ACTIVE = dict(fever_button_pos=(1031, 650), bag_button_pos=(892, 650))


def on(state, **flags):
    return Observation(screen_state=state, **ACTIVE, **flags)


class Screens(unittest.TestCase):
    def setUp(self):
        self.policy = EventPolicy(EventSettings(), start_time=0.0)

    def decide(self, observation, now=10.0):
        return self.policy.decide(observation, now).action

    def test_a_popup_is_closed_and_an_open_window_is_worked_where_it_stands(self):
        for state in (S.CONFIRM_POPUP, S.REWARD_POPUP, S.CHALLENGE_RESULT, S.CHALLENGE_FAILED):
            with self.subTest(state=state):
                self.assertEqual(self.policy.decide(Observation(screen_state=state), 0.0), (Action.CLOSE_POPUP, state.value))
        self.assertEqual(self.decide(Observation(screen_state=S.BAG_OPEN)), Action.CLEAR_BAG)
        self.assertEqual(self.decide(Observation(screen_state=S.UPGRADE_OPEN)), Action.PERFORM_UPGRADE)
        self.assertEqual(self.decide(Observation(screen_state=S.CHALLENGE_OPEN)), Action.START_CHALLENGE)
        self.assertEqual(self.policy.decide(Observation(screen_state=S.CHALLENGE_RUNNING), 0.0).reason, 'challenge_running')
        self.assertEqual(self.policy.decide(Observation(), 0.0), (Action.WAIT, 'unknown_screen'))

    def test_the_bag_is_looked_at_when_its_interval_has_passed(self):
        self.assertEqual(self.decide(on(S.MAIN_ACTIVE), now=299.9), Action.WAIT)
        self.assertEqual(self.policy.decide(on(S.MAIN_ACTIVE), 300.0), (Action.CHECK_BAG, 'periodic_bag_check'))
        self.assertEqual(self.policy.seconds_until_next_bag_check(0.0), 300.0)
        self.policy.mark_bag_checked(300.0)
        self.assertEqual(self.decide(on(S.MAIN_ACTIVE), now=599.0), Action.WAIT)
        self.assertEqual(self.decide(on(S.MAIN_ACTIVE), now=600.0), Action.CHECK_BAG)
        self.assertEqual(self.policy.seconds_until_next_bag_check(350.0), 250.0)
        self.assertEqual(self.policy.seconds_until_next_bag_check(650.0), 0.0)

    def test_the_interval_is_the_option_s(self):
        policy = EventPolicy(EventSettings(bag_check_minutes=1), start_time=0.0)
        self.assertEqual(policy.decide(on(S.MAIN_ACTIVE), 59.0).action, Action.WAIT)
        self.assertEqual(policy.decide(on(S.MAIN_ACTIVE), 60.0).action, Action.CHECK_BAG)

    def test_a_full_bag_is_emptied_at_once_whatever_the_clock_says(self):
        self.assertEqual(self.policy.decide(on(S.BAG_FULL), 1.0), (Action.CHECK_BAG, 'bag_full_detected'))
        self.assertEqual(self.policy.decide(on(S.MAIN_ACTIVE, bag_full_indicator=True), 1.0).action, Action.CHECK_BAG)
        self.assertEqual(self.policy.decide(on(S.MAIN_FEVER_ACTIVE, bag_full_indicator=True), 1.0).action, Action.CHECK_BAG)

    def test_the_fever_is_used_when_ready_unless_the_character_rests(self):
        ready = on(S.MAIN_ACTIVE, fever_ready=True)
        self.assertEqual(self.policy.decide(ready, 1.0), (Action.ACTIVATE_FEVER, 'fever_ready'))
        self.assertEqual(self.policy.decide(on(S.BAG_FULL, fever_ready=True), 1.0).action, Action.CHECK_BAG)   # the bag first
        self.assertEqual(self.policy.decide(on(S.MAIN_RESTING, fever_ready=True), 1.0), (Action.WAIT, 'resting_skip_fever'))
        self.assertEqual(self.policy.decide(on(S.MAIN_ACTIVE, fever_ready=True, is_resting=True), 1.0).reason, 'resting_skip_fever')
        # while the fever runs the button is not pressed again, ready or not
        self.assertEqual(self.decide(on(S.MAIN_FEVER_ACTIVE, fever_ready=True)), Action.WAIT)
        off = EventPolicy(EventSettings(auto_fever=False), start_time=0.0)
        self.assertEqual(off.decide(ready, 1.0), (Action.WAIT, 'idle'))

    def test_a_fever_that_did_not_start_is_not_tried_again_until_its_backoff_is_over(self):
        self.policy.mark_fever_no_effect(10.0, 20.0)
        self.assertTrue(self.policy.is_fever_in_backoff(29.9)); self.assertFalse(self.policy.is_fever_in_backoff(30.0))
        self.assertEqual(self.policy.decide(on(S.MAIN_ACTIVE, fever_ready=True), 20.0), (Action.WAIT, 'fever_backoff'))
        self.assertEqual(self.policy.decide(on(S.MAIN_ACTIVE, fever_ready=True), 30.0).action, Action.ACTIVATE_FEVER)
        self.policy.mark_fever_no_effect(40.0, 20.0); self.policy.clear_fever_backoff()
        self.assertFalse(self.policy.is_fever_in_backoff(41.0))

    def test_the_upgrade_drawer_opens_for_an_arrow(self):
        arrow = on(S.MAIN_ACTIVE, upgrade_available=True)
        self.assertEqual(self.policy.decide(arrow, 1.0), (Action.OPEN_UPGRADE, 'upgrade_available'))
        self.assertEqual(self.decide(on(S.MAIN_FEVER_ACTIVE, upgrade_available=True)), Action.WAIT)
        off = EventPolicy(EventSettings(auto_upgrade=False), start_time=0.0)
        self.assertEqual(off.decide(arrow, 1.0), (Action.WAIT, 'idle'))

    def test_the_n_badge_opens_the_drawer_once_before_anything_else(self):
        """EAB v1.8.2: "메인 화면 왼쪽 모루 아이콘에 N 배지가 표시되면 가방 판매나 피버 발동 등 다른 작업보다 먼저". Once
        while the badge stays; again when it went away and came back; not during the sell-count wait."""
        badge = on(S.BAG_FULL, upgrade_new_badge=True, fever_ready=True)
        self.assertEqual(self.policy.decide(badge, 1.0), (Action.OPEN_UPGRADE, 'upgrade_new_badge'))
        self.policy.mark_upgrade_new_checked()
        self.assertEqual(self.policy.decide(badge, 2.0), (Action.CHECK_BAG, 'bag_full_detected'))   # the bag comes next
        self.assertEqual(self.policy.decide(on(S.MAIN_ACTIVE, upgrade_new_badge=True), 3.0).action, Action.WAIT)
        self.policy.decide(on(S.MAIN_ACTIVE), 4.0)   # the badge is gone: the next one is looked at again
        self.assertEqual(self.policy.decide(on(S.MAIN_ACTIVE, upgrade_new_badge=True), 5.0).action, Action.OPEN_UPGRADE)
        self.assertEqual(self.decide(on(S.MAIN_FEVER_ACTIVE, upgrade_new_badge=True)), Action.WAIT)
        off = EventPolicy(EventSettings(auto_upgrade=False), start_time=0.0)
        self.assertEqual(off.decide(on(S.MAIN_ACTIVE, upgrade_new_badge=True), 1.0), (Action.WAIT, 'idle'))

    def test_after_the_drawer_was_closed_for_lack_of_gold_it_opens_again_after_the_configured_sells(self):
        self.policy.mark_upgrade_unavailable()
        self.assertTrue(self.policy.is_upgrade_in_backoff())
        self.assertEqual(self.decide(on(S.MAIN_ACTIVE, upgrade_available=True)), Action.WAIT)
        self.assertEqual(self.decide(on(S.MAIN_ACTIVE, upgrade_new_badge=True)), Action.WAIT)
        self.assertFalse(self.policy.record_bag_sell()); self.assertFalse(self.policy.record_bag_sell())
        self.assertTrue(self.policy.record_bag_sell())   # the third sell (EAB's default of 3)
        self.assertFalse(self.policy.is_upgrade_in_backoff())
        self.assertFalse(self.policy.upgrade_new_checked)
        self.assertFalse(self.policy.record_bag_sell())   # not waiting any more: nothing to unlock
        zero = EventPolicy(EventSettings(upgrade_retry_sells=0), start_time=0.0)
        zero.mark_upgrade_unavailable()
        self.assertFalse(zero.record_bag_sell()); self.assertTrue(zero.is_upgrade_in_backoff())
        one = EventPolicy(EventSettings(upgrade_retry_sells=1), start_time=0.0)
        one.mark_upgrade_unavailable()
        self.assertTrue(one.record_bag_sell())

    def test_the_challenge_is_opened_when_its_four_lights_are_on(self):
        ready = on(S.MAIN_ACTIVE, challenge_ready=True)
        self.assertEqual(self.policy.decide(ready, 1.0), (Action.OPEN_CHALLENGE, 'challenge_ready'))
        self.assertEqual(self.policy.decide(on(S.MAIN_RESTING, challenge_ready=True), 1.0).action, Action.OPEN_CHALLENGE)
        self.assertEqual(self.decide(on(S.MAIN_FEVER_ACTIVE, challenge_ready=True)), Action.WAIT)
        self.assertEqual(self.decide(on(S.BAG_FULL, challenge_ready=True)), Action.CHECK_BAG)   # the bag first
        off = EventPolicy(EventSettings(auto_challenge=False), start_time=0.0)
        self.assertEqual(off.decide(ready, 1.0), (Action.WAIT, 'idle'))

    def test_the_challenge_waits_after_it_was_opened_and_longer_after_a_failure(self):
        ready = on(S.MAIN_ACTIVE, challenge_ready=True)
        self.policy.mark_challenge_backoff(10.0, 15.0)
        self.assertTrue(self.policy.is_challenge_in_backoff(24.9))
        self.assertEqual(self.policy.decide(ready, 24.9), (Action.WAIT, 'idle'))   # passed over like an idle screen
        self.assertEqual(self.policy.decide(ready, 25.0).action, Action.OPEN_CHALLENGE)
        self.policy.mark_challenge_failed(30.0, 15.0)
        self.assertEqual(self.policy.decide(ready, 100.0), (Action.WAIT, 'idle'))   # the wait outlasts its seconds
        self.assertTrue(self.policy.record_upgrade_cycle_completed())   # one cycle with an upgrade (the default)
        self.assertFalse(self.policy.record_upgrade_cycle_completed())   # not waiting any more
        self.assertEqual(self.policy.decide(ready, 100.0).action, Action.OPEN_CHALLENGE)

    def test_after_a_failure_with_zero_cycles_the_challenge_is_not_tried_again(self):
        self.policy = EventPolicy(EventSettings(challenge_retry_upgrades=0), start_time=0.0)
        self.policy.mark_challenge_failed(30.0, 15.0)
        self.assertFalse(self.policy.record_upgrade_cycle_completed())
        self.assertEqual(self.policy.decide(on(S.MAIN_ACTIVE, challenge_ready=True), 100.0).action, Action.WAIT)
        self.policy.clear_challenge_backoff()   # a challenge that succeeded
        self.assertEqual(self.policy.decide(on(S.MAIN_ACTIVE, challenge_ready=True), 100.0).action, Action.OPEN_CHALLENGE)

    def test_two_cycles_when_so_configured(self):
        self.policy = EventPolicy(EventSettings(challenge_retry_upgrades=2), start_time=0.0)
        self.policy.mark_challenge_failed(30.0, 15.0)
        self.assertFalse(self.policy.record_upgrade_cycle_completed())
        self.assertTrue(self.policy.record_upgrade_cycle_completed())

    def test_the_order_of_eab_s_rules(self):
        """EAB's order: a full bag, the bag's interval, the fever, the challenge, the upgrade arrow. A fever that is
        ready but held back (its own wait) holds the whole screen back: EAB returns there, it does not go on."""
        busy = on(S.MAIN_ACTIVE, fever_ready=True, challenge_ready=True, upgrade_available=True)
        self.assertEqual(self.policy.decide(busy, 300.0), (Action.CHECK_BAG, 'periodic_bag_check'))
        self.assertEqual(self.policy.decide(busy, 1.0).action, Action.ACTIVATE_FEVER)
        held = on(S.MAIN_ACTIVE, fever_ready=True, challenge_ready=True, upgrade_available=True)
        self.policy.mark_fever_no_effect(0.0, 100.0)
        self.assertEqual(self.policy.decide(held, 1.0), (Action.WAIT, 'fever_backoff'))
        resting = on(S.MAIN_RESTING, fever_ready=True, challenge_ready=True, upgrade_available=True)
        self.assertEqual(self.policy.decide(resting, 1.0), (Action.WAIT, 'resting_skip_fever'))
        no_fever = on(S.MAIN_ACTIVE, challenge_ready=True, upgrade_available=True)
        self.assertEqual(self.policy.decide(no_fever, 1.0).action, Action.OPEN_CHALLENGE)
        self.policy.mark_challenge_backoff(0.0, 100.0)
        self.assertEqual(self.policy.decide(no_fever, 1.0), (Action.OPEN_UPGRADE, 'upgrade_available'))
        self.policy.mark_upgrade_unavailable()
        self.assertEqual(self.policy.decide(no_fever, 1.0), (Action.WAIT, 'idle'))

    def test_the_first_decision_starts_the_bag_clock(self):
        policy = EventPolicy(EventSettings())
        self.assertFalse(policy.is_bag_check_due(1000.0))
        policy.decide(on(S.MAIN_ACTIVE), 100.0)
        self.assertFalse(policy.is_bag_check_due(399.9)); self.assertTrue(policy.is_bag_check_due(400.0))


if __name__ == '__main__':
    unittest.main()
