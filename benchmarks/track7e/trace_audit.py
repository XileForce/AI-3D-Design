"""Independent accounting audit for Track 7E.2 controlled synthetic traces."""

import argparse
import json
from itertools import product
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory

from benchmarks.track7e2.problems import Problem
from studio.optimizer.constraints import pre_slice_constraints, summarize_constraints
from studio.optimizer.contract import fingerprint
from studio.optimizer.space import propose_candidates


def _expanded_pool(keys, baseline, production):
    signatures = {(0, 1), (0, 2), (0, 3), (0, 4), (1, 2), (2, 3), (7, 8), (6, 8), (0, 1, 2)}
    ranked = []
    occurrences = {}
    for position, key in enumerate(keys):
        changed = tuple(index for index, value in enumerate(key) if value != baseline[index])
        if len(changed) == 1 or changed in signatures:
            rank, first = occurrences.get(changed, (0, position))
            ranked.append((rank, first, key))
            occurrences[changed] = rank + 1, first
    rounds = max(map(len, occurrences), default=0)
    return production | {fingerprint(key)[:16] for _, _, key in sorted(
        entry for entry in ranked if entry[0] < rounds
    )[:64]}


def _key(row):
    return row["universe"], row["budget"], row["expense_budget"], row["arm"]


def _equal(x, y):
    return x is y if x is None or y is None else isclose(x, y, rel_tol=1e-10, abs_tol=1e-9)


def validate_instance(shard, identity, expected):
    family, seed = identity
    if (shard["family"], shard["seed"]) != identity:
        return ["Unexpected shard population member"]
    problem = Problem(family, seed)
    configs = {problem.key(config): config for config in problem.domain()}
    proposed = propose_candidates(problem.base, problem.brief, problem.features)["proposals"]
    configs.update((problem.key(config), config) for config in proposed)
    baseline_key = problem.key(problem.baseline)
    configs = {key: cfg for key, cfg in configs.items() if key == baseline_key or
               summarize_constraints(pre_slice_constraints(cfg, problem.brief, geometry=problem.features))["passed"]}
    outcomes = {fingerprint(key)[:16]: problem.score(config) for key, config in configs.items()}
    production = {fingerprint(problem.key(cfg))[:16] for cfg in proposed if problem.key(cfg) in configs}
    pools = {
        "shared": set(outcomes),
        "production": production,
        "expanded": _expanded_pool(configs, baseline_key, production),
    }
    attainable = {name: min((outcomes[cid][0] for cid in pool if all(outcomes[cid][3:])), default=None)
                  for name, pool in pools.items()}
    baseline_id = fingerprint(baseline_key)[:16]
    baseline = outcomes[baseline_id][0]
    exact = attainable["shared"]
    errors = []
    by_group = {}
    for row in shard["rows"]:
        group = _key(row)
        if group in by_group or group not in expected:
            errors.append(f"{group}: incorrect group label or duplicate trial")
        by_group[group] = row
        trace = row.get("trace")
        if trace is None:
            if not row.get("native") or row["arm"] not in {"track6c", "apms_automatic", "apms_standard", "hybrid_7e"}:
                errors.append(f"{group}: missing controlled trace")
            continue
        ids = [event[0] for event in trace]
        if ids and ids[0] != baseline_id:
            errors.append(f"{group}: incorrect baseline order")
        if len(set(ids)) != len(ids) or any(cid not in outcomes for cid in ids):
            errors.append(f"{group}: duplicate or unknown candidate")
        universe = row["universe"]
        if universe in pools and not set(ids).issubset(pools[universe]):
            errors.append(f"{group}: evaluation outside {universe} pool")
        if any(tuple(event[1:]) != outcomes.get(event[0]) for event in trace):
            errors.append(f"{group}: evaluator outcome mismatch")
        expense = sum(event[3] for event in trace)
        if len(trace) != row["evaluations"] or len(trace) > row["budget"] or not _equal(expense, row["expense"]):
            errors.append(f"{group}: expense or trial accounting mismatch")
        if row["expense_budget"] is not None and expense > row["expense_budget"] + 1e-9:
            errors.append(f"{group}: expense cap exceeded")
        eligible = {event[0]: event[1] for event in trace if all(event[4:])}
        evaluated = min(eligible.values(), default=None)
        selected = row["selected"]
        if selected is not None and fingerprint(selected)[:16] not in eligible:
            errors.append(f"{group}: invalid selected configuration")
        predicted = eligible.get(fingerprint(selected)[:16]) if selected is not None else None
        regret = (predicted - exact) / exact if predicted is not None and exact is not None else None
        if not all(_equal(row[field], value) for field, value in (
            ("reference", exact), ("baseline", baseline), ("evaluated", evaluated),
            ("selected_seconds", predicted), ("regret", regret),
        )):
            errors.append(f"{group}: inconsistent reconstructed objectives")
        if row["generated"] is not None and (exact is None or row["generated"] < exact - 1e-9 or
                                             evaluated is not None and row["generated"] > evaluated + 1e-9):
            errors.append(f"{group}: inconsistent generated reference")
        if universe in attainable and not _equal(row["generated"], attainable[universe]):
            errors.append(f"{group}: incorrect {universe} attainable objective")
        denominator = baseline - exact if exact is not None else 0
        retention = min(1., max(0., (baseline - predicted) / denominator)) if denominator >= 5 and predicted is not None else (
            0. if denominator >= 5 else None)
        if not _equal(row["retention"], retention):
            errors.append(f"{group}: inconsistent retention")
        if row["arm"].startswith("matched_") and row.get("matched_realized_trials") != len(trace):
            errors.append(f"{group}: incorrect matched trial count")
    if by_group.keys() != expected:
        errors.append("Missing or added comparison groups")
    for group, row in by_group.items():
        if row["arm"].startswith("matched_"):
            control = by_group.get((*group[:3], "hybrid_fixed_pool"))
            if control is None or control["evaluations"] != row["evaluations"]:
                errors.append(f"{group}: matched count differs from Hybrid")
    return errors


