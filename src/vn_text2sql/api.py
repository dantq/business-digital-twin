"""FastAPI backend for the 5-screen Vietnamese Text-to-SQL Web App & Evaluation Dashboard."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.request import ProxyHandler, build_opener

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .ast_guard import validate_sql_ast
from .config import EXCLUDED_OBJECTS, METADATA_DIR, PROJECT_ROOT, load_env
from .executor import ReadOnlyExecutor
from .fk_graph import ForeignKeyGraph
from .glossary import BusinessGlossary
from .llm_client import BaseLLMClient, OllamaLLMClient
from .pipeline import ABLATION_PRESETS, PipelineConfig, Text2SQLPipeline, format_answer_vi, get_ablation_config
from .public_benchmarks import load_vn_retailsql
from .schema_catalog import SchemaCatalog

WEB_DIR = PROJECT_ROOT / "web_text2sql"
BENCH_DIR = PROJECT_ROOT / "benchmarks" / "vn_retailsql"
EXP_DIR = PROJECT_ROOT / "experiments" / "vn_retailsql"
DEFAULT_AUDIT_DB = BENCH_DIR / "query_audit.sqlite3"
_DIRECT_OPENER = build_opener(ProxyHandler({}))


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


def _detect_ollama_models(timeout_s: float = 1.0) -> list[str]:
    try:
        with _DIRECT_OPENER.open("http://127.0.0.1:11434/api/tags", timeout=timeout_s) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        return [str(m.get("name")) for m in (payload.get("models") or []) if m.get("name")]
    except Exception:
        return []


def _init_audit_db(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path, timeout=5) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS query_audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                source TEXT NOT NULL,
                session_id TEXT,
                config_name TEXT NOT NULL,
                model_name TEXT NOT NULL,
                question_vi TEXT NOT NULL,
                action TEXT NOT NULL,
                sql TEXT,
                ast_valid INTEGER NOT NULL DEFAULT 0,
                row_count INTEGER NOT NULL DEFAULT 0,
                latency_ms REAL NOT NULL DEFAULT 0.0,
                error_category TEXT
            )
            """
        )
        conn.commit()


