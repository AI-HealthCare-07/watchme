# 첫 기록 유도 + 저녁 폰 알림 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 시작한 사람이 그날 저녁이나 다음 날 돌아와 첫 기록을 남기게, 첫날 카드와 기록 안 한 날만 울리는 저녁 폰 알림을 만든다.

**Architecture:** `app/push.py`가 키·서명·전송·구독 저장·발송 규칙을 맡고, `app/push_routes.py`가 서비스 워커·체험별 매니페스트·켜기/끄기 경로를 맡는다. 내용 없는 웹 푸시라 암호화가 없고, 알림을 누르면 서비스 워커가 자기 scope(`/c/<토큰>`)를 연다. 발송은 이미 30분마다 도는 `scripts/send.py`에 붙인다.

**Tech Stack:** FastAPI, Jinja2, SQLAlchemy 2, `cryptography`, `httpx`, 브라우저 Push API. 새 의존성 없음.

**Spec:** `docs/superpowers/specs/2026-12-28-watchme-first-record-push-design.md`

## Global Constraints

- 새 라이브러리 없음. 새 표는 `push_subs` 하나, 기존 표는 바꾸지 않는다.
- `VAPID_PRIVATE_KEY`가 비면 기능이 꺼지고 화면은 지금과 같다. 값은 출력·커밋하지 않는다.
- 카카오 키가 없어도 푸시는 돈다.
- 알림 문구는 고정: 제목 `Watchme`, 본문 `오늘 하루 어땠어요? 10초면 기록돼요.` 이름·체중·위험도를 넣지 않는다.
- 기본 시각 21:00 KST. 카톡을 연결했으면 `kakao_accounts.evening_at`.
- 날짜·시각은 `today_kst()`·`slot_kst()`로만 판단한다.
- 외부 스크립트 없음. JS가 없으면 알림 UI는 보이지 않고 나머지는 동작한다.
- 화면 문구는 해요체, 혼내지 않는 말투.
- 테스트: `.venv/Scripts/python -m pytest -q` (지금 390개 통과). 실제 푸시 서버를 부르지 않는다.
- 작업 브랜치 `first-record-push`. `watchme-대화기록.md`는 커밋하지 않는다.

## Review Focus

1. 같은 폰에서 알림을 켠 뒤 서버 쪽 주소가 지워짐(410 등) → 기록 화면을 다시 열면 저절로 다시 등록된다. (Task 2)
2. 한 기기의 푸시가 시간 초과·이상 응답 → 나머지 기기는 정상 발송된다. (Task 1)
3. 이미 다른 체험에 등록된 알림 주소로 새 체험에서 켬 → 새 체험으로 옮겨지고 오류가 나지 않는다. (Task 1)
4. 첫날 카드에서 체중 없이 "지켰어요"를 누름 → 정상 저장되고 보통 화면으로 돌아온다. (Task 4)
5. 아이폰 홈 화면 앱에는 뒤로 버튼이 없음 → PDF·리포트를 열어도 기록 화면으로 돌아올 수 있다. (Task 3 폰 확인)

---

### Task 1: 전송·저장·발송 규칙

**Files:**
- Create: `app/push.py`, `tests/test_push.py`
- Modify: `app/models.py`, `app/service.py` (`purge_expired`), `scripts/send.py`, `compose.yaml`

**Interfaces:**
- Consumes: `accounts.day_number(trial, today)`, `accounts.owner_of(db, token)`, `metrics.record_run(db, day, kind, sent, failed)`
- Produces:
  - `models.PushSub`: 표 `push_subs`, `endpoint: Text` 기본키, `token: String(64)` FK `trials.token` ondelete CASCADE, `last_sent: date | None`, `created_at: datetime`
  - `push.http: httpx.Client` (timeout 10, 리다이렉트 안 따라감. 테스트에서 MockTransport로 교체)
  - `push.enabled() -> bool`, `push.public_key() -> str` (압축 안 한 65바이트 공개키, base64url, `=` 없음)
  - `push.valid_endpoint(url: str) -> bool`
  - `push.send(endpoint: str) -> Literal["ok", "gone", "failed"]` (예외를 던지지 않음)
  - `push.subscribe(db, token: str, endpoint: str) -> bool`, `push.unsubscribe(db, token: str, endpoint: str) -> None`
  - `push.push_time(db, token: str) -> time`
  - `push.send_due(db, today: date, slot: time) -> tuple[int, int]` (보냄, 실패)
  - `scripts.send.run(db, now: datetime) -> None`

