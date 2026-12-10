let periodView={grain:'month',from:'',to:'',preset:'all'};
function periodKey(day,grain){
 if(grain==='year')return day.slice(0,4);
 if(grain==='month')return day.slice(0,7);
 if(grain==='quarter')return `${day.slice(0,4)}-Q${Math.floor((Number(day.slice(5,7))-1)/3)+1}`;
 if(grain==='week'){
  const date=new Date(day+'T00:00:00Z');
  date.setUTCDate(date.getUTCDate()-(date.getUTCDay()+6)%7);
  return date.toISOString().slice(0,10);
 }
 return day;
}
function aggregatePeriod(rows,grain,from,to){
 const groups=new Map();
 for(const row of rows){
  const day=String(row.day).slice(0,10);
  if(day<from||day>to)continue;
  const key=periodKey(day,grain);
  const group=groups.get(key)||{period:key,net_sales:0,cogs:0,gross_profit:0};
  group.net_sales+=Number(row.net_sales||0);group.cogs+=Number(row.cogs||0);
  group.gross_profit=group.net_sales-group.cogs;groups.set(key,group);
 }
 return [...groups.values()].sort((a,b)=>b.period.localeCompare(a.period));
}
function periodPanel(){
 const days=D.daily.map(r=>String(r.day).slice(0,10)).sort();
 if(!days.length)return '<div class="panel empty">Chưa có dữ liệu doanh thu theo ngày.</div>';
 const earliest=days[0],latest=days.at(-1);
 const ckptDay=String(D.as_of||'').slice(0,10);
 const isLatestPartial=(latest===ckptDay&&days.length>=2);
 const latestComplete=isLatestPartial?days[days.length-2]:latest;
 const from=periodView.from||earliest,to=periodView.to||latest;
 const isFullHistory=(from===earliest&&to===latest);
 const activePreset=isFullHistory&&(!periodView.preset||periodView.preset==='all')?'all':(periodView.preset||'custom');
 const names={day:'Ngày',week:'Tuần',month:'Tháng',quarter:'Quý',year:'Năm'};
 const rows=aggregatePeriod(D.daily,periodView.grain,from,to);
 labels.period=periodView.grain==='week'?'Tuần bắt đầu (thứ Hai)':names[periodView.grain];
 const fromVi=formatChartDate(from,'day'),toVi=formatChartDate(to,'day'),latestVi=formatChartDate(latest,'day'),latestCompVi=formatChartDate(latestComplete,'day');
 const monthEnd=new Date(Date.UTC(Number(latest.slice(0,4)),Number(latest.slice(5,7)),0)).toISOString().slice(0,10);
 let partialPeriod='';
 if(to===latest&&latest===ckptDay){
  if(periodView.grain==='day')partialPeriod=`Ngày ${latestVi} đang chạy (chưa đủ 24h).`;
  if(periodView.grain==='week'){
   const day=new Date(latest+'T00:00:00Z'),weekEnd=new Date(day);
   weekEnd.setUTCDate(weekEnd.getUTCDate()+(7-weekEnd.getUTCDay())%7);
   if(latest<weekEnd.toISOString().slice(0,10))partialPeriod=`Tuần hiện tại mới ghi nhận đến ${latestVi}; chưa đủ cả tuần.`;
  }
  if(periodView.grain==='month'&&latest<monthEnd)partialPeriod=`Tháng ${latest.slice(5,7)}/${latest.slice(0,4)} mới ghi nhận đến ${latestVi}; chưa đủ cả tháng.`;
  if(periodView.grain==='quarter'){
   const month=Number(latest.slice(5,7)),quarterEndMonth=Math.floor((month-1)/3)*3+3;
   const quarterEnd=new Date(Date.UTC(Number(latest.slice(0,4)),quarterEndMonth,0)).toISOString().slice(0,10);
   if(latest<quarterEnd)partialPeriod=`Quý hiện tại mới ghi nhận đến ${latestVi}; chưa đủ cả quý.`;
  }
  if(periodView.grain==='year'&&latest.slice(5,10)!=='12-31')partialPeriod=`Năm ${latest.slice(0,4)} mới ghi nhận đến ${latestVi}; chưa đủ cả năm.`;
 }
 const years=[...new Set(days.map(d=>d.slice(0,4)))].sort().reverse();
 const months=[...new Set(days.map(d=>d.slice(0,7)))].sort().reverse();
 const selMonth=(from.slice(0,7)===to.slice(0,7)&&from.endsWith('-01'))?from.slice(0,7):'';
 const selYear=(from.slice(0,4)===to.slice(0,4)&&from.endsWith('-01-01'))?from.slice(0,4):'';
 const selDay=(from===to)?from:'';
 // Use complete days when ending on an incomplete checkpoint day so period-over-period % is apples-to-apples
 const cmpTo=(to===latest&&isLatestPartial&&from<latest)?latestComplete:to;
 const cmpDays=Math.max(1,Math.round((Date.parse(cmpTo+'T00:00:00Z')-Date.parse(from+'T00:00:00Z'))/86400000)+1);
 const rangeDays=Math.max(1,Math.round((Date.parse(to+'T00:00:00Z')-Date.parse(from+'T00:00:00Z'))/86400000)+1);
 const previousTo=new Date(Date.parse(from+'T00:00:00Z')-86400000).toISOString().slice(0,10);
 const previousFrom=new Date(Date.parse(previousTo+'T00:00:00Z')-(cmpDays-1)*86400000).toISOString().slice(0,10);
 const previousRows=aggregatePeriod(D.daily,'day',previousFrom,previousTo);
 const currentCmpRows=(cmpTo!==to)?aggregatePeriod(D.daily,'day',from,cmpTo):rows;
 const hasPrevious=previousFrom>=earliest&&previousRows.length===cmpDays&&!(from===latest&&isLatestPartial);
 // Synchronize KPI cards with Global Store Filter when active
 let cardSales=sum(rows,'net_sales'),cardCogs=sum(rows,'cogs'),cardGross=sum(rows,'gross_profit'),storeScopeNote='';
 if(execStore){
  const isDateFiltered=(from!==earliest||to!==latest);
  const bdKey=`${D.as_of}|${from}|${to}`;
  const bd=isDateFiltered?salesBreakdownCache[bdKey]:null;
  if(isDateFiltered&&!bd)loadSalesBreakdown(from,to,bdKey);
  const srcStores=isDateFiltered?(bd?bd.stores:null):(D.stores||[]);
  const matchedStore=srcStores?srcStores.find(s=>s.name===execStore):null;
  if(matchedStore){
   cardSales=Number(matchedStore.net_sales||0);
   cardCogs=Number(matchedStore.cogs||0);
   cardGross=Number(matchedStore.gross_profit||(cardSales-cardCogs));
   storeScopeNote=` · KPI của ${execStore}`;
  }else if(isDateFiltered){
   storeScopeNote=` · Đang tải số liệu riêng ${execStore}…`;
  }
 }
 const previousSales=hasPrevious?sum(previousRows,'net_sales'):null;
 const currentCmpSales=sum(currentCmpRows,'net_sales');
 const changePct=(hasPrevious&&previousSales>0)?(currentCmpSales/previousSales-1)*100:null;
 const prevSpanVi=previousFrom===previousTo?formatChartDate(previousFrom,'day'):`${formatChartDate(previousFrom,'day')} → ${formatChartDate(previousTo,'day')}`;
 const cmpNote=(cmpTo!==to)?` (tính trên ${cmpDays} ngày đủ đến ${latestCompVi})`:` (${cmpDays} ngày)`;
 const fourthCard=changePct!==null
  ?['So với kỳ liền trước'+(execStore?' (Toàn chuỗi)':''),`${changePct>=0?'+':''}${fmt(changePct)}%`,'',`Đối chiếu ${prevSpanVi}${cmpNote}`]
  :(from===latest&&isLatestPartial)
   ?['Trạng thái ngày đang chạy','Chưa đủ 24h','',`Chọn "${latestCompVi}" để so sánh ngày hoàn chỉnh`]
   :['Doanh thu bình quân / ngày',Math.round(cardSales/rangeDays),'VND',`Trung bình trên ${fmt(rangeDays)} ngày trong phạm vi chọn`];
 const winOptsByGrain={
  day:[['30','30 ngày'],['90','90 ngày'],['365','1 năm'],['all','Toàn bộ']],
  week:[['12','12 tuần'],['26','26 tuần'],['52','1 năm'],['all','Toàn bộ']],
  month:[['6','6T'],['12','12T'],['24','24T'],['all','Toàn bộ']],
  quarter:[['4','4Q'],['8','8Q'],['12','12Q'],['all','Toàn bộ']],
  year:null,
 };
 const winOpts=rows.length>8?(winOptsByGrain[periodView.grain]||null):null;
 const defWin=(periodView.grain==='day'&&rows.length>180)?'90':'all';
 const presetItems=[
  ['latest_complete','Ngày đủ gần nhất'],['today','Hôm nay (đang chạy)'],['7d','7 ngày'],['30d','30 ngày'],
  ['this_month','Tháng này'],['prev_month','Tháng trước'],['this_quarter','Quý này'],['prev_quarter','Quý trước'],['this_year','Năm nay']
 ];
 return `<div class="period-section"><div class="section-heading"><h2>Phân tích theo thời gian${execStore?` · ${esc(execStore)}`:''}</h2><span>Doanh thu · Giá vốn · Lợi nhuận gộp${esc(storeScopeNote)}</span></div>
 <div class="period-toolbar"><div class="period-tabs" role="group" aria-label="Nhóm dữ liệu theo thời gian">${Object.entries(names).map(([key,name])=>`<button type="button" aria-pressed="${periodView.grain===key}" onclick="setPeriodGrain('${key}')">${name}</button>`).join('')}</div>
 <div class="period-tabs" role="group" aria-label="Chọn nhanh khoảng thời gian">
  ${presetItems.map(([k,lbl])=>`<button type="button" aria-pressed="${activePreset===k}" onclick="quickPreset('${k}','${latest}','${earliest}')">${lbl}</button>`).join('')}
  <button type="button" aria-pressed="${activePreset==='all'}" onclick="resetPeriod()">Toàn bộ</button>
 </div></div>
 <div class="period-toolbar" style="margin-top:8px">
 <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center">
  <label>Xem 1 ngày<span class="vi-date-wrap"><span class="vi-date-text ${selDay?'':'is-placeholder'}" data-date-for="pick-day">${selDay?esc(formatChartDate(selDay,'day')):'Chọn ngày (dd/mm/yyyy)'}</span><span class="vi-date-icon" aria-hidden="true">📅</span><input type="date" id="pick-day" aria-label="Xem 1 ngày" value="${esc(selDay)}" min="${earliest}" max="${latest}" onclick="if(this.showPicker){try{this.showPicker()}catch{}}"></span></label>
  <label>Xem theo tháng<select id="pick-month"><option value="">Tất cả các tháng</option>${months.map(ym=>`<option value="${ym}" ${selMonth===ym?'selected':''}>Tháng ${ym.slice(5,7)}/${ym.slice(0,4)}</option>`).join('')}</select></label>
  <label>Xem theo năm<select id="pick-year"><option value="">Tất cả năm</option>${years.map(y=>`<option value="${y}" ${selYear===y?'selected':''}>Năm ${y}</option>`).join('')}</select></label>
 </div>
 <form id="period-form"><label>Từ ngày<span class="vi-date-wrap"><span class="vi-date-text" data-date-for="period-from">${esc(fromVi)}</span><span class="vi-date-icon" aria-hidden="true">📅</span><input type="date" id="period-from" aria-label="Từ ngày" value="${esc(from)}" min="${earliest}" max="${latest}" required onclick="if(this.showPicker){try{this.showPicker()}catch{}}"></span></label><label>Đến ngày<span class="vi-date-wrap"><span class="vi-date-text" data-date-for="period-to">${esc(toVi)}</span><span class="vi-date-icon" aria-hidden="true">📅</span><input type="date" id="period-to" aria-label="Đến ngày" value="${esc(to)}" min="${earliest}" max="${latest}" required onclick="if(this.showPicker){try{this.showPicker()}catch{}}"></span></label><button type="submit">Áp dụng</button></form></div>
 <p class="note">Đang xem <b>${esc(from===to?fromVi:`${fromVi} → ${toVi}`)}</b> (${fmt(rangeDays)} ngày) · Nhóm theo <b>${names[periodView.grain]}</b>.${partialPeriod?` <strong class="partial-period">${esc(partialPeriod)}</strong>${isLatestPartial&&from<=latestComplete?` <button type="button" class="briefing-link-btn" onclick="excludePartialDay('${latestComplete}')">Chốt đến hết ngày đủ ${latestCompVi} →</button>`:''}`:''}</p>
 ${cards([['Doanh thu thuần',cardSales,'VND',execStore?`Chi nhánh ${execStore}`:`${fromVi} → ${toVi}`],['Giá vốn',cardCogs,'VND',execStore?`Giá vốn ${execStore}`:'Giá vốn hàng bán'],['Lợi nhuận gộp',cardGross,'VND',cardSales?`Biên gộp ${fmt(cardGross/cardSales*100)}%`:''],fourthCard])}
 ${rows.length?chart('Doanh thu & lợi nhuận gộp theo '+names[periodView.grain].toLowerCase()+(execStore?' (Nhịp toàn chuỗi 10 CH)':''),rows,'period',['net_sales','gross_profit'],['Doanh thu thuần','Lợi nhuận gộp'],1e6,'tr',{key:`period_chart_${periodView.grain}`,modes:rows.length<=95?[['line','Đường'],['bar','Cột'],['area','Vùng']]:[['line','Đường'],['area','Vùng']],allowWindow:Boolean(winOpts),windowOptions:winOpts,defaultWindow:defWin,smoothDelta:periodView.grain==='day',partialLast:Boolean(partialPeriod),timeBadge:`${names[periodView.grain]}: ${fromVi} → ${toVi}`}):'<div class="panel empty">Không có giao dịch trong khoảng ngày đã chọn.</div>'}
 ${table('Chi tiết theo '+names[periodView.grain].toLowerCase()+(execStore?' (Toàn chuỗi)': ''),rows,'daily',['period','net_sales','cogs','gross_profit'])}</div>`;
}
window.excludePartialDay=compDay=>{if(!compDay)return;periodView={...periodView,to:compDay,preset:'custom'};render();};
window.setPeriodGrain=grain=>{if(['day','week','month','quarter','year'].includes(grain)){periodView.grain=grain;render()}};
window.resetPeriod=()=>{periodView={grain:periodView.grain||'month',from:'',to:'',preset:'all'};render()};
window.quickPreset=(kind,latest,earliest)=>{
 const ckptDay=String(D?.as_of||'').slice(0,10);
 const days=(D?.daily||[]).map(r=>String(r.day).slice(0,10)).sort();
 const latestComp=(latest===ckptDay&&days.length>=2)?days[days.length-2]:latest;
 const anchor=(kind==='latest_complete'||kind==='7d'||kind==='30d')?latestComp:latest;
 const d=new Date(anchor+'T00:00:00Z');
 const iso=x=>x.toISOString().slice(0,10);
 const clamp=s=>s<earliest?earliest:s>latest?latest:s;
 if(kind==='latest_complete'){periodView={grain:'day',from:latestComp,to:latestComp,preset:kind};}
 else if(kind==='today'){periodView={grain:'day',from:latest,to:latest,preset:kind};}
 else if(kind==='7d'){d.setUTCDate(d.getUTCDate()-6);periodView={grain:'day',from:clamp(iso(d)),to:anchor,preset:kind};}
 else if(kind==='30d'){d.setUTCDate(d.getUTCDate()-29);periodView={grain:'day',from:clamp(iso(d)),to:anchor,preset:kind};}
 else if(kind==='this_month'){periodView={grain:'day',from:clamp(latest.slice(0,7)+'-01'),to:latest,preset:kind};}
 else if(kind==='this_quarter'){
  const month=Number(latest.slice(5,7)),quarterStartMonth=Math.floor((month-1)/3)*3+1;
  periodView={grain:'quarter',from:clamp(`${latest.slice(0,4)}-${String(quarterStartMonth).padStart(2,'0')}-01`),to:latest,preset:kind};
 }
 else if(kind==='prev_quarter'){
  const month=Number(latest.slice(5,7)),quarterStartMonth=Math.floor((month-1)/3)*3+1;
  const previousQuarterEndDate=new Date(Date.UTC(Number(latest.slice(0,4)),quarterStartMonth-1,1));
  previousQuarterEndDate.setUTCDate(0);
  const previousQuarterEnd=iso(previousQuarterEndDate);
  const previousQuarterStartMonth=Math.floor(previousQuarterEndDate.getUTCMonth()/3)*3+1;
  periodView={grain:'quarter',from:clamp(`${previousQuarterEndDate.getUTCFullYear()}-${String(previousQuarterStartMonth).padStart(2,'0')}-01`),to:clamp(previousQuarterEnd),preset:kind};
 }
 else if(kind==='this_year'){periodView={grain:'year',from:clamp(latest.slice(0,4)+'-01-01'),to:latest,preset:kind};}
 else if(kind==='prev_month'){
  const first=new Date(latest.slice(0,7)+'-01T00:00:00Z');
  first.setUTCDate(first.getUTCDate()-1);
  const ym=iso(first).slice(0,7);
  periodView={grain:'month',from:ym+'-01',to:iso(first),preset:kind};
 }
 render();
};
function bindPeriod(){
 const form=$('#period-form');if(!form)return;
 const days=D.daily.map(r=>String(r.day).slice(0,10)).sort();
 if(!days.length)return;
 const earliest=days[0],latest=days.at(-1);
 const from=$('#period-from'),to=$('#period-to');
 const syncViDate=(inp,emptyTxt)=>{const span=document.querySelector(`[data-date-for="${inp.id}"]`);if(!span)return;span.textContent=inp.value?formatChartDate(inp.value,'day'):emptyTxt;span.classList.toggle('is-placeholder',!inp.value);};
 const validate=()=>{syncViDate(from,'dd/mm/yyyy');syncViDate(to,'dd/mm/yyyy');to.setCustomValidity(from.value>to.value?'Ngày kết thúc phải từ ngày bắt đầu trở đi.':'');};
 from.oninput=to.oninput=validate;
 form.onsubmit=e=>{e.preventDefault();validate();if(!form.reportValidity())return;periodView.from=from.value;periodView.to=to.value;periodView.preset='custom';render()};
 const pickDay=$('#pick-day'),pickMonth=$('#pick-month'),pickYear=$('#pick-year');
 if(pickDay){pickDay.oninput=()=>syncViDate(pickDay,'Chọn ngày (dd/mm/yyyy)');pickDay.onchange=()=>{if(!pickDay.value){resetPeriod();return;}periodView={grain:'day',from:pickDay.value,to:pickDay.value,preset:'custom'};render()};}
 if(pickMonth)pickMonth.onchange=()=>{
  if(!pickMonth.value){resetPeriod();return;}
  const [y,m]=pickMonth.value.split('-').map(Number);
  const lastDay=new Date(Date.UTC(y,m,0)).toISOString().slice(0,10);
  const f=`${pickMonth.value}-01`, t=lastDay>latest?latest:lastDay;
  periodView={grain:'month',from:f<earliest?earliest:f,to:t,preset:'custom'};render();
 };
 if(pickYear)pickYear.onchange=()=>{
  if(!pickYear.value){resetPeriod();return;}
  const f=`${pickYear.value}-01-01`, t=`${pickYear.value}-12-31`;
  periodView={grain:'year',from:f<earliest?earliest:f,to:t>latest?latest:t,preset:'custom'};render();
 };
}

