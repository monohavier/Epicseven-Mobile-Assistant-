"""EAB's template searches asked of MaaFramework's own matcher (v0.2.16, eabmobile.maa.native), on made-up screens with
a stand-in for the framework. The real framework has its own tests under tests/maaengine/."""
import sys, unittest, zlib, struct
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'resource-project' / 'agent'))
try:
    import numpy as np
    from eabmobile.maa import cv, matching
    from eabmobile.maa.native import BAND_AREA, CANNOT, HALF_KEEP, HALF_REACH, NATIVE, NUMPY, QUICK_AREA, NativeMatcher, cpu_implementer, decides, half_of
    WHY = None
except ImportError as exc:
    np = None
    WHY = str(exc)

FIXTURES = ROOT / 'tests' / 'maaengine' / 'fixtures' / 'exploration'


def screen(name='english_battle_20261024', key='victory'):
    with np.load(FIXTURES / f'{name}.npz', allow_pickle=False) as data:
        return data[key].copy()


class StandIn:
    """What the framework answers, from a score map (the NumPy one, or one given): the positions at or above 0.1 whose
    overlap with a kept higher one is a fifth of their area are dropped (MaaFramework's NMS), the highest first. Only
    positions inside the rectangle asked for are looked at."""

    def __init__(self, maps=None):
        self.calls = 0
        self.maps = maps   # (template, rect) -> map of the rectangle, when the screen is not a screen
        self._maps = {}   # (frame, template, mask) -> the shape map of the whole screen, each made once

    def ask(self, frame, template, mask, rect, threshold):
        self.calls += 1
        x, y, w, h = rect
        th, tw = template.shape[:2]
        if self.maps is not None:
            scores = self.maps(template, rect)
        else:
            key = (id(frame), id(template), id(mask))
            cached = self._maps.get(key)
            if cached is None or cached[0] is not frame or cached[1] is not template:   # the arrays are held, so an id is not reused
                # the framework scores the shape under a mask; EAB's score is the lesser of that and the colour term.
                # A position's score is the same whatever rectangle it is asked in.
                cached = self._maps[key] = (frame, template, matching.ncc_map(frame, template, mask) if mask is not None
                                            else matching.score_map(frame, template))
            scores = cached[2][y:y + h - th + 1, x:x + w - tw + 1]
        th, tw = template.shape[:2]
        raw = [(float(scores[r, c]), x + c, y + r) for r, c in zip(*np.nonzero(scores >= 0.1))]
        raw.sort(key=lambda place: -place[0])
        kept = []
        for place in raw:
            if all(max(0, tw - abs(place[1] - k[1])) * max(0, th - abs(place[2] - k[2])) < 0.2 * th * tw for k in kept):
                kept.append(place)
        return kept


def matcher_with(stand_in):
    return NativeMatcher(directory=None, ask=stand_in.ask)


