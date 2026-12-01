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
    title: String,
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
    let title = escape(&report.title);
    let mut html = format!(
        r#"<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>{title} · Nudge</title><style>
*{{box-sizing:border-box}}body{{margin:0 auto;padding:40px 22px 64px;max-width:820px;background:#fafbf8;color:#21382e;font:16px/1.65 system-ui,sans-serif;overflow-wrap:anywhere}}
header{{border-bottom:2px solid #276448;padding-bottom:16px}}h1{{font-size:clamp(28px,5vw,44px);line-height:1.2}}h2{{margin-top:2em}}article{{border-top:1px solid #bacabc;padding:12px 0;break-inside:avoid}}dt{{font-weight:650;margin-top:.8em}}dd{{margin:0;white-space:pre-wrap}}@media print{{body{{max-width:none;background:white;padding:0}}}}
</style></head><body><header><b>Nudge</b><h1>{title}</h1></header><main><h2>조사한 자산</h2><ul>"#
    );
    for asset in report.assets {
        html.push_str(&format!("<li>{}</li>", escape(&asset)));
    }
    html.push_str("</ul><h2>조사 결과</h2>");
    for f in report.findings {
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
            .unwrap_or("미검증");
        html.push_str(&format!("<article><h3>{}</h3><dl><dt>근거</dt><dd>{}</dd><dt>검증 결과</dt><dd>{}</dd><dt>다음 행동</dt><dd>{}</dd></dl></article>",
            escape(&f.observation),escape(&f.evidence),escape(verified),escape(&f.next_step)));
    }
    html.push_str("</main></body></html>\n");
    Ok(html)
}

fn run() -> Result<(), Box<dyn Error>> {
    let args: Vec<_> = env::args_os().skip(1).collect();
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
