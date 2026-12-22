# VN-Text2SQL v1 Baseline Freeze Manifest (`CODEX TASK 0`)

**Ngày lập manifest:** `2026-12-20`  
**Phiên bản đóng băng:** `VN-Text2SQL v1.0 (Baseline B5 / Thesis Commit 1c45438)`  
**Nguyên tắc bất biến:** Tuyệt đối không chỉnh sửa các tập dữ liệu đánh giá (`test.json`, `holdout_unseen.json`, `valid_empty_diagnostic.json`, `MultiSpider-VI`), các tệp kết quả `experiments/vn_retailsql/`, và hành vi mặc định của cấu hình `B0..B5`.

---

## 1. Lưu ý Quan trọng về SHA-256 (LF vs CRLF)

Khi đối chiếu mã băm SHA-256 của 5 tập chuẩn trong `benchmarks/vn_retailsql/` giữa `README.md` (đo trên Windows với xuống dòng `CRLF \r\n`) và bản giải nén từ GitHub ZIP (xuống dòng `LF \n`), quá trình kiểm toán ngày `2026-12-20` đã xác minh **100% nội dung khớp từng ký tự** (khác biệt duy nhất là ký tự kết thúc dòng `\n` vs `\r\n`):

| Tệp (`benchmarks/vn_retailsql/`) | Số mẫu | Kích thước (LF) | SHA-256 chuẩn Windows (`CRLF`, khớp `README.md`) | SHA-256 Git/ZIP (`LF`, hiện tại trên đĩa) | Xác minh `LF -> CRLF` |
|---|---:|---:|---|---|---|
| `train.json` | `263` | `399,492 B` | `F4DA1F4B25E999EBF528DAC5390075BADAD0BF70CDA9270CD567B33867AF9444` | `681E22A614A6A0F10EAD85C33E4FD1EB38BC9BDA7B6F7903D77AE446D5259195` | **KHỚP 100%** |
| `val.json` | `79` (`69` SQL) | `114,236 B` | `0FA259C31B1226AE6F0CCFAA5060BBDCE1C90E68BADF7B08708D7834EA441308` | `B96DD839F0C03D6319F4FD0F8A32350AED2AC040E95DCCCEB7CF65203C79C389` | **KHỚP 100%** |
| `test.json` *(FROZEN)* | `78` (`66` SQL) | `112,485 B` | `312688307BF0E8B37080651ACEF16D74B03C838B04E6D797E87D1D6265C8CA6B` | `E678E3CAB05E74385555F4DCB1E51E13CCCB5F321DA31632E15BEA39E81B4416` | **KHỚP 100%** |
| `holdout_unseen.json` *(FROZEN)* | `48` (`40` SQL) | `69,277 B` | `ECA70283D0494C163599CCC53F5CB631C8812FDC0DF32C11B9153F447569491A` | `001A89E2791F1283AAE99BF7839B54108EA467187C55F31C12956CF0A925CC7C` | **KHỚP 100%** |
| `valid_empty_diagnostic.json` *(FROZEN)* | `20` SQL | `16,664 B` | `3809CABD25016A73FC604225B35A471834FC80F6EFA694F33523252ED3D30BB9` | `AF71AE521B6C282BECF8E3E9E0CD83FE3C2F74E4C4FA57E9AFAA86D9296E152E` | **KHỚP 100%** |

> **Quy tắc kiểm tra toàn vẹn:** Khi tạo script kiểm tra tự động trong v2, luôn ghi nhận cả mã băm byte gốc (`raw`) và mã băm chuẩn hóa `LF` để bất biến giữa Windows và Linux/Colab/Kaggle.

---

## 2. SHA-256 Toàn bộ Tập Dữ liệu & Manifest (`benchmarks/`)

*(Đo trực tiếp trên đĩa ngày `2026-12-20`, định dạng LF hiện hành)*

