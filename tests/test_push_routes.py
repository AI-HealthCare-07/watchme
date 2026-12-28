import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import push
from app.models import PushSub
from tests.test_push import FCM, push_env  # noqa: F401  (fixture)
from tests.test_routes import _set_day, _start_and_setup, client  # noqa: F401  (fixture)


def subs(client):  # noqa: F811
    with Session(client.engine) as s:
        return s.scalars(select(PushSub.endpoint)).all()


def test_sw_is_served_at_root(client):  # noqa: F811
    r = client.get("/sw.js")
    assert r.status_code == 200 and "text/javascript" in r.headers["content-type"]
    assert r.headers["cache-control"] == "no-cache"
    assert "오늘 하루 어땠어요? 10초면 기록돼요." in r.text


def test_trial_manifest(client):  # noqa: F811
    loc = _start_and_setup(client)
    m = client.get(f"{loc}/manifest.webmanifest").json()
    assert m["start_url"] == m["id"] == loc
    assert m["display"] == "standalone" and m["scope"] == "/" and len(m["icons"]) == 2
    assert client.get("/c/nope/manifest.webmanifest").status_code == 404


def test_check_page_links_trial_manifest(client):  # noqa: F811
    loc = _start_and_setup(client)
    html = client.get(loc).text
    assert f'<link rel="manifest" href="{loc}/manifest.webmanifest">' in html
    assert "/static/manifest.webmanifest" not in html
    assert "/static/manifest.webmanifest" in client.get("/").text


def test_subscribe_and_off(client, push_env):  # noqa: F811
    loc = _start_and_setup(client)
    assert client.post(f"{loc}/push", data={"endpoint": FCM}).status_code == 204
    assert subs(client) == [FCM]
    assert client.post(f"{loc}/push/off", data={"endpoint": FCM}).status_code == 204
    assert subs(client) == []


def test_subscribe_rejects(client, push_env):  # noqa: F811
    loc = _start_and_setup(client)
    assert client.post(f"{loc}/push", data={"endpoint": "https://evil.com/a"}).status_code == 400
    assert client.post(f"{loc}/push").status_code == 400
    assert client.post("/c/nope/push", data={"endpoint": FCM}).status_code == 404
    assert [client.post(f"{loc}/push", data={"endpoint": f"{FCM}{i}"}).status_code for i in range(6)] == [204] * 5 + [400]


@pytest.mark.parametrize("path", ["push", "push/off"])
def test_push_routes_are_rate_limited(client, push_env, path):  # noqa: F811
    loc = _start_and_setup(client)
    codes = {client.post(f"{loc}/{path}", data={"endpoint": FCM}).status_code for _ in range(31)}
    assert codes == {204, 429}


def test_push_routes_off_without_key(client, monkeypatch):  # noqa: F811
    monkeypatch.delenv("VAPID_PRIVATE_KEY", raising=False)
    loc = _start_and_setup(client)
    assert client.post(f"{loc}/push", data={"endpoint": FCM}).status_code == 404
    assert client.post(f"{loc}/push/off", data={"endpoint": FCM}).status_code == 404
    html = client.get(loc).text
    assert 'class="push"' not in html and "push.js" not in html


def test_push_box_shows_time(client, push_env):  # noqa: F811
    loc = _start_and_setup(client)
    html = client.get(loc).text
    assert 'data-time="저녁 9시"' in html and f'data-key="{push.public_key()}"' in html
    assert f'data-token="{loc.removeprefix("/c/")}"' in html and "/static/push.js" in html


def test_push_box_hidden_after_30_days(client, push_env):  # noqa: F811
    loc = _start_and_setup(client)
    _set_day(client, loc, 30)
    assert 'class="push"' in client.get(loc).text
    _set_day(client, loc, 31)
    assert 'class="push"' not in client.get(loc).text


def test_record_page_opens_with_bad_key(client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("VAPID_PRIVATE_KEY", "not-a-key")
    r = client.get(_start_and_setup(client))
    assert r.status_code == 200 and 'class="push"' not in r.text


def test_push_box_has_render_date(client, push_env):  # noqa: F811
    from app.clock import today_kst
    assert f'data-date="{today_kst().isoformat()}"' in client.get(_start_and_setup(client)).text
