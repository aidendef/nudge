# 팀별 목 타깃 프로젝트

각 팀 폴더 아래에 프로젝트별 하위 폴더를 둔다. 예를 들어 프론트엔드 프로젝트의 경로는 `mock/frontend/<project>/`이다. 아래 과제는 프로젝트를 고를 때 참고할 예시다.

## 대상 등록과 완료 판정

프로젝트를 추가하면 이 문서의 대상 목록에 팀, 경로, 원본 URL과 기준 커밋 또는 버전, 개선 목표, 전후 비교 명령, 기존 동작 확인 명령을 기록한다. 적용 결과는 변경 커밋 또는 패치와 전후 관측값으로 남긴다. 등록한 모든 프로젝트가 개선 목표와 기존 동작 검사를 통과하면 MVP를 완료한다. 빈 팀 폴더는 대상 수에 포함하지 않는다.

| 팀 | 프로젝트·고정 버전 | 관측과 기존 검사 |
|---|---|---|
| 백엔드 | [Flask 튜토리얼 3.1.2](../targets/backend/flask/target.toml) | 목록 응답의 메모리·내용·SQL 횟수, 튜토리얼 테스트 |
| SRE | [Prometheus 3.5.0](../targets/sre/prometheus/target.toml) | 합성 시계열의 오경보·발생·해제, 기존 promtool 규칙 테스트 |

[파일럿 시작 명령](../docs/pilot.md)이 이 두 외부 저장소를 고정 버전으로 준비한다.

## 폴더 목록

### 제품·사용자 경험

| 폴더 | 담당 팀 | 개선 과제 예시 |
|---|---|---|
| [product-management](product-management/) | 제품 기획·PM | 온보딩 완료율 집계 |
| [design-ux](design-ux/) | 제품 디자인·UX | 다단계 폼의 입력 오류 안내 |
| [accessibility](accessibility/) | 접근성 | 키보드만으로 결제 흐름 완료 |
| [technical-writing](technical-writing/) | 기술 문서 | 설치 가이드의 예제 명령 재현 |
| [localization](localization/) | 현지화 | 언어별 복수형과 날짜 표시 |

### 애플리케이션 개발

| 폴더 | 담당 팀 | 개선 과제 예시 |
|---|---|---|
| [frontend](frontend/) | 프론트엔드 | 검색 화면의 중복 렌더링 감소 |
| [backend](backend/) | 백엔드 | 목록 API의 중복 쿼리 감소 |
| [mobile](mobile/) | 모바일 | 오프라인 상태에서 작성한 초안 복구 |
| [desktop](desktop/) | 데스크톱 | 앱 재시작 후 작업 상태 복구 |
| [embedded-iot](embedded-iot/) | 임베디드·IoT | 모의 센서 연결 복구 |
| [integrations](integrations/) | 연동·API | 중복 웹훅 처리 방지 |

### 데이터·AI

| 폴더 | 담당 팀 | 개선 과제 예시 |
|---|---|---|
| [data-engineering](data-engineering/) | 데이터 엔지니어링 | 재처리 시 중복 적재 방지 |
| [analytics](analytics/) | 데이터 분석·BI | 집계 쿼리와 원본 건수 대조 |
| [ml-engineering](ml-engineering/) | 모델 개발·평가 | 고정 평가셋에서 분류 오류 감소 |
| [mlops](mlops/) | 모델 운영 | 모델 버전과 평가 결과 연결 |

### 인프라·운영

| 폴더 | 담당 팀 | 개선 과제 예시 |
|---|---|---|
| [platform](platform/) | 플랫폼 엔지니어링 | 서비스 템플릿으로 로컬 환경 기동 |
| [devops](devops/) | DevOps·릴리스 | 실패한 빌드의 산출물 배포 방지 |
| [sre](sre/) | 사이트 신뢰성 | 합성 지표로 경보 발생과 해제 확인 |
| [cloud-infra](cloud-infra/) | 클라우드·인프라 | 인프라 선언의 구성 일관성 검사 |
| [database](database/) | DB 운영 | 고정 데이터에서 조회 계획 개선 |
| [network](network/) | 네트워크 | 로컬 라우팅 설정 검증 |
| [finops](finops/) | 비용 관리 | 예제 청구 자료의 미분류 비용 감소 |

### 품질·보안·지원

| 폴더 | 담당 팀 | 개선 과제 예시 |
|---|---|---|
| [qa](qa/) | QA·테스트 자동화 | 간헐적으로 실패하는 회귀 검사 안정화 |
| [qc](qc/) | 품질 검수 | 검수 표본의 판정 누락 방지 |
| [security](security/) | 보안 | 로그의 민감 필드 마스킹 검증 |
| [privacy-compliance](privacy-compliance/) | 개인정보·컴플라이언스 | 합성 레코드의 보존 기한 검증 |
| [developer-experience](developer-experience/) | 개발자 경험 | 새 체크아웃의 첫 빌드 재현 |
| [customer-support](customer-support/) | 고객 기술지원 | 지원 사례의 진단 정보 누락 감소 |
