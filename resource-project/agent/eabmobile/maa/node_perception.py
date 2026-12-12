"""What EAB's NodeObserver reads on an exploration screen (src/chaos/node_observer.py), on the port's matching core.

The rules are EAB's: a screen is classified by the first of its recognitions that holds; every control is looked up
again where it is used, never taken from a remembered position; and a recognition that is not exactly one thing
is nothing (an ambiguous screen authorizes no input). Nothing here sends input.

Looking again is what made a reading slow (a map asks 160 searches, a battle 136, most of them the same
question about the same still pixels as the look before). A search reads the pixels of its region and nothing else,
so what it found is kept with a digest of those pixels: asked again about pixels that are the same, it answers
what it answered then (v0.2.15). A position is never remembered, only an answer to pixels that are shown again.

A region too big for that to happen often (a whole screen, where something is always moving) is not searched
again whole either: a search over it keeps the positions that scored at or above its threshold, and for a frame
that differs from the one it was made on in a small place, only the windows that could see the change are
computed again, the rest standing as it was. What such a reading answers is what a whole search answers.

On a phone even one whole search in NumPy is slow, so where there is a matcher (MaaFramework's own, native.py) a
search is asked of it first, and NumPy decides only what it cannot answer. What is answered is the same either way.
"""
import hashlib
import json
import re
from collections import OrderedDict
from contextlib import contextmanager
from pathlib import Path

import numpy as np

from ..exploration.errors import RecognitionPending
from . import cv
from .matching import candidates, color_error, matches, resized, sample_of, score_map, search, take_peaks
from .ocr import MaaOcr
from .noncombat import active_menu, menu_outline, menu_stack

DATA = Path(__file__).resolve().parent / 'data' / 'exploration_templates.npz'
NODE_LAYOUT = Path(__file__).resolve().parents[1] / 'exploration' / 'data' / 'node_layout.json'
RECRUIT_LAYOUT = Path(__file__).resolve().parents[1] / 'exploration' / 'data' / 'recruitment_layout.json'
GOLD = ([10, 25, 150], [40, 255, 255])  # the hue, saturation and value of a selected row's outline
KOREAN = 'ko'  # the OCR model folder that reads Korean (the one EAB reads everything with)
ROLES = ('knight', 'warrior', 'thief', 'soul_weaver', 'ranger', 'mage', 'all')
REMEMBERED_SEARCHES = 4096  # searches whose answers are kept, the least recently answered dropped first
REMEMBERED_SHOWINGS = 4     # answers kept per search, one for each of the last things its region showed
REVISED_AREA = 200_000      # a search over a region at least this big (pixels) that found nothing is revised, not made again
REVISED_SHARE = 0.1         # ... when the pixels that changed, with the template's reach around them, are this share of it at most
KEPT_FRAMES = 6             # the frames such answers were made on, kept to be compared with (about 16 MB)
TEMPLATE_DIGESTS = 512      # templates whose digest is kept (with the template itself, while it is): the common ones are few
KEPT_CANDIDATES = 1024      # a search keeps its candidates (where it scored at or above its threshold) up to this many

DETAIL_STATES = {
    'detail_battle': 'battle_detail',
    'rest_detail': 'rest_detail',
    'supply_detail': 'supply_detail',
    'elite_detail': 'elite_detail',
    'boss_detail': 'boss_detail',
    'event_detail': 'event_detail',
    'shop_detail': 'shop_detail',
}


def load_templates(data=DATA, prefix=''):
    """(BGR, mask or None) of every entry of the archive whose name starts with `prefix`, keyed by the rest."""
    with np.load(data) as archive:
        names = [name for name in archive.files if name.endswith('_bgr') and name.startswith(prefix)]
        return {name[len(prefix):-4]: (archive[name], archive[prefix + name[len(prefix):-4] + '_mask']
                                       if prefix + name[len(prefix):-4] + '_mask' in archive.files else None)
                for name in names}


def _peak(scores):
    """cv2.minMaxLoc's maximum: (score, x, y), the first of equals in reading order."""
    index = int(np.argmax(scores))
    y, x = divmod(index, scores.shape[1])
    return float(scores.flat[index]), x, y


def _fingerprint(pixels):
    """What pixels show, to a search: 128 bits of their digest (two regions with the same one are the same region).
    A region is a strided view of its frame, which the digest would read a pixel at a time: it is copied first."""
    return hashlib.blake2b(np.ascontiguousarray(pixels), digest_size=16).digest()


def _gold(screen, box):
    x1, y1, x2, y2 = box
    return cv.in_range(cv.bgr2hsv(screen[y1:y2, x1:x2]), *GOLD) > 0


MISS = object()   # a condition that does not name this screen


def _victory(n, s):
    """EAB: the victory screen, and the rank result that may be claimed on it before the battle counts as won."""
    if n.find(s, 'victory') and n.find(s, 'continue'):
        return 'battle_rank_complete' if n.find(s, 'battle_rank_complete') else 'victory'
    return MISS


def _event(n, s):
    """EAB: a known event, and its outcome page when the advance arrow alone is visible."""
    if n.known_event_candidates(s):
        return 'unknown_event_result' if n.find(s, 'event_advance') and not n.event_cards(s) else 'event'
    return MISS


