# 사내 파일럿 사용법

## 직접 열기

Git, uv, Rust와 Cargo를 준비한다. 공유 워크스페이스 관리자는 회사 자산을 보관할 외부 디렉터리를 정한다. 로컬 HTML 보고서만 사용할 때는 이 과정이 필요 없다.

```sh
export NUDGE_ASSET_HOME="$HOME/nudge-assets"
mkdir -p "$NUDGE_ASSET_HOME/repositories"
./scripts/pilot.sh --open-scope acme
```

새 워크스페이스의 프로젝트 목록은 비어 있다. 다른 터미널에서 같은 환경변수를 설정하고, 제품 저장소 루트에서 다음 순서로 프로젝트를 등록한다.

1. 관리자가 검토한 저장소를 `$NUDGE_ASSET_HOME/repositories/<팀>/<프로젝트>`에 복제한다.
2. 외부 디렉터리에 TOML 등록 파일을 작성한다. 아래 예에서 회사·조직·팀, origin URL, 커밋, 실제 경로 및 테스트 명령을 해당 프로젝트에 맞춘다. 커밋은 복제한 디렉터리에서 `git rev-parse HEAD`로 확인한다.
3. `.venv/bin/nudge register "$NUDGE_ASSET_HOME/project.toml"`을 실행하고 화면을 새로 고친다.

```toml
company = "acme"
organization = "engineering"
team = "backend"
project = "search"
path = "repositories/backend/search"
source = "https://github.com/acme/search.git"
commit = "<git rev-parse HEAD 출력>"
allowed_paths = ["src/search"]
data = ["tests/search"]
replay = ["python", "-m", "pytest", "-q", "tests/search"]
check = ["python", "-m", "pytest", "-q"]
```

워크스페이스에서 프로젝트를 선택한다. **자산 조사**는 입력 없이 시작하며 허용 자산 목록과 기준 측정에서 첫 실험안을 자동으로 작성한다. **인터뷰 시작**은 최근 사례에 대한 질문을 남긴다. **직접 요청**은 입력한 요청을 조사 제목으로 보존한다. 근거 파일은 등록된 커밋에서 읽고, 사람이 입력한 설명에는 작성자와 진술 표시가 붙는다.

조사에서 **자산 측정 및 개선안 찾기**를 누르면 해당 자산의 관측기로 기준을 측정한다. 검토자는 파일 차이와 합격 기준을 확인한 뒤 **승인하고 재생**한다. 검증 결과를 보고 **채택**하면 패치가 적용된 독립 Git 작업본, 전후 측정값, 패치와 재현 안내가 서버의 `.nudge/runs/<실험 번호>/`에 남는다. 패치는 웹에서 내려받을 수 있다. 원본 병합은 각 팀의 코드 리뷰 절차를 따른다.

## 사내 공유

관리자는 단일 서버의 전용 계정과 영속 디스크에 작업공간을 둔다. 사내 HTTPS 역방향 프록시를 관리하는 서버에서 다음과 같이 시작한다. 프록시는 사내 도메인의 TLS를 종료하고 같은 호스트의 `127.0.0.1:8765`로 전달한다. 동기식 실험 요청의 프록시 타임아웃은 130초 이상으로 둔다. 이 설정에서는 HTTPS 쿠키를 사용한다.

```sh
./scripts/pilot.sh --https-proxy --port 8765
```

다른 터미널에서 개인별 키를 발급한다. 이름은 회사 내 고유 식별자를 사용한다. 같은 이름으로 재발급하면 이전 키가 무효화된다. 사용자는 사내 URL을 열고 전달받은 개인 키로 로그인한다. 서버 콘솔은 운영자만 사용한다.

```sh
.venv/bin/nudge invite developer-01 nudge/engineering/backend --role member
.venv/bin/nudge invite sre-reviewer nudge/engineering/sre --role reviewer
.venv/bin/nudge invite engineering-review nudge/engineering --role reviewer
.venv/bin/nudge invite company-view nudge --role viewer
.venv/bin/nudge revoke developer-01
```

범위는 회사, 회사/조직, 회사/조직/팀으로 지정한다. viewer는 읽기, member는 조사·진술·측정, reviewer는 이에 더해 실험 승인·기각·채택을 할 수 있다. 데이터베이스와 실행 산출물 디렉터리를 함께 백업한다. 파일럿의 실행 대상은 관리자가 원본과 테스트 명령을 검토하고 등록한 신뢰 가능한 저장소다. 임시 체크아웃은 파일 변경을 분리하며 프로세스는 서버 계정의 권한으로 동작한다.

