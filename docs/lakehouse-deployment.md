# Vận hành Lakehouse

Chạy các lệnh từ thư mục gốc với Python 3.11, JDK 17 và môi trường `.venv`.
Spark chạy trên máy. Docker chỉ cần cho stack SeaweedFS/PostgreSQL và website
demo. [Hợp đồng dữ liệu](lakehouse-contract.md) mô tả bảng và quy tắc chất lượng.

| Stack | Catalog và nơi lưu dữ liệu | Cấu hình Spark |
| --- | --- | --- |
| Filesystem | Hadoop catalog và file Iceberg trong `data/lakehouse/warehouse` | `lakehouse-filesystem.conf` |
| Docker | PostgreSQL `:15434`, SeaweedFS `:8333` | `lakehouse-docker.conf` |
| Native Windows | PostgreSQL `:15434`, MinIO `:9000` | `lakehouse-native.conf` |
| AWS S3 | PostgreSQL `iceberg_s3` tại `:15434`, bucket S3 của nhóm | `lakehouse-s3.conf` |

Các cấu hình nằm ở `config/spark/`. Runtime Iceberg, AWS SDK bundle và driver
PostgreSQL nằm ở `tools/jars/`. Runner Windows tìm `winutils.exe` và
`hadoop.dll` trong `tools/hadoop/bin/`.

## Máy không có quyền cài dịch vụ

Khi không được cài PostgreSQL, MinIO, hoặc không được chạy Docker, dùng stack
**Filesystem**. Ở stack này Iceberg dùng Hadoop catalog: metadata và dữ liệu
đều nằm trong `data/lakehouse/warehouse` trên ổ đĩa, nên không có tiến
trình nào phải chạy nền và không cần quyền quản trị.

```powershell
.\scripts\run-pipeline.ps1 -Stack Filesystem
```

Kết quả mong đợi ở cuối:

```
passed: 32   failed: 0
all checks passed
```

Vì sao vẫn dùng được Iceberg: định dạng bảng, snapshot, partition và cơ
chế time travel là của Iceberg, không phụ thuộc catalog nào. Chỉ chỗ lưu
metadata thay đổi: JDBC catalog lưu trong database, Hadoop catalog lưu trong
thư mục `metadata/` cạnh dữ liệu.

Giới hạn của stack Filesystem: không có cơ chế lock, nên không chạy được
nhiều tiến trình ghi cùng lúc vào một bảng. Chạy tuần tự là đủ cho môi
trường dev.

Máy có Docker thì dùng stack Docker để có catalog PostgreSQL thật, tách
metadata khỏi dữ liệu như production:

```powershell
.\scripts\run-pipeline.ps1 -Stack Docker
```

## REES46 local

Dùng CSV gốc `data/REES46/2019-Oct.csv` để dựng Bronze, kiểm chứng Silver và
xuất Gold. Đặt `JAVA_HOME` trỏ tới JDK 17 trên máy.

```sh
python3.11 -m venv .venv
.venv/bin/python -m pip install -r src/lakehouse/requirements.txt
export PYSPARK_PYTHON="$PWD/.venv/bin/python" SPARK_LOCAL_IP=127.0.0.1
export CDP_SPARK_CONF="$PWD/config/spark/lakehouse-filesystem.conf"
export CDP_LOCAL_WAREHOUSE="$PWD/data/lakehouse/warehouse"
export PYSPARK_SUBMIT_ARGS='--driver-memory 6g pyspark-shell'

job=src.lakehouse
batch=rees46-2019-10-v1
for ddl in 01_bronze.sql 02_silver.sql 05_gold_rees46.sql; do
  .venv/bin/python -m "$job.admin.apply_ddl" --file "$ddl"
done
.venv/bin/python -m "$job.rees46.ingest" --source data/REES46/2019-Oct.csv --batch-id "$batch"
.venv/bin/python -m "$job.rees46.build_silver" --batch-id "$batch"
.venv/bin/python -m "$job.rees46.verify_silver" --batch-id "$batch"
.venv/bin/python -m "$job.rees46.build_gold" --batch-id "$batch" --expected-month 2019-10 \
  --csv data/reports/rees46-gold-daily-2019-10.csv
```

Gold công bố một batch Silver. Job ghi lại snapshot nguồn và đối chiếu từng
ngày sau khi ghi bảng. Tiêu chí nghiệm thu tháng 10/2019 là 31 ngày UTC và
42.448.764 sự kiện. Dùng `--verify-only` để kiểm chứng lại, hoặc
`--silver-snapshot-id` để tái hiện đúng snapshot.

```sh
.venv/bin/python -m pip install matplotlib
.venv/bin/python -m src.lakehouse.rees46.plot_daily_activity \
  data/reports/rees46-gold-daily-2019-10.csv data/reports/rees46-gold-daily-2019-10.png
```

Có thể khảo sát CSV bằng DuckDB trước khi nạp. Preview chỉ gồm các dòng đầu file.

```sh
.venv/bin/python -m src.lakehouse.rees46.profile_csv sample --rows 1000
.venv/bin/python -m src.lakehouse.rees46.profile_csv profile --full --output data/reports/rees46-full-new.json
```

## Pipeline mẫu bằng Docker

