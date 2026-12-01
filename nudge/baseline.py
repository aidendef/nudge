import os
import subprocess
import sys
from tempfile import TemporaryDirectory
from pathlib import Path

from .store import database, register
from .targets import asset_home, load_target


def baseline(root, manifest):
    target = load_target(root, manifest)
    identifier = register(root, target)
    revision = target["commit"]
    with TemporaryDirectory(prefix="nudge-") as folder:
        subprocess.run(
            [
                "git",
                "clone",
                "--quiet",
                "--no-checkout",
                "--",
                str(asset_home(root) / target["path"]),
                folder,
            ],
            check=True,
        )
        subprocess.run(
            ["git", "-C", folder, "checkout", "--quiet", "--detach", revision],
            check=True,
        )
        env = os.environ.copy()
        if "python_path" in target:
            env["PYTHONPATH"] = str(Path(folder) / target["python_path"])
        for key, title in [("replay", "고정 요청 재생"), ("check", "기존 테스트")]:
            command = list(target[key])
            if command[0] == "python":
                command[0] = sys.executable
            elif command[0] == "promtool":
                command[0] = str(root / ".nudge/bin/promtool")
            try:
                result = subprocess.run(
                    command,
                    cwd=folder,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=120,
                )
                passed = result.returncode == 0
                lines = (result.stdout + result.stderr).strip().splitlines()
                summary = lines[-1][:240] if lines else f"exit {result.returncode}"
            except (OSError, subprocess.TimeoutExpired) as error:
                passed, summary = False, str(error)
            state = "통과" if passed else "실패"
            with database(root) as db:
                db.execute(
                    "INSERT INTO activity(target_id,revision,title,detail) VALUES (?,?,?,?)",
                    (identifier, revision, f"{title} {state}", summary),
                )
            print(title, state, summary)
            if not passed:
                raise ValueError("기준 실행 실패")
