"""Independent speed fit: sourced base stats and explicit loadout assumptions."""
from pathlib import Path
import json
import math

from app.policies import assessment_weights, speed_requirement
from app.meta_targets import sample_base_record


DATA_PATH = Path(__file__).parent / "data" / "hero_base_stats.json"
BASE_DATA = json.loads(DATA_PATH.read_text(encoding="utf-8")) if DATA_PATH.exists() else {"heroes": {}}
SPEED_SET_RATES = {"속도": .25, "약화": .15, "역습": .15, "복수": .12}


def speed_set_rate(build):
    return sum(SPEED_SET_RATES.get(name, 0) for name in build["set_combination"].split("+"))


def base_speed_for(hero):
    row = {**sample_base_record(hero), **BASE_DATA.get("heroes", {}).get(hero, {})}
    exclusive = row.get("exclusive_equipment_speed", 0 if row.get("has_speed_exclusive_equipment") is not True else None)
    return {"base_speed": row.get("base_speed"),
            "base_speed_source": row.get("source_url") or BASE_DATA.get("source", {}).get("url"),
            "base_speed_provider": BASE_DATA.get("source", {}).get("provider"),
            "exclusive_equipment_speed": exclusive,
            "exclusive_equipment_speed_source": row.get("exclusive_equipment_speed_source"),
            "speed_equipment_note": row.get("speed_equipment_note")}


