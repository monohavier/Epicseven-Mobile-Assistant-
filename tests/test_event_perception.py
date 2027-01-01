"""The event port's reader (maa/event_perception.py) on EAB's real captures of the 2026-12 minigame event: every
expectation is one of EAB's own tests (EAB tests/event/test_minigame_event.py,
TestMinigameObserverLanguageIndependent). The screens are EAB's fixture
tests/fixtures/event/minigame_ko_en_20261211.npz, 23 Korean and English screens, kept here losslessly (WebP) in
tests/maaengine/fixtures/event/. NumPy and Pillow are needed; the engine is not."""
import io, sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'resource-project' / 'agent'))
try:
    import numpy as np
    from PIL import Image
    from eabmobile.maa.event_perception import EventScreenReader
    from eabmobile.event.perception import ScreenState
    WHY = None
except ImportError as exc:
    np = None; WHY = str(exc)

FIXTURE = ROOT / 'tests' / 'maaengine' / 'fixtures' / 'event' / 'minigame_ko_en_20261211.npz'


def frames():
    """EAB's 23 screens as BGR arrays, decoded from the lossless WebP they are kept as."""
    with np.load(FIXTURE, allow_pickle=False) as packed:
        return {key: np.ascontiguousarray(np.asarray(Image.open(io.BytesIO(packed[key].tobytes())).convert('RGB'))[:, :, ::-1])
                for key in packed.files}


# (state, fever ready, resting, bag full) for each of EAB's screens
SCREENS = {
    'main': (ScreenState.MAIN_ACTIVE, False, False, False),
    'fever': (ScreenState.MAIN_ACTIVE, True, False, False),
    'main_eng1': (ScreenState.MAIN_ACTIVE, True, False, False),
    'main_eng2': (ScreenState.MAIN_ACTIVE, True, False, False),
    'maxbag': (ScreenState.BAG_FULL, False, False, True),
    'rest1': (ScreenState.MAIN_RESTING, True, True, False),
    'rest2': (ScreenState.MAIN_RESTING, True, True, False),
    'sellingitem': (ScreenState.BAG_OPEN, False, False, False),
    'sellingitem_eng1': (ScreenState.BAG_OPEN, False, False, False),
    'levelup_eng1': (ScreenState.REWARD_POPUP, False, False, False),
    'levelup_ko': (ScreenState.REWARD_POPUP, False, False, False),
    'fever_active_eng1': (ScreenState.MAIN_FEVER_ACTIVE, False, False, False),
    'upgradeenable': (ScreenState.MAIN_ACTIVE, False, False, False),
    'upgradelist': (ScreenState.UPGRADE_OPEN, False, False, False),
    'challenge_main_en': (ScreenState.MAIN_RESTING, False, True, False),
    'challenge_main_ko': (ScreenState.MAIN_RESTING, False, True, False),
    'challenge_popup_en': (ScreenState.CHALLENGE_OPEN, False, False, False),
    'challenge_popup_ko': (ScreenState.CHALLENGE_OPEN, False, False, False),
    'challenge_running_1': (ScreenState.CHALLENGE_RUNNING, False, False, False),
    'challenge_running_2': (ScreenState.CHALLENGE_RUNNING, False, False, False),
    'challenge_running_lightning': (ScreenState.CHALLENGE_RUNNING, False, False, False),
    'challenge_result_ko': (ScreenState.CHALLENGE_RESULT, False, False, False),
    'challenge_fail_ko': (ScreenState.CHALLENGE_FAILED, False, False, False),
}
N_BADGE = ('fever', 'main_eng1', 'main_eng2', 'maxbag', 'rest1', 'rest2', 'challenge_main_en', 'challenge_main_ko')
CHALLENGE_READY = ('challenge_main_en', 'challenge_main_ko', 'main_eng1', 'main_eng2')
NO_CHALLENGE = ('main', 'fever', 'maxbag', 'rest1', 'upgradeenable')


