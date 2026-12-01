import os
import re
import subprocess
import tomllib
from pathlib import Path


def asset_home(root):
    return Path(os.environ.get("NUDGE_ASSET_HOME", root / ".nudge/assets")).resolve()


def git(repo, *args):
    result = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True
    )
    if result.returncode:
        raise ValueError(result.stderr.strip() or "Git 기준 버전을 확인할 수 없습니다.")
    return result.stdout.strip()


def load_target(root, manifest):
    with manifest.open("rb") as stream:
        target = tomllib.load(stream)

    for field in ("company", "organization", "team", "project"):
        if not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", str(target.get(field, ""))):
            raise ValueError(f"{field}: 영문 소문자, 숫자를 사용한 이름이 필요합니다.")
        if not isinstance(target[field], str):
            raise ValueError(f"{field}: 문자열이 필요합니다.")

    path = Path("repositories", target["team"], target["project"])
    legacy = Path("mock", target["team"], target["project"])
    if target.get("path") == legacy.as_posix():
        path = legacy
    repo = asset_home(root) / path
    if target.get("path") != path.as_posix() or repo.resolve() != repo:
        raise ValueError(f"path: {path} 안의 독립 저장소가 필요합니다.")
    if (
        not repo.is_dir()
        or Path(git(repo, "rev-parse", "--show-toplevel")).resolve() != repo
    ):
        raise ValueError(f"{path}: Git 저장소를 준비하세요.")
    if target.get("source") != git(repo, "remote", "get-url", "origin"):
        raise ValueError("source: origin URL과 일치해야 합니다.")
    commit = target.get("commit")
    if not isinstance(commit, str) or not re.fullmatch(
        r"[a-f0-9]{40}|[a-f0-9]{64}", commit
    ):
        raise ValueError("commit: 전체 Git 커밋 해시가 필요합니다.")
    if git(repo, "cat-file", "-t", commit) != "commit":
        raise ValueError("commit: 커밋 객체가 필요합니다.")

    for field in ("allowed_paths", "data", "replay", "check"):
        values = target.get(field)
        if (
            not isinstance(values, list)
            or not values
            or not all(isinstance(value, str) and value.strip() for value in values)
        ):
            raise ValueError(f"{field}: 비어 있지 않은 문자열 목록이 필요합니다.")
    for item in target["allowed_paths"] + target["data"]:
        relative = Path(item)
        if (
            relative.is_absolute()
            or relative.as_posix() != item
            or not relative.parts
            or ".." in relative.parts
        ):
            raise ValueError(f"대상 내부의 상대 경로가 필요합니다: {item}")
        entry = git(repo, "--literal-pathspecs", "ls-tree", commit, "--", item)
        if entry.partition(" ")[0] not in {"100644", "100755", "040000"}:
            raise ValueError(
                f"기준 커밋에서 파일 또는 디렉터리를 찾을 수 없습니다: {item}"
            )
    if "python_path" in target:
        folder = target["python_path"]
        if (
            not isinstance(folder, str)
            or Path(folder).is_absolute()
            or ".." in Path(folder).parts
        ):
            raise ValueError("python_path: 대상 내부의 상대 디렉터리가 필요합니다.")
        if git(repo, "cat-file", "-t", f"{commit}:{folder}") != "tree":
            raise ValueError("python_path: 기준 커밋의 디렉터리가 필요합니다.")
    return target
