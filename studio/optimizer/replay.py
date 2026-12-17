"""Sequential replay of verified slice observations.

An observation is returned only after the caller requests that candidate.
Unrequested results, known winners, and future records stay hidden.
"""

from __future__ import annotations

from typing import Any


class ReplayStore:
    def __init__(self, observations: dict[str, dict[str, Any]]) -> None:
        self._observations = dict(observations)
        self.requested: list[str] = []
        self.missing: list[str] = []

    def evaluate(self, candidate: dict[str, Any]) -> dict[str, Any]:
        key = str(candidate.get("configuration_fingerprint") or candidate.get("name") or "")
        self.requested.append(key)
        row = self._observations.get(key)
        if row is None:
            self.missing.append(key)
            return {
                "verified": False,
                "replay_status": "UNAVAILABLE",
                "error": "Requested candidate has no recorded slice.",
                "eval_seconds": None,
            }
        revealed = dict(row)
        revealed["replay_status"] = "REVEALED"
        return revealed
