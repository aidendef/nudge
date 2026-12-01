import hashlib
import json
from flask import (
    Blueprint,
    abort,
    current_app,
    jsonify,
    redirect,
    render_template,
    request,
)

from .store import database
from .targets import asset_home, git

workspace = Blueprint("workspace", __name__)
METHODS = {"interview": "인터뷰", "request": "직접 요청", "discovery": "자산에서 발견"}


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
    result = dict(id=number, url=f"/investigations/{number}")
    if method == "discovery":
        from .experiments import record_analysis

        result["analysis"] = record_analysis(root, number, manifest)
    return (jsonify(result), 201) if request.is_json else redirect(result["url"])


@workspace.get("/investigations/<int:number>")
def detail(number):
    with database(current_app.config["ROOT"]) as db:
        user = actor(db)
        case = checked_case(db, visible(db, user), number)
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
        return jsonify(investigation=case, notes=notes, experiments=experiments)
    return render_template(
        "investigation.html",
        case=case,
        notes=notes,
        user=user,
        methods=METHODS,
        experiments=experiments,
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
        db.execute(
            "INSERT INTO notes(investigation_id,author,kind,body) VALUES (?,?,?,?)",
            (number, user["name"], kind, body),
        )
    return (
        jsonify(id=number) if request.is_json else redirect(f"/investigations/{number}")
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
