"""EAB's template searches asked of MaaFramework's own matcher (v0.2.16).

Why. The NumPy core (matching.py) is right everywhere and quick on a desktop, but on an Android phone it is slow:
every one of its NumPy calls costs six times what it costs on a Mac, and a search makes sixty of them. Measured with
the APK's own Python and NumPy on an arm64 emulator, a search of a small region takes 6 to 8 ms there (2 ms on the
Mac), a whole screen 72 ms, and one reading of a battle screen 1.1 s; on the user's phone a reading took 3.5 s. The
framework's TemplateMatch is OpenCV in a native library and answers the same search in a fraction of that, as the
secret shop's recognitions already do. So the exploration's searches are asked of it, and NumPy stays for what the
framework does not give.

How it is asked. The agent is a process of its own (an AgentServer) that holds only the framework's proxy library:
nothing can be computed there, and a resource or a tasker cannot even be made in it (the proxy answers null; the
first form of this module tried, and on the device the matcher never started). The framework that computes is the
host app's, reached through the task context (context.run_recognition_direct), which every call of the host hands
to the agent anew: the matcher is bound to it like the OCR reader is. Each question sends only the pixels of the
region asked about (the whole frame would be 2.7 MB a question) and tells the framework the region is the whole of
that image. Templates are given to the framework as PNG files under the resource's image folder (the project's,
which on a device is the agent's working folder), written the first time each is asked for and named by a digest
of its pixels and mask.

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

The quick way (v0.2.18, tried beside 차원탐사 as 차원탐사v2 and 차원탐사's own since v0.2.21; design 29). A whole-screen search costs what its area costs —
30 to 40 ms on a Mac whatever the template — and choosing a node makes 24 of them. Asked the quick way (search and
peaks with quick=True, which the node observer does for the map's searches alone), a region of QUICK_AREA pixels
or more is not asked at full resolution (the node observer asks it so for the node markers and the forbidden items;
the arrows, 23 pixels wide, gain nothing there and stay exact). It is asked once at half resolution, the region reduced to the mean of
every 2x2 block and the template likewise (half_of), which costs a quarter; every place that scores HALF_KEEP
there is looked at again at full resolution in a window of the template and HALF_REACH pixels about twice its
place; and what reaches the threshold in a window is what the whole region's list would have held, so the band
procedure goes on from there exactly as before. The way rests on one assumption, that a place at or above the
threshold scores HALF_KEEP at half resolution nearby. Measured on the 140 recorded EAB screens: every one of the
104 such places of the node markers and arrows did, the lowest 0.89; templates of lettering score lower there
(0.75 to 0.78) and are not asked the quick way. A masked template is never: a mask at half size is not EAB's.

Where it may run. On the Android emulator of an Apple Mac the framework's OpenCV (in the host app's process)
chooses SVE instructions the machine does not execute: the first template match kills the process with SIGILL (seen
there in the app's service process). So no template is asked of it where /proc/cpuinfo tells Apple's implementer
(0x61); real phones are not affected (the secret shop's matches run there). EAB_MATCHER=native or =numpy in the
environment decides otherwise.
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
CACHE = 'eabmobile-cache'  # under the resource's image folder: the templates as the framework reads them
LIMIT = 100  # EAB takes at most this many peaks of a map
BAND_AREA = 60_000  # a region at least this big (pixels) is asked by bands, not again whole after every peak
REPORT = 200  # after this many questions the log says what a question costs on this device
QUICK_AREA = 300_000  # the quick way is for regions at least this big (pixels): the whole-screen searches of the map
HALF_KEEP = 0.7  # what a place must score at half resolution to be looked at again at full resolution
HALF_REACH = 6  # the full-resolution place lies within this many pixels of twice the half-resolution one

logger = logging.getLogger('eabmobile')


def half_of(image):
    """The image reduced to the mean of every 2x2 block, in whole units; an odd last row or column is left out."""
    height, width = image.shape[:2]
    height, width = height - height % 2, width - width % 2
    blocks = image[0:height:2, 0:width:2].astype(np.uint16)
    blocks += image[1:height:2, 0:width:2]
    blocks += image[0:height:2, 1:width:2]
    blocks += image[1:height:2, 1:width:2]
    return (blocks >> 2).astype(np.uint8)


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


class _Unanswered:
    """Returned for a search the framework could not answer as EAB would have it: the caller's NumPy core decides."""

    def __repr__(self):
        return 'CANNOT'


