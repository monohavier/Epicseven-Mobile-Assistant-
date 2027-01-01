"""End to end on the real engine: the shipped event pipeline, EAB's real screens of the minigame (23, Korean and
English), EventSlice with EventScreenReader, the options as the host sends them, and the journal. The waits are cut
to 2% (fast_timings, and EAB's config with them), so a run takes seconds instead of minutes."""
import functools, io, json, sys, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests' / 'maaengine')); sys.path.insert(0, str(ROOT / 'resource-project' / 'agent'))
try:
    import numpy as np
    from PIL import Image
    from harness import DATA, Engine, background, fast_timings
    from eabmobile.event.layout import event_config, event_layout
    from eabmobile.event import runner as runner_module
    from eabmobile.event.perception import ScreenState
    from eabmobile.event.runner import EventTimings
    from eabmobile.maa.action import EventSlice, GamePrepare
    from eabmobile.maa.event_perception import EventScreenReader
    WHY = None if DATA.exists() else 'run tools/convert_templates.py first'
except ImportError as exc:
    np = None; WHY = str(exc)

FIXTURE = ROOT / 'tests' / 'maaengine' / 'fixtures' / 'event' / 'minigame_ko_en_20261211.npz'
BAG, FEVER, MISSION = (892, 650), (1031, 650), (1116, 131)
SELL_ALL, CLOSE, UPGRADE, FIRST, UPGRADE_CLOSE = (640, 626), (640, 692), (66, 456), (148, 628), (320, 180)
CHALLENGE, START, RESULT_OK, FAIL_BACK = (640, 130), (640, 632), (640, 518), (580, 516)
THE_DRAWER = [UPGRADE, FIRST, UPGRADE_CLOSE]      # opened, its first card tapped to no effect, closed
THE_MISSIONS = [MISSION] * 5


@functools.lru_cache(maxsize=1)
def event_screens():
    """EAB's 23 screens as BGR arrays, decoded once from the lossless WebP they are kept as."""
    with np.load(FIXTURE, allow_pickle=False) as packed:
        return {key: np.ascontiguousarray(np.asarray(Image.open(io.BytesIO(packed[key].tobytes())).convert('RGB'))[:, :, ::-1])
                for key in packed.files}


def region(key):
    x, y, w, h = event_layout()['color_regions'][key]['roi']
    return slice(y, y + h), slice(x, x + w)


def quiet_screen():
    """EAB's main screen with the arrow on, with the arrow's region taken from EAB's other main screen (it has no
    arrow there): a main screen with nothing to do."""
    screens = event_screens()
    quiet = screens['upgradeenable'].copy()
    quiet[region('upgrade_available_arrow')] = screens['main_eng1'][region('upgrade_available_arrow')]
    return quiet


def upgraded_drawer():
    """EAB's drawer after an upgrade took: its first card another one (brighter here). The cost's colour is not
    read (EAB v1.8.12): what tells the upgrade is the card having changed and staying so."""
    drawer = event_screens()['upgradelist'].copy()
    card = region('upgrade_first_card')
    drawer[card] = np.clip(drawer[card].astype(np.int16) + 40, 0, 255).astype(np.uint8)
    return drawer


def fast_config():
    """EAB's event_config.json with every wait at 2%."""
    return {name: value * 0.02 if isinstance(value, float) else value for name, value in event_config().items()}


def event_patches(minutes='5', sells='3', cycles='1', fever=True, upgrade=True, challenge=True):
    """MaaFwApp 가 태스크에 넘기는 것: 수치 상자 셋이 한 객체로, 스위치마다 예/아니요 중 하나가 덮어쓰기 객체로."""
    return [
        {'EventBegin': {'custom_action_param': {'bag_check_minutes': minutes, 'upgrade_retry_sells': sells,
                                                'challenge_retry_upgrades': cycles}}},
        {'EventOptAutoFever': {'attach': {'auto_fever': fever}}},
        {'EventOptAutoUpgrade': {'attach': {'auto_upgrade': upgrade}}},
        {'EventOptAutoChallenge': {'attach': {'auto_challenge': challenge}}},
    ]