### 컨테이너 배포

Linux 사내 서버에서 `NUDGE_ASSET_HOME`을 실제 자산 디렉터리의 절대 경로로 설정한 뒤 `docker compose up -d --build`를 실행한다. 컨테이너가 읽을 수 있도록 마운트한 뒤 `docker compose exec nudge nudge register /assets/project.toml`로 등록한다. 같은 서버의 HTTPS 프록시는 `127.0.0.1:8876`으로 전달한다. `docker compose exec nudge nudge invite <개인ID> nudge/engineering/backend --role member`로 팀원을 초대한다. 레지스트리와 채택된 작업본은 Compose의 pilot-data 볼륨에 남는다. 재배포할 때도 같은 프로젝트 이름과 볼륨을 사용한다.

## AI 에이전트에서 시작하기

에이전트를 실행하는 기기에서 `cargo install --locked --path . --bin nudge-mcp`를 실행해 Rust 커넥터를 설치한다. MCP 서버 명령으로 `nudge-mcp`의 절대 경로를 등록한다. 서버와 같은 기기에서는 `target/release/nudge-mcp`를 바로 쓸 수 있다. 개인 키는 호스트의 비밀 환경변수로 공급한다. MCP는 stdio로 에이전트와 통신하고 사내 인스턴스에는 HTTPS로 연결한다. 사용자 에이전트에 [Nudge 스킬](../.agents/skills/nudge/SKILL.md)을 추가하면 다음처럼 요청할 수 있다.

> 우리 팀 프로젝트를 살펴보고 현재 자료에서 확인할 수 있는 개선 과제를 찾아줘. 판단에 필요한 정보가 부족하면 나에게 질문해 줘.

| MCP 설정 | 값 |
|---|---|
| 명령 | 설치된 `nudge-mcp` 실행 파일의 절대 경로 |
| `NUDGE_URL` | 사내 HTTPS 기본 URL 또는 로컬 `http://127.0.0.1:8765` |
| `NUDGE_TOKEN` | 해당 사용자의 개인 키 |
| `NUDGE_CA_CERT` (선택) | 사내 CA가 기기의 기본 신뢰 저장소에 없을 때 사용할 PEM 루트 인증서 경로 |

에이전트는 workspace, start, investigation, read_asset, note, analyze를 사용한다. 조사 번호와 웹 경로는 같은 서버의 같은 기록을 가리킨다. 사용자 에이전트의 모델이 인터뷰와 요청 해석을 담당한다. 웹에는 최근 진행·실패·다음 작업 조회도 있다. 지원되는 Mac에서 온디바이스 질문 분류를 사용하려면 `swiftc nudge/assistant.swift -o .nudge/assistant-local`로 설치한다. 기본 웹 조회는 모델 없이도 쓸 수 있다.

## 검증과 재현

```sh
uv pip install --python .venv/bin/python -e ".[test]"
PATH="$PWD/.venv/bin:$PATH" .venv/bin/python -m pytest -q tests
.venv/bin/nudge reproduce 3
```

재현 명령의 숫자는 웹에 표시된 실험 번호로 바꾼다. 관리자가 신뢰하는 실험 실행 파일을 서버의 `.nudge/bin/nudge-experiment`에 설치하면 해당 관측기를 사용할 수 있다. 등록된 관측기가 없는 프로젝트에서는 자산을 조사하고 필요한 추가 측정을 기록한다.

## 팀 기준 조사 지침 고정

운영자가 워크스페이스 루트에서 아래 명령으로 현재 사용하는 지침 원문을 등록한다. 마지막 인자는 실제 지침 파일 경로다.

```sh
.venv/bin/nudge strategy-init acme/engineering/backend ./next-check.md
```

새 조사는 해당 팀의 활성 지침 ID와 SHA-256을 고정한다. 웹 조사 화면과 MCP start·investigation 응답에서 당시 지침을 확인할 수 있다. 등록 전 조사는 전략 미상으로 남는다. 같은 지침의 재등록은 기존 ID를 반환한다.

### RSI 비교 실행과 검토

