"""A tap the game did not take and a one-frame pending flicker (v0.2.23; user: "속도는 절대 건들지않고 멈출수있는거 방지를
해야지").

In EAB's flow most taps are made once, and when the screen does not follow, the wait runs out and the run stops. A tap
that was opted in (`again`: the screen still shows exactly what was tapped) is watched on the wait's own captures — and
`again` is not even called until `retap_after` seconds (3.0 s, EAB's own retry interval for popups and recruitment) have
passed without the next screen appearing. Only then, if `again(screen)` holds on two consecutive looks, is the same box
tapped again, at most `retaps` times more (3 taps in all). Nothing is waited for and nothing extra is checked on a tap
the game takes.

Taps that commit a spend or irreversible choice (shop Future Investment confirm, rank-up button, loot-consume confirm,
event hero confirm) and taps EAB already retries (popup closes via `_dismiss_popup`, supply loot, recruitment filter &
confirm) are never opted in. Also covers the four pre-tap verification checks where a transient `RecognitionPending`
used to escape uncaught as ERR_AGENT. Standard library only; real-frame replays are in tests/maaengine/."""
import sys, unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'resource-project' / 'agent'))
try:
    from test_node_flow import NODE, Sig, make, returns, run_flow
    from test_recruitment_flow import scripted
    from eabmobile.errors import EabError, StopRequested
    from eabmobile.exploration.errors import RecognitionPending, RecognitionTimeout
    WHY = None
except ImportError as exc:
    WHY = str(exc)

SLOW = dict(NODE, timeout_seconds=20, poll_seconds=0.5, recognition_attempts=1, initial_stall_seconds=4, battle_stall_seconds=8)
NODE_BOX = (5, 15, 12, 12)   # tapped at its centre, (11, 21)
POINT = (11, 21)


class TapWorld:
    """The screen is a name; a tap at a point changes it to 'detail', or falls on deaf ears as often as `ignore`
    says. The device's taps are recorded, so are the clock's sleeps."""

    def __init__(self, ignore=0, node=SLOW, step=0.0):
        self.runner, self.bot, self.device, self.clock = make(node=node, step=step)
        self.sleeps = []
        real_sleep = self.runner._sleep
        def record_sleep(seconds):
            self.sleeps.append(seconds)
            real_sleep(seconds)
        self.runner._sleep = record_sleep
        self.screen, self.looks = 'map', []
        self.deaf = {POINT: ignore} if ignore else {}
        self.device.on_tap = self.on_tap
        self.runner._capture_image = self.capture

    def capture(self):
        self.looks.append(self.screen)
        return self.screen

    def on_tap(self, x, y):
        left = self.deaf.get((x, y), 0)
        if left:
            self.deaf[(x, y)] = left - 1
            return
        self.screen = 'detail'


def enter(again=True):
    """Tap the node and wait for its detail pane, as select_node does."""
    def flow(bot):
        if callable(again):
            yield from bot._tap(NODE_BOX, again=again)
        elif again:
            yield from bot._tap(NODE_BOX, again=lambda screen: screen == 'map')
        else:
            yield from bot._tap(NODE_BOX)
        return (yield from bot._wait('노드 상세 대기', lambda screen: ('detail',) if screen == 'detail' else None))[0]
    return flow


