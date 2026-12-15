"""Bounded, page-local experimental character windows."""

from io import BytesIO

from pydantic import BaseModel, Field, model_validator
from pypdf import PdfReader


class Pipeline(BaseModel):
    size: int = Field(ge=100, le=3000)
    overlap: int = Field(ge=0)
    version: int = 1

    @model_validator(mode="after")
    def validate_overlap(self) -> Pipeline:
        if self.overlap > self.size // 2:
            raise ValueError("Excessive overlap")
        return self


def validate(data: bytes, mime: str) -> None:
    if (
        mime == "application/pdf"
        and data.startswith(b"%PDF-")
        and b"%%EOF" in data[-1024:]
    ):
        return
    if mime == "text/plain" and data.strip() and not data.startswith(b"%PDF-"):
        text = data.decode("utf-8-sig")
        if text.strip() and all(ord(c) >= 32 or c in "\r\t\n" for c in text):
            return
    raise ValueError("Invalid file")


type Parts = list[tuple[int | None, str]]


def split(data: bytes, mime: str, pipeline: Pipeline) -> Parts:
    validate(data, mime)
    pages: Parts = []
    if mime == "application/pdf":
        pdf = PdfReader(BytesIO(data), strict=True)
        if pdf.is_encrypted or len(pdf.pages) > 100:
            raise ValueError("Unsupported PDF")
        for i, page in enumerate(pdf.pages, 1):
            pages.append((i, page.extract_text().replace("\x00", " ")))
            if sum(len(s) for _, s in pages) > 500000:
                raise ValueError("Too much text")
    else:
        pages.append((None, data.decode("utf-8-sig")))
    chunks: Parts = []
    for number, text in pages:
        if len(text) > 500000:
            raise ValueError("Too much text")
        for start in range(0, len(text), pipeline.size - pipeline.overlap):
            body = text[start : start + pipeline.size].strip()
            if body:
                chunks.append((number, body))
            if start + pipeline.size >= len(text):
                break
    if not 1 <= len(chunks) <= 1000:
        raise ValueError("No text or excessive chunk count")
    return chunks
