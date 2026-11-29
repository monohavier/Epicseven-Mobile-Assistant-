import os, subprocess, sys, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
@unittest.skipUnless((Path(os.environ.get('EAB_BUILD_ROOT',Path.home()/'.cache/eab-mobile'))/'MaaFwApp/app/src/main/res/values-en/strings.xml').exists(),'host checkout required')
class KoreanOverlayTests(unittest.TestCase):
    def test_overlay_matches_the_english_strings(self):
        result=subprocess.run([sys.executable,str(ROOT/'tools/check_korean_overlay.py')],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
if __name__=='__main__': unittest.main()
