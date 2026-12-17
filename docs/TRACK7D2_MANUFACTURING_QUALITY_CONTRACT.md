# Track 7D.2 — Manufacturing Quality Contract

## 1. Purpose

The Manufacturing Quality Contract (`studio/optimizer/quality_contract.py`, schema `7d2.mqc.1`) prevents slicing optimization from silently sacrificing required visual, structural, dimensional, or material properties to win on predicted print time.

The contract is resolved once from the `DesignBrief`, baseline configuration, and geometry analysis before candidate exploration begins, and remains immutable for the duration of the optimization request. Historical recommendations cannot relax the contract.

## 2. Requirement Origins & Severities

Every requirement carries an explicit **origin**:
- `EXPLICIT_USER`
- `DESIGN_SPECIFICATION`
- `ASSEMBLY_INTERFACE`
- `MATERIAL_PROFILE`
- `PRINTER_CAPABILITY`
- `GEOMETRY_DERIVED`
- `PURPOSE_DERIVED`
- `SYSTEM_DEFAULT`
- `HISTORICAL_RECOMMENDATION`

And an explicit **severity**:
- `HARD_REQUIREMENT` — must remain satisfied (e.g., `strict_support_free`, explicit ironing request, PLA Aero foaming calibration lock, explicit mating dimensions).
- `QUALITY_FLOOR` — minimum acceptable suitability (e.g., `max_layer_height_mm`, `min_wall_loops`, `min_infill_density_pct`, thin-feature preservation).
- `PREFERRED_PROPERTY` — must not be silently discarded for speed (e.g., `PREFERRED` ironing on decorative relief panels); removing it is classified as `QUALITY_TRADEOFF` and surfaced as an optional alternative rather than silently auto-selected.
- `OPTIONAL_ENHANCEMENT` — may be enabled or omitted based on evidence and user priorities.
- `UNKNOWN` — cannot be treated as verified equivalence.

User requirements and physical restrictions always take precedence over inferred preferences (for example, `manufacturing_objective="fastest"` overrides an inferred decorative layer-height cap unless the user also explicitly requested `high_detail`).

## 3. Ironing Intent States

`resolve_ironing_intent(brief, config, features)` classifies every request into one of five states:

| State | Meaning | Optimizer Behavior |
|---|---|---|
| `REQUIRED` | Explicit user ironing request or high-detail surface finish on a flat decorative object. | Disabling ironing is a `QUALITY_REQUIREMENT_VIOLATION` (hard blocked). |
| `PREFERRED` | Decorative/display object with meaningful exposed contiguous horizontal top area and baseline ironing enabled. | Disabling ironing is classified as `QUALITY_TRADEOFF`; retained under `balanced` and surfaced as an explicit optional faster alternative with a disclosure that physical appearance has not been compared. |
| `AUTOMATIC` | General part with exposed flat top surface where ironing is optional. | Assessed by geometry and objective; may be omitted when justified. |
| `DISABLED` | Explicit user "no ironing", or incompatible material (`tpu`, `pla_aero`). | Never enable ironing. |
| `INAPPLICABLE` | Curved organic sculpture or negligible contiguous flat top area (`< 150 mm²`). | Do not spend extra trials searching ironing. |

## 4. Multidimensional Candidate Evaluation & Savings Accounting

`evaluate_candidate_quality(baseline_row, candidate_row, contract)` evaluates surface inclination, horizontal finish (ironing segments + setting), shell/structural floors, support burden, and physical finish/strength (honestly marked `UNKNOWN` until physically measured) without collapsing quality into an arbitrary scalar score.

Each candidate resolves to one of:
- `QUALITY_REQUIREMENTS_PRESERVED` -> `REQUIREMENTS_PRESERVED_SAVINGS`
- `QUALITY_PROXY_IMPROVED` -> `QUALITY_PROXY_PRESERVED_SAVINGS`
- `QUALITY_TRADEOFF` -> `OPTIONAL_QUALITY_TRADEOFF_SAVINGS`
- `QUALITY_UNCERTAIN` -> `UNVERIFIED_QUALITY_SAVINGS`
- `QUALITY_REQUIREMENT_VIOLATION` -> `DISALLOWED_SAVINGS`

## 5. Quality-Aware Historical Transfer

`studio/optimizer/history.py::retrieve_historical_guidance` enforces contract compatibility before proposing warm starts:
- A historical winner with `ironing_type="no ironing"` is stripped/rejected when the target contract has `ironing_intent` in `{"REQUIRED", "PREFERRED"}`.
- Generic `pla` records are strictly isolated from `pla_aero` foaming material contracts.
- Every persisted history record stores `quality_contract_fingerprint` and `ironing_intent`.
