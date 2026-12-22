/* Interactive, CSP-safe, zero-CDN SVG Chart Suite for VN-Text2SQL (5 chart types + PNG export). */
(() => {
  const esc = (value) => String(value ?? "—").replace(/[&<>"']/g, (ch) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));
  const fmt = (value, maxFrac = 2) => new Intl.NumberFormat("vi-VN", { maximumFractionDigits: maxFrac }).format(value);

  const DEFAULT_LABELS = {
    day: "Ngày", month: "Tháng", date: "Ngày", week: "Tuần", ending: "Đến ngày", group_name: "Nhóm",
    year: "Năm", quarter: "Quý", period: "Kỳ", hour_of_day: "Khung giờ",
    store: "Cửa hàng", store_name: "Cửa hàng", channel: "Kênh bán", product: "Sản phẩm",
    category: "Ngành hàng", name: "Tên", supplier_name: "Nhà cung cấp", customer: "Khách hàng", employee: "Nhân viên",
    account_code: "Mã tài khoản", balance: "Số dư",
    net_sales: "Doanh thu thuần", net_revenue: "Doanh thu thuần", revenue: "Doanh thu",
    gross_profit: "Lợi nhuận gộp", cogs: "Giá vốn", cost: "Giá vốn / Nguyên giá", gross_sales: "Doanh thu gộp",
    period_1: "Kỳ 1", period_2: "Kỳ 2", diff_amount: "Chênh lệch",
    growth_pct: "Tăng trưởng (%)", share_pct: "Tỷ trọng (%)", return_rate_pct: "Tỷ lệ trả hàng (%)",
    gross_margin_pct: "Biên LN gộp (%)", net_margin_pct: "Biên LN trước thuế (%)", ebitda_margin_pct: "Biên EBITDA (%)",
    avg_order_value: "Giá trị đơn TB (AOV)", short_units: "SL thiếu hụt", affected_orders: "Đơn bị thiếu",
    overdue_amount: "Quá hạn", delta_po_cost: "Ngân sách tăng thêm", late_rate_pct: "Tỷ lệ giao trễ (%)",
    expenses: "Chi phí hoạt động", profit_before_income_tax: "LN trước thuế", ebitda: "EBITDA cửa hàng",
    direct_expenses: "Chi phí trực tiếp", allocated_expenses: "Chi phí phân bổ",
    opex: "Chi phí vận hành", depreciation: "Khấu hao", payment_fees: "Phí thanh toán",
    bad_debt: "Nợ xấu", shrink_loss: "Hao hụt kho", expiry_loss: "Hủy hết hạn",
    stocktake_loss: "Lệch kiểm kê", total_shrink_loss: "Tổng hao hụt",
    at_risk_value: "Vốn rủi ro", expected_recovery: "Thu hồi dự kiến",
    urgent_po_cost: "PO khẩn cấp", total_po_cost: "Tổng giá trị PO", lot_value: "Giá trị lô",
    net_working_capital: "Vốn lưu động ròng", dio_days: "DIO (ngày)", dso_days: "DSO (ngày)", dpo_days: "DPO (ngày)", ccc_days: "CCC (ngày)",
    clv_90d: "CLV 90 ngày", revenue_at_risk: "Doanh thu rủi ro",
    return_net: "Giá trị trả hàng", return_qty: "SL trả hàng", return_lines: "Số dòng trả",
    available_qty: "Tồn khả dụng", on_hand_qty: "Tồn kho", inventory_value: "Giá trị tồn",
    historical_qty: "Tồn kho lịch sử", historical_value: "Giá trị tồn lịch sử",
    orders: "Số đơn", order_count: "Số đơn", count: "Số lượng", units: "Số lượng",
    units_sold: "SL bán", sold_units: "SL bán ròng", quantity: "Số lượng",
    amount: "Số tiền", total: "Tổng giá trị", net: "Giá trị thuần", tax: "Tiền thuế",
    outstanding: "Còn phải thu / trả", value: "Giá trị", inflow: "Tiền thu vào", outflow: "Tiền chi ra", net_cash: "Dòng tiền ròng",
    forecast: "Dự báo doanh thu", forecast_units: "Lượng bán dự báo",
    low: "Dải dưới", high: "Dải trên", known_in: "Thu đã biết", known_out: "Chi đã biết",
    known_balance: "Số dư nghĩa vụ", trend_balance: "Số dư xu hướng", stress_balance: "Số dư căng thẳng",
  };

  const PREFERRED_DIMS = [
    "day", "month", "date", "ending", "week", "quarter", "year", "period", "hour_of_day",
    "group_name", "store", "store_name", "channel", "category", "product", "supplier_name",
    "customer", "employee", "account_code", "name",
  ];
  const TEMPORAL_SET = new Set(["day", "month", "date", "week", "ending", "occurred_at", "year", "quarter", "period"]);
  const MONEY_RE = /sales|revenue|profit|cogs|cost|amount|cash|balance|value|outstanding|overdue|avg_order_value|delta_po_cost|return_net|expenses|opex|depreciation|fees|bad_debt|loss|recovery|clv|po_cost|ebitda|working_capital|known_in|known_out|inflow|outflow|period_1|period_2|diff_amount|total|tax|net$|^forecast$|^(low|high|asymmetric_low|asymmetric_high)$/i;
  const PALETTE = ["#1f6e52", "#c28b37", "#3b6fa0", "#b85548", "#6d5996", "#2a8c82", "#d97742", "#4b5563"];

  function niceTicks(rawMin, rawMax, targetCount = 5) {
    const rMin = Math.min(0, rawMin);
    const rMax = Math.max(0, rawMax);
    const span = (rMax - rMin) || 1;
    const rough = span / Math.max(2, targetCount - 1);
    const mag = 10 ** Math.floor(Math.log10(rough));
    const norm = rough / mag;
    const mult = norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 2.5 ? 2.5 : norm <= 5 ? 5 : 10;
    const step = mult * mag;
    const min = rMin < 0 ? Math.floor(rMin / step) * step : 0;
    const max = rMax > 0 ? Math.ceil(rMax / step) * step : step;
    const ticks = [];
    for (let v = min; v <= max + step * 1e-6; v += step) ticks.push(Number(v.toFixed(6)));
    return { min, max, ticks };
  }

  function fmtDateLabel(value, colName = "") {
    const text = String(value ?? "");
    if (colName === "hour_of_day" && /^\d+$/.test(text)) return `${text.padStart(2, "0")}:00`;
    if ((colName === "month" || colName === "period") && /^\d{4}-\d{2}(-01)?$/.test(text)) {
      return `T${text.slice(5, 7)}/${text.slice(0, 4)}`;
    }
    if (/^\d{4}-\d{2}-\d{2}/.test(text)) {
      const [y, m, d] = text.slice(0, 10).split("-");
      return `${d}/${m}/${y}`;
    }
    if (/^\d{4}-\d{2}$/.test(text)) {
      const [y, m] = text.split("-");
      return `T${m}/${y}`;
    }
    return text.slice(0, 26);
  }

  function fmtShortVal(val, scale, unit) {
    const v = val / scale;
    const base = fmt(v, Math.abs(v) >= 100 ? 1 : 2);
    return unit ? `${base} ${unit}` : base;
  }

  function prepareDataset(rows, labelsMap = {}) {
    if (!Array.isArray(rows) || rows.length < 2 || rows.length > 100) return null;
    const columns = Object.keys(rows[0] || {});
    const numericDimSet = new Set(["year", "nam", "quarter", "hour_of_day"]);
    const validRows = rows.filter((r) => r && columns.every((k) => k in r));
    if (validRows.length < 2) return null;

    const hasStoreChannel = columns.includes("store") && columns.includes("channel")
      && validRows.every((r) => r.store != null && r.channel != null);

    const x = PREFERRED_DIMS.find((k) =>
      columns.includes(k) && validRows.every((r) => r[k] != null && (typeof r[k] !== "number" || numericDimSet.has(k))))
      || columns.find((k) => validRows.every((r) => r[k] != null && (typeof r[k] !== "number" || numericDimSet.has(k))));
    if (!x) return null;

    let allMeasures = columns.filter((k) =>
      !/^(id|.*_id|line_no|year|nam|hour_of_day|rn|rank)$/i.test(k)
      && validRows.some((r) => typeof r[k] === "number" && Number.isFinite(r[k])));
    if (!allMeasures.length) return null;

    const moneyMeasures = allMeasures.filter((k) => MONEY_RE.test(k));
    const defaultMeasures = (moneyMeasures.length ? moneyMeasures : allMeasures).slice(0, 4);

    let points = validRows.map((r) => {
      const copy = { ...r };
      allMeasures.forEach((k) => {
        if (typeof copy[k] !== "number" || !Number.isFinite(copy[k])) copy[k] = 0;
      });
      if (hasStoreChannel) copy.__label = `${r.store} · ${r.channel}`;
      else if (x === "hour_of_day" && typeof r[x] === "number") copy.__label = `${String(Math.trunc(r[x])).padStart(2, "0")}:00`;
      else if ((x === "year" || x === "nam") && typeof r[x] === "number") copy.__label = String(Math.trunc(r[x]));
      else {
        const rawStr = String(r[x] ?? "");
        const mPur = rawStr.match(/^receipt:purchase:(\d{4})-(\d{2})-(\d{2}):(\d+):(\d+):/);
        const mRet = rawStr.match(/^return:delivery:order:(\d{4})-(\d{2})-(\d{2}):(\d+):/);
        if (mPur) copy.__label = `Nhập ${mPur[3]}/${mPur[2]} (K${mPur[4]}·SP${mPur[5]})`;
        else if (mRet) copy.__label = `Hoàn ${mRet[3]}/${mRet[2]} (#${mRet[4]})`;
        else copy.__label = fmtDateLabel(r[x], x);
      }
      return copy;
    });

    const isTemporal = TEMPORAL_SET.has(x);
    if (isTemporal && points.every((r) => /^\d{4}(-\d{2}(-\d{2})?)?/.test(String(r[x])))) {
      points.sort((a, b) => String(a[x]).localeCompare(String(b[x])));
    }

    let truncated = false;
    if (!isTemporal && points.length > 20) {
      points = points.slice(0, 20);
      truncated = true;
    }

    const labelOf = (k) => labelsMap[k] || DEFAULT_LABELS[k] || k;
    return {
      x,
      hasStoreChannel,
      isTemporal,
      points,
      allMeasures,
      defaultMeasures,
      truncated,
      labelOf,
      title: hasStoreChannel ? "Biểu đồ theo Cửa hàng · Kênh" : `Trực quan hóa theo ${labelOf(x)}`,
      timeRange: isTemporal ? `Kỳ: ${points[0].__label} → ${points[points.length - 1].__label}` : `${points.length} nhóm dữ liệu`,
    };
  }

  function unitScale(points, measures) {
    const rawValues = points.flatMap((r) => measures.map((k) => r[k]));
    const money = measures.some((k) => MONEY_RE.test(k));
    const maxAbs = rawValues.reduce((m, v) => Math.max(m, Math.abs(v)), 0);
    const scale = money ? (maxAbs >= 1e9 ? 1e9 : maxAbs >= 1e6 ? 1e6 : 1) : 1;
    const allDays = !money && measures.every((k) => /_days$/.test(k));
    const allPct = !money && measures.every((k) => /(_pct|_rate|margin|share|growth)$/i.test(k));
    const unit = money ? (scale === 1e9 ? "tỷ VND" : scale === 1e6 ? "triệu VND" : "VND") : allDays ? "ngày" : allPct ? "%" : "";
    return { rawValues, money, scale, unit };
  }

  function buildHBarSvg(ds, measures) {
    const m = measures[0];
    const slice = ds.points.slice(0, 15);
    const { scale, unit } = unitScale(slice, [m]);
    const vals = slice.map((r) => r[m]);
    const totalPos = vals.filter((v) => v > 0).reduce((a, b) => a + b, 0);
    const maxPos = Math.max(0, ...vals);
    const minNeg = Math.min(0, ...vals);
    const span = Math.max(1e-9, maxPos - minNeg);

    const w = 780, left = 205, right = 148, rowH = 30, top = 16;
    const plotW = w - left - right;
    const zeroX = left + (Math.abs(minNeg) / span) * plotW;
    const h = top + slice.length * rowH + 14;

    let inner = `<rect x="${left}" y="${top - 4}" width="${plotW}" height="${slice.length * rowH}" fill="#f8fbf9" rx="6" />`;
    inner += `<line x1="${zeroX}" y1="${top - 4}" x2="${zeroX}" y2="${h - 10}" stroke="#94a3b8" stroke-width="1.2" />`;

    slice.forEach((r, i) => {
      const y = top + i * rowH;
      const val = r[m];
      const bw = Math.max(3, (Math.abs(val) / span) * plotW);
      const bx = val >= 0 ? zeroX : zeroX - bw;
      const color = val < 0 ? "#c94a3c" : (i === 0 ? "#165c43" : PALETTE[0]);
      const rawLbl = String(r.__label);
      const lbl = rawLbl.length > 26 ? rawLbl.slice(0, 25) + "…" : rawLbl;
      const share = totalPos > 0 && val > 0 ? ` (${(val / totalPos * 100).toFixed(1).replace(".", ",")}%)` : "";
      const valTxt = `${fmtShortVal(val, scale, unit)}${share}`;
      inner += `<rect x="${left}" y="${y + 5}" width="${plotW}" height="18" rx="4" fill="#edf4ef" opacity="0.55" />`;
      inner += `<text x="${left - 10}" y="${y + 18}" text-anchor="end" font-size="11.5" font-weight="${i === 0 ? "650" : "500"}" fill="#1f3932"><title>${esc(rawLbl)}</title>${esc(lbl)}</text>`;
      inner += `<rect x="${bx}" y="${y + 5}" width="${bw}" height="18" rx="4" fill="${color}"><title>${esc(rawLbl)} · ${esc(ds.labelOf(m))}: ${esc(valTxt)}</title></rect>`;
      inner += `<text x="${left + plotW + 8}" y="${y + 18}" font-size="11" font-weight="600" fill="${val < 0 ? "#991b1b" : "#15382c"}">${esc(valTxt)}</text>`;
    });
    return {
      svg: `<svg class="query-chart" viewBox="0 0 ${w} ${h}" role="img" aria-label="${esc(ds.title)}">${inner}</svg>`,
      unit,
      legendHtml: `<span style="--color:${PALETTE[0]}">${esc(ds.labelOf(m))}</span>`,
    };
  }

  function buildVBarSvg(ds, measures) {
    const slice = ds.points.slice(0, 16);
    const { rawValues, money, scale, unit } = unitScale(slice, measures);
    const nt = niceTicks(Math.min(0, ...rawValues) / scale, Math.max(money ? scale : 1, ...rawValues) / scale, 5);
    const min = nt.min * scale, max = nt.max * scale;
    const w = 780, left = 72, right = 18, top = 22, plotH = 175, h = 295;
    const py = (v) => top + (max - v) / (max - min || 1) * plotH;
    const base = py(0);

    const grid = nt.ticks.map((tv) => {
      const y = py(tv * scale), isZero = Math.abs(tv) < 1e-9;
      return `<line x1="${left}" y1="${y}" x2="${w - right}" y2="${y}" stroke="${isZero ? "#7f998a" : "#e3ece5"}" stroke-width="${isZero ? "1.3" : "1"}" stroke-dasharray="${isZero ? "" : "3 5"}"/><text x="${left - 8}" y="${y + 4}" text-anchor="end" font-size="10.5" fill="#475a63">${esc(fmt(tv))}</text>`;
    }).join("");

    const groupW = (w - left - right) / slice.length;
    const barW = Math.max(4, Math.min(28, (groupW * 0.74) / measures.length));
    const bars = slice.map((r, i) => measures.map((k, j) => {
      const val = r[k];
      const bx = left + i * groupW + (groupW - barW * measures.length) / 2 + j * barW;
      const btop = Math.min(base, py(val));
      const bh = Math.max(2, Math.abs(base - py(val)));
      const tip = `${r.__label} · ${ds.labelOf(k)}: ${fmtShortVal(val, scale, unit)}`;
      let lblTop = "";
      if (measures.length === 1 && slice.length <= 10) {
        lblTop = `<text x="${bx + barW / 2}" y="${Math.max(13, btop - 4)}" text-anchor="middle" font-size="9.5" font-weight="600" fill="#15382c">${esc(fmt(val / scale, 1))}</text>`;
      }
      return `<rect x="${bx}" y="${btop}" width="${barW - 1}" height="${bh}" rx="3" fill="${PALETTE[j % PALETTE.length]}"><title>${esc(tip)}</title></rect>${lblTop}`;
    }).join("")).join("");

    const maxChars = slice.length > 10 ? 14 : 20;
    const xLabels = slice.map((r, i) => {
      const cx = left + (i + 0.5) * groupW;
      const raw = String(r.__label);
      const lbl = raw.length > maxChars ? raw.slice(0, maxChars - 1) + "…" : raw;
      return `<text x="${cx}" y="${top + plotH + 18}" text-anchor="end" transform="rotate(-28 ${cx} ${top + plotH + 18})" font-size="10" fill="#475a63"><title>${esc(raw)}</title>${esc(lbl)}</text>`;
    }).join("");

    const legendHtml = measures.map((k, j) => `<span style="--color:${PALETTE[j % PALETTE.length]}">${esc(ds.labelOf(k))}</span>`).join("");
    return {
      svg: `<svg class="query-chart" viewBox="0 0 ${w} ${h}" role="img" aria-label="${esc(ds.title)}">${grid}${bars}${xLabels}</svg>`,
      unit,
      legendHtml,
    };
  }

  function buildLineSvg(ds, measures) {
    const pts = ds.points;
    const { rawValues, money, scale, unit } = unitScale(pts, measures);
    const nt = niceTicks(Math.min(0, ...rawValues) / scale, Math.max(money ? scale : 1, ...rawValues) / scale, 5);
    const min = nt.min * scale, max = nt.max * scale;
    const w = 780, left = 72, right = 20, top = 24, plotH = 172, h = 238;
    const px = (i) => pts.length === 1 ? (left + w - right) / 2 : left + i * (w - left - right) / (pts.length - 1);
    const py = (v) => top + (max - v) / (max - min || 1) * plotH;
    const base = py(Math.max(min, 0));

    const gradId = "uAreaGrad_" + Math.random().toString(36).slice(2, 7);
    const defs = `<defs><linearGradient id="${gradId}" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="${PALETTE[0]}" stop-opacity="0.24"/><stop offset="100%" stop-color="${PALETTE[0]}" stop-opacity="0.01"/></linearGradient></defs>`;
    const grid = nt.ticks.map((tv) => {
      const y = py(tv * scale), isZero = Math.abs(tv) < 1e-9;
      return `<line x1="${left}" y1="${y}" x2="${w - right}" y2="${y}" stroke="${isZero ? "#7f998a" : "#e3ece5"}" stroke-width="${isZero ? "1.3" : "1"}" stroke-dasharray="${isZero ? "" : "3 5"}"/><text x="${left - 8}" y="${y + 4}" text-anchor="end" font-size="10.5" fill="#475a63">${esc(fmt(tv))}</text>`;
    }).join("");

    const series = measures.map((k, idx) => {
      const col = PALETTE[idx % PALETTE.length];
      const coords = pts.map((r, i) => `${px(i)},${py(r[k])}`).join(" ");
      let area = "";
      if (idx === 0) {
        area = `<polygon fill="url(#${gradId})" points="${px(0)},${base} ${coords} ${px(pts.length - 1)},${base}" />`;
      }
      const maxVal = Math.max(...pts.map((r) => r[k]));
      const circles = pts.map((r, i) => {
        const isPeak = idx === 0 && r[k] === maxVal && pts.length <= 24;
        const tip = `${r.__label} · ${ds.labelOf(k)}: ${fmtShortVal(r[k], scale, unit)}`;
        const peakLbl = isPeak
          ? `<text x="${px(i)}" y="${Math.max(13, py(r[k]) - 9)}" text-anchor="middle" font-size="9.5" font-weight="700" fill="${col}">${esc(fmt(r[k] / scale, 1))}</text>`
          : "";
        return `<circle cx="${px(i)}" cy="${py(r[k])}" r="${isPeak ? "4.6" : "3.2"}" fill="${isPeak ? col : "#fff"}" stroke="${col}" stroke-width="2"><title>${esc(tip)}</title></circle>${peakLbl}`;
      }).join("");
      return `${area}<polyline fill="none" stroke="${col}" stroke-width="2.6" stroke-linejoin="round" points="${coords}"/>${circles}`;
    }).join("");

    const tickCount = Math.min(pts.length, 7);
    const idxs = new Set(Array.from({ length: tickCount }, (_, i) => Math.round(i * (pts.length - 1) / Math.max(1, tickCount - 1))));
    const xLabels = [...idxs].sort((a, b) => a - b).map((i) =>
      `<text x="${px(i)}" y="${top + plotH + 22}" text-anchor="${i === 0 ? "start" : i === pts.length - 1 ? "end" : "middle"}" font-size="10.5" fill="#475a63">${esc(pts[i].__label)}</text>`
    ).join("");

    const legendHtml = measures.map((k, j) => `<span style="--color:${PALETTE[j % PALETTE.length]}">${esc(ds.labelOf(k))}</span>`).join("");
    return {
      svg: `<svg class="query-chart" viewBox="0 0 ${w} ${h}" role="img" aria-label="${esc(ds.title)}">${defs}${grid}${series}${xLabels}</svg>`,
      unit,
      legendHtml,
    };
  }

  function buildDonutSvg(ds, measures) {
    const m = measures[0];
    const positive = ds.points.filter((r) => r[m] > 0).sort((a, b) => b[m] - a[m]);
    if (!positive.length) return buildHBarSvg(ds, [m]);

    let slices = positive.slice(0, 7).map((r) => ({ label: String(r.__label), val: r[m] }));
    if (positive.length > 7) {
      const rest = positive.slice(7).reduce((acc, r) => acc + r[m], 0);
      slices.push({ label: `Khác (${positive.length - 7} nhóm)`, val: rest });
    }
    const total = slices.reduce((a, b) => a + b.val, 0) || 1;
    const { scale, unit } = unitScale(positive, [m]);

    const w = 780, h = 250, cx = 148, cy = 125, rOut = 92, rIn = 52;
    let angle = -Math.PI / 2;
    let arcs = "";
    let leg = "";

    slices.forEach((s, i) => {
      const frac = s.val / total;
      const sweep = Math.max(0.004, frac * Math.PI * 2);
      const a0 = angle, a1 = angle + sweep;
      angle = a1;
      const large = sweep > Math.PI ? 1 : 0;
      const x0 = cx + rOut * Math.cos(a0), y0 = cy + rOut * Math.sin(a0);
      const x1 = cx + rOut * Math.cos(a1), y1 = cy + rOut * Math.sin(a1);
      const xi1 = cx + rIn * Math.cos(a1), yi1 = cy + rIn * Math.sin(a1);
      const xi0 = cx + rIn * Math.cos(a0), yi0 = cy + rIn * Math.sin(a0);
      const color = PALETTE[i % PALETTE.length];
      const pct = (frac * 100).toFixed(1).replace(".", ",");
      const tip = `${s.label}: ${fmtShortVal(s.val, scale, unit)} (${pct}%)`;
      const path = frac >= 0.9999
        ? `<circle cx="${cx}" cy="${cy}" r="${(rOut + rIn) / 2}" fill="none" stroke="${color}" stroke-width="${rOut - rIn}"><title>${esc(tip)}</title></circle>`
        : `<path d="M ${x0} ${y0} A ${rOut} ${rOut} 0 ${large} 1 ${x1} ${y1} L ${xi1} ${yi1} A ${rIn} ${rIn} 0 ${large} 0 ${xi0} ${yi0} Z" fill="${color}" stroke="#fff" stroke-width="1.6"><title>${esc(tip)}</title></path>`;
      arcs += path;

      const ly = 26 + i * 26;
      const shortLbl = s.label.length > 26 ? s.label.slice(0, 25) + "…" : s.label;
      leg += `<rect x="288" y="${ly - 10}" width="12" height="12" rx="3" fill="${color}" />`;
      leg += `<text x="308" y="${ly}" font-size="11.5" font-weight="600" fill="#1d352e">${esc(shortLbl)}</text>`;
      leg += `<text x="760" y="${ly}" text-anchor="end" font-size="11.5" fill="#355046">${esc(fmtShortVal(s.val, scale, unit))} · <tspan font-weight="700" fill="#15382c">${pct}%</tspan></text>`;
    });

    const center = `<text x="${cx}" y="${cy - 4}" text-anchor="middle" font-size="10.5" fill="#526860">Tổng ${esc(ds.labelOf(m).slice(0, 16))}</text>` +
      `<text x="${cx}" y="${cy + 15}" text-anchor="middle" font-size="13.5" font-weight="700" fill="#15382c">${esc(fmtShortVal(total, scale, unit))}</text>`;
    return {
      svg: `<svg class="query-chart" viewBox="0 0 ${w} ${h}" role="img" aria-label="${esc(ds.title)}">${arcs}${center}${leg}</svg>`,
      unit,
      legendHtml: `<span style="--color:${PALETTE[0]}">Phân bổ tỷ trọng theo ${esc(ds.labelOf(m))}</span>`,
    };
  }

  function buildStackedSvg(ds, measures) {
    if (measures.length < 2) return buildVBarSvg(ds, measures);
    const slice = ds.points.slice(0, 16);
    const { scale, unit } = unitScale(slice, measures);
    const sums = slice.map((r) => measures.reduce((acc, k) => acc + Math.max(0, r[k]), 0));
    const nt = niceTicks(0, Math.max(1, ...sums) / scale, 5);
    const max = nt.max * scale;
    const w = 780, left = 72, right = 18, top = 22, plotH = 175, h = 295;
    const py = (v) => top + (max - v) / (max || 1) * plotH;

    const grid = nt.ticks.map((tv) => {
      const y = py(tv * scale);
      return `<line x1="${left}" y1="${y}" x2="${w - right}" y2="${y}" stroke="${tv === 0 ? "#7f998a" : "#e3ece5"}" stroke-width="${tv === 0 ? "1.3" : "1"}" stroke-dasharray="${tv === 0 ? "" : "3 5"}"/><text x="${left - 8}" y="${y + 4}" text-anchor="end" font-size="10.5" fill="#475a63">${esc(fmt(tv))}</text>`;
    }).join("");

    const groupW = (w - left - right) / slice.length;
    const bw = Math.max(10, Math.min(38, groupW * 0.62));
    const stacks = slice.map((r, i) => {
      let acc = 0;
      const bx = left + i * groupW + (groupW - bw) / 2;
      return measures.map((k, j) => {
        const val = Math.max(0, r[k]);
        const yBottom = py(acc);
        acc += val;
        const yTop = py(acc);
        const bh = Math.max(0, yBottom - yTop);
        if (bh < 0.5) return "";
        const tip = `${r.__label} · ${ds.labelOf(k)}: ${fmtShortVal(val, scale, unit)}`;
        return `<rect x="${bx}" y="${yTop}" width="${bw}" height="${bh}" fill="${PALETTE[j % PALETTE.length]}"><title>${esc(tip)}</title></rect>`;
      }).join("");
    }).join("");

    const maxChars = slice.length > 10 ? 14 : 20;
    const xLabels = slice.map((r, i) => {
      const cx = left + (i + 0.5) * groupW;
      const raw = String(r.__label);
      const lbl = raw.length > maxChars ? raw.slice(0, maxChars - 1) + "…" : raw;
      return `<text x="${cx}" y="${top + plotH + 18}" text-anchor="end" transform="rotate(-28 ${cx} ${top + plotH + 18})" font-size="10" fill="#475a63"><title>${esc(raw)}</title>${esc(lbl)}</text>`;
    }).join("");

    const legendHtml = measures.map((k, j) => `<span style="--color:${PALETTE[j % PALETTE.length]}">${esc(ds.labelOf(k))}</span>`).join("");
    return {
      svg: `<svg class="query-chart" viewBox="0 0 ${w} ${h}" role="img" aria-label="${esc(ds.title)}">${grid}${stacks}${xLabels}</svg>`,
      unit,
      legendHtml,
    };
  }

  function exportSvgAsPng(svgEl, filename) {
    if (!svgEl) return;
    const clone = svgEl.cloneNode(true);
    const vb = (svgEl.getAttribute("viewBox") || "0 0 780 280").split(/\s+/).map(Number);
    const w = vb[2] || 780, h = vb[3] || 280;
    clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
    clone.setAttribute("width", String(w * 2));
    clone.setAttribute("height", String(h * 2));
    const xml = new XMLSerializer().serializeToString(clone);
    const blob = new Blob([xml], { type: "image/svg+xml;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const img = new Image();
    img.onload = () => {
      const canvas = document.createElement("canvas");
      canvas.width = w * 2;
      canvas.height = h * 2;
      const ctx = canvas.getContext("2d");
      ctx.fillStyle = "#ffffff";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
      URL.revokeObjectURL(url);
      const a = document.createElement("a");
      a.download = filename;
      a.href = canvas.toDataURL("image/png");
      a.click();
    };
    img.src = url;
  }

  window.mountInteractiveChart = (container, rows, { source = "vn_text2sql", defaultType = null, labelsMap = {} } = {}) => {
    if (!container) return false;
    const ds = prepareDataset(rows, labelsMap);
    if (!ds) {
      container.innerHTML = "";
      return false;
    }

    let chartType = defaultType && ["hbar", "vbar", "line", "donut", "stacked"].includes(defaultType)
      ? defaultType
      : (ds.isTemporal ? "line" : ds.defaultMeasures.length >= 2 ? "vbar" : ds.points.length <= 6 ? "donut" : "hbar");
    let selectedMetric = "__all__";

    const chartTypes = [
      { id: "hbar", label: "📊 Cột ngang" },
      { id: "vbar", label: "📶 Cột nhóm" },
      { id: "line", label: "📈 Xu hướng" },
      { id: "donut", label: "🍩 Tỷ trọng" },
    ];
    if (ds.allMeasures.length >= 2) {
      chartTypes.push({ id: "stacked", label: "🧱 Chồng cột" });
    }

    const render = () => {
      const activeMeasures = selectedMetric === "__all__"
        ? ds.defaultMeasures
        : [selectedMetric];
      const out = chartType === "line"
        ? buildLineSvg(ds, activeMeasures)
        : chartType === "vbar"
        ? buildVBarSvg(ds, activeMeasures)
        : chartType === "donut"
        ? buildDonutSvg(ds, activeMeasures)
        : chartType === "stacked"
        ? buildStackedSvg(ds, activeMeasures.length >= 2 ? activeMeasures : ds.defaultMeasures)
        : buildHBarSvg(ds, activeMeasures);

      const metricSelectHtml = ds.allMeasures.length > 1
        ? `<select class="u-select u-chart-metric-sel" style="padding:3px 8px;font-size:11.5px">
            <option value="__all__" ${selectedMetric === "__all__" ? "selected" : ""}>Tất cả chỉ tiêu chính (${ds.defaultMeasures.length})</option>
            ${ds.allMeasures.map((k) => `<option value="${esc(k)}" ${selectedMetric === k ? "selected" : ""}>Chỉ tiêu: ${esc(ds.labelOf(k))}</option>`).join("")}
          </select>`
        : "";

      const noteTxt = (source === "forecast"
        ? "Biểu đồ dựng từ chuỗi dự báo; đối chiếu bảng số liệu bên dưới."
        : "Biểu đồ dựng trực tiếp từ kết quả truy vấn PostgreSQL; bạn có thể đổi dạng biểu đồ hoặc tải ảnh PNG.")
        + (ds.truncated ? " (Hiển thị 20 nhóm đầu)." : "");

      container.innerHTML = `
        <div class="panel query-chart-panel u-rich-chart">
          <div class="chart-heading">
            <div>
              <h2 style="margin:0;font-size:14px;color:#15382c">${esc(ds.title)}</h2>
              <div class="chart-meta"><span class="chart-badge">${esc(ds.timeRange)}</span>${out.unit ? ` <span class="chart-badge">Đơn vị: ${esc(out.unit)}</span>` : ""}</div>
            </div>
            <div class="u-chart-toolbar">
              <div class="u-chart-pills">
                ${chartTypes.map((ct) => `<button type="button" class="u-chart-pill ${ct.id === chartType ? "active" : ""}" data-ctype="${ct.id}">${ct.label}</button>`).join("")}
              </div>
              ${metricSelectHtml}
              <button type="button" class="u-btn-mini u-chart-png" title="Lưu biểu đồ thành ảnh PNG độ phân giải cao">🖼️ Tải ảnh PNG</button>
            </div>
          </div>
          <div class="u-chart-stage">${out.svg}</div>
          <div class="legend">${out.legendHtml}</div>
          <p class="note" style="margin:4px 0 0">${esc(noteTxt)}</p>
        </div>`;

      container.querySelectorAll(".u-chart-pill").forEach((b) => {
        b.addEventListener("click", () => {
          chartType = b.dataset.ctype;
          render();
        });
      });
      container.querySelector(".u-chart-metric-sel")?.addEventListener("change", (ev) => {
        selectedMetric = ev.target.value;
        render();
      });
      container.querySelector(".u-chart-png")?.addEventListener("click", () => {
        exportSvgAsPng(container.querySelector("svg.query-chart"), `bieu_do_${chartType}.png`);
      });
    };

    render();
    return true;
  };

  /* Backward-compatible HTML string renderer for legacy callers. */
  window.renderQueryChart = (rows, source) => {
    const ds = prepareDataset(rows, {});
    if (!ds) return "";
    const out = ds.isTemporal ? buildLineSvg(ds, ds.defaultMeasures) : buildVBarSvg(ds, ds.defaultMeasures);
    return `<div class="panel query-chart-panel"><div class="chart-heading"><div><h2>${esc(ds.title)}</h2><div class="chart-meta"><span class="chart-badge">${esc(ds.timeRange)}</span></div></div>${out.unit ? `<span class="chart-unit">Đơn vị: ${esc(out.unit)}</span>` : ""}</div>${out.svg}<div class="legend">${out.legendHtml}</div></div>`;
  };
})();
