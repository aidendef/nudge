import difflib
import hashlib
import json
from flask import (
    Blueprint,
    Response,
    abort,
    current_app,
    jsonify,
    redirect,
    render_template,
    request,
)

from . import strategies
from .rsi import contamination
from .store import database
from .targets import asset_home, git

workspace = Blueprint("workspace", __name__)
METHODS = {"interview": "인터뷰", "request": "직접 요청", "discovery": "자산에서 발견"}
# An evaluation is finished once compare() stores one of these; its report.html is written first.
SETTLED = ("review", "hold", "stop")


def actor(db):
    method, _, bearer = request.headers.get("Authorization", "").partition(" ")
    token = (
        bearer if method.lower() == "bearer" else request.cookies.get("nudge_view", "")
    )
    key = hashlib.sha256(token.encode()).hexdigest()
    user = db.execute(
        "SELECT v.name,scope,COALESCE(role,'viewer') role FROM viewers v "
        "LEFT JOIN memberships m USING(name) WHERE digest=?",
        (key,),
    ).fetchone()
    if user is None:
        abort(401)
    return user


def visible(db, user):
    fields = ("company", "organization", "team")
    scope = user["scope"].split("/")
    predicate = " AND ".join(
        f"json_extract(manifest,'$.{key}')=?" for key in fields[: len(scope)]
    )
    rows = db.execute(
        "SELECT target_id,revision,manifest FROM targets JOIN versions "
        "USING(target_id,revision) WHERE " + predicate + " ORDER BY target_id",
        scope,
    )
    return {row["target_id"]: dict(row) for row in rows}


def checked_case(db, targets, number):
    row = db.execute("SELECT * FROM investigations WHERE id=?", (number,)).fetchone()
    if not row or row["target_id"] not in targets:
        abort(404)
    return dict(row)


def input_data():
    value = request.get_json() if request.is_json else request.form
    if not hasattr(value, "get"):
        abort(400)
    return value


def field(data, key, limit):
    value = data.get(key, "")
    if not isinstance(value, str) or len(value) > limit:
        abort(400)
    return value.strip()


def cases_for(db, targets):
    if not targets:
        return []
    marks = ",".join("?" for _ in targets)
    return [
        dict(r)
        for r in db.execute(
            f"SELECT * FROM investigations WHERE target_id IN ({marks}) ORDER BY id DESC",
            tuple(targets),
        )
    ]


@workspace.get("/api/workspace")
def overview():
    with database(current_app.config["ROOT"]) as db:
        user = actor(db)
        targets = visible(db, user)
        return jsonify(
            user=dict(user),
            projects=[{"id": k, "revision": t["revision"]} for k, t in targets.items()],
            investigations=cases_for(db, targets),
        )


@workspace.post("/investigations")
def start():
    root = current_app.config["ROOT"]
    data = input_data()
    method = field(data, "method", 20)
    subject = field(data, "subject", 1000)
    if method not in METHODS or (method == "request" and not subject):
        abort(400, "요청 내용을 입력하세요.")
    with database(root) as db:
        user = actor(db)
        if user["role"] == "viewer":
            abort(403)
        target = visible(db, user).get(field(data, "target", 150))
        if not target:
            abort(404)
        manifest = json.loads(target["manifest"])
        number = db.execute(
            "INSERT INTO investigations(target_id,revision,method,subject,author) "
            "VALUES (?,?,?,?,?) RETURNING id",
            (
                target["target_id"],
                target["revision"],
                method,
                subject or METHODS[method],
                user["name"],
            ),
        ).fetchone()[0]

        strategies.pin(db, number, manifest)
        strategy = strategies.loaded(db, number)

        def note(kind, body):
            db.execute(
                "INSERT INTO notes(investigation_id,author,kind,body) VALUES (?,?,?,?)",
                (number, "Nudge", kind, body),
            )

        from .experiments import engine

        inventory = engine(root, manifest, action="inventory")
        for entry in inventory["assets"]:
            note(
                "자산",
                f"{entry['bytes']} bytes · blob {entry['blob']}\t{entry['path']}",
            )
        if inventory["total"] > len(inventory["assets"]):
            note(
                "관측",
                f"허용 파일 {inventory['total']}개 중 처음 200개를 기록했습니다.",
            )
        for r in db.execute(
            "SELECT title, detail FROM activity WHERE target_id=? AND revision=? ORDER BY id",
            (target["target_id"], target["revision"]),
        ):
            note("관측", r["title"] + " · " + r["detail"])
        if method == "interview":
            note(
                "질문",
                "가장 최근에 문제가 드러난 사례에서 어떤 결과를 기대했고 실제로 무엇을 보셨나요?",
            )
    result = dict(id=number, url=f"/investigations/{number}", strategy=strategy)
    if method == "discovery":
        from .experiments import record_analysis

        result["analysis"] = record_analysis(root, number, manifest)
    return (jsonify(result), 201) if request.is_json else redirect(result["url"])



