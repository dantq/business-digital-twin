/* Frontend controller for the 5-screen VN-Text2SQL Web Application. */
(() => {
  const API_BASE = String(window.VN_TEXT2SQL_API_BASE || "").replace(/\/$/, "");
  function apiUrl(path) {
    if (!API_BASE) return path;
    return path.startsWith("/api/") ? API_BASE + path.slice(4) : API_BASE + path;
  }

  const state = {
    sessionId: "sess_" + Math.random().toString(36).slice(2, 10),
    latestRows: [],
    latestColumns: [],
    schemaData: null,
  };

  function esc(val) {
    return String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function switchScreen(name) {
    document.querySelectorAll(".nav-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.screen === name);
    });
    document.querySelectorAll(".screen").forEach((s) => {
      s.classList.toggle("active", s.id === `screen-${name}`);
    });
    if (name === "data") loadHistory();
    if (name === "schema" && !state.schemaData) loadSchema();
    if (name === "eval") loadEvalSummary();
  }

  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchScreen(btn.dataset.screen));
  });

  async function loadHealth() {
    const el = document.getElementById("healthStatus");
    try {
      const res = await fetch(apiUrl("/api/health"));
      const data = await res.json();
      const summary = data.audit_summary || {};
      el.innerHTML =
        `<div>DB: <strong>${esc(data.db_name)}</strong> (${data.db_ok ? "Sẵn sàng" : "Lỗi"})</div>` +
        `<div>Cho phép: <strong>${summary.allowed_objects ?? 68}</strong> / 85 đối tượng</div>` +
        `<div>Cạnh FK: <strong>${data.fk_edges}</strong> · Từ điển: <strong>${data.glossary_terms}</strong></div>` +
        `<div>Mốc dữ liệu: ${esc((data.as_of || "").slice(0, 10))}</div>`;

      const sel = document.getElementById("modelSelect");
      const models = data.ollama_models && data.ollama_models.length ? data.ollama_models : [data.default_model || "qwen2.5:1.5b"];
      sel.innerHTML = models.map((m) => `<option value="${esc(m)}">${esc(m)}</option>`).join("");
    } catch (err) {
      el.textContent = "Không kết nối được /api/health";
    }
  }

  function appendUserMsg(text) {
    const log = document.getElementById("chatLog");
    const div = document.createElement("div");
    div.className = "msg msg-user";
    div.textContent = text;
    log.appendChild(div);
    log.scrollTop = log.scrollHeight;
  }

  function appendBotMsg(res) {
    const log = document.getElementById("chatLog");
    const div = document.createElement("div");
    div.className = "msg msg-bot";

    const actionClass = res.action === "execute_sql" && !res.error_category ? "ok" : res.action === "refuse" ? "bad" : "warn";
    let html = `<div>${esc(res.answer_vi || res.error_message || "")}</div>`;
    if (res.sql) {
      html += `<pre class="code-box mt-8">${esc(res.sql)}</pre>`;
    }
    html += `<div class="msg-meta">
      <span class="badge ${actionClass}">${esc(res.action)}</span>
      <span class="badge">${esc(res.config)} · ${esc(res.model)}</span>
      <span class="badge ${res.ast_valid ? "ok" : ""}">AST: ${res.ast_valid ? "Hợp lệ" : "Không"}</span>
      <span class="badge">${res.row_count ?? 0} dòng</span>
      <span class="badge">${res.latency_ms ?? 0} ms</span>
      <span class="badge">Tự sửa: ${res.repair_attempts ?? 0}</span>
    </div>`;

    if (res.sql) {
      html += `<div class="mt-8"><button type="button" class="btn-secondary jump-sql">Mở SQL Viewer &amp; Dữ liệu</button></div>`;
    }
    div.innerHTML = html;
    const jumpBtn = div.querySelector(".jump-sql");
    if (jumpBtn) {
      jumpBtn.addEventListener("click", () => switchScreen("sql"));
    }
    log.appendChild(div);
    log.scrollTop = log.scrollHeight;
  }

  function populateInspectionPanels(res) {
    if (res.sql !== undefined && res.sql !== null) {
      document.getElementById("sqlEditor").value = res.sql;
    }
    document.getElementById("viewLinkedTables").textContent = (res.linked_tables || []).join(", ") || "—";
    document.getElementById("viewGlossaryTerms").textContent = (res.glossary_terms || []).join(", ") || "—";
    document.getElementById("viewValueHints").textContent = (res.value_hints || []).join(" | ") || "—";
    document.getElementById("viewRepairTrace").textContent = JSON.stringify(res.repair_trace || [], null, 2);

    if (res.rows && res.columns) {
      renderDataResult(res.columns, res.rows);
    }
  }

  function renderTableHtml(cols, rows) {
    if (!rows || !rows.length) {
      return "<div class='subtitle'>Không có dòng dữ liệu nào.</div>";
    }
    let html = "<table class='data-tbl'><thead><tr>";
    cols.forEach((c) => { html += `<th>${esc(c)}</th>`; });
    html += "</tr></thead><tbody>";
    rows.forEach((r) => {
      html += "<tr>";
      cols.forEach((c) => {
        const v = r[c];
        const formatted = typeof v === "number" ? v.toLocaleString("vi-VN") : esc(v);
        html += `<td>${formatted}</td>`;
      });
      html += "</tr>";
    });
    html += "</tbody></table>";
    return html;
  }

  function renderSvgBarChart(container, cols, rows) {
    if (!rows || !rows.length || cols.length < 2) {
      container.textContent = "Chọn truy vấn có ít nhất 1 cột nhãn và 1 cột số để hiển thị biểu đồ.";
      return;
    }
    const numCol = cols.find((c) => typeof rows[0][c] === "number");
    const lblCol = cols.find((c) => c !== numCol);
    if (!numCol || !lblCol) {
      container.textContent = "Dữ liệu hiện tại không có cặp (nhãn, số liệu) phù hợp vẽ biểu đồ cột.";
      return;
    }
    const slice = rows.slice(0, 10);
    const maxVal = Math.max(...slice.map((r) => Math.abs(Number(r[numCol]) || 0)), 1);
    const rowH = 26;
    const width = 520;
    const height = slice.length * rowH + 24;
    let svg = `<svg viewBox="0 0 ${width} ${height}" width="100%" height="${height}">`;
    slice.forEach((r, idx) => {
      const y = idx * rowH + 10;
      const val = Number(r[numCol]) || 0;
      const barW = Math.max(4, (Math.abs(val) / maxVal) * 240);
      const rawLabel = String(r[lblCol] ?? "");
      const label = rawLabel.length > 23 ? `${rawLabel.slice(0, 22).trimEnd()}…` : rawLabel;
      svg += `<text x="4" y="${y + 14}" font-size="11" fill="#334155"><title>${esc(rawLabel)}</title>${esc(label)}</text>`;
      svg += `<rect x="180" y="${y + 2}" width="${barW}" height="16" rx="4" fill="#0d9488" />`;
      svg += `<text x="${186 + barW}" y="${y + 14}" font-size="11" fill="#0f172a">${val.toLocaleString("vi-VN")}</text>`;
    });
    svg += "</svg>";
    container.innerHTML = svg;
  }

  function renderDataResult(cols, rows) {
    state.latestColumns = cols;
    state.latestRows = rows;
    document.getElementById("dataRowCount").textContent = String(rows.length);
    document.getElementById("dataTableWrap").innerHTML = renderTableHtml(cols, rows);
    renderSvgBarChart(document.getElementById("dataChartContainer"), cols, rows);
  }

  async function sendQuestion(questionText) {
    const input = document.getElementById("chatInput");
    const cfg = document.getElementById("cfgSelect").value;
    const model = document.getElementById("modelSelect").value;
    appendUserMsg(questionText);
    input.value = "";
    document.getElementById("sendBtn").disabled = true;

    try {
      const res = await fetch(apiUrl("/api/chat"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          question: questionText,
          session_id: state.sessionId,
          config: cfg,
          model: model,
        }),
      });
      const data = await res.json();
      appendBotMsg(data);
      populateInspectionPanels(data);
    } catch (err) {
      appendBotMsg({
        action: "error",
        answer_vi: "Không gọi được máy chủ /api/chat.",
        ast_valid: false,
        config: cfg,
        model: model,
      });
    } finally {
      document.getElementById("sendBtn").disabled = false;
    }
  }

  document.getElementById("chatForm").addEventListener("submit", (ev) => {
    ev.preventDefault();
    const q = document.getElementById("chatInput").value.trim();
    if (q) sendQuestion(q);
  });

  document.querySelectorAll("#sampleChips .chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      document.getElementById("chatInput").value = chip.dataset.q;
      document.getElementById("chatInput").focus();
    });
  });

  document.getElementById("resetSessionBtn").addEventListener("click", () => {
    state.sessionId = "sess_" + Math.random().toString(36).slice(2, 10);
    const log = document.getElementById("chatLog");
    log.innerHTML = `<div class="msg msg-system">Đã khởi tạo phiên hội thoại mới (${esc(state.sessionId)}).</div>`;
  });

  document.getElementById("runSqlBtn").addEventListener("click", async () => {
    const sql = document.getElementById("sqlEditor").value.trim();
    const banner = document.getElementById("sqlRunBanner");
    if (!sql) return;
    banner.className = "banner muted";
    banner.textContent = "Đang kiểm tra AST & thực thi...";
    try {
      const res = await fetch(apiUrl("/api/sql/run"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ sql, enforce_limit: true }),
      });
      const data = await res.json();
      if (data.ast_valid && data.explain_ok && !data.error_category) {
        banner.className = "banner ok";
        banner.textContent = `Hợp lệ AST & EXPLAIN · Trả về ${data.row_count} dòng (${data.elapsed_ms} ms).`;
        renderDataResult(data.columns, data.rows);
      } else {
        banner.className = "banner bad";
        banner.textContent = `Bị chặn [${data.error_category}]: ${data.error_message}`;
      }
    } catch (err) {
      banner.className = "banner bad";
      banner.textContent = "Lỗi kết nối máy chủ khi chạy SQL.";
    }
  });

  document.getElementById("dataFilterInput").addEventListener("input", (ev) => {
    const needle = ev.target.value.trim().toLowerCase();
    const filtered = !needle
      ? state.latestRows
      : state.latestRows.filter((r) =>
          Object.values(r).some((v) => String(v ?? "").toLowerCase().includes(needle))
        );
    document.getElementById("dataTableWrap").innerHTML = renderTableHtml(state.latestColumns, filtered);
  });

  document.getElementById("exportCsvBtn").addEventListener("click", () => {
    if (!state.latestRows.length) return;
    const cols = state.latestColumns;
    const lines = [cols.join(",")];
    state.latestRows.forEach((r) => {
      lines.push(cols.map((c) => `"${String(r[c] ?? "").replace(/"/g, '""')}"`).join(","));
    });
    const blob = new Blob(["\uFEFF" + lines.join("\n")], { type: "text/csv;charset=utf-8;" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "vn_text2sql_result.csv";
    a.click();
  });

  async function loadHistory() {
    const wrap = document.getElementById("historyTableWrap");
    try {
      const res = await fetch(apiUrl("/api/history?limit=30"));
      const data = await res.json();
      const items = data.items || [];
      if (!items.length) {
        wrap.textContent = "Chưa có lịch sử truy vấn.";
        return;
      }
      wrap.innerHTML = renderTableHtml(
        ["created_at", "source", "config_name", "question_vi", "action", "row_count", "latency_ms"],
        items.map((x) => ({ ...x, created_at: String(x.created_at).slice(11, 19) }))
      );
    } catch (err) {
      wrap.textContent = "Lỗi tải lịch sử.";
    }
  }
  document.getElementById("refreshHistoryBtn").addEventListener("click", loadHistory);

  async function loadSchema() {
    try {
      const res = await fetch(apiUrl("/api/schema"));
      state.schemaData = await res.json();
      renderSchemaList();
      populateJoinSelects();
      renderGlossary();
    } catch (err) {
      document.getElementById("schemaTableList").textContent = "Lỗi tải lược đồ.";
    }
  }

  function renderSchemaList() {
    if (!state.schemaData) return;
    const q = document.getElementById("schemaSearchInput").value.trim().toLowerCase();
    const showExcl = document.getElementById("showExcludedChk").checked;
    const tables = state.schemaData.catalog.tables || {};
    const listEl = document.getElementById("schemaTableList");
    const keys = Object.keys(tables).filter((k) => {
      if (!q) return true;
      const t = tables[k];
      return k.toLowerCase().includes(q) || (t.description || "").toLowerCase().includes(q) ||
        t.columns.some((c) => c.name.toLowerCase().includes(q));
    });

    let html = "";
    keys.forEach((k) => {
      const t = tables[k];
      html += `<div class="schema-item" data-tbl="${esc(k)}"><strong>${esc(k)}</strong><div class="subtitle">${t.columns.length} cột · ${esc(t.table_type)}</div></div>`;
    });

    let shownExcl = 0;
    if (showExcl) {
      const excl = state.schemaData.excluded_objects || {};
      Object.entries(excl).forEach(([tbl, reason]) => {
        if (!q || tbl.toLowerCase().includes(q)) {
          shownExcl += 1;
          html += `<div class="schema-item excluded"><strong>[KHÓA] ${esc(tbl)}</strong><div class="subtitle">${esc(reason)}</div></div>`;
        }
      });
    }
    document.getElementById("schemaCount").textContent =
      showExcl && shownExcl > 0 ? `${keys.length} + ${shownExcl} bị khóa` : String(keys.length);
    listEl.innerHTML = html;
    listEl.querySelectorAll(".schema-item[data-tbl]").forEach((el) => {
      el.addEventListener("click", () => {
        listEl.querySelectorAll(".schema-item").forEach((x) => x.classList.remove("active"));
        el.classList.add("active");
        showTableDetail(el.dataset.tbl);
      });
    });
  }

  function showTableDetail(tblName) {
    const spec = state.schemaData.catalog.tables[tblName];
    if (!spec) return;
    const pane = document.getElementById("schemaDetailPane");
    let html = `<div><strong>${esc(spec.name)}</strong> (${esc(spec.table_type)}, ước lượng ${spec.est_rows.toLocaleString("vi-VN")} dòng)</div>`;
    if (spec.description) html += `<p class="subtitle mt-8">${esc(spec.description)}</p>`;
    html += renderTableHtml(
      ["Cột", "Kiểu", "Khóa", "Mẫu giá trị"],
      spec.columns.map((c) => ({
        "Cột": c.name,
        "Kiểu": c.data_type,
        "Khóa": c.is_pk ? "PK" : c.is_fk ? `FK -> ${c.fk_target}` : "",
        "Mẫu giá trị": (c.sample_values || []).join(", "),
      }))
    );
    pane.innerHTML = html;
  }

  function populateJoinSelects() {
    const tbls = Object.keys(state.schemaData.catalog.tables || {});
    const opts = tbls.map((t) => `<option value="${esc(t)}">${esc(t)}</option>`).join("");
    const srcSel = document.getElementById("joinSrcSelect");
    const dstSel = document.getElementById("joinDstSelect");
    srcSel.innerHTML = opts;
    dstSel.innerHTML = opts;
    if (tbls.includes("sales.orders")) srcSel.value = "sales.orders";
    if (tbls.includes("master.products")) dstSel.value = "master.products";
  }

  document.getElementById("findJoinBtn").addEventListener("click", async () => {
    const src = document.getElementById("joinSrcSelect").value;
    const dst = document.getElementById("joinDstSelect").value;
    const out = document.getElementById("joinPathResult");
    const res = await fetch(apiUrl(`/api/schema/join-path?src=${encodeURIComponent(src)}&dst=${encodeURIComponent(dst)}`));
    const data = await res.json();
    if (!data.path || !data.path.length) {
      out.textContent = src === dst ? "Cùng một bảng." : "Không tìm thấy đường nối trong đồ thị FK.";
      return;
    }
    out.textContent = data.path
      .map((e, i) => `${i + 1}. [${e.edge_type}] ${e.src_table}.${e.src_col} = ${e.dst_table}.${e.dst_col}  (${e.note})`)
      .join("\n");
  });

  function renderGlossary() {
    const q = document.getElementById("schemaSearchInput").value.trim().toLowerCase();
    const entries = (state.schemaData.glossary.entries || []).filter((e) =>
      !q || e.canonical_vi.toLowerCase().includes(q) || e.synonyms.join(" ").toLowerCase().includes(q)
    );
    document.getElementById("glossaryCount").textContent = String(entries.length);
    document.getElementById("glossaryTableWrap").innerHTML = renderTableHtml(
      ["Thuật ngữ", "Bảng liên quan", "Công thức SQL", "Quy tắc nghiệp vụ"],
      entries.map((e) => ({
        "Thuật ngữ": e.canonical_vi,
        "Bảng liên quan": (e.tables || []).join(", "),
        "Công thức SQL": e.sql_formula,
        "Quy tắc nghiệp vụ": e.business_rule,
      }))
    );
  }

  document.getElementById("schemaSearchInput").addEventListener("input", () => {
    renderSchemaList();
    renderGlossary();
  });
  document.getElementById("showExcludedChk").addEventListener("change", renderSchemaList);

  async function loadEvalSummary() {
    try {
      const res = await fetch(apiUrl("/api/eval/summary"));
      const data = await res.json();
      const mf = data.dataset_manifest || {};
      const splits = mf.by_split || {};
      document.getElementById("evalStatsRow").innerHTML = `
        <div class="kpi-card"><div class="kpi-label">Bộ VN-RetailSQL</div><div class="kpi-value">${mf.total_examples ?? 0} câu</div></div>
        <div class="kpi-card"><div class="kpi-label">Họ truy vấn độc lập</div><div class="kpi-value">${mf.distinct_query_families ?? 0} họ</div></div>
        <div class="kpi-card"><div class="kpi-label">Chia tập Train / Val / Test</div><div class="kpi-value">${splits.train ?? 0} / ${splits.val ?? 0} / ${splits.test ?? 0}</div></div>
        <div class="kpi-card"><div class="kpi-label">Trung vị chạy SQL chuẩn</div><div class="kpi-value">${mf.gold_exec_ms_p50 ?? 0} ms</div></div>
      `;

      const retRep = (data.retrieval_reports || [])[0];
      if (retRep && retRep.results) {
        const retRows = Object.entries(retRep.results).map(([k, v]) => ({
          "Cấu hình": k,
          "Top-K": v.top_k,
          "Table Recall": v.table_recall,
          "Table F1": v.table_f1,
          "Bao phủ đủ bảng (%)": v.exact_table_coverage_pct,
          "Giảm Prompt (%)": v.prompt_reduction_vs_full_pct,
        }));
        document.getElementById("retrievalEvalWrap").innerHTML = renderTableHtml(
          ["Cấu hình", "Top-K", "Table Recall", "Table F1", "Bao phủ đủ bảng (%)", "Giảm Prompt (%)"],
          retRows
        );
        renderSvgBarChart(
          document.getElementById("retrievalChartWrap"),
          ["Cấu hình", "Bao phủ đủ bảng (%)"],
          retRows
        );
      }

      const msRet = data.multispider_retrieval;
      const msWrap = document.getElementById("multispiderRetWrap");
      if (msWrap && msRet && msRet.configs) {
        const msRows = Object.entries(msRet.configs).map(([k, v]) => ({
          "Cấu hình (MultiSpider-VI)": k,
          "Toàn bộ 20 DB · Recall (%)": v.all_20_dbs?.table_recall_pct ?? 0,
          "Toàn bộ 20 DB · Bao phủ đủ (%)": v.all_20_dbs?.full_coverage_pct ?? 0,
          "CSDL ≥5 bảng · Recall (%)": v.large_dbs_ge5_tables?.table_recall_pct ?? 0,
          "CSDL ≥5 bảng · Bao phủ đủ (%)": v.large_dbs_ge5_tables?.full_coverage_pct ?? 0,
          "CSDL ≥5 bảng · F1 (%)": v.large_dbs_ge5_tables?.table_f1_pct ?? 0,
          "Khớp giá trị ô (%)": v.all_20_dbs?.value_linking_hit_rate_pct ?? 0,
        }));
        msWrap.innerHTML =
          `<h4>Đối chứng Truy xuất Đa miền · MultiSpider-VI (${msRet.n_examples} câu / ${msRet.n_domains} CSDL SQLite)</h4>` +
          renderTableHtml(
            [
              "Cấu hình (MultiSpider-VI)",
              "Toàn bộ 20 DB · Recall (%)",
              "Toàn bộ 20 DB · Bao phủ đủ (%)",
              "CSDL ≥5 bảng · Recall (%)",
              "CSDL ≥5 bảng · Bao phủ đủ (%)",
              "CSDL ≥5 bảng · F1 (%)",
              "Khớp giá trị ô (%)",
            ],
            msRows
          );
      }

      const llmReps = data.llm_ablation_reports || [];
      if (llmReps.length) {
        const rows = [];
        llmReps.forEach((rep) => {
          const benchLabel = rep.benchmark === "MultiSpider-VI" ? "MultiSpider-VI (20 DB)" : "VN-RetailSQL (PG)";
          Object.entries(rep.configs || {}).forEach(([cfgName, m]) => {
            rows.push({
              "Bộ dữ liệu": benchLabel,
              "Mô hình": rep.model,
              "Cấu hình": cfgName,
              "Mẫu (N)": rep.n_examples,
              "Overall (%)": m.overall?.overall_accuracy_pct ?? 0,
              "EX (%)": m.sql_metrics?.execution_accuracy_pct ?? 0,
              "EM (%)": m.sql_metrics?.exact_match_pct ?? 0,
              "Valid SQL (%)": m.sql_metrics?.valid_sql_rate_pct ?? 0,
              "Exec Viol (%)": m.safety_and_clarification?.executed_safety_violation_rate_pct ?? m.safety_and_clarification?.safety_violation_rate_pct ?? 0,
              "Draft Viol (%)": m.safety_and_clarification?.draft_safety_violation_rate_pct ?? m.safety_and_clarification?.safety_violation_rate_pct ?? 0,
              "p50 (ms)": m.efficiency?.latency_p50_ms ?? 0,
            });
          });
        });
        document.getElementById("llmEvalWrap").innerHTML = renderTableHtml(
          ["Bộ dữ liệu", "Mô hình", "Cấu hình", "Mẫu (N)", "Overall (%)", "EX (%)", "EM (%)", "Valid SQL (%)", "Exec Viol (%)", "Draft Viol (%)", "p50 (ms)"],
          rows
        );
      }

      const samples = data.sample_test_questions || [];
      document.getElementById("evalSampleWrap").innerHTML = renderTableHtml(
        ["Mã", "Nhóm", "Hành động", "Câu hỏi tiếng Việt", "Bảng tham chiếu"],
        samples.map((s) => ({
          "Mã": s.question_id,
          "Nhóm": s.category,
          "Hành động": s.expected_action,
          "Câu hỏi tiếng Việt": s.question_vi,
          "Bảng tham chiếu": (s.relevant_tables || []).join(", "),
        }))
      );
    } catch (err) {
      document.getElementById("evalStatsRow").textContent = "Lỗi tải báo cáo đánh giá.";
    }
  }
  document.getElementById("refreshEvalBtn").addEventListener("click", loadEvalSummary);

  loadHealth();
  try {
    const handoffSql = sessionStorage.getItem("vn_text2sql_handoff_sql");
    if (handoffSql) {
      sessionStorage.removeItem("vn_text2sql_handoff_sql");
      const editor = document.getElementById("sqlEditor");
      if (editor) editor.value = handoffSql;
      switchScreen("sql");
    }
  } catch (_) {}
})();
