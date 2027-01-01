"""Explicit six-slot loadout budgets, independent of equipment advice scores.

Each required substat is a separate arithmetic budget. The budgets are never a
claim that all requested stats fit on the same four-substat equipment pieces.
"""
from collections import Counter
from copy import deepcopy
import json
import math
from pathlib import Path

from app.hero_catalog import registered_hero_names
from app.set_names import FOUR_PIECE_SETS, SET_NAMES as CANONICAL_SET_NAMES, canonical_set_name
from app.meta_targets import sample_base_record


DATA = Path(__file__).parent / "data"
RULES = json.loads((DATA / "rules.json").read_text(encoding="utf-8"))
BASE_DATA = json.loads((DATA / "hero_base_stats.json").read_text(encoding="utf-8"))
STATS = ("공격력", "생명력", "방어력", "속도", "치명확률%", "치명피해%", "효과적중%", "효과저항%")
EQUIPMENT_STATS = ("공격력%", "생명력%", "방어력%", "속도", "치명확률%", "치명피해%", "효과적중%", "효과저항%", "공격력", "생명력", "방어력")
SLOTS = tuple(RULES["allowed_mainstats"])
BASE_FIELDS = {"공격력": "base_attack", "생명력": "base_health", "방어력": "base_defense", "속도": "base_speed", "치명확률%": "base_critical_chance", "치명피해%": "base_critical_damage", "효과적중%": "base_effectiveness", "효과저항%": "base_effect_resistance"}
MAIN_VALUES = {"공격력": 525, "생명력": 2835, "방어력": 310, "치명피해%": 70, "치명확률%": 60, "속도": 45,
               **dict.fromkeys(("공격력%", "생명력%", "방어력%", "효과적중%", "효과저항%"), 65)}
# Independently checked against all 24 entries of pinned enums/Set.java.
FOUR_PIECE = FOUR_PIECE_SETS
SET_NAMES = sorted(CANONICAL_SET_NAMES)
# StatCalculator.java from the pinned source below, setBaseValues and
# addAccumulatorArrsToHero. Speed values are base-stat percentages here.
SET_BONUSES = {"공격": {"공격력%": 45}, "생명": {"생명력%": 20}, "방어": {"방어력%": 20},
               "치명": {"치명확률%": 12}, "파멸": {"치명피해%": 60}, "적중": {"효과적중%": 20},
               "저항": {"효과저항%": 20}, "격류": {"생명력%": -10}, "개전": {"생명력%": 20},
               "속도": {"속도": 25}, "복수": {"속도": 12}, "역습": {"속도": 15}, "약화": {"속도": 15}}
