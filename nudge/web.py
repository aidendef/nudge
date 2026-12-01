import hashlib
import json
import re
import secrets
import subprocess

from flask import Flask, redirect, render_template, request

from .store import adoption, database
from .investigations import workspace, actor, visible, cases_for


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def grant(root, name, scope, role="viewer"):
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]*(/[a-z0-9][a-z0-9._-]*){0,2}", scope):
        raise ValueError("범위 형식: 회사[/조직[/팀]]")
    token = secrets.token_urlsafe(32)
    with database(root) as db:
        db.execute(
            "INSERT INTO viewers VALUES (?,?,?) ON CONFLICT(name) DO UPDATE "
            "SET scope=excluded.scope, digest=excluded.digest",
            (name, scope, digest(token)),
        )
        db.execute("INSERT OR REPLACE INTO memberships VALUES (?,?)", (name, role))
    return token


def create_app(root):
    app = Flask(__name__)
    from .experiments import experiments

    app.register_blueprint(experiments)
    app.register_blueprint(workspace)
    app.config["ROOT"] = root
    app.config["MAX_CONTENT_LENGTH"] = 8192

    @app.after_request
    def private(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    @app.post("/login")
    def login():
        token = request.form.get("token", "")
        with database(root) as db:
            valid = db.execute(
                "SELECT 1 FROM viewers WHERE digest=?", (digest(token),)
            ).fetchone()
        if not valid:
            return render_template(
                "dashboard.html", error="접속 키를 확인해 주세요."
            ), 401
        response = redirect("/")
        response.set_cookie(
            "nudge_view",
            token,
            httponly=True,
            samesite="Strict",
            secure=request.is_secure,
        )
        return response

    @app.post("/logout")
    def logout():
        response = redirect("/")
        response.delete_cookie("nudge_view")
        return response

    @app.route("/", methods=["GET", "POST"])
    def dashboard():
        with database(root) as db:
            user = db.execute(
                "SELECT name,scope FROM viewers WHERE digest=?",
                (digest(request.cookies.get("nudge_view", "")),),
            ).fetchone()
            if not user:
                return render_template("dashboard.html"), 401
            user = actor(db)
            allowed = visible(db, user)
            targets = list(allowed.values())
            investigations = cases_for(db, allowed)
            adopted = adoption(root, db, allowed)
            marks = ",".join("?" for _ in allowed)
            events = (
                db.execute(
                    f"SELECT * FROM activity WHERE target_id IN ({marks}) ORDER BY id DESC",
                    tuple(allowed),
                ).fetchall()
                if allowed
                else []
            )
        question = request.form.get("question", "").strip()[:500]
        answer, mode = "", ""
        if question:
            answer, mode = explain(root, question, events, targets)
        return render_template(
            "dashboard.html",
            user=user,
            targets=targets,
            events=events,
            answer=answer,
            mode=mode,
            question=question,
            investigations=investigations,
            adopted=adopted,
        )

    return app


def explain(root, question, events, targets):
    if not events:
        return "이 범위에 기록된 활동이 없습니다.", "기록 조회"
    mode = "기록 조회"
    selected = [
        row
        for row in events
        if row["target_id"].split("/")[-1].lower() in question.lower()
    ]
    records = selected or events
    intent = "unsupported"
    for candidate, words in (
        ("failures", ("실패", "오류", "막힌")),
        ("nextStep", ("다음", "남은")),
        ("progress", ("요약", "진행", "상태", "최근", "기록")),
    ):
        if any(word in question for word in words):
            intent = candidate
            break
    model = root / ".nudge" / "assistant-local"
    names = [t["target_id"] for t in targets]
    if model.is_file():
        try:
            reply = subprocess.run(
                [str(model)],
                input=json.dumps(
                    {"question": question, "projects": names}, ensure_ascii=False
                ),
                text=True,
                capture_output=True,
                timeout=25,
                check=True,
            )
            choice = json.loads(reply.stdout)
            if choice["intent"] in {"progress", "failures", "nextStep", "unsupported"}:
                intent = choice["intent"]
                mode = "온디바이스 AI · 기록 기반 응답"
                if choice["target"] in names:
                    records = [r for r in events if r["target_id"] == choice["target"]]
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
            pass
    if intent == "failures":
        failed = [row for row in records if "실패" in row["title"]]
        return (
            "\n".join(
                f"[{r['id']}] {r['target_id']} · {r['detail']}" for r in failed[:5]
            )
            or "조회 가능한 활동에 실패 기록이 없습니다."
        ), mode
    if intent == "nextStep":
        latest = records[0]
        step = {
            "기존 테스트 통과": "기준선을 확보했습니다. 다음 단계는 대상별 측정입니다.",
            "기준 버전 등록": "등록한 커밋에서 고정 요청과 기존 테스트를 재생하세요.",
        }
        return f"[{latest['id']}] {latest['target_id']} · " + step.get(
            latest["title"], "최근 실행 결과를 검토하세요."
        ), mode
    if intent == "progress":
        return "\n".join(
            f"[{r['id']}] {r['target_id']} · {r['title']} · {r['detail']}"
            for r in records[:5]
        ), mode
    return "최근 진행, 실패 기록, 다음 작업을 질문할 수 있습니다.", mode
