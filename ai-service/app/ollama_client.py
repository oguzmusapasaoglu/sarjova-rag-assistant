"""Ollama istemcisi: embedding (Adım 2) ve cevap üretimi (Adım 5).

Embedding nedir?
  Bir metni, anlamını temsil eden sabit uzunlukta bir sayı dizisine (vektör) çevirmektir.
  bge-m3 her metin için 1024 sayılık bir vektör üretir. Anlamca yakın metinlerin vektörleri de
  birbirine yakındır: "Kartımı kaybettim" ile "Kayıp veya çalıntı kart" ortak kelime içermese de
  yakın çıkar. Arama (Adım 3) bu yakınlığı kosinüs benzerliğiyle ölçer.

Ollama REST API: POST /api/embed  {"model": "...", "input": ["metin1", "metin2"]}
                 →  {"embeddings": [[...], [...]]}
                 POST /api/chat   {"model": "...", "messages": [{"role": "system", "content": "..."}, ...],
                                   "stream": false, "options": {"temperature": 0.1, "num_ctx": 8192}}
                 →  {"message": {"role": "assistant", "content": "..."}, "prompt_eval_count": 2310, "eval_count": 85}
"""
from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass

import httpx

from .config import settings

log = logging.getLogger("ollama")


class LLMError(RuntimeError):
    """Dil modeline (Ollama veya Gemini) ulaşılamadı veya beklenmeyen bir cevap döndü."""


class OllamaError(LLMError):
    """Ollama'ya ulaşılamadı veya beklenmeyen bir cevap döndü."""


@dataclass
class ChatResult:
    content: str
    prompt_tokens: int | None = None        # modele giden token sayısı
    completion_tokens: int | None = None    # modelin ürettiği token sayısı
    ms: int = 0
    truncated: bool = False                 # prompt bağlam penceresini doldurdu mu (baş kısmı kesilmiş olabilir)
    model: str | None = None                # cevabı gerçekten üreten model (Gemini'de yedek model olabilir)


class OllamaClient:
    def __init__(
        self,
        base_url: str | None = None,
        timeout: float | None = None,
        batch_size: int | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        # transport: testlerde gerçek Ollama yerine sahte HTTP cevapları vermek için (httpx.MockTransport)
        self._base_url = base_url or settings.ollama_url
        self._http = httpx.AsyncClient(
            base_url=self._base_url,
            timeout=timeout or settings.request_timeout,
            transport=transport,
        )
        self._batch_size = batch_size or settings.embed_batch_size

    async def embed(self, texts: list[str], model: str) -> list[list[float]]:
        """Metinlerin embedding'lerini döner. Sıra korunur.

        Metinler `batch_size`'lık gruplar hâlinde gönderilir: 55 chunk'ı tek istekte göndermek
        hem belleği zorlar hem de tek bir hata hepsini boşa çıkarır.
        """
        if not texts:
            return []
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self._batch_size):
            batch = texts[start:start + self._batch_size]
            vectors.extend(await self._embed_batch(batch, model))
        return vectors

    async def _embed_batch(self, texts: list[str], model: str) -> list[list[float]]:
        try:
            r = await self._http.post("/api/embed", json={"model": model, "input": texts})
        except httpx.HTTPError as ex:
            raise OllamaError(f"Ollama'ya ulaşılamadı ({self._base_url}): {ex}") from ex

        if r.status_code == 404:
            # Ollama, indirilmemiş bir model için 404 döner
            raise OllamaError(f"'{model}' modeli Ollama'da yok. İndirmek için: ollama pull {model}")
        if r.status_code >= 400:
            raise OllamaError(f"Ollama hatası ({r.status_code}): {r.text[:300]}")

        embeddings = r.json().get("embeddings") or []
        if len(embeddings) != len(texts):
            raise OllamaError(f"Ollama {len(texts)} metin için {len(embeddings)} vektör döndü.")
        return [normalize(v) for v in embeddings]

    async def chat(self, messages: list[dict], model: str, temperature: float = 0.1,
                   json_format: bool = False, num_ctx: int | None = None) -> ChatResult:
        """Sohbet modeline mesaj listesi gönderir ve cevabı döner.

        messages: [{"role": "system"|"user"|"assistant", "content": "..."}] — eskiden yeniye.
        json_format: True ise Ollama çıktıyı geçerli JSON olmaya zorlar (router için).
        """
        num_ctx = num_ctx or settings.chat_num_ctx
        body = {
            "model": model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": temperature, "num_ctx": num_ctx},
        }
        if json_format:
            body["format"] = "json"

        started = time.perf_counter()
        try:
            r = await self._http.post("/api/chat", json=body)
        except httpx.TimeoutException as ex:
            # GPU'suz makinede ilk istek (model belleğe yüklenirken) uzun sürebilir: REQUEST_TIMEOUT ile ayarlanır
            raise OllamaError(f"Ollama zaman aşımı ({int(self._http.timeout.read or 0)} sn, {self._base_url}): "
                              f"model cevabı bu sürede üretemedi ({type(ex).__name__})") from ex
        except httpx.HTTPError as ex:
            raise OllamaError(f"Ollama'ya ulaşılamadı ({self._base_url}): {ex or type(ex).__name__}") from ex
        if r.status_code == 404:
            raise OllamaError(f"'{model}' modeli Ollama'da yok. İndirmek için: ollama pull {model}")
        if r.status_code >= 400:
            raise OllamaError(f"Ollama hatası ({r.status_code}): {r.text[:300]}")

        data = r.json()
        content = (data.get("message") or {}).get("content")
        if content is None:
            raise OllamaError("Ollama cevabında 'message.content' yok.")
        prompt_tokens = data.get("prompt_eval_count")
        truncated = prompt_tokens is not None and prompt_tokens >= num_ctx
        if truncated:
            log.warning("Prompt bağlam penceresini doldurdu (%s/%s token) — baş kısmı kesilmiş olabilir.",
                        prompt_tokens, num_ctx)
        return ChatResult(
            model=model,
            content=content.strip(),
            prompt_tokens=prompt_tokens,
            completion_tokens=data.get("eval_count"),
            ms=int((time.perf_counter() - started) * 1000),
            truncated=truncated,
        )

    async def list_models(self) -> list[str]:
        """İndirilmiş modellerin adları (GET /api/tags). /health ve teşhis için."""
        try:
            r = await self._http.get("/api/tags", timeout=5)
            r.raise_for_status()
        except httpx.HTTPError as ex:
            raise OllamaError(f"Ollama'ya ulaşılamadı: {ex}") from ex
        return [m.get("name", "") for m in r.json().get("models", [])]

    async def close(self) -> None:
        await self._http.aclose()


def normalize(vector: list[float]) -> list[float]:
    """Vektörü birim uzunluğa (L2 normu 1) getirir.

    Neden? Kosinüs benzerliği = (a·b) / (|a|·|b|). Vektörler önceden normalize edilirse |a| = |b| = 1 olur
    ve kosinüs benzerliği basit bir iç çarpıma (a·b) dönüşür. Arama sırasında her seferinde uzunluk
    hesaplamaktan kurtuluruz. Ollama'nın /api/embed'i zaten normalize vektör döner; bu bir güvenlik önlemi.
    """
    norm = math.sqrt(sum(x * x for x in vector))
    if norm == 0:
        return vector
    return [x / norm for x in vector]
