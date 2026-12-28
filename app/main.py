from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from app.admin import router as admin_router
from app.db import init_db
from app.kakao_routes import router as kakao_router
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


@app.get("/healthz")
def healthz():
    return {"ok": True}
