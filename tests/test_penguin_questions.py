"""Penguin perception on MaaFramework, asked cheaply (v0.2.17): only the region's pixels are sent, the scales of one
anchor go in one question, and the same question about the same frame is asked once. The answers are EAB's rules
unchanged. A scripted recognizer stands in for the framework; the real framework has its own tests under
tests/maaengine/."""
import sys, unittest
from pathlib import Path
from types import SimpleNamespace
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'resource-project' / 'agent'))
try:
    import numpy as np
    from eabmobile.maa.penguin_perception import EGG_TEMPLATES, STIGMA_TEMPLATES, MaaPenguinPerception
    from eabmobile.penguin.settings import EGG_MAX_X, EGG_MIN_X
    from eabmobile.ports import Frame
    WHY = None
except ImportError as exc:
    np = None
    WHY = str(exc)

EGG_W, EGG_H = 57, 71   # the egg template at scale 1.0: the strip searched reaches EGG_MAX_X + its width
PLUS_ROI = (780, 430, 100, 90)     # EAB's PLUS_ONE_ROI (780, 430, 880, 520), as x, y, w, h
FINAL_ROI = (580, 550, 360, 80)    # EAB's FINAL_BUY_ROI (580, 550, 940, 630)


def frame(seed=3):
    rng = np.random.default_rng(seed)
    image = rng.integers(0, 256, (720, 1280, 3), dtype=np.uint8)
    return Frame(1, 0.0, 1280, 720, image), image


def hit(box, score, template=''):
    return box, score, template


class Scripted:
    """Answers questions the way the framework does (the list of a question, the highest first) from a table keyed by
    the templates and the region on the screen, the answers in that region's coordinates; remembers every question it
    was asked, with the image it was given."""

    def __init__(self, answers):
        self.answers = {(templates, (0, 0, roi[2], roi[3])): results for (templates, roi), results in answers.items()}
        self.asked = []

    def __call__(self, param, image):
        templates, roi = tuple(param.template), tuple(int(v) for v in param.roi)
        self.asked.append((templates, roi, param.green_mask, image))
        results = self.answers[(templates, roi)]
        return SimpleNamespace(all_results=[SimpleNamespace(box=box, score=score) for box, score, _ in results])


def perception(answers):
    recognizer = Scripted(answers)
    return MaaPenguinPerception(recognizer), recognizer


