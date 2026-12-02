"""The node stage of the exploration (eabmobile.exploration.progression.NodeProgression) and the session's rounds
(eabmobile.exploration.runner.ExplorationRunner), ported from EAB's tests: tests/test_chaos_popup_close.py,
test_chaos_nodes.py, test_chaos_event_flow.py, test_chaos_clear_repeat.py.

EAB's scripted tests drive a Mock observer and replace blocking methods with Mocks. Here the bot is a flow, so a
replaced method is a flow: `later(a, b)` returns a, then b, on successive calls; `flow_of(hook)` calls the hook;
`run_flow` runs a flow to its end and returns what it returned. Standard library only."""
import sys, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'resource-project'/'agent'))
try:
    from eabmobile.errors import EabError, Reason, StopRequested
    from eabmobile.exploration.errors import RecognitionPending, RecognitionTimeout
    from eabmobile.exploration.flow import FlowRunner
    from eabmobile.exploration.progression import NodeProgression
    from eabmobile.exploration.runner import ExplorationRunner
    from eabmobile.exploration.settings import ExplorationSettings
    from eabmobile.journal import Journal
    from eabmobile.machine import RunState
    from eabmobile.ports import Frame
    WHY=None
except ImportError as exc:
    WHY=str(exc)


class FakeClock:
    """Time passes by `step` at every reading and by the length of a sleep."""
    def __init__(self,step=0.001): self.t=1000.0; self.step=step
    def now(self):
        now=self.t; self.t+=self.step; return now
    def sleep(self,seconds): self.t+=seconds

class FakeDevice:
    def __init__(self):
        self.taps=[]; self.on_tap=None; self.stop=False; self.latest=None; self.captures=0; self.violations=[]
    def capture(self):
        self.captures+=1; self.latest=Frame(self.captures,float(self.captures),1280,720,object()); return self.latest
    def tap(self,x,y,frame):
        if self.stop or frame is not self.latest: self.violations.append(('tap',x,y))
        self.taps.append((x,y))
        if self.on_tap: self.on_tap(x,y)
    def swipe(self,*args): raise AssertionError('no swipe expected')
    def stop_requested(self): return self.stop


def run_flow(flow):
    """Run a flow to its end and return what it returned."""
    try:
        while True: next(flow)
    except StopIteration as stop: return stop.value


class later:
    """A flow whose successive calls return the given values (EAB's Mock(side_effect=[...])). `calls` records them."""
    def __init__(self,*values): self.values=list(values); self.calls=[]
    def __call__(self,*args,**kwargs):
        self.calls.append((args,kwargs)); value=self.values.pop(0)
        def flow():
            yield from ()
            return value
        return flow()


def flow_of(hook):
    """A flow that passes its arguments to `hook` and returns None."""
    def flow(*args,**kwargs):
        hook(*args,**kwargs)
        yield from ()
    return flow


def evaluates(screen=None):
    """A wait that returns at once what its predicate says of `screen` (EAB's
    Mock(side_effect=lambda phase, predicate: predicate(None)))."""
    def wait(phase, predicate):
        yield from ()
        return predicate(screen)
    return wait


def returns(value):
    """A flow that does nothing and returns `value` (EAB's Mock(return_value=...))."""
    def flow(*args,**kwargs):
        yield from ()
        return value
    return flow


# EAB NodeFlowTest.setUp's layout, with what the port reads besides.
NODE={'timeout_seconds':.01,'poll_seconds':0,'stable_frames':2,'initial_stall_seconds':4,'battle_stall_seconds':8,
      'battle_timeout_seconds':24,'progress_difference':8,'supported_nodes':['rest','battle'],'recognition_attempts':3,
      'recognition_retry_seconds':0,'story_retry_seconds':3,'event_max_steps':100,'event_same_page_limit':6,
      'event_timeout_seconds':1200,'priority':['rest','battle'],'shop_purchase':{}}
RECRUIT={'timeout_seconds':.01,'poll_seconds':0,'stable_frames':2,'filter_settle_seconds':0,'popup_dismiss_point':(640,590),
         'filter_dismiss_point':(960,590),'back_button_point':(42,35),'hero_list_scroll':{'max_swipes_per_direction':1,'settle_seconds':0}}
