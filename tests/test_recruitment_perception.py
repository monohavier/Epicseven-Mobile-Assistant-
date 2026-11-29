"""EAB's recruitment observer (the port's RecruitmentPerception) on EAB's real captures and on the synthetic theme
cards of EAB's own tests. Every expectation is one of EAB's (tests/test_exploration_english_anchors.py,
test_exploration_english_battle.py, test_exploration_wukong_crop.py, test_chaos_theme_selection.py). NumPy needed."""
import sys, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'resource-project'/'agent'))
try:
    import numpy as np
    from eabmobile.maa.exploration_perception import NodePerception, RecruitmentPerception, ThemeSelection
    WHY=None
except ImportError as exc:
    np=None; WHY=str(exc)

FIXTURES=ROOT/'tests'/'maaengine'/'fixtures'/'exploration'
def frames(name):
    with np.load(FIXTURES/f'{name}.npz',allow_pickle=False) as data: return {key:data[key] for key in data.files}
def screen(name):
    with np.load(FIXTURES/f'{name}.npz',allow_pickle=False) as data: return data['screen']
PARTY=['shadow_rose','wukong','lisette','rhianna_luciella']

@unittest.skipUnless(np is not None,WHY or 'numpy required')
class CapturedScreens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.entry=frames('english_entry_20261024'); cls.nodes=NodePerception()
        cls.see=RecruitmentPerception(hero_ids=PARTY)
    def test_the_theme_card_by_its_icons_on_both_clients(self):
        for key,expected in (('theme_unselected','unselected'),('theme_selected','selected'),('legacy_theme_1','unselected'),('legacy_theme_2','selected')):
            with self.subTest(frame=key): self.assertEqual(self.see.theme.observe(self.entry[key]).state,expected)
        for key in ('tickets','party_complete','knight_list','map'):
            self.assertEqual(self.see.theme.observe(self.entry[key]).state,'unknown',key)
    def test_tickets_are_located_by_class_and_button_border(self):
        for hero,x in zip(self.see.heroes,(112,392,672,952)):
            self.assertEqual(self.see.class_button(self.entry['tickets'],hero),(x,490,216,48),hero['id'])
            self.assertIsNone(self.see.class_button(self.entry['party_complete'],hero),hero['id'])
        self.assertFalse(self.see.completed(self.entry['tickets'])); self.assertTrue(self.see.completed(self.entry['party_complete']))
        self.assertEqual([hero['id'] for hero in self.see.heroes],PARTY)
    def test_the_filter_symbol_and_a_portrait_do_not_use_names(self):
        ras=RecruitmentPerception(hero_ids=['ras']); frame=self.entry['knight_list']
        self.assertEqual(ras.find(frame,'filter'),(700,24,21,18)); self.assertIsNotNone(ras.header(frame,ras.heroes[0]))
        self.assertIsNotNone(ras.find(frame,'ras')); self.assertIsNone(ras.find(frame,'filter_panel'))
        self.assertIsNone(self.see.find(frame,'ras'))   # not this party's hero: EAB loads only what the party needs
    def test_select_and_entry_borders_reject_inactive_buttons(self):
        self.assertIsNotNone(self.nodes.find(self.entry['party_complete'],'enter'))
        self.assertIsNotNone(self.see.find(self.entry['theme_selected'],'confirm_theme'))
        for key in ('theme_unselected','tickets','knight_list','map'):
            self.assertIsNone(self.nodes.find(self.entry[key],'enter'),key)
            self.assertIsNone(self.see.find(self.entry[key],'recruit_active'),key)
    def test_button_text_is_not_read(self):
        rng=np.random.default_rng(24)
        party=self.entry['party_complete'].copy(); party[634:686,956:1220]=rng.integers(0,256,(52,264,3),dtype=np.uint8)
        self.assertEqual(self.nodes.find(party,'enter'),(938,628,300,64))
        tickets=self.entry['tickets'].copy()
        for x in (112,392,672,952): tickets[497:531,x+22:x+194]=rng.integers(0,256,(34,172,3),dtype=np.uint8)
        for hero in self.see.heroes: self.assertIsNotNone(self.see.class_button(tickets,hero),hero['id'])
    def test_the_start_button_only_on_the_entry_screen(self):
        for key,frame in frames('english_battle_20261024').items():
            if key!='entry': self.assertIsNone(self.see.find(frame,'start'),key)
        entry=frames('english_battle_20261024')['entry'].copy(); entry[634:690,948:1224]=0
        self.assertIsNotNone(self.see.find(entry,'start'))
    def test_the_selected_element_of_the_open_filter(self):
        frame=frames('english_battle_20261024')['selected_filter']
        self.assertIsNotNone(self.see.find(frame,'filter_panel')); self.assertIsNotNone(self.see.find(frame,'dark_2'))
        self.assertIsNone(self.see.find(frame,'dark_1'))
    def test_wukong_on_the_english_list(self):
        self.assertEqual(RecruitmentPerception().find(screen('english_wukong_list_20261025'),'wukong'),(879,191,84,45))

