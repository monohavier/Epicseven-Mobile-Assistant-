"""Validated hero-and-set targets for developer defaults and local overrides."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re

from app.hero_catalog import registered_hero_names
from app.set_names import FOUR_PIECE_SETS, SET_NAMES, canonical_set_name


APP_DIR = Path(__file__).resolve().parent
PRESET_PATH = APP_DIR / "data" / "user_spec_presets.json"
USER_PATH = APP_DIR / "user_data" / "hero_specs.json"
_RULES = json.loads((APP_DIR / "data" / "rules.json").read_text(encoding="utf-8"))
KNOWN_HEROES = registered_hero_names(_RULES["builds"])
KNOWN_SETS = frozenset(SET_NAMES)
MODES = frozenset(("minimum", "target", "around", "optional", "unused"))
PRIORITY_LABELS = {"0": "미사용", "1": "보조", "2": "유효", "3": "중요", "4": "핵심", "5": "최우선"}
STAT_FIELDS = [
    {"key": "공격력", "label": "공격력", "min": 0, "max": 15000, "step": 1, "unit": ""},
    {"key": "방어력", "label": "방어력", "min": 0, "max": 5000, "step": 1, "unit": ""},
    {"key": "생명력", "label": "생명력", "min": 0, "max": 100000, "step": 1, "unit": ""},
    {"key": "속도", "label": "속도", "min": 0, "max": 600, "step": 1, "unit": ""},
    {"key": "치명확률%", "label": "치명확률", "min": 0, "max": 100, "step": 1, "unit": "%"},
    {"key": "치명피해%", "label": "치명피해", "min": 0, "max": 500, "step": 1, "unit": "%"},
    {"key": "효과적중%", "label": "효과적중", "min": 0, "max": 1000, "step": 1, "unit": "%"},
    {"key": "효과저항%", "label": "효과저항", "min": 0, "max": 1000, "step": 1, "unit": "%"},
]
for _field in STAT_FIELDS:
    _field.update(default_mode="optional", default_priority=0)
STAT_LIMITS = {field["key"]: field["max"] for field in STAT_FIELDS}
MAX_PROFILES = 2000


def _text(value, label, maximum):
    if not isinstance(value, str):
        raise ValueError(f"{label}은 글자로 입력해 주세요.")
    if len(value) > maximum:
        raise ValueError(f"{label}은 {maximum}자 이하여야 합니다.")
    return value.strip()


def _source(value):
    if isinstance(value, str):
        return _text(value, "자료 설명", 4000)
    if not isinstance(value, dict):
        raise ValueError("스펙 자료 설명 형식을 확인해 주세요.")
    result = {}
    for key in ("kind", "file", "provided_at", "raw_set_combination", "raw_priority", "original_kind"):
        if key in value:
            result[key] = _text(value[key], "자료 설명", 4000)
    if "matching_workbook_source_rows" in value:
        rows = value["matching_workbook_source_rows"]
        if not isinstance(rows, list) or len(rows) > 300 or any(
                isinstance(row, bool) or not isinstance(row, int) or not 1 <= row <= 100000 for row in rows):
            raise ValueError("원본 영웅 빌드 행 번호를 확인해 주세요.")
        result["matching_workbook_source_rows"] = list(rows)
    return result


def canonical_set_combination(value):
    """Order independent key, retaining multiple copies of two-piece sets."""
    text = _text(value, "장비 세트", 100)
    parts = [part.strip() for part in re.split(r"[+,，]", text)]
    if not parts or any(not part for part in parts):
        raise ValueError("장비 세트를 선택해 주세요.")
    parts = ["적중" if part in ("효적", "효과적중") else canonical_set_name(part) for part in parts]
    if any(part not in KNOWN_SETS for part in parts):
        raise ValueError("지원하는 장비 세트를 선택해 주세요.")
    if sum(4 if part in FOUR_PIECE_SETS else 2 for part in parts) > 6:
        raise ValueError("장비 세트 조합은 총 6부위 이하여야 합니다.")
    return "+".join(sorted(parts, key=lambda part: (part not in FOUR_PIECE_SETS, part)))


def profile_key(profile):
    return profile["hero"], canonical_set_combination(profile["set_combination"])


def normalize_profile_target(target):
    """Validate an exact hero-and-set identity without requiring stat fields."""
    if not isinstance(target, dict):
        raise ValueError("영웅 세팅 선택을 확인해 주세요.")
    hero = _text(target.get("hero"), "영웅 이름", 100)
    if hero not in KNOWN_HEROES:
        raise ValueError("등록된 영웅을 선택해 주세요.")
    return {"hero": hero, "set_combination": canonical_set_combination(target.get("set_combination"))}


def normalize_profile(profile):
    """Validate without equating an unknown target to a zero target."""
    if not isinstance(profile, dict):
        raise ValueError("영웅 스펙 형식을 확인해 주세요.")
    target = normalize_profile_target(profile)
    hero, combination = target["hero"], target["set_combination"]
    stats = profile.get("stats", {})
    if not isinstance(stats, dict) or set(stats) - set(STAT_LIMITS):
        raise ValueError("영웅 스펙의 능력치 이름을 확인해 주세요.")
    normalized = {}
    for stat, maximum in STAT_LIMITS.items():
        entry = stats.get(stat, {})
        if not isinstance(entry, dict):
            raise ValueError(f"{stat} 입력 형식을 확인해 주세요.")
        value = entry.get("value")
        if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or
                                  not math.isfinite(value) or not 0 <= value <= maximum or value != int(value)):
            raise ValueError(f"{stat} 목표는 0~{maximum}의 정수로 입력해 주세요.")
        mode = entry.get("mode", "optional")
        if not isinstance(mode, str) or mode not in MODES:
            raise ValueError(f"{stat} 목표 종류를 확인해 주세요.")
        priority = entry.get("priority", 0)
        if isinstance(priority, bool) or not isinstance(priority, int) or not 0 <= priority <= 5:
            raise ValueError(f"{stat} 우선순위는 0~5의 정수로 입력해 주세요.")
        if mode == "unused" and (value is not None or priority != 0):
            raise ValueError(f"{stat} 미사용은 목표 없음·우선순위 0으로 입력해 주세요.")
        normalized[stat] = {"value": int(value) if value is not None else None, "mode": mode,
                            "priority": priority, "note": _text(entry.get("note", ""), f"{stat} 메모", 1000)}
        if "alternative_targets" in entry:
            alternatives = entry["alternative_targets"]
            if not isinstance(alternatives, list) or len(alternatives) > 10 or any(
                    isinstance(option, bool) or not isinstance(option, (int, float)) or
                    not math.isfinite(option) or not 0 <= option <= maximum or option != int(option)
                    for option in alternatives):
                raise ValueError(f"{stat} 대안 목표를 확인해 주세요.")
            normalized[stat]["alternative_targets"] = [int(option) for option in alternatives]
    result = {"hero": hero, "set_combination": combination, "stats": normalized,
              "notes": _text(profile.get("notes", ""), "스펙 메모", 4000)}
    if "source" in profile:
        result["source"] = _source(profile["source"])
    for key in ("source_file", "source_note", "source_text", "priority_note", "updated_at"):
        if key in profile:
            result[key] = _text(profile[key], "자료 설명", 4000)
    return result


def normalize_profiles(profiles):
    if not isinstance(profiles, list) or len(profiles) > MAX_PROFILES:
        raise ValueError("영웅 스펙 목록 형식을 확인해 주세요.")
    result = {}
    for profile in profiles:
        normalized = normalize_profile(profile)
        result[profile_key(normalized)] = normalized
    return sorted(result.values(), key=lambda row: profile_key(row))


def read_profiles(path):
    """A corrupt saved file is reported, never silently replaced by an empty one."""
    path = Path(path)
    if not path.exists():
        return []
    value = json.loads(path.read_text(encoding="utf-8"))
    return normalize_profiles(value.get("profiles") if isinstance(value, dict) else value)


def merged_profiles(user_path=None, preset_path=None):
    presets = read_profiles(PRESET_PATH if preset_path is None else preset_path)
    saved = read_profiles(USER_PATH if user_path is None else user_path)
    return _merge_normalized_profiles(presets, saved)


def _merge_normalized_profiles(*groups):
    """Apply overrides before counting the final number of distinct profiles."""
    merged = {}
    for group in groups:
        for profile in group:
            merged[profile_key(profile)] = profile
    return normalize_profiles(list(merged.values()))


def profile_payload(user_path=None, preset_path=None):
    return {"profiles": merged_profiles(user_path, preset_path),
            "stat_fields": deepcopy(STAT_FIELDS), "priority_labels": dict(PRIORITY_LABELS)}


def default_profile_payload(preset_path=None):
    """Return shared defaults only, independent of any private override file."""
    return {"profiles": read_profiles(PRESET_PATH if preset_path is None else preset_path),
            "stat_fields": deepcopy(STAT_FIELDS), "priority_labels": dict(PRIORITY_LABELS)}


def save_default_profile(path, profile):
    """Caller holds its save lock; update the deployable defaults document."""
    result = normalize_profile(profile)
    path = Path(path)
    if path.exists():
        document = json.loads(path.read_text(encoding="utf-8"))
        existing = normalize_profiles(document.get("profiles") if isinstance(document, dict) else document)
        document = deepcopy(document) if isinstance(document, dict) else {"schema_version": 1}
    else:
        document = {"schema_version": 1}
        existing = []

    # Editing a value without resending provenance must not erase its origin.
    previous = next((row for row in existing if profile_key(row) == profile_key(result)), None)
    if "source" not in result and previous is not None and "source" in previous:
        result["source"] = deepcopy(previous["source"])
    source = result.get("source")
    if isinstance(source, dict):
        if source.get("kind") and source["kind"] != "developer_default":
            source.setdefault("original_kind", source["kind"])
        source["kind"] = "developer_default"
    else:
        result["source"] = {"kind": "developer_default"}
        if source:
            result["source"]["original_kind"] = source
    result["updated_at"] = datetime.now(timezone.utc).isoformat()
    document["profiles"] = _merge_normalized_profiles(existing, [result])
    document.setdefault("schema_version", 1)

    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)
    return result


def save_user_profile(path, profile):
    """Caller holds its save lock; only overrides are written to the user file."""
    result = normalize_profile(profile)
    if isinstance(result.get("source"), dict):
        source = result["source"]
        if source.get("kind") != "user":
            source["original_kind"] = source.get("kind", "user_provided")
        source["kind"] = "user"
    else:
        result["source"] = "user"
    result["updated_at"] = datetime.now(timezone.utc).isoformat()
    profiles = _merge_normalized_profiles(read_profiles(path), [result])
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps({"schema_version": 1, "profiles": profiles},
                                    ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)
    return result


def delete_profile(path, hero, set_combination):
    """Caller holds its save lock; remove one saved identity and retain a backup."""
    target = normalize_profile_target({"hero": hero, "set_combination": set_combination})
    key = profile_key(target)
    path = Path(path)
    if not path.exists():
        raise ValueError("선택한 영웅·세트의 저장된 세팅을 찾을 수 없습니다.")
    previous_bytes = path.read_bytes()
    document = json.loads(previous_bytes.decode("utf-8"))
    raw_profiles = document.get("profiles") if isinstance(document, dict) else document
    existing = normalize_profiles(raw_profiles)
    deleted = next((row for row in existing if profile_key(row) == key), None)
    if deleted is None:
        raise ValueError("선택한 영웅·세트의 저장된 세팅을 찾을 수 없습니다.")
    document = deepcopy(document) if isinstance(document, dict) else {"schema_version": 1}
    document["profiles"] = [row for row in raw_profiles if profile_key(normalize_profile(row)) != key]
    document.setdefault("schema_version", 1)

    # Keep the complete previous document before replacing the active one.
    backup = path.with_suffix(path.suffix + ".bak")
    backup_temporary = backup.with_suffix(backup.suffix + ".tmp")
    backup_temporary.write_bytes(previous_bytes)
    backup_temporary.replace(backup)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)
    return deleted