| Đường dẫn tương đối | Kích thước | Quy mô | Vai trò v2 | SHA-256 (trên đĩa) |
|---|---:|---|---|---|
| `benchmarks/vn_retailsql/train.json` | `399,492 B` | `263` mẫu | Train / Few-Shot | `681E22A614A6A0F10EAD85C33E4FD1EB38BC9BDA7B6F7903D77AE446D5259195` |
| `benchmarks/vn_retailsql/val.json` | `114,236 B` | `79` mẫu | Development | `B96DD839F0C03D6319F4FD0F8A32350AED2AC040E95DCCCEB7CF65203C79C389` |
| `benchmarks/vn_retailsql/test.json` | `112,485 B` | `78` mẫu | **Regression Frozen** | `E678E3CAB05E74385555F4DCB1E51E13CCCB5F321DA31632E15BEA39E81B4416` |
| `benchmarks/vn_retailsql/holdout_unseen.json` | `69,277 B` | `48` mẫu | **Holdout Frozen** | `001A89E2791F1283AAE99BF7839B54108EA467187C55F31C12956CF0A925CC7C` |
| `benchmarks/vn_retailsql/valid_empty_diagnostic.json` | `16,664 B` | `20` SQL | **Diagnostic Frozen** | `AF71AE521B6C282BECF8E3E9E0CD83FE3C2F74E4C4FA57E9AFAA86D9296E152E` |
| `benchmarks/vn_retailsql/vn_retailsql_full.json` | `626,044 B` | `420` mẫu | Lưu trữ gốc v1 | `458FC790642DCDC927BA619C8F7D843EFA7EC7D3752AF08973FC68EF8A273E71` |
| `benchmarks/vn_retailsql/dataset_manifest.json` | `1,971 B` | — | Manifest v1 | `B40BD928A76AE7BF52397C0467595F1DB8E2C45E29E0BF8E6C809CF5E03434FC` |
| `benchmarks/vn_retailsql/qlora/qlora_manifest.json` | `636 B` | — | QLoRA v1 manifest | `40AB7F24A9C09A440EEABC6BE25A7A74C1BDE61BA5567745C1C428E720EAD6C9` |
| `benchmarks/vn_retailsql/qlora/mixed_qlora_manifest.json` | `1,655 B` | — | QLoRA v2/v3 manifest | `407FAA70CC823756E930B66B0FC6221924FA091902E53E796A374BA3A42761C8` |
| `benchmarks/vn_retailsql/qlora/train_qlora.jsonl` | `1,089,525 B` | `235` dòng | QLoRA v1 train | `C35427186A995D4A115F9C762443FC927A998F233DF2639F416FF33A7D03A3B5` |
| `benchmarks/vn_retailsql/qlora/val_qlora.jsonl` | `314,475 B` | `69` dòng | QLoRA v1 val | `1127423C34C11EE9278694BCD98D99F8F623F6B38D05FC1912C3B97FC86FF38F` |
| `benchmarks/vn_retailsql/qlora/train_mixed_qlora.jsonl` | `7,430,341 B` | `1,703` dòng | QLoRA v2/v3 train | `F0BECF24DDD9F95D1166876147D8ABA75AA95558E373A6E3C1E2AC2089A84CCC` |
| `benchmarks/vn_retailsql/qlora/val_mixed_qlora.jsonl` | `743,919 B` | `189` dòng | QLoRA v2/v3 val | `48C0DED656544BB805C6B532804FC28EF5109C9004A272AACD619147D77F6C1C` |
| `benchmarks/multispider_vi/dev_vi.json` | `2,447,120 B` | `1,034` mẫu | **MultiSpider Frozen** | `91B0E02836C8C30726EBB7B6B61BE46CBA66A48FBF229625B84F9D4A7990633C` |
| `benchmarks/multispider_vi/multispider_vi_manifest.json` | `1,476 B` | — | Manifest MultiSpider | `9BABC1D212872609ACE39946C6418DBD00EDA0E7B6BBCD8C7F57B98439ED1287` |
| `benchmarks/multispider_vi/stratified_1000_manifest.json` | `209,696 B` | `1,000` ID | Stratified-1000 lock | `F5C10DC191FE711573F205F194FA73995512D9FF4BD5A6E944321124F2892971` |
| `benchmarks/multispider_vi/tables_en.json` | `642,197 B` | `166` DB | MultiSpider EN schema | `1B8ADF58041F5F20E188E833AC85264697DF4103EC261E660CBE7F7C77C55272` |
| `benchmarks/multispider_vi/tables_vi.json` | `675,744 B` | `166` DB | MultiSpider VI schema | `17593BBA861ECC1286AB87A7090214B56D6C0F0126E4215B19F31FF092011E68` |

