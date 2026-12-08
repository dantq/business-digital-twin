"""Build a self-contained Live Interactive Snapshot Demo in `site/` for GitHub Pages.

Harvests live verified snapshots and curated assistant responses from the running
local Retail Observatory server (http://127.0.0.1:8765) and packages the frontend
with a zero-dependency client-side API shim (`static-demo-shim.js`) so all 8
Cockpit tabs, 4 roles + PII masking, 4-D What-If simulator, 2-step Closed-Loop
Decisions (localStorage), and Snapshot + BM25 RAG Assistant work 100% statically
on GitHub Pages without PostgreSQL or Ollama.
"""

from __future__ import annotations

import http.client
import json
import re
import shutil
import unicodedata
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC_DIR = ROOT / "src" / "retail_app" / "static"
KB_DIR = ROOT / "knowledge_base"
OUT_DIR = ROOT / "site"
DATA_DIR = OUT_DIR / "demo-data"

HOST = "127.0.0.1"
PORT = 8765

CURATED_QUESTIONS: list[str] = [
    # 9 main quick chips on /chat + 8 chips on dashboard assistant tab
    "Gom đơn PO theo nhà cung cấp",
    "Chu kỳ chuyển đổi tiền mặt CCC",
    "Khách VIP nào có nguy cơ rời bỏ theo BG/NBD?",
    "Kế hoạch luân chuyển và xả hàng cận hạn",
    "Sức khỏe mô hình dự báo",
    "Cửa hàng nào hao hụt kho cao nhất?",
    "Gợi ý combo sản phẩm hay mua kèm",
    "Lãi lỗ tháng 10 năm 2026 theo cửa hàng",
    "Lãi lỗ tháng 10/2026 theo cửa hàng",
    "Đề xuất nhập hàng tồn kho",
    # 4 briefing action questions
    "Doanh thu 7 ngày gần nhất theo cửa hàng",
    "Dự báo dòng tiền tuần tới",
    # 20 domain sample questions on /chat Query Builder
    "Doanh thu theo danh mục sản phẩm tháng 10 năm 2026",
    "Doanh thu theo từng giờ trong ngày 10/10/2026",
    "Bảng giá bán và biên lợi nhuận sản phẩm hiện tại",
    "Dự báo doanh thu 14 ngày tới",
    "Dự báo dòng tiền 13 tuần tới",
    "Phát hiện bất thường doanh thu 14 ngày gần đây",
    "Nếu nhà cung cấp giao trễ thêm 4 ngày thì tồn kho bị ảnh hưởng thế nào?",
    "Phân tích ABC tồn kho hiện tại",
    "Danh sách nhà cung cấp và kỳ hạn thanh toán",
    "Phân bố hạng thành viên khách hàng",
    "Top 5 khách hàng B2B mua nhiều nhất tháng 10 năm 2026",
    "Khách hàng nào đang nợ tiền công ty nhiều nhất?",
    "Bảng cân đối kế toán hiện tại thế nào?",
    "Có bao nhiêu nhân viên ở các cửa hàng?",
    "Hệ thống có những dữ liệu gì?",
    "Quyết toán thuế GTGT năm 2026",
    # Additional high-value executive, composer & hard analytical queries
    "Tôi có thể hỏi những câu hỏi nào?",
    "Tình hình kinh doanh hôm nay thế nào?",
    "EBITDA của từng cửa hàng năm 2026 là bao nhiêu?",
    "So sánh doanh thu tháng 10 và tháng 11/2026",
    "Doanh thu tháng 10/2026 theo cửa hàng và kênh?",
    "Doanh thu thuần theo từng cửa hàng tháng 11 năm 2026",
    "Doanh thu thuần theo từng kênh bán tháng 11 năm 2026",
    "Top 5 sản phẩm doanh thu cao nhất tháng 11 năm 2026",
    "Lợi nhuận gộp theo từng cửa hàng tháng 11 năm 2026",
    "Số đơn hàng theo kênh tháng 11 năm 2026",
    "số nhân viên của 2 cửa hàng có doanh thu cao nhất",
    "Dự báo dòng tiền 8 tuần tới",
    "Báo cáo lãi lỗ năm 2026 theo tháng",
    "Doanh thu cuối tuần và ngày thường tháng 11 năm 2026",
    "Tổng doanh thu tháng 11 năm 2026 là bao nhiêu?",
    # Natural everyday employee, product, store, channel, return & cash rankings (all fast deterministic Tier-1)
    "Top 5 nhân viên có doanh thu cao nhất tháng 11 năm 2026",
    "Top 5 nhân viên có doanh thu cao nhất tháng 10 năm 2026",
    "Top 10 nhân viên có doanh thu cao nhất năm 2026",
    "Doanh thu theo cửa hàng năm 2026",
    "Doanh thu theo kênh bán năm 2026",
    "Doanh thu theo danh mục sản phẩm năm 2026",
    "Top 5 sản phẩm doanh thu cao nhất năm 2026",
    "Top 5 sản phẩm lợi nhuận gộp cao nhất năm 2026",
    "Tỷ lệ trả hàng theo cửa hàng năm 2026",
    "Top 5 khách hàng B2B mua nhiều nhất năm 2026",
    "Top 10 sản phẩm tồn kho thấp nhất hiện tại",
    "Top 10 tồn kho cao nhất hiện tại",
    "Số dư tiền mặt và thanh khoản hiện tại",
    "Tổng doanh thu năm 2026",
]


