# infraAI
InfraAI

## 하수관로 CCTV 판독 지원

**로컬 프로토타입** 저장소 루트에서 `python3 -m infraai`를 실행하고 브라우저에서 `http://127.0.0.1:8765`를 연다. [실행·판독·백업 안내](docs/local-prototype.md)

RunPod에서 학습한 RT-DETRv2의 검토 후보를 보려면 작업대에서 **이 영상 분석**을 누른다. 새 체크아웃의 가중치·런타임 설정은 [모델 연결](docs/local-prototype.md#runpod에서-학습한-모델로-영상-분석하기)에 있다.

이 프로젝트의 목적은 사람이 하수관로 영상을 판독하고 그 판단을 증명할 수 있도록 돕는 것이다. AI 후보가 없는 구간도 원본에서 확인하고, 검수자는 납품표 한 행에서 판단에 쓰인 영상·사진까지 거슬러 갈 수 있어야 한다.

| 지금 필요한 것 | 위치 |
|---|---|
| 설계 문서 전체와 구현·검증 상태 | [설계 문서 목록](docs/planning/README.md) |
| 정·역주행 통합과 nPASS 호환 준비 | [설계·매핑](docs/planning/bidirectional-npass.md) · [실행 코드·SQL·테스트](examples/bidirectional_npass/README.md) |
| 현재 담당자, 진행 상태, 실제 선후행 관계 | [전용 Jira 보드](https://hanyang-team-ldzgset2.atlassian.net/jira/software/projects/SEWR/boards/2) |
| 협력업체 자료를 받으면 확인할 항목 | [자료 인수표](docs/planning/source-register.md) · [필드 사전](docs/planning/field-dictionary.csv) · [매핑 초안](docs/planning/client-mapping.csv) · [구현 착수 판단표](docs/planning/scope-decision.md) |
| 공개 자료로 바로 검산하는 항목 | [정부 판본별 기준](docs/planning/public-reference-profile.md) · [국내 발주 5건](docs/planning/public-evidence.md) · [지방정부 조사 DB 실측](docs/planning/public-inspection-dataset.md) · [점수 검산](docs/planning/reference-case.md) |
| 일정, 역할, 구현 경계, 착수·종료 조건 | [개발 계획](docs/development-plan.md) |
| LiDAR 점군·Sonar 단면 자료의 단면 변형·관경감소·퇴적 계산과 CCTV 거리 맞춤 | [점군·소나 처리](docs/pointcloud.md) · [합성 예시](examples/pointcloud/) |
| 공개 하수관로 자료 출처·이용허락, 위성지도에서 관로 위치 찾기 | [공개 자료와 위치 지도](docs/planning/public-sewer-data.md) · 실행 후 `/map` |
| 관로별 싱크홀 위험 등급, 격자 핫스팟, 함몰 이력 학습 | [싱크홀 위험 예측](docs/planning/sinkhole-risk.md) · 실행 후 `/map?risk=1` |
| 고객 DB 인수, 자산·조사·증거 관계, 격리·복구·반환 | [DB 운영계획](docs/planning/database-operations.md) |
| 판독 PC를 사내 서버로 쓰기 (PostgreSQL, 팀 토큰, 이관·백업) | [사내 서버 운영](docs/server-setup.md) |
| 기존 제품 대비 기능 격차와 이번에 메운 기능 | [기능 격차 점검](docs/planning/feature-gap.md) |
| PipeRepair·해외 제품·국내 공공서식, 89개 원본 열, 기능 요구사항 FR01~08 | [조사와 필드 근거](docs/research-handoff.md) |
| 실제 프로그램에서 빠졌던 납품 항목과 인수시험 | [카페 8건·영상 3편과 출력 시험](docs/piperepair-field-workflow.md) · [편집기 저장·오류 복구 시험](docs/editor-acceptance.md) |
| 담당 에이전트가 받을 입력·작업 범위·검증 예시 | [작업 명세](docs/work-items.json) · [Jira 키 대응표](docs/jira-index.md) |
| 브랜치·인수·PR 작성 방식 | [에이전트 지침](AGENTS.md) · [PR 양식](.github/pull_request_template.md) |

첫 납품 범위는 협력업체 한 곳의 실제 사업과 승인된 양식 한 벌이다. 자료가 들어오면 인수표에서 사용 허가·판본을 확인하고, 매핑 초안의 공개 서식 예시와 구분해 실제 셀 대응과 한 관로의 수기 기준 사례를 기록한다. 협력업체의 원자료와 수기 대조 결과를 확보하면 제품 책임자와 판독·검수 담당자가 [SEWR-8](https://hanyang-team-ldzgset2.atlassian.net/browse/SEWR-8)에 해당 업체의 현장 인수 시험 착수 여부를 기록한다.
