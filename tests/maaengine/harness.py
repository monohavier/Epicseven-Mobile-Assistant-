"""The real MaaFramework engine on a scripted CustomController, plus shop- and penguin-frame helpers (the event's
world is in test_event.py: it replays EAB's real minigame screens)."""
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image
from maa.controller import CustomController
from maa.pipeline import JRecognitionType
from maa.resource import Resource
from maa.tasker import Tasker
from maa.toolkit import Toolkit

ROOT = Path(__file__).resolve().parents[2]
RESOURCE = ROOT / 'resource-project' / 'resource'
AGENT = ROOT / 'resource-project' / 'agent'
DATA = AGENT / 'eabmobile' / 'maa' / 'data' / 'shop_templates.npz'
FIXTURE_ROW = Path(__file__).resolve().parent / 'fixtures' / 'friendship_sold_20261023.npz'
FIXTURE_PENGUIN = Path(__file__).resolve().parent / 'fixtures' / 'penguin_english_shop_20261024.npz'
# The user's secret shop screen of 2026-11-28 (1920x1200 with ornamental borders around a 16:9 picture), shrunk to 720P
FIXTURE_SHOP = Path(__file__).resolve().parent / 'fixtures' / 'secret_shop_kr_20261128.npz'
# The same capture shrunk to 80% with OpenCV's INTER_AREA: a device that renders the UI smaller
FIXTURE_PENGUIN_S080 = Path(__file__).resolve().parent / 'fixtures' / 'penguin_listing_s080.npz'
sys.path.insert(0, str(AGENT))

with np.load(DATA) as _arrays:
    TEMPLATES = {name: _arrays[name] for name in _arrays.files}
TEMPLATES['glyph_active'].shape  # touch one entry so a truncated archive fails here, not deep in a test
with np.load(DATA.parent / 'penguin_templates.npz') as _arrays:
    PENGUIN_TEMPLATES = {name: _arrays[name] for name in _arrays.files}

_initialised = False


def background(seed=3):
    """A dark shop-like backdrop with strong mild noise, different on every seed."""
    rng = np.random.default_rng(seed)
    base = np.empty((720, 1280, 3), np.uint8)
    base[...] = (40, 34, 30)
    return base + rng.integers(0, 50, base.shape, dtype=np.uint8)  # uint8 + uint8 stays uint8


def paint(frame, stem, x, y, scale=1.0, templates=TEMPLATES):
    """Copy template `stem` (its BGR pixels where its mask is set) into `frame` at (x, y)."""
    bgr, mask = templates[stem + '_bgr'], templates[stem + '_mask']
    pixels = np.clip(bgr.astype(np.float32) * scale, 0, 255).astype(np.uint8)
    view = frame[y:y + bgr.shape[0], x:x + bgr.shape[1]]
    view[mask] = pixels[mask]


def frame_of(image):
    from eabmobile.ports import Frame
    return Frame(1, 0.0, 1280, 720, image)


TEXT_FONTS = ('/System/Library/Fonts/Supplemental/Arial.ttf', '/System/Library/Fonts/AppleSDGothicNeo.ttc')


def text_screen(lines, seed=7, size=28):
    """A screen showing `lines` - (text, x, y) - as white text of `size` px with a dark outline on the noisy
    backdrop, and the box of each line. Latin text takes the first font, text with Hangul the second."""
    from PIL import ImageDraw, ImageFont
    fonts = [ImageFont.truetype(path, size) for path in TEXT_FONTS]

    def font_for(text):
        return fonts[0] if all(ord(character) < 0x1100 for character in text) else fonts[1]

    image = Image.fromarray(background(seed)[..., ::-1]).convert('RGB')
    draw = ImageDraw.Draw(image)
    boxes = []
    for text, x, y in lines:
        draw.text((x, y), text, font=font_for(text), fill=(255, 255, 255), stroke_width=2, stroke_fill=(0, 0, 0))
        left, top, right, bottom = draw.textbbox((x, y), text, font=font_for(text), stroke_width=2)  # absolute
        boxes.append((left, top, right - left, bottom - top))
    return np.ascontiguousarray(np.array(image)[..., ::-1]), boxes


def draw_text(image, text, x, y, size=26):
    """One line of white text with a dark outline at (x, y), the way text_screen draws its lines."""
    from PIL import ImageDraw, ImageFont
    font = ImageFont.truetype(TEXT_FONTS[0] if all(ord(character) < 0x1100 for character in text) else TEXT_FONTS[1], size)
    view = Image.fromarray(np.ascontiguousarray(image[..., ::-1]))   # the frames here are BGR; PIL draws RGB
    draw = ImageDraw.Draw(view)
    draw.text((x, y), text, font=font, fill=(255, 255, 255), stroke_width=2, stroke_fill=(0, 0, 0))
    image[...] = np.asarray(view)[..., ::-1]