@workspace.post("/investigations/<int:number>/strategy-proposals")
def propose_strategy(number):
    request.max_content_length = 256 * 1024
    data = input_data()
    instructions = field(data, "instructions", 32000)
    expected = field(data, "expected_change", 1000)
    expected_check = field(data, "expected_check", 128) if data.get("expected_check") else None
    counterexample = field(data, "counterexample", 1000)
    source = data.get("source_note")
    if not all((instructions, expected, counterexample)) or type(source) is not int:
        abort(400, "근거 노트와 후보 지침, 예상 행동 변화, 반례가 필요합니다.")
    with database(current_app.config["ROOT"]) as db:
        db.execute("BEGIN IMMEDIATE")
        user = actor(db)
        checked_case(db, visible(db, user), number)
        if user["role"] == "viewer":
            abort(403)
        parent = strategies.loaded(db, number)
        if not parent:
            abort(409, "기준 전략을 고정한 조사에서 제안하세요.")
        ancestor = db.execute(
            "WITH RECURSIVE lineage(id,parent_id,digest) AS ("
            "SELECT id,parent_id,digest FROM strategies WHERE id=? UNION ALL "
            "SELECT s.id,s.parent_id,s.digest FROM strategies s JOIN lineage l ON s.id=l.parent_id) "
            "SELECT 1 FROM lineage WHERE digest=?", (parent["id"], strategies.digest(instructions)),
        ).fetchone()
        if ancestor:
            abort(400, "계보에 이미 있는 지침입니다. 이전 지침으로 돌아가려면 복구를 사용하세요.")
        sealed = db.execute(
            "SELECT digest FROM strategy_seals WHERE parent=? ORDER BY id DESC LIMIT 1",
            (parent["id"],),
        ).fetchone()
        if not sealed:
            abort(409, "검토자가 평가 묶음을 먼저 봉인해야 합니다.")
        scope = db.execute("SELECT scope FROM strategies WHERE id=?", (parent["id"],)).fetchone()[0]
        if contamination(db, scope, sealed["digest"]):
            abort(409, "오염 처리된 평가 묶음입니다. 새 묶음을 봉인한 뒤 제안하세요.")
        if not db.execute(
            "SELECT 1 FROM strategy_development_runs WHERE note=? AND investigation=? AND strategy=? "
            "AND status='completed' AND decision IN ('accept','reject') AND decision != expected", (source, number, parent["id"]),
        ).fetchone():
            abort(400, "현재 전략이 오판한 개발용 실행 근거가 필요합니다.")
        existing = db.execute(
            "SELECT id FROM strategies WHERE parent_id=? AND source_note=? AND instructions=? "
            "AND expected_change=? AND counterexample=? AND suite_digest=? AND "
            "(SELECT name FROM strategy_expected_checks WHERE strategy=strategies.id) IS ?",
            (parent["id"], source, instructions, expected, counterexample, sealed["digest"], expected_check),
        ).fetchone()
        if existing:
            return jsonify(id=existing["id"], parent_id=parent["id"])
        row = db.execute(
            "INSERT INTO strategies(scope,digest,instructions,parent_id,source_note,"
             "expected_change,counterexample,suite_digest) SELECT scope,?,?,?,?,?,?,? FROM strategies "
            "WHERE id=? RETURNING id",
            (strategies.digest(instructions), instructions, parent["id"], source, expected,
             counterexample, sealed["digest"], parent["id"]),
        ).fetchone()
        if expected_check:
            db.execute("INSERT INTO strategy_expected_checks VALUES (?,?)", (row["id"], expected_check))
        return jsonify(id=row["id"], parent_id=parent["id"]), 201


