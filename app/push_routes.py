"""저녁 폰 알림 경로: 서비스 워커, 체험별 매니페스트, 켜기·끄기. 키가 없으면 켜기·끄기는 404."""
import json
import time

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from sqlalchemy.orm import Session

from app import push
from app.db import get_db
from app.ratelimit import client_ip
from app.routes import DAY_PER_IP, STATIC, _error, _too_many
from app.service import get_trial

router = APIRouter()


def _require_enabled():
    if not push.enabled():
        raise HTTPException(404)


@router.get("/sw.js")
def service_worker():
    # /static 아래에 두면 /c/<token> 범위로 등록할 수 없어서 맨 위 경로로 낸다
    return FileResponse(STATIC / "sw.js", media_type="text/javascript", headers={"Cache-Control": "no-cache"})


@router.get("/c/{token}/manifest.webmanifest")
def trial_manifest(request: Request, token: str, db: Session = Depends(get_db)):
    """홈 화면 아이콘이 내 기록 화면으로 열리게 한다. 아이폰 알림은 display=standalone이어야 켤 수 있다."""
    if get_trial(db, token) is None:
        return _error(request, 404, "체험을 찾을 수 없어요.")
    base = json.loads((STATIC / "manifest.webmanifest").read_text(encoding="utf-8"))
    return JSONResponse(base | {"id": f"/c/{token}", "start_url": f"/c/{token}", "scope": "/", "display": "standalone"},
                        media_type="application/manifest+json")


@router.post("/c/{token}/push", dependencies=[Depends(_require_enabled)])
def push_on(request: Request, token: str, endpoint: str = Form(""), db: Session = Depends(get_db)):
    if not DAY_PER_IP.hit(client_ip(request), time.time()):
        return _too_many(request)
    if get_trial(db, token) is None:
        return _error(request, 404, "체험을 찾을 수 없어요.")
    if not push.valid_endpoint(endpoint):
        return _error(request, 400, "이 기기에는 알림을 켤 수 없어요.")
    if not push.subscribe(db, token, endpoint):
        return _error(request, 409, f"알림은 기기 {push.MAX_DEVICES}대까지 켤 수 있어요.")
    return Response(status_code=204)


@router.post("/c/{token}/push/off", dependencies=[Depends(_require_enabled)])
def push_off(request: Request, token: str, endpoint: str = Form(""), db: Session = Depends(get_db)):
    if not DAY_PER_IP.hit(client_ip(request), time.time()):
        return _too_many(request)
    push.unsubscribe(db, token, endpoint)
    return Response(status_code=204)