class ScriptedEvent:
    """Replays EAB's real screens of the minigame and reacts to taps the way the game does. The anvil icon opens the
    drawer from any main screen that shows its arrow or its N badge; the drawer closes back onto the screen it came
    from; the bag's window, a popup and a challenge's result close onto `home`; the fever runs for a few captures
    and ends on `home`. A screen named in `later` gives way after so many captures. Drives end-to-end runs."""

    MAIN = {'main', 'main_eng1', 'main_eng2', 'fever', 'maxbag', 'rest1', 'rest2', 'upgradeenable', 'quiet',
            'challenge_main_en', 'challenge_main_ko', 'fever_active_eng1'}
    FEVER_READY = {'fever', 'main_eng1', 'main_eng2', 'rest1', 'rest2'}
    CHALLENGE_READY = {'main_eng1', 'main_eng2', 'challenge_main_en', 'challenge_main_ko'}
    ANVIL = MAIN - {'quiet'}

    def __init__(self, device, first, home='quiet', later=None, upgrade_takes=False):
        # `unknown`: what is none of the minigame's screens (the engine's own noisy backdrop)
        self.screens = {**event_screens(), 'quiet': quiet_screen(), 'upgraded': upgraded_drawer(), 'unknown': background()}
        self.screen = first
        self.home = home
        self.later = {'fever_active_eng1': (3, None), **(later or {})}    # screen -> (captures shown, what follows; None is home)
        self.upgrade_takes = upgrade_takes
        self.shown = 0
        self.came_from = None
        device.event = self

    def show(self, screen):
        self.screen, self.shown = screen, 0

    def render(self):
        self.shown += 1
        if self.screen in self.later:
            count, following = self.later[self.screen]
            if self.shown > count:
                self.show(following or self.home)
        return self.screens[self.screen].copy()

    def on_input(self, event):
        if event[0] != 'click':
            return
        point = tuple(event[1:3])
        if self.screen in ('upgradelist', 'upgraded') and point == UPGRADE_CLOSE:
            self.show(self.came_from or self.home)
        elif self.screen == 'upgradelist' and point == FIRST and self.upgrade_takes:
            self.show('upgraded')
        elif self.screen in self.ANVIL and point == UPGRADE:
            self.came_from = self.screen
            self.show('upgradelist')
        elif self.screen in self.MAIN and point == BAG:
            self.show('sellingitem')
        elif self.screen == 'sellingitem' and point == SELL_ALL:
            self.show(self.home)
        elif self.screen in self.FEVER_READY and point == FEVER:
            self.show('fever_active_eng1')
        elif self.screen in self.CHALLENGE_READY and point == CHALLENGE:
            self.show('challenge_popup_ko')
        elif self.screen == 'challenge_popup_ko' and point == START:
            self.show('challenge_running_1')
        elif self.screen == 'challenge_result_ko' and point == RESULT_OK:
            self.show(self.home)
        elif self.screen == 'challenge_fail_ko' and point == FAIL_BACK:
            self.show(self.home)
        elif self.screen in ('levelup_ko', 'levelup_eng1') and point == CLOSE:
            self.show(self.home)


A_CHALLENGE_RUN = {'challenge_running_1': (3, 'challenge_running_2'), 'challenge_running_2': (3, 'challenge_result_ko')}


