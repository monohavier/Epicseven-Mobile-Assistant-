"""The exploration begins only on a screen of its own, on the real engine (v0.2.13). The way in from the lobby — the
title prompt, the lobby's battle entry, the battle menu's entry — was read from v0.2.1 to v0.2.12; its road proved
more winding than modelled, and EAB has the player open the start screen. Started anywhere else, the run waits for an
exploration screen as it always did, taps nothing, and ends with a message that names the screen to open. The
exploration's own screens are EAB's real captures (EAB_CHECKOUT), its start screen with the four classes recruited
included."""
import os, sys, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests'/'maaengine')); sys.path.insert(0,str(ROOT/'resource-project'/'agent'))
CHECKOUT=os.environ.get('EAB_CHECKOUT')
try:
    import numpy as np
    from PIL import Image
    from harness import Engine, background, text_screen
    from eabmobile.exploration import runner as runner_module
    from eabmobile.exploration.layout import node_layout
    from eabmobile.maa.action import ExplorationSlice, GamePrepare
    from eabmobile.maa.exploration_perception import NodePerception
    WHY=None
except ImportError as exc:
    np=None; WHY=str(exc)
if WHY is None and not (CHECKOUT and (Path(CHECKOUT)/'images/chaos/node_progression/raw').is_dir()):
    WHY='set EAB_CHECKOUT to a checkout of pelierze/EAB (its screens are the replay)'
if WHY is None:
    from test_exploration_slice import bgr, centre, host   # noqa: E402 - the exploration tests' shared helpers


def capture(relative):
    """An EAB screen under images/chaos/, as BGR."""
    with Image.open(Path(CHECKOUT)/'images'/'chaos'/f'{relative}.png') as image:
        return np.ascontiguousarray(np.asarray(image.convert('RGB'))[...,::-1])


def quick_to_give_up():
    """The node layout with the wait for an exploration screen cut from three times thirty seconds to one short look."""
    return dict(node_layout(),timeout_seconds=0.3,recognition_attempts=1)


@unittest.skipUnless(np is not None and WHY is None,WHY or '.venv with numpy required')
class ExplorationEntryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); root=Path(self.tmp.name)
        os.environ['EAB_MATCH_DIR']=str(root/'match'); self.addCleanup(os.environ.pop,'EAB_MATCH_DIR',None)   # the matcher's folder is this test's
        self.engine=Engine(background())
        self.engine.resource.register_custom_action('GamePrepare',GamePrepare())
        self.engine.resource.register_custom_action('ExplorationSlice',ExplorationSlice(data_dir=root,log_path=root/'eabmobile.log'))
        self.log=root/'eabmobile.log'; self.device=self.engine.device

    def show(self,frames):
        """The screens in order, one tap each (the last one stays)."""
        self.frames=list(frames); self.index=0; self.device.frame=self.frames[0]
        def on_input(event):
            if event[0]=='click' and self.index<len(self.frames)-1:
                self.index+=1; self.device.frame=self.frames[self.index]
        self.device.on_input=on_input

    def test_started_on_a_lobby_screen_nothing_is_tapped_and_the_run_says_what_to_open(self):
        """The lobby with its battle entry, the screen the walk used to tap its way out of: nothing is tapped now."""
        self.show([text_screen([('영웅',300,640),('전투',630,640),('상점',960,640)])[0]])
        with patch.object(runner_module,'node_layout',quick_to_give_up):
            detail=self.engine.run('ExplorationBegin',host('1'))
        self.assertFalse(detail.status.succeeded,detail.status)
        self.assertEqual(self.device.clicks(),[])
        self.assertIn('[EAB] FAILED ERR_RECOGNITION',self.log.read_text(encoding='utf-8'))
        self.assertIn('탐사 시작 화면',self.log.read_text(encoding='utf-8'))

    def test_started_on_the_start_screen_with_a_complete_party_the_run_enters_and_the_round_clears(self):
        """EAB's start screen with the four classes recruited ("full_party"): nothing is recruited, the enter button
        is tapped and the run goes on; a summary with three bosses is closed and the round is cleared (the one target)."""
        start,summary,entry=capture('hero_selection/raw/full_party'),bgr('expedition_clear_summary_live'),bgr('entry_after_defeat_live')
        self.show([start,summary,entry])   # closing the summary shows the exploration's entry screen again
        detail=self.engine.run('ExplorationLaunch',host('1'))
        self.assertTrue(detail.status.succeeded,detail.status)
        enter=NodePerception().find(start,'enter'); close=NodePerception().find(summary,'summary_close')
        self.assertEqual(self.device.clicks(),[centre(enter),centre(close)])
        self.assertEqual(self.device.start_app_intents,['com.stove.epic7.google'])   # the game is brought to the front; where it is, is the player's
        self.assertIn('[EAB] COMPLETED TARGET_REACHED',self.log.read_text(encoding='utf-8'))