from eabmobile.maa.perception import dilated  # noqa: E402

def resized(image, scale=1.3333, up_filter=Image.BILINEAR):
    """A capture MaaFramework resized to 720P: the game drew the screen at `scale` on a larger virtual display and
    the capture was scaled back with an area filter. Icons lose their fine detail; nothing moves."""
    big = Image.fromarray(image).resize((int(round(image.shape[1] * scale)), int(round(image.shape[0] * scale))), up_filter)
    return np.array(big.resize((image.shape[1], image.shape[0]), Image.BOX))


class FakeDevice(CustomController):
    """screencap() returns `frame` (or asks the scripted shop or penguin screens to render one).
    Inputs are recorded, never performed."""

    def __init__(self, frame):
        super().__init__()
        self.frame = frame
        self.shop = None
        self.penguin = None
        self.event = None
        self.inputs = []
        self.timeline = []  # (monotonic seconds, event)
        self.captures = 0
        self.fail_captures = 0
        self.on_input = None
        self.start_app_intents = []

    def connect(self): return True
    def request_uuid(self): return 'eabmobile-test-device'
    def start_app(self, intent):
        self.start_app_intents.append(intent)
        return True
    def stop_app(self, intent): return True

    def get_features(self):
        # The binding's default asks for touch down/up instead of click and swipe; we want the plain callbacks.
        return 0

    def screencap(self):
        self.captures += 1
        if self.fail_captures:
            self.fail_captures -= 1
            raise RuntimeError('simulated capture failure')
        world = self.penguin or self.shop or self.event
        return world.render() if world else self.frame.copy()

    def click(self, x, y): return self._input(('click', x, y))
    def swipe(self, x1, y1, x2, y2, duration): return self._input(('swipe', x1, y1, x2, y2, duration))
    def touch_down(self, contact, x, y, pressure): return True
    def touch_move(self, contact, x, y, pressure): return True
    def touch_up(self, contact): return True
    def click_key(self, keycode): return True
    def input_text(self, text): return True
    def key_down(self, keycode): return True
    def key_up(self, keycode): return True

    def _input(self, event):
        self.inputs.append(event)
        self.timeline.append((time.monotonic(), event))
        if self.on_input:
            self.on_input(event)
        for world in (self.shop, self.penguin, self.event):
            if world:
                world.on_input(event)
        return True

    def clicks(self):
        return [event[1:] for event in self.inputs if event[0] == 'click']


def host_patches(refresh_count=1,mystic=True,covenant=True,friendship=False,free=False,auto=True,skystones=300,gold=10000000):
    """MaaFwApp 가 태스크에 넘기는 것: 선택된 옵션 값마다 덮어쓰기 객체 하나.
    체크박스는 선택한 선택지만 보내고, 스위치는 예/아니요 중 하나를 보낸다.
    v0.2.19: 숫자 상자는 셋(갱신 횟수·사용 하늘석·사용 골드)이 한 객체로 가고, 잔액 자동 인식 스위치도 예/아니요 중 하나를 보낸다."""
    return [
        {'SecretShopBegin':{'custom_action_param':{'refresh_count':refresh_count,'max_skystones':skystones,'max_gold':gold}}},
    ]+([{'SecretShopOptBuyMystic':{'attach':{'buy_mystic':True}}}] if mystic else []) \
     +([{'SecretShopOptBuyCovenant':{'attach':{'buy_covenant':True}}}] if covenant else []) \
     +([{'SecretShopOptBuyFriendship':{'attach':{'buy_friendship':True}}}] if friendship else []) \
     +[{'SecretShopOptFreeRefreshOnly':{'attach':{'free_refresh_only':free}}}] \
     +[{'SecretShopOptAutoBalance':{'attach':{'auto_balance':auto}}}]   # a switch sends its case, yes or no, like the free one


def fast_timings(base=None):
    """`base` (a Timings class; the shop's by default) with every wait scaled to 2%: a whole run takes about a
    second instead of half a minute."""
    from dataclasses import fields
    from eabmobile.settings import Timings
    instance = (base or Timings)()
    return type(instance)(**{field.name: getattr(instance, field.name) * 0.02
                             if isinstance(getattr(instance, field.name), float) else getattr(instance, field.name)
                             for field in fields(instance)})


