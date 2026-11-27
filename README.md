# Customer Data Platform

Dự án chuẩn bị hai nguồn cho một Lakehouse chung: dữ liệu lịch sử REES46 và
website demo (hành vi Snowplow/Kafka cùng nghiệp vụ PostgreSQL/Debezium).
Lakehouse REES46 cũ đã được gỡ ngày 12/11/2026.

Lakehouse dùng **Apache Iceberg** trên **Apache Spark 3.5**, chia ba tầng:

| Tầng | Nội dung |
| --- | --- |
| Bronze | Dữ liệu thô, ghi theo batch idempotent, có cột truy vết nguồn |
| Silver | Chuẩn hoá, đánh dấu chất lượng, tách phần nhiễm sang quarantine |
| Gold | Behaviour mart và business mart phục vụ phân tích |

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

## Chạy pipeline lakehouse

Stack đầy đủ chạy trong Docker, nên không cần cài PostgreSQL hay MinIO:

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
