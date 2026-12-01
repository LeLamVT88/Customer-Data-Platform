# Customer Data Platform

Dự án xây Lakehouse phân tích dữ liệu lịch sử từ CSV REES46. Website demo
minh họa cách áp dụng cùng kiến trúc cho dữ liệu doanh nghiệp, với hành vi qua
Snowplow/Kafka và nghiệp vụ qua PostgreSQL/Debezium.

Lakehouse dùng **Apache Iceberg** trên **Apache Spark 3.5**, chia ba tầng:

| Tầng | Nội dung |
| --- | --- |
| Bronze | Dữ liệu thô, ghi theo batch idempotent, có cột truy vết nguồn |
| Silver | Chuẩn hoá, đánh dấu chất lượng, tách phần nhiễm sang quarantine |
| Gold | Hoạt động REES46 theo ngày, hành vi và giao dịch của website demo |

Xem [tiến độ](docs/project-plan.md), [hợp đồng dữ liệu](docs/lakehouse-contract.md),
[vận hành Lakehouse](docs/lakehouse-deployment.md) và [vận hành website](docs/operations.md).

| Thư mục | Nội dung |
| --- | --- |
| `src/website/` | Website, API, nguồn Kafka/CDC, bot tracking và catalog seed chung |
| `src/lakehouse/` | Pipeline Iceberg Bronze → Silver → Gold và bộ kiểm chứng |
| `config/website/` | Catalog mẫu, schema PostgreSQL, Kafka và Snowplow |
| `config/spark/` | Cấu hình Spark/Iceberg cho local stack, Docker stack và AWS S3 |
| `config/docker/` | Compose file cho các stack nguồn và stack lakehouse |
| `scripts/` | Script chạy job, pipeline và quản lý stack |
| `tools/jars/` | Iceberg Spark runtime, Iceberg AWS bundle, JDBC driver PostgreSQL |

## Tìm job Lakehouse

| Thư mục trong `src/lakehouse/` | Nội dung |
| --- | --- |
| [`rees46/`](src/lakehouse/rees46) | Luồng chính từ CSV đến Gold. Bắt đầu với `ingest.py`, `build_silver.py` và `build_gold.py`. |
| [`website/`](src/lakehouse/website) | Luồng minh họa, chia thành `bronze/`, `silver/`, `gold/` và `samples/`. |
| [`sql/`](src/lakehouse/sql) | DDL tạo bảng Iceberg. `05_gold_rees46.sql` tạo bảng Gold cho REES46. |
| [`admin/`](src/lakehouse/admin) | Tạo bảng, truy vấn, chẩn đoán và bảo trì. |
| [`checks/`](src/lakehouse/checks) | Kiểm chứng tích hợp nhiều nguồn. Các bộ kiểm chứng riêng nằm cùng luồng. |
| [`common/`](src/lakehouse/common) | Phiên Spark và quy tắc chất lượng dùng chung. |
| [`reports/`](src/lakehouse/reports) | Tạo tài liệu Word về kiến trúc và tiến độ. |

Chạy các job Python theo tên module từ thư mục gốc. Trên PowerShell, chọn
`Filesystem`, `Docker`, `Native` hoặc `S3` qua `scripts/run-job.ps1`.
`lakehouse.ps1` quản lý stack Windows native. `lakehouse-docker.ps1` quản lý
container. Tiện ích xuất Word sang PDF nằm trong [`scripts/reports/`](scripts/reports).

```powershell
.\scripts\run-job.ps1 -Stack Filesystem admin.query --tables
```

## Chạy REES46 trên máy local

Luồng chính dùng Spark và Iceberg trên hệ thống tệp local. Chạy từ CSV
`data/REES46/2019-Oct.csv` tới bảng `cdp.gold.rees46_daily_activity`, sau đó xuất
CSV và biểu đồ theo ngày. Xem [lệnh chạy và đối soát](docs/lakehouse-deployment.md#rees46-local).

## Chạy pipeline mẫu

```powershell
.\scripts\run-pipeline.ps1 -Docker
```

Docker chạy PostgreSQL và SeaweedFS. PySpark và JDK chạy trên máy. Xem
[cách cài và chạy](docs/lakehouse-deployment.md#pipeline-mẫu-bằng-docker).

## Khởi chạy nguồn demo

```sh
.venv/bin/python -m pip install -r src/website/requirements.txt
.venv/bin/python -m src.website.sources.runtime up
```

Website mở tại `http://127.0.0.1:8081/`. Xem [kịch bản Kafka đến Gold](docs/operations.md#kafka-đến-gold)
để truy vết một đơn hàng tới bảng giao dịch và Customer 360.
