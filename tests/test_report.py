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


def test_free_text_verification_is_preserved_per_finding(tmp_path):
    root = Path(__file__).resolve().parents[1]
    output = tmp_path / "interview.html"
    finding = {"observation": "Interview", "evidence": "Someone recalled a delay.",
               "next_step": "Collect a trace."}
    report = {"language": "en", "title": "Follow-up", "assets": ["interview"],
              "findings": [finding, dict(finding, verification="  "),
                           dict(finding, verification="Replay inconclusive: A < B", reproduce="compare <old> & new")]}
    subprocess.run(["cargo", "run", "--quiet", "--locked", "--bin", "nudge-report",
                    "--", str(output)], input=json.dumps(report), text=True, check=True, cwd=root)
    html = output.read_text()
    assert html.count("<p>Unverified</p>") == 2
    assert "<p>Replay inconclusive: A &lt; B</p>" in html
    assert "<table" not in html and "Copy Markdown" not in html
    assert html.count('<summary>Reproduce</summary>') == 1
    assert '<code>compare &lt;old&gt; &amp; new</code>' in html
    for n in range(1, 4):
        assert html.count(f'id="finding-{n}"') == html.count(f'href="#finding-{n}"') == 1


def test_interview_report_without_files_or_project_type(tmp_path):
    output = tmp_path / "workshop.html"
    payload = {
        "title": "다음 워크숍의 안내 순서를 바꿀까?",
        "criterion": "참가자가 <도움 없이> 첫 단계에 도달한다.",
        "assets": ["진행자 인터뷰, 12월 1일"],
        "findings": [{"observation": "진행자는 첫 단계에서 질문이 반복됐다고 회상했다.",
                      "evidence": "진행자 진술", "next_step": "다음 회차에 첫 질문의 위치를 기록한다."}],
    }
    subprocess.run(["cargo", "run", "--quiet", "--locked", "--bin", "nudge-report",
                    "--", str(output)], input=json.dumps(payload), text=True, check=True)
    html = output.read_text()
    assert "판단 기준" in html and "&lt;도움 없이&gt;" in html
    assert "진행자 인터뷰" in html and "미검증" in html


def test_report_help_example(tmp_path):
    root = Path(__file__).resolve().parents[1]
    cli = ["cargo", "run", "--quiet", "--locked", "--manifest-path", str(root / "Cargo.toml"),
           "--bin", "nudge-report", "--"]
    help_text = subprocess.check_output([*cli, "--help"], cwd=tmp_path, text=True)
    assert subprocess.check_output([*cli, "-h"], cwd=tmp_path, text=True) == help_text
    assert not list(tmp_path.iterdir())
    payload = help_text.split("<<'JSON'\n", 1)[1].split("\nJSON", 1)[0]
    subprocess.run([*cli, "review.html"], input=payload, text=True, cwd=tmp_path, check=True)
    assert json.loads(payload)["title"] in (tmp_path / "review.html").read_text()
