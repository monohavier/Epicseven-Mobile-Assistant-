"""The exploration's waits (v0.2.9) and what the device's timing leaves in the log.

The rules of recognition are EAB's and do not change here: what is seen counts once it is the same on two frames
`poll_seconds` apart. What changes is where the time goes: after an input the screen is looked at after 0.3 s
(EAB: 0.5 s in the node stage) and, while nothing is there yet, every 0.2 s (EAB: 0.5); the recruitment's element
filter is waited for to open (EAB slept one second and read the menu once). And the log says where a node's time
went, so that a device can show whether its reading or its waiting is what is slow."""
import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'resource-project'/'agent'))
try:
    from test_node_flow import NODE, Sig, later, make, run_flow
    from eabmobile.ports import Frame
    from test_recruitment_flow import scripted
    from eabmobile.errors import EabError
    from eabmobile.exploration.errors import RecognitionPending, RecognitionTimeout
    from eabmobile.exploration.settings import ExplorationSettings
    from eabmobile.machine import RunState
    WHY=None
except ImportError as exc:
    WHY=str(exc)


def recording(runner):
    """Every sleep the runner makes, in order."""
    sleeps=[]; real=runner._sleep
    def sleeping(seconds): sleeps.append(seconds); real(seconds)
    runner._sleep=sleeping
    return sleeps


@unittest.skipUnless(WHY is None,WHY)
class WaitTiming(unittest.TestCase):
    def rig(self,poll=0.5):
        self.runner,self.bot,self.device,self.clock=make(node=dict(NODE,poll_seconds=poll,timeout_seconds=30),step=0)
        self.sleeps=recording(self.runner)

    def test_a_screen_that_is_not_there_yet_is_looked_at_again_soon_and_a_value_still_needs_eab_s_two_frames(self):
        """Nothing seen yet: the next look comes 0.2 s later (EAB: poll_seconds). A value seen: the look that confirms
        it comes poll_seconds later, exactly as in EAB."""
        self.rig(); looks=iter([None,None,None,'a','a'])
        self.runner._capture_image=lambda: next(looks)
        config=self.bot.config
        value=run_flow(self.runner._wait('단계',lambda screen: (screen,) if screen else None,config))
        self.assertEqual(value,('a',)); self.assertEqual(self.sleeps,[0.2,0.2,0.2,0.5])

    def test_an_observation_that_is_not_settled_is_looked_at_again_at_eab_s_pace(self):
        """A rank digit that cannot be read yet is the screen being slow to show it, not absent (and a line is written
        a look): EAB's poll stays."""
        self.rig(); calls=[]
        def capture():
            calls.append(1)
            if len(calls)<3: raise RecognitionPending('랭크를 확실하게 읽지 못했습니다')
            return 'a'
        self.runner._capture_image=capture
        run_flow(self.runner._wait('단계',lambda screen: (screen,),self.bot.config))
        self.assertEqual(self.sleeps,[0.5,0.5,0.5])

    def test_after_an_input_the_screen_is_looked_at_after_three_tenths(self):
        """EAB waited poll_seconds after every tap (0.5 s in the node stage). What the tap brings is looked for until
        it is there anyway; the settle is the shop's 0.3 s (v0.2.2), never longer than poll_seconds."""
        self.rig(); self.device.on_tap=lambda x,y: None
        run_flow(self.runner._tap((100,100,20,20),self.bot.config)); self.assertEqual(self.sleeps,[0.3])
        self.rig(poll=0.2); self.device.on_tap=lambda x,y: None
        run_flow(self.runner._tap((100,100,20,20),self.bot.config)); self.assertEqual(self.sleeps,[0.2])


