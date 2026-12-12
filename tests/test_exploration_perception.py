"""The node observer of the exploration port on EAB's real captures. Every expectation here is one of EAB's own
tests (EAB tests/test_exploration_*.py, summarized in docs/EAB_EXPLORATION_AUDIT.md section 12): the classification
of a captured screen, and the boxes of the controls it exposes. NumPy is needed; the engine is not, except where a
number is read (summary_boss_count), which has its own test."""
import sys, unittest, collections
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
        # (the party-order icon between the two no longer names the screen: see the issue 33 screen below)
        setup=frames('english_battle_20261024')['battle_setup'].copy(); setup[616:672,42:108]=0
        self.assertIsNone(self.see.find(setup,'battle_start'))
        setup=frames('english_battle_20261024')['battle_setup'].copy(); setup[618:666,208:256]=0
        self.assertIsNone(self.see.find(setup,'battle_start'))
        victory=frames('english_battle_20261024')['victory'].copy(); victory[0:110,450:850]=0
        self.assertIsNone(self.see.find(victory,'continue'))
    def test_issue33_battle_setup_with_a_dimmed_party_order_icon_is_a_battle_setup(self):
        """EAB v1.7.9 (its issue 33). The screen was known by the party-order icon at the lower left, and that icon
        dims with the imprint layout (three of its four diamonds on this capture): the battle could not be started and
        the run stopped. The static manage-team and CP icons name the screen now; EAB's own test."""
        issue33=frames('english_battle_setup_issue33_20261210')
        setup=issue33['battle_setup']
        self.assertEqual(self.see.classify(setup),'battle_setup')
        self.assertEqual(self.see.find(setup,'battle_start'),self.see.find(setup,'action_frame'))
        # a start button without its lettering is still the battle's, by the two icons and the frame around them
        textless=setup.copy(); textless[634:686,956:1220]=0
        self.assertEqual(self.see.classify(textless),'battle_setup')
        self.assertEqual(set(issue33),{'battle_setup'})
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
        x,y,w,h=self.see.config['markers']['action_frame']['region']; other=frame.copy(); other[y,x]^=1
        self.assertEqual(self.see.all(other,'action_frame'),second); self.assertEqual(len(calls),3)             # another frame, another region shown
    def counting(self):
        """Counts the searches the observer really makes: the one function every lookup of a template ends in."""
        import eabmobile.maa.node_perception as module
        calls=[]; original,searched=module.matches,module.search
        def hook(function):
            def counted(*args,**kwargs): calls.append(len(calls)); return function(*args,**kwargs)
            return counted
        module.matches=hook(original); module.search=hook(searched)   # a small search, and a big one (which keeps its candidates too)
        self.addCleanup(setattr,module,'matches',original); self.addCleanup(setattr,module,'search',searched)
        return calls
    def test_what_a_region_showed_is_remembered_by_its_pixels(self):
        """v0.2.15. A search reads the pixels of its region and nothing else, so a region that shows what it showed
        before gets the answer from before, on another frame too. One pixel different inside the region is a search;
        one different outside it is not; a region that alternates between two showings is answered both ways."""
        frame=screen('english_rest_menu_20261024'); calls=self.counting()
        x,y,w,h=self.see.config['markers']['action_frame']['region']
        first=self.see.all(frame,'action_frame'); self.assertTrue(first); self.assertEqual(len(calls),1)
        self.assertEqual(self.see.all(frame.copy(),'action_frame'),first); self.assertEqual((len(calls),self.see.remembered),(1,1))
        searched=len(calls); a=self.see.find(frame.copy(),'leave'); searched=len(calls); b=self.see.find(frame,'leave')
        self.assertEqual(a,b); self.assertEqual(len(calls),searched); self.assertGreater(searched,1)   # a whole screen read once for the same pixels
        outside=frame.copy(); outside[y-1 if y else y+h,x]^=1   # outside the region
        remembered=self.see.remembered; self.assertEqual(self.see.all(outside,'action_frame'),first)
        self.assertEqual((len(calls),self.see.remembered),(searched,remembered+1))
        inside=frame.copy(); inside[y+h-1,x+w-1]^=1   # the region's last pixel
        self.see.all(inside,'action_frame'); self.assertEqual((len(calls),self.see.remembered),(searched+1,remembered+1))
        for _ in range(2):   # a screen that blinks between two states
            self.see.all(frame.copy(),'action_frame'); self.see.all(inside.copy(),'action_frame')
        self.assertEqual((len(calls),self.see.remembered),(searched+1,remembered+5))
        first.append((0,0,1,1)); self.assertNotEqual(self.see.all(frame,'action_frame'),first)   # the caller's list is its own
    def test_forbidden_items_are_looked_for_once_for_the_same_screen(self):
        """The whole screen is searched for each forbidden icon at five scales: for the same pixels not again, and
        for a pixel that changed only around it."""
        frame=screen('english_shop_live_20261025'); calls=self.counting()
        first=self.see.forbidden(frame); searches=len(calls); self.assertGreaterEqual(searches,18)
        self.assertEqual(self.see.forbidden(frame.copy()),first); self.assertEqual(len(calls),searches)
        maps=self.searched(); made=len(maps)
        changed=frame.copy(); changed[0,0]^=1
        self.assertEqual(self.see.forbidden(changed),first)
        self.assertTrue(maps[made:]); self.assertTrue(all(w*h<.02*1280*720 for w,h in maps[made:]))   # around the pixel, not the screen
        self.assertEqual(first,NodePerception().forbidden(changed))
    def searched(self):
        """The (width, height) of every score map made, by the observer and by the matching core it ends in."""
        import eabmobile.maa.node_perception as module
        from eabmobile.maa import matching
        calls=[]
        def hook(original):
            def counted(sample,*args,**kwargs): calls.append((sample.shape[1],sample.shape[0])); return original(sample,*args,**kwargs)
            return counted
        module.score_map=hook(module.score_map); matching.score_map=hook(matching.score_map)
        self.addCleanup(setattr,module,'score_map',module.score_map); self.addCleanup(setattr,matching,'score_map',matching.score_map)
        return calls
    def test_a_big_region_that_changed_a_little_is_looked_at_where_it_changed(self):
        """v0.2.15. A search over a big region is not made again for a frame that differs from the one it was made on
        in a small place: a window that does not touch the change shows what it showed, so the map is what it was
        there and only the windows around the change are computed again. The answer is the one the whole search gives;
        a big change is searched whole."""
        blank=np.zeros((720,1280,3),np.uint8); icon=next(t for name,t in self.see.blocked if name=='dont_select_1')
        self.assertEqual(self.see.forbidden(blank),[])
        maps=self.searched(); th,tw=icon.shape[:2]
        with_icon=blank.copy(); with_icon[300:300+th,600:600+tw]=icon
        found=self.see.forbidden(with_icon)
        self.assertEqual([name for name,_ in found],['dont_select_1'])
        self.assertEqual(len(maps),15); self.assertTrue(all(w*h<.1*1280*720 for w,h in maps))   # around the icon, not the screen
        self.assertEqual(self.see.forbidden(with_icon.copy()),found); self.assertEqual(len(maps),15)   # the same pixels again: nothing
        moved=blank.copy(); moved[100:104,100:104]=7   # four pixels elsewhere: nothing found, there or anywhere
        self.assertEqual(self.see.forbidden(moved),[]); self.assertEqual(len(maps),30)
        self.assertTrue(all(w*h<.05*1280*720 for w,h in maps[15:]) and sum(w*h for w,h in maps[15:])<.4*1280*720)   # every window an icon could share with four pixels
        elsewhere=screen('english_shop_live_20261025'); shown=self.see.forbidden(elsewhere); made=len(maps)
        self.assertEqual(maps[30:made].count((1280,720)),15)   # another screen is searched whole
        self.assertEqual(shown,NodePerception().forbidden(elsewhere))
        self.assertEqual(found,NodePerception().forbidden(with_icon)); self.assertEqual(NodePerception().forbidden(moved),[])
    def test_a_node_marker_is_looked_for_where_the_map_changed(self):
        """The same for markers that are found (the map's arrows) and for a masked one: a blinking spot does not have
        the map searched again, and the candidates are the whole search's."""
        frame=frames('english_entry_20261024')['map']; fresh=NodePerception(); wanted=fresh.candidates(frame); self.assertTrue(wanted)
        self.assertEqual(self.see.candidates(frame),wanted); maps=self.searched()
        for spot in ((300,500),(301,501)):
            blinking=frame.copy(); blinking[spot[1]:spot[1]+20,spot[0]:spot[0]+20]^=3
            self.assertEqual(self.see.candidates(blinking),fresh.candidates(blinking))
        self.assertTrue(maps); self.assertTrue(all(w*h<.1*1280*560 for w,h in maps),maps[:4])
    def test_what_is_remembered_is_bounded(self):
        """At most REMEMBERED_SEARCHES answers are kept, the oldest dropped first; a search that cannot hold its
        template (a region outside the screen, or smaller) is nothing and is not remembered."""
        import eabmobile.maa.node_perception as module
        frame=screen('english_rest_menu_20261024'); real=module.matches
        module.matches=lambda *args,**kwargs: []; self.addCleanup(setattr,module,'matches',real)
        for i in range(module.REMEMBERED_SEARCHES+500): self.see.all(frame,'arrow',(i%1100,i%600,60,60))
        self.assertEqual(len(self.see._seen),module.REMEMBERED_SEARCHES)
        self.assertLessEqual(max(len(answers) for answers in self.see._seen.values()),module.REMEMBERED_SHOWINGS)
        module.matches=real
        self.assertEqual(self.see.all(frame,'arrow',(5000,5000,60,60)),[]); self.assertEqual(self.see.all(frame,'arrow',(0,0,5,5)),[])
        size=len(self.see._seen); self.assertEqual(self.see.all(frame.copy(),'arrow',(5000,5000,60,60)),[]); self.assertEqual(len(self.see._seen),size)
    def test_the_framework_s_matcher_answers_the_searches_when_there_is_one(self):
        """v0.2.16. With a matcher (MaaFramework's on a phone; a stand-in here) every search is asked of it first, and
        what the observer reads is what the NumPy core reads. A matcher that cannot answer leaves the search to NumPy."""
        from eabmobile.maa import matching
        from eabmobile.maa.native import NativeMatcher
        asked=[]
        def stand_in(frame, template, mask, rect, threshold):
            asked.append(tuple(rect))
            x, y, w, h = rect
            scores = matching.ncc_map(frame[y:y + h, x:x + w], template, mask) if mask is not None else matching.score_map(frame[y:y + h, x:x + w], template)
            return [(float(scores[r, c]), x + c, y + r) for r, c in zip(*np.nonzero(scores >= 0.1))]
        with np.load(FIXTURES/'english_battle_loot_20261024.npz',allow_pickle=False) as data: frames_={key:data[key] for key in data.files}
        for key in frames_:
            plain=NodePerception().classify(frames_[key])
            asked.clear(); asked_matcher=NativeMatcher(ask=stand_in)
            self.assertEqual(NodePerception(matcher=asked_matcher).classify(frames_[key]),plain,key)
            self.assertTrue(asked,key)
            class Cannot(NativeMatcher):
                def search(self,*args,**kwargs): return None
            self.assertEqual(NodePerception(matcher=Cannot()).classify(frames_[key]),plain,key)
        rest=screen('english_rest_menu_20261024')
        self.assertEqual(NodePerception(matcher=NativeMatcher(ask=stand_in)).rest_controls(rest),NodePerception().rest_controls(rest))
        map_=frames('english_entry_20261024')['map']; asked.clear()
        self.assertEqual(NodePerception(matcher=NativeMatcher(ask=stand_in)).candidates(map_),NodePerception().candidates(map_))
        self.assertTrue(any(w*h>100000 for x,y,w,h in asked))   # the map's big regions are asked of it too, not revised with NumPy
    def test_with_the_quick_way_the_map_s_searches_are_asked_of_the_matcher_the_quick_way(self):
        """v0.2.18 (차원탐사v2). NodePerception(quick=True) asks the matcher for the map's searches — the arrows, the node
        markers and the forbidden items — with quick=True (a region of QUICK_AREA pixels or more is looked for at half
        resolution first), and every other search as before; what it reads is the NumPy rule's. Without it nothing is
        asked the quick way."""
        from eabmobile.maa import matching
        from eabmobile.maa.native import NativeMatcher, QUICK_AREA
        def stand_in(frame, template, mask, rect, threshold):
            x, y, w, h = rect
            scores = matching.ncc_map(frame[y:y + h, x:x + w], template, mask) if mask is not None else matching.score_map(frame[y:y + h, x:x + w], template)
            return [(float(scores[r, c]), x + c, y + r) for r, c in zip(*np.nonzero(scores >= 0.1))]
        asked=[]
        class Asked(NativeMatcher):
            def search(self, screen, template, mask, region, threshold=.9, max_error=.055, quick=False):
                asked.append((tuple(int(v) for v in region),bool(quick)))
                return super().search(screen, template, mask, region, threshold, max_error, quick)
        map_=frames('english_entry_20261024')['map']; plain=NodePerception()
        arrows=[tuple(plain.config['markers'][name].get('region',[0,0,1280,720])) for name in ('arrow','arrow_boss')]
        for name,call in (('forbidden',lambda see:see.forbidden(map_)),('candidates',lambda see:see.candidates(map_))):
            wanted=call(plain)
            asked.clear(); self.assertEqual(call(NodePerception(matcher=Asked(ask=stand_in),quick=True)),wanted,name)
            self.assertTrue(wanted or asked,name)
            self.assertFalse(any(flag and region in arrows for region,flag in asked),name)   # the arrows stay the exact way
            asked.clear(); self.assertEqual(call(NodePerception(matcher=Asked(ask=stand_in))),wanted,name)
            self.assertFalse(any(flag for _,flag in asked),name)
        for call in (lambda see:see.arrows(map_),lambda see:see.classify(map_)):
            asked.clear(); self.assertEqual(call(NodePerception(matcher=Asked(ask=stand_in),quick=True)),call(plain))
            self.assertTrue(asked); self.assertFalse(any(flag for _,flag in asked))   # the arrows, and a classification, are asked as before
    def test_candidates_must_pair_every_arrow_with_one_node(self):
        with self.assertRaises(RecognitionPending): self.see._pair_candidates([(500,400,20,20)],[])

