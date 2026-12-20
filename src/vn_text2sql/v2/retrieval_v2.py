"""VN-Text2SQL v2 Four-Layer Business-Aware Hybrid Retriever, Value Linker, Join Path Scorer, and Context Ranker.

Wraps the frozen v1 HybridSchemaRetriever, EntityValueLinker, BusinessGlossary, and ForeignKeyGraph
without altering any v1 baseline module. All weights and ablation flags are loaded from config.
"""

from __future__ import annotations

import re
from collections import deque
from pathlib import Path
from typing import Iterable

import numpy as np
from sklearn.decomposition import TruncatedSVD
from sklearn.metrics.pairwise import cosine_similarity

from ..config import PROJECT_ROOT
from ..fk_graph import ForeignKeyGraph
from ..glossary import BusinessGlossary, normalize_vi
from ..retriever import SLOW_VIEW_PENALTIES, EntityValueLinker, HybridSchemaRetriever
from ..schema_catalog import SchemaCatalog
from .contracts import (
    JoinPathCandidateV2,
    RetrievalContextV2,
    RetrievalV2Config,
    SchemaItemV2,
    ValueCandidateV2,
)
from .fanout_guard import has_fanout_risk_between_tables
from .knowledge_v2 import BusinessRetrieverV2

DEFAULT_RETRIEVAL_V2_CONFIG = PROJECT_ROOT / "configs" / "v2" / "retrieval_v2.json"

# Additional verified domain value rules grounded in PostgreSQL `twin` schema_catalog.json.
_EXTRA_VALUE_RULES: tuple[tuple[str, tuple[str, ...], str, str, tuple[str, ...]], ...] = (
    ("account_code = 'CASH'", ("tai khoan cash", "tien mat tai quay", "quy tien mat"), "accounting.balance_cache", "account_code", ("accounting.accounts",)),
    ("account_code = 'BANK'", ("tai khoan bank", "tien gui ngan hang", "tai khoan ngan hang"), "accounting.balance_cache", "account_code", ("accounting.accounts",)),
    ("account_code = 'AR'", ("tai khoan ar", "phai thu khach hang"), "accounting.balance_cache", "account_code", ("accounting.accounts",)),
    ("account_code = 'AP'", ("tai khoan ap", "phai tra nha cung cap"), "accounting.balance_cache", "account_code", ("accounting.accounts",)),
    ("segment = 'BUSINESS'", ("khach doanh nghiep", "phan khuc business", "nhom business"), "master.customers", "segment", ("master.customer_profiles",)),
    ("segment = 'LOYAL'", ("khach than thiet", "phan khuc loyal", "nhom loyal"), "master.customers", "segment", ("master.customer_profiles",)),
    ("segment = 'RETAIL'", ("khach le", "phan khuc retail"), "master.customers", "segment", ("master.customer_profiles",)),
)


class ValueLinkerV2:
    """Wraps frozen EntityValueLinker and adds verified account/segment value grounding."""

    def __init__(self, catalog: SchemaCatalog) -> None:
        self.catalog = catalog
        self._v1_linker = EntityValueLinker()

    def link(self, question_vi: str, *, max_candidates: int = 10) -> list[ValueCandidateV2]:
        if max_candidates <= 0:
            return []
        q_norm = normalize_vi(question_vi)
        v1_hints, v1_boosts = self._v1_linker.link(question_vi, catalog=self.catalog)
        out: list[ValueCandidateV2] = []
        seen: set[str] = set()

        for h in v1_hints:
            if h in seen:
                continue
            seen.add(h)
            out.append(
                ValueCandidateV2(
                    hint_text=h,
                    boost_tables=list(v1_boosts),
                    confidence=0.95,
                    source="v1_entity_value_linker",
                )
            )

        for hint_text, phrases, primary_tbl, col_name, extra_tbls in _EXTRA_VALUE_RULES:
            if primary_tbl not in self.catalog.tables:
                continue
            if any(re.search(rf"(?<![a-z0-9]){re.escape(p)}(?![a-z0-9])", q_norm) for p in phrases):
                if hint_text not in seen:
                    seen.add(hint_text)
                    boosts = [t for t in (primary_tbl, *extra_tbls) if t in self.catalog.tables]
                    out.append(
                        ValueCandidateV2(
                            hint_text=hint_text,
                            table=primary_tbl,
                            column=col_name,
                            boost_tables=boosts,
                            confidence=0.95,
                            source="v2_domain_value_rules",
                        )
                    )
        return out[:max_candidates]


