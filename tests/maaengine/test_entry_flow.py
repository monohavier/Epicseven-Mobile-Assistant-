"""Getting into the game and to the secret shop by reading the screen, on the real engine: the shipped OCR models,
EnterLobby, ShopNavigate, and the secret shop run that follows. The screens are text drawn with the system fonts;
reading Hangul needs the Korean model (resource/model/ocr/ko), which is what these tests exercise."""
import json, sys, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests'/'maaengine')); sys.path.insert(0,str(ROOT/'resource-project'/'agent'))
try:
    import numpy as np
    from harness import DATA, TEXT_FONTS, Engine, ScriptedEntry, ScriptedShop, background, center, fast_timings, frame_of, host_patches, text_screen
    from eabmobile.maa.action import EnterLobby, GamePrepare, SecretShopSlice, ShopNavigate
    from eabmobile.maa.ocr import MaaOcr
    from eabmobile.shop import runner as runner_module
    WHY=None if DATA.exists() else 'run tools/convert_templates.py first'
except ImportError as exc:
    np=None; WHY=str(exc)
WHY=WHY or next((f'{path} is missing' for path in TEXT_FONTS if not Path(path).is_file()),None)


def grown(box,n=4):
    x,y,w,h=box; return (x-n,y-n,w+2*n,h+2*n)


def journal_of(root):
    """The journal's session records, last first: (state, reason) of every finished one, newest first."""
    path=root/'config'/'eabmobile'/'journal.jsonl'
    records=[json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()] if path.exists() else []
    return [record['result'] for record in records if record.get('event')=='finish']


