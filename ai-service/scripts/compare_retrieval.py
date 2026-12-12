"""Arama yöntemlerini karşılaştırır: sadece vektör, sadece BM25, hibrit (RRF).

Her soru için doğru chunk bilindiği için şu metrikler hesaplanır:
  - Hit@1: doğru chunk birinci sırada mı?
  - Hit@4: doğru chunk ilk 4'te mi? (top_k = 4 olduğu için modele gidip gitmediği)
  - MRR (Mean Reciprocal Rank): 1/sıra ortalaması; 1. sırada 1, 2. sırada 0,5, bulunamazsa 0.
Bilgi tabanında cevabı OLMAYAN sorular için de en iyi kosinüs benzerliği gösterilir (eşik ayarı için).

Çalıştırma (ai-service klasöründe, Ollama açıkken):
  python scripts/compare_retrieval.py                     # vektörleri hesaplar
  python scripts/compare_retrieval.py --vectors x.json    # önceden hesaplanmış vektörleri kullanır
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from app.ollama_client import OllamaClient  # noqa: E402
from app.retrieval import Retriever, SearchItem  # noqa: E402

# (soru, doğru chunk) — doğru chunk'ı bilgi tabanındaki metne bakarak belirledik
ANSWERABLE = [
    ("Ekranda E03 yazıyor, ne yapmalıyım?", "SJV-KB-07#04"),
    ("E05 hatası alıyorum", "SJV-KB-07#06"),
    ("Kartımı kaybettim, ne yapmalıyım?", "SJV-KB-08#03"),
    ("Ek RFID kart kaç para?", "SJV-KB-08#01"),
    ("Arabayı şarjdan sonra bırakırsam para öder miyim?", "SJV-KB-02#03"),
    ("DC şarjın kWh fiyatı ne kadar?", "SJV-KB-02#02"),
    ("ŞarjovaPlus aylık ücreti nedir?", "SJV-KB-03#02"),
    ("Aboneliğimi iptal edersem kalan günlerin parası iade edilir mi?", "SJV-KB-03#03"),
    ("Karttan neden 250 TL çekildi?", "SJV-KB-04#02"),
    ("Ücrete ne kadar süre içinde itiraz edebilirim?", "SJV-KB-05#01"),
    ("Rezervasyona gitmezsem ceza var mı?", "SJV-KB-10#03"),
    ("Hesabımı nasıl silerim?", "SJV-KB-11#04"),
    ("Tesla ile şarj edebilir miyim?", "SJV-KB-09#02"),
    ("CHAdeMO hangi istasyonlarda var?", "SJV-KB-09#01"),
    ("Akşam saatlerinde hızlı şarjda süre sınırı var mı?", "SJV-KB-12#02"),
    ("Yağmur yağarken şarj etmek güvenli mi?", "SJV-KB-12#04"),
    ("Kablo takılı olduğu halde istasyon kabloyu görmüyor", "SJV-KB-07#02"),
    ("Müşteri hizmetlerine nasıl ulaşırım?", "SJV-KB-01#02"),
]
UNANSWERABLE = [
    "Hidrojen istasyonunuz var mı?",
    "İstasyonlarda kahve satılıyor mu?",
    "Bugün hava nasıl olacak?",
    "Elektrikli scooter şarj edebilir miyim?",
]
MODES = ["vector", "bm25", "hybrid"]


async def load(vectors_path: str | None):
    chunks = json.load(open(BASE / "data" / "chunks.json", encoding="utf-8"))
    ollama = OllamaClient()
    if vectors_path:
        vectors = json.load(open(vectors_path))["vectors"]
    else:
        vectors = await ollama.embed([c["embed_text"] for c in chunks], "bge-m3")
    items = [SearchItem(key=c["chunk_id"], kind="chunk", doc_title=c["doc_title"], section=c["section"],
                        source_file=c["source_file"], page=c["page"], text=c["text"], search_text=c["embed_text"])
             for c in chunks]
    return Retriever(items, vectors), ollama


async def main(vectors_path: str | None) -> None:
    retriever, ollama = await load(vectors_path)
    queries = [q for q, _ in ANSWERABLE] + UNANSWERABLE
    qvecs = dict(zip(queries, await ollama.embed(queries, "bge-m3")))
    await ollama.close()

    stats = {m: {"hit1": 0, "hit4": 0, "rr": 0.0} for m in MODES}
    print(f"{'Soru':<62} {'Doğru':<14} " + " ".join(f"{m:>7}" for m in MODES))
    for q, expected in ANSWERABLE:
        ranks = []
        for m in MODES:
            hits = retriever.search_with_vector(q, qvecs[q], mode=m, top_k=20).hits
            keys = [h.item.key for h in hits]
            rank = keys.index(expected) + 1 if expected in keys else None
            ranks.append(rank)
            stats[m]["hit1"] += rank == 1
            stats[m]["hit4"] += rank is not None and rank <= 4
            stats[m]["rr"] += 1 / rank if rank else 0
        cells = " ".join(f"{(str(r) if r else '-'):>7}" for r in ranks)
        print(f"{q[:61]:<62} {expected:<14} {cells}")

    n = len(ANSWERABLE)
    print("\nSıra = doğru chunk'ın kaçıncı geldiği ( - : ilk 20'de yok)\n")
    print(f"{'Metrik':<10}" + "".join(f"{m:>10}" for m in MODES))
    for label, key in [("Hit@1", "hit1"), ("Hit@4", "hit4")]:
        print(f"{label:<10}" + "".join(f"{stats[m][key] / n:>10.0%}" for m in MODES))
    print(f"{'MRR':<10}" + "".join(f"{stats[m]['rr'] / n:>10.3f}" for m in MODES))

    best = [retriever.search_with_vector(q, qvecs[q], mode="vector", top_k=1).best_vector_score for q, _ in ANSWERABLE]
    print(f"\nCevabı OLAN sorularda en iyi kosinüs: min {min(best):.3f}, ortalama {sum(best) / len(best):.3f}")
    print("Cevabı OLMAYAN sorularda en iyi kosinüs:")
    for q in UNANSWERABLE:
        r = retriever.search_with_vector(q, qvecs[q], mode="vector", top_k=1)
        print(f"  {r.best_vector_score:.3f}  {q}  → {r.hits[0].item.key} {r.hits[0].item.section}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--vectors", help="Önceden hesaplanmış vektör dosyası (JSON: {vectors: [...]})")
    asyncio.run(main(parser.parse_args().vectors))
