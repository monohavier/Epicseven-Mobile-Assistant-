"""The exploration settings: EAB's "자동 탐사" tab options (docs/EAB_EXPLORATION_AUDIT.md section 2), as the port's PI
options carry them. Defaults are the GUI's (src/gui.py: the thief's default hero is savior_adin there, though the
layout's own default is jenua; DEFAULT_PRIORITIES warrior 1, thief 2, knight 3, soul weaver excluded)."""
import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'resource-project'/'agent'))
from eabmobile.exploration.settings import CLASSES, ExplorationSettings

class Defaults(unittest.TestCase):
    def test_the_gui_s_defaults(self):
        settings=ExplorationSettings()
        self.assertEqual(settings.heroes(),['shadow_rose','wukong','destina','savior_adin'])
        self.assertEqual(CLASSES,('knight','warrior','soul_weaver','thief'))
        self.assertTrue(settings.fallback); self.assertTrue(settings.buy_investment); self.assertEqual(settings.target_clears,1)
    def test_the_rank_priority_is_sorted_by_priority_and_stable_by_class(self):
        """EAB gui.py 1946-1959: (priority, hero) of the classes not excluded, sorted; nobody ranked: the class order."""
        self.assertEqual(ExplorationSettings().rank_priority(),['wukong','savior_adin','shadow_rose'])
        excluded=ExplorationSettings(rank_knight=None,rank_warrior=None,rank_thief=None)
        self.assertEqual(excluded.rank_priority(),excluded.heroes())
        both_first=ExplorationSettings(rank_knight=1,rank_warrior=1,rank_soul_weaver=None,rank_thief=None)
        self.assertEqual(both_first.rank_priority(),['shadow_rose','wukong'])   # a duplicate rank is left as it is

class FromOptions(unittest.TestCase):
    """What the host sends: strings from the number and select inputs, JSON booleans from the switches."""
    def test_values_arrive_as_the_host_sends_them(self):
        settings=ExplorationSettings.from_param({'knight':'ras','soul_weaver':'lisette','rank_knight':'4','rank_soul_weaver':'1',
                                                 'rank_thief':'exclude','fallback':'false','buy_investment':False,'target_clears':'3'})
        self.assertEqual(settings.heroes(),['ras','wukong','lisette','savior_adin'])
        self.assertEqual(settings.rank_priority(),['lisette','wukong','ras'])
        self.assertEqual((settings.fallback,settings.buy_investment,settings.target_clears),(False,False,3))
    def test_an_empty_param_is_the_defaults(self):
        self.assertEqual(ExplorationSettings.from_param({}),ExplorationSettings())
        self.assertEqual(ExplorationSettings.from_param(None),ExplorationSettings())
    def test_a_hero_of_another_class_or_unknown_is_refused(self):
        for hero in ('wukong','lisette','napkin'):
            with self.subTest(hero=hero), self.assertRaises(ValueError): ExplorationSettings.from_param({'knight':hero})
        self.assertEqual(ExplorationSettings.from_param({'knight':'arowell'}).knight,'arowell')
    def test_a_rank_outside_one_to_four_is_refused(self):
        for rank in ('0','5','first','null',''):
            with self.subTest(rank=rank), self.assertRaises(ValueError): ExplorationSettings.from_param({'rank_knight':rank})
        self.assertIsNone(ExplorationSettings.from_param({'rank_knight':'exclude'}).rank_knight)
        self.assertEqual(ExplorationSettings.from_param({'rank_knight':2}).rank_knight,2)
    def test_the_target_must_be_a_whole_number_of_one_or_more(self):
        for value in ('0','-1','1.5','two',''):
            with self.subTest(value=value), self.assertRaises(ValueError): ExplorationSettings.from_param({'target_clears':value})
        self.assertEqual(ExplorationSettings.from_param({'target_clears':' 12 '}).target_clears,12)
    def test_switches_take_the_host_s_booleans(self):
        settings=ExplorationSettings.from_param({'fallback':'no','buy_investment':'true'})
        self.assertEqual((settings.fallback,settings.buy_investment),(False,True))
    def test_a_dictionary_round_trips(self):
        settings=ExplorationSettings.from_param({'knight':'ras','rank_knight':'2','target_clears':'7'})
        self.assertEqual(ExplorationSettings.from_param(settings.as_dict()),settings)
        self.assertEqual(sorted(settings.as_dict()),sorted(['knight','warrior','soul_weaver','thief','rank_knight','rank_warrior',
                                                            'rank_soul_weaver','rank_thief','fallback','buy_investment','target_clears']))

if __name__=='__main__': unittest.main()
