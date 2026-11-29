"""Which line of text to tap to get from the title screen into the lobby and on to the secret shop. Pure rules;
the reading itself is MaaFramework's OCR (tests/maaengine/test_entry.py). `lines` are (text, box) pairs, box = (x, y, w, h).
(The exploration had four rules of its own from v0.2.1 to v0.2.12, for the way in from the lobby; they went with that way.)"""
import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'resource-project'/'agent'))
from eabmobile.entry import in_lobby, next_tap, readable, secret_shop_point, shop_point, title_point

TITLE=[('Epic Seven',(500,100,280,60)),('Tap to start',(540,470,200,40))]
LOBBY=[('영웅',(300,640,60,30)),('상점',(960,640,60,30))]
DIRECT=[('비밀 상점',(900,640,130,30)),('영웅',(300,640,60,30))]  # a lobby with an entry of its own for the secret shop
TABS=[('상점',(100,60,60,30)),('비밀 상점',(300,60,130,30))]       # the shop's tab row

class Points(unittest.TestCase):
    def test_the_title_prompt_is_the_first_line_containing_tap_in_any_case(self):
        self.assertEqual(title_point(TITLE),(640,490))
        self.assertEqual(title_point([('TAP TO START',(0,0,10,10))]),(5,5))
        self.assertIsNone(title_point(LOBBY)); self.assertIsNone(title_point([]))
    def test_the_secret_shop_is_found_with_or_without_the_space_in_its_name(self):
        self.assertEqual(secret_shop_point(DIRECT),(965,655))
        self.assertEqual(secret_shop_point(TABS),(365,75))
        self.assertEqual(secret_shop_point([('Secret Shop',(0,0,10,10))]),(5,5))  # the English screen
        self.assertIsNone(secret_shop_point(LOBBY))
    def test_the_plain_shop_entry_is_not_the_secret_shop(self):
        self.assertEqual(shop_point(LOBBY),(990,655))
        self.assertEqual(shop_point(TABS),(130,75))  # the tab row names both; the plain one is the other
        self.assertEqual(shop_point([('Shop',(0,0,10,10))]),(5,5))
        self.assertIsNone(shop_point(DIRECT))
        # An English word is whole: another word that ends the same way is not a shop
        self.assertIsNone(shop_point([('Workshop',(0,0,10,10))]))
    def test_the_lobby_is_the_screen_that_names_a_shop(self):
        self.assertTrue(in_lobby(LOBBY)); self.assertTrue(in_lobby(DIRECT))
        self.assertFalse(in_lobby(TITLE)); self.assertFalse(in_lobby([]))

class NextTap(unittest.TestCase):
    """What to tap next on the way to the secret shop: its own entry, then any shop entry, then the title prompt."""
    def test_each_screen_names_its_next_step(self):
        self.assertEqual(next_tap(TITLE),('Tap 문구',(640,490)))
        self.assertEqual(next_tap(LOBBY),('상점',(990,655)))
        self.assertEqual(next_tap(DIRECT),('비밀 상점',(965,655)))
        self.assertEqual(next_tap(TABS),('비밀 상점',(365,75)))
    def test_a_lobby_text_that_says_tap_is_not_the_title_prompt(self):
        self.assertEqual(next_tap(LOBBY+[('Tap to start',(540,470,200,40))]),('상점',(990,655)))
    def test_nothing_is_tapped_on_a_screen_that_names_none_of_them(self):
        self.assertIsNone(next_tap([]))
        self.assertIsNone(next_tap([('게임 시작',(300,300,100,30))]))

class Readable(unittest.TestCase):
    """`readings` are (text, score) as a reader gives them. The lobby hides its labels after a while: only the picture
    is left, and a reader makes up a mark or a letter on it (a noisy test screen reads as a single '하')."""
    def test_a_screen_shows_text_when_a_line_has_two_letters_or_more_read_with_some_confidence(self):
        self.assertTrue(readable([('Tap to start',0.99)])); self.assertTrue(readable([('영웅',0.95)]))
        self.assertTrue(readable([('14',0.9)])); self.assertTrue(readable([('하',0.2),('상점',0.93)]))
    def test_a_picture_without_labels_shows_no_text(self):
        self.assertFalse(readable([]))
        self.assertFalse(readable([('-',0.22),('|',0.3),('. .',0.5)]))
        self.assertFalse(readable([('하',0.45)]))   # one letter made up on the picture
        self.assertFalse(readable([('하',0.95)]))   # one letter, however sure: the lobby's shortest label has two
        self.assertFalse(readable([('상점',0.35)]))  # two letters read without confidence

if __name__=='__main__': unittest.main()
