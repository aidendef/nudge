"""Administrator-run comparisons. Held-out answer keys stay with the evaluator."""
import difflib
import fcntl
import hashlib
import json
import re
import subprocess
import shutil
from pathlib import Path

from .store import database
from .strategies import check_development_asset


def score(bin_dir, parent, candidate, cases, settings):
    request = dict(parent_hash=parent["digest"], candidate_hash=candidate["digest"],
                   cases=cases, **settings)
    result = subprocess.run([bin_dir / "nudge-rsi-score"], input=json.dumps(request),
                            text=True, check=True, capture_output=True)
    return json.loads(result.stdout)


def execution_files(task, root):
    paths = {root / "target/release" / name for name in ("nudge-rsi-run", "nudge-rsi-score")}
    for argv in [task["actor"], *task["probes"].values()]:
        program = shutil.which(argv[0])
        if program is None:
            raise ValueError(f"평가 실행 파일을 찾을 수 없습니다: {argv[0]}")
        paths.add(Path(program))
        paths.update(Path(arg) for arg in argv[1:] if Path(arg).is_absolute() and Path(arg).is_file())
    fingerprints = {}
    for path in sorted(paths):
        with path.open("rb") as stream:
            fingerprints[str(path)] = hashlib.file_digest(stream, "sha256").hexdigest()
    return fingerprints


def check_selection_changed(name, parent, candidate):
    if not name or name not in candidate:
        return False
    parent_positions = [i for i, check in enumerate(parent) if check == name]
    candidate_positions = [i for i, check in enumerate(candidate) if check == name]
    return parent_positions != candidate_positions


def read_suite(suite_path, root):
    suite = json.loads(suite_path.read_text())
    tasks = []
    ids = set()
    settings = {k: suite[k] for k in ("max_ms", "max_checks", "repeats")}
    if any(type(v) is not int or v < 1 for v in settings.values()):
        raise ValueError("평가 한도와 반복 수는 양의 정수여야 합니다.")
    for entry in suite["cases"]:
        manifest = (suite_path.parent / entry["manifest"]).read_bytes()
        task = json.loads(manifest)
        if (not isinstance(task["id"], str) or not task["id"] or task["id"] in ids
                or entry["expected"] not in {"accept", "reject"}
                or task["max_ms"] != settings["max_ms"] or task["max_checks"] != settings["max_checks"]):
            raise ValueError("사례 ID, 판정 또는 예산 불일치")
        ids.add(task["id"])
        tasks.append((manifest, dict(id=task["id"], expected=entry["expected"],
                                     condition_hash=hashlib.sha256(manifest).hexdigest(),
                                     execution_files=execution_files(task, root))))
    if {case["expected"] for _, case in tasks} != {"accept", "reject"}:
        raise ValueError("평가 묶음에는 정상 변경과 회귀가 각각 필요합니다.")
    if settings["repeats"] < 2:
        raise ValueError("판정 변동을 측정하려면 전략별로 두 번 이상 반복하세요.")
    suite_digest = hashlib.sha256(json.dumps([settings, [c for _, c in tasks]],
                                              sort_keys=True).encode()).hexdigest()
    return tasks, settings, suite_digest


def register_case_input(db, scope, task, kind):
    content = {key: value for key, value in task.items() if key != "id"}
    digest = hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()
    existing = db.execute("SELECT kind,case_id FROM strategy_case_inputs WHERE scope=? AND digest=?",
                          (scope, digest)).fetchone()
    if existing and (existing["kind"] != kind or existing["case_id"] != task["id"]):
        raise ValueError("봉인·개발 사례의 입력을 다른 용도나 이름으로 재사용할 수 없습니다.")
    db.execute("INSERT OR IGNORE INTO strategy_case_inputs VALUES (?,?,?,?)",
               (scope, digest, kind, task["id"]))


EXPOSURE_ROUTES = ("candidate-session", "shared-export", "access-log", "other-confirmed-exposure")


