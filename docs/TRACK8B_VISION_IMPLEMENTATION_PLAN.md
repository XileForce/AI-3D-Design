# Track 8B vision implementation plan

Track 8A can store photographs, quality limits, and human marks. It does not classify defects from pixels.

## Adapter

`studio/experience/vision.py` defines `InspectionRequest` and `InspectionResult`. The current `LocalVisionAdapter` returns insufficient evidence, records that no weights were loaded or downloaded, and sets `autonomous_diagnosis` false.

A later adapter can accept images, a component id, the manufacturing snapshot, geometry metadata, user marks, and optional reference renders. It should return observations, regions, classifications, image limits, other explanations, capture tips, and model provenance. Human ground truth stays in a separate list from model predictions.

## What to train on later

Use the photographs you annotate on this H2D. Group training and validation by geometry family so two photos of the same print, and two prints of the same family, stay in one split. Do not start from MVTec AD, PaDiM, or PatchCore scores and call them FFF defects. Those methods are cited in `docs/research/TRACK8A_PHYSICAL_MANUFACTURING_INTELLIGENCE.md` as industrial-surface tools. The public FFF sets found for this track are in-process fixed cameras, not desk photos.

## Practical order

1. Collect real annotated prints with the Track 8A store.
2. Keep a frozen validation group by geometry family.
3. Only then try a small local model on the Windows machine, offline.
4. Report license, memory, speed, and where it is wrong.
5. Do not let the model overwrite your marks or change a slicer setting.

No model weights are downloaded by Track 8A.
