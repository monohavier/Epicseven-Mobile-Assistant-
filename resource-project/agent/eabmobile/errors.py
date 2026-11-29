"""Terminal reasons (spec §6) and the error type that ends a run."""
from enum import Enum


class Reason(str, Enum):
    TARGET_REACHED = 'TARGET_REACHED'
    SKYSTONE_LIMIT = 'SKYSTONE_LIMIT'
    GOLD_LIMIT = 'GOLD_LIMIT'
    USER_STOP = 'USER_STOP'
    ERR_PERMISSION = 'ERR_PERMISSION'
    ERR_CONTROLLER = 'ERR_CONTROLLER'
    ERR_DISPLAY = 'ERR_DISPLAY'
    ERR_GAME_LAUNCH = 'ERR_GAME_LAUNCH'
    ERR_CAPTURE = 'ERR_CAPTURE'
    ERR_UNKNOWN_SCREEN = 'ERR_UNKNOWN_SCREEN'
    ERR_RECOGNITION = 'ERR_RECOGNITION'
    ERR_OCR = 'ERR_OCR'
    ERR_AGENT = 'ERR_AGENT'
    ERR_NETWORK = 'ERR_NETWORK'
    ERR_TRANSACTION_UNKNOWN = 'ERR_TRANSACTION_UNKNOWN'

    def outcome(self) -> str:
        """COMPLETED, CANCELLED 또는 FAILED."""
        if self.value.startswith('ERR_'):
            return 'FAILED'
        return 'CANCELLED' if self is Reason.USER_STOP else 'COMPLETED'


class EabError(Exception):
    """이 오류로 실행이 끝나며 `reason`가 종료 사유가 된다."""

    def __init__(self, reason: Reason, detail: str = ''):
        super().__init__(f'{reason.value}: {detail}' if detail else reason.value)
        self.reason = reason
        self.detail = detail


class StopRequested(Exception):
    """입력 직전에 중지가 요청되어 더는 입력하지 않는다."""
