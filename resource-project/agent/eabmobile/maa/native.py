"""EAB's template searches asked of MaaFramework's own matcher (v0.2.16).

Why. The NumPy core (matching.py) is right everywhere and quick on a desktop, but on an Android phone it is slow:
every one of its NumPy calls costs six times what it costs on a Mac, and a search makes sixty of them. Measured with
the APK's own Python and NumPy on an arm64 emulator, a search of a small region takes 6 to 8 ms there (2 ms on the
Mac), a whole screen 72 ms, and one reading of a battle screen 1.1 s; on the user's phone a reading took 3.5 s. The
framework's TemplateMatch is OpenCV in the native library and answers the same search in a fraction of that, as the
secret shop's recognitions already do. So the exploration's searches are asked of it, in this process (a private
resource and tasker: no image crosses to the host), and NumPy stays for what the framework does not give.

What the framework answers (MaaFramework v5.16.1, Vision/TemplateMatcher.cpp, VisionUtils.hpp): for one template
over one region, every position scoring 0.5 or more, with each dropped whose overlap with a kept higher one is at
least a fifth of its area, the highest first; and when nothing scores 0.5, the best position alone. Positions
scoring under 0.1 are never returned. EAB's rule is otherwise: every peak at or above the threshold, the highest
first, where a peak's neighbours within half a template in both axes (a box) are out of the running, up to 100; a
masked template's score is the lesser of its shape score and a colour term; and a peak whose colour error is too
great is not found.

How the two are made to agree (verified on every recorded EAB screen, all 33,320 screen-marker pairs: no
difference). The best position of a region is the framework's first result. EAB's next peak is the best position
outside the box around the first, so the region is cut into the rectangles left when that box is removed, each is
asked for its best, and so on: at most four questions after the first, and only when something was found (a
reading asks about 130 regions and finds in a handful). The rectangles are of positions, not pixels: a question
covers them and the template's reach beyond. The framework's score is EAB's shape score; EAB's colour term and
colour error are evaluated at the position found. Where the shape reaches the threshold and EAB's score does not
(a masked template of the right shape in the wrong colour), or where the template is masked and the region is of
its own size (EAB compares in place there), the answer is None and the caller searches with NumPy: 46 of the
33,320 pairs.

The recruitment observer's searches (matching.find_unique, find_best, find_portrait, and the best score of a
whole screen for the theme card) are answered the same way from the same peaks; each returns CANNOT where NumPy
must decide.

Where it may run. On the Android emulator of an Apple Mac the framework's OpenCV chooses SVE instructions the
host does not execute (the process dies with SIGILL), so no template is asked of it where the CPU's implementer is
Apple's (0x61). EAB_MATCHER=native or =numpy in the environment decides otherwise, and EAB_MATCH_DIR names the
folder the private resource lives in (cache/match under the project's folder, which on a device is the agent's
working folder).
"""
import hashlib
import logging
import os
import time
from pathlib import Path

import numpy as np

from . import cv
from .matching import color_error

NATIVE = 'native'
NUMPY = 'numpy'
LOW = 0.1  # the framework never returns a result scoring under this
APPLE = 0x61  # CPU implementer of Apple's cores, as /proc/cpuinfo tells it on an Android emulator of a Mac
LIMIT = 100  # EAB takes at most this many peaks of a map
REPORT = 200  # after this many questions the log says what a question costs on this device

logger = logging.getLogger('eabmobile')


def cpu_implementer(text):
    """The CPU implementer /proc/cpuinfo tells (hex), or None when it tells none."""
    for line in text.splitlines():
        if line.startswith('CPU implementer'):
            value = line.split(':', 1)[1].strip()
            try:
                return int(value, 16)
            except ValueError:
                return None
    return None


def decides(implementer, override):
    """NATIVE or NUMPY on this device: the environment decides when it speaks, else a CPU that cannot run the framework's
    matcher is refused."""
    if override in (NATIVE, NUMPY):
        return override
    return NUMPY if implementer == APPLE else NATIVE


def _best(places):
    """(score, x, y) of the highest score, the first in reading order of equals, or None."""
    best = None
    for score, x, y in places:
        if best is None or score > best[0] or (score == best[0] and (y, x) < (best[2], best[1])):
            best = (score, x, y)
    return best


def _without(pieces, box):
    """The rectangles of positions left when `box` is taken out of every one of them (up to four each)."""
    bx, by, bw, bh = box
    out = []
    for x, y, w, h in pieces:
        if x + w <= bx or bx + bw <= x or y + h <= by or by + bh <= y:
            out.append((x, y, w, h))
            continue
        top, bottom = max(y, by), min(y + h, by + bh)
        left, right = max(x, bx), min(x + w, bx + bw)
        if top > y:
            out.append((x, y, w, top - y))
        if bottom < y + h:
            out.append((x, bottom, w, y + h - bottom))
        if left > x:
            out.append((x, top, left - x, bottom - top))
        if right < x + w:
            out.append((right, top, x + w - right, bottom - top))
    return out


