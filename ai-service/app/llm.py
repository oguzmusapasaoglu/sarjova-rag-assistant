"""LLM ve embedding istemcileri.

- OllamaClient: yerelde çalışan Ollama sunucusuna HTTP ile bağlanır (gerçek kullanım).
- FakeClient: LLM olmadan kod akışını uçtan uca test etmek için deterministik sahte istemci.
  FakeClient çıktıları GERÇEK SONUÇ DEĞİLDİR; raporlarda kullanılmamalıdır.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Protocol

import httpx

from .config import REFUSAL_NO_INFO, settings
from .text_utils import tokenize


class LLMClient(Protocol):
    name: str

    def chat(self, messages: list[dict], json_mode: bool = False) -> str: ...

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class OllamaClient:
    """Ollama REST API: /api/chat ve /api/embed uç noktalarını kullanır."""

    def __init__(self, base_url: str, chat_model: str, embed_model: str, temperature: float, timeout: float):
        self.name = f"ollama:{chat_model}"
        self.chat_model = chat_model
        self.embed_model = embed_model
        self.temperature = temperature
        self._http = httpx.Client(base_url=base_url, timeout=timeout)

    def chat(self, messages: list[dict], json_mode: bool = False) -> str:
        payload = {
            "model": self.chat_model,
            "messages": messages,
            "stream": False,
            # Düşük sıcaklık: müşteri desteğinde yaratıcılık değil tutarlılık istiyoruz
            "options": {"temperature": self.temperature, "num_ctx": 8192},
        }
        if json_mode:
            payload["format"] = "json"  # Ollama'nın yapılandırılmış çıktı modu
        r = self._http.post("/api/chat", json=payload)
        r.raise_for_status()
        return r.json()["message"]["content"].strip()

    def embed(self, texts: list[str]) -> list[list[float]]:
        r = self._http.post("/api/embed", json={"model": self.embed_model, "input": texts})
        r.raise_for_status()
        return r.json()["embeddings"]


class FakeClient:
    """Ollama olmadan akış testi için. Basit kurallarla 'cevap' üretir."""

    name = "fake"
    DIM = 256

    def embed(self, texts: list[str]) -> list[list[float]]:
        # Kelime köklerini hash'leyerek sabit boyutlu bir vektör üretir (bag-of-words)
        out = []
        for t in texts:
            v = [0.0] * self.DIM
            for tok in tokenize(t):
                h = int(hashlib.md5(tok.encode()).hexdigest(), 16) % self.DIM
                v[h] += 1.0
            n = math.sqrt(sum(x * x for x in v)) or 1.0
            out.append([x / n for x in v])
        return out

    def chat(self, messages: list[dict], json_mode: bool = False) -> str:
        last = messages[-1]["content"]
        if json_mode and '"intent"' in last:  # router
            q = last.split("<<<", 1)[-1].split(">>>", 1)[0].strip()
            return json.dumps({"intent": "in_scope", "standalone_question": q}, ensure_ascii=False)
        if json_mode:  # judge
            return json.dumps({"dogruluk": 3, "sadakat": 3, "gerekce": "fake"}, ensure_ascii=False)
        # Bağlamdaki ilk kaynağın ilk cümlesini kaynak etiketiyle döndür
        m = re.search(r'<kaynak id="(K\d+)"[^>]*>\s*(.+?)(?:\n|</kaynak>)', last, re.S)
        if not m:
            return REFUSAL_NO_INFO
        return f"{m.group(2).strip()} [{m.group(1)}]"


def build_client() -> LLMClient:
    if settings.llm_backend == "fake":
        return FakeClient()
    return OllamaClient(
        settings.ollama_url,
        settings.chat_model,
        settings.embed_model,
        settings.temperature,
        settings.request_timeout,
    )
