# Vận hành website minh họa

Chạy các lệnh từ thư mục gốc. Website sinh sự kiện Snowplow và giao dịch CDC
để minh họa cách áp dụng Lakehouse cho doanh nghiệp. Xem
[báo cáo lý thuyết Snowplow](snowplow-theory-and-cdp-application-report.docx)
và [hợp đồng Lakehouse](lakehouse-contract.md).

## Nguồn website, Kafka và CDC

```text
Browser/TP2 → Collector :9091 → Kafka raw → Enrich/Iglu → good/bad/failed
Website/generator → FastAPI :8000 → PostgreSQL :15433 → Debezium :8083 → Kafka CDC
Kafka → observer PostgreSQL → /api/summary → dashboard :8081
```

Cần Docker Compose v2, Python 3.11+ và Docker đang chạy:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r src/website/requirements.txt
.venv/bin/python -m src.website.sources.runtime up
.venv/bin/python -m src.website.sources.runtime status
```

Website: http://127.0.0.1:8081/; API: http://127.0.0.1:8000/docs.
Có thể dùng `localhost`, nhưng giữ cùng hostname trong một phiên để cookie
đăng nhập nhất quán. Broker host: `127.0.0.1:19092`.

Đăng ký → đăng nhập → chọn sản phẩm → tạo đơn → Tài khoản để mô phỏng thanh toán,
hủy hoặc hoàn tiền. Giá catalog và đơn lấy từ database. `up` tạo topic, seed
catalog, đăng ký connector và chạy API/observer/web. Log/PID ở `.cache/sources/`.
Không chạy đồng thời stack Micro cũ trên cùng cổng API/web.

```sh
.venv/bin/python -m src.website.sources.generate --users 4 --seed 42
.venv/bin/python -m src.website.sources.verify --restart-kafka
.venv/bin/python -m src.website.sources.runtime down
```

`down` giữ volume. Kafka và PostgreSQL nằm trong Docker volumes, không nằm trong
`data/`; không dùng `down -v` nếu cần giữ dữ liệu.

### Hợp đồng dữ liệu

| Trường / quy tắc | Ý nghĩa |
| --- | --- |
| `anonymous_id` | Định danh trình duyệt/bot, chưa phải danh tính xác thực |
| `session_id` | UUID phiên, entity `com.cdp.demo/session` |
| `customer_id` | UUID do API cấp; tracking `user_id` chỉ có sau xác thực |
| `identity_links` | Nối anonymous/session/customer bằng bằng chứng `authenticated_login` |
| `run_id` | Gom dữ liệu một lần chạy; không dùng làm danh tính khách hàng |
| `event_id` | UUID tracking; payload giống nhau không tự coi là trùng |
| `order_id` | ID đơn từ API; checkout/purchase schema `1-0-1` |
| Tiền | Decimal hai chữ số, giá từ DB, một currency mỗi đơn |
| Thời gian | UTC; phân biệt event time, ingestion time và Kafka observation |
| Trạng thái đơn | `CREATED → PAID → REFUNDED` hoặc `CREATED → CANCELLED` |
| Idempotency | Key theo khách hàng; cùng nội dung trả đơn cũ, khác nội dung trả 409 |

Không ghép ID REES46 với khách demo nếu thiếu bằng chứng xác thực.
`purchase_observed` không tự trở thành doanh thu. Thanh toán là mô phỏng demo.
CDC gồm `customers`, `products`, `orders`, `order_items`, `identity_links`;
loại `password_hash` và bảng `auth_sessions`. PostgreSQL dùng
`REPLICA IDENTITY FULL` để giữ before image.

Topic hành vi: `cdp.web.raw`, `cdp.web.good`, `cdp.web.bad`,
`cdp.web.collector_bad`, `cdp.web.failed`. Good là enriched TSV, raw giữ bytes;
CDC JSON ở `cdp.business.public.<table>`, có `op=r/c/u/d`, before/after/source
và tombstone null. Topic heartbeat phải tồn tại vì auto-create bị tắt.
Các topic Connect giữ config/offset/status; topic `cdp.snapshot.public.products`
dùng cho nghiệm thu snapshot độc lập. Cấu hình ở
[create-topics.sh](../config/website/kafka/create-topics.sh) và
[business-connector.json](../config/website/kafka/business-connector.json).

Topic dữ liệu có 3 partition, replication factor 1, retention 7 ngày.
Ordering chỉ trong từng partition; đây là stack local một broker, chưa có HA.
Observer ghi raw transport trước khi commit Kafka offset; khóa
(topic, partition, offset) chống lặp khi đọc lại. Projection dashboard chưa phải
Bronze/Silver Lakehouse; chưa có bảo đảm exactly-once đầu cuối.

### Nghiệm thu nguồn

Bộ bằng chứng giữ lại là lần chạy đầy đủ ngày 09/11/2026, **24 kiểm tra PASS**:
[acceptance.json](../data/source-runs/acceptance-19813b36-14d4-45e5-8860-8dc04333c03f/acceptance.json),
[ground-truth.json](../data/source-runs/acceptance-19813b36-14d4-45e5-8860-8dc04333c03f/ground-truth.json),
[bad-event.json](../data/source-runs/acceptance-19813b36-14d4-45e5-8860-8dc04333c03f/bad-event.json).

Đã đối soát snapshot đủ 250 sản phẩm, 16 good event của 4 persona, một đơn PAID,
order items và identity link. Có kiểm tra auth, retry đồng thời, xung đột key,
chuyển trạng thái sai, WAL insert/update/delete, before image, tombstone,
bad row giữ payload/lý do, đọc lại bytes sau restart Kafka và pipeline phục hồi.
Đây là bằng chứng lịch sử, không thay thế việc chạy lại sau thay đổi code.
Verifier tạo run riêng, không reset offset/slot CDC chính; ground truth không
được dùng làm đầu vào tính dashboard.

Chẩn đoán:

```sh
docker compose -f config/docker/compose.website.yml logs --tail 80 enrich connect
curl http://127.0.0.1:8083/connectors/cdp-business/status
```

Task RUNNING và Collector HTTP 2xx chưa chứng minh event vào good; dùng verifier.
Lần chạy đầu cần mạng tới Iglu Central. Sửa schema demo thì restart Enrich để
tránh cache cũ. Muốn replay observer: dừng observer cũ, chạy với consumer group
mới qua `CDP_OBSERVER_GROUP`; chỉ replay được record còn trong retention.

## Kafka đến Gold

Kịch bản tạo một khách đăng nhập và một đơn thanh toán mô phỏng qua API.
Snowplow gửi hành vi vào Kafka. Debezium gửi trạng thái đơn và bằng chứng
đăng nhập vào các topic CDC. Dùng một warehouse local riêng cho kịch bản.

```sh
# Dùng cùng môi trường JDK 17 và PySpark của mục REES46 local.
.venv/bin/python -m pip install -r src/website/requirements.txt
.venv/bin/python -m src.website.sources.runtime up
.venv/bin/python -m src.website.sources.generate --users 2 --seed 42