class NodePerception:
    """EAB's NodeObserver. `ocr` is a reader with `line(image) -> (text, score) or None` (one line, recognition
    only) for the three numbers EAB reads; without one no number is read."""

    def __init__(self, data=DATA, layout=NODE_LAYOUT, recruit_layout=RECRUIT_LAYOUT, ocr=None, matcher=None, quick=False, hint=False):
        self.config = json.loads(Path(layout).read_text(encoding='utf-8'))
        self.templates = load_templates(data, 'n_')
        self.blocked = [(name, pair[0]) for name, pair in sorted(load_templates(data, 'blocked_').items())]
        self.class_templates = {name: pair[0] for name, pair in sorted(load_templates(data, 'class_').items())}
        self.outline = menu_outline()
        self.ocr = ocr
        self.matcher = matcher   # a NativeMatcher: every search is asked of it first (None: NumPy alone)
        self._quick = bool(quick)   # v0.2.18 (차원탐사v2; 차원탐사's since v0.2.21): the map's searches are asked of the matcher the quick way
        self._hinting = bool(hint)   # v0.2.20 (차원탐사v2; 차원탐사's since v0.2.21): the event markers are looked for last
        self._hint = None   # the kind the last classification named (None: none, or none named)
        self._asking_quick = False
        self._frame, self._found = None, {}  # the frame last read, and what each lookup found on it
        self.remembered = 0   # lookups answered from what their region showed before
        self._seen = OrderedDict()   # a search or a reading -> [(what its region showed, what it answered, the frame it was answered on), ...]
        self._digests = {}   # the digest of each region's pixels on the frame being read: a region is digested once a frame
        self._kept = OrderedDict()   # the last frames a big region's answer was made on (by identity), to revise against
        self._changes = {}   # on the frame being read: where each kept frame differs from it, per region
        self._scaled_pairs = {}   # a marker at each scale EAB searches it, made once: (name, scale) -> (BGR, mask)
        self._scaled_pixels = {}   # a template's pixels at a scale, made once: (name, scale) -> BGR
        self._template_digests = OrderedDict()   # a template's digest by its array, for as long as it is remembered
        self.hero_to_class = {
            'rhianna': 'thief', 'rhianna_luciella': 'thief', 'rose': 'knight', 'shadow_rose': 'knight',
            'adin': 'thief', 'savior_adin': 'thief', 'wukong': 'warrior', 'destina': 'soul_weaver',
            'lisette': 'soul_weaver', 'jenua': 'thief',
        }
        path = Path(recruit_layout)
        if path.is_file():
            try:
                for hero_id, info in json.loads(path.read_text(encoding='utf-8')).get('heroes', {}).items():
                    if 'class' in info:
                        self.hero_to_class[hero_id] = info['class']
            except ValueError:
                pass

    # ---- reading the screen ---------------------------------------------------------------------------------
    def validate_screen(self, screen):
        if screen is None or screen.shape[:2] != (720, 1280):
            raise RuntimeError('새 1280×720 화면을 읽지 못했습니다.')

    def bind(self, recognize, recognize_ocr=None) -> None:
        """Each CustomAction call gets a new context: the OCR reader follows it, and so does the matcher when there is
        one (it asks the framework in the host app through `recognize`)."""
        self.ocr = MaaOcr(recognize_ocr)
        if self.matcher is not None:
            self.matcher.bind(recognize)

    def _reading(self, screen):
        """A new frame is being read: what the last one showed is not what this one shows (until its pixels say so)."""
        if screen is not self._frame:
            self._frame, self._found, self._digests, self._changes = screen, {}, {}, {}

    def _shown(self, screen, region):
        """The digest of a region's pixels on the frame being read; a region is digested once a frame."""
        region = tuple(int(value) for value in region)
        shown = self._digests.get(region)
        if shown is None:
            shown = self._digests[region] = _fingerprint(screen[region[1]:region[1] + region[3], region[0]:region[0] + region[2]])
        return shown

    def _answer(self, key, shown, search, revise=None, frame=None):
        """`search()`, or what it answered the last time it was asked about pixels showing the same (`shown`). Kept
        for the last few things were shown (a region that blinks between two states is answered both ways); of all the
        searches, the least recently answered are dropped first. The answer is returned as it is kept.

        `revise(old)`, for a search over a big region: the answer for a frame that is not the same but differs from
        a kept one (`old`) in a small place, or None. Such an answer remembers the `frame` it was made on."""
        shown_before = self._seen.get(key, [])
        found = next((answer for answer in shown_before if answer[0] == shown), None)
        if found is None and revise is not None:
            for old in shown_before:   # what the region showed last is tried first
                new = revise(old)
                if new is not None:
                    found = (shown, new)
                    break
        if found is None:
            found = (shown, search())
        else:
            self.remembered += 1
        if frame is not None:
            found = (shown, found[1], frame)
            self._keep(frame)
        self._seen[key] = [found] + [answer for answer in shown_before if answer[0] != shown][:REMEMBERED_SHOWINGS - 1]
        self._seen.move_to_end(key)
        while len(self._seen) > REMEMBERED_SEARCHES:
            self._seen.popitem(last=False)
        return found[1]

    def _keep(self, frame):
        """One of the frames a big region's answers were made on: the oldest is let go, and with it every answer's hold
        on it."""
        self._kept[id(frame)] = frame
        self._kept.move_to_end(id(frame))
        while len(self._kept) > KEPT_FRAMES:
            _, old = self._kept.popitem(last=False)
            for key, answers in self._seen.items():
                if any(len(answer) > 2 and answer[2] is old for answer in answers):
                    self._seen[key] = [answer[:2] if len(answer) > 2 and answer[2] is old else answer for answer in answers]

    def _changed(self, frame, screen, region):
        """Where `frame` and `screen` differ inside `region`, as (x0, y0, x1, y1) on the screen; None when they do not."""
        key = (id(frame), region)
        if key not in self._changes:
            x, y, w, h = region
            differ = np.any(frame[y:y + h, x:x + w] != screen[y:y + h, x:x + w], axis=2)
            rows, cols = np.flatnonzero(differ.any(axis=1)), np.flatnonzero(differ.any(axis=0))
            self._changes[key] = (x + int(cols[0]), y + int(rows[0]), x + int(cols[-1]) + 1, y + int(rows[-1]) + 1) if len(rows) else None
        return self._changes[key]

    def _reviser(self, screen, template, mask, region, threshold, max_error):
        """For a search over the big `region`, made on a kept frame: its answer for a `screen` that differs from that
        frame in a small place. A window that does not touch what changed shows what it showed, so outside the windows
        around the change the map is what it was and its candidates stand as they were kept; the windows around the
        change are computed again. The peaks are taken from both together as the whole search takes them, and the
        answer is the whole search's. More change than that is None, and the search is made whole."""
        x, y, w, h = region
        th, tw = template.shape[:2]
        def revise(old):
            if len(old) < 3:
                return None   # the frame it was answered on is not kept any more
            kept = old[1][1]
            if len(kept) > KEPT_CANDIDATES:
                return None
            box = self._changed(old[2], screen, region)
            if box is None:
                return None
            x0, y0 = max(x, box[0] - tw + 1), max(y, box[1] - th + 1)
            x1, y1 = min(x + w, box[2] + tw - 1), min(y + h, box[3] + th - 1)
            if (x1 - x0) * (y1 - y0) > REVISED_SHARE * w * h:
                return None
            outside = [(score, cx, cy) for score, cx, cy in kept
                       if not (cx < box[2] and cx + tw > box[0] and cy < box[3] and cy + th > box[1])]
            inside = [(score, x0 + mx, y0 + my) for score, mx, my in candidates(score_map(screen[y0:y1, x0:x1], template, mask), threshold)]
            kept = sorted(outside + inside, key=lambda place: (-place[0], place[2], place[1]))
            found = []
            for _, mx, my in take_peaks(kept, tw, th):
                if color_error(screen[my:my + th, mx:mx + tw], template, mask) <= max_error:
                    found.append((mx, my, tw, th))
            return found, kept
        return revise

    def _digest_of(self, template):
        """A template's digest, made once for as long as the template is the array it is."""
        made = self._template_digests.get(id(template))
        if made is None or made[0] is not template:
            made = self._template_digests[id(template)] = (template, _fingerprint(template.tobytes()))
            while len(self._template_digests) > TEMPLATE_DIGESTS:
                self._template_digests.popitem(last=False)
        return made[1]

    @contextmanager
    def _quickly(self):
        """Within it, the searches are asked the quick way when the observer was made for the exploration script: the
        node markers and the forbidden items on a map or a loot screen, and only they (the module docstring of
        maa/native.py says what the quick way assumes)."""
        previous, self._asking_quick = self._asking_quick, self._quick   # one may lie inside another: the candidates inside the choice
        try:
            yield
        finally:
            self._asking_quick = previous

    def _matches(self, screen, pair, region, threshold=.9, max_error=.055):
        """The search, or what the same search found on a region that showed the same pixels (or nearly: see _reviser).
        Kept per template, mask, region, threshold and colour error; a search that cannot hold its template is
        nothing and is not kept."""
        template, mask = pair
        if sample_of(screen, template, region) is None:
            return matches(screen, template, mask, region, threshold, max_error)
        self._reading(screen)
        region = tuple(int(value) for value in region)
        quick = self._asking_quick and self.matcher is not None
        key = ('search', self._digest_of(template), None if mask is None else self._digest_of(mask), region, threshold, max_error, quick)
        shown = self._shown(screen, region)
        big = self.matcher is None and region[2] * region[3] >= REVISED_AREA   # with a matcher a big region is cheap to ask again
        def whole():
            if self.matcher is not None:
                asked = self.matcher.search(screen, template, mask, region, threshold, max_error, quick)
                if asked is not None:
                    return list(asked)
            if not big:
                return list(matches(screen, template, mask, region, threshold, max_error))
            return tuple(search(screen, template, mask, region, threshold, max_error))   # the boxes, and the candidates
        value = self._answer(key, shown, whole, self._reviser(screen, template, mask, region, threshold, max_error) if big else None,
                             screen if big else None)
        return list(value[0] if big else value)

    def _read(self, screen, what, region, reader):
        """What `reader(sample)` reads in a region, which is not a template search (contours, a correlation at
        another scale), or what it read the last time the region showed the same pixels: `reader` sees the sample and
        nothing else. A list or a dict comes back as the caller's own."""
        self._reading(screen)
        region = tuple(int(value) for value in region)
        x, y, w, h = region
        value = self._answer(('read', what, region), self._shown(screen, region), lambda: reader(screen[y:y + h, x:x + w]))
        return dict(value) if isinstance(value, dict) else list(value) if isinstance(value, list) else value

    def all(self, screen, name, region=None):
        """Every place the marker `name` is found in its region (or `region`), each as (x, y, w, h).

        The bot asks about one frame many times (one classification asks hundreds of times, a third of them
        distinct), so what a lookup found is remembered for as long as the same frame is read; a frame must not
        be changed while it is. The list returned is the caller's own."""
        key = (name, tuple(region) if region is not None else None)
        self._reading(screen)
        found = self._found.get(key)
        if found is None:
            definition = self.config['markers'][name]
            found = self._matches(screen, self.templates[name], region or definition.get('region', [0, 0, 1280, 720]),
                                  definition['threshold'], definition['max_color_error'])
            self._found[key] = found
        return list(found)

    def find(self, screen, name, region=None):
        """The one place of `name` that authorizes an input, or None."""
        if region is None:
            if name in ('story_confirm', 'story_cancel'):
                return (self.recruit_skip_buttons(screen) or {}).get('confirm' if name == 'story_confirm' else 'cancel')
            if name == 'battle_start':
                # EAB v1.7.9 (its issue 33). The screen was known by the party-order icon between these two, which
                # dims with the imprint layout (three of its four diamonds) and so left a battle that could not be
                # started; the manage-team and CP icons are the same whatever the party, and carry no lettering.
                if self.find(screen, 'setup_manage_symbol') and self.find(screen, 'setup_cp_symbol'):
                    return self.find(screen, 'action_frame')
                return None
            if name == 'skip':
                # The arrow alone occurs on other screens: require the static neighbouring history icon.
                arrows, history = self.all(screen, 'skip'), self.all(screen, 'story_history')
                if len(arrows) == len(history) == 1:
                    ax, ay, _, _ = arrows[0]
                    hx, hy, _, _ = history[0]
                    if 175 <= ax - hx <= 210 and abs(ay - hy) <= 12:
                        return arrows[0]
                return None
            if name in ('rank_result_before_icon', 'rank_result_after_icon'):
                return (self.rank_result_controls(screen) or {}).get(name)
            if name in ('event_rank_reward_button', 'event_reward_continue'):
                return (self.rank_reward_controls(screen) or {}).get(name)
            if name == 'defeat':
                # Both upper crest patches exclude the localized result label; one purple decoration
                # does not establish a defeat.
                crest, ornaments = self.all(screen, name), self.all(screen, 'defeat_ornament')
                if len(crest) != 1 or len(ornaments) != 1:
                    return None
                x, y, _, _ = crest[0]
                ox, oy, _, _ = ornaments[0]
                return crest[0] if abs(ox - x + 72) <= 4 and abs(oy - y - 98) <= 4 else None
            if name == 'expedition_summary':
                return (self.summary_controls(screen) or {}).get(name)
            if name == 'loot_button':
                # A shared purple frame alone never authorizes claiming loot: the three-card scene and
                # a single selected card are needed, and the active frame must beat the dim one in place.
                if len(self.all(screen, 'loot_reroll')) != 3 or self.selected_loot(screen) is None:
                    return None
                found = self.all(screen, name)
                if len(found) != 1:
                    return None
                x, y, w, h = found[0]
                sample = screen[y:y + h, x:x + w]
                active = score_map(sample, *self.templates[name])[0, 0]
                dim = score_map(sample, *self.templates['loot_button_dim'])[0, 0]
                return found[0] if active - dim >= .02 else None
            if name in ('loot_reward', 'reward_hero', 'battle_rank_reward'):
                return self.battle_reward_controls(screen).get(name)
            if name == 'battle_unresolved_reward':
                if not self.all(screen, 'victory'):
                    return None
                known = list(self.battle_reward_controls(screen).values())
                return next((b for b in self.all(screen, 'battle_reward_button') if b not in known), None)
            if name == 'battle_warning_cancel':
                return self.battle_unclaimed_cancel(screen)
            if name.startswith('ticket_class_') and name in self.templates:
                return self._ticket_icon(screen, name)
            if name in ('recruit_reward_title', 'recruit_continue'):
                return (self.recruit_reward_controls(screen) or {}).get(name)
            if name in ('rest_option_2', 'rest_option_3', 'rest_option_4', 'supply_menu_first'):
                return self._menu_option_bounds(screen, name)
            if name in ('supply_loot', 'supply_done'):
                return (self.supply_controls(screen) or {}).get(name)
            if name in ('detail_rest', 'rest_done'):
                return (self.rest_controls(screen) or {}).get(name)
            if name == 'leave':
                controls = self.rest_controls(screen) or self.supply_controls(screen)
                if controls:
                    return controls['leave']
            if name == 'rank_title':
                return tuple(self.config['markers'][name]['crop']) if self.is_rank_menu(screen) else None
            if name == 'rank_button':
                if self.is_rank_menu(screen) and sum(self._rank_row_selected(screen, i) for i in range(4)) == 1:
                    found = self.all(screen, name)
                    return found[0] if len(found) == 1 else None
                return None
        if name == 'battle_rank_complete':
            # A completed battle reward carries its class icon at the card's lower right: the victory
            # heading and the active continue control are needed too.
            if not self.find(screen, 'victory') or not self.find(screen, 'continue'):
                return None
            for role in ('knight', 'warrior', 'soul_weaver', 'thief'):
                bounds = self.find(screen, 'battle_rank_complete_' + role)
                if bounds:
                    return bounds
            return None
        if name in ('levelup', 'level_close') and region is None:
            controls = self.levelup_controls(screen)
            return controls.get(name) if controls else None
        if name == 'rank_close':
            return tuple(self.config['rank_result_close_bounds']) if self.is_rank_result(screen) else None
        if name in self.config['markers']:
            found = self.all(screen, name, region)
            if len(found) == 1:
                return found[0]
            if not found and region is None:
                if name == 'exploration_entry' and self.find(screen, 'entry_symbol'):
                    return self.find(screen, 'entry_action')
                if name == 'enter_node' and self.detail_state(screen):
                    return self.find(screen, 'action_frame')
                if name == 'continue' and self.find(screen, 'victory'):
                    return self.find(screen, 'continue_frame')
        target_class = self.hero_to_class.get(name, name)
        if target_class in self.class_templates and self.is_rank_menu(screen):
            scan = self.scan_rank_menu_heroes(screen)
            if target_class in scan:
                return scan[target_class]['bounds']
        return None

    def classify(self, screen):
        """The kind of screen, the first of EAB's conditions that holds; None for a screen that is none of them, or
        one EAB leaves unnamed on purpose. With the hint (v0.2.20; 차원탐사's since v0.2.21), when the kind named last is
        one EAB looks for after the event markers (a battle setup, a node pane, the map, a battle), the markers are
        looked for last: the screen, read again or changed to another of those, is named without the several dozen
        event markers. The answer is EAB's unless the screen is both a known event and one of those kinds."""
        conditions = self.CONDITIONS
        hint = self._hint if self._hinting else None
        if hint is not None and hint in self._after_events():
            conditions = self._events_last()
        for _, holds in conditions:
            got = holds(self, screen)
            if got is not MISS:
                self._hint = got
                return got
        self._hint = None
        return None

    # EAB's conditions in EAB's order: what each names when it holds, MISS when it does not. EAB looks for the event
    # markers before the battle setup, the node panes, the map and the battle, refuting every one of the markers on
    # those screens; the conditions are a table so that the exploration's observer can look for the event markers
    # last (the hint).
    CONDITIONS = (
        ('battle_unclaimed_reward', lambda n, s: 'battle_unclaimed_reward' if n.battle_unclaimed_cancel(s) else MISS),
        ('shop_purchase_confirm', lambda n, s: 'shop_purchase_confirm' if n.find(s, 'shop_purchase_dialog') else MISS),
        ('defeat', lambda n, s: 'defeat' if n.find(s, 'defeat') else MISS),
        ('expedition_summary', lambda n, s: 'expedition_summary' if n.find(s, 'expedition_summary') and n.find(s, 'summary_close') else MISS),
        ('exploration_entry', lambda n, s: 'exploration_entry' if n.find(s, 'exploration_entry') else MISS),
        ('unclaimed_reward', lambda n, s: 'unclaimed_reward' if n.find(s, 'unclaimed_dialog') else MISS),
        ('rank_reward', lambda n, s: 'rank_reward' if n.rank_reward_controls(s) else MISS),
        ('recruit_reward', lambda n, s: 'recruit_reward' if n.recruit_reward_controls(s) else MISS),
        ('event_warning', lambda n, s: 'event_warning' if n.event_warning_controls(s) else MISS),
        # A partially visible modal still blocks the background screen.
        ('event_warning', lambda n, s: 'event_warning' if n.all(s, 'story_confirm') or n.all(s, 'story_cancel') else MISS),
        ('levelup', lambda n, s: 'levelup' if n.levelup_controls(s) else MISS),
        ('rank_result', lambda n, s: 'rank_result' if n.is_rank_result(s) else MISS),
        # Rank and loot results share the close icon: partial rank geometry must not authorize a loot close.
        (None, lambda n, s: None if n.find(s, 'rank_result_arrow') else MISS),
        ('event_loot_popup', lambda n, s: 'event_loot_popup' if n.find(s, 'event_loot_close') else MISS),
        ('event_loot_consume', lambda n, s: 'event_loot_consume' if n.is_loot_consume(s) else MISS),
        ('loot', lambda n, s: 'loot' if len(n.all(s, 'loot_reroll')) == 3 and (n.find(s, 'loot_button') or n.find(s, 'loot_button_dim')) else MISS),
        ('victory', _victory),
        ('shop', lambda n, s: 'shop' if n.find(s, 'shop_frame') and n.find(s, 'shop_exit') else MISS),
        ('rest', lambda n, s: 'rest' if n.rest_controls(s) else MISS),
        ('supply', lambda n, s: 'supply' if n.supply_controls(s) else MISS),
        ('rank_menu', lambda n, s: 'rank_menu' if n.find(s, 'rank_title') else MISS),
        ('story', lambda n, s: 'story' if n.find(s, 'skip') else MISS),
        ('event_result', lambda n, s: 'event_result' if n.event_result_marker(s) and n.find(s, 'event_advance') and not n.event_cards(s) else MISS),
        # Event headings and backgrounds can survive on the outcome page: only a visible advance arrow
        # with no choice cards authorizes continuing.
        ('event', _event),
        ('battle_setup', lambda n, s: 'battle_setup' if n.find(s, 'battle_start') else MISS),
        ('node_detail', lambda n, s: (n.detail_state(s) or 'node_detail') if n.find(s, 'enter_node') else MISS),
        (None, lambda n, s: None if n.detail_state(s) else MISS),
        # An unrecognized detail pane can keep the map footer and its arrows: no node may be chosen while
        # that pane's action is visible.
        (None, lambda n, s: None if n.find(s, 'action_frame') and n.find(s, 'map_footer') else MISS),
        ('map', lambda n, s: 'map' if n.find(s, 'map_footer') and n.arrows(s) else MISS),
        ('battle', lambda n, s: 'battle' if n.find(s, 'battle_ui') else MISS),
    )

    @classmethod
    def _after_events(cls):
        """The kinds EAB looks for after the event markers."""
        cached = cls.__dict__.get('_kinds_after_events')
        if cached is None:
            last = max(i for i, (name, _) in enumerate(cls.CONDITIONS) if name == 'event')
            cached = cls._kinds_after_events = frozenset([name for name, _ in cls.CONDITIONS[last + 1:] if name is not None] + list(DETAIL_STATES.values()))
        return cached

    @classmethod
    def _events_last(cls):
        """The conditions with the event markers looked for last (the hint names a kind EAB looks for after them)."""
        first = next(i for i, (name, _) in enumerate(cls.CONDITIONS) if name == 'event')
        return cls.CONDITIONS[:first] + cls.CONDITIONS[first + 1:] + cls.CONDITIONS[first:first + 1]

    # ---- rest and supply menus --------------------------------------------------------------------------------
    def rest_controls(self, screen):
        controls = {}
        # Both patches avoid the flag, fire, characters and menu captions.
        for name in ('rest_static_left', 'rest_static_roof'):
            if not self.all(screen, name):
                return None
        active = self.all(screen, 'detail_rest')
        if not active and not self.all(screen, 'rest_option_disabled'):
            return None
        if not all(self._menu_option_bounds(screen, 'rest_option_' + str(i)) for i in (2, 3, 4)):
            return None
        leave = self.all(screen, 'action_frame')
        if len(leave) != 1:
            return None
        done = self.all(screen, 'rest_done')
        return dict(leave=leave[0], detail_rest=active[0] if len(active) == 1 and not done else None,
                    rest_done=done[0] if len(done) == 1 else None)

    def noncombat_kind(self, screen):
        """The one node identity a screen shows when the entry history is unavailable; None if ambiguous.
        A generic dialog must not expose the node underneath it."""
        if self.recruit_skip_buttons(screen):
            return None
        kinds = []
        if all(self.all(screen, name) for name in ('rest_static_left', 'rest_static_roof')):
            kinds.append('rest')
        if any(self.all(screen, 'supply_chest_' + state) for state in ('open', 'closed')):
            kinds.append('supply')
        if all(self.all(screen, name) for name in ('shop_frame', 'shop_display_base')):
            kinds.append('shop')
        if self.all(screen, 'event_card_left') and self.all(screen, 'event_card_right'):
            kinds.append('event')
        return kinds[0] if len(kinds) == 1 else None

    def noncombat_controls(self, screen, node_kind):
        """A verified node identity and the scene symbols now on screen, together: the controls at the positions
        the screen shows now. The history alone never permits a click, and these never override a popup."""
        if node_kind not in ('rest', 'supply', 'shop', 'event'):
            return None
        symbols = []
        if node_kind == 'rest':
            for name in ('rest_static_left', 'rest_static_roof'):
                if not self.all(screen, name):
                    return None
                symbols.append(name)
            names = ['detail_rest', 'rest_option_2', 'rest_option_3', 'rest_option_4']
        elif node_kind == 'supply':
            symbols = [name for name in ('supply_chest_closed', 'supply_chest_open') if self.all(screen, name)]
            if not symbols:
                return None
            names = ['supply_menu_first', 'supply_loot']
        elif node_kind == 'shop':
            # Static display brackets avoid the vendor's animation and dialogue.
            if not self.all(screen, 'shop_display_base') or not self.all(screen, 'shop_frame'):
                return None
            leave = self.all(screen, 'action_frame')
            if len(leave) != 1:
                return None
            return dict(state='shop', symbols=['shop_display_base', 'shop_frame'], controls={'shop_exit': leave[0]})
        else:
            # Event art differs for each encounter: the paired corner ornaments of the choice panels identify
            # the generic scene even for unregistered art.
            cards = self.event_cards(screen)
            if not cards or not self.all(screen, 'event_card_left') or not self.all(screen, 'event_card_right'):
                return None
            known = self.known_event_candidates(screen)
            return dict(state='event' if known else 'unknown_event', symbols=known or ['event_card_left', 'event_card_right'],
                        controls={'event_cards': cards})
        rows = [self.config['markers'][name]['region'] for name in names]
        menus = menu_stack(screen, rows, self.outline)
        leave = self.all(screen, 'action_frame')
        if not menus or len(leave) != 1:
            return None
        controls = {'leave': leave[0]}
        done_name = 'rest_done' if node_kind == 'rest' else 'supply_done'
        action_name = 'detail_rest' if node_kind == 'rest' else 'supply_loot'
        index = 0 if node_kind == 'rest' else 1
        done = self.all(screen, done_name, menus[index])
        if len(done) > 1:
            return None
        controls['leave'] = leave[0] if done else None
        controls[done_name] = done[0] if done else None
        inactive = 'rest_option_disabled' if node_kind == 'rest' else 'supply_option_disabled'
        enabled = active_menu(screen, menus[index], self.templates[action_name], self.templates[inactive])
        controls[action_name] = menus[index] if enabled and not done else None
        return dict(state=node_kind, symbols=symbols, menus=menus, exit_bounds=leave[0], controls=controls)

    def _menu_option_bounds(self, screen, name):
        # Unselected choices can be active or disabled independently: only their text-free geometry
        # contributes to the scene's identification.
        definition = self.config['markers'][name]
        x, y, w, h = definition['region']
        templates = [self.templates[name], self.templates['detail_rest']]
        if name == 'supply_menu_first':
            templates.append(self.templates['supply_first_disabled'])
            templates.append(self.templates['supply_menu_first_variant'])
        if name == 'rest_option_4':
            templates.append(self.templates['rest_option_4_active'])
        def shown(sample):
            for template in templates:
                if float(score_map(sample, template[0], template[1], shape_only=True)[0, 0]) >= definition['threshold']:
                    return (x, y, w, h)
            return None
        return self._read(screen, ('option', name), (x, y, w, h), shown)

    def supply_controls(self, screen):
        # The lower chest body remains visible with the lid open or closed.
        if not any(self.all(screen, 'supply_chest_' + state) for state in ('closed', 'open')):
            return None
        if not self._menu_option_bounds(screen, 'supply_menu_first'):
            return None
        active = self.all(screen, 'supply_loot') or self.all(screen, 'supply_loot_variant')
        if not active and not self.all(screen, 'supply_option_disabled'):
            return None
        leave = self.all(screen, 'action_frame')
        if len(leave) != 1:
            return None
        done = self.all(screen, 'supply_done')
        return dict(leave=leave[0], supply_loot=active[0] if len(active) == 1 and not done else None,
                    supply_done=done[0] if len(done) == 1 else None)

    def _scaled(self, name, scale):
        """A template at another scale, as EAB searches it (cv2.resize). A resized mask stays binary: every
        value OpenCV's masked matching takes is a kept pixel."""
        made = self._scaled_pairs.get((name, scale))
        if made is None:
            bgr, mask = self.templates[name]
            made = (bgr, mask) if scale == 1 else (resized(bgr, scale),
                                                 (resized(mask.astype(np.uint8) * 255, scale) > 0) if mask is not None else None)
            self._scaled_pairs[(name, scale)] = made
        return made

    def _resized(self, name, scale):
        """A template's pixels at a scale EAB searches it at, made once."""
        made = self._scaled_pixels.get((name, scale))
        if made is None:
            made = self._scaled_pixels[(name, scale)] = resized(self.templates[name][0], scale)
        return made

    def _ticket_icon(self, screen, name, region=None):
        definition = self.config['markers'][name]
        x, y, w, h = region or definition['region']
        def shown(sample):
            best = None
            for scale in definition['match_scales']:
                template = self._resized(name, scale)
                th, tw = template.shape[:2]
                if th > h or tw > w:
                    continue
                score, mx, my = _peak(score_map(sample, template, shape_only=True))
                if score >= definition['threshold'] and (best is None or score > best[0]):
                    best = score, (x + mx, y + my, tw, th)
            return best[1] if best else None
        return self._read(screen, ('ticket', name), (x, y, w, h), shown)

    # ---- rewards and dialogs --------------------------------------------------------------------------------
    def battle_reward_controls(self, screen):
        """Pair each small reward icon with its own active, text-masked pill."""
        if not self.all(screen, 'victory'):
            return {}
        pairs = []
        for button in self.all(screen, 'battle_reward_button'):
            x, y, w, h = button
            center = x + w / 2
            icon_region = (int(center - 55), 205, 110, 95)
            icons = []
            for name, marker in (('loot_reward', 'battle_loot_icon'), ('battle_rank_reward', 'battle_rank_icon')):
                icons.extend((name, bounds) for bounds in self.all(screen, marker, icon_region))
            for role in ROLES:
                bounds = self._ticket_icon(screen, 'ticket_class_' + role, icon_region)
                if bounds:
                    icons.append(('reward_hero', bounds))
            if len(icons) != 1:
                continue
            name, icon = icons[0]
            ix, iy, iw, ih = icon
            if abs(ix + iw / 2 - center) <= 24 and 180 <= y - iy - ih <= 280:
                pairs.append((name, icon, button))
        controls = {}
        for name, icon, button in pairs:
            # An ambiguous icon or type must not silently overwrite another card.
            if sum(other_name == name for other_name, _, _ in pairs) != 1:
                continue
            if sum(other_icon == icon for _, other_icon, _ in pairs) != 1:
                continue
            controls[name] = button
        return controls

    def battle_unclaimed_cancel(self, screen):
        buttons = self.recruit_skip_buttons(screen)
        if not buttons:
            return None
        # The dimmed VICTORY heading establishes the battle context: a generic warning is never approved,
        # it is cancelled and the remaining reward cards are scanned again.
        x, y, w, h = self.config['markers']['victory']['region']
        scores = score_map(screen[y:y + h, x:x + w], *self.templates['victory'], shape_only=True)
        return buttons['cancel'] if _peak(scores)[0] >= .9 else None

    def rank_reward_controls(self, screen):
        """Verify the rank emblem and its card before exposing the text-masked buttons."""
        controls = {}
        for name in ('event_rank_reward_icon', 'recruit_card_frame', 'event_reward_continue'):
            found = self.all(screen, name)
            if len(found) != 1:
                return None
            controls[name] = found[0]
        ix, iy, iw, ih = controls['event_rank_reward_icon']
        cx, cy, cw, ch = controls['recruit_card_frame']
        bx, by, bw, bh = controls['event_reward_continue']
        if not (cx < ix and ix + iw < cx + cw and cy < iy and iy + ih < cy + ch
                and abs(cx + cw / 2 - bx - bw / 2) <= 8 and 65 <= by - cy - ch <= 85):
            return None
        buttons = self.all(screen, 'event_rank_reward_button')
        if len(buttons) == 1:
            x, y, w, h = buttons[0]
            if cx < x and x + w < cx + cw and iy + ih < y and y + h < cy + ch:
                controls['event_rank_reward_button'] = buttons[0]
        return controls

    def recruit_reward_controls(self, screen):
        controls = {}
        for name in ('recruit_card_frame', 'recruit_reward_title', 'recruit_continue'):
            found = self.all(screen, name)
            if len(found) != 1:
                return None
            controls[name] = found[0]
        roles = [role for role in ROLES if self._ticket_icon(screen, 'ticket_class_' + role)]
        if len(roles) > 1:
            return None
        if not roles and not self.all(screen, 'recruit_title_legacy'):
            return None
        controls['role'] = roles[0] if roles else 'legacy'
        return controls

    def recruit_skip_buttons(self, screen, region=None):
        # The frames alone never authorize Confirm: the caller must establish the context.
        confirm, cancel = self.all(screen, 'recruit_skip_confirm_frame', region), self.all(screen, 'recruit_skip_cancel_frame', region)
        if len(confirm) == len(cancel) == 1:
            cx, cy, cw, ch = confirm[0]
            bx, by, bw, bh = cancel[0]
            if abs((cx + cw / 2) - (bx + bw / 2) - 215) <= 4 and abs(cy - by) <= 3:
                return dict(confirm=confirm[0], cancel=cancel[0])
        return None

    def event_choice_warning_controls(self, screen):
        """The textless pair; usable only right after a general event choice."""
        return self.recruit_skip_buttons(screen, [375, 320, 550, 325])

    def event_warning_controls(self, screen):
        """Full-width modal borders with a paired, text-masked button row. This only identifies a warning to be
        cancelled, never permission to confirm it; the title, the body and the buttons' height may vary."""
        buttons = self.event_choice_warning_controls(screen)
        if not buttons:
            return None
        _, y, _, h = buttons['cancel']
        edges = cv.canny(cv.bgr2gray(screen[100:650]), 10, 30)
        coverage = (edges[:, 30:1250] > 0).mean(axis=1)
        rows = np.flatnonzero(coverage >= .8) + 100
        top = rows[(rows >= 100) & (rows <= y - 80)]
        bottom = rows[(rows >= y + h + 5) & (rows <= y + h + 65)]
        if not len(top) or not len(bottom):
            return None
        top, bottom = int(top[-1]), int(bottom[0])
        if not 220 <= bottom - top <= 500:
            return None
        return dict(buttons, panel=(0, top, 1280, bottom - top + 1))

    def levelup_controls(self, screen):
        """Pair the text-masked circular ornament with a moving down arrow."""
        definition = self.config['markers']['level_frame']
        x, y, w, h = definition['region']
        for scale in (1., .95, 1.05, .9, 1.1):
            frame = self._scaled('level_frame', scale)
            fh, fw = frame[0].shape[:2]
            region = [int(x + w / 2 - fw / 2), int(y + h / 2 - fh / 2), fw, fh]
            frames = self._matches(screen, frame, region, definition['threshold'], definition['max_color_error'])
            if len(frames) != 1:
                continue
            arrow = self._scaled('level_close', scale)
            control = self.config['markers']['level_close']
            arrows = self._matches(screen, arrow, control['region'], control['threshold'], control['max_color_error'])
            if len(arrows) == 1:
                return {'levelup': frames[0], 'level_close_arrow': arrows[0], 'level_close': tuple(self.config['levelup_close_bounds'])}
        return None

    def summary_controls(self, screen):
        """The statistics icon row and the close symbol, never the title."""
        controls = {}
        for name in ('expedition_summary', 'summary_nodes_icon', 'summary_fragments_icon', 'summary_loot_icon', 'summary_close'):
            found = self.all(screen, name)
            if len(found) != 1:
                return None
            controls[name] = found[0]
        return controls

    # ---- rank menus and results ------------------------------------------------------------------------------
    def _rank_menu_rows(self, screen):
        return self._read(screen, 'rank rows', (350, 75, 60, 395), self._rank_rows_shown)

    def _rank_rows_shown(self, sample):
        """The class icon of each of the four rows of a rank menu, by the icon strip at x 350..410 (rows 75, 180,
        285, 390 of the screen)."""
        results = {}
        if not self.class_templates:
            return results
        for row_index, y_start in enumerate((0, 105, 210, 315)):
            search_area = sample[y_start:y_start + 80]
            best_class, best_score, best_loc = None, 0, None
            for name, template in self.class_templates.items():
                score, mx, my = _peak(score_map(search_area, template))
                if score > best_score:
                    best_score, best_class, best_loc = score, name, (350 + mx, 75 + y_start + my)
            if best_class and best_score >= 0.80:
                if best_class in results:
                    return {}
                results[best_class] = dict(row=row_index, origin=best_loc, score=best_score)
        return results

    def scan_rank_menu_heroes(self, screen):
        results = {}
        for best_class, info in self._rank_menu_rows(screen).items():
            cx, cy = info['origin']
            digit = self.read_rank_digit(screen[cy + 35:cy + 61, max(0, cx + 13):cx + 30])
            if digit is None:
                digit = self.read_rank_digit(screen[cy + 35:cy + 61, max(0, cx - 1):cx + 35], allow_max=True)
            results[best_class] = {'row': info['row'], 'class': best_class, 'score': info['score'],
                                   'rank': digit, 'bounds': (397, cy, 140, 27)}
        return results

    def is_rank_menu(self, screen):
        # Geometry, the exploration footer and the party's distinct class icons; no OCR. A departure can
        # leave fewer than four heroes in the party.
        return bool(self.all(screen, 'rank_title') and self.all(screen, 'map_footer') and self._rank_menu_rows(screen))

    @staticmethod
    def _gold_covers(screen, box, along):
        """Whether at least 75% of the box's columns ('columns') or rows ('rows') (x, y, w, h) carry gold."""
        x, y, w, h = box
        gold = _gold(screen, (x, y, x + w, y + h))
        return (gold.any(axis=0 if along == 'columns' else 1).mean() >= .75)

    @classmethod
    def _rank_row_selected(cls, screen, row):
        y = 80 + 105 * row
        for index, (x1, y1, x2, y2) in enumerate(((365, y - 2, 630, y + 12), (365, y + 78, 630, y + 94), (337, y + 15, 359, y + 75))):
            # The top and bottom edges are read column by column, the left edge row by row.
            if (_gold(screen, (x1, y1, x2, y2)).any(axis=0 if index < 2 else 1).mean() < .75):
                return False
        return True

    def rank_hero_selected(self, screen, hero):
        role = self.hero_to_class.get(hero, hero)
        info = self._rank_menu_rows(screen).get(role)
        return bool(info and self._rank_row_selected(screen, info['row']))

    def detail_state(self, screen):
        """Exactly one kind of icon in the right-hand detail header names the detail pane; otherwise None."""
        found = []
        for marker, state in DETAIL_STATES.items():
            found_here = self.all(screen, marker)
            if len(found_here) > 1:
                return None
            if found_here:
                found.append(state)
        return found[0] if len(found) == 1 else None

    def is_rank_result(self, screen):
        return self.rank_result_controls(screen) is not None

    def rank_result_controls(self, screen):
        """A mark, an arrow and a mark across one horizontal band."""
        arrows = self.all(screen, 'rank_result_arrow')
        if len(arrows) != 1:
            return None
        marks = sorted(self.all(screen, 'rank_result_mark'))
        if len(marks) != 2:
            return None
        controls = dict(rank_result_before_icon=marks[0], rank_result_after_icon=marks[1], rank_result_arrow=arrows[0])
        lx, ly, lw, lh = controls['rank_result_before_icon']
        rx, ry, rw, rh = controls['rank_result_after_icon']
        ax, ay, aw, ah = controls['rank_result_arrow']
        if not (lx + lw < ax and ax + aw < rx and abs(ly + lh / 2 - ry - rh / 2) <= 4 and abs(ly + lh / 2 - ay - ah / 2) <= 5):
            return None
        controls['rank_close'] = tuple(self.config['rank_result_close_bounds'])
        return controls

    def rank(self, screen, name):
        if self.is_rank_menu(screen):
            target_class = self.hero_to_class.get(name, name)
            if target_class in self.class_templates:
                scan = self.scan_rank_menu_heroes(screen)
                if target_class in scan and scan[target_class]['rank'] is not None:
                    return scan[target_class]['rank']
        bounds = self.find(screen, name)
        if not bounds:
            return None
        x, y, _, _ = bounds
        digit = self.read_rank_digit(screen[y + 35:y + 61, max(0, x - 16):x + 1])
        if digit is not None:
            return digit
        return self.read_rank_digit(screen[y + 35:y + 61, max(0, x - 30):x + 6], allow_max=True)

    # ---- events --------------------------------------------------------------------------------------------
    @staticmethod
    def hero_departure_highlight(screen, bounds):
        x, y, w, h = bounds
        for index, (x1, y1, x2, y2) in enumerate(((x + 25, y - 8, x + w - 20, y + 9), (x + 25, y + h - 5, x + w - 20, y + h + 10),
                                                 (x - 10, y + 10, x + 15, y + h - 10))):
            if x1 < 0 or y1 < 0 or x2 > screen.shape[1] or y2 > screen.shape[0]:
                return False
            if _gold(screen, (x1, y1, x2, y2)).any(axis=0 if index < 2 else 1).mean() < .75:
                return False
        return True

    def event_hero_candidates(self, screen):
        """Each row by its class icon and the rank mark under it, never by names."""
        if not self.all(screen, 'rank_title') or not self.all(screen, 'map_footer'):
            return []
        if self.event_choice_warning_controls(screen):
            return []  # The list under a confirmation dialog is never exposed.
        cards = []
        for y in (85, 190, 295, 400):
            marks = self.all(screen, 'event_hero_rank_mark', [345, y + 40, 55, 40])
            if len(marks) != 1:
                continue
            mx, my, _, _ = marks[0]
            sample = screen[y - 10:y + 70, 350:410]
            classes = []
            for name, template in self.class_templates.items():
                score, x, cy = _peak(score_map(sample, template))
                if score >= .8 and abs(x + 350 - mx) <= 20 and 20 <= my - (y - 10 + cy) <= 65:
                    classes.append(name)
            if len(classes) == 1:
                cards.append((350, y, 290, 80))
        return cards

    def event_hero_selected(self, screen, bounds, portrait):
        """Whether the hero's row (one of the candidates) is selected and its action active, as ('active', button)
        or ('disabled',); None when the row is not highlighted, the portrait is another hero's, or no action shows.
        `portrait` is the crop of the hero's portrait the caller took from the screen."""
        if bounds not in self.event_hero_candidates(screen) or not self.hero_departure_highlight(screen, bounds):
            return None
        _, cy, _, _ = bounds
        if not self._matches(screen, (portrait, None), [510, cy + 6, 120, 65], .90, .15):
            return None
        active, dim = self.all(screen, 'rank_button'), self.all(screen, 'event_hero_action_dim')
        if len(active) == 1 and not dim:
            return ('active', active[0])
        if len(dim) == 1 and not active:
            return ('disabled',)
        return None

    def event_intro_panel(self, screen):
        """The compact narration panel, never its words or its artwork."""
        if not self.find(screen, 'event_intro_panel') or self.event_cards(screen):
            return False
        # The panel's pale violet text forms several centred lines under the ornament: background stars
        # alone never authorize an input.
        text = self.event_intro_text_mask(screen)
        rows = np.count_nonzero(text, axis=1) >= 45
        starts = np.count_nonzero(rows & ~np.r_[False, rows[:-1]])
        return bool(starts >= 2 and np.count_nonzero(text) >= 700)

    @staticmethod
    def event_intro_text_mask(screen):
        hsv = cv.bgr2hsv(screen[460:526, 280:1000])
        return (hsv[:, :, 0] >= 105) & (hsv[:, :, 0] <= 135) & (hsv[:, :, 1] >= 15) & (hsv[:, :, 1] <= 100) & (hsv[:, :, 2] >= 150)

    @staticmethod
    def event_result_page_changed(before, after):
        """Compare the caption strokes, without OCR or an exact pixel hash. The illustration and the moving
        advance arrow are outside the region; isolated particles and a couple of pixels of drift do not make a
        new page."""

        def strokes(screen):
            hsv = cv.bgr2hsv(screen[455:550, 260:1020, :3])
            mask = ((hsv[:, :, 1] < 100) & (hsv[:, :, 2] > 170)).astype(np.uint8) * 255
            mask = (cv.resize_area_half(mask) >= 128).astype(np.uint8)
            labels, count = cv.label(mask, 8)
            areas = np.bincount(labels.ravel(), minlength=count + 1)
            keep = areas >= 3
            keep[0] = False
            return keep[labels]

        a, b = strokes(before), strokes(after)
        different = int(np.count_nonzero(a & ~cv.dilate(b, 3))) + int(np.count_nonzero(b & ~cv.dilate(a, 3)))
        total = int(a.sum() + b.sum())
        return different >= 30 and different / max(1, total) >= .10

    def event_result_marker(self, screen):
        names = list(dict.fromkeys(self.config.get('event_result_markers', [])
                                   + [event['result_marker'] for event in self.config.get('events', []) if event.get('result_marker')]))
        found = [name for name in names if self.find(screen, name)]
        return found[0] if len(found) == 1 else None

    def event_choice(self, screen, excluded=()):
        # Only reviewed outcomes are allowed: the absence of a forbidden image alone does not establish that
        # an unknown event keeps the party.
        blocked = self.forbidden(screen)
        ids = self.known_event_candidates(screen)
        events = [event for event in self.config.get('events', []) if event['id'] in ids]
        if len(events) != 1:
            return None
        event = events[0]
        priority = self.config['event_effect_priority']
        candidates = [choice for choice in event['choices'] if choice['effect'] in priority
                      and tuple(choice['bounds']) not in excluded and self.find(screen, choice['choice_marker'])]
        if not candidates:
            return None
        for _, (bx, by, bw, bh) in blocked:
            owners = [region for region in event['choice_regions'] if region[0] <= bx + bw / 2 <= region[0] + region[2]
                      and region[1] <= by + bh / 2 <= region[1] + region[3]]
            if len(owners) != 1:
                raise RuntimeError('이벤트 금지 이미지의 선택지 연결 확인이 필요합니다.')
            candidates = [choice for choice in candidates if choice['bounds'] != owners[0]]
        if not candidates:
            raise RuntimeError('금지 항목 제외 후 허용 이벤트 선택지가 없습니다.')
        choice = min(candidates, key=lambda choice: priority.index(choice['effect']))
        return tuple(choice['bounds'])

    def known_event(self, screen):
        found = self.known_event_candidates(screen)
        return found[0] if len(found) == 1 else None

    def known_event_candidates(self, screen):
        # A temporarily hidden heading must not turn a saved choice into random input.
        strict = [event['id'] for event in self.config['events'] if self.find(screen, event['state_marker'])]
        if strict:
            return strict
        return [event['id'] for event in self.config['events']
                if self.find(screen, event['state_marker']) or any(self.find(screen, choice['choice_marker']) for choice in event['choices'])]

    def event_cards(self, screen):
        # The bottom corners stay visible when a magnifier replaces the top icon.
        left = sorted((x, y - 100, w, h) for x, y, w, h in self.all(screen, 'event_card_left'))
        right = sorted(self.all(screen, 'event_card_right'))
        # The mirror of the left-grid fallback below: wing and glow effects can hide the bottom-left corners
        # while every top-right ornament stays visible.
        if 0 < len(left) < len(right) and len(right) in (2, 3):
            gaps = [b[0] - a[0] for a, b in zip(right, right[1:])]
            aligned = max(r[1] for r in right) - min(r[1] for r in right) <= 3
            paired = all(sum(330 <= rx - x <= 345 and abs(ry - y) <= 3 for rx, ry, _, _ in right) == 1 for x, y, _, _ in left)
            if aligned and all(378 <= gap <= 382 for gap in gaps) and paired:
                return [(rx - 332, ry + 4, 362, 131) for rx, ry, _, _ in right]
        if len(left) in (1, 2, 3) and len(right) == len(left):
            cards = []
            for (x, y, _, _), (rx, ry, _, _) in zip(left, right):
                if abs(y - ry) > 3 or not 330 <= rx - x <= 345:
                    break
                cards.append((x + 5, y + 4, 362, 131))
            if len(cards) == len(left) and max(card[1] for card in cards) - min(card[1] for card in cards) <= 3:
                if not any(a[0] + a[2] >= b[0] for a, b in zip(cards, cards[1:])):
                    return cards
        # Fallback: when background effects hide part of the right corners, the left corners alone must form
        # the standard card positions.
        if len(left) in (1, 2, 3) and right:
            if len(left) >= 2:
                dxs = [b[0] - a[0] for a, b in zip(left, left[1:])]
                dys = [abs(b[1] - a[1]) for a, b in zip(left, left[1:])]
                if all(378 <= dx <= 382 for dx in dxs) and all(dy <= 3 for dy in dys):
                    if any(any(abs((rx - x) - 337) <= 5 and abs(ry - y) <= 3 for rx, ry, _, _ in right) for x, y, _, _ in left):
                        cards = [(x + 5, y + 4, 362, 131) for x, y, _, _ in left]
                        if not any(a[0] + a[2] >= b[0] for a, b in zip(cards, cards[1:])):
                            return cards
            else:
                x, y, _, _ = left[0]
                if any(330 <= rx - x <= 345 and abs(ry - y) <= 3 for rx, ry, _, _ in right):
                    return [(x + 5, y + 4, 362, 131)]
        return []

    def available_event_cards(self, screen, cards):
        blocked = self.forbidden(screen)
        available, excluded = [], set()
        for _, (x, y, w, h) in blocked:
            owners = [i for i, (cx, cy, cw, ch) in enumerate(cards) if cx <= x + w / 2 <= cx + cw and cy <= y + h / 2 <= cy + ch]
            if len(owners) != 1:
                raise RuntimeError('금지 이미지가 속한 이벤트 선택지를 확인하지 못했습니다.')
            excluded.add(owners[0])
        for i, (x, y, w, h) in enumerate(cards):
            interior = cv.bgr2gray(screen[y + 22:y + h - 12, x + 15:x + w - 15])
            if i not in excluded and np.percentile(interior, 99) >= 170:
                available.append((x, y, w, h))
        return available

    # ---- the map --------------------------------------------------------------------------------------------
    def forbidden(self, screen):
        """Every forbidden item on the screen as (name, bounds). Shop icons are smaller than the loot-card
        references: that footprint is searched only inside a verified display."""
        found = []
        with self._quickly():
            shop_display = bool(self.all(screen, 'shop_frame') and self.all(screen, 'shop_display_base'))
            for name, template in self.blocked:
                searches = [(scale, [0, 0, 1280, 720]) for scale in (1., .85, .9, .8, 1.1)]
                if shop_display:
                    searches.append((64 / max(template.shape[:2]), [380, 80, 780, 520]))
                for scale, region in searches:
                    scaled = self._scaled_pixels.get(('forbidden', name, scale))
                    if scaled is None:
                        scaled = self._scaled_pixels[('forbidden', name, scale)] = resized(template, scale)
                    for bounds in self._matches(screen, (scaled, None), region, .88, .18):
                        x, y, w, h = bounds
                        if not any(old_name == name and abs(ox + ow / 2 - x - w / 2) < max(w, ow) / 2
                                   and abs(oy + oh / 2 - y - h / 2) < max(h, oh) / 2 for old_name, (ox, oy, ow, oh) in found):
                            found.append((name, bounds))
        return found

    def arrows(self, screen):
        # Not asked the quick way: the arrows are 23 pixels wide, and their half look leaves as many small questions to
        # check as it saves (measured: 97 ms either way on EAB's maps).
        arrows = list(self.all(screen, 'arrow'))
        for bounds in self.all(screen, 'arrow_boss'):
            if not any(abs(bounds[0] - old[0]) < 15 and abs(bounds[1] - old[1]) < 15 for old in arrows):
                arrows.append(bounds)
        return arrows

    @staticmethod
    def _pair_candidates(arrows, nodes):
        """(name, bounds) of each reachable node marker: the arrow above it names it. Every arrow must resolve to
        exactly one marker, or nothing may be chosen (RecognitionPending)."""
        candidates = []
        for name, (x, y, w, h) in nodes:
            if any(abs(ax + aw / 2 - x - w / 2) < 22 and 0 < y - ay < 45 for ax, ay, aw, ah in arrows):
                candidates.append((name, (x, y, w, h)))
        if any(sum(abs(ax + aw / 2 - b[0] - b[2] / 2) < 22 and 0 < b[1] - ay < 45 for _, b in candidates) != 1 for ax, ay, aw, ah in arrows):
            raise RecognitionPending('진입 가능 표시와 노드 종류를 명확히 연결하지 못했습니다.')
        return candidates

    def candidates(self, screen):
        arrows = self.arrows(screen)
        with self._quickly():
            nodes = [(name, bounds) for name in self.config['priority'] + ['boss'] for bounds in self.all(screen, 'node_' + name)]
        return self._pair_candidates(arrows, nodes)

    def choose_node(self, screen):
        """The node to enter: a forbidden item removes the candidate it lies in, then the priority order and the
        position decide. A forbidden item no candidate owns, or nothing to choose, stops (RuntimeError)."""
        blocked = self.forbidden(screen)
        candidates = self.candidates(screen)
        for _, (bx, by, bw, bh) in blocked:
            linked = [c for c in candidates if c[1][0] - 25 <= bx + bw / 2 <= c[1][0] + c[1][2] + 25
                      and c[1][1] - 25 <= by + bh / 2 <= c[1][1] + c[1][3] + 25]
            if not linked:
                raise RuntimeError('금지 항목이 있는 선택 화면입니다. 대응 규칙 확인이 필요합니다.')
            candidates = [c for c in candidates if c not in linked]
        if not candidates:
            raise RuntimeError('선택 가능한 노드가 없습니다.')
        order = self.config['priority'] + ['boss']
        return min(candidates, key=lambda c: (order.index(c[0]), c[1][1], c[1][0]))

    # ---- loot -----------------------------------------------------------------------------------------------
    def loot_choices(self, screen):
        """The loot cards that hold no forbidden item; the whole screen is scanned for them first."""
        blocked = self.forbidden(screen)
        cards = [tuple(b) for b in self.config['loot_cards']]
        anchors = sorted(self.all(screen, 'loot_reroll'))
        if len(anchors) != len(cards) or any(not (cx <= x + w / 2 <= cx + cw and cy + ch <= y <= cy + ch + 60)
                                             for (x, y, w, h), (cx, cy, cw, ch) in zip(anchors, cards)):
            raise RecognitionPending('전리품 카드 배치를 확인하지 못했습니다.')
        excluded = set()
        for name, (x, y, w, h) in blocked:
            owners = [i for i, (cx, cy, cw, ch) in enumerate(cards) if cx <= x + w / 2 <= cx + cw and cy <= y + h / 2 <= cy + ch]
            if len(owners) != 1:
                raise RuntimeError('금지 이미지가 속한 전리품 카드를 확정하지 못했습니다.')
            excluded.add(owners[0])
        return [b for i, b in enumerate(cards) if i not in excluded]

    def selected_loot(self, screen):
        edges = self.all(screen, 'loot_selected_edge')
        if len(edges) != 1:
            return None
        x, y, w, h = edges[0]
        cards = [tuple(b) for b in self.config['loot_cards'] if abs(b[0] - x) < 22]
        return cards[0] if len(cards) == 1 else None

    def loot_consume_plus(self, screen):
        return bool(self.loot_consume_pluses(screen))

    def loot_consume_pluses(self, screen):
        """The centres of the empty-slot crosses of the loot-consume tray, left to right."""
        x, y, w, h = self.config['event_loot_consume_plus_region']
        return self._read(screen, 'loot pluses', (x, y, w, h), lambda sample: self._pluses_shown(sample, x, y, w, h))

    def _pluses_shown(self, sample, x, y, w, h):
        if sample.shape[:2] != (h, w):
            return []
        hsv = cv.bgr2hsv(sample)
        mask = ((hsv[:, :, 1] < 80) & (hsv[:, :, 2] >= 190)).astype(np.uint8)
        centers = []
        for cx, cy, cw, ch in cv.contour_boxes(mask, 'external'):
            if not (24 <= cw <= 40 and 24 <= ch <= 40 and abs(cw - ch) <= 4):
                continue
            cross = mask[cy:cy + ch, cx:cx + cw]
            horizontal = cross[ch // 2 - 2:ch // 2 + 3].any(axis=0).mean()
            vertical = cross[:, cw // 2 - 2:cw // 2 + 3].any(axis=1).mean()
            if horizontal >= .85 and vertical >= .85 and cross.mean() <= .35:
                centers.append((int(x + cx + cw / 2), int(y + cy + ch / 2)))
        return sorted(centers)

    def loot_consume_slots(self, screen):
        """The tray's slots (x, y, 84, 84, filled), empty crosses and filled slots alike, when they form one row."""
        filled = [(x + 6, y + 6, 84, 84, True) for x, y, _, _ in self.all(screen, 'event_loot_consume_selected_slot')]
        slots = list(filled)
        for cx, cy in self.loot_consume_pluses(screen):
            if not any(abs(x + 42 - cx) <= 5 and abs(y + 42 - cy) <= 5 for x, y, _, _, _ in filled):
                slots.append((cx - 42, cy - 42, 84, 84, False))
        slots.sort()
        if not 1 <= len(slots) <= 5:
            return []
        x, y, w, h = self.config['event_loot_consume_plus_region']
        if any(sx < x or sy < y or sx + sw > x + w or sy + sh > y + h for sx, sy, sw, sh, _ in slots):
            return []
        if max(s[1] for s in slots) - min(s[1] for s in slots) > 4:
            return []
        if any(a[0] + a[2] + 4 > b[0] for a, b in zip(slots, slots[1:])):
            return []
        return slots

    def is_loot_consume(self, screen):
        return bool(self.loot_consume_slots(screen) and self.loot_consume_choices(screen))

    def loot_consume_choices(self, screen):
        """The centres of the item tiles offered in the loot-consume popup."""
        return self._read(screen, 'loot choices', (650, 145, 490, 325), self._loot_choices_shown)

    def _loot_choices_shown(self, sub):
        thresh = cv.adaptive_threshold(cv.bgr2gray(sub))
        centers = []
        for x, y, w, h in (box[:4] for box in cv.contour_boxes(thresh, 'tree')):
            if 55 <= w <= 110 and 55 <= h <= 110 and abs(w - h) < 15:
                cx, cy = 650 + x + w // 2, 145 + y + h // 2
                if 170 <= cy <= 435 and cx >= 675:
                    if not any(abs(cx - ox) < 20 and abs(cy - oy) < 20 for ox, oy in centers):
                        centers.append((cx, cy))
        centers.sort(key=lambda point: (point[1] // 30, point[0]))
        return centers

    def loot_consume_target(self, screen):
        targets = self.loot_consume_targets(screen)
        return targets[0] if targets else None

    def loot_consume_targets(self, screen):
        """The tiles to consume, the forbidden ones first. Inventory thumbnails may be smaller than the
        acquisition cards, so the forbidden icons are searched at smaller scales too."""
        items = self.loot_consume_choices(screen)
        if not items:
            return []
        blocked = self.forbidden(screen)
        for name, template in self.blocked:
            for scale in (.5, .6, .7):
                sample = resized(template, scale)
                blocked.extend((name, bounds) for bounds in self._matches(screen, (sample, None), [650, 145, 490, 325], .88, .18))
        banned = [point for point in items if any(abs(point[0] - (x + w / 2)) <= 42 and abs(point[1] - (y + h / 2)) <= 42
                                                 for _, (x, y, w, h) in blocked)]
        return banned + [point for point in items if point not in banned]

    def loot_consume_selected(self, screen, item_icon):
        return self.loot_consume_selection_matches(screen, [item_icon], require_full=True)

    def loot_consume_icon_in_slot(self, screen, item_icon, slot):
        x, y, w, h, _ = slot
        for scale in (.8, .9, 1., 1.1, 1.2):
            if self._matches(screen, (resized(item_icon, scale), None), [x, y, w, h], .80, .20):
                return True
        return False

    def loot_consume_selection_matches(self, screen, icons, require_full=False):
        """Whether the offered icons can be placed, one per filled slot (and filling every slot when
        `require_full`), each slot holding the icon it was given."""
        slots = self.loot_consume_slots(screen)
        filled = [slot for slot in slots if slot[4]]
        if not slots or len(filled) != len(icons) or (require_full and len(filled) != len(slots)):
            return False
        options = [[i for i, slot in enumerate(filled) if self.loot_consume_icon_in_slot(screen, icon, slot)] for icon in icons]

        def assign(index, used):
            if index == len(options):
                return True
            return any(assign(index + 1, used | {i}) for i in options[index] if i not in used)
        return assign(0, set())

    def loot_consume_confirm(self, screen):
        slots = self.loot_consume_slots(screen)
        if not slots or not all(slot[4] for slot in slots):
            return None
        if not self.all(screen, 'consume_confirm_active'):
            return None
        x, y, w, h = self.config['markers']['consume_confirm_active']['crop']
        sample = screen[y:y + h, x:x + w]
        active = score_map(sample, *self.templates['consume_confirm_active'])[0, 0]
        dim = score_map(sample, *self.templates['consume_confirm_dim'])[0, 0]
        return tuple(self.config['event_loot_consume_bounds']) if active - dim >= .02 else None

    # ---- the shop -------------------------------------------------------------------------------------------
    def shop_currency_mask(self, screen):
        """The bright neutral digit strokes of the balance, without reading their value."""
        x, y, w, h = self.config['shop_purchase']['currency_region']
        sample = screen[y:y + h, x:x + w]
        if sample.shape[:2] != (h, w):
            return None
        hsv = cv.bgr2hsv(sample)
        mask = (hsv[:, :, 1] < 80) & (hsv[:, :, 2] >= 175)
        if not 15 <= np.count_nonzero(mask) <= mask.size * .5:
            return None
        return mask

    @staticmethod
    def shop_currency_changed(before, after):
        union = np.count_nonzero(before | after)
        return np.count_nonzero(before != after) >= max(12, union * .1)

    @staticmethod
    def shop_currency_stable(before, after):
        union = np.count_nonzero(before | after)
        return np.count_nonzero(before != after) <= max(3, union * .03)

    def _ocr_line(self, image, factor):
        """One line of text as the reader sees it in `image` enlarged `factor` times: (text, score) or None. Read
        with the Korean model, the one EAB reads everything with: it reads digits with more certainty than the
        English model, which answers ' 50' at 0.86 to the confirmation dialog's price."""
        if self.ocr is None:
            return None
        return self.ocr.line(resized(image, factor), KOREAN)

    def shop_number(self, screen, region):
        """A price or a balance: one line of one to five digits, read with a score of .9 at least."""
        x, y, w, h = region
        line = self._ocr_line(screen[y:y + h, x:x + w], 3)
        if line:
            text, score = line
            text = text.strip().replace(',', '')
            if score >= .9 and re.fullmatch(r'[0-9]{1,5}', text):
                return int(text)
        raise RecognitionPending('상점 가격 또는 보유 파편 재확인')

    def shop_investment_offer(self, screen):
        """The one purchase of a run: ('buy', price, balance, x, y, button x, button y, button w, button h) when
        the Future Investment card can be bought, else ('skip',) or None off the shop."""
        if self.classify(screen) != 'shop' and not self.noncombat_controls(screen, 'shop'):
            return None
        if self.find(screen, 'shop_insufficient_notice'):
            return ('skip',)
        product = self.find(screen, 'shop_future_investment')
        if not product:
            # Unaffordable and purchased cards dim their icon while the name stays readable: recover the
            # card's origin without matching its art.
            title = self.find(screen, 'shop_future_investment_title')
            if title:
                product = (title[0] - 30, title[1] - 14, 164, 174)
        if not product:
            return ('skip',)
        x, y, w, h = product
        card = (x, y, w, 240)
        if self.find(screen, 'shop_purchase_done', card):
            return ('skip',)
        for _, (bx, by, bw, bh) in self.forbidden(screen):
            if x <= bx + bw / 2 <= x + w and y <= by + bh / 2 <= y + 240:
                return ('skip',)
        config = self.config['shop_purchase']
        px, py, pw, ph = config['price_offset']
        if self.shop_price_unaffordable(screen, (x + px, y + py, pw, ph)):
            return ('skip',)
        price = self.shop_number(screen, (x + px, y + py, pw, ph))
        balance = self.shop_number(screen, config['currency_region'])
        if price <= 0 or price > balance:
            return ('skip',)
        bx, by, bw, bh = config['button_offset']
        return ('buy', price, balance, x, y, x + bx, y + by, bw, bh)

    @staticmethod
    def shop_price_unaffordable(screen, region):
        """Whether the price digits are red: only the target's digits are inspected, never a neighbour's."""
        x, y, w, h = region
        sample = screen[y:y + h, x:x + w]
        if sample.shape[:2] != (h, w):
            return False
        hsv = cv.bgr2hsv(sample)
        red = ((hsv[:, :, 0] <= 10) | (hsv[:, :, 0] >= 170)) & (hsv[:, :, 1] >= 150) & (hsv[:, :, 2] >= 140)
        return int(red.sum()) >= max(8, int(w * h * .015))

    def summary_boss_count(self, screen):
        """The number of bosses on the expedition summary, 0 to 3, read with a score of .95 at least."""
        if self.classify(screen) != 'expedition_summary':
            return None
        x, y, w, h = self.config['summary_boss_count_region']
        line = self._ocr_line(screen[y:y + h, x:x + w], 4)
        if not line:
            return None
        text, confidence = line
        text = text.strip()
        return int(text) if confidence >= .95 and text in ('0', '1', '2', '3') else None

    def read_rank_digit(self, sample, allow_max=True):
        """A hero's rank, 1 to 5 (5 is MAX too), from the crop of its digit (MAX, MA, MX and its Korean)."""
        line = self._ocr_line(sample, 4)
        if not line:
            return None
        text, confidence = line
        cleaned = text.strip()
        upper = cleaned.upper()
        if allow_max and (any(token in upper for token in ('MAX', 'MA', 'MX', '최대')) or 'MAX' in upper):
            return 5
        if confidence >= .65:
            for ch in cleaned:
                if ch in ('1', '2', '3', '4', '5'):
                    return int(ch)
                if ch in ('S', 's'):
                    return 5
        return None

    @staticmethod
    def event_signature(screen):
        """Which page of an event result this is: a hash of the caption strokes in the band under the cards (EAB
        _event_signature), so that a page seen again is known. EAB shrinks the same stroke mask with
        cv2.resize(INTER_AREA) to 58x282 and hashes the bytes; halving it twice gives that size (the odd last row
        and column go) with an exact area average, which INTER_AREA at these scales is not."""
        hsv = cv.bgr2hsv(screen[455:688, 75:1205, :3])
        strokes = ((hsv[:, :, 1] < 110) & (hsv[:, :, 2] > 170)).astype(np.uint8) * 255
        small = cv.resize_area_half(cv.resize_area_half(strokes))
        return hashlib.sha256(np.packbits(small > 127)).hexdigest()

    @staticmethod
    def progress_signature(screen):
        # The portraits in turn and the acting hero's label; the animated battlefield and skills are excluded.
        return np.concatenate([screen[115:490, 0:72].flatten(), screen[628:663, 205:485].flatten()]).astype(float)
