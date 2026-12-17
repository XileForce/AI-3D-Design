# Track 7E material resolution

`resolve_filament_preset` keeps Generic PETG and Bambu PETG HF distinct.

Precedence for a PETG request:

1. An explicit installed variant, including `Bambu PETG HF` and `Generic PETG`.
2. A bare `petg` request uses Generic PETG when that file is installed.
3. A bare `petg` request does not fall through to PETG HF. If Generic PETG is absent the result is `variant_unspecified` and unresolved.
4. An explicit variant that is not installed stays unresolved. It is not replaced by another specialized preset.

PLA Basic remains the branded default for a bare PLA request. That is a separate family default, not a PETG substitution.

Protected calibration keys are compared one by one. A missing applicable observed or authorized value is `UNKNOWN`. `NOT_APPLICABLE` is only for a parameter the comparison marks inapplicable. A missing value is not a match.

Nozzle-specific filenames are still recognized. The cloud VM does not have the workstation's Bambu Studio system directory, so profile tests build a temporary filament folder.
