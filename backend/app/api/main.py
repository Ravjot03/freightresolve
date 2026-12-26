"""The local API. Single analyst, this machine only."""

import json
import tempfile
import threading
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from alembic import command
from alembic.config import Config
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.agent.factory import build_runtime
from app.agent.runtime import ApprovalError, Runtime
from app.api import views
from app.config import ROOT, Settings
from app.db import models as db
from app.sim.carrier import BEHAVIORS

MAX_UPLOAD = 10 * 1024 * 1024
LOCAL_HOSTS = ["localhost", "127.0.0.1", "testserver"]


class Approve(BaseModel):
    message_id: int
    body_sha256: str


class Reject(BaseModel):
    reason: str = Field(min_length=1, max_length=500)
    action: Literal["accept", "rework"]


class Draft(BaseModel):
    message_id: int
    body: str = Field(min_length=1, max_length=10_000)


class Advance(BaseModel):
    days: int = Field(ge=1, le=365)


class Reply(BaseModel):
    behavior: Literal[BEHAVIORS]  # type: ignore[valid-type]


def migrate(url: str) -> None:
    config = Config(ROOT / "alembic.ini")
    config.set_main_option("sqlalchemy.url", url)
    config.set_main_option("script_location", str(ROOT / "backend" / "migrations"))
    command.upgrade(config, "head")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    state: dict = {"load": {"running": False, "done": 0, "total": 0, "error": None}}
    write_lock = threading.RLock()  # one analyst: changes happen one at a time

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        migrate(settings.database_url)
        runtime = build_runtime(settings)
        runtime.recover()  # finish whatever a restart interrupted, without sending twice
        state["runtime"] = runtime
        yield
        runtime.close()

    app = FastAPI(
        title="FreightResolve",
        description="Synthetic data, no real messages are sent.",
        lifespan=lifespan,
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=LOCAL_HOSTS)

    @app.middleware("http")
    async def same_machine_only(request: Request, call_next):
        # Another web page in the analyst's browser must not be able to change anything here.
        origin = request.headers.get("origin")
        if request.method != "GET" and origin:
            host = origin.split("://")[-1].rsplit(":", 1)[0]
            if host not in LOCAL_HOSTS:
                return JSONResponse({"detail": "cross-origin request refused"}, 403)
        return await call_next(request)

    @app.exception_handler(ApprovalError)
    async def approval_error(_request, error: ApprovalError):
        return JSONResponse({"detail": str(error)}, 409)

    def runtime() -> Runtime:
        return state["runtime"]

    def case_or_404(session: Session, case_id: str) -> db.Case:
        case = session.get(db.Case, case_id)
        if case is None:
            raise HTTPException(404, "no such case")
        return case

    @app.get("/api/health")
    def health() -> dict:
        with runtime().engine.connect() as connection:
            connection.exec_driver_sql("SELECT 1")
        return {"status": "ok", "llm_mode": settings.llm_mode}

    @app.get("/api/cases")
    def cases(status: str | None = None, sort: str = "id") -> dict:
        with Session(runtime().engine) as session:
            today = runtime().clock.now()
            result = views.queue(session, today.date(), status, sort)
        return {**result, "now": today, "llm_mode": settings.llm_mode, "load": state["load"]}

    @app.get("/api/cases/{case_id}")
    def case_detail(case_id: str) -> dict:
        with Session(runtime().engine) as session:
            now = runtime().clock.now()
            result = views.detail(session, case_or_404(session, case_id), now.date())
        return {**result, "now": now, "behavior": runtime().carrier.behavior(case_id),
                "behaviors": list(BEHAVIORS)}  # fmt: skip

    @app.post("/api/cases/{case_id}/approve")
    def approve(case_id: str, body: Approve) -> dict:
        with write_lock:
            runtime().approve(case_id, body.message_id, body.body_sha256)
        return {"ok": True}

    @app.post("/api/cases/{case_id}/reject")
    def reject(case_id: str, body: Reject) -> dict:
        with write_lock:
            with Session(runtime().engine) as session:
                case_or_404(session, case_id)
            runtime().reject(case_id, body.reason, body.action)
        return {"ok": True}

    @app.post("/api/cases/{case_id}/draft")
    def edit_draft(case_id: str, body: Draft) -> dict:
        with write_lock:
            sha = runtime().edit_draft(case_id, body.message_id, body.body)
        return {"body_sha256": sha}

    @app.post("/api/clock/advance")
    def advance(body: Advance) -> dict:
        with write_lock:
            runtime().advance(body.days)
        return {"now": runtime().clock.now()}

    @app.post("/api/sim/{case_id}/reply")
    def force_reply(case_id: str, body: Reply) -> dict:
        """Chooses how the carrier behaves and makes it answer now."""
        with write_lock:
            with Session(runtime().engine) as session:
                case_or_404(session, case_id)
            runtime().carrier.set_behavior(case_id, body.behavior)
            runtime().carrier.hurry(case_id)
            runtime().tick()
        return {"ok": True}

    @app.post("/api/demo/load", status_code=202)
    def load_demo() -> dict:
        if not (settings.demo_dir / "manifest.json").exists():
            raise HTTPException(409, "no dataset: run `make data` first")
        load = state["load"]
        if load["running"]:
            return load
        load.update(running=True, done=0, total=0, error=None)

        def progress(done: int, total: int) -> None:
            load.update(done=done, total=total)

        def work() -> None:
            try:
                with write_lock:
                    runtime().load_dataset(settings.demo_dir, progress)
                load["done"] = load["total"]
            except Exception as error:  # reported to the screen, not swallowed
                load["error"] = f"{type(error).__name__}: {error}"
                raise
            finally:
                load["running"] = False

        threading.Thread(target=work, daemon=True).start()
        return load

    @app.post("/api/documents", status_code=201)
    def upload(
        file: Annotated[UploadFile, File()],
        type: Annotated[Literal["invoice", "bol", "pod", "certificate", "agreement"], Form()],
        received_date: Annotated[date | None, Form()] = None,
    ) -> dict:
        content = file.file.read(MAX_UPLOAD + 1)
        if len(content) > MAX_UPLOAD:
            raise HTTPException(413, "file is larger than 10 MB")
        if not content.startswith(b"%PDF-"):
            raise HTTPException(415, "only PDF files are accepted")
        with tempfile.TemporaryDirectory() as temporary, write_lock:
            path = Path(temporary) / "upload.pdf"  # never the client's file name
            path.write_bytes(content)
            run = runtime()
            with Session(run.engine) as session, session.begin():
                loaded = run.ingestor.ingest(
                    session, path, type, received_date=received_date or run.clock.now().date()
                )
            run.flush_calls()
            case_id = None
            if loaded.invoice_id and not loaded.duplicate:
                case_id = run.open_case(loaded.invoice_id)
        return {
            "document_id": loaded.document_id,
            "readable": loaded.readable,
            "duplicate": loaded.duplicate,
            "case_id": case_id,
        }

    @app.get("/api/documents/{document_id}/file")
    def document_file(document_id: int) -> FileResponse:
        with Session(runtime().engine) as session:
            document = session.get(db.Document, document_id)
            if document is None:
                raise HTTPException(404, "no such document")
            path = document.file_path
        return FileResponse(path, media_type="application/pdf", content_disposition_type="inline")

    @app.get("/api/metrics")
    def metrics() -> dict:
        with Session(runtime().engine) as session:
            queue = views.queue(session, runtime().clock.now().date(), None, "id")
            calls = session.scalars(select(db.ModelCall)).all()
            documents = session.scalar(select(func.count()).select_from(db.Document))
        report = ROOT / "reports" / "eval.json"
        return {
            "operational": {
                "cases": queue["counts"],
                **queue["totals"],
                "documents": documents,
                "model_calls": len(calls),
                "model_cost_usd": str(sum((c.cost_usd for c in calls), 0)),
            },
            "evaluation": json.loads(report.read_text()) if report.exists() else None,
        }

    return app


app = create_app()
