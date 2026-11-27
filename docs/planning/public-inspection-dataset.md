# SEWR-6 · 더뷰크시 하수관로 CCTV 조사 레이어 실측

2026-11-27에 미국 아이오와주 더뷰크시의 ArcGIS REST 서비스 `Eng_Utilities/SanitarySewer_TroyVersion` 중 `ss CCTV Inspections`(35)를 익명 조회했다. `ssGravityMain`(22)이 시설 레이어이고 35는 그 레이어와 관계를 갖는 조사 선형 피처다. 전체 조회 응답은 **7,998행**이었다. 중복 촬영·중복 등록·키 결측을 제거한 고유 조사 횟수나 관로 수는 추가로 검증해야 한다. [시설과 조사 관계·필드 타입](https://maps.cityofdubuque.org/arcgisweb/rest/services/Eng_Utilities/SanitarySewer_TroyVersion/MapServer/35) · [시 GIS 관리 주체](https://www.cityofdubuque.org/144/Using-GIS)

## 질의 결과

`where=1=1`에서 ArcGIS `COUNT(필드)`로 SQL NULL이 아닌 행을 셌다. 문자열은 공백이나 유효하지 않은 참조를 포함할 수 있다. 비어 있지 않은 값이나 접근 권한, 재생 가능 여부까지 보증하지 않는다. 다음은 같은 조회 시점의 수치다.

| 원본 필드 | non-NULL 행 | 해석과 우리 사전의 사용처 |
|---|---:|---|
| FACILITYID | 7,762 | 자산 외부키 후보. 결측 236행은 별도 대조 대상으로 둔다. |
| CCTVID | 7 | 조사 외부키 후보. 조사 자동 병합이나 유일 제약에 사용하기 전에 검증해야 한다. |
| TVDATE | 7,925 | GIS의 TV Date 날짜 필드. 최솟값 1985-04-01 00:00:00 UTC, 최댓값 2026-10-30 19:05:18 UTC. 업무상 현지 시각 의미와 완료·승인은 별도 확인 대상이다. |
| StructuralRating / SRating | 1,377 / 1,194 | 같은 Structural Rating 표시명을 사용하나 각각 Double과 String이다. 출처키와 원본 자료형을 함께 보관한다. |
| OMRating / OpMaRating | 1,373 / 1,191 | O&M Rating 숫자·문자. 서로 겹치는 건수는 전체 통계에서 계산하지 않았다. |
| OverallRating / OvRating | 1,375 / 1,194 | Overall Rating 숫자·문자. 국내 단위구간 등급과의 대응 및 스케일 정의는 미확정이다. |
| TVVIDEO / TVSCHEMATIC | 3,824 / 3,431 | 외부 참조 문자열 필드 존재율을 확인하는 용도. 실제 값·경로·영상은 수집하지 않았다. |

날짜와 구조 평가값 중 하나 이상이 NULL이 아닌 피처를 OBJECTID 순서로 3행만 조회하고 시설 ID와 도형은 요청하지 않았다. 세 행 모두 세 종류의 숫자·문자 열이 함께 채워져 있었고, 구조 평가의 관측 빈도는 숫자 `0` 두 행·`6` 한 행이었다. 대응 문자에도 `"0"`·`"6"`이 있었다. 이 표본은 조건을 만족하는 첫 세 행이다. 원문 `0`만으로 정상·미상·검수완료를 부여할 수 없고 모집단의 등급 분포도 이 표본에서 추정할 수 없다. 거리나 크기는 이번 질의에 포함하지 않았다. 서비스의 지도 좌표 단위는 feet이며 등급 칼럼에는 단위가 공시되지 않았다. [서비스 메타데이터](https://maps.cityofdubuque.org/arcgisweb/rest/services/Eng_Utilities/SanitarySewer_TroyVersion/MapServer)

## 재현

세 조회 모두 읽기 전용 GET, `f=json`, `returnGeometry=false`다. 첫 조회는 전체 행수, 두 번째는 필드별 COUNT와 날짜 MIN/MAX, 세 번째는 비식별 표본의 합성 없는 원응답 대조용이다. 시의 갱신에 따라 건수가 달라질 수 있다. [전체 개수 질의](https://maps.cityofdubuque.org/arcgisweb/rest/services/Eng_Utilities/SanitarySewer_TroyVersion/MapServer/35/query?f=json&where=1%3D1&returnGeometry=false&returnCountOnly=true) · [표본 질의](https://maps.cityofdubuque.org/arcgisweb/rest/services/Eng_Utilities/SanitarySewer_TroyVersion/MapServer/35/query?f=json&where=TVDATE+IS+NOT+NULL+AND+%28StructuralRating+IS+NOT+NULL+OR+SRating+IS+NOT+NULL%29&returnGeometry=false&outFields=TVDATE%2CStructuralRating%2CSRating%2COMRating%2COpMaRating%2COverallRating%2COvRating&orderByFields=OBJECTID+ASC&resultRecordCount=3)

```python
import json
from urllib.parse import urlencode
from urllib.request import urlopen

layer = 'https://maps.cityofdubuque.org/arcgisweb/rest/services/Eng_Utilities/SanitarySewer_TroyVersion/MapServer/35'
fields = ['FACILITYID', 'CCTVID', 'TVDATE', 'StructuralRating', 'SRating', 'OMRating', 'OpMaRating', 'OverallRating', 'OvRating', 'TVVIDEO', 'TVSCHEMATIC']
stats = [dict(statisticType='COUNT', onStatisticField=f, outStatisticFieldName=f'HAS_{i}') for i, f in enumerate(fields)]
stats += [dict(statisticType=t, onStatisticField='TVDATE', outStatisticFieldName=t+'_tv') for t in ['MIN', 'MAX']]
params = dict(f='json', where='1=1', returnGeometry='false', outStatistics=json.dumps(stats, separators=(',', ':')))
with urlopen(layer+'/query?'+urlencode(params), timeout=60) as response:
    counts = json.load(response)['features'][0]['attributes']
print({f: counts[f'HAS_{i}'] for i, f in enumerate(fields)})
print(counts['MIN_tv'], counts['MAX_tv'])  # UTC epoch milliseconds
```

조회 당시 통계 JSON 응답의 SHA-256은 `92caafdd14c95e0bc5a033e92b754df3bbffff00e942294c59366442be19ae5b`다. 더뷰크시의 GIS 정식 파일 제공 절차에는 서명한 데이터 이용 약정이 필요하다. 공개 서비스의 조회 성공과 데이터 재배포 권한은 구별해, 여기에는 필드명·익명 통계·조회 조건만 기록한다. 표본 원행이나 시설 식별자·주소·좌표·첨부는 보관하지 않는다. 이 미국 사례는 D01/D02의 미연결 외부키·중복 표시명·숫자와 문자 원값 보존 시험의 입력 근거다. 국내 사업 필수 열, 국내 등급 매핑, 기관 납품 승인에 적용하려면 해당 사업 자료가 필요하다. [시 GIS 자료 제공 절차](https://www.cityofdubuque.org/1407/GIS-Data-Request)
