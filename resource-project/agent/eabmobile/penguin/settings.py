"""Validated, immutable penguin settings and the fixed values EAB's PenguinBot runs with (1280x720)."""
from dataclasses import asdict, dataclass, fields

EGG_SCALES = (0.55, 0.6, 0.65, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95, 1.0)
STIGMA_SCALES = (0.95, 1.0, 1.05)
THRESHOLD = 0.9  # EAB uses one threshold for every penguin anchor
# The egg icon sits in the left column of the Penguin Nest tab; only matches centred there are eggs to buy.
EGG_MIN_X, EGG_MAX_X = 42, 344
# The purchase button is the Stigma icon in the row 80~260 px below the egg, within 145 px of its centre line.
BUY_BUTTON_REACH = 145
BUY_BUTTON_BELOW = (80, 260)
FIFTY_ROI = (540, 380, 740, 470)  # the 50/50 quantity text
PLUS_ONE_ROI = (780, 430, 880, 520)
FINAL_BUY_ROI = (580, 550, 940, 630)  # the Stigma icon on the popup's Buy button
MAX_BOX_AROUND = (6, 6)  # the quantity box starts right of +1, this far above and below it
MAX_BOX_RIGHT = 110  # ... and ends at most this far to the right


@dataclass(frozen=True)
class PenguinSettings:
    cycle_count: int = 10  # EAB's only penguin option: "구매 사이클 횟수", 1 or more

    def __post_init__(self):
        value = self.cycle_count
        if type(value) is not int or not 1 <= value <= 9999:
            raise ValueError('cycle_count: 1~9999 정수 필요')

    def as_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_param(cls, data) -> 'PenguinSettings':
        """PI 옵션으로 받은 객체에서 만든다. 모르는 키와 잘못된 타입은 거부한다."""
        if not isinstance(data, dict):
            raise ValueError('설정은 객체여야 합니다')
        unknown = sorted(set(data) - {field.name for field in fields(cls)})
        if unknown:
            raise ValueError(f'알 수 없는 설정: {unknown}')
        return cls(**data)


@dataclass(frozen=True)
class PenguinTimings:
    """EAB's waits (seconds) and retries, spent where the device needs them (v0.2.9). Every tap is followed by
    `tap_delay`, as ADBController.tap does; then what the tap should bring is looked for every `poll_interval`, for
    as long as EAB waited in all (its fixed sleep and its looks 0.7 s apart) and at least as often (`*_looks`: a
    slow device is not worse off than with EAB). What is tapped must have been seen at the same place, `settle_px`
    apart at the most, on two looks in a row."""
    tap_delay: float = 0.3
    poll_interval: float = 0.1
    list_wait: float = 1.6     # the list after the close tap: EAB's 0.5 and two more looks 0.7 apart
    list_looks: int = 3
    popup_wait: float = 2.3    # the popup after the buy tap: EAB's 0.5 and three more looks
    popup_looks: int = 4
    max_wait: float = 2.2      # the popup at 50/50 after Max: EAB's 0.4 and three more looks
    max_looks: int = 4
    result_wait: float = 3.3   # the result popup after the final Buy: EAB's 0.8 and four more looks
    result_looks: int = 5
    settle_px: int = 6
    # v0.2.22 (user: the run stopped at the touch after a purchase, depending on how fast the game took it). The
    # completion popup's close arrow is not tapped before this has passed since the Buy tap: EAB's 0.3 s inside the tap
    # and the 0.8 s it slept before it looked for the popup. When the list does not come back after a close tap, the
    # arrow is looked for this long and, found standing still, tapped again — at most so many taps in all.
    result_settle: float = 1.1
    close_wait: float = 0.5
    close_looks: int = 2
    close_attempts: int = 3
    late_seconds: float = 1.5  # what showed itself later than this after its tap is said in the log
    cycle_attempts: int = 3
    cycle_retry_delay: float = 0.7
    capture_retries: int = 3
    capture_retry_interval: float = 0.3
