"""Adım 2 testleri — önbellekte eksik embedding tamamlama (docs/TEST_SENARYOLARI.md: E-1 … E-11)."""
import asyncio

from app.cache import CacheManager
from app.models import Snapshot
from app.ollama_client import OllamaError

DIM = 3


def chunk(i: int, embedding=None, embed_text: str | None = None, text: str = "metin") -> dict:
    return {"id": f"c{i}", "chunkId": f"SJV-KB-01#{i:02d}", "text": text,
            "embedText": f"embed {i}" if embed_text is None else embed_text, "embedding": embedding}


def faq(i: int, embedding=None, embed_text: str = "") -> dict:
    return {"id": f"f{i}", "chunkId": f"SSS#{i}", "question": f"soru {i}", "answer": f"cevap {i}",
            "embedText": embed_text, "embedding": embedding}


def snapshot(chunks: list[dict], faqs: list[dict] | None = None, version: int = 1, embed_model: str = "bge-m3") -> dict:
    return {"configVersion": version, "settings": {"embedModel": embed_model}, "chunks": chunks, "faqs": faqs or []}


class FakeApi:
    def __init__(self, data: dict, fail_post: bool = False):
        self.data = data
        self.fail_post = fail_post
        self.posted: list[dict] = []

    async def get_snapshot(self):
        return Snapshot.model_validate(self.data)

    async def get_version(self):
        return self.data["configVersion"]

    async def post_embeddings(self, chunks, faqs):
        if self.fail_post:
            raise ConnectionError("API kapalı")
        self.posted.append({"chunks": chunks, "faqs": faqs})
        return len(chunks) + len(faqs)


class FakeOllama:
    """Her metin için sabit, ayırt edilebilir bir vektör döner: [len(metin), 0, 0]."""

    def __init__(self, fail: bool = False):
        self.fail = fail
        self.calls: list[tuple[list[str], str]] = []

    async def embed(self, texts, model):
        self.calls.append((list(texts), model))
        if self.fail:
            raise OllamaError("Ollama'ya ulaşılamadı")
        return [[float(len(t)), 0.0, 0.0] for t in texts]


def manager(api, ollama, poll=0.0):
    return CacheManager(api, ollama, poll_seconds=poll, retry_seconds=0)


V = [0.1, 0.2, 0.3]  # mevcut (doğru boyutlu) bir vektör


async def test_E1_hepsi_varsa_ollama_ve_api_cagrilmaz():
    api, ollama = FakeApi(snapshot([chunk(1, V), chunk(2, V)], [faq(1, V)])), FakeOllama()
    cache = manager(api, ollama)
    assert await cache.reload("test")
    assert ollama.calls == [] and api.posted == []
    assert cache.current.embeddings.missing_after == 0
    assert cache.current.embeddings.dimension == DIM


async def test_E2_sadece_eksikler_hesaplanir_mevcutlar_degismez():
    api, ollama = FakeApi(snapshot([chunk(1, V), chunk(2), chunk(3, V)])), FakeOllama()
    cache = manager(api, ollama)
    await cache.reload("test")
    assert ollama.calls == [(["embed 2"], "bge-m3")]
    chunks = cache.current.snapshot.chunks
    assert chunks[0].embedding == V and chunks[2].embedding == V
    assert chunks[1].embedding == [7.0, 0.0, 0.0]
    assert api.posted == [{"chunks": [{"id": "c2", "embedding": [7.0, 0.0, 0.0]}], "faqs": []}]


async def test_E3_farkli_boyutlu_vektor_yeniden_hesaplanir():
    eski_model = [0.5] * 768
    api, ollama = FakeApi(snapshot([chunk(1, V), chunk(2, V), chunk(3, eski_model)])), FakeOllama()
    cache = manager(api, ollama)
    await cache.reload("test")
    assert ollama.calls == [(["embed 3"], "bge-m3")]
    assert len(cache.current.snapshot.chunks[2].embedding) == DIM


async def test_E4_sss_api_ye_faqs_listesinde_gider():
    api, ollama = FakeApi(snapshot([chunk(1, V)], [faq(1, embed_text="SSS metni")])), FakeOllama()
    await manager(api, ollama).reload("test")
    assert api.posted[0]["chunks"] == []
    assert [x["id"] for x in api.posted[0]["faqs"]] == ["f1"]


async def test_E5_embed_text_bossa_yedek_metin_kullanilir():
    api = FakeApi(snapshot([chunk(1, embed_text="", text="chunk düz metni")], [faq(7)]))
    ollama = FakeOllama()
    await manager(api, ollama).reload("test")
    texts = ollama.calls[0][0]
    assert texts == ["chunk düz metni", "Sıkça Sorulan Soru: soru 7\nCevap: cevap 7"]


async def test_E6_ollama_hatasinda_onbellek_yine_kurulur():
    api, ollama = FakeApi(snapshot([chunk(1, V), chunk(2)])), FakeOllama(fail=True)
    cache = manager(api, ollama)
    assert await cache.reload("test")
    e = cache.current.embeddings
    assert e.missing_after == 1 and e.computed == 0
    assert "ulaşılamadı" in e.error
    assert api.posted == []


async def test_E7_api_ye_yazma_hatasinda_vektorler_bellekte_kullanilir():
    api, ollama = FakeApi(snapshot([chunk(1)]), fail_post=True), FakeOllama()
    cache = manager(api, ollama)
    assert await cache.reload("test")
    assert cache.current.snapshot.chunks[0].embedding == [7.0, 0.0, 0.0]
    assert cache.current.embeddings.missing_after == 0
    assert cache.current.embeddings.saved_to_api == 0


async def test_E8_surum_ayni_ama_eksik_varsa_periyodik_kontrol_yeniden_dener():
    api, ollama = FakeApi(snapshot([chunk(1)])), FakeOllama(fail=True)
    cache = manager(api, ollama, poll=0.02)
    await cache.start()
    await asyncio.sleep(0.05)
    assert cache.current.embeddings.missing_after == 1

    ollama.fail = False                      # Ollama açıldı (ör. model indi)
    for _ in range(50):
        if cache.current.embeddings.missing_after == 0:
            break
        await asyncio.sleep(0.01)
    await cache.stop()
    assert cache.current.embeddings.missing_after == 0
    assert cache.state.config_version == 1   # sürüm değişmeden tamamlandı


async def test_E9_surum_ayni_ve_eksik_yoksa_yeniden_yuklemez():
    api, ollama = FakeApi(snapshot([chunk(1, V)])), FakeOllama()
    cache = manager(api, ollama, poll=0.01)
    await cache.start()
    await asyncio.sleep(0.1)
    await cache.stop()
    assert cache.state.load_count == 1


async def test_E10_model_backoffice_ayarindan_alinir(monkeypatch):
    monkeypatch.setenv("EMBED_MODEL", "ortam-modeli")
    api, ollama = FakeApi(snapshot([chunk(1)], embed_model="panel-modeli")), FakeOllama()
    await manager(api, ollama).reload("test")
    assert ollama.calls[0][1] == "panel-modeli"


async def test_E11_bos_bilgi_tabaninda_hata_olmaz():
    api, ollama = FakeApi(snapshot([])), FakeOllama()
    cache = manager(api, ollama)
    assert await cache.reload("test")
    assert cache.current.embeddings.dimension is None
    assert cache.current.embeddings.total == 0
    assert ollama.calls == []
