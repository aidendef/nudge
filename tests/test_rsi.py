"""Run the review lifecycle with a deterministic test actor and real Git checkouts."""
import hashlib
import html
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from nudge.rsi import (baseline, check_selection_changed, compare, efficiency_finding, export_report,
                       lineage, reserve, seal)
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

    auth = {"Authorization": headers["Authorization"]}
    viewer = {"Authorization": "Bearer " + grant(tmp_path, "reader", scope, "viewer")}
    outsider = {"Authorization": "Bearer " + grant(tmp_path, "outsider", "example/engineering/platform", "reviewer")}
    downloads = []

    def assert_download(case_url, evaluation, source):
        """The settled evaluation's report is served byte-for-byte, only inside its own investigation."""
        link = f"{case_url}/strategy-evaluations/{evaluation}/report.html"
        listed = client.get(case_url, headers=headers).json["strategy_proposals"][0]["evaluations"][0]
        assert (listed["id"], listed["report"]) == (evaluation, link)
        assert f'href="{link}" download' in client.get(case_url, headers=auth).get_data(as_text=True)
        for allowed in (auth, viewer):
            res = client.get(link, headers=allowed)
            assert res.status_code == 200
            assert res.data == Path(source).read_bytes()
            assert res.mimetype == "text/html"
            assert res.headers["Content-Disposition"] == (
                f'attachment; filename="nudge-strategy-evaluation-{evaluation}.html"')
        assert client.get(link).status_code == 401
        assert client.get(link, headers=outsider).status_code == 404
        assert client.get(f"{original['url']}/strategy-evaluations/{evaluation}/report.html",
                          headers=auth).status_code == 404
        assert client.get(f"{case_url}/strategy-evaluations/{evaluation + 1000}/report.html",
                          headers=auth).status_code == 404
        return link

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
        downloads.append((url, result["evaluation"], assert_download(url, result["evaluation"], result["report"])))
        detail = client.get(url, headers=headers).json
        summary = detail["strategy_proposals"][0]["evaluations"][0]["summary"]
        assert summary["parent_calibration"] == {
            f"round-{generation}-{kind}": ["accept", "accept"] for kind in ("valid", "wrong")
        }
        assert summary["cases"][1]["predicted_check_observed"]
        assert summary["recovered_regressions"] == 1
        assert ("against_initial" in summary) == (generation == 2)
        source = {"investigation": case["id"], "note": evidence}
        chain = summary["lineage"]
        assert chain == result["lineage"]
        assert chain[0] == {"id": candidate, "sha256": hashlib.sha256(f"v{generation}".encode()).hexdigest(),
                            "source": source, "approval": None}
        assert chain[-1] == {"id": first["id"], "sha256": first["digest"], "source": None, "approval": None}
        downloaded = html.unescape(client.get(downloads[-1][2], headers=auth).get_data(as_text=True))
        assert f"후보 #{candidate} · SHA256 {chain[0]['sha256']} · 근거 조사 #{case['id']} 노트 #{evidence}" in downloaded
        assert f"최초 전략 #{first['id']} · SHA256 {first['digest']} · 근거 노트 없음 · 승인 검토 없음" in downloaded
        # Each run costs one check here: 2 cases x 2 repeats per side, and no efficiency-only result.
        assert (summary["completed_paired_check_totals"], summary["efficiency_only"]) == ([4, 4], False)
        assert "완료된 짝비교의 검사 수 합계 · 부모 4회 · 후보 4회" in downloaded
        assert "부모·후보 판정 다름 · 검사 수 부모 2회 · 후보 2회" in downloaded
        stages = ["calibration", "candidate", "parent"] + (["initial"] if generation == 2 else [])
        records = sorted(f"0-{repeat}-{stage}.json" for repeat in (0, 1) for stage in stages)
        assert len(records) == (8 if generation == 2 else 6)
        listed = f"실행 원문(관리자용) · .nudge/rsi/{result['evaluation']}/ · " + ", ".join(records)
        assert listed in downloaded
        folder = Path(result["report"]).parent
        assert all((folder / name).is_file() for name in records)
        # The records hold the prompts and probe output; the report only points at them.
        assert "transcript" in (folder / records[1]).read_text() and "transcript" not in downloaded
        assert "available_checks" not in downloaded
        if generation == 1:
            assert [entry["id"] for entry in chain] == [candidate, first["id"]]
            approved_first = dict(chain[0])
        else:
            # Candidate, then the round-one strategy with the reason it was approved, then the initial one.
            assert [entry["id"] for entry in chain] == [candidate, approved_first["id"], first["id"]]
            approval = chain[1]["approval"]
            assert chain[1] == dict(approved_first, approval=approval)
            assert set(approval) == {"review", "evaluation", "reason"}
            assert approval["reason"] == "inspected round 1 paired results"
            assert approval["evaluation"] == downloads[0][1]
            parent_line = (f"부모 #{approved_first['id']} · SHA256 {approved_first['sha256']} · "
                           f"근거 조사 #{approved_first['source']['investigation']} "
                           f"노트 #{approved_first['source']['note']} · 승인 검토 #{approval['review']} "
                           f"(평가 #{downloads[0][1]}): inspected round 1 paired results")
            assert parent_line in downloaded
            positions = [downloaded.index(f"{role} #{number} ·") for role, number in
                         (("후보", candidate), ("부모", approved_first["id"]), ("최초 전략", first["id"]))]
            assert positions == sorted(positions)
        if generation == 2:
            assert summary["parent_against_initial"]["recovered_regressions"] == 0
            assert summary["against_initial"]["recovered_regressions"] == 1
            assert "1차 승인 전략의 재현" in Path(result["report"]).read_text()
        assert post(review, decision="approve",
                    reason=f"inspected round {generation} paired results").json["active"] == candidate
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

    # Each round's evaluation stays reachable only through the investigation that proposed it.
    (first_url, first_eval, _), (second_url, second_eval, _) = downloads
    for case_url, evaluation in ((first_url, second_eval), (second_url, first_eval)):
        assert client.get(f"{case_url}/strategy-evaluations/{evaluation}/report.html",
                          headers=auth).status_code == 404
    # A held evaluation that ended early is still a finished report, and so is a stopped one.
    held = assert_download(unstable_case["url"], outcome["evaluation"], report_path)
    from nudge.store import database
    with database(tmp_path) as db:
        db.execute("UPDATE strategy_evaluations SET recommendation='stop' WHERE id=?", (outcome["evaluation"],))
    assert_download(unstable_case["url"], outcome["evaluation"], report_path)
    # An evaluation still running (or killed) offers no download even if a file is already on disk.
    with database(tmp_path) as db:
        running = db.execute("INSERT INTO strategy_evaluations(candidate,suite_digest) VALUES (?,?) RETURNING id",
                             (proposal.json["id"], "0" * 64)).fetchone()[0]
    partial = tmp_path / ".nudge/rsi" / str(running)
    partial.mkdir()
    (partial / "report.html").write_text("<p>partial</p>")
    unfinished = f"{unstable_case['url']}/strategy-evaluations/{running}/report.html"
    assert client.get(unfinished, headers=auth).status_code == 404
    listed = client.get(unstable_case["url"], headers=headers).json["strategy_proposals"][0]["evaluations"]
    assert [(e["id"], e["report"]) for e in listed] == [(running, None), (outcome["evaluation"], held)]
    page = client.get(unstable_case["url"], headers=auth).get_data(as_text=True)
    assert unfinished not in page and held in page
    # A settled row whose file is gone is a 404, not a server error.
    report_path.unlink()
    assert client.get(held, headers=auth).status_code == 404

