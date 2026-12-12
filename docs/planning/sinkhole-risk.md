# 싱크홀(도로함몰) 위험 예측: 관로 대장 + CCTV 판독 결함

관로 대장 속성과 사람이 확정한 CCTV 결함으로 관로별 함몰 위험 점수·등급을 내고, 격자로 묶어 지도에 핫스팟을 표시한다. 함몰 이력이 쌓이면 같은 요인으로 로지스틱 회귀를 학습해 확률로 바꾼다. 코드는 [`infraai/risk.py`](../../infraai/risk.py), 시험은 [`tests/test_risk.py`](../../tests/test_risk.py)다.

> 기본 점수는 **초기 가중치로 계산한 조사 우선순위 참고값**이다. 사업 지역의 함몰 이력으로 검증하기 전에는 판정·납품 근거로 쓰지 않는다. 화면과 API 응답에도 같은 안내가 붙는다.

## 가져다 쓸 오픈소스 검토 (2026-12-03)

GitHub에서 "sinkhole susceptibility", "ground subsidence prediction", "sewer deterioration", "pipe failure prediction", "sewer pipe condition prediction"을 검색했다. 관로 속성으로 함몰을 예측하는 **유지 관리되는 오픈소스 모델은 없었다.** 결과는 별 0~4개의 과제·학위 저장소이고 대부분 라이선스가 없어 코드를 가져올 수 없다.

