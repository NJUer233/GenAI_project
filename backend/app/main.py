import asyncio
import contextlib
import logging
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import admin, applications, copilot, documents, features, meta, ratings, sessions, upskill
from app.core.config import get_settings
from app.core.errors import register_error_handlers
from app.core.logging import request_id_var, setup_logging
from app.db.session import SessionLocal, init_db
from app.services.jobs import recover_interrupted
from app.services.retention import purge_expired

log = logging.getLogger("careerpilot")


async def _purge_loop(interval_s: int = 3600) -> None:
    while True:
        try:
            with SessionLocal() as db:
                await asyncio.to_thread(purge_expired, db)
        except Exception:
            log.exception("purge failed")
        await asyncio.sleep(interval_s)


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    with SessionLocal() as db:
        recover_interrupted(db)
    task = asyncio.create_task(_purge_loop())
    yield
    task.cancel()


def create_app() -> FastAPI:
    settings = get_settings()
    setup_logging()
    app = FastAPI(
        title=settings.app_name,
        version="2.0.0",
        description="CareerPilot：求职准备 Agent。简历–JD 匹配、面试题与回答反馈、多轮模拟面试、简历体检与润色、STAR 故事库、求职文书、公司调研、能力提升计划与练手项目核验、投递跟踪，以及可调用全部能力的求职助手对话。",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID"],
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
        request.state.request_id = rid
        token = request_id_var.set(rid)
        t0 = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            request_id_var.reset(token)
        response.headers["X-Request-ID"] = rid
        log.info(
            "request",
            extra={"extra_fields": {
                "request_id": rid, "method": request.method, "path": request.url.path,
                "status": response.status_code, "ms": int((time.perf_counter() - t0) * 1000),
            }},
        )
        return response

    register_error_handlers(app)
    for r in (meta.router, sessions.router, documents.router, applications.router,
              applications.question_router, features.router, upskill.router, copilot.router, ratings.router,
              admin.router):
        app.include_router(r, prefix=settings.api_prefix)
    return app


app = create_app()
