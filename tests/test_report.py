"""Exercise the public report CLI without downloading any project fixtures."""

import json
from pathlib import Path
import subprocess


def test_html_report(tmp_path):
    root = Path(__file__).resolve().parents[1]
    output = tmp_path / "review.html"
    command = ["cargo", "run", "--quiet", "--locked", "--bin", "nudge-report", "--", str(output)]
    report = {"title": "조사", "assets": ["src/search"], "findings": [
        {"observation": "<sample>", "evidence": "측정 기록", "next_step": "재측정"}
    ]}
    payload = json.dumps(report)
    subprocess.run(command, input=payload, text=True, check=True, cwd=root)
    html = output.read_text()
    assert all(text in html for text in ("src/search", "&lt;sample&gt;", "측정 기록", "미검증", "재측정"))
    assert subprocess.run(command, input=payload, text=True, cwd=root).returncode != 0
    assert output.read_text() == html
