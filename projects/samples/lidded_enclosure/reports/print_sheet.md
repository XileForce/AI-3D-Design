# Print sheet: lidded_enclosure

These are suggested Bambu Studio settings. Nothing here starts a print.

Recommended material key: `pla`

Print the box opening up and the lid with the plug facing up, each flat on the textured PEI plate.

## pla

- Studio profile: Bambu PLA Basic @BBL H2D
- Nozzle: 220 C (first layer 220 C)
- Textured PEI bed: 55 C
- Chamber: 0 C (off)
- Profile volumetric limit: 25.0 mm^3/s
- Hardened nozzle required by this profile: False

## Shared process

- Printer profile: Bambu Lab H2D 0.4 nozzle
- Plate: Textured PEI
- Nozzle diameter: 0.4 mm
- Layer height: 0.2 mm
- Walls / top / bottom: 3 / 5 / 4
- Infill: 15% gyroid
- Brim: False
- Supports: use the print orientation above. Overhang notes below are measured on the assembled model, not after each part is laid on the bed.
- Elephant foot compensation: 0.1 mm, in addition to any chamfer modeled on the part

## Assembled-position overhangs

- overhang:box: About 115 mm^2 of downward surface is shallower than 40 degrees from horizontal (worst 0 degrees), excluding the bed face. Print rotation is 0, 0, 0 degrees, so this is the assembly pose. This is a heuristic. Plan supports, or change the print rotation. It does not by itself mean the slicer must enable supports.
- overhang:lid: About 7185 mm^2 of downward surface is shallower than 40 degrees from horizontal (worst 0 degrees), excluding the bed face. Print rotation is 0, 0, 0 degrees, so this is the assembly pose. This is a heuristic. Plan supports, or change the print rotation. It does not by itself mean the slicer must enable supports.

Open the 3MF in Bambu Studio and confirm the nozzle assignment before printing.
