import importlib.util
import json
from pathlib import Path
import subprocess

import pytest


helper = Path(__file__).resolve().parents[1] / ".agents/skills/nudge/scripts/public_github.py"
spec = importlib.util.spec_from_file_location("public_pr", helper)
public_pr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(public_pr)


def test_snapshot_uses_the_pr_merge_base(tmp_path, monkeypatch):
    source = tmp_path / "upstream"
    source.mkdir()

    def git(*args):
        return subprocess.check_output(["git", "-C", str(source), *args], text=True).strip()

    def commit(filename, content):
        (source / filename).write_text(content)
        git("add", filename)
        git("-c", "user.name=Nudge", "-c", "user.email=test@example.org",
            "-c", "commit.gpgsign=false", "commit", "-qm", "change")
        return git("rev-parse", "HEAD")

    git("init", "-q")
    ancestor = commit("feature", "before\n")
    base = commit("other", "unrelated base change\n")
    git("checkout", "-q", "-b", "topic", ancestor)
    head = commit("feature", "after\n")
    url = "https://github.com/example/project/pull/42"
    responses = {
        "example/project/pulls/42": dict(html_url=url, title="Change feature", user={"login": "author"},
                                         state="open", merged=False, base={"sha": base}, head={"sha": head}),
        f"example/project/compare/{base}...{head}?per_page=1": {"merge_base_commit": {"sha": ancestor}},
    }
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(public_pr, "github", responses.__getitem__)
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", f"url.{source.as_uri()}.insteadOf")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "https://github.com/example/project.git")
    folder = public_pr.prepare(url)
    snapshot = json.loads((folder / "pr.json").read_text())
    assert (snapshot["base"], snapshot["merge_base"], snapshot["head"]) == (base, ancestor, head)
    patch = (folder / "changes.patch").read_text()
    assert "-before\n+after" in patch and "other" not in patch

    repo_url = "https://github.com/example/project"
    responses.update({"example/project": {"html_url": repo_url, "default_branch": "main"},
                      "example/project/commits/main": {"sha": base}})
    repo_folder = public_pr.prepare(repo_url)
    assert json.loads((repo_folder / "repo.json").read_text())["head"] == base
    assert (repo_folder / "source/other").read_text() == "unrelated base change\n"
    assert subprocess.check_output(["git", "-C", repo_folder / "source", "rev-parse", "HEAD"],
                                   text=True).strip() == base


@pytest.mark.parametrize("url", ["https://example.org/a/b/pull/2", "https://github.com/a/../pull/1",
                                  "https://github.com/a/b/issues/1"])
def test_rejects_non_pr_urls(url):
    with pytest.raises(ValueError):
        public_pr.prepare(url)
