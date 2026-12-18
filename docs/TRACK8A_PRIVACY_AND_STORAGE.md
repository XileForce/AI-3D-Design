# Track 8A privacy and storage

## Where data lives

The production database is `%APPDATA%\AI-3D-Design\experience\experience.sqlite`. Photographs are under the `attachments` folder next to it:

- `originals/` — the file you supplied, unchanged
- `display/` — a JPEG for the screen
- `thumbs/` — a small JPEG

`AI3D_EXPERIENCE_ROOT` overrides that folder. Tests and benchmarks use their own folders. Those folders are not part of the git repository. `.gitignore` also ignores an accidental `experience-data/` directory.

## What is not stored in git

Physical print history, photographs, measurements, the SQLite files, and printer identifiers from this store. Shared report metadata for a photo keeps the checksum, size, viewpoint, and quality limits. It does not copy a camera serial or a location.

## Integrity

Writes use a SQLite transaction. A failed write rolls back. Import of a photograph whose bytes do not match the declared checksum is rejected and leaves no partial rows. A file that is not a SQLite database is not overwritten. Deleting a print removes its rows and, when no other row uses the same checksum, its files.

## What the application does not do

- It does not send photographs or models to an external service.
- It does not start a print.
- It does not change calibration or manufacturing profiles.
- It does not treat a synthetic fixture as production experience.
- It does not treat slicer verification as a physical success.

Export JSON with `studio.cli experience export`. Import it with `studio.cli experience import --file export.json` into the store you choose. You can delete one print with `studio.cli experience delete --print-id ID`.

The viewer endpoints are localhost-only, same as the rest of the studio server.
