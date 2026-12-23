import io

from pypdf import PdfWriter

from reachpilot.embed import HashEmbedder
from reachpilot.rag import add_document, chunk_text, extract_text, retrieve

CV = """Pouria Beispiel – Lebenslauf

Erfahrung: Java-Backend-Entwickler. Entwicklung von REST-APIs mit Spring Boot und PostgreSQL.

Projekte: Flutter-App für Android und iOS. Führerschein-Trainer mit Offline-Modus.

Hobbys: Schach, Fußball, Reisen nach Italien."""


def test_retrieve_relevant_chunk(session):
    e = HashEmbedder()
    add_document(session, "cv.txt", CV, e, chunk_size=120, overlap=0)
    hits = retrieve(session, "Spring Boot REST Backend", e, k=1)
    assert "Spring Boot" in hits[0].text


def test_chunks_respect_size_and_overlap():
    chunks = chunk_text("a" * 50 + "\n\n" + "b" * 50 + "\n\n" + "c" * 50, size=60, overlap=10)
    assert all(len(c) <= 60 for c in chunks) and len(chunks) == 3


def test_long_paragraph_split():
    chunks = chunk_text("x " * 500, size=200, overlap=20)
    assert len(chunks) > 4 and all(len(c) <= 200 for c in chunks)


def test_extract_txt_and_pdf():
    assert extract_text("a.txt", b"Hallo Welt") == "Hallo Welt"
    w = PdfWriter()
    w.add_blank_page(100, 100)
    buf = io.BytesIO()
    w.write(buf)
    assert extract_text("a.pdf", buf.getvalue()) == ""


def test_extract_unknown_type_rejected():
    import pytest

    with pytest.raises(ValueError):
        extract_text("bild.png", b"\x89PNG")


def test_retrieve_without_documents_empty(session):
    assert retrieve(session, "egal", HashEmbedder()) == []
