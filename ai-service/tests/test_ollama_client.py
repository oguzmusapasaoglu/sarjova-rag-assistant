"""Adım 2 testleri — Ollama istemcisi (docs/TEST_SENARYOLARI.md: O-1 … O-10).

Gerçek Ollama yerine httpx.MockTransport kullanılır: her isteği bir Python fonksiyonu cevaplar.
"""
import json
import math

import httpx
import pytest

from app.ollama_client import OllamaClient, OllamaError


def fake_ollama(dim: int = 4, *, status: int = 200, drop_one: bool = False, fail_on_call: int | None = None,
                scale: float = 2.0, calls: list | None = None):
    """Sahte Ollama: her metin için, metnin uzunluğundan türetilmiş ve normalize EDİLMEMİŞ bir vektör döner.
    Böylece hem sıranın korunduğunu hem de normalize edildiğini kontrol edebiliriz."""
    call_no = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_no
        call_no += 1
        body = json.loads(request.content)
        if calls is not None:
            calls.append(body["input"])
        if fail_on_call == call_no:
            return httpx.Response(500, text="iç hata")
        if status != 200:
            return httpx.Response(status, text="hata")
        vectors = [[float(len(t))] + [scale] * (dim - 1) for t in body["input"]]
        if drop_one:
            vectors = vectors[:-1]
        return httpx.Response(200, json={"embeddings": vectors})

    return httpx.MockTransport(handler)


def assert_vectors(actual: list[list[float]], expected: list[list[float]]):
    """pytest.approx iç içe listeleri desteklemediği için satır satır karşılaştırır."""
    assert len(actual) == len(expected)
    for a, e in zip(actual, expected):
        assert a == pytest.approx(e)


def expected_vector(text: str, dim: int = 4, scale: float = 2.0) -> list[float]:
    v = [float(len(text))] + [scale] * (dim - 1)
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v]


async def test_O1_bos_liste_ollamayi_cagirmaz():
    calls = []
    client = OllamaClient(transport=fake_ollama(calls=calls))
    assert await client.embed([], "bge-m3") == []
    assert calls == []


async def test_O2_sira_korunur():
    texts = ["a", "bbb", "cc"]
    client = OllamaClient(transport=fake_ollama())
    vectors = await client.embed(texts, "bge-m3")
    assert_vectors(vectors, [expected_vector(t) for t in texts])


async def test_O3_40_metin_16lik_gruplarla_3_istekte_gider():
    calls = []
    client = OllamaClient(transport=fake_ollama(calls=calls), batch_size=16)
    texts = ["x" * (i + 1) for i in range(40)]
    vectors = await client.embed(texts, "bge-m3")
    assert [len(c) for c in calls] == [16, 16, 8]
    assert_vectors(vectors, [expected_vector(t) for t in texts])   # gruplar arasında sıra korunur


async def test_O4_vektorler_normalize_edilir():
    client = OllamaClient(transport=fake_ollama(scale=7.0))
    for v in await client.embed(["abc", "defgh"], "bge-m3"):
        assert math.sqrt(sum(x * x for x in v)) == pytest.approx(1.0)


async def test_O5_sifir_vektor_bolme_hatasi_vermez():
    transport = httpx.MockTransport(lambda r: httpx.Response(200, json={"embeddings": [[0.0, 0.0, 0.0]]}))
    client = OllamaClient(transport=transport)
    assert await client.embed(["x"], "bge-m3") == [[0.0, 0.0, 0.0]]


async def test_O6_model_yoksa_pull_onerisi_verir():
    client = OllamaClient(transport=fake_ollama(status=404))
    with pytest.raises(OllamaError, match="ollama pull bge-m3"):
        await client.embed(["x"], "bge-m3")


async def test_O7_ollamaya_ulasilamazsa_adres_belirtilir():
    def handler(request):
        raise httpx.ConnectError("bağlantı reddedildi")
    client = OllamaClient(base_url="http://ollama-test:11434", transport=httpx.MockTransport(handler))
    with pytest.raises(OllamaError, match=r"ulaşılamadı \(http://ollama-test:11434\)"):
        await client.embed(["x"], "bge-m3")


async def test_O8_ollama_500_hata_verir():
    client = OllamaClient(transport=fake_ollama(status=500))
    with pytest.raises(OllamaError, match="500"):
        await client.embed(["x"], "bge-m3")


async def test_O9_eksik_vektor_donerse_sessizce_kaymaz():
    client = OllamaClient(transport=fake_ollama(drop_one=True))
    with pytest.raises(OllamaError, match="3 metin için 2 vektör"):
        await client.embed(["a", "b", "c"], "bge-m3")


async def test_O10_ara_grup_hata_verirse_yarim_sonuc_donmez():
    client = OllamaClient(transport=fake_ollama(fail_on_call=2), batch_size=2)
    with pytest.raises(OllamaError):
        await client.embed(["a", "b", "c", "d", "e"], "bge-m3")
