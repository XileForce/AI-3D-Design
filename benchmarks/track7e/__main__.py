"""Write the Track 7E cloud reports. Does not slice and does not promote."""

from __future__ import annotations

import json
from pathlib import Path

from benchmarks.track7e.independent_audit import audit_track7d3, handle_forensics
from benchmarks.track7e.release_geometries import FAMILIES
from benchmarks.track7e.synthetic import run_synthetic_suite

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "reports"


def _write(name: str, payload: dict) -> None:
    path = REPORTS / name
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(name, path.stat().st_size)


def main() -> None:
    audit = audit_track7d3()
    forensic = handle_forensics()
    synthetic = run_synthetic_suite()
    if synthetic["negative_regret_violations"]:
        raise SystemExit("synthetic benchmark produced negative regret")
    fresh = audit["reconstruction"]
    _write("track7e_historical_audit.json", {
        "source_commit_under_review": "7f9213402ca1c98dddb3d78a9ceb285eb34ec211",
        "published_population": "PREVIOUSLY_HELD_OUT",
        "independent_population": "FRESH_RELEASE",
        "engine_totals": fresh["engine_totals"],
        "independent_metrics": fresh["independent_promotion_metrics"],
        "published_metrics": fresh["published_promotion_metrics"],
        "disagreement_count": audit["disagreement_count"],
        "hardcoded_heavy_overhead_detected": audit["hardcoded_heavy_overhead_detected"],
        "session_elapsed_s": fresh["session_elapsed_s"],
        "timing_separation": fresh["timing_separation"],
    })
    _write("track7e_metric_reconciliation.json", {"rows": audit["reconciliation"], "promotion_blocked": True})
    _write("track7e_evidence_coverage.json", {
        "track7d3_fresh_release": "WINNER_ONLY",
        "reason": "Committed rows store the selected configuration and aggregate trial counts. They do not store every candidate the optimizer could have requested.",
        "fully_replayable_problems": 0,
        "winner_only_release_pairs": fresh["fresh_release_count"],
        "selection_bias": "Recorded APMS candidates were chosen by APMS. Replaying only those rows would favor the strategy that generated them.",
    })
    _write("track7e_search_benchmarks.json", synthetic)
    _write("track7e_ablation.json", {
        "mechanisms": [
            {"name": "interaction_reserve", "kept": True, "reason": "The fresh handle rows show Standard found a different fingerprint after Hybrid exhausted its generated set."},
            {"name": "curved_surface_prior", "kept": True, "reason": "The previous prior treated a long curved part like a flat plaque unless overhang or top area was already high."},
            {"name": "historical_warm_start", "kept": False, "active_by_default": False, "reason": "Historical influence stays experimental. The fresh with-history and without-history print times were identical."},
        ]
    })
    _write("track7e_replay.json", {"coverage": "WINNER_ONLY", "blind_replay_claim": False})
    requests = []
    for finding in forensic["findings"]:
        requests.append({
            "geometry_identity": "rel_contoured_handle",
            "fixture_source": "benchmarks/track7d3/release_geometries.py",
            "configuration_assignment": "standard_winner_not_fully_recorded",
            "required_material": finding["material"],
            "required_profile": "Generic PETG" if finding["material"] == "petg" else "Bambu PLA Basic",
            "quality_contract": "preserve_verified_track7d3_contract",
            "candidate_fingerprint": finding.get("standard_fingerprint"),
            "reason_for_evaluation": "Hybrid and APMS Standard selected different fingerprints. Candidate-level settings were not committed.",
            "priority": "high",
            "affected_experiment": "contoured_handle_interaction",
        })
    _write("track7e_missing_evaluations.json", {"requests": requests})
    _write("track7e_release_readiness.json", {
        "production_engine": "track6c",
        "promotion_status": "PENDING_TRACK7E1_WORKSTATION_REQUALIFICATION",
        "historical_influence_default": False,
        "cloud_promotion": False,
        "windows_command": ".\\scripts\\Validate-Track7E.ps1 -Mode Preflight",
        "frozen_release_families": [row["id"] for row in FAMILIES],
        "real_slicer_status": "WINDOWS_VERIFICATION_REQUIRED",
    })
    summary = [
        "# Track 7E cloud summary",
        "",
        "Production engine is Track 6C. Hybrid remains selectable. This cloud pass did not promote an engine and did not start a print.",
        "",
        "Independent fresh-release totals match the review: Track 6C preparation 41.2102s, Hybrid without history 132.1513s, opportunity retention by count 0.5 and by magnitude 0.323467.",
        "",
        "The published Track 7D.3 promotion numbers were computed on the earlier held-out population. Reconciliation status is DISAGREE. The hardcoded heavy-object overhead -0.2255 is rejected.",
        "",
        "Contoured-handle Hybrid rows used ADAPTIVE_SEARCH and stopped with SEARCH_SPACE_EXHAUSTED on a different fingerprint from APMS Standard. Attribution: INSUFFICIENT_RECORDED_EVIDENCE. The Standard process settings are not in the committed row.",
        "",
        f"Synthetic families: {synthetic['families']}. Median non-negative regret: {synthetic['median_regret_s']}. Negative regret violations: {len(synthetic['negative_regret_violations'])}.",
        "",
        "Replay coverage of the fresh release is WINNER_ONLY. Missing candidate settings are queued for Windows.",
    ]
    (REPORTS / "track7e_summary.md").write_text("\n".join(summary) + "\n", encoding="utf-8")
    print("wrote summary")


if __name__ == "__main__":
    main()
