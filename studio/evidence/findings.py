"""Structured gate findings, statuses, verification levels, and exit-code semantics.

Track 8C.2 separates *evidence validity* from *capability outcome*.  The values in
this module are intentionally explicit so a limitation can never be laundered into
an unqualified pass and missing evidence can never be represented as a failure of
the physical system being evaluated.
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field
from typing import Any, Sequence

GATE_STATUSES_V2 = (
    "PASS",
    "PASS_WITH_LIMITATIONS",
    "PARTIAL",
    "FAIL",
    "INVALID_EVIDENCE",
    "MISSING_EVIDENCE",
    "INCOMPATIBLE_EVIDENCE",
    "BLOCKED_DEPENDENCY",
    "PENDING_REAL_PHYSICAL_PRINT",
    "NOT_APPLICABLE",
)

STATUS_DEFINITIONS: dict[str, str] = {
    "PASS": (
        "Every applicable mandatory requirement passed using evidence of the required execution kind, "
        "schema, campaign, source compatibility, population size, timestamp order, semantic predicates, "
        "cross-field invariants, and artifact verification. No limitation was accepted."
    ),
    "PASS_WITH_LIMITATIONS": (
        "Every applicable mandatory requirement passed, but one or more explicitly disclosed limitations "
        "remain. This status is permitted only when the contract allows limitations, every limitation is in "
        "the contract's allowlist, and no mandatory requirement was waived, weakened, or left unexamined."
    ),
    "PARTIAL": (
        "Some valid evidence exists, but the required population is incomplete. This is an incomplete "
        "denominator, not a pass and not necessarily a capability failure."
    ),
    "FAIL": (
        "Compatible, valid evidence was evaluated and the execution or observed capability failed its "
        "acceptance requirements. The evidence itself is coherent enough to support a negative conclusion."
    ),
    "INVALID_EVIDENCE": (
        "Evidence is malformed, internally inconsistent, semantically false, duplicate-conflicting, "
        "artifact-mismatched, or otherwise untrustworthy. It proves neither success nor failure."
    ),
    "MISSING_EVIDENCE": (
        "No receipt for the required capability exists in the evaluated evidence population."
    ),
    "INCOMPATIBLE_EVIDENCE": (
        "Evidence exists but belongs to the wrong campaign, source revision/fingerprint, protocol, or "
        "execution kind. Weaker evidence is never promoted to satisfy a stronger requirement."
    ),
    "BLOCKED_DEPENDENCY": (
        "A required external dependency was unavailable, so evaluation could not be performed. This does "
        "not imply either success or failure of the capability."
    ),
    "PENDING_REAL_PHYSICAL_PRINT": (
        "Reserved for requirements that inherently need a future real physical print. It is an explicit "
        "pending state and must not be counted as a pass."
    ),
    "NOT_APPLICABLE": (
        "The requirement is outside the evaluated configuration or deployment mode. Applicability must be "
        "justified by the contract rather than silently omitted from denominators."
    ),
}

VERIFICATION_LEVELS = (
    "FULL_LOCAL_VERIFICATION",
    "SANITIZED_INDEPENDENT_REVIEW",
    "SUMMARY_ONLY",
)

EXIT_CODES = {
    "PASS": 0,
    "VALIDATION_FAILED": 1,
    "DEPENDENCY_UNAVAILABLE": 2,
    "EVIDENCE_MISSING_INVALID_OR_INCOMPATIBLE": 3,
    "POPULATION_INCOMPLETE": 4,
    "INTERNAL_ERROR": 5,
}

_EVIDENCE_INVALID_STATUSES = {"INVALID_EVIDENCE", "MISSING_EVIDENCE", "INCOMPATIBLE_EVIDENCE"}
_SUCCESS_STATUSES = {"PASS", "PASS_WITH_LIMITATIONS", "PENDING_REAL_PHYSICAL_PRINT", "NOT_APPLICABLE"}


def resolve_exit_code(statuses: Sequence[str], *, internal_error: bool = False) -> int:
    """Resolve deterministic process semantics for a collection of gate statuses.

    Precedence is intentionally fixed so the most serious integrity problem cannot
    be hidden by a later pass: internal verifier error, evidence integrity absence,
    incomplete population, validation failure, dependency blockage, then success.
    """
    if internal_error:
        return EXIT_CODES["INTERNAL_ERROR"]
    values = [str(s) for s in statuses]
    if any(s in _EVIDENCE_INVALID_STATUSES for s in values):
        return EXIT_CODES["EVIDENCE_MISSING_INVALID_OR_INCOMPATIBLE"]
    if "PARTIAL" in values:
        return EXIT_CODES["POPULATION_INCOMPLETE"]
    if "FAIL" in values:
        return EXIT_CODES["VALIDATION_FAILED"]
    if "BLOCKED_DEPENDENCY" in values:
        return EXIT_CODES["DEPENDENCY_UNAVAILABLE"]
    if all(s in _SUCCESS_STATUSES for s in values):
        return EXIT_CODES["PASS"]
    # Unknown statuses are unsafe by construction: treat them as internal verifier errors.
    return EXIT_CODES["INTERNAL_ERROR"]


def _json_safe(value: Any) -> Any:
    """Return a deterministic JSON-compatible representation of finding metadata."""
    if value is None or isinstance(value, (str, bool)) or (isinstance(value, int) and not isinstance(value, bool)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else repr(value)
    if isinstance(value, dict):
        return {str(k) if isinstance(k, str) else repr(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_json_safe(item) for item in value]
    try:
        json.dumps(value)
        return value
    except (TypeError, ValueError):
        return repr(value)


@dataclass(frozen=True)
class Finding:
    """A single independently reviewable acceptance finding."""

    code: str
    severity: str
    message: str
    field: str | None = None
    expected: Any = None
    actual: Any = None
    execution_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        out = asdict(self)
        out["expected"] = _json_safe(out["expected"])
        out["actual"] = _json_safe(out["actual"])
        return out

    def format_explanation(self) -> str:
        parts = [f"[{self.severity}] {self.code}: {self.message}"]
        if self.field:
            parts.append(f"field={self.field}")
        if self.execution_id:
            parts.append(f"execution={self.execution_id}")
        if self.expected is not None or self.actual is not None:
            parts.append(f"expected={self.expected!r} actual={self.actual!r}")
        return "; ".join(parts)


@dataclass
class GateEvaluation:
    """Complete evaluation result for one capability contract."""

    gate_id: str
    capability: str
    status: str
    findings: list[Finding] = field(default_factory=list)
    verification_level: str = "FULL_LOCAL_VERIFICATION"
    contract_version: str = "2.0.0"
    receipt_count: int = 0
    valid_receipt_count: int = 0
    execution_ids: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    applicability: str = "APPLICABLE"
    next_action_on_failure: str = ""
    details: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.status not in GATE_STATUSES_V2:
            self.findings.append(Finding(
                code="INTERNAL_ERROR",
                severity="ERROR",
                message=f"Unknown gate status {self.status!r}",
            ))
            self.status = "INVALID_EVIDENCE"

    @property
    def exit_code(self) -> int:
        return resolve_exit_code(
            [self.status],
            internal_error=any(f.code == "INTERNAL_ERROR" for f in self.findings),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "gate_id": self.gate_id,
            "capability": self.capability,
            "status": self.status,
            "status_definition": STATUS_DEFINITIONS.get(self.status, ""),
            "findings": [f.to_dict() for f in self.findings],
            "verification_level": self.verification_level,
            "contract_version": self.contract_version,
            "receipt_count": self.receipt_count,
            "valid_receipt_count": self.valid_receipt_count,
            "execution_ids": list(self.execution_ids),
            "limitations": list(self.limitations),
            "applicability": self.applicability,
            "exit_code": self.exit_code,
            "next_action_on_failure": self.next_action_on_failure,
            "details": _json_safe(dict(self.details)),
        }

    def format_explanation(self) -> str:
        lines = [
            f"Gate {self.gate_id} ({self.capability}): {self.status}",
            STATUS_DEFINITIONS.get(self.status, ""),
            f"Receipts: {self.valid_receipt_count}/{self.receipt_count} valid; verification={self.verification_level}",
        ]
        if self.limitations:
            lines.append("Limitations: " + ", ".join(self.limitations))
        if self.execution_ids:
            lines.append("Executions: " + ", ".join(self.execution_ids))
        for finding in self.findings:
            lines.append("- " + finding.format_explanation())
        if self.next_action_on_failure and self.status not in {"PASS", "PASS_WITH_LIMITATIONS", "NOT_APPLICABLE"}:
            lines.append("Next action: " + self.next_action_on_failure)
        return "\n".join(lines)