def replay_errors(shard, manifest):
    from benchmarks.track7e2.experiment import instance

    with TemporaryDirectory(prefix="t7audit") as temporary:
        output = Path(temporary) / "replay.json"
        instance((shard["family"], shard["seed"], output, manifest["suites"]))
        replay = json.loads(output.read_text(encoding="utf-8"))
    errors = []
    for got, expected in zip(shard["rows"], replay["rows"]):
        if {k: v for k, v in got.items() if k != "overhead"} != {k: v for k, v in expected.items() if k != "overhead"}:
            errors.append(f"{_key(got)}: deterministic replay mismatch (including ordering)")
    return errors


def audit(root, trusted_identity, *, replay_count=0, allow_incomplete=False):
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    identity = manifest.pop("identity")
    if identity != trusted_identity or identity != fingerprint(manifest):
        return {"errors": ["Untrusted or modified manifest"], "audited_instances": 0}
    population = tuple(product(manifest["families"], manifest["seeds"]))
    expected = {(pool, budget, expense, arm) for pool, budget, expense, arms in manifest["suites"] for arm in arms}
    present = {path.stem for path in root.glob("*.json") if path.name != "manifest.json"}
    wanted = {f"{family}-{seed}" for family, seed in population}
    missing = wanted - present
    errors = [f"Unexpected population: {name}" for name in sorted(present - wanted)]
    if missing and not allow_incomplete:
        errors.extend(f"Missing population: {name}" for name in sorted(missing))
    count = replayed = 0
    if replay_count:
        for name, recorded in manifest["sources"].items():
            path = Path(name)
            if not path.is_file() or fingerprint(path.read_text(encoding="utf-8")) != recorded:
                return {"errors": [f"Replay source mismatch: {name}"], "audited_instances": 0}
    for family, seed in population:
        name = f"{family}-{seed}"
        if name in missing:
            continue
        shard = json.loads((root / (name + ".json")).read_text(encoding="utf-8"))
        found = validate_instance(shard, (family, seed), expected)
        if not found and replayed < replay_count:
            found = replay_errors(shard, manifest)
            replayed += 1
        errors.extend(f"{name}: {error}" for error in found)
        count += 1
    return {"errors": errors, "audited_instances": count, "replayed_instances": replayed,
            "missing_instances": len(missing), "evidence": "SYNTHETIC", "production_qualified": False}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("checkpoint", type=Path)
    parser.add_argument("--trusted-identity", required=True)
    parser.add_argument("--replay-count", type=int, default=0)
    parser.add_argument("--allow-incomplete", action="store_true")
    args = parser.parse_args()
    report = audit(args.checkpoint, args.trusted_identity, replay_count=args.replay_count,
                   allow_incomplete=args.allow_incomplete)
    print(json.dumps(report, indent=2))
    return int(bool(report["errors"]))


if __name__ == "__main__":
    raise SystemExit(main())