- [ ] **Step 1: 실패하는 테스트 작성** (`tests/test_push.py`)

고정값: fixture `push_env`가 `VAPID_PRIVATE_KEY`를 `base64url(b"\x01" * 32)`(패딩 없음)로 넣는다. `fake_push(monkeypatch, status=201)`는 `push.http`를 MockTransport로 바꾸고 받은 요청 목록을 돌려준다. `FCM = "https://fcm.googleapis.com/fcm/send/a"`. 체험은 `tests/test_notify.py`의 `linked_trial`처럼 `start_trial` + `save_setup`으로 만든다.

```python
@pytest.mark.parametrize("url, ok", [
    ("https://fcm.googleapis.com/fcm/send/a", True),
    ("https://web.push.apple.com/abc", True),
    ("https://updates.push.services.mozilla.com/wpush/v2/a", True),
    ("https://db5p.notify.windows.com/w/?token=a", True),
    ("http://fcm.googleapis.com/a", False),
    ("https://fcm.googleapis.com:8443/a", False),
    ("https://user@fcm.googleapis.com/a", False),
    ("https://evil.com/fcm.googleapis.com", False),
    ("https://evilpush.apple.com/a", False),
    ("https://fcm.googleapis.com.evil.com/a", False),
    ("https://127.0.0.1/a", False), ("https://[::1", False), ("", False),
])
def test_valid_endpoint(url, ok): assert push.valid_endpoint(url) is ok

def test_send_signs_empty_push(push_env, monkeypatch):
    # 헤더: TTL "10800", Urgency "high", Authorization "vapid t=<jwt>, k=<public_key()>", 본문 b""
    # jwt: aud == "https://fcm.googleapis.com", sub == PUBLIC_BASE_URL, 0 < exp - now <= 12시간
    # 서명 r||s(64바이트)가 public_key()로 ES256 검증됨

# 201 → "ok", 404·410 → "gone", 400·429·500 → "failed", httpx.ConnectTimeout → "failed"
def test_send_result(...)

def test_disabled_without_key(monkeypatch): ...  # enabled() is False

def test_subscribe_moves_endpoint_to_new_trial(...):  # 같은 주소로 두 체험 → 행 1개, token은 두 번째
def test_subscribe_keeps_five_devices(...):           # 여섯 번째는 False, 행 5개
def test_unsubscribe_only_own_trial(...):             # 다른 토큰으로 끄면 남아 있고, 자기 토큰이면 지워짐

@pytest.mark.parametrize("n, logged, sends", [
    (0, [], 0), (1, [], 1), (5, [], 1), (6, [], 0),      # 시작 뒤 5일까지
    (3, [3], 0), (10, [5], 1), (11, [5], 0), (11, [10], 1),  # 기록한 날 안 울림, 5일 멈춤, 재개
    (30, [29], 1), (31, [30], 0),
])
def test_send_due_rules(...): assert push.send_due(db, TODAY, time(21, 0)) == (sends, 0)

def test_send_due_once_a_day(...):           # 같은 날 두 번 불러도 요청 1개, 다음 날은 다시 1개
def test_send_due_uses_kakao_evening(...):   # evening_at 22:30 → 21:00 칸 0, 22:30 칸 1
def test_send_due_removes_gone(...):         # 410 → (0, 1), 행 삭제
def test_one_bad_device_does_not_stop_others(...):  # 첫 주소는 ConnectTimeout, 둘째는 201 → (1, 1)
def test_purge_removes_push_subs(...):       # 기존 test_purge_removes_ai_picks와 같은 형태
def test_run_works_without_kakao(...):       # 카카오 키 없음 + 푸시 키 있음, 12:00Z(=21:00 KST) → SendRun(kind="push").sent == 1
def test_run_records_nothing_when_both_off(...):    # SendRun 0행
```

