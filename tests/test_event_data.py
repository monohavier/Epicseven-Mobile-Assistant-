"""The event port's data (tools/convert_event.py): EAB's screen layout and config as EAB ships them, and the archive
the agent reads — EAB's marker images as BGR with EAB's exclusions as holes of a mask. The parts that need EAB's
checkout (EAB_CHECKOUT=/path/to/EAB) compare with EAB's own files and are skipped without it."""
import json, os, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys_path = ROOT / 'resource-project' / 'agent'
import sys
sys.path.insert(0, str(sys_path))
DATA = ROOT / 'resource-project' / 'agent' / 'eabmobile' / 'event' / 'data'
ARCHIVE = ROOT / 'resource-project' / 'agent' / 'eabmobile' / 'maa' / 'data' / 'event_templates.npz'
EAB = Path(os.environ['EAB_CHECKOUT']) if os.environ.get('EAB_CHECKOUT') else None
PACKAGE = Path('src/event/events/minigame')
try:
    import numpy as np
    from PIL import Image
    from eabmobile.maa.event_perception import ARCHIVE as READ_BY_AGENT, load_templates
    WHY = None
except ImportError as exc:
    np = None; WHY = str(exc)

BUTTONS = ('bag_chest', 'coin_icon', 'sell_all_button', 'challenge_fail_back_button')
STATES = ('storage_modal_corner', 'upgrade_drawer_corner', 'challenge_modal_corner', 'challenge_running_gem',
          'challenge_result_corner', 'challenge_result_watermark', 'challenge_retry_icon')
MARKERS = ('bag_chest', 'coin_icon', 'sell_all_button', 'storage_modal_corner', 'upgrade_drawer_corner',
           'challenge_modal_corner', 'challenge_running_gem', 'challenge_result_corner', 'challenge_result_watermark',
           'challenge_retry_icon', 'challenge_fail_back_button')
FILES = {name: f'images/event/minigame/templates/buttons/{name}.png' for name in BUTTONS} \
      | {name: f'images/event/minigame/templates/states/{name}.png' for name in STATES}
REGION_KEYS = {'bag_full_badge': {'roi', 'min_pixels'}, 'stamina_working': {'roi', 'min_pixels'},
               'fever_ready_flame': {'roi', 'min_pixels'}, 'fever_active_border': {'roi', 'min_pixels'},
               'upgrade_available_arrow': {'roi', 'min_pixels'}, 'upgrade_new_badge': {'roi', 'min_pixels'},
               'upgrade_first_card': {'roi', 'min_change_diff'},
               'challenge_top_dots': {'slots', 'min_pixels_per_dot'}, 'challenge_popup_dots': {'slots', 'min_pixels_per_dot'}}
POINTS = {'bag_area': [892, 650], 'fever_button': [1031, 650], 'sell_all_button': [640, 626], 'modal_close': [640, 692],
          'mission_box': [1116, 131], 'upgrade_icon': [66, 456], 'upgrade_first_button': [148, 628],
          'upgrade_close': [320, 180], 'challenge_top_button': [640, 130], 'challenge_popup_button': [640, 632],
          'challenge_result_confirm': [640, 518], 'challenge_fail_back': [580, 516]}
CONFIG = {'event_id': 'minigame', 'enabled': True, 'auto_fever': True, 'auto_upgrade': True, 'auto_challenge': True,
          'bag_check_interval_sec': 300.0, 'poll_interval_sec': 2.0, 'fever_rest_backoff_sec': 20.0,
          'fever_verify_timeout_sec': 3.0, 'bag_transition_timeout_sec': 5.0, 'upgrade_backoff_sec': 30.0,
          'upgrade_retry_sell_count': 3, 'upgrade_effect_timeout_sec': 3.5, 'max_upgrades_per_visit': 30,
          'challenge_backoff_sec': 15.0, 'challenge_start_timeout_sec': 10.0, 'challenge_retry_upgrade_count': 1,
          'mission_tap_count': 5, 'mission_tap_interval_sec': 0.5, 'max_consecutive_unknown': 5, 'end_time': None}


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def layout():
    return load(DATA / 'event_layout.json')


def config():
    return load(DATA / 'event_config.json')


def inside(roi):
    x, y, w, h = roi
    return 0 <= x and 0 <= y and 0 < w and 0 < h and x + w <= 1280 and y + h <= 720


