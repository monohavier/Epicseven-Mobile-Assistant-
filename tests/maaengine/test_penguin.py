"""End to end on the real engine: the shipped penguin pipeline, templates, PenguinSlice and journal, replaying
EAB's real English captures. The click sequences are EAB's own (tests/test_penguin_visual_anchors.py at v1.7.8)."""
import json, sys, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests'/'maaengine')); sys.path.insert(0,str(ROOT/'resource-project'/'agent'))
try:
    import numpy as np
    from harness import FIXTURE_PENGUIN, Engine, ScriptedPenguin, background, fast_timings
    from eabmobile.maa.action import GamePrepare, PenguinSlice
    from eabmobile.maa.penguin_perception import MaaPenguinPerception
    from eabmobile.penguin import runner as runner_module
    from eabmobile.penguin.settings import PenguinSettings, PenguinTimings
    WHY=None if FIXTURE_PENGUIN.exists() else 'copy EAB tests/fixtures/penguin/english_shop_20261024.npz into tests/maaengine/fixtures/'
except ImportError as exc:
    np=None; WHY=str(exc)

# EAB's click points: the egg's purchase button, Max, the popup's Buy, and the close arrow it draws at (600, 500)
LIST,MAX,FINAL,CLOSE=(115,536),(908,473),(614,590),(612,508)

def host_patches(cycle_count=10):
    """MaaFwApp 가 태스크에 넘기는 것: 선택된 옵션 값의 덮어쓰기 객체 하나."""
    return [{'PenguinBegin':{'custom_action_param':{'cycle_count':cycle_count}}}]

