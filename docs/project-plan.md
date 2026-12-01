# Kế hoạch Customer Data Platform — Lakehouse chung

Cập nhật ngày 01/12/2026. Luồng chính dùng CSV REES46 và được nghiệm thu trên
máy local trước khi triển khai lên AWS S3. Website demo minh họa cách áp dụng
cùng kiến trúc cho dữ liệu doanh nghiệp.

## 1. Mục tiêu

Xây một Lakehouse chung để thu thập, lưu trữ, chuẩn hóa và tổng hợp:

- **REES46, luồng chính:** hành vi thương mại điện tử lịch sử, dùng phân tích và đánh giá
  khả năng xử lý dữ liệu lớn.
- **Website demo, luồng minh họa:** hành vi qua Snowplow/Kafka và nghiệp vụ qua
  PostgreSQL/Debezium/Kafka, dùng minh họa hồ sơ khách hàng và phân tích giao dịch.

Hai luồng dùng cùng kiến trúc Bronze/Silver/Gold, với bảng và danh tính riêng theo nguồn.

> **Hợp đồng dữ liệu đã chốt:** [lakehouse-contract.md](lakehouse-contract.md) —
> định nghĩa bảng Bronze/Silver/Gold, grain, khoá chống lặp, quy tắc danh tính
> và bộ kiểm tra chất lượng cho từng nguồn. Phải đọc tài liệu đó trước khi
> viết job ingestion.

## 2. Trạng thái hiện tại

| Hạng mục | Trạng thái |
| --- | --- |
| CSV REES46 tháng 10/2019 | Giữ nguyên file gốc, 42.448.764 sự kiện, 5.668.612.855 byte |
| Profiling REES46 | Giữ công cụ khảo sát và `data/reports/rees46-full.json` |
| Website và API nghiệp vụ | Đã có tài khoản, catalog, đơn hàng và liên kết danh tính |
| Snowplow/Kafka | Đã có Collector, Enrich/Iglu, raw/good/bad và observer |
| PostgreSQL/Debezium/Kafka CDC | Đã có snapshot và thay đổi insert/update/delete |
| Nghiệm thu nguồn | Giữ bộ bằng chứng 24 kiểm tra PASS ngày 09/11/2026 |
| REES46 Bronze và Silver local | Đã nạp và đối soát toàn bộ 42.448.764 sự kiện |
| REES46 Gold local | `rees46_daily_activity` có đủ 31 ngày UTC, có CSV và biểu đồ |
| REES46 trên S3 | Báo cáo 26/11 ghi nhận Bronze toàn tháng. Silver và Gold chờ quyền AWS và catalog `iceberg_s3` |
| Gold website | Kịch bản Kafka thật ngày 01/12 đạt 7/7 kiểm tra, với một đơn thanh toán mô phỏng và một hồ sơ Customer 360 |

Dashboard hiện tại đọc dữ liệu observer Kafka trong PostgreSQL.

## 3. Nguồn đầu vào được giữ

### REES46

File `data/REES46/2019-Oct.csv` gồm các trường:

```text
event_time,event_type,product_id,category_id,category_code,brand,price,user_id,user_session
```

Khoảng thời gian từ 01/10/2019 đến hết 31/10/2019 UTC. Profiling đã khảo sát
toàn file và dùng ước lượng distinct. Gold tính distinct chính xác theo ngày.
Nguồn/ngày tải và điều kiện sử dụng bản tải chưa được xác minh. CSV gốc nằm
ngoài Git.

`src/pipelines/inspect_rees46_dataset.py` hỗ trợ profiling và xuất prefix để xem
dữ liệu. Luồng chính nạp từ CSV gốc qua `ingest_rees46.py`.

### Website demo

```text
Browser/generator → Snowplow Collector → Kafka raw → Enrich/Iglu → Kafka good/bad
Website/generator → FastAPI → PostgreSQL → Debezium/Kafka Connect → Kafka CDC
```