SOURCE_ROOT = "https://github.com/fribbels/Fribbels-Epic-7-Optimizer/blob/4e2f6a04041ee20dcc2b534be6ff19d3d4876065/"
FORMULA_SOURCE = SOURCE_ROOT + "backend/src/main/java/com/fribbels/core/StatCalculator.java"
EFFECT_BASE_SOURCE_SHA256 = "0cc0bb8838a0754cd8b2ef54485f40c52fcf37db919c007635f8d27ebc2470b3"
# Explicitly inspected calculatedStatus.lv60SixStarFullyAwakened.eff/efr.
# Zero rows are listed too: an unlisted/new hero must remain unknown.
# herodata.json SHA256: 0cc0bb8838a0754cd8b2ef54485f40c52fcf37db919c007635f8d27ebc2470b3
_EFFECT_BASES = {
    "고독한 늑대 페이라": (18, 0), "기원의 라스": (0, 12), "나락의 세실리아": (0, 0), "노토스": (0, 0),
    "달토끼 도미니엘": (0, 30), "도시의 그림자 슈": (0, 0), "레노아": (0, 0), "리나크": (0, 0),
    "리디카": (0, 0), "리안나 루시엘라": (0, 0), "리제트": (0, 0), "릴리아스": (18, 0),
    "메이드 클로에": (0, 30), "모르트": (0, 0), "미지의 가능성 아카테스": (0, 12), "미지의 개척자 폴리티스": (0, 0),
    "바다의 유령 폴리티스": (0, 0), "방관자 화영": (0, 0), "방랑자 실크": (30, 0), "백은칼날의 아라민타": (30, 0),
    "베로니카": (0, 0), "벨리안": (18, 0), "보건교사 율하": (0, 0), "보검의 군주 이세리아": (0, 0),
    "불신자 리디카": (18, 0), "빌트레드": (0, 0), "빛의 루엘": (0, 12), "사령관 파벨": (0, 0),
    "사르미아": (0, 0), "사막의 보석 바사르": (0, 30), "사자왕 체르미아": (0, 0), "살로메": (0, 0),
    "설화": (0, 0), "셀린": (0, 0), "슈니엘": (0, 30), "슈리": (0, 0), "스트라제스": (0, 0),
    "신월의 루나": (0, 0), "심연의 유피네": (0, 0), "심해의 눈 후미르": (0, 0), "아람": (30, 0),
    "아미드": (0, 30), "아키": (0, 30), "어둠의 목자 디에네": (0, 0), "어둠의 코르부스": (0, 0),
    "어린 셰나": (0, 12), "어린 여왕 샬롯": (0, 0), "에스텔": (0, 0), "엘레나": (0, 30),
    "엘비라": (30, 50), "여름 방학 샬롯": (0, 0), "여명의 서곡 루트비히": (30, 0), "영안의 셀린": (0, 0),
    "오브": (0, 0), "용왕 샤룬": (30, 0), "율하": (0, 0), "은결의 크리스티": (35, 18),
    "은빛 해일 화영": (0, 0), "이바나": (0, 30), "일편고월 벨로나": (0, 0), "자유기사 아로웰": (0, 27),
    "잔혼의 로앤나": (18, 0), "잿빛 숲의 이세리아": (18, 0), "전술형 콜리": (30, 0), "전승의 아미키": (0, 0),
    "조장 아룬카": (0, 18), "조향사 비브리스": (18, 0), "지오": (18, 0), "집행관 빌트레드": (0, 0),
    "창공의 일리나브": (0, 0), "천칭의 주인": (0, 30), "최강모델 루루카": (0, 0), "축제의 에다": (0, 0),
    "카오스교 도끼 대장군": (0, 0), "카웨릭": (0, 0), "쾌속의 기수 세크레트": (30, 0), "토라미": (0, 0),
    "파도의 균열 엘비라": (0, 0), "페른": (0, 0), "폴리티스": (30, 0), "풍기위원 아리아": (0, 0),
    "프리다": (0, 30), "프리렌": (0, 0), "하르세티": (0, 0), "한낮의 유영 플랑": (18, 0),
    "해적 선장 플랑": (18, 0), "헤카테": (0, 0), "현자 바알&세잔": (18, 18), "호반의 마녀 테네브리아": (0, 0),
    "홍염의 아밍": (0, 12), "화원의 리디카": (30, 0), "하루": (0, 0), "후계자 태유": (0, 0),
}


def _finite(value):
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _base_stats(hero):
    record = {**sample_base_record(hero), **BASE_DATA.get("heroes", {}).get(hero, {})}
    result = {stat: record.get(field) for stat, field in BASE_FIELDS.items()}
    effects = (_EFFECT_BASES.get(hero) if BASE_DATA.get("source", {}).get("source_sha256") == EFFECT_BASE_SOURCE_SHA256 else None)
    if effects is not None:
        for stat, value in zip(("효과적중%", "효과저항%"), effects):
            if result[stat] is None:
                result[stat] = value
    return {stat: value if _finite(value) and value >= 0 else None for stat, value in result.items()}


def planner_metadata():
    heroes = []
    for hero in sorted(registered_hero_names(RULES["builds"])):
        base = _base_stats(hero)
        heroes.append({"name": hero, "base_stats": base, "base_stats_known": all(value is not None for value in base.values()),
                       "source_url": BASE_DATA.get("heroes", {}).get(hero, {}).get("source_url") or BASE_DATA.get("source", {}).get("url")})
    return {"heroes": heroes, "slots": list(SLOTS), "stats": list(STATS), "equipment_stats": list(EQUIPMENT_STATS),
            "allowed_mainstats": deepcopy(RULES["allowed_mainstats"]),
            "sets": [{"name": name, "pieces": 4 if name in FOUR_PIECE else 2, "bonuses": deepcopy(SET_BONUSES.get(name, {})),
                      "speed_bonus_unit": "base_percent" if name in ("속도", "복수", "역습", "약화") else None} for name in SET_NAMES],
            "default_main_values": dict(MAIN_VALUES), "main_values_assumption": "90레벨 +15 완성 주옵; 실제 수치로 변경 가능",
            "formula_source": FORMULA_SOURCE, "rounding": "전체 합계를 계산한 뒤 최종 능력치를 정수 내림",
            "notice": "필요 평균은 능력치별 독립 참고값입니다. 네 개 부옵 제약을 함께 충족하는 장비의 존재나 모든 목표의 동시 달성을 보장하지 않습니다."}