PARTY=[{'id':'shadow_rose','name':'그림자 로제'},{'id':'wukong','name':'오공'},{'id':'destina','name':'데스티나'},{'id':'jenua','name':'제뉴아'}]


def make(perception=None, recruit_perception=None, node=NODE, step=0.001, settings=None, overlap=False):
    """A runner with Mock observers (as EAB's scripted tests), its round's flows, the device and the clock."""
    perception=perception or Mock()
    recruit_perception=recruit_perception or Mock()
    recruit_perception.heroes=PARTY
    device, clock = FakeDevice(), FakeClock(step)
    runner=ExplorationRunner(settings or ExplorationSettings(),device,perception,recruit_perception,
                             Journal(Path(tempfile.mkdtemp())/'journal.jsonl'),clock,node_config=dict(node),recruit_config=dict(RECRUIT),
                             overlap=overlap)
    runner._new_round()
    return runner, runner.nodes, device, clock


@unittest.skipUnless(WHY is None,WHY)
class PopupClose(unittest.TestCase):
    """EAB test_chaos_popup_close.py."""
    def setUp(self):
        node=dict(NODE,timeout_seconds=12,recognition_attempts=1)
        self.runner,self.bot,self.device,self.clock=make(node=node,step=.25)
        self.see=self.runner.perception
        self.state={'screen':'rank_result'}; self.bounds=(10,20,30,40)
        self.runner._capture_image=lambda: self.state['screen']
        self.see.classify.side_effect=lambda screen: screen
        self.see.find.side_effect=lambda screen,marker: self.bounds if screen=='rank_result' else None
        self.taps=[]
        self.bot._tap=flow_of(lambda bounds: self.taps.append(bounds))
    def close(self):
        return run_flow(self.bot._dismiss_popup('결과 닫기','rank_result','rank_close',{'rank_result','map','rest'}))
    def test_a_dropped_close_is_retried_and_the_return_verified(self):
        sent=[]
        def tap(bounds):
            self.taps.append(bounds); sent.append(self.clock.t)
            if len(self.taps)==2: self.state['screen']='rest'
        self.bot._tap=flow_of(tap)
        self.assertEqual(self.close(),'rest'); self.assertEqual(self.taps,[self.bounds,self.bounds])
        self.assertGreaterEqual(sent[1]-sent[0],3)
    def test_loading_then_map_does_not_receive_another_click(self):
        def tap(bounds):
            self.taps.append(bounds)
            frames=iter([None,None,'map','map']); self.runner._capture_image=lambda: next(frames)
        self.bot._tap=flow_of(tap)
        self.assertEqual(self.close(),'map'); self.assertEqual(len(self.taps),1)
    def test_an_unknown_screen_times_out_without_replaying_the_close(self):
        def tap(bounds): self.taps.append(bounds); self.state['screen']=None
        self.bot._tap=flow_of(tap)
        with self.assertRaises(RecognitionTimeout): self.close()
        self.assertEqual(len(self.taps),1)
    def test_a_remaining_popup_has_bounded_retries_and_a_specific_reason(self):
        with self.assertRaisesRegex(RecognitionTimeout,'결과창이 남아'): self.close()
        self.assertEqual(len(self.taps),3)
    def test_a_transition_just_before_the_retry_prevents_the_click(self):
        real=self.bot._wait
        def wait_then_transition(phase,predicate):
            value=yield from real(phase,predicate)
            if value[0]=='retry': self.state['screen']='map'
            return value
        self.bot._wait=wait_then_transition
        self.assertEqual(self.close(),'map'); self.assertEqual(len(self.taps),1)
    def test_changed_close_coordinates_are_look_at_again(self):
        real=self.bot._wait; new=(50,60,30,40); state=self.state
        def wait_then_move(phase,predicate):
            value=yield from real(phase,predicate)
            if value[0]=='retry': self.bounds=new
            return value
        self.bot._wait=wait_then_move
        def tap(bounds):
            self.taps.append(bounds)
            if len(self.taps)==2: state['screen']='map'
        self.bot._tap=flow_of(tap)
        self.assertEqual(self.close(),'map'); self.assertEqual(self.taps,[(10,20,30,40),new])
    def test_loot_and_levelup_popups_recover_a_dropped_input_too(self):
        for state,marker in (('event_loot_popup','event_loot_close'),('levelup','level_close')):
            with self.subTest(state=state):
                self.state['screen']=state; self.taps.clear()
                self.see.find.side_effect=lambda screen,name: self.bounds if screen==state and name==marker else None
                def tap(bounds):
                    self.taps.append(bounds)
                    if len(self.taps)==2: self.state['screen']='map'
                self.bot._tap=flow_of(tap)
                self.assertEqual(run_flow(self.bot._dismiss_popup('닫기',state,marker,{'map'})),'map')
                self.assertEqual(len(self.taps),2)
    def test_repeated_changes_before_the_retry_are_bounded_without_clicks(self):
        real=self.bot._wait; candidates=[]
        def wait_then_move(phase,predicate):
            value=yield from real(phase,predicate)
            if value[0]=='retry':
                candidates.append(value); x,y,w,h=self.bounds; self.bounds=(x+1,y,w,h)
            return value
        self.bot._wait=wait_then_move
        with self.assertRaises(RecognitionTimeout): self.close()
        self.assertEqual((len(candidates),len(self.taps)),(3,1))
    def test_a_missing_close_control_does_not_authorize_a_retry(self):
        def tap(bounds):
            self.taps.append(bounds); self.see.find.side_effect=None; self.see.find.return_value=None
        self.bot._tap=flow_of(tap)
        with self.assertRaises(RecognitionTimeout): self.close()
        self.assertEqual(len(self.taps),1)