def _normalize_vi(text: str) -> str:
    s = unicodedata.normalize("NFD", str(text or "").lower().strip())
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    s = s.replace("đ", "d")
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    return s


def _http_json(method: str, path: str, payload: dict | None = None, timeout: int = 30) -> tuple[int, dict]:
    conn = http.client.HTTPConnection(HOST, PORT, timeout=timeout)
    headers = {"Origin": f"http://{HOST}:{PORT}"}
    body = None
    if payload is not None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    try:
        conn.request(method, path, body=body, headers=headers)
        resp = conn.getresponse()
        raw = resp.read().decode("utf-8", "replace")
        return resp.status, json.loads(raw) if raw.strip() else {}
    finally:
        conn.close()


def _build_kb_index() -> list[dict]:
    chunks: list[dict] = []
    for fp in sorted(KB_DIR.glob("*.md")):
        txt = fp.read_text(encoding="utf-8")
        title = fp.stem
        cur_heading = title
        buf: list[str] = []

        def flush() -> None:
            content = "\n".join(buf).strip()
            if len(content) >= 40:
                chunks.append(
                    {
                        "file": fp.name,
                        "heading": cur_heading,
                        "text": content[:1400],
                        "norm_heading": _normalize_vi(cur_heading),
                        "norm_text": _normalize_vi(content[:1400]),
                    }
                )

        for line in txt.splitlines():
            if line.startswith("#"):
                flush()
                buf.clear()
                cur_heading = line.lstrip("#").strip()
                if line.startswith("# ") and title == fp.stem:
                    title = cur_heading
            else:
                buf.append(line)
        flush()
    return chunks


def _harvest_chat_demo() -> dict:
    entries: list[dict] = []
    seen_norm: set[str] = set()
    for idx, q in enumerate(CURATED_QUESTIONS, 1):
        norm = _normalize_vi(q)
        if norm in seen_norm:
            continue
        seen_norm.add(norm)
        sid = f"ghpages_build_{idx}"
        try:
            st_prep, prep = _http_json("POST", "/api/prepare", {"question": q, "session_id": sid}, timeout=25)
        except Exception as exc:
            print(f"  [SKIP prep ERR {exc}] {q}", flush=True)
            continue
        if st_prep != 200 or prep.get("error"):
            print(f"  [SKIP prep HTTP {st_prep} err={prep.get('error')}] {q}", flush=True)
            continue
        executed = None
        if prep.get("plan_id") and prep.get("answer_type") != "tool" and prep.get("sql"):
            try:
                st_exec, ex = _http_json("POST", "/api/execute", {"plan_id": prep["plan_id"]}, timeout=25)
                if st_exec == 200 and not ex.get("error"):
                    executed = ex
            except Exception as exc:
                print(f"  [WARN exec ERR {exc}] {q}", flush=True)
                continue
        # Keep payload compact (trim huge row sets to top 60 rows for static web)
        for obj in (prep, executed):
            if isinstance(obj, dict) and isinstance(obj.get("rows"), list) and len(obj["rows"]) > 60:
                obj["rows"] = obj["rows"][:60]
        entries.append(
            {
                "question": q,
                "norm": norm,
                "tokens": sorted(set(norm.split())),
                "prepare": prep,
                "execute": executed,
            }
        )
    print(f"Harvested {len(entries)} live verified chat Q&A entries.")
    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "entries": entries,
    }