@unittest.skipUnless(WHY is None, WHY)
class ATapNotTaken(unittest.TestCase):
    def test_a_tap_the_game_did_not_take_is_made_again_once_the_screen_has_stayed(self):
        """The first tap falls on deaf ears. Once `retap_after` (3.0 s) has passed after the tap and the screen stays
        on the tapped screen for two looks in a row, the tap is made again — with only the wait's own idle polls."""
        world = TapWorld(ignore=1)
        with self.assertLogs('eabmobile.exploration', level='WARNING') as logged:
            self.assertEqual(run_flow(enter()(world.bot)), 'detail')
        self.assertEqual(world.device.taps, [POINT, POINT])
        self.assertEqual(world.device.violations, [])
        self.assertEqual(sum('노드 상세 대기: 누른 화면이 그대로여 다시 누릅니다 (1/2)' in line for line in logged.output), 1)
        slept = world.sleeps
        self.assertAlmostEqual(slept[0], 0.3, places=3)                        # the first tap's own delay
        second_tap = slept.index(0.3, 1)
        self.assertTrue(all(abs(s - 0.2) < 1e-6 for s in slept[1:second_tap]), slept)   # idle polls only, nothing added
        self.assertGreaterEqual(sum(slept[1:second_tap]), 3.0 - 1e-6)          # at least retap_after before re-tap

    def test_a_tap_the_game_takes_is_made_once_and_costs_what_it_cost(self):
        """No wait and no `again` call on a tap the game takes right away."""
        world = TapWorld()
        calls = []
        def again(screen):
            calls.append(screen)
            return screen == 'map'
        self.assertEqual(run_flow(enter(again=again)(world.bot)), 'detail')
        self.assertEqual(world.device.taps, [POINT])
        self.assertEqual(world.sleeps, [0.3, 0.5])                             # tap delay + stable_frames poll only
        self.assertEqual(world.looks, ['detail', 'detail'])
        self.assertEqual(calls, [])

    def test_a_watch_is_never_called_during_a_normal_transition_under_retap_after(self):
        """A transition taking 1.4 s (7 looks returning None before 'detail') never even invokes `again(screen)`, so
        normal runs pay zero extra recognition cost."""
        world = TapWorld(ignore=99)
        calls = []
        real = world.capture
        def capture():
            screen = real()
            return 'detail' if len(world.looks) >= 8 else 'loading'
        world.runner._capture_image = capture
        def again(screen):
            calls.append(screen)
            return screen == 'map'
        self.assertEqual(run_flow(enter(again=again)(world.bot)), 'detail')
        self.assertEqual(world.device.taps, [POINT])
        self.assertEqual(calls, [])

    def test_the_tap_is_made_again_only_while_the_screen_shows_it_twice_in_a_row(self):
        """After `retap_after`, the screen shows 'map' on one look then 'loading': not stayed, so nothing is tapped."""
        world = TapWorld(ignore=99)
        real = world.capture
        def capture():
            real()
            # Show 'map' only on look 16 (right when 3.0 s elapses), then 'loading' afterwards
            return 'map' if len(world.looks) == 16 else 'loading'
        world.runner._capture_image = capture
        with self.assertRaises(RecognitionTimeout):
            run_flow(enter()(world.bot))
        self.assertEqual(world.device.taps, [POINT])

    def test_a_game_that_takes_no_notice_gets_three_taps_in_all_then_the_wait_times_out_as_before(self):
        world = TapWorld(ignore=99)
        with self.assertLogs('eabmobile.exploration', level='WARNING') as logged:
            with self.assertRaises(RecognitionTimeout):
                run_flow(enter()(world.bot))
        self.assertEqual(world.device.taps, [POINT] * 3)
        self.assertEqual(world.device.violations, [])
        self.assertEqual(sum('다시 누릅니다' in line and '(1/2)' in line for line in logged.output), 1)
        self.assertEqual(sum('다시 누릅니다' in line and '(2/2)' in line for line in logged.output), 1)
        self.assertTrue(any('더 누르지 않고 기다립니다' in line for line in logged.output), logged.output)
        self.assertIsNone(world.runner.untaken)

    def test_a_tap_nobody_watched_is_never_made_again(self):
        """EAB's rule for every tap not opted in: one tap, and the wait's own timeout."""
        world = TapWorld(ignore=1)
        with self.assertRaises(RecognitionTimeout):
            run_flow(enter(again=False)(world.bot))
        self.assertEqual(world.device.taps, [POINT])

    def test_a_watch_that_cannot_answer_never_taps(self):
        """`again` may raise on a screen it cannot read: that is not a screen that stayed."""
        world = TapWorld(ignore=99)
        def again(screen):
            raise RuntimeError('금지 항목이 있는 선택 화면입니다.')
        with self.assertRaises(RecognitionTimeout):
            run_flow(enter(again=again)(world.bot))
        self.assertEqual(world.device.taps, [POINT])

    def test_a_stop_during_the_watch_sends_no_second_tap(self):
        world = TapWorld(ignore=99)
        original = world.on_tap
        def on_tap(x, y):
            original(x, y)
            world.device.stop = True
        world.device.on_tap = on_tap
        with self.assertRaises(StopRequested):
            run_flow(enter()(world.bot))
        self.assertEqual(world.device.taps, [POINT])
        self.assertEqual(world.device.violations, [])

    def test_a_swipe_clears_any_pending_watch(self):
        world = TapWorld(ignore=1)
        world.device.swipe = lambda *args: None
        run_flow(world.bot._tap(NODE_BOX, again=lambda screen: screen == 'map'))
        self.assertIsNotNone(world.runner.untaken)
        run_flow(world.runner._swipe((100, 100), (200, 100), 300, 0.1, 'test swipe'))
        self.assertIsNone(world.runner.untaken)