@pytest.mark.parametrize(("expected", "old", "new", "changed"), [
    ("state", ["exit"], ["exit", "state"], True),
    ("state", ["exit", "state"], ["state", "exit"], True),
    ("state", ["state", "exit"], ["state", "size"], False),
    ("state", ["exit"], ["size"], False),
    (None, ["exit"], ["state"], False),
])
def test_recovered_case_needs_predicted_check_change(expected, old, new, changed):
    assert check_selection_changed(expected, old, new) is changed


def test_lineage_refuses_records_from_another_team(tmp_path):
    from nudge.store import database
    scopes = ("example/engineering/backend", "example/engineering/platform")
    for scope in scopes:
        file = tmp_path / "baseline"
        file.write_text("baseline for " + scope)
        initialize(tmp_path, scope, file)
    with database(tmp_path) as db:
        ours, theirs = (db.execute("SELECT strategy_id FROM active_strategies WHERE scope=?",
                                   (scope,)).fetchone()[0] for scope in scopes)
        assert lineage(db, ours) == [{"id": ours, "sha256": hashlib.sha256(
            b"baseline for example/engineering/backend").hexdigest(), "source": None, "approval": None}]
        # A child that claims another team's strategy as its parent.
        child = db.execute("INSERT INTO strategies(scope,digest,instructions,parent_id) VALUES (?,?,?,?) "
                           "RETURNING id", (scopes[0], "0" * 64, "child", theirs)).fetchone()[0]
        with pytest.raises(ValueError, match="다른 팀 범위의 전략"):
            lineage(db, child)
    with database(tmp_path) as db:
        # A child whose evidence note sits in an investigation pinned to another team's strategy.
        # The fixture investigation has no registered asset, so skip that unrelated constraint.
        db.execute("PRAGMA foreign_keys=OFF")
        case = db.execute("INSERT INTO investigations(target_id,revision,method,subject,author) "
                          "VALUES ('platform/x','0','interview','s','a') RETURNING id").fetchone()[0]
        db.execute("INSERT INTO investigation_strategies VALUES (?,?)", (case, theirs))
        note = db.execute("INSERT INTO notes(investigation_id,author,kind,body) VALUES (?,?,?,?) RETURNING id",
                          (case, "a", "관측", "b")).fetchone()[0]
        borrowed = db.execute("INSERT INTO strategies(scope,digest,instructions,parent_id,source_note) "
                              "VALUES (?,?,?,?,?) RETURNING id", (scopes[0], "1" * 64, "x", ours, note)).fetchone()[0]
        with pytest.raises(ValueError, match="다른 팀 범위의 근거 노트"):
            lineage(db, borrowed)
        # Another team's approval of the same strategy id is not reported as ours.
        db.execute("INSERT INTO strategy_reviews(scope,candidate,previous,selected,reviewer,reason,action) "
                   "VALUES (?,?,?,?,?,?,?)", (scopes[1], ours, ours, ours, "r", "foreign reason", "approve"))
        assert lineage(db, ours)[0]["approval"] is None


