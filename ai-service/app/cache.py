"""Önbellek yöneticisi (sözleşme bölüm 4).

YZ servisi her soruda API'ye gitmez: açılışta tüm veriyi (snapshot) bir kez alır ve bellekte tutar.
Veri ne zaman yenilenir?
  1. API "yenile" dediğinde (POST /cache/reload) — backoffice'te bir şey değişince anında.
  2. Arka planda her 60 sn'de bir sürüm kontrolü — 1. adımdaki bildirim kaçarsa yedek.

Kesintisiz geçiş: Yeni snapshot tamamen hazırlanana kadar eskisi kullanılmaya devam eder, hazır olunca
tek satırda değiştirilir (atomik). Böylece yenileme sırasında gelen sorular yarım veri görmez.

Not: Embedding tamamlama (Adım 2) ve arama indeksleri (Adım 3) da buradaki "hazırla" aşamasına eklenecek.
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field

from .api_client import ApiClient
from .config import settings
from .models import Snapshot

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
class CacheEntry:
    """Bellekte tutulan, kullanıma hazır veri. İleriki adımlarda arama indeksleri de buraya eklenecek."""

    snapshot: Snapshot
    built_at: float = field(default_factory=time.time)


class CacheManager:
    def __init__(self, api: ApiClient, poll_seconds: int | None = None, retry_seconds: int | None = None):
        self._api = api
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
            log.info(
                "Önbellek yüklendi (%s): sürüm=%s, chunk=%d, sss=%d, %d ms",
                reason, snapshot.config_version, len(snapshot.chunks), len(snapshot.faqs),
                self.state.last_duration_ms,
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
        """Snapshot'tan kullanıma hazır önbellek üretir.
        Adım 2: eksik embedding'leri tamamlama, Adım 3: vektör matrisi ve BM25 indeksi buraya eklenecek."""
        return CacheEntry(snapshot=snapshot)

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


class CacheNotReadyError(RuntimeError):
    pass
