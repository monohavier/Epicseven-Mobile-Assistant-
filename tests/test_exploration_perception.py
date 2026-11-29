"""The node observer of the exploration port on EAB's real captures. Every expectation here is one of EAB's own
tests (EAB tests/test_exploration_*.py, summarized in docs/EAB_EXPLORATION_AUDIT.md section 12): the classification
of a captured screen, and the boxes of the controls it exposes. NumPy is needed; the engine is not, except where a
number is read (summary_boss_count), which has its own test."""
import sys, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'resource-project'/'agent'))
try:
    import numpy as np
    from eabmobile.maa.exploration_perception import NodePerception
    from eabmobile.exploration.errors import RecognitionPending
    WHY=None
except ImportError as exc:
    np=None; WHY=str(exc)

FIXTURES=ROOT/'tests'/'maaengine'/'fixtures'/'exploration'
def frames(name):
    with np.load(FIXTURES/f'{name}.npz',allow_pickle=False) as data: return {key:data[key] for key in data.files}
def screen(name):
    with np.load(FIXTURES/f'{name}.npz',allow_pickle=False) as data: return data['screen']

@unittest.skipUnless(np is not None,WHY or 'numpy required')
class CapturedScreens(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.see=NodePerception()
    def test_battle_frames(self):
        for key,state in (('entry','exploration_entry'),('battle_detail','battle_detail'),('battle_setup','battle_setup'),
                          ('levelup','levelup'),('victory','victory')):
            with self.subTest(key=key): self.assertEqual(self.see.classify(frames('english_battle_20261024')[key]),state)
    def test_a_shared_action_does_not_identify_unrelated_screens(self):
        for key,frame in frames('english_battle_20261024').items():
            if key!='battle_setup': self.assertIsNone(self.see.find(frame,'battle_start'),key)
        setup=frames('english_battle_20261024')['battle_setup'].copy(); setup[640:692,142:200]=0
        self.assertIsNone(self.see.find(setup,'battle_start'))
        victory=frames('english_battle_20261024')['victory'].copy(); victory[0:110,450:850]=0
        self.assertIsNone(self.see.find(victory,'continue'))
    def test_changed_lettering_does_not_matter(self):
        victory=frames('english_battle_20261024')['victory'].copy(); victory[634:686,503:777]=0
        self.assertEqual(self.see.classify(victory),'victory')
    def test_map(self):
        self.assertEqual(self.see.classify(frames('english_entry_20261024')['map']),'map')
    def test_victory_with_loot(self):
        frame=screen('english_battle_loot_20261024')
        self.assertEqual(self.see.classify(frame),'victory'); self.assertEqual(self.see.find(frame,'loot_reward'),(668,506,212,55))
    def test_unclaimed_reward_warning(self):
        warning=frames('english_battle_loot_20261024')['warning']
        self.assertEqual(self.see.classify(warning),'battle_unclaimed_reward')
        self.assertEqual(self.see.find(warning,'battle_warning_cancel'),(434,430,198,60))
        top=warning.copy(); top[:110]=0; self.assertIsNone(self.see.battle_unclaimed_cancel(top))
    def test_changed_background(self):
        frame=screen('english_battle_background_20261025')
        self.assertEqual(self.see.classify(frame),'victory'); self.assertEqual(self.see.find(frame,'loot_reward'),(668,506,212,55))
        self.assertIsNone(self.see.find(frame,'battle_unresolved_reward'))
    def test_all_class_ticket(self):
        frame=screen('english_battle_all_ticket_20261025')
        self.assertEqual(self.see.battle_reward_controls(frame),{'loot_reward':(535,506,212,55),'reward_hero':(801,506,212,55)})
        self.assertIsNone(self.see.find(frame,'battle_unresolved_reward'))
        no_icon=frame.copy(); no_icon[218:282,875:939]=0
        self.assertIsNone(self.see.find(no_icon,'reward_hero')); self.assertIsNotNone(self.see.find(no_icon,'loot_reward'))
        no_button=frame.copy(); no_button[506:561,801:1013]=0
        self.assertIsNone(self.see.find(no_button,'reward_hero')); self.assertIsNotNone(self.see.find(no_button,'loot_reward'))
    def test_rest_detail_and_shop_detail(self):
        rest=screen('english_rest_detail_20261024'); shop=screen('english_shop_detail_20261025')
        self.assertEqual((self.see.classify(rest),self.see.classify(shop)),('rest_detail','shop_detail'))
        self.assertEqual((self.see.find(rest,'enter_node'),self.see.find(shop,'enter_node')),((939,629,300,64),(939,629,300,64)))
        self.assertIsNotNone(self.see.find(rest,'rest_detail')); self.assertEqual(self.see.detail_state(rest),'rest_detail')
    def test_expedition_summary(self):
        frame=screen('english_summary_20261025')
        self.assertEqual(self.see.classify(frame),'expedition_summary')
        self.assertIsNotNone(self.see.find(frame,'summary_close')); self.assertIsNotNone(self.see.find(frame,'expedition_summary'))
    def test_unregistered_event_result(self):
        frame=screen('english_event_result_20261025')
        # The bot names it 'unknown_event_result' in an event context (29단계); here: no cards, and the arrow.
        self.assertEqual(self.see.event_cards(frame),[]); self.assertIsNotNone(self.see.find(frame,'event_advance'))
    def test_full_event_warning(self):
        frame=screen('english_event_warning_20261025')
        controls=self.see.event_warning_controls(frame)
        self.assertIsNotNone(controls); self.assertEqual(self.see.classify(frame),'event_warning')
        self.assertEqual(controls['cancel'][1:],(465,198,60)); self.assertEqual(controls['confirm'],(649,465,198,60))
    def test_eye_intro_then_choices(self):
        data=frames('english_eye_intro_choices_20261026')
        self.assertTrue(self.see.event_intro_panel(data['intro'])); self.assertFalse(self.see.event_intro_panel(data['choices']))
        self.assertEqual(self.see.event_cards(data['choices']),[(78,556,362,131),(458,556,362,131),(838,556,362,131)])
    def test_loot_list_with_nothing_selected(self):
        frame=screen('english_loot_selection_20261025')
        self.assertEqual(self.see.classify(frame),'loot')
        self.assertIsNotNone(self.see.find(frame,'loot_button_dim')); self.assertIsNone(self.see.find(frame,'loot_button'))
        self.assertIsNone(self.see.selected_loot(frame))
    def test_loot_consume_popup(self):
        data=frames('english_two_consume_slots_20261027'); frame=data['screen']
        self.assertEqual(self.see.loot_consume_pluses(frame),[(846,557),(946,557)])
        self.assertEqual((len(self.see.loot_consume_slots(frame)),len(self.see.loot_consume_choices(frame))),(2,7))
        self.assertEqual(self.see.classify(frame),'event_loot_consume')
        self.assertEqual((self.see.classify(data['partial']),self.see.classify(data['full'])),('event_loot_consume','event_loot_consume'))
        self.assertEqual(sum(slot[4] for slot in self.see.loot_consume_slots(data['partial'])),1)
        self.assertEqual(self.see.classify(data['reward']),'event_loot_popup')
    def test_rank_results(self):
        frame=screen('english_max_rank_result_20261025')
        self.assertEqual(self.see.classify(frame),'rank_result'); self.assertIsNotNone(self.see.find(frame,'rank_close'))
        self.assertIsNotNone(self.see.rank_result_controls(frame))
        other=screen('english_rank_result_20261025')
        self.assertEqual(self.see.classify(other),'rank_result'); self.assertIsNotNone(self.see.find(other,'rank_close'))
    def test_recruit_ticket_reward(self):
        frame=screen('english_recruit_ticket_20261024')
        self.assertEqual(self.see.classify(frame),'recruit_reward')
        self.assertEqual(self.see.recruit_reward_controls(frame)['role'],'soul_weaver')
        self.assertEqual(self.see.find(frame,'recruit_continue'),(473,615,334,75))
    def test_rest_menus(self):
        recovery=screen('english_rest_active_recovery_20261025'); menu=screen('english_rest_menu_20261024')
        self.assertEqual((self.see.classify(recovery),self.see.classify(menu)),('rest','rest'))
        self.assertEqual(self.see.find(recovery,'detail_rest'),(905,148,330,94)); self.assertEqual(self.see.find(recovery,'rest_option_4'),(905,478,330,94))
        self.assertEqual(self.see.find(menu,'detail_rest'),(905,148,330,94)); self.assertEqual(self.see.find(menu,'leave'),(938,628,300,64))
    def test_rank_reward(self):
        frame=screen('english_rank_reward_20261025')
        self.assertEqual(self.see.classify(frame),'rank_reward')
        for name in ('event_rank_reward_icon','event_rank_reward_button','event_reward_continue'):
            self.assertIsNotNone(self.see.find(frame,name),name)
    def test_supply_menus(self):
        latest=screen('english_supply_background_20261025'); menu=screen('english_supply_menu_20261024')
        self.assertEqual((self.see.classify(latest),self.see.classify(menu)),('supply','supply'))
        self.assertEqual(self.see.find(latest,'supply_loot'),(905,368,330,94)); self.assertIsNone(self.see.find(latest,'supply_done'))
        self.assertEqual(self.see.find(menu,'supply_loot'),(905,368,330,94)); self.assertEqual(self.see.find(menu,'leave'),(938,628,300,64))
    def test_supply_that_only_the_geometry_finds(self):
        frame=screen('english_supply_geometry_20261025')
        self.assertIsNone(self.see.classify(frame))
        controls=self.see.noncombat_controls(frame,'supply')
        self.assertEqual(controls['state'],'supply'); self.assertEqual(controls['controls'],{'leave':None,'supply_done':None,'supply_loot':(905,368,330,94)})
        self.assertIsNone(self.see.noncombat_controls(frame,'rest'))
        no_chest=frame.copy(); no_chest[505:570,570:750]=0
        self.assertIsNone(self.see.noncombat_controls(no_chest,'supply'))
    def test_shop_interior(self):
        frame=screen('english_shop_live_20261025')
        # The bot names the interior 'shop' once the node is verified (29단계): here the scene symbols and the exit.
        self.assertEqual(self.see.noncombat_kind(frame),'shop')
        self.assertEqual(self.see.noncombat_controls(frame,'shop')['controls'],{'shop_exit':(938,628,300,64)})
        # The book on display is a forbidden item: found by its icon, not by its caption.
        blocked=self.see.forbidden(frame)
        self.assertEqual(len(blocked),1); name,(x,y,w,h)=blocked[0]; self.assertEqual(name,'dont_select_2')
        self.assertTrue(1020<=x+w/2<=1100 and 190<=y+h/2<=270)
        no_caption=frame.copy(); no_caption[105:150,970:1138]=0
        self.assertEqual(self.see.forbidden(no_caption)[0][0],'dont_select_2')
        no_icon=frame.copy(); no_icon[175:275,1005:1120]=0
        self.assertEqual(self.see.forbidden(no_icon),[])
    def test_stories_and_levelup(self):
        self.assertEqual(self.see.classify(frames('story_issue30_20261110')['levelup']),'levelup')
        data=frames('story_issue31_20261110')
        for key in ('bright_story','autoplay_story'):
            self.assertEqual(self.see.classify(data[key]),'story',key); self.assertIsNotNone(self.see.find(data[key],'skip'),key)
        self.assertEqual(self.see.classify(data['victory']),'victory')

@unittest.skipUnless(np is not None,WHY or 'numpy required')
class Rules(unittest.TestCase):
    """Pure rules of the observer on made-up inputs."""
    def setUp(self): self.see=NodePerception()
    def test_a_capture_must_be_1280x720(self):
        with self.assertRaises(RuntimeError): self.see.validate_screen(np.zeros((1072,1910,3),np.uint8))
        self.see.validate_screen(np.zeros((720,1280,3),np.uint8))
    def test_an_empty_screen_is_nothing(self):
        blank=np.zeros((720,1280,3),np.uint8)
        self.assertIsNone(self.see.classify(blank))
        for name in ('exploration_entry','shop_purchase_dialog','defeat','rank_result_arrow','battle_start','map_footer','skip','victory'):
            self.assertIsNone(self.see.find(blank,name),name)
        self.assertEqual(self.see.loot_consume_pluses(blank),[]); self.assertEqual(self.see.loot_consume_choices(blank),[])
        self.assertEqual(self.see.event_cards(blank),[]); self.assertEqual(self.see.forbidden(blank),[])
    def test_every_marker_can_be_looked_up_by_name(self):
        layout=self.see.config['markers']
        blank=np.zeros((720,1280,3),np.uint8)
        for name in layout: self.assertEqual(self.see.all(blank,name),[],name)   # no exception, nothing found
    def test_gold_coverage_rules(self):
        """EAB's outline test: the share of the box's columns ('columns') or rows ('rows') with a gold pixel."""
        screen=np.zeros((720,1280,3),np.uint8); box=(100,100,200,20)
        self.assertFalse(NodePerception._gold_covers(screen,box,'columns')); self.assertFalse(NodePerception._gold_covers(screen,box,'rows'))
        screen[100:101,100:300]=(30,200,220)   # BGR: H 26, S 220, V 220, a gold line one pixel high
        self.assertTrue(NodePerception._gold_covers(screen,box,'columns')); self.assertFalse(NodePerception._gold_covers(screen,box,'rows'))
        screen[100:101,100:300]=(200,210,220)   # too pale (S 23): not gold
        self.assertFalse(NodePerception._gold_covers(screen,box,'columns'))
    def test_currency_masks(self):
        a=np.zeros((20,30),bool); b=a.copy()
        self.assertTrue(NodePerception.shop_currency_stable(a,b)); self.assertFalse(NodePerception.shop_currency_changed(a,b))
        b[5:8,4:20]=True
        self.assertTrue(NodePerception.shop_currency_changed(a,b)); self.assertFalse(NodePerception.shop_currency_stable(a,b))
    def test_what_a_frame_showed_is_remembered_for_that_frame(self):
        """The bot asks about one frame many times (a classification asks 378 times, 139 of them distinct): a lookup
        is done once per frame, and what it returns is the caller's own list."""
        frame=screen('english_rest_menu_20261024'); calls=[]
        original=self.see._matches
        self.see._matches=lambda *args: (calls.append(args[3]), original(*args))[1]
        first=self.see.all(frame,'action_frame'); second=self.see.all(frame,'action_frame')
        self.assertEqual(first,second); self.assertEqual(len(calls),1)
        first.append((0,0,1,1)); self.assertEqual(self.see.all(frame,'action_frame'),second); self.assertEqual(len(calls),1)
        self.assertEqual(self.see.all(frame,'action_frame',(0,0,100,100)),[]); self.assertEqual(len(calls),2)   # another region
        self.assertEqual(self.see.all(frame.copy(),'action_frame'),second); self.assertEqual(len(calls),3)      # another frame
    def test_candidates_must_pair_every_arrow_with_one_node(self):
        with self.assertRaises(RecognitionPending): self.see._pair_candidates([(500,400,20,20)],[])

if __name__=='__main__': unittest.main()
