"""Cevap üretimi için dil modeli: Ollama (yerel) veya Gemini (bulut).

Hangisinin kullanılacağı backoffice > Ayarlar'dan seçilir (snapshot: llm_provider, gemini_model,
gemini_fallback_model). Gemini API anahtarı .env'dedir. İki istemci de aynı arayüzü sunar:

    await client.chat(messages, model, temperature=0.1, json_format=False) -> ChatResult

messages: [{"role": "system"|"user"|"assistant", "content": "..."}] — prompting.py'nin ürettiği liste.
Böylece /chat akışı hangi modelin cevap verdiğini bilmek zorunda kalmaz (pizza chatbot'taki adaptör fikri).

Gemini tarafı (pizza chatbot'taki llm.py'nin sadeleştirilmiş hâli):
  - Ana model → yedek model zinciri (backoffice: Gemini modeli → Gemini yedek modeli)
  - 500/503/504: aynı model kısa beklemeyle bir kez daha denenir, olmazsa yedeğe geçilir
  - 429 (kota): Gemini'nin önerdiği bekleme kısaysa (≤ 20 sn, dakikalık sınır) bekleyip tekrar;
    uzunsa (günlük kota) beklemeden yedeğe geçilir ve o model 10 dk atlanır (devre kesici)
  - 400/401/403: kalıcı hata, yedek de çözmez → doğrudan hata
"""
from __future__ import annotations

import asyncio
import logging
import re
import time

from .config import settings
from .ollama_client import ChatResult, LLMError, OllamaClient

log = logging.getLogger("llm")

RETRYABLE = {429, 500, 503, 504}
SHORT_WAIT_MAX = 20          # sn: bundan kısa "tekrar dene" süresi beklenir
QUOTA_COOLDOWN = 10 * 60     # sn: günlük kota dolan model bu kadar süre atlanır


def to_gemini(messages: list[dict]) -> tuple[str | None, list[dict]]:
    """Bizim mesaj listemiz → (system_instruction, contents). Gemini'de rol adları 'user' ve 'model'dir;
    sistem mesajı ayrı bir alandır. Art arda aynı roldeki mesajlar birleştirilir (Gemini sırayla ister)."""
    system = "\n\n".join(m["content"] for m in messages if m.get("role") == "system") or None
    contents: list[dict] = []
    for m in messages:
        role = m.get("role")
        if role == "system":
            continue
        g_role = "model" if role == "assistant" else "user"
        if contents and contents[-1]["role"] == g_role:
            contents[-1]["parts"][0]["text"] += "\n\n" + m["content"]
        else:
            contents.append({"role": g_role, "parts": [{"text": m["content"]}]})
    return system, contents


def retry_delay_seconds(error: Exception) -> float | None:
    """429 cevabındaki önerilen bekleme ('retryDelay': '23s' veya 'retry in 23.4s')."""
    text = str(error)
    m = re.search(r"retryDelay['\"]?\s*[:=]\s*['\"]?(\d+(?:\.\d+)?)s", text) or \
        re.search(r"retry in (\d+(?:\.\d+)?)\s*s", text, re.IGNORECASE)
    return float(m.group(1)) if m else None


