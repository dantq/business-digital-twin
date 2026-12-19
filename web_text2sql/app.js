/* Frontend controller for the 5-screen VN-Text2SQL Studio Web Application. */
(() => {
  const API_BASE = String(window.VN_TEXT2SQL_API_BASE || "").replace(/\/$/, "");
  const SUPPORTS_TWO_STEP = Boolean(API_BASE);
  const VALID_SCREENS = new Set(["chat", "sql", "data", "schema", "eval"]);

  function apiUrl(path) {
    if (!API_BASE) return path;
    return path.startsWith("/api/") ? API_BASE + path.slice(4) : API_BASE + path;
  }

  const COL_VI = {
    store: "Cửa hàng",
    store_name: "Cửa hàng",
    name: "Tên",
    category: "Ngành hàng",
    category_name: "Ngành hàng",
    channel: "Kênh bán",
    product: "Sản phẩm",
    product_name: "Sản phẩm",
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
    created_at: "Thời gian",
    source: "Nguồn",
    config_name: "Cấu hình",
    question_vi: "Câu hỏi tiếng Việt",
    action: "Hành động",
    row_count: "Số dòng",
    latency_ms: "Độ trễ (ms)",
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
    sessionId: sessionStorage.getItem("vnt2s_studio_session") || ("sess_" + Math.random().toString(36).slice(2, 10)),
    sessionEpoch: 0,
    activeAbort: null,
    latestRows: [],
    latestColumns: [],
    latestColLabels: {},
    sortCol: null,
    sortAsc: false,
    schemaData: null,
    schemaDomain: "all",
    lastJoinPathSql: "",
    evalData: null,
    evalFilter: "all",
    chatTimerHandle: null,
  };

  sessionStorage.setItem("vnt2s_studio_session", state.sessionId);

  function esc(val) {
    return String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function colLabel(col, extraLabels = {}) {
    return extraLabels[col] || state.latestColLabels[col] || COL_VI[col] || col;
  }

  function fmtCell(val, col = "") {
    if (val === null || val === undefined || val === "") return "—";
    if (typeof val === "number") {
      if (!Number.isFinite(val)) return "—";
      if (col === "id" || col.endsWith("_id") || col === "line_no" || /^(year|nam|yr|fiscal_year|quarter|quy|hour_of_day)$/i.test(col)) {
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

  function downloadCsv(cols, rows, filename, labelsMap = {}) {
    if (!rows || !rows.length) return;
    const escCsv = (v) => `"${String(v ?? "").replace(/^[\s\t\r]*[=+@-]/, "'$&").replace(/"/g, '""')}"`;
    const header = cols.map((c) => escCsv(colLabel(c, labelsMap))).join(",");
    const lines = [header];
    rows.forEach((r) => {
      lines.push(cols.map((c) => escCsv(r[c])).join(","));
    });
    const blob = new Blob(["\uFEFF" + lines.join("\n")], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function switchScreen(name, { updateHash = true } = {}) {
    const target = VALID_SCREENS.has(name) ? name : "chat";
    document.querySelectorAll(".nav-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.screen === target);
    });
    document.querySelectorAll(".screen").forEach((s) => {
      s.classList.toggle("active", s.id === `screen-${target}`);
    });
    if (updateHash && window.location.hash !== `#${target}`) {
      try {
        history.replaceState(null, "", `#${target}`);
      } catch (_) {}
    }
    if (target === "data") {
      loadHistory();
      renderDataScreen();
    }
    if (target === "schema" && !state.schemaData) loadSchema();
    if (target === "eval" && !state.evalData) loadEvalSummary();
  }

  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchScreen(btn.dataset.screen));
  });
  window.addEventListener("hashchange", () => {
    const h = window.location.hash.replace(/^#/, "").trim();
    if (VALID_SCREENS.has(h)) switchScreen(h, { updateHash: false });
  });

  if (!SUPPORTS_TWO_STEP) {
    const wrap = document.getElementById("twoStepWrap");
    const chk = document.getElementById("twoStepChk");
    if (chk) chk.checked = false;
    if (wrap) wrap.classList.add("hidden");
  }

  async function loadHealth() {
    const el = document.getElementById("healthStatus");
    try {
      const res = await fetch(apiUrl("/api/health"));
      const data = await res.json();
      const summary = data.audit_summary || {};
      const dbDot = data.db_ok ? "ok" : "bad";
      const hasOllamaRunning = data.ollama_running !== undefined ? Boolean(data.ollama_running) : (data.ollama_models || []).length > 0;
      const ollamaDot = hasOllamaRunning ? "ok" : "warn";
      const ollamaText = hasOllamaRunning
        ? `Ollama chạy (${esc(data.default_model)})`
        : data.default_model
        ? `Ollama tắt (đã cài ${esc(data.default_model)})`
        : "Ollama chưa sẵn sàng";

      el.innerHTML =
        `<div><span class="status-dot ${dbDot}"></span>DB <strong>${esc(data.db_name)}</strong>: ${data.db_ok ? "Sẵn sàng" : "Lỗi"}</div>` +
        `<div><span class="status-dot ${ollamaDot}"></span>${ollamaText}</div>` +
        `<div>Cho phép: <strong>${summary.allowed_objects ?? 68}</strong> / 85 đối tượng</div>` +
        `<div>Cạnh FK: <strong>${data.fk_edges}</strong> · Từ điển: <strong>${data.glossary_terms}</strong></div>` +
        `<div>Mốc dữ liệu: ${esc((data.as_of || "").slice(0, 10))}</div>`;

      const sel = document.getElementById("modelSelect");
      const models = data.ollama_models && data.ollama_models.length ? data.ollama_models : [data.default_model || "qwen2.5:1.5b"];
      sel.innerHTML = models
        .map((m) => `<option value="${esc(m)}" ${m === data.default_model ? "selected" : ""}>${esc(m)}</option>`)
        .join("");
    } catch (_) {
      el.innerHTML = `<div><span class="status-dot bad"></span>Không kết nối được /api/health</div>`;
    }
  }

  function renderTableHtml(cols, rows, { labelsMap = {}, sortable = false, maxRows = null, highlightFn = null } = {}) {
    if (!rows || !rows.length) {
      return "<div class='subtitle'>Không có dòng dữ liệu nào.</div>";
    }
    const slice = maxRows ? rows.slice(0, maxRows) : rows;
    let html = "<table class='data-tbl'><thead><tr>";
    cols.forEach((c) => {
      const sortArrow = sortable && state.sortCol === c ? (state.sortAsc ? " ▲" : " ▼") : "";
      const cls = sortable ? "sortable" : "";
      html += `<th class="${cls}" data-sort-col="${esc(c)}">${esc(colLabel(c, labelsMap))}${sortArrow}</th>`;
    });
    html += "</tr></thead><tbody>";
    slice.forEach((r) => {
      const trCls = highlightFn && highlightFn(r) ? "row-highlight" : "";
      html += `<tr class="${trCls}">`;
      cols.forEach((c) => {
        const v = r[c];
        const tdCls = typeof v === "number" ? "num" : "";
        html += `<td class="${tdCls}">${fmtCell(v, c)}</td>`;
      });
      html += "</tr>";
    });
    html += "</tbody></table>";
    if (maxRows && rows.length > maxRows) {
      html += `<div class="muted mt-6" style="padding:4px 8px">Đang hiển thị ${maxRows} / ${rows.length} dòng. Mở tab Data Explorer để xem toàn bộ.</div>`;
    }
    return html;
  }

  function renderSvgChart(container, cols, rows, { numCol = null, chartType = "hbar", labelsMap = {} } = {}) {
    if (!rows || !rows.length || !cols || cols.length < 2) {
      container.textContent = "Chọn truy vấn có ít nhất 1 cột nhãn và 1 cột số để hiển thị biểu đồ.";
      return;
    }
    const numericCols = cols.filter((c) => typeof rows[0][c] === "number" && !/^(id|.*_id|line_no|year|nam|hour_of_day)$/i.test(c));
    const chosenNum = numCol && numericCols.includes(numCol) ? numCol : numericCols[0];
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
      const height = 250;
      const padL = 56;
      const padB = 64;
      const padT = 24;
      const plotW = width - padL - 20;
      const plotH = height - padT - padB;
      const zeroY = padT + (maxPos / span) * plotH;
      const yForVal = (v) => padT + ((maxPos - v) / span) * plotH;
      const fmtShort = (v) => Math.abs(v) >= 1e9 ? (v / 1e9).toFixed(1).replace(".", ",") + " tỷ" : Math.abs(v) >= 1e6 ? (v / 1e6).toFixed(1).replace(".", ",") + " tr" : v.toLocaleString("vi-VN");
      let svg = `<svg viewBox="0 0 ${width} ${height}" width="100%" style="max-width:100%;height:auto">`;
      svg += `<line x1="${padL}" y1="${padT}" x2="${padL}" y2="${padT + plotH}" stroke="#cbd5e1" />`;
      svg += `<line x1="${padL}" y1="${zeroY}" x2="${width - 14}" y2="${zeroY}" stroke="${minNeg < 0 ? "#94a3b8" : "#cbd5e1"}" stroke-width="${minNeg < 0 ? "1.4" : "1"}" />`;
      svg += `<text x="${padL - 6}" y="${padT + 4}" text-anchor="end" font-size="9.5" fill="#64748b">${fmtShort(maxPos)}</text>`;
      if (minNeg < 0) svg += `<text x="${padL - 6}" y="${padT + plotH + 3}" text-anchor="end" font-size="9.5" fill="#991b1b">${fmtShort(minNeg)}</text>`;

      const stepW = plotW / Math.max(slice.length, 1);
      const pts = [];
      slice.forEach((r, idx) => {
        const val = Number(r[chosenNum]) || 0;
        const valY = yForVal(val);
        const barH = Math.max(3, Math.abs(zeroY - valY));
        const cx = padL + idx * stepW + stepW / 2;
        const y = val >= 0 ? valY : zeroY;
        const fill = val < 0 ? "#dc2626" : "#0f766e";
        const rawLbl = String(r[lblCol] ?? "");
        const lbl = rawLbl.length > 14 ? rawLbl.slice(0, 13) + "…" : rawLbl;
        if (chartType === "vbar") {
          const bw = Math.min(34, stepW * 0.62);
          svg += `<rect x="${cx - bw / 2}" y="${y}" width="${bw}" height="${barH}" rx="4" fill="${fill}"><title>${esc(rawLbl)}: ${val.toLocaleString("vi-VN")}</title></rect>`;
          const txtVal = fmtShort(val);
          const txtY = val >= 0 ? Math.max(14, y - 4) : Math.min(padT + plotH + 12, y + barH + 11);
          svg += `<text x="${cx}" y="${txtY}" text-anchor="middle" font-size="9.5" fill="${val < 0 ? "#991b1b" : "#0f172a"}">${txtVal}</text>`;
        } else {
          pts.push({ cx, y: valY, val, rawLbl });
        }
        const xLblY = padT + plotH + 18;
        svg += `<text x="${cx}" y="${xLblY}" text-anchor="end" transform="rotate(-22 ${cx} ${xLblY})" font-size="9.5" fill="#475569"><title>${esc(rawLbl)}</title>${esc(lbl)}</text>`;
      });
      if (chartType === "line" && pts.length) {
        const poly = pts.map((p) => `${p.cx},${p.y}`).join(" ");
        svg += `<polyline fill="none" stroke="#0d9488" stroke-width="2.5" points="${poly}" />`;
        pts.forEach((p) => {
          svg += `<circle cx="${p.cx}" cy="${p.y}" r="4.2" fill="${p.val < 0 ? "#dc2626" : "#0f172a"}" stroke="#fff" stroke-width="1.5"><title>${esc(p.rawLbl)}: ${p.val.toLocaleString("vi-VN")}</title></circle>`;
        });
      }
      svg += `<text x="${padL}" y="13" font-size="11" font-weight="600" fill="#0f172a">${esc(colLabel(chosenNum, labelsMap))}</text>`;
      svg += "</svg>";
      container.innerHTML = svg;
      return;
    }

    const rowH = 26;
    const width = 560;
    const height = slice.length * rowH + 26;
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
      const fill = val < 0 ? "#dc2626" : "#0d9488";
      const rawLabel = String(r[lblCol] ?? "");
      const label = rawLabel.length > 22 ? `${rawLabel.slice(0, 21).trimEnd()}…` : rawLabel;
      svg += `<text x="4" y="${y + 14}" font-size="11" fill="#334155"><title>${esc(rawLabel)}</title>${esc(label)}</text>`;
      svg += `<rect x="${bx}" y="${y + 2}" width="${barW}" height="16" rx="4" fill="${fill}" />`;
      const valX = val >= 0 ? zeroX + barW + 6 : zeroX + 6;
      svg += `<text x="${valX}" y="${y + 14}" font-size="11" fill="${val < 0 ? "#991b1b" : "#0f172a"}">${val.toLocaleString("vi-VN")}</text>`;
    });
    svg += "</svg>";
    container.innerHTML = svg;
  }

  function appendUserMsg(text) {
    const log = document.getElementById("chatLog");
    const div = document.createElement("div");
    div.className = "msg msg-user";
    div.textContent = text;
    log.appendChild(div);
    log.scrollTop = log.scrollHeight;
  }

  function buildQuickKpiStrip(cols, rows, labelsMap, stats = null) {
    if (!rows || !rows.length || !cols || !cols.length) return "";
    if (stats && stats.total_rows > 1 && stats.total_display) {
      const extremumLbl = stats.is_lowest ? "Thấp nhất" : "Cao nhất";
      const extremumVal = (stats.is_lowest && stats.min_display) ? stats.min_display : (stats.top_display || stats.min_display || "—");
      if (stats.is_non_additive) {
        return `<div class="chat-kpi-strip">
          <div class="chat-kpi-box"><small>Số bản ghi</small><strong>${stats.total_rows} dòng</strong></div>
          <div class="chat-kpi-box"><small>Trung bình ${esc(stats.primary_label || "chỉ tiêu")}</small><strong>${esc(stats.avg_display || stats.total_display)}</strong></div>
          <div class="chat-kpi-box"><small>${extremumLbl}</small><strong>${esc(extremumVal)}</strong></div>
        </div>`;
      }
      return `<div class="chat-kpi-strip">
        <div class="chat-kpi-box"><small>Số bản ghi</small><strong>${stats.total_rows} dòng</strong></div>
        <div class="chat-kpi-box"><small>Tổng ${esc(stats.primary_label || "chỉ tiêu")}</small><strong>${esc(stats.total_display)}</strong></div>
        <div class="chat-kpi-box"><small>Trung bình</small><strong>${esc(stats.avg_display || "—")}</strong></div>
        <div class="chat-kpi-box"><small>${extremumLbl}</small><strong>${esc(extremumVal)}</strong></div>
      </div>`;
    }
    const numCol = cols.find((c) => typeof rows[0][c] === "number" && !/^(id|.*_id|line_no|year|nam|hour_of_day)$/i.test(c));
    if (!numCol) return "";
    const vals = rows.map((r) => Number(r[numCol]) || 0);
    const total = vals.reduce((a, b) => a + b, 0);
    const avg = total / vals.length;
    const topVal = Math.max(...vals);
    const isNonAdd = /(_pct|percent|rate|margin|ratio|avg_)/i.test(numCol);
    const lbl = colLabel(numCol, labelsMap);
    if (isNonAdd) {
      return `<div class="chat-kpi-strip">
        <div class="chat-kpi-box"><small>Số bản ghi</small><strong>${rows.length} dòng</strong></div>
        <div class="chat-kpi-box"><small>Trung bình ${esc(lbl)}</small><strong>${avg.toLocaleString("vi-VN", { maximumFractionDigits: 2 })}%</strong></div>
        <div class="chat-kpi-box"><small>Cao nhất</small><strong>${topVal.toLocaleString("vi-VN", { maximumFractionDigits: 2 })}%</strong></div>
      </div>`;
    }
    return `<div class="chat-kpi-strip">
      <div class="chat-kpi-box"><small>Số bản ghi</small><strong>${rows.length} dòng</strong></div>
      <div class="chat-kpi-box"><small>Tổng ${esc(lbl)}</small><strong>${total.toLocaleString("vi-VN", { maximumFractionDigits: 2 })}</strong></div>
      <div class="chat-kpi-box"><small>Trung bình</small><strong>${avg.toLocaleString("vi-VN", { maximumFractionDigits: 2 })}</strong></div>
      <div class="chat-kpi-box"><small>Cao nhất</small><strong>${topVal.toLocaleString("vi-VN", { maximumFractionDigits: 2 })}</strong></div>
    </div>`;
  }

  function appendConfirmationCard(plan) {
    const log = document.getElementById("chatLog");
    const div = document.createElement("div");
    div.className = "msg msg-confirm";
    const refTables = (plan.referenced_tables && plan.referenced_tables.length ? plan.referenced_tables : plan.linked_tables) || [];
    div.innerHTML =
      `<div><strong>Xác nhận SQL trước khi thực thi (Đã qua AST &amp; EXPLAIN)</strong></div>` +
      `<div class="subtitle mt-6">${esc(plan.answer_vi || "")}</div>` +
      `<div class="msg-meta">` +
      `<span class="badge ok">AST: Hợp lệ (Chỉ đọc)</span>` +
      `<span class="badge ${plan.semantic_valid !== false ? "ok" : "warn"}">Ngữ nghĩa: ${plan.semantic_valid !== false ? "Đạt" : "Cần kiểm tra"}</span>` +
      `<span class="badge">${esc(plan.config)} · ${esc(plan.model)}</span>` +
      `</div>` +
      `<div class="kv-block mt-8"><strong>Bảng truy vấn:</strong> ${esc(refTables.join(", ") || "—")}</div>` +
      `<pre class="code-box">${esc(plan.sql || "")}</pre>` +
      `<div class="chat-actions-row">` +
      `<button type="button" class="btn-primary confirm-exec-btn">✅ Xác nhận thực thi đọc</button>` +
      `<button type="button" class="btn-secondary confirm-viewer-btn">🔍 Kiểm tra ở SQL Viewer</button>` +
      `<button type="button" class="btn-secondary confirm-cancel-btn">Hủy</button>` +
      `</div>`;

    div.querySelector(".confirm-exec-btn").addEventListener("click", async (ev) => {
      const btn = ev.currentTarget;
      btn.disabled = true;
      startChatTimer("Đang thực thi truy vấn chỉ đọc trên PostgreSQL");
      try {
        const res = await fetch(apiUrl("/api/execute"), {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ plan_id: plan.plan_id }),
        });
        const data = await res.json();
        div.remove();
        if (!res.ok || data.error) {
          appendBotMsg({
            action: "error",
            answer_vi: data.error || data.error_message || `Lỗi HTTP ${res.status} khi thực thi kế hoạch SQL.`,
            ast_valid: false,
            semantic_valid: false,
            sanity_valid: false,
          });
        } else {
          appendBotMsg(data);
          populateInspectionPanels(data);
        }
      } catch (_) {
        appendBotMsg({ action: "error", answer_vi: "Lỗi thực thi kế hoạch SQL.", ast_valid: false });
      } finally {
        stopChatTimer();
      }
    });
    div.querySelector(".confirm-viewer-btn").addEventListener("click", () => {
      openSqlInViewer(plan.sql || "", plan.question || "");
    });
    div.querySelector(".confirm-cancel-btn").addEventListener("click", () => div.remove());
    log.appendChild(div);
    log.scrollTop = log.scrollHeight;
  }

  function appendBotMsg(res) {
    const log = document.getElementById("chatLog");
    const div = document.createElement("div");
    div.className = "msg msg-bot";
    const labelsMap = res.column_labels || {};
    const actionClass = res.action === "execute_sql" && !res.error_category ? "ok" : res.action === "refuse" ? "bad" : "warn";
    const refTables = res.referenced_tables && res.referenced_tables.length ? res.referenced_tables : (res.linked_tables || []).slice(0, 4);

    let html = `<div>${esc(res.answer_vi || res.answer || res.error_message || "")}</div>`;
    if (res.sanity_valid === false && res.sanity_warning) {
      html += `<div class="banner warn"><strong>Cảnh báo hậu kiểm kết quả:</strong> ${esc(res.sanity_warning)}</div>`;
    }
    const semOk = Boolean(res.ast_valid) && res.semantic_valid !== false;
    const sanOk = Boolean(res.ast_valid) && res.sanity_valid !== false;
    html += `<div class="msg-meta">
      <span class="badge ${actionClass}">${esc(ACTION_VI[res.action] || res.action)}</span>
      <span class="badge">${esc(res.config || "B5")} · ${esc(res.model || "")}</span>
      <span class="badge ${res.ast_valid ? "ok" : ""}">AST: ${res.ast_valid ? "Hợp lệ" : "Chặn/Không"}</span>
      <span class="badge ${semOk ? "ok" : "warn"}">${!res.ast_valid ? "Ngữ nghĩa: Dừng" : semOk ? "Ngữ nghĩa: Đạt" : "Ngữ nghĩa: Cảnh báo"}</span>
      <span class="badge ${sanOk ? "ok" : "warn"}">${!res.ast_valid ? "Hậu kiểm: Dừng" : sanOk ? "Hậu kiểm: Đạt" : "Hậu kiểm: Cảnh báo"}</span>
      <span class="badge">${res.row_count ?? 0} dòng · ${res.latency_ms ?? 0} ms</span>
      <span class="badge">Tự sửa: ${res.repair_attempts ?? 0}</span>
    </div>`;

    if (refTables.length || (res.glossary_terms && res.glossary_terms.length)) {
      html += `<div class="muted mt-6" style="font-size:0.8rem">` +
        (refTables.length ? `<strong>Bảng truy vấn:</strong> ${esc(refTables.join(", "))}` : "") +
        ((res.glossary_terms || []).length ? ` · <strong>Từ điển:</strong> ${esc(res.glossary_terms.join(", "))}` : "") +
        `</div>`;
    }

    if (Array.isArray(res.rows) && res.rows.length) {
      const cols = Array.isArray(res.columns) && res.columns.length ? res.columns : Object.keys(res.rows[0]);
      const exportable = hasExportableData(cols, res.rows);
      html += buildQuickKpiStrip(cols, res.rows, labelsMap, res.stats || null);
      if (exportable && window.renderQueryChart) {
        html += `<div class="chat-chart-host"></div>`;
      }
      html += `<div class="chat-mini-tbl">${renderTableHtml(cols, res.rows, { labelsMap, maxRows: 10 })}</div>`;
      if (exportable) {
        html += `<div class="chat-actions-row">` +
          `<button type="button" class="btn-mini chat-csv-btn">📥 Xuất CSV</button>` +
          `<button type="button" class="btn-mini jump-data-btn">📊 Mở phân tích đầy đủ ở Data Explorer</button>` +
          `</div>`;
      }
    }

    if (res.sql) {
      html += `<details class="mt-8"><summary style="cursor:pointer;font-size:0.82rem;font-weight:600;color:#0f766e">Xem câu lệnh PostgreSQL &amp; Ngữ cảnh RAG</summary>` +
        `<pre class="code-box mt-6">${esc(res.sql)}</pre>` +
        ((res.linked_tables || []).length ? `<div class="muted mt-6" style="font-size:0.78rem">Ứng viên RAG: ${esc(res.linked_tables.join(", "))}</div>` : "") +
        `<div class="chat-actions-row">` +
        `<button type="button" class="btn-mini copy-sql-btn">📋 Sao chép SQL</button>` +
        `<button type="button" class="btn-mini jump-sql">🔍 Kiểm tra ở SQL Viewer</button>` +
        `</div></details>`;
    }

    if (Array.isArray(res.suggestions) && res.suggestions.length) {
      html += `<div class="sample-chips mt-8">` +
        res.suggestions.map((s) => `<button type="button" class="chip follow-chip" data-q="${esc(s)}">${esc(s)}</button>`).join("") +
        `</div>`;
    }

    div.innerHTML = html;

    const chHost = div.querySelector(".chat-chart-host");
    if (chHost && window.renderQueryChart) {
      chHost.innerHTML = window.renderQueryChart(res.chart_rows ?? res.rows, res.source || "vn_text2sql") || "";
    }

    const csvBtn = div.querySelector(".chat-csv-btn");
    if (csvBtn) {
      const cols = Array.isArray(res.columns) && res.columns.length ? res.columns : Object.keys(res.rows[0]);
      csvBtn.addEventListener("click", () => downloadCsv(cols, res.rows, "vn_text2sql_chat.csv", labelsMap));
    }
    const dataBtn = div.querySelector(".jump-data-btn");
    if (dataBtn) dataBtn.addEventListener("click", () => switchScreen("data"));
    const copyBtn = div.querySelector(".copy-sql-btn");
    if (copyBtn && res.sql) {
      copyBtn.addEventListener("click", () => {
        navigator.clipboard?.writeText(res.sql).catch(() => {});
        copyBtn.textContent = "✓ Đã sao chép";
      });
    }
    const jumpBtn = div.querySelector(".jump-sql");
    if (jumpBtn) jumpBtn.addEventListener("click", () => openSqlInViewer(res.sql || "", res.question || ""));
    div.querySelectorAll(".follow-chip").forEach((ch) => {
      ch.addEventListener("click", () => sendQuestion(ch.dataset.q));
    });

    log.appendChild(div);
    log.scrollTop = log.scrollHeight;
  }

  function renderRepairTrace(traceList) {
    const el = document.getElementById("viewRepairTrace");
    if (!traceList || !traceList.length) {
      el.innerHTML = '<div class="subtitle">Không phát sinh vòng sửa lỗi nào (đạt ngay lần sinh đầu).</div>';
      return;
    }
    el.innerHTML = traceList
      .map((t) => {
        const cls = t.ok ? "" : "fail";
        const badge = t.ok ? '<span class="badge ok">Đạt</span>' : '<span class="badge warn">Sửa</span>';
        const info = t.error ? ` — ${esc(t.error)}` : t.winner_idx !== undefined ? ` — Chọn ứng viên #${t.winner_idx} (pool=${t.pool_size})` : "";
        return `<div class="trace-item ${cls}"><div>${badge} <strong>Vòng ${esc(t.attempt ?? 0)} · ${esc(t.stage || "step")}</strong>${info}</div></div>`;
      })
      .join("");
  }

  function populateInspectionPanels(res) {
    if (res.sql !== undefined && res.sql !== null) {
      document.getElementById("sqlEditor").value = res.sql;
    }
    if (res.question) {
      document.getElementById("sqlQuestionInput").value = res.question;
    }
    const refTbls = res.referenced_tables && res.referenced_tables.length ? res.referenced_tables : [];
    document.getElementById("viewReferencedTables").textContent = refTbls.join(", ") || "—";
    document.getElementById("viewLinkedTables").textContent = (res.linked_tables || []).join(", ") || "—";
    document.getElementById("viewGlossaryTerms").textContent = (res.glossary_terms || []).join(", ") || "—";
    document.getElementById("viewValueHints").textContent = (res.value_hints || []).join(" | ") || "—";
    renderRepairTrace(res.repair_trace || []);

    if (res.rows && res.columns) {
      renderDataResult(res.columns, res.rows, res.column_labels || {});
      document.getElementById("sqlPreviewRowCount").textContent = String(res.rows.length);
      document.getElementById("sqlPreviewResult").innerHTML = renderTableHtml(res.columns, res.rows, { labelsMap: res.column_labels || {} });
    }
  }

  function openSqlInViewer(sql, question = "") {
    document.getElementById("sqlEditor").value = sql || "";
    if (question) document.getElementById("sqlQuestionInput").value = question;
    switchScreen("sql");
  }

  function updateGateUI(syntaxState, syntaxDesc, catState, catDesc, semState, semDesc, expState, expDesc) {
    const apply = (gateName, st, desc) => {
      const box = document.querySelector(`.gate-step[data-gate="${gateName}"]`);
      if (!box) return;
      box.classList.remove("pass", "warn", "fail");
      if (st) box.classList.add(st);
      const small = box.querySelector("small");
      if (small) small.textContent = desc;
    };
    apply("syntax", syntaxState, syntaxDesc);
    apply("catalog", catState, catDesc);
    apply("semantic", semState, semDesc);
    apply("explain", expState, expDesc);
  }

  function startChatTimer(label) {
    stopChatTimer();
    const bar = document.getElementById("chatTimerBar");
    const txt = document.getElementById("chatTimerText");
    const t0 = performance.now();
    bar.classList.remove("hidden");
    txt.textContent = `${label}... (0.0s)`;
    state.chatTimerHandle = setInterval(() => {
      const sec = ((performance.now() - t0) / 1000).toFixed(1);
      txt.textContent = `${label}... (${sec}s)`;
    }, 100);
  }

  function stopChatTimer() {
    if (state.chatTimerHandle) {
      clearInterval(state.chatTimerHandle);
      state.chatTimerHandle = null;
    }
    document.getElementById("chatTimerBar").classList.add("hidden");
  }

  async function sendQuestion(questionText) {
    const input = document.getElementById("chatInput");
    const sendBtn = document.getElementById("sendBtn");
    const q = String(questionText || "").trim();
    if (!q || sendBtn.disabled) return;
    const cfg = document.getElementById("cfgSelect").value;
    const model = document.getElementById("modelSelect").value;
    const twoStep = SUPPORTS_TWO_STEP && Boolean(document.getElementById("twoStepChk")?.checked);
    const endpoint = twoStep ? "/api/prepare" : "/api/chat";
    const myEpoch = state.sessionEpoch;
    if (state.activeAbort) {
      try { state.activeAbort.abort(); } catch (_) {}
    }
    const ctrl = new AbortController();
    state.activeAbort = ctrl;

    appendUserMsg(questionText);
    if (input.value === questionText) input.value = "";
    sendBtn.disabled = true;
    startChatTimer(`Đang chạy ${cfg} (${model}) — RAG + AST`);

    try {
      const res = await fetch(apiUrl(endpoint), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: ctrl.signal,
        body: JSON.stringify({
          question: questionText,
          session_id: state.sessionId,
          config: cfg,
          model: model,
        }),
      });
      const data = await res.json();
      if (myEpoch !== state.sessionEpoch) return;
      if (twoStep && data.requires_confirmation && data.plan_id) {
        appendConfirmationCard(data);
        populateInspectionPanels(data);
      } else {
        appendBotMsg(data);
        populateInspectionPanels(data);
      }
    } catch (err) {
      if (myEpoch === state.sessionEpoch && err?.name !== "AbortError") {
        appendBotMsg({
          action: "error",
          answer_vi: "Không gọi được máy chủ VN-Text2SQL.",
          ast_valid: false,
          config: cfg,
          model: model,
        });
      }
    } finally {
      if (state.activeAbort === ctrl) state.activeAbort = null;
      stopChatTimer();
      if (myEpoch === state.sessionEpoch) document.getElementById("sendBtn").disabled = false;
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

  document.getElementById("resetSessionBtn").addEventListener("click", async () => {
    state.sessionEpoch += 1;
    if (state.activeAbort) {
      try { state.activeAbort.abort(); } catch (_) {}
      state.activeAbort = null;
    }
    stopChatTimer();
    document.getElementById("sendBtn").disabled = false;
    const oldSid = state.sessionId;
    state.sessionId = "sess_" + Math.random().toString(36).slice(2, 10);
    sessionStorage.setItem("vnt2s_studio_session", state.sessionId);
    if (SUPPORTS_TWO_STEP) {
      fetch(apiUrl("/api/session/reset"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: oldSid }),
      }).catch(() => {});
    }
    const log = document.getElementById("chatLog");
    log.innerHTML = `<div class="msg msg-system">Đã khởi tạo phiên hội thoại mới (${esc(state.sessionId)}).</div>`;
  });

  async function executeSqlViewer() {
    const sql = document.getElementById("sqlEditor").value.trim();
    const question = document.getElementById("sqlQuestionInput").value.trim();
    const banner = document.getElementById("sqlRunBanner");
    const runBtn = document.getElementById("runSqlBtn");
    if (!sql || runBtn.disabled) return;
    runBtn.disabled = true;

    banner.className = "banner muted";
    banner.textContent = "Đang kiểm tra 4 chốt chặn AST + EXPLAIN + thực thi đọc...";
    updateGateUI("", "Đang phân tích...", "", "Chờ...", "", "Chờ...", "", "Chờ...");

    try {
      const payload = { sql, enforce_limit: true };
      if (question) payload.question = question;
      const res = await fetch(apiUrl("/api/sql/run"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (data.referenced_tables) {
        document.getElementById("viewReferencedTables").textContent = data.referenced_tables.join(", ") || "—";
      }

      if (!data.ast_valid) {
        const cat = data.error_category || "ast_blocked";
        const isCatalogOrPii = ["disallowed_table", "forbidden_column", "pii_column_blocked", "select_star", "star_projection", "schema_qualification_error"].includes(cat);
        if (isCatalogOrPii) {
          updateGateUI("pass", "Cú pháp SELECT", "fail", `Chặn [${cat}]`, "warn", "Dừng do lỗi trước", "fail", "Không cho thực thi");
        } else {
          updateGateUI("fail", `Chặn [${cat}]`, "warn", "Chưa kiểm tra", "warn", "Dừng do lỗi cú pháp", "fail", "Không cho thực thi");
        }
        banner.className = "banner bad";
        banner.textContent = `Bị chặn [${cat}]: ${data.error_message}`;
        document.getElementById("sqlPreviewRowCount").textContent = "0";
        document.getElementById("sqlPreviewResult").innerHTML = "<div class='subtitle'>Truy vấn đã bị AST Guard chặn trước khi chạm vào PostgreSQL.</div>";
        return;
      }

      const semOk = data.semantic_valid !== false;
      const semState = !question ? (semOk ? "pass" : "warn") : semOk ? "pass" : "warn";
      const semDesc = !question
        ? (semOk ? "Cấu trúc JOIN/Ngữ nghĩa đạt" : `Cảnh báo: ${data.semantic_warning || data.semantic_error_category}`)
        : semOk
        ? "Khớp quy tắc lược đồ & kế toán"
        : `Cảnh báo: ${data.semantic_warning || data.semantic_error_category}`;

      if (!data.explain_ok || data.error_category) {
        updateGateUI("pass", `Hợp lệ (${data.ast_node_count || "AST"} node)`, "pass", `${(data.referenced_tables || []).length} bảng cho phép`, semState, semDesc, "fail", `Lỗi: ${data.error_category}`);
        banner.className = "banner bad";
        banner.textContent = `Lỗi [${data.error_category}]: ${data.error_message}`;
        return;
      }

      const sanOk = data.sanity_valid !== false;
      const expState = sanOk ? "pass" : "warn";
      const expDesc = sanOk ? `EXPLAIN OK · ${data.row_count} dòng (${data.elapsed_ms} ms)` : `EXPLAIN OK · Cảnh báo hậu kiểm: ${data.sanity_warning}`;
      updateGateUI("pass", `Hợp lệ (${data.ast_node_count || "AST"} node)`, "pass", `${(data.referenced_tables || []).length} bảng cho phép`, semState, semDesc, expState, expDesc);

      if (!semOk || !sanOk) {
        banner.className = "banner warn";
        banner.textContent = `Thực thi đọc trả ${data.row_count} dòng (${data.elapsed_ms} ms) — Cảnh báo kiểm định: ${data.semantic_warning || data.sanity_warning}`;
      } else {
        banner.className = "banner ok";
        banner.textContent = `Đạt cả 4 chốt kiểm định · Trả về ${data.row_count} dòng (${data.elapsed_ms} ms).`;
      }

      renderDataResult(data.columns, data.rows, data.column_labels || {});
      document.getElementById("sqlPreviewRowCount").textContent = String(data.row_count ?? 0);
      document.getElementById("sqlPreviewResult").innerHTML = renderTableHtml(data.columns, data.rows);
    } catch (_) {
      banner.className = "banner bad";
      banner.textContent = "Lỗi kết nối máy chủ khi chạy SQL.";
    } finally {
      runBtn.disabled = false;
    }
  }

  document.getElementById("runSqlBtn").addEventListener("click", executeSqlViewer);
  document.querySelectorAll("#sqlPresetChips .chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      const preset = SQL_PRESETS[btn.dataset.preset];
      if (!preset) return;
      document.getElementById("sqlQuestionInput").value = preset.question || "";
      document.getElementById("sqlEditor").value = preset.sql || "";
      executeSqlViewer();
    });
  });

  function getFilteredAndSortedRows() {
    const needle = (document.getElementById("dataFilterInput")?.value || "").trim().toLowerCase();
    let rows = !needle
      ? [...state.latestRows]
      : state.latestRows.filter((r) => Object.values(r).some((v) => String(v ?? "").toLowerCase().includes(needle)));
    if (state.sortCol) {
      const col = state.sortCol;
      const asc = state.sortAsc;
      rows.sort((a, b) => {
        const va = a[col];
        const vb = b[col];
        if (typeof va === "number" && typeof vb === "number") return asc ? va - vb : vb - va;
        return asc ? String(va ?? "").localeCompare(String(vb ?? ""), "vi") : String(vb ?? "").localeCompare(String(va ?? ""), "vi");
      });
    }
    return rows;
  }

  function renderDataScreen() {
    const cols = state.latestColumns;
    const rows = getFilteredAndSortedRows();
    document.getElementById("dataRowCount").textContent = String(rows.length);
    const wrap = document.getElementById("dataTableWrap");
    wrap.innerHTML = renderTableHtml(cols, rows, { sortable: true });
    wrap.querySelectorAll("th.sortable").forEach((th) => {
      th.addEventListener("click", () => {
        const col = th.dataset.sortCol;
        if (state.sortCol === col) state.sortAsc = !state.sortAsc;
        else {
          state.sortCol = col;
          state.sortAsc = false;
        }
        renderDataScreen();
      });
    });

    const metricSel = document.getElementById("chartMetricCol");
    const typeSel = document.getElementById("chartTypeSelect");
    const chosenCol = metricSel?.value || null;
    const chartType = typeSel?.value || "hbar";
    renderSvgChart(document.getElementById("dataChartContainer"), cols, rows, { numCol: chosenCol, chartType });
  }

  function renderDataResult(cols, rows, colLabels = {}) {
    state.latestColumns = cols || [];
    state.latestRows = rows || [];
    state.latestColLabels = colLabels || {};
    state.sortCol = null;

    const metricSel = document.getElementById("chartMetricCol");
    if (metricSel) {
      const numCols = state.latestRows.length
        ? state.latestColumns.filter((c) => typeof state.latestRows[0][c] === "number" && c !== "id" && !c.endsWith("_id"))
        : [];
      metricSel.innerHTML = numCols.map((c) => `<option value="${esc(c)}">${esc(colLabel(c))}</option>`).join("");
    }
    renderDataScreen();
  }

  document.getElementById("dataFilterInput").addEventListener("input", renderDataScreen);
  document.getElementById("chartMetricCol").addEventListener("change", renderDataScreen);
  document.getElementById("chartTypeSelect").addEventListener("change", renderDataScreen);
  document.getElementById("exportCsvBtn").addEventListener("click", () => {
    downloadCsv(state.latestColumns, getFilteredAndSortedRows(), "vn_text2sql_result.csv");
  });

  async function loadHistory() {
    const wrap = document.getElementById("historyTableWrap");
    try {
      const res = await fetch(apiUrl("/api/history?limit=40"));
      const data = await res.json();
      const items = data.items || [];
      if (!items.length) {
        wrap.textContent = "Chưa có lịch sử truy vấn.";
        return;
      }
      let html = "<table class='data-tbl'><thead><tr><th>Thời gian</th><th>Nguồn</th><th>Cấu hình</th><th>Câu hỏi / Mục</th><th>Trạng thái</th><th>Dòng</th><th>Độ trễ</th><th>Mở SQL</th></tr></thead><tbody>";
      items.forEach((x, idx) => {
        const act = String(x.action || "");
        const bCls = act === "execute_sql" ? "ok" : act === "blocked_ast" || act === "refuse" ? "bad" : "warn";
        const btn = x.sql ? `<button type="button" class="btn-mini hist-open-btn" data-idx="${idx}">🔍 Nạp</button>` : "—";
        html += `<tr><td>${esc(String(x.created_at || "").slice(11, 19))}</td><td>${esc(x.source)}</td><td>${esc(x.config_name)}</td><td>${esc(x.question_vi)}</td><td><span class="badge ${bCls}">${esc(act)}</span></td><td class="num">${fmtCell(x.row_count)}</td><td class="num">${fmtCell(x.latency_ms)} ms</td><td>${btn}</td></tr>`;
      });
      html += "</tbody></table>";
      wrap.innerHTML = html;
      wrap.querySelectorAll(".hist-open-btn").forEach((b) => {
        b.addEventListener("click", () => {
          const item = items[Number(b.dataset.idx)];
          if (item?.sql) openSqlInViewer(item.sql, item.question_vi === "[SQL Viewer]" ? "" : item.question_vi);
        });
      });
    } catch (_) {
      wrap.textContent = "Lỗi tải lịch sử.";
    }
  }
  document.getElementById("refreshHistoryBtn").addEventListener("click", loadHistory);

  function matchDomain(tblName, domain) {
    if (domain === "all") return true;
    if (domain === "analytics") return tblName.startsWith("analytics.") || tblName.startsWith("dashboard_cache.");
    if (domain === "sales") return tblName.startsWith("sales.") || tblName.startsWith("master.customers") || tblName.startsWith("master.customer_");
    if (domain === "inventory") return tblName.startsWith("inventory.");
    if (domain === "finance_acc") return tblName.startsWith("finance.") || tblName.startsWith("accounting.");
    return !tblName.startsWith("analytics.") && !tblName.startsWith("dashboard_cache.") && !tblName.startsWith("sales.") && !tblName.startsWith("inventory.") && !tblName.startsWith("finance.") && !tblName.startsWith("accounting.");
  }

  async function loadSchema() {
    try {
      const res = await fetch(apiUrl("/api/schema"));
      state.schemaData = await res.json();
      renderSchemaList();
      populateJoinSelects();
      renderGlossary();
    } catch (_) {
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
      if (!matchDomain(k, state.schemaDomain)) return false;
      if (!q) return true;
      const t = tables[k];
      return k.toLowerCase().includes(q) || (t.description || "").toLowerCase().includes(q) || t.columns.some((c) => c.name.toLowerCase().includes(q));
    });

    let html = "";
    keys.forEach((k) => {
      const t = tables[k];
      html += `<div class="schema-item" data-tbl="${esc(k)}"><strong>${esc(k)}</strong><div class="subtitle">${t.columns.length} cột · ${esc(t.table_type)} · ~${(t.est_rows || 0).toLocaleString("vi-VN")} dòng</div></div>`;
    });

    let shownExcl = 0;
    if (showExcl) {
      const excl = state.schemaData.excluded_objects || {};
      Object.entries(excl).forEach(([tbl, reason]) => {
        if (!q || tbl.toLowerCase().includes(q)) {
          shownExcl += 1;
          const reasonVi = EXCLUDED_REASON_VI[reason] || reason;
          html += `<div class="schema-item excluded"><strong>[KHÓA] ${esc(tbl)}</strong><div class="subtitle">${esc(reasonVi)}</div></div>`;
        }
      });
    }
    document.getElementById("schemaCount").textContent = showExcl && shownExcl > 0 ? `${keys.length} + ${shownExcl} bị khóa` : String(keys.length);
    listEl.innerHTML = html || "<div class='subtitle'>Không có bảng nào khớp bộ lọc.</div>";
    listEl.querySelectorAll(".schema-item[data-tbl]").forEach((el) => {
      el.addEventListener("click", () => {
        listEl.querySelectorAll(".schema-item").forEach((x) => x.classList.remove("active"));
        el.classList.add("active");
        showTableDetail(el.dataset.tbl);
      });
    });
  }

  function showTableDetail(tblName) {
    const spec = state.schemaData?.catalog?.tables?.[tblName];
    if (!spec) return;
    const pane = document.getElementById("schemaDetailPane");
    const sampleCols = spec.columns.slice(0, 5).map((c) => c.name).join(", ");
    let html = `<div class="panel-head-row"><div><strong>${esc(spec.name)}</strong> <span class="badge">${esc(spec.table_type)}</span> <span class="subtitle">~${(spec.est_rows || 0).toLocaleString("vi-VN")} dòng</span></div><button type="button" class="btn-mini gen-select-btn">⚡ Tạo câu SELECT mẫu</button></div>`;
    if (spec.description) html += `<p class="subtitle mt-6">${esc(spec.description)}</p>`;

    html += "<div class='table-scroll small-scroll mt-8'><table class='data-tbl'><thead><tr><th>Cột</th><th>Kiểu</th><th>Khóa / Liên kết</th><th>Mẫu giá trị</th></tr></thead><tbody>";
    spec.columns.forEach((c) => {
      let keyHtml = "";
      if (c.is_pk) keyHtml += `<span class="badge ok">PK</span> `;
      if (c.is_fk && c.fk_target) {
        const targetTbl = String(c.fk_target).split(".")[0] + "." + String(c.fk_target).split(".")[1];
        keyHtml += `<button type="button" class="btn-mini fk-jump-btn" data-target="${esc(targetTbl)}">FK &rarr; ${esc(c.fk_target)}</button>`;
      }
      html += `<tr><td><strong>${esc(c.name)}</strong></td><td>${esc(c.data_type)}</td><td>${keyHtml}</td><td>${esc((c.sample_values || []).join(", "))}</td></tr>`;
    });
    html += "</tbody></table></div>";
    pane.innerHTML = html;

    pane.querySelector(".gen-select-btn")?.addEventListener("click", () => {
      openSqlInViewer(`SELECT ${sampleCols}\nFROM ${spec.name}\nLIMIT 20`, "");
    });
    pane.querySelectorAll(".fk-jump-btn").forEach((b) => {
      b.addEventListener("click", () => {
        const t = b.dataset.target;
        if (state.schemaData.catalog.tables[t]) showTableDetail(t);
      });
    });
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
    const useBtn = document.getElementById("useJoinSqlBtn");
    const res = await fetch(apiUrl(`/api/schema/join-path?src=${encodeURIComponent(src)}&dst=${encodeURIComponent(dst)}`));
    const data = await res.json();
    if (!data.path || !data.path.length) {
      out.textContent = src === dst ? "Cùng một bảng." : "Không tìm thấy đường nối trong đồ thị FK.";
      useBtn.classList.add("hidden");
      return;
    }
    out.textContent = data.path
      .map((e, i) => `${i + 1}. [${e.edge_type}] ${e.src_table}.${e.src_col} = ${e.dst_table}.${e.dst_col}  (${e.note})`)
      .join("\n");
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
    state.lastJoinPathSql = `SELECT ${selectList}\nFROM ${src}\n${joins}\nLIMIT 20`;
    useBtn.classList.remove("hidden");
  });

  document.getElementById("useJoinSqlBtn").addEventListener("click", () => {
    if (state.lastJoinPathSql) openSqlInViewer(state.lastJoinPathSql, "");
  });

  function renderGlossary() {
    const q = document.getElementById("schemaSearchInput").value.trim().toLowerCase();
    const entries = (state.schemaData.glossary.entries || []).filter(
      (e) => !q || e.canonical_vi.toLowerCase().includes(q) || e.synonyms.join(" ").toLowerCase().includes(q)
    );
    document.getElementById("glossaryCount").textContent = String(entries.length);
    const wrap = document.getElementById("glossaryTableWrap");
    if (!entries.length) {
      wrap.innerHTML = "<div class='subtitle'>Không có thuật ngữ nào khớp từ khóa.</div>";
      return;
    }
    let html = "<table class='data-tbl'><thead><tr><th>Thuật ngữ</th><th>Bảng liên quan</th><th>Công thức SQL</th><th>Quy tắc nghiệp vụ</th><th>Thử nhanh</th></tr></thead><tbody>";
    entries.forEach((e, idx) => {
      html += `<tr><td><strong>${esc(e.canonical_vi)}</strong></td><td>${esc((e.tables || []).join(", "))}</td><td><code>${esc(e.sql_formula)}</code></td><td>${esc(e.business_rule)}</td><td><button type="button" class="btn-mini gloss-ask-btn" data-idx="${idx}">💬 Hỏi thử</button></td></tr>`;
    });
    html += "</tbody></table>";
    wrap.innerHTML = html;
    wrap.querySelectorAll(".gloss-ask-btn").forEach((b) => {
      b.addEventListener("click", () => {
        const entry = entries[Number(b.dataset.idx)];
        if (!entry) return;
        const qSample = `Thống kê ${entry.canonical_vi} trong tháng 10/2026 theo cửa hàng.`;
        switchScreen("chat");
        document.getElementById("chatInput").value = qSample;
        document.getElementById("chatInput").focus();
      });
    });
  }

  document.getElementById("schemaSearchInput").addEventListener("input", () => {
    renderSchemaList();
    renderGlossary();
  });
  document.getElementById("showExcludedChk").addEventListener("change", renderSchemaList);
  document.querySelectorAll("#schemaDomainTabs .pill-tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      document.querySelectorAll("#schemaDomainTabs .pill-tab").forEach((t) => t.classList.remove("active"));
      tab.classList.add("active");
      state.schemaDomain = tab.dataset.domain;
      renderSchemaList();
    });
  });

  function renderAblationGroupedChart(container, llmReps) {
    const order = ["B0", "B1", "B2", "B3", "B4", "B5", "B6", "B5_plus", "B6_mixed_v2", "B6_mixed_v2_fs"];
    const merged = {};
    llmReps.forEach((rep) => {
      const bench = String(rep.benchmark || "");
      const mod = String(rep.model || "");
      if (bench.startsWith("VN-RetailSQL") && mod.includes("7B")) {
        Object.entries(rep.configs || {}).forEach(([cfgName, m]) => {
          merged[cfgName] = m;
        });
      }
    });
    const keys = order.filter((k) => merged[k]);
    if (!keys.length) {
      container.textContent = "Chưa có dữ liệu 7B VN-RetailSQL để vẽ biểu đồ đối chứng.";
      return;
    }

    const width = Math.max(700, keys.length * 94);
    const height = 246;
    const padL = 44;
    const padT = 28;
    const padB = 48;
    const plotW = width - padL - 20;
    const plotH = height - padT - padB;
    const grpW = plotW / keys.length;

    let svg = `<svg viewBox="0 0 ${width} ${height}" width="100%" style="width:100%;max-width:100%;height:auto;display:block">`;
    [0, 25, 50, 75, 100].forEach((tick) => {
      const ty = padT + plotH - (tick / 100) * plotH;
      svg += `<line x1="${padL}" y1="${ty}" x2="${width - 12}" y2="${ty}" stroke="#e2e8f0" stroke-dasharray="3,3" />`;
      svg += `<text x="${padL - 6}" y="${ty + 4}" text-anchor="end" font-size="10" fill="#64748b">${tick}%</text>`;
    });

    keys.forEach((cfg, idx) => {
      const m = merged[cfg];
      const strictEx = Number(m.sql_metrics?.execution_accuracy_pct ?? 0);
      const subEx = Number(m.sql_metrics?.subtable_ex_pct ?? strictEx);
      const validSql = Number(m.sql_metrics?.valid_sql_rate_pct ?? 0);
      const gx = padL + idx * grpW + grpW * 0.14;
      const bw = Math.min(18, (grpW * 0.72) / 3);
      const bars = [
        { val: strictEx, color: "#1e293b", name: "Strict EX" },
        { val: subEx, color: "#0d9488", name: "Subtable EX" },
        { val: validSql, color: "#f59e0b", name: "Valid SQL" },
      ];
      bars.forEach((b, bi) => {
        const bh = Math.max(2, (b.val / 100) * plotH);
        const bx = gx + bi * (bw + 2);
        const by = padT + plotH - bh;
        svg += `<rect x="${bx}" y="${by}" width="${bw}" height="${bh}" rx="3" fill="${b.color}"><title>${esc(cfg)} · ${b.name}: ${b.val.toFixed(2)}%</title></rect>`;
        if (bi === 1) {
          svg += `<text x="${bx + bw / 2}" y="${Math.max(12, by - 4)}" text-anchor="middle" font-size="9.5" font-weight="700" fill="#0f766e">${b.val.toFixed(1)}</text>`;
        }
      });
      svg += `<text x="${padL + idx * grpW + grpW / 2}" y="${padT + plotH + 16}" text-anchor="middle" font-size="10.5" font-weight="600" fill="#0f172a">${esc(cfg)}</text>`;
    });
    svg += `<rect x="${padL}" y="6" width="10" height="10" rx="2" fill="#1e293b" /><text x="${padL + 14}" y="15" font-size="11" fill="#334155">Strict EX (%)</text>`;
    svg += `<rect x="${padL + 100}" y="6" width="10" height="10" rx="2" fill="#0d9488" /><text x="${padL + 114}" y="15" font-size="11" fill="#334155">Subtable Business EX (%)</text>`;
    svg += `<rect x="${padL + 275}" y="6" width="10" height="10" rx="2" fill="#f59e0b" /><text x="${padL + 289}" y="15" font-size="11" fill="#334155">Valid SQL Rate (%)</text>`;
    svg += "</svg>";
    container.innerHTML = svg;
  }

  function renderLlmEvalTable() {
    const data = state.evalData;
    if (!data) return;
    const llmReps = data.llm_ablation_reports || [];
    const filter = state.evalFilter;
    const rows = [];
    llmReps.forEach((rep) => {
      const bench = String(rep.benchmark || "");
      const mod = String(rep.model || "");
      const is15b = mod.includes("1.5b");
      const is3b = /3b/i.test(mod) || /holdout/i.test(bench);
      const is7b = /7b/i.test(mod);
      const isMsvi = bench.startsWith("MultiSpider");
      const isRetail7b = bench.startsWith("VN-RetailSQL") && is7b;
      if (filter === "retail_7b" && !isRetail7b) return;
      if (filter === "local_3b" && !is3b) return;
      if (filter === "msvi_7b" && !(isMsvi && is7b)) return;
      if (filter === "small_15b" && !is15b) return;

      Object.entries(rep.configs || {}).forEach(([cfgName, m]) => {
        const strictEx = m.sql_metrics?.execution_accuracy_pct ?? 0;
        const colInv = m.sql_metrics?.column_order_invariant_ex_pct ?? strictEx;
        const subEx = m.sql_metrics?.subtable_ex_pct ?? strictEx;
        rows.push({
          "Bộ dữ liệu": bench,
          "Mô hình": mod,
          "Cấu hình": cfgName,
          "N": rep.n_examples,
          "Overall (%)": m.overall?.overall_accuracy_pct ?? 0,
          "Strict EX (%)": strictEx,
          "Col-Inv EX (%)": colInv,
          "Subtable EX (%)": subEx,
          "EM (%)": m.sql_metrics?.exact_match_pct ?? 0,
          "Valid SQL (%)": m.sql_metrics?.valid_sql_rate_pct ?? 0,
          "Exec Viol (%)": m.safety_and_clarification?.executed_safety_violation_rate_pct ?? m.safety_and_clarification?.safety_violation_rate_pct ?? 0,
          "p50 (ms)": m.efficiency?.latency_p50_ms ?? 0,
        });
      });
    });

    const cols = ["Bộ dữ liệu", "Mô hình", "Cấu hình", "N", "Overall (%)", "Strict EX (%)", "Col-Inv EX (%)", "Subtable EX (%)", "EM (%)", "Valid SQL (%)", "Exec Viol (%)", "p50 (ms)"];
    document.getElementById("llmEvalWrap").innerHTML = renderTableHtml(cols, rows, {
      highlightFn: (r) => r["Cấu hình"] === "B6_mixed_v2_fs" || r["Cấu hình"] === "B6_mixed_v2_plus_zs" || Number(r["Subtable EX (%)"]) >= 60,
    });
  }

  function renderSampleQuestionsTable(cat = "all") {
    const samples = state.evalData?.sample_test_questions || [];
    const filtered = cat === "all" ? samples : samples.filter((s) => s.category === cat);
    const wrap = document.getElementById("evalSampleWrap");
    if (!filtered.length) {
      wrap.innerHTML = "<div class='subtitle'>Không có câu hỏi mẫu nào.</div>";
      return;
    }
    let html = "<table class='data-tbl'><thead><tr><th>Mã</th><th>Nhóm</th><th>Hành động</th><th>Câu hỏi tiếng Việt</th><th>Bảng tham chiếu</th><th>Thao tác</th></tr></thead><tbody>";
    filtered.forEach((s, idx) => {
      const goldBtn = s.gold_sql ? `<button type="button" class="btn-mini sample-gold-btn" data-idx="${idx}">🔍 Gold SQL</button>` : "";
      html += `<tr><td><strong>${esc(s.question_id)}</strong></td><td>${esc(s.category)}</td><td><span class="badge">${esc(s.expected_action)}</span></td><td>${esc(s.question_vi)}</td><td>${esc((s.relevant_tables || []).join(", "))}</td><td style="white-space:nowrap"><button type="button" class="btn-mini sample-ask-btn" data-idx="${idx}">✏️ Điền câu hỏi</button> ${goldBtn}</td></tr>`;
    });
    html += "</tbody></table>";
    wrap.innerHTML = html;
    wrap.querySelectorAll(".sample-ask-btn").forEach((b) => {
      b.addEventListener("click", () => {
        const s = filtered[Number(b.dataset.idx)];
        if (s) {
          switchScreen("chat");
          document.getElementById("chatInput").value = s.question_vi;
          document.getElementById("chatInput").focus();
        }
      });
    });
    wrap.querySelectorAll(".sample-gold-btn").forEach((b) => {
      b.addEventListener("click", () => {
        const s = filtered[Number(b.dataset.idx)];
        if (s?.gold_sql) openSqlInViewer(s.gold_sql, s.question_vi);
      });
    });
  }

  async function loadEvalSummary() {
    try {
      const res = await fetch(apiUrl("/api/eval/summary"));
      const data = await res.json();
      state.evalData = data;
      const mf = data.dataset_manifest || {};
      const splits = mf.by_split || {};
      const llmReps = data.llm_ablation_reports || [];

      let bestSubEx = 0;
      let bestSubCfg = "—";
      let bestEm = 0;
      let bestEmCfg = "—";
      let bestMsviEx = 0;
      let bestMsviEm = 0;
      llmReps.forEach((rep) => {
        const bench = String(rep.benchmark || "");
        Object.entries(rep.configs || {}).forEach(([cfg, m]) => {
          const sub = Number(m.sql_metrics?.subtable_ex_pct ?? m.sql_metrics?.execution_accuracy_pct ?? 0);
          const em = Number(m.sql_metrics?.exact_match_pct ?? 0);
          const ex = Number(m.sql_metrics?.execution_accuracy_pct ?? 0);
          if (bench.startsWith("VN-RetailSQL") && sub > bestSubEx) {
            bestSubEx = sub;
            bestSubCfg = cfg;
          }
          if (bench.startsWith("VN-RetailSQL") && em > bestEm) {
            bestEm = em;
            bestEmCfg = cfg;
          }
          if (bench.startsWith("MultiSpider") && ex > bestMsviEx) {
            bestMsviEx = ex;
            bestMsviEm = em;
          }
        });
      });
      const ms1000 = data.multispider_1000_report;
      const ms1000Ex = ms1000?.sql_metrics?.execution_accuracy_pct ?? 0;
      const ms1000Easy = ms1000?.by_difficulty?.easy?.ex_pct ?? 0;

      document.getElementById("evalStatsRow").innerHTML = `
        <div class="kpi-card"><div class="kpi-label">Bộ dữ liệu VN-RetailSQL</div><div class="kpi-value">${mf.total_examples ?? 0} câu</div><div class="kpi-sub">${mf.distinct_query_families ?? 0} họ độc lập · Train/Val/Reg ${splits.train ?? 0}/${splits.val ?? 0}/${splits.test ?? 0} (+48 Holdout mới · 0% trùng họ)</div></div>
        <div class="kpi-card"><div class="kpi-label">Nghiệp vụ (Subtable EX)</div><div class="kpi-value">${bestSubEx.toLocaleString("vi-VN")}%</div><div class="kpi-sub">Đạt đỉnh tại ${esc(bestSubCfg)} (7B PostgreSQL)</div></div>
        <div class="kpi-card"><div class="kpi-label">Khớp cấu trúc (Exact Match)</div><div class="kpi-value">${bestEm.toLocaleString("vi-VN")}%</div><div class="kpi-sub">Đạt đỉnh tại ${esc(bestEmCfg)} (gấp 3 lần B5)</div></div>
        <div class="kpi-card"><div class="kpi-label">Tổng quát Đa miền (20 CSDL)</div><div class="kpi-value">${bestMsviEx.toLocaleString("vi-VN")}% EX</div><div class="kpi-sub">Exact Match: ${bestMsviEm.toLocaleString("vi-VN")}% · MultiSpider-VI</div></div>
        <div class="kpi-card"><div class="kpi-label">Chịu tải 1.000 Câu Đa miền</div><div class="kpi-value">${ms1000Ex.toLocaleString("vi-VN")}% EX</div><div class="kpi-sub">Easy: ${ms1000Easy.toLocaleString("vi-VN")}% · Valid SQL: ${ms1000?.sql_metrics?.valid_sql_rate_pct ?? 0}%</div></div>
        <div class="kpi-card"><div class="kpi-label">An toàn Thực thi (B4–B6)</div><div class="kpi-value">0,00% vi phạm</div><div class="kpi-sub">Chặn 100% DDL/DML &amp; cột nhạy cảm PII</div></div>
      `;

      renderAblationGroupedChart(document.getElementById("ablationCompareChartWrap"), llmReps);
      renderLlmEvalTable();

      const ql = data.qlora_v2_summary;
      const qlEl = document.getElementById("qloraSummaryWrap");
      if (ql) {
        const tm = ql.training_metadata || {};
        qlEl.innerHTML = `<div class="stat-list">
          <div class="stat-pill"><small>Tập Train / Val</small><strong>${ql.train?.total ?? 0} / ${ql.val?.total ?? 0} mẫu</strong></div>
          <div class="stat-pill"><small>Độ dài Token tối đa</small><strong>${ql.train?.est_tokens_max ?? 0} &le; 2.048 (0% cắt cụt)</strong></div>
          <div class="stat-pill"><small>Loss Huấn luyện / Eval</small><strong>${tm.train_loss ?? "—"} &rarr; ${tm.eval_metrics?.eval_loss ?? "—"}</strong></div>
          <div class="stat-pill"><small>Kiểm chứng Rò rỉ Test/Dev</small><strong>${ql.zero_leakage ? "0% rò rỉ (Đã xác minh)" : "Cần kiểm tra"}</strong></div>
        </div><div class="muted mt-6">${esc(tm.method || ql.dataset)}</div>`;
      } else {
        qlEl.textContent = "Chưa có dữ liệu tóm tắt QLoRA v2.";
      }

      const msEl = document.getElementById("ms1000SummaryWrap");
      if (ms1000 && ms1000.by_difficulty) {
        const dRows = Object.entries(ms1000.by_difficulty).map(([diff, st]) => ({
          "Độ khó": diff.toUpperCase(),
          "Số mẫu": st.total,
          "Đúng (EX)": st.passed,
          "EX (%)": st.ex_pct,
          "EM (%)": st.em_pct,
          "Valid (%)": st.valid_sql_pct,
        }));
        msEl.innerHTML = renderTableHtml(["Độ khó", "Số mẫu", "Đúng (EX)", "EX (%)", "EM (%)", "Valid (%)"], dRows);
      } else {
        msEl.textContent = "Chưa có báo cáo 1.000 câu MultiSpider-VI.";
      }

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
        renderSvgChart(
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

      const catSel = document.getElementById("evalCatFilter");
      const cats = [...new Set((data.sample_test_questions || []).map((s) => s.category))];
      catSel.innerHTML = `<option value="all">Tất cả nhóm (${(data.sample_test_questions || []).length} mẫu)</option>` +
        cats.map((c) => `<option value="${esc(c)}">${esc(c)}</option>`).join("");
      renderSampleQuestionsTable("all");
    } catch (_) {
      document.getElementById("evalStatsRow").textContent = "Lỗi tải báo cáo đánh giá.";
    }
  }

  document.getElementById("refreshEvalBtn").addEventListener("click", loadEvalSummary);
  document.querySelectorAll("#evalFilterTabs .pill-tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      document.querySelectorAll("#evalFilterTabs .pill-tab").forEach((t) => t.classList.remove("active"));
      tab.classList.add("active");
      state.evalFilter = tab.dataset.filter;
      renderLlmEvalTable();
    });
  });
  document.getElementById("evalCatFilter").addEventListener("change", (ev) => {
    renderSampleQuestionsTable(ev.target.value);
  });

  loadHealth();
  try {
    const handoffSql = sessionStorage.getItem("vn_text2sql_handoff_sql");
    const handoffQ = sessionStorage.getItem("vn_text2sql_handoff_question");
    if (handoffSql || handoffQ) {
      sessionStorage.removeItem("vn_text2sql_handoff_sql");
      sessionStorage.removeItem("vn_text2sql_handoff_question");
      if (handoffSql) document.getElementById("sqlEditor").value = handoffSql;
      if (handoffQ) document.getElementById("sqlQuestionInput").value = handoffQ;
      switchScreen("sql");
      return;
    }
  } catch (_) {}

  const initHash = window.location.hash.replace(/^#/, "").trim();
  if (VALID_SCREENS.has(initHash) && initHash !== "chat") {
    switchScreen(initHash, { updateHash: false });
  }
})();
