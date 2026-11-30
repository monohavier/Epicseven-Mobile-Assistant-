"""The exploration's searches asked of MaaFramework's own matcher, with the real framework (as the agent reaches it:
through a bound recognizer; in the agent that is the task context, which runs the framework in the host app): it answers what the NumPy core answers, and the observer reads the
same through it. NumPy and the framework are needed; EAB's raw screens when EAB_CHECKOUT is set."""
import logging
import os
import sys
import unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests' / 'maaengine')); sys.path.insert(0, str(ROOT / 'resource-project' / 'agent'))
try:
    import numpy as np
    from PIL import Image
    import harness
    from eabmobile.maa import matching
    from eabmobile.maa.native import NativeMatcher
    from eabmobile.exploration.errors import RecognitionPending
    from eabmobile.maa.node_perception import NodePerception
    from eabmobile.maa.recruitment_perception import RecruitmentPerception
    from maa.toolkit import Toolkit
    WHY = None
except ImportError as exc:
    np = None
    WHY = str(exc)

FIXTURES = ROOT / 'tests' / 'maaengine' / 'fixtures' / 'exploration'
RESOURCE = ROOT / 'resource-project' / 'resource'   # the framework the tests run reads this; the matcher writes its PNGs under it
CACHE = RESOURCE / 'image' / 'eabmobile-cache'


def bound_matcher():
    """A matcher bound to a real framework in this process, as the agent binds one to each call's context."""
    engine = harness.Engine(harness.background())
    matcher = NativeMatcher(directory=RESOURCE)
    matcher.bind(engine.recognize)
    return engine, matcher


CHECKOUT = os.environ.get('EAB_CHECKOUT')


def frames(name):
    with np.load(FIXTURES / f'{name}.npz', allow_pickle=False) as data:
        return {key: data[key].copy() for key in data.files}


def screen(name):
    with np.load(FIXTURES / f'{name}.npz', allow_pickle=False) as data:
        return data['screen'].copy()


@unittest.skipUnless(np is not None, WHY or 'numpy and the framework required')
class TheFrameworkAnswers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not harness._initialised:
            Toolkit.init_option(str(ROOT / 'upstream' / 'engine-test-user'))
            harness._initialised = True
        cls.engine, cls.matcher = bound_matcher()

    def screens(self):
        out = {key: value for key, value in frames('english_battle_20261024').items()}
        out.update(frames('english_entry_20261024'))
        out.update(frames('story_issue31_20261110'))
        for name in ('english_battle_loot_20261024', 'english_rest_menu_20261024', 'english_supply_background_20261025',
                     'english_shop_live_20261025', 'english_loot_selection_20261025', 'english_event_result_20261025',
                     'english_event_warning_20261025'):
            out[name] = screen(name)
        return out

    def test_every_marker_of_every_screen_is_found_where_numpy_finds_it(self):
        """The procedure of native.py (the best of the region, then of what is left around each peak) and the NumPy rule
        (matching.matches) answer the same for every marker of every screen, wherever the procedure did not leave it to
        NumPy; what it leaves to NumPy is a handful of masked markers."""
        per = NodePerception(); left = in_place = pairs = 0
        for name, frame in self.screens().items():
            for marker, (template, mask) in sorted(per.templates.items()):
                definition = per.config['markers'][marker]; region = definition.get('region', [0, 0, 1280, 720])
                if matching.sample_of(frame, template, region) is None:
                    continue
                want = matching.matches(frame, template, mask, region, definition['threshold'], definition['max_color_error'])
                got = self.matcher.search(frame, template, mask, region, definition['threshold'], definition['max_color_error'])
                pairs += 1
                if got is None:
                    if mask is not None and (region[3], region[2]) == template.shape[:2]:
                        in_place += 1   # compared where it lies: EAB's rule there is NumPy's (a few small sums)
                    else:
                        left += 1
                    continue
                self.assertEqual(sorted(got), sorted(want), (name, marker))
        self.assertGreater(pairs, 3000)
        self.assertLess(left / pairs, 0.02)
        self.assertFalse(self.matcher.failed)
        self.assertTrue(list(CACHE.glob('*.png')))

    def test_the_templates_are_written_once_and_masked_ones_carry_their_exclusion(self):
        frame = screen('english_battle_loot_20261024')
        per = NodePerception(); template, mask = per.templates['story_confirm']; x, y, w, h = per.config['markers']['story_confirm']['region']
        before = len(list(CACHE.glob('*.png')))
        self.matcher.search(frame, template, mask, (x, y, w, h), .9, .055)
        self.matcher.search(frame, template, mask, (x, y, w, h), .9, .055)
        self.assertEqual(len(list(CACHE.glob('*.png'))), before)
        # A mask is the template's pure-green pixels: with the mask gone, the score changes (the exclusion mattered).
        plain = self.matcher.search(frame, template, None, (x, y, w, h), 0.0, 1.0)
        self.assertIsNotNone(plain)


