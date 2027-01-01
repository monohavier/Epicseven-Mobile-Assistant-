"""Stable equipment-set keys shared by OCR, validation, and calculations.

The historical storage key ``생명`` remains unchanged. The in-game name
``체력`` is accepted at input boundaries and resolves to that same key.
"""

SET_NAMES = (
    "속도", "생명", "방어", "치명", "적중", "파멸", "흡혈", "반격", "저항",
    "면역", "분노", "복수", "협공", "공격", "상처", "관통", "수호", "격류",
    "추격", "약화", "개전", "역습", "응수", "혼신",
)
SET_INPUT_NAMES = (*SET_NAMES, "체력")
FOUR_PIECE_SETS = frozenset((
    "공격", "속도", "흡혈", "파멸", "분노", "반격", "복수", "상처", "수호",
    "역습", "응수", "개전", "약화",
))


def canonical_set_name(value):
    """Accept the official health-set name without rewriting stored identities."""
    return "생명" if isinstance(value, str) and value == "체력" else value
