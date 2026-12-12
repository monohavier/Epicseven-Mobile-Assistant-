"""The exploration templates as converted (tools/convert_exploration.py): one BGR array per entry at the cropped
size, a mask exactly at the exclusion rectangles, and the PNG that MaaFramework matches equal to the array wherever
the mask is set. That the arrays are EAB's own pixels (OpenCV's decoder, EAB's loader arithmetic) is
tools/check_exploration_templates_against_opencv.py, which needs OpenCV and is not part of the suite."""
import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'resource-project'/'agent'))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tests'))
try:
    import numpy as np
    from PIL import Image
    from test_exploration_data import ARCHIVE, DATA, IMAGES, entries, layouts
    WHY=None
except ImportError as exc:
    np=None; WHY=str(exc)

GREEN=(0,255,0)  # BGR: what MaaFramework's green_mask leaves out of a template

@unittest.skipUnless(np is not None,WHY or 'numpy and Pillow required')
class Templates(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with np.load(ARCHIVE) as archive: cls.arrays={name:archive[name] for name in archive.files}
        cls.node,cls.recruit=layouts()
    def png(self,key):
        with Image.open(IMAGES/f'{key}.png') as image: return np.asarray(image.convert('RGB'))[...,::-1]
    def masked(self):
        """The entries with exclusions: 35 node markers and 5 recruitment markers."""
        return {'n_'+name for name,definition in self.node['markers'].items() if definition.get('exclude')} \
             | {'r_'+name for name,definition in self.recruit['markers'].items() if definition.get('exclude')}
    def test_every_entry_has_uint8_pixels_and_masks_only_where_there_are_exclusions(self):
        self.assertEqual({name[:-4] for name in self.arrays if name.endswith('_bgr')},entries())
        self.assertEqual({name[:-5] for name in self.arrays if name.endswith('_mask')},self.masked())
        self.assertEqual(set(self.arrays),{name+'_bgr' for name in entries()}|{name+'_mask' for name in self.masked()}|{'menu_outline'})
        for name in entries():
            pixels=self.arrays[name+'_bgr']
            self.assertEqual((pixels.dtype,pixels.ndim),(np.uint8,3),name); self.assertGreater(min(pixels.shape[:2]),0,name)
    def test_markers_are_cut_to_their_crop_and_regions_hold_them(self):
        for prefix,markers in (('n_',self.node['markers']),('r_',self.recruit['markers'])):
            for name,definition in markers.items():
                key=prefix+name; height,width=self.arrays[key+'_bgr'].shape[:2]
                if 'crop' in definition: self.assertEqual((width,height),tuple(definition['crop'][2:]),key)
                x,y,w,h=definition.get('region',[0,0,1280,720])
                self.assertGreaterEqual((w,h),(width,height),key)
                for index in range(1,len(definition.get('alternate_files',[]))+1):
                    self.assertEqual(self.arrays[f'{key}__alt{index}_bgr'].shape,self.arrays[key+'_bgr'].shape,key)
    def test_a_mask_is_all_kept_except_the_exclusion_rectangles(self):
        for prefix,markers in (('n_',self.node['markers']),('r_',self.recruit['markers'])):
            for name,definition in markers.items():
                key=prefix+name; height,width=self.arrays[key+'_bgr'].shape[:2]
                expected=np.ones((height,width),bool)
                for x,y,w,h in definition.get('exclude',[]): expected[y:y+h,x:x+w]=False
                if definition.get('exclude'):
                    self.assertEqual(self.arrays[key+'_mask'].dtype,bool,key)
                    self.assertTrue((self.arrays[key+'_mask']==expected).all(),key); self.assertTrue(expected.any(),key)
                else: self.assertFalse((self.arrays[key+'_bgr']==GREEN).all(axis=2).any(),key)  # no pure green where nothing is masked out
    def test_the_shipped_png_is_the_array_where_kept_and_green_where_excluded(self):
        for name in sorted(entries()):
            png=self.png(name)
            if name+'_mask' in self.arrays:
                keep=self.arrays[name+'_mask']
                self.assertTrue((png[keep]==self.arrays[name+'_bgr'][keep]).all(),name)
                self.assertTrue((png[~keep]==GREEN).all(),name)
            else: self.assertTrue((png==self.arrays[name+'_bgr']).all(),name)
    def test_blocked_icons_class_icons_and_theme_cards(self):
        for filename,crop in self.node['blocked_choice_crops'].items():
            width,height=crop[2:]
            self.assertEqual(self.arrays['blocked_'+Path(filename).stem+'_bgr'].shape,(height,width,3),filename)
        for role in ('knight','soul_weaver','thief','warrior'): self.assertEqual(self.arrays['class_'+role+'_bgr'].shape,(26,26,3),role)
        self.assertEqual((self.arrays['theme_select_supply_1_bgr'].shape[:2],self.arrays['theme_select_supply_2_bgr'].shape[:2]),((88,76),(88,77)))
    def test_the_menu_outline_model(self):
        """EAB's noncombat._outline(330, 94): a 1-pixel rounded frame, drawn with OpenCV, with the sparkle zone cleared."""
        outline=self.arrays['menu_outline']
        self.assertEqual((outline.dtype,outline.shape),(np.float32,(94,330)))
        self.assertTrue(set(np.unique(outline))<={0.0,1.0})
        # The lines, and the quarter arcs that reach 2 pixels past each line's end (how OpenCV rasterizes the arc)
        self.assertTrue((outline[2,14:317]==1).all()); self.assertFalse(outline[2,:14].any() or outline[2,317:].any())     # top
        self.assertTrue((outline[91,14:317]==1).all()); self.assertFalse(outline[91,:14].any() or outline[91,317:].any())   # bottom
        self.assertTrue((outline[16:78,2]==1).all()); self.assertFalse(outline[:14,2].any() or outline[81:,2].any())        # left
        self.assertTrue((outline[16:30,327]==1).all() and (outline[66:78,327]==1).all())                                      # right, around the sparkle
        self.assertFalse(outline[30:66,310:330].any())
        self.assertEqual((float(outline[6,7]),float(outline[7,6]),float(outline[6,6])),(1.0,1.0,0.0))  # the top-left corner arc

class Tool(unittest.TestCase):
    """tools/convert_exploration.py itself. NumPy and Pillow are all its templates need."""
    @classmethod
    def setUpClass(cls):
        import importlib.util
        spec=importlib.util.spec_from_file_location('convert_exploration',Path(__file__).resolve().parents[1]/'tools'/'convert_exploration.py')
        cls.tool=importlib.util.module_from_spec(spec); spec.loader.exec_module(cls.tool)
    def test_a_png_that_already_shows_the_same_pixels_is_left_as_it_is(self):
        """Run again with another Pillow (v0.3.10), the PNGs came out with other bytes for the same pixels, all 306
        of them: a change of two markers would have shown as a change of every file. A PNG is written again only
        when its pixels differ from what is there."""
        import tempfile
        bgr=np.arange(18,dtype=np.uint8).reshape(2,3,3); mask=np.ones((2,3),bool)
        with tempfile.TemporaryDirectory() as folder:
            out=Path(folder); arrays={}
            self.tool.ship(arrays,out,'x',bgr,mask)
            self.assertEqual(arrays,{'x_bgr':bgr})
            from PIL.PngImagePlugin import PngInfo
            note=PngInfo(); note.add_text('note','written another way')
            Image.fromarray(bgr[:,:,::-1]).save(out/'x.png',pnginfo=note)   # the same pixels in other bytes
            same=(out/'x.png').read_bytes()
            self.tool.ship(arrays,out,'x',bgr,mask)
            self.assertEqual((out/'x.png').read_bytes(),same)
            self.tool.ship(arrays,out,'x',bgr^0xFF,mask)       # other pixels: written
            self.assertNotEqual((out/'x.png').read_bytes(),same)
            with Image.open(out/'x.png') as image: self.assertTrue((np.asarray(image)==(bgr^0xFF)[:,:,::-1]).all())
    def test_a_file_that_is_not_the_image_is_written_over(self):
        import tempfile
        bgr=np.zeros((2,3,3),np.uint8); mask=np.ones((2,3),bool)
        with tempfile.TemporaryDirectory() as folder:
            out=Path(folder); (out/'x.png').write_bytes(b'not a png')
            self.tool.ship({},out,'x',bgr,mask)
            with Image.open(out/'x.png') as image: self.assertEqual(image.size,(3,2))

if __name__=='__main__': unittest.main()
