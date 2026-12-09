from __future__ import annotations

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from config import get_settings
from rag import answer_question, extract_text_from_bytes, index_document

settings = get_settings()

app = FastAPI(title="Mini RAG API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins if "*" not in settings.cors_origins else ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class QueryRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)


@app.get("/")
def root() -> dict[str, str]:
    return {"service": "Mini RAG API", "status": "ok", "docs": "/docs", "health": "/health"}


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/index")
async def index_endpoint(
    file: UploadFile | None = File(default=None),
    text: str | None = Form(default=None),
    source_name: str | None = Form(default=None),
    clear_existing: bool = Form(default=False),
) -> dict:
    if file is None and (text is None or not text.strip()):
        raise HTTPException(status_code=400, detail="Provide either a file upload or pasted text.")

    try:
        if file is not None and file.filename:
            raw_bytes = await file.read()
            if not raw_bytes:
                raise HTTPException(status_code=400, detail="Uploaded file is empty.")
            extracted = extract_text_from_bytes(file.filename, raw_bytes)
            resolved_source = source_name.strip() if source_name and source_name.strip() else file.filename
        else:
            extracted = (text or "").strip()
            resolved_source = source_name.strip() if source_name and source_name.strip() else "Pasted Text"

        return index_document(
            text=extracted,
            source=resolved_source,
            clear_existing=clear_existing,
            settings=settings,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Indexing failed: {exc}") from exc


@app.post("/query")
def query_endpoint(payload: QueryRequest) -> dict:
    try:
        return answer_question(payload.question, settings=settings)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Query failed: {exc}") from exc
