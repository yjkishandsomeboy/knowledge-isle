from io import BytesIO
from pathlib import Path

from fastapi import APIRouter, HTTPException, UploadFile, status
from pypdf import PdfReader

from knowledge_isle_api.api.dependencies import CurrentUser, DatabaseSession
from knowledge_isle_api.schemas.document import DocumentResponse
from knowledge_isle_api.services.documents import (
    ALLOWED_CONTENT_TYPES,
    ALLOWED_FILE_EXTENSIONS,
    MAX_FILE_SIZE_BYTES,
    MAX_PDF_PAGES,
    create_document,
    list_documents,
)
from knowledge_isle_api.services.knowledge_bases import get_knowledge_base

router = APIRouter(prefix="/knowledge-bases/{knowledge_base_id}/documents", tags=["documents"])


@router.get("", response_model=list[DocumentResponse])
async def list_documents_route(
    knowledge_base_id: str,
    session: DatabaseSession,
    user: CurrentUser,
) -> list[DocumentResponse]:
    knowledge_base = await get_knowledge_base(
        session, knowledge_base_id=knowledge_base_id, owner_id=user.id
    )
    if knowledge_base is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Knowledge base not found"
        )
    documents = await list_documents(session, knowledge_base_id)
    return [DocumentResponse.model_validate(item) for item in documents]


@router.post("", response_model=DocumentResponse, status_code=status.HTTP_201_CREATED)
async def upload_document_route(
    knowledge_base_id: str,
    file: UploadFile,
    session: DatabaseSession,
    user: CurrentUser,
) -> DocumentResponse:
    knowledge_base = await get_knowledge_base(
        session, knowledge_base_id=knowledge_base_id, owner_id=user.id
    )
    if knowledge_base is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Knowledge base not found"
        )
    content_type = file.content_type or "application/octet-stream"
    if content_type not in ALLOWED_CONTENT_TYPES:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Only PDF, Markdown, and TXT files are supported",
        )
    filename = file.filename or ""
    extension = Path(filename).suffix.lower()
    if extension not in ALLOWED_FILE_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="File extension is not supported; use .pdf, .md, .markdown, or .txt",
        )
    if content_type not in ALLOWED_FILE_EXTENSIONS[extension]:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="File extension does not match the declared MIME type",
        )
    content = await file.read()
    if not content:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="File is empty"
        )
    if len(content) > MAX_FILE_SIZE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="File exceeds maximum size of 20 MiB",
        )
    if content_type == "application/pdf":
        try:
            page_count = len(PdfReader(BytesIO(content)).pages)
        except Exception as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="PDF content could not be parsed",
            ) from error
        if page_count > MAX_PDF_PAGES:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="PDF exceeds maximum of 300 pages",
            )
    else:
        try:
            content.decode("utf-8-sig")
        except UnicodeDecodeError as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Text content must be valid UTF-8",
            ) from error
    document = await create_document(
        session,
        knowledge_base_id=knowledge_base_id,
        filename=filename or "untitled",
        content_type=content_type,
        content=content,
    )
    return DocumentResponse.model_validate(document)
