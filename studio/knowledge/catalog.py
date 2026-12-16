"""Reviewed local knowledge. Numbers are copied from the cited source or left unknown.

Bambu PETG HF guidance is not applied to an unidentified PETG spool.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from studio.knowledge.schema import knowledge_fingerprint, validate_entry

DATA_PATH = Path(__file__).resolve().parent / "data" / "catalog.json"
RETRIEVED = "2026-12-16"

def _entry(**kwargs: Any) -> dict[str, Any]:
    row = {
        "schema_version": 1,
        "manufacturer": None,
        "filament_variant": None,
        "value": None,
        "unit": None,
        "source_url": None,
        "source_revision": None,
        "retrieved_at": RETRIEVED,
        "applicability": {},
        "limitations": [],
        "review_status": "reviewed",
    }
    row.update(kwargs)
    return validate_entry(row)


def builtin_entries() -> list[dict[str, Any]]:
    """Curated entries. PLA and PETG are deeper than the other families on purpose."""
    hardware = "Local H2D design guidelines and printer profile notes. Not a measured part test."
    return [
        _entry(
            knowledge_id="h2d-nozzle-temperature-cap",
            material_family=None,
            claim="maximum_nozzle_temperature",
            value=350,
            unit="C",
            source_url=None,
            source_revision="printer/DESIGN_GUIDELINES.md",
            applicability={"printer": "Bambu Lab H2D"},
            evidence_class="hardware_restriction",
            limitations=[hardware, "A filament that asks for more than the machine allows cannot be printed by raising this cap."],
        ),
        _entry(
            knowledge_id="h2d-bed-temperature-cap",
            material_family=None,
            claim="maximum_bed_temperature",
            value=120,
            unit="C",
            source_revision="printer/DESIGN_GUIDELINES.md",
            applicability={"printer": "Bambu Lab H2D"},
            evidence_class="hardware_restriction",
            limitations=[hardware],
        ),
        _entry(
            knowledge_id="h2d-chamber-temperature-cap",
            material_family=None,
            claim="maximum_chamber_temperature",
            value=65,
            unit="C",
            source_revision="printer/DESIGN_GUIDELINES.md",
            applicability={"printer": "Bambu Lab H2D"},
            evidence_class="hardware_restriction",
            limitations=[hardware],
        ),
        _entry(
            knowledge_id="h2d-hardened-nozzle-for-fiber",
            material_family=None,
            claim="abrasive_nozzle_requirement",
            value="hardened_steel_or_harder",
            unit=None,
            source_revision="printer/DESIGN_GUIDELINES.md",
            applicability={"printer": "Bambu Lab H2D", "filament_class": "fiber_filled", "required_nozzle_hrc": 40},
            evidence_class="hardware_restriction",
            limitations=["Applies to profiles that declare required_nozzle_HRC of 40. The H2D includes a hardened nozzle. This does not certify every fiber-filled brand."],
        ),
        _entry(
            knowledge_id="pla-family-anisotropy",
            material_family="PLA",
            claim="layer_bond_is_the_weak_direction",
            value=None,
            source_url="https://www.oaepublish.com/articles/ss.2022.08",
            source_revision="Soft Sci 2022;2:11, published 2022-07-12",
            applicability={"process": "FDM", "transfer": "directional"},
            evidence_class="research_directional",
            limitations=[
                "Ahmad, Wong and Ghazali review desktop FDM studies, largely PLA and ABS, on printers other than the H2D.",
                "The review does not supply an H2D tensile allowables number.",
                "A layer-orientation indicator is not a strength prediction for an arbitrary part.",
            ],
        ),
        _entry(
            knowledge_id="pla-family-layer-height-surface",
            material_family="PLA",
            claim="finer_layers_reduce_stair_stepping",
            value=None,
            source_url="https://www.oaepublish.com/articles/ss.2022.08",
            source_revision="Soft Sci 2022;2:11, published 2022-07-12",
            applicability={"process": "FDM", "transfer": "directional"},
            evidence_class="research_directional",
            limitations=[
                "Cited experiments differ in printer, nozzle, layer height and measurement method.",
                "The studio stair-step value is a geometric proxy, not a measured roughness.",
            ],
        ),
        _entry(
            knowledge_id="pla-family-infill-not-proportional",
            material_family="PLA",
            claim="infill_density_is_not_a_proportional_strength_model",
            value=None,
            source_url="https://www.oaepublish.com/articles/ss.2022.08",
            source_revision="Soft Sci 2022;2:11, published 2022-07-12",
            applicability={"process": "FDM", "transfer": "directional"},
            evidence_class="research_directional",
            limitations=["Shell count, raster direction and geometry often matter as much as the infill percentage. Do not treat a density step as a known strength gain."],
        ),
        _entry(
            knowledge_id="pla-family-process-unknowns",
            material_family="PLA",
            claim="generic_pla_process_window",
            value=None,
            evidence_class="unknown",
            limitations=["No generic PLA technical data sheet is bundled. Temperature, flow and cooling stay on the installed profile or an explicit user calibration."],
        ),
        _entry(
            knowledge_id="petg-family-not-petg-hf",
            material_family="PETG",
            claim="variant_identity_required",
            value=None,
            source_url="https://store.bblcdn.com/s6/default/20423d7f839c4a66b9712508549c68b4/Bambu_PETG_HF_TDS.pdf",
            source_revision="Bambu PETG HF Technical Data Sheet V1.0, retrieved 2026-12-16",
            applicability={"filament_variant": None},
            evidence_class="material_family",
            limitations=["Generic PETG is not Bambu PETG HF. HF temperatures, speeds and specimen strengths are not copied onto an unidentified spool."],
        ),
        _entry(
            knowledge_id="petg-family-moisture",
            material_family="PETG",
            claim="drying_often_required",
            value=None,
            evidence_class="engineering_heuristic",
            limitations=["PETG is commonly moisture sensitive. The required oven time for an unidentified spool is unknown. Do not copy the Bambu PETG HF drying schedule onto it."],
        ),
        _entry(
            knowledge_id="bambu-petg-hf-identity",
            material_family="PETG",
            manufacturer="Bambu Lab",
            filament_variant="Bambu PETG HF",
            claim="filament_identity",
            value="Bambu PETG HF",
            source_url="https://store.bblcdn.com/s6/default/20423d7f839c4a66b9712508549c68b4/Bambu_PETG_HF_TDS.pdf",
            source_revision="TDS V1.0, retrieved 2026-12-16",
            applicability={"manufacturer": "Bambu Lab", "filament_variant": "Bambu PETG HF", "diameter_mm": 1.75},
            evidence_class="manufacturer_guidance",
            limitations=["Identity applies only when the spool is actually Bambu PETG HF."],
        ),
        _entry(
            knowledge_id="bambu-petg-hf-nozzle-temperature",
            material_family="PETG",
            manufacturer="Bambu Lab",
            filament_variant="Bambu PETG HF",
            claim="recommended_nozzle_temperature",
            value={"minimum": 230, "maximum": 260},
            unit="C",
            source_url="https://store.bblcdn.com/s6/default/20423d7f839c4a66b9712508549c68b4/Bambu_PETG_HF_TDS.pdf",
            source_revision="TDS V1.0, retrieved 2026-12-16",
            applicability={"manufacturer": "Bambu Lab", "filament_variant": "Bambu PETG HF", "nozzle_sizes_mm": [0.2, 0.4, 0.6, 0.8]},
            evidence_class="manufacturer_guidance",
            limitations=[
                "Manufacturer range for this variant. Ordinary optimization does not overwrite a calibrated profile temperature.",
                "The H2D nozzle cap is 350 C, so this range is inside the machine cap. That does not make 260 C the right setpoint.",
            ],
        ),
        _entry(
            knowledge_id="bambu-petg-hf-bed-temperature",
            material_family="PETG",
            manufacturer="Bambu Lab",
            filament_variant="Bambu PETG HF",
            claim="recommended_bed_temperature",
            value={"minimum": 65, "maximum": 75},
            unit="C",
            source_url="https://store.bblcdn.com/s6/default/20423d7f839c4a66b9712508549c68b4/Bambu_PETG_HF_TDS.pdf",
            source_revision="TDS V1.0, retrieved 2026-12-16",
            applicability={"manufacturer": "Bambu Lab", "filament_variant": "Bambu PETG HF", "bed_types": ["Engineering Plate", "High Temperature Plate", "Textured PEI Plate"]},
            evidence_class="manufacturer_guidance",
            limitations=["The TDS also says to use glue. Bed adhesion on the user's plate is untested."],
        ),
        _entry(
            knowledge_id="bambu-petg-hf-drying",
            material_family="PETG",
            manufacturer="Bambu Lab",
            filament_variant="Bambu PETG HF",
            claim="drying_schedule",
            value={"blast_drying_oven_c": 65, "blast_drying_oven_h": 8, "storage_humidity_rh_below": 20},
            unit=None,
            source_url="https://store.bblcdn.com/s6/default/20423d7f839c4a66b9712508549c68b4/Bambu_PETG_HF_TDS.pdf",
            source_revision="TDS V1.0, retrieved 2026-12-16",
            applicability={"manufacturer": "Bambu Lab", "filament_variant": "Bambu PETG HF"},
            evidence_class="manufacturer_guidance",
            limitations=["The heatbed drying alternative in the TDS is for an X1 series printer, not demonstrated here on the H2D. A kitchen oven is explicitly incompatible in the TDS."],
        ),
        _entry(
            knowledge_id="bambu-petg-hf-cooling",
            material_family="PETG",
            manufacturer="Bambu Lab",
            filament_variant="Bambu PETG HF",
            claim="part_cooling",
            value="fan_on",
            source_url="https://store.bblcdn.com/s6/default/20423d7f839c4a66b9712508549c68b4/Bambu_PETG_HF_TDS.pdf",
            source_revision="TDS V1.0, retrieved 2026-12-16",
            applicability={"manufacturer": "Bambu Lab", "filament_variant": "Bambu PETG HF"},
            evidence_class="manufacturer_guidance",
            limitations=["The TDS does not give a fan percentage. Do not invent one."],
        ),
        _entry(
            knowledge_id="bambu-petg-hf-speed-cap",
            material_family="PETG",
            manufacturer="Bambu Lab",
            filament_variant="Bambu PETG HF",
            claim="printing_speed_upper_guidance",
            value=300,
            unit="mm/s",
            source_url="https://store.bblcdn.com/s6/default/20423d7f839c4a66b9712508549c68b4/Bambu_PETG_HF_TDS.pdf",
            source_revision="TDS V1.0, retrieved 2026-12-16",
            applicability={"manufacturer": "Bambu Lab", "filament_variant": "Bambu PETG HF"},
            evidence_class="manufacturer_guidance",
            limitations=["A manufacturer speed cap is not a volumetric-flow calibration. Ordinary optimization leaves profile speeds locked."],
        ),
        _entry(
            knowledge_id="bambu-petg-hf-overhang-bridge",
            material_family="PETG",
            manufacturer="Bambu Lab",
            filament_variant="Bambu PETG HF",
            claim="manufacturer_overhang_and_bridge",
            value={"max_overhang_angle_deg": 70, "max_bridging_length_mm": 30},
            source_url="https://store.bblcdn.com/s6/default/20423d7f839c4a66b9712508549c68b4/Bambu_PETG_HF_TDS.pdf",
            source_revision="TDS V1.0, retrieved 2026-12-16",
            applicability={"manufacturer": "Bambu Lab", "filament_variant": "Bambu PETG HF"},
            evidence_class="manufacturer_guidance",
            limitations=[
                "The TDS writes '~ 70°' and does not say whether the angle is measured from horizontal or from vertical.",
                "Do not convert that figure into the studio's from-horizontal overhang threshold.",
                "The bridge length is a manufacturer illustration, not a guarantee for every span on the H2D.",
            ],
        ),
        _entry(
            knowledge_id="bambu-petg-hf-support",
            material_family="PETG",
            manufacturer="Bambu Lab",
            filament_variant="Bambu PETG HF",
            claim="compatible_support_material",
            value="Support for PETG",
            source_url="https://store.bblcdn.com/s6/default/20423d7f839c4a66b9712508549c68b4/Bambu_PETG_HF_TDS.pdf",
            source_revision="TDS V1.0, retrieved 2026-12-16",
            applicability={"manufacturer": "Bambu Lab", "filament_variant": "Bambu PETG HF"},
            evidence_class="manufacturer_guidance",
            limitations=["Naming a support material does not verify that it is loaded or that the slicer assigned it. Dual-material preparation stays manual."],
        ),
        _entry(
            knowledge_id="bambu-petg-hf-specimen-tensile",
            material_family="PETG",
            manufacturer="Bambu Lab",
            filament_variant="Bambu PETG HF",
            claim="specimen_tensile_strength",
            value={"xy_mpa": "34 ± 4", "z_mpa": "23 ± 4", "method": "ISO 527, GB/T 1040"},
            unit="MPa",
            source_url="https://store.bblcdn.com/s6/default/20423d7f839c4a66b9712508549c68b4/Bambu_PETG_HF_TDS.pdf",
            source_revision="TDS V1.0, retrieved 2026-12-16",
            applicability={
                "manufacturer": "Bambu Lab",
                "filament_variant": "Bambu PETG HF",
                "specimen": "100% infill, 255 C nozzle, 70 C bed, 200 mm/s, annealed and dried at 75 C for 8 h",
            },
            evidence_class="manufacturer_guidance",
            limitations=[
                "The TDS says these are standard-sample values for design reference and comparison only.",
                "They are not the strength of an arbitrary H2D part.",
                "The TDS does not recommend annealing general PETG HF prints because they can deform.",
                "XY versus Z is evidence of anisotropy for those specimens, not a load rating.",
            ],
        ),
        _entry(
            knowledge_id="abs-family-chamber",
            material_family="ABS",
            claim="enclosed_printing_usual",
            value=None,
            source_revision="printer/DESIGN_GUIDELINES.md",
            applicability={"printer": "Bambu Lab H2D", "transfer": "profile_heuristic"},
            evidence_class="engineering_heuristic",
            limitations=["Installed ABS profiles in the guidelines turn the chamber on. An unidentified ABS brand still has unknown temperatures. Warping is not predicted from the profile name."],
        ),
        _entry(
            knowledge_id="asa-family-chamber",
            material_family="ASA",
            claim="enclosed_printing_usual",
            value=None,
            source_revision="printer/DESIGN_GUIDELINES.md",
            evidence_class="engineering_heuristic",
            limitations=["Same boundary as ABS. Outdoor durability is not certified by selecting ASA."],
        ),
        _entry(
            knowledge_id="tpu-family-speed",
            material_family="TPU",
            claim="flexible_filament_limits_speed",
            value=None,
            source_revision="printer/DESIGN_GUIDELINES.md",
            evidence_class="engineering_heuristic",
            limitations=["TPU volumetric limits in the installed profiles are low. A bond to a rigid plastic is unproven. Ironing is not treated as compatible."],
        ),
        _entry(
            knowledge_id="pa-family-unknown",
            material_family="PA",
            claim="generic_nylon_process_window",
            value=None,
            evidence_class="unknown",
            limitations=["Nylon is moisture sensitive and usually wants an enclosure. No generic PA process window is stored. Do not copy another family's temperatures."],
        ),
        _entry(
            knowledge_id="pc-family-unknown",
            material_family="PC",
            claim="generic_polycarbonate_process_window",
            value=None,
            evidence_class="unknown",
            limitations=["Polycarbonate process windows are brand specific and often near machine limits. No generic setpoint is stored."],
        ),
        _entry(
            knowledge_id="cf-family-abrasive",
            material_family="CF",
            claim="fiber_filled_is_abrasive_and_brittle",
            value=None,
            source_revision="printer/DESIGN_GUIDELINES.md",
            applicability={"filament_class": "fiber_filled"},
            evidence_class="engineering_heuristic",
            limitations=["Carbon-fiber grades differ. A hardened nozzle is necessary when the profile requires it and is not a strength certification. Do not use a fiber-filled grade for a clip that must bend."],
        ),
        _entry(
            knowledge_id="support-family-not-structural",
            material_family="SUPPORT",
            claim="dedicated_support_is_not_structural",
            value=None,
            source_revision="printer/DESIGN_GUIDELINES.md",
            evidence_class="engineering_heuristic",
            limitations=["Support for PLA, Support for ABS, Support for PETG and PVA are support materials. PVA is soluble. Recommending one does not assign it in the slicer."],
        ),
        _entry(
            knowledge_id="pva-soluble-support",
            material_family="PVA",
            claim="soluble_support_not_structural",
            value=None,
            source_revision="printer/DESIGN_GUIDELINES.md",
            evidence_class="engineering_heuristic",
            limitations=["Solubility and removal still depend on geometry, interfaces and water conditions. None of that is verified here."],
        ),
        _entry(
            knowledge_id="uncertainty-nath-2020",
            material_family=None,
            claim="process_optimization_under_uncertainty",
            value=None,
            source_url="https://www.nist.gov/publications/optimization-fused-filament-fabrication-process-parameters-under-uncertainty-maximize",
            source_revision="Nath, Olson, Mahadevan and Lee, Additive Manufacturing 35, published 2020-06-09",
            applicability={"transfer": "methodological"},
            evidence_class="research_directional",
            limitations=[
                "The NIST paper optimizes extrusion temperature, velocity and layer thickness for geometry accuracy with a calibrated thermo-mechanical model.",
                "The abstract does not publish an H2D setpoint. Temperature and speed remain locked in ordinary optimization.",
                "Slicer estimates are not a substitute for their physical verification experiments.",
            ],
        ),
        _entry(
            knowledge_id="strand-stability-gkartzou-2023",
            material_family=None,
            claim="strand_geometry_depends_on_local_flow",
            value=None,
            source_url="https://pmc.ncbi.nlm.nih.gov/articles/PMC10744508/",
            source_revision="Gkartzou et al., Materials 2023, 16(24):7530, published 2023-12-06",
            applicability={"transfer": "methodological"},
            evidence_class="research_directional",
            limitations=[
                "The study is a methodology for strand stability and functional performance, including conductive filament and electrical resistance.",
                "Its quantitative deviations are not transferred to PLA or PETG on the H2D.",
            ],
        ),
    ]


@lru_cache(maxsize=1)
def load_catalog() -> list[dict[str, Any]]:
    if DATA_PATH.is_file():
        payload = json.loads(DATA_PATH.read_text(encoding="utf-8"))
        rows = payload["entries"] if isinstance(payload, dict) else payload
        return [validate_entry(row) for row in rows]
    return builtin_entries()


def active_entries() -> list[dict[str, Any]]:
    return [row for row in load_catalog() if row["review_status"] == "reviewed"]


def knowledge_status() -> dict[str, Any]:
    rows = load_catalog()
    reviewed = active_entries()
    return {
        "schema_version": 1,
        "entry_count": len(rows),
        "reviewed_count": len(reviewed),
        "fingerprint": knowledge_fingerprint(reviewed),
        "source": str(DATA_PATH) if DATA_PATH.is_file() else "builtin",
        "paid_api": False,
        "network_required_for_preparation": False,
    }


def write_catalog_file(path: Path | None = None) -> Path:
    target = path or DATA_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    rows = builtin_entries()
    body = {
        "schema_version": 1,
        "fingerprint": knowledge_fingerprint(rows),
        "entries": rows,
    }
    target.write_text(json.dumps(body, indent=2), encoding="utf-8")
    load_catalog.cache_clear()
    return target
