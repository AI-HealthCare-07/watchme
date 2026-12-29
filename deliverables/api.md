# API 명세서

- 기준: `app/routes.py`, `app/main.py`
- 방식: **서버 렌더링 HTML** (FastAPI + Jinja2). JSON API가 아니라 브라우저 폼 POST → `303 See Other` 리다이렉트(PRG 패턴)입니다. `/healthz`만 JSON.
- 요청 본문: `application/x-www-form-urlencoded` (HTML `<form>`)
- 인증: 없음. 경로의 `{token}`(랜덤 22자)이 곧 열쇠. 2단계에서 카카오 로그인은 "연결"용 선택 기능.
- 자동 문서(`/docs`, `/redoc`, `/openapi.json`)는 공개 서버라 꺼 둠.
- 오류는 모두 같은 안내 화면(`error.html`)에 상태 코드와 한 줄 메시지.

## 1. 공통

### 요청 제한 (IP별, 메모리 기반 `RateLimiter`)

| 이름 | 한도 | 적용 경로 |
|---|---|---|
| `START_PER_IP` | 10분 5회 | `POST /start`, `POST /c/{token}/next` |
| `START_GLOBAL` | 하루 500회(전체) | `POST /start` |
| `DAY_PER_IP` | 1분 30회 | `POST /c/{token}/day/{n}`, `POST /c/{token}/week/{w}/level`, `POST /c/{token}/kakao/notify`·`/times`·`/unlink`, `POST /c/{token}/push`·`/push/off`, `POST /c/{token}/delete`, `POST /seen` |
| `AUTH_PER_IP` | 10분 10회 | 카카오 로그인 시작(`/c/{token}/kakao`, `/auth/kakao`), 관리자 들어가기(`/admin?key=`) |

초과 시 `429` "요청이 너무 많아요. 잠시 후 다시 시도해 주세요." IP는 프록시가 덮어쓴 `X-Forwarded-For` 첫 값.

### 체험 상태에 따른 공통 처리

| 상황 | 응답 |
|---|---|
| `{token}` 체험 없음 | `404` "체험을 찾을 수 없어요…" |
| 맞춤 질문 전(`setup_done = False`)에 기록·리포트·PDF 접근 | `303` → `/c/{token}/setup` |
| 맞춤 질문 끝난 뒤 `/setup` 접근 | `303` → `/c/{token}` |

## 2. 1단계 엔드포인트 (✅ 구현)

| # | 메서드 | 경로 | 설명 | 성공 응답 |
|---|---|---|---|---|
| 1 | GET | `/` | 시작 화면(예시 위험도) | 200 HTML |
| 2 | GET | `/start` | 몸 정보 입력 폼 | 200 HTML |
| 3 | POST | `/start` | 체험 생성 | 303 → `/c/{token}/result` |
| 4 | GET | `/c/{token}/result` | 위험도 결과 | 200 HTML |
| 5 | GET | `/c/{token}/setup` | 맞춤 질문 폼 | 200 HTML |
| 6 | POST | `/c/{token}/setup` | 맞춤 답변 저장 | 303 → `/c/{token}/ready` |
| 7 | GET | `/c/{token}/ready` | 응원 + 주의사항, 6초 뒤 자동 이동 | 200 HTML |
| 8 | GET | `/c/{token}` | 기록 화면(오늘 계획·도장판·주간 요약) | 200 HTML |
| 9 | POST | `/c/{token}/day/{n}` | n일째 기록 저장(덮어쓰기) | 303 → `/c/{token}` (지난 날이면 `/c/{token}?day={n}`) |
| 10 | POST | `/c/{token}/week/{w}/level` | 다음 주 강도 결정 | 303 → `/c/{token}` |
| 11 | GET | `/c/{token}/report` | 30일 변화 리포트 | 200 HTML |
| 12 | GET | `/c/{token}/week/{w}.pdf` | 주간 계획표 PDF | 200 `application/pdf` |
| 13 | GET | `/c/{token}/plan.pdf` | (옛 링크) 현재 주 PDF로 | 303 → `/c/{token}/week/{현재 주}.pdf` |
| 14 | GET | `/healthz` | 헬스 체크(DB 응답, 오늘 예약 발송이 돌았는지) | 200 `{"ok": true}` · 이상하면 503 `{"ok": false, "problem": "db"\|"cron"}` |
| 15 | GET | `/static/*` | CSS·JS·글꼴 | 200 |

