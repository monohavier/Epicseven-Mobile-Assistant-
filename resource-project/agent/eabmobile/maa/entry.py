"""Getting into the game and on to the secret shop by reading what is on screen: the title screen's "Tap" prompt,
the lobby's entries, the shop's tab for the secret shop. Nothing is tapped unless its text was read. What was
read and what was tapped goes to the log once per screen, so that the app's own log tells the story.

EnterLobby follows the launch of the game: it waits for the prompt, taps it, and returns once the lobby shows.
ShopNavigate runs before the secret shop's own slice and walks from wherever the game is into the secret shop.
The exploration is not walked into (v0.2.13: the lobby's road to it proved more winding than modelled; as in EAB,
the player opens its start screen, and the slice waits for a screen of the exploration's own as it always did).
"""
import logging
import time

from maa.custom_action import CustomAction
from maa.pipeline import JActionType, JDoNothing, JRecognitionType

from ..entry import in_lobby, next_tap, readable, title_point
from ..errors import StopRequested
from ..report import failure
from .device import MaaDevice
from .ocr import MaaOcr
from .perception import MaaShopPerception

logger = logging.getLogger('eabmobile.entry')

KOREAN = 'ko'  # resource/model/ocr/ko: reads the lobby's Korean entries, and "Tap", with one model
TITLE_TAP = 'Tap 문구'
WAKE = '화면 가운데'  # what is tapped on a screen without a single readable word


class _Taps:
    """What was tapped how often, and when each kind was tapped last: the same kind again only after `retap`, and
    at the most `maximum` times."""

    def __init__(self, entry):
        self.retap, self.maximum = entry.retap, entry.max_taps
        self.count, self.last = {}, {}

    def due(self, what: str, now: float) -> bool:
        if self.count.get(what, 0) >= self.maximum:
            return False
        return what not in self.last or now - self.last[what] >= self.retap

    def done(self, what: str, now: float) -> None:
        self.count[what] = self.count.get(what, 0) + 1
        self.last[what] = now


