import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'resource-project'/'agent'))

class Context:
    """context.get_node_data 만 흉내 낸다. 운반 노드는 파이프라인의 기본값(모두 끄는 중)이다."""
    def __init__(self,checked=(),param='null'):
        self.nodes={node:{'attach':{field:field in checked}} for node,field in NODES.items()}
        self.param=param
    def get_node_data(self,name): return self.nodes.get(name)

try:
    from eabmobile.maa.action import OPTION_NODES as NODES, BUY_FIELDS, load_settings
    from eabmobile.settings import ShopSettings
    WHY=None
except ImportError as exc:
    NODES={}; WHY=str(exc)

try:
    from eabmobile.maa.action import EXPLORATION_NODES as EXPLORATION, load_exploration_settings
    from eabmobile.exploration.settings import ExplorationSettings
    import json
    WHY2=None
except ImportError as exc:
    EXPLORATION={}; WHY2=str(exc)

class ExplorationContext:
    """context.get_node_data only. The carriers start from the shipped pipeline's defaults and take what the host patches."""
    def __init__(self, patches=(), param='null'):
        pipeline={}
        for path in sorted((Path(__file__).resolve().parents[1]/'resource-project/resource/pipeline').glob('*.json')): pipeline.update(json.loads(path.read_text(encoding='utf-8')))
        self.nodes={node:{'attach':pipeline[node]['attach']} for node in EXPLORATION}
        for patch in patches: self.nodes.update(patch)
        self.param=param
    def get_node_data(self,name): return self.nodes.get(name)

@unittest.skipUnless(WHY2 is None,WHY2 or 'numpy and maafw required (.venv)')
class LoadExplorationSettingsTests(unittest.TestCase):
    """The host sends one patch per selected case (a select's case, a switch's Yes/No) and the entry node's param for the input."""
    def load(self, patches=(), param='null'):
        return load_exploration_settings(ExplorationContext(patches), param)
    def test_without_options_the_gui_defaults_apply(self):
        self.assertEqual(self.load(),ExplorationSettings())
    def test_every_option_travels_to_the_settings(self):
        patches=[{'ExplorationOptHeroKnight':{'attach':{'knight':'ras'}}},{'ExplorationOptHeroThief':{'attach':{'thief':'jenua'}}},
                 {'ExplorationOptRankKnight':{'attach':{'rank_knight':1}}},{'ExplorationOptRankWarrior':{'attach':{'rank_warrior':4}}},
                 {'ExplorationOptRankSoulWeaver':{'attach':{'rank_soul_weaver':2}}},{'ExplorationOptRankThief':{'attach':{'rank_thief':None}}},
                 {'ExplorationOptFallback':{'attach':{'fallback':False}}},{'ExplorationOptBuyInvestment':{'attach':{'buy_investment':False}}}]
        settings=self.load(patches,'{"target_clears": "4"}')
        self.assertEqual(settings,ExplorationSettings(knight='ras',thief='jenua',rank_knight=1,rank_warrior=4,rank_soul_weaver=2,rank_thief=None,
                                                      fallback=False,buy_investment=False,target_clears=4))
        # By rank, the class order when ranks are equal (EAB gui.py 1957 sorts by the rank alone).
        self.assertEqual(settings.rank_priority(),['ras','destina','wukong'])
        self.assertIsNone(self.load([{'ExplorationOptRankSoulWeaver':{'attach':{'rank_soul_weaver':None}}}]).rank_soul_weaver)
    def test_an_option_that_is_no_choice_is_refused_before_anything_runs(self):
        """The case names of the shipped interface, as its pipeline_override writes them."""
        for patches,param in (((),'{"target_clears": "0"}'),
                              ([{'ExplorationOptHeroKnight':{'attach':{'knight':'wukong'}}}],'null'),   # a warrior is no knight
                              ([{'ExplorationOptRankThief':{'attach':{'rank_thief':5}}}],'null'),
                              ([{'ExplorationOptFallback':{'attach':{'fallback':'maybe'}}}],'null')):
            with self.assertRaises(ValueError): self.load(patches,param)

@unittest.skipUnless(WHY is None,WHY or 'numpy and maafw required (.venv)')
class LoadSettingsTests(unittest.TestCase):
    def test_checked_boxes_only(self):
        self.assertEqual((load_settings(Context(), 'null').buy_mystic, load_settings(Context(), 'null').buy_covenant),(True,True))
        settings=load_settings(Context({'buy_friendship'}),'null')
        self.assertEqual((settings.buy_mystic,settings.buy_covenant,settings.buy_friendship),(False,False,True))
    def test_unchecked_boxes_are_off(self):
        settings=load_settings(Context({'buy_covenant'}),'null')
        self.assertEqual((settings.buy_mystic,settings.buy_covenant,settings.buy_friendship),(False,True,False))
    def test_the_count_comes_from_the_entry_node_and_the_limits_are_left_to_the_screen(self):
        """Only the count is an option. What a configuration saved before v0.2.2 still sends for the limits and the
        verify retries is ignored: the limits are read from the screen and the retries have one default."""
        settings=load_settings(Context({'buy_covenant'}),'{"refresh_count": 7, "max_gold": 123456, "max_skystones": 50, "verify_retries": 5}')
        self.assertEqual((settings.refresh_count,settings.max_gold,settings.max_skystones,settings.verify_retries),(7,None,None,3))
    def test_without_any_option_the_default_targets_apply(self):
        settings=load_settings(Context(),'null')
        self.assertEqual(settings,ShopSettings())

if __name__=='__main__': unittest.main()
