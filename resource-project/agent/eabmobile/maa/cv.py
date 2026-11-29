"""The OpenCV operations EAB's exploration observer uses, in NumPy only (the Android agent has no OpenCV).

Each function follows OpenCV 4.8.1's reference arithmetic, so EAB's thresholds carry over unchanged. Grayscale,
HSV and the linear resize are bit-for-bit the same; the rest agree with OpenCV on EAB's real captures
(docs/TEST_REPORT.md).
"""
import struct
import zlib

import numpy as np

# cvtColor(BGR2GRAY): BT.601 weights scaled by 2^15 (they sum to 32768), rounded with +2^14.
_GRAY = (3735, 19235, 9798)  # B, G, R

# cvtColor(BGR2HSV): hsv_shift = 12; the tables are cvRound((255 << 12) / v) and cvRound((180 << 12) / (6 * diff)).
_SDIV = np.zeros(256, dtype=np.int64)
_HDIV = np.zeros(256, dtype=np.int64)
_SDIV[1:] = np.rint((255 << 12) / np.arange(1, 256))
_HDIV[1:] = np.rint((180 << 12) / (6.0 * np.arange(1, 256)))

RESIZE_BITS = 11  # INTER_RESIZE_COEF_BITS
_RESIZE_SCALE = 1 << RESIZE_BITS




def bgr2gray(bgr):
    """cv2.cvtColor(bgr, COLOR_BGR2GRAY) for 8-bit images."""
    data = bgr[..., :3].astype(np.int32)
    blue, green, red = _GRAY
    return ((data[..., 0] * blue + data[..., 1] * green + data[..., 2] * red + 16384) >> 15).astype(np.uint8)


def bgr2hsv(bgr):
    """cv2.cvtColor(bgr, COLOR_BGR2HSV) for 8-bit images: H in 0..179, S and V in 0..255."""
    data = bgr[..., :3].astype(np.int32)
    blue, green, red = data[..., 0], data[..., 1], data[..., 2]
    value = np.maximum(np.maximum(blue, green), red)
    lowest = np.minimum(np.minimum(blue, green), red)
    diff = value - lowest
    # -1 where V equals R (G equals R), i.e. where the hue sector formula must switch.
    at_red = np.where(value == red, -1, 0)
    at_green = np.where(value == green, -1, 0)
    saturation = (diff * _SDIV[value] + (1 << 11)) >> 12
    hue = (at_red & (green - blue)) + (~at_red & ((at_green & (blue - red + 2 * diff))
                                                  + ((~at_green) & (red - green + 4 * diff))))
    hue = (hue * _HDIV[diff] + (1 << 11)) >> 12
    hue += np.where(hue < 0, 180, 0)
    return np.stack((hue, saturation, value), axis=-1).astype(np.uint8)


def in_range(hsv, lower, upper):
    """cv2.inRange(hsv, lower, upper) as a boolean mask: every channel inside its closed range."""
    data = hsv[..., :3].astype(np.int32)
    return ((data >= np.asarray(lower, np.int32)) & (data <= np.asarray(upper, np.int32))).all(axis=-1)


def sobel3(gray):
    """cv2.Sobel(gray, CV_16S, 1, 0, ksize=3) and (0, 1, ksize=3) with BORDER_REPLICATE, as Canny computes them."""
    padded = np.pad(gray, 1, mode='edge').astype(np.int32)
    rows = padded[:-2, :] + 2 * padded[1:-1, :] + padded[2:, :]
    dx = rows[:, 2:] - rows[:, :-2]
    columns = padded[:, :-2] + 2 * padded[:, 1:-1] + padded[:, 2:]
    dy = columns[2:, :] - columns[:-2, :]
    return dx.astype(np.int16), dy.astype(np.int16)


