// Exhaustive Click-Through UI, Chart, CSS & Chatbot Logic Audit against http://127.0.0.1:8765
import vm from 'node:vm';

const BASE = 'http://127.0.0.1:8765';
const [appJs, chartJs, styleCss, indexHtml, chatHtml, dataResp, briefingResp, learningResp] = await Promise.all([
  fetch(`${BASE}/app.js`).then(r => r.text()),
  fetch(`${BASE}/query-chart.js`).then(r => r.text()),
  fetch(`${BASE}/style.css`).then(r => r.text()),
  fetch(`${BASE}/`).then(r => r.text()),
  fetch(`${BASE}/chat`).then(r => r.text()),
  fetch(`${BASE}/api/data`).then(r => r.json()),
  fetch(`${BASE}/api/briefing`).then(r => r.json()),
  fetch(`${BASE}/api/feedback/learning`).then(r => r.json()),
]);

const D_live = dataResp.data;
if (!D_live) {
  console.error('Snapshot not loaded in /api/data');
  process.exit(2);
}

function makeEl(id = '') {
  return {
    id, innerHTML: '', textContent: '', value: '', hidden: false, disabled: false,
    dataset: {}, style: {},
    classList: { add() {}, remove() {}, toggle() {} },
    parentElement: { querySelector() { return makeEl(); } },
    querySelector() { return makeEl(); },
    querySelectorAll() { return []; },
    addEventListener() {}, setCustomValidity() {}, dispatchEvent() {}, click() {},
  };
}

const elems = {
  '#content': makeEl('content'),
  '#title': makeEl('title'),
  '#nav': makeEl('nav'),
  '#stamp': makeEl('stamp'),
  '#status': makeEl('status'),
  '#refresh': makeEl('refresh'),
  '#period-form': Object.assign(makeEl('period-form'), { reportValidity: () => true }),
  '#period-from': makeEl('period-from'),
  '#period-to': makeEl('period-to'),
  '#pick-day': makeEl('pick-day'),
  '#pick-month': makeEl('pick-month'),
  '#pick-year': makeEl('pick-year'),
};

const sandbox = {
  console, Date, Math, Number, String, Array, Object, Map, Set, JSON, Intl,
  Event: class Event { constructor(t) { this.type = t; } },
  Blob: class Blob {},
  URL: { createObjectURL: () => 'blob:mock', revokeObjectURL() {} },
  document: { querySelector: s => elems[s] || makeEl(s), querySelectorAll: () => [], createElement: () => makeEl() },
  scrollTo() {}, scrollY: 0, setTimeout: () => 1, clearTimeout() {},
  fetch: async (url) => {
    if (url === '/api/status') return { ok: true, status: 200, json: async () => ({ version: D_live.generated_at, as_of: D_live.as_of, refreshing: false }) };
    if (url === '/api/data') return { ok: true, status: 200, json: async () => ({ data: D_live }) };
    if (url === '/api/briefing') return { ok: true, status: 200, json: async () => briefingResp };
    if (url.startsWith('/api/sales-breakdown')) {
      const u = new URL(BASE + url);
      const liveBd = await fetch(`${BASE}/api/sales-breakdown${u.search}`).then(r => r.json());
      return { ok: true, status: 200, json: async () => liveBd };
    }
    return { ok: true, status: 200, json: async () => ({}) };
  },
};
sandbox.window = sandbox;

vm.runInNewContext(chartJs, sandbox);
vm.runInNewContext(appJs, sandbox);
sandbox.D_live = D_live;
vm.runInNewContext('D = D_live; render();', sandbox);

const audit = { tabs: [], controls: [], charts: [], issues: [], ux_notes: [] };
const latest = D_live.daily.at(-1).day.slice(0, 10);
const earliest = D_live.start_date;

function checkHtml(ctx, html) {
  const svgs = (html.match(/<svg\b/g) || []).length;
  const tables = (html.match(/<table\b/g) || []).length;
  const cards = (html.match(/class="card"/g) || []).length;
  const details = (html.match(/<details\b/g) || []).length;
  const bad = /\bNaN\b|\bundefined\b|\bInfinity\b|\[object Object\]/.test(html);
  if (bad) audit.issues.push(`${ctx}: NaN/undefined/Infinity/object leaked into HTML`);
  return { chars: html.length, cards, svgs, tables, details, clean: !bad };
}

