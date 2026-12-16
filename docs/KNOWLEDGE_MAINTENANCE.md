# Manufacturing knowledge maintenance

Knowledge lives in `studio/knowledge/data/catalog.json`. The loader checks the schema in `studio/knowledge/schema.py`. Reviewed entries are the only ones used for explanations. Preparation does not need a network connection.

## Add or change an entry

1. Add an object with every field in the schema. Use `null` when the value is unknown.
2. Set `evidence_class` to one of `hardware_restriction`, `slicer_compatibility`, `user_calibration`, `manufacturer_guidance`, `physical_observation`, `material_family`, `engineering_heuristic`, `research_directional`, or `unknown`.
3. Leave `review_status` as `unverified` until a person has checked the source.
4. Run the knowledge tests. The fingerprint covers the reviewed entries.

Do not assign a Bambu PETG HF value to a spool whose variant is unknown.

## User datasheets

`studio.knowledge.import_user_datasheet` stores a sheet under `studio/knowledge/user/` with `review_status: unverified`. It does not apply temperatures or flow.

## Research requests

`studio.cli knowledge request "generic PETG drying"` writes a JSON request. The request tells a later coding agent to fetch public sources, to avoid sending geometry or credentials, and to store the result unverified. The file is data. It is not a script.

## Conflicts

`studio.knowledge.resolve` decides by the kind of claim:

- A hardware temperature cap is kept even if a calibration or a datasheet is hotter.
- An applicable user flow calibration is kept instead of generic manufacturer flow guidance.
- Any other numeric disagreement stays unresolved and is not written into a profile.

Resolved text is an explanation. `overrides_applied` stays false for ordinary optimization.
