"""Template matching as EAB's chaos package does it, in NumPy (eabmobile.maa.matching). Expected values are the
formulas of OpenCV 4.8.1, EAB's pinned version, evaluated by direct sums; tools/check_matching_against_opencv.py
compares the maps with OpenCV itself on EAB's real templates and captures."""
import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'resource-project'/'agent'))
try:
    import numpy as np
    from eabmobile.maa import matching
    from eabmobile.maa.matching import color_error, find_best, find_portrait, find_unique, matches, matches_fixed_mask, ncc_map, peaks, resized, score_map, sqdiff_map
    WHY=None
except ImportError as exc:
    np=None; WHY=str(exc)


def windows(image,th,tw):
    for y in range(image.shape[0]-th+1):
        for x in range(image.shape[1]-tw+1): yield y,x,image[y:y+th,x:x+tw]


def reference_ncc(image,template,mask):
    """OpenCV's TM_CCOEFF_NORMED by direct sums: zero-mean over the kept pixels, per channel, summed."""
    th,tw=template.shape[:2]; image=np.asarray(image,np.float64); template=np.asarray(template,np.float64)
    out=np.zeros((image.shape[0]-th+1,image.shape[1]-tw+1))
    for y,x,window in windows(image,th,tw):
        count=tw*th if mask is None else int(mask.sum()); keep=np.ones((th,tw),bool) if mask is None else mask
        centred=template-(template*keep[...,None]).sum(axis=(0,1))/count
        total=(window*keep[...,None]).sum(axis=(0,1)); square=((window*window)*keep[...,None]).sum(axis=(0,1))
        below=np.sqrt(max(float((square-total*total/count).sum()),0.0)*float(((centred*keep[...,None])**2).sum()))
        out[y,x]=(window*centred*keep[...,None]).sum()/below if below>0 else (np.nan if mask is not None else 0.0)
    return out


@unittest.skipUnless(np is not None,WHY or 'numpy required')
class Maps(unittest.TestCase):
    def setUp(self):
        rng=np.random.default_rng(11)
        self.image=rng.integers(0,256,(26,31,3)).astype(np.uint8); self.template=rng.integers(0,256,(7,9,3)).astype(np.uint8)
        self.mask=np.ones((7,9),bool); self.mask[1:3,2:5]=False
    def test_an_unmasked_map_is_the_zero_mean_correlation_of_each_channel(self):
        mine=ncc_map(self.image,self.template)
        self.assertEqual(mine.shape,(20,23)); self.assertEqual(mine.dtype,np.float64)
        np.testing.assert_allclose(mine,reference_ncc(self.image,self.template,None),atol=1e-9,rtol=0)
    def test_a_masked_map_takes_its_statistics_over_the_mask(self):
        mine=ncc_map(self.image,self.template,self.mask)
        reference=reference_ncc(self.image,self.template,self.mask)
        ok=~np.isnan(reference)
        np.testing.assert_allclose(mine[ok],reference[ok],atol=1e-9,rtol=0)
        self.assertTrue(np.isnan(mine[~ok]).all())
    def test_an_image_smaller_than_the_template_gives_an_empty_map(self):
        small=self.image[:5,:8]
        self.assertEqual(ncc_map(small,self.template).shape,(0,0))
        self.assertEqual(ncc_map(small,self.template,self.mask).shape,(0,0))
        self.assertEqual(sqdiff_map(small,self.template,self.mask).shape,(0,0))

    def test_the_correlation_is_oriented_like_opencv_s(self):
        """A kernel that is one at its own (0, 0) corner makes the map a copy of the image's valid part."""
        image=np.arange(5*6,dtype=np.float64).reshape(5,6)
        kernel=np.zeros((2,3)); kernel[0,0]=1
        np.testing.assert_allclose(matching._correlations(image,[kernel],2,3)[0],image[:4,:4],atol=1e-9)
        kernel[:]=0; kernel[1,2]=1
        np.testing.assert_allclose(matching._correlations(image,[kernel],2,3)[0],image[1:5,2:6],atol=1e-9)
    def test_a_window_without_variance_scores_zero_unmasked_and_nan_masked(self):
        image=np.zeros((20,24,3),np.uint8); image[10:17,12:21]=self.template  # one real patch on a flat ground
        template=self.template.reshape(7,9,3)
        flat=ncc_map(image,template)
        self.assertEqual(flat[0,0],0.0); self.assertAlmostEqual(float(flat[10,12]),1.0,places=12)
        masked=ncc_map(image,template,self.mask)
        self.assertTrue(np.isnan(masked[0,0])); self.assertAlmostEqual(float(masked[10,12]),1.0,places=12)
    def test_the_masked_squared_difference_is_summed_over_the_mask(self):
        mine=sqdiff_map(self.image,self.template,self.mask)
        keep=self.mask[...,None]; expected=np.zeros_like(mine)
        for y,x,window in windows(self.image.astype(np.float64),7,9):
            expected[y,x]=(keep*(window-self.template)**2).sum()
        np.testing.assert_allclose(mine,expected,atol=1e-6,rtol=0)
    def test_score_map_follows_eab_s_match_template(self):
        """No mask: TM_CCOEFF_NORMED. Masked: min(shape, 1 - sqrt(SQDIFF / (pixels x 3)) / 255), NaN to -1.
        shape_only: the grey masked correlation, NaN to -1."""
        from eabmobile.maa import cv
        unmasked=score_map(self.image,self.template)
        np.testing.assert_allclose(unmasked,ncc_map(self.image,self.template),atol=1e-12,rtol=0)
        shape=ncc_map(self.image,self.template,self.mask); sq=sqdiff_map(self.image,self.template,self.mask)
        colour=1-np.sqrt(np.maximum(sq,0)/(int(self.mask.sum())*3))/255
        expected=np.minimum(np.where(np.isnan(shape),-1,shape),colour)
        np.testing.assert_allclose(score_map(self.image,self.template,self.mask),expected,atol=1e-9,rtol=0)
        grey=cv.bgr2gray(self.image).astype(np.float64); grey_t=cv.bgr2gray(self.template).astype(np.float64)
        grey_map=ncc_map(grey,grey_t,self.mask)
        np.testing.assert_allclose(score_map(self.image,self.template,self.mask,shape_only=True),np.where(np.isnan(grey_map),-1,grey_map),atol=1e-9,rtol=0)
        flat=np.zeros_like(self.image)
        self.assertFalse(np.isnan(score_map(flat,self.template,self.mask)).any()); self.assertFalse(np.isnan(score_map(flat,self.template)).any())

