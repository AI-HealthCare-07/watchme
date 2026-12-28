import base64
import json
import time as clock
from datetime import UTC, date, datetime, time, timedelta

import httpx
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from sqlalchemy import select

from app import accounts, push
from app.models import PushSub, SendRun
from app.service import purge_expired, save_day, save_setup, start_trial
from scripts.send import run
from tests.test_kakao import kakao_env  # noqa: F401  (fixture)
from tests.test_risk import STATS
from tests.test_service import db  # noqa: F401  (fixture)

TODAY = date(2026, 11, 18)
PM = time(21, 0)
FCM = "https://fcm.googleapis.com/fcm/send/a"
APPLE = "https://web.push.apple.com/b"


def unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


@pytest.fixture
def push_env(monkeypatch):
    monkeypatch.setenv("VAPID_PRIVATE_KEY", base64.urlsafe_b64encode(b"\x01" * 32).decode().rstrip("="))
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://evrd.fyi")


def fake_push(monkeypatch, status=201, broken=()):
    """푸시 서버 흉내. 받은 요청 목록을 돌려준다. broken 주소는 연결 시간 초과."""
    seen = []

    def handler(r):
        seen.append(r)
        if str(r.url) in broken:
            raise httpx.ConnectTimeout("slow")
        return httpx.Response(status)

    monkeypatch.setattr(push, "http", httpx.Client(transport=httpx.MockTransport(handler)))
    return seen


def trial_on(db, n):  # noqa: F811
    """TODAY가 n일째인 체험."""
    t = start_trial(db, "M", 45, 170, 80, today=TODAY - timedelta(days=n - 1), stats=STATS)
    save_setup(db, t.token, "mixed", "out", "light", 25, [2, 5])
    return t


@pytest.mark.parametrize("url, ok", [
    ("https://fcm.googleapis.com/fcm/send/a", True),
    ("https://web.push.apple.com/abc", True),
    ("https://updates.push.services.mozilla.com/wpush/v2/a", True),
    ("https://db5p.notify.windows.com/w/?token=a", True),
    ("http://fcm.googleapis.com/a", False),
    ("https://fcm.googleapis.com:8443/a", False),
    ("https://fcm.googleapis.com:bad/a", False),
    ("https://user@fcm.googleapis.com/a", False),
    ("https://evil.com/fcm.googleapis.com", False),
    ("https://evilpush.apple.com/a", False),
    ("https://fcm.googleapis.com.evil.com/a", False),
    ("https://127.0.0.1/a", False),
    ("https://[::1", False),
    ("https://fcm.googleapis.com/" + "a" * 1000, False),
    ("https://fcm.googleapis.com/a\nb", False),
    ("", False),
])
def test_valid_endpoint(url, ok):
    assert push.valid_endpoint(url) is ok


def test_send_signs_empty_push(push_env, monkeypatch):
    seen = fake_push(monkeypatch)
    assert push.send(FCM) == "ok"
    r = seen[0]
    assert r.method == "POST" and str(r.url) == FCM and r.content == b""
    assert r.headers["ttl"] == "10800" and r.headers["urgency"] == "high"
    scheme, _, params = r.headers["authorization"].partition(" ")
    params = dict(p.strip().split("=", 1) for p in params.split(","))
    assert scheme == "vapid" and params["k"] == push.public_key()
    head, body, sig = params["t"].split(".")
    assert json.loads(unb64(head)) == {"typ": "JWT", "alg": "ES256"}
    claims = json.loads(unb64(body))
    assert claims["aud"] == "https://fcm.googleapis.com" and claims["sub"] == "https://evrd.fyi"
    assert 0 < claims["exp"] - clock.time() <= 12 * 3600
    point, raw = unb64(push.public_key()), unb64(sig)
    assert len(point) == 65 and len(raw) == 64
    ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), point).verify(
        encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")),
        f"{head}.{body}".encode(), ec.ECDSA(hashes.SHA256()))


@pytest.mark.parametrize("status, result", [(201, "ok"), (404, "gone"), (410, "gone"), (302, "failed"),
                                            (400, "failed"), (429, "failed"), (500, "failed")])
def test_send_result(push_env, monkeypatch, status, result):
    fake_push(monkeypatch, status)
    assert push.send(FCM) == result


def test_send_timeout_is_failed(push_env, monkeypatch):
    fake_push(monkeypatch, broken=[FCM])
    assert push.send(FCM) == "failed"


def test_disabled_without_key(monkeypatch):
    monkeypatch.delenv("VAPID_PRIVATE_KEY", raising=False)
    assert push.enabled() is False


def test_subscribe_moves_endpoint_to_new_trial(db):  # noqa: F811
    a, b = trial_on(db, 1), trial_on(db, 1)
    assert push.subscribe(db, a.token, FCM) and push.subscribe(db, b.token, FCM)
    assert [s.token for s in db.scalars(select(PushSub))] == [b.token]


def test_subscribe_keeps_five_devices(db):  # noqa: F811
    t = trial_on(db, 1)
    assert [push.subscribe(db, t.token, f"{FCM}{i}") for i in range(6)] == [True] * 5 + [False]
    assert push.subscribe(db, t.token, f"{FCM}0")  # 이미 있는 기기는 다시 등록해도 된다
    assert len(db.scalars(select(PushSub)).all()) == 5


def test_unsubscribe_only_own_trial(db):  # noqa: F811
    t, other = trial_on(db, 1), trial_on(db, 1)
    push.subscribe(db, t.token, FCM)
    push.unsubscribe(db, other.token, FCM)
    assert len(db.scalars(select(PushSub)).all()) == 1
    push.unsubscribe(db, t.token, FCM)
    assert db.scalars(select(PushSub)).all() == []