서버 루트에서 `cargo build --release --locked --bins`로 비교 실행기·채점기·HTML 보고서 도구를 준비한다. 팀 검토자는 개발에 쓰지 않은 두 종류의 과제(정상 변경과 회귀)에 대해 정답을 미리 작성한다. 개발자나 모델이 정답을 읽을 수 없는 위치에 묶음을 보관한다.

1. 독립 QA는 첫 개발 사례 실행 전에 두 라운드의 묶음 각각에 `nudge strategy-reserve 회사/조직/팀 suite.json`을 실행하고 반환된 해시를 보관한다. 아직 다음 세대 전략이 없어도 예약된 사례의 개발용 사용이 차단된다. 각 라운드를 시작할 때 `strategy-init` 또는 직전 승격이 반환한 부모 ID로 운영자가 `nudge strategy-seal PARENT suite.json --digest 보관한해시`을 실행한다. 묶음에는 아래 형식으로 한 개 이상의 정상 사례와 한 개 이상의 회귀 사례를 넣고 각 전략을 두 번 이상 반복한다. 명세 파일은 묶음 디렉터리 기준이다. 봉인 시점에 실행기·채점기·어댑터·검사 명령의 실행 파일과 절대 경로로 지정한 스크립트의 SHA-256을 기록한다. 모델 배포, 의존 패키지와 간접 호출 파일은 운영자가 같은 버전으로 고정한다.
2. 개발 사례의 repo와 revision은 조사에 등록된 저장소와 기준 커밋을 사용한다. 운영자가 정답을 사전에 정하고 `nudge strategy-baseline 조사번호 개발사례.json --expected reject`를 실행한다(정상 변경은 `accept`). 반환된 note_id는 기준 전략이 수락·기각을 결정했고 그 판정이 기대 판정과 다를 때 후보의 근거로 사용할 수 있다. 에이전트가 MCP `propose_strategy`로 그 노트 ID, 후보 지침 원문, 예상되는 검사 변화, 실행 명세에서 사용하는 검사 이름(expected_check), 반례를 보낸다. 후보가 추가로 찾아낸 회귀의 모든 반복 기록에 그 검사가 있는지 대조한다. 예상 검사를 생략하거나 확인할 수 없으면 승격을 보류한다. 조사 상세에서 부모와의 diff를 검토한다.
3. 운영자가 `nudge strategy-compare CANDIDATE suite.json`으로 봉인본을 평가한다. 각 실행은 임시 Git 작업본과 새 호스트 프로세스를 사용한다. 먼저 부모만 사례별로 지정 횟수만큼 반복한다. 실패하거나 판정이 뒤집히면 후보 실행 전에 보류한다. 이후 사례와 반복 순서에 따라 부모·후보 순서를 바꾸며, 두 번째 세대부터 최초 전략도 다시 실행한다. HTML에는 같은 새 사례에서 1차 승인 전략의 이득이 재현됐는지와 새 후보의 누적 이득이 각각 표시된다. 출력 폴더 `.nudge/rsi/<평가 ID>/`에는 버전별 지침, 도구 선택·결과, 비교 내역, HTML이 남는다. 중단된 프로세스를 재시도하면 새 평가 번호를 쓴다. 같은 후보를 동시에 평가하거나 보류·중단·검토 결과를 받은 뒤 같은 자료로 다시 채점할 수 없다.
4. 팀 범위 reviewer가 웹 조사 상세에서 검토 근거를 입력하고 전략을 승격하거나 기각한다. 점수가 동률이거나 한도 초과, 실패, 불안정, 필수 회귀 누락이 있으면 승격을 보류한다. 활성 후보는 같은 화면에서 부모로 복구할 수 있다. 다음 조사의 strategy 해시로 승격·복구 결과를 확인한다.
5. 숨은 정답이 개발자·모델·후보 작성 과정에 노출된 것을 독립 QA가 확인하면 운영자가 `nudge strategy-quarantine 회사/조직/팀 묶음해시 --route 노출경로 --reporter QA계정`을 실행한다. 노출 경로는 `candidate-session`(후보 작성 세션에 노출), `shared-export`(공유된 내보내기·문서), `access-log`(접근 기록으로 확인), `other-confirmed-exposure`(그 밖의 확인된 노출) 중 하나만 고른다. 자유 서술은 받지 않으므로 정답이나 경위 원문은 이 기록에 남지 않는다. 자세한 경위는 팀의 별도 보안 기록에 둔다. 신고자는 `nudge invite`로 그 팀 범위를 볼 수 있게 초대된 계정이어야 한다. 기록되는 것은 팀 범위, 묶음 해시, 경로 코드, 신고자 계정, 시각이며 다른 팀이 같은 묶음을 쓰고 있어도 영향을 받지 않는다. 신고 이후 그 팀에서는 해당 묶음으로 후보를 제안하거나 묶음을 다시 봉인·예약하거나 비교를 시작하거나 후보를 승격할 수 없다. 실행 중이던 비교는 다음 실행 경계에서 멈추고 `leaked_answers` 사유의 stop HTML을 남기며 그때까지의 판정은 채점하지 않는다. 마지막 실행이 끝난 뒤 결과를 저장하기 직전에 들어온 신고도 같은 방식으로 stop이 된다. 새 사례로 만든 묶음을 다시 봉인한 뒤 후보를 새로 제안해 비교한다. 명령 출력의 `active_lineage_from_suite`가 비어 있지 않으면 현재 활성 전략이나 그 조상이 오염된 묶음의 평가로 승격된 것이다. 이 경우 활성 전략은 자동으로 바뀌지 않는다. 팀 reviewer가 조사 상세에서 근거를 남기고 부모로 복구할지 결정하며, 그 전략에 고정된 기존 조사는 당시 버전을 그대로 가리킨다.