// 1. Click EVERY tab in #nav
const tabList = [['overview','Tổng quan'],['sales','Phân tích bán hàng'],['customers','Khách hàng'],['inventory','Quản trị tồn kho'],['suppliers','Nhà cung cấp'],['cash','Dòng tiền'],['forecast','Dự báo & kế hoạch'],['assistant','Trợ lý dữ liệu']];
for (const [id, name] of tabList) {
  sandbox.navigate(id);
  const html = elems['#content'].innerHTML;
  const stats = checkHtml(`tab:${id}`, html);
  const ths = [...html.matchAll(/<th>([^<]+)<\/th>/g)].map(m => m[1]);
  const rawEnglishHeaders = ths.filter(h => /^[a-z0-9_]+$/i.test(h) && !['MAE','RMSE','WAPE','sMAPE'].includes(h));
  if (rawEnglishHeaders.length) audit.issues.push(`tab:${id}: raw English column headers ${rawEnglishHeaders.join(',')}`);
  const tbodies = [...html.matchAll(/<tbody>([\s\S]*?)<\/tbody>/g)].map(m => m[1]).join('');
  const isoTimestamps = (tbodies.match(/\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}/g) || []).length;
  if (isoTimestamps > 0) audit.issues.push(`tab:${id}: ${isoTimestamps} unformatted ISO timestamps in table cells`);
  const chartPanels = html.split('<div class="panel chart-panel">').slice(1);
  const missingBadge = chartPanels.filter(p => !p.includes('class="chart-badge')).length;
  if (missingBadge > 0) audit.issues.push(`tab:${id}: ${missingBadge} chart panels missing time-scope badge`);
  audit.tabs.push({ id, name, title: elems['#title'].textContent, ...stats, rawEnglishHeaders: rawEnglishHeaders.length, isoTimestamps, chartBadgesOk: missingBadge === 0 });
  if (id !== 'assistant' && stats.svgs < 1) {
    audit.issues.push(`tab:${id}: expected >= 1 SVG chart, got ${stats.svgs}`);
  }
  if (['customers', 'inventory', 'suppliers'].includes(id) && stats.svgs < 2) {
    audit.issues.push(`tab:${id}: expected >= 2 SVG charts, got ${stats.svgs}`);
  }
  if (['customers', 'inventory', 'cash'].includes(id) && stats.chars >= 150000) {
    audit.issues.push(`tab:${id}: HTML size ${stats.chars} exceeds 150,000-char budget`);
  }
  if (id === 'assistant') {
    for (const marker of ['href="/chat"', 'id="assistant-confirm"', 'id="assistant-briefing"', 'resetAssistantSession']) {
      if (!html.includes(marker)) audit.issues.push(`tab:assistant missing marker ${marker}`);
    }
  }
}

// 2. Click EVERY grain & preset on Overview & Sales (including live /api/sales-breakdown fetch)
for (const tabId of ['overview', 'sales']) {
  sandbox.navigate(tabId);
  for (const g of ['day', 'week', 'month', 'quarter', 'year']) {
    sandbox.setPeriodGrain(g);
    const st = checkHtml(`${tabId}:grain=${g}`, elems['#content'].innerHTML);
    audit.controls.push({ tab: tabId, control: `grain:${g}`, ok: st.clean && st.chars > 200 });
  }
  for (const p of ['today', '7d', '30d', 'this_month', 'prev_month', 'this_quarter', 'prev_quarter', 'this_year']) {
    sandbox.quickPreset(p, latest, earliest);
    const st = checkHtml(`${tabId}:preset=${p}`, elems['#content'].innerHTML);
    audit.controls.push({ tab: tabId, control: `preset:${p}`, ok: st.clean && st.chars > 200 });
  }
  sandbox.resetPeriod();
}