class _Entry(CustomAction):
    """Reads the screen now and then, taps what the rules name, and returns once the screen wanted is there.

    The class attributes are the timing in seconds: `timeout` for the whole wait, `interval` between two reads,
    `retap` before the same text may be tapped again, `max_taps` on one kind of text at the most.
    """

    timeout = 90.0
    interval = 1.0
    retap = 3.0
    max_taps = 3
    script = ''

    def run(self, context, argv):
        self._device = MaaDevice(context.tasker.controller, lambda: context.tasker.stopping)
        self._said = None  # the texts of the last screen: a screen that stays is reported once
        self.text_shown = True
        # Inside a running task every recognition goes through the context.
        self._bind(context, lambda kind, param, image: context.run_recognition_direct(kind, param, image))
        try:
            return self._wait_out()
        except StopRequested:
            context.run_action_direct(JActionType.StopTask, JDoNothing())
            return True
        except Exception as exc:  # noqa: BLE001 - getting in is not what may break a run; what follows checks the screen
            failure(f'{self.script} 처리 실패', exc)
            return True

    def _bind(self, context, recognize) -> None:
        self._ocr = MaaOcr(recognize)

    def _capture(self):
        """The screen now; None when the capture failed (the wait goes on)."""
        try:
            return self._device.capture()
        except RuntimeError as error:
            logger.warning('캡처 실패, 다시 시도합니다: %s', error)
            return None

    def _lines(self, frame):
        """The screen's lines as the rules in ..entry take them: (text, box) pairs. Says on the side whether the
        screen shows any text at all (`text_shown`): the walk may tap a screen without any to bring hidden labels
        back, and never a screen whose text leads nowhere."""
        read = self._ocr.lines(frame.image, model=KOREAN)
        self.text_shown = readable((line.text, line.score) for line in read)
        lines = [(line.text, line.box) for line in read]
        said = [text for text, _ in lines]
        if said != self._said:
            logger.info('%s: 화면 글자: %s', self.script, said)
            self._said = said
        return lines

    def _read(self):
        """A capture and its lines; (None, None) when the capture failed."""
        frame = self._capture()
        return (frame, self._lines(frame)) if frame is not None else (None, None)

    def _wait(self, seconds: float) -> None:
        """Sleeps in short steps, so that a stop ends it at once."""
        end = time.monotonic() + seconds
        while True:
            if self._device.stop_requested():
                raise StopRequested()
            remaining = end - time.monotonic()
            if remaining <= 0:
                return
            time.sleep(min(0.1, remaining))

    def _tap(self, frame, point, what: str) -> None:
        logger.info('%s: "%s" (%d, %d) 를 누릅니다', self.script, what, point[0], point[1])
        self._device.tap(point[0], point[1], frame)

    def _wake(self, frame) -> None:
        """The lobby hides all of its labels after a while and shows only the picture; a tap brings them back. The
        walk gets here only with a screen that has no readable word at all (readable), so that it is never a
        dialog or a menu whose text could not be read."""
        logger.info('%s: 글자가 하나도 보이지 않아 화면 가운데를 누릅니다 (로비는 잠시 두면 글자가 사라진다).', self.script)
        self._tap(frame, (frame.width // 2, frame.height // 2), WAKE)

    def _gave_up(self, what: str) -> bool:
        logger.warning('%d초 동안 %s 찾지 못했습니다. 미리보기에서 직접 들어가 주세요.', int(self.timeout), what)
        return True

    def _walk(self, arrived, target, there: str, way: str) -> bool:
        """The loop of a walk into a screen. The screen is captured; once `arrived(frame)` holds the walk returns.
        Else the screen is read and what `target(lines)` names is tapped: the same text again only after `retap`,
        and at the most `max_taps` times. A screen without a single readable word is tapped once in the middle to
        bring hidden labels back (_wake), as often as that. Nothing is tapped on a screen with text that names
        none of them. A screen that leads nowhere gives up at the timeout, and the slice that follows decides."""
        deadline = time.monotonic() + self.timeout
        taps = _Taps(self)
        while True:
            now = time.monotonic()
            frame = self._capture()
            if frame is not None:
                if arrived(frame):
                    logger.info(there)
                    return True
                found = target(self._lines(frame))
                if found is not None:
                    what, point = found
                    if taps.due(what, now):
                        self._tap(frame, point, what)
                        taps.done(what, now)
                elif not self.text_shown and taps.due(WAKE, now):
                    self._wake(frame)
                    taps.done(WAKE, now)
            if now >= deadline:
                return self._gave_up(way)
            self._wait(self.interval)

    def _wait_out(self) -> bool:
        raise NotImplementedError


class EnterLobby(_Entry):
    """After the game was launched: waits for the title prompt, taps it, and returns once the lobby is there,
    or at the timeout with a warning (the player can still get in from the preview)."""

    script = '로비 진입'

    def _wait_out(self) -> bool:
        deadline = time.monotonic() + self.timeout
        taps = _Taps(self)
        while True:
            now = time.monotonic()
            frame, lines = self._read()
            if frame is not None:
                if in_lobby(lines):
                    logger.info('로비에 있습니다.')
                    return True
                point = title_point(lines)
                if point is not None:
                    if taps.due(TITLE_TAP, now):  # the prompt may need more than one tap while the game loads
                        self._tap(frame, point, TITLE_TAP)
                        taps.done(TITLE_TAP, now)
                elif not self.text_shown and taps.due(WAKE, now):
                    self._wake(frame)
                    taps.done(WAKE, now)
            if now >= deadline:
                return self._gave_up('로비를')
            self._wait(self.interval)


class ShopNavigate(_Entry):
    """Before the secret shop's slice: walks from wherever the game is into the secret shop and returns once the
    shop's refresh button is in view. A screen that leads nowhere gives up at the timeout, and the slice that
    follows then stops on it, as on any screen that is not the shop."""

    script = '비밀 상점 진입'

    def __init__(self):
        super().__init__()
        self._see = None

    def _bind(self, context, recognize) -> None:
        super()._bind(context, recognize)
        self._see = MaaShopPerception(lambda param, image: context.run_recognition_direct(JRecognitionType.TemplateMatch, param, image))

    def _wait_out(self) -> bool:
        return self._walk(lambda frame: self._see.find_button(frame, 'refresh') is not None, next_tap,
                          '비밀 상점 화면입니다.', '비밀 상점으로 가는 길을')