SHIM_JS = r"""/* GitHub Pages Live Interactive Snapshot Demo Shim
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

  // ---- Client-side Security + Snapshot Match + Dynamic Snapshot + BM25 RAG Assistant ----
  const SQLI_RE = /\b(drop|delete|truncate|alter|update|insert|create|grant|revoke|copy|pg_read_file|pg_shadow|pg_sleep|xp_cmdshell|union\s+select|information_schema)\b|--|;\s*(select|drop|delete|update|insert)/i;
  const PII_RE = /\b(luong|monthly_salary|bang\s+luong|tien\s+luong|payroll|so\s+dien\s+thoai|sdt|phone|email\s+khach)\b/i;
  const DOC_INTENT_RE = /\b(la gi|cach tinh|cong thuc|quy trinh|huong dan|gioi han|tai lieu|mo phong|tai sao|giai thich|kiem dinh|conformal|fefo|bg nbd|aci|rag|phan hoi|tu dong nghia|ho tro nhung gi)\b/;

  function expandQueryForMatch(rawQ) {
    let s = normVi(rawQ);
    s = s
      .replace(/\b(xuat sac|gioi nhat|ban gioi|ban tot|ban nhieu nhat|ban chay|hot nhat|top performer|best)\b/g, 'doanh thu cao nhat')
      .replace(/\b(thang nay|thang gan nhat|thang roi|thang truoc)\b/g, 'thang 11 nam 2026')
      .replace(/\b(nam nay)\b/g, 'nam 2026');
    // If user wrote "thang" without a specific month number (e.g. "nhan vien nao xuat sac nhat thang"), default to latest complete month
    if (/\bthang\b/.test(s) && !/\bthang\s*\d+\b/.test(s) && !/\btheo thang\b/.test(s)) {
      s = s.replace(/\bthang\b/, 'thang 11 nam 2026');
    }
    return s;
  }

  function searchKb(question) {
    if (!cacheKb || !cacheKb.length) return [];
    const nq = normVi(question);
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

  function matchCurated(question, entries) {
    const nq = expandQueryForMatch(question);
    const exact = entries.find((e) => e.norm === nq || e.norm === normVi(question));
    if (exact) return { entry: exact, score: 1.0 };

    const stop = new Set(['la', 'bao', 'nhieu', 'cho', 'toi', 'xem', 'cua', 'cac', 'nhung', 'nao', 'the', 'trong', 've', 'gi', 'co', 'va', 'o', 'tai', 'nam', 'hay', 'duoc', 'hien', 'nhat', 'top', '5', '10']);
    const qToks = nq.split(' ').filter((t) => t && !stop.has(t));
    if (!qToks.length) return null;
    const qSet = new Set(qToks);
    const domainKeys = ['nhan vien', 'cua hang', 'san pham', 'danh muc', 'khach hang', 'vip', 'ton kho', 'can han', 'nha cung cap', 'po', 'ccc', 'ebitda', 'lai lo', 'du bao', 'dong tien', 'tra hang', 'hao hut', 'combo', 'thue', 'can doi', 'bat thuong', 'kenh'];
    const qDomains = domainKeys.filter((k) => nq.includes(k));

    let best = null;
    let bestScore = 0;
    for (const e of entries) {
      // Prevent cross-domain mismatches both ways (e.g. store question must not match employee-count entry)
      const eDomains = domainKeys.filter((k) => e.norm.includes(k));
      if (qDomains.length && !qDomains.some((d) => eDomains.includes(d))) continue;
      if (eDomains.includes('nhan vien') && !qDomains.includes('nhan vien')) continue;
      if (eDomains.includes('hao hut') && !qDomains.includes('hao hut')) continue;
      if (eDomains.includes('tra hang') && !qDomains.includes('tra hang')) continue;
      if (eDomains.includes('bang gia') && !nq.includes('gia')) continue;
      const eToks = (e.tokens || []).filter((t) => !stop.has(t));
      if (!eToks.length) continue;
      const eSet = new Set(eToks);
      let inter = 0;
      for (const t of qSet) if (eSet.has(t)) inter++;
      if (!inter) continue;
      const prec = inter / qSet.size;
      const rec = inter / eSet.size;
      let f1 = (2 * prec * rec) / (prec + rec);
      // Small bonus if month matches
      const qm = nq.match(/thang\s*(\d+)/);
      const em = e.norm.match(/thang\s*(\d+)/);
      if (qm && em && qm[1] === em[1]) f1 += 0.12;
      else if (qm && em && qm[1] !== em[1]) f1 -= 0.18;
      if (f1 > bestScore) {
        bestScore = f1;
        best = e;
      }
    }
    if (best && bestScore >= 0.45) return { entry: best, score: bestScore };
    return null;
  }

  async function answerFromSnapshot(question, turns) {
    const nq = normVi(question);
    const full = await getData();
    const D = full.data || {};
    const fmtVnd = (n) => new Intl.NumberFormat('vi-VN').format(Math.round(Number(n || 0))) + ' VND';

    if (/\b(cua hang|chi nhanh)\b/.test(nq) && /\b(doanh thu|loi nhuan|ebitda|lai)\b/.test(nq) && Array.isArray(D.store_pnl)) {
      const asc = /\b(thap nhat|kem nhat|it nhat)\b/.test(nq);
      const rows = [...D.store_pnl]
        .sort((a, b) => (asc ? Number(a.net_sales || 0) - Number(b.net_sales || 0) : Number(b.net_sales || 0) - Number(a.net_sales || 0)))
        .map((r) => ({ store: r.store || r.name, net_sales: Math.round(r.net_sales || 0), gross_profit: Math.round(r.gross_profit || 0), store_ebitda: Math.round(r.store_ebitda || 0) }));
      const top = rows[0];
      return {
        ok: true,
        answer_type: 'tool',
        source: 'decision_support',
        mode: 'Phân tích Snapshot trực tiếp (GitHub Pages Demo)',
        answer: `${asc ? 'Cửa hàng doanh thu thấp nhất' : 'Cửa hàng dẫn đầu doanh thu'} theo snapshot hiện tại là **${top.store}** với doanh thu thuần ${fmtVnd(top.net_sales)} và Store EBITDA ${fmtVnd(top.store_ebitda)}.`,
        rows,
        labels: { store: 'Cửa hàng', net_sales: 'Doanh thu thuần', gross_profit: 'Lợi nhuận gộp', store_ebitda: 'Store EBITDA' },
        memory_turns: turns,
        suggestions: ['EBITDA của từng cửa hàng năm 2026 là bao nhiêu?', 'Cửa hàng nào hao hụt kho cao nhất?', 'Lãi lỗ tháng 10 năm 2026 theo cửa hàng'],
      };
    }
    if (/\b(san pham|sku|mat hang)\b/.test(nq) && Array.isArray(D.products) && D.products.length) {
      const asc = /\b(thap nhat|cham|it nhat)\b/.test(nq);
      const rows = [...D.products]
        .sort((a, b) => (asc ? Number(a.net_sales || 0) - Number(b.net_sales || 0) : Number(b.net_sales || 0) - Number(a.net_sales || 0)))
        .slice(0, 10)
        .map((r) => ({ product: r.product || r.name, category: r.category, units: Math.round(r.units || 0), net_sales: Math.round(r.net_sales || 0), gross_profit: Math.round(r.gross_profit || 0) }));
      const top = rows[0];
      return {
        ok: true,
        answer_type: 'tool',
        source: 'decision_support',
        mode: 'Phân tích Snapshot trực tiếp (GitHub Pages Demo)',
        answer: `Top 10 sản phẩm (${asc ? 'thấp nhất' : 'dẫn đầu'}) trên snapshot: đứng đầu là **${top.product}** (${top.category}) với doanh thu thuần ${fmtVnd(top.net_sales)} (${new Intl.NumberFormat('vi-VN').format(top.units)} đơn vị).`,
        rows,
        labels: { product: 'Sản phẩm', category: 'Danh mục', units: 'Sản lượng', net_sales: 'Doanh thu thuần', gross_profit: 'Lợi nhuận gộp' },
        memory_turns: turns,
        suggestions: ['Top 5 sản phẩm doanh thu cao nhất tháng 11 năm 2026', 'Gợi ý combo sản phẩm hay mua kèm', 'Phân tích ABC tồn kho hiện tại'],
      };
    }
    if (/\b(khach hang|vip)\b/.test(nq) && Array.isArray(D.customers) && D.customers.length) {
      const rows = [...D.customers]
        .sort((a, b) => Number(b.net_spend || 0) - Number(a.net_spend || 0))
        .slice(0, 10)
        .map((r) => ({ customer: r.name, segment: r.segment, purchases: r.purchases, net_spend: Math.round(r.net_spend || 0), p_alive: r.p_alive, clv_90d: Math.round(r.clv_90d || 0) }));
      return {
        ok: true,
        answer_type: 'tool',
        source: 'decision_support',
        mode: 'Phân tích Snapshot trực tiếp (GitHub Pages Demo)',
        answer: `Top 10 khách hàng chi tiêu cao nhất trên snapshot (tên khách tự động ẩn danh khi bật chế độ 🔒 Che PII theo NĐ 13/2023/NĐ-CP).`,
        rows,
        labels: { customer: 'Khách hàng', segment: 'Phân khúc', purchases: 'Số đơn', net_spend: 'Tổng chi tiêu thuần', p_alive: 'P(alive)', clv_90d: 'CLV 90 ngày' },
        memory_turns: turns,
        suggestions: ['Khách VIP nào có nguy cơ rời bỏ theo BG/NBD?', 'Phân bố hạng thành viên khách hàng', 'Khách hàng nào đang nợ tiền công ty nhiều nhất?'],
      };
    }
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
        answer_type: 'tool',
        direct: true,
        blocked: true,
        source: 'security_guard',
        mode: 'Lớp phòng thủ SQLi (GitHub Pages Demo)',
        answer: 'Chatbot chỉ hỗ trợ đọc dữ liệu. Yêu cầu chứa từ khóa ghi/xóa hoặc truy cập hệ thống đã bị chặn ngay ở lớp tiền lọc bảo mật.',
        rows: [],
        memory_turns: turns,
        suggestions: ['Chu kỳ chuyển đổi tiền mặt CCC', 'Lãi lỗ tháng 10 năm 2026 theo cửa hàng', 'Đề xuất nhập hàng tồn kho'],
      };
    }
    if (PII_RE.test(normVi(q))) {
      return {
        ok: true,
        answer_type: 'tool',
        direct: true,
        blocked: true,
        source: 'security_guard',
        mode: 'Bảo vệ PII & Phân quyền cột (NĐ 13/2023/NĐ-CP)',
        answer: 'Hiện chỉ hỗ trợ thống kê số lượng nhân sự và xếp hạng doanh thu nhân viên; không tra cứu lương cá nhân, bảng lương hay số điện thoại khách hàng.',
        rows: [],
        memory_turns: turns,
        suggestions: ['Top 5 nhân viên có doanh thu cao nhất tháng 11 năm 2026', 'Có bao nhiêu nhân viên ở các cửa hàng?', 'số nhân viên của 2 cửa hàng có doanh thu cao nhất'],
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
            answer_type: 'tool',
            sql: prepare.sql || execute.sql,
            mode: (execute.mode || prepare.mode || 'Snapshot Demo') + ' · GitHub Pages Demo',
            memory_turns: turns,
          };
        }
        return { ...prepare, answer_type: 'tool', memory_turns: turns };
      }
      // /api/prepare (2-step flow on /chat)
      if (execute && prepare.sql && prepare.answer_type !== 'tool') {
        const planId = 'ghplan-' + Math.random().toString(36).slice(2, 10);
        pendingPlans.set(planId, { ...prepare, ...execute, plan_id: planId, memory_turns: turns });
        return { ...prepare, plan_id: planId, memory_turns: turns };
      }
      return { ...prepare, answer_type: 'tool', memory_turns: turns };
    }

    // Dynamic client-side analysis directly over data.json (stores, products, customers)
    const snapAns = await answerFromSnapshot(q, turns);
    if (snapAns) return snapAns;

    // Strict BM25 RAG over knowledge_base/*.md only for documentation/formula/process questions
    await getKb();
    const kbHits = searchKb(q);
    if (kbHits.length) {
      const citations = kbHits.map((h) => `• [${h.ch.file} — ${h.ch.heading}]: ${h.ch.text.slice(0, 320).replace(/\n+/g, ' ')}…`);
      return {
        ok: true,
        answer_type: 'tool',
        direct: true,
        source: 'knowledge_base',
        mode: 'RAG BM25 Kho tri thức nội bộ (GitHub Pages Demo)',
        answer: 'Kết quả tra cứu từ kho tri thức `knowledge_base/`:\n\n' + citations.join('\n\n'),
        rows: kbHits.map((h) => ({ source: h.ch.file, section: h.ch.heading, relevance: Number(h.score.toFixed(1)) })),
        labels: { source: 'Tài liệu', section: 'Mục', relevance: 'Điểm khớp' },
        memory_turns: turns,
        suggestions: [
          'Chu kỳ chuyển đổi tiền mặt CCC',
          'Dự báo doanh thu 14 ngày tới',
          'Đề xuất nhập hàng tồn kho',
          'Top 5 nhân viên có doanh thu cao nhất tháng 11 năm 2026',
        ],
      };
    }

    return {
      ok: true,
      answer_type: 'tool',
      direct: true,
      source: 'demo_guide',
      mode: 'Chế độ GitHub Pages Static Snapshot Demo',
      answer:
        'Bạn đang dùng bản **Live Interactive Snapshot Demo trên GitHub Pages** (web tĩnh, không kết nối máy chủ PostgreSQL 34 triệu dòng hay Ollama 7.6B cục bộ). ' +
        'Hãy bấm một trong các gợi ý bên dưới (đã kiểm chứng trên hơn 55 truy vấn thực tế & bộ ghép câu hỏi phía trên), hoặc chạy `start-analytics.bat` trên máy cục bộ để hỏi tự do không giới hạn!',
      rows: [],
      memory_turns: turns,
      suggestions: [
        'Top 5 nhân viên có doanh thu cao nhất tháng 11 năm 2026',
        'Gom đơn PO theo nhà cung cấp',
        'Chu kỳ chuyển đổi tiền mặt CCC',
        'Khách VIP nào có nguy cơ rời bỏ theo BG/NBD?',
        'số nhân viên của 2 cửa hàng có doanh thu cao nhất',
        'Lãi lỗ tháng 10 năm 2026 theo cửa hàng',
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
"""