- [ ] **Step 2: 실패 확인**

Run: `.venv/Scripts/python -m pytest -q tests/test_push.py`
Expected: 수집 오류 `cannot import name 'push'`

- [ ] **Step 3: `PushSub` 모델과 `app/push.py` 구현**
  - 키: 환경변수는 호출할 때마다 읽는다. 32바이트를 `ec.derive_private_key(int, SECP256R1())`로 만든다. 디코딩은 패딩이 있어도 없어도 된다.
  - 서명: `decode_dss_signature`로 푼 r, s를 각각 32바이트 big-endian으로 이어 붙인다.
  - `valid_endpoint`: `urlsplit`의 `ValueError`는 False. 호스트는 `fcm.googleapis.com`과 같거나 `.push.apple.com`·`.push.services.mozilla.com`·`.notify.windows.com`으로 끝나야 한다. 길이 1000자 이하.
  - `subscribe`: 기존 행은 `token`만 바꾸고 `last_sent`는 유지한다. 동시에 켠 `IntegrityError`는 rollback 후 기존 행을 고친다.
  - `send_due`: 설정을 마친 1~30일째, 오늘 `DayLog` 없음, `n - (마지막 기록 day 또는 0) <= 5`, `push_time == slot`. 보내기 전에 `last_sent = today`로 바꾸는 UPDATE의 rowcount가 1일 때만 보낸다(하루 최대 한 번, 실패해도 재시도 없음).
  - 로그에는 알림 주소와 토큰을 남기지 않고 호스트와 결과만 남긴다.

- [ ] **Step 4: `purge_expired`에 `PushSub` 삭제, `scripts/send.py`에 `run` 추가**

`run`: 카카오가 켜져 있으면 지금과 같이 morning·evening을 보내고 기록한다. 푸시가 켜져 있으면 `send_due` 결과를 `record_run(db, today, "push", …)`로 남긴다. `__main__`은 세션을 열고 `run(db, datetime.now(UTC))`만 부른다. `compose.yaml` 환경변수에 `VAPID_PRIVATE_KEY: ${VAPID_PRIVATE_KEY:-}`를 추가한다.

- [ ] **Step 5: 통과 확인**

Run: `.venv/Scripts/python -m pytest -q`
Expected: 전부 통과

- [ ] **Step 6: Commit** — `feat: 저녁 폰 알림 전송·발송 규칙 (웹 푸시)`

---

### Task 2: 켜기·끄기 경로와 버튼

**Files:**
- Create: `app/push_routes.py`, `app/static/push.js`, `app/static/sw.js`, `tests/test_push_routes.py`
- Modify: `app/main.py`, `app/routes.py` (`check_page`), `app/templates/base.html`, `app/templates/check.html`, `app/templates/_macros.html`, `app/static/app.css`, `tests/test_routes.py` (`PRIVACY`)

**Interfaces:**
- Consumes: Task 1의 `push.*`, `routes._error`, `routes._too_many`, `routes.DAY_PER_IP`
- Produces:
  - `GET /sw.js`, `GET /c/{token}/manifest.webmanifest`
  - `POST /c/{token}/push`, `POST /c/{token}/push/off` (폼 필드 `endpoint`, 성공 204)
  - `check.html`에 넘기는 `push: {"key": str, "time": time} | None`
  - 매크로 `push_box(push, token)` → `<div class="push" data-key data-token data-time hidden></div>`

- [ ] **Step 1: 실패하는 테스트 작성** (`tests/test_push_routes.py`, `client`·`_start_and_setup`·`_set_day` 재사용)

```python
def test_sw_is_served_at_root(client):        # 200, content-type "text/javascript" 포함, Cache-Control "no-cache"
def test_trial_manifest(client):              # start_url == id == loc, display "standalone", icons 2개 / 없는 토큰은 404
def test_check_page_links_trial_manifest(client):  # f'{loc}/manifest.webmanifest' 있음, "/static/manifest.webmanifest" 없음
def test_subscribe_and_off(client, push_env):      # 204, 행 1개 → off 204, 행 0개
def test_subscribe_rejects(client, push_env):      # "https://evil.com/a" → 400, 없는 토큰 → 404, 여섯 번째 기기 → 400
def test_push_routes_off_without_key(client):      # POST 404, 기록 화면에 'class="push"' 없음
def test_push_box_shows_time(client, push_env):    # data-time="저녁 9시", data-key == push.public_key()
def test_push_box_hidden_after_30_days(client, push_env):  # _set_day(client, loc, 31) 뒤 'class="push"' 없음
```

