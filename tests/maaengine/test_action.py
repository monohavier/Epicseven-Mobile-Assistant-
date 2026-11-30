"""End to end on the real engine: the shipped pipeline, templates, SecretShopSlice and journal."""
import json, sys, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests'/'maaengine')); sys.path.insert(0,str(ROOT/'resource-project'/'agent'))
try:
    import numpy as np
    from harness import DATA, Engine, ScriptedShop, background, fast_timings, host_patches
    from eabmobile.maa.action import EnterLobby, GamePrepare, SecretShopSlice, ShopNavigate
    from eabmobile.maa.perception import MaaShopPerception
    from eabmobile.settings import ShopSettings
    from eabmobile.shop import runner as runner_module
    WHY=None if DATA.exists() else 'run tools/convert_templates.py first'
except ImportError as exc:
    np=None; WHY=str(exc)

@unittest.skipUnless(np is not None and WHY is None,WHY or '.venv with maafw and numpy required')
class ActionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        root=Path(self.tmp.name)
        self.engine=Engine(background())
        self.shop=ScriptedShop(self.engine.device)
        self.engine.resource.register_custom_action('GamePrepare',GamePrepare())
        self.engine.resource.register_custom_action('SecretShopSlice',SecretShopSlice(data_dir=root,log_path=root/'eabmobile.log'))
        self.engine.resource.register_custom_action('ShopNavigate',ShopNavigate())  # the shop is open here: it only looks once
        self.engine.resource.register_custom_action('EnterLobby',EnterLobby())
        self.journal=root/'config'/'eabmobile'/'journal.jsonl'; self.log=root/'eabmobile.log'
        patcher=patch.object(runner_module,'Timings',fast_timings); patcher.start(); self.addCleanup(patcher.stop)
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
        job=self.engine.tasker.post_task('SecretShopPrepare',patches or [])
        for _ in range(2000):
            if condition(): break
            time.sleep(0.005)
        return job
    def test_one_cycle_buys_on_both_pages_and_completes(self):
        detail=self.engine.run('SecretShopLaunch',host_patches(refresh_count=1))
        self.assertTrue(detail.status.succeeded)
        self.assertEqual(self.shop.bought,['mystic_medal','covenant_bookmark']); self.assertEqual(self.shop.refreshes,0)
        self.assertEqual(self.engine.device.clicks()[:3],[(991,328),(631,519),(320,360)])
        self.assertEqual(self.engine.device.inputs[3][0],'swipe')
        finish=self.sessions()[-1]['result']
        self.assertEqual((finish['state'],finish['reason'],finish['stats']['gold']),( 'COMPLETED','TARGET_REACHED',464000))
        self.assertEqual(sorted((t['item'],t['status']) for t in self.transactions()),[('covenant_bookmark','confirmed'),('mystic_medal','confirmed')])
        self.assertIn('[EAB] COMPLETED TARGET_REACHED',self.log.read_text(encoding='utf-8'))
    def test_a_resized_capture_still_buys_everything(self):
        """Icons on a capture MaaFramework resized to 720P score about the 0.95 threshold at full size; the
        half-size fallback and the rest of the purchase must carry the run through unchanged."""
        self.shop=ScriptedShop(self.engine.device,resample=1.5)
        detail=self.engine.run('SecretShopLaunch',host_patches(refresh_count=1))
        self.assertTrue(detail.status.succeeded)
        self.assertEqual(self.shop.bought,['mystic_medal','covenant_bookmark'])
        finish=self.sessions()[-1]['result']
        self.assertEqual((finish['state'],finish['reason']),( 'COMPLETED','TARGET_REACHED'))
        self.assertEqual(sorted((t['item'],t['status']) for t in self.transactions()),[('covenant_bookmark','confirmed'),('mystic_medal','confirmed')])
        for scale in (1.2,1.3333,1.7778,2.0):
            self.shop=ScriptedShop(self.engine.device,resample=scale)
            detail=self.engine.run('SecretShopLaunch',host_patches(refresh_count=1))
            self.assertTrue(detail.status.succeeded,f'resample {scale}: {detail.status} {self.sessions()[-1]["result"]["reason"]}')
            self.assertEqual(self.shop.bought,['mystic_medal','covenant_bookmark'],f'resample {scale}')
    def test_switched_off_item_is_not_bought(self):
        self.assertTrue(self.engine.run('SecretShopLaunch',host_patches(covenant=False)).status.succeeded)
        self.assertEqual(self.shop.bought,['mystic_medal'])
    def test_the_gold_read_from_the_header_ends_the_run_before_a_purchase_it_cannot_afford(self):
        """No limit is typed: the gold the header shows (100,000) is the run's, and a medal costs 280,000."""
        self.shop=ScriptedShop(self.engine.device,gold=100000)
        self.assertTrue(self.engine.run('SecretShopLaunch',host_patches()).status.succeeded)
        self.assertEqual(self.shop.bought,[]); self.assertEqual(self.engine.device.clicks(),[])
        finish=self.sessions()[-1]['result']; self.assertEqual((finish['state'],finish['reason']),( 'COMPLETED','GOLD_LIMIT'))
        self.assertEqual(self.sessions()[0]['settings']['max_gold'],100000)
    def test_the_balances_read_from_the_header_are_the_run_s_limits_and_are_recorded(self):
        self.shop=ScriptedShop(self.engine.device,gold=2985147,skystones=10)
        self.assertTrue(self.engine.run('SecretShopLaunch',host_patches(refresh_count=1)).status.succeeded)
        self.assertEqual(self.shop.bought,['mystic_medal','covenant_bookmark'])
        start=self.sessions()[0]['settings']
        self.assertEqual((start['max_gold'],start['max_skystones'],start['refresh_count'],start['verify_retries']),(2985147,10,1,3))
    def test_a_header_that_cannot_be_read_ends_the_run_before_anything_is_spent(self):
        self.shop=ScriptedShop(self.engine.device,header=False)
        detail=self.engine.run('SecretShopLaunch',host_patches(refresh_count=5))
        self.assertTrue(detail.status.failed)
        self.assertEqual(self.shop.bought,[]); self.assertEqual(self.engine.device.inputs,[])
        finish=self.sessions()[-1]['result']; self.assertEqual((finish['state'],finish['reason']),( 'FAILED','ERR_RECOGNITION'))
        self.assertIn('잔액을 읽지 못했습니다',finish['detail'])
    def test_with_the_reading_switched_off_the_typed_limits_run_the_shop_and_the_header_is_not_read(self):
        """v0.2.19 (user: the header's skystones and gold were misread and the run stopped). With 잔액 자동 인식 off and the
        two limits typed, they are the run's: a header that cannot be read does not end it, and what was typed is recorded.
        With the switch on (the default) the typed limits change nothing: the header is read as before."""
        self.shop=ScriptedShop(self.engine.device,header=False)
        detail=self.engine.run('SecretShopLaunch',host_patches(refresh_count=1,auto=False,skystones=300,gold=2500000))
        self.assertTrue(detail.status.succeeded,detail.status)
        self.assertEqual(self.shop.bought,['mystic_medal','covenant_bookmark'])
        start=self.sessions()[0]['settings']
        self.assertEqual((start['auto_balance'],start['max_gold'],start['max_skystones'],start['refresh_count']),(False,2500000,300,1))
        self.shop=ScriptedShop(self.engine.device,header=False)
        detail=self.engine.run('SecretShopLaunch',host_patches(refresh_count=1,auto=False,skystones=300,gold=100000))   # under the first price
        self.assertTrue(detail.status.succeeded,detail.status)
        self.assertEqual(self.shop.bought,[]); self.assertEqual(self.sessions()[-1]['result']['reason'],'GOLD_LIMIT')
        self.shop=ScriptedShop(self.engine.device,header=False)
        detail=self.engine.run('SecretShopLaunch',host_patches(refresh_count=1,auto=True,skystones=300,gold=2500000))
        self.assertTrue(detail.status.failed)
        self.assertEqual(self.sessions()[-1]['result']['reason'],'ERR_RECOGNITION'); self.assertEqual(self.shop.bought,[])
        self.assertIn('잔액을 읽지 못했습니다',self.sessions()[-1]['result']['detail'])   # the reading was attempted: it ends before a session records its settings
    def test_a_refused_purchase_fails_the_task(self):
        self.shop.mode='reject'
        detail=self.engine.run('SecretShopLaunch',host_patches())
        self.assertTrue(detail.status.failed)
        self.assertEqual(self.shop.bought,['mystic_medal'])
        self.assertEqual([(t['item'],t['status']) for t in self.transactions()],[('mystic_medal','rejected')])
        self.assertIn('[EAB] FAILED ERR_TRANSACTION_UNKNOWN',self.log.read_text(encoding='utf-8'))
    def test_settings_travel_through_the_option_nodes(self):
        self.engine.run('SecretShopLaunch',host_patches(mystic=False))
        self.assertEqual(self.sessions()[0]['settings']['buy_mystic'],False)
        self.assertEqual(self.sessions()[0]['settings']['refresh_count'],1)
        self.assertEqual(self.shop.bought,['covenant_bookmark'])
    def test_defaults_apply_when_no_option_is_selected(self):
        job=self.run_until(lambda: self.shop.refreshes>=1)
        self.engine.tasker.post_stop().wait(); job.wait()
        self.assertEqual(self.sessions()[0]['settings'],{**ShopSettings().as_dict(),'max_gold':2000000,'max_skystones':300})   # the limits are what the header showed
        self.assertEqual(self.sessions()[-1]['result']['reason'],'USER_STOP')
    def test_each_refresh_log_says_when_the_list_had_shown_itself_ready(self):
        """The signs of a ready list are read on the real engine (the confirmation gone, the list's buttons on show,
        another list than before, still), and EAB's wait is kept whatever they say."""
        import logging
        with self.assertLogs('eabmobile.shop',level='INFO') as logged:
            self.assertTrue(self.engine.run('SecretShopLaunch',host_patches(refresh_count=3)).status.succeeded)
        lines=[line for line in logged.output if '상점 갱신' in line]
        self.assertEqual(len(lines),2)
        for line in lines: self.assertRegex(line,r'상점 갱신 \d+회 \(하늘석 \d+\) — 목록은 [0-9.]+초에 준비됨$',line)
    def test_stop_ends_the_run_and_nothing_is_sent_afterwards(self):
        job=self.run_until(lambda: len(self.shop.bought)>=1,host_patches(refresh_count=100))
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
        with patch.object(runner_module,'PAID_SLICE_SECONDS',0.0):
            self.assertTrue(self.engine.run('SecretShopLaunch',host_patches(refresh_count=3)).status.succeeded)
        finish=self.sessions()[-1]['result']
        self.assertEqual((finish['reason'],finish['stats']['cycles'],finish['stats']['refreshes']),('TARGET_REACHED',3,2))
        self.assertEqual(self.shop.refreshes,2)
    def test_an_exception_inside_the_action_fails_the_task(self):
        with patch.object(MaaShopPerception,'find_button',side_effect=RuntimeError('boom')):
            detail=self.engine.run('SecretShopLaunch',host_patches())
        self.assertTrue(detail.status.failed)
        self.assertEqual(self.engine.device.clicks(),[])
        finish=self.sessions()[-1]['result']; self.assertEqual((finish['state'],finish['reason']),( 'FAILED','ERR_AGENT'))
    def test_game_prepare_finds_the_game_and_targets_720p(self):
        """On a 1080p display: the detected package reaches StartApp, captures shrink to 1280x720 and taps land on raw pixels."""
        big=Engine(np.zeros((1080,1920,3),np.uint8)); controller=big.tasker.controller
        big.resource.register_custom_action('GamePrepare',GamePrepare()); big.resource.register_custom_action('EnterLobby',EnterLobby())
        controller.set_screenshot_target_short_side(1080)
        self.assertEqual(controller.post_screencap().wait().get().shape,(1080,1920,3))
        # The launch goes on to wait for the title prompt; a blank screen has none, so the wait is cut short here.
        with patch('eabmobile.maa.action._installed_packages',lambda: 'package:com.android.chrome\npackage:com.example.epic7.onestore\n'), \
             patch.object(EnterLobby,'timeout',0.3):
            detail=big.run('GameLaunchPrepare')
        self.assertTrue(detail.status.succeeded)
        self.assertEqual(big.device.start_app_intents,['com.example.epic7.onestore'])
        self.assertEqual(controller.post_screencap().wait().get().shape,(720,1280,3))
        controller.post_click(640,360).wait()
        # A screen without a word (this black one) is tapped in the middle to wake hidden labels: every tap lands on
        # the raw pixel the 720P point (640, 360) maps to.
        self.assertTrue(big.device.clicks()); self.assertEqual(set(big.device.clicks()),{(960,540)})
    def test_game_prepare_keeps_the_default_package_when_none_is_found(self):
        with patch('eabmobile.maa.action._installed_packages',lambda: 'package:com.android.chrome\n'), patch.object(EnterLobby,'timeout',0.3):
            self.assertTrue(self.engine.run('GameLaunchPrepare').status.succeeded)
        self.assertEqual(self.engine.device.start_app_intents,['com.stove.epic7.google'])
    def test_a_second_run_starts_a_new_session(self):
        self.engine.run('SecretShopLaunch',host_patches())
        self.shop=ScriptedShop(self.engine.device)
        self.engine.run('SecretShopLaunch',host_patches())
        sessions=self.sessions()
        self.assertEqual([record['event'] for record in sessions],['start','finish','start','finish'])
        self.assertNotEqual(sessions[0]['session'],sessions[2]['session'])
        self.assertEqual(len(self.transactions()),4)

if __name__=='__main__': unittest.main()
