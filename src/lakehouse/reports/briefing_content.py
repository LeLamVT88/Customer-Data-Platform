"""Content of the supervisor briefing.

The figures were read back from the real S3 bucket and from the real
verification run of 2026-11-26.
"""

from __future__ import annotations

# ── the headline result ──────────────────────────────────────────────────────

HEADLINE = [
    ["Dữ liệu thật trên AWS S3", "42.448.764 dòng REES46 (tháng 10/2019)"],
    ["Số partition", "31 — mỗi ngày một partition"],
    ["Số file Parquet", "44 file, 1,57 GB"],
    ["Dung lượng", "từ 5,28 GB CSV gốc còn 1,57 GB Parquet ZSTD"],
    ["Bảng Bronze", "rees46_events, web_events, web_events_failed, business_cdc"],
    ["Kiểm chứng", "34/34 điều kiện PASS trên S3 thật"],
    ["Số dòng khớp file nguồn", "42.448.764 = 42.448.764 ✓"],
    ["Mã nguồn", "17 file, +1.032 dòng, 5 commit"],
    ["Ảnh hưởng hệ thống cũ", "không đổi một dòng DDL nào"],
]

# ── what the architecture looks like ─────────────────────────────────────────

ARCHITECTURE = [
    ["Iceberg Catalog", "PostgreSQL 18 (port 15434, database iceberg_s3)",
     "Chỉ giữ metadata: schema, partition, snapshot, manifest"],
    ["Object Storage", "AWS S3 — bucket gr2-customer-data-platform",
     "Giữ dữ liệu thật dưới dạng Parquet nén ZSTD"],
    ["Compute", "Apache Spark 3.5.8 + Iceberg 1.11",
     "Đọc/ghi qua S3FileIO, không copy dữ liệu về máy"],
]

# ── the four sources ─────────────────────────────────────────────────────────

SOURCES = [
    ["rees46_events", "CSV thương mại điện tử (Kaggle)",
     "42.448.764", "31", "Đã xong — dữ liệu thật đầy đủ"],
    ["web_events", "Snowplow enriched TSV qua Kafka",
     "200", "1", "Còn dữ liệu mẫu — cần Kafka + Enrich"],
    ["web_events_failed", "Sự kiện bị Enrich từ chối",
     "0", "0", "Sẽ có dữ liệu khi nguồn web chạy thật"],
    ["business_cdc", "PostgreSQL nghiệp vụ qua Debezium",
     "120", "1", "Còn dữ liệu mẫu — cần Debezium connector"],
]

# ── the four decisions, with the reason ─────────────────────────────────────

