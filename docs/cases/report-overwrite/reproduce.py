"""Run the shipped report CLI and a one-line candidate in separate checkouts."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[3]
REVISION = "dc5b79ddf5d8b71325dd24c65ab54959fcb4fc59"
SOURCE = Path("src/bin/nudge-report.rs")


def run_case(checkout, label, folder, env):
    subprocess.run(["cargo", "build", "--locked", "--quiet", "--bin", "nudge-report"],
                   cwd=checkout, env=env, check=True)
    binary = Path(env["CARGO_TARGET_DIR"]) / "debug/nudge-report"
    output = folder / f"{label}.html"
    def save(title):
        payload = {"title": title, "assets": ["README.md"], "findings": [
            {"observation": "Two reviews share a filename", "evidence": "review.html",
             "next_step": "Keep the first review"}]}
        return subprocess.run([binary, output], input=json.dumps(payload), text=True,
                              capture_output=True).returncode
    if save("First review") != 0:
        raise RuntimeError(f"{label}: first save failed")
    first = output.read_bytes()
    code = save("Second review")
    kept = output.read_bytes() == first
    return code, kept


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New HTML report path")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        checkout = folder / "src"
        subprocess.run(["git", "clone", "-q", "--no-checkout", str(ROOT), checkout], check=True)
        subprocess.run(["git", "checkout", "-q", "--detach", REVISION], cwd=checkout, check=True)
        env = dict(os.environ, CARGO_TARGET_DIR=str(folder / "build"))
        baseline = run_case(checkout, "baseline", folder, env)
        source = checkout / SOURCE
        original = source.read_text()
        if original.count("persist_noclobber(path)") != 1:
            raise RuntimeError("Pinned source does not contain exactly one candidate edit")
        source.write_text(original.replace("persist_noclobber(path)", "persist(path)"))
        candidate = run_case(checkout, "candidate", folder, env)
        print(f"Baseline  exit={baseline[0]}  original preserved={baseline[1]}")
        print(f"Candidate exit={candidate[0]}  original preserved={candidate[1]}")
        if baseline != (1, True) or candidate != (0, False):
            raise RuntimeError("Unexpected result. Inspect both runs before publishing.")
        report = {"language": "en", "title": "Two reviews. One filename. Which survives?",
                  "assets": [f"nudge @ {REVISION[:7]} · {SOURCE}"],
                  "findings": [{"observation": "Reject the change that erases the first review.",
                    "evidence": f"Shipped CLI · exit {baseline[0]} · Original preserved\nOne-line change · exit {candidate[0]} · Original overwritten",
                    "verification": "Ran both binaries with two distinct investigation titles and the same output filename. Compared the bytes after each save.",
                    "next_step": "Keep persist_noclobber. Give the second report a new filename."}]}
        subprocess.run(["cargo", "run", "--quiet", "--locked", "--bin", "nudge-report",
                        "--", str(args.output.resolve())], cwd=ROOT,
                       input=json.dumps(report), text=True, check=True)

        # Only the published case includes the invitation to try it.
        invitation = Path(__file__).with_name("try-it.html").read_text()
        html = args.output.read_text()
        args.output.write_text(html.replace("</main>", invitation + "</main>"))


if __name__ == "__main__":
    main()