export CDP_SPARK_CONF="$PWD/config/spark/lakehouse-filesystem.conf"
export CDP_LOCAL_WAREHOUSE="$PWD/data/lakehouse/demo-warehouse"
job=src.lakehouse
for ddl in 01_bronze.sql 02_silver.sql 03_silver_cdc.sql 04_gold.sql; do
  .venv/bin/python -m "$job.admin.apply_ddl" --file "$ddl"
done
.venv/bin/python -m "$job.website.bronze.ingest_events" --mode kafka --batch-id web-business-demo
.venv/bin/python -m "$job.website.bronze.ingest_cdc" --mode kafka --batch-id cdc-business-demo
.venv/bin/python -m "$job.website.silver.build_cdc"
.venv/bin/python -m "$job.website.silver.build_events"
.venv/bin/python -m "$job.website.gold.build_behavior"
.venv/bin/python -m "$job.website.gold.build_business"
# Thay đường dẫn bằng manifest mà generator vừa in.
journey='data/source-runs/RUN_ID/ground-truth.json'
.venv/bin/python -m "$job.website.gold.verify_journey" "$journey"
```

Spark tải connector Kafka từ Maven ở lần chạy đầu. Hai job Kafka đọc các
bản ghi còn trong retention và thay thế batch demo đã chọn. Nếu Snowplow
hoặc Debezium đang xử lý dữ liệu của lần chạy mới, nạp lại cùng batch ID sau
khi bản ghi xuất hiện trong Kafka. Bộ kiểm tra liên kết phiên Snowplow, đơn
CDC, bảng giao dịch và Customer 360 với manifest.

## Cấu hình

| Thư mục | Nội dung |
| --- | --- |
| `config/docker/` | Compose cho website Kafka/CDC và Snowplow Micro |
| `config/website/postgres/` | Schema nghiệp vụ và observer |
| `config/website/kafka/` | Topic và connector Debezium |
| `config/website/snowplow/` | Collector, Enrich, Micro và các schema Iglu |
| `config/website/catalog.products.json` | 250 sản phẩm mẫu, dùng chung cho API, bot và website |

Seed thêm sản phẩm mới và giữ giá đã sửa trong PostgreSQL. Giữ các phiên bản
Iglu đã phát hành để đọc sự kiện cũ. Sau khi sửa schema, khởi động lại Enrich
để tải cấu hình mới.

## Kiểm thử

```sh
.venv/bin/python -m unittest discover -s src/website/api/tests
```

Đặt `CDP_TEST_POSTGRES_DSN` để chạy thêm test PostgreSQL. Bộ kiểm thử tạo
database tạm và dọn database đó sau khi xong. Xem mục Kafka đến Gold ở trên
để kiểm chứng một hành trình từ đăng nhập đến Customer 360.

`data/source-runs/` lưu manifest và kết quả nghiệm thu trên máy local.
Runtime tạo log và PID trong `.cache/sources/`.
