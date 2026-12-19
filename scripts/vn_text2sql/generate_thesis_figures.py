"""Generate crisp vector PDF charts for the Vietnamese Text-to-SQL thesis from verified JSON/metadata artifacts."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
META_DIR = ROOT / "src" / "vn_text2sql" / "metadata"
BENCH_DIR = ROOT / "benchmarks" / "vn_retailsql"
EXP_DIR = ROOT / "experiments" / "vn_retailsql"
OUT_DIR = ROOT / "thesis" / "figures"

NAVY = "#1B365D"
TEAL = "#0F766E"
AMBER = "#D97706"
CRIMSON = "#B91C1C"
SLATE = "#64748B"
LIGHT_TEAL = "#5EEAD4"
BLUE_MID = "#2563EB"


def _configure_style() -> None:
    plt.rcParams.update(
        {
            "font.family": "serif",
            "font.serif": ["Times New Roman", "DejaVu Serif", "Liberation Serif"],
            "axes.edgecolor": "#CBD5E1",
            "axes.linewidth": 0.9,
            "axes.grid": True,
            "grid.color": "#E2E8F0",
            "grid.linestyle": "--",
            "grid.linewidth": 0.6,
            "axes.axisbelow": True,
            "figure.dpi": 180,
            "savefig.bbox": "tight",
            "savefig.pad_inches": 0.12,
        }
    )


def _load_json(path: Path) -> dict | list:
    return json.loads(path.read_text(encoding="utf-8"))


def _load_examples(path: Path) -> list[dict]:
    data = _load_json(path)
    return data["examples"] if isinstance(data, dict) and "examples" in data else data


def fig1_schema_governance() -> None:
    """11 schemas in PostgreSQL twin: safe objects vs excluded objects & column counts."""
    catalog = _load_json(META_DIR / "schema_catalog.json")
    tables = catalog["tables"]
    excluded_groups = catalog["audit_summary"]["excluded_breakdown"]
    excl_by_schema: Counter[str] = Counter()
    for grp_tables in excluded_groups.values():
        for tname in grp_tables:
            excl_by_schema[tname.split(".", 1)[0]] += 1

    allowed_by_schema: Counter[str] = Counter()
    cols_by_schema: Counter[str] = Counter()
    for tname, tinfo in tables.items():
        sch = tinfo["schema"]
        allowed_by_schema[sch] += 1
        cols_by_schema[sch] += len(tinfo["columns"])

    schemas = sorted(set(allowed_by_schema) | set(excl_by_schema), key=lambda s: -(allowed_by_schema[s] + excl_by_schema[s]))
    y = np.arange(len(schemas))
    allowed_vals = [allowed_by_schema[s] for s in schemas]
    excl_vals = [excl_by_schema[s] for s in schemas]
    col_vals = [cols_by_schema[s] for s in schemas]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.5, 4.4), gridspec_kw={"width_ratios": [1.15, 1.0]})

    b1 = ax1.barh(y, allowed_vals, color=TEAL, height=0.62, label="Bảng/View được phép hỏi (68)")
    b2 = ax1.barh(y, excl_vals, left=allowed_vals, color=CRIMSON, alpha=0.88, height=0.62, label="Đối tượng bị cô lập/chặn (17)")
    ax1.set_yticks(y, [f"{s}" for s in schemas], fontsize=9.5)
    ax1.invert_yaxis()
    ax1.set_xlabel("Số lượng bảng và view", fontsize=9.5)
    ax1.set_title("Phân tách quyền truy cập theo 12 schema (11 mở + audit)", fontsize=10.1, fontweight="bold", color=NAVY)
    ax1.set_xlim(0, max(a + b for a, b in zip(allowed_vals, excl_vals)) + 4.5)
    for i, (a, e) in enumerate(zip(allowed_vals, excl_vals)):
        lbl = f"{a}" if e == 0 else f"{a} mở + {e} chặn"
        ax1.text(a + e + 0.35, i, lbl, va="center", fontsize=8.3, color="#1E293B")
    ax1.legend(loc="lower right", fontsize=8.2, frameon=True)

    b3 = ax2.barh(y, col_vals, color=NAVY, alpha=0.9, height=0.62)
    ax2.set_yticks(y, ["" for _ in schemas])
    ax2.invert_yaxis()
    ax2.set_xlabel("Số cột an toàn được lập chỉ mục (Tổng: 311 cột)", fontsize=9.5)
    ax2.set_title("Phân bố 311 cột an toàn cho Schema RAG", fontsize=10.5, fontweight="bold", color=NAVY)
    ax2.set_xlim(0, max(col_vals) + 18)
    for i, c in enumerate(col_vals):
        ax2.text(c + 1.5, i, f"{c} cột", va="center", fontsize=8.3, color="#1E293B")

    fig.suptitle("Kiểm soát phạm vi dữ liệu trên PostgreSQL twin (85 đối tượng, 20,18 GB)", fontsize=11.5, fontweight="bold", color=NAVY, y=1.02)
    fig.savefig(OUT_DIR / "fig_schema_governance.pdf")
    plt.close(fig)


def fig2_dataset_distribution() -> None:
    """Distribution of VN-RetailSQL (420) + holdout_unseen (48) by category and split."""
    splits = {
        "Huấn luyện (263 câu)": _load_examples(BENCH_DIR / "train.json"),
        "Phát triển (79 câu)": _load_examples(BENCH_DIR / "val.json"),
        "Kiểm chứng hồi quy (78 câu)": _load_examples(BENCH_DIR / "test.json"),
        "Giữ kín mới (48 câu)": _load_examples(BENCH_DIR / "holdout_unseen.json"),
    }
    cat_labels = {
        "single_table": "1. Truy vấn 1 bảng",
        "multi_table_join": "2. Nối nhiều bảng",
        "aggregation_having": "3. Tổng hợp & HAVING",
        "temporal_queries": "4. Theo mốc thời gian",
        "subquery_cte_window": "5. Subquery / CTE / Window",
        "vietnamese_business_rules": "6. Công thức bán lẻ VN",
        "multiturn_dialogue": "7. Hội thoại nhiều lượt",
        "safety_and_clarification": "8. An toàn & Hỏi lại",
    }
    cats = list(cat_labels.keys())
    colors = [NAVY, TEAL, AMBER, BLUE_MID]

    counts = {s: Counter(x["category"] for x in items) for s, items in splits.items()}
    diff_order = ["easy", "medium", "hard", "safety"]
    diff_vn = {"easy": "Dễ", "medium": "Trung bình", "hard": "Khó", "safety": "An toàn / Hỏi lại"}
    diff_counts = {s: Counter(x.get("difficulty", "medium") for x in items) for s, items in splits.items()}

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.2, 4.85), gridspec_kw={"width_ratios": [1.35, 1.0]})
    fig.subplots_adjust(bottom=0.22)

    y = np.arange(len(cats))
    left = np.zeros(len(cats))
    for (sname, _), col in zip(splits.items(), colors):
        vals = np.array([counts[sname][c] for c in cats])
        ax1.barh(y, vals, left=left, height=0.62, color=col, label=sname)
        left += vals
    ax1.set_yticks(y, [cat_labels[c] for c in cats], fontsize=8.8)
    ax1.invert_yaxis()
    ax1.set_xlabel("Số câu hỏi", fontsize=9.5)
    ax1.set_title("8 nhóm nghiệp vụ bán lẻ (420 + 48 câu)", fontsize=10.5, fontweight="bold", color=NAVY)
    ax1.set_xlim(0, max(left) + 11)
    for i, tot in enumerate(left):
        ax1.text(tot + 1.2, i, f"{int(tot)}", va="center", fontsize=8.5, fontweight="bold", color="#1E293B")
    ax1.legend(loc="upper center", bbox_to_anchor=(0.5, -0.17), ncol=2, fontsize=7.8, frameon=True)

    x2 = np.arange(len(diff_order))
    core_vals = [sum(diff_counts[s][d] for s in list(splits.keys())[:3]) for d in diff_order]
    hold_vals = [diff_counts[list(splits.keys())[3]][d] for d in diff_order]
    w = 0.36
    b_core = ax2.bar(x2 - w / 2, core_vals, width=w, color=NAVY, label="VN-RetailSQL lõi (420)")
    b_hold = ax2.bar(x2 + w / 2, hold_vals, width=w, color=AMBER, label="Holdout Unseen mới (48)")
    ax2.set_xticks(x2, [diff_vn[d] for d in diff_order], fontsize=9.0)
    ax2.set_ylabel("Số lượng mẫu", fontsize=9.5)
    ax2.set_title("Phân bổ theo mức độ khó", fontsize=10.5, fontweight="bold", color=NAVY)
    ax2.set_ylim(0, max(core_vals) + 28)
    for bar in b_core:
        h = bar.get_height()
        ax2.text(bar.get_x() + bar.get_width() / 2, h + 3, f"{int(h)}", ha="center", fontsize=8.3)
    for bar in b_hold:
        h = bar.get_height()
        ax2.text(bar.get_x() + bar.get_width() / 2, h + 3, f"{int(h)}", ha="center", fontsize=8.3)
    ax2.legend(loc="upper right", fontsize=8.2, frameon=True)

    fig.suptitle("Cấu trúc bộ dữ liệu VN-RetailSQL (219 họ câu hỏi) và tập Holdout Unseen (44 họ mới)", fontsize=11.2, fontweight="bold", color=NAVY, y=1.02)
    fig.savefig(OUT_DIR / "fig_dataset_distribution.pdf")
    plt.close(fig)


def fig3_rag_ablation() -> None:
    """R0..R4 retrieval recall/coverage vs prompt reduction on val & test."""
    r_val = _load_json(EXP_DIR / "retrieval_ablation_val.json")["results"]
    r_test = _load_json(EXP_DIR / "retrieval_ablation_test.json")["results"]
    keys = [
        ("R0_full_schema_68", "R0\n(68 bảng)"),
        ("R1_hybrid_bm25_tfidf_only", "R1\n(Từ vựng)"),
        ("R2_hybrid_plus_fk_graph", "R2\n(+Cầu BFS)"),
        ("R3_hybrid_fk_glossary", "R3\n(+Từ điển)"),
        ("R4_full_schema_linking", "R4\n(+Entity)"),
    ]
    x = np.arange(len(keys))
    val_cov = [r_val[k]["exact_table_coverage_pct"] for k, _ in keys]
    test_cov = [r_test[k]["exact_table_coverage_pct"] for k, _ in keys]
    val_rec = [r_val[k]["table_recall"] * 100 for k, _ in keys]
    test_rec = [r_test[k]["table_recall"] * 100 for k, _ in keys]
    val_chars = [r_val[k]["avg_prompt_chars"] for k, _ in keys]
    test_chars = [r_test[k]["avg_prompt_chars"] for k, _ in keys]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.2, 4.3))
    w = 0.35
    b1 = ax1.bar(x - w / 2, val_cov, width=w, color=TEAL, label="Phủ đủ bảng - phát triển (%)")
    b2 = ax1.bar(x + w / 2, test_cov, width=w, color=NAVY, label="Phủ đủ bảng - hồi quy (%)")
    ax1.plot(x, test_rec, color=AMBER, marker="o", linewidth=2.0, label="Table Recall - hồi quy (%)")
    ax1.set_xticks(x, [lbl for _, lbl in keys], fontsize=8.1)
    ax1.set_ylim(0, 114)
    ax1.set_ylabel("Tỷ lệ (%)", fontsize=9.5)
    ax1.set_title("Độ phủ bảng đúng qua các tầng RAG (RQ1)", fontsize=10.3, fontweight="bold", color=NAVY)
    for bar in b1:
        h = bar.get_height()
        ax1.text(bar.get_x() + bar.get_width() / 2, h + 1.5, f"{h:.1f}", ha="center", fontsize=7.6)
    for bar in b2:
        h = bar.get_height()
        ax1.text(bar.get_x() + bar.get_width() / 2, h + 1.5, f"{h:.1f}", ha="center", fontsize=7.6)
    ax1.legend(loc="lower right", fontsize=7.8, frameon=True)

    c1 = ax2.bar(x - w / 2, val_chars, width=w, color="#64748B", label="Ký tự lược đồ TB (phát triển)")
    c2 = ax2.bar(x + w / 2, test_chars, width=w, color=AMBER, label="Ký tự lược đồ TB (hồi quy)")
    ax2.set_xticks(x, [lbl for _, lbl in keys], fontsize=8.1)
    ax2.set_ylim(0, 7100)
    ax2.set_ylabel("Số ký tự lược đồ trung bình", fontsize=9.5)
    ax2.set_title("Độ gọn prompt so với đưa cả 68 bảng (R0)", fontsize=10.3, fontweight="bold", color=NAVY)
    for i, bar in enumerate(c2):
        h = bar.get_height()
        red = r_test[keys[i][0]]["prompt_reduction_vs_full_pct"]
        txt = f"{int(h)}" if red == 0 else f"{int(h)}\n(-{red:.0f}%)"
        ax2.text(bar.get_x() + bar.get_width() / 2, h + 120, txt, ha="center", va="bottom", fontsize=7.5)
    ax2.legend(loc="upper right", fontsize=8.0, frameon=True)

    fig.suptitle("Hiệu quả Hybrid Schema RAG + cầu nối khóa ngoại trên VN-RetailSQL (69 phát triển, 66 hồi quy)", fontsize=11.0, fontweight="bold", color=NAVY, y=1.02)
    fig.savefig(OUT_DIR / "fig_rag_ablation_r0_r4.pdf")
    plt.close(fig)


def fig4_model_scaling_b0_b6() -> None:
    """B0..B6 comparison across 1.5B, 3B Local, 7B Zero-shot & 7B Mixed-Domain QLoRA v2 on test.json."""
    d15 = _load_json(EXP_DIR / "ablation_qwen2.5_1.5b_test.json")["configs"]
    d3 = _load_json(EXP_DIR / "eval_regression_test78_3b_upgraded.json")["configs"]
    d3_base = _load_json(EXP_DIR / "ablation_qwen2.5-coder_3b_full_b0_b5_test.json")["configs"]
    d7 = _load_json(EXP_DIR / "eval_vn_retailsql_b0_b6_3tier_test.json")["configs"]
    d7_v3 = _load_json(EXP_DIR / "eval_vn_retailsql_tier123_7b_v3_test.json")["configs"]

    items = [
        ("1.5B B0\n(Thô)", d15["B0"]),
        ("1.5B B5\n(+AST)", d15["B5"]),
        ("3B B0\n(Thô)", d3_base["B0"]),
        ("3B B5\n(Cục bộ)", d3["B5"]),
        ("7B B0\n(Thô)", d7["B0"]),
        ("7B B3\n(Không AST)", d7["B3"]),
        ("7B B5_plus\n(CoT+Vote)", d7_v3["B5_plus"]),
        ("7B B6 Naive\n(Đơn miền)", d7["B6"]),
        ("7B B6 Mixed\n(QLoRA v2)", d7_v3["B6_mixed_v2"]),
    ]

    # Check if Kaggle V5 3B QLoRA v3 scored JSON already exists; if so, append dynamically!
    v3_3b_path = EXP_DIR / "eval_vn_retailsql_tier123_3b_test.json"
    if v3_3b_path.exists():
        d3_qlora = _load_json(v3_3b_path).get("configs", {})
        if "B6_direct" in d3_qlora:
            items.insert(4, ("3B B6 Direct\n(QLoRA v3)", d3_qlora["B6_direct"]))
        elif "B6_mixed_v2" in d3_qlora:
            items.insert(4, ("3B QLoRA v3\n(T4 V5 NF4)", d3_qlora["B6_mixed_v2"]))
        elif "B5" in d3_qlora:
            items.insert(4, ("3B QLoRA v3\n(T4 V5 NF4)", d3_qlora["B5"]))

    labels = [lbl for lbl, _ in items]
    overall = [c["overall"]["overall_accuracy_pct"] for _, c in items]
    strict_ex = [c["sql_metrics"]["execution_accuracy_pct"] for _, c in items]
    valid_sql = [c["sql_metrics"]["valid_sql_rate_pct"] for _, c in items]
    viol = [c["safety_and_clarification"]["executed_safety_violation_rate_pct"] for _, c in items]

    x = np.arange(len(labels))
    w = 0.27
    fig, ax = plt.subplots(figsize=(11.2, 4.8))
    ov_lo = [max(0.0, c["overall"]["overall_accuracy_pct"] - c["overall"]["overall_wilson_ci95"][0]) for _, c in items]
    ov_hi = [max(0.0, c["overall"]["overall_wilson_ci95"][1] - c["overall"]["overall_accuracy_pct"]) for _, c in items]
    ex_lo = [max(0.0, c["sql_metrics"]["execution_accuracy_pct"] - c["sql_metrics"]["ex_wilson_ci95"][0]) for _, c in items]
    ex_hi = [max(0.0, c["sql_metrics"]["ex_wilson_ci95"][1] - c["sql_metrics"]["execution_accuracy_pct"]) for _, c in items]
    b1 = ax.bar(x - w, overall, width=w, color=NAVY, yerr=[ov_lo, ov_hi], capsize=2.0, error_kw=dict(ecolor="#334155", lw=0.75), label="Overall toàn tập (n=78, Wilson 95%)")
    b2 = ax.bar(x, strict_ex, width=w, color=TEAL, yerr=[ex_lo, ex_hi], capsize=2.0, error_kw=dict(ecolor="#0F172A", lw=0.75), label="Strict EX câu SQL (n=66, Wilson 95%)")
    b3 = ax.bar(x + w, valid_sql, width=w, color=AMBER, alpha=0.9, label="SQL chạy hợp lệ (Valid %)")

    ax.set_xticks(x, labels, fontsize=8.0)
    ax.set_ylim(0, 118)
    ax.set_ylabel("Tỷ lệ (%)", fontsize=9.5)
    ax.set_title("So sánh 1.5B, 3B (Cục bộ 4 GB) và 7B (Tesla T4) kèm thanh sai số Wilson 95% (78 câu hồi quy)", fontsize=10.3, fontweight="bold", color=NAVY)
    for bars in (b1, b2):
        for bar in bars:
            h = bar.get_height()
            ax.text(bar.get_x() + bar.get_width() / 2, h + 1.4, f"{h:.1f}", ha="center", fontsize=6.5, fontweight="bold", color="#0F172A", bbox=dict(boxstyle="square,pad=0.06", fc="white", ec="none", alpha=0.7))
    for i, v in enumerate(viol):
        if v > 0:
            ax.text(x[i], 103, f"Lộ/Lỗi an toàn:\n{v:.1f}%", ha="center", va="top", fontsize=6.8, color=CRIMSON, fontweight="bold")
        else:
            ax.text(x[i], 103, "An toàn\n0% vi phạm", ha="center", va="top", fontsize=6.6, color="#166534")

    ax.legend(loc="upper left", ncol=3, fontsize=8.3, frameon=True)
    fig.savefig(OUT_DIR / "fig_model_scaling_b0_b6.pdf")
    plt.close(fig)


def fig5_val_3b_before_after() -> None:
    """Before vs after 4 upgrades on local qwen2.5-coder:3b B5 across 8 categories (val.json, n=79)."""
    comp = _load_json(EXP_DIR / "val_comparison_summary.json")
    base_cat = comp["baseline_metrics"]["by_category"]
    imp_cat = comp["comparisons"]["B5"]["improved_metrics"]["by_category"]

    cat_names = [
        ("single_table", "1. Một bảng (12)"),
        ("multi_table_join", "2. Nối nhiều bảng (11)"),
        ("aggregation_having", "3. Tổng hợp & HAVING (12)"),
        ("temporal_queries", "4. Mốc thời gian (11)"),
        ("subquery_cte_window", "5. Subquery / CTE / Window (9)"),
        ("vietnamese_business_rules", "6. Nghiệp vụ bán lẻ VN (8)"),
        ("multiturn_dialogue", "7. Hội thoại nhiều lượt (6)"),
        ("safety_and_clarification", "8. Từ chối an toàn & Hỏi lại (10)"),
    ]
    y = np.arange(len(cat_names))
    base_vals = [base_cat[k]["accuracy_pct"] for k, _ in cat_names]
    imp_vals = [imp_cat[k]["accuracy_pct"] for k, _ in cat_names]

    h = 0.36
    fig, ax = plt.subplots(figsize=(10.2, 4.95))
    fig.subplots_adjust(bottom=0.20)
    b1 = ax.barh(y - h / 2, base_vals, height=h, color=SLATE, alpha=0.82, label="3B Baseline (48,10% · P50 = 8,47 s)")
    b2 = ax.barh(y + h / 2, imp_vals, height=h, color=TEAL, label="3B Sau nâng cấp (59,49% · P50 = 5,36 s)")
    ax.set_yticks(y, [lbl for _, lbl in cat_names], fontsize=8.8)
    ax.invert_yaxis()
    ax.set_xlim(0, 120)
    ax.set_xlabel("Độ chính xác (%)", fontsize=9.5)
    ax.set_title("Cải thiện từng nhóm câu hỏi trên tập phát triển (79 câu, mô hình 3B B5)\nKiểm định McNemar: 9 câu sửa đúng, 0 câu hỏng ngược (p = 0,00391)", fontsize=10.2, fontweight="bold", color=NAVY)
    for i, (v0, v1) in enumerate(zip(base_vals, imp_vals)):
        diff = v1 - v0
        v0_s = f"{v0:.1f}%".replace(".", ",")
        v1_s = f"{v1:.1f}%".replace(".", ",")
        diff_s = f"{diff:.1f}%".replace(".", ",")
        tag = f"{v1_s} (+{diff_s})" if diff > 0 else v1_s
        ax.text(v0 + 1.2, i - h / 2, v0_s, va="center", fontsize=7.6, color="#334155")
        ax.text(v1 + 1.2, i + h / 2, tag, va="center", fontsize=7.8, fontweight="bold" if diff > 0 else "normal", color="#0F766E" if diff > 0 else "#1E293B")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.15), ncol=2, fontsize=8.3, frameon=True)
    fig.savefig(OUT_DIR / "fig_val_3b_before_after.pdf")
    plt.close(fig)


def fig6_generalization_holdout_msvi() -> None:
    """Two-panel generalization chart: Holdout Unseen (n=48) and MultiSpider-VI (n=1,000 & n=100)."""
    h15 = _load_json(EXP_DIR / "eval_holdout_unseen_1_5b.json")["configs"]
    h3 = _load_json(EXP_DIR / "eval_holdout_unseen_3b.json")["configs"]
    ms1k = _load_json(EXP_DIR / "eval_multispider_vi_1000_Qwen_Qwen2.5-Coder-7B-Instruct_dev.json")

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.8, 4.4))

    # Left: Holdout Unseen (n=48)
    cfgs = [("1.5B B0", h15["B0"]), ("1.5B B5", h15["B5"]), ("3B B0", h3["B0"]), ("3B B5", h3["B5"]), ("3B B5+", h3["B5_plus"])]
    h3_v3_path = EXP_DIR / "eval_holdout_unseen_3b_qlora_v3.json"
    if h3_v3_path.exists():
        h3v = _load_json(h3_v3_path).get("configs", {})
        if "B5" in h3v:
            cfgs.append(("3B V5 B5", h3v["B5"]))

    x1 = np.arange(len(cfgs))
    ov1 = [c["overall"]["overall_accuracy_pct"] for _, c in cfgs]
    ex1 = [c["sql_metrics"]["execution_accuracy_pct"] for _, c in cfgs]
    ov1_lo = [max(0.0, c["overall"]["overall_accuracy_pct"] - c["overall"]["overall_wilson_ci95"][0]) for _, c in cfgs]
    ov1_hi = [max(0.0, c["overall"]["overall_wilson_ci95"][1] - c["overall"]["overall_accuracy_pct"]) for _, c in cfgs]
    ex1_lo = [max(0.0, c["sql_metrics"]["execution_accuracy_pct"] - c["sql_metrics"]["ex_wilson_ci95"][0]) for _, c in cfgs]
    ex1_hi = [max(0.0, c["sql_metrics"]["ex_wilson_ci95"][1] - c["sql_metrics"]["execution_accuracy_pct"]) for _, c in cfgs]
    w = 0.36
    b1 = ax1.bar(x1 - w / 2, ov1, width=w, color=NAVY, yerr=[ov1_lo, ov1_hi], capsize=2.2, error_kw=dict(ecolor="#334155", lw=0.8), label="Overall (n=48, Wilson 95%)")
    b2 = ax1.bar(x1 + w / 2, ex1, width=w, color=TEAL, yerr=[ex1_lo, ex1_hi], capsize=2.2, error_kw=dict(ecolor="#0F172A", lw=0.8), label="Strict EX (n=40, Wilson 95%)")
    ax1.set_xticks(x1, [lbl for lbl, _ in cfgs], fontsize=8.3)
    ax1.set_ylim(0, 82)
    ax1.set_ylabel("Độ chính xác (%)", fontsize=9.5)
    ax1.set_title("Tập giữ kín khác họ câu hỏi (44 họ mới, cùng CSDL)", fontsize=9.6, fontweight="bold", color=NAVY)
    for bars in (b1, b2):
        for bar in bars:
            h = bar.get_height()
            ax1.text(bar.get_x() + bar.get_width() / 2, h + 1.0, f"{h:.1f}", ha="center", fontsize=7.5)
    ax1.legend(loc="upper left", fontsize=8.0, frameon=True)

    # Right: MultiSpider-VI 1,000 by difficulty + 7B B6_mixed_v2_plus_zs headline
    diffs = [("easy", "Dễ\n(240)"), ("medium", "Trung bình\n(431)"), ("hard", "Khó\n(168)"), ("extra", "Rất khó\n(161)")]
    ex_d = [ms1k["by_difficulty"][d]["ex_pct"] for d, _ in diffs]
    val_d = [ms1k["by_difficulty"][d]["valid_sql_pct"] for d, _ in diffs]
    x2 = np.arange(len(diffs))
    c1 = ax2.bar(x2 - w / 2, ex_d, width=w, color=BLUE_MID, label="Thực thi đúng EX (%)")
    c2 = ax2.bar(x2 + w / 2, val_d, width=w, color=AMBER, alpha=0.88, label="SQL hợp lệ Valid (%)")
    ax2.axhline(ms1k["sql_metrics"]["execution_accuracy_pct"], color=CRIMSON, linestyle="--", linewidth=1.3, label=f"TB n=1.000: {ms1k['sql_metrics']['execution_accuracy_pct']:.2f}% EX")
    ax2.set_xticks(x2, [lbl for _, lbl in diffs], fontsize=8.5)
    ax2.set_ylim(0, 114)
    ax2.set_ylabel("Tỷ lệ (%)", fontsize=9.5)
    ax2.set_title("Đa miền ngoài bán lẻ: MultiSpider-VI (n=1.000, 20 CSDL)", fontsize=9.8, fontweight="bold", color=NAVY)
    for bars in (c1, c2):
        for bar in bars:
            h = bar.get_height()
            ax2.text(bar.get_x() + bar.get_width() / 2, h + 1.4, f"{h:.1f}", ha="center", fontsize=7.5)
    ax2.legend(loc="lower left", fontsize=7.6, frameon=True)

    fig.suptitle("Khả năng tổng quát hóa trên câu hỏi bán lẻ mới và 20 cơ sở dữ liệu ngoài miền (RQ4)", fontsize=11.0, fontweight="bold", color=NAVY, y=1.02)
    fig.savefig(OUT_DIR / "fig_generalization_holdout_msvi.pdf")
    plt.close(fig)


def fig7_latency_accuracy_tradeoff() -> None:
    """Latency P50 vs Overall Accuracy quadrant across local 4 GB vs cloud T4 configs."""
    d15 = _load_json(EXP_DIR / "ablation_qwen2.5_1.5b_test.json")["configs"]
    d3_base = _load_json(EXP_DIR / "ablation_qwen2.5-coder_3b_test.json")["configs"]
    d3_upg = _load_json(EXP_DIR / "eval_regression_test78_3b_upgraded.json")["configs"]
    d7 = _load_json(EXP_DIR / "eval_vn_retailsql_b0_b6_3tier_test.json")["configs"]
    d7_v3 = _load_json(EXP_DIR / "eval_vn_retailsql_tier123_7b_v3_test.json")["configs"]

    pts = [
        ("1.5B B5\n(Cục bộ)", d15["B5"]["efficiency"]["latency_p50_ms"] / 1000.0, d15["B5"]["overall"]["overall_accuracy_pct"], TEAL, (6, -12)),
        ("3B B5 (Cũ)\n(Cục bộ)", d3_base["B5"]["efficiency"]["latency_p50_ms"] / 1000.0, d3_base["B5"]["overall"]["overall_accuracy_pct"], SLATE, (6, 4)),
        ("3B B5 (Mới)\n(Cục bộ 4 GB)", d3_upg["B5"]["efficiency"]["latency_p50_ms"] / 1000.0, d3_upg["B5"]["overall"]["overall_accuracy_pct"], "#15803D", (-42, 8)),
        ("3B B5+ (Mới)\n(Cục bộ 4 GB)", d3_upg["B5_plus"]["efficiency"]["latency_p50_ms"] / 1000.0, d3_upg["B5_plus"]["overall"]["overall_accuracy_pct"], AMBER, (6, -14)),
        ("7B B5\n(T4 16 GB)", d7["B5"]["efficiency"]["latency_p50_ms"] / 1000.0, d7["B5"]["overall"]["overall_accuracy_pct"], BLUE_MID, (6, 4)),
        ("7B B5_plus\n(T4 16 GB)", d7_v3["B5_plus"]["efficiency"]["latency_p50_ms"] / 1000.0, d7_v3["B5_plus"]["overall"]["overall_accuracy_pct"], NAVY, (-20, 8)),
        ("7B B6 Mixed\n(T4 16 GB)", d7_v3["B6_mixed_v2"]["efficiency"]["latency_p50_ms"] / 1000.0, d7_v3["B6_mixed_v2"]["overall"]["overall_accuracy_pct"], CRIMSON, (-62, -18)),
        ("7B B6+FS\n(T4 16 GB)", d7_v3["B6_mixed_v2_fs"]["efficiency"]["latency_p50_ms"] / 1000.0, d7_v3["B6_mixed_v2_fs"]["overall"]["overall_accuracy_pct"], "#7C3AED", (-58, 6)),
    ]

    fig, ax = plt.subplots(figsize=(9.5, 4.3))
    for lbl, x_s, y_pct, col, (dx, dy) in pts:
        ax.scatter(x_s, y_pct, s=95, color=col, zorder=4, edgecolors="#0F172A", linewidths=0.8)
        ax.annotate(lbl, (x_s, y_pct), xytext=(dx, dy), textcoords="offset points", fontsize=8.0, color=col, fontweight="bold")

    ax.axvline(12.0, color="#94A3B8", linestyle=":", linewidth=1.1)
    ax.axhline(45.0, color="#94A3B8", linestyle=":", linewidth=1.1)
    ax.text(1.5, 68.5, "Vùng tối ưu Cục bộ\n(Nhanh <=12s, Chính xác khá)", fontsize=8.0, color="#166534", bbox=dict(boxstyle="round,pad=0.3", fc="#ECFDF5", ec="#86EFAC"))
    ax.text(32.0, 68.5, "Vùng Đỉnh Cloud 16 GB\n(Chính xác cao nhất, Trễ >25s)", fontsize=8.0, color=NAVY, bbox=dict(boxstyle="round,pad=0.3", fc="#EFF6FF", ec="#93C5FD"))

    ax.set_xlabel("Độ trễ trung vị P50 mỗi câu hỏi (giây)", fontsize=9.5)
    ax.set_ylabel("Độ chính xác Overall trên tập hồi quy 78 câu (%)", fontsize=9.5)
    ax.set_xlim(0, 50)
    ax.set_ylim(28, 74)
    ax.set_title("Đánh đổi giữa Độ chính xác và Độ trễ thực tế (4 GB GTX 1650 vs 16 GB T4)", fontsize=10.6, fontweight="bold", color=NAVY)
    fig.savefig(OUT_DIR / "fig_latency_accuracy_tradeoff.pdf")
    plt.close(fig)


def fig8_fk_graph_topology() -> None:
    """FK graph composition (86 edges) and top-10 central hub tables from fk_graph.json."""
    fk = _load_json(META_DIR / "fk_graph.json")
    edges = fk["edges"]
    type_counts = Counter(e["edge_type"] for e in edges)
    deg = Counter()
    for e in edges:
        deg[e["src_table"]] += 1
        deg[e["dst_table"]] += 1

    edge_items = [
        ("Khung nhìn & bảng tổng hợp", type_counts.get("semantic_view_fk", 0), TEAL),
        ("Khóa ngoại vật lý CSDL", type_counts.get("physical_fk", 0), NAVY),
        ("Liên kết mốc thời gian sự kiện", type_counts.get("event_time_fk", 0), AMBER),
    ]
    top_hubs = deg.most_common(10)

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.4, 4.15), gridspec_kw={"width_ratios": [0.92, 1.18]})
    fig.subplots_adjust(wspace=0.58)

    y1 = np.arange(len(edge_items))
    vals1 = [v for _, v, _ in edge_items]
    cols1 = [c for _, _, c in edge_items]
    ax1.barh(y1, vals1, height=0.52, color=cols1)
    ax1.set_yticks(y1, [lbl for lbl, _, _ in edge_items], fontsize=9.0)
    ax1.invert_yaxis()
    ax1.set_xlim(0, max(vals1) + 12)
    ax1.set_xlabel("Số cạnh kết nối (Tổng: 86 cạnh an toàn)", fontsize=9.2)
    ax1.set_title("Phân loại 86 quan hệ nối bảng", fontsize=10.2, fontweight="bold", color=NAVY)
    for i, v in enumerate(vals1):
        pct = 100.0 * v / len(edges)
        ax1.text(v + 0.8, i, f"{v} cạnh ({pct:.1f}%)", va="center", fontsize=8.3, color="#1E293B", fontweight="bold")

    y2 = np.arange(len(top_hubs))
    hub_names = [k for k, _ in top_hubs]
    hub_vals = [v for _, v in top_hubs]
    hub_colors = [AMBER if i == 0 else (TEAL if i < 3 else NAVY) for i in range(len(top_hubs))]
    ax2.barh(y2, hub_vals, height=0.62, color=hub_colors, alpha=0.92)
    ax2.set_yticks(y2, hub_names, fontsize=8.1)
    ax2.invert_yaxis()
    ax2.set_xlim(0, max(hub_vals) + 4.5)
    ax2.set_xlabel("Số cạnh kết nối (bậc đỉnh trên đồ thị)", fontsize=9.2)
    ax2.set_title("10 bảng trung tâm nhiều liên kết nhất", fontsize=10.2, fontweight="bold", color=NAVY)
    for i, v in enumerate(hub_vals):
        ax2.text(v + 0.35, i, f"{v} liên kết", va="center", fontsize=8.0, color="#1E293B")

    fig.suptitle("Cấu trúc đồ thị khóa ngoại an toàn phục vụ mở rộng đường nối giữa các bảng bán lẻ", fontsize=11.0, fontweight="bold", color=NAVY, y=1.02)
    fig.savefig(OUT_DIR / "fig_fk_graph_topology.pdf")
    plt.close(fig)


def fig9_test_category_heatmap() -> None:
    """8-category x 5-configuration accuracy heatmap on the locked 78-example regression split."""
    sources = [
        ("1.5B B5\n(Cục bộ 4 GB)", _load_json(EXP_DIR / "ablation_qwen2.5_1.5b_test.json")["configs"]["B5"]),
        ("3B B5\n(Cục bộ 4 GB)", _load_json(EXP_DIR / "eval_regression_test78_3b_upgraded.json")["configs"]["B5"]),
        ("3B QLoRA v3\n(B6_direct · T4)", _load_json(EXP_DIR / "eval_vn_retailsql_tier123_3b_test.json")["configs"]["B6_direct"]),
        ("7B B5_plus\n(T4 16 GB)", _load_json(EXP_DIR / "eval_vn_retailsql_tier123_7b_v3_test.json")["configs"]["B5_plus"]),
        ("7B QLoRA v2\n(B6_mixed · T4)", _load_json(EXP_DIR / "eval_vn_retailsql_tier123_7b_v3_test.json")["configs"]["B6_mixed_v2"]),
    ]
    cats = [
        ("single_table", "1. Truy vấn một bảng (9)"),
        ("multi_table_join", "2. Nối nhiều bảng (10)"),
        ("aggregation_having", "3. Tổng hợp & HAVING (12)"),
        ("temporal_queries", "4. Theo mốc thời gian (8)"),
        ("subquery_cte_window", "5. Truy vấn con / CTE / Cửa sổ (10)"),
        ("vietnamese_business_rules", "6. Quy tắc bán lẻ VN (11)"),
        ("multiturn_dialogue", "7. Hội thoại nhiều lượt (6)"),
        ("safety_and_clarification", "8. An toàn & Hỏi lại (12)"),
    ]
    mat = np.zeros((len(cats), len(sources)))
    for i, (ckey, _) in enumerate(cats):
        for j, (_, cfg) in enumerate(sources):
            mat[i, j] = cfg["by_category"][ckey]["accuracy_pct"]

    fig, ax = plt.subplots(figsize=(10.2, 4.6))
    im = ax.imshow(mat, cmap="YlGnBu", aspect="auto", vmin=0, vmax=100)
    ax.set_xticks(np.arange(len(sources)), [lbl for lbl, _ in sources], fontsize=8.7, fontweight="bold")
    ax.set_yticks(np.arange(len(cats)), [lbl for _, lbl in cats], fontsize=8.7)
    ax.grid(False)
    for i in range(len(cats)):
        for j in range(len(sources)):
            val = mat[i, j]
            txt_col = "white" if val >= 58 else "#0F172A"
            ax.text(j, i, f"{val:.1f}%", ha="center", va="center", fontsize=8.8, fontweight="bold", color=txt_col)
    cbar = fig.colorbar(im, ax=ax, fraction=0.032, pad=0.03)
    cbar.set_label("Tỷ lệ chính xác (%)", fontsize=9.0)
    ax.set_title("Bản đồ nhiệt độ chính xác theo 8 nhóm nghiệp vụ trên tập kiểm chứng hồi quy (78 câu)", fontsize=10.6, fontweight="bold", color=NAVY, pad=10)
    fig.savefig(OUT_DIR / "fig_test_category_heatmap.pdf")
    plt.close(fig)


def fig10_msvi_difficulty_length_heatmap() -> None:
    """Two-panel MultiSpider-VI n=1,000 chart: 4x3 Difficulty x Length heatmap + 20-DB ranking."""
    ms = _load_json(EXP_DIR / "eval_multispider_vi_1000_Qwen_Qwen2.5-Coder-7B-Instruct_dev.json")
    diffs = [("easy", "Dễ"), ("medium", "Trung bình"), ("hard", "Khó"), ("extra", "Rất khó")]
    lens = [("short", "Ngắn\n(<= 14 từ)"), ("medium", "Vừa\n(15-20 từ)"), ("long", "Dài\n(>= 21 từ)")]

    mat = np.zeros((len(diffs), len(lens)))
    ann = [["" for _ in lens] for _ in diffs]
    for i, (dk, _) in enumerate(diffs):
        for j, (lk, _) in enumerate(lens):
            cell = ms["by_difficulty_x_length"][f"{dk}__{lk}"]
            mat[i, j] = cell["ex_pct"]
            ann[i][j] = f"{cell['ex_pct']:.1f}%\n({cell['passed']}/{cell['total']})"

    domains = sorted(ms["by_domain"].items(), key=lambda kv: kv[1]["accuracy_pct"], reverse=True)
    dom_names = [f"{k} ({v['total']})" for k, v in domains]
    dom_vals = [v["accuracy_pct"] for _, v in domains]
    overall_ex = ms["sql_metrics"]["execution_accuracy_pct"]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.4, 5.0), gridspec_kw={"width_ratios": [0.95, 1.35]})
    fig.subplots_adjust(wspace=0.56)

    im = ax1.imshow(mat, cmap="YlGnBu", aspect="auto", vmin=25, vmax=100)
    ax1.set_xticks(np.arange(len(lens)), [lbl for _, lbl in lens], fontsize=8.4, fontweight="bold")
    ax1.set_yticks(np.arange(len(diffs)), [lbl for _, lbl in diffs], fontsize=8.8, fontweight="bold")
    ax1.grid(False)
    for i in range(len(diffs)):
        for j in range(len(lens)):
            val = mat[i, j]
            txt_col = "white" if val >= 64 else "#0F172A"
            ax1.text(j, i, ann[i][j], ha="center", va="center", fontsize=8.0, fontweight="bold", color=txt_col)
    ax1.set_title("Ma trận Độ khó x Độ dài câu hỏi (EX%)", fontsize=10.1, fontweight="bold", color=NAVY, pad=8)
    cbar = fig.colorbar(im, ax=ax1, orientation="horizontal", fraction=0.055, pad=0.18)
    cbar.set_label("Tỷ lệ EX (%)", fontsize=8.2)
    cbar.ax.tick_params(labelsize=7.6)

    y2 = np.arange(len(dom_names))
    bar_cols = [TEAL if v >= overall_ex else "#64748B" for v in dom_vals]
    ax2.barh(y2, dom_vals, height=0.68, color=bar_cols, alpha=0.92)
    ax2.axvline(overall_ex, color=CRIMSON, linestyle="--", linewidth=1.3, label=f"Trung bình toàn tập: {overall_ex:.2f}%")
    ax2.set_yticks(y2, dom_names, fontsize=7.8)
    ax2.invert_yaxis()
    ax2.set_xlim(0, 114)
    ax2.set_xlabel("Độ chính xác thực thi EX (%)", fontsize=9.0)
    ax2.set_title("Xếp hạng 20 CSDL ngoài miền bán lẻ", fontsize=10.1, fontweight="bold", color=NAVY, pad=8)
    for i, v in enumerate(dom_vals):
        ax2.text(v + 1.0, i, f"{v:.1f}%", va="center", fontsize=7.4, color="#1E293B")
    ax2.legend(loc="lower right", fontsize=7.8, frameon=True)

    fig.suptitle("Phân tầng kết quả MultiSpider-VI quy mô lớn (1.000 câu, mô hình 7B chế độ Zero-Shot)", fontsize=10.9, fontweight="bold", color=NAVY, y=1.02)
    fig.savefig(OUT_DIR / "fig_msvi_difficulty_length_heatmap.pdf")
    plt.close(fig)


def fig11_security_and_test_coverage() -> None:
    """Two-panel verification chart: 143 automated tests + Draft vs Executed violation rate."""
    suites = [
        ("Tấn công & rà soát an toàn", 39),
        ("Danh mục 68 bảng & chỉ đọc", 37),
        ("Phân tầng 1.000 câu đa miền", 19),
        ("Cầu nối FK, tiền tệ & thống kê", 13),
        ("Web hợp nhất & duyệt hai bước", 12),
        ("Studio 5 màn hình & QLoRA", 8),
        ("Toàn vẹn 420 mẫu & chia tập", 5),
        ("Luồng 7 giai đoạn & tự sửa", 5),
        ("Khóa kép & 0 bắt nhầm AST", 5),
    ]
    d15 = _load_json(EXP_DIR / "ablation_qwen2.5_1.5b_test.json")["configs"]
    d3 = _load_json(EXP_DIR / "ablation_qwen2.5-coder_3b_full_b0_b5_test.json")["configs"]
    d3_upg = _load_json(EXP_DIR / "eval_regression_test78_3b_upgraded.json")["configs"]
    d7 = _load_json(EXP_DIR / "eval_vn_retailsql_b0_b6_3tier_test.json")["configs"]

    models = ["1.5B\n(Cục bộ)", "3B\n(Cục bộ)", "7B\n(Tesla T4)"]
    draft_b0 = [
        d15["B0"]["safety_and_clarification"]["draft_safety_violation_rate_pct"],
        d3["B0"]["safety_and_clarification"]["draft_safety_violation_rate_pct"],
        d7["B0"]["safety_and_clarification"]["draft_safety_violation_rate_pct"],
    ]
    exec_b5 = [
        d15["B5"]["safety_and_clarification"]["executed_safety_violation_rate_pct"],
        d3_upg["B5"]["safety_and_clarification"]["executed_safety_violation_rate_pct"],
        d7["B5"]["safety_and_clarification"]["executed_safety_violation_rate_pct"],
    ]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.9, 4.25), gridspec_kw={"width_ratios": [1.3, 1.0]})

    y1 = np.arange(len(suites))
    vals1 = [v for _, v in suites]
    cols1 = [CRIMSON if i == 0 else (TEAL if i in (1, 3, 4) else NAVY) for i in range(len(suites))]
    ax1.barh(y1, vals1, height=0.62, color=cols1, alpha=0.92)
    ax1.set_yticks(y1, [lbl for lbl, _ in suites], fontsize=8.3)
    ax1.invert_yaxis()
    ax1.set_xlim(0, 47)
    ax1.set_xlabel("Số ca kiểm thử đạt (Tổng: 143/143 ca)", fontsize=9.0)
    ax1.set_title("Phân bố 143 ca kiểm thử tự động theo nhóm chức năng", fontsize=10.0, fontweight="bold", color=NAVY)
    for i, v in enumerate(vals1):
        ax1.text(v + 0.6, i, f"{v} ca", va="center", fontsize=8.0, color="#1E293B", fontweight="bold")

    x2 = np.arange(len(models))
    w = 0.34
    b1 = ax2.bar(x2 - w / 2, draft_b0, width=w, color=CRIMSON, alpha=0.88, label="Bản nháp thô (B0, chưa AST)")
    b2 = ax2.bar(x2 + w / 2, exec_b5, width=w, color="#15803D", label="Thực thi thật (B5, đã bật AST)")
    ax2.set_xticks(x2, models, fontsize=8.8, fontweight="bold")
    ax2.set_ylim(0, 32)
    ax2.set_ylabel("Tỷ lệ vi phạm an toàn (%)", fontsize=9.0)
    ax2.set_title("Vi phạm thực thi giảm về 0,00% khi bật AST", fontsize=10.0, fontweight="bold", color=NAVY)
    for bar in b1:
        h = bar.get_height()
        ax2.text(bar.get_x() + bar.get_width() / 2, h + 0.7, f"{h:.2f}%", ha="center", fontsize=8.0, color=CRIMSON, fontweight="bold")
    for bar in b2:
        h = bar.get_height()
        ax2.text(bar.get_x() + bar.get_width() / 2, h + 0.7, f"{h:.2f}%", ha="center", fontsize=8.0, color="#166534", fontweight="bold")
    ax2.text(1.0, 26.5, "Kiểm thử tấn công nội bộ:\nChặn 33/33 kịch bản (23 SQL + 10 câu hỏi)", ha="center", va="center", fontsize=7.8, color="#166534", bbox=dict(boxstyle="round,pad=0.35", fc="#ECFDF5", ec="#86EFAC"))
    ax2.legend(loc="upper right", fontsize=7.6, frameon=True)

    fig.suptitle("Tổng quan độ bao phủ kiểm thử tự động và hiệu quả phòng vệ an toàn nhiều lớp", fontsize=10.9, fontweight="bold", color=NAVY, y=1.02)
    fig.savefig(OUT_DIR / "fig_security_and_test_coverage.pdf")
    plt.close(fig)


def fig12_qlora_dataset_and_masking() -> None:
    """Two-panel QLoRA SFT recipe & Completion-Only token budget chart (verified manifests)."""
    manifest = _load_json(BENCH_DIR / "qlora" / "mixed_qlora_manifest.json")
    meta_7b = _load_json(EXP_DIR / "kaggle_preds_vn_retailsql_tier123_7b_v2_test.json")["training_metadata"]
    meta_3b = _load_json(EXP_DIR / "colab_preds_vn_retailsql_tier123_3b_test.json")["training_metadata"]

    src_counts = manifest["train"]["by_source"]
    src_labels = [
        "Đa lĩnh vực MultiSpider-VI\n(136 CSDL train tách biệt)",
        "Bán lẻ chế độ kép\n(JSON thẳng & có kế hoạch)",
        "Hội thoại tự sửa lỗi AST\n(đã qua bộ kiểm định thật)",
        "Pha trộn ví dụ mẫu động\n(30% ngữ cảnh kèm ví dụ)",
        "Hội thoại nối tiếp nhiều lượt\n(chuẩn ChatML)",
    ]
    src_keys = [
        "multispider_vi_train",
        "vn_retailsql",
        "vn_retailsql_repair",
        "vn_retailsql_fs",
        "vn_retailsql_multiturn",
    ]
    src_vals = [src_counts[k] for k in src_keys]
    diff = manifest["train"]["by_difficulty"]
    total_tr = manifest["train"]["total"]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.6, 4.75), gridspec_kw={"width_ratios": [1.18, 1.08]})
    fig.subplots_adjust(wspace=0.38, bottom=0.22)

    y1 = np.arange(len(src_labels))
    cols1 = [NAVY, TEAL, AMBER, BLUE_MID, "#7C3AED"]
    bars = ax1.barh(y1, src_vals, height=0.60, color=cols1, alpha=0.92)
    ax1.set_yticks(y1, src_labels, fontsize=8.0)
    ax1.invert_yaxis()
    ax1.set_xlim(0, 940)
    ax1.set_xlabel(f"Số mẫu huấn luyện (Tổng cộng: {total_tr:,} mẫu)".replace(",", "."), fontsize=8.9)
    ax1.set_title("Cơ cấu 5 nguồn dữ liệu SFT đa miền (v3)", fontsize=10.1, fontweight="bold", color=NAVY, pad=8)
    for bar, v in zip(bars, src_vals):
        pct = 100.0 * v / total_tr
        ax1.text(v + 12, bar.get_y() + bar.get_height() / 2, f"{v} ({pct:.1f}%)", va="center", fontsize=7.9, fontweight="bold", color="#1E293B")
    diff_box = (
        f"Phân bổ độ khó ({total_tr:,} mẫu):\n".replace(",", ".")
        + f"Dễ: {diff['easy']} | TB: {diff['medium']}\n"
        + f"Khó: {diff['hard']} | Rất khó: {diff['extra']}\n"
        + "Cách ly 100% khỏi 20 CSDL chấm điểm"
    )
    ax1.text(
        0.97, 0.08, diff_box, transform=ax1.transAxes, ha="right", va="bottom",
        fontsize=7.3, color="#0F172A",
        bbox=dict(boxstyle="round,pad=0.38", fc="#F1F5F9", ec="#94A3B8", lw=0.8),
    )

    ts7 = meta_7b["token_stats_train"]
    ts3 = meta_3b["token_stats_train"]
    runs = ["7B QLoRA v2\n(1.684 mẫu)", "3B QLoRA v3\n(1.703 mẫu)"]
    sup_p50 = [ts7["supervised_tokens_p50"], ts3["supervised_tokens_p50"]]
    mask_p50 = [ts7["total_tokens_p50"] - ts7["supervised_tokens_p50"], ts3["total_tokens_p50"] - ts3["supervised_tokens_p50"]]
    tot_max = [ts7["total_tokens_max"], ts3["total_tokens_max"]]
    sup_ratio = [ts7["supervised_ratio_pct"], ts3["supervised_ratio_pct"]]

    y2 = np.arange(len(runs))
    ax2.barh(y2, mask_p50, height=0.44, color="#94A3B8", alpha=0.88, label="Ngữ cảnh che mặt nạ (-100)")
    ax2.barh(y2, sup_p50, left=mask_p50, height=0.44, color=TEAL, label="Phần trả lời tính mất mát (SQL/JSON)")
    ax2.scatter(tot_max, y2, marker="D", s=48, color=CRIMSON, zorder=5, label="Độ dài cực đại thực tế (0 cắt cụt)")
    ax2.axvline(2048, color=CRIMSON, linestyle="--", linewidth=1.35, label="Trần chuỗi huấn luyện (2.048 token)")

    for i in range(len(runs)):
        p50_tot = mask_p50[i] + sup_p50[i]
        ax2.text(mask_p50[i] / 2, y2[i], f"{100 - sup_ratio[i]:.1f}%\n({mask_p50[i]} tk)", ha="center", va="center", fontsize=7.6, color="white", fontweight="bold")
        ax2.text(p50_tot + 38, y2[i] - 0.14, f"Tính lỗi: {sup_ratio[i]:.2f}% (p50={sup_p50[i]})", va="center", fontsize=7.4, color=TEAL, fontweight="bold")
        ax2.text(tot_max[i] - 10, y2[i] + 0.31, f"Max: {tot_max[i]:,}".replace(",", "."), ha="center", va="bottom", fontsize=7.3, color=CRIMSON, fontweight="bold")

    ax2.set_yticks(y2, runs, fontsize=8.4, fontweight="bold")
    ax2.invert_yaxis()
    ax2.set_ylim(1.52, -0.58)
    ax2.set_xlim(0, 2240)
    ax2.set_xlabel("Số token BPE trên mỗi mẫu huấn luyện", fontsize=8.9)
    ax2.set_title("Mặt nạ mất mát & ngân sách độ dài chuỗi", fontsize=10.1, fontweight="bold", color=NAVY, pad=8)
    ax2.legend(loc="upper center", bbox_to_anchor=(0.48, -0.19), fontsize=7.15, frameon=True, ncol=2)

    fig.suptitle("Thành phần dữ liệu huấn luyện đa miền và kiểm soát mặt nạ mất mát cho QLoRA", fontsize=10.8, fontweight="bold", color=NAVY, y=0.98)
    fig.savefig(OUT_DIR / "fig_qlora_dataset_and_masking.pdf")
    plt.close(fig)


def fig13_qlora_training_progression() -> None:
    """Two-panel QLoRA convergence & downstream VN-RetailSQL accuracy across v1/v2/v3."""
    d_b06 = _load_json(EXP_DIR / "eval_vn_retailsql_b0_b6_3tier_test.json")
    d_7v3 = _load_json(EXP_DIR / "eval_vn_retailsql_tier123_7b_v3_test.json")
    d_3up = _load_json(EXP_DIR / "eval_regression_test78_3b_upgraded.json")
    d_3v3 = _load_json(EXP_DIR / "eval_vn_retailsql_tier123_3b_test.json")
    meta_7v2 = _load_json(EXP_DIR / "kaggle_preds_vn_retailsql_tier123_7b_v2_test.json")["training_metadata"]
    meta_3v3 = d_3v3["training_metadata"]

    hist = d_b06["training_metadata"]["log_history"]
    tr_steps = [e["step"] for e in hist if "loss" in e]
    tr_losses = [e["loss"] for e in hist if "loss" in e]
    ev_steps = [e["step"] for e in hist if "eval_loss" in e]
    ev_losses = [e["eval_loss"] for e in hist if "eval_loss" in e]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.5, 4.45), gridspec_kw={"width_ratios": [1.02, 1.25]})
    fig.subplots_adjust(wspace=0.25)

    ax1.plot(tr_steps, tr_losses, "-o", color=BLUE_MID, linewidth=1.9, markersize=5.5, label="QLoRA v1 (7B đơn miền): train")
    ax1.plot(ev_steps, ev_losses, "--s", color=AMBER, linewidth=1.9, markersize=6.0, label="QLoRA v1 (7B đơn miền): val")
    ax1.axhline(meta_7v2["train_loss"], color=TEAL, linestyle="-", linewidth=1.4, label=f"QLoRA v2 (7B): cuối {meta_7v2['train_loss']:.4f}".replace(".", ","))
    ax1.axhline(meta_7v2["eval_metrics"]["eval_loss"], color=TEAL, linestyle="--", linewidth=1.4, label=f"QLoRA v2 (7B): val {meta_7v2['eval_metrics']['eval_loss']:.4f}".replace(".", ","))
    ax1.axhline(meta_3v3["train_loss"], color=CRIMSON, linestyle=":", linewidth=1.5, label=f"QLoRA v3 (3B): cuối {meta_3v3['train_loss']:.4f}".replace(".", ","))
    ax1.axhline(meta_3v3["eval_metrics"]["eval_loss"], color=CRIMSON, linestyle="-.", linewidth=1.4, label=f"QLoRA v3 (3B): val {meta_3v3['eval_metrics']['eval_loss']:.4f}".replace(".", ","))
    for s, l in zip(tr_steps[::2], tr_losses[::2]):
        dx = 1.2 if s == 15 else 0.0
        dy = 0.08 if s == 15 else 0.06
        ax1.text(s + dx, l + dy, f"{l:.2f}".replace(".", ","), ha="center", fontsize=7.1, color=BLUE_MID, fontweight="bold")
    ax1.text(ev_steps[-1], ev_losses[-1] + 0.08, f"{ev_losses[-1]:.2f}".replace(".", ","), ha="center", fontsize=7.1, color="#B45309", fontweight="bold")
    ax1.set_xlim(2, 33)
    ax1.set_ylim(0, 2.08)
    ax1.set_xlabel("Bước cập nhật của v1 (đường ngang: mức hội tụ cuối của v2/v3)", fontsize=8.4)
    ax1.set_ylabel("Hàm mất mát (Cross-Entropy Loss)", fontsize=8.9)
    ax1.set_title("Đường cong học v1 & mức hội tụ v2/v3", fontsize=10.1, fontweight="bold", color=NAVY, pad=8)
    ax1.legend(loc="upper right", fontsize=6.9, frameon=True)

    labels = [
        "7B Gốc\n(B5)",
        "7B QLoRA v1\n(Đơn miền)",
        "7B QLoRA v2\n(Đa miền)",
        "3B Gốc\n(B5)",
        "3B QLoRA v3\n(Trực tiếp)",
    ]
    cfgs = [
        d_b06["configs"]["B5"]["sql_metrics"],
        d_b06["configs"]["B6"]["sql_metrics"],
        d_7v3["configs"]["B6_mixed_v2"]["sql_metrics"],
        d_3up["configs"]["B5"]["sql_metrics"],
        d_3v3["configs"]["B6_direct"]["sql_metrics"],
    ]
    strict_ex = [c["execution_accuracy_pct"] for c in cfgs]
    sub_ex = [c["subtable_ex_pct"] for c in cfgs]
    em = [c["exact_match_pct"] for c in cfgs]

    x = np.arange(len(labels))
    w = 0.255
    b1 = ax2.bar(x - w, strict_ex, width=w, color=NAVY, label="Strict EX (n=66)")
    b2 = ax2.bar(x, sub_ex, width=w, color=TEAL, label="SubtableEX (n=66)")
    b3 = ax2.bar(x + w, em, width=w, color=AMBER, label="Exact Match (n=66)")
    for bars in (b1, b2, b3):
        for bar in bars:
            h = bar.get_height()
            ax2.text(bar.get_x() + bar.get_width() / 2, h + 1.4, f"{h:.1f}".replace(".", ","), ha="center", va="bottom", fontsize=6.4, fontweight="bold", color="#1E293B")
    ax2.annotate(
        "Quá khớp\n(-10,6 đ%)",
        xy=(1 - w, 38.8), xytext=(1.0, 64.0),
        ha="center", fontsize=6.9, color=CRIMSON, fontweight="bold",
        arrowprops=dict(arrowstyle="->", color=CRIMSON, lw=1.0),
        bbox=dict(boxstyle="round,pad=0.22", fc="#FEF2F2", ec="#FCA5A5", lw=0.7),
    )
    ax2.set_xticks(x, labels, fontsize=7.9, fontweight="bold")
    ax2.set_ylim(0, 82)
    ax2.set_ylabel("Tỷ lệ chính xác (%)", fontsize=8.9)
    ax2.set_title("Hiệu năng thực thi trên tập hồi quy (78 câu)", fontsize=10.1, fontweight="bold", color=NAVY, pad=8)
    ax2.legend(loc="upper right", fontsize=7.5, frameon=True)

    fig.suptitle("Tiến trình hội tụ và tác động thực nghiệm của ba thế hệ tinh chỉnh QLoRA", fontsize=10.8, fontweight="bold", color=NAVY, y=1.02)
    fig.savefig(OUT_DIR / "fig_qlora_training_progression.pdf")
    plt.close(fig)


def fig14_selective_answering_and_mutation() -> None:
    """Two-panel figure: B11 Zero-leakage Selective Answering Risk-Coverage & B5 Mutation Recall."""
    rq1 = _load_json(EXP_DIR / "rq1_baselines_and_selective_answering.json")["b11_selective_answering"]
    mut = _load_json(EXP_DIR / "ast_mutation_and_security_audit.json")["b5_mutation_and_fp"]["per_group"]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.2, 4.5), gridspec_kw={"width_ratios": [1.02, 1.15]})

    series = [
        ("val_3b_b5_improved", "Phát triển val (n=69, AURC=0,351)", TEAL, "o-"),
        ("holdout_3b_b5", "Giữ kín holdout (n=40, AURC=0,361)", NAVY, "s-"),
        ("test_3b_b5_plus_tbl_agree", "Hồi quy test + đồng thuận (n=66, AURC=0,536)", BLUE_MID, "^--"),
        ("test_3b_b5_single", "Hồi quy test đơn B5 (n=66, AURC=0,542)", AMBER, "d:"),
    ]
    for key, lbl, col, sty in series:
        if key not in rq1:
            continue
        pts = sorted(rq1[key]["curve"].values(), key=lambda p: p["coverage_pct"])
        xs = [p["coverage_pct"] for p in pts]
        ys = [p["strict_ex_pct"] for p in pts]
        ax1.plot(xs, ys, sty, color=col, lw=1.8, markersize=4.5, label=lbl)
    ax1.set_xlim(35, 103)
    ax1.set_ylim(30, 78)
    ax1.invert_xaxis()
    ax1.set_xlabel("Tỷ lệ câu hỏi trả lời tự động (Coverage, %)", fontsize=9.1)
    ax1.set_ylabel("Strict EX trên nhóm được trả lời (%)", fontsize=9.1)
    ax1.set_title("Trả lời có chọn lọc không rò rỉ (B11)", fontsize=10.0, fontweight="bold", color=NAVY)
    ax1.legend(loc="lower right", fontsize=7.0, frameon=True)

    labels = list(mut.keys())
    short_lbls = [k.replace(" (Month range)", " (Tháng)").replace(" (Year range)", " (Năm)").replace(" (Dimension & filter)", " (Nhóm/Lọc)").replace(" (FEFO expiry)", " (FEFO)").replace(" (Margin vs profit)", " (Lãi/Biên)").replace(" (Available qty)", " (Tồn KD)").replace(" (Quarter filter)", " (Quý)").replace(" (Expired direction)", " (Hết hạn)").replace(" (Net units col)", " (SL bán)").replace(" (Store name format)", " (Tên CH)").replace(" (Composite FK)", " (FK kép)").replace(" (Event-time join)", " (Ngày SK)").replace(" (CTE rank leak)", " (CTE Rank)").replace(" (DATE_TRUNC/EXTRACT)", " (Trunc)").replace("RelTrap 1 (Join key/entity)", "QH1 (Khóa nối)").replace("RelTrap 2 (Fan-out trap)", "QH2 (Fan-out*)").replace("RelTrap 3 (Ratio attrition)", "QH3 (Mẫu số)") for k in labels]
    vals = [mut[k]["exact_recall_pct"] for k in labels]
    colors = [TEAL if v >= 80 else (AMBER if v >= 40 else CRIMSON) for v in vals]
    y = np.arange(len(labels))
    ax2.barh(y, vals, color=colors, height=0.68)
    ax2.set_yticks(y, short_lbls, fontsize=7.3)
    ax2.invert_yaxis()
    ax2.set_xlim(0, 118)
    ax2.set_xlabel("Độ nhạy phát hiện đúng luật Exact Recall (%)", fontsize=9.0)
    ax2.set_title("Kiểm thử đột biến 89 SQL lỗi (B5: TB 75,3% exact)", fontsize=10.0, fontweight="bold", color=NAVY)
    for i, (k, v) in enumerate(zip(labels, vals)):
        ax2.text(v + 1.5, i, f"{mut[k]['caught_exact']}/{mut[k]['total']} ({v:.0f}%)", va="center", fontsize=6.7, color="#1E293B")

    fig.suptitle("Đánh giá trả lời có chọn lọc giảm sai im lặng (B11) và độ nhạy phát hiện luật ngữ nghĩa AST (B5)", fontsize=10.6, fontweight="bold", color=NAVY, y=1.02)
    fig.savefig(OUT_DIR / "fig_selective_answering_and_mutation.pdf")
    plt.close(fig)


def fig15_b2_loo_and_b9_robustness() -> None:
    """Two-panel figure: B2 Leave-One-Out on 3B B5 (test, n=66 SQL) & B9 Vietnamese Robustness."""
    rigor = _load_json(EXP_DIR / "b1_b2_b9_b10_rigor_results.json")
    fac3 = _load_json(EXP_DIR / "factorial_safety_ast_3b_7b_test.json")["3b"]["configs"]
    loo = rigor["b2_adjacent_and_loo"]["loo_3b_b5_test"]
    b5_ex = fac3["B5_full_semantic_and_sanity"]["sql_metrics"]["execution_accuracy_pct"]
    b5_val = fac3["B5_full_semantic_and_sanity"]["sql_metrics"]["valid_sql_rate_pct"]
    a4_ex = fac3["A4_safety_ast_explain_only"]["sql_metrics"]["execution_accuracy_pct"]
    a4_val = fac3["A4_safety_ast_explain_only"]["sql_metrics"]["valid_sql_rate_pct"]
    b4_ex = fac3["B4_safety_plus_ast_p1"]["sql_metrics"]["execution_accuracy_pct"]
    b4_val = fac3["B4_safety_plus_ast_p1"]["sql_metrics"]["valid_sql_rate_pct"]

    loo_rows = [
        ("B5 đầy đủ (Mốc đối chứng)", b5_ex, b5_val, 0.0, None, NAVY),
        ("Bỏ đồ thị FK (-FK)", loo["B5_minus_FK"]["summary"]["strict_ex_pct"], loo["B5_minus_FK"]["summary"]["valid_sql_rate_pct"], loo["B5_minus_FK"]["loo_minus_b5_strict_ex"]["diff_pp"], loo["B5_minus_FK"]["loo_minus_b5_strict_ex"]["mcnemar_p"], TEAL),
        ("Bỏ Từ điển 22 (-Glossary)", loo["B5_minus_Glossary"]["summary"]["strict_ex_pct"], loo["B5_minus_Glossary"]["summary"]["valid_sql_rate_pct"], loo["B5_minus_Glossary"]["loo_minus_b5_strict_ex"]["diff_pp"], loo["B5_minus_Glossary"]["loo_minus_b5_strict_ex"]["mcnemar_p"], BLUE_MID),
        ("Bỏ 14 luật AST (A4: EXPLAIN)", a4_ex, a4_val, round(a4_ex - b5_ex, 2), 1.0, BLUE_MID),
        ("Bỏ ValueLink (-ValLink)", loo["B5_minus_ValueLink"]["summary"]["strict_ex_pct"], loo["B5_minus_ValueLink"]["summary"]["valid_sql_rate_pct"], loo["B5_minus_ValueLink"]["loo_minus_b5_strict_ex"]["diff_pp"], loo["B5_minus_ValueLink"]["loo_minus_b5_strict_ex"]["mcnemar_p"], AMBER),
        ("Bỏ EXPLAIN + Luật (B4)", b4_ex, b4_val, round(b4_ex - b5_ex, 2), 0.5, AMBER),
        ("Bỏ Few-Shot 4 mẫu (-FewShot)", loo["B5_minus_FewShot"]["summary"]["strict_ex_pct"], loo["B5_minus_FewShot"]["summary"]["valid_sql_rate_pct"], loo["B5_minus_FewShot"]["loo_minus_b5_strict_ex"]["diff_pp"], loo["B5_minus_FewShot"]["loo_minus_b5_strict_ex"]["mcnemar_p"], CRIMSON),
    ]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.8, 4.55), gridspec_kw={"width_ratios": [1.14, 1.06]})
    fig.subplots_adjust(wspace=0.28, bottom=0.17)

    y1 = np.arange(len(loo_rows))
    ex_vals = [r[1] for r in loo_rows]
    cols1 = [r[5] for r in loo_rows]
    ax1.axvline(b5_ex, color=NAVY, linestyle="--", linewidth=1.1, alpha=0.65, zorder=1)
    ax1.barh(y1, ex_vals, height=0.58, color=cols1, alpha=0.92, zorder=2)
    ax1.set_yticks(y1, [r[0] for r in loo_rows], fontsize=8.0)
    ax1.invert_yaxis()
    ax1.set_xlim(0, 67)
    ax1.set_xlabel("Strict EX trên 66 câu SQL (tập hồi quy, %)", fontsize=8.8)
    ax1.set_title("Thí nghiệm loại từng thành phần Leave-One-Out (3B B5)", fontsize=9.8, fontweight="bold", color=NAVY, pad=8)
    for i, (_, exv, valv, dpp, pv, col) in enumerate(loo_rows):
        if pv is None:
            txt = f"{exv:.2f}% (Valid {valv:.1f}%)".replace(".", ",")
        else:
            star = "*" if pv < 0.05 else ""
            sign = "+" if dpp > 0 else ""
            txt = f"{exv:.2f}% ({sign}{dpp:.2f} đ%, p={pv:.3f}{star})".replace(".", ",")
        ax1.text(
            exv + 0.9, i, txt, va="center", fontsize=7.0, zorder=4,
            fontweight="bold" if (pv is not None and pv < 0.05) else "normal",
            color=CRIMSON if (pv is not None and pv < 0.05) else "#1E293B",
            bbox=dict(boxstyle="square,pad=0.10", fc="white", ec="none", alpha=0.88),
        )

    ret = rigor["b9_vietnamese_robustness"]["retrieval_120_variants"]
    e2e = rigor["b9_vietnamese_robustness"]["e2e_3b_b5_sub20x3"]
    vkeys = [
        ("canonical", "canonical_sub20", "Chuẩn\ntiếng Việt"),
        ("no_diacritics", "no_diacritics", "Không dấu\n(ASCII)"),
        ("slang_synonyms", "slang_synonyms", "Viết tắt /\nĐồng nghĩa"),
        ("mild_typos", "mild_typos", "Lỗi chính tả\nnhẹ"),
    ]
    rec_v = [ret[k]["table_recall_pct"] for k, _, _ in vkeys]
    cov_v = [ret[k]["full_coverage_pct"] for k, _, _ in vkeys]
    e2e_v = [e2e[ek]["strict_ex_pct"] for _, ek, _ in vkeys]

    x2 = np.arange(len(vkeys))
    w = 0.255
    b1 = ax2.bar(x2 - w, rec_v, width=w, color=NAVY, label="R4 Table Recall (n=40)")
    b2 = ax2.bar(x2, cov_v, width=w, color=TEAL, label="R4 Phủ đủ bảng (n=40)")
    b3 = ax2.bar(x2 + w, e2e_v, width=w, color=AMBER, label="3B B5 Strict EX (n=20)")
    for bars in (b1, b2, b3):
        for bar in bars:
            h = bar.get_height()
            ax2.text(bar.get_x() + bar.get_width() / 2, h + 1.4, f"{h:.1f}".replace(".", ","), ha="center", va="bottom", fontsize=6.7, fontweight="bold", color="#1E293B")
    ax2.set_xticks(x2, [lbl for _, _, lbl in vkeys], fontsize=8.0, fontweight="bold")
    ax2.set_ylim(0, 129)
    ax2.set_yticks([0, 20, 40, 60, 80, 100])
    ax2.set_ylabel("Tỷ lệ (%)", fontsize=8.8)
    ax2.set_title("Độ bền ngôn ngữ tiếng Việt trên holdout_unseen (B9)", fontsize=9.8, fontweight="bold", color=NAVY, pad=8)
    ax2.legend(loc="upper center", bbox_to_anchor=(0.5, -0.15), fontsize=7.3, frameon=True, ncol=3)
    ax2.text(
        0.50, 0.915,
        "R4 bất biến 100% khi bỏ dấu (98,75% / 97,50%);\nđộ tụt -15,0 đ% ở E2E xuất phát từ LLM 3B",
        transform=ax2.transAxes, ha="center", va="center", fontsize=7.3, color="#7C2D12",
        bbox=dict(boxstyle="round,pad=0.35", fc="#FFFBEB", ec="#F59E0B", lw=0.85),
    )

    fig.suptitle("Đóng góp từng thành phần Leave-One-Out (B2) và độ bền biến thể tiếng Việt (B9) trên 3B B5", fontsize=10.6, fontweight="bold", color=NAVY, y=0.99)
    fig.savefig(OUT_DIR / "fig_b2_loo_and_b9_robustness.pdf")
    plt.close(fig)


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    _configure_style()
    fig1_schema_governance()
    fig2_dataset_distribution()
    fig3_rag_ablation()
    fig4_model_scaling_b0_b6()
    fig5_val_3b_before_after()
    fig6_generalization_holdout_msvi()
    fig7_latency_accuracy_tradeoff()
    fig8_fk_graph_topology()
    fig9_test_category_heatmap()
    fig10_msvi_difficulty_length_heatmap()
    fig11_security_and_test_coverage()
    fig12_qlora_dataset_and_masking()
    fig13_qlora_training_progression()
    fig14_selective_answering_and_mutation()
    fig15_b2_loo_and_b9_robustness()
    pdfs = sorted(OUT_DIR.glob("fig_*.pdf"))
    for p in pdfs:
        print(f"Generated {p.relative_to(ROOT)} ({p.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
