"""YZ servisi — GEÇİCİ İSKELET.

Bu dosya, .NET API ve arayüzler YZ servisi yazılmadan da uçtan uca çalışabilsin diye vardır.
Asıl YZ servisi (embedding, hibrit arama, prompt sürümleri, filtreler) birlikte, adım adım yazılacak
ve bu dosyanın yerini alacak.

Şu an:
  - /ingest   GERÇEK: PDF'i app/ingest.py ile chunk'lara ayırır (embedding henüz yok → null)
  - /embed    yer tutucu: null döner
  - /chat     yer tutucu: sabit bir cevap döner
  - /cache/reload, /health
"""
import tempfile
import time
from pathlib import Path

from fastapi import FastAPI, File, Form, UploadFile
from pydantic import BaseModel

from .config import TEST_DATA_NOTICE
from .ingest import chunk_pdf

app = FastAPI(title="Şarjova YZ Servisi (geçici iskelet)", description=TEST_DATA_NOTICE)


class EmbedRequest(BaseModel):
    texts: list[str]


class HistoryItem(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    conversation_id: str
    message: str
    history: list[HistoryItem] = []


@app.get("/health")
def health():
    return {"status": "ok", "mode": "skeleton"}


@app.post("/ingest")
async def ingest(file: UploadFile = File(...), document_id: str = Form(...)):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / Path(file.filename or "document.pdf").name
        path.write_bytes(await file.read())
        chunks = chunk_pdf(path)

    items = []
    for c in chunks:
        d = c.to_dict()
        d["embedding"] = None  # embedding adımı YZ servisinde birlikte yazılacak
        items.append(d)
    return {
        "doc_id": chunks[0].doc_id if chunks else None,
        "doc_title": chunks[0].doc_title if chunks else None,
        "chunks": items,
    }


@app.post("/embed")
def embed(req: EmbedRequest):
    return {"embeddings": [None for _ in req.texts]}


@app.post("/chat")
def chat(req: ChatRequest):
    started = time.perf_counter()
    answer = (
        "[Geçici iskelet] YZ servisi henüz yazılmadı; bu yanıt sabit bir yer tutucudur. "
        f"Sorunuz alındı: \"{req.message}\""
    )
    return {
        "answer": answer,
        "answer_type": "answered",
        "intent": None,
        "prompt_version": None,
        "model": None,
        "filter_reason": None,
        "sources": [],
        "retrieved": [],
        "latency_ms": int((time.perf_counter() - started) * 1000),
    }


@app.post("/cache/reload", status_code=202)
def cache_reload():
    return {"status": "accepted"}
