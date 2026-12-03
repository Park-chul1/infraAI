# 공개 하수관로 자료와 위치 지도

2026-12-03 확인. 판독 전에 사업 구역의 관로·맨홀을 대장에 미리 넣고, 위성영상 위에서 "어느 맨홀에서 어느 맨홀까지"인지 주변 지형과 함께 찾기 위한 자료 조사와 구현 범위다. 링크와 이용허락은 확인 시점 기준이며, 반입 전에 원 페이지의 표기를 다시 확인한다.

## 결론

| 질문 | 답 | 근거 |
|---|---|---|
| 전국 하수관로를 관로 단위(시점·종점 맨홀, 관경, 재질, 선형)로 공개 포털에서 받을 수 있나 | **받을 수 없다.** 하수관로·맨홀 도면은 지하시설물 공간정보로 일반 공개가 제한된다. 공공데이터포털·브이월드에는 통계·면(배수구역)·일부 점 시설만 있다. | 서울 열린데이터광장은 상수도 자료 설명에서 "관로 상세 제원은 국가안전보장 우려로 공개가 제한"된다고 밝힘 [서울 누수 현황](https://data.seoul.go.kr/dataList/OA-23117/S/1/datasetView.do). 서울 하수도 GIS는 지하시설물통합관리시스템 등 기관 간에만 제공 [서울시 하수도 GIS](https://news.seoul.go.kr/env/archives/747). 서울 하수도 현황은 통계만 개방 [하수도 및 부대시설 현황](https://data.seoul.go.kr/dataList/DT201004J060003/S/2/datasetView.do) |
| 그러면 관로 자료는 어디서 받나 | 사업 발주처(지자체 하수과·공단)에 계약 구역의 UIS 하수관로·맨홀 레이어(SHP/GDB)를 요청한다. 보안서약·반출 조건을 [인수표](source-register.md)에 기록한다. | [DB 운영계획](database-operations.md)의 "GIS 사본을 읽고 원본 키로 대조" 결정과 같음 |
| 공개로 미리 넣을 수 있는 것 | 일부 지자체가 개방한 점 시설(빗물받이·침투시설 등, CSV, EPSG:5186 TM 좌표, "이용허락범위 제한 없음")과 펌프장 현황(좌표 없음). 국토교통부 하수도 배수구역 SHP는 공공누리 4유형(상업적 이용·변경 금지)이라 참고용. | [서울 원형침투통 공간정보](https://www.data.go.kr/data/15134240/fileData.do) · [서울 침투측구 공간정보](https://www.data.go.kr/data/15134248/fileData.do) · [구미 하수맨홀펌프장 현황](https://www.data.go.kr/data/15129057/fileData.do) · [국토부 하수도 배수구역](https://www.data.go.kr/data/15129161/fileData.do) |
| 위성·항공 배경지도 | 브이월드 배경지도 WMTS(위성영상·일반·하이브리드, EPSG:3857). 공공누리 1유형(출처표시), 무료, 인증키 필요. 화면 표출 용도로만 쓰고 영상 타일을 내려받아 재배포하지 않는다. | [국토교통부 WMTS/TMS API](https://www.data.go.kr/en/data/3046388/openapi.do) · [배경지도 API](https://www.data.go.kr/data/15101104/openapi.do) · 브이월드 운영사의 "표출은 가능, 출처 표시 필요" 답변 [OSM 포럼](https://community.openstreetmap.org/t/vworld-kr-usage-in-osm/133041) |
| 키 없이 쓸 수 있는 지도 | OpenStreetMap 일반지도(ODbL 출처표시, 타일 정책상 대량 수집 금지). 위성영상은 아님. | — |

## 구현

| 기능 | 위치 | 동작 |
|---|---|---|
| GIS 반입 | `infraai/public_data.py` · 동작 `import_gis_assets` | GeoJSON(점=맨홀, 선=관로) 또는 CSV(X·Y 좌표 열, 관로는 시점·종점 맨홀 번호 열)를 받는다. 원 속성·원 좌표·좌표계를 `import_packet`으로 원본 행 보관, 제공기관·이용허락·주소를 판본의 `provenance`에 기록한다. 다른 출처의 같은 번호 시설은 덮어쓰지 않고 충돌로 보고한다. 이용허락은 공공누리 1~4유형, "제한 없음", "발주처 제공" 중 하나를 반드시 고르게 하고 2~4유형·발주처 자료에는 사용 제한 경고를 돌려준다. |
| 열 자동 대응 | `FIELD_CANDIDATES` | 관리번호·시점맨홀·종점맨홀·관경·관재질·연장·설치년도·심도와 UIS 표준 레이어식 열(FTR_IDN, STD_DIP, BYC_LEN, IST_YMD 등)을 찾는다. UIS 열 이름은 표준 문서를 대조하지 못한 후보이므로 실제 납품 자료의 데이터 사전으로 확인한다. 다르면 `fields`로 직접 지정한다. |
| 끝점 자동 연결 | `snap_m`(기본 1 m) | 시점·종점 맨홀 번호가 없는 관로는 선형 양 끝에서 가장 가까운 맨홀로 연결하고 `node_source=snapped_digitized_order`를 남긴다. 방향은 도면 작성 순서이므로 지도에서 "유하 방향 확인" 안내를 띄운다. |
| 좌표 변환 | `infraai/crs.py` | EPSG:5186·5185·5187·5188(GRS80 TM), 5179(UTM-K), 5174(Bessel, 7변수 변환), 4326을 표준 라이브러리로 WGS84 경위도로 바꾼다. PROJ 9 결과와 비교해 GRS80 계열 1 cm 이내, 5174는 15 cm 이내(시험 `tests/test_public_data.py`). 남한 범위 밖 결과는 X·Y 뒤바뀜이나 좌표계 오선택으로 보고 거부한다. |
| 위치 지도 | `/map?project=<사업 ID>` · `infraai/static/map.*` | 외부 라이브러리 없이 타일 지도 위에 관로(유하 방향 화살표)와 맨홀을 그린다. 관로를 누르거나 번호를 검색하면 시점→종점 맨홀, 연장·관경·재질·설치연도, 양 끝 좌표, 자료 출처를 보여주고 그 구간으로 확대한다. 좌표가 없어 못 그린 시설은 "위치 미확정"에 사유와 함께 나열한다. |
| 배경지도 중계 | `infraai/basemap.py` · `/tiles/<provider>/<z>/<x>/<y>` | 로컬 서버가 타일을 받아 넘긴다. 화면은 `default-src 'self'` 보안 정책을 유지하고 인증키는 브라우저·로그·Git에 나오지 않는다. 메모리 캐시 2,000장. |

## 브이월드 인증키 설정

1. [브이월드](https://www.vworld.kr)에 가입하고 오픈API 인증키를 발급받는다(무료). 서비스 URL은 `http://localhost`로 등록한다.
2. 둘 중 하나로 넣는다. 어느 쪽도 Git에 커밋하지 않는다.
   - 환경변수: `export INFRAAI_VWORLD_KEY=발급키`
   - 파일 `~/.config/infraai/map.json`: `{"vworld_key": "발급키", "vworld_referer": "http://localhost"}` (다른 경로는 `--map-config`)
3. `python3 -m infraai`를 다시 실행하면 지도 기본값이 위성영상이 된다. 키가 없으면 OpenStreetMap 일반지도만 나온다.

타일 주소 형식은 `https://api.vworld.kr/req/wmts/1.0.0/{key}/{Satellite|Base|Hybrid}/{z}/{y}/{x}.{jpeg|png}`이다. 이 개발 환경에서는 외부 타일 서버에 접속할 수 없어 실제 키로 타일을 받아 보는 시험은 하지 못했다. 키 등록 후 위성영상이 안 나오면 지도 하단 상태와 서버 응답(502 사유)을 확인한다.

## 남은 확인

- 첫 협력업체 사업의 발주처 GIS 열 이름·코드표(재질 코드 등)를 받아 `fields`와 코드 해석을 확정한다.
- 발주처 보안 자료는 로컬 SQLite에 원 좌표가 남는다. 사업 종료 시 반환·폐기 절차는 [DB 운영계획](database-operations.md)을 따른다.
- 배수구역 면 자료를 지도에 겹치는 기능은 4유형 조건(변경 금지) 검토 후 별도로 판단한다.
