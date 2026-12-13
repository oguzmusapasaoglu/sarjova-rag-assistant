"""Adım 3 testleri — arama (docs/TEST_SENARYOLARI.md: V, B, H, T, D, S).

Gerçek embedding yerine 3 boyutlu, elle seçilmiş vektörler kullanılır; böylece beklenen sıralama
kâğıt üzerinde hesaplanabilir. Gerçek modelle ölçüm: scripts/compare_retrieval.py
"""
import math

import pytest
from fastapi.testclient import TestClient

from app import main
from app.cache import CacheEntry, CacheManager
from app.models import Snapshot
from app.ollama_client import ChatResult, OllamaError
from app.retrieval import BM25Index, FAQ_DOC_TITLE, Retriever, SearchItem, VectorIndex, build_items, rrf


def item(key: str, text: str, kind: str = "chunk") -> SearchItem:
    return SearchItem(key=key, kind=kind, doc_title="Doküman", section=key, source_file="x.pdf",
                      page=1, text=text, search_text=text)


# ---------------------------------------------------------------------------
# Vektör indeksi
# ---------------------------------------------------------------------------
def test_V1_embeddingi_olmayan_kayit_vektor_aramasina_girmez():
    index = VectorIndex([[1, 0, 0], None, [0, 1, 0]])
    assert index.size == 2
    assert [i for i, _ in index.search([1, 0, 0], 10)] == [0, 2]


def test_V2_sonuclar_kosinuse_gore_buyukten_kucuge():
    index = VectorIndex([[0, 1, 0], [1, 0, 0], [1, 1, 0]])
    results = index.search([1, 0, 0], 10)
    assert [i for i, _ in results] == [1, 2, 0]
    assert [round(s, 3) for _, s in results] == [1.0, round(1 / math.sqrt(2), 3), 0.0]


def test_V3_normalize_edilmemis_vektorler_dogru_kosinus_verir():
    index = VectorIndex([[10, 0, 0], [0, 0.5, 0]])
    (i, score), = index.search([3, 0, 0], 1)
    assert i == 0 and score == pytest.approx(1.0)


def test_V4_boyut_uyusmazligi_hata_verir():
    index = VectorIndex([[1, 0, 0]])
    with pytest.raises(ValueError, match="boyutlu"):
        index.search([1, 0], 1)


def test_V5_sifir_soru_vektoru_bos_sonuc():
    assert VectorIndex([[1, 0, 0]]).search([0, 0, 0], 5) == []


def test_V6_bos_indeks_bos_sonuc():
    index = VectorIndex([None, None])
    assert index.size == 0 and index.dimension is None
    assert index.search([1, 0, 0], 5) == []


# ---------------------------------------------------------------------------
# BM25
# ---------------------------------------------------------------------------
def test_B1_nadir_kelime_one_gecer():
    # Her doküman sorudaki kelimelerden yalnızca BİRİNİ içeriyor; fark sadece IDF'den gelsin diye.
    # "şarj" çok dokümanda geçiyor (IDF düşük), "E03" tek dokümanda (IDF yüksek).
    # IDF olmasaydı "şarj"ı 5 kez içeren ilk doküman kazanırdı; IDF sayesinde E03 dokümanı kazanır.
    docs = ["şarj şarj şarj şarj şarj", "E03 hata", "şarj kablo", "şarj istasyon"]
    results = BM25Index(docs).search("E03 şarj", 4)
    assert results[0][0] == 1


def test_B2_turkce_ekler_kirpilarak_eslesir():
    results = BM25Index(["Fatura e-posta ile gönderilir", "Kablo takılır"]).search("faturamı nereden görürüm", 5)
    assert [i for i, _ in results] == [0]


def test_B3_buyuk_harf_turkce_i_donusumu():
    results = BM25Index(["Abonelik iptal edilir", "Kart siparişi"]).search("İPTAL", 5)
    assert [i for i, _ in results] == [0]


def test_B4_sadece_etkisiz_kelimelerden_olusan_soru_sonuc_vermez():
    assert BM25Index(["ne nasıl mi bu", "şarj"]).search("ne nasıl mi", 5) == []


def test_B5_eslesmeyen_chunk_sonucta_yer_almaz():
    results = BM25Index(["rezervasyon ücreti", "kablo hasarı", "rezervasyon iptali"]).search("rezervasyon", 5)
    assert sorted(i for i, _ in results) == [0, 2]


def test_B6_hata_kodlari_kirpilmaz_e03_e04_karismaz():
    results = BM25Index(["E04 aşırı sıcaklık", "E03 yalıtım hatası"]).search("E03", 5)
    assert [i for i, _ in results] == [1]


# ---------------------------------------------------------------------------
# Hibrit (RRF)
# ---------------------------------------------------------------------------
def test_H1_rrf_formulu():
    fused = rrf([[10, 20], [20, 30]])
    assert fused[20] == pytest.approx(1 / 62 + 1 / 61)    # iki listede de var
    assert fused[10] == pytest.approx(1 / 61)
    assert fused[30] == pytest.approx(1 / 62)
    assert max(fused, key=fused.get) == 20