DECISIONS = [
    {
        "title": "Tách metadata S3 khỏi metadata local",
        "problem": (
            "MinIO local và S3 thật cùng trỏ tới một catalog sẽ gây xung đột: "
            "stack local sẽ 'sở hữu' các bảng mà file lại nằm trên S3. Xóa bảng ở "
            "local sẽ xóa luôn con trỏ của bảng trên S3."
        ),
        "decision": (
            "Tạo database PostgreSQL riêng tên iceberg_s3 cho stack S3. "
            "Stack local vẫn dùng database iceberg."
        ),
        "why": (
            "Không sửa được bản chất của việc dùng chung metadata. Tách catalog "
            "là cách duy nhất để hai stack cùng tồn tại mà không tranh chấp quyền "
            "sở hữu bảng."
        ),
        "proof": "Bảng trên S3 vẫn đọc được sau khi stack local chạy song song.",
    },
    {
        "title": "Không để secret nào nằm trong file cấu hình",
        "problem": (
            "Gán trực tiếp s3.access-key-id và s3.secret-access-key vào file config "
            "sẽ khiến secret nằm trong git và trong Spark event log."
        ),
        "decision": (
            "Bỏ hẳn hai property khỏi file. Iceberg 1.11 tự dùng "
            "DefaultCredentialsProvider của AWS SDK, đọc biến môi trường. "
            "scripts/run-job.ps1 -Stack S3 export biến đó từ AWS CLI profile."
        ),
        "why": (
            "Chuỗi credential mặc định của AWS SDK hoạt động ngay, đồng thời "
            "secret không bao giờ chứa trong file, trong git hay trong log. "
            "Cùng một cấu hình chạy được cho cả người dùng có IAM role và người "
            "dùng có khóa tĩnh."
        ),
        "proof": "Không có chuỗi khóa nào trong file cấu hình hay trong lịch sử git.",
    },
    {
        "title": "Chia nhỏ file khi ghi để không bị nghẽn cổ chai",
        "problem": (
            "Iceberg mặc định hash-distribute theo partition. Cả tháng 10/2019 "
            "rơi vào đúng một partition theo ngày, nên sẽ chỉ có một task ghi "
            "toàn bộ 42 triệu dòng ra một file Parquet khổng lồ."
        ),
        "decision": (
            "Ba thay đổi cùng nhau: stage bằng DuckDB thành 16 bucket Parquet theo "
            "hash(user_id), repartition 16 phần trước khi ghi, và đặt "
            "'write.distribution-mode' = 'none' để Iceberg không shuffle lại."
        ),
        "why": (
            "Không sửa cấu trúc partition, vì làm vậy sẽ mất hiệu lực cắt theo "
            "ngày mà Iceberg cung cấp. Giải pháp đúng là làm phân mảnh cách ghi "
            "file, không đụng vào luồ dữ liệu."
        ),
        "proof": "44 file, mỗi file khoảng 20-50 MB, đều nhau về kích thước.",
    },
    {
        "title": "Kiểm tra nguồn trước khi nạp 42 triệu dòng",
        "problem": (
            "File thật ghi timestamp theo định dạng '2019-10-01 00:00:00 UTC', "
            "khác với bản mẫu '2019-10-01T00:00:00'. Job cast ở chế độ ANSI nên "
            "một giá trị không parse sẽ làm cả batch abort."
        ),
        "decision": (
            "Viết check_rees46_source.py kiểm tra header, định dạng timestamp và "
            "event_date trước khi ghi. Sau đó mới nạp toàn bộ dữ liệu."
        ),
        "why": (
            "Kiểm tra sau khi ghi 42 triệu dòng thì tốn tài. Kiểm tra trước chỉ "
            "mất vài chục giây. Với một lần nạp lớn, kiểm tra trước luôn có giá "
            "rẻ hơn nhiều lần."
        ),
        "proof": "31 partition đúng từng ngày, 0 dòng sai event_date.",
    },
    {
        "title": "Xóa file mồ côi bằng cách so sánh với catalog",
        "problem": (
            "Sau khi xóa một batch, Iceberg chỉ bỏ tham chiếu trong catalog "
            "nhưng file Parquet cũ vẫn nằm trong bucket và vẫn tính tiền thuê."
        ),
        "decision": (
            "purge_orphan_files.py liệt kê key thực sự trong S3, đối chiếu với "
            "file mà catalog trỏ tới, và chỉ xóa phần chênh lệch. Có tham số "
            "--dry-run để xem trước."
        ),
        "why": (
            "Công cụ xóa file phải dựa trên catalog, không được xóa theo mẫu hay "
            "theo thời gian. Chỉ file nào không snapshot nào trỏ tới mới bị xóa, "
            "nên không thể mất dữ liệu."
        ),
        "proof": "Sau khi purge, bucket không còn file nào không được tham chiếu.",
    },
]

# ── the problems hit, and what each one taught ──────────────────────────────

PROBLEMS = [
    [
        "Profile AWS mặc định bị hỏng",
        "Session SSO đã hết hạn, mọi lệnh aws đều báo lỗi xác thực",
        "Dùng profile 'teamate' (IAM user với khóa tĩnh) qua cả wrapper",
    ],
    [
        "Region của bucket lệch với profile",
        "Profile nói ap-southeast-1, bucket thật ở ap-southeast-2",
        "Đặt client.region theo bucket, không theo profile",
    ],
    [
        "Iceberg 1.11 không có property 's3.region'",
        "Property sai tên bị bỏ qua im lặng, không báo lỗi",
        "Đọc constant pool trong jar để xác nhận tên đúng: client.region",
    ],
    [
        "Path-style access không dùng được với AWS",
        "MinIO cần path-style, AWS cần virtual-hosted",
        "Tách hẳn config S3 khỏi config local",
    ],
    [
        "Timestamp hiển thị lệch 7 giờ",
        "PySpark đổi sang timezone máy (GMT+7) khi collect sang Python",
        "So sánh timestamp trong SQL, nơi dữ liệu thực sự nằm",
    ],
    [
        "Cả tháng nằm trong một partition",
        "Một task sẽ ghi toàn bộ 42 triệu dòng ra một file",
        "Chia staged data + repartition + distribution-mode none",
    ],
    [
        "Upload song song bị throttle",
        "Multipart threshold mặc định 8 MB, chỉ 3 lần thử lại",
        "Nâng lên 64 MB, 8 thread, 8 lần retry",
    ],
    [
        "Batch mẫu còn sót sau khi nạp dữ liệu thật",
        "Ghi đè theo batch không xóa batch cũ",
        "purge_batch.py gỡ theo batch, purge_orphan_files.py dọn file mồ côi",
    ],
]

# ── what is verified ─────────────────────────────────────────────────────────

