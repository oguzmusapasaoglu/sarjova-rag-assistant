"""PDF bilgi tabanını okuyup chunk'lara ayırır.

Akış:
  PDF  ->  satırlar (font boyutu, konum)  ->  bloklar (başlık / paragraf / madde / tablo)
       ->  bölümler (her "##" başlığı bir bölüm)  ->  chunk'lar

Chunk stratejisi: BAŞLIK BAZLI (structure-aware) chunking.
  - Dokümanlar zaten konu başlıklarına ayrılmış; her başlık tek bir konuyu anlatıyor.
    Sabit karakter sayısıyla bölmek (ör. her 500 karakter) bir kuralı ortasından keserdi.
  - Her chunk'ın başına "Doküman / Bölüm" bilgisi eklenir (contextual header).
    Böylece "dakikası 3 TL" gibi bir cümle, hangi dokümana ve konuya ait olduğunu taşır.
  - Tablolar satır satır "Sütun: değer" cümlelerine çevrilir; embedding modeli
    "AC 22 kW'a kadar 8,90" gibi bağlamsız dizilerden daha iyi anlam çıkarır.
  - Bir bölüm `max_chars` sınırını aşarsa paragraf sınırlarından bölünür ve
    bir önceki paragraf tekrar eklenir (overlap).
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

import pdfplumber

# Doküman tasarımındaki font boyutları (tools/build_kb_docs.js ile uyumlu)
TITLE_MIN_SIZE = 18.0      # Doküman başlığı: 20 pt
HEADING_MIN_SIZE = 13.5    # Bölüm başlığı: 14 pt
MARGIN_PT = 60             # Üst/alt bilgi alanı (sayfa kenarından bu kadar pt içi atlanır)


@dataclass
class Chunk:
    chunk_id: str             # ör. SJV-KB-02#03
    doc_id: str               # ör. SJV-KB-02
    source_file: str          # ör. 02_tarifeler.pdf
    doc_title: str
    section: str
    page: int
    text: str                 # Saf içerik (LLM'e bağlam olarak gider)
    embed_text: str           # Başlık bilgisi eklenmiş metin (embedding ve arama için)
    char_count: int = 0
    metadata: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------------------
# 1) PDF -> bloklar
# ---------------------------------------------------------------------------
NOTICE_RGB = (0x92 / 255, 0x40 / 255, 0x0E / 255)  # tools/build_kb_docs.js içindeki uyarı rengi


def _is_notice_color(color) -> bool:
    if not color or len(color) != 3:
        return False
    return all(abs(a - b) < 0.02 for a, b in zip(color, NOTICE_RGB))


def _in_bbox(line: dict, bbox: tuple) -> bool:
    x0, top, x1, bottom = bbox
    return line["top"] >= top - 1 and line["bottom"] <= bottom + 1


def _table_to_sentences(rows: list[list[str]]) -> list[str]:
    """[['Tip','Fiyat'],['AC','8,90']] -> ['Tip: AC; Fiyat: 8,90']"""
    header = [(h or "").strip() for h in rows[0]]
    out = []
    for r in rows[1:]:
        cells = [(c or "").replace("\n", " ").strip() for c in r]
        out.append("; ".join(f"{h}: {c}" for h, c in zip(header, cells) if c))
    return out


def extract_blocks(pdf_path: Path) -> tuple[dict, list[dict]]:
    """PDF'i okuyup doküman bilgisi (meta) ve sıralı blok listesi döndürür.

    Blok tipleri: title, heading, para, bullet, table
    """
    meta: dict = {}
    blocks: list[dict] = []

    with pdfplumber.open(pdf_path) as pdf:
        for page_no, page in enumerate(pdf.pages, start=1):
            tables = page.find_tables()
            table_bboxes = [t.bbox for t in tables]
            pending_tables = list(zip(table_bboxes, [t.extract() for t in tables]))

            prev_bottom = None
            for line in page.extract_text_lines(return_chars=True):
                # Üst bilgi (logo, doküman no) ve alt bilgi (sayfa no) atlanır
                if line["top"] < MARGIN_PT or line["bottom"] > page.height - MARGIN_PT:
                    continue

                # Tablo alanındaki satırlar: tabloyu bir kez, ilk satırında ekle
                tbl_idx = next((i for i, (bb, _) in enumerate(pending_tables) if _in_bbox(line, bb)), None)
                if tbl_idx is not None:
                    _, rows = pending_tables.pop(tbl_idx)
                    first_cell = (rows[0][0] or "") if rows and rows[0] else ""
                    if first_cell.startswith("TEST VERİSİ"):
                        # Uyarı kutusu: insan okuyucu içindir, arama sonuçlarını kirletmesin diye
                        # chunk'a alınmaz; bunun yerine her chunk'ın metadata'sına işaret düşülür.
                        meta["test_verisi"] = True
                    elif "Doküman No" not in meta and first_cell.startswith("Doküman No"):
                        # İlk tablo künye tablosudur: chunk değil, metadata olur
                        meta.update(dict(zip(rows[0], rows[1])))
                    else:
                        blocks.append({"type": "table", "rows": rows, "page": page_no})
                    prev_bottom = None
                    continue
                if any(_in_bbox(line, bb) for bb in table_bboxes):
                    continue  # tablonun diğer satırları

                size = line["chars"][0]["size"]
                text = line["text"].strip()

                # "TEST VERİSİ" uyarı kutusu: koyu turuncu yazı rengiyle tanınır (#92400E).
                # İnsan okuyucu içindir; arama sonuçlarını kirletmesin diye chunk'a alınmaz,
                # bunun yerine her chunk'ın metadata'sına test_verisi=True yazılır.
                if _is_notice_color(line["chars"][0].get("non_stroking_color")):
                    meta["test_verisi"] = True
                    continue
                if size >= TITLE_MIN_SIZE:
                    blocks.append({"type": "title", "text": text, "page": page_no})
                elif size >= HEADING_MIN_SIZE:
                    blocks.append({"type": "heading", "text": text, "page": page_no})
                elif text.startswith("•"):
                    blocks.append({"type": "bullet", "text": text.lstrip("• ").strip(), "page": page_no})
                elif re.match(r"^\d+\.\s", text) and blocks:
                    blocks.append({"type": "bullet", "text": text, "page": page_no})
                else:
                    # Satır mı devam ediyor, yeni paragraf mı? Satırlar arası boşluğa bak.
                    gap = (line["top"] - prev_bottom) if prev_bottom is not None else 999
                    last = blocks[-1] if blocks else None
                    if last and last["type"] in ("para", "bullet") and gap < size * 0.8:
                        last["text"] += " " + text   # aynı paragrafın devamı
                    else:
                        blocks.append({"type": "para", "text": text, "page": page_no})
                prev_bottom = line["bottom"]

    return meta, blocks


# ---------------------------------------------------------------------------
# 2) Bloklar -> bölümler -> chunk'lar
# ---------------------------------------------------------------------------
def _block_to_text(b: dict) -> str:
    if b["type"] == "bullet":
        return b["text"] if re.match(r"^\d+\.", b["text"]) else f"- {b['text']}"
    if b["type"] == "table":
        return "\n".join(f"- {s}" for s in _table_to_sentences(b["rows"]))
    return b["text"]


def _split_long(paragraphs: list[str], max_chars: int) -> list[str]:
    """Uzun bölümü paragraf sınırından böler; her parçaya bir önceki paragrafı ekler (overlap)."""
    parts, current = [], []
    for p in paragraphs:
        if current and len("\n".join(current + [p])) > max_chars:
            parts.append("\n".join(current))
            current = [current[-1]]  # overlap: son paragrafı yeni parçaya taşı
        current.append(p)
    if current:
        parts.append("\n".join(current))
    return parts


def chunk_pdf(pdf_path: Path, max_chars: int = 900) -> list[Chunk]:
    meta, blocks = extract_blocks(pdf_path)
    doc_title = next((b["text"] for b in blocks if b["type"] == "title"), pdf_path.stem)
    doc_id = meta.get("Doküman No", pdf_path.stem)

    # Bölümlere ayır. İlk başlıktan önceki metin "Genel" bölümü olur.
    sections: list[tuple[str, int, list[str]]] = []
    current_name, current_page, current_paras = "Genel", 1, []
    for b in blocks:
        if b["type"] == "title":
            continue
        if b["type"] == "heading":
            if current_paras:
                sections.append((current_name, current_page, current_paras))
            current_name, current_page, current_paras = b["text"], b["page"], []
        else:
            current_paras.append(_block_to_text(b))
    if current_paras:
        sections.append((current_name, current_page, current_paras))

    chunks: list[Chunk] = []
    for name, page, paras in sections:
        for part in _split_long(paras, max_chars):
            n = len(chunks) + 1
            header = f"Doküman: {doc_title} ({doc_id})\nBölüm: {name}"
            chunks.append(Chunk(
                chunk_id=f"{doc_id}#{n:02d}",
                doc_id=doc_id,
                source_file=pdf_path.name,
                doc_title=doc_title,
                section=name,
                page=page,
                text=part,
                embed_text=f"{header}\n\n{part}",
                char_count=len(part),
                metadata={
                    "surum": meta.get("Sürüm"),
                    "yururluk": meta.get("Yürürlük Tarihi"),
                    "sorumlu_birim": meta.get("Sorumlu Birim"),
                    "test_verisi": meta.get("test_verisi", False),
                },
            ))
    return chunks


def load_knowledge_base(kb_dir: Path, max_chars: int = 900) -> list[Chunk]:
    chunks: list[Chunk] = []
    for pdf in sorted(Path(kb_dir).glob("*.pdf")):
        chunks.extend(chunk_pdf(pdf, max_chars))
    return chunks
