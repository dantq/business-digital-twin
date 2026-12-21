"""Framework-agnostic service layer for VN-Text2SQL (shared by FastAPI and legacy Retail Observatory server)."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.request import ProxyHandler, build_opener

import sqlglot

from .ast_guard import validate_execution_sanity, validate_sql_ast, validate_sql_semantics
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
    referenced_tables: list[str] = field(default_factory=list)
    semantic_valid: bool = True
    query_plan: dict[str, Any] | None = None


_PREFERRED_OLLAMA_PREFIXES: tuple[str, ...] = (
    "vn-retailsql-coder",
    "vn-text2sql",
    "qwen2.5-coder",
    "qwen2.5:7b",
    "qwen2.5:3b",
    "qwen2.5:1.5b",
    "qwen2.5",
)

# Legacy custom Modelfiles (e.g., 29-table Root-Cause-Analysis eos-copilot) have incompatible
# hardcoded system prompts / num_gpu settings and must never hijack Text-to-SQL defaults.
_INCOMPATIBLE_DEFAULT_PREFIXES: tuple[str, ...] = ("eos-copilot",)


def _is_incompatible_default_model(name: str) -> bool:
    low = str(name or "").strip().lower()
    if not low:
        return False
    return any(low.startswith(prefix) or prefix in low for prefix in _INCOMPATIBLE_DEFAULT_PREFIXES)


def _rank_ollama_models(models: list[str]) -> list[str]:
    """Order installed Ollama tags with Text-to-SQL-compatible preferred models first."""
    deduped: list[str] = []
    seen: set[str] = set()
    for raw in models or []:
        cand = str(raw).strip()
        if cand and cand not in seen:
            seen.add(cand)
            deduped.append(cand)

    def _priority(name: str) -> tuple[int, int, str]:
        low = name.lower()
        if _is_incompatible_default_model(low):
            return (2, len(_PREFERRED_OLLAMA_PREFIXES) + 1, low)
        for idx, prefix in enumerate(_PREFERRED_OLLAMA_PREFIXES):
            if low.startswith(prefix) or prefix in low:
                return (0, idx, low)
        return (1, len(_PREFERRED_OLLAMA_PREFIXES), low)

    return sorted(deduped, key=_priority)


def detect_ollama_models(timeout_s: float = 1.0) -> list[str]:
    try:
        with _DIRECT_OPENER.open("http://127.0.0.1:11434/api/tags", timeout=timeout_s) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        return [str(m.get("name")) for m in (payload.get("models") or []) if m.get("name")]
    except Exception:
        return []


def detect_installed_ollama_manifests(ollama_dir: Path | None = None) -> list[str]:
    """Scan local ~/.ollama manifests so installed models remain discoverable when Ollama daemon is off."""
    base = (ollama_dir or (Path.home() / ".ollama")) / "models" / "manifests" / "registry.ollama.ai"
    if not base.exists():
        return []
    found: list[str] = []
    lib_dir = base / "library"
    if lib_dir.exists():
        for family_dir in sorted(p for p in lib_dir.iterdir() if p.is_dir()):
            for tag_file in sorted(p for p in family_dir.iterdir() if p.is_file()):
                found.append(f"{family_dir.name}:{tag_file.name}")
    for ns_dir in sorted(p for p in base.iterdir() if p.is_dir() and p.name != "library"):
        for family_dir in sorted(p for p in ns_dir.iterdir() if p.is_dir()):
            for tag_file in sorted(p for p in family_dir.iterdir() if p.is_file()):
                name = f"{ns_dir.name}/{family_dir.name}:{tag_file.name}"
                if name not in found:
                    found.append(name)
    return found


def choose_preferred_ollama_model(
    available: list[str],
    requested: str | None = None,
    *,
    allow_incompatible_explicit: bool = False,
) -> str:
    """Resolve an installed Ollama model tag, ignoring incompatible legacy .env defaults."""
    avail = [str(m).strip() for m in (available or []) if str(m).strip()]
    req = str(requested).strip() if requested else ""
    compatible_avail = [m for m in avail if not _is_incompatible_default_model(m)]
    if not avail:
        if req and (allow_incompatible_explicit or not _is_incompatible_default_model(req)):
            return req
        return "qwen2.5:1.5b"
    if req and req in avail:
        if allow_incompatible_explicit or not _is_incompatible_default_model(req):
            return req
    search_pool = compatible_avail or avail
    for prefix in _PREFERRED_OLLAMA_PREFIXES:
        for cand in search_pool:
            if cand.lower().startswith(prefix) or prefix in cand.lower():
                return cand
    return search_pool[0]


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
        self.fixed_custom_llm = llm_client is not None
        if not self.fixed_custom_llm and self.catalog.dialect == "postgres":
            try:
                ds_res = self.db_executor.execute_sql(
                    "SELECT processed_until::text AS as_of, start_date::text AS start_date FROM simulation.dataset LIMIT 1"
                )
                if ds_res.ok and ds_res.rows:
                    row0 = ds_res.rows[0]
                    if row0.get("as_of"):
                        self.catalog.as_of = str(row0["as_of"])
                    if row0.get("start_date"):
                        self.catalog.start_date = str(row0["start_date"])[:10]
            except Exception:
                pass
        if llm_client is not None:
            self.default_llm: BaseLLMClient = llm_client
        else:
            avail = detect_ollama_models() or detect_installed_ollama_manifests()
            resolved_default = choose_preferred_ollama_model(avail, os.getenv("RETAIL_AI_MODEL"))
            self.default_llm = OllamaLLMClient(model_name=resolved_default)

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

    def record_external_turn(self, session_id: str | None, question_vi: str) -> int:
        """Record a non-SQL specialized tool turn into session history so follow-ups retain context."""
        sid = str(session_id or "").strip()
        q_clean = str(question_vi or "").strip()
        if not sid or not q_clean:
            return 0
        with self._session_lock:
            turns = self._sessions.setdefault(sid, [])
            turns.append(q_clean)
            if len(turns) > 8:
                self._sessions[sid] = turns[-8:]
            return len(self._sessions[sid])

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
        if not self.fixed_custom_llm:
            avail = detect_ollama_models() or detect_installed_ollama_manifests()
            explicit_request = bool(model and str(model).strip())
            requested = str(model).strip() if explicit_request else self.default_llm.model_name
            resolved = choose_preferred_ollama_model(
                avail,
                requested,
                allow_incompatible_explicit=explicit_request,
            )
            if resolved != self.default_llm.model_name:
                used_model = resolved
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
        live_models = detect_ollama_models()
        installed_models = detect_installed_ollama_manifests()
        models = _rank_ollama_models(live_models or installed_models)
        default_model = (
            self.default_llm.model_name
            if self.fixed_custom_llm
            else choose_preferred_ollama_model(models, self.default_llm.model_name)
        )
        return {
            "status": "ok" if exp_check.ok else "degraded",
            "db_name": self.catalog.db_name,
            "db_ok": exp_check.ok,
            "ollama_running": bool(live_models),
            "installed_models": _rank_ollama_models(installed_models),
            "as_of": self.catalog.as_of,
            "audit_summary": self.catalog.audit_summary,
            "fk_edges": self.fk_graph.summary()["total_edges"],
            "glossary_terms": len(self.glossary.entries),
            "presets": ["V2_E6", "V2_E7", *list(ABLATION_PRESETS.keys())],
            "default_model": default_model,
            "ollama_models": models,
            "start_date": getattr(self.catalog, "start_date", "2022-01-01"),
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

    def _resolve_llm_client(self, model: str | None) -> tuple[BaseLLMClient, str]:
        if self.fixed_custom_llm:
            return self.default_llm, self.default_llm.model_name
        avail = detect_ollama_models() or detect_installed_ollama_manifests()
        explicit_request = bool(model and str(model).strip())
        requested = str(model).strip() if explicit_request else self.default_llm.model_name
        resolved = choose_preferred_ollama_model(
            avail,
            requested,
            allow_incompatible_explicit=explicit_request,
        )
        if resolved != self.default_llm.model_name:
            return OllamaLLMClient(model_name=resolved), resolved
        return self.default_llm, self.default_llm.model_name

    def _run_v2_pipeline(
        self,
        *,
        config_name: str,
        model: str | None,
        question_eff: str,
        question_id: str,
        history: list[str],
        prev_sql: str | None,
        execute: bool,
        evidence: str = "",
        verified_few_shots: list[tuple[str, str]] | None = None,
    ) -> tuple[Any, str, dict[str, Any] | None]:
        from .v2.pipeline_v2 import Text2SQLPipelineV2, get_v2_preset

        preset_key = config_name.upper().replace("V2_", "", 1)
        preset = get_v2_preset(preset_key)
        llm_client, used_model = self._resolve_llm_client(model)
        pipe_v2 = Text2SQLPipelineV2(
            self.catalog,
            self.fk_graph,
            self.glossary,
            llm_client,
            self.db_executor,
            train_examples=self.train_examples,
        )
        v2_res = pipe_v2.run(
            question_eff,
            preset=preset,
            question_id=question_id,
            history_questions=history,
            previous_sql=prev_sql,
            evidence=evidence,
            verified_few_shots=verified_few_shots,
            execute=execute,
        )
        qplan_dict = v2_res.query_plan.model_dump(mode="json") if v2_res.query_plan is not None else None
        ref_tables: list[str] = []
        if v2_res.sql:
            try:
                ast_tmp = validate_sql_ast(v2_res.sql, self.catalog, enforce_limit=False)
                ref_tables = list(ast_tmp.referenced_tables or [])
            except Exception:
                ref_tables = []
        trace_dicts = [
            {
                "attempt": t.attempt,
                "stage": t.repair_strategy,
                "ok": bool(t.ast_passed_after and t.explain_passed_after),
                "error": t.trigger_message,
            }
            for t in (v2_res.repair_trace or [])
        ]

        class _V2Compat:
            action = v2_res.action
            sql = v2_res.sql
            ast_valid = v2_res.ast_valid
            semantic_valid = not bool(v2_res.blocked_by_guard)
            sanity_valid = True if v2_res.verification is None else bool(v2_res.verification.valid)
            sanity_warning = (
                "; ".join(v2_res.verification.issues)
                if (v2_res.verification is not None and v2_res.verification.issues and not v2_res.verification.valid)
                else None
            )
            columns = list(v2_res.columns or [])
            rows = list(v2_res.rows or [])
            answer_vi = v2_res.answer_vi or ""
            linked_tables = list(v2_res.linked_tables or [])
            linked_columns: list[str] = []
            referenced_tables = ref_tables
            glossary_terms = [v2_res.query_plan.metric] if (v2_res.query_plan and v2_res.query_plan.metric) else []
            value_hints = [
                f"{fl.field} {fl.operator} {fl.value}"
                for fl in (v2_res.query_plan.filters if v2_res.query_plan else [])
            ]
            prompt_chars = 0
            prompt_tokens = v2_res.prompt_tokens
            completion_tokens = v2_res.completion_tokens
            repair_attempts = v2_res.repair_attempts
            repair_trace = trace_dicts
            latency_ms = v2_res.latency_ms
            error_category = v2_res.error_category
            error_message = v2_res.error_message
            used_context = bool(history)

        return _V2Compat(), used_model, qplan_dict

    def chat(
        self,
        *,
        question: str,
        effective_question: str | None = None,
        learned_rules: list[dict[str, str]] | None = None,
        extra_evidence: str = "",
        verified_few_shots: list[tuple[str, str]] | None = None,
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

        cfg_upper = str(config or "B5").strip().upper()
        qplan_dict: dict[str, Any] | None = None
        if cfg_upper.startswith("V2_"):
            res, used_model, qplan_dict = self._run_v2_pipeline(
                config_name=cfg_upper,
                model=model,
                question_eff=q_eff,
                question_id=f"WEB_{uuid.uuid4().hex[:8]}",
                history=history,
                prev_sql=prev_sql,
                execute=True,
                evidence=extra_evidence,
                verified_few_shots=verified_few_shots,
            )
            cfg_name = cfg_upper
        else:
            cfg, active_pipeline, used_model = self._build_runtime(
                config=config, model=model, top_k=top_k, few_shot_k=few_shot_k
            )
            cfg_name = cfg.name
            res = active_pipeline.run(
                q_eff,
                question_id=f"WEB_{uuid.uuid4().hex[:8]}",
                history_questions=history,
                previous_sql=prev_sql,
                evidence=extra_evidence,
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
            config_name=cfg_name,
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
            "start_date": getattr(self.catalog, "start_date", "2022-01-01"),
            "config": cfg_name,
            "model": used_model,
            "action": res.action,
            "answer_vi": res.answer_vi,
            "sql": res.sql,
            "ast_valid": res.ast_valid,
            "semantic_valid": bool(res.semantic_valid),
            "sanity_valid": bool(res.sanity_valid),
            "sanity_warning": res.sanity_warning,
            "query_plan": qplan_dict,
            "columns": res.columns,
            "rows": res.rows,
            "row_count": len(res.rows),
            "linked_tables": res.linked_tables,
            "linked_columns": res.linked_columns,
            "referenced_tables": res.referenced_tables,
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
        extra_evidence: str = "",
        verified_few_shots: list[tuple[str, str]] | None = None,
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

        cfg_upper = str(config or "B5").strip().upper()
        qplan_dict: dict[str, Any] | None = None
        if cfg_upper.startswith("V2_"):
            res, used_model, qplan_dict = self._run_v2_pipeline(
                config_name=cfg_upper,
                model=model,
                question_eff=q_eff,
                question_id=f"PREP_{uuid.uuid4().hex[:8]}",
                history=history,
                prev_sql=prev_sql,
                execute=False,
                evidence=extra_evidence,
                verified_few_shots=verified_few_shots,
            )
            cfg_name = cfg_upper
            use_ast_guard = True
        else:
            cfg, active_pipeline, used_model = self._build_runtime(
                config=config, model=model, top_k=top_k, few_shot_k=few_shot_k
            )
            cfg_name = cfg.name
            use_ast_guard = cfg.use_ast_guard
            res = active_pipeline.run(
                q_eff,
                question_id=f"PREP_{uuid.uuid4().hex[:8]}",
                history_questions=history,
                previous_sql=prev_sql,
                evidence=extra_evidence,
                execute=False,
                config=cfg,
            )

        rules_list = list(learned_rules or [])
        can_confirm = (
            res.action == "execute_sql"
            and bool(res.sql)
            and res.error_category is None
            and ((not use_ast_guard) or res.ast_valid)
        )

        if not can_confirm:
            log_audit(
                self.audit_path,
                source="chat_prepare",
                session_id=sid,
                config_name=cfg_name,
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
                "start_date": getattr(self.catalog, "start_date", "2022-01-01"),
                "config": cfg_name,
                "model": used_model,
                "action": res.action,
                "answer_vi": res.answer_vi,
                "sql": res.sql,
                "ast_valid": res.ast_valid,
                "semantic_valid": bool(res.semantic_valid),
                "sanity_valid": bool(res.sanity_valid),
                "sanity_warning": res.sanity_warning,
                "query_plan": qplan_dict,
                "columns": [],
                "rows": [],
                "row_count": 0,
                "linked_tables": res.linked_tables,
                "linked_columns": res.linked_columns,
                "referenced_tables": res.referenced_tables,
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
            config_name=cfg_name,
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
            referenced_tables=list(res.referenced_tables),
            semantic_valid=bool(res.semantic_valid),
            query_plan=qplan_dict,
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
            "start_date": getattr(self.catalog, "start_date", "2022-01-01"),
            "config": cfg_name,
            "model": used_model,
            "action": "confirm_sql",
            "answer_vi": "Hệ thống đã phân tích câu hỏi và kiểm định an toàn câu lệnh chỉ đọc trên PostgreSQL. Vui lòng xác nhận trước khi thực thi.",
            "sql": plan.sql,
            "ast_valid": plan.ast_valid,
            "semantic_valid": plan.semantic_valid,
            "query_plan": plan.query_plan,
            "linked_tables": plan.linked_tables,
            "linked_columns": plan.linked_columns,
            "referenced_tables": plan.referenced_tables,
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
            sanity_valid = True
            sanity_warning: str | None = None
            if exec_res.row_count > 0:
                san = validate_execution_sanity(
                    plan.sql,
                    plan.effective_question,
                    exec_res.rows,
                    exec_res.columns,
                    self.catalog,
                )
                sanity_valid = bool(san.valid)
                sanity_warning = None if san.valid else san.error_message
        else:
            with self._session_lock:
                history_turns = len(self._sessions.get(plan.session_id, []))
            answer_vi = f"Truy vấn gặp lỗi thực thi [{exec_res.error_category}]: {exec_res.error_message}"
            err_cat = exec_res.error_category
            err_msg = exec_res.error_message
            sanity_valid = True
            sanity_warning = None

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
            "start_date": getattr(self.catalog, "start_date", "2022-01-01"),
            "config": plan.config_name,
            "model": plan.model_name,
            "action": "execute_sql",
            "answer_vi": answer_vi,
            "sql": plan.sql,
            "ast_valid": plan.ast_valid,
            "semantic_valid": plan.semantic_valid,
            "sanity_valid": sanity_valid,
            "sanity_warning": sanity_warning,
            "query_plan": plan.query_plan,
            "columns": exec_res.columns,
            "rows": exec_res.rows,
            "row_count": exec_res.row_count,
            "linked_tables": plan.linked_tables,
            "linked_columns": plan.linked_columns,
            "referenced_tables": plan.referenced_tables,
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

    def run_sql(
        self,
        *,
        sql: str,
        enforce_limit: bool = True,
        question: str | None = None,
    ) -> dict[str, Any]:
        sql_clean = str(sql or "").strip()
        if not sql_clean or len(sql_clean) > 6000:
            raise ValueError("Câu lệnh SQL phải có độ dài từ 1 đến 6000 ký tự.")
        q_text = str(question or "").strip()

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
                question_vi=q_text or "[SQL Viewer]",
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
                "semantic_valid": False,
                "semantic_error_category": None,
                "semantic_warning": None,
                "sanity_valid": True,
                "sanity_warning": None,
                "ast_node_count": 0,
                "normalized_sql": None,
                "columns": [],
                "rows": [],
                "row_count": 0,
                "elapsed_ms": elapsed,
                "error_category": ast_res.error_category,
                "error_message": ast_res.error_message,
            }

        norm_sql = ast_res.normalized_sql
        try:
            ast_node_count = sum(1 for _ in sqlglot.parse_one(norm_sql, read=self.catalog.dialect).walk())
        except Exception:
            ast_node_count = 0

        semantic_valid = True
        semantic_err_cat: str | None = None
        semantic_warning: str | None = None
        sem_res = validate_sql_semantics(norm_sql, q_text, self.catalog, fk_graph=self.fk_graph)
        semantic_valid = bool(sem_res.valid)
        if not sem_res.valid:
            semantic_err_cat = sem_res.error_category
            semantic_warning = sem_res.error_message

        exp_res = self.db_executor.explain_sql(norm_sql)
        if not exp_res.ok:
            elapsed = round((time.monotonic() - t0) * 1000.0, 2)
            log_audit(
                self.audit_path,
                source="sql_viewer",
                session_id=None,
                config_name="AST_GUARD",
                model_name="manual",
                question_vi=q_text or "[SQL Viewer]",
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
                "semantic_valid": semantic_valid,
                "semantic_error_category": semantic_err_cat,
                "semantic_warning": semantic_warning,
                "sanity_valid": True,
                "sanity_warning": None,
                "ast_node_count": ast_node_count,
                "normalized_sql": norm_sql,
                "columns": [],
                "rows": [],
                "row_count": 0,
                "elapsed_ms": elapsed,
                "error_category": exp_res.error_category,
                "error_message": exp_res.error_message,
            }

        exec_res = self.db_executor.execute_sql(norm_sql)
        sanity_valid = True
        sanity_warning: str | None = None
        if exec_res.ok and exec_res.row_count > 0:
            san_res = validate_execution_sanity(
                norm_sql, q_text, exec_res.rows, exec_res.columns, self.catalog
            )
            sanity_valid = bool(san_res.valid)
            if not san_res.valid:
                sanity_warning = san_res.error_message

        elapsed = round((time.monotonic() - t0) * 1000.0, 2)
        log_audit(
            self.audit_path,
            source="sql_viewer",
            session_id=None,
            config_name="AST_GUARD",
            model_name="manual",
            question_vi=q_text or "[SQL Viewer]",
            action="execute_sql" if exec_res.ok else "exec_failed",
            sql=norm_sql,
            ast_valid=True,
            row_count=exec_res.row_count,
            latency_ms=elapsed,
            error_category=exec_res.error_category,
        )
        col_labels: dict[str, str] = {}
        if exec_res.columns:
            try:
                from retail_app.sql_chat import infer_column_label_vi
                col_labels = {c: infer_column_label_vi(c) for c in exec_res.columns}
            except Exception:
                col_labels = {}

        return {
            "ast_valid": True,
            "explain_ok": True,
            "semantic_valid": semantic_valid,
            "semantic_error_category": semantic_err_cat,
            "semantic_warning": semantic_warning,
            "sanity_valid": sanity_valid,
            "sanity_warning": sanity_warning,
            "ast_node_count": ast_node_count,
            "normalized_sql": norm_sql,
            "referenced_tables": ast_res.referenced_tables,
            "referenced_columns": ast_res.referenced_columns,
            "columns": exec_res.columns,
            "column_labels": col_labels,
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

    @staticmethod
    def _slim_eval_report(raw: dict[str, Any], *, default_benchmark: str = "VN-RetailSQL (PG)") -> dict[str, Any]:
        slim = {k: v for k, v in raw.items() if k not in ("per_case", "cases", "results")}
        if "configs" in slim and isinstance(slim["configs"], dict):
            slim["configs"] = {
                k: {ck: cv for ck, cv in (v or {}).items() if ck != "per_case"}
                for k, v in slim["configs"].items()
            }
        slim.setdefault("benchmark", default_benchmark)
        return slim

    def eval_summary(self) -> dict[str, Any]:
        manifest: dict[str, Any] = {}
        manifest_path = BENCH_DIR / "dataset_manifest.json"
        if manifest_path.exists():
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

        retrieval_reports: list[dict[str, Any]] = []
        multispider_retrieval: dict[str, Any] | None = None
        llm_reports: list[dict[str, Any]] = []
        multispider_1000_report: dict[str, Any] | None = None
        qlora_v2_summary: dict[str, Any] | None = None

        if EXP_DIR.exists():
            for p in sorted(EXP_DIR.glob("retrieval_ablation_*.json")):
                retrieval_reports.append(json.loads(p.read_text(encoding="utf-8")))
            ms_ret_path = EXP_DIR / "multispider_vi_retrieval_dev.json"
            if ms_ret_path.exists():
                multispider_retrieval = json.loads(ms_ret_path.read_text(encoding="utf-8"))

            curated_files = (
                ("eval_vn_retailsql_tier123_7b_v3_test.json", "VN-RetailSQL (PG · QLoRA v3 + 2-Phase)"),
                ("eval_holdout_unseen_3b.json", "VN-RetailSQL (PG · Holdout Unseen n=48 · 3B)"),
                ("eval_regression_test78_3b_upgraded.json", "VN-RetailSQL (PG · Regression n=78 · 3B Upgraded)"),
                ("val_error_analysis_3b_improved.json", "VN-RetailSQL (PG · Val n=79 · 3B Improved)"),
                ("eval_holdout_unseen_1_5b.json", "VN-RetailSQL (PG · Holdout Unseen n=48 · 1.5B)"),
                ("eval_vn_retailsql_tier123_3b_test.json", "VN-RetailSQL (PG · Local 3B QLoRA)"),
                ("ablation_vn-retailsql-coder_3b_test.json", "VN-RetailSQL (PG · Local 3B QLoRA GGUF)"),
                ("ablation_qwen2.5-coder_3b_test.json", "VN-RetailSQL (PG · Local 3B SLM)"),
                ("eval_vn_retailsql_b0_b6_3tier_test.json", "VN-RetailSQL (PG · 3-Tier)"),
                ("eval_vn_retailsql_tier123_7b_v2_test.json", "VN-RetailSQL (PG · QLoRA v2)"),
                ("eval_multispider_vi_100_tier123_7b_v2.json", "MultiSpider-VI"),
                ("ablation_multispider_vi_Qwen_Qwen2.5-Coder-7B-Instruct_dev.json", "MultiSpider-VI"),
                ("ablation_qwen2.5_1.5b_test.json", "VN-RetailSQL (PG)"),
                ("ablation_multispider_vi_qwen2.5_1.5b_dev.json", "MultiSpider-VI"),
            )
            seen_names: set[str] = set()
            for fname, bench_lbl in curated_files:
                fpath = EXP_DIR / fname
                if fpath.exists():
                    seen_names.add(fname)
                    raw = json.loads(fpath.read_text(encoding="utf-8"))
                    if int(raw.get("n_examples") or 0) >= 45:
                        llm_reports.append(self._slim_eval_report(raw, default_benchmark=bench_lbl))

            superseded_or_partial = {
                "ablation_eos-copilot_latest_test.json",
                "ablation_Qwen_Qwen2.5-Coder-7B-Instruct_test.json",
            }
            for p in sorted(EXP_DIR.glob("ablation_*.json")):
                if p.name in seen_names or p.name in superseded_or_partial:
                    continue
                raw = json.loads(p.read_text(encoding="utf-8"))
                if int(raw.get("n_examples") or 0) < 50:
                    continue
                llm_reports.append(self._slim_eval_report(raw))

            ms1000_path = EXP_DIR / "eval_multispider_vi_1000_Qwen_Qwen2.5-Coder-7B-Instruct_dev.json"
            if ms1000_path.exists():
                ms1000_raw = json.loads(ms1000_path.read_text(encoding="utf-8"))
                multispider_1000_report = self._slim_eval_report(ms1000_raw, default_benchmark="MultiSpider-VI (1000)")

            v2_eval_path = EXP_DIR / "eval_vn_retailsql_tier123_7b_v2_test.json"
            v2_manifest_path = BENCH_DIR / "qlora" / "mixed_qlora_manifest.json"
            if v2_manifest_path.exists() or v2_eval_path.exists():
                v2_manifest = json.loads(v2_manifest_path.read_text(encoding="utf-8")) if v2_manifest_path.exists() else {}
                v2_meta = (
                    json.loads(v2_eval_path.read_text(encoding="utf-8")).get("training_metadata") or {}
                    if v2_eval_path.exists()
                    else {}
                )
                qlora_v2_summary = {
                    "dataset": v2_manifest.get("dataset", "VN-Text2SQL-Mixed-Domain-QLoRA-v2"),
                    "zero_leakage": bool(v2_manifest.get("zero_test_and_dev_leakage_verified", True)),
                    "schema_top_k": v2_manifest.get("schema_top_k", 8),
                    "fewshot_mix_ratio": v2_manifest.get("fewshot_mix_ratio", 0.3),
                    "train": v2_manifest.get("train", {}),
                    "val": v2_manifest.get("val", {}),
                    "training_metadata": v2_meta,
                }

        sample_questions: list[dict[str, Any]] = []
        test_path = BENCH_DIR / "test.json"
        if test_path.exists():
            test_rows = json.loads(test_path.read_text(encoding="utf-8")).get("examples", [])
            per_cat_limit = 4
            cat_counts: dict[str, int] = {}
            picked_ids: set[str] = set()
            for r in test_rows:
                cat = str(r.get("category") or "other")
                if cat_counts.get(cat, 0) < per_cat_limit and len(sample_questions) < 32:
                    cat_counts[cat] = cat_counts.get(cat, 0) + 1
                    picked_ids.add(str(r["question_id"]))
                    sample_questions.append(
                        {
                            "question_id": r["question_id"],
                            "category": cat,
                            "difficulty": r["difficulty"],
                            "expected_action": r["expected_action"],
                            "question_vi": r["question_vi"],
                            "gold_sql": r.get("gold_sql"),
                            "relevant_tables": r.get("relevant_tables", []),
                        }
                    )
            if len(sample_questions) < 32:
                for r in test_rows:
                    if str(r["question_id"]) in picked_ids:
                        continue
                    sample_questions.append(
                        {
                            "question_id": r["question_id"],
                            "category": r["category"],
                            "difficulty": r["difficulty"],
                            "expected_action": r["expected_action"],
                            "question_vi": r["question_vi"],
                            "gold_sql": r.get("gold_sql"),
                            "relevant_tables": r.get("relevant_tables", []),
                        }
                    )
                    if len(sample_questions) >= 32:
                        break

        return {
            "dataset_manifest": manifest,
            "retrieval_reports": retrieval_reports,
            "multispider_retrieval": multispider_retrieval,
            "llm_ablation_reports": llm_reports,
            "multispider_1000_report": multispider_1000_report,
            "qlora_v2_summary": qlora_v2_summary,
            "sample_test_questions": sample_questions,
        }
