"""Genuine hierarchical, geometry-aware candidate generation (Track 8C).

Stages:
  A — Valid Track 6C baseline (always preserved)
  B — Geometry-conditioned single-factor changes
  C — Constrained greedy pairwise covering of active parameter interactions
  D — Bounded higher-order (t >= 3) combinations
  E — Sequential local refinement after observed evaluations
  F — Pareto-diverse competitive alternatives

Every proposal carries status metadata distinguishing PROPOSED vs COMPILED vs
APPLIED vs VERIFIED. Hard manufacturing constraints are never relaxed.
"""

from __future__ import annotations

import hashlib
import json
import time
from itertools import combinations
from typing import Any

from studio.optimizer.space import propose_candidates


def canonical_config_key(proposal: dict[str, Any]) -> str:
    """Stable SHA-256 fingerprint of effective manufacturing parameters."""
    effective = {
        "layer_height_mm": round(float(proposal.get("layer_height_mm") or 0.2), 4),
        "wall_loops": int(proposal.get("wall_loops") or 2),
        "infill_density_pct": int(proposal.get("infill_density_pct") or 15),
        "infill_pattern": str(proposal.get("infill_pattern") or "gyroid").lower(),
        "supports": bool(proposal.get("supports", False)),
        "support_policy": str(proposal.get("support_policy") or "automatic").lower(),
        "brim_type": str(proposal.get("brim_type") or "no_brim").lower(),
        "ironing_type": str(proposal.get("ironing_type") or "no ironing").lower(),
        "wall_generator": str(proposal.get("wall_generator") or "classic").lower(),
        "nozzle_mm": round(float(proposal.get("nozzle_mm") or 0.4), 3),
        "material": str(proposal.get("material") or "").lower(),
    }
    return hashlib.sha256(json.dumps(effective, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def extract_active_features(config: dict[str, Any], brief: Any, features: dict[str, Any] | None = None) -> dict[str, Any]:
    """Normalize geometry features with explicit uncertainty flags."""
    feats = features or {}
    inferred = feats.get("inferred") or {}
    policy = str(config.get("support_policy") or getattr(brief, "support_policy", "automatic")).lower()
    mat = str(config.get("material") or getattr(brief, "material", "pla")).lower()
    top_area = float(inferred.get("top_horizontal_area_mm2") or 0.0)
    overhang_area = float(inferred.get("overhang_area_mm2") or 0.0)
    thin_wall = float(inferred.get("min_wall_mm") or 2.4)
    bed_contact = float(inferred.get("bed_contact_mm2") or 500.0)
    height_mm = float(inferred.get("height_mm") or 30.0)
    bridge_mm = float(inferred.get("max_bridge_mm") or 0.0)
    is_aero = "aero" in mat or "foaming" in mat
    is_tpu = "tpu" in mat
    return {
        "support_policy": policy,
        "material": mat,
        "is_aero": is_aero,
        "is_tpu": is_tpu,
        "top_horizontal_area_mm2": top_area,
        "overhang_area_mm2": overhang_area,
        "min_wall_mm": thin_wall,
        "bed_contact_mm2": bed_contact,
        "height_mm": height_mm,
        "max_bridge_mm": bridge_mm,
        "has_exposed_top": top_area >= 50.0,
        "has_overhangs": overhang_area >= 25.0,
        "has_bridges": bridge_mm >= 8.0,
        "thin_feature_risk": thin_wall < 1.2,
        "adhesion_limited": bed_contact < 200.0 or (height_mm > 60.0 and bed_contact < 600.0),
        "strict_support_free": policy == "strict_support_free",
        "supports_allowed": policy in {"automatic", "prefer_support_free", "supports_permitted", "supports_required", "dedicated_support_material"},
        "ironing_compatible": (not is_aero and not is_tpu and top_area >= 50.0),
        "uncertainty": [] if inferred else ["geometry_features_missing_using_conservative_defaults"],
    }


def active_parameter_domains(baseline: dict[str, Any], active: dict[str, Any]) -> tuple[dict[str, list[Any]], list[dict[str, str]]]:
    """Conditional parameter activation driven by geometry, material, and policy."""
    domains: dict[str, list[Any]] = {}
    exclusions: list[dict[str, str]] = []

    nozzle = float(baseline.get("nozzle_mm") or 0.4)
    if active["is_aero"]:
        domains["layer_height_mm"] = [0.20, 0.24, 0.28]
        exclusions.append({"parameter": "layer_height_mm<0.20", "reason": "Foaming PLA Aero policy requires >= 0.20 mm layers."})
    elif nozzle <= 0.4:
        domains["layer_height_mm"] = [0.16, 0.20, 0.24]
    else:
        domains["layer_height_mm"] = [0.24, 0.32, 0.40]

    domains["wall_loops"] = [2, 3, 4] if not active["thin_feature_risk"] else [3, 4]
    domains["infill_density_pct"] = [10, 15, 25] if not active["is_aero"] else [12, 18]
    domains["infill_pattern"] = ["gyroid", "grid"] if not active["is_aero"] else ["gyroid"]
    domains["wall_generator"] = ["arachne", "classic"] if active["thin_feature_risk"] else ["classic", "arachne"]

    if active["adhesion_limited"] or active["is_aero"]:
        domains["brim_type"] = ["outer_only", "no_brim"] if not active["is_aero"] else ["outer_only"]
    else:
        domains["brim_type"] = ["no_brim", "outer_only"]

    if active["ironing_compatible"]:
        domains["ironing_type"] = ["no ironing", "top"]
    else:
        exclusions.append({
            "parameter": "ironing_type",
            "reason": "Disabled for foaming/flexible material or insufficient exposed top area.",
        })

    if active["strict_support_free"]:
        exclusions.append({"parameter": "supports", "reason": "Strict support-free forbids enabling supports."})
    elif active["has_overhangs"] and active["supports_allowed"]:
        domains["supports"] = [False, True]
    else:
        exclusions.append({"parameter": "supports", "reason": "No significant overhang risk detected."})

    return domains, exclusions


def _pairwise_score(candidate: dict[str, Any], keys: list[str], covered: set[tuple[str, Any, str, Any]]) -> int:
    gain = 0
    for k1, k2 in combinations(keys, 2):
        pair = (k1, candidate.get(k1), k2, candidate.get(k2))
        if pair not in covered:
            gain += 1
    return gain


def _record_pairs(candidate: dict[str, Any], keys: list[str], covered: set[tuple[str, Any, str, Any]]) -> None:
    for k1, k2 in combinations(keys, 2):
        covered.add((k1, candidate.get(k1), k2, candidate.get(k2)))


def _is_legal(candidate: dict[str, Any], active: dict[str, Any]) -> tuple[bool, str | None]:
    if active["strict_support_free"] and candidate.get("supports"):
        return False, "strict_support_free_violation"
    if not active["ironing_compatible"] and str(candidate.get("ironing_type") or "no ironing") != "no ironing":
        return False, "ironing_incompatible"
    if active["is_aero"] and float(candidate.get("layer_height_mm") or 0.2) < 0.20:
        return False, "aero_min_layer_height"
    if active["is_aero"] and int(candidate.get("infill_density_pct") or 12) < 12:
        return False, "aero_min_infill"
    return True, None


def _decorate(proposal: dict[str, Any], *, stage: str, baseline: dict[str, Any], reason: str) -> dict[str, Any]:
    out = dict(baseline)
    out.update(proposal)
    out["stage"] = stage
    out["status"] = "PROPOSED"
    out["reason"] = reason
    out["applied"] = False
    out["verified"] = False
    out["config_key"] = canonical_config_key(out)
    return out


def generate_hierarchical_candidates(
    config: dict[str, Any],
    brief: Any,
    features: dict[str, Any] | None = None,
    *,
    capacity: int = 32,
) -> dict[str, Any]:
    """Generate a bounded, deduplicated hierarchical candidate set with accounting."""
    t0 = time.perf_counter()
    active = extract_active_features(config, brief, features)
    domains, exclusions = active_parameter_domains(config, active)
    cap = max(1, int(capacity))

    baseline_cfg = {
        "layer_height_mm": float(config.get("layer_height_mm") or 0.2),
        "wall_loops": int(config.get("wall_loops") or 2),
        "infill_density_pct": int(config.get("infill_density_pct") or 15),
        "infill_pattern": str(config.get("infill_pattern") or "gyroid"),
        "supports": False if active["strict_support_free"] else bool(config.get("supports", False)),
        "support_policy": active["support_policy"],
        "brim_type": str(config.get("brim_type") or ("outer_only" if active["is_aero"] else "no_brim")),
        "ironing_type": "no ironing" if not active["ironing_compatible"] else str(config.get("ironing_type") or "no ironing"),
        "wall_generator": str(config.get("wall_generator") or ("arachne" if active["thin_feature_risk"] else "classic")),
        "nozzle_mm": float(config.get("nozzle_mm") or 0.4),
        "material": active["material"],
    }

    raw_count = 0
    excluded_reasons: dict[str, int] = {}
    seen_keys: set[str] = set()
    rows: list[dict[str, Any]] = []

    def _try_add(cand: dict[str, Any], stage: str, reason: str) -> bool:
        nonlocal raw_count
        raw_count += 1
        legal, why = _is_legal(cand, active)
        if not legal:
            excluded_reasons[why or "illegal"] = excluded_reasons.get(why or "illegal", 0) + 1
            return False
        decorated = _decorate(cand, stage=stage, baseline=baseline_cfg, reason=reason)
        if decorated["config_key"] in seen_keys:
            excluded_reasons["duplicate_effective_config"] = excluded_reasons.get("duplicate_effective_config", 0) + 1
            return False
        seen_keys.add(decorated["config_key"])
        rows.append(decorated)
        return True

    # Stage A — Always preserve valid baseline
    _try_add(baseline_cfg, "A_baseline", "Track 6C baseline")

    # Include legal proposals from legacy space.py for backward compatibility
    try:
        legacy_cfg = {
            "top_shell_layers": 5,
            "bottom_shell_layers": 4,
            "infill_density_pct": baseline_cfg["infill_density_pct"],
            "infill_pattern": baseline_cfg["infill_pattern"],
            "brim_type": baseline_cfg["brim_type"],
            "ironing_type": baseline_cfg["ironing_type"],
            "wall_generator": baseline_cfg["wall_generator"],
            **config,
        }
        legacy = propose_candidates(legacy_cfg, brief, features or {})
        for prop in legacy.get("proposals") or []:
            _try_add(prop, "B_single_change", "Legacy space proposal")
    except (KeyError, TypeError, ValueError):
        pass

    # Stage B — Geometry-conditioned single-factor changes
    active_keys = [k for k, vals in domains.items() if len(vals) >= 2]
    for key in active_keys:
        for val in domains[key]:
            if val == baseline_cfg.get(key):
                continue
            cand = dict(baseline_cfg)
            cand[key] = val
            _try_add(cand, "B_single_change", f"Single change: {key}={val}")

    # Stage C — Constrained greedy pairwise covering array
    universe_pairs: set[tuple[str, Any, str, Any]] = set()
    for k1, k2 in combinations(active_keys, 2):
        for v1 in domains[k1]:
            for v2 in domains[k2]:
                probe = dict(baseline_cfg)
                probe[k1] = v1
                probe[k2] = v2
                if _is_legal(probe, active)[0]:
                    universe_pairs.add((k1, v1, k2, v2))

    covered_pairs: set[tuple[str, Any, str, Any]] = set()
    for existing in rows:
        _record_pairs(existing, active_keys, covered_pairs)

    # Bounded greedy loop to cover uncovered feasible pairs
    stage_c_limit = max(0, cap - len(rows))
    for _ in range(stage_c_limit):
        if len(covered_pairs) >= len(universe_pairs):
            break
        best_cand = None
        best_gain = 0
        for k1, k2 in combinations(active_keys, 2):
            for v1 in domains[k1]:
                for v2 in domains[k2]:
                    if (k1, v1, k2, v2) in covered_pairs:
                        continue
                    cand = dict(baseline_cfg)
                    cand[k1] = v1
                    cand[k2] = v2
                    if not _is_legal(cand, active)[0]:
                        continue
                    gain = _pairwise_score(cand, active_keys, covered_pairs)
                    if gain > best_gain:
                        best_gain = gain
                        best_cand = cand
        if best_cand is None:
            break
        if _try_add(best_cand, "C_pairwise_interaction", f"Covers {best_gain} new active interaction pair(s)"):
            _record_pairs(best_cand, active_keys, covered_pairs)

    # Stage D — Bounded higher-order (t >= 3) combination when space allows
    if len(rows) < cap and len(active_keys) >= 3:
        k1, k2, k3 = active_keys[:3]
        cand = dict(baseline_cfg)
        cand[k1] = domains[k1][-1]
        cand[k2] = domains[k2][-1]
        cand[k3] = domains[k3][-1]
        _try_add(cand, "D_higher_order", f"3-factor interaction: {k1} x {k2} x {k3}")

    # Stage F — Competitive Pareto-oriented extreme (fastest legal & highest-quality legal)
    if len(rows) < cap:
        fast = dict(baseline_cfg)
        if "layer_height_mm" in domains:
            fast["layer_height_mm"] = max(domains["layer_height_mm"])
        if "wall_loops" in domains:
            fast["wall_loops"] = min(domains["wall_loops"])
        if "infill_density_pct" in domains:
            fast["infill_density_pct"] = min(domains["infill_density_pct"])
        _try_add(fast, "F_pareto_alternative", "Fastest legal tradeoff")

    if len(rows) < cap:
        fine = dict(baseline_cfg)
        if "layer_height_mm" in domains:
            fine["layer_height_mm"] = min(domains["layer_height_mm"])
        if "wall_loops" in domains:
            fine["wall_loops"] = max(domains["wall_loops"])
        if "ironing_type" in domains and "top" in domains["ironing_type"]:
            fine["ironing_type"] = "top"
        _try_add(fine, "F_pareto_alternative", "Surface-finish legal tradeoff")

    selected = rows[:cap]
    final_covered: set[tuple[str, Any, str, Any]] = set()
    for r in selected:
        _record_pairs(r, active_keys, final_covered)
    coverage = (len(final_covered) / len(universe_pairs)) if universe_pairs else 1.0
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    return {
        "capacity": cap,
        "proposals": selected,
        "truncated": len(rows) > cap,
        "unavailable": exclusions,
        "stages_present": sorted({row["stage"] for row in selected}),
        "accounting": {
            "raw_proposals": raw_count,
            "unique_effective_configs": len(rows),
            "returned_configs": len(selected),
            "excluded_by_reason": excluded_reasons,
            "active_parameters": active_keys,
            "feasible_pairwise_total": len(universe_pairs),
            "feasible_pairwise_covered": len(final_covered),
            "pairwise_coverage_ratio": round(coverage, 4),
            "generation_ms": round(elapsed_ms, 3),
        },
        "note": "These are legal proposals. None has been sliced or applied.",
    }


def refine_after_observations(
    observed: list[dict[str, Any]],
    domains: dict[str, list[Any]],
    active: dict[str, Any],
    *,
    seen_keys: set[str] | None = None,
    max_new: int = 4,
) -> list[dict[str, Any]]:
    """Stage E — Generate new local neighbors around the best observed configuration."""
    if not observed:
        return []
    ranked = sorted(observed, key=lambda r: float(r.get("objective", float("inf"))))
    best = ranked[0]
    seen = set(seen_keys or set())
    for item in observed:
        seen.add(canonical_config_key(item))

    new_candidates: list[dict[str, Any]] = []
    for key, vals in domains.items():
        if key not in best or len(vals) < 2:
            continue
        for val in vals:
            if val == best.get(key):
                continue
            cand = dict(best)
            cand.pop("objective", None)
            cand[key] = val
            legal, _ = _is_legal(cand, active)
            if not legal:
                continue
            ckey = canonical_config_key(cand)
            if ckey in seen:
                continue
            seen.add(ckey)
            cand["stage"] = "E_sequential_refinement"
            cand["status"] = "PROPOSED"
            cand["config_key"] = ckey
            cand["applied"] = False
            cand["verified"] = False
            new_candidates.append(cand)
            if len(new_candidates) >= max(1, int(max_new)):
                return new_candidates
    return new_candidates