def test_reported_answer_exposure_quarantines_one_team_suite(tmp_path, monkeypatch):
    """A synthetic operator report (no model is exposed to answers) blocks each later stage for that team only."""
    from nudge.rsi import contamination
    from nudge.store import database
    root = Path(__file__).resolve().parents[1]
    subprocess.run(["cargo", "build", "--locked", "--bins"], cwd=root, check=True)
    metadata = subprocess.check_output(["cargo", "metadata", "--format-version", "1", "--no-deps"],
                                       cwd=root, text=True)
    (tmp_path / "target").mkdir()
    (tmp_path / "target/release").symlink_to(Path(json.loads(metadata)["target_directory"]) / "debug")
    assets = tmp_path / "assets"
    monkeypatch.setenv("NUDGE_ASSET_HOME", str(assets))
    script = tmp_path / "actor.py"
    script.write_text('''import json, sys
p = json.load(sys.stdin)
if not p["history"]:
    action = {"check": "probe-" + p["strategy"]}
else:
    action = {"decision": "reject" if p["history"][-1]["output"].strip() == "wrong" else "accept"}
print(json.dumps(action))
''')
    client = create_app(tmp_path).test_client()
    cli = Path(sys.executable).parent / "nudge"
    real_run = subprocess.run

    grant(tmp_path, "independent-qa", "example/engineering")
    grant(tmp_path, "other-company-qa", "elsewhere/engineering")

    def report(scope, digest, route="shared-export", reporter="independent-qa"):
        return real_run([str(cli), "strategy-quarantine", scope, digest, "--route", route,
                         "--reporter", reporter], cwd=tmp_path, capture_output=True, text=True)

    teams = {}
    for name in ("backend", "platform", "data", "search"):
        scope = f"example/engineering/{name}"
        repo = assets / f"repositories/{name}/sample"
        repo.mkdir(parents=True)
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
        (repo / "state").write_text("valid")
        subprocess.run(["git", "add", "."], cwd=repo, check=True)
        subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                        "-c", "commit.gpgsign=false", "commit", "-qm", "fixture"], cwd=repo, check=True)
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
        register(tmp_path, dict(team=name, project="sample", company="example", organization="engineering",
                                commit=revision, path=f"repositories/{name}/sample", source="local-test",
                                allowed_paths=["state"], data=["state"]))
        headers = {"Authorization": "Bearer " + grant(tmp_path, f"{name}-reviewer", scope, "reviewer"),
                   "Accept": "application/json"}
        file = tmp_path / "baseline"
        file.write_text("v0")
        parent = initialize(tmp_path, scope, file)["id"]
        case = client.post("/investigations", json={"method": "interview", "target": f"{name}/sample"},
                           headers=headers).json
        teams[name] = dict(scope=scope, repo=repo, revision=revision, headers=headers, parent=parent, case=case)

    # Every team seals the same suite, so the report must be keyed by team as well as by hash.
    shared = teams["backend"]
    settings = dict(max_ms=6000, max_checks=1, repeats=2)
    suite = dict(**settings, cases=[])
    for kind in ("valid", "wrong"):
        probes = {"probe-v0": [sys.executable, "-c", "from pathlib import Path; print(Path('state').read_text())"],
                  "probe-v1": [sys.executable, "-c", f"print({kind!r})"]}
        task = dict(id=f"heldout-{kind}", repo=str(shared["repo"]), revision=shared["revision"], model="fixture",
                    actor=[sys.executable, str(script)], probes=probes, question="check", **{
                        k: settings[k] for k in ("max_ms", "max_checks")})
        (tmp_path / f"heldout-{kind}.json").write_text(json.dumps(task))
        suite["cases"].append(dict(manifest=f"heldout-{kind}.json", expected="accept" if kind == "valid" else "reject"))
    suite_file = tmp_path / "suite.json"
    suite_file.write_text(json.dumps(suite))

    def propose(team, instructions):
        return client.post(team["case"]["url"] + "/strategy-proposals", headers=team["headers"], json=dict(
            source_note=team["evidence"], instructions=instructions, expected_check="probe-v1",
            expected_change="Inspect the new invariant", counterexample="Normal replacement"))

    def review(team, candidate, decision):
        return client.post(f"{team['case']['url']}/strategies/{candidate}/review", headers=team["headers"],
                           json=dict(decision=decision, reason="recorded by the team reviewer"))

    digests = set()
    for name, team in teams.items():
        digests.add(seal(tmp_path, team["parent"], suite_file))
        dev = tmp_path / f"development-{name}.json"
        dev.write_text(json.dumps(dict(task, id=f"development-{name}", repo=str(team["repo"]),
                                       revision=team["revision"], question="development only",
                                       probes=dict(probes, **{"probe-v1": [sys.executable, "-c", "print('dev')"]}))))
        team["evidence"] = baseline(tmp_path, team["case"]["id"], dev, "reject")["note_id"]
        proposal = propose(team, "v1")
        assert proposal.status_code == 201
        team["candidate"] = proposal.json["id"]
    (digest,) = digests
    backend, platform, data, search = (teams[name] for name in ("backend", "platform", "data", "search"))
    waiting = propose(backend, "v1 with a second wording")
    assert waiting.status_code == 201

    # Refused reports leave nothing behind: unknown hash or team, free text instead of a route code
    # (in any language), and reporters who are not invited accounts covering this team.
    answer = "heldout-wrong 의 정답은 기각"
    for refused in (report(backend["scope"], "f" * 64), report("example/engineering/unknown", digest),
                    report(backend["scope"], digest, answer), report(backend["scope"], digest, "Shared-Export"),
                    report(backend["scope"], digest, reporter=answer),
                    report(backend["scope"], digest, reporter="other-company-qa"),
                    report(backend["scope"], digest, reporter="platform-reviewer")):
        assert refused.returncode != 0 and refused.stdout == ""
    from nudge.rsi import quarantine
    with pytest.raises(ValueError, match="노출 경로"):
        quarantine(tmp_path, backend["scope"], digest, answer, "independent-qa")
    with database(tmp_path) as db, pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO strategy_contaminations(scope,suite_digest,route,reporter) VALUES (?,?,?,?)",
                   (backend["scope"], digest, answer, "independent-qa"))
    with database(tmp_path) as db:
        assert db.execute("SELECT COUNT(*) FROM strategy_contaminations").fetchone()[0] == 0

    # Running: the report lands while backend's comparison is between runs.
    runs = []

    def run_with_report(argv, *args, **kwargs):
        if Path(argv[0]).name == "nudge-rsi-run":
            runs.append(argv)
            if len(runs) == 2:
                filed = report(backend["scope"], digest)
                assert filed.returncode == 0
                backend["report"] = json.loads(filed.stdout)
        return real_run(argv, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(subprocess, "run", run_with_report)
        stopped = compare(tmp_path, backend["candidate"], suite_file)
    assert stopped["recommendation"] == "stop"
    assert len(runs) == 2, "no run starts after the report"
    folder = Path(stopped["report"]).parent
    assert not list(folder.glob("*-candidate.json")) and not list(folder.glob("*-parent.json"))
    filed = backend["report"]
    assert filed["candidates"] == [backend["candidate"], waiting.json["id"]]
    assert filed["active_strategy"] == backend["parent"] and filed["active_lineage_from_suite"] == []
    proposals = client.get(backend["case"]["url"], headers=backend["headers"]).json["strategy_proposals"]
    evaluation = proposals[0]["evaluations"][0]
    assert evaluation["recommendation"] == "stop"
    assert evaluation["summary"]["reason"] == "leaked_answers"
    assert evaluation["summary"]["contamination"] == filed["report"]
    assert "cases" not in evaluation["summary"], "verdicts gathered before the stop are not scored"
    assert all(p["contamination"]["id"] == filed["report"] for p in proposals)
    download = client.get(evaluation["report"], headers={"Authorization": backend["headers"]["Authorization"]})
    assert download.status_code == 200 and download.data == Path(stopped["report"]).read_bytes()
    page = html.unescape(download.get_data(as_text=True))
    assert "leaked_answers" in page and f"오염 신고 #{filed['report']}" in page
    assert "노출 경로 shared-export" in page

    # Only the hash, team, reason, reporter and time are stored.
    with database(tmp_path) as db:
        rows = [dict(r) for r in db.execute("SELECT * FROM strategy_contaminations")]
    assert [set(r) for r in rows] == [{"id", "scope", "suite_digest", "route", "reporter", "created"}]
    assert (rows[0]["scope"], rows[0]["suite_digest"], rows[0]["route"], rows[0]["reporter"]) == (
        backend["scope"], digest, "shared-export", "independent-qa")
    again = json.loads(report(backend["scope"], digest, "access-log").stdout)
    assert (again["report"], again["route"]) == (filed["report"], "shared-export"), "the first report stands"

    # Backend is blocked at each later stage: new candidate, new comparison, re-sealing.
    assert propose(backend, "v1 written after the exposure").status_code == 409
    with pytest.raises(ValueError, match="오염"):
        compare(tmp_path, waiting.json["id"], suite_file)
    with pytest.raises(ValueError, match="오염"):
        seal(tmp_path, backend["parent"], suite_file)
    with pytest.raises(ValueError, match="오염"):
        reserve(tmp_path, backend["scope"], suite_file)
    with database(tmp_path) as db:
        assert db.execute("SELECT COUNT(*) FROM strategy_evaluations e JOIN strategies s ON s.id=e.candidate "
                          "WHERE s.scope=?", (backend["scope"],)).fetchone()[0] == 1

    # Platform sealed the same hash and is untouched until its own report: it compares to a reviewable result.
    with database(tmp_path) as db:
        assert contamination(db, platform["scope"], digest) is None
    assert propose(platform, "v1 from platform's own evidence").status_code == 201
    reviewed = compare(tmp_path, platform["candidate"], suite_file)
    assert reviewed["recommendation"] == "review"
    assert client.get(platform["case"]["url"], headers=platform["headers"]).json[
        "strategy_proposals"][0]["contamination"] is None
    # Before promotion: a report after the comparison but before the review blocks approval, not rejection.
    assert json.loads(report(platform["scope"], digest).stdout)["active_lineage_from_suite"] == []
    assert review(platform, platform["candidate"], "approve").status_code == 409
    with database(tmp_path) as db:
        assert db.execute("SELECT strategy_id FROM active_strategies WHERE scope=?",
                          (platform["scope"],)).fetchone()[0] == platform["parent"]
    assert review(platform, platform["candidate"], "reject").status_code == 200

    # After promotion: the report names the promoted strategy and changes nothing until a reviewer rolls back.
    assert compare(tmp_path, data["candidate"], suite_file)["recommendation"] == "review"
    assert review(data, data["candidate"], "approve").json["active"] == data["candidate"]
    late = json.loads(report(data["scope"], digest).stdout)
    assert late["active_strategy"] == data["candidate"]
    assert late["active_lineage_from_suite"] == [data["candidate"]]
    assert "복구" in late["next_step"]
    started = client.post("/investigations", json={"method": "interview", "target": "data/sample"},
                          headers=data["headers"]).json
    assert started["strategy"]["id"] == data["candidate"], "no automatic rollback"
    assert review(data, data["candidate"], "rollback").json["active"] == data["parent"]
    assert client.get(started["url"], headers=data["headers"]).json["strategy"]["id"] == data["candidate"]

    # Between the last run and saving the score: every run finished and the reviewable report was
    # already written, yet the stored result and the HTML both end as the same stop.
    exports = []

    def report_before_saving(argv, *args, **kwargs):
        if Path(argv[0]).name == "nudge-report":
            exports.append(argv)
            if len(exports) == 1:
                assert report(search["scope"], digest, "candidate-session").returncode == 0
        return real_run(argv, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(subprocess, "run", report_before_saving)
        late_stop = compare(tmp_path, search["candidate"], suite_file)
    folder = Path(late_stop["report"]).parent
    assert len(list(folder.glob("*-candidate.json"))) == 4, "all paired runs had completed"
    assert len(exports) == 2, "the scored report was rendered first, then discarded for the stop report"
    assert sorted(f.name for f in folder.glob("*.html")) == ["report.html"]
    assert late_stop["recommendation"] == "stop"
    stored = client.get(search["case"]["url"], headers=search["headers"]).json["strategy_proposals"][0]["evaluations"]
    assert [(e["id"], e["recommendation"], e["summary"]["reason"]) for e in stored] == [
        (late_stop["evaluation"], "stop", "leaked_answers")]
    assert "cases" not in stored[0]["summary"] and "recovered_regressions" not in stored[0]["summary"]
    download = client.get(stored[0]["report"], headers={"Authorization": search["headers"]["Authorization"]})
    assert download.data == Path(late_stop["report"]).read_bytes()
    page = html.unescape(download.get_data(as_text=True))
    assert f"조사 전략 평가 {late_stop['evaluation']} · stop" in page
    assert "leaked_answers" in page and "노출 경로 candidate-session" in page
    assert "· review" not in page and "전략 계보" not in page
    assert review(search, search["candidate"], "approve").status_code == 409


def test_efficiency_only_result_is_readable_in_the_rendered_report(tmp_path):
    root = Path(__file__).resolve().parents[1]
    subprocess.run(["cargo", "build", "--locked", "--bin", "nudge-report"], cwd=root, check=True)
    metadata = subprocess.check_output(["cargo", "metadata", "--format-version", "1", "--no-deps"],
                                       cwd=root, text=True)
    binaries = Path(json.loads(metadata)["target_directory"]) / "debug"
    # The values the scorer's own unit test returns for identical verdicts with fewer candidate checks.
    summary = {"recommendation": "hold", "efficiency_only": True, "completed_paired_check_totals": [8, 4]}
    export_report(binaries, tmp_path, {"title": "조사 전략 평가 · hold", "assets": ["candidate #2"],
                                       "findings": [efficiency_finding(summary)]})
    page = html.unescape((tmp_path / "report.html").read_text())
    assert "검사 수 비교 · 효율 개선만 확인 (승격 보류)" in page
    assert "부모 8회 · 후보 4회" in page
    assert "판정이 동일 · 후보가 검사를 4회 덜 사용" in page
    assert "효율 개선으로만 기록 · 승격 보류" in page
    plain = efficiency_finding(dict(summary, efficiency_only=False, recommendation="review"))
    assert "권고 review" in plain["observation"] and "승격 보류" not in plain["evidence"]