@unittest.skipUnless(np is not None and WHY is None,WHY or '.venv with maafw and numpy required')
class EntryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.engine=Engine(background())
        actions=(('GamePrepare',GamePrepare()),('EnterLobby',EnterLobby()),('ShopNavigate',ShopNavigate()),
                 ('SecretShopSlice',SecretShopSlice(data_dir=self.root,log_path=self.root/'eabmobile.log')))
        for name,action in actions: self.engine.resource.register_custom_action(name,action)
        patcher=patch.object(runner_module,'Timings',fast_timings); patcher.start(); self.addCleanup(patcher.stop)
        # The entry actions read the screen once a second and tap the same text again after three; faster here.
        for kind in (EnterLobby,ShopNavigate):
            for name,value in (('interval',0.25),('retap',0.5)): patcher=patch.object(kind,name,value); patcher.start(); self.addCleanup(patcher.stop)
    def ocr(self):
        return MaaOcr(lambda kind,param,image: self.engine.tasker.post_recognition(kind,param,image).wait().get().nodes[0].recognition)
    def enter(self,first,prompt_taps=1):
        entry=ScriptedEntry(self.engine.device,first=first,prompt_taps=prompt_taps); self.entry=entry; return entry
    def finished(self,job): job.wait(); return job.get()

    def test_the_korean_model_reads_the_prompt_and_the_lobby(self):
        ocr=self.ocr(); entry=self.enter('lobby')
        for screen,expected in (('title',['Epic Seven','Tap to start']),('lobby',['영웅','상점']),
                                ('direct',['영웅','비밀상점']),('tabs',['상점','비밀상점'])):
            image,boxes=entry.screens[screen]
            lines=ocr.lines(frame_of(image).image,model='ko')
            self.assertEqual([line.text for line in lines],expected,screen)
            self.assertTrue(all(line.score>=0.9 for line in lines),[(line.text,line.score) for line in lines])
            for line,box in zip(lines,boxes):
                self.assertTrue(ScriptedEntry.hit(line.center,box),(screen,line.text,line.box,box))  # a tap on the line's centre lands on it
    def test_the_price_model_alone_cannot_read_the_lobby(self):
        """Why a second model ships: the English recognition model that reads prices has no Hangul in its dictionary."""
        image,_=text_screen(ScriptedEntry.SCREENS['lobby'])
        read=[line.text for line in self.ocr().lines(frame_of(image).image)]
        self.assertEqual([''.join(text.split()) for text in read].count('상점'),0,read)

    def test_launch_taps_the_title_prompt_and_ends_in_the_lobby(self):
        entry=self.enter('title')
        detail=self.finished(self.engine.tasker.post_task('GameLaunchPrepare'))
        self.assertTrue(detail.status.succeeded,detail.status)
        self.assertEqual(entry.state,'lobby')
        clicks=self.engine.device.clicks()
        self.assertEqual(len(clicks),1,clicks)
        self.assertTrue(ScriptedEntry.hit(clicks[0],entry.line('title','Tap to start')),clicks)
    def test_launch_taps_nothing_when_the_lobby_is_already_there(self):
        entry=self.enter('lobby')
        self.assertTrue(self.finished(self.engine.tasker.post_task('GameLaunchPrepare')).status.succeeded)
        self.assertEqual(self.engine.device.clicks(),[]); self.assertEqual(entry.state,'lobby')
    def test_launch_wakes_the_idle_lobby_with_one_tap_in_the_middle_of_the_screen(self):
        """The lobby hides its labels after a while and shows only the picture; a tap brings them back."""
        entry=self.enter('idle')
        with self.assertLogs('eabmobile.entry',level='INFO') as captured:
            self.assertTrue(self.finished(self.engine.tasker.post_task('GameLaunchPrepare')).status.succeeded)
        self.assertEqual(entry.state,'lobby')
        self.assertEqual(self.engine.device.clicks(),[(640,360)])
        self.assertIn('로비에 있습니다','\n'.join(captured.output))
    def test_launch_taps_nothing_on_a_screen_whose_text_leads_nowhere(self):
        """A wake-up tap is for a screen without a single word; a screen with text is never tapped blindly."""
        entry=self.enter('blank'); entry.screens['blank']=text_screen([('퀘스트',400,300),('메일',800,300)],seed=51)
        with patch.object(EnterLobby,'timeout',1.0):
            self.assertTrue(self.finished(self.engine.tasker.post_task('GameLaunchPrepare')).status.succeeded)
        self.assertEqual(self.engine.device.clicks(),[])
    def test_launch_taps_again_while_the_prompt_stays(self):
        entry=self.enter('title',prompt_taps=2)
        self.assertTrue(self.finished(self.engine.tasker.post_task('GameLaunchPrepare')).status.succeeded)
        self.assertEqual(entry.state,'lobby')
        clicks=self.engine.device.clicks()
        self.assertEqual(len(clicks),2,clicks)
        self.assertTrue(all(ScriptedEntry.hit(click,entry.line('title','Tap to start')) for click in clicks),clicks)
    def test_launch_taps_the_prompt_at_most_three_times_and_then_gives_up(self):
        entry=self.enter('title',prompt_taps=99)  # the lobby never comes
        with patch.object(EnterLobby,'timeout',4.0):
            start=time.monotonic(); self.assertTrue(self.finished(self.engine.tasker.post_task('GameLaunchPrepare')).status.succeeded)
        self.assertLess(time.monotonic()-start,20.0)
        self.assertEqual(len(self.engine.device.clicks()),3,self.engine.device.clicks())
    def test_launch_taps_only_the_middle_on_a_screen_without_any_text_and_then_gives_up(self):
        """A screen without a word may be the lobby with its labels hidden: it is tapped in the middle (to bring them
        back), never anywhere else, and at the most three times."""
        self.enter('blank')
        with patch.object(EnterLobby,'timeout',4.0):
            self.assertTrue(self.finished(self.engine.tasker.post_task('GameLaunchPrepare')).status.succeeded)
        clicks=self.engine.device.clicks()
        self.assertEqual(clicks,[(640,360)]*len(clicks)); self.assertLessEqual(len(clicks),3)
    def test_what_the_screen_said_is_in_the_log_once_while_the_screen_stays(self):
        """The app's own log tells what was read and what was tapped, so nobody has to ask for a device log."""
        self.enter('title',prompt_taps=99)  # the prompt is read and tapped, and stays: the lobby never comes
        with patch.object(EnterLobby,'timeout',2.0), self.assertLogs('eabmobile.entry',level='INFO') as captured:
            self.finished(self.engine.tasker.post_task('GameLaunchPrepare'))
        text='\n'.join(captured.output)
        self.assertIn("화면 글자: ['Epic Seven', 'Tap to start']",text)
        self.assertEqual(text.count('화면 글자:'),1,text)  # the same screen is not reported again on every read
        self.assertRegex(text,r'Tap 문구" \(\d+, \d+\) 를 누릅니다')
        self.assertIn('2초 동안 로비를 찾지 못했습니다',text)

    def test_shop_run_walks_in_from_the_title_screen(self):
        """Three taps on read text (the prompt, the lobby's shop, the secret shop tab), then exactly the run a
        secret shop that is already open gets."""
        ScriptedShop(self.engine.device)
        self.assertTrue(self.finished(self.engine.tasker.post_task('SecretShopLaunch',host_patches(refresh_count=1))).status.succeeded)
        already_open=self.engine.device.clicks()
        self.assertEqual(len(already_open),6,already_open)  # on each page: the item, the purchase, a neutral tap
        entry=self.enter('title')
        detail=self.finished(self.engine.tasker.post_task('SecretShopLaunch',host_patches(refresh_count=1)))
        self.assertTrue(detail.status.succeeded,detail.status)
        clicks=self.engine.device.clicks()[len(already_open):]
        self.assertEqual(len(clicks),len(already_open)+3,clicks)
        self.assertTrue(ScriptedEntry.hit(clicks[0],entry.line('title','Tap to start')),clicks[:3])
        self.assertTrue(ScriptedEntry.hit(clicks[1],entry.line('lobby','상점')),clicks[:3])
        self.assertTrue(ScriptedEntry.hit(clicks[2],entry.line('tabs','비밀 상점')),clicks[:3])
        self.assertEqual(clicks[3:],already_open)
        self.assertEqual(entry.shop.bought,['mystic_medal','covenant_bookmark'])
        finish=journal_of(self.root)[0]
        self.assertEqual((finish['state'],finish['reason']),('COMPLETED','TARGET_REACHED'))
    def test_shop_run_walks_in_from_the_idle_lobby(self):
        entry=self.enter('idle')
        self.assertTrue(self.finished(self.engine.tasker.post_task('SecretShopLaunch',host_patches(refresh_count=1))).status.succeeded)
        clicks=self.engine.device.clicks()
        self.assertEqual(clicks[0],(640,360),clicks)
        self.assertTrue(ScriptedEntry.hit(clicks[1],entry.line('lobby','상점')),clicks)
        self.assertTrue(ScriptedEntry.hit(clicks[2],entry.line('tabs','비밀 상점')),clicks)
        self.assertEqual(entry.shop.bought,['mystic_medal','covenant_bookmark'])
    def test_shop_run_walks_in_from_the_lobby_by_the_shop_tabs(self):
        entry=self.enter('lobby')
        self.assertTrue(self.finished(self.engine.tasker.post_task('SecretShopLaunch',host_patches(refresh_count=1))).status.succeeded)
        clicks=self.engine.device.clicks()
        self.assertTrue(ScriptedEntry.hit(clicks[0],entry.line('lobby','상점')),clicks[:2])
        self.assertTrue(ScriptedEntry.hit(clicks[1],entry.line('tabs','비밀 상점')),clicks[:2])
        self.assertEqual(entry.shop.bought,['mystic_medal','covenant_bookmark'])
    def test_shop_run_walks_in_from_a_direct_entry(self):
        entry=self.enter('direct')
        self.assertTrue(self.finished(self.engine.tasker.post_task('SecretShopLaunch',host_patches(refresh_count=1))).status.succeeded)
        self.assertTrue(ScriptedEntry.hit(self.engine.device.clicks()[0],entry.line('direct','비밀 상점')),self.engine.device.clicks()[:2])
        self.assertEqual(entry.shop.bought,['mystic_medal','covenant_bookmark'])
    def test_shop_run_taps_nothing_before_the_run_when_the_shop_is_open(self):
        ScriptedShop(self.engine.device)
        self.assertTrue(self.finished(self.engine.tasker.post_task('SecretShopLaunch',host_patches(refresh_count=1))).status.succeeded)
        self.assertEqual(self.engine.device.clicks()[:3],[(991,328),(631,519),(320,360)])
    def test_shop_run_from_a_screen_it_cannot_read_fails_closed_without_a_tap(self):
        """A screen with text that names no way in is never tapped: a wake-up tap is for a screen without a word."""
        entry=self.enter('blank'); entry.screens['blank']=text_screen([('퀘스트',400,300),('메일',800,300)],seed=51)
        with patch.object(ShopNavigate,'timeout',0.6):
            detail=self.finished(self.engine.tasker.post_task('SecretShopLaunch',host_patches(refresh_count=1)))
        self.assertTrue(detail.status.failed,detail.status)
        self.assertEqual(self.engine.device.clicks(),[]); self.assertEqual([e for e in self.engine.device.inputs if e[0]!='click'],[])
        finish=journal_of(self.root)[0]
        self.assertEqual((finish['state'],finish['reason']),('FAILED','ERR_UNKNOWN_SCREEN'))
    def test_shop_run_from_a_screen_without_any_text_wakes_it_and_still_fails_closed(self):
        self.enter('blank')
        with patch.object(ShopNavigate,'timeout',1.2):
            detail=self.finished(self.engine.tasker.post_task('SecretShopLaunch',host_patches(refresh_count=1)))
        self.assertTrue(detail.status.failed,detail.status)
        clicks=self.engine.device.clicks()
        self.assertTrue(clicks); self.assertEqual(set(clicks),{(640,360)}); self.assertLessEqual(len(clicks),3)   # only wake-up taps
        self.assertEqual([e for e in self.engine.device.inputs if e[0]!='click'],[])
        finish=journal_of(self.root)[0]
        self.assertEqual((finish['state'],finish['reason']),('FAILED','ERR_UNKNOWN_SCREEN'))

    def test_a_first_capture_that_fails_does_not_end_the_walk_in(self):
        """The controller may fail one capture (the display has just been created). The wait goes on after it."""
        entry=self.enter('lobby'); self.engine.device.fail_captures=1
        detail=self.finished(self.engine.tasker.post_task('SecretShopLaunch',host_patches(refresh_count=1)))
        self.assertTrue(detail.status.succeeded,detail.status)
        self.assertEqual(entry.shop.bought,['mystic_medal','covenant_bookmark'])
        self.assertTrue(ScriptedEntry.hit(self.engine.device.clicks()[0],entry.line('lobby','상점')),self.engine.device.clicks()[:2])

    def test_stop_while_waiting_for_the_prompt_ends_the_task(self):
        """A screen without text is tapped in the middle to wake hidden labels, and that is all; a stop ends the wait,
        and nothing is sent after it."""
        self.enter('blank')
        job=self.engine.tasker.post_task('GameLaunchPrepare')
        for _ in range(2000):
            if self.engine.device.captures>=3: break
            time.sleep(0.005)
        requested=time.monotonic(); self.engine.tasker.post_stop().wait(); job.wait()
        settled=time.monotonic(); sent=len(self.engine.device.inputs); time.sleep(0.3)
        self.assertFalse(self.engine.tasker.running)
        self.assertEqual(len(self.engine.device.inputs),sent); self.assertLess(settled-requested,3.0)
        self.assertTrue(set(self.engine.device.clicks())<={(640,360)},self.engine.device.clicks())

if __name__=='__main__': unittest.main()