@unittest.skipUnless(np is not None, WHY or 'numpy required')
class TheRule(unittest.TestCase):
    def setUp(self):
        self.frame = screen()
        self.template = self.frame[630:684, 500:712].copy()   # a 212x54 patch of the victory screen's lower half
        self.frame[630:684, 500:712] = 0   # taken out: what is looked for is only what a test puts in

    def test_a_copy_is_found_where_it_is_and_the_rest_of_the_region_is_asked_once_more(self):
        """One question finds it; the part of the region outside the box around it (here a band of three rows) is asked
        whether there is a second peak."""
        stand = StandIn(); self.frame[630:684, 500:712] = self.template
        self.assertEqual(matcher_with(stand).search(self.frame, self.template, None, (400, 600, 400, 100), .9, .055), [(500, 630, 212, 54)])
        self.assertEqual(stand.calls, 2)

    def test_nothing_at_or_above_the_threshold_is_nothing_with_one_question(self):
        stand = StandIn()
        self.assertEqual(matcher_with(stand).search(self.frame, self.template, None, (0, 0, 480, 400), .9, .055), [])
        self.assertEqual(stand.calls, 1)
        self.assertEqual(matcher_with(StandIn()).search(self.frame, self.template, None, (0, 0, 480, 400), 1.5, .055), [])

    def test_a_region_outside_the_screen_or_smaller_than_the_template_is_nothing(self):
        self.assertEqual(matcher_with(StandIn()).search(self.frame, self.template, None, (0, 0, 1280, 721), .9), [])
        self.assertEqual(matcher_with(StandIn()).search(self.frame, self.template, None, (0, 0, 100, 20), .9), [])
        self.assertEqual(matcher_with(StandIn()).search(self.frame, self.template, None, (-10, 0, 200, 100), .9), [])

    def test_every_copy_is_found_even_in_a_band_narrower_than_the_template(self):
        """Three copies in a band 55 high with a template 32 high: EAB's window around the first peak covers every row of
        the band, and the others are still found, left and right of it, because the window is a box, not a band."""
        small = self.template[10:42, 100:128].copy()
        frame = np.zeros((720, 1280, 3), np.uint8); frame[:] = self.frame[0, 0]
        for x in (203, 523, 843):
            frame[539:571, x:x + 28] = small
        region, wanted = (180, 530, 930, 55), [(203, 539, 28, 32), (523, 539, 28, 32), (843, 539, 28, 32)]   # equal scores: reading order
        self.assertEqual(matching.matches(frame, small, None, region, .9, .06), wanted)
        self.assertEqual(matcher_with(StandIn()).search(frame, small, None, region, .9, .06), wanted)

    def test_peaks_the_framework_s_suppression_would_merge_are_eab_s_peaks(self):
        """Two peaks 0.6 of a template apart (EAB keeps both: its window reaches half a template; the framework's
        suppression reaches further), three in a row 0.55 apart, and four in a square: the answer is what EAB's rule
        takes from the map."""
        th, tw = 40, 60
        for spots in ([(300, 300), (336, 300)], [(300, 300), (333, 300), (366, 300)], [(300, 300), (333, 300), (300, 322), (333, 322)]):
            with self.subTest(spots=spots):
                full = np.zeros((720 - th + 1, 1280 - tw + 1))
                for sx, sy in spots:
                    full[sy - 2:sy + 3, sx - 2:sx + 3] = 0.95
                    full[sy, sx] = 0.99

                def maps(template, rect):
                    x, y, w, h = rect   # what the rectangle asked for shows of the map
                    return full[y:y + h - th + 1, x:x + w - tw + 1]
                blank = np.zeros((720, 1280, 3), np.uint8)
                region = (0, 0, 1280, 720)
                stand = StandIn(maps)
                found = matcher_with(stand).search(blank, np.zeros((th, tw, 3), np.uint8), None, region, .9, 1.0)
                self.assertEqual(sorted(found), sorted((sx, sy, tw, th) for sx, sy in spots))

    def test_the_same_as_the_numpy_rule_on_copies_under_noise(self):
        rng = np.random.default_rng(5)
        for trial in range(12):
            frame = (self.frame.astype(np.int16) + rng.integers(-12, 13, self.frame.shape)).astype(np.uint8)
            small = self.template[rng.integers(0, 30):rng.integers(30, 54), :].copy()
            for _ in range(rng.integers(0, 4)):
                x, y = int(rng.integers(0, 1000)), int(rng.integers(0, 600))
                view = frame[y:y + small.shape[0], x:x + small.shape[1]]
                if view.shape == small.shape:
                    view[...] = small
            region = (0, 0, 1280, 720)
            self.assertEqual(sorted(matcher_with(StandIn()).search(frame, small, None, region, .9, .06)),
                             sorted(matching.matches(frame, small, None, region, .9, .06)), trial)

    def test_a_window_that_passes_the_score_but_not_the_colour_error_is_not_found(self):
        dim = (self.template.astype(np.int16) - 60).clip(0, 255).astype(np.uint8)   # the same shape, darker
        frame = self.frame.copy(); frame[100:154, 100:312] = dim
        self.assertEqual(matching.search(frame, self.template, None, (0, 0, 1280, 720), .9, .055)[0], [])
        self.assertEqual(matcher_with(StandIn()).search(frame, self.template, None, (0, 0, 1280, 720), .9, .055), [])

    def test_a_masked_template_needs_eab_s_score_not_only_the_shape(self):
        """The framework scores the shape under the mask; EAB's score is the lesser of that and the colour term. Where
        the shape reaches the threshold and the colour does not, the answer is None: the caller searches with NumPy."""
        template = self.template.copy(); mask = np.ones(template.shape[:2], bool); mask[:, :60] = False
        dim = (template.astype(np.int16) - 60).clip(0, 255).astype(np.uint8)
        frame = self.frame.copy(); frame[100:154, 100:312] = dim
        self.assertEqual(matching.search(frame, template, mask, (0, 0, 1280, 720), .9, .09)[0], [])
        self.assertIsNone(matcher_with(StandIn()).search(frame, template, mask, (0, 0, 1280, 720), .9, .09))
        frame[100:154, 100:312] = template
        self.assertEqual(matching.search(frame, template, mask, (0, 0, 1280, 720), .9, .09)[0], [(100, 100, 212, 54)])
        self.assertEqual(matcher_with(StandIn()).search(frame, template, mask, (0, 0, 1280, 720), .9, .09), [(100, 100, 212, 54)])

    def test_a_masked_template_in_a_region_of_its_own_size_is_left_to_numpy(self):
        template = self.template.copy(); mask = np.ones(template.shape[:2], bool); mask[:, :60] = False
        self.assertIsNone(matcher_with(StandIn()).search(self.frame, template, mask, (500, 630, 212, 54), .9, .09))