@unittest.skipUnless(WHY is None,WHY)
class RankTarget(unittest.TestCase):
    """EAB test_chaos_nodes.py: the rank priority and an unreadable rank."""
    def setUp(self):
        self.runner,self.bot,self.device,self.clock=make(); self.see=self.runner.perception
        self.see.classify.return_value='rank_menu'; self.see.forbidden.return_value=[]; self.see.find.return_value=(1,2,3,4)
        self.bot.rank_priority=['wukong','jenua']
    def test_an_unreadable_rank_counts_as_max_only_when_a_lower_hero_is_below_five(self):
        self.see.rank.side_effect=[5,2]; self.assertEqual(self.bot.rank_target(None),('jenua',2,1,2,3,4))
        self.see.rank.side_effect=[None]
        with self.assertRaisesRegex(RecognitionPending,'오공'): self.bot.rank_target(None)   # pending: a fresh frame may read it
        self.see.rank.side_effect=[5,5]
        with self.assertRaisesRegex(EabError,'제뉴아'): self.bot.rank_target(None)
    def test_the_priority_order_is_the_list(self):
        self.bot.rank_priority=['jenua','shadow_rose']; self.see.rank.side_effect=[3]
        self.assertEqual(self.bot.rank_target(None),('jenua',3,1,2,3,4))
    def test_maxed_heroes_are_skipped(self):
        self.bot.rank_priority=['wukong','jenua','shadow_rose']; self.see.rank.side_effect=[5,5,2]
        self.assertEqual(self.bot.rank_target(None),('shadow_rose',2,1,2,3,4))
    def test_an_unreadable_first_hero_falls_through_to_a_ranked_one(self):
        self.see.rank.side_effect=[None,2,2]
        self.assertEqual(self.bot.rank_target(None),('jenua',2,1,2,3,4))
    def test_the_default_priority_is_the_gui_s(self):
        self.assertEqual(ExplorationSettings().rank_priority(),['wukong','savior_adin','shadow_rose'])

