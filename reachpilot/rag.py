"""The user's own documents (CV, product sheet, price list) as grounding for messages."""

import io
import json
import re
import zipfile
from pathlib import Path

import numpy as np
from sqlmodel import Session, select

from reachpilot.embed import Embedder
from reachpilot.models import Chunk, Document

MOST_BYTES, MOST_UNPACKED = 300_000_000, 200_000_000  # all files of one user together, and one file unpacked


def extract_text(filename: str, data: bytes) -> str:
    ext = Path(filename).suffix.lower()
    if ext in (".txt", ".md", ".csv", ""):
        return data.decode("utf-8", errors="replace").strip()
    if ext == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        text = "\n".join((p.extract_text() or "") for p in reader.pages)
        return re.sub(r"[\x00-\x08\x0b-\x1f\x7f\uf0b7]", "•", text.replace("\r", "\n")).strip()  # odd bullet characters
    if ext == ".docx":
        import docx

        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if sum(i.file_size for i in z.infolist()) > MOST_UNPACKED:  # a few kilobytes can unpack to gigabytes
                raise ValueError("Diese Datei ist ausgepackt zu groß.")
        d = docx.Document(io.BytesIO(data))
        return "\n".join(p.text for p in d.paragraphs).strip()
    raise ValueError(f"Dateityp {ext} wird nicht unterstützt (txt, md, pdf, docx).")


def clean_name(filename: str | None) -> str:
    """Never a path, never empty, nothing a file system stumbles over."""
    name = re.sub(r"[\x00-\x1f/\\:]", "", Path((filename or "").replace("\\", "/")).name).strip(". ")
    stem, dot, end = name.rpartition(".")
    return f"{stem[:100]}{dot}{end[:10]}" if stem else name[:100] or "dokument.txt"


def keep_file(folder: Path, name: str, data: bytes) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    if sum(f.stat().st_size for f in folder.iterdir() if f.is_file() and f != path) + len(data) > MOST_BYTES:
        raise ValueError("Deine Unterlagen sind zusammen zu groß. Lösche zuerst eine Datei.")
    path.write_bytes(data)
    path.chmod(0o600)
    return path


def chunk_text(text: str, size: int = 800, overlap: int = 100) -> list[str]:
    """Paragraph-aware chunks of at most `size` chars; long paragraphs are split with overlap."""
    pieces: list[str] = []
    for para in (p.strip() for p in text.split("\n\n")):
        if not para:
            continue
        if len(para) <= size:
            pieces.append(para)
            continue
        step = max(size - overlap, 1)
        for i in range(0, len(para), step):
            pieces.append(para[i : i + size])
            if i + size >= len(para):
                break
    chunks: list[str] = []
    for p in pieces:
        if chunks and len(chunks[-1]) + 2 + len(p) <= size:
            chunks[-1] += "\n\n" + p
        else:
            chunks.append(p)
    return chunks


def add_document(session: Session, name: str, text: str, embedder: Embedder, chunk_size: int = 800, overlap: int = 100) -> Document:
    doc = Document(name=name, text=text)
    session.add(doc)
    session.flush()
    parts = chunk_text(text, chunk_size, overlap)
    if parts:
        vectors = embedder.embed(parts)
        for part, vec in zip(parts, vectors, strict=True):
            session.add(Chunk(document_id=doc.id, text=part, vector_json=json.dumps([round(float(x), 5) for x in vec])))
    session.commit()
    session.refresh(doc)
    return doc


def retrieve(session: Session, query: str, embedder: Embedder, k: int = 5) -> list[Chunk]:
    chunks = session.exec(select(Chunk)).all()
    if not chunks:
        return []
    q = embedder.embed([query])[0]
    m = np.array([json.loads(c.vector_json) for c in chunks], dtype=np.float32)
    if m.shape[1] != q.shape[0]:  # embedder changed since indexing: re-embed on the fly
        m = embedder.embed([c.text for c in chunks])
    scores = m @ q
    order = np.argsort(-scores)[:k]
    return [chunks[i] for i in order]
