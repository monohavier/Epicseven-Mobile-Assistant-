import sys, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'resource-project'/'agent'))
try:
    import numpy as np
    from eabmobile.maa import glyph
    DATA=ROOT/'resource-project'/'agent'/'eabmobile'/'maa'/'data'/'shop_templates.npz'
    FIXTURE=ROOT/'tests'/'maaengine'/'fixtures'/'friendship_sold_20261023.npz'
    WHY=None if DATA.exists() else 'run tools/convert_templates.py first'
except ImportError as exc:
    np=None; WHY=str(exc)

@unittest.skipUnless(np is not None and WHY is None,WHY or 'numpy required')
class GlyphTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with np.load(DATA) as arrays: cls.templates={name:arrays[name] for name in arrays.files}
        cls.reference=(cls.templates['glyph_active'],cls.templates['glyph_sold'])
    def test_each_button_template_reads_as_its_own_state(self):
        self.assertEqual(glyph.counter_state(self.templates['btn_purchase_bgr'],self.reference),'available')
        self.assertEqual(glyph.counter_state(self.templates['btn_purchase_disabled_bgr'],self.reference),'sold')
    def test_a_real_button_from_the_game_reads_available(self):
        with np.load(FIXTURE,allow_pickle=False) as fixture: button=fixture['before_button']
        self.assertEqual(glyph.counter_state(button,self.reference),'available')
    def test_dimming_does_not_change_the_state(self):
        dim=(self.templates['btn_purchase_bgr']*0.5).astype(np.uint8)
        self.assertEqual(glyph.counter_state(dim,self.reference),'available')
    def test_blank_and_odd_sized_buttons_are_unreadable(self):
        self.assertIsNone(glyph.counter_state(np.zeros((53,183,3),np.uint8),self.reference))
        self.assertIsNone(glyph.counter_state(np.full((53,183,3),90,np.uint8),self.reference))
        self.assertIsNone(glyph.counter_state(self.templates['btn_purchase_bgr'][:50],self.reference))
        self.assertIsNone(glyph.counter_mask(self.templates['btn_purchase_bgr'][:50]))
    def test_counter_mask_and_glyph_shapes(self):
        self.assertEqual(glyph.counter_mask(self.templates['btn_purchase_bgr']).shape,(30,53))
        self.assertEqual(self.reference[0].shape,(3,28,20)); self.assertEqual(self.reference[1].shape,(3,28,20))
    def test_sold_differs_from_available_in_the_counter(self):
        active=glyph.counter_mask(self.templates['btn_purchase_bgr']); sold=glyph.counter_mask(self.templates['btn_purchase_disabled_bgr'])
        self.assertGreaterEqual(int(np.count_nonzero(active!=sold)),max(6,active.size*0.015))
    def test_grey_conversion_follows_opencv(self):
        pixel=np.array([[[255,0,0],[0,255,0],[0,0,255],[1,2,3]]],dtype=np.uint8)
        self.assertEqual(glyph.to_gray(pixel).tolist(),[[29,150,76,2]])

if __name__=='__main__': unittest.main()