`tests/test_routes.py`의 `PRIVACY` 끝에 ` 알림을 켜면 이 기기의 알림 주소를 저장하고, 끄면 바로 지워요.`를 붙인다.

- [ ] **Step 2: 실패 확인**

Run: `.venv/Scripts/python -m pytest -q tests/test_push_routes.py tests/test_routes.py`
Expected: 새 테스트와 개인정보 문구 테스트만 FAIL

- [ ] **Step 3: 서버 경로 구현**

`push_routes`는 `kakao_routes`와 같은 구조로 만들고 `main.py`에 등록한다. POST 두 개는 키가 없으면 404. 매니페스트는 `static/manifest.webmanifest` 내용에 `id`·`start_url`(`/c/<토큰>`)·`scope`(`/`)·`display`(`standalone`)를 더한다. `base.html`의 manifest 줄을 `{% block manifest %}`로 감싸고 `check.html`에서 바꾼다. `check_page`의 `push`는 키가 없거나 30일이 지났으면 None이고, `push_box`는 시트 맨 위에 둔다. 개인정보 매크로에 위 문장을 추가한다.

- [ ] **Step 4: `sw.js`와 `push.js` 구현**

`sw.js`: `push` 이벤트에서 고정 문구로 `showNotification`(`tag: "evening"`, icon `/static/icons/icon-192.png`), `notificationclick`에서 이미 열린 자기 scope 창이 있으면 focus, 없으면 `clients.openWindow(self.registration.scope)`. `event.data`는 읽지 않는다.

`push.js` (`check.html`에서만 defer로 로드): 서비스 워커는 `/sw.js`, scope `/c/<토큰>`. 상태는 위에서부터 첫 번째로 맞는 것을 쓴다.

| 순서 | 조건 | 보이는 것 |
|---|---|---|
| 1 | UA에 `KAKAOTALK`이 있고 `PushManager` 없음 | "크롬(아이폰은 사파리)에서 열면 알림을 받을 수 있어요" + [주소 복사] |
| 2 | `navigator.standalone === false` | [버튼] → 누르면 "공유 버튼 → 홈 화면에 추가 → 새 아이콘으로 열고 다시 누르기" |
| 3 | `PushManager`·`serviceWorker`·`Notification` 중 없는 것이 있음 | 1과 같은 안내 |
| 4 | `Notification.permission === "denied"` | "폰 설정에서 Watchme 알림을 켜 주세요" |
| 5 | 구독 있음 | "🔔 저녁 9시 알림 켜짐 · [끄기]", 열 때마다 서버에 다시 등록 |
| 6 | 나머지 | [저녁 9시에 알려 주세요 🔔] |

버튼 시각은 `data-time`을 쓴다. 권한 요청은 클릭 처리 안에서 바로 부른다(아이폰 조건). 서버 등록이 실패하면 브라우저 구독도 취소하고 "잠시 후 다시 눌러 주세요"를 보인다. 끄기는 서버 `off` 다음 `unsubscribe()`.

- [ ] **Step 5: 통과 확인**

Run: `.venv/Scripts/python -m pytest -q`
Expected: 전부 통과

- [ ] **Step 6: 브라우저에서 상태 확인**

로컬 서버를 `VAPID_PRIVATE_KEY`와 함께 띄우고 모바일 크기로 1~6 상태를 본다(`navigator.standalone`, `Notification.permission` 등은 콘솔에서 바꿔 `push.js`를 다시 실행). Review Focus 1은 `PushManager`를 가짜로 바꿔 확인한다: 구독이 있는 상태에서 DB 행을 지우고 새로고침하면 행이 다시 생긴다. 콘솔 오류 0개. JS를 막으면 상자가 안 보이는지도 확인한다.

