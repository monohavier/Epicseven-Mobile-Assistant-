import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'resource-project'/'agent'))
from eabmobile.game import installed_game_package

class GamePackageTests(unittest.TestCase):
    def test_google_play_build_is_preferred(self):
        self.assertEqual(installed_game_package('package:com.android.chrome\npackage:com.stove.epic7.google\n'),'com.stove.epic7.google')
    def test_a_single_other_store_build_is_accepted(self):
        self.assertEqual(installed_game_package('package:com.android.chrome\npackage:com.example.epic7.onestore\n'),'com.example.epic7.onestore')
        self.assertEqual(installed_game_package('package:com.epicseven.kr\n'),'com.epicseven.kr')
    def test_nothing_found_keeps_the_default(self):
        self.assertIsNone(installed_game_package('package:com.android.chrome\n'))
        self.assertIsNone(installed_game_package(''))
    def test_two_candidates_are_ambiguous(self):
        self.assertIsNone(installed_game_package('package:a.epic7.x\npackage:b.epic7.y\n'))
    def test_missing_pm_output_on_this_desktop(self):
        from eabmobile.game import _installed_packages
        self.assertEqual(_installed_packages(),'')

if __name__=='__main__': unittest.main()
