"""Apply saved hero/set goals without changing the source workbook records."""
from copy import deepcopy
import hashlib

from app.user_specs import MAX_PROFILES, PRIORITY_LABELS, canonical_set_combination, normalize_profiles, profile_key


STAT_KEYS = {"공격력": "공격력%", "방어력": "방어력%", "생명력": "생명력%",
             "속도": "속도", "치명확률%": "치명확률%", "치명피해%": "치명피해%",
             "효과적중%": "효과적중%", "효과저항%": "효과저항%"}
PROFILE_STAT_KEYS = {value: key for key, value in STAT_KEYS.items()}


def raw_priority(build, stat):
    """Return a developer's actual 0..5 choice, before relative scaling.

    Flat attack, health and defense share the corresponding percent priority.
    Legacy workbook builds have no 0..5 choice and return None.
    """
    profile = build.get("_user_spec")
    if not isinstance(profile, dict):
        return None
    key = PROFILE_STAT_KEYS.get(stat, stat)
    priority = profile.get("stats", {}).get(key, {}).get("priority")
    return priority if isinstance(priority, int) and not isinstance(priority, bool) and 0 <= priority <= 5 else None


def is_core_priority(build, stat, weight):
    """Keep explicit core choices when a higher priority also exists.

    Relative points still use spec_weights. A priority 4 must not lose its
    core condition merely because another option is priority 5. Highest tied
    priorities and legacy workbook weight 3 remain core as before.
    """
    priority = raw_priority(build, stat)
    return (priority is not None and priority >= 4) or weight == 3


def priority_role(build, stat, weight):
    """Display configured labels independently of their normalized weights."""
    priority = raw_priority(build, stat)
    if priority is not None:
        return PRIORITY_LABELS[str(priority)]
    return "핵심" if weight == 3 else "유효" if weight >= 2 else "보조" if weight > 0 else "비유효"


def clean_spec_profiles(value):
    if not isinstance(value, list) or len(value) > MAX_PROFILES:
        return []
    try:
        return normalize_profiles(value)
    except (ValueError, TypeError, KeyError):
        return []


def spec_weights(profile):
    """Keep ordered priorities within the existing 0..3 scoring scale.

    Optional priority 1 remains supplemental. Priorities 2..5 are useful;
    the highest selected useful priority is the core, including tied priorities.
    With the default maximum 5, they map to 2, 7/3, 8/3 and 3.
    """
    stats = profile.get("stats", {})
    maximum = max((row.get("priority", 0) for row in stats.values()), default=0)
    weights = {}
    for name, key in STAT_KEYS.items():
        priority = stats.get(name, {}).get("priority", 0)
        weights[key] = (priority if priority < 2 else
                        3 if maximum <= 2 else 2 + (priority - 2) / (maximum - 2))
    return weights


def evaluation_builds(original, profiles=None, *, include_samples=False, sample_grade=None):
    """Use only saved hero/set identities when a profile list is supplied.

    None retains source builds for internal workbook comparison. Application
    requests opt into sample profiles, with saved profiles as fallback. An
    empty saved list excludes manual builds but retains available samples.
    """
    if profiles is None and not include_samples:
        return list(original)
    manual_profiles = list(profiles or [])
    by_key = {profile_key(p): p for p in manual_profiles}
    manual_by_key = dict(by_key)
    if include_samples:
        from app.meta_targets import sample_profiles
        for profile in sample_profiles(sample_grade):
            by_key[profile_key(profile)] = profile
    if profiles is None:
        for build in original:
            key = (build["hero"], canonical_set_combination(build["set_combination"]))
            if key not in by_key:
                by_key[key] = None
    result, used = [], set()
    for original_build in original:
        try:
            key = (original_build["hero"], canonical_set_combination(original_build["set_combination"]))
        except ValueError:
            continue
        profile = by_key.get(key)
        if key not in by_key:
            continue
        build = deepcopy(original_build)
        if profile is not None:
            build["_user_spec"] = deepcopy(profile)
            if profile.get("_sample_reference"):
                build["_sample_reference"] = deepcopy(profile["_sample_reference"])
                build["_manual_user_spec"] = deepcopy(manual_by_key.get(key))
        result.append(build)
        used.add(key)
    for key, profile in by_key.items():
        if key in used or profile is None:
            continue
        # Stable, separate identities avoid claiming a workbook row for custom sets.
        digest = hashlib.sha256((key[0] + "\0" + key[1]).encode("utf-8")).hexdigest()
        source_row = 100000 + int(digest[:10], 16)
        sample = profile.get("_sample_reference")
        result.append({"hero": profile["hero"], "set_combination": profile["set_combination"],
                       "build_type": "기본 스펙", "source_row": source_row,
                       "rank": None, "usage_pct": None, "source_url": None,
                       "substat_weights": {key: 0 for key in STAT_KEYS.values()},
                       "notes": "표본 기준 목표·가중치" if sample else "개발자 등록 기본 스펙", "_user_spec": deepcopy(profile),
                       "_custom_build": True,
                       **({"_sample_reference": deepcopy(sample), "_manual_user_spec": deepcopy(manual_by_key.get(key))} if sample else {})})
    return result


def preferred_builds_for_set(builds, equipment_set):
    """Use manual builds only when this hero has no matching sample build.

    A saved primary-set-only profile must not outrank a sourced complete-set
    profile just because its older weights award the same item more points.
    Other item sets and other heroes retain their manual fallback profiles.
    """
    matching = [build for build in builds if equipment_set in build["set_combination"].split("+")]
    # Names are compared without spaces: the workbook's "최강모델 루루카" is the
    # official "최강 모델 루루카", and its stale manual card must not survive
    # beside the official one (2026-12-08).
    same = lambda name: name.replace(" ", "")
    sampled = {same(build["hero"]) for build in matching if build.get("_sample_reference")}
    return [build for build in matching if build.get("_sample_reference") or same(build["hero"]) not in sampled]