@unittest.skipUnless(np is not None,WHY or 'numpy required')
class ThemeCards(unittest.TestCase):
    """EAB test_chaos_theme_selection: the same shape with a brighter background; correlation alone cannot tell them."""
    def setUp(self):
        self.unselected=np.random.default_rng(4).integers(20,130,(40,50,3),dtype=np.uint8); self.selected=self.unselected+60
        self.see=ThemeSelection((self.unselected,self.selected))
    def screen(self,template):
        frame=np.zeros((160,240,3),dtype=np.uint8); frame[50:90,80:130]=template; return frame
    def test_colour_tells_the_states_apart_when_both_shapes_fit(self):
        for template,expected in ((self.unselected,'unselected'),(self.selected,'selected')):
            result=self.see.observe(self.screen(template))
            self.assertGreater(min(result.shape_scores),0.99); self.assertEqual(result.state,expected); self.assertEqual(result.bounds,(80,50,50,40))
    def test_a_transition_colour_is_unknown(self):
        result=self.see.observe(self.screen(self.unselected+30)); self.assertEqual(result.state,'unknown'); self.assertIsNone(result.bounds)
    def test_small_colour_noise_keeps_the_state(self):
        self.assertEqual(self.see.observe(self.screen(self.selected+3)).state,'selected')
    def test_an_unrelated_or_missing_screen_is_unknown(self):
        self.assertEqual(self.see.observe(np.random.default_rng(9).integers(0,256,(160,240,3))).state,'unknown')
        for frame in (None,np.zeros((10,10,3),np.uint8)): self.assertEqual(self.see.observe(frame).state,'unknown')
    def test_two_templates_are_needed(self):
        with self.assertRaises(ValueError): ThemeSelection((self.unselected,))

def same_place(asked, plain, frame, template, mask):
    """Whether two answers of the recruitment observer are the same finding. A role icon that is on the screen twice
    (the list's and the popup's) scores the same at both places up to the arithmetic's noise: which one is 'the best'
    is not a rule, and EAB leaves it to OpenCV's rounding."""
    if asked == plain:
        return True
    if asked is None or plain is None:
        return False
    from eabmobile.maa.matching import color_error
    th, tw = template.shape[:2]
    errors = [color_error(frame[b[1]:b[1] + th, b[0]:b[0] + tw], template, mask) for b in (asked, plain)]
    return max(errors) < 1e-4   # both are the template exactly

@unittest.skipUnless(np is not None,WHY or 'numpy required')
class ThroughTheMatcher(unittest.TestCase):
    """v0.2.16. With a matcher (MaaFramework's own on a phone; a stand-in here) the recruitment observer's searches are
    asked of it first, and it finds what the NumPy core finds, the theme card included; a matcher that cannot answer
    leaves them to NumPy. The stand-in answers from NumPy maps, so a handful of markers stands for all of them here;
    every marker of EAB's hero-selection screens is compared against the real framework in tests/maaengine."""
    MARKERS=('start','filter','filter_panel','recruit_active','completed','entry_symbol','fire_1','dark_2',
             'knight_header','soul_weaver_header','shadow_rose','shadow_rose_selected')
    def test_the_markers_and_the_theme_card_are_read_the_same(self):
        from test_native_matcher import StandIn
        from eabmobile.maa.native import CANNOT, NativeMatcher
        plain=RecruitmentPerception(hero_ids=PARTY)
        asked=RecruitmentPerception(hero_ids=PARTY,matcher=NativeMatcher(ask=StandIn().ask))
        entry=frames('english_entry_20261024'); frame=entry['tickets']
        for name in self.MARKERS:
            if name in plain.templates:
                self.assertTrue(same_place(asked.find(frame,name),plain.find(frame,name),frame,*plain.templates[name]),name)
        self.assertTrue(asked.find(frame,'filter_panel') is not None or plain.find(frame,'filter_panel') is None)
        for key in ('theme_unselected','theme_selected'):
            before,after=plain.theme.observe(entry[key]),asked.theme.observe(entry[key])
            self.assertEqual((after.state,after.bounds),(before.state,before.bounds),key)
            self.assertTrue(all(abs(a-b)<1e-6 for a,b in zip(after.shape_scores,before.shape_scores)),key)
        stand=StandIn(); again=RecruitmentPerception(hero_ids=PARTY,matcher=NativeMatcher(ask=stand.ask))
        first=again.find(frame,'knight_header'); asked_once=stand.calls
        self.assertEqual(again.find(frame,'knight_header'),first)
        self.assertEqual(stand.calls,asked_once)   # the icon and, inside its lookup, the filter panel: once a frame
        self.assertEqual(again.find(frame.copy(),'knight_header'),first); self.assertGreater(stand.calls,asked_once)
        class Cannot(NativeMatcher):
            def peaks(self,*args,**kwargs): return CANNOT
            def peak(self,*args,**kwargs): return CANNOT
        cannot=RecruitmentPerception(hero_ids=PARTY,matcher=Cannot())
        for name in self.MARKERS[:4]:
            self.assertEqual(cannot.find(frame,name),plain.find(frame,name),name)
        self.assertEqual(cannot.theme.observe(entry['theme_selected']).state,plain.theme.observe(entry['theme_selected']).state)

if __name__=='__main__': unittest.main()
