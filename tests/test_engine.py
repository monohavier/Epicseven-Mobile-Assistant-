import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'resource-project'/'agent'))
from engine import Settings, Session, State, FixtureController
from main import smoke

def run(s):
    s.start()
    for _ in range(3000):
        if s.state!=State.RUNNING: return s
        s.step()
    raise AssertionError('did not terminate')

class EngineTests(unittest.TestCase):
    def make(self,scenario='normal',**kw): return Session(Settings(**kw),FixtureController(scenario))
    def test_target(self):
        s=run(self.make(target=3)); self.assertEqual(s.reason,'TARGET_REACHED'); self.assertEqual(s.result.refreshes,3); self.assertEqual(s.result.skystones,9); self.assertEqual(s.result.mystic,50); self.assertEqual(s.result.covenant,5)
    def test_skystone_limit(self):
        s=run(self.make(max_skystones=5)); self.assertEqual(s.result.skystones,3); self.assertEqual(s.reason,'SKYSTONE_LIMIT')
    def test_gold_limit(self):
        s=run(self.make(max_gold=0)); self.assertEqual(s.result.gold,0); self.assertEqual(s.reason,'GOLD_LIMIT'); self.assertFalse(any(c[0]=='purchase' for c in s.controller.calls))
    def test_disabled_items(self):
        s=run(self.make(target=8,mystic=False,covenant=False)); self.assertEqual(s.result.gold,0); self.assertEqual(s.result.refreshes,8)
    def test_unknown(self):
        s=run(self.make('unknown')); self.assertEqual(s.state,State.FAILED); self.assertEqual(s.reason,'ERR_UNKNOWN_SCREEN')
    def test_permission(self):
        s=run(self.make('permission')); self.assertEqual(s.reason,'ERR_PERMISSION')
    def test_ambiguous(self):
        s=run(self.make('ambiguous')); self.assertEqual(s.result.uncertain,1); self.assertEqual(s.result.gold,0); self.assertIsNotNone(s.pending); before=list(s.controller.calls); s.step(); self.assertEqual(before,s.controller.calls)
    def test_pause_resume(self):
        s=self.make(); s.start(); s.step(); s.pause(); before=list(s.controller.calls); s.step(); self.assertEqual(before,s.controller.calls); s.resume(); s.step(); self.assertGreater(len(s.controller.calls),len(before))
    def test_stop(self):
        s=self.make(); s.start(); s.pause(); s.stop(); before=list(s.controller.calls); s.resume(); s.step(); self.assertEqual(before,s.controller.calls); self.assertEqual(s.state,State.CANCELLED)
    def test_no_duplicate(self):
        s=run(self.make(target=12,max_gold=100000000)); p=[x[1] for x in s.controller.calls if x[0]=='purchase']; self.assertEqual(len(p),len(set(p)))
    def test_bad_inputs(self):
        for kw in ({'target':0},{'target':True},{'max_gold':-1},{'mystic':'true'},{'max_skystones':3001}):
            with self.assertRaises(ValueError): Settings(**kw)
    def test_agent_fixture(self): self.assertTrue(smoke())
    def test_no_restart(self):
        s=run(self.make(target=1)); self.assertRaises(ValueError,s.start)
    def test_mutation_exception(self):
        s=self.make(); s.start(); s.step(); s.controller.purchase=lambda o: (_ for _ in ()).throw(RuntimeError('lost reply')); s.step(); self.assertEqual(s.state,State.FAILED); self.assertEqual(s.result.uncertain,1); self.assertEqual(s.result.gold,0)
if __name__=='__main__': unittest.main()
