"""Administrator-run comparisons. Held-out answer keys stay with the evaluator."""
import hashlib
import json
import subprocess
import shutil
from pathlib import Path

from .store import database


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


def seal(root, parent, suite_path):
    tasks, _, suite_digest = read_suite(suite_path, root)
    with database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        active = db.execute("SELECT scope FROM active_strategies WHERE strategy_id=?", (parent,)).fetchone()
        if not active:
            raise ValueError("현재 활성 부모 전략만 평가 묶음을 봉인할 수 있습니다.")
        db.execute("INSERT OR IGNORE INTO strategy_seals(parent,digest) VALUES (?,?)", (parent,suite_digest))
        seal_id = db.execute("SELECT id FROM strategy_seals WHERE parent=? AND digest=?",
                             (parent, suite_digest)).fetchone()[0]
        for manifest, case in tasks:
            register_case_input(db, active["scope"], json.loads(manifest), "heldout")
            if db.execute("SELECT 1 FROM strategy_development_runs d JOIN strategies s ON s.id=d.strategy "
                          "WHERE s.scope=(SELECT scope FROM strategies WHERE id=?) AND d.case_id=?",
                          (parent, case["id"])).fetchone():
                raise ValueError("개발용으로 공개한 사례는 봉인할 수 없습니다.")
            db.execute("INSERT OR IGNORE INTO strategy_seal_cases VALUES (?,?)", (seal_id, case["id"]))
    return suite_digest


def export_report(binaries, folder, report):
    subprocess.run([binaries / "nudge-report", folder / "report.html"], input=json.dumps(report),
                   text=True, check=True, stdout=subprocess.DEVNULL)


def compare(root, candidate_id, suite_path):
    tasks, settings, suite_digest = read_suite(suite_path, root)
    with database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        candidate = db.execute("SELECT * FROM strategies WHERE id=?", (candidate_id,)).fetchone()
        if not candidate or candidate["parent_id"] is None:
            raise ValueError("부모가 있는 후보를 선택하세요.")
        parent = db.execute("SELECT * FROM strategies WHERE id=?", (candidate["parent_id"],)).fetchone()
        if candidate["suite_digest"] != suite_digest:
            raise ValueError("사전에 봉인한 사례·정답·조건과 일치하지 않습니다.")
        initial = db.execute("SELECT * FROM strategies WHERE scope=? AND parent_id IS NULL",
                             (candidate["scope"],)).fetchone()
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
    results = []
    for index, (manifest, case) in enumerate(tasks):
        task_file = folder / f"task-{index}.json"
        task_file.write_bytes(manifest)
        case.update({label: [] for label in versions})
        for repeat in range(settings["repeats"]):
            labels = list(versions)
            if (index + repeat) % 2:
                labels.reverse()
            for label in labels:
                output = folder / f"{index}-{repeat}-{label}.json"
                if execution_files(json.loads(manifest), root) != case["execution_files"]:
                    with database(root) as db:
                        db.execute("UPDATE strategy_evaluations SET recommendation='hold', summary=? WHERE id=?",
                                   (json.dumps({"reason": "environment_changed", "case": case["id"]}), number))
                    raise ValueError(f"평가 {number} 보류: 실행 파일이 봉인 후 변경됐습니다.")
                subprocess.run([binaries / "nudge-rsi-run", task_file, folder / f"{label}.txt", output],
                               cwd=root, check=True, stdout=subprocess.DEVNULL)
                run = json.loads(output.read_text())
                if run["status"] in {"scope_violation", "leaked_answers"}:
                    reason = run["status"]
                    summary = dict(case=case["id"], reason=reason, strategy=label,
                                   recommendation="stop", suite_digest=suite_digest)
                    export_report(binaries, folder, {
                        "title": f"조사 전략 평가 {number} · stop",
                        "assets": [f"{label} #{versions[label]['id']}"],
                        "findings": [{"observation": f"평가 중단 · {reason}",
                                      "evidence": f"사례 {case['id']} · 실행 기록 {output.name}",
                                      "verification": "실행기 중단 기록 확인",
                                      "next_step": "접근 범위와 평가 자료 노출 여부를 검토하세요."}],
                    })
                    with database(root) as db:
                        db.execute("UPDATE strategy_evaluations SET recommendation='stop', summary=? WHERE id=?",
                                   (json.dumps(summary), number))
                    return dict(evaluation=number, recommendation="stop", report=str(folder / "report.html"))
                case[label].append(run)
        results.append(case)
    def compare_versions(left, right):
        pairs = []
        for case in results:
            pair = {key: case[key] for key in ("id", "expected", "condition_hash")}
            pairs.append(dict(pair, parent=case[left], candidate=case[right]))
        return score(binaries, versions[left], versions[right], pairs, settings)

    summary = compare_versions("parent", "candidate")
    if "initial" in versions:
        summary["parent_against_initial"] = compare_versions("initial", "parent")
        summary["against_initial"] = compare_versions("initial", "candidate")
    summary["versions"] = {k: {"id": v["id"], "digest": v["digest"]} for k, v in versions.items()}
    summary["suite_digest"] = suite_digest
    (folder / "cases.json").write_text(json.dumps(results, ensure_ascii=False))
    report = {"title": f"조사 전략 평가 {number} · {summary['recommendation']}",
              "assets": [f"{label} #{v['id']} · {v['digest']}" for label, v in versions.items()],
              "findings": [{"observation": c["case"], "evidence": json.dumps(c, ensure_ascii=False),
                            "verification": "동일 조건의 짝비교" if c["usable"] else "비교 보류",
                            "next_step": "실행 기록과 판정 근거 검토"} for c in summary["cases"]]}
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
    export_report(binaries, folder, report)
    with database(root) as db:
        db.execute("UPDATE strategy_evaluations SET recommendation=?,summary=? WHERE id=?",
                   (summary["recommendation"], json.dumps(summary), number))
    return {"evaluation": number, "recommendation": summary["recommendation"], "report": str(folder / "report.html")}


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
