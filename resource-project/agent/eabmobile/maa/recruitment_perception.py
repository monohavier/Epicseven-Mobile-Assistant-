"""EAB's RecruitmentObserver and ThemeSelectionDetector (src/chaos/observer.py, theme_selection.py) on the port's
matching core. Read-only: hero recruitment is told by the role icons, the portraits and the gold outline of a
selected card, never by names (the game's languages differ), and every click target is looked up again at use.

On a phone a search in NumPy is slow (v0.2.16, native.py), so where there is a matcher every search is asked of
MaaFramework's own first, and NumPy decides only what it cannot answer. What is found is the same either way.
"""
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import cv
from .matching import find_best, find_portrait, find_unique, score_map
from .native import CANNOT
from .node_perception import DATA, RECRUIT_LAYOUT, _peak, load_templates


@dataclass(frozen=True)
class ThemeObservation:
    state: str  # unselected, selected, unknown
    bounds: tuple
    shape_scores: tuple
    color_errors: tuple


class ThemeSelection:
    """Whether the theme card is selected, told by its shape and its absolute colour together. Correlation finds
    the card but misses much of the colour shift of selecting it; the normalized mean BGR error tells the two
    states apart. An ambiguous or unrelated screen is `unknown`."""

    def __init__(self, templates, *, min_shape_score=.90, max_color_error=.06, min_color_margin=.04, matcher=None):
        self.templates = tuple(templates)
        self.matcher = matcher   # a NativeMatcher asked for the best score of the screen first (None: NumPy alone)
        if len(self.templates) != 2:
            raise ValueError('테마 선택 전·후 템플릿을 읽을 수 없습니다.')
        self.min_shape_score, self.max_color_error, self.min_color_margin = min_shape_score, max_color_error, min_color_margin

    def observe(self, screen):
        scores, errors, boxes = [], [], []
        for template in self.templates:
            height, width = template.shape[:2]
            if screen is None or screen.ndim != 3 or screen.shape[2] != 3 or screen.shape[0] < height or screen.shape[1] < width:
                return ThemeObservation('unknown', None, (0.0, 0.0), (1.0, 1.0))
            asked = None if self.matcher is None else self.matcher.peak(screen, template, (0, 0, screen.shape[1], screen.shape[0]))
            if asked is CANNOT:
                asked = None   # the framework saw nothing of it (under 0.1 everywhere): where the best is, is NumPy's to say
            score, x, y = asked if asked is not None else _peak(score_map(screen, template))
            sample = screen[y:y + height, x:x + width]
            scores.append(score)
            errors.append(float(np.abs(sample.astype(np.float32) - template).mean() / 255.0))
            boxes.append((x, y, width, height))
        winner = int(errors[1] < errors[0])
        other = 1 - winner
        # Both templates show the same card, though their crops differ in size.
        centers = [(x + w / 2, y + h / 2) for x, y, w, h in boxes]
        same_card = all(abs(a - b) <= 20 for a, b in zip(*centers))
        known = (same_card and min(scores) >= self.min_shape_score and errors[winner] <= self.max_color_error
                 and errors[other] - errors[winner] >= self.min_color_margin)
        return ThemeObservation(('unselected', 'selected')[winner] if known else 'unknown', boxes[winner] if known else None,
                                tuple(scores), tuple(errors))


