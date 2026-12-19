"""Algorithm identity, source fingerprint, and independent execution trace tests."""

from __future__ import annotations

import copy
from types import SimpleNamespace

import pytest

from studio.evidence.algorithms import (
    TRACE_EVENT_TYPES,
    AlgorithmRegistration,
    AlgorithmRegistry,
    build_default_algorithm_registry,
    run_traced_challenger,
    verify_execution_trace,
)
from studio.optimizer.challengers_8c import select_extra_trees_smbo, select_hierarchical_pairwise, select_pairwise
from studio.optimizer.generator import generate_hierarchical_candidates
from studio.optimizer.space import propose_candidates


def codes(findings):
    return {finding.code for finding in findings}


@pytest.fixture(scope="module")
def registry():
    return build_default_algorithm_registry()


def challenger_pool():
    return [
        {"candidate_id": "c0", "layer": 0.12, "infill": 10, "stage": "A_baseline"},
        {"candidate_id": "c1", "layer": 0.2, "infill": 15, "stage": "B_single_change"},
        {"candidate_id": "c2", "layer": 0.28, "infill": 20, "stage": "C_pairwise_interaction"},
        {"candidate_id": "c3", "layer": 0.2, "infill": 25, "stage": "D_higher_order"},
    ]


def evaluate_index(index: int) -> float:
    return [4.0, 1.0, 3.0, 2.0][index]


def test_default_algorithm_registry_registers_real_importable_implementations(registry):
    assert registry.algorithm_ids == (
        "apms_search",
        "extra_trees_smbo",
        "hierarchical_generator",
        "hierarchical_pairwise",
        "hybrid_current",
        "legacy_generator",
        "pairwise",
        "track6c_engine",
    )
    expected = {
        "hybrid_current": ("studio.optimizer.router", "run_adaptive_hybrid"),
        "apms_search": ("studio.optimizer.search", "run_apms"),
        "pairwise": ("studio.optimizer.challengers_8c", "select_pairwise"),
        "hierarchical_pairwise": ("studio.optimizer.challengers_8c", "select_hierarchical_pairwise"),
        "extra_trees_smbo": ("studio.optimizer.challengers_8c", "select_extra_trees_smbo"),
        "hierarchical_generator": ("studio.optimizer.generator", "generate_hierarchical_candidates"),
        "legacy_generator": ("studio.optimizer.space", "propose_candidates"),
        "track6c_engine": ("studio.optimizer.engine", "prepare_with_engine"),
    }
    for algorithm_id, (module, callable_name) in expected.items():
        registration = registry.require(algorithm_id)
        assert registration.module == module
        assert registration.callable_name == callable_name
        assert len(registration.source_fingerprint) == 64
        int(registration.source_fingerprint, 16)
        assert len(registration.dependency_fingerprint) == 64
        int(registration.dependency_fingerprint, 16)
        assert registration.supported_inputs
        assert registration.supported_modes
        assert callable(registry.resolve_callable(algorithm_id))
    assert registry.resolve_callable("pairwise") is select_pairwise
    assert registry.resolve_callable("hierarchical_pairwise") is select_hierarchical_pairwise
    assert registry.resolve_callable("extra_trees_smbo") is select_extra_trees_smbo
    ok, findings = registry.verify_registration_sources()
    assert ok, [finding.format_explanation() for finding in findings]


def test_trace_event_type_vocabulary_is_exact():
    assert TRACE_EVENT_TYPES == (
        "ALGORITHM_STARTED",
        "INPUTS_NORMALIZED",
        "POOL_GENERATED",
        "CANDIDATE_ELIGIBILITY_CHECKED",
        "CANDIDATE_SELECTED",
        "EVALUATION_REQUESTED",
        "EVALUATION_COMPLETED",
        "INCUMBENT_UPDATED",
        "STOPPING_DECISION",
        "FINAL_SELECTION",
        "ALGORITHM_COMPLETED",
    )


@pytest.mark.parametrize("algorithm_id", ["pairwise", "hierarchical_pairwise", "extra_trees_smbo"])
def test_real_challengers_execute_with_independently_verified_traces(registry, algorithm_id):
    kwargs = {"seed": 7, "cold_start": 2} if algorithm_id == "extra_trees_smbo" else {}
    out = run_traced_challenger(
        algorithm_id,
        challenger_pool(),
        ["layer", "infill"],
        evaluate_index,
        3,
        registry=registry,
        **kwargs,
    )
    assert out["verified"], [finding.format_explanation() for finding in out["findings"]]
    assert out["selection_independently_observed"] is True
    assert out["result"]["eval_count"] == len(out["independent_evaluations"])
    evaluated_indexes = [row["candidate_index"] for row in out["independent_evaluations"]]
    assert evaluated_indexes == out["result"]["evaluated"]
    assert out["result"]["selected"] in evaluated_indexes
    assert out["selected_candidate_id"] in [row["candidate_id"] for row in out["independent_evaluations"]]

    event_types = [row["event_type"] for row in out["trace_events"]]
    assert event_types[0] == "ALGORITHM_STARTED"
    assert "EVALUATION_REQUESTED" in event_types
    assert "EVALUATION_COMPLETED" in event_types
    assert event_types[-2:] == ["FINAL_SELECTION", "ALGORITHM_COMPLETED"]
    assert [row["seq"] for row in out["trace_events"]] == list(range(1, len(out["trace_events"]) + 1))

    independent_ids = [row["candidate_id"] for row in out["independent_evaluations"]]
    verified, findings = verify_execution_trace(
        out["trace_events"],
        registry=registry,
        expected_algorithm_id=algorithm_id,
        independent_eval_ids=independent_ids,
    )
    assert verified, [finding.format_explanation() for finding in findings]


