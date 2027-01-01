import sys, unittest
from unittest.mock import patch
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests'/'maaengine')); sys.path.insert(0,str(ROOT/'resource-project'/'agent'))
try:
    import numpy as np
    from maa.pipeline import JTemplateMatch
    from harness import DATA, FIXTURE_ROW, FIXTURE_SHOP, TEMPLATES, Engine, background, dilated, frame_of, masked_ncc, paint, resized, text_screen
    from eabmobile.maa.perception import MaaShopPerception, color_bound
    from eabmobile.settings import BALANCE_ROI, BUTTON_MARGIN, ITEMS, RELOCATE_RADIUS, THRESHOLDS, WIDTH
    WHY=None if DATA.exists() else 'run tools/convert_templates.py first'
except ImportError as exc:
    np=None; WHY=str(exc)

@unittest.skipUnless(np is not None and WHY is None,WHY or '.venv with maafw and numpy required')
class PerceptionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine=Engine(background())
        ocr=lambda kind,param,image: cls.engine.tasker.post_recognition(kind,param,image).wait().get().nodes[0].recognition
        cls.perception=MaaShopPerception(cls.engine.recognize,recognize_ocr=ocr)
    def test_buttons_are_found_where_they_are(self):
        image=background()
        paint(image,'btn_refresh',1000,40); paint(image,'btn_buy',600,500); paint(image,'btn_confirm',600,400)
        frame=frame_of(image)
        for name,box in (('refresh',(1000,40,104,46)),('buy',(600,500,63,39)),('confirm',(600,400,102,41))):
            hit=self.perception.find_button(frame,name)
            self.assertEqual((hit.box,hit.score>=0.92),(box,True),name)
            self.assertIsNone(self.perception.find_button(frame_of(background()),name),name)
            self.assertIsNone(self.perception.find_button(frame,name,roi=(0,0,10,10)),name)
    def test_a_screen_gone_dark_is_known_by_its_mean_brightness(self):
        """EAB v1.8.11 _is_dimmed_or_loading_screen: under 26.0 on average — a server's loading dims the whole
        screen, the buttons with it. The shop screen is far above it."""
        self.assertTrue(self.perception.dimmed(frame_of(np.full((720,1280,3),25,np.uint8))))
        self.assertFalse(self.perception.dimmed(frame_of(np.full((720,1280,3),26,np.uint8))))
        self.assertFalse(self.perception.dimmed(frame_of(background())))
    def test_a_button_is_looked_for_where_it_was_last_seen_and_everywhere_when_it_is_not_there(self):
        """A button of this screen does not move: after the first look (EAB's, over the whole frame) it is looked for
        in a small window around where it was, which costs a fraction of the search, and over the whole frame again
        whenever it is not in that window. What is found is what the whole-frame search finds."""
        image=background(); paint(image,'btn_refresh',1000,40); frame=frame_of(image)
        rois=[]; best=self.perception._best
        def spy(image,template,threshold,roi=None):
            rois.append(roi); return best(image,template,threshold,roi)
        with patch.object(self.perception,'_best',side_effect=spy):
            self.assertEqual(self.perception.find_button(frame,'refresh').box,(1000,40,104,46))
            self.assertEqual(self.perception.find_button(frame,'refresh').box,(1000,40,104,46))
            self.assertIsNone(self.perception.find_button(frame_of(background()),'refresh'))
            moved=background(); paint(moved,'btn_refresh',300,500)
            self.assertEqual(self.perception.find_button(frame_of(moved),'refresh').box,(300,500,104,46))
            self.assertEqual(self.perception.find_button(frame_of(moved),'refresh').box,(300,500,104,46))
        window=dilated((1000,40,104,46),BUTTON_MARGIN)
        # None: the whole frame. Seen once → searched around that place; gone from there → the whole frame (and
        # nothing found keeps the old place); found elsewhere → searched around the new place from then on.
        self.assertEqual(rois,[None,window,window,None,window,None,dilated((300,500,104,46),BUTTON_MARGIN)])
    def test_purchase_buttons_are_looked_for_in_the_column_they_were_seen_in(self):
        """Every purchase button sits in one column (the real screen: x 1063). After the first row, which is searched
        from the item to the right edge as EAB does, the next rows are searched in a window around that column, and
        over the whole row again when nothing is there."""
        item=(200,300,61,58)
        def screen(icon,button):
            image=background(); paint(image,'item_mystic_medal',*icon[:2]); paint(image,'btn_purchase',*button[:2]); return frame_of(image)
        self.perception._column=None   # as on a fresh look: nothing seen yet (the class shares one perception)
        rois=[]; match=self.perception._match
        def spy(image,template,threshold,roi=None):
            rois.append(roi); return match(image,template,threshold,roi)
        with patch.object(self.perception,'_match',side_effect=spy):
            def buttons(frame,around):
                rois.clear(); listing=self.perception.find_listing(frame,'mystic_medal',around)
                self.assertIsNotNone(listing); return [roi for roi in rois if roi[2]!=61+2*RELOCATE_RADIUS]   # the purchase buttons' searches
            first=buttons(screen(item,(900,302,183,53)),item)
            self.assertEqual([(r[0],r[0]+r[2]) for r in first],[(261,WIDTH)]*2)   # from the item's right edge to the screen's
            second=buttons(screen((500,600,61,58),(900,602,183,53)),(500,600,61,58))
            self.assertEqual([(r[0],r[2]) for r in second],[(900-BUTTON_MARGIN,183+2*BUTTON_MARGIN)]*2)   # the column, in that row
            third=buttons(screen((500,600,61,58),(700,602,183,53)),(500,600,61,58))
            self.assertEqual([(r[0],r[2]) for r in third[:2]],[(900-BUTTON_MARGIN,183+2*BUTTON_MARGIN)]*2)   # not in the column
            self.assertEqual([(r[0],r[0]+r[2]) for r in third[2:]],[(561,WIDTH)]*2)                        # so: the whole row
            fourth=buttons(screen((500,600,61,58),(700,602,183,53)),(500,600,61,58))
            self.assertEqual([(r[0],r[2]) for r in fourth],[(700-BUTTON_MARGIN,183+2*BUTTON_MARGIN)]*2)   # the column is where it was found
    def test_the_half_size_search_is_only_for_a_near_miss(self):
        """Not found at full size with a score far below the threshold: nothing like the item is on the screen (absent
        items score 0.27-0.58), and the half-size search, which is for an icon a resized capture blurred to just
        under the threshold (0.95+ there), is skipped. A near miss (0.80+) still gets it."""
        frame=frame_of(background())
        with patch.object(self.perception,'_best',return_value=(None,0.3)), patch.object(self.perception,'_half') as half:
            self.assertIsNone(self.perception.find_item(frame,'mystic_medal'))
        half.assert_not_called()
        with patch.object(self.perception,'_best',return_value=(None,0.9)), patch.object(self.perception,'_half',return_value=None) as half:
            self.assertIsNone(self.perception.find_item(frame,'mystic_medal'))
        half.assert_called_once()
    def test_items_are_found_and_dimmed_ones_are_left_alone(self):
        image=background()
        paint(image,'item_mystic_medal',200,300)
        paint(image,'item_covenant_bookmark',200,460,scale=0.5)  # a sold listing is dimmed
        frame=frame_of(image)
        hit=self.perception.find_item(frame,'mystic_medal')
        self.assertEqual((hit.box,hit.score>=0.95),((200,300,61,58),True))
        self.assertIsNone(self.perception.find_item(frame,'covenant_bookmark'))
        self.assertIsNone(self.perception.find_item(frame,'friendship_point'))
        self.assertEqual(self.perception.find_item(frame,'mystic_medal',around=(203,297,61,58)).box,(200,300,61,58))
        self.assertIsNone(self.perception.find_item(frame,'mystic_medal',around=(600,100,61,58)))
    def test_listing_states(self):
        image=background()
        paint(image,'item_mystic_medal',200,300); paint(image,'btn_purchase',900,302)
        paint(image,'item_covenant_bookmark',200,460,scale=0.5); paint(image,'btn_purchase_disabled',900,464)
        available=self.perception.find_listing(frame_of(image),'mystic_medal',(200,300,61,58))
        self.assertEqual((available.state,available.item_box,available.button_box),('available',(200,300,61,58),(900,302,183,53)))
        self.assertEqual(available.baseline.counter_mask.shape,(30,53))
        sold=self.perception.find_listing(frame_of(image),'covenant_bookmark',(200,460,69,61))
        self.assertEqual((sold.state,sold.button_box,sold.baseline),('sold',(900,464,183,53),None))
        bare=background(); paint(bare,'item_mystic_medal',200,300)
        self.assertIsNone(self.perception.find_listing(frame_of(bare),'mystic_medal',(200,300,61,58)))
    def test_balances_are_read_from_the_shop_header_on_a_real_screen(self):
        """The user's secret shop screen of 2026-11-28 (1920x1200: ornamental borders around a 16:9 picture, shrunk to
        the 720P the app captures): the gold counter and, to its right, the skystone one."""
        with np.load(FIXTURE_SHOP) as arrays: screen=arrays['screen']
        self.assertEqual(self.perception.balances(frame_of(screen)),(2985147,10115))
    def test_the_balances_are_read_with_the_korean_model_first_and_the_default_one_as_a_backup(self):
        """Both read the user's real screen. The Korean model is the one every other number of the port is read
        with and the one seen working on Android; the default (English) model is tried only when the Korean reading
        is not exactly two counters."""
        with np.load(FIXTURE_SHOP) as arrays: screen=arrays['screen']
        models=[]; lines=self.perception._ocr.lines
        def spy(image,roi=None,model=''):
            models.append(model); return lines(image,roi,model)
        with patch.object(self.perception._ocr,'lines',side_effect=spy):
            self.assertEqual(self.perception.balances(frame_of(screen)),(2985147,10115))
        self.assertEqual(models,['ko'])
        reads=iter([[line for line in lines(screen,BALANCE_ROI,model='ko') if '10,115' not in line.text],None])   # one counter short
        with patch.object(self.perception._ocr,'lines',side_effect=lambda image,roi=None,model='': next(reads) or lines(screen,roi,model)):
            self.assertEqual(self.perception.balances(frame_of(screen)),(2985147,10115))
    def test_the_purchase_buttons_on_show_are_counted_on_a_real_screen(self):
        """The user's real screen of 2026-11-28: four buttons in one column at x 1063, three for sale and one sold.
        A list shown blank or covered while a refresh goes on shows none, which is what tells it from the list."""
        with np.load(FIXTURE_SHOP) as arrays: screen=arrays['screen']
        self.perception._column=None
        self.assertEqual(self.perception.buttons_shown(frame_of(screen)),4)
        self.assertEqual(self.perception._column[0],1063)                       # found: the column is known from now on
        self.assertEqual(self.perception.buttons_shown(frame_of(background())),0)
        self.assertFalse(self.perception.refresh_confirmation_shown(frame_of(screen)))   # never seen in this run: not looked for
    def test_nothing_is_guessed_from_a_header_that_does_not_show_both_counters(self):
        self.assertIsNone(self.perception.balances(frame_of(background())))
        image,_=text_screen([('2,985,147',779,25)],seed=9)
        self.assertIsNone(self.perception.balances(frame_of(image)))   # one number only
        image,_=text_screen([('2,985,147',779,25),('10,115',939,26),('3',895,26)],seed=11)
        self.assertIsNone(self.perception.balances(frame_of(image)))   # a third number in the strip: which is which
        image,_=text_screen([('2,985,147',779,25),('10,115',939,26),('14',1105,15)],seed=10)
        self.assertEqual(self.perception.balances(frame_of(image)),(2985147,10115))   # a badge outside the strip is nothing
    def test_purchase_outcome(self):
        image=background()
        paint(image,'item_mystic_medal',200,300); paint(image,'btn_purchase',900,302)
        baseline=self.perception.find_listing(frame_of(image),'mystic_medal',(200,300,61,58)).baseline
        self.assertEqual(self.perception.purchase_outcome(frame_of(image),baseline),'available')
        self.assertEqual(self.perception.purchase_outcome(frame_of(background()),baseline),'unknown')
        sold=image.copy(); paint(sold,'btn_purchase_disabled',900,302); paint(sold,'item_mystic_medal',200,300,scale=0.5)
        self.assertEqual(self.perception.purchase_outcome(frame_of(sold),baseline),'sold')
        moved=background()
        paint(moved,'item_mystic_medal',206,296,scale=0.5); paint(moved,'btn_purchase_disabled',906,298)
        self.assertEqual(self.perception.purchase_outcome(frame_of(moved),baseline),'sold')
    def _resized_shop(self):
        """Three items at mixed even/odd positions on a capture MaaFramework resized to 720P."""
        spots={'mystic_medal':(201,301),'covenant_bookmark':(203,461),'friendship_point':(200,623)}
        image=background(seed=31)
        for item,spot in spots.items(): paint(image,'item_'+item,*spot)
        paint(image,'btn_purchase',903,465)
        return frame_of(resized(image,1.5)),spots
    def test_half_resolution_finds_icons_whatever_their_parity_on_a_resized_capture(self):
        """A resized capture blurs an icon's fine detail and takes its full-size score down to the threshold.
        Averaging 2x2 blocks only pairs an icon's pixels when its edges are even, so all four pairings are tried."""
        frame,spots=self._resized_shop()
        for item,(x,y) in spots.items():
            hit=self.perception._half(frame.image,item)
            w,h=TEMPLATES['item_'+item+'_bgr'].shape[1],TEMPLATES['item_'+item+'_bgr'].shape[0]
            self.assertEqual(hit.box,(x,y,w,h),item); self.assertGreaterEqual(hit.score,THRESHOLDS['item'],item)
            _,full=self.perception._best(frame.image,f'shop/item_{item}.png',THRESHOLDS['item'])
            self.assertGreater(hit.score,full,item)   # half size is the steadier comparison
        bare=frame_of(resized(background(seed=31),1.5))
        for item in spots: self.assertIsNone(self.perception._half(bare.image,item))
    def test_the_scan_falls_back_to_half_resolution_and_says_so(self):
        frame,spots=self._resized_shop()
        original=self.perception._best
        def full_size_misses(image,template,threshold,roi=None):
            if template.startswith('shop/item_'): return None,0.93   # as on a capture where the icon blurred
            return original(image,template,threshold,roi)
        with patch.object(self.perception,'_best',side_effect=full_size_misses), \
                self.assertLogs('eabmobile.maa',level='INFO') as logged:
            found={item:self.perception.find_item(frame,item) for item in spots}
        self.assertEqual({item:hit.box[:2] for item,hit in found.items()},spots)
        self.assertTrue(all(hit.score>=THRESHOLDS['item'] for hit in found.values()))
        self.assertEqual(sum('반 해상도 비교로 찾음' in line for line in logged.output),3)
        # located again on a fresh capture for the purchase, and the row's purchase state read
        listing=self.perception.find_listing(frame,'covenant_bookmark',(203,461,69,61))
        self.assertEqual((listing.state,listing.button_box),('available',(903,465,183,53)))
    def test_a_near_miss_is_reported_with_its_score(self):
        image=background(); paint(image,'item_covenant_bookmark',200,460,scale=0.8)  # too dark for a listing
        with self.assertLogs('eabmobile.maa',level='INFO') as logged:
            self.assertIsNone(self.perception.find_item(frame_of(image),'covenant_bookmark'))
        self.assertTrue(any('성약의 책갈피 후보 유사도 9' in line and '미달' in line for line in logged.output),logged.output)
    def test_settled_and_region_changed(self):
        image=background()
        self.assertTrue(self.perception.settled(frame_of(image),frame_of(image.copy())))
        self.assertFalse(self.perception.settled(frame_of(image),frame_of(np.roll(image,120,axis=1))))
        noise=image.copy()
        noise[300:330,40:755]=np.clip(noise[300:330,40:755].astype(np.int16)+3,0,255)  # a faint change in one row
        self.assertTrue(self.perception.settled(frame_of(image),frame_of(noise)))
        self.assertTrue(self.perception.region_changed(frame_of(image),frame_of(np.roll(image,120,axis=1))))
    def test_region_changed(self):
        image=background()
        self.assertFalse(self.perception.region_changed(frame_of(image),frame_of(image.copy())))
        self.assertTrue(self.perception.region_changed(frame_of(image),frame_of(np.roll(image,120,axis=1))))
        small=image.copy(); paint(small,'btn_purchase_disabled',900,302)
        self.assertFalse(self.perception.region_changed(frame_of(image),frame_of(small)))
    def test_a_real_sold_row_is_recognised_as_sold(self):
        with np.load(FIXTURE_ROW,allow_pickle=False) as fixture: row=fixture['row']
        image=background(); image[200:330,40:755]=row
        frame=frame_of(image)
        self.assertIsNone(self.perception.find_item(frame,'friendship_point'))  # not offered for purchase again
        listing=self.perception.find_listing(frame,'friendship_point',(64,224,82,82))
        self.assertEqual((listing.state,listing.button_box,listing.baseline),('sold',(566,262,183,53),None))
    def test_score_is_the_masked_ncc_eab_computes(self):
        """MaaFramework's score must be masked TM_CCOEFF_NORMED (EAB's shape term), so EAB's thresholds carry over."""
        rng=np.random.default_rng(11)
        for index,stem in enumerate(('btn_purchase','btn_refresh','item_mystic_medal','btn_buy')):
            bgr,mask=TEMPLATES[stem+'_bgr'],TEMPLATES[stem+'_mask']
            height,width=bgr.shape[:2]
            image=rng.integers(0,40,(720,1280,3),dtype=np.uint8)
            noisy=np.clip(bgr.astype(np.int16)+rng.integers(-18,19,bgr.shape),0,255).astype(np.uint8)
            x,y=300,20+index*90
            image[y:y+height,x:x+width][mask]=noisy[mask]
            param=JTemplateMatch(template=[f'shop/{stem}.png'],threshold=[0.0],green_mask=True,roi=(x,y,width,height))
            score=float(self.engine.recognize(param,image).all_results[0].score)
            patch=image[y:y+height,x:x+width]
            self.assertAlmostEqual(score,masked_ncc(patch,bgr,mask),places=5,msg=stem)
            difference=patch.astype(np.int64)-bgr.astype(np.int64)
            expected=1.0-((difference**2*mask[...,None]).sum()/(int(mask.sum())*3))**0.5/255.0
            self.assertAlmostEqual(color_bound(patch,bgr,mask),expected,places=12,msg=stem)

if __name__=='__main__': unittest.main()
