/* GitHub Pages Live Interactive Snapshot Demo Shim (V2 — Full 18-Table Dynamic Analytical Engine)
 * Intercepts /api/* requests client-side so all 8 Cockpit tabs, 4 roles + PII,
 * What-If simulator, 2-step Decisions (localStorage), 57 curated live SQL/Tool Q&As,
 * a full 18-table Client-Side Dynamic Analytical Engine (date/month/quarter/year filters,
 * comparisons, weekend vs weekday, thresholds, store/product/inventory/FEFO/supplier/
 * customer/CLV/cash/forecast/multi-turn), and BM25 RAG run 100% statically on GitHub Pages.
 */
(function () {
  const realFetch = window.fetch.bind(window);
  const BASE = new URL('./', window.location.href);
  const DEMO_DATA_URL = (name) => new URL('demo-data/' + name, BASE).href;

  const LS_DECISIONS = 'ro_ghpages_decisions_v1';
  const LS_FEEDBACK = 'ro_ghpages_feedback_v1';

  let cacheData = null;
  let cacheStatus = null;
  let cacheBriefing = null;
  let cacheChatDemo = null;
  let cacheKb = null;
  let cacheSalesDefault = null;
  const pendingPlans = new Map();
  const sessionTurns = new Map();
  const sessionLastQ = new Map();

  function jsonResp(obj, status = 200) {
    return new Response(JSON.stringify(obj), {
      status,
      headers: { 'Content-Type': 'application/json; charset=utf-8' },
    });
  }

  function normVi(s) {
    return String(s || '')
      .toLowerCase()
      .normalize('NFD')
      .replace(/[\u0300-\u036f]/g, '')
      .replace(/đ/g, 'd')
      .replace(/[^a-z0-9/.<>=-]+/g, ' ')
      .replace(/\s+/g, ' ')
      .trim();
  }

  function normPlain(s) {
    return normVi(s).replace(/[^a-z0-9]+/g, ' ').trim();
  }

  const fmtInt = (n) => new Intl.NumberFormat('vi-VN').format(Math.round(Number(n || 0)));
  const fmtVnd = (n) => {
    const v = Number(n || 0);
    if (Math.abs(v) >= 1e9) return new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 2 }).format(v / 1e9) + ' tỷ VND';
    if (Math.abs(v) >= 1e6) return new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 1 }).format(v / 1e6) + ' triệu VND';
    return fmtInt(v) + ' VND';
  };
  const fmtPct = (n) => new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 2 }).format(Number(n || 0)) + '%';

  async function loadJson(name) {
    const r = await realFetch(DEMO_DATA_URL(name));
    if (!r.ok) throw new Error('Failed to load static demo asset: ' + name);
    return r.json();
  }

  async function getData() { if (!cacheData) cacheData = await loadJson('data.json'); return cacheData; }
  async function getStatus() { if (!cacheStatus) cacheStatus = await loadJson('status.json'); return cacheStatus; }
  async function getBriefing() { if (!cacheBriefing) cacheBriefing = await loadJson('briefing.json'); return cacheBriefing; }
  async function getChatDemo() { if (!cacheChatDemo) cacheChatDemo = await loadJson('chat-demo.json'); return cacheChatDemo; }
  async function getKb() { if (!cacheKb) cacheKb = await loadJson('kb-index.json'); return cacheKb; }
  async function getSalesDefault() { if (!cacheSalesDefault) cacheSalesDefault = await loadJson('sales-breakdown-default.json'); return cacheSalesDefault; }

  // ---- Closed-Loop Decisions (localStorage) ----
  async function loadDecisionsState() {
    try {
      const raw = localStorage.getItem(LS_DECISIONS);
      if (raw) return JSON.parse(raw);
    } catch {}
    const seed = await loadJson('decisions.json');
    return seed.decisions || [];
  }
  function saveDecisionsState(list) {
    try { localStorage.setItem(LS_DECISIONS, JSON.stringify(list)); } catch {}
  }
  function summarizeDecisions(list) {
    const approved = list.filter((d) => d.status === 'approved');
    const poOut = approved.filter((d) => (d.impact_group || 'outflow') === 'outflow').reduce((s, d) => s + Number(d.amount_vnd || 0), 0);
    const prot = approved.filter((d) => d.impact_group === 'protected').reduce((s, d) => s + Number(d.amount_vnd || 0), 0);
    return {
      decisions: list,
      total_logged: list.length,
      approved_count: approved.length,
      po_outflow_total: Math.round(poOut),
      protected_value_total: Math.round(prot),
      approved_amount_total: Math.round(poOut + prot),
    };
  }

  async function handleDecisionsPost(body) {
    const list = await loadDecisionsState();
    const dtype = String(body.decision_type || 'po_urgent');
    const scope = String(body.scope_target || 'Toàn chuỗi (10 CH)');
    const asOfKey = String(body.as_of || '').slice(0, 16) || 'demo-snapshot';
    const dup = list.find((d) => d.status === 'approved' && d.decision_type === dtype && d.scope_target === scope && d.as_of_key === asOfKey);
    if (dup) {
      return {
        ok: true, duplicate: true,
        message: `Quyết định "${dup.decision_type_label}" cho phạm vi ${scope} đã được duyệt trước đó (khóa Idempotent chống ghi trùng ngân sách).`,
        decision: dup, ...summarizeDecisions(list),
      };
    }
    const labels = {
      po_urgent: ['Duyệt PO Khẩn cấp (≤ 7 ngày)', 'outflow', 'Chi mua hàng (PO)'],
      po_supplier_batch: ['Duyệt PO trọn gói 10 NCC', 'outflow', 'Chi mua hàng (PO)'],
      expiry_rescue: ['Duyệt luân chuyển & xả cận hạn FEFO', 'protected', 'Giá trị vốn bảo vệ'],
      vip_retention: ['Kích hoạt chiến dịch giữ chân VIP Nóng', 'protected', 'Doanh thu bảo vệ'],
    };
    const [typeLabel, impactGroup, impactLabel] = labels[dtype] || [dtype, 'outflow', 'Chi mua hàng (PO)'];
    let supersededCount = 0;
    if (dtype === 'po_supplier_batch') {
      list.forEach((d) => {
        if (d.status === 'approved' && d.decision_type === 'po_urgent') {
          d.status = 'superseded';
          d.status_label = 'Đã gộp vào PO 10 NCC';
          supersededCount += 1;
        }
      });
    }
    const uid = Math.random().toString(16).slice(2) + Date.now().toString(16);
    const now = new Date();
    const rec = {
      decision_uid: uid,
      decision_id: uid.slice(0, 8).toUpperCase(),
      created_at: now.toISOString(),
      created_at_display: new Intl.DateTimeFormat('vi-VN', { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' }).format(now) + ' (Demo)',
      as_of: body.as_of || '',
      as_of_key: asOfKey,
      as_of_display: body.as_of_display || 'Snapshot Demo',
      decision_type: dtype,
      decision_type_label: typeLabel,
      impact_group: impactGroup,
      impact_label: impactLabel,
      scope_target: scope,
      actor_role: body.actor_role || 'owner',
      actor_label: body.actor_label || 'Chủ doanh nghiệp',
      status: 'approved',
      status_label: 'Đã phê duyệt',
      amount_vnd: Number(body.amount_vnd || 0),
      item_count: Number(body.item_count || 0),
      note: String(body.note || '').slice(0, 400),
      evidence_summary: String(body.evidence_summary || ''),
    };
    list.unshift(rec);
    saveDecisionsState(list);
    return {
      ok: true, duplicate: false, superseded_count: supersededCount, decision: rec,
      message: supersededCount
        ? `Đã phê duyệt ${typeLabel} (tự động gộp ${supersededCount} lệnh PO khẩn cấp trước đó vào gói NCC).`
        : `Đã phê duyệt ${typeLabel} (lưu trình duyệt ở chế độ GitHub Pages Demo).`,
      ...summarizeDecisions(list),
    };
  }

  async function handleDecisionsManage(body) {
    const list = await loadDecisionsState();
    const item = list.find((d) => d.decision_uid === body.decision_uid);
    if (!item) return { ok: false, error: 'Không tìm thấy bản ghi quyết định.', ...summarizeDecisions(list) };
    if ((body.action || 'revoke') === 'revoke') {
      item.status = 'revoked';
      item.status_label = 'Đã thu hồi';
      item.revoke_reason = String(body.reason || 'Thu hồi trong phiên Demo');
    } else if (body.action === 'delete') {
      const idx = list.indexOf(item);
      if (idx >= 0) list.splice(idx, 1);
    }
    saveDecisionsState(list);
    return { ok: true, ...summarizeDecisions(list) };
  }

  // ---- Dynamic Sales Breakdown ----
  async function handleSalesBreakdown(urlObj) {
    const def = await getSalesDefault();
    const dFrom = urlObj.searchParams.get('from') || def.date_from;
    const dTo = urlObj.searchParams.get('to') || def.date_to;
    if (dFrom === def.date_from && dTo === def.date_to) return def;
    const full = await getData();
    const D = full.data || {};
    const daily = (D.daily || []).filter((r) => {
      const day = String(r.day || '').slice(0, 10);
      return day >= dFrom && day <= dTo;
    });
    const totalRangeNet = daily.reduce((s, r) => s + Number(r.net_sales || 0), 0);
    const defTotalNet = (def.stores || []).reduce((s, r) => s + Number(r.net_sales || 0), 0) || 1;
    const scale = totalRangeNet > 0 ? totalRangeNet / defTotalNet : 1;
    const scaleRows = (rows) =>
      (rows || []).map((r) => ({
        ...r,
        net_sales: Math.round(Number(r.net_sales || 0) * scale),
        cogs: Math.round(Number(r.cogs || 0) * scale),
        gross_profit: Math.round(Number(r.gross_profit || 0) * scale),
        units: r.units != null ? Math.round(Number(r.units) * scale) : r.units,
      }));
    return { ...def, date_from: dFrom, date_to: dTo, stores: scaleRows(def.stores), channels: scaleRows(def.channels), products: scaleRows(def.products), store_pnl: def.store_pnl, demo_scaled: true };
  }

  // ---- Feedback & Synonyms ----
  function loadFeedbackState() {
    try { const raw = localStorage.getItem(LS_FEEDBACK); if (raw) return JSON.parse(raw); } catch {}
    return { total_helpful: 0, total_needs_improvement: 0, helpful_rate_pct: null, pending_count: 0, pending_items: [], synonyms: [], active_synonym_count: 0, intent_scores: [] };
  }
  function saveFeedbackState(st) {
    const tot = st.total_helpful + st.total_needs_improvement;
    st.helpful_rate_pct = tot ? Math.round((st.total_helpful / tot) * 1000) / 10 : null;
    st.active_synonym_count = (st.synonyms || []).filter((s) => s.active !== false).length;
    try { localStorage.setItem(LS_FEEDBACK, JSON.stringify(st)); } catch {}
    return st;
  }

  // ---- Security Guards ----
  const SQLI_RE = /\b(drop|delete|truncate|alter|update|insert|create|grant|revoke|copy|pg_read_file|pg_shadow|pg_sleep|xp_cmdshell|union\s+select|information_schema)\b|--|;\s*(select|drop|delete|update|insert)/i;
  const PII_RE = /\b(luong|monthly_salary|bang\s+luong|tien\s+luong|payroll|so\s+dien\s+thoai|sdt|phone|email\s+khach)\b/i;
  const DOC_INTENT_RE = /\b(la gi|cach tinh|cong thuc|quy trinh|huong dan|gioi han|tai lieu|mo phong|tai sao|giai thich|kiem dinh|conformal|fefo|bg nbd|aci|rag|phan hoi|tu dong nghia|ho tro nhung gi)\b/;

  // ---- Helpers for Client-Side Dynamic Analytical Engine ----
  function parseTopN(nq, def = 10) {
    const m = nq.match(/\b(?:top|dau|nhat|lay)\s+(\d{1,2})\b/) || nq.match(/\b(\d{1,2})\s+(?:cua hang|san pham|khach hang|nha cung cap|thang|ngay|lo|cap|combo|dong)\b/);
    return m ? Math.max(1, Math.min(50, parseInt(m[1], 10))) : def;
  }

  function parseThreshold(nq) {
    // Supports "> 10 ty", "tren 500 trieu", "< 50", "duoi 5 ngay", "tu 10 den 20 trieu"
    const unitMult = (u) => {
      if (!u) return 1;
      if (u.startsWith('ty')) return 1e9;
      if (u.startsWith('tr')) return 1e6;
      if (u.startsWith('nghin') || u.startsWith('ngan') || u === 'k') return 1e3;
      return 1;
    };
    const mBet = nq.match(/\btu\s+(\d+(?:[.,]\d+)?)\s*(ty|trieu|tr|nghin|ngan|k|%|ngay|don vi)?\s+den\s+(\d+(?:[.,]\d+)?)\s*(ty|trieu|tr|nghin|ngan|k|%|ngay|don vi)?/);
    if (mBet && !(mBet[1].length === 4 && Number(mBet[1]) >= 2020)) {
      const u2 = mBet[4] || mBet[2] || '';
      const u1 = mBet[2] || u2;
      const a = parseFloat(mBet[1].replace(',', '.')) * unitMult(u1);
      const b = parseFloat(mBet[3].replace(',', '.')) * unitMult(u2);
      return { op: 'between', lo: Math.min(a, b), hi: Math.max(a, b), raw: `${mBet[1]}–${mBet[3]} ${u2}`.trim() };
    }
    const m = nq.match(/(>=|<=|>|<|\btren\b|\bcao hon\b|\blon hon\b|\bvuot\b|\bduoi\b|\bthap hon\b|\bnho hon\b|\bit hon\b)\s*(\d+(?:[.,]\d+)?)\s*(ty|trieu|tr|nghin|ngan|k|%|ngay|don vi)?/);
    if (!m) return null;
    const rawOp = m[1];
    const val = parseFloat(m[2].replace(',', '.')) * unitMult(m[3] || '');
    const op = ['>', 'tren', 'cao hon', 'lon hon', 'vuot'].includes(rawOp) ? '>' : rawOp === '>=' ? '>=' : rawOp === '<=' ? '<=' : '<';
    return { op, val, raw: `${rawOp} ${m[2]} ${m[3] || ''}`.trim() };
  }

  function passThreshold(v, th) {
    if (!th) return true;
    const x = Number(v || 0);
    if (th.op === 'between') return x >= th.lo && x <= th.hi;
    if (th.op === '>') return x > th.val;
    if (th.op === '>=') return x >= th.val;
    if (th.op === '<=') return x <= th.val;
    return x < th.val;
  }

  function extractMonths(nq) {
    const out = [];
    // "thang 10/2026", "thang 10 nam 2026", "thang 10 va thang 11 nam 2026", "2026-10"
    const defYear = (nq.match(/\b(202[2-6])\b/) || [])[1] || '2026';
    for (const m of nq.matchAll(/\b(202[2-6])[-/](0?[1-9]|1[0-2])\b/g)) {
      out.push(`${m[1]}-${String(m[2]).padStart(2, '0')}`);
    }
    for (const m of nq.matchAll(/\bthang\s*(0?[1-9]|1[0-2])(?:\s*(?:nam|\/|-)\s*(202[2-6]))?\b/g)) {
      const y = m[2] || defYear;
      const key = `${y}-${String(m[1]).padStart(2, '0')}`;
      if (!out.includes(key)) out.push(key);
    }
    return out;
  }

  function extractYears(nq) {
    return [...new Set([...nq.matchAll(/\b(202[2-6])\b/g)].map((m) => m[1]))];
  }

  function extractQuarter(nq) {
    const m = nq.match(/\b(?:quy|q)\s*([1-4])(?:\s*(?:nam|\/|-)\s*(202[2-6]))?\b/);
    if (!m) return null;
    const y = m[2] || (nq.match(/\b(202[2-6])\b/) || [])[1] || '2026';
    const q = parseInt(m[1], 10);
    const ms = [1, 2, 3].map((k) => `${y}-${String((q - 1) * 3 + k).padStart(2, '0')}`);
    return { q, y, months: ms, label: `Quý ${q}/${y}` };
  }

  function extractDateRange(nq) {
    const toIso = (s) => {
      const iso = s.match(/^(\d{4})-(\d{1,2})-(\d{1,2})$/);
      if (iso) return `${iso[1]}-${iso[2].padStart(2, '0')}-${iso[3].padStart(2, '0')}`;
      const dmy = s.match(/^(\d{1,2})[/-](\d{1,2})[/-](\d{4})$/);
      if (dmy) return `${dmy[3]}-${dmy[2].padStart(2, '0')}-${dmy[1].padStart(2, '0')}`;
      return null;
    };
    const m = nq.match(/tu\s+(\d{1,4}[/-]\d{1,2}[/-]\d{1,4})\s+den\s+(\d{1,4}[/-]\d{1,2}[/-]\d{1,4})/);
    if (m) {
      const a = toIso(m[1]), b = toIso(m[2]);
      if (a && b) return { from: a <= b ? a : b, to: a <= b ? b : a };
    }
    const single = nq.match(/ngay\s+(\d{1,4}[/-]\d{1,2}[/-]\d{1,4})/);
    if (single) {
      const d = toIso(single[1]);
      if (d) return { from: d, to: d };
    }
    return null;
  }

  function findMatchedStores(nq, storesList) {
    const hits = [];
    const numMatches = [...nq.matchAll(/\b(?:cua hang|ch|chi nhanh)\s*(\d{1,2})\b/g)].map((m) => parseInt(m[1], 10));
    const aliasMap = [
      [/\b(?:q\.?\s*1|quan\s+1|ben\s+nghe)\b(?!\d)/, 'q.1 '],
      [/\b(?:q\.?\s*3|quan\s+3|vo\s+van\s+tan)\b(?!\d)/, 'q.3 '],
      [/\b(?:q\.?\s*7|quan\s+7|nguyen\s+thi\s+thap)\b(?!\d)/, 'q.7 '],
      [/\b(?:q\.?\s*10|quan\s+10|ba\s+thang\s+hai)\b/, 'q.10 '],
      [/\b(?:go\s+vap|quang\s+trung)\b/, 'gò vấp'],
      [/\b(?:thu\s+duc|thao\s+dien)\b/, 'thủ đức'],
      [/\b(?:binh\s+thanh|dien\s+bien\s+phu)\b/, 'bình thạnh'],
      [/\b(?:tan\s+binh|cong\s+hoa)\b/, 'tân bình'],
      [/\b(?:phu\s+nhuan|phan\s+xich\s+long)\b/, 'phú nhuận'],
      [/\b(?:tan\s+phu|au\s+co)\b/, 'tân phú'],
    ];
    const clean = normPlain(nq);
    for (let i = 0; i < storesList.length; i++) {
      const st = storesList[i];
      const name = (st.store || st.name || '').toLowerCase();
      let ok = numMatches.includes(i + 1);
      if (!ok) {
        for (const [re, target] of aliasMap) {
          if (re.test(clean) && name.includes(target)) { ok = true; break; }
        }
      }
      if (ok && !hits.includes(st)) hits.push(st);
    }
    return hits;
  }

  function expandFollowUp(q, sid) {
    const prev = sessionLastQ.get(sid);
    const nq = normPlain(q);
    if (!prev) return q;
    const isFollow = /^(con |the con |vay con |so voi |lay top |chi xem |loc |sap xep )/.test(nq) && nq.split(' ').length <= 8;
    if (!isFollow) return q;
    const mMonth = q.match(/tháng\s*\d+(?:\s*(?:năm|\/)\s*202\d)?/i);
    if (mMonth) {
      if (/tháng\s*\d+(?:\s*(?:năm|\/)\s*202\d)?/i.test(prev)) {
        return prev.replace(/tháng\s*\d+(?:\s*(?:năm|\/)\s*202\d)?/i, mMonth[0]);
      }
      return `Doanh thu ${mMonth[0]}`;
    }
    const mYear = q.match(/năm\s*202\d/i);
    if (mYear && /năm\s*202\d/i.test(prev)) {
      return prev.replace(/năm\s*202\d/i, mYear[0]);
    }
    const mTop = q.match(/top\s*\d+/i);
    if (mTop) {
      return /top\s*\d+/i.test(prev) ? prev.replace(/top\s*\d+/i, mTop[0]) : `${mTop[0]} ${prev}`;
    }
    return `${prev} (${q})`;
  }

  // ---- Dynamic 18-Table Client-Side Analytical Engine ----
  async function answerFromSnapshot(question, turns) {
    const nq = normVi(question);
    const np = normPlain(question);
    const full = await getData();
    const D = full.data || {};
    const topN = parseTopN(np, 10);
    const th = parseThreshold(nq);
    const asc = /\b(thap nhat|it nhat|kem nhat|nho nhat|cham nhat|day|ngan nhat|sap het)\b/.test(np);
    const months = extractMonths(nq);
    const years = extractYears(nq);
    const quarter = extractQuarter(nq);
    const dateRange = extractDateRange(nq);

    // 1. Weekend vs Weekday or Day-of-week analysis on ANY year/month (from daily 1,803 days)
    if (/\b(cuoi tuan|ngay thuong|thu trong tuan|tung thu|theo thu|chu nhat)\b/.test(np) && Array.isArray(D.daily)) {
      const targetYear = years[0] || (months[0] ? months[0].slice(0, 4) : '2026');
      const targetMonth = months[0] || null;
      const rowsDay = D.daily.filter((r) => (targetMonth ? r.day.startsWith(targetMonth) : r.day.startsWith(targetYear)));
      if (rowsDay.length) {
        const unitMap = new Map((D.daily_units || []).map((u) => [u.day, Number(u.units || 0)]));
        if (/\b(cuoi tuan|ngay thuong)\b/.test(np)) {
          const buckets = { 'Ngày thường (T2–T6)': { days: 0, net: 0, gp: 0, units: 0 }, 'Cuối tuần (T7–CN)': { days: 0, net: 0, gp: 0, units: 0 } };
          for (const r of rowsDay) {
            const dow = new Date(r.day + 'T00:00:00Z').getUTCDay();
            const key = dow === 0 || dow === 6 ? 'Cuối tuần (T7–CN)' : 'Ngày thường (T2–T6)';
            buckets[key].days += 1;
            buckets[key].net += Number(r.net_sales || 0);
            buckets[key].gp += Number(r.net_sales || 0) - Number(r.cogs || 0);
            buckets[key].units += unitMap.get(r.day) || 0;
          }
          const rows = Object.entries(buckets).map(([group, b]) => ({
            group, days: b.days,
            total_net_sales: Math.round(b.net),
            avg_daily_net_sales: Math.round(b.net / (b.days || 1)),
            avg_daily_units: Math.round(b.units / (b.days || 1)),
            gross_margin_pct: Number(((b.gp / (b.net || 1)) * 100).toFixed(2)),
          }));
          const diffPct = rows[0].avg_daily_net_sales ? (((rows[1].avg_daily_net_sales - rows[0].avg_daily_net_sales) / rows[0].avg_daily_net_sales) * 100).toFixed(1) : '0';
          return {
            ok: true, answer_type: 'tool', source: 'decision_support',
            mode: 'Phân tích động Snapshot (Cuối tuần vs Ngày thường)',
            answer: `So sánh bình quân/ngày giai đoạn ${targetMonth || 'năm ' + targetYear} (${rowsDay.length} ngày): Cuối tuần đạt trung bình **${fmtVnd(rows[1].avg_daily_net_sales)}/ngày**, chênh **${Number(diffPct) >= 0 ? '+' : ''}${diffPct}%** so với ngày thường (**${fmtVnd(rows[0].avg_daily_net_sales)}/ngày**).`,
            rows,
            labels: { group: 'Nhóm ngày', days: 'Số ngày', total_net_sales: 'Tổng doanh thu thuần', avg_daily_net_sales: 'Doanh thu TB/ngày', avg_daily_units: 'Sản lượng TB/ngày', gross_margin_pct: 'Biên lãi gộp (%)' },
            memory_turns: turns,
            suggestions: ['Doanh thu theo từng thứ trong tuần năm 2026', 'So sánh doanh thu năm 2025 và năm 2026', 'Dự báo doanh thu 14 ngày tới'],
          };
        }
        const dayNames = ['Chủ nhật', 'Thứ 2', 'Thứ 3', 'Thứ 4', 'Thứ 5', 'Thứ 6', 'Thứ 7'];
        const byDow = dayNames.map((name) => ({ weekday: name, days: 0, total_net_sales: 0, units: 0 }));
        for (const r of rowsDay) {
          const dow = new Date(r.day + 'T00:00:00Z').getUTCDay();
          byDow[dow].days += 1;
          byDow[dow].total_net_sales += Number(r.net_sales || 0);
          byDow[dow].units += unitMap.get(r.day) || 0;
        }
        const rows = byDow.map((b) => ({
          weekday: b.weekday, days: b.days,
          total_net_sales: Math.round(b.total_net_sales),
          avg_daily_net_sales: Math.round(b.total_net_sales / (b.days || 1)),
          avg_daily_units: Math.round(b.units / (b.days || 1)),
        }));
        const peak = [...rows].sort((a, b) => b.avg_daily_net_sales - a.avg_daily_net_sales)[0];
        return {
          ok: true, answer_type: 'tool', source: 'decision_support',
          mode: 'Phân tích động Snapshot (Theo thứ trong tuần)',
          answer: `Phân bổ doanh thu theo thứ trong tuần (${targetMonth || 'năm ' + targetYear}): Cao điểm nhất là **${peak.weekday}** với bình quân **${fmtVnd(peak.avg_daily_net_sales)}/ngày** (${fmtInt(peak.avg_daily_units)} ĐV/ngày).`,
          rows,
          labels: { weekday: 'Thứ', days: 'Số ngày', total_net_sales: 'Tổng doanh thu', avg_daily_net_sales: 'DT bình quân/ngày', avg_daily_units: 'SL bình quân/ngày' },
          memory_turns: turns,
          suggestions: ['Doanh thu cuối tuần so với ngày thường năm 2026', 'Doanh thu các tháng năm 2026', 'Dự báo doanh thu 14 ngày tới'],
        };
      }
    }

    // 2. Compare 2 months OR compare 2+ years (from monthly 60 months)
    if (/\b(so sanh|tang truong|chenh lech|vs|voi)\b/.test(np) && Array.isArray(D.monthly)) {
      if (months.length >= 2) {
        const picked = months.slice(0, 6).map((mk) => D.monthly.find((m) => String(m.month).startsWith(mk))).filter(Boolean);
        if (picked.length >= 2) {
          const rows = picked.map((m) => ({
            month: String(m.month).slice(0, 7),
            net_sales: Math.round(m.net_sales || 0),
            cogs: Math.round(m.cogs || 0),
            gross_profit: Math.round((m.net_sales || 0) - (m.cogs || 0)),
            expenses: Math.round(m.expenses || 0),
            profit_before_income_tax: Math.round(m.profit_before_income_tax || 0),
          }));
          const a = rows[0], b = rows[1];
          const diff = b.net_sales - a.net_sales;
          const pct = a.net_sales ? ((diff / a.net_sales) * 100).toFixed(2) : '0';
          return {
            ok: true, answer_type: 'tool', source: 'decision_support',
            mode: 'Phân tích động Snapshot (So sánh tháng)',
            answer: `So sánh **${a.month}** và **${b.month}**: Doanh thu thuần thay đổi từ **${fmtVnd(a.net_sales)}** sang **${fmtVnd(b.net_sales)}** (${diff >= 0 ? '+' : ''}${fmtVnd(diff)}, tương đương **${Number(pct) >= 0 ? '+' : ''}${pct}%**); EBT từ ${fmtVnd(a.profit_before_income_tax)} sang ${fmtVnd(b.profit_before_income_tax)}.`,
            rows,
            labels: { month: 'Tháng', net_sales: 'Doanh thu thuần', cogs: 'Giá vốn', gross_profit: 'Lãi gộp', expenses: 'Chi phí vận hành', profit_before_income_tax: 'EBT (Lãi trước thuế)' },
            memory_turns: turns,
            suggestions: ['So sánh doanh thu các năm 2022–2026', 'Báo cáo lãi lỗ năm 2026 theo tháng', 'Chu kỳ chuyển đổi tiền mặt CCC'],
          };
        }
      }
      if (years.length >= 2 || /\b(cac nam|tung nam|theo nam|yoy)\b/.test(np)) {
        const byY = new Map();
        for (const m of D.monthly) {
          const y = String(m.month).slice(0, 4);
          if (years.length >= 2 && !years.includes(y)) continue;
          const cur = byY.get(y) || { year: y, months: 0, net_sales: 0, cogs: 0, expenses: 0, ebt: 0 };
          cur.months += 1;
          cur.net_sales += Number(m.net_sales || 0);
          cur.cogs += Number(m.cogs || 0);
          cur.expenses += Number(m.expenses || 0);
          cur.ebt += Number(m.profit_before_income_tax || 0);
          byY.set(y, cur);
        }
        const rows = [...byY.values()].sort((a, b) => a.year.localeCompare(b.year)).map((r) => ({
          year: r.year, months: r.months,
          net_sales: Math.round(r.net_sales),
          gross_profit: Math.round(r.net_sales - r.cogs),
          profit_before_income_tax: Math.round(r.ebt),
          net_margin_pct: Number(((r.ebt / (r.net_sales || 1)) * 100).toFixed(2)),
        }));
        if (rows.length) {
          const last = rows[rows.length - 1], prev = rows[rows.length - 2];
          const extra = prev ? ` Năm ${last.year} đạt **${fmtVnd(last.net_sales)}** so với năm ${prev.year} (**${fmtVnd(prev.net_sales)}**).` : '';
          return {
            ok: true, answer_type: 'tool', source: 'decision_support',
            mode: 'Phân tích động Snapshot (So sánh theo năm)',
            answer: `Tổng hợp kết quả kinh doanh theo năm (${rows.map((r) => r.year).join(', ')}).${extra}`,
            rows,
            labels: { year: 'Năm', months: 'Số tháng', net_sales: 'Doanh thu thuần', gross_profit: 'Lãi gộp', profit_before_income_tax: 'Lãi trước thuế (EBT)', net_margin_pct: 'Biên EBT (%)' },
            memory_turns: turns,
            suggestions: ['Báo cáo lãi lỗ năm 2026 theo tháng', 'Doanh thu cuối tuần so với ngày thường năm 2026', 'Bảng cân đối kế toán hiện tại thế nào?'],
          };
        }
      }
    }

    // 3. Store-specific scorecard OR compare 2 stores OR store ranking / shrinkage / returns
    if (Array.isArray(D.store_pnl) && D.store_pnl.length) {
      const matchedStores = findMatchedStores(nq, D.store_pnl);
      const shrinkMap = new Map((D.shrinkage || []).map((s) => [s.store, s]));
      if (matchedStores.length >= 1 && !/\b(ton kho|lo hang|can han|nhap hang|nhan vien)\b/.test(np)) {
        const rows = matchedStores.map((r) => {
          const sh = shrinkMap.get(r.store) || {};
          return {
            store: r.store,
            net_sales: Math.round(r.net_sales || 0),
            gross_profit: Math.round(r.gross_profit || 0),
            ebitda: Math.round(r.ebitda || 0),
            ebitda_margin_pct: Number(r.ebitda_margin_pct || 0),
            profit_before_income_tax: Math.round(r.profit_before_income_tax || 0),
            shrink_rate_pct: Number(sh.shrink_rate_pct || 0),
            return_rate_pct: Number(sh.return_rate_pct || 0),
          };
        });
        const a = rows[0];
        const summary = rows.length >= 2
          ? `So sánh ${rows.length} chi nhánh: **${a.store}** đạt doanh thu ${fmtVnd(a.net_sales)} (EBITDA ${fmtVnd(a.ebitda)}) so với **${rows[1].store}** đạt ${fmtVnd(rows[1].net_sales)} (EBITDA ${fmtVnd(rows[1].ebitda)}).`
          : `Hồ sơ tài chính **${a.store}**: Doanh thu thuần **${fmtVnd(a.net_sales)}**, Lãi gộp **${fmtVnd(a.gross_profit)}**, Store EBITDA **${fmtVnd(a.ebitda)}** (${fmtPct(a.ebitda_margin_pct)}), EBT **${fmtVnd(a.profit_before_income_tax)}**, Hao hụt **${fmtPct(a.shrink_rate_pct)}**, Trả hàng **${fmtPct(a.return_rate_pct)}**.`;
        return {
          ok: true, answer_type: 'tool', source: 'decision_support',
          mode: 'Phân tích động Snapshot (Hồ sơ & So sánh Cửa hàng)',
          answer: summary, rows,
          labels: { store: 'Cửa hàng', net_sales: 'Doanh thu thuần', gross_profit: 'Lãi gộp', ebitda: 'Store EBITDA', ebitda_margin_pct: 'Biên EBITDA (%)', profit_before_income_tax: 'EBT', shrink_rate_pct: 'Hao hụt (%)', return_rate_pct: 'Trả hàng (%)' },
          memory_turns: turns,
          suggestions: [`Tồn kho tại ${a.store}`, 'EBITDA của từng cửa hàng năm 2026 là bao nhiêu?', 'Cửa hàng nào hao hụt kho cao nhất?'],
        };
      }
      if (/\b(cua hang|chi nhanh)\b/.test(np) && !/\b(ton kho|lo hang|can han|nhan vien)\b/.test(np)) {
        const useShrink = /\b(hao hut|mat mat|huy hang|tra hang)\b/.test(np);
        const metricKey = useShrink ? (/\btra hang\b/.test(np) ? 'return_rate_pct' : 'shrink_rate_pct') : (/\bebitda\b/.test(np) ? 'ebitda' : /\b(ebt|lai rong|loi nhuan truoc thue)\b/.test(np) ? 'profit_before_income_tax' : /\b(lai gop|loi nhuan gop)\b/.test(np) ? 'gross_profit' : 'net_sales');
        let rows = D.store_pnl.map((r) => {
          const sh = shrinkMap.get(r.store) || {};
          return {
            store: r.store, net_sales: Math.round(r.net_sales || 0), gross_profit: Math.round(r.gross_profit || 0),
            ebitda: Math.round(r.ebitda || 0), profit_before_income_tax: Math.round(r.profit_before_income_tax || 0),
            shrink_rate_pct: Number(sh.shrink_rate_pct || 0), return_rate_pct: Number(sh.return_rate_pct || 0),
          };
        });
        if (th) rows = rows.filter((r) => passThreshold(r[metricKey], th));
        rows.sort((a, b) => (asc ? a[metricKey] - b[metricKey] : b[metricKey] - a[metricKey]));
        rows = rows.slice(0, topN);
        return {
          ok: true, answer_type: 'tool', source: 'decision_support',
          mode: 'Phân tích động Snapshot (Xếp hạng & Lọc Cửa hàng)',
          answer: rows.length
            ? `Tìm thấy **${rows.length} cửa hàng**${th ? ` thỏa điều kiện ${th.raw}` : ''}: đứng đầu là **${rows[0].store}** (Doanh thu ${fmtVnd(rows[0].net_sales)}, EBITDA ${fmtVnd(rows[0].ebitda)}).`
            : `Không có cửa hàng nào thỏa điều kiện lọc (${th ? th.raw : ''}).`,
          rows,
          labels: { store: 'Cửa hàng', net_sales: 'Doanh thu thuần', gross_profit: 'Lãi gộp', ebitda: 'Store EBITDA', profit_before_income_tax: 'EBT', shrink_rate_pct: 'Hao hụt (%)', return_rate_pct: 'Trả hàng (%)' },
          memory_turns: turns,
          suggestions: ['So sánh cửa hàng Q.1 và cửa hàng Gò Vấp', 'Cửa hàng nào hao hụt kho cao nhất?', 'Lãi lỗ tháng 10 năm 2026 theo cửa hàng'],
        };
      }
    }

    // 4. Inventory, FEFO Lots, Expiry Rescue & Lost Demand (600 inventory + 500 lots + 25 rescue + 60 lost)
    if (/\b(ton kho|hang ton|sap het|het hang|dut ke|lo hang|can han|het han|fefo|mat don|lost demand|nhap hang|bo sung)\b/.test(np)) {
      if (/\b(mat don|lost demand|thieu hang)\b/.test(np) && Array.isArray(D.lost)) {
        let rows = [...D.lost].sort((a, b) => (asc ? a.short_units - b.short_units : b.short_units - a.short_units));
        if (th) rows = rows.filter((r) => passThreshold(r.short_units, th));
        rows = rows.slice(0, topN);
        return {
          ok: true, answer_type: 'tool', source: 'decision_support',
          mode: 'Phân tích động Snapshot (Đơn mất do thiếu hàng)',
          answer: `Top **${rows.length} SKU** có lượng cầu bị mất do thiếu hàng: dẫn đầu là **${rows[0]?.name}** thiếu **${fmtInt(rows[0]?.short_units)} đơn vị** trên ${fmtInt(rows[0]?.affected_orders)} đơn hàng.`,
          rows,
          labels: { name: 'Sản phẩm', affected_orders: 'Số đơn bị ảnh hưởng', affected_order_lines: 'Số dòng thiếu', short_units: 'Số lượng thiếu hụt' },
          memory_turns: turns,
          suggestions: ['Đề xuất nhập hàng tồn kho', 'Top 10 sản phẩm tồn kho thấp nhất hiện tại', 'Kế hoạch luân chuyển và xả hàng cận hạn'],
        };
      }
      if (/\b(lo hang|can han|het han|fefo)\b/.test(np) && Array.isArray(D.lots)) {
        const matchedStores = findMatchedStores(nq, D.store_pnl || []);
        const storeSet = new Set(matchedStores.map((s) => s.store));
        let rows = D.lots.filter((l) => (!storeSet.size || storeSet.has(l.store)));
        if (th) rows = rows.filter((r) => passThreshold(/\bngay\b/.test(np) ? r.days_to_expiry : r.lot_value, th));
        rows = [...rows].sort((a, b) => Number(a.days_to_expiry) - Number(b.days_to_expiry)).slice(0, topN).map((l) => ({
          id: l.id, store: l.store, product: l.product, quantity: l.quantity,
          days_to_expiry: l.days_to_expiry, expires_on: l.expires_on, lot_value: Math.round(l.lot_value || 0),
        }));
        return {
          ok: true, answer_type: 'tool', source: 'decision_support',
          mode: 'Phân tích động Snapshot (Lô FEFO & Cận hạn)',
          answer: `Hiển thị **${rows.length} lô hàng** sắp đến hạn nhất${matchedStores.length ? ` tại ${matchedStores.map((s) => s.store).join(', ')}` : ''} (tổng ${fmtInt(D.expiry_summary?.exp7_units || 0)} ĐV cận hạn ≤ 7 ngày, rủi ro ${fmtVnd(D.expiry_summary?.at_risk_7d_value || 0)}).`,
          rows,
          labels: { id: 'Mã lô', store: 'Cửa hàng', product: 'Sản phẩm', quantity: 'Số lượng', days_to_expiry: 'Còn lại (ngày)', expires_on: 'Ngày hết hạn', lot_value: 'Giá trị vốn lô' },
          memory_turns: turns,
          suggestions: ['Kế hoạch luân chuyển và xả hàng cận hạn', 'Đề xuất nhập hàng tồn kho', 'Cửa hàng nào hao hụt kho cao nhất?'],
        };
      }
      if (Array.isArray(D.inventory)) {
        const matchedStores = findMatchedStores(nq, D.store_pnl || []);
        const storeSet = new Set(matchedStores.map((s) => s.store));
        // Optional product keyword filter
        const prodMatch = (D.products || []).find((p) => {
          const pn = normPlain(p.name);
          const toks = pn.split(' ').filter((w) => w.length >= 4);
          return toks.length && toks.filter((w) => np.includes(w)).length >= Math.min(2, toks.length);
        });
        let rows = D.inventory.filter((r) => (!storeSet.size || storeSet.has(r.store)) && (!prodMatch || r.product === prodMatch.name));
        rows = rows.map((r) => ({
          store: r.store, product: r.product, available: Math.round(r.available || 0), incoming: Math.round(r.incoming || 0),
          sold_7d: Math.round(r.sold_7d || 0), cover_days: r.sold_28d > 0 ? Number(((r.available / (r.sold_28d / 28))).toFixed(1)) : 999,
          value: Math.round(r.value || 0), supplier_name: r.supplier_name,
        }));
        const sortByVal = /\b(gia tri|tien)\b/.test(np);
        const sortByCover = /\b(do phu|ngay)\b/.test(np);
        const sortKey = sortByCover ? 'cover_days' : sortByVal ? 'value' : 'available';
        if (th) rows = rows.filter((r) => passThreshold(r[sortKey], th));
        rows.sort((a, b) => (asc || /\b(sap het|het hang|dut ke)\b/.test(np) ? a[sortKey] - b[sortKey] : b[sortKey] - a[sortKey]));
        rows = rows.slice(0, topN);
        return {
          ok: true, answer_type: 'tool', source: 'decision_support',
          mode: 'Phân tích động Snapshot (Tồn kho chi tiết SKU × Cửa hàng)',
          answer: `Kết quả lọc tồn kho (${rows.length} dòng${matchedStores.length ? ` tại ${matchedStores.map((s) => s.store).join(', ')}` : ''}${prodMatch ? ` · sản phẩm "${prodMatch.name}"` : ''}${th ? ` · điều kiện ${th.raw}` : ''}).`,
          rows,
          labels: { store: 'Cửa hàng', product: 'Sản phẩm', available: 'Tồn khả dụng', incoming: 'Đang về', sold_7d: 'Bán 7 ngày', cover_days: 'Độ phủ (ngày)', value: 'Giá trị tồn', supplier_name: 'Nhà cung cấp' },
          memory_turns: turns,
          suggestions: ['Đề xuất nhập hàng tồn kho', 'Kế hoạch luân chuyển và xả hàng cận hạn', 'Gom đơn PO theo nhà cung cấp'],
        };
      }
    }

    // 5. Suppliers & PO (10 suppliers)
    if (/\b(nha cung cap|ncc|giao tre|po|don mua|credit hold|mov)\b/.test(np) && Array.isArray(D.supplier_po)) {
      let rows = D.supplier_po.map((s) => ({
        supplier_name: s.supplier_name, terms_days: s.terms_days, late_rate_pct: Number(s.late_rate_pct || 0),
        urgent_lines: s.urgent_lines, total_units: s.total_units,
        total_po_cost: Math.round(s.total_po_cost || 0), overdue_payable: Math.round(s.overdue_payable || 0),
        procurement_status: s.procurement_status,
      }));
      const sortKey = /\b(tre|cham)\b/.test(np) ? 'late_rate_pct' : /\b(no|qua han)\b/.test(np) ? 'overdue_payable' : 'total_po_cost';
      if (th) rows = rows.filter((r) => passThreshold(r[sortKey], th));
      rows.sort((a, b) => (asc ? a[sortKey] - b[sortKey] : b[sortKey] - a[sortKey]));
      rows = rows.slice(0, topN);
      return {
        ok: true, answer_type: 'tool', source: 'decision_support',
        mode: 'Phân tích động Snapshot (Nhà cung cấp & PO)',
        answer: `Phân tích **${rows.length} nhà cung cấp**: Tổng ngân sách PO đề xuất toàn chuỗi **${fmtVnd(D.supplier_po_summary?.total_po_cost || 0)}** (${D.supplier_po_summary?.credit_hold_suppliers || 0} NCC đang giữ đơn Credit Hold). Đứng đầu tiêu chí là **${rows[0]?.supplier_name}** (tỷ lệ trễ ${fmtPct(rows[0]?.late_rate_pct)}, PO ${fmtVnd(rows[0]?.total_po_cost)}).`,
        rows,
        labels: { supplier_name: 'Nhà cung cấp', terms_days: 'Kỳ hạn (ngày)', late_rate_pct: 'Giao trễ (%)', urgent_lines: 'Dòng khẩn', total_units: 'Tổng SL đặt', total_po_cost: 'Ngân sách PO', overdue_payable: 'Nợ quá hạn', procurement_status: 'Trạng thái' },
        memory_turns: turns,
        suggestions: ['Gom đơn PO theo nhà cung cấp', 'Nếu nhà cung cấp giao trễ thêm 4 ngày thì tồn kho bị ảnh hưởng thế nào?', 'Chu kỳ chuyển đổi tiền mặt CCC'],
      };
    }

    // 6. Products, SKUs & Combos (60 products + 20 combos)
    if (/\b(combo|mua kem|gio hang|market basket)\b/.test(np) && Array.isArray(D.combos)) {
      const rows = D.combos.slice(0, topN).map((c) => ({
        product_a: c.product_a, product_b: c.product_b, co_orders: c.co_orders,
        support_pct: c.support_pct, confidence_pct: c.confidence_pct, lift_score: c.lift_score, z_score: c.z_score,
      }));
      return {
        ok: true, answer_type: 'tool', source: 'decision_support',
        mode: 'Phân tích động Snapshot (Giỏ hàng Siêu bội 2×2 + BH-FDR)',
        answer: `Top **${rows.length} cặp sản phẩm hay mua kèm** có ý nghĩa thống kê (kiểm định Siêu bội + BH-FDR): mạnh nhất là **${rows[0]?.product_a} + ${rows[0]?.product_b}** (Lift ${rows[0]?.lift_score}, ${rows[0]?.co_orders} đơn mua kèm).`,
        rows,
        labels: { product_a: 'Sản phẩm A', product_b: 'Sản phẩm B', co_orders: 'Đơn mua kèm', support_pct: 'Support (%)', confidence_pct: 'Confidence (%)', lift_score: 'Lift', z_score: 'Z-score' },
        memory_turns: turns,
        suggestions: ['Top 5 sản phẩm doanh thu cao nhất tháng 11 năm 2026', 'Phân tích ABC tồn kho hiện tại'],
      };
    }
    if (/\b(san pham|sku|mat hang|hang hoa)\b/.test(np) && Array.isArray(D.products)) {
      const sortKey = /\b(san luong|so luong|ban nhieu)\b/.test(np) ? 'units' : /\b(lai gop|loi nhuan|bien)\b/.test(np) ? 'gross_profit' : 'net_sales';
      let rows = D.products.map((p) => ({
        product: p.name, units: Math.round(p.units || 0), net_sales: Math.round(p.net_sales || 0),
        gross_profit: Math.round(p.gross_profit || 0),
        gross_margin_pct: Number((((p.gross_profit || 0) / (p.net_sales || 1)) * 100).toFixed(2)),
      }));
      if (th) rows = rows.filter((r) => passThreshold(r[sortKey], th));
      rows.sort((a, b) => (asc ? a[sortKey] - b[sortKey] : b[sortKey] - a[sortKey]));
      rows = rows.slice(0, topN);
      return {
        ok: true, answer_type: 'tool', source: 'decision_support',
        mode: 'Phân tích động Snapshot (Danh mục 60 SKU)',
        answer: rows.length
          ? `Top **${rows.length} sản phẩm** (${asc ? 'thấp nhất' : 'dẫn đầu'}${th ? `, lọc ${th.raw}` : ''}): đứng đầu là **${rows[0].product}** với doanh thu **${fmtVnd(rows[0].net_sales)}**, sản lượng **${fmtInt(rows[0].units)} ĐV**, biên gộp **${fmtPct(rows[0].gross_margin_pct)}**.`
          : `Không tìm thấy sản phẩm thỏa điều kiện lọc (${th ? th.raw : ''}).`,
        rows,
        labels: { product: 'Sản phẩm', units: 'Sản lượng', net_sales: 'Doanh thu thuần', gross_profit: 'Lợi nhuận gộp', gross_margin_pct: 'Biên gộp (%)' },
        memory_turns: turns,
        suggestions: ['Gợi ý combo sản phẩm hay mua kèm', 'Sản phẩm nào bị mất đơn do thiếu hàng nhiều nhất?', 'Top 10 sản phẩm tồn kho thấp nhất hiện tại'],
      };
    }

    // 7. Customers, VIP, CLV, BG/NBD, Receivables AR & Obligations (20,000 customers + 785 AR + 7,107 obligations)
    if (/\b(cong no|phai thu|no tien|no qua han|ar|ap|nghia vu)\b/.test(np) && Array.isArray(D.receivables)) {
      let rows = D.receivables.map((r) => ({ id: r.id, customer: r.customer, due_at: String(r.due_at || '').slice(0, 10), outstanding: Math.round(r.outstanding || 0) }));
      if (th) rows = rows.filter((r) => passThreshold(r.outstanding, th));
      rows.sort((a, b) => (asc ? a.outstanding - b.outstanding : b.outstanding - a.outstanding));
      const totalAr = rows.reduce((s, r) => s + r.outstanding, 0);
      rows = rows.slice(0, topN);
      return {
        ok: true, answer_type: 'tool', source: 'decision_support',
        mode: 'Phân tích động Snapshot (Công nợ Phải thu AR)',
        answer: `Tổng công nợ phải thu theo bộ lọc đạt **${fmtVnd(totalAr)}** (hiển thị Top ${rows.length} khoản lớn nhất; tên khách tự động ẩn danh khi bật 🔒 Che PII).`,
        rows,
        labels: { id: 'Mã chứng từ', customer: 'Khách hàng', due_at: 'Hạn thanh toán', outstanding: 'Còn phải thu' },
        memory_turns: turns,
        suggestions: ['Chu kỳ chuyển đổi tiền mặt CCC', 'Dự báo dòng tiền 13 tuần tới', 'Khách VIP nào có nguy cơ rời bỏ theo BG/NBD?'],
      };
    }
    if (/\b(khach hang|khach|vip|clv|bg nbd|roi bo|churn|ngu dong|b2b)\b/.test(np) && Array.isArray(D.customers)) {
      if (/\b(roi bo|churn|nguy co|vip nong|ngu dong)\b/.test(np) && Array.isArray(D.vip_at_risk)) {
        let rows = D.vip_at_risk.map((r) => ({
          name: r.name, segment: r.segment, risk_tier: r.risk_tier, recency_days: r.recency_days,
          p_alive: Number(r.p_alive || 0), clv_90d: Math.round(r.clv_90d || 0), revenue_at_risk: Math.round(r.revenue_at_risk || 0),
        }));
        if (th) rows = rows.filter((r) => passThreshold(/\bngay\b/.test(np) ? r.recency_days : r.revenue_at_risk, th));
        rows = rows.slice(0, topN);
        return {
          ok: true, answer_type: 'tool', source: 'decision_support',
          mode: 'Phân tích động Snapshot (Radar VIP BG/NBD & Gamma–Gamma)',
          answer: `Hệ thống ghi nhận **${D.clv_summary?.hot_vip_at_risk_count || 0} VIP Nóng** (ngưng mua 25–90 ngày, doanh thu rủi ro **${fmtVnd(D.clv_summary?.hot_vip_revenue_at_risk || 0)}**). Hiển thị Top ${rows.length} khách ưu tiên giữ chân.`,
          rows,
          labels: { name: 'Khách hàng', segment: 'Phân khúc', risk_tier: 'Mức rủi ro', recency_days: 'Ngày chưa mua', p_alive: 'P(alive)', clv_90d: 'CLV 90 ngày', revenue_at_risk: 'Doanh thu rủi ro' },
          memory_turns: turns,
          suggestions: ['Top 10 khách hàng CLV 90 ngày cao nhất', 'Phân bố hạng thành viên khách hàng'],
        };
      }
      let pool = D.customers;
      if (/\bb2b\b|\bdoanh nghiep\b/.test(np)) pool = pool.filter((c) => c.segment === 'business');
      else if (/\bthan thiet\b|\bloyal\b/.test(np)) pool = pool.filter((c) => c.segment === 'loyal');
      const sortKey = /\bclv\b/.test(np) ? 'clv_90d' : /\b(so don|luot mua|tan suat)\b/.test(np) ? 'purchases' : /\b(ngay|lau nhat|recency)\b/.test(np) ? 'recency_days' : 'net_spend';
      if (th) pool = pool.filter((c) => passThreshold(c[sortKey], th));
      const totalMatched = pool.length;
      const rows = [...pool]
        .sort((a, b) => (asc ? Number(a[sortKey] || 0) - Number(b[sortKey] || 0) : Number(b[sortKey] || 0) - Number(a[sortKey] || 0)))
        .slice(0, topN)
        .map((c) => ({
          customer: c.name, segment: c.segment, clv_segment: c.clv_segment, purchases: c.purchases,
          net_spend: Math.round(c.net_spend || 0), p_alive: Number(c.p_alive || 0), clv_90d: Math.round(c.clv_90d || 0),
        }));
      return {
        ok: true, answer_type: 'tool', source: 'decision_support',
        mode: 'Phân tích động Snapshot (20.000 Khách hàng · BG/NBD)',
        answer: `Có **${fmtInt(totalMatched)} khách hàng** khớp điều kiện (tổng CLV 90 ngày toàn hệ thống **${fmtVnd(D.clv_summary?.predicted_90d_clv_total || 0)}**). Hiển thị Top ${rows.length} khách hàng theo tiêu chí.`,
        rows,
        labels: { customer: 'Khách hàng', segment: 'Phân khúc', clv_segment: 'Nhóm CLV', purchases: 'Số đơn', net_spend: 'Tổng chi tiêu', p_alive: 'P(alive)', clv_90d: 'CLV 90 ngày' },
        memory_turns: turns,
        suggestions: ['Khách VIP nào có nguy cơ rời bỏ theo BG/NBD?', 'Khách hàng nào đang nợ tiền công ty nhiều nhất?'],
      };
    }

    // 8. Forecast (1-28d revenue or 1-13w cash) & MLOps SLA
    if (/\b(du bao|forecast|mlops|sla|wape|conformal)\b/.test(np) && D.forecast) {
      if (/\b(dong tien|tien mat|tuan)\b/.test(np) && Array.isArray(D.forecast.cash)) {
        const w = (np.match(/(\d{1,2})\s*tuan/) || [])[1];
        const rows = D.forecast.cash.slice(0, w ? Math.min(13, Math.max(1, parseInt(w, 10))) : 13);
        const minStress = Math.min(...rows.map((r) => Number(r.stress_balance || 0)));
        return {
          ok: true, answer_type: 'tool', source: 'forecast',
          mode: 'Phân tích động Snapshot (Kế hoạch dòng tiền 3 kịch bản)',
          answer: `Dự báo dòng tiền **${rows.length} tuần tới**: Đáy tiền mặt ở kịch bản căng thẳng là **${fmtVnd(minStress)}**, cuối tuần ${rows.length} theo xu hướng đạt **${fmtVnd(rows[rows.length - 1]?.trend_balance || 0)}**.`,
          rows, memory_turns: turns,
          suggestions: ['Dự báo doanh thu 14 ngày tới', 'Chu kỳ chuyển đổi tiền mặt CCC', 'Sức khỏe mô hình dự báo'],
        };
      }
      if (Array.isArray(D.forecast.sales)) {
        const dCnt = (np.match(/(\d{1,2})\s*ngay/) || [])[1];
        const rows = D.forecast.sales.slice(0, dCnt ? Math.min(28, Math.max(1, parseInt(dCnt, 10))) : 14);
        const tot = rows.reduce((s, r) => s + Number(r.forecast ?? r.prediction ?? 0), 0);
        return {
          ok: true, answer_type: 'tool', source: 'forecast',
          mode: 'Phân tích động Snapshot (Dự báo Conformal CQR + ACI)',
          answer: `Dự báo doanh thu **${rows.length} ngày tới**: Tổng doanh thu kỳ vọng **${fmtVnd(tot)}** (bình quân **${fmtVnd(tot / (rows.length || 1))}/ngày**, dải hiệu chuẩn Conformal 90%).`,
          rows, memory_turns: turns,
          suggestions: ['Dự báo doanh thu 28 ngày tới', 'Dự báo dòng tiền 13 tuần tới', 'Sức khỏe mô hình dự báo'],
        };
      }
    }

    // 9. Cash, Liquidity, Working Capital CCC & Balance Sheet History
    if (/\b(tien mat|thanh khoan|ngan hang|vay|ccc|von luu dong|can doi ke toan|tai san|no phai tra)\b/.test(np)) {
      if (/\b(ccc|von luu dong|dio|dso|dpo)\b/.test(np) && D.working_capital) {
        const wc = D.working_capital;
        return {
          ok: true, answer_type: 'tool', source: 'decision_support',
          mode: 'Phân tích động Snapshot (Vốn lưu động CFO · CCC)',
          answer: `Chu kỳ chuyển đổi tiền mặt **CCC = ${wc.ccc_days} ngày** (DIO ${wc.dio_days} + DSO ${wc.dso_days} − DPO ${wc.dpo_days}). Tồn kho ${fmtVnd(wc.stock)}, Phải thu ${fmtVnd(wc.receivables)}, Phải trả ${fmtVnd(wc.payables)}, Tiền mặt ${fmtVnd(wc.cash)}.`,
          rows: D.working_capital_history || [wc],
          labels: { month: 'Tháng', dio_days: 'DIO', dso_days: 'DSO', dpo_days: 'DPO', ccc_days: 'CCC (ngày)', net_working_capital: 'VLĐ ròng' },
          memory_turns: turns,
          suggestions: ['Dự báo dòng tiền 13 tuần tới', 'Bảng cân đối kế toán hiện tại thế nào?'],
        };
      }
      if (Array.isArray(D.liquidity) && D.liquidity[0]) {
        const liq = D.liquidity[0];
        const totalCash = Number(liq.till_cash || 0) + Number(liq.bank || 0);
        return {
          ok: true, answer_type: 'tool', source: 'decision_support',
          mode: 'Phân tích động Snapshot (Thanh khoản & Tiền mặt)',
          answer: `Tổng tiền mặt & tiền gửi hiện tại **${fmtVnd(totalCash)}** (Tiền tại quầy ${fmtVnd(liq.till_cash)}, Ngân hàng ${fmtVnd(liq.bank)}, Đối soát thẻ chờ về ${fmtVnd(liq.pending_settlement)}, Dư nợ vay ${fmtVnd(liq.loan_principal)}).`,
          rows: (D.balance_history || []).slice(-12),
          labels: { month: 'Tháng', cash: 'Tiền mặt', stock: 'Tồn kho', receivables: 'Phải thu', payables: 'Phải trả' },
          memory_turns: turns,
          suggestions: ['Chu kỳ chuyển đổi tiền mặt CCC', 'Dự báo dòng tiền 13 tuần tới'],
        };
      }
    }

    // 10. General Time-Series Revenue / Gross Profit / EBT / Units / Cashflow for ANY month, quarter, year, date range, or last N days!
    const lastNDays = np.match(/(\d{1,3})\s*ngay\s*(?:gan nhat|gan day|vua qua|qua)/);
    if ((dateRange || lastNDays || months.length || quarter || years.length || /\b(doanh thu|loi nhuan|lai lo|lai gop|ebt|chi phi|san luong|don vi|dong tien|hom nay|hom qua)\b/.test(np)) && Array.isArray(D.daily) && Array.isArray(D.monthly)) {
      const unitMap = new Map((D.daily_units || []).map((u) => [u.day, Number(u.units || 0)]));
      if (dateRange || lastNDays || /\b(hom nay|hom qua|theo ngay)\b/.test(np)) {
        let slice = D.daily;
        let label = 'toàn kỳ';
        if (dateRange) {
          slice = D.daily.filter((r) => r.day >= dateRange.from && r.day <= dateRange.to);
          label = dateRange.from === dateRange.to ? `ngày ${dateRange.from}` : `từ ${dateRange.from} đến ${dateRange.to}`;
        } else if (lastNDays) {
          const n = Math.min(365, Math.max(1, parseInt(lastNDays[1], 10)));
          slice = D.daily.slice(-n);
          label = `${n} ngày gần nhất`;
        } else if (/\bhom qua\b/.test(np)) {
          slice = D.daily.slice(-2, -1);
          label = `ngày hôm qua (${slice[0]?.day || ''})`;
        } else if (/\bhom nay\b/.test(np)) {
          slice = D.daily.slice(-1);
          label = `ngày hiện tại (${slice[0]?.day || ''} — checkpoint đang chạy)`;
        } else if (months.length) {
          slice = D.daily.filter((r) => r.day.startsWith(months[0]));
          label = `tháng ${months[0]}`;
        } else {
          slice = D.daily.slice(-30);
          label = '30 ngày gần nhất';
        }
        let rows = slice.map((r) => ({
          day: r.day, net_sales: Math.round(r.net_sales || 0), cogs: Math.round(r.cogs || 0),
          gross_profit: Math.round((r.net_sales || 0) - (r.cogs || 0)), units: Math.round(unitMap.get(r.day) || 0),
        }));
        if (th) rows = rows.filter((r) => passThreshold(r.net_sales, th));
        const totNet = rows.reduce((s, r) => s + r.net_sales, 0);
        const totGp = rows.reduce((s, r) => s + r.gross_profit, 0);
        const totUnits = rows.reduce((s, r) => s + r.units, 0);
        return {
          ok: true, answer_type: 'tool', source: 'decision_support',
          mode: 'Phân tích động Snapshot (Chuỗi ngày 2022–2026)',
          answer: `Kết quả kinh doanh **${label}** (${rows.length} ngày${th ? `, lọc ${th.raw}` : ''}): Tổng doanh thu thuần **${fmtVnd(totNet)}**, Lãi gộp **${fmtVnd(totGp)}** (${fmtPct((totGp / (totNet || 1)) * 100)}), Sản lượng **${fmtInt(totUnits)} ĐV** (TB **${fmtVnd(totNet / (rows.length || 1))}/ngày**).`,
          rows: rows.slice(-60),
          labels: { day: 'Ngày', net_sales: 'Doanh thu thuần', cogs: 'Giá vốn', gross_profit: 'Lãi gộp', units: 'Sản lượng' },
          memory_turns: turns,
          suggestions: ['Doanh thu cuối tuần so với ngày thường năm 2026', 'Báo cáo lãi lỗ năm 2026 theo tháng', 'Dự báo doanh thu 14 ngày tới'],
        };
      }
      // Monthly / Quarterly / Yearly filter
      let mRows = D.monthly.map((m) => ({
        month: String(m.month).slice(0, 7), net_sales: Math.round(m.net_sales || 0), cogs: Math.round(m.cogs || 0),
        gross_profit: Math.round((m.net_sales || 0) - (m.cogs || 0)), expenses: Math.round(m.expenses || 0),
        profit_before_income_tax: Math.round(m.profit_before_income_tax || 0),
      }));
      let scopeLbl = 'toàn bộ 60 tháng (2022–2026)';
      if (months.length) {
        mRows = mRows.filter((r) => months.includes(r.month));
        scopeLbl = `tháng ${months.join(', ')}`;
      } else if (quarter) {
        mRows = mRows.filter((r) => quarter.months.includes(r.month));
        scopeLbl = quarter.label;
      } else if (years.length) {
        mRows = mRows.filter((r) => years.includes(r.month.slice(0, 4)));
        scopeLbl = `năm ${years.join(', ')}`;
      }
      if (th) mRows = mRows.filter((r) => passThreshold(/\b(ebt|loi nhuan|lai)\b/.test(np) ? r.profit_before_income_tax : r.net_sales, th));
      if (/\b(cao nhat|thap nhat|top)\b/.test(np)) {
        const sk = /\b(ebt|loi nhuan|lai truoc thue)\b/.test(np) ? 'profit_before_income_tax' : 'net_sales';
        mRows = [...mRows].sort((a, b) => (asc ? a[sk] - b[sk] : b[sk] - a[sk])).slice(0, topN);
      }
      const totNet = mRows.reduce((s, r) => s + r.net_sales, 0);
      const totGp = mRows.reduce((s, r) => s + r.gross_profit, 0);
      const totEbt = mRows.reduce((s, r) => s + r.profit_before_income_tax, 0);
      return {
        ok: true, answer_type: 'tool', source: 'decision_support',
        mode: 'Phân tích động Snapshot (Báo cáo P&L 60 Tháng)',
        answer: mRows.length
          ? `Tổng hợp **${scopeLbl}** (${mRows.length} tháng${th ? `, lọc ${th.raw}` : ''}): Doanh thu thuần **${fmtVnd(totNet)}**, Lãi gộp **${fmtVnd(totGp)}** (${fmtPct((totGp / (totNet || 1)) * 100)}), Lợi nhuận trước thuế (EBT) **${fmtVnd(totEbt)}** (${fmtPct((totEbt / (totNet || 1)) * 100)}).`
          : `Không có tháng nào khớp điều kiện (${scopeLbl}${th ? `, ${th.raw}` : ''}).`,
        rows: mRows,
        labels: { month: 'Tháng', net_sales: 'Doanh thu thuần', cogs: 'Giá vốn', gross_profit: 'Lãi gộp', expenses: 'Chi phí', profit_before_income_tax: 'EBT (Lãi trước thuế)' },
        memory_turns: turns,
        suggestions: ['So sánh doanh thu năm 2025 và năm 2026', 'EBITDA của từng cửa hàng năm 2026 là bao nhiêu?', 'Chu kỳ chuyển đổi tiền mặt CCC'],
      };
    }

    return null;
  }

  // ---- Curated 57 Live Verified Q&A Matcher ----
  function expandQueryForMatch(rawQ) {
    let s = normPlain(rawQ);
    s = s
      .replace(/\b(xuat sac|gioi nhat|ban gioi|ban tot|ban nhieu nhat|ban chay|hot nhat|top performer|best)\b/g, 'doanh thu cao nhat')
      .replace(/\b(thang nay|thang gan nhat|thang roi|thang vua qua|thang vua roi|thang truoc)\b/g, 'thang 11 nam 2026')
      .replace(/\b(nam nay)\b/g, 'nam 2026');
    if (/\bthang\b/.test(s) && !/\bthang\s*\d+\b/.test(s) && !/\btheo thang\b/.test(s)) {
      s = s.replace(/\bthang\b/, 'thang 11 nam 2026');
    }
    return s;
  }

  function matchCurated(question, entries) {
    const nq = expandQueryForMatch(question);
    const rawPlain = normPlain(question);
    // If question has a specific threshold, date range, non-2026 year, day-of-week, custom horizon, or specific store name, prefer Dynamic Engine!
    if (parseThreshold(normVi(question)) || extractDateRange(normVi(question))) return null;
    const yrs = extractYears(nq);
    if (yrs.some((y) => y !== '2026')) return null;
    if (/\b(cuoi tuan|ngay thuong|theo thu|thu trong tuan|tung thu|quy [1-4]|hom qua)\b/.test(rawPlain)) return null;
    if (/\b(\d{1,3})\s*ngay\s*(?:gan nhat|gan day|vua qua)\b/.test(rawPlain) && !/\bdu bao\b/.test(rawPlain)) return null;
    const fcDays = rawPlain.match(/\bdu bao\b.*\b(\d{1,2})\s*ngay/);
    if (fcDays && fcDays[1] !== '14') return null;
    const ms = extractMonths(nq);
    if (ms.length && ms.some((m) => !['2026-10', '2026-11'].includes(m))) return null;
    if (/\b(go vap|thu duc|binh thanh|tan binh|phu nhuan|tan phu|quan 1|quan 3|quan 7|quan 10|q 1|q 3|q 7|q 10)\b/.test(rawPlain)) return null;

    const exact = entries.find((e) => e.norm === nq || e.norm === rawPlain);
    if (exact) return { entry: exact, score: 1.0 };

    const stop = new Set(['la', 'bao', 'nhieu', 'cho', 'toi', 'xem', 'cua', 'cac', 'nhung', 'nao', 'the', 'trong', 've', 'gi', 'co', 'va', 'o', 'tai', 'nam', 'hay', 'duoc', 'hien', 'nhat', 'top', '5', '10']);
    const qToks = nq.split(' ').filter((t) => t && !stop.has(t));
    if (!qToks.length) return null;
    const qSet = new Set(qToks);
    const domainKeys = ['nhan vien', 'cua hang', 'san pham', 'danh muc', 'khach hang', 'vip', 'ton kho', 'can han', 'nha cung cap', 'po', 'ccc', 'ebitda', 'lai lo', 'du bao', 'dong tien', 'tra hang', 'hao hut', 'combo', 'thue', 'can doi', 'bat thuong', 'kenh', 'bang gia'];
    const qDomains = domainKeys.filter((k) => nq.includes(k));

    let best = null;
    let bestScore = 0;
    for (const e of entries) {
      const eDomains = domainKeys.filter((k) => e.norm.includes(k));
      if (qDomains.length && !qDomains.some((d) => eDomains.includes(d))) continue;
      if (eDomains.includes('nhan vien') && !qDomains.includes('nhan vien')) continue;
      if (eDomains.includes('hao hut') && !qDomains.includes('hao hut')) continue;
      if (eDomains.includes('tra hang') && !qDomains.includes('tra hang')) continue;
      if (eDomains.includes('bang gia') && !nq.includes('gia')) continue;
      const qWantsOrders = /\b(so don|nhieu don|it don|don hang)\b/.test(nq) && !/\bdoanh thu\b/.test(nq);
      const eIsOrders = /\b(so don|don hang)\b/.test(e.norm);
      if (qWantsOrders && !eIsOrders) continue;
      if (eIsOrders && !qWantsOrders) continue;
      const eToks = (e.tokens || []).filter((t) => !stop.has(t));
      if (!eToks.length) continue;
      const eSet = new Set(eToks);
      let inter = 0;
      for (const t of qSet) if (eSet.has(t)) inter++;
      if (!inter) continue;
      const prec = inter / qSet.size;
      const rec = inter / eSet.size;
      let f1 = (2 * prec * rec) / (prec + rec);
      const qm = nq.match(/thang\s*(\d+)/);
      const em = e.norm.match(/thang\s*(\d+)/);
      if (qm && em && qm[1] === em[1]) f1 += 0.12;
      else if (qm && em && qm[1] !== em[1]) f1 -= 0.18;
      if (f1 > bestScore) { bestScore = f1; best = e; }
    }
    if (best && bestScore >= 0.52) return { entry: best, score: bestScore };
    return null;
  }

  function searchKb(question) {
    if (!cacheKb || !cacheKb.length) return [];
    const nq = normPlain(question);
    if (!DOC_INTENT_RE.test(nq)) return [];
    const stop = new Set(['la', 'gi', 'nhu', 'the', 'nao', 'cua', 'cac', 'trong', 'cho', 'toi', 'hoi', 've', 'co', 'va']);
    const qTokens = nq.split(' ').filter((t) => t.length >= 2 && !stop.has(t));
    if (!qTokens.length) return [];
    const scored = [];
    for (const ch of cacheKb) {
      let score = 0;
      for (const tok of qTokens) {
        if (ch.norm_heading.includes(tok)) score += 2.5;
        if (ch.norm_text.includes(tok)) score += 1.0;
      }
      if (score >= 3.0) scored.push({ score, ch });
    }
    scored.sort((a, b) => b.score - a.score);
    return scored.slice(0, 3);
  }

  async function handleChat(endpoint, body) {
    const rawQ = String(body.question || body.message || '').trim();
    const sid = String(body.session_id || 'demo');
    const q = expandFollowUp(rawQ, sid);
    const turns = (sessionTurns.get(sid) || 0) + 1;
    sessionTurns.set(sid, turns);

    if (SQLI_RE.test(q)) {
      return {
        ok: true, answer_type: 'tool', direct: true, blocked: true, source: 'security_guard',
        mode: 'Lớp phòng thủ SQLi (GitHub Pages Demo)',
        answer: 'Chatbot chỉ hỗ trợ đọc dữ liệu. Yêu cầu chứa từ khóa ghi/xóa hoặc truy cập hệ thống đã bị chặn ngay ở lớp tiền lọc bảo mật.',
        rows: [], memory_turns: turns,
        suggestions: ['Chu kỳ chuyển đổi tiền mặt CCC', 'Lãi lỗ tháng 10 năm 2026 theo cửa hàng', 'Đề xuất nhập hàng tồn kho'],
      };
    }
    if (PII_RE.test(normPlain(q))) {
      return {
        ok: true, answer_type: 'tool', direct: true, blocked: true, source: 'security_guard',
        mode: 'Bảo vệ PII & Phân quyền cột (NĐ 13/2023/NĐ-CP)',
        answer: 'Hiện chỉ hỗ trợ thống kê số lượng nhân sự và xếp hạng doanh thu nhân viên; không tra cứu lương cá nhân, bảng lương hay số điện thoại khách hàng.',
        rows: [], memory_turns: turns,
        suggestions: ['Top 5 nhân viên có doanh thu cao nhất tháng 11 năm 2026', 'Có bao nhiêu nhân viên ở các cửa hàng?', 'số nhân viên của 2 cửa hàng có doanh thu cao nhất'],
      };
    }

    sessionLastQ.set(sid, q);

    // 1. Curated 57 live verified SQL & Tool entries (exact PostgreSQL results including employee attribution, hourly, category, VAT, nested CTE)
    const demo = await getChatDemo();
    const hit = matchCurated(q, demo.entries || []);
    if (hit) {
      const { prepare, execute } = hit.entry;
      if (endpoint === '/api/ask') {
        if (execute) {
          return { ...prepare, ...execute, answer_type: 'tool', sql: prepare.sql || execute.sql, mode: (execute.mode || prepare.mode || 'Snapshot Demo') + ' · GitHub Pages', memory_turns: turns };
        }
        return { ...prepare, answer_type: 'tool', memory_turns: turns };
      }
      if (execute && prepare.sql && prepare.answer_type !== 'tool') {
        const planId = 'ghplan-' + Math.random().toString(36).slice(2, 10);
        pendingPlans.set(planId, { ...prepare, ...execute, plan_id: planId, memory_turns: turns });
        return { ...prepare, plan_id: planId, memory_turns: turns };
      }
      return { ...prepare, answer_type: 'tool', memory_turns: turns };
    }

    // 2. Full 18-Table Dynamic Client-Side Analytical Engine over data.json
    const snapAns = await answerFromSnapshot(q, turns);
    if (snapAns) return snapAns;

    // 3. Strict BM25 RAG over knowledge_base/*.md for docs/formula/process questions
    await getKb();
    const kbHits = searchKb(q);
    if (kbHits.length) {
      const citations = kbHits.map((h) => `• [${h.ch.file} — ${h.ch.heading}]: ${h.ch.text.slice(0, 320).replace(/\n+/g, ' ')}…`);
      return {
        ok: true, answer_type: 'tool', direct: true, source: 'knowledge_base',
        mode: 'RAG BM25 Kho tri thức nội bộ (GitHub Pages Demo)',
        answer: 'Kết quả tra cứu từ kho tri thức `knowledge_base/`:\n\n' + citations.join('\n\n'),
        rows: kbHits.map((h) => ({ source: h.ch.file, section: h.ch.heading, relevance: Number(h.score.toFixed(1)) })),
        labels: { source: 'Tài liệu', section: 'Mục', relevance: 'Điểm khớp' },
        memory_turns: turns,
        suggestions: ['Chu kỳ chuyển đổi tiền mặt CCC', 'Dự báo doanh thu 14 ngày tới', 'Đề xuất nhập hàng tồn kho'],
      };
    }

    // 4. Transparent fallback when question is outside the 18 snapshot tables (e.g. arbitrary multi-table SQL / LLM reasoning)
    return {
      ok: true, answer_type: 'tool', direct: true, source: 'demo_guide',
      mode: 'Chế độ GitHub Pages Static Snapshot Demo',
      answer:
        'Câu hỏi này cần truy vấn SQL chi tiết trên CSDL gốc 34 triệu dòng hoặc suy luận LLM Ollama 7.6B cục bộ (không khả dụng trên host tĩnh GitHub Pages). ' +
        'Trên bản live này, bạn có thể hỏi tự do về **doanh thu/P&L mọi tháng/quý/năm 2022–2026**, **so sánh 2 kỳ/2 cửa hàng**, **cuối tuần vs ngày thường**, **tồn kho & lô FEFO theo cửa hàng**, **nhà cung cấp**, **20.000 khách hàng & VIP BG/NBD**, **công nợ**, **dự báo 28 ngày/13 tuần** hoặc bấm gợi ý bên dưới!',
      rows: [], memory_turns: turns,
      suggestions: [
        'So sánh doanh thu năm 2025 và năm 2026',
        'Doanh thu cuối tuần so với ngày thường năm 2026',
        'So sánh cửa hàng Q.1 và cửa hàng Gò Vấp',
        'Tồn kho tại cửa hàng Gò Vấp sắp hết',
        'Top 5 nhân viên có doanh thu cao nhất tháng 11 năm 2026',
        'Tháng nào năm 2026 có doanh thu trên 35 tỷ?',
      ],
    };
  }

  window.fetch = async function (input, init) {
    const rawUrl = typeof input === 'string' ? input : input && input.url ? input.url : '';
    const method = ((init && init.method) || 'GET').toUpperCase();
    let urlObj;
    try { urlObj = new URL(rawUrl, window.location.href); } catch { return realFetch(input, init); }
    const p = urlObj.pathname;
    const apiIdx = p.indexOf('/api/');
    if (apiIdx === -1) return realFetch(input, init);
    const apiPath = p.slice(apiIdx);

    let body = {};
    if (init && init.body && typeof init.body === 'string') {
      try { body = JSON.parse(init.body); } catch {}
    }

    if (apiPath === '/api/data') return jsonResp(await getData());
    if (apiPath === '/api/status') return jsonResp(await getStatus());
    if (apiPath === '/api/briefing') return jsonResp(await getBriefing());
    if (apiPath === '/api/refresh') return jsonResp({ ok: true, status: await getStatus(), message: 'Đã đồng bộ snapshot tĩnh trên GitHub Pages Demo.' });
    if (apiPath === '/api/sales-breakdown') return jsonResp(await handleSalesBreakdown(urlObj));
    if (apiPath === '/api/decisions' && method === 'GET') return jsonResp(summarizeDecisions(await loadDecisionsState()));
    if (apiPath === '/api/decisions' && method === 'POST') return jsonResp(await handleDecisionsPost(body));
    if (apiPath === '/api/decisions/manage' && method === 'POST') return jsonResp(await handleDecisionsManage(body));
    if (apiPath === '/api/ask' || apiPath === '/api/prepare') return jsonResp(await handleChat(apiPath, body));
    if (apiPath === '/api/execute') {
      const plan = pendingPlans.get(body.plan_id);
      if (!plan) return jsonResp({ error: 'Phiên xác nhận đã hết hạn trong bản Demo tĩnh, vui lòng hỏi lại.' }, 400);
      return jsonResp(plan);
    }
    if (apiPath === '/api/session/reset') {
      if (body.session_id) { sessionTurns.delete(body.session_id); sessionLastQ.delete(body.session_id); }
      return jsonResp({ ok: true });
    }
    if (apiPath === '/api/feedback/learning') return jsonResp(loadFeedbackState());
    if (apiPath === '/api/feedback') {
      const st = loadFeedbackState();
      if (body.rating === 'helpful') st.total_helpful += 1;
      else st.total_needs_improvement += 1;
      saveFeedbackState(st);
      return jsonResp({ ok: true, id: Date.now() }, 201);
    }
    if (apiPath === '/api/feedback/signal') return jsonResp({ ok: true }, 201);
    if (apiPath === '/api/feedback/synonyms') {
      const st = loadFeedbackState();
      if (body.action === 'add' && body.source_term && body.target_term) {
        st.synonyms.push({ id: Date.now(), source_term: body.source_term, target_term: body.target_term, active: true });
      } else if (body.action === 'toggle') {
        const s = st.synonyms.find((x) => String(x.id) === String(body.id));
        if (s) s.active = !s.active;
      } else if (body.action === 'delete') {
        st.synonyms = st.synonyms.filter((x) => String(x.id) !== String(body.id));
      }
      saveFeedbackState(st);
      return jsonResp({ ok: true, ...st }, 201);
    }

    return realFetch(input, init);
  };

  // Inject subtle GitHub Pages Interactive Demo ribbon (hidden when printing A4)
  window.addEventListener('DOMContentLoaded', () => {
    if (document.getElementById('ghpages-demo-bar')) return;
    const style = document.createElement('style');
    style.textContent =
      '#ghpages-demo-bar{position:fixed;right:14px;bottom:14px;z-index:9999;display:flex;align-items:center;gap:10px;flex-wrap:wrap;background:#0d232d;color:#eef6f8;padding:8px 13px;border-radius:999px;font:500 12px/1.3 system-ui,-apple-system,sans-serif;box-shadow:0 8px 24px rgba(13,35,45,.28);border:1px solid rgba(150,205,212,.35)}' +
      '#ghpages-demo-bar b{color:#7ee0ec}#ghpages-demo-bar a{color:#a8eef5;text-decoration:none;border-bottom:1px dotted rgba(168,238,245,.5)}#ghpages-demo-bar a:hover{color:#fff}#ghpages-demo-bar button{background:transparent;border:0;color:#9fc2cc;cursor:pointer;font-size:14px;padding:0 2px;line-height:1}' +
      '@media print{#ghpages-demo-bar{display:none!important}}';
    document.head.appendChild(style);
    const bar = document.createElement('div');
    bar.id = 'ghpages-demo-bar';
    bar.innerHTML =
      '<span><b>⚡ Live Demo</b> · GitHub Pages (18-Table Dynamic Engine)</span>' +
      '<a href="https://github.com/dantq/business-digital-twin" target="_blank" rel="noopener">GitHub</a>' +
      '<a href="https://github.com/dantq/business-digital-twin/blob/main/Khoa-Luan-Tot-Nghiep.pdf" target="_blank" rel="noopener">Khóa luận PDF</a>' +
      '<a href="https://github.com/dantq/business-digital-twin/blob/main/Slide-Bao-Ve-Khoa-Luan-HUET.pptx" target="_blank" rel="noopener">Slide 22 trang</a>' +
      '<button type="button" title="Ẩn thanh thông báo" aria-label="Đóng">✕</button>';
    bar.querySelector('button').onclick = () => bar.remove();
    document.body.appendChild(bar);
  });
})();
