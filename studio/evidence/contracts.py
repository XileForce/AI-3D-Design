"""Capability acceptance contracts for Track 8C.2 independent verification."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Callable, Iterable

from studio.evidence.predicates import Predicate

if TYPE_CHECKING:
    from studio.evidence.findings import GateEvaluation


@dataclass(frozen=True)
class FieldRule:
    field: str
    predicate: Predicate
    required: bool = True
    description: str = ""


@dataclass(frozen=True)
class CrossFieldRule:
    name: str
    check: Callable[[dict[str, Any], dict[str, Any]], tuple[bool, str]]
    description: str = ""
    severity: str = "ERROR"


@dataclass(frozen=True)
class CapabilityContract:
    gate_id: str
    capability: str
    title: str
    version: str
    required_kinds: tuple[str, ...]
    field_rules: tuple[FieldRule, ...]
    cross_field_rules: tuple[CrossFieldRule, ...] = ()
    require_artifact_on_disk: bool = False
    min_receipts: int = 1
    allow_limitations: bool = False
    allowed_limitations: tuple[str, ...] = ()
    pending_status_if_missing: str | None = None
    custom_evaluator: Callable[..., GateEvaluation | None] | None = None
    scope_notes: str = ""
    next_action_on_failure: str = ""

    def to_dict(self, *, include_callable_names: bool = True) -> dict[str, Any]:
        def pred_dict(p: Predicate) -> dict[str, Any]:
            return {
                "kind": str(p.predicate_kind.value),
                "expected": p.expected if not callable(p.expected) else getattr(p.expected, "__name__", repr(p.expected)),
                "minimum": p.minimum,
                "maximum": p.maximum,
                "values": list(p.values) if p.values is not None else None,
                "required": list(p.required) if isinstance(p.required, (list, tuple)) else p.required,
                "metric": p.metric,
                "tolerance": p.tolerance,
                "description": p.description,
                "params": {k: (getattr(v, "__name__", repr(v)) if callable(v) else v) for k, v in p.params.items()},
            }

        return {
            "gate_id": self.gate_id,
            "capability": self.capability,
            "title": self.title,
            "version": self.version,
            "required_kinds": list(self.required_kinds),
            "field_rules": [
                {
                    "field": rule.field,
                    "required": rule.required,
                    "description": rule.description,
                    "predicate": pred_dict(rule.predicate),
                }
                for rule in self.field_rules
            ],
            "cross_field_rules": [
                {
                    "name": rule.name,
                    "description": rule.description,
                    "severity": rule.severity,
                    "check": getattr(rule.check, "__name__", repr(rule.check)) if include_callable_names else "<callable>",
                }
                for rule in self.cross_field_rules
            ],
            "require_artifact_on_disk": self.require_artifact_on_disk,
            "min_receipts": self.min_receipts,
            "allow_limitations": self.allow_limitations,
            "allowed_limitations": list(self.allowed_limitations),
            "pending_status_if_missing": self.pending_status_if_missing,
            "custom_evaluator": getattr(self.custom_evaluator, "__name__", None) if self.custom_evaluator else None,
            "scope_notes": self.scope_notes,
            "next_action_on_failure": self.next_action_on_failure,
        }


class ContractRegistry:
    """Versioned registry keyed by stable gate identifier and capability name."""

    def __init__(self, contracts: Iterable[CapabilityContract] | None = None) -> None:
        self._by_gate: dict[str, CapabilityContract] = {}
        self._by_capability: dict[str, CapabilityContract] = {}
        for contract in contracts or ():
            self.register(contract)

    def register(self, contract: CapabilityContract) -> None:
        if not contract.gate_id or not contract.capability:
            raise ValueError("Contract requires non-empty gate_id and capability")
        if contract.gate_id in self._by_gate:
            raise ValueError(f"Duplicate contract gate_id: {contract.gate_id}")
        if contract.capability in self._by_capability:
            raise ValueError(f"Duplicate contract capability: {contract.capability}")
        self._by_gate[contract.gate_id] = contract
        self._by_capability[contract.capability] = contract

    def get(self, key: str) -> CapabilityContract | None:
        return self._by_gate.get(key) or self._by_capability.get(key)

    def lookup(self, key: str) -> CapabilityContract | None:
        """Look up a contract by either stable gate_id or capability name."""
        return self.get(key)

    def get_by_gate(self, gate_id: str) -> CapabilityContract | None:
        return self._by_gate.get(gate_id)

    def get_by_capability(self, capability: str) -> CapabilityContract | None:
        return self._by_capability.get(capability)

    def contracts(self) -> tuple[CapabilityContract, ...]:
        return tuple(self._by_gate.values())

    def __len__(self) -> int:
        return len(self._by_gate)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 2,
            "contracts": [contract.to_dict() for contract in self._by_gate.values()],
        }

    def export_json(self, *, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent, sort_keys=True, default=str)