- [ ] **Step 7: Commit** — `feat: 기록 화면에서 저녁 알림 켜기·끄기`

---

### Task 3: 배포하고 폰으로 실험 (사용자 필요)

발송 규칙까지 들어간 상태로 배포한다. 그래야 실험을 기다리는 동안 알림을 켠 사람도 실제로 받는다.

**Files:** Modify: `docs/server-runbook.md` (20장)

- [ ] **Step 1: 서버 키 만들기** (값을 출력하지 않는다. 이미 있으면 건너뜀)

```bash
ssh evrd 'cd ~/watchme && { grep -q "^VAPID_PRIVATE_KEY=." .env || python3 -c "import base64,os;print(chr(10)+\"VAPID_PRIVATE_KEY=\"+base64.urlsafe_b64encode(os.urandom(32)).decode().rstrip(\"=\"))" >> .env; } && grep -c "^VAPID_PRIVATE_KEY=." .env'
```

Expected: `1`

- [ ] **Step 2: main에 병합하고 배포** — `git push origin main`, `git push evrd main`

Expected: `{"ok":true} <- healthz`, `https://evrd.fyi/sw.js` 200, 앱 안에서 `push.enabled()`가 `True`

- [ ] **Step 3: 사용자에게 폰 확인 요청**

사용자가 새 체험에서 알림을 켜면, 서버에서 가장 최근 구독에 한 통 보낸다.

```bash
ssh evrd 'cd ~/watchme && docker compose exec -T app python -c "
from sqlalchemy import select
from app import push
from app.db import SessionLocal
from app.models import PushSub
with SessionLocal() as db:
    print(push.send(db.scalars(select(PushSub.endpoint).order_by(PushSub.created_at.desc())).first()))"'
```

| 확인 | 안 되면 |
|---|---|
| 안드로이드 크롬: 울리고, 누르면 내 기록 화면 | `send` 결과와 구독 주소 호스트부터 본다(허용 목록에 없는 호스트일 수 있음) |
| 아이폰 홈 화면 앱: 울리고, 누르면 내 기록 화면 | 내용 암호화(aes128gcm) 추가. `p256dh`·`auth` 칸이 필요하므로 실험용 `push_subs`를 비우고 다시 만들어도 되는지 사용자에게 먼저 묻는다 |
| 카톡으로 받은 링크: 버튼 또는 안내가 보임 | 상태 1 조건을 실제 UA에 맞춘다 |
| 아이폰 홈 화면 앱: PDF·리포트를 열고 돌아올 수 있음 | 그 링크를 홈 화면 앱에서만 새 창으로 연다 |

- [ ] **Step 4: 결과를 runbook 20장에 기록하고 커밋**

폰이 없어서 확인 못 한 항목은 "미확인"으로 적는다. Task 4·5는 결과를 기다리지 않고 진행해도 된다.

---

### Task 4: 첫날 카드

**Files:**
- Modify: `app/routes.py` (`check_page`), `app/templates/check.html`, `app/static/app.css`
- Test: `tests/test_routes.py`

**Interfaces:**
- Consumes: Task 2의 `push_box(push, token)`
- Produces: `check.html`에 넘기는 `first: Literal["dinner", "exercise", "late"] | None`

- [ ] **Step 1: 실패하는 테스트 작성**

`routes.slot_kst`를 monkeypatch해서 시각을 고정한다. 오늘이 자유 한 끼인지는 `free_days`에 오늘 요일을 넣거나 빼서 정한다.

```python
def test_first_day_card_dinner(client, monkeypatch):    # 18:00 → "오늘은 저녁 한 끼만 해 봐요", "벌써 드셨나요?", "오늘 계획 전체 보기"
def test_first_day_card_free_meal(client, monkeypatch): # 18:00, 오늘이 자유 한 끼 → "오늘은 운동 하나만 해 봐요", "벌써 하셨나요?"
def test_first_day_card_late(client, monkeypatch):      # 21:00 → "오늘은 계획만 훑어봐요. 내일부터 시작해요", 기록 버튼 있음
def test_first_day_card_gone_after_record(client, monkeypatch):
    # weight_kg "" 와 kept "1" 저장 → 303, 다시 열면 "오늘 계획 전체 보기" 없음, "✅ 지켰어요" 있음
def test_no_first_day_card_on_day2(client):             # _set_day(client, loc, 2) → 없음, ?day=1로 열어도 없음
def test_first_day_card_without_push_key(client, monkeypatch):  # 카드는 보이고 'class="push"'는 없음
```

