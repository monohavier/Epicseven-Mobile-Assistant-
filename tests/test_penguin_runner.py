import sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'resource-project'/'agent'))
from eabmobile.errors import Reason
from eabmobile.journal import Journal, TxStatus
from eabmobile.machine import RunState
from eabmobile.ports import Frame
from eabmobile.penguin import runner as runner_module
from eabmobile.penguin.perception import Hit
from eabmobile.penguin.runner import PenguinRunner
from eabmobile.penguin.settings import PenguinSettings

def center(box):
    x,y,w,h=box
    return (x+w//2,y+h//2)

# EAB's anchors on its real English capture (tests/test_penguin_visual_anchors.py)
EGG=(169,288,57,71); BUY=(96,515,39,42); PLUS=(805,449,60,48); MAX=(869,449,78,48); FINAL=(596,570,37,40); CLOSE=(600,500,25,17)
CYCLE=[center(BUY),center(MAX),center(FINAL),center(CLOSE)]

class FakeClock:
    def __init__(self): self.t=1000.0; self.sleeps=[]
    def now(self): return self.t
    def sleep(self,seconds): self.sleeps.append(seconds); self.t+=seconds

class FakeDevice:
    def __init__(self):
        self.inputs=[]; self.violations=[]; self.captures=0; self.stop=False; self.stop_after=None
        self.capture_log=[]; self.fail_captures=0; self.size=(1280,720); self.world=None
    def capture(self):
        self.captures+=1
        self.capture_log.append(len(self.inputs))
        if self.fail_captures>0:
            self.fail_captures-=1
            raise RuntimeError('capture down')
        return Frame(self.captures,float(self.captures),self.size[0],self.size[1],None)
    def _input(self,kind,x,y,seq):
        if self.stop: self.violations.append((kind,'after stop'))
        if seq!=self.captures: self.violations.append((kind,'stale frame',seq,self.captures))
        self.inputs.append((kind,x,y,seq))
        if len(self.inputs)==self.stop_after: self.stop=True
        if self.world: self.world.on_input(kind,x,y)
    def tap(self,x,y,frame): self._input('tap',x,y,frame.seq)
    def stop_requested(self): return self.stop
    def taps(self): return [(v[1],v[2]) for v in self.inputs if v[0]=='tap']

class World:
    """A tiny model of the Penguin Nest tab: the list, the popup taps open, and what the runner sees.
    The popup opens at `opens_at` of 50 (1 unless a test says the player already has the maximum); Max takes it to 50.
    `lag` is how long a tap takes to show what it brings (a slow device); `slide` is how many looks after the popup
    opened still see its Buy button lower than it ends (the popup coming on). `result_ready` is how long after the
    purchase's result popup has shown its close arrow takes no tap yet (the game still busy with it; v0.2.22), `closes_in`
    how long after a taken close tap the arrow still shows (the popup going off)."""
    def __init__(self,device,settings=None):
        self.device=device; self.dialog=None; self.opens_at=1; self.quantity=1
        self.lag=0.0; self.slide=0; self._due=None; self._due_at=0.0
        self.result_ready=0.0; self.closes_in=0.0; self.result_at=None; self.ignored_closes=0
        # misses start at capture 2: the first capture is the runner's own "is this the Penguin Nest tab" check
        self.egg_visible=True; self.miss_egg=0; self.miss_buy=0; self.buy_opens=True; self.max_works=True
        self.result=True; self.error=None; self.bought=0
        device.world=self
        self.clock=FakeClock(); self.journal=Journal(Path(tempfile.mkdtemp())/'journal.jsonl')
        self.runner=PenguinRunner(settings or PenguinSettings(),device,self,self.journal,self.clock)
    def _settle(self):
        """What an earlier tap is to bring, once its time has come."""
        if self._due is not None and self.clock.now()>=self._due_at: self._due(); self._due=None
    def _bring(self,effect):
        if self.lag: self._due,self._due_at=effect,self.clock.now()+self.lag
        else: effect()
    def _bought(self):
        self.bought+=1; self.dialog='result' if self.result else 'popup'; self.result_at=self.clock.now()
    def on_input(self,kind,x,y):
        if kind!='tap': return
        point=(x,y)
        if point==center(BUY) and self.dialog is None and self.buy_opens:
            self._bring(lambda: (setattr(self,'dialog','popup'),setattr(self,'quantity',self.opens_at)))
        elif point==center(MAX) and self.dialog=='popup' and self.max_works: self._bring(lambda: setattr(self,'quantity',50))
        elif point==center(FINAL) and self.dialog=='popup': self._bring(self._bought)
        elif point==center(CLOSE) and self.dialog=='result':
            if self.clock.now()<self.result_at+self.result_ready: self.ignored_closes+=1; return   # still coming on: the tap falls on deaf ears
            self._due,self._due_at=(lambda: setattr(self,'dialog',None)),self.clock.now()+self.lag+self.closes_in
    def find_egg(self,frame):
        if self.error: raise self.error
        self._settle()
        # misses begin with the first cycle: the runner's own screen check is the first capture
        if self.miss_egg and self.device.captures>=2: self.miss_egg-=1; return None
        return Hit(EGG,0.99,'egg') if self.dialog is None and self.egg_visible else None
    def find_buy_button(self,frame,egg):
        self._settle()
        if self.miss_buy: self.miss_buy-=1; return None
        return Hit(BUY,0.99,'stigma') if self.dialog is None else None
    def plus_one(self,frame): self._settle(); return Hit(PLUS,0.99,'plus') if self.dialog=='popup' else None
    def max_box(self,frame): self._settle(); return Hit(MAX,0.99,'max') if self.dialog=='popup' else None
    def at_maximum(self,frame): self._settle(); return self.dialog=='popup' and self.quantity==50
    def final_buy(self,frame):
        self._settle()
        if self.dialog!='popup': return None
        if self.slide: self.slide-=1; return Hit((FINAL[0],FINAL[1]+40*(self.slide+1),FINAL[2],FINAL[3]),0.93,'stigma')   # coming on: lower than it ends
        return Hit(FINAL,0.93,'stigma')
    def find_close(self,frame): self._settle(); return Hit(CLOSE,0.99,'close') if self.dialog=='result' else None

def noted_taps(world):
    """Records when every tap went out: a list of (time, point)."""
    taps=[]; original=world.on_input; clock=world.clock
    def noting(kind,x,y):
        if kind=='tap': taps.append((clock.now(),(x,y)))
        original(kind,x,y)
    world.on_input=noting
    return taps

def run_to_end(world,max_slices=60):
    for _ in range(max_slices):
        if not world.runner.advance(): break
    return world.runner.status

class RunnerTests(unittest.TestCase):
    def test_target_reached(self):
        world=World(FakeDevice(),PenguinSettings(cycle_count=3))
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.COMPLETED,Reason.TARGET_REACHED))
        self.assertEqual((status.stats.purchased,status.stats.attempts,status.stats.uncertain),(3,3,0))
        self.assertEqual(world.device.taps(),CYCLE*3); self.assertEqual(world.device.violations,[])
        self.assertEqual(world.journal.count(status.session,'purchase',TxStatus.CONFIRMED),3)
    def test_at_the_maximum_the_max_button_is_skipped(self):
        world=World(FakeDevice(),PenguinSettings(cycle_count=1)); world.opens_at=50
        status=run_to_end(world)
        self.assertEqual((status.reason,status.stats.purchased),(Reason.TARGET_REACHED,1))
        self.assertEqual(world.device.taps(),[center(BUY),center(FINAL),center(CLOSE)])
    def test_a_transient_miss_is_retried_within_the_cycle(self):
        world=World(FakeDevice(),PenguinSettings(cycle_count=1)); world.miss_egg=2; world.miss_buy=1
        status=run_to_end(world)
        self.assertEqual((status.reason,status.stats.purchased,status.stats.attempts),(Reason.TARGET_REACHED,1,1))
        self.assertEqual(world.device.taps(),CYCLE)
        # screen check; the egg (two misses, then twice at the same place); the buy button (one miss); the popup,
        # the popup after Max and the result, each twice at the same place
        self.assertEqual(world.device.captures,1+4+2+2+2+2)
    def test_an_egg_that_keeps_missing_fails_after_three_cycles(self):
        device=FakeDevice(); world=World(device,PenguinSettings(cycle_count=3)); world.miss_egg=999
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_RECOGNITION))
        # 1.6 s of looking, one look every 0.1 s: 17 looks a cycle (EAB looked three times 0.7 s apart)
        self.assertEqual((device.inputs,device.captures,status.stats.attempts),([],1+3*17,0))
    def test_a_buy_tap_that_opens_nothing_is_retried_on_the_list_only(self):
        world=World(FakeDevice(),PenguinSettings(cycle_count=1)); world.buy_opens=False
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_RECOGNITION))
        # Nothing was spent, so each retry may tap the recognised purchase button again; a popup's buttons are never tapped blind.
        self.assertEqual((world.device.taps(),status.stats.attempts,status.stats.purchased),([center(BUY)]*3,3,0))
        self.assertEqual(world.journal.count(status.session,'purchase',TxStatus.PENDING),0)
    def test_max_that_changes_nothing_never_clicks_the_final_buy(self):
        world=World(FakeDevice(),PenguinSettings(cycle_count=1)); world.max_works=False
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_RECOGNITION))
        self.assertEqual((world.device.taps(),world.bought,status.stats.purchased),([center(BUY),center(MAX)],0,0))
        self.assertEqual(world.journal.count(status.session,'purchase',TxStatus.PENDING),0); self.assertEqual(world.device.violations,[])
    def test_unreadable_result_is_uncertain_and_never_retried(self):
        world=World(FakeDevice(),PenguinSettings(cycle_count=1)); world.result=False
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_TRANSACTION_UNKNOWN))
        self.assertEqual(world.bought,1)
        self.assertEqual(world.device.taps(),CYCLE[:3]); self.assertEqual(world.device.violations,[])
        self.assertEqual(world.journal.count(status.session,'purchase',TxStatus.UNCERTAIN),1)
        self.assertEqual((status.stats.uncertain,status.stats.purchased,status.stats.attempts),(1,0,1))
    def test_the_record_is_on_disk_before_the_tap_that_spends(self):
        world=World(FakeDevice(),PenguinSettings(cycle_count=1)); device,journal=world.device,world.journal
        pending_before,real_tap=[],device.tap
        def tap(x,y,frame):
            pending_before.append(journal.count(world.runner.status.session,'purchase',TxStatus.PENDING)); real_tap(x,y,frame)
        device.tap=tap
        status=run_to_end(world)
        self.assertEqual(status.reason,Reason.TARGET_REACHED)
        self.assertEqual(pending_before,[0,0,1,0])  # list button, Max, final Buy (one pending record), close arrow
    def test_stop_before_the_final_tap_makes_no_more_input(self):
        device=FakeDevice(); world=World(device,PenguinSettings(cycle_count=5)); device.stop_after=2
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.CANCELLED,Reason.USER_STOP))
        self.assertEqual((device.taps(),status.stats.uncertain),(CYCLE[:2],0)); self.assertEqual(device.violations,[])
        self.assertEqual(world.journal.count(status.session,'purchase',TxStatus.PENDING),0)
    def test_stop_right_after_the_final_tap_marks_the_transaction_uncertain(self):
        device=FakeDevice(); world=World(device,PenguinSettings(cycle_count=5)); device.stop_after=3
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.CANCELLED,Reason.USER_STOP))
        self.assertEqual((len(device.inputs),status.stats.uncertain),(3,1)); self.assertEqual(device.violations,[])
        self.assertEqual(world.journal.count(status.session,'purchase',TxStatus.UNCERTAIN),1)
    def test_stop_mid_run_makes_no_further_input(self):
        device=FakeDevice(); world=World(device,PenguinSettings(cycle_count=20)); device.stop_after=5
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.CANCELLED,Reason.USER_STOP))
        self.assertEqual((len(device.inputs),status.stats.purchased),(5,1)); self.assertEqual(device.violations,[])
        self.assertFalse(world.runner.advance())
    def test_stop_during_a_wait_ends_the_run_without_input(self):
        device=FakeDevice(); world=World(device,PenguinSettings(cycle_count=20)); original=world.on_input
        def stop_after_buy(kind,x,y):
            original(kind,x,y)
            if (x,y)==center(BUY): device.stop=True
        world.on_input=stop_after_buy
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.CANCELLED,Reason.USER_STOP))
        self.assertEqual((device.taps(),device.violations),([center(BUY)],[]))
    def test_nothing_is_waited_for_once_what_a_tap_brings_is_there(self):
        """v0.2.9. EAB slept 0.5, 0.8 and 0.5 after the three taps of a cycle (2.7 s with the tap delays). Each tap keeps
        its own 0.3 s; what it brings is looked for every 0.1 s and tapped once it has been seen at the same place on
        two looks in a row — except the completion popup's close arrow since v0.2.22, which waits for EAB's 0.8 s too
        (the user's phone: the run stopped at that touch when the game had not taken it)."""
        device=FakeDevice(); world=World(device,PenguinSettings(cycle_count=1)); world.opens_at=50; clock=world.clock
        taps=noted_taps(world)
        status=run_to_end(world)
        self.assertEqual((status.reason,status.stats.purchased),(Reason.TARGET_REACHED,1))
        self.assertEqual([point for _,point in taps],[center(BUY),center(FINAL),center(CLOSE)])
        buy,final,close=[at for at,_ in taps]
        self.assertAlmostEqual(final-buy,0.4,places=2); self.assertAlmostEqual(close-final,1.1,places=2)   # EAB: 0.8 and 1.1
        self.assertLess(sum(clock.sleeps),2.2)   # EAB's fixed waits alone were 2.7 s
    def test_the_completion_popup_is_not_closed_before_eab_s_wait_after_the_buy(self):
        """v0.2.22 (user: "구매후에 터치한번하는거에서 반응속도에 따라 멈추는듯"). EAB waits 0.3 s inside the Buy tap and 0.8 s more
        before it looks for the completion popup; its close arrow is tapped no earlier than that, even when it shows at
        once."""
        device=FakeDevice(); world=World(device,PenguinSettings(cycle_count=2)); taps=noted_taps(world)
        status=run_to_end(world)
        self.assertEqual((status.reason,status.stats.purchased),(Reason.TARGET_REACHED,2))
        for at,point in taps:
            if point==center(FINAL):
                buy=at
            elif point==center(CLOSE):
                self.assertGreaterEqual(at-buy,1.1); self.assertEqual(world.ignored_closes,0)
    def test_a_close_tap_the_game_did_not_take_is_made_again_and_the_run_goes_on(self):
        """The popup shows its arrow at once but takes no tap for its first 2.5 s. The first close tap falls on deaf ears;
        when the list does not come back the arrow is still there, and it is tapped again — on a capture that shows it,
        after it has stood still — until the popup closes. Nothing is bought twice, nothing is tapped on a closed popup."""
        device=FakeDevice(); world=World(device,PenguinSettings(cycle_count=2)); world.result_ready=2.5
        with self.assertLogs('eabmobile.penguin',level='INFO') as logged: status=run_to_end(world)
        self.assertEqual((status.state,status.reason,status.stats.purchased,status.stats.attempts,status.stats.uncertain),
                         (RunState.COMPLETED,Reason.TARGET_REACHED,2,2,0))
        self.assertEqual((world.bought,world.ignored_closes),(2,2))   # both first taps fell on deaf ears
        again=[line for line in logged.output if '닫히지 않아 닫기를 다시 누릅니다' in line]
        self.assertEqual(len(again),1); self.assertIn('(1/2)',again[0])   # the first popup's was made again; the last one's closes nothing: the run is over
        closes=[p for p in device.taps() if p==center(CLOSE)]
        self.assertEqual(len(closes),2+len(again))   # every tap that was not taken was made again, once
        self.assertEqual(device.violations,[])
        self.assertEqual(world.journal.count(status.session,'purchase',TxStatus.CONFIRMED),2)
    def test_a_popup_that_goes_off_slowly_is_not_tapped_again(self):
        """The arrow shows 0.9 s longer after a taken tap (the popup going off): the list comes back by itself."""
        device=FakeDevice(); world=World(device,PenguinSettings(cycle_count=1)); world.closes_in=0.9
        status=run_to_end(world)
        self.assertEqual((status.reason,status.stats.purchased),(Reason.TARGET_REACHED,1))
        self.assertEqual([p for p in device.taps() if p==center(CLOSE)],[center(CLOSE)]); self.assertEqual(device.violations,[])
    def test_a_list_that_does_not_come_back_once_the_popup_is_gone_is_a_cycle_failure_as_before(self):
        """The popup closed late (after the list had been waited for) and the egg is not in range either: the arrow is
        gone, so nothing is tapped again; the cycle fails as it always did and is retried as it always was."""
        device=FakeDevice(); world=World(device,PenguinSettings(cycle_count=2)); original=world.on_input
        def egg_gone_after_the_close(kind,x,y):
            original(kind,x,y)
            if (x,y)==center(CLOSE): world.miss_egg=999   # the list is back, but its egg is not in range any more
        world.on_input=egg_gone_after_the_close
        with self.assertLogs('eabmobile.penguin',level='WARNING') as logged: status=run_to_end(world)
        self.assertEqual((status.state,status.reason,status.stats.purchased,status.stats.uncertain),(RunState.FAILED,Reason.ERR_RECOGNITION,1,0))
        self.assertEqual(device.taps(),CYCLE); self.assertEqual(device.violations,[])
        self.assertEqual(sum('닫기를 다시 누릅니다' in line for line in logged.output),0)
    def test_a_popup_that_will_not_close_ends_the_run_with_the_purchase_counted(self):
        """Three close taps in all, as EAB retries a cycle three times; then the run ends, and what was bought and
        confirmed is counted."""
        device=FakeDevice(); world=World(device,PenguinSettings(cycle_count=3)); world.result_ready=999
        with self.assertLogs('eabmobile.penguin',level='INFO') as logged: status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_RECOGNITION))
        self.assertIn('구매 완료 팝업이 닫히지 않아',status.detail)
        self.assertEqual((status.stats.purchased,status.stats.uncertain,world.bought),(1,0,1))
        self.assertEqual(device.taps(),CYCLE[:-1]+[center(CLOSE)]*3); self.assertEqual(device.violations,[])
        self.assertEqual(world.journal.count(status.session,'purchase',TxStatus.CONFIRMED),1)
        self.assertEqual(sum('닫히지 않아 닫기를 다시 누릅니다' in line for line in logged.output),2)
    def test_a_first_egg_that_never_comes_is_not_a_popup_to_close(self):
        """Before anything was bought there is no completion popup to close again: the egg is looked for as before."""
        device=FakeDevice(); world=World(device,PenguinSettings(cycle_count=1)); world.miss_egg=999
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason,status.stats.purchased),(RunState.FAILED,Reason.ERR_RECOGNITION,0))
        self.assertEqual(device.taps(),[]); self.assertNotIn('닫히지',status.detail)
    def test_something_that_takes_its_time_is_found_the_moment_it_comes(self):
        """A slow device (the user's needs 0.5-1.0 s a transition): the popup opens 0.9 s after the tap. EAB looked once
        at 0.8 s, missed it and came back 0.7 s later; here it is looked for every 0.1 s and tapped as soon as it is there."""
        device=FakeDevice(); world=World(device,PenguinSettings(cycle_count=1)); world.lag=0.9
        taps=noted_taps(world)
        with self.assertLogs('eabmobile.penguin',level='INFO') as logged: status=run_to_end(world)
        self.assertEqual((status.reason,status.stats.attempts,status.stats.purchased),(Reason.TARGET_REACHED,1,1))
        self.assertEqual([point for _,point in taps],CYCLE)
        buy,maximum,final,close=[at for at,_ in taps]
        for step in (maximum-buy,final-maximum): self.assertAlmostEqual(step,1.0,places=2)
        self.assertAlmostEqual(close-final,1.1,places=2)   # the completion popup is closed no earlier than EAB's wait (v0.2.22)
        self.assertEqual([line for line in logged.output if '다시 확인합니다' in line],[])   # nothing was missed and looked for again
    def test_a_popup_still_coming_on_is_not_tapped_until_it_stands_still(self):
        """A look that matches can catch the popup while it slides in, its buttons lower than they end: tapping there
        misses. What is tapped must have been seen at the same place (±6 px) on two looks in a row."""
        device=FakeDevice(); world=World(device,PenguinSettings(cycle_count=1)); world.opens_at=50; world.slide=2
        status=run_to_end(world)
        self.assertEqual((status.reason,status.stats.purchased),(Reason.TARGET_REACHED,1))
        self.assertEqual(device.taps(),[center(BUY),center(FINAL),center(CLOSE)])
        self.assertEqual(device.captures,1+2+1+4+2)   # the popup was looked at four times before its Buy was tapped
    def test_the_log_says_how_long_a_cycle_took_and_when_something_came_late(self):
        """For the user's device to show what it needs: a cycle's time, and a line for anything that took over a second."""
        world=World(FakeDevice(),PenguinSettings(cycle_count=2)); world.lag=1.5
        with self.assertLogs('eabmobile.penguin',level='INFO') as logged: status=run_to_end(world)
        self.assertEqual(status.stats.purchased,2)
        done=[line for line in logged.output if '펭귄 구매 완료' in line]
        self.assertEqual(len(done),2)
        self.assertRegex(done[0],r'펭귄 구매 완료 \(1/2, [0-9]+\.[0-9]초\)$')
        # the popup, the popup after Max and the result in both cycles, and the list after the first close tap
        self.assertEqual(len([line for line in logged.output if '누른 뒤' in line and '초 만에' in line]),7,logged.output)
    def test_no_line_is_written_for_every_look(self):
        """The host hides an agent's output after 15 lines in 2 seconds (v0.2.3). Looking every 0.1 s must not write a
        line a look: a popup that takes 1.9 s is waited for without a word, and one line says it came late."""
        world=World(FakeDevice(),PenguinSettings(cycle_count=1)); world.lag=1.9
        with self.assertLogs('eabmobile.penguin',level='INFO') as logged: status=run_to_end(world)
        self.assertEqual(status.reason,Reason.TARGET_REACHED)
        self.assertLessEqual(len(logged.output),12,logged.output)
    def test_capture_failures_retry_then_fail(self):
        device=FakeDevice(); world=World(device,PenguinSettings(cycle_count=1)); device.fail_captures=2
        self.assertEqual(run_to_end(world).reason,Reason.TARGET_REACHED)
        device=FakeDevice(); world=World(device,PenguinSettings(cycle_count=1)); device.fail_captures=3
        self.assertEqual(run_to_end(world).reason,Reason.ERR_CAPTURE)
    def test_wrong_frame_size(self):
        device=FakeDevice(); world=World(device); device.size=(1920,1080)
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_DISPLAY)); self.assertEqual(device.inputs,[])
    def test_not_on_the_penguin_nest_tab(self):
        device=FakeDevice(); world=World(device); world.egg_visible=False
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_UNKNOWN_SCREEN))
        self.assertEqual((device.inputs,device.captures),([],1))
    def test_unexpected_exception_fails_closed(self):
        device=FakeDevice(); world=World(device,PenguinSettings(cycle_count=1)); world.error=RuntimeError('boom')
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_AGENT)); self.assertEqual(device.inputs,[])
    def test_slice_returns_to_the_host_at_a_cycle_boundary(self):
        world=World(FakeDevice(),PenguinSettings(cycle_count=3))
        with patch.object(runner_module,'SLICE_SECONDS',0.0):
            self.assertTrue(world.runner.advance()); self.assertEqual(world.runner.status.stats.purchased,1)
            self.assertTrue(world.runner.advance()); self.assertEqual(world.runner.status.stats.purchased,2)
            self.assertEqual(run_to_end(world).reason,Reason.TARGET_REACHED)
        self.assertEqual(world.device.violations,[])
    def test_finish_is_recorded_once(self):
        world=World(FakeDevice(),PenguinSettings(cycle_count=1)); run_to_end(world)
        before=len(world.journal.read()); self.assertFalse(world.runner.advance())
        self.assertEqual(len(world.journal.read()),before)
        events=[r for r in world.journal.read() if r.get('event')=='finish']
        self.assertEqual(len(events),1); self.assertEqual(events[0]['result']['kind'],'penguin')
    def test_session_start_snapshot_records_settings_and_the_summary_counts_penguins(self):
        world=World(FakeDevice(),PenguinSettings(cycle_count=1)); status=run_to_end(world)
        start=[r for r in world.journal.read() if r.get('event')=='start'][0]
        self.assertEqual((start['session'],start['settings']),(status.session,{'cycle_count':1}))
        self.assertEqual(status.summary(),'COMPLETED TARGET_REACHED · 펭귄 구매 1회 · 구매 시도 1회 · 미확인 0')
        self.assertEqual(status.as_dict()['stats'],{'purchased':1,'attempts':1,'uncertain':0})

class SettingsTests(unittest.TestCase):
    def test_cycle_count_must_be_a_positive_integer(self):
        self.assertEqual(PenguinSettings().cycle_count,10); self.assertEqual(PenguinSettings(9999).cycle_count,9999)
        for bad in (0,-1,10000,2.0,True,'3',None):
            with self.assertRaises(ValueError): PenguinSettings(bad)
    def test_from_param_rejects_anything_it_does_not_know(self):
        self.assertEqual(PenguinSettings.from_param({'cycle_count':4}).cycle_count,4)
        self.assertEqual(PenguinSettings.from_param({}),PenguinSettings())
        for bad in ({'cycles':4},{'cycle_count':4,'extra':1},[4],'x'):
            with self.assertRaises(ValueError): PenguinSettings.from_param(bad)

if __name__=='__main__': unittest.main()