@unittest.skipUnless(np is not None, WHY or 'numpy and Pillow required')
class RealScreens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.see = EventScreenReader()
        cls.frames = frames()

    def test_every_screen_is_what_eab_s_observer_makes_of_it_whatever_the_language(self):
        self.assertEqual(set(self.frames), set(SCREENS))
        for key, (state, fever, resting, bag_full) in SCREENS.items():
            with self.subTest(key=key):
                obs = self.see.classify(self.frames[key])
                self.assertEqual(obs.screen_state, state)
                self.assertEqual((obs.fever_ready, obs.is_resting, obs.bag_full_indicator), (fever, resting, bag_full))
                if state is ScreenState.BAG_OPEN:
                    self.assertTrue(obs.details.get('sell_button_active'))
                if state is ScreenState.REWARD_POPUP:
                    self.assertEqual(obs.confirm_button_pos, (640, 692))
                if state is ScreenState.CHALLENGE_RESULT:
                    self.assertEqual(obs.confirm_button_pos, (640, 518))
                if state is ScreenState.CHALLENGE_FAILED:
                    self.assertEqual(obs.confirm_button_pos, (580, 516))
                if key == 'upgradeenable':
                    self.assertTrue(obs.upgrade_available); self.assertFalse(obs.upgrade_new_badge)
                if key in N_BADGE:
                    self.assertFalse(obs.upgrade_available); self.assertTrue(obs.upgrade_new_badge)
                    self.assertEqual(obs.upgrade_button_pos, (66, 456))
                if key in ('main', 'fever_active_eng1'):
                    self.assertFalse(obs.upgrade_new_badge)
                if key == 'upgradelist':
                    # the drawer's cost is not read for its colour (EAB v1.8.12 took that reading out)
                    self.assertNotIn('first_upgrade_red_cost', obs.details)
                    self.assertEqual(obs.confirm_button_pos, (148, 628))
                if key in CHALLENGE_READY:
                    self.assertTrue(obs.challenge_ready); self.assertEqual(obs.challenge_button_pos, (640, 130))
                if key in NO_CHALLENGE:
                    self.assertFalse(obs.challenge_ready); self.assertIsNone(obs.challenge_button_pos)
                if key in ('challenge_popup_en', 'challenge_popup_ko'):
                    self.assertTrue(obs.challenge_ready); self.assertTrue(obs.details.get('popup_challenge_ready'))
                    self.assertEqual(obs.confirm_button_pos, (640, 632))

    def test_the_main_screen_s_points_are_eab_s(self):
        obs = self.see.classify(self.frames['main'])
        self.assertEqual((obs.bag_button_pos, obs.fever_button_pos), ((892, 650), (1031, 650)))
        upgrade = self.see.classify(self.frames['upgradeenable'])
        self.assertEqual((upgrade.upgrade_button_pos, upgrade.challenge_button_pos), ((66, 456), None))
        drawer = self.see.classify(self.frames['upgradelist'])
        self.assertEqual(drawer.confirm_button_pos, (148, 628))

    def test_the_result_and_the_failure_do_not_depend_on_their_lettering(self):
        result = self.frames['challenge_result_ko'].copy()
        result[150:200, 440:840] = 0; result[210:245, 560:720] = 255; result[500:536, 580:700] = 0
        obs = self.see.classify(result)
        self.assertEqual((obs.screen_state, obs.confirm_button_pos), (ScreenState.CHALLENGE_RESULT, (640, 518)))
        failed = self.frames['challenge_fail_ko'].copy()
        failed[150:200, 440:840] = 0; failed[285:405, 340:940] = 255; failed[550:575, 530:760] = 0
        obs = self.see.classify(failed)
        self.assertEqual((obs.screen_state, obs.confirm_button_pos), (ScreenState.CHALLENGE_FAILED, (580, 516)))

    def test_the_challenge_needs_all_four_green_lights_on_its_own_button(self):
        popup = self.frames['challenge_popup_ko'].copy()
        popup[650:669, 666:685] = (50, 50, 50)   # the fourth light of the bottom button
        obs = self.see.classify(popup)
        self.assertEqual(obs.screen_state, ScreenState.CHALLENGE_OPEN)
        self.assertFalse(obs.challenge_ready); self.assertFalse(obs.details.get('popup_challenge_ready'))
        self.assertEqual(obs.confirm_button_pos, (640, 692))   # closed, not started

    def test_a_cost_in_red_alone_does_not_change_the_card(self):
        """EAB v1.8.12: the cost's colour is not read — a tap that cannot be paid for is known by the card not
        changing, never by a colour that may be something else."""
        drawer = self.frames['upgradelist'].copy()
        drawer[620:638, 130:195] = (30, 30, 220)
        obs = self.see.classify(drawer)
        self.assertEqual(obs.screen_state, ScreenState.UPGRADE_OPEN)
        self.assertEqual(obs.confirm_button_pos, (148, 628))
        self.assertNotIn('first_upgrade_red_cost', obs.details)
        before = self.see.first_upgrade_card(self.frames['upgradelist'])
        self.assertFalse(self.see.card_changed(before, self.see.first_upgrade_card(drawer)))
        replaced = self.frames['upgradelist'].copy()
        replaced[360:660, 46:252] = replaced[360:660, 252:458]   # the next card has moved into the first place
        self.assertTrue(self.see.card_changed(before, self.see.first_upgrade_card(replaced)))
        self.assertFalse(self.see.card_changed(before, None))

    def test_the_sell_all_button_is_known_by_its_frame_not_its_lettering(self):
        for key in ('sellingitem', 'sellingitem_eng1'):
            with self.subTest(key=key):
                frame = self.frames[key].copy(); frame[606:646, 550:730] = 0
                obs = self.see.classify(frame)
                self.assertEqual(obs.screen_state, ScreenState.BAG_OPEN)
                self.assertTrue(obs.details.get('sell_button_active'))
                self.assertEqual(obs.confirm_button_pos, (640, 626))

    def test_a_screen_that_is_none_of_them_is_unknown(self):
        obs = self.see.classify(np.zeros((720, 1280, 3), np.uint8))
        self.assertEqual(obs.screen_state, ScreenState.UNKNOWN)
        self.assertIsNone(obs.confirm_button_pos)

    def test_the_scores_and_counts_are_reported_for_the_log(self):
        """EAB keeps every score and pixel count in `details`; a run that stops on a screen is read from them."""
        obs = self.see.classify(self.frames['main'])
        self.assertGreaterEqual(obs.details['bag_chest_score'], .85)
        self.assertGreaterEqual(obs.details['coin_icon_score'], .85)
        # ten marker scores and the seven measures of the main screen
        self.assertEqual(set(obs.details),
                         {'bag_chest_score', 'coin_icon_score', 'storage_modal_corner_score', 'upgrade_drawer_corner_score',
                          'challenge_modal_corner_score', 'challenge_running_gem_score', 'challenge_retry_icon_score',
                          'challenge_result_corner_score', 'challenge_result_watermark_score', 'challenge_fail_back_score',
                          'bag_full_red_px', 'stamina_cyan_px', 'fever_fire_px', 'fever_active_border_px', 'upgrade_arrow_px',
                          'upgrade_new_badge_px', 'challenge_top_dots'})
        self.assertEqual(len(obs.details['challenge_top_dots']), 4)
        full = self.see.classify(self.frames['maxbag'])
        self.assertGreaterEqual(full.details['bag_full_red_px'], 1200)
        self.assertLess(self.see.classify(self.frames['main']).details['bag_full_red_px'], 1200)


if __name__ == '__main__':
    unittest.main()