Cài Python dependencies trong `.venv` và khởi động Docker Desktop. Dùng
PowerShell 7 để chạy pipeline từ dữ liệu mẫu.

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r src/lakehouse/requirements.txt
.\scripts\run-pipeline.ps1 -Docker
.\scripts\lakehouse-docker.ps1 status
```

Trên macOS/Linux, dùng `.venv/bin/python` để cài dependency và
`pwsh ./scripts/run-pipeline.ps1 -Docker` để chạy. Hai bộ kiểm chứng mẫu
in kết quả riêng cho Bronze và Silver/Gold. Dùng
`./scripts/lakehouse-docker.ps1 stop` để dừng stack và giữ volume.

Chạy riêng từng job bằng runner chung.

```powershell
.\scripts\run-job.ps1 -Stack Docker admin.query --tables
.\scripts\run-job.ps1 -Stack Docker admin.diagnostics environment
.\scripts\run-job.ps1 -Stack Docker admin.diagnostics timezone
.\scripts\run-job.ps1 -Stack Filesystem admin.query --tables
```

## Triển khai REES46 trên AWS S3

Chuẩn bị AWS CLI, một profile có quyền đọc/ghi đúng bucket và kết nối catalog
PostgreSQL `iceberg_s3`. Cấu hình mặc định dùng
`s3://gr2-customer-data-platform/warehouse` ở `ap-southeast-2`. Runner dùng
profile `teamate` mặc định và nhận `-AwsProfile` khi dùng profile khác.

### Chạy Silver cho REES46 đã có Bronze trên AWS S3

Dùng đúng catalog quản lý bảng Bronze hiện có. Nếu dùng warehouse mới, cấu
hình bucket và catalog đích rồi chạy `01_bronze.sql` và `rees46.ingest` với
CSV gốc trước bước này. Snapshot và batch được lấy từ môi trường đích.

```powershell
$env:PYSPARK_SUBMIT_ARGS = '--driver-memory 6g pyspark-shell'
.\scripts\run-job.ps1 -Stack S3 rees46.verify_bronze
.\scripts\run-job.ps1 -Stack S3 admin.apply_ddl --file 02_silver.sql
.\scripts\run-job.ps1 -Stack S3 admin.query "SELECT snapshot_id FROM cdp.bronze.rees46_events.refs WHERE name = 'main'"
.\scripts\run-job.ps1 -Stack S3 admin.batch_report --table cdp.bronze.rees46_events
$BronzeSnapshot = Read-Host 'Bronze snapshot ID'
$Batch = Read-Host 'REES46 batch ID'
.\scripts\run-job.ps1 -Stack S3 rees46.build_silver --bronze-snapshot-id $BronzeSnapshot --batch-id $Batch
.\scripts\run-job.ps1 -Stack S3 rees46.verify_silver --bronze-snapshot-id $BronzeSnapshot --batch-id $Batch
```

Silver và quarantine ghi bằng hai commit Iceberg. Khi cần chạy lại, dùng cùng
snapshot và batch, sau đó đối soát lại cả hai bảng.

### Chạy Gold REES46 trên AWS S3

```powershell
.\scripts\run-job.ps1 -Stack S3 admin.apply_ddl --file 05_gold_rees46.sql
.\scripts\run-job.ps1 -Stack S3 admin.query "SELECT snapshot_id FROM cdp.silver.rees46_events.refs WHERE name = 'main'"
$SilverSnapshot = Read-Host 'Silver snapshot ID'
.\scripts\run-job.ps1 -Stack S3 rees46.build_gold --batch-id $Batch --silver-snapshot-id $SilverSnapshot --expected-month 2019-10 --csv data/reports/rees46-gold-daily-2019-10-s3.csv
```

Giữ batch ID, các snapshot và kết quả đối soát của lượt chạy S3. Có thể dùng
`admin.diagnostics s3` sau khi có namespace `bronze` để thử ghi/đọc một bảng
tạm. Trên macOS/Linux, có thể chạy cùng các module bằng Python với
`CDP_SPARK_CONF` trỏ tới cấu hình S3 và AWS credentials có sẵn trong môi trường.

## Windows native

Với PostgreSQL 18 và MinIO cài local, đặt `minio.exe` và `mc.exe` trong
`tools/bin/`. Script native dùng cluster trong
`%LOCALAPPDATA%\cdp-iceberg-catalog` và object storage trong `data/minio/`.

```powershell
.\scripts\lakehouse.ps1 start
.\scripts\run-job.ps1 -Stack Native admin.query --tables
.\scripts\lakehouse.ps1 stop
```

Dùng một stack local từ cổng catalog 15434 tại một thời điểm. Nếu runner chưa
tìm thấy JDK 17, đặt `CDP_JDK17` trỏ đúng thư mục cài đặt.

## Khi cần kiểm tra

| Dấu hiệu | Kiểm tra |
| --- | --- |
| Không kết nối được catalog | Stack đã chạy, cổng 15434 và tên database trong Spark config |
| Không đọc/ghi được S3 | Region, profile, bucket và quyền truy cập |
| Thiếu bảng | Chạy DDL theo thứ tự và kiểm tra với `admin.query --tables` |
| Lệch ngày hoặc giờ | Chạy `admin.diagnostics timezone` và kiểm tra cấu hình UTC |
| Số dòng sai | Dùng `admin.batch_report` và đối chiếu batch/snapshot trước khi chạy lại |

Xem [vận hành website](operations.md) để chạy luồng Kafka thật từ nguồn đến Gold.