def _colour_term(window, template, mask):
    """EAB's colour term of a masked template at one position: 1 - RMSE/255 over the mask's pixels and channels."""
    keep = np.asarray(mask, bool)
    delta = window.astype(np.float64) - template[:, :, :3].astype(np.float64)
    return 1 - np.sqrt(np.square(delta[keep]).sum() / (int(keep.sum()) * 3)) / 255


class _Cannot(Exception):
    """The framework cannot be asked (it failed, or the template cannot be given to it): NumPy decides this search."""


def _controller():
    from maa.controller import CustomController

    class Device(CustomController):
        def connect(self): return True
        def request_uuid(self): return 'eabmobile-matcher'
        def start_app(self, intent): return True
        def stop_app(self, intent): return True
        def get_features(self): return 0
        def screencap(self): return np.zeros((720, 1280, 3), np.uint8)
        def click(self, x, y): return True
        def swipe(self, *args): return True
        def touch_down(self, *args): return True
        def touch_move(self, *args): return True
        def touch_up(self, *args): return True
        def click_key(self, keycode): return True
        def input_text(self, text): return True
        def key_down(self, keycode): return True
        def key_up(self, keycode): return True

    return Device()


class _Unanswered:
    """Returned for a search the framework could not answer as EAB would have it: the caller's NumPy core decides."""

    def __repr__(self):
        return 'CANNOT'


CANNOT = _Unanswered()


