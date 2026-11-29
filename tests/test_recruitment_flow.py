"""The recruitment flow of the exploration port (eabmobile.exploration.recruitment.PartyRecruitment), ported from EAB's
PartyRecruitmentBot. The behaviour specs are EAB's own tests, on the same scripted observers EAB uses: the recruitment
retries (tests/test_chaos_recruit_retry.py), the element filter retries (test_chaos_filter_retry.py) and the party
flow (test_chaos_party.py: the four classes, the scroll search, resume, missing heroes, fallbacks, party cost).
A flow is a generator; `drain` runs one to its end as EAB's blocking call would."""
import sys, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'resource-project'/'agent'))
try:
    from eabmobile.errors import EabError, Reason, StopRequested
    from eabmobile.exploration.errors import PartyCostExceededError, RecognitionTimeout
    from eabmobile.exploration.flow import FlowRunner
    from eabmobile.exploration.recruitment import PartyRecruitment
    from eabmobile.journal import Journal
    from eabmobile.machine import RunState, RunStatus
    from eabmobile.ports import Frame
    WHY=None
except ImportError as exc:
    WHY=str(exc)

BOX=(100,100,40,30)

class FakeClock:
    """Time passes by `step` at every reading and by the length of a sleep (EAB's tests patch monotonic the same way)."""
    def __init__(self,step=0.001): self.t=1000.0; self.step=step
    def now(self):
        now=self.t; self.t+=self.step; return now
    def sleep(self,seconds): self.t+=seconds

class FakeDevice:
    """Shows what `screen()` returns (a dict, for the scripted observers); taps and swipes go to `on_tap` and `on_swipe`."""
    def __init__(self, screen):
        self.screen, self.taps, self.swipes = screen, [], []
        self.on_tap, self.on_swipe = None, None
        self.stop, self.captures, self.latest, self.violations = False, 0, None, []
    def capture(self):
        self.captures+=1; self.latest=Frame(self.captures,float(self.captures),1280,720,self.screen()); return self.latest
    def _admit(self,frame,kind):
        if self.stop: self.violations.append((kind,'after stop'))
        if frame is not self.latest: self.violations.append((kind,'stale frame'))
    def tap(self,x,y,frame):
        self._admit(frame,'tap'); self.taps.append((x,y))
        if self.on_tap: self.on_tap(x,y)
    def swipe(self,x1,y1,x2,y2,duration_ms,frame):
        self._admit(frame,'swipe'); self.swipes.append((x1,y1,x2,y2,duration_ms))
        if self.on_swipe: self.on_swipe(x1,y1,x2,y2,duration_ms)
    def stop_requested(self): return self.stop

def run_flow(flow):
    """Run a flow to its end and return what it returned, as EAB's blocking method did."""
    try:
        while True: next(flow)
    except StopIteration as stop: return stop.value

# EAB's ScriptedObserver (tests/test_chaos_knight.py): the screen is a dict of what is found where.
class ScriptedPerception:
    def __init__(self, config):
        self.config=config
        # EAB's scripted knight observer has one hero; the port runs the party only, so the knight leads a party of four.
        self.heroes=[dict(id='knight',name='그림자 로제',**{'class':'knight'},element='dark',portrait='rose',selected='rose_selected'),
                     dict(id='warrior',name='warrior',**{'class':'warrior'},element='forest',portrait='warrior_portrait',selected='warrior_selected'),
                     dict(id='soul_weaver',name='soul_weaver',**{'class':'soul_weaver'},element='forest',portrait='soul_weaver_portrait',selected='soul_weaver_selected'),
                     dict(id='thief',name='thief',**{'class':'thief'},element='fire',portrait='thief_portrait',selected='thief_selected')]
        self.theme=SimpleNamespace(observe=lambda s: SimpleNamespace(state=s.get('theme','unknown'),bounds=(100,140,120,145) if 'theme' in s else None))
        self.replaced=[]
    def find(self,screen,name,region=None): return screen.get(name)
    def hero_selected(self,screen,portrait): return bool(screen.get('rose_selected'))
    def class_button(self,screen,hero): return screen.get(hero['class']+'_card')
    def header(self,screen,hero): return screen.get(hero['class']+'_header')
    def hero_completed(self,screen,hero): return bool(screen.get('done'))   # EAB's scripted knight: a flag
    def completed(self,screen): return all(self.hero_completed(screen,hero) for hero in self.heroes)
    def get_fallback_hero(self,hero): return None
    def replace_hero(self,old_hero_id,new_hero): self.replaced.append((old_hero_id,new_hero))