@unittest.skipUnless(np is not None, WHY or 'numpy required')
class AskedCheaply(unittest.TestCase):
    def setUp(self):
        self.frame, self.image = frame()
        self.egg_roi = (0, 0, EGG_MAX_X + EGG_W, 720)
        self.egg = hit((169, 288, EGG_W, EGG_H), 0.995, 'penguin/egg_s100.png')

    def test_the_egg_scales_go_in_one_question_and_the_best_in_range_is_the_egg(self):
        """EAB asks each scale and keeps the best match centred in the left column. One question with the ten scales
        gives the same highest first; when it is in range and alone at its score it is EAB's answer."""
        lower = hit((172, 290, 54, 67), 0.93, 'penguin/egg_s095.png')
        see, recognizer = perception({(EGG_TEMPLATES, self.egg_roi): [self.egg, lower]})
        found = see.find_egg(self.frame)
        self.assertEqual((found.box, found.score, found.template), self.egg)
        self.assertEqual(len(recognizer.asked), 1)
        self.assertEqual(recognizer.asked[0][0], EGG_TEMPLATES)

    def test_only_the_region_s_pixels_are_sent_and_the_boxes_come_back_on_the_screen(self):
        see, recognizer = perception({(EGG_TEMPLATES, self.egg_roi): [self.egg]})
        see.find_egg(self.frame)
        templates, roi, green, image = recognizer.asked[0]
        self.assertEqual(roi, (0, 0, self.egg_roi[2], 720))   # the region is the whole of the image sent
        self.assertEqual(image.shape, (720, self.egg_roi[2], 3))
        self.assertTrue(np.array_equal(image, self.image[:, :self.egg_roi[2]]))
        self.assertTrue(green)
        # a region away from the origin: its pixels, and its answers moved by its origin
        see, recognizer = perception({(('penguin/plus_one.png',), PLUS_ROI): [hit((25, 19, 60, 48), 0.99, 'p')]})
        self.assertEqual(see.plus_one(self.frame).box, (805, 449, 60, 48))
        templates, roi, _, image = recognizer.asked[0]
        self.assertEqual(roi, (0, 0, 100, 90))
        self.assertTrue(np.array_equal(image, self.image[430:520, 780:880]))   # EAB's region, no further

    def test_when_the_best_is_out_of_range_or_tied_every_scale_is_asked_as_eab_does(self):
        """A better match centred outside the column, or two at the same score: the one list cannot stand for EAB's
        choice scale by scale then, and the scales are asked one by one."""
        elsewhere = hit((410, 288, EGG_W, EGG_H), 0.997, 'penguin/egg_s100.png')   # centred at 438, past EGG_MAX_X
        answers = {(EGG_TEMPLATES, self.egg_roi): [elsewhere, self.egg]}
        answers.update({((template,), self.egg_roi): [self.egg if template == self.egg[2] else hit((999, 999, EGG_W, EGG_H), 0.5, template)]
                        for template in EGG_TEMPLATES})
        see, recognizer = perception(answers)
        found = see.find_egg(self.frame)
        self.assertEqual((found.box, found.template), (self.egg[0], self.egg[2]))
        self.assertEqual(len(recognizer.asked), 1 + len(EGG_TEMPLATES))
        tie = hit((172, 290, 54, 67), 0.995, 'penguin/egg_s095.png')
        answers[(EGG_TEMPLATES, self.egg_roi)] = [self.egg, tie]
        answers[(('penguin/egg_s095.png',), self.egg_roi)] = [tie]
        see, recognizer = perception(answers)
        self.assertEqual(see.find_egg(self.frame).template, 'penguin/egg_s095.png')   # EAB's first scale at the top score
        self.assertEqual(len(recognizer.asked), 1 + len(EGG_TEMPLATES))
        answers[(EGG_TEMPLATES, self.egg_roi)] = [hit((169, 288, EGG_W, EGG_H), 0.99, 'penguin/egg_s100.png')]
        see, recognizer = perception(answers)
        self.assertEqual(see.find_egg(self.frame).template, 'penguin/egg_s100.png')   # alone at its score: one question

    def test_nothing_above_the_threshold_is_settled_by_the_one_question(self):
        """A suppressed result never scores above what suppressed it, so when nothing in the list reaches the threshold
        no scale has anything either: waiting for the list to appear costs one question, not eleven."""
        answers = {(EGG_TEMPLATES, self.egg_roi): [hit((169, 288, EGG_W, EGG_H), 0.62, 'penguin/egg_s100.png')],
                   (STIGMA_TEMPLATES, (52, 439, 290, 180)): [hit((44, 76, 39, 42), 0.55, 'penguin/stigma_s100.png')]}
        see, recognizer = perception(answers)
        self.assertIsNone(see.find_egg(self.frame))
        self.assertIsNone(see._best_of(self.image, STIGMA_TEMPLATES, (52, 439, 290, 180)))
        self.assertEqual([asked[:2] for asked in recognizer.asked], [(EGG_TEMPLATES, (0, 0, self.egg_roi[2], 720)), (STIGMA_TEMPLATES, (0, 0, 290, 180))])
        answers[(EGG_TEMPLATES, self.egg_roi)] = []
        see, recognizer = perception(answers)
        self.assertIsNone(see.find_egg(self.frame))
        self.assertEqual(len(recognizer.asked), 1)   # an empty list too

    def test_an_egg_at_a_scale_as_wide_as_a_stigma_scale_is_named_from_the_one_question(self):
        """The result tells its box, not its template; the scale is read off the width. The 0.65 egg is 37 wide, as the
        0.95 Stigma is, so the width is read among the templates asked."""
        small = hit((169, 290, 37, 46), 0.97, 'penguin/egg_s065.png')
        see, recognizer = perception({(EGG_TEMPLATES, self.egg_roi): [small]})
        self.assertEqual((see.find_egg(self.frame).box, see.find_egg(self.frame).template), (small[0], 'penguin/egg_s065.png'))
        self.assertEqual(len(recognizer.asked), 1)   # one question: no scale asked on its own
        self.assertEqual(recognizer.asked[0][0], EGG_TEMPLATES)

    def test_a_scale_too_large_for_the_region_is_not_asked(self):
        """EAB skips a scale whose template does not fit the region (an egg low on the screen leaves the Buy button's
        region a few pixels short); the others still answer, and the scripted recognizer is asked exactly what fits."""
        roi = (52, 680, 203, 40)   # 40 tall: the 0.95 Stigma (40) fits, the 1.0 (42) and 1.05 (44) do not
        answers = {(('penguin/stigma_s095.png',), (0, 0, 203, 40)): [hit((44, 76, 37, 40), 0.98, 'p')]}
        see, recognizer = perception(answers)
        found = see._best_of(self.image, STIGMA_TEMPLATES, roi)
        self.assertEqual((found.box, found.score, found.template), ((96, 756, 37, 40), 0.98, 'penguin/stigma_s095.png'))
        self.assertEqual([(asked[0], asked[1]) for asked in recognizer.asked], [(('penguin/stigma_s095.png',), (0, 0, 203, 40))])
        self.assertTrue(np.array_equal(recognizer.asked[0][3], self.image[680:720, 52:255]))
        recognizer.asked.clear()
        self.assertIsNone(see._best_of(frame(9)[0], STIGMA_TEMPLATES, (52, 690, 203, 30)))   # none fits: nothing is asked
        self.assertEqual(recognizer.asked, [])

    def test_the_stigma_scales_go_in_one_question_and_the_highest_is_the_button(self):
        roi = (600, 550, 200, 60)
        answers = {(STIGMA_TEMPLATES, roi): [hit((5, 20, 37, 40), 0.96, 'penguin/stigma_s095.png'), hit((5, 19, 39, 42), 0.93, 'penguin/stigma_s100.png')]}
        see, recognizer = perception(answers)
        found = see._best_of(self.image, STIGMA_TEMPLATES, roi)
        self.assertEqual((found.box, found.score, found.template), ((605, 570, 37, 40), 0.96, 'penguin/stigma_s095.png'))
        self.assertEqual(len(recognizer.asked), 1)
        answers[(STIGMA_TEMPLATES, roi)] = [hit((5, 20, 37, 40), 0.96, 'penguin/stigma_s095.png'), hit((5, 19, 39, 42), 0.96, 'penguin/stigma_s100.png')]
        answers.update({((template,), roi): [hit((5, 20, 37, 40), 0.96 if template.endswith('s095.png') else 0.7, template)] for template in STIGMA_TEMPLATES})
        see, recognizer = perception(answers)
        self.assertEqual(see._best_of(self.image, STIGMA_TEMPLATES, roi).template, 'penguin/stigma_s095.png')   # EAB's first scale at a tie
        self.assertEqual(len(recognizer.asked), 1 + len(STIGMA_TEMPLATES))

    def test_the_same_question_about_the_same_frame_is_asked_once(self):
        """The popup's +1 is asked for by every lookup on the popup, and the final Buy twice on one frame: once a frame."""
        answers = {(('penguin/plus_one.png',), PLUS_ROI): [hit((25, 19, 60, 48), 0.99, 'p')],
                   (STIGMA_TEMPLATES, FINAL_ROI): [hit((16, 20, 37, 40), 0.96, 'penguin/stigma_s095.png')]}
        see, recognizer = perception(answers)
        popup, image = frame(5)
        self.assertEqual(see.final_buy(popup).box, (596, 570, 37, 40))
        self.assertEqual(see.plus_one(popup).box, (805, 449, 60, 48))
        self.assertEqual(see.final_buy(popup).box, (596, 570, 37, 40))
        self.assertEqual(len(recognizer.asked), 2)
        again = Frame(2, 0.0, 1280, 720, image.copy())   # another capture: asked again, even when the pixels are the same
        see.final_buy(again)
        self.assertEqual(len(recognizer.asked), 4)

    def test_a_masked_template_is_scored_as_the_lesser_of_shape_and_colour(self):
        """The quantity box alone carries a mask: a shape match over noise is not the box, the box's own pixels are."""
        with np.load(ROOT / 'resource-project' / 'agent' / 'eabmobile' / 'maa' / 'data' / 'penguin_templates.npz') as arrays:
            bgr, mask = arrays['max_box_bgr'], arrays['max_box_mask']
        self.assertFalse(mask.all())
        th, tw = bgr.shape[:2]
        roi = (869, 443, 117, 60)
        answers = {(('penguin/max_box.png',), roi): [hit((1, 7, tw, th), 0.99, 'penguin/max_box.png')]}
        see, recognizer = perception(answers)
        self.assertIsNone(see._found_one(self.image, 'penguin/max_box.png', roi))   # noise under the mask
        image = self.image.copy(); image[450:450 + th, 870:870 + tw] = bgr
        found = see._found_one(image, 'penguin/max_box.png', roi)
        self.assertEqual((found.box, round(found.score, 6)), ((870, 450, tw, th), 0.99))
        self.assertTrue(recognizer.asked[0][2])   # green_mask: the mask is the template's pure-green pixels
        x, y, w, h = roi
        self.assertTrue(np.array_equal(recognizer.asked[1][3], image[y:y + h, x:x + w]))


if __name__ == '__main__':
    unittest.main()
