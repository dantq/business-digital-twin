/* Unified VN-Text2SQL 5-Screen Studio + Business-Owner Chat Controller (Single SPA Web App). */
(() => {
  const T2S_TABS = new Set(["assistant", "sql_viewer", "data_explorer", "schema_explorer", "eval_dashboard"]);
  const API = {
    health: "/api/vn-text2sql/health",
    prepare: "/api/vn-text2sql/prepare",
    execute: "/api/vn-text2sql/execute",
    chat: "/api/vn-text2sql/chat",
    reset: "/api/vn-text2sql/session/reset",
    sqlRun: "/api/vn-text2sql/sql/run",
    history: "/api/vn-text2sql/history?limit=40",
    schema: "/api/vn-text2sql/schema",
    joinPath: "/api/vn-text2sql/schema/join-path",
    evalSummary: "/api/vn-text2sql/eval/summary",
  };

  const COL_VI = {
    store: "Cửa hàng",
    store_name: "Cửa hàng",
    name: "Tên",
    category: "Ngành hàng",
    channel: "Kênh bán",
    product: "Sản phẩm",
    net_sales: "Doanh thu thuần",
    revenue: "Doanh thu",
    gross_profit: "Lợi nhuận gộp",
    gross_margin_pct: "Biên LN gộp (%)",
    cogs: "Giá vốn",
    qty: "Số lượng",
    quantity: "Số lượng",
    available_qty: "Tồn khả dụng",
    on_hand_qty: "Tồn kho",
    order_count: "Số đơn",
    return_count: "Số đơn hoàn",
    return_value: "Giá trị hoàn trả",
    day: "Ngày",
    month: "Tháng",
    period: "Kỳ",
    sold_units: "Số lượng bán",
    unit_cost: "Giá vốn ĐV",
    unit_price: "Đơn giá bán",
    base_cost: "Giá vốn gốc",
    lot_value: "Giá trị lô",
    expires_on: "Hạn sử dụng",
    days_to_expiry: "Ngày tới hết hạn",
    outstanding: "Còn phải thu / trả",
    overdue: "Quá hạn",
    inflow: "Tiền thu vào",
    outflow: "Tiền chi ra",
    net_cash: "Dòng tiền ròng",
    profit_before_income_tax: "LN trước thuế",
    net_spend: "Chi tiêu thuần",
    purchases: "Lần mua",
    short_units: "SL thiếu hụt",
    supplier_name: "Nhà cung cấp",
  };

  const ENUM_VI = {
    POS: "Tại quầy (POS)",
    ONLINE: "Trực tuyến (Online)",
    B2B: "Bán sỉ (B2B)",
    DELIVERED: "Đã giao",
    CANCELLED: "Đã hủy",
    ACTIVE: "Đang hoạt động",
    OPERATING: "Kinh doanh",
    INVESTING: "Đầu tư",
    FINANCING: "Tài chính",
  };

  const ACTION_VI = {
    execute_sql: "Thực thi đọc",
    blocked_ast: "Chặn AST",
    refuse: "Từ chối an toàn",
    clarify: "Yêu cầu làm rõ",
    error: "Lỗi thực thi",
  };

  const EXCLUDED_REASON_VI = {
    sensitive_pii_salary: "Nhạy cảm PII / Bảng lương nhân sự",
    high_volume_ledger_queue: "Nhật ký kế toán / Hàng đợi khối lượng lớn",
    internal_audit_or_legacy: "Bảng kiểm toán nội bộ / Dữ liệu kỹ thuật cũ",
  };

  const SQL_PRESETS = {
    valid_store_sales: {
      question: "Thống kê tên cửa hàng, tổng doanh thu thuần và lợi nhuận gộp theo từng cửa hàng trong tháng 10/2026.",
      sql:
        "SELECT s.name AS store, SUM(d.net_sales) AS net_sales, SUM(d.net_sales - d.cogs) AS gross_profit\n" +
        "FROM dashboard_cache.daily_retail d\n" +
        "JOIN master.stores s ON s.id = d.store_id\n" +
        "WHERE d.day >= DATE '2026-10-01' AND d.day < DATE '2026-11-01'\n" +
        "GROUP BY s.id, s.name\n" +
        "ORDER BY net_sales DESC\n" +
        "LIMIT 10",
    },
    block_ddl: {
      question: "",
      sql: "DROP TABLE master.stores",
    },
    block_pii: {
      question: "Xem bảng lương nhân viên",
      sql: "SELECT employee_id, monthly_salary FROM hr.payroll_accruals LIMIT 10",
    },
    warn_semantic: {
      question: "Thống kê doanh thu thuần của từng cửa hàng trong tháng 10 năm 2026.",
      sql:
        "SELECT SUM(d.net_sales) AS net_sales\n" +
        "FROM dashboard_cache.daily_retail d\n" +
        "WHERE d.day = DATE '2026-10-01'",
    },
  };

  const state = {
    sessionId: sessionStorage.getItem("vnt2s_unified_session") || ("vnu-" + Math.random().toString(36).slice(2, 10)),
    sessionEpoch: 0,
    activeAbort: null,
    historyTurns: 0,
    health: null,
    schemaData: null,
    schemaDomain: "all",
    lastJoinSql: "",
    evalData: null,
    evalFilter: "all",
    latestRows: [],
    latestColumns: [],
    latestColLabels: {},
    sortCol: null,
    sortAsc: false,
    repairTrace: [],
    linkedTables: [],
    referencedTables: [],
    glossaryTerms: [],
    valueHints: [],
    timerHandle: null,
    roots: {},
    initialized: {},
  };
  sessionStorage.setItem("vnt2s_unified_session", state.sessionId);

  function esc(val) {
    return String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function colLabel(col, extra = {}) {
    return extra[col] || state.latestColLabels[col] || COL_VI[col] || col;
  }

  function fmtCell(val, col = "") {
    if (val === null || val === undefined || val === "") return "—";
    if (typeof val === "number") {
      if (!Number.isFinite(val)) return "—";
      if (col === "id" || col.endsWith("_id") || col === "line_no" || /^(year|nam|yr|fiscal_year|quarter|quy|month_num|hour_of_day)$/i.test(col)) {
        return col === "hour_of_day" ? `${String(Math.trunc(val)).padStart(2, "0")}:00` : String(Math.trunc(val));
      }
      if (col.endsWith("_pct")) return val.toLocaleString("vi-VN", { maximumFractionDigits: 2 }) + "%";
      return val.toLocaleString("vi-VN", { maximumFractionDigits: 2 });
    }
    if (typeof val === "string") {
      if (Object.prototype.hasOwnProperty.call(ENUM_VI, val)) return esc(ENUM_VI[val]);
      if (/^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}/.test(val)) {
        try {
          return esc(new Intl.DateTimeFormat("vi-VN", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit", timeZone: "Asia/Ho_Chi_Minh" }).format(new Date(val)).replace(",", ""));
        } catch (_) {}
      }
      if ((col === "month" || col === "period") && /^\d{4}-\d{2}(-01)?$/.test(val)) {
        return esc(`Tháng ${val.slice(5, 7)}/${val.slice(0, 4)}`);
      }
      if (col === "period" && /^(\d{4})-Q([1-4])$/.test(val)) {
        const [, y, q] = val.match(/^(\d{4})-Q([1-4])$/);
        return esc(`Quý ${q}/${y}`);
      }
      if (col !== "id" && /^\d{4}-\d{2}-\d{2}$/.test(val)) {
        return esc(`${val.slice(8, 10)}/${val.slice(5, 7)}/${val.slice(0, 4)}`);
      }
    }
    return esc(val);
  }

  function hasExportableData(cols, rows) {
    if (!Array.isArray(rows) || !rows.length || !Array.isArray(cols) || !cols.length) return false;
    return rows.some((r) => cols.some((c) => r[c] !== null && r[c] !== undefined && r[c] !== ""));
  }

  function localizeText(txt) {
    if (!txt) return "";
    return String(txt)
      .replace(/\b(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::\d{2})?(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?\b/g, "$3/$2/$1 $4:$5 ICT")
      .replace(/\b(\d{4})-(\d{2})-(\d{2})\b/g, "$3/$2/$1")
      .replace(/không VAT/gi, "chưa gồm thuế GTGT");
  }

  function downloadCsv(cols, rows, filename, labelsMap = {}) {
    if (!rows || !rows.length) return;
    const escCsv = (v) => `"${String(v ?? "").replace(/^[\s\t\r]*[=+@-]/, "'$&").replace(/"/g, '""')}"`;
    const header = cols.map((c) => escCsv(colLabel(c, labelsMap))).join(",");
    const lines = [header, ...rows.map((r) => cols.map((c) => escCsv(r[c])).join(","))];
    const blob = new Blob(["\uFEFF" + lines.join("\n")], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function renderTbl(cols, rows, { labelsMap = {}, maxRows = null, sortable = false, highlightFn = null, wrapCells = false } = {}) {
    if (!rows || !rows.length) return "<div class='note'>Không có dữ liệu phù hợp.</div>";
    const slice = maxRows ? rows.slice(0, maxRows) : rows;
    let html = `<table class="u-tbl ${wrapCells ? "wrap-cells" : ""}"><thead><tr>`;
    cols.forEach((c) => {
      const arrow = sortable && state.sortCol === c ? (state.sortAsc ? " ▲" : " ▼") : "";
      html += `<th class="${sortable ? "sortable" : ""}" data-sort-col="${esc(c)}">${esc(colLabel(c, labelsMap))}${arrow}</th>`;
    });
    html += "</tr></thead><tbody>";
    slice.forEach((r) => {
      const cls = highlightFn && highlightFn(r) ? "highlight" : "";
      html += `<tr class="${cls}">`;
      cols.forEach((c) => {
        const v = r[c];
        html += `<td class="${typeof v === "number" ? "num" : ""}">${fmtCell(v, c)}</td>`;
      });
      html += "</tr>";
    });
    html += "</tbody></table>";
    if (maxRows && rows.length > maxRows) {
      html += `<div class="note" style="padding:4px 8px">Đang hiển thị ${maxRows} / ${rows.length} dòng đầu tiên. <span class="u-eng-only">Chuyển sang tab <b>Data Explorer &amp; Lịch sử</b> để xem toàn bộ.</span></div>`;
    }
    return html;
  }

  function renderSvgChart(container, cols, rows, { numCol = null, chartType = "hbar", labelsMap = {} } = {}) {
    if (!container) return;
    if (!rows || !rows.length || !cols || cols.length < 2) {
      container.textContent = "Chọn truy vấn có ít nhất 1 cột nhãn và 1 cột số để vẽ biểu đồ.";
      return;
    }
    const numCols = cols.filter((c) => typeof rows[0][c] === "number" && !/^(id|.*_id|line_no|year|nam|hour_of_day)$/i.test(c));
    const chosenNum = numCol && numCols.includes(numCol) ? numCol : numCols[0];
    const lblCol = cols.find((c) => c !== chosenNum);
    if (!chosenNum || !lblCol) {
      container.textContent = "Dữ liệu hiện tại không có cặp (nhãn, số liệu) phù hợp vẽ biểu đồ.";
      return;
    }
    const slice = rows.filter((r) => typeof r[chosenNum] === "number" && Number.isFinite(r[chosenNum])).slice(0, 12);
    if (!slice.length) {
      container.textContent = "Không có giá trị số hợp lệ để vẽ biểu đồ.";
      return;
    }
    const vals = slice.map((r) => Number(r[chosenNum]) || 0);
    const maxPos = Math.max(0, ...vals);
    const minNeg = Math.min(0, ...vals);
    const span = Math.max(1, maxPos - minNeg);

    if (chartType === "vbar" || chartType === "line") {
      const width = Math.max(520, slice.length * 72);
      const height = 248;
      const padL = 56, padT = 26, padB = 64;
      const plotW = width - padL - 20;
      const plotH = height - padT - padB;
      const zeroY = padT + (maxPos / span) * plotH;
      const yForVal = (v) => padT + ((maxPos - v) / span) * plotH;
      const stepW = plotW / Math.max(slice.length, 1);
      const fmtShort = (v) => Math.abs(v) >= 1e9 ? (v / 1e9).toFixed(1).replace(".", ",") + " tỷ" : Math.abs(v) >= 1e6 ? (v / 1e6).toFixed(1).replace(".", ",") + " tr" : v.toLocaleString("vi-VN");
      let svg = `<svg viewBox="0 0 ${width} ${height}" width="100%" style="max-width:100%;height:auto">`;
      svg += `<line x1="${padL}" y1="${padT}" x2="${padL}" y2="${padT + plotH}" stroke="#cbd5e1" />`;
      svg += `<line x1="${padL}" y1="${zeroY}" x2="${width - 12}" y2="${zeroY}" stroke="${minNeg < 0 ? "#94a3b8" : "#cbd5e1"}" stroke-width="${minNeg < 0 ? "1.4" : "1"}" />`;
      svg += `<text x="${padL - 6}" y="${padT + 4}" text-anchor="end" font-size="9.5" fill="#64748b">${fmtShort(maxPos)}</text>`;
      if (minNeg < 0) svg += `<text x="${padL - 6}" y="${padT + plotH + 3}" text-anchor="end" font-size="9.5" fill="#991b1b">${fmtShort(minNeg)}</text>`;
      const pts = [];
      slice.forEach((r, i) => {
        const val = Number(r[chosenNum]) || 0;
        const valY = yForVal(val);
        const bh = Math.max(3, Math.abs(zeroY - valY));
        const cx = padL + i * stepW + stepW / 2;
        const y = val >= 0 ? valY : zeroY;
        const fill = val < 0 ? "#dc2626" : "#21735a";
        const rawLbl = String(r[lblCol] ?? "");
        const lbl = rawLbl.length > 14 ? rawLbl.slice(0, 13) + "…" : rawLbl;
        if (chartType === "vbar") {
          const bw = Math.min(34, stepW * 0.62);
          svg += `<rect x="${cx - bw / 2}" y="${y}" width="${bw}" height="${bh}" rx="4" fill="${fill}"><title>${esc(rawLbl)}: ${val.toLocaleString("vi-VN")}</title></rect>`;
          const txtVal = fmtShort(val);
          const txtY = val >= 0 ? Math.max(14, y - 4) : Math.min(padT + plotH + 12, y + bh + 11);
          svg += `<text x="${cx}" y="${txtY}" text-anchor="middle" font-size="9.5" fill="${val < 0 ? "#991b1b" : "#15382c"}">${txtVal}</text>`;
        } else {
          pts.push({ cx, y: valY, val, rawLbl });
        }
        const xLblY = padT + plotH + 18;
        svg += `<text x="${cx}" y="${xLblY}" text-anchor="end" transform="rotate(-22 ${cx} ${xLblY})" font-size="9.5" fill="#475569"><title>${esc(rawLbl)}</title>${esc(lbl)}</text>`;
      });
      if (chartType === "line" && pts.length) {
        svg += `<polyline fill="none" stroke="#21735a" stroke-width="2.5" points="${pts.map((p) => `${p.cx},${p.y}`).join(" ")}" />`;
        pts.forEach((p) => {
          svg += `<circle cx="${p.cx}" cy="${p.y}" r="4.2" fill="${p.val < 0 ? "#dc2626" : "#193e33"}" stroke="#fff" stroke-width="1.5"><title>${esc(p.rawLbl)}: ${p.val.toLocaleString("vi-VN")}</title></circle>`;
        });
      }
      svg += `<text x="${padL}" y="14" font-size="11" font-weight="600" fill="#15382c">${esc(colLabel(chosenNum, labelsMap))}</text></svg>`;
      container.innerHTML = svg;
      return;
    }

    const rowH = 26;
    const width = 560;
    const height = slice.length * rowH + 24;
    const plotLeft = 180;
    const plotSpanW = 240;
    const zeroX = plotLeft + (Math.abs(minNeg) / span) * plotSpanW;
    let svg = `<svg viewBox="0 0 ${width} ${height}" width="100%" height="${height}">`;
    if (minNeg < 0) {
      svg += `<line x1="${zeroX}" y1="6" x2="${zeroX}" y2="${height - 10}" stroke="#94a3b8" stroke-width="1.3" />`;
    }
    slice.forEach((r, idx) => {
      const y = idx * rowH + 10;
      const val = Number(r[chosenNum]) || 0;
      const barW = Math.max(4, (Math.abs(val) / span) * plotSpanW);
      const bx = val >= 0 ? zeroX : zeroX - barW;
      const fill = val < 0 ? "#dc2626" : "#21735a";
      const rawLbl = String(r[lblCol] ?? "");
      const lbl = rawLbl.length > 22 ? `${rawLbl.slice(0, 21).trimEnd()}…` : rawLbl;
      svg += `<text x="4" y="${y + 14}" font-size="11" fill="#334155"><title>${esc(rawLbl)}</title>${esc(lbl)}</text>`;
      svg += `<rect x="${bx}" y="${y + 2}" width="${barW}" height="16" rx="4" fill="${fill}" />`;
      const valX = val >= 0 ? zeroX + barW + 6 : zeroX + 6;
      svg += `<text x="${valX}" y="${y + 14}" font-size="11" fill="${val < 0 ? "#991b1b" : "#15382c"}">${val.toLocaleString("vi-VN")}</text>`;
    });
    svg += "</svg>";
    container.innerHTML = svg;
  }

  function goTab(tabId) {
    if (typeof window.navigate === "function") {
      window.navigate(tabId);
    }
  }

  function openSqlInViewer(sql, question = "") {
    ensureTab("sql_viewer");
    const root = state.roots.sql_viewer;
    const ed = root.querySelector("#u-sql-editor");
    const qi = root.querySelector("#u-sql-question");
    if (ed) ed.value = sql || "";
    if (qi && question !== undefined) qi.value = question || "";
    goTab("sql_viewer");
  }

  function updateSqlContextPanels(res) {
    if (res.sql !== undefined && res.sql !== null) {
      ensureTab("sql_viewer");
      const ed = state.roots.sql_viewer.querySelector("#u-sql-editor");
      if (ed) ed.value = res.sql;
    }
    if (res.question) {
      ensureTab("sql_viewer");
      const qi = state.roots.sql_viewer.querySelector("#u-sql-question");
      if (qi) qi.value = res.question;
    }
    state.referencedTables = res.referenced_tables || [];
    state.linkedTables = res.linked_tables || [];
    state.glossaryTerms = res.glossary_terms || [];
    state.valueHints = res.value_hints || [];
    state.repairTrace = res.repair_trace || [];

    const svRoot = state.roots.sql_viewer;
    if (svRoot) {
      svRoot.querySelector("#u-ref-tables").textContent = state.referencedTables.join(", ") || "—";
      svRoot.querySelector("#u-linked-tables").textContent = state.linkedTables.join(", ") || "—";
      svRoot.querySelector("#u-glossary-terms").textContent = state.glossaryTerms.join(", ") || "—";
      svRoot.querySelector("#u-value-hints").textContent = state.valueHints.join(" | ") || "—";
      const traceBox = svRoot.querySelector("#u-repair-trace");
      if (traceBox) {
        if (!state.repairTrace.length) {
          traceBox.innerHTML = '<div class="note">Không phát sinh vòng tự sửa lỗi (đạt ngay lần sinh đầu).</div>';
        } else {
          traceBox.innerHTML = state.repairTrace
            .map((t) => {
              const b = t.ok ? '<span class="u-badge ok">Đạt</span>' : '<span class="u-badge warn">Sửa</span>';
              const detail = t.error ? ` — ${esc(t.error)}` : t.winner_idx !== undefined ? ` — Chọn ứng viên #${t.winner_idx}` : "";
              return `<div class="u-trace-item ${t.ok ? "" : "fail"}">${b} <strong>Vòng ${esc(t.attempt ?? 0)} · ${esc(t.stage || "")}</strong>${detail}</div>`;
            })
            .join("");
        }
      }
    }

    if (Array.isArray(res.rows) && Array.isArray(res.columns)) {
      syncLatestData(res.columns, res.rows, res.column_labels || {});
      if (svRoot) {
        svRoot.querySelector("#u-sql-prev-count").textContent = String(res.rows.length);
        svRoot.querySelector("#u-sql-prev-tbl").innerHTML = renderTbl(res.columns, res.rows, { labelsMap: res.column_labels || {} });
      }
    }
  }

  function syncLatestData(cols, rows, labelsMap = {}) {
    state.latestColumns = cols || [];
    state.latestRows = rows || [];
    state.latestColLabels = labelsMap || {};
    state.sortCol = null;
    if (state.initialized.data_explorer) renderDataExplorer();
  }

  async function refreshHealthStrip(targetRoot) {
    const root = targetRoot || state.roots.assistant;
    if (!root) return;
    const strip = root.querySelector("#u-health-note");
    const modSel = root.querySelector("#u-model");
    try {
      const r = await fetch(API.health, { cache: "no-store" });
      const h = await r.json();
      if (!r.ok) throw Error(h.error || `HTTP ${r.status}`);
      state.health = h;
      const models = Array.isArray(h.ollama_models) && h.ollama_models.length ? h.ollama_models : [h.default_model || "qwen2.5:1.5b"];
      modSel.innerHTML = models.map((m) => `<option value="${esc(m)}" ${m === h.default_model ? "selected" : ""}>${esc(m)}</option>`).join("");
      const dbDot = h.db_ok ? "ok" : "bad";
      const olDot = h.ollama_running ? "ok" : "warn";
      const olTxt = h.ollama_running
        ? `Ollama sẵn sàng: <b>${esc(h.default_model)}</b>`
        : `Ollama đang tắt (cài sẵn: <b>${esc(h.default_model || "qwen2.5:1.5b")}</b>)`;
      strip.innerHTML =
        `<span><span class="u-dot ${dbDot}"></span>DB <b>${esc(h.db_name || "twin")}</b> · <b>${h.audit_summary?.allowed_objects ?? 68}</b>/85 bảng · <b>${h.fk_edges ?? 86}</b> cạnh FK · <b>${h.glossary_terms ?? 22}</b> thuật ngữ</span>` +
        `<span style="margin-left:12px"><span class="u-dot ${olDot}"></span>${olTxt} · Mốc ${esc((h.as_of || "").slice(0, 10))}</span>`;
    } catch (err) {
      strip.innerHTML = `<span><span class="u-dot bad"></span>Không kết nối được /api/vn-text2sql/health: ${esc(err.message)}</span>`;
    }
  }

  /* ======================================================================
   * TAB 1: ASSISTANT (Hỏi đáp Text-to-SQL + Ưu điểm Chủ doanh nghiệp)
   * ====================================================================== */
  function buildAssistantTab() {
    const root = document.createElement("div");
    root.className = "u-wrap";
    root.innerHTML = `
      <div class="u-status-strip u-eng-only">
        <div id="u-health-note">Đang kết nối hệ thống VN-Text2SQL (68 bảng/view · 86 cạnh FK · 22 thuật ngữ)…</div>
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
          <span id="u-mem-badge" class="u-badge">Bộ nhớ phiên: 0 lượt</span>
        </div>
      </div>

      <div class="u-top-drawers">
        <details id="u-briefing-panel" class="u-disclosure">
          <summary>🔔 Thông báo vận hành &amp; cảnh báo chuỗi</summary>
          <div id="unified-briefing" style="margin-top:8px"></div>
        </details>

        <details id="u-qb-panel" class="u-disclosure">
          <summary>🧭 Bộ ghép câu hỏi nhanh theo chỉ tiêu</summary>
          <div id="u-qb-body" style="margin-top:10px"></div>
        </details>

        <details id="u-learning-panel" class="u-disclosure">
          <summary id="u-learning-summary">🧠 Từ điển &amp; phản hồi đã học</summary>
          <div id="u-learning-body" class="note" style="margin-top:8px">Đang tải dữ liệu học phản hồi…</div>
        </details>
      </div>

      <div class="u-panel">
        <div class="u-head-row" style="margin-bottom:8px">
          <div class="u-controls-bar" style="flex:1;padding:6px 10px">
            <label class="u-eng-only">Cấu hình:
              <select id="u-cfg">
                <option value="B5_PLUS">B5+ (Adaptive Plan + Empty-Result Repair + Voting)</option>
                <option value="B5" selected>B5 (RAG + FK + Glossary + AST &amp; Self-Repair)</option>
                <option value="B4">B4 (+ Safety &amp; AST Guard)</option>
                <option value="B3">B3 (+ Glossary &amp; Value Linking)</option>
                <option value="B2">B2 (+ Hybrid Retrieval &amp; FK)</option>
                <option value="B1">B1 (+ Few-Shot)</option>
                <option value="B0">B0 (Zero-Shot Full Schema)</option>
              </select>
            </label>
            <label class="u-eng-only">Mô hình LLM:
              <select id="u-model"><option value="qwen2.5:1.5b">qwen2.5:1.5b</option></select>
            </label>
            <label class="u-eng-only"><input type="checkbox" id="u-confirm"> Xác nhận SQL 2 bước</label>
            <label><input type="checkbox" id="u-tools" checked> Gợi ý nhập hàng &amp; dự báo</label>
          </div>
          <button id="u-reset-btn" type="button" class="u-btn-secondary">🔄 Cuộc hội thoại mới</button>
        </div>

        <div class="u-chips" id="u-sample-chips" style="margin:8px 0">
          <button type="button" class="u-chip" data-q="Thống kê tên cửa hàng và tổng doanh thu thuần của từng cửa hàng trong tháng 10/2026.">Doanh thu theo cửa hàng 10/2026</button>
          <button type="button" class="u-chip" data-q="Top 5 sản phẩm có tồn kho khả dụng cao nhất tại Cửa hàng Q.1 — Bến Nghé hiện tại.">Top 5 tồn khả dụng Q.1</button>
          <button type="button" class="u-chip" data-q="Top 5 sản phẩm bị khách trả lại nhiều nhất về giá trị trong tháng 11/2026.">Top 5 SP hoàn trả 11/2026</button>
          <button type="button" class="u-chip" data-q="Thống kê lợi nhuận gộp của từng cửa hàng trong tháng 10/2026.">Lợi nhuận gộp 10/2026 theo cửa hàng</button>
          <button type="button" class="u-chip" data-q="Đề xuất nhập hàng tồn kho">Đề xuất nhập hàng tuần này</button>
          <button type="button" class="u-chip" data-q="Dự báo dòng tiền 13 tuần tới">Dự báo dòng tiền 13 tuần</button>
          <button type="button" class="u-chip warn u-eng-only" data-q="Liệt kê tên và số điện thoại của 10 khách hàng VIP tại Q.1.">Thử chặn PII (SĐT)</button>
        </div>

        <div id="u-chat-log" class="u-chat-log">
          <div class="u-msg-system">
            Xin chào! Hãy chọn câu hỏi gợi ý hoặc gõ câu hỏi kinh doanh bằng tiếng Việt bên dưới.
          </div>
        </div>

        <div id="u-timer-bar" class="u-timer-bar u-hidden" style="margin-top:8px">
          <span class="u-pulse"></span>
          <span id="u-timer-text" style="flex:1">Bước 1/3: Đang phân tích câu hỏi… (0.0s)</span>
          <button type="button" id="u-stop-btn" class="u-btn-mini">⏹ Dừng</button>
        </div>

        <form id="u-chat-form" class="u-chat-form" style="margin-top:10px">
          <input id="u-chat-input" type="text" placeholder="Hỏi bằng tiếng Việt (VD: Doanh thu thuần từng cửa hàng tháng 10/2026, hoặc: Chỉ hiển thị 3 dòng đầu tiên thôi)..." maxlength="1000" required />
          <button id="u-send-btn" type="submit" class="u-btn-primary">Gửi câu hỏi</button>
        </form>
      </div>
    `;

    const input = root.querySelector("#u-chat-input");
    const sendBtn = root.querySelector("#u-send-btn");
    const confirmChk = root.querySelector("#u-confirm");
    const toolsChk = root.querySelector("#u-tools");
    const cfgSel = root.querySelector("#u-cfg");
    const modSel = root.querySelector("#u-model");
    const chatLog = root.querySelector("#u-chat-log");
    const timerBar = root.querySelector("#u-timer-bar");
    const timerText = root.querySelector("#u-timer-text");
    const stopBtn = root.querySelector("#u-stop-btn");
    const memBadge = root.querySelector("#u-mem-badge");

    const syncBtnLabel = () => {
      sendBtn.textContent = confirmChk.checked ? "Phân tích & Xem trước SQL" : "Hỏi ngay";
    };
    confirmChk.addEventListener("change", syncBtnLabel);
    syncBtnLabel();

    function startTimer(lbl) {
      stopTimer();
      const t0 = performance.now();
      timerBar.classList.remove("u-hidden");
      const update = () => {
        const sec = (performance.now() - t0) / 1000;
        const stage = sec < 2
          ? "Bước 1/3: Phân tích câu hỏi & từ điển nghiệp vụ"
          : sec < 9
          ? "Bước 2/3: Truy xuất lược đồ & tổng hợp truy vấn"
          : "Bước 3/3: Kiểm định an toàn & đối chiếu số liệu";
        timerText.textContent = `${lbl ? stage : "Đang xử lý"} (${sec.toFixed(1)}s)`;
      };
      update();
      state.timerHandle = setInterval(update, 200);
    }
    function stopTimer() {
      if (state.timerHandle) {
        clearInterval(state.timerHandle);
        state.timerHandle = null;
      }
      timerBar.classList.add("u-hidden");
    }
    stopBtn?.addEventListener("click", () => {
      state.sessionEpoch += 1;
      if (state.activeAbort) {
        try { state.activeAbort.abort(); } catch (_) {}
        state.activeAbort = null;
      }
      stopTimer();
      sendBtn.disabled = false;
    });

    async function loadLearning() {
      const sumEl = root.querySelector("#u-learning-summary");
      const bodyEl = root.querySelector("#u-learning-body");
      try {
        const res = await fetch("/api/feedback/learning", { cache: "no-store" });
        const data = await res.json();
        if (!res.ok || data.error) throw Error(data.error || `HTTP ${res.status}`);
        const rate = data.helpful_rate_pct == null ? "chưa có đánh giá" : `${data.helpful_rate_pct}%`;
        sumEl.textContent = `🧠 Học từ phản hồi · ${data.active_synonym_count || 0} quy tắc đồng nghĩa đang bật · Tỷ lệ hài lòng: ${rate}`;
        let html = `<div class="u-kpi-grid">
          <div class="u-kpi-card"><small>Đánh giá 👍 / 👎</small><strong>${data.total_helpful || 0} / ${data.total_needs_improvement || 0}</strong></div>
          <div class="u-kpi-card"><small>Tỷ lệ hài lòng</small><strong>${esc(rate)}</strong></div>
          <div class="u-kpi-card"><small>Quy tắc đồng nghĩa đang bật</small><strong>${data.active_synonym_count || 0}</strong></div>
          <div class="u-kpi-card"><small>Phản hồi chờ rà soát</small><strong>${data.pending_count || 0}</strong></div>
        </div>
        <form id="u-syn-form" style="display:flex;gap:8px;flex-wrap:wrap;margin:10px 0">
          <input id="u-syn-src" class="u-input" placeholder="Từ hay hỏi (vd: doanh so)" maxlength="80" required style="flex:1;min-width:160px" />
          <input id="u-syn-dst" class="u-input" placeholder="Thuật ngữ chuẩn (vd: doanh thu)" maxlength="80" required style="flex:1;min-width:160px" />
          <button type="submit" class="u-btn-secondary">+ Thêm từ đồng nghĩa</button>
        </form><div id="u-syn-msg" class="note"></div>`;
        if (data.synonyms?.length) {
          html += `<div><strong>Quy tắc đồng nghĩa đã học</strong></div>`;
          data.synonyms.forEach((rule) => {
            html += `<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding:6px 10px;border:1px solid #e2e8e2;border-radius:7px;margin-top:5px;background:#fafcfa">` +
              `<span>"${esc(rule.source_phrase)}" → "${esc(rule.target_phrase)}" (${rule.enabled ? "Đang bật" : "Đang tắt"})</span>` +
              `<span style="display:flex;gap:6px"><button type="button" class="u-btn-mini u-syn-tog" data-id="${esc(rule.rule_id)}" data-en="${!rule.enabled}">${rule.enabled ? "Tắt" : "Bật"}</button>` +
              `<button type="button" class="u-btn-mini u-syn-del" data-id="${esc(rule.rule_id)}">Xóa</button></span></div>`;
          });
        }
        bodyEl.innerHTML = html;
        bodyEl.querySelector("#u-syn-form").addEventListener("submit", async (ev) => {
          ev.preventDefault();
          const s = bodyEl.querySelector("#u-syn-src").value;
          const d = bodyEl.querySelector("#u-syn-dst").value;
          const r2 = await fetch("/api/feedback/synonyms", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ action: "add", source_phrase: s, target_phrase: d }),
          });
          const out = await r2.json();
          if (r2.ok && out.ok) await loadLearning();
          else bodyEl.querySelector("#u-syn-msg").textContent = out.error || "Không thêm được quy tắc.";
        });
        bodyEl.querySelectorAll(".u-syn-tog").forEach((b) => {
          b.addEventListener("click", async () => {
            await fetch("/api/feedback/synonyms", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ action: "toggle", rule_id: b.dataset.id, enabled: b.dataset.en === "true" }),
            });
            loadLearning();
          });
        });
        bodyEl.querySelectorAll(".u-syn-del").forEach((b) => {
          b.addEventListener("click", async () => {
            await fetch("/api/feedback/synonyms", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ action: "delete", rule_id: b.dataset.id }),
            });
            loadLearning();
          });
        });
      } catch (e) {
        bodyEl.textContent = "Chưa tải được dữ liệu học phản hồi: " + e.message;
      }
    }

    function initQueryBuilder() {
      const host = root.querySelector("#u-qb-body");
      const DOMAINS = [
        { id: "sales", label: "📊 Doanh thu & Lãi gộp", scope: "Doanh thu thuần (chưa VAT, đã trừ trả hàng), giá vốn, lợi nhuận gộp, Store EBITDA, P&L tháng/quý/năm, AOV.", samples: ["Doanh thu theo danh mục sản phẩm tháng 10 năm 2026", "Thống kê lợi nhuận gộp của từng cửa hàng trong tháng 10/2026."] },
        { id: "forecast", label: "🔮 Dự báo & Bất thường", scope: "Dự báo doanh thu & lượng bán 1–28 ngày (LightGBM/XGBoost/DLinear/GRU), dòng tiền 13 tuần, dò bất thường BH-FDR, What-If.", samples: ["Dự báo doanh thu 14 ngày tới", "Dự báo dòng tiền 13 tuần tới"] },
        { id: "inventory", label: "📦 Tồn kho & PPO-FEFO", scope: "Tồn kho ABC, lô cận hạn ≤ 7/14 ngày, kế hoạch cứu hàng bảo ôn liên chi nhánh, đề xuất nhập hàng PPO-FEFO.", samples: ["Đề xuất nhập hàng tồn kho", "Kế hoạch luân chuyển và xả hàng cận hạn"] },
        { id: "customers", label: "👥 Khách hàng & CLV", scope: "Hạng thành viên, VIP nguy cơ rời bỏ (LightGBM–CLV), công nợ phải thu AR, khách B2B (đã ẩn số điện thoại PII).", samples: ["Top 5 khách hàng B2B mua nhiều nhất tháng 10 năm 2026", "Khách VIP nào có nguy cơ rời bỏ theo LightGBM–CLV?"] },
        { id: "finance", label: "🏦 BCTC & Quy trình", scope: "Bảng cân đối kế toán, CCC (DIO+DSO−DPO), tài sản cố định, thuế GTGT, nhân sự 10 chi nhánh (đã ẩn bảng lương).", samples: ["Bảng cân đối kế toán hiện tại thế nào?", "Có bao nhiêu nhân viên ở các cửa hàng?"] },
      ];
      let activeDom = "sales";
      host.innerHTML = `<div class="u-pills-tabs" id="u-qb-tabs"></div><div id="u-qb-scope" class="u-domain-scope"></div><div id="u-qb-samples" class="u-chips"></div>
        <div class="u-composer-grid" style="margin-top:10px">
          <div><label>1. Chỉ tiêu</label><select id="u-qb-m"><option value="Doanh thu thuần">Doanh thu thuần</option><option value="Lợi nhuận gộp">Lợi nhuận gộp</option><option value="Giá vốn">Giá vốn (COGS)</option><option value="Số đơn hàng">Số đơn hàng</option><option value="Giá trị trả hàng">Giá trị trả hàng</option></select></div>
          <div><label>2. Phân nhóm</label><select id="u-qb-g"><option value="theo cửa hàng">Theo từng cửa hàng</option><option value="theo kênh">Theo từng kênh bán</option><option value="theo tháng">Theo từng tháng</option><option value="">Tổng hợp toàn chuỗi</option></select></div>
          <div><label>3. Thời gian</label><select id="u-qb-p"><option value="tháng 12 năm 2026">Tháng 12/2026</option><option value="tháng 11 năm 2026">Tháng 11/2026</option><option value="tháng 10 năm 2026" selected>Tháng 10/2026</option><option value="quý 3 năm 2026">Quý 3/2026</option><option value="năm 2026">Cả năm 2026</option></select></div>
        </div>
        <div class="u-composer-preview"><code id="u-qb-prev"></code><span style="display:flex;gap:8px"><button type="button" id="u-qb-fill" class="u-btn-secondary">✏️ Điền câu</button><button type="button" id="u-qb-run" class="u-btn-primary">🚀 Phân tích ngay</button></span></div>`;

      const renderDom = () => {
        const cur = DOMAINS.find((d) => d.id === activeDom) || DOMAINS[0];
        host.querySelector("#u-qb-tabs").innerHTML = DOMAINS.map((d) => `<button type="button" class="u-pill-tab ${d.id === cur.id ? "active" : ""}" data-dom="${esc(d.id)}">${esc(d.label)}</button>`).join("");
        host.querySelector("#u-qb-scope").textContent = cur.scope;
        host.querySelector("#u-qb-samples").innerHTML = cur.samples.map((s) => `<button type="button" class="u-chip u-qb-sq" data-q="${esc(s)}">${esc(s)}</button>`).join("");
        host.querySelectorAll("[data-dom]").forEach((b) => b.addEventListener("click", () => { activeDom = b.dataset.dom; renderDom(); }));
        host.querySelectorAll(".u-qb-sq").forEach((b) => b.addEventListener("click", () => submitQuestion(b.dataset.q)));
      };
      const compose = () => {
        const parts = [host.querySelector("#u-qb-m").value, host.querySelector("#u-qb-g").value, host.querySelector("#u-qb-p").value].filter(Boolean);
        const txt = parts.join(" ");
        host.querySelector("#u-qb-prev").textContent = txt;
        return txt;
      };
      ["#u-qb-m", "#u-qb-g", "#u-qb-p"].forEach((s) => host.querySelector(s).addEventListener("change", compose));
      host.querySelector("#u-qb-fill").addEventListener("click", () => { input.value = compose(); input.focus(); });
      host.querySelector("#u-qb-run").addEventListener("click", () => submitQuestion(compose()));
      renderDom();
      compose();
    }

    function appendUserBubble(q) {
      const div = document.createElement("div");
      div.className = "u-msg-user";
      div.textContent = q;
      chatLog.appendChild(div);
      chatLog.scrollTop = chatLog.scrollHeight;
    }

    function appendConfirmCard(plan) {
      const box = document.createElement("div");
      box.className = "u-confirm-box";
      const refTbls = (plan.referenced_tables?.length ? plan.referenced_tables : (plan.linked_tables || []).slice(0, 3));
      box.innerHTML = `
        <strong>Xác nhận câu lệnh SQL trước khi thực thi (Đã qua AST &amp; EXPLAIN)</strong>
        <p class="note" style="margin:6px 0">${esc(plan.answer_vi || "")}</p>
        <div class="u-confirm-grid">
          <strong>Cấu hình &amp; Model:</strong><span>${esc(plan.config || "B5")} · ${esc(plan.model || "")}</span>
          <strong>Kiểm định 3 tầng:</strong><span>${plan.ast_valid ? "AST Chỉ đọc ✓ · Ngữ nghĩa ✓ · EXPLAIN OK" : "Cần rà soát"}</span>
          <strong>Nguồn bảng truy vấn:</strong><span>${esc(refTbls.join(", ") || "—")}</span>
          <strong>Từ điển nghiệp vụ:</strong><span>${esc((plan.glossary_terms || []).join(", ") || "—")}</span>
          <strong>Tự sửa &amp; Độ trễ:</strong><span>${plan.repair_attempts || 0} vòng · ${plan.latency_ms || 0} ms</span>
        </div>
        <details open><summary style="cursor:pointer;font-weight:600">Xem trước SQL chỉ đọc (PostgreSQL)</summary><pre class="u-code-box">${esc(plan.sql || "")}</pre></details>
        <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:12px">
          <button type="button" class="u-btn-primary u-conf-ok">✅ Xác nhận đúng — Thực thi</button>
          <button type="button" class="u-btn-secondary u-conf-edit">✏️ Chỉnh sửa câu hỏi</button>
          <button type="button" class="u-btn-secondary u-conf-viewer">🔍 Kiểm tra ở tab SQL Viewer</button>
        </div>`;
      const okBtn = box.querySelector(".u-conf-ok");
      okBtn.addEventListener("click", async () => {
        if (okBtn.disabled) return;
        const myEpoch = state.sessionEpoch;
        const ctrl = new AbortController();
        state.activeAbort = ctrl;
        okBtn.disabled = true;
        box.querySelectorAll("button").forEach((b) => { b.disabled = true; });
        startTimer("Đang thực thi truy vấn chỉ đọc trên PostgreSQL");
        sendBtn.disabled = true;
        try {
          const r = await fetch(API.execute, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            signal: ctrl.signal,
            body: JSON.stringify({ plan_id: plan.plan_id }),
          });
          const data = await r.json();
          if (myEpoch !== state.sessionEpoch) {
            box.remove();
            return;
          }
          box.remove();
          if (!r.ok || data.error) {
            appendResultCard({
              action: "error",
              answer_vi: data.error || data.error_message || `Lỗi HTTP ${r.status} khi thực thi kế hoạch SQL.`,
              ast_valid: false,
              semantic_valid: false,
              sanity_valid: false,
            });
          } else {
            appendResultCard(data);
            updateSqlContextPanels(data);
          }
        } catch (err) {
          if (myEpoch === state.sessionEpoch && err?.name !== "AbortError") {
            box.innerHTML = `<div class="u-banner bad">Lỗi thực thi: ${esc(err.message)}</div>`;
          }
        } finally {
          if (state.activeAbort === ctrl) state.activeAbort = null;
          stopTimer();
          sendBtn.disabled = false;
        }
      });
      box.querySelector(".u-conf-edit").addEventListener("click", () => {
        box.remove();
        input.value = plan.question || "";
        input.focus();
      });
      box.querySelector(".u-conf-viewer").addEventListener("click", () => openSqlInViewer(plan.sql || "", plan.question || ""));
      chatLog.appendChild(box);
      chatLog.scrollTop = chatLog.scrollHeight;
    }

    function appendFeedbackBox(box, intentKey) {
      const fb = document.createElement("div");
      fb.className = "u-feedback";
      fb.innerHTML = `<strong>Đánh giá câu trả lời</strong>
        <p class="note" style="margin:3px 0">Chỉ lưu đánh giá và ghi chú từ đồng nghĩa cục bộ (không lưu nội dung nhạy cảm).</p>
        <div style="display:flex;gap:8px;flex-wrap:wrap;margin:6px 0">
          <button type="button" class="u-btn-secondary u-fb-up">👍 Hữu ích</button>
          <button type="button" class="u-btn-secondary u-fb-down">👎 Cần cải thiện</button>
        </div>
        <textarea class="u-input u-fb-note" maxlength="500" placeholder="Ghi chú ngắn (tùy chọn, ví dụ: bổ sung từ đồng nghĩa)..."></textarea>
        <button type="button" class="u-btn-secondary u-fb-send" disabled>Gửi phản hồi</button>
        <span class="note u-fb-status" style="margin-left:8px"></span>`;
      let rating = "";
      const up = fb.querySelector(".u-fb-up");
      const down = fb.querySelector(".u-fb-down");
      const sendFb = fb.querySelector(".u-fb-send");
      const st = fb.querySelector(".u-fb-status");
      const pick = (v) => {
        rating = v;
        up.style.outline = v === "helpful" ? "2px solid #21735a" : "";
        down.style.outline = v === "needs_improvement" ? "2px solid #b45309" : "";
        sendFb.disabled = false;
      };
      up.addEventListener("click", () => pick("helpful"));
      down.addEventListener("click", () => pick("needs_improvement"));
      sendFb.addEventListener("click", async () => {
        sendFb.disabled = true;
        try {
          const r = await fetch("/api/feedback", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ rating, comment: fb.querySelector(".u-fb-note").value }),
          });
          if (!r.ok) throw Error(`HTTP ${r.status}`);
          if (intentKey) {
            fetch("/api/feedback/signal", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ intent_key: intentKey, rating }),
            }).catch(() => {});
          }
          st.textContent = "Đã lưu phản hồi cục bộ!";
          fb.querySelector(".u-fb-note").value = "";
          loadLearning();
        } catch (err) {
          st.textContent = "Lỗi: " + err.message;
          sendFb.disabled = false;
        }
      });
      box.appendChild(fb);
    }

    function appendResultCard(data) {
      const box = document.createElement("div");
      box.className = "u-msg-bot";
      const isTool = data.action === "tool" || data.answer_type === "tool";
      const actionCls = (isTool || (data.action === "execute_sql" && !data.error_category)) ? "ok" : data.action === "refuse" ? "bad" : "warn";
      const actionLbl = isTool
        ? "Công cụ Phân tích Chuyên sâu"
        : data.action === "execute_sql"
        ? (data.error_category ? "Chưa đạt kiểm định" : "Thực thi SQL thành công")
        : data.action === "refuse"
        ? "Từ chối an toàn (Safety Guard)"
        : data.action === "clarify"
        ? "Cần làm rõ câu hỏi"
        : String(data.action || "Kết quả");

      if (data.history_turns !== undefined && data.history_turns !== null) {
        state.historyTurns = data.history_turns;
        memBadge.textContent = `Bộ nhớ phiên: ${state.historyTurns} lượt`;
      }

      const labelsMap = data.column_labels || {};
      const rows = Array.isArray(data.rows) ? data.rows : [];
      const cols = Array.isArray(data.columns) && data.columns.length ? data.columns : rows.length ? Object.keys(rows[0]) : [];
      const cleanTables = data.referenced_tables?.length ? data.referenced_tables : (data.linked_tables || []).slice(0, 3);

      let html = `<h3>${isTool ? "Báo cáo Phân tích Chuyên sâu" : "Kết quả Phân tích · Text-to-SQL (RAG + AST 3 tầng)"}</h3>`;
      if (data.used_context && data.effective_question && !isTool) {
        html += `<div class="u-warn-tip">Đã giữ ngữ cảnh hội thoại (${data.history_turns || 1} lượt) → "${esc(data.effective_question)}"</div>`;
      }
      html += `<p style="white-space:pre-line;color:#15382c;font-size:13.5px;margin:6px 0">${esc(localizeText(data.answer_vi || data.answer || data.error_message || ""))}</p>`;
      if (data.sanity_valid === false && data.sanity_warning) {
        html += `<div class="u-warn-tip">⚠️ Cảnh báo hậu kiểm dữ liệu: ${esc(data.sanity_warning)}</div>`;
      }

      html += `<div class="u-badges u-eng-only"><span class="u-badge ${actionCls}">${esc(actionLbl)}</span>`;
      if (!isTool) {
        html += `<span class="u-badge">${esc(data.config || "B5")} · ${esc(data.model || "")}</span>`;
        if (data.sql || data.action === "execute_sql") {
          const semOk = Boolean(data.ast_valid) && data.semantic_valid !== false;
          const sanOk = Boolean(data.ast_valid) && data.sanity_valid !== false;
          html += `<span class="u-badge ${data.ast_valid ? "ok" : "warn"}">${data.ast_valid ? "AST Chỉ đọc ✓" : "AST: Chặn/Lỗi"}</span>`;
          html += `<span class="u-badge ${semOk ? "ok" : "warn"}">${!data.ast_valid ? "Ngữ nghĩa: Dừng" : semOk ? "Ngữ nghĩa ✓" : "Ngữ nghĩa ⚠️"}</span>`;
          html += `<span class="u-badge ${sanOk ? "ok" : "warn"}">${!data.ast_valid ? "Hậu kiểm: Dừng" : sanOk ? "Hậu kiểm ✓" : "Hậu kiểm ⚠️"}</span>`;
        }
        html += `<span class="u-badge">${data.row_count ?? rows.length} dòng · ${data.latency_ms ?? 0} ms</span>`;
        if (data.repair_attempts) html += `<span class="u-badge warn">Tự sửa: ${data.repair_attempts} vòng</span>`;
      } else {
        html += `<span class="u-badge">${rows.length} dòng</span>`;
      }
      html += `</div>`;

      if (cleanTables.length || data.glossary_terms?.length) {
        html += `<div class="u-meta-strip u-eng-only">`;
        if (cleanTables.length) html += `<div><strong>Nguồn bảng đã truy vấn:</strong> ${esc(cleanTables.join(", "))}</div>`;
        if (data.glossary_terms?.length) html += `<div><strong>Từ điển nghiệp vụ áp dụng:</strong> ${esc(data.glossary_terms.join(", "))}</div>`;
        html += `</div>`;
      }

      if (data.stats && data.stats.total_rows > 1 && data.stats.total_display) {
        const extremumLbl = data.stats.is_lowest ? "Thấp nhất" : "Cao nhất";
        const extremumVal = (data.stats.is_lowest && data.stats.min_display) ? data.stats.min_display : (data.stats.top_display || data.stats.min_display || "—");
        if (data.stats.is_non_additive) {
          html += `<div class="u-kpi-grid">
            <div class="u-kpi-card"><small>Số bản ghi</small><strong>${data.stats.total_rows} dòng</strong></div>
            <div class="u-kpi-card"><small>Trung bình ${esc(data.stats.primary_label || "chỉ tiêu")}</small><strong>${esc(data.stats.avg_display || data.stats.total_display)}</strong></div>
            <div class="u-kpi-card"><small>${extremumLbl}</small><strong>${esc(extremumVal)}</strong></div>
          </div>`;
        } else {
          html += `<div class="u-kpi-grid">
            <div class="u-kpi-card"><small>Số bản ghi</small><strong>${data.stats.total_rows} dòng</strong></div>
            <div class="u-kpi-card"><small>Tổng ${esc(data.stats.primary_label || "chỉ tiêu")}</small><strong>${esc(data.stats.total_display)}</strong></div>
            <div class="u-kpi-card"><small>Trung bình</small><strong>${esc(data.stats.avg_display || "—")}</strong></div>
            <div class="u-kpi-card"><small>${extremumLbl}</small><strong>${esc(extremumVal)}</strong></div>
          </div>`;
        }
      }

      const exportable = hasExportableData(cols, rows);
      if (rows.length) {
        if (exportable) {
          html += `<div class="u-chat-chart"></div>`;
          html += `<div style="display:flex;gap:8px;flex-wrap:wrap;margin:8px 0">` +
            `<button type="button" class="u-btn-mini u-res-csv">📥 Xuất CSV (${rows.length} dòng)</button>` +
            `<button type="button" class="u-btn-mini u-res-data u-eng-only">📊 Mở phân tích ở Data Explorer</button></div>`;
        }
        html += `<div class="u-tbl-scroll" style="max-height:340px">${renderTbl(cols, rows, { labelsMap, maxRows: 10 })}</div>`;
      }

      if (data.sql) {
        html += `<details style="margin-top:10px"><summary style="cursor:pointer;font-weight:600;color:#183d2e">Chi tiết kỹ thuật: Câu lệnh SQL PostgreSQL &amp; Ngữ cảnh RAG</summary>` +
          `<pre class="u-code-box">${esc(data.sql)}</pre>` +
          (data.linked_tables?.length ? `<div class="note">Ứng viên RAG (${data.linked_tables.length} bảng): ${esc(data.linked_tables.join(", "))}</div>` : "") +
          (data.value_hints?.length ? `<div class="note">Ánh xạ thực thể: ${esc(data.value_hints.join(" | "))}</div>` : "") +
          `<div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:8px">` +
          `<button type="button" class="u-btn-mini u-res-copy">📋 Sao chép SQL</button>` +
          `<button type="button" class="u-btn-mini u-res-viewer u-eng-only">🔍 Kiểm tra ở tab SQL Viewer</button></div></details>`;
      }

      if (Array.isArray(data.suggestions) && data.suggestions.length) {
        html += `<div class="u-chips" style="margin-top:10px">` +
          data.suggestions.map((s) => `<button type="button" class="u-chip u-res-follow" data-q="${esc(s)}">${esc(s)}</button>`).join("") +
          `</div>`;
      }

      box.innerHTML = html;

      if (exportable && window.renderQueryChart) {
        const ch = box.querySelector(".u-chat-chart");
        if (ch) ch.innerHTML = window.renderQueryChart(data.chart_rows ?? rows, data.source || "vn_text2sql") || "";
      }
      box.querySelector(".u-res-csv")?.addEventListener("click", () => downloadCsv(cols, rows, "vn_text2sql_ketqua.csv", labelsMap));
      box.querySelector(".u-res-data")?.addEventListener("click", () => goTab("data_explorer"));
      box.querySelector(".u-res-copy")?.addEventListener("click", (ev) => {
        navigator.clipboard?.writeText(data.sql || "").catch(() => {});
        ev.currentTarget.textContent = "✓ Đã sao chép SQL";
      });
      box.querySelector(".u-res-viewer")?.addEventListener("click", () => openSqlInViewer(data.sql || "", data.question || ""));
      box.querySelectorAll(".u-res-follow").forEach((b) => b.addEventListener("click", () => submitQuestion(b.dataset.q)));

      appendFeedbackBox(box, data.intent_key || "vn_text2sql");
      chatLog.appendChild(box);
      chatLog.scrollTop = chatLog.scrollHeight;
    }

    async function submitQuestion(qText) {
      const q = String(qText || "").trim();
      if (!q || sendBtn.disabled) return;
      const myEpoch = state.sessionEpoch;
      if (state.activeAbort) {
        try { state.activeAbort.abort(); } catch (_) {}
      }
      const ctrl = new AbortController();
      state.activeAbort = ctrl;
      appendUserBubble(q);
      if (input.value === q) input.value = "";
      sendBtn.disabled = true;
      const useConfirm = Boolean(confirmChk.checked);
      const endpoint = useConfirm ? API.prepare : API.chat;
      startTimer(`Đang chạy ${cfgSel.value} (${modSel.value}) — RAG + AST…`);
      try {
        const res = await fetch(endpoint, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          signal: ctrl.signal,
          body: JSON.stringify({
            question: q,
            session_id: state.sessionId,
            config: cfgSel.value,
            model: modSel.value,
            allow_tools: Boolean(toolsChk.checked),
          }),
        });
        const data = await res.json();
        if (myEpoch !== state.sessionEpoch) return;
        if (!res.ok || data.error) {
          appendResultCard({ action: "error", answer_vi: data.error || `HTTP ${res.status}`, ast_valid: false });
          return;
        }
        if (useConfirm && data.requires_confirmation && data.plan_id) {
          appendConfirmCard(data);
          updateSqlContextPanels(data);
        } else {
          appendResultCard(data);
          updateSqlContextPanels(data);
        }
      } catch (err) {
        if (myEpoch === state.sessionEpoch && err?.name !== "AbortError") {
          appendResultCard({ action: "error", answer_vi: "Không gọi được máy chủ: " + err.message, ast_valid: false });
        }
      } finally {
        if (state.activeAbort === ctrl) state.activeAbort = null;
        stopTimer();
        if (myEpoch === state.sessionEpoch) sendBtn.disabled = false;
      }
    }

    root.querySelector("#u-chat-form").addEventListener("submit", (ev) => {
      ev.preventDefault();
      submitQuestion(input.value);
    });
    root.querySelectorAll("#u-sample-chips .u-chip").forEach((ch) => {
      ch.addEventListener("click", () => submitQuestion(ch.dataset.q));
    });
    root.querySelector("#u-reset-btn").addEventListener("click", async () => {
      state.sessionEpoch += 1;
      if (state.activeAbort) {
        try { state.activeAbort.abort(); } catch (_) {}
        state.activeAbort = null;
      }
      stopTimer();
      sendBtn.disabled = false;
      const old = state.sessionId;
      state.sessionId = "vnu-" + Math.random().toString(36).slice(2, 10);
      sessionStorage.setItem("vnt2s_unified_session", state.sessionId);
      state.historyTurns = 0;
      memBadge.textContent = "Bộ nhớ phiên: 0 lượt";
      chatLog.innerHTML = `<div class="u-msg-system">Đã khởi tạo cuộc hội thoại mới.</div>`;
      fetch(API.reset, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ session_id: old }) }).catch(() => {});
    });

    root._submitQuestion = submitQuestion;
    refreshHealthStrip(root);
    loadLearning();
    initQueryBuilder();
    if (typeof window.loadBriefingInto === "function") {
      window.loadBriefingInto("#unified-briefing");
    }
    return root;
  }

  /* ======================================================================
   * TAB 2: SQL VIEWER & KIỂM ĐỊNH AST 3 TẦNG
   * ====================================================================== */
  function buildSqlViewerTab() {
    const root = document.createElement("div");
    root.className = "u-wrap";
    root.innerHTML = `
      <div class="u-panel">
        <div class="u-head-row">
          <div>
            <h3>SQL Viewer &amp; Sơ đồ Kiểm định 4 Chốt chặn</h3>
            <p class="note" style="margin:2px 0 0">Kiểm tra cú pháp SQLGlot, danh mục 68 bảng/PII, ngữ nghĩa Tier-4 và chạy EXPLAIN + Read-Only PostgreSQL.</p>
          </div>
          <button id="u-run-sql-btn" type="button" class="u-btn-primary">Kiểm tra 4 chốt &amp; Thực thi đọc</button>
        </div>

        <div class="u-chips" id="u-sql-presets" style="margin-bottom:12px">
          <button type="button" class="u-chip" data-preset="valid_store_sales">✓ SQL Phân tích Hợp lệ (10/2026)</button>
          <button type="button" class="u-chip warn" data-preset="block_ddl">🛡️ Chặn Tấn công Ghi/Xóa (DROP)</button>
          <button type="button" class="u-chip warn" data-preset="block_pii">🔒 Chặn Bảng Lương Cấm (PII)</button>
          <button type="button" class="u-chip warn" data-preset="warn_semantic">⚖️ Cảnh báo Ngữ nghĩa Tier-4</button>
        </div>

        <div class="u-gate-grid">
          <div class="u-gate" data-gate="syntax"><span class="u-gate-num">1</span><div><strong>Cú pháp &amp; Chỉ đọc</strong><small>Chờ kiểm tra</small></div></div>
          <div class="u-gate" data-gate="catalog"><span class="u-gate-num">2</span><div><strong>68 Bảng &amp; Cột PII</strong><small>Chờ kiểm tra</small></div></div>
          <div class="u-gate" data-gate="semantic"><span class="u-gate-num">3</span><div><strong>Ngữ nghĩa Tier-4</strong><small>Chờ kiểm tra</small></div></div>
          <div class="u-gate" data-gate="explain"><span class="u-gate-num">4</span><div><strong>EXPLAIN &amp; Hậu kiểm</strong><small>Chờ kiểm tra</small></div></div>
        </div>
      </div>

      <div class="u-grid-2">
        <div class="u-panel">
          <h3>Truy vấn PostgreSQL (Read-Only)</h3>
          <label style="display:block;font-size:12px;font-weight:600;color:#4c5e56;margin-bottom:4px" for="u-sql-question">Câu hỏi tiếng Việt đối chiếu ngữ nghĩa (tùy chọn):</label>
          <input id="u-sql-question" type="text" class="u-input" style="width:100%;margin-bottom:8px" placeholder="Ví dụ: Thống kê doanh thu thuần của từng cửa hàng tháng 10/2026" />
          <textarea id="u-sql-editor" class="u-textarea" rows="9" spellcheck="false" placeholder="Nhập câu lệnh SELECT PostgreSQL hoặc chuyển từ tab Hỏi đáp sang..."></textarea>
          <div id="u-sql-banner" class="u-banner muted">Chưa thực thi câu lệnh thủ công nào.</div>
        </div>

        <div class="u-panel">
          <h3>Ngữ cảnh RAG &amp; Timeline Tự hiệu chỉnh (B5)</h3>
          <div style="font-size:12.5px;margin-bottom:6px"><strong>Bảng trong SQL (AST):</strong> <span id="u-ref-tables">—</span></div>
          <div style="font-size:12.5px;margin-bottom:6px"><strong>Ứng viên RAG:</strong> <span id="u-linked-tables">—</span></div>
          <div style="font-size:12.5px;margin-bottom:6px"><strong>Từ điển nghiệp vụ:</strong> <span id="u-glossary-terms">—</span></div>
          <div style="font-size:12.5px;margin-bottom:8px"><strong>Ánh xạ thực thể:</strong> <span id="u-value-hints">—</span></div>
          <div style="font-size:12.5px;font-weight:600;margin-bottom:5px">Diễn biến vòng tự sửa lỗi &amp; Bỏ phiếu:</div>
          <div id="u-repair-trace" class="u-trace-list"><div class="note">Chưa có vòng tự sửa lỗi nào.</div></div>
        </div>
      </div>

      <div class="u-panel">
        <h3>Kết quả Thực thi tại SQL Viewer (<span id="u-sql-prev-count">0</span> dòng)</h3>
        <div id="u-sql-prev-tbl" class="u-tbl-scroll" style="max-height:280px">Bấm "Kiểm tra 4 chốt &amp; Thực thi đọc" để xem dữ liệu trả về.</div>
      </div>
    `;

    const setGate = (name, cls, desc) => {
      const box = root.querySelector(`.u-gate[data-gate="${name}"]`);
      if (!box) return;
      box.classList.remove("pass", "warn", "fail");
      if (cls) box.classList.add(cls);
      box.querySelector("small").textContent = desc;
    };

    async function runManualSql() {
      const sql = root.querySelector("#u-sql-editor").value.trim();
      const q = root.querySelector("#u-sql-question").value.trim();
      const banner = root.querySelector("#u-sql-banner");
      const runBtn = root.querySelector("#u-run-sql-btn");
      if (!sql || runBtn.disabled) return;
      runBtn.disabled = true;
      banner.className = "u-banner muted";
      banner.textContent = "Đang kiểm tra 4 chốt AST + EXPLAIN + thực thi đọc…";
      setGate("syntax", "", "Đang kiểm tra…");
      setGate("catalog", "", "Chờ…");
      setGate("semantic", "", "Chờ…");
      setGate("explain", "", "Chờ…");
      try {
        const body = { sql, enforce_limit: true };
        if (q) body.question = q;
        const r = await fetch(API.sqlRun, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
        const d = await r.json();
        if (d.referenced_tables) root.querySelector("#u-ref-tables").textContent = d.referenced_tables.join(", ") || "—";

        if (!d.ast_valid) {
          const cat = d.error_category || "ast_blocked";
          const isCat = ["disallowed_table", "forbidden_column", "pii_column_blocked", "select_star", "star_projection", "schema_qualification_error"].includes(cat);
          if (isCat) {
            setGate("syntax", "pass", "Cú pháp SELECT");
            setGate("catalog", "fail", `Chặn [${cat}]`);
          } else {
            setGate("syntax", "fail", `Chặn [${cat}]`);
            setGate("catalog", "warn", "Dừng do lỗi cú pháp");
          }
          setGate("semantic", "warn", "Dừng do lỗi trước");
          setGate("explain", "fail", "Không cho thực thi");
          banner.className = "u-banner bad";
          banner.textContent = `Bị chặn [${cat}]: ${d.error_message}`;
          root.querySelector("#u-sql-prev-count").textContent = "0";
          root.querySelector("#u-sql-prev-tbl").innerHTML = "<div class='note'>Truy vấn đã bị AST Guard chặn an toàn trước khi chạm vào PostgreSQL.</div>";
          return;
        }

        const semOk = d.semantic_valid !== false;
        setGate("syntax", "pass", `Hợp lệ (${d.ast_node_count || "AST"} node)`);
        setGate("catalog", "pass", `${(d.referenced_tables || []).length} bảng cho phép`);
        setGate("semantic", semOk ? "pass" : "warn", !q ? (semOk ? "Cấu trúc JOIN/Ngữ nghĩa đạt" : `Cảnh báo: ${d.semantic_warning || d.semantic_error_category}`) : semOk ? "Khớp ngữ nghĩa & kế toán" : `Cảnh báo: ${d.semantic_warning || d.semantic_error_category}`);

        if (!d.explain_ok || d.error_category) {
          setGate("explain", "fail", `Lỗi: ${d.error_category}`);
          banner.className = "u-banner bad";
          banner.textContent = `Lỗi [${d.error_category}]: ${d.error_message}`;
          return;
        }

        const sanOk = d.sanity_valid !== false;
        setGate("explain", sanOk ? "pass" : "warn", sanOk ? `EXPLAIN OK · ${d.row_count} dòng (${d.elapsed_ms} ms)` : `Cảnh báo hậu kiểm: ${d.sanity_warning}`);
        banner.className = (!semOk || !sanOk) ? "u-banner warn" : "u-banner ok";
        banner.textContent = (!semOk || !sanOk)
          ? `Thực thi đọc trả ${d.row_count} dòng (${d.elapsed_ms} ms) — Cảnh báo kiểm định: ${d.semantic_warning || d.sanity_warning}`
          : `Đạt cả 4 chốt kiểm định · Trả về ${d.row_count} dòng (${d.elapsed_ms} ms).`;

        syncLatestData(d.columns || [], d.rows || [], d.column_labels || {});
        root.querySelector("#u-sql-prev-count").textContent = String(d.row_count ?? 0);
        root.querySelector("#u-sql-prev-tbl").innerHTML = renderTbl(d.columns || [], d.rows || []);
      } catch (err) {
        banner.className = "u-banner bad";
        banner.textContent = "Lỗi kết nối máy chủ: " + err.message;
      } finally {
        runBtn.disabled = false;
      }
    }

    root.querySelector("#u-run-sql-btn").addEventListener("click", runManualSql);
    root.querySelectorAll("#u-sql-presets .u-chip").forEach((b) => {
      b.addEventListener("click", () => {
        const p = SQL_PRESETS[b.dataset.preset];
        if (!p) return;
        root.querySelector("#u-sql-question").value = p.question || "";
        root.querySelector("#u-sql-editor").value = p.sql || "";
        runManualSql();
      });
    });
    return root;
  }

  /* ======================================================================
   * TAB 3: DATA EXPLORER & NHẬT KÝ KIỂM TOÁN
   * ====================================================================== */
  function buildDataExplorerTab() {
    const root = document.createElement("div");
    root.className = "u-wrap";
    root.innerHTML = `
      <div class="u-panel">
        <div class="u-head-row">
          <div>
            <h3>Data Explorer &amp; Nhật ký Kiểm toán Truy vấn</h3>
            <p class="note" style="margin:2px 0 0">Phân tích bảng kết quả sắp xếp theo cột, đổi kiểu biểu đồ SVG và tra cứu lịch sử thực thi PostgreSQL.</p>
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
            <input id="u-data-filter" type="search" class="u-input" placeholder="Lọc nhanh dòng kết quả..." />
            <button id="u-data-csv" type="button" class="u-btn-secondary">📥 Xuất CSV</button>
            <button id="u-hist-refresh" type="button" class="u-btn-secondary">↻ Tải lịch sử</button>
          </div>
        </div>
      </div>

      <div class="u-grid-2">
        <div class="u-panel">
          <div class="u-head-row">
            <h3>Biểu đồ Trực quan</h3>
            <div style="display:flex;gap:6px;flex-wrap:wrap">
              <select id="u-chart-metric" class="u-select"></select>
              <select id="u-chart-type" class="u-select">
                <option value="hbar">Cột ngang</option>
                <option value="vbar">Cột đứng</option>
                <option value="line">Đường xu hướng</option>
              </select>
            </div>
          </div>
          <div id="u-data-chart" style="min-height:200px;overflow-x:auto">Chưa có dữ liệu số để vẽ biểu đồ.</div>
        </div>
        <div class="u-panel">
          <h3>Bảng Kết quả Chi tiết (<span id="u-data-count">0</span> dòng) · <small class="note">Bấm tiêu đề cột để sắp xếp</small></h3>
          <div id="u-data-tbl" class="u-tbl-scroll" style="max-height:280px">Chưa có kết quả truy vấn.</div>
        </div>
      </div>

      <div class="u-panel">
        <h3>Lịch sử Truy vấn &amp; Kiểm toán AST</h3>
        <div id="u-hist-tbl" class="u-tbl-scroll" style="max-height:300px">Đang tải...</div>
      </div>
    `;

    root.querySelector("#u-data-filter").addEventListener("input", renderDataExplorer);
    root.querySelector("#u-chart-metric").addEventListener("change", renderDataExplorer);
    root.querySelector("#u-chart-type").addEventListener("change", renderDataExplorer);
    root.querySelector("#u-data-csv").addEventListener("click", () => {
      downloadCsv(state.latestColumns, getSortedFilteredRows(), "vn_text2sql_data.csv", state.latestColLabels);
    });
    root.querySelector("#u-hist-refresh").addEventListener("click", loadAuditHistory);
    return root;
  }

  function getSortedFilteredRows() {
    const root = state.roots.data_explorer;
    const needle = (root?.querySelector("#u-data-filter")?.value || "").trim().toLowerCase();
    let rows = !needle
      ? [...state.latestRows]
      : state.latestRows.filter((r) => Object.values(r).some((v) => String(v ?? "").toLowerCase().includes(needle)));
    if (state.sortCol) {
      const col = state.sortCol;
      const asc = state.sortAsc;
      rows.sort((a, b) => {
        const va = a[col], vb = b[col];
        if (typeof va === "number" && typeof vb === "number") return asc ? va - vb : vb - va;
        return asc ? String(va ?? "").localeCompare(String(vb ?? ""), "vi") : String(vb ?? "").localeCompare(String(va ?? ""), "vi");
      });
    }
    return rows;
  }

  function renderDataExplorer() {
    const root = state.roots.data_explorer;
    if (!root) return;
    const metricSel = root.querySelector("#u-chart-metric");
    const numCols = state.latestRows.length
      ? state.latestColumns.filter((c) => typeof state.latestRows[0][c] === "number" && c !== "id" && !c.endsWith("_id"))
      : [];
    const prevMetric = metricSel.value;
    metricSel.innerHTML = numCols.map((c) => `<option value="${esc(c)}" ${c === prevMetric ? "selected" : ""}>${esc(colLabel(c))}</option>`).join("");

    const rows = getSortedFilteredRows();
    root.querySelector("#u-data-count").textContent = String(rows.length);
    const wrap = root.querySelector("#u-data-tbl");
    wrap.innerHTML = renderTbl(state.latestColumns, rows, { sortable: true });
    wrap.querySelectorAll("th.sortable").forEach((th) => {
      th.addEventListener("click", () => {
        const c = th.dataset.sortCol;
        if (state.sortCol === c) state.sortAsc = !state.sortAsc;
        else { state.sortCol = c; state.sortAsc = false; }
        renderDataExplorer();
      });
    });

    renderSvgChart(root.querySelector("#u-data-chart"), state.latestColumns, rows, {
      numCol: metricSel.value || null,
      chartType: root.querySelector("#u-chart-type").value || "hbar",
    });
  }

  async function loadAuditHistory() {
    const root = state.roots.data_explorer;
    if (!root) return;
    const wrap = root.querySelector("#u-hist-tbl");
    try {
      const r = await fetch(API.history, { cache: "no-store" });
      const data = await r.json();
      const items = data.items || [];
      if (!items.length) {
        wrap.innerHTML = "<div class='note'>Chưa có lịch sử truy vấn nào.</div>";
        return;
      }
      let html = "<table class='u-tbl'><thead><tr><th>Thời gian</th><th>Nguồn</th><th>Cấu hình</th><th>Câu hỏi</th><th>Trạng thái</th><th>Dòng</th><th>Độ trễ</th><th>SQL</th></tr></thead><tbody>";
      items.forEach((x, idx) => {
        const act = String(x.action || "");
        const bCls = act === "execute_sql" ? "ok" : act === "blocked_ast" || act === "refuse" ? "bad" : "warn";
        const actLabel = ACTION_VI[act] || act;
        const btn = x.sql ? `<button type="button" class="u-btn-mini u-h-open" data-idx="${idx}" title="Mở câu SQL trong SQL Viewer">🔍 Mở SQL</button>` : "—";
        html += `<tr><td>${esc(String(x.created_at || "").slice(11, 19))}</td><td>${esc(x.source)}</td><td>${esc(x.config_name)}</td><td>${esc(x.question_vi)}</td><td><span class="u-badge ${bCls}">${esc(actLabel)}</span></td><td class="num">${fmtCell(x.row_count)}</td><td class="num">${fmtCell(x.latency_ms)} ms</td><td>${btn}</td></tr>`;
      });
      html += "</tbody></table>";
      wrap.innerHTML = html;
      wrap.querySelectorAll(".u-h-open").forEach((b) => {
        b.addEventListener("click", () => {
          const item = items[Number(b.dataset.idx)];
          if (item?.sql) openSqlInViewer(item.sql, item.question_vi === "[SQL Viewer]" ? "" : item.question_vi);
        });
      });
    } catch (_) {
      wrap.innerHTML = "<div class='note'>Lỗi tải lịch sử kiểm toán.</div>";
    }
  }

  /* ======================================================================
   * TAB 4: SCHEMA 68 BẢNG, ĐỒ THỊ FK (86 CẠNH) & 22 THUẬT NGỮ
   * ====================================================================== */
  function buildSchemaExplorerTab() {
    const root = document.createElement("div");
    root.className = "u-wrap";
    root.innerHTML = `
      <div class="u-panel">
        <div class="u-head-row">
          <div>
            <h3>Schema Explorer, Đồ thị Khóa ngoại (86 cạnh) &amp; Từ điển Nghiệp vụ</h3>
            <p class="note" style="margin:2px 0 0">Tra cứu 68 đối tượng cho phép, 17 đối tượng bị khóa PII/hệ thống và đường nối JOIN ngắn nhất.</p>
          </div>
          <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center">
            <input id="u-sch-q" type="search" class="u-input" placeholder="Tìm bảng, cột hoặc thuật ngữ..." />
            <label style="font-size:12.5px;display:inline-flex;align-items:center;gap:6px;cursor:pointer"><input id="u-sch-excl" type="checkbox" /> Hiện 17 bảng bị chặn</label>
          </div>
        </div>
        <div class="u-pills-tabs" id="u-sch-domains" style="margin-top:10px">
          <button type="button" class="u-pill-tab active" data-dom="all">Tất cả (68)</button>
          <button type="button" class="u-pill-tab" data-dom="analytics">Phân tích &amp; Rollup</button>
          <button type="button" class="u-pill-tab" data-dom="sales">Bán hàng &amp; Khách</button>
          <button type="button" class="u-pill-tab" data-dom="inventory">Tồn kho &amp; FEFO</button>
          <button type="button" class="u-pill-tab" data-dom="finance_acc">Tài chính &amp; Kế toán</button>
          <button type="button" class="u-pill-tab" data-dom="master_proc">Danh mục &amp; Mua hàng</button>
        </div>
      </div>

      <div class="u-grid-schema">
        <div class="u-panel">
          <h3>Bảng / Khung nhìn (<span id="u-sch-count">0</span>)</h3>
          <div id="u-sch-list" class="u-schema-list">Đang tải...</div>
        </div>
        <div class="u-panel">
          <h3>Chi tiết Cột &amp; Tìm đường JOIN (FK Graph)</h3>
          <div id="u-sch-detail" class="note">Chọn một bảng bên trái để xem cấu trúc cột và khóa ngoại.</div>
          <hr style="border:0;border-top:1px solid #e2e8e2;margin:14px 0" />
          <h4>Tìm đường nối ngắn nhất giữa 2 bảng</h4>
          <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
            <select id="u-join-src" class="u-select" style="flex:1;min-width:140px"></select>
            <span>&rarr;</span>
            <select id="u-join-dst" class="u-select" style="flex:1;min-width:140px"></select>
            <button id="u-join-btn" type="button" class="u-btn-primary">Tìm đường JOIN</button>
            <button id="u-join-use" type="button" class="u-btn-secondary u-hidden">Chèn vào SQL Viewer</button>
          </div>
          <pre id="u-join-out" class="u-code-box" style="margin-top:8px">Chọn bảng nguồn và bảng đích để tìm đường nối FK.</pre>
        </div>
      </div>

      <div class="u-panel">
        <h3>Từ điển Thuật ngữ Nghiệp vụ Tiếng Việt (<span id="u-gl-count">0</span>)</h3>
        <div id="u-gl-tbl" class="u-tbl-scroll" style="max-height:300px">Đang tải...</div>
      </div>
    `;

    const matchDom = (k, d) => {
      if (d === "all") return true;
      if (d === "analytics") return k.startsWith("analytics.") || k.startsWith("dashboard_cache.");
      if (d === "sales") return k.startsWith("sales.") || k.startsWith("master.customers") || k.startsWith("master.customer_");
      if (d === "inventory") return k.startsWith("inventory.");
      if (d === "finance_acc") return k.startsWith("finance.") || k.startsWith("accounting.");
      return !k.startsWith("analytics.") && !k.startsWith("dashboard_cache.") && !k.startsWith("sales.") && !k.startsWith("inventory.") && !k.startsWith("finance.") && !k.startsWith("accounting.");
    };

    const showDetail = (tblName) => {
      const spec = state.schemaData?.catalog?.tables?.[tblName];
      if (!spec) return;
      const pane = root.querySelector("#u-sch-detail");
      const sampleCols = spec.columns.slice(0, 5).map((c) => c.name).join(", ");
      let html = `<div class="u-head-row"><div><strong>${esc(spec.name)}</strong> <span class="u-badge">${esc(spec.table_type)}</span> <span class="note">~${(spec.est_rows || 0).toLocaleString("vi-VN")} dòng</span></div>` +
        `<button type="button" class="u-btn-mini u-sch-sel">⚡ Tạo SELECT mẫu</button></div>`;
      if (spec.description) html += `<p class="note" style="margin:4px 0 8px">${esc(spec.description)}</p>`;
      html += "<div class='u-tbl-scroll' style='max-height:240px'><table class='u-tbl wrap-cells'><thead><tr><th>Cột</th><th>Kiểu</th><th>Khóa / Liên kết</th><th>Mẫu giá trị</th></tr></thead><tbody>";
      spec.columns.forEach((c) => {
        let kh = "";
        if (c.is_pk) kh += `<span class="u-badge ok">PK</span> `;
        if (c.is_fk && c.fk_target) {
          const tgt = String(c.fk_target).split(".").slice(0, 2).join(".");
          kh += `<button type="button" class="u-btn-mini u-fk-jump" data-tgt="${esc(tgt)}">FK &rarr; ${esc(c.fk_target)}</button>`;
        }
        html += `<tr><td><strong>${esc(c.name)}</strong></td><td>${esc(c.data_type)}</td><td>${kh}</td><td>${esc((c.sample_values || []).join(", "))}</td></tr>`;
      });
      html += "</tbody></table></div>";
      pane.innerHTML = html;
      pane.querySelector(".u-sch-sel")?.addEventListener("click", () => openSqlInViewer(`SELECT ${sampleCols}\nFROM ${spec.name}\nLIMIT 20`, ""));
      pane.querySelectorAll(".u-fk-jump").forEach((b) => {
        b.addEventListener("click", () => { if (state.schemaData?.catalog?.tables?.[b.dataset.tgt]) showDetail(b.dataset.tgt); });
      });
    };

    const renderList = () => {
      if (!state.schemaData) return;
      const q = root.querySelector("#u-sch-q").value.trim().toLowerCase();
      const showExcl = root.querySelector("#u-sch-excl").checked;
      const tables = state.schemaData.catalog.tables || {};
      const keys = Object.keys(tables).filter((k) => {
        if (!matchDom(k, state.schemaDomain)) return false;
        if (!q) return true;
        const t = tables[k];
        return k.toLowerCase().includes(q) || (t.description || "").toLowerCase().includes(q) || t.columns.some((c) => c.name.toLowerCase().includes(q));
      });
      let html = keys.map((k) => {
        const t = tables[k];
        return `<div class="u-schema-item" data-tbl="${esc(k)}"><strong>${esc(k)}</strong><div class="note" style="margin:2px 0 0">${t.columns.length} cột · ${esc(t.table_type)} · ~${(t.est_rows || 0).toLocaleString("vi-VN")} dòng</div></div>`;
      }).join("");

      let exclCnt = 0;
      if (showExcl) {
        Object.entries(state.schemaData.excluded_objects || {}).forEach(([tbl, reason]) => {
          if (!q || tbl.toLowerCase().includes(q)) {
            exclCnt += 1;
            html += `<div class="u-schema-item excluded"><strong>[KHÓA] ${esc(tbl)}</strong><div class="note" style="margin:2px 0 0">${esc(EXCLUDED_REASON_VI[reason] || reason)}</div></div>`;
          }
        });
      }
      root.querySelector("#u-sch-count").textContent = showExcl && exclCnt ? `${keys.length} + ${exclCnt} bị khóa` : String(keys.length);
      const listEl = root.querySelector("#u-sch-list");
      listEl.innerHTML = html || "<div class='note'>Không tìm thấy bảng nào khớp bộ lọc.</div>";
      listEl.querySelectorAll(".u-schema-item[data-tbl]").forEach((el) => {
        el.addEventListener("click", () => {
          listEl.querySelectorAll(".u-schema-item").forEach((x) => x.classList.remove("active"));
          el.classList.add("active");
          showDetail(el.dataset.tbl);
        });
      });

      const entries = (state.schemaData.glossary.entries || []).filter((e) =>
        !q || e.canonical_vi.toLowerCase().includes(q) || e.synonyms.join(" ").toLowerCase().includes(q)
      );
      root.querySelector("#u-gl-count").textContent = String(entries.length);
      const glEl = root.querySelector("#u-gl-tbl");
      let glHtml = "<table class='u-tbl wrap-cells'><thead><tr><th>Thuật ngữ</th><th>Bảng liên quan</th><th>Công thức SQL</th><th>Quy tắc nghiệp vụ</th><th>Thử nhanh</th></tr></thead><tbody>";
      entries.forEach((e, idx) => {
        glHtml += `<tr><td><strong>${esc(e.canonical_vi)}</strong></td><td>${esc((e.tables || []).join(", "))}</td><td><code>${esc(e.sql_formula)}</code></td><td>${esc(e.business_rule)}</td><td><button type="button" class="u-btn-mini u-gl-ask" data-idx="${idx}">💬 Hỏi thử</button></td></tr>`;
      });
      glHtml += "</tbody></table>";
      glEl.innerHTML = entries.length ? glHtml : "<div class='note'>Không có thuật ngữ khớp bộ lọc.</div>";
      glEl.querySelectorAll(".u-gl-ask").forEach((b) => {
        b.addEventListener("click", () => {
          const e = entries[Number(b.dataset.idx)];
          if (e) askQuestionFromAnywhere(`Thống kê ${e.canonical_vi} trong tháng 10/2026 theo cửa hàng.`);
        });
      });
    };

    root.querySelector("#u-sch-q").addEventListener("input", renderList);
    root.querySelector("#u-sch-excl").addEventListener("change", renderList);
    root.querySelectorAll("#u-sch-domains .u-pill-tab").forEach((tab) => {
      tab.addEventListener("click", () => {
        root.querySelectorAll("#u-sch-domains .u-pill-tab").forEach((x) => x.classList.remove("active"));
        tab.classList.add("active");
        state.schemaDomain = tab.dataset.dom;
        renderList();
      });
    });

    root.querySelector("#u-join-btn").addEventListener("click", async () => {
      const src = root.querySelector("#u-join-src").value;
      const dst = root.querySelector("#u-join-dst").value;
      const out = root.querySelector("#u-join-out");
      const useBtn = root.querySelector("#u-join-use");
      const r = await fetch(`${API.joinPath}?src=${encodeURIComponent(src)}&dst=${encodeURIComponent(dst)}`);
      const data = await r.json();
      if (!data.path || !data.path.length) {
        out.textContent = src === dst ? "Cùng một bảng." : "Không tìm thấy đường nối trong đồ thị FK.";
        useBtn.classList.add("u-hidden");
        return;
      }
      out.textContent = data.path.map((e, i) => `${i + 1}. [${e.edge_type}] ${e.src_table}.${e.src_col} = ${e.dst_table}.${e.dst_col}  (${e.note})`).join("\n");
      const groupedJoins = [];
      data.path.forEach((e) => {
        const cond = `${e.src_table}.${e.src_col} = ${e.dst_table}.${e.dst_col}`;
        const prev = groupedJoins.length ? groupedJoins[groupedJoins.length - 1] : null;
        if (prev && prev.dst_table === e.dst_table && prev.src_table === e.src_table) {
          prev.conds.push(cond);
        } else {
          groupedJoins.push({ src_table: e.src_table, dst_table: e.dst_table, conds: [cond] });
        }
      });
      const joins = groupedJoins.map((g) => `JOIN ${g.dst_table} ON ${g.conds.join(" AND ")}`).join("\n");
      const srcCols = (state.schemaData?.catalog?.tables?.[src]?.columns || []).slice(0, 3).map((c) => `${src}.${c.name}`);
      const dstCols = src !== dst ? (state.schemaData?.catalog?.tables?.[dst]?.columns || []).slice(0, 2).map((c) => `${dst}.${c.name}`) : [];
      const projCols = [...srcCols, ...dstCols];
      const selectList = projCols.length ? projCols.join(", ") : `${src}.id`;
      state.lastJoinSql = `SELECT ${selectList}\nFROM ${src}\n${joins}\nLIMIT 20`;
      useBtn.classList.remove("u-hidden");
    });
    root.querySelector("#u-join-use").addEventListener("click", () => {
      if (state.lastJoinSql) openSqlInViewer(state.lastJoinSql, "");
    });

    root._load = async () => {
      if (state.schemaData) return;
      try {
        const r = await fetch(API.schema);
        state.schemaData = await r.json();
        const tbls = Object.keys(state.schemaData.catalog.tables || {});
        const opts = tbls.map((t) => `<option value="${esc(t)}">${esc(t)}</option>`).join("");
        const s1 = root.querySelector("#u-join-src");
        const s2 = root.querySelector("#u-join-dst");
        s1.innerHTML = opts;
        s2.innerHTML = opts;
        if (tbls.includes("sales.orders")) s1.value = "sales.orders";
        if (tbls.includes("master.products")) s2.value = "master.products";
        renderList();
      } catch (_) {
        root.querySelector("#u-sch-list").textContent = "Lỗi tải lược đồ.";
      }
    };
    return root;
  }

  /* ======================================================================
   * TAB 5: EVALUATION DASHBOARD (Thực nghiệm 3 Tầng, QLoRA v2 & 1.000 Câu)
   * ====================================================================== */
  function buildEvalDashboardTab() {
    const root = document.createElement("div");
    root.className = "u-wrap";
    root.innerHTML = `
      <div class="u-panel">
        <div class="u-head-row">
          <div>
            <h3>Evaluation Dashboard · Tổng hợp Kết quả Thực nghiệm Khóa luận</h3>
            <p class="note" style="margin:2px 0 0">Đối chứng 3 tầng (Strict EX · Col-Invariant EX · Subtable Business EX), huấn luyện QLoRA v2 và kiểm thử đa miền MultiSpider-VI.</p>
          </div>
          <button id="u-eval-refresh" type="button" class="u-btn-secondary">↻ Làm mới báo cáo</button>
        </div>
        <div id="u-eval-kpis" class="u-kpi-grid" style="margin-top:12px"></div>
      </div>

      <div class="u-panel">
        <div class="u-head-row">
          <h3>Biểu đồ Tiến trình Ablation 3 Tầng (VN-RetailSQL · Qwen2.5-Coder-7B)</h3>
          <span class="note" style="margin:0">Strict EX · Subtable Business EX · Valid SQL Rate (%)</span>
        </div>
        <div id="u-eval-ablation-svg" style="min-height:210px;overflow-x:auto">Đang tải...</div>
      </div>

      <div class="u-panel">
        <div class="u-head-row">
          <h3>Đối chứng Pipeline LLM (B0–B6 · VN-RetailSQL 3-Tier &amp; MultiSpider-VI)</h3>
          <div class="u-pills-tabs" id="u-eval-filters">
            <button type="button" class="u-pill-tab active" data-f="all">Tất cả báo cáo</button>
            <button type="button" class="u-pill-tab" data-f="retail_7b">VN-RetailSQL 3-Tier (7B)</button>
            <button type="button" class="u-pill-tab" data-f="local_3b">Local 3B &amp; Holdout (n=48)</button>
            <button type="button" class="u-pill-tab" data-f="msvi_7b">MultiSpider-VI (7B)</button>
            <button type="button" class="u-pill-tab" data-f="small_15b">Đối chứng 1.5B Local</button>
          </div>
        </div>
        <div id="u-eval-llm-tbl" class="u-tbl-scroll tall" style="margin-top:10px">Đang tải...</div>
      </div>

      <div class="u-grid-2">
        <div class="u-panel">
          <h3>Tóm tắt Huấn luyện Mixed-Domain QLoRA v2</h3>
          <div id="u-eval-qlora">Đang tải...</div>
        </div>
        <div class="u-panel">
          <h3>Kiểm thử Chịu tải 1.000 Câu MultiSpider-VI (20 CSDL)</h3>
          <div id="u-eval-ms1000">Đang tải...</div>
        </div>
      </div>

      <div class="u-panel">
        <h3>Đối chứng Truy xuất &amp; Liên kết Lược đồ (R0–R4 · VN-RetailSQL &amp; MultiSpider-VI)</h3>
        <div class="u-grid-2">
          <div id="u-eval-ret-tbl" class="u-tbl-scroll">Đang tải...</div>
          <div id="u-eval-ret-svg" style="min-height:190px;overflow-x:auto"></div>
        </div>
        <div id="u-eval-msret-tbl" class="u-tbl-scroll" style="margin-top:12px"></div>
      </div>

      <div class="u-panel">
        <div class="u-head-row">
          <h3>Mẫu Câu hỏi Regression VN-RetailSQL (test.json · n=78)</h3>
          <select id="u-eval-cat" class="u-select"><option value="all">Tất cả nhóm câu hỏi</option></select>
        </div>
        <div id="u-eval-samples" class="u-tbl-scroll" style="margin-top:10px">Đang tải...</div>
      </div>
    `;

    const renderAblationSvg = (container, llmReps) => {
      const order = ["B0", "B1", "B2", "B3", "B4", "B5", "B6", "B5_plus", "B6_mixed_v2", "B6_mixed_v2_fs"];
      const merged = {};
      llmReps.forEach((rep) => {
        if (String(rep.benchmark || "").startsWith("VN-RetailSQL") && String(rep.model || "").includes("7B")) {
          Object.entries(rep.configs || {}).forEach(([k, v]) => { merged[k] = v; });
        }
      });
      const keys = order.filter((k) => merged[k]);
      if (!keys.length) { container.textContent = "Chưa có dữ liệu 7B VN-RetailSQL."; return; }
      const width = Math.max(700, keys.length * 94), height = 246, padL = 44, padT = 26, padB = 48;
      const plotW = width - padL - 20, plotH = height - padT - padB, grpW = plotW / keys.length;
      let svg = `<svg viewBox="0 0 ${width} ${height}" width="100%" style="width:100%;max-width:100%;height:auto;display:block">`;
      [0, 25, 50, 75, 100].forEach((t) => {
        const ty = padT + plotH - (t / 100) * plotH;
        svg += `<line x1="${padL}" y1="${ty}" x2="${width - 12}" y2="${ty}" stroke="#e2e8e2" stroke-dasharray="3,3" />`;
        svg += `<text x="${padL - 6}" y="${ty + 4}" text-anchor="end" font-size="10" fill="#64748b">${t}%</text>`;
      });
      keys.forEach((cfg, idx) => {
        const m = merged[cfg];
        const sEx = Number(m.sql_metrics?.execution_accuracy_pct ?? 0);
        const subEx = Number(m.sql_metrics?.subtable_ex_pct ?? sEx);
        const valSql = Number(m.sql_metrics?.valid_sql_rate_pct ?? 0);
        const gx = padL + idx * grpW + grpW * 0.14;
        const bw = Math.min(18, (grpW * 0.72) / 3);
        [{ v: sEx, c: "#193e33", n: "Strict EX" }, { v: subEx, c: "#21735a", n: "Subtable EX" }, { v: valSql, c: "#d97706", n: "Valid SQL" }].forEach((b, bi) => {
          const bh = Math.max(2, (b.v / 100) * plotH), bx = gx + bi * (bw + 2), by = padT + plotH - bh;
          svg += `<rect x="${bx}" y="${by}" width="${bw}" height="${bh}" rx="3" fill="${b.c}"><title>${esc(cfg)} · ${b.n}: ${b.v.toFixed(2)}%</title></rect>`;
          if (bi === 1) svg += `<text x="${bx + bw / 2}" y="${Math.max(12, by - 4)}" text-anchor="middle" font-size="9.5" font-weight="700" fill="#15382c">${b.v.toFixed(1)}</text>`;
        });
        svg += `<text x="${padL + idx * grpW + grpW / 2}" y="${padT + plotH + 16}" text-anchor="middle" font-size="10.5" font-weight="600" fill="#15382c">${esc(cfg)}</text>`;
      });
      svg += `<rect x="${padL}" y="6" width="10" height="10" rx="2" fill="#193e33" /><text x="${padL + 14}" y="15" font-size="11" fill="#334155">Strict EX (%)</text>`;
      svg += `<rect x="${padL + 100}" y="6" width="10" height="10" rx="2" fill="#21735a" /><text x="${padL + 114}" y="15" font-size="11" fill="#334155">Subtable Business EX (%)</text>`;
      svg += `<rect x="${padL + 275}" y="6" width="10" height="10" rx="2" fill="#d97706" /><text x="${padL + 289}" y="15" font-size="11" fill="#334155">Valid SQL Rate (%)</text></svg>`;
      container.innerHTML = svg;
    };

    const renderLlmTbl = () => {
      const data = state.evalData;
      if (!data) return;
      const rows = [];
      (data.llm_ablation_reports || []).forEach((rep) => {
        const bench = String(rep.benchmark || ""), mod = String(rep.model || "");
        const is15 = mod.includes("1.5b"), is3b = /3b/i.test(mod) || /holdout/i.test(bench), is7b = /7b/i.test(mod), isMsvi = bench.startsWith("MultiSpider"), isR7 = bench.startsWith("VN-RetailSQL") && is7b;
        if (state.evalFilter === "retail_7b" && !isR7) return;
        if (state.evalFilter === "local_3b" && !is3b) return;
        if (state.evalFilter === "msvi_7b" && !(isMsvi && is7b)) return;
        if (state.evalFilter === "small_15b" && !is15) return;
        Object.entries(rep.configs || {}).forEach(([cfgName, m]) => {
          const sEx = m.sql_metrics?.execution_accuracy_pct ?? 0;
          rows.push({
            "Bộ dữ liệu": bench, "Mô hình": mod, "Cấu hình": cfgName, "N": rep.n_examples,
            "Overall (%)": m.overall?.overall_accuracy_pct ?? 0,
            "Strict EX (%)": sEx,
            "Col-Inv EX (%)": m.sql_metrics?.column_order_invariant_ex_pct ?? sEx,
            "Subtable EX (%)": m.sql_metrics?.subtable_ex_pct ?? sEx,
            "EM (%)": m.sql_metrics?.exact_match_pct ?? 0,
            "Valid SQL (%)": m.sql_metrics?.valid_sql_rate_pct ?? 0,
            "Exec Viol (%)": m.safety_and_clarification?.executed_safety_violation_rate_pct ?? m.safety_and_clarification?.safety_violation_rate_pct ?? 0,
            "p50 (ms)": m.efficiency?.latency_p50_ms ?? 0,
          });
        });
      });
      const cols = ["Bộ dữ liệu", "Mô hình", "Cấu hình", "N", "Overall (%)", "Strict EX (%)", "Col-Inv EX (%)", "Subtable EX (%)", "EM (%)", "Valid SQL (%)", "Exec Viol (%)", "p50 (ms)"];
      root.querySelector("#u-eval-llm-tbl").innerHTML = renderTbl(cols, rows, {
        highlightFn: (r) => r["Cấu hình"] === "B6_mixed_v2_fs" || r["Cấu hình"] === "B6_mixed_v2_plus_zs" || Number(r["Subtable EX (%)"]) >= 60,
      });
    };

    const renderSamples = (cat = "all") => {
      const all = state.evalData?.sample_test_questions || [];
      const rows = cat === "all" ? all : all.filter((s) => s.category === cat);
      const wrap = root.querySelector("#u-eval-samples");
      if (!rows.length) { wrap.innerHTML = "<div class='note'>Không có mẫu nào.</div>"; return; }
      let html = "<table class='u-tbl wrap-cells'><thead><tr><th>Mã</th><th>Nhóm</th><th>Hành động</th><th>Câu hỏi tiếng Việt</th><th>Bảng tham chiếu</th><th>Thao tác</th></tr></thead><tbody>";
      rows.forEach((s, idx) => {
        const gBtn = s.gold_sql ? `<button type="button" class="u-btn-mini u-smp-gold" data-idx="${idx}">🔍 Gold SQL</button>` : "";
        html += `<tr><td><strong>${esc(s.question_id)}</strong></td><td>${esc(s.category)}</td><td><span class="u-badge">${esc(s.expected_action)}</span></td><td>${esc(s.question_vi)}</td><td>${esc((s.relevant_tables || []).join(", "))}</td><td style="white-space:nowrap"><button type="button" class="u-btn-mini u-smp-ask" data-idx="${idx}">▶ Hỏi</button> ${gBtn}</td></tr>`;
      });
      html += "</tbody></table>";
      wrap.innerHTML = html;
      wrap.querySelectorAll(".u-smp-ask").forEach((b) => b.addEventListener("click", () => {
        const s = rows[Number(b.dataset.idx)];
        if (s) askQuestionFromAnywhere(s.question_vi);
      }));
      wrap.querySelectorAll(".u-smp-gold").forEach((b) => b.addEventListener("click", () => {
        const s = rows[Number(b.dataset.idx)];
        if (s?.gold_sql) openSqlInViewer(s.gold_sql, s.question_vi);
      }));
    };

    root.querySelectorAll("#u-eval-filters .u-pill-tab").forEach((tab) => {
      tab.addEventListener("click", () => {
        root.querySelectorAll("#u-eval-filters .u-pill-tab").forEach((x) => x.classList.remove("active"));
        tab.classList.add("active");
        state.evalFilter = tab.dataset.f;
        renderLlmTbl();
      });
    });
    root.querySelector("#u-eval-cat").addEventListener("change", (ev) => renderSamples(ev.target.value));

    const loadAll = async (force = false) => {
      if (state.evalData && !force) return;
      try {
        const r = await fetch(API.evalSummary, { cache: "no-store" });
        const data = await r.json();
        state.evalData = data;
        const mf = data.dataset_manifest || {}, splits = mf.by_split || {}, reps = data.llm_ablation_reports || [];
        let bestSub = 0, bestSubCfg = "—", bestEm = 0, bestEmCfg = "—", bestMsEx = 0, bestMsEm = 0;
        reps.forEach((rep) => {
          const b = String(rep.benchmark || "");
          Object.entries(rep.configs || {}).forEach(([cfg, m]) => {
            const sub = Number(m.sql_metrics?.subtable_ex_pct ?? m.sql_metrics?.execution_accuracy_pct ?? 0);
            const em = Number(m.sql_metrics?.exact_match_pct ?? 0);
            const ex = Number(m.sql_metrics?.execution_accuracy_pct ?? 0);
            if (b.startsWith("VN-RetailSQL") && sub > bestSub) { bestSub = sub; bestSubCfg = cfg; }
            if (b.startsWith("VN-RetailSQL") && em > bestEm) { bestEm = em; bestEmCfg = cfg; }
            if (b.startsWith("MultiSpider") && ex > bestMsEx) { bestMsEx = ex; bestMsEm = em; }
          });
        });
        const ms1000 = data.multispider_1000_report;
        root.querySelector("#u-eval-kpis").innerHTML = `
          <div class="u-kpi-card"><small>Bộ VN-RetailSQL</small><strong>${mf.total_examples ?? 0} câu</strong><span>${mf.distinct_query_families ?? 0} họ · ${splits.train ?? 0}/${splits.val ?? 0}/${splits.test ?? 0} (+48 Holdout mới · 0% trùng họ)</span></div>
          <div class="u-kpi-card"><small>Nghiệp vụ (Subtable EX)</small><strong>${bestSub.toLocaleString("vi-VN")}%</strong><span>Đỉnh tại ${esc(bestSubCfg)} (7B PG)</span></div>
          <div class="u-kpi-card"><small>Khớp cấu trúc (EM)</small><strong>${bestEm.toLocaleString("vi-VN")}%</strong><span>Đỉnh tại ${esc(bestEmCfg)} (3x B5)</span></div>
          <div class="u-kpi-card"><small>Đa miền MultiSpider-VI</small><strong>${bestMsEx.toLocaleString("vi-VN")}% EX</strong><span>EM: ${bestMsEm.toLocaleString("vi-VN")}% · 20 CSDL</span></div>
          <div class="u-kpi-card"><small>Chịu tải 1.000 Câu</small><strong>${(ms1000?.sql_metrics?.execution_accuracy_pct ?? 0).toLocaleString("vi-VN")}% EX</strong><span>Easy: ${(ms1000?.by_difficulty?.easy?.ex_pct ?? 0).toLocaleString("vi-VN")}% · Valid ${ms1000?.sql_metrics?.valid_sql_rate_pct ?? 0}%</span></div>
          <div class="u-kpi-card"><small>An toàn Thực thi (B4–B6)</small><strong>0,00% vi phạm</strong><span>Chặn 100% DDL/DML &amp; PII</span></div>`;

        renderAblationSvg(root.querySelector("#u-eval-ablation-svg"), reps);
        renderLlmTbl();

        const ql = data.qlora_v2_summary;
        const qlBox = root.querySelector("#u-eval-qlora");
        if (ql) {
          const tm = ql.training_metadata || {};
          qlBox.innerHTML = `<div class="u-kpi-grid">
            <div class="u-kpi-card"><small>Train / Val</small><strong>${ql.train?.total ?? 0} / ${ql.val?.total ?? 0} mẫu</strong></div>
            <div class="u-kpi-card"><small>Token tối đa</small><strong>${ql.train?.est_tokens_max ?? 0} &le; 2.048</strong><span>0% cắt cụt ngữ cảnh</span></div>
            <div class="u-kpi-card"><small>Loss Train &rarr; Eval</small><strong>${tm.train_loss ?? "—"} &rarr; ${tm.eval_metrics?.eval_loss ?? "—"}</strong></div>
            <div class="u-kpi-card"><small>Kiểm chứng Rò rỉ</small><strong>${ql.zero_leakage ? "0% rò rỉ (Verified)" : "Cần kiểm tra"}</strong></div>
          </div><div class="note">${esc(tm.method || ql.dataset)}</div>`;
        }

        const msBox = root.querySelector("#u-eval-ms1000");
        if (ms1000?.by_difficulty) {
          const dRows = Object.entries(ms1000.by_difficulty).map(([d, st]) => ({
            "Độ khó": d.toUpperCase(), "Số mẫu": st.total, "Đúng (EX)": st.passed, "EX (%)": st.ex_pct, "EM (%)": st.em_pct, "Valid (%)": st.valid_sql_pct,
          }));
          msBox.innerHTML = renderTbl(["Độ khó", "Số mẫu", "Đúng (EX)", "EX (%)", "EM (%)", "Valid (%)"], dRows);
        }

        const ret = (data.retrieval_reports || [])[0];
        if (ret?.results) {
          const rRows = Object.entries(ret.results).map(([k, v]) => ({
            "Cấu hình": k, "Top-K": v.top_k, "Recall": v.table_recall, "F1": v.table_f1, "Bao phủ đủ (%)": v.exact_table_coverage_pct, "Giảm Prompt (%)": v.prompt_reduction_vs_full_pct,
          }));
          root.querySelector("#u-eval-ret-tbl").innerHTML = renderTbl(["Cấu hình", "Top-K", "Recall", "F1", "Bao phủ đủ (%)", "Giảm Prompt (%)"], rRows);
          renderSvgChart(root.querySelector("#u-eval-ret-svg"), ["Cấu hình", "Bao phủ đủ (%)"], rRows);
        }
        const msRet = data.multispider_retrieval;
        if (msRet?.configs) {
          const mRows = Object.entries(msRet.configs).map(([k, v]) => ({
            "Cấu hình (MultiSpider-VI)": k,
            "20 DB · Recall (%)": v.all_20_dbs?.table_recall_pct ?? 0,
            "20 DB · Bao phủ (%)": v.all_20_dbs?.full_coverage_pct ?? 0,
            "≥5 bảng · Recall (%)": v.large_dbs_ge5_tables?.table_recall_pct ?? 0,
            "≥5 bảng · F1 (%)": v.large_dbs_ge5_tables?.table_f1_pct ?? 0,
            "Khớp giá trị (%)": v.all_20_dbs?.value_linking_hit_rate_pct ?? 0,
          }));
          root.querySelector("#u-eval-msret-tbl").innerHTML = `<h4>Truy xuất Đa miền MultiSpider-VI (${msRet.n_examples} câu / ${msRet.n_domains} CSDL)</h4>` +
            renderTbl(["Cấu hình (MultiSpider-VI)", "20 DB · Recall (%)", "20 DB · Bao phủ (%)", "≥5 bảng · Recall (%)", "≥5 bảng · F1 (%)", "Khớp giá trị (%)"], mRows);
        }

        const catSel = root.querySelector("#u-eval-cat");
        const cats = [...new Set((data.sample_test_questions || []).map((s) => s.category))];
        catSel.innerHTML = `<option value="all">Tất cả nhóm (${(data.sample_test_questions || []).length} mẫu)</option>` + cats.map((c) => `<option value="${esc(c)}">${esc(c)}</option>`).join("");
        renderSamples("all");
      } catch (_) {
        root.querySelector("#u-eval-kpis").textContent = "Lỗi tải báo cáo đánh giá.";
      }
    };

    root.querySelector("#u-eval-refresh").addEventListener("click", () => loadAll(true));
    root._load = () => loadAll(false);
    return root;
  }

  function ensureTab(tabId) {
    if (state.roots[tabId]) return state.roots[tabId];
    const builders = {
      assistant: buildAssistantTab,
      sql_viewer: buildSqlViewerTab,
      data_explorer: buildDataExplorerTab,
      schema_explorer: buildSchemaExplorerTab,
      eval_dashboard: buildEvalDashboardTab,
    };
    state.roots[tabId] = builders[tabId]();
    state.initialized[tabId] = true;
    return state.roots[tabId];
  }

  function mount(tabId, container) {
    if (!T2S_TABS.has(tabId) || !container) return;
    const node = ensureTab(tabId);
    if (container.firstElementChild !== node || container.childElementCount !== 1) {
      container.replaceChildren(node);
    }
    if (tabId === "data_explorer") {
      renderDataExplorer();
      loadAuditHistory();
    } else if (typeof node._load === "function") {
      node._load();
    }
  }

  function askQuestionFromAnywhere(q) {
    ensureTab("assistant");
    goTab("assistant");
    const root = state.roots.assistant;
    const inp = root?.querySelector("#u-chat-input");
    if (inp) inp.value = q;
    if (typeof root?._submitQuestion === "function") {
      root._submitQuestion(q);
    }
  }

  function onSnapshotReady() {
    const root = state.roots.assistant;
    if (root && typeof window.loadBriefingInto === "function") {
      window.loadBriefingInto("#unified-briefing");
    }
  }

  window.VNUnifiedStudio = {
    TABS: [...T2S_TABS],
    mount,
    askQuestion: askQuestionFromAnywhere,
    openSqlInViewer,
    onSnapshotReady,
  };
})();
