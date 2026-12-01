import json

import pytest

from nudge.rsi import baseline
from nudge.store import database, register
from nudge.strategies import initialize, pin


@pytest.mark.parametrize("change_repo", [True, False], ids=["other-team", "other-revision"])
def test_development_evidence_must_belong_to_pinned_asset(tmp_path, monkeypatch, change_repo):
    assets = tmp_path / "assets"
    monkeypatch.setenv("NUDGE_ASSET_HOME", str(assets))
    approved = assets / "repositories/backend/api"
    approved.mkdir(parents=True)
    other_team = assets / "repositories/sre/api"
    other_team.mkdir(parents=True)
    manifest = dict(company="example", organization="engineering", team="backend", project="api",
                    path="repositories/backend/api", source="fixture", commit="1" * 40)
    target = register(tmp_path, manifest)
    instructions = tmp_path / "strategy.txt"
    instructions.write_text("Check the expected state.")
    initialize(tmp_path, "example/engineering/backend", instructions)
    with database(tmp_path) as db:
        investigation = db.execute(
            "INSERT INTO investigations(target_id,revision,method,subject,author) VALUES (?,?,?,?,?) "
            "RETURNING id", (target, manifest["commit"], "request", "check state", "tester"),
        ).fetchone()[0]
        pin(db, investigation, manifest)
    task = tmp_path / "task.json"
    task.write_text(json.dumps(dict(id="development", repo=str(other_team if change_repo else approved),
                                    revision=manifest["commit"] if change_repo else "2" * 40)))
    with pytest.raises(ValueError, match="저장소·커밋"):
        baseline(tmp_path, investigation, task, "reject")
    with database(tmp_path) as db:
        assert db.execute("SELECT count(*) FROM strategy_development_runs").fetchone()[0] == 0
