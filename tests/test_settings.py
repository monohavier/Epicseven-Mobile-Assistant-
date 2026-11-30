import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'resource-project'/'agent'))
from eabmobile.errors import EabError, Reason, StopRequested
from eabmobile.machine import RunState, RunStatus, Stats
from eabmobile.settings import ShopSettings

class SettingsTests(unittest.TestCase):
    def test_defaults_match_eab(self):
        s=ShopSettings()
        self.assertEqual((s.refresh_count,s.paid_refresh_budget),(100,99))
        # The limits are not typed any more: the gold and skystone counters of the shop are read at the start of a run.
        self.assertIsNone(s.max_skystones); self.assertIsNone(s.max_gold)
        self.assertEqual(s.items,['mystic_medal','covenant_bookmark'])
    def test_the_balance_is_read_from_the_screen_unless_the_switch_is_off(self):
        """v0.2.19 (the user: the header's skystones and gold were misread and the run stopped). `auto_balance`, on by
        default: the limits are what the shop's header shows. Off, the typed limits are the run's and nothing is read.
        It goes with the settings, and must be a bool."""
        self.assertIs(ShopSettings().auto_balance,True)
        manual=ShopSettings(auto_balance=False,max_skystones=300,max_gold=2500000)
        self.assertEqual((manual.auto_balance,manual.paid_refresh_budget),(False,99))
        self.assertIs(manual.as_dict()['auto_balance'],False)
        with self.assertRaises(ValueError): ShopSettings(auto_balance='yes')
    def test_budget_is_the_smaller_of_count_and_skystones(self):
        self.assertEqual(ShopSettings(refresh_count=10,max_skystones=12).paid_refresh_budget,4)
        self.assertEqual(ShopSettings(refresh_count=10,max_skystones=3000).paid_refresh_budget,9)
        self.assertEqual(ShopSettings(free_refresh_only=True).paid_refresh_budget,0)
        self.assertEqual(ShopSettings(refresh_count=10,max_skystones=None).paid_refresh_budget,9)   # nothing read yet: the count alone
    def test_a_limit_read_from_the_screen_may_be_any_balance(self):
        """A limit is what the shop's header shows, not a number typed into a box with a range: the user's skystone
        balance is 10,115 (2026-11-28), and the old typed range (0~3000) refused it — the run failed at its start."""
        self.assertEqual(ShopSettings(max_skystones=10115,max_gold=2985147).paid_refresh_budget,99)
        self.assertEqual(ShopSettings(refresh_count=1000,max_skystones=3_000_000,max_gold=99_999_999_999).paid_refresh_budget,999)
        for bad in (-1,True,1.5,'300'):
            with self.assertRaises(ValueError): ShopSettings(max_skystones=bad)
            with self.assertRaises(ValueError): ShopSettings(max_gold=bad)
    def test_bad_inputs(self):
        for kw in ({'refresh_count':0},{'refresh_count':True},{'max_gold':-1},{'max_skystones':-1},{'max_gold':True},{'max_skystones':1.5},{'verify_retries':0},{'verify_retries':11},{'buy_mystic':'true'},{'free_refresh_only':1},{'buy_mystic':False,'buy_covenant':False}):
            with self.assertRaises(ValueError): ShopSettings(**kw)
    def test_from_param(self):
        self.assertEqual(ShopSettings.from_param({'refresh_count':40}).refresh_count,40)
        self.assertEqual(ShopSettings.from_param({}),ShopSettings())
        for bad in ('x',[1],{'refresh_count':'40'},{'max_gold':1.5},{'nope':1}):
            with self.assertRaises(ValueError): ShopSettings.from_param(bad)
    def test_settings_are_immutable_and_snapshottable(self):
        s=ShopSettings(refresh_count=7)
        with self.assertRaises(Exception): s.refresh_count=8
        self.assertEqual(s.as_dict()['refresh_count'],7)

class ReasonTests(unittest.TestCase):
    def test_outcome(self):
        for reason in (Reason.TARGET_REACHED,Reason.SKYSTONE_LIMIT,Reason.GOLD_LIMIT): self.assertEqual(reason.outcome(),'COMPLETED')
        self.assertEqual(Reason.USER_STOP.outcome(),'CANCELLED')
        for reason in (Reason.ERR_PERMISSION,Reason.ERR_CONTROLLER,Reason.ERR_DISPLAY,Reason.ERR_GAME_LAUNCH,Reason.ERR_CAPTURE,Reason.ERR_UNKNOWN_SCREEN,Reason.ERR_RECOGNITION,Reason.ERR_OCR,Reason.ERR_AGENT,Reason.ERR_NETWORK,Reason.ERR_TRANSACTION_UNKNOWN):
            self.assertEqual(reason.outcome(),'FAILED')
    def test_error_carries_reason(self):
        err=EabError(Reason.ERR_CAPTURE,'캡처 실패')
        self.assertIs(err.reason,Reason.ERR_CAPTURE); self.assertEqual(str(err),'ERR_CAPTURE: 캡처 실패')
        self.assertTrue(issubclass(StopRequested,Exception))

class RunStatusTests(unittest.TestCase):
    def test_finish_sets_the_terminal_state(self):
        for reason,state in ((Reason.GOLD_LIMIT,RunState.COMPLETED),(Reason.USER_STOP,RunState.CANCELLED),(Reason.ERR_AGENT,RunState.FAILED)):
            status=RunStatus(session='s'); self.assertFalse(status.terminal)
            status.finish(reason)
            self.assertIs(status.state,state); self.assertIs(status.reason,reason); self.assertTrue(status.terminal)
    def test_stats_confirm(self):
        stats=Stats()
        stats.confirm_purchase('mystic_medal'); stats.confirm_purchase('covenant_bookmark'); stats.confirm_purchase('friendship_point'); stats.confirm_refresh()
        self.assertEqual((stats.mystic,stats.covenant,stats.friendship,stats.gold,stats.skystones,stats.refreshes),(1,1,1,482000,3,1))
    def test_summary_and_dict(self):
        status=RunStatus(session='s'); status.stats.confirm_purchase('mystic_medal'); status.finish(Reason.TARGET_REACHED)
        self.assertIn('COMPLETED TARGET_REACHED',status.summary()); self.assertIn('신비의 메달 1',status.summary())
        self.assertEqual(status.as_dict()['reason'],'TARGET_REACHED'); self.assertEqual(status.as_dict()['stats']['mystic'],1)

if __name__=='__main__': unittest.main()
