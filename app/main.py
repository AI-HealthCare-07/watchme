from contextlib import asynccontextmanager
from datetime import time
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException

from app import kakao, push
from app.admin import router as admin_router
from app.clock import slot_kst, today_kst
from app.db import get_db, init_db
from app.kakao_routes import router as kakao_router
from app.models import SendRun
from app.push_routes import router as push_router
from app.routes import _error, router


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Watchme", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
app.include_router(router)
app.include_router(kakao_router)
app.include_router(admin_router)
app.include_router(push_router)


@app.exception_handler(HTTPException)
def http_error(request: Request, exc: HTTPException):
    resp = _error(request, exc.status_code, "페이지를 찾을 수 없어요. 주소를 다시 확인해 주세요.")
    resp.headers.update(exc.headers or {})
    return resp


@app.exception_handler(RequestValidationError)
def bad_address(request: Request, _exc: RequestValidationError):  # ?day=abc처럼 숫자 자리에 글자
    return _error(request, 404, "페이지를 찾을 수 없어요. 주소를 다시 확인해 주세요.")


@app.exception_handler(Exception)
def unexpected_error(request: Request, _exc: Exception):  # 오류 내용은 서버 로그에 그대로 남는다
    return _error(request, 500, "문제가 생겼어요. 잠시 후 다시 시도해 주세요.")


@app.api_route("/healthz", methods=["GET", "HEAD"])
def healthz(db: Session = Depends(get_db)):
    """배포 훅과 외부 감시(UptimeRobot, HEAD로도 물음)가 본다. 누구나 열 수 있어 어디가 문제인지만 답한다."""
    try:
        ran_today = db.scalar(select(SendRun.day).where(SendRun.day == today_kst()).limit(1))
    except SQLAlchemyError:
        return JSONResponse({"ok": False, "problem": "db"}, 503)
    # 예약 발송은 30분마다 보낸 게 없어도 오늘 줄을 남긴다(scripts/send.py). 자정 직후에는 1시까지 기다린다
    if ran_today is None and slot_kst() >= time(1) and (push.enabled() or kakao.enabled()):
        return JSONResponse({"ok": False, "problem": "cron"}, 503)
    return {"ok": True}