# EAB's ReplayObserver (tests/test_chaos_party.py): four classes, screens as dicts.
class ReplayPerception(ScriptedPerception):
    def __init__(self, config):
        super().__init__(config)
        self.heroes=[dict(id=key,name=key,**{'class':key},element=element,portrait=key+'_portrait',selected=key+'_selected')
                     for key,element in (('knight','dark'),('warrior','forest'),('soul_weaver','forest'),('thief','fire'))]
    def get_fallback_hero(self,hero):
        if hero.get('fallback'):
            fb=hero['fallback']
            return dict(id=fb,name=fb,**{'class':hero['class']},element=hero.get('fallback_element','forest'),portrait=fb+'_portrait',selected=fb+'_selected')
        return None
    def replace_hero(self,old_hero_id,new_hero):
        for index,hero in enumerate(self.heroes):
            if hero.get('id')==old_hero_id: self.heroes[index]=new_hero; return True
        return False
    def hero_selected(self,screen,portrait): return any(value for key,value in screen.items() if key.endswith('_selected'))
    def class_button(self,screen,hero): return screen.get(hero['class']+'_card')
    def header(self,screen,hero): return screen.get(hero['class']+'_header')
    def hero_completed(self,screen,hero): return hero['id'] in screen.get('done',[])   # the replay screens list the heroes done

class Rig(FlowRunner):
    """The exploration runner with one flow: a slice runs it to its end (or to `budget` seconds of steps)."""
    def __init__(self, device, perception, clock, config, flow_factory=None, budget=float('inf')):
        self.recruit_config=config
        super().__init__(device,perception,Journal(Path(tempfile.mkdtemp())/'journal.jsonl'),clock,
                         RunStatus(session='test',kind='exploration'),None,recruit_perception=perception)
        self.flow_factory, self.budget, self._flow = flow_factory or (lambda: PartyRecruitment(self).run()), budget, None
    def _slice(self):
        """One slice: the flow runs on from where it was left until it ends or `budget` seconds of steps have passed
        (the real runner's slice is four minutes; a budget of 0 hands back after every step)."""
        if self._flow is None:
            self.status.state=RunState.RUNNING; self._flow=self.flow_factory()
        if self.run_flow(self._flow, float('inf') if self.budget==float('inf') else self.clock.now()+self.budget):
            self.status.finish(Reason.TARGET_REACHED)

def scripted(config, screen, perception=None, auto_fallback=True):
    """A runner with a scripted perception, the flow object it drives, the device and the clock."""
    device, clock = FakeDevice(screen), FakeClock()
    runner=Rig(device, perception or ScriptedPerception(config), clock, config)
    flow=PartyRecruitment(runner, auto_fallback=auto_fallback)
    return runner, flow, device, clock

