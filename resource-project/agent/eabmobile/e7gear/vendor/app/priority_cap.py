"""Cap how many stats an official-distribution profile marks core and useful.

2026-12-08 director decision: the official distribution counts every stat a
hero ends up with (sets, right mains, artifacts), so bruisers such as 심연의
유피네 came out with five core stats and nearly any gear looked useful. Keep at
most two core (3) and four core-or-useful (>=2) stats, ranked by the official
relative concentration. Stats a user role correction or the prevalence floor
set are never lowered; they count toward the cap first.
"""
from copy import deepcopy


PRIORITY_CAP_POLICY = "official_priority_cap_v1"
MAX_CORE = 2
MAX_USEFUL = 4


def _protected(basis):
    protected = {}
    role = (basis or {}).get("role") or {}
    for stat, weight in (role.get("applied_weights") or role.get("minimum_weights") or {}).items():
        if isinstance(weight, (int, float)) and weight >= 2:
            protected[stat] = max(protected.get(stat, 0), weight)
    for stat in ((basis or {}).get("prevalence_floor") or {}).get("raised", {}):
        protected[stat] = max(protected.get(stat, 0), 2)
    return protected


def cap_priorities(weights, inference, basis=None):
    """Return (weights, cap_basis); cap_basis is None when nothing changed."""
    stats = (inference or {}).get("stats", {}) if isinstance(inference, dict) else {}
    protected = _protected(basis)

    def concentration(stat):
        value = (stats.get(stat) or {}).get("relative_concentration")
        return value if isinstance(value, (int, float)) else -1

    def rank(stat):
        return (stat not in protected, -weights.get(stat, 0), -concentration(stat), stat)

    result = dict(weights)
    core = sorted((s for s, w in result.items() if w == 3), key=rank)
    for stat in core[MAX_CORE:]:
        if protected.get(stat, 0) < 3:
            result[stat] = 2
    useful = sorted((s for s, w in result.items() if w >= 2), key=rank)
    for stat in useful[MAX_USEFUL:]:
        if stat not in protected:
            result[stat] = 1
    lowered = {stat: {"before": weights[stat], "after": result[stat]} for stat in weights if result[stat] != weights[stat]}
    if not lowered:
        return result, None
    return result, {"policy": PRIORITY_CAP_POLICY, "max_core": MAX_CORE, "max_useful": MAX_USEFUL,
                    "lowered": lowered,
                    "reason": "공식 분포 집중도 순으로 핵심은 최대 2개, 핵심·유효는 합쳐 최대 4개까지 반영합니다."}


def apply_priority_cap(reference, hero):
    """Apply the cap to one selected-grade official reference in place."""
    if not isinstance(reference, dict) or reference.get("priority_source") != "official_rta_distribution":
        return reference
    weights = reference.get("assessment_weights")
    if not isinstance(weights, dict) or not weights:
        return reference
    inference = ((hero or {}).get("official_priorities") or {}).get(reference.get("official_grade"))
    capped, cap_basis = cap_priorities(weights, inference, reference.get("priority_basis"))
    if cap_basis is None:
        return reference
    reference["assessment_weights"] = capped
    targets = reference.get("target_values")
    if isinstance(targets, dict):
        reference["target_values"] = {stat: value for stat, value in targets.items() if capped.get(stat, 0) >= 2}
    basis = reference.get("priority_basis")
    if isinstance(basis, dict):
        basis = reference["priority_basis"] = deepcopy(basis)
        basis["priority_cap"] = cap_basis
    return reference
