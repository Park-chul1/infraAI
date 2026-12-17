<h1 align="center">
  <img src="docs/readme/inspection.svg" alt="infraAI · Sewer CCTV Inspection — 100 m 합성 관로의 상류 기준 42 m 지점" width="100%">
</h1>

<p align="center">
  <strong>하수관로 CCTV 판독·검수 작업대</strong><br>
  AI가 검토할 장면을 제안하고, 판독자가 확인한 결함을 위치·영상·사진과 함께 보고서에 담습니다.
</p>

<p align="center">
  <a href="docs/readme/infraai-demo.zip?raw=true"><strong>예시 보고서 받기 (ZIP)</strong></a> &nbsp;·&nbsp;
  <a href="#빠른-시작">빠른 시작</a> &nbsp;·&nbsp;
  <a href="#판독과-검수">판독과 검수</a> &nbsp;·&nbsp;
  <a href="docs/local-prototype.md#runpod에서-학습한-모델로-영상-분석하기">AI 모델 연결</a> &nbsp;·&nbsp;
  <a href="#기술-문서">기술 문서</a>
</p>

<table>
  <tr>
    <td width="46%"><img src="docs/readme/frame-25.jpg" alt="합성 CCTV 영상 25번 프레임. 관로 오른쪽 아래에 그려진 균열" width="100%"></td>
    <td>
      <strong>보고서에서 42 m 지점의 균열 찾기</strong>
      <p>ZIP을 풀고 <code>report.html</code>을 여세요. 관로 <code>0007</code> 행의 <strong>영상 2.500초</strong>를 누르면 해당 장면으로 이동합니다. <strong>캡처</strong>를 누르면 판독에 쓴 사진이 열립니다.</p>
      <sub>합성 영상 · 10 fps · 프레임 25 · 결함 코드 CL</sub>
    </td>
  </tr>
</table>

## 빠른 시작

**Python 3.10 이상**과 WebM을 재생할 수 있는 데스크톱 브라우저를 준비하세요. 로컬 프로토타입은 Python 표준 라이브러리와 SQLite로 실행됩니다. 기본 데모에는 GPU나 모델 가중치가 필요 없습니다.

```sh
git clone https://github.com/Park-chul1/infraAI.git
cd infraAI
python3 -m infraai
```

