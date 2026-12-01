#!/usr/bin/env python3
"""Prepare a local, commit-pinned snapshot of a public GitHub pull request."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.error import URLError
from urllib.request import Request, urlopen


def github(path):
    request = Request("https://api.github.com/repos/" + path,
                      headers={"User-Agent": "nudge-public-pr", "Accept": "application/vnd.github+json"})
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def prepare(url):
    match = re.fullmatch(r"https://github\.com/([A-Za-z0-9-]+)/([A-Za-z0-9_.-]+)/pull/([1-9][0-9]*)/?", url)
    if not match or match[2] in {".", ".."}:
        raise ValueError("Expected https://github.com/OWNER/REPOSITORY/pull/NUMBER")
    owner, repo, number = match.groups()
    project = f"{owner}/{repo}"
    pr = github(f"{project}/pulls/{number}")
    base, head = pr["base"]["sha"], pr["head"]["sha"]
    merge_base = github(f"{project}/compare/{base}...{head}?per_page=1")["merge_base_commit"]["sha"]
    if not all(re.fullmatch("[0-9a-f]{40}", revision) for revision in (base, head, merge_base)):
        raise ValueError("GitHub returned an invalid revision")
    folder = Path(tempfile.mkdtemp(prefix=f"{owner}-{repo}-pr-{number}-", dir=Path.cwd()))
    try:
        source = folder / "source.git"
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
        git = ["git", "-c", "credential.helper=", "-c", "core.hooksPath=/dev/null", "-C", str(source)]
        subprocess.run(["git", "init", "--quiet", "--bare", source], check=True)
        subprocess.run(git + ["remote", "add", "origin", f"https://github.com/{project}.git"], check=True)
        subprocess.run(git + ["fetch", "--quiet", "--depth=1", "--filter=blob:none", "--no-tags",
                              "origin", f"{merge_base}:refs/heads/review-base",
                              f"{head}:refs/heads/review-head"], check=True, env=env)
        diff = git + ["diff", "--no-color", "--no-ext-diff", "--no-textconv"]
        for flags, name in [(["--stat"], "files.txt"), ([], "changes.patch")]:
            with (folder / name).open("wb") as output:
                subprocess.run(diff + flags + [merge_base, head, "--"], stdout=output, check=True, env=env)
        snapshot = dict(url=pr["html_url"], title=pr["title"], author=pr["user"]["login"],
                        state=pr["state"], merged=pr["merged"], base=base, merge_base=merge_base, head=head,
                        captured_at=datetime.now(timezone.utc).isoformat())
        (folder / "pr.json").write_text(json.dumps(snapshot, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    except BaseException:
        shutil.rmtree(folder)
        raise
    return folder


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pr_url")
    args = parser.parse_args()
    try:
        print(prepare(args.pr_url))
    except (OSError, ValueError, KeyError, URLError, subprocess.CalledProcessError) as exc:
        sys.exit(f"Unable to prepare pull request: {exc}")
