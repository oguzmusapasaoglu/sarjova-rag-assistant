# Şarjova RAG Asistanı

> **Bu uygulama test verisi ile çalışmaktadır. Veriler hiçbir kurum veya kuruluşu temsil etmemektedir.**
> "Şarjova" kurgusal bir elektrikli araç şarj operatörüdür; dokümanlardaki telefon numarası, e-posta adresleri, fiyatlar ve kurallar gerçek değildir.

Prompt engineering odaklı bir **RAG (Retrieval-Augmented Generation)** müşteri destek asistanı. Yapay Zekâ dersi ödevi olarak geliştirilmektedir.

Kullanıcı sohbet ekranından soru sorar; sistem kurgusal şirketin PDF dokümanlarında arama yapar ve cevabı kaynak göstererek üretir. Üç farklı prompt sürümü (v1 / v2 / v3) aynı test setiyle karşılaştırılarak, prompt tasarımının performansa etkisi ölçülür.

## Hızlı başlangıç

**Kurulum ve çalıştırma kılavuzu: [docs/KURULUM.md](docs/KURULUM.md)** (adım adım, sorun giderme dahil)

```powershell
copy .env.example .env            # GEMINI_API_KEY'i ekleyin
docker compose up -d --build
```

Sohbet: http://localhost:8080 · Backoffice: http://localhost:8080/admin (Ayarlar → Cevap üretimi: Gemini) · API: http://localhost:5080/docs

## Durum

| Bileşen | Durum |
|---|---|
| Bilgi tabanı (12 doküman, Word + PDF) | ✅ |
| PDF okuma ve başlık bazlı chunk'lama | ✅ |
| Prompt tasarımları (v1 / v2 / v3, router, judge) | ✅ |
| .NET 10 API + MongoDB, sohbet arayüzü ve backoffice | ✅ |
| YZ servisi: önbellek, embedding, hibrit arama, güvenlik filtreleri, cevap üretimi | ✅ 256 unit test |
| Cevap üretimi sağlayıcısı: Ollama (yerel) veya Gemini (bulut), backoffice'ten | ✅ |
| Docker Compose | ✅ |
| Test seti (48 soru) ve değerlendirme | ✅ v1 %75 · v2 %94 · v3 %96 — [rapor](docs/DEGERLENDIRME_RAPORU.md) |

Plan: [docs/PLAN.md](docs/PLAN.md) · Kararlar: [docs/KARARLAR.md](docs/KARARLAR.md) · Sözleşme: [docs/API_SOZLESMESI.md](docs/API_SOZLESMESI.md) · Testler: [docs/TEST_SENARYOLARI.md](docs/TEST_SENARYOLARI.md) · Değerlendirme seti: [docs/DEGERLENDIRME_SETI.md](docs/DEGERLENDIRME_SETI.md)

**Teslim dokümanları:** [Kurulum](docs/KURULUM.md) · [Çalışma mantığı ve teknik yapı](docs/MIMARI.md) · [Prompt tasarımları](docs/PROMPTS.md) · [Değerlendirme raporu](docs/DEGERLENDIRME_RAPORU.md) · [Girdi/çıktı örnekleri](docs/GIRDI_CIKTI_ORNEKLERI.md) · Word sürümleri: `docs/word/`

## Mimari

```text
 Tarayıcı ──> web (nginx) ──/api──> api (.NET 10) ──> mongo
                │                     │  ▲
           /  sohbet ekranı           │  │ /internal/snapshot, /internal/version
           /admin backoffice          ▼  │
                                  ai-service (Python, FastAPI) ──> ollama (bge-m3 embedding; qwen2.5:7b)
                                                    └──────────> Gemini (bulut, isteğe bağlı cevap üretimi)
```

- **api** MongoDB'nin tek sahibidir: PDF'ler (GridFS), chunk'lar ve vektörler, SSS, yasaklı kelimeler, promptlar, ayarlar, konuşmalar.
- **ai-service** Mongo'ya bağlanmaz; verileri API'den alıp bellekte tutar. Backoffice'te bir şey değişince API ona "önbelleğini yenile" der.
- **web** iki statik arayüzü sunar ve `/api` isteklerini API'ye yönlendirir.

## Gereksinimler

- **Docker Desktop** (Windows / macOS) veya Docker Engine + Docker Compose v2 (Linux)
- Yaklaşık **10 GB boş disk** (modeller: qwen2.5:7b ≈ 4,7 GB, bge-m3 ≈ 1,2 GB)
- **16 GB RAM** önerilir
- İsteğe bağlı: **NVIDIA ekran kartı**. GPU yoksa model CPU'da çalışır; cevaplar daha yavaş gelir.

Bilgisayarda ayrıca Ollama, .NET, Python veya MongoDB kurulu olması **gerekmez**; hepsi container içinde çalışır.

## Çalıştırma (özet — ayrıntı: [docs/KURULUM.md](docs/KURULUM.md))

```bash
docker compose up -d --build
```

NVIDIA GPU ile:

```bash
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build
```

İlk açılışta modeller indirilir (internet hızına göre birkaç dakika). İlerlemeyi izlemek için:

```bash
docker compose logs -f ollama-init
```

API ilk açılışta veritabanını kendiliğinden hazırlar: 12 PDF'i yükleyip chunk'lar, promptları ve varsayılan ayarları yükler.

| Adres | Ne |
|---|---|
| http://localhost:8080 | Sohbet ekranı |
| http://localhost:8080/admin | Backoffice |
| http://localhost:5080/docs | API dokümantasyonu (Scalar) |

Portlar ve modeller `.env` dosyasıyla değiştirilebilir (bkz. `.env.example`).

### Cevap üretimi: yerel model (Ollama) veya Gemini

Cevabı hangi modelin üreteceği **backoffice > Ayarlar > Cevap üretimi** alanından seçilir (yeniden başlatma gerekmez):

| Seçim | Cevap üretimi | Gerekenler |
|---|---|---|
| Ollama (varsayılan) | qwen2.5:7b, bilgisayarda | NVIDIA GPU önerilir; GPU'suz makinede cevap başına 1–3 dk |
| Gemini | Google Gemini (bulut, ücretsiz katman); ana + yedek model Ayarlar'dan | İnternet + `.env`'de `GEMINI_API_KEY` (https://aistudio.google.com/apikey) |

Embedding (bge-m3) her iki durumda da Ollama container'ında çalışır.

Gemini anahtarı gizli olduğu için veritabanına değil `.env` dosyasına yazılır (git'e girmez):

```bash
cp .env.example .env        # Windows: copy .env.example .env
# .env içinde: GEMINI_API_KEY=...   (sadece Gemini kullanılacaksa ayrıca PULL_CHAT_MODEL=false)
docker compose up -d --build
```

Anahtar tanımlı değilken Ayarlar'da Gemini seçilirse API kaydetmez ve nedenini söyler. Etkin sağlayıcı: http://localhost:8000/health → `llm`.

Durdurmak: `docker compose down` · Verileri de silmek: `docker compose down -v`

## Backoffice

Giriş/kullanıcı yönetimi yoktur (ödev kapsamı).

- **Panel:** YZ servisi durumu, doküman/chunk sayıları, cevap türleri, ortalama yanıt süresi
- **Dokümanlar:** PDF yükleme (sürükle-bırak), yeniden işleme, silme
- **Chunk'lar:** dokümana/metne göre filtreleme, içerik ve metadata görüntüleme, aktif/pasif yapma
- **Manuel SSS:** elle soru-cevap ekleme; ayrı bir kaynak olarak aramaya girer
- **Yasaklı kelimeler:** liste yönetimi; reddet/maskele davranışı ayarlardan seçilir
- **Promptlar:** v1/v2/v3 ve ortak şablonları düzenleme
- **Ayarlar:** aktif prompt sürümü, model, temperature, top_k, arama modu, benzerlik eşiği, hatırlanacak tur sayısı
- **Kayıtlar:** konuşmalar (teknik detaylarla), cevaplanamayan sorular (tek tıkla SSS'ye ekleme), filtrelenen mesajlar

## Geliştirme (Docker olmadan)

```bash
# MongoDB
docker run -d --name sarjova-mongo -p 27017:27017 mongo:7

# YZ servisi
cd ai-service && pip install -r requirements.txt && uvicorn app.main:app --port 8000

# API (ayrı terminal)
cd api/Sarjova.Api && dotnet run          # http://localhost:5080/docs
```

Arayüzler herhangi bir statik sunucuyla açılabilir; `/api` isteklerini `http://localhost:5080`'e yönlendirmek yeterlidir.

## Klasör yapısı

```text
ai-service/          Python YZ servisi (FastAPI)
  app/               Kaynak kod (main, config, api_client, cache, models, ingest)
  tests/             Birim testleri (python -m pytest -q)
  prompts/           Prompt tasarımları (v1, v2, v3, router, judge) — ilk açılışta Mongo'ya yüklenir
  knowledge_base/    RAG'in kaynağı olan PDF dokümanlar — ilk açılışta Mongo'ya yüklenir
  data/              Üretilen chunk'lar ve önizleme
  scripts/           Yardımcı betikler
api/Sarjova.Api/     .NET 10 Minimal API (tek proje)
  Endpoints/         Sohbet, backoffice, internal uç noktaları
  Services/          Doküman, sohbet, SSS, ayar, seed ve YZ servisi istemcisi
  Data/, Models/     MongoDB bağlamı ve varlıklar
web/                 Sohbet ekranı (/) ve backoffice (/admin) — sade HTML/CSS/JS, nginx
kb_docs/             Bilgi tabanının kaynakları (Markdown) ve Word sürümleri
tools/               Doküman üretim aracı (Markdown -> Word)
docs/                Plan, kararlar ve rapor
```

## Bilgi tabanını yeniden üretmek

```bash
node tools/build_kb_docs.js kb_docs/source_md kb_docs/docx                                   # Markdown -> Word
soffice --headless --convert-to pdf --outdir ai-service/knowledge_base kb_docs/docx/*.docx  # Word -> PDF
cd ai-service && python scripts/build_chunks.py                                              # PDF -> chunk önizlemesi
```