class NativeMatcher:
    """EAB's template searches, asked of MaaFramework's matcher.

    `directory` is a private resource for the framework (a pipeline with nothing in it, and the templates as PNG
    files, written the first time each is asked for); None with `ask` is a stand-in for the framework that answers
    every question from a score map. A matcher that cannot run (no framework, a resource that does not load, a
    question that fails) says so once and answers CANNOT for good: the caller's NumPy core decides then.
    """

    def __init__(self, directory=None, ask=None):
        self.directory = Path(directory) if directory is not None else None
        self._ask = ask
        self._tasker = None
        self._names = {}   # (template, mask) digest -> the PNG the framework knows it by
        self.failed = ask is None and directory is None
        self.questions = 0
        self.seconds = 0.0

    def peaks(self, screen, template, mask, region, threshold, limit=LIMIT):
        """EAB's peaks of `template` over `region` as (score, x, y): at or above the threshold, the highest first, each
        outside the half-template box of every one before it, at most `limit`; the colour is not looked at. CANNOT
        where the framework's answer is not EAB's: a masked template whose shape reaches the threshold where its
        colour term does not, or one in a region of its own size (EAB compares in place there)."""
        x, y, w, h = (int(value) for value in region)
        th, tw = template.shape[:2]
        if self._outside(screen, (x, y, w, h), template):
            return []
        if mask is not None and (h, w) == (th, tw):
            return CANNOT
        return self._peaks(screen, template, mask, [(x, y, w - tw + 1, h - th + 1)], threshold, limit)

    def search(self, screen, template, mask, region, threshold=.9, max_error=.055):
        """EAB NodeObserver.matches (matching.matches): the boxes (x, y, tw, th) of `region` where `template` is found,
        the highest first; a peak whose colour error is over max_error is not found. None, not CANNOT, where NumPy
        must decide (the node observer's convention)."""
        peaks = self.peaks(screen, template, mask, region, threshold)
        if peaks is CANNOT:
            return None
        th, tw = template.shape[:2]
        return [(bx, by, tw, th) for _, bx, by in peaks
                if color_error(screen[by:by + th, bx:bx + tw], template, mask) <= max_error]

    def unique(self, screen, template, mask, region, threshold=.9, max_error=.09):
        """matching.find_unique (the recruitment observer's generic marker): the best peak when it reaches the
        threshold, its colour error is within max_error and no second peak reaches it; else None. CANNOT as for peaks.

        One question over the region gives the framework's own list, which has every position at or above the
        threshold that its suppression (a fifth of the area) did not hide: a second one there is a second one for
        EAB. What it hid can only lie within 0.8 of a template of the first, and EAB's box around the first reaches
        half: the band between the two is all that is left to ask, in four narrow pieces."""
        x, y, w, h = (int(value) for value in region)
        th, tw = template.shape[:2]
        if self._outside(screen, (x, y, w, h), template):
            return None
        if mask is not None and (h, w) == (th, tw):
            return CANNOT
        try:
            over = [place for place in self._results(screen, template, mask, (x, y, w, h), threshold) if place[0] >= threshold]
            if not over:
                return None
            _, bx, by = _best(over)
            window = screen[by:by + th, bx:bx + tw]
            if mask is not None and _colour_term(window, template, mask) < threshold:
                return CANNOT
            if len(over) > 1 or color_error(window, template, mask) > max_error:
                return None   # a second position at or above the threshold is a second peak for EAB too
            reach_x, reach_y = int(np.ceil(0.8 * tw)), int(np.ceil(0.8 * th))
            half_x, half_y = tw // 2, th // 2
            band = ((bx - reach_x, by - reach_y, 2 * reach_x + 1, reach_y - half_y),
                    (bx - reach_x, by + half_y + 1, 2 * reach_x + 1, reach_y - half_y),
                    (bx - reach_x, by - half_y, reach_x - half_x, th),
                    (bx + half_x + 1, by - half_y, reach_x - half_x, th))
            for px, py, pw, ph in band:
                left, top, right, bottom = max(px, x), max(py, y), min(px + pw, x + w - tw + 1), min(py + ph, y + h - th + 1)
                if left >= right or top >= bottom:
                    continue
                hidden = self._question(screen, template, mask, (left, top, right - left + tw - 1, bottom - top + th - 1), threshold)
                if hidden is not None and hidden[0] >= threshold:
                    return None
        except _Cannot:
            return CANNOT
        return (bx, by, tw, th)

    def best(self, screen, template, mask, region, threshold=.9, leave_out=None):
        """matching.find_best (a role icon): the highest peak of `region` when it reaches the threshold, whatever its
        colour, with every window touching `leave_out` (x, y, w, h on the screen) out of the running. CANNOT as for
        peaks."""
        x, y, w, h = (int(value) for value in region)
        th, tw = template.shape[:2]
        if self._outside(screen, (x, y, w, h), template):
            return None
        if mask is not None and (h, w) == (th, tw):
            return CANNOT
        pieces = [(x, y, w - tw + 1, h - th + 1)]
        if leave_out is not None:
            lx, ly, lw, lh = (int(value) for value in leave_out)
            pieces = _without(pieces, (lx - tw + 1, ly - th + 1, lw + tw - 1, lh + th - 1))
        peaks = self._peaks(screen, template, mask, pieces, threshold, 1)
        if peaks is CANNOT or not peaks:
            return CANNOT if peaks is CANNOT else None
        return (peaks[0][1], peaks[0][2], tw, th)

    def portrait(self, screen, looks, region, threshold=.9, max_error=.09):
        """matching.find_portrait (a hero's portrait, several owned copies being interchangeable): every peak of every
        look whose colour error is within max_error, the highest on the screen and of those the left-most; None without
        one. CANNOT as for peaks, and for looks that differ in size (EAB could not compare those either)."""
        th, tw = looks[0].shape[:2]
        if any(look.shape[:2] != (th, tw) for look in looks):
            return CANNOT
        found = []
        for look in looks:
            peaks = self.peaks(screen, look, None, region, threshold)
            if peaks is CANNOT:
                return CANNOT
            found += [(bx, by, tw, th) for _, bx, by in peaks
                      if color_error(screen[by:by + th, bx:bx + tw], look, None) <= max_error]
        return min(found, key=lambda bounds: (bounds[1], bounds[0])) if found else None

    def peak(self, screen, template, region):
        """The best (score, x, y) of `template` over `region`, under any threshold too; CANNOT when the framework gives
        nothing (it never gives what scores under LOW)."""
        try:
            got = self._question(screen, template, None, tuple(int(value) for value in region), 0.0)
        except _Cannot:
            return CANNOT
        return CANNOT if got is None else got

    @staticmethod
    def _outside(screen, region, template):
        """Whether the region leaves the screen or cannot hold the template: nothing is found there."""
        height, width = screen.shape[:2]
        x, y, w, h = region
        th, tw = template.shape[:2]
        return x < 0 or y < 0 or x + w > width or y + h > height or w < tw or h < th

    def _peaks(self, screen, template, mask, pieces, threshold, limit):
        """EAB's peaks among the positions of `pieces` (rectangles of positions): the best of them all is the first,
        then the best of what is left once its box is taken out, and so on. CANNOT where the framework cannot be
        asked or its shape score is not EAB's."""
        th, tw = template.shape[:2]
        masked = mask is not None
        found = []
        try:
            while pieces and len(found) < limit:
                best = None
                for px, py, pw, ph in pieces:
                    got = self._question(screen, template, mask, (px, py, pw + tw - 1, ph + th - 1), threshold)
                    if got is not None and (best is None or got[0] > best[0]
                                            or (got[0] == best[0] and (got[2], got[1]) < (best[2], best[1]))):
                        best = got
                if best is None or best[0] < threshold:
                    break
                score, bx, by = best
                window = screen[by:by + th, bx:bx + tw]
                if masked and _colour_term(window, template, mask) < threshold:
                    return CANNOT   # the shape is there and the colour is not: where EAB's peaks are is NumPy's to say
                found.append(best)
                pieces = _without(pieces, (bx - tw // 2, by - th // 2, tw, th))
        except _Cannot:
            return CANNOT
        return found

    def _question(self, screen, template, mask, rect, threshold):
        """The best (score, x, y) the framework gives for `template` over `rect`, or None (nothing scoring LOW or more).
        _Cannot when the framework cannot be asked."""
        return _best(self._results(screen, template, mask, rect, threshold))

    def _results(self, screen, template, mask, rect, threshold):
        """What the framework gives for `template` over `rect`: (score, x, y) of every result, the highest first (a
        stand-in for it gives them from a score map). _Cannot when the framework cannot be asked."""
        if self._ask is not None:
            return list(self._ask(screen, template, mask, rect, threshold))
        if not self._open():
            raise _Cannot
        name = self._named(template, mask)
        if name is None:
            raise _Cannot
        from maa.pipeline import JRecognitionType, JTemplateMatch
        param = JTemplateMatch(template=[name], threshold=[float(threshold)], green_mask=mask is not None,
                               roi=tuple(int(value) for value in rect), order_by='Score')
        started = time.perf_counter()
        try:
            job = self._tasker.post_recognition(JRecognitionType.TemplateMatch, param, screen)
            job.wait()
            detail = job.get().nodes[0].recognition
            results = getattr(detail, 'all_results', None) or []
            places = [(float(result.score), result.box[0], result.box[1]) for result in results]
        except Exception as exc:  # noqa: BLE001 - the framework's failure must not end the script
            logger.warning('MaaFramework 매처에 묻지 못했습니다 (%s: %s). 이 뒤로는 NumPy로 찾습니다.', type(exc).__name__, exc)
            self.failed = True
            raise _Cannot from exc
        finally:
            self.questions += 1
            self.seconds += time.perf_counter() - started
        if self.questions == REPORT:
            logger.info('화면 찾기: MaaFramework 매처 (프로세스 안), 한 번에 평균 %.2f ms', self.seconds / self.questions * 1000)
        return places

    def _named(self, template, mask):
        """The PNG the framework knows (template, mask) by, written the first time; None for a masked template with a
        kept pixel of the exclusion colour."""
        key = hashlib.blake2b(template.tobytes(), digest_size=16)
        if mask is not None:
            key.update(b'|')
            key.update(np.asarray(mask, bool).tobytes())
        digest = key.hexdigest()
        name = self._names.get(digest)
        if name is None:
            pixels = np.ascontiguousarray(template[:, :, :3])
            if mask is not None:
                pixels, green_inside = cv.with_green_mask(pixels, mask)
                if green_inside:
                    return None
            name = self._names[digest] = f't/{digest}.png'
            path = self.directory / 'image' / name
            if not path.exists():
                path.write_bytes(cv.imencode_png(pixels))
        return name

    def _open(self):
        """The private resource and tasker, made once. False when they cannot be made (said once)."""
        if self._tasker is not None:
            return True
        if self.failed or self.directory is None:
            return False
        try:
            from maa.resource import Resource
            from maa.tasker import Tasker
            (self.directory / 'pipeline').mkdir(parents=True, exist_ok=True)
            (self.directory / 'image' / 't').mkdir(parents=True, exist_ok=True)
            empty = self.directory / 'pipeline' / 'match.json'
            if not empty.exists():
                empty.write_text('{}', encoding='utf-8')
            resource = Resource()
            job = resource.post_bundle(str(self.directory))
            job.wait()
            if not job.succeeded:
                raise RuntimeError('resource not loaded')
            device = _controller()
            tasker = Tasker()
            tasker.bind(resource, device)
            device.post_connection().wait()
            self._tasker = tasker
            logger.info('화면 찾기: MaaFramework 매처를 프로세스 안에서 씁니다 (%s)', self.directory)
            return True
        except Exception as exc:  # noqa: BLE001 - without the framework the NumPy core decides
            logger.warning('MaaFramework 매처를 시작하지 못했습니다 (%s: %s). 이 뒤로는 NumPy로 찾습니다.', type(exc).__name__, exc)
            self.failed = True
            return False


def native_matcher(directory=None, override=None):
    """The matcher for this device, or None where NumPy decides: `override` (else EAB_MATCHER in the environment) when it
    names an engine, else the CPU's implementer as /proc/cpuinfo tells it."""
    text = ''
    try:
        text = Path('/proc/cpuinfo').read_text(encoding='utf-8', errors='replace')
    except OSError:
        pass
    choice = decides(cpu_implementer(text), override if override is not None else os.environ.get('EAB_MATCHER'))
    if choice != NATIVE:
        return None
    return NativeMatcher(Path(directory or os.environ.get('EAB_MATCH_DIR') or Path('cache') / 'match'))   # under the project's folder on a device
