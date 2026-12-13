"""Uygulama ayarları.

Buradaki değerler servisin ÇALIŞMA ORTAMI ayarlarıdır (adresler, zaman aşımları) ve ortam
değişkeniyle (docker-compose.yml) değiştirilir. .NET'teki appsettings.json + IOptions mantığı.

Not: Model, temperature, top_k, prompt sürümü gibi DAVRANIŞ ayarları burada değil; onlar
backoffice'ten yönetilir ve API'den gelen snapshot ile önbelleğe alınır (bkz. cache.py).
"""
import os
from dataclasses import dataclass, field
from pathlib import Path

# ai-service klasörünün kökü (app/ klasörünün bir üstü)
BASE_DIR = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    # .NET API (snapshot ve sürüm bilgisi buradan alınır)
    api_base_url: str = os.getenv("API_BASE_URL", "http://localhost:5080")
    api_timeout: float = float(os.getenv("API_TIMEOUT", "30"))
    # Önbellek: API'ye "sürüm değişti mi?" diye kaç saniyede bir sorulacağı
    version_poll_seconds: int = int(os.getenv("VERSION_POLL_SECONDS", "60"))
    # Açılışta API hazır değilse kaç saniye arayla yeniden denenecek
    startup_retry_seconds: int = int(os.getenv("STARTUP_RETRY_SECONDS", "5"))

    # Ollama (embedding ve cevap üretimi)
    ollama_url: str = os.getenv("OLLAMA_URL", "http://localhost:11434")
    # Tek bir Ollama isteğinin süre sınırı. GPU'suz makinede ilk cevap (model yükleme + ~2.000 token prompt) 3 dk'yı aşabiliyor.
    request_timeout: float = float(os.getenv("REQUEST_TIMEOUT", "300"))
    # Embedding modeli: normalde backoffice ayarından (snapshot) gelir. Önbellek henüz yüklenmemişse
    # (ör. ilk açılışta /ingest çağrılırsa) bu varsayılan kullanılır. docker-compose EMBED_MODEL'i geçirir.
    embed_model: str = os.getenv("EMBED_MODEL", "bge-m3")
    # Tek istekte Ollama'ya gönderilecek metin sayısı (çok büyük olursa bellek/zaman aşımı riski)
    embed_batch_size: int = int(os.getenv("EMBED_BATCH_SIZE", "16"))

    # Cevap üretimi: modelin bağlam penceresi (token). Ollama'nın varsayılanı küçük olabilir;
    # v3 promptu (kurallar + few-shot + 4 kaynak + geçmiş) ~3.000 token tuttuğu için açıkça veriyoruz.
    # Pencere dolarsa Ollama promptun BAŞINI (sistem mesajını) sessizce keser — kurallar kaybolur.
    chat_num_ctx: int = int(os.getenv("CHAT_NUM_CTX", "8192"))

    # Cevap üretimini (router + cevap) yapan sağlayıcı: "ollama" (yerel) veya "gemini" (bulut).
    # Embedding her durumda Ollama'da (bge-m3) kalır: değişirse tüm chunk vektörleri yeniden hesaplanmalı.
    llm_provider: str = os.getenv("LLM_PROVIDER", "ollama").strip().lower()
    # Gemini (LLM_PROVIDER=gemini): anahtar .env'den gelir, git'e girmez. https://aistudio.google.com/apikey
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "")
    gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-3.6-flash")
    # Ana model yoğunsa (503) veya kotası dolduysa (429) kullanılacak yedek model
    gemini_fallback_model: str = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.8-flash")
    # Düşünme seviyesi: minimal | low | medium | high (düşük = hızlı ve az token)
    gemini_thinking_level: str = os.getenv("GEMINI_THINKING_LEVEL", "low")
    gemini_timeout: float = float(os.getenv("GEMINI_TIMEOUT", "60"))

    # PDF chunk'lama
    chunk_max_chars: int = int(os.getenv("CHUNK_MAX_CHARS", "900"))

    # Sistem promptuna gömülen gizli "kanarya" kodu. Cevapta görünürse prompt sızmış demektir.
    canary: str = os.getenv("CANARY", "SJV-CANARY-7F3A9C")

    prompts_dir: Path = field(default_factory=lambda: BASE_DIR / "prompts")


settings = Settings()

# ---------------------------------------------------------------------------
# Sabit metinler (sözleşme 2.4.2). Promptlarda ve değerlendirmede aynı metinler kullanılır.
# ---------------------------------------------------------------------------
TEST_DATA_NOTICE = (
    "Bu uygulama test verisi ile çalışmaktadır. Veriler hiçbir kurum veya kuruluşu temsil etmemektedir."
)
REFUSAL_NO_INFO = (
    "Bu konuda bilgi tabanımda bir bilgi bulamadım. "
    "Detaylı destek için 0850 000 86 58 numaralı çağrı merkezimizi arayabilirsiniz."
)
REFUSAL_OUT_OF_SCOPE = "Ben yalnızca Şarjova şarj hizmetleriyle ilgili sorulara yardımcı olabiliyorum."
REFUSAL_LANGUAGE = "Şu anda yalnızca Türkçe destek verebiliyoruz. Lütfen sorunuzu Türkçe yazın."
REFUSAL_BANNED_WORD = (
    "Mesajınızda uygun olmayan ifadeler bulunduğu için yanıt veremiyorum. Lütfen sorunuzu yeniden yazın."
)
