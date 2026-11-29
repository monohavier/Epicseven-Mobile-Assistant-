"""EAB's template searches asked of MaaFramework's own matcher (v0.2.16, eabmobile.maa.native), on made-up screens with
a stand-in for the framework. The real framework has its own tests under tests/maaengine/."""
import sys, unittest, zlib, struct
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'resource-project' / 'agent'))
try:
    import numpy as np
    from eabmobile.maa import cv, matching
    from eabmobile.maa.native import NATIVE, NUMPY, NativeMatcher, cpu_implementer, decides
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

    def ask(self, frame, template, mask, rect, threshold):
        self.calls += 1
        x, y, w, h = rect
        if self.maps is not None:
            scores = self.maps(template, rect)
        else:
            sample = frame[y:y + h, x:x + w]
            scores = matching.ncc_map(sample, template, mask) if mask is not None else matching.score_map(sample, template)
            # the framework scores the shape under a mask; EAB's score is the lesser of that and the colour term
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


if __name__ == '__main__':
    unittest.main()