@unittest.skipUnless(np is not None, WHY or 'numpy required')
class BigRegions(unittest.TestCase):
    """A region at least BAND_AREA big is not asked again whole for every peak: the framework's own list is taken,
    then the band around every result where its suppression could have hidden a peak, and so on; what EAB's rule takes
    from all of them is the answer. The stand-in answers from maps drawn here, where peaks sit wherever the test
    puts them, including the places the framework's suppression hides."""

    def setUp(self):
        self.th, self.tw = 40, 60
        self.template = np.zeros((self.th, self.tw, 3), np.uint8)
        self.blank = np.zeros((720, 1280, 3), np.uint8)
        self.whole = (0, 0, 1280, 720)

    def peaks_of(self, full, threshold=.9, limit=100):
        """EAB's peaks of a map, by the rule itself (the port's), in (x, y)."""
        return [(x, y) for _, x, y in matching.take_peaks(matching.candidates(full, threshold), self.tw, self.th, limit)]

    def ask_with(self, full, threshold=.9, hiding=None):
        """A stand-in seeing the map `full`, as the framework would (its suppression); `hiding` drops places."""
        def maps(template, rect):
            x, y, w, h = rect
            return full[y:y + h - self.th + 1, x:x + w - self.tw + 1]
        stand = StandIn(maps=maps)
        def ask(frame, template_, mask_, rect, threshold_):
            kept = stand.ask(frame, template_, mask_, rect, threshold_)
            return [place for place in kept if not hiding or not hiding(place)]
        return stand, NativeMatcher(directory=None, ask=ask)

    def test_peaks_the_framework_s_suppression_hides_are_found_in_the_band(self):
        full = np.zeros((720 - self.th + 1, 1280 - self.tw + 1))
        for sx, sy in ((300, 300), (336, 300), (300, 322), (333, 322), (900, 500)):
            full[sy - 2:sy + 3, sx - 2:sx + 3] = 0.95
            full[sy, sx] = 0.99
        stand, matcher = self.ask_with(full)
        found = matcher.search(self.blank, self.template, None, self.whole, .9, 1.0)
        self.assertEqual(sorted(found), sorted((sx, sy, self.tw, self.th) for sx, sy in self.peaks_of(full)))
        self.assertLess(stand.calls, 40)   # one over the region, narrow ones around the five peaks

    def test_a_peak_behind_a_result_eab_s_rule_discards_is_still_found(self):
        """Three high places half a template apart in a row and a fourth a little beyond the middle one: the framework
        keeps the first and hides the rest; EAB keeps the first and the last (the middle ones are in the first's box)."""
        full = np.zeros((720 - self.th + 1, 1280 - self.tw + 1))
        for sx, score in ((300, 0.99), (330, 0.97), (360, 0.96), (392, 0.95)):
            full[300, sx] = score; full[298:303, sx - 2:sx + 3] = np.maximum(full[298:303, sx - 2:sx + 3], 0.93)
        stand, matcher = self.ask_with(full)
        found = matcher.search(self.blank, self.template, None, self.whole, .9, 1.0)
        self.assertEqual(sorted(found), sorted((sx, 300, self.tw, self.th) for sx, _ in self.peaks_of(full)))

    def test_a_masked_template_whose_taken_peak_fails_the_colour_term_is_left_to_numpy(self):
        full = np.zeros((720 - self.th + 1, 1280 - self.tw + 1)); full[300, 300] = 0.99
        template = np.zeros((self.th, self.tw, 3), np.uint8); mask = np.ones((self.th, self.tw), bool); mask[:, 30:] = False
        frame = self.blank.copy(); frame[300:340, 300:360] = 60   # shape right (flat is flat), colour off
        stand, matcher = self.ask_with(full)
        self.assertIsNone(matcher.search(frame, template, mask, self.whole, .9, .09))   # None, not CANNOT: search's convention

    def test_the_region_is_asked_whole_once_and_the_rest_is_narrow(self):
        full = np.zeros((720 - self.th + 1, 1280 - self.tw + 1)); full[298:303, 298:303] = 0.95; full[300, 300] = 0.99
        areas = []
        stand, matcher = self.ask_with(full)
        inner = matcher._ask
        def sized(*args):
            x, y, w, h = args[3]; areas.append(w * h)
            return inner(*args)
        matcher._ask = sized
        self.assertEqual(matcher.search(self.blank, self.template, None, self.whole, .9, 1.0), [(300, 300, self.tw, self.th)])
        self.assertEqual(len(areas), 5); self.assertEqual(areas[0], 1280 * 720)
        self.assertTrue(all(area < 0.02 * 1280 * 720 for area in areas[1:]), areas)

    def test_a_small_region_keeps_the_pieces(self):
        """Under BAND_AREA the old procedure (every piece left after each peak) stays: it is cheap there and exact."""
        stand = StandIn(); matcher = NativeMatcher(directory=None, ask=stand.ask)
        self.assertLess(330 * 80, BAND_AREA)
        frame = screen(); template = frame[600:660, 500:640].copy()
        self.assertEqual(matcher.search(frame, template, None, (400, 600, 400, 100), .9, .055), [(500, 600, 140, 60)])