### 2.1 POST `/start` — 체험 생성

| 필드 | 형식 | 규칙 |
|---|---|---|
| `sex` | `M` \| `F` | 필수 |
| `birth_year` | 정수 | 올해−100 ~ 올해−18 (2026년 기준 1926~2008). 서버가 나이 = 올해(KST) − 출생연도로 바꿔 저장 |
| `height_cm` | 실수 | 120~220 |
| `weight_kg` | 실수 | 30~250 |
| `agree` | `1` | 필수. 건강 정보 사용 동의, 없으면 `400` |

- 처리: 출생연도 → 나이 변환 → `assess()`로 검증·위험도 계산 → 계획 종류(`plan_variant`) 결정 → `trials` 행 생성(`start_date` = 오늘 KST).
- 오류: 통계 파일 없음 `503` / 요청 제한 `429` / 숫자 아님·범위 밖 `400`(입력 폼을 값과 함께 다시 보여 주고 `role="alert"` 메시지).

```http
POST /start
Content-Type: application/x-www-form-urlencoded

sex=M&birth_year=1981&height_cm=172&weight_kg=82&agree=1
```
```http
HTTP/1.1 303 See Other
Location: /c/Xb3k...Q9/result
```

### 2.2 POST `/c/{token}/setup` — 맞춤 답변

| 필드 | 값 |
|---|---|
| `diet_style` | `veg` 채식 위주 \| `meat` 고기·생선 \| `mixed` 골고루 |
| `lunch_place` | `home` 집밥 \| `out` 회사·외식 \| `store` 편의점 |
| `breakfast` | `skip` 거의 안 먹음 \| `light` 간단히 \| `full` 챙겨 먹음 |
| `exercise_min` | `10` \| `25` \| `45` |
| `free_days` | 0(월)~6(일) 중 **서로 다른 2개** (같은 이름으로 2번 전송) |
| `ai_request` (선택, 3단계) | 한 줄 요청. 앞뒤 공백 제거 후 100자까지. 비우면 AI 호출 없음. `GEMINI_API_KEY`가 없으면 무시 |

- 오류: 선택지 밖 → `400` "선택지 중에서 골라 주세요" / 요일 개수 틀림 → `400` "자유 한 끼 요일은 서로 다른 2개를 골라 주세요".
- 3단계: 저장이 끝난 뒤 `ai_request`가 있으면 Gemini를 **동기로 1번** 부르고(최대 8초) 결과를 `ai_picks`에 저장합니다. AI가 실패해도 응답은 똑같이 `303` → `/ready`(기본 계획).

### 2.3 GET `/c/{token}` — 기록 화면

| 쿼리 | 설명 |
|---|---|
| `day` (선택) | 1~오늘 사이면 그날 계획·기록을 보여 줌(지난 날 수정). 범위 밖이면 오늘 |

- 화면 데이터: 오늘 n(시작일 기준, 1~30으로 자름), 계획 30일, 기록, 연속 기록, 강도 단계, 의심 카드(정체 조건), 주간 요약(7·14·21·28일째 기록 후 ~ 다음 날), 참고 위험도, 30일 끝났으면 리포트 버튼.

### 2.4 POST `/c/{token}/day/{n}` — 하루 기록

| 필드 | 형식 | 규칙 |
|---|---|---|
| `kept` | `1` \| `0` | `1`이면 "지켰어요", 그 외 "못 지켰어요" |
| `weight_kg` | 실수 또는 빈 값 | 선택, 30~250 |

- `n`은 1~오늘. 미래 날짜 `400` "아직 기록할 수 없는 날이에요." / 몸무게 범위 밖 `400`.
- 같은 날 다시 보내면 덮어씀(`day_logs` 복합 PK).

### 2.5 POST `/c/{token}/week/{w}/level` — 강도 결정

