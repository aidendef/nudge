"""Run the shipped report CLI and a one-line candidate in separate checkouts."""

import argparse
import base64
import hashlib
from html import escape
import json
import os
from pathlib import Path
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[3]
REVISION = "dc5b79ddf5d8b71325dd24c65ab54959fcb4fc59"
SOURCE = Path("src/bin/nudge-report.rs")

# This version contains the replay instructions and the exact measurement procedure.
RECIPE_REVISION = "8a1d6e95c1f30ca4a28846da3ecb5d77f2893ad7"
RECIPE_URL = f"https://github.com/aidendef/nudge/blob/{RECIPE_REVISION}/docs/cases/report-overwrite/README.md"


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
        verdict = "Reject the change that erases the first review."
        rows = [(name, code, "Preserved" if kept else "Overwritten")
                for name, (code, kept) in [("Shipped CLI", baseline), ("One-line change", candidate)]]
        evidence = "\n".join(f"{name} · exit {code} · {state}" for name, code, state in rows)
        markdown = "\n".join([
            f"**{verdict}**", "", "| Second save | Exit code | First report |",
            "| --- | ---: | --- |",
            *(f"| {name} | {code} | {state} |" for name, code, state in rows),
            "", f"[Reproduce this result]({RECIPE_URL})",
        ])
        report = {"language": "en", "title": "Two reviews. One filename. Which survives?",
                  "assets": [f"nudge @ {REVISION[:7]} · {SOURCE}"],
                  "findings": [{"observation": verdict,
                    "evidence": evidence,
                    "verification": "Ran both binaries with two distinct investigation titles and the same output filename. Compared the bytes after each save.",
                    "next_step": "Keep persist_noclobber. Give the second report a new filename."}]}
        if args.output.suffix != ".html":
            parser.error("Choose a new .html output path")
        rendered = folder / "report.html"
        subprocess.run(["cargo", "run", "--quiet", "--locked", "--bin", "nudge-report",
                        "--", str(rendered)], cwd=ROOT,
                       input=json.dumps(report), text=True, stdout=subprocess.DEVNULL, check=True)

        case_dir = Path(__file__).parent
        script = (case_dir / "copy-summary.js").read_text()
        digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
        summary = f'''<section aria-labelledby="pr-heading"><h2 id="pr-heading">PR summary</h2>
<p><label for="pr-markdown">Markdown for a pull request</label></p>
<textarea id="pr-markdown" readonly rows="8" style="width:100%;box-sizing:border-box">{escape(markdown)}</textarea>
<button id="copy-summary" hidden>Copy Markdown</button> <span role="status" id="copy-status"></span></section>'''
        html = rendered.read_text()
        anchor = f"<dd>{escape(evidence)}</dd>"
        if html.count(anchor) != 1:
            raise RuntimeError("Cannot locate the measured evidence in the rendered report")
        html = html.replace(anchor, anchor + f'<dd><a href="{RECIPE_URL}">Reproduce this result</a></dd>')
        html = html.replace("default-src 'none';", f"default-src 'none'; script-src 'sha256-{digest}';")
        invitation = (case_dir / "try-it.html").read_text()
        html = html.replace("</main>", f"{summary}{invitation}</main><script>{script}</script>")
        with args.output.open("x", encoding="utf-8") as output:
            output.write(html)
        print(args.output.resolve())


if __name__ == "__main__":
    main()
