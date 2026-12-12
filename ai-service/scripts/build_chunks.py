"""Bilgi tabanındaki PDF'lerden chunk'ları çıkarır.

Çıktılar:
  data/chunks.json         -> uygulamanın kullanacağı chunk listesi
  data/chunks_onizleme.md  -> insan için okunabilir önizleme (rapora da eklenebilir)

Çalıştırma (ai-service klasöründe):
  python scripts/build_chunks.py
"""
import json
import statistics
import sys
from collections import Counter
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from app.ingest import load_knowledge_base  # noqa: E402

KB_DIR = BASE / "knowledge_base"
OUT_DIR = BASE / "data"
MAX_CHARS = 900


def main() -> None:
    chunks = load_knowledge_base(KB_DIR, MAX_CHARS)
    OUT_DIR.mkdir(exist_ok=True)

    (OUT_DIR / "chunks.json").write_text(
        json.dumps([c.to_dict() for c in chunks], ensure_ascii=False, indent=2), encoding="utf-8"
    )

    lengths = [c.char_count for c in chunks]
    per_doc = Counter(c.doc_id for c in chunks)

    md = ["# Chunk Önizlemesi", ""]
    md.append(f"- Doküman sayısı: {len(per_doc)}")
    md.append(f"- Chunk sayısı: {len(chunks)}")
    md.append(f"- Chunk uzunluğu (karakter): min {min(lengths)}, ortalama {statistics.mean(lengths):.0f}, maks {max(lengths)}")
    md.append(f"- Strateji: başlık bazlı, maks {MAX_CHARS} karakter, gerekirse paragraf sınırından bölme + overlap")
    md.append("")
    md.append("| Chunk ID | Doküman | Bölüm | Karakter |")
    md.append("|---|---|---|---|")
    for c in chunks:
        md.append(f"| {c.chunk_id} | {c.doc_title} | {c.section} | {c.char_count} |")
    md.append("")
    md.append("## Chunk içerikleri (embedding'e giden metin)")
    for c in chunks:
        md.append("")
        md.append(f"### {c.chunk_id} — {c.section}")
        md.append(f"Kaynak: `{c.source_file}`, sayfa {c.page}")
        md.append("")
        md.append("```text")
        md.append(c.embed_text)
        md.append("```")
    (OUT_DIR / "chunks_onizleme.md").write_text("\n".join(md) + "\n", encoding="utf-8")

    print(f"{len(chunks)} chunk üretildi -> {OUT_DIR / 'chunks.json'}")
    for doc, n in sorted(per_doc.items()):
        print(f"  {doc}: {n} chunk")
    print(f"Uzunluk: min {min(lengths)}, ort {statistics.mean(lengths):.0f}, maks {max(lengths)}")


if __name__ == "__main__":
    main()
