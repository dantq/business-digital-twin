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
    "Số đơn hàng theo cửa hàng tháng 11 năm 2026",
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


SHIM_SRC = Path(__file__).resolve().parent / "static_demo_shim.js"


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
    shutil.copy2(SHIM_SRC, OUT_DIR / "static-demo-shim.js")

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
