"""저녁 폰 알림(웹 푸시): 키, 서명, 전송, 구독 저장, 발송 규칙.

내용 없는 푸시만 보낸다. 문구는 서비스 워커(static/sw.js)에 고정돼 있어 암호화가 필요 없고, 건강 정보도 나가지 않는다.
VAPID_PRIVATE_KEY(32바이트 base64url)가 없으면 기능 전체가 꺼진다.
"""
import base64
import json
import os
import time as clock
from datetime import date, time
from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

import httpx
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import accounts
from app.models import DayLog, PushSub, Trial
from app.plan import DAYS

DEFAULT_TIME = time(21, 0)  # 카톡을 연결하지 않은 사람의 알림 시각(KST)
MAX_DEVICES = 5  # 체험당
QUIET_AFTER = 5  # 마지막 기록(없으면 시작) 뒤 이만큼까지만 울린다
# 서버가 사용자가 준 주소로 요청하므로 알려진 푸시 서버만 받는다
HOSTS = ("fcm.googleapis.com",)
HOST_SUFFIXES = (".push.apple.com", ".push.services.mozilla.com", ".notify.windows.com")

http = httpx.Client(timeout=10)  # 테스트에서 MockTransport 클라이언트로 바꿔 끼운다


@lru_cache(maxsize=1)
def _load(raw: str) -> ec.EllipticCurvePrivateKey | None:
    raw = raw.strip().rstrip("=")
    if not raw:
        return None
    try:
        key = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
        if len(key) != 32:
            raise ValueError("32바이트가 아님")
        return ec.derive_private_key(int.from_bytes(key, "big"), ec.SECP256R1())
    except ValueError as e:  # 잘못 넣은 키가 기록 화면까지 막지 않게 기능만 끈다
        print(f"VAPID_PRIVATE_KEY를 읽을 수 없어 폰 알림을 끕니다: {type(e).__name__}")
        return None


def _key() -> ec.EllipticCurvePrivateKey | None:
    return _load(os.environ.get("VAPID_PRIVATE_KEY", ""))


def enabled() -> bool:
    return _key() is not None


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def public_key() -> str:
    return _b64(_key().public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint))


def valid_endpoint(url: str) -> bool:
    if len(url) > 1000 or not url.isascii() or not url.isprintable():
        return False
    try:
        u = urlsplit(url)
        host, port = u.hostname or "", u.port
    except ValueError:
        return False
    return (u.scheme == "https" and port in (None, 443) and "@" not in u.netloc
            and (host in HOSTS or host.endswith(HOST_SUFFIXES)))


def _jwt(origin: str) -> str:
    claims = {"aud": origin, "exp": int(clock.time()) + 12 * 3600,
              "sub": os.environ.get("PUBLIC_BASE_URL", "http://localhost:8000").rstrip("/")}
    body = ".".join(_b64(json.dumps(part).encode()) for part in ({"typ": "JWT", "alg": "ES256"}, claims))
    r, s = decode_dss_signature(_key().sign(body.encode(), ec.ECDSA(hashes.SHA256())))
    return f"{body}.{_b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"


def send(endpoint: str) -> Literal["ok", "gone", "failed"]:
    u = urlsplit(endpoint)
    try:
        r = http.post(endpoint, headers={
            "TTL": "10800",  # 3시간 안에 못 전하면 버린다(다음 날 아침에 울리지 않게)
            "Urgency": "high",
            "Authorization": f"vapid t={_jwt(f'https://{u.netloc}')}, k={public_key()}",
        })
    except Exception as e:  # 한 기기의 오류가 나머지 발송을 막지 않게
        print(f"push {u.hostname} error: {type(e).__name__}")
        return "failed"
    if r.is_success:
        return "ok"
    print(f"push {u.hostname} status {r.status_code}")  # 알림 주소는 남기지 않는다
    return "gone" if r.status_code in (404, 410) else "failed"


def subscribe(db: Session, token: str, endpoint: str) -> bool:
    """이 기기의 알림을 token 체험에 등록. 체험당 기기 수를 넘으면 False."""
    sub = db.get(PushSub, endpoint)
    if sub is None or sub.token != token:
        if db.scalar(select(func.count()).select_from(PushSub).where(PushSub.token == token)) >= MAX_DEVICES:
            return False
    if sub is None:
        db.add(PushSub(endpoint=endpoint, token=token))
    else:
        sub.token = token
    try:
        db.commit()
    except IntegrityError:  # 두 번 연달아 눌러 다른 요청이 먼저 저장함
        db.rollback()
        db.get(PushSub, endpoint).token = token
        db.commit()
    return True


def unsubscribe(db: Session, token: str, endpoint: str) -> None:
    db.execute(delete(PushSub).where(PushSub.endpoint == endpoint, PushSub.token == token))
    db.commit()


def push_time(db: Session, token: str) -> time:
    acc = accounts.owner_of(db, token)
    return acc.evening_at if acc else DEFAULT_TIME


def _due(db: Session, trial: Trial, today: date, slot: time) -> bool:
    n = accounts.day_number(trial, today)
    if not trial.setup_done or not 1 <= n <= DAYS or push_time(db, trial.token) != slot:
        return False
    last = db.scalar(select(func.max(DayLog.day)).where(DayLog.token == trial.token)) or 0
    return 0 < n - last <= QUIET_AFTER  # 0이면 오늘 이미 기록함


def send_due(db: Session, today: date, slot: time) -> tuple[int, int]:
    """(보냄, 실패). 기기마다 하루 최대 한 번: 먼저 기록하고 보내며, 실패해도 다시 보내지 않는다."""
    sent = failed = 0
    for endpoint, trial in db.execute(select(PushSub.endpoint, Trial).join(Trial, Trial.token == PushSub.token)).all():
        if not _due(db, trial, today, slot):
            continue
        claimed = db.execute(update(PushSub).where(
            PushSub.endpoint == endpoint, or_(PushSub.last_sent.is_(None), PushSub.last_sent != today),
        ).values(last_sent=today)).rowcount
        db.commit()
        if not claimed:
            continue
        result = send(endpoint)
        if result == "ok":
            sent += 1
            continue
        failed += 1
        if result == "gone":
            unsubscribe(db, trial.token, endpoint)
    return sent, failed
