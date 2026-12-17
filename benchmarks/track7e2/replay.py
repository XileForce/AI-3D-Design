"""Recompute representative 7E.1 traces from the frozen source checkout."""

import argparse
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

PROTOCOL = Path(__file__).with_name("experimental_protocol.json")


def replay(checkpoint):
    from benchmarks.track7e1.benchmark import _instance

    protocol = json.loads(PROTOCOL.read_text(encoding="utf-8"))
    root = Path(_instance.__code__.co_filename).resolve().parents[2]
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    if revision != protocol["preregistered_against"]:
        raise ValueError(f"Replay needs frozen Track 7E.1, imported from {root} at {revision}")
    source = json.loads((checkpoint / "manifest.json").read_text(encoding="utf-8"))
    if source["identity"] != protocol["legacy_replay"]["source_fingerprint"]:
        raise ValueError("Unexpected source checkpoint identity")
    results = []
    with TemporaryDirectory() as tmp:
        for family, seed in protocol["legacy_replay"]["instances"]:
            filename = f"{family}-{seed}.json"
            target = Path(tmp) / filename
            _instance((family, seed, target))
            current, prior = (json.loads(path.read_text(encoding="utf-8")) for path in (target, checkpoint / filename))
            for instance in (current, prior):
                instance.pop("elapsed_seconds")
                for row in instance["runs"]:
                    row.pop("wall_seconds")
            results.append({"instance": f"{family}:{seed}", "runs": len(prior["runs"]), "identical": current == prior})
    return {"source_revision": revision, "source_checkpoint": source["identity"], "instances": results}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("checkpoint", type=Path)
    args = parser.parse_args()
    report = replay(args.checkpoint)
    print(json.dumps(report, indent=2))
    return int(not all(row["identical"] for row in report["instances"]))


if __name__ == "__main__":
    raise SystemExit(main())
