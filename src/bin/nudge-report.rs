//! Turn a host agent's observations into one portable, offline HTML file.
use serde::Deserialize;
use std::{
    env,
    error::Error,
    fs,
    io::{self, Read, Write},
    path::Path,
};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Report {
    language: Option<String>,
    title: String,
    criterion: Option<String>,
    assets: Vec<String>,
    findings: Vec<Finding>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Finding {
    observation: String,
    evidence: String,
    next_step: String,
    verification: Option<String>,
    reproduce: Option<String>,
}

fn escape(text: &str) -> String {
    text.replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
        .replace('"', "&quot;")
        .replace('\'', "&#39;")
}

fn render(report: Report) -> Result<String, &'static str> {
    if report.title.trim().is_empty()
        || report.assets.is_empty()
        || report.findings.is_empty()
        || report.assets.iter().any(|a| a.trim().is_empty())
    {
        return Err("제목, 선택한 자산, 조사 결과를 입력하세요.");
    }
    let (lang, assets, findings, evidence, verification, next_step, unverified) =
        match report.language.as_deref().unwrap_or("ko") {
            "en" => (
                "en",
                "Reviewed assets",
                "Findings",
                "Evidence",
                "Verification",
                "Next step",
                "Unverified",
            ),
            "ko" => (
                "ko",
                "조사한 자산",
                "조사 결과",
                "근거",
                "검증 결과",
                "다음 행동",
                "미검증",
            ),
            _ => return Err("Supported report languages: ko, en"),
        };
    let title = escape(&report.title);
    let mut html = format!(
        r#"<!doctype html>
<html lang="{lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>{title} · Nudge</title><style>
{css}
</style></head><body><header><div class="wrap"><div class="mast"><b>Nudge</b><span>{findings}</span></div><h1>{title}</h1></div></header><main>"#,
        css = include_str!("report.css")
    );
    if let Some(criterion) = report.criterion.filter(|value| !value.trim().is_empty()) {
        let label = if lang == "ko" {
            "판단 기준"
        } else {
            "Decision criterion"
        };
        html.push_str(&format!(
            "<section><h2>{label}</h2><p>{}</p></section>",
            escape(&criterion)
        ));
    }
    let reproduce_label = if lang == "ko" {
        "재현 명령"
    } else {
        "Reproduce"
    };
    for (index, f) in report.findings.into_iter().enumerate() {
        let number = index + 1;
        if [&f.observation, &f.evidence, &f.next_step]
            .iter()
            .any(|v| v.trim().is_empty())
        {
            return Err("각 결과에는 관찰한 사실, 근거, 다음 행동이 필요합니다.");
        }
        let verified = f
            .verification
            .as_deref()
            .filter(|v| !v.trim().is_empty())
            .unwrap_or(unverified);
        html.push_str(&format!(
            r##"<article id="finding-{number}"><h2 class="observation"><a href="#finding-{number}">{}</a></h2><dl><div><dt>{evidence}</dt><dd>{}</dd></div><div class="action"><dt>{next_step}</dt><dd>{}</dd></div></dl><details open><summary>{verification}</summary><p>{}</p></details>"##,
            escape(&f.observation), escape(&f.evidence), escape(&f.next_step), escape(verified)
        ));
        if let Some(command) = f.reproduce.filter(|c| !c.trim().is_empty()) {
            html.push_str(&format!(
                "<details><summary>{reproduce_label}</summary><pre><code>{}</code></pre></details>",
                escape(&command)
            ));
        }
        html.push_str("</article>");
    }
    html.push_str(&format!("<aside><h2>{assets}</h2><ul>"));
    for asset in report.assets {
        html.push_str(&format!("<li>{}</li>", escape(&asset)));
    }
    html.push_str("</ul></aside></main></body></html>\n");
    Ok(html)
}

const HELP: &str = r#"Usage: nudge-report OUTPUT.html < report.json

Read one JSON report from stdin and write a new offline HTML file.
Existing reports are preserved. Try this in an empty directory:

nudge-report review.html <<'JSON'
{"language":"en","title":"First review","assets":["Interview notes"],"findings":[{"observation":"A reviewer requested more context.","evidence":"Interview notes, item 1","next_step":"Ask which detail would help."}]}
JSON"#;

fn run() -> Result<(), Box<dyn Error>> {
    let args: Vec<_> = env::args_os().skip(1).collect();
    if args.len() == 1 && (args[0] == "--help" || args[0] == "-h") {
        println!("{HELP}");
        return Ok(());
    }
    if args.len() != 1 {
        return Err("사용법: nudge-report 결과.html < 조사결과.json".into());
    }
    let path = Path::new(&args[0]);
    if path.extension().and_then(|x| x.to_str()) != Some("html") {
        return Err("출력 파일 확장자는 .html이어야 합니다.".into());
    }
    let mut input = String::new();
    io::stdin().read_to_string(&mut input)?;
    let html = render(serde_json::from_str(&input)?)?;
    let mut tmp = tempfile::NamedTempFile::new_in(
        path.parent()
            .filter(|p| !p.as_os_str().is_empty())
            .unwrap_or(Path::new(".")),
    )?;
    tmp.write_all(html.as_bytes())?;
    tmp.persist_noclobber(path)?;
    println!("{}", fs::canonicalize(path)?.display());
    Ok(())
}
fn main() {
    if let Err(error) = run() {
        eprintln!("{error}");
        std::process::exit(1)
    }
}
