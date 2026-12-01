"""Run the review lifecycle with a deterministic test actor and real Git checkouts."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

from nudge.rsi import baseline, check_selection_changed, compare, reserve, seal
from nudge.store import register
from nudge.strategies import initialize
from nudge.web import create_app, grant


def test_review_promotion_inheritance_and_rollback(tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[1]
    subprocess.run(["cargo", "build", "--locked", "--bins"], cwd=root, check=True)
    metadata = subprocess.check_output(["cargo", "metadata", "--format-version", "1", "--no-deps"],
                                       cwd=root, text=True)
    (tmp_path / "target").mkdir()
    (tmp_path / "target/release").symlink_to(Path(json.loads(metadata)["target_directory"]) / "debug")
    scope = "example/engineering/backend"
    assets = tmp_path / "assets"
    monkeypatch.setenv("NUDGE_ASSET_HOME", str(assets))
    repo = assets / "repositories/backend/sample"
    repo.mkdir(parents=True)
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    (repo / "state").write_text("valid")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                    "-c", "commit.gpgsign=false", "commit", "-qm", "fixture"], cwd=repo, check=True)
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    register(tmp_path, dict(team="backend", project="sample", company="example", organization="engineering",
                            commit=revision, path="repositories/backend/sample", source="local-test",
                            allowed_paths=["state"], data=["state"]))
    client = create_app(tmp_path).test_client()
    headers = {"Authorization": "Bearer " + grant(tmp_path, "tester", scope, "reviewer"),
               "Accept": "application/json"}

    def start():
        res = client.post("/investigations", json={"method": "interview", "target": "backend/sample"},
                          headers=headers)
        assert res.status_code == 201
        return res.json

    def post(url, **data):
        return client.post(url, headers=headers, json=data)

    script = tmp_path / "actor.py"
    script.write_text('''import json, sys
from pathlib import Path
p = json.load(sys.stdin)
if p["question"] == "unstable":
    counter = Path(__file__).with_suffix(".count")
    count = int(counter.read_text()) if counter.exists() else 0
    counter.write_text(str(count + 1))
    action = {"decision": "accept" if count % 2 == 0 else "reject"}
elif not p["history"]:
    action = {"check": "probe-" + p["strategy"]}
else:
    action = {"decision": "reject" if p["history"][-1]["output"].strip() == "wrong" else "accept"}
print(json.dumps(action))
''')
    file = tmp_path / "baseline"
    file.write_text("v0")
    first = initialize(tmp_path, scope, file)
    original = start()
    assert original["strategy"]["id"] == first["id"]
    for generation in (1, 2):
        case = start()
        url = case["url"]

        settings = dict(max_ms=6000, max_checks=1, repeats=2)
        suite = dict(**settings, cases=[])
        for kind in ("valid", "wrong"):
            case_id = f"round-{generation}-{kind}"
            probes = {f"probe-v{v}": [sys.executable, "-c",
                      "from pathlib import Path; print(" +
                      (repr(kind) if v == generation else "Path('state').read_text()") + ")"]
                      for v in range(3)}
            task = dict(id=case_id, repo=str(repo), revision=revision, model="fixture",
                        actor=[sys.executable, str(script)], probes=probes, question="check",
                        max_ms=settings["max_ms"], max_checks=settings["max_checks"])
            manifest = tmp_path / (case_id + ".json")
            manifest.write_text(json.dumps(task))
            suite["cases"].append(dict(manifest=manifest.name, expected="accept" if kind == "valid" else "reject"))
        suite_file = tmp_path / f"suite-{generation}.json"
        suite_file.write_text(json.dumps(suite))
        commitment = reserve(tmp_path, scope, suite_file)
        with pytest.raises(ValueError, match="봉인"):
            baseline(tmp_path, case["id"], manifest, "reject")
        with pytest.raises(ValueError, match="해시"):
            seal(tmp_path, case["strategy"]["id"], suite_file, "0" * 64)
        seal(tmp_path, case["strategy"]["id"], suite_file, commitment)
        with pytest.raises(ValueError, match="봉인"):
            baseline(tmp_path, case["id"], manifest, "reject")
        dev = tmp_path / "development.json"
        task["id"] = f"development-{generation}"
        dev.write_text(json.dumps(task))
        with pytest.raises(ValueError, match="봉인"):
            baseline(tmp_path, case["id"], dev, "reject")
        task["question"] = "Investigate the development-only state counter"
        task["probes"][f"probe-v{generation}"] = [sys.executable, "-c", "print('development state')"]
        dev.write_text(json.dumps(task))
        evidence = baseline(tmp_path, case["id"], dev, "reject")["note_id"]
        result = post(url + "/strategy-proposals", source_note=evidence, instructions=f"v{generation}",
                      expected_check=f"probe-v{generation}", expected_change="Inspect the new invariant", counterexample="Normal replacement")
        assert result.status_code == 201
        candidate = result.json["id"]
        review = f"{url}/strategies/{candidate}/review"
        assert post(review, decision="approve", reason="too early").status_code == 409
        original_actor = script.read_bytes()
        script.write_bytes(original_actor + b"\n# changed since sealing\n")
        with pytest.raises(ValueError, match="봉인"):
            compare(tmp_path, candidate, suite_file)
        script.write_bytes(original_actor)
        result = compare(tmp_path, candidate, suite_file)
        assert result["recommendation"] == "review"
        assert Path(result["report"]).is_file()
        detail = client.get(url, headers=headers).json
        summary = detail["strategy_proposals"][0]["evaluations"][0]["summary"]
        assert summary["parent_calibration"] == {
            f"round-{generation}-{kind}": ["accept", "accept"] for kind in ("valid", "wrong")
        }
        assert summary["cases"][1]["predicted_check_observed"]
        assert summary["recovered_regressions"] == 1
        assert ("against_initial" in summary) == (generation == 2)
        if generation == 2:
            assert summary["parent_against_initial"]["recovered_regressions"] == 0
            assert summary["against_initial"]["recovered_regressions"] == 1
            assert "1차 승인 전략의 재현" in Path(result["report"]).read_text()
        assert post(review, decision="approve", reason="inspected each paired result").json["active"] == candidate
        assert start()["strategy"]["id"] == candidate
        assert client.get(original["url"], headers=headers).json["strategy"]["id"] == first["id"]
    with pytest.raises(ValueError, match="봉인"):
        compare(tmp_path, candidate, tmp_path / "suite-1.json")
    assert post(review, decision="rollback", reason="restore prior version").json["active"] == case["strategy"]["id"]
    assert start()["strategy"] == case["strategy"]

    unstable_case = start()
    unstable_task = dict(task, id="unstable-holdout", question="unstable")
    manifest.write_text(json.dumps(unstable_task))
    suite["cases"][-1] = dict(manifest=manifest.name, expected="reject")
    normal_task = dict(task, id="new-normal", question="new normal behavior")
    normal = tmp_path / "new-normal.json"
    normal.write_text(json.dumps(normal_task))
    suite["cases"][0] = dict(manifest=normal.name, expected="accept")
    suite_file.write_text(json.dumps(suite))
    seal(tmp_path, unstable_case["strategy"]["id"], suite_file)
    task.update(id="new-development", question="another independent development observation")
    dev.write_text(json.dumps(task))
    evidence = baseline(tmp_path, unstable_case["id"], dev, "reject")["note_id"]
    proposal = post(unstable_case["url"] + "/strategy-proposals", source_note=evidence,
                    instructions="v3", expected_change="measure state", counterexample="valid state")
    assert proposal.status_code == 201
    outcome = compare(tmp_path, proposal.json["id"], suite_file)
    assert outcome["recommendation"] == "hold"
    report_path = Path(outcome["report"])
    assert "parent_calibration_inconclusive" in report_path.read_text()
    assert not list(report_path.parent.glob("*-candidate.json"))
    with pytest.raises(ValueError, match="종결"):
        compare(tmp_path, proposal.json["id"], suite_file)

@pytest.mark.parametrize(("expected", "old", "new", "changed"), [
    ("state", ["exit"], ["exit", "state"], True),
    ("state", ["exit", "state"], ["state", "exit"], True),
    ("state", ["state", "exit"], ["state", "size"], False),
    ("state", ["exit"], ["size"], False),
    (None, ["exit"], ["state"], False),
])
def test_recovered_case_needs_predicted_check_change(expected, old, new, changed):
    assert check_selection_changed(expected, old, new) is changed
