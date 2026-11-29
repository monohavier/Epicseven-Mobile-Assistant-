"""Template matching as EAB's chaos package does it, in NumPy.

The rules are EAB's (ImageMatcher.match_template, template_masks.py, NodeObserver.matches,
RecruitmentObserver._find_template); the arithmetic is OpenCV 4.8.1's, the version EAB pins:
- TM_CCOEFF_NORMED on BGR: the zero-mean correlation of each channel, summed, over the windows' variances.
- With a mask (binary): mean, variance and numerator are taken over the mask's pixels; a window without
  variance gives NaN, which EAB turns into -1 (without a mask such a window scores 0).
- Masked TM_SQDIFF: the squared difference summed over the mask's pixels and the three channels.

The score map is computed here rather than asked from MaaFramework: its TemplateMatch returns peaks under a wider
suppression than EAB's half-template window, and EAB's rules need the map itself (exactly one peak, the best peak,
the top-most of several). Correlations go through one FFT of each image plane they need; the sums of unmasked
windows are exact (cumulative sums).

Two things keep a map cheap without touching its arithmetic: every transform is sized to the next number made of
the factors 2, 3 and 5 (a transform of a size like 1283 takes five times longer than one of 1296), and the three
channels of a BGR correlation are done on three threads (NumPy's transform lets go of the interpreter while it runs).
"""
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from . import cv


_SMOOTH = {}


def _smooth(size):
    """The first number at least `size` whose only prime factors are 2, 3 and 5."""
    if size not in _SMOOTH:
        candidate = size
        while True:
            rest, smooth = candidate, True
            for factor in (2, 3, 5):
                while rest % factor == 0:
                    rest //= factor
            if rest == 1:
                break
            candidate += 1
        _SMOOTH[size] = candidate
    return _SMOOTH[size]


_POOL = None


def _pool():
    """Three worker threads for the channels of a BGR correlation."""
    global _POOL
    if _POOL is None:
        _POOL = ThreadPoolExecutor(3)
    return _POOL


def _channels(work, count):
    """work(channel) for every channel, on the threads of the pool when there are several."""
    if count == 1:
        return [work(0)]
    return list(_pool().map(work, range(count)))


def _correlations(image, kernels, th, tw):
    """corr(image, kernel) for every kernel of size (th, tw), the valid part: the positions where the kernel lies
    inside the image. The image's spectrum is computed once."""
    height, width = image.shape
    size = (_smooth(height + th - 1), _smooth(width + tw - 1))
    spectrum = np.fft.rfft2(image, size)
    out = []
    for kernel in kernels:
        full = np.fft.irfft2(spectrum * np.fft.rfft2(kernel[::-1, ::-1], size), size)
        out.append(full[th - 1:height, tw - 1:width])
    return out


def _box_sums(plane, th, tw):
    """Exact sums of every (th, tw) window of a plane, through cumulative sums."""
    cumulative = np.cumsum(np.cumsum(plane, axis=0, dtype=np.float64), axis=1)
    padded = np.pad(cumulative, ((1, 0), (1, 0)))
    return padded[th:, tw:] - padded[:-th, tw:] - padded[th:, :-tw] + padded[:-th, :-tw]


TIE = 9  # scores are rounded to this many decimals before a peak is taken: patches that are the same up to the
          # arithmetic's noise (1e-15 or so) score the same, and the one read first is taken first, on every screen

FLAT = 1e-13  # a masked window whose variance is this small a share of the largest square sum of its channel's map is
              # flat: the FFT sums carry some 1e-16 of that scale as noise, while one 8-bit pixel off by one in a
              # window makes a variance near 1, a share of 1e-11 even over a whole 1280x720 screen


def _planes(array):
    """A grey or BGR array as float64 with a channel axis, and its template size."""
    array = np.asarray(array, np.float64)
    if array.ndim == 2:
        array = array[:, :, None]
    return array


