"""Cevap üretimi için dil modeli seçimi: Ollama (yerel) veya Gemini (bulut).

Hangisinin kullanılacağı .env'deki LLM_PROVIDER bayrağıyla seçilir. İki istemci de aynı arayüzü sunar:

    await client.chat(messages, model, temperature=0.1, json_format=False) -> ChatResult

messages: [{"role": "system"|"user"|"assistant", "content": "..."}] — prompting.py'nin ürettiği liste.
Böylece /chat akışı hangi modelin cevap verdiğini bilmek zorunda kalmaz (pizza chatbot'taki adaptör fikri).

Gemini tarafı (pizza chatbot'taki llm.py'nin sadeleştirilmiş hâli):
  - Ana model → yedek model zinciri (GEMINI_MODEL → GEMINI_FALLBACK_MODEL)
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

    def __init__(self, api_key: str | None = None, models: list[str] | None = None,
                 thinking_level: str | None = None, timeout: float | None = None, client=None,
                 sleep=asyncio.sleep):
        key = api_key if api_key is not None else settings.gemini_api_key
        if client is None and not key:
            raise LLMError("LLM_PROVIDER=gemini ama GEMINI_API_KEY boş. .env dosyasına ekleyin.")
        chain = models or [settings.gemini_model, settings.gemini_fallback_model]
        self.models = list(dict.fromkeys(m for m in chain if m))          # sırayı koru, tekrarı at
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

    def _available_models(self) -> list[str]:
        now = time.time()
        ready = [m for m in self.models if self._cooldown_until.get(m, 0) <= now]
        # Hepsi soğumadaysa en erken açılacak olanı yine de dene
        return ready or [min(self.models, key=lambda m: self._cooldown_until.get(m, 0))]

    async def chat(self, messages: list[dict], model: str | None = None, temperature: float = 0.1,
                   json_format: bool = False, num_ctx: int | None = None) -> ChatResult:
        """model: backoffice ayarındaki model adı. 'gemini' ile başlıyorsa zincirin başına konur;
        değilse (ör. 'qwen2.5:7b') yok sayılır ve .env'deki Gemini modelleri kullanılır."""
        system, contents = to_gemini(messages)
        config = self._config(system, temperature, json_format)
        chain = self._available_models()
        if model and model.startswith("gemini") and model not in chain:
            chain = [model] + chain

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

    def describe(self) -> dict:
        now = time.time()
        return {"provider": "gemini", "models": self.models, "thinking_level": self.thinking_level.lower(),
                "cooling": {m: int(t - now) for m, t in self._cooldown_until.items() if t > now}}


def make_chat_client(ollama: OllamaClient):
    """LLM_PROVIDER bayrağına göre cevap üretimi istemcisi. Ollama seçiliyse embedding istemcisiyle aynı nesne."""
    provider = settings.llm_provider
    if provider == "gemini":
        return GeminiClient()
    if provider != "ollama":
        raise LLMError(f"Bilinmeyen LLM_PROVIDER: {provider!r} (ollama | gemini)")
    return ollama