@unittest.skipUnless(np is not None, WHY or 'numpy required')
class TheRecruitmentRules(unittest.TestCase):
    """What the recruitment observer asks (matching.find_unique, find_best, find_portrait and the best score of a
    whole screen for the theme card), answered the same through the matcher."""

    def setUp(self):
        self.frame = screen()
        self.template = self.frame[600:660, 500:640].copy()   # a 140x60 patch
        self.frame[600:660, 500:640] = 0
        self.matcher = matcher_with(StandIn())
        self.whole = (0, 0, 1280, 720)

    def put(self, frame, x, y, patch=None):
        patch = self.template if patch is None else patch
        frame[y:y + patch.shape[0], x:x + patch.shape[1]] = patch

    def test_unique_is_one_clean_copy_and_no_second(self):
        frame = self.frame.copy(); self.put(frame, 300, 300)
        self.assertEqual(self.matcher.unique(frame, self.template, None, self.whole, .9, .09), (300, 300, 140, 60))
        self.assertEqual(matching.find_unique(frame, self.template, None, self.whole, .9, .09), (300, 300, 140, 60))
        frame = frame.copy(); self.put(frame, 700, 300)   # the stand-in keeps a frame's map while the frame is the same object
        self.assertIsNone(self.matcher.unique(frame, self.template, None, self.whole, .9, .09))
        self.assertIsNone(matching.find_unique(frame, self.template, None, self.whole, .9, .09))
        dark = self.frame.copy(); self.put(dark, 300, 300, (self.template.astype(np.int16) - 60).clip(0, 255).astype(np.uint8))
        self.assertIsNone(self.matcher.unique(dark, self.template, None, self.whole, .9, .09))
        self.assertIsNone(matching.find_unique(dark, self.template, None, self.whole, .9, .09))
        self.assertEqual(self.matcher.unique(self.frame.copy(), self.template, None, self.whole, .9, .09), None)

    def test_unique_costs_the_region_once_and_then_only_the_band_around_the_peak(self):
        """The framework's own list holds every position at or above the threshold that is not under its suppression
        (a fifth of the area): two there are two for EAB at once. A second peak it hid can only be in the band between
        its suppression and EAB's box around the first, so that band alone is asked, in four narrow pieces."""
        frame = self.frame.copy(); self.put(frame, 300, 300)
        stand = StandIn(); areas = []
        def sized(frame_, template_, mask_, rect, threshold_):
            areas.append(rect[2] * rect[3])
            return stand.ask(frame_, template_, mask_, rect, threshold_)
        self.matcher = NativeMatcher(directory=None, ask=sized)
        self.assertEqual(self.matcher.unique(frame, self.template, None, self.whole, .9, .09), (300, 300, 140, 60))
        self.assertEqual(len(areas), 5)
        self.assertLess(areas[0], 1280 * 720 + 1)
        self.assertTrue(all(area < 0.05 * 1280 * 720 for area in areas[1:]), areas)
        # A second peak 0.6 of a template to the right of the first (a second copy cannot overlap the first in pixels,
        # so the map has it drawn in): EAB keeps both, its box reaching half a template; the framework's suppression
        # hides the second from its list, so the band around the first is where it is looked for and found.
        frame = self.frame.copy(); self.put(frame, 500, 300)
        th, tw = self.template.shape[:2]
        base = matching.score_map(frame, self.template)
        second = base.copy(); second[300, 584] = 0.95
        self.assertEqual([(x, y) for _, x, y in matching.take_peaks(matching.candidates(second, .9), tw, th)], [(500, 300), (584, 300)])
        def maps(template_, rect):
            x, y, w, h = rect
            out = base[y:y + h - th + 1, x:x + w - tw + 1].copy()
            if x <= 584 < x + w - tw + 1 and y <= 300 < y + h - th + 1:
                out[300 - y, 584 - x] = 0.95
            return out
        asked = []
        def asking(*args):
            asked.append(args[3])
            return stand.ask(*args)
        stand = StandIn(maps=maps)
        self.assertIsNone(NativeMatcher(directory=None, ask=asking).unique(frame, self.template, None, self.whole, .9, .09))
        self.assertEqual(len(asked), 5)
        self.assertTrue(any(rect[0] <= 584 < rect[0] + rect[2] for rect in asked[1:]), asked)   # the band reaches it

    def test_best_takes_the_highest_whatever_its_colour_outside_what_is_left_out(self):
        dark = (self.template.astype(np.int16) - 60).clip(0, 255).astype(np.uint8)
        frame = self.frame.copy(); self.put(frame, 300, 300, dark)
        self.assertEqual(self.matcher.best(frame, self.template, None, self.whole, .9, None), (300, 300, 140, 60))
        self.assertEqual(matching.find_best(frame, self.template, None, self.whole, .9), (300, 300, 140, 60))
        # a second, exact copy higher up the screen is the best one
        frame = frame.copy(); self.put(frame, 800, 120)
        self.assertEqual(self.matcher.best(frame, self.template, None, self.whole, .9, None), (800, 120, 140, 60))
        # the copy's neighbourhood left out (a panel touching it): the darker one remains
        self.assertEqual(self.matcher.best(frame, self.template, None, self.whole, .9, (700, 60, 300, 160)), (300, 300, 140, 60))
        self.assertEqual(matching.find_best(frame, self.template, None, self.whole, .9, leave_out=(700, 60, 300, 160)), (300, 300, 140, 60))
        self.assertIsNone(self.matcher.best(frame, self.template, None, self.whole, .9, (0, 0, 1280, 720)))
        self.assertIsNone(matching.find_best(frame, self.template, None, self.whole, .9, leave_out=(0, 0, 1280, 720)))

    def test_a_portrait_is_the_top_most_of_its_looks_then_the_left_most(self):
        other = self.frame[300:360, 200:340].copy(); self.frame[300:360, 200:340] = 0
        looks = [self.template, other]
        frame = self.frame.copy(); self.put(frame, 900, 400); frame[200:260, 150:290] = other
        self.assertEqual(self.matcher.portrait(frame, looks, self.whole, .9, .09), (150, 200, 140, 60))
        self.assertEqual(matching.find_portrait(frame, looks, self.whole, .9, .09), (150, 200, 140, 60))
        frame = self.frame.copy(); self.put(frame, 900, 300); self.put(frame, 300, 301)
        self.assertEqual(self.matcher.portrait(frame, [self.template], self.whole, .9, .09), (900, 300, 140, 60))
        self.assertEqual(matching.find_portrait(frame, [self.template], self.whole, .9, .09), (900, 300, 140, 60))
        self.assertIsNone(self.matcher.portrait(self.frame.copy(), looks, self.whole, .9, .09))

    def test_a_masked_template_is_left_to_numpy_where_colour_decides(self):
        template = self.template.copy(); mask = np.ones(template.shape[:2], bool); mask[:, :30] = False
        frame = self.frame.copy(); self.put(frame, 300, 300)
        self.assertEqual(self.matcher.unique(frame, template, mask, self.whole, .9, .09), (300, 300, 140, 60))
        self.assertEqual(matching.find_unique(frame, template, mask, self.whole, .9, .09), (300, 300, 140, 60))
        self.assertIs(self.matcher.unique(frame, template, mask, (300, 300, 140, 60), .9, .09), CANNOT)   # compared in place
        self.assertIs(self.matcher.unique(self.frame.copy(), template, mask, self.whole, .9, .09), None)
        dim = (template.astype(np.int16) - 60).clip(0, 255).astype(np.uint8); dim[~mask] = template[~mask]
        frame = self.frame.copy(); self.put(frame, 300, 300, dim)
        self.assertIs(self.matcher.unique(frame, template, mask, self.whole, .9, .09), CANNOT)
        self.assertIs(self.matcher.best(frame, template, mask, self.whole, .9, None), CANNOT)

    def test_the_best_score_of_a_whole_screen_and_nothing_when_the_framework_sees_nothing(self):
        frame = self.frame.copy(); self.put(frame, 300, 300)
        score, x, y = self.matcher.peak(frame, self.template, self.whole)
        self.assertEqual((x, y), (300, 300)); self.assertAlmostEqual(score, 1.0, places=5)
        blank = np.zeros((720, 1280, 3), np.uint8)
        self.assertIs(self.matcher.peak(blank, self.template, self.whole), CANNOT)


