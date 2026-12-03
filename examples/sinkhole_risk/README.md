# 싱크홀 위험 지도 예시

`seed.py`는 관로 96개, CCTV 조사, 함몰 이력 12건으로 된 **합성 사업** `sinkhole-demo`를 만든다. 실제 시설·사고가 아니다. 북동쪽 구역을 오래되고 파손이 많은 지역으로 만들었다.

```
python3 examples/sinkhole_risk/seed.py --db /tmp/infraai.sqlite3
python3 -m infraai --no-model --db /tmp/infraai.sqlite3
```

브라우저에서 `http://127.0.0.1:8765/map?project=sinkhole-demo&risk=1`을 연다. 관로 색은 위험 등급, 격자 칸은 100 m 격자의 최고 위험, 점선은 핫스팟(Gi* z ≥ 1.96), 삼각형은 함몰 이력이다. 관로를 누르면 등급·반영된 요인 비율·최근 조사·주요 요인이 나온다.

계산 방법과 근거는 [싱크홀 위험 예측](../../docs/planning/sinkhole-risk.md)에 있다.
