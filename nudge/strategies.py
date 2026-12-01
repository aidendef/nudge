"""Version the next-check instructions loaded by a team's investigations."""
import hashlib
import re

from .store import database


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def team_scope(manifest):
    return "/".join(manifest[k] for k in ("company", "organization", "team"))


def initialize(root, scope, path):
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]*(/[a-z0-9][a-z0-9._-]*){2}", scope):
        raise ValueError("회사/조직/팀 범위를 지정하세요.")
    instructions = path.read_text(encoding="utf-8")
    if not instructions.strip() or len(instructions) > 32000:
        raise ValueError("전략 지침은 1~32000자여야 합니다.")
    with database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute(
            "SELECT s.id,s.digest FROM active_strategies a JOIN strategies s "
            "ON s.id=a.strategy_id WHERE a.scope=?", (scope,)
        ).fetchone()
        if existing:
            if existing["digest"] != digest(instructions):
                raise ValueError("이미 기준 전략이 있습니다. 초기화로 활성 전략을 교체할 수 없습니다.")
            return dict(existing)
        number = db.execute(
            "INSERT INTO strategies(scope,digest,instructions) VALUES (?,?,?) RETURNING id",
            (scope, digest(instructions), instructions)
        ).fetchone()[0]
        db.execute("INSERT INTO active_strategies VALUES (?,?)", (scope, number))
        return {"id": number, "digest": digest(instructions)}


def pin(db, investigation, manifest):
    db.execute(
        "INSERT INTO investigation_strategies SELECT ?,strategy_id FROM active_strategies WHERE scope=?",
        (investigation, team_scope(manifest)),
    )


def loaded(db, investigation):
    row = db.execute(
        "SELECT s.id,s.digest,s.instructions,s.parent_id FROM investigation_strategies i "
        "JOIN strategies s ON s.id=i.strategy_id WHERE i.investigation_id=?", (investigation,)
    ).fetchone()
    return dict(row) if row else None
