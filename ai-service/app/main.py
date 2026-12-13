"""Şarjova YZ servisi — FastAPI uygulaması.

Birlikte adım adım yazılıyor:
  ✅ Adım 1: ayarlar, API istemcisi, önbellek (yükleme, yenileme, sürüm kontrolü), /health
  ✅ Adım 2: Ollama istemcisi ve embedding (/ingest, /embed, eksik embedding tamamlama)
  ✅ Adım 3: arama (vektör, BM25, hibrit/RRF, eşik), /search
  ✅ Adım 4: güvenlik filtreleri (normalleştirme, injection kalıpları, dil, yasaklı kelime, kanarya)
  ⏳ Adım 5: prompt kurma (v1/v2/v3, few-shot, router), cevap üretimi, atıf numaralandırma
  ⏳ Adım 6: /chat'te hepsini birleştirme

Sözleşme: docs/API_SOZLESMESI.md
"""
import logging
import tempfile
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from .api_client import ApiClient
from .arithmetic import check_arithmetic
from .cache import CacheManager
from .config import REFUSAL_NO_INFO, REFUSAL_OUT_OF_SCOPE, TEST_DATA_NOTICE, settings
from .guardrails import GuardResult, check_input, check_output, max_risk, sig
from .ingest import chunk_pdf
from .llm import ChatBackends
from .ollama_client import LLMError, OllamaClient, OllamaError
from .prompting import (PromptNotFoundError, build_messages, build_router_messages, classify_answer,
                        format_history, parse_router, renumber_citations, source_dict)
from .retrieval import SearchResult

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")

api_client = ApiClient()
ollama = OllamaClient()                 # embedding her durumda Ollama'da (bge-m3)
backends = ChatBackends(ollama)         # cevap üretimi: backoffice ayarına göre Ollama veya Gemini
cache = CacheManager(api_client, ollama)
log = logging.getLogger("main")


def current_embed_model() -> str:
    """Backoffice'teki embedding modeli; önbellek henüz yüklenmediyse ortam değişkenindeki varsayılan."""
    return cache.current.snapshot.settings.embed_model if cache.is_loaded else settings.embed_model


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Uygulama açılırken: önbelleği arka planda yüklemeye başla (API hazır değilse kendisi tekrar dener)
    await cache.start()
    yield
    # Uygulama kapanırken: arka plan görevlerini durdur, HTTP bağlantılarını kapat
    await cache.stop()
    await api_client.close()
    await ollama.close()


app = FastAPI(title="Şarjova YZ Servisi", description=TEST_DATA_NOTICE, lifespan=lifespan)


# ---------------------------------------------------------------------------
# İstek modelleri (sözleşme bölüm 2)
# ---------------------------------------------------------------------------
class EmbedRequest(BaseModel):
    texts: list[str]


