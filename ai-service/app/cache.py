"""Önbellek yöneticisi (sözleşme bölüm 4).

YZ servisi her soruda API'ye gitmez: açılışta tüm veriyi (snapshot) bir kez alır ve bellekte tutar.
Veri ne zaman yenilenir?
  1. API "yenile" dediğinde (POST /cache/reload) — backoffice'te bir şey değişince anında.
  2. Arka planda her 60 sn'de bir sürüm kontrolü — 1. adımdaki bildirim kaçarsa yedek.

Kesintisiz geçiş: Yeni snapshot tamamen hazırlanana kadar eskisi kullanılmaya devam eder, hazır olunca
tek satırda değiştirilir (atomik). Böylece yenileme sırasında gelen sorular yarım veri görmez.

Hazırlama aşaması (_build):
  - Adım 2: embedding'i eksik chunk/SSS'lerin vektörleri Ollama ile hesaplanır ve API'ye geri yazılır.
            Ollama hazır değilse (ör. model hâlâ iniyor) eksikler kaydedilir ve periyodik kontrolde tekrar denenir.
  - Adım 3: arama indeksleri (vektör matrisi, BM25) kurulur.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections import Counter
from dataclasses import dataclass, field

from .api_client import ApiClient
from .config import settings
from .models import Snapshot
from .ollama_client import OllamaClient, OllamaError
from .retrieval import Retriever, build_items

log = logging.getLogger("cache")


@dataclass
class CacheState:
    """Önbelleğin durumunu /health için özetler."""

    loaded: bool = False
    config_version: int | None = None
    loaded_at: float | None = None
    load_count: int = 0
    last_error: str | None = None
    last_duration_ms: int | None = None


@dataclass
class EmbeddingStats:
    """Önbellek hazırlanırken embedding durumu."""

    model: str | None = None
    dimension: int | None = None
    total: int = 0
    missing_before: int = 0          # API'den embedding'siz gelen kayıt sayısı
    computed: int = 0                # bu yüklemede Ollama ile hesaplanan
    saved_to_api: int = 0            # API'ye geri yazılan
    missing_after: int = 0           # hâlâ embedding'i olmayan (Ollama hazır değilse)
    error: str | None = None


@dataclass
class CacheEntry:
    """Bellekte tutulan, kullanıma hazır veri: snapshot + arama indeksleri."""

    snapshot: Snapshot
    embeddings: EmbeddingStats = field(default_factory=EmbeddingStats)
    retriever: Retriever | None = None
    built_at: float = field(default_factory=time.time)


class CacheManager:
    def __init__(
        self,
        api: ApiClient,
        ollama: OllamaClient | None = None,
        poll_seconds: float | None = None,
        retry_seconds: float | None = None,
    ):
        self._api = api
        self._ollama = ollama
        self._poll_seconds = poll_seconds if poll_seconds is not None else settings.version_poll_seconds
        self._retry_seconds = retry_seconds if retry_seconds is not None else settings.startup_retry_seconds
        self._entry: CacheEntry | None = None
        self._lock = asyncio.Lock()          # aynı anda iki yenileme çalışmasın
        self._tasks: list[asyncio.Task] = []
        self.state = CacheState()

    # ------------------------------------------------------------------
    # Dışarıya açık kullanım
    # ------------------------------------------------------------------
    @property
    def is_loaded(self) -> bool:
        return self._entry is not None

    @property
    def current(self) -> CacheEntry:
        """Güncel önbellek. Henüz yüklenmediyse hata fırlatır (çağıran taraf 503 dönmeli)."""
        if self._entry is None:
            raise CacheNotReadyError("Önbellek henüz yüklenmedi.")
        return self._entry

    async def start(self) -> None:
        """Uygulama açılırken çağrılır: ilk yüklemeyi ve periyodik sürüm kontrolünü arka planda başlatır."""
        self._tasks.append(asyncio.create_task(self._initial_load_loop(), name="cache-initial-load"))
        if self._poll_seconds > 0:
            self._tasks.append(asyncio.create_task(self._poll_loop(), name="cache-version-poll"))

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()

    async def reload(self, reason: str = "manual") -> bool:
        """Snapshot'ı API'den yeniden alır ve önbelleği değiştirir. Başarılıysa True."""
        async with self._lock:
            started = time.perf_counter()
            try:
                snapshot = await self._api.get_snapshot()
                entry = await self._build(snapshot)
            except Exception as ex:  # noqa: BLE001 — her hatayı logla, eski önbellek kullanılmaya devam etsin
                self.state.last_error = f"{type(ex).__name__}: {ex}"
                log.warning("Önbellek yüklenemedi (%s): %s", reason, self.state.last_error)
                return False

            self._entry = entry  # atomik değişim: bu satırdan itibaren yeni veri kullanılır
            self.state.loaded = True
            self.state.config_version = snapshot.config_version
            self.state.loaded_at = time.time()
            self.state.load_count += 1
            self.state.last_error = None
            self.state.last_duration_ms = int((time.perf_counter() - started) * 1000)
            e = entry.embeddings
            log.info(
                "Önbellek yüklendi (%s): sürüm=%s, chunk=%d, sss=%d, embedding: %d hesaplandı, %d eksik, %d ms",
                reason, snapshot.config_version, len(snapshot.chunks), len(snapshot.faqs),
                e.computed, e.missing_after, self.state.last_duration_ms,
            )
            return True

    def schedule_reload(self, reason: str) -> None:
        """Yenilemeyi beklemeden arka planda başlatır (POST /cache/reload hemen 202 dönebilsin diye)."""
        self._tasks.append(asyncio.create_task(self.reload(reason), name=f"cache-reload-{reason}"))
        self._tasks = [t for t in self._tasks if not t.done()]

    # ------------------------------------------------------------------
    # İç işler
    # ------------------------------------------------------------------
    async def _build(self, snapshot: Snapshot) -> CacheEntry:
        """Snapshot'tan kullanıma hazır önbellek üretir: eksik embedding'leri tamamlar, arama indekslerini kurar."""
        stats = await self._fill_missing_embeddings(snapshot)
        items, vectors = build_items(snapshot)
        if stats.dimension:
            # Hâlâ farklı boyutta kalan vektör varsa (Ollama hata verdiyse) indekse alma: matris tek boyutlu olmalı
            vectors = [v if v and len(v) == stats.dimension else None for v in vectors]
        return CacheEntry(snapshot=snapshot, embeddings=stats, retriever=Retriever(items, vectors))

    async def _fill_missing_embeddings(self, snapshot: Snapshot) -> EmbeddingStats:
        """Embedding'i olmayan chunk ve SSS'lerin vektörlerini hesaplar ve API'ye geri yazar.

        Bir vektör "eksik" sayılır, eğer:
          - hiç yoksa (null), veya
          - boyutu diğerlerinden farklıysa (ör. embedding modeli değişmiş ve eski vektörler kalmış).
        Hata olursa önbellek yine kurulur: eksik vektörlü kayıtlar vektör aramasına girmez ama BM25 ile bulunabilir.
        """
        model = snapshot.settings.embed_model
        items = [("chunk", c) for c in snapshot.chunks] + [("faq", f) for f in snapshot.faqs]
        stats = EmbeddingStats(model=model, total=len(items))

        dims = Counter(len(o.embedding) for _, o in items if o.embedding)
        expected_dim = dims.most_common(1)[0][0] if dims else None
        missing = [(kind, o) for kind, o in items
                   if not o.embedding or (expected_dim and len(o.embedding) != expected_dim)]
        stats.missing_before = stats.missing_after = len(missing)
        stats.dimension = expected_dim
        if not missing:
            return stats

        if self._ollama is None:
            stats.error = "Ollama istemcisi yapılandırılmamış"
            return stats

        texts = [o.embed_text or _fallback_text(kind, o) for kind, o in missing]
        try:
            vectors = await self._ollama.embed(texts, model)
        except OllamaError as ex:
            stats.error = str(ex)
            log.warning("%d kaydın embedding'i hesaplanamadı: %s", len(missing), ex)
            return stats

        for (_, obj), vec in zip(missing, vectors):
            obj.embedding = vec
        stats.computed = len(vectors)
        stats.missing_after = 0
        stats.dimension = len(vectors[0]) if vectors else expected_dim

        # Bir sonraki açılışta tekrar hesaplanmasın diye API'ye geri yaz (hata olursa sadece logla)
        try:
            stats.saved_to_api = await self._api.post_embeddings(
                chunks=[{"id": o.id, "embedding": o.embedding} for kind, o in missing if kind == "chunk"],
                faqs=[{"id": o.id, "embedding": o.embedding} for kind, o in missing if kind == "faq"],
            )
        except Exception as ex:  # noqa: BLE001
            log.warning("Embedding'ler API'ye geri yazılamadı: %s", ex)
        return stats

    async def _initial_load_loop(self) -> None:
        """API ayağa kalkana kadar birkaç saniye arayla dener (docker compose'da servisler aynı anda açılır)."""
        while not self.is_loaded:
            if await self.reload("startup"):
                return
            await asyncio.sleep(self._retry_seconds)

    async def _poll_loop(self) -> None:
        """Belirli aralıklarla API'deki sürümü kontrol eder; farklıysa yeniden yükler."""
        while True:
            await asyncio.sleep(self._poll_seconds)
            if not self.is_loaded:
                continue  # ilk yükleme döngüsü zaten deniyor
            try:
                version = await self._api.get_version()
            except Exception as ex:  # noqa: BLE001
                log.debug("Sürüm kontrolü başarısız: %s", ex)
                continue
            if version != self.state.config_version:
                await self.reload(f"poll:{self.state.config_version}->{version}")
            elif self.current.embeddings.missing_after > 0:
                # Sürüm aynı ama eksik embedding var (ör. Ollama açılışta hazır değildi): tekrar dene
                await self.reload("retry-missing-embeddings")


class CacheNotReadyError(RuntimeError):
    pass


def _fallback_text(kind: str, obj) -> str:
    """embed_text boş gelirse kullanılacak metin."""
    if kind == "faq":
        return f"Sıkça Sorulan Soru: {obj.question}\nCevap: {obj.answer}"
    return obj.text