def contamination(db, scope, suite_digest):
    """The exposure report filed for this team's suite, if any."""
    return db.execute("SELECT id,route,reporter,created FROM strategy_contaminations "
                      "WHERE scope=? AND suite_digest=?", (scope, suite_digest)).fetchone()


def quarantine(root, scope, suite_digest, route, reporter):
    """Record that a team's held-out suite was exposed.

    Only a fixed route code and an already invited account name are accepted, so no
    free text (and therefore no answer) can be stored with the report.
    """
    if not re.fullmatch(r"[0-9a-f]{64}", suite_digest):
        raise ValueError("묶음 해시는 봉인 때 받은 SHA-256 64자입니다.")
    if route not in EXPOSURE_ROUTES:
        raise ValueError("노출 경로는 다음 중 하나입니다: " + ", ".join(EXPOSURE_ROUTES))
    with database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        account = db.execute("SELECT scope FROM viewers WHERE name=?", (reporter,)).fetchone()
        if not account or not (scope + "/").startswith(account["scope"] + "/"):
            raise ValueError("신고자는 이 팀 범위를 볼 수 있도록 초대된 계정이어야 합니다.")
        known = db.execute(
            "SELECT 1 FROM strategy_reserved_cases WHERE scope=? AND suite_digest=? UNION ALL "
            "SELECT 1 FROM strategy_seals k JOIN strategies s ON s.id=k.parent WHERE s.scope=? AND k.digest=?",
            (scope, suite_digest, scope, suite_digest),
        ).fetchone()
        if not known:
            raise ValueError("이 팀 범위에 예약·봉인된 묶음 해시가 아닙니다.")
        db.execute("INSERT OR IGNORE INTO strategy_contaminations(scope,suite_digest,route,reporter) "
                   "VALUES (?,?,?,?)", (scope, suite_digest, route, reporter))
        report = contamination(db, scope, suite_digest)
        candidates = [row[0] for row in db.execute(
            "SELECT id FROM strategies WHERE scope=? AND suite_digest=? ORDER BY id", (scope, suite_digest))]
        active = db.execute("SELECT strategy_id FROM active_strategies WHERE scope=?", (scope,)).fetchone()[0]
        promoted = [entry["id"] for entry in lineage(db, active) if entry["id"] in candidates]
    return dict(report=report["id"], scope=scope, suite_digest=suite_digest, route=report["route"],
                created=report["created"],
                candidates=candidates, active_strategy=active, active_lineage_from_suite=promoted,
                next_step="활성 전략이 이 묶음의 평가로 승격됐습니다. 검토자가 조사 화면에서 복구 여부를 결정하세요."
                if promoted else "새 사례로 묶음을 다시 봉인한 뒤 후보를 제안하세요.")


def reserve_cases(db, scope, tasks, suite_digest):
    if contamination(db, scope, suite_digest):
        raise ValueError("오염 처리된 평가 묶음은 다시 봉인할 수 없습니다.")
    for manifest, case in tasks:
        register_case_input(db, scope, json.loads(manifest), "heldout")
        existing = db.execute("SELECT suite_digest FROM strategy_reserved_cases WHERE scope=? AND case_id=?",
                              (scope, case["id"])).fetchone()
        if existing and existing["suite_digest"] != suite_digest:
            raise ValueError("이미 다른 묶음에 봉인한 사례입니다.")
        if db.execute("SELECT 1 FROM strategy_development_runs d JOIN strategies s ON s.id=d.strategy "
                      "WHERE s.scope=? AND d.case_id=?", (scope, case["id"])).fetchone():
            raise ValueError("개발용으로 공개한 사례는 봉인할 수 없습니다.")
        db.execute("INSERT OR IGNORE INTO strategy_reserved_cases VALUES (?,?,?)",
                   (scope, case["id"], suite_digest))


def reserve(root, scope, suite_path):
    tasks, _, suite_digest = read_suite(suite_path, root)
    with database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM active_strategies WHERE scope=?", (scope,)).fetchone():
            raise ValueError("기준 전략을 등록한 팀을 선택하세요.")
        reserve_cases(db, scope, tasks, suite_digest)
    return suite_digest


