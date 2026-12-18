"""FastAPI backend for the 5-screen Vietnamese Text-to-SQL Web App & Evaluation Dashboard."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .executor import ReadOnlyExecutor
from .llm_client import BaseLLMClient
from .service import (
    BENCH_DIR,
    DEFAULT_AUDIT_DB,
    EXP_DIR,
    WEB_DIR,
    VNText2SQLService,
    detect_ollama_models as _detect_ollama_models,
    init_audit_db as _init_audit_db,
    log_audit as _log_audit,
)

__all__ = [
    "BENCH_DIR",
    "ChatRequest",
    "DEFAULT_AUDIT_DB",
    "EXP_DIR",
    "SqlRunRequest",
    "WEB_DIR",
    "app",
    "create_app",
]


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=1000)
    session_id: str | None = None
    config: str = "B5"
    model: str | None = None
    top_k: int = Field(default=10, ge=4, le=20)
    few_shot_k: int = Field(default=4, ge=0, le=8)
    reset_session: bool = False


class SqlRunRequest(BaseModel):
    sql: str = Field(..., min_length=1, max_length=6000)
    enforce_limit: bool = True
    question: str | None = Field(default=None, max_length=1000)


def create_app(
    *,
    llm_client: BaseLLMClient | None = None,
    audit_db_path: Path | None = None,
    executor: ReadOnlyExecutor | None = None,
) -> FastAPI:
    """Create the FastAPI application with optional dependency injection for testing."""
    service = VNText2SQLService(
        llm_client=llm_client,
        audit_db_path=audit_db_path,
        executor=executor,
    )

    app = FastAPI(
        title="VN-Text2SQL Research & Analytics Assistant",
        version="1.0.0",
        description="Hệ thống Text-to-SQL tiếng Việt truy xuất ngữ cảnh lược đồ, kiểm soát AST và tự hiệu chỉnh.",
    )

    if WEB_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")

    @app.get("/", response_class=HTMLResponse)
    def serve_index() -> Any:
        index_path = WEB_DIR / "index.html"
        if not index_path.exists():
            return HTMLResponse("<h1>VN-Text2SQL API Running</h1><p>Frontend assets missing.</p>")
        return FileResponse(index_path)

    @app.get("/api/health")
    def get_health() -> dict[str, Any]:
        return service.health()

    @app.get("/api/schema")
    def get_schema() -> dict[str, Any]:
        return service.schema()

    @app.get("/api/schema/join-path")
    def get_join_path(
        src: str = Query(..., description="Bảng nguồn"),
        dst: str = Query(..., description="Bảng đích"),
    ) -> dict[str, Any]:
        try:
            return service.join_path(src, dst)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/chat")
    def post_chat(req: ChatRequest) -> dict[str, Any]:
        try:
            return service.chat(
                question=req.question,
                session_id=req.session_id,
                config=req.config,
                model=req.model,
                top_k=req.top_k,
                few_shot_k=req.few_shot_k,
                reset_session=req.reset_session,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/sql/run")
    def post_sql_run(req: SqlRunRequest) -> dict[str, Any]:
        try:
            return service.run_sql(
                sql=req.sql,
                enforce_limit=req.enforce_limit,
                question=req.question,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/history")
    def get_history(limit: int = Query(default=40, ge=1, le=200)) -> dict[str, Any]:
        return service.history(limit=limit)

    @app.get("/api/eval/summary")
    def get_eval_summary() -> dict[str, Any]:
        return service.eval_summary()

    return app


app = create_app()
