"""Rendered evaluation PDFs must survive the production parser."""

from app.ingestion import Pipeline, extract
from checks.pdf import render

PAGES: list[list[object]] = [
    [
        {"heading": "Cancellations"},
        "We\u2019ll refund the deposit (less a \u00a35 fee) when you cancel at least"
        " 14 days before the booking, provided that no equipment has been collected.",
    ],
    [{"table": [["Plan", "Price"], ["Silver plan", "$25"], ["Gold plan", "$40"]]}],
]


def test_pages_wrapping_tables_and_typography() -> None:
    data = render("Example handbook", PAGES)
    assert data == render("Example handbook", PAGES)
    parts = extract(data, "application/pdf", Pipeline(size=800, overlap=100))
    assert [page for page, _ in parts] == [1, 2]
    first, second = (text for _, text in parts)
    assert "We\u2019ll refund the deposit (less a \u00a35 fee)" in first
    assert "\n" in first[first.index("We\u2019ll") : first.index("collected.")]
    assert "Example handbook" in first
    assert "Page 2 of 2" in second
    rows = [" ".join(line.split()) for line in second.splitlines()]
    assert "Silver plan $25" in rows
    assert "Gold plan $40" in rows
