"""Registry of Track 8C.1 execution receipts stored on disk."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from studio.evidence.storage import load_receipts

DEFAULT_RECEIPT_LOG = Path("reports/track8c1_evidence_registry.jsonl")


class EvidenceRegistry:
    def __init__(self, path: Path = DEFAULT_RECEIPT_LOG):
        self.path = path

    def all(self) -> list[dict[str, Any]]:
        return load_receipts(self.path)

    def by_capability(self, capability: str) -> list[dict[str, Any]]:
        return [r for r in self.all() if r.get("capability") == capability]

    def summary(self) -> dict[str, Any]:
        rows = self.all()
        by_cap: dict[str, int] = {}
        by_kind: dict[str, int] = {}
        for r in rows:
            cap = str(r.get("capability") or "unknown")
            kind = str(r.get("execution_kind") or "unknown")
            by_cap[cap] = by_cap.get(cap, 0) + 1
            by_kind[kind] = by_kind.get(kind, 0) + 1
        return {
            "registry_path": str(self.path),
            "total_receipts": len(rows),
            "by_capability": by_cap,
            "by_execution_kind": by_kind,
        }

    def export_index(self, out_path: Path) -> Path:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        payload = self.summary()
        payload["receipts"] = self.all()
        out_path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
        return out_path