@unittest.skipUnless(np is not None, WHY or 'numpy required')
class ThePng(unittest.TestCase):
    def decode(self, data):
        """The pixels of a PNG this module writes: 8-bit RGB, no filter, no interlace."""
        self.assertEqual(data[:8], b'\x89PNG\r\n\x1a\n')
        pos, idat, header = 8, b'', None
        while pos < len(data):
            size, tag = struct.unpack('>I4s', data[pos:pos + 8]); body = data[pos + 8:pos + 8 + size]
            crc = struct.unpack('>I', data[pos + 8 + size:pos + 12 + size])[0]
            self.assertEqual(crc, zlib.crc32(tag + body) & 0xffffffff, tag)
            if tag == b'IHDR': header = struct.unpack('>IIBBBBB', body)
            if tag == b'IDAT': idat += body
            pos += 12 + size
        width, height, depth, colour, compression, filtering, interlace = header
        self.assertEqual((depth, colour, compression, filtering, interlace), (8, 2, 0, 0, 0))
        rows = np.frombuffer(zlib.decompress(idat), np.uint8).reshape(height, 1 + width * 3)
        self.assertFalse(rows[:, 0].any())
        return rows[:, 1:].reshape(height, width, 3)[..., ::-1]

    def test_an_image_round_trips(self):
        image = np.arange(5 * 7 * 3, dtype=np.uint16).reshape(5, 7, 3).astype(np.uint8)
        image[0, 0] = (0, 255, 0)   # pure green, BGR
        self.assertTrue(np.array_equal(self.decode(cv.imencode_png(image)), image))

    def test_a_masked_template_is_its_pixels_with_the_excluded_ones_pure_green(self):
        image = np.full((4, 6, 3), 200, np.uint8); mask = np.ones((4, 6), bool); mask[:, 3:] = False
        masked, green_inside = cv.with_green_mask(image, mask)
        self.assertFalse(green_inside)
        self.assertTrue(np.array_equal(masked[mask], image[mask]))
        self.assertTrue(np.array_equal(masked[~mask], np.tile(np.array([0, 255, 0], np.uint8), ((~mask).sum(), 1))))
        self.assertTrue(np.array_equal(self.decode(cv.imencode_png(masked)), masked))

    def test_a_kept_pixel_that_is_pure_green_cannot_be_told_from_an_excluded_one(self):
        image = np.full((4, 6, 3), 200, np.uint8); mask = np.ones((4, 6), bool); image[1, 1] = (0, 255, 0)
        self.assertTrue(cv.with_green_mask(image, mask)[1])