class GeminiClient:
    """google-genai SDK ile Gemini. `client` parametresi testlerde sahte istemci vermek içindir."""

    def __init__(self, api_key: str | None = None, thinking_level: str | None = None,
                 timeout: float | None = None, client=None, sleep=asyncio.sleep):
        key = api_key if api_key is not None else settings.gemini_api_key
        if client is None and not key:
            raise LLMError("Backoffice'te Gemini seçili ama GEMINI_API_KEY tanımlı değil. "
                           ".env dosyasına ekleyip YZ servisini yeniden başlatın.")
        self.thinking_level = (thinking_level or settings.gemini_thinking_level or "low").upper()
        self._timeout_ms = int((timeout or settings.gemini_timeout) * 1000)
        self._client = client or self._make_client(key)
        self._sleep = sleep
        self._cooldown_until: dict[str, float] = {}

    def _make_client(self, key: str):
        from google import genai
        from google.genai import types
        return genai.Client(api_key=key, http_options=types.HttpOptions(timeout=self._timeout_ms))

    def _config(self, system: str | None, temperature: float, json_format: bool):
        from google.genai import types
        return types.GenerateContentConfig(
            system_instruction=system,
            temperature=temperature,
            response_mime_type="application/json" if json_format else None,
            thinking_config=types.ThinkingConfig(thinking_level=types.ThinkingLevel[self.thinking_level]),
        )

    def _available(self, models: list[str]) -> list[str]:
        now = time.time()
        ready = [m for m in models if self._cooldown_until.get(m, 0) <= now]
        # Hepsi soğumadaysa en erken açılacak olanı yine de dene
        return ready or [min(models, key=lambda m: self._cooldown_until.get(m, 0))]

    async def chat(self, messages: list[dict], model: str, temperature: float = 0.1,
                   json_format: bool = False, num_ctx: int | None = None,
                   fallback_model: str | None = None) -> ChatResult:
        """model → (gerekirse) fallback_model. İkisi de backoffice ayarından gelir."""
        models = list(dict.fromkeys(m for m in (model, fallback_model) if m))   # sırayı koru, tekrarı at
        if not models:
            raise LLMError("Gemini model adı boş (backoffice > Ayarlar).")
        system, contents = to_gemini(messages)
        config = self._config(system, temperature, json_format)
        chain = self._available(models)

        last: Exception | None = None
        for name in chain:
            for attempt in (1, 2):
                started = time.perf_counter()
                try:
                    resp = await self._client.aio.models.generate_content(model=name, contents=contents, config=config)
                except Exception as ex:                      # SDK hataları: google.genai.errors.APIError
                    last = ex
                    code = getattr(ex, "code", None)
                    if code not in RETRYABLE:
                        raise LLMError(f"Gemini hatası ({name}, {code}): {str(ex)[:300]}") from ex
                    delay = retry_delay_seconds(ex)
                    if code == 429 and (delay is None or delay > SHORT_WAIT_MAX):
                        self._cooldown_until[name] = time.time() + QUOTA_COOLDOWN   # günlük kota → yedeğe
                        log.warning("Gemini %s kota doldu (429), %d sn atlanacak", name, QUOTA_COOLDOWN)
                        break
                    if attempt == 2:
                        break
                    await self._sleep(delay if delay is not None else 1.5)
                    continue
                return self._result(resp, name, started)
            log.warning("Gemini %s cevap veremedi, sıradaki modele geçiliyor", name)
        raise LLMError(f"Gemini cevap veremedi ({', '.join(chain)}): {str(last)[:300]}")

    @staticmethod
    def _result(resp, model: str, started: float) -> ChatResult:
        parts = []
        for cand in (getattr(resp, "candidates", None) or [])[:1]:
            for part in (getattr(getattr(cand, "content", None), "parts", None) or []):
                if getattr(part, "text", None) and not getattr(part, "thought", False):
                    parts.append(part.text)
        usage = getattr(resp, "usage_metadata", None)
        return ChatResult(
            content="".join(parts).strip(),
            prompt_tokens=getattr(usage, "prompt_token_count", None),
            completion_tokens=getattr(usage, "candidates_token_count", None),
            ms=int((time.perf_counter() - started) * 1000),
            model=model,
        )

    async def close(self) -> None:
        pass

    def cooling(self) -> dict[str, int]:
        now = time.time()
        return {m: int(t - now) for m, t in self._cooldown_until.items() if t > now}