class Layout(unittest.TestCase):
    def test_the_layout_is_eab_s(self):
        self.assertEqual(layout()['reference_resolution'], [1280, 720])
        self.assertEqual(set(layout()), {'reference_resolution', 'markers', 'color_regions', 'popup_regions', 'points'})

    def test_the_eleven_markers_and_their_regions(self):
        """The regions lie on a 1280x720 screen and hold their image (the sell-all button is compared where it lies:
            its region is the image's own size)."""
        markers = layout()['markers']
        self.assertEqual(tuple(markers), MARKERS)
        for name, marker in markers.items():
            self.assertEqual(set(marker), {'file', 'roi', 'threshold'} | ({'exclusions', 'max_error'} if name == 'sell_all_button' else set()), name)
            self.assertEqual(marker['file'], FILES[name], name)
            self.assertTrue(inside(marker['roi']), name)
            self.assertEqual(marker['threshold'], 0.88 if name == 'sell_all_button' else 0.85, name)
        self.assertEqual(markers['sell_all_button']['roi'], [495, 592, 290, 68])
        self.assertEqual(markers['sell_all_button']['exclusions'], [[55, 14, 180, 40]])
        self.assertEqual(markers['sell_all_button']['max_error'], 0.10)

    def test_the_colour_regions_the_popup_and_the_points(self):
        current = layout()
        # nine regions: EAB v1.8.12 took the cost's (`upgrade_first_cost`) out — a cost in red no longer closes the drawer
        self.assertEqual(set(current['color_regions']), {'bag_full_badge', 'stamina_working', 'fever_ready_flame', 'fever_active_border',
                                                       'upgrade_available_arrow', 'upgrade_new_badge', 'upgrade_first_card',
                                                       'challenge_top_dots', 'challenge_popup_dots'})
        self.assertEqual({name: set(region) for name, region in current['color_regions'].items()}, REGION_KEYS)
        for name, region in current['color_regions'].items():
            if 'roi' in region:
                self.assertTrue(inside(region['roi']), name)
            else:
                self.assertEqual(len(region['slots']), 4, name)
                for slot in region['slots']:
                    self.assertTrue(inside(slot), (name, slot))
        self.assertEqual(set(current['popup_regions']), {'levelup_banner'})
        banner = current['popup_regions']['levelup_banner']
        for key in ('white_band_roi', 'below_band_roi', 'top_dim_roi'):
            self.assertTrue(inside(banner[key]), key)
        self.assertEqual(current['points'], POINTS)
        for name, (x, y) in current['points'].items():
            self.assertTrue(0 <= x < 1280 and 0 <= y < 720, name)

    def test_the_two_points_that_belong_to_a_marker_lie_inside_it(self):
        current = layout()
        for point, marker in (('sell_all_button', 'sell_all_button'), ('challenge_fail_back', 'challenge_fail_back_button')):
            x, y, w, h = current['markers'][marker]['roi']
            px, py = current['points'][point]
            self.assertTrue(x <= px < x + w and y <= py < y + h, point)

    def test_the_config_is_eab_s(self):
        self.assertEqual(config(), CONFIG)


@unittest.skipUnless(EAB is not None, 'EAB_CHECKOUT: a checkout of pelierze/EAB')
class AgainstEab(unittest.TestCase):
    def test_the_two_files_are_eab_s_bytes(self):
        for source, target in (('screen_layout.json', 'event_layout.json'), ('event_config.json', 'event_config.json')):
            self.assertEqual((DATA / target).read_bytes(), (EAB / PACKAGE / source).read_bytes(), target)


@unittest.skipUnless(np is not None, WHY or 'numpy and Pillow required')
class Archive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with np.load(ARCHIVE) as archive:
            cls.arrays = {name: archive[name] for name in archive.files}

    def test_every_marker_has_its_image_and_only_the_sell_all_button_a_mask(self):
        self.assertEqual(READ_BY_AGENT, ARCHIVE)
        self.assertEqual(set(self.arrays), {name + '_bgr' for name in MARKERS} | {'sell_all_button_mask'})
        self.assertEqual(set(load_templates()), set(self.arrays))
        for name in MARKERS:
            pixels = self.arrays[name + '_bgr']
            self.assertEqual((pixels.dtype, pixels.ndim), (np.uint8, 3), name)
            height, width = pixels.shape[:2]
            x, y, w, h = layout()['markers'][name]['roi']
            self.assertGreaterEqual((w, h), (width, height), name)   # the region is looked through for the image
            if name == 'sell_all_button':
                self.assertEqual((w, h), (width, height))            # compared where it lies, without a search
                mask = self.arrays['sell_all_button_mask']
                self.assertEqual((mask.dtype, mask.shape), (bool, (height, width)))
                expected = np.ones((height, width), bool)
                ex, ey, ew, eh = layout()['markers']['sell_all_button']['exclusions'][0]
                expected[ey:ey + eh, ex:ex + ew] = False
                self.assertTrue((mask == expected).all())


@unittest.skipUnless(np is not None and EAB is not None, WHY or 'EAB_CHECKOUT: a checkout of pelierze/EAB')
class ImagesAgainstEab(unittest.TestCase):
    def test_the_marker_images_are_eab_s(self):
        """EAB read each marker with IMREAD_COLOR: 8-bit BGR, the alpha channel dropped."""
        with np.load(ARCHIVE) as archive:
            for name in MARKERS:
                with Image.open(EAB / layout()['markers'][name]['file']) as image:
                    expected = np.ascontiguousarray(np.asarray(image.convert('RGB'))[:, :, ::-1])
                self.assertEqual(archive[name + '_bgr'].shape, expected.shape, name)
                self.assertTrue((archive[name + '_bgr'] == expected).all(), name)


if __name__ == '__main__':
    unittest.main()
