"""Türkçe metin yardımcıları: küçük harfe çevirme, normalleştirme, tokenizasyon."""
import re
import unicodedata

# Python'un str.lower() fonksiyonu Türkçe 'I' -> 'ı' ve 'İ' -> 'i' dönüşümünü doğru yapmaz.
_TR_LOWER = str.maketrans({"I": "ı", "İ": "i"})

# Arama için anlamsız (çok sık geçen) Türkçe kelimeler
STOPWORDS = {
    "ve", "veya", "ile", "bir", "bu", "şu", "o", "da", "de", "mi", "mı", "mu", "mü",
    "ne", "nasıl", "neden", "için", "gibi", "ama", "fakat", "çok", "daha", "en", "her",
    "ben", "sen", "biz", "siz", "benim", "bana", "olan", "olarak", "ise", "ki", "var",
    "yok", "mıdır", "midir", "nedir", "kaç", "hangi", "peki", "acaba", "lütfen",
}


def tr_lower(text: str) -> str:
    return text.translate(_TR_LOWER).lower()


def normalize(text: str) -> str:
    """Karşılaştırma için: küçük harf, Türkçe karakterleri sadeleştir, boşlukları tekle.

    Değerlendirmede "8,90 TL" ile "8,90 tl" eşleşsin diye kullanılır.
    """
    text = tr_lower(text)
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def tokenize(text: str, stem_len: int = 5) -> list[str]:
    """BM25 için basit tokenizasyon.

    Türkçe eklemeli bir dil olduğu için ("faturalarımı", "faturası", "fatura")
    kelimeleri ilk `stem_len` harfe kırpmak, ucuz ama etkili bir kök bulma yöntemidir.
    """
    words = re.findall(r"[0-9a-zçğıöşü]+", tr_lower(text))
    tokens = []
    for w in words:
        if w in STOPWORDS:
            continue
        # Hata kodları (e03) ve sayılar olduğu gibi kalsın
        tokens.append(w if any(c.isdigit() for c in w) else w[:stem_len])
    return tokens
