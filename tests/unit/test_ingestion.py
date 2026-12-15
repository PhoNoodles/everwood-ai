import pytest

from app.ingestion import Pipeline, split, validate
from checks.pdf import example_pdf


def test_pdf_trailer_and_active_content() -> None:
    data = example_pdf()
    with pytest.raises(ValueError, match="Invalid file"):
        validate(data + b"trailing payload", "application/pdf")
    with pytest.raises(ValueError, match="Active PDF"):
        split(
            data.replace(b"/Type /Catalog", b"/AA   /Catalog"),
            "application/pdf",
            Pipeline(size=200, overlap=10),
        )


def test_windows() -> None:
    text = b"a" * 80 + b"b" * 20 + b"c" * 80
    parts = split(text, "text/plain", Pipeline(size=100, overlap=20))
    assert parts == [(None, text[:100].decode()), (None, text[80:].decode())]


@pytest.mark.parametrize("data", [b"", b"\xff", b"a\x00b", b"%PDF-1.5"])
def test_invalid_text(data: bytes) -> None:
    with pytest.raises(ValueError, match=r"Invalid file|decode"):
        split(data, "text/plain", Pipeline(size=100, overlap=20))
