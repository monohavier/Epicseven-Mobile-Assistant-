"""Browser-only bridge to the unchanged equipment evaluator and OCR parser."""
import json
from copy import deepcopy
from functools import lru_cache
from app.attainment_outlook import reforge_eligible
from app.evaluator import evaluate_item, get_metadata, default_settings, prepare_inventory_evaluator
from app.meta_targets import judge_date
from app.user_specs import (read_profiles, PRESET_PATH, STAT_FIELDS, PRIORITY_LABELS,
                            normalize_profile, normalize_profile_target, normalize_profiles)
from app.parser import parse_item, layout_text


def _profiles(body):
    if isinstance(body, dict) and "hero_specs" in body:
        return normalize_profiles(body["hero_specs"])
    return read_profiles(PRESET_PATH)


@lru_cache(maxsize=1)
def _inventory_evaluator(settings_json, today):
    settings = json.loads(settings_json)
    settings.update(hero_specs=normalize_profiles(settings["hero_specs"]), _sample_first=True)
    return prepare_inventory_evaluator(settings, today=today)


def dispatch(path, body=None):
    body = body if isinstance(body, dict) else {}
    if path == "/api/gear-planner/meta":
        from app.gear_planner import planner_metadata
        return planner_metadata()
    if path == "/api/gear-planner":
        from app.gear_planner import calculate_plan
        return calculate_plan(body)
    if path == "/api/meta":
        settings = dict(body.get("settings")) if isinstance(body.get("settings"), dict) else {}
        settings.update(hero_specs=_profiles(body), _sample_first=True)
        meta = get_metadata(settings)
        meta.update(default_settings=default_settings(), capture_available=False,
                    ocr_available=True, editing_mode="read_only")
        return meta
    if path == "/api/hero-specs":
        return {"profiles": _profiles(body), "stat_fields": deepcopy(STAT_FIELDS),
                "priority_labels": dict(PRIORITY_LABELS), "editing_mode": "read_only"}
    if path == "/api/validate-hero-spec":
        return {"profile": normalize_profile(body.get("profile"))}
    if path == "/api/validate-hero-spec-delete":
        return normalize_profile_target(body)
    if path == "/api/validate-hero-specs":
        return {"profiles": normalize_profiles(body.get("profiles"))}
    if path == "/api/evaluate":
        settings = dict(body.get("settings") or {})
        if "hero_specs" not in settings:
            settings["hero_specs"] = _profiles(body)
        else:
            settings["hero_specs"] = normalize_profiles(settings["hero_specs"])
        settings["_sample_first"] = True
        item = body.get("item", {})
        # Normal level 85 +15 gear is judged after its reforge unless the
        # request says otherwise (2026-12-08).
        if (isinstance(item, dict) and item.get("evaluate_reforged") is None and item.get("enhancement") == 15 and
                item.get("reforgeable") is not False and reforge_eligible(item)):
            item = {**item, "evaluate_reforged": True}
        return evaluate_item(item, settings, recheck_roll=body.get("recheck_roll"))
    if path == "/api/evaluate-inventory":
        items = body.get("items")
        hero = body.get("hero")
        if hero is not None and (not isinstance(hero, str) or not hero.strip()):
            raise ValueError("강화 추천을 찾을 영웅을 선택해 주세요.")
        recheck = body.get("recheck", False)
        if not isinstance(recheck, bool) or (recheck and not hero):
            raise ValueError("재판별할 영웅을 선택해 주세요.")
        limit = 24 if hero else 8
        if not isinstance(items, list) or not 1 <= len(items) <= limit or any(not isinstance(item, dict) for item in items):
            raise ValueError(f"한 요청에 장비 1~{limit}개의 입력이 필요합니다.")
        settings = dict(body.get("settings") or {})
        if "hero_specs" not in settings:
            settings["hero_specs"] = _profiles(body)
        evaluate, hero_names = _inventory_evaluator(json.dumps(settings, sort_keys=True), judge_date())
        if hero and hero not in hero_names:
            raise ValueError(f"{hero}의 강화 판별 기준을 현재 범위에서 찾을 수 없습니다. "
                             "선택한 등급의 픽률 150위 이내 또는 출시 6개월 미만 영웅의 세팅을 평가합니다.")
        return {"results": [evaluate(item, hero, recheck=recheck) for item in items]}
    if path == "/api/ocr-text":
        lines = body.get("lines") if isinstance(body.get("lines"), list) else []
        text = body.get("text") or (layout_text(lines) if lines else "")
        item = parse_item(text, lines=lines or None)
        warnings = list(item.get("parse_warnings", [])) + list(body.get("warnings", []))
        evidence = body.get("enhancement_evidence")
        if isinstance(evidence, dict):
            value, method = evidence.get("value"), evidence.get("method")
            valid = (isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 15)
            if valid and method == "badge_ocr" and value > 0:
                item["enhancement"] = value
            elif valid and value == 0 and method == "badge_absent_verified" and item.get("slot") and item.get("grade"):
                item["enhancement"] = 0
            else:
                item["enhancement"] = None
            missing = item.get("missing_fields", [])
            if item.get("enhancement") is None:
                if "enhancement" not in missing:
                    missing.append("enhancement")
                warnings.append("강화 표시를 확실히 읽지 못했습니다. 강화 단계를 직접 확인해 주세요.")
            else:
                item["missing_fields"] = [field for field in missing if field != "enhancement"]
        if item.get("grade") == "영웅" and item.get("enhancement") is not None and item["enhancement"] >= 12 and len(item.get("substats", [])) != 4:
            if "substats" not in item["missing_fields"]:
                item["missing_fields"].append("substats")
            warnings.append("영웅 +12 이상 장비의 부옵션 4개를 확인해 주세요.")
        return {"item": item, "warnings": list(dict.fromkeys(warnings)),
                "ocr_available": True, "ocr_text": text, "ocr_lines": lines}
    raise ValueError("지원하지 않는 공개 웹 요청입니다.")


def dispatch_json(path, body_json):
    return json.dumps(dispatch(path, json.loads(body_json) if body_json else None), ensure_ascii=False)
