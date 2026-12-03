# GIS 자료 반입 예시

`synthetic-sewer-epsg5186.geojson`은 좌표·번호를 임의로 만든 **합성 자료**다. 실제 하수관로가 아니다.

1. `python3 -m infraai --no-model` 실행 후 `http://127.0.0.1:8765/map?project=demo`를 연다.
2. 왼쪽 **GIS 자료 반입**에서 이 파일을 고르고 자료 ID `synthetic-gis`, 제공기관 `합성 예시`, 이용허락 `공공누리 제1유형`, 좌표계 `EPSG:5186`으로 반입한다.
3. `SYN-P-002`는 시점·종점 맨홀 열이 없어 선형 양 끝 1 m 안의 맨홀(`SYN-MH-002 → SYN-MH-003`)로 자동 연결되고, 상세 창에 유하 방향 확인 안내가 붙는다.

발주처에서 받은 SHP는 QGIS에서 **레이어 내보내기 → GeoJSON, 좌표계는 원본 그대로**로 저장해 같은 방법으로 반입한다. 자료 출처·이용 조건은 [공개 하수관로 자료 조사](../../docs/planning/public-sewer-data.md)를 본다.
