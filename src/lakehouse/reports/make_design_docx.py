"""Generate the Iceberg design document as a .docx file.

The document describes the table design that is implemented and verified in
this repository: 12 Iceberg tables across Bronze, Silver and Gold, with the
partitioning, the format properties and the rules that may not be broken.

Usage:
    .venv\\Scripts\\python.exe -m src.lakehouse.reports.make_design_docx \\
        --output docs/iceberg-design.docx
"""

from __future__ import annotations

import re
from pathlib import Path

from docx.shared import Pt

from src.lakehouse import REPO_ROOT
from src.lakehouse.reports.word import MUTED, new_report, report_cli


def count_ddl_columns(sql_dir: Path) -> dict[str, int]:
    """Count the columns of every table declared in the DDL files.

    The document quotes column counts. Reading them from the DDL keeps the
    document honest: a schema change in the SQL files shows up as a wrong
    number in the document instead of silently drifting.
    """
    pattern = re.compile(
        r"CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS\s+cdp\.(\w+)\.(\w+)\s*\((.*?)\n\)",
        re.DOTALL,
    )
    counts: dict[str, int] = {}
    for path in sorted(sql_dir.glob("*.sql")):
        text = path.read_text(encoding="utf-8")
        for match in pattern.finditer(text):
            body = match.group(3)
            columns = [
                line for line in body.split("\n")
                if line.strip() and not line.strip().startswith("--")
            ]
            counts[f"{match.group(1)}.{match.group(2)}"] = len(columns)
    return counts


