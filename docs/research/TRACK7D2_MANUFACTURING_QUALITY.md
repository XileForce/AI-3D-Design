# Track 7D.2 Research — Manufacturing Quality Contracts for FFF Optimization

This document establishes the technical basis for Track 7D.2's **Manufacturing Quality Contract** (`studio/optimizer/quality_contract.py`) and multidimensional quality-preserving candidate evaluation. Every claim is classified by its actual evidence basis: **directly supported (literature/source)**, **manufacturer-specific (Bambu Lab / H2D)**, **geometry-derived proxy**, **implementation heuristic**, or **physical measurement required**.

---

## 1. FFF Surface Roughness & Stair-Step Geometry

- **Directly supported (literature):** On sloped faces at angle $\theta$ from horizontal ($0^\circ$ flat, $90^\circ$ vertical), finite layer height $t$ produces a geometric staircase cusp height $h_c = t \cos\theta$ (with average theoretical roughness $R_a \approx \frac{t}{4}\cos\theta$ under idealized cylindrical bead profiles; Ahn et al., *Rapid Prototyping Journal*, 2009; Strano et al., *Journal of Manufacturing Processes*, 2011). Decreasing layer height strictly lowers the geometric cusp proxy on sloped/curved surfaces at a roughly inverse cost in layer count and print duration.
- **Geometry-derived proxy in this studio:** `studio/optimizer/geometry.py::stair_step_proxy` computes an area-weighted geometric cusp proxy from mesh face normals and `layer_height_mm`.
- **Physical measurement required:** Actual $R_a$/$R_z$ depends on nozzle wear, extrusion temperature, cooling, filament pigments, matte vs glossy blends, and vibration/input shaping. `stair_proxy_mm` is classified `GEOMETRY_DERIVED`, never `PHYSICALLY_MEASURED`.

## 2. Top-Surface Ironing Sensitivity

- **Manufacturer-specific (Bambu Studio source & Bambu Lab Wiki):** In Bambu Studio (`src/libslic3r/PrintConfig.cpp`), `ironing_type` supports `no ironing`, `top`, `topmost`, and `solid`, emitting `; FEATURE: Ironing` G-code toolpaths. Calibrated preset parameters (`ironing_flow`, `ironing_speed`, `ironing_spacing`, `ironing_inset`) remain profile-preserved (`CALIBRATION_REQUIRED`).
- **Engineering trade-off:** Ironing remelts and smooths exposed horizontal top surfaces, which can significantly reduce visible raster lines on flat decorative plaques and relief panels, but adds substantial print duration (e.g., `4,388` ironing segments adding ~`969s` on `decorative_relief_panel` in Track 7D.1). On fragmented small top islands or flexible TPU, ironing can cause heat buildup, pilling, or nozzle drag without visual benefit.
- **Implementation heuristic:** Track 7D.2 separates ironing intent into five explicit states (`REQUIRED`, `PREFERRED`, `AUTOMATIC`, `DISABLED`, `INAPPLICABLE`) derived from user instructions, purpose, surface priority, contiguous top area, and material compatibility. Removing ironing on a `PREFERRED` surface is classified as a `QUALITY_TRADEOFF` (never silently auto-selected for speed); removing it on a `REQUIRED` surface is a `QUALITY_REQUIREMENT_VIOLATION`.
- **Physical measurement required:** Whether ironing actually improves visual finish enough to justify its print time for a given filament brand/color must be validated physically (Track 8).

## 3. FFF Anisotropy & Wall-vs-Infill Structural Contribution

- **Directly supported (literature):** FFF parts are strongly anisotropic; tensile and flexural strength across layer boundaries (Z-axis) is substantially lower than in-plane (XY) filament alignment (Ahn et al., *Rapid Prototyping Journal*, 2002; Ziemian et al., 2012). Under bending and torsion, outer perimeter shells (`wall_loops`, top/bottom physical shell thickness) carry a disproportionately larger share of stress than low-density sparse infill because stress scales with distance from the neutral axis.
- **Implementation heuristic:** Structural contracts lock minimum `wall_loops`, physical top/bottom shell thickness (`shell_thickness_mm`), and `infill_density_pct` floors when `strength`, `expected_loads`, or durability cues are present. Increasing infill density is not treated as proportionally increasing physical strength.
- **Physical measurement required:** Load ratings, fatigue life, and snap-fit forces remain `PHYSICAL_VALIDATION_REQUIRED`.