@unittest.skipUnless(WHY is None,WHY)
class NodeRules(unittest.TestCase):
    """EAB test_chaos_nodes.py: guarded taps, unsupported nodes, battle, stop, shop, loot, state."""
    def setUp(self):
        self.runner,self.bot,self.device,self.clock=make(); self.see=self.runner.perception
    def test_a_frame_change_right_before_the_click_prevents_it(self):
        self.bot._wait=lambda phase,predicate: later((1,2,3,4))(); self.runner._capture_image=lambda: None   # always the same box
        self.see.classify.return_value='story_confirm'; self.see.forbidden.return_value=[]; self.see.find.return_value=(8,9,3,4)
        with self.assertRaisesRegex(RecognitionTimeout,'변경'): run_flow(self.bot._guarded_tap('test','story_confirm','story_confirm'))
        self.assertEqual(self.device.taps,[])
    def test_an_unsupported_node_stops_before_entering(self):
        self.bot._wait=later(('supply',10,20,30,40))
        self.assertIs(run_flow(self.bot.select_node()),False)
        self.assertEqual(self.bot.status,'stopped'); self.assertIn('보급 노드 내부 규칙 미구현',self.bot.reason)
        self.assertEqual(self.device.taps,[])
    def battle(self, progress=False, verified=False):
        """EAB battle_clock: a capture advances the clock by 2 and returns the time; the screen is that time."""
        clock=[0]
        def capture():
            clock[0]+=2; return clock[0]
        self.runner._capture_image=capture; self.runner.clock.now=lambda: clock[0]
        # EAB's stop_event.wait advances this clock by the seconds slept: so does sleep here.
        self.runner._sleep=lambda seconds: clock.__setitem__(0,clock[0]+seconds)
        self.bot.classify=lambda screen: 'victory' if progress and screen>=16 else 'battle'
        self.see.progress_signature=lambda screen: Sig(screen*20 if progress else 0.0)
        self.see.find.return_value=None
        self.bot._guarded_tap=Mock(side_effect=returns(None))
        self.bot.auto_verified=verified
        return clock
    def test_a_stall_switches_auto_on_once_and_never_again(self):
        # v0.2.23: when auto_controls never appears (dropped auto tap), auto may be retried up to 3 taps in all;
        # once auto_controls is visible on the portraits, auto is never tapped again (test_untaken_taps.AutoInBattle).
        self.battle()
        with self.assertRaisesRegex(EabError,'다시 누르지'): run_flow(self.bot.battle())
        self.assertEqual(self.bot._guarded_tap.call_count,3)
    def test_a_running_battle_is_never_touched(self):
        self.battle(progress=True)
        run_flow(self.bot.battle())
        self.bot._guarded_tap.assert_not_called(); self.assertTrue(self.bot.auto_verified); self.assertTrue(self.runner.status.stats.auto_verified)
    def test_previously_verified_auto_is_not_switched_on_again(self):
        self.battle(verified=True)
        with self.assertRaises(EabError): run_flow(self.bot.battle())
        self.bot._guarded_tap.assert_not_called()
    def test_a_stop_before_any_input(self):
        self.device.stop=True
        with self.assertRaises(StopRequested): run_flow(self.bot.run())
        self.assertEqual(self.device.taps,[])
    def test_the_shop_only_exits_when_buying_is_off(self):
        self.bot.buy_investment=False
        self.runner._capture_image=lambda: object(); self.bot.classify=lambda screen: 'shop'
        self.bot.purchase_future_investment=Mock(side_effect=returns(None))
        self.bot._guarded_tap=Mock(side_effect=returns(None)); self.bot._state=Mock(side_effect=returns('map'))
        run_flow(self.bot.shop())
        self.bot._guarded_tap.assert_called_once_with('상점 나가기','shop','shop_exit',exiting=True)
        self.bot.purchase_future_investment.assert_not_called(); self.assertEqual(self.runner.status.stats.nodes,1)
    def test_a_state_wait_never_blind_clicks_a_button_that_vanished(self):
        self.runner._capture_image=lambda: object()
        self.see.classify=Mock(side_effect=[None,None,'supply','supply'])
        self.assertEqual(run_flow(self.bot._state('test',{'supply'})),'supply')
        self.assertEqual(self.device.taps,[])
    def test_loot_confirmation_taps_the_claim_button_once(self):
        target=(195,96,250,425); self.see=self.see
        self.see.classify.return_value='loot'; self.see.loot_choices.return_value=[target]; self.see.selected_loot.return_value=target
        self.see.find.return_value=(592,646,102,29)
        self.runner._capture_image=lambda: None
        self.bot.classify=lambda screen: 'supply'   # the bot-level classification after the claim
        self.bot._wait=evaluates()
        self.assertEqual(run_flow(self.bot.loot()),'supply')
        self.assertEqual(self.device.taps,[(643,660)])   # the claim button once; the card was already the selected one
    def test_a_selected_card_that_turns_forbidden_is_not_claimed(self):
        target=(195,96,250,425)
        self.see.classify.return_value='loot'; self.see.selected_loot.return_value=target; self.see.find.return_value=(592,646,102,29)
        self.runner._capture_image=lambda: None
        self.bot._wait=evaluates()
        self.see.loot_choices.side_effect=[[target],[target],[]]
        with self.assertRaisesRegex(EabError,'금지'): run_flow(self.bot.loot())
        self.assertEqual(self.device.taps,[])

