"""Bounded, page-local experimental character windows."""

import json
import os
import subprocess
import sys
from io import BytesIO
from pathlib import Path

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
        and data.rstrip().endswith(b"%%EOF")
        and b"startxref" in data[-1024:]
    ):
        return
    if mime == "text/plain" and data.strip() and not data.startswith(b"%PDF-"):
        text = data.decode("utf-8-sig")
        if text.strip() and all(c.isprintable() or c.isspace() for c in text):
            return
    raise ValueError("Invalid file")


type Parts = list[tuple[int | None, str]]


def split(data: bytes, mime: str, pipeline: Pipeline) -> Parts:
    validate(data, mime)
    pages: Parts = []
    if mime == "application/pdf":
        pdf = PdfReader(BytesIO(data), strict=True)
        if any(key in pdf.root_object for key in ("/OpenAction", "/AA", "/AcroForm")):
            raise ValueError("Active PDF")
        names = pdf.root_object.get("/Names")
        if names and any(
            k in names.get_object() for k in ("/EmbeddedFiles", "/JavaScript")
        ):
            raise ValueError("Embedded PDF content")
        if pdf.is_encrypted or len(pdf.pages) > 100:
            raise ValueError("Unsupported PDF")
        for i, page in enumerate(pdf.pages, 1):
            if "/AA" in page:
                raise ValueError("Active page")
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


def extract(data: bytes, mime: str, pipeline: Pipeline) -> Parts:
    if mime != "application/pdf":
        return split(data, mime, pipeline)
    # No database credentials or provider secrets enter the parser environment.
    result = subprocess.run(  # noqa: S603
        [
            sys.executable,
            "-I",
            str(Path(__file__).resolve()),
            pipeline.model_dump_json(),
        ],
        input=data,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=True,
        timeout=20,
        env={k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR") if k in os.environ},
    )
    return [(int(page), str(text)) for page, text in json.loads(result.stdout)]


if __name__ == "__main__":
    if sys.platform.startswith("linux"):
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (384 << 20, 384 << 20))
        resource.setrlimit(resource.RLIMIT_CPU, (12, 12))
    result_parts = split(
        sys.stdin.buffer.read(),
        "application/pdf",
        Pipeline.model_validate_json(sys.argv[1]),
    )
    sys.stdout.buffer.write(json.dumps(result_parts).encode("ascii"))
