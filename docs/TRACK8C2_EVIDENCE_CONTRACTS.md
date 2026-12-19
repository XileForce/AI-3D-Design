# Track 8C.2 evidence contracts reference

This reference describes the machine-enforced contract vocabulary exported to `reports/track8c2_contract_registry.json` by `benchmarks/track8c2/publish_results.py`.

## Typed semantic predicates

There are exactly 22 `PredicateKind` values:

| Predicate | Meaning |
|---|---|
| `REQUIRED` | Required key exists; presence is not truthiness. |
| `STRICT_BOOLEAN` | Value is exactly a Python boolean. |
| `EQUALS` | Strict semantic equality with the expected value. |
| `NOT_EQUALS` | Strict semantic inequality with the forbidden value. |
| `POSITIVE_INTEGER` | Strict integer greater than zero; booleans are rejected. |
| `NONNEGATIVE_INTEGER` | Strict integer greater than or equal to zero; booleans are rejected. |
| `FINITE_NUMBER` | Strict non-boolean number that is neither NaN nor infinite. |
| `NUMERIC_RANGE` | Finite number inside the configured inclusive bounds. |
| `NONEMPTY_STRING` | String with non-whitespace content. |
| `NONEMPTY_COLLECTION` | Collection with at least one element. |
| `ALLOWED_ENUM` | Value belongs to the declared enum set. |
| `REQUIRED_SUBSET` | Required members are present in a collection. |
| `UNIQUE_COLLECTION` | Collection members are unique under the configured identity semantics. |
| `EXACT_POPULATION` | Reconstructed population count equals the contract denominator exactly. |
| `MINIMUM_POPULATION` | Reconstructed population count meets the configured minimum. |
| `ARTIFACT_EXISTS` | Referenced artifact exists at the applicable verification level. |
| `ARTIFACT_CHECKSUM_MATCHES` | Artifact digest is independently recomputed and matches. |
| `SOURCE_COMPATIBLE` | Receipt source identity is compatible with the expected scoped source fingerprint. |
| `EXECUTION_KIND_MATCHES` | Receipt execution class satisfies the required class. |
| `TIMESTAMP_ORDER_VALID` | Timezone-aware event chronology is valid. |
| `OBSERVATIONS_CONSISTENT` | Cross-observation semantic consistency checks pass. |
| `RECONSTRUCTED_METRIC_MATCHES` | Independently reconstructed metric matches the reported metric within the contract tolerance. |

## Gate status semantics

| Status | Meaning |
|---|---|
| `PASS` | Every applicable mandatory requirement passed with compatible valid evidence and no accepted limitation. |
| `PASS_WITH_LIMITATIONS` | Mandatory requirements passed, but only explicitly allowlisted limitations remain. |
| `PARTIAL` | Some valid evidence exists, but the required population is incomplete. |
| `FAIL` | Valid compatible evidence supports a negative capability conclusion. |
| `INVALID_EVIDENCE` | Evidence is malformed, inconsistent, semantically false, duplicate-conflicting, or artifact-mismatched. |
| `MISSING_EVIDENCE` | No required capability receipt exists. |
| `INCOMPATIBLE_EVIDENCE` | Evidence belongs to the wrong campaign, source, protocol, configuration, or execution class. |
| `BLOCKED_DEPENDENCY` | A required dependency was unavailable, so evaluation could not be performed. |
| `PENDING_REAL_PHYSICAL_PRINT` | A future real physical print is inherently required; this is not a pass. |
| `NOT_APPLICABLE` | The requirement is outside the justified evaluated configuration. |

## Deterministic process exit codes

| Exit | Meaning |
|---:|---|
| 0 | All applicable mandatory requirements passed. |
| 1 | Validation failed. |
| 2 | Required dependency unavailable. |
| 3 | Evidence missing, invalid, or incompatible. |
| 4 | Required population incomplete. |
| 5 | Internal verification error. |

Precedence is deterministic: internal verifier error first, then evidence integrity absence, incomplete population, validation failure, dependency blockage, and finally success.

## Capability contracts

The registry contains 39 contracts: 26 A-Z gates, five observer/camera subgates, seven vision subgates, and the explicitly separated real-slicing smoke contract.

| Gate | Capability |
|---|---|
| A | `evidence_integrity` |
| B | `evidence_provenance` |
| C | `negative_acceptance` |
| D | `observer_lifecycle` |
| E | `live_camera` |
| F | `inspection_queue_durability` |
| G | `gaming_deferral` |
| H | `vision_inference` |
| I | `http_physical_feedback` |
| J | `browser_workflow` |
| K | `optimizer_generators` |
| L | `optimizer_hybrid_reference` |
| M | `optimizer_matched_trials` |
| N | `optimizer_matched_expense` |
| O | `optimizer_quantity` |
| P | `optimizer_confirmation_6000` |
| Q | `historical_7d3_qualification` |
| R | `real_slicing_pairwise` |
| S | `effective_settings_verification` |
| T | `contoured_handle_regression` |
| U | `f1_typed_rejection` |
| V | `bed_arrangement` |
| W | `advanced_settings` |
| X | `physical_experience_isolation` |
| Y | `production_safety_defaults` |
| Z | `real_physical_print_lifecycle` |
| E1 | `live_telemetry` |
| E2 | `real_camera_acquisition` |
| E3 | `valid_image_decoding` |
| E4 | `persistent_camera_storage` |
| E5 | `frame_occurrence_association` |
| H1 | `vision_model_discovery` |
| H2 | `vision_model_execution` |
| H3 | `vision_structured_output` |
| H4 | `vision_camera_inference` |
| H5 | `vision_automatic_observer_inspection` |
| H6 | `vision_temporal_inspection` |
| H7 | `vision_calibrated_detection` |
| R_SMOKE | `real_slicing_smoke` |

The authoritative machine-readable field rules, cross-field rules, populations, artifact requirements, execution classes, and limitation policy are in `reports/track8c2_contract_registry.json` and `studio/evidence/capabilities/`.
