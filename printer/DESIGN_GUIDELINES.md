# FDM guidelines for the Bambu Lab H2D

These rules are how this workspace designs parts. Printer limits come from the official H2D technical specifications, the Bambu Lab dual-nozzle printable-range article, and the Bambu Studio machine profile installed on this PC (`02.00.00.29`). Filament temperatures come from that Studio installation and are stored in `material_profiles.json`.

A guideline is not a test result. Where a fit or a load matters, print a sample.

## Orientation

Put the largest flat face on the textured PEI plate. Let holes that must be round run vertically. A tall thin feature should be designed so its layers are not asked to act as a hinge.

The shared dual-nozzle volume is 300 x 320 x 320 mm. Use that whenever two materials or two colors are in one job. A single material can use the right nozzle's 325 x 320 x 325 mm volume, or the left nozzle's 325 x 320 x 320 mm volume. Both nozzles printing the same filament can cover 350 mm in X at up to 320 mm tall.

## Strength and layers

Layer bonds are the weak direction. A bracket should stand so the upright's layers run across the load path when that is practical, and the inside corner should be a fillet rather than a sharp notch.

Use at least three walls on a 0.4 mm nozzle. Functional parts in this workspace use four or five walls and gyroid infill (15% for housings, about 40% for brackets). A 2.4 mm wall is the ordinary choice. 1.2 mm is the minimum for something that must stay in one piece.

## Walls, features, and first layers

The 0.4 mm nozzle's practical line is about 0.42 mm. Do not design a freestanding wall thinner than two lines. Text and snap hooks need enough thickness to survive removal from the plate.

Chamfer bed-contact edges by about 0.4 mm. Also set Bambu Studio's elephant-foot compensation near 0.10 mm and look at the first layer. The chamfer and the slicer setting work together; neither one is a measurement of your particular filament.

## Tolerances and fits

Vertical holes print small. Starting clearance diameters for a 0.4 mm nozzle are listed in `components/fasteners.py` (for example 4.8 mm for an M4 screw). They are larger than a machined ISO hole on purpose. Confirm them with a test print before depending on them.

Sliding fits start at 0.20 to 0.30 mm per side for PLA. A closer gap is a press or a snap, and it needs a test. Do not overlap two solids in the CAD model to represent a press fit. Model the rest position with the intended gap, and write down that the real fit is untested.

Printed threads use an ISO thread from `bd_warehouse` with a short chamfer on both ends. Thread strength is not known until it is assembled. For a structural screw, design a clearance hole and use a metal screw.

## Overhangs, bridges, and supports

Faces steeper than about 40 degrees from horizontal usually print on this machine without support. Shallower downward faces, other than the face sitting on the bed, should be redesigned or given support. Short bridges can succeed where a long flat underside cannot. The validation report measures the area; the slicer makes the final support decision.

The second nozzle can carry a dedicated support material (Support for PLA, Support for ABS, or PVA) so the model material stays on the first nozzle. PVA is soluble and is not a structural material. Support materials do not make a weak shape strong.

## Warping and heat

ABS, ASA, nylon, and polycarbonate profiles in the installed Studio data turn the chamber on (60 to 65 C, within the printer's 65 C maximum). Use a brim for those materials. PLA and PETG profiles leave the chamber cold.

The profile field `temperature_vitrification` is a glass-transition figure from Bambu Studio. It is not a continuous-use temperature and it is not a safety rating.

## Surface and appearance

Round vertical corners. Chamfer rims that a hand will touch. Keep color breaks in a multi-color part on a horizontal plane when you can, so each nozzle prints whole layers. A 0.15 mm side gap around a flush inlay keeps the meshes from occupying the same volume; the slicer still needs a check that the two objects meet.

## Assemblies and mechanisms

Export each moving part as its own solid, in the assembled position, with clearance. Print-in-place mechanisms are a special case: the gap has to survive the first layers fusing, so start generous (0.30 mm or more) and expect to reprint.

Snaps are modeled unflexed, with a gap under the catch. The report must say that the arm has to bend to assemble and that the holding force was not calculated.

## Fiber-filled and flexible materials

Carbon-fiber and glass-fiber profiles that require nozzle HRC 40 need a hardened nozzle. The H2D ships with hardened steel. Fiber-filled filament is stiffer and more brittle; do not use it for a clip that must bend.

TPU 95A and 90A are for grips, feet, and hinges. Their volumetric limits in the installed profiles are a few mm³/s, so they set the speed of a mixed job. The machine profile lists a TPU high-flow variant on the second extruder. A TPU part printed against PETG or PLA may rely on the pocket around it more than on a chemical bond. Test that bond.

## What the automatic checks do not prove

The pipeline checks solid validity, a watertight manifold mesh, sampled wall thickness, bounding-box size, H2D volume, mesh-to-solid volume, pairwise interference, and declared clearance. It does not run finite-element analysis, a fatigue test, a food-contact review, or a fit test on your filament.
