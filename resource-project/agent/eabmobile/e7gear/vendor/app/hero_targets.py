"""Dated, role-and-set matched Hero Library references, not rank requirements."""
from copy import deepcopy
import json
import math
from pathlib import Path


DATA_PATH = Path(__file__).parent / "data" / "hero_targets.json"
TARGET_DATA = json.loads(DATA_PATH.read_text(encoding="utf-8")) if DATA_PATH.exists() else {}
TARGET_PROFILES = {
    row["source_row"]: row
    for row in TARGET_DATA.get("profiles", [])
    if isinstance(row, dict) and isinstance(row.get("source_row"), int)
}
REFERENCE_NOTICE = (
    "같은 역할·세트의 최근 Hero Library 실제 세팅에서 얻은 통계 참고값입니다. "
    "하위 참고는 P25, 권장은 P50, 상단 참고는 P75이며 워로드 최소 스펙이나 확정 사용 조건이 아닙니다. "
    "전체 세팅의 수치이므로 단일 장비에서 목표 달성을 확정하지 않습니다."
)


def target_reference(build):
    """Keep each workbook build's role/set sample separate, including no data."""
    sample = build.get("_sample_reference")
    if isinstance(sample, dict):
        from app.meta_targets import (CATALOG, NOTICE, OFFICIAL_FIRST_TARGET_POLICY, official_display_target,
                                      official_distribution, validated_profile_target)
        source = CATALOG.get("sources", {}).get("fribbels", {})
        official_source = CATALOG.get("sources", {}).get("official", {})
        sample_source = sample.get("sample_source") or {}
        tails = sample.get("tail_supplements") or {}
        official_targets = sample.get("official_targets") or {}
        resolved_tail_statuses = ("resolved_whole_sample", "resolved_tail_subset")
        official_first = sample.get("priority_source") == "official_rta_distribution"
        official_stats_first = sample.get("target_policy") == OFFICIAL_FIRST_TARGET_POLICY
        official_distributions = {key: deepcopy(value) for key, value in sample.get("official_distributions", {}).items()
                                  if isinstance(value, dict) and value.get("grade") == sample.get("official_grade")}
        targets = sample.get("target_values", {})
        if official_first:
            targets = {key: value for key, value in targets.items() if sample.get("assessment_weights", {}).get(key, 0) >= 2}
        if official_stats_first:
            targets = {key: value for key, value in targets.items()
                       if value is not None and validated_profile_target(sample, key, value) == value}
        targets = {key: value for key, value in targets.items()
                   if ((official_stats_first or key not in official_targets) and
                       sample.get("stats", {}).get(key, {}).get("target_source") != "official_display") or
                   value is not None and official_display_target(sample, key) == value}
        targets = {key: value for key, value in targets.items()
                   if key not in tails or tails[key].get("status") in resolved_tail_statuses or
                   official_first and value is not None and official_display_target(sample, key) == value}
        stats = {}
        sample_stats = sample.get("stats", {})
        for key in dict.fromkeys([*sample_stats, *tails, *official_targets]):
            row, tail = sample_stats.get(key, {}), tails.get(key)
            official_display = (official_first and key in targets and targets[key] is not None and
                                official_display_target(sample, key) == targets[key])
            # Display-only official rows must survive for optional priorities,
            # but an alternate grade's histogram can never validate them.
            actual_distribution = official_distribution(sample, key) if official_stats_first else None
            official_reference = (official_stats_first and official_first and row.get("target_source") == "official_display"
                                  and actual_distribution is not None)
            held = tail is not None and tail.get("status") not in resolved_tail_statuses
            subset = tail is not None and tail.get("status") == "resolved_tail_subset"
            if official_display or official_reference:
                displayed_target = targets.get(key) if official_display else None
                official_entry = official_targets.get(key, {})
                display_bin = actual_distribution["display_bin"] if actual_distribution else official_entry.get("display_bin", {})
                official_range = ({"source": "official_display", "lower": display_bin["lower_display_bound"],
                                   "upper": display_bin["upper_display_bound"], "quantile": .75,
                                   "index": display_bin["index"],
                                   "tail_handling_unverified": display_bin["index"] in (0, 9)}
                                  if actual_distribution else row.get("reference_range"))
                if not isinstance(official_range, dict) or official_range.get("source") != "official_display":
                    official_range = {"source": "official_display",
                                      "lower": display_bin.get("lower_display_bound", displayed_target),
                                      "upper": display_bin.get("upper_display_bound"),
                                      "quantile": official_entry.get("quantile", .75)}
                else:
                    official_range = deepcopy(official_range)
                official_range.setdefault("display_bin_index", display_bin.get("index", 9 if tail else None))
                official_range.setdefault("tail_handling_unverified", official_entry.get("tail_handling_unverified",
                    display_bin.get("tail_handling_unverified", bool(tail) or display_bin.get("index") == 9)))
                stats[key] = {
                    "minimum": None, "recommended": displayed_target, "median": None, "upper": None,
                    "sample_count": 0, "source": "official_display", "target_source": "official_display",
                    "range_scope": "official_display", "display_value": displayed_target,
                    "official_grade": sample.get("official_grade"),
                    "observed_at": CATALOG.get("sources", {}).get("official", {}).get("observed_at", CATALOG.get("observed_at")),
                    "source_url": CATALOG.get("sources", {}).get("official", {}).get("url"),
                    "reference_range": deepcopy(official_range),
                }
                if not official_stats_first:
                    stats[key]["sample_reference_range"] = {"minimum": row.get("p25"), "median": row.get("p50"),
                                                            "upper": row.get("p75"), "sample_count": sample.get("sample_count")}
                continue
            if official_stats_first and row.get("target_source") == "official_display":
                held = True
            if (official_stats_first and str(row.get("target_source", "")).startswith("fribbels_") and
                    validated_profile_target(sample, key, row.get("target")) is None):
                held = True
            stats[key] = {
                "minimum": None if held and official_stats_first else row.get("p25"), "recommended": None if held else targets.get(key) if official_first else row.get("target"),
                "median": None if held and official_stats_first else row.get("p50"), "upper": None if held and official_stats_first else row.get("p75"),
                "sample_count": (0 if held else tail.get("used_sample_count", sample.get("sample_count"))
                                 if tail is not None else sample.get("sample_count")),
                "source": "unavailable" if held else "fribbels_same_set_upper_tail" if subset else "fribbels_same_set",
                "range_scope": "unresolved_upper_tail" if held else "upper_tail_subset" if subset else "same_set_full_cohort",
            }
            if official_stats_first:
                stats[key].update(target_source=row.get("target_source"), rta_rank_verified=False)
        return {"hero": build["hero"], "source_row": build["source_row"], "build_type": build["build_type"],
                "set_combination": build["set_combination"],
                "status": "official_weights_only" if sample.get("status") == "official_weights_only" and not targets and not official_distributions else "estimated",
                "applicable": bool(targets),
                "sample_count": sample.get("sample_count"), "priority_source": sample.get("priority_source"),
                "official_grade": sample.get("official_grade"),
                "target_policy": sample.get("target_policy"), "official_distributions": official_distributions,
                "priority_basis": deepcopy(sample.get("priority_basis", {})),
                "observed_at": official_source.get("observed_at", CATALOG.get("observed_at")) if official_stats_first
                               else sample_source.get("observed_at", CATALOG.get("observed_at")),
                "window_start": sample_source.get("window_start", source.get("window_start")),
                "window_end": sample_source.get("window_end", source.get("window_end")),
                "source_url": official_source.get("url") if official_stats_first else sample_source.get("source_url", source.get("url")),
                "sample_source_url": sample_source.get("source_url", source.get("url")),
                "sample_source": deepcopy(sample_source),
                "tail_supplements": deepcopy(tails), "official_targets": deepcopy(official_targets), "stats": stats,
                "warnings": deepcopy(sample.get("warnings", [])), "notice": NOTICE,
                "target_role": "statistical_reference",
                "role_label": "공식 등급별 스탯 분포 · 미확인·표시 상단만 Fribbels 보완" if official_stats_first
                              else "공식 분포 우선 가중치 · 동일 세트 표본 목표" if official_first else "동일 세트 표본 우선"}
    profile = TARGET_PROFILES.get(build["source_row"])
    matches = isinstance(profile, dict) and all(
        profile.get(key) == build.get(key)
        for key in ("source_row", "hero", "build_type", "set_combination")
    )
    result = deepcopy(profile) if matches else {
        "source_row": build["source_row"], "hero": build["hero"],
        "build_type": build["build_type"], "set_combination": build["set_combination"],
        "status": "unavailable", "sample_count": 0, "hero_sample_count": 0,
        "stats": {}, "selection": {}, "warnings": [],
    }
    result["applicable"] = result.get("status") == "estimated"
    result["target_role"] = "statistical_reference"
    result["notice"] = REFERENCE_NOTICE
    result.setdefault("observed_at", TARGET_DATA.get("observed_at"))
    result.setdefault("source_url", TARGET_DATA.get("source", {}).get("url"))
    return result