| 필드 | 값 |
|---|---|
| `choice` | `up` 올리기 \| `keep` 이대로 유지 |

- 조건: `w`가 지금 요약 중인 주차 + 그 주가 정체 조건 + 아직 결정 안 함. 아니면 `400` "지금은 강도를 정할 수 없어요…". 이미 결정한 주차에 다시 누르면 첫 선택을 그대로 두고 `303` → `/c/{token}`.
- 결과: `week_decisions`에 (w, 단계) 저장, 최대 2단계, 다음 주 첫날부터 계획에 반영.

### 2.6 GET `/c/{token}/report`

- 31일째부터 리포트(체중 변화, 위험도 처음 → 지금). 그 전엔 "N일 남았어요" 화면(200).

### 2.7 GET `/c/{token}/week/{w}.pdf`

- `w` = 1~5 (1–7, 8–14, 15–21, 22–28, 29–30일). 숫자 아님·범위 밖 `404`.
- 받는 시점: `w`주는 `7(w-1)`일째부터(다음 주는 이번 주 마지막 날부터 미리). 이르면 `400`.
- 응답 헤더: `Content-Disposition: inline; filename="watchme-week{w}.pdf"`. 1주차는 "내 결과 요약" 페이지 포함. QR은 `PUBLIC_BASE_URL/c/{token}`.

## 3. 2단계 엔드포인트 (✅ 구현, 2026-11-17 운영 확인)

기준: `app/kakao_routes.py`, `app/routes.py`. 카카오 키가 없으면 카카오 경로는 모두 `404`.

| 메서드 | 경로 | 설명 | 응답 |
|---|---|---|---|
| GET | `/c/{token}/kakao` | 체험에서 카카오 연결 시작. `state` 생성, 서명 쿠키 `wm_kakao`(HttpOnly, SameSite=Lax, 10분)에 `state.token` | 303 → `kauth.kakao.com/oauth/authorize` (scope=`talk_message`) |
| GET | `/auth/kakao` | 시작 화면에서 "카카오로 이어서 하기" | 303 → 카카오 인가 |
| GET | `/auth/kakao/callback` | 쿼리 `code`, `state`, `error`. 토큰 교환 → 회원번호 → 연결 → 환영 메시지 | 303 → `/c/{token}?kakao=linked` 등 |
| POST | `/c/{token}/kakao/notify` | `on=1\|0` 알림 켜기·끄기 | 303 → `/c/{token}` |
| POST | `/c/{token}/kakao/times` | `morning=HH:MM`(05:00~10:30), `evening=HH:MM`(18:00~23:30), 30분 단위. 목록 밖·연결 안 된 체험 400 (2026-11-23) | 303 → `/c/{token}` |
| POST | `/c/{token}/kakao/unlink` | 카카오 연결 끊기 + 저장 토큰 삭제 | 303 → `/c/{token}?kakao=unlinked` |
| POST | `/c/{token}/next` | 다음 30일 도전(한 번만) | 303 → `/c/{새 token}/ready` |

### 콜백 결과 (`?kakao=` 안내 문구)

| 값 | 상황 | 안내 |
|---|---|---|
| `linked` | 연결 성공 | 카톡이 연결됐어요 ✅ |
| `cancel` | 동의 화면에서 취소(`error=access_denied`). "이어서 하기"에서 취소하면 돌아갈 체험이 없어 `400` 안내 화면 | 카카오 연결을 취소했어요 |
| `nomsg` | 로그인은 했지만 `talk_message` 미동의 | 메시지 동의가 없어서 알림을 보낼 수 없어요 |
| `taken` | 다른 카카오 계정에 이미 연결된 체험 | 이 체험은 다른 카카오 계정에 연결돼 있어요 |
| `unlinked` | 연결 끊기 완료 | 카카오 연결을 끊었어요. 저장한 정보도 지웠어요. |

