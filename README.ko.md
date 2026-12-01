# Nudge

[English](README.md) · 한국어

Claude Code나 Codex에서 회사 자산을 선택하고 개선할 점을 조사하면, Nudge가 근거와 다음 행동을 **HTML 파일 하나**로 정리합니다. 보고서를 받는 사람은 브라우저만 있으면 됩니다.

[**실제 보고서 열기**](https://aidendef.github.io/nudge/) · [동일한 실험 재현하기](docs/cases/report-overwrite/README.md)

공개 사례에서는 같은 파일명으로 두 번째 조사를 저장했습니다. 기존 보고서를 덮어쓰게 만드는 한 줄 변경을 실행하고, 파일 내용이 바뀐 것을 확인해 변경을 기각했습니다.

> src/search와 tests/search만 살펴봐 줘. 검색이 느려지는 원인을 판단할 근거가 있는지 확인하고, 부족하면 무엇을 측정할지 제안해 줘. 결과는 search-review.html로 저장해 줘.

설치 후 회사 프로젝트에서 이렇게 요청하면 됩니다. 결과 파일에는 관찰한 사실, 근거, 검증 결과와 다음 행동이 들어갑니다.

## 처음 한 번 설치하기

Git과 Rust의 Cargo가 설치된 macOS 또는 Linux 터미널에서 실행하세요.

```sh
git clone https://github.com/aidendef/nudge.git
cd nudge
./scripts/install-skill.sh claude   # Claude Code
# Codex 사용자는 대신 ./scripts/install-skill.sh codex
```

`command -v nudge-report`로 실행 파일의 위치를 확인하세요. 출력이 없으면 Cargo의 설치 경로(기본값 `~/.cargo/bin`)를 PATH에 추가하고 새 에이전트 세션을 여세요.

## 내 프로젝트 조사하기

1. 조사할 회사 프로젝트 폴더에서 Claude Code 또는 Codex를 엽니다.
2. 읽을 파일이나 디렉터리, 참고할 테스트 결과를 지정합니다. Claude Code에서는 `/nudge`, Codex에서는 `$nudge`로 스킬을 선택할 수 있습니다.
3. 원하는 파일 이름을 정해 첫 화면의 예시처럼 요청합니다. 경로는 실제 프로젝트에 맞춰 바꾸세요.

문제가 아직 모호하면 “최근 배포 사례를 나에게 한 가지씩 물어보고 조사해 줘”라고 시작해도 됩니다. 에이전트가 반환한 HTML 파일을 브라우저에서 열면 조사한 자산, 관찰한 사실, 근거, 검증 결과와 다음 행동을 볼 수 있습니다. 검증을 수행하지 않은 항목은 **미검증**으로 표시됩니다. 같은 이름의 보고서가 이미 있으면 새 이름을 지정하세요.

이 방식은 Nudge 서버나 MCP 접속 키 없이 동작합니다. 공유할 때는 보고서에 포함된 파일 경로와 측정 결과를 확인한 뒤 HTML 파일을 전달하세요.

## 팀과 함께 사용할 때

사내 서버와 MCP 연결을 준비하세요. 자동 실험의 승인·재현에는 관리자가 대상에 맞는 관측기를 서버에 설치해야 합니다. 여러 사람이 같은 조사를 이어서 검토하거나 권한별로 승인 이력을 공유하려면 웹 워크스페이스와 Rust MCP 커넥터를 연결할 수 있습니다. [사내 파일럿 설치·초대·MCP 연결 안내](docs/pilot.md)


## 저장소 구성

| 경로 | 내용 |
|---|---|
| `src/bin/` | HTML 보고서 CLI와 MCP 커넥터 |
| `src/main.rs` | 등록한 커밋의 자산 목록과 실험을 처리하는 Rust 엔진 |
| `.agents/skills/nudge/` | Claude Code와 Codex에서 사용하는 조사 스킬 |
| `nudge/` | 공유 워크스페이스 API, 웹 화면, 접근 권한 |
| `deploy/`, `scripts/` | 공유 워크스페이스의 배포·실행 도구 |
| `tests/` | 독립 실행 가능한 제품 검증 |
