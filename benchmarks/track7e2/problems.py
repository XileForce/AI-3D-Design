"""Track 7E.2 semantic controls without changing the frozen 7E.1 workloads."""

import json
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from benchmarks.track7e1.problems import Problem as LegacyProblem
from studio import assessment, slicer
from studio.fingerprint import file_sha256
from studio.optimizer.compiler import compile_configuration
from studio.optimizer.quality_contract import derive_quality_contract, evaluate_candidate_quality
from studio.optimizer.space import build_parameter_space


class Problem(LegacyProblem):
    def __init__(self, family, seed):
        super().__init__(family, seed)
        if family == "quality_floor":
            self.brief = replace(self.brief, surface_appearance="high_detail")
            self.base["top_shell_layers"] = 6
            self.baseline = compile_configuration(self.base)
            self.space = build_parameter_space(self.base, self.brief, self.features)
            self.quality_contract = derive_quality_contract(self.brief, self.baseline, self.features)

    def score(self, config):
        seconds, grams, cost, feasible, verified = super().score(config)
        if self.family == "quality_floor":
            quality = evaluate_candidate_quality(
                {"full_config": self.baseline}, {"full_config": config, "verified": verified}, self.quality_contract,
            )
            feasible = quality["outcome"] in {"QUALITY_REQUIREMENTS_PRESERVED", "QUALITY_PROXY_IMPROVED"}
        return seconds, grams, cost, feasible, verified


def quality_floor_witness(problem):
    coarse = compile_configuration(problem.base, {"layer_height_mm": .24})
    fine = compile_configuration(problem.base, {"layer_height_mm": .16})
    old_top = problem.baseline["shell_thickness_mm"]["top"]
    return {
        "compiler_repairs_coarse_shell": coarse["top_shell_layers"] != problem.baseline["top_shell_layers"]
        and coarse["shell_thickness_mm"]["top"] >= old_top,
        "fine_candidate_eligible": all(problem.score(fine)[3:]),
        "coarse_candidate_rejected_despite_repair": not problem.score(coarse)[3]
        and problem.score(coarse)[0] < problem.score(problem.baseline)[0],
    }


def cache_compatibility_witness(problem, root):
    """Use the real slicer cache, with only the subprocess output simulated."""
    root.mkdir(parents=True, exist_ok=True)
    geometry = root / "fixture.stl"
    extent = 10 + problem.seed % 17
    geometry.write_text(f"solid fixture\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nvertex {extent} 0 0\n"
                        f"vertex 0 {extent} 0\nendloop\nendfacet\nendsolid fixture\n", encoding="ascii")
    geometry_sha = file_sha256(geometry)
    profiles = root / "BBL"
    filament = profiles / "filament" / slicer.MATERIAL_FILAMENT_MAP["pla"]
    for path, data in (
        (profiles / "machine" / "Bambu Lab H2D 0.4 nozzle.json", {"printer_model": "H2D", "nozzle_diameter": ["0.4"]}),
        (profiles / "process" / slicer.NOZZLE_PROCESS_MAP[.4][.20], {"layer_height": "0.20"}),
        (filament, {"filament_type": "PLA", "filament_flow_ratio": "0.98"}),
    ):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")
    invocations = []

    def executor(resolved, source, output):
        invocations.append(file_sha256(source))
        with ZipFile(output, "w") as archive:
            archive.writestr("Metadata/plate_1.gcode", "M83\n; CHANGE_LAYER\nG1 Z0.2\n" + "G1 X3 Y3 E0.1\n" * 12)
            archive.writestr("Metadata/process_overrides.json", json.dumps(resolved["process"]))
            archive.writestr("Metadata/slice_info.config", '<config><plate><metadata key="prediction" value="900"/>'
                             '<metadata key="weight" value="18"/></plate></config>')

    def evaluate(config):
        return slicer.slice_artifact(root, artifact_path=geometry, executor=executor, system_dir=profiles,
                                     manufacturing_config=config, update_project=False)

    contract = derive_quality_contract(problem.brief, problem.baseline, problem.features)
    config = {**problem.baseline, "quality_contract_fingerprint": contract["contract_fingerprint"]}
    fresh = evaluate(config)
    hit = evaluate(config)
    changed = evaluate(compile_configuration(config, {"infill_density_pct": 25}))
    changed_brief = replace(problem.brief, surface_appearance="high_detail")
    changed_contract = derive_quality_contract(changed_brief, problem.baseline, problem.features)
    contract_config = {**config, "quality_contract_fingerprint": changed_contract["contract_fingerprint"]}
    contract_miss = evaluate(contract_config)
    Path(contract_miss["sliced_3mf"]).write_bytes(b"stale artifact")
    repaired = evaluate(contract_config)
    filament.write_text(json.dumps({"filament_type": "PLA", "filament_flow_ratio": "0.96"}), encoding="utf-8")
    profile_miss = evaluate(contract_config)
    with patch.object(assessment, "VERSION", f"{assessment.VERSION}-cache-witness"):
        version_miss = evaluate(contract_config)
    return {
        "same_geometry": len(invocations) == 6 and set(invocations) == {geometry_sha},
        "compatible_hit": not fresh["cached"] and hit["cached"] and hit["attempt_id"] == fresh["attempt_id"],
        "settings_miss": not changed["cached"] and changed["settings_fingerprint"] != fresh["settings_fingerprint"],
        "quality_contract_miss": not contract_miss["cached"] and contract_miss["settings_fingerprint"] != fresh["settings_fingerprint"],
        "stale_artifact_reassessed": not repaired["cached"] and repaired["verified"]
        and repaired["settings_fingerprint"] == contract_miss["settings_fingerprint"]
        and repaired["attempt_id"] != contract_miss["attempt_id"],
        "profile_miss": not profile_miss["cached"] and profile_miss["settings_fingerprint"] != repaired["settings_fingerprint"],
        "verification_version_miss": not version_miss["cached"]
        and version_miss["settings_fingerprint"] != profile_miss["settings_fingerprint"],
    }