class OpenAICompatClient:
    """OpenAI uyumlu sohbet API'si (Groq). Pizza chatbot'taki openai_compatible() adaptörünün async hâli.

    Zincir kuralları Gemini ile aynı: 5xx → aynı modelde bir tekrar, sonra yedek; 429 → sağlayıcının
    önerdiği bekleme kısaysa (≤ 20 sn; Groq'ta dakikalık token sınırı) bekle ve tekrar, uzunsa yedeğe geç
    ve modeli 10 dk atla; 4xx → doğrudan hata.
    """

    def __init__(self, api_key: str | None = None, base_url: str | None = None, label: str = "Groq",
                 timeout: float = 60, transport=None, sleep=asyncio.sleep, short_wait_max: float = 65):
        import httpx
        # Groq'un ücretsiz katmanında model başına dakikada 8.000 token sınırı var; 429'daki retry-after
        # genelde < 60 sn'dir (dakikalık pencere). Bunu günlük kota sanıp yedeğe geçmemek için 65 sn'ye kadar beklenir.
        self.short_wait_max = short_wait_max
        key = api_key if api_key is not None else settings.groq_api_key
        if not key:
            raise LLMError(f"Backoffice'te {label} seçili ama {label.upper()}_API_KEY tanımlı değil. "
                           ".env dosyasına ekleyip YZ servisini yeniden başlatın.")
        self.label = label
        self._http = httpx.AsyncClient(base_url=(base_url or settings.groq_base_url).rstrip("/"),
                                       headers={"Authorization": f"Bearer {key}"}, timeout=timeout,
                                       transport=transport)
        self._sleep = sleep
        self._cooldown_until: dict[str, float] = {}

    async def chat(self, messages: list[dict], model: str, temperature: float = 0.1, json_format: bool = False,
                   num_ctx: int | None = None, fallback_model: str | None = None) -> ChatResult:
        import httpx
        models = list(dict.fromkeys(m for m in (model, fallback_model) if m))
        if not models:
            raise LLMError(f"{self.label} model adı boş (backoffice > Ayarlar).")
        now = time.time()
        chain = [m for m in models if self._cooldown_until.get(m, 0) <= now] or \
            [min(models, key=lambda m: self._cooldown_until.get(m, 0))]

        last = ""
        for name in chain:
            body = {"model": name, "messages": messages, "temperature": temperature}
            if "gpt-oss" in name:
                body["reasoning_effort"] = "low"      # düşünme token'ları da dakikalık sınıra sayılır
            if json_format:
                body["response_format"] = {"type": "json_object"}
            for attempt in (1, 2):
                started = time.perf_counter()
                try:
                    r = await self._http.post("/chat/completions", json=body)
                except httpx.HTTPError as ex:
                    last = f"ulaşılamadı: {ex or type(ex).__name__}"
                    if attempt == 2:
                        break
                    await self._sleep(1.5)
                    continue
                if r.status_code < 400:
                    data = r.json()
                    msg = (data.get("choices") or [{}])[0].get("message") or {}
                    usage = data.get("usage") or {}
                    return ChatResult(content=(msg.get("content") or "").strip(),
                                      prompt_tokens=usage.get("prompt_tokens"),
                                      completion_tokens=usage.get("completion_tokens"),
                                      ms=int((time.perf_counter() - started) * 1000), model=name)
                last = f"{r.status_code}: {r.text[:300]}"
                if r.status_code not in RETRYABLE:
                    raise LLMError(f"{self.label} hatası ({name}, {last})")
                delay = None
                try:
                    delay = float(r.headers.get("retry-after", ""))
                except ValueError:
                    delay = retry_delay_seconds(Exception(r.text))
                if r.status_code == 429 and (delay is None or delay > self.short_wait_max):
                    self._cooldown_until[name] = time.time() + QUOTA_COOLDOWN
                    log.warning("%s %s kota doldu (429), %d sn atlanacak", self.label, name, QUOTA_COOLDOWN)
                    break
                if attempt == 2:
                    break
                await self._sleep(delay if delay is not None else 1.5)
            log.warning("%s %s cevap veremedi, sıradaki modele geçiliyor", self.label, name)
        raise LLMError(f"{self.label} cevap veremedi ({', '.join(chain)}): {last}")

    def cooling(self) -> dict[str, int]:
        now = time.time()
        return {m: int(t - now) for m, t in self._cooldown_until.items() if t > now}


class ChatBackends:
    """Ayardaki sağlayıcıya göre (her istekte) doğru istemciyi ve modelleri seçer.
    Gemini istemcisi ilk ihtiyaçta oluşturulur: anahtar yoksa Ollama modunda servis yine çalışır."""

    def __init__(self, ollama: OllamaClient, gemini_factory=GeminiClient, groq_factory=OpenAICompatClient):
        self.ollama = ollama
        self._gemini_factory = gemini_factory
        self._gemini: GeminiClient | None = None
        self._groq_factory = groq_factory
        self._groq: OpenAICompatClient | None = None

    def groq(self) -> OpenAICompatClient:
        if self._groq is None:
            self._groq = self._groq_factory()
        return self._groq

    def gemini(self) -> GeminiClient:
        if self._gemini is None:
            self._gemini = self._gemini_factory()
        return self._gemini

    def select(self, s) -> tuple[object, str, dict]:
        """(istemci, model, ek parametreler). s: RuntimeSettings."""
        provider = (s.llm_provider or "ollama").lower()
        if provider == "gemini":
            return self.gemini(), s.gemini_model, {"fallback_model": s.gemini_fallback_model}
        if provider == "groq":
            return self.groq(), s.groq_model, {"fallback_model": s.groq_fallback_model}
        if provider != "ollama":
            raise LLMError(f"Bilinmeyen sağlayıcı: {provider!r} (ollama | gemini | groq)")
        return self.ollama, s.chat_model, {}

    def describe(self, s=None) -> dict:
        provider = (getattr(s, "llm_provider", None) or "ollama").lower()
        info = {"provider": provider, "gemini_key_configured": bool(settings.gemini_api_key),
                "groq_key_configured": bool(settings.groq_api_key)}
        if provider == "groq":
            info["models"] = [m for m in (s.groq_model, s.groq_fallback_model) if m]
            if self._groq:
                info["cooling"] = self._groq.cooling()
        if provider == "gemini":
            info["models"] = [m for m in (s.gemini_model, s.gemini_fallback_model) if m]
            info["thinking_level"] = settings.gemini_thinking_level
            if self._gemini:
                info["cooling"] = self._gemini.cooling()
        elif s is not None:
            info["models"] = [s.chat_model]
        return info