| 오류 | 응답 |
|---|---|
| 쿠키 없음·서명 위조·`state` 불일치 | `400` "로그인 요청이 만료됐어요. 다시 시도해 주세요." (DB 변화 없음) |
| `code` 없음 | `400` "로그인 요청이 올바르지 않아요. 다시 시도해 주세요." |
| 이어서 하기인데 계정에 체험 없음 | `404` "카카오에 연결된 체험이 없어요. 새로 시작해 주세요." |
| 연결 안 된 체험에서 알림 켜기·끄기 | `400` "카카오에 연결된 체험이 아니에요." |
| 카카오 5xx·네트워크 오류 | `502` "카카오 연결 중 문제가 생겼어요…" |
| `/next`를 30일 전에 | `400` "30일을 마친 뒤에 시작할 수 있어요." |

### 서버 → 카카오 (외부 API, `app/kakao.py`)

| 용도 | 호출 |
|---|---|
| 토큰 발급·갱신 | `POST https://kauth.kakao.com/oauth/token` |
| 회원번호 | `GET https://kapi.kakao.com/v2/user/me` |
| 나에게 보내기 | `POST https://kapi.kakao.com/v2/api/talk/memo/default/send` (텍스트 템플릿, 200자 이하, 버튼 1개) |
| 연결 끊기 | `POST https://kapi.kakao.com/v1/user/unlink` |

### 정기 발송 (HTTP 아님, cron)

| 시각(KST) | 명령 | 내용 |
|---|---|---|
| 매시 0·30분 | `python -m scripts.send` | 지금 30분 칸이 아침 시각(`morning_at`)인 사람: Day 1~30 오늘 계획, 8·15·22·29일째 주간 리포트, Day 31 완주 안내 / 저녁 시각(`evening_at`)인 사람: 기록 확인(기록 여부에 따라 문구 다름) / 저녁 폰 알림(7장) |

- 서버 crontab: 2026-11-17 하루 두 번(07:30·21:00)으로 등록, 2026-11-23 알림 시간 선택(FR-45)과 함께 30분마다로 바꿈. 결과는 `~/send.log`(`2026-11-23 07:30 morning sent=1 failed=0`처럼 보낸 게 있을 때만 한 줄).
- "나에게 보내기"는 카톡 '나와의 채팅'으로 들어가 **폰 알림이 울리지 않습니다**(2026-11-17 실험). 화면·환영 메시지에 직접 확인하라는 안내를 넣었습니다.

## 4. 주간 리포트 (✅ 구현, 2026-11-18)

| # | 메서드 | 경로 | 설명 | 응답 |
|---|---|---|---|---|
| 20 | GET | `/c/{token}/week/{w}` (w = 1~4 정수) | 주간 리포트 화면 | 200 HTML · 없는 체험/주차 404 · 설정 전 303 → setup · 아직 안 열림 400 "N주차 리포트는 7N일째 기록 후에 열려요." |
| 21 | GET | `/c/{token}/week/{w}/card.png` | 자랑 카드 이미지 | 200 `image/png`, `Cache-Control: private, no-store`, `X-Robots-Tag: noindex` · 또래 비교 없는 주 404 |

- 경로 `{w}`는 정수 변환기라 기존 `/c/{token}/week/{w}.pdf`와 겹치지 않습니다.
- 정기 발송: 8·15·22·29일째 아침은 `sent_messages.kind = "week"` 메시지 하나(계획 메시지 대신).

## 5. 3단계: AI 한 줄 요청 (`app/ai.py`)

### 서버 → Gemini (외부 API)

| 용도 | 호출 |
|---|---|
| 뺄 후보 고르기 | `POST https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent`, 헤더 `x-goog-api-key` |

