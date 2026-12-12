# Şarjova RAG Asistanı

> **Bu uygulama test verisi ile çalışmaktadır. Veriler hiçbir kurum veya kuruluşu temsil etmemektedir.**
> "Şarjova" kurgusal bir elektrikli araç şarj operatörüdür; dokümanlardaki telefon numarası, e-posta adresleri, fiyatlar ve kurallar gerçek değildir.

Prompt engineering odaklı bir **RAG (Retrieval-Augmented Generation)** müşteri destek asistanı. Yapay Zekâ dersi ödevi olarak geliştirilmektedir.

Kullanıcı sohbet ekranından soru sorar; sistem kurgusal şirketin PDF dokümanlarında arama yapar ve cevabı kaynak göstererek üretir. Üç farklı prompt sürümü (v1 / v2 / v3) aynı test setiyle karşılaştırılarak, prompt tasarımının performansa etkisi ölçülür.

## Durum

Proje geliştirme aşamasındadır. Planın ayrıntıları için [docs/PLAN.md](docs/PLAN.md), alınan kararlar için [docs/KARARLAR.md](docs/KARARLAR.md) dosyasına bakın.

| Bileşen | Durum |
|---|---|
| Bilgi tabanı (12 doküman, Word + PDF) | ✅ |
| PDF okuma ve başlık bazlı chunk'lama | ✅ |
| Prompt tasarımları (v1 / v2 / v3, router, judge) | ✅ taslak |
| .NET API + MongoDB | ⏳ |
| YZ servisi (embedding, hibrit arama, cevap üretimi) | ⏳ |
| Sohbet arayüzü ve backoffice | ⏳ |
| Test seti ve değerlendirme | ⏳ |
| Docker Compose | ⏳ |

## Klasör yapısı

```text
ai-service/          Python YZ servisi
  app/               Kaynak kod (ingest, config, LLM istemcisi)
  prompts/           Prompt tasarımları (v1, v2, v3, router, judge)
  knowledge_base/    RAG'in kaynağı olan PDF dokümanlar
  data/              Üretilen chunk'lar ve önizleme
  scripts/           Yardımcı betikler (build_chunks.py)
api/                 .NET API (planlandı)
kb_docs/             Bilgi tabanının kaynakları (Markdown) ve Word sürümleri
tools/               Doküman üretim aracı (Markdown -> Word)
docs/                Plan, kararlar ve rapor
```

## Bilgi tabanını yeniden üretmek

```bash
# 1) Markdown -> Word (Node.js + docx paketi)
node tools/build_kb_docs.js kb_docs/source_md kb_docs/docx

# 2) Word -> PDF (LibreOffice)
soffice --headless --convert-to pdf --outdir ai-service/knowledge_base kb_docs/docx/*.docx

# 3) PDF -> chunk'lar
cd ai-service && pip install -r requirements.txt && python scripts/build_chunks.py
```
