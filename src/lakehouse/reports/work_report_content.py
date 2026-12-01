"""Content of the daily work report.

The prose lives apart from the renderer so it can be reviewed without
touching the docx plumbing. Every number here comes from a run of that day.
"""

from __future__ import annotations

COVER_FACTS = [
    ["Ngày làm việc", "26/11/2026"],
    ["Phạm vi", "Đưa tầng Bronze của Lakehouse Iceberg lên AWS S3 thật"],
    ["Kết quả chính", "42.448.764 dòng REES46 đã nằm trên S3, 31 partition"],
    ["Mã nguồn thay đổi", "17 file, +1.032 dòng, 5 commit"],
    ["Kiểm chứng", "34/34 kiểm tra Bronze đạt trên dữ liệu 42,4 triệu dòng"],
    ["Dung lượng S3", "71 object, 1,57 GB (từ 5,28 GB CSV gốc)"],
    ["Ảnh hưởng", "Không đổi một dòng DDL nào; MinIO local vẫn chạy nguyên"],
]

COMMITS = [
    ["dd8c576", "15:07", "feat(lakehouse): build the Bronze layer on AWS S3", "9 file, +451"],
    ["9144517", "15:38", "feat(lakehouse): scale the REES46 ingestion to the full 42.4M rows", "5 file, +269"],
    ["112919d", "16:05", "feat(lakehouse): add the batch and orphan file tooling for S3", "3 file, +166"],
    ["774fc5d", "16:07", "docs(lakehouse): document the S3 ingestion of the full REES46 month", "1 file, +18"],
    ["6629eb6", "16:10", "feat(lakehouse): add the acceptance check for the REES46 ingestion on S3", "1 file, +128"],
]

S3_LAYOUT = [
    ["rees46_events", "44", "1.569.583.762 B", "31 partition (10-01 đến 10-31)", "42.448.764"],
    ["web_events", "1", "76.287 B", "1 partition (2026-11-19)", "200"],
    ["business_cdc", "1", "16.848 B", "1 partition (2026-11-19)", "120"],
    ["web_events_failed", "0", "0 B", "chưa có bản ghi lỗi", "0"],
]

EVENT_TYPES = [
    ["view", "40.779.399", "96,07%"],
    ["cart", "926.516", "2,18%"],
    ["purchase", "742.849", "1,75%"],
]


PROBLEMS = [
    {
        "title": "Profile AWS mặc định bị hỏng",
        "symptom": (
            "Mọi lệnh aws đều trả lỗi ValidationException: 'The provided "
            "authorization grant is invalid, expired, revoked, or malformed'."
        ),
        "cause": (
            "Profile 'default' trong ~/.aws/config dùng SSO (login_session trỏ về "
            "arn:aws:iam::850146467900:root) và session SSO đã hết hạn. Profile "
            "'teamate' trong ~/.aws/credentials là IAM user với khóa tĩnh, vẫn còn."
        ),
        "fix": (
            "Chạy mọi lệnh aws với --profile teamate. Wrapper scripts/run-job.ps1 -Stack S3 "
            "cũng hardcode profile này để mọi người dùng không phải tự đo lại."
        ),
        "why": (
            "Không tạo thêm credential mới. Profile 'teamate' là tài khoản đã được "
            "cấp quyền cho chính dự án này, đúng là nguồn duy nhất còn hiệu lực."
        ),
    },
    {
        "title": "Region của bucket lệch với profile",
        "symptom": (
            "aws s3api get-bucket-location trả về ap-southeast-2, trong khi cả "
            "profile 'teamate' và 'default' đều khai báo ap-southeast-1."
        ),
        "cause": (
            "Profile cấu hình region mặc định của người dùng, không phải region của "
            "bucket. Khi client gõ sai region, AWS trả về redirect 301 và client "
            "không thể theo redirect với request đã có chữ ký."
        ),
        "fix": (
            "Đặt region ap-southeast-2 trong run-job.ps1 -Stack S3, và gán giá trị "
            "spark.sql.catalog.cdp.client.region trong file config S3."
        ),
        "why": (
            "Region là thuộc tính của bucket, không phải của tài khoản. Phải lấy từ "
            "bucket luôn, và đọc một lần rồi dùng lại cho mọi nơi."
        ),
    },
    {
        "title": "Iceberg 1.11 không có property 's3.region'",
        "symptom": (
            "Bản đặt sẵn 'spark.sql.catalog.cdp.s3.region' theo thói quen nhưng "
            "Iceberg bỏ qua property tên sai, không báo lỗi."
        ),
        "cause": (
            "Iceberg 1.11 chuyển region sang AWS client ở tầng AWS SDK. Tên "
            "property thực sự là 'client.region'. Đọc sai tên không lỗi, chỉ không "
            "có tác dụng, và SDK rục xuống region mặc định của nó."
        ),
        "fix": (
            "Đọc constant pool của class trong jar để xác nhận tên property, rồi "
            "dùng 'client.region'."
        ),
        "why": (
            "Property sai tên bị bỏ qua im lặng, không phải báo lỗi. Chỉ đọc trong "
            "jar mới biết chính xác tên có hiệu lực."
        ),
    },
    {
        "title": "Path-style access không đúng với AWS",
        "symptom": (
            "Nếu bật 's3.path-style-access', mọi request đọc lên S3 thật bài sẽ "
            "trả về lỗi NoSuchBucket."
        ),
        "cause": (
            "MinIO chạy local, phải dùng đường 'http://127.0.0.1:9000/bucket/key'. "
            "AWS dùng dạng virtual-hosted, bucket nằm trong tên host."
        ),
        "fix": (
            "Đặt 's3.path-style-access false' và bỏ hẳn 's3.endpoint' để không còn "
            "trỏ endpoint nào, SDK tự dùng endpoint thật của AWS."
        ),
        "why": (
            "Đây là khác biệt giữa kho dùng S3-compatible và S3 thật. Config S3 "
            "phải tách hoàn toàn khỏi config local."
        ),
    },
    {
        "title": "Secret bị ghi vào file config",
        "symptom": (
            "Nếu gán trực tiếp 's3.access-key-id' và 's3.secret-access-key' vào "
            "file config, secret sẽ nằm trong git và trong Spark event log."
        ),
        "cause": (
            "Iceberg mặc định ưu tiên các property này khi chúng tồn tại."
        ),
        "fix": (
            "Bỏ hẳn hai property khỏi file config. Iceberg 1.11 khi không thấy "
            "chúng sẽ tự dùng DefaultCredentialsProvider của AWS SDK, đọc "
            "AWS_ACCESS_KEY_ID và AWS_SECRET_ACCESS_KEY từ môi trường. "
            "run-job.ps1 -Stack S3 export hai biến đó từ AWS CLI profile, không ghi ra "
            "file nào."
        ),
        "why": (
            "Chuỗi credential mặc định của AWS SDK hơn là dùng ngay, đồng thời "
            "secret không bao giờ chứa trong file, trong git hay trong log."
        ),
    },
]


