""".NET API'nin /internal uç noktalarına bağlanan istemci (sözleşme bölüm 3).

YZ servisi MongoDB'ye bağlanmaz; ihtiyaç duyduğu her şeyi bu istemciyle API'den alır.
"""
from __future__ import annotations

import httpx

from .config import settings
from .models import Snapshot


class ApiClient:
    def __init__(self, base_url: str | None = None, timeout: float | None = None):
        # httpx.AsyncClient ≈ .NET'teki HttpClient. Bağlantıları yeniden kullanır, bu yüzden tek örnek tutulur.
        self._http = httpx.AsyncClient(
            base_url=base_url or settings.api_base_url,
            timeout=timeout or settings.api_timeout,
        )

    async def get_version(self) -> int:
        """GET /internal/version → güncel yapılandırma sürümü."""
        r = await self._http.get("/internal/version")
        r.raise_for_status()
        return int(r.json()["configVersion"])

    async def get_snapshot(self) -> Snapshot:
        """GET /internal/snapshot → önbelleğe alınacak her şey (ayarlar, promptlar, chunk'lar...)."""
        r = await self._http.get("/internal/snapshot")
        r.raise_for_status()
        # Pydantic, gelen JSON'u Snapshot modeline çevirir ve doğrular (.NET'teki model binding gibi)
        return Snapshot.model_validate(r.json())

    async def post_embeddings(self, chunks: list[dict], faqs: list[dict]) -> int:
        """POST /internal/embeddings → eksik embedding'leri API'ye geri yazar. Güncellenen kayıt sayısını döner."""
        r = await self._http.post("/internal/embeddings", json={"chunks": chunks, "faqs": faqs})
        r.raise_for_status()
        return int(r.json().get("updated", 0))

    async def close(self) -> None:
        await self._http.aclose()