def canny(gray, low, high):
    """cv2.Canny(gray, low, high): Sobel 3x3, L1 gradient, thinning, double threshold with hysteresis."""
    low, high = int(np.floor(min(low, high))), int(np.floor(max(low, high)))
    dx, dy = sobel3(gray)
    magnitude = np.abs(dx.astype(np.int32)) + np.abs(dy.astype(np.int32))
    height, width = magnitude.shape
    # OpenCV pads the magnitude with zeros (a ring buffer with zeroed ends); the map gets 1 outside the image.
    padded = np.zeros((height + 2, width + 2), dtype=np.int32)
    padded[1:-1, 1:-1] = magnitude
    here = padded[1:-1, 1:-1]
    left, right = padded[1:-1, :-2], padded[1:-1, 2:]
    up, down = padded[:-2, 1:-1], padded[2:, 1:-1]
    up_left, up_right = padded[:-2, :-2], padded[:-2, 2:]
    down_left, down_right = padded[2:, :-2], padded[2:, 2:]

    x = np.abs(dx.astype(np.int32))
    y = np.abs(dy.astype(np.int32)) << 15
    tg22x = x * 13573  # tan(22.5 degrees) in 1<<16 units
    candidate = magnitude > low
    horizontal = y < tg22x                       # horizontal gradient: compare with the left and right neighbours
    vertical = y > tg22x + (x << 16)             # vertical gradient: compare above and below
    diagonal = ~(horizontal | vertical)
    step = np.where((dx.astype(np.int32) ^ dy.astype(np.int32)) < 0, -1, 1)
    keep = horizontal & (here > left) & (here >= right)
    keep |= vertical & (here > up) & (here >= down)
    # dx and dy of opposite signs: the diagonal runs from the lower left to the upper right.
    neg, pos = step < 0, step > 0
    keep |= diagonal & neg & (here > up_right) & (here > down_left)
    keep |= diagonal & pos & (here > up_left) & (here > down_right)
    keep &= candidate

    strong = keep & (magnitude > high)
    weak = keep & ~(magnitude > high)
    return (strong | connected_to(strong, weak)).astype(np.uint8) * 255


def connected_to(strong, weak):
    """The weak pixels that are 8-connected to a strong pixel through weak pixels."""
    if not strong.any() or not weak.any():
        return np.zeros_like(strong)
    labels, count = label(strong | weak, connectivity=8)
    roots = np.zeros(count + 1, dtype=bool)
    roots[labels[strong]] = True
    return roots[labels] & weak


def dilate(mask, ksize):
    """cv2.dilate(mask, np.ones((ksize, ksize))) with the default (reflect-101) border: a square maximum filter."""
    radius = ksize // 2
    padded = np.pad(mask, radius, mode='symmetric')
    height, width = mask.shape
    out = np.zeros((height, width), dtype=mask.dtype)
    for i in range(ksize):
        for j in range(ksize):
            np.maximum(out, padded[i:i + height, j:j + width], out=out)
    return out


def _linear_tab(size, fx):
    """OpenCV's INTER_LINEAR weights for cv::resize(image, None, fx=fx): the unclamped source index and the
    11-bit taps of every target pixel. cv::resize keeps the fx it was given, so the scale is 1 / fx in double."""
    target = int(np.rint(size * fx))
    position = ((np.arange(target, dtype=np.float64) + 0.5) * (1.0 / fx) - 0.5).astype(np.float32)
    source = np.floor(position).astype(np.int64)
    fraction = (position - source.astype(np.float32)).astype(np.float32)
    return source, np.rint(np.stack(((np.float32(1) - fraction) * _RESIZE_SCALE,
                                     fraction * _RESIZE_SCALE), axis=-1)).astype(np.int64)


def resize_linear(image, fx, fy):
    """cv2.resize(image, None, fx=fx, fy=fy) (the default INTER_LINEAR) for 8-bit 1- or 3-channel images.

    OpenCV filters the rows first with 11-bit weights into ints, then combines two such rows as
    ((b0 * (s0 >> 4)) >> 16 + (b1 * (s1 >> 4)) >> 16 + 2) >> 2. At the borders the two axes are not treated
    alike: a row of targets whose source column falls outside gets that edge column with weight 2048, while
    outside source rows are only clipped to the edge row and keep the weights they were given.
    """
    height, width = image.shape[:2]
    channels = image.shape[2] if image.ndim == 3 else 1
    data = image.reshape(height, width, channels).astype(np.int64)
    x_source, x_weight = _linear_tab(width, fx)
    y_source, y_weight = _linear_tab(height, fy)
    out_width, out_height = x_source.size, y_source.size
    clamped = (x_source < 0) | (x_source + 1 >= width)
    column = np.clip(x_source, 0, width - 1)
    rows = data[:, column, :] * np.where(clamped, _RESIZE_SCALE, x_weight[:, 0])[None, :, None]
    rows[:, ~clamped, :] += data[:, column[~clamped] + 1, :] * x_weight[~clamped, 1][None, :, None]
    first = rows[np.clip(y_source, 0, height - 1)]
    second = rows[np.clip(y_source + 1, 0, height - 1)]
    top = (y_weight[:, 0][:, None, None] * (first >> 4)) >> 16
    bottom = (y_weight[:, 1][:, None, None] * (second >> 4)) >> 16
    out = np.clip((top + bottom + 2) >> 2, 0, 255).astype(np.uint8)
    return out if channels > 1 else out[..., 0]


