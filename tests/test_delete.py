"""내 기록 지우기: 이어진 도전까지 전부, 남의 것은 그대로."""
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select

from app import accounts, push
from app.clock import today_kst
from app.db import Base
from app.models import AiPick, KakaoAccount, NextTrial, SentMessage, TestTrial, Trial
from app.service import decide_level, delete_records, next_trial, save_day, save_setup
from tests.test_kakao_routes import (  # noqa: F401
    client, count_accounts, db_of, fake_kakao, kakao_api, kakao_env, login,
)
from tests.test_routes import _set_day, _start_and_setup, _start_only
from tests.test_service import GOOD_SETUP, _start, db  # noqa: F401

FCM = "https://fcm.googleapis.com/fcm/send/"


@pytest.fixture
def token_key(monkeypatch):
    from cryptography.fernet import Fernet
    monkeypatch.setenv("TOKEN_KEY", Fernet.generate_key().decode())


def _full(db, kakao_id=None):  # noqa: F811
    """모든 표에 줄이 하나씩 있는 체험."""
    t = _start(db)
    save_setup(db, t.token, **GOOD_SETUP)
    save_day(db, t.token, 1, True, 80.0)
    decide_level(db, t.token, 1, True)
    db.add_all([AiPick(token=t.token, request="r", excluded="[]", reason="x", status="ok"), TestTrial(token=t.token)])
    db.commit()
    push.subscribe(db, t.token, FCM + t.token)
    if kakao_id:
        accounts.save_account(db, kakao_id, "r", True)
        accounts.link(db, t.token, kakao_id)
    return t


def _tables_with(db, token):  # noqa: F811
    """토큰이 남아 있는 표 이름. 새 표가 생겨도 자동으로 검사한다."""
    return {t.name for t in Base.metadata.sorted_tables for c in t.columns
            if c.name in ("token", "next_token") and db.execute(select(t).where(c == token)).first()}


def test_delete_clears_every_table(db, token_key):  # noqa: F811
    mine, other = _full(db, 1), _full(db, 2)
    nxt = next_trial(db, mine, today_kst())
    accounts.claim(db, 1, today_kst(), "morning")
    m, n, o = mine.token, nxt.token, other.token
    assert _tables_with(db, m) == {"trials", "day_logs", "week_decisions", "trial_owners", "next_trials", "ai_picks",
                                   "test_trials", "push_subs"}
    before = _tables_with(db, o)
    assert len(delete_records(db, m)) == 1  # 연결을 끊을 카카오 토큰
    assert _tables_with(db, m) == set() and _tables_with(db, n) == set()
    assert db.get(KakaoAccount, 1) is None and not db.scalars(select(SentMessage)).all()
    assert _tables_with(db, o) == before and db.get(KakaoAccount, 2) is not None


@pytest.mark.parametrize("which", [0, 1, 2])
def test_delete_from_any_link_in_chain(db, which):  # noqa: F811
    a = _full(db)
    b = next_trial(db, a, today_kst())
    c = next_trial(db, b, today_kst())
    delete_records(db, [a.token, b.token, c.token][which])
    assert not db.scalars(select(Trial)).all() and not db.scalars(select(NextTrial)).all()


def test_delete_keeps_kakao_with_other_trial(db, token_key):  # noqa: F811
    a, b = _full(db, 1), _start(db)
    accounts.link(db, b.token, 1)
    assert delete_records(db, a.token) == []
    assert accounts.owner_of(db, b.token).kakao_id == 1


def test_delete_flow(client):  # noqa: F811
    loc = _start_and_setup(client)
    assert f'href="{loc}/delete"' in client.get(loc).text
    page = client.get(f"{loc}/delete").text
    for text in ("기록을 모두 지울까요?", "되돌릴 수 없어요", "백업", "모두 지우기", f'action="{loc}/delete"', f'href="{loc}"'):
        assert text in page
    assert client.get(loc).status_code == 200  # 확인 화면을 여는 것만으로는 지워지지 않음
    r = client.post(f"{loc}/delete")
    assert r.status_code == 303 and r.headers["location"] == "/deleted"
    assert "모두 지웠어요" in client.get("/deleted").text
    assert client.get(loc).status_code == 404
    assert client.get(f"{loc}/delete").status_code == 404
    again = client.post(f"{loc}/delete")  # 두 번 눌러도 오류가 아니라 완료 화면
    assert again.status_code == 303 and again.headers["location"] == "/deleted"


def test_delete_link_on_report_and_before_setup(client):  # noqa: F811
    loc = _start_and_setup(client)
    _set_day(client, loc, 31)
    assert f'href="{loc}/delete"' in client.get(f"{loc}/report").text
    early = _start_only(client).removesuffix("/result")
    assert client.get(f"{early}/delete").status_code == 200
    assert client.post(f"{early}/delete").status_code == 303


@pytest.mark.parametrize("kakao_up", [True, False])
def test_delete_unlinks_kakao_even_if_it_fails(client, kakao_env, monkeypatch, kakao_up):  # noqa: F811
    seen = kakao_api(monkeypatch)
    loc = _start_and_setup(client)
    login(client, f"{loc}/kakao")
    if not kakao_up:
        fake_kakao(monkeypatch, lambda r: httpx.Response(500, text="down"))
    assert client.post(f"{loc}/delete").status_code == 303
    assert count_accounts(client) == 0 and client.get(loc).status_code == 404
    assert any(r.url.path == "/v1/user/unlink" for r in seen) is kakao_up


def test_delete_works_after_kakao_keys_removed(client, kakao_env, monkeypatch):  # noqa: F811
    kakao_api(monkeypatch)
    loc = _start_and_setup(client)
    login(client, f"{loc}/kakao")
    for name in ("KAKAO_REST_API_KEY", "KAKAO_CLIENT_SECRET", "TOKEN_KEY"):
        monkeypatch.delenv(name, raising=False)
    assert client.post(f"{loc}/delete").status_code == 303 and count_accounts(client) == 0