// Check pickers & custom form validation
sandbox.navigate('sales');
elems['#pick-day'].value = latest; elems['#pick-day'].onchange();
audit.controls.push({ tab: 'sales', control: 'pick-day', ok: vm.runInNewContext('periodView.from', sandbox) === latest });
elems['#pick-month'].value = '2026-10'; elems['#pick-month'].onchange();
audit.controls.push({ tab: 'sales', control: 'pick-month(2026-10)', ok: vm.runInNewContext('periodView.grain', sandbox) === 'month' });
elems['#pick-year'].value = '2026'; elems['#pick-year'].onchange();
audit.controls.push({ tab: 'sales', control: 'pick-year(2026)', ok: vm.runInNewContext('periodView.grain', sandbox) === 'year' });
sandbox.resetPeriod();

// 3. Test EVERY table filter, pagination & CSV export across all tabs
let totalTablesExercised = 0;
let paginatedTablesTested = 0;
for (const [id] of tabList) {
  sandbox.navigate(id);
  const tIds = Object.keys(sandbox.tableRows || {});
  totalTablesExercised += tIds.length;
  for (const tid of tIds) {
    elems['#' + tid] = makeEl(tid);
    elems['#' + tid + '-count'] = makeEl(tid + '-count');
    elems['#' + tid + '-pager'] = makeEl(tid + '-pager');
    const tObj = sandbox.tableRows[tid];
    if (tObj && tObj.rows.length > 25) {
      paginatedTablesTested += 1;
      sandbox.goTablePage(tid, 2);
      if (tObj.page !== 2) audit.issues.push(`table:${tid}: goTablePage(2) failed`);
      sandbox.setTablePageSize(tid, 50);
      if (tObj.pageSize !== 50 || tObj.page !== 1) audit.issues.push(`table:${tid}: setTablePageSize(50) failed`);
      sandbox.goTablePage(tid, 1);
      sandbox.setTablePageSize(tid, 25);
    }
    sandbox.filterTable(tid, 'POS');
    sandbox.filterTable(tid, '');
    sandbox.downloadTable(tid);
  }
}
audit.controls.push({ tab: 'all', control: 'filterTable+pagination+downloadTable', count: totalTablesExercised, paginated: paginatedTablesTested, ok: totalTablesExercised > 15 && paginatedTablesTested > 0 });

// 4. Audit interactive chart options (chartPrefs: modes, time windows, bands, Top-N)
const chartPrefTests = [
  ['overview', 'ov_pnl', 'mode', 'bar'],
  ['overview', 'ov_pnl', 'mode', 'area'],
  ['overview', 'ov_pnl', 'window', '12'],
  ['overview', 'ov_pnl', 'showPartial', false],
  ['sales', 'sales_channel', 'mode', 'bar'],
  ['sales', 'sales_channel', 'mode', 'donut'],
  ['sales', 'sales_store', 'limit', 5],
  ['forecast', 'fc_sales28', 'band', 'asymmetric'],
  ['forecast', 'fc_sales28', 'showActual', false],
  ['forecast', 'fc_cash13', 'mode', 'bar'],
];
for (const [tabId, cKey, prop, val] of chartPrefTests) {
  sandbox.navigate(tabId);
  sandbox.setChartPref(cKey, prop, val);
  const st = checkHtml(`chartPref:${cKey}.${prop}=${val}`, elems['#content'].innerHTML);
  audit.controls.push({ tab: tabId, control: `chartPref:${cKey}.${prop}=${val}`, ok: st.clean && st.svgs >= 1 });
}
sandbox.chartPrefs = {};