- [ ] **Step 2: 실패 확인**

Run: `.venv/Scripts/python -m pytest -q tests/test_routes.py -k first_day`
Expected: `on_day2`를 뺀 5개 FAIL

- [ ] **Step 3: 구현**

`first`는 `today == 1`이고 Day 1 기록이 없을 때만 정한다. `slot_kst() >= time(21, 0)`이면 `late`, 자유 한 끼면 `exercise`, 아니면 `dinner`. `check.html`은 식단·운동·체중·팁을 `{% set body %}`로 묶는다. 첫날은 제목 → 한 가지 → `push_box` → 질문과 기록 버튼 → `<details>` 안에 `body` 순서로, 그 밖의 날은 지금 순서 그대로 보인다. 첫날이 아니면 `push_box`는 Task 2의 자리(시트 맨 위)에 그대로 둔다. `<form>`은 하나로 유지한다.

- [ ] **Step 4: 통과 확인**

Run: `.venv/Scripts/python -m pytest -q`
Expected: 전부 통과

- [ ] **Step 5: 브라우저 확인** — 375px에서 첫날 카드 세 종류와 2일째 화면을 캡처해 본다. 가로 스크롤 없음.

- [ ] **Step 6: Commit** — `feat: 첫날은 한 가지만 권하는 카드`

---

### Task 5: 지표·문서·마무리 배포

**Files:**
- Modify: `app/metrics.py`, `app/templates/admin.html`, `README.md`, `docs/deliverables/{README,requirements,api,erd,wireframes}.md`, `docs/server-runbook.md`
- Test: `tests/test_metrics.py`, `tests/test_admin.py`

**Interfaces:**
- Consumes: `models.PushSub`, `SendRun.kind == "push"`
- Produces: `Metrics.push_on: int` (구독이 하나라도 있는 집계 대상 체험 수)

- [ ] **Step 1: 실패하는 테스트 작성**

```python
def test_push_on_counts_trials_not_devices(db):  # 한 체험에 기기 2개 + 테스트 체험 1개 → push_on == 1
def test_admin_shows_push(...):                   # "폰 알림 켬: 1명", 발송 표에 "폰 알림" 행 (저녁으로 표시되지 않음)
```

`tests/test_admin.py:112`의 `"카톡 발송"`은 `"알림 발송"`으로 바꾼다.

- [ ] **Step 2: 실패 확인** — Run: `.venv/Scripts/python -m pytest -q tests/test_metrics.py tests/test_admin.py` / Expected: 새 테스트 2개와 제목을 바꾼 기존 테스트 FAIL

- [ ] **Step 3: 구현** — "체크 지속률" 카드에 `폰 알림 켬: N명`, "카톡 발송" 제목은 "알림 발송"으로, 종류 이름은 morning 아침 / evening 저녁 / push 폰 알림.

- [ ] **Step 4: 문서 갱신** — 요구사항(첫날 카드, 저녁 폰 알림, 5일 멈춤), API(새 경로 4개), ERD(`push_subs`), 와이어프레임(첫날 카드·알림 줄), runbook(키, 문제 확인법), 테스트 수.

- [ ] **Step 5: 전체 테스트와 커밋** — Run: `.venv/Scripts/python -m pytest -q` / Expected: 전부 통과 / `feat: 폰 알림 지표와 문서`

- [ ] **Step 6: 병합·배포·확인**

서버 `.env`의 `METRICS_SINCE`를 배포일로 넣고 `git push origin main`, `git push evrd main`. healthz 정상, 랜딩 200, 다음 0·30분 칸 뒤 `send_runs`에 `push` 행이 생기는지 확인한다.
