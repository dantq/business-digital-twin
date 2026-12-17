"""Framework-agnostic service layer for VN-Text2SQL (shared by FastAPI and legacy Retail Observatory server)."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.request import ProxyHandler, build_opener

from .ast_guard import validate_sql_ast
from .config import EXCLUDED_OBJECTS, METADATA_DIR, PROJECT_ROOT, load_env
from .executor import ReadOnlyExecutor
from .fk_graph import ForeignKeyGraph
from .glossary import BusinessGlossary
from .llm_client import BaseLLMClient, OllamaLLMClient
from .pipeline import (
    ABLATION_PRESETS,
    PipelineConfig,
    Text2SQLPipeline,
    format_answer_vi,
    get_ablation_config,
)
from .public_benchmarks import load_vn_retailsql
from .schema_catalog import SchemaCatalog

WEB_DIR = PROJECT_ROOT / "web_text2sql"
BENCH_DIR = PROJECT_ROOT / "benchmarks" / "vn_retailsql"
EXP_DIR = PROJECT_ROOT / "experiments" / "vn_retailsql"
DEFAULT_AUDIT_DB = BENCH_DIR / "query_audit.sqlite3"
_DIRECT_OPENER = build_opener(ProxyHandler({}))
_PLAN_TTL_SECONDS = 900.0
_MAX_PENDING_PLANS = 128


@dataclass
class PendingSQLPlan:
    """Short-lived AST+EXPLAIN-verified SQL plan waiting for human-in-the-loop confirmation."""

    plan_id: str
    session_id: str
    question: str
    effective_question: str
    config_name: str
    model_name: str
    sql: str
    ast_valid: bool
    linked_tables: list[str]
    linked_columns: list[str]
    glossary_terms: list[str]
    value_hints: list[str]
    repair_attempts: int
    repair_trace: list[dict[str, Any]]
    learned_rules: list[dict[str, str]]
    used_context: bool
    prompt_chars: int
    prompt_tokens: int
    completion_tokens: int
    prepare_latency_ms: float
    created_at: float


def detect_ollama_models(timeout_s: float = 1.0) -> list[str]:
    try:
        with _DIRECT_OPENER.open("http://127.0.0.1:11434/api/tags", timeout=timeout_s) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        return [str(m.get("name")) for m in (payload.get("models") or []) if m.get("name")]
    except Exception:
        return []


def init_audit_db(db_path: Path) -> None:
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


def log_audit(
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


class VNText2SQLService:
    """Thread-safe in-process service exposing all VN-Text2SQL endpoints without HTTP framework dependencies."""

    def __init__(
        self,
        *,
        llm_client: BaseLLMClient | None = None,
        audit_db_path: Path | None = None,
        executor: ReadOnlyExecutor | None = None,
    ) -> None:
        load_env()
        self.catalog = SchemaCatalog.from_json(METADATA_DIR / "schema_catalog.json")
        self.fk_graph = ForeignKeyGraph.from_json(METADATA_DIR / "fk_graph.json")
        self.glossary = BusinessGlossary.from_json(METADATA_DIR / "business_glossary.json")
        self.train_examples = (
            load_vn_retailsql(BENCH_DIR / "train.json")
            if (BENCH_DIR / "train.json").exists()
            else []
        )
        self.db_executor = executor or ReadOnlyExecutor()
        self.default_llm: BaseLLMClient = llm_client or OllamaLLMClient()
        self.fixed_custom_llm = llm_client is not None

        self.audit_path = Path(audit_db_path or DEFAULT_AUDIT_DB)
        init_audit_db(self.audit_path)

        self.base_pipeline = Text2SQLPipeline(
            self.catalog,
            self.fk_graph,
            self.glossary,
            self.default_llm,
            self.db_executor,
            train_examples=self.train_examples,
        )
        self._sessions: dict[str, list[str]] = {}
        self._session_last_sql: dict[str, str] = {}
        self._pending_plans: dict[str, PendingSQLPlan] = {}
        self._session_lock = threading.RLock()

    def _build_runtime(
        self,
        *,
        config: str,
        model: str | None,
        top_k: int,
        few_shot_k: int,
    ) -> tuple[PipelineConfig, Text2SQLPipeline, str]:
        if not (4 <= int(top_k) <= 20):
            raise ValueError("top_k phải nằm trong khoảng 4 đến 20.")
        if not (0 <= int(few_shot_k) <= 8):
            raise ValueError("few_shot_k phải nằm trong khoảng 0 đến 8.")
        try:
            preset = get_ablation_config(config)
        except KeyError as exc:
            raise ValueError(str(exc)) from exc

        cfg = PipelineConfig(
            name=preset.name,
            use_safety_guard=preset.use_safety_guard,
            use_few_shots=preset.use_few_shots and int(few_shot_k) > 0,
            use_schema_retrieval=preset.use_schema_retrieval,
            use_fk_graph=preset.use_fk_graph,
            use_glossary=preset.use_glossary,
            use_value_linking=preset.use_value_linking,
            use_cost_routing=preset.use_cost_routing,
            use_annotations=preset.use_annotations,
            use_ast_guard=preset.use_ast_guard,
            use_explain_repair=preset.use_explain_repair,
            max_repairs=preset.max_repairs,
            schema_top_k=int(top_k),
            few_shot_k=int(few_shot_k),
            enforce_limit=True,
            enforce_domain_scope=preset.enforce_domain_scope,
            use_minimal_join_rules=preset.use_minimal_join_rules,
            use_decomposed_plan=preset.use_decomposed_plan,
            use_empty_result_repair=preset.use_empty_result_repair,
            use_complexity_router=preset.use_complexity_router,
            self_consistency_k=preset.self_consistency_k,
            self_consistency_temp=preset.self_consistency_temp,
        )

        active_pipeline = self.base_pipeline
        used_model = self.default_llm.model_name
        if (
            (not self.fixed_custom_llm)
            and model
            and str(model).strip()
            and str(model).strip() != self.default_llm.model_name
        ):
            used_model = str(model).strip()
            active_pipeline = Text2SQLPipeline(
                self.catalog,
                self.fk_graph,
                self.glossary,
                OllamaLLMClient(model_name=used_model),
                self.db_executor,
                train_examples=self.train_examples,
                config=cfg,
            )
        return cfg, active_pipeline, used_model

    def _prune_plans_locked(self, now: float) -> None:
        expired = [pid for pid, pl in self._pending_plans.items() if now - pl.created_at > _PLAN_TTL_SECONDS]
        for pid in expired:
            self._pending_plans.pop(pid, None)
        while len(self._pending_plans) >= _MAX_PENDING_PLANS:
            oldest_key = min(self._pending_plans, key=lambda k: self._pending_plans[k].created_at)
            self._pending_plans.pop(oldest_key, None)

    def reset_session(self, session_id: str | None) -> bool:
        sid = str(session_id or "").strip()
        if not sid:
            return False
        with self._session_lock:
            self._sessions.pop(sid, None)
            self._session_last_sql.pop(sid, None)
            stale = [pid for pid, pl in self._pending_plans.items() if pl.session_id == sid]
            for pid in stale:
                self._pending_plans.pop(pid, None)
        return True

    def health(self) -> dict[str, Any]:
        exp_check = self.db_executor.explain_sql("SELECT 1 FROM master.stores LIMIT 1")
        models = detect_ollama_models()
        return {
            "status": "ok" if exp_check.ok else "degraded",
            "db_name": self.catalog.db_name,
            "db_ok": exp_check.ok,
            "as_of": self.catalog.as_of,
            "audit_summary": self.catalog.audit_summary,
            "fk_edges": self.fk_graph.summary()["total_edges"],
            "glossary_terms": len(self.glossary.entries),
            "presets": list(ABLATION_PRESETS.keys()),
            "default_model": self.default_llm.model_name,
            "ollama_models": models,
        }

    def schema(self) -> dict[str, Any]:
        return {
            "catalog": self.catalog.to_dict(),
            "excluded_objects": EXCLUDED_OBJECTS,
            "fk_graph": self.fk_graph.to_dict(),
            "glossary": self.glossary.to_dict(),
        }

    def join_path(self, src: str, dst: str) -> dict[str, Any]:
        if src not in self.catalog.tables or dst not in self.catalog.tables:
            raise LookupError("Không tìm thấy bảng trong danh mục 68 đối tượng cho phép.")
        edges = self.fk_graph.shortest_join_path(src, dst)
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

    def chat(
        self,
        *,
        question: str,
        effective_question: str | None = None,
        learned_rules: list[dict[str, str]] | None = None,
        session_id: str | None = None,
        config: str = "B5",
        model: str | None = None,
        top_k: int = 10,
        few_shot_k: int = 4,
        reset_session: bool = False,
    ) -> dict[str, Any]:
        q_raw = str(question or "").strip()
        q_eff = str(effective_question or q_raw).strip()
        if not q_raw or len(q_raw) > 1000:
            raise ValueError("Câu hỏi phải có độ dài từ 1 đến 1000 ký tự.")

        sid = (str(session_id or "").strip()) or uuid.uuid4().hex[:12]
        if len(sid) > 128:
            raise ValueError("session_id quá dài.")
        with self._session_lock:
            if reset_session:
                self._sessions[sid] = []
                self._session_last_sql.pop(sid, None)
            history = list(self._sessions.get(sid, []))
            prev_sql = self._session_last_sql.get(sid)

        cfg, active_pipeline, used_model = self._build_runtime(
            config=config, model=model, top_k=top_k, few_shot_k=few_shot_k
        )

        res = active_pipeline.run(
            q_eff,
            question_id=f"WEB_{uuid.uuid4().hex[:8]}",
            history_questions=history,
            previous_sql=prev_sql,
            execute=True,
            config=cfg,
        )

        if res.action == "execute_sql" and not res.error_category:
            with self._session_lock:
                if res.used_context:
                    turns = self._sessions.setdefault(sid, [])
                    turns.append(q_eff)
                    if len(turns) > 8:
                        self._sessions[sid] = turns[-8:]
                else:
                    self._sessions[sid] = [q_eff]
                if res.sql:
                    self._session_last_sql[sid] = str(res.sql)

        with self._session_lock:
            history_turns = len(self._sessions.get(sid, []))

        log_audit(
            self.audit_path,
            source="chat",
            session_id=sid,
            config_name=cfg.name,
            model_name=used_model,
            question_vi=q_raw,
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
            "used_context": bool(res.used_context),
            "question": q_raw,
            "effective_question": q_eff,
            "learned_rules": list(learned_rules or []),
            "as_of": self.catalog.as_of,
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

    def prepare(
        self,
        *,
        question: str,
        effective_question: str | None = None,
        learned_rules: list[dict[str, str]] | None = None,
        session_id: str | None = None,
        config: str = "B5",
        model: str | None = None,
        top_k: int = 10,
        few_shot_k: int = 4,
        reset_session: bool = False,
    ) -> dict[str, Any]:
        """Generate, AST-validate, and EXPLAIN-verify SQL without executing data rows (2-step confirmation)."""
        q_raw = str(question or "").strip()
        q_eff = str(effective_question or q_raw).strip()
        if not q_raw or len(q_raw) > 1000:
            raise ValueError("Câu hỏi phải có độ dài từ 1 đến 1000 ký tự.")

        sid = (str(session_id or "").strip()) or uuid.uuid4().hex[:12]
        if len(sid) > 128:
            raise ValueError("session_id quá dài.")
        with self._session_lock:
            if reset_session:
                self._sessions[sid] = []
                self._session_last_sql.pop(sid, None)
            history = list(self._sessions.get(sid, []))
            prev_sql = self._session_last_sql.get(sid)

        cfg, active_pipeline, used_model = self._build_runtime(
            config=config, model=model, top_k=top_k, few_shot_k=few_shot_k
        )

        res = active_pipeline.run(
            q_eff,
            question_id=f"PREP_{uuid.uuid4().hex[:8]}",
            history_questions=history,
            previous_sql=prev_sql,
            execute=False,
            config=cfg,
        )

        rules_list = list(learned_rules or [])
        can_confirm = (
            res.action == "execute_sql"
            and bool(res.sql)
            and res.error_category is None
            and ((not cfg.use_ast_guard) or res.ast_valid)
        )

        if not can_confirm:
            log_audit(
                self.audit_path,
                source="chat_prepare",
                session_id=sid,
                config_name=cfg.name,
                model_name=used_model,
                question_vi=q_raw,
                action=res.action,
                sql=res.sql,
                ast_valid=res.ast_valid,
                row_count=0,
                latency_ms=res.latency_ms,
                error_category=res.error_category,
            )
            return {
                "requires_confirmation": False,
                "plan_id": None,
                "session_id": sid,
                "history_turns": len(history),
                "used_context": bool(res.used_context),
                "question": q_raw,
                "effective_question": q_eff,
                "learned_rules": rules_list,
                "as_of": self.catalog.as_of,
                "config": cfg.name,
                "model": used_model,
                "action": res.action,
                "answer_vi": res.answer_vi,
                "sql": res.sql,
                "ast_valid": res.ast_valid,
                "columns": [],
                "rows": [],
                "row_count": 0,
                "linked_tables": res.linked_tables,
                "linked_columns": res.linked_columns,
                "glossary_terms": res.glossary_terms,
                "value_hints": res.value_hints,
                "repair_attempts": res.repair_attempts,
                "repair_trace": res.repair_trace,
                "latency_ms": res.latency_ms,
                "error_category": res.error_category,
                "error_message": res.error_message,
            }

        plan_id = f"vnplan_{uuid.uuid4().hex[:16]}"
        now = time.monotonic()
        plan = PendingSQLPlan(
            plan_id=plan_id,
            session_id=sid,
            question=q_raw,
            effective_question=q_eff,
            config_name=cfg.name,
            model_name=used_model,
            sql=str(res.sql),
            ast_valid=res.ast_valid,
            linked_tables=list(res.linked_tables),
            linked_columns=list(res.linked_columns),
            glossary_terms=list(res.glossary_terms),
            value_hints=list(res.value_hints),
            repair_attempts=res.repair_attempts,
            repair_trace=list(res.repair_trace),
            learned_rules=rules_list,
            used_context=bool(res.used_context),
            prompt_chars=res.prompt_chars,
            prompt_tokens=res.prompt_tokens,
            completion_tokens=res.completion_tokens,
            prepare_latency_ms=res.latency_ms,
            created_at=now,
        )
        with self._session_lock:
            self._prune_plans_locked(now)
            self._pending_plans[plan_id] = plan

        return {
            "requires_confirmation": True,
            "plan_id": plan_id,
            "session_id": sid,
            "history_turns": len(history),
            "used_context": bool(res.used_context),
            "question": q_raw,
            "effective_question": q_eff,
            "learned_rules": rules_list,
            "as_of": self.catalog.as_of,
            "config": cfg.name,
            "model": used_model,
            "action": "confirm_sql",
            "answer_vi": "Câu lệnh SQL chỉ đọc đã vượt qua kiểm định AST và EXPLAIN trên PostgreSQL. Vui lòng kiểm tra trước khi thực thi.",
            "sql": plan.sql,
            "ast_valid": plan.ast_valid,
            "linked_tables": plan.linked_tables,
            "linked_columns": plan.linked_columns,
            "glossary_terms": plan.glossary_terms,
            "value_hints": plan.value_hints,
            "repair_attempts": plan.repair_attempts,
            "repair_trace": plan.repair_trace,
            "latency_ms": plan.prepare_latency_ms,
            "error_category": None,
            "error_message": None,
        }

    def execute_plan(self, plan_id: str) -> dict[str, Any]:
        """Execute a previously prepared, AST+EXPLAIN-verified SQL plan once."""
        pid = str(plan_id or "").strip()
        if not pid:
            raise ValueError("plan_id không hợp lệ.")
        now = time.monotonic()
        with self._session_lock:
            self._prune_plans_locked(now)
            plan = self._pending_plans.pop(pid, None)
        if plan is None:
            raise ValueError("Kế hoạch truy vấn đã hết hạn hoặc đã được thực thi. Vui lòng gửi lại câu hỏi.")

        t0 = time.monotonic()
        exec_res = self.db_executor.execute_sql(plan.sql)
        exec_ms = round((time.monotonic() - t0) * 1000.0, 2)
        total_ms = round(plan.prepare_latency_ms + exec_ms, 2)

        if exec_res.ok:
            with self._session_lock:
                if plan.used_context:
                    turns = self._sessions.setdefault(plan.session_id, [])
                    turns.append(plan.effective_question)
                    if len(turns) > 8:
                        self._sessions[plan.session_id] = turns[-8:]
                else:
                    self._sessions[plan.session_id] = [plan.effective_question]
                self._session_last_sql[plan.session_id] = plan.sql
                history_turns = len(self._sessions.get(plan.session_id, []))
            answer_vi = format_answer_vi(exec_res.rows, exec_res.columns, plan.sql)
            err_cat = None
            err_msg = None
        else:
            with self._session_lock:
                history_turns = len(self._sessions.get(plan.session_id, []))
            answer_vi = f"Truy vấn gặp lỗi thực thi [{exec_res.error_category}]: {exec_res.error_message}"
            err_cat = exec_res.error_category
            err_msg = exec_res.error_message

        log_audit(
            self.audit_path,
            source="chat_confirmed",
            session_id=plan.session_id,
            config_name=plan.config_name,
            model_name=plan.model_name,
            question_vi=plan.question,
            action="execute_sql" if exec_res.ok else "exec_failed",
            sql=plan.sql,
            ast_valid=plan.ast_valid,
            row_count=exec_res.row_count,
            latency_ms=total_ms,
            error_category=err_cat,
        )

        return {
            "confirmed": True,
            "session_id": plan.session_id,
            "history_turns": history_turns,
            "used_context": plan.used_context,
            "question": plan.question,
            "effective_question": plan.effective_question,
            "learned_rules": plan.learned_rules,
            "as_of": self.catalog.as_of,
            "config": plan.config_name,
            "model": plan.model_name,
            "action": "execute_sql",
            "answer_vi": answer_vi,
            "sql": plan.sql,
            "ast_valid": plan.ast_valid,
            "columns": exec_res.columns,
            "rows": exec_res.rows,
            "row_count": exec_res.row_count,
            "linked_tables": plan.linked_tables,
            "linked_columns": plan.linked_columns,
            "glossary_terms": plan.glossary_terms,
            "value_hints": plan.value_hints,
            "prompt_chars": plan.prompt_chars,
            "prompt_tokens": plan.prompt_tokens,
            "completion_tokens": plan.completion_tokens,
            "repair_attempts": plan.repair_attempts,
            "repair_trace": plan.repair_trace,
            "latency_ms": total_ms,
            "exec_latency_ms": exec_ms,
            "error_category": err_cat,
            "error_message": err_msg,
        }

    def run_sql(self, *, sql: str, enforce_limit: bool = True) -> dict[str, Any]:
        sql_clean = str(sql or "").strip()
        if not sql_clean or len(sql_clean) > 6000:
            raise ValueError("Câu lệnh SQL phải có độ dài từ 1 đến 6000 ký tự.")

        t0 = time.monotonic()
        ast_res = validate_sql_ast(sql_clean, self.catalog, enforce_limit=bool(enforce_limit))
        if not ast_res.valid or not ast_res.normalized_sql:
            elapsed = round((time.monotonic() - t0) * 1000.0, 2)
            log_audit(
                self.audit_path,
                source="sql_viewer",
                session_id=None,
                config_name="AST_GUARD",
                model_name="manual",
                question_vi="[SQL Viewer]",
                action="blocked_ast",
                sql=sql_clean,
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
        exp_res = self.db_executor.explain_sql(norm_sql)
        if not exp_res.ok:
            elapsed = round((time.monotonic() - t0) * 1000.0, 2)
            log_audit(
                self.audit_path,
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

        exec_res = self.db_executor.execute_sql(norm_sql)
        elapsed = round((time.monotonic() - t0) * 1000.0, 2)
        log_audit(
            self.audit_path,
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

    def history(self, limit: int = 40) -> dict[str, Any]:
        lim = max(1, min(200, int(limit)))
        with sqlite3.connect(self.audit_path, timeout=5) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT id, created_at, source, session_id, config_name, model_name, question_vi, action, sql, ast_valid, row_count, latency_ms, error_category "
                "FROM query_audit ORDER BY id DESC LIMIT ?",
                (lim,),
            ).fetchall()
        return {"total": len(rows), "items": [dict(r) for r in rows]}

    def eval_summary(self) -> dict[str, Any]:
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
