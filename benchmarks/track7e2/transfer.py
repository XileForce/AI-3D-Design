"""Conservative ordering-only historical transfer for controlled experiments."""

from collections import defaultdict
from dataclasses import dataclass
from random import Random
from statistics import median

from studio.optimizer.quality_contract import derive_quality_contract
from studio.optimizer.similarity import extract_similarity_vector, geometry_similarity

SCENARIOS = (
    "disabled", "relevant", "moderate", "misleading", "conflicting", "random", "sparse",
    "unknown_geometry", "variant", "calibration", "quality",
)


@dataclass(frozen=True)
class Observation:
    geometry: str
    vector: dict
    identity: tuple
    candidate: tuple
    savings_s: float


def guidance(target, observations, candidates, identity, *, protected):
    compatible = [row for row in observations if row.identity == identity and row.candidate in candidates]
    if not protected:
        return (max(compatible, key=lambda row: row.savings_s).candidate, 1.) if compatible else (None, 0.)
    if target["dim_ratios"] is None:
        return None, 0.
    by_geometry = defaultdict(list)
    for row in compatible:
        if row.vector["dim_ratios"] is None:
            continue
        similarity = geometry_similarity(target, row.vector)
        if similarity["purpose_compatible"] and similarity["similarity"] >= .7:
            by_geometry[row.geometry].append((row, similarity["similarity"]))
    independent = [min(rows, key=lambda entry: abs(entry[0].savings_s - median(r.savings_s for r, _ in rows)))
                   for rows in by_geometry.values()]
    votes = defaultdict(list)
    for row, similarity in independent:
        votes[row.candidate].append((row.savings_s, similarity**2))
    if not votes:
        return None, 0.
    candidate, records = max(votes.items(), key=lambda pair: sum(weight for _, weight in pair[1]))
    weights = [weight for _, weight in records]
    effective = sum(weights)**2 / sum(weight**2 for weight in weights)
    agreement = sum(weights) / sum(weight for entries in votes.values() for _, weight in entries)
    robust_gain = median(gain for gain, _ in records)
    if len(records) < 3 or effective < 2.8 or agreement < .75 or robust_gain <= 5:
        return None, 0.
    clipped = [min(max(gain, 0), 2 * robust_gain) for gain, _ in records]
    weighted_gain = sum(gain * weight for gain, weight in zip(clipped, weights)) / sum(weights)
    shrunk = weighted_gain * effective / (effective + 4)
    return candidate, min(.45, (shrunk / 80) * agreement)


def synthetic_history(problem, candidates, scenario):
    quality = derive_quality_contract(problem.brief, problem.baseline, problem.features)
    identity = (problem.base["material"], problem.base.get("filament_variant", "nominal"), "H2D",
                problem.base["nozzle_mm"], "synthetic-calibration-1", quality["contract_fingerprint"],
                problem.brief.purpose_kind)
    target = extract_similarity_vector(problem.features, purpose_kind=problem.brief.purpose_kind, objective="fastest")
    if scenario == "disabled":
        return target, [], identity
    if scenario == "unknown_geometry":
        target = extract_similarity_vector({})
    historical_identity = list(identity)
    for name, index in (("variant", 1), ("calibration", 4), ("quality", 5)):
        if scenario == name:
            historical_identity[index] = "incompatible"
    historical_identity = tuple(historical_identity)
    baseline = candidates[0]
    relevant = next((key for key in candidates if key[:3] == problem.targets and key[3:] == baseline[3:]), baseline)
    misleading = next((key for key in candidates if key[0] == .08 and key[1:] == baseline[1:]), baseline)
    rng = Random(problem.seed)
    observations = []
    features = problem.features.get("inferred") or {}
    for index in range(1 if scenario == "sparse" else 5):
        historical_features = dict(features)
        if scenario == "moderate" and features.get("extents_mm"):
            historical_features["extents_mm"] = [v * factor for v, factor in zip(features["extents_mm"], (.7, 1.5, 2.0))]
        vector = extract_similarity_vector(historical_features, purpose_kind=problem.brief.purpose_kind, objective="fastest")
        if scenario == "misleading":
            candidate = misleading
        elif scenario == "conflicting":
            candidate = relevant if index % 2 == 0 else misleading
        elif scenario == "random":
            candidate = rng.choice(candidates)
        else:
            candidate = relevant
        observations.append(Observation(f"independent-reference-{index}", vector, historical_identity, candidate, 95. + index))
    return target, observations, identity