[판독 작업대 열기](http://127.0.0.1:8765/) · [새 사업 등록](http://127.0.0.1:8765/intake) · [실행 및 백업 안내](docs/local-prototype.md)

처음 실행하면 6초짜리 합성 영상이 열립니다. **AI 후보** 탭에서 `CL` 행을 선택하면 위 장면으로 이동합니다. 이 후보는 모델을 실행하지 않고도 판독을 연습할 수 있도록 [미리 등록해 둔 예시](infraai/demo.py)입니다.

<details>
<summary><strong>합성 영상으로 사진이 포함된 보고서 만들기</strong></summary>

1. 영상 처음으로 돌아가 **검토 구간**의 **시작**을 누릅니다. 끝까지 재생한 뒤 **종료**를 눌러 확인한 범위를 기록합니다.
2. **AI 후보**에서 `CL` 행을 누르고 장면을 확인한 뒤 **채택 CL**을 선택합니다.
3. **관측 기록**에서 해당 행을 엽니다. **연속 결함·사분면·사진**에서 **반출 가능한 사진으로 프레임 저장**을 체크하고 **프레임**을 누른 뒤 **수정 저장**합니다.
4. **검수·납품**에서 **제출 전 판독 점검** 결과를 확인한 뒤 **현재 판본 제출**을 누릅니다. 데모에서는 제출자와 다른 검수자 이름을 입력하고 **승인**을 선택해 **결정 기록**을 누릅니다.
5. **판본 이력**에서 **납품 ZIP**을 받아 압축을 풉니다. `report.html`의 영상 링크와 사진을 대조합니다.

</details>

## 판독과 검수

**AI 후보가 없는 구간도 사람이 확인합니다.** infraAI는 후보별 판단과 실제로 확인한 영상 범위를 따로 기록합니다. 미검토 구간이 남으면 일반 승인을 차단합니다.

| 단계 | 작업대에서 하는 일 |
| --- | --- |
| [자료 등록](infraai/intake.py) | 원본 대장의 열을 관로·맨홀 정보에 연결하고, 같은 관로에 정주행과 역주행 영상을 등록합니다. |
| [후보 검토](infraai/static/triage.js) | RT-DETRv2-L이 제안한 후보를 채택하거나 수정하고, 기각 또는 보류할 수 있습니다. 판독자가 직접 찾은 결함도 프레임과 함께 저장합니다. |
| [검수](infraai/review.py) | 제출 시점의 관측과 근거를 보존합니다. 별도 검수자가 승인·조건부 승인·반려·재촬영 요청을 기록합니다. |
| [보고서 출력](infraai/exports.py) | 승인본에서 조사 보고서, 엑셀 집계표, 반출이 허용된 증거 자료와 파일별 SHA-256 목록을 ZIP으로 만듭니다. |

### 정주행과 역주행을 같은 위치로 맞추는 법

길이 100 m인 관로를 양쪽 맨홀에서 촬영하면 **정주행 42 m**와 **역주행 58 m**는 같은 지점입니다. infraAI는 원래 주행거리 58 m를 보존하고, 판독표를 정렬할 때는 상류 기준으로 환산한 `100 − 58 = 42 m`를 사용합니다. 방향이나 거리계 영점, 기준 연장, 주행거리가 불확실하면 사유와 함께 **위치 미확정**으로 분리합니다.

[거리 변환 규칙](docs/planning/bidirectional-npass.md) · [양방향 주행과 중복 결함 검증 예제](examples/bidirectional_npass/README.md)

<details>
<summary><strong>승인본 ZIP에 담기는 파일</strong></summary>

| 파일 | 용도 |
| --- | --- |
| `report.html` | 상류 기준 위치로 정렬한 판독표와 근거 영상 시각, 사진 확인 |
| `survey-report.html` | 관로 도식과 사진대장을 포함한 A4 조사 보고서 인쇄 및 PDF 저장 |
| `anomaly-summary.xlsx` | 이상항목, 관로별 요약, 관측 상세, 조사 범위, 위치 미확정 내역 확인 |
| `observations.csv` · `evidence.csv` | 관측 ID로 판독 기록과 해당 장면의 시각·프레임 대조 |
| `assets.geojson` · `gis/` | 좌표가 있는 시설의 위치를 GIS에서 확인 |
| `manifest.json` | 동봉 파일의 크기와 SHA-256 해시 대조 |

예시 ZIP에는 합성 영상을 동봉했습니다. 현장 영상은 외부 원본을 별도로 보관하고, 반출 권한이 있는 캡처만 포함합니다.

</details>

## 기술 문서

| 기능 | 구현 범위와 사용법 |
| --- | --- |
| [RT-DETRv2-L 추론](docs/local-prototype.md#runpod에서-학습한-모델로-영상-분석하기) | 11종 결함 코드 또는 미분류 검토 영역(`REVIEW`)을 제안합니다. [추론 환경](requirements-model.txt), FFmpeg와 별도 가중치를 설정한 뒤 **이 영상 분석**을 실행합니다. |
| [LiDAR·소나](docs/pointcloud.md) | 단면 변형, 관경 감소, 퇴적 높이를 계산해 CCTV 거리와 맞춥니다. [합성 입력](examples/pointcloud/)으로 시험할 수 있습니다. |
| [관로 위치 지도](docs/planning/public-sewer-data.md) | [지도](http://127.0.0.1:8765/map)에서 시설을 확인합니다. [도로함몰 위험 지도](http://127.0.0.1:8765/map?risk=1)의 [기본 점수](docs/planning/sinkhole-risk.md)는 조사 우선순위 검토용입니다. |
| [사내 서버](docs/server-setup.md) | 팀 접속 토큰과 PostgreSQL을 설정하고 기존 SQLite 자료를 이관합니다. [DB 운영·복구 계획](docs/planning/database-operations.md) |

발주처별 양식과 nPASS 재반입은 실제 수신 프로그램에서 추가 검증이 필요합니다. [현장 검증 기준](docs/planning/field-validation.md)에는 판독 누락 건수, 작업 시간, 근거 장면을 다시 찾은 비율을 측정하는 방법을 정리했습니다.

<details>
<summary><strong>설계 근거 · 인수 시험 · 팀 작업</strong></summary>

- **기획과 조사**　[설계 문서 목록](docs/planning/README.md) · [개발 계획](docs/development-plan.md) · [조사와 필드 근거](docs/research-handoff.md) · [기능 격차](docs/planning/feature-gap.md)
- **공개 자료**　[정부 기준 판본](docs/planning/public-reference-profile.md) · [국내 발주 5건](docs/planning/public-evidence.md) · [지방정부 조사 DB](docs/planning/public-inspection-dataset.md) · [점수 검산](docs/planning/reference-case.md)
- **현장 자료**　[자료 인수표](docs/planning/source-register.md) · [필드 사전](docs/planning/field-dictionary.csv) · [양식 매핑 초안](docs/planning/client-mapping.csv) · [착수 판단표](docs/planning/scope-decision.md)
- **검증**　[편집기와 오류 복구](docs/editor-acceptance.md) · [납품 시험](docs/piperepair-field-workflow.md) · [테스트 실행](docs/local-prototype.md#재현-명령)
- **협업**　[개발 보드](https://hanyang-team-ldzgset2.atlassian.net/jira/software/projects/SEWR/boards/2) · [작업 명세](docs/work-items.json) · [Jira 키 대응표](docs/jira-index.md) · [에이전트 지침](AGENTS.md) · [PR 양식](.github/pull_request_template.md)

첫 현장 인수 시험은 협력업체 한 곳의 허가된 사업 자료와 승인 양식 한 벌을 기준으로 합니다. 원본 열과 납품 셀을 대조하고 관로 한 구간의 수기 판독본을 확보한 뒤, 제품 책임자와 판독·검수 담당자가 [SEWR-8](https://hanyang-team-ldzgset2.atlassian.net/browse/SEWR-8)에 착수 여부를 기록합니다.

</details>

---

[MIT License](LICENSE) · [RT-DETRv2 소스 및 라이선스](infraai/_rtdetrv2/NOTICE.md)