@unittest.skipUnless(WHY is None,WHY)
class FilterTiming(unittest.TestCase):
    """EAB _configure_element_filter slept `filter_settle_seconds` (one second) after a tap and then read the state."""
    def setUp(self):
        self.state={'screen':None}; self.taps=[]; self.due=[None]
        config={'timeout_seconds':15,'poll_seconds':.3,'stable_frames':2,'filter_settle_seconds':1}
        self.runner,self.bot,self.device,self.clock=scripted(config,lambda: self.screen())
        self.filter=(740,20,40,30); self.element=(780,120,30,36)
        self.closed={'knight_header':self.filter,'filter':self.filter}
        self.plain={'filter_panel':self.filter,'dark_1':self.element}; self.selected={'filter_panel':self.filter,'dark_2':self.element}
        self.state['screen']=self.closed
        def tap(x,y):
            self.taps.append((self.clock.now(),(x,y)))
            if (x,y)==(760,35): self.due[0]=self.clock.now()+0.8   # the menu takes 0.8 s to open
            else: self.state['screen']=self.selected
        self.device.on_tap=tap
        self.sleeps=recording(self.runner)
    def screen(self):
        if self.due[0] is not None and self.clock.now()>=self.due[0]: self.state['screen']=self.plain; self.due[0]=None
        return self.state['screen']
    def test_the_filter_is_waited_for_to_open_rather_than_slept_for(self):
        """A device that needs 0.8 s for the menu: no "변화 없음" warning, no attempt spent, the element tapped about
        1.25 s after the filter (EAB: the second of three attempts would have been spent, at 2.2 s; the wait for the
        element's state began right after the one for the menu and used its looks, v0.2.12)."""
        with self.assertNoLogs('eabmobile.exploration',level='WARNING'): run_flow(self.bot.configure_element_filter())
        self.assertEqual([point for _,point in self.taps],[(760,35),(795,138)])
        (opened,_),(chosen,_)=self.taps
        self.assertAlmostEqual(chosen-opened,1.25,delta=0.1)
    def test_a_filter_that_never_opens_is_still_given_up_with_eab_s_warning_and_attempts(self):
        self.device.on_tap=lambda x,y: self.taps.append((self.clock.now(),(x,y)))
        with self.assertLogs('eabmobile.exploration',level='WARNING') as logged:
            with self.assertRaisesRegex(RecognitionTimeout,'3회'): run_flow(self.bot.configure_element_filter())
        self.assertEqual([point for _,point in self.taps],[(760,35)]*3)
        self.assertEqual(len([line for line in logged.output if '변화 없음' in line]),3)


