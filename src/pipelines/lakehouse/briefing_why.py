"""Additional content for the supervisor briefing.

The section on why the project chose Iceberg. It is written as a table of
project requirements mapped onto Iceberg features, because a list of
generic advantages says nothing about this project.
"""

from __future__ import annotations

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
