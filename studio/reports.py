"""Human-readable reports written next to every finished design."""

from __future__ import annotations

from pathlib import Path

from studio.design import Design
from studio.specs import profile, suggest_print_settings
from studio.validate import ValidationReport


def write_dimensions(design: Design, report: ValidationReport, path: Path) -> None:
    lines = [
        f"# {design.name}",
        "",
        design.description,
        "",
        "Units are millimeters.",
        "",
        "## Parameters",
        "",
        "| Name | Value |",
        "| --- | --- |",
    ]
    for key in sorted(design.parameters):
        lines.append(f"| {key} | {design.parameters[key]} |")
    if report.assembled_dimensions_mm:
        asm = report.assembled_dimensions_mm
        lines.extend(["", "## Assembled dimensions", "", f"- **Overall envelope**: {asm[0]:.2f} x {asm[1]:.2f} x {asm[2]:.2f} mm"])
    lines.extend(["", "## Per-component printable dimensions", ""])
    sizes = report.printable_dimensions_mm or report.part_sizes_mm
    for name, size in sizes.items():
        lines.append(f"- **{name}**: {size[0]:.2f} x {size[1]:.2f} x {size[2]:.2f} mm")
    lines.extend(["", "## Print orientation", "", design.print_orientation, ""])
    if design.usage:
        lines.extend(["## Intended use", "", design.usage, ""])
    path.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")


def write_print_sheet(design: Design, report: ValidationReport, path: Path) -> None:
    keys = design.material_keys() or [design.recommended_material]
    overhangs = [check for check in report.checks if check.name.startswith("overhang:") and check.status == "warn"]
    lines = [
        f"# Print sheet: {design.name}",
        "",
        "These are suggested Bambu Studio settings. Nothing here starts a print.",
        "",
        f"Recommended material key: `{design.recommended_material}`",
        "",
        design.print_orientation,
        "",
    ]
    if len(keys) > 1:
        lines.append(
            "Assign each part below to its own nozzle. Keep the objects inside the shared "
            "300 x 320 x 320 mm area. The installed machine profile lists Direct Drive TPU High Flow "
            "on the second extruder, so put TPU there when that hotend is fitted."
        )
        lines.append("")
    slowest = None
    for key in keys:
        record = profile(key)
        settings = suggest_print_settings(key, structural=design.structural, wants_support=False)
        speed = settings["max_volumetric_speed_mm3_s"]
        if slowest is None or speed < slowest:
            slowest = speed
        lines.extend(
            [
                f"## {key}",
                "",
                f"- Studio profile: {record.get('profile')}",
                f"- Nozzle: {settings['nozzle_temperature_c']:.0f} C (first layer {settings['first_layer_nozzle_c']:.0f} C)",
                f"- Textured PEI bed: {settings['textured_pei_bed_c']:.0f} C",
                f"- Chamber: {settings['chamber_c']:.0f} C ({'on' if settings['enable_chamber_heater'] else 'off'})",
                f"- Profile volumetric limit: {speed:.1f} mm^3/s",
                f"- Hardened nozzle required by this profile: {settings['hardened_nozzle_required_by_profile']}",
                "",
            ]
        )
    primary = suggest_print_settings(keys[0], structural=design.structural, wants_support=False)
    lines.extend(
        [
            "## Shared process",
            "",
            f"- Printer profile: {primary['printer_profile']}",
            f"- Plate: {primary['plate']}",
            f"- Nozzle diameter: {primary['nozzle_diameter_mm']} mm",
            f"- Layer height: {primary['layer_height_mm']} mm",
            f"- Walls / top / bottom: {primary['walls']} / {primary['top_layers']} / {primary['bottom_layers']}",
            f"- Infill: {primary['infill_percent']}% {primary['infill_pattern']}",
            f"- Brim: {primary['brim']}",
            "- Supports: use the print orientation above. Overhang notes below are measured on the assembled model, not after each part is laid on the bed.",
            f"- Elephant foot compensation: {primary['elephant_foot_compensation_mm']} mm, in addition to any chamfer modeled on the part",
            "",
        ]
    )
    if slowest is not None and len(keys) > 1:
        lines.append(
            f"When these parts print together, limit the job to the slower material ({slowest:.1f} mm^3/s)."
        )
        lines.append("")
    if overhangs:
        lines.extend(["## Assembled-position overhangs", ""])
        for check in overhangs:
            lines.append(f"- {check.name}: {check.detail}")
        lines.append("")
    lines.append("Open the 3MF in Bambu Studio and confirm the nozzle assignment before printing.")
    path.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")


def write_assembly_instructions(design: Design, report: ValidationReport, path: Path) -> None:
    lines = [
        f"# Assembly instructions: {design.name}",
        "",
        "Per-component material and nozzle assignments below are design metadata only. "
        "Bambu Studio material/nozzle assignment is not verified until sliced in Bambu Studio.",
        "",
    ]
    if report.assembled_dimensions_mm:
        asm = report.assembled_dimensions_mm
        lines.append(f"- **Assembled envelope**: {asm[0]:.2f} x {asm[1]:.2f} x {asm[2]:.2f} mm")
        lines.append("")
    lines.extend(["## Components", ""])
    for part in design.parts:
        psize = (report.printable_dimensions_mm or report.part_sizes_mm).get(part.name)
        size_txt = f"{psize[0]:.2f} x {psize[1]:.2f} x {psize[2]:.2f} mm" if psize else "unmeasured"
        orient = part.print_orientation or design.print_orientation
        lines.append(
            f"- **{part.name}** (`{part.component_id}`): material `{part.material}`, color `{part.color}`, "
            f"printable size {size_txt}, print rotation {tuple(part.print_rotation_deg)}, orientation: {orient}"
        )
    if design.assembly_instructions:
        lines.extend(["", "## Assembly steps", ""])
        for idx, step in enumerate(design.assembly_instructions, start=1):
            lines.append(f"{idx}. {step}")
    if design.intentional_contacts:
        lines.extend(["", "## Declared mating contacts", ""])
        for left, right in design.intentional_contacts:
            lines.append(f"- `{left}` <-> `{right}`")
    path.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