Nguồn nghiệp vụ có customers, products, orders, order_items và identity_links.
Generator tạo hành vi và giao dịch qua API, lưu ground truth riêng để đối soát.
Xem contract, các topic và cách chạy trong [operations.md](operations.md).

## 4. Kiến trúc

```mermaid
flowchart TD
    R[REES46 CSV gốc] --> RB[Bronze REES46] --> RS[Silver REES46] --> RG[Gold hoạt động theo ngày]
    RS --> Q[Quarantine]
    RG --> BI[CSV và biểu đồ]
    W[Website demo] --> T[Snowplow Collector → Kafka raw → Enrich/Iglu]
    T --> K[Kafka good]
    T --> F[Kafka bad]
    W --> P[FastAPI / PostgreSQL → Debezium]
    P --> C[Kafka CDC]
    K --> B[Bronze website]
    C --> B
    B --> S[Silver web và CDC]
    S --> G[Gold hành vi, giao dịch và Customer 360]
```

Spark xử lý và ghi bảng Iceberg. Warehouse chính nằm trên hệ thống tệp khi
chạy local và dùng object storage khi chuyển sang S3. Các bảng nghiệp vụ CDC
giữ trạng thái theo khóa nguồn.

## 5. Nguyên tắc cho thiết kế mới

- Giữ namespace REES46 và website độc lập; không tự ghép ID giữa hai nguồn.
- Liên kết anonymous/session/customer của website cần bằng chứng xác thực.
- Sự kiện purchase quan sát không tự trở thành đơn hàng hoặc doanh thu thực thu.
  Chỉ số giao dịch dựa trên trạng thái đơn nghiệp vụ; thanh toán demo là mô phỏng.
- Lưu payload nguồn và metadata đủ để truy vết; dữ liệu lỗi giữ lý do cách ly.
- Thời gian UTC, phân biệt event time và ingestion time; tiền dùng decimal và
  currency có nguồn xác định, không tự suy ra currency cho REES46.
- Quy định khóa chống lặp, phạm vi replay và checkpoint cho từng nguồn.
  CDC phải phân biệt snapshot, insert/update/delete và tombstone.
- Không cộng các mẫu REES46 chồng lặp thành dữ liệu toàn tháng.
- Đối soát cả ID, giá trị và tổng số dòng; không chỉ dựa vào thông báo job chạy xong.

## 6. Lộ trình

1. Hoàn thành Bronze → Silver → Gold REES46 local, đối soát toàn tháng và xuất
   kết quả. [Lệnh chạy REES46 local](lakehouse-deployment.md#rees46-local).
2. Khi có quyền AWS và catalog `iceberg_s3`, xác nhận snapshot Bronze rồi chạy
   Silver → Gold trên S3. Lưu batch ID, snapshot và kết quả đối soát.
3. Minh họa một khách đăng nhập và thanh toán mô phỏng. Đối chiếu sự kiện
   Snowplow, trạng thái đơn CDC và hồ sơ Customer 360 với manifest của lần chạy.

## 7. Phạm vi đã dọn ngày 12/11/2026

- Xóa các job Spark/Iceberg trong `src/pipelines/lakehouse/`, các job Micro →
  Iceberg cũ dùng chung helper, adapter REES46 cũ và kiểm thử tương ứng.
- Xóa script chạy/benchmark, Compose/Dockerfile Lakehouse và cấu hình Spark/S3.
- Xóa batch REES46 đã sinh, Gold export và báo cáo benchmark/cleanup cũ.
- Xóa container, network mặc định, volume catalog/storage và image riêng
  `cdp-lakehouse-spark:latest` của stack Lakehouse cũ.

CSV gốc, profiling REES46, nguồn website/Kafka/CDC và bằng chứng nghiệm thu
nguồn được giữ. Báo cáo lý thuyết Snowplow DOCX là tài liệu lịch sử, không dùng
để xác định trạng thái triển khai hiện tại. Báo cáo mới cần dựa vào tài liệu này.
