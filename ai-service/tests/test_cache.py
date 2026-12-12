"""Adım 1 testleri: snapshot modeli ve önbellek yöneticisi.

Gerçek API yerine sahte bir istemci (FakeApi) kullanılır; .NET'teki mock/fake mantığı.
Çalıştırma (ai-service klasöründe):  python -m pytest -q
"""
import asyncio

import pytest

from app.cache import CacheManager, CacheNotReadyError
from app.models import Snapshot


def make_snapshot(version: int, chunks: int = 2) -> dict:
    """API'nin döndüğü JSON'un küçük bir örneği (camelCase)."""
    return {
        "configVersion": version,
        "settings": {"activePromptVersion": "v2", "chatModel": "qwen2.5:7b", "topK": 3, "retrievalMode": "bm25"},
        "prompts": {"v2": {"system": "sistem", "answer": "cevap"},
                    "v3": {"fewshot": '[{"_aciklama": "x", "question": "q", "answer": "a"}]'}},
        "bannedWords": ["aptal"],
        "chunks": [
            {"id": f"id{i}", "chunkId": f"SJV-KB-01#{i:02d}", "docTitle": "Doküman", "section": "Bölüm",
             "sourceFile": "01.pdf", "page": 1, "text": "metin", "embedText": "metin", "embedding": None}
            for i in range(chunks)
        ],
        "faqs": [],
    }


class FakeApi:
    """İstediğimiz anda hata verdirebildiğimiz ve sürümünü değiştirebildiğimiz sahte API."""

    def __init__(self, version: int = 1, fail_times: int = 0):
        self.version = version
        self.fail_times = fail_times
        self.snapshot_calls = 0

    async def get_snapshot(self) -> Snapshot:
        self.snapshot_calls += 1
        if self.fail_times > 0:
            self.fail_times -= 1
            raise ConnectionError("API kapalı")
        return Snapshot.model_validate(make_snapshot(self.version))

    async def get_version(self) -> int:
        return self.version


# ---------------------------------------------------------------------------
# Model
# ---------------------------------------------------------------------------
def test_snapshot_camelcase_alanlari_snake_case_ile_okunur():
    s = Snapshot.model_validate(make_snapshot(7))
    assert s.config_version == 7
    assert s.settings.active_prompt_version == "v2"
    assert s.settings.top_k == 3
    assert s.settings.temperature == 0.1          # gelmeyen alan varsayılan değeri alır
    assert s.chunks[1].chunk_id == "SJV-KB-01#01"
    assert s.prompt("v2", "system") == "sistem"
    assert s.prompt("v9", "system") is None


def test_fewshot_json_metinden_listeye_cevrilir():
    s = Snapshot.model_validate(make_snapshot(1))
    assert s.fewshot("v3") == [{"_aciklama": "x", "question": "q", "answer": "a"}]
    assert s.fewshot("v2") == []                  # şablon yok → boş liste


def test_bozuk_fewshot_hata_vermez_bos_liste_doner():
    data = make_snapshot(1)
    data["prompts"]["v3"]["fewshot"] = "[bozuk"
    assert Snapshot.model_validate(data).fewshot("v3") == []


# ---------------------------------------------------------------------------
# Önbellek
# ---------------------------------------------------------------------------
async def test_yuklenmeden_once_current_hata_verir():
    cache = CacheManager(FakeApi(), poll_seconds=0, retry_seconds=0)
    assert not cache.is_loaded
    with pytest.raises(CacheNotReadyError):
        _ = cache.current


async def test_api_hazir_olana_kadar_tekrar_dener():
    api = FakeApi(version=3, fail_times=2)        # ilk iki deneme başarısız
    cache = CacheManager(api, poll_seconds=0, retry_seconds=0)
    await cache.start()
    for _ in range(50):
        if cache.is_loaded:
            break
        await asyncio.sleep(0.01)
    await cache.stop()
    assert cache.is_loaded
    assert api.snapshot_calls == 3
    assert cache.state.config_version == 3


async def test_yenileme_basarisiz_olursa_eski_onbellek_kullanilmaya_devam_eder():
    api = FakeApi(version=1)
    cache = CacheManager(api, poll_seconds=0, retry_seconds=0)
    assert await cache.reload("test")
    old = cache.current

    api.version, api.fail_times = 2, 1             # bir sonraki yükleme hata verecek
    assert not await cache.reload("test")
    assert cache.current is old                    # eski veri yerinde
    assert cache.state.config_version == 1
    assert "API kapalı" in cache.state.last_error


async def test_surum_degisince_periyodik_kontrol_yeniden_yukler():
    api = FakeApi(version=1)
    cache = CacheManager(api, poll_seconds=0.02, retry_seconds=0)
    await cache.start()
    await asyncio.sleep(0.05)
    assert cache.state.config_version == 1

    api.version = 5                                # backoffice'te bir şey değişti
    for _ in range(50):
        if cache.state.config_version == 5:
            break
        await asyncio.sleep(0.01)
    await cache.stop()
    assert cache.state.config_version == 5
    assert cache.state.load_count >= 2