@unittest.skipUnless(WHY is None,WHY)
class ReusingLooks(unittest.TestCase):
    """v0.2.12. A wait that begins right after another ended, with no input in between, looks at the screen the
    other had just seen the same on two frames `poll_seconds` apart. It judges those two looks with its own
    predicate and takes one fresh look, instead of two new looks `poll_seconds` apart: three looks where EAB's
    rule asks for two, and half a second less (on the user's device a node waited 11-13 s, half of it in such waits)."""

    def rig(self, images, poll=0.5):
        self.runner,self.bot,self.device,self.clock=make(node=dict(NODE,poll_seconds=poll,timeout_seconds=30),step=0)
        self.sleeps=recording(self.runner); source=iter(images); real=self.device.capture
        def capture():
            frame=real(); return Frame(frame.seq,frame.captured_at,frame.width,frame.height,next(source))
        self.device.capture=capture

    def key(self, screen):
        return (screen,) if screen and screen != 'x' else None

    def test_a_wait_right_after_another_reuses_the_two_looks_already_made(self):
        self.rig(['x','a','a','a'])
        self.assertEqual(run_flow(self.runner._wait('첫 확인',self.key,self.bot.config)),('a',))
        self.assertEqual(self.sleeps,[0.2,0.5])   # nothing yet, then the confirming look
        self.assertEqual(run_flow(self.runner._wait('바로 뒤의 확인',lambda screen:(screen,'b') if screen=='a' else None,self.bot.config)),('a','b'))
        self.assertEqual(self.sleeps,[0.2,0.5])   # the second wait slept nothing
        self.assertEqual(self.device.captures,4)   # three looks, then one
        self.assertEqual(self.runner.reused,1)

    def test_the_wait_after_a_reused_one_reuses_them_too(self):
        """Three looks are kept, so there is a pair `poll_seconds` apart to judge for as long as nothing is input."""
        self.rig(['a','a','a','a'])
        for phase in ('1','2','3'): run_flow(self.runner._wait(phase,self.key,self.bot.config))
        self.assertEqual((self.sleeps,self.device.captures,self.runner.reused),([0.5],4,2))

    def test_after_an_input_nothing_is_reused(self):
        self.rig(['a','a','b','b'])
        run_flow(self.runner._wait('1',self.key,self.bot.config)); self.device.on_tap=lambda x,y: None
        run_flow(self.runner._tap((100,100,20,20),self.bot.config))
        run_flow(self.runner._wait('2',self.key,self.bot.config))
        self.assertEqual((self.sleeps,self.device.captures,self.runner.reused),([0.5,0.3,0.5],4,0))

    def test_nothing_is_reused_once_something_was_slept_after_the_last_look(self):
        """Time is counted by sleeps only: a handler that waited (EAB's fixed sleeps, a retry) looked at nothing meanwhile."""
        self.rig(['a','a','a','a'])
        run_flow(self.runner._wait('1',self.key,self.bot.config)); self.runner._sleep(1.0)
        run_flow(self.runner._wait('2',self.key,self.bot.config))
        self.assertEqual((self.sleeps,self.runner.reused),([0.5,1.0,0.5],0))

    def test_two_old_looks_that_disagree_under_the_new_predicate_are_a_wobble_and_are_not_used(self):
        self.rig(['a1','a2','a3','a3'])
        same=lambda screen: ('a',) if screen.startswith('a') else None
        exact=lambda screen: (screen,) if screen.startswith('a') else None
        run_flow(self.runner._wait('첫 확인',same,self.bot.config))
        self.assertEqual(run_flow(self.runner._wait('둘째 확인 (1/3)',exact,self.bot.config)),('a3',))
        self.assertEqual(self.sleeps,[0.5,0.5])   # looked twice itself, poll apart
        self.assertEqual((self.runner.reused,self.runner.wobbles,self.runner.wobble_phases),(0,1,{'둘째 확인':1}))

    def test_an_old_look_that_cannot_be_judged_yet_is_left_alone(self):
        self.rig(['a','a','a','a','a'])
        run_flow(self.runner._wait('1',self.key,self.bot.config)); calls=[]
        def hard(screen):
            calls.append(screen)
            if len(calls)<=2: raise RecognitionPending('랭크를 확실하게 읽지 못했습니다')   # the old look, then its own first
            return ('a',)
        run_flow(self.runner._wait('2',hard,self.bot.config))
        self.assertEqual((self.sleeps,self.device.captures,self.runner.reused,self.runner.wobbles),([0.5,0.5,0.5],5,0,0))

    def test_reuse_stops_when_judging_one_look_costs_as_much_as_the_poll(self):
        """On a device where judging one look takes as long as the poll a reuse would save, it saves nothing: the
        first try measures one look, and from then on (until the next node) the screen is looked at as before."""
        self.rig(['a']*8)
        def slow(screen): self.clock.t+=1.0; return ('a',)
        run_flow(self.runner._wait('1',self.key,self.bot.config))
        run_flow(self.runner._wait('2',slow,self.bot.config)); run_flow(self.runner._wait('3',slow,self.bot.config))
        self.assertEqual((self.sleeps,self.device.captures,self.runner.reused),([0.5,0.5,0.5],6,0))
        self.assertFalse(self.runner._reuse_worth)

    def test_the_node_line_names_the_phases_that_wobbled_and_counts_the_reused_waits(self):
        runner,bot,device,clock=make(node=dict(NODE,poll_seconds=.5,timeout_seconds=30),step=0)
        runner.account(reset=True)
        for phase in ('탐사 화면 확인 (1/3)','전투 시작','탐사 화면 확인 (2/3)'): runner._wobble(phase)
        runner.reused=3
        line=runner.account()
        self.assertTrue(line.endswith('흔들림 3회(탐사 화면 확인 2, 전투 시작 1)'),line)
        self.assertIn('화면 읽기 0회(판단 0.0초, 재사용 3, 기억 0회)',line)
    def test_the_node_line_counts_the_lookups_the_perception_answered_from_memory(self):
        """v0.2.15: the observer remembers what a region showed; the line says how many of its answers since the
        account opened came from that. An observer without the count (the recruitment's) says zero."""
        runner,bot,device,clock=make(node=dict(NODE,poll_seconds=.5,timeout_seconds=30),step=0)
        runner.account(reset=True); runner.perception.remembered=40
        self.assertIn('재사용 0, 기억 40회',runner.account(reset=True))
        runner.perception.remembered+=7
        self.assertIn('화면 읽기 0회(판단 0.0초, 재사용 0, 기억 7회)',runner.account())