class Sig(float):
    """EAB's progress_signature arrays, as a number: the mean absolute difference is the difference."""
    def __sub__(self,other): return Sig(float(self)-float(other))
    def __abs__(self): return Sig(abs(float(self)))
    def mean(self): return self

@unittest.skipUnless(WHY is None,WHY)
class EventFlow(unittest.TestCase):
    """EAB test_chaos_event_flow.py."""
    def setUp(self):
        self.runner,self.bot,self.device,self.clock=make(node=dict(NODE,event_same_page_limit=3)); self.see=self.runner.perception
        self.runner.status.stats.nodes=4
        self.runner._capture_image=lambda: object()
        self.see.event_signature.return_value='stable'
        self.bot.dispatch_event_screen=Mock(side_effect=returns(None))
    def test_a_battle_that_returns_to_the_choices_completes_the_event_once(self):
        for choice in ('event','unknown_event'):
            with self.subTest(choice=choice):
                self.bot.dispatch_event_screen.reset_mock(); self.runner.status.stats.nodes=4
                self.bot._state=later('battle',choice,'map'); self.bot.classify=Mock(side_effect=['battle',choice])
                self.assertEqual(run_flow(self.bot.event_flow()),'map')
                self.assertEqual([call.args[0] for call in self.bot.dispatch_event_screen.call_args_list],['battle',choice])
                self.assertEqual(self.runner.status.stats.nodes,5); self.assertFalse(self.bot.event_context)
                self.assertEqual(self.device.taps,[])
    def test_any_reward_and_dialogue_combination_returns_once_to_the_map(self):
        kinds=('loot','recruit_reward','rank_reward','event_loot_consume','event_loot_popup','rank_result','levelup','victory')
        for first in kinds:
            for second in kinds:
                with self.subTest(first=first,second=second):
                    steps=['unknown_event_result','unknown_event_result','event',first,'event_result',second,'unknown_event','map']
                    self.runner.status.stats.nodes=4; self.bot.dispatch_event_screen.reset_mock()
                    self.bot._state=later(*steps)
                    self.assertEqual(run_flow(self.bot.event_flow()),'map')
                    self.assertEqual(self.runner.status.stats.nodes,5); self.assertFalse(self.bot.event_context)
                    self.assertEqual([call.args[0] for call in self.bot.dispatch_event_screen.call_args_list],steps[:-1])
    def test_the_same_page_in_a_loop_stops_before_another_input(self):
        self.bot._state=later(*(['event_result']*10))
        with self.assertRaisesRegex(RecognitionTimeout,'동일 이벤트'): run_flow(self.bot.event_flow())
        self.assertEqual(self.bot.dispatch_event_screen.call_count,3); self.assertEqual(self.runner.status.stats.nodes,4)
    def test_different_pages_are_not_a_loop(self):
        self.bot._state=later(*(['event_result']*12+['map'])); self.see.event_signature.side_effect=[str(i) for i in range(12)]
        self.assertEqual(run_flow(self.bot.event_flow()),'map')
    def test_terminals_do_not_complete_the_node(self):
        for terminal in ('defeat','expedition_summary','exploration_entry'):
            self.bot._state=later('event',terminal)
            self.assertEqual(run_flow(self.bot.event_flow()),terminal); self.assertEqual(self.runner.status.stats.nodes,4)
        self.bot._state=Mock(side_effect=RecognitionTimeout('unknown')); self.bot.dispatch_event_screen.reset_mock()
        with self.assertRaises(RecognitionTimeout): run_flow(self.bot.event_flow())
        self.bot.dispatch_event_screen.assert_not_called()
    def test_a_skipped_story_can_lead_straight_to_a_reward_without_a_confirmation(self):
        self.bot.event_context=True; self.bot._dismiss_popup=Mock(side_effect=returns('rank_reward'))
        self.assertEqual(run_flow(self.bot.story('story')),'rank_reward')
        self.bot._dismiss_popup.assert_called_once()
        self.assertIn('rank_reward',self.bot._dismiss_popup.call_args_list[0].args[3]); self.assertFalse(self.bot._story_skip_confirmation_pending)
    def test_a_skipped_story_never_confirms_without_the_bot_s_own_skip(self):
        with self.assertRaisesRegex(RecognitionTimeout,'스킵 입력 이력이 없어'): run_flow(self.bot.story('story_confirm'))
        self.assertEqual(self.device.taps,[])
    def test_a_resumed_battle_leaves_its_reward_popup_to_the_common_dispatch(self):
        for reward in ('rank_result','event_loot_popup'):
            with self.subTest(reward=reward):
                self.bot.event_context=False; self.see.find.return_value=None; self.bot._guarded_tap=Mock(side_effect=returns(None))
                self.bot._state=Mock(side_effect=returns(reward)); self.runner.status.stats.nodes=0
                self.assertEqual(run_flow(self.bot.victory()),reward)
                self.bot._guarded_tap.assert_called_once_with('계속 탐사하기','victory','continue',exiting=True,
                                                               defer_markers=('loot_reward','battle_rank_reward','battle_unresolved_reward'))
                self.assertEqual(self.bot._state.call_count,1); self.assertEqual(self.runner.status.stats.nodes,0)
    def test_a_rankup_accepts_the_battle_completion_without_closing_a_popup(self):
        target=('any_hero',2,10,20,30,40); button=(100,200,30,40)
        self.bot._wait=later(target,button); self.bot.rank_target=lambda screen: target
        self.runner._capture_image=lambda: object()
        self.see.classify.return_value='rank_menu'; self.see.forbidden.return_value=[]; self.see.find.return_value=button
        self.see.rank_hero_selected.return_value=True
        self.bot._state=Mock(side_effect=returns('battle_rank_complete')); self.bot._dismiss_popup=Mock()
        self.assertEqual(run_flow(self.bot.rankup()),'battle_rank_complete')
        self.assertIn('battle_rank_complete',self.bot._state.call_args_list[0].args[1]); self.bot._dismiss_popup.assert_not_called()

