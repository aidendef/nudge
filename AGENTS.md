# Nudge 작업 규칙

고객 사용법은 README.md, 운영 절차는 docs/pilot.md에서 관리한다. 사업·MVP·EGM 설계 문서는 별도 비공개 저장소 aidendef/nudge_PRD에서 관리한다.

구현에는 저장소의 pstack 스킬을 사용한다. 시작할 때 .agents/skills/principle-sequence-verifiable-units/SKILL.md를 읽고 독립 실행 가능한 작업 하나를 선택한다. 완료 시 .agents/skills/principle-prove-it-works/SKILL.md에 따라 같은 입력으로 재현할 명령과 실제 관측 결과를 기록한다.

## GitHub 계정

이 저장소의 개발 작업에는 `aidendef`를 사용한다. 커밋 전 `git var GIT_AUTHOR_IDENT`와 `git var GIT_COMMITTER_IDENT`에서 `aidendef <22023130+aidendef@users.noreply.github.com>`을 확인한다. 원격 쓰기 작업은 해당 작업에 사용할 인증으로 `gh api user --jq .login`이 `aidendef`이고 원격 소유자도 `aidendef`일 때 진행한다. 다른 프로젝트와 공유하는 전역 계정 설정 대신 저장소별 Git 설정과 작업별 GitHub 인증을 사용한다.