---

## 3. SHA-256 Mã nguồn Lõi, Siêu dữ liệu & Cấu hình Baseline

| Đường dẫn tương đối | Kích thước | SHA-256 |
|---|---:|---|
| `src/vn_text2sql/__init__.py` | `3,857 B` | `694F38C30A305DA620421F75949B01AD22AAA1FAB14AB79094C9CD434B2A9010` |
| `src/vn_text2sql/api.py` | `4,181 B` | `C2CE620452C5D4C85ECBD1B26AE71EE14853F9ACCC64444091EA4C45CA4DD776` |
| `src/vn_text2sql/ast_guard.py` | `85,344 B` | `DCC11ECD1907A7461B63802BD8073075D95BC4A64F17B43B7A1C1823A547ABFA` |
| `src/vn_text2sql/config.py` | `4,874 B` | `B8DEF414DE455D4E4409A284D36C0CD958B8B4F2A130DE69E03C542BA2F7CB8F` |
| `src/vn_text2sql/evaluator.py` | `30,704 B` | `A8FFD6A290847FB19574412F67B3D1FCB6BA519144FD9C16690380A0C209AA84` |
| `src/vn_text2sql/executor.py` | `9,037 B` | `2F1CB9532B5DF79EF4613E28BE9D29E446BDB427644C01A06B378507F6AFB12A` |
| `src/vn_text2sql/fk_graph.py` | `17,054 B` | `341FBC387448FA52246F9651FDD8714E1569B305B9E7601FCA387B1E8BE882E6` |
| `src/vn_text2sql/glossary.py` | `19,728 B` | `0F847C9007A7F54C562AB5F3F341B5E876FC86987565C85A7FA1EB4A48D23601` |
| `src/vn_text2sql/intent_analyzer.py` | `15,885 B` | `EB49696ED59F3E96C2369E10316EF97D9ED647E3A7A558489FEADE65BA526D6F` |
| `src/vn_text2sql/llm_client.py` | `9,877 B` | `DC7464A5D5F884F3AC518DC0B11A1F23611FBDB937EE48FC49E89DCF5D19D141` |
| `src/vn_text2sql/pipeline.py` | `49,021 B` | `6EAE11801A8241388F25BF2F7A0FD918C59E384D6A6F43CDC3843A5DE17E91A4` |
| `src/vn_text2sql/prompt_builder.py` | `11,315 B` | `A76F004BB984C446FE8CE0F9AC4A93C4B41D50DAB48BA9D8B9FE8EB8187C6739` |
| `src/vn_text2sql/public_benchmarks.py` | `3,691 B` | `817B1636CF9D91F0BE7BC378A22370C7EC89507D1556ED4FF449F9E6BC9359A9` |
| `src/vn_text2sql/qlora_utils.py` | `7,769 B` | `9AFFBA87650AE588D11A9686E63AE9550027A2095D8C6CBB981F4EF1560ACAC5` |
| `src/vn_text2sql/retriever.py` | `28,215 B` | `A21F0C79BC3539F206998F9F6A6A3876281DD2BE3BB3495296F8ED927D0078BB` |
| `src/vn_text2sql/router.py` | `3,488 B` | `767BC2728C6FD15E598747F71B0F9AA56B6E4F72ECC60C562BB693891053CB70` |
| `src/vn_text2sql/schema_catalog.py` | `24,810 B` | `BF4C312FE520C69C8F45400E27323A02C27F725783E114DFF386253063164314` |
| `src/vn_text2sql/service.py` | `45,934 B` | `40989C41E71A58430B9130D9B885EA6C1BC9945ACB89DFF8035D29CC5DB64FE8` |
| `src/vn_text2sql/metadata/business_glossary.json` | `18,395 B` | `7C43B4D4C0EC1B05DAFE269972650ADFEA6C6815A1D73ADE1B68A165154BBAEC` |
| `src/vn_text2sql/metadata/fk_graph.json` | `22,204 B` | `4BE48E3AD66E59D63EA897C317A613B60437F627D032BC762257DAB3E1D8979C` |
| `src/vn_text2sql/metadata/schema_catalog.json` | `85,312 B` | `55B4B27109999987A3689B9DD859C31B4B05C456DF595B2B795E43145940F6B2` |
| `pyproject.toml` | `626 B` | `0837339DBAEE9CD4662F8D110A7BCBB5920DB8534670B6682A0A2A683E28D346` |
| `requirements.txt` | `74 B` | `EC9D909D5F6F47C86E220D3504EAA239D8FEED518D4ECA5350E44E90431ED8D5` |
| `requirements-lock.txt` | `734 B` | `967E45F7EF618399C419C16608D2D53A75A7B34C32C050B94BC8D79E08C4A48A` |
| `requirements-ml.txt` | `194 B` | `1C2CBF662B651B4E057BE02A1903CF3CD3926C614D1103123D5D50C25B27B4FE` |
| `config.v4.json` | `415 B` | `D3035DD17BBEF022BB5A6552F4093381DCD045E903891F053109426089329C95` |
| `compose.yaml` | `1,318 B` | `2094E802DBBEC2A554B0269338BD3ED01E3772391978EBFC672C7B7FBF828A71` |
| `.env.example` | `225 B` | `B748703CF45EFF8409BE364407C91ACC12E47DA2F6B68D1921493468130B0EF5` |