@unittest.skipUnless(WHY is None,WHY)
class OverlappingTheWait(unittest.TestCase):
    """v0.2.18, the script 차원탐사v2. A runner made with overlap=True counts the time spent judging a look towards the
    wait that follows it: the look that confirms a value comes `poll_seconds` after the first look was taken, not
    after it was judged, and while nothing is seen the next look comes `idle_seconds` after the last one. What counts
    as seen is EAB's rule still — the same value on two frames at least `poll_seconds` apart — and two waits in a
    row still share their looks. A runner made without it sleeps as before (the classes above)."""

    def rig(self, images, cost, every=False):
        """Judging a look takes `cost` seconds — for every look, or only for one that sees something."""
        self.runner,self.bot,self.device,self.clock=make(node=dict(NODE,poll_seconds=.5,timeout_seconds=30),step=0,overlap=True)
        self.sleeps=recording(self.runner); source=iter(images); real=self.device.capture; self.at=[]
        def capture():
            frame=real(); self.at.append(self.clock.t)
            return Frame(frame.seq,frame.captured_at,frame.width,frame.height,next(source))
        self.device.capture=capture
        def key(screen):
            seen=screen in ('a','b')
            if seen or every: self.clock.sleep(cost)
            return (screen,) if seen else None
        self.key=key

    def test_the_confirming_look_comes_a_poll_after_the_first_was_taken_not_after_it_was_judged(self):
        self.rig(['x','a','a'],.3)
        self.assertEqual(run_flow(self.runner._wait('단계',self.key,self.bot.config)),('a',))
        self.assertEqual([round(s,6) for s in self.sleeps],[0.2,0.2])   # nothing seen: the idle wait; seen and judged in 0.3 s: 0.2 s more makes the poll
        self.assertAlmostEqual(self.at[2]-self.at[1],.5)   # the two looks that count are a poll apart, as EAB's rule asks

    def test_a_look_that_takes_longer_than_the_poll_to_judge_is_followed_at_once(self):
        self.rig(['x','a','a'],.8)
        self.assertEqual(run_flow(self.runner._wait('단계',self.key,self.bot.config)),('a',))
        self.assertEqual([round(s,6) for s in self.sleeps],[0.2,0.0])
        self.assertAlmostEqual(self.at[2]-self.at[1],.8)   # a poll and more apart

    def test_while_nothing_is_seen_the_time_judging_takes_counts_towards_the_next_look(self):
        self.rig(['x','x','a','a'],.15,every=True)
        self.assertEqual(run_flow(self.runner._wait('단계',self.key,self.bot.config)),('a',))
        self.assertEqual([round(s,6) for s in self.sleeps],[0.05,0.05,0.35])
        self.assertAlmostEqual(self.at[1]-self.at[0],.2); self.assertAlmostEqual(self.at[2]-self.at[1],.2)   # the idle pace
        self.assertAlmostEqual(self.at[3]-self.at[2],.5)

    def test_two_waits_in_a_row_still_share_their_looks(self):
        self.rig(['x','a','a','a'],.1)
        self.assertEqual(run_flow(self.runner._wait('첫 확인',self.key,self.bot.config)),('a',))
        self.assertEqual(run_flow(self.runner._wait('바로 뒤의 확인',lambda screen:(screen,'b') if screen=='a' else None,self.bot.config)),('a','b'))
        self.assertEqual([round(s,6) for s in self.sleeps],[0.2,0.4])   # the second wait slept nothing
        self.assertEqual((self.device.captures,self.runner.reused),(4,1))

    def test_a_value_seen_once_and_lost_is_still_not_taken(self):
        """A screen that shows the value for less than a poll is not stable, judged fast or slow."""
        self.rig(['x','a','b','b','b'],.4)
        self.assertEqual(run_flow(self.runner._wait('단계',self.key,self.bot.config)),('b',))
        self.assertEqual(self.runner.wobbles,1)