@unittest.skipUnless(WHY is None, WHY)
class GuardedTaps(unittest.TestCase):
    """EAB's guarded tap opts itself in, except a popup's close (which carries `followups` and is retried by
    `_dismiss_popup`) and callers that pass `watch=False` (battle auto)."""

    def setUp(self):
        self.world = TapWorld(ignore=1)
        self.bot, self.see, self.device = self.world.bot, self.world.runner.perception, self.world.device
        self.start = (1046, 647, 52, 19)
        self.see.classify.side_effect = lambda screen: screen
        self.see.forbidden.return_value = []
        self.see.find.side_effect = lambda screen, marker: self.start if (
            (screen == 'battle_setup' and marker == 'battle_start')
            or (screen == 'rank_result' and marker == 'rank_close')
        ) else None
        self.world.screen = 'battle_setup'
        self.world.on_tap = self.on_tap
        self.device.on_tap = self.on_tap
        self.taps = []

    def on_tap(self, x, y):
        self.taps.append((x, y))
        if len(self.taps) >= 2:   # the game takes the second
            self.world.screen = 'battle'

    def test_battle_start_that_fell_on_deaf_ears_is_made_again_and_the_battle_is_found(self):
        def flow(bot):
            yield from bot._guarded_tap('전투 시작', 'battle_setup', 'battle_start')
            return (yield from bot._state('전투 화면 대기', {'battle'}))
        with self.assertLogs('eabmobile.exploration', level='WARNING'):
            self.assertEqual(run_flow(flow(self.bot)), 'battle')
        self.assertEqual(self.taps, [(1072, 656)] * 2)
        self.assertEqual(self.device.violations, [])

    def test_a_popup_close_leaves_the_retry_to_eab_s_own(self):
        """_dismiss_popup taps its close through the guarded tap with `followups`; that tap is not watched."""
        self.world.screen = 'rank_result'
        def flow(bot):
            yield from bot._guarded_tap('결과 닫기', 'rank_result', 'rank_close', exiting=True, followups={'map'})
        run_flow(flow(self.bot))
        self.assertIsNone(self.bot.r.untaken)
        self.assertEqual(self.taps, [(1072, 656)])


@unittest.skipUnless(WHY is None, WHY)
class AutoInBattle(unittest.TestCase):
    """Auto in the first battle: a dropped tap is retried up to two more times (3 taps total, 3 s apart) ONLY while
    the portraits show no auto controls and no progress occurs; once auto controls appear, it is never tapped again."""

    def battle(self, controls_after_tap=None, progress_after_tap=None):
        self.runner, self.bot, self.device, self.clock = make()
        see = self.runner.perception
        clock = [0]
        self.runner._capture_image = lambda: (clock.__setitem__(0, clock[0] + 2) or clock[0])
        self.runner.clock.now = lambda: clock[0]
        self.runner._sleep = lambda seconds: clock.__setitem__(0, clock[0] + seconds)
        self.tapped = []
        self.bot.classify = lambda screen: 'victory' if progress_after_tap and len(self.tapped) >= progress_after_tap and clock[0] >= self.tapped[progress_after_tap - 1] + 8 else 'battle'
        see.progress_signature = lambda screen: Sig(screen * 20 if progress_after_tap and len(self.tapped) >= progress_after_tap else 0.0)
        def tap(*args, **kwargs):
            self.tapped.append(clock[0])
            yield from ()
        self.bot._guarded_tap = Mock(side_effect=tap)
        see.find.side_effect = lambda screen, marker: (
            (1, 2, 3, 4) if marker == 'auto_controls' and controls_after_tap is not None and len(self.tapped) >= controls_after_tap else None
        )
        return clock

    def test_a_dropped_auto_tap_is_retried_and_succeeds_on_second_tap(self):
        self.battle(progress_after_tap=2)
        run_flow(self.bot.battle())
        self.assertEqual(self.bot._guarded_tap.call_count, 2)
        self.assertTrue(self.bot.auto_verified)

    def test_auto_never_taking_notice_stops_after_three_taps_in_all(self):
        self.battle()
        with self.assertRaisesRegex(EabError, '다시 누르지'):
            run_flow(self.bot.battle())
        self.assertEqual(self.bot._guarded_tap.call_count, 3)
        self.assertTrue(all(b - a >= 3.0 for a, b in zip(self.tapped, self.tapped[1:])), self.tapped)
        self.assertFalse(self.bot.auto_verified)

    def test_an_auto_that_is_on_is_never_switched_again(self):
        self.battle(controls_after_tap=1)
        with self.assertRaisesRegex(EabError, '진행 신호 없음'):
            run_flow(self.bot.battle())
        self.assertEqual(self.bot._guarded_tap.call_count, 1)


