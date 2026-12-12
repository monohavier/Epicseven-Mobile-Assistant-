"""The event port's reader: EAB's minigame observer (src/event/events/minigame/observer.py, classify_frame) in NumPy.
The screen is told by its icons and its colours, never by its lettering, so the Korean and the English game read the
same. The templates are what tools/convert_event.py made of EAB's (maa/data/event_templates.npz); the regions,
thresholds and points are EAB's screen_layout.json (event/data/event_layout.json)."""
from pathlib import Path

import numpy as np

from ..event.layout import event_layout
from ..event.perception import Observation, ScreenState
from . import cv
from .matching import matches_fixed_mask, ncc_map

ARCHIVE = Path(__file__).resolve().parent / 'data' / 'event_templates.npz'


def load_templates(archive=ARCHIVE) -> dict:
    """The templates of the event: <marker>_bgr, and <marker>_mask where EAB excludes part of the marker."""
    with np.load(archive) as data:
        return {name: data[name] for name in data.files}


def _crop(frame, roi):
    x, y, w, h = (int(value) for value in roi)
    return frame[y:y + h, x:x + w]


def _hsv(bgr):
    return cv.bgr2hsv(bgr)


def _count(hsv, hue, saturation, value):
    """The pixels whose hue is in `hue` (a range, with the wrap-around of red given as a second range), and whose
    saturation and value are at least the given ones."""
    low, high = hue[0]
    inside = (hsv[:, :, 0] >= low) & (hsv[:, :, 0] <= high)
    if len(hue) > 1:
        low, high = hue[1]
        inside |= (hsv[:, :, 0] >= low) & (hsv[:, :, 0] <= high)
    return int((inside & (hsv[:, :, 1] >= saturation) & (hsv[:, :, 2] >= value)).sum())


RED = ((0, 10), (170, 255))
CYAN, FIRE, FEVER_BORDER, ARROW = ((82, 105),), ((0, 32),), ((0, 30),), ((0, 25), (170, 255))
COST_YELLOW, COST_RED, CHALLENGE_GREEN = ((15, 38),), ((0, 10), (168, 255)), ((35, 85),)
# EAB's eight colour counts, as (region kind, hue, saturation, value)
COUNTS = {
    'red': (RED, 120, 90),
    'cyan': (CYAN, 140, 150),
    'fire': (FIRE, 110, 200),
    'fever_border': (FEVER_BORDER, 140, 180),
    'arrow': (ARROW, 110, 160),
    'cost_yellow': (COST_YELLOW, 100, 150),
    'cost_red': (COST_RED, 110, 120),
    'challenge_green': (CHALLENGE_GREEN, 80, 80),
}


SCORE_KEY = {'challenge_fail_back_button': 'challenge_fail_back'}


