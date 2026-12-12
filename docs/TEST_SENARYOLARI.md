# Test Senaryoları

> Bu uygulama test verisi ile çalışmaktadır. Veriler hiçbir kurum veya kuruluşu temsil etmemektedir.

## Yöntem (Playmetric'teki gibi)

Testler iki ayrı kaynaktan üretilir:

1. **Koddan türetilen unit testler** — her modül için önce numaralı bir **senaryo listesi** çıkarılır (dallar, sınır değerleri, hata durumları, durum geçişleri). Oğuz listeyi onaylar, testler **ondan sonra** yazılır.
   - **Beklenen değerler koddan değil, iş kuralından gelir:** `docs/API_SOZLESMESI.md` ve `docs/KARARLAR.md`. Kod ile kural çelişirse test kırmızı yazılır ve karar Oğuz'a sorulur.
   - Testlerin gerçekten hata yakaladığı **mutation testing** ile ölçülür: Python için `mutmut`, .NET için `Stryker.NET` (YZ servisi tamamlanınca hepsine birlikte).
2. **Son kullanıcı testleri** — kodu görmeden, rol bazlı kullanıcı yolculuklarından (müşteri, backoffice yöneticisi) çıkarılır ve gerçek kullanıcının yapacağı "yaramazlıklarla" bozulur.

Bunlardan ayrı olarak ödevin istediği **RAG değerlendirme test seti** (v1/v2/v3 karşılaştırması) Faz 5'te hazırlanır.

## Durum

| Modül | Senaryo listesi | Testler |
|---|---|---|
| YZ servisi — Adım 1 (önbellek) | Liste sonradan çıkarıldı (bkz. aşağı) | ✅ 11 test (yöntem belirlenmeden yazıldı) |
| YZ servisi — Adım 2 (embedding) | ✅ onaylandı (12.12.2026) | ✅ 27 test |

---

## YZ servisi — Adım 1: önbellek (yazılmış testler)

| No | Senaryo | Test |
|---|---|---|
| C-1 | Snapshot camelCase alanları snake_case ile okunur; gelmeyen alan varsayılan değeri alır | ✅ |
| C-2 | Few-shot JSON metinden listeye çevrilir; şablon yoksa boş liste | ✅ |
| C-3 | Bozuk few-shot JSON hata vermez, boş liste döner | ✅ |
| C-4 | Önbellek yüklenmeden `current` hata verir | ✅ |
| C-5 | API hazır olana kadar açılışta tekrar dener | ✅ |
| C-6 | Yenileme başarısız olursa eski önbellek kullanılmaya devam eder, hata kaydedilir | ✅ |
| C-7 | Sürüm değişince periyodik kontrol yeniden yükler | ✅ |
| C-8 | Önbellek yokken `/chat` 503 döner | ✅ |
| C-9 | `/health` önbellek özetini döner | ✅ |
| C-10 | `/cache/reload` 202 döner ve yenilemeyi arka planda başlatır | ✅ |
| C-11 | `/cache/reload` "no running event loop" hatası vermez (regresyon) | ✅ |

## YZ servisi — Adım 2: embedding (onaylandı, testler yazıldı)

Kararlar:
- Ollama kapalıyken PDF yüklemesi **kabul edilir**: veri önce veritabanına yazılır, embedding sonra veritabanındaki kayıtlardan hesaplanır (E-6, U-2).
- Mutation testing (mutmut) YZ servisi bitince tüm modüllere birlikte çalıştırılacak. Ara kontrol olarak kod elle 3 yerden bozuldu, üçünü de testler yakaladı.

### Ollama istemcisi (`ollama_client.py`)

| No | Senaryo | Beklenen (kaynak) |
|---|---|---|
| O-1 | Boş metin listesi | Ollama hiç çağrılmaz, boş liste döner |
| O-2 | N metin gönderilir | N vektör, **aynı sırada** (sözleşme 2.3) |
| O-3 | 40 metin, batch boyutu 16 | 3 istek gider (16 + 16 + 8), sonuç sırası korunur |
| O-4 | Ollama normalize olmayan vektör döner | Dönen her vektörün uzunluğu 1 olur |
| O-5 | Sıfır vektör gelir | Bölme hatası olmaz, vektör olduğu gibi döner |
| O-6 | Model Ollama'da yok (404) | `OllamaError`; mesajda `ollama pull <model>` önerisi |
| O-7 | Ollama'ya ulaşılamıyor | `OllamaError`; mesajda Ollama adresi |
| O-8 | Ollama 500 döner | `OllamaError` |
| O-9 | Ollama gönderilenden az vektör döner | `OllamaError` — vektörler sessizce kaymaz, yanlış chunk'a yanlış vektör yazılmaz |
| O-10 | 3 batch'ten ikincisi hata verir | Çağrının tamamı hata verir, yarım sonuç dönmez |

### Önbellekte eksik embedding tamamlama (`cache.py`)

| No | Senaryo | Beklenen (kaynak) |
|---|---|---|
| E-1 | Tüm kayıtların embedding'i var | Ollama çağrılmaz, API'ye yazılmaz |
| E-2 | Bazı chunk'ların embedding'i yok | **Sadece eksikler** hesaplanır; mevcut vektörler değişmez |
| E-3 | Bir vektörün boyutu diğerlerinden farklı (ör. eski modelden kalma 768) | Eksik sayılır ve yeniden hesaplanır |
| E-4 | SSS'nin embedding'i yok | Hesaplanır; API'ye `faqs` listesinde gider, `chunks`'ta değil (sözleşme 3.3) |
| E-5 | `embed_text` boş | Yedek metin kullanılır: chunk → `text`, SSS → "Sıkça Sorulan Soru: … Cevap: …" |
| E-6 | Ollama hata verir | Önbellek **yine kurulur**; eksik sayısı ve hata `/health`'te görünür (sözleşme 4) |
| E-7 | API'ye geri yazma hata verir | Önbellek yine kurulur; vektörler bellekte kullanılır |
| E-8 | Sürüm aynı ama eksik embedding var | Periyodik kontrol yeniden yükler (Ollama sonradan açılırsa tamamlanır) |
| E-9 | Sürüm aynı, eksik yok | Periyodik kontrol yeniden **yüklemez** |
| E-10 | Embedding modeli | Ortam değişkeninden değil, backoffice ayarından (snapshot) alınır |
| E-11 | Bilgi tabanı boş | Hata olmaz; boyut bilinmiyor (`null`) |

### Uç noktalar (`main.py`)

| No | Senaryo | Beklenen (kaynak) |
|---|---|---|
| U-1 | `/ingest`, Ollama çalışıyor | Her chunk'ta embedding var (sözleşme 2.2) |
| U-2 | `/ingest`, Ollama kapalı | HTTP 200; chunk'lar döner, embedding `null`, `embedding_error` dolu (sözleşme 2.2) |
| U-3 | `/ingest`, önbellek yok / var | Önbellek yokken ortam değişkenindeki model, varken backoffice'teki model kullanılır |
| U-4 | `/embed` | Sıra korunur |
| U-5 | `/embed`, Ollama hata verir | HTTP 200; her metin için `null` ve `error` alanı (sözleşme 2.3) |
| U-6 | `/health` | Embedding özeti: model, boyut, eksik sayısı, son hata |

Test dosyaları: `tests/test_ollama_client.py` (O), `tests/test_cache_embeddings.py` (E), `tests/test_embedding_endpoints.py` (U). Çalıştırma: `cd ai-service && python -m pytest -q`
