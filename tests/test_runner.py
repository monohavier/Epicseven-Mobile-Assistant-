import re, sys, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'resource-project'/'agent'))
from eabmobile.errors import Reason
from eabmobile.journal import Journal, TxStatus
from eabmobile.machine import RunState
from eabmobile.ports import Frame
from eabmobile.settings import SCROLL_DOWN, SCROLL_UP, ShopSettings
from eabmobile.shop import runner as runner_module
from eabmobile.shop.perception import Baseline, Listing, Match
from eabmobile.shop.runner import SecretShopRunner

def center(box):
    x,y,w,h=box
    return (x+w//2,y+h//2)

ITEM_BOX={'mystic_medal':(200,300,61,58),'covenant_bookmark':(200,460,69,61),'friendship_point':(200,620,82,82)}

class FakeClock:
    def __init__(self): self.t=1000.0; self.sleeps=[]
    def now(self): return self.t
    def sleep(self,seconds): self.sleeps.append(seconds); self.t+=seconds

class FakeDevice:
    def __init__(self):
        self.inputs=[]; self.violations=[]; self.captures=0; self.stop=False; self.stop_after=None; self.stop_at_capture=None
        self.capture_log=[]
        self.fail_captures=0; self.size=(1280,720); self.world=None
    def capture(self):
        self.captures+=1
        if self.captures==self.stop_at_capture: self.stop=True
        self.capture_log.append(len(self.inputs))
        if self.fail_captures>0:
            self.fail_captures-=1
            raise RuntimeError('capture down')
        token=self.world.token() if self.world else None   # what a perception is shown: the page, or "still moving"
        return Frame(self.captures,float(self.captures),self.size[0],self.size[1],token)
    def _input(self,kind,*values):
        if self.stop: self.violations.append((kind,'after stop'))
        if values[-1]!=self.captures: self.violations.append((kind,'stale frame',values[-1],self.captures))
        self.inputs.append((kind,)+values)
        if len(self.inputs)==self.stop_after: self.stop=True
        if self.world: self.world.on_input(kind,*values)
    def tap(self,x,y,frame): self._input('tap',x,y,frame.seq)
    def swipe(self,x1,y1,x2,y2,duration_ms,frame): self._input('swipe',x1,y1,x2,y2,frame.seq)
    def stop_requested(self): return self.stop
    def taps(self): return [(v[1],v[2]) for v in self.inputs if v[0]=='tap']

class World:
    """A tiny shop model: pages of listings, the dialogs taps open, and what the runner sees."""
    BUY=(600,500,63,39); CONFIRM=(600,400,102,41); REFRESH=(1000,40,104,46); DISMISS=(320,360)
    def __init__(self,device,pages,mode='ok',settings=None):
        self.device=device; self.mode=mode
        self.page=1; self.pages={number:dict(items) for number,items in pages.items()}
        self.dialog=None; self.pending=None
        self.refresh_visible=True; self.refresh_only_on_page1=False; self.confirm_works=True; self.buy_dialog=True; self.recover_on_scroll_up=False
        self.see_sold=False; self.blind_listing=False; self.error=None
        self.fake_buy_box=None  # a 'buy' button that is really part of the row's own purchase button
        self.bought=[]; self.refreshes=0
        self.balance=(2_000_000,300)   # the gold and skystone counters the header shows; a list is read one entry per look
        self.confirm_after=self.refresh_after=0   # a slow device: looks before the confirm dialog shows / the new list shows
        self.blank_after=0.0; self.blank_until=None   # after a refresh the list shows a still, other picture for this long
        self.pause_first=0; self.arrived=True          # after a swipe the list looks arrived for this many looks, then moves
        self.swipe_pause=0                              # the same, beginning at every swipe
        self.buttons=4; self.never_ready=False         # purchase buttons on show in the list's button column
        self.confirm_lag=self.refresh_lag=0; self.stale_page=None
        # a lagging device: what a tap brings shows this many seconds later (0: at once)
        self.confirm_delay=self.buy_delay=self.sold_after=0; self.confirm_at=self.buy_at=None
        self.confirm_close_delay=0; self.confirm_gone_at=None   # the confirmation stays on show this long after its tap
        # after a swipe the list is still moving for this many captures; every scan is recorded
        self.motion=0; self.scans=[]
        self.dark=False; self.dark_until=None; self.dimmed_calls=[]   # the screen gone dark under a server's loading (EAB v1.8.11), until this second; the frames it was judged on
        device.world=self
        self.clock=FakeClock()
        self.journal=Journal(Path(tempfile.mkdtemp())/'journal.jsonl')
        self.runner=SecretShopRunner(settings or ShopSettings(),device,self,self.journal,self.clock)
    def on_input(self,kind,*values):
        if kind=='swipe':
            down=values[3]<values[1]
            self.page=2 if down else 1
            self.arrived=not (self.motion or self.pause_first)
            self.pre_still=self.pause_first
            if self.swipe_pause: self.pause_first=self.swipe_pause
            if self.motion: self.still_moving=self.motion
            if not down and self.recover_on_scroll_up: self.refresh_visible=True
            return
        point=values[:2]
        for item,state in self.pages[self.page].items():
            if state=='available' and point==center(self.button_box(item)):
                self.dialog,self.pending=('purchase' if self.buy_dialog else None),item
                self.buy_at=self.clock.now()+self.buy_delay   # the dialog's Buy button shows only then
                return
        if self.dialog=='purchase' and point==center(self.BUY):
            self.dialog,item=None,self.pending
            if self.mode=='ok': self.pages[self.page][item]=('sold',self.clock.now()+self.sold_after) if self.sold_after else 'sold'
            elif self.mode=='unknown': self.pages[self.page][item]='unreadable'
            self.bought.append(item)
        elif point==center(self.REFRESH) and self.refresh_visible and self.dialog is None:
            self.dialog='refresh_confirm' if self.confirm_works else None
            self.confirm_lag=self.confirm_after   # the dialog takes its time to show (in looks) ...
            self.confirm_at=self.clock.now()+self.confirm_delay if self.confirm_works else None   # ... or in seconds
        elif self.dialog=='refresh_confirm' and point==center(self.CONFIRM):
            if self.confirm_close_delay: self.confirm_gone_at=self.clock.now()+self.confirm_close_delay   # the tap takes its time to take
            else: self._refreshed()
        elif self.dialog=='purchase':
            self.dialog=None
    def button_box(self,item):
        x,y,w,h=ITEM_BOX[item]
        return (900,y+(h-53)//2,183,53)
    def state(self,item):
        state=self.pages[self.page].get(item)
        return ('sold' if self.clock.now()>=state[1] else 'available') if isinstance(state,tuple) else state
    def _refreshed(self):
        self.stale_page,self.refresh_lag=self.page,self.refresh_after; self.dialog,self.page=None,1; self.refreshes+=1
        self.blank_until=self.clock.now()+self.blank_after
    def _settled_input(self):
        """A confirmation whose tap had not taken yet takes."""
        if self.confirm_gone_at is not None and self.clock.now()>=self.confirm_gone_at: self.confirm_gone_at=None; self._refreshed()
    def token(self):
        self._settled_input()
        if self.blank_until is not None and self.clock.now()<self.blank_until:
            return 'blank'   # the refreshed list is not on show yet
        if self.pause_first>0:
            self.pause_first-=1
            return self.page
        if getattr(self,'still_moving',0):
            self.still_moving-=1
            if not self.still_moving: self.arrived=True
            return ('moving',self.device.captures)
        if self.refresh_lag>0:
            self.refresh_lag-=1
            return self.stale_page   # the old list is still on show
        return self.page
    def settled(self,before,after): return before.image==after.image
    def buttons_shown(self,frame):
        self._settled_input()
        if self.never_ready: return 0
        if self.blank_until is not None and self.clock.now()<self.blank_until: return 0   # a blank list has no buttons
        return self.buttons
    def refresh_confirmation_shown(self,frame): self._settled_input(); return self.dialog=='refresh_confirm'
    def find_item(self,frame,item,around=None):
        self.scans.append((frame.image,item))
        state=self.state(item)
        if state=='available' or (state=='sold' and self.see_sold): return Match(ITEM_BOX[item],0.97)
        return None
    def find_button(self,frame,name,roi=None):
        if self.error: raise self.error
        self._settled_input()
        box={'buy':self.fake_buy_box or self.BUY,'confirm':self.CONFIRM,'refresh':self.REFRESH}[name]
        on_page=not self.refresh_only_on_page1 or self.page==1
        if name=='confirm' and self.confirm_lag>0: self.confirm_lag-=1; return None   # the dialog is still opening
        if name=='confirm' and self.confirm_at is not None and self.clock.now()<self.confirm_at: return None
        if name=='buy' and self.buy_at is not None and self.clock.now()<self.buy_at: return None
        shown=(name=='buy' and self.dialog=='purchase') or (name=='confirm' and self.dialog=='refresh_confirm') or (name=='refresh' and self.refresh_visible and on_page and self.dialog is None)
        return Match(box,0.97) if shown else None
    def find_listing(self,frame,item,around):
        state=self.state(item)
        if state in (None,'unreadable') or self.blind_listing: return None
        button=self.button_box(item)
        baseline=Baseline(item,ITEM_BOX[item],button,'mask') if state=='available' else None
        return Listing(item,ITEM_BOX[item],button,state,baseline)
    def purchase_outcome(self,frame,baseline):
        return {'sold':'sold','available':'available'}.get(self.state(baseline.item),'unknown')
    def region_changed(self,before,after): return before.image!=after.image
    def dimmed(self,frame): self.dimmed_calls.append(frame.seq); return self.dark and (self.dark_until is None or self.clock.now()<self.dark_until)
    def balances(self,frame):
        if isinstance(self.balance,list): return self.balance.pop(0) if self.balance else None
        return self.balance

def run_to_end(world,max_slices=60):
    for _ in range(max_slices):
        if not world.runner.advance(): break
    return world.runner.status


class RefreshFinding(unittest.TestCase):
    """EAB v1.8.11 (`_refresh_shop`): the refresh button is looked for again — a popup's or an animation's frames —,
    a screen gone dark under a loading is waited for, and a confirmation that showed late from a tap before is
    confirmed. Nothing is spent while waiting, and the button there at once costs nothing."""

    @staticmethod
    def recording(world,find):
        def find_button(frame,name,roi=None):
            if name=='refresh': world.refresh_looks.append(world.clock.now()); world.refresh_seqs.append(frame.seq)
            return find(frame,name,roi)
        return find_button

    def world(self,refresh_count=2):
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=refresh_count))
        world.refresh_looks=[]; world.refresh_seqs=[]; world.plain_find=World.find_button.__get__(world)
        world.find_button=self.recording(world,world.plain_find)
        return device,world

    def swipes_before(self,device,point):
        """Swipes made before the first tap on `point` (a cycle has one, down to page 2; a recovery adds one up)."""
        inputs=device.inputs
        first=next(i for i,entry in enumerate(inputs) if entry[0]=='tap' and (entry[1],entry[2])==point)
        return sum(1 for entry in inputs[:first] if entry[0]=='swipe')

    def test_the_button_there_at_once_is_looked_for_once(self):
        device,world=self.world()
        status=run_to_end(world)
        self.assertEqual((status.reason,world.refreshes),(Reason.TARGET_REACHED,1))
        self.assertEqual(len(world.refresh_looks),2)   # the one at the start (is this the shop?), then the one before the tap

    def test_the_button_is_looked_for_three_times_eab_s_four_tenths_apart_before_any_recovery(self):
        # an animation hides it on two frames; the third has it: no scroll back, and the run goes on
        device,world=self.world()
        plain,missing=world.plain_find,[2]
        def find_button(frame,name,roi=None):
            if name=='refresh' and world.scans and world.refreshes==0 and missing[0]>0: missing[0]-=1; return None
            return plain(frame,name,roi)
        world.find_button=self.recording(world,find_button)
        status=run_to_end(world)
        self.assertEqual((status.reason,world.refreshes),(Reason.TARGET_REACHED,1))
        self.assertEqual(self.swipes_before(device,center(World.REFRESH)),1)
        self.assertEqual([round(b-a,3) for a,b in zip(world.refresh_looks,world.refresh_looks[1:])][1:],[0.4,0.4])
        self.assertEqual(len(set(world.refresh_seqs)),4)   # each look on a frame of its own

    def test_the_button_missing_for_good_ends_in_the_recovery_and_failure_as_before(self):
        # three looks change nothing for a button that is not there at all: the run fails as it did (EAB)
        device,world=self.world()
        plain=world.plain_find
        world.find_button=self.recording(world,lambda frame,name,roi=None: None if name=='refresh' and world.scans and world.refreshes==0 else plain(frame,name,roi))
        with self.assertLogs('eabmobile.shop',level='WARNING'): status=run_to_end(world)
        self.assertEqual((status.state,status.reason,status.detail),(RunState.FAILED,Reason.ERR_UNKNOWN_SCREEN,'상점 갱신 복구 실패.'))
        self.assertEqual(len(world.refresh_looks),7)   # the one at the start, three before the scroll back, three after it

    def test_a_screen_gone_dark_is_waited_for_and_the_button_looked_for_once_more(self):
        # a server's loading darkens everything: nothing is found on it. It is waited for (a look a second, 15 s at
        # the most); when it clears 2.2 s later the refresh button is looked for once more, and found
        device,world=self.world()
        plain=world.plain_find
        def find_button(frame,name,roi=None):
            if name=='refresh' and world.scans and not world.dark and world.refreshes==0:
                world.dark,world.dark_until=True,world.clock.now()+2.2
            return None if name=='refresh' and world.dimmed(frame) else plain(frame,name,roi)
        world.find_button=self.recording(world,find_button)
        with self.assertLogs('eabmobile.shop',level='INFO') as logged: status=run_to_end(world)
        self.assertEqual((status.reason,world.refreshes),(Reason.TARGET_REACHED,1))
        self.assertEqual(self.swipes_before(device,center(World.REFRESH)),1)
        self.assertTrue(any('로딩' in line and '대기합니다' in line for line in logged.output),logged.output)
        self.assertTrue(any('해제되어 상점 갱신을 다시 시도' in line for line in logged.output),logged.output)
        self.assertNotIn('⚠️ 로딩 대기 시간','\n'.join(logged.output))
        # looks at 0, 0.4, 0.8 (dark from the first), then the dark is looked at at 1.8 and 2.8 (2.8: light); one more look
        self.assertEqual([round(t-world.refresh_looks[1],3) for t in world.refresh_looks[1:]],[0.0,0.4,0.8,2.8])
        # the look after the wait is on a frame taken for it (the frame after the last one judged dark), not on the
        # dark one the wait began with
        self.assertEqual(world.refresh_seqs[-1],world.dimmed_calls[-2]+1)
        first=next(i for i,entry in enumerate(device.inputs) if entry[0]=='tap' and (entry[1],entry[2])==center(World.REFRESH))
        self.assertEqual([entry for entry in device.inputs[:first] if entry[0]=='tap'],[])   # nothing is pressed while it is dark
        self.assertEqual(world.journal.count(status.session,'refresh',TxStatus.CONFIRMED),1)

    def test_a_screen_that_stays_dark_is_given_up_after_eab_s_fifteen_seconds(self):
        device,world=self.world()
        plain=world.plain_find
        def find_button(frame,name,roi=None):
            if name=='refresh' and world.scans and world.refreshes==0: world.dark=True
            return None if world.dimmed(frame) else plain(frame,name,roi)
        world.find_button=self.recording(world,find_button)
        with self.assertLogs('eabmobile.shop',level='WARNING') as logged: status=run_to_end(world)
        self.assertEqual((status.state,status.reason,status.detail),(RunState.FAILED,Reason.ERR_UNKNOWN_SCREEN,'상점 갱신 복구 실패.'))
        # said after the three looks, and once more after the scroll back: two waits of fifteen seconds
        self.assertEqual(sum('⚠️ 로딩 대기 시간(15초)' in line for line in logged.output),2)
        self.assertEqual(len(world.refresh_looks),7)
        self.assertGreaterEqual(world.refresh_looks[4]-world.refresh_looks[1],15.0+0.8)
        self.assertEqual(sum(1 for entry in device.inputs if entry[0]=='swipe'),2)   # the cycle's, then the recovery's

    def test_a_confirmation_that_showed_late_from_a_tap_before_is_confirmed_with_a_record(self):
        # the refresh button is nowhere because the confirmation of a tap before is on show: it is confirmed — the
        # record is written before the tap, as for any other refresh — and nothing is scrolled
        device,world=self.world()
        plain,late=world.plain_find,[False]
        def find_button(frame,name,roi=None):
            if name=='refresh' and world.scans and not late[0]:
                late[0]=True; world.dialog='refresh_confirm'; return None
            return plain(frame,name,roi)
        world.find_button=self.recording(world,find_button)
        with self.assertLogs('eabmobile.shop',level='INFO') as logged: status=run_to_end(world)
        self.assertEqual((status.reason,world.refreshes),(Reason.TARGET_REACHED,1))
        self.assertEqual(device.taps(),[center(World.CONFIRM)])
        self.assertEqual(self.swipes_before(device,center(World.CONFIRM)),1)
        self.assertEqual(world.journal.count(status.session,'refresh',TxStatus.CONFIRMED),1)
        self.assertTrue(any('늦게 뜬 갱신 확인창' in line for line in logged.output),logged.output)

    def test_a_confirmation_that_showed_after_the_last_look_is_confirmed_before_the_scroll_back(self):
        # EAB _refresh_shop_with_recovery looks once more, on a frame taken for it, for the confirmation of a tap
        # before it resets the scroll: one that showed after the last look for the button is confirmed where it stands —
        # not swiped over first (v0.3.15; the scroll back is not made and not spoken of)
        device,world=self.world()
        plain,shown,confirm_seqs=world.plain_find,[False],[]
        def find_button(frame,name,roi=None):
            if name=='confirm' and world.scans and world.refreshes==0: confirm_seqs.append(frame.seq)
            if name=='refresh' and world.scans and world.refreshes==0: return None
            answer=plain(frame,name,roi)
            if name=='confirm' and world.scans and world.refreshes==0 and not shown[0]:
                shown[0]=True; world.dialog='refresh_confirm'      # it shows right after that look missed it
            return answer
        world.find_button=self.recording(world,find_button)
        with self.assertLogs('eabmobile.shop',level='INFO') as logged: status=run_to_end(world)
        self.assertEqual((status.reason,world.refreshes),(Reason.TARGET_REACHED,1))
        self.assertEqual(device.taps(),[center(World.CONFIRM)])
        self.assertEqual(self.swipes_before(device,center(World.CONFIRM)),1)   # the cycle's own, down to page 2; none back up
        self.assertEqual(world.journal.count(status.session,'refresh',TxStatus.CONFIRMED),1)
        self.assertEqual(sum('늦게 뜬 갱신 확인창' in line for line in logged.output),1,logged.output)
        self.assertEqual([line for line in logged.output if '스크롤 위치를 되돌리고' in line],[],logged.output)
        # looked for on a frame taken for it — newer than the one the button was last missed on, where the first
        # look for it was made
        self.assertEqual(confirm_seqs[-2],world.refresh_seqs[-1])
        self.assertGreater(confirm_seqs[-1],world.refresh_seqs[-1])

    def test_a_stop_right_after_the_late_confirmation_s_tap_leaves_the_refresh_uncertain_not_unrecorded(self):
        # the record of a late confirmation is written before its tap, as for any refresh: stopped right after the
        # tap, the refresh stands as uncertain — never as nothing at all
        device,world=self.world()
        plain,late=world.plain_find,[False]
        def find_button(frame,name,roi=None):
            if name=='refresh' and world.scans and not late[0]:
                late[0]=True; world.dialog='refresh_confirm'; return None      # the confirmation of a tap before, on show
            return plain(frame,name,roi)
        world.find_button=self.recording(world,find_button)
        device.stop_after=2                                                  # the scroll to page 2, then the confirmation's tap
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.CANCELLED,Reason.USER_STOP))
        self.assertEqual(device.taps(),[center(World.CONFIRM)])
        self.assertEqual(status.stats.uncertain,1)
        self.assertEqual(world.journal.count(status.session,'refresh',TxStatus.UNCERTAIN),1)

    def test_the_time_left_is_said_at_the_fifth_refresh_done_and_then_every_ten_minutes(self):
        # EAB v1.8.11 _update_eta: from the average of the cycles done; said at the fifth, then every 600 s
        device,world=self.world(refresh_count=12)
        said_at=[]   # asked for when the line is composed: the run's clock at that moment
        world.runner._wall=lambda:(said_at.append(world.clock.now()) or 1_700_000_000.0)
        with self.assertLogs('eabmobile.shop',level='INFO') as logged: status=run_to_end(world)
        self.assertEqual((status.reason,world.refreshes),(Reason.TARGET_REACHED,11))
        said=[line for line in logged.output if '예상 남은 시간' in line]
        self.assertEqual(len(said),1)
        self.assertIn('진행 5/12회',said[0]); self.assertIn('남은 하늘석 약 21개',said[0])
        # the average of the five cycles done (the run began at the clock's first second), for the seven left
        average=(said_at[0]-1000.0)/5; self.assertIn('약 '+runner_module._duration(round(average*7))+' (',said[0])
        self.assertRegex(said[0],r'약 (\d+초|\d+분)( \d+초)? \(예상 완료: \d\d:\d\d,')
        self.assertEqual(re.findall(r'예상 완료: (\d\d:\d\d)',said[0]),[time.strftime('%H:%M',time.localtime(1_700_000_000.0+int(re.search(r'약 (\d+)초',said[0]).group(1))))])
        # a long run: said again every ETA_LOG_INTERVAL (ten seconds here)
        device,world=self.world(refresh_count=40)
        with patch.object(runner_module,'ETA_LOG_INTERVAL',10.0), self.assertLogs('eabmobile.shop',level='INFO') as logged:
            status=run_to_end(world)
        said=[int(re.search(r'진행 (\d+)/',line).group(1)) for line in logged.output if '예상 남은 시간' in line]
        self.assertEqual(said[0],5); self.assertEqual(len(said),len(set(said))); self.assertEqual(said,sorted(said))
        self.assertGreaterEqual(len(said),2)