@workspace.get("/investigations/<int:number>")
def detail(number):
    with database(current_app.config["ROOT"]) as db:
        user = actor(db)
        case = checked_case(db, visible(db, user), number)
        strategy = strategies.loaded(db, number)
        proposals = [dict(row) for row in db.execute(
            "SELECT s.id,s.digest,s.parent_id,s.source_note,s.instructions,s.expected_change,"
            "(SELECT name FROM strategy_expected_checks WHERE strategy=s.id) AS expected_check, "
            "s.counterexample FROM strategies s JOIN notes n ON n.id=s.source_note "
            "WHERE n.investigation_id=? ORDER BY s.id", (number,)
        )]
        for proposal in proposals:
            proposal["evaluations"] = [dict(
                r, summary=json.loads(r["summary"]),
                report=f"/investigations/{number}/strategy-evaluations/{r['id']}/report.html"
                if r["recommendation"] in SETTLED else None,
            ) for r in db.execute(
                "SELECT * FROM strategy_evaluations WHERE candidate=? ORDER BY id DESC", (proposal["id"],)
            )]
            exposed = db.execute(
                "SELECT c.id,c.route,c.created FROM strategy_contaminations c JOIN strategies s "
                "ON s.scope=c.scope AND s.suite_digest=c.suite_digest WHERE s.id=?", (proposal["id"],)
            ).fetchone()
            proposal["contamination"] = dict(exposed) if exposed else None
            proposal["reviews"] = [dict(r) for r in db.execute(
                "SELECT * FROM strategy_reviews WHERE candidate=? ORDER BY id", (proposal["id"],)
            )]
            proposal["diff"] = "".join(difflib.unified_diff(
                strategy["instructions"].splitlines(keepends=True),
                proposal["instructions"].splitlines(keepends=True),
                fromfile="parent", tofile="candidate",
            ))
        notes = [
            dict(r)
            for r in db.execute(
                "SELECT * FROM notes WHERE investigation_id=? ORDER BY id", (number,)
            )
        ]
        experiments = [
            dict(r, plan=json.loads(r["plan"]), result=json.loads(r["result"]))
            for r in db.execute(
                "SELECT * FROM experiments WHERE investigation_id=? ORDER BY id DESC",
                (number,),
            )
        ]
    if request.accept_mimetypes.best == "application/json":
        return jsonify(investigation=case, notes=notes, experiments=experiments, strategy=strategy, strategy_proposals=proposals)
    return render_template(
        "investigation.html",
        case=case,
        strategy=strategy,
        proposals=proposals,
        notes=notes,
        user=user,
        methods=METHODS,
        experiments=experiments,
    )


