"""Which line of text to tap to get from the title screen into the lobby and on to the secret shop.

Standard library only. `lines` are (text, box) pairs as an OCR gives them, box = (x, y, w, h).
The Korean and the English game are both named: EAB runs on either.
"""
import re
from typing import Optional, Sequence, Tuple

TITLE_WORD = 'tap'  # the title screen asks the player to tap; matched without regard to case
SECRET_SHOP_NAME = '비밀상점'  # "비밀 상점" and "비밀상점" are the same once the space is removed
SECRET_SHOP_WORD = r'\bsecretshop\b'
SHOP_NAME = '상점'
SHOP_WORD = r'\bshop\b'
Point = Tuple[int, int]


def _squashed(text: str) -> str:
    return ''.join(text.split()).lower()


def _names(text: str, hangul: str, word: str) -> bool:
    """A Korean name is looked for as it is (there are no spaces to bound a word); an English one must be whole."""
    squashed = _squashed(text)
    return hangul in squashed or re.search(word, squashed) is not None


def _point(box) -> Point:
    x, y, w, h = box
    return (x + w // 2, y + h // 2)


def _first(lines, accept) -> Optional[Point]:
    for text, box in lines:
        if accept(text):
            return _point(box)
    return None


def title_point(lines: Sequence) -> Optional[Point]:
    """The centre of the first line that contains "tap" (any case): the prompt on the title screen."""
    return _first(lines, lambda text: TITLE_WORD in _squashed(text))


def secret_shop_point(lines: Sequence) -> Optional[Point]:
    """The centre of the first line naming the secret shop."""
    return _first(lines, lambda text: _names(text, SECRET_SHOP_NAME, SECRET_SHOP_WORD))


def shop_point(lines: Sequence) -> Optional[Point]:
    """The centre of the first line naming a shop that is not the secret shop: the lobby's shop entry."""
    return _first(lines, lambda text: _names(text, SHOP_NAME, SHOP_WORD)
                  and not _names(text, SECRET_SHOP_NAME, SECRET_SHOP_WORD))


def in_lobby(lines: Sequence) -> bool:
    """The lobby shows shop entries; the title screen does not."""
    return secret_shop_point(lines) is not None or shop_point(lines) is not None


def next_tap(lines: Sequence) -> Optional[Tuple[str, Point]]:
    """What to tap next on the way to the secret shop, and what it is called.

    The screen's own entry for the secret shop, else any other shop entry, else the title prompt. The prompt comes
    last, and only when no shop entry is visible: the lobby has texts of its own that may say "tap". None when the
    screen names none of them; then nothing is tapped.
    """
    for what, find in (('비밀 상점', secret_shop_point), ('상점', shop_point)):
        point = find(lines)
        if point is not None:
            return what, point
    point = title_point(lines)
    return ('Tap 문구', point) if point is not None else None


def _own_line(text: str, hangul: str, word: str) -> bool:
    """A line that is exactly the Korean name, or exactly the English one."""
    squashed = _squashed(text)
    return squashed == hangul or re.fullmatch(word, squashed) is not None


_LETTER = re.compile(r'[0-9A-Za-z\uac00-\ud7a3]')
MIN_TEXT_SCORE = 0.6


def readable(readings: Sequence) -> bool:
    """Whether the screen shows text at all. `readings` are (text, score) as a reader gives them. The lobby hides
    all of its labels after a while and shows only the picture; a tap brings them back. What a reader makes up on
    a plain picture does not count: a mark ('-', '|'), or one letter read with little confidence (a noisy test
    screen reads as a single '하'). A line is text when it has two letters or digits at least (the lobby's shortest
    labels are "영웅", "전투", "상점") read with some confidence."""
    return any(score >= MIN_TEXT_SCORE and len(_LETTER.findall(text)) >= 2 for text, score in readings)
