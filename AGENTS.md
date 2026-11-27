# 티켓을 맡은 에이전트에게

이 저장소는 하수관로 CCTV 판독 지원 프로젝트 전용이다. Jira에서 티켓을 만들 때 프로젝트 키는 `SEWR`이며, 댓글·첨부·상태 변경 전에는 대상 티켓의 프로젝트가 `SEWR`인지 확인한다. 상위 에픽과 의존 관계의 양쪽 티켓도 모두 `SEWR`에 둔다. SWE의 Encore Moment(`EM`)는 별개 프로젝트다. [하수관로 전용 보드](https://hanyang-team-ldzgset2.atlassian.net/jira/software/projects/SEWR/boards/2)

1. README의 Jira 대응표에서 배정된 티켓 하나를 찾는다. 현재 진행 상태와 결정은 Jira에서, 재현 가능한 작업 입력과 산출물은 저장소에서 확인한다.
2. 티켓의 선행 작업과 입력이 충족되는지 확인한다. [인수표](docs/planning/source-register.md)와 [필드 사전](docs/planning/field-dictionary.csv)을 재사용한다. 협력업체 실자료가 확보되면 SEWR-6의 실제 셀 대응과 SEWR-7의 수기 기준 사례를 완성하고 [SEWR-8 착수 판단표](docs/planning/scope-decision.md)를 갱신한다. 공개·합성 프로필의 로컬 구현은 승인됐다. 고객 실자료로 검증하거나 납품할 때는 해당 사업 범위를 확인한다. 자료 미수령은 Jira에 필요한 자료, 제공 주체, 재개 조건으로 기록한다.
3. 티켓에 기재된 역할을 맡고 Jira를 In Progress로 전환한다. 이미 다른 담당자가 진행 중이면 별개 티켓을 선택한다. 브랜치는 `SEWR-5/field-dictionary`처럼 만들고 커밋 및 PR 제목에 실제 Jira 키를 넣는다. 기획 티켓은 명시된 문서 경로에서 작업한다.
4. SEWR-4에서는 [자료 인수 양식](docs/templates/source-register.md), SEWR-5에서는 [필드 사전 양식](docs/templates/field-dictionary.csv)을 복사해서 시작할 수 있다. 개인 정보, 원본 CCTV, 고객 대장·좌표·인수본은 승인된 자료 보관소에서 열고 Git에는 익명 참조와 재현 가능한 합성 예시만 둔다. 외부 연락을 보내는 일은 담당 창구에 넘긴다.
5. 작업 명세의 case_ids에서 지정한 [편집기 시험](docs/editor-acceptance.md)과 [납품 시험](docs/piperepair-field-workflow.md)을 연다. 기능별 검증에는 시나리오, 입력, 기대값, 실제값, 근거를 붙인다. 합성 시험과 실사 검증을 표시하고, 후보 0건·분석 실패·미검토·판독불가·미촬영을 각각 기록한다. 제품 전체의 원본 추적과 사람의 최종 판단이 이어지는지 확인한다.
6. PR에 산출물 경로와 인수 기준별 증거를 넣고 Jira에 PR 링크를 남긴다. 검토자가 확인한 결과와 후속 티켓에 넘길 입력을 남긴 뒤 Done으로 전환한다. 접근이 필요한 자료가 있으면 익명 참조 ID와 승인권자 역할을 적는다.

## 개별 배정문

> SEWR-<번호> 한 건을 맡아라. Jira와 docs/work-items.json에서 같은 작업 ID를 찾고 선행 티켓의 인수 결과를 읽어라. 티켓의 산출물을 지정 위치에 작성한 뒤, 인수 기준별 기대값과 실제값을 PR에 남겨라. 고객에게서 받아야 하는 자료는 확인 상태와 담당자를 남겨라. 후속 티켓 ID, 사용할 파일·판본, 미확인 항목을 인계하라.
