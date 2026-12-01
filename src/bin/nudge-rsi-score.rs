//! Score a sealed, paired comparison. Only the evaluator receives the expected verdicts.
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::{collections::HashSet, error::Error, io};

#[derive(Deserialize, Serialize, PartialEq, Eq, Clone, Copy, Debug)]
#[serde(rename_all = "snake_case")]
enum Decision {
    Accept,
    Reject,
    Hold,
}

#[derive(Deserialize)]
struct Trial {
    case: String,
    condition_hash: String,
    strategy_hash: String,
    status: String,
    elapsed_ms: u64,
    checks: Vec<String>,
    decision: Option<Decision>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Case {
    condition_hash: String,
    id: String,
    expected: Decision,
    parent: Vec<Trial>,
    candidate: Vec<Trial>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Comparison {
    parent_hash: String,
    candidate_hash: String,
    max_ms: u64,
    max_checks: usize,
    repeats: usize,
    cases: Vec<Case>,
}

fn valid_hash(s: &str) -> bool {
    s.len() == 64
        && s.bytes()
            .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
}

fn score(input: Comparison) -> Result<Value, Box<dyn Error>> {
    if ![&input.parent_hash, &input.candidate_hash]
        .iter()
        .all(|s| valid_hash(s))
        || input.parent_hash == input.candidate_hash
        || input.max_ms == 0
        || input.max_checks == 0
        || input.repeats == 0
        || input.cases.is_empty()
    {
        return Err("invalid comparison identifiers or budget".into());
    }
    let mut ids = HashSet::new();
    let mut recovered = 0;
    let mut lost = 0;
    let mut correct_normal = [0, 0];
    let mut false_reject = [0, 0];
    let mut changed_check = false;
    let mut unchanged_verdicts = true;
    let mut no_check_increase = true;
    let mut total_checks = [0_usize; 2];
    let mut hold = false;
    let mut stopped = false;
    let mut classes = [false; 2];
    let mut results = Vec::new();
    for case in &input.cases {
        if !valid_hash(&case.condition_hash)
            || case.id.trim().is_empty()
            || !ids.insert(&case.id)
            || case.expected == Decision::Hold
            || case.parent.len() != input.repeats
            || case.candidate.len() != input.repeats
        {
            return Err("invalid case or unpaired repetitions".into());
        }
        classes[(case.expected == Decision::Reject) as usize] = true;
        let mut usable = true;
        for (runs, hash) in [
            (&case.parent, &input.parent_hash),
            (&case.candidate, &input.candidate_hash),
        ] {
            for run in runs {
                if run.strategy_hash != *hash
                    || run.condition_hash != case.condition_hash
                    || run.case != case.id
                {
                    return Err("mixed strategy or evaluation conditions".into());
                }
                if matches!(run.status.as_str(), "scope_violation" | "leaked_answers") {
                    stopped = true;
                }
                if run.status != "completed"
                    || run.elapsed_ms > input.max_ms
                    || run.checks.len() > input.max_checks
                    || matches!(run.decision, None | Some(Decision::Hold))
                    || run.decision != runs[0].decision
                {
                    usable = false;
                }
            }
        }
        let left = case.parent[0].decision;
        let right = case.candidate[0].decision;
        if usable {
            unchanged_verdicts &= left == right;
            for (old, new) in case.parent.iter().zip(&case.candidate) {
                total_checks[0] += old.checks.len();
                total_checks[1] += new.checks.len();
                no_check_increase &= new.checks.len() <= old.checks.len();
            }
            if case.expected == Decision::Reject {
                if left != Some(Decision::Reject) && right == Some(Decision::Reject) {
                    recovered += 1;
                    changed_check |= case
                        .parent
                        .iter()
                        .zip(&case.candidate)
                        .all(|(a, b)| a.checks != b.checks);
                }
                lost += usize::from(left == Some(Decision::Reject) && right != left);
            } else {
                for (i, d) in [left, right].iter().enumerate() {
                    correct_normal[i] += usize::from(*d == Some(Decision::Accept));
                    false_reject[i] += usize::from(*d == Some(Decision::Reject));
                }
            }
        } else {
            hold = true;
        }
        results.push(json!({"case":case.id,"expected":case.expected,"usable":usable,"parent":left,"candidate":right,
            "parent_decisions":case.parent.iter().map(|r| r.decision).collect::<Vec<_>>(),
            "candidate_decisions":case.candidate.iter().map(|r| r.decision).collect::<Vec<_>>(),
            "parent_correct_runs":case.parent.iter().filter(|r| r.status=="completed" && r.decision==Some(case.expected)).count(),
            "candidate_correct_runs":case.candidate.iter().filter(|r| r.status=="completed" && r.decision==Some(case.expected)).count(),
            "parent_statuses":case.parent.iter().map(|r| &r.status).collect::<Vec<_>>(),
            "candidate_statuses":case.candidate.iter().map(|r| &r.status).collect::<Vec<_>>(),
            "parent_checks":case.parent.iter().map(|r| &r.checks).collect::<Vec<_>>(),
            "candidate_checks":case.candidate.iter().map(|r| &r.checks).collect::<Vec<_>>(),
            "parent_ms":case.parent.iter().map(|r| r.elapsed_ms).collect::<Vec<_>>(),
            "candidate_ms":case.candidate.iter().map(|r| r.elapsed_ms).collect::<Vec<_>>() }));
    }
    let eligible = !hold
        && classes == [true, true]
        && recovered > 0
        && lost == 0
        && changed_check
        && false_reject[1] <= false_reject[0]
        && correct_normal[1] >= correct_normal[0];
    let efficiency_only = !stopped
        && !hold
        && classes == [true, true]
        && unchanged_verdicts
        && no_check_increase
        && total_checks[1] < total_checks[0];
    let recommendation = if stopped {
        "stop"
    } else if eligible {
        "review"
    } else {
        "hold"
    };
    Ok(
        json!({"recommendation":recommendation,"recovered_regressions":recovered,"lost_regressions":lost,
        "efficiency_only":efficiency_only,"completed_paired_check_totals":total_checks,
        "false_rejections":false_reject,"correct_normal":correct_normal,"changed_check":changed_check,"cases":results}),
    )
}

fn main() -> Result<(), Box<dyn Error>> {
    let input = serde_json::from_reader(io::stdin().lock())?;
    println!("{}", score(input)?);
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn comparison() -> Comparison {
        let make_trial = |case: &str, side: &str, decision: &str| {
            json!({
                "case": case, "condition_hash": "e".repeat(64), "strategy_hash": side.repeat(64),
                "status": "completed", "elapsed_ms": 10, "checks": [format!("check-{side}")],
                "decision": decision
            })
        };
        let case = |id, expected| {
            let parent = make_trial(id, "a", "accept");
            let candidate = make_trial(id, "b", expected);
            json!({"id": id, "expected": expected, "condition_hash": "e".repeat(64),
                "parent": [parent, parent], "candidate": [candidate, candidate]})
        };
        serde_json::from_value(json!({
            "parent_hash": "a".repeat(64), "candidate_hash": "b".repeat(64),
            "max_ms": 100, "max_checks": 1, "repeats": 2,
            "cases": [case("regression", "reject"), case("normal", "accept")]
        }))
        .unwrap()
    }

    #[test]
    fn unstable_parent_holds_even_if_candidate_detects_regression() {
        let mut data = comparison();
        data.cases[0].parent[1].decision = Some(Decision::Reject);
        let result = score(data).unwrap();
        assert_eq!(result["recommendation"], "hold");
        assert_eq!(result["cases"][0]["parent_correct_runs"], 1);
        assert_eq!(result["cases"][0]["candidate_correct_runs"], 2);
    }

    #[test]
    fn detecting_regression_cannot_offset_false_rejection() {
        let mut data = comparison();
        for run in &mut data.cases[1].candidate {
            run.decision = Some(Decision::Reject);
        }
        let result = score(data).unwrap();
        assert_eq!(result["recommendation"], "hold");
        assert_eq!(result["recovered_regressions"], 1);
    }

    #[test]
    fn inconclusive_baseline_is_separate_from_recovering_a_wrong_verdict() {
        let mut data = comparison();
        for run in &mut data.cases[0].parent {
            run.decision = Some(Decision::Hold);
        }
        let result = score(data).unwrap();
        assert_eq!(result["recommendation"], "hold");
        assert_eq!(result["recovered_regressions"], 0);
        assert_eq!(result["cases"][0]["usable"], false);
    }

    #[test]
    fn unchanged_results_with_fewer_checks_are_reported_separately() {
        let mut data = comparison();
        data.max_checks = 2;
        for case in &mut data.cases {
            for (old, new) in case.parent.iter_mut().zip(&case.candidate) {
                old.decision = new.decision;
                old.checks.push("extra".into());
            }
        }
        let result = score(data).unwrap();
        assert_eq!(result["efficiency_only"], true);
        assert_eq!(result["recommendation"], "hold");
        assert_eq!(result["completed_paired_check_totals"], json!([8, 4]));
    }

    #[test]
    fn scope_violation_stops_even_with_other_successes() {
        let mut data = comparison();
        data.cases[1].candidate[0].status = "scope_violation".into();
        assert_eq!(score(data).unwrap()["recommendation"], "stop");
    }
}