def e03_retriever() -> Retriever:
    """Vektörde 'Şarj başlamıyorsa' birinci, BM25'te 'E03' birinci olacak şekilde kurulmuş örnek."""
    items = [
        item("E03", "E03 yalıtım hatası istasyonu kullanmayın"),
        item("BASLAMIYOR", "Şarj başlamıyorsa kabloyu kontrol edin"),
        item("TARIFE", "DC birim fiyat 11,50 TL"),
    ]
    vectors = [[0.9, 0.1, 0], [1, 0, 0], [0, 0, 1]]
    return Retriever(items, vectors)


def test_H2_sadece_bir_listede_bulunan_sonuc_da_yer_alir():
    hits = e03_retriever().search_with_vector("E03", [1, 0, 0], mode="hybrid", top_k=5).hits
    keys = [h.item.key for h in hits]
    assert "BASLAMIYOR" in keys                      # BM25'te yok, sadece vektörde var


def test_H3_vektorde_ikinci_bm25te_birinci_olan_hibritte_birinci():
    r = e03_retriever()
    assert r.search_with_vector("E03", [1, 0, 0], mode="vector").hits[0].item.key == "BASLAMIYOR"
    assert r.search_with_vector("E03", [1, 0, 0], mode="bm25").hits[0].item.key == "E03"
    assert r.search_with_vector("E03", [1, 0, 0], mode="hybrid").hits[0].item.key == "E03"


def test_H4_top_k_sonucu_sinirlar():
    assert len(e03_retriever().search_with_vector("E03", [1, 0, 0], mode="vector", top_k=2).hits) == 2


def test_H5_gecersiz_mod_hibrit_olur():
    assert e03_retriever().search_with_vector("E03", [1, 0, 0], mode="saçma").mode == "hybrid"


def test_H6_teshis_alanlari_doldurulur():
    hits = {h.item.key: h for h in e03_retriever().search_with_vector("E03", [1, 0, 0], mode="hybrid", top_k=5).hits}
    assert hits["E03"].vector_rank == 2 and hits["E03"].bm25_rank == 1
    assert hits["E03"].vector_score is not None and hits["E03"].bm25_score is not None
    assert hits["BASLAMIYOR"].bm25_rank is None and hits["BASLAMIYOR"].bm25_score is None


# ---------------------------------------------------------------------------
# Benzerlik eşiği
# ---------------------------------------------------------------------------
def threshold_retriever() -> Retriever:
    return Retriever([item("A", "alfa"), item("B", "beta")], [[1, 0, 0], [0, 1, 0]])


def test_T1_esik_altinda_sonuc_donmez_adaylar_gorunur():
    q = [0.6, 0.0, 0.8]                               # A ile kosinüs 0,6
    r = threshold_retriever().search_with_vector("x", q, mode="hybrid", threshold=0.7)
    assert r.below_threshold and r.hits == []
    assert r.best_vector_score == pytest.approx(0.6)
    assert [h.item.key for h in r.candidates][0] == "A"


def test_T2_esik_sifir_kapali():
    r = threshold_retriever().search_with_vector("x", [0.1, 0, 1], mode="vector", threshold=0.0)
    assert not r.below_threshold and r.hits


def test_T3_bm25_modunda_esik_uygulanmaz():
    r = threshold_retriever().search_with_vector("alfa", None, mode="bm25", threshold=0.99)
    assert not r.below_threshold and [h.item.key for h in r.hits] == ["A"]


def test_T4_esige_tam_esit_skor_gecer():
    r = threshold_retriever().search_with_vector("x", [1, 0, 0], mode="vector", threshold=1.0)
    assert not r.below_threshold and r.hits[0].item.key == "A"


# ---------------------------------------------------------------------------
# Dayanıklılık
# ---------------------------------------------------------------------------
async def test_D1_embedding_hatasinda_bm25_ile_devam_eder():
    async def broken(_):
        raise OllamaError("Ollama'ya ulaşılamadı")
    r = await e03_retriever().search("E03", broken, mode="hybrid")
    assert r.mode == "bm25"
    assert "ulaşılamadı" in r.degraded
    assert r.hits[0].item.key == "E03"


async def test_D2_hic_embedding_yoksa_bm25e_duser():
    calls = []
    async def embed(q):
        calls.append(q)
        return [1, 0, 0]
    r = await Retriever([item("A", "alfa")], [None]).search("alfa", embed, mode="hybrid")
    assert r.mode == "bm25" and r.degraded == "vektör indeksi boş"
    assert calls == []                                # boşa embedding hesaplanmaz


async def test_D3_bm25_modunda_ollama_cagrilmaz():
    calls = []
    async def embed(q):
        calls.append(q)
        return [1, 0, 0]
    r = await e03_retriever().search("E03", embed, mode="bm25")
    assert calls == [] and r.embed_ms is None and r.hits


