# infraAI
InfraAI

## 하수관로 CCTV 판독 지원

이 프로젝트의 목적은 사람이 하수관로 영상을 판독하고 그 판단을 증명할 수 있도록 돕는 것이다. AI 후보가 없는 구간도 원본에서 확인하고, 검수자는 납품표 한 행에서 판단에 쓰인 영상·사진까지 거슬러 갈 수 있어야 한다.

| 지금 필요한 것 | 위치 |
|---|---|
| 현재 담당자, 진행 상태, 실제 선후행 관계 | [전용 Jira 보드](https://hanyang-team-ldzgset2.atlassian.net/jira/software/projects/SEWR/boards/2) |
| 지금 시작할 두 작업 | [협력업체 자료 인수 목록](https://hanyang-team-ldzgset2.atlassian.net/browse/SEWR-4) · [공개 근거로 필드 사전 작성](https://hanyang-team-ldzgset2.atlassian.net/browse/SEWR-5) |
| 일정, 역할, 구현 경계, 착수·종료 조건 | [개발 계획](docs/development-plan.md) |
| 고객 DB 인수, 자산·조사·증거 관계, 격리·복구·반환 | [DB 운영계획](docs/planning/database-operations.md) |
| PipeRepair·해외 제품·국내 공공서식, 89개 원본 열, 기능 요구사항 FR01~08 | [조사와 필드 근거](docs/research-handoff.md) |
| 실제 프로그램에서 빠졌던 납품 항목과 인수시험 | [카페 8건·영상 3편과 출력 시험](docs/piperepair-field-workflow.md) · [편집기 저장·오류 복구 시험](docs/editor-acceptance.md) |
| 담당 에이전트가 받을 입력·작업 범위·검증 예시 | [작업 명세 16건](docs/work-items.json) · [Jira 키 대응표](docs/jira-index.md) |
| 브랜치·인수·PR 작성 방식 | [에이전트 지침](AGENTS.md) · [PR 양식](.github/pull_request_template.md) |

첫 납품 범위는 협력업체 한 곳의 실제 사업과 승인된 양식 한 벌이다. 자료 담당자는 자료 보유자와 접근 조건을 기록하고, 데이터 담당자는 공개 원본으로 필드 사전을 작성한다. 협력업체의 원자료와 수기 대조 결과를 확보하면 제품 책임자와 판독·검수 담당자가 [SEWR-8](https://hanyang-team-ldzgset2.atlassian.net/browse/SEWR-8)에 구현 착수 여부를 기록한다.