- 보내는 본문: `{"contents": [{"parts": [{"text": 프롬프트}]}]}` 하나. 프롬프트 = 규칙 + `<요청>…</요청>` 블록(한 줄 요청) + 후보 목록(`b1: 아침 메뉴`, `l3: …`, `d7: …`, `e2: 빠르게 걷기 N분`).
- **보내지 않는 것**: 성별·나이·키·체중·위험도·체험 토큰(테스트로 확인).
- 받는 것: 응답 글자 안의 JSON `{"exclude": ["d7", ...], "reason": "…"}`. ```json 울타리는 벗겨서 읽습니다.

| 결과 | 조건 | `ai_picks.status` |
|---|---|---|
| 반영 | 뺄 번호 1개 이상, 전부 목록 안, 종류별(아침·점심·저녁·운동) 절반(올림) 이상 남음 | `ok` |
| 뺄 것 없음 | 빈 목록 | `empty` |
| 실패 | 타임아웃(8초) · HTTP 오류(429 한도 초과 등) · JSON 이상 · 목록 밖 번호 · 너무 많이 뺌 | `failed` → 기본 계획 |

- `reason`은 공백 정리 후 80자까지, 비면 "요청에 맞춰 일부 메뉴를 뺐어요". 서버 로그엔 실패 종류만(`ai pick failed: timeout|http|invalid|floor`), 요청 문장은 남기지 않습니다.


## 6. 운영 지표 (✅ 구현, 2026-11-18)

| # | 메서드 | 경로 | 설명 | 응답 |
|---|---|---|---|---|
| 22 | GET | `/admin` | 운영 지표 화면 (관리자 쿠키 필요) | 200 HTML · `ADMIN_KEY` 없음/쿠키 없음 404 · 모두 `Cache-Control: no-store`, `X-Robots-Tag: noindex` |
| 22a | GET | `/admin?key=…` | 관리자 들어가기 | 맞으면 303 → `/admin` + 쿠키 `wm_admin`(키의 SHA-256, HttpOnly, 180일) · 틀리면 404 · IP당 10분 10번 넘으면 429 |

- `POST /seen`(204): 랜딩 화면이 1초 넘게 보이면 `story.js`가 불러 `landing_views` 그날 행에 +1(봇·관리자 제외, IP당 1분 30회 넘으면 429). `GET /` 자체는 세지 않음(2026-12-28 변경).
- 관리자 쿠키가 있는 브라우저로 `POST /start` 하면 그 체험을 `test_trials`에 적어 지표에서 뺌.
- cron `python -m scripts.send`는 실행마다 `send_runs`에 종류별(`morning`·`evening`·`push`) 보냄·실패 수를 더함.

## 7. 저녁 폰 알림 (✅ 구현, 2026-12-28)

기준: `app/push.py`, `app/push_routes.py`. `VAPID_PRIVATE_KEY`가 없으면 POST 두 개는 `404`.

| # | 메서드 | 경로 | 설명 | 응답 |
|---|---|---|---|---|
| 23 | GET | `/sw.js` | 서비스 워커(범위 `/c/{token}`). 고정 문구 알림, 누르면 기록 화면 | 200 JS, `Cache-Control: no-cache` |
| 24 | GET | `/c/{token}/manifest.webmanifest` | 홈 화면 아이콘이 내 기록 화면으로 열리게 하는 체험별 매니페스트 | 200 JSON · 없는 체험 404 |
| 25 | POST | `/c/{token}/push` | `endpoint=`알림 주소. 이 기기 알림 켜기(체험당 5기기) | 204 · 허용 안 된 주소 400 · 여섯 번째 기기 409 |
| 26 | POST | `/c/{token}/push/off` | `endpoint=`알림 주소. 끄기(주소 삭제) | 204 |

- 알림 주소는 https이고 구글·애플·모질라·윈도우 푸시 서버일 때만 받습니다(서버가 아무 주소로나 요청하지 않게).
- 서버 → 푸시 서버: 내용 없는 `POST {endpoint}`, VAPID(ES256) 서명, `TTL: 10800`. `404`·`410`이면 그 주소를 지웁니다.

## 8. 내 기록 지우기 (✅ 구현, 2026-12-28)

| # | 메서드 | 경로 | 설명 | 응답 |
|---|---|---|---|---|
| 27 | GET | `/c/{token}/delete` | 확인 화면(여는 것만으로는 지우지 않음) | 200 HTML · 없는 체험 404 |
| 28 | POST | `/c/{token}/delete` | 이 체험과 이어진 도전 전부 삭제. 남은 체험이 없는 카카오 계정은 연결 끊기까지 | 303 → `/deleted`(이미 지워졌어도 같음) · 요청 과다 429 |
| 29 | GET | `/deleted` | 완료 화면 | 200 HTML |