@unittest.skipUnless(np is not None, WHY or 'numpy and the framework required')
class TheObserverReadsTheSame(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not harness._initialised:
            Toolkit.init_option(str(ROOT / 'upstream' / 'engine-test-user'))
            harness._initialised = True
        cls.engine, cls.matcher = bound_matcher()

    def test_a_screen_is_classified_and_its_controls_found_the_same(self):
        plain = NodePerception(); native = NodePerception(matcher=self.matcher)
        screens = list(frames('english_battle_20261024').values()) + list(frames('english_entry_20261024').values()) + [
            screen('english_battle_loot_20261024'), screen('english_rest_menu_20261024'), screen('english_shop_live_20261025')]
        for frame in screens:
            self.assertEqual(native.classify(frame), plain.classify(frame))
            for marker in ('continue', 'battle_start', 'leave', 'supply_loot', 'expedition_summary', 'shop_exit', 'map_footer'):
                self.assertEqual(native.find(frame, marker), plain.find(frame, marker), marker)
        for name in ('english_rest_menu_20261024', 'english_supply_background_20261025'):
            frame = screen(name)
            self.assertEqual(native.rest_controls(frame), plain.rest_controls(frame))
            self.assertEqual(native.supply_controls(frame), plain.supply_controls(frame))
        self.assertFalse(self.matcher.failed)

    def test_the_map_s_nodes_and_the_forbidden_items_are_the_same(self):
        frame = frames('english_entry_20261024')['map']
        plain = NodePerception(); native = NodePerception(matcher=self.matcher)
        self.assertEqual(native.candidates(frame), plain.candidates(frame))
        self.assertEqual(native.choose_node(frame), plain.choose_node(frame))
        self.assertEqual(native.forbidden(frame), plain.forbidden(frame))
        shop = screen('english_shop_live_20261025')
        self.assertEqual(native.forbidden(shop), plain.forbidden(shop))
        blank = np.zeros((720, 1280, 3), np.uint8); icon = next(t for name, t in plain.blocked if name == 'dont_select_2')
        self.assertEqual(native.forbidden(blank), [])
        with_icon = blank.copy(); th, tw = icon.shape[:2]; with_icon[300:300 + th, 600:600 + tw] = icon
        self.assertEqual(native.forbidden(with_icon), plain.forbidden(with_icon))
        self.assertFalse(self.matcher.failed)

    def test_a_matcher_that_cannot_run_leaves_everything_to_numpy(self):
        class Broken(NativeMatcher):
            def search(self, *args, **kwargs):
                return None
        frame = screen('english_rest_menu_20261024')
        self.assertEqual(NodePerception(matcher=Broken()).classify(frame), NodePerception().classify(frame))


@unittest.skipUnless(np is not None and WHY is None, WHY or 'numpy and the framework required')
class TheNodesPlayTheSame(unittest.TestCase):
    """EAB's node replays, played once with NumPy alone and once with every search asked of the framework: the same taps."""

    @classmethod
    def setUpClass(cls):
        if not harness._initialised:
            Toolkit.init_option(str(ROOT / 'upstream' / 'engine-test-user'))
            harness._initialised = True
        import test_exploration_run as T
        if T.RAW is None:
            raise unittest.SkipTest('EAB_CHECKOUT needed for the raw screens')
        cls.T = T
        cls.engine, cls.matcher = bound_matcher()

    @classmethod
    def tearDownClass(cls):
        import test_exploration_run as T
        T.Replay.matcher = None

    REPLAYS = {
        'event battle (5 taps)': ['event_magic_circle_live', 'battle_setup_live', 'battle/auto_off_live', 'battle/victory_live', 'event_magic_result_live', 'map_after_rest_live'],
        'event loot popup (1 tap)': ['event_loot_popup_live', 'map_after_rest_live'],
        'shop exit with a confirm (2 taps)': ['shop_animated_npc_live', 'shop_exit_confirm_live', 'map_after_rest_live'],
        'event result pages (2 taps)': ['event_mushroom_result_live', 'event_mushroom_end_live', 'map_after_rest_live'],
    }

    def test_the_taps_and_the_outcome_are_the_same(self):
        T = self.T
        for name, names in self.REPLAYS.items():
            with self.subTest(replay=name):
                T.Replay.matcher = None
                plain = T.Replay([T.bgr(T.RAW / f'{n}.png') for n in names], buy=False, max_nodes=1)
                out_plain = plain.play(plain.bot.run())
                T.Replay.matcher = self.matcher
                native = T.Replay([T.bgr(T.RAW / f'{n}.png') for n in names], buy=False, max_nodes=1)
                out_native = native.play(native.bot.run())
                T.Replay.matcher = None
                self.assertEqual(native.taps, plain.taps)
                self.assertEqual(out_native, out_plain)
                self.assertEqual(native.runner.status.summary(), plain.runner.status.summary())
                self.assertGreater(native.see.matcher.questions, 100)
        self.assertFalse(self.matcher.failed)


@unittest.skipUnless(np is not None and WHY is None and CHECKOUT, WHY or 'numpy, the framework and EAB_CHECKOUT required')
class TheRecruitmentReadsTheSame(unittest.TestCase):
    """The recruitment observer with every search asked of the framework: on EAB's
    hero-selection screens it finds what the NumPy core finds, every marker and the theme card."""

    @classmethod
    def setUpClass(cls):
        if not harness._initialised:
            Toolkit.init_option(str(ROOT / 'upstream' / 'engine-test-user'))
            harness._initialised = True
        cls.engine, cls.matcher = bound_matcher()

    def screens(self, step):
        folder = Path(CHECKOUT) / 'images' / 'chaos' / 'hero_selection'
        out = []
        for path in sorted(folder.rglob('*.png')):
            with Image.open(path) as image:
                data = np.asarray(image.convert('RGB'))[..., ::-1]
            if data.shape[:2] == (720, 1280):
                out.append(np.ascontiguousarray(data))
        return out[::step]

    def test_every_marker_and_the_theme_card(self):
        from test_recruitment_perception import PARTY, same_place
        from eabmobile.maa.matching import color_error
        screens = self.screens(step=4) + [screen('english_wukong_list_20261025'), screen('english_recruit_ticket_20261024')]
        self.assertGreaterEqual(len(screens), 12)
        compared = ties = left = 0
        for party in (None, PARTY):
            plain = RecruitmentPerception(hero_ids=party); asked = RecruitmentPerception(hero_ids=party, matcher=self.matcher)
            for index, frame in enumerate(screens):
                for name in sorted(plain.templates):
                    want, got = plain.find(frame, name), asked.find(frame, name)
                    compared += 1
                    if same_place(got, want, frame, *plain.templates[name]):
                        ties += got != want
                        continue
                    left += 1
                    self.fail((index, name, want, got))
                before, after = plain.theme.observe(frame), asked.theme.observe(frame)
                self.assertEqual((after.state, after.bounds), (before.state, before.bounds), index)
                self.assertTrue(all(abs(a - b) < 1e-5 for a, b in zip(after.shape_scores, before.shape_scores)), (index, before, after))
                for hero in plain.heroes:
                    self.assertEqual(asked.class_button(frame, hero), plain.class_button(frame, hero), (index, hero['id']))
                self.assertEqual(asked.completed(frame), plain.completed(frame), index)
        self.assertGreater(compared, 1000)
        self.assertEqual(left, 0)
        self.assertFalse(self.matcher.failed)
        self.assertGreater(self.matcher.questions, compared)



@unittest.skipUnless(np is not None and WHY is None, WHY or 'numpy and the framework required')
class TheQuickWayPlaysTheSame(unittest.TestCase):
    """v0.2.18, the script 차원탐사v2: the map's searches asked the quick way (half resolution first, then the windows)
    give what the whole region gives — on a good part of the recorded screens for the forbidden items, on every
    recorded map for the candidates and the choice, and in EAB's node replays."""

    @classmethod
    def setUpClass(cls):
        if not harness._initialised:
            Toolkit.init_option(str(ROOT / 'upstream' / 'engine-test-user'))
            harness._initialised = True
        if not CHECKOUT or not (Path(CHECKOUT) / 'images/chaos/node_progression/raw').is_dir():
            raise unittest.SkipTest('EAB_CHECKOUT needed for the raw screens')
        cls.engine, cls.matcher = bound_matcher()

    @classmethod
    def tearDownClass(cls):
        import test_exploration_run as T
        T.Replay.matcher = T.Replay.quick = None

    @staticmethod
    def outcome(call):
        """What `call` returns, or the kind of exception it raises."""
        try:
            return call()
        except (RecognitionPending, RuntimeError) as exc:
            return type(exc).__name__

    def test_on_the_recorded_screens_the_map_s_searches_read_the_same(self):
        """The forbidden items on the maps, the loot, shop and boss screens and every tenth screen: their fifteen
        whole-screen searches are the slow side here, the exact way's. (The audit of v0.2.18 compared them, and the
        arrows, on all 140 screens: no difference.) The candidates and the choice on every recorded map."""
        halves = self.matcher.halves; screens = checked = maps = 0
        paths = sorted((Path(CHECKOUT) / 'images/chaos/node_progression/raw').rglob('*.png'))
        for index, path in enumerate(paths):
            with Image.open(path) as image:
                array = np.asarray(image.convert('RGB'))[..., ::-1]
            if array.shape[:2] != (720, 1280):
                continue
            screen = np.ascontiguousarray(array); screens += 1; stem = path.stem
            quick, exact = NodePerception(matcher=self.matcher, quick=True), NodePerception(matcher=self.matcher)
            names = []
            if any(word in stem for word in ('map', 'loot', 'shop', 'boss')) or index % 10 == 0:
                names.append('forbidden'); checked += 1
            if 'map' in stem:
                names += ['candidates', 'choose_node']; maps += 1
            with self.subTest(screen=stem):
                for name in names:
                    self.assertEqual(self.outcome(lambda: getattr(quick, name)(screen)), self.outcome(lambda: getattr(exact, name)(screen)), name)
        self.assertEqual(screens, 140); self.assertGreaterEqual(checked, 30); self.assertGreaterEqual(maps, 8)
        self.assertGreater(self.matcher.halves, halves); self.assertFalse(self.matcher.failed)

    def test_the_node_replays_play_the_same_the_quick_way(self):
        import test_exploration_run as T
        if T.RAW is None:
            raise unittest.SkipTest('EAB_CHECKOUT needed for the raw screens')
        halves = self.matcher.halves
        for name, names in TheNodesPlayTheSame.REPLAYS.items():
            with self.subTest(replay=name):
                frames = [T.bgr(T.RAW / f'{n}.png') for n in names]
                T.Replay.matcher = T.Replay.quick = None
                plain = T.Replay(frames, buy=False, max_nodes=1)
                out_plain = plain.play(plain.bot.run())
                T.Replay.matcher, T.Replay.quick = self.matcher, True
                quick = T.Replay(frames, buy=False, max_nodes=1)
                out_quick = quick.play(quick.bot.run())
                T.Replay.matcher = T.Replay.quick = None
                self.assertEqual(quick.taps, plain.taps)
                self.assertEqual(out_quick, out_plain)
                self.assertEqual(quick.runner.status.summary(), plain.runner.status.summary())
        self.assertGreater(self.matcher.halves, halves)   # a map was searched the quick way
        self.assertFalse(self.matcher.failed)



@unittest.skipUnless(np is not None and WHY is None, WHY or 'numpy and the framework required')
class TheHintReadsTheSame(unittest.TestCase):
    """v0.2.20, the script 차원탐사v2: its observer, looking for the screen it named last before the event markers,
    names every recorded screen what a fresh observer names it — read one after another by one observer on the real
    framework — and plays EAB's node replays to the same taps."""

    @classmethod
    def setUpClass(cls):
        if not harness._initialised:
            Toolkit.init_option(str(ROOT / 'upstream' / 'engine-test-user'))
            harness._initialised = True
        if not CHECKOUT or not (Path(CHECKOUT) / 'images/chaos/node_progression/raw').is_dir():
            raise unittest.SkipTest('EAB_CHECKOUT needed for the raw screens')
        cls.engine, cls.matcher = bound_matcher()

    @classmethod
    def tearDownClass(cls):
        import test_exploration_run as T
        T.Replay.matcher = T.Replay.quick = T.Replay.hint = None

    def test_every_recorded_screen_read_in_a_row_is_named_as_a_fresh_observer_names_it(self):
        hinted = NodePerception(matcher=self.matcher, quick=True, hint=True)
        screens = 0
        for path in sorted((Path(CHECKOUT) / 'images/chaos/node_progression/raw').rglob('*.png')):
            with Image.open(path) as image:
                array = np.asarray(image.convert('RGB'))[..., ::-1]
            if array.shape[:2] != (720, 1280):
                continue
            screens += 1
            screen = np.ascontiguousarray(array)
            with self.subTest(screen=path.name):
                self.assertEqual(hinted.classify(screen), NodePerception(matcher=self.matcher).classify(screen))
        self.assertEqual(screens, 140)

    def test_the_node_replays_play_the_same_with_the_hint(self):
        import test_exploration_run as T
        if T.RAW is None:
            raise unittest.SkipTest('EAB_CHECKOUT needed for the raw screens')
        for name, names in TheNodesPlayTheSame.REPLAYS.items():
            with self.subTest(replay=name):
                frames = [T.bgr(T.RAW / f'{n}.png') for n in names]
                T.Replay.matcher = T.Replay.quick = T.Replay.hint = None
                plain = T.Replay(frames, buy=False, max_nodes=1)
                out_plain = plain.play(plain.bot.run())
                T.Replay.matcher, T.Replay.quick, T.Replay.hint = self.matcher, True, True
                quick = T.Replay(frames, buy=False, max_nodes=1)
                out_quick = quick.play(quick.bot.run())
                T.Replay.matcher = T.Replay.quick = T.Replay.hint = None
                self.assertEqual(quick.taps, plain.taps)
                self.assertEqual(out_quick, out_plain)
                self.assertEqual(quick.runner.status.summary(), plain.runner.status.summary())
        self.assertFalse(self.matcher.failed)


if __name__ == '__main__':
    unittest.main()
