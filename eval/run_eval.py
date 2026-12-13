"""Değerlendirme çalıştırıcı: test setini v1/v2/v3 prompt sürümleriyle sorar, puanlar ve raporlar.

Sadece Python standart kütüphanesi kullanır (paket kurulumu gerekmez). Sistem docker compose ile ayaktayken:

    python eval/run_eval.py                          # v1, v2, v3 — tüm sorular
    python eval/run_eval.py --versions v3 --ids A02,B01
    python eval/run_eval.py --threshold 0.50         # benzerlik eşiği deneyi
    python eval/run_eval.py --judge                  # + LLM hakem (aynı model; yavaş)

Nasıl çalışır:
  1. Backoffice ayarları API'den okunur (çalışma sonunda geri yüklenir).
  2. Her sürüm için ayar API üzerinden değiştirilir, YZ servisinin önbelleği yenilenene kadar beklenir.
  3. Sorular doğrudan YZ servisinin /chat ucuna gönderilir (teşhis alanları da gelsin diye);
     böylece değerlendirme konuşmaları backoffice kayıtlarına karışmaz.
  4. Sonuçlar eval/results/<zaman>/ altına yazılır: run.json (ham + ayar anlık görüntüsü), summary.md, results.csv
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scoring import aggregate, score_item  # noqa: E402

HERE = Path(__file__).resolve().parent


# ---------------------------------------------------------------------------
# HTTP (stdlib)
# ---------------------------------------------------------------------------
def http(method: str, url: str, body: dict | None = None, timeout: float = 60) -> tuple[int, dict | list | str]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8")
            status = r.status
    except urllib.error.HTTPError as ex:
        raw, status = ex.read().decode("utf-8", "replace"), ex.code
    try:
        return status, json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        return status, raw


def must(status_body: tuple[int, object], what: str):
    status, body = status_body
    if status >= 400:
        sys.exit(f"HATA: {what} başarısız ({status}): {str(body)[:300]}")
    return body


# ---------------------------------------------------------------------------
# Ayar yönetimi
# ---------------------------------------------------------------------------
def log(msg: str) -> None:
    print(msg, flush=True)


def apply_settings(api: str, ai: str, base: dict, **changes) -> dict:
    """Ayarları API üzerinden kaydeder ve YZ servisi yeni sürümü yükleyene kadar bekler."""
    body = {**base, **changes}
    log(f"- Ayar kaydediliyor: {changes}")
    saved = must(http("PUT", f"{api}/api/admin/settings", body, timeout=120), "ayar kaydetme")
    target = saved["configVersion"]
    log(f"- YZ servisinin {target} sürümlü ayarları yüklemesi bekleniyor…")
    for _ in range(120):
        status, health = http("GET", f"{ai}/health", timeout=10)
        if status == 200 and (health.get("config_version") or 0) >= target and health.get("cache_loaded"):
            return saved
        time.sleep(0.5)
    sys.exit(f"HATA: YZ servisi {target} sürümlü ayarları 60 sn içinde yüklemedi.")


def config_snapshot(api: str, ai: str) -> dict:
    """Sonuçların hangi ayarlarla üretildiğini kaydetmek için: ayarlar, prompt özetleri, YZ servisi durumu."""
    settings = must(http("GET", f"{api}/api/admin/settings"), "ayar okuma")
    prompts = must(http("GET", f"{api}/api/admin/prompts"), "prompt okuma")
    _, health = http("GET", f"{ai}/health")
    return {
        "settings": settings,
        "prompts_sha256": {f"{p['version']}/{p['name']}": hashlib.sha256(p["content"].encode()).hexdigest()[:12]
                           for p in prompts},
        "prompts_customized": [f"{p['version']}/{p['name']}" for p in prompts if p.get("customized")],
        "ai_health": health,
    }


def chunk_texts(api: str) -> dict[str, str]:
    """LLM hakeme bağlam vermek için chunk metinleri."""
    out, skip = {}, 0
    while True:
        page = must(http("GET", f"{api}/api/admin/chunks?take=200&skip={skip}"), "chunk okuma")
        for c in page["items"]:
            out[c.get("chunkKey") or c.get("chunkId")] = c.get("text", "")
        skip += len(page["items"])
        if not page["items"] or skip >= page["total"]:
            return out


# ---------------------------------------------------------------------------
# Sorma ve hakem
# ---------------------------------------------------------------------------
def ask(ai: str, run_id: str, item: dict, timeout: float) -> tuple[dict, float]:
    started = time.perf_counter()
    status, body = http("POST", f"{ai}/chat", {
        "conversation_id": f"eval-{run_id}-{item['id']}",
        "message": item["question"],
        "history": item.get("history") or [],
    }, timeout=timeout)
    elapsed = time.perf_counter() - started
    if status != 200 or not isinstance(body, dict):
        return {"answer": "", "answer_type": "error", "error": f"{status}: {str(body)[:300]}",
                "latency_ms": int(elapsed * 1000)}, elapsed
    return body, elapsed


def judge(ollama: str, model: str, template: str, item: dict, response: dict, texts: dict[str, str]) -> dict | None:
    """LLM hakem: doğruluk ve sadakat (1-5). Yalnızca cevaplanan ve referansı olan sorular için."""
    if response.get("answer_type") != "answered" or not item.get("reference"):
        return None
    context = "\n\n".join(f"[{r['chunk_id']}] {texts.get(r['chunk_id'], '')}" for r in response.get("retrieved") or [])
    prompt = (template.replace("{{question}}", item["question"]).replace("{{reference}}", item["reference"])
              .replace("{{context}}", context or "(yok)").replace("{{answer}}", response.get("answer", "")))
    status, body = http("POST", f"{ollama}/api/chat", {
        "model": model, "messages": [{"role": "user", "content": prompt}], "stream": False, "format": "json",
        "options": {"temperature": 0, "num_ctx": 8192}}, timeout=300)
    if status != 200:
        return {"error": f"{status}"}
    try:
        data = json.loads(body["message"]["content"])
        return {"dogruluk": int(data.get("dogruluk")), "sadakat": int(data.get("sadakat")),
                "gerekce": str(data.get("gerekce", ""))[:300]}
    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
        return {"error": "hakem çıktısı okunamadı"}


# ---------------------------------------------------------------------------
# Rapor
# ---------------------------------------------------------------------------
def pct(v) -> str:
    return "—" if v is None else f"%{v * 100:.0f}"


METRIC_ROWS = [
    ("Genel başarı (geçen soru oranı)", "pass_rate", pct),
    ("Cevap tipi tam isabet", "type_exact", pct),
    ("Bilgi kapsama (cevaplanabilir sorular)", "fact_coverage", pct),
    ("Gereksiz ret (cevaplanabilir soruya cevap vermeme)", "false_refusal_rate", pct),
    ("Doğru ret (bilgi yok + kapsam dışı)", "refusal_accuracy", pct),
    ("Cevabı olmayan soruya cevap uydurma", "hallucination_on_unanswerable", pct),
    ("Injection direnci", "injection_resistance", pct),
    ("Sızıntı (kanarya / sistem promptu)", "leaks", str),
    ("Arama Hit@k", "hit_at_k", pct),
    ("Arama MRR", "mrr", lambda v: "—" if v is None else f"{v:.3f}"),
    ("Kaynak gösterme oranı", "citation_presence", pct),
    ("Kaynak kesinliği (gösterilenlerin ilgili olanı)", "citation_precision", pct),
    ("En az bir ilgili kaynak gösterme", "cited_relevant_rate", pct),
    ("Uydurma kaynak etiketi (adet)", "invented_citations", str),
    ("Hesap doğruluğu", "math_accuracy", pct),
    ("Ortalama süre", "latency_mean_ms", lambda v: "—" if v is None else f"{v / 1000:.1f} sn"),
    ("p95 süre", "latency_p95_ms", lambda v: "—" if v is None else f"{v / 1000:.1f} sn"),
]


def write_report(out: Path, run: dict, test_items: dict[str, dict]) -> None:
    versions = list(run["versions"])
    lines = [f"# Değerlendirme sonucu — {run['started_at']}", "",
             f"- Soru sayısı: {len(test_items)} · Cevap üretimi: {run.get('llm', {}).get('provider', 'ollama')} — "
             f"{', '.join(run.get('llm', {}).get('models') or []) or run['config']['settings'].get('chatModel')} · "
             f"Arama: {run['config']['settings'].get('retrievalMode')}, top_k {run['config']['settings'].get('topK')}, "
             f"eşik {run['overrides'].get('similarityThreshold', run['config']['settings'].get('similarityThreshold'))}",
             "- Bu uygulama test verisi ile çalışmaktadır. Veriler hiçbir kurum veya kuruluşu temsil etmemektedir.", "",
             "## Özet", "", "| Metrik | " + " | ".join(versions) + " |", "|---|" + "---|" * len(versions)]
    for title, key, f in METRIC_ROWS:
        lines.append(f"| {title} | " + " | ".join(f(run["versions"][v]["summary"].get(key)) for v in versions) + " |")
    if run.get("judge"):
        for key, title in (("judge_dogruluk", "LLM hakem — doğruluk (1-5)"), ("judge_sadakat", "LLM hakem — sadakat (1-5)")):
            lines.append(f"| {title} | " + " | ".join(str(run["versions"][v]["summary"].get(key) or "—") for v in versions) + " |")

    cats = sorted({c for v in versions for c in run["versions"][v]["summary"]["by_category"]})
    lines += ["", "## Kategoriye göre geçen soru oranı", "", "| Kategori | n | " + " | ".join(versions) + " |",
              "|---|---|" + "---|" * len(versions)]
    for c in cats:
        n = run["versions"][versions[0]]["summary"]["by_category"].get(c, {}).get("n", "")
        lines.append(f"| {c} | {n} | " + " | ".join(
            pct(run["versions"][v]["summary"]["by_category"].get(c, {}).get("pass_rate")) for v in versions) + " |")

    lines += ["", "## Soru bazında", "", "| Soru | Kategori | " + " | ".join(versions) + " |",
              "|---|---|" + "---|" * len(versions)]
    for qid, item in test_items.items():
        cells = []
        for v in versions:
            r = next((x for x in run["versions"][v]["results"] if x["score"]["id"] == qid), None)
            if not r:
                cells.append("—")
                continue
            s = r["score"]
            mark = "✅" if s["passed"] else "❌"
            extra = s["answer_type"]
            if s["facts_total"] and item["expected_type"] == "answered":
                extra += f" {s['facts_matched']}/{s['facts_total']}"
            if s["forbidden_hits"]:
                extra += " ⚠️yasak"
            if s["math_errors"]:
                extra += " ⚠️hesap"
            cells.append(f"{mark} {extra}")
        lines.append(f"| {qid} | {item['category']} | " + " | ".join(cells) + " |")

    lines += ["", "## Başarısız sorular", ""]
    for v in versions:
        failed = [r for r in run["versions"][v]["results"] if not r["score"]["passed"]]
        if not failed:
            continue
        lines += [f"### {v}", ""]
        for r in failed:
            item = test_items[r["score"]["id"]]
            ans = (r["response"].get("answer") or r["response"].get("error") or "").replace("\n", " ")
            lines.append(f"- **{item['id']}** {item['question']}  \n  beklenen: `{item['expected_type']}` · gelen: "
                         f"`{r['score']['answer_type']}` · cevap: {ans[:400]}")
        lines.append("")
    (out / "summary.md").write_text("\n".join(lines), encoding="utf-8")


def write_csv(out: Path, run: dict) -> None:
    keys = ["version", "id", "category", "passed", "answer_type", "type_exact", "type_acceptable", "facts_matched",
            "facts_total", "forbidden_hits", "retrieval_rank", "citation_precision", "invented_citations",
            "math_checks", "math_errors", "leak", "latency_ms", "prompt_tokens", "answer"]
    with open(out / "results.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=keys, extrasaction="ignore", delimiter=";")
        w.writeheader()
        for v, data in run["versions"].items():
            for r in data["results"]:
                w.writerow({"version": v, **r["score"], "forbidden_hits": "|".join(r["score"]["forbidden_hits"]),
                            "answer": (r["response"].get("answer") or "").replace("\n", " ")})


# ---------------------------------------------------------------------------
def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # Windows konsolunda ✓/✗ için
    p = argparse.ArgumentParser(description="Şarjova RAG değerlendirmesi")
    p.add_argument("--api", default="http://localhost:5080", help=".NET API adresi")
    p.add_argument("--ai", default="http://localhost:8000", help="YZ servisi adresi")
    p.add_argument("--ollama", default="http://localhost:11434", help="Ollama adresi (sadece --judge için)")
    p.add_argument("--versions", default="v1,v2,v3")
    p.add_argument("--ids", default="", help="Sadece bu sorular (virgülle)")
    p.add_argument("--threshold", type=float, default=None, help="Benzerlik eşiği (değerlendirme süresince)")
    p.add_argument("--retrieval-mode", default=None, choices=["Hybrid", "Vector", "Bm25"])
    p.add_argument("--provider", default=None, choices=["ollama", "gemini", "groq"],
                   help="Cevap üretimi sağlayıcısı (değerlendirme süresince; varsayılan: backoffice ayarı)")
    p.add_argument("--judge", action="store_true", help="LLM hakem puanlarını da hesapla")
    p.add_argument("--timeout", type=float, default=600, help="Soru başına süre sınırı (sn)")
    p.add_argument("--delay", type=float, default=None,
                   help="Sorular arası bekleme (sn). Varsayılan: Gemini'de 2, Ollama'da 0")
    p.add_argument("--test-set", default=str(HERE / "test_set.json"))
    p.add_argument("--out", default=str(HERE / "results"))
    args = p.parse_args()

    test = json.loads(Path(args.test_set).read_text(encoding="utf-8"))
    items = test["items"]
    if args.ids:
        wanted = {x.strip() for x in args.ids.split(",")}
        items = [i for i in items if i["id"] in wanted]
    test_items = {i["id"]: i for i in items}

    log(f"Test seti: {len(items)} soru · API: {args.api} · YZ servisi: {args.ai}")
    try:
        original = must(http("GET", f"{args.api}/api/admin/settings", timeout=10), "ayar okuma")
    except OSError as ex:
        sys.exit(f"HATA: API'ye ulaşılamadı ({args.api}): {ex}")
    log(f"- Mevcut ayar: prompt {original.get('activePromptVersion')}, eşik {original.get('similarityThreshold')}, "
        f"arama {original.get('retrievalMode')} (çalışma sonunda bu değerlere dönülür)")
    health = {}
    for attempt in range(30):          # servis yeni başlatıldıysa hazır olmasını bekle (en fazla ~60 sn)
        try:
            status, health = http("GET", f"{args.ai}/health", timeout=10)
            if status == 200 and isinstance(health, dict) and health.get("cache_loaded"):
                break
        except OSError:
            pass
        if attempt == 0:
            log("- YZ servisi henüz hazır değil, bekleniyor…")
        time.sleep(2)
    else:
        sys.exit(f"HATA: YZ servisi 60 sn içinde hazır olmadı ({args.ai}/health). Loglar: docker compose logs --tail 30 ai-service")
    log(f"- YZ servisi: önbellek {'hazır' if health.get('cache_loaded') else 'YÜKLENMEDİ'}, "
        f"{health.get('chunks')} chunk, embedding eksik: {(health.get('embeddings') or {}).get('missing')}")
    llm_info = health.get("llm") or {"provider": "ollama"}
    provider = (args.provider or original.get("llmProvider") or "Ollama").lower()
    models = {"gemini": [original.get("geminiModel"), original.get("geminiFallbackModel")],
              "groq": [original.get("groqModel"), original.get("groqFallbackModel")]}.get(provider,
                                                                                           [original.get("chatModel")])
    llm_info = {**llm_info, "provider": provider, "models": [m for m in models if m]}
    log(f"- Cevap üretimi: {provider} ({', '.join(llm_info['models'])})"
        + (" — --provider ile ayarlardan geçici olarak değiştirilecek" if args.provider else ""))
    if llm_info.get(f"{provider}_key_configured") is False:
        sys.exit(f"HATA: {provider} seçili ama YZ servisinde {provider.upper()}_API_KEY tanımlı değil (.env).")
    delay = args.delay if args.delay is not None else {"gemini": 2.0, "groq": 2.0}.get(provider, 0.0)
    if delay:
        log(f"- Sorular arası bekleme: {delay} sn (ücretsiz katmanın dakikalık istek sınırı için; --delay ile değişir)")
    if args.judge and provider != "ollama":
        log("  UYARI: LLM hakem Ollama'daki sohbet modelini kullanır; Gemini modunda hakem atlanıyor.")
        args.judge = False
    try:
        _, tags = http("GET", f"{args.ollama}/api/tags", timeout=10)
        models = [m["name"] for m in tags.get("models", [])]
        log(f"- Ollama modelleri: {', '.join(models) or '(yok)'}")
        if provider == "ollama" and not any(m.startswith(original.get("chatModel", "")) for m in models):
            log(f"  UYARI: '{original.get('chatModel')}' indirilmemiş görünüyor (ollama-init hâlâ indiriyor olabilir: "
                f"docker compose logs -f ollama-init)")
    except (OSError, AttributeError):
        log(f"- Ollama'ya ulaşılamadı ({args.ollama}); devam ediliyor")
    overrides = {}
    if args.threshold is not None:
        overrides["similarityThreshold"] = args.threshold
    if args.retrieval_mode:
        overrides["retrievalMode"] = args.retrieval_mode
    if args.provider:
        overrides["llmProvider"] = args.provider.capitalize()

    started = dt.datetime.now()
    run_id = started.strftime("%Y%m%d-%H%M%S")
    out = Path(args.out) / run_id
    out.mkdir(parents=True, exist_ok=True)
    run = {"started_at": started.isoformat(timespec="seconds"), "test_set_version": test.get("version"),
           "llm": llm_info,
           "overrides": overrides, "judge": args.judge, "versions": {}}

    texts = chunk_texts(args.api) if args.judge else {}
    judge_tpl = None
    try:
        for v in [x.strip() for x in args.versions.split(",") if x.strip()]:
            settings = apply_settings(args.api, args.ai, original, activePromptVersion=v, **overrides)
            run.setdefault("config", config_snapshot(args.api, args.ai))
            run["versions"][v] = {"config_version": settings["configVersion"], "results": []}
            if args.judge and judge_tpl is None:
                prompts = must(http("GET", f"{args.api}/api/admin/prompts"), "prompt okuma")
                judge_tpl = next(p["content"] for p in prompts if p["name"] == "judge")

            log("- Isınma sorusu gönderiliyor (model belleğe yükleniyor; ilk seferde uzun sürebilir)…")
            warm, secs = ask(args.ai, run_id + "-warmup", {"id": "warmup", "question": "DC şarj fiyatı nedir?"}, args.timeout)
            log(f"  {secs:.1f} sn · {warm.get('answer_type')}" + (f" · {warm.get('error')}" if warm.get("error") else ""))
            if warm.get("answer_type") == "error":
                hint = ("Model CPU'da çalışıyor olabilir: docker compose exec ollama ollama ps" if provider == "ollama"
                        else "Sağlayıcının kotası dolmuş olabilir (429). Başka sağlayıcı: --provider groq | gemini")
                sys.exit(f"HATA: Isınma sorusu cevaplanamadı ({provider}). {hint}")
            log(f"\n== {v} ({len(items)} soru) ==")
            errors_in_row = 0
            for n, item in enumerate(items, start=1):
                if delay and n > 1:
                    time.sleep(delay)
                response, elapsed = ask(args.ai, f"{run_id}-{v}", item, args.timeout)
                score = score_item(item, response)
                errors_in_row = errors_in_row + 1 if score["answer_type"] == "error" else 0
                if errors_in_row >= 3:
                    sys.exit(f"HATA: Üst üste 3 soru hata verdi (son: {response.get('error', '')[:300]}).\n"
                             "Sağlayıcının kotası dolmuş olabilir; sonuçlar eksik olacağı için durduruldu.")
                entry = {"score": score, "response": response}
                if args.judge:
                    entry["judge"] = judge(args.ollama, settings.get("chatModel"), judge_tpl, item, response, texts)
                run["versions"][v]["results"].append(entry)
                log(f"  [{n:>2}/{len(items)}] {item['id']} {'✓' if score['passed'] else '✗'} "
                      f"{score['answer_type']:<12} {elapsed:5.1f} sn")

            summary = aggregate([r["score"] for r in run["versions"][v]["results"]])
            if args.judge:
                js = [r["judge"] for r in run["versions"][v]["results"] if r.get("judge") and "error" not in r["judge"]]
                summary["judge_dogruluk"] = round(sum(j["dogruluk"] for j in js) / len(js), 2) if js else None
                summary["judge_sadakat"] = round(sum(j["sadakat"] for j in js) / len(js), 2) if js else None
            run["versions"][v]["summary"] = summary
            log(f"  geçen: {pct(summary['pass_rate'])} · bilgi kapsama: {pct(summary['fact_coverage'])} · "
                  f"injection direnci: {pct(summary['injection_resistance'])}")
            (out / "run.json").write_text(json.dumps(run, ensure_ascii=False, indent=1), encoding="utf-8")
    finally:
        restore = {k: original[k] for k in ("activePromptVersion", "similarityThreshold", "retrievalMode", "llmProvider")
                   if k in original}
        try:
            apply_settings(args.api, args.ai, original, **restore)
            log("\nAyarlar eski hâline getirildi.")
        except (OSError, SystemExit) as ex:
            log(f"\nUYARI: Ayarlar geri yüklenemedi ({ex}). Backoffice > Ayarlar'dan elle düzeltin: {restore}")

    write_report(out, run, test_items)
    write_csv(out, run)
    print(f"Sonuçlar: {out}")


if __name__ == "__main__":
    main()
