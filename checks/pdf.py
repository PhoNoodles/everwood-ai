"""Synthetic PDFs with a real text layer, written without a PDF library."""

import textwrap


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
    return assemble(objects)


def assemble(objects):
    raw = b"%PDF-1.4\n"
    offsets = b"0000000000 65535 f \n"
    for i, obj in enumerate(objects, 1):
        offsets += f"{len(raw):010d} 00000 n \n".encode()
        raw += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    return (
        raw
        + f"xref\n0 {len(objects) + 1}\n".encode()
        + offsets
        + f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n".encode()
        + f"startxref\n{len(raw)}\n%%EOF\n".encode()
    )


def layout(title, blocks, footer):
    """Yield (x, y, text) for one page. Paragraphs wrap and tables use columns."""
    yield 72, 760, title
    y = 730
    for block in blocks:
        if isinstance(block, str):
            rows = [[line] for line in textwrap.wrap(block, 78)]
        elif "heading" in block:
            rows = [[block["heading"]]]
        else:
            rows = block["table"]
        width = 468 // max(len(row) for row in rows)
        for row in rows:
            for column, cell in enumerate(row):
                yield 72 + column * width, y, cell
            y -= 14
        y -= 10
    if y < 60:
        raise ValueError("Page overflow")
    yield 72, 40, footer


def render(title, pages):
    """Deterministic multi-page PDF from headings, paragraphs and tables."""
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(len(pages)))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
        b"/Encoding /WinAnsiEncoding >>",
    ]
    for i, blocks in enumerate(pages):
        stream = b""
        for x, y, text in layout(title, blocks, f"Page {i + 1} of {len(pages)}"):
            for special in "\\()":
                text = text.replace(special, "\\" + special)
            stream += f"BT /F1 11 Tf {x} {y} Td (".encode()
            stream += text.encode("cp1252") + b") Tj ET\n"
        objects += [
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 3 0 R >> >> "
            + f"/Contents {5 + 2 * i} 0 R >>".encode(),
            f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"endstream",
        ]
    return assemble(objects)