def test_real_generators_invoke_on_deterministic_small_fixtures(registry):
    config = {
        "layer_height_mm": 0.2,
        "wall_loops": 3,
        "infill_density_pct": 15,
        "infill_pattern": "gyroid",
        "supports": False,
        "top_shell_layers": 4,
        "bottom_shell_layers": 4,
        "brim_type": "no_brim",
        "ironing_type": "no ironing",
        "wall_generator": "classic",
        "nozzle_mm": 0.4,
        "material": "PLA",
        "objective": "balanced",
        "advanced_settings": {"overrides": {}},
        "process_settings": [],
    }
    brief = SimpleNamespace(
        support_policy="automatic",
        material=None,
        manufacturing_engine=None,
        description="small deterministic fixture",
        intended_use="",
        revision_instructions="",
        expected_loads="",
    )
    hierarchical = generate_hierarchical_candidates(config, brief, {}, capacity=5)
    assert 0 < len(hierarchical["proposals"]) <= 5
    assert hierarchical["accounting"]
    hier_fps = [row["config_key"] for row in hierarchical["proposals"]]
    assert len(hier_fps) == len(set(hier_fps))

    legacy = propose_candidates(config, brief, {})
    assert len(legacy["proposals"]) >= 2
    legacy_fps = [row["configuration_fingerprint"] for row in legacy["proposals"]]
    assert len(legacy_fps) == len(set(legacy_fps))

    # Registry identity points at these exact real callables rather than test doubles.
    assert registry.resolve_callable("hierarchical_generator") is generate_hierarchical_candidates
    assert registry.resolve_callable("legacy_generator") is propose_candidates


def verified_trace(registry):
    out = run_traced_challenger("pairwise", challenger_pool(), ["layer", "infill"], evaluate_index, 3, registry=registry)
    assert out["verified"]
    return out


def test_spoofed_source_fingerprint_fails_trace_verification(registry):
    out = verified_trace(registry)
    trace = copy.deepcopy(out["trace_events"])
    trace[0]["source_fingerprint"] = "0" * 64
    ids = [row["candidate_id"] for row in out["independent_evaluations"]]
    verified, findings = verify_execution_trace(trace, registry=registry, expected_algorithm_id="pairwise", independent_eval_ids=ids)
    assert not verified
    assert "TRACE_SOURCE_FINGERPRINT_MISMATCH" in codes(findings)


def test_tampered_sequence_and_chronology_fail_trace_verification(registry):
    out = verified_trace(registry)
    ids = [row["candidate_id"] for row in out["independent_evaluations"]]

    duplicate_seq = copy.deepcopy(out["trace_events"])
    duplicate_seq[1]["seq"] = duplicate_seq[0]["seq"]
    verified, findings = verify_execution_trace(duplicate_seq, registry=registry, expected_algorithm_id="pairwise", independent_eval_ids=ids)
    assert not verified
    assert "TRACE_SEQUENCE_NONMONOTONIC" in codes(findings)

    bad_time = copy.deepcopy(out["trace_events"])
    bad_time[-1]["timestamp_utc"] = "2000-01-01T00:00:00Z"
    verified, findings = verify_execution_trace(bad_time, registry=registry, expected_algorithm_id="pairwise", independent_eval_ids=ids)
    assert not verified
    assert "TRACE_CHRONOLOGY_INVALID" in codes(findings)


def test_unevaluated_final_selection_fails_even_when_lifecycle_shape_is_present(registry):
    out = verified_trace(registry)
    trace = copy.deepcopy(out["trace_events"])
    final = next(row for row in trace if row["event_type"] == "FINAL_SELECTION")
    final["candidate_id"] = "unevaluated-spoof"
    ids = [row["candidate_id"] for row in out["independent_evaluations"]]
    verified, findings = verify_execution_trace(trace, registry=registry, expected_algorithm_id="pairwise", independent_eval_ids=ids)
    assert not verified
    assert "TRACE_SELECTED_NOT_EVALUATED" in codes(findings)


def test_independent_evaluation_log_mismatch_fails(registry):
    out = verified_trace(registry)
    incomplete_ids = [row["candidate_id"] for row in out["independent_evaluations"][:-1]]
    verified, findings = verify_execution_trace(
        out["trace_events"], registry=registry, expected_algorithm_id="pairwise", independent_eval_ids=incomplete_ids
    )
    assert not verified
    assert "TRACE_EVALUATION_LOG_MISMATCH" in codes(findings)


def test_missing_lifecycle_and_unregistered_algorithm_fail(registry):
    out = verified_trace(registry)
    ids = [row["candidate_id"] for row in out["independent_evaluations"]]
    without_final = [row for row in copy.deepcopy(out["trace_events"]) if row["event_type"] != "FINAL_SELECTION"]
    verified, findings = verify_execution_trace(without_final, registry=registry, expected_algorithm_id="pairwise", independent_eval_ids=ids)
    assert not verified
    assert "TRACE_LIFECYCLE_EVENT_MISSING" in codes(findings)

    verified, findings = verify_execution_trace(out["trace_events"], registry=registry, expected_algorithm_id="spoofed_algorithm", independent_eval_ids=ids)
    assert not verified
    assert "ALGORITHM_NOT_REGISTERED" in codes(findings)


def test_registry_rejects_duplicate_algorithm_identity():
    registration = AlgorithmRegistration(
        algorithm_id="x",
        module="studio.optimizer.challengers_8c",
        callable_name="select_pairwise",
        source_fingerprint="a" * 64,
        dependency_fingerprint="b" * 64,
        supported_inputs=("pool",),
        supported_modes=("test",),
    )
    registry = AlgorithmRegistry([registration])
    with pytest.raises(ValueError, match="duplicate algorithm_id"):
        registry.register(registration)