@workspace.get("/investigations/<int:number>/strategy-evaluations/<int:evaluation>/report.html")
def evaluation_report(number, evaluation):
    """Download the offline report of a finished evaluation that belongs to this investigation."""
    root = current_app.config["ROOT"]
    with database(root) as db:
        checked_case(db, visible(db, actor(db)), number)
        marks = ",".join("?" for _ in SETTLED)
        owned = db.execute(
            "SELECT 1 FROM strategy_evaluations e JOIN strategies s ON s.id=e.candidate "
            "JOIN notes n ON n.id=s.source_note "
            f"WHERE e.id=? AND n.investigation_id=? AND e.recommendation IN ({marks})",
            (evaluation, number, *SETTLED),
        ).fetchone()
    path = root / ".nudge/rsi" / str(evaluation) / "report.html"
    if not owned or not path.is_file():
        abort(404)
    return Response(
        path.read_bytes(),
        mimetype="text/html",
        headers={
            "Content-Disposition": f'attachment; filename="nudge-strategy-evaluation-{evaluation}.html"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@workspace.post("/investigations/<int:number>/notes")
def add_note(number):
    data = input_data()
    body = field(data, "body", 3000)
    kind = field(data, "kind", 20) or "담당자 진술"
    if kind not in {"담당자 진술", "질문", "가설", "측정 제안"}:
        abort(400)
    reference = data.get("evidence")
    if not body:
        abort(400)
    with database(current_app.config["ROOT"]) as db:
        user = actor(db)
        checked_case(db, visible(db, user), number)
        if user["role"] == "viewer":
            abort(403)
        if kind in {"가설", "측정 제안"}:
            if (
                type(reference) is not int
                or not db.execute(
                    "SELECT 1 FROM notes WHERE id=? AND investigation_id=?",
                    (reference, number),
                ).fetchone()
            ):
                abort(400, "이 조사에 속한 근거 번호가 필요합니다.")
            body = f"[근거 {reference}] {body}"
        cursor = db.execute(
            "INSERT INTO notes(investigation_id,author,kind,body) VALUES (?,?,?,?)",
            (number, user["name"], kind, body),
        )
    return (
        jsonify(id=number, note_id=cursor.lastrowid) if request.is_json else redirect(f"/investigations/{number}")
    )


@workspace.get("/investigations/<int:number>/asset")
def asset(number):
    """Return a bounded excerpt from the original commit for authorized evidence review."""
    root = current_app.config["ROOT"]
    path = request.args.get("path", "")
    with database(root) as db:
        case = checked_case(db, visible(db, actor(db)), number)
        row = db.execute(
            "SELECT manifest FROM versions WHERE target_id=? AND revision=?",
            (case["target_id"], case["revision"]),
        ).fetchone()
        target = json.loads(row["manifest"])
        registered = db.execute(
            "SELECT body FROM notes WHERE investigation_id=? AND kind='자산'", (number,)
        ).fetchall()
    if not path or not any(
        row["body"].partition("\t")[2] == path for row in registered
    ):
        abort(404)
    repo = asset_home(root) / target["path"]
    ref = f"{case['revision']}:{path}"
    if (
        git(repo, "cat-file", "-t", ref) != "blob"
        or int(git(repo, "cat-file", "-s", ref)) > 65536
    ):
        abort(422, "파일 미리보기 한도는 64 KiB입니다.")
    return jsonify(path=path, revision=case["revision"], content=git(repo, "show", ref))


@workspace.post("/investigations/<int:number>/strategies/<int:candidate>/review")
def review_strategy(number, candidate):
    data = input_data()
    decision = field(data, "decision", 12)
    reason = field(data, "reason", 1000)
    if decision not in {"approve", "rollback", "reject"} or not reason:
        abort(400)
    with database(current_app.config["ROOT"]) as db:
        db.execute("BEGIN IMMEDIATE")
        user = actor(db)
        checked_case(db, visible(db, user), number)
        if user["role"] != "reviewer":
            abort(403)
        row = db.execute(
            "SELECT s.*,a.strategy_id AS active FROM strategies s JOIN notes n ON n.id=s.source_note "
            "JOIN active_strategies a ON a.scope=s.scope WHERE n.investigation_id=? AND s.id=?",
            (number, candidate),
        ).fetchone()
        if not row:
            abort(404)
        evaluation = None
        selected = row["active"]
        if decision == "rollback":
            if row["active"] != candidate:
                abort(409)
            selected = row["parent_id"]
        else:
            if row["active"] != row["parent_id"]:
                abort(409, "부모 전략이 현재 활성 전략과 다릅니다.")
            evaluation = db.execute(
                "SELECT id,recommendation FROM strategy_evaluations WHERE candidate=? ORDER BY id DESC LIMIT 1",
                (candidate,),
            ).fetchone()
            if decision == "approve":
                if not evaluation or evaluation["recommendation"] != "review":
                    abort(409, "승격 기준을 통과한 비교 결과가 필요합니다.")
                if contamination(db, row["scope"], row["suite_digest"]):
                    abort(409, "오염 처리된 묶음으로 평가한 후보는 승격할 수 없습니다.")
                selected = candidate
            if evaluation and db.execute("SELECT 1 FROM strategy_reviews WHERE evaluation=?",
                                         (evaluation["id"],)).fetchone():
                abort(409, "이 평가에 대한 검토가 이미 기록됐습니다.")
        db.execute("UPDATE active_strategies SET strategy_id=? WHERE scope=?", (selected, row["scope"]))
        db.execute("INSERT INTO strategy_reviews(scope,previous,selected,evaluation,reviewer,reason,action,candidate) "
                   "VALUES (?,?,?,?,?,?,?,?)",
                   (row["scope"], row["active"], selected, evaluation["id"] if evaluation else None,
                    user["name"], reason, decision, candidate))
    return jsonify(active=selected) if request.is_json else redirect(f"/investigations/{number}")
