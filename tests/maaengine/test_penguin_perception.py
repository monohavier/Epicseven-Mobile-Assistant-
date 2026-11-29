"""Penguin anchors on EAB's real English captures, through the real MaaFramework engine.
The expected boxes are EAB's own, from tests/test_penguin_visual_anchors.py at v1.7.8."""
import sys, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests'/'maaengine')); sys.path.insert(0,str(ROOT/'resource-project'/'agent'))
try:
    import numpy as np
    from harness import FIXTURE_PENGUIN, FIXTURE_PENGUIN_S080, PENGUIN_TEMPLATES, Engine, background, frame_of, masked_ncc, paint
    from eabmobile.maa.penguin_perception import MaaPenguinPerception
    from eabmobile.penguin.perception import Hit
    WHY=None if FIXTURE_PENGUIN.exists() else 'copy EAB tests/fixtures/penguin/english_shop_20261024.npz into tests/maaengine/fixtures/'
except ImportError as exc:
    np=None; WHY=str(exc)

EGG=(169,288,57,71); BUY=(96,515,39,42); PLUS=(805,449,60,48); MAX=(869,449,78,48); FINAL=(596,570,37,40)
FOUND={'egg':'penguin/egg_s100.png','stigma':'penguin/stigma_s100.png','plus':'penguin/plus_one.png'}