def center(box):
    x, y, w, h = box
    return (x + w // 2, y + h // 2)


def masked_ncc(patch, template, mask):
    """Independent reference for masked TM_CCOEFF_NORMED, summed over the three channels."""
    numerator = variance_patch = variance_template = 0.0
    count = int(mask.sum())
    for channel in range(3):
        value = (patch[..., channel].astype(np.float64) * mask).sum() / count
        reference = (template[..., channel].astype(np.float64) * mask).sum() / count
        dp = (patch[..., channel] - value) * mask
        dt = (template[..., channel] - reference) * mask
        numerator += float((dp * dt).sum())
        variance_patch += float((dp * dp).sum())
        variance_template += float((dt * dt).sum())
    return numerator / (variance_patch * variance_template) ** 0.5


class ScriptedShop:
    """Renders a two-page secret shop and reacts to taps the way the game does. Drives end-to-end runs."""

    BUY = (600, 500, 63, 39)
    CONFIRM = (600, 400, 102, 41)
    REFRESH = (200, 640, 104, 46)   # bottom left, as on the real screen, clear of the counters at the top
    ROWS = {1: {'mystic_medal': (200, 300)}, 2: {'covenant_bookmark': (200, 460)}}

    def __init__(self, device, mode='ok', resample=None, gold=2000000, skystones=300, header=True):
        """`resample` (e.g. 1.5): every capture comes back as if MaaFramework had resized it to 720P. The header shows
        `gold` and `skystones` where the real screen has its counters, unless `header` is False."""
        self.device, self.mode, self.resample = device, mode, resample
        self.gold, self.skystones, self.header = gold, skystones, header
        self.page, self.dialog, self.pending = 1, None, None
        self.bought, self.refreshes = [], 0
        self.listings = {page: {item: 'available' for item in rows} for page, rows in self.ROWS.items()}
        device.shop = self

    def button_box(self, item):
        x, y = self.ROWS[self.page][item]
        height = TEMPLATES['item_' + item + '_bgr'].shape[0]
        return (900, y + (height - 53) // 2, 183, 53)

    def render(self):
        image = background(seed=100 + self.page + 10 * self.refreshes)  # a scroll or refresh changes the list area
        paint(image, 'btn_refresh', *self.REFRESH[:2])
        if self.header:
            draw_text(image, f'{self.gold:,}', 779, 25); draw_text(image, f'{self.skystones:,}', 939, 26)
        for item, state in self.listings[self.page].items():
            x, y = self.ROWS[self.page][item]
            paint(image, 'item_' + item, x, y, scale=1.0 if state == 'available' else 0.5)
            paint(image, 'btn_purchase' if state == 'available' else 'btn_purchase_disabled', *self.button_box(item)[:2])
        paint(image, 'btn_purchase_disabled', 900, 620)   # a sold row without an icon: a real list shows several buttons
        if self.dialog == 'purchase':
            paint(image, 'btn_buy', *self.BUY[:2])
        if self.dialog == 'refresh_confirm':
            paint(image, 'btn_confirm', *self.CONFIRM[:2])
        return resized(image, self.resample) if self.resample else image

    @staticmethod
    def hit(point, box):
        """A tap anywhere on a button presses it; recognition may place a box a pixel off on a resized capture."""
        x, y, w, h = box
        return x <= point[0] < x + w and y <= point[1] < y + h

    def on_input(self, event):
        if event[0] == 'swipe':
            self.page = 2 if event[4] < event[2] else 1
            return
        point = event[1:3]
        for item, state in self.listings[self.page].items():
            if state == 'available' and self.hit(point, self.button_box(item)):
                self.dialog, self.pending = 'purchase', item
                return
        if self.dialog == 'purchase' and self.hit(point, self.BUY):
            self.dialog = None
            if self.mode == 'ok':
                self.listings[self.page][self.pending] = 'sold'
            self.bought.append(self.pending)
        elif self.dialog is None and self.hit(point, self.REFRESH):
            self.dialog = 'refresh_confirm'
        elif self.dialog == 'refresh_confirm' and self.hit(point, self.CONFIRM):
            self.dialog, self.page = None, 1
            self.refreshes += 1
            self.listings = {page: {item: 'available' for item in rows} for page, rows in self.ROWS.items()}


class ScriptedEntry:
    """The screens before the secret shop, each a few lines of text: the title screen, the lobby, and the shop's
    tab row. A tap on a line's box moves on the way the game does; from the secret shop on, a ScriptedShop answers.
    `first`: 'title', 'lobby', 'direct' (a lobby with its own secret shop entry), 'tabs', 'idle' (the lobby with its
    labels hidden), 'blank' (nothing legible).
    `prompt_taps`: how many taps the title prompt takes before the lobby comes."""

    SCREENS = {'title': [('Epic Seven', 500, 120), ('Tap to start', 540, 470)],
               'lobby': [('영웅', 300, 640), ('상점', 960, 640)],
               'direct': [('영웅', 300, 640), ('비밀 상점', 900, 640)],  # listed in reading order, as the OCR returns lines
               'tabs': [('상점', 100, 60), ('비밀 상점', 300, 60)],
               'idle': [],   # the lobby after a while: its labels are hidden and only the picture is left
               'blank': []}

    def __init__(self, device, first='lobby', prompt_taps=1):
        self.device, self.state, self.prompt_taps_left = device, first, prompt_taps
        self.screens = {name: text_screen(lines, seed=50 + index) for index, (name, lines) in enumerate(self.SCREENS.items())}
        self.shop = ScriptedShop(device)
        device.shop = self

    def line(self, screen, text):
        """The box of one line on one of the screens."""
        index = [line[0] for line in self.SCREENS[screen]].index(text)
        return self.screens[screen][1][index]

    def render(self):
        if self.state == 'shop':
            return self.shop.render()
        return self.screens[self.state][0].copy()

    def on_input(self, event):
        if self.state == 'shop':
            self.shop.on_input(event)
            return
        if event[0] != 'click':
            return
        point = event[1:3]
        names = {name: self.hit(point, box) for name, box in zip([line[0] for line in self.SCREENS[self.state]], self.screens[self.state][1])}
        if self.state == 'title' and names.get('Tap to start'):
            if self.prompt_taps_left > 1:
                self.prompt_taps_left -= 1
            else:
                self.state = 'lobby'
        elif self.state == 'idle':
            self.state = 'lobby'   # any tap brings the labels back
        elif self.state == 'lobby' and names.get('상점'):
            self.state = 'tabs'
        elif self.state in ('direct', 'tabs') and names.get('비밀 상점'):
            self.state = 'shop'

    hit = staticmethod(ScriptedShop.hit)


class ScriptedPenguin:
    """Replays EAB's real English captures (tests/fixtures/penguin_english_shop_20261024.npz): the Growth Altar's
    Penguin Nest tab, the purchase popup at 50/50 and the same popup below the maximum, and reacts to taps the
    way the game does. Drives end-to-end runs."""

    BUY = (115, 536)
    MAX = (908, 473)
    FINAL = (614, 590)
    CLOSE = (612, 508)

    def __init__(self, device, at_maximum=True, max_works=True, result=True, close_ignored=0):
        """`close_ignored`: how many close taps, from the first, the game takes no notice of (v0.2.22)."""
        with np.load(FIXTURE_PENGUIN, allow_pickle=False) as fixture:
            listing, popup = fixture['listing'].copy(), fixture['popup'].copy()
        self.close_ignored = close_ignored
        below = popup.copy()
        below[415:452, 591:687] = 0  # the quantity text is gone: the same popup at 1/50
        close = PENGUIN_TEMPLATES['close_bgr']
        height, width = close.shape[:2]
        finished = np.zeros_like(popup)
        finished[500:500 + height, 600:600 + width] = close
        self.screens = {'listing': listing, 'popup': popup, 'below': below, 'result': finished}
        self.device, self.max_works, self.result = device, max_works, result
        self.first = 'popup' if at_maximum else 'below'
        self.screen = 'listing'
        self.bought = 0
        device.penguin = self

    def render(self):
        return self.screens[self.screen].copy()

    def on_input(self, event):
        if event[0] != 'click':
            return
        point = tuple(event[1:3])
        if point == self.BUY and self.screen == 'listing':
            self.screen = self.first
        elif point == self.MAX and self.screen == 'below' and self.max_works:
            self.screen = 'popup'
        elif point == self.FINAL and self.screen in ('popup', 'below'):
            self.bought += 1
            self.screen = 'result' if self.result else 'popup'
        elif point == self.CLOSE and self.screen == 'result':
            if self.close_ignored > 0:
                self.close_ignored -= 1
                return
            self.screen = 'listing'


class Engine:
    """One resource (the real pipeline and templates), one fake device, one tasker."""

    def __init__(self, frame):
        global _initialised
        if not _initialised:
            Toolkit.init_option(str(ROOT / 'upstream' / 'engine-test-user'))
            _initialised = True
        self.resource = Resource()
        self.resource.post_bundle(str(RESOURCE)).wait()
        self.device = FakeDevice(frame)
        self.tasker = Tasker()
        self.tasker.bind(self.resource, self.device)
        self.device.post_connection().wait()

    def recognize(self, param, image):
        """TemplateMatch outside a running task. Inside a task use context.run_recognition_direct."""
        detail = self.tasker.post_recognition(JRecognitionType.TemplateMatch, param, image).wait().get()
        return detail.nodes[0].recognition

    def run(self, entry, patches=None):
        return self.tasker.post_task(entry, patches or []).wait().get()
