"""Generate the daily work report as a .docx file.

The report describes what was actually done on this day, step by step,
together with the reason behind each decision. Every number in the document
comes from a run of that day, not from a plan written in advance.

Usage:
    .venv\\Scripts\\python.exe src/pipelines/lakehouse/make_work_report_docx.py \\
        --output docs/work-report-2026-11-26.docx
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lakehouse.make_design_docx import Builder, add_page_footer  # noqa: E402
from lakehouse.work_report_content import (  # noqa: E402
    COMMITS,
    COVER_FACTS,
    EVENT_TYPES,
    INGEST_PROBLEMS,
    INGEST_STEPS,
    PROBLEMS,
    S3_LAYOUT,
)

from docx import Document  # noqa: E402
from docx.shared import Cm, Pt  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]


def render_cover(b: Builder) -> None:
    b.title(
        "Báo cáo công việc trong ngày",
        "Đưa tầng Bronze của Lakehouse Iceberg lên AWS S3 thật",
    )
    b.para(
        "Báo cáo này ghi lại công việc đã thực hiện ngày 26/11/2026: từ việc "
        "nối Spark/Iceberg vào một bucket S3 thật, đến việc nạp 42.448.764 dòng "
        "REES46 và kiểm chứng kết quả trên chính dữ liệu đó. Mọi quyết định "
        "được ghi kèm lý do, kể cả các vấn đề đã gặp và cách xử lý.",
        size=Pt(10.5),
    )
    b.table(["Mục", "Giá trị"], COVER_FACTS, widths=[4.2, 12.0])


def render_summary(b: Builder) -> None:
    b.heading("1. Tóm tắt", 1)
    b.para(
        "Đầu ngày, tầng Bronze của Lakehouse Iceberg chỉ chạy trên MinIO local. "
        "Cuối ngày, Bronze đã nằm trên bucket S3 thật với đầy đủ dữ liệu REES46 "
        "tháng 10/2019. Điểm quan trọng nhất: không có một dòng DDL nào bị "
        "thay đổi. Đó là bằng chứng rằng kiến trúc tách metadata với nơi lưu "
        "dữ liệu đúng như thiết kế.",
    )
    b.table(
        ["Bảng Bronze", "File", "Dung lượng", "Partition", "Số dòng"],
        S3_LAYOUT,
        widths=[3.6, 1.3, 3.0, 5.4, 3.0],
        mono_cols=(2,),
    )
    b.rich([
        ("Tổng cộng bucket: ", {}),
        ("71 object, 1.569.720.096 byte", {"mono": True, "bold": True}),
        (
            ". Dung lượng này nhỏ hơn 5,28 GB của CSV gốc nhiều lần, vì dữ liệu "
            "được lưu dạng Parquet nén ZSTD.",
            {},
        ),
    ])


def render_commits(b: Builder) -> None:
    b.heading("2. Các commit trong ngày", 1)
    b.para(
        "Mỗi commit một sự việc lớn, để kiểm tra lại được độc lập. Tổng cộng "
        "17 file thay đổi, +1.032 dòng, -17 dòng.",
    )
    b.table(
        ["Commit", "Giờ", "Nội dung", "Kích thước"],
        COMMITS,
        widths=[2.0, 1.3, 9.9, 3.1],
        mono_cols=(0,),
    )


def render_problem(b: Builder, entry: dict, index: int) -> None:
    b.heading(f"{index}. {entry['title']}", 3)
    b.rich([("Triệu chứng. ", {"bold": True}), (entry["symptom"], {})])
    b.rich([("Nguyên nhân. ", {"bold": True}), (entry["cause"], {})])
    b.rich([("Cách sửa. ", {"bold": True}), (entry["fix"], {})])
    b.rich([("Lý do chọn cách này. ", {"bold": True}), (entry["why"], {})])


def render_wiring(b: Builder) -> None:
    b.heading("3. Bước 1 — nối Spark/Iceberg vào S3 thật", 1)
    b.para(
        "Iceberg tách thành hai phần: catalog giữ metadata, object storage giữ "
        "dữ liệu. Đó là lý do chuyển từ MinIO sang S3 chỉ là đổi thuộc tính "
        "cấu hình, không phải viết lại một bảng nào.",
    )
    b.bullets([
        "Tạo file config/spark/lakehouse-s3.conf: chỉ đổi warehouse path, bỏ "
        "endpoint, tắt path-style, đặt client.region đúng region của bucket.",
        "Tạo scripts/run-job-s3.ps1: export credential từ AWS CLI profile vào "
        "biến môi trường, rồi chạy job với config S3.",
        "Cho phép session.py chọn file config qua biến CDP_SPARK_CONF, và hỗ trợ "
        "placeholder ${env:TEN_BIEN}.",
        "Gán catalog JDBC riêng (iceberg_s3) để metadata S3 không lẫn sang "
        "metadata local.",
    ])
    b.callout(
        "Lý do tách catalog riêng:",
        "Nếu cả hai đều trỏ tới cùng một catalog, stack local sẽ 'sở hữu' các "
        "bảng mà file của chúng lại nằm trên S3. Khi đó xóa bảng ở local sẽ "
        "xóa luôn con trỏ của bảng trên S3.",
    )
    b.para(
        "Sau khi nối xong, check_s3_access.py kiểm tra bằng cách tạo bảng probe, "
        "ghi hai dòng, đọc lại, rồi xóa bảng probe. Kết quả: ghi và đọc đều "
        "thành công, layout S3 đúng chuẩn Iceberg.",
    )
    b.code_block([
        "warehouse/bronze/rees46_events/data/event_date_day=2019-10-01/",
        "    00000-2-52865ee8-....parquet",
        "warehouse/bronze/rees46_events/metadata/",
        "    00000-db5aa561-....metadata.json",
        "    d498c247-....-m0.avro",
        "    snap-6156861186012146008-1-....avro",
    ])


def render_bugs(b: Builder) -> None:
    b.heading("4. Các vấn đề kỹ thuật đã gặp và cách xử lý", 1)
    b.para(
        "Nhóm sau đây là các lỗi bị phát hiện khi làm việc thật. Phần lớn "
        "không báo lỗi mà sai ngầm, nên phải chủ động kiểm tra.",
    )
    for index, entry in enumerate(PROBLEMS, start=1):
        render_problem(b, entry, index)


def render_ingest(b: Builder) -> None:
    b.heading("5. Bước 2 — nạp toàn bộ REES46 lên S3", 1)
    b.para(
        "Bước này mang dữ liệu thật 5,28 GB / 42.448.764 dòng vào S3. Nó là "
        "phần tốn thời gian nhất của ngày và cũng là phần có nhiều quyết định "
        "kỹ thuật nhất.",
    )
    b.heading("5.1. Các vấn đề phát sinh khi nạp thật", 2)
    for index, entry in enumerate(INGEST_PROBLEMS, start=1):
        render_problem(b, entry, index)
    b.heading("5.2. Trình tự các bước", 2)
    b.table(
        ["Bước", "Làm gì", "Lý do"],
        [[step, what, why] for step, what, why in INGEST_STEPS],
        widths=[3.2, 7.0, 6.1],
    )
    b.heading("5.3. Kết quả nạp dữ liệu", 2)
    b.table(
        ["Loại sụ kiện", "Số dòng", "Tỷ lệ"],
        EVENT_TYPES,
        widths=[4.5, 4.0, 3.0],
        mono_cols=(1,),
    )
    b.para(
        "Phân bố theo ngày rất đều: ít nhất 1.127.303 dòng (ngày 03/10), nhiều "
        "nhất 1.639.071 dòng (ngày 13/10). Không ngày nào lệch, nghĩa là "
        "timestamp parse đúng hoàn toàn.",
    )


def render_verification(b: Builder) -> None:
    b.heading("6. Kiểm chứng", 1)
    b.para(
        "Mọi thay đổi đều được kiểm tra bằng máy, không dựa vào cảm nhận. Bộ "
        "kiểm tra Bronze chạy 34 điều kiện trên dữ liệu 42,4 triệu dòng.",
    )
    b.bullets([
        "Số dòng khớp chính xác với file nguồn: 42.448.764.",
        "Khóa dedup (source_file_checksum, source_row_number) duy nhất trên toàn "
        "bộ 42,4 triệu dòng.",
        "currency luôn NULL, vì REES46 không mang thông tin tiền tệ.",
        "event_date không NULL dòng nào, nên không có dòng nào sai partition.",
        "31 partition, đúng một partition cho từng ngày của tháng.",
        "Time travel đọc được snapshot cũ, và các file trong bucket khớp với "
        "file catalog trỏ tới.",
    ])
    b.callout(
        "Một check bị sửa đúng lý:",
        "Check time travel trước đây giả thiết một snapshot cũ không bao giờ có "
        "nhiều dòng hơn snapshot hiện tại. Sau khi purge batch, giả thiết đó "
        "sai. Check mới chấp nhận chênh lệch khi có thao tác ghi xóa giữa hai "
        "snapshot.",
    )


def render_limits(b: Builder) -> None:
    b.heading("7. Phạn vi và việc còn lại", 1)
    b.para(
        "Hai nguồn dữ liệu còn lại vẫn đang dùng dữ liệu mẫu. Kiểm tra tại "
        "thời điểm kết thúc ngày: Kafka không chạy, Docker daemon đang tắt, "
        "và PostgreSQL nghiệp vụ ở cổng 15433 không phản hồi.",
    )
    b.table(
        ["Nguồn", "Trạng thái S3", "Cần gì để nạp dữ liệu thật"],
        [
            ["REES46", "42.448.764 dòng - đã xong", "Không cần gì"],
            ["web_events", "200 dòng - dữ liệu mẫu", "Kafka + Snowplow Enrich + collector"],
            ["business_cdc", "120 dòng - dữ liệu mẫu", "PostgreSQL nghiệp vụ + Debezium connector"],
        ],
        widths=[3.2, 5.6, 7.5],
    )
    b.para(
        "File CSV gốc 5,28 GB vẫn nằm ở data/REES46/2019-Oct.csv. Bản đã được "
        "copy lên S3 nên xóa đi được, giải phóng đĩa. Thiếu đó là 154 GB.",
    )
    b.para(
        "Bước tiếp theo hợp lý nhất là tầng Silver trên S3. Silver có thêm "
        "bảng quarantine và các cờ phát hiện lỗi, nên số partition và số "
        "file sẽ nhiều hơn Bronze, và cần xem lại việc partition rewrite.",
    )
    b.heading("7.1. Các file mới thêm vào", 2)
    b.table(
        ["File", "Vai trò"],
        [
            ["config/spark/lakehouse-s3.conf", "Cấu hình Spark cho S3 thật"],
            ["scripts/run-job-s3.ps1", "Wrapper chạy job với credential S3"],
            ["check_s3_access.py", "Kiểm tra đọc/ghi trên S3"],
            ["check_timezone.py", "Kiểm tra session timezone"],
            ["check_rees46_source.py", "Kiểm tra nguồn trước khi nạp 42 triệu dòng"],
            ["check_rees46_ingest.py", "Kiểm tra kết quả nạp dữ liệu"],
            ["inspect_bronze.py", "Báo cáo trạng thái Bronze"],
            ["batch_report.py", "Liệt kê các batch trong bảng"],
            ["purge_batch.py", "Xóa một batch cụ thể"],
            ["purge_orphan_files.py", "Xóa file không còn được trỏ tới"],
        ],
        widths=[6.4, 10.0],
        mono_cols=(0,),
        font_size=9.0,
    )


def build(output: Path) -> Path:
    doc = Document()
    section = doc.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.left_margin = Cm(2.2)
    section.right_margin = Cm(2.0)
    section.top_margin = Cm(2.0)
    section.bottom_margin = Cm(1.9)
    add_page_footer(section, "Báo cáo công việc 26/11/2026 · Customer Data Platform")

    b = Builder(doc)

    render_cover(b)
    b.page_break()
    render_summary(b)
    render_commits(b)
    b.page_break()
    render_wiring(b)
    b.page_break()
    render_bugs(b)
    b.page_break()
    render_ingest(b)
    b.page_break()
    render_verification(b)
    render_limits(b)

    output.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(output))
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate the daily work report .docx.")
    parser.add_argument(
        "--output",
        type=Path,
        default=REPO_ROOT / "docs" / "work-report-2026-11-26.docx",
    )
    args = parser.parse_args()
    path = build(args.output.expanduser().resolve())
    size = path.stat().st_size
    print(f"Wrote {path} ({size / 1024:.1f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