def resize_area_half(image):
    """cv2.resize(image, None, fx=0.5, fy=0.5, interpolation=INTER_AREA) for 8-bit images: the mean of each 2x2 block."""
    height, width = image.shape[:2]
    height -= height % 2
    width -= width % 2
    data = image[:height, :width].astype(np.int32)
    total = data[0::2, 0::2] + data[1::2, 0::2] + data[0::2, 1::2] + data[1::2, 1::2]
    return ((total + 2) >> 2).astype(np.uint8)


def half_mask(mask):
    """The mask of a 2x2-averaged image: a pixel counts when at least half of its four sources did."""
    mask = np.asarray(mask, dtype=bool)
    height, width = mask.shape
    height -= height % 2
    width -= width % 2
    count = mask[:height, :width].astype(np.int32).reshape(height // 2, 2, width // 2, 2).sum(axis=(1, 3))
    return count >= 2


def _gaussian_kernel(size, sigma=0.0):
    """cv2.getGaussianKernel(size, sigma) as float32: sigma 0 picks 0.3 * ((size - 1) * 0.5 - 1) + 0.8."""
    if sigma <= 0:
        sigma = 0.3 * ((size - 1) * 0.5 - 1) + 0.8
    center = size // 2
    offsets = np.arange(size, dtype=np.float64) - center
    kernel = np.exp(-(offsets ** 2) / (2.0 * sigma * sigma))
    kernel /= kernel.sum()
    return kernel.astype(np.float32)


def gaussian_blur(image, ksize):
    """cv2.GaussianBlur(float32 image, (ksize, ksize), 0) with BORDER_REPLICATE: separable, symmetric taps."""
    kernel = _gaussian_kernel(ksize).astype(np.float64)
    half = ksize // 2
    padded = np.pad(image.astype(np.float64), half, mode='edge')

    def pass_axis(data, axis):
        moved = np.moveaxis(data, axis, -1)
        size = moved.shape[-1]
        out = kernel[half] * moved
        for k in range(1, half + 1):
            out[..., k:size - k] += kernel[half + k] * (moved[..., :size - 2 * k] + moved[..., 2 * k:])
        return np.moveaxis(out, -1, axis)

    blurred = pass_axis(pass_axis(padded, 0), 1)
    return blurred[half:half + image.shape[0], half:half + image.shape[1]].astype(np.float32)


def adaptive_threshold(gray, block_size=11, c=2):
    """cv2.adaptiveThreshold(gray, 255, ADAPTIVE_THRESH_GAUSSIAN_C, THRESH_BINARY, block_size, c)."""
    mean = gaussian_blur(gray.astype(np.float32), block_size)
    threshold = np.rint(mean).astype(np.int64)  # convertTo(CV_8U) rounds half to even
    return (gray.astype(np.int64) > threshold - int(np.ceil(c))).astype(np.uint8) * 255


def label(mask, connectivity=8):
    """Connected components of a boolean mask as OpenCV numbers them (background 0, then first-seen order).

    Runs of set pixels per row are joined across neighbouring rows with a union-find, so the cost follows the
    number of runs, not the number of pixels.
    """
    mask = np.asarray(mask, dtype=bool)
    height, width = mask.shape
    padded = np.zeros((height, width + 2), dtype=bool)
    padded[:, 1:-1] = mask
    transitions = padded[:, 1:].astype(np.int8) - padded[:, :-1].astype(np.int8)
    parent = [0]

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    labels = np.zeros((height, width), dtype=np.int32)
    previous = []  # (start, end, label) of the runs on the row above
    for row in range(height):
        starts = np.flatnonzero(transitions[row] == 1)
        if starts.size == 0:
            previous = []
            continue
        ends = np.flatnonzero(transitions[row] == -1)
        current = []
        reach = 1 if connectivity == 8 else 0
        index = 0
        for start, end in zip(starts.tolist(), ends.tolist()):
            name = len(parent)
            parent.append(name)
            # Union with every run above that touches this one (or lies within one pixel for 8-connectivity).
            while index < len(previous) and previous[index][1] <= start - reach:
                index += 1
            scan = index
            while scan < len(previous) and previous[scan][0] < end + reach:
                other = find(previous[scan][2])
                if other != find(name):
                    parent[other] = find(name)
                scan += 1
            labels[row, start:end] = name
            current.append((start, end, name))
        previous = current
    roots = np.array([find(i) for i in range(len(parent))], dtype=np.int32)
    used = np.flatnonzero(np.bincount(roots[labels.ravel()], minlength=len(parent)) > 0)
    used = used[used != 0]  # label 0 is the background
    renumber = np.zeros(len(parent), dtype=np.int32)
    renumber[used] = np.arange(1, len(used) + 1)
    return renumber[roots[labels]], int(len(used))


def component_boxes(mask, connectivity=8):
    """(x, y, w, h, area) of every connected component, in first-seen order.

    OpenCV numbers components in the same first-seen scan order; only the set of boxes matters to EAB anyway.
    """
    labels, count = label(mask, connectivity)
    if count == 0:
        return []
    ys, xs = np.nonzero(labels)
    order = labels[ys, xs]
    areas = np.bincount(order, minlength=count + 1)
    min_x = np.full(count + 1, mask.shape[1], dtype=np.int64)
    max_x = np.full(count + 1, -1, dtype=np.int64)
    min_y = np.full(count + 1, mask.shape[0], dtype=np.int64)
    max_y = np.full(count + 1, -1, dtype=np.int64)
    np.minimum.at(min_x, order, xs)
    np.maximum.at(max_x, order, xs)
    np.minimum.at(min_y, order, ys)
    np.maximum.at(max_y, order, ys)
    return [(int(min_x[i]), int(min_y[i]), int(max_x[i] - min_x[i] + 1), int(max_y[i] - min_y[i] + 1),
             int(areas[i])) for i in range(1, count + 1)]


def contour_boxes(mask, mode='external'):
    """cv2.findContours(mask, RETR_EXTERNAL or RETR_TREE, CHAIN_APPROX_SIMPLE) + cv2.boundingRect, as (x, y, w, h).

    Outer borders are the 8-connected components of the mask. Under RETR_TREE OpenCV also returns a border for
    every hole (a 4-connected background region that does not touch the image border); its pixels are the
    foreground around the hole, so its rectangle is the hole grown by one pixel on every side.
    """
    mask = np.asarray(mask, dtype=bool)
    outer = [box[:4] for box in component_boxes(mask, 8)]
    if mode == 'external':
        return outer
    height, width = mask.shape
    # The background is padded with more background, so that everything that reaches the image border
    # becomes one component; what is left of the background is exactly the holes.
    background = np.ones((height + 2, width + 2), dtype=bool)
    background[1:-1, 1:-1] = ~mask
    labels, _ = label(background, 4)
    holes = component_boxes(~mask & (labels[1:-1, 1:-1] != labels[0, 0]), 4)
    return outer + [(x - 1, y - 1, w + 2, h + 2) for x, y, w, h, _ in holes]


def correlate(image, template):
    """cv2.matchTemplate(image, template, TM_CCORR) for float images: sums of products at every offset."""
    image, template = np.asarray(image, np.float64), np.asarray(template, np.float64)
    height, width = image.shape
    th, tw = template.shape
    size = (height + th - 1, width + tw - 1)
    flipped = np.fft.rfft2(image[::-1, ::-1], size)
    spectrum = np.fft.rfft2(template, size)
    full = np.fft.irfft2(flipped * spectrum, size)
    return full[th - 1:height, tw - 1:width][::-1, ::-1]


def imencode_png(image):
    """An 8-bit BGR image as the bytes of a PNG file (RGB, one filter byte a row, no interlace): what MaaFramework reads
    for a template. The pixels come back exactly; only the arrangement is MaaFramework's (BGR is PNG's RGB reversed)."""
    image = np.asarray(image, np.uint8)
    height, width, channels = image.shape
    rows = np.empty((height, 1 + width * channels), np.uint8)
    rows[:, 0] = 0   # the filter of every row: none
    rows[:, 1:] = np.ascontiguousarray(image[..., ::-1]).reshape(height, width * channels)

    def chunk(tag, body):
        return struct.pack('>I', len(body)) + tag + body + struct.pack('>I', zlib.crc32(tag + body) & 0xffffffff)

    header = struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)   # 8 bits, colour type 2 (RGB)
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header) + chunk(b'IDAT', zlib.compress(rows.tobytes(), 6)) + chunk(b'IEND', b'')


def with_green_mask(image, mask):
    """(`image` with every excluded pixel pure green, whether a kept pixel is pure green too). MaaFramework's green_mask
    takes exactly the pure-green pixels of a template as excluded; a kept pixel of that colour would be excluded too,
    and the caller must not ask the framework for such a template."""
    keep = np.asarray(mask, bool)
    masked = np.array(image, copy=True)
    masked[~keep] = (0, 255, 0)
    return masked, bool(np.all(masked[keep] == (0, 255, 0), axis=-1).any()) if keep.any() else False
