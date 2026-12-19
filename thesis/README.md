# Hướng dẫn Biên dịch Khóa luận Tốt nghiệp (LaTeX — pdfLaTeX + BibTeX)

Thư mục `thesis/` chứa toàn bộ mã nguồn LaTeX chuẩn tiếng Việt theo **Hướng dẫn 1967/HD-ĐHH** (Trường Kỹ thuật và Công nghệ — Đại học Huế) cho khóa luận **Xây dựng nguyên mẫu Bản sao Số trong bán lẻ: Dự báo nhu cầu, quản lý tồn kho và trợ lý AI** (`110` trang, `0` lỗi biên dịch, `0` tham chiếu thiếu, `0` cảnh báo tràn khung ≥ 3pt, `0` trang cụt). Hệ thống sơ đồ và biểu đồ định lượng được vẽ trực tiếp bằng **TikZ** kết hợp `5` tệp ảnh PNG (`huet_logo.png` và `4` ảnh chụp màn hình giao diện trong `figures/`), biên dịch bằng **`pdfLaTeX` (`T5` + `tgtermes`) + `BibTeX` (`IEEEtran`)** tương thích trực tiếp với **Overleaf Free**.

## Cách 1: Biên dịch nhanh trên Overleaf bản Miễn phí

1. Dùng sẵn tệp **`../thesis-overleaf.zip`** (chứa đầy đủ các tệp nguồn sạch với đường dẫn chuẩn POSIX `/` gồm `main.tex`, `preamble.tex`, `references.bib`, `chapters/`, `figures/` và `README.md`, đã loại bỏ `main.pdf` và các tệp tạm biên dịch).
2. Đăng nhập [Overleaf](https://www.overleaf.com) → **New Project** → **Upload Project** → chọn `thesis-overleaf.zip`.
3. Giữ nguyên **Compiler** là **`pdfLaTeX`** và bấm **Recompile** để xuất tệp PDF hoàn chỉnh (`110` trang).

## Cách 2: Biên dịch cục bộ trong VS Code / Antigravity IDE

Chuỗi biên dịch chuẩn: `pdfLaTeX -> BibTeX -> pdfLaTeX -> pdfLaTeX`.

```powershell
cd thesis
pdflatex -interaction=nonstopmode main.tex
bibtex main
pdflatex -interaction=nonstopmode main.tex
pdflatex -interaction=nonstopmode main.tex
```

## Cấu trúc thư mục nguồn

- `main.tex`: Tệp gốc tổng hợp toàn bộ khóa luận theo khung 5 Phần (`PHẦN I–V`), 4 Chương (`Chương 1–4`) và 4 Phụ lục (`Phụ lục A–D`).
- `preamble.tex`: Khai báo gói (`T1,T5` + `tgtermes` + `babel` tiếng Việt + `natbib`/`IEEEtran` + TikZ).
- `references.bib`: `55` tài liệu tham khảo học thuật và kỹ thuật đã xác minh DOI/ISBN/arXiv (`56` mục gồm lệnh điều khiển `IEEEtranBSTCTL`, bổ sung Bakker et al. 2012, Janssen et al. 2016, SParC 2019 và DIN-SQL 2023).
- `chapters/frontmatter.tex`: Bìa cứng có gáy, Bìa phụ, Lời cam đoan, Lời cảm ơn, Phiếu giao nhiệm vụ (Mẫu 13 để trống), Tóm tắt (`01` trang) và Abstract (`01` trang).
- `chapters/abbreviations.tex`: Danh mục các chữ viết tắt và ký hiệu toán học.
- `chapters/part1_intro.tex`, `part2_overview.tex`, `part3_methods.tex`: Phần I (Mở đầu — 3 câu hỏi nghiên cứu cốt lõi), Phần II (Tổng quan) và Phần III (Đối tượng, phạm vi và phương pháp nghiên cứu).
- `chapters/ch1_models.tex`, `ch3_system_design.tex`, `ch4_experiments.tex`, `ch5_testing_security.tex`: Phần IV — Chương 1 (Cơ sở lý thuyết và `11` phương trình toán học cốt lõi, bổ sung công thức tốc độ trượt web `7/28` ngày, phương sai cụm `H` ngày và ánh xạ CQR sang tồn an toàn), Chương 2 (Thiết kế kiến trúc hệ thống, đối chiếu Web và ngoại tuyến, ERD rút gọn, định khoản kép và đối soát `94.701` phiếu nhận), Chương 3 (Thực nghiệm 247 chuỗi + phân cụm `124` SKU độc lập, `6` biểu đồ TikZ + `2` ảnh giao diện, cầu ẩn `9.502` quan sát, bóc tách cộng tính 200 chuỗi FEFO, so sánh `Base-Stock (s,S)` hằng ngày trên 1.000 kịch bản CVaR, phân tích `76/76` chấm chặt PostgreSQL trên 120 câu mới, cấu hình tắt LLM `C0-tắt-LLM`, bật–tắt `120/120`, so sánh `85` câu trong `15` bảng và kiểm chứng đủ `24` bảng trên `7,6B`) và Chương 4 (Kiểm thử `251/251` với độ bao phủ `8.034/10.524 = 76,3%`, tải HTTP 5.000 yêu cầu và đo riêng độ trễ AST bảo mật truy vấn SQL).
- `chapters/part5_conclusion.tex`: Phần V — Kết luận, 5 hạn chế hiện hành và 3 hướng phát triển.
- `chapters/appendix.tex`: Phụ lục A (Tái lập thí nghiệm và quy trình kiểm thử), Phụ lục B (Nhóm tệp báo cáo JSON, bản kê SHA-256 và tra cứu tên mô hình), Phụ lục C (Cây thư mục mã nguồn) và Phụ lục D (Công thức toán học bổ trợ và phân rã chi tiết BG/NBD – Gamma–Gamma).
- `chapters/mau10_ip_declaration.tex`: Mẫu 10 — Bản cam kết về quyền sở hữu trí tuệ.
- `figures/`: Logo HUET (`huet_logo.png`) và `4` ảnh chụp màn hình giao diện ứng dụng.