@unittest.skipUnless(np is not None and WHY is None,WHY or '.venv with maafw and numpy required')
class PenguinPerceptionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with np.load(FIXTURE_PENGUIN,allow_pickle=False) as fixture:
            cls.listing,cls.popup=fixture['listing'],fixture['popup']
        cls.engine=Engine(background())
        cls.perception=MaaPenguinPerception(cls.engine.recognize)
        cls.egg=Hit(EGG,0.99,FOUND['egg'])
    def test_real_english_frames_find_only_the_intended_click_targets(self):
        see,listing,popup=self.perception,frame_of(self.listing),frame_of(self.popup)
        egg=see.find_egg(listing)
        self.assertEqual((egg.box,egg.template,egg.score>0.99),(EGG,FOUND['egg'],True))
        buy=see.find_buy_button(listing,egg)
        self.assertEqual((buy.box,buy.template,buy.score>0.99),(BUY,FOUND['stigma'],True))
        self.assertEqual(see.plus_one(popup).box,PLUS); self.assertEqual(see.max_box(popup).box,MAX)
        self.assertTrue(see.at_maximum(popup))
        final=see.final_buy(popup)
        self.assertEqual((final.box,final.template),(FINAL,'penguin/stigma_s095.png'))
        self.assertAlmostEqual(final.score,0.9315,places=3)  # OpenCV on the same pixels: 0.93155
        # nothing that is on one screen may be found on the other
        self.assertIsNone(see.find_egg(popup)); self.assertIsNone(see.find_buy_button(popup,egg))
        self.assertIsNone(see.max_box(listing)); self.assertIsNone(see.final_buy(listing))
        self.assertIsNone(see.plus_one(listing)); self.assertFalse(see.at_maximum(listing))
        self.assertIsNone(see.find_close(listing)); self.assertIsNone(see.find_close(popup))
        self.assertIsNone(see.find_egg(frame_of(background())))
    def test_other_products_and_header_currency_are_not_list_purchase_targets(self):
        screen=self.listing.copy()
        screen[515:557,96:135]=0  # the egg's Stigma icon: the other three products' and the header's stay
        self.assertIsNone(self.perception.find_buy_button(frame_of(screen),self.egg))
    def test_localized_buy_and_max_lettering_is_not_used(self):
        rng=np.random.default_rng(24)
        listing=self.listing.copy(); listing[520:555,230:280]=rng.integers(0,256,(35,50,3),dtype=np.uint8)
        self.assertEqual(self.perception.find_buy_button(frame_of(listing),self.egg).box,BUY)
        popup=self.popup.copy()
        popup[454:492,876:940]=rng.integers(0,256,(38,64,3),dtype=np.uint8)
        popup[575:610,800:866]=rng.integers(0,256,(35,66,3),dtype=np.uint8)
        popup=frame_of(popup)
        self.assertEqual(self.perception.max_box(popup).box,MAX)
        self.assertEqual(self.perception.final_buy(popup).box,FINAL)
    def test_plus_one_is_required_and_an_empty_or_left_hand_box_is_rejected(self):
        see=self.perception
        missing_plus=self.popup.copy(); missing_plus[449:497,805:865]=0
        missing_plus=frame_of(missing_plus)
        self.assertIsNone(see.max_box(missing_plus)); self.assertIsNone(see.final_buy(missing_plus))
        missing_max=self.popup.copy(); missing_max[449:497,869:947]=0
        # even an exact duplicate of the box to its left must not be clicked as Max
        missing_max[449:497,690:768]=self.popup[449:497,869:947]
        missing_max=frame_of(missing_max)
        self.assertEqual(see.plus_one(missing_max).box,PLUS); self.assertIsNone(see.max_box(missing_max))
    def test_below_the_maximum_the_counter_is_not_50_of_50(self):
        below=self.popup.copy(); below[415:452,591:687]=0
        below=frame_of(below)
        self.assertFalse(self.perception.at_maximum(below))
        self.assertEqual(self.perception.final_buy(below).box,FINAL)  # the popup is still a purchase popup
    def test_the_close_arrow_is_found_on_a_result_popup(self):
        image=background(); paint(image,'close',600,500,templates=PENGUIN_TEMPLATES)
        hit=self.perception.find_close(frame_of(image))
        self.assertEqual((hit.box,hit.score>0.99),((600,500,25,17),True))
    def test_the_masked_box_is_scored_as_the_lower_of_shape_and_color(self):
        """EAB's masked template score is min(shape, color). NCC does not see a uniform change of brightness,
        so a dimmed box keeps its shape score and is held back by the color bound alone."""
        bgr,mask=PENGUIN_TEMPLATES['max_box_bgr'],PENGUIN_TEMPLATES['max_box_mask']
        height,width=bgr.shape[:2]
        x,y=MAX[0],MAX[1]
        def frame_at(factor):
            image=np.zeros((720,1280,3),np.uint8)
            paint(image,'plus_one',PLUS[0],PLUS[1],templates=PENGUIN_TEMPLATES)  # Max is only looked for beside +1
            image[y:y+height,x:x+width][mask]=(bgr.astype(np.float64)*factor).astype(np.uint8)[mask]
            return image
        image=frame_at(0.8)
        hit=self.perception.max_box(frame_of(image))
        patch=image[y:y+height,x:x+width]
        difference=patch.astype(np.int64)-bgr.astype(np.int64)
        color=1.0-((difference**2*mask[...,None]).sum()/(int(mask.sum())*3))**0.5/255.0
        self.assertEqual(hit.box,MAX); self.assertAlmostEqual(hit.score,color,places=5)
        self.assertGreater(masked_ncc(patch,bgr,mask),0.999); self.assertLess(color,0.999)
        # dimmed as far as the list is behind a popup: still the same shape, now below the threshold
        self.assertIsNone(self.perception.max_box(frame_of(frame_at(0.4))))
    def test_only_eggs_centred_in_the_left_column_are_eggs(self):
        """EAB keeps a match whose centre x is 42..344: the strip search must still see an egg at its right edge."""
        for centre_x,found in ((41,False),(42,True),(200,True),(344,True),(345,False)):
            image=background()
            paint(image,'egg_s100',centre_x-EGG[2]//2,300,templates=PENGUIN_TEMPLATES)
            egg=self.perception.find_egg(frame_of(image))
            self.assertEqual(egg is not None,found,centre_x)
            if found: self.assertEqual(egg.box,(centre_x-EGG[2]//2,300,EGG[2],EGG[3]))
    def test_an_egg_smaller_than_the_template_is_found_at_its_own_scale(self):
        """EAB matches the egg at ten scales. fixtures/penguin_listing_s080.npz is the same capture shrunk to 80%
        with OpenCV's INTER_AREA, the operation EAB's smaller egg templates come from."""
        with np.load(FIXTURE_PENGUIN_S080,allow_pickle=False) as fixture:
            scaled=fixture['listing']
        small=np.zeros_like(self.listing)
        small[:scaled.shape[0],:scaled.shape[1]]=scaled
        egg=self.perception.find_egg(frame_of(small))
        self.assertIsNotNone(egg)
        self.assertEqual((egg.template,egg.box[2],egg.box[3]),('penguin/egg_s080.png',46,57))
        self.assertAlmostEqual(egg.box[0],round(169*0.8),delta=1); self.assertAlmostEqual(egg.box[1],round(288*0.8),delta=1)
        self.assertGreaterEqual(egg.score,0.9)

if __name__=='__main__': unittest.main()