def statistical_speed_target(build):
    """Keep an explicit official display goal separate from measured quantiles."""
    if "_prepared_speed_reference" in build:
        return build["_prepared_speed_reference"]
    reference = target_reference(build)
    distribution = reference.get("stats", {}).get("속도")
    if not reference["applicable"] or not isinstance(distribution, dict):
        return None
    if distribution.get("target_source") == "official_display":
        target = distribution.get("recommended")
        if (isinstance(target, bool) or not isinstance(target, (int, float)) or
                not math.isfinite(target) or not 0 < target <= 600 or target != int(target)):
            return None
        from app.meta_targets import GRADE_LABELS
        grade = GRADE_LABELS.get(reference.get("official_grade"), "등급별")
        return {**distribution, "comparison_target": target,
                "source": f"공식 실레나 {grade} · 공식 표시 기준 속도 목표",
                "source_url": distribution.get("source_url"),
                "notice": "공식 표시 구간의 기준값을 속도 참고 목표로 사용합니다. 특정 세트의 실측 P75나 확정 최소 속도가 아닙니다.",
                "role_label": reference.get("role_label")}
    values = [distribution.get(key) for key in ("minimum", "recommended", "upper")]
    if any(isinstance(value, bool) or not isinstance(value, (int, float)) or
           not math.isfinite(value) or not 0 < value <= 600 or value != int(value)
           for value in values):
        return None
    if values != sorted(values):
        return None
    return {
        **distribution,
        "source": ("Fribbels Hero Library · 같은 영웅·세트의 상단 부분 표본 P25 · 전체 세트의 전형값 아님"
                   if distribution.get("range_scope") == "upper_tail_subset"
                   else "Fribbels Hero Library · 같은 역할·세트의 최근 실제 세팅 P25"),
        "source_url": reference.get("sample_source_url") if reference.get("target_policy") else reference.get("source_url"),
        "sample_count": distribution.get("sample_count", reference.get("sample_count")),
        "window_start": reference.get("window_start"), "window_end": reference.get("window_end"),
        "role_label": reference.get("role_label"),
        "notice": reference.get("notice", REFERENCE_NOTICE),
    }


def target_metadata(grade=None):
    """Small provenance summary for the settings and source panels."""
    profiles = list(TARGET_PROFILES.values())
    estimated = [row for row in profiles if row.get("status") == "estimated"]
    from app.meta_targets import metadata as sample_metadata
    return {
        "observed_at": TARGET_DATA.get("observed_at"),
        "source": deepcopy(TARGET_DATA.get("source", {})),
        "method": deepcopy(TARGET_DATA.get("method", {})),
        "profile_count": len(profiles), "estimated_profiles": len(estimated),
        "estimated_heroes": len({row.get("hero") for row in estimated}),
        "notice": REFERENCE_NOTICE,
        "sample_catalog": sample_metadata(grade),
    }
