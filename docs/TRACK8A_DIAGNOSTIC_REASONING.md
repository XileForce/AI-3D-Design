# Track 8A diagnostic reasoning

Diagnoses are rules over the record you saved. There is no language-model call and no probability percentage.

Each hypothesis has a possible cause, supporting evidence, contradicting evidence, missing evidence, a confidence word, and optional next steps. `confirmed` is false. The plain-language confidence words are Strong support, Supported, Possible, Weak support, Not enough evidence, and Conflicts with other evidence.

## Drooping engine bells

If you report a droop, the geometry report already flagged a shallow overhang, and the toolpath shows no support extrusion, the shape-and-support explanation is marked Supported. Material behavior and cooling stay Possible or Weak. The next step is to look at the shape and the orientation. Temperature and flow are not offered as the fix.

## Rough top

A rough top with ironing off produces several possibilities: top shells, infill under the surface, and ironing. Ironing is labeled as one option, not the default. If a later print also changed speed, the comparison lists both changes and assigns no single cause.

## Tight peg

When both diameters are present, the note calculates intended clearance, observed clearance, and each side's signed error. The suggested change is local to that joint. Without measurements, the tight fit stays a report and the missing diameters are named.

## Disagreement

If one note says a defect is cosmetic and another says the print failed, both rows stay. The summary says the notes disagree.

## History

Advice from older prints is descriptive. It counts attempts and distinct geometries. Ten measurements of one hole are one attempt. Synthetic rows never enter that count. A slicer checkpoint never enters it either. Different materials, printers, nozzles, spools, or calibrations are left out when the question depends on them. The result says that these are the prints someone chose to record.

No recommendation writes a manufacturing setting.
