"""Vietnamese Text-to-SQL core package (isolated from legacy retail_app)."""

from .config import (
    ALLOWED_SCHEMA_TABLES,
    CHAT_DB_ROLE,
    EXCLUDED_OBJECTS,
    FORBIDDEN_COLUMNS,
    MAX_AST_NODES,
    MAX_ROWS,
    METADATA_DIR,
    load_env,
)
from .schema_catalog import ColumnSpec, SchemaCatalog, TableSpec, extract_postgres_catalog
from .fk_graph import ForeignKeyGraph, JoinEdge
from .glossary import BusinessGlossary, GlossaryEntry, normalize_vi
from .ast_guard import (
    ASTValidationResult,
    SafetyDecision,
    check_input_safety,
    validate_execution_sanity,
    validate_sql_ast,
    validate_sql_semantics,
)
from .executor import ExplainResult, ExecutionResult, ReadOnlyExecutor, SQLiteReadOnlyExecutor
from .evaluator import (
    BenchmarkExample,
    PredictionRecord,
    cluster_bootstrap_ci,
    compute_exact_match,
    compute_execution_match,
    compute_schema_linking_f1,
    compute_subtable_execution_match,
    evaluate_predictions,
    exact_mcnemar_test,
    extract_tables_and_columns,
    paired_cluster_bootstrap_diff,
    wilson_ci_95,
)
from .public_benchmarks import (
    load_bird_format,
    load_spider_format,
    load_vn_retailsql,
    resolve_sqlite_db_path,
)
from .intent_analyzer import AnalysisResult, analyze_question, build_contextual_question
from .retriever import (
    DynamicFewShotRetriever,
    EntityValueLinker,
    HybridSchemaRetriever,
    RetrievalResult,
)
from .llm_client import (
    LLMResponse,
    MockLLMClient,
    OllamaLLMClient,
    OpenAICompatibleLLMClient,
    extract_sql_from_llm_output,
)
from .prompt_builder import PromptBuilder, PromptSpec
from .router import QueryComplexity, estimate_query_complexity
from .pipeline import (
    ABLATION_PRESETS,
    PipelineConfig,
    PipelineResult,
    Text2SQLPipeline,
    format_answer_vi,
    get_ablation_config,
    probe_where_column_samples,
    select_candidate_by_execution_voting,
)
try:
    from .api import create_app
except ImportError:  # pragma: no cover - optional when FastAPI is absent (e.g. Colab)
    create_app = None  # type: ignore[assignment]

__all__ = [
    "ALLOWED_SCHEMA_TABLES",
    "CHAT_DB_ROLE",
    "EXCLUDED_OBJECTS",
    "FORBIDDEN_COLUMNS",
    "MAX_AST_NODES",
    "MAX_ROWS",
    "METADATA_DIR",
    "load_env",
    "ColumnSpec",
    "TableSpec",
    "SchemaCatalog",
    "extract_postgres_catalog",
    "ForeignKeyGraph",
    "JoinEdge",
    "BusinessGlossary",
    "GlossaryEntry",
    "normalize_vi",
    "ASTValidationResult",
    "SafetyDecision",
    "check_input_safety",
    "validate_execution_sanity",
    "validate_sql_ast",
    "validate_sql_semantics",
    "ExplainResult",
    "ExecutionResult",
    "ReadOnlyExecutor",
    "SQLiteReadOnlyExecutor",
    "BenchmarkExample",
    "PredictionRecord",
    "cluster_bootstrap_ci",
    "compute_exact_match",
    "compute_execution_match",
    "compute_schema_linking_f1",
    "compute_subtable_execution_match",
    "evaluate_predictions",
    "exact_mcnemar_test",
    "extract_tables_and_columns",
    "paired_cluster_bootstrap_diff",
    "wilson_ci_95",
    "load_bird_format",
    "load_spider_format",
    "load_vn_retailsql",
    "resolve_sqlite_db_path",
    "AnalysisResult",
    "analyze_question",
    "build_contextual_question",
    "DynamicFewShotRetriever",
    "EntityValueLinker",
    "HybridSchemaRetriever",
    "RetrievalResult",
    "LLMResponse",
    "MockLLMClient",
    "OllamaLLMClient",
    "OpenAICompatibleLLMClient",
    "extract_sql_from_llm_output",
    "PromptBuilder",
    "PromptSpec",
    "QueryComplexity",
    "estimate_query_complexity",
    "ABLATION_PRESETS",
    "PipelineConfig",
    "PipelineResult",
    "Text2SQLPipeline",
    "format_answer_vi",
    "get_ablation_config",
    "probe_where_column_samples",
    "select_candidate_by_execution_voting",
    "create_app",
]