CANNOT = _Unanswered()


class NativeMatcher:
    """EAB's template searches, asked of MaaFramework's matcher.

    `directory` is the resource folder (its image/ gets the templates as PNG files, written the first time each is
    asked for); None with `ask` is a stand-in for the framework that answers every question from a score map. The
    framework itself is reached through `bind(recognize)`, the task context's direct recognition. A matcher that
    cannot run (no context, a template that cannot be written, a question that fails) says so once and answers
    CANNOT for good: the caller's NumPy core decides then.
    """

    def __init__(self, directory=None, ask=None):
        self.directory = Path(directory) if directory is not None else None
        self._ask = ask
        self._recognize = None   # the task context's run_recognition_direct: the framework in the host app
        self._names = {}   # (template, mask) digest -> the PNG the framework knows it by
        self._half = (None, None, {})   # the screen last asked the quick way about: it, its half, and its half crops by region
        self._small = {}   # each template's half by the template's array (held, so an id is not reused)
        self.failed = ask is None and directory is None
        self.questions = 0
        self.seconds = 0.0
        self.halves = 0   # questions asked at half resolution (the quick way)

    def bind(self, recognize):
        """Each call of the host arrives with a new context: the recognizer follows it, as the OCR reader does."""
        self._recognize = recognize

    def peaks(self, screen, template, mask, region, threshold, limit=LIMIT, quick=False):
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
        if w * h >= BAND_AREA:
            return self._bands(screen, template, mask, x, y, w, h, threshold, limit,
                               quick and mask is None and w * h >= QUICK_AREA)
        return self._peaks(screen, template, mask, [(x, y, w - tw + 1, h - th + 1)], threshold, limit)

    def search(self, screen, template, mask, region, threshold=.9, max_error=.055, quick=False):
        """EAB NodeObserver.matches (matching.matches): the boxes (x, y, tw, th) of `region` where `template` is found,
        the highest first; a peak whose colour error is over max_error is not found. None, not CANNOT, where NumPy
        must decide (the node observer's convention). With quick, a region of QUICK_AREA pixels or more and an
        unmasked template are asked the quick way (the module's docstring); the answer is EAB's where the half look
        does not miss a place, which it did not on the recorded screens."""
        peaks = self.peaks(screen, template, mask, region, threshold, quick=quick)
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

    def _bands(self, screen, template, mask, x, y, w, h, threshold, limit, quick=False):
        """EAB's peaks of a region too big to be asked again whole for every peak of it (exact, by the shapes of the two
        suppressions: the framework's reaches 0.8 of a template in a band of its own keeping, EAB's box half a template).

        One question over the region gives the framework's list: every place at or above the threshold that its
        suppression did not hide. A place it hid lies within 0.8 of a template of a listed one and outside that one's
        box, in the band; the band is asked in four narrow pieces, every place they list gets its own band, and so
        on until nothing new is listed. Then EAB's rule is applied here to all the places listed: the ones it takes
        are the peaks. A listed place EAB's rule discards, because it lies in the box of a taken peak, never hid
        anything itself where that box is — but outside that box it may have: those slivers are asked too, and
        whatever they list is treated the same. CANNOT where the framework cannot be asked or its shape score is
        not EAB's (the colour term of a masked template at a taken peak)."""
        th, tw = template.shape[:2]
        half_x, half_y = tw // 2, th // 2
        reach_x, reach_y = -(-8 * tw // 10), -(-8 * th // 10)   # ceil(0.8 tw), ceil(0.8 th)
        right, bottom = w - tw + 1, h - th + 1   # positions: x in [0, right), y in [0, bottom)

        def clipped(pieces):
            out = []
            for px, py, pw, ph in pieces:
                x0, y0, x1, y1 = max(px, 0), max(py, 0), min(px + pw, right), min(py + ph, bottom)
                if x0 < x1 and y0 < y1:
                    out.append((x0, y0, x1 - x0, y1 - y0))
            return out

        def box(bx, by):
            return bx - half_x, by - half_y, tw, th

        listed = {}   # (x, y) relative to the region -> score: every place at or above the threshold asked for so far
        todo, asked = [], set()
        try:
            if quick:   # the quick way: the region's list is read from the windows of the half look instead of one whole question
                for score, bx, by in self._quick_places(screen, template, x, y, w, h, threshold, right, bottom):
                    listed[bx, by] = score
                    todo += clipped(_without([(bx - reach_x, by - reach_y, 2 * reach_x + 1, 2 * reach_y + 1)], box(bx, by)))
            else:
                todo = [(0, 0, right, bottom)]
            while todo:
                px, py, pw, ph = todo.pop()
                if (px, py, pw, ph) in asked:
                    continue
                asked.add((px, py, pw, ph))
                for score, ax, ay in self._results(screen, template, mask, (x + px, y + py, pw + tw - 1, ph + th - 1), threshold):
                    if score >= threshold and (ax - x, ay - y) not in listed:
                        bx, by = ax - x, ay - y
                        listed[bx, by] = score
                        # the band around it: 0.8 of a template out, its own box left out
                        todo += clipped(_without([(bx - reach_x, by - reach_y, 2 * reach_x + 1, 2 * reach_y + 1)], box(bx, by)))
            taken, discarded = [], []
            for (bx, by), score in sorted(listed.items(), key=lambda place: (-place[1], place[0][1], place[0][0])):
                if len(taken) >= limit:
                    break
                suppressor = next((t for t in taken if abs(t[0] - bx) <= half_x and abs(t[1] - by) <= half_y), None)
                if suppressor is None:
                    taken.append((bx, by))
                else:
                    discarded.append(((bx, by), suppressor))
            for (bx, by), (sx, sy) in discarded:
                # It may have hidden a place of its own inside its box, where the question it was listed in could not
                # show it; outside the box of what discards it, that place is an EAB peak.
                todo += clipped(_without([box(bx, by)], box(sx, sy)))
                while todo:
                    px, py, pw, ph = todo.pop()
                    if (px, py, pw, ph) in asked:
                        continue
                    asked.add((px, py, pw, ph))
                    for score, ax, ay in self._results(screen, template, mask, (x + px, y + py, pw + tw - 1, ph + th - 1), threshold):
                        if score >= threshold and (ax - x, ay - y) not in listed:
                            bx2, by2 = ax - x, ay - y
                            listed[bx2, by2] = score
                            todo += clipped(_without([(bx2 - reach_x, by2 - reach_y, 2 * reach_x + 1, 2 * reach_y + 1)], box(bx2, by2)))
        except _Cannot:
            return CANNOT
        if not taken:
            return []
        if mask is not None and any(_colour_term(screen[y + by:y + by + th, x + bx:x + bx + tw], template, mask) < threshold
                                   for bx, by in taken):
            return CANNOT
        return [(listed[bx, by], x + bx, y + by) for bx, by in taken]
    def _quick_places(self, screen, template, x, y, w, h, threshold, right, bottom):
        """(score, x, y) relative to the region of every place at or above the threshold the quick way finds. The region
        at half resolution is asked once with the template at half resolution; about twice every place that scores
        HALF_KEEP there, a window of the template and HALF_REACH pixels is asked at full resolution. What the half
        look does not score HALF_KEEP is not found: the way's one assumption."""
        th, tw = template.shape[:2]
        crop = self._half_crop(screen, (x, y, w, h))
        self.halves += 1
        found = {}
        for score, cx, cy in self._results(crop, self._small_of(template), None, (0, 0, crop.shape[1], crop.shape[0]), HALF_KEEP):
            if score < HALF_KEEP:
                continue
            bx = min(max(0, 2 * (x // 2 + cx) - x - HALF_REACH), max(0, right - 1 - 2 * HALF_REACH))
            by = min(max(0, 2 * (y // 2 + cy) - y - HALF_REACH), max(0, bottom - 1 - 2 * HALF_REACH))
            for found_score, ax, ay in self._results(screen, template, None, (x + bx, y + by, tw + 2 * HALF_REACH, th + 2 * HALF_REACH), threshold):
                if found_score >= threshold:
                    found[ax - x, ay - y] = found_score
        return [(score, bx, by) for (bx, by), score in found.items()]

    def _half_crop(self, screen, region):
        """The region of the screen at half resolution: the screen's half is made once while it is the screen asked
        about, and each region's crop of it once."""
        if self._half[0] is not screen:
            self._half = (screen, half_of(screen), {})
        x, y, w, h = region
        box = (x // 2, y // 2, (x + w) // 2, (y + h) // 2)
        crop = self._half[2].get(box)
        if crop is None:
            small = self._half[1]
            crop = self._half[2][box] = np.ascontiguousarray(small[box[1]:box[3], box[0]:box[2]])
        return crop

    def _small_of(self, template):
        """The template at half resolution, made once."""
        kept = self._small.get(id(template))
        if kept is None or kept[0] is not template:
            kept = self._small[id(template)] = (template, half_of(template))
        return kept[1]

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
        if self.failed or self._recognize is None or self.directory is None:
            raise _Cannot
        name = self._named(template, mask)
        if name is None:
            raise _Cannot
        x, y, w, h = (int(value) for value in rect)
        from maa.pipeline import JTemplateMatch
        # Only the region's pixels are sent; the framework is told the region is the whole of the image.
        param = JTemplateMatch(template=[name], threshold=[float(threshold)], green_mask=mask is not None,
                               roi=(0, 0, w, h), order_by='Score')
        crop = np.ascontiguousarray(screen[y:y + h, x:x + w])
        started = time.perf_counter()
        try:
            detail = self._recognize(param, crop)
            results = getattr(detail, 'all_results', None)
            if results is None:
                raise RuntimeError('the framework did not run the recognition')
            places = [(float(result.score), x + int(result.box[0]), y + int(result.box[1])) for result in results]
        except Exception as exc:  # noqa: BLE001 - the framework's failure must not end the script
            logger.warning('MaaFramework 매처에 묻지 못했습니다 (%s: %s). 이 뒤로는 NumPy로 찾습니다.', type(exc).__name__, exc)
            self.failed = True
            raise _Cannot from exc
        finally:
            self.questions += 1
            self.seconds += time.perf_counter() - started
        if self.questions == 1:
            logger.info('화면 찾기: MaaFramework 매처로 찍습니다 (호스트의 프레임워크에 영역만 잘라 묻습니다)')
        if self.questions == REPORT:
            logger.info('화면 찾기: MaaFramework 매처, 한 번에 평균 %.2f ms', self.seconds / self.questions * 1000)
        return places

    def _named(self, template, mask):
        """The PNG the framework knows (template, mask) by, under the resource's image folder, written the first time;
        None for a masked template with a kept pixel of the exclusion colour. _Cannot when it cannot be written."""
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
            name = self._names[digest] = f'{CACHE}/{digest}.png'
            path = self.directory / 'image' / name
            if not path.exists():
                try:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(cv.imencode_png(pixels))
                except OSError as exc:
                    del self._names[digest]
                    logger.warning('매처용 템플릿을 쓰지 못했습니다 (%s). 이 뒤로는 NumPy로 찾습니다.', exc)
                    self.failed = True
                    raise _Cannot from exc
        return name

def resource_folder():
    """The project's resource folder, from where this module lies (agent/eabmobile/maa/): on a device the agent's
    working folder holds the same layout."""
    return Path(__file__).resolve().parents[3] / 'resource'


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
    return NativeMatcher(directory or resource_folder())
