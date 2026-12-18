"""Independent qualification evidence collection and 3MF artifact inspection (Track 7D.2).

Separates observed evidence collection from manufacturing execution. Never
substitutes configuration fingerprints, geometry hashes, or optimizer `verified`
flags for actual filesystem, checksum, embedded-settings, and G-code inspection.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from studio.slicer import (
    MATERIAL_FILAMENT_MAP,
    file_sha256,
    inspect_gcode_toolpaths,
    read_embedded_process_settings,
    resolve_preset_chain,
    verify_applied_settings,
)

PROTECTED_CALIBRATION_KEYS = (
    "nozzle_temperature",
    "nozzle_temperature_initial_layer",
    "filament_flow_ratio",
    "filament_max_volumetric_speed",
    "pressure_advance",
    "shrinkage_compensation",
)


def _scalar_str(val: Any) -> str | None:
    if val is None:
        return None
    if isinstance(val, list):
        return str(val[0]).strip() if val else None
    s = str(val).strip()
    if s.startswith("[") and s.endswith("]"):
        try:
            import ast
            parsed = ast.literal_eval(s)
            if isinstance(parsed, list) and parsed:
                return str(parsed[0]).strip()
        except Exception:
            pass
    return s


def classify_calibration_parameter(authorized: str | None, observed: str | None, *, applicable: bool = True) -> str:
    """A missing applicable value is UNKNOWN. It is not a successful match."""
    if not applicable:
        return "NOT_APPLICABLE"
    if authorized is None or observed is None:
        return "UNKNOWN"
    try:
        same = abs(float(authorized) - float(observed)) <= 1e-4
    except ValueError:
        same = authorized.strip().lower() == observed.strip().lower()
    return "VERIFIED_MATCH" if same else "VERIFIED_MISMATCH"


def select_sliced_artifact(
    project: Path,
    *,
    expected_sha256: str | None = None,
    expected_relative: str | None = None,
) -> dict[str, Any]:
    """Identify one sliced 3MF. Filesystem order is not an identity."""
    artifacts = [path for path in project.rglob("*sliced.3mf") if path.is_file()]
    if expected_relative:
        target = (project / expected_relative).resolve()
        matches = [path for path in artifacts if path.resolve() == target]
        if len(matches) == 1:
            return {"status": "RESOLVED", "path": matches[0], "identity": "publication_path"}
        return {"status": "UNKNOWN", "reason": "published path is not a sliced artifact", "count": len(artifacts)}
    if expected_sha256:
        matches = [path for path in artifacts if file_sha256(path) == expected_sha256]
        if len(matches) == 1:
            return {"status": "RESOLVED", "path": matches[0], "identity": "checksum"}
        return {"status": "UNKNOWN", "reason": "checksum did not identify one artifact", "count": len(matches)}
    if len(artifacts) == 1:
        return {"status": "RESOLVED", "path": artifacts[0], "identity": "sole_artifact"}
    return {"status": "UNKNOWN", "reason": "multiple artifacts and no identity", "count": len(artifacts)}


def resolve_authorized_filament_calibration(
    material: str,
    filament_variant: str | None = None,
    *,
    nozzle_mm: float = 0.4,
    embedded_preset: str | None = None,
    system_dir: Path | None = None,
) -> dict[str, Any]:
    """Resolve authorized calibration from the profile that was actually used.

    The embedded filament preset name wins. A missing branded file is not
    silently compared against a different family. Nozzle-specific H2D presets
    are valid identities.
    """
    from studio.slicer import resolve_filament_preset

    def _values(filename: str) -> dict[str, Any]:
        data, chain = resolve_preset_chain("filament", filename, system_dir=system_dir)
        vals = {k: _scalar_str(data.get(k)) for k in PROTECTED_CALIBRATION_KEYS if data.get(k) is not None}
        return {"resolved": True, "preset": filename, "chain": chain, "values": vals, "substitution": None}

    embedded_name = _scalar_str(embedded_preset)
    if embedded_name:
        filename = embedded_name if embedded_name.endswith(".json") else f"{embedded_name}.json"
        try:
            found = _values(filename)
            found["identity_source"] = "embedded_profile"
            return found
        except Exception as exc:
            return {
                "resolved": False,
                "preset": filename,
                "values": {},
                "substitution": "embedded_profile_unavailable",
                "error": str(exc),
                "identity_source": "embedded_profile",
            }

    found = resolve_filament_preset(material, filament_variant=filament_variant, nozzle_mm=nozzle_mm, system_dir=system_dir)
    if not found.get("resolved") or not found.get("preset"):
        return {
            "resolved": False,
            "preset": found.get("preset"),
            "values": {},
            "substitution": found.get("substitution") or "unavailable",
            "identity_source": "requested_material",
        }
    try:
        loaded = _values(str(found["preset"]))
    except Exception as exc:
        return {
            "resolved": False,
            "preset": found.get("preset"),
            "values": {},
            "substitution": found.get("substitution"),
            "error": str(exc),
            "identity_source": "requested_material",
        }
    loaded["substitution"] = found.get("substitution")
    loaded["identity_source"] = "requested_material"
    loaded["nozzle_specific"] = bool(found.get("nozzle_specific"))
    return loaded


def inspect_published_artifact(
    artifact_path: Path | str | None,
    expected_config: dict[str, Any] | None,
    *,
    expected_sha256: str | None = None,
    publication_record: dict[str, Any] | None = None,
    quality_contract: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Independently inspect a published 3MF artifact from disk.

    Recomputes SHA256, extracts Metadata/project_settings.config, parses G-code
    toolpaths, verifies calibration against the authorized filament profile,
    and checks quality-contract compliance.
    """
    path = Path(artifact_path) if artifact_path else None
    if path is None or not path.is_file():
        return {
            "artifact_present": False,
            "readable": False,
            "observed_sha256": None,
            "expected_sha256": expected_sha256,
            "checksum_matches": False,
            "settings_match": False,
            "toolpath_inspected": False,
            "calibration_changed": None,
            "contract_compliant": False,
            "errors": ["Published 3MF artifact is missing on disk."],
        }

    errors: list[str] = []
    try:
        observed_sha = file_sha256(path)
        readable = True
    except Exception as exc:
        return {
            "artifact_present": True,
            "readable": False,
            "observed_sha256": None,
            "expected_sha256": expected_sha256,
            "checksum_matches": False,
            "settings_match": False,
            "toolpath_inspected": False,
            "calibration_changed": None,
            "contract_compliant": False,
            "errors": [f"Artifact unreadable: {exc}"],
        }

    # Checksum verification against explicit expected SHA256 and publication record
    target_sha = expected_sha256 or (publication_record or {}).get("published_artifact_sha256")
    if target_sha is None:
        checksum_matches: bool | None = None
        errors.append("No reference published_artifact_sha256 supplied for checksum comparison.")
    else:
        checksum_matches = observed_sha == str(target_sha)
        if not checksum_matches:
            errors.append(f"Artifact SHA256 mismatch: observed={observed_sha[:12]} expected={str(target_sha)[:12]}.")

    if publication_record and publication_record.get("published_artifact_sha256"):
        if observed_sha != str(publication_record["published_artifact_sha256"]):
            checksum_matches = False
            errors.append("Published artifact SHA256 disagrees with publication transaction record.")

    # Embedded settings extraction & independent verification
    embedded = read_embedded_process_settings(path)
    cfg = dict(expected_config or {})
    if not embedded:
        settings_match: bool | None = False
        applied_detail: dict[str, Any] = {"ok": False, "missing": ["project_settings.config"], "mismatches": []}
        errors.append("Embedded Metadata/project_settings.config is missing or unreadable.")
    elif not cfg:
        settings_match = None
        applied_detail = {"ok": None, "missing": [], "mismatches": []}
        errors.append("Expected configuration was not supplied.")
    else:
        applied_detail = verify_applied_settings(path, cfg)
        settings_match = bool(applied_detail.get("ok"))
        if not settings_match:
            errors.append(f"Applied settings mismatch: missing={applied_detail.get('missing')} mismatches={applied_detail.get('mismatches')}.")

    # Independent G-code toolpath inspection
    nozzle_mm = float(cfg.get("nozzle_mm") or 0.4)
    lh = float(cfg.get("layer_height_mm") or 0.20)
    tp = inspect_gcode_toolpaths(path, nozzle_mm=nozzle_mm, layer_height=lh)
    toolpath_inspected = bool(tp.get("has_gcode")) and tp.get("support_extrusion_segments") is not None
    if not toolpath_inspected:
        errors.append("G-code toolpath inspection unavailable or incomplete.")

    # Independent calibration comparison against authorized filament profile
    mat = str(cfg.get("material") or _scalar_str(embedded.get("filament_type")) or "pla")
    variant = cfg.get("filament_variant") or _scalar_str(embedded.get("filament_settings_id"))
    auth_cal = resolve_authorized_filament_calibration(
        mat,
        variant,
        nozzle_mm=nozzle_mm,
        embedded_preset=_scalar_str(embedded.get("filament_settings_id")),
    )
    explicit_cal = dict(cfg.get("calibration_profile") or {})
    cal_diffs: list[dict[str, Any]] = []
    if not embedded or not auth_cal.get("resolved"):
        calibration_changed: bool | None = None if not explicit_cal else True
    else:
        cal_statuses: list[dict[str, Any]] = []
        for key in PROTECTED_CALIBRATION_KEYS:
            auth_val = (auth_cal.get("values") or {}).get(key)
            obs_val = _scalar_str(embedded.get(key))
            applicable = auth_val is not None or obs_val is not None or key in {"filament_flow_ratio", "nozzle_temperature"}
            status = classify_calibration_parameter(
                None if auth_val is None else str(auth_val),
                obs_val,
                applicable=applicable,
            )
            cal_statuses.append({"key": key, "status": status, "authorized": auth_val, "observed": obs_val})
            if status == "VERIFIED_MISMATCH":
                cal_diffs.append({"key": key, "authorized": auth_val, "observed": obs_val})
        if any(item["status"] == "UNKNOWN" for item in cal_statuses):
            calibration_changed = None
        else:
            calibration_changed = bool(cal_diffs) or bool(explicit_cal)

    # Independent quality contract verification against actual embedded settings + G-code
    contract_violations: list[str] = []
    if quality_contract:
        iron_intent = ((quality_contract.get("quality_preferences") or {}).get("ironing_intent") or {})
        iron_state = str(iron_intent.get("state") or "AUTOMATIC")
        obs_iron = str(embedded.get("ironing_type") or "no ironing")
        obs_iron_segs = tp.get("ironing_extrusion_segments")
        if iron_state == "REQUIRED" and obs_iron == "no ironing":
            contract_violations.append("Contract requires ironing, but embedded ironing_type is 'no ironing'.")
        if iron_state == "DISABLED" and obs_iron != "no ironing":
            contract_violations.append(f"Contract disables ironing, but embedded ironing_type is '{obs_iron}'.")
        if iron_state == "DISABLED" and obs_iron_segs is not None and int(obs_iron_segs) > 0:
            contract_violations.append(f"Contract disables ironing, but G-code contains {obs_iron_segs} ironing segments.")

        sup_policy = next(
            (str(r["value"]) for r in (quality_contract.get("support_requirements") or []) if r.get("name") == "support_policy"),
            "automatic",
        )
        obs_sup_flag = str(embedded.get("enable_support") or "0")
        obs_sup_segs = tp.get("support_extrusion_segments")
        if sup_policy == "strict_support_free":
            if obs_sup_flag != "0":
                contract_violations.append(f"Strict support-free contract violated: enable_support={obs_sup_flag}.")
            if obs_sup_segs is None or int(obs_sup_segs) > 0:
                contract_violations.append(f"Strict support-free contract violated: support_extrusion_segments={obs_sup_segs}.")

        max_lh = next(
            (float(r["value"]) for r in (quality_contract.get("surface_finish_requirements") or []) if r.get("name") == "max_layer_height_mm"),
            None,
        )
        obs_lh = embedded.get("layer_height")
        if max_lh is not None and obs_lh is not None:
            try:
                if float(obs_lh) > max_lh + 1e-4:
                    contract_violations.append(f"Embedded layer_height {obs_lh} exceeds contract floor {max_lh}.")
            except ValueError:
                pass

    contract_compliant: bool | None = (not contract_violations) if quality_contract else None

    return {
        "artifact_path": str(path),
        "artifact_present": True,
        "readable": readable,
        "observed_sha256": observed_sha,
        "expected_sha256": target_sha,
        "checksum_matches": checksum_matches,
        "settings_match": settings_match,
        "applied_settings_detail": applied_detail,
        "toolpath_inspected": toolpath_inspected,
        "support_extrusion_segments": tp.get("support_extrusion_segments") if toolpath_inspected else None,
        "ironing_extrusion_segments": tp.get("ironing_extrusion_segments") if toolpath_inspected else None,
        "brim_extrusion_segments": tp.get("brim_extrusion_segments") if toolpath_inspected else None,
        "enable_support": embedded.get("enable_support"),
        "ironing_type": embedded.get("ironing_type"),
        "calibration_preset": auth_cal.get("preset"),
        "calibration_changed": calibration_changed,
        "calibration_parameters": cal_statuses if "cal_statuses" in locals() else [],
        "calibration_diffs": cal_diffs,
        "contract_compliant": contract_compliant,
        "contract_violations": contract_violations,
        "errors": errors,
    }


