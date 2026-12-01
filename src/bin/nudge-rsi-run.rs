//! Execute a single bounded strategy trial using administrator-provisioned commands.
//! Actor decisions select named probes; they never supply commands or paths.
use serde::Deserialize;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    collections::BTreeMap,
    env,
    error::Error,
    fs,
    io::{Read, Seek, SeekFrom, Write},
    os::unix::process::CommandExt,
    path::{Path, PathBuf},
    process::{Command, Stdio},
    thread,
    time::{Duration, Instant},
};
use tempfile::{tempdir, tempfile};

type Result<T> = std::result::Result<T, Box<dyn Error>>;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Task {
    id: String,
    question: String,
    model: String,
    repo: PathBuf,
    revision: String,
    actor: Vec<String>,
    probes: BTreeMap<String, Vec<String>>,
    max_ms: u64,
    max_checks: usize,
}

fn digest(bytes: &[u8]) -> String {
    Sha256::digest(bytes)
        .iter()
        .map(|byte| format!("{byte:02x}"))
        .collect()
}

#[derive(Debug, PartialEq)]
enum Action<'a> {
    Check(&'a str),
    Decision(&'a str),
}

/// An actor reply is exactly one of {"check": name} or {"decision": verdict}.
/// Anything else fails the run instead of being read as whichever key came first.
fn parse_action(action: &Value) -> std::result::Result<Action<'_>, &'static str> {
    let fields = action.as_object().ok_or("invalid_action")?;
    if fields.keys().any(|k| k != "check" && k != "decision") {
        return Err("unknown_action_key");
    }
    match (fields.get("check"), fields.get("decision")) {
        (Some(_), Some(_)) => Err("ambiguous_action"),
        (Some(name), None) => name.as_str().map(Action::Check).ok_or("invalid_action"),
        (None, Some(verdict)) => match verdict.as_str() {
            Some(v @ ("accept" | "reject" | "hold")) => Ok(Action::Decision(v)),
            _ => Err("invalid_action"),
        },
        (None, None) => Err("invalid_action"),
    }
}

fn invoke(
    argv: &[String],
    dir: &Path,
    payload: &[u8],
    deadline: Instant,
    is_actor: bool,
) -> Result<(i32, String)> {
    if Instant::now() >= deadline {
        return Err("timeout".into());
    }
    let mut input = tempfile()?;
    input.write_all(payload)?;
    input.rewind()?;
    let mut capture = tempfile()?;
    let mut cmd = Command::new(argv.first().ok_or("missing command")?);
    if !is_actor {
        cmd.env_clear();
        for key in ["PATH", "LANG", "LC_ALL", "TMPDIR"] {
            if let Some(value) = env::var_os(key) {
                cmd.env(key, value);
            }
        }
    }
    let mut process = cmd
        .args(&argv[1..])
        .current_dir(dir)
        .stdin(Stdio::from(input))
        .stdout(Stdio::from(capture.try_clone()?))
        .stderr(Stdio::null())
        .process_group(0)
        .spawn()?;
    let group = -(process.id() as i32);
    let outcome = loop {
        if Instant::now() >= deadline {
            break Err("timeout");
        }
        if capture.metadata()?.len() > 65536 {
            break Err("output_limit");
        }
        if let Some(exit) = process.try_wait()? {
            break Ok(exit);
        }
        thread::sleep(Duration::from_millis(5));
    };
    // Terminate timed-out children and any descendants still writing after exit.
    unsafe {
        libc::kill(group, libc::SIGKILL);
    }
    process.wait()?;
    let exit = outcome?;
    capture.seek(SeekFrom::Start(0))?;
    let mut bytes = Vec::new();
    capture.take(65537).read_to_end(&mut bytes)?;
    if bytes.len() > 65536 {
        return Err("output_limit".into());
    }
    Ok((exit.code().unwrap_or(-1), String::from_utf8(bytes)?))
}

fn run() -> Result<()> {
    let args: Vec<_> = env::args_os().skip(1).collect();
    if args.len() != 3 {
        return Err("usage: nudge-rsi-run TASK.json INSTRUCTIONS.txt NEW_RUN.json".into());
    }
    let raw = fs::read(&args[0])?;
    let task: Task = serde_json::from_slice(&raw)?;
    let strategy = fs::read_to_string(&args[1])?;
    if task.actor.is_empty()
        || task.probes.is_empty()
        || task.probes.values().any(Vec::is_empty)
        || task.max_ms == 0
        || task.max_ms > 86400000
        || task.max_checks == 0
        || !matches!(task.revision.len(), 40 | 64)
        || !task.revision.bytes().all(|c| c.is_ascii_hexdigit())
        || task.id.trim().is_empty()
        || task.question.trim().is_empty()
        || task.model.trim().is_empty()
        || strategy.trim().is_empty()
    {
        return Err("invalid task manifest or strategy".into());
    }
    let repo = task.repo.canonicalize()?;
    let dir = tempdir()?;
    let checkout = dir.path().join("checkout");
    let actor_dir = dir.path().join("actor");
    fs::create_dir(&actor_dir)?;
    let record = Path::new(&args[2]);
    // Reserve a new attempt. A killed runner leaves a parseable interrupted record.
    let mut initial = fs::OpenOptions::new()
        .create_new(true)
        .write(true)
        .open(record)?;
    let mut report = json!({"case":task.id,"condition_hash":digest(&raw),"strategy_hash":digest(strategy.as_bytes()),
        "status":"interrupted","elapsed_ms":0,"checks":[],"decision":null,"transcript":[]});
    serde_json::to_writer(&mut initial, &report)?;
    initial.sync_all()?;
    let mut history = Vec::new();
    let mut checks = Vec::new();
    let start = Instant::now();
    let deadline = start + Duration::from_millis(task.max_ms);
    let attempt = (|| -> Result<()> {
        for cmd in [
            vec![
                "git".into(),
                "clone".into(),
                "--quiet".into(),
                "--no-checkout".into(),
                "--".into(),
                repo.to_str().ok_or("invalid repo path")?.into(),
                "checkout".into(),
            ],
            vec![
                "git".into(),
                "-C".into(),
                "checkout".into(),
                "checkout".into(),
                "--quiet".into(),
                "--detach".into(),
                task.revision.clone(),
            ],
        ] {
            if invoke(&cmd, dir.path(), &[], deadline, false)?.0 != 0 {
                return Err("checkout_failed".into());
            }
        }
        loop {
            let prompt = json!({"strategy":strategy,"question":task.question,"model":task.model,
                "available_checks":task.probes.keys().collect::<Vec<_>>(),"remaining_checks":task.max_checks-checks.len(),
                "history":history});
            let (code, answer) = invoke(
                &task.actor,
                &actor_dir,
                &serde_json::to_vec(&prompt)?,
                deadline,
                true,
            )?;
            if code == 65 {
                return Err("model_version_unverified".into());
            }
            if code != 0 {
                return Err("actor_failed".into());
            }
            let action: Value = serde_json::from_str(&answer)?;
            history.push(json!({"input":prompt.as_object().map(|m|m.iter().filter(|(k,_)|k.as_str()!="history").collect::<BTreeMap<_,_>>()),"action":action}));
            match parse_action(&action)? {
                Action::Check(name) => {
                    let argv = task.probes.get(name).ok_or("scope_violation")?;
                    if checks.len() >= task.max_checks {
                        return Err("budget_exceeded".into());
                    }
                    checks.push(name.to_string());
                    let (exit, out) = invoke(argv, &checkout, &[], deadline, false)?;
                    history.push(json!({"check":name,"exit":exit,"output":out}));
                }
                Action::Decision(verdict) => {
                    report["decision"] = json!(verdict);
                    return Ok(());
                }
            }
        }
    })();
    report["checks"] = json!(checks);
    report["transcript"] = json!(history);
    report["elapsed_ms"] = json!(start.elapsed().as_millis() as u64);
    report["status"] = json!(attempt
        .err()
        .map(|e| e.to_string())
        .unwrap_or_else(|| "completed".into()));
    let mut finished = tempfile::NamedTempFile::new_in(
        record
            .parent()
            .filter(|p| !p.as_os_str().is_empty())
            .unwrap_or(Path::new(".")),
    )?;
    serde_json::to_writer_pretty(&mut finished, &report)?;
    finished.as_file().sync_all()?;
    finished.persist(record)?;
    println!("{}", report["status"]);
    Ok(())
}
fn main() -> Result<()> {
    run()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn accepts_exactly_one_registered_key() {
        assert_eq!(
            parse_action(&json!({"check":"probe-a"})),
            Ok(Action::Check("probe-a"))
        );
        for verdict in ["accept", "reject", "hold"] {
            assert_eq!(
                parse_action(&json!({ "decision": verdict })),
                Ok(Action::Decision(verdict))
            );
        }
    }

    #[test]
    fn rejects_check_and_decision_together() {
        assert_eq!(
            parse_action(&json!({"check":"probe-a","decision":"accept"})),
            Err("ambiguous_action")
        );
        // A null or malformed sibling still counts as a second action.
        assert_eq!(
            parse_action(&json!({"check":"probe-a","decision":null})),
            Err("ambiguous_action")
        );
        assert_eq!(
            parse_action(&json!({"check":null,"decision":"reject"})),
            Err("ambiguous_action")
        );
    }

    #[test]
    fn rejects_unregistered_keys() {
        assert_eq!(
            parse_action(&json!({"decision":"accept","reason":"looks fine"})),
            Err("unknown_action_key")
        );
        assert_eq!(
            parse_action(&json!({"check":"probe-a","command":["rm","-rf","."]})),
            Err("unknown_action_key")
        );
        assert_eq!(
            parse_action(&json!({"check":"probe-a","decision":"accept","path":"/etc"})),
            Err("unknown_action_key")
        );
        assert_eq!(
            parse_action(&json!({"Check":"probe-a"})),
            Err("unknown_action_key")
        );
    }

    #[test]
    fn rejects_malformed_values() {
        for bad in [
            json!({}),
            json!(null),
            json!("accept"),
            json!([{"check":"probe-a"}]),
            json!({"check":1}),
            json!({"check":["probe-a"]}),
            json!({"decision":"approve"}),
            json!({"decision":true}),
        ] {
            assert_eq!(parse_action(&bad), Err("invalid_action"), "{bad}");
        }
    }
}