@unittest.skipUnless(np is not None, WHY or 'numpy required')
class WhereItRuns(unittest.TestCase):
    def test_the_cpu_that_cannot_run_the_framework_s_matcher_is_told_by_its_implementer(self):
        """On the Android emulator of an Apple Mac the framework's OpenCV picks SVE instructions the host does not run
        (the process dies with SIGILL): no template may be asked of it there. Apple's implementer is 0x61."""
        android = 'processor\t: 0\nBogoMIPS\t: 48.00\nFeatures\t: fp asimd\nCPU implementer\t: 0x51\nCPU architecture: 8\nCPU part\t: 0x001\n'
        emulated = android.replace('0x51', '0x61')
        mac = 'processor\t: 0\nvendor_id\t: Apple\n'
        self.assertEqual(cpu_implementer(android), 0x51)
        self.assertEqual(cpu_implementer(emulated), 0x61)
        self.assertEqual(cpu_implementer(mac), None)
        self.assertEqual(cpu_implementer(''), None)

    def test_the_matcher_is_used_unless_the_cpu_is_apple_s_or_it_is_refused(self):
        self.assertEqual(decides(0x51, None), NATIVE)
        self.assertEqual(decides(None, None), NATIVE)
        self.assertEqual(decides(0x61, None), NUMPY)
        self.assertEqual(decides(0x61, 'native'), NATIVE)   # a test may insist
        self.assertEqual(decides(0x51, 'numpy'), NUMPY)     # and a device may be refused by hand

    def test_without_a_directory_the_matcher_only_answers_through_the_asker(self):
        """A stand-in for the framework answers; nothing is written anywhere."""
        stand = StandIn(); frame = screen()
        template = frame[630:684, 500:712].copy()
        self.assertEqual(matcher_with(stand).search(frame, template, None, (400, 600, 400, 100), .9, .055), [(500, 630, 212, 54)])