def ncc_map(image, template, mask=None):
    """cv2.matchTemplate(image, template, TM_CCOEFF_NORMED), with `mask` its masked variant, for 8-bit BGR or grey.

    numerator   = sum over the channels of the correlation of the image with the centred template
    denominator = sqrt(sum over the channels of the window's variance) x sqrt(sum of the centred template's square)
    where the mean and the variance of a window are those of its pixels under the mask (all of them without one).
    """
    data, reference = _planes(image), _planes(template)
    th, tw, channels = reference.shape[0], reference.shape[1], reference.shape[2]
    keep = np.ones((th, tw), bool) if mask is None else np.asarray(mask, bool)
    count = th * tw if mask is None else int(keep.sum())
    if mask is None:
        mean = reference.mean(axis=(0, 1))
    else:
        mean = (reference * keep[..., None]).sum(axis=(0, 1)) / count
    centred = (reference - mean) * keep[..., None]
    def work(channel):
        """This channel's share of the numerator and of the variance, at every position."""
        plane = data[..., channel]
        if mask is None:
            total = _box_sums(plane, th, tw)
            square = _box_sums(plane * plane, th, tw)
            numerator = _correlations(plane, [centred[:, :, channel]], th, tw)[0]
        else:
            weights = keep.astype(np.float64)
            total = _correlations(plane, [weights], th, tw)[0]
            square = _correlations(plane * plane, [weights], th, tw)[0]
            products = _correlations(plane, [reference[:, :, channel] * keep], th, tw)[0]
            numerator = products - mean[channel] * total
        below = np.maximum(square - total * total / count, 0.0)   # exact without a mask
        if mask is not None:   # the FFT sums are not exact: a flat window is told by how small its variance is
            below = np.where(below > FLAT * (square.max() if square.size else 0.0), below, 0.0)
        return numerator, below

    parts = _channels(work, channels)
    numerator = sum(part[0] for part in parts)
    variance = sum(part[1] for part in parts)
    denominator = np.sqrt(variance) * np.sqrt(float((centred * centred).sum()))
    out = np.zeros(denominator.shape)
    valid = denominator > 0
    out[valid] = numerator[valid] / denominator[valid]
    if mask is not None:
        out[~valid] = np.nan
    return out


def sqdiff_map(image, template, mask):
    """cv2.matchTemplate(image, template, TM_SQDIFF, mask=mask) for a binary mask: the squared difference summed
    over the mask's pixels and the channels."""
    data, reference = _planes(image), _planes(template)
    th, tw = reference.shape[:2]
    keep = np.asarray(mask, bool)
    weights = keep.astype(np.float64)
    total = _correlations((data * data).sum(axis=2), [weights], th, tw)[0]

    def work(channel):
        products = _correlations(data[..., channel], [reference[:, :, channel] * keep], th, tw)[0]
        return 2.0 * products - float((reference[:, :, channel] ** 2 * keep).sum())
    for part in _channels(work, data.shape[2]):
        total -= part
    return total


def score_map(sample, template, mask=None, shape_only=False):
    """EAB's ImageMatcher.match_template. No mask: TM_CCOEFF_NORMED. A mask: the lesser of the shape score and
    1 - sqrt(SQDIFF / (mask pixels x 3)) / 255. shape_only: the grey correlation under the mask. NaN is -1."""
    if shape_only:
        shape = ncc_map(cv.bgr2gray(sample), cv.bgr2gray(template), mask)
        return np.where(np.isnan(shape), -1.0, shape)
    if mask is None:
        return ncc_map(sample, template)
    shape = ncc_map(sample, template, mask)
    colour = 1 - np.sqrt(np.maximum(sqdiff_map(sample, template, mask), 0) / (int(np.asarray(mask).sum()) * 3)) / 255
    return np.minimum(np.where(np.isnan(shape), -1.0, shape), colour)


def color_error(sample, template, mask=None):
    """EAB template_masks.color_error: the mean absolute BGR difference, over the mask's pixels, / 255."""
    delta = np.abs(sample.astype(np.float32) - template[:, :, :3].astype(np.float32)).mean(axis=2)
    if mask is not None:
        delta = delta[np.asarray(mask, bool)]
    return float(delta.mean() / 255)