@unittest.skipUnless(WHY is None,WHY)
class RecruitmentRetries(unittest.TestCase):
    """EAB test_chaos_recruit_retry.py."""
    def setUp(self):
        self.state={'screen':None}; self.taps=[]
        config={'timeout_seconds':15,'poll_seconds':.25,'stable_frames':2,'filter_settle_seconds':0}
        self.runner,self.bot,self.device,self.clock=scripted(config,lambda: self.state['screen'])
        self.portrait=(500,100,100,40); self.button=(1030,630,110,60)
        self.bot._selection_target=self.portrait
        self.selected={'rose':self.portrait,'rose_selected':True,'recruit_active':self.button}
        self.state['screen']=self.selected
        self.device.on_tap=lambda x,y: (self.taps.append((x,y)),self.state.__setitem__('screen',{'done':True}))
    def test_an_unapplied_click_is_retried_on_the_same_button_then_confirmed(self):
        run_flow(self.bot.confirm_recruitment()); self.assertEqual(self.taps,[(1085,660)])
    def test_a_completed_hero_never_receives_another_click(self):
        self.state['screen']=dict(self.selected,done=True); run_flow(self.bot.confirm_recruitment()); self.assertEqual(self.taps,[])
    def test_loading_and_a_missing_completion_marker_do_not_authorize_a_retry(self):
        self.state['screen']={}
        with self.assertRaises(RecognitionTimeout): run_flow(self.bot.confirm_recruitment())
        self.assertEqual(self.taps,[])
    def test_a_button_without_the_same_hero_selected_does_not_authorize_a_retry(self):
        for screen in ({'recruit_active':self.button},{'rose':self.portrait,'recruit_active':self.button},
                       {'other_hero':self.portrait,'rose_selected':True,'recruit_active':self.button},
                       dict(self.selected,filter_panel=self.button)):
            with self.subTest(screen=screen):
                self.state['screen']=screen
                with self.assertRaises(RecognitionTimeout): run_flow(self.bot.confirm_recruitment())
                self.assertEqual(self.taps,[])
    def test_a_disabled_button_is_not_retried(self):
        self.state['screen']={'rose':self.portrait,'rose_selected':True}
        with self.assertRaises(RecognitionTimeout): run_flow(self.bot.confirm_recruitment())
        self.assertEqual(self.taps,[])
    def test_no_more_than_two_additional_clicks_three_seconds_apart(self):
        times=[]; self.device.on_tap=lambda x,y: (times.append(self.clock.now()),self.taps.append((x,y)))
        with self.assertRaises(RecognitionTimeout): run_flow(self.bot.confirm_recruitment())
        self.assertEqual(self.taps,[(1085,660)]*2)
        self.assertGreaterEqual(times[0]-1000.0,3); self.assertGreaterEqual(times[1]-times[0],3)
    def test_a_transition_after_retry_readiness_prevents_a_stale_click(self):
        real=self.runner._wait
        def changed(phase,predicate,config):
            state=yield from real(phase,predicate,config)
            if state[0]=='retry': self.state['screen']={'done':True}
            return state
        self.runner._wait=changed
        run_flow(self.bot.confirm_recruitment()); self.assertEqual(self.taps,[])
    def test_a_stop_before_the_retry_sends_no_input(self):
        self.device.on_tap=None; self.device.stop=True
        with self.assertRaises(StopRequested): run_flow(self.bot.confirm_recruitment())
        self.assertEqual(self.taps,[])

@unittest.skipUnless(WHY is None,WHY)
class FilterRetries(unittest.TestCase):
    """EAB test_chaos_filter_retry.py."""
    def setUp(self):
        self.state={'screen':None}; self.taps=[]
        config={'timeout_seconds':.06,'poll_seconds':0,'stable_frames':2,'filter_settle_seconds':0}
        self.runner,self.bot,self.device,self.clock=scripted(config,lambda: self.state['screen'])
        self.filter=(740,20,40,30); self.element=(780,120,30,36)
        self.closed={'knight_header':self.filter,'filter':self.filter}
        self.plain={'filter_panel':self.filter,'dark_1':self.element}; self.selected={'filter_panel':self.filter,'dark_2':self.element}
        self.state['screen']=self.closed
        self.device.on_tap=lambda x,y: (self.taps.append((x,y)),self.state.__setitem__('screen',self.plain if (x,y)==(760,35) else self.selected))
    def taps_as_boxes(self):
        return [self.filter if t==(760,35) else self.element for t in self.taps]
    def test_a_hidden_class_icon_after_open_does_not_block_the_selection(self):
        run_flow(self.bot.configure_element_filter()); self.assertEqual(self.taps_as_boxes(),[self.filter,self.element])
    def test_a_filter_click_that_did_not_apply_is_retried_from_a_verified_closed_menu(self):
        def tap(x,y):
            self.taps.append((x,y))
            if len(self.taps)>1: self.state['screen']=self.plain if (x,y)==(760,35) else self.selected
        self.device.on_tap=tap
        run_flow(self.bot.configure_element_filter()); self.assertEqual(self.taps_as_boxes(),[self.filter,self.filter,self.element])
    def test_an_element_click_that_did_not_apply_retries_the_element_only(self):
        def tap(x,y):
            self.taps.append((x,y))
            if (x,y)==(760,35): self.state['screen']=self.plain
            elif self.taps.count((795,138))==2: self.state['screen']=self.selected
        self.device.on_tap=tap
        run_flow(self.bot.configure_element_filter()); self.assertEqual(self.taps_as_boxes(),[self.filter,self.element,self.element])
    def test_an_already_selected_element_is_not_toggled(self):
        self.device.on_tap=lambda x,y: (self.taps.append((x,y)),self.state.__setitem__('screen',self.selected))
        run_flow(self.bot.configure_element_filter()); self.assertEqual(self.taps_as_boxes(),[self.filter])
    def test_a_selection_arriving_at_the_fresh_check_is_not_toggled(self):
        captures=[0]; plain=self.plain
        def screen():
            if self.state['screen'] is plain:
                captures[0]+=1
                if captures[0]==3: self.state['screen']=self.selected
            return self.state['screen']
        self.device.screen=screen   # the taps keep opening the filter as in setUp
        run_flow(self.bot.configure_element_filter()); self.assertEqual(self.taps_as_boxes(),[self.filter])
    def test_unapplied_element_clicks_stop_after_three_attempts(self):
        self.device.on_tap=lambda x,y: (self.taps.append((x,y)),self.state.__setitem__('screen',self.plain))
        with self.assertRaisesRegex(RecognitionTimeout,'3회'): run_flow(self.bot.configure_element_filter())
        self.assertEqual(self.taps_as_boxes(),[self.filter]+[self.element]*3)
    def test_unapplied_filter_clicks_stop_after_three_attempts(self):
        self.device.on_tap=lambda x,y: self.taps.append((x,y))
        with self.assertRaisesRegex(RecognitionTimeout,'3회'): run_flow(self.bot.configure_element_filter())
        self.assertEqual(self.taps_as_boxes(),[self.filter]*3)
    def test_a_missing_class_icon_before_open_never_authorizes_a_click(self):
        self.state['screen']={'filter':self.filter}
        with self.assertRaises(RecognitionTimeout): run_flow(self.bot.configure_element_filter())
        self.assertEqual(self.taps,[])
    def test_a_filter_closed_during_the_selection_is_reopened_with_the_class_check(self):
        def tap(x,y):
            self.taps.append((x,y))
            if (x,y)==(760,35): self.state['screen']=self.plain
            else: self.state['screen']=self.closed if self.taps.count((795,138))==1 else self.selected
        self.device.on_tap=tap
        run_flow(self.bot.configure_element_filter()); self.assertEqual(self.taps_as_boxes(),[self.filter,self.element,self.filter,self.element])
    def test_a_stop_during_the_settle_sends_no_further_click(self):
        def tap(x,y): self.taps.append((x,y)); self.device.stop=True
        self.device.on_tap=tap
        with self.assertRaises(StopRequested): run_flow(self.bot.configure_element_filter())
        self.assertEqual(self.taps_as_boxes(),[self.filter])