class JoinPathRetrieverV2:
    """Scores verified FK paths between seed tables with hop-cost, intent relevance, and fan-out risk."""

    def __init__(self, fk_graph: ForeignKeyGraph, catalog: SchemaCatalog) -> None:
        self.fk_graph = fk_graph
        self.catalog = catalog
        self._adj: dict[str, list[tuple[str, str]]] = {}
        for edge in fk_graph.edges:
            if edge.src_table not in catalog.tables or edge.dst_table not in catalog.tables:
                continue
            cond = f"{edge.src_table}.{edge.src_col} = {edge.dst_table}.{edge.dst_col}"
            self._adj.setdefault(edge.src_table, []).append((edge.dst_table, cond))
            self._adj.setdefault(edge.dst_table, []).append((edge.src_table, cond))

    def shortest_verified_path(
        self,
        src: str,
        dst: str,
        *,
        max_hops: int = 4,
        skip_tables: set[str] | None = None,
    ) -> tuple[list[str], list[str]] | None:
        """BFS shortest path strictly over verified FK edges (never fabricates nonexistent FKs)."""
        if src == dst or src not in self._adj or dst not in self._adj:
            return None
        skip = skip_tables or set()
        queue: deque[tuple[str, list[str], list[str]]] = deque([(src, [src], [])])
        visited = {src}
        while queue:
            cur, path_t, path_c = queue.popleft()
            if len(path_c) >= max_hops:
                continue
            for nxt, cond in self._adj.get(cur, ()):
                if nxt in visited or (nxt in skip and nxt != dst):
                    continue
                new_t = [*path_t, nxt]
                new_c = [*path_c, cond]
                if nxt == dst:
                    return new_t, new_c
                visited.add(nxt)
                queue.append((nxt, new_t, new_c))
        return None

    def score_paths(
        self,
        seed_tables: list[str],
        *,
        config: RetrievalV2Config,
        skip_tables: set[str] | None = None,
        table_base_scores: dict[str, float] | None = None,
    ) -> list[JoinPathCandidateV2]:
        """Enumerate and score verified FK join paths connecting top seed tables."""
        seeds = [t for t in seed_tables[:6] if t in self._adj]
        if len(seeds) < 2:
            return []

        js = config.join_scoring
        base = table_base_scores or {}
        candidates: list[JoinPathCandidateV2] = []
        seen_pairs: set[tuple[str, str]] = set()

        for i in range(len(seeds)):
            for j in range(i + 1, len(seeds)):
                a, b = seeds[i], seeds[j]
                pair = (a, b) if a < b else (b, a)
                if pair in seen_pairs:
                    continue
                seen_pairs.add(pair)
                found = self.shortest_verified_path(
                    a, b, max_hops=config.budgets.max_join_hops, skip_tables=skip_tables
                )
                if found is None:
                    continue
                path_tables, path_conds = found
                hops = len(path_conds)
                bridges = path_tables[1:-1]
                bridge_rel = sum(max(0.0, base.get(bt, 0.0)) for bt in bridges) / max(1, len(bridges)) if bridges else 0.0
                fanout_risk, fanout_warn = has_fanout_risk_between_tables(path_tables)
                score = (
                    1.0
                    + js.verified_fk_bonus
                    + (js.intent_bridge_bonus * bridge_rel if bridges else 0.0)
                    - js.hop_penalty * max(0, hops - 1)
                    - (js.fanout_risk_penalty if fanout_risk else 0.0)
                )
                candidates.append(
                    JoinPathCandidateV2(
                        src=a,
                        dst=b,
                        hops=hops,
                        tables=path_tables,
                        join_conditions=path_conds,
                        score=round(score, 4),
                        has_fanout_risk=fanout_risk,
                        fanout_warning=fanout_warn,
                        verified_fk=True,
                    )
                )

        candidates.sort(key=lambda c: (-c.score, c.hops, c.src, c.dst))
        return candidates[: config.budgets.max_join_paths]