def _stat_map(value, names, label, errors, *, nullable=False, base=False):
    if value is None:
        return {}
    if not isinstance(value, dict):
        errors.append(f"{label} 입력 형식을 확인해 주세요.")
        return {}
    result = {}
    for key, number in value.items():
        if key not in names:
            errors.append(f"{label}에 지원하지 않는 능력치가 있습니다: {key}")
        elif number is None and nullable:
            result[key] = None
        elif not _finite(number) or not 0 <= number <= 1000000 or (base and key in STATS[:4] and number <= 0):
            errors.append(f"{label} {key}는 올바른 유한한 양수 또는 0으로 입력해 주세요.")
        else:
            result[key] = number
    return result


def _legal_substat(slot, main, stat):
    return (stat != main and not (slot == "무기" and stat in ("방어력", "방어력%")) and
            not (slot == "갑옷" and stat in ("공격력", "공격력%")))


def calculate_plan(body):
    errors, warnings = [], []
    if not isinstance(body, dict):
        body = {}
        errors.append("계산 입력 형식을 확인해 주세요.")
    hero = body.get("hero")
    hero = hero.strip() if isinstance(hero, str) else ""
    if hero not in registered_hero_names(RULES["builds"]):
        errors.append("등록된 영웅을 선택해 주세요.")
    base = _base_stats(hero)
    base.update(_stat_map(body.get("base_stats"), STATS, "기본 능력치", errors, nullable=True, base=True))
    targets = _stat_map(body.get("targets"), STATS, "목표", errors, nullable=True)
    extras = _stat_map(body.get("extra_stats"), EQUIPMENT_STATS, "추가 능력치", errors)
    for stat, value in targets.items():
        if value is not None and value != int(value):
            errors.append(f"{stat} 목표는 최종 표시 능력치와 같은 정수로 입력해 주세요.")
    for stat, cap in (("치명확률%", 100), ("치명피해%", 350)):
        if targets.get(stat) is not None and targets[stat] > cap:
            errors.append(f"{stat} 목표는 {cap}% 이하여야 합니다.")
    fixed = body.get("fixed_items", [])
    if not isinstance(fixed, list) or len(fixed) > 6:
        errors.append("고정 장비는 최대 6개 목록으로 입력해 주세요.")
        fixed = []
    fixed_by_slot, fixed_raw = {}, Counter()
    counts = Counter()
    for item in fixed:
        if not isinstance(item, dict):
            errors.append("고정 장비 입력 형식을 확인해 주세요.")
            continue
        slot, main, value, set_name = item.get("slot"), item.get("mainstat"), item.get("mainstat_value"), canonical_set_name(item.get("set"))
        if slot not in SLOTS:
            errors.append("고정 장비의 부위를 확인해 주세요.")
            continue
        if slot in fixed_by_slot:
            errors.append(f"{slot} 고정 장비가 중복되었습니다.")
            continue
        fixed_by_slot[slot] = {**item, "set": set_name}
        stage = item.get("enhancement")
        if stage is not None and (not _finite(stage) or not 0 <= stage <= 15 or stage != int(stage)):
            errors.append(f"{slot} 강화 단계는 0부터 15까지의 정수여야 합니다.")
        if main not in RULES["allowed_mainstats"][slot]:
            errors.append(f"{slot}에 허용되지 않는 주옵션입니다.")
        if not _finite(value) or not 0 < value <= 1000000:
            errors.append(f"{slot} 주옵션 수치를 확인해 주세요.")
        elif main in EQUIPMENT_STATS:
            fixed_raw[main] += value
        if set_name not in SET_NAMES:
            errors.append(f"{slot} 세트를 확인해 주세요.")
        else:
            counts[set_name] += 1
        subs = item.get("substats", [])
        if not isinstance(subs, list) or len(subs) > 4:
            errors.append(f"{slot} 부옵션은 최대 4개 목록으로 입력해 주세요.")
            continue
        names = set()
        for sub in subs:
            if not isinstance(sub, dict):
                errors.append(f"{slot} 부옵션 입력 형식을 확인해 주세요.")
                continue
            name, number = sub.get("stat"), sub.get("value")
            if name not in EQUIPMENT_STATS or not _legal_substat(slot, main, name):
                errors.append(f"{slot}에 허용되지 않는 부옵션입니다: {name}")
            elif name in names:
                errors.append(f"{slot} 동일한 부옵션이 중복되었습니다: {name}")
            if isinstance(name, str):
                names.add(name)
            if not _finite(number) or not 0 < number <= 1000000 or (isinstance(name, str) and name.endswith("%") and number > 100):
                errors.append(f"{slot} 부옵션 수치를 확인해 주세요: {name}")
            elif name in EQUIPMENT_STATS:
                fixed_raw[name] += number
        if len(subs) < 4:
            warnings.append(f"{slot} 고정 장비는 입력한 부옵션 {len(subs)}개만 합산했습니다.")
    remaining = [slot for slot in SLOTS if slot not in fixed_by_slot]
    mains_input, sets_input = body.get("planned_mains", {}), body.get("planned_sets", {})
    if not isinstance(mains_input, dict):
        errors.append("남은 주옵션 계획 입력 형식을 확인해 주세요.")
        mains_input = {}
    if not isinstance(sets_input, dict):
        errors.append("남은 세트 계획 입력 형식을 확인해 주세요.")
        sets_input = {}
    sets_input = {slot: canonical_set_name(name) for slot, name in sets_input.items()}
    if set(mains_input) - set(SLOTS) or set(sets_input) - set(SLOTS):
        errors.append("계획에 지원하지 않는 장비 부위가 있습니다.")
    planned_raw, mains = Counter(), {}
    for slot in SLOTS:
        planned_set = sets_input.get(slot)
        if planned_set not in (None, "") and (not isinstance(planned_set, str) or planned_set not in SET_NAMES):
            errors.append(f"{slot} 계획 세트를 확인해 주세요.")
            continue
        if slot in fixed_by_slot:
            if planned_set and planned_set != fixed_by_slot[slot].get("set"):
                errors.append(f"{slot} 고정 장비와 계획 세트가 일치하지 않습니다.")
            continue
        if planned_set:
            counts[planned_set] += 1
        plan = mains_input.get(slot)
        # A missing plan means no main contribution assumed. Fixed left mains
        # are not fabricated merely because their stat type is predetermined.
        if plan is None:
            continue
        if not isinstance(plan, dict):
            errors.append(f"{slot} 주옵션 계획 형식을 확인해 주세요.")
            continue
        stat, value = plan.get("stat"), plan.get("value")
        if stat not in RULES["allowed_mainstats"][slot]:
            errors.append(f"{slot}에 허용되지 않는 계획 주옵션입니다.")
        elif not _finite(value) or not 0 < value <= 1000000:
            errors.append(f"{slot} 계획 주옵션 수치를 확인해 주세요.")
        else:
            planned_raw[stat] += value
            mains[slot] = {"stat": stat, "value": value}
    result = {"valid": not errors, "errors": list(dict.fromkeys(errors)), "hero": hero, "base_stats": base,
              "fixed_count": len(fixed_by_slot), "remaining_slots": remaining, "set_summary": [], "current_stats": {},
              "planned_stats": {}, "requirements": [], "warnings": warnings, "status": "invalid"}
    if errors:
        return result
    set_raw = Counter()
    speed_rate = 0
    for name, count in sorted(counts.items()):
        pieces = 4 if name in FOUR_PIECE else 2
        active = count // pieces
        bonus = {stat: value * active for stat, value in SET_BONUSES.get(name, {}).items()}
        result["set_summary"].append({"name": name, "count": count, "pieces": pieces, "active": active, "bonuses": bonus})
        for stat, value in bonus.items():
            if stat == "속도":
                speed_rate += value / 100
            else:
                set_raw[stat] += value
    total_raw = Counter(extras)
    total_raw.update(fixed_raw)
    total_raw.update(set_raw)

    def totals(raw):
        values = {}
        for stat in STATS:
            value = base[stat]
            if value is None:
                values[stat] = None
            elif stat in STATS[:3]:
                values[stat] = value * (1 + raw.get(stat + "%", 0) / 100) + raw.get(stat, 0)
            elif stat == "속도":
                values[stat] = value * (1 + speed_rate) + raw.get(stat, 0)
            else:
                values[stat] = value + raw.get(stat, 0)
        return values

    current_raw = totals(total_raw)
    total_raw.update(planned_raw)
    complete_raw = totals(total_raw)
    # Avoid binary floating point turning e.g. exact 3300 into 3299.999999999.
    shown = lambda value: math.floor(value + 1e-9) if value is not None else None
    current, planned = ({stat: shown(value) for stat, value in values.items()} for values in (current_raw, complete_raw))
    result.update(current_stats=current, planned_stats=planned, current_raw_stats=current_raw, planned_raw_stats=complete_raw,
                  planned_mains=mains, planned_sets={slot: sets_input[slot] for slot in remaining if sets_input.get(slot)})
    for stat in STATS:
        target = targets.get(stat)
        required_stat = stat + "%" if stat in STATS[:3] else stat
        eligible = [slot for slot in remaining if _legal_substat(slot, mains.get(slot, {}).get("stat"), required_stat)]
        known = planned[stat] is not None
        gap = max(0, target - planned[stat]) if target is not None and known else None
        raw_gap = max(0, target - complete_raw[stat]) if target is not None and known else None
        required = raw_gap / base[stat] * 100 if raw_gap is not None and stat in STATS[:3] and base[stat] else raw_gap
        if required is not None and required < 1e-9:
            required = 0
        if required is not None and stat not in STATS[:3]:
            # Substat values are whole units, and total display rounds down.
            required = math.ceil(required - 1e-9)
        status = ("no_target" if target is None else "unknown_base" if not known else "met" if gap == 0 else
                  "requires_substats" if eligible else "no_eligible_slots")
        result["requirements"].append({"stat": stat, "target": target, "current": current[stat], "planned": planned[stat], "gap": gap,
                                       "required_stat": required_stat, "required_total": required, "eligible_slots": eligible,
                                       "average_required": required / len(eligible) if required is not None and eligible else None,
                                       "status": status})
    selected = [row for row in result["requirements"] if row["target"] is not None]
    result["status"] = ("no_targets" if not selected else "needs_base_stats" if any(row["status"] == "unknown_base" for row in selected) else
                        "target_met" if all(row["status"] == "met" for row in selected) else
                        "insufficient_slots" if any(row["status"] == "no_eligible_slots" for row in selected) else "needs_equipment")
    warnings.extend([
        "현재 합계 = 영웅 기본 능력치 + 추가 능력치 + 고정 장비 + 명시한 최종 세트 계획의 완성 효과입니다. 계획 합계에는 남은 주옵션도 더합니다.",
        "세트 효과는 고정 장비와 남은 세트 계획의 실제 개수로만 적용했습니다. 세트 미선택 부위는 세트 완성을 가정하지 않습니다.",
        "각 필요 평균은 독립적인 요구치입니다. 한 장비의 부옵션 네 개 및 강화 횟수를 동시에 배분한 결과가 아니며 목표 동시 달성이나 해당 장비의 존재를 보장하지 않습니다.",
        "공격력·생명력·방어력의 필요 부옵은 % 옵션만으로 보충하는 시나리오입니다. 추가 고정 수치 부옵으로도 보충할 수 있습니다.",
        "추가 능력치는 선택한 자동 보정 또는 직접 입력값을 반영합니다. 상시 패시브·전투 중 버프·행동 게이지는 자동 계산하지 않습니다.",
    ])
    unspecified = [slot for slot in remaining if slot not in mains]
    if unspecified:
        warnings.append("주옵션 미계획 부위(" + ", ".join(unspecified) + ")는 주옵 수치를 더하지 않았으며 부옵 가능 부위는 잠정값입니다.")
    if any(value is None for value in base.values()):
        warnings.append("확인되지 않은 기본 능력치는 0으로 간주하지 않습니다. 해당 기본 능력치를 직접 입력해 주세요.")
    result["warnings"] = list(dict.fromkeys(warnings))
    return result
