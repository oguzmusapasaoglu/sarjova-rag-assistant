"""Gemini istemcisi ve sağlayıcı seçimi (backoffice ayarı). Gerçek Gemini'ye istek atılmaz: sahte SDK istemcisi."""
from types import SimpleNamespace

import pytest
from google.genai import errors

from app import llm as llm_module
from app.llm import ChatBackends, GeminiClient, retry_delay_seconds, to_gemini
from app.models import RuntimeSettings
from app.ollama_client import LLMError, OllamaClient


def response(text="Cevap [K1].", thought=None, prompt=900, out=40):
    parts = ([SimpleNamespace(text=thought, thought=True)] if thought else []) + [SimpleNamespace(text=text, thought=None)]
    return SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(parts=parts))],
                           usage_metadata=SimpleNamespace(prompt_token_count=prompt, candidates_token_count=out))


def api_error(code, retry=None):
    details = [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": f"{retry}s"}] if retry else []
    cls = errors.ServerError if code >= 500 else errors.ClientError
    return cls(code, {"error": {"code": code, "message": "hata", "status": "X", "details": details}})


class FakeSdk:
    """client.aio.models.generate_content(model=, contents=, config=) — sırayla verilen sonuçları döner."""

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.calls: list[dict] = []
        self.aio = SimpleNamespace(models=SimpleNamespace(generate_content=self._generate))

    async def _generate(self, model, contents, config):
        self.calls.append({"model": model, "contents": contents, "config": config})
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class Gemini:
    """GeminiClient + ayardaki iki model (gemini-a → gemini-b)."""

    def __init__(self, *outcomes):
        self.sdk = FakeSdk(*outcomes)
        self.waits: list[float] = []

        async def fake_sleep(s):
            self.waits.append(s)
        self.client = GeminiClient(thinking_level="low", client=self.sdk, sleep=fake_sleep)

    async def chat(self, messages=None, **kw):
        kw.setdefault("fallback_model", "gemini-b")
        return await self.client.chat(messages or MSGS, kw.pop("model", "gemini-a"), **kw)


def client(*outcomes):
    g = Gemini(*outcomes)
    return g, g.sdk, g.waits


MSGS = [{"role": "system", "content": "KURALLAR"}, {"role": "user", "content": "örnek soru"},
        {"role": "assistant", "content": "örnek cevap"}, {"role": "user", "content": "gerçek soru"}]


# GM-1 mesaj dönüşümü
def test_GM1_sistem_ayri_alana_asistan_model_rolune():
    system, contents = to_gemini(MSGS)
    assert system == "KURALLAR"
    assert [c["role"] for c in contents] == ["user", "model", "user"]
    assert contents[-1]["parts"] == [{"text": "gerçek soru"}]


def test_GM1b_sistem_yoksa_none_ardisik_ayni_rol_birlesir():
    system, contents = to_gemini([{"role": "user", "content": "a"}, {"role": "user", "content": "b"}])
    assert system is None
    assert contents == [{"role": "user", "parts": [{"text": "a\n\nb"}]}]


# GM-2 istek ayarları
async def test_GM2_sicaklik_json_ve_dusunme_seviyesi():
    c, sdk, _ = client(response('{"intent": "in_scope"}'))
    await c.chat(MSGS, temperature=0.0, json_format=True)
    cfg = sdk.calls[0]["config"]
    assert cfg.temperature == 0.0 and cfg.response_mime_type == "application/json"
    assert cfg.system_instruction == "KURALLAR"
    assert cfg.thinking_config.thinking_level.name == "LOW"
    c2, sdk2, _ = client(response())
    await c2.chat(MSGS)
    assert sdk2.calls[0]["config"].response_mime_type is None


# GM-3 başarılı cevap
async def test_GM3_dusunme_parcalari_atlanir_token_ve_model_doldurulur():
    c, sdk, _ = client(response("  DC 11,50 TL [K1].  ", thought="iç düşünce"))
    r = await c.chat(MSGS)
    assert r.content == "DC 11,50 TL [K1]."
    assert (r.prompt_tokens, r.completion_tokens, r.model) == (900, 40, "gemini-a")
    assert sdk.calls[0]["model"] == "gemini-a"


# GM-4 geçici hata → bir kez tekrar, sonra yedek model
async def test_GM4_503_iki_kez_sonra_yedek_model():
    c, sdk, waits = client(api_error(503), api_error(503), response("yedekten"))
    r = await c.chat(MSGS)
    assert [x["model"] for x in sdk.calls] == ["gemini-a", "gemini-a", "gemini-b"]
    assert r.model == "gemini-b" and r.content == "yedekten"
    assert waits == [1.5]


async def test_GM4b_503_sonra_ayni_modelde_basari():
    c, sdk, _ = client(api_error(503), response("ikinci denemede"))
    r = await c.chat(MSGS)
    assert r.model == "gemini-a" and len(sdk.calls) == 2


# GM-5 429: günlük kota → beklemeden yedek, model 10 dk atlanır
async def test_GM5_uzun_429_beklemeden_yedege_ve_sonraki_cagrida_atlanir():
    c, sdk, waits = client(api_error(429, retry=3600), response("yedek"), response("yine yedek"))
    assert (await c.chat(MSGS)).model == "gemini-b"
    assert waits == []
    assert (await c.chat(MSGS)).model == "gemini-b"
    assert [x["model"] for x in sdk.calls] == ["gemini-a", "gemini-b", "gemini-b"]
    assert "gemini-a" in c.client.cooling()


# GM-6 429: dakikalık sınır → önerilen süre beklenip aynı model
async def test_GM6_kisa_429_bekleyip_ayni_model():
    c, sdk, waits = client(api_error(429, retry=12), response("bekledikten sonra"))
    r = await c.chat(MSGS)
    assert waits == [12.0] and r.model == "gemini-a"


# GM-7 kalıcı hata → yedek denenmez
@pytest.mark.parametrize("code", [400, 401, 403])
async def test_GM7_kalici_hata_dogrudan_LLMError(code):
    c, sdk, _ = client(api_error(code))
    with pytest.raises(LLMError, match=f"{code}"):
        await c.chat(MSGS)
    assert len(sdk.calls) == 1


# GM-8 hepsi başarısız
async def test_GM8_hepsi_basarisizsa_modeller_mesajda():
    c, _, _ = client(api_error(503), api_error(503), api_error(503), api_error(503))
    with pytest.raises(LLMError, match="gemini-a, gemini-b"):
        await c.chat(MSGS)


# GM-9 yedek model boşsa veya ana modelle aynıysa tek model denenir
@pytest.mark.parametrize("fallback", [None, "", "gemini-a"])
async def test_GM9_yedek_yoksa_tek_model(fallback):
    c, sdk, _ = client(api_error(503), api_error(503))
    with pytest.raises(LLMError, match="gemini-a"):
        await c.chat(MSGS, fallback_model=fallback)
    assert {x["model"] for x in sdk.calls} == {"gemini-a"}


# GM-10 anahtar yoksa açık hata
def test_GM10_anahtar_yoksa_hata():
    with pytest.raises(LLMError, match="GEMINI_API_KEY"):
        GeminiClient(api_key="")


@pytest.mark.parametrize("text, seconds", [("'retryDelay': '23s'", 23.0), ("Please retry in 4.5s.", 4.5),
                                           ("başka hata", None)])
def test_GM11_bekleme_suresi_okunur(text, seconds):
    assert retry_delay_seconds(Exception(text)) == seconds


# GM-12 sağlayıcı seçimi backoffice ayarından
def settings_(**kw):
    return RuntimeSettings.model_validate({"chatModel": "qwen2.5:7b", "geminiModel": "gemini-a",
                                           "geminiFallbackModel": "gemini-b", **kw})


def test_GM12_ollama_secimi_embedding_istemcisiyle_ayni_nesne():
    ollama = OllamaClient()
    created = []
    b = ChatBackends(ollama, gemini_factory=lambda: created.append(1))
    client_, model, extra = b.select(settings_(llmProvider="ollama"))
    assert client_ is ollama and model == "qwen2.5:7b" and extra == {}
    assert created == []                     # Ollama modunda Gemini istemcisi (ve anahtar) gerekmez


def test_GM12b_gemini_secimi_modeller_ayardan_istemci_bir_kez_olusur():
    fake = object()
    created = []
    b = ChatBackends(OllamaClient(), gemini_factory=lambda: created.append(1) or fake)
    for _ in range(2):
        client_, model, extra = b.select(settings_(llmProvider="gemini"))
    assert client_ is fake and model == "gemini-a" and extra == {"fallback_model": "gemini-b"}
    assert created == [1]


def test_GM12c_bilinmeyen_saglayici_hata():
    with pytest.raises(LLMError, match="openai"):
        ChatBackends(OllamaClient()).select(settings_(llmProvider="openai"))


def test_GM12d_anahtar_yoksa_gemini_seciminde_hata_ollama_calisir(monkeypatch):
    monkeypatch.setattr(llm_module, "settings", SimpleNamespace(gemini_api_key="", gemini_thinking_level="low",
                                                               gemini_timeout=60))
    b = ChatBackends(OllamaClient())
    assert b.select(settings_(llmProvider="ollama"))[1] == "qwen2.5:7b"
    with pytest.raises(LLMError, match="GEMINI_API_KEY"):
        b.select(settings_(llmProvider="gemini"))
    assert b.describe(settings_(llmProvider="gemini"))["gemini_key_configured"] is False
