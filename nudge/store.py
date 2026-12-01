import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path


@contextmanager
def database(root):
    state = root / ".nudge"
    state.mkdir(exist_ok=True, mode=0o700)
    with closing(sqlite3.connect(state / "registry.sqlite3")) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        db.executescript(Path(__file__).with_name("schema.sql").read_text())
        yield db


def register(root, target):
    identifier = f"{target['team']}/{target['project']}"
    revision = target["commit"]
    with database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        prior = db.execute(
            "SELECT revision, manifest FROM targets JOIN versions USING(target_id,revision) "
            "WHERE target_id=?",
            (identifier,),
        ).fetchone()
        if prior:
            old = json.loads(prior["manifest"])
            for field in ("company", "organization"):
                if field in old and old[field] != target[field]:
                    raise ValueError("같은 대상 ID의 소유 범위를 변경할 수 없습니다.")
        db.execute(
            "INSERT INTO versions VALUES (?, ?, ?) ON CONFLICT(target_id, revision) "
            "DO UPDATE SET manifest = excluded.manifest",
            (identifier, revision, json.dumps(target, sort_keys=True)),
        )
        db.execute(
            "INSERT INTO targets VALUES (?, ?) ON CONFLICT(target_id) "
            "DO UPDATE SET revision = excluded.revision",
            (identifier, revision),
        )
        if not prior or prior["revision"] != revision or "company" not in old:
            db.execute(
                "INSERT INTO activity(target_id,revision,title,detail) VALUES (?,?,?,?)",
                (identifier, revision, "기준 버전 등록", target["source"]),
            )
    return identifier


def adoption(root, db, targets):
    rows = db.execute(
        "SELECT i.target_id,e.id FROM investigations i JOIN targets t USING(target_id,revision) "
        "JOIN experiments e ON e.investigation_id=i.id WHERE e.status='adopted' AND json_extract(e.result,'$.regression_exit')=0"
    )
    done = set()
    for identifier, eid in rows:
        if identifier not in targets or identifier in done:
            continue
        folder = root / ".nudge" / "runs" / str(eid)
        required = (
            "candidate/.git/HEAD",
            "change.patch",
            "baseline.json",
            "candidate.json",
            "reproduce.md",
        )
        if all((folder / item).is_file() for item in required):
            done.add(identifier)
    return done


def recover(root):
    """One server per workspace. Repair interrupted jobs after acquiring its process lock."""
    with database(root) as db:
        db.execute(
            "UPDATE experiments SET status='failed',result=? WHERE status='running'",
            (
                json.dumps(
                    {"reason": "서버 재시작으로 실행 중단. 새 실행으로 재시도하세요."}
                ),
            ),
        )
        for row in db.execute(
            "SELECT id,result FROM experiments WHERE status='saving'"
        ).fetchall():
            artifact = Path(".nudge/runs") / str(row["id"])
            result = json.loads(row["result"])
            complete = (root / artifact / "reproduce.md").is_file()
            if complete:
                result["artifact"] = str(artifact)
            db.execute(
                "UPDATE experiments SET status=?,result=? WHERE id=?",
                ("adopted" if complete else "verified", json.dumps(result), row["id"]),
            )
