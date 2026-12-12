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
| YZ servisi — Adım 3 (arama) | ✅ onaylandı (12.12.2026) | ✅ 31 test |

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

---

## YZ servisi — Adım 3: arama (onaylandı, testler yazıldı)

Kararlar ve bulgular:
- Benzerlik eşiğinin varsayılanı **0 (kapalı)**; "bilgi yok" ayrımı prompta bırakıldı. Değerlendirmede 0 / 0,50 / 0,55 parametre deneyi yapılacak.
- D-2 testi gerçek bir kusur yakaladı: embedding hiç yokken BM25'e düşme sebebi yanlış yazılıyordu ("soru vektörü yok" yerine "vektör indeksi boş"). Düzeltildi.
- Ara mutation kontrolü: RRF'de toplama yerine max ve eşikte `<` yerine `<=` bozmaları yakalandı; **IDF'nin kaldırılması ilk hâliyle yakalanmadı** (B-1'in test verisi IDF farkını ölçmüyordu). B-1 yeniden kuruldu, artık yakalıyor.

Test dosyası: `tests/test_retrieval.py`

Unit testlerde gerçek embedding yerine elle seçilmiş küçük vektörler kullanılır; gerçek modelle ölçüm `scripts/compare_retrieval.py` ile yapılır (aşağıda).

### Vektör indeksi

| No | Senaryo | Beklenen |
|---|---|---|
| V-1 | Bazı kayıtların embedding'i yok | O kayıtlar vektör aramasına girmez; diğerleri bulunur |
| V-2 | Normal arama | Sonuçlar kosinüs benzerliğine göre büyükten küçüğe sıralı |
| V-3 | Normalize edilmemiş vektörler | Kosinüs benzerliği yine doğru hesaplanır |
| V-4 | Soru vektörünün boyutu indeksten farklı | Hata — sessizce yanlış sonuç dönmez |
| V-5 | Sıfır soru vektörü | Boş sonuç |
| V-6 | Boş indeks | Boş sonuç |

### BM25

| No | Senaryo | Beklenen |
|---|---|---|
| B-1 | Nadir kelime (E03) ve sık kelime (şarj) | Nadir kelimeyi içeren chunk öne geçer (IDF) |
| B-2 | Türkçe ekler: "faturamı" | "Fatura" geçen chunk bulunur (5 harfe kırpma) |
| B-3 | Büyük harf İ/I: "İPTAL" | "iptal" geçen chunk bulunur (Türkçe küçük harf dönüşümü) |
| B-4 | Sadece etkisiz kelimelerden oluşan soru ("ne nasıl mi") | Sonuç yok |
| B-5 | Hiç kelime eşleşmeyen chunk | Sonuçta yer almaz |
| B-6 | Hata kodları | "E03" kırpılmaz; E04 içeren chunk E03 sorusunda eşleşme sayılmaz |

### Hibrit (RRF)

| No | Senaryo | Beklenen |
|---|---|---|
| H-1 | RRF formülü | Skor = Σ 1/(60 + sıra); iki listede de üstte olan birinci olur |
| H-2 | Sadece bir listede bulunan chunk | Hibrit sonuçta yine yer alır |
| H-3 | E03 durumu: vektörde 2., BM25'te 1. | Hibritte 1. |
| H-4 | top_k | Sonuç sayısını sınırlar |
| H-5 | Geçersiz mod adı | Hibrit kullanılır |
| H-6 | Teşhis alanları | Her sonuçta vektör ve BM25 skoru/sırası dolu (o listede yoksa boş) |

### Benzerlik eşiği

| No | Senaryo | Beklenen (sözleşme 2.4, 3.2) |
|---|---|---|
| T-1 | En iyi kosinüs eşiğin altında | `hits` boş, `below_threshold = true`, `candidates` dolu |
| T-2 | Eşik 0 | Kapalı; sonuçlar döner |
| T-3 | Sadece BM25 modu | Eşik uygulanmaz (kosinüs yok) |
| T-4 | En iyi kosinüs eşiğe tam eşit | Geçer (eşik "altında" kuralı) |

### Dayanıklılık

| No | Senaryo | Beklenen |
|---|---|---|
| D-1 | Soru embedding'i hata verir (Ollama kapalı) | Arama durmaz; BM25 ile devam eder, `degraded` dolu |
| D-2 | Hiçbir kaydın embedding'i yok | BM25'e düşer |
| D-3 | BM25 modu | Ollama hiç çağrılmaz |

### Önbellek ve uç noktalar

| No | Senaryo | Beklenen |
|---|---|---|
| S-1 | Manuel SSS | Aramaya girer; kaynak "Manuel SSS", bölüm = soru (sözleşme 3.2) |
| S-2 | Boyutu farklı kalmış vektör | İndekse alınmaz, hata vermez; kayıt BM25 ile bulunabilir |
| S-3 | `/search` | Boş alanlarda backoffice ayarları; istekte verilen mod/top_k/eşik ayarı ezer |
| S-4 | `/chat`, sonuç yok (eşik altı) | `no_info` + sabit ret cümlesi; model çağrılmaz |
| S-5 | `/chat`, sonuç var | `retrieved` skorlarla dolu |
| S-6 | `/search`, önbellek yok | 503 |

### Gerçek modelle ölçüm (`scripts/compare_retrieval.py`, bge-m3, 18 cevabı olan soru)

| Metrik | Sadece vektör | Sadece BM25 | Hibrit |
|---|---|---|---|
| Hit@1 | %83 | %78 | %83 |
| Hit@4 | %100 | %94 | %100 |
| MRR | 0,898 | 0,856 | **0,917** |

Cevabı olan sorularda en iyi kosinüs en düşük 0,531; cevabı olmayan sorularda en yüksek 0,595 ("scooter"). Aralıklar örtüştüğü için kosinüs eşiği tek başına "bilgi yok" ayrımını yapamaz; asıl ayrımı promptun ret kuralı yapmalı.
