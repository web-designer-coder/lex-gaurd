import hashlib
import io
import re
from collections import Counter
from pathlib import Path

from pypdf import PdfReader

TOKEN = re.compile(r"[^\W_]+", re.UNICODE)


def tokens(text: str) -> list[str]:
    return TOKEN.findall(text.casefold())


def term_counts(text: str) -> dict[str, int]:
    return dict(Counter(tokens(text)))


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def parse_file(filename: str, data: bytes) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix in {".txt", ".md"}:
        text = data.decode("utf-8-sig")
    elif suffix == ".pdf":
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted or len(reader.pages) > 100:
            raise ValueError("Encrypted PDFs and PDFs over 100 pages are unsupported")
        text = "\n\n".join(page.extract_text() or "" for page in reader.pages)
    else:
        raise ValueError("Supported file types are .txt, .md and text-based .pdf")
    if not text.strip() or len(text) > 250_000:
        raise ValueError("Extracted text must contain 1 to 250,000 characters")
    return text


def chunk_text(text: str, size: int = 180, overlap: int = 30) -> list[str]:
    if size <= 0 or not 0 <= overlap < size:
        raise ValueError("Invalid chunk size or overlap")
    words = text.split()
    if any(len(word) > 1400 for word in words):
        raise ValueError("Document contains an unbroken token over 1,400 characters")
    chunks = []
    start = 0
    while start < len(words):
        end = start
        length = 0
        while end < len(words) and end - start < size:
            next_length = length + len(words[end]) + (1 if end > start else 0)
            if next_length > 1400:
                break
            length = next_length
            end += 1
        chunk = " ".join(words[start:end])
        if tokens(chunk):
            chunks.append(chunk)
        if end == len(words):
            break
        start = max(start + 1, end - overlap)
    return chunks
