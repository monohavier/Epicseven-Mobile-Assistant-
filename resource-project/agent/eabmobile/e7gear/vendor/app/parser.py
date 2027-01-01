"""Conservative Korean OCR parsing of fields used to evaluate gear."""

from __future__ import annotations

import math
import re
import unicodedata
from typing import Any

from app.set_names import SET_INPUT_NAMES, SET_NAMES, canonical_set_name

SLOTS = ("무기", "투구", "갑옷", "목걸이", "반지", "신발")
GRADES = ("전설", "영웅", "희귀", "고급", "일반")
SETS = SET_NAMES
# Both the actual health label and its legacy stored name identify one set.
# A Korean prefix/suffix belongs to item prose, rather than an isolated label.
_SET_RE = re.compile(r"(?<![가-힣])(?P<set>" + "|".join(map(re.escape, SET_INPUT_NAMES))
                     + r")[ \t]*(?:의[ \t]*)?세트(?![가-힣])")
STAT_NAMES = ("치명확률", "치명피해", "효과적중", "효과저항", "공격력", "생명력", "방어력", "속도")
# An option-conversion icon can survive OCR as a literal circular-arrow glyph.
# Accept only these symbols beside an exact stat label. Arbitrary Korean/Latin
# suffixes (for example the icon misread as '수') need image-backed recovery;
# deleting them here would also accept unrelated text as an equipment option.
_STAT_GAP = r"[ \t]*[:：]?[ \t]*(?:[♻↻↺⟳⟲↶↷](?:\ufe0f)?[ \t]*)?"
_STAT_RE = re.compile(
    r"(?P<stat>" + "|".join(STAT_NAMES) + r")" + _STAT_GAP +
    r"(?P<value>\d{1,3}(?:,\d{3})+|\d{1,5}(?:\.\d+)?)[ \t]*(?P<unit>%)?"
    r"(?![\d,.%]|[ \t]+\d)"
)


def _clean(text: str) -> str:
    text = unicodedata.normalize("NFKC", str(text or ""))
    text = text.replace("％", "%").replace("＋", "+")
    # Windows OCR often puts spaces between the syllables of a label.
    for word in (*STAT_NAMES, *SLOTS, *GRADES, *SET_INPUT_NAMES, "장비점수", "세트", "이계"):
        text = re.sub(r"[ \t]*".join(re.escape(c) for c in word), word, text)
    return text


def layout_text(lines: list[dict[str, Any]]) -> str:
    """Join OCR columns using word coordinates, without guessing missing values."""
    words = [word for line in lines for word in line.get("words", [])
             if isinstance(word, dict) and all(key in word for key in ("text", "x", "y", "width", "height"))]
    if not words:
        return "\n".join(str(line.get("text", "")) for line in lines)
    rows: list[list[dict[str, Any]]] = []
    for word in sorted(words, key=lambda w: (float(w["y"]) + float(w["height"]) / 2, float(w["x"]))):
        center = float(word["y"]) + float(word["height"]) / 2
        candidates = []
        for row in rows:
            row_center = sum(float(w["y"]) + float(w["height"]) / 2 for w in row) / len(row)
            tolerance = max(3, min(float(word["height"]), min(float(w["height"]) for w in row)) * 0.45)
            if abs(center - row_center) <= tolerance:
                candidates.append((abs(center - row_center), row))
        if candidates:
            min(candidates, key=lambda candidate: candidate[0])[1].append(word)
        else:
            rows.append([word])
    rows.sort(key=lambda row: min(float(word["y"]) for word in row))
    return "\n".join(" ".join(str(word["text"]) for word in sorted(row, key=lambda w: float(w["x"]))) for row in rows)


