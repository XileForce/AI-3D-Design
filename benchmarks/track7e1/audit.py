"""Audit candidate traces and references from an arbitrary benchmark checkpoint."""

import argparse
import json
from hashlib import sha256
from math import isclose, isfinite
from pathlib import Path

from benchmarks.track7e1.problems import Problem


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def audit_synthetic(path):
    errors, run_count = [], 0
    try:
        if path.is_file():
            manifest = json.loads(path.read_text(encoding="utf-8"))
            instances = manifest["instances"]
        else:
            manifest = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
            instances = {}
            for shard in sorted(path.glob("*.json")):
                if shard.name != "manifest.json":
                    family, _, seed = shard.stem.rpartition("-")
                    instances[f"{family}:{seed}"] = json.loads(shard.read_text(encoding="utf-8"))
        settings = {key: manifest[key] for key in ("seeds", "families", "arms", "budgets", "ablations", "source")}
        if digest(settings) != manifest["identity"]:
            errors.append("Manifest identity mismatch")
        seeds, families = settings["seeds"], settings["families"]
        expected = {f"{family}:{seed}" for family in families for seed in seeds}
        if expected != instances.keys():
            errors.append(f"Population mismatch: {len(expected - instances.keys())} missing, "
                          f"{len(instances.keys() - expected)} unexpected")
        runs = {(arm, budget) for arm in settings["arms"] for budget in settings["budgets"]}
        runs.update((arm, 8) for arm in settings["ablations"])
    except (OSError, TypeError, KeyError, ValueError) as exc:
        return {"status": "FAILED", "errors": [str(exc)], "audited_runs": 0}

    for name, instance in instances.items():
        try:
            family, seed = name.split(":")
            problem = Problem(family, int(seed))
            domain = {problem.key(cfg): problem.score(cfg) for cfg in problem.domain()}
            baseline = domain[problem.key(problem.baseline)][0]
            by_hash = {digest(key)[:16]: metrics for key, metrics in domain.items()}
            eligible = [score for score in domain.values() if score[3] and score[4]]
            exact = min((score[0] for score in eligible), default=None)
            mass = min((score[1] for score in eligible), default=None)
            if (len(domain), baseline, exact, mass, problem.tier) != (
                instance["reference_domain_size"], instance["baseline_time_s"], instance["minimum_time_s"],
                instance["minimum_material_g"], instance["tier"],
            ):
                errors.append(f"{name}: wrong finite reference")
            seen = set()
            for row in instance["runs"]:
                run_count += 1
                group = row["arm"], row["budget"]
                prefix = f"{name}/{group}"
                if group in seen or group not in runs or (row["family"], row["seed"]) != (family, int(seed)):
                    errors.append(f"{prefix}: duplicate or incorrect run identity")
                seen.add(group)
                trace = row["trace"]
                if len(trace) != row["evaluations"] or len(trace) > group[1]:
                    errors.append(f"{prefix}: incorrect evaluation count or exceeded budget")
                if any(key not in by_hash for key in trace):
                    errors.append(f"{prefix}: trace outside domain")
                    continue
                observed = [by_hash[key] for key in trace]
                if (sum(m[3] and m[4] for m in observed) != row["eligible_evaluations"]
                        or not isclose(sum(m[2] for m in observed), row["simulated_cost_s"])
                        or not isfinite(row["wall_seconds"]) or row["wall_seconds"] < 0):
                    errors.append(f"{prefix}: incorrect eligibility, cost, or timing")
                selected = row["selected"]
                score = by_hash.get(digest(selected)[:16]) if selected is not None else None
                if selected is not None and (score is None or digest(selected)[:16] not in trace or not all(score[3:])):
                    errors.append(f"{prefix}: selected an unobserved or ineligible configuration")
                selected_time = score[0] if score else None
                regret = (selected_time - exact) / exact if selected_time is not None and exact is not None else None
                if row["selected_time_s"] != selected_time or row["normalized_regret"] != regret or row["incorrect_acceptance"]:
                    errors.append(f"{prefix}: incorrect selection metrics")
            if seen != runs or instance.get("failures"):
                errors.append(f"{name}: incomplete comparison")
        except (TypeError, ValueError, KeyError) as exc:
            errors.append(f"{name}: {exc}")
    if not instances or not run_count:
        errors.append("Empty mandatory evidence")
    return {"status": "FAILED" if errors else "PASS", "identity": manifest["identity"],
            "audited_instances": len(instances), "audited_runs": run_count, "errors": errors}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("checkpoint", type=Path)
    args = parser.parse_args()
    result = audit_synthetic(args.checkpoint)
    print(json.dumps(result))
    return int(bool(result["errors"]))


if __name__ == "__main__":
    raise SystemExit(main())