@unittest.skipUnless(np is not None,WHY or 'numpy required')
class ClassifyingByTable(unittest.TestCase):
    """v0.2.20. The classification is a table of EAB's conditions in EAB's order (so that the v2 script's observer can
    look for the event markers last when it named one of the later screens). The table says what the chain of ifs said, asks the
    same lookups in the same order, and names every recorded screen the same. With the hint (the v2 script) a screen
    read again is named the same without its event markers being looked for; that is the one place the answer can
    differ from EAB's — a screen that is both a known event and the screen named last."""

    def every_frame(self):
        for path in sorted(FIXTURES.glob('*.npz')):
            with np.load(path,allow_pickle=False) as data:
                for key in data.files:
                    yield f'{path.stem}/{key}',data[key].copy()

    def chain(self, see, screen):
        """EAB's classification as it was written at first."""
        if see.battle_unclaimed_cancel(screen): return 'battle_unclaimed_reward'
        if see.find(screen,'shop_purchase_dialog'): return 'shop_purchase_confirm'
        if see.find(screen,'defeat'): return 'defeat'
        if see.find(screen,'expedition_summary') and see.find(screen,'summary_close'): return 'expedition_summary'
        if see.find(screen,'exploration_entry'): return 'exploration_entry'
        if see.find(screen,'unclaimed_dialog'): return 'unclaimed_reward'
        if see.rank_reward_controls(screen): return 'rank_reward'
        if see.recruit_reward_controls(screen): return 'recruit_reward'
        if see.event_warning_controls(screen): return 'event_warning'
        if see.all(screen,'story_confirm') or see.all(screen,'story_cancel'): return 'event_warning'
        if see.levelup_controls(screen): return 'levelup'
        if see.is_rank_result(screen): return 'rank_result'
        if see.find(screen,'rank_result_arrow'): return None
        if see.find(screen,'event_loot_close'): return 'event_loot_popup'
        if see.is_loot_consume(screen): return 'event_loot_consume'
        if len(see.all(screen,'loot_reroll'))==3 and (see.find(screen,'loot_button') or see.find(screen,'loot_button_dim')): return 'loot'
        if see.find(screen,'victory') and see.find(screen,'continue'):
            if see.find(screen,'battle_rank_complete'): return 'battle_rank_complete'
            return 'victory'
        if see.find(screen,'shop_frame') and see.find(screen,'shop_exit'): return 'shop'
        if see.rest_controls(screen): return 'rest'
        if see.supply_controls(screen): return 'supply'
        if see.find(screen,'rank_title'): return 'rank_menu'
        if see.find(screen,'skip'): return 'story'
        if see.event_result_marker(screen) and see.find(screen,'event_advance') and not see.event_cards(screen): return 'event_result'
        if see.known_event_candidates(screen):
            if see.find(screen,'event_advance') and not see.event_cards(screen): return 'unknown_event_result'
            return 'event'
        if see.find(screen,'battle_start'): return 'battle_setup'
        if see.find(screen,'enter_node'): return see.detail_state(screen) or 'node_detail'
        if see.detail_state(screen): return None
        if see.find(screen,'action_frame') and see.find(screen,'map_footer'): return None
        if see.find(screen,'map_footer') and see.arrows(screen): return 'map'
        if see.find(screen,'battle_ui'): return 'battle'
        return None

    def asked(self):
        """Every lookup an observer makes, in order, as (what, region)."""
        import eabmobile.maa.node_perception as module
        calls=[]; real_find,real_all=module.NodePerception.find,module.NodePerception.all
        def find(self,screen,name,*args,**kwargs):
            calls.append(('find',name,tuple(args[:1]))); return real_find(self,screen,name,*args,**kwargs)
        def all_(self,screen,name,*args,**kwargs):
            calls.append(('all',name,tuple(args[:1]))); return real_all(self,screen,name,*args,**kwargs)
        module.NodePerception.find,module.NodePerception.all=find,all_
        self.addCleanup(setattr,module.NodePerception,'find',real_find); self.addCleanup(setattr,module.NodePerception,'all',real_all)
        return calls

    def test_the_table_says_what_the_chain_said_on_every_recorded_screen_and_asks_the_same_lookups(self):
        calls=self.asked(); kinds=collections.Counter(); compared=0
        for name,frame in self.every_frame():
            see=NodePerception()
            calls.clear(); want=self.chain(see,frame); wanted=list(calls)
            calls.clear(); got=NodePerception().classify(frame); gotten=list(calls)
            self.assertEqual(got,want,name); self.assertEqual(gotten,wanted,name)
            kinds[want]+=1; compared+=1
        self.assertGreaterEqual(compared,40); self.assertIn('map',kinds); self.assertTrue({'battle_setup','event'} & set(kinds),kinds)

    def test_with_the_hint_a_screen_read_again_is_named_the_same_without_its_event_markers(self):
        """The v2 script: the observer remembers what it named last and, when that screen is still the one before it,
        does not look for the event markers first. A screen that changed is named as before."""
        map_=frames('english_entry_20261024')['map']
        plain=NodePerception(); self.assertEqual(plain.classify(map_),'map')
        see=NodePerception(hint=True); looked=[]
        real=see.known_event_candidates; see.known_event_candidates=lambda screen: (looked.append(1),real(screen))[1]
        self.assertEqual(see.classify(map_),'map'); self.assertTrue(looked)            # the first reading has no hint: EAB's order
        looked.clear(); self.assertEqual(see.classify(map_.copy()),'map'); self.assertEqual(looked,[])   # the same screen again: the event markers are not looked for
        rest=screen('english_rest_menu_20261024'); looked.clear()
        self.assertEqual(see.classify(rest),'rest')                                     # another screen: found where EAB finds it
        self.assertEqual(see.classify(map_),'map')                                      # and back
        for name,frame in self.every_frame():                                           # read in a row, every screen is named as a fresh observer names it
            self.assertEqual(NodePerception(hint=True).classify(frame),NodePerception().classify(frame),name)

    def test_read_one_after_another_the_screens_are_named_as_eab_names_them(self):
        """One hinted observer reading every recorded screen in a row: each answer is a fresh observer's."""
        see=NodePerception(hint=True); compared=0
        for name,frame in self.every_frame():
            self.assertEqual(see.classify(frame),NodePerception().classify(frame),name); compared+=1
        self.assertGreaterEqual(compared,40)

    def test_the_one_place_the_hint_can_differ_from_eab(self):
        """A screen that is a known event and the map at once: EAB says event (its markers come first); the hint,
        having named the map the time before, says map. It is the only difference, and only for the v2 script."""
        map_=frames('english_entry_20261024')['map']; see=NodePerception(hint=True)
        self.assertEqual(see.classify(map_),'map')
        import eabmobile.maa.node_perception as module
        real=module.NodePerception.known_event_candidates; module.NodePerception.known_event_candidates=lambda self,screen:['some_event']
        self.addCleanup(setattr,module.NodePerception,'known_event_candidates',real)
        self.assertEqual(NodePerception().classify(map_),'event'); self.assertEqual(self.chain(NodePerception(),map_),'event')
        self.assertEqual(see.classify(map_),'map')
        self.assertIsNone(NodePerception(hint=True)._hint)                                   # no screen named yet: EAB's order

    def test_after_one_of_those_kinds_a_screen_changed_to_another_of_them_is_named_without_the_event_markers(self):
        """The map, then a battle setup: its first reading does not look for the event markers either. After a kind that
        comes before them (the rest menu), the markers are looked for as in EAB."""
        late={}
        for name,frame in self.every_frame():
            kind=NodePerception().classify(frame)
            if kind in ('battle_setup','node_detail','battle_detail','shop_detail','rest_detail','map','battle'): late.setdefault(kind,frame)
        self.assertTrue({'battle_setup','map'}<=set(late),sorted(late))
        see=NodePerception(hint=True); looked=[]
        real=see.known_event_candidates; see.known_event_candidates=lambda screen: (looked.append(1),real(screen))[1]
        self.assertEqual(see.classify(late['map']),'map')
        for kind,frame in late.items():                                   # every one of them after the map: named right, markers unasked
            looked.clear(); self.assertEqual(see.classify(frame),kind); self.assertEqual(looked,[],kind)
        rest=screen('english_rest_menu_20261024'); self.assertEqual(see.classify(rest),'rest')   # an early kind: EAB's order from here
        looked.clear(); self.assertEqual(see.classify(late['battle_setup']),'battle_setup'); self.assertTrue(looked)
if __name__=='__main__': unittest.main()
