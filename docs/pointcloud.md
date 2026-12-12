# LiDAR 점군·Sonar 단면 자료 처리 (기본형)

하수도협회의 LiDAR·Sonar 조사 계획에 맞춰, 3D/소나 자료를 같은 관로의 CCTV 주행과 거리로 맞춰 볼 수 있게 하는 **기본 처리 파이프라인**이다. 정밀 판정 알고리즘이 아니라 단면 지표를 계산하고 검토 후보를 만드는 데까지만 한다. 사람의 판단 없이 관찰(observation)이 되지 않는다.

## 입력

| 형식 | 확장자 | 읽는 방법 |
|---|---|---|
| LAS / LAZ | `.las` `.laz` | `laspy` (LAZ는 `lazrs` 백엔드) |
| PLY | `.ply` | ascii, binary little/big endian. 첫 요소가 `vertex`이고 `x y z` 속성이 있어야 함 |
| XYZ | `.xyz` `.txt` `.pts` `.csv` | 앞의 세 숫자 열을 x y z로 사용, 헤더·주석 줄은 건너뜀 |
| 소나 CSV | `.csv` (`distance_m` 열 포함) | 극좌표 `distance_m, angle_deg, range_m` (0°=오른쪽, 90°=위, 하류를 보고 반시계) 또는 직교 `distance_m, y_m, z_m` |

선택 의존성: `pip install -r requirements-pointcloud.txt` (numpy BSD-3, laspy BSD-2, lazrs Apache-2.0/MIT). 설치하지 않아도 작업대는 그대로 실행된다.

## 처리

1. 점군은 주성분(PCA) 축을 관로 축으로 보고 축 방향 거리(스캔 거리)를 구한다. 기본 0.25 m 단위로 단면을 자른다. 소나는 각 행의 `distance_m`가 단면이다.
2. 단면마다 원을 맞추고, 바닥 퇴적면을 빼고 다시 맞춘다(최대 3회).
3. 지표
   - `diameter_m` 마주보는 각도 쌍 직경의 중앙값
   - `ovality_pct` (Dmax − Dmin) / 기준관경 × 100, 보이는 벽면의 반경 최대·최소로 계산
   - `diameter_loss_pct` 공칭관경 대비 평균 직경 감소율 (공칭관경을 모르면 null)
   - `sediment_pct`, `sediment_m` 관저 근처 바닥면 높이 − 원의 관저 높이. 관저에 측정점이 없으면(예: LiDAR는 수면 아래를 못 봄) **null = 미측정**이고 0으로 쓰지 않는다
   - `coverage_pct` 10° 각도 구간 중 측정점이 있는 비율
4. 문턱값(기본 변형 5 %, 관경감소 10 %, 퇴적 10 %)을 넘는 연속 단면을 하나의 후보로 묶는다. 문턱값 2배 이상이면 `severity=high`. 제안 코드는 `변형`, `DS`(토사퇴적), `REVIEW`(관경감소)다.

## CCTV 주행과 거리 맞추기

`import_scan` 액션은 스캔을 자산에 붙여 `state.scans[스캔ID]`에 저장한다. 스캔의 `direction`(forward/reverse), `origin_known`, `start_offset_m`(스캔 시작점의 주행 원점 기준 거리)이 확인되면 각 후보에 상류 기준 위치 `position_m`과, 같은 관로의 CCTV 주행별 거리계 값 `cctv[].counter_m`을 넣는다. 확인되지 않으면 `position_status=unresolved`로 두고 추정하지 않는다. 납품표의 정·역주행 위치 규칙과 같은 방식이다.

```
POST /api/projects/<프로젝트>/actions/import_scan
{"expected_revision": 3, "payload": {
  "id": "sonar-2026-12-01", "asset_id": "pipe-1", "sensor": "sonar",
  "filename": "sample-sonar.csv", "file_base64": "...",
  "direction": "forward", "origin_known": true, "start_offset_m": 0,
  "nominal_diameter_m": 0.6, "thresholds": {"sediment_pct": 15}}}
```

- 공칭관경을 생략하면 자산 대장의 `diameter_mm`을 쓴다.
- 같은 ID·같은 바이트·같은 옵션은 변경 없음, 다른 내용은 거부한다(수정 자료는 새 ID).
- 요청 크기 상한(6 MiB) 때문에 큰 점군은 먼저 줄이거나 CLI로 분석한다.

## CLI

```
python3 -m infraai.pointcloud examples/pointcloud/sample-lidar.xyz --nominal-diameter 0.6
python3 -m infraai.pointcloud examples/pointcloud/sample-sonar.csv --nominal-diameter 0.6 --profile
```

## 합성 예시와 한계

`examples/pointcloud/`의 자료는 `make_samples.py`로 만든 **합성 자료**다(600 mm, LiDAR 6–7 m 변형 약 12 %, 소나 3–5 m 퇴적 20 %). 실사 검증 전이다.

알려진 한계: 곡관·맨홀 구간은 PCA 축 하나로 펴지지 않는다. LiDAR 수면 반사점은 분류로 먼저 걸러야 퇴적으로 읽히지 않는다. 소나가 수면 아래만 볼 때는 원 맞춤이 불안정할 수 있다. 박스형 관거는 원형 가정을 쓰지 않는 별도 처리가 필요하다. 후보를 관찰로 채택하는 화면은 아직 없다.