VERIFIED = [
    "Số dòng khớp chính xác file nguồn: 42.448.764",
    "31 partition, đúng một partition cho từng ngày của tháng",
    "Khóa dedup (source_file_checksum, source_row_number) duy nhất trên 42,4 triệu dòng",
    "currency luôn NULL — REES46 không mang thông tin tiền tệ",
    "event_date khớp to_date(event_time) trên mọi dòng, 0 dòng NULL",
    "source_file_checksum luôn có, mọi dòng đều truy vết được về file gốc",
    "Time travel đọc được snapshot cũ: 42.468.764 dòng trước khi purge",
    "Plan đọc có partition pruning: [filters=event_date = 18170]",
    "Toàn bộ file nằm dưới s3://gr2-customer-data-platform/warehouse",
]

# ── what is not done yet ─────────────────────────────────────────────────────

TODO = [
    [
        "web_events",
        "200 dòng mẫu",
        "Kafka + Snowplow Enrich + collector",
        "Hạ tầng chưa chạy: Kafka tắt, Docker daemon tắt",
    ],
    [
        "business_cdc",
        "120 dòng mẫu",
        "PostgreSQL nghiệp vụ + Debezium connector",
        "PostgreSQL nghiệp vụ ở cổng 15433 không phản hồi",
    ],
    [
        "Tầng Silver",
        "Chưa có",
        "Bảng Silver + quarantine + cờ chất lượng",
        "Cần thêm partition và file, nên phải xem lại partition rewrite",
    ],
    [
        "Tầng Gold",
        "Chưa có",
        "Các bảng phân tích cuối",
        "Phụ thuộc vào Silver",
    ],
]

# ── the commit trail ─────────────────────────────────────────────────────────

COMMITS = [
    ["dd8c576", "feat(lakehouse): build the Bronze layer on AWS S3", "9 file, +451"],
    ["9144517", "feat(lakehouse): scale the REES46 ingestion to the full 42.4M rows", "5 file, +269"],
    ["112919d", "feat(lakehouse): add the batch and orphan file tooling for S3", "3 file, +166"],
    ["774fc5d", "docs(lakehouse): document the S3 ingestion of the full REES46 month", "1 file, +18"],
    ["6629eb6", "feat(lakehouse): add the acceptance check for the REES46 ingestion on S3", "1 file, +128"],
]


WHY_TABLE = [
    [
        "Nguồn CDC có insert, update, delete và tombstone xen kẽ",
        "Row-level delete (format-version 2)",
        "Xóa một dòng không phải viết lại cả file",
    ],
    [
        "Ba nguồn đặc tính rất khác nhau phải nằm chung một lakehouse",
        "Tách metadata khỏi storage",
        "Một catalog chung, nhiều nguồn ghi vào; Silver/Gold hợp nhất được",
    ],
    [
        "Quarantine phải giữ cả lý do lẫn chi tiết lỗi",
        "Snapshot bất biến",
        "Bản ghi cũ không bị ghi đè nên đọc lại được nguyên trạng",
    ],
    [
        "Schema còn đang tiến hoá, hợp đồng còn câu hỏi chưa chốt",
        "Nâng cấp bằng metadata operation",
        "Thêm cột, đổi kiểu, đổi partition spec — không copy 42 triệu dòng",
    ],
    [
        "Job phải chạy lại được mà không nhân đôi dữ liệu",
        "Transaction semantics",
        "Ghi đè theo batch là idempotent; đã kiểm chứng chạy hai lần, số dòng không đổi",
    ],
    [
        "Dữ liệu không được khoá vào một hãng",
        "Hệ sinh thái engine rộng",
        "Spark, Flink, Trino, Athena, Snowflake, BigQuery đều đọc được",
    ],
]

WHY_OPENING = (
    "Iceberg được chọn không phải vì nó nổi tiếng, mà vì bối cảnh cụ thể của dự án "
    "này đòi hỏi đúng những tính năng đó. Bảng dưới đối chiếu từng yêu cầu của "
    "hợp đồng dữ liệu với tính năng đáp ứng."
)

WHY_CLOSING = (
    "Delta Lake và Hudi cũng đáp ứng được phần lớn các yêu cầu trên, đặc biệt là "
    "row-level delete. Điểm khiến chọn Iceberg là sự rộng của hệ sinh thái engine, "
    "cộng với việc Iceberg có sẵn bộ tính năng maintenance mà dự án sẽ đòi hỏi về "
    "sau: rewrite data files để gộp file nhỏ, expire snapshot để dọn lịch sử, và "
    "xóa file mồ côi — công cụ cuối đã phải tự viết, và nó dùng chính cơ chế so "
    "sánh với catalog đó."
)