| 후보 | 라이선스 | 판단 |
|---|---|---|
| [asharifara/sewer-pipe-deterioration](https://github.com/asharifara/sewer-pipe-deterioration) 등 하수관 노후 RF 예제 | 없음 | 재사용 불가(저작권 기본 보호). 방법만 논문으로 참고 |
| [omuili/sinkhole-prediction](https://github.com/omuili/sinkhole-prediction), [yingqianzhang/water-pipes-failure-prediction](https://github.com/yingqianzhang/water-pipes-failure-prediction) | MIT | 지역·대상이 달라(플로리다 카르스트, 네덜란드 상수관) 코드 이식 가치 낮음 |
| [scikit-learn](https://github.com/scikit-learn/scikit-learn) RF·로지스틱, [LightGBM](https://github.com/microsoft/LightGBM) | BSD-3 / MIT | 선행연구가 쓴 도구. 서버 의존성을 늘리지 않으려고 이번에는 넣지 않았다. 학습 데이터가 수천 건을 넘으면 선택 설치로 붙인다 |
| [PySAL esda](https://github.com/pysal/esda) Getis-Ord Gi* | BSD-3 | 정의를 따라 표준 라이브러리로 직접 구현(`_getis_ord`). 코드 복사 없음 |

서버는 지금까지 표준 라이브러리만 쓰고 모델 추론만 선택 설치(`requirements-model.txt`)다. 위험 기능도 같은 원칙으로 넣었다.

## 근거 논문

| 논문 | 가져온 것 |
|---|---|
| [Kim et al. (2018), Natural Hazards 93(2)](https://ideas.repec.org/a/spr/nathaz/v93y2018i2d10.1007_s11069-018-3323-y.html) | 서울 하수관 속성 로지스틱 회귀(AUC 0.753). 요인 목록: 길이·연령·표고·심도·관경·경사·재질 |
| [이성열 외 (2022), 한국지반환경공학회논문집 23(4)](https://koreascience.kr/article/JAKO202210559542496.pdf) | 함몰점 → 최근접 관로 매칭, 불균형(1.13%) 처리, 층화 교차검증. RF·LightGBM AUC ≈ 0.85 |
| [Lee et al. (2023), Applied Sciences 13(17) 9714](https://mdpi.com/2076-3417/13/17/9714) | 학습 자료가 없을 때 쓰는 가중 위험지수. 중요도: 설치연도 > 관종 > 유지관리 이력 > … , 함몰 인접관 대부분 매설 1 m 미만 |
| [Park et al. (2022), Scientific Reports 12:20911](https://pmc.ncbi.nlm.nih.gov/articles/PMC9719511) | 100 m 격자 집계와 위험도 지도. 30년 이상을 노후로 봄 |
| [한상종·전성일 (2026), 상하수도학회지 40(1)](https://www.koreascience.kr/article/JAKO202614857639449.page) | FWD 공동 위험 지점 10곳 중 8곳에서 이음부 주변 공동·토사 유입을 CCTV로 확인 → 결함을 "토사 유실 경로"로 쓰는 근거 |
| [Laakso et al. (2018), Water 10(9) 1239](https://mdpi.com/2073-4441/10/9/1239) | 완경사·장연장·44년 이후에 불량 증가 |

국내 선행연구는 관로 속성만 썼다. **CCTV 판독 결함을 요인으로 넣은 것이 이 제품의 차별점**이다.

## 계산

요인은 모두 0~1 값이고 모르면 `null`이다. 모르는 요인은 0(안전)으로 채우지 않고, 아는 요인끼리 가중치를 다시 나눈다. 채워진 가중치 비율은 `coverage`로 돌려준다.

| 요인 | 가중치 | 값 | 입력 |
|---|---|---|---|
| `cctv_structure` CCTV 구조 결함 점수 | 0.25 | 최근 조사의 결함별 구조 점수 최댓값 ÷ 70(5등급 하한), 가점은 `score_parent`로 합산 | 관측 `structure_score` |
| `soil_path` 토사 유실 경로 결함 | 0.20 | 파손(BK)·이음부(JD, 이음부이탈·단차)·침입수·토사(DS, 토사퇴적)·변형/침하가 있으면 1 | 관측 `code`, 사업 코드표 `code_labels`의 명칭 |
| `age` 경과 연수 | 0.20 | 10년 0 → 40년 1 | 대장 `installed_on` |
| `material` 재질 | 0.10 | 흄·콘크리트 0.8, 도관 0.7, 주철 0.4, PVC·PE 0.3 | 대장 `material` |
| `diameter` 관경 | 0.10 | 300 mm 0 → 1000 mm 1 | 대장 `diameter_mm` |
| `shallow` 얕은 매설 | 0.10 | 3 m 0 → 1 m 1 | 관로 `depth_m`(GIS 반입 `심도`·`관심도`) |
| `slope` 완경사 | 0.05 | 2% 0 → 0.2% 1 | 관로 `slope_pct`(GIS 반입 `구배`·`경사`) |

* 점수 → 등급: 0.2 / 0.4 / 0.6 / 0.8 경계로 1(낮음)~5(매우 높음).
* CCTV 요인은 사람이 저장한 관측만 쓴다. 검토 전 AI 후보는 넣지 않는다. 관측은 주행(run)을 거쳐 관로대장 번호(`asset_id`)와 조사일(`surveyed_on`)에 이미 묶여 있으므로 판독 결과에 따로 필드를 추가하지 않았다. 같은 관로의 조사가 여러 번이면 조사일이 가장 늦은 조사 하나를 쓴다. 조사일이 빠진 조사는 경고를 붙인다.
* 관측이 하나도 없는 주행은 "결함 없음"이 아니라 "아직 판독 안 함"으로 본다.
* 학습(`fit_sinkhole_model`): 함몰점에서 `max_distance_m`(기본 20 m) 안의 가장 가까운 관로를 양성으로 둔다. 양성·음성 관로가 각각 8개 이상일 때만 학습한다. 클래스 균형 가중 L2 로지스틱 회귀, 고정 시드 층화 k-겹(기본 5) AUC를 모델과 함께 저장한다. 모르는 요인은 학습 평균으로 채운다.
* 격자(`sinkhole-grid`): 관로 중점이 들어간 정사각 격자(기본 100 m)에 최고 위험값과 함몰 건수를 넣는다. 자기 포함 퀸 인접 Getis-Ord Gi* z ≥ 1.96이면 `hotspot`이다.

## 사용

| 무엇 | 방법 |
|---|---|
| 함몰 이력 반입 | `POST /api/projects/{id}/actions/save_subsidence_events` · `{"source": "출처", "events": [{"id", "lon", "lat", "occurred_on", "cause", "size_m"}]}`. 경위도는 WGS84 |
| 관로별 위험 | `GET /api/projects/{id}/sinkhole-risk[?as_of=YYYY-MM-DD&model=모델ID]` |
| 격자·핫스팟 GeoJSON | `GET /api/projects/{id}/sinkhole-grid?cell_m=100[&model=모델ID]` |
| 이력으로 학습 | `POST .../actions/fit_sinkhole_model` · `{"id": "logit-2026", "max_distance_m": 20, "folds": 5}` |
| 지도 | `/map?project={id}&risk=1` 또는 왼쪽 **싱크홀 위험 보기**. 관로 색 = 등급, 칸 = 격자, 점선 = 핫스팟, 삼각형 = 함몰 이력 |
| 합성 예시 | [`examples/sinkhole_risk`](../../examples/sinkhole_risk/README.md) |

## 남은 일

1. 함몰 이력 자료 확보: 국토교통부 지하안전정보시스템, 서울시 도로함몰 공개 자료 등에서 받을 수 있는 범위·이용허락을 [인수표](source-register.md)에 기록한다. 아직 확인하지 않았다.
2. 실제 사업 지역에서 기본 지수와 학습 모델의 AUC를 비교하고 가중치를 갱신한다.
3. 토사 유실 경로 코드표를 사업별 코드판과 대조한다. 기본값은 저장소의 `DEFAULT_CODE_LABELS`·`FIELD_ITEMS`에 있는 명칭만 썼다.
4. 같은 관로 재조사가 쌓이면 결함 유형별 마르코프 노후 곡선(강병준 외 2023, Jimenez-Roa et al. 2023)을 추가한다.
5. 지하수위·연약지반 등 지질 요인은 자료를 받은 뒤 격자 요인으로 붙인다.
