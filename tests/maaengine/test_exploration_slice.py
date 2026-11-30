"""The exploration script end to end, on the real engine: the shipped pipeline, ExplorationSlice, the journal, on
EAB's real screens with the real observer and OCR (EAB_CHECKOUT). EAB test_chaos_clear_repeat.py: a summary with
three bosses that is closed and followed by the entry screen is a cleared round; the port's session of one target
clear then ends TARGET_REACHED. The tests start at the slice's own node: the walk in is test_exploration_entry.py's."""
import json, logging, os, sys, tempfile, time, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests'/'maaengine')); sys.path.insert(0,str(ROOT/'resource-project'/'agent'))
CHECKOUT=os.environ.get('EAB_CHECKOUT')
try:
    import numpy as np
    from PIL import Image
    from harness import Engine, background
    from eabmobile.exploration.settings import ExplorationSettings
    from eabmobile.maa.action import GamePrepare, ExplorationSlice, ExplorationSliceV2
    from eabmobile.maa.exploration_perception import NodePerception
    WHY=None
except ImportError as exc:
    np=None; WHY=str(exc)
if WHY is None and not (CHECKOUT and (Path(CHECKOUT)/'images/chaos/node_progression/raw').is_dir()):
    WHY='set EAB_CHECKOUT to a checkout of pelierze/EAB (its screens are the replay)'

RAW=Path(CHECKOUT)/'images/chaos/node_progression/raw' if CHECKOUT and WHY is None else None


def bgr(name):
    with Image.open(RAW/f'{name}.png') as image:
        return np.ascontiguousarray(np.asarray(image.convert('RGB'))[...,::-1])


def host(target='1',**attach):
    """What MaaFwApp sends for the exploration: the number in the entry node's param, one patch per selected case."""
    patches=[{'ExplorationBegin':{'custom_action_param':{'target_clears':target}}}]
    carriers={'ExplorationOptHeroKnight':'knight','ExplorationOptHeroThief':'thief','ExplorationOptRankWarrior':'rank_warrior',
              'ExplorationOptRankSoulWeaver':'rank_soul_weaver','ExplorationOptFallback':'fallback','ExplorationOptBuyInvestment':'buy_investment'}
    patches+=[{node:{'attach':{carriers[node]:value}}} for node,value in attach.items()]
    return patches