def seal(root, parent, suite_path, expected_digest=None):
    tasks, _, suite_digest = read_suite(suite_path, root)
    if expected_digest is not None and suite_digest != expected_digest:
        raise ValueError("미리 보관한 평가 묶음의 해시와 일치하지 않습니다.")
    with database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        active = db.execute("SELECT scope FROM active_strategies WHERE strategy_id=?", (parent,)).fetchone()
        if not active:
            raise ValueError("현재 활성 부모 전략만 평가 묶음을 봉인할 수 있습니다.")
        db.execute("INSERT OR IGNORE INTO strategy_seals(parent,digest) VALUES (?,?)", (parent,suite_digest))
        seal_id = db.execute("SELECT id FROM strategy_seals WHERE parent=? AND digest=?",
                             (parent, suite_digest)).fetchone()[0]
        reserve_cases(db, active["scope"], tasks, suite_digest)
        for _, case in tasks:
            db.execute("INSERT OR IGNORE INTO strategy_seal_cases VALUES (?,?)", (seal_id, case["id"]))
    return suite_digest


def export_report(binaries, folder, report, name="report.html"):
    subprocess.run([binaries / "nudge-report", folder / name], input=json.dumps(report),
                   text=True, check=True, stdout=subprocess.DEVNULL)


def lineage(db, candidate_id):
    """Candidate first, then each parent up to the team's initial strategy, read from stored records."""
    chain = []
    scope = None
    number = candidate_id
    while number is not None:
        row = db.execute("SELECT id,scope,digest,parent_id,source_note FROM strategies WHERE id=?",
                         (number,)).fetchone()
        if not row or any(row["id"] == entry["id"] for entry in chain):
            raise ValueError("전략 계보를 끝까지 따라갈 수 없습니다.")
        scope = scope or row["scope"]
        if row["scope"] != scope:
            raise ValueError("다른 팀 범위의 전략이 계보에 있습니다.")
        entry = dict(id=row["id"], sha256=row["digest"], source=None, approval=None)
        if row["source_note"] is not None:
            source = db.execute(
                "SELECT n.investigation_id,s.scope FROM notes n "
                "LEFT JOIN investigation_strategies i ON i.investigation_id=n.investigation_id "
                "LEFT JOIN strategies s ON s.id=i.strategy_id WHERE n.id=?", (row["source_note"],)
            ).fetchone()
            if not source or source["scope"] != scope:
                raise ValueError("다른 팀 범위의 근거 노트가 계보에 있습니다.")
            entry["source"] = dict(investigation=source["investigation_id"], note=row["source_note"])
        approved = db.execute(
            "SELECT id,evaluation,reason FROM strategy_reviews WHERE scope=? AND candidate=? "
            "AND selected=? AND action='approve' ORDER BY id DESC LIMIT 1", (scope, row["id"], row["id"])
        ).fetchone()
        if approved:
            entry["approval"] = dict(review=approved["id"], evaluation=approved["evaluation"],
                                     reason=approved["reason"])
        chain.append(entry)
        number = row["parent_id"]
    return chain


def lineage_text(chain):
    lines = []
    for position, entry in enumerate(chain):
        role = "후보" if position == 0 else "최초 전략" if position == len(chain) - 1 else "부모"
        source = entry["source"]
        approval = entry["approval"]
        lines.append(" · ".join([
            f"{role} #{entry['id']}", f"SHA256 {entry['sha256']}",
            f"근거 조사 #{source['investigation']} 노트 #{source['note']}" if source else "근거 노트 없음",
            f"승인 검토 #{approval['review']} (평가 #{approval['evaluation']}): {approval['reason']}"
            if approval else "승인 검토 없음",
        ]))
    return "\n".join(lines)


