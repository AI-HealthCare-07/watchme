"""아침·저녁 카톡과 저녁 폰 알림 발송. 서버 cron(KST)이 30분마다(매시 0·30분) 실행.
지금 시각의 30분 칸이 아침 시각인 사람에게 아침 메시지, 저녁 시각인 사람에게 저녁 메시지와 폰 알림을 보낸다.

  docker compose exec -T app python -m scripts.send
"""
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app import kakao, push
from app.clock import slot_kst, today_kst
from app.db import SessionLocal
from app.metrics import record_run
from app.notify import send_all


def run(db: Session, now: datetime) -> None:
    today, slot = today_kst(now), slot_kst(now)
    results = []
    # 폰 알림 먼저: 카톡 쪽 오류가 폰 알림을 막지 않게
    if push.enabled():
        try:
            results.append(("push", *push.send_due(db, today, slot)))
        except Exception as e:  # 폰 알림 오류가 카톡 발송을 막지 않게
            db.rollback()
            print(f"push run error: {type(e).__name__}")
            results.append(("push", 0, 1))
        record_run(db, today, *results[-1])  # 0이라도 남겨서 cron이 도는지 /admin에서 보이게
    if kakao.enabled():
        for kind in ("morning", "evening"):
            results.append((kind, *send_all(db, kind, today, slot)))
            record_run(db, today, *results[-1])
    for kind, sent, failed in results:
        if sent or failed:
            print(f"{today} {slot:%H:%M} {kind} sent={sent} failed={failed}")


if __name__ == "__main__":
    with SessionLocal() as db:
        run(db, datetime.now(UTC))
