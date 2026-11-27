# 로컬 판독 프로토타입 실행

Python 3.10 이상과 WebM 재생이 가능한 데스크톱 브라우저를 사용한다. 저장소 루트에서 실행한다.

```sh
python3 -m infraai --port 8765
```

[판독 작업대](http://127.0.0.1:8765/) · [새 사업과 자료 등록](http://127.0.0.1:8765/intake)

**첫 실행**에 6초짜리 합성 영상, 관로 한 개, 사람이 검토할 고정 결함 후보 한 건이 생성된다. 영상의 프레임 번호는 장면 복귀를 확인하는 용도다. 데모는 실제 지하 시설 또는 모델 추론 결과를 담고 있지 않다. 같은 DB로 재시작하면 작성한 결과를 유지한다.

## 한 건 판독하기

1. 데모에서 영상을 재생하거나 원하는 장면으로 이동한다. 판독자 이름과 결함 코드를 입력해 수동 관측을 저장한다. 사진 반출 허용은 자료 사용 범위에 맞게 선택한다.
2. AI 후보의 근거 장면을 확인하고 채택·수정·기각·보류 중 하나를 기록한다. 실제로 본 범위만 검토 구간으로 표시한다. 후보 기각과 미검토를 구별한다.
3. 판독본을 제출하고 다른 검수자 이름으로 승인·조건부 승인·반려·재촬영을 기록한다. 미검토나 불탐 사유가 있으면 검수 결과에 남긴다. 제출 후 변경한 데이터는 다음 개정으로 제출한다.
4. 승인 개정에서 ZIP을 받는다. 집계와 상세 관측, 근거 시각, 동봉 파일 목록·SHA-256을 대조할 수 있다. 외부 영상의 반출 권한과 실제 동봉 여부는 별도다. 일반 사용자 영상은 로컬 파일 참조로 관리하며 다시 열 때 브라우저에서 선택한다. 현장 납품 양식은 협력업체와 별도로 검증한다.

## 우리 대장으로 새 사업 열기

1. **사업·자료 등록** 화면에서 새 사업 ID를 만든다. CSV의 첫 행은 원본 헤더다. 원본 ID·판본·표명과 UTF-8(BOM 포함 가능) 또는 CP949를 선택한다. 프로토타입의 CSV 한 파일 상한은 512 KiB, 10,000개 자료행, 256개 열이다. 같은 파일을 같은 판본으로 다시 넣었을 때 결과를 확인할 수 있다. 원본 JSON으로 여러 표와 부모 행을 함께 반입할 수도 있다.
2. **원본 열 매핑**에서 원문 헤더와 논리 필드, 단위와 코드 해석을 등록한다. 미리보기에서 `00017`, 빈 칸, 누락된 열과 미등록 코드를 확인한다. 매핑 정의를 바꾸면 새 판본을 사용한다. 미리보기 결과를 확인한 후 시설을 등록하고, 원본 표·행을 연결한다.
3. **영상 주행**에서 조사 회차·방향·촬영일·거리계 영점을 기록한다. 동일 주행의 분할 파일들은 함께 선택하고 판독불가 구간은 거리계 영점에서 잰 거리로 입력한다. 업무상 반출 허가를 확인한 경우에만 캡처 사진 동봉을 선택한다. 작업대에서는 목록의 영상에 같은 로컬 파일을 연결해 판독한다.
4. 공개 CSV 읽기 시험에 뉴욕시 환경보호국 빗물받이 대장의 `unitid` 열 4행을 사용했다. 관측 영상·좌표는 시험 대상에 포함하지 않았다. 다른 자료로 반복할 때는 선택한 열, 행수, 파일 해시를 함께 기록한다. [공공데이터 원본](https://data.cityofnewyork.us/Environment/NYCDEP-Citywide-Catch-Basins/2w2g-fk3i)

## RunPod에서 학습한 모델로 영상 분석하기

모델이 설정된 작업공간에서는 **영상 모델 분석 → 이 영상 분석**을 누른다. 기본값은 초당 1프레임, 점수 0.25다. 완료 후 **후보**에서 장면을 누르면 원본 위치와 점수·상자를 볼 수 있다. `REVIEW`는 사람에게 보여 줄 미분류 영역이다. 채택하려면 수정 채택에서 실제 결함 코드를 입력한다. 후보가 없는 프레임과 구간도 수동 판독 대상이다.

| 체크포인트 | 표시 결과 | 식별 방법 |
|---|---|---|
| 단일 클래스 검토영역 RT-DETRv2-L · 야간 학습 epoch 4 EMA | `REVIEW` 상자와 점수 | `4f9523bfb0ee…` |
| 11종 RT-DETRv2-L · best23 EMA | 학습 순서에 따른 11개 결함 코드의 후보 | `be6beb74be98…` |

설정은 체크포인트 전체 SHA-256과 모든 가중치 이름·크기를 확인한 뒤 이 체크아웃의 `private/model.json`에 저장된다. 가중치는 로컬 파일을 참조한다. 새 컴퓨터에서는 FFmpeg를 설치하고 아래와 같이 검증된 가중치를 한 번 지정한다. 아래는 CPU용 예시다. CUDA를 쓰는 경우 해당 기기에 맞는 PyTorch 빌드를 사용한다.

```sh
python3.12 -m venv .venv-model
.venv-model/bin/python -m pip install -r requirements-model.txt
python3 -m infraai.model_config /path/to/candidate-ema.pth --python .venv-model/bin/python
python3 -m infraai
```

11종 채택본을 설치하려면 같은 명령에서 해당 학습의 원본 `checkpoint0022.pth`를 지정한다. 사전학습 COCO 가중치나 다른 실험 파일은 식별 검사를 통과하지 않는다. 아래 명령은 설정된 모델로 모든 프레임을 분석하는 실행 예시다. 별도 서버를 동시에 띄울 때는 다른 포트를 지정한다.

```sh
python3 -m infraai --device cpu --sample-fps 0 --threshold 0.25
```

분석 버튼은 등록된 원본을 같은 컴퓨터의 서버 임시 파일로 전달한다. 서버는 원본 SHA-256을 대조하고 추론한 후 정상 종료·실패 시 임시 파일을 정리한다. 모델 작업은 한 번에 한 건 실행하고 두 건까지 접수한다. 파일당 2 GiB, 분석당 후보 5,000건이 상한이다. 상한을 넘으면 실패로 표시하며 부분 결과가 승인 흐름으로 넘어가지 않는다. 이미 완료한 동일 분석은 기존 결과를 사용한다. 이 구현은 클라우드 Pod를 시작하거나 영상 파일을 외부로 전송하지 않는다.

## 외부 모델·OCR 후보 직접 등록

모델이나 OCR 엔진이 출력한 후보는 프로젝트의 `save_candidate` 액션으로 넘긴다. 매 요청 전 GET 응답에서 현재 프로젝트 판본을 읽고, 같은 프로젝트의 주행 ID·영상 ID를 사용한다. 아래 예제는 합성 데모에 두 번째 검토 후보를 추가한다. 같은 후보 ID와 같은 내용을 재전송해도 중복 생성되지 않는다. 409를 받으면 최신 판본을 다시 읽고 다른 사람의 변경을 확인한다.

```python
import json
from urllib.request import Request, urlopen

project = "http://127.0.0.1:8765/api/projects/demo"
with urlopen(project) as response:
    revision = json.load(response)["revision"]
candidate = {
    "id": "example-model-output-2", "kind": "defect",
    "model_version": "example-fixture-v1", "run_id": "run-forward",
    "proposal": {"code": "CL", "notes": "판독자가 확인할 합성 후보"},
    "evidence": [{"media_id": "media-demo", "time_ms": 1700, "frame": 17}],
}
request = Request(project + "/actions/save_candidate",
                  data=json.dumps({"expected_revision": revision, "payload": candidate}).encode(),
                  headers={"Content-Type": "application/json"})
with urlopen(request) as response:
    print(json.load(response)["result"]["status"])
```

OCR 후보에는 `kind="ocr"`, 자막 원문 `raw_text`, 화면 영역 `region`, 교정 대상별 제안 값 `proposal`을 사용한다. 판독자가 어떤 필드를 채택했는지는 원본 자막과 별도로 기록한다.

## 데이터와 운영 범위

이 버전은 한 컴퓨터의 루프백 인터페이스에서 동작한다. 기본 DB는 `~/.local/share/infraai/review.sqlite3`다. 프로젝트를 수정하면 각 판본의 전체 상태를 SQLite에 보관하므로 장시간 조사나 다수 사진의 저장 용량은 현장 자료로 측정해야 한다. 사용자 이름은 로컬 검수 절차를 시연하는 역할 값이다. 운영자 인증, 실제 고객 권한 관리, 다기관 PostgreSQL/PostGIS·객체 저장소 배포는 [운영 계획](planning/database-operations.md)을 따른다. 별도 실험은 `--db /별도/경로/review.sqlite3`로 분리한다. 수동 재생은 브라우저에서 로컬 영상을 열고, 모델 분석을 요청하면 같은 컴퓨터의 서버가 임시 사본을 읽는다. 저장한 캡처와 모델의 후보·근거는 SQLite에 보관한다.

실행 중인 저장소도 SQLite 백업 API로 일관된 사본을 만들 수 있다. 아래는 로컬 저장소와 동봉 합성 영상을 사용하는 복원 절차다. 같은 이름의 기존 백업을 덮어쓰지 않는다. 외부 원본 영상·별도 관리 파일은 담당자가 따로 보관하고 복원 후 같은 파일을 연결한다.

```sh
python3 -m infraai --backup ./review-backup.sqlite3
python3 -m infraai --db ./review-backup.sqlite3 --port 8766
```

## 재현 명령

```sh
python3 -m unittest discover -s tests -v
python3 docs/planning/fixtures/check_public_scores.py
python3 -m infraai.validation docs/planning/fixtures/paired-review.json
```

마지막 명령은 합성 기준 개소와 수동·보조 판독 결과를 비교한다. [실증 지표와 분모](planning/field-validation.md)에 현장 실측과 구분하는 규칙을 기록했다.

## 다음 담당자의 검증 순서

| 담당 | 받아야 하는 자료 | 완료 판단 |
|---|---|---|
| 데이터 담당 · SEWR-6 | 사용 허가를 받은 대장·원천 DB의 익명 표본, 코드표, 실제 제출 양식 한 판본 | 필수 원본 열과 납품 셀을 한 행씩 연결하고 빈값·0·미상과 미정 코드의 처리에 합의 |
| 판독자·검수자 · SEWR-7·8 | 같은 관로의 양방향 영상, 거리 영점, 사진, 수기 승인본 | 영상 시각·본·결함·사진을 같은 물리 개소로 확인하고 시험 범위를 기록 |
| 출력 담당 · SEWR-16·17 | 해당 판본의 본별 점수표와 발주처 수신 프로그램 | 입출력 열·코드·개소·점수·반올림 검산 후 독립 수신 환경에서 증거를 재생 |
| 독립 검증자 · SEWR-18 | 독립 기준 판독, 판독시간, 촬영 연장과 불탐 구간 | 동일 조사 단위의 누락·오탐·수동 회복·분/100 m를 기록하고 기준본 분모를 공개 |
