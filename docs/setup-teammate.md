# Chạy dự án trên máy mới (không cần cài PostgreSQL / MinIO)

Tài liệu này dành cho đồng đội muốn chạy pipeline Iceberg mà **không cài
PostgreSQL hay MinIO trên máy**. Toàn bộ catalog và object storage chạy
trong Docker.

> Nguyên lý: Iceberg tách metadata (catalog) khỏi dữ liệu (object storage).
> Catalog là một database PostgreSQL, dữ liệu là các file Parquet. Chỉ cần
> hai dịch vụ này là pipeline chạy được, không cần Snowplow, Kafka hay Debezium.

---

## 1. Yêu cầu

| Thứ | Cần có | Ghi chú |
| --- | --- | --- |
| Docker Desktop | ✅ | Bật WSL 2 backend nếu trên Windows |
| JDK 17 | ✅ | Spark 3.5 không chạy được với JDK 21 |
| Python 3.10+ | ✅ | Cho PySpark |
| PowerShell 7+ | ✅ | Chỉ cần trên Windows |

> `tools/jars/` và `tools/hadoop/` đã có trong repository, nên clone về là
> chạy được, không phải tải thêm gì. JDK 17 được tìm tự động, kể cả khi
> bạn cài ở m��t chỗ khác. Nếu script không tìm thấy, đặt biến môi
> trường `CDP_JDK17` trỏ về thư mục JDK 17.

Chưa có JDK 17 thì xem phần [7. Xử lý sự cố](#7-xử-lý-sự-cố).

---

## 2. Cài đặt lần đầu

**Windows (PowerShell):**

```sh
git clone https://github.com/LeLamVT88/Customer-Data-Platform.git
cd Customer-Data-Platform

python -m venv .venv
.venv\Scripts\pip install -r src\pipelines\requirements.txt
```

**Linux hoặc macOS:**

```sh
git clone https://github.com/LeLamVT88/Customer-Data-Platform.git
cd Customer-Data-Platform

python3 -m venv .venv
.venv/bin/pip install -r src/pipelines/requirements.txt
```

`tools/jars/` đã chứa sẵn Iceberg Spark runtime, Iceberg AWS bundle và JDBC
driver PostgreSQL, nên không cần tải thêm.

---

## 3. Chạy pipeline

Một lệnh là xong:

```powershell
.\scripts\run-pipeline.ps1 -Docker
```

Trên Linux hoặc macOS dùng `pwsh` thay vì `powershell`:

```sh
pwsh ./scripts/run-pipeline.ps1 -Docker
```

Lệnh này:

1. Bật container catalog (PostgreSQL) và container storage (SeaweedFS).
2. Chạy DDL cho Bronze, Silver, Gold.
3. Sinh dữ liệu mẫu.
4. Nạp Bronze, dựng Silver, dựng Gold.
5. Chạy bộ kiểm tra và in kết quả.

Kết quả mong đợi ở cuối:

```
passed: 32   failed: 0
all checks passed
```

---

## 4. Các lệnh khác

```powershell
# Trạng thái stack
.\scripts\lakehouse-docker.ps1 status

# Dừng stack (dữ liệu được giữ trong Docker volume)
.\scripts\lakehouse-docker.ps1 stop

# Xoá sạch catalog và dữ liệu, dựng lại từ đầu
.\scripts\lakehouse-docker.ps1 reset

# Xem log của container
.\scripts\lakehouse-docker.ps1 logs
```

Chạy từng bước riêng:

```powershell
.\scripts\run-job-docker.ps1 src\pipelines\lakehouse\apply_ddl.py --file 01_bronze.sql
.\scripts\run-job-docker.ps1 src\pipelines\lakehouse\ingest_rees46.py `
    --source data\REES46\sample.csv --batch-id demo-v1
.\scripts\run-job-docker.ps1 src\pipelines\lakehouse\verify_lakehouse.py
```

---

## 5. Cổng và dữ liệu

| Dịch vụ | Cổng | Nội dung |
| --- | --- | --- |
| Catalog | 15434 | Metadata Iceberg, database `iceberg` |
| Storage | 8333 | File Parquet, bucket `cdp` |

Dữ liệu nằm trong hai Docker volume:

```sh
docker volume ls | grep cdp-lakehouse
```

Volume được giữ lại khi `stop`, và chỉ bị xoá khi `reset`.

---

## 6. Vì sao dùng SeaweedFS thay cho MinIO

Image MinIO server không còn được phát hành trên Docker Hub, nên không thể
`docker pull minio/minio`. SeaweedFS nói chung API S3, nên driver
`S3FileIO` của Iceberg và toàn bộ job không phải đổi một dòng nào.

Cấu hình Spark tương ứng nằm ở `config/spark/lakehouse-docker.conf`:

```
spark.sql.catalog.cdp.s3.endpoint http://127.0.0.1:8333
spark.sql.catalog.cdp.s3.path-style-access true
```

Stack native (`scripts/lakehouse.ps1`) vẫn dùng MinIO ở cổng 9000 và config
`config/spark/lakehouse.conf`. Hai stack không dùng chung dữ liệu.

---

## 7. Xử lý sự cố

**`Docker is installed but not running`**
Mở Docker Desktop và đợi đến khi biểu tượng báo đã sẵn sàng.

**`JDK 17 not found`**
Cài JDK 17, hoặc trỏ script về JDK của bạn:

```powershell
$env:CDP_JDK17 = 'C:\Program Files\Java\jdk-17'
```

Script tự tìm theo thứ tự: `CDP_JDK17`, `JAVA_HOME`, `JDK17_HOME`, JDK
đang nằm trên `PATH`, rồi các thư mục cài đặt thông dụng. Chỉ JDK bản 17
mới được chấp nhận, vì Spark 3.5 lỗi với JDK mới hơn.

**`Hadoop home directory C:\hadoop does not exist`**
Chỉ xảy ra khi chạy Python trực tiếp thay vì qua script. Script runner đã
tự trỏ `HADOOP_HOME` về `tools/hadoop`. Nếu cần chạy tay:

```powershell
$env:HADOOP_HOME = "$PWD\tools\hadoop"
$env:PATH = "$env:JAVA_HOME\bin;$env:HADOOP_HOME\bin;$env:PATH"
```

**`The access key ID you provided does not exist`**
Kiểm tra `AWS_ACCESS_KEY_ID` và `AWS_SECRET_ACCESS_KEY` trong
`config/spark/lakehouse-docker.conf` có khớp với `environment` trong
`config/docker/compose.lakehouse.yml` không.

**Cổng 15434 hoặc 8333 đã bị chiếm**
Đổi cổng trong `config/docker/compose.lakehouse.yml` và trong
`config/spark/lakehouse-docker.conf` cho khớp.

---

## 8. Chạy trên AWS S3 thật

Pipeline trên S3 thật dùng stack khác, không cần Docker:

```powershell
.\scripts\run-job-s3.ps1 src\pipelines\lakehouse\apply_ddl.py --file 01_bronze.sql
```

Stack này dùng bucket `s3://gr2-customer-data-platform/warehouse` ở region
`ap-southeast-2` và catalog PostgreSQL local ở cổng 15434, nên catalog
PostgreSQL vẫn phải chạy (`.\scripts\lakehouse.ps1 start`). Credential AWS
được lấy từ AWS CLI profile và không lưu trong file nào.
