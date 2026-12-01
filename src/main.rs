//! Inventory permitted files in a registered Git revision.
use serde_json::{json, Value};
use std::{
    error::Error,
    io::{self, Read},
    path::Path,
    process::{Command, Output},
};

type Result<T> = std::result::Result<T, Box<dyn Error>>;

fn string<'a>(v: &'a Value, key: &str) -> Result<&'a str> {
    v[key]
        .as_str()
        .ok_or_else(|| format!("Missing {key}").into())
}
fn checked(command: &mut Command) -> Result<Output> {
    let out = command.output()?;
    if !out.status.success() {
        return Err(String::from_utf8_lossy(&out.stderr).into_owned().into());
    }
    Ok(out)
}
fn run() -> Result<Value> {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input)?;
    let job: Value = serde_json::from_str(&input)?;
    let target = &job["target"];
    let allowed = target["allowed_paths"]
        .as_array()
        .ok_or("missing allowed paths")?;
    let commit = string(target, "commit")?;
    let assets = Path::new(string(&job, "asset_home")?).canonicalize()?;
    let path = Path::new(string(target, "path")?);
    let repo = assets.join(path).canonicalize()?;
    if !(path.starts_with("mock") || path.starts_with("repositories")) || repo != assets.join(path)
    {
        return Err("unexpected project path".into());
    }
    if job["action"] == "inventory" {
        let data = target["data"].as_array().ok_or("missing data paths")?;
        let mut cmd = Command::new("git");
        cmd.current_dir(&repo)
            .args(["--literal-pathspecs", "ls-tree", "-rlz", commit, "--"]);
        for path in allowed.iter().chain(data) {
            cmd.arg(path.as_str().ok_or("invalid path")?);
        }
        let tree = checked(&mut cmd)?;
        let mut entries = Vec::new();
        let mut total = 0;
        for record in tree.stdout.split(|c| *c == 0).filter(|r| !r.is_empty()) {
            let record = std::str::from_utf8(record)?;
            let (meta, path) = record.split_once('\t').ok_or("invalid tree record")?;
            let mut fields = meta.split_whitespace();
            let mode = fields.next();
            if !matches!(mode, Some("100644" | "100755")) {
                continue;
            }
            if fields.next() != Some("blob") {
                continue;
            }
            let hash = fields.next().ok_or("missing blob id")?;
            let bytes = fields.next().ok_or("missing blob size")?.parse::<u64>()?;
            let name = path.split('/').next_back().unwrap_or(path);
            if name == ".env"
                || name.starts_with(".env.")
                || name.contains(".tfstate")
                || name.ends_with(".pem")
                || name.ends_with(".key")
            {
                continue;
            }
            total += 1;
            if entries.len() < 200 {
                entries.push(json!({"path":path,"blob":hash,"bytes":bytes}));
            }
        }
        return Ok(json!({"assets":entries,"total":total,"revision":commit}));
    }
    if job["action"] == "analyze" {
        return Ok(json!({"reason":"등록된 관측기가 없습니다. 필요한 요청 표본을 수집하세요."}));
    }
    Err("실험을 재현하려면 해당 관측기를 설치하세요.".into())
}
fn main() {
    match run() {
        Ok(output) => println!("{output}"),
        Err(error) => {
            eprintln!("{error}");
            std::process::exit(1);
        }
    }
}
