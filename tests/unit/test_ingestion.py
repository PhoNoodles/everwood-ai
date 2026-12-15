import pytest

from app.ingestion import Pipeline, split


def test_windows() -> None:
    text = b"a" * 80 + b"b" * 20 + b"c" * 80
    parts = split(text, "text/plain", Pipeline(size=100, overlap=20))
    assert parts == [(None, text[:100].decode()), (None, text[80:].decode())]


@pytest.mark.parametrize("data", [b"", b"\xff", b"a\x00b", b"%PDF-1.5"])
def test_invalid_text(data: bytes) -> None:
    with pytest.raises(ValueError, match=r"Invalid file|decode"):
        split(data, "text/plain", Pipeline(size=100, overlap=20))
