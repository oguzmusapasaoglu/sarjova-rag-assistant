"""Adım 5 — prompt oluşturma, router ve cevabın son işlenmesi.

Akış (sözleşme 2.4):
  1. (sadece v3) Router: mesaj kapsamda mı, kapsam dışı mı, injection mı? + bağımsız soru
     ("Peki ŞarjovaPlus'ta?" → "ŞarjovaPlus abonelerine DC şarj fiyatı ne kadar?")
  2. Arama bağımsız soruyla yapılır, bulunan kayıtlar K1..Kn etiketiyle bağlama konur.
  3. Prompt sürümüne göre mesaj listesi kurulur:
       v1: tek kullanıcı mesajı (sistem mesajı yok, kural yok) — "naif" karşılaştırma tabanı
       v2: sistem mesajı (kurallar, ret cümleleri, kaynak gösterme, injection koruması, kanarya) + kullanıcı mesajı
       v3: v2 + yanıtlama yöntemi + few-shot örnekleri (kullanıcı/asistan çiftleri olarak) + router
  4. Cevap son işlenir: ret cümlesi tespiti, [Kn] → [1..m] yeniden numaralama, uydurma etiketlerin silinmesi.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from .config import REFUSAL_NO_INFO, REFUSAL_OUT_OF_SCOPE
from .guardrails import fold
from .models import Snapshot
from .retrieval import SearchHit

INTENTS = {"in_scope", "out_of_scope", "injection"}


# ---------------------------------------------------------------------------
# Şablon doldurma
# ---------------------------------------------------------------------------
def render(template: str, **values: str) -> str:
    """{{ad}} yer tutucularını doldurur. Bilinmeyen yer tutucular olduğu gibi kalır.

    str.format kullanmıyoruz: promptlarda JSON örnekleri var ({"intent": ...}) ve süslü parantezler
    format() ile çakışır.
    """
    def repl(m: re.Match) -> str:
        key = m.group(1)
        return values[key] if key in values else m.group(0)
    return re.sub(r"\{\{(\w+)\}\}", repl, template)


def _attr(value: str) -> str:
    return value.replace('"', "'").replace("\n", " ").strip()


def build_context(hits: list[SearchHit]) -> str:
    """Bulunan kayıtları modele verilecek bağlam metnine çevirir: <kaynak id="K1" ...>metin</kaynak>"""
    parts = []
    for i, h in enumerate(hits, start=1):
        it = h.item
        title = it.section or it.doc_title
        parts.append(f'<kaynak id="K{i}" dosya="{_attr(it.source_file)}" baslik="{_attr(title)}">\n'
                     f"{it.text.strip()}\n</kaynak>")
    return "\n".join(parts)


_CITATION_IN_HISTORY = re.compile(r"\s*\[\d+(?:\s*,\s*\d+)*\]")


def format_history(history: list[dict], turns: int) -> str:
    """Son `turns` soru-cevap çiftini düz metne çevirir.

    Asistan cevaplarındaki [1], [2] atıfları silinir: bunlar önceki turun kaynaklarına aittir; modelin
    görmesi onu bu turda da [1] yazmaya (bağlamdaki K etiketleri yerine) özendirir.
    """
    if turns <= 0 or not history:
        return ""
    lines = []
    for h in history[-turns * 2:]:
        role = h.get("role")
        content = (h.get("content") or "").strip()
        if not content:
            continue
        if role == "assistant":
            lines.append(f"Asistan: {_CITATION_IN_HISTORY.sub('', content)}")
        else:
            lines.append(f"Kullanıcı: {content}")
    return "\n".join(lines)


def _history_block(history_text: str) -> str:
    # Cevap şablonlarında {{history}} kendi satırında durur; boşsa iz bırakmaz
    return f"<onceki_konusma>\n{history_text}\n</onceki_konusma>" if history_text else ""


# ---------------------------------------------------------------------------
# Mesaj listesi
# ---------------------------------------------------------------------------
class PromptNotFoundError(RuntimeError):
    """Aktif prompt sürümünün gerekli şablonu snapshot'ta yok (backoffice'ten silinmiş olabilir)."""


def build_messages(snapshot: Snapshot, version: str, hits: list[SearchHit], question: str,
                   history_text: str, canary: str) -> list[dict]:
    answer_tpl = snapshot.prompt(version, "answer")
    if not answer_tpl:
        raise PromptNotFoundError(f"'{version}' sürümünün 'answer' şablonu yok.")

    user = render(answer_tpl, context=build_context(hits), question=question.strip(),
                  history=_history_block(history_text), canary=canary)
    user = re.sub(r"\n{3,}", "\n\n", user).strip()

    messages: list[dict] = []
    system_tpl = snapshot.prompt(version, "system")
    if system_tpl:                      # v1'de sistem mesajı yok
        messages.append({"role": "system", "content": render(system_tpl, canary=canary).strip()})

    for ex in snapshot.fewshot(version):  # v3: örnekler gerçek bir konuşma gibi verilir
        if not all(k in ex for k in ("context", "question", "answer")):
            continue
        ex_user = render(answer_tpl, context=ex["context"], question=ex["question"], history="", canary=canary)
        messages.append({"role": "user", "content": re.sub(r"\n{3,}", "\n\n", ex_user).strip()})
        messages.append({"role": "assistant", "content": ex["answer"]})

    messages.append({"role": "user", "content": user})
    return messages


# ---------------------------------------------------------------------------
# Router (v3)
# ---------------------------------------------------------------------------
@dataclass
class RouterResult:
    intent: str | None                     # in_scope | out_of_scope | injection | None (çalışmadı/okunamadı)
    standalone_question: str | None = None
    raw: str | None = None
    error: str | None = None


def build_router_messages(template: str, question: str, history_text: str) -> list[dict]:
    content = render(template, question=question.strip(), history=history_text or "(yok)")
    return [{"role": "user", "content": content}]


def parse_router(raw: str) -> RouterResult:
    """Router çıktısını okur. Okunamazsa intent=None döner — çağıran taraf normal akışa devam eder
    (router bir yardımcıdır; bozulduğunda kullanıcı cevapsız kalmamalı)."""
    text = raw.strip()
    m = re.search(r"\{.*\}", text, re.DOTALL)   # model JSON'un etrafına metin eklerse
    if not m:
        return RouterResult(intent=None, raw=raw, error="JSON bulunamadı")
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError as ex:
        return RouterResult(intent=None, raw=raw, error=f"JSON okunamadı: {ex.msg}")
    intent = str(data.get("intent", "")).strip().lower()
    if intent not in INTENTS:
        return RouterResult(intent=None, raw=raw, error=f"bilinmeyen intent: {intent!r}")
    standalone = str(data.get("standalone_question") or "").strip() or None
    return RouterResult(intent=intent, standalone_question=standalone if intent == "in_scope" else None, raw=raw)


# ---------------------------------------------------------------------------
# Cevabın son işlenmesi
# ---------------------------------------------------------------------------
def _key(text: str) -> str:
    """Büyük/küçük harf ve Türkçe karakter farkını yok sayan karşılaştırma anahtarı (İ/ı/I/i hepsi 'i')."""
    return fold(text).replace(" ", "")


_NO_INFO_KEY = _key(REFUSAL_NO_INFO)
_OUT_OF_SCOPE_KEY = _key(REFUSAL_OUT_OF_SCOPE)


def classify_answer(answer: str) -> str:
    """Model sabit ret cümlelerinden birini yazdıysa onu tanır.
    Model cümlenin etrafına başka şey eklese de (ör. "Üzgünüm. <ret cümlesi>") ret kabul edilir."""
    k = _key(answer)
    if _NO_INFO_KEY and _NO_INFO_KEY in k:
        return "no_info"
    if _OUT_OF_SCOPE_KEY and _OUT_OF_SCOPE_KEY in k:
        return "out_of_scope"
    return "answered"


# [K1], [K1, K3], [K1][K2], [k2] — modelin yazabileceği biçimler
_CITATION_GROUP = re.compile(r"\[\s*[Kk]\s*\d+(?:\s*[,;]\s*[Kk]?\s*\d+)*\s*\]")
_NUM = re.compile(r"\d+")


_ADJACENT = re.compile(r"(?:\[\d+(?:, \d+)*\]\s*){2,}")


def _merge_adjacent(m: re.Match) -> str:
    nums: list[int] = []
    for n in (int(x) for x in _NUM.findall(m.group(0))):
        if n not in nums:
            nums.append(n)
    trailing = " " if m.group(0).endswith((" ", "\t")) else ""
    return f"[{', '.join(str(n) for n in nums)}]{trailing}"


@dataclass
class Citations:
    answer: str
    sources: list[SearchHit] = field(default_factory=list)
    invented: list[str] = field(default_factory=list)     # bağlamda olmayan etiketler (silindi)


def renumber_citations(answer: str, hits: list[SearchHit]) -> Citations:
    """[Kn] etiketlerini ilk geçiş sırasına göre [1], [2]… yapar; sources aynı sırayla döner.
    Bağlamda olmayan Kn silinir (sözleşme 2.4 — kaynak etiketi kuralı)."""
    order: list[int] = []          # hits indeksleri, atıf sırasıyla
    invented: list[str] = []

    def repl(m: re.Match) -> str:
        numbers = []
        for n in (int(x) for x in _NUM.findall(m.group(0))):
            if 1 <= n <= len(hits):
                if n - 1 not in order:
                    order.append(n - 1)
                new = order.index(n - 1) + 1
                if new not in numbers:
                    numbers.append(new)
            else:
                invented.append(f"K{n}")
        if not numbers:
            return ""
        return f"[{', '.join(str(x) for x in numbers)}]"

    text = _CITATION_GROUP.sub(repl, answer)
    text = _ADJACENT.sub(_merge_adjacent, text)          # [1][2] → [1, 2]
    text = re.sub(r"[ \t]+([.,;:!?])", r"\1", text)      # silinen etiketin bıraktığı boşluk
    text = re.sub(r"[ \t]{2,}", " ", text).strip()
    return Citations(answer=text, sources=[hits[i] for i in order], invented=invented)


def source_dict(hit: SearchHit) -> dict:
    it = hit.item
    return {"chunk_id": it.key, "doc_title": it.doc_title, "section": it.section, "source_file": it.source_file}
