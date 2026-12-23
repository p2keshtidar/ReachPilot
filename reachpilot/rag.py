"""The user's own documents (CV, product sheet, price list) as grounding for messages."""

import io
import json
import re
from pathlib import Path

import numpy as np
from sqlmodel import Session, select

from reachpilot.embed import Embedder
from reachpilot.models import Chunk, Document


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

        d = docx.Document(io.BytesIO(data))
        return "\n".join(p.text for p in d.paragraphs).strip()
    raise ValueError(f"Dateityp {ext} wird nicht unterstützt (txt, md, pdf, docx).")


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
