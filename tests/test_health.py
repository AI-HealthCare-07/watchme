from datetime import time

import pytest
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app import main
from app.clock import today_kst
from app.db import get_db
from app.metrics import record_run
from tests.test_push_routes import push_env  # noqa: F401
from tests.test_routes import client  # noqa: F401


def _at(monkeypatch, hour, minute=0):
    monkeypatch.setattr(main, "slot_kst", lambda: time(hour, minute))


def test_healthz(client, monkeypatch):  # noqa: F811
    _at(monkeypatch, 12)
    r = client.get("/healthz")  # 알림 기능이 꺼져 있으면 예약 발송은 보지 않는다
    assert r.status_code == 200
    assert r.json() == {"ok": True}


def test_healthz_answers_head(client, monkeypatch):  # noqa: F811
    _at(monkeypatch, 12)
    assert client.head("/healthz").status_code == 200  # 외부 감시(UptimeRobot)는 HEAD로 물을 수 있다


def test_healthz_db_down(client):  # noqa: F811
    class Down:
        def scalar(self, *_):
            raise OperationalError("select", {}, Exception("secret-host refused"))
    main.app.dependency_overrides[get_db] = lambda: Down()
    r = client.get("/healthz")
    assert r.status_code == 503 and r.json() == {"ok": False, "problem": "db"}


@pytest.mark.parametrize("hour,minute,ran,status", [
    (0, 30, False, 200),  # 자정 직후에는 아직 안 돌았을 수 있다
    (1, 0, False, 503),
    (21, 0, False, 503),
    (21, 0, True, 200),
])
def test_healthz_sees_stopped_cron(client, push_env, monkeypatch, hour, minute, ran, status):  # noqa: F811
    _at(monkeypatch, hour, minute)
    if ran:
        with Session(client.engine) as s:
            record_run(s, today_kst(), "push", 0, 0)
    r = client.get("/healthz")
    assert r.status_code == status
    assert r.json() == ({"ok": True} if status == 200 else {"ok": False, "problem": "cron"})
