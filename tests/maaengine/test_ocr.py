"""OCR through MaaFramework's own recognizer on EAB's real exploration captures. Expected values are EAB's
(tests/test_exploration_english_summary.py: boss count 3; tests/test_chaos_shop.py: balances 464 and 223)."""
import os, sys, time, unittest
from PIL import Image
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests'/'maaengine')); sys.path.insert(0,str(ROOT/'resource-project'/'agent'))
FIXTURES=Path(__file__).resolve().parent/'fixtures'/'exploration'  # EAB's own: tests/fixtures/exploration plus two raw shop screens
try:
    import numpy as np
    from harness import Engine, background, text_screen
    from eabmobile.maa.ocr import MaaOcr
    WHY=None if (FIXTURES/'english_summary_20261025.npz').is_file() else 'copy EAB tests/fixtures/exploration into tests/maaengine/fixtures/exploration'
except ImportError as exc:
    np=None; WHY=str(exc)

def screen(name):
    with np.load(FIXTURES/f'{name}.npz',allow_pickle=False) as fixture: return fixture['screen']

BOSS_COUNT=(268,236,29,29)  # EAB node_layout.json summary_boss_count_region
CURRENCY=(922,18,56,32)     # EAB shop_purchase.currency_region

@unittest.skipUnless(np is not None and WHY is None,WHY or '.venv with maafw and numpy required')
class OcrTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine=Engine(background())  # the shipped resource, with model/ocr
        cls.ocr=MaaOcr(lambda kind,param,image: cls.engine.tasker.post_recognition(kind,param,image).wait().get().nodes[0].recognition)
    def test_boss_count_on_a_real_summary(self):
        image=screen('english_summary_20261025')
        self.assertEqual(self.ocr.one_of(image,BOSS_COUNT,('0','1','2','3'),0.95),'3')
        self.assertEqual(self.ocr.read(image,BOSS_COUNT),[('3',self.ocr.read(image,BOSS_COUNT)[0][1])])
        self.assertGreaterEqual(self.ocr.read(image,BOSS_COUNT)[0][1],0.95)
    def test_shop_balance_on_real_shop_screens(self):
        for name,balance in (('raw_shop_shop_full',464),('raw_shop_future_investment_available',223)):
            self.assertEqual(self.ocr.number(screen(name),CURRENCY),balance,name)
    def test_it_reads_numbers_only_where_there_is_exactly_one_number(self):
        blank=np.zeros((720,1280,3),np.uint8)
        self.assertEqual(self.ocr.read(blank,CURRENCY),[]); self.assertIsNone(self.ocr.number(blank,CURRENCY))
        summary=screen('english_summary_20261025')
        self.assertEqual(self.ocr.one_of(summary,CURRENCY,('0','1','2','3'),0.95),None)  # 464 is not a boss count
        with np.load(FIXTURES.parent/'penguin_english_shop_20261024.npz',allow_pickle=False) as fixture:
            listing=fixture['listing']
        self.assertIsNone(self.ocr.number(listing,(380,385,110,35)))  # "Lesser Spirit Blooms are the": words, not a price
        self.assertIsNone(self.ocr.number(listing,(380,330,850,90)))  # three prices in one box: not one line
    def test_the_observer_reads_the_same_three_numbers_eab_reads(self):
        """EAB's observer reads a crop as one line (its OCR with use_det=False): the boss count (x4), a price or a
        balance (x3), a rank digit (x4). tests/test_exploration_english_summary.py: 3; tests/test_chaos_shop.py: 464, 223."""
        from eabmobile.maa.exploration_perception import NodePerception
        from eabmobile.maa.ocr import MaaOcr
        see=NodePerception(ocr=MaaOcr(lambda kind,param,image: self.engine.tasker.post_recognition(kind,param,image).wait().get().nodes[0].recognition))
        summary=screen('english_summary_20261025')
        self.assertEqual(see.summary_boss_count(summary),3)
        self.assertEqual(see.config['shop_purchase']['currency_region'],list(CURRENCY))
        for name,balance in (('raw_shop_shop_full',464),('raw_shop_future_investment_available',223)):
            self.assertEqual(see.shop_number(screen(name),CURRENCY),balance,name)
        self.assertIsNone(NodePerception().summary_boss_count(summary))   # no reader: no number
    def test_every_number_the_bot_reads_is_read_with_the_korean_model_as_eab_does(self):
        """EAB's one OCR model is Korean. The English recognition model answers ' 50' at 0.855 to the confirmation
        dialog's price and '173' at 0.892 to the balance after a purchase: under the port's own 0.9, a purchase would
        never be confirmed. tests/test_chaos_shop.py: price 50, balances 464, 223, 173, 22."""
        from eabmobile.maa.exploration_perception import NodePerception
        from eabmobile.maa.ocr import MaaOcr
        from eabmobile.maa.matching import resized
        checkout=os.environ.get('EAB_CHECKOUT')
        if not checkout or not (Path(checkout)/'images/chaos/node_progression/raw/shop').is_dir():
            self.skipTest('set EAB_CHECKOUT to a checkout of pelierze/EAB')
        see=NodePerception(ocr=MaaOcr(lambda kind,param,image: self.engine.tasker.post_recognition(kind,param,image).wait().get().nodes[0].recognition))
        def shop(name):
            with Image.open(Path(checkout)/'images/chaos/node_progression/raw/shop'/f'{name}.png') as image:
                return np.ascontiguousarray(np.asarray(image.convert('RGB'))[...,::-1])
        rules=see.config['shop_purchase']; currency=rules['currency_region']; confirm=rules['confirm_price_region']
        for name,balance in (('shop_full',464),('future_investment_available',223),('future_investment_purchased',173),('shop_not_enough',22),('shop_not_enough_message',22)):
            self.assertEqual(see.shop_number(shop(name),currency),balance,name)
        self.assertEqual(see.shop_number(shop('future_investment_confirm'),confirm),50)
        available=shop('future_investment_available')
        self.assertEqual(see.shop_investment_offer(available)[:3],('buy',50,223))
    def test_one_line_is_read_as_one_line_or_not_at_all(self):
        from eabmobile.maa.exploration_perception import NodePerception
        self.assertEqual(self.ocr.line(screen('raw_shop_shop_full')[18:50,922:978])[0].strip(),'464')
        self.assertIsNone(self.ocr.line(np.zeros((30,60,3),np.uint8)))
        self.assertIsNone(NodePerception(ocr=self.ocr).read_rank_digit(np.zeros((26,52,3),np.uint8)))   # the Korean model answers '-' to a blank: no digit
    def test_rank_digits(self):
        from eabmobile.maa.exploration_perception import NodePerception
        from harness import text_screen
        see=NodePerception(ocr=self.ocr)
        for text,expected in (('3',3),('1',1),('5',5),('MAX',5),('S',5),('최대',5),('x',None),('',None)):
            image,_=text_screen([(text,10,2)],seed=1,size=22)
            self.assertEqual(see.read_rank_digit(image[2:26,8:60]),expected,text)
        self.assertIsNone(see.read_rank_digit(np.zeros((26,52,3),np.uint8)))
    def test_without_a_bound_recognizer_it_refuses(self):
        with self.assertRaises(Exception): MaaOcr().number(screen('raw_shop_shop_full'),CURRENCY)
    def test_how_long_one_read_takes(self):
        image=screen('raw_shop_shop_full')
        self.ocr.number(image,CURRENCY)
        started=time.perf_counter()
        for _ in range(10): self.ocr.number(image,CURRENCY)
        print(f'\none number read: {(time.perf_counter()-started)/10*1000:.0f} ms on this Mac')

if __name__=='__main__': unittest.main()
