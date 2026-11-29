"""The NumPy stand-ins for OpenCV that the exploration port needs. Expected values are OpenCV 4.8.1's reference
arithmetic (docs/TEST_REPORT.md, "영상 도구"); the comparison against OpenCV itself is tools/check_cv_against_opencv.py."""
import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'resource-project'/'agent'))
try:
    import numpy as np
    from eabmobile.maa import cv
    WHY=None
except ImportError as exc:
    np=None; WHY=str(exc)

@unittest.skipUnless(np is not None,WHY or 'numpy required')
class GrayAndHsv(unittest.TestCase):
    def test_gray_is_the_bt601_fixed_point_row(self):
        pixels=np.array([[[0,0,0],[255,255,255],[0,0,255],[0,255,0],[255,0,0],[80,28,118]]],np.uint8)
        # OpenCV: (B*3735 + G*19235 + R*9798 + 16384) >> 15. Pure red 76, green 150, blue 29.
        self.assertEqual(cv.bgr2gray(pixels).tolist(),[[0,255,76,150,29,61]])
    def test_hsv_pure_colours_and_grey(self):
        pixels=np.array([[[0,0,255],[0,255,0],[255,0,0],[80,28,118],[77,77,77],[0,0,0]]],np.uint8)
        hsv=cv.bgr2hsv(pixels)[0]
        self.assertEqual([tuple(int(v) for v in px) for px in hsv],[(0,255,255),(60,255,255),(120,255,255),(163,195,118),(0,0,77),(0,0,0)])
    def test_in_range(self):
        hsv=np.array([[[10,25,150],[41,25,150],[10,24,150],[10,25,151]]],np.uint8)
        self.assertEqual(cv.in_range(hsv,[10,25,150],[40,255,255]).tolist(),[[True,False,False,True]])

class Edges(unittest.TestCase):
    def test_sobel3_measures_the_gradient_with_replicated_borders(self):
        image=np.zeros((5,5),np.uint8); image[:,3:]=200
        dx,dy=cv.sobel3(image)
        self.assertEqual(int(dx[2,2]),800); self.assertEqual(int(dx[0,2]),800)  # (200-0) * (1+2+1), border rows included
        self.assertEqual(int(dy.max()),0); self.assertEqual(int(dx[2,0]),0)
    def test_canny_marks_the_two_sides_of_a_bar(self):
        image=np.zeros((40,60),np.uint8); image[:,20:40]=255
        edges=cv.canny(image,20,50)>0
        # Both sides of each step carry the same magnitude; the thinning keeps the left one of each pair.
        self.assertEqual(sorted(set(np.nonzero(edges)[1].tolist())),[19,39])
        self.assertFalse(cv.canny(np.zeros((40,60),np.uint8),20,50).any())
    def test_canny_keeps_a_weak_pixel_only_next_to_a_strong_one(self):
        strong=np.zeros((5,5),bool); weak=np.zeros((5,5),bool); strong[0,0]=True; weak[4,4]=True
        self.assertFalse(cv.connected_to(strong,weak).any())
        weak[1,1]=True
        self.assertEqual(np.argwhere(cv.connected_to(strong,weak)).tolist(),[[1,1]])
    def test_dilate_grows_a_pixel_to_the_kernel(self):
        image=np.zeros((7,7),np.uint8); image[3,3]=255
        grown=cv.dilate(image,3)>0
        self.assertEqual(np.argwhere(grown).tolist(),[[y,x] for y in (2,3,4) for x in (2,3,4)])