def matches_fixed_mask(sample, template, mask, threshold, max_error):
    """EAB template_masks.matches_fixed_mask: a masked template compared where it lies, without a search. The
    mean absolute error must be within max_error, 1 - RMSE/255 and the zero-mean cosine of every channel must
    reach the threshold."""
    keep = np.asarray(mask, bool)
    actual = sample[keep].astype(np.float32)
    reference = template[:, :, :3][keep].astype(np.float32)
    difference = actual - reference
    error = float(np.abs(difference).mean() / 255)
    color = 1 - float(np.sqrt(np.square(difference).mean()) / 255)
    if error > max_error or color < threshold:
        return False
    actual = actual - actual.mean(axis=0)
    reference = reference - reference.mean(axis=0)
    denominator = float(np.sqrt(np.square(actual).sum() * np.square(reference).sum()))
    if denominator <= 0:
        return False
    return float((actual * reference).sum()) / denominator >= threshold


def candidates(scores, threshold):
    """(score, x, y) of every position of a score map at or above `threshold`, rounded as peaks are taken, the
    highest first and of equal scores in reading order: all a taking of peaks needs of the map."""
    scores = np.round(scores, TIE)
    ys, xs = np.nonzero(scores >= threshold)
    order = np.lexsort((xs, ys, -scores[ys, xs]))
    return [(float(scores[ys[i], xs[i]]), int(xs[i]), int(ys[i])) for i in order]