## 4. Extrusion Width & Thin-Feature Preservation (Arachne vs Classic)

- **Directly supported (PrusaSlicer / OrcaSlicer / Bambu Studio source):** Classic perimeter generation uses fixed extrusion widths and can omit walls thinner than ~2 line widths unless `detect_thin_wall` is enabled. Arachne (`wall_generator="arachne"`, Kuipers et al., *CAD*, 2020) dynamically varies extrusion width to fill thin regions continuously without gap-fill artifacts, at the cost of slight dimensional sensitivity on very small internal holes.
- **Implementation heuristic:** Thin-wall enclosures and parts with flagged `thin_wall_risk` preserve `detect_thin_wall` and classify `wall_generator` as a quality floor / investigation parameter.

## 5. Dimensional Accuracy, Support Interfaces & Overhangs

- **Directly supported / manufacturer-specific:** Vertical holes and mating features experience first-layer elephant-foot expansion (`elefant_foot_compensation`) and material-specific thermal shrinkage (`shrinkage_compensation`). Support interfaces leave contact scarring on downward-facing surfaces; under `strict_support_free`, `enable_support == "0"` and `support_extrusion_segments == 0` in actual G-code are mandatory hard requirements.
- **Material-specific overhang limits:** `studio/printability.py::MATERIAL_OVERHANG_LIMITS_DEG` distinguishes PLA, PETG, ABS/ASA, TPU, and engineering polymers. Findings for standard PLA do not transfer identically to PETG (higher stringing/ooze, slower cooling) or **PLA Aero**.

## 6. PLA Aero (Foaming Lightweight PLA) Specifics

- **Manufacturer-specific (verified against installed `Bambu PLA Aero @BBL H2D.json`):**
  - Inheritance chain: `fdm_filament_common.json` → `fdm_filament_pla.json` → `Bambu PLA Aero @base.json` → `Bambu PLA Aero @BBL H2D.json`.
  - Installed profile values: `filament_type="PLA-AERO"`, `nozzle_temperature=220°C` (range `210–260°C`), `filament_flow_ratio=0.6`, `filament_max_volumetric_speed=6 mm³/s`, `filament_density=1.21 g/cm³` (pre-foaming filament density), `textured_plate_temp=55°C`.
- **Optimization restriction:** Because PLA Aero expands thermally via a foaming agent, its `0.6` flow ratio, `220°C` temperature, and `6 mm³/s` volumetric cap are tightly coupled foaming parameters. Generic PLA historical records must **never** transfer to `pla_aero`, and calibration verification must compare against the resolved `pla_aero` profile rather than standard PLA defaults.
- **Physical measurement required:** Foamed part density, dimensional expansion, and aerodynamic surface finish require physical calibration (`PHYSICAL_CALIBRATION_REQUIRED`).

## 7. Multiobjective Constrained Selection

- **Directly supported:** Rather than collapsing surface finish, structural floors, print time, and material mass into an arbitrary scalar sum, Track 7D.2 uses a lexicographic constrained hierarchy:
  1. Hardware & printer compatibility
  2. Explicit user requirements (`HARD_REQUIREMENT`)
  3. Design & assembly constraints (`HARD_REQUIREMENT`)
  4. Manufacturing safety & quality floors (`QUALITY_FLOOR`)
  5. Material quality trade-off gating (`PREFERRED_PROPERTY` — e.g., preserving preferred ironing unless the user explicitly opts into the faster trade-off)
  6. Verified time & material objective comparison
  7. Deterministic tie-breaking & incumbent preservation
- **Benchmark accounting separation:** Track 7D.2 separates `REQUIREMENTS_PRESERVED_SAVINGS`, `QUALITY_PROXY_PRESERVED_SAVINGS`, `PHYSICALLY_VALIDATED_SAVINGS`, `OPTIONAL_QUALITY_TRADEOFF_SAVINGS`, `UNVERIFIED_QUALITY_SAVINGS`, and `DISALLOWED_SAVINGS`.