@unittest.skipUnless(WHY is None,WHY)
class Rounds(unittest.TestCase):
    """EAB test_chaos_clear_repeat.py and the facade tests of test_chaos_nodes.py."""
    def setUp(self):
        self.runner,self.bot,self.device,self.clock=make()
    def test_rounds_repeat_until_the_target_clears_with_failures_in_between(self):
        runner,bot,device,clock=make(settings=ExplorationSettings(target_clears=5))
        runner._stages=later(*(['round_cleared']*3+['round_failed']+['round_cleared']*2))
        runner.status.state=RunState.RUNNING
        self.assertEqual(run_flow(runner._run()),None)
        stats=runner.status.stats
        self.assertEqual((stats.clears,stats.failed_rounds,stats.attempt,len(runner._stages.calls)),(5,1,6,6))
        self.assertIsNot(bot,runner.nodes); self.assertEqual(runner.nodes.status,'running')
    def test_a_stop_with_a_failed_round_prevents_the_next_attempt(self):
        def stop_after(stage):
            self.device.stop=True
            return stage
        self.runner._stages=Mock(side_effect=lambda *args: (setattr(self.device,'stop',True), later('round_failed')())[1])
        self.runner.status.state=RunState.RUNNING
        with self.assertRaises(StopRequested): run_flow(self.runner._run())
        self.assertEqual((self.runner.status.stats.attempt,self.runner._stages.call_count),(1,1))
    def test_a_round_that_stopped_names_its_reason(self):
        self.runner._stages=later('stopped'); self.runner.nodes.reason='초기 화면 복귀 — 최종 클리어 정산 미확인'
        self.runner.status.state=RunState.RUNNING
        with self.assertRaisesRegex(EabError,'초기 화면 복귀'): run_flow(self.runner._run())
    def test_the_session_runs_recruitment_before_the_entry(self):
        see=self.runner.perception; party=self.runner.recruit_perception
        see.classify.return_value=None; party.completed.return_value=True; see.find.return_value=(10,20,30,40)
        self.runner.recruit.run=Mock(side_effect=returns(None))
        self.runner.nodes.run=Mock(side_effect=returns('stopped')); self.runner.nodes.reason='unsupported'
        self.runner.status.state=RunState.RUNNING
        with self.assertRaisesRegex(EabError,'unsupported'): run_flow(self.runner._run())
        self.runner.recruit.run.assert_called_once_with()
        self.assertEqual(self.device.taps,[(25,40)])   # the centre of the Enter box (10, 20, 30, 40)
        self.runner.nodes.run.assert_called_once_with()
    def test_started_off_the_exploration_s_screens_nothing_is_tapped_and_the_run_says_what_to_open(self):
        """v0.2.13: the way in from the lobby is gone (its road proved more winding than modelled); as in EAB, the
        player opens the start screen. On any other screen the run waits for an exploration screen as it always did,
        taps nothing, and ends with a message that names the screen to open."""
        runner,bot,device,clock=make(); see,party=runner.perception,runner.recruit_perception
        see.classify.return_value=None; see.noncombat_kind.return_value=None
        party.heroes=[]; party.completed.return_value=False; party.find.return_value=None
        party.theme.observe.return_value=SimpleNamespace(state='unknown',bounds=None)
        runner.status.state=RunState.RUNNING
        with self.assertRaises(EabError) as raised: run_flow(runner._run())
        self.assertEqual(raised.exception.reason,Reason.ERR_RECOGNITION)
        self.assertIn('탐사 시작 화면',str(raised.exception))
        self.assertEqual(device.taps,[])   # (a swipe would raise in this device)
    def test_nothing_is_entered_after_a_failed_recruitment(self):
        see=self.runner.perception
        see.classify.return_value=None
        self.runner.recruit.run=Mock(side_effect=EabError(Reason.ERR_RECOGNITION,'missing hero'))
        self.runner.nodes.run=Mock(side_effect=returns('round_cleared')); self.runner.status.state=RunState.RUNNING
        with self.assertRaisesRegex(EabError,'missing hero'): run_flow(self.runner._run())
        self.assertEqual(self.device.taps,[]); self.runner.nodes.run.assert_not_called()
    def test_a_map_with_three_heroes_resumes_the_nodes_without_recruitment(self):
        """EAB test_three_hero_map_resume_does_not_restart_recruitment."""
        see=self.runner.perception
        see.classify.return_value='map'
        self.runner.recruit.run=Mock(side_effect=returns(None)); self.runner.nodes.run=Mock(side_effect=returns('stopped'))
        self.runner.status.state=RunState.RUNNING
        with self.assertRaises(EabError): run_flow(self.runner._run())
        self.runner.recruit.run.assert_not_called(); self.runner.nodes.run.assert_called_once_with()
    def test_slices_drive_the_whole_session(self):
        self.runner._stages=later('round_cleared')
        self.runner.settings=ExplorationSettings(target_clears=1)
        while self.runner.advance(): pass
        status=self.runner.status
        self.assertEqual((status.state,status.reason,status.stats.clears),(RunState.COMPLETED,Reason.TARGET_REACHED,1))

