"""Outcome-blind decision rules; all outcomes are supplied after evaluation."""

from dataclasses import dataclass, field

import numpy as np


@dataclass
class Progress:
    quantity: int
    eligible: list = field(default_factory=list)
    gains: list = field(default_factory=list)
    costs: list = field(default_factory=list)
    stale: int = 0

    def observe(self, index, outcome):
        seconds, _, cost, feasible, verified = outcome
        best = min((value for value, _ in self.eligible), default=seconds)
        if feasible and verified:
            self.eligible.append((seconds, index))
        gain = max(0., best - seconds) if feasible and verified else 0.
        if self.costs:
            self.gains.append(gain)
        self.costs.append(cost)
        self.stale = 0 if gain > 0 else self.stale + 1

    def center(self, turn, *, adaptive):
        if not self.eligible or (adaptive and (turn < 3 or turn % 3 == 0)):
            return None
        frontier = sorted(self.eligible)[:2]
        return frontier[(turn // 3) % len(frontier)][1]

    def heuristic_value(self, estimated_cost, novelty, *, include_cost=True):
        successes = [gain for gain in self.gains if gain >= 5.]
        probability = (len(successes) + 1) / (len(self.gains) + 3)
        conditional_savings_s = (sum(successes) + 5.) / (len(successes) + 1)
        return probability * conditional_savings_s * self.quantity * (.5 + .5 * novelty) - (
            estimated_cost if include_cost else 0.)

    def stop(self, policy, estimated_cost, novelty, interaction_trials):
        if policy == "fixed" or len(self.costs) < 2:
            return False
        if policy == "stagnation":
            return self.stale >= 3
        if policy == "diversity" and len(self.costs) < 4:
            return False
        if policy in {"interactions", "adaptive"} and not interaction_trials:
            return False
        if policy == "opportunity_bound":
            return self.stale >= 4 and (max(self.gains, default=0.) + 5.) * self.quantity < estimated_cost
        if policy == "expected_improvement":
            return self.stale >= 2 and self.heuristic_value(estimated_cost, novelty, include_cost=False) < 1.
        return self.stale >= (3 if policy == "adaptive" else 2) and self.heuristic_value(estimated_cost, novelty) < 0


class InteractionCoverage:
    def __init__(self, keys, projections):
        baseline = keys[0]
        self.levels = []
        for dims in projections:
            self.levels.append([tuple(key[i] for i in dims) if all(key[i] != baseline[i] for i in dims) else None
                                for key in keys])
        self.seen = [set() for _ in self.levels]
        self.is_combination = np.zeros(len(keys), dtype=bool)
        for values in self.levels:
            self.is_combination |= [value is not None for value in values]
        self.trials = 0

    def observe(self, index):
        self.trials += bool(self.is_combination[index])
        for values, seen in zip(self.levels, self.seen):
            if values[index] is not None:
                seen.add(values[index])

    def novelty(self):
        score = np.zeros(len(self.is_combination))
        for values, seen in zip(self.levels, self.seen):
            score += np.fromiter((value is not None and value not in seen for value in values), dtype=bool, count=len(values))
        return score