def take_peaks(candidates, tw, th, limit=100):
    """Yields (score, x, y) of the peaks among `candidates` (as `candidates` gives them), the highest first, as EAB's
    loops take them: after one, the half-template window around it (rows y-th//2 .. y+th//2, columns x-tw//2 ..
    x+tw//2) is out of the running; at most `limit`. Of equal scores the first in reading order is taken."""
    taken = []
    for score, x, y in candidates:
        if any(abs(px - x) <= tw // 2 and abs(py - y) <= th // 2 for px, py in taken):
            continue
        taken.append((x, y))
        yield score, x, y
        if len(taken) >= limit:
            return


def peaks(scores, threshold, tw, th, limit=100):
    """Yields (score, x, y) of the peaks at or above `threshold`, the highest first, as EAB's loops take them: after
    one, the half-template window around it (rows y-th//2 .. y+th//2, columns x-tw//2 .. x+tw//2) is out of the
    running; at most `limit`. Of equal scores the first in reading order is taken. `scores` is left as it is. (EAB
    leaves the order of equal peaks to OpenCV's rounding, which differs from screen to screen.)"""
    yield from take_peaks(candidates(scores, threshold), tw, th, limit)


def search(screen, template, mask, region, threshold=.9, max_error=.055):
    """EAB NodeObserver.matches, and with what it leaves of the map: (the boxes (x, y, tw, th) in `region` of
    `screen` where `template` is found, the candidates (score, x, y) on the screen that the peaks were taken from, or
    [] for a comparison in place). A box is a peak of the score map at or above the threshold whose colour error is
    within max_error, the highest first. A masked template in a region of its own size is compared in place, without a
    search. Outside the screen, or in a region smaller than the template: nothing."""
    x, y, w, h = (int(value) for value in region)
    th, tw = template.shape[:2]
    if x < 0 or y < 0 or x + w > screen.shape[1] or y + h > screen.shape[0] or w < tw or h < th:
        return [], []
    sample = screen[y:y + h, x:x + w]
    if mask is not None and (h, w) == (th, tw):
        return ([(x, y, tw, th)] if matches_fixed_mask(sample, template, mask, threshold, max_error) else []), []
    kept = candidates(score_map(sample, template, mask), threshold)
    found = []
    for _, mx, my in take_peaks(kept, tw, th):
        if color_error(sample[my:my + th, mx:mx + tw], template, mask) <= max_error:
            found.append((x + mx, y + my, tw, th))
    return found, [(score, x + mx, y + my) for score, mx, my in kept]


def matches(screen, template, mask, region, threshold=.9, max_error=.055):
    """EAB NodeObserver.matches: the boxes (x, y, tw, th) in `region` of `screen` where `template` is found: a peak
    of the score map at or above the threshold whose colour error is within max_error, the highest first. A masked
    template in a region of its own size is compared in place, without a search. Outside the screen, or in a
    region smaller than the template: nothing."""
    return search(screen, template, mask, region, threshold, max_error)[0]


def sample_of(screen, template, region):
    """(x, y, sample) of a search region, or None when it leaves the screen or cannot hold the template: the only
    pixels a search of it reads."""
    x, y, w, h = (int(value) for value in region)
    th, tw = template.shape[:2]
    if x < 0 or y < 0 or x + w > screen.shape[1] or y + h > screen.shape[0] or w < tw or h < th:
        return None
    return x, y, screen[y:y + h, x:x + w]


def find_unique(screen, template, mask, region, threshold=.9, max_error=.09):
    """EAB RecruitmentObserver._find_template for a generic marker: the best peak of `region` when its score reaches
    the threshold, its colour error is within max_error, and no second peak reaches the threshold (another hit
    would make the target ambiguous). Otherwise None."""
    place = sample_of(screen, template, region)
    if place is None:
        return None
    x, y, sample = place
    th, tw = template.shape[:2]
    if mask is not None and sample.shape[:2] == (th, tw):
        return (x, y, tw, th) if matches_fixed_mask(sample, template, mask, threshold, max_error) else None
    taken = peaks(score_map(sample, template, mask), threshold, tw, th)
    first = next(taken, None)
    if first is None or color_error(sample[first[2]:first[2] + th, first[1]:first[1] + tw], template, mask) > max_error:
        return None
    return None if next(taken, None) is not None else (x + first[1], y + first[2], tw, th)


def find_best(screen, template, mask, region, threshold=.9, leave_out=None):
    """EAB RecruitmentObserver._find_template for a role icon: the best peak of `region` if it reaches the
    threshold, whatever its colour (repeated icons are expected, and a background colour must not reject one).
    `leave_out` (x, y, w, h on the screen) is not searched: a window touching it is out of the running."""
    place = sample_of(screen, template, region)
    if place is None:
        return None
    x, y, sample = place
    th, tw = template.shape[:2]
    if mask is not None and sample.shape[:2] == (th, tw):
        return (x, y, tw, th) if matches_fixed_mask(sample, template, mask, threshold, .09) else None
    scores = score_map(sample, template, mask)
    if leave_out is not None:
        px, py, pw, ph = (int(value) for value in leave_out)
        left, top = max(0, px - x - tw + 1), max(0, py - y - th + 1)
        right, bottom = min(scores.shape[1], px + pw - x), min(scores.shape[0], py + ph - y)
        if right > left and bottom > top:
            scores[top:bottom, left:right] = -1
    index = int(np.argmax(scores))
    if float(scores.flat[index]) < threshold:
        return None
    my, mx = divmod(index, scores.shape[1])
    return (x + mx, y + my, tw, th)


def find_portrait(screen, looks, region, threshold=.9, max_error=.09):
    """EAB RecruitmentObserver._find_template for a portrait: every peak of every look of the hero (several owned
    copies are interchangeable), the one highest on the screen, and of those the left-most. None without a peak."""
    place = sample_of(screen, looks[0], region)
    if place is None:
        return None
    x, y, sample = place
    th, tw = looks[0].shape[:2]
    candidates = []
    for look in looks:
        for _, mx, my in peaks(score_map(sample, look), threshold, tw, th):
            if color_error(sample[my:my + th, mx:mx + tw], look) <= max_error:
                candidates.append((x + mx, y + my, tw, th))
    return min(candidates, key=lambda bounds: (bounds[1], bounds[0])) if candidates else None


def resized(template, scale):
    """cv2.resize(template, None, fx=scale, fy=scale): the size EAB searches a template at when it is not the screen's."""
    return template if scale == 1 else cv.resize_linear(template, scale, scale)
