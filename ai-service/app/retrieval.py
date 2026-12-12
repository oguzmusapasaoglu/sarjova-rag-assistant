"""Arama (retrieval) — Adım 3.

RAG'in "R"si: soruya en alakalı chunk'ları bulup modele vermek. Model sadece ona verdiğimiz chunk'ları
görür; yanlış chunk gelirse en iyi prompt bile doğru cevap veremez.

Üç yöntem:
  1. Vektör araması — anlam benzerliği. Soru ve chunk'lar embedding'e çevrilir; kosinüs benzerliği
     yüksek olanlar gelir. Eş anlamlıları yakalar ("kartımı kaybettim" ↔ "kayıp kart"), ama kesin
     terimlerde (E03 / E04) kaçırabilir.
  2. BM25 — kelime eşleşmesi. Nadir kelimelere (E03, RFID, CHAdeMO) yüksek puan verir. Kesin terimleri
     yakalar, ama eş anlamlıları bilmez.
  3. Hibrit — ikisini RRF (Reciprocal Rank Fusion) ile birleştirir. Puan ölçekleri farklı olduğu için
     puana değil SIRAYA bakar: her sonuç 1/(60 + sıra) puan alır, iki listedeki puanlar toplanır.

Benzerlik eşiği: En iyi vektör sonucunun kosinüs benzerliği eşiğin altındaysa hiç sonuç dönülmez;
çağıran taraf modeli çağırmadan "bilgi bulamadım" der. Eşik kosinüs üzerinden tanımlı olduğu için
sadece-BM25 modunda uygulanmaz.
"""
from __future__ import annotations

import math
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Awaitable, Callable

import numpy as np

from .text_utils import tokenize

RRF_K = 60                 # RRF sabiti; literatürdeki standart değer
MIN_CANDIDATES = 20        # hibritte her yöntemden en az kaç aday alınacağı

FAQ_DOC_TITLE = "Manuel SSS"


@dataclass(frozen=True)
class SearchItem:
    """Aranabilir bir kayıt: doküman chunk'ı veya manuel SSS."""

    key: str                 # SJV-KB-02#03 veya SSS#963307
    kind: str                # chunk | faq
    doc_title: str
    section: str
    source_file: str
    page: int
    text: str                # modele bağlam olarak verilecek metin
    search_text: str         # BM25'in aradığı metin (doküman/bölüm başlığı dahil)


@dataclass
class SearchHit:
    item: SearchItem
    score: float                         # nihai skor (moda göre: RRF, kosinüs veya BM25)
    vector_score: float | None = None    # kosinüs benzerliği
    vector_rank: int | None = None       # vektör listesindeki sırası (1'den başlar)
    bm25_score: float | None = None
    bm25_rank: int | None = None


@dataclass
class SearchResult:
    hits: list[SearchHit]
    mode: str                            # gerçekte kullanılan mod
    best_vector_score: float | None = None
    below_threshold: bool = False        # eşik yüzünden sonuçlar atıldı mı
    degraded: str | None = None          # ör. Ollama hatası yüzünden sadece BM25 kullanıldıysa sebebi
    embed_ms: int | None = None
    search_ms: int | None = None
    candidates: list[SearchHit] = field(default_factory=list)  # eşikten önceki sonuçlar (teşhis için)


# ---------------------------------------------------------------------------
# Vektör indeksi
# ---------------------------------------------------------------------------
class VectorIndex:
    """Embedding'leri tek bir numpy matrisinde tutar. Arama tek bir matris çarpımıdır.

    Vektörler birim uzunlukta (normalize) olduğu için kosinüs benzerliği = iç çarpım.
    55 chunk × 1024 boyut ≈ 225 KB; arama 1 ms'nin altında sürer.
    """

    def __init__(self, vectors: list[list[float] | None]):
        self._ids = [i for i, v in enumerate(vectors) if v]           # embedding'i olan kayıtların sırası
        if self._ids:
            m = np.asarray([vectors[i] for i in self._ids], dtype=np.float32)
            norms = np.linalg.norm(m, axis=1, keepdims=True)
            norms[norms == 0] = 1.0
            self._matrix = m / norms
        else:
            self._matrix = np.zeros((0, 0), dtype=np.float32)

    @property
    def size(self) -> int:
        return len(self._ids)

    @property
    def dimension(self) -> int | None:
        return self._matrix.shape[1] if self._ids else None

    def search(self, query_vector: list[float], limit: int) -> list[tuple[int, float]]:
        """(kayıt sırası, kosinüs benzerliği) listesi, büyükten küçüğe."""
        if not self._ids or limit <= 0:
            return []
        q = np.asarray(query_vector, dtype=np.float32)
        if q.shape[0] != self._matrix.shape[1]:
            raise ValueError(f"Soru vektörü {q.shape[0]} boyutlu, indeks {self._matrix.shape[1]} boyutlu.")
        n = np.linalg.norm(q)
        if n == 0:
            return []
        scores = self._matrix @ (q / n)
        order = np.argsort(-scores)[:limit]
        return [(self._ids[i], float(scores[i])) for i in order]


