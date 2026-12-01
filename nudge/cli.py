import fcntl
import argparse
import json
import sqlite3
import subprocess
import threading
import webbrowser
from pathlib import Path

from .baseline import baseline
from .store import adoption, database, recover, register
from .targets import load_target
from .web import create_app, grant


def main():
    parser = argparse.ArgumentParser(prog="nudge")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("register", "baseline"):
        commands.add_parser(name).add_argument("manifest", type=Path)
    probe = commands.add_parser("strategy-baseline", help="기준 지침으로 개발용 사례 판정 기록")
    probe.add_argument("investigation", type=int)
    probe.add_argument("manifest", type=Path)
    probe.add_argument("--expected", choices=["accept", "reject"], required=True)
    reserve = commands.add_parser("strategy-reserve", help="다음 세대의 평가 사례까지 팀 범위로 사전 봉인")
    reserve.add_argument("scope")
    reserve.add_argument("suite", type=Path)
    seal = commands.add_parser("strategy-seal", help="후보 작성 전 평가 묶음 봉인")
    seal.add_argument("parent", type=int)
    seal.add_argument("suite", type=Path)
    seal.add_argument("--digest", help="사전 봉인 시 보관한 묶음 해시")
    exposed = commands.add_parser("strategy-quarantine", help="정답이 노출된 평가 묶음을 팀 범위에서 오염 처리")
    exposed.add_argument("scope")
    exposed.add_argument("digest", help="봉인 때 받은 묶음 해시")
    exposed.add_argument("--route", required=True, choices=[
        "candidate-session", "shared-export", "access-log", "other-confirmed-exposure"], help="확인한 노출 경로")
    exposed.add_argument("--reporter", required=True, help="노출을 확인한 독립 QA의 초대된 계정 이름")
    compare = commands.add_parser("strategy-compare", help="봉인된 사례 묶음에서 전략 비교")
    compare.add_argument("candidate", type=int)
    compare.add_argument("suite", type=Path)
    strategy = commands.add_parser("strategy-init", help="팀의 첫 조사 전략 등록")
    strategy.add_argument("scope")
    strategy.add_argument("instructions", type=Path)
    commands.add_parser("status", help="서버 운영자용 전체 대상 현황")
    viewer = commands.add_parser(
        "invite", help="개인별 읽기 전용 접속 키 발급 또는 교체"
    )
    viewer.add_argument("name")
    viewer.add_argument("scope", help="회사[/조직[/팀]]")
    viewer.add_argument(
        "--role", choices=["viewer", "member", "reviewer"], default="viewer"
    )
    commands.add_parser("reproduce").add_argument("experiment", type=int)
    commands.add_parser("revoke").add_argument("name")
    server = commands.add_parser("web")
    server.add_argument("--listen", default="127.0.0.1", help="사내 프록시가 연결할 IP")
    server.add_argument(
        "--https-proxy",
        action="store_true",
        help="TLS 종료 프록시 뒤에서 HTTPS 쿠키 사용",
    )
    server.add_argument("--port", type=int, default=8765)
    server.add_argument("--open-scope", help="이 범위로 로컬 브라우저 열기")
    args = parser.parse_args()
    root = Path.cwd().resolve()
    try:
        if args.command == "strategy-baseline":
            from .rsi import baseline as strategy_baseline

            print(json.dumps(strategy_baseline(root, args.investigation, args.manifest, args.expected)))
        elif args.command == "strategy-reserve":
            from .rsi import reserve

            print(reserve(root, args.scope, args.suite))
        elif args.command == "strategy-seal":
            from .rsi import seal

            print(seal(root, args.parent, args.suite, args.digest))
        elif args.command == "strategy-quarantine":
            from .rsi import quarantine

            print(json.dumps(quarantine(root, args.scope, args.digest, args.route, args.reporter),
                             ensure_ascii=False))
        elif args.command == "strategy-compare":
            from .rsi import compare

            print(json.dumps(compare(root, args.candidate, args.suite), ensure_ascii=False))
        elif args.command == "strategy-init":
            from .strategies import initialize

            print(json.dumps(initialize(root, args.scope, args.instructions)))
        elif args.command == "register":
            target = load_target(root, args.manifest)
            print(register(root, target), target["commit"])
        elif args.command == "baseline":
            baseline(root, args.manifest)
        elif args.command == "reproduce":
            from .experiments import engine

            with database(root) as db:
                row = db.execute(
                    "SELECT e.plan,e.status,v.manifest FROM experiments e JOIN investigations i "
                    "ON i.id=e.investigation_id JOIN versions v USING(target_id,revision) WHERE e.id=?",
                    (args.experiment,),
                ).fetchone()
            if (
                not row
                or row["status"] not in {"verified", "adopted", "hold", "rejected"}
                or "patch" not in json.loads(row["plan"])
            ):
                raise ValueError("재현할 실행 기록이 없습니다.")
            print(
                json.dumps(
                    engine(root, json.loads(row["manifest"]), json.loads(row["plan"])),
                    ensure_ascii=False,
                )
            )
        elif args.command == "status":
            with database(root) as db:
                ids = [
                    r[0]
                    for r in db.execute(
                        "SELECT target_id FROM targets ORDER BY target_id"
                    )
                ]
                done = adoption(root, db, ids)
            print(
                json.dumps(
                    dict(
                        targets=ids,
                        adopted=sorted(done),
                        complete=bool(ids) and len(ids) == len(done),
                    ),
                    ensure_ascii=False,
                )
            )
        elif args.command == "invite":
            print(grant(root, args.name, args.scope, args.role))
        elif args.command == "revoke":
            with database(root) as db:
                db.execute("DELETE FROM viewers WHERE name=?", (args.name,))
        else:
            from waitress import create_server

            app = create_app(root)
            if (
                args.listen not in {"localhost", "127.0.0.1", "::1"}
                and not args.https_proxy
            ):
                raise ValueError("공유 서버는 HTTPS 프록시 뒤에서 실행하세요.")
            if args.open_scope and args.https_proxy:
                raise ValueError("자동 브라우저 접속은 로컬 시연에서 사용하세요.")
            state = root / ".nudge"
            state.mkdir(exist_ok=True, mode=0o700)
            lock = (state / "server.lock").open("a+")
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                lock.seek(0)
                prior = lock.read().strip()
                if args.open_scope and prior == f"http://127.0.0.1:{args.port}/":
                    token = grant(root, "(local browser)", args.open_scope, "reviewer")
                    webbrowser.open(prior + "#key=" + token)
                    print(prior)
                    return
                raise ValueError("이 작업공간의 서버가 이미 실행 중입니다.")
            recover(root)
            http = create_server(
                app,
                host=args.listen,
                port=args.port,
                url_scheme="https" if args.https_proxy else "http",
                threads=8,
            )
            url = f"http://127.0.0.1:{http.effective_port}/"
            lock.seek(0)
            lock.truncate()
            lock.write(
                url if args.listen == "127.0.0.1" and not args.https_proxy else "shared"
            )
            lock.flush()
            print(f"Listening on {args.listen}:{http.effective_port}", flush=True)
            if args.open_scope:
                token = grant(root, "(local browser)", args.open_scope, "reviewer")
                threading.Timer(
                    0.3, webbrowser.open, args=(url + "#key=" + token,)
                ).start()
            http.run()
    except (OSError, ValueError, sqlite3.Error, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Nudge: {error}\n")
