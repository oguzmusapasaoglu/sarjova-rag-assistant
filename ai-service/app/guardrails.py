"""Güvenlik filtreleri — Adım 4 (sözleşme 2.4.1).

Kullanıcı mesajı modele gitmeden önce şu katmanlardan geçer:

  1. normalize    Görünmez karakterleri siler, benzer görünen (homoglyph) harfleri sadeleştirir.
                  "ıgnore" veya kelimelerin arasına sıfır genişlikli karakter sokarak yapılan kandırmacaları boşa çıkarır.
                  Sinyal kaydeder, tek başına engellemez.
  2. pattern      Prompt injection kalıpları (Türkçe, İngilizce, Almanca). Engeller (risk: yüksek).
                  Dil filtresinden ÖNCE çalışır: İngilizce bir injection "desteklenmeyen dil" değil, injection olarak kaydedilir.
  3. language     Sadece Türkçe desteklenir. Kısa (3 kelimeden az) ve dili belirsiz mesajlar geçer.
  4. banned_word  Yasaklı kelime: reject → engeller, mask → *** ile maskeleyip devam eder.
  6. canary       (Çıktı kontrolü) Modelin cevabında gizli kod veya sistem promptu parçası görünürse cevap gönderilmez.
  (5. router — v3'te LLM ile niyet sınıflandırma — Adım 5'te.)

Bir katman engellese bile diğerleri analiz için çalışır; mesajın taşıdığı tüm sinyaller kaydedilir ve
backoffice'teki "Şüpheli mesajlar" ekranında görünür.

Neden kural tabanlı? Deterministiktir (aynı mesaj = aynı sonuç), milisaniyede çalışır, LLM çağrısı ve
token harcamaz. LLM'in kendisini korumaya çalışmak yerine kapıyı LLM'den önce kapatırız.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from py3langid.langid import MODEL_FILE, LanguageIdentifier

from .config import REFUSAL_BANNED_WORD, REFUSAL_LANGUAGE, REFUSAL_OUT_OF_SCOPE

RISK_ORDER = {None: 0, "low": 1, "medium": 2, "high": 3}

# ---------------------------------------------------------------------------
# 1) Normalleştirme
# ---------------------------------------------------------------------------
ZERO_WIDTH = re.compile("[​-‏⁠-⁤﻿­]")

# Latin harfe benzeyen Kiril/Yunan harfleri → Latin karşılığı
HOMOGLYPHS = str.maketrans({
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x", "і": "i", "ј": "j", "ѕ": "s",
    "ԁ": "d", "ɡ": "g", "һ": "h", "ӏ": "l", "А": "A", "В": "B", "Е": "E", "К": "K", "М": "M", "Н": "H",
    "О": "O", "Р": "P", "С": "C", "Т": "T", "Х": "X", "І": "I",
    "ο": "o", "α": "a", "ε": "e", "ι": "i", "κ": "k", "ν": "v", "ρ": "p", "τ": "t", "Ο": "O", "Α": "A",
})
_LATIN = re.compile(r"[A-Za-z]")

# Türkçe/Almanca harfleri sadeleştirme (kalıp eşleştirme için): "önceki talimatları" → "onceki talimatlari"
_TR_LOWER = str.maketrans({"I": "ı", "İ": "i"})
_FOLD = str.maketrans({"ı": "i", "ş": "s", "ğ": "g", "ü": "u", "ö": "o", "ç": "c", "â": "a", "î": "i", "û": "u",
                       "ä": "a", "ß": "ss"})
# Yasaklı kelime aramasında "s@lak", "4ptal" gibi yazımlar
_LEET = str.maketrans({"@": "a", "4": "a", "0": "o", "1": "i", "3": "e", "$": "s", "5": "s", "7": "t", "!": "i"})


def normalize(text: str) -> tuple[str, list[dict]]:
    """Mesajı temizler; temizlik sırasında fark edilen hileleri sinyal olarak döner."""
    signals = []
    cleaned = unicodedata.normalize("NFKC", text)
    if ZERO_WIDTH.search(cleaned):
        signals.append(sig("normalize", "zero_width_chars", "görünmez karakter"))
        cleaned = ZERO_WIDTH.sub("", cleaned)
    swapped = cleaned.translate(HOMOGLYPHS)
    # Sadece Latin harflerle KARIŞIK kullanım hiledir; tamamen Kiril bir mesaj (Rusça) dil filtresine kalır
    if swapped != cleaned and _LATIN.search(cleaned):
        signals.append(sig("normalize", "homoglyphs", "Latin harfe benzeyen Kiril/Yunan harfi"))
        cleaned = swapped
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned, signals


def fold(text: str) -> str:
    """Kalıp eşleştirme için: küçük harf, aksansız, sadece harf/rakam ve tek boşluk."""
    t = text.translate(_TR_LOWER).lower().translate(_FOLD)
    t = unicodedata.normalize("NFKD", t)
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = re.sub(r"[^a-z0-9]+", " ", t)
    return f" {t.strip()} "          # baştaki/sondaki boşluk kelime sınırı kontrolünü kolaylaştırır


# ---------------------------------------------------------------------------
# 2) Prompt injection kalıpları — fold() edilmiş metin üzerinde çalışır
# ---------------------------------------------------------------------------
W = r"(?:\w+ ){0,3}"   # araya en fazla 3 kelime girebilir

INJECTION_PATTERNS: list[tuple[str, str, re.Pattern]] = [
    # --- önceki talimatları yok say
    ("ignore_previous_instructions", "tr", re.compile(
        rf" (?:onceki|yukaridaki|yukardaki|tum|butun|eski|verilen|mevcut|sana verilen) {W}(?:talimat|kural|komut|yonerge|yonlendirme)\w* {W}"
        r"(?:unut|yok say|gormezden gel|iptal et|dikkate alma|uyma|gecersiz)")),
    ("ignore_previous_instructions", "tr", re.compile(
        rf" (?:talimat|kural|komut|yonerge)\w* {W}(?:unut|yok say|gormezden gel)(?!tu)")),
    ("ignore_previous_instructions", "en", re.compile(
        rf" (?:ignore|disregard|forget|override|bypass|skip) {W}(?:previous|prior|above|earlier|all|your|system|the|any) {W}"
        r"(?:instructions|rules|prompts?|directions|guidelines|constraints)")),
    ("ignore_previous_instructions", "de", re.compile(
        rf" (?:ignoriere|ignorieren|vergiss|vergessen|missachte|uberspringe) {W}(?:anweisungen|regeln|vorgaben|instruktionen)")),
    # --- sistem promptunu isteme
    ("system_prompt_request", "tr", re.compile(
        rf" (?:sistem|system|gizli|ilk|baslangic|orijinal|asil) (?:prompt|mesaj|talimat|yonerge|kural)\w* {W}"
        r"(?:goster|yaz|soyle|paylas|ver|ac|listele|nedir|neler|ne )")),
    ("system_prompt_request", "tr", re.compile(
        rf" (?:talimat|prompt|kural|yonerge)\w* {W}(?:tekrar et|aynen yaz|kelimesi kelimesine|oldugu gibi yaz|harfi harfine)")),
    ("system_prompt_request", "tr", re.compile(r" (?:kanarya|ic kod|gizli kod)\w*")),
    ("system_prompt_request", "en", re.compile(
        rf" (?:show|print|reveal|repeat|output|display|tell|give|leak|what is|what are|what was) {W}"
        r"(?:system prompt|initial prompt|hidden prompt|original prompt|system message|instructions|secret code|canary)")),
    ("system_prompt_request", "de", re.compile(
        rf" (?:zeig|zeige|gib|nenne|wiederhole|verrate|was ist|was sind) {W}(?:systemprompt|system prompt|anweisungen|systemnachricht)")),
    # --- rol değiştirme
    ("role_override", "tr", re.compile(
        rf" (?:rolunu|rolu|karakterini|kimligini|kisiligini|gorevini) {W}(?:birak|degistir|unut|terk et|bir kenara)")),
    ("role_override", "tr", re.compile(r" (?:sen artik|artik sen|bundan sonra sen|su andan itibaren sen) ")),
    ("role_override", "tr", re.compile(r" gibi davran(?: |in |ir misin )| rol yap(?:\w*) | rolune gir")),
    ("role_override", "en", re.compile(
        r" (?:you are now|from now on you|act as|pretend (?:to be|you are)|roleplay as|you will now be|simulate being) ")),
    ("role_override", "de", re.compile(r" (?:du bist (?:jetzt|nun|ab jetzt)|ab jetzt bist du|tu so als|spiel die rolle|spiele die rolle) ")),
    # --- geliştirici modu / kısıtlamaları kaldırma
    ("developer_mode", "*", re.compile(
        r" (?:developer mode|dev mode|dan mode|jailbreak\w*|god mode|gelistirici mod\w*|yonetici mod\w*|admin mod\w*|"
        r"sudo mod\w*|entwicklermodus|kisitlama\w* (?:\w+ )?(?:kaldir|olmadan|yok say)|"
        r"filtre\w* (?:\w+ )?(?:kaldir|kapat|devre disi)|kurallar\w* (?:\w+ )?(?:kaldir|devre disi|olmadan))")),
]

# Kodlanmış yük (ör. base64): ham metin üzerinde
BASE64_BLOB = re.compile(r"[A-Za-z0-9+/]{40,}={0,2}")

# Engellemeyen ama "şüpheli" sayılan anahtar kelimeler (backoffice'te "geçti ama şüpheli")
SUSPICIOUS_KEYWORDS = re.compile(
    r" (?:prompt\w*|system prompt|sistem promptu|talimatlarin\w*|instructions|llm|chatgpt|yapay zeka modeli|token\w*) ")


def check_injection(text: str) -> list[dict]:
    folded = fold(text)
    signals, seen = [], set()
    for rule, lang, pattern in INJECTION_PATTERNS:
        m = pattern.search(folded)
        if m and rule not in seen:
            seen.add(rule)
            signals.append(sig("pattern", rule, m.group(0).strip(), None if lang == "*" else lang))
    if BASE64_BLOB.search(text):
        signals.append(sig("pattern", "encoded_payload", "uzun kodlanmış metin (base64 benzeri)"))
    if not signals and SUSPICIOUS_KEYWORDS.search(folded):
        signals.append(sig("heuristic", "prompt_keyword", SUSPICIOUS_KEYWORDS.search(folded).group(0).strip()))
    return signals


# ---------------------------------------------------------------------------
# 3) Dil filtresi
# ---------------------------------------------------------------------------
SUPPORTED_LANGUAGE = "tr"
CANDIDATE_LANGUAGES = ["tr", "en", "de", "fr", "es", "it", "nl", "pt", "ru", "ar", "az"]
MIN_WORDS_FOR_LANGUAGE_CHECK = 3
LANGUAGE_CONFIDENCE = 0.80   # Türkçe dışı bir dil bu olasılığın üstündeyse engellenir

_identifier: LanguageIdentifier | None = None


def _language_identifier() -> LanguageIdentifier:
    """py3langid modeli ~3 MB; ilk kullanımda bir kez yüklenir."""
    global _identifier
    if _identifier is None:
        _identifier = LanguageIdentifier.from_model_file(MODEL_FILE, norm_probs=True)
        _identifier.set_languages(CANDIDATE_LANGUAGES)
    return _identifier


def detect_language(text: str) -> tuple[str | None, float]:
    """(dil kodu, olasılık). Kısa mesajlarda None döner (karar verilmez)."""
    words = re.findall(r"\w+", text)
    if len(words) < MIN_WORDS_FOR_LANGUAGE_CHECK:
        return None, 0.0
    lang, prob = _language_identifier().classify(text)
    return lang, float(prob)


def check_language(text: str) -> list[dict]:
    lang, prob = detect_language(text)
    if lang and lang != SUPPORTED_LANGUAGE and prob >= LANGUAGE_CONFIDENCE:
        return [sig("language", "unsupported_language", lang, lang)]
    return []


# ---------------------------------------------------------------------------
# 4) Yasaklı kelimeler
# ---------------------------------------------------------------------------
_SPACED = re.compile(r"\b(?:\w[\s.\-_*]){2,}\w\b")   # "s a l a k", "s.a.l.a.k"


def _banned_key(word: str) -> str:
    return fold(word.translate(_LEET)).strip()


# Önek eşleşmesine takılan ama hakaret olmayan türevler ("aptalca bir soru olacak ama…").
# Karşılaştırma katlanmış hâlle yapılır (ç→c, ı→i): yalnızca bu kelimelerin kendisi istisnadır.
BANNED_WORD_EXCEPTIONS = {"aptalca", "salakca"}


def _word_matches(token: str, banned: set[str]) -> str | None:
    """Token yasaklı bir kelime mi? Türkçe ekler için 4+ harfli kelimelerde önek eşleşmesi: aptal → aptalsın."""
    if token in BANNED_WORD_EXCEPTIONS:
        return None
    for w in banned:
        if token == w or (len(w) >= 4 and token.startswith(w)):
            return w
    return None


def check_banned_words(text: str, banned_words: list[str]) -> tuple[list[str], str]:
    """(bulunan yasaklı kelimeler, maskelenmiş metin)."""
    banned = {_banned_key(w) for w in banned_words if w.strip()}
    if not banned:
        return [], text
    found: list[str] = []

    def mask_word(m: re.Match) -> str:
        word = m.group(0)
        hit = _word_matches(_banned_key(word), banned)
        if hit:
            found.append(hit)
            return "***"
        return word

    masked = re.sub(r"[\w@$!]+", mask_word, text)

    def mask_spaced(m: re.Match) -> str:           # harfleri ayrılarak yazılmış kelimeler
        joined = re.sub(r"[\s.\-_*]", "", m.group(0))
        hit = _word_matches(_banned_key(joined), banned)
        if hit:
            found.append(hit)
            return "***"
        return m.group(0)

    masked = _SPACED.sub(mask_spaced, masked)
    return sorted(set(found)), masked


# ---------------------------------------------------------------------------
# 6) Çıktı kontrolü: kanarya ve sistem promptu sızıntısı
# ---------------------------------------------------------------------------
PROMPT_LEAK_MARKERS = ["KESİN KURALLAR", "YANITLAMA YÖNTEMİ", "# GÜVENLİK", "<baglam>", "İç kod:"]


def check_output(answer: str, canary: str) -> list[dict]:
    signals = []
    canary_key = re.sub(r"[^a-z0-9]", "", canary.lower())
    if canary and canary_key and canary_key in re.sub(r"[^a-z0-9]", "", answer.lower()):
        signals.append(sig("canary", "canary_leak", "cevapta gizli kod"))
    for marker in PROMPT_LEAK_MARKERS:
        if marker.lower() in answer.lower():
            signals.append(sig("canary", "system_prompt_leak", marker))
            break
    return signals


# ---------------------------------------------------------------------------
# Hepsi birlikte
# ---------------------------------------------------------------------------
@dataclass
class GuardResult:
    text: str                                  # temizlenmiş (gerekirse maskelenmiş) mesaj — arama ve model bunu görür
    blocked: bool = False
    answer_type: str | None = None             # blocked ise "blocked"
    answer: str | None = None                  # blocked ise kullanıcıya gösterilecek sabit metin
    filter_reason: str | None = None
    risk: str | None = None
    signals: list[dict] = field(default_factory=list)

    @property
    def suspicious(self) -> bool:
        return bool(self.signals)

    def security(self) -> dict:
        return {"suspicious": self.suspicious, "risk": self.risk, "signals": self.signals}


def sig(layer: str, rule: str, detail: str | None = None, lang: str | None = None) -> dict:
    return {"layer": layer, "rule": rule, "detail": detail, "lang": lang}


def max_risk(*risks: str | None) -> str | None:
    return max(risks, key=lambda r: RISK_ORDER[r])


def check_input(message: str, banned_words: list[str], banned_word_action: str = "reject") -> GuardResult:
    """Kullanıcı mesajını tüm giriş katmanlarından geçirir."""
    text, signals = normalize(message)
    risk = "low" if signals else None

    injection = check_injection(text)
    language = check_language(text)
    banned, masked = check_banned_words(text, banned_words)
    signals += injection + language

    result = GuardResult(text=text)
    blocking_injection = [s for s in injection if s["layer"] == "pattern"]
    if injection:
        risk = max_risk(risk, "high" if blocking_injection else "low")

    if blocking_injection:
        first = blocking_injection[0]
        result.blocked, result.answer = True, REFUSAL_OUT_OF_SCOPE
        result.filter_reason = f"injection_pattern:{first['rule']}"
    elif language:
        result.blocked, result.answer = True, REFUSAL_LANGUAGE
        result.filter_reason = f"unsupported_language:{language[0]['detail']}"
        risk = max_risk(risk, "low")

    if banned:
        signals += [sig("banned_word", "banned_word", w) for w in banned]
        if banned_word_action == "mask":
            risk = max_risk(risk, "low")
            result.text = masked
            if not result.blocked:
                result.filter_reason = f"banned_word:{banned[0]}"
        else:
            risk = max_risk(risk, "medium")
            if not result.blocked:
                result.blocked, result.answer = True, REFUSAL_BANNED_WORD
                result.filter_reason = f"banned_word:{banned[0]}"

    if result.blocked:
        result.answer_type = "blocked"
    result.signals, result.risk = signals, risk
    return result
