/* GitHub Pages Live Interactive Snapshot Demo Shim
 * Intercepts /api/* requests client-side so all 8 Cockpit tabs, 4 roles + PII,
 * What-If simulator, 2-step Decisions (localStorage), and Snapshot/BM25 Assistant
 * run 100% statically on GitHub Pages with zero backend dependencies.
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
      .replace(/[^a-z0-9]+/g, ' ')
      .trim();
  }

  async function loadJson(name) {
    const r = await realFetch(DEMO_DATA_URL(name));
    if (!r.ok) throw new Error('Failed to load static demo asset: ' + name);
    return r.json();
  }

  async function getData() {
    if (!cacheData) cacheData = await loadJson('data.json');
    return cacheData;
  }
  async function getStatus() {
    if (!cacheStatus) cacheStatus = await loadJson('status.json');
    return cacheStatus;
  }
  async function getBriefing() {
    if (!cacheBriefing) cacheBriefing = await loadJson('briefing.json');
    return cacheBriefing;
  }
  async function getChatDemo() {
    if (!cacheChatDemo) cacheChatDemo = await loadJson('chat-demo.json');
    return cacheChatDemo;
  }
  async function getKb() {
    if (!cacheKb) cacheKb = await loadJson('kb-index.json');
    return cacheKb;
  }
  async function getSalesDefault() {
    if (!cacheSalesDefault) cacheSalesDefault = await loadJson('sales-breakdown-default.json');
    return cacheSalesDefault;
  }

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
    try {
      localStorage.setItem(LS_DECISIONS, JSON.stringify(list));
    } catch {}
  }

  function summarizeDecisions(list) {
    const approved = list.filter((d) => d.status === 'approved');
    const poOut = approved
      .filter((d) => (d.impact_group || 'outflow') === 'outflow')
      .reduce((s, d) => s + Number(d.amount_vnd || 0), 0);
    const prot = approved
      .filter((d) => d.impact_group === 'protected')
      .reduce((s, d) => s + Number(d.amount_vnd || 0), 0);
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
    const dup = list.find(
      (d) => d.status === 'approved' && d.decision_type === dtype && d.scope_target === scope && d.as_of_key === asOfKey
    );
    if (dup) {
      return {
        ok: true,
        duplicate: true,
        message: `Quyết định "${dup.decision_type_label}" cho phạm vi ${scope} đã được duyệt trước đó (khóa Idempotent chống ghi trùng ngân sách).`,
        decision: dup,
        ...summarizeDecisions(list),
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
      created_at_display: new Intl.DateTimeFormat('vi-VN', {
        day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit',
      }).format(now) + ' (Demo)',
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
      ok: true,
      duplicate: false,
      superseded_count: supersededCount,
      decision: rec,
      message: supersededCount
        ? `Đã phê duyệt ${typeLabel} (tự động gộp ${supersededCount} lệnh PO khẩn cấp trước đó vào gói NCC).`
        : `Đã phê duyệt ${typeLabel} (lưu trình duyệt ở chế độ GitHub Pages Demo).`,
      ...summarizeDecisions(list),
    };
  }

  async function handleDecisionsManage(body) {
    const list = await loadDecisionsState();
    const uid = body.decision_uid;
    const action = body.action || 'revoke';
    const item = list.find((d) => d.decision_uid === uid);
    if (!item) return { ok: false, error: 'Không tìm thấy bản ghi quyết định.', ...summarizeDecisions(list) };
    if (action === 'revoke') {
      item.status = 'revoked';
      item.status_label = 'Đã thu hồi';
      item.revoke_reason = String(body.reason || 'Thu hồi trong phiên Demo');
    } else if (action === 'delete') {
      const idx = list.indexOf(item);
      if (idx >= 0) list.splice(idx, 1);
    }
    saveDecisionsState(list);
    return { ok: true, ...summarizeDecisions(list) };
  }

  // ---- Dynamic Sales Breakdown (from static data.json) ----
  async function handleSalesBreakdown(urlObj) {
    const def = await getSalesDefault();
    const dFrom = urlObj.searchParams.get('from') || def.date_from;
    const dTo = urlObj.searchParams.get('to') || def.date_to;
    if (dFrom === def.date_from && dTo === def.date_to) return def;
    const full = await getData();
    const D = full.data || {};
    const daily = (D.daily || []).filter((r) => {
      const day = String(r.day || r.date || '').slice(0, 10);
      return day >= dFrom && day <= dTo;
    });
    const totalRangeNet = daily.reduce((s, r) => s + Number(r.net_sales || r.revenue || 0), 0);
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
    return {
      ...def,
      date_from: dFrom,
      date_to: dTo,
      stores: scaleRows(def.stores),
      channels: scaleRows(def.channels),
      products: scaleRows(def.products),
      store_pnl: def.store_pnl,
      demo_scaled: true,
    };
  }

  // ---- Feedback & Synonym Learning (localStorage) ----
  function loadFeedbackState() {
    try {
      const raw = localStorage.getItem(LS_FEEDBACK);
      if (raw) return JSON.parse(raw);
    } catch {}
    return {
      total_helpful: 0,
      total_needs_improvement: 0,
      helpful_rate_pct: null,
      pending_count: 0,
      pending_items: [],
      synonyms: [],
      active_synonym_count: 0,
      intent_scores: [],
    };
  }
  function saveFeedbackState(st) {
    const tot = st.total_helpful + st.total_needs_improvement;
    st.helpful_rate_pct = tot ? Math.round((st.total_helpful / tot) * 1000) / 10 : null;
    st.active_synonym_count = (st.synonyms || []).filter((s) => s.active !== false).length;
    try {
      localStorage.setItem(LS_FEEDBACK, JSON.stringify(st));
    } catch {}
    return st;
  }

  // ---- Client-side Security + Snapshot Match + BM25 RAG Assistant ----
  const SQLI_RE = /\b(drop|delete|truncate|alter|update|insert|create|grant|revoke|copy|pg_read_file|pg_shadow|pg_sleep|xp_cmdshell|union\s+select|information_schema)\b|--|;\s*(select|drop|delete|update|insert)/i;
  const PII_RE = /\b(luong|monthly_salary|bang\s+luong|tien\s+luong|payroll|so\s+dien\s+thoai|sdt|phone|email\s+khach)\b/i;

  function searchKb(question) {
    if (!cacheKb || !cacheKb.length) return [];
    const qTokens = normVi(question).split(' ').filter((t) => t.length >= 2);
    if (!qTokens.length) return [];
    const scored = [];
    for (const ch of cacheKb) {
      let score = 0;
      for (const tok of qTokens) {
        if (ch.norm_heading.includes(tok)) score += 2.2;
        if (ch.norm_text.includes(tok)) score += 1.0;
      }
      if (score >= 2.2) scored.push({ score, ch });
    }
    scored.sort((a, b) => b.score - a.score);
    return scored.slice(0, 3);
  }

  function matchCurated(question, entries) {
    const nq = normVi(question);
    // 1. Exact normalized match
    const exact = entries.find((e) => e.norm === nq);
    if (exact) return { entry: exact, score: 1.0 };
    // 2. Token overlap (Jaccard + containment)
    const stop = new Set(['la', 'bao', 'nhieu', 'cho', 'toi', 'xem', 'cua', 'cac', 'nhung', 'nao', 'the', 'trong', 've', 'gi', 'co', 'va', 'o', 'tai', 'nam']);
    const qToks = nq.split(' ').filter((t) => t && !stop.has(t));
    if (!qToks.length) return null;
    const qSet = new Set(qToks);
    let best = null;
    let bestScore = 0;
    for (const e of entries) {
      const eToks = (e.tokens || []).filter((t) => !stop.has(t));
      if (!eToks.length) continue;
      const eSet = new Set(eToks);
      let inter = 0;
      for (const t of qSet) if (eSet.has(t)) inter++;
      if (!inter) continue;
      const prec = inter / qSet.size;
      const rec = inter / eSet.size;
      const f1 = (2 * prec * rec) / (prec + rec);
      if (f1 > bestScore) {
        bestScore = f1;
        best = e;
      }
    }
    if (best && bestScore >= 0.56) return { entry: best, score: bestScore };
    return null;
  }

  async function handleChat(endpoint, body) {
    const q = String(body.question || body.message || '').trim();
    const sid = String(body.session_id || 'demo');
    const turns = (sessionTurns.get(sid) || 0) + 1;
    sessionTurns.set(sid, turns);

    if (SQLI_RE.test(q)) {
      return {
        ok: true,
        direct: true,
        blocked: true,
        mode: 'Lớp phòng thủ SQLi (GitHub Pages Demo)',
        answer: 'Chatbot chỉ hỗ trợ đọc dữ liệu. Yêu cầu chứa từ khóa ghi/xóa hoặc truy cập hệ thống đã bị chặn ngay ở lớp tiền lọc bảo mật.',
        rows: [],
        session_turns: turns,
        suggestions: ['Chu kỳ chuyển đổi tiền mặt CCC', 'Lãi lỗ tháng 10 năm 2026 theo cửa hàng', 'Đề xuất nhập hàng tồn kho'],
      };
    }
    if (PII_RE.test(normVi(q))) {
      return {
        ok: true,
        direct: true,
        blocked: true,
        mode: 'Bảo vệ PII & Phân quyền cột (NĐ 13/2023/NĐ-CP)',
        answer: 'Hiện chỉ hỗ trợ thống kê số lượng nhân sự và doanh thu tổng hợp; không tra cứu lương cá nhân, bảng lương hay số điện thoại khách hàng.',
        rows: [],
        session_turns: turns,
        suggestions: ['Có bao nhiêu nhân viên ở các cửa hàng?', 'Khách VIP nào có nguy cơ rời bỏ theo BG/NBD?', 'số nhân viên của 2 cửa hàng có doanh thu cao nhất'],
      };
    }

    const demo = await getChatDemo();
    const hit = matchCurated(q, demo.entries || []);
    if (hit) {
      const { prepare, execute } = hit.entry;
      if (endpoint === '/api/ask') {
        if (execute) {
          return {
            ...prepare,
            ...execute,
            sql: prepare.sql || execute.sql,
            mode: (execute.mode || prepare.mode || 'Snapshot Demo') + ' · GitHub Pages Demo',
            session_turns: turns,
          };
        }
        return { ...prepare, session_turns: turns };
      }
      // /api/prepare (2-step flow on /chat)
      if (execute && prepare.sql && !prepare.direct) {
        const planId = 'ghplan-' + Math.random().toString(36).slice(2, 10);
        pendingPlans.set(planId, { ...prepare, ...execute, plan_id: planId, session_turns: turns });
        return { ...prepare, plan_id: planId, session_turns: turns };
      }
      return { ...prepare, session_turns: turns };
    }

    // Fallback to live client-side Vietnamese BM25 RAG over knowledge_base/*.md
    await getKb();
    const kbHits = searchKb(q);
    if (kbHits.length) {
      const citations = kbHits.map((h) => `• [${h.ch.file} — ${h.ch.heading}]: ${h.ch.text.slice(0, 320).replace(/\n+/g, ' ')}…`);
      return {
        ok: true,
        direct: true,
        mode: 'RAG BM25 Kho tri thức nội bộ (GitHub Pages Demo)',
        answer: 'Kết quả tra cứu từ kho tri thức `knowledge_base/`:\n\n' + citations.join('\n\n'),
        rows: kbHits.map((h) => ({ source: h.ch.file, section: h.ch.heading, relevance: Number(h.score.toFixed(1)) })),
        columns: ['source', 'section', 'relevance'],
        session_turns: turns,
        suggestions: [
          'Chu kỳ chuyển đổi tiền mặt CCC',
          'Dự báo doanh thu 14 ngày tới',
          'Đề xuất nhập hàng tồn kho',
          'số nhân viên của 2 cửa hàng có doanh thu cao nhất',
        ],
      };
    }

    return {
      ok: true,
      direct: true,
      mode: 'Chế độ GitHub Pages Static Snapshot Demo',
      answer:
        'Bạn đang xem bản **Live Interactive Snapshot Demo trên GitHub Pages** (chỉ có web tĩnh, không kết nối máy chủ PostgreSQL 34 triệu dòng hay Ollama 7.6B cục bộ). ' +
        'Hãy bấm một trong các **40+ câu hỏi nghiệp vụ & SQL đã kiểm chứng bên dưới** (hoặc các thẻ gợi ý trên trang), hoặc chạy `start-analytics.bat` trên máy cục bộ để mở khóa truy vấn Text-to-SQL tự do và Ollama AI!',
      rows: [],
      session_turns: turns,
      suggestions: [
        'Gom đơn PO theo nhà cung cấp',
        'Chu kỳ chuyển đổi tiền mặt CCC',
        'Khách VIP nào có nguy cơ rời bỏ theo BG/NBD?',
        'số nhân viên của 2 cửa hàng có doanh thu cao nhất',
        'Lãi lỗ tháng 10 năm 2026 theo cửa hàng',
        'Dự báo doanh thu 14 ngày tới',
      ],
    };
  }

  window.fetch = async function (input, init) {
    const rawUrl = typeof input === 'string' ? input : input && input.url ? input.url : '';
    const method = ((init && init.method) || 'GET').toUpperCase();
    let urlObj;
    try {
      urlObj = new URL(rawUrl, window.location.href);
    } catch {
      return realFetch(input, init);
    }
    const p = urlObj.pathname;
    const apiIdx = p.indexOf('/api/');
    if (apiIdx === -1) return realFetch(input, init);
    const apiPath = p.slice(apiIdx);

    let body = {};
    if (init && init.body && typeof init.body === 'string') {
      try {
        body = JSON.parse(init.body);
      } catch {}
    }

    if (apiPath === '/api/data') return jsonResp(await getData());
    if (apiPath === '/api/status') return jsonResp(await getStatus());
    if (apiPath === '/api/briefing') return jsonResp(await getBriefing());
    if (apiPath === '/api/refresh') {
      return jsonResp({ ok: true, status: await getStatus(), message: 'Đã đồng bộ snapshot tĩnh trên GitHub Pages Demo.' });
    }
    if (apiPath === '/api/sales-breakdown') return jsonResp(await handleSalesBreakdown(urlObj));
    if (apiPath === '/api/decisions' && method === 'GET') {
      return jsonResp(summarizeDecisions(await loadDecisionsState()));
    }
    if (apiPath === '/api/decisions' && method === 'POST') {
      return jsonResp(await handleDecisionsPost(body));
    }
    if (apiPath === '/api/decisions/manage' && method === 'POST') {
      return jsonResp(await handleDecisionsManage(body));
    }
    if (apiPath === '/api/ask' || apiPath === '/api/prepare') {
      return jsonResp(await handleChat(apiPath, body));
    }
    if (apiPath === '/api/execute') {
      const plan = pendingPlans.get(body.plan_id);
      if (!plan) return jsonResp({ error: 'Phiên xác nhận đã hết hạn trong bản Demo tĩnh, vui lòng hỏi lại.' }, 400);
      return jsonResp(plan);
    }
    if (apiPath === '/api/session/reset') {
      if (body.session_id) sessionTurns.delete(body.session_id);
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
    if (apiPath === '/api/feedback/signal') {
      return jsonResp({ ok: true }, 201);
    }
    if (apiPath === '/api/feedback/synonyms') {
      const st = loadFeedbackState();
      if (body.action === 'add' && body.source_term && body.target_term) {
        st.synonyms.push({
          id: Date.now(),
          source_term: body.source_term,
          target_term: body.target_term,
          active: true,
        });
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
      '<span><b>⚡ Live Demo</b> · GitHub Pages Snapshot</span>' +
      '<a href="https://github.com/dantq/business-digital-twin" target="_blank" rel="noopener">GitHub</a>' +
      '<a href="https://github.com/dantq/business-digital-twin/blob/main/Khoa-Luan-Tot-Nghiep.pdf" target="_blank" rel="noopener">Khóa luận PDF</a>' +
      '<a href="https://github.com/dantq/business-digital-twin/blob/main/Slide-Bao-Ve-Khoa-Luan-HUET.pptx" target="_blank" rel="noopener">Slide 22 trang</a>' +
      '<button type="button" title="Ẩn thanh thông báo" aria-label="Đóng">✕</button>';
    bar.querySelector('button').onclick = () => bar.remove();
    document.body.appendChild(bar);
  });
})();