if __name__=='__main__': unittest.main()

A=(78,556,362,131); B=(458,556,362,131)

def page(signature,cards=(A,B),available=None,state='unknown_event'):
    """EAB's event page: what the observer reads from it (tests/test_chaos_event_choice_retry.py)."""
    return {'signature':signature,'cards':cards,'available':cards if available is None else available,'state':state}


@unittest.skipUnless(WHY is None,WHY)
class EventChoice(unittest.TestCase):
    """EAB test_chaos_event_choice_retry.py: a random choice, confirmed on a second look, re-chosen when the page moves."""
    def setUp(self):
        node=dict(NODE,timeout_seconds=1)
        self.runner,self.bot,self.device,self.clock=make(node=node,step=.25); self.see=self.runner.perception
        self.see.event_cards.side_effect=lambda s: s['cards']
        self.see.available_event_cards.side_effect=lambda s,cards: s['available']
        self.see.event_signature.side_effect=lambda s: s['signature']
        self.bot.classify=lambda s: s['state']
        self.bot.event_transition=Mock(side_effect=returns('map'))
        self.choose=Mock(side_effect=lambda cards: cards[0])
        self.bot.rng=SimpleNamespace(choice=self.choose)
        self.runner._sleep=Mock()
        self.frames=None
        self.runner._capture_image=lambda: self.frames.pop(0) if self.frames else None
    def play(self,frames):
        self.frames=list(frames)
        return run_flow(self.bot.unknown_event())
    def test_a_changed_page_drops_the_old_candidate_and_looks_twice_again(self):
        old,new=page('before',cards=(A,)),page('after',cards=(B,))
        # A stable wait, a look, a final check; the changed final check is not clicked.
        self.assertEqual(self.play([old,old,old,new,new,new,new,new]),'map')
        self.assertEqual([call.args[0] for call in self.choose.call_args_list],[[A],[B]])
        self.assertEqual(self.device.taps,[(639,621)])   # B, once
        self.bot.event_transition.assert_called_once_with('after',choice_warning=True)
        self.assertEqual(self.runner._sleep.call_args_list.count(call(1)),1)   # one second between the two attempts
    def test_a_change_during_the_look_restarts_before_the_random_choice(self):
        old,new=page('before',cards=(A,)),page('after',cards=(B,))
        self.play([old,old,new,new,new,new,new])
        self.choose.assert_called_once_with([B]); self.assertEqual(self.device.taps,[(639,621)])
    def test_a_newly_forbidden_or_disabled_candidate_is_chosen_again(self):
        old,restricted=page('same'),page('same',available=(B,))
        self.play([old,old,old,restricted,restricted,restricted,restricted,restricted])
        self.assertEqual([call.args[0] for call in self.choose.call_args_list],[[A,B],[B]])
        self.assertEqual(self.see.available_event_cards.call_count,4); self.assertEqual(self.device.taps,[(639,621)])
    def test_rejected_choices_stay_excluded_after_a_retry(self):
        self.bot.rejected_event_choices.add(A)
        self.play([page('before'),page('before'),page('before'),page('after'),page('after'),page('after'),page('after'),page('after')])
        self.assertEqual([call.args[0] for call in self.choose.call_args_list],[[B],[B]]); self.assertEqual(self.device.taps,[(639,621)])
    def test_a_followup_during_the_retry_returns_without_a_stale_click(self):
        self.bot.accept_event_page=Mock()
        followup=page('map',cards=(),state='map')
        self.assertEqual(self.play([page('before'),page('before'),page('before'),page('after'),followup,followup]),'map')
        self.choose.assert_called_once(); self.assertEqual(self.device.taps,[]); self.bot.accept_event_page.assert_called_once_with('map')
    def test_a_stop_during_the_retry_delay_sends_no_click(self):
        def stop(seconds):
            if seconds==1: raise StopRequested()
        self.runner._sleep.side_effect=stop
        with self.assertRaises(StopRequested): self.play([page('before'),page('before'),page('before'),page('after')])
        self.assertEqual(self.device.taps,[])
    def test_an_unchanged_page_needs_a_single_click_and_no_retry_delay(self):
        self.play([page('stable')]*4)
        self.choose.assert_called_once_with([A,B]); self.assertEqual(self.device.taps,[(259,621)])   # A
        self.assertNotIn(call(1),self.runner._sleep.call_args_list)