class BusinessAwareRetrieverV2:
    """Unified Four-Layer Business-Aware Hybrid RAG & Context Ranker."""

    def __init__(
        self,
        catalog: SchemaCatalog,
        fk_graph: ForeignKeyGraph,
        glossary: BusinessGlossary,
        *,
        config: RetrievalV2Config | None = None,
        config_path: Path | None = None,
    ) -> None:
        self.catalog = catalog
        self.fk_graph = fk_graph
        self.glossary = glossary
        if config is not None:
            self.config = config
        elif config_path is not None:
            self.config = RetrievalV2Config.from_file(config_path)
        elif DEFAULT_RETRIEVAL_V2_CONFIG.exists():
            self.config = RetrievalV2Config.from_file(DEFAULT_RETRIEVAL_V2_CONFIG)
        else:
            self.config = RetrievalV2Config()

        # Reuse frozen v1 HybridSchemaRetriever indices (read-only) + compact LSA semantic projection
        self._v1 = HybridSchemaRetriever(catalog, fk_graph, glossary)
        self.business_retriever = BusinessRetrieverV2(glossary, catalog)
        self.value_linker = ValueLinkerV2(catalog)
        self.join_retriever = JoinPathRetrieverV2(fk_graph, catalog)

        # Lightweight deterministic latent semantic space over table docs (zero external network/model dependency)
        n_docs, n_feats = self._v1._word_mat.shape
        n_comp = min(48, max(2, min(n_docs - 1, n_feats - 1))) if n_docs > 2 and n_feats > 2 else 0
        if n_comp >= 2:
            self._svd = TruncatedSVD(n_components=n_comp, random_state=42)
            self._svd_mat = self._svd.fit_transform(self._v1._word_mat)
        else:
            self._svd = None
            self._svd_mat = None

    def _effective_slow_penalties(self, cfg: RetrievalV2Config) -> dict[str, float]:
        if not cfg.ablation_flags.enable_slow_view_penalties or self.catalog.dialect != "postgres":
            return {}
        penalties = dict(SLOW_VIEW_PENALTIES)
        if cfg.ablation_flags.allow_fast_receivables_view:
            penalties.pop("finance.receivables", None)
        return penalties

    def retrieve(
        self,
        question_vi: str,
        *,
        config_override: RetrievalV2Config | None = None,
    ) -> RetrievalContextV2:
        """Retrieve four-layer grounded context obeying configured weights, ablation flags, and budgets."""
        cfg = config_override or self.config
        flags = cfg.ablation_flags
        w = cfg.weights
        budgets = cfg.budgets

        table_names = self._v1.table_names
        if not table_names:
            return RetrievalContextV2(question_vi=question_vi)

        q_norm = normalize_vi(question_vi)
        q_tokens = re.findall(r"[a-z0-9_]+", q_norm)

        # Layer 1a: Lexical (BM25 + char n-gram TF-IDF)
        if flags.enable_lexical:
            bm25_raw = self._v1._bm25.score_all(q_tokens)
            bm25_norm = bm25_raw / max(1e-9, float(np.max(bm25_raw))) if np.max(bm25_raw) > 0 else bm25_raw
            w_sim = cosine_similarity(self._v1._word_vec.transform([q_norm]), self._v1._word_mat).ravel()
            c_sim = cosine_similarity(self._v1._char_vec.transform([q_norm]), self._v1._char_mat).ravel()
            lex_scores = 0.50 * bm25_norm + 0.30 * w_sim + 0.20 * c_sim
        else:
            lex_scores = np.zeros(len(table_names))

        # Layer 1b: Semantic (deterministic LSA projection over Vietnamese table documentation)
        if flags.enable_semantic and self._svd is not None and self._svd_mat is not None:
            q_svd = self._svd.transform(self._v1._word_vec.transform([q_norm]))
            sem_raw = cosine_similarity(q_svd, self._svd_mat).ravel()
            sem_scores = np.clip(sem_raw, 0.0, 1.0)
        else:
            sem_scores = np.zeros(len(table_names))

        comp_scores: dict[str, dict[str, float]] = {
            tbl: {
                "lexical": round(float(lex_scores[i]), 4),
                "semantic": round(float(sem_scores[i]), 4),
                "business": 0.0,
                "value": 0.0,
                "join": 0.0,
                "cost_penalty": 0.0,
            }
            for i, tbl in enumerate(table_names)
        }

        # Layer 2: Business Knowledge
        business_concepts = (
            self.business_retriever.retrieve_concepts(question_vi, top_k=budgets.max_business_concepts)
            if flags.enable_business_knowledge
            else []
        )
        for rank_idx, concept in enumerate(business_concepts):
            rank_decay = max(0.30, 1.0 - 0.14 * rank_idx)
            for pos, tbl in enumerate(concept.required_tables):
                if tbl in comp_scores:
                    comp_scores[tbl]["business"] += round(rank_decay * (0.9 ** pos), 4)

        # Layer 3: Value & Entity Linking
        value_candidates = (
            self.value_linker.link(question_vi, max_candidates=budgets.max_value_candidates)
            if flags.enable_value_linking
            else []
        )
        for vc in value_candidates:
            for pos, tbl in enumerate(vc.boost_tables):
                if tbl in comp_scores:
                    comp_scores[tbl]["value"] = max(comp_scores[tbl]["value"], round(max(0.30, 1.0 - 0.15 * pos), 4))

        # Cost routing penalty
        slow_penalties = self._effective_slow_penalties(cfg)
        for slow_tbl, pen in slow_penalties.items():
            if slow_tbl in comp_scores:
                comp_scores[slow_tbl]["cost_penalty"] = float(pen)

        # Preliminary score before join path scoring
        pre_scores: dict[str, float] = {}
        for tbl, cs in comp_scores.items():
            pre_scores[tbl] = (
                w.w_lexical * cs["lexical"]
                + w.w_semantic * cs["semantic"]
                + w.w_business * cs["business"]
                + w.w_value * cs["value"]
                + cs["cost_penalty"]
            )

        ranked_pre = sorted(pre_scores.items(), key=lambda kv: (-kv[1], kv[0]))
        seed_cap = min(budgets.seed_tables, budgets.top_k_tables)
        seeds = [t for t, _ in ranked_pre[:seed_cap]]
        skip_slow = set(slow_penalties.keys()) if slow_penalties else None

        # Layer 4: Join Path Scoring & Verified Bridge Expansion
        join_paths: list[JoinPathCandidateV2] = []
        if flags.enable_join_scoring:
            join_paths = self.join_retriever.score_paths(
                seeds,
                config=cfg,
                skip_tables=skip_slow,
                table_base_scores=pre_scores,
            )
            # Boost verified bridge tables discovered along high-scoring paths
            for jp in join_paths:
                for bt in jp.tables[1:-1]:
                    if bt in comp_scores:
                        comp_scores[bt]["join"] = max(comp_scores[bt]["join"], round(max(0.4, jp.score), 4))
            # Combine with frozen FKGraph Steiner-bridge expansion to guarantee >= baseline Table Recall
            expanded = self.fk_graph.expand_tables(
                seeds,
                max_hops=1,
                max_tables=budgets.top_k_tables,
                force_event_time=True,
                skip_tables=skip_slow,
            )
            # Ensure multi-hop bridges from top-scored join_paths are preserved within top_k
            selected: list[str] = []
            seen_sel: set[str] = set()
            for t in seeds:
                if t not in seen_sel and len(selected) < budgets.top_k_tables:
                    seen_sel.add(t)
                    selected.append(t)
            for jp in join_paths:
                for bt in jp.tables[1:-1]:
                    if bt not in seen_sel and len(selected) < budgets.top_k_tables:
                        seen_sel.add(bt)
                        selected.append(bt)
            for t in expanded:
                if t not in seen_sel and len(selected) < budgets.top_k_tables:
                    seen_sel.add(t)
                    selected.append(t)
        else:
            selected = [t for t, _ in ranked_pre[: budgets.top_k_tables]]

        # Final combined score S(t) = w1*lex + w2*sem + w3*biz + w4*val + w5*join + P_cost
        final_scores: dict[str, float] = {}
        for tbl, cs in comp_scores.items():
            final_scores[tbl] = round(
                w.w_lexical * cs["lexical"]
                + w.w_semantic * cs["semantic"]
                + w.w_business * cs["business"]
                + w.w_value * cs["value"]
                + w.w_join * cs["join"]
                + cs["cost_penalty"],
                4,
            )

        schema_items: list[SchemaItemV2] = []
        for tbl in selected:
            spec = self.catalog.tables[tbl]
            schema_items.append(
                SchemaItemV2(
                    table=tbl,
                    description=spec.description,
                    columns=spec.column_names(),
                    score=final_scores.get(tbl, 0.0),
                    score_components=comp_scores.get(tbl, {}),
                )
            )

        column_pitfalls = (
            self.business_retriever.retrieve_column_pitfalls(
                question_vi, selected, top_k=budgets.max_column_pitfalls
            )
            if flags.enable_column_pitfalls
            else []
        )
        temporal_rules = (
            self.business_retriever.retrieve_temporal_rules(question_vi, selected)
            if flags.enable_temporal_rules
            else []
        )

        ctx = RetrievalContextV2(
            question_vi=question_vi,
            selected_tables=selected,
            schema_items=schema_items,
            business_concepts=business_concepts,
            column_pitfalls=column_pitfalls,
            temporal_rules=temporal_rules,
            value_candidates=value_candidates,
            join_paths=join_paths,
            weights_used=w.model_dump(),
            ablation_flags=flags.model_dump(),
        )
        prompt_block = ctx.render_prompt_block(max_chars=budgets.max_context_chars)
        return ctx.model_copy(update={"context_chars": len(prompt_block)})