class RecruitmentPerception:
    """EAB's RecruitmentObserver for the party `hero_ids` (the four classes' default heroes unless given)."""

    def __init__(self, data=DATA, layout=RECRUIT_LAYOUT, hero_ids=None, matcher=None):
        self.config = json.loads(Path(layout).read_text(encoding='utf-8'))
        self.matcher = matcher   # a NativeMatcher: every search is asked of it first (None: NumPy alone)
        self._frame, self._found = None, {}   # the frame last read, and what each lookup found on it
        if hero_ids is None:
            hero_ids = [self.config['classes'][key]['default_hero'] for key in self.config['class_order']]
        if not hero_ids or any(key not in self.config['heroes'] for key in hero_ids):
            raise ValueError('지원하지 않는 영웅 구성입니다.')
        self.heroes = [dict(self.config['heroes'][key], id=key) for key in hero_ids]
        if len({hero['class'] for hero in self.heroes}) != len(self.heroes):
            raise ValueError('직업마다 영웅 한 명만 선택할 수 있습니다.')
        self.heroes.sort(key=lambda hero: self.config['class_order'].index(hero['class']))
        everything = load_templates(data, 'r_')
        cards = load_templates(data, 'theme_')
        self.theme = ThemeSelection((cards['select_supply_1'][0], cards['select_supply_2'][0]), matcher=matcher)
        self.role_icon_markers = {role['header'] for role in self.config['classes'].values()}
        self.portrait_markers = {hero['portrait'] for hero in self.config['heroes'].values()}
        # EAB loads the markers the chosen heroes need; a name outside them is never found.
        needed = {'start', 'unlock', 'confirm_theme', 'recruit_card', 'filter', 'filter_panel', 'recruit_active', 'completed',
                  'start_frame', 'entry_symbol'}
        for element in ('dark', 'fire', 'ice', 'forest', 'light'):
            needed.add(element + '_2')
            if element + '_1' in self.config['markers']:
                needed.add(element + '_1')
        for hero in self.heroes:
            role = self.config['classes'][hero['class']]
            needed.update((role['anchor'], role['header'], role['completed_icon'], hero['portrait'], hero['selected'],
                           hero['completed_name'], hero['element'] + '_1'))
            fallback_id = hero.get('fallback') or role.get('default_hero')
            if fallback_id and fallback_id in self.config['heroes']:
                fallback = self.config['heroes'][fallback_id]
                needed.update((fallback['portrait'], fallback['selected'], fallback['completed_name'], fallback['element'] + '_1'))
        self.templates = {name: everything[name] for name in sorted(needed)}
        self.template_variants = {}
        for name in sorted(self.templates):
            if name in self.portrait_markers:
                variants = [self.templates[name]]
                for index in range(1, 1 + len(self.config['markers'][name].get('alternate_files', []))):
                    variants.append((everything[f'{name}__alt{index}'][0], None))
                self.template_variants[name] = tuple(variants)

    def validate_screen(self, screen):
        if screen is None:
            raise RuntimeError('ADB 화면 이미지를 읽지 못했습니다.')
        if (screen.shape[1], screen.shape[0]) != tuple(self.config['reference_size']):
            raise RuntimeError('자동 탐사는 1280×720 화면에서 실행해 주세요.')

    def _find_template(self, screen, name, region=None):
        """The same lookup is made once for as long as the same frame is read (a role icon's lookup asks for the
        filter panel again, four times a screen)."""
        if name not in self.templates:
            return None
        key = (name, tuple(int(value) for value in region) if region is not None else None)
        if screen is not self._frame:
            self._frame, self._found = screen, {}
        if key not in self._found:   # a lookup that found nothing is remembered too
            self._found[key] = self._search(screen, name, region)
        return self._found[key]

    def _search(self, screen, name, region):
        definition = self.config['markers'][name]
        region = region if region is not None else definition.get('region', [0, 0, 1280, 720])
        x, y, w, h = (int(value) for value in region)
        template, mask = self.templates[name]
        th, tw = template.shape[:2]
        if h < th or w < tw or x < 0 or y < 0 or x + w > screen.shape[1] or y + h > screen.shape[0]:
            return None
        threshold, max_error = definition.get('threshold', .90), definition.get('max_color_error', .09)
        if name in self.role_icon_markers:
            # List icons identify the role, not a click target: repeats are expected, and a background colour
            # must not reject the same symbol. The popup itself holds every role's icon, so only the list
            # outside it may name the current role.
            panel = tuple(self.config['filter_panel_bounds']) if self.find(screen, 'filter_panel') is not None else None
            if self.matcher is not None:
                asked = self.matcher.best(screen, template, mask, region, threshold, leave_out=panel)
                if asked is not CANNOT:
                    return asked
            return find_best(screen, template, mask, region, threshold, leave_out=panel)
        if self.matcher is not None:
            if name in self.portrait_markers:
                asked = self.matcher.portrait(screen, [look[0] for look in self.template_variants[name]], region, threshold, max_error)
            else:
                asked = self.matcher.unique(screen, template, mask, region, threshold, max_error)
            if asked is not CANNOT:
                return asked
        if name in self.portrait_markers:
            # Several owned copies of the requested hero are interchangeable: screen order keeps the target
            # from moving with small score changes.
            return find_portrait(screen, [look[0] for look in self.template_variants[name]], region, threshold, max_error)
        return find_unique(screen, template, mask, region, threshold, max_error)

    def find(self, screen, name, region=None):
        if name == 'start':
            legacy = self._find_template(screen, name, region)
            if legacy:
                return legacy
            if self._find_template(screen, 'entry_symbol'):
                return self._find_template(screen, 'start_frame')
            return None
        bounds = self._find_template(screen, name, region)
        if name != 'filter_panel' or bounds is None:
            return bounds
        # The border alone could belong to another dialog: the panel's element row must show at least three
        # distinct element symbols as an independent anchor.
        row = self.config['filter_element_row']
        seen = 0
        for element in ('fire', 'forest', 'light', 'dark'):
            if any(self._find_template(screen, element + suffix, row) is not None for suffix in ('_1', '_2')):
                seen += 1
        return bounds if seen >= 3 else None

    def hero_completed(self, screen, hero):
        # Each completed card carries a small class symbol at its lower right; its fixed slot separates it
        # from list icons and from unrecruited tickets.
        role = self.config['classes'][hero['class']]
        return self.find(screen, role['completed_icon']) is not None and self.class_button(screen, hero) is None

    @staticmethod
    def hero_selected(screen, portrait):
        """The gold outline on a card, independent of the hero's name and art: three separate edges, so a gold
        star or some artwork can never authorize a recruitment. The geometry is that of the 1280x720 reference."""
        x, y, w, _ = (int(value) for value in portrait)
        right = x + w + 8
        left = right - 300
        regions = ((left + 25, y - 16, right - 25, y + 2), (left + 25, y + 70, right - 25, y + 92), (left - 8, y + 8, left + 20, y + 65))
        for index, (x1, y1, x2, y2) in enumerate(regions):
            if x1 < 0 or y1 < 0 or x2 > screen.shape[1] or y2 > screen.shape[0]:
                return False
            gold = cv.in_range(cv.bgr2hsv(screen[y1:y2, x1:x2]), [10, 25, 150], [40, 255, 255])
            if (gold > 0).any(axis=0 if index < 2 else 1).mean() < .75:
                return False
        return True

    def completed(self, screen):
        return all(self.hero_completed(screen, hero) for hero in self.heroes)

    def class_button(self, screen, hero):
        """The recruit pill of a hero's class, at its fixed offset from the class anchor on the card."""
        role = self.config['classes'][hero['class']]
        anchor = self.find(screen, role['anchor'])
        if not anchor:
            return None
        x, y, w, h = anchor
        dx, dy, rw, rh = self.config['button_offset']
        return self.find(screen, 'recruit_card', (x + w // 2 + dx, y + h // 2 + dy, rw, rh))

    def header(self, screen, hero):
        return self.find(screen, self.config['classes'][hero['class']]['header'])

    def get_fallback_hero(self, hero):
        fallback_id = hero.get('fallback') or self.config['classes'][hero['class']].get('default_hero')
        if fallback_id and fallback_id in self.config['heroes'] and fallback_id != hero.get('id'):
            return dict(self.config['heroes'][fallback_id], id=fallback_id)
        return None

    def replace_hero(self, old_hero_id, new_hero):
        for index, hero in enumerate(self.heroes):
            if hero.get('id') == old_hero_id or hero.get('class') == new_hero.get('class'):
                self.heroes[index] = new_hero
                return True
        return False
