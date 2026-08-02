from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from test_auth import setup_admin

from knowledge_isle_api.services import documents as documents_service


def test_document_upload_and_list(client: TestClient, monkeypatch) -> None:
    setup_admin(client)
    knowledge_base = client.post("/api/v1/knowledge-bases", json={"name": "Notes"}).json()

    monkeypatch.setattr(documents_service.storage, "put", lambda *_args: None)
    monkeypatch.setattr(documents_service, "queue_document_processing", lambda *_args: None)
    response = client.post(
        f"/api/v1/knowledge-bases/{knowledge_base['id']}/documents",
        files={"file": ("readme.md", b"# Hello\n\nKnowledge Isle", "text/markdown")},
    )

    assert response.status_code == 201
    document = response.json()
    assert document["originalFilename"] == "readme.md"
    assert document["status"] == "processing"
    assert document["extractedText"] is None

    list_response = client.get(
        f"/api/v1/knowledge-bases/{knowledge_base['id']}/documents"
    )
    assert list_response.status_code == 200
    assert list_response.json()[0]["id"] == document["id"]


def test_document_upload_rejects_unsupported_type(client: TestClient) -> None:
    setup_admin(client)
    knowledge_base = client.post("/api/v1/knowledge-bases", json={"name": "Notes"}).json()

    response = client.post(
        f"/api/v1/knowledge-bases/{knowledge_base['id']}/documents",
        files={"file": ("image.png", b"not an image", "image/png")},
    )

    assert response.status_code == 415


def test_document_upload_rejects_unsupported_extension(
    client: TestClient, monkeypatch
) -> None:
    setup_admin(client)
    knowledge_base = client.post("/api/v1/knowledge-bases", json={"name": "Notes"}).json()
    storage_calls: list[tuple[object, ...]] = []
    queue_calls: list[tuple[object, ...]] = []
    monkeypatch.setattr(
        documents_service.storage, "put", lambda *args: storage_calls.append(args)
    )
    monkeypatch.setattr(
        documents_service,
        "queue_document_processing",
        lambda *args: queue_calls.append(args),
    )

    response = client.post(
        f"/api/v1/knowledge-bases/{knowledge_base['id']}/documents",
        files={"file": ("notes.csv", b"hello", "text/plain")},
    )

    assert response.status_code == 415
    assert response.json()["detail"] == (
        "File extension is not supported; use .pdf, .md, .markdown, or .txt"
    )
    assert storage_calls == []
    assert queue_calls == []

    list_response = client.get(f"/api/v1/knowledge-bases/{knowledge_base['id']}/documents")
    assert list_response.json() == []


@pytest.mark.parametrize(
    ("filename", "content_type"),
    [("notes.md", "text/plain"), ("notes.txt", "text/markdown"), ("notes.pdf", "text/plain")],
)
def test_document_upload_rejects_extension_mime_mismatch(
    client: TestClient, monkeypatch, filename: str, content_type: str
) -> None:
    setup_admin(client)
    knowledge_base = client.post("/api/v1/knowledge-bases", json={"name": "Notes"}).json()
    storage_calls: list[tuple[object, ...]] = []
    queue_calls: list[tuple[object, ...]] = []
    monkeypatch.setattr(
        documents_service.storage, "put", lambda *args: storage_calls.append(args)
    )
    monkeypatch.setattr(
        documents_service,
        "queue_document_processing",
        lambda *args: queue_calls.append(args),
    )

    response = client.post(
        f"/api/v1/knowledge-bases/{knowledge_base['id']}/documents",
        files={"file": (filename, b"hello", content_type)},
    )

    assert response.status_code == 415
    assert response.json()["detail"] == "File extension does not match the declared MIME type"
    assert storage_calls == []
    assert queue_calls == []