INGEST_PROBLEMS = [
    {
        "title": "File REES46 thật không tồn tại trên máy",
        "symptom": (
            "Thư mục data/REES46 chỉ có sample.csv 1,64 MB. File thật theo tài "
            "liệu là 2019-Oct.csv, 5.668.612.855 byte, 42.448.764 dòng."
        ),
        "cause": (
            "Thư mục /data/ được .gitignore, nên file 5,28 GB không bao giờ được "
            "commit. Nó tồn tại trên máy này hay máy khác."
        ),
        "fix": (
            "Tìm toàn ổ đĩa bằng Get-ChildItem -Recurse: không có. Sau đó tải từ "
            "Kaggle: dataset mkechinov/ecommerce-behavior-data-from-multi-category-"
            "store, chọn đúng file 2019-Oct.csv."
        ),
        "why": (
            "Không có lựa chọn khác nếu muốn kiểm chứng bằng số liệu thật. File "
            "tải về có đúng byte size đã ghi trong docs, nên đó là cùng một nguồn "
            "dữ liệu chứ không phải bản sao."
        ),
    },
    {
        "title": "Định dạng timestamp khác bản mẫu",
        "symptom": (
            "File thật ghi '2019-10-01 00:00:00 UTC', còn sample.csv ghi "
            "'2019-10-01T00:00:00'. Một cast sai sẽ làm lệch cả tháng vào "
            "partition sai."
        ),
        "cause": (
            "Hai nguồn dữ liệu được sinh bởi hai đường khác nhau. Job Bronze cast "
            "bằng cast(TimestampType) dưới chế độ ANSI, một giá trị không parse "
            "sẽ làm cả batch abort chứ không biến thành NULL."
        ),
        "fix": (
            "Viết check_rees46_source.py để kiểm tra nguồn trước khi commit "
            "42 triệu dòng: header, định dạng timestamp và event_date suy ra."
        ),
        "why": (
            "Kiểm tra sau khi ghi 42 triệu dòng thì tốn tài. Kiểm tra trước chỉ "
            "mất vài chục giây."
        ),
    },
    {
        "title": "So sánh timestamp phải làm trong SQL",
        "symptom": (
            "Giá trị đọc về từ Spark lệch 7 giờ: 10:00:00 thành 17:00:00, trong "
            "khi dữ liệu ghi đúng là 00:00:00."
        ),
        "cause": (
            "Khi collect một timestamp sang Python, PySpark chuyển đổi sang "
            "timezone cục bộ của máy (GMT+7), còn JVM của Spark chạy ở UTC. Vậy "
            "nên biến đổi là hiển thị, không phải lỗi ghi dữ liệu."
        ),
        "fix": (
            "So sánh tất cả trong SQL bằng date_format và phép bằng, thay vì so "
            "sánh giá trị đó qua Python."
        ),
        "why": (
            "Nếu so sánh trong Python, kết quả luôn lệch 7 giờ và ta sẽ kết luận "
            "sai rằng nguồn sai. So sánh trong SQL mới là nơi dữ liệu thực sự nằm."
        ),
    },
    {
        "title": "Cả tháng nằm trong một partition",
        "symptom": (
            "Iceberg mặc định hash-distribute theo partition. Một partition thì "
            "chỉ có một task, nên sẽ ghi ra một file Parquet khổng lồ."
        ),
        "cause": (
            "Bronze partition theo days(event_date), và tháng 10/2019 chỉ có một "
            "ngày duy nhất là 2019-10-01."
        ),
        "fix": (
            "Ba thay đổi cùng nhau: chia staged Parquet thành nhiều bucket theo "
            "hash(user_id), repartition trước khi ghi, và đặt "
            "'write.distribution-mode' = 'none' để Iceberg không shuffle lại."
        ),
        "why": (
            "Không nên sửa cấu trúc partition để giữ được hiệu lực cắt của Iceberg. "
            "Giải pháp đúng là làm phân mảnh cách ghi file, không đụng vào luồ "
            "dữ liệu."
        ),
    },
    {
        "title": "Upload song song bị throttle",
        "symptom": (
            "16 task cùng tải lên S3 sẽ gặp lỗi throttle nếu dùng mức mặc định."
        ),
        "cause": (
            "Iceberg/AWS SDK mặc định multipart threshold là 8 MB, tạo hơn 200 "
            "part nhỏ cho một file, và chỉ cho phép 3 lần thử lại."
        ),
        "fix": (
            "Nâng multipart threshold và part size lên 64 MB, tăng số thread upload "
            "lên 8, và mở rộng retry budget lên 8 lần."
        ),
        "why": (
            "64 MB là kích thước part nhỏ nhất mà S3 cho phép, nên đây là mức tối "
            "thiểu để có ít part nhất mà vẫn đúng chuẩn."
        ),
    },
    {
        "title": "Batch mẫu và file orphan còn sót lại",
        "symptom": (
            "Sau khi nạp dữ liệu thật, bảng có 42.468.764 dòng thay vì "
            "42.448.764, và bucket chứa 2 file Parquet mà không snapshot nào "
            "tham chiếu."
        ),
        "cause": (
            "Ghi đè theo batch chỉ ghi đè dòng của chính batch đó, nên batch mẫu "
            "cũ không tự biến mất. Iceberg sau khi rewrite hoặc delete chỉ bỏ "
            "tham chiếu trong catalog, giá trị của file cũ nằm lại trong S3."
        ),
        "fix": (
            "Viết purge_batch.py để gỡ một batch, và purge_orphan_files.py để "
            "so sánh file catalog trỏ tới với file thực sự trong bucket rồi xóa "
            "phần chênh lệch."
        ),
        "why": (
            "Công cụ xóa file phải dựa trên so sánh với catalog, không được xóa "
            "tùy tiện. Chỉ file nào không snapshot nào trỏ tới mới bị xóa, nên "
            "không thể mất dữ liệu."
        ),
    },
]