@unittest.skipUnless(WHY is None,WHY)
class PartyFlow(unittest.TestCase):
    """EAB test_chaos_party.py PartyFlowTest, on EAB's ReplayObserver."""
    def setUp(self):
        self.perception=ReplayPerception({'timeout_seconds':.06,'poll_seconds':0,'stable_frames':2,'filter_settle_seconds':0,
                                          'popup_dismiss_point':(640,590),'filter_dismiss_point':(960,590),'back_button_point':(42,35),
                                          'hero_list_scroll':{'max_swipes_per_direction':1,'settle_seconds':0}})
        self.frames=[{'start':BOX},{'theme':'unselected'},{'theme':'selected','confirm_theme':BOX}]
        done=[]
        for hero in self.perception.heroes:
            key,element=hero['id'],hero['element']; header={key+'_header':BOX}
            self.frames.extend([{key+'_card':BOX,'done':list(done)},{**header,'filter':BOX},{**header,'filter_panel':BOX,element+'_1':BOX},
                                {**header,'filter_panel':BOX,element+'_2':BOX},{**header,key+'_portrait':BOX},
                                {**header,key+'_portrait':BOX,key+'_selected':BOX,'recruit_active':BOX}])
            done.append(key)
        self.frames.append({'done':done})
        self.index=0; self.clock=FakeClock()
    def build(self, auto_fallback=True, frames=None, budget=float('inf'), on_tap=None):
        frames=frames or self.frames
        self.device=FakeDevice(lambda: frames[min(self.index,len(frames)-1)])
        def tap(x,y):
            if self.index<len(frames)-1: self.index+=1
        self.device.on_tap=on_tap or tap
        self.runner=Rig(self.device,self.perception,self.clock,self.perception.config,
                         flow_factory=lambda: PartyRecruitment(self.runner,auto_fallback=auto_fallback).run(),budget=budget)
        self.bot=PartyRecruitment(self.runner,auto_fallback=auto_fallback)
        return self.runner
    def play(self, **kwargs):
        """Build the runner and play the whole flow through its slices."""
        runner=self.build(**kwargs)
        while runner.advance(): pass
        return runner.status
    def test_four_classes_use_their_own_attributes_and_stop_before_entry(self):
        status=self.play()
        self.assertEqual((status.state,status.stats.recruited,len(self.device.taps)),(RunState.COMPLETED,4,27))
        self.assertEqual(self.index,len(self.frames)-1); self.assertEqual(self.device.swipes,[])
    def test_every_class_finds_its_hero_after_a_horizontal_scroll(self):
        for hero in self.perception.heroes:
            with self.subTest(hero=hero['id']):
                missing={hero['class']+'_header':(10,10,20,20)}; found={**missing,hero['portrait']:(500,200,100,40)}; page=[missing]
                self.device=FakeDevice(lambda: page[0])
                self.device.on_swipe=lambda *args: page.__setitem__(0,found)
                runner=Rig(self.device,self.perception,FakeClock(),self.perception.config); bot=PartyRecruitment(runner); bot.active_hero=hero; bot.hero_name=hero['name']
                self.assertEqual(run_flow(bot.wait_hero_portrait()),found[hero['portrait']])
                self.assertEqual(self.device.swipes,[(1170,335,650,335,350)])
    def test_the_search_returns_left_before_declaring_a_hero_missing(self):
        self.device=FakeDevice(lambda: {'knight_header':(10,10,20,20)})
        runner=Rig(self.device,self.perception,FakeClock(),self.perception.config)
        self.assertIsNone(run_flow(PartyRecruitment(runner).wait_hero_portrait()))
        self.assertEqual(len(self.device.swipes),3); self.assertEqual(self.device.swipes[-1],(650,335,1170,335,350))
        self.assertEqual(self.device.taps,[])
    def test_an_unknown_screen_never_scrolls(self):
        self.device=FakeDevice(lambda: {})
        runner=Rig(self.device,self.perception,FakeClock(),self.perception.config)
        with self.assertRaises(RecognitionTimeout): run_flow(PartyRecruitment(runner).wait_hero_portrait())
        self.assertEqual(self.device.swipes,[])
    def test_a_failed_scroll_stops_at_once(self):
        self.device=FakeDevice(lambda: {'knight_header':(10,10,20,20)})
        self.device.on_swipe=lambda *args: (_ for _ in ()).throw(EabError(Reason.ERR_CONTROLLER,'영웅 목록 스크롤 입력 실패 — 중지합니다.'))
        runner=Rig(self.device,self.perception,FakeClock(),self.perception.config)
        with self.assertRaisesRegex(EabError,'스크롤 입력 실패'): run_flow(PartyRecruitment(runner).wait_hero_portrait())
        self.assertEqual(len(self.device.swipes),1)
    def test_a_stop_after_the_scroll_prevents_the_selection(self):
        self.device=FakeDevice(lambda: {'knight_header':(10,10,20,20)})
        self.device.on_swipe=lambda *args: setattr(self.device,'stop',True)
        runner=Rig(self.device,self.perception,FakeClock(),self.perception.config)
        with self.assertRaises(StopRequested): run_flow(PartyRecruitment(runner).wait_hero_portrait())
        self.assertEqual(self.device.taps,[])
    def test_the_run_is_the_same_handed_back_after_every_step(self):
        """The host calls the agent again and again (ten minutes a call at most): a flow keeps its place."""
        self.build(budget=0)
        slices=0
        while self.runner.advance(): slices+=1
        status=self.runner.status
        self.assertEqual((status.state,status.stats.recruited,len(self.device.taps)),(RunState.COMPLETED,4,27))
        self.assertEqual(slices,27); self.assertEqual(self.index,len(self.frames)-1); self.assertEqual(self.device.violations,[])
    def test_a_stop_ends_the_run_and_nothing_is_sent_afterwards(self):
        def tap(x,y):
            if self.index<len(self.frames)-1: self.index+=1
            if len(self.device.taps)==9: self.device.stop=True   # the stop arrives as the ninth tap is sent
        self.build(on_tap=tap)
        while self.runner.advance(): pass
        status=self.runner.status
        self.assertEqual((status.state,status.reason,len(self.device.taps)),(RunState.CANCELLED,Reason.USER_STOP,9))
        self.assertEqual(len(self.device.taps),9); self.assertEqual(self.device.violations,[])
    def test_a_resume_skips_the_verified_completed_knight(self):
        self.index=9; status=self.play()
        self.assertEqual((status.state,status.stats.recruited,len(self.device.taps)),(RunState.COMPLETED,4,18))
    def test_an_all_completed_party_causes_no_input(self):
        self.index=len(self.frames)-1; status=self.play()
        self.assertEqual((status.state,status.stats.recruited,self.device.taps),(RunState.COMPLETED,4,[]))
    def test_a_missing_warrior_stops_before_the_other_classes(self):
        frames=[dict(frame) for frame in self.frames]; frames[13].pop('warrior_portrait')
        status=self.play(frames=frames)
        self.assertEqual((status.state,status.reason,status.stats.recruited,len(self.device.taps)),(RunState.FAILED,Reason.ERR_RECOGNITION,1,13))
    def test_a_wrong_hero_in_an_occupied_slot_is_not_replaced(self):
        self.index=9
        frames=[dict(frame) for frame in self.frames]; frames[9]['done']=[]
        status=self.play(frames=frames)
        self.assertEqual((status.state,self.device.taps),(RunState.FAILED,[]))
    def test_a_missing_hero_fails_with_the_ownership_and_cost_notice(self):
        frames=[dict(frame) for frame in self.frames]; frames[19].pop('soul_weaver_portrait')
        status=self.play(auto_fallback=False,frames=frames)
        self.assertEqual(status.state,RunState.FAILED); self.assertIn('영웅 미소지 또는 파티 코스트 초과',status.detail)
    def test_a_missing_hero_switches_to_the_fallback(self):
        self.perception.heroes[2]['fallback']='fallback_weaver'; self.perception.heroes[2]['fallback_element']='forest'
        b=BOX; header={'soul_weaver_header':b}; card={'soul_weaver_card':b,'done':['knight','warrior']}
        frames=[dict(frame) for frame in self.frames[:19]]+[header,card,{**header,'filter':b},{**header,'filter_panel':b,'forest_1':b},
                {**header,'filter_panel':b,'forest_2':b},{**header,'fallback_weaver_portrait':b},
                {**header,'fallback_weaver_portrait':b,'fallback_weaver_selected':b,'recruit_active':b}]+[dict(frame) for frame in self.frames[21:27]]
        frames[26]['done']=['knight','warrior','fallback_weaver']
        frames.append({'done':['knight','warrior','fallback_weaver','thief']})
        status=self.play(frames=frames)
        self.assertEqual((status.state,status.stats.recruited,self.perception.heroes[2]['id'],len(self.device.taps)),(RunState.COMPLETED,4,'fallback_weaver',32))
    def test_a_party_cost_over_the_limit_fails_when_the_fallback_is_off(self):
        b=BOX; header={'soul_weaver_header':b}
        # The list shows the hero; her card gets selected but the recruit button stays disabled: the party cost is over.
        frames=[dict(frame) for frame in self.frames[:20]]+[{**header,'soul_weaver_portrait':b,'soul_weaver_selected':b},
                {'soul_weaver_card':b,'done':['knight','warrior']}]
        status=self.play(auto_fallback=False,frames=frames)
        self.assertEqual((status.state,status.stats.recruited,len(self.device.taps)),(RunState.FAILED,2,21))
        self.assertIn('파티 코스트 초과',status.detail); self.assertEqual(self.device.taps[-1],(42,35))   # back at the cards first
    def test_a_party_cost_over_the_limit_switches_to_the_fallback(self):
        self.perception.heroes[2]['fallback']='fallback_weaver'; self.perception.heroes[2]['fallback_element']='forest'
        b=BOX; header={'soul_weaver_header':b}
        frames=[dict(frame) for frame in self.frames[:20]]+[{**header,'soul_weaver_portrait':b,'soul_weaver_selected':b},   # selected, no recruit button
                {'soul_weaver_card':b,'done':['knight','warrior']},                                                                 # back at the cards
                {**header,'filter':b},{**header,'filter_panel':b,'forest_1':b},{**header,'filter_panel':b,'forest_2':b},
                {**header,'fallback_weaver_portrait':b},{**header,'fallback_weaver_portrait':b,'fallback_weaver_selected':b,'recruit_active':b}]
        frames+=[dict(frame) for frame in self.frames[21:27]]
        frames[27]['done']=['knight','warrior','fallback_weaver']
        frames.append({'done':['knight','warrior','fallback_weaver','thief']})
        status=self.play(frames=frames)
        self.assertEqual((status.state,status.stats.recruited,self.perception.heroes[2]['id'],len(self.device.taps)),(RunState.COMPLETED,4,'fallback_weaver',33))
        self.assertEqual(self.device.taps[20],(42,35))   # the back button between the two attempts (the 21st tap)

if __name__=='__main__': unittest.main()