def _growth_level(lines: list[dict[str, Any]], grade: str | None, slot: str | None) -> int | None:
    """Read the level at the icon beside one header, never a loose text number.

    The internal level selects a growth model; it is neither an input field nor
    an evaluation requirement. A text-only inventory or a trailing '레벨 85'
    cannot establish that this number belongs to the selected gear icon.
    """
    if not grade or not slot:
        return None
    words = []
    for line in lines:
        for word in line.get("words", []):
            if not isinstance(word, dict) or not all(key in word for key in ("text", "x", "y", "width", "height")):
                continue
            try:
                coordinates = [float(word[key]) for key in ("x", "y", "width", "height")]
            except (TypeError, ValueError):
                continue
            if not all(math.isfinite(value) for value in coordinates) or min(coordinates[2:]) <= 0:
                continue
            words.append({"text": re.sub(r"\s+", "", _clean(word["text"])),
                          **dict(zip(("x", "y", "width", "height"), coordinates))})
    title_pattern = re.compile(r"(?:(?:이계)?(?:" + "|".join(GRADES) + r"))?(?:" + "|".join(SLOTS) + r")?|이계")
    title_words = [word for word in words if word["text"] and title_pattern.fullmatch(word["text"])]
    anchors = []
    for grade_word in title_words:
        if grade not in grade_word["text"]:
            continue
        for slot_word in title_words:
            if slot not in slot_word["text"]:
                continue
            height = min(grade_word["height"], slot_word["height"])
            if (abs(grade_word["y"] - slot_word["y"]) <= height * 1.6
                    and abs(grade_word["x"] - slot_word["x"]) <= height * 7):
                anchors.append((min(grade_word["x"], slot_word["x"]),
                                min(grade_word["y"], slot_word["y"]), height))
    if len(set(anchors)) != 1:
        return None
    title_x, title_y, height = anchors[0]
    # Level text is on the icon's upper left. Main/substat values and later
    # inventory rows are outside this narrow region even if they say 'Lv.85'.
    candidates = set()
    for word in words:
        match = re.fullmatch(r"(?:Lv\.?|레벨)?(\d{1,2})", word["text"], re.I)
        if not match:
            continue
        if (title_x - height * 8 <= word["x"] < title_x - height * 1.5
                and title_y - height * 1.5 <= word["y"] <= title_y + height * .6
                and word["x"] + word["width"] <= title_x - height * .5
                and word["height"] <= height * 1.7
                # Art beside the level can read as a very wide single '4'.
                # A digit must have plausible text geometry; never trim an
                # OCR token such as '685' into the desired level '85'.
                and word["width"] <= word["height"] * len(match.group(1)) * 1.1):
            value = int(match.group(1))
            # This evaluator's highest supported equipment level is 90. An
            # occluded 88 read as 98 is unknown, never corrected by guessing.
            if 1 <= value <= 90:
                candidates.add(value)
    return next(iter(candidates)) if len(candidates) == 1 else None