class RunnerTests(unittest.TestCase):
    def test_page_two_is_scanned_only_once_the_list_has_stopped(self):
        """A fling outlives EAB's 0.5 s wait when captures are fast. Nothing is looked for while the list moves."""
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{'covenant_bookmark':'available'}},settings=ShopSettings(refresh_count=1))
        world.motion=3
        status=run_to_end(world)
        self.assertEqual((status.reason,status.stats.covenant),(Reason.TARGET_REACHED,1))
        self.assertEqual(world.bought,['mystic_medal','covenant_bookmark'])
        moving=[item for token,item in world.scans if isinstance(token,tuple)]
        self.assertEqual(moving,[]); self.assertEqual(device.violations,[])
        pages=[token for token,_ in world.scans]
        self.assertEqual((pages[0],pages[-1]),(1,2))
    def test_a_list_that_never_stops_is_scanned_anyway_with_a_warning(self):
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{'covenant_bookmark':'available'}},settings=ShopSettings(refresh_count=1))
        world.motion=10**6
        with self.assertLogs('eabmobile.shop',level='WARNING') as logged: status=run_to_end(world)
        self.assertEqual(status.reason,Reason.TARGET_REACHED); self.assertEqual(len(world.bought),2)
        self.assertTrue(any('계속 움직' in line for line in logged.output))
    def test_target_reached(self):
        world=World(FakeDevice(),{1:{},2:{}},settings=ShopSettings(refresh_count=3))
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.COMPLETED,Reason.TARGET_REACHED))
        self.assertEqual((status.stats.cycles,status.stats.refreshes,status.stats.skystones),(3,2,6))
        self.assertEqual(world.refreshes,2); self.assertEqual(world.device.violations,[])
        self.assertEqual(world.journal.count(status.session,'refresh',TxStatus.CONFIRMED),2)
    def test_buys_items_on_both_pages(self):
        world=World(FakeDevice(),{1:{'mystic_medal':'available'},2:{'covenant_bookmark':'available'}},settings=ShopSettings(refresh_count=1))
        status=run_to_end(world)
        self.assertEqual(world.bought,['mystic_medal','covenant_bookmark'])
        self.assertEqual((status.stats.mystic,status.stats.covenant,status.stats.gold),(1,1,464000))
        self.assertEqual(world.journal.count(status.session,'purchase',TxStatus.CONFIRMED),2)
        self.assertEqual(world.device.violations,[])
    def test_gold_limit_stops_before_the_purchase_tap(self):
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(max_gold=200000))
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.COMPLETED,Reason.GOLD_LIMIT))
        self.assertEqual(device.inputs,[]); self.assertEqual(status.stats.gold,0)
    def test_gold_limit_counts_confirmed_purchases(self):
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{'mystic_medal':'available'}},settings=ShopSettings(refresh_count=1,max_gold=500000))
        status=run_to_end(world)
        self.assertEqual(world.bought,['mystic_medal']); self.assertEqual((status.state,status.reason),(RunState.COMPLETED,Reason.GOLD_LIMIT))
        self.assertEqual(device.violations,[])  # the page-2 scroll followed a purchase: it must use the newest frame
        self.assertEqual(status.stats.gold,280000)
    def test_skystone_limit(self):
        world=World(FakeDevice(),{1:{},2:{}},settings=ShopSettings(refresh_count=10,max_skystones=6))
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.COMPLETED,Reason.SKYSTONE_LIMIT))
        self.assertEqual((world.refreshes,status.stats.refreshes,status.stats.skystones),(2,2,6))
    def test_sold_listing_is_skipped_without_a_tap(self):
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'sold'},2:{}},settings=ShopSettings(refresh_count=1))
        world.see_sold=True
        status=run_to_end(world)
        self.assertEqual((status.stats.skipped,status.state),(1,RunState.COMPLETED))
        self.assertEqual(device.taps(),[]); self.assertEqual(world.bought,[])
    def test_rejected_purchase_is_recorded_and_never_retried(self):
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},mode='reject',settings=ShopSettings(refresh_count=1))
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_TRANSACTION_UNKNOWN))
        self.assertEqual(world.bought,['mystic_medal'])
        self.assertEqual(device.inputs[-1][:3],('tap',)+center(World.BUY))
        self.assertEqual(world.journal.count(status.session,'purchase',TxStatus.REJECTED),1)
        self.assertEqual((status.stats.uncertain,status.stats.gold,status.stats.mystic),(0,0,0))
    def test_unreadable_outcome_is_uncertain(self):
        device=FakeDevice(); world=World(device,{1:{'covenant_bookmark':'available'},2:{}},mode='unknown',settings=ShopSettings(refresh_count=1))
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_TRANSACTION_UNKNOWN))
        self.assertEqual(device.inputs[-1][:3],('tap',)+center(World.BUY))
        self.assertEqual(world.journal.count(status.session,'purchase',TxStatus.UNCERTAIN),1)
        self.assertEqual(status.stats.uncertain,1)
        self.assertEqual(device.capture_log.count(2),6)  # the first look is at 0.5 s, when a reading counts: three checks, then three read-only rechecks
    def test_listing_not_found_is_a_recognition_error(self):
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=1))
        world.blind_listing=True
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_RECOGNITION))
        self.assertEqual(device.inputs,[]); self.assertEqual(device.captures,31)   # 8 until the first list is still (0.8 s), then the row for 2 s every 0.1 s
    def test_a_confirmation_that_comes_late_on_a_lagging_device_is_still_tapped(self):
        """The user (2026-11-29): about once in 300 refreshes the confirmation showed late (the game lagged) and the
        run failed with no refresh. The port had looked for it for 3.3 s; EAB looked five times, which on a device is
        four to seven seconds. It is now looked for as long as a lagging device can need, and the log says how late."""
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=2)); world.confirm_delay=6.0
        with self.assertLogs('eabmobile.shop',level='INFO') as logged: status=run_to_end(world)
        self.assertEqual((status.state,status.reason,world.refreshes,status.stats.cycles),(RunState.COMPLETED,Reason.TARGET_REACHED,1,2))
        self.assertEqual(world.journal.count(status.session,'refresh',TxStatus.CONFIRMED),1); self.assertEqual(device.violations,[])
        self.assertTrue(any('갱신 확인 버튼이(를) 누른 뒤 6.0초 만에 보았습니다' in line for line in logged.output),logged.output)
    def test_a_confirmation_that_stays_on_after_its_tap_on_a_lagging_device_is_waited_for(self):
        """The same lag after the tap on the confirmation: the dialog stayed on show for six seconds before the
        refresh took. It had been given up after four and the run had gone on with the dialog still on the screen."""
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=2)); world.confirm_close_delay=6.0
        with self.assertLogs('eabmobile.shop',level='INFO') as logged: status=run_to_end(world)
        self.assertEqual((status.state,status.reason,world.refreshes),(RunState.COMPLETED,Reason.TARGET_REACHED,1))
        self.assertEqual(device.violations,[])
        self.assertEqual([line for line in logged.output if '준비 신호' in line],[],logged.output)   # not given up with the dialog on show
        self.assertRegex([line for line in logged.output if '상점 갱신' in line][0],r'상점 갱신 1회 \(하늘석 3\) — 목록은 6\.[0-9]초에 준비됨$',logged.output)
    def test_a_buy_button_that_comes_late_on_a_lagging_device_is_still_tapped(self):
        """The same lag at the purchase dialog: its Buy button showed five seconds after the listing was tapped."""
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=1)); world.buy_delay=5.0
        with self.assertLogs('eabmobile.shop',level='INFO') as logged: status=run_to_end(world)
        self.assertEqual((status.state,status.reason,world.bought),(RunState.COMPLETED,Reason.TARGET_REACHED,['mystic_medal']))
        self.assertEqual(device.taps()[-1],World.DISMISS); self.assertEqual(device.violations,[])
        self.assertTrue(any('구매 버튼이(를) 누른 뒤 5.0초 만에 보았습니다' in line for line in logged.output),logged.output)
    def test_a_purchase_whose_result_shows_late_is_not_taken_for_refused(self):
        """"Still for sale" ended a purchase as refused after three readings 0.3 s apart from 0.5 s (1.1 s). EAB's
        window was 2.8 s (0.7 + 3 x 0.7). A result that shows at 2.0 s on a lagging device is read as sold."""
        world=World(FakeDevice(),{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=1)); world.sold_after=2.0
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason,status.stats.gold,status.stats.mystic),(RunState.COMPLETED,Reason.TARGET_REACHED,280000,1))
        self.assertEqual(world.journal.count(status.session,'purchase',TxStatus.CONFIRMED),1)
        self.assertEqual(world.journal.count(status.session,'purchase',TxStatus.REJECTED),0)
    def test_buy_button_missing_closes_our_dialog_and_fails(self):
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=1))
        world.buy_dialog=False
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_UNKNOWN_SCREEN))
        self.assertEqual(device.taps()[-1],World.DISMISS); self.assertEqual(world.bought,[])
        self.assertEqual(world.journal.count(status.session,'purchase',TxStatus.PENDING),0)
    def test_a_buy_button_inside_the_tapped_purchase_button_is_ignored(self):
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=1))
        world.buy_dialog=False; world.fake_buy_box=(915,312,63,39)
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_UNKNOWN_SCREEN))
        self.assertEqual(device.taps(),[center(world.button_box('mystic_medal')),World.DISMISS])
        self.assertEqual(world.journal.count(status.session,'purchase',TxStatus.PENDING),0)
    def test_stop_before_the_purchase_tap_makes_no_input(self):
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=5))
        device.stop_at_capture=2
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.CANCELLED,Reason.USER_STOP))
        self.assertEqual(device.inputs,[]); self.assertEqual(device.violations,[]); self.assertEqual(status.stats.uncertain,0)
    def test_stop_right_after_the_buy_tap_marks_the_transaction_uncertain(self):
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=5))
        device.stop_after=2
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.CANCELLED,Reason.USER_STOP))
        self.assertEqual(len(device.inputs),2); self.assertEqual(device.violations,[])
        self.assertEqual(status.stats.uncertain,1); self.assertEqual(status.stats.mystic,0)
        self.assertEqual(world.journal.count(status.session,'purchase',TxStatus.UNCERTAIN),1)
    def test_stop_mid_run_makes_no_further_input(self):
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=20))
        device.stop_after=3
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.CANCELLED,Reason.USER_STOP))
        self.assertEqual(len(device.inputs),3); self.assertEqual(device.violations,[])
        self.assertFalse(world.runner.advance())
    def test_capture_failures_retry_then_fail(self):
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=1))
        device.fail_captures=2
        self.assertEqual(run_to_end(world).reason,Reason.TARGET_REACHED)
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=1))
        device.fail_captures=3
        self.assertEqual(run_to_end(world).reason,Reason.ERR_CAPTURE)
    def test_wrong_frame_size(self):
        device=FakeDevice(); world=World(device,{1:{},2:{}})
        device.size=(1920,1080)
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_DISPLAY)); self.assertEqual(device.inputs,[])
    def test_not_on_the_shop_screen(self):
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=1))
        world.refresh_visible=False
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_UNKNOWN_SCREEN)); self.assertEqual(device.inputs,[])
    def test_missing_confirm_button_is_not_retried(self):
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=3))
        world.confirm_works=False
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_UNKNOWN_SCREEN))
        self.assertEqual(device.taps(),[center(World.REFRESH)])
        self.assertEqual(device.inputs[-1][:3],('tap',)+center(World.REFRESH))
    def test_missing_refresh_button_recovers_after_scrolling_up(self):
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=2))
        world.refresh_only_on_page1=True; world.recover_on_scroll_up=True
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.COMPLETED,Reason.TARGET_REACHED))
        self.assertEqual(world.refreshes,1); self.assertEqual(device.violations,[])
        self.assertEqual(device.inputs[1][:5],('swipe',)+SCROLL_UP[0]+SCROLL_UP[1])
    def test_scroll_that_did_not_move_is_retried(self):
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=1))
        swipes=[]
        # the list does not move until the fourth swipe: two more swipes down, then one up
        world.region_changed=lambda before,after: (swipes.append(len([i for i in device.inputs if i[0]=='swipe'])),swipes[-1]>=4)[1]
        status=run_to_end(world)
        self.assertEqual(status.reason,Reason.TARGET_REACHED); self.assertEqual(sorted(set(swipes)),[1,2,3,4])
        self.assertEqual([i[0] for i in device.inputs],['swipe']*4)
    def test_paid_slice_returns_to_the_host_at_a_cycle_boundary(self):
        world=World(FakeDevice(),{1:{},2:{}},settings=ShopSettings(refresh_count=4))
        with patch.object(runner_module,'PAID_SLICE_SECONDS',1.0):
            self.assertTrue(world.runner.advance()); self.assertEqual(world.runner.status.stats.cycles,1)
            self.assertTrue(world.runner.advance()); self.assertEqual(world.runner.status.stats.cycles,2)
            self.assertEqual(run_to_end(world).reason,Reason.TARGET_REACHED)
        self.assertEqual(world.device.violations,[])
    def test_free_mode_scans_every_15_minutes_and_never_pays(self):
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(free_refresh_only=True))
        first_scan=world.clock.now()
        self.assertTrue(world.runner.advance())
        self.assertEqual(world.bought,['mystic_medal'])
        world.pages[1]['mystic_medal']='available'  # the next natural refresh lists it again
        slices=1
        while len(world.bought)<2 and slices<100:
            before=world.clock.now()
            self.assertTrue(world.runner.advance()); slices+=1
            self.assertLessEqual(world.clock.now()-before,61+30)
        self.assertEqual(len(world.bought),2)
        self.assertGreaterEqual(world.clock.now()-first_scan,900)
        self.assertGreaterEqual(slices,14)
        self.assertEqual(world.journal.count(world.runner.status.session,'refresh',TxStatus.CONFIRMED),0)
        self.assertEqual([t for t in device.taps() if t==center(World.BUY)],[center(World.BUY)]*2); self.assertEqual(device.violations,[])
    def test_free_mode_stop_during_the_wait(self):
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(free_refresh_only=True))
        self.assertTrue(world.runner.advance())
        device.stop=True
        status_obj=world.runner.status
        self.assertFalse(world.runner.advance())
        self.assertEqual((status_obj.state,status_obj.reason),(RunState.CANCELLED,Reason.USER_STOP)); self.assertEqual(device.violations,[])
    def test_stop_during_a_wait_ends_the_run_without_input(self):
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=20))
        original=world.on_input
        def stop_after_swipe(kind,*values):
            original(kind,*values)
            if kind=='swipe': device.stop=True
        world.on_input=stop_after_swipe
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.CANCELLED,Reason.USER_STOP))
        self.assertEqual([i[0] for i in device.inputs],['swipe']); self.assertEqual(device.violations,[])
    def test_unexpected_exception_fails_closed(self):
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=1))
        world.error=RuntimeError('boom')
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_AGENT)); self.assertEqual(device.inputs,[])
    def test_finish_is_recorded_once(self):
        world=World(FakeDevice(),{1:{},2:{}},settings=ShopSettings(refresh_count=1))
        run_to_end(world)
        before=len(world.journal.read())
        self.assertFalse(world.runner.advance())
        self.assertEqual(len(world.journal.read()),before)
        events=[r for r in world.journal.read() if r.get('event')=='finish']
        self.assertEqual(len(events),1); self.assertEqual(events[0]['result']['state'],'COMPLETED')
    def test_balances_are_read_from_the_screen_and_are_the_run_s_limits(self):
        """No limits are typed any more: the gold and skystone counters of the shop are read once, before anything is
        spent, and are what the run may spend. The session record keeps them."""
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=1)); world.balance=(300000,3)
        with self.assertLogs('eabmobile.shop',level='INFO') as logged: status=run_to_end(world)
        self.assertEqual((status.reason,world.bought),(Reason.TARGET_REACHED,['mystic_medal']))
        self.assertEqual((world.runner.settings.max_gold,world.runner.settings.max_skystones),(300000,3))
        start=[r for r in world.journal.read() if r.get('event')=='start'][0]
        self.assertEqual((start['settings']['max_gold'],start['settings']['max_skystones']),(300000,3))
        self.assertTrue(any('골드 300,000' in line and '하늘석 3' in line for line in logged.output),logged.output)
        self.assertEqual(device.violations,[])
    def test_what_the_header_shows_ends_the_run_at_the_matching_limit(self):
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=1)); world.balance=(100000,300)
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason,device.inputs),(RunState.COMPLETED,Reason.GOLD_LIMIT,[]))
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=10)); world.balance=(2000000,4)
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason,world.refreshes),(RunState.COMPLETED,Reason.SKYSTONE_LIMIT,1))
    def test_the_header_is_looked_at_again_and_one_that_never_reads_ends_the_run_before_anything_is_spent(self):
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=5))
        world.balance=[None,None,(500000,300)]
        status=run_to_end(world)
        self.assertEqual((status.reason,world.bought),(Reason.TARGET_REACHED,['mystic_medal'])); self.assertEqual(world.runner.settings.max_gold,500000)
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=5)); world.balance=None
        with self.assertLogs('eabmobile',level='ERROR') as logged: status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_RECOGNITION))
        self.assertEqual(device.inputs,[]); self.assertEqual(status.stats.gold,0)
        self.assertTrue(any('잔액' in line for line in logged.output))
        self.assertGreaterEqual(device.captures,3)   # it was looked at more than once
    def test_a_limit_given_in_code_stands_and_only_the_other_is_read(self):
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=1,max_gold=400000))
        world.balance=None   # a header that cannot be read
        with self.assertLogs('eabmobile',level='ERROR'): status=run_to_end(world)
        self.assertEqual((status.state,status.reason,device.inputs),(RunState.FAILED,Reason.ERR_RECOGNITION,[]))   # the skystones are still wanted
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=1,max_gold=400000,max_skystones=9))
        world.balance=None
        status=run_to_end(world)
        self.assertEqual((status.reason,world.bought),(Reason.TARGET_REACHED,['mystic_medal']))
        self.assertEqual((world.runner.settings.max_gold,world.runner.settings.max_skystones),(400000,9))
    def test_waits_end_when_the_screen_shows_the_change(self):
        """Before a list is looked at it must show itself ready (four signs, v0.2.6), and a minimum wait is kept:
        1.3 s after a refresh (EAB's 1.8 s cut to 30 % over the 1.0 s the user's device needed at its slowest) and
        0.8 s after a scroll (EAB's). What is shorter than EAB is the rest: the confirmation is looked for as soon
        as it can be there, and the list as soon as it is ready. Three cycles without a purchase take 5.0 s where
        EAB's fixed waits alone take 8.2 s."""
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=3))
        start=world.clock.now(); status=run_to_end(world); total=world.clock.now()-start
        self.assertEqual((status.reason,world.refreshes),(Reason.TARGET_REACHED,2)); self.assertEqual(device.violations,[])
        # EAB's fixed waits alone: 3 x (0.5 + 0.3) s of scrolling and 2 x (0.3 + 0.5 + 0.3 + 1.8) s of refreshing = 7.5 s.
        self.assertLess(total,8.2,world.clock.sleeps); self.assertGreaterEqual(total,5.0)   # 3 x (0.8 + 0.2 swipe) + 2 x (0.3 + 1.0)
    def test_changes_that_come_late_are_waited_for(self):
        """A slow device: the confirm dialog shows after two looks, the scrolled list stops after four, the new list
        after three. Nothing is tapped or scanned on a screen that has not changed yet."""
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{'covenant_bookmark':'available'}},settings=ShopSettings(refresh_count=3))
        world.confirm_after=2; world.refresh_after=3; world.motion=4
        status=run_to_end(world)
        self.assertEqual((status.reason,status.stats.cycles,world.refreshes),(Reason.TARGET_REACHED,3,2))
        self.assertEqual(world.bought,['mystic_medal','covenant_bookmark'])   # this model does not list items again after a refresh
        self.assertEqual([item for token,item in world.scans if isinstance(token,tuple)],[])   # never scanned while moving or stale
        self.assertEqual(device.violations,[])
    def test_a_purchase_that_shows_its_result_at_once_is_not_waited_for_and_one_that_lingers_is(self):
        """The result of a purchase is looked at 0.2 s after the buy tap (EAB: 0.7 s): sold at first sight ends the wait.
        A listing that still shows 1/1 that early is not believed: it is read again, and only the third such reading
        after 0.5 s ends the run as refused, as before."""
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=1))
        bought_at=[]
        original=world.on_input
        def noting(kind,*values):
            if kind=='tap' and values[:2]==center(World.BUY): bought_at.append(world.clock.now())
            original(kind,*values)
        world.on_input=noting
        status=run_to_end(world)
        self.assertEqual(world.bought,['mystic_medal']); self.assertEqual(status.stats.gold,280000)
        rest=world.clock.now()-bought_at[0]
        self.assertGreaterEqual(rest,0.8)   # EAB's first look was 0.7 s after the tap: 0.5 s and then the capture
        self.assertLessEqual(rest,4.5)      # the whole rest of the run with the fixed waits before the list is looked at
        refused=World(FakeDevice(),{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=1)); refused.mode='reject'
        status=run_to_end(refused)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_TRANSACTION_UNKNOWN))   # still listed three times after 0.5 s: refused
    def test_the_user_s_real_balances_are_accepted(self):
        """The user's screen of 2026-11-28 reads gold 2,985,147 and skystones 10,115. The first v0.2.2 build refused
        the skystones (the old typed range was 0~3000) and the run failed before anything was bought."""
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=1)); world.balance=(2985147,10115)
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason,world.bought),(RunState.COMPLETED,Reason.TARGET_REACHED,['mystic_medal']))
        self.assertEqual((world.runner.settings.max_gold,world.runner.settings.max_skystones),(2985147,10115))
        self.assertEqual(device.violations,[])
    def test_an_unexpected_exception_is_reported_in_one_line(self):
        """The host stops showing an agent's output once it prints 15 lines in 2 seconds: a traceback printed whole
        hides the one line that names the cause. The task log gets that line (the exception, and where it was
        raised); the traceback goes to the debug file only."""
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=1))
        world.error=RuntimeError('boom')
        with self.assertLogs('eabmobile',level='ERROR') as logged: status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_AGENT))
        self.assertEqual(len(logged.records),1,logged.output)
        self.assertIsNone(logged.records[0].exc_info)   # nothing a stream handler would print a traceback for
        self.assertRegex(logged.output[0],r'^ERROR:eabmobile:내부 오류: RuntimeError: boom \(\w+\.py:\d+ \w+\)$')
    def test_a_still_picture_shown_while_a_refresh_goes_on_is_not_looked_at(self):
        """The user (2026-11-29, after the port got faster): page 1, scanned right after a refresh, was missed. While
        a refresh goes on the game can show a still, other picture of the list for a moment; looked at too early it
        passes for "changed and stopped", and the scan finds nothing on it. EAB's fixed 1.8 s after a refresh is
        what worked on page 1 before, so nothing is looked at sooner."""
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available','covenant_bookmark':'available'},2:{}},settings=ShopSettings(refresh_count=3))
        world.blank_after=1.0
        status=run_to_end(world)
        self.assertEqual((status.reason,status.stats.cycles),(Reason.TARGET_REACHED,3)); self.assertEqual(device.violations,[])
        self.assertEqual([token for token,_ in world.scans if token=='blank'],[])
        self.assertEqual([token for token,_ in world.scans if token in (1,2)],[1,1,2,2]*3)   # both wanted items on both pages, every cycle
    def test_after_a_refresh_nothing_is_looked_at_before_the_measured_wait(self):
        """The user's device (2026-11-29): the list shows itself ready 0.5-0.6 s after the confirmation, 1.0 s when
        it lags. EAB's 1.8 s is cut to 1.3 s, 30 % over the slowest seen; the four signs of a ready list must hold
        all the same, and a list that is not ready by then is waited for longer."""
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=4))
        confirms,scans=[],[]
        original=world.on_input; look=world.find_item
        def noting(kind,*values):
            if kind=='tap' and values[:2]==center(World.CONFIRM): confirms.append(world.clock.now())
            original(kind,*values)
        def recording(frame,item,around=None):
            scans.append((world.clock.now(),frame.image)); return look(frame,item,around)
        world.on_input=noting; world.find_item=recording
        self.assertEqual(run_to_end(world).reason,Reason.TARGET_REACHED)
        self.assertEqual(len(confirms),3)
        first_page_after=[min(t for t,_ in scans if t>confirmed)-confirmed for confirmed in confirms]
        self.assertTrue(all(delay>=1.3 for delay in first_page_after),first_page_after)
        self.assertLess(max(first_page_after),1.6)   # and a list that is ready at once is looked at right after
    def test_after_a_scroll_nothing_is_looked_at_before_eab_s_wait(self):
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=3))
        swipes,scans=[],[]
        original=world.on_input; look=world.find_item
        def noting(kind,*values):
            if kind=='swipe': swipes.append(world.clock.now())
            original(kind,*values)
        def recording(frame,item,around=None):
            scans.append((world.clock.now(),frame.image)); return look(frame,item,around)
        world.on_input=noting; world.find_item=recording
        self.assertEqual(run_to_end(world).reason,Reason.TARGET_REACHED)
        self.assertEqual(len(swipes),3)
        second_page_after=[min(t for t,page in scans if t>swiped and page==2)-swiped for swiped in swipes]
        self.assertTrue(all(delay>=0.8 for delay in second_page_after),second_page_after)   # EAB: 0.5 + 0.3
    def test_the_first_page_is_looked_at_only_once_the_list_has_shown_still(self):
        """The run starts right after the walk reached the shop: the list may still be coming on."""
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=1))
        world.motion=3   # coming on for three looks
        status=run_to_end(world)
        self.assertEqual(world.bought,['mystic_medal'])
        self.assertEqual([token for token,_ in world.scans if isinstance(token,tuple)],[])   # nothing looked for while it moves
    def test_a_list_that_looks_arrived_for_a_moment_and_then_keeps_moving_is_looked_at_only_at_the_end(self):
        device=FakeDevice(); world=World(device,{1:{},2:{'covenant_bookmark':'available'}},settings=ShopSettings(refresh_count=1))
        world.pause_first=4; world.motion=3
        looked=[]
        look=world.find_item
        def recording(frame,item,around=None):
            if frame.image==2 and not world.arrived: looked.append(world.clock.now())
            return look(frame,item,around)
        world.find_item=recording
        status=run_to_end(world)
        self.assertEqual((status.reason,status.stats.covenant),(Reason.TARGET_REACHED,1))
        self.assertEqual(looked,[])
    def _timed(self,world):
        """Records when the confirmation was tapped and when every look for an item happened."""
        confirms,scans=[],[]
        original=world.on_input; look=world.find_item
        def noting(kind,*values):
            if kind=='tap' and values[:2]==center(World.CONFIRM): confirms.append(world.clock.now())
            original(kind,*values)
        def recording(frame,item,around=None):
            scans.append((world.clock.now(),frame.image)); return look(frame,item,around)
        world.on_input=noting; world.find_item=recording
        return confirms,scans
    def test_a_list_that_is_not_ready_once_eab_s_wait_is_over_is_waited_for(self):
        """A device slower than EAB assumed: the refreshed list comes on 2.5 s after the confirmation, EAB waits 1.8.
        The list is looked at for items only once it shows that it is ready: the confirmation gone, its purchase
        buttons on show, another list than before, and still."""
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=2)); world.blank_after=2.5
        confirms,scans=self._timed(world)
        status=run_to_end(world)
        self.assertEqual((status.reason,status.stats.mystic,world.bought),(Reason.TARGET_REACHED,1,['mystic_medal']))
        self.assertEqual([page for _,page in scans if page=='blank'],[])
        first_page_after=min(t for t,page in scans if page==1 and t>confirms[0])-confirms[0]
        self.assertGreaterEqual(first_page_after,2.5); self.assertLess(first_page_after,4.0)
        self.assertEqual(device.violations,[])
    def test_the_refresh_log_says_when_the_list_had_shown_itself_ready(self):
        """EAB's wait is kept; what is learned is how long the refresh really took on this device."""
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=3))
        with self.assertLogs('eabmobile.shop',level='INFO') as logged: run_to_end(world)
        lines=[line for line in logged.output if '상점 갱신' in line]
        self.assertEqual(len(lines),2)
        for line in lines: self.assertRegex(line,r'상점 갱신 \d+회 \(하늘석 \d+\) — 목록은 0\.[0-9]초에 준비됨$',line)
    def test_the_scroll_log_says_when_the_list_had_shown_itself_ready(self):
        """The wait after a swipe (EAB's 0.8 s) has no measurement from the user's device yet, so it is not cut:
        one line per scroll says how long the list took to show itself ready, counted from the swipe."""
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=3))
        with self.assertLogs('eabmobile.shop',level='INFO') as logged: run_to_end(world)
        lines=[line for line in logged.output if '스크롤 — 목록' in line]
        self.assertEqual(len(lines),3)   # one per cycle
        for line in lines: self.assertRegex(line,r'스크롤 — 목록은 [0-9.]+초에 준비됨$',line)
        self.assertTrue(all(float(re.search(r'목록은 ([0-9.]+)초',line).group(1))<0.8 for line in lines),lines)   # ready at once, and EAB's wait is kept all the same
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=3)); world.motion=3   # moving for three looks
        with self.assertLogs('eabmobile.shop',level='INFO') as logged: run_to_end(world)
        lines=[line for line in logged.output if '스크롤 — 목록' in line]
        self.assertEqual(len(lines),3)
        for line in lines: self.assertGreaterEqual(float(re.search(r'목록은 ([0-9.]+)초',line).group(1)),0.3)   # what this device needed, not the fixed wait
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=3)); world.swipe_pause=2; world.motion=3   # arrived for two looks, then moving
        with self.assertLogs('eabmobile.shop',level='INFO') as logged: run_to_end(world)
        lines=[line for line in logged.output if '스크롤 — 목록' in line]
        self.assertEqual(len(lines),3)
        for line in lines: self.assertGreaterEqual(float(re.search(r'목록은 ([0-9.]+)초',line).group(1)),0.5),lines   # not the moment it merely looked arrived
    def test_the_scroll_log_names_what_a_list_that_never_shows_itself_ready_lacks(self):
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=2)); world.never_ready=True
        with self.assertLogs('eabmobile.shop',level='INFO') as logged: run_to_end(world)
        lines=[line for line in logged.output if '스크롤 — 목록' in line]
        self.assertEqual(len(lines),2)
        for line in lines: self.assertRegex(line,r'스크롤 — 목록 준비 신호 없음\(구입 단추\)$',line)
    def test_a_list_that_never_shows_itself_ready_is_looked_at_after_the_extra_wait_with_a_warning(self):
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=2)); world.never_ready=True
        confirms,scans=self._timed(world)
        with self.assertLogs('eabmobile.shop',level='WARNING') as logged: status=run_to_end(world)
        self.assertEqual((status.reason,world.bought),(Reason.TARGET_REACHED,['mystic_medal']))
        first_page_after=min(t for t,page in scans if page==1 and t>confirms[0])-confirms[0]
        self.assertGreaterEqual(first_page_after,1.0+3.0)   # the wait (1.0 after the tap's 0.3) and then 3.0 more
        self.assertTrue(any('목록 준비 신호' in line and '구입 단추' in line for line in logged.output),logged.output)
        self.assertEqual(device.violations,[])
    def test_session_start_snapshot_records_settings(self):
        world=World(FakeDevice(),{1:{},2:{}},settings=ShopSettings(refresh_count=1,max_gold=7))
        run_to_end(world)
        start=[r for r in world.journal.read() if r.get('event')=='start'][0]
        self.assertEqual((start['session'],start['settings']['max_gold']),(world.runner.status.session,7))

if __name__=='__main__': unittest.main()