@unittest.skipUnless(WHY is None,WHY)
class WhatTheLogSays(unittest.TestCase):
    def test_the_log_says_where_a_node_s_time_went(self):
        """Once a node is done: its time, how many readings and how long they took to judge, how long was waited, the
        inputs, and the wobbles (a value seen once that changed or vanished before the confirming look)."""
        runner,bot,device,clock=make(node=dict(NODE,poll_seconds=.5,timeout_seconds=30),step=0)
        runner.account(reset=True)
        runner._sleep(1.5); runner._capture_image(); runner._capture_image(); runner.status.stats.clicks=2; runner.wobbles=1
        runner.status.stats.nodes=1
        with self.assertLogs('eabmobile.exploration',level='INFO') as logged: bot._report_node()
        line=[line for line in logged.output if '노드 1 처리' in line]
        self.assertEqual(len(line),1); self.assertRegex(line[0],r'노드 1 처리: [0-9.]+초 — 화면 읽기 2회\(판단 [0-9.]+초, 재사용 0, 기억 0회\) · 대기 1\.5초 · 입력 2회 · 흔들림 1회$')
        with self.assertNoLogs('eabmobile.exploration',level='INFO'): bot._report_node()   # nothing until the next node is done
    def test_a_value_seen_once_and_lost_before_it_is_confirmed_is_a_wobble(self):
        runner,bot,device,clock=make(node=dict(NODE,poll_seconds=.5,timeout_seconds=30),step=0)
        looks=iter(['a',None,'a','a']); runner._capture_image=lambda: next(looks)
        run_flow(runner._wait('단계',lambda screen: (screen,) if screen else None,bot.config))
        self.assertEqual(runner.wobbles,1)
    def test_the_first_battle_says_when_the_screen_stood_still_before_auto_is_switched_on(self):
        """EAB switches auto on after `initial_stall_seconds` (12) without a change: the one line says how long after
        the battle began the screen stopped changing, for that device."""
        runner,bot,device,clock=make(); see=runner.perception
        ticks=[0]
        def capture():
            ticks[0]+=2; return ticks[0]
        runner._capture_image=capture; runner.clock.now=lambda: ticks[0]
        runner._sleep=lambda seconds: ticks.__setitem__(0,ticks[0]+seconds)
        bot.classify=lambda screen: 'battle'; see.progress_signature=lambda screen: Sig(0.0); see.find.return_value=None
        bot._guarded_tap=lambda *args,**kwargs: later(None)()
        with self.assertLogs('eabmobile.exploration',level='INFO') as logged:
            with self.assertRaises(EabError): run_flow(bot.battle())
        self.assertTrue(any('자동 전투를 켭니다' in line for line in logged.output),logged.output)
    def test_a_round_s_result_says_how_long_the_round_took(self):
        runner,bot,device,clock=make(settings=ExplorationSettings(target_clears=1))
        def stages():
            clock.t+=75
            return (yield from later('round_cleared')())
        runner._stages=stages; runner.status.state=RunState.RUNNING
        with self.assertLogs('eabmobile.exploration',level='INFO') as logged: self.assertEqual(run_flow(runner._run()),None)
        self.assertTrue(any('1회차 완주' in line and line.endswith('0회, 75초)') for line in logged.output),logged.output)


if __name__=='__main__': unittest.main()