@unittest.skipUnless(np is not None and WHY is None, WHY or '.venv with maafw and numpy required')
class EventEndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.engine = Engine(background())
        self.engine.resource.register_custom_action('GamePrepare', GamePrepare())
        self.engine.resource.register_custom_action('EventSlice', EventSlice(data_dir=root, log_path=root / 'eabmobile.log'))
        self.journal, self.log = root / 'config' / 'eabmobile' / 'journal.jsonl', root / 'eabmobile.log'
        for patcher in (patch.object(runner_module, 'EventTimings', lambda: fast_timings(EventTimings)),
                        patch.object(runner_module, 'event_config', fast_config)):
            patcher.start(); self.addCleanup(patcher.stop)

    def world(self, first, home='quiet', later=None, upgrade_takes=False):
        """A new game on the same device: what the runs before pressed is forgotten with it."""
        device = self.engine.device
        device.inputs, device.timeline, device.start_app_intents = [], [], []
        return ScriptedEvent(device, first, home, later, upgrade_takes)

    def run_until(self, condition, patches=None):
        job = self.engine.tasker.post_task('EventPrepare', patches if patches is not None else event_patches())
        until = time.monotonic() + 30
        while not condition() and time.monotonic() < until:
            time.sleep(0.005)
        return job

    def stop(self, job):
        """Stops a run that must still be going: one that had failed by itself before is a failed test."""
        self.assertTrue(self.engine.tasker.post_stop().wait().succeeded)
        job.wait()
        self.assertEqual((self.finish()['state'], self.finish()['reason']), ('CANCELLED', 'USER_STOP'))

    def finish(self):
        records = (json.loads(line) for line in self.journal.read_text(encoding='utf-8').splitlines())
        return [record for record in records if record.get('event')][-1]['result']

    def log_text(self):
        return self.log.read_text(encoding='utf-8')

    def test_the_derived_screens_read_as_intended(self):
        """What the two screens made here for the scripted game read as (the real ones are test_event_perception's)."""
        reader = EventScreenReader()
        world = ScriptedEvent(self.engine.device, 'quiet')
        quiet = reader.classify(world.screens['quiet'])
        self.assertIs(quiet.screen_state, ScreenState.MAIN_ACTIVE)
        self.assertFalse(quiet.fever_ready or quiet.is_resting or quiet.bag_full_indicator
                         or quiet.upgrade_available or quiet.upgrade_new_badge or quiet.challenge_ready)
        self.assertIs(reader.classify(world.screens['upgraded']).screen_state, ScreenState.UPGRADE_OPEN)
        # the cost's colour is not read any more (EAB v1.8.12): the change of the card is what tells the upgrade
        self.assertNotIn('first_upgrade_red_cost', reader.classify(world.screens['upgraded']).details)
        self.assertTrue(reader.card_changed(reader.first_upgrade_card(world.screens['upgradelist']),
                                            reader.first_upgrade_card(world.screens['upgraded'])))

    def test_the_n_badge_opens_the_drawer_first_then_the_fever_runs_and_the_missions_are_claimed(self):
        """EAB's Korean screen with the fever ready and the N badge on the anvil (v1.8.2: the badge comes first): the
        drawer, its first card to no effect, closed back onto the same screen; the fever button; the fever runs (EAB's
        English screen); the main screen comes back and the mission box is tapped five times."""
        self.world('fever')
        job = self.run_until(lambda: self.engine.device.clicks().count(MISSION) >= 5)
        self.stop(job)
        self.assertEqual(self.engine.device.clicks(), THE_DRAWER + [FEVER] + THE_MISSIONS)
        self.assertEqual(self.engine.device.start_app_intents, ['com.stove.epic7.google'])
        result = self.finish()
        self.assertEqual((result['kind'], result['state'], result['reason']), ('event', 'CANCELLED', 'USER_STOP'))
        self.assertEqual((result['stats']['fever_activations'], result['stats']['mission_claims']), (1, 1))
        self.assertIn('[EAB] CANCELLED USER_STOP · 가방 확인 0 · 일괄 판매 0 · 피버 1 · 업그레이드 0 · 도전 0(실패 0) · 미션 1 · 입력 9회',
                      self.log_text())

    def test_a_full_bag_is_sold_and_the_missions_claimed(self):
        self.world('maxbag')
        job = self.run_until(lambda: self.engine.device.clicks().count(MISSION) >= 5)
        self.stop(job)
        self.assertEqual(self.engine.device.clicks(), THE_DRAWER + [BAG, SELL_ALL] + THE_MISSIONS)
        stats = self.finish()['stats']
        self.assertEqual((stats['bag_checks'], stats['bag_clears'], stats['mission_claims']), (1, 1, 1))

    def test_the_arrow_opens_the_drawer_which_is_closed_when_a_tap_has_no_effect(self):
        """EAB's screen with the arrow: the first card is the same after the tap (EAB's screen, replayed), the drawer
        is closed, and EAB's wait for three sales keeps the arrow from opening it again."""
        self.world('upgradeenable', home='upgradeenable')
        job = self.run_until(lambda: self.engine.device.captures >= 40)
        self.stop(job)
        self.assertEqual(self.engine.device.clicks(), THE_DRAWER)
        self.assertEqual(self.finish()['stats']['upgrades_completed'], 0)

    def test_an_upgrade_that_took_is_counted_and_the_drawer_is_closed_when_the_next_tap_has_no_effect(self):
        """The first tap changes the card and it stays so: counted a second after the change was first seen (EAB
        v1.8.12). The next tap leaves the card as it is: the drawer is closed at EAB's deadline."""
        self.world('upgradeenable', home='upgradeenable', upgrade_takes=True)
        job = self.run_until(lambda: self.engine.device.captures >= 40)
        self.stop(job)
        self.assertEqual(self.engine.device.clicks(), THE_DRAWER[:2] + [FIRST, UPGRADE_CLOSE])
        self.assertEqual(self.finish()['stats']['upgrades_completed'], 1)

    def test_a_challenge_is_opened_started_and_its_result_closed(self):
        """EAB's Korean main screen with the four lights on (and the N badge), the popup with its four lights on, a
        run (two of EAB's screens), the result."""
        self.world('challenge_main_ko', later=A_CHALLENGE_RUN)
        job = self.run_until(lambda: RESULT_OK in self.engine.device.clicks())
        self.stop(job)
        self.assertEqual(self.engine.device.clicks(), THE_DRAWER + [CHALLENGE, START, RESULT_OK])
        stats = self.finish()['stats']
        self.assertEqual((stats['challenges_started'], stats['challenges_failed']), (1, 0))

    def test_a_failed_challenge_s_back_button_is_pressed_where_it_was_seen(self):
        self.world('challenge_fail_ko')
        job = self.run_until(lambda: self.engine.device.clicks())
        self.stop(job)
        self.assertEqual(self.engine.device.clicks(), [FAIL_BACK])
        self.assertEqual(self.finish()['stats']['challenges_failed'], 1)

    def test_a_level_up_popup_is_closed(self):
        self.world('levelup_ko')
        job = self.run_until(lambda: self.engine.device.clicks())
        self.stop(job)
        self.assertEqual(self.engine.device.clicks(), [CLOSE])

    def test_a_screen_that_is_not_the_minigame_ends_the_run_without_a_tap(self):
        detail = self.engine.run('EventPrepare', event_patches())   # the noisy backdrop: none of the minigame's screens
        self.assertTrue(detail.status.failed)
        self.assertEqual(self.engine.device.clicks(), [])
        result = self.finish()
        self.assertEqual((result['state'], result['reason'], result['stats']['unknown']), ('FAILED', 'ERR_UNKNOWN_SCREEN', 6))
        self.assertIn('아르티나 키우기', result['detail'])

    def test_a_screen_it_cannot_name_is_waited_for_once_the_minigame_was_seen(self):
        """v0.3.11 (user: "절대 멈추지 않게 작업하고"). The main screen, then forty looks at what is none of the minigame's
        screens (a reconnecting notice that stays: EAB's bot ends the run at the sixth), then the main screen again:
        nothing is pressed meanwhile, and the run goes on where the screen is."""
        self.world('quiet', later={'quiet': (2, 'unknown'), 'unknown': (39, 'maxbag')})   # forty looks at what is not named
        job = self.run_until(lambda: self.engine.device.clicks().count(SELL_ALL) >= 1)
        self.stop(job)
        self.assertEqual(self.engine.device.clicks(), THE_DRAWER + [BAG, SELL_ALL])
        self.assertEqual(self.finish()['stats']['unknown'], 40)

    def test_a_capture_that_keeps_failing_ends_the_run(self):
        self.world('quiet')
        self.engine.device.fail_captures = 10
        detail = self.engine.run('EventPrepare', event_patches())
        self.assertTrue(detail.status.failed)
        self.assertEqual((self.finish()['reason'], self.engine.device.clicks()), ('ERR_CAPTURE', []))

    def test_the_switches_travel_through_the_option_nodes(self):
        """Fever off: the ready fever is not used (the N badge's drawer still is). Upgrade off: neither the arrow nor
        the badge opens the drawer, and a full bag is sold straight away. Challenge off: the four lights are left."""
        self.world('fever')
        job = self.run_until(lambda: self.engine.device.clicks().count(UPGRADE_CLOSE) >= 1)
        self.stop(job)
        self.assertEqual(self.engine.device.clicks(), THE_DRAWER)
        self.world('maxbag')
        job = self.run_until(lambda: self.engine.device.clicks().count(MISSION) >= 5, event_patches(upgrade=False))
        self.stop(job)
        self.assertEqual(self.engine.device.clicks(), [BAG, SELL_ALL] + THE_MISSIONS)
        self.world('challenge_main_ko', later=A_CHALLENGE_RUN)
        job = self.run_until(lambda: self.engine.device.clicks().count(UPGRADE_CLOSE) >= 1, event_patches(challenge=False))
        self.stop(job)
        self.assertEqual(self.engine.device.clicks(), THE_DRAWER)

    def test_the_numbers_travel_through_the_option_nodes(self):
        """One sale (the option) lets the arrow open the drawer again; EAB claims the missions only on a screen it
        has nothing else to do on, so they come after that visit."""
        self.world('maxbag', home='upgradeenable')
        job = self.run_until(lambda: self.engine.device.clicks().count(MISSION) >= 5, event_patches(sells='1'))
        self.stop(job)
        self.assertEqual(self.engine.device.clicks(), THE_DRAWER + [BAG, SELL_ALL] + THE_DRAWER + THE_MISSIONS)
        self.assertEqual(self.finish()['stats']['bag_clears'], 1)

    def test_a_number_eab_s_dialog_would_refuse_fails_the_task_before_anything_is_pressed(self):
        self.world('maxbag')
        with self.assertLogs('eabmobile', level='ERROR') as said:
            detail = self.engine.run('EventPrepare', event_patches(minutes='0'))
        self.assertTrue(detail.status.failed)
        self.assertEqual(self.engine.device.clicks(), [])
        self.assertIn('가방 확인 주기는 0보다 큰 숫자여야 합니다', ' '.join(said.output))
        self.assertFalse(self.journal.exists())   # nothing began: there is no session to record

    def test_slice_boundaries_re_enter_through_the_pipeline(self):
        """Every yield hands control back to the host, which calls again: the sale and its missions still come out
        right, blind mission taps after a hand-back included."""
        self.world('maxbag')
        with patch.object(runner_module, 'SLICE_SECONDS', 0.0):
            job = self.run_until(lambda: self.engine.device.clicks().count(MISSION) >= 5)
            self.stop(job)
        self.assertEqual(self.engine.device.clicks(), THE_DRAWER + [BAG, SELL_ALL] + THE_MISSIONS)
        self.assertEqual(self.finish()['stats']['bag_clears'], 1)

    def test_nothing_is_sent_after_the_stop(self):
        self.world('fever')
        job = self.run_until(lambda: len(self.engine.device.clicks()) >= 3)
        self.stop(job)
        sent = list(self.engine.device.inputs); time.sleep(0.3)
        self.assertEqual(self.engine.device.inputs, sent)
        self.assertFalse(self.engine.tasker.running)


if __name__ == '__main__':
    unittest.main()
