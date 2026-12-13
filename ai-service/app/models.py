"""API'den gelen snapshot'ın veri modelleri (sözleşme 3.2).

Pydantic modelleri .NET'teki record/DTO sınıflarının karşılığıdır: JSON'dan nesneye çevirir ve
alan tiplerini doğrular. API camelCase gönderdiği için alias_generator=to_camel kullanıyoruz;
Python tarafında alanlara snake_case ile erişiriz (snapshot.settings.top_k gibi).
"""
from __future__ import annotations

import json

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class _CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="ignore")


class RuntimeSettings(_CamelModel):
    """Backoffice'ten yönetilen davranış ayarları."""

    active_prompt_version: str = "v3"
    llm_provider: str = "ollama"            # cevap üretimi: ollama | gemini (embedding her durumda Ollama)
    chat_model: str = "qwen2.5:7b"          # Ollama modeli
    gemini_model: str = "gemini-3.6-flash"
    gemini_fallback_model: str = "gemini-3.8-flash"
    groq_model: str = "openai/gpt-oss-120b"
    groq_fallback_model: str = "openai/gpt-oss-20b"
    embed_model: str = "bge-m3"
    temperature: float = 0.1
    top_k: int = 4
    retrieval_mode: str = "hybrid"          # hybrid | vector | bm25
    similarity_threshold: float = 0.0
    history_turns: int = 3
    banned_word_action: str = "reject"      # reject | mask


class SnapshotChunk(_CamelModel):
    id: str                                  # Mongo kimliği (embedding geri yazmak için)
    chunk_id: str                            # SJV-KB-02#03 — promptta ve kaynaklarda görünen kimlik
    doc_title: str = ""
    section: str = ""
    source_file: str = ""
    page: int = 1
    text: str = ""
    embed_text: str = ""
    embedding: list[float] | None = None


class SnapshotFaq(_CamelModel):
    id: str
    chunk_id: str                            # SSS#963307
    question: str
    answer: str
    embed_text: str = ""
    embedding: list[float] | None = None


class Snapshot(_CamelModel):
    config_version: int
    settings: RuntimeSettings = Field(default_factory=RuntimeSettings)
    # sürüm → şablon adı → içerik. Örn: prompts["v3"]["system"]
    prompts: dict[str, dict[str, str]] = Field(default_factory=dict)
    banned_words: list[str] = Field(default_factory=list)
    chunks: list[SnapshotChunk] = Field(default_factory=list)
    faqs: list[SnapshotFaq] = Field(default_factory=list)

    def prompt(self, version: str, name: str) -> str | None:
        """Belirli bir sürümün şablonunu döner; yoksa None."""
        return self.prompts.get(version, {}).get(name)

    def fewshot(self, version: str) -> list[dict]:
        """Few-shot örneklerini JSON metinden listeye çevirir. Hatalıysa boş liste."""
        raw = self.prompt(version, "fewshot")
        if not raw:
            return []
        try:
            data = json.loads(raw)
            return [x for x in data if isinstance(x, dict)]
        except json.JSONDecodeError:
            return []