// 5. Audit query-chart.js on ALL chatbot result shapes (including 30-row 2D storexchannel)
const chartShapes = [
  ['multi_dim_30', Array.from({length: 30}, (_, i) => ({ store: `CH ${Math.floor(i/3)+1}`, channel: ['POS','ONLINE','B2B'][i%3], net_sales: (i+1)*1e9 }))],
  ['comparison', [{ channel: 'POS', period_1: 21e9, period_2: 23e9, diff_amount: 2e9, growth_pct: 9.5 }, { channel: 'ONLINE', period_1: 5e9, period_2: 6e9, diff_amount: 1e9, growth_pct: 20 }]],
  ['store_pnl', [{ store: 'Q.1', net_sales: 3e9, cogs: 2e9, gross_profit: 1e9, expenses: 2e8, ebitda: 8.2e8, profit_before_income_tax: 8e8 }, { store: 'Q.3', net_sales: 3.1e9, cogs: 2.1e9, gross_profit: 1e9, expenses: 2.1e8, ebitda: 8.1e8, profit_before_income_tax: 7.9e8 }]],
  ['supplier_po', [{ supplier_name: 'NCC Hòa Phát', urgent_po_cost: 2e8, total_po_cost: 1e9 }, { supplier_name: 'NCC Bình An', urgent_po_cost: 1e8, total_po_cost: 8e8 }]],
  ['forecast', D_live.forecast.sales.slice(0, 7)],
];
for (const [name, rows] of chartShapes) {
  const src = name === 'forecast' ? 'forecast' : name === 'supplier_po' ? 'decision_support' : 'database SQL';
  const svgHtml = sandbox.renderQueryChart(rows, src);
  const clean = svgHtml.includes('<svg') && !/\bNaN\b|\bundefined\b|supplier_name|urgent_po_cost/.test(svgHtml);
  if (!clean) audit.issues.push(`query-chart:${name} failed to render cleanly`);
  audit.charts.push({ shape: name, rendered: clean, bytes: svgHtml.length });
}

// 5b. Microscopic checks across #stamp, visible prose ISO leaks, chart buttons, roles, PII mask & What-If
if (/\b20\d{2}-\d{2}-\d{2}\b/.test(elems['#stamp'].textContent)) {
  audit.issues.push(`#stamp leaked raw ISO date: ${elems['#stamp'].textContent}`);
}
for (const [id] of tabList) {
  sandbox.navigate(id);
  const html = elems['#content'].innerHTML;
  const ctrlBtns = [...html.matchAll(/class="chart-ctrl-btn[^"]*"[^>]*>([\s\S]*?)<\/button>/g)].map(m => m[1].trim());
  const brokenBtns = ctrlBtns.filter(t => t.length <= 1);
  if (brokenBtns.length) audit.issues.push(`tab:${id}: broken 1-char chart buttons: ${brokenBtns.join(',')}`);
  const danglingUnit = /<small>\s*%\s*·/.test(html);
  if (danglingUnit) audit.issues.push(`tab:${id}: dangling '% ·' in card sublabel`);
  const visibleText = html
    .replace(/<pre>[\s\S]*?<\/pre>/g, '')
    .replace(/<[^>]+>/g, ' ')
    .replace(/\b(?:receipt|delivery|return|accrual|invoice|order|purchase):[^\s<]+/g, '');
  const isoLeaks = visibleText.match(/\b20\d{2}-\d{2}-\d{2}\b/g) || [];
  if (isoLeaks.length) audit.issues.push(`tab:${id}: raw ISO dates in visible text: ${isoLeaks.slice(0, 5).join(',')}`);
}

// Role switcher, PII masking & What-If sensitivity checks
for (const role of ['cfo', 'supply', 'store_mgr', 'ceo']) {
  sandbox.setExecRole(role);
  for (const [id] of tabList) {
    sandbox.navigate(id);
    checkHtml(`role:${role}:tab:${id}`, elems['#content'].innerHTML);
  }
}
sandbox.setExecRole('cfo'); // auto-enables PII mask
sandbox.navigate('customers');
if (D_live.customers?.length && D_live.customers[0].name && elems['#content'].innerHTML.includes(`>${D_live.customers[0].name}<`)) {
  audit.issues.push('PII masking failed to mask customer name in CFO role');
}
sandbox.setExecRole('ceo');
sandbox.navigate('forecast');
const baseForecastHtml = elems['#content'].innerHTML;
sandbox.setWhatIf('demandPct', -30);
sandbox.setWhatIf('costPct', 20);
sandbox.setWhatIf('collectPct', 60);
const stressedForecastHtml = elems['#content'].innerHTML;
if (stressedForecastHtml === baseForecastHtml) {
  audit.issues.push('What-If simulator failed to update forecast view');
}
sandbox.resetWhatIf();
sandbox.setWhatIf('leadDelayDays', 5);
const delay5Html = elems['#content'].innerHTML;
sandbox.setWhatIf('leadDelayDays', 10);
const delay10Html = elems['#content'].innerHTML;
if (delay10Html === delay5Html) {
  audit.issues.push('What-If leadDelayDays froze between +5 and +10 days');
}
sandbox.resetWhatIf();

// Verify query-chart.js treats 13-week cash ending dates as chronological polyline, not categorical bars
const cashChartSvg = sandbox.renderQueryChart(D_live.forecast?.cash || [], 'forecast') || '';
if (!cashChartSvg.includes('<polyline') || cashChartSvg.includes('rotate(-32')) {
  audit.issues.push('query-chart.js failed to render 13-week cash ending series as temporal line chart');
}

// Verify Vietnamese dd/mm/yyyy date boxes, zero empty <p class="note"></p>, and Vietnamese CSV headers
sandbox.navigate('overview');
sandbox.resetPeriod();
const ovHtml = elems['#content'].innerHTML;
if (!ovHtml.includes('data-date-for="period-from">01/01/2022<') || !/data-date-for="period-to">\d{2}\/\d{2}\/\d{4}</.test(ovHtml)) {
  audit.issues.push('Vietnamese date display (.vi-date-text) missing dd/mm/yyyy values on overview');
}
for (const [id] of tabList) {
  sandbox.navigate(id);
  if (/<p class="note">\s*<\/p>/.test(elems['#content'].innerHTML)) {
    audit.issues.push(`Empty <p class="note"></p> found on tab ${id}`);
  }
}
let capturedCsv = '';
sandbox.Blob = class Blob { constructor(parts) { capturedCsv = (parts || []).join(''); } };
sandbox.navigate('overview');
sandbox.downloadTable('t1');
const firstCsvLine = capturedCsv.replace(/^\ufeff/, '').split(/\r?\n/)[0] || '';
if (firstCsvLine.includes('"net_sales"') || !firstCsvLine.includes('"Doanh thu thuần"')) {
  audit.issues.push(`downloadTable exported raw English CSV header: ${firstCsvLine}`);
}

const indexHasTopbarChat = /class="topbar-chat"[^>]*href="\/chat"|href="\/chat"[^>]*class="topbar-chat"/.test(indexHtml);
const topbarChatVisibleMobile = indexHasTopbarChat && !/@media\(max-width:650px\)[^}]*\.topbar-chat\{[^}]*display:\s*none/.test(styleCss);
if (!indexHasTopbarChat) audit.issues.push('index.html missing .topbar-chat link to /chat');
if (!topbarChatVisibleMobile) audit.issues.push('.topbar-chat is hidden on <=650px mobile');