def centre(box):
    x,y,w,h=box
    return (x+w//2,y+h//2)


@unittest.skipUnless(np is not None and WHY is None,WHY or '.venv with maafw and numpy required')
class ExplorationSliceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); root=Path(self.tmp.name)
        # The slice asks MaaFramework's own matcher for its searches where it can (v0.2.16): its templates are cached
        # as PNG under the resource's image folder, which the repo ignores.
        self.match=ROOT/'resource-project'/'resource'/'image'/'eabmobile-cache'
        self.summary,self.entry=bgr('expedition_clear_summary_live'),bgr('entry_after_defeat_live')
        self.engine=Engine(self.summary); self.shop=self.engine.device
        self.engine.resource.register_custom_action('GamePrepare',GamePrepare())
        self.engine.resource.register_custom_action('ExplorationSlice',ExplorationSlice(data_dir=root,log_path=root/'eabmobile.log'))
        self.journal=root/'config'/'eabmobile'/'journal.jsonl'; self.log=root/'eabmobile.log'
        self.index=0
        self.shop.on_input=lambda event: self.show(self.entry)   # closing the summary shows the entry screen
    def show(self,frame):
        self.shop.frame=frame
    def records(self):
        text=self.journal.read_text(encoding='utf-8') if self.journal.exists() else ''
        return [json.loads(line) for line in text.splitlines()]
    def sessions(self): return [record for record in self.records() if record.get('event')]
    def run_until(self,condition,patches=None):
        job=self.engine.tasker.post_task('ExplorationBegin',patches or [])
        for _ in range(4000):
            if condition(): break
            time.sleep(0.005)
        return job
    def test_a_cleared_summary_ends_the_session_as_target_reached(self):
        close=NodePerception().find(self.summary,'summary_close')
        detail=self.engine.run('ExplorationBegin',host('1'))
        self.assertTrue(detail.status.succeeded,detail.status)
        self.assertEqual(self.engine.device.clicks(),[centre(close)])
        start,finish=self.sessions()
        self.assertEqual((start['event'],start['settings']),(start['event'],ExplorationSettings().as_dict()))
        result=finish['result']
        self.assertEqual((result['state'],result['reason'],result['stats']['clears'],result['stats']['summary_boss_count'],
                         result['stats']['outcome'],result['stats']['nodes']),( 'COMPLETED','TARGET_REACHED',1,3,'victory',0))
        self.assertEqual(result['detail'],'')
        self.assertIn('[EAB] COMPLETED TARGET_REACHED',self.log.read_text(encoding='utf-8'))
    def test_the_slice_asks_the_framework_s_matcher_for_its_searches(self):
        """v0.2.16. In the agent the node observer's searches go to MaaFramework's matcher in the host app, through the
        call's context: the templates are written as PNG under the resource's image folder the first time they are
        asked for, and only the pixels of each region are sent."""
        with self.assertLogs('eabmobile',level='INFO') as logged:
            detail=self.engine.run('ExplorationBegin',host('1'))
            self.assertTrue(detail.status.succeeded,detail.status)
        self.assertTrue(any('MaaFramework 매처로 찍습니다' in line for line in logged.output),logged.output[:3])
        self.assertTrue(list(self.match.glob('*.png')))
    def test_the_options_travel_to_the_session(self):
        patches=host('3',ExplorationOptHeroKnight='ras',ExplorationOptHeroThief='jenua',ExplorationOptRankWarrior=4,
                     ExplorationOptRankSoulWeaver='exclude',ExplorationOptFallback=False,ExplorationOptBuyInvestment=False)
        self.show(np.zeros_like(self.summary))   # nothing the bot knows: it waits for the exploration, and is stopped
        job=self.run_until(lambda: bool(self.sessions()),patches)
        requested=time.monotonic(); self.engine.tasker.post_stop().wait(); job.wait()
        sent=len(self.engine.device.inputs); time.sleep(0.3)
        self.assertEqual(len(self.engine.device.inputs),sent)
        self.assertLess(time.monotonic()-requested,3.0)
        self.assertEqual(self.engine.device.clicks(),[])
        expected=ExplorationSettings(knight='ras',thief='jenua',rank_warrior=4,rank_soul_weaver=None,fallback=False,buy_investment=False,target_clears=3)
        self.assertEqual(self.sessions()[0]['settings'],expected.as_dict())
        finish=self.sessions()[-1]['result']
        self.assertEqual((finish['state'],finish['reason']),( 'CANCELLED','USER_STOP'))
    def test_the_v2_slice_runs_the_quick_way_and_the_overlapping_waits_and_ends_the_same(self):
        """v0.2.18. 차원탐사v2: its own begin node and action; the session is the exploration's — the same outcome and
        the click here — with the node observer's map searches asked the quick way and the runner's waits overlapping.
        차원탐사 asks nothing the quick way and does not overlap."""
        from unittest.mock import patch
        from eabmobile.maa import action
        root=Path(self.tmp.name)
        self.engine.resource.register_custom_action('ExplorationSliceV2',ExplorationSliceV2(data_dir=root,log_path=root/'eabmobile-v2.log'))
        patches=[{'ExplorationV2Begin':{'custom_action_param':{'target_clears':'1'}}}]
        with patch.object(action,'NodePerception',wraps=action.NodePerception) as seen,patch.object(action,'ExplorationRunner',wraps=action.ExplorationRunner) as made:
            with self.assertLogs('eabmobile',level='INFO') as logged:
                detail=self.engine.run('ExplorationV2Begin',patches)
            self.assertTrue(detail.status.succeeded,detail.status)
            self.assertTrue(any('차원탐사v2' in line for line in logged.output),logged.output[:2])
            v2=(seen.call_args.kwargs.get('quick',False),made.call_args.kwargs.get('overlap',False))
            start,finish=self.sessions()[-2:]
            self.assertEqual((finish['result']['state'],finish['result']['reason']),('COMPLETED','TARGET_REACHED'))
            seen.reset_mock(); made.reset_mock(); self.show(self.summary)
            detail=self.engine.run('ExplorationBegin',host('1')); self.assertTrue(detail.status.succeeded,detail.status)
            plain=(seen.call_args.kwargs.get('quick',False),made.call_args.kwargs.get('overlap',False))
        self.assertEqual((v2,plain),((True,True),(False,False)))
    def test_stop_during_the_run_ends_the_session_and_nothing_is_sent_afterwards(self):
        job=self.run_until(lambda: len(self.engine.device.clicks())>=1,host('5'))   # the summary was closed; more clears to go
        requested=time.monotonic(); self.engine.tasker.post_stop().wait(); job.wait()
        settled=time.monotonic(); sent=len(self.engine.device.inputs); time.sleep(0.3)
        self.assertEqual(len(self.engine.device.inputs),sent)
        self.assertLess(settled-requested,2.0)
        self.assertFalse(self.engine.tasker.running)
        finish=self.sessions()[-1]['result']
        # The round is counted once the summary is closed and the entry screen has settled, so it may or may not be
        # counted yet when the stop arrives right after the close; the session always ends as the user's stop.
        self.assertEqual((finish['state'],finish['reason']),( 'CANCELLED','USER_STOP'))
        self.assertLessEqual(finish['stats']['clears'],1)

if __name__=='__main__': unittest.main()
