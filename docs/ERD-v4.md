# Quan hệ nghiệp vụ bổ sung của V4

Xem [V4.md](V4.md) về quy tắc và `ERD-v3.md` (lịch sử V3) về chuỗi nền tảng.
Sơ đồ dưới tập trung vào các quan hệ mới, không liệt kê mọi cột hoặc mọi bảng kế thừa.

```mermaid
erDiagram
    CUSTOMERS ||--o| CUSTOMER_PROFILES : lifecycle
    CUSTOMERS ||--o{ ORDERS : places
    ORDERS ||--o| ORDER_DECISIONS : decision
    ORDERS ||--o| INVOICES : delivers
    INVOICES ||--o{ RECEIPTS : collects
    RECEIPTS ||--o| SETTLEMENTS : clears
    INVOICES ||--o| WRITEOFFS : unpaid_debt
    SUPPLIERS ||--o{ PURCHASE_BATCHES : supplies
    PURCHASE_BATCHES ||--|{ PURCHASE_BATCH_LINES : groups
    PURCHASE_ORDERS ||--o| PURCHASE_BATCH_LINES : belongs
    PURCHASE_ORDERS ||--o{ GOODS_RECEIPTS : partial_receipts
    PRODUCTS ||--|| PRODUCT_POLICIES : units_and_shelf_life
    PRODUCTS ||--o{ LOTS : physical_stock
    STOCK_MOVEMENTS ||--|{ LOT_MOVEMENTS : allocation
    LOTS ||--o{ LOT_MOVEMENTS : changes
    STORES ||--o{ POLICY_DECISIONS : reviews
    STORES ||--|| STORE_POLICY : current_policy
    EVENTS ||--o| LOAN_MOVEMENTS : principal
    EVENTS ||--o| INTEREST_ACCRUALS : accrues
    INTEREST_ACCRUALS ||--o| INTEREST_PAYMENTS : pays
    EVENTS ||--o| PAYMENT_DEFERRALS : insufficient_cash
    ACCOUNTS ||--o| BALANCE_CACHE : reconciled_cache
```

## Các liên kết quan trọng

- Chứng từ đều nối về sự kiện thực đã phát sinh qua `simulation.events`; sự kiện có thời điểm,
  nguyên nhân và phiên bản giả định. Queue tương lai không thuộc quyền đọc của analyst.
- Một đầu đơn mua nhóm nhiều dòng; một dòng mua có thể nhận nhiều đợt. Hóa đơn nhà cung cấp
  được ghi nhận theo từng lần nhận, nên chưa nhận đủ không đồng nghĩa đã phát sinh toàn bộ phải trả.
- Một dòng xuất kho có thể lấy từ nhiều lô. Tổng biến động lô phải bằng biến động dòng kho;
  tổng lượng các lô phải bằng tồn SKU/cửa hàng.
- Phiếu thu thẻ làm giảm phải thu khách, tăng tiền chờ đối soát. Khi đối soát mới tăng ngân hàng
  và ghi phí. Hai thời điểm được tách rõ trong sổ kế toán.
- Bảng quyết định lưu số liệu quan sát và lý do tại thời điểm hành động. Chính sách hiện hành
  chỉ là bộ nhớ trạng thái; lịch sử quyết định không được sửa.
- Bộ nhớ số dư tài khoản được dùng để xử lý nhanh; kiểm tra độc lập đối chiếu lại với toàn bộ
  bút toán. Bút toán vẫn là nguồn dữ liệu kế toán gốc.