// 5. Aesthetic, Responsive & Accessibility static checks
const cssChecks = {
  mobile_breakpoint_650: styleCss.includes('@media(max-width:650px)'),
  tablet_breakpoint_1150: styleCss.includes('@media(max-width:1150px)'),
  reduced_motion: styleCss.includes('prefers-reduced-motion'),
  focus_visible: styleCss.includes(':focus-visible'),
  tabular_nums: styleCss.includes('tabular-nums'),
  clamp_typography: styleCss.includes('clamp('),
  index_has_topbar_chat: indexHasTopbarChat,
  topbar_chat_visible_mobile: topbarChatVisibleMobile,
  mobile_hides_chat_link_in_aside: /max-width:650px[\s\S]*\.chat-link\{display:none\}/.test(styleCss),
  chat_html_mobile_breakpoint: chatHtml.includes('@media(max-width:600px)'),
  chat_html_learning_panel: chatHtml.includes('id="learning-panel"'),
  chat_html_confirm_flow: chatHtml.includes('appendConfirmation') && chatHtml.includes('/api/execute'),
  chat_html_csv_xss_guard: chatHtml.includes("replace(/^[=+@-]/,\"'$&\")"),
  briefing_cards_count: (briefingResp.items || []).length,
  learning_panel_clean: learningResp.active_synonym_count === 0,
};
if (!topbarChatVisibleMobile) {
  audit.ux_notes.push('On <=650px mobile, .chat-link in aside is hidden and topbar-chat is missing.');
} else if (cssChecks.mobile_hides_chat_link_in_aside) {
  audit.ux_notes.push('Sidebar .chat-link hides on <=650px mobile while .topbar-chat pill remains visible in the topbar for direct /chat access.');
}

console.log(JSON.stringify({ audit, cssChecks }, null, 2));
if (audit.issues.length > 0) process.exit(1);