@unittest.skipUnless(WHY is None, WHY)
class RecruitmentUntakenTaps(unittest.TestCase):
    """Single-tap sites in recruitment (start, filter dismiss, hero portrait) also recover when dropped."""

    def test_a_dropped_start_tap_is_retapped_and_reaches_theme(self):
        state = {'screen': {'start': (900, 600, 100, 40)}}
        cfg = {'timeout_seconds': 20, 'poll_seconds': 0.3, 'stable_frames': 2,
               'popup_dismiss_point': (640, 590), 'filter_dismiss_point': (960, 590), 'back_button_point': (42, 35)}
        runner, bot, device, clock = scripted(cfg, lambda: state['screen'])
        taps = []
        def on_tap(x, y):
            taps.append((x, y))
            if len(taps) == 2:
                state['screen'] = {'theme': 'selected', 'confirm_theme': (1000, 620, 100, 40)}
            elif len(taps) == 3:
                state['screen'] = {'done': True}
        device.on_tap = on_tap
        with self.assertLogs('eabmobile.exploration', level='WARNING'):
            run_flow(bot.run())
        self.assertEqual(taps[:2], [(950, 620), (950, 620)])
        self.assertEqual(len(taps), 3)

    def test_a_dropped_filter_dismiss_is_retapped_while_waiting_for_portrait(self):
        state = {'screen': {'knight_header': (10, 10, 20, 20), 'filter_panel': (200, 200, 300, 300)}}
        cfg = {'timeout_seconds': 20, 'poll_seconds': 0.3, 'stable_frames': 2,
               'filter_dismiss_point': (960, 590), 'hero_list_scroll': {'max_swipes_per_direction': 1, 'settle_seconds': 0}}
        runner, bot, device, clock = scripted(cfg, lambda: state['screen'])
        taps = []
        def on_tap(x, y):
            taps.append((x, y))
            if len(taps) == 2:
                state['screen'] = {'knight_header': (10, 10, 20, 20), 'rose': (500, 200, 80, 80)}
        device.on_tap = on_tap
        def flow():
            yield from runner._point('filter_dismiss_point', cfg, again=lambda s: bool(bot.see.find(s, 'filter_panel')))
            return (yield from bot.wait_hero_portrait())
        with self.assertLogs('eabmobile.exploration', level='WARNING'):
            self.assertEqual(run_flow(flow()), (500, 200, 80, 80))
        self.assertEqual(taps, [(960, 590), (960, 590)])

    def test_a_dropped_portrait_tap_is_retapped_while_waiting_for_recruit_action(self):
        portrait = (500, 200, 80, 80)
        active = (1030, 630, 110, 60)
        state = {'screen': {'knight_header': (10, 10, 20, 20), 'rose': portrait}}
        cfg = {'timeout_seconds': 20, 'poll_seconds': 0.3, 'stable_frames': 2}
        runner, bot, device, clock = scripted(cfg, lambda: state['screen'])
        bot._selection_target = portrait
        taps = []
        def on_tap(x, y):
            taps.append((x, y))
            if len(taps) == 2:
                state['screen'] = {'knight_header': (10, 10, 20, 20), 'rose': portrait, 'rose_selected': True, 'recruit_active': active}
        device.on_tap = on_tap
        def flow():
            yield from runner._tap(portrait, cfg, again=lambda s: bot.target_portrait(s) == portrait and not bot.selected_portrait(s))
            return (yield from bot.wait_recruit_action())
        with self.assertLogs('eabmobile.exploration', level='WARNING'):
            self.assertEqual(run_flow(flow()), ('active', active))
        self.assertEqual(taps, [(540, 240), (540, 240)])


