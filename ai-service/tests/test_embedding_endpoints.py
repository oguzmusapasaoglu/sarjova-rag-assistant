"""Adım 2 testleri — uç noktalar (docs/TEST_SENARYOLARI.md: U-1 … U-6).

/ingest gerçek bir bilgi tabanı PDF'iyle çağrılır; Ollama sahte bir nesneyle değiştirilir.
"""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main
from app.cache import CacheEntry, EmbeddingStats
from app.models import Snapshot
from app.ollama_client import OllamaError

PDF = Path(__file__).resolve().parent.parent / "knowledge_base" / "02_tarifeler.pdf"
client = TestClient(main.app)


class FakeOllama:
    def __init__(self, fail: bool = False):
        self.fail = fail
        self.models: list[str] = []

    async def embed(self, texts, model):
        self.models.append(model)
        if self.fail:
            raise OllamaError("Ollama'ya ulaşılamadı")
        return [[float(i), 1.0] for i, _ in enumerate(texts)]


@pytest.fixture
def ollama(monkeypatch):
    fake = FakeOllama()
    monkeypatch.setattr(main, "ollama", fake)
    monkeypatch.setattr(main.cache, "_entry", None)
    return fake


def load_cache(monkeypatch, embed_model="panel-modeli", stats=None):
    snap = Snapshot.model_validate({"configVersion": 3, "settings": {"embedModel": embed_model}})
    monkeypatch.setattr(main.cache, "_entry", CacheEntry(snapshot=snap, embeddings=stats or EmbeddingStats()))
    monkeypatch.setattr(main.cache.state, "loaded", True)


def ingest():
    with PDF.open("rb") as f:
        return client.post("/ingest", files={"file": ("02_tarifeler.pdf", f, "application/pdf")},
                           data={"document_id": "doc1"})


def test_U1_ingest_her_chunka_embedding_ekler(ollama):
    r = ingest()
    assert r.status_code == 200
    body = r.json()
    assert body["doc_id"] == "SJV-KB-02" and len(body["chunks"]) == 5
    assert all(c["embedding"] is not None for c in body["chunks"])
    assert body["embedding_error"] is None


def test_U2_ingest_ollama_kapaliysa_chunklar_embeddingsiz_doner(ollama):
    ollama.fail = True
    r = ingest()
    assert r.status_code == 200
    body = r.json()
    assert len(body["chunks"]) == 5
    assert all(c["embedding"] is None for c in body["chunks"])
    assert "ulaşılamadı" in body["embedding_error"]


def test_U3_ingest_model_secimi(ollama, monkeypatch):
    ingest()                                   # önbellek yok → ortam değişkenindeki varsayılan
    load_cache(monkeypatch, embed_model="panel-modeli")
    ingest()                                   # önbellek var → backoffice ayarı
    assert ollama.models == [main.settings.embed_model, "panel-modeli"]


def test_U4_embed_sirayi_korur(ollama):
    r = client.post("/embed", json={"texts": ["a", "b", "c"]})
    assert r.status_code == 200
    assert [v[0] for v in r.json()["embeddings"]] == [0.0, 1.0, 2.0]


def test_U5_embed_ollama_hatasinda_null_ve_error_doner(ollama):
    ollama.fail = True
    r = client.post("/embed", json={"texts": ["a", "b"]})
    assert r.status_code == 200
    assert r.json()["embeddings"] == [None, None]
    assert "ulaşılamadı" in r.json()["error"]


def test_U6_health_embedding_ozeti(ollama, monkeypatch):
    stats = EmbeddingStats(model="bge-m3", dimension=1024, total=55, computed=0, missing_after=2, error="hata")
    load_cache(monkeypatch, stats=stats)
    e = client.get("/health").json()["embeddings"]
    assert e == {"model": "bge-m3", "dimension": 1024, "total": 55, "computed_last_load": 0, "missing": 2, "error": "hata"}