class Recording(StandIn):
    """A stand-in that keeps every question: the image, the template's size, the rectangle, the threshold."""

    def __init__(self):
        super().__init__()
        self.log = []

    def ask(self, frame, template, mask, rect, threshold):
        self.log.append((frame, template.shape[:2], tuple(rect), threshold))
        return super().ask(frame, template, mask, rect, threshold)


@unittest.skipUnless(np is not None, WHY or 'numpy required')
class TheQuickWay(unittest.TestCase):
    """v0.2.18, the script 차원탐사v2. A search asked the quick way over a region of QUICK_AREA pixels or more does not ask
    the whole region at full resolution. It asks it once at half resolution — the region reduced to the mean of every
    2x2 block, the template likewise — and looks again at full resolution, in a window of the template and HALF_REACH
    pixels about twice every place that scored HALF_KEEP there. What reaches the threshold in a window seeds the band
    procedure, as the whole region's list does otherwise; the rest is the same. What the half look does not score
    HALF_KEEP is not found: the way's one assumption, measured on EAB's screens by the engine tests. Masked templates
    and smaller regions are asked as before."""

    def setUp(self):
        self.background = screen()   # a real victory screen
        self.template = screen('english_entry_20261024', 'map')[257:337, 790:870].copy()   # the map's battle node icon, 80x80
        self.places = [(790, 257), (190, 310), (1090, 467)]

    def frame(self):
        frame = self.background.copy()
        for x, y in self.places:
            frame[y:y + 80, x:x + 80] = self.template
        return frame

    def test_the_region_is_asked_at_half_resolution_and_each_place_read_again_at_full(self):
        frame = self.frame(); stand = Recording(); matcher = matcher_with(stand)
        found = matcher.search(frame, self.template, None, (0, 0, 1280, 720), .9, .055, quick=True)
        self.assertEqual(found, matcher_with(Recording()).search(frame, self.template, None, (0, 0, 1280, 720), .9, .055))
        self.assertEqual(sorted(map(tuple, found)), sorted(map(tuple, matching.matches(frame, self.template, None, (0, 0, 1280, 720), .9, .055))))
        half = stand.log[0]
        self.assertEqual((half[0].shape[:2], half[1], half[2], half[3]), ((360, 640), (40, 40), (0, 0, 640, 360), HALF_KEEP))
        windows = [call[2] for call in stand.log[1:] if call[0].shape[:2] == (720, 1280) and call[1] == (80, 80) and call[2][2:] == (92, 92)]
        self.assertEqual(len(windows), 3, stand.log)
        for x, y in self.places:   # a window holds the template and HALF_REACH pixels about where the place is
            self.assertTrue(any(wx <= x <= wx + 2 * HALF_REACH and wy <= y <= wy + 2 * HALF_REACH for wx, wy, _, _ in windows), (x, y, windows))
        self.assertFalse(any(call[2] == (0, 0, 1280, 720) for call in stand.log))   # never the whole region at full resolution

    def test_two_peaks_the_half_look_merges_are_both_found_by_the_band(self):
        """Two places 0.6 of a template apart are two peaks for EAB. At half resolution the higher hides the lower from
        the framework's suppression (as at full): the window reads the higher, its band finds the lower."""
        full_peaks, half_peaks = [(300, 300, .99), (348, 300, .95)], [(150, 150, .95), (174, 150, .93)]
        def maps(template, rect):
            x, y, w, h = rect; th, tw = template.shape[:2]
            scores = np.zeros((h - th + 1, w - tw + 1))
            for px, py, score in (full_peaks if tw == 80 else half_peaks):
                if x <= px < x + w - tw + 1 and y <= py < y + h - th + 1:
                    scores[py - y, px - x] = score
            return scores
        stand = Recording(); stand.maps = maps
        template = np.zeros((80, 80, 3), np.uint8)
        self.assertEqual(matcher_with(stand).peaks(self.background, template, None, (0, 0, 1280, 720), .9, quick=True), [(0.99, 300, 300), (0.95, 348, 300)])

    def test_what_the_half_look_does_not_score_the_keep_is_not_looked_at_again(self):
        full_peaks, half_peaks = [(300, 300, .99)], [(150, 150, .6)]
        def maps(template, rect):
            x, y, w, h = rect; th, tw = template.shape[:2]
            scores = np.zeros((h - th + 1, w - tw + 1))
            for px, py, score in (full_peaks if tw == 80 else half_peaks):
                if x <= px < x + w - tw + 1 and y <= py < y + h - th + 1:
                    scores[py - y, px - x] = score
            return scores
        stand = Recording(); stand.maps = maps
        template = np.zeros((80, 80, 3), np.uint8)
        self.assertEqual(matcher_with(stand).peaks(self.background, template, None, (0, 0, 1280, 720), .9, quick=True), [])
        self.assertEqual([(call[0].shape[:2], call[1]) for call in stand.log], [((360, 640), (40, 40))])

    def test_a_masked_template_and_a_smaller_region_are_asked_as_before(self):
        frame = self.frame()
        quick, plain = Recording(), Recording()
        self.assertEqual(matcher_with(quick).search(frame, self.template, None, (0, 0, 600, 400), .9, .055, quick=True),
                         matcher_with(plain).search(frame, self.template, None, (0, 0, 600, 400), .9, .055))
        self.assertEqual(quick.log, plain.log)
        self.assertFalse(any(call[0].shape[:2] != (720, 1280) for call in quick.log))
        mask = np.full((80, 80), 255, np.uint8); mask[:40] = 0; stand, other = Recording(), Recording()
        self.assertTrue(matcher_with(stand).search(frame, self.template, mask, (0, 0, 1280, 720), .9, .055, quick=True))
        self.assertEqual(quick.log, plain.log)
        self.assertFalse(any(call[0].shape[:2] != (720, 1280) for call in stand.log))
        self.assertEqual([call[2] for call in stand.log if call[1] == (80, 80) and call[2][2:] == (1280, 720)], [(0, 0, 1280, 720)])

    def test_the_half_image_of_a_screen_is_made_once(self):
        stand = Recording(); matcher = matcher_with(stand); frame = self.frame()
        matcher.search(frame, self.template, None, (0, 0, 1280, 720), .9, .055, quick=True)
        matcher.search(frame, self.template[:, ::-1].copy(), None, (0, 0, 1280, 720), .9, .055, quick=True)
        halves = [call[0] for call in stand.log if call[0].shape[:2] == (360, 640)]
        self.assertEqual(len(halves), 2); self.assertIs(halves[0], halves[1])
        matcher.search(frame.copy(), self.template, None, (0, 0, 1280, 720), .9, .055, quick=True)
        thirds = [call[0] for call in stand.log if call[0].shape[:2] == (360, 640)]
        self.assertEqual(len(thirds), 3); self.assertIsNot(thirds[2], halves[0])

    def test_the_half_of_an_image_is_the_mean_of_every_2x2_block(self):
        image = np.zeros((5, 7, 3), np.uint8); image[0, 0] = 4; image[1, 1] = 8; image[0, 2] = 12
        self.assertEqual(half_of(image).shape, (2, 3, 3))
        self.assertEqual(half_of(image)[0, 0].tolist(), [3, 3, 3]); self.assertEqual(half_of(image)[0, 1].tolist(), [3, 3, 3])
        self.assertEqual(half_of(self.background).shape, (360, 640, 3))


if __name__ == '__main__':
    unittest.main()
