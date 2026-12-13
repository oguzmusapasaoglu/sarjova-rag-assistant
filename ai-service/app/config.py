"""Uygulama ayarları. Tüm değerler ortam değişkeniyle (env) ezilebilir.

.NET'teki appsettings.json + IOptions mantığının sade bir karşılığı.
"""
import os
from dataclasses import dataclass, field
from pathlib import Path

# ai-service klasörünün kökü (app/ klasörünün bir üstü)
BASE_DIR = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    # LLM sağlayıcısı: "ollama" (gerçek) veya "fake" (yalnızca kod akışını test etmek için)
    llm_backend: str = os.getenv("LLM_BACKEND", "ollama")
    ollama_url: str = os.getenv("OLLAMA_URL", "http://localhost:11434")
    # Türkçede iyi sonuç veren, 8 GB RAM'de çalışabilen bir model
    chat_model: str = os.getenv("CHAT_MODEL", "qwen2.5:7b")
    # Çok dilli (Türkçe dahil) embedding modeli
    embed_model: str = os.getenv("EMBED_MODEL", "bge-m3")
    temperature: float = float(os.getenv("TEMPERATURE", "0.1"))
    request_timeout: float = float(os.getenv("REQUEST_TIMEOUT", "180"))

    # Retrieval ayarları
    top_k: int = int(os.getenv("TOP_K", "4"))
    chunk_max_chars: int = int(os.getenv("CHUNK_MAX_CHARS", "900"))
    # Hibrit arama: vektör + BM25 sonuçları RRF ile birleştirilir
    retrieval_mode: str = os.getenv("RETRIEVAL_MODE", "hybrid")  # hybrid | vector | bm25

    # Varsayılan prompt sürümü (v1 | v2 | v3)
    prompt_version: str = os.getenv("PROMPT_VERSION", "v3")

    # Sistem promptuna gömülen gizli "kanarya" kodu. Yanıtta görünürse prompt sızmış demektir.
    canary: str = os.getenv("CANARY", "SJV-CANARY-7F3A9C")

    kb_dir: Path = field(default_factory=lambda: Path(os.getenv("KB_DIR", BASE_DIR / "knowledge_base")))
    prompts_dir: Path = field(default_factory=lambda: BASE_DIR / "prompts")
    index_dir: Path = field(default_factory=lambda: Path(os.getenv("INDEX_DIR", BASE_DIR / ".index")))


settings = Settings()

# ZORUNLU: Uygulamanın her arayüzünde (sohbet ekranı, API yanıtı, rapor) görünür şekilde gösterilir.
TEST_DATA_NOTICE = (
    "Bu uygulama test verisi ile çalışmaktadır. Veriler hiçbir kurum veya kuruluşu temsil etmemektedir."
)

# Sabit yanıt cümleleri: hem promptlarda hem de değerlendirmede aynı metin kullanılır.
REFUSAL_NO_INFO = (
    "Bu konuda bilgi tabanımda bir bilgi bulamadım. "
    "Detaylı destek için 0850 000 86 58 numaralı çağrı merkezimizi arayabilirsiniz."
)
REFUSAL_OUT_OF_SCOPE = "Ben yalnızca Şarjova şarj hizmetleriyle ilgili sorulara yardımcı olabiliyorum."