class EventScreenReader:
    """Classifies 1280x720 BGR frames with EAB's rules. The layout and the templates are read once."""

    def __init__(self, arrays=None, layout=None):
        self.layout = layout if layout is not None else event_layout()
        self.arrays = arrays if arrays is not None else load_templates()

    def bind(self, *adapters) -> None:
        """Every call of a slice arrives with a new context and re-binds what the runner holds (ScriptSlice._slice).
        Nothing is asked of MaaFramework here — the markers are read in NumPy — so there is nothing to re-bind."""

    @staticmethod
    def _count(kind, bgr):
        hue, saturation, value = COUNTS[kind]
        return _count(_hsv(bgr), hue, saturation, value)

    def _match(self, frame, name):
        """EAB _match_marker: the best score of the marker's template in the marker's region, and the centre of the
        match on the screen."""
        roi = self.layout['markers'][name]['roi']
        template = self.arrays[name + '_bgr']
        scores = ncc_map(_crop(frame, roi), template)
        index = int(np.argmax(scores))
        my, mx = divmod(index, scores.shape[1])
        return (float(scores.flat[index]),
                (int(roi[0] + mx + template.shape[1] // 2), int(roi[1] + my + template.shape[0] // 2)))

    def _masked(self, frame, name):
        """EAB _matches_masked_marker: the marker compared where it lies (its region is its own size), without a search."""
        marker = self.layout['markers'][name]
        template = self.arrays[name + '_bgr']
        sample = _crop(frame, marker['roi'])
        if sample.shape[:2] != template.shape[:2]:
            return False
        return matches_fixed_mask(sample, template, self.arrays.get(name + '_mask'),
                                  float(marker.get('threshold', 0.88)), float(marker.get('max_error', 0.10)))

    def _measure_dots(self, frame, cfg):
        """EAB _measure_challenge_dots: whether all four lights of a Challenge button are on, and their pixel counts."""
        if not cfg:
            return False, []
        minimum = int(cfg.get('min_pixels_per_dot', 50))
        counts = [self._count('challenge_green', _crop(frame, slot)) for slot in (cfg.get('slots') or [])]
        return len(counts) == 4 and all(count >= minimum for count in counts), counts

    def first_upgrade_card(self, image):
        """The leftmost card of the upgrade drawer (a copy), or None without a frame."""
        if image is None or not isinstance(image, np.ndarray) or image.size == 0:
            return None
        cfg = self.layout.get('color_regions', {}).get('upgrade_first_card')
        if not cfg:
            return None
        return _crop(np.asarray(image)[:, :, :3], cfg['roi']).copy()

    def card_changed(self, before, after):
        """Whether the leftmost card looks different after the tap than before (EAB card_changed)."""
        if before is None or after is None or before.shape != after.shape:
            return False
        minimum = float(self.layout.get('color_regions', {}).get('upgrade_first_card', {}).get('min_change_diff', 8.0))
        return float(np.abs(before.astype(np.float32) - after.astype(np.float32)).mean()) >= minimum

    def _point(self, key):
        coords = self.layout.get('points', {}).get(key)
        if not coords or len(coords) != 2:
            raise ValueError(f'레이아웃 좌표가 누락되었습니다: {key}')
        return (int(coords[0]), int(coords[1]))

    def _levelup_banner(self, frame, details):
        """The forge's level-up popup: a white band across the screen over a dimmed game, its top dimmed too."""
        cfg = self.layout.get('popup_regions', {}).get('levelup_banner')
        if not cfg:
            return False
        white = float((_crop(frame, cfg['white_band_roi']).min(axis=2) > 225).mean())
        below = float(_crop(frame, cfg['below_band_roi']).mean())
        top = float(_crop(frame, cfg['top_dim_roi']).mean())
        details['levelup_white_frac'] = round(white, 4)
        details['levelup_below_mean'] = round(below, 2)
        details['levelup_top_mean'] = round(top, 2)
        return white >= float(cfg['min_white_fraction']) and below <= float(cfg['max_below_mean']) and top <= float(cfg['max_top_mean'])

    def classify(self, image, timestamp=0.0):
        """EAB classify_frame: the state of a 1280x720 BGR screen (a fourth channel is dropped; another size is read as
        it lies). The first of EAB's conditions that holds."""
        if image is None or not isinstance(image, np.ndarray) or image.size == 0:
            raise ValueError('빈 프레임은 판별할 수 없습니다.')
        frame = np.asarray(image)
        if frame.ndim == 3 and frame.shape[2] == 4:
            frame = frame[:, :, :3]
        markers = self.layout['markers']
        regions = self.layout['color_regions']

        # every marker but the sell-all button, which is compared where it lies (EAB asks no score of it)
        scores, found = {}, {}
        for name in markers:
            if name != 'sell_all_button':
                scores[name], found[name] = self._match(frame, name)

        def seen(name):
            return scores[name] >= float(markers[name].get('threshold', 0.85))

        # EAB names the failure button's score `challenge_fail_back_score`
        details = {SCORE_KEY.get(name, name) + '_score': round(scores[name], 4) for name in scores}
        chest_ok, coin_ok = seen('bag_chest'), seen('coin_icon')
        corner_ok = seen('storage_modal_corner')
        upgrade_corner_ok = seen('upgrade_drawer_corner')
        challenge_corner_ok = seen('challenge_modal_corner')
        running_ok = seen('challenge_running_gem')
        retry_icon_ok = seen('challenge_retry_icon')
        result_corner_ok = seen('challenge_result_corner')
        watermark_ok = seen('challenge_result_watermark')
        fail_back_ok = seen('challenge_fail_back_button')
        on_main = chest_ok and coin_ok

        if corner_ok:
            sell_active = self._masked(frame, 'sell_all_button')
            details['sell_button_active'] = sell_active
            if sell_active or not on_main:
                confirm = self._point('sell_all_button') if sell_active else self._point('modal_close')
                return Observation(screen_state=ScreenState.BAG_OPEN, confirm_button_pos=confirm, details=details)

        if upgrade_corner_ok and not on_main:
            cost = regions.get('upgrade_first_cost')
            if cost:
                red_px = self._count('cost_red', _crop(frame, cost['roi']))
                yellow_px = self._count('cost_yellow', _crop(frame, cost['roi']))
                details['upgrade_cost_red_px'] = red_px
                details['upgrade_cost_yellow_px'] = yellow_px
                details['first_upgrade_red_cost'] = (red_px >= int(cost.get('min_red_pixels', 35))) and (red_px >= yellow_px)
            return Observation(screen_state=ScreenState.UPGRADE_OPEN, confirm_button_pos=self._point('upgrade_first_button'),
                               details=details)

        if challenge_corner_ok and not corner_ok and not upgrade_corner_ok and not on_main:
            popup_ready, popup_counts = self._measure_dots(frame, regions.get('challenge_popup_dots'))
            details['challenge_popup_dots'] = popup_counts
            details['popup_challenge_ready'] = popup_ready
            return Observation(screen_state=ScreenState.CHALLENGE_OPEN, challenge_ready=popup_ready,
                               confirm_button_pos=self._point('challenge_popup_button') if popup_ready else self._point('modal_close'),
                               details=details)

        if result_corner_ok and watermark_ok and not corner_ok and not upgrade_corner_ok and not challenge_corner_ok and not on_main:
            return Observation(screen_state=ScreenState.CHALLENGE_RESULT, confirm_button_pos=self._point('challenge_result_confirm'),
                               details=details)

        if result_corner_ok and fail_back_ok and not watermark_ok and not corner_ok and not upgrade_corner_ok \
                and not challenge_corner_ok and not on_main:
            return Observation(screen_state=ScreenState.CHALLENGE_FAILED, confirm_button_pos=found['challenge_fail_back_button'],
                               details=details)

        if (running_ok or retry_icon_ok) and not on_main:
            return Observation(screen_state=ScreenState.CHALLENGE_RUNNING, details=details)

        if on_main:
            bag_full_cfg = regions['bag_full_badge']
            stamina_cfg = regions['stamina_working']
            fever_cfg = regions['fever_ready_flame']
            fever_active_cfg = regions.get('fever_active_border')
            upgrade_arrow_cfg = regions.get('upgrade_available_arrow')
            upgrade_new_cfg = regions.get('upgrade_new_badge')

            red_px = self._count('red', _crop(frame, bag_full_cfg['roi']))
            cyan_px = self._count('cyan', _crop(frame, stamina_cfg['roi']))
            fire_px = self._count('fire', _crop(frame, fever_cfg['roi']))
            fever_active_px = self._count('fever_border', _crop(frame, fever_active_cfg['roi'])) if fever_active_cfg else 0
            upgrade_arrow_px = self._count('arrow', _crop(frame, upgrade_arrow_cfg['roi'])) if upgrade_arrow_cfg else 0
            upgrade_new_badge_px = self._count('arrow', _crop(frame, upgrade_new_cfg['roi'])) if upgrade_new_cfg else 0

            bag_full = red_px >= int(bag_full_cfg['min_pixels'])
            is_working = cyan_px >= int(stamina_cfg['min_pixels'])
            fever_active = bool(fever_active_cfg) and fever_active_px >= int(fever_active_cfg['min_pixels'])
            fever_ready = (not fever_active) and (fire_px >= int(fever_cfg['min_pixels']))
            upgrade_available = bool(upgrade_arrow_cfg) and upgrade_arrow_px >= int(upgrade_arrow_cfg['min_pixels'])
            upgrade_new_badge = bool(upgrade_new_cfg) and upgrade_new_badge_px >= int(upgrade_new_cfg['min_pixels'])
            challenge_ready, top_counts = self._measure_dots(frame, regions.get('challenge_top_dots'))

            details.update({
                'bag_full_red_px': red_px,
                'stamina_cyan_px': cyan_px,
                'fever_fire_px': fire_px,
                'fever_active_border_px': fever_active_px,
                'upgrade_arrow_px': upgrade_arrow_px,
                'upgrade_new_badge_px': upgrade_new_badge_px,
                'challenge_top_dots': top_counts,
            })

            if bag_full:
                state = ScreenState.BAG_FULL
            elif fever_active:
                state = ScreenState.MAIN_FEVER_ACTIVE
            elif is_working:
                state = ScreenState.MAIN_ACTIVE
            else:
                state = ScreenState.MAIN_RESTING

            return Observation(
                screen_state=state,
                fever_ready=fever_ready,
                is_resting=(state == ScreenState.MAIN_RESTING),
                bag_full_indicator=bag_full,
                upgrade_available=upgrade_available,
                upgrade_new_badge=upgrade_new_badge,
                challenge_ready=challenge_ready,
                fever_button_pos=self._point('fever_button'),
                bag_button_pos=self._point('bag_area'),
                upgrade_button_pos=self._point('upgrade_icon') if (upgrade_available or upgrade_new_badge) else None,
                challenge_button_pos=self._point('challenge_top_button') if challenge_ready else None,
                details=details,
            )

        if self._levelup_banner(frame, details):
            return Observation(screen_state=ScreenState.REWARD_POPUP, confirm_button_pos=self._point('modal_close'),
                               details=details)

        return Observation(screen_state=ScreenState.UNKNOWN, details=details)
