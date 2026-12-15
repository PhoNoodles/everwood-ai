"""Tiny synthetic single-page PDF with a real text layer."""


def example_pdf() -> bytes:
    stream = b"BT /F1 12 Tf 72 720 Td (Refund in five days) Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream",
    ]
    raw = b"%PDF-1.4\n"
    offsets = b"0000000000 65535 f \n"
    for i, obj in enumerate(objects, 1):
        offsets += f"{len(raw):010d} 00000 n \n".encode()
        raw += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    return (
        raw
        + b"xref\n0 6\n"
        + offsets
        + b"trailer\n<< /Size 6 /Root 1 0 R >>\n"
        + f"startxref\n{len(raw)}\n%%EOF\n".encode()
    )