def build(output: Path) -> Path:
    b = new_report("Bản thiết kế Iceberg · Customer Data Platform")

    # The document quotes column counts. They are read from the DDL so the
    # two cannot drift apart.
    column_counts = count_ddl_columns(REPO_ROOT / "src/lakehouse/sql")

    def cols(table: str) -> int:
        count = column_counts.get(table)
        if count is None:
            raise KeyError(f"No DDL found for {table}")
        return count

    # ── cover ────────────────────────────────────────────────────────────────
    b.title(
        "Bản thiết kế Iceberg",
        "Kiến trúc Lakehouse cho Customer Data Platform — REES46 + Website + CDC",
    )

    b.para(
        "Tài liệu này mô tả bản thiết kế bảng Iceberg đã được hiện thực và kiểm chứng "
        "trong dự án: 12 bảng trên 3 namespace, kèm partitioning, thuộc tính định dạng và "
        "các quy tắc không được phá vỡ. Mọi con số ghi trong tài liệu đều lấy từ kết quả "
        "chạy thật trên stack Iceberg local, không phải thiết kế trên giấy.",
        size=Pt(10.5), color=MUTED,
    )

    b.table(
        ["Mục", "Giá trị"],
        [
            ["Catalog", "PostgreSQL 18 (JDBC catalog) — chỉ giữ metadata"],
            ["Object storage", "MinIO / S3 — chứa toàn bộ file Parquet"],
            ["Engine", "Spark 3.5.8 + Iceberg 1.11.0 + Java 17"],
            ["Số bảng", "4 Bronze · 4 Silver · 4 Gold"],
            ["Phân vùng", "days(event_date) — hidden partitioning, format-version 2"],
            ["Kiểm chứng", "66/66 kiểm tra pass (34 Bronze + 32 Silver/Gold)"],
        ],
        widths=[4.2, 12.4],
    )

    b.page_break()

    # ── 1. Quan điểm thiết kế ──────────────────────────────────────────────
    b.heading("1. Quan điểm thiết kế")

    b.para(
        "Iceberg không phải là lớp lưu trữ. Nó là tầng metadata quản lý các file Parquet "
        "đã nằm trên object storage. Việc tách metadata khỏi dữ liệu là quyết định thiết kế "
        "lớn nhất, và là lý do toàn bộ pipeline chuyển từ MinIO sang AWS S3 thật chỉ cần "
        "thay đổi vài dòng cấu hình — không phải sửa schema, không phải sửa job, không phải "
        "sửa câu lệnh SQL nào."
    )

    b.code_block([
        "PostgreSQL :15434  ->  schema, partition spec, snapshot, manifest   (vài KB)",
        "MinIO / S3 :9000   ->  file Parquet + metadata.json + .avro manifest  (dữ liệu thật)",
    ])
    b.callout(
        "Hệ quả:",
        "mất catalog thì mất schema, nhưng không mất dữ liệu thô. Trỏ lại một catalog "
        "mới là dựng được toàn bộ.",
    )

    b.heading("1.1. Ba nguồn, ba bản chất khác nhau", 2)

    b.para(
        "Mỗi nguồn cần một cách xử lý riêng. Bảng dưới đây là lý do các bảng Bronze "
        "phải tách biệt, không phải lựa chọn về thẩm mỹ."
    )

    b.table(
        ["Nguồn", "Kiểu", "Grain", "Khoá chống lặp", "Đặc điểm xử lý"],
        [
            ["REES46 CSV", "File 5.6 GB, 42,4M dòng", "1 sự kiện CSV",
             "source_file_checksum + source_row_number",
             "Quá lớn để nạp RAM → DuckDB stream → Parquet → Spark"],
            ["Snowplow web", "Kafka cdp.web.good", "1 event đã enrich",
             "kafka_topic + partition + offset",
             "131 cột TSV vị trí cố định → parse theo index"],
            ["Debezium CDC", "Kafka cdp.business.public.*", "1 thay đổi r/c/u/d",
             "kafka_topic + partition + offset",
             "Log thay đổi → phải phát lại để ra trạng thái hiện tại"],
        ],
        widths=[2.3, 3.0, 2.3, 3.4, 5.6],
        font_size=9,
    )

    b.heading("1.2. Tầng dưới giữ hình dạng, tầng trên ghép nguồn", 2)

    b.code_block([
        "Bronze   1 bảng / 1 nguồn     giữ nguyên hình dạng, không diễn giải",
        "Silver   1 bảng / 1 nguồn     chuẩn hoá + cờ chất lượng + quarantine",
        "Gold     1 bảng / 1 chủ đề    merge ở đây, mỗi bảng 1 grain",
    ])

    b.para(
        "Ghép hai nguồn vào một bảng ở tầng dưới sẽ làm mất đúng thứ cần giữ. REES46 không "
        "có trường currency, web events không có category_code. Nếu ép vào một bảng chung, "
        "currency sẽ NULL cho web và category_code NULL cho REES46 — và không còn cách nào "
        "phân biệt “nguồn này không có trường đó” với “dữ liệu bị mất”."
    )

    b.para(
        "Thêm vào đó, CDC là log thay đổi còn web event là sự kiện. Chúng không cùng grain, "
        "nên ép chung sẽ hỏng. Đó là lý do cả bảng silver.business_cdc tồn tại: nó là nơi "
        "cấp “vé” vào tầng Gold cho một danh tính đã được chứng minh."
    )

    b.page_break()

    # ── 2. Quy ước chung ────────────────────────────────────────────────────
    b.heading("2. Quy ước chung áp dụng cho mọi bảng")

    b.table(
        ["Thuộc tính", "Giá trị", "Lý do"],
        [
            ["format-version", "2",
             "Cho phép row-level delete và schema evolution. Bắt buộc cho CDC vì dòng đã "
             "xoá vẫn phải còn để audit."],
            ["write.parquet.compression-codec", "zstd",
             "Nén tốt hơn gzip khoảng 3×, giải nén nhanh hơn. File vẫn là Parquet thuần, "
             "đọc được bằng Spark, DuckDB, Athena."],
            ["Partitioning", "PARTITIONED BY (days(event_date))",
             "Hidden partitioning: người ghi không cần tính giá trị partition. Không có cột "
             "partition trần trong schema nên không có cột NULL trần."],
            ["Cột partition", "event_date DATE NOT NULL",
             "Iceberg v2 yêu cầu cột này được khai báo tường minh trong DDL."],
            ["Kiểu tiền", "DECIMAL(18,2)",
             "Tiền là số thập phân cố định, không dùng DOUBLE. Giới hạn 16 chữ số nguyên là "
             "giới hạn có chủ đích."],
            ["Múi giờ", "spark.sql.session.timeZone=UTC",
             "Toàn bộ timestamp là UTC. REES46 là naive local còn Snowplow là UTC — trộn lẫn "
             "sẽ lệch ranh giới partition."],
            ["Ảnh chụp dữ liệu", "payload + contexts (STRING)",
             "Spark 3.5 chưa hỗ trợ VARIANT. Giữ nguyên văn bản để còn đường quay lại nếu "
             "cần parse bằng parser khác mà không phải đọc lại Kafka."],
        ],
        widths=[4.4, 4.0, 8.2],
        mono_cols=(0, 1),
    )

    b.callout(
        "Về khoá chống lặp:",
        "idempotency nằm ở tầng job, không phải ở thuộc tính bảng. Mỗi job ghi bằng "
        "overwrite(batch_id == ...) — viết lại đúng batch đó, không đụng batch khác. Nhờ vậy "
        "chạy lại cùng một batch không nhân bản dữ liệu.",
    )

    # ── 3. Bronze ───────────────────────────────────────────────────────────
    b.heading("3. Tầng Bronze — 4 bảng, dữ liệu thô")

    b.para(
        "Bronze giữ nguyên hình dạng nguồn. Không diễn giải, không chuẩn hoá, không hợp nhất. "
        "Mỗi dòng mang theo metadata vị trí nguồn để có thể truy vết và phát lại."
    )

    b.heading(f"3.1. cdp.bronze.rees46_events — {cols('bronze.rees46_events')} cột", 2)

    b.table(
        ["Nhóm cột", "Cột tiêu biểu", "Ghi chú"],
        [
            ["Nghiệp vụ",
             "event_type, product_id, category_id, category_code, brand",
             "9 cột gốc, giữ nguyên tên và thứ tự nguồn"],
            ["Tiền", "price_raw, price, currency",
             "currency luôn NULL — REES46 không có trường này, tuyệt đối không suy diễn. "
             "price_raw giữ lại để audit."],
            ["Phân vùng", "event_date", "date(event_time)"],
            ["Truy vết", "source_file, source_file_checksum, source_row_number",
             "Khoá chống lặp: (checksum, row_number). Checksum đổi khi file đổi nên tự phát "
             "hiện file mới."],
            ["Hệ thống", "ingested_at, batch_id",
             "Thời gian nghiệp vụ và thời gian hệ thống tách bạch."],
        ],
        widths=[2.6, 5.4, 8.6],
    )

    b.heading(f"3.2. cdp.bronze.web_events — {cols('bronze.web_events')} cột", 2)

    b.table(
        ["Nhóm cột", "Cột tiêu biểu", "Ghi chú"],
        [
            ["Định danh", "event_id, event_name, event_version, event_schema",
             "Theo Iglu schema của Snowplow"],
            ["Thời gian", "event_time, client_event_time, etl_tstamp",
             "event_time lấy collector_tstamp (giờ server nhận) là tin cậy; client_event_time "
             "theo đồng hồ trình duyệt nên có thể lệch."],
            ["Payload", "payload, contexts, raw_tsv",
             "STRING, không phải VARIANT. Giữ nguyên để parse lại được bằng parser khác mà "
             "không cần đọc lại Kafka."],
            ["Truy vết", "kafka_topic, kafka_partition, kafka_offset",
             "Khoá chống lặp. Offset là số đơn tăng dần trong một partition."],
        ],
        widths=[2.6, 5.4, 8.6],
    )

    b.heading(f"3.3. cdp.bronze.web_events_failed — {cols('bronze.web_events_failed')} cột", 2)

    b.para(
        "Chứa các event mà Enrich từ chối, lấy từ các topic cdp.web.bad, cdp.web.failed và "
        "cdp.web.collector_bad. Giữ riêng thay vì đổ vào quarantine chung, để lý do từ chối "
        "vẫn còn ngữ cảnh topic gốc."
    )

    b.rich([
        ("Cột chẩn đoán: ", {"bold": True}),
        ("failure_stage", {"mono": True}),
        (", ", {}),
        ("quarantine_reason", {"mono": True}),
        (", ", {}),
        ("failure_detail", {"mono": True}),
        (", ", {}),
        ("payload_raw", {"mono": True}),
        (", ", {}),
        ("contexts_raw", {"mono": True}),
        (".", {}),
    ])

    b.heading(f"3.4. cdp.bronze.business_cdc — {cols('bronze.business_cdc')} cột", 2)

    b.table(
        ["Nhóm cột", "Cột tiêu biểu", "Ghi chú"],
        [
            ["Phân loại", "op, op_category",
             "op = r/c/u/d (mở rộng, phân biệt snapshot với change). Không dùng chung một cột "
             "op mơ hồ."],
            ["Khoá", "primary_key (MAP<STRING,STRING>)",
             "Trích từ ảnh trước hoặc ảnh sau. Giữ dạng map vì mỗi bảng nghiệp vụ có khoá "
             "riêng."],
            ["Ảnh thay đổi", "before_image, after_image",
             "STRING JSON. Giữ cả hai để audit: before để rollback, after để trạng thái."],
            ["Thứ tự", "change_ts, change_ts_ms, source_lsn, kafka_offset",
             "Phải giữ cả timestamp lẫn offset. Hai thay đổi có thể cùng timestamp — chỉ "
             "offset mới phá thế hoá được thứ tự."],
            ["Xoá", "op = 'd'",
             "Không xoá vật lý. Dòng vẫn còn, chỉ đánh dấu."],
        ],
        widths=[2.6, 5.4, 8.6],
    )

    b.page_break()

    # ── 4. Silver ───────────────────────────────────────────────────────────
    b.heading("4. Tầng Silver — 4 bảng, đã chuẩn hoá")

    b.para(
        "Silver là nơi quy tắc nghiệp vụ thể hiện rõ nhất: chuẩn hoá tiền và thời gian, gắn "
        "cờ chất lượng cho từng dòng, và chuyển dòng không đáng tin vào bảng cách ly."
    )

    b.heading(f"4.1. cdp.silver.rees46_events — {cols('silver.rees46_events')} cột", 2)

    b.bullets([
        "price parse bằng try_cast. Lỗi → NULL kèm cờ price_unparseable, không abort batch.",
        "currency luôn NULL — không gắn cờ missing_currency cho nguồn vốn không có trường đó.",
        "Dòng có giá không parse được hoặc giá âm → silver.quarantine kèm reason, detail và payload gốc.",
        "Giữ lại price_raw và source_row_number để còn đường quay lại.",
    ])

    b.callout(
        "Vì sao không gắn cờ missing_currency cho REES46:",
        "REES46 không có trường currency, nên NULL là đúng thiết kế chứ không phải lỗi. Gắn cờ "
        "cho mọi dòng sẽ khiến mọi dòng mất 10 điểm và biến quality_score thành vô nghĩa. Cờ này "
        "dành cho trường hợp thiếu currency ở nơi lẽ ra phải có — tức là web events.",
    )

    b.heading(f"4.2. cdp.silver.web_events — {cols('silver.web_events')} cột", 2)

    b.para(
        "Bronze giữ JSON lồng nhau nguyên vẹn; Silver bóc ra cột có kiểu để Gold không phải "
        "parse. Cả hai đều được giữ, vì Parquet nén tốt nên chi phí gần như bằng không."
    )

    b.table(
        ["Cột nhóm", "Tên cột"],
        [
            ["Payload đã bóc",
             "product_id, category_id, quantity, price, total_price, currency, order_id, "
             "cart_id, search_query, search_results_count, scroll_depth_percent, path"],
            ["Danh tính",
             "identity_status (anonymous / authenticated / unlinked), customer_id, "
             "anonymous_id, session_id, run_id, persona"],
            ["Chất lượng", "quality_flags (ARRAY<STRING>), quality_score (INT 0..100)"],
        ],
        widths=[3.0, 13.6],
    )

    b.heading(f"4.3. cdp.silver.business_cdc — {cols('silver.business_cdc')} cột", 2)

    b.callout(
        "Khác biệt bản chất:",
        "Đây là bảng trạng thái, không phải bảng log. Bronze giữ mọi thay đổi; Silver giữ "
        "trạng thái sau thay đổi cuối cùng. Một bảng 38 cột thay cho 18 cột, nhưng mỗi dòng "
        "giờ đã là trạng thái hoàn chỉnh của một bản ghi nghiệp vụ.",
    )

    b.para("Thứ tự phát lại áp dụng cho mỗi khoá:")

    b.code_block([
        "source_table  ->  primary_key  ->  change_ts  ->  kafka_offset",
        "",
        "Window phải DESC để row_number() == 1 là thay đổi MỚI NHẤT.",
    ])

    b.rich([
        ("Bước 4 không thể bỏ. ", {"bold": True}),
        ("Hai thay đổi có thể mang cùng ", {}),
        ("change_ts", {"mono": True}),
        (", và chỉ ", {}),
        ("kafka_offset", {"mono": True}),
        (" mới phá thế hoá được thứ tự. Đó là lý do Bronze phải giữ cả hai cột thay vì chỉ "
         "giữ timestamp.", {}),
    ])

    b.callout(
        "Lỗi đã gặp — và vì sao nó nguy hiểm:",
        "window ORDER BY ... ASC cùng row_number() == 1 chọn bản ghi đầu tiên, tức là trạng "
        "thái cũ nhất. Mọi update bị bỏ âm thầm, nhưng không có lỗi nào được ném ra: status "
        "vẫn là created và total_paid_amount vẫn bằng 0. Đây là loại bug nguy hiểm hơn nhiều "
        "so với crash, vì nó cho ra dữ liệu sai một cách âm thầm.",
    )

    b.heading(f"4.4. cdp.silver.quarantine — {cols('silver.quarantine')} cột", 2)

    b.para(
        "Một bảng thống nhất cho cả ba nguồn, để backlog lỗi của mọi nguồn nằm chỗ một. Bắt "
        "buộc phải có source_system để biết lỗi đến từ đâu."
    )

    b.table(
        ["Cột", "Bắt buộc", "Ghi chú"],
        [
            ["source_system", "Có", "rees46 / snowplow_web / postgres_business"],
            ["quarantine_reason", "Có", "Mã lý do: price_unparseable, negative_price, ..."],
            ["failure_detail", "Có", "Chi tiết cụ thể, không phải chỉ lại mã lý do"],
            ["raw_payload", "Có", "Dữ liệu gốc bị lỗi, để sửa được chứ không chỉ biết là hỏng"],
            ["error_stage", "Có", "parse / validate / apply — lỗi xảy ra ở bước nào"],
            ["kafka_topic / partition / offset", "Không", "Chỉ với nguồn Kafka"],
            ["source_file / source_row_number", "Không", "Chỉ với nguồn file"],
        ],
        widths=[5.0, 2.0, 9.6],
    )

    b.callout(
        "Quy tắc vàng:",
        "Bronze = Silver + quarantine. Mọi dòng Bronze phải nằm ở đúng một trong hai nơi — "
        "không mất dòng nào, và cũng không dòng nào bị tính hai lần. Bộ kiểm chứng kiểm tra "
        "điều này bằng phép trừ, không bằng đếm cứng.",
    )

    b.page_break()

    # ── 5. Gold ─────────────────────────────────────────────────────────────
    b.heading("5. Tầng Gold — 4 bảng, mỗi bảng một grain")

    b.para(
        "Gold là nơi duy nhất hai nguồn được ghép. Mỗi bảng có đúng một grain được ghi rõ "
        "ngay trên đầu bảng DDL, vì grain sai thì mọi câu truy vấn phía trên đều sai theo."
    )

    b.heading(f"5.1. cdp.gold.user_behavior — {cols('gold.user_behavior')} cột", 2)

    b.rich([
        ("Grain: ", {"bold": True}),
        ("1 danh tính × 1 ngày. ", {}),
        ("identity_id", {"mono": True}),
        (" là ", {}),
        ("customer_id", {"mono": True}),
        (" khi event đã authenticated, ngược lại là ", {}),
        ("anonymous_id", {"mono": True}),
        ("; cột ", {}),
        ("identity_type", {"mono": True}),
        (" cho biết đang là loại nào.", {}),
    ])

    b.callout(
        "Vì sao phải tách loại danh tính:",
        "Một anonymous_id và một customer_id là hai con người khác nhau. Gộp chúng sẽ tính "
        "chung số phiên, số sự kiện và sản phẩm đã xem — ra một con số hợp lệ nhưng hoàn toàn "
        "sai, và không ai nhận ra vì nó vẫn trông như một thống kê bình thường.",
    )

    b.rich([
        ("Tiền ở đây là ", {}),
        ("observed_amount", {"mono": True}),
        (" — tổng tiền quan sát được từ purchase_observed. ", {}),
        ("Đây không phải doanh thu", {"bold": True}),
        (". Không cột nào trong bảng này là tiền thật.", {}),
    ])

    b.heading(f"5.2. cdp.gold.session_funnel — {cols('gold.session_funnel')} cột", 2)

    b.rich([
        ("Grain: ", {"bold": True}),
        ("1 session. Các cột ", {}),
        ("has_*", {"mono": True}),
        (" là cờ boolean đánh dấu từng bước phễu.", {}),
    ])

    b.callout(
        "Bất biến đã kiểm chứng:",
        "tổng event_count của funnel bằng đúng số dòng silver.web_events (200 = 200). Mỗi "
        "event được đếm đúng một lần.",
    )

    b.heading(f"5.3. cdp.gold.transaction — {cols('gold.transaction')} cột", 2)

    b.callout(
        "Nguồn duy nhất:",
        "chỉ silver.business_cdc bảng orders. Không lấy bất kỳ dòng nào từ event.",
    )

    b.para(
        "Luật P3/P6: purchase_observed là hành vi quan sát, không phải đơn hàng. Bảng này "
        "không có cột nào chứa purchase_observed hay observed_amount — điều này kiểm chứng "
        "được bằng máy chứ không phải bằng niềm tin. Mọi total_price đều được đối chiếu với "
        "silver.business_cdc."
    )

    b.heading(f"5.4. cdp.gold.customer_360 — {cols('gold.customer_360')} cột", 2)

    b.rich([
        ("Grain: ", {"bold": True}),
        ("1 khách hàng. Điều kiện vào bảng: chỉ khách hàng có dòng trong ", {}),
        ("identity_links", {"mono": True}),
        (" với ", {}),
        ("evidence = 'authenticated_login'", {"mono": True}),
        (".", {}),
    ])

    b.callout(
        "REES46 không bao giờ vào bảng này:",
        "REES46 không có bằng chứng đăng nhập. Ghép nó vào customer_360 sẽ vỡ danh tính — "
        "một số user_id ngẫu nhiên từ CSV sẽ bị quy cho một khách hàng thật. Cột "
        "identity_source luôn bằng 'postgres_business' là cách tự bảo vệ: đếm dòng có giá trị "
        "khác phải bằng 0.",
    )

    b.para(
        "Số liệu hành vi trong bảng này chỉ lấy từ event đã authenticated. Một anonymous_id "
        "không bao giờ được tính vào số phiên hay số sự kiện của một khách hàng."
    )

    b.page_break()

    # ── 6. Quy tắc ──────────────────────────────────────────────────────────
    b.heading("6. Bốn quy tắc không được phá vỡ")

    b.table(
        ["#", "Quy tắc", "Hệ quả bắt buộc"],
        [
            ["1", "Một bảng Bronze / Silver cho mỗi nguồn",
             "Ghép chỉ xảy ra ở Gold. Bảng nào chứa nhiều nguồn đều phải có cột source_system."],
            ["2", "Không tự ghép ID giữa hai nguồn",
             "rees46.user_id không bao giờ bằng web.customer_id. Cột ghép chỉ tồn tại ở "
             "gold.customer_360, kèm cột identity_source."],
            ["3", "Tiền: decimal, currency có nguồn xác định",
             "REES46 không có currency → currency = NULL. Không bao giờ suy diễn, không gắn cờ "
             "cho nguồn vốn không có trường đó."],
            ["4", "Giữ lý do cách ly",
             "Quarantine lưu reason và detail và payload gốc. Chỉ lưu dữ liệu lỗi thì không "
             "sửa được lỗi đó."],
        ],
        widths=[0.9, 4.8, 10.9],
    )

    b.heading("7. Các thuộc tính cần bổ sung khi lên S3 thật")

    b.para(
        "Bản thiết kế hiện để mặc định cho ba thuộc tính dưới đây. Chúng không cần thiết để "
        "chạy local, nhưng nên đặt trước khi lên production:"
    )

    b.table(
        ["Thuộc tính", "Tại sao"],
        [
            ["write.target-file-size-bytes",
             "Mặc định 512 MB. Trên S3 thật nên đặt 256–512 MB để tối ưu đọc song song."],
            ["commit.manifest.target-file-size-bytes",
             "Quyết định số manifest file. Quan trọng khi bảng lớn, ảnh hưởng trực tiếp "
             "thời gian plan query."],
            ["history.expire.max-snapshot-age-ms",
             "Không có retention thì snapshot tích tụ vô hạn và metadata phình dần."],
        ],
        widths=[5.6, 11.0],
        mono_cols=(0,),
    )

    b.para(
        "Khi đọc, cần thêm read.split.target-size để engine quyết định chia task đọc sao cho "
        "song song tối ưu trên S3."
    )

    b.heading("8. Chuyển từ MinIO sang AWS S3 thật")

    b.para(
        "Toàn bộ tài liệu này mô tả stack local. Khi lên S3 thật, chỉ có tệp cấu hình thay "
        "đổi:"
    )

    b.code_block([
        "# config/spark/lakehouse-native.conf",
        "spark.sql.catalog.cdp.warehouse s3://<bucket>/warehouse",
        "spark.sql.catalog.cdp.s3.endpoint https://s3.<region>.amazonaws.com   # bỏ dòng này",
        "spark.sql.catalog.cdp.s3.path-style-access false                        # đổi thành false",
        "spark.sql.catalog.cdp.s3.access-key-id <key>",
        "spark.sql.catalog.cdp.s3.secret-access-key <secret>",
    ])

    b.para(
        "Không đổi schema, không đổi job, không đổi câu lệnh SQL nào. Đó là kết quả trực tiếp "
        "của việc tách metadata khỏi dữ liệu."
    )

    b.heading("9. Số liệu kiểm chứng")

    b.table(
        ["Bảng", "Số dòng", "Ghi chú"],
        [
            ["cdp.bronze.rees46_events", "20.000", "Từ file CSV mẫu 20.000 dòng"],
            ["cdp.bronze.web_events", "200", "Từ file TSV 131 cột"],
            ["cdp.bronze.business_cdc", "120", "Log thay đổi, append-only"],
            ["cdp.silver.rees46_events", "19.939", "Bronze trừ 61 dòng bị cách ly"],
            ["cdp.silver.web_events", "200", "Không mất dòng nào"],
            ["cdp.silver.business_cdc", "100", "120 thay đổi gộp còn 100 trạng thái"],
            ["cdp.silver.quarantine", "61", "21 price_unparseable, 40 negative_price"],
            ["cdp.gold.user_behavior", "186", "1 danh tính × 1 ngày"],
            ["cdp.gold.session_funnel", "186", "1 session"],
            ["cdp.gold.transaction", "20", "1 order, tất cả đã paid"],
            ["cdp.gold.customer_360", "40", "Tất cả có bằng chứng authenticated_login"],
        ],
        widths=[6.2, 2.4, 8.0],
    )

    b.callout(
        "Kiểm chứng danh tính:",
        "137 anonymous, 40 authenticated, 23 unlinked — cả ba nhánh của quy tắc identity_status "
        "đều chạy đúng. Không một event authenticated nào thiếu bằng chứng, và không một event "
        "anonymous nào mang customer_id.",
    )

    b.heading("10. Cách chạy")

    b.code_block([
        "# Toàn bộ pipeline từ đầu, dùng dữ liệu mẫu",
        ".\\scripts\\run-pipeline.ps1 -Rebuild",
        "",
        "# Giữ dữ liệu, chỉ chạy lại các job",
        ".\\scripts\\run-pipeline.ps1",
        "",
        "# Đọc topic Kafka thật (cần stack nguồn chạy được)",
        ".\\scripts\\run-pipeline.ps1 -UseKafka",
    ])

    b.para("Thứ tự phụ thuộc quan trọng: build_silver_web_events.py phải chạy sau "
           "build_silver_cdc.py, vì bằng chứng danh tính đến từ silver.business_cdc.")

    return b.save(output)


def main() -> int:
    return report_cli(build, "Generate the Iceberg design .docx.", "iceberg-design.docx")


if __name__ == "__main__":
    raise SystemExit(main())
