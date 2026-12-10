# Hướng dẫn Biên dịch Khóa luận Tốt nghiệp (LaTeX — pdfLaTeX + BibTeX)

Thư mục `thesis/` chứa toàn bộ mã nguồn LaTeX chuẩn tiếng Việt theo **Hướng dẫn 1967/HD-ĐHH** (Trường Kỹ thuật và Công nghệ — Đại học Huế) cho khóa luận **Xây dựng nguyên mẫu Bản sao Số trong bán lẻ: Dự báo nhu cầu, quản lý tồn kho và trợ lý AI** (`108` trang, phiên bản đóng băng `thesis-v10-final-2026-12-10`). Hệ thống sơ đồ được vẽ trực tiếp bằng **TikZ** kết hợp `5` tệp ảnh PNG (`huet_logo.png` và `4` ảnh chụp màn hình giao diện thực tế chuẩn Retina trong `figures/`), và được tối ưu sang **`pdfLaTeX` (`T5` + `tgtermes`) + `BibTeX` (`IEEEtran`)** để biên dịch nhanh trên **Overleaf Free** (không bị giới hạn *compile timeout*).

## Cách 1: Biên dịch nhanh trên Overleaf bản Miễn phí (~2 giây)

1. Dùng sẵn tệp **`../thesis-overleaf.zip`** (chứa đầy đủ `21` tệp nguồn sạch với đường dẫn chuẩn POSIX `/` gồm `main.tex`, `preamble.tex`, `references.bib`, `chapters/`, `figures/` và `README.md`, đã loại bỏ `main.pdf` cùng các tệp tạm biên dịch).
2. Đăng nhập [Overleaf](https://www.overleaf.com) → **New Project** → **Upload Project** → chọn `thesis-overleaf.zip`.
3. **Giữ nguyên Compiler mặc định là `pdfLaTeX`** (hoặc kiểm tra **Menu → Compiler → `pdfLaTeX`**).
4. Bấm **Recompile** để xuất ngay tệp PDF hoàn chỉnh (`108` trang, `0` lỗi, `0` tham chiếu thiếu, `0` dòng tràn lề $\ge 5$pt).

## Cách 2: Biên dịch cục bộ trong Antigravity IDE / VS Code

Cấu hình tự động đã được thiết lập sẵn trong `../.vscode/settings.json` với chuỗi biên dịch mặc định:
`pdfLaTeX -> BibTeX -> pdfLaTeX -> pdfLaTeX`.

1. Cài bộ biên dịch LaTeX trên Windows: **MiKTeX** (`https://miktex.org/download`, chọn *Install missing packages on-the-fly: Yes*) hoặc **TeX Live**.
2. Cài extension **LaTeX Workshop** (`james-yu.latex-workshop`) trong Antigravity IDE / VS Code.
3. Mở file `thesis/main.tex` → nhấn `Ctrl+Alt+B` để xuất PDF.

## Cấu trúc thư mục (`21` tệp nguồn sạch)

- `main.tex`: Tệp gốc tổng hợp toàn bộ khóa luận theo khung 5 Phần (`PHẦN I–V`) và Phụ lục.
- `preamble.tex`: Khai báo gói (`T1,T5` + `tgtermes` + `babel` tiếng Việt + `natbib`/`IEEEtran` + TikZ).
- `references.bib`: `48` tài liệu tham khảo học thuật & chuẩn kỹ thuật trích dẫn đầy đủ (`49` mục gồm lệnh điều khiển `IEEEtranBSTCTL`), đã xác minh DOI/arXiv/nghị định.
- `chapters/frontmatter.tex`: Bìa cứng có gáy, Bìa phụ, Lời cam đoan, Lời cảm ơn, Phiếu giao nhiệm vụ (Mẫu 13) và Tóm tắt Việt–Anh (đã điền đầy đủ thông tin sinh viên và giảng viên hướng dẫn).
- `chapters/abbreviations.tex`: Danh mục các chữ viết tắt và ký hiệu toán học.
- `chapters/part1_intro.tex`, `part2_overview.tex`, `part3_methods.tex`: Phần I (Mở đầu), Phần II (Tổng quan) và Phần III (Đối tượng, phạm vi và phương pháp nghiên cứu).
- `chapters/ch1_models.tex`, `ch3_system_design.tex`, `ch4_experiments.tex`, `ch5_testing_security.tex`: Phần IV — Chương 1 (Mô hình toán học đề xuất), Chương 2 (Thiết kế và xây dựng hệ thống), Chương 3 (Thực nghiệm và đánh giá khoa học) và Chương 4 (Kiểm thử và bảo mật).
- `chapters/part5_conclusion.tex`: Phần V — Kết luận và kiến nghị.
- `chapters/appendix.tex`: Phụ lục A, B và C — Lệnh tái lập thí nghiệm, bảng truy nguyên phiên bản V6–V10, danh mục `28` tệp JSON kết quả thực nghiệm và bản kê SHA-256 (`23` tệp kết quả + `5` bản kê V6–V10), bảng ánh xạ thuật ngữ mô hình và cây thư mục mã nguồn.
- `chapters/mau10_ip_declaration.tex`: Mẫu 10 — Bản cam kết về quyền sở hữu trí tuệ.
- `figures/`: Logo HUET (`huet_logo.png`) và `4` ảnh chụp màn hình giao diện thực tế (`2880×1800` / `2880×2040`).