@unittest.skipUnless(np is not None and WHY is None,WHY or '.venv with maafw and numpy required')
class PenguinActionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        root=Path(self.tmp.name)
        self.engine=Engine(background())
        self.engine.resource.register_custom_action('GamePrepare',GamePrepare())
        self.engine.resource.register_custom_action('PenguinSlice',PenguinSlice(data_dir=root,log_path=root/'eabmobile.log'))
        self.journal=root/'config'/'eabmobile'/'journal.jsonl'; self.log=root/'eabmobile.log'
        patcher=patch.object(runner_module,'PenguinTimings',lambda: fast_timings(PenguinTimings)); patcher.start(); self.addCleanup(patcher.stop)
    def world(self,**options):
        """EAB's captures as the screen: the Penguin Nest tab, the purchase popup, a result popup with the close arrow."""
        self.shop=ScriptedPenguin(self.engine.device,**options)
        self.assertEqual((self.shop.BUY,self.shop.MAX,self.shop.FINAL,self.shop.CLOSE),(LIST,MAX,FINAL,CLOSE))
        return self.shop
    def records(self):
        text=self.journal.read_text(encoding='utf-8') if self.journal.exists() else ''
        return [json.loads(line) for line in text.splitlines()]
    def sessions(self): return [record for record in self.records() if record.get('event')]
    def transactions(self):
        last={}
        for record in self.records():
            if record.get('tx'): last[record['tx']]={**last.get(record['tx'],{}),**record}
        return list(last.values())
    def run_until(self,condition,patches=None):
        job=self.engine.tasker.post_task('PenguinLaunch',patches or [])
        for _ in range(4000):
            if condition(): break
            time.sleep(0.005)
        return job
    def test_cycle_at_fifty_skips_max_and_clicks_currency(self):
        self.world()
        detail=self.engine.run('PenguinLaunch',host_patches(cycle_count=1))
        self.assertTrue(detail.status.succeeded)
        self.assertEqual(self.engine.device.clicks(),[LIST,FINAL,CLOSE]); self.assertEqual(self.shop.bought,1)
        finish=self.sessions()[-1]['result']
        self.assertEqual((finish['state'],finish['reason'],finish['stats']),( 'COMPLETED','TARGET_REACHED',{'purchased':1,'attempts':1,'uncertain':0}))
        self.assertEqual([(t['item'],t['status'],t['cost_gold'],t['cost_skystones']) for t in self.transactions()],[('penguin_egg','confirmed',0,0)])
        self.assertIn('[EAB] COMPLETED TARGET_REACHED · 펭귄 구매 1회 · 구매 시도 1회',self.log.read_text(encoding='utf-8'))
    def test_cycle_below_fifty_clicks_anchored_max_then_currency(self):
        self.world(at_maximum=False)
        self.assertTrue(self.engine.run('PenguinLaunch',host_patches(cycle_count=2)).status.succeeded)
        self.assertEqual(self.engine.device.clicks(),[LIST,MAX,FINAL,CLOSE]*2); self.assertEqual(self.shop.bought,2)
    def test_a_close_tap_the_game_did_not_take_is_made_again(self):
        """v0.2.22 (user: the run stopped at the touch after a purchase, depending on how fast the game took it). The game
        takes no notice of the first close tap: the completion popup outlives it, the list does not come back, and the
        arrow is tapped again. Both purchases are made and nothing twice."""
        self.world(at_maximum=True,close_ignored=1)
        detail=self.engine.run('PenguinLaunch',host_patches(cycle_count=2))
        self.assertTrue(detail.status.succeeded,detail.status)
        self.assertEqual(self.engine.device.clicks(),[LIST,FINAL,CLOSE,CLOSE]+[LIST,FINAL,CLOSE]); self.assertEqual(self.shop.bought,2)
        finish=self.sessions()[-1]['result']
        self.assertEqual((finish['state'],finish['reason'],finish['stats']),( 'COMPLETED','TARGET_REACHED',{'purchased':2,'attempts':2,'uncertain':0}))
        self.assertEqual([(t['item'],t['status']) for t in self.transactions()],[('penguin_egg','confirmed')]*2)
    def test_a_popup_that_will_not_close_ends_the_run_with_what_was_bought_counted(self):
        """v0.2.22. Three close taps in all, then the run ends; the purchase it confirmed is counted and the record says confirmed."""
        self.world(at_maximum=True,close_ignored=99)
        with self.assertLogs('eabmobile.penguin',level='WARNING') as logged:
            detail=self.engine.run('PenguinLaunch',host_patches(cycle_count=3))
        self.assertTrue(detail.status.failed)
        self.assertEqual(self.engine.device.clicks(),[LIST,FINAL]+[CLOSE]*3); self.assertEqual(self.shop.bought,1)
        self.assertEqual(sum('닫히지 않아 닫기를 다시 누릅니다' in line for line in logged.output),2)
        finish=self.sessions()[-1]['result']
        self.assertEqual((finish['state'],finish['reason'],finish['stats']),( 'FAILED','ERR_RECOGNITION',{'purchased':1,'attempts':1,'uncertain':0}))
        self.assertIn('구매 완료 팝업이 닫히지',finish['detail'])
        self.assertEqual([(t['item'],t['status']) for t in self.transactions()],[('penguin_egg','confirmed')])
    def test_failed_max_change_never_clicks_final_purchase(self):
        self.world(at_maximum=False,max_works=False)
        detail=self.engine.run('PenguinLaunch',host_patches(cycle_count=1))
        self.assertTrue(detail.status.failed)
        self.assertEqual(self.engine.device.clicks(),[LIST,MAX]); self.assertEqual(self.shop.bought,0)
        self.assertEqual(self.transactions(),[])
        finish=self.sessions()[-1]['result']; self.assertEqual((finish['state'],finish['reason']),( 'FAILED','ERR_RECOGNITION'))
    def test_unreadable_result_is_recorded_and_ends_the_run(self):
        """The final Buy went out and no result popup came: uncertain in the journal, the task fails, nothing else is tapped."""
        self.world(result=False)
        detail=self.engine.run('PenguinLaunch',host_patches(cycle_count=3))
        self.assertTrue(detail.status.failed)
        self.assertEqual(self.engine.device.clicks(),[LIST,FINAL]); self.assertEqual(self.shop.bought,1)
        self.assertEqual([(t['item'],t['status']) for t in self.transactions()],[('penguin_egg','uncertain')])
        finish=self.sessions()[-1]['result']
        self.assertEqual((finish['state'],finish['reason'],finish['stats']['uncertain']),( 'FAILED','ERR_TRANSACTION_UNKNOWN',1))
        self.assertIn('[EAB] FAILED ERR_TRANSACTION_UNKNOWN',self.log.read_text(encoding='utf-8'))
    def test_prepare_launches_the_game_then_runs_the_option_values(self):
        self.world()
        self.assertTrue(self.engine.run('PenguinPrepare',host_patches(cycle_count=1)).status.succeeded)
        self.assertEqual(self.engine.device.start_app_intents,['com.stove.epic7.google']); self.assertEqual(self.shop.bought,1)
        self.assertEqual(self.sessions()[0]['settings'],{'cycle_count':1})
    def test_defaults_apply_when_no_option_is_selected(self):
        self.world()
        job=self.run_until(lambda: self.shop.bought>=2)
        self.assertEqual(self.sessions()[0]['settings'],PenguinSettings().as_dict())
        self.assertTrue(self.engine.tasker.post_stop().wait().succeeded); job.wait()
        self.assertEqual(self.sessions()[-1]['result']['reason'],'USER_STOP')
    def test_stop_ends_the_run_and_nothing_is_sent_afterwards(self):
        self.world()
        job=self.run_until(lambda: self.shop.bought>=1,host_patches(cycle_count=100))
        requested=time.monotonic()
        self.assertTrue(self.engine.tasker.post_stop().wait().succeeded)
        job.wait()
        settled=time.monotonic(); sent=len(self.engine.device.inputs); time.sleep(0.3)
        self.assertEqual(len(self.engine.device.inputs),sent)
        # An input that was already posted when the stop arrived may still land; nothing may be posted afterwards.
        self.assertLessEqual(sum(1 for moment,_ in self.engine.device.timeline if moment>requested),1)
        self.assertLess(settled-requested,2.0)
        print(f'\nstop observed and task ended {settled-requested:.3f}s after the request, {sum(1 for moment,_ in self.engine.device.timeline if moment>requested)} input(s) in flight')
        finish=self.sessions()[-1]['result']
        self.assertEqual((finish['state'],finish['reason']),( 'CANCELLED','USER_STOP'))
        self.assertFalse(self.engine.tasker.running)
    def test_slice_boundaries_re_enter_through_the_pipeline(self):
        self.world()
        with patch.object(runner_module,'SLICE_SECONDS',0.0):
            self.assertTrue(self.engine.run('PenguinLaunch',host_patches(cycle_count=3)).status.succeeded)
        finish=self.sessions()[-1]['result']
        self.assertEqual((finish['reason'],finish['stats']['purchased']),('TARGET_REACHED',3)); self.assertEqual(self.shop.bought,3)
    def test_not_on_the_penguin_nest_tab_taps_nothing(self):
        detail=self.engine.run('PenguinLaunch',host_patches(cycle_count=1))
        self.assertTrue(detail.status.failed)
        self.assertEqual(self.engine.device.clicks(),[])
        finish=self.sessions()[-1]['result']; self.assertEqual((finish['state'],finish['reason']),( 'FAILED','ERR_UNKNOWN_SCREEN'))
    def test_an_exception_inside_the_action_fails_the_task(self):
        self.world()
        with patch.object(MaaPenguinPerception,'find_egg',side_effect=RuntimeError('boom')):
            detail=self.engine.run('PenguinLaunch',host_patches(cycle_count=1))
        self.assertTrue(detail.status.failed)
        self.assertEqual(self.engine.device.clicks(),[])
        finish=self.sessions()[-1]['result']; self.assertEqual((finish['state'],finish['reason']),( 'FAILED','ERR_AGENT'))
    def test_a_second_run_starts_a_new_session(self):
        self.world()
        self.engine.run('PenguinLaunch',host_patches(cycle_count=1))
        self.world()
        self.engine.run('PenguinLaunch',host_patches(cycle_count=1))
        sessions=self.sessions()
        self.assertEqual([record['event'] for record in sessions],['start','finish','start','finish'])
        self.assertNotEqual(sessions[0]['session'],sessions[2]['session'])
        self.assertEqual([t['status'] for t in self.transactions()],['confirmed','confirmed'])

if __name__=='__main__': unittest.main()
