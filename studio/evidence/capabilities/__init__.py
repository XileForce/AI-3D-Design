"""Track 8C.1 capability-specific acceptance contracts."""

from __future__ import annotations

from studio.evidence.contracts import ContractRegistry
from studio.evidence.capabilities.safety import SAFETY_CONTRACTS, GATE_A, GATE_B, GATE_C, GATE_Y
from studio.evidence.capabilities.observer import OBSERVER_CONTRACTS, GATE_D, GATE_F, GATE_G
from studio.evidence.capabilities.camera import CAMERA_CONTRACTS, GATE_E, GATE_E1, GATE_E2, GATE_E3, GATE_E4, GATE_E5
from studio.evidence.capabilities.vision import VISION_CONTRACTS, GATE_H, GATE_H1, GATE_H2, GATE_H3, GATE_H4, GATE_H5, GATE_H6, GATE_H7
from studio.evidence.capabilities.feedback import FEEDBACK_CONTRACTS, GATE_I, GATE_X
from studio.evidence.capabilities.browser import BROWSER_CONTRACTS, GATE_J
from studio.evidence.capabilities.optimizer import OPTIMIZER_CONTRACTS, GATE_K, GATE_L, GATE_M, GATE_N, GATE_O, GATE_P
from studio.evidence.capabilities.manufacturing import (
    MANUFACTURING_CONTRACTS,
    REAL_SLICING_SMOKE,
    GATE_Q,
    GATE_R,
    GATE_S,
    GATE_T,
    GATE_U,
    GATE_V,
    GATE_W,
    GATE_Z,
)

# Stable alphabetical gate order A-Z. The tuple deliberately contains exactly one
# contract for each Track 8C.1 gate; smoke and subgate contracts are separate.
GATE_A_TO_Z_CONTRACTS = (
    GATE_A, GATE_B, GATE_C, GATE_D, GATE_E, GATE_F, GATE_G, GATE_H, GATE_I, GATE_J,
    GATE_K, GATE_L, GATE_M, GATE_N, GATE_O, GATE_P, GATE_Q, GATE_R, GATE_S, GATE_T,
    GATE_U, GATE_V, GATE_W, GATE_X, GATE_Y, GATE_Z,
)

SUBGATE_CONTRACTS = (
    GATE_E1, GATE_E2, GATE_E3, GATE_E4, GATE_E5,
    GATE_H1, GATE_H2, GATE_H3, GATE_H4, GATE_H5, GATE_H6, GATE_H7,
    REAL_SLICING_SMOKE,
)

ALL_CONTRACTS = GATE_A_TO_Z_CONTRACTS + SUBGATE_CONTRACTS


def build_default_contract_registry() -> ContractRegistry:
    """Build the default independent acceptance-contract registry."""
    return ContractRegistry(ALL_CONTRACTS)


__all__ = [
    "ALL_CONTRACTS",
    "BROWSER_CONTRACTS",
    "CAMERA_CONTRACTS",
    "FEEDBACK_CONTRACTS",
    "GATE_A_TO_Z_CONTRACTS",
    "MANUFACTURING_CONTRACTS",
    "OBSERVER_CONTRACTS",
    "OPTIMIZER_CONTRACTS",
    "REAL_SLICING_SMOKE",
    "SAFETY_CONTRACTS",
    "SUBGATE_CONTRACTS",
    "VISION_CONTRACTS",
    "build_default_contract_registry",
] + [f"GATE_{letter}" for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"] + [
    "GATE_E1", "GATE_E2", "GATE_E3", "GATE_E4", "GATE_E5",
    "GATE_H1", "GATE_H2", "GATE_H3", "GATE_H4", "GATE_H5", "GATE_H6", "GATE_H7",
]