@unittest.skipUnless(WHY is None, WHY)
class PreTapPendingFlicker(unittest.TestCase):
    """A single noisy frame raising `RecognitionPending` right before a tap retries cleanly instead of crashing
    with an uncaught ERR_AGENT; a persistent pending fails closed as RecognitionTimeout with zero taps."""

    def test_select_node_recovers_from_one_pending_frame_before_tap(self):
        runner, bot, device, clock = make()
        see = runner.perception
        see.classify.return_value = 'map'
        calls = [0]
        def choose(screen):
            calls[0] += 1
            if calls[0] == 3:   # the immediate verification capture after _wait's 2 stable frames
                raise RecognitionPending('진입 가능 표시와 노드 종류를 명확히 연결하지 못했습니다.')
            return ('battle', (100, 200, 40, 40))
        see.choose_node.side_effect = choose
        bot._state = returns('battle_detail')
        bot.enter_confirmed_node = returns(True)
        self.assertTrue(run_flow(bot.select_node()))
        self.assertEqual(device.taps, [(120, 220)])

    def test_rankup_recovers_from_one_pending_frame_before_row_tap(self):
        runner, bot, device, clock = make()
        see = runner.perception
        see.classify.return_value = 'rank_menu'
        see.forbidden.return_value = []
        see.find.side_effect = lambda s, m: (350, 100, 290, 80) if m != 'rank_button' else (938, 628, 300, 64)
        see.rank_hero_selected.return_value = True
        bot.rank_priority = ['wukong']
        ranks = iter([2, 2, None, 2, 2, 2])   # frame 3 is unreadable (RecognitionPending)
        see.rank.side_effect = lambda s, h: next(ranks)
        bot._state = returns('battle_rank_complete')
        self.assertEqual(run_flow(bot.rankup()), 'battle_rank_complete')
        self.assertEqual(device.taps, [(495, 140), (1088, 660)])
        # The committing rank-up button tap must NEVER arm untaken retry
        self.assertIsNone(runner.untaken)

    def test_loot_recovers_from_one_pending_frame_before_claim_tap(self):
        runner, bot, device, clock = make()
        see = runner.perception
        target = (195, 96, 250, 425)
        see.classify.return_value = 'loot'
        see.selected_loot.return_value = target
        see.find.return_value = (592, 646, 102, 29)
        bot.classify = lambda s: 'supply'
        calls = [0]
        def choices(s):
            calls[0] += 1
            if calls[0] == 3:   # verification capture after initial choice wait
                raise RecognitionPending('전리품 카드 배치를 확인하지 못했습니다.')
            return [target]
        see.loot_choices.side_effect = choices
        self.assertEqual(run_flow(bot.loot()), 'supply')
        self.assertEqual(device.taps, [(643, 660)])

    def test_shop_offer_recovers_from_one_pending_frame_before_open_tap(self):
        runner, bot, device, clock = make()
        see = runner.perception
        offer = ('buy', 50, 200, 400, 200, 400, 200, 60, 40)
        calls = [0]
        def get_offer(s):
            calls[0] += 1
            if calls[0] == 3:
                raise RecognitionPending('상점 가격 또는 보유 파편 재확인')
            return offer
        see.shop_investment_offer.side_effect = get_offer
        see.shop_currency_mask.return_value = b'1234'
        bot.classify = lambda s: 'shop'
        see.find.side_effect = lambda s, m: (1, 2, 3, 4) if m == 'shop_insufficient_notice' else None
        run_flow(bot.purchase_future_investment())
        self.assertEqual(device.taps, [(430, 220)])

    def test_persistent_pending_before_tap_fails_closed_as_recognition_timeout_with_zero_taps(self):
        runner, bot, device, clock = make()
        see = runner.perception
        see.classify.return_value = 'rank_menu'
        see.forbidden.return_value = []
        see.find.return_value = (350, 100, 290, 80)
        bot.rank_priority = ['wukong']
        ranks = iter([2, 2, None, None, None, None, None, None])
        see.rank.side_effect = lambda s, h: next(ranks, None)
        with self.assertRaises(RecognitionTimeout):
            run_flow(bot.rankup())
        self.assertEqual(device.taps, [])


if __name__ == '__main__':
    unittest.main()