def _log_audit(
    db_path: Path,
    *,
    source: str,
    session_id: str | None,
    config_name: str,
    model_name: str,
    question_vi: str,
    action: str,
    sql: str | None,
    ast_valid: bool,
    row_count: int,
    latency_ms: float,
    error_category: str | None,
) -> None:
    with sqlite3.connect(db_path, timeout=5) as conn:
        conn.execute(
            """
            INSERT INTO query_audit (
                created_at, source, session_id, config_name, model_name,
                question_vi, action, sql, ast_valid, row_count, latency_ms, error_category
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                datetime.now(timezone.utc).isoformat(),
                source,
                session_id,
                config_name,
                model_name,
                question_vi[:500],
                action,
                sql,
                1 if ast_valid else 0,
                int(row_count),
                float(latency_ms),
                error_category,
            ),
        )
        conn.commit()


def create_app(
    *,
    llm_client: BaseLLMClient | None = None,
    audit_db_path: Path | None = None,
    executor: ReadOnlyExecutor | None = None,
) -> FastAPI:
    """Create the FastAPI application with optional dependency injection for testing."""
    load_env()
    catalog = SchemaCatalog.from_json(METADATA_DIR / "schema_catalog.json")
    fk_graph = ForeignKeyGraph.from_json(METADATA_DIR / "fk_graph.json")
    glossary = BusinessGlossary.from_json(METADATA_DIR / "business_glossary.json")
    train_examples = (
        load_vn_retailsql(BENCH_DIR / "train.json")
        if (BENCH_DIR / "train.json").exists()
        else []
    )
    db_executor = executor or ReadOnlyExecutor()
    default_llm: BaseLLMClient = llm_client or OllamaLLMClient()
    fixed_custom_llm = llm_client is not None

    audit_path = Path(audit_db_path or DEFAULT_AUDIT_DB)
    _init_audit_db(audit_path)

    base_pipeline = Text2SQLPipeline(
        catalog,
        fk_graph,
        glossary,
        default_llm,
        db_executor,
        train_examples=train_examples,
    )

    sessions: dict[str, list[str]] = {}
    session_lock = threading.RLock()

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
        exp_check = db_executor.explain_sql("SELECT 1 FROM master.stores LIMIT 1")
        models = _detect_ollama_models()
        return {
            "status": "ok" if exp_check.ok else "degraded",
            "db_name": catalog.db_name,
            "db_ok": exp_check.ok,
            "as_of": catalog.as_of,
            "audit_summary": catalog.audit_summary,
            "fk_edges": fk_graph.summary()["total_edges"],
            "glossary_terms": len(glossary.entries),
            "presets": list(ABLATION_PRESETS.keys()),
            "default_model": default_llm.model_name,
            "ollama_models": models,
        }

    @app.get("/api/schema")
    def get_schema() -> dict[str, Any]:
        return {
            "catalog": catalog.to_dict(),
            "excluded_objects": EXCLUDED_OBJECTS,
            "fk_graph": fk_graph.to_dict(),
            "glossary": glossary.to_dict(),
        }

    @app.get("/api/schema/join-path")
    def get_join_path(
        src: str = Query(..., description="Bảng nguồn"),
        dst: str = Query(..., description="Bảng đích"),
    ) -> dict[str, Any]:
        if src not in catalog.tables or dst not in catalog.tables:
            raise HTTPException(status_code=404, detail="Không tìm thấy bảng trong danh mục 68 đối tượng cho phép.")
        edges = fk_graph.shortest_join_path(src, dst)
        return {
            "src": src,
            "dst": dst,
            "hops": len(edges),
            "path": [
                {
                    "src_table": e.src_table,
                    "src_col": e.src_col,
                    "dst_table": e.dst_table,
                    "dst_col": e.dst_col,
                    "edge_type": e.edge_type,
                    "note": e.note,
                }
                for e in edges
            ],
        }

    @app.post("/api/chat")
    def post_chat(req: ChatRequest) -> dict[str, Any]:
        sid = (req.session_id or "").strip() or uuid.uuid4().hex[:12]
        with session_lock:
            if req.reset_session:
                sessions[sid] = []
            history = list(sessions.get(sid, []))

        try:
            preset = get_ablation_config(req.config)
        except KeyError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        cfg = PipelineConfig(
            name=preset.name,
            use_safety_guard=preset.use_safety_guard,
            use_few_shots=preset.use_few_shots and req.few_shot_k > 0,
            use_schema_retrieval=preset.use_schema_retrieval,
            use_fk_graph=preset.use_fk_graph,
            use_glossary=preset.use_glossary,
            use_value_linking=preset.use_value_linking,
            use_cost_routing=preset.use_cost_routing,
            use_annotations=preset.use_annotations,
            use_ast_guard=preset.use_ast_guard,
            use_explain_repair=preset.use_explain_repair,
            max_repairs=preset.max_repairs,
            schema_top_k=req.top_k,
            few_shot_k=req.few_shot_k,
            enforce_limit=True,
            enforce_domain_scope=preset.enforce_domain_scope,
            use_minimal_join_rules=preset.use_minimal_join_rules,
            use_decomposed_plan=preset.use_decomposed_plan,
            use_empty_result_repair=preset.use_empty_result_repair,
            use_complexity_router=preset.use_complexity_router,
            self_consistency_k=preset.self_consistency_k,
            self_consistency_temp=preset.self_consistency_temp,
        )

        active_pipeline = base_pipeline
        used_model = default_llm.model_name
        if (not fixed_custom_llm) and req.model and req.model.strip() and req.model.strip() != default_llm.model_name:
            used_model = req.model.strip()
            active_pipeline = Text2SQLPipeline(
                catalog,
                fk_graph,
                glossary,
                OllamaLLMClient(model_name=used_model),
                db_executor,
                train_examples=train_examples,
                config=cfg,
            )

        res = active_pipeline.run(
            req.question,
            question_id=f"WEB_{uuid.uuid4().hex[:8]}",
            history_questions=history,
            execute=True,
            config=cfg,
        )

        if res.action == "execute_sql" and not res.error_category:
            with session_lock:
                turns = sessions.setdefault(sid, [])
                turns.append(req.question.strip())
                if len(turns) > 8:
                    sessions[sid] = turns[-8:]

        with session_lock:
            history_turns = len(sessions.get(sid, []))

        _log_audit(
            audit_path,
            source="chat",
            session_id=sid,
            config_name=cfg.name,
            model_name=used_model,
            question_vi=req.question,
            action=res.action,
            sql=res.sql,
            ast_valid=res.ast_valid,
            row_count=len(res.rows),
            latency_ms=res.latency_ms,
            error_category=res.error_category,
        )

        return {
            "session_id": sid,
            "history_turns": history_turns,
            "config": cfg.name,
            "model": used_model,
            "action": res.action,
            "answer_vi": res.answer_vi,
            "sql": res.sql,
            "ast_valid": res.ast_valid,
            "columns": res.columns,
            "rows": res.rows,
            "row_count": len(res.rows),
            "linked_tables": res.linked_tables,
            "linked_columns": res.linked_columns,
            "glossary_terms": res.glossary_terms,
            "value_hints": res.value_hints,
            "prompt_chars": res.prompt_chars,
            "prompt_tokens": res.prompt_tokens,
            "completion_tokens": res.completion_tokens,
            "repair_attempts": res.repair_attempts,
            "repair_trace": res.repair_trace,
            "latency_ms": res.latency_ms,
            "error_category": res.error_category,
            "error_message": res.error_message,
        }

    @app.post("/api/sql/run")
    def post_sql_run(req: SqlRunRequest) -> dict[str, Any]:
        t0 = time.monotonic()
        ast_res = validate_sql_ast(req.sql, catalog, enforce_limit=req.enforce_limit)
        if not ast_res.valid or not ast_res.normalized_sql:
            elapsed = round((time.monotonic() - t0) * 1000.0, 2)
            _log_audit(
                audit_path,
                source="sql_viewer",
                session_id=None,
                config_name="AST_GUARD",
                model_name="manual",
                question_vi="[SQL Viewer]",
                action="blocked_ast",
                sql=req.sql,
                ast_valid=False,
                row_count=0,
                latency_ms=elapsed,
                error_category=ast_res.error_category,
            )
            return {
                "ast_valid": False,
                "explain_ok": False,
                "normalized_sql": None,
                "columns": [],
                "rows": [],
                "row_count": 0,
                "elapsed_ms": elapsed,
                "error_category": ast_res.error_category,
                "error_message": ast_res.error_message,
            }

        norm_sql = ast_res.normalized_sql
        exp_res = db_executor.explain_sql(norm_sql)
        if not exp_res.ok:
            elapsed = round((time.monotonic() - t0) * 1000.0, 2)
            _log_audit(
                audit_path,
                source="sql_viewer",
                session_id=None,
                config_name="AST_GUARD",
                model_name="manual",
                question_vi="[SQL Viewer]",
                action="explain_failed",
                sql=norm_sql,
                ast_valid=True,
                row_count=0,
                latency_ms=elapsed,
                error_category=exp_res.error_category,
            )
            return {
                "ast_valid": True,
                "explain_ok": False,
                "normalized_sql": norm_sql,
                "columns": [],
                "rows": [],
                "row_count": 0,
                "elapsed_ms": elapsed,
                "error_category": exp_res.error_category,
                "error_message": exp_res.error_message,
            }

        exec_res = db_executor.execute_sql(norm_sql)
        elapsed = round((time.monotonic() - t0) * 1000.0, 2)
        _log_audit(
            audit_path,
            source="sql_viewer",
            session_id=None,
            config_name="AST_GUARD",
            model_name="manual",
            question_vi="[SQL Viewer]",
            action="execute_sql" if exec_res.ok else "exec_failed",
            sql=norm_sql,
            ast_valid=True,
            row_count=exec_res.row_count,
            latency_ms=elapsed,
            error_category=exec_res.error_category,
        )
        return {
            "ast_valid": True,
            "explain_ok": True,
            "normalized_sql": norm_sql,
            "referenced_tables": ast_res.referenced_tables,
            "referenced_columns": ast_res.referenced_columns,
            "columns": exec_res.columns,
            "rows": exec_res.rows,
            "row_count": exec_res.row_count,
            "elapsed_ms": elapsed,
            "answer_vi": format_answer_vi(exec_res.rows, exec_res.columns, norm_sql) if exec_res.ok else "",
            "error_category": exec_res.error_category,
            "error_message": exec_res.error_message,
        }

    @app.get("/api/history")
    def get_history(limit: int = Query(default=40, ge=1, le=200)) -> dict[str, Any]:
        with sqlite3.connect(audit_path, timeout=5) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT id, created_at, source, session_id, config_name, model_name, question_vi, action, sql, ast_valid, row_count, latency_ms, error_category "
                "FROM query_audit ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return {"total": len(rows), "items": [dict(r) for r in rows]}

    @app.get("/api/eval/summary")
    def get_eval_summary() -> dict[str, Any]:
        manifest: dict[str, Any] = {}
        manifest_path = BENCH_DIR / "dataset_manifest.json"
        if manifest_path.exists():
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

        retrieval_reports: list[dict[str, Any]] = []
        multispider_retrieval: dict[str, Any] | None = None
        llm_reports: list[dict[str, Any]] = []
        if EXP_DIR.exists():
            for p in sorted(EXP_DIR.glob("retrieval_ablation_*.json")):
                retrieval_reports.append(json.loads(p.read_text(encoding="utf-8")))
            ms_ret_path = EXP_DIR / "multispider_vi_retrieval_dev.json"
            if ms_ret_path.exists():
                multispider_retrieval = json.loads(ms_ret_path.read_text(encoding="utf-8"))
            for p in sorted(EXP_DIR.glob("ablation_*.json")):
                raw = json.loads(p.read_text(encoding="utf-8"))
                # Omit verbose per_case rows from summary payload so HTTP stays lightweight
                slim_cfgs = {
                    k: {ck: cv for ck, cv in v.items() if ck != "per_case"}
                    for k, v in (raw.get("configs") or {}).items()
                }
                raw["configs"] = slim_cfgs
                raw.setdefault("benchmark", "VN-RetailSQL (PG)")
                llm_reports.append(raw)

        sample_questions: list[dict[str, Any]] = []
        test_path = BENCH_DIR / "test.json"
        if test_path.exists():
            test_rows = json.loads(test_path.read_text(encoding="utf-8")).get("examples", [])
            sample_questions = [
                {
                    "question_id": r["question_id"],
                    "category": r["category"],
                    "difficulty": r["difficulty"],
                    "expected_action": r["expected_action"],
                    "question_vi": r["question_vi"],
                    "gold_sql": r.get("gold_sql"),
                    "relevant_tables": r.get("relevant_tables", []),
                }
                for r in test_rows[:24]
            ]

        return {
            "dataset_manifest": manifest,
            "retrieval_reports": retrieval_reports,
            "multispider_retrieval": multispider_retrieval,
            "llm_ablation_reports": llm_reports,
            "sample_test_questions": sample_questions,
        }

    return app


app = create_app()
