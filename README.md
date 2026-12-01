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

Tài liệu:

- [Cài đặt nhanh cho đồng đội](docs/setup-teammate.md)
- [Kiến trúc và tiến độ](docs/project-plan.md)
- [Hợp đồng dữ liệu Lakehouse chung](docs/lakehouse-contract.md)
- [Hướng dẫn triển khai Iceberg](docs/lakehouse-deployment.md)
- [Vận hành, kiểm thử và dữ liệu kiểm chứng](docs/operations.md)
- [Cấu trúc code demo](src/demo/README.md)

Cấu trúc mã nguồn:

| Thư mục | Nội dung |
| --- | --- |
| `src/demo/` | Website, API, nguồn Kafka/CDC, bot tracking và catalog seed chung |
| `src/pipelines/lakehouse/` | Pipeline Iceberg Bronze → Silver → Gold và bộ kiểm chứng |
| `config/spark/` | Cấu hình Spark/Iceberg cho local stack, Docker stack và AWS S3 |
| `config/docker/` | Compose file cho các stack nguồn và stack lakehouse |
| `scripts/` | Script chạy job, pipeline và quản lý stack |
| `tools/jars/` | Iceberg Spark runtime, Iceberg AWS bundle, JDBC driver PostgreSQL |

## Chạy REES46 trên máy local

Luồng chính dùng Spark và Iceberg trên hệ thống tệp local. Chạy từ CSV
`data/REES46/2019-Oct.csv` tới bảng `cdp.gold.rees46_daily_activity`, sau đó xuất
CSV và biểu đồ theo ngày. Xem [lệnh chạy và đối soát](docs/lakehouse-deployment.md#rees46-local).

## Chạy pipeline minh họa

Docker chạy PostgreSQL và SeaweedFS. PySpark và JDK chạy trên máy.

```powershell
python -m venv .venv
.venv\Scripts\pip install -r src\pipelines\requirements.txt

.\scripts\run-pipeline.ps1 -Docker
```

Lệnh này dựng catalog (PostgreSQL) và object storage (SeaweedFS) trong
Docker, chạy DDL, nạp dữ liệu mẫu, dựng Bronze → Silver → Gold rồi chạy bộ
kiểm chứng. Kết quả mong đợi:

```
passed: 32   failed: 0
all checks passed
```

Chi tiết, gồm cách xử lý sự cố và cách chạy trên AWS S3 thật, nằm ở
[docs/setup-teammate.md](docs/setup-teammate.md).
Xem [kịch bản website qua Kafka tới Gold](docs/lakehouse-deployment.md#gold-website-demo)
để đối chiếu một đơn hàng từ website tới bảng giao dịch và Customer 360.

## Chạy nguồn demo

Khởi chạy nguồn demo từ root, sau khi cài Docker và Python dependencies:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r src/demo/requirements.txt
.venv/bin/python -m src.demo.sources.runtime up
.venv/bin/python -m src.demo.sources.verify --restart-kafka
```

Website: http://127.0.0.1:8081/. Dừng và giữ dữ liệu:

```sh
.venv/bin/python -m src.demo.sources.runtime down
```
