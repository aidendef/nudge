"""Measured local experiments on administrator-registered pilot assets."""

import hashlib
import time
import signal
import json
import os
import subprocess
import sys


from flask import Blueprint, abort, current_app, jsonify, redirect, request, Response

from .investigations import actor, checked_case, visible
from .store import database
from .targets import asset_home

experiments = Blueprint("experiments", __name__)


def engine(root, target, plan=None, *, still_running=None, **options):
    job = dict(
        action="analyze" if plan is None else "execute",
        target=target,
        asset_home=str(asset_home(root)),
        plan=plan,
        python=sys.executable,
    )
    job.update(options)
    executable = root / "target/release/nudge-engine"
    observer = root / ".nudge/bin/nudge-experiment"
    if job["action"] in {"analyze", "execute", "materialize"} and observer.is_file():
        executable = observer
    with subprocess.Popen(
        [str(executable)],
        cwd=root,
        text=True,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
        env={k: os.environ[k] for k in ("PATH", "LANG", "TMPDIR") if k in os.environ},
    ) as process:
        deadline = time.monotonic() + 120
        payload = json.dumps(job)
        while True:
            try:
                output, error = process.communicate(payload, timeout=1)
                break
            except subprocess.TimeoutExpired:
                payload = None
                if time.monotonic() < deadline and (
                    still_running is None or still_running()
                ):
                    continue
                os.killpg(process.pid, signal.SIGKILL)
                process.communicate()
                raise ValueError("실행 취소 또는 120초 예산 초과")
        if process.returncode:
            raise ValueError(error.strip()[-800:] or "측정 엔진 실행 실패")
    return json.loads(output)


def response(number, **fields):
    return (
        jsonify(**fields) if request.is_json else redirect(f"/investigations/{number}")
    )


@experiments.post("/investigations/<int:number>/analyze")
def analyze(number):
    root = current_app.config["ROOT"]
    with database(root) as db:
        user = actor(db)
        targets = visible(db, user)
        case = checked_case(db, targets, number)
        if user["role"] == "viewer":
            abort(403)
        target = json.loads(targets[case["target_id"]]["manifest"])
        if target["commit"] != case["revision"]:
            abort(409)
    return response(number, **record_analysis(root, number, target))


def record_analysis(root, number, target):
    try:
        plan = engine(root, target)
    except (OSError, ValueError, subprocess.SubprocessError) as err:
        plan = dict(reason=f"기준 측정 실패 · {str(err)[:800]}")
    plan["manifest_hash"] = hashlib.sha256(
        json.dumps(target, sort_keys=True).encode()
    ).hexdigest()
    status = "proposed" if "patch" in plan else "hold"
    with database(root) as db:
        eid = db.execute(
            "INSERT INTO experiments(investigation_id,status,plan) VALUES (?,?,?) RETURNING id",
            (number, status, json.dumps(plan)),
        ).fetchone()[0]
    return dict(experiment=eid, status=status, reason=plan["reason"])


@experiments.post("/investigations/<int:number>/experiments/<int:eid>/<decision>")
def decide(number, eid, decision):
    root = current_app.config["ROOT"]
    with database(root) as db:
        user = actor(db)
        targets = visible(db, user)
        case = checked_case(db, targets, number)
        if user["role"] != "reviewer":
            abort(403)
        target = json.loads(targets[case["target_id"]]["manifest"])
        exp = db.execute(
            "SELECT * FROM experiments WHERE id=? AND investigation_id=?", (eid, number)
        ).fetchone()
        if not exp or decision not in {"approve", "reject", "adopt", "cancel", "retry"}:
            abort(404)
        plan = json.loads(exp["plan"])
        if target["commit"] != case["revision"]:
            abort(409)
        if decision == "retry":
            if (
                exp["status"] not in {"cancelled", "failed", "hold", "rejected"}
                or "patch" not in plan
            ):
                abort(409)
            new_id = db.execute(
                "INSERT INTO experiments(investigation_id,status,plan) VALUES (?,'proposed',?) RETURNING id",
                (number, exp["plan"]),
            ).fetchone()[0]
            return response(number, experiment=new_id, status="proposed")
        if decision == "cancel":
            if db.execute(
                "UPDATE experiments SET status='cancelled',reviewer=? WHERE id=? AND status='running'",
                (user["name"], eid),
            ).rowcount:
                return response(number, experiment=eid, status="cancelled")
            return response(number, experiment=eid, status=exp["status"])
        if (
            decision in {"approve", "adopt"}
            and plan.get("manifest_hash")
            != hashlib.sha256(json.dumps(target, sort_keys=True).encode()).hexdigest()
        ):
            abort(409, "등록 정보가 변경되어 새 분석이 필요합니다.")
        state = {"approve": "running", "reject": "rejected", "adopt": "saving"}[
            decision
        ]
        expected = "verified" if decision == "adopt" else "proposed"
        if not db.execute(
            "UPDATE experiments SET status=?,reviewer=? WHERE id=? AND status=?",
            (state, user["name"], eid, expected),
        ).rowcount:
            return response(number, experiment=eid, status=exp["status"])
    if decision == "approve":
        try:

            def active():
                with database(root) as connection:
                    return (
                        connection.execute(
                            "SELECT status FROM experiments WHERE id=?", (eid,)
                        ).fetchone()[0]
                        == "running"
                    )

            outcome = engine(root, target, plan, still_running=active)
            state, result = outcome["status"], outcome["result"]
        except (OSError, ValueError, subprocess.SubprocessError) as err:
            state, result = "failed", dict(reason=str(err)[:800])
        with database(root) as db:
            if not db.execute(
                "UPDATE experiments SET status=?,result=? WHERE id=? AND status='running'",
                (state, json.dumps(result), eid),
            ).rowcount:
                return response(number, experiment=eid, status="cancelled")
    if decision == "adopt":
        result = json.loads(exp["result"])
        try:
            result.update(
                engine(
                    root,
                    target,
                    plan,
                    action="materialize",
                    experiment=eid,
                    result=result,
                )
            )
            state = "adopted"
        except (OSError, ValueError, subprocess.SubprocessError) as err:
            state = "verified"
            result["save_error"] = str(err)
        with database(root) as db:
            db.execute(
                "UPDATE experiments SET status=?,result=? WHERE id=? AND status='saving'",
                (state, json.dumps(result), eid),
            )
    with database(root) as db:
        db.execute(
            "INSERT INTO activity(target_id,revision,title,detail) VALUES (?,?,?,?)",
            (
                case["target_id"],
                case["revision"],
                "실험 " + state,
                f"조사 {number} · 실험 {eid} · {user['name']}",
            ),
        )
    return response(number, experiment=eid, status=state)


@experiments.get("/investigations/<int:number>/experiments/<int:eid>/patch")
def download(number, eid):
    with database(current_app.config["ROOT"]) as db:
        checked_case(db, visible(db, actor(db)), number)
        exp = db.execute(
            "SELECT plan FROM experiments WHERE id=? AND investigation_id=?",
            (eid, number),
        ).fetchone()
        if not exp or not (patch := json.loads(exp["plan"]).get("patch")):
            abort(404)
    return Response(
        patch,
        mimetype="text/x-diff",
        headers={"Content-Disposition": f"attachment; filename=nudge-{eid}.patch"},
    )
