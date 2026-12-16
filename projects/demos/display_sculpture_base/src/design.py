"""Multipart display sculpture base with keyed alignment, removable insert, and deterministic proxy."""

from __future__ import annotations

from pathlib import Path

from studio.assembly import load_component_module
from studio.design import Design, Parameter, Parameters
from studio.functional import InterfaceClearance, MatingAlignment

WARNINGS: list[str] = []

params = Parameters(
    base_diameter=Parameter(96.0, minimum=60.0, maximum=160.0, increment=2.0, display_name="Base Diameter", group="Base"),
    base_height=Parameter(14.0, minimum=10.0, maximum=30.0, increment=1.0, display_name="Base Height", group="Base"),
    insert_diameter=Parameter(64.0, minimum=40.0, maximum=120.0, increment=2.0, display_name="Insert Diameter", group="Insert"),
    insert_height=Parameter(6.0, minimum=4.0, maximum=14.0, increment=0.5, display_name="Insert Height", group="Insert"),
    clearance=Parameter(0.25, minimum=0.1, maximum=0.5, increment=0.05, display_name="Key Clearance", group="Fit"),
)


def build(p: Parameters) -> Design:
    WARNINGS.clear()
    project = Path(__file__).resolve().parents[1]
    ped_mod = load_component_module(project, "src/components/pedestal.py")
    ins_mod = load_component_module(project, "src/components/insert.py")
    pedestal = ped_mod.make_pedestal(p.base_diameter, p.base_height, p.clearance, WARNINGS)
    insert = ins_mod.make_insert(p.insert_diameter, p.insert_height, p.base_height, p.clearance)
    proxy = ins_mod.make_sculpture_proxy(p.base_height + p.clearance + p.insert_height + p.clearance)

    reqs = (
        InterfaceClearance("pedestal_base", "decorative_insert", p.clearance, "insert_key_fit"),
        InterfaceClearance("decorative_insert", "sculpture_proxy", p.clearance, "sculpture_seat"),
        MatingAlignment("decorative_insert", "pedestal_base", (0.0, 0.0, p.base_height - 3.0), (0.0, 0.0, p.base_height - 3.0), 0.1, "keyed_pin_center"),
    )

    return Design(
        name="display_sculpture_base",
        description="Multipart display sculpture base with keyed alignment socket, removable insert, and sculpture proxy.",
        parts=[pedestal, insert, proxy],
        exploded_mm={"pedestal_base": (0, 0, 0), "decorative_insert": (0, 0, 22.0), "sculpture_proxy": (0, 0, 48.0)},
        print_orientation="Print pedestal and sculpture flat; flip decorative insert top-down.",
        recommended_material="pla",
        parameters=p.as_dict(),
        functional_requirements=reqs,
        assembly_instructions=[
            "Seat the keyed decorative insert pin into the pedestal socket.",
            "Place the sculpture onto the insert platform.",
        ],
    )