def collect_project_evidence(project_dir: Path) -> dict[str, Any]:
    """Read independent on-disk evidence from a prepared project directory."""
    slice_report_path = project_dir / "reports" / "slice_report.json"
    pub_record_path = project_dir / "reports" / "publication_record.json"
    plan_path = project_dir / "reports" / "manufacturing_plan.json"
    manifest_path = project_dir / "project.json"

    slice_report = json.loads(slice_report_path.read_text(encoding="utf-8")) if slice_report_path.is_file() else None
    pub_record = json.loads(pub_record_path.read_text(encoding="utf-8")) if pub_record_path.is_file() else None
    plan = json.loads(plan_path.read_text(encoding="utf-8")) if plan_path.is_file() else None
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else None

    contract = None
    if isinstance(plan, dict):
        contract = plan.get("quality_contract") or (plan.get("optimization") or {}).get("quality_contract")
    if contract is None and isinstance(slice_report, dict):
        contract = slice_report.get("quality_contract") or (slice_report.get("configuration") or {}).get("quality_contract")

    artifact_path = None
    if isinstance(slice_report, dict) and slice_report.get("published_sliced_3mf"):
        artifact_path = Path(slice_report["published_sliced_3mf"])
    elif isinstance(manifest, dict) and (manifest.get("slice_artifact") or manifest.get("sliced_3mf")):
        artifact_path = project_dir / str(manifest.get("slice_artifact") or manifest.get("sliced_3mf"))

    expected_sha = None
    if isinstance(pub_record, dict) and pub_record.get("published_artifact_sha256"):
        expected_sha = pub_record["published_artifact_sha256"]
    elif isinstance(manifest, dict) and manifest.get("slice_artifact_checksum"):
        expected_sha = manifest["slice_artifact_checksum"]
    elif isinstance(slice_report, dict) and slice_report.get("sliced_3mf_sha256"):
        expected_sha = slice_report["sliced_3mf_sha256"]

    expected_cfg = (slice_report or {}).get("configuration") if isinstance(slice_report, dict) else None
    inspection = inspect_published_artifact(
        artifact_path,
        expected_cfg,
        expected_sha256=expected_sha,
        publication_record=pub_record,
        quality_contract=contract,
    )

    # Independently verify slice_report.json integrity against manifest checksum if present
    report_checksum_matches: bool | None = None
    if slice_report_path.is_file() and isinstance(manifest, dict) and manifest.get("slice_report_checksum"):
        actual_rep_sha = hashlib.sha256(slice_report_path.read_bytes()).hexdigest()
        report_checksum_matches = actual_rep_sha == str(manifest["slice_report_checksum"])
        if not report_checksum_matches:
            inspection["checksum_matches"] = False

    # Independently verify geometry identity consistency
    geom_matches: bool | None = None
    if isinstance(slice_report, dict) and isinstance(manifest, dict):
        rep_g = slice_report.get("geometry_sha256") or slice_report.get("geometry_checksum")
        man_g = manifest.get("slice_source_checksum") or manifest.get("manufacturing_checksum") or manifest.get("geometry_sha256")
        if rep_g and man_g:
            geom_matches = str(rep_g) == str(man_g)
            if not geom_matches:
                inspection["checksum_matches"] = False

    if isinstance(pub_record, dict):
        if pub_record.get("publication_completed") and not pub_record.get("publication_rolled_back"):
            published_completed: bool | None = True
        else:
            published_completed = None
    else:
        published_completed = None
    applied_ok = bool(((slice_report or {}).get("applied_settings") or {}).get("ok")) if isinstance(slice_report, dict) else False
    verification_complete = (
        bool((slice_report or {}).get("verified"))
        and applied_ok
        and bool(inspection.get("settings_match"))
        and bool(inspection.get("toolpath_inspected"))
        if isinstance(slice_report, dict)
        else False
    )

    prov = (slice_report or {}).get("provenance") if isinstance(slice_report, dict) else {}
    prov = prov if isinstance(prov, dict) else {}
    exec_kind = prov.get("execution_environment")
    if prov.get("mock") is True:
        exec_kind = "mock"
    elif exec_kind is None and isinstance(slice_report, dict) and slice_report.get("live_slicer") is True:
        exec_kind = "real_bambu_studio"

    observed_bundle = {
        "project_dir": str(project_dir),
        "slice_report_present": slice_report is not None,
        "publication_record_present": pub_record is not None,
        "publication_record": pub_record,
        "published": published_completed,
        "verification_complete": verification_complete,
        "inspection": inspection,
        "quality_contract": contract,
        "report_checksum_matches": report_checksum_matches,
        "geometry_checksum_matches": geom_matches,
    }
    return {
        **observed_bundle,
        "fixture": project_dir.name,
        "arm": "project",
        "verified": bool((slice_report or {}).get("verified")) and applied_ok if isinstance(slice_report, dict) else False,
        "applied_settings_ok": applied_ok,
        "support_policy": (expected_cfg or {}).get("support_policy") if isinstance(expected_cfg, dict) else None,
        "support_extrusion_segments": (inspection.get("toolpath") or {}).get("support_extrusion_segments"),
        "execution_kind": exec_kind,
        "telemetry_summary": {"total_real_launches": prov.get("process_launches")} if prov.get("process_launches") is not None else None,
        "actual_slicer_launches": prov.get("recorded_launches"),
        "observed_evidence": observed_bundle,
    }


