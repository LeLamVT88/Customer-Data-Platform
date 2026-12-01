"""Render a PNG from the Gold daily activity CSV export."""

from __future__ import annotations

import argparse
import csv
from datetime import date
from pathlib import Path

from matplotlib import dates, ticker
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure


def format_count(value, _position=None):
    return f"{value:,.0f}".replace(",", ".")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("png", type=Path)
    args = parser.parse_args()

    with args.csv.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        parser.error("the Gold CSV contains no data rows")
    days = [date.fromisoformat(row["event_date"]) for row in rows]

    figure = Figure(figsize=(10, 7.2), facecolor="#ffffff")
    FigureCanvasAgg(figure)
    axes = figure.subplots(3, 1, sharex=True)
    figure.suptitle("Hoạt động REES46 theo ngày", x=0.1, ha="left", fontsize=19, fontweight="bold")
    figure.text(0.1, 0.906, f"{days[0]:%d/%m/%Y} – {days[-1]:%d/%m/%Y} (UTC) · Gold REES46",
                fontsize=10, color="#475569")
    series = (
        ("view_count", "Lượt xem", "#23559b"),
        ("cart_count", "Lượt thêm vào giỏ", "#97501c"),
        ("purchase_count", "Sự kiện mua", "#206a56"),
    )
    for axis, (key, label, color) in zip(axes, series):
        values = [int(row[key]) for row in rows]
        axis.plot(days, values, linewidth=1.9, marker="o", markersize=3.3, color=color)
        axis.set_ylim(0, max(1, max(values)) * 1.12)
        axis.set_title(f"{label} · {format_count(sum(values))} trong kỳ", fontsize=11, loc="left", pad=8)
        axis.grid(axis="y", linewidth=0.7, color="#e2e8f0")
        axis.yaxis.set_major_locator(ticker.MaxNLocator(4, integer=True))
        axis.yaxis.set_major_formatter(ticker.FuncFormatter(format_count))
        axis.tick_params(axis="both", labelsize=9, colors="#475569", length=0, pad=6)
        axis.spines[["top", "right", "left", "bottom"]].set_visible(False)
    tick_days = [day for day in days if day in (days[0], days[-1]) or day.day in (5, 10, 15, 20, 25)]
    axes[-1].set_xticks(tick_days)
    axes[-1].xaxis.set_major_formatter(dates.DateFormatter("%d/%m"))
    figure.subplots_adjust(left=0.1, right=0.97, top=0.845, bottom=0.1, hspace=0.53)
    figure.text(0.1, 0.025, "Mỗi biểu đồ có thang đo riêng. Chỉ số mua đếm sự kiện purchase.",
                fontsize=9, color="#475569")

    args.png.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(args.png, dpi=170)


if __name__ == "__main__":
    main()
