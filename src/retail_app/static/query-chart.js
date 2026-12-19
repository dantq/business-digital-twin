/* Small, escaped, accessible SVG charts for grouped chatbot query results. */
(() => {
  const escapeHtml = value => String(value ?? '—').replace(/[&<>"']/g, ch =>
    ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
  const format = value => new Intl.NumberFormat('vi-VN', {maximumFractionDigits: 2}).format(value);
  const labels = {
    day: 'Ngày', month: 'Tháng', date: 'Ngày', week: 'Tuần', ending: 'Đến ngày', group_name: 'Nhóm',
    year: 'Năm', quarter: 'Quý', period: 'Kỳ', hour_of_day: 'Khung giờ',
    store: 'Cửa hàng', channel: 'Kênh', product: 'Sản phẩm', name: 'Tên', supplier_name: 'Nhà cung cấp',
    net_sales: 'Doanh thu thuần', gross_profit: 'Lợi nhuận gộp', cogs: 'Giá vốn',
    gross_sales: 'Doanh thu gộp', period_1: 'Kỳ 1', period_2: 'Kỳ 2', diff_amount: 'Chênh lệch',
    growth_pct: 'Tăng trưởng (%)', share_pct: 'Tỷ trọng (%)', return_rate_pct: 'Tỷ lệ trả hàng (%)',
    gross_margin_pct: 'Biên lợi nhuận gộp (%)', net_margin_pct: 'Biên LN trước thuế (%)', ebitda_margin_pct: 'Biên EBITDA (%)',
    avg_order_value: 'Giá trị đơn TB (AOV)', customer: 'Khách hàng', employee: 'Nhân viên',
    short_units: 'SL thiếu hụt', affected_orders: 'Số đơn bị thiếu', overdue_amount: 'Quá hạn',
    delta_po_cost: 'Ngân sách tăng thêm', late_rate_pct: 'Tỷ lệ giao trễ (%)',
    expenses: 'Chi phí hoạt động', profit_before_income_tax: 'Lợi nhuận trước thuế', ebitda: 'EBITDA cửa hàng',
    direct_expenses: 'Chi phí trực tiếp', allocated_expenses: 'Chi phí phân bổ',
    opex: 'Chi phí vận hành', depreciation: 'Khấu hao', payment_fees: 'Phí thanh toán',
    bad_debt: 'Nợ xấu', shrink_loss: 'Hao hụt kho', expiry_loss: 'Hủy hết hạn',
    stocktake_loss: 'Lệch kiểm kê', total_shrink_loss: 'Tổng hao hụt',
    at_risk_value: 'Giá trị vốn rủi ro', expected_recovery: 'Thu hồi ròng dự kiến',
    urgent_po_cost: 'PO khẩn cấp', total_po_cost: 'Tổng giá trị PO', lot_value: 'Giá trị lô',
    net_working_capital: 'Vốn lưu động ròng', dio_days: 'DIO (ngày)', dso_days: 'DSO (ngày)', dpo_days: 'DPO (ngày)', ccc_days: 'CCC (ngày)',
    clv_90d: 'CLV 90 ngày', revenue_at_risk: 'Doanh thu rủi ro',
    return_net: 'Giá trị trả hàng', return_qty: 'Số lượng trả', return_lines: 'Số dòng trả',
    available_qty: 'Tồn khả dụng', inventory_value: 'Giá trị tồn',
    historical_qty: 'Tồn kho lịch sử', historical_value: 'Giá trị tồn lịch sử',
    orders: 'Số đơn', count: 'Số lượng', units: 'Số lượng', units_sold: 'Số lượng bán', sold_units: 'Số lượng bán ròng', quantity: 'Số lượng',
    amount: 'Số tiền', outstanding: 'Còn phải thu / trả', value: 'Giá trị',
    forecast: 'Dự báo doanh thu', forecast_units: 'Lượng bán dự báo',
    low: 'Dải dưới', high: 'Dải trên', asymmetric_low: 'Dải dưới bất đối xứng', asymmetric_high: 'Dải trên bất đối xứng',
    product_a: 'Sản phẩm A', product_b: 'Sản phẩm B',
    expected_co_orders: 'Kỳ vọng độc lập (H₀)', lift_score: 'Hệ số kết hợp (Lift)',
    confidence_pct: 'Xác suất mua kèm (%)', support_pct: 'Tỷ lệ xuất hiện (%)', z_score: 'Độ lệch chuẩn (z)',
    wape_pct: 'WAPE mô hình (%)', naive_wape_pct: 'WAPE cơ sở Naive (%)', skill_gain_pct: 'Vượt Naive (%)',
    known_in: 'Thu đã biết', known_out: 'Chi đã biết', known_balance: 'Số dư theo nghĩa vụ',
    trend_balance: 'Số dư theo xu hướng', stress_balance: 'Số dư kịch bản căng thẳng'
  };
  const preferred = ['day','month','date','ending','week','quarter','year','period','hour_of_day','group_name','store','channel','product','supplier_name','customer','employee','category','name'];
  const moneyRe = /sales|profit|cogs|amount|cash|balance|value|outstanding|overdue_amount|avg_order_value|delta_po_cost|return_net|expenses|opex|depreciation|fees|bad_debt|loss|recovery|clv_90d|revenue_at_risk|po_cost|ebitda|working_capital|known_in|known_out|period_1|period_2|diff_amount|^forecast$|^(low|high|asymmetric_low|asymmetric_high)$/i;

  function niceTicks(rawMin, rawMax, targetCount = 5) {
    const rMin = Math.min(0, rawMin), rMax = Math.max(0, rawMax);
    const span = (rMax - rMin) || 1;
    const rough = span / Math.max(2, targetCount - 1);
    const mag = 10 ** Math.floor(Math.log10(rough));
    const norm = rough / mag;
    const mult = norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 2.5 ? 2.5 : norm <= 5 ? 5 : 10;
    const step = mult * mag;
    const min = rMin < 0 ? Math.floor(rMin / step) * step : 0;
    const max = rMax > 0 ? Math.ceil(rMax / step) * step : step;
    const ticks = [];
    for (let v = min; v <= max + step * 1e-6; v += step) {
      ticks.push(Number(v.toFixed(6)));
    }
    return {min, max, ticks};
  }

  function fmtDateLabel(value, colName = '') {
    const text = String(value ?? '');
    if (colName === 'hour_of_day' && /^\d+$/.test(text)) {
      return `${text.padStart(2, '0')}:00`;
    }
    if (/^\d{4}-\d{2}-\d{2}/.test(text)) {
      const [y, m, d] = text.slice(0, 10).split('-');
      return `${d}/${m}/${y}`;
    }
    if (/^\d{4}-\d{2}$/.test(text)) {
      const [y, m] = text.split('-');
      return `T${m}/${y}`;
    }
    return text.slice(0, 24);
  }

  window.renderQueryChart = (rows, source) => {
    if (!Array.isArray(rows) || rows.length < 2 || rows.length > 100) return '';
    const columns = Object.keys(rows[0]);
    const numericDimSet = new Set(['year', 'nam', 'quarter', 'hour_of_day']);
    const validRows = rows.filter(row => columns.every(key => key in row));
    if (validRows.length < 2) return '';

    const hasStoreChannel = columns.includes('store') && columns.includes('channel')
      && validRows.every(r => r.store != null && r.channel != null);

    let x = preferred.find(key => columns.includes(key) && validRows.every(row => row[key] != null && (typeof row[key] !== 'number' || numericDimSet.has(key))))
      || columns.find(key => validRows.every(row => row[key] != null && (typeof row[key] !== 'number' || numericDimSet.has(key))));
    if (!x) return '';

    const measureLimit = columns.includes('profit_before_income_tax') ? 4 : 3;
    let measures = columns.filter(key => !/^(id|.*_id|line_no|year|nam|hour_of_day)$/i.test(key)
      && validRows.some(row => typeof row[key] === 'number' && Number.isFinite(row[key])));
    const moneyMeasures = measures.filter(key => moneyRe.test(key));
    if (moneyMeasures.length && moneyMeasures.length < measures.length) {
      measures = moneyMeasures;
    }
    measures = measures.slice(0, measureLimit);
    if (!measures.length) return '';

    const cleanRows = validRows.filter(row => measures.some(key => typeof row[key] === 'number' && Number.isFinite(row[key])));
    if (cleanRows.length < 2) return '';

    let points = cleanRows.map(r => {
      const normalized = { ...r };
      measures.forEach(k => { if (typeof normalized[k] !== 'number' || !Number.isFinite(normalized[k])) normalized[k] = 0; });
      if (hasStoreChannel) normalized.__label = `${r.store} · ${r.channel}`;
      else if (x === 'hour_of_day' && typeof r[x] === 'number') normalized.__label = `${String(Math.trunc(r[x])).padStart(2, '0')}:00`;
      else if ((x === 'year' || x === 'nam') && typeof r[x] === 'number') normalized.__label = String(Math.trunc(r[x]));
      return normalized;
    });
    const labelKey = (hasStoreChannel || ((x === 'hour_of_day' || x === 'year' || x === 'nam') && typeof cleanRows[0][x] === 'number')) ? '__label' : x;

    const temporalSet = new Set(['day','month','date','week','ending','occurred_at','year','quarter']);
    if (temporalSet.has(x)
      && points.every(row => /^\d{4}(-\d{2}(-\d{2})?)?$/.test(String(row[x])))) {
      points.sort((a,b) => String(a[x]).localeCompare(String(b[x])));
    }
    const temporal = new Set(['day','month','date','week','ending','occurred_at']).has(x);
    let truncated = false;
    if (!temporal && points.length > 30) return '';
    if (!temporal && points.length > 20) {
      points = points.slice(0, 20);
      truncated = true;
    }

    const rawValues = points.flatMap(row => measures.map(key => row[key]));
    const money = measures.some(key => moneyRe.test(key));
    const maxAbs = rawValues.reduce((m, v) => Math.max(m, Math.abs(v)), 0);
    const scale = money ? (maxAbs >= 1e10 ? 1e9 : 1e6) : 1;
    const allDays = !money && measures.every(k => /_days$/.test(k));
    const allPct = !money && measures.every(k => /_pct$/.test(k));
    const unitLabel = money ? (scale === 1e9 ? 'tỷ VND' : 'triệu VND') : allDays ? 'ngày' : allPct ? '%' : '';

    const nt = niceTicks(Math.min(0, ...rawValues) / scale, Math.max(money ? scale : 1, ...rawValues) / scale, 5);
    const min = nt.min * scale, max = nt.max * scale;

    const w = 780, left = temporal ? 76 : 112, right = 18, top = 20, plotH = 154;
    const px = i => points.length === 1 ? (left + w - right) / 2 : left + i * (w - left - right) / (points.length - 1);
    const py = value => top + (max - value) / (max - min || 1) * plotH;
    const colors = ['#287451','#bd8b3e','#4d78a6','#b95f51'];
    const title = hasStoreChannel ? 'Biểu đồ theo Cửa hàng · Kênh' : `Biểu đồ theo ${labels[x] || x}`;
    const baseline = py(0);

    const grid = nt.ticks.map(tv => {
      const y = py(tv * scale), isZero = Math.abs(tv) < 1e-9;
      return `<line x1="${left}" y1="${y}" x2="${w - right}" y2="${y}" stroke="${isZero ? '#8fa594' : '#e4ece3'}" stroke-width="${isZero ? '1.3' : '1'}" stroke-dasharray="${isZero ? '' : '3 5'}"/><text x="${left - 8}" y="${y + 4}" text-anchor="end" font-size="10" fill="#4a5c66">${escapeHtml(format(tv))}</text>`;
    }).join('');

    const marks = temporal
      ? measures.map((key, index) => {
        const pts = points.map((row, i) => `${px(i)},${py(row[key])}`).join(' ');
        const circles = points.map((row, i) => `<circle cx="${px(i)}" cy="${py(row[key])}" r="3" fill="#fff" stroke="${colors[index]}" stroke-width="1.8"><title>${escapeHtml(fmtDateLabel(row[x]))} · ${escapeHtml(labels[key] || key)}: ${format(row[key] / scale)}${unitLabel ? ' ' + unitLabel : ''}</title></circle>`).join('');
        return `<polyline fill="none" stroke="${colors[index]}" stroke-width="2.6" points="${pts}"/><g>${circles}</g>`;
      }).join('')
      : points.map((row, i) => measures.map((key, j) => {
        const groupWidth = (w - left - right) / points.length;
        const barWidth = Math.max(2, Math.min(22, groupWidth * 0.72 / measures.length));
        const bx = left + i * groupWidth + (groupWidth - barWidth * measures.length) / 2 + j * barWidth;
        const btop = Math.min(baseline, py(row[key]));
        const bheight = Math.max(1.5, Math.abs(baseline - py(row[key])));
        return `<rect x="${bx}" y="${btop}" width="${barWidth}" height="${bheight}" rx="2" fill="${colors[j]}"><title>${escapeHtml(row[labelKey])} · ${escapeHtml(labels[key] || key)}: ${format(row[key] / scale)}${unitLabel ? ' ' + unitLabel : ''}</title></rect>`;
      }).join('')).join('');

    const legends = measures.map((key, index) =>
      `<span style="--color:${colors[index]}">${escapeHtml(labels[key] || key)}</span>`).join('');

    let xLabels = '';
    if (temporal) {
      const tickCount = Math.min(points.length, 6);
      const idxs = new Set(Array.from({length: tickCount}, (_, i) => Math.round(i * (points.length - 1) / Math.max(1, tickCount - 1))));
      xLabels = [...idxs].sort((a, b) => a - b).map(i =>
        `<text x="${px(i)}" y="${top + plotH + 20}" text-anchor="${i === 0 ? 'start' : i === points.length - 1 ? 'end' : 'middle'}" font-size="10" fill="#4a5c66">${escapeHtml(fmtDateLabel(points[i][x], x))}</text>`
      ).join('');
    } else {
      const maxChars = points.length > 10 ? 15 : 20;
      xLabels = points.map((row, i) => {
        const cx = left + (i + 0.5) * (w - left - right) / points.length;
        const rawLbl = String(row[labelKey] ?? '');
        const lbl = rawLbl.length > maxChars ? rawLbl.slice(0, maxChars - 1) + '…' : rawLbl;
        return `<text x="${cx}" y="${top + plotH + 22}" text-anchor="end" transform="rotate(-32 ${cx} ${top + plotH + 22})" font-size="9.5" fill="#4a5c66">${escapeHtml(lbl)}</text>`;
      }).join('');
    }

    const viewHeight = temporal ? 218 : 296;
    const timeRange = temporal ? `Kỳ: ${fmtDateLabel(points[0][x])} → ${fmtDateLabel(points.at(-1)[x])}` : '';
    const note = (source === 'forecast'
      ? 'Biểu đồ dựa trên chuỗi dự báo; xem bảng và giả định để đối chiếu.'
      : source === 'decision_support'
        ? 'Biểu đồ dựng trực tiếp từ công cụ phân tích tất định trên snapshot; xem bảng chi tiết bên dưới.'
        : 'Biểu đồ được dựng từ các dòng kết quả SQL đang hiển thị; xem bảng và SQL bên dưới để đối chiếu.')
      + (truncated ? ' (Hiển thị 20 nhóm đầu trên tổng số kết quả).' : '');

    return `<div class="panel query-chart-panel"><div class="chart-heading"><div><h2>${escapeHtml(title)}</h2>${timeRange ? `<div class="chart-meta"><span class="chart-badge">${escapeHtml(timeRange)}</span></div>` : ''}</div>${unitLabel ? `<span class="chart-unit">Đơn vị: ${escapeHtml(unitLabel)}</span>` : ''}</div><svg class="query-chart" viewBox="0 0 ${w} ${viewHeight}" role="img" aria-label="${escapeHtml(title)}">${grid}${marks}${xLabels}</svg><div class="legend">${legends}</div><p class="note">${escapeHtml(note)}</p></div>`;
  };
})();
