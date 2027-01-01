"""Validated, immutable shop settings and the constants the shop logic runs with."""
from dataclasses import asdict, dataclass, fields
from typing import Optional

WIDTH, HEIGHT = 1280, 720
SKYSTONES_PER_REFRESH = 3
# The counters at the top of the secret shop screen: the gold one and, to its right, the skystone one (the user's
# screen of 2026-11-28: the gold number at x 779-874, the skystone one at x 939-1009, both at y 25-50).
BALANCE_ROI = (700, 8, 340, 56)


@dataclass(frozen=True)
class Item:
    key: str
    label: str
    gold: int
    qty: Optional[int]
    stat: str
    toggle: str


# Gold prices are assumptions except friendship_point: its 18,000 is visible in EAB's real shop row
# (tests/maaengine/fixtures). Stage B verifies the rest.
ITEMS = {
    'mystic_medal': Item('mystic_medal', '신비의 메달', 280000, 50, 'mystic', 'buy_mystic'),
    'covenant_bookmark': Item('covenant_bookmark', '성약의 책갈피', 184000, 5, 'covenant', 'buy_covenant'),
    'friendship_point': Item('friendship_point', '우정 포인트', 18000, 50, 'friendship', 'buy_friendship'),
}


@dataclass(frozen=True)
class ShopSettings:
    refresh_count: int = 100
    max_skystones: Optional[int] = None  # None: what the shop's header shows when the run starts (SecretShopRunner._begin)
    max_gold: Optional[int] = None
    auto_balance: bool = True  # v0.2.19: False, and the limits are the typed ones — the header is not read
    buy_mystic: bool = True
    buy_covenant: bool = True
    buy_friendship: bool = False
    free_refresh_only: bool = False
    verify_retries: int = 3

    def __post_init__(self):
        for field in ('max_skystones', 'max_gold'):
            # A limit is what the shop's header shows when the run starts, so it may be any balance (the first
            # v0.2.2 build refused the user's 10,115 skystones with the range a typed limit once had).
            value = getattr(self, field)
            if value is not None and (type(value) is not int or value < 0):
                raise ValueError(f'{field}: 0 이상의 정수 필요')
        for field, lo, hi in [('refresh_count', 1, 1000), ('verify_retries', 1, 10)]:
            value = getattr(self, field)
            if type(value) is not int or not lo <= value <= hi:
                raise ValueError(f'{field}: {lo}~{hi} 정수 필요')
        for field in ('buy_mystic', 'buy_covenant', 'buy_friendship', 'free_refresh_only', 'auto_balance'):
            if type(getattr(self, field)) is not bool:
                raise ValueError(f'{field}: boolean 필요')
        if not self.items:
            raise ValueError('구매 대상을 하나 이상 선택해야 합니다')

    @property
    def items(self) -> list:
        return [key for key, item in ITEMS.items() if getattr(self, item.toggle)]

    @property
    def paid_refresh_budget(self) -> int:
        """이번 실행에서 할 수 있는 유료 갱신 수."""
        if self.free_refresh_only:
            return 0
        paid = self.refresh_count - 1
        return paid if self.max_skystones is None else min(paid, self.max_skystones // SKYSTONES_PER_REFRESH)

    def as_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_param(cls, data) -> 'ShopSettings':
        """PI 옵션으로 받은 객체에서 만든다. 모르는 키와 잘못된 타입은 거부한다."""
        if not isinstance(data, dict):
            raise ValueError('설정은 객체여야 합니다')
        unknown = sorted(set(data) - {field.name for field in fields(cls)})
        if unknown:
            raise ValueError(f'알 수 없는 설정: {unknown}')
        return cls(**data)


@dataclass(frozen=True)
class Timings:
    """Waits in seconds. Two kinds. Before a list is looked at for items, EAB's fixed time is kept: a list that is
    still coming on, or a still picture shown while a refresh goes on, passes for "the list" if it is looked at too
    early (the user missed page 1 when the port had cut these). After a tap that opens a dialog, and before a
    purchase's result is read, the screen is looked at as soon as it can have changed (`poll_interval` apart),
    because what is looked for must be found on the very frame that is acted on. EAB's values in the comments."""
    poll_interval: float = 0.1
    dialog_settle: float = 0.3        # before the first look at a button a tap opens (EAB: 0.5)
    # at most for that button. EAB looked five times (four to seven seconds on a device, a screenshot each time).
    # The port once allowed 3 s, and on the user's device the confirmation showed later about once in 300
    # refreshes, the game lagging: the run failed with no refresh (2026-11-29). Nothing is spent while waiting.
    dialog_wait: float = 15.0
    dialog_late: float = 1.5          # a button that showed itself later than this after its tap is said in the log
    listing_wait: float = 2.0         # at most for a listing's button and counter to be read (EAB: 3 x 0.7)
    scroll_settle: float = 0.8        # at least after a swipe before the list may count as still (EAB: 0.5 + 0.3)
    scroll_wait: float = 3.0          # at most for a scrolled list to have moved and stopped (EAB: 0.5 + 0.3 + 10 x 0.2)
    refresh_settle: float = 1.0       # after that tap's delay and its record: 1.3 s in all before the list is looked at (EAB: 1.8; the user's device showed the list ready in 0.5-0.6 s, 1.0 s when it lagged)
    refresh_wait: float = 3.0         # then at most that long for the list to be still
    verify_first_read: float = 0.5    # before the first look at a purchase's result (EAB: 0.5 + 0.2)
    verify_settle: float = 0.5        # "still for sale" counts only this long after the buy tap (EAB's first look: 0.7)
    verify_interval: float = 0.3
    # "still for sale" ends a purchase as refused only once this long has passed since the buy tap (EAB's window:
    # its first look at 0.7 s and three more 0.7 s apart). A result that shows late on a lagging device is not a refusal.
    verify_reject_after: float = 2.8
    obscured_rechecks: int = 3
    obscured_interval: float = 1.0
    scroll_ms: int = 200
    close_popup_delay: float = 0.3
    scroll_retries: int = 4
    refresh_recovery_wait: float = 2.0
    # EAB v1.8.11 (_refresh_shop): the refresh button is looked for this many times, this far apart, each on a new
    # frame — for a popup's or an animation's frames; and a screen gone dark under a server's loading (every
    # button darkened with it) is waited for this long, a look this often, before the button is looked for once more
    refresh_button_attempts: int = 3
    refresh_button_retry_interval: float = 0.4
    loading_wait: float = 15.0
    loading_poll_interval: float = 1.0
    capture_retries: int = 3
    capture_retry_interval: float = 0.3
    balance_attempts: int = 5   # not EAB: it has no balance reading. Looks at the header until both counters are read
    balance_retry_interval: float = 0.4


# Upstream taps (W/4, H/2) to dismiss the popup that follows a purchase.
DISMISS_POINT = (WIDTH // 4, HEIGHT // 2)
SWIPE_X = int(WIDTH * 0.75)
SCROLL_DOWN = ((SWIPE_X, int(HEIGHT * 0.75)), (SWIPE_X, int(HEIGHT * 0.25)))
SCROLL_UP = (SCROLL_DOWN[1], SCROLL_DOWN[0])
# Item area EAB compares to tell whether a scroll moved the list.
SCROLL_CHECK_ROI = (int(WIDTH * 0.4), int(HEIGHT * 0.2), int(WIDTH * 0.98) - int(WIDTH * 0.4),
                    int(HEIGHT * 0.9) - int(HEIGHT * 0.2))
SCROLL_CHANGED_MEAN = 4.0
# Below this mean difference over the same area two frames count as the same, still list.
SETTLED_MEAN = 1.5
# Below this mean brightness of the whole frame a screen counts as gone dark under a server's loading (EAB v1.8.11
# _is_dimmed_or_loading_screen): its buttons are darkened with it and cannot be found until it clears.
DIMMED_MEAN = 26.0
# The lowest score of a missed item that is worth another look (the half-size search) and a log line. An item a
# resized capture blurred to just under the threshold scores 0.95+ at full size; one that is not on the screen
# scores 0.27-0.58 (measured on the scripted shop and on the user's real screen of 2026-11-28).
NEAR_MISS = 0.80
# How far around where a button was last seen it is looked for: a dialog may settle a few pixels off, never far.
BUTTON_MARGIN = 12
# The right half of the list area, where the list's purchase buttons are (on the user's real screen of 2026-11-28
# four sit in one column at x 1063). A list shown blank or covered while a refresh goes on shows none of them.
BUTTON_STRIP = (640, 60, 640, 660)
BUTTONS_SHOWN_MIN = 2   # fewer than these on show: the list is not ready to be looked at for items
# Pairings of pixels tried when an icon is compared at half resolution (see MaaShopPerception._half).
HALF_SHIFTS = ((0, 0), (1, 0), (0, 1), (1, 1))
RELOCATE_RADIUS = 24
ROW_Y_TOLERANCE = 50
THRESHOLDS = {'item': 0.95, 'item_verify': 0.92, 'button': 0.92, 'purchase_candidate': 0.82, 'verify_button': 0.80}