function compactMoney(value,unit){
 if(unit&&unit!=='VND')return money(value);
 const n=Math.abs(value);
 return n>=1e9?fmt(value/1e9)+' tỷ':n>=1e6?fmt(value/1e6)+' triệu':money(value);
}
function renderNav(){
 const icons=['◫','↗','♙','▦','◇','⇄','⌁','✧'];
 $('#title').textContent=tabs.find(t=>t[0]===active)[1];
 $('#nav').innerHTML=tabs.map(([id,name],i)=>`<button class="${active===id?'active':''}" ${active===id?'aria-current="page"':''} onclick="navigate('${id}')"><span class="nav-icon" aria-hidden="true">${icons[i]}</span>${name}</button>`).join('');
}
function renderLoading(){
 $('#stamp').textContent='Doanh thu, lợi nhuận, dòng tiền và tồn kho.';
 $('#content').innerHTML='<div class="cards">'+['Doanh thu thuần','Lợi nhuận trước thuế','Tiền sẵn dùng','Giá trị hàng tồn'].map(n=>'<div class="card"><div class="label">'+n+'</div><div class="skeleton"></div><small>Chờ dữ liệu tổng hợp</small></div>').join('')+'</div><div class="panel loading-panel"><div class="loading-symbol" aria-hidden="true"></div><h2>Đang chuẩn bị báo cáo</h2><p>Dữ liệu được tổng hợp tại cùng một mốc để các chỉ số nhất quán. Bạn có thể <a href="./chat.html">mở trợ lý SQL</a> để hỏi dữ liệu trong lúc chờ.</p></div>';
 if(active==='assistant')$('#content').innerHTML='<div class="panel loading-panel"><h2>Trợ lý dữ liệu tiếng Việt</h2><p>Hỏi doanh thu, đơn hàng hoặc số dư và nhận kết quả kèm SQL.</p><p><a href="./chat.html">Mở chatbot SQL ↗</a></p></div>';
}
const $=s=>document.querySelector(s),esc=x=>String(x??'—').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt=x=>x==null?'—':new Intl.NumberFormat('vi-VN',{maximumFractionDigits:2}).format(x),money=x=>fmt(Math.round(x||0));
const sum=(a,k)=>a.reduce((s,r)=>s+Number(r[k]||0),0);
const tabs=[["overview","Tổng quan"],["sales","Phân tích bán hàng"],["customers","Khách hàng"],["inventory","Quản trị tồn kho"],["suppliers","Nhà cung cấp"],["cash","Dòng tiền"],["forecast","Dự báo & kế hoạch"],["assistant","Trợ lý dữ liệu"]];
const initTab=(typeof location!=='undefined'&&location&&location.search&&typeof URLSearchParams!=='undefined')?new URLSearchParams(location.search).get('tab'):'';
let D=null,active=tabs.some(t=>t[0]===initTab)?initTab:"overview",timer=null,tableId=0,chartId=0;
let salesBreakdownCache={},salesBreakdownPending='';
function loadSalesBreakdown(from,to,key){
 if(salesBreakdownPending===key)return;
 salesBreakdownPending=key;
 fetch(`/api/sales-breakdown?from=${encodeURIComponent(from)}&to=${encodeURIComponent(to)}`)
  .then(r=>r.ok?r.json():Promise.reject(new Error('HTTP '+r.status)))
  .then(bd=>{
   if(salesBreakdownPending===key)salesBreakdownPending='';
   if(bd&&Array.isArray(bd.stores)){
    salesBreakdownCache[key]=bd;
    if(active==='sales'||(active==='overview'&&execStore)){
     const days=D.daily.map(r=>String(r.day).slice(0,10)).sort();
     const f=periodView.from||days[0],t=periodView.to||days.at(-1);
     if(`${D.as_of}|${f}|${t}`===key)updateView();
    }
   }
  })
  .catch(()=>{if(salesBreakdownPending===key)salesBreakdownPending=''});
}
const labels={"smape":"sMAPE","bias_pct":"Thiên lệch (%)","evaluation_cutoff":"Mốc khóa đánh giá","validation_wape":"WAPE validation (tỷ lệ)","test_wape":"WAPE test (tỷ lệ)","prediction":"Dự báo","target":"Chỉ tiêu","model":"Mô hình","selected_model":"Mô hình chọn","mae":"MAE","rmse":"RMSE","wape":"WAPE","naive_wape":"WAPE tuần trước","training_days":"Ngày lịch sử","holdout_days":"Ngày đánh giá","selection_folds":"Số cửa sổ chọn","status":"Trạng thái","evaluation_horizon":"Chân trời đánh giá","holdout_start":"Đánh giá từ","holdout_end":"Đánh giá đến","stock":"Giá trị tồn kho","receivables":"Phải thu","payables":"Phải trả NCC","cash":"Tiền sẵn dùng","older_60d":"SL tồn ≥ 60 ngày","expires_30d":"SL hết hạn ≤ 30 ngày","forecast_units":"SL bán dự báo","behavior_group":"Nhóm hành vi","group":"Nhóm","customers":"Số khách","name":"Tên","id":"Mã / chứng từ","month":"Tháng","day":"Ngày","net_sales":"Doanh thu thuần","cogs":"Giá vốn","expenses":"Chi phí khác","profit_before_income_tax":"LN trước thuế","gross_profit":"Lợi nhuận gộp","channel":"Kênh","units":"SL thuần","segment":"Phân khúc","purchases":"Lần mua","net_spend":"Giá trị mua thuần","last_purchase":"Lần mua gần nhất","recency_days":"Ngày chưa mua","warehouse_id":"Mã kho","store":"Cửa hàng","product_id":"Mã SP","product":"Sản phẩm","quantity":"Số lượng","reserved":"Đang giữ","value":"Giá trị tồn","available":"Khả dụng","sold_28d":"Bán 28 ngày","incoming":"Đang đặt","purchase_multiple":"SL/kiện","received_at":"Ngày nhận","expires_on":"Hết hạn","age_days":"Tuổi lô (ngày)","days_to_expiry":"Ngày tới hết hạn","affected_order_lines":"Dòng thiếu hàng","affected_orders":"Đơn liên quan","short_units":"SL thiếu","terms_days":"Hạn trả (ngày)","purchase_lines":"Dòng mua","completed_lines":"Đã nhận đủ","late_completed_lines":"Nhận đủ trễ","overdue_open_lines":"Chưa đủ quá hạn","split_lines":"Nhận nhiều đợt","outstanding":"Còn phải trả / thu","overdue":"Quá hạn","kind":"Loại","due_at":"Đến hạn","activity":"Hoạt động","amount":"Số tiền","occurred_at":"Thời điểm","customer":"Khách hàng","net":"Tiền hàng","tax":"Thuế","cost":"Giá vốn","forecast":"Dự báo","low":"Dải dưới","high":"Dải trên","daily_units":"SL/ngày","cover_days":"Ngày đủ hàng","suggested_units":"Gợi ý nhập","week":"Tuần","ending":"Đến ngày","known_in":"Thu đã biết","known_out":"Chi đã biết","known_balance":"Tiền theo nghĩa vụ","trend_balance":"Tiền theo xu hướng","stress_balance":"Tiền khi căng thẳng","till_cash":"Tiền quỹ","bank":"Tiền ngân hàng","pending_settlement":"Chờ đối soát","loan_principal":"Dư nợ vay"};
Object.assign(labels,{
 lead_week:'Tuần chân trời',calibration_observations:'Residual calibration',holdout_days:'Ngày holdout',
 half_width:'Nửa độ rộng dải',interval_half_width:'Nửa độ rộng dải',lower_offset:'Biên dưới',upper_offset:'Biên trên',
 holdout_coverage:'Độ bao phủ holdout',asymmetric_low:'Dải dưới bất đối xứng',asymmetric_high:'Dải trên bất đối xứng',
 direction:'Hướng dòng tiền',
 shelf_life_days:'Vòng đời (ngày)',unit_cost:'Giá vốn ĐV',unit_price:'Giá bán TB',sold_7d:'Bán 7 ngày',
 demand_std:'Độ lệch chuẩn ngày',expired_qty:'SL quá hạn',exp_3d_qty:'SL hạn ≤ 3 ngày',exp_7d_qty:'SL hạn ≤ 7 ngày',
 supplier_name:'Nhà cung cấp gợi ý',expiring_waste_units:'SL cận hạn khó bán kịp',estimated_po_cost:'Chi phí PO dự kiến',
 policy_mode:'Chính sách đặt hàng',po_priority:'Mức ưu tiên PO',risk_tier:'Nhóm hành động CSKH',avg_cycle_days:'Chu kỳ mua cũ (ngày)',
 lot_value:'Giá trị vốn lô',lot_id:'Mã lô hàng',
 expired_units:'SL đã quá hạn',expires_7d:'SL hết hạn ≤ 7 ngày',expires_14d:'SL hết hạn ≤ 14 ngày',
 expired_lots:'Số lô quá hạn',exp7_lots:'Số lô ≤ 7 ngày',exp30_lots:'Số lô ≤ 30 ngày',
 at_risk_7d_value:'Vốn rủi ro ≤ 7 ngày',at_risk_30d_value:'Vốn rủi ro ≤ 30 ngày',
 surplus_units:'SL dư nguy cơ hủy',transfer_units:'SL điều chuyển',target_store:'Cửa hàng nhận',
 markdown_pct:'Giảm giá xả (%)',at_risk_value:'Giá trị vốn rủi ro',expected_recovery:'Dự kiến thu hồi vốn',
 recommended_action:'Hành động đề xuất',
 p_alive:'Xác suất còn mua',pred_orders_90d:'Đơn dự kiến 90 ngày',clv_90d:'Giá trị CLV 90 ngày',
 clv_segment:'Phân tầng CLV',revenue_at_risk:'Doanh thu rủi ro 90 ngày',
 distinct_order_days:'Số ngày mua',tenure_days:'Tuổi khách (ngày)',tx_days:'Khoảng mua lặp (ngày)',
 opex:'Chi phí vận hành',depreciation:'Khấu hao tài sản',payment_fees:'Phí thanh toán',
 bad_debt:'Chi phí nợ xấu',shrink_loss:'Hao hụt tồn kho',ebitda:'EBITDA cửa hàng',ebitda_margin_pct:'Biên EBITDA (%)',net_margin_pct:'Biên lãi trước thuế (%)',
 expiry_loss:'Hủy hàng hết hạn',stocktake_loss:'Lệch kiểm kê',total_shrink_loss:'Tổng hao hụt kho',
 return_count:'Số phiếu trả hàng',return_net:'Giá trị trả hàng',shrink_rate_pct:'Tỷ lệ hao hụt (%)',
 return_rate_pct:'Tỷ lệ trả hàng (%)',
 product_a:'Sản phẩm chính',product_b:'Sản phẩm mua kèm',co_orders:'Hóa đơn mua chung',expected_co_orders:'Kỳ vọng độc lập (H₀)',
 support_pct:'Tỷ lệ hóa đơn (%)',confidence_pct:'Xác suất mua kèm (%)',lift_score:'Hệ số kết hợp (Lift)',z_score:'Thống kê z',fdr_q_value:'q-value (FDR)',significance:'Kiểm định thống kê',
 asym_holdout_coverage:'Bao phủ dải bất đối xứng',
 supplier_late_pct:'NCC giao trễ (%)',transfer_fee:'Phí xe bảo ôn',
 store_count:'Số CH nhận',sku_store_lines:'Số dòng SKU–kho',urgent_lines:'Dòng khẩn cấp (≤ 7d)',
 total_units:'Tổng SL đặt',urgent_po_cost:'PO khẩn cấp (VND)',total_po_cost:'Tổng giá trị PO',
 late_rate_pct:'Tỷ lệ giao trễ (%)',overdue_payable:'Nợ quá hạn NCC',procurement_status:'Trạng thái gửi PO',
 dio_days:'DIO (ngày tồn)',dso_days:'DSO (ngày thu)',dpo_days:'DPO (ngày trả)',ccc_days:'CCC (ngày tiền mặt)',
 net_working_capital:'Vốn lưu động ròng',
 pipeline_target:'Luồng dự báo',wape_pct:'WAPE (%)',naive_wape_pct:'WAPE mốc tuần (%)',skill_gain_pct:'Cải thiện (%)',
 cqr_coverage_pct:'Bao phủ CQR (%)',aci_coverage_pct:'Bao phủ ACI (%)',sla_status:'Trạng thái chuẩn',
 decision_id:'Mã duyệt',created_at_display:'Thời điểm duyệt',as_of_display:'Mốc dữ liệu',
 decision_type_label:'Loại quyết định',impact_label:'Bản chất tài chính',scope_target:'Phạm vi áp dụng',actor_label:'Vai trò duyệt',
 status_label:'Trạng thái',estimated_amount:'Giá trị tài chính (VND)',item_count:'Số dòng / ĐV',note:'Ghi chú chỉ đạo'
});
function cards(items){return '<div class="cards">'+items.map(([a,b,c,help,tone])=>{const u=(c==='')?'':(c||'VND');const autoNeg=(typeof b==='number'&&b<0)||(typeof b==='string'&&b.startsWith('-'));const valCls=tone==='positive'?'positive':tone==='neutral'?'':autoNeg?'negative':'';return `<div class="card"><div class="label">${esc(a)}</div><div class="value ${valCls}">${typeof b==='number'?compactMoney(b,u||'VND'):esc(b)}</div><small>${esc(u)}${u&&help?' · ':''}${help?esc(help):''}</small></div>`;}).join('')+'</div>'}
function source(key){return D.sources[key]?`<details><summary>Xem truy vấn và nguồn số liệu</summary><pre>${esc(D.sources[key])}</pre></details>`:''}
function renderTableCountText(total,page,pageSize){
 if(!total)return '0 / 0 dòng';
 const start=(page-1)*pageSize+1,end=Math.min(start+pageSize-1,total);
 return `Hiển thị ${start.toLocaleString('vi-VN')}–${end.toLocaleString('vi-VN')} / ${total.toLocaleString('vi-VN')} dòng`;
}
function renderTablePagerHtml(id,total,page,pageSize){
 if(total<=25&&pageSize===25)return '';
 const totalPages=Math.max(1,Math.ceil(total/pageSize));
 return `<div class="table-pager-nav"><button type="button" onclick="goTablePage('${id}',${page-1})" ${page<=1?'disabled':''}>‹ Trước</button><span>Trang <b>${page.toLocaleString('vi-VN')}</b> / ${totalPages.toLocaleString('vi-VN')}</span><button type="button" onclick="goTablePage('${id}',${page+1})" ${page>=totalPages?'disabled':''}>Sau ›</button></div><label>Số dòng/trang <select aria-label="Số dòng mỗi trang" onchange="setTablePageSize('${id}',Number(this.value))">${[25,50,100,500].map(n=>`<option value="${n}" ${pageSize===n?'selected':''}>${n}</option>`).join('')}</select></label>`;
}
function renderTablePage(id){
 const t=window.tableRows?.[id];if(!t)return;
 const total=t.filtered.length,totalPages=Math.max(1,Math.ceil(total/t.pageSize));
 t.page=Math.max(1,Math.min(t.page,totalPages));
 const start=(t.page-1)*t.pageSize,slice=t.filtered.slice(start,start+t.pageSize);
 const wrap=$('#'+id);if(wrap)wrap.innerHTML=tableBody(slice,t.cols);
 const cnt=$('#'+id+'-count');if(cnt)cnt.textContent=renderTableCountText(total,t.page,t.pageSize);
 const pager=$('#'+id+'-pager');if(pager)pager.innerHTML=renderTablePagerHtml(id,total,t.page,t.pageSize);
}
function table(title,rows,key='',columns=null,collapsed=false){
 const id='t'+(++tableId);
 const cols=columns||(rows.length?Object.keys(rows[0]):[]);
 const newestKeys=new Set(['balance_history','monthly','daily','daily_units','cash_daily','cashflow','invoices','receivables','obligations']);
 let tableRows=rows;
 if(newestKeys.has(key)){
  const timeColumn=cols.find(c=>['month','day','period','occurred_at','due_at','received_at','week','year'].includes(c));
  if(timeColumn)tableRows=[...rows].sort((a,b)=>String(b[timeColumn]??'').localeCompare(String(a[timeColumn]??''),'vi'));
 }
 const pageSize=25;
 window.tableRows=window.tableRows||{};
 window.tableRows[id]={rows:tableRows,cols,filtered:tableRows,page:1,pageSize,title};
 const noteHtml=D.notes[key]?`<p class="note">${esc(D.notes[key])}</p>`:'';
 const body=`<div class="panel"><h2>${esc(title)}</h2>${noteHtml}<div class="tabletools"><input aria-label="Tìm trong ${esc(title)}" placeholder="Tìm tên, mã, cửa hàng…" oninput="filterTable('${id}',this.value)"><button onclick="downloadTable('${id}')">Xuất CSV</button><small id="${id}-count">${renderTableCountText(tableRows.length,1,pageSize)}</small></div><div class="tablewrap" id="${id}">${tableBody(tableRows.slice(0,pageSize),cols)}</div><div class="table-pager" id="${id}-pager">${renderTablePagerHtml(id,tableRows.length,1,pageSize)}</div>${source(key)}</div>`;
 return collapsed?`<details class="table-disclosure"><summary>${esc(title)} · ${tableRows.length.toLocaleString('vi-VN')} dòng</summary>${body}</details>`:body;
}
const ID_COLS=new Set(['id','warehouse_id','product_id','employee_id','customer_id']);
const RATIO_COLS=new Set(['holdout_coverage','asym_holdout_coverage','validation_wape','test_wape','p_alive']);
const ENUM_LABELS={OPERATING:'Vận hành',INVESTING:'Đầu tư',FINANCING:'Tài chính',business:'Doanh nghiệp (B2B)',retail:'Bán lẻ',loyal:'Khách thân thiết',CUSTOMER:'Khách hàng',SUPPLIER:'Nhà cung cấp',REFUND:'Hoàn tiền',SETTLEMENT:'Đối soát thẻ',EXPENSE:'Chi phí'};
const ROUND_INT_COLS=new Set(['mae','rmse','half_width','interval_half_width','lower_offset','upper_offset','prediction']);
function formatCell(col,val){
 if(val===null||val===undefined||val==='')return '—';
 if(typeof val==='number'){
  if(!Number.isFinite(val))return '—';
  if(ID_COLS.has(col))return String(Math.trunc(val));
  if(col==='p_alive')return val<=0?'0%':val<0.01?'< 1%':fmt(val*100)+'%';
  if(RATIO_COLS.has(col))return fmt(val*100)+'%';
  if(col==='fdr_q_value'||col==='fdr_adjusted_p')return val<0.0001?'< 0,0001':new Intl.NumberFormat('vi-VN',{maximumFractionDigits:4}).format(val);
  if(ROUND_INT_COLS.has(col)&&Math.abs(val)>=10000)return fmt(Math.round(val));
  return fmt(val);
 }
 const text=String(val);
 if(Object.prototype.hasOwnProperty.call(ENUM_LABELS,text))return ENUM_LABELS[text];
 if(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(text)){
  const dt=new Date(text);
  if(!Number.isNaN(dt.getTime()))return new Intl.DateTimeFormat('vi-VN',{day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit',timeZone:'Asia/Ho_Chi_Minh'}).format(dt).replace(',','');
 }
 if((col==='month'||col==='period')&&/^\d{4}-\d{2}(-01)?$/.test(text)){
  const [y,m]=text.slice(0,7).split('-');
  return `Tháng ${m}/${y}`;
 }
 if(col==='period'&&/^(\d{4})-Q([1-4])$/.test(text)){
  const [,y,q]=text.match(/^(\d{4})-Q([1-4])$/);
  return `Quý ${q}/${y}`;
 }
 if(col!=='id'&&/^\d{4}-\d{2}-\d{2}$/.test(text)){const [y,m,d]=text.split('-');return `${d}/${m}/${y}`;}
 return text;
}
function tableBody(rows,cols){if(!rows.length)return '<div class="empty">Chưa có dữ liệu phù hợp tại mốc này.</div>';return '<table><thead><tr>'+cols.map(c=>`<th>${esc(labels[c]||c)}</th>`).join('')+'</tr></thead><tbody>'+rows.map(r=>'<tr>'+cols.map(c=>{const v=r[c];const isNum=typeof v==='number';const isPctStr=typeof v==='string'&&(/^[+-]?[\d.,]+%$/.test(v)||/^<\s*1%$/.test(v));const cls=isNum?(c==='ccc_days'&&v<0?'num positive':c==='net_working_capital'&&v<0?'num':v<0?'num negative':'num'):isPctStr?(v.startsWith('-')?'num negative':'num'):'';return `<td class="${cls}">${esc(formatCell(c,v))}</td>`;}).join('')+'</tr>').join('')+'</tbody></table>'}
window.goTablePage=(id,page)=>{const t=window.tableRows?.[id];if(!t)return;t.page=Number(page)||1;renderTablePage(id);};
window.setTablePageSize=(id,size)=>{const t=window.tableRows?.[id];if(!t)return;t.pageSize=Math.max(10,Number(size)||25);t.page=1;renderTablePage(id);};
window.showMoreTable=id=>{const t=window.tableRows?.[id];if(!t)return;t.pageSize=Math.min(t.filtered.length||25,t.pageSize+25);renderTablePage(id);};
window.filterTable=(id,q)=>{const t=window.tableRows?.[id];if(!t)return;const ql=q.toLocaleLowerCase('vi');const matched=t.rows.filter(r=>Object.entries(r).some(([c,v])=>String(v??'').toLocaleLowerCase('vi').includes(ql)||String(formatCell(c,v)).toLocaleLowerCase('vi').includes(ql)));t.filtered=matched;t.page=1;renderTablePage(id);};
window.downloadTable=id=>{const t=window.tableRows[id];if(!t)return;const rows=t.filtered||t.rows,cols=t.cols,headers=cols.map(c=>labels[c]||c);const cell=x=>'"'+String(x??'').replace(/^[=+@-]/,"'$&").replaceAll('"','""')+'"';const csv='\ufeff'+[headers,...rows.map(r=>cols.map(c=>r[c]))].map(r=>r.map(cell).join(',')).join('\r\n');const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([csv],{type:'text/csv;charset=utf-8'}));a.download=`bao-cao-${active}-${id}.csv`;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)};
function formatChartDate(value,axisKey){
 const text=String(value??'');
 if(axisKey==='month'&&/^\d{4}-\d{2}(-\d{2})?$/.test(text)){const [y,m]=text.slice(0,7).split('-');return `Tháng ${m}/${y}`;}
 if(axisKey==='period'&&/^(\d{4})-Q([1-4])$/.test(text)){const [,y,q]=text.match(/^(\d{4})-Q([1-4])$/);return `Q${q}/${y}`;}
 if(/^\d{4}-\d{2}-\d{2}/.test(text)){const [y,m,d]=text.slice(0,10).split('-');return `${d}/${m}/${y}`;}
 if(/^\d{4}-\d{2}$/.test(text)){const [y,m]=text.split('-');return `Tháng ${m}/${y}`;}
 if(/^\d{4}$/.test(text))return `Năm ${text}`;
 return text;
}
window.chartPrefs=window.chartPrefs||{};
function getChartPref(key,defaults={}){return {...defaults,...(window.chartPrefs[key]||{})};}
window.setChartPref=(key,prop,val)=>{window.chartPrefs[key]={...(window.chartPrefs[key]||{}),[prop]:val};updateView();};
function chartControlsHtml(key,pref,cfg={}){
 if(!key)return '';
 const modeLabels={line:'Đường',bar:'Cột',area:'Vùng',donut:'Tròn (Donut)'};
 const groups=[];
 if(Array.isArray(cfg.modes)&&cfg.modes.length>1){
  const normModes=cfg.modes.map(m=>Array.isArray(m)?m:[String(m),modeLabels[m]||String(m)]);
  groups.push('<div class="chart-ctrl-group" role="group" aria-label="Dạng biểu đồ">'+normModes.map(([val,lbl])=>`<button type="button" class="chart-ctrl-btn ${pref.mode===val?'active':''}" aria-pressed="${pref.mode===val}" onclick="setChartPref('${esc(key)}','mode','${esc(val)}')">${esc(lbl)}</button>`).join('')+'</div>');
 }
 if(cfg.windows){
  const winList=Array.isArray(cfg.windowOptions)&&cfg.windowOptions.length?cfg.windowOptions:[['6','6T'],['12','12T'],['24','24T'],['all','Toàn bộ']];
  groups.push('<div class="chart-ctrl-group" role="group" aria-label="Khung thời gian">'+winList.map(([val,lbl])=>`<button type="button" class="chart-ctrl-btn ${pref.window===val?'active':''}" aria-pressed="${pref.window===val}" onclick="setChartPref('${esc(key)}','window','${val}')">${esc(lbl)}</button>`).join('')+'</div>');
 }
 if(cfg.bands){
  groups.push('<div class="chart-ctrl-group" role="group" aria-label="Loại dải dự báo">'+[['symmetric','Dải đối xứng'],['asymmetric','Dải bất đối xứng']].map(([val,lbl])=>`<button type="button" class="chart-ctrl-btn ${pref.band===val?'active':''}" aria-pressed="${pref.band===val}" onclick="setChartPref('${esc(key)}','band','${val}')">${lbl}</button>`).join('')+'</div>');
 }
 if(cfg.limits){
  groups.push('<div class="chart-ctrl-group" role="group" aria-label="Số mục hiển thị">'+cfg.limits.map(([val,lbl])=>`<button type="button" class="chart-ctrl-btn ${Number(pref.limit)===Number(val)?'active':''}" aria-pressed="${Number(pref.limit)===Number(val)}" onclick="setChartPref('${esc(key)}','limit',${Number(val)})">${lbl}</button>`).join('')+'</div>');
 }
 if(cfg.toggleActual){
  const activeAct=pref.showActual!==false;
  groups.push(`<div class="chart-ctrl-group"><button type="button" class="chart-ctrl-btn ${activeAct?'active':''}" aria-pressed="${activeAct}" onclick="setChartPref('${esc(key)}','showActual',${!activeAct})">${activeAct?'Ẩn 14 ngày thực tế':'Hiện 14 ngày thực tế'}</button></div>`);
 }
 if(cfg.togglePartial){
  const showP=pref.showPartial!==false;
  groups.push(`<div class="chart-ctrl-group"><button type="button" class="chart-ctrl-btn ${showP?'active':''}" aria-pressed="${showP}" onclick="setChartPref('${esc(key)}','showPartial',${!showP})">${showP?'Ẩn kỳ đang chạy':'Hiện kỳ đang chạy'}</button></div>`);
 }
 return groups.length?`<div class="chart-controls">${groups.join('')}</div>`:'';
}
function niceTicks(rawMin,rawMax,targetCount=5,integerOnly=false){
 const rMin=Math.min(0,rawMin),rMax=Math.max(0,rawMax);
 const span=(rMax-rMin)||1;
 const rough=span/Math.max(2,targetCount-1);
 const mag=10**Math.floor(Math.log10(rough));
 const norm=rough/mag;
 const mult=norm<=1?1:norm<=2?2:norm<=2.5?2.5:norm<=5?5:10;
 let step=mult*mag;
 if(integerOnly&&step<1)step=1;
 if(integerOnly)step=Math.ceil(step);
 const min=rMin<0?Math.floor(rMin/step)*step:0;
 const max=rMax>0?Math.ceil(rMax/step)*step:step;
 const ticks=[];
 for(let v=min;v<=max+step*1e-6;v+=step){ticks.push(Number(v.toFixed(6)));}
 if(ticks.length<2)ticks.push(min+step);
 return {min,max,ticks};
}
function autoMoneyScale(values,scale,unit){
 const isMillion=scale===1e6&&(unit==='tr'||unit==='triệu VND'||unit==='triệu');
 const maxAbs=values.reduce((m,v)=>Math.max(m,Math.abs(Number(v||0))),0);
 if(isMillion&&maxAbs>=1e10)return {scale:1e9,unit:'tỷ VND',shortUnit:'tỷ'};
 if(isMillion)return {scale:1e6,unit:'triệu VND',shortUnit:'triệu'};
 return {scale,unit,shortUnit:unit};
}
function chart(title,rows,x,keys,names,scale=1e6,unit="tr",opts={}){
 if(!rows.length)return '';
 const key=opts.key||('c_'+title);
 const pref=getChartPref(key,{mode:opts.defaultMode||'line',window:opts.defaultWindow||'all',showPartial:true});
 const mode=pref.mode||'line';
 let chronological=[...rows].sort((a,b)=>String(a[x]??'').localeCompare(String(b[x]??''),'vi'));
 const lastMonth=String(chronological.at(-1)?.[x]||'').slice(0,7);
 const ckptMonth=D?.as_of?String(D.as_of).slice(0,7):'';
 const ckptDay=D?.as_of?String(D.as_of).slice(0,10):'';
 const ckptMonthEnd=ckptDay?new Date(Date.UTC(Number(ckptDay.slice(0,4)),Number(ckptDay.slice(5,7)),0)).toISOString().slice(0,10):'';
 const autoPartial=Boolean(x==='month'&&ckptMonth&&lastMonth===ckptMonth&&ckptDay<ckptMonthEnd&&chronological.length>2);
 const hasPartial=Boolean(opts.partialLast||autoPartial);
 if(hasPartial&&pref.showPartial===false&&chronological.length>2){chronological=chronological.slice(0,-1);}
 const partialActive=hasPartial&&pref.showPartial!==false;
 if(opts.allowWindow&&pref.window!=='all'){
  const nWin=Number(pref.window)||0;
  if(nWin>0&&chronological.length>nWin)chronological=chronological.slice(-nWin);
 }
 const colors=['#327958','#c79b4f','#4d78a6','#b85c45'];
 const rawVals=chronological.flatMap(r=>keys.map(k=>Number(r[k]||0)));
 const sc=autoMoneyScale(rawVals,scale,unit);
 const rawMin=Math.min(0,...rawVals),rawMax=Math.max(1,...rawVals);
 const nt=niceTicks(rawMin/sc.scale,rawMax/sc.scale,5,Boolean(opts.integerOnly));
 const min=nt.min*sc.scale,max=nt.max*sc.scale;
 const w=780,h=264,left=76,right=14,top=20,bottom=48;
 const px=i=>chronological.length===1?(left+w-right)/2:left+i*(w-left-right)/(chronological.length-1);
 const py=v=>top+(max-v)/(max-min||1)*(h-top-bottom);
 const grid=nt.ticks.map(tv=>{const v=tv*sc.scale,isZero=Math.abs(tv)<1e-9;return `<line x1="${left}" y1="${py(v)}" x2="${w-right}" y2="${py(v)}" stroke="${isZero?'#8fa594':'#dfe7dc'}" stroke-width="${isZero?'1.35':'1'}" stroke-dasharray="${isZero?'':'3 5'}"/><text x="${left-10}" y="${py(v)+4}" text-anchor="end" class="chart-axis">${esc(fmt(tv))}</text>`;}).join('');
 const labelCount=chronological.length<=10?chronological.length:chronological.length<=31?8:6;
 const labelIndexes=new Set(Array.from({length:labelCount},(_,i)=>Math.round(i*(chronological.length-1)/Math.max(1,labelCount-1))));
 const xLabels=[...labelIndexes].sort((a,b)=>a-b).map(i=>`<text x="${px(i)}" y="${h-18}" text-anchor="${chronological.length>1&&i===0?'start':chronological.length>1&&i===chronological.length-1?'end':'middle'}" class="chart-axis">${esc(formatChartDate(chronological[i]?.[x],x))}</text>`).join('');
 const latest=chronological.at(-1)||{};
 const firstLabel=formatChartDate(chronological[0]?.[x],x),lastLabel=formatChartDate(latest[x],x);
 const badgeText=opts.timeBadge||(chronological.length===1?`Kỳ: ${firstLabel}`:`Kỳ: ${firstLabel} → ${lastLabel}`);
 const badgesHtml=`<div class="chart-meta"><span class="chart-badge">${esc(badgeText)}</span>${partialActive?'<span class="chart-badge chart-badge-warn">Gồm kỳ đang chạy (chưa đủ ngày)</span>':''}${opts.isStale?'<span class="chart-badge chart-badge-warn">LƯU TRỮ · QUÁ MỐC</span>':''}</div>`;
 let summaryHtml='';
 if(typeof opts.summaryFn==='function'){
  summaryHtml=opts.summaryFn(chronological,sc,sc.unit);
 }else{
  const completeEndIdx=partialActive&&chronological.length>=3?chronological.length-2:chronological.length-1;
  const completeLast=chronological[completeEndIdx]||{};
  const peakIndex=chronological.reduce((best,row,i)=>Number(row[keys[0]]||0)>Number(chronological[best][keys[0]]||0)?i:best,0);
  const peak=chronological[peakIndex];
  let change=null,deltaTitle=partialActive?'Đầu–cuối kỳ đủ':'Đầu–cuối';
  if(opts.smoothDelta&&completeEndIdx>=59){
   const headAvg=chronological.slice(0,30).reduce((s,r)=>s+Number(r[keys[0]]||0),0)/30;
   const tailAvg=chronological.slice(completeEndIdx-29,completeEndIdx+1).reduce((s,r)=>s+Number(r[keys[0]]||0),0)/30;
   change=headAvg!==0?((tailAvg-headAvg)/Math.abs(headAvg))*100:null;
   deltaTitle='TB 30N cuối/đầu';
  }else{
   const first=Number(chronological[0]?.[keys[0]]||0),lastCompleteVal=Number(completeLast[keys[0]]||0);
   change=completeEndIdx>=1&&first!==0?((lastCompleteVal-first)/Math.abs(first))*100:null;
  }
  const changeDisplay=completeEndIdx<1?'Chưa đủ kỳ':change===null?'Không xác định':`${change>=0?'+':''}${fmt(change)}%`;
  const changeClass=change!==null&&change<0?'negative':'';
  const periodLabel=chronological.length===1?'Kỳ duy nhất':'Kỳ gần nhất';
  summaryHtml=`<span>${periodLabel}: <b>${esc(lastLabel)}</b></span><span>Đỉnh ${esc(names[0])}: <b>${esc(fmt(Number(peak[keys[0]]||0)/sc.scale))} ${esc(sc.unit)}</b></span><span>${deltaTitle}: <b class="${changeClass}">${esc(changeDisplay)}</b></span>`;
 }
 const periodLabels=chronological.length===1?keys.map((keyN,index)=>{const value=Number(chronological[0][keyN]||0),y=py(value);const labelY=Math.max(top+12,Math.min(h-bottom-4,y+(y<top+22?18:-7)+index*13));return `<text x="${px(0)+10}" y="${labelY}" fill="${colors[index]}" font-size="11" font-weight="600">${esc(names[index])}: ${esc(fmt(value/sc.scale))} ${esc(sc.shortUnit)}</text>`;}).join(''):'';
 let seriesSvg='';
 if(mode==='bar'&&chronological.length<=95){
  const slotW=(w-left-right)/Math.max(1,chronological.length);
  const barW=Math.max(2,Math.min(18,slotW*0.72/keys.length));
  const yZero=py(0);
  seriesSvg=chronological.map((r,i)=>keys.map((k,j)=>{
   const val=Number(r[k]||0),yv=py(val),bx=left+i*slotW+(slotW-barW*keys.length)/2+j*barW;
   const by=Math.min(yZero,yv),bh=Math.max(1.5,Math.abs(yZero-yv));
   const isPartialBar=partialActive&&i===chronological.length-1;
   return `<rect x="${bx}" y="${by}" width="${barW}" height="${bh}" rx="2" fill="${colors[j]}" fill-opacity="${isPartialBar?'0.48':'0.88'}" stroke="${isPartialBar?colors[j]:'none'}" stroke-dasharray="${isPartialBar?'2 2':''}"/>`;
  }).join('')).join('');
 }else{
  const isArea=mode==='area';
  seriesSvg=keys.map((k,j)=>{
   const endSolid=partialActive&&chronological.length>=2?chronological.length-1:chronological.length;
   const solidPts=chronological.slice(0,endSolid).map((r,i)=>`${px(i)},${py(Number(r[k]||0))}`).join(' ');
   const allPts=chronological.map((r,i)=>`${px(i)},${py(Number(r[k]||0))}`).join(' ');
   const area=(isArea||(j===0&&mode==='line'))&&chronological.length>1?`<polygon points="${px(0)},${py(0)} ${allPts} ${px(chronological.length-1)},${py(0)}" fill="${colors[j]}" fill-opacity="${isArea?'0.15':'0.09'}"/>`:'';
   const solidLine=endSolid>=2?`<polyline class="chart-line" fill="none" stroke="${colors[j]}" stroke-width="${j===0?3:2.2}" stroke-linecap="round" stroke-linejoin="round" points="${solidPts}" stroke-dasharray="${j===0?'':'6 5'}"/>`:'';
   const tailLine=partialActive&&chronological.length>=2?`<polyline fill="none" stroke="${colors[j]}" stroke-width="2.2" stroke-dasharray="4 4" points="${px(chronological.length-2)},${py(Number(chronological[chronological.length-2][k]||0))} ${px(chronological.length-1)},${py(Number(latest[k]||0))}"/>`:'';
   const circles=chronological.length<=90
    ?chronological.map((r,i)=>{
      const isPartPt=partialActive&&i===chronological.length-1;
      return `<circle class="chart-point" cx="${px(i)}" cy="${py(Number(r[k]||0))}" r="${isPartPt?4.5:(chronological.length>45?2.2:3.5)}" fill="${isPartPt?'#fff8e7':'#fff'}" stroke="${isPartPt?'#b87318':colors[j]}" stroke-width="2"/>`;
     }).join('')
    :(partialActive?`<circle class="chart-point" cx="${px(chronological.length-1)}" cy="${py(Number(latest[k]||0))}" r="4.5" fill="#fff8e7" stroke="#b87318" stroke-width="2"/>`:'');
   return `${area}${solidLine}${tailLine}${circles}`;
  }).join('');
 }
 const hoverIdx=[];
 if(chronological.length<=180){
  for(let i=0;i<chronological.length;i++)hoverIdx.push(i);
 }else{
  const step=Math.ceil(chronological.length/150);
  for(let i=0;i<chronological.length;i+=step)hoverIdx.push(i);
  if(hoverIdx.at(-1)!==chronological.length-1)hoverIdx.push(chronological.length-1);
 }
 const hitboxes=hoverIdx.map((i,pos)=>{
  const r=chronological[i];
  const isPart=partialActive&&i===chronological.length-1;
  const tooltip=`<strong>${esc(formatChartDate(r[x],x))}${isPart?' (đang chạy)':''}</strong>`+keys.map((k,j)=>`<div><i style="background:${colors[j]}"></i>${esc(names[j])}: <b>${esc(fmt(Number(r[k]||0)/sc.scale))} ${esc(sc.shortUnit)}</b></div>`).join('');
  const xCur=px(i);
  const xPrev=pos===0?left:(px(hoverIdx[pos-1])+xCur)/2;
  const xNext=pos===hoverIdx.length-1?(w-right):(xCur+px(hoverIdx[pos+1]))/2;
  const start=mode==='bar'?left+i*((w-left-right)/chronological.length):xPrev;
  const width=mode==='bar'?((w-left-right)/chronological.length):Math.max(2,xNext-xPrev);
  return `<rect class="chart-hitbox" data-index="${i}" data-tooltip="${esc(tooltip)}" x="${start}" y="${top}" width="${width}" height="${h-top-bottom}" fill="transparent"/>`;
 }).join('');
 const crosshairs=hoverIdx.map(i=>{const r=chronological[i];return `<g class="chart-crosshair" data-index="${i}" visibility="hidden"><line x1="${px(i)}" y1="${top}" x2="${px(i)}" y2="${h-bottom}" stroke="#607567" stroke-width="1" stroke-dasharray="4 4"/>${keys.map((k,j)=>`<circle cx="${px(i)}" cy="${py(Number(r[k]||0))}" r="5" fill="#fff" stroke="${colors[j]}" stroke-width="2"/>`).join('')}</g>`;}).join('');
 const ctrlHtml=chartControlsHtml(key,pref,{modes:opts.modes||(chronological.length<=95?[['line','Đường'],['bar','Cột'],['area','Vùng']]:[['line','Đường'],['area','Vùng']]),windows:opts.allowWindow,windowOptions:opts.windowOptions,togglePartial:hasPartial});
 return `<div class="panel chart-panel"><div class="chart-heading"><div><h2>${esc(title)}</h2>${badgesHtml}</div><div class="chart-summary">${summaryHtml}</div></div>${ctrlHtml}<div class="chart-wrap"><svg class="chart interactive-chart" viewBox="0 0 ${w} ${h}" role="img" aria-label="${esc(title)}"><text x="${left}" y="11" class="chart-unit">Đơn vị: ${esc(sc.unit)}</text>${grid}${xLabels}${seriesSvg}${periodLabels}${crosshairs}${hitboxes}</svg><div class="chart-tooltip" role="tooltip"></div></div><div class="legend">${names.map((n,i)=>`<span style="--color:${colors[i]}">${esc(n)}</span>`).join('')}</div>${opts.note?`<p class="note">${esc(opts.note)}</p>`:''}</div>`;
}
function forecastBandChart(title,forecastRows,historyRows,opts={}){
 if(!forecastRows||!forecastRows.length)return '';
 const key=opts.key||('fc_'+title);
 const yField=opts.yField||'forecast';
 const pref=getChartPref(key,{band:'symmetric',showActual:Boolean(historyRows&&historyRows.length)});
 const hasAsym=forecastRows.some(r=>r.asymmetric_low!=null&&r.asymmetric_high!=null);
 const useAsym=hasAsym&&pref.band==='asymmetric';
 const loKey=useAsym?'asymmetric_low':'low',hiKey=useAsym?'asymmetric_high':'high';
 const actuals=(pref.showActual&&historyRows&&historyRows.length)?historyRows.slice(-14):[];
 const combined=[
  ...actuals.map(r=>({day:String(r.day).slice(0,10),kind:'actual',actual:Number(r.net_sales||0)})),
  ...forecastRows.map(r=>({day:String(r.day).slice(0,10),kind:'forecast',val:Number(r[yField]||0),lo:r[loKey]!=null?Number(r[loKey]):null,hi:r[hiKey]!=null?Number(r[hiKey]):null})),
 ];
 const scale=opts.scale??1e6,unit=opts.unit||'triệu VND';
 const rawVals=combined.flatMap(r=>[r.actual,r.val,r.lo,r.hi].filter(v=>v!=null&&Number.isFinite(v)));
 const sc=autoMoneyScale(rawVals,scale,unit);
 const nt=niceTicks(0,Math.max(1,...rawVals)/sc.scale,5,Boolean(opts.integerOnly));
 const min=nt.min*sc.scale,max=nt.max*sc.scale;
 const w=780,h=268,left=76,right=14,top=22,bottom=48;
 const px=i=>combined.length===1?(left+w-right)/2:left+i*(w-left-right)/(combined.length-1);
 const py=v=>top+(max-v)/(max-min||1)*(h-top-bottom);
 const grid=nt.ticks.map(tv=>{const v=tv*sc.scale;return `<line x1="${left}" y1="${py(v)}" x2="${w-right}" y2="${py(v)}" stroke="#dfe7dc" stroke-dasharray="3 5"/><text x="${left-10}" y="${py(v)+4}" text-anchor="end" class="chart-axis">${esc(fmt(tv))}</text>`;}).join('');
 const labelIndexes=new Set(Array.from({length:7},(_,i)=>Math.round(i*(combined.length-1)/6)));
 const xLabels=[...labelIndexes].sort((a,b)=>a-b).map(i=>`<text x="${px(i)}" y="${h-18}" text-anchor="${i===0?'start':i===combined.length-1?'end':'middle'}" class="chart-axis">${esc(formatChartDate(combined[i]?.day,'day'))}</text>`).join('');
 const fcStart=actuals.length;
 const fcPts=combined.slice(fcStart).map((r,idx)=>[px(fcStart+idx),r]);
 const ribbonPts=fcPts.filter(([,r])=>r.lo!=null&&r.hi!=null);
 const bandFill=useAsym?'#c79b4f':'#21735a';
 const ribbon=ribbonPts.length>=2?`<polygon points="${ribbonPts.map(([xPos,r])=>`${xPos},${py(r.hi)}`).join(' ')} ${[...ribbonPts].reverse().map(([xPos,r])=>`${xPos},${py(r.lo)}`).join(' ')}" fill="${bandFill}" fill-opacity="0.16" stroke="${bandFill}" stroke-opacity="0.35" stroke-width="1"/>`:'';
 const actualLine=actuals.length>=2?`<polyline class="chart-line" fill="none" stroke="#536b78" stroke-width="2.4" points="${actuals.map((_,i)=>`${px(i)},${py(combined[i].actual)}`).join(' ')}"/>`:'';
 const connector=(actuals.length>=1&&fcPts.length>=1)?`<line x1="${px(fcStart-1)}" y1="${py(combined[fcStart-1].actual)}" x2="${px(fcStart)}" y2="${py(combined[fcStart].val)}" stroke="#21735a" stroke-width="2" stroke-dasharray="4 4"/>`:'';
 const fcLine=fcPts.length>=2?`<polyline class="chart-line" fill="none" stroke="#21735a" stroke-width="3" stroke-linecap="round" points="${fcPts.map(([xPos,r])=>`${xPos},${py(r.val)}`).join(' ')}"/>`:'';
 const divider=actuals.length>0?`<line x1="${px(fcStart-0.5)}" y1="${top}" x2="${px(fcStart-0.5)}" y2="${h-bottom}" stroke="#8a7445" stroke-width="1.3" stroke-dasharray="4 3"/><text x="${px(fcStart-0.5)+5}" y="${top+11}" class="chart-axis" fill="#6b4608">Bắt đầu dự báo</text>`:'';
 const fcVals=forecastRows.map(r=>Number(r[yField]||0));
 const totalFc=fcVals.reduce((s,v)=>s+v,0),peakFc=Math.max(...fcVals);
 const fStart=formatChartDate(forecastRows[0].day,'day'),fEnd=formatChartDate(forecastRows.at(-1).day,'day');
 const hitboxes=combined.map((r,i)=>{
  const tip=r.kind==='actual'
   ?`<strong>${esc(formatChartDate(r.day,'day'))} (Thực tế)</strong><div><i style="background:#536b78"></i>Thực tế: <b>${esc(fmt(r.actual/sc.scale))} ${esc(sc.shortUnit)}</b></div>`
   :`<strong>${esc(formatChartDate(r.day,'day'))} (Dự báo)</strong><div><i style="background:#21735a"></i>Ước lượng: <b>${esc(fmt(r.val/sc.scale))} ${esc(sc.shortUnit)}</b></div>`+(r.lo!=null?`<div><i style="background:${bandFill}"></i>Dải 90%: <b>${esc(fmt(r.lo/sc.scale))}–${esc(fmt(r.hi/sc.scale))}</b></div>`:'');
  const slotW=(w-left-right)/Math.max(1,combined.length-1);
  return `<rect class="chart-hitbox" data-index="${i}" data-tooltip="${esc(tip)}" x="${i===0?left:px(i)-slotW/2}" y="${top}" width="${slotW}" height="${h-top-bottom}" fill="transparent"/>`;
 }).join('');
 const crosshairs=combined.map((r,i)=>`<g class="chart-crosshair" data-index="${i}" visibility="hidden"><line x1="${px(i)}" y1="${top}" x2="${px(i)}" y2="${h-bottom}" stroke="#607567" stroke-width="1" stroke-dasharray="4 4"/><circle cx="${px(i)}" cy="${py(r.kind==='actual'?r.actual:r.val)}" r="5" fill="#fff" stroke="${r.kind==='actual'?'#536b78':'#21735a'}" stroke-width="2"/></g>`).join('');
 const ctrl=chartControlsHtml(key,pref,{bands:hasAsym,toggleActual:Boolean(historyRows&&historyRows.length)});
 const badge=opts.timeBadge||`Chân trời dự báo: ${fStart} → ${fEnd} (${forecastRows.length} ngày)`;
 const isDiscreteUnit=(sc.scale===1&&(sc.unit==='đơn vị'||sc.unit==='đơn'));
 const dispTotal=isDiscreteUnit?Math.round(totalFc):(totalFc/sc.scale);
 const dispPeak=isDiscreteUnit?Math.round(peakFc):(peakFc/sc.scale);
 const summary=`<span>Tổng ${forecastRows.length} ngày: <b>${esc(fmt(dispTotal))} ${esc(sc.unit)}</b></span><span>Đỉnh ngày: <b>${esc(fmt(dispPeak))} ${esc(sc.unit)}</b></span>`;
 return `<div class="panel chart-panel"><div class="chart-heading"><div><h2>${esc(title)}</h2><div class="chart-meta"><span class="chart-badge">${esc(badge)}</span>${opts.isStale?'<span class="chart-badge chart-badge-warn">LƯU TRỮ · QUÁ MỐC</span>':''}</div></div><div class="chart-summary">${summary}</div></div>${ctrl}<div class="chart-wrap"><svg class="chart interactive-chart" viewBox="0 0 ${w} ${h}" role="img" aria-label="${esc(title)}"><text x="${left}" y="11" class="chart-unit">Đơn vị: ${esc(sc.unit)}</text>${grid}${xLabels}${ribbon}${actualLine}${connector}${fcLine}${divider}${crosshairs}${hitboxes}</svg><div class="chart-tooltip" role="tooltip"></div></div><div class="legend">${actuals.length?'<span style="--color:#536b78">Thực tế 14 ngày gần nhất</span>':''}<span style="--color:#21735a">Ước lượng dự báo</span><span style="--color:${bandFill}">${useAsym?'Dải 90% bất đối xứng':'Dải 90% đối xứng (Conformal)'}</span></div></div>`;
}
function donutChart(title,rows,labelKey,valueKey,opts={}){
 const key=opts.key||('dn_'+title);
 const pref=getChartPref(key,{mode:opts.defaultMode||'donut'});
 if(pref.mode==='bar'){
  return rankedBarChart(title,rows,labelKey,valueKey,{...opts,key,defaultMode:'bar',modes:[['donut','Tròn (Donut)'],['bar','Cột ngang']]});
 }
 const clean=rows.filter(r=>Number(r?.[valueKey]||0)>0);
 if(!clean.length)return `<div class="panel empty">${esc(title)} · Chưa có dữ liệu.</div>`;
 const palette=['#21735a','#c79b4f','#4d78a6','#b85c45','#6d9b7f','#8d6e63'];
 const total=clean.reduce((s,r)=>s+Number(r[valueKey]||0),0);
 const sc=autoMoneyScale(clean.map(r=>Number(r[valueKey]||0)),opts.scale??1e6,opts.unit||'triệu VND');
 const cx=110,cy=110,R=88,rIn=54;
 let angle=-Math.PI/2;
 const slices=clean.map((r,idx)=>{
  const val=Number(r[valueKey]||0),pct=total>0?val/total:0;
  const sweep=pct>=0.9999?Math.PI*1.9999:pct*Math.PI*2;
  const a1=angle,a2=angle+sweep;angle=a2;
  const x1=cx+R*Math.cos(a1),y1=cy+R*Math.sin(a1),x2=cx+R*Math.cos(a2),y2=cy+R*Math.sin(a2);
  const xi1=cx+rIn*Math.cos(a2),yi1=cy+rIn*Math.sin(a2),xi2=cx+rIn*Math.cos(a1),yi2=cy+rIn*Math.sin(a1);
  const large=sweep>Math.PI?1:0;
  const fill=typeof opts.colorFn==='function'?opts.colorFn(r,idx):palette[idx%palette.length];
  const d=`M ${x1} ${y1} A ${R} ${R} 0 ${large} 1 ${x2} ${y2} L ${xi1} ${yi1} A ${rIn} ${rIn} 0 ${large} 0 ${xi2} ${yi2} Z`;
  const tip=`<strong>${esc(r[labelKey])}</strong><div><i style="background:${esc(fill)}"></i>Giá trị: <b>${esc(fmt(val/sc.scale))} ${esc(sc.shortUnit)}</b></div><div><i style="background:${esc(fill)}"></i>Tỷ trọng: <b>${esc(fmt(pct*100))}%</b></div>`;
  return {d,fill,tip,label:r[labelKey],val,pct};
 });
 const svgPaths=slices.map((s,i)=>`<path class="chart-hitbox" data-index="${i}" data-tooltip="${esc(s.tip)}" d="${s.d}" fill="${esc(s.fill)}" stroke="#fff" stroke-width="2"/>`).join('');
 const legendRows=slices.map(s=>`<div class="donut-row"><span class="donut-row-label"><span class="donut-swatch" style="background:${esc(s.fill)}"></span>${esc(s.label)}</span><span class="donut-row-val"><b>${esc(fmt(s.val/sc.scale))}</b> ${esc(sc.shortUnit)} <small>(${esc(fmt(s.pct*100))}%)</small></span></div>`).join('');
 const ctrl=chartControlsHtml(key,pref,{modes:[['donut','Tròn (Donut)'],['bar','Cột ngang']]});
 const badge=opts.timeBadge||'Phân bổ cơ cấu';
 return `<div class="panel chart-panel"><div class="chart-heading"><div><h2>${esc(title)}</h2><div class="chart-meta"><span class="chart-badge">${esc(badge)}</span></div></div><div class="chart-summary"><span>Tổng: <b>${esc(fmt(total/sc.scale))} ${esc(sc.unit)}</b></span></div></div>${ctrl}<div class="donut-layout"><div class="chart-wrap"><svg class="donut-svg" viewBox="0 0 220 220" role="img" aria-label="${esc(title)}">${svgPaths}<text x="110" y="106" text-anchor="middle" font-size="13" font-weight="700" fill="#203831">${esc(fmt(total/sc.scale))}</text><text x="110" y="123" text-anchor="middle" font-size="10" fill="#4c5e56">${esc(sc.shortUnit)}</text></svg><div class="chart-tooltip" role="tooltip"></div></div><div class="donut-legend">${legendRows}</div></div>${opts.note?`<p class="note">${esc(opts.note)}</p>`:''}</div>`;
}
function stackedSupplierDebtChart(title,suppliers,opts={}){
 const key=opts.key||'sup_debt';
 const pref=getChartPref(key,{limit:10});
 const rows=[...suppliers].sort((a,b)=>Number(b.outstanding||0)-Number(a.outstanding||0)).slice(0,Number(pref.limit)||10);
 if(!rows.length)return `<div class="panel empty">${esc(title)} · Chưa có dữ liệu.</div>`;
 const vals=rows.map(r=>Number(r.outstanding||0));
 const sc=autoMoneyScale(vals,1e6,'triệu VND');
 const nt=niceTicks(0,Math.max(1,...vals)/sc.scale,5,false);
 const width=840,left=232,right=92,top=22,rowHeight=31,bottom=30,height=top+rows.length*rowHeight+bottom;
 const maxV=nt.max*sc.scale,x=v=>left+(v/(maxV||1))*(width-left-right);
 const totalDebt=suppliers.reduce((s,r)=>s+Number(r.outstanding||0),0);
 const grid=nt.ticks.map(tv=>`<line x1="${x(tv*sc.scale)}" y1="${top-6}" x2="${x(tv*sc.scale)}" y2="${height-bottom}" stroke="#dfe7dc" stroke-dasharray="3 5"/><text x="${x(tv*sc.scale)}" y="${height-8}" text-anchor="middle" class="chart-axis">${esc(fmt(tv))}</text>`).join('');
 const bars=rows.map((r,idx)=>{
  const tot=Math.max(0,Number(r.outstanding||0)),ovd=Math.max(0,Math.min(tot,Number(r.overdue||0))),inTerm=tot-ovd;
  const y=top+idx*rowHeight,wIn=x(inTerm)-left,wOvd=x(tot)-x(inTerm);
  const full=String(r.name||'—'),short=full.length>34?full.slice(0,33)+'…':full;
  const pct=totalDebt>0?` (${fmt(tot/totalDebt*100)}%)`:'';
  const tip=`<strong>${esc(full)}</strong><div><i style="background:#21735a"></i>Trong hạn: <b>${esc(fmt(inTerm/sc.scale))} ${esc(sc.shortUnit)}</b></div><div><i style="background:#b85c45"></i>Quá hạn: <b>${esc(fmt(ovd/sc.scale))} ${esc(sc.shortUnit)}</b></div><small>Hạn trả: ${r.terms_days} ngày · Chiếm ${esc(fmt(totalDebt>0?tot/totalDebt*100:0))}% tổng công nợ</small>`;
  return `<text x="${left-10}" y="${y+4}" text-anchor="end" class="chart-axis">${esc(short)}</text><rect x="${left}" y="${y-8}" width="${Math.max(0,wIn)}" height="16" rx="3" fill="#21735a"/><rect x="${x(inTerm)}" y="${y-8}" width="${Math.max(0,wOvd)}" height="16" rx="3" fill="#b85c45"/><text x="${Math.min(width-right+4,x(tot)+7)}" y="${y+4}" text-anchor="start" class="chart-axis">${esc(fmt(tot/sc.scale))}${esc(pct)}</text><rect class="chart-hitbox" data-index="${idx}" data-tooltip="${esc(tip)}" x="${left}" y="${y-12}" width="${width-left-right}" height="24" fill="transparent"/>`;
 }).join('');
 const ctrl=suppliers.length>5?chartControlsHtml(key,pref,{limits:[[5,'Top 5'],[10,'Top 10'],[99,'Tất cả']]}):'';
 const badge=opts.timeBadge||`Ảnh chụp công nợ tại ${formatChartDate(D?.as_of?.slice(0,10),'day')}`;
 return `<div class="panel chart-panel"><div class="chart-heading"><div><h2>${esc(title)}</h2><div class="chart-meta"><span class="chart-badge">${esc(badge)}</span></div></div><div class="chart-summary"><span>Tổng công nợ: <b>${esc(compactMoney(totalDebt,'VND'))} VND</b></span></div></div>${ctrl}<div class="chart-wrap"><svg class="chart interactive-chart" viewBox="0 0 ${width} ${height}" role="img" aria-label="${esc(title)}"><text x="${left}" y="11" class="chart-unit">Đơn vị: ${esc(sc.unit)}</text>${grid}<line x1="${left}" y1="${top-6}" x2="${left}" y2="${height-bottom}" stroke="#8fa594"/>${bars}</svg><div class="chart-tooltip" role="tooltip"></div></div><div class="legend"><span style="--color:#21735a">Công nợ trong hạn</span><span style="--color:#b85c45">Công nợ quá hạn</span></div></div>`;
}
function rankedBarChart(title,rows,labelKey,valueKey,opts={}){
 const key=opts.key||('rk_'+title);
 const defaultLim=opts.limit||10;
 const pref=getChartPref(key,{mode:opts.defaultMode||'bar',limit:defaultLim});
 const {scale=1e6,unit='triệu VND',color='#327958',colorFn=null,entity='mục',sortDesc=true,note='',showShare=false,integerOnly=false,allowLimit=false,detailFn=null,modes=null}=opts;
 let ranked=rows.filter(row=>Number.isFinite(Number(row?.[valueKey])));
 if(sortDesc)ranked=[...ranked].sort((a,b)=>Number(b[valueKey])-Number(a[valueKey]));
 const activeLimit=allowLimit?Number(pref.limit||defaultLim):defaultLim;
 ranked=ranked.slice(0,activeLimit);
 if(!ranked.length)return `<div class="panel empty">${esc(title)} · Chưa có dữ liệu.</div>`;
 const rawVals=ranked.map(row=>Number(row[valueKey]));
 const sc=autoMoneyScale(rawVals,scale,unit);
 const totalAll=opts.totalValue??rows.reduce((s,r)=>s+Math.max(0,Number(r?.[valueKey]||0)),0);
 const rawMin=Math.min(0,...rawVals),rawMax=Math.max(0,...rawVals);
 const nt=niceTicks(rawMin/sc.scale,rawMax/sc.scale,5,integerOnly);
 const min=nt.min*sc.scale,max=nt.max*sc.scale;
 const width=840,left=232,right=92,top=22,rowHeight=31,bottom=30;
 const height=top+ranked.length*rowHeight+bottom;
 const x=value=>left+(value-min)/(max-min||1)*(width-left-right),zero=x(0);
 const grid=nt.ticks.map(tv=>{
  const xpos=x(tv*sc.scale),isZero=Math.abs(tv)<1e-9;
  return `<line x1="${xpos}" y1="${top-6}" x2="${xpos}" y2="${height-bottom}" stroke="${isZero?'#8fa594':'#dfe7dc'}" stroke-dasharray="${isZero?'':'3 5'}"/><text x="${xpos}" y="${height-8}" text-anchor="middle" class="chart-axis">${esc(fmt(tv))}</text>`;
 }).join('');
 const bars=ranked.map((row,index)=>{
  const value=Number(row[valueKey]),end=x(value),barX=Math.min(zero,end);
  const barWidth=Math.max(1.5,Math.abs(end-zero)),y=top+index*rowHeight;
  const fullName=String(row[labelKey]??'—'),shortName=fullName.length>34?fullName.slice(0,33)+'…':fullName;
  const sharePct=totalAll>0&&value>=0?(value/totalAll*100):null;
  const valStr=fmt(value/sc.scale)+(showShare&&sharePct!==null?` (${fmt(sharePct)}%)`:'');
  const labelX=value>=0?Math.min(width-right+4,end+7):Math.max(left-4,end-7);
  const anchor=value>=0?'start':'end';
  const fill=typeof colorFn==='function'?colorFn(row,index):color;
  const extra=typeof detailFn==='function'?detailFn(row):'';
  const tip=`<strong>${esc(fullName)}</strong><div><i style="background:${esc(fill)}"></i>Giá trị: <b>${esc(fmt(value/sc.scale))} ${esc(sc.shortUnit)}</b></div>`+(sharePct!==null?`<div><i style="background:${esc(fill)}"></i>Tỷ trọng: <b>${esc(fmt(sharePct))}%</b></div>`:'')+(extra?`<small>${esc(extra)}</small>`:'');
  return `<text x="${left-10}" y="${y+4}" text-anchor="end" class="chart-axis">${esc(shortName)}</text><rect x="${barX}" y="${y-8}" width="${barWidth}" height="16" rx="4" fill="${esc(fill)}"><title>${esc(fullName)} · ${esc(fmt(value/sc.scale))} ${esc(sc.unit)}</title></rect><text x="${labelX}" y="${y+4}" text-anchor="${anchor}" class="chart-axis">${esc(valStr)}</text><rect class="chart-hitbox" data-index="${index}" data-tooltip="${esc(tip)}" x="${left}" y="${y-12}" width="${width-left-right}" height="24" fill="transparent"/>`;
 }).join('');
 const footerNote=note||(sortDesc?`Sắp xếp giảm dần · Hiển thị ${ranked.length}/${rows.length} ${entity}.`:`Hiển thị ${ranked.length}/${rows.length} ${entity}.`);
 const badge=opts.timeBadge||`Dữ liệu đến ${formatChartDate(D?.as_of?.slice(0,10),'day')}`;
 const ctrl=chartControlsHtml(key,pref,{modes,limits:allowLimit&&rows.length>5?[[5,'Top 5'],[10,'Top 10'],[99,'Tất cả']]:null});
 return `<div class="panel chart-panel"><div class="chart-heading"><div><h2>${esc(title)}</h2><div class="chart-meta"><span class="chart-badge">${esc(badge)}</span></div></div><span class="chart-unit">Đơn vị: ${esc(sc.unit)}</span></div>${ctrl}<div class="chart-wrap"><svg class="chart interactive-chart" viewBox="0 0 ${width} ${height}" role="img" aria-label="${esc(title)}">${grid}<line x1="${zero}" y1="${top-6}" x2="${zero}" y2="${height-bottom}" stroke="#8fa594"/>${bars}</svg><div class="chart-tooltip" role="tooltip"></div></div><p class="note">${esc(footerNote)}</p></div>`;
}
function rankedRevenueChart(title,rows,category,entity,limit=10,opts={}){
 return rankedBarChart(title,rows,category,'net_sales',{scale:1e6,unit:'triệu VND',limit,entity,sortDesc:true,showShare:true,note:`Sắp xếp theo doanh thu thuần giảm dần · Hiển thị ${Math.min(limit,rows.length)}/${rows.length} ${entity}.`,...opts});
}
function monthlyCashflowSeries(rows){
 const months=new Map();
 for(const row of rows){
  const month=String(row.month).slice(0,10),activity=String(row.activity||'').toLowerCase();
  if(!['operating','investing','financing'].includes(activity))continue;
  const item=months.get(month)||{month,operating:0,investing:0,financing:0};
  item[activity]+=Number(row.amount||0);months.set(month,item);
 }
 return [...months.values()].sort((a,b)=>a.month.localeCompare(b.month));
}
function bindCharts(){
 document.querySelectorAll('.chart-panel').forEach(panel=>{
  const svg=panel.querySelector('svg'),tooltip=panel.querySelector('.chart-tooltip');
  if(!svg||!tooltip)return;
  const showTip=hit=>{
   const index=Number(hit.dataset.index);
   svg.querySelectorAll('.chart-crosshair').forEach(g=>g.setAttribute('visibility',g.dataset.index===String(index)?'visible':'hidden'));
   tooltip.innerHTML=hit.dataset.tooltip||'';
   tooltip.classList.add('visible');
   const rect=hit.getBoundingClientRect(),wrap=panel.querySelector('.chart-wrap').getBoundingClientRect();
   const tipW=tooltip.offsetWidth||195,half=tipW/2+8,center=rect.left-wrap.left+rect.width/2;
   const clamped=wrap.width<=tipW+16?(wrap.width/2):Math.max(half,Math.min(center,wrap.width-half));
   tooltip.style.left=`${clamped}px`;
  };
  const hideTip=()=>{
   svg.querySelectorAll('.chart-crosshair').forEach(g=>g.setAttribute('visibility','hidden'));
   tooltip.classList.remove('visible');
  };
  svg.querySelectorAll('.chart-hitbox').forEach(hit=>{
   hit.addEventListener('mouseenter',()=>showTip(hit));
   hit.addEventListener('mouseleave',hideTip);
   hit.addEventListener('touchstart',()=>showTip(hit),{passive:true});
   hit.addEventListener('click',()=>showTip(hit));
  });
 });
}
let execRole='ceo',execStore='',piiMasked=false;
let decisionLedgerCache={loaded:false,decisions:[],total_logged:0,approved_count:0,po_outflow_total:0,protected_value_total:0,approved_amount_total:0,toast:'',open:false};
let whatIf={demandPct:0,leadDelayDays:0,costPct:0,collectPct:100};
const ROLE_LABELS={ceo:'Chủ doanh nghiệp (Toàn quyền)',cfo:'Giám đốc Tài chính (CFO)',supply:'Quản lý Kho & Mua hàng',store_mgr:'Cửa hàng trưởng (Theo chi nhánh)'};
function maskPiiName(val,idVal){
 const s=String(val??'').trim();
 if(!s||s==='—'||s==='Khách lẻ')return s||'—';
 const parts=s.split(/\s+/);
 const masked=parts.length===1?(parts[0][0]+'***'):parts.map((w,i)=>i===0?w:(w[0]+'*'.repeat(Math.min(3,Math.max(2,w.length-1))))).join(' ');
 return idVal!=null&&idVal!==''?`${masked} (#${idVal})`:masked;
}
function maskPiiRows(rows,field='name'){
 if(!piiMasked||!Array.isArray(rows))return rows||[];
 return rows.map(r=>({...r,[field]:maskPiiName(r[field],r.id??r.customer_id)}));
}
window.togglePiiMask=()=>{piiMasked=!piiMasked;render();};
window.setExecRole=role=>{
 if(!ROLE_LABELS[role])return;
 const prev=execRole;
 execRole=role;
 if(role==='store_mgr'&&!execStore&&D?.stores?.length)execStore=D.stores[0].name;
 else if(role!=='store_mgr'&&prev==='store_mgr')execStore='';
 piiMasked=(role!=='ceo');
 render();
};
window.setExecStore=st=>{execStore=st||'';if(execRole==='store_mgr'&&!execStore&&D?.stores?.length)execStore=D.stores[0].name;render();};
window.setWhatIf=(k,v)=>{whatIf={...whatIf,[k]:Number(v)};updateView();};
window.resetWhatIf=()=>{whatIf={demandPct:0,leadDelayDays:0,costPct:0,collectPct:100};updateView();};
window.exportDraftPoCsv=(urgentOnly=false)=>{
 if(!D?.forecast?.replenishment)return;
 const scoped=(D.forecast.replenishment||[]).filter(r=>Number(r.suggested_units||0)>0&&(!urgentOnly||String(r.po_priority||'').startsWith('1.')||String(r.po_priority||'').startsWith('2.'))&&(!execStore||r.store===execStore));
 if(!scoped.length)return;
 const sorted=[...scoped].sort((a,b)=>String(a.po_priority||'').localeCompare(String(b.po_priority||''),'vi')||String(a.supplier_name||'').localeCompare(String(b.supplier_name||''),'vi')||Number(b.estimated_po_cost||0)-Number(a.estimated_po_cost||0));
 const cols=['po_priority','supplier_name','supplier_late_pct','store','product','available','incoming','daily_units','shelf_life_days','suggested_units','unit_cost','estimated_po_cost','policy_mode'];
 const headers=cols.map(c=>labels[c]||c);
 const cell=x=>'"'+String(x??'').replace(/^[=+@-]/,"'$&").replaceAll('"','""')+'"';
 const csv='\ufeff'+[headers,...sorted.map(r=>cols.map(c=>r[c]??''))].map(r=>r.map(cell).join(',')).join('\r\n');
 const a=document.createElement('a');
 a.href=URL.createObjectURL(new Blob([csv],{type:'text/csv;charset=utf-8'}));
 a.download=`draft-po-${urgentOnly?'urgent-':'all-'}${String(D.as_of||'today').slice(0,10)}.csv`;
 a.click();
 setTimeout(()=>URL.revokeObjectURL(a.href),1000);
};
window.exportSupplierPoCsv=()=>{
 const rows=D?.supplier_po||[];
 if(!rows.length)return;
 const cols=['supplier_name','store_count','sku_store_lines','urgent_lines','total_units','urgent_po_cost','total_po_cost','late_rate_pct','overdue_payable','terms_days','procurement_status'];
 const headers=cols.map(c=>labels[c]||c);
 const cell=x=>'"'+String(x??'').replace(/^[=+@-]/,"'$&").replaceAll('"','""')+'"';
 const csv='\ufeff'+[headers,...rows.map(r=>cols.map(c=>r[c]??''))].map(r=>r.map(cell).join(',')).join('\r\n');
 const a=document.createElement('a');
 a.href=URL.createObjectURL(new Blob([csv],{type:'text/csv;charset=utf-8'}));
 a.download=`supplier-consolidated-po-${String(D.as_of||'today').slice(0,10)}.csv`;
 a.click();
 setTimeout(()=>URL.revokeObjectURL(a.href),1000);
};
function renderRoleControls(){
 const bar=$('#role-bar');if(!bar)return;
 const stores=(D?.stores||[]).map(s=>s.name);
 const storeOpts=execRole==='store_mgr'
  ?stores.map(s=>`<option value="${esc(s)}" ${execStore===s?'selected':''}>🏪 ${esc(s)}</option>`).join('')
  :`<option value="" ${!execStore?'selected':''}>🏢 Toàn chuỗi (${stores.length||10} CH)</option>`+stores.map(s=>`<option value="${esc(s)}" ${execStore===s?'selected':''}>📍 ${esc(s)}</option>`).join('');
 const storeSel=stores.length?`<select class="role-select" aria-label="Bộ lọc chi nhánh toàn cục" onchange="setExecStore(this.value)">${storeOpts}</select>`:'';
 const piiBtn=`<button type="button" class="role-select ${piiMasked?'pii-active':''}" onclick="togglePiiMask()" title="Bảo vệ dữ liệu cá nhân theo Luật BVDLCN 91/2025/QH15 & NĐ 356/2025/NĐ-CP">${piiMasked?'🔒 Đang che PII':'🔓 Hiện PII'}</button>`;
 bar.innerHTML=`<select class="role-select" aria-label="Góc nhìn vai trò điều hành" onchange="setExecRole(this.value)">${Object.entries(ROLE_LABELS).map(([k,lbl])=>`<option value="${k}" ${execRole===k?'selected':''}>👤 ${esc(lbl)}</option>`).join('')}</select>${storeSel}${piiBtn}`;
}
function renderRoleBanner(){
 const parts=[];
 if(execRole==='store_mgr'){
  parts.push(`🏪 <b>Chế độ Cửa hàng trưởng: ${esc(execStore||'Chi nhánh')}</b> — Đã khóa dữ liệu theo chi nhánh phụ trách, tự động ẩn số dư ngân hàng trung tâm và bật bảo mật PII.`);
 }else if(execRole==='cfo'){
  parts.push('💼 <b>Góc nhìn Giám đốc Tài chính (CFO)</b> — Trọng tâm CCC (DIO/DSO/DPO), Store EBITDA, kịch bản thanh khoản 13 tuần và kiểm soát công nợ.');
 }else if(execRole==='supply'){
  parts.push('📦 <b>Góc nhìn Quản lý Kho & Mua hàng</b> — Trọng tâm Newsvendor FEFO (tính trễ hạn NCC), gom đơn PO theo NCC và điều chuyển bảo ôn cận hạn.');
 }
 if(execStore&&execRole!=='store_mgr'){
  parts.push(`📍 <b>Đang lọc chi nhánh: ${esc(execStore)}</b> — Bảng P&L cửa hàng, tồn kho, PO, lô cận hạn và hao hụt chỉ hiển thị riêng chi nhánh này.`);
 }
 if(piiMasked){
  parts.push('🔒 <b>Chế độ Bảo mật PII (Luật 91/2025 & NĐ 356/2025)</b>: Đã ẩn danh họ tên khách hàng trên bảng và CSV.');
 }
 if(!parts.length)return '';
 return `<div class="role-banner"><span>${parts.join(' · ')}</span><button type="button" onclick="execStore='';piiMasked=false;setExecRole('ceo')">Đặt lại mặc định</button></div>`;
}
function getDecisionCatalog(){
 const f=D?.forecast||{};
 const repScoped=(execStore?(f.replenishment||[]).filter(r=>(r.store||r.name)===execStore):(f.replenishment||[]));
 const rescueScoped=(execStore?(D?.expiry_rescue||[]).filter(r=>(r.store||r.name)===execStore):(D?.expiry_rescue||[]));
 const urgPo=repScoped.filter(r=>Number(r.suggested_units||0)>0&&(String(r.po_priority||'').startsWith('1.')||String(r.po_priority||'').startsWith('2.')));
 const supRows=D?.supplier_po||[];
 const hotCnt=Number(D?.clv_summary?.hot_vip_at_risk_count||0);
 const hotAmt=Number(D?.clv_summary?.hot_vip_revenue_at_risk||0);
 const defaultScope=execStore||`Toàn chuỗi (${(D?.stores||[]).length||10} CH)`;
 return {
  po_urgent:{
   dtype:'po_urgent',title:'Duyệt Đơn mua hàng (PO) Khẩn cấp ≤ 7 ngày',
   impactLabel:'Chi ngân sách mua hàng (PO)',verb:'Chi',
   amount:Math.round(sum(urgPo,'estimated_po_cost')),count:urgPo.length,unitLbl:'dòng SKU–kho',
   scope:defaultScope,targetTab:'inventory',targetTabLabel:'Quản trị tồn kho',
   preview:urgPo.slice(0,4).map(r=>`${r.product} · ${r.store}: đặt +${fmt(r.suggested_units)} ĐV (${compactMoney(r.estimated_po_cost||0,'VND')} VND)`),
  },
  po_supplier:{
   dtype:'po_supplier',title:'Duyệt Trọn gói PO gom theo 10 Nhà cung cấp',
   impactLabel:'Chi ngân sách mua hàng (PO trọn gói)',verb:'Chi',
   amount:Math.round(sum(supRows,'total_po_cost')),count:supRows.length,unitLbl:'nhà cung cấp',
   scope:'10 Nhà cung cấp (Toàn chuỗi)',targetTab:'suppliers',targetTabLabel:'Nhà cung cấp',
   preview:supRows.slice(0,4).map(r=>`${r.supplier_name}: ${fmt(r.sku_store_lines)} dòng · ${compactMoney(r.total_po_cost||0,'VND')} VND (${r.procurement_status})`),
  },
  expiry_transfer:{
   dtype:'expiry_transfer',title:'Lệnh Luân chuyển Bảo ôn & Xả hàng Cận hạn ≤ 14 ngày',
   impactLabel:'Giá trị vốn tồn kho thu hồi ròng',verb:'Thu hồi',
   amount:Math.round(sum(rescueScoped,'expected_recovery')),count:rescueScoped.length,unitLbl:'lô cận hạn',
   scope:defaultScope,targetTab:'inventory',targetTabLabel:'Quản trị tồn kho',
   preview:rescueScoped.slice(0,4).map(r=>`${r.product} · ${r.store} (còn ${r.days_to_expiry}N): ${r.recommended_action} → thu hồi ${compactMoney(r.expected_recovery||0,'VND')} VND`),
  },
  vip_rescue:{
   dtype:'vip_rescue',title:`Kích hoạt Chiến dịch Giữ chân ${hotCnt} Khách VIP Nóng`,
   impactLabel:'Doanh thu 90 ngày bảo vệ (BG/NBD)',verb:'Bảo vệ',
   amount:Math.round(hotAmt),count:hotCnt,unitLbl:'khách VIP Nóng',
   scope:'Tệp Khách VIP Nóng (25–90 ngày)',targetTab:'customers',targetTabLabel:'Khách hàng',
   preview:(D?.vip_at_risk||[]).slice(0,4).map(r=>`${piiMasked?maskPiiName(r.name,r.id):r.name}: ngưng ${r.recency_days} ngày · rủi ro ${compactMoney(r.revenue_at_risk||0,'VND')} VND`),
  },
 };
}
function findActiveDecision(dtype,scopeTarget){
 const ckptKey=String(D?.as_of||'').slice(0,16);
 const list=decisionLedgerCache.decisions||[];
 return list.find(r=>r.status==='approved'&&r.decision_type===dtype&&r.as_of_key===ckptKey&&(r.scope_target===scopeTarget||(String(scopeTarget).startsWith('Toàn chuỗi')&&String(r.scope_target).startsWith('Toàn chuỗi'))))||null;
}
window.dismissDecisionToast=()=>{decisionLedgerCache.toast='';refreshDecisionCockpitDom();};
window.toggleDecisionLedgerOpen=el=>{decisionLedgerCache.open=Boolean(el?.open);};
function renderDecisionLedgerTable(rows){
 const cols=['decision_id','created_at_display','decision_type_label','impact_label','scope_target','actor_label','item_count','estimated_amount','status_label','note'];
 return '<table><thead><tr>'+cols.map(c=>`<th>${esc(labels[c]||c)}</th>`).join('')+'<th>Thao tác</th></tr></thead><tbody>'+rows.map(r=>{
  const tds=cols.map(c=>{
   if(c==='status_label')return `<td><span class="status-badge" data-st="${esc(r.status)}">${esc(r.status_label)}</span></td>`;
   const v=r[c];const isNum=typeof v==='number';
   const cls=isNum?(r.impact_group==='protected'&&c==='estimated_amount'?'num positive':'num'):'';
   return `<td class="${cls}">${esc(formatCell(c,v))}</td>`;
  }).join('');
  const act=r.status==='approved'?`<button type="button" class="btn-revoke-inline" onclick="revokeExecutiveDecision('${esc(r.decision_uid||r.decision_id)}')">↩ Thu hồi</button>`:'<span class="note">—</span>';
  return `<tr>${tds}<td>${act}</td></tr>`;
 }).join('')+'</tbody></table>';
}
function renderDecisionLedgerHtml(){
 const rows=decisionLedgerCache.decisions||[];
 const toast=decisionLedgerCache.toast?`<div class="decision-toast-banner"><span>✓ ${esc(decisionLedgerCache.toast)}</span><button type="button" aria-label="Đóng thông báo" onclick="dismissDecisionToast()">✕</button></div>`:'';
 if(!rows.length){
  return `${toast}<details class="table-disclosure decision-ledger-disclosure" ontoggle="toggleDecisionLedgerOpen(this)"><summary>📋 Sổ Nhật Ký Phê Duyệt Quyết Định · Chưa có bản ghi trong phiên hiện tại</summary><div class="panel"><p class="note">Nhấn vào từng hạng mục trên thanh <b>Chốt Quyết định Vận hành Khép kín</b> phía trên để xem chi tiết chứng từ, ghi chú chỉ đạo và ký duyệt (chống ghi trùng tự động theo mốc dữ liệu).</p></div></details>`;
 }
 const activeCnt=Number(decisionLedgerCache.approved_count||0);
 const poOut=Number(decisionLedgerCache.po_outflow_total||0);
 const protVal=Number(decisionLedgerCache.protected_value_total||0);
 const summaryParts=[`${fmt(activeCnt)} lệnh hiệu lực / ${fmt(rows.length)} bản ghi`];
 if(poOut>0)summaryParts.push(`Chi PO đã duyệt: ${compactMoney(poOut,'VND')} VND`);
 if(protVal>0)summaryParts.push(`Vốn & DT bảo vệ: ${compactMoney(protVal,'VND')} VND`);
 const hasInactive=rows.some(r=>r.status!=='approved');
 return `${toast}<details class="table-disclosure decision-ledger-disclosure" ${decisionLedgerCache.open?'open':''} ontoggle="toggleDecisionLedgerOpen(this)"><summary>📋 Sổ Nhật Ký Phê Duyệt Quyết Định (${esc(summaryParts.join(' · '))})</summary><div class="panel"><div class="decision-ledger-toolbar"><p class="note">${esc(D?.notes?.decision_ledger||'')}</p><div class="decision-bar-btns">${hasInactive?'<button type="button" onclick="clearDecisionHistory(true)">🧹 Dọn bản ghi đã hủy/gộp</button>':''}<button type="button" onclick="clearDecisionHistory(false)">↺ Đặt lại sổ nhật ký</button></div></div><div class="tablewrap">${renderDecisionLedgerTable(rows)}</div></div></details>`;
}
function refreshDecisionCockpitDom(){
 const wrap=$('#decision-cockpit-wrap');
 if(wrap&&D?.forecast){
  const byStore=rows=>execStore?(rows||[]).filter(r=>(r.store||r.name)===execStore):(rows||[]);
  wrap.innerHTML=renderDecisionCockpitInner(byStore(D.forecast.replenishment||[]),byStore(D.expiry_rescue||[]));
 }else{
  const host=$('#decision-ledger-host');
  if(host)host.innerHTML=renderDecisionLedgerHtml();
 }
}
async function loadDecisionLedger(){
 try{
  const r=await fetch('/api/decisions');
  if(!r.ok)return;
  const body=await r.json();
  decisionLedgerCache={...decisionLedgerCache,loaded:true,...body};
  refreshDecisionCockpitDom();
 }catch{}
}
window.closeDecisionModal=()=>{
 if(typeof document!=='undefined'){
  const m=document.querySelector('#decision-confirm-modal');
  if(m&&typeof m.remove==='function')m.remove();
 }
};
window.openDecisionModal=dtype=>{
 if(!D||typeof document==='undefined'||!document.body)return;
 const cat=getDecisionCatalog()[dtype];
 if(!cat)return;
 closeDecisionModal();
 const ckptKey=String(D.as_of||'').slice(0,16);
 const supActive=findActiveDecision('po_supplier','10 Nhà cung cấp (Toàn chuỗi)')||(decisionLedgerCache.decisions||[]).find(r=>r.status==='approved'&&r.decision_type==='po_supplier'&&r.as_of_key===ckptKey);
 const activeEntry=(dtype==='po_urgent'&&!execStore&&supActive)?supActive:findActiveDecision(dtype,cat.scope);
 const backdrop=document.createElement('div');
 backdrop.id='decision-confirm-modal';
 backdrop.className='briefing-modal-backdrop';
 backdrop.onclick=e=>{if(e.target===backdrop)closeDecisionModal();};
 const previewHtml=cat.preview.length?`<div class="briefing-details">${cat.preview.map(line=>`<div class="briefing-detail-row">${esc(line)}</div>`).join('')}</div>`:'';
 if(activeEntry){
  const mergedNote=(dtype==='po_urgent'&&activeEntry.decision_type==='po_supplier')?'<p class="note" style="color:#154c39"><b>Đã gộp tự động:</b> Toàn bộ 23 dòng PO khẩn cấp đã nằm trong gói PO 10 Nhà cung cấp đang có hiệu lực để không bị chi trùng ngân sách.</p>':'';
  backdrop.innerHTML=`<div class="briefing-modal" data-severity="ok" role="dialog" aria-modal="true"><div class="briefing-modal-head"><div class="briefing-title-row"><span class="briefing-pill" data-severity="ok">✓ Đã phê duyệt (#${esc(activeEntry.decision_id)})</span><h3>${esc(activeEntry.decision_type_label)}</h3></div><button type="button" class="briefing-modal-x" onclick="closeDecisionModal()">✕</button></div><small class="briefing-stamp">Ký duyệt lúc ${esc(activeEntry.created_at_display)} · Mốc dữ liệu ${esc(activeEntry.as_of_display)} · Vai trò: ${esc(activeEntry.actor_label)}</small><div class="briefing-kpi">${esc(compactMoney(activeEntry.estimated_amount,'VND'))} VND</div><div class="briefing-kpi-sub">${esc(activeEntry.impact_label)} · Phạm vi: ${esc(activeEntry.scope_target)} (${fmt(activeEntry.item_count)} mục)</div>${mergedNote}<p class="briefing-summary"><b>Ghi chú kiểm toán:</b> ${esc(activeEntry.note||'—')}</p>${previewHtml}<div class="briefing-modal-actions"><button type="button" class="btn-revoke-inline" style="padding:8px 14px;font-size:12px" onclick="revokeExecutiveDecision('${esc(activeEntry.decision_uid||activeEntry.decision_id)}');closeDecisionModal()">↩ Thu hồi phê duyệt này</button><button type="button" class="briefing-act-btn" onclick="closeDecisionModal();navigate('${esc(cat.targetTab)}')">Xem bảng ${esc(cat.targetTabLabel)} →</button><button type="button" class="briefing-done-btn" onclick="closeDecisionModal()">Đóng</button></div></div>`;
 }else{
  const urgExisting=(dtype==='po_supplier')?(decisionLedgerCache.decisions||[]).find(r=>r.status==='approved'&&r.decision_type==='po_urgent'&&r.as_of_key===ckptKey):null;
  const supHoldCnt=Number(D?.supplier_po_summary?.credit_hold_suppliers||0);
  const extraWarn=(dtype==='po_supplier'&&urgExisting)?`<p class="note" style="color:#154c39"><b>Chống trùng ngân sách tự động:</b> Khi duyệt gói PO 10 NCC này, lệnh PO khẩn cấp lẻ <code>#${esc(urgExisting.decision_id)}</code> sẽ tự động chuyển sang trạng thái <i>Đã gộp</i> (không cộng trùng ${compactMoney(urgExisting.estimated_amount,'VND')} VND).</p>`:(dtype==='po_supplier'&&supHoldCnt>0?`<p class="note" style="color:#8f251b"><b>Lưu ý công nợ:</b> Có ${fmt(supHoldCnt)} nhà cung cấp đang có khoản quá hạn cần kế toán đối soát để tránh bị giữ đơn (Credit Hold).</p>`:'');
  backdrop.innerHTML=`<div class="briefing-modal" data-severity="info" role="dialog" aria-modal="true"><div class="briefing-modal-head"><div class="briefing-title-row"><span class="briefing-pill" data-severity="info">Xác nhận 2 bước</span><h3>${esc(cat.title)}</h3></div><button type="button" class="briefing-modal-x" onclick="closeDecisionModal()">✕</button></div><small class="briefing-stamp">Vai trò ký duyệt: <b>${esc(ROLE_LABELS[execRole]||'Điều hành')}</b> · Phạm vi: <b>${esc(cat.scope)}</b></small><div class="briefing-kpi">${esc(compactMoney(cat.amount,'VND'))} VND</div><div class="briefing-kpi-sub">${esc(cat.impactLabel)} · Quy mô: ${fmt(cat.count)} ${esc(cat.unitLbl)}</div>${extraWarn}${previewHtml}<label style="font-size:11.5px;font-weight:600;color:var(--ink);margin-top:4px">Ghi chú chỉ đạo thực thi (tùy chọn)<input id="decision-note-input" class="decision-note-input" maxlength="250" placeholder="Ví dụ: Ưu tiên giao trước 9h sáng, kiểm đếm kỹ lô cận hạn…"></label><div class="briefing-modal-actions"><button type="button" class="briefing-done-btn" onclick="confirmDecisionFromModal('${esc(dtype)}','approved')">✓ Xác nhận Phê duyệt & Ghi sổ</button><button type="button" class="briefing-act-btn" onclick="confirmDecisionFromModal('${esc(dtype)}','deferred')">⏸ Tạm hoãn rà soát</button><button type="button" class="briefing-act-btn secondary" onclick="closeDecisionModal();navigate('${esc(cat.targetTab)}')">Xem bảng ${esc(cat.targetTabLabel)} →</button></div></div>`;
 }
 document.body.appendChild(backdrop);
};
window.confirmDecisionFromModal=async(dtype,statusMode='approved')=>{
 const cat=getDecisionCatalog()[dtype];if(!cat)return;
 const customNote=(typeof document!=='undefined'&&document.querySelector('#decision-note-input')?.value||'').trim();
 closeDecisionModal();
 await window.submitExecutiveDecision(dtype,cat.amount,cat.count,cat.scope,statusMode,customNote);
};
window.submitExecutiveDecision=async(dtype,amount,count,scopeLabel,statusMode='approved',customNote='')=>{
 const roleMap={ceo:'owner',cfo:'finance',supply:'ops',store_mgr:'store_mgr'};
 try{
  const r=await fetch('/api/decisions',{
   method:'POST',
   headers:{'Content-Type':'application/json'},
   body:JSON.stringify({
    decision_type:dtype,
    scope_target:scopeLabel||(execStore||`Toàn chuỗi (${(D?.stores||[]).length||10} CH)`),
    actor_role:roleMap[execRole]||'owner',
    status:statusMode==='deferred'?'deferred':'approved',
    estimated_amount:Math.max(0,Math.round(Number(amount||0))),
    item_count:Math.max(0,Math.round(Number(count||0))),
    as_of:D?.as_of||'',
    note:customNote||`Ký duyệt từ Cockpit (${ROLE_LABELS[execRole]||'Điều hành'})`,
   }),
  });
  const body=await r.json();
  if(!r.ok||!body.ok)throw Error(body.error||('HTTP '+r.status));
  const dec=body.decision;
  decisionLedgerCache.open=true;
  decisionLedgerCache.toast=dec.already_approved
   ?`Hạng mục này đã được phê duyệt trước đó tại mốc dữ liệu hiện tại (Mã #${dec.decision_id} — không ghi trùng ngân sách).`
   :(dec.status==='deferred'
    ?`Đã ghi nhận tạm hoãn rà soát mã #${dec.decision_id}: ${dec.decision_type_label}.`
    :`Đã phê duyệt mã #${dec.decision_id}: ${dec.decision_type_label} (${dec.impact_label}: ${compactMoney(dec.estimated_amount,'VND')} VND)`+(dec.superseded_count?` · Đã tự động gộp ${dec.superseded_count} lệnh PO khẩn cấp lẻ.`:''));
  await loadDecisionLedger();
 }catch(e){
  decisionLedgerCache.toast='Lỗi lưu quyết định: '+e.message;
  refreshDecisionCockpitDom();
 }
};
window.revokeExecutiveDecision=async decisionUid=>{
 if(!decisionUid)return;
 try{
  const r=await fetch('/api/decisions/manage',{
   method:'POST',
   headers:{'Content-Type':'application/json'},
   body:JSON.stringify({action:'revoke',decision_id:decisionUid}),
  });
  const body=await r.json();
  if(!r.ok||!body.ok)throw Error(body.error||('HTTP '+r.status));
  decisionLedgerCache.toast=`Đã thu hồi phê duyệt mã #${body.decision.decision_id} (${body.decision.decision_type_label}).`;
  await loadDecisionLedger();
 }catch(e){
  decisionLedgerCache.toast='Không thu hồi được quyết định: '+e.message;
  refreshDecisionCockpitDom();
 }
};
window.clearDecisionHistory=async keepActive=>{
 try{
  const r=await fetch('/api/decisions/manage',{
   method:'POST',
   headers:{'Content-Type':'application/json'},
   body:JSON.stringify({action:'clear_history',keep_active:Boolean(keepActive)}),
  });
  const body=await r.json();
  if(!r.ok||!body.ok)throw Error(body.error||('HTTP '+r.status));
  decisionLedgerCache.toast=keepActive?`Đã dọn ${body.deleted||0} bản ghi cũ/đã hủy, giữ nguyên các lệnh đang có hiệu lực.`:`Đã đặt lại sổ nhật ký kiểm toán (${body.deleted||0} bản ghi đã xóa).`;
  if(!keepActive)decisionLedgerCache.open=false;
  await loadDecisionLedger();
 }catch(e){
  decisionLedgerCache.toast='Lỗi cập nhật sổ nhật ký: '+e.message;
  refreshDecisionCockpitDom();
 }
};
function renderDecisionCockpitInner(repScoped,rescueScoped){
 const urgPo=repScoped.filter(r=>Number(r.suggested_units||0)>0&&(String(r.po_priority||'').startsWith('1.')||String(r.po_priority||'').startsWith('2.')));
 const urgAmt=sum(urgPo,'estimated_po_cost');
 const supRows=D?.supplier_po||[];
 const supAmt=sum(supRows,'total_po_cost');
 const resAmt=sum(rescueScoped,'expected_recovery');
 const hotCnt=Number(D?.clv_summary?.hot_vip_at_risk_count||0);
 const hotAmt=Number(D?.clv_summary?.hot_vip_revenue_at_risk||0);
 const scopeTxt=execStore||`Toàn chuỗi (${(D?.stores||[]).length||10} CH)`;
 const ckptKey=String(D?.as_of||'').slice(0,16);
 const supActive=(decisionLedgerCache.decisions||[]).find(r=>r.status==='approved'&&r.decision_type==='po_supplier'&&r.as_of_key===ckptKey)||null;
 const urgActive=findActiveDecision('po_urgent',scopeTxt);
 const resActive=findActiveDecision('expiry_transfer',scopeTxt);
 const vipActive=findActiveDecision('vip_rescue','Tệp Khách VIP Nóng (25–90 ngày)')||(decisionLedgerCache.decisions||[]).find(r=>r.status==='approved'&&r.decision_type==='vip_rescue'&&r.as_of_key===ckptKey)||null;
 const btnUrg=(!execStore&&supActive)
  ?`<button type="button" class="btn-decision btn-decision-done" onclick="openDecisionModal('po_urgent')" title="Đã bao gồm trong gói PO 10 Nhà cung cấp">✓ PO Khẩn cấp (Đã gộp #${esc(supActive.decision_id)})</button>`
  :(urgActive
   ?`<button type="button" class="btn-decision btn-decision-done" onclick="openDecisionModal('po_urgent')">✓ Đã duyệt PO Khẩn cấp (#${esc(urgActive.decision_id)})</button>`
   :`<button type="button" class="btn-approve" onclick="openDecisionModal('po_urgent')">⚡ Duyệt PO Khẩn cấp (${urgPo.length} dòng · Chi ${compactMoney(urgAmt,'VND')} VND)</button>`);
 const btnSup=!execStore
  ?(supActive
   ?`<button type="button" class="btn-decision btn-decision-done" onclick="openDecisionModal('po_supplier')">✓ Đã duyệt PO 10 NCC (#${esc(supActive.decision_id)} · ${compactMoney(supActive.estimated_amount,'VND')} VND)</button>`
   :`<button type="button" class="btn-decision" onclick="openDecisionModal('po_supplier')">🏭 Duyệt PO 10 NCC (${supRows.length} NCC · Chi ${compactMoney(supAmt,'VND')} VND)</button>`)
  :'';
 const btnRes=resActive
  ?`<button type="button" class="btn-decision btn-decision-done" onclick="openDecisionModal('expiry_transfer')">✓ Đã duyệt Cứu cận hạn (#${esc(resActive.decision_id)})</button>`
  :`<button type="button" class="btn-decision" onclick="openDecisionModal('expiry_transfer')">❄ Cứu cận hạn (${rescueScoped.length} lô · Thu hồi ${compactMoney(resAmt,'VND')} VND)</button>`;
 const btnVip=(!execStore&&hotCnt>0)
  ?(vipActive
   ?`<button type="button" class="btn-decision btn-decision-done" onclick="openDecisionModal('vip_rescue')">✓ Đã kích hoạt Cứu ${hotCnt} VIP (#${esc(vipActive.decision_id)})</button>`
   :`<button type="button" class="btn-decision" onclick="openDecisionModal('vip_rescue')">💎 Cứu ${hotCnt} VIP Nóng (Bảo vệ ${compactMoney(hotAmt,'VND')} VND)</button>`)
  :'';
 return `<div class="decision-bar"><div><strong>⚡ Chốt Quyết định Vận hành Khép kín (Closed-Loop Digital Twin)</strong><div class="note" style="margin:3px 0 0">Phạm vi: <b>${esc(scopeTxt)}</b> · Xác nhận 2 bước, chống ghi trùng ngân sách & tách bạch Chi mua PO / Giá trị bảo vệ.</div></div><div class="decision-bar-btns">${btnUrg}${btnSup}${btnRes}${btnVip}</div></div><div id="decision-ledger-host">${decisionLedgerCache.loaded?renderDecisionLedgerHtml():''}</div>`;
}
function renderDecisionActionBar(repScoped,rescueScoped){
 return `<div id="decision-cockpit-wrap">${renderDecisionCockpitInner(repScoped,rescueScoped)}</div>`;
}
function renderWhatIfPanel(f,l){
 const ckptDay=String(D.as_of||'').slice(0,10);
 const baseSales28=sum(f.sales||[],'forecast');
 const histComplete=(D.daily||[]).filter(r=>String(r.day||'').slice(0,10)<ckptDay).slice(-28);
 const histRev=sum(histComplete,'net_sales'),histCogs=sum(histComplete,'cogs');
 const baseCogsRatio=histRev>0?(histCogs/histRev):0.785;
 const dMult=1+whatIf.demandPct/100;
 const cMult=1+whatIf.costPct/100;
 const simSales28=Math.round(baseSales28*dMult);
 const simCogs28=Math.round(simSales28*baseCogsRatio*cMult);
 const simGross28=simSales28-simCogs28;
 const baseGross28=Math.round(baseSales28*(1-baseCogsRatio));
 const grossDelta=simGross28-baseGross28;
 const delayDays=whatIf.leadDelayDays;
 const repRows=f.replenishment||[];
 const arrivalCredit=delayDays<=0?1:Math.max(0,1-delayDays/(5+delayDays));
 const poolScale=Math.sqrt((21+delayDays)/21);
 let stockoutRiskCnt=0,simPoBudget=0,fefoCappedCnt=0;
 for(const r of repRows){
  const rate=Number(r.daily_units||0)*dMult;
  const avail=Math.max(0,Number(r.available||0)-Number(r.expiring_waste_units||0)),inc=Number(r.incoming||0);
  const leadWindow=5+delayDays;
  if(rate>0&&(avail+inc*arrivalCredit)<rate*leadWindow)stockoutRiskCnt++;
  const baseSug=Number(r.suggested_units||0);
  let simSug=0;
  if(baseSug>0||delayDays>0){
   const rawTarget=(avail+inc+baseSug)*dMult*poolScale+(rate*delayDays);
   const shelf=Number(r.shelf_life_days||0);
   const fefoCap=shelf>0?Math.ceil(rate*Math.max(5,Math.floor(shelf*0.65))):Infinity;
   if(rawTarget>fefoCap&&rate>0)fefoCappedCnt++;
   const cappedTarget=Math.min(rawTarget,fefoCap);
   simSug=Math.max(0,Math.round(cappedTarget-(avail+inc)));
  }
  const uc=Number(r.unit_cost||0)*cMult;
  simPoBudget+=simSug*uc;
 }
 const opening=(Number(l.bank||0)+Number(l.till_cash||0));
 const collectFactor=whatIf.collectPct/100;
 const cashHist=(D.cash_daily||[]).filter(r=>String(r.day||'').slice(0,10)<ckptDay).slice(-28);
 const histDaysCnt=Math.max(1,cashHist.length);
 const baseWeekIn=cashHist.length?(sum(cashHist,'inflow')/histDaysCnt*7):(baseSales28/4);
 const baseWeekOut=cashHist.length?(sum(cashHist,'outflow')/histDaysCnt*7):(baseSales28*baseCogsRatio/4);
 const poDeltaTotal=simPoBudget-sum(repRows,'estimated_po_cost');
 let runningCash=opening,minSimCash=opening;
 const cashWeeks=f.cash||[];
 for(let idx=0;idx<cashWeeks.length;idx++){
  const w=cashWeeks[idx];
  const simWeekIn=baseWeekIn*dMult*collectFactor;
  const simWeekOut=Math.max(Number(w.known_out||0),baseWeekOut*(0.22+0.78*dMult*cMult))+(idx<4?poDeltaTotal/4:0);
  runningCash+=simWeekIn-simWeekOut;
  if(runningCash<minSimCash)minSimCash=runningCash;
 }
 const baseMinTrend=cashWeeks.length?Math.min(opening,...cashWeeks.map(w=>Number(w.trend_balance||opening))):opening;
 const cashDelta=Math.round(minSimCash-baseMinTrend);
 const isModified=whatIf.demandPct!==0||whatIf.leadDelayDays!==0||whatIf.costPct!==0||whatIf.collectPct!==100;
 if(!isModified)minSimCash=baseMinTrend;
 const fefoSub=(isModified&&fefoCappedCnt>0)?` · ${fmt(fefoCappedCnt)} dòng chạm trần FEFO`:'';
 return `<div class="whatif-panel"><div class="whatif-head"><div><h2>🎛 Mô phỏng Kịch bản Điều hành (Bản sao Số)</h2><div class="chart-meta"><span class="chart-badge">Độ nhạy bậc nhất & Gộp phương sai √(L+R)</span><span class="chart-badge">Ràng buộc trần hạn dùng FEFO ≤ 65%</span></div><p class="note">Mô phỏng đồng thời biên lãi gộp 28 ngày, tồn an toàn Newsvendor dưới độ trễ giao hàng ngẫu nhiên (chặn trần FEFO để không đặt dư hàng tươi sống gây hủy) và dòng tiền 13 tuần.</p></div>${isModified?'<button type="button" onclick="resetWhatIf()">↺ Đặt lại mặc định</button>':''}</div>
 <div class="whatif-sliders">
  <div class="whatif-ctrl"><label for="wi-demand"><span>Sức mua thị trường</span><b>${whatIf.demandPct>=0?'+':''}${whatIf.demandPct}%</b></label><input id="wi-demand" type="range" min="-30" max="50" step="5" value="${whatIf.demandPct}" oninput="this.previousElementSibling.querySelector('b').textContent=(Number(this.value)>=0?'+':'')+this.value+'%'" onchange="setWhatIf('demandPct',this.value)"><small>Mùa cao điểm Tết / suy giảm sức mua</small></div>
  <div class="whatif-ctrl"><label for="wi-delay"><span>Nhà cung cấp giao trễ thêm</span><b>+${whatIf.leadDelayDays} ngày</b></label><input id="wi-delay" type="range" min="0" max="10" step="1" value="${whatIf.leadDelayDays}" oninput="this.previousElementSibling.querySelector('b').textContent='+'+this.value+' ngày'" onchange="setWhatIf('leadDelayDays',this.value)"><small>Đứt gãy vận tải / kẹt kho đầu mối</small></div>
  <div class="whatif-ctrl"><label for="wi-cost"><span>Biến động giá vốn nhập</span><b>${whatIf.costPct>=0?'+':''}${whatIf.costPct}%</b></label><input id="wi-cost" type="range" min="-10" max="20" step="1" value="${whatIf.costPct}" oninput="this.previousElementSibling.querySelector('b').textContent=(Number(this.value)>=0?'+':'')+this.value+'%'" onchange="setWhatIf('costPct',this.value)"><small>Nhà cung cấp tăng giá / chiết khấu lô lớn</small></div>
  <div class="whatif-ctrl"><label for="wi-collect"><span>Tỷ lệ thu tiền & đối soát</span><b>${whatIf.collectPct}%</b></label><input id="wi-collect" type="range" min="60" max="100" step="5" value="${whatIf.collectPct}" oninput="this.previousElementSibling.querySelector('b').textContent=this.value+'%'" onchange="setWhatIf('collectPct',this.value)"><small>Khách B2B chậm trả / treo cổng thanh toán</small></div>
 </div>
 ${cards([
  ['Doanh thu 28 ngày mô phỏng',simSales28,'VND',`Gốc: ${compactMoney(baseSales28,'VND')} VND`],
  ['Lãi gộp 28 ngày mô phỏng',simGross28,'VND',grossDelta===0?'Kịch bản gốc (kéo thanh trượt để thử)':`${grossDelta>0?'+':''}${compactMoney(grossDelta,'VND')} VND so với gốc`],
  ['Rủi ro thiếu hàng trong kỳ giao',`${fmt(stockoutRiskCnt)} SKU–kho`,'Vị trí thiếu hụt dự kiến',`Đơn mua ước tính: ${compactMoney(simPoBudget,'VND')} VND${fefoSub}`],
  ['Đáy tiền mặt 13 tuần (Mô phỏng)',Math.round(minSimCash),'VND',minSimCash<0?'CẢNH BÁO ÂM THANH KHOẢN':(isModified?`${cashDelta>=0?'+':''}${compactMoney(cashDelta,'VND')} VND so với đáy gốc`:'Đủ vùng đệm thanh khoản')]
 ])}</div>`;
}
function render(){renderNav();renderRoleControls();if(!D){renderLoading();return;}tableId=0;window.tableRows={};$('#title').textContent=tabs.find(t=>t[0]===active)[1];const checkpoint=new Intl.DateTimeFormat('vi-VN',{day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit',timeZone:'Asia/Ho_Chi_Minh'}).format(new Date(D.as_of));const startVi=formatChartDate(D.start_date,'day'),asOfDayVi=formatChartDate(D.as_of.slice(0,10),'day');$('#stamp').textContent='Kỳ dữ liệu: '+startVi+' → '+asOfDayVi+' · Cập nhật '+checkpoint+' ICT';let html=renderRoleBanner();const l=D.liquidity?.[0]||{bank:0,till_cash:0,pending_settlement:0,loan_principal:0},f=D.forecast;const isStoreMgr=execRole==='store_mgr'&&Boolean(execStore);const hasStoreFilter=Boolean(execStore);const byStore=rows=>hasStoreFilter?(rows||[]).filter(r=>(r.store||r.name)===execStore):(rows||[]);
if(active==='overview'){
 const invFiltered=byStore(D.inventory||[]);
 const invVal=sum(invFiltered,'value');
 const storePnlRow=hasStoreFilter?(D.store_pnl||[]).find(s=>s.store===execStore):null;
 const urgAll=(f.replenishment||[]).filter(r=>Number(r.suggested_units||0)>0&&(String(r.po_priority||'').startsWith('1.')||String(r.po_priority||'').startsWith('2.')));
 const wcObj=D.working_capital;
 const finCards=hasStoreFilter
  ?cards([
    ['Doanh thu thuần chi nhánh (Lũy kế)',sum((D.stores||[]).filter(s=>s.name===execStore),'net_sales'),'VND',`${execStore} · Lũy kế toàn kỳ`],
    ['EBITDA vận hành chi nhánh',storePnlRow?storePnlRow.ebitda:sum((D.stores||[]).filter(s=>s.name===execStore),'gross_profit'),'VND',storePnlRow?`Biên EBITDA ${fmt(storePnlRow.ebitda_margin_pct)}% (trước khấu hao)`:'Lãi gộp chi nhánh'],
    ['Giá trị hàng tồn chi nhánh',invVal,'VND',`Ảnh chụp tại ${asOfDayVi}`],
    ['SKU hết hàng tại quầy',invFiltered.filter(r=>r.available<=0).length,'SKU tại chi nhánh','Cần kiểm tra đơn hàng đang về']
   ])
  :execRole==='cfo'
   ?cards([
     ['Tiền sẵn dùng hiện tại',l.bank+l.till_cash,'VND',`Chờ đối soát: ${compactMoney(l.pending_settlement,'VND')} VND`],
     ['Chu kỳ chuyển đổi tiền mặt (CCC)',wcObj?`${wcObj.ccc_days>0?'+':''}${fmt(wcObj.ccc_days)} ngày`:'—',wcObj?wcObj.status_label:'Vốn lưu động',wcObj&&wcObj.ccc_days<0?`Tự tài trợ vốn ~${compactMoney(wcObj.supplier_float_benefit,'VND')} VND`:'',wcObj&&wcObj.ccc_days<0?'positive':''],
     ['LN trước thuế (Lũy kế toàn kỳ)',sum(D.monthly,'profit_before_income_tax'),'VND',`Trên doanh thu ${compactMoney(sum(D.monthly,'net_sales'),'VND')} VND`],
     ['Công nợ phải trả NCC (AP)',sum(D.suppliers,'outstanding'),'VND',`Phải thu mở (AR): ${compactMoney(sum(D.receivables,'outstanding'),'VND')} VND`]
    ])
   :execRole==='supply'
    ?cards([
      ['Giá trị hàng tồn 10 kho',invVal,'VND',`Ảnh chụp tại ${asOfDayVi} · ${invFiltered.filter(r=>r.available<=0).length} vị trí hết kệ`],
      ['Đơn mua khẩn cấp (≤ 7 ngày)',sum(urgAll,'estimated_po_cost'),'VND',`${fmt(urgAll.length)} dòng cần phát hành đơn mua ngay`],
      ['Vốn hàng cận hạn ≤ 7 ngày',Number(D.expiry_summary?.at_risk_7d_value||0),'VND',`${fmt((D.expiry_summary?.exp7_lots||0)+(D.expiry_summary?.expired_lots||0))} lô toàn chuỗi`],
      ['Thu hồi ròng xử lý cận hạn',sum(D.expiry_rescue||[],'expected_recovery'),'VND',`${fmt((D.expiry_rescue||[]).length)} phương án điều chuyển / xả tồn`]
     ])
    :cards([
      ['Doanh thu thuần (Lũy kế toàn kỳ)',sum(D.monthly,'net_sales'),'VND',`Cộng dồn ${D.start_date.slice(0,4)}–${D.as_of.slice(0,4)}`],
      ['LN trước thuế (Lũy kế toàn kỳ)',sum(D.monthly,'profit_before_income_tax'),'VND','Đã trừ OPEX, khấu hao, phí & hao hụt'],
      ['Tiền sẵn dùng hiện tại',l.bank+l.till_cash,'VND',wcObj?`Chu kỳ tiền mặt CCC: ${fmt(wcObj.ccc_days)} ngày`:'Quỹ + ngân hàng (không gồm tiền chờ đối soát)'],
      ['Giá trị hàng tồn hiện tại',invVal,'VND',`Ảnh chụp 10 kho tại ${asOfDayVi}`]
     ]);
 html+=periodPanel()+'<div id="overview-briefing" class="briefing-strip-host"></div>'+renderDecisionActionBar(byStore(f.replenishment||[]),byStore(D.expiry_rescue||[]))+'<div class="section-heading"><h2>Quy mô lũy kế toàn kỳ ('+esc(startVi)+' → '+esc(asOfDayVi)+') & Vị thế tài chính hiện tại</h2><span>Độc lập với bộ lọc khoảng ngày phía trên · VND</span></div>'+finCards+'<div class="grid">'+chart('Doanh thu và kết quả kinh doanh theo tháng',D.monthly,'month',['net_sales','profit_before_income_tax'],['Doanh thu thuần','LN trước thuế'],1e6,'tr',{key:'ov_pnl',allowWindow:D.monthly.length>8}) +chart('Biến động vốn lưu động cuối tháng',D.balance_history,'month',['stock','receivables','payables'],['Tồn kho','Phải thu','Phải trả NCC'],1e6,'tr',{key:'ov_wc',allowWindow:D.balance_history.length>8,partialLast:false,timeBadge:`Số dư cuối tháng: ${formatChartDate(D.balance_history[0]?.month,'month')} → ${formatChartDate(D.balance_history.at(-1)?.month,'month')}`,note:D.notes.balance_history})+'</div>'+table('Số dư tiền, kho và công nợ theo tháng',D.balance_history,'balance_history',null,true)+table('Báo cáo kết quả theo tháng',D.monthly,'monthly',null,true)+table('Chứng từ bán hàng gần nhất',maskPiiRows(byStore(D.invoices),'customer'),'invoices');
}
if(active==='sales'){
 const days=D.daily.map(r=>String(r.day).slice(0,10)).sort();const earliest=days[0]||'',latest=days.at(-1)||'';const from=periodView.from||earliest,to=periodView.to||latest;const isFiltered=Boolean(days.length&&(from!==earliest||to!==latest));const bdKey=`${D.as_of}|${from}|${to}`;const bd=isFiltered?salesBreakdownCache[bdKey]:null;if(isFiltered&&!bd)loadSalesBreakdown(from,to,bdKey);const sRows=byStore(bd?bd.stores:D.stores),cRows=bd?bd.channels:D.channels,pRows=bd?bd.products:D.products,pnlRows=byStore((bd&&bd.store_pnl?.length)?bd.store_pnl:(D.store_pnl||[]));const fromVi=formatChartDate(from,'day'),toVi=formatChartDate(to,'day');const spanBadge=`${bd?'Kỳ lọc':'Lũy kế'}: ${fromVi} → ${toVi}`;const secTitle=bd?`Đóng góp & Lãi/Lỗ thực tế theo chiều bán hàng (${esc(from===to?fromVi:`${fromVi} → ${toVi}`)})`:'Đóng góp & Lãi/Lỗ thực tế lũy kế theo chiều bán hàng';const secNote=bd?'Đã lọc theo khoảng ngày phía trên':isFiltered?`Đang tải số liệu khoảng ${esc(fromVi)} → ${esc(toVi)}…`:'Toàn bộ kỳ dữ liệu · chọn ngày phía trên để lọc chi tiết';
 const storePnlChart=pnlRows.length?rankedBarChart('Lợi nhuận trước thuế thực tế theo cửa hàng (sau OPEX & hao hụt)',pnlRows,'store','profit_before_income_tax',{key:'sales_store_net',scale:1e6,unit:'triệu VND',limit:10,allowLimit:true,showShare:true,timeBadge:spanBadge,entity:'cửa hàng',detailFn:r=>`EBITDA ${compactMoney(r.ebitda??r.profit_before_income_tax,'VND')} VND (${fmt(r.ebitda_margin_pct??r.net_margin_pct)}%) · Biên EBT ${fmt(r.net_margin_pct)}% · Hao hụt ${compactMoney(r.shrink_loss,'VND')} VND`,note:'Tách bạch EBITDA vận hành (trước khấu hao) để chấm KPI Cửa hàng trưởng và EBT sau khấu hao khớp sổ cái.'}):rankedRevenueChart('Doanh thu thuần theo cửa hàng',sRows,'name','cửa hàng',10,{key:'sales_store',timeBadge:spanBadge,allowLimit:true});
 const combosCols=D.combos&&D.combos[0]&&('z_score'in D.combos[0])?['product_a','product_b','co_orders','expected_co_orders','support_pct','confidence_pct','lift_score','z_score','significance']:['product_a','product_b','co_orders','support_pct','confidence_pct','lift_score'];
 const combosHtml=(D.combos&&D.combos.length)?table('Phân tích giỏ hàng & Gợi ý Combo bán kèm (Market Basket — Kiểm định Siêu bội 2×2 & BH-FDR trên 6.000 đơn)',D.combos,'combos',combosCols,false):'';
 html+=periodPanel()+`<div class="section-heading"><h2>${secTitle}</h2><span>${secNote}</span></div>`+'<div class="grid sales-rank-grid">'+storePnlChart+donutChart('Cơ cấu doanh thu thuần theo kênh',cRows,'channel','net_sales',{key:'sales_channel',scale:1e6,unit:'triệu VND',timeBadge:spanBadge,showShare:true,entity:'kênh'})+'</div>'+rankedRevenueChart('Top sản phẩm theo doanh thu thuần',pRows,'name','sản phẩm',10,{key:'sales_prod',timeBadge:spanBadge,allowLimit:true})+(pnlRows.length?table('Báo cáo Lãi/Lỗ ròng đầy đủ theo cửa hàng (Tách bạch Store EBITDA & EBT)',pnlRows,'store_pnl',['store','net_sales','gross_profit','opex','payment_fees','shrink_loss','bad_debt','ebitda','ebitda_margin_pct','depreciation','profit_before_income_tax','net_margin_pct'],false):'')+combosHtml+table('Doanh thu & lãi gộp theo cửa hàng',sRows,'stores',null,true)+table('Hiệu quả từng kênh',cRows,'channels',null,true)+table('Sản phẩm bán tốt và biên lợi nhuận',pRows,'products',null,true);
}
if(active==='customers'){
 const custMasked=maskPiiRows(D.customers,'name');
 const buyers=custMasked.filter(r=>r.purchases>0),risk=buyers.filter(r=>r.recency_days>=60);
 const clvSum=D.clv_summary||{},vipRisk=maskPiiRows(D.vip_at_risk||[],'name');
 const recencyBuckets=[{label:'0–7 ngày',count:0,risk:0},{label:'8–30 ngày',count:0,risk:0},{label:'31–59 ngày',count:0,risk:0},{label:'60–89 ngày',count:0,risk:1},{label:'≥ 90 ngày',count:0,risk:2}];
 for(const r of buyers){const d=Number(r.recency_days||0);if(d<=7)recencyBuckets[0].count++;else if(d<=30)recencyBuckets[1].count++;else if(d<=59)recencyBuckets[2].count++;else if(d<=89)recencyBuckets[3].count++;else recencyBuckets[4].count++;}
 const snapDay=asOfDayVi;const spanFull=`${startVi} → ${snapDay}`;
 const custCols=['id','name','segment','clv_segment','purchases','net_spend','p_alive','pred_orders_90d','clv_90d','last_purchase','recency_days'];
 const chainNote=hasStoreFilter?`<p class="note"><b>Phạm vi dữ liệu CRM:</b> Tệp 20.000 khách hàng mua sắm đa kênh (POS, Online, B2B) trên toàn chuỗi nên được quản lý tập trung toàn hệ thống${piiMasked?' · Đã tự động ẩn danh PII':''}.</p>`:'';
 const bgp=clvSum.bgnbd_params;
 const clvSciHtml=bgp?`<div class="sci-note"><strong>Phương pháp luận Kinh tế lượng Khách hàng (BG/NBD & Gamma–Gamma):</strong> Ước lượng Hợp lý Cực đại có phạt L2 (L-BFGS-B) hội tụ trên tệp định danh với tham số thực nghiệm <code>r = ${fmt(bgp.r)}</code>, <code>α = ${fmt(bgp.alpha)} ngày</code> (phân phối Gamma của tốc độ mua lặp), <code>a = ${fmt(bgp.a)}</code>, <code>b = ${fmt(bgp.b)}</code> (phân phối Beta của xác suất rời bỏ sau mỗi đơn). Giá trị kỳ vọng mỗi đơn ước lượng độc lập qua phân phối Gamma–Gamma${clvSum.gamma_gamma_fitted?' (đã hội tụ)':''}.</div>`:'';
 html+=chainNote+cards([
  ['Khách định danh',D.customers.length,'Khách',`Xác suất còn mua TB: ${fmt(clvSum.mean_p_alive_pct||0)}%`],
  ['Chi tiêu kỳ vọng 90 ngày (CLV 90N)',Number(clvSum.predicted_90d_clv_total||0),'VND',`Dự kiến ~${fmt(Math.round(clvSum.predicted_90d_orders_total||0))} đơn lặp lại (BG/NBD)`],
  ['VIP Nóng cần gọi ngay (25–90 ngày)',Number(clvSum.hot_vip_at_risk_count??clvSum.vip_at_risk_count??0),'Khách VIP vừa ngắt mạch mua',`Tổng VIP suy giảm (gồm > 90 ngày): ${fmt(clvSum.vip_at_risk_count||0)}`],
  ['Doanh thu VIP Nóng rủi ro',Number(clvSum.hot_vip_revenue_at_risk??clvSum.vip_revenue_at_risk??0),'VND',`Tổng rủi ro toàn nhóm VIP: ${compactMoney(clvSum.vip_revenue_at_risk||0,'VND')} VND`]
 ])+clvSciHtml+'<div class="grid sales-rank-grid">'+donutChart('Phân bố thời gian chưa quay lại (Recency)',recencyBuckets,'label','count',{key:'cust_recency',scale:1,unit:'khách',sortDesc:false,limit:5,integerOnly:true,showShare:true,timeBadge:`Ảnh chụp tại ${snapDay}`,entity:'nhóm thời gian',colorFn:row=>row.risk===2?'#b85c45':row.risk===1?'#c79b4f':'#21735a',note:'Màu xanh: khách còn hoạt động (< 60 ngày) · Vàng/Đỏ: nhóm cần chăm sóc lại (≥ 60 ngày).'})+(vipRisk.length?rankedBarChart('Top Khách VIP Nóng có Doanh thu Rủi ro 90 ngày cao nhất (BG/NBD)',vipRisk,'name','revenue_at_risk',{key:'cust_vip_risk',scale:1e6,unit:'triệu VND',color:'#b85c45',limit:10,allowLimit:true,showShare:true,timeBadge:`Ưu tiên nhóm Nóng 25–90 ngày tại ${snapDay}`,entity:'khách VIP',detailFn:r=>`${r.risk_tier||''} · Chu kỳ cũ ~${fmt(r.avg_cycle_days||0)} ngày · Đã nghỉ ${r.recency_days} ngày`}):rankedBarChart('Top khách hàng theo giá trị mua thuần',buyers,'name','net_spend',{key:'cust_top',scale:1e6,unit:'triệu VND',limit:10,allowLimit:true,showShare:true,totalValue:sum(buyers,'net_spend'),timeBadge:`Lũy kế ${spanFull}`,entity:'khách hàng',detailFn:r=>`${r.purchases} đơn · ${r.recency_days} ngày chưa mua`}))+'</div>'+(vipRisk.length?table('Danh sách Khách VIP Nguy cơ Rời bỏ — Ưu tiên Nhóm Nóng (25–90 ngày) lên đầu',vipRisk,'vip_at_risk',['id','name','risk_tier','purchases','avg_cycle_days','recency_days','net_spend','p_alive','revenue_at_risk','recommended_action']):'')+table('Nhóm hành vi khách hàng',D.customer_groups,'customer_groups')+table('Giá trị vòng đời CLV & Xác suất còn mua toàn tệp khách hàng',custMasked,'customers',custCols)+table('Khách lâu chưa quay lại (≥ 60 ngày)',risk.sort((a,b)=>b.recency_days-a.recency_days),'customers',custCols,true);
}
if(active==='inventory'){
 const invRows=byStore(D.inventory||[]),agingRows=byStore(D.aging||[]),lotRows=byStore(D.lots||[]),rescueRows=byStore(D.expiry_rescue||[]),shrinkRows=byStore(D.shrinkage||[]),repRows=byStore(f.replenishment||[]);
 const storeInvMap=new Map();for(const r of invRows){const s=String(r.store||'—');storeInvMap.set(s,(storeInvMap.get(s)||0)+Number(r.value||0));}const storeInv=[...storeInvMap.entries()].map(([store,value])=>({store,value}));
 const snapDay=asOfDayVi;const spanFull=`${startVi} → ${snapDay}`;
 const expSum=D.expiry_summary||{};
 const risk7dVal=hasStoreFilter?sum(agingRows,'at_risk_7d_value'):Number(expSum.at_risk_7d_value||sum(agingRows,'at_risk_7d_value'));
 const risk7dLots=hasStoreFilter?sum(agingRows,'exp7_lots')+sum(agingRows,'expired_lots'):Number((expSum.exp7_lots||0)+(expSum.expired_lots||0));
 const poBudget=sum(repRows,'estimated_po_cost');
 const urgentRows=repRows.filter(r=>Number(r.suggested_units||0)>0&&(String(r.po_priority||'').startsWith('1.')||String(r.po_priority||'').startsWith('2.')));
 const urgentPoBudget=sum(urgentRows,'estimated_po_cost');
 const totalFee=sum(rescueRows,'transfer_fee');
 const rescueRisk14d=sum(rescueRows,'at_risk_value');
 html+=cards([
  ['Giá trị tồn hiện tại',sum(invRows,'value'),'VND',`${invRows.filter(r=>r.available<=0).length} vị trí hết tồn khả dụng`],
  ['Vốn hàng cận hạn ≤ 7 ngày',risk7dVal,'VND',`${fmt(risk7dLots)} lô toàn phạm vi (không cắt 500 dòng)`],
  ['Đơn mua khẩn cấp (≤ 7 ngày)',urgentPoBudget,'VND',`${fmt(urgentRows.length)} dòng cần đặt ngay · Tổng đơn mua định kỳ: ${compactMoney(poBudget,'VND')} VND`],
  ['Thu hồi ròng xử lý cận hạn (≤ 14 ngày)',sum(rescueRows,'expected_recovery'),'VND',`${fmt(rescueRows.length)} lô dư (vốn rủi ro ${compactMoney(rescueRisk14d,'VND')} VND, phí bảo ôn ${compactMoney(totalFee,'VND')} VND)`]
 ])+'<div class="sci-note"><strong>Mô hình Vận trù học Tồn kho Khả hoại (Perishable Newsvendor + FEFO):</strong> Phân vị tối ưu <code>q* = (p − c) / (p − c + h_lưu + c_hủy)</code> kết hợp phương sai gộp khi nhà cung cấp giao trễ <code>σ_L+R = √[(L_eff + R)σ_d² + μ_d²σ_L²]</code> và chặn trần bảo toàn hạn dùng <code>≤ 65% vòng đời</code>; điều chuyển bảo ôn nội thành (<code>180.000 VND/chuyến</code>) chỉ kích hoạt khi giá trị thu hồi ròng vượt phương án giảm giá tại chỗ.</div><div class="grid sales-rank-grid">'+rankedBarChart('Giá trị tồn kho theo cửa hàng / kho',storeInv,'store','value',{key:'inv_store',scale:1e6,unit:'triệu VND',limit:10,allowLimit:true,showShare:true,timeBadge:`Ảnh chụp tồn tại ${snapDay}`,entity:'kho / cửa hàng'})+(shrinkRows.length?rankedBarChart('Radar Hao hụt Tồn kho (Hủy hết hạn & Lệch kiểm kê) theo cửa hàng',shrinkRows,'store','total_shrink_loss',{key:'inv_shrink',scale:1e6,unit:'triệu VND',color:'#b85c45',limit:10,allowLimit:true,showShare:true,timeBadge:`Lũy kế ${spanFull}`,entity:'cửa hàng',detailFn:r=>`Tỷ lệ hao hụt ${fmt(r.shrink_rate_pct)}% DT · Tỷ lệ trả hàng ${fmt(r.return_rate_pct)}%`}):rankedBarChart('Sản phẩm thiếu hàng (mất cơ hội bán)',D.lost,'name','short_units',{key:'inv_lost',scale:1,unit:'đơn vị',color:'#b85c45',limit:10,allowLimit:true,integerOnly:true,showShare:true,timeBadge:`Lũy kế ${spanFull}`,entity:'sản phẩm',detailFn:r=>`${fmt(r.affected_orders)} đơn bị ảnh hưởng`}))+'</div>'
 +(rescueRows.length?table('Kế hoạch Xử lý Hàng Cận hạn: Luân chuyển Bảo ôn Liên Chi nhánh & Xả Tồn (≤ 14 ngày)',rescueRows,'expiry_rescue',['store','product','days_to_expiry','quantity','surplus_units','transfer_units','target_store','transfer_fee','markdown_pct','at_risk_value','expected_recovery','recommended_action']):'')
 +table('Gợi ý bổ sung hàng Newsvendor FEFO (Có tính Rủi ro giao trễ) — Ưu tiên sắp đứt kệ',repRows.filter(r=>Number(r.suggested_units||0)>0),'replenishment',['po_priority','store','product','supplier_name','supplier_late_pct','available','incoming','daily_units','cover_days','shelf_life_days','suggested_units','unit_cost','estimated_po_cost','policy_mode'])
 +(shrinkRows.length?table('Radar Kiểm soát Hao hụt Tồn kho & Trả hàng theo Cửa hàng',shrinkRows,'shrinkage',['store','net_sales','expiry_loss','stocktake_loss','total_shrink_loss','shrink_rate_pct','return_count','return_net','return_rate_pct'],true):'')
 +table('Tồn kho chi tiết theo sản phẩm / cửa hàng',invRows,'inventory',['store','product','available','incoming','sold_28d','shelf_life_days','unit_cost','value','purchase_multiple','supplier_name'],true)
 +table('Tuổi tồn & Định giá rủi ro hạn dùng — Toàn bộ lô',agingRows,'aging',['store','product','quantity','older_60d','expires_7d','expires_30d','at_risk_7d_value','at_risk_30d_value'],true)
 +table('500 Lô hàng có hạn dùng gần nhất',lotRows,'lots',['id','store','product','quantity','expires_on','days_to_expiry','age_days','unit_cost','lot_value'],true)
 +table('Cơ hội bán bị ảnh hưởng do thiếu hàng',D.lost,'lost',null,true);
}
if(active==='suppliers'){
 const lateRows=D.suppliers.map(r=>({name:r.name,late_completed_lines:r.late_completed_lines,completed_lines:r.completed_lines,late_pct:r.completed_lines>0?Number((r.late_completed_lines/r.completed_lines*100).toFixed(1)):0}));
 const snapDay=asOfDayVi;const spanFull=`${startVi} → ${snapDay}`;
 const supPo=D.supplier_po||[],supSum=D.supplier_po_summary||{};
 const supScopeNote=hasStoreFilter?'<p class="note"><b>Phạm vi Mua hàng & Công nợ AP:</b> Hợp đồng nhà cung cấp và đối soát công nợ phải trả được quản lý tập trung ở cấp Hội sở cho toàn bộ 10 chi nhánh.</p>':'';
 html+=supScopeNote+cards([
  ['Nhà cung cấp đang mua',D.suppliers.length,'Đơn vị',`${fmt(supSum.credit_hold_suppliers||0)} NCC có cảnh báo nợ quá hạn`],
  ['Công nợ phải trả NCC',sum(D.suppliers,'outstanding'),'VND',`Quá hạn: ${compactMoney(sum(D.suppliers,'overdue'),'VND')} VND`],
  ['PO Khẩn cấp gom theo NCC',Number(supSum.urgent_po_cost||0),'VND',`Tổng PO định kỳ: ${compactMoney(supSum.total_po_cost||0,'VND')} VND`],
  ['Dòng mua nhận đủ trễ',sum(D.suppliers,'late_completed_lines'),'Dòng mua','Đã đưa vào phương sai tồn an toàn Newsvendor']
 ])+'<div class="grid sales-rank-grid">'+stackedSupplierDebtChart('Công nợ phải trả theo nhà cung cấp',D.suppliers,{key:'sup_debt',timeBadge:`Ảnh chụp công nợ tại ${snapDay}`})+rankedBarChart('Tỷ lệ giao hàng trễ theo nhà cung cấp',lateRows,'name','late_pct',{key:'sup_late',scale:1,unit:'%',color:'#c79b4f',limit:10,allowLimit:true,timeBadge:`Lũy kế ${spanFull}`,entity:'nhà cung cấp',detailFn:r=>`${fmt(r.late_completed_lines)} / ${fmt(r.completed_lines)} dòng giao trễ`,note:'Tỷ lệ dòng mua nhận đủ nhưng trễ hạn trên tổng số dòng đã nhận đủ.'})+'</div>'+(supPo.length?table('Tổng hợp Đơn mua hàng (PO) theo Nhà cung cấp — Kiểm tra MOV (15 tr) & Cảnh báo Giữ đơn (Credit Hold)',supPo,'supplier_po',['supplier_name','store_count','sku_store_lines','urgent_lines','total_units','urgent_po_cost','total_po_cost','late_rate_pct','overdue_payable','terms_days','procurement_status']):'')+table('Chất lượng giao hàng và công nợ',D.suppliers,'suppliers')+table('Chứng từ phải trả nhà cung cấp',D.obligations.filter(r=>r.kind==='SUPPLIER').map(r=>({...r,direction:'Phải chi (-)',amount:Math.abs(Number(r.outstanding||0))})),'obligations',['kind','direction','id','due_at','amount']);
}
if(active==='cash'){
 if(isStoreMgr){
  html+='<div class="panel empty"><h2>Phân quyền Bảo mật Tài chính</h2><p>Tài khoản Cửa hàng trưởng không có quyền xem số dư ngân hàng trung tâm, khoản vay và dòng tiền toàn doanh nghiệp. Vui lòng chuyển sang vai trò Chủ doanh nghiệp hoặc CFO.</p></div>';
 }else{
  const cashflowSeries=monthlyCashflowSeries(D.cashflow);const obligationRows=D.obligations.map(r=>({kind:r.kind,direction:Number(r.outstanding||0)<0?'Dự kiến thu (+)':'Phải chi (-)',id:r.id,due_at:r.due_at,amount:Math.abs(Number(r.outstanding||0))}));
  const wc=D.working_capital,wcHist=D.working_capital_history||[];
  const wcCards=wc?cards([
   ['Chu kỳ chuyển đổi tiền mặt (CCC)',`${wc.ccc_days>0?'+':''}${fmt(wc.ccc_days)} ngày`,wc.status_label,wc.ccc_days<0?`Tự tài trợ vốn ~${compactMoney(wc.supplier_float_benefit,'VND')} VND`:`Vốn lưu động ròng ${compactMoney(wc.net_working_capital,'VND')} VND`,wc.ccc_days<0?'positive':''],
   ['DIO — Số ngày tồn kho bình quân',`${fmt(wc.dio_days)} ngày`,'Tồn kho / Giá vốn ngày',`Tồn kho sổ sách: ${compactMoney(wc.stock,'VND')} VND`],
   ['DSO — Số ngày thu tiền bình quân',`${fmt(wc.dso_days)} ngày`,'Phải thu / Doanh thu ngày',`Phải thu mở: ${compactMoney(wc.receivables,'VND')} VND`],
   ['DPO — Số ngày trả chậm NCC',`${fmt(wc.dpo_days)} ngày`,'Phải trả / Giá vốn ngày',`Công nợ AP: ${compactMoney(wc.payables,'VND')} VND`]
  ]):'';
  const cashScopeNote=hasStoreFilter?'<p class="note"><b>Phạm vi Ngân quỹ & Dòng tiền:</b> Tài khoản ngân hàng, hạn mức tín dụng và dòng tiền được quản lý tập trung (Cash Sweep) tại Hội sở cho toàn bộ 10 chi nhánh.</p>':'';
  const wcMathLine=wc?`<p class="note"><b>Đẳng thức Vốn lưu động & Tốc độ quay vòng (90 ngày đủ gần nhất):</b> Doanh thu TB <code>${compactMoney(wc.daily_sales_90d,'VND')} VND/ngày</code> · Giá vốn TB <code>${compactMoney(wc.daily_cogs_90d,'VND')} VND/ngày</code> · Vốn lưu động ròng <code>NWC = Tồn kho + Phải thu − Phải trả = ${wc.net_working_capital<0?'-':''}${compactMoney(Math.abs(wc.net_working_capital),'VND')} VND</code> (<code>CCC = ${fmt(wc.dio_days)} + ${fmt(wc.dso_days)} − ${fmt(wc.dpo_days)} = ${fmt(wc.ccc_days)} ngày</code>).</p>`:'<p class="note">Các khoản này giúp chủ doanh nghiệp và CFO đối chiếu chênh lệch giữa lợi nhuận kế toán, chu kỳ tiền mặt CCC và tiền thực có trong tài khoản.</p>';
  html+=cashScopeNote+cards([['Tiền sẵn dùng',l.bank+l.till_cash,'VND',Number(l.till_cash||0)===0?'Đã nộp quỹ cuối ngày về NH (Cash Sweep)':'Tiền quỹ + ngân hàng'],['Tiền chờ đối soát',l.pending_settlement,'VND','Thẻ / ví / sàn chưa giải ngân'],['Phải thu khách hàng',sum(D.receivables,'outstanding'),'VND','Công nợ hóa đơn mở'],['Dư nợ vay',l.loan_principal,'VND',Number(l.loan_principal||0)===0?'Không phát sinh nợ vay tín dụng':'Dư nợ gốc vay ngân hàng']])+wcCards+'<div class="panel"><h2>Tiền nằm ở đâu? & Cấu trúc Thanh khoản</h2><p>Ngân hàng: <b>'+money(l.bank)+' VND</b> · Quỹ tại quầy: <b>'+money(l.till_cash)+' VND</b> (kết chuyển cuối ngày về ngân hàng) · Hàng tồn: <b>'+money(sum(D.inventory,'value'))+' VND</b> · Phải thu: <b>'+money(sum(D.receivables,'outstanding'))+' VND</b> · Chờ đối soát: <b>'+money(l.pending_settlement)+' VND</b>.</p>'+wcMathLine+'</div>'+chart('Dòng tiền thuần theo hoạt động từng tháng',cashflowSeries,'month',['operating','investing','financing'],['Vận hành','Đầu tư','Tài chính'],1e6,'tr',{key:'cash_flow',allowWindow:cashflowSeries.length>8,defaultMode:'line',note:D.notes.cashflow})+(wcHist.length?table('Diễn biến Vốn lưu động & Chu kỳ chuyển đổi tiền mặt (CCC = DIO + DSO − DPO) 12 tháng gần nhất',wcHist,'working_capital',['month','dio_days','dso_days','dpo_days','ccc_days','stock','receivables','payables','net_working_capital'],true):'')+table('Lưu chuyển tiền theo hoạt động',D.cashflow,'cashflow')+table('Công nợ khách hàng',maskPiiRows(D.receivables,'customer'),'receivables')+table('Toàn bộ nghĩa vụ thu / chi đã biết',obligationRows,'obligations',['kind','direction','id','due_at','amount']);
 }
}
if(active==='forecast'){const tNames={revenue:'Doanh thu',units:'Lượng bán',orders:'Số đơn',cash_in:'Tiền thu',cash_out:'Tiền chi'},mNames={seasonal_naive:'Lặp tuần trước',weekday_mean:'TB theo thứ',weighted_weekday:'TB thứ có trọng số',weekday_trend:'Xu hướng thứ giảm dần',holt_winters_damped:'Holt-Winters giảm dần',seasonal_yoy_weekday:'Thứ theo mùa vụ năm',auto_ets_damped:'Auto-ETS giảm dần',croston_sba:'Croston-SBA (ngắt quãng)',monthday_hybrid:'Lai ngày trong tháng',adaptive_ensemble:'Tổ hợp thích nghi',evaluated:'Đã kiểm định'},pct=v=>v==null?'—':fmt(v*100)+'%',evalRows=Object.entries(f.models||{}).map(([target,m])=>({target:tNames[target]||target,model:mNames[m.model]||m.model,training_days:m.metrics.training_days,holdout_days:m.metrics.holdout_days,mae:m.metrics.mae,rmse:m.metrics.rmse,wape:pct(m.metrics.wape),smape:pct(m.metrics.smape),naive_wape:pct(m.metrics.naive_wape),bias_pct:m.metrics.bias_pct==null?'—':fmt(m.metrics.bias_pct)+'%',status:mNames[m.metrics.status]||m.metrics.status})),candRows=Object.entries(f.models||{}).flatMap(([target,m])=>m.candidates.map(c=>({target:tNames[target]||target,model:mNames[c.model]||c.model,mae:c.mae,rmse:c.rmse,wape:pct(c.wape),smape:pct(c.smape),bias_pct:c.bias_pct==null?'—':fmt(c.bias_pct)+'%'})));const m=f.metrics,coverage=m.holdout_interval_coverage,aciCov=m.aci_coverage;const completeEnd=String(D.as_of).slice(0,10);const completeHist=(D.daily||[]).filter(r=>String(r.day).slice(0,10)<completeEnd);const cashBadge=f.cash.length?`Chân trời: ${formatChartDate(f.cash[0].ending,'day')} → ${formatChartDate(f.cash.at(-1).ending,'day')} (${f.cash.length} tuần)`:'Kế hoạch 13 tuần';const repScoped=byStore(f.replenishment||[]);const mhRows=(D.model_health||[]).map(r=>({...r,selected_model:mNames[r.selected_model]||r.selected_model})),mhSum=D.model_health_summary||{};const lockText=String(mhSum.holdout_lock_status||'Đã khóa kiểm chứng').replace(/\b(\d{4})-(\d{2})-(\d{2})\b/g,'$3/$2/$1');const fcScopeNote=hasStoreFilter?`<p class="note"><b>Phạm vi Dự báo & Đặt hàng:</b> Mô hình chuỗi thời gian vĩ mô huấn luyện trên toàn hệ thống; danh sách Gợi ý bổ sung hàng Newsvendor FEFO và Cứu cận hạn đã được lọc riêng cho <b>${esc(execStore)}</b>.</p>`:'';const ensComp=(m.ensemble_components||[]).map(c=>`${mNames[c.model]||c.model} (${fmt(c.weight*100)}%)`).join(' · ');
const asymCovTxt=m.asym_holdout_interval_coverage!=null?` · Bao phủ dải bất đối xứng đơn điệu: <code>${fmt(m.asym_holdout_interval_coverage*100)}%</code>`:'';
const fcSciNote=`<div class="sci-note"><strong>Hiệu chuẩn Conformal Hữu hạn Mẫu & Thích nghi Trực tuyến (Split-Conformal + Gibbs–Candès ACI):</strong> Bậc lượng tử hữu hạn mẫu <code>⌈(n + 1)(1 − α)⌉ / n</code> trên <code>n = ${fmt(m.interval_calibration_observations||0)}</code> phần dư walk-forward độc lập (ép đơn điệu không giảm theo tuần chân trời${asymCovTxt}); tham số thích nghi trực tuyến ACI hội tụ tại <code>α_T = ${fmt(m.aci_final_alpha??0.1)}</code> (khởi tạo <code>α₀ = 0,10</code>, bước học <code>γ = 0,05</code>).${ensComp?` Trọng số tổ hợp nghịch đảo bình phương MAE validation: ${esc(ensComp)}.`:''}</div>`;
html+=fcScopeNote+cards([['Ngày lịch sử hoàn chỉnh',f.metrics.training_days,'Ngày',lockText],['Giai đoạn đánh giá',f.metrics.holdout_days,'Ngày cuối, tách khỏi huấn luyện',mhSum.overall_sla||'Giám sát chuẩn vận hành'],['Sai số WAPE',f.metrics.wape==null?'Chưa đủ dữ liệu':fmt(f.metrics.wape*100)+'%','Càng thấp càng tốt'],['WAPE mốc tuần trước',f.metrics.naive_wape==null?'Chưa đủ dữ liệu':fmt(f.metrics.naive_wape*100)+'%','Mốc đối chiếu cơ sở']])+cards([['Độ bao phủ thực tế của dải 90% (Holdout)',coverage==null?'Chưa đủ dữ liệu':fmt(coverage*100)+'%','Kiểm chứng độc lập',`${m.holdout_interval_days}/${m.holdout_days} ngày`],['Độ bao phủ thích nghi (ACI)',aciCov==null?'Chưa đủ dữ liệu':fmt(aciCov*100)+'%','Mục tiêu ~90%','Hiệu chỉnh trực tuyến theo thời gian'],['Ngân sách mua hàng bổ sung đề xuất',sum(repScoped,'estimated_po_cost'),'VND',`${fmt(repScoped.filter(r=>r.suggested_units>0).length)} dòng đặt hàng Newsvendor FEFO`],['Vốn cận hạn cứu được ròng',sum(byStore(D.expiry_rescue||[]),'expected_recovery'),'VND','Đã trừ phí vận chuyển bảo ôn nội bộ']])+fcSciNote+renderWhatIfPanel(f,l)+(mhRows.length?table(`Giám sát Sức khỏe và Hiệu chuẩn Mô hình Vận hành (${mhSum.healthy_pipelines||0}/${mhSum.total_pipelines||mhRows.length} luồng đạt chuẩn · ${lockText})`,mhRows,'model_health',['pipeline_target','selected_model','wape_pct','naive_wape_pct','skill_gain_pct','bias_pct','cqr_coverage_pct','aci_coverage_pct','sla_status']):'')+forecastBandChart('Dự báo doanh thu 28 ngày',f.sales,completeHist,{key:'fc_sales28'})+table('Chi tiết dự báo doanh thu',f.sales,null,null,true)+(!isStoreMgr?chart('Ba kịch bản số dư tiền 13 tuần',f.cash,'ending',['known_balance','trend_balance','stress_balance'],['Nghĩa vụ đã biết','Ngoại suy lịch sử','Kịch bản căng thẳng'],1e9,'tỷ VND',{key:'fc_cash13',modes:[['line','Đường'],['area','Vùng'],['bar','Cột']],timeBadge:cashBadge,summaryFn:(rows,sc,cu)=>{const minStress=Math.min(...rows.map(r=>Number(r.stress_balance||0)));const endTrend=Number(rows.at(-1)?.trend_balance||0);return `<span>Chân trời: <b>${rows.length} tuần</b></span><span>Đáy căng thẳng: <b class="${minStress<0?'negative':''}">${esc(fmt(minStress/sc.scale))} ${esc(cu)}</b></span><span>Cuối tuần ${rows.length} (Xu hướng): <b class="${endTrend<0?'negative':''}">${esc(fmt(endTrend/sc.scale))} ${esc(cu)}</b></span>`;}})+table('Kế hoạch dòng tiền 13 tuần',f.cash,null,null,true):'')+table('Gợi ý bổ sung hàng (Newsvendor có Trần Hạn Dùng FEFO & Rủi ro giao trễ — Ưu tiên sắp đứt kệ)',repScoped,'replenishment',['po_priority','store','product','supplier_name','supplier_late_pct','available','incoming','daily_units','cover_days','shelf_life_days','suggested_units','unit_cost','estimated_po_cost','policy_mode'])+table('Độ bao phủ dải dự báo theo tuần chân trời',f.metrics.interval_by_lead_week||[],null,null,true)+table('Đánh giá mô hình trên giai đoạn chưa dùng để chọn',evalRows)+table('So sánh mô hình trên các cửa sổ chọn mô hình',candRows,'',null,true)+`<div class="panel"><h2>Giả định và cách đọc</h2>${f.notes.map(n=>'<p class="note">'+esc(n)+'</p>').join('')}<p class="note"><b>Phạm vi ngày:</b> Dự báo doanh thu và lượng bán bắt đầu từ mốc dữ liệu ${esc(asOfDayVi)}; ngày này có thể chưa hoàn chỉnh và không được dùng để huấn luyện. Kế hoạch dòng tiền bắt đầu từ ngày tiếp theo.</p></div>`+mlForecast()}
if(active==='assistant'){html+=`<div class="panel"><div class="assistant-head"><div><h2>Hỏi dữ liệu bằng tiếng Việt</h2><p><b>${esc(D.ai_mode)}</b></p></div><div class="assistant-actions"><a class="btn-chat-full" href="./chat.html">✧ Mở không gian /chat đầy đủ ↗</a><button type="button" onclick="resetAssistantSession()">Hội thoại mới</button></div></div><p>Hỏi bằng tiếng Việt → 24 công cụ phân tích đơn định hoặc truy vấn SQL chỉ đọc (xác nhận 2 bước), giữ ngữ cảnh nhiều lượt, dự báo, CLV khách hàng, gom đơn mua theo nhà cung cấp, chu kỳ tiền mặt CCC hoặc xử lý hàng cận hạn.</p><form id="ask" class="question"><input id="question" aria-label="Câu hỏi" placeholder="Doanh thu tháng 10/2026 theo cửa hàng và kênh?" maxlength="1000" required><button>Hỏi trợ lý</button></form><div class="assistant-controls"><label><input type="checkbox" id="assistant-confirm" ${assistantConfirmMode?'checked':''}> Xác nhận SQL trước khi chạy (2 bước)</label><small id="assistant-session-label">Phiên: ${esc(assistantSessionId)}</small></div><div class="chips">${['Gom đơn PO theo nhà cung cấp','Chu kỳ chuyển đổi tiền mặt CCC','Khách VIP nào có nguy cơ rời bỏ theo BG/NBD?','Kế hoạch luân chuyển và xả hàng cận hạn','Sức khỏe mô hình dự báo','Cửa hàng nào hao hụt kho cao nhất?','Gợi ý combo sản phẩm hay mua kèm','Lãi lỗ tháng 10/2026 theo cửa hàng'].map(q=>`<button type="button" class="example">${esc(q)}</button>`).join('')}</div><div id="answer"></div><div id="assistant-briefing" class="assistant-briefing"></div></div>`}
// Note: archive mlForecast rendered inside collapsible details below operational forecast
if(active==='forecast'){/* holdout & ACI cards already rendered cleanly above */}
$('#content').innerHTML=html;bindPeriod();bindCharts();if(active==='overview'){loadBriefingInto('#overview-briefing');loadDecisionLedger();}if(active==='assistant'){$('#ask').onsubmit=e=>{e.preventDefault();ask()};const cBox=$('#assistant-confirm');if(cBox)cBox.onchange=()=>{assistantConfirmMode=Boolean(cBox.checked)};document.querySelectorAll('.example').forEach(b=>b.onclick=()=>{$('#question').value=b.textContent;ask()});loadBriefingInto('#assistant-briefing');}}

let assistantSessionId='dash-'+Math.random().toString(36).slice(2,10);
let assistantConfirmMode=true;
let briefingCache={as_of:'',data:null};
let activeBriefingModalId=null;
let briefingHistoryFilter='all';
let briefingHistoryMem=[];
const BRIEFING_HISTORY_KEY='retail_briefing_history_v1';
const briefingMemDismissed=new Map();
let pendingSqlPrep=null;
let lastAssistantRows=[];
function briefingStorageKey(asOf){return 'retail_briefing_dismissed_'+(asOf||'default');}
function formatSeenStampVi(dt){
 try{return new Intl.DateTimeFormat('vi-VN',{day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit',timeZone:'Asia/Ho_Chi_Minh'}).format(dt);}catch{return 'vừa xong';}
}
function getDismissedIds(asOf){
 const key=briefingStorageKey(asOf);
 const mem=briefingMemDismissed.get(key)||new Set();
 try{
  if(typeof localStorage!=='undefined'&&localStorage){
   const raw=localStorage.getItem(key);
   if(raw){
    const arr=JSON.parse(raw);
    if(Array.isArray(arr))arr.forEach(id=>mem.add(String(id)));
   }
  }
 }catch{}
 briefingMemDismissed.set(key,mem);
 return mem;
}
function saveDismissedIds(asOf,setObj){
 const key=briefingStorageKey(asOf);
 briefingMemDismissed.set(key,setObj);
 try{
  if(typeof localStorage!=='undefined'&&localStorage){
   localStorage.setItem(key,JSON.stringify([...setObj]));
  }
 }catch{}
}
function dismissBriefingId(asOf,id){
 if(!id)return;
 const setObj=getDismissedIds(asOf);
 setObj.add(String(id));
 saveDismissedIds(asOf,setObj);
}
function unDismissBriefingId(asOf,id){
 if(!id)return;
 const setObj=getDismissedIds(asOf);
 setObj.delete(String(id));
 saveDismissedIds(asOf,setObj);
}
function restoreBriefing(asOf){
 const key=briefingStorageKey(asOf);
 briefingMemDismissed.set(key,new Set());
 try{
  if(typeof localStorage!=='undefined'&&localStorage)localStorage.removeItem(key);
 }catch{}
}
function getBriefingHistory(){
 try{
  if(typeof localStorage!=='undefined'&&localStorage){
   const raw=localStorage.getItem(BRIEFING_HISTORY_KEY);
   if(raw){
    const parsed=JSON.parse(raw);
    if(Array.isArray(parsed)){briefingHistoryMem=parsed;return parsed;}
   }
  }
 }catch{}
 return [...briefingHistoryMem];
}
function saveBriefingHistory(list){
 const trimmed=Array.isArray(list)?list.slice(0,100):[];
 briefingHistoryMem=trimmed;
 try{
  if(typeof localStorage!=='undefined'&&localStorage){
   localStorage.setItem(BRIEFING_HISTORY_KEY,JSON.stringify(trimmed));
  }
 }catch{}
}
function recordBriefingHistory(b,it,actionLabel){
 if(!b||!it||!it.id)return;
 const uid=`${b.as_of||'default'}|${it.id}`;
 const now=new Date();
 const entry={
  uid,
  id:String(it.id),
  as_of:b.as_of||'',
  as_of_display:b.as_of_display||(b.as_of?formatChartDate(b.as_of,'day'):'—'),
  title:it.title||it.metric||'Thông báo',
  severity:it.severity||'info',
  severity_label:it.severity_label||'Thông tin',
  kpi_value:it.kpi_value||'',
  kpi_sublabel:it.kpi_sublabel||'',
  summary:it.summary||it.detail||it.value||'',
  details:Array.isArray(it.details)?it.details:[],
  target_tab:it.target_tab||null,
  target_tab_label:it.target_tab_label||'',
  action_question:it.action_question||null,
  data_note:b.data_note||'',
  seen_at:now.toISOString(),
  seen_at_display:formatSeenStampVi(now),
  action:actionLabel||'Đã xem',
 };
 const existing=getBriefingHistory().filter(x=>x&&x.uid!==uid);
 existing.unshift(entry);
 saveBriefingHistory(existing);
}
function clearBriefingHistory(){
 briefingHistoryMem=[];
 try{
  if(typeof localStorage!=='undefined'&&localStorage)localStorage.removeItem(BRIEFING_HISTORY_KEY);
 }catch{}
}
function refreshBriefingViews(){
 const b=briefingCache.data;
 if(!b)return;
 ['#overview-briefing','#assistant-briefing'].forEach(sel=>{
  const el=$(sel);
  if(el&&typeof el==='object'&&'innerHTML'in el)el.innerHTML=renderBriefingPanel(b);
 });
}
function renderBriefingDetails(it){
 if(!Array.isArray(it.details)||!it.details.length)return '';
 const rows=it.details.map(row=>{
  if(it.id==='inventory'){
   const avail=Number(row.available||0),inc=Number(row.incoming||0);
   const cov=(row.effective_cover_days!=null?row.effective_cover_days:row.cover_days);
   const covTxt=cov==null?'chưa rõ':`${fmt(cov)} ngày`;
   return `<div class="briefing-detail-row"><b>${esc(row.product)}</b> · ${esc(row.store)}<span>Tồn ${fmt(avail)} · Về ${fmt(inc)} · Phủ ${esc(covTxt)} · Gợi ý +${fmt(row.suggested_units||0)}</span></div>`;
  }
  if(it.id==='expiry'){
   const dte=Number(row.days_to_expiry);
   const dteTxt=dte<0?`Quá hạn ${fmt(Math.abs(dte))} ngày`:dte===0?'Hết hạn hôm nay':`Còn ${fmt(dte)} ngày`;
   const valTxt=Number(row.lot_value||0)>0?` · Vốn ${compactMoney(row.lot_value,'VND')} VND`:'';
   return `<div class="briefing-detail-row"><b>${esc(row.product)}</b> · ${esc(row.store)}<span>SL ${fmt(row.quantity||0)}${esc(valTxt)} · ${esc(dteTxt)} (${esc(row.expires_on_display||formatChartDate(row.expires_on,'day'))})</span></div>`;
  }
  if(it.id==='suppliers'){
   const overdueTxt=Number(row.overdue||0)>0?`Quá hạn ${compactMoney(row.overdue,'VND')} VND`:'Quá hạn 0 VND';
   return `<div class="briefing-detail-row"><b>${esc(row.name)}</b><span>${esc(overdueTxt)} · Mở trễ ${fmt(row.overdue_open_lines||0)} dòng · Giao trễ ${fmt(row.late_rate_pct||0)}%</span></div>`;
  }
  if(it.id==='anomalies'){
   const chg=row.change_pct==null?'—':`${Number(row.change_pct)>0?'+':''}${fmt(row.change_pct)}%`;
   return `<div class="briefing-detail-row"><b>${esc(row.day_display||formatChartDate(row.day,'day'))}</b><span>Thực tế ${compactMoney(row.actual,'VND')} VND vs TB ${compactMoney(row.baseline,'VND')} VND (${esc(chg)})</span></div>`;
  }
  if(it.id==='customers'){
   const nm=piiMasked?maskPiiName(row.name):row.name;
   return `<div class="briefing-detail-row"><b>${esc(nm)}</b> · ${esc(row.risk_tier||'VIP')}<span>Ngưng ${fmt(row.recency_days||0)} ngày (chu kỳ cũ ~${fmt(row.avg_cycle_days||0)} ngày) · Rủi ro ${compactMoney(row.revenue_at_risk||0,'VND')} VND</span></div>`;
  }
  return '';
 }).filter(Boolean).join('');
 return rows?`<div class="briefing-details">${rows}</div>`:'';
}
function sortedBriefingItems(b){
 const order={critical:0,warning:1,info:2,ok:3};
 return [...(Array.isArray(b?.items)?b.items:[]),...(Array.isArray(b?.risk_items)?b.risk_items:[])]
  .sort((a,c)=>(order[a.severity||'info']??9)-(order[c.severity||'info']??9));
}
function renderBriefingPanel(b){
 const allCards=sortedBriefingItems(b);
 if(!allCards.length)return '';
 const dismissed=getDismissedIds(b.as_of);
 const unread=allCards.filter(it=>!dismissed.has(String(it.id)));
 const stamp=b.as_of_display||(b.as_of?formatChartDate(b.as_of,'day'):'—');
 const histCount=getBriefingHistory().length;
 const histBtn=`<button type="button" class="briefing-link-btn" onclick="openBriefingHistoryModal()">🕒 Lịch sử${histCount?` (${histCount})`:''}</button>`;
 if(!unread.length){
  return `<div class="briefing-done-bar"><span>✓ Đã xem hết thông báo vận hành (${esc(stamp)})</span><div class="briefing-head-actions">${histBtn}<button type="button" class="briefing-link-btn" onclick="restoreBriefingAndRender()">Xem lại (${allCards.length})</button></div></div>`;
 }
 const listHtml=unread.map(it=>{
  const sev=it.severity||'info';
  return `<button type="button" class="briefing-notif" data-severity="${esc(sev)}" data-id="${esc(it.id)}" onclick="openBriefingModal(this.dataset.id)"><span class="briefing-pill" data-severity="${esc(sev)}">${esc(it.severity_label||'Thông tin')}</span><span class="briefing-notif-title">${esc(it.title||it.metric||'Chỉ số')}</span>${it.kpi_value?`<b class="briefing-notif-kpi">${esc(it.kpi_value)}</b>`:''}<span class="briefing-notif-arrow" aria-hidden="true">Xem ›</span></button>`;
 }).join('');
 return `<div class="briefing-strip"><div class="briefing-strip-head"><div class="briefing-title-row"><span aria-hidden="true">🔔</span><strong>Thông báo vận hành (${unread.length})</strong><small class="briefing-stamp">Mốc ${esc(stamp)}</small></div><div class="briefing-head-actions">${histBtn}<button type="button" class="briefing-link-btn" onclick="dismissAllBriefingAndRender()">Đã xem tất cả</button></div></div><div class="briefing-notif-list">${listHtml}</div></div>`;
}
function renderBriefingModalHtml(b,it,isHistory=false){
 const sev=it.severity||'info';
 const stamp=it.as_of_display||b?.as_of_display||(b?.as_of?formatChartDate(b.as_of,'day'):'—');
 const kpiBlock=it.kpi_value?`<div class="briefing-kpi">${esc(it.kpi_value)}</div><div class="briefing-kpi-sub">${esc(it.kpi_sublabel||'')}</div>`:'';
 const seenLine=isHistory&&it.seen_at_display?` · ${esc(it.action||'Đã xem')} lúc ${esc(it.seen_at_display)}`:'';
 const actTab=it.target_tab?`<button type="button" class="briefing-act-btn" data-id="${esc(it.id)}" data-tab="${esc(it.target_tab)}" onclick="${isHistory?'closeBriefingModal(false);navigate(this.dataset.tab)':'completeBriefingAndNavigate(this.dataset.id,this.dataset.tab)'}">Xem ${esc(it.target_tab_label||'chi tiết')} →</button>`:'';
 const actAsk=it.action_question?`<button type="button" class="briefing-act-btn secondary" data-id="${esc(it.id)}" data-question="${esc(it.action_question)}" onclick="${isHistory?'closeBriefingModal(false);askFromBriefing(this.dataset.question)':'completeBriefingAndAsk(this.dataset.id,this.dataset.question)'}">Hỏi trợ lý</button>`:'';
 const actionsHtml=isHistory
  ?`<button type="button" class="briefing-act-btn" onclick="closeBriefingModal(false);openBriefingHistoryModal()">← Quay lại lịch sử</button>${actTab}${actAsk}<button type="button" class="briefing-done-btn" onclick="closeBriefingModal(false)">Đóng</button>`
  :`<button type="button" class="briefing-done-btn" onclick="closeBriefingModal(true)">✓ Đã xem — Đóng</button>${actTab}${actAsk}`;
 return `<div class="briefing-modal" data-severity="${esc(sev)}" role="dialog" aria-modal="true" aria-labelledby="briefing-modal-title"><div class="briefing-modal-head"><div class="briefing-title-row"><span class="briefing-pill" data-severity="${esc(sev)}">${esc(it.severity_label||'Thông tin')}</span><h3 id="briefing-modal-title">${esc(it.title||it.metric||'Thông báo')}</h3></div><button type="button" class="briefing-modal-x" aria-label="Đóng thông báo" onclick="closeBriefingModal(${!isHistory})">✕</button></div><small class="briefing-stamp">Mốc dữ liệu: ${esc(stamp)}${seenLine}</small>${kpiBlock}<p class="briefing-summary">${esc(it.summary||it.detail||it.value||'')}</p>${renderBriefingDetails(it)}${(it.data_note||b?.data_note)?`<p class="briefing-foot">${esc(it.data_note||b.data_note)}</p>`:''}<div class="briefing-modal-actions">${actionsHtml}</div></div>`;
}
function renderBriefingHistoryModalHtml(filter){
 const all=getBriefingHistory();
 const f=filter||'all';
 const filtered=f==='all'?all:all.filter(x=>x.severity===f);
 const b=briefingCache.data;
 const curDismissed=b?getDismissedIds(b.as_of):new Set();
 const filters=[['all','Tất cả'],['critical','Khẩn cấp'],['warning','Cần theo dõi'],['ok','Ổn định']];
 const filterBar=`<div class="briefing-filter-bar">${filters.map(([k,lbl])=>{const cnt=k==='all'?all.length:all.filter(x=>x.severity===k).length;return `<button type="button" class="briefing-filter-btn ${f===k?'active':''}" onclick="openBriefingHistoryModal('${k}')">${lbl} (${cnt})</button>`;}).join('')}</div>`;
 const rowsHtml=filtered.length
  ?`<div class="briefing-history-list">${filtered.map(entry=>{
     const canRestore=Boolean(b&&entry.as_of===b.as_of&&curDismissed.has(String(entry.id)));
     const restoreBtn=canRestore?`<button type="button" class="briefing-act-btn" data-id="${esc(entry.id)}" onclick="restoreSingleBriefingItem(this.dataset.id)">Hiện lại</button>`:'';
     return `<div class="briefing-history-row" data-severity="${esc(entry.severity||'info')}"><div class="briefing-history-main"><div class="briefing-title-row"><span class="briefing-pill" data-severity="${esc(entry.severity||'info')}">${esc(entry.severity_label||'Thông tin')}</span><strong>${esc(entry.title)}</strong>${entry.kpi_value?`<b class="briefing-notif-kpi">${esc(entry.kpi_value)}</b>`:''}</div><small class="briefing-history-meta">${esc(entry.action||'Đã xem')} lúc ${esc(entry.seen_at_display||'—')} · Mốc ${esc(entry.as_of_display||'—')}</small></div><div class="briefing-history-actions"><button type="button" class="briefing-act-btn secondary" data-uid="${esc(entry.uid)}" onclick="openHistoryDetailModal(this.dataset.uid)">Xem chi tiết</button>${restoreBtn}</div></div>`;
    }).join('')}</div>`
  :`<p class="briefing-empty-history">${all.length?'Không có thông báo nào trong nhóm trạng thái này.':'Chưa có lịch sử thông báo. Khi bạn xem hoặc đóng thông báo, hệ thống sẽ tự lưu tại đây.'}</p>`;
 const clearBtn=all.length?`<button type="button" class="briefing-link-btn" onclick="clearBriefingHistoryAndRender()">Xóa lịch sử</button>`:'';
 return `<div class="briefing-modal briefing-history-modal" role="dialog" aria-modal="true" aria-labelledby="briefing-history-title"><div class="briefing-modal-head"><div class="briefing-title-row"><span aria-hidden="true">🕒</span><h3 id="briefing-history-title">Lịch sử thông báo vận hành</h3></div><div class="briefing-head-actions">${clearBtn}<button type="button" class="briefing-modal-x" aria-label="Đóng lịch sử" onclick="closeBriefingHistoryModal()">✕</button></div></div>${filterBar}${rowsHtml}<div class="briefing-modal-actions"><button type="button" class="briefing-done-btn" onclick="closeBriefingHistoryModal()">Đóng</button></div></div>`;
}
window.openBriefingHistoryModal=(filter=briefingHistoryFilter||'all')=>{
 briefingHistoryFilter=filter||'all';
 closeBriefingModal(false);
 if(typeof document==='undefined'||!document.body)return;
 let backdrop=document.querySelector('#briefing-history-modal');
 if(!backdrop&&typeof document.createElement==='function'){
  backdrop=document.createElement('div');
  backdrop.id='briefing-history-modal';
  backdrop.className='briefing-modal-backdrop';
  backdrop.onclick=e=>{if(e.target===backdrop)closeBriefingHistoryModal();};
  document.body.appendChild(backdrop);
 }
 if(backdrop)backdrop.innerHTML=renderBriefingHistoryModalHtml(briefingHistoryFilter);
};
window.closeBriefingHistoryModal=()=>{
 if(typeof document!=='undefined'){
  const backdrop=document.querySelector('#briefing-history-modal');
  if(backdrop&&typeof backdrop.remove==='function')backdrop.remove();
 }
};
window.openHistoryDetailModal=uid=>{
 const entry=getBriefingHistory().find(x=>x.uid===uid);
 if(!entry)return;
 closeBriefingHistoryModal();
 activeBriefingModalId=null;
 if(typeof document==='undefined'||!document.body)return;
 let backdrop=document.querySelector('#briefing-modal');
 if(!backdrop&&typeof document.createElement==='function'){
  backdrop=document.createElement('div');
  backdrop.id='briefing-modal';
  backdrop.className='briefing-modal-backdrop';
  backdrop.onclick=e=>{if(e.target===backdrop)closeBriefingModal(false);};
  document.body.appendChild(backdrop);
 }
 if(backdrop)backdrop.innerHTML=renderBriefingModalHtml(briefingCache.data,entry,true);
};
window.clearBriefingHistoryAndRender=()=>{
 clearBriefingHistory();
 refreshBriefingViews();
 const modal=document.querySelector('#briefing-history-modal');
 if(modal)modal.innerHTML=renderBriefingHistoryModalHtml('all');
};
window.restoreSingleBriefingItem=id=>{
 const b=briefingCache.data;if(!b||!id)return;
 unDismissBriefingId(b.as_of,id);
 refreshBriefingViews();
 const modal=document.querySelector('#briefing-history-modal');
 if(modal)modal.innerHTML=renderBriefingHistoryModalHtml(briefingHistoryFilter);
};
window.openBriefingModal=id=>{
 const b=briefingCache.data;if(!b)return;
 const it=sortedBriefingItems(b).find(x=>String(x.id)===String(id));
 if(!it)return;
 closeBriefingHistoryModal();
 activeBriefingModalId=String(it.id);
 if(typeof document==='undefined'||!document.body)return;
 let backdrop=document.querySelector('#briefing-modal');
 if(!backdrop&&typeof document.createElement==='function'){
  backdrop=document.createElement('div');
  backdrop.id='briefing-modal';
  backdrop.className='briefing-modal-backdrop';
  backdrop.onclick=e=>{if(e.target===backdrop)closeBriefingModal(true);};
  document.body.appendChild(backdrop);
 }
 if(backdrop)backdrop.innerHTML=renderBriefingModalHtml(b,it,false);
};
window.closeBriefingModal=(markSeen=true)=>{
 const prevId=activeBriefingModalId;
 activeBriefingModalId=null;
 if(typeof document!=='undefined'){
  const backdrop=document.querySelector('#briefing-modal');
  if(backdrop&&typeof backdrop.remove==='function')backdrop.remove();
 }
 if(markSeen&&prevId&&briefingCache.data){
  const it=sortedBriefingItems(briefingCache.data).find(x=>String(x.id)===String(prevId));
  if(it)recordBriefingHistory(briefingCache.data,it,'Đã xem');
  dismissBriefingId(briefingCache.data.as_of,prevId);
  refreshBriefingViews();
 }
};
window.dismissAllBriefingAndRender=()=>{
 const b=briefingCache.data;if(!b)return;
 const setObj=getDismissedIds(b.as_of);
 const unread=sortedBriefingItems(b).filter(it=>!setObj.has(String(it.id)));
 [...unread].reverse().forEach(it=>{
  recordBriefingHistory(b,it,'Đã xem tất cả');
  setObj.add(String(it.id));
 });
 saveDismissedIds(b.as_of,setObj);
 refreshBriefingViews();
};
window.restoreBriefingAndRender=()=>{
 const b=briefingCache.data;if(!b)return;
 restoreBriefing(b.as_of);
 refreshBriefingViews();
};
window.completeBriefingAndNavigate=(id,tab)=>{
 const b=briefingCache.data;
 if(b&&id){
  const it=sortedBriefingItems(b).find(x=>String(x.id)===String(id));
  if(it)recordBriefingHistory(b,it,'Đã mở tab');
  dismissBriefingId(b.as_of,id);
 }
 closeBriefingModal(false);
 navigate(tab);
};
window.completeBriefingAndAsk=(id,question)=>{
 const b=briefingCache.data;
 if(b&&id){
  const it=sortedBriefingItems(b).find(x=>String(x.id)===String(id));
  if(it)recordBriefingHistory(b,it,'Đã hỏi trợ lý');
  dismissBriefingId(b.as_of,id);
 }
 closeBriefingModal(false);
 askFromBriefing(question);
};
if(typeof document!=='undefined'&&typeof document.addEventListener==='function'){
 document.addEventListener('keydown',e=>{
  if(e.key!=='Escape')return;
  if(document.querySelector('#decision-confirm-modal')){closeDecisionModal();return;}
  if(document.querySelector('#briefing-modal')){closeBriefingModal(Boolean(activeBriefingModalId));return;}
  if(document.querySelector('#briefing-history-modal'))closeBriefingHistoryModal();
 });
}
window.askFromBriefing=question=>{
 if(!question)return;
 active='assistant';
 render();
 window.scrollTo(0,0);
 const qInput=$('#question');
 if(qInput){qInput.value=question;ask();}
};
async function loadBriefingInto(selector){
 const box=$(selector);if(!box||!D)return;
 if(briefingCache.as_of===D.as_of&&briefingCache.data){box.innerHTML=renderBriefingPanel(briefingCache.data);return;}
 try{
  const r=await fetch('/api/briefing');if(!r.ok)return;
  const b=await r.json();
  briefingCache={as_of:D.as_of,data:b};
  const target=$(selector);
  if(target)target.innerHTML=renderBriefingPanel(b);
 }catch{}
}
function formatStampVi(value){
 if(!value)return '—';
 try{return new Intl.DateTimeFormat('vi-VN',{day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit',timeZone:'Asia/Ho_Chi_Minh'}).format(new Date(value))+' ICT';}catch{return String(value);}
}
window.askAssistantChip=q=>{const el=$('#question');if(el){el.value=q;ask();}};
function maskAssistantProse(text,rawRows){
 if(!piiMasked||!text||!Array.isArray(rawRows)||!rawRows.length)return text;
 let out=String(text);
 for(const r of rawRows){
  for(const k of ['customer','employee','name']){
   if(!(k in r))continue;
   if(k==='name'&&!('recency_days'in r||'p_alive'in r||'revenue_at_risk'in r||'clv_90d'in r))continue;
   const raw=String(r[k]??'').trim();
   if(raw.length>=3&&raw!=='Khách lẻ'&&!/^Công ty|^Cửa hàng/i.test(raw)){
    out=out.split(raw).join(maskPiiName(raw,r.customer_id??r.employee_id??r.id));
   }
  }
 }
 return out;
}
function localizeAssistantText(txt){
 if(!txt)return '';
 return String(txt)
  .replace(/\b(\d{4})-(\d{2})-(\d{2})\b/g,'$3/$2/$1')
  .replace(/giới hạn bởi checkpoint/gi,'giới hạn theo mốc dữ liệu')
  .replace(/đến checkpoint/gi,'đến mốc dữ liệu')
  .replace(/không VAT/g,'chưa gồm thuế GTGT')
  .replace(/Deterministic fallback\s*->\s*SQL(?:\s*\(Ollama unavailable\))?/gi,'Biên dịch ngữ nghĩa đơn định → SQL');
}
function renderAssistantResult(a){
 if(a.column_labels)Object.assign(labels,a.column_labels);
 if(a.history_count!==undefined&&a.history_count!==null&&$('#assistant-session-label')){
  $('#assistant-session-label').textContent=`Phiên: ${assistantSessionId} (${a.history_count} lượt nhớ)`;
 }
 const rawRows=Array.isArray(a.rows)?a.rows:[];
 const rows=piiMasked?rawRows.map(r=>{const next={...r};if('customer'in next)next.customer=maskPiiName(next.customer,next.customer_id);if('employee'in next)next.employee=maskPiiName(next.employee,next.employee_id);if('name'in next&&('recency_days'in next||'p_alive'in next||'revenue_at_risk'in next||'clv_90d'in next))next.name=maskPiiName(next.name,next.id);return next;}):rawRows;
 lastAssistantRows=rows;
 const ctxBanner=a.used_context&&a.effective_question?`<p class="note"><strong>Đã nối ngữ cảnh hội thoại:</strong> "${esc(a.effective_question)}"</p>`:'';
 const sources=a.sources?.length?`<p class="note">Nguồn: ${a.sources.map(s=>esc(s.source)+(s.section?' · '+esc(s.section):'')).join(' | ')}</p>`:'';
 const sql=a.sql?`<details open><summary>SQL nguồn — chỉ đọc</summary><pre>${esc(a.sql)}</pre></details>`:'';
 const truncBadge=a.total_available_rows&&a.total_available_rows>rows.length?` <span class="note">· Hiển thị ${rows.length} / ${fmtInt(a.total_available_rows)} dòng ưu tiên</span>`:'';
 const csvBtn=rows.length?`<div class="assistant-actions" style="margin:10px 0"><button type="button" onclick="downloadAssistantCsv()">Xuất CSV kết quả</button>${truncBadge}</div>`:'';
 const suggHtml=Array.isArray(a.suggestions)&&a.suggestions.length?`<div class="chips" style="margin:10px 0">${a.suggestions.map(s=>`<button type="button" data-q="${esc(s)}" onclick="askAssistantChip(this.dataset.q)">${esc(s)}</button>`).join('')}</div>`:'';
 return `${ctxBanner}<p style="white-space:pre-line">${esc(localizeAssistantText(maskAssistantProse(a.answer,rawRows)))}</p><p class="note">${esc(localizeAssistantText(a.mode||'Trợ lý'))} · Mốc ${esc(formatStampVi(a.as_of||D?.as_of))}</p>${sources}${suggHtml}${window.renderQueryChart?.((piiMasked&&Array.isArray(a.chart_rows))?a.chart_rows.map(r=>{const nx={...r};if('customer'in nx)nx.customer=maskPiiName(nx.customer);if('employee'in nx)nx.employee=maskPiiName(nx.employee);if('name'in nx&&('recency_days'in nx||'p_alive'in nx||'revenue_at_risk'in nx||'clv_90d'in nx))nx.name=maskPiiName(nx.name);return nx;}):(a.chart_rows??rows),a.source)||''}${csvBtn}<div class="tablewrap">${tableBody(rows,rows.length?Object.keys(rows[0]):[])}</div>${sql}`;
}
window.downloadAssistantCsv=()=>{
 if(!lastAssistantRows.length)return;
 const cols=Object.keys(lastAssistantRows[0]),headers=cols.map(c=>labels[c]||c);
 const cell=x=>'"'+String(x??'').replace(/^[=+@-]/,"'$&").replaceAll('"','""')+'"';
 const csv='\ufeff'+[headers,...lastAssistantRows.map(r=>cols.map(c=>r[c]))].map(r=>r.map(cell).join(',')).join('\r\n');
 const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([csv],{type:'text/csv;charset=utf-8'}));a.download='assistant-result.csv';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);
};
window.confirmAssistantSql=async()=>{
 if(!pendingSqlPrep)return;
 const dest=$('#answer'),prep=pendingSqlPrep;pendingSqlPrep=null;
 dest.textContent='Đang thực thi truy vấn đã xác nhận…';
 try{
  const r=await fetch('/api/execute',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({plan_id:prep.plan_id})});
  const a=await r.json();if(!r.ok||a.error||a.error_code==='query_not_executed')throw Error(a.error||a.answer||('HTTP '+r.status));
  dest.innerHTML=renderAssistantResult(a);
 }catch(e){dest.textContent=e.message;}
};
window.cancelAssistantSql=()=>{pendingSqlPrep=null;const dest=$('#answer');if(dest)dest.innerHTML='<p class="note">Đã hủy thực thi truy vấn.</p>';};
window.resetAssistantSession=async()=>{
 const prev=assistantSessionId;
 assistantSessionId='dash-'+Math.random().toString(36).slice(2,10);
 pendingSqlPrep=null;lastAssistantRows=[];
 if($('#assistant-session-label'))$('#assistant-session-label').textContent='Phiên: '+assistantSessionId;
 if($('#answer'))$('#answer').innerHTML='<p class="note">Đã bắt đầu hội thoại mới.</p>';
 try{await fetch('/api/session/reset',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({session_id:prev})});}catch{}
};
async function ask(){
 const dest=$('#answer');if(!dest)return;
 const q=($('#question')?.value||'').trim();if(!q)return;
 pendingSqlPrep=null;lastAssistantRows=[];
 dest.textContent='Đang đối chiếu…';
 const confirmMode=Boolean($('#assistant-confirm')?.checked);
 assistantConfirmMode=confirmMode;
 try{
  if(confirmMode){
   const r=await fetch('/api/prepare',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({question:q,session_id:assistantSessionId})});
   const a=await r.json();
   if(!r.ok||a.error||a.error_code==='query_not_executed'){
    const gTitle=a.guidance?.title?`<div style="font-weight:700;margin-bottom:4px">🧭 ${esc(a.guidance.title)}</div>`:'';
    const gTip=a.guidance?.how_to_fix?`<div class="note" style="margin-top:6px;background:#fff8e6;border:1px solid #eed180;padding:7px 10px;border-radius:8px;color:#5c4200">${esc(a.guidance.how_to_fix)}</div>`:'';
    const sHtml=Array.isArray(a.suggestions)&&a.suggestions.length?`<div class="chips" style="margin-top:8px">${a.suggestions.map(s=>`<button type="button" data-q="${esc(s)}" onclick="askAssistantChip(this.dataset.q)">${esc(s)}</button>`).join('')}</div>`:'';
    dest.innerHTML=`${gTitle}<p class="note"><strong>⚠️ Chưa thực thi:</strong> ${esc(localizeAssistantText(a.error||a.answer||('HTTP '+r.status)))}</p>${gTip}${sHtml}`;
    return;
   }
   if(a.plan_id&&a.answer_type!=='tool'){
    pendingSqlPrep=a;
    dest.innerHTML=`<div class="assistant-confirm-box"><h3>Xác nhận truy vấn SQL trước khi chạy</h3><p class="note">${esc(localizeAssistantText(a.interpretation?.summary||a.scope||a.mode||'Truy vấn SQL chỉ đọc'))}</p>${a.sql?`<pre>${esc(a.sql)}</pre>`:''}<div class="assistant-actions"><button type="button" class="btn-chat-full" onclick="confirmAssistantSql()">Xác nhận chạy truy vấn</button><button type="button" onclick="cancelAssistantSql()">Hủy</button></div></div>`;
    return;
   }
   dest.innerHTML=renderAssistantResult(a);
   return;
  }
  const r=await fetch('/api/ask',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({question:q,session_id:assistantSessionId})});
  const a=await r.json();
  if(!r.ok||a.error||a.error_code==='query_not_executed'){
   const gTitle=a.guidance?.title?`<div style="font-weight:700;margin-bottom:4px">🧭 ${esc(a.guidance.title)}</div>`:'';
   const gTip=a.guidance?.how_to_fix?`<div class="note" style="margin-top:6px;background:#fff8e6;border:1px solid #eed180;padding:7px 10px;border-radius:8px;color:#5c4200">${esc(a.guidance.how_to_fix)}</div>`:'';
   const sHtml=Array.isArray(a.suggestions)&&a.suggestions.length?`<div class="chips" style="margin-top:8px">${a.suggestions.map(s=>`<button type="button" data-q="${esc(s)}" onclick="askAssistantChip(this.dataset.q)">${esc(s)}</button>`).join('')}</div>`:'';
   dest.innerHTML=`${gTitle}<p class="note"><strong>⚠️ Chưa thực thi:</strong> ${esc(localizeAssistantText(a.error||a.answer||('HTTP '+r.status)))}</p>${gTip}${sHtml}`;
   return;
  }
  dest.innerHTML=renderAssistantResult(a);
 }catch(e){dest.textContent=e.message;}
}
window.navigate=id=>{active=id;render();window.scrollTo(0,0)};
function updateView(){
 const scroll=window.scrollY;
 const question=$('#question')?.value,answer=$('#answer')?.innerHTML,cChecked=$('#assistant-confirm')?.checked;
 const filters=[...document.querySelectorAll('.tabletools input')].map(e=>e.value);
 render();
 document.querySelectorAll('.tabletools input').forEach((e,i)=>{if(filters[i]){e.value=filters[i];e.dispatchEvent(new Event('input'))}});
 if(active==='assistant'){if($('#question'))$('#question').value=question||'';if(typeof cChecked==='boolean'&&$('#assistant-confirm')){$('#assistant-confirm').checked=cChecked;assistantConfirmMode=cChecked;}if(answer&&$('#answer'))$('#answer').innerHTML=answer;}
 window.scrollTo(0,scroll);
}
async function load(){
 clearTimeout(timer);
 try{
  const rStatus=await fetch('/api/status');if(!rStatus.ok)throw Error('HTTP '+rStatus.status);const state=await rStatus.json();
  if(state.version&&state.version!==D?.generated_at){
   const rData=await fetch('/api/data');if(!rData.ok)throw Error('HTTP '+rData.status);const full=await rData.json();
   if(full.data){D=full.data;updateView();}
  }
  const isStale=Boolean(state.source_as_of&&D&&state.source_as_of!==D.as_of);
  const statusState=state.error?'error':state.refreshing?'refreshing':isStale?'stale':D?'ok':'loading';
  $('#status').dataset.state=statusState;
  const systemState=$('.system-state');
  if(systemState){
   systemState.dataset.state=statusState;
   systemState.textContent=state.error?'● Lỗi đồng bộ':state.refreshing?'● Đang đồng bộ':isStale?'● Dữ liệu đang chậm':D?'● Dữ liệu sẵn sàng':'● Đang tải dữ liệu';
  }
  const displayStamp=value=>value?new Intl.DateTimeFormat('vi-VN',{day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit',timeZone:'Asia/Ho_Chi_Minh'}).format(new Date(value))+' ICT':'chưa có';
  const snapshotInfo=D?`Bản đang hiển thị đến ${displayStamp(D.as_of)}.`:'Chưa có snapshot sẵn dùng.';
  const sourceBehind=state.source_as_of&&D&&state.source_as_of!==D.as_of?` Checkpoint mới nhất ${displayStamp(state.source_as_of)}.`:'';
  const refreshSeconds=state.refresh_started_at?Math.max(0,Math.floor((Date.now()-new Date(state.refresh_started_at).getTime())/1000)):0;
  $('#status').textContent=state.error
   ?`Làm mới thất bại: ${state.error} ${snapshotInfo}${sourceBehind} Hệ thống sẽ tự thử lại.`
   :state.refreshing
    ?`Đang làm mới báo cáo (${refreshSeconds}s). ${snapshotInfo}${sourceBehind}`
    :state.source_as_of&&D&&state.source_as_of!==D.as_of
     ?`Dữ liệu dashboard đang chậm hơn checkpoint. ${snapshotInfo}${sourceBehind} Đang chờ làm mới.`
     :`● Dữ liệu cập nhật đến ${displayStamp(D?.as_of)} · Tự kiểm tra mỗi 60 giây`;
  if(!D&&state.error){const heading=$('.loading-panel h2');if(heading)heading.textContent='Chưa tải được báo cáo';const spinner=$('.loading-symbol');if(spinner)spinner.style.animation='none';}
 }catch(e){$('#status').dataset.state='error';$('#status').textContent='Mất kết nối máy chủ · Tự kết nối lại sau 5 giây.';const systemState=$('.system-state');if(systemState){systemState.dataset.state='error';systemState.textContent='● Mất kết nối dữ liệu'}}
 finally{timer=setTimeout(load,5000)}
}
$('#refresh').onclick=async()=>{const button=$('#refresh');button.disabled=true;try{const response=await fetch('/api/refresh',{method:'POST'});if(!response.ok)throw Error('HTTP '+response.status);const result=await response.json();$('#status').textContent=result.accepted?'Đã yêu cầu làm mới dữ liệu. Báo cáo hiện tại vẫn dùng snapshot cũ cho đến khi hoàn tất.':result.message;load()}catch(e){$('#status').dataset.state='error';$('#status').textContent='Không thể yêu cầu làm mới: '+e.message}finally{button.disabled=false}};
render();load();



function mlForecast(){
 const m=D.ml_forecast;
 if(!m||m.status!=='ready') return '<div class="panel"><h2>Học máy & học sâu</h2><p>'+esc(m?.message||'Chưa có báo cáo huấn luyện')+'</p></div>';
 const names={revenue:'Doanh thu',units:'Lượng hàng bán',orders:'Số đơn phát sinh'};
 const models={random_forest:'Random Forest',extra_trees:'Extra Trees',xgboost:'XGBoost',lstm:'LSTM',gru:'GRU',seasonal_naive:'Lặp tuần trước',weekday_mean:'Trung bình theo thứ',weighted_weekday:'Trung bình có trọng số',weekday_trend:'Xu hướng giảm dần',holt_winters_damped:'Holt-Winters giảm dần',seasonal_yoy_weekday:'Thứ theo mùa vụ năm'};
 const holdout=m.holdout;
 const ckptVi=formatChartDate(D.as_of.slice(0,10),'day'),trainEndVi=formatChartDate(m.train_end,'day');
 const staleMessage=m.stale?(holdout?.pending
  ?`Báo cáo kiểm định đã cũ so với checkpoint ${esc(ckptVi)}; mô hình chỉ được huấn luyện đến ${esc(trainEndVi)} và không phản ánh giao dịch mới hơn. Không dùng các đường dự báo lưu trữ này cho quyết định vận hành hiện tại. Holdout đã khóa ${esc(formatChartDate(holdout.start,'day'))}–${esc(formatChartDate(holdout.end,'day'))}; không huấn luyện lại hoặc chọn mô hình bằng dữ liệu kỳ này trước khi chấm.`
  :!holdout
   ?`Báo cáo kiểm định đã cũ so với checkpoint ${esc(ckptVi)}; không dùng dự báo lưu trữ này cho quyết định vận hành hiện tại. Giữ nguyên mô hình theo kỳ test đã khóa, không huấn luyện lại bằng dữ liệu test.`
   :`Dữ liệu đã đến checkpoint ${esc(ckptVi)}; dự báo lưu trữ đã cũ và không dùng cho quyết định vận hành hiện tại.`) : '';
 let inner='<div class="panel forecast-caution" role="note"><strong>Lưu ý khi ra quyết định</strong><p>Dự báo là ước lượng, không phải kết quả thực tế. Dải dưới/trên là sai số thực nghiệm và chưa đảm bảo độ bao phủ. Kiểm tra ngày huấn luyện, mốc dữ liệu và giả định trước khi dùng để đặt hàng hoặc cam kết tài chính.</p></div><div class="panel"><h2>Học máy & học sâu — dự báo kiểm định 28 ngày</h2><p>Huấn luyện đến '+esc(formatChartDate(m.train_end,'day'))+'.</p>'+(staleMessage?`<p class="forecast-stale" role="note">${staleMessage}</p>`:'')+'<p>'+esc(m.note)+'</p><p>Test: 3 cửa sổ 28 ngày, tham số cố định trước test.</p></div>';
 for(const [target,result] of Object.entries(m.targets)){
  const title=(names[target]||target)+' — '+(models[result.selected_model]||result.selected_model);
  inner+=forecastBandChart(title,result.forecast,[],{key:'ml_'+target,yField:'prediction',isStale:m.stale,timeBadge:`Lưu trữ (train đến ${formatChartDate(m.train_end,'day')})`,scale:target==='revenue'?1e6:1,unit:target==='revenue'?'triệu VND':target==='orders'?'đơn':'đơn vị'});
  inner+=table('So sánh: '+names[target],result.comparison.map(r=>({...r,model:models[r.model]||r.model})));
  inner+=table('Chi tiết '+names[target],result.forecast);
 }
 const summaryTitle=`Kiểm định Học máy & Học sâu lưu trữ (huấn luyện đến ${formatChartDate(m.train_end,'day')}${m.stale?' · ĐÃ QUÁ MỐC':''})`;
 return `<details class="table-disclosure"><summary>${esc(summaryTitle)}</summary>${inner}</details>`;
}