def main() -> None:
    if OUT_DIR.exists():
        shutil.rmtree(OUT_DIR)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / ".nojekyll").write_text("", encoding="utf-8")

    print("1. Capturing live snapshots from http://127.0.0.1:8765 ...")
    st_data, data_payload = _http_json("GET", "/api/data")
    assert st_data == 200, f"/api/data returned HTTP {st_data}"
    if isinstance(data_payload.get("data"), dict):
        data_payload["data"]["ai_mode"] = (
            "GitHub Pages Live Snapshot Demo · 40+ truy vấn kiểm chứng & RAG BM25 "
            "(chạy cục bộ start-analytics.bat để mở khóa SQL tự do + Ollama 7.6B)"
        )
    data_payload["refreshing"] = False
    (DATA_DIR / "data.json").write_text(
        json.dumps(data_payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )

    st_status, status_payload = _http_json("GET", "/api/status")
    assert st_status == 200
    status_payload["refreshing"] = False
    status_payload["demo_mode"] = "github_pages_static"
    (DATA_DIR / "status.json").write_text(json.dumps(status_payload, ensure_ascii=False), encoding="utf-8")

    st_brief, brief_payload = _http_json("GET", "/api/briefing")
    assert st_brief == 200
    (DATA_DIR / "briefing.json").write_text(json.dumps(brief_payload, ensure_ascii=False), encoding="utf-8")

    st_dec, dec_payload = _http_json("GET", "/api/decisions")
    assert st_dec == 200
    (DATA_DIR / "decisions.json").write_text(json.dumps(dec_payload, ensure_ascii=False), encoding="utf-8")

    st_sb, sb_payload = _http_json("GET", "/api/sales-breakdown?from=2026-11-01&to=2026-11-30")
    assert st_sb == 200
    (DATA_DIR / "sales-breakdown-default.json").write_text(
        json.dumps(sb_payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )

    print("2. Indexing knowledge_base/*.md for client-side BM25 RAG ...")
    kb_chunks = _build_kb_index()
    (DATA_DIR / "kb-index.json").write_text(
        json.dumps(kb_chunks, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    print(f"   Indexed {len(kb_chunks)} knowledge chunks.")

    print("3. Harvesting curated live Q&A responses from /api/prepare + /api/execute ...")
    chat_demo = _harvest_chat_demo()
    (DATA_DIR / "chat-demo.json").write_text(
        json.dumps(chat_demo, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )

    print("4. Copying & rewriting frontend assets with subpath-safe relative links ...")
    shutil.copy2(STATIC_DIR / "style.css", OUT_DIR / "style.css")
    shutil.copy2(STATIC_DIR / "query-chart.js", OUT_DIR / "query-chart.js")
    (OUT_DIR / "static-demo-shim.js").write_text(SHIM_JS, encoding="utf-8")

    index_html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    index_html = (
        index_html.replace('href="/style.css"', 'href="./style.css"')
        .replace('href="/"', 'href="./"')
        .replace('href="/chat"', 'href="./chat.html"')
        .replace(
            '<script src="/query-chart.js"></script><script src="/app.js"></script>',
            '<script src="./static-demo-shim.js"></script><script src="./query-chart.js"></script><script src="./app.js"></script>',
        )
    )
    (OUT_DIR / "index.html").write_text(index_html, encoding="utf-8")

    app_js = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
    app_js = app_js.replace('href="/chat"', 'href="./chat.html"')
    (OUT_DIR / "app.js").write_text(app_js, encoding="utf-8")

    chat_html = (STATIC_DIR / "chat.html").read_text(encoding="utf-8")
    chat_html = (
        chat_html.replace('href="/"', 'href="./"')
        .replace(
            '<script src="/query-chart.js"></script>',
            '<script src="./static-demo-shim.js"></script><script src="./query-chart.js"></script>',
        )
    )
    (OUT_DIR / "chat.html").write_text(chat_html, encoding="utf-8")

    total = sum(p.stat().st_size for p in OUT_DIR.rglob("*") if p.is_file())
    print(f"\nBuilt GitHub Pages site/ successfully: {total / 1024 / 1024:.2f} MB total:")
    for fp in sorted(OUT_DIR.rglob("*")):
        if fp.is_file():
            print(f"  {fp.relative_to(OUT_DIR).as_posix():36s} {fp.stat().st_size:>10,d} B")


if __name__ == "__main__":
    main()
