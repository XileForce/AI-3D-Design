# Track 8A feedback workflow

## Quick note

The viewer asks how the print turned out: Excellent, Good, Acceptable, Poor, or Failed. Notes and categories are optional. Unfilled fields stay unknown.

Choose the version you printed. Leaving that blank saves the note without attaching it to the current publication.

## A sentence

This is read locally and only for a few plain phrases:

> It printed really well overall. The stand fits perfectly, but the mounting peg is slightly too tight.

The original sentence is stored. "Fits perfectly" and "slightly too tight" become inferred notes. They are not measurements and they are not a confirmed diagnosis. If you also pick a rating, your rating is kept even when the sentence sounds different.

## Photographs

JPEG, PNG, and WebP are accepted. HEIC is accepted only when the installed image library can decode it; otherwise the note explains that the codec is missing. Executables and other files are rejected. The original bytes are stored unchanged. A display image and a thumbnail are separate files. Quality warnings (blur, exposure, low resolution) do not label the part as defective.

You can mark a rectangle on a photo later through the annotation API. The saved coordinates are the original image coordinates. A thumbnail scale is computed when the mark is displayed.

## Measurements

Enter nominal and measured millimeters when you have them. The signed error is measured minus nominal. Relative error is omitted when the nominal is zero. If you also enter the instrument uncertainty, a difference inside that uncertainty is not treated as a confirmed deviation.

For a peg and socket, diametral clearance is socket minus peg. Radial clearance is half of that. The note says whether the peg, the socket, or both moved. It does not recommend a global XY change from one joint.

## After you save

The history list shows the date, the version if it was identified, the material if you entered it, and the rating. Open the same object later to compare attempts. A comparison names every setting that changed. It does not credit one setting when several changed.

## First real print

1. Print from Bambu Studio yourself. This application will not start the job.
2. In the viewer, choose the version you printed.
3. Pick a rating. Add a sentence if something was off.
4. Add a photo only if it helps. A good print does not need a set of photos.
5. Add caliper readings for any joint that matters.
6. Read the advice as a suggestion. Printer settings are not changed.
