import json

from benchmarks.track7e.trace_audit import audit
from benchmarks.track7e2.experiment import instance
from studio.optimizer.contract import fingerprint


def test_audit_reconstructs_outcomes_and_detects_individual_corruptions(tmp_path):
    family, seed = "separable", 3000
    suites = [("shared", 5, None, ("maximin", "random")), ("expanded", 5, None, ("maximin",))]
    body = {"families": [family], "seeds": [seed], "suites": suites, "sources": {}}
    identity = fingerprint(body)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"identity": identity, **body}))
    path = tmp_path / f"{family}-{seed}.json"
    instance((family, seed, path, suites))
    pristine = path.read_text()
    assert audit(tmp_path, identity, replay_count=1)["errors"] == []

    def corrupt(change, error):
        shard = json.loads(pristine)
        change(shard["rows"][0])
        path.write_text(json.dumps(shard))
        assert any(error in problem for problem in audit(tmp_path, identity, replay_count=1)["errors"])

    corrupt(lambda row: row.update(arm="mislabeled"), "incorrect group label")
    corrupt(lambda row: row["trace"][1].__setitem__(0, "bad"), "unknown candidate")
    corrupt(lambda row: row["trace"].__setitem__(slice(1, 3), reversed(row["trace"][1:3])), "ordering")
    corrupt(lambda row: row["trace"][1].__setitem__(1, 0), "outcome mismatch")
    corrupt(lambda row: row.update(budget=2), "trial accounting mismatch")
    corrupt(lambda row: row.update(expense=10000), "expense or trial accounting mismatch")
    corrupt(lambda row: row.update(selected=["bogus"]), "invalid selected configuration")

    shard = json.loads(pristine)
    shard["rows"][-1]["generated"] = None
    path.write_text(json.dumps(shard))
    assert any("incorrect expanded attainable objective" in error for error in audit(tmp_path, identity)["errors"])

    path.unlink()
    assert any("Missing population" in error for error in audit(tmp_path, identity)["errors"])
    body["seeds"] = [seed + 1]
    manifest.write_text(json.dumps({"identity": fingerprint(body), **body}))
    assert audit(tmp_path, identity)["errors"] == ["Untrusted or modified manifest"]
