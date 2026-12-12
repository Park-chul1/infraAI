# 사내 서버로 운영하기 (PC 한 대 + PostgreSQL)

판독 PC 한 대를 서버로 두고, 같은 사무실 네트워크의 다른 PC는 브라우저로 접속하는 구성이다. 모델 추론은 서버 PC의 GPU로 실행하고, 데이터는 PostgreSQL에 저장한다.

```
[동료 PC 브라우저] ──http://서버IP:8765──▶ [서버 PC: python3 -m infraai --host 0.0.0.0]
                                                 │  접속 토큰 확인
                                                 ▼
                                   [PostgreSQL (docker, 127.0.0.1:5432 전용)]
```

- DB 포트는 서버 PC 안에서만 열린다. 동료는 웹 화면으로만 접근한다.
- 모든 요청에 팀 접속 토큰이 필요하다. 처음 접속할 때 `/login`에서 한 번 입력하면 브라우저 쿠키로 유지된다.
- 저장 구조는 SQLite와 같다. 사업별로 저장할 때마다 전체 판본 한 줄을 추가하고, 두 사람이 같은 사업을 동시에 고치면 뒤에 저장한 사람이 "다시 불러오기" 안내(409)를 받는다.

## 1. 한 번만 하는 설치

저장소 루트(`~/sewer_survey_project/InfraAI`)에서 실행한다.

```sh
git pull
cp deploy/.env.example deploy/.env        # 비밀번호와 토큰을 바꿔 적는다. Git에 올리지 않는다.
docker compose -f deploy/docker-compose.yml --env-file deploy/.env up -d
PY=$(python3 -c "import json;print(json.load(open('private/model.json'))['python'])")  # 모델용 Python
$PY -m pip install -r requirements-server.txt
```

모델이 설정돼 있으면 `python3 -m infraai`가 모델용 Python으로 다시 실행되므로 psycopg는 그 Python에 설치한다. 모델 없이 쓰면 `python3 -m pip install -r requirements-server.txt`.

`deploy/.env`의 `INFRAAI_DATABASE_URL` 비밀번호는 `INFRAAI_DB_PASSWORD`와 같아야 한다. 토큰은 16자 이상이다. 예: `python3 -c "import secrets;print(secrets.token_urlsafe(24))"`

## 2. 기존 SQLite 자료 옮기기

```sh
set -a; . deploy/.env; set +a
$PY -m infraai.migrate ~/.local/share/infraai/review.sqlite3 "$INFRAAI_DATABASE_URL"
```

모든 사업의 모든 판본을 그대로 복사하고 해시로 검증한다. 원본 SQLite 파일은 읽기만 한다. 대상 DB에 같은 사업이 있으면 덮어쓰지 않고 멈춘다.

## 3. 서버 실행

```sh
set -a; . deploy/.env; set +a
python3 -m infraai --host 0.0.0.0 --port 8765
```

실행하면 `사내 접속 http://192.168.x.x:8765/login` 주소가 출력된다. 동료에게 이 주소와 토큰을 전달한다. Ubuntu 방화벽을 쓰면 사무실 대역만 연다: `sudo ufw allow from 192.168.0.0/16 to any port 8765 proto tcp`

PC를 켜면 자동으로 시작하게 하려면 `deploy/infraai.service`의 안내대로 systemd 사용자 서비스로 등록한다.

## 4. 백업

```sh
docker compose -f deploy/docker-compose.yml exec -T db pg_dump -U infraai -Fc infraai > backup-$(date +%F).dump
```

매일 한 번 cron으로 돌리고, 덤프 파일은 다른 디스크나 S3에 보관한다. 복원은 `pg_restore -d <URL> backup.dump`.

## 지금 구성의 한계

| 항목 | 현재 | 다음 단계 |
|---|---|---|
| 사용자 구분 | 팀 토큰 하나. 판독자·검수자 이름은 화면에서 입력 | 사용자별 계정, 역할(판독·검수·관리) 권한 |
| 통신 암호화 | 사내 http | 외부 접속이 필요하면 HTTPS 역방향 프록시(Caddy 등) |
| 영상 원본 | 각자 PC의 로컬 파일을 연결(해시로 확인) | 서버 공유 폴더나 객체 저장소에서 재생 |
| 저장 방식 | 사업 전체를 판본마다 JSON으로 저장 | 시설·조사·관측을 정규화한 테이블, PostGIS 좌표 ([DB 운영계획](planning/database-operations.md)) |

http 환경에서는 브라우저의 일부 보안 API가 꺼지므로, 화면 코드는 그 경우에도 동작하도록 대체 구현을 쓴다(관측 ID 생성, 영상 해시).