### Bản sao lưu cơ sở dữ liệu `twin` (PostgreSQL 18)

| Tệp sao lưu (`../drive_backup/`) | Kích thước | SHA-256 | Trạng thái |
|---|---:|---|---|
| `twin_full_20261219.dump` | `2,393,217,579 B` | `AED303CA6C6A4D664B936E2059E55273200B6A236BE7A6303E38E81DF0FCD5F4` | Đã khôi phục & xác minh (`143/143 pytest PASS`) |
| `twin_schema_only.sql` | `147,572 B` | `551B89113BA10A68706B276016B663470A0DC55A55D684E95F3B462E97F9608B` | Đã tải & khớp `SHA256SUMS.txt` |

---

## 4. Quy trình Đóng băng Baseline bằng Git (An toàn, Không mất `.env` & `thesis/` v3)

Hiện tại thư mục `c:\Users\Administrator\Desktop\khoaluan\business-digital-twin` **chưa có thư mục `.git`** (vì được tải qua GitHub ZIP trước khi cài `git 2.56.1.windows.2`). Khuyến nghị gắn lại lịch sử Git gốc theo 1 trong 2 cách sau trước khi chỉnh sửa bất kỳ mã nguồn nào cho Task 1:

### Cách khuyến nghị: Nối lại lịch sử GitHub gốc mà không ghi đè tệp hiện có

```powershell
cd c:\Users\Administrator\Desktop\khoaluan\business-digital-twin
git init -b main
git remote add origin https://github.com/dantq/business-digital-twin.git
git fetch origin main
# Gắn HEAD và index vào đúng commit gốc của origin/main mà giữ nguyên working tree (không mất .env hay thesis v3)
git reset origin/main
# Đánh dấu tag bất biến tại đúng commit baseline gốc (1c45438)
git tag -a v1-baseline-frozen origin/main -m "VN-Text2SQL v1 frozen baseline (pre-v2 upgrade)"
# Tạo nhánh phát triển v2 riêng (nhánh main giữ sạch làm baseline)
git checkout -b v2/error-driven-upgrade
```

> **Kiểm tra sau khi chạy:**
> - `git tag -l` hiển thị `v1-baseline-frozen` trỏ đúng vào commit gốc `origin/main` (chưa đụng `src/vn_text2sql/`, `benchmarks/`, `experiments/`).
> - `git status` chỉ hiển thị `thesis/` / `thesis-overleaf.zip` (bản cập nhật v3) và 3 tệp tài liệu audit mới trong `docs/` (`.env` đã nằm trong `.gitignore`).
> - Mọi so sánh mã nguồn v2 so với baseline về sau chỉ cần chạy `git diff v1-baseline-frozen -- src/vn_text2sql/`.