def efficiency_finding(summary):
    """Say in plain words whether the candidate only saved checks, using the scorer's own totals."""
    parent_checks, candidate_checks = summary["completed_paired_check_totals"]
    lines = [f"완료된 짝비교의 검사 수 합계 · 부모 {parent_checks}회 · 후보 {candidate_checks}회"]
    if summary["efficiency_only"]:
        lines.append(f"모든 사례에서 부모와 후보의 판정이 동일 · 후보가 검사를 {parent_checks - candidate_checks}회 덜 사용")
        lines.append("새로 찾은 회귀가 없어 효율 개선으로만 기록 · 승격 보류")
    else:
        lines.append("판정 동일·검사 수 감소만으로 이뤄진 효율 개선에는 해당하지 않음")
    return {
        "observation": "검사 수 비교 · " + ("효율 개선만 확인 (승격 보류)" if summary["efficiency_only"]
                                          else f"권고 {summary['recommendation']}"),
        "evidence": "\n".join(lines),
        "verification": "채점기가 완료된 짝비교만 집계한 값",
        "next_step": "검사 수 절감은 필수 회귀 판정을 대신하지 않습니다. 승격 근거로 쓰지 마세요.",
    }


def compare(root, candidate_id, suite_path):
    lock_dir = root / ".nudge/rsi/locks"
    lock_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (lock_dir / f"{int(candidate_id)}.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("같은 후보의 평가가 이미 진행 중입니다.") from exc
        return compare_locked(root, candidate_id, suite_path)


def compare_locked(root, candidate_id, suite_path):
    tasks, settings, suite_digest = read_suite(suite_path, root)
    with database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        candidate = db.execute("SELECT * FROM strategies WHERE id=?", (candidate_id,)).fetchone()
        if not candidate or candidate["parent_id"] is None:
            raise ValueError("부모가 있는 후보를 선택하세요.")
        expected_check = db.execute("SELECT name FROM strategy_expected_checks WHERE strategy=?",
                                    (candidate_id,)).fetchone()
        parent = db.execute("SELECT * FROM strategies WHERE id=?", (candidate["parent_id"],)).fetchone()
        if candidate["suite_digest"] != suite_digest:
            raise ValueError("사전에 봉인한 사례·정답·조건과 일치하지 않습니다.")
        exposed = contamination(db, candidate["scope"], suite_digest)
        if exposed:
            raise ValueError(f"오염 처리된 평가 묶음입니다(신고 #{exposed['id']}). 새 묶음을 봉인하세요.")
        settled = db.execute(
            "SELECT id FROM strategy_evaluations WHERE candidate=? AND recommendation IN ('hold','stop','review')",
            (candidate_id,),
        ).fetchone()
        if settled:
            raise ValueError(f"이미 종결한 평가입니다: {settled['id']}")
        initial = db.execute("SELECT * FROM strategies WHERE scope=? AND parent_id IS NULL",
                             (candidate["scope"],)).fetchone()
        ancestry = lineage(db, candidate_id)
        for _, case in tasks:
            case_id = case["id"]
            previous = db.execute("SELECT candidate FROM strategy_evaluation_cases WHERE scope=? AND case_id=?",
                                  (candidate["scope"], case_id)).fetchone()
            if previous and previous[0] != candidate_id:
                raise ValueError("다른 후보의 평가에 이미 사용한 사례입니다.")
            db.execute("INSERT OR IGNORE INTO strategy_evaluation_cases VALUES (?,?,?)",
                       (candidate["scope"], case_id, candidate_id))
        number = db.execute("INSERT INTO strategy_evaluations(candidate,suite_digest) VALUES (?,?) RETURNING id",
                            (candidate_id, suite_digest)).fetchone()[0]

    folder = root / ".nudge/rsi" / str(number)
    folder.mkdir(parents=True, mode=0o700)
    binaries = root / "target/release"
    versions = {"parent": parent, "candidate": candidate}
    if initial["id"] != parent["id"]:
        versions["initial"] = initial
    for label, version in versions.items():
        (folder / f"{label}.txt").write_text(version["instructions"])
    results = [case for _, case in tasks]
    for index, (manifest, case) in enumerate(tasks):
        (folder / f"task-{index}.json").write_bytes(manifest)
        case.update({label: [] for label in [*versions, "calibration"]})

    def schedule():
        for index in range(len(tasks)):
            for repeat in range(settings["repeats"]):
                yield index, repeat, "calibration", "parent"
        for index in range(len(tasks)):
            for repeat in range(settings["repeats"]):
                labels = list(versions)
                if (index + repeat) % 2:
                    labels.reverse()
                for label in labels:
                    yield index, repeat, label, label

    def finish_early(case, label, reason, recommendation, evidence, **extra):
        summary = dict(case=case["id"], reason=reason, strategy=label,
                       recommendation=recommendation, suite_digest=suite_digest, **extra)
        export_report(binaries, folder, {
            "title": f"조사 전략 평가 {number} · {recommendation}",
            "assets": [f"{label} #{versions[label]['id']}"],
            "findings": [{"observation": reason, "evidence": evidence,
                          "verification": f"사례 {case['id']} 실행 기록",
                          "next_step": "비교 조건과 원자료를 검토하세요."}],
        })
        (folder / "cases.json").write_text(json.dumps(results, ensure_ascii=False))
        with database(root) as db:
            db.execute("UPDATE strategy_evaluations SET recommendation=?,summary=? WHERE id=?",
                       (recommendation, json.dumps(summary), number))
        return dict(evaluation=number, recommendation=recommendation, report=str(folder / "report.html"))

    def stop_if_exposed(case, label):
        """A report filed while this comparison runs ends it; its verdicts are not scored."""
        with database(root) as db:
            exposed = contamination(db, candidate["scope"], suite_digest)
        if exposed:
            return finish_early(
                case, label, "leaked_answers", "stop",
                f"평가 묶음 오염 신고 #{exposed['id']} · {exposed['created']} UTC · 노출 경로 {exposed['route']}",
                contamination=exposed["id"])

    for index, repeat, stage, label in schedule():
        manifest, case = tasks[index]
        output = folder / f"{index}-{repeat}-{stage}.json"
        if execution_files(json.loads(manifest), root) != case["execution_files"]:
            return finish_early(case, label, "environment_changed", "hold", "실행 파일 해시 불일치")
        subprocess.run([binaries / "nudge-rsi-run", folder / f"task-{index}.json",
                        folder / f"{label}.txt", output], cwd=root, check=True, stdout=subprocess.DEVNULL)
        run = json.loads(output.read_text())
        case[stage].append(run)
        stopped = stop_if_exposed(case, label)
        if stopped:
            return stopped
        if run["status"] in {"scope_violation", "leaked_answers"}:
            return finish_early(case, label, run["status"], "stop", output.name)
        if stage == "calibration":
            controls = case["calibration"]
            if run["status"] != "completed" or run["decision"] != controls[0]["decision"]:
                return finish_early(case, label, "parent_calibration_inconclusive", "hold",
                                    json.dumps([(r["status"], r["decision"]) for r in controls]))

    def compare_versions(left, right):
        pairs = []
        for case in results:
            pair = {key: case[key] for key in ("id", "expected", "condition_hash")}
            pairs.append(dict(pair, parent=case[left], candidate=case[right]))
        return score(binaries, versions[left], versions[right], pairs, settings)

    summary = compare_versions("parent", "candidate")
    expected_name = expected_check["name"] if expected_check else None
    summary["expected_check"] = expected_name
    for case in summary["cases"]:
        recovered = (case["usable"] and case["expected"] == "reject"
                     and case["parent"] != "reject" and case["candidate"] == "reject")
        if recovered:
            pairs = zip(case["parent_checks"], case["candidate_checks"])
            case["predicted_check_observed"] = all(
                check_selection_changed(expected_name, left, right) for left, right in pairs
            )
            if not case["predicted_check_observed"] and summary["recommendation"] == "review":
                summary.update(recommendation="hold", reason="predicted_check_unverified")
    if "initial" in versions:
        summary["parent_against_initial"] = compare_versions("initial", "parent")
        summary["against_initial"] = compare_versions("initial", "candidate")
    summary["parent_calibration"] = {
        c["id"]: [r["decision"] for r in c["calibration"]] for c in results
    }
    if any(r["decision"] != c["calibration"][0]["decision"] for c in results for r in c["parent"]):
        summary["recommendation"] = "hold"
        summary["reason"] = "parent_changed_after_calibration"
    summary["versions"] = {k: {"id": v["id"], "digest": v["digest"]} for k, v in versions.items()}
    summary["suite_digest"] = suite_digest
    summary["lineage"] = ancestry
    (folder / "cases.json").write_text(json.dumps(results, ensure_ascii=False))
    report = {"title": f"조사 전략 평가 {number} · {summary['recommendation']}",
              "assets": [f"{label} #{v['id']} · {v['digest']}" for label, v in versions.items()],
              "findings": []}
    change = "\n".join(difflib.unified_diff(parent["instructions"].splitlines(),
                                           candidate["instructions"].splitlines(),
                                           fromfile="부모 지침", tofile="후보 지침", lineterm=""))
    report["findings"].append({
        "observation": f"개발용 오판 노트 #{candidate['source_note']}에서 제안한 지침 변경",
        "evidence": change,
        "verification": f"예상 검사 {expected_name or '미지정'} · {candidate['expected_change']}",
        "next_step": f"정상 반례 확인 · {candidate['counterexample']}",
    })
    report["findings"].append({
        "observation": "전략 계보 · 후보 → 부모 → 최초 전략",
        "evidence": lineage_text(ancestry),
        "verification": "평가 시작 시점의 전략·노트·검토 기록에서 조회",
        "next_step": "각 세대의 근거 노트와 승인 사유를 해당 조사에서 대조",
    })
    report["findings"].append(efficiency_finding(summary))
    for index, case in enumerate(summary["cases"]):
        evidence = [f"기대 판정 {case['expected']}"]
        for key, name in (("parent", "부모"), ("candidate", "후보")):
            trials = zip(case[f"{key}_decisions"], case[f"{key}_statuses"],
                         case[f"{key}_checks"], case[f"{key}_ms"])
            for attempt, (decision, status, checks, elapsed) in enumerate(trials, 1):
                choices = " → ".join(checks) or "검사 없음"
                evidence.append(f"{name} {attempt}회 · {choices} · {decision or status} · {elapsed} ms")
        if "predicted_check_observed" in case:
            outcome = "일치" if case["predicted_check_observed"] else "확인되지 않음"
            evidence.append(f"예상 검사 선택·순서 변화 · {outcome}")
        if case["usable"]:
            same = "동일" if case["parent"] == case["candidate"] else "다름"
            evidence.append(f"부모·후보 판정 {same} · 검사 수 부모 {sum(map(len, case['parent_checks']))}회"
                            f" · 후보 {sum(map(len, case['candidate_checks']))}회")
        # Names only: the prompts and probe output stay in the administrator-readable run records.
        records = sorted(path.name for path in folder.glob(f"{index}-*.json"))
        evidence.append(f"실행 원문(관리자용) · .nudge/rsi/{number}/ · " + ", ".join(records))
        report["findings"].append({
            "observation": case["case"], "evidence": "\n".join(evidence),
            "verification": "동일 조건의 짝비교" if case["usable"] else "비교 보류",
            "next_step": "예상한 검사가 판정에 앞서 수행됐는지 확인",
        })
    report["findings"].append({
        "observation": "후보 실행 전 부모 전략의 반복 판정",
        "evidence": json.dumps(summary["parent_calibration"], ensure_ascii=False),
        "verification": "짝비교 중 부모 판정 변화" if summary.get("reason") == "parent_changed_after_calibration" else "사례별 반복 결과 기록",
        "next_step": "짝비교 때의 부모 판정과 대조",
    })
    if "against_initial" in summary:
        for key, observation in (
            ("parent_against_initial", "1차 승인 전략의 재현 · 최초 전략 대비"),
            ("against_initial", "새 후보의 누적 효과 · 최초 전략 대비"),
        ):
            report["findings"].append({
                "observation": observation,
                "evidence": json.dumps(summary[key], ensure_ascii=False),
                "verification": "새 평가 묶음에서 동일 사례·예산으로 비교",
                "next_step": "처음 확인된 효과가 재현됐는지 사례별로 검토",
            })
    stopped = stop_if_exposed(results[-1], "candidate")
    if stopped:
        return stopped
    # The scored report is written under a pending name and becomes report.html only together with
    # the stored result. quarantine() takes the same write lock, so a report either is visible here
    # or is filed after the result is stored (and then blocks approval).
    export_report(binaries, folder, report, "scored.html")
    with database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        exposed = contamination(db, candidate["scope"], suite_digest)
        if not exposed:
            db.execute("UPDATE strategy_evaluations SET recommendation=?,summary=? WHERE id=?",
                       (summary["recommendation"], json.dumps(summary), number))
            (folder / "scored.html").rename(folder / "report.html")
    if exposed:
        (folder / "scored.html").unlink()
        return stop_if_exposed(results[-1], "candidate")
    return {"evaluation": number, "recommendation": summary["recommendation"],
            "report": str(folder / "report.html"), "lineage": ancestry}


def baseline(root, investigation, manifest_path, expected):
    raw = manifest_path.read_bytes()
    task = json.loads(raw)
    with database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        strategy = db.execute(
            "SELECT s.* FROM investigation_strategies i JOIN strategies s ON s.id=i.strategy_id "
            "WHERE i.investigation_id=?", (investigation,)
        ).fetchone()
        if not strategy:
            raise ValueError("이 조사에 기록된 전략이 없습니다.")
        check_development_asset(root, db, investigation, task)
        if db.execute("SELECT 1 FROM strategy_reserved_cases WHERE scope=? AND case_id=?",
                      (strategy["scope"], task["id"])).fetchone():
            raise ValueError("사전 봉인한 평가 사례는 개발에 사용할 수 없습니다.")
        if db.execute("SELECT 1 FROM strategy_seal_cases c JOIN strategy_seals k ON k.id=c.seal "
                      "JOIN strategies s ON s.id=k.parent WHERE s.scope=? AND c.case_id=?",
                      (strategy["scope"], task["id"])).fetchone():
            raise ValueError("봉인한 평가 사례는 개발에 사용할 수 없습니다.")
        register_case_input(db, strategy["scope"], task, "development")
        number = db.execute(
            "INSERT INTO strategy_development_runs(investigation,strategy,case_id,condition_hash,expected) "
            "VALUES (?,?,?,?,?) RETURNING id", (investigation, strategy["id"], task["id"],
                hashlib.sha256(raw).hexdigest(), expected)
        ).fetchone()[0]
    folder = root / ".nudge/rsi/development" / str(number)
    folder.mkdir(parents=True, mode=0o700)
    (folder / "task.json").write_bytes(raw)
    (folder / "strategy.txt").write_text(strategy["instructions"])
    output = folder / "run.json"
    subprocess.run([root / "target/release/nudge-rsi-run", folder / "task.json",
                    folder / "strategy.txt", output], check=True, stdout=subprocess.DEVNULL)
    run = json.loads(output.read_text())
    body = json.dumps({"case": task["id"], "strategy": strategy["digest"], "expected": expected,
                       "decision": run["decision"], "status": run["status"], "checks": run["checks"]},
                      ensure_ascii=False)
    with database(root) as db:
        note = db.execute("INSERT INTO notes(investigation_id,author,kind,body) VALUES (?,?,?,?) RETURNING id",
                          (investigation, "Nudge", "기준 전략 측정", body)).fetchone()[0]
        db.execute("UPDATE strategy_development_runs SET decision=?,status=?,note=? WHERE id=?",
                   (run["decision"], run["status"], note, number))
    return {"run": number, "note_id": note, "status": run["status"], "decision": run["decision"],
            "expected": expected, "trace": str(output)}
