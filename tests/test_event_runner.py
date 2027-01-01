"""The event port's runner (eabmobile/event/runner.py) on a scripted game: what each capture shows is decided by the
test, and every tap is written down with the time it was made. The expectations are EAB's bot's behaviour (EAB
tests/event/test_minigame_event.py, TestMinigameEventBot) and this port's own rules: a tap only on the frame just
captured, a stop seen at once, a capture tried three times, a slice at most four minutes. Standard library only."""
import sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'resource-project' / 'agent'))
from eabmobile.errors import Reason
from eabmobile.event.layout import event_config, event_layout
from eabmobile.event.perception import Observation, ScreenState as S
from eabmobile.event.runner import SLICE_SECONDS, UNKNOWN_AFTER_SEEN, EventRunner
from eabmobile.event.settings import EventSettings
from eabmobile.journal import Journal
from eabmobile.machine import RunState
from eabmobile.ports import Frame

BAG, FEVER, MISSION = (892, 650), (1031, 650), (1116, 131)
SELL_ALL, CLOSE, UPGRADE, FIRST, UPGRADE_CLOSE = (640, 626), (640, 692), (66, 456), (148, 628), (320, 180)
CHALLENGE, START, RESULT_OK, RESULT_FAIL = (640, 130), (640, 632), (640, 518), (580, 516)


def on(state, **flags):
    return Observation(screen_state=state, fever_button_pos=FEVER, bag_button_pos=BAG, **flags)


MAIN, RESTING, RUNNING, UNKNOWN = on(S.MAIN_ACTIVE), on(S.MAIN_RESTING), on(S.CHALLENGE_RUNNING), Observation()
STORAGE = on(S.BAG_OPEN, confirm_button_pos=SELL_ALL, details={'sell_button_active': True})
EMPTY_STORAGE = on(S.BAG_OPEN, details={'sell_button_active': False})


def drawer(card):
    """The upgrade drawer. A cost in red is not looked for (EAB v1.8.12 took that reading out): a tap that cannot be
    paid for simply leaves the card as it was."""
    return on(S.UPGRADE_OPEN, confirm_button_pos=FIRST, details={'card': card})


def main(challenge=False, arrow=False, badge=False, fever=False):
    return on(S.MAIN_ACTIVE, challenge_ready=challenge, challenge_button_pos=CHALLENGE if challenge else None,
              upgrade_available=arrow, upgrade_new_badge=badge, upgrade_button_pos=UPGRADE if arrow or badge else None,
              fever_ready=fever)


class Clock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds


class Game:
    """The minigame. `screen` is what every capture shows: an observation, or a function giving it (it may raise).
    `on_tap(x, y)` is told of every tap. `stop_at` is the second from which the user's stop is asked for."""

    def __init__(self, screen, stop_at=None):
        self.clock = Clock()
        self.screen, self.taps, self.captures, self.stop_at = screen, [], 0, stop_at
        self.last = self.on_tap = None

    def capture(self):
        self.captures += 1
        assert self.captures < 200_000, 'the run makes no progress: looked at the screen 200,000 times'
        shown = self.screen() if callable(self.screen) else self.screen
        if isinstance(shown, Exception):
            raise shown
        self.last = Frame(self.captures, self.clock.now(), 1280, 720, shown)
        return self.last

    def tap(self, x, y, frame):
        assert frame is self.last, 'a tap on a frame other than the last capture'
        self.taps.append((x, y, round(self.clock.now(), 3)))
        if self.on_tap:
            self.on_tap(x, y)

    def swipe(self, *args):
        raise AssertionError('the event never swipes')

    def stop_requested(self):
        return self.stop_at is not None and self.clock.now() >= self.stop_at


class See:
    """The reader of a scripted game: the frame's token is the observation; a drawer's first card is its number."""

    @staticmethod
    def classify(image):
        return image

    @staticmethod
    def first_upgrade_card(image):
        return image.details.get('card', 0)

    @staticmethod
    def card_changed(before, after):
        return before != after