class Resize(unittest.TestCase):
    def test_identity(self):
        image=np.arange(2*3*3,dtype=np.uint8).reshape(2,3,3)
        self.assertTrue((cv.resize_linear(image,1.0,1.0)==image).all())
    def test_vertical_pass_follows_the_fixed_point_formula(self):
        # 74 rows to 44: the first target row takes 1350/2048 of row 0 and 698/2048 of row 1.
        # ((1350 * ((p0 * 2048) >> 4)) >> 16) + ((698 * ((p1 * 2048) >> 4)) >> 16) + 2) >> 2
        image=np.zeros((74,4,3),np.uint8); image[:]=57; image[0]=[[0],[50],[58],[255]]; image[1]=57
        self.assertEqual(cv.resize_linear(image,1.0,44/74)[0,:,0].tolist(),[19,52,57,187])
    def test_the_border_row_keeps_the_weights_it_was_given(self):
        # Upscaling 74 rows to 78: the first target row sits at -0.024. OpenCV does not copy the row: it takes
        # 49/2048 and 1999/2048 of row 0 twice, and the truncations inside the formula cost one level there.
        image=np.tile((np.arange(75,dtype=np.int64)*3%251).astype(np.uint8),(74,1))
        self.assertEqual((int(cv.resize_linear(image,1.05,1.05)[0,3]),int(cv.resize_linear(image,1.05,1.0)[0,3])),(8,9))
    def test_a_clamped_border_column_is_copied_with_weight_2048(self):
        ramp=np.arange(64,dtype=np.uint8).reshape(1,64)
        out=cv.resize_linear(ramp,2.625,1.0)[0]
        self.assertEqual((int(out[0]),int(out[-1])),(0,63))
    def test_area_half_is_the_mean_of_each_block(self):
        block=np.zeros((2,2,3),np.uint8); block[1,1,1]=1; block[1,1,2]=2  # one 2x2 block: 0 0 / 0 1 (and 2) per channel
        self.assertEqual(cv.resize_area_half(block).tolist(),[[[0,0,1]]])

class Components(unittest.TestCase):
    def test_runs_join_across_rows_by_connectivity(self):
        # 8:10 touches 5:8 at a corner only; 22:23 sits directly below 20:25.
        mask=np.zeros((3,40),bool); mask[0,5:8]=True; mask[0,20:25]=True; mask[1,8:10]=True; mask[1,22:23]=True
        labels,count=cv.label(mask,8)
        self.assertEqual(count,2)
        self.assertEqual(int(mask.sum()),int((labels>0).sum()))
        self.assertEqual(cv.label(mask,4)[1],3)  # a corner touch is not a 4-connected path
        self.assertEqual(sorted(b[:4] for b in cv.component_boxes(mask,8)),[(5,0,5,2),(20,0,5,2)])
        self.assertEqual(sorted(b[:4] for b in cv.component_boxes(mask,4)),[(5,0,3,1),(8,1,2,1),(20,0,5,2)])
    def test_outer_borders_and_holes(self):
        shape=np.zeros((80,120),np.uint8)
        shape[10:51,10:61]=1; shape[20:31,20:31]=0       # a filled rectangle with a square hole
        yy,xx=np.mgrid[0:80,0:120]; shape[(yy-40)**2+(xx-90)**2<=400]=1; shape[(yy-40)**2+(xx-90)**2<=64]=0
        shape[60:76,70:111]=1
        self.assertEqual(sorted(cv.contour_boxes(shape>0,'external')),[(10,10,51,41),(70,20,41,56)])
        # a hole's border is the foreground around it: its rectangle is the hole grown by one pixel
        self.assertEqual(sorted(cv.contour_boxes(shape>0,'tree')),[(10,10,51,41),(19,19,13,13),(70,20,41,56),(81,31,19,19)])

class Thresholds(unittest.TestCase):
    def test_adaptive_threshold_on_uniform_and_contrasted_images(self):
        self.assertTrue((cv.adaptive_threshold(np.full((30,30),90,np.uint8))==255).all())
        image=np.full((60,60),200,np.uint8); image[27:33,27:33]=0   # a dark dot: darker than its neighbourhood
        out=cv.adaptive_threshold(image)
        self.assertEqual((int(out[30,30]),int(out[2,2])),(0,255))
    def test_correlate_sums_products_at_every_offset(self):
        image=np.arange(16,dtype=np.float64).reshape(4,4); template=np.array([[1.,0.],[0.,2.]])
        out=cv.correlate(image,template)
        self.assertEqual(out.shape,(3,3))
        self.assertAlmostEqual(float(out[1,1]),float((image[1:3,1:3]*template).sum()))
        self.assertAlmostEqual(float(out[0,2]),float((image[0:2,2:4]*template).sum()))

if __name__=='__main__': unittest.main()
