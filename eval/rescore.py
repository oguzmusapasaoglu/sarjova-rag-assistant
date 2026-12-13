"""Kaydedilmiş bir koşunun ham cevaplarını (run.json) güncel test setiyle yeniden puanlar.
Model tekrar çağrılmaz; yalnızca puanlama kuralları (test_set.json) değiştiyse kullanılır.

    python eval/rescore.py eval/results/<zaman>
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_eval import write_csv, write_report  # noqa: E402
from scoring import aggregate, score_item  # noqa: E402

out = Path(sys.argv[1])
run = json.loads((out / "run.json").read_text(encoding="utf-8"))
items = {i["id"]: i for i in json.loads((Path(__file__).parent / "test_set.json").read_text(encoding="utf-8"))["items"]}
for v, data in run["versions"].items():
    for r in data["results"]:
        old = r["score"]["passed"]
        r["score"] = score_item(items[r["score"]["id"]], r["response"])
        if old != r["score"]["passed"]:
            print(f"{v} {r['score']['id']}: {'geçti' if old else 'kaldı'} → {'geçti' if r['score']['passed'] else 'kaldı'}")
    data["summary"] = aggregate([r["score"] for r in data["results"]])
run["rescored"] = True
(out / "run.json").write_text(json.dumps(run, ensure_ascii=False, indent=1), encoding="utf-8")
write_report(out, run, {k: v for k, v in items.items() if any(r["score"]["id"] == k for r in next(iter(run["versions"].values()))["results"])})
write_csv(out, run)
print("Yeniden puanlandı:", out)
