"""后台任务执行器：线程池里运行耗时的 Agent 任务，进度事件逐条写库。

单进程部署够用；需要多实例或任务持久化重试时，可把 submit 换成 Celery / RQ，接口不变。
"""

import logging
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError
from app.db.models import Job, utcnow

log = logging.getLogger(__name__)

Emit = Callable[[dict], None]
JobFn = Callable[[Session, Emit], dict]


@lru_cache
def _executor(max_workers: int) -> ThreadPoolExecutor:
    return ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="cp-job")


def create_job(db: Session, *, workspace_id: str, kind: str, params: dict, application_id: str | None,
               prompt_version: str = "") -> Job:
    job = Job(workspace_id=workspace_id, application_id=application_id, kind=kind, params=params,
              prompt_version=prompt_version, events=[])
    db.add(job)
    db.commit()
    return job


def submit(bind: Engine, settings: Settings, job_id: str, fn: JobFn) -> None:
    if settings.jobs_inline:
        _execute(bind, job_id, fn)
    else:
        _executor(settings.jobs_max_workers).submit(_execute, bind, job_id, fn)


def _execute(bind: Engine, job_id: str, fn: JobFn) -> None:
    """任务状态 / 进度事件与业务写入用两个会话分开提交。

    进度事件写在控制会话 ctl 里随时提交，不会顺带提交业务会话 db 里做了一半的写入；
    任务失败时 db 整体回滚，成功时先提交 db 再标记成功，避免出现"任务成功但数据没写进去"。
    """
    with Session(bind=bind) as ctl, Session(bind=bind) as db:
        job = ctl.get(Job, job_id)
        if job is None:
            return
        job.status = "running"
        job.started_at = utcnow()
        ctl.commit()
        t0 = time.monotonic()
        events: list[dict] = list(job.events or [])

        def _save_events() -> None:
            job.events = list(events)  # 重新赋值，JSON 列才会被识别为已修改
            try:
                ctl.commit()
            except OperationalError:
                # SQLite 下业务会话可能正持有写锁：先留在内存，下一次事件或任务结束时一并写入
                ctl.rollback()
                log.warning("job event write deferred", extra={"extra_fields": {"job_id": job_id}})

        def emit(event: dict) -> None:
            events.append({"seq": len(events) + 1, "t": round(time.monotonic() - t0, 1), **event})
            _save_events()

        try:
            result = fn(db, emit)
            db.commit()
            status, error = "succeeded", None
        except AppError as e:
            db.rollback()
            result, status, error = None, "failed", e.message[:500]
        except Exception as e:
            db.rollback()
            log.exception("job failed", extra={"extra_fields": {"job_id": job_id}})
            result, status, error = None, "failed", f"内部错误：{type(e).__name__}"
        job.events = list(events)
        job.result, job.status, job.error = result, status, error
        job.finished_at = utcnow()
        ctl.commit()


def recover_interrupted(db: Session) -> int:
    """服务重启时，把上次没跑完的任务标记为失败，前端可提示用户重试。"""
    stale = db.query(Job).filter(Job.status.in_(["queued", "running"])).all()
    for job in stale:
        job.status, job.error, job.finished_at = "failed", "服务重启导致任务中断，请重新发起", utcnow()
    db.commit()
    return len(stale)