INGEST_STEPS = [
    (
        "Kiểm tra nguồn",
        "check_rees46_source.py đọc 200.000 dòng đầu, so sánh header, kiểm tra "
        "mọi event_time cast được, kiểm tra event_date không NULL, và so sánh "
        "timestamp literal trong SQL.",
        "Chạy trước khi ghi để bắt lỗi sai định dạng làm 42 triệu dòng rồi "
        "toàn bộ partition sai.",
    ),
    (
        "Stage bằng DuckDB",
        "DuckDB đọc CSV với memory_limit 512 MB, ghi ra Parquet ZSTD chia 16 "
        "bucket theo hash(user_id). Số dòng được đếm trên Parquet đã stage thay "
        "vì đọc lại CSV.",
        "File 5,28 GB không bao giờ nằm trong RAM. Đếm trên Parquet để không "
        "phải quét CSV hai lần.",
    ),
    (
        "Ghi vào Iceberg",
        "Spark đọc staged Parquet, ép kiểu (try_cast cho price), sinh "
        "event_date, repartition 16 phần, rồi ghi bằng overwrite theo batch_id.",
        "try_cast vì giá trị price sai phải thành NULL và được gắn cờ phát "
        "hiệu ở tầng Silver, không được làm abort cả batch. overwrite theo "
        "batch là tính idempotent của Iceberg.",
    ),
    (
        "Đối soát",
        "Job so sánh ba số dòng: tổng trong bảng, dòng của batch này, và dòng "
        "đọc được từ CSV.",
        "Chỉ công nhận thành công khi kiểm chứng độc lập. Lần này cả ba bằng "
        "42.448.764.",
    ),
    (
        "Kiểm chứng",
        "verify_lakehouse.py kiểm 34 điều kiện trên 42,4 triệu dòng, "
        "check_rees46_ingest.py kiểm số dòng, độ phủ 31 partition và hợp đồng "
        "dữ liệu.",
        "Báo cáo được dựa trên bằng chứng đọc được từ S3, không phải trên nhật ký "
        "của job.",
    ),
]