@pytest.mark.parametrize("n, logged, sends", [
    (0, [], 0), (1, [], 1), (5, [], 1), (6, [], 0),          # 시작 뒤 5일까지
    (3, [3], 0), (10, [5], 1), (11, [5], 0), (11, [10], 1),  # 기록한 날 안 울림, 5일 멈춤, 재개
    (30, [29], 1), (31, [30], 0),
])
def test_send_due_rules(db, push_env, monkeypatch, n, logged, sends):  # noqa: F811
    seen = fake_push(monkeypatch)
    t = trial_on(db, n)
    for day in logged:
        save_day(db, t.token, day, True, None)
    push.subscribe(db, t.token, FCM)
    assert push.send_due(db, TODAY, PM) == (sends, 0)
    assert len(seen) == sends


def test_send_due_once_a_day(db, push_env, monkeypatch):  # noqa: F811
    seen = fake_push(monkeypatch)
    push.subscribe(db, trial_on(db, 1).token, FCM)
    push.send_due(db, TODAY, PM)
    assert push.send_due(db, TODAY, PM) == (0, 0) and len(seen) == 1
    assert push.send_due(db, TODAY + timedelta(days=1), PM) == (1, 0)


def test_send_due_uses_kakao_evening(db, push_env, kakao_env, monkeypatch):  # noqa: F811
    fake_push(monkeypatch)
    t = trial_on(db, 1)
    push.subscribe(db, t.token, FCM)
    accounts.save_account(db, 42, "r", True)
    accounts.link(db, t.token, 42)
    accounts.set_times(db, 42, time(7, 30), time(22, 30))
    assert push.push_time(db, t.token) == time(22, 30)
    assert push.send_due(db, TODAY, PM) == (0, 0)
    assert push.send_due(db, TODAY, time(22, 30)) == (1, 0)


def test_send_due_removes_gone(db, push_env, monkeypatch):  # noqa: F811
    fake_push(monkeypatch, 410)
    push.subscribe(db, trial_on(db, 1).token, FCM)
    assert push.send_due(db, TODAY, PM) == (0, 1)
    assert db.scalars(select(PushSub)).all() == []


def test_one_bad_device_does_not_stop_others(db, push_env, monkeypatch):  # noqa: F811
    fake_push(monkeypatch, broken=[FCM])
    t = trial_on(db, 1)
    push.subscribe(db, t.token, FCM)
    push.subscribe(db, t.token, APPLE)
    assert push.send_due(db, TODAY, PM) == (1, 1)
    assert len(db.scalars(select(PushSub)).all()) == 2


def test_purge_removes_push_subs(db):  # noqa: F811
    old, alive = trial_on(db, 121), trial_on(db, 1)
    push.subscribe(db, old.token, FCM)
    push.subscribe(db, alive.token, APPLE)
    purge_expired(db, TODAY)
    assert [s.endpoint for s in db.scalars(select(PushSub))] == [APPLE]


AT_9PM = datetime(2026, 11, 18, 12, 0, 20, tzinfo=UTC)  # 21:00 KST


def test_run_works_without_kakao(db, push_env, monkeypatch):  # noqa: F811
    monkeypatch.delenv("KAKAO_REST_API_KEY", raising=False)
    fake_push(monkeypatch)
    push.subscribe(db, trial_on(db, 1).token, FCM)
    run(db, AT_9PM)
    assert [(r.kind, r.sent, r.failed) for r in db.scalars(select(SendRun))] == [("push", 1, 0)]


def test_run_records_nothing_when_both_off(db, monkeypatch):  # noqa: F811
    monkeypatch.delenv("KAKAO_REST_API_KEY", raising=False)
    monkeypatch.delenv("VAPID_PRIVATE_KEY", raising=False)
    run(db, AT_9PM)
    assert db.scalars(select(SendRun)).all() == []


def test_run_still_sends_kakao_kinds(db, kakao_env, monkeypatch):  # noqa: F811
    monkeypatch.delenv("VAPID_PRIVATE_KEY", raising=False)
    run(db, AT_9PM)
    assert {r.kind for r in db.scalars(select(SendRun))} == {"morning", "evening"}


@pytest.mark.filterwarnings("ignore::sqlalchemy.exc.SAWarning")  # 경쟁을 흉내 내느라 같은 키 객체가 둘
def test_subscribe_concurrent_double_tap(db, monkeypatch):  # noqa: F811
    t = trial_on(db, 1)
    token = t.token
    push.subscribe(db, token, FCM)
    real_get, calls = db.get, []

    def first_miss(model, key):  # 두 번째 요청이 첫 요청의 저장 전에 확인한 것처럼
        calls.append(key)
        return None if len(calls) == 1 else real_get(model, key)

    monkeypatch.setattr(db, "get", first_miss)
    assert push.subscribe(db, token, FCM)
    assert len(db.scalars(select(PushSub)).all()) == 1


@pytest.mark.parametrize("bad", ["not-a-key", " ", "-----BEGIN PRIVATE KEY-----", "_" * 43, "키"])
def test_bad_key_turns_feature_off(monkeypatch, bad):
    monkeypatch.setenv("VAPID_PRIVATE_KEY", bad)
    assert push.enabled() is False


def test_push_error_does_not_stop_kakao(db, push_env, kakao_env, monkeypatch):  # noqa: F811
    def boom(*_):
        raise RuntimeError("x")
    monkeypatch.setattr(push, "send_due", boom)
    run(db, AT_9PM)
    assert {(r.kind, r.sent, r.failed) for r in db.scalars(select(SendRun))} == {("push", 0, 1), ("morning", 0, 0), ("evening", 0, 0)}
