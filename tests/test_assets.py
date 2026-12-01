"""Register a company checkout that lives outside the product workspace."""

import json
import subprocess
from pathlib import Path

from nudge.targets import load_target


def test_external_project(tmp_path, monkeypatch):
    assets = tmp_path / "assets"
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    repo = assets / "repositories/backend/search"
    repo.mkdir(parents=True)
    monkeypatch.setenv("NUDGE_ASSET_HOME", str(assets))

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()

    git("init", "-q")
    git("remote", "add", "origin", "https://example.org/search.git")
    (repo / "search.txt").write_text("search")
    (repo / "other.txt").write_text("other")
    git("add", ".")
    git("-c", "user.name=Test", "-c", "user.email=test@example.org",
        "-c", "commit.gpgsign=false", "commit", "-qm", "initial")
    manifest = assets / "project.toml"
    manifest.write_text(f'''company = "acme"
organization = "engineering"
team = "backend"
project = "search"
source = "https://example.org/search.git"
commit = "{git("rev-parse", "HEAD")}"
path = "repositories/backend/search"
allowed_paths = ["search.txt"]
data = ["search.txt"]
replay = ["true"]
check = ["true"]
''')
    target = load_target(workspace, manifest)
    cargo = Path(__file__).resolve().parents[1] / "Cargo.toml"
    command = ["cargo", "run", "--locked", "--quiet", "--manifest-path", str(cargo),
               "--bin", "nudge-engine"]
    job = dict(target=target, action="inventory", asset_home=str(assets))
    output = subprocess.check_output(command, input=json.dumps(job), cwd=workspace, text=True)
    assert [item["path"] for item in json.loads(output)["assets"]] == ["search.txt"]