def test_document_upload_rejects_invalid_utf8_text(client: TestClient, monkeypatch) -> None:
    setup_admin(client)
    knowledge_base = client.post("/api/v1/knowledge-bases", json={"name": "Notes"}).json()
    storage_calls: list[tuple[object, ...]] = []
    queue_calls: list[tuple[object, ...]] = []
    monkeypatch.setattr(documents_service.storage, "put", lambda *args: storage_calls.append(args))
    monkeypatch.setattr(
        documents_service,
        "queue_document_processing",
        lambda *args: queue_calls.append(args),
    )

    response = client.post(
        f"/api/v1/knowledge-bases/{knowledge_base['id']}/documents",
        files={"file": ("invalid.txt", b"valid prefix\xff", "text/plain")},
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "Text content must be valid UTF-8"
    assert storage_calls == []
    assert queue_calls == []

    list_response = client.get(f"/api/v1/knowledge-bases/{knowledge_base['id']}/documents")
    assert list_response.status_code == 200
    assert list_response.json() == []


def test_document_upload_accepts_valid_utf8_text(client: TestClient, monkeypatch) -> None:
    setup_admin(client)
    knowledge_base = client.post("/api/v1/knowledge-bases", json={"name": "Notes"}).json()
    monkeypatch.setattr(documents_service.storage, "put", lambda *_args: None)
    monkeypatch.setattr(documents_service, "queue_document_processing", lambda *_args: None)

    response = client.post(
        f"/api/v1/knowledge-bases/{knowledge_base['id']}/documents",
        files={"file": ("notes.txt", "caf\u00e9".encode("utf-8"), "text/plain")},
    )

    assert response.status_code == 201
    assert response.json()["originalFilename"] == "notes.txt"


@pytest.mark.parametrize("content", [b"not a PDF", b"%PDF-1.4\ntruncated"])
def test_document_upload_rejects_unparseable_pdf(
    client: TestClient, monkeypatch, content: bytes
) -> None:
    setup_admin(client)
    knowledge_base = client.post("/api/v1/knowledge-bases", json={"name": "Notes"}).json()
    storage_calls: list[tuple[object, ...]] = []
    queue_calls: list[tuple[object, ...]] = []
    monkeypatch.setattr(
        documents_service.storage, "put", lambda *args: storage_calls.append(args)
    )
    monkeypatch.setattr(
        documents_service,
        "queue_document_processing",
        lambda *args: queue_calls.append(args),
    )

    response = client.post(
        f"/api/v1/knowledge-bases/{knowledge_base['id']}/documents",
        files={"file": ("broken.pdf", content, "application/pdf")},
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "PDF content could not be parsed"
    assert storage_calls == []
    assert queue_calls == []

    list_response = client.get(
        f"/api/v1/knowledge-bases/{knowledge_base['id']}/documents"
    )
    assert list_response.status_code == 200
    assert list_response.json() == []


def test_document_upload_rejects_oversized_file(
    client: TestClient, monkeypatch
) -> None:
    setup_admin(client)
    knowledge_base = client.post("/api/v1/knowledge-bases", json={"name": "Notes"}).json()
    storage_calls: list[tuple[object, ...]] = []
    queue_calls: list[tuple[object, ...]] = []
    monkeypatch.setattr(
        documents_service.storage, "put", lambda *args: storage_calls.append(args)
    )
    monkeypatch.setattr(
        documents_service,
        "queue_document_processing",
        lambda *args: queue_calls.append(args),
    )

    response = client.post(
        f"/api/v1/knowledge-bases/{knowledge_base['id']}/documents",
        files={
            "file": (
                "large.txt",
                b"x" * (20 * 1024 * 1024 + 1),
                "text/plain",
            )
        },
    )

    assert response.status_code == 413
    assert response.json()["detail"] == "File exceeds maximum size of 20 MiB"
    assert storage_calls == []
    assert queue_calls == []


def test_document_upload_accepts_valid_pdf(client: TestClient, monkeypatch) -> None:
    setup_admin(client)
    knowledge_base = client.post("/api/v1/knowledge-bases", json={"name": "Notes"}).json()
    pdf = BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    writer.write(pdf)
    monkeypatch.setattr(documents_service.storage, "put", lambda *_args: None)
    monkeypatch.setattr(documents_service, "queue_document_processing", lambda *_args: None)

    response = client.post(
        f"/api/v1/knowledge-bases/{knowledge_base['id']}/documents",
        files={"file": ("readable.pdf", pdf.getvalue(), "application/pdf")},
    )

    assert response.status_code == 201
    assert response.json()["originalFilename"] == "readable.pdf"


def test_document_upload_rejects_pdf_over_page_limit(
    client: TestClient, monkeypatch
) -> None:
    setup_admin(client)
    knowledge_base = client.post("/api/v1/knowledge-bases", json={"name": "Notes"}).json()
    pdf = BytesIO()
    writer = PdfWriter()
    for _ in range(301):
        writer.add_blank_page(width=72, height=72)
    writer.write(pdf)
    storage_calls: list[tuple[object, ...]] = []
    queue_calls: list[tuple[object, ...]] = []
    monkeypatch.setattr(
        documents_service.storage, "put", lambda *args: storage_calls.append(args)
    )
    monkeypatch.setattr(
        documents_service,
        "queue_document_processing",
        lambda *args: queue_calls.append(args),
    )

    response = client.post(
        f"/api/v1/knowledge-bases/{knowledge_base['id']}/documents",
        files={"file": ("too-many-pages.pdf", pdf.getvalue(), "application/pdf")},
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "PDF exceeds maximum of 300 pages"
    assert storage_calls == []
    assert queue_calls == []