def parse_item(text: str, lines: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Return recognized gear inputs; retain grade for internal roll calculations.

    Coordinate-backed ``lines`` may establish an internal growth level beside
    the detail header. Missing growth metadata does not require user input.
    """
    cleaned = _clean(layout_text(lines) if lines else text)
    warnings: list[str] = []
    item: dict[str, Any] = {
        "slot": None, "set": None, "grade": None,
        "growth_level": None, "equipment_family": None,
        "enhancement": None, "mainstat": None, "mainstat_value": None,
        "gear_score": None, "substats": [], "source": "ocr",
    }
    header_pattern = r"(?:(이계)\s*)?(" + "|".join(GRADES) + r")\s*(" + "|".join(SLOTS) + r")"
    headers = list(re.finditer(header_pattern, cleaned))
    if len(headers) > 1:
        warnings.append("여러 장비의 제목이 인식됐습니다. 선택 장비 상세 영역만 잘라 다시 읽어 주세요.")
        item["parse_warnings"] = warnings
        item["missing_fields"] = ["slot", "set", "enhancement", "mainstat", "mainstat_value", "substats"]
        return item
    if headers:
        family, item["grade"], item["slot"] = headers[0].groups()
        # A missing '이계' token may be an OCR omission. A bare legendary title
        # therefore cannot establish the normal family with sufficient evidence.
        if family:
            item["equipment_family"] = "otherworld"
        # Preserve an enhancement badge immediately preceding the title.
        cleaned = cleaned[max(0, headers[0].start() - 25):]
    else:
        grades = [x for x in GRADES if re.search(re.escape(x), cleaned)]
        slots = [x for x in SLOTS if re.search(re.escape(x), cleaned)]
        if len(grades) == 1:
            item["grade"] = grades[0]
        if len(slots) == 1:
            item["slot"] = slots[0]

    if lines and headers:
        item["growth_level"] = _growth_level(lines, item["grade"], item["slot"])

    set_matches = {canonical_set_name(match.group("set")) for match in _SET_RE.finditer(cleaned)}
    if len(set_matches) == 1:
        item["set"] = set_matches.pop()
    elif len(set_matches) > 1:
        warnings.append("세트 종류가 여러 개 인식돼 세트를 입력하지 않았습니다.")

    score_matches = re.findall(r"장비점수[ \t]*[:：]?[ \t]*(\d{1,3})(?!\d)", cleaned)
    if len(score_matches) == 1 and 0 <= int(score_matches[0]) <= 200:
        item["gear_score"] = int(score_matches[0])

    stat_matches = list(_STAT_RE.finditer(cleaned))
    head_text = cleaned[:stat_matches[0].start()] if stat_matches else cleaned
    enhancements = set(int(x) for x in re.findall(r"(?<![\d+])\+\s*(\d{1,2})(?!\d)", head_text))
    if len(enhancements) == 1:
        enhancement = enhancements.pop()
        if enhancement <= 15:
            item["enhancement"] = enhancement
        else:
            warnings.append("강화 단계가 +15보다 높게 읽혔습니다. 직접 확인해 주세요.")

    recognized: list[dict[str, Any]] = []
    recognized_positions: list[int] = []
    for match in stat_matches:
        name, value_text, unit = match.group("stat", "value", "unit")
        # Text explaining a set effect after the panel is not a gear stat.
        prior_set = _SET_RE.search(cleaned[:match.start()])
        if prior_set:
            continue
        value = float(value_text.replace(",", ""))
        if name == "속도" and unit:
            warnings.append("속도가 %로 읽혀 해당 옵션을 제외했습니다.")
            continue
        percent_only = name in ("치명확률", "치명피해", "효과적중", "효과저항")
        if percent_only and not unit:
            warnings.append(f"{name}의 % 기호가 읽히지 않았습니다. 수치를 확인해 주세요.")
        canonical = name + ("%" if unit or percent_only else "")
        # Gear option percentages never exceed 100. In particular, keep an
        # OCR suffix such as 13% -> 139% from becoming an accepted percentage.
        if ((unit or percent_only) and value > 100) or (name == "속도" and value > 200):
            warnings.append(f"{name} 수치가 범위를 벗어나 제외했습니다.")
            continue
        if re.match(r"\s*\+\s*\d", cleaned[match.end():]):
            warnings.append(f"{name}에 추가 수치가 보여 최종 표시 수치를 확인해야 합니다.")
        recognized.append({"stat": canonical, "value": int(value) if value.is_integer() else value})
        recognized_positions.append(match.start())

    if len(recognized) > 5:
        warnings.append("주옵션과 부옵션을 합해 5개보다 많은 옵션이 읽혔습니다. 장비 상세 영역을 확인해 주세요.")
    elif recognized:
        first_label = re.search(r"(?:" + "|".join(STAT_NAMES) + r")" + _STAT_GAP + r"(?=\d|$)", cleaned, re.M)
        if first_label and first_label.start() < recognized_positions[0]:
            item["substats"] = recognized
            warnings.append("첫 번째 옵션의 수치가 읽히지 않아 주옵션을 입력하지 않았습니다.")
        else:
            item["mainstat"] = recognized[0]["stat"]
            item["mainstat_value"] = recognized[0]["value"]
            item["substats"] = recognized[1:]
        names = [stat["stat"] for stat in recognized]
        if len(names) != len(set(names)):
            warnings.append("같은 옵션이 중복해서 읽혔습니다. 주옵션과 부옵션을 수정해 주세요.")

    item["parse_warnings"] = warnings
    item["missing_fields"] = [key for key in ("slot", "set", "enhancement", "mainstat", "mainstat_value") if item[key] is None]
    if not item["substats"]:
        item["missing_fields"].append("substats")
    expected_substats = 4 if item["grade"] == "전설" else (4 if item["grade"] == "영웅" and item["enhancement"] is not None and item["enhancement"] >= 12 else None)
    if expected_substats is not None and len(item["substats"]) != expected_substats:
        if "substats" not in item["missing_fields"]:
            item["missing_fields"].append("substats")
        warnings.append(f"{item['grade']} 장비의 부옵션 {expected_substats}개 중 {len(item['substats'])}개가 읽혔습니다. 누락된 옵션을 직접 입력해 주세요.")
    return item