# ---------------------------------------------------------------------------
# Önbellek ve uç noktalar
# ---------------------------------------------------------------------------
def snapshot_dict(**settings) -> dict:
    return {
        "configVersion": 1,
        "settings": settings,
        "chunks": [
            {"id": "c1", "chunkId": "SJV-KB-07#04", "docTitle": "İstasyon Hata Kodları", "section": "E03",
             "text": "E03 yalıtım hatası", "embedText": "E03 yalıtım hatası", "embedding": [0.9, 0.1, 0]},
            {"id": "c2", "chunkId": "SJV-KB-06#05", "docTitle": "Şarj Başlatma", "section": "Başlamıyorsa",
             "text": "Şarj başlamıyorsa kabloyu kontrol edin", "embedText": "Şarj başlamıyorsa kabloyu kontrol edin",
             "embedding": [1, 0, 0]},
        ],
        "faqs": [{"id": "f1", "chunkId": "SSS#000001", "question": "Kampanya var mı?",
                  "answer": "Şu an aktif kampanya yok.", "embedText": "", "embedding": [0, 0, 1]}],
    }


def test_S1_sss_aramaya_manuel_sss_kaynagiyla_girer():
    items, vectors = build_items(Snapshot.model_validate(snapshot_dict()))
    faq = next(i for i in items if i.kind == "faq")
    assert faq.doc_title == FAQ_DOC_TITLE and faq.section == "Kampanya var mı?"
    assert "Şu an aktif kampanya yok." in faq.text
    hits = Retriever(items, vectors).search_with_vector("kampanya", [0, 0, 1], mode="hybrid").hits
    assert hits[0].item.key == "SSS#000001"


async def test_S2_boyutu_farkli_kalan_vektor_indekse_alinmaz():
    data = snapshot_dict()
    data["chunks"][0]["embedding"] = [0.5] * 768       # eski modelden kalma

    class Api:
        async def get_snapshot(self):
            return Snapshot.model_validate(data)

    class BrokenOllama:
        async def embed(self, texts, model):
            raise OllamaError("kapalı")

    cache = CacheManager(Api(), BrokenOllama(), poll_seconds=0, retry_seconds=0)
    assert await cache.reload("test")
    retriever = cache.current.retriever
    assert retriever.vector_index.size == 2            # 3 kayıttan biri (768'lik) dışarıda
    assert retriever.search_with_vector("E03", None, mode="bm25").hits[0].item.key == "SJV-KB-07#04"


client = TestClient(main.app)


def load(monkeypatch, **settings):
    snap = Snapshot.model_validate(snapshot_dict(**settings))
    snap.prompts.setdefault(snap.settings.active_prompt_version, {"answer": "{{context}}\n{{question}}"})
    items, vectors = build_items(snap)
    monkeypatch.setattr(main.cache, "_entry", CacheEntry(snapshot=snap, retriever=Retriever(items, vectors)))
    monkeypatch.setattr(main.cache.state, "loaded", True)

    async def fake_embed(text):
        return [1, 0, 0]
    monkeypatch.setattr(main, "embed_query", fake_embed)

    async def fake_chat(messages, model, temperature=0.1, json_format=False, num_ctx=None):
        return ChatResult(content="Cevap [K1].")         # Adım 5'ten beri /chat modeli çağırıyor
    monkeypatch.setattr(main.ollama, "chat", fake_chat)


def test_S3_search_ayarlari_kullanir_istek_ezer(monkeypatch):
    load(monkeypatch, retrievalMode="bm25", topK=1)
    body = client.post("/search", json={"query": "E03"}).json()
    assert body["mode"] == "bm25" and len(body["hits"]) == 1

    body = client.post("/search", json={"query": "E03", "mode": "vector", "top_k": 3}).json()
    assert body["mode"] == "vector" and len(body["hits"]) == 3


def test_S4_chat_sonuc_yoksa_no_info_doner(monkeypatch):
    load(monkeypatch, similarityThreshold=0.99)        # en iyi kosinüs 1,0 değil → eşik altı
    async def far_embed(text):
        return [0.5, 0.5, 0.7]
    monkeypatch.setattr(main, "embed_query", far_embed)
    body = client.post("/chat", json={"conversation_id": "c", "message": "hava nasıl"}).json()
    assert body["answer_type"] == "no_info"
    assert body["answer"] == main.REFUSAL_NO_INFO
    assert body["retrieved"] == []


def test_S5_chat_sonuc_varsa_retrieved_skorlarla_dolu(monkeypatch):
    load(monkeypatch, retrievalMode="hybrid", topK=2)
    body = client.post("/chat", json={"conversation_id": "c", "message": "E03 hatası"}).json()
    assert body["answer_type"] == "answered"
    assert [r["chunk_id"] for r in body["retrieved"]][0] == "SJV-KB-07#04"
    assert all(r["score"] > 0 for r in body["retrieved"])


def test_S6_search_onbellek_yokken_503(monkeypatch):
    monkeypatch.setattr(main.cache, "_entry", None)
    assert client.post("/search", json={"query": "x"}).status_code == 503
