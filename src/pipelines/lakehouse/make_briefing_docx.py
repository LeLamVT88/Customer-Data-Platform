"""Render the supervisor briefing document."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lakehouse.briefing_content import (  # noqa: E402
    ARCHITECTURE,
    COMMITS,
    DECISIONS,
    HEADLINE,
    PROBLEMS,
    SOURCES,
    TODO,
    VERIFIED,
)
from lakehouse.briefing_why import WHY_CLOSING, WHY_OPENING, WHY_TABLE  # noqa: E402
from lakehouse.make_design_docx import Builder, add_page_footer  # noqa: E402

from docx import Document  # noqa: E402
from docx.shared import Cm, Pt  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]


def render(b: Builder) -> None:
    b.title(
        "Báo cáo giai đoạn: tầng Bronze trên AWS S3",
        "Customer Data Platform — Lakehouse Iceberg",
    )
    b.para(
        "Báo cáo này tóm tắt thành quả đã đạt được và giải thích các quyết định "
        "kỹ thuật đã dùng để đạt được thành quả đó. Mọi con số trong tài liệu "
        "đều được đọc lại từ bucket S3 thật hoặc từ lần kiểm chứng thật, không "
        "phải ước lượng.",
        size=Pt(10.5),
    )

    b.heading("1. Thành quả đã đạt được", 1)
    b.table(["Hạng mục", "Giá trị thực tế"], HEADLINE, widths=[5.6, 10.6])
    b.callout(
        "Điểm quan trọng nhất:",
        "Không một dòng DDL nào bị thay đổi. Toàn bộ kết quả đạt được nhờ "
        "kiến trúc tách metadata với nơi lưu dữ liệu, đúng như thiết kế ban đầu.",
    )

    b.heading("2. Vì sao dự án này chọn Iceberg", 1)
    b.para(WHY_OPENING)
    b.table(
        ["Yêu cầu của dự án", "Tính năng Iceberg", "Cách đáp ứng"],
        WHY_TABLE,
        widths=[5.2, 3.6, 7.4],
    )
    b.para(WHY_CLOSING)

    b.heading("3. Kiến trúc sau khi đưa lên S3", 1)
    b.para(
        "Iceberg tách thành hai phần độc lập. Phần này giải thích vì sao việc "
        "chuyển từ MinIO sang S3 thật không phải viết lại bảng nào."
    )
    b.table(
        ["Thành phần", "Hiện thực", "Vai trò"],
        ARCHITECTURE,
        widths=[3.2, 6.0, 7.0],
    )
    b.para(
        "Khi đó truy vấn Iceberg không đọc dữ liệu từ catalog. Catalog chỉ trả "
        "lời: 'bảng này gồm 44 file nằm ở đây, chia theo 31 partition'. Spark "
        "tự đi tải đúng những file đó từ S3. Nhờ vậy một ngày trong tháng đọc "
        "đúng một partition, không phải toàn bộ 31.",
    )

    b.heading("4. Bốn bảng Bronze và trạng thái dữ liệu", 1)
    b.table(
        ["Bảng", "Nguồn", "Số dòng", "Partition", "Trạng thái"],
        SOURCES,
        widths=[3.2, 4.4, 2.4, 1.8, 4.4],
    )
    b.para(
        "Bảng web_events và business_cdc mới chỉ có dữ liệu mẫu vì hạ tầng nguồn "
        "chưa chạy. Phần 8 nói rõ cần gì để nạp thật.",
    )

    b.heading("5. Năm quyết định kỹ thuật và lý do", 1)
    b.para(
        "Mỗi quyết định dưới đây đều có một vấn đề đằng sau nó, một lựa chọn và "
        "một lý do cho lựa chọn đó. Đây là phần thầy có thể hỏi sâu nhất.",
    )
    for index, item in enumerate(DECISIONS, start=1):
        b.heading(f"5.{index}. {item['title']}", 3)
        b.rich([("Vấn đề. ", {"bold": True}), (item["problem"], {})])
        b.rich([("Quyết định. ", {"bold": True}), (item["decision"], {})])
        b.rich([("Lý do. ", {"bold": True}), (item["why"], {})])
        b.rich([("Bằng chứng. ", {"bold": True}), (item["proof"], {})])

    b.heading("6. Những lỗi đã gặp và bài học", 1)
    b.para(
        "Đây là phần cho thấy quá trình làm việc thật. Đáng chú ý: phần lớn lỗi "
        "không báo lỗi mà sai ngầm, nên phải có kiểm tra chủ động.",
    )
    b.table(
        ["Vấn đề", "Biểu hiện", "Cách xử lý"],
        PROBLEMS,
        widths=[4.4, 5.4, 6.4],
    )

    b.heading("7. Đã kiểm chứng được những gì", 1)
    b.para(
        "Bộ kiểm chứng chạy 34 điều kiện trên dữ liệu 42,4 triệu dòng đang nằm "
        "trên S3: 34 đạt, 0 không đạt.",
    )
    b.bullets(VERIFIED)

    b.heading("8. Phần chưa làm và cần gì để làm", 1)
    b.table(
        ["Hạng mục", "Trạng thái", "Cần có", "Rào cảc hiện tại"],
        TODO,
        widths=[3.0, 3.0, 5.0, 5.2],
    )
    b.para(
        "Bước hợp lý kế tiếp là dựng tầng Silver trên S3. Silver có thêm bảng "
        "quarantine và các cờ phát hiện lỗi, nên số partition và số file sẽ "
        "nhiều hơn Bronze, kèm phần partition rewrite cần được xem lại.",
    )

    b.heading("9. Lịch sử thay đổi trong mã nguồn", 1)
    b.table(
        ["Commit", "Nội dung", "Kích thước"],
        COMMITS,
        widths=[2.2, 10.4, 3.6],
        mono_cols=(0,),
    )
    b.para(
        "Tổng cộng 17 file thay đổi, +1.032 dòng. Mỗi commit là một sự việc "
        "lớn nên có thể kiểm tra lại độc lập.",
    )

    b.heading("10. Cách tái lập kết quả", 1)
    b.para(
        "Kết quả trong báo cáo này được tạo ra bằng các lệnh sau. Chúng đều "
        "chạy trên chính bucket S3 đang dùng.",
    )
    b.code_block([
        "# 1. Khởi động catalog PostgreSQL giữ metadata Iceberg",
        ".\\scripts\\lakehouse.ps1 start",
        "",
        "# 2. Kiểm chứng bộ 34 điều kiện trên S3 thật",
        ".\\scripts\\run-job-s3.ps1 src\\pipelines\\lakehouse\\verify_lakehouse.py",
        "",
        "# 3. Kiểm chứng riêng dữ liệu REES46 đã nạp",
        ".\\scripts\\run-job-s3.ps1 src\\pipelines\\lakehouse\\check_rees46_ingest.py",
        "",
        "# 4. Xem trực tiếp cấu trúc file trong bucket",
        "aws s3 ls s3://gr2-customer-data-platform/ --recursive --profile teamate",
    ])
    b.para(
        "Kết quả của hai lệnh kiểm chứng đã được lưu lại trong thư mục "
        "docs/evidence/ để đối chiếu.",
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
    add_page_footer(section, "Báo cáo giai đoạn · Customer Data Platform")

    b = Builder(doc)
    render(b)

    output.parent.mkdir(parents=True, exist_ok=True)
    # A viewer may hold the .docx open on Windows, which blocks the write.
    # The document is written under a new name and the move is best effort,
    # so a locked file never breaks the build.
    staging = output.with_name(output.stem + '.new' + output.suffix)
    doc.save(str(staging))
    try:
        os.replace(staging, output)
    except OSError:
        print(f"[briefing] {output.name} is open elsewhere; wrote {staging.name} instead")
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate the supervisor briefing .docx.")
    parser.add_argument(
        "--output",
        type=Path,
        default=REPO_ROOT / "docs" / "briefing-cho-giang-vien.docx",
    )
    args = parser.parse_args()
    path = build(args.output.expanduser().resolve())
    print(f"Wrote {path} ({path.stat().st_size / 1024:.1f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