def speed_budget(item, build, settings):
    requirement = speed_requirement(item, build, settings)
    base_record = base_speed_for(build["hero"])
    config = settings.get("build_speed_budgets", {}).get(str(build["source_row"]), {})
    base = config.get("base_speed", base_record["base_speed"])
    base_source = "사용자 입력 기본 속도" if "base_speed" in config else base_record["base_speed_source"]
    target = requirement["target_speed"]
    boots = config.get("boots_speed", 45)
    extra = config.get("extra_speed", 0)
    exclusive = config.get("exclusive_equipment_speed", base_record["exclusive_equipment_speed"])
    # Saved extra_speed historically included the equipped EE's contribution.
    # Preserve that total override; a separate EE override opts into separation.
    extra_overrides_exclusive = "extra_speed" in config and "exclusive_equipment_speed" not in config
    exclusive_applied = 0 if extra_overrides_exclusive else exclusive
    speed_main = item.get("slot") == "신발" and item.get("mainstat") == "속도"
    if speed_main and boots == 0:
        # Zero means a non-speed-main boot plan, inconsistent with this item.
        boots = 45
    if item.get("slot") == "신발" and not speed_main:
        boots = 0
    weight = assessment_weights(build).get("속도", 0)
    coefficient = 2 * weight / 3 if weight >= 2 else 0
    current = item.get("mainstat_value") if speed_main else next(
        (s.get("value") for s in item.get("substats", []) if s.get("stat") == "속도"), 0)
    has_speed = speed_main or any(s.get("stat") == "속도" for s in item.get("substats", []))
    applicable = requirement["applicable"] and (requirement["hard_requirement"] or settings.get("speed_average_scoring_enabled", True))
    known = bool(applicable and base is not None and target is not None and
                 exclusive_applied is not None and item.get("enhancement") is not None and current is not None)
    result = {"applicable": bool(applicable), "known": known,
              "status": "not_applicable" if not applicable else "inputs_unknown" if not known else "calculated",
              "base_speed": base, "base_source": base_source, "target_speed": target,
              "speed_set_bonus": base * speed_set_rate(build) if base is not None else 0,
              "speed_set_rate": speed_set_rate(build),
              "boots_speed": boots, "extra_speed": extra,
              "exclusive_equipment_speed": exclusive,
              "exclusive_equipment_speed_source": "사용자 입력 전용장비 속도" if "exclusive_equipment_speed" in config else base_record["exclusive_equipment_speed_source"],
              "exclusive_equipment_speed_applied": exclusive_applied,
              "extra_speed_overrides_exclusive_equipment": extra_overrides_exclusive,
              "exclusive_equipment_assumption": "사용자 지정 전체 추가 속도" if extra_overrides_exclusive else "전용장비 최대속도 가정" if exclusive else None,
              "contributing_slots": 5 if boots > 0 else 6,
              "required_substat_total": None, "average_required": None,
              "average_met": None, "stage_met": None,
              "minimum_check": {"known": False, "basis": "unknown", "met": None, "status": "unknown", "current": None, "minimum": None, "shortfall": None},
              "current_speed": current, "comparison_speed": current,
              "comparison_minimum": None, "speed_delta": None, "stage_delta": None,
              "remaining_opportunities": None, "point_adjustment": 0, "point_adjustment_raw": 0,
              "score_adjustment_applied": False,
              "coefficient": coefficient, "comparison_kind": "boots_main" if speed_main else "substat",
              "notice": "기본 속도는 60레벨·6각성 공개 게임 데이터입니다. 기본 속도 증가 세트(속도25%·약화15%·역습15%·복수12%), 전용장비 추가 속도, 신발45와 최종 표기 속도의 내림을 고려해 필요한 부옵 합계를 올림합니다. 속도 신발을 사용하는 빌드는 남은5부위의 필요 평균으로 현재 장비를 비교합니다. 평균과의 차이 × 속도 환산 계수 × 영웅 상대 우선순위는 독립 속도 적합 비교값이며 추천·부옵 성장점수에 합산하지 않습니다. 다른 부위의 실제 수치를 확인한 결과나 게임 장비점수가 아닙니다. 전투 중 버프·행동게이지·특수 패시브는 합산하지 않습니다. 평균 미달만으로 장비를 처분하지 않습니다."}
    if requirement["total_speed"] is not None and requirement["target_met"] is not None:
        result["minimum_check"] = {"known": True, "basis": "actual_total", "met": requirement["target_met"],
                                   "status": "met" if requirement["target_met"] else "below",
                                   "current": requirement["total_speed"], "minimum": target,
                                   "shortfall": requirement["shortfall"]}
    if not known:
        return result
    required = math.ceil(max(0, target - base - result["speed_set_bonus"] - exclusive_applied - boots - extra))
    average = required / result["contributing_slots"]
    stage = item["enhancement"]
    remaining = max(0, 5 - int(stage) // 3 - int(item.get("grade") == "영웅" and stage < 12)) if has_speed and item.get("grade") in ("전설", "영웅") else 0
    comparison = boots if speed_main else average
    delta = current - comparison
    # Existing speed can receive a surplus bonus. Hypothetical future rolls cannot.
    # Missing speed never receives future growth; heroic +12 reveals a new stat.
    minimum = comparison if stage == 15 or speed_main else max(0, comparison - remaining * 3)
    stage_delta = 0 if speed_main and stage < 15 else delta if delta > 0 else min(0, current - minimum)
    adjustment = stage_delta * coefficient
    result.update(required_substat_total=required, average_required=round(average, 3),
                  comparison_minimum=round(minimum, 3), speed_delta=round(delta, 3),
                  stage_delta=round(stage_delta, 3), remaining_opportunities=0 if speed_main else remaining,
                  point_adjustment=round(adjustment, 1), point_adjustment_raw=adjustment,
                  average_met=delta >= -1e-9, stage_met=current >= minimum - 1e-9)
    if result["minimum_check"]["basis"] != "actual_total":
        average_met = result["average_met"]
        result["minimum_check"] = {"known": True, "basis": "slot_average", "met": average_met,
                                   "status": "met" if average_met else "growth_required" if stage < 15 and (speed_main or result["stage_met"]) else "below",
                                   "current": current, "minimum": round(comparison, 3),
                                   "shortfall": round(max(0, comparison - current), 3)}
    if stage < 15 and not speed_main:
        result["notice"] += " 미완성 장비의 감점은 남은 속도 상승 기회마다 +3이라는 개인 비교를 사용하며, 미래 속도로 가점을 주지 않습니다. 재련 상승은 최초 수치와 강화 이력을 모르므로 더하지 않습니다."
    if speed_main and config.get("boots_speed") == 0:
        result["notice"] += " 현재 속도 주옵 신발이므로 비속도 신발 가정0 대신 기본 완성 주옵45를 비교에 사용합니다."
    return result
