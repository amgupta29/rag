from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.security import APIKeyHeader
from pydantic import BaseModel
import os

from app.core.ingest import extract_pdf_text, ingest_text

router = APIRouter()

_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def _verify_key(key: str = Depends(_api_key_header)) -> None:
    expected = os.getenv("LANGGRAPH_API_KEY", "")
    if expected and key != expected:
        raise HTTPException(status_code=401, detail="Invalid API key")


class IngestTextRequest(BaseModel):
    text: str
    source_name: str = "pasted-text"
    source_id: str = ""


@router.post("/ingest/file", dependencies=[Depends(_verify_key)])
async def ingest_file(file: UploadFile = File(...)) -> dict:
    data = await file.read()
    name = file.filename or "upload"
    mime = file.content_type or ""

    if mime == "application/pdf" or name.lower().endswith(".pdf"):
        text = extract_pdf_text(data)
        mime = "application/pdf"
    else:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            raise HTTPException(status_code=415, detail=f"Unsupported file type: {mime or name}")
        mime = mime or "text/plain"

    if not text.strip():
        raise HTTPException(status_code=422, detail="No extractable text in file")

    return await ingest_text(text, source_name=name, mime_type=mime)


@router.post("/ingest/text", dependencies=[Depends(_verify_key)])
async def ingest_raw_text(req: IngestTextRequest) -> dict:
    if not req.text.strip():
        raise HTTPException(status_code=422, detail="text must be non-empty")
    return await ingest_text(req.text, source_name=req.source_name, source_id=req.source_id)