@unittest.skipUnless(np is not None,WHY or 'numpy required')
class Acceptance(unittest.TestCase):
    def setUp(self):
        rng=np.random.default_rng(3)
        self.screen=rng.integers(40,200,(120,160,3)).astype(np.uint8)
        self.template=rng.integers(0,256,(10,14,3)).astype(np.uint8)
    def test_color_error_is_the_mean_absolute_difference_over_255(self):
        sample=self.screen[20:30,40:54]
        self.assertAlmostEqual(color_error(sample,sample),0.0)
        lighter=np.clip(sample.astype(int)+51,0,255).astype(np.uint8)   # +51 = 0.2 of 255 everywhere
        self.assertAlmostEqual(color_error(lighter,sample),0.2,places=6)   # float32 arithmetic, as EAB's
        mask=np.ones((10,14),bool); mask[5:,:]=False
        self.assertAlmostEqual(color_error(lighter,sample,mask),0.2,places=6)
        lighter[5:,:]=sample[5:,:]                                       # changed only where the mask is empty
        self.assertAlmostEqual(color_error(lighter,sample,mask),0.2,places=6)
    def test_the_fixed_position_comparison(self):
        sample=self.screen[20:30,40:54].copy(); mask=np.ones((10,14),bool); mask[:, :4]=False
        self.assertTrue(matches_fixed_mask(sample,sample,mask,.9,.09))
        dim=np.clip(sample.astype(int)-30,0,255).astype(np.uint8)      # a uniform shade darker: shape kept, colour not
        self.assertFalse(matches_fixed_mask(dim,sample,mask,.9,.09))     # mean abs error 30/255 = .118 > .09
        self.assertFalse(matches_fixed_mask(dim,sample,mask,.9,.12))     # the error passes; 1 - RMSE/255 = .882 < .90
        self.assertTrue(matches_fixed_mask(dim,sample,mask,.8,.12))
        noise=(sample.astype(int)+np.where(np.arange(10*14).reshape(10,14)%2,-40,40)[...,None]).astype(np.uint8)
        self.assertFalse(matches_fixed_mask(noise,sample,mask,.9,.09))  # zero mean, so the cosine stays 1; the error and RMSE reject it
    def test_peaks_are_taken_highest_first_and_each_blanks_its_window(self):
        def grid():
            scores=np.full((12,16),-1.0)
            for (x,y),value in {(9,3):.97,(15,3):.96,(3,3):.95,(9,9):.93,(10,4):.96,(1,1):.5}.items(): scores[y,x]=value
            return scores
        # A template of 10 blanks x-5..x+5 and y-5..y+5 around a peak it takes: (10, 4) goes with (9, 3); six pixels away is free.
        self.assertEqual([(round(v,2),x,y) for v,x,y in peaks(grid(),.9,10,10)],[(.97,9,3),(.96,15,3),(.95,3,3),(.93,9,9)])
        self.assertEqual([(round(v,2),x,y) for v,x,y in peaks(grid(),.94,10,10)],[(.97,9,3),(.96,15,3),(.95,3,3)])
        self.assertEqual(list(peaks(grid(),.99,10,10)),[])
        many=np.zeros((40,40)); many[::4,::4]=.9
        self.assertEqual(len(list(peaks(many,.9,3,3,limit=7))),7)
    def test_equal_peaks_come_in_reading_order_whatever_the_arithmetic_noise(self):
        """Two pixel-identical patches score the same up to 1e-15; the one read first is taken first, on every screen."""
        scores=np.full((12,16),-1.0); scores[9,9]=.95+1e-12; scores[2,9]=.95
        self.assertEqual([(v,x,y) for v,x,y in peaks(scores,.9,10,10)],[(.95,9,2),(.95,9,9)])
        self.assertEqual(scores[9,9],.95+1e-12)   # the caller's map is left as it was
    def test_a_search_also_gives_its_candidates_and_the_peaks_taken_from_them(self):
        """v0.2.15: what is kept of a search over a big region is its candidates too, the positions at or above the
        threshold with their scores; the peaks taken from such a list are the peaks of the map, whatever the template,
        the threshold and the limit. The map's peaks are taken here by the rule as it was first written, one maximum
        of the map at a time."""
        from eabmobile.maa.matching import candidates, search, take_peaks
        def one_at_a_time(scores, threshold, tw, th, limit=100):
            scores=np.round(scores,matching.TIE)
            for _ in range(limit):
                index=int(np.argmax(scores)); score=float(scores.flat[index])
                if score<threshold: return
                y,x=divmod(index,scores.shape[1]); yield score,x,y
                scores[max(0,y-th//2):y+th//2+1,max(0,x-tw//2):x+tw//2+1]=-1
        rng=np.random.default_rng(11)
        for _ in range(30):
            scores=rng.random((23,31))*.2
            for _ in range(12):
                y,x=rng.integers(0,23),rng.integers(0,31); scores[y,x]=rng.random()*.1+.9   # a few high ones
            scores[5,7]=scores[9,20]=.95   # equal after rounding: reading order decides
            for threshold in (.9,.95):
                for tw,th in ((3,3),(7,5),(11,9)):
                    for limit in (100,3):
                        wanted=list(one_at_a_time(scores.copy(),threshold,tw,th,limit))
                        self.assertEqual(list(peaks(scores,threshold,tw,th,limit)),wanted)
                        self.assertEqual(list(take_peaks(candidates(scores,threshold),tw,th,limit)),wanted)
            kept=candidates(scores,.9)
            self.assertEqual(kept,sorted(kept,key=lambda c:(-c[0],c[2],c[1]))); self.assertTrue(all(v>=.9 for v,_,_ in kept))
        template=self.screen[20:30,40:54].copy(); self.screen[60:70,90:104]=template
        found,kept=search(self.screen,template,None,(0,0,160,120),.9,.055)
        self.assertEqual(found,matches(self.screen,template,None,(0,0,160,120),.9,.055)); self.assertEqual(sorted((x,y) for _,x,y in kept),[(40,20),(90,60)])
        self.assertEqual(search(self.screen,template,None,(0,0,160,121)),([],[]))
    def test_matches_on_a_fixed_masked_template(self):
        template=self.screen[20:30,40:54].copy(); mask=np.ones((10,14),bool); mask[:, :4]=False
        self.assertEqual(matches(self.screen,template,mask,(40,20,14,10)),[(40,20,14,10)])
        self.assertEqual(matches(self.screen,template,mask,(40,20,14,10),max_error=0.0),[(40,20,14,10)])   # an exact copy has error 0
        self.assertEqual(matches(self.screen,template,mask,(40,20,14,10),max_error=-1),[])
        self.assertEqual(matches(self.screen,template,mask,(40,20,15,10)),[(40,20,14,10)])   # a pixel larger: the sliding path finds it
    def test_matches_needs_the_score_and_the_colour(self):
        template=self.screen[20:30,40:54].copy()
        self.screen[60:70,90:104]=template                                              # a second exact copy
        dim=np.clip(template.astype(int)-70,0,255).astype(np.uint8); self.screen[60:70,10:24]=dim   # a dark one: shape, not colour
        self.assertEqual(sorted(matches(self.screen,template,None,(0,0,160,120),.9,.055)),[(40,20,14,10),(90,60,14,10)])
        self.assertEqual(sorted(matches(self.screen,template,None,(0,0,160,120),.9,.5)),[(10,60,14,10),(40,20,14,10),(90,60,14,10)])
        self.assertEqual(matches(self.screen,template,None,(0,0,160,120),1.5,.5),[])     # above every score
        self.assertEqual(matches(self.screen,template,None,(0,0,160,121)),[])            # the region leaves the screen
        self.assertEqual(matches(self.screen,template,None,(0,0,160,9)),[])              # smaller than the template
    def test_a_unique_peak_is_one_the_map_has_nowhere_else(self):
        """EAB RecruitmentObserver._find_template, a generic marker: the best peak, its colour, and no second peak."""
        template=self.screen[20:30,40:54].copy()
        self.assertEqual(find_unique(self.screen,template,None,(0,0,160,120)),(40,20,14,10))
        self.screen[60:70,90:104]=template
        self.assertIsNone(find_unique(self.screen,template,None,(0,0,160,120)))
        other=self.screen.copy(); other[20:30,40:54]=np.clip(template.astype(int)-90,0,255).astype(np.uint8)   # shape kept, colour not
        self.assertIsNone(find_unique(other,template,None,(0,0,160,120)))
        self.assertIsNone(find_unique(self.screen,template,None,(0,0,160,120),threshold=1.5))
        self.assertIsNone(find_unique(self.screen,template,None,(0,0,13,120)))
        self.assertIsNone(find_unique(self.screen,template,None,(150,0,20,120)))   # leaves the screen
    def test_the_best_peak_is_taken_without_a_colour_gate_and_outside_what_is_left_out(self):
        """EAB's role icons: repeated icons are expected and the background colour must not reject one."""
        template=self.screen[20:30,40:54].copy()
        self.screen[20:30,40:54]=template.astype(int)-40                     # a shade darker: a perfect shape, another colour
        near=template.copy(); near[5,7]=(int(near[5,7,0])+100)%256,0,0; self.screen[60:70,90:104]=near   # a little different
        self.assertEqual(find_best(self.screen,template,None,(0,0,160,120)),(40,20,14,10))
        self.assertEqual(find_best(self.screen,template,None,(0,0,160,120),leave_out=(30,10,40,30)),(90,60,14,10))   # the darker one left out
        self.assertIsNone(find_best(self.screen,template,None,(0,0,160,120),threshold=1.5))
    def test_a_portrait_is_the_top_most_of_its_looks(self):
        """EAB's portraits: every accepted peak of every look, and the one highest on the screen, leftmost of those."""
        look=self.screen[20:30,40:54].copy(); other_look=self.screen[80:90,30:44].copy()
        self.screen[20:30,40:54]=0; self.screen[80:90,30:44]=0
        self.screen[60:70,100:114]=look; self.screen[60:70,20:34]=look; self.screen[30:40,120:134]=other_look
        self.assertEqual(find_portrait(self.screen,[look,other_look],(0,0,160,120)),(120,30,14,10))
        self.assertEqual(find_portrait(self.screen,[look],(0,0,160,120)),(20,60,14,10))
        self.assertIsNone(find_portrait(np.zeros_like(self.screen),[look,other_look],(0,0,160,120)))
    def test_a_template_is_resized_as_eab_resizes_it(self):
        from eabmobile.maa import cv
        template=self.screen[20:30,40:54]
        self.assertEqual(resized(template,1.0).shape,(10,14,3))
        self.assertEqual(resized(template,.95).shape,(10,13,3))       # round(10 x .95) = 10, round(14 x .95) = 13
        np.testing.assert_array_equal(resized(template,1.1),cv.resize_linear(template,1.1,1.1))

if __name__=='__main__': unittest.main()