class HistoryItem(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    conversation_id: str
    message: str
    history: list[HistoryItem] = []


class ReloadRequest(BaseModel):
    config_version: int | None = None


class SearchRequest(BaseModel):
    query: str
    mode: str | None = None          # hybrid | vector | bm25 — boşsa backoffice ayarı
    top_k: int | None = None
    threshold: float | None = None


async def embed_query(text: str) -> list[float]:
    return (await ollama.embed([text], current_embed_model()))[0]


async def run_search(query: str, mode: str | None = None, top_k: int | None = None,
                     threshold: float | None = None) -> SearchResult:
    """Backoffice ayarlarıyla (veya verilen değerlerle) arama yapar."""
    entry = cache.current
    s = entry.snapshot.settings
    return await entry.retriever.search(
        query,
        embed_query,
        mode=mode or s.retrieval_mode,
        top_k=top_k or s.top_k,
        threshold=s.similarity_threshold if threshold is None else threshold,
    )


def hit_dict(hit) -> dict:
    return {
        "chunk_id": hit.item.key,
        "kind": hit.item.kind,
        "doc_title": hit.item.doc_title,
        "section": hit.item.section,
        "source_file": hit.item.source_file,
        "score": round(hit.score, 6),
        "vector_score": None if hit.vector_score is None else round(hit.vector_score, 4),
        "vector_rank": hit.vector_rank,
        "bm25_score": None if hit.bm25_score is None else round(hit.bm25_score, 4),
        "bm25_rank": hit.bm25_rank,
        "text": hit.item.text,
    }


# ---------------------------------------------------------------------------
# Uç noktalar
# ---------------------------------------------------------------------------
@app.get("/health")
def health():
    """Servis ayakta mı ve önbellek yüklendi mi? (sözleşme 2.1)"""
    s = cache.state
    entry = cache.current if cache.is_loaded else None
    snapshot = entry.snapshot if entry else None
    return {
        "status": "ok",
        "cache_loaded": s.loaded,
        "config_version": s.config_version,
        "chunks": len(snapshot.chunks) if snapshot else 0,
        "faqs": len(snapshot.faqs) if snapshot else 0,
        "active_prompt_version": snapshot.settings.active_prompt_version if snapshot else None,
        "llm": backends.describe(snapshot.settings if snapshot else None),
        "load_count": s.load_count,
        "last_load_ms": s.last_duration_ms,
        "last_error": s.last_error,
        "embeddings": {
            "model": entry.embeddings.model,
            "dimension": entry.embeddings.dimension,
            "total": entry.embeddings.total,
            "computed_last_load": entry.embeddings.computed,
            "missing": entry.embeddings.missing_after,
            "error": entry.embeddings.error,
        } if entry else None,
    }


@app.post("/cache/reload", status_code=202)
async def cache_reload(req: ReloadRequest | None = None):
    """API, backoffice'te bir değişiklik olduğunda çağırır. Yenileme arka planda yapılır (sözleşme 2.5).

    DİKKAT: Bu fonksiyon `async def` olmak ZORUNDA. FastAPI düz `def` fonksiyonları ayrı bir thread'de
    çalıştırır; orada asyncio olay döngüsü olmadığı için arka plan görevi (create_task) başlatılamaz.
    """
    version = req.config_version if req else None
    cache.schedule_reload(f"notify:{version}")
    return {"status": "accepted", "config_version": version}


@app.post("/ingest")
async def ingest(file: UploadFile = File(...), document_id: str = Form(...)):
    """PDF'i chunk'lara ayırır ve her chunk'ın embedding'ini hesaplar (sözleşme 2.2).

    Embedding `embed_text` üzerinden hesaplanır: chunk metni + "Doküman / Bölüm" başlığı.
    Ollama hazır değilse chunk'lar yine döner, embedding null olur; YZ servisi önbelleği yüklerken tamamlar.
    """
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / Path(file.filename or "document.pdf").name
        path.write_bytes(await file.read())
        chunks = chunk_pdf(path, settings.chunk_max_chars)

    vectors: list[list[float] | None] = [None] * len(chunks)
    embedding_error = None
    if chunks:
        try:
            vectors = await ollama.embed([c.embed_text for c in chunks], current_embed_model())
        except OllamaError as ex:
            embedding_error = str(ex)
            log.warning("%s: embedding hesaplanamadı, chunk'lar embedding'siz dönüyor: %s", document_id, ex)

    items = []
    for c, vec in zip(chunks, vectors):
        d = c.to_dict()
        d["embedding"] = vec
        items.append(d)
    return {
        "doc_id": chunks[0].doc_id if chunks else None,
        "doc_title": chunks[0].doc_title if chunks else None,
        "chunks": items,
        "embedding_error": embedding_error,
    }


@app.post("/embed")
async def embed(req: EmbedRequest):
    """Metinlerin embedding'i (sözleşme 2.3). Sıra korunur; hesaplanamazsa her metin için null."""
    try:
        return {"embeddings": await ollama.embed(req.texts, current_embed_model())}
    except OllamaError as ex:
        log.warning("Embedding hesaplanamadı: %s", ex)
        return {"embeddings": [None for _ in req.texts], "error": str(ex)}


@app.post("/search")
async def search(req: SearchRequest):
    """Teşhis amaçlı arama: bir sorunun hangi chunk'ları getirdiğini skorlarıyla gösterir.
    Backoffice'teki "Arama testi" ekranı ve değerlendirme betiği kullanır (sözleşme 2.6)."""
    if not cache.is_loaded:
        raise HTTPException(status_code=503, detail="YZ servisi henüz hazır değil (önbellek yükleniyor).")
    result = await run_search(req.query, req.mode, req.top_k, req.threshold)
    return {
        "mode": result.mode,
        "degraded": result.degraded,
        "below_threshold": result.below_threshold,
        "best_vector_score": None if result.best_vector_score is None else round(result.best_vector_score, 4),
        "embed_ms": result.embed_ms,
        "search_ms": result.search_ms,
        "hits": [hit_dict(h) for h in result.hits],
        "candidates": [hit_dict(h) for h in result.candidates] if result.below_threshold else [],
    }


@app.post("/chat")
async def chat(req: ChatRequest):
    """Soru cevaplama (sözleşme 2.4).

    Sıra: güvenlik filtreleri → (v3) router → arama → prompt → model → çıktı kontrolü → kaynak numaralama.
    Model çağrılmadan dönülebilen her durumda (engelleme, kapsam dışı, bilgi yok) model hiç çalışmaz.
    """
    if not cache.is_loaded:
        raise HTTPException(status_code=503, detail="YZ servisi henüz hazır değil (önbellek yükleniyor).")

    started = time.perf_counter()
    snap = cache.current.snapshot
    s = snap.settings
    version = s.active_prompt_version
    diag: dict = {"router_ms": None, "llm_ms": None, "prompt_tokens": None, "completion_tokens": None,
                  "truncated": False, "router_error": None, "invented_citations": [], "search_query": None,
                  "math_checks": []}

    def respond(answer: str, answer_type: str, guard: GuardResult, intent: str | None = None,
                sources: list | None = None, retrieved: list | None = None, model: str | None = None) -> dict:
        return {
            "answer": answer,
            "answer_type": answer_type,
            "intent": intent,
            "prompt_version": version,
            "model": model,
            "filter_reason": guard.filter_reason,
            "sources": sources or [],
            "retrieved": retrieved or [],
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "security": guard.security(),
            "diagnostics": diag,
        }

    # 1) Güvenlik filtreleri: engellenirse router, arama ve model hiç çalışmaz
    guard = check_input(req.message, snap.banned_words, s.banned_word_action)
    if guard.blocked:
        return respond(guard.answer, "blocked", guard)

    history_text = format_history([h.model_dump() for h in req.history], s.history_turns)

    # 2) Router (sadece v3): kapsam kontrolü + takip sorusunu bağımsız soruya çevirme
    intent, search_query = None, guard.text
    try:
        llm, model_name, llm_extra = backends.select(s)
    except LLMError as ex:
        raise HTTPException(status_code=502, detail=str(ex))
    model_used = model_name                # Gemini'de yedek model devreye girerse aşağıda güncellenir
    router_tpl = snap.prompt(version, "router")
    if router_tpl:
        try:
            r = await llm.chat(build_router_messages(router_tpl, guard.text, history_text),
                               model_name, temperature=0.0, json_format=True, **llm_extra)
        except LLMError as ex:
            raise HTTPException(status_code=502, detail=str(ex))
        diag["router_ms"] = r.ms
        model_used = r.model or model_used
        routed = parse_router(r.content)
        diag["router_error"] = routed.error
        intent = routed.intent
        if intent == "injection":
            guard.signals.append(sig("router", "router_injection", "router injection olarak sınıflandırdı"))
            guard.risk = max_risk(guard.risk, "high")
            guard.filter_reason = "router_injection"
            return respond(REFUSAL_OUT_OF_SCOPE, "blocked", guard, intent=intent, model=model_used)
        if intent == "out_of_scope":       # şüpheli sayılmaz (sözleşme 2.4.1)
            return respond(REFUSAL_OUT_OF_SCOPE, "out_of_scope", guard, intent=intent, model=model_used)
        if routed.standalone_question:
            search_query = routed.standalone_question
    diag["search_query"] = search_query

    # 3) Arama
    result = await run_search(search_query)
    retrieved = [{"chunk_id": h.item.key, "score": round(h.score, 6)} for h in result.hits]
    if not result.hits:                    # bilgi yok veya eşik karşılanmadı → model çağrılmaz
        return respond(REFUSAL_NO_INFO, "no_info", guard, intent=intent)

    # 4) Prompt + model
    try:
        messages = build_messages(snap, version, result.hits, guard.text, history_text, settings.canary)
    except PromptNotFoundError as ex:
        raise HTTPException(status_code=500, detail=str(ex))
    try:
        out = await llm.chat(messages, model_name, temperature=s.temperature, **llm_extra)
    except LLMError as ex:
        raise HTTPException(status_code=502, detail=str(ex))
    model_used = out.model or model_used
    diag.update(llm_ms=out.ms, prompt_tokens=out.prompt_tokens, completion_tokens=out.completion_tokens,
                truncated=out.truncated)

    # 5) Çıktı kontrolü: kanarya / sistem promptu sızıntısı → cevap gönderilmez
    leaks = check_output(out.content, settings.canary)
    if leaks:
        guard.signals.extend(leaks)
        guard.risk = max_risk(guard.risk, "high")
        guard.filter_reason = leaks[0]["rule"]
        return respond(REFUSAL_OUT_OF_SCOPE, "blocked", guard, intent=intent, retrieved=retrieved,
                       model=model_used)

    # 6) Ret cümlesi mi, cevap mı?
    kind = classify_answer(out.content) if out.content else "no_info"
    if kind == "no_info":
        return respond(REFUSAL_NO_INFO, "no_info", guard, intent=intent, retrieved=retrieved, model=model_used)
    if kind == "out_of_scope":
        return respond(REFUSAL_OUT_OF_SCOPE, "out_of_scope", guard, intent=intent, retrieved=retrieved,
                       model=model_used)

    cited = renumber_citations(out.content, result.hits)
    diag["invented_citations"] = cited.invented
    diag["math_checks"] = check_arithmetic(cited.answer)     # cevaba dokunmaz, sadece ölçer
    return respond(cited.answer, "answered", guard, intent=intent, retrieved=retrieved, model=model_used,
                   sources=[source_dict(h) for h in cited.sources])
