"""Exercise the pilot over real HTTP and the installed MCP stdio transport."""

import asyncio
import shutil
import subprocess
from pathlib import Path

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import pytest

from nudge.targets import load_target
from nudge.store import register
from nudge.web import grant

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def pilot(tmp_path):
    # Each test owns a separate registry. The downloaded, pinned sources stay read-only.
    for dest in ("mock", "targets", "target", ".nudge/bin"):
        link = tmp_path / dest
        link.parent.mkdir(exist_ok=True)
        link.symlink_to(ROOT / dest, target_is_directory=True)
    for manifest in (ROOT / "targets").glob("*/*/target.toml"):
        register(tmp_path, load_target(ROOT, manifest))
    process = subprocess.Popen(
        [shutil.which("nudge"), "web", "--port", "0"],
        cwd=tmp_path,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        port = int(process.stdout.readline().strip().rsplit(":", 1)[1])
        yield tmp_path, f"http://127.0.0.1:{port}"
    finally:
        process.terminate()
        process.wait(timeout=8)


def test_mcp_and_web_handoff(pilot):
    root, url = pilot
    member = grant(root, "member", "nudge/engineering/backend", "member")
    reviewer = grant(root, "review", "nudge/engineering", "reviewer")
    outsider = grant(root, "other team", "nudge/engineering/sre", "reviewer")
    viewer = grant(root, "viewer", "nudge")

    async def via_agent():
        params = StdioServerParameters(
            command=str(ROOT / "target/release/nudge-mcp"),
            env={"NUDGE_URL": url, "NUDGE_TOKEN": member},
        )
        async with (
            stdio_client(params) as (reader, writer),
            ClientSession(reader, writer) as session,
        ):
            await session.initialize()
            tools = {t.name for t in (await session.list_tools()).tools}
            assert {"workspace", "start", "investigation", "note", "analyze"} <= tools
            found = (await session.call_tool("workspace", {})).structuredContent
            assert [p["id"] for p in found["projects"]] == ["backend/flask"]
            case = (
                await session.call_tool(
                    "start", {"target": "backend/flask", "method": "interview"}
                )
            ).structuredContent
            await session.call_tool(
                "note",
                {
                    "number": case["id"],
                    "body": "게시글이 많을 때 메모리 사용이 늘어납니다.",
                },
            )
            info = (
                await session.call_tool("investigation", {"number": case["id"]})
            ).structuredContent
            assert any(n["kind"] == "담당자 진술" for n in info["notes"])
            return case["url"]

    path = asyncio.run(via_agent())
    with httpx.Client(base_url=url) as client:
        client.post("/login", data={"token": reviewer})
        assert "메모리 사용" in client.get(path).text
        assert (
            client.get(
                path, headers={"Authorization": "Bearer " + outsider}
            ).status_code
            == 404
        )
        assert (
            client.post(
                path + "/notes",
                json={"body": "x"},
                headers={"Authorization": "Bearer " + viewer},
            ).status_code
            == 403
        )
        assert (
            client.get(path, headers={"Authorization": "Bearer invalid"}).status_code
            == 401
        )


def test_two_real_experiments(pilot):
    root, url = pilot
    user = grant(root, "reviewer", "nudge", "reviewer")
    with httpx.Client(
        base_url=url,
        headers={"Authorization": "Bearer " + user, "Accept": "application/json"},
        timeout=120,
    ) as client:
        for target, method in [
            ("backend/flask", "request"),
            ("sre/prometheus", "discovery"),
        ]:
            case = client.post(
                "/investigations",
                json={"target": target, "method": method, "subject": "자산 점검"},
            ).json()
            analysis = (
                case["analysis"]
                if method == "discovery"
                else client.post(case["url"] + "/analyze", json={}).json()
            )
            assert analysis["status"] == "proposed", analysis
            exp = case["url"] + f"/experiments/{analysis['experiment']}"
            result = client.post(exp + "/approve", json={}).json()
            assert result["status"] == "verified", client.get(case["url"]).json()
            assert client.post(exp + "/adopt", json={}).json()["status"] == "adopted"
            assert client.post(exp + "/approve", json={}).json()["status"] == "adopted"
            assert "diff --git" in client.get(exp + "/patch").text
        client.post("/login", data={"token": user})
        assert "전체 완료" in client.get("/").text
        evidence = (
            root / ".nudge" / "runs" / str(analysis["experiment"]) / "baseline.json"
        )
        evidence.rename(evidence.with_suffix(".unavailable"))
        assert "전체 완료" not in client.get("/").text


def test_revocation_and_recovery(pilot):
    from nudge.store import database, recover

    root, url = pilot
    key = grant(root, "rotation", "nudge/engineering/backend", "member")
    headers = {"Authorization": "Bearer " + key}
    with httpx.Client(base_url=url, headers=headers) as client:
        case = client.post(
            "/investigations", json={"method": "discovery", "target": "backend/flask"}
        ).json()
        path = case["url"] + "/asset"
        assert (
            client.get(
                path, params={"path": "examples/tutorial/flaskr/blog.py"}
            ).status_code
            == 200
        )
        assert (
            client.get(
                path, params={"path": "examples/tutorial/tests/test_blog.py"}
            ).status_code
            == 404
        )
        grant(root, "rotation", "nudge/engineering/backend", "viewer")
        assert (
            client.get(
                path, params={"path": "examples/tutorial/flaskr/blog.py"}
            ).status_code
            == 401
        )
    with database(root) as db:
        run_id = db.execute(
            "INSERT INTO experiments(investigation_id,status,plan) VALUES (?,'running','{}') RETURNING id",
            (case["id"],),
        ).fetchone()[0]
    recover(root)
    with database(root) as db:
        states = dict(db.execute("SELECT id,status FROM experiments"))
        assert states[run_id] == "failed"
        assert states[case["analysis"]["experiment"]] == "proposed"


def test_engine_rejects_regression_and_outside_patch(pilot):
    from nudge.experiments import engine

    root, _ = pilot
    target = load_target(ROOT, ROOT / "targets/backend/flask/target.toml")
    plan = engine(root, target)
    # This approved test candidate changes the listing order while reducing allocations.
    file = plan["file"]
    import difflib

    original = (ROOT / target["path"] / file).read_text()
    changed = original.replace(").fetchall()", ")").replace(
        "ORDER BY created DESC", "ORDER BY created ASC"
    )
    plan["patch"] = "".join(
        difflib.unified_diff(
            original.splitlines(True),
            changed.splitlines(True),
            fromfile="a/" + file,
            tofile="b/" + file,
        )
    )
    outcome = engine(root, target, plan)
    assert (
        outcome["status"] == "rejected" and not outcome["result"]["response_preserved"]
    )
    plan["patch"] = plan["patch"].replace(file, "examples/tutorial/tests/test_blog.py")
    with pytest.raises(ValueError, match="범위"):
        engine(root, target, plan)
