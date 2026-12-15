# Print sheet: grip_pull

These are suggested Bambu Studio settings. Nothing here starts a print.

Recommended material key: `petg`

Print flat, pocket and grip facing up. PETG on one nozzle, TPU 95A on the other.

Assign each part below to its own nozzle. Keep the objects inside the shared 300 x 320 x 320 mm area. The installed machine profile lists Direct Drive TPU High Flow on the second extruder, so put TPU there when that hotend is fitted.

## petg

- Studio profile: Generic PETG @BBL H2D
- Nozzle: 255 C (first layer 255 C)
- Textured PEI bed: 70 C
- Chamber: 0 C (off)
- Profile volumetric limit: 12.0 mm^3/s
- Hardened nozzle required by this profile: False

## tpu_95a

- Studio profile: Bambu TPU 95A @BBL H2D
- Nozzle: 230 C (first layer 230 C)
- Textured PEI bed: 35 C
- Chamber: 0 C (off)
- Profile volumetric limit: 3.6 mm^3/s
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

When these parts print together, limit the job to the slower material (3.6 mm^3/s).

Open the 3MF in Bambu Studio and confirm the nozzle assignment before printing.
