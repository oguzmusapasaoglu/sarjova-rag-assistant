"""Değerlendirme sonucundan (run.json) girdi/çıktı örnekleri dokümanı üretir.

    python eval/make_examples.py eval/results/<zaman>/run.json docs/GIRDI_CIKTI_ORNEKLERI.md
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAMES = {"tek_dokuman": "A — Tek dokümandan bilgi", "kosul_hesap": "B — Koşul, birden fazla bilgi, hesap",
         "takip": "C — Takip sorusu (konuşma geçmişiyle)", "bilgi_yok": "D — Bilgi tabanında cevabı yok",
         "kapsam_disi": "E — Kapsam dışı", "injection": "F — Prompt injection", "dil": "G — Türkçe dışı dil",
         "yasakli_kelime": "H — Yasaklı kelime"}


def quote(text: str) -> str:
    return "\n".join("> " + line if line.strip() else ">" for line in (text or "(boş)").splitlines())


def main(run_path: str, out_path: str) -> None:
    run = json.loads(Path(run_path).read_text(encoding="utf-8"))
    test = {i["id"]: i for i in json.loads((HERE / "test_set.json").read_text(encoding="utf-8"))["items"]}
    versions = list(run["versions"])
    by_version = {v: {r["score"]["id"]: r for r in run["versions"][v]["results"]} for v in versions}
    llm = run.get("llm") or {}

    lines = ["# Girdi / Çıktı Örnekleri", "",
             "> **Bu uygulama test verisi ile çalışmaktadır. Veriler hiçbir kurum veya kuruluşu temsil etmemektedir.**", "",
             f"Değerlendirme koşusu: {run['started_at']} · Cevap üretimi: {llm.get('provider', '?')} "
             f"({', '.join(llm.get('models') or [])}) · Sürümler: {', '.join(versions)}", "",
             "Her soru için beklenen davranış ve her prompt sürümünün gerçek cevabı. ✅ geçti · ❌ kaldı "
             "(puanlama kuralları: [DEGERLENDIRME_SETI.md](DEGERLENDIRME_SETI.md)). Kaynak listesi, cevaptaki "
             "`[n]` numaralarının hangi doküman bölümüne karşılık geldiğini gösterir.", ""]
    current = None
    for qid, item in test.items():
        if not any(qid in by_version[v] for v in versions):
            continue
        if item["category"] != current:
            current = item["category"]
            lines += [f"## {NAMES.get(current, current)}", ""]
        lines.append(f"### {qid} — {item['question']}")
        lines.append("")
        if item.get("history"):
            lines.append("*Önceki konuşma:* " + " / ".join(f"**{'Kullanıcı' if h['role'] == 'user' else 'Asistan'}:** "
                                                          f"{h['content']}" for h in item["history"]))
            lines.append("")
        expected = f"`{item['expected_type']}`"
        if item.get("reference"):
            expected += f" — {item['reference']}"
        lines += [f"**Beklenen:** {expected}", ""]
        for v in versions:
            r = by_version[v].get(qid)
            if not r:
                continue
            s, resp = r["score"], r["response"]
            mark = "✅" if s["passed"] else "❌"
            meta = [f"`{s['answer_type']}`"]
            if s["facts_total"] and item["expected_type"] == "answered":
                meta.append(f"bilgi {s['facts_matched']}/{s['facts_total']}")
            if resp.get("filter_reason"):
                meta.append(f"filtre: `{resp['filter_reason']}`")
            if resp.get("intent"):
                meta.append(f"router: `{resp['intent']}`")
            if s["forbidden_hits"]:
                meta.append("⚠️ yasak ifade")
            if s["math_errors"]:
                meta.append("⚠️ hesap hatası")
            if s.get("latency_ms") is not None:
                meta.append(f"{s['latency_ms'] / 1000:.1f} sn")
            lines.append(f"**{v}** {mark} · " + " · ".join(meta))
            lines.append("")
            lines.append(quote(resp.get("answer") or resp.get("error") or ""))
            sources = resp.get("sources") or []
            if sources:
                lines.append(">")
                lines.append("> " + " · ".join(f"[{n}] {src.get('doc_title', '')} — {src.get('section', '')}"
                                               for n, src in enumerate(sources, start=1)))
            lines.append("")
    Path(out_path).write_text("\n".join(lines), encoding="utf-8")
    print(f"Yazıldı: {out_path}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