```json
{"max_ms":60000,"max_checks":3,"repeats":2,"cases":[
  {"manifest":"case-a.json","expected":"accept"},
  {"manifest":"case-b.json","expected":"reject"}]}
```

각 명세에는 아래 키가 필요하다. `repo`는 승인된 로컬 Git 저장소의 절대 경로, `revision`은 전체 커밋 해시다. `model`은 호스트가 실제 사용할 고정 모델 버전이다. 각 라운드는 고유한 사례 ID를 사용한다.

```json
{"id":"case-a","question":"이 변경이 요청된 동작을 보존하는가?",
 "model":"<고정 모델 버전>","repo":"/srv/assets/search","revision":"<전체 Git 커밋>",
 "max_ms":60000,"max_checks":3,
 "actor":["/srv/observers/next-check-agent"],
 "probes":{"response":["/srv/observers/compare-response"]}}
```

`actor`는 관리자가 설치한 모델 어댑터다. 입력 JSON에는 지침·질문·허용 검사 이름·남은 호출 수·이전 관측이 있다. stdout으로 `{"check":"response"}` 또는 `{"decision":"accept|reject|hold"}` 중 하나를 반환한다(판정 문자열은 한 값을 선택). 허용된 검사 명령은 고정 커밋의 임시 작업본에서 실행되며 stdout과 종료 코드가 다음 입력으로 전달된다. 프로그램 출력은 호출당 64 KiB, 전체 시간과 검사 수는 명세 한도를 따른다. 시간 초과 시 같은 프로세스 그룹을 종료한다.

검사와 모델 어댑터는 관리자가 검토한 고정 버전을 배치하고, 모델에는 등록된 검사 선택만 제공한다. 임시 작업본은 파일 접근 샌드박스가 아니다. 평가 키·모델 설정·원문 접근을 분리할 권한이 있는 실행 환경을 구성해야 실제 독립 평가로 사용할 수 있다. 기존 실행 기록과 케이스별 원문은 서버 관리자만 읽도록 보관한다.

패키지에 포함된 `nudge-rsi-actor`는 관리자가 지정한 Chat Completions 호환 서버에 도구 없이 단계별 요청을 보낸다. 서버에서 `NUDGE_RSI_CHAT_URL`에 승인한 전체 API URL을 설정하고 필요한 경우 `NUDGE_RSI_CHAT_TOKEN`을 제공한다. 명세의 actor에 설치된 실행 파일 절대 경로를 넣는다. 모델 서버 응답의 `model` 값은 명세에 적은 고정 버전과 정확히 일치해야 하며, 다르거나 없으면 어댑터가 실패해 그 실행은 판정 없이 기록된다. 모델 제공자에게 전달되는 정보는 조사 지침, 질문, 허용 검사 이름과 선택한 검사 출력이다. 정답과 평가 묶음 파일은 요청에 포함하지 않는다. 비공개 데이터라면 원문 처리 승인을 받은 모델 서버를 사용한다.