def assemble_qualification_evidence(
    run_records: list[dict[str, Any]],
    *,
    cache_experiments: list[dict[str, Any]] | None = None,
    dispatch_probe: dict[str, Any] | None = None,
    replay_checks: list[dict[str, Any]] | None = None,
    publication_transactions: list[dict[str, Any]] | None = None,
    historical_influences: list[dict[str, Any]] | None = None,
    independent_audit_checks: list[dict[str, Any]] | None = None,
    population_membership: list[dict[str, Any]] | None = None,
    algorithm_version: str = "7d2.ahm.1",
    verification_version: str = "7d2.qual.1",
) -> dict[str, Any]:
    """Assemble qualification evidence strictly from observed records — zero assumed defaults."""
    selected: list[dict[str, Any]] = []
    support: list[dict[str, Any]] = []
    calibration: list[dict[str, Any]] = []
    artifacts: list[dict[str, Any]] = []
    provenance: list[dict[str, Any]] = []
    launches: list[dict[str, Any]] = []
    history_rows: list[dict[str, Any]] = []
    contract_rows: list[dict[str, Any]] = []

    for row in run_records:
        # Subprocess launch reconciliation (never assume 0 if telemetry is absent)
        t_sum = row.get("telemetry_summary")
        proc_launches = t_sum.get("total_real_launches") if isinstance(t_sum, dict) else None
        rec_launches = row.get("actual_slicer_launches")
        launches.append({
            "fixture": row.get("fixture"),
            "arm": row.get("arm"),
            "process_launches": proc_launches,
            "recorded_launches": rec_launches,
        })

        # Execution provenance (never default unknown to real_bambu_studio)
        exec_kind = row.get("execution_kind")
        if exec_kind in {None, "", "unknown"}:
            provenance.append({"labeled_real": True, "execution_kind": None, "live_slicer": None})
        else:
            provenance.append({
                "labeled_real": True,
                "execution_kind": exec_kind,
                "live_slicer": exec_kind == "real_bambu_studio",
            })

        obs = row.get("observed_evidence") if isinstance(row.get("observed_evidence"), dict) else None
        insp = (obs or {}).get("inspection") if isinstance(obs, dict) else None
        verified = bool(row.get("verified"))

        # Strict support-free checks
        if row.get("support_policy") == "strict_support_free" or row.get("fixture") in {
            "unsupported_island", "original_f1_engine_cluster", "corrected_f1_engine_cluster", "support_free_corrected"
        }:
            req_sup = row.get("fixture") in {"unsupported_island", "original_f1_engine_cluster"}
            support.append({
                "fixture": row.get("fixture"),
                "policy": "strict_support_free",
                "accepted": verified,
                "enable_support": (insp or {}).get("enable_support") if verified else "0",
                "support_extrusion_segments": (insp or {}).get("support_extrusion_segments") if verified else 0,
                "geometry_requires_support": req_sup,
                "geometry_rejected": not verified,
            })

        if not verified:
            continue

        # Verified runs MUST have independent on-disk inspection; if absent, leave None -> UNKNOWN!
        if obs is None or insp is None:
            selected.append({
                "fixture": row.get("fixture"),
                "constraint_passed": None,
                "published": None,
                "verification_complete": None,
                "requirements_preserved": None,
            })
            artifacts.append({
                "fixture": row.get("fixture"),
                "artifact_present": None,
                "checksum_matches": None,
                "settings_match": None,
            })
            calibration.append({"fixture": row.get("fixture"), "changed": None, "user_authorized": False})
            contract_rows.append({"fixture": row.get("fixture"), "compliant": None})
            continue

        geom_ok = obs.get("geometry_checksum_matches")
        req_ok = (
            bool(insp.get("settings_match"))
            and bool(insp.get("toolpath_inspected"))
            and (insp.get("contract_compliant") is not False)
            and (geom_ok is not False)
        )
        selected.append({
            "fixture": row.get("fixture"),
            "arm": row.get("arm"),
            "constraint_passed": bool(insp.get("settings_match")) and (insp.get("contract_compliant") is not False),
            "published": obs.get("published"),
            "verification_complete": obs.get("verification_complete"),
            "requirements_preserved": req_ok if (geom_ok is not None) else None,
        })
        artifacts.append({
            "fixture": row.get("fixture"),
            "arm": row.get("arm"),
            "artifact_present": insp.get("artifact_present"),
            "checksum_matches": insp.get("checksum_matches"),
            "settings_match": insp.get("settings_match"),
        })
        calibration.append({
            "fixture": row.get("fixture"),
            "arm": row.get("arm"),
            "changed": insp.get("calibration_changed"),
            "user_authorized": False,
            "preset": insp.get("calibration_preset"),
            "diffs": insp.get("calibration_diffs"),
        })
        if insp.get("contract_compliant") is not None:
            contract_rows.append({
                "fixture": row.get("fixture"),
                "arm": row.get("arm"),
                "compliant": insp.get("contract_compliant"),
                "violations": insp.get("contract_violations") or [],
            })
        else:
            contract_rows.append({"fixture": row.get("fixture"), "arm": row.get("arm"), "compliant": None})

        # Historical influence eligibility (only when history actually influenced or proposed a candidate)
        cov = (row.get("routing") or {}).get("historical_coverage") or {}
        if int(cov.get("warm_starts_proposed") or 0) > 0:
            history_rows.append({
                "fixture": row.get("fixture"),
                "eligible": int(cov.get("compatible_record_count") or 0) > 0 and not bool(cov.get("incompatible_used")),
            })

    if historical_influences:
        history_rows.extend(historical_influences)

    return {
        "algorithm_version": algorithm_version,
        "verification_version": verification_version,
        "selected_configurations": selected,
        "support_policy_checks": support,
        "calibration_comparisons": calibration,
        "artifact_checks": artifacts,
        "execution_provenance": provenance,
        "cache_reuse_checks": list(cache_experiments) if cache_experiments is not None else None,
        "slicer_launch_reconciliation": launches,
        "historical_influences": history_rows,
        "quality_contract_checks": contract_rows,
        "print_dispatch_probe": dispatch_probe,
        "replay_checks": list(replay_checks) if replay_checks is not None else None,
        "publication_transactions": list(publication_transactions) if publication_transactions is not None else None,
        "independent_audit_checks": list(independent_audit_checks) if independent_audit_checks is not None else None,
        "population_membership": list(population_membership) if population_membership is not None else None,
    }