class Run(unittest.TestCase):
    """One run of a scripted game, slice by slice as the host calls, until it ends."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.journal = Journal(Path(self._tmp.name) / 'journal.jsonl')

    def tearDown(self):
        self._tmp.cleanup()

    def play(self, game, settings=None, config=None, slices=2000, stop_at=None):
        """The runner after its run ended, and how many slices the host was given. `stop_at`: the second at which
        the user presses stop."""
        if stop_at is not None:
            game.stop_at = stop_at
        runner = EventRunner(settings or EventSettings(), game, See(), self.journal, game.clock, config=config)
        calls = 0
        while runner.advance():
            calls += 1
            self.assertLess(calls, slices, 'the run does not end')
        return runner, calls

    def points(self, game):
        return [(x, y) for x, y, _ in game.taps]

    def times(self, game, point):
        return [t for x, y, t in game.taps if (x, y) == point]


class TheLoop(Run):
    def test_nothing_to_do_is_nothing_pressed(self):
        game = Game(MAIN, stop_at=100)
        runner, _ = self.play(game)
        self.assertEqual((runner.status.state, runner.status.reason), (RunState.CANCELLED, Reason.USER_STOP))
        self.assertEqual(game.taps, [])
        # looked at every two seconds (EAB's poll) for a hundred seconds, and the stop ended it there
        self.assertAlmostEqual(game.clock.now(), 100, delta=0.11)
        self.assertAlmostEqual(game.captures * 2, 100, delta=2.1)

    def test_a_slice_is_at_most_four_minutes_and_the_run_goes_on_where_it_was(self):
        game = Game(MAIN, stop_at=1000)
        runner, calls = self.play(game, settings=EventSettings(bag_check_minutes=100))   # nothing due: the idle loop
        self.assertEqual((calls, game.taps), (4, []))   # handed back at 240, 480, 720 and 960 seconds; ended at 1000
        self.assertEqual(runner.status.reason, Reason.USER_STOP)   # the loop has no end but a stop

    def test_control_is_handed_back_in_the_middle_of_a_wait_and_what_follows_is_still_right(self):
        """A challenge run lasts minutes; the slices end inside the wait, and the result is still closed on a fresh look."""
        game = Game(lambda: RUNNING if game.clock.now() < 600 else on(S.CHALLENGE_RESULT, confirm_button_pos=RESULT_OK), stop_at=620)
        game.on_tap = lambda x, y: setattr(game, 'screen', MAIN) if (x, y) == RESULT_OK else None
        runner, calls = self.play(game, settings=EventSettings(bag_check_minutes=100))
        self.assertEqual(game.taps, [(RESULT_OK[0], RESULT_OK[1], 600.0)])
        self.assertEqual(calls, 2)   # handed back at 240 and 480 seconds, inside the wait
        self.assertEqual(runner.status.reason, Reason.USER_STOP)

    def test_a_stop_in_the_middle_of_a_long_wait_ends_the_run_at_once(self):
        game = Game(RUNNING, stop_at=600.5)
        runner, _ = self.play(game)
        self.assertEqual((runner.status.state, game.taps), (RunState.CANCELLED, []))
        self.assertLessEqual(game.clock.now(), 600.7)

    def test_a_ended_runner_stays_ended(self):
        game = Game(MAIN, stop_at=0)
        runner = EventRunner(EventSettings(), game, See(), self.journal, game.clock)
        self.assertFalse(runner.advance())
        self.assertTrue(runner.terminal)
        self.assertFalse(runner.advance())
        self.assertEqual(len(self.journal.read()), 2)   # the session's start and its finish


class TheBag(Run):
    def sold(self):
        game = Game(MAIN)
        game.on_tap = lambda x, y: setattr(game, 'screen', STORAGE if (x, y) == BAG else MAIN if (x, y) in (SELL_ALL, CLOSE) else game.screen)
        return game

    def test_the_bag_is_looked_at_when_its_interval_has_passed_sold_and_the_missions_claimed(self):
        game = self.sold()
        runner, _ = self.play(game, settings=EventSettings(bag_check_minutes=1), stop_at=200)
        taps = game.taps
        self.assertEqual((taps[0][:2], taps[0][2]), (BAG, 60.0))
        self.assertEqual((taps[1][:2], taps[1][2]), (SELL_ALL, 60.5))
        # the mission box five times, half a second apart, on the frame that showed the main screen again
        self.assertEqual(taps[2:7], [(MISSION[0], MISSION[1], 61.0 + 0.5 * index) for index in range(5)])
        # the interval is counted from the sale, so the next look is a minute after it
        self.assertEqual([t for x, y, t in taps if (x, y) == BAG], [60.0, 121.0, 182.0])
        stats = runner.status.stats
        self.assertEqual((stats.bag_checks, stats.bag_clears, stats.mission_claims, stats.clicks), (3, 3, 3, 21))
        self.assertIn('가방 확인 3 · 일괄 판매 3 · 피버 0 · 업그레이드 0 · 도전 0(실패 0) · 미션 3 · 입력 21회', runner.status.summary())

    def test_a_full_bag_is_emptied_at_once(self):
        game = self.sold()
        game.screen = on(S.BAG_FULL)
        game.on_tap = lambda x, y: setattr(game, 'screen', STORAGE if (x, y) == BAG else MAIN)
        self.play(game, stop_at=10)
        self.assertEqual(game.taps[:2], [(BAG[0], BAG[1], 0.0), (SELL_ALL[0], SELL_ALL[1], 0.5)])

    def test_an_empty_storage_is_looked_at_again_then_closed_without_selling(self):
        game = Game(EMPTY_STORAGE, stop_at=20)
        game.on_tap = lambda x, y: setattr(game, 'screen', MAIN)
        runner, _ = self.play(game)
        self.assertEqual(game.taps, [(CLOSE[0], CLOSE[1], 0.4)])   # EAB looks again 0.4 s later first
        self.assertEqual((runner.status.stats.bag_clears, runner.status.stats.clicks), (0, 1))

    def test_a_storage_that_closed_by_itself_meanwhile_is_left_alone(self):
        game = Game(lambda: EMPTY_STORAGE if game.captures < 2 else MAIN, stop_at=20)
        runner, _ = self.play(game)
        self.assertEqual(game.taps, [])

    def test_a_sell_all_window_that_stays_is_closed_and_sold_again(self):
        """EAB: the window is looked for for five seconds; still there, the close area is pressed; still there, the
        next look sells again."""
        game = Game(STORAGE, stop_at=12)
        self.play(game)
        self.assertEqual([(x, y) for x, y, _ in game.taps[:3]], [SELL_ALL, CLOSE, SELL_ALL])
        self.assertAlmostEqual(game.taps[1][2] - game.taps[0][2], 5.5, delta=0.01)
        self.assertAlmostEqual(game.taps[2][2] - game.taps[1][2], 5.5, delta=0.01)


class TheFever(Run):
    def test_the_fever_button_is_pressed_when_ready_and_the_missions_claimed_once_the_fever_is_over(self):
        game = Game(main(fever=True), stop_at=20)
        game.on_tap = lambda x, y: setattr(game, 'screen', lambda: on(S.MAIN_FEVER_ACTIVE) if game.clock.now() < 10 else MAIN) \
            if (x, y) == FEVER else None
        runner, _ = self.play(game)
        # the main screen is looked at every two seconds (seen at 10.5), then the box five times, half a second apart
        self.assertEqual(game.taps, [(FEVER[0], FEVER[1], 0.0)] + [(MISSION[0], MISSION[1], 10.5 + 0.5 * index) for index in range(5)])
        self.assertEqual((runner.status.stats.fever_attempts, runner.status.stats.fever_activations), (1, 1))

    def test_a_button_that_went_out_counts_as_activated(self):
        game = Game(main(fever=True), stop_at=10)
        game.on_tap = lambda x, y: setattr(game, 'screen', MAIN) if (x, y) == FEVER else None
        runner, _ = self.play(game)
        self.assertEqual((runner.status.stats.fever_activations, runner.status.stats.mission_claims), (1, 1))
        self.assertEqual(game.taps[0], (FEVER[0], FEVER[1], 0.0))
        self.assertAlmostEqual(game.taps[1][2], 0.5)

    def test_a_fever_that_did_not_start_waits_out_its_twenty_seconds_before_it_is_tried_again(self):
        game = Game(main(fever=True), stop_at=70)
        runner, _ = self.play(game)
        taps = self.times(game, FEVER)
        self.assertEqual(len(taps), 3)
        self.assertAlmostEqual(taps[1] - taps[0], 23.3, delta=2.1)   # 0.5 after the tap, 3 s of looking, then 20 s
        self.assertAlmostEqual(taps[2] - taps[1], 23.3, delta=2.1)
        self.assertEqual((runner.status.stats.fever_no_effect_backoffs, runner.status.stats.fever_activations), (3, 0))
        self.assertEqual(self.times(game, MISSION), [])

    def test_the_fever_is_not_used_while_the_character_rests(self):
        game = Game(on(S.MAIN_RESTING, fever_ready=True), stop_at=10)
        runner, _ = self.play(game)
        self.assertEqual(game.taps, [])
        self.assertAlmostEqual(runner.status.stats.fever_rest_skips, 5, delta=1)

    def test_the_fever_option_off(self):
        game = Game(main(fever=True), stop_at=10)
        self.play(game, settings=EventSettings(auto_fever=False))
        self.assertEqual(game.taps, [])


class Popups(Run):
    def test_a_level_up_popup_is_closed_by_the_close_area(self):
        game = Game(on(S.REWARD_POPUP, confirm_button_pos=CLOSE), stop_at=5)
        game.on_tap = lambda x, y: setattr(game, 'screen', MAIN)
        self.play(game)
        self.assertEqual(game.taps, [(CLOSE[0], CLOSE[1], 0.0)])


class Upgrades(Run):
    def one_visit(self, effect=True, visits=30):
        """A game that shows the arrow, a drawer whose first card changes when tapped (`effect`), and closes to a
        main screen without the arrow."""
        game = Game(main(arrow=True))
        cards = [0]

        def tapped(x, y):
            if (x, y) == UPGRADE:
                game.screen = drawer(0)
            elif (x, y) == FIRST:
                if effect:
                    cards[0] += 1
                game.screen = drawer(cards[0])
            elif (x, y) == UPGRADE_CLOSE:
                game.screen = MAIN
        game.on_tap = tapped
        return game, dict(event_config(), max_upgrades_per_visit=visits)

    def taps_of(self, game, point):
        return [t for x, y, t in game.taps if (x, y) == point]

    def test_upgrades_are_made_from_the_left_as_long_as_they_take_until_the_visit_s_limit(self):
        # each one counts a second after its change was first seen (EAB v1.8.12: the change must last); the next is
        # tapped the moment the one before counted, and with the visit's limit reached the drawer closes at once
        game, config = self.one_visit(visits=2)
        runner, _ = self.play(game, config=config, stop_at=12)
        self.assertEqual(game.taps, [(UPGRADE[0], UPGRADE[1], 0.0), (FIRST[0], FIRST[1], 0.5), (FIRST[0], FIRST[1], 2.0),
                                    (UPGRADE_CLOSE[0], UPGRADE_CLOSE[1], 3.5)])
        self.assertEqual(runner.status.stats.upgrades_completed, 2)

    def test_a_tap_without_effect_closes_the_drawer_after_eab_s_three_and_a_half_seconds(self):
        game, config = self.one_visit(effect=False)
        runner, _ = self.play(game, config=config, stop_at=12)
        # EAB's three and a half seconds are counted from after the tap's own delay, and looked at every 0.4: 4.5
        self.assertEqual(game.taps, [(UPGRADE[0], UPGRADE[1], 0.0), (FIRST[0], FIRST[1], 0.5), (UPGRADE_CLOSE[0], UPGRADE_CLOSE[1], 4.5)])
        self.assertEqual(runner.status.stats.upgrades_completed, 0)

    def test_a_change_that_does_not_last_a_second_is_not_an_upgrade(self):
        # the card changes the moment it is tapped and is itself again soon after: an animation, not an upgrade
        # (EAB v1.8.12 counted a change seen once). Not counted; the drawer is closed at EAB's deadline, saying so.
        game, config = self.one_visit(visits=30)
        tapped_at = []

        def tapped(x, y):
            if (x, y) == UPGRADE:
                game.screen = drawer(0)
            elif (x, y) == FIRST:
                tapped_at.append(game.clock.now())
                game.screen = lambda: drawer(1 if game.clock.now() - tapped_at[-1] < 0.6 else 0)
            elif (x, y) == UPGRADE_CLOSE:
                game.screen = MAIN
        game.on_tap = tapped
        with self.assertLogs('eabmobile.event', level='INFO') as logs:
            runner, _ = self.play(game, config=config, stop_at=12)
        self.assertEqual(game.taps, [(UPGRADE[0], UPGRADE[1], 0.0), (FIRST[0], FIRST[1], 0.5), (UPGRADE_CLOSE[0], UPGRADE_CLOSE[1], 4.5)])
        self.assertEqual(runner.status.stats.upgrades_completed, 0)
        self.assertTrue(any('변화가 유지되지 않아' in line for line in logs.output), logs.output)

    def test_a_change_first_seen_at_the_deadline_still_gets_its_full_second(self):
        # the card changes just before the look that would close the drawer (the deadline): the whole second is
        # given from there (EAB: "a change first seen near the deadline still needs a full second to settle")
        game, config = self.one_visit(visits=1)
        tapped_at = []

        def tapped(x, y):
            if (x, y) == UPGRADE:
                game.screen = drawer(0)
            elif (x, y) == FIRST:
                tapped_at.append(game.clock.now())
                game.screen = lambda: drawer(1 if game.clock.now() - tapped_at[-1] >= 3.8 else 0)
            elif (x, y) == UPGRADE_CLOSE:
                game.screen = MAIN
        game.on_tap = tapped
        runner, _ = self.play(game, config=config, stop_at=12)
        # looks fall at 1.0, 1.4, …, 4.2, then at the deadline 4.5 (3.8 s after the tap was 4.3): first seen there,
        # counted at 5.5
        self.assertEqual(game.taps, [(UPGRADE[0], UPGRADE[1], 0.0), (FIRST[0], FIRST[1], 0.5), (UPGRADE_CLOSE[0], UPGRADE_CLOSE[1], 5.5)])
        self.assertEqual(runner.status.stats.upgrades_completed, 1)

    def test_an_unknown_screen_while_the_change_is_confirmed_undoes_the_confirmation(self):
        # the card had changed, then a screen that cannot be named came over, and the card is itself again: nothing
        # is counted on the strength of that one change (EAB v1.8.12)
        game, config = self.one_visit(visits=30)

        def tapped(x, y):
            if (x, y) == UPGRADE:
                game.screen = drawer(0)
            elif (x, y) == FIRST:
                since = game.captures

                def later():
                    looks = game.captures - since
                    return drawer(1) if looks == 1 else UNKNOWN if looks == 2 else drawer(0)
                game.screen = later
            elif (x, y) == UPGRADE_CLOSE:
                game.screen = MAIN
        game.on_tap = tapped
        runner, _ = self.play(game, config=config, stop_at=12)
        self.assertEqual(game.taps, [(UPGRADE[0], UPGRADE[1], 0.0), (FIRST[0], FIRST[1], 0.5), (UPGRADE_CLOSE[0], UPGRADE_CLOSE[1], 4.5)])
        self.assertEqual(runner.status.stats.upgrades_completed, 0)

    def test_after_a_screen_that_cannot_be_named_the_change_is_given_a_new_second(self):
        # changed, then what cannot be named, then changed again: the second runs from that second seeing (EAB
        # v1.8.12) — the one change seen before what came over is not half a confirmation
        game, config = self.one_visit(visits=1)

        def tapped(x, y):
            if (x, y) == UPGRADE:
                game.screen = drawer(0)
            elif (x, y) == FIRST:
                since = game.captures

                def later():
                    return UNKNOWN if game.captures - since == 2 else drawer(1)
                game.screen = later
            elif (x, y) == UPGRADE_CLOSE:
                game.screen = MAIN
        game.on_tap = tapped
        runner, _ = self.play(game, config=config, stop_at=12)
        # looks: changed at 1.0, unknown at 2.0, changed at 2.4 — the second starts there —, counted at 3.4
        self.assertEqual(game.taps, [(UPGRADE[0], UPGRADE[1], 0.0), (FIRST[0], FIRST[1], 0.5), (UPGRADE_CLOSE[0], UPGRADE_CLOSE[1], 3.4)])
        self.assertEqual(runner.status.stats.upgrades_completed, 1)

    def test_a_drawer_that_gives_way_to_the_main_screen_after_an_upgrade_still_completes_the_cycle(self):
        # the second tap closed the drawer by itself (no close of ours): the visit still counts as a cycle, so the
        # challenge a failure had put off is opened again (EAB)
        ready_arrow = main(challenge=True, arrow=True)
        game = Game(on(S.CHALLENGE_FAILED, confirm_button_pos=RESULT_FAIL), stop_at=12)
        taps = []

        def tapped(x, y):
            if (x, y) == RESULT_FAIL:
                game.screen = ready_arrow
            elif (x, y) == UPGRADE:
                game.screen = drawer(0)
            elif (x, y) == FIRST:
                taps.append(FIRST)
                game.screen = main(challenge=True) if len(taps) == 2 else drawer(1)
            elif (x, y) == CHALLENGE:
                game.screen = on(S.CHALLENGE_OPEN, confirm_button_pos=CLOSE, details={'popup_challenge_ready': False})
        game.on_tap = tapped
        runner, _ = self.play(game, config=dict(event_config(), max_upgrades_per_visit=2))
        self.assertEqual(self.points(game)[:5], [RESULT_FAIL, UPGRADE, FIRST, FIRST, CHALLENGE])
        self.assertEqual((runner.status.stats.challenges_failed, runner.status.stats.challenges_started, runner.status.stats.upgrades_completed), (1, 0, 1))

    def test_a_popup_on_the_look_at_the_deadline_is_handed_over_and_the_drawer_is_not_closed(self):
        # at the deadline the drawer's close is pressed only while the drawer is what is on show (EAB v1.8.12):
        # a popup that came over it is the loop's, and nothing is pressed where the drawer's close would be
        game, config = self.one_visit(visits=30)
        tapped_at = []

        def tapped(x, y):
            if (x, y) == UPGRADE:
                game.screen = drawer(0)
            elif (x, y) == FIRST:
                tapped_at.append(game.clock.now())
                game.screen = lambda: on(S.REWARD_POPUP, confirm_button_pos=CLOSE) if game.clock.now() - tapped_at[-1] >= 3.9 else drawer(0)
            elif (x, y) == CLOSE:
                game.screen = MAIN
        game.on_tap = tapped
        runner, _ = self.play(game, config=config, stop_at=8)
        self.assertEqual(game.taps[:3], [(UPGRADE[0], UPGRADE[1], 0.0), (FIRST[0], FIRST[1], 0.5), (CLOSE[0], CLOSE[1], 4.5)])
        self.assertEqual(self.taps_of(game, UPGRADE_CLOSE), [])
        self.assertEqual(runner.status.stats.upgrades_completed, 0)

    def test_a_screen_that_cannot_be_named_on_the_look_at_the_deadline_is_the_loop_s(self):
        # the same for what cannot be named: handed to the loop, which waits for it; the drawer's close is not
        # pressed over it (before EAB v1.8.12 it was)
        game, config = self.one_visit(visits=30)
        tapped_at = []

        def tapped(x, y):
            if (x, y) == UPGRADE:
                game.screen = drawer(0)
            elif (x, y) == FIRST:
                tapped_at.append(game.clock.now())
                game.screen = lambda: UNKNOWN if game.clock.now() - tapped_at[-1] >= 3.9 else drawer(0)
            elif (x, y) == UPGRADE_CLOSE:
                game.screen = MAIN
        game.on_tap = tapped
        runner, _ = self.play(game, config=config, stop_at=8)
        self.assertEqual(game.taps, [(UPGRADE[0], UPGRADE[1], 0.0), (FIRST[0], FIRST[1], 0.5)])
        self.assertGreaterEqual(runner.status.stats.unknown, 1)
        self.assertEqual(runner.status.stats.upgrades_completed, 0)

    def test_a_popup_over_the_drawer_while_the_change_is_confirmed_is_handed_over_and_not_counted(self):
        # the popup ends the visit's upgrades at once and is the loop's to deal with; the drawer is not closed (EAB)
        game = Game(main(arrow=True), stop_at=6)

        def tapped(x, y):
            if (x, y) == UPGRADE:
                game.screen = drawer(0)
            elif (x, y) == FIRST:
                game.screen = on(S.REWARD_POPUP, confirm_button_pos=CLOSE)
            elif (x, y) == CLOSE:
                game.screen = MAIN
        game.on_tap = tapped
        runner, _ = self.play(game)
        self.assertEqual(game.taps[:3], [(UPGRADE[0], UPGRADE[1], 0.0), (FIRST[0], FIRST[1], 0.5), (CLOSE[0], CLOSE[1], 1.0)])
        self.assertEqual(runner.status.stats.upgrades_completed, 0)
        self.assertEqual(self.taps_of(game, UPGRADE_CLOSE), [])

    def test_a_popup_that_comes_up_over_the_drawer_is_closed_first(self):
        game = Game(main(arrow=True), stop_at=6)

        def tapped(x, y):
            if (x, y) == UPGRADE:
                game.screen = drawer(0)
            elif (x, y) == FIRST:
                game.screen = on(S.REWARD_POPUP, confirm_button_pos=CLOSE)
            elif (x, y) == CLOSE:
                game.screen = MAIN
        game.on_tap = tapped
        self.play(game)
        self.assertEqual([(x, y, t) for x, y, t in game.taps[:3]], [(UPGRADE[0], UPGRADE[1], 0.0), (FIRST[0], FIRST[1], 0.5), (CLOSE[0], CLOSE[1], 1.0)])

    def test_after_a_drawer_where_nothing_could_be_paid_for_was_closed_it_opens_again_after_three_sells(self):
        # nothing can be paid for: the tap leaves the card as it was, and the drawer is closed at EAB's deadline
        arrow = main(arrow=True)
        game = Game(arrow)

        def tapped(x, y):
            if (x, y) == UPGRADE:
                game.screen = drawer(0)
            elif (x, y) in (UPGRADE_CLOSE, SELL_ALL):
                game.screen = arrow
            elif (x, y) == BAG:
                game.screen = STORAGE
        game.on_tap = tapped
        runner, _ = self.play(game, settings=EventSettings(bag_check_minutes=0.05), stop_at=19)   # a check every 3 s
        opened = self.times(game, UPGRADE)
        self.assertEqual(len(opened), 2)
        self.assertAlmostEqual(opened[0], 0.0)
        # the drawer stayed open to 4.5 (the deadline); bag checks fell at 5.0, 10.0 and 15.0, the third sale was made
        # at 15.5, and the drawer comes before the missions of that sale (EAB's order)
        self.assertAlmostEqual(opened[1], 16.0, delta=0.2)
        self.assertEqual((runner.status.stats.upgrades_completed, runner.status.stats.bag_clears), (0, 3))

    def test_the_n_badge_opens_the_drawer_before_a_full_bag_is_emptied(self):
        game = Game(on(S.BAG_FULL, upgrade_new_badge=True, upgrade_button_pos=UPGRADE), stop_at=8)

        def tapped(x, y):
            if (x, y) == UPGRADE:
                game.screen = drawer(0)
            elif (x, y) == UPGRADE_CLOSE:
                game.screen = on(S.BAG_FULL)
        game.on_tap = tapped
        self.play(game)
        self.assertEqual(self.points(game)[:4], [UPGRADE, FIRST, UPGRADE_CLOSE, BAG])


class Challenges(Run):
    def test_a_challenge_is_opened_started_and_its_result_closed(self):
        ready = main(challenge=True)
        game = Game(ready)

        def tapped(x, y):
            if (x, y) == CHALLENGE:
                game.screen = on(S.CHALLENGE_OPEN, challenge_ready=True, confirm_button_pos=START, details={'popup_challenge_ready': True})
            elif (x, y) == START:
                game.screen = lambda: RUNNING if game.clock.now() < 10 else on(S.CHALLENGE_RESULT, confirm_button_pos=RESULT_OK)
            elif (x, y) == RESULT_OK:
                game.screen = MAIN   # the lights are off again until the challenge is charged
        game.on_tap = tapped
        runner, _ = self.play(game, stop_at=20)
        # looked at every two seconds: the result, on screen from the tenth second, is seen at eleven
        self.assertEqual(game.taps, [(CHALLENGE[0], CHALLENGE[1], 0.0), (START[0], START[1], 0.5), (RESULT_OK[0], RESULT_OK[1], 11.0)])
        self.assertEqual((runner.status.stats.challenges_started, runner.status.stats.challenges_failed), (1, 0))

    def test_a_popup_without_its_four_lights_is_closed_and_the_challenge_left_alone_for_fifteen_seconds(self):
        ready = main(challenge=True)
        game = Game(ready)

        def tapped(x, y):
            if (x, y) == CHALLENGE:
                game.screen = on(S.CHALLENGE_OPEN, confirm_button_pos=CLOSE, details={'popup_challenge_ready': False})
            elif (x, y) == CLOSE:
                game.screen = ready
        game.on_tap = tapped
        self.play(game, stop_at=20)
        self.assertEqual(self.points(game)[:3], [CHALLENGE, CLOSE, CHALLENGE])
        self.assertAlmostEqual(game.taps[2][2] - game.taps[1][2], 16.5, delta=0.6)

    def test_a_challenge_that_does_not_begin_is_closed_and_not_pressed_again_at_once(self):
        popup = on(S.CHALLENGE_OPEN, challenge_ready=True, confirm_button_pos=START, details={'popup_challenge_ready': True})
        game = Game(popup, stop_at=12)
        self.play(game)
        self.assertEqual(self.points(game)[:2], [START, CLOSE])
        # EAB's five seconds are counted from after the tap's own delay (0.5), and looked at every 0.4: 5.7
        self.assertAlmostEqual(game.taps[1][2] - game.taps[0][2], 5.7, delta=0.01)
        self.assertEqual(self.points(game)[2], START)   # after EAB's wait it is tried again

    def test_a_failed_challenge_is_not_tried_again_until_an_upgrade_was_made(self):
        ready_arrow = main(challenge=True, arrow=True)
        game = Game(on(S.CHALLENGE_FAILED, confirm_button_pos=RESULT_FAIL), stop_at=12)

        def tapped(x, y):
            if (x, y) == RESULT_FAIL:
                game.screen = ready_arrow
            elif (x, y) == UPGRADE:
                game.screen = drawer(0)
            elif (x, y) == FIRST:
                game.screen = drawer(1)
            elif (x, y) == UPGRADE_CLOSE:
                game.screen = main(challenge=True)
            elif (x, y) == CHALLENGE:
                game.screen = on(S.CHALLENGE_OPEN, confirm_button_pos=CLOSE, details={'popup_challenge_ready': False})
        game.on_tap = tapped
        runner, _ = self.play(game, config=dict(event_config(), max_upgrades_per_visit=1))
        self.assertEqual(self.points(game)[:5], [RESULT_FAIL, UPGRADE, FIRST, UPGRADE_CLOSE, CHALLENGE])
        self.assertEqual((runner.status.stats.challenges_failed, runner.status.stats.challenges_started, runner.status.stats.upgrades_completed), (1, 0, 1))

    def test_with_zero_cycles_a_failed_challenge_is_not_tried_again(self):
        game = Game(on(S.CHALLENGE_FAILED, confirm_button_pos=RESULT_FAIL), stop_at=12)

        def tapped(x, y):
            if (x, y) == RESULT_FAIL:
                game.screen = main(challenge=True, arrow=True)
            elif (x, y) == UPGRADE:
                game.screen = drawer(0)
            elif (x, y) == FIRST:
                game.screen = drawer(1)
            elif (x, y) == UPGRADE_CLOSE:
                game.screen = main(challenge=True)
        game.on_tap = tapped
        runner, _ = self.play(game, settings=EventSettings(challenge_retry_upgrades=0), config=dict(event_config(), max_upgrades_per_visit=1))
        self.assertEqual(self.points(game), [RESULT_FAIL, UPGRADE, FIRST, UPGRADE_CLOSE])
        self.assertEqual(runner.status.stats.challenges_started, 0)


class WhatEndsARun(Run):
    def test_six_unknown_screens_in_a_row_end_the_run(self):
        game = Game(UNKNOWN)
        runner, _ = self.play(game)
        self.assertEqual((runner.status.state, runner.status.reason), (RunState.FAILED, Reason.ERR_UNKNOWN_SCREEN))
        self.assertIn('아르티나 키우기', runner.status.detail)
        self.assertEqual((game.captures, runner.status.stats.unknown, game.taps), (6, 6, []))

    def test_a_known_screen_between_unknown_ones_starts_the_count_anew(self):
        game = Game(lambda: MAIN if game.captures % 5 == 0 else UNKNOWN, stop_at=100)
        runner, _ = self.play(game)
        self.assertEqual(runner.status.reason, Reason.USER_STOP)
        self.assertGreaterEqual(runner.status.stats.unknown, 30)   # four unknown looks to every known one, never six

    def test_a_screen_that_cannot_be_named_for_longer_than_eabs_limit_does_not_end_a_run_that_has_seen_the_minigame(self):
        # a reconnecting notice that stays a minute: EAB would have ended the run at the sixth look
        game = Game(lambda: UNKNOWN if 2 <= game.captures <= 31 else MAIN, stop_at=400)
        runner, _ = self.play(game, settings=EventSettings(bag_check_minutes=100))
        self.assertEqual((runner.status.state, runner.status.reason), (RunState.CANCELLED, Reason.USER_STOP))
        self.assertEqual((runner.status.stats.unknown, game.taps), (30, []))
        self.assertAlmostEqual(game.clock.now(), 400, delta=0.11)

    def test_nothing_is_pressed_while_the_screen_cannot_be_named_however_long_it_lasts(self):
        game = Game(lambda: UNKNOWN if game.captures >= 2 else MAIN, stop_at=400)
        runner, _ = self.play(game, settings=EventSettings(bag_check_minutes=1))
        self.assertEqual(game.taps, [])   # the bag check fell due at 60 seconds, on a screen that is not one to press on
        self.assertEqual((runner.status.state, runner.status.reason), (RunState.FAILED, Reason.ERR_UNKNOWN_SCREEN))
        self.assertIn('아르티나 키우기', runner.status.detail)

    def test_a_run_that_has_seen_the_minigame_ends_after_three_minutes_of_screens_it_cannot_name(self):
        game = Game(lambda: UNKNOWN if game.captures >= 2 else MAIN)
        runner, _ = self.play(game, settings=EventSettings(bag_check_minutes=100))
        self.assertEqual((runner.status.state, runner.status.reason), (RunState.FAILED, Reason.ERR_UNKNOWN_SCREEN))
        self.assertEqual((game.captures, game.taps), (UNKNOWN_AFTER_SEEN + 2, []))
        self.assertAlmostEqual(game.clock.now(), 2 * (UNKNOWN_AFTER_SEEN + 1), delta=0.5)   # looked at every two seconds

    def test_the_wait_for_the_screen_to_come_back_is_kept_across_a_slice(self):
        # the minigame is seen for 200 seconds, then a minute and a half of what is not named; the slice ends inside it
        game = Game(lambda: UNKNOWN if 101 <= game.captures <= 190 else MAIN, stop_at=500)
        runner, calls = self.play(game, settings=EventSettings(bag_check_minutes=100))
        self.assertEqual((runner.status.reason, game.taps), (Reason.USER_STOP, []))
        self.assertEqual(calls, 2)   # handed back at 240 and 480 seconds, and the count of looks was kept across both
        self.assertEqual(runner.status.stats.unknown, 90)
        self.assertAlmostEqual(game.clock.now(), 500, delta=0.11)

    def test_a_capture_that_fails_three_times_ends_the_run(self):
        game = Game(RuntimeError('캡처 실패'))
        runner, _ = self.play(game)
        self.assertEqual((runner.status.state, runner.status.reason), (RunState.FAILED, Reason.ERR_CAPTURE))
        self.assertEqual(game.captures, 3)

    def test_a_capture_that_fails_once_is_tried_again(self):
        game = Game(lambda: RuntimeError('캡처 실패') if game.captures == 1 else MAIN, stop_at=5)
        runner, _ = self.play(game)
        self.assertEqual((runner.status.reason, game.captures >= 4), (Reason.USER_STOP, True))

    def test_a_stop_right_after_a_look_presses_nothing(self):
        game = Game(on(S.REWARD_POPUP, confirm_button_pos=CLOSE), stop_at=0.1)
        game.clock.sleep(0.1)   # the stop falls due between the look and the tap
        runner, _ = self.play(game)
        self.assertEqual((runner.status.reason, game.taps), (Reason.USER_STOP, []))

    def test_a_point_outside_the_screen_is_refused_before_anything_is_pressed(self):
        game = Game(on(S.REWARD_POPUP, confirm_button_pos=(1300, 10)), stop_at=1)
        runner, _ = self.play(game)
        self.assertEqual((runner.status.state, runner.status.reason, game.taps), (RunState.FAILED, Reason.ERR_AGENT, []))


class WhatIsPressed(Run):
    def test_every_point_the_runner_can_press_is_eab_s(self):
        points = {tuple(value) for value in event_layout()['points'].values()}
        self.assertEqual(points, {BAG, FEVER, SELL_ALL, CLOSE, MISSION, UPGRADE, FIRST, UPGRADE_CLOSE, CHALLENGE, START, RESULT_OK, RESULT_FAIL})

    def test_the_journal_has_the_session_with_its_settings(self):
        game = Game(MAIN, stop_at=1)
        self.play(game, settings=EventSettings(upgrade_retry_sells=0))
        records = self.journal.read()
        self.assertEqual([record.get('event') for record in records], ['start', 'finish'])
        self.assertEqual(records[0]['settings'], EventSettings(upgrade_retry_sells=0).as_dict())
        self.assertEqual(records[1]['result']['kind'], 'event')
        self.assertEqual(records[1]['result']['reason'], 'USER_STOP')


if __name__ == '__main__':
    unittest.main()
