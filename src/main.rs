//! Execute reviewed pilot experiments in disposable checkouts.
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    env,
    error::Error,
    fs,
    io::{self, Read},
    path::{Path, PathBuf},
    process::{Command, Output},
};
use tempfile::tempdir;

type Result<T> = std::result::Result<T, Box<dyn Error>>;
const BLOG: &str = "examples/tutorial/flaskr/blog.py";
const RULE: &str = "config/testdata/first.rules";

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
fn git(dir: &Path, args: &[&str]) -> Result<String> {
    Ok(String::from_utf8(
        checked(Command::new("git").current_dir(dir).args(args))?.stdout,
    )?)
}
fn observe(folder: &Path, probe: &Path, python: &str, promtool: &Path, sre: bool) -> Result<Value> {
    if !sre {
        let out = checked(Command::new(python).arg(probe).current_dir(folder))?;
        return Ok(serde_json::from_slice(&out.stdout)?);
    }
    let suite = folder.join("nudge-series.yml");
    fs::copy(probe, &suite)?;
    let out = Command::new(promtool)
        .current_dir(folder)
        .args(["test", "rules", "nudge-series.yml"])
        .output()?;
    let details = format!(
        "{}{}",
        String::from_utf8_lossy(&out.stdout),
        String::from_utf8_lossy(&out.stderr)
    );
    if !out.status.success() && !details.contains("exp:") {
        return Err(details.into());
    }
    Ok(json!({"alerts_match":out.status.success(),"details":details,"checks":3}))
}
fn sample_bounds(v: &Value) -> Result<(u64, u64)> {
    let samples = v["samples"].as_array().ok_or("missing samples")?;
    if samples.len() != 5 {
        return Err("five measurements required".into());
    }
    let values = samples
        .iter()
        .map(|x| x.as_u64().ok_or("invalid sample"))
        .collect::<std::result::Result<Vec<_>, _>>()?;
    Ok((*values.iter().min().unwrap(), *values.iter().max().unwrap()))
}
fn run() -> Result<Value> {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input)?;
    let job: Value = serde_json::from_str(&input)?;
    let root = env::current_dir()?;
    let target = &job["target"];
    let allowed = target["allowed_paths"]
        .as_array()
        .ok_or("missing allowed paths")?;
    let commit = string(target, "commit")?;
    let python = string(&job, "python")?;
    let tmp = tempdir()?;
    let folder = tmp.path();
    let repo = root.join(string(target, "path")?).canonicalize()?;
    if !repo.starts_with(root.join("mock").canonicalize()?) {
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
    let sre = allowed.contains(&json!(RULE));
    let file = if sre { RULE } else { BLOG };
    if !allowed.contains(&json!(file)) {
        return Ok(
            json!({"reason":"등록된 관측기로 판단할 수 없습니다. 필요한 요청 표본을 수집하세요."}),
        );
    }
    checked(
        Command::new("git")
            .args(["clone", "--quiet", "--no-checkout", "--"])
            .arg(repo)
            .arg(folder),
    )?;
    git(folder, &["checkout", "--quiet", "--detach", commit])?;
    let probe = root
        .join("targets")
        .join(string(target, "team")?)
        .join(string(target, "project")?)
        .join(if sre { "series.yml" } else { "observe.py" });
    let hash = format!("{:x}", Sha256::digest(fs::read(&probe)?));
    let promtool = root.join(".nudge/bin/promtool");
    if job["action"] == "analyze" {
        let before = observe(folder, &probe, python, &promtool, sre)?;
        let source = fs::read_to_string(folder.join(file))?;
        let (old, new, reason, criterion) = if sre {
            if before["alerts_match"] != false {
                return Ok(
                    json!({"baseline":before,"reason":"현재 규칙이 시계열 검사를 통과해 변경 근거가 없습니다."}),
                );
            }
            ("for: 1m","for: 2m","짧은 장애에서도 경보가 발생했습니다. 2분 지속 조건을 시험합니다.".to_string(),"일시 장애 오경보 0건, 지속 장애 7분 시점 발생, 9분 복구 시점 해제, 기존 규칙 검사 통과")
        } else {
            if before["queries"] != 1 {
                return Ok(
                    json!({"baseline":before,"reason":"현재 관측값으로 일괄 읽기 변경을 제안할 근거가 부족합니다."}),
                );
            }
            (").fetchall()",")",format!("SQL 1회, 글 {}건에서 메모리 최고값 중앙값 {}바이트를 관측했습니다. 중간 목록을 없애는 실험입니다.",before["posts"],before["peak_bytes"]),"동일 응답과 SQL 횟수, 5회 표본 범위가 겹치지 않고 메모리 중앙값 10% 이상 감소, 기존 검사 통과")
        };
        if source.matches(old).count() != 1 {
            return Ok(
                json!({"baseline":before,"reason":"변경 위치를 특정할 수 없어 추가 관측이 필요합니다."}),
            );
        }
        fs::write(folder.join(file), source.replacen(old, new, 1))?;
        let patch = git(folder, &["diff", "--", file])?;
        return Ok(
            json!({"revision":commit,"file":file,"probe_hash":hash,"baseline":before,"patch":patch,"reason":reason,"criterion":criterion}),
        );
    }
    let plan = &job["plan"];
    if plan["revision"] != commit || plan["probe_hash"] != hash || plan["file"] != file {
        return Err("승인 후 기준 또는 관측기가 변경됐습니다.".into());
    }
    let patch_dir = tempdir()?;
    let patch = patch_dir.path().join("approved.patch");
    fs::write(&patch, string(plan, "patch")?)?;
    let diff_info = checked(
        Command::new("git")
            .current_dir(folder)
            .args(["apply", "--numstat", "-z"])
            .arg(&patch),
    )?;
    let records: Vec<_> = diff_info
        .stdout
        .split(|x| *x == 0)
        .filter(|x| !x.is_empty())
        .collect();
    if records.len() != 1 || records[0].split(|x| *x == b'\t').nth(2) != Some(file.as_bytes()) {
        return Err("승인 범위 밖 패치".into());
    }
    let before = if job["action"] == "materialize" {
        Value::Null
    } else {
        observe(folder, &probe, python, &promtool, sre)?
    };
    checked(
        Command::new("git")
            .current_dir(folder)
            .arg("apply")
            .arg(&patch),
    )?;
    if job["action"] == "materialize" {
        let id = job["experiment"].as_u64().ok_or("missing experiment id")?;
        let runs = root.join(".nudge/runs");
        fs::create_dir_all(&runs)?;
        let dest = runs.join(id.to_string());
        let stage = tempfile::tempdir_in(&runs)?;
        let candidate = stage.path().join("candidate");
        checked(
            Command::new("git")
                .args(["clone", "--quiet", "--no-hardlinks", "--"])
                .arg(folder)
                .arg(&candidate),
        )?;
        checked(
            Command::new("git")
                .current_dir(&candidate)
                .arg("apply")
                .arg(&patch),
        )?;
        fs::write(stage.path().join("change.patch"), string(plan, "patch")?)?;
        for (field, name) in [("before", "baseline.json"), ("after", "candidate.json")] {
            fs::write(
                stage.path().join(name),
                serde_json::to_vec_pretty(&job["result"][field])?,
            )?;
        }
        fs::write(
            stage.path().join("reproduce.md"),
            format!(
                "Run from the Nudge workspace: `nudge reproduce {id}`\nBase commit: {commit}\n"
            ),
        )?;
        if dest.exists() {
            return Err("artifact directory already exists".into());
        }
        fs::rename(stage.path(), &dest)?;
        return Ok(json!({"artifact":format!(".nudge/runs/{id}")}));
    }
    let after = observe(folder, &probe, python, &promtool, sre)?;
    let args = target["check"]
        .as_array()
        .ok_or("check missing")?
        .iter()
        .map(|v| v.as_str().ok_or("invalid check"))
        .collect::<std::result::Result<Vec<_>, _>>()?;
    let executable = match args.first().copied() {
        Some("python") => PathBuf::from(python),
        Some("promtool") => promtool,
        _ => return Err("unsupported pilot checker".into()),
    };
    let mut check = Command::new(executable);
    if let Some(path) = target["python_path"].as_str() {
        check.env("PYTHONPATH", folder.join(path));
    }
    let regression = check.current_dir(folder).args(&args[1..]).output()?;
    let (preserved, improved) = if sre {
        (
            after["alerts_match"] == true,
            before["alerts_match"] == false && after["alerts_match"] == true,
        )
    } else {
        let same = string(&before, "response_sha256")? == string(&after, "response_sha256")?
            && before["queries"] == after["queries"];
        let improved = after["peak_bytes"].as_f64().ok_or("missing peak")?
            <= before["peak_bytes"].as_f64().ok_or("missing peak")? * 0.9
            && sample_bounds(&after)?.1 < sample_bounds(&before)?.0;
        (same, improved)
    };
    let status = if !preserved || !regression.status.success() {
        "rejected"
    } else if improved {
        "verified"
    } else {
        "hold"
    };
    Ok(
        json!({"status":status,"result":{"before":before,"after":after,"regression":format!("{}{}",String::from_utf8_lossy(&regression.stdout),String::from_utf8_lossy(&regression.stderr)),"regression_exit":regression.status.code(),"response_preserved":preserved}}),
    )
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