# ---------------------------------------------------------------------------
# BM25 indeksi
# ---------------------------------------------------------------------------
class BM25Index:
    """Okapi BM25. Bir kelimenin bir dokümandaki önemi:
         IDF(kelime) × (tf × (k1 + 1)) / (tf + k1 × (1 − b + b × uzunluk / ortalama_uzunluk))
    - IDF: kelime az dokümanda geçiyorsa yüksek (E03), her yerde geçiyorsa düşük (şarj).
    - tf: kelimenin dokümanda kaç kez geçtiği; k1 doygunluğu ayarlar (10 kez geçmesi 10 kat puan değildir).
    - b: uzun dokümanların kelime sayısından haksız avantaj almasını dengeler.
    """

    def __init__(self, texts: list[str], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self._docs = [Counter(tokenize(t)) for t in texts]
        self._lengths = [sum(d.values()) for d in self._docs]
        self._avg_len = (sum(self._lengths) / len(self._lengths)) if self._docs else 0.0
        df = Counter(term for d in self._docs for term in d)
        n = len(self._docs)
        self._idf = {term: math.log(1 + (n - f + 0.5) / (f + 0.5)) for term, f in df.items()}

    def search(self, query: str, limit: int) -> list[tuple[int, float]]:
        """(kayıt sırası, BM25 skoru) listesi, büyükten küçüğe. Hiç kelime eşleşmeyen kayıtlar dönmez."""
        terms = [t for t in set(tokenize(query)) if t in self._idf]
        if not terms or limit <= 0:
            return []
        scores: list[tuple[int, float]] = []
        for i, doc in enumerate(self._docs):
            s = 0.0
            for t in terms:
                tf = doc.get(t, 0)
                if tf:
                    denom = tf + self.k1 * (1 - self.b + self.b * self._lengths[i] / (self._avg_len or 1))
                    s += self._idf[t] * tf * (self.k1 + 1) / denom
            if s > 0:
                scores.append((i, s))
        scores.sort(key=lambda x: -x[1])
        return scores[:limit]


# ---------------------------------------------------------------------------
# Hibrit arama
# ---------------------------------------------------------------------------
def rrf(ranked_lists: list[list[int]], k: int = RRF_K) -> dict[int, float]:
    """Reciprocal Rank Fusion: her listedeki sıraya göre 1/(k + sıra) puan verir ve toplar."""
    fused: dict[int, float] = {}
    for ranked in ranked_lists:
        for rank, idx in enumerate(ranked, start=1):
            fused[idx] = fused.get(idx, 0.0) + 1.0 / (k + rank)
    return fused


class Retriever:
    """Chunk'lar ve SSS'ler için hem vektör hem BM25 indeksini tutar."""

    def __init__(self, items: list[SearchItem], vectors: list[list[float] | None]):
        if len(items) != len(vectors):
            raise ValueError("items ve vectors aynı uzunlukta olmalı")
        self.items = items
        self.vector_index = VectorIndex(vectors)
        self.bm25_index = BM25Index([it.search_text for it in items])

    def search_with_vector(
        self,
        query: str,
        query_vector: list[float] | None,
        mode: str = "hybrid",
        top_k: int = 4,
        threshold: float = 0.0,
    ) -> SearchResult:
        """Soru vektörü önceden hesaplanmış olarak arama yapar (senkron; testlerde doğrudan kullanılır).

        query_vector None ise (ör. Ollama'ya ulaşılamadı) vektör gerektiren modlar BM25'e düşer.
        """
        started = time.perf_counter()
        mode = mode if mode in ("hybrid", "vector", "bm25") else "hybrid"
        degraded = None
        if mode != "bm25" and (query_vector is None or self.vector_index.size == 0):
            # Önce indeksin boş olup olmadığına bak: boşsa soru vektörü zaten bilerek hesaplanmamıştır
            degraded = "vektör indeksi boş" if self.vector_index.size == 0 else "soru vektörü yok"
            mode = "bm25"

        pool = max(top_k * 4, MIN_CANDIDATES)
        vec = self.vector_index.search(query_vector, pool) if mode in ("hybrid", "vector") else []
        bm = self.bm25_index.search(query, pool) if mode in ("hybrid", "bm25") else []

        vec_info = {idx: (score, rank) for rank, (idx, score) in enumerate(vec, start=1)}
        bm_info = {idx: (score, rank) for rank, (idx, score) in enumerate(bm, start=1)}

        if mode == "hybrid":
            fused = rrf([[i for i, _ in vec], [i for i, _ in bm]])
            order = sorted(fused, key=lambda i: -fused[i])
            final = {i: fused[i] for i in order}
        elif mode == "vector":
            order, final = [i for i, _ in vec], {i: s for i, s in vec}
        else:
            order, final = [i for i, _ in bm], {i: s for i, s in bm}

        hits = [
            SearchHit(
                item=self.items[i],
                score=final[i],
                vector_score=vec_info.get(i, (None, None))[0],
                vector_rank=vec_info.get(i, (None, None))[1],
                bm25_score=bm_info.get(i, (None, None))[0],
                bm25_rank=bm_info.get(i, (None, None))[1],
            )
            for i in order[:top_k]
        ]

        best_vector = vec[0][1] if vec else None
        below = bool(threshold > 0 and mode in ("hybrid", "vector") and best_vector is not None
                     and best_vector < threshold)
        return SearchResult(
            hits=[] if below else hits,
            mode=mode,
            best_vector_score=best_vector,
            below_threshold=below,
            degraded=degraded,
            search_ms=int((time.perf_counter() - started) * 1000),
            candidates=hits,
        )

    async def search(
        self,
        query: str,
        embed: Callable[[str], Awaitable[list[float]]],
        mode: str = "hybrid",
        top_k: int = 4,
        threshold: float = 0.0,
    ) -> SearchResult:
        """Soru vektörünü `embed` ile hesaplayıp arar. Embedding hata verirse BM25 ile devam eder."""
        query_vector, error, embed_ms = None, None, None
        if mode != "bm25" and self.vector_index.size > 0:
            started = time.perf_counter()
            try:
                query_vector = await embed(query)
            except Exception as ex:  # noqa: BLE001 — arama hiç durmasın, BM25 ile devam
                error = f"embedding hatası: {ex}"
            embed_ms = int((time.perf_counter() - started) * 1000)

        result = self.search_with_vector(query, query_vector, mode, top_k, threshold)
        result.embed_ms = embed_ms
        if error:
            result.degraded = error
        return result


def build_items(snapshot) -> tuple[list[SearchItem], list[list[float] | None]]:
    """Snapshot'taki chunk ve SSS'leri aranabilir kayıtlara çevirir."""
    items: list[SearchItem] = []
    vectors: list[list[float] | None] = []
    for c in snapshot.chunks:
        items.append(SearchItem(
            key=c.chunk_id, kind="chunk", doc_title=c.doc_title, section=c.section,
            source_file=c.source_file, page=c.page, text=c.text,
            search_text=c.embed_text or f"{c.doc_title}\n{c.section}\n{c.text}",
        ))
        vectors.append(c.embedding)
    for f in snapshot.faqs:
        items.append(SearchItem(
            key=f.chunk_id, kind="faq", doc_title=FAQ_DOC_TITLE, section=f.question,
            source_file="", page=0, text=f"Soru: {f.question}\nCevap: {f.answer}",
            search_text=f.embed_text or f"Sıkça Sorulan Soru: {f.question}\nCevap: {f.answer}",
        ))
        vectors.append(f.embedding)
    return items, vectors
