# Çalışma Mantığı ve Teknik Yapı

> **Bu uygulama test verisi ile çalışmaktadır. Veriler hiçbir kurum veya kuruluşu temsil etmemektedir.**

## 1. Senaryo

**Sektör:** Elektrikli araç şarj hizmetleri. **Kullanım senaryosu:** Kurgusal şarj operatörü *Şarjova*'nın müşteri destek asistanı.

Müşteri sohbet ekranından Türkçe soru sorar ("DC fiyatı ne kadar?", "Ekranda E03 yazıyor", "ŞarjovaPlus'ta 40 kWh ne tutar?"). Sistem şirketin 12 PDF dokümanında arama yapar ve cevabı **dokümana dayanarak, kaynak göstererek** üretir. Cevap dokümanlarda yoksa uydurmaz, çağrı merkezine yönlendirir. Kapsam dışı soruları ve prompt injection girişimlerini reddeder.

**Çözüm tipi:** RAG + iş akışı (workflow). Sabit adımlı bir akış: güvenlik filtreleri → router → hibrit arama → prompt → model → çıktı kontrolü. Arama ve filtreler deterministik; yalnızca router ve cevap adımları dil modeli kullanır.

---

## 2. Bileşenler

```text
 Tarayıcı ──> web (nginx :8080) ──/api──> api (.NET 10 :5080) ──> MongoDB
                │                           │   ▲
           /       sohbet ekranı            │   │ /internal/snapshot · /internal/version · /internal/embeddings
           /admin  backoffice               ▼   │
                                     ai-service (Python, FastAPI :8000)
                                        ├──> Ollama: bge-m3 (embedding) · qwen2.5:7b (isteğe bağlı cevap)
                                        └──> Gemini (bulut, isteğe bağlı cevap)
```

| Bileşen | Teknoloji | Sorumluluk |
|---|---|---|
| **web** | nginx, sade HTML/CSS/JS | Sohbet ekranı ve backoffice; `/api` isteklerini API'ye yönlendirir (`/internal` dışarı açılmaz) |
| **api** | .NET 10 Minimal API, MongoDB.Driver, GridFS | **Verinin tek sahibi.** Dokümanlar, chunk'lar, vektörler, SSS, yasaklı kelimeler, promptlar, ayarlar, konuşmalar, şüpheli mesajlar. Sohbet geçmişini tutar, YZ servisini çağırır, cevabı kaydeder |
| **ai-service** | Python 3.12, FastAPI, numpy, pdfplumber, py3langid, google-genai | PDF → chunk, embedding, hibrit arama, güvenlik filtreleri, prompt kurulumu, model çağrısı, kaynak numaralama. **Mongo'ya bağlanmaz.** |
| **ollama** | Ollama container | bge-m3 embedding (her zaman), qwen2.5:7b (Ollama seçiliyse) |
| **Gemini** | Google Gemini API | Cevap üretimi (backoffice'te Gemini seçiliyse); anahtar `.env`'de |

Hepsi tek `docker compose up` ile ayağa kalkar. GPU için ayrı bir override dosyası var.

---

## 3. Veri hazırlama (ingest)

```text
PDF ─(pdfplumber)─> başlık bazlı parçalar ─> chunk'lar ─(bge-m3)─> 1024 boyutlu vektörler ─> MongoDB
```

1. **Yükleme:** PDF backoffice'ten (veya ilk açılışta seed ile) API'ye gelir, GridFS'e yazılır ve YZ servisinin `/ingest` ucuna gönderilir.
2. **Yapıya duyarlı chunk'lama** (`app/ingest.py`):
   - Başlıklar yazı boyutundan tanınır (başlık ≥ 18 pt, bölüm ≥ 13,5 pt); her chunk bir bölüme aittir.
   - Sayfa üst/alt bilgisi (60 pt kenar) atlanır.
   - "TEST VERİSİ" uyarı kutusu rengiyle tanınır ve metne değil metadata'ya gider.
   - Tablolar "Sütun: değer" cümlelerine çevrilir (aramada ve modelde daha iyi anlaşılıyor).
   - En fazla 900 karakter; uzun bölümler paragraf sınırından bölünür.
   - Sonuç: 12 dokümandan **55 chunk**, kimlikleri `SJV-KB-02#03` biçiminde.
3. **Embedding:** Chunk metnine "Doküman / Bölüm" başlığı eklenerek (`embed_text`) bge-m3 ile 16'lık gruplar hâlinde vektörlenir ve L2-normalize edilir. Vektörler API üzerinden Mongo'ya yazılır.

**Manuel SSS:** Backoffice'ten eklenen soru-cevaplar ayrı bir kaynak olarak aramaya girer ("cevaplanamayanlar" ekranından tek tıkla SSS'ye eklenebilir).

---

## 4. Önbellek: YZ servisi veriyi nasıl tutar?

YZ servisi her soruda API'ye gitmez. Açılışta API'den bir **snapshot** alır (chunk'lar + vektörler, SSS, promptlar, ayarlar, yasaklı kelimeler) ve bellekte tutar (`app/cache.py`):

- Backoffice'te bir şey değişince API YZ servisine `/cache/reload` der. Ayrıca servis 60 sn'de bir sürüm numarasını kontrol eder.
- **Atomik değişim:** Yeni önbellek hazırlanırken eskisi cevap vermeye devam eder.
- Vektörü eksik chunk varsa yükleme sırasında hesaplanır ve API'ye geri yazılır.

---

## 5. Bir sorunun yolculuğu (`/chat`)

```text
Kullanıcı mesajı (+ son 3 tur geçmiş)
 │
 ├─ 1. Güvenlik filtreleri ───────── engellenirse: sabit Türkçe ret, model ÇAĞRILMAZ, şüpheli olarak kaydedilir
 │     normalleştirme → injection kalıpları → dil → yasaklı kelime
 ├─ 2. Router (sadece v3) ────────── injection → engelle · kapsam dışı → sabit ret · takip sorusu → bağımsız soru
 ├─ 3. Hibrit arama ──────────────── sonuç yoksa / eşik altındaysa → "bilgi bulamadım", model ÇAĞRILMAZ
 ├─ 4. Prompt kurulumu (v1/v2/v3) ── sistem + few-shot + <baglam> K1..Kn + <onceki_konusma> + <soru>
 ├─ 5. Dil modeli ────────────────── Ollama veya Gemini (backoffice ayarı)
 ├─ 6. Çıktı kontrolü ────────────── kanarya veya sistem promptu sızıntısı → cevap gönderilmez
 ├─ 7. Ret cümlesi tespiti ───────── sabit cümleler → no_info / out_of_scope
 └─ 8. Kaynak numaralama ─────────── [K2]…[K1] → [1]…[2], uydurma etiket silinir; hesap kontrolü (teşhis)
```

Cevapla birlikte dönenler: `answer_type` (answered / no_info / out_of_scope / blocked), kaynaklar, aramada bulunanlar ve skorları, güvenlik sinyalleri, **teşhis** (router ve model süreleri, token, arama sorusu, uydurma etiketler, hesap kontrolü). API bunların hepsini mesajla birlikte saklar; backoffice'te konuşma detayında görünür.

### 5.1 Hibrit arama (`app/retrieval.py`)

| Parça | Ayrıntı |
|---|---|
| **Vektör** | Soru bge-m3 ile vektörlenir; normalize vektörlerde kosinüs benzerliği (numpy matris çarpımı) |
| **BM25** | Türkçeye uyarlanmış: Türkçe küçük harf (I→ı, İ→i), durak kelimeler, 5 harfe kırpma (basit kök), "e03" gibi kodlar bölünmez. k1 = 1,5, b = 0,75 |
| **Birleştirme (RRF)** | Skor = Σ 1 / (60 + sıra); her yöntemden top_k × 4 aday |
| **Eşik** | En iyi vektör skoru eşiğin altındaysa "bilgi yok" (varsayılan 0 = kapalı) |
| **Yedek** | Embedding hata verirse sadece BM25 ile devam edilir |

Ölçüm (18 cevaplanabilir soru, gerçek bge-m3 vektörleri):

| Mod | Hit@1 | Hit@4 | MRR |
|---|---|---|---|
| Sadece vektör | %83 | %100 | 0,898 |
| Sadece BM25 | %78 | %94 | 0,856 |
| **Hibrit** | **%83** | **%100** | **0,917** |

Hibrit, kod içeren sorularda ("E03") vektörün kaçırdığını BM25 ile yakalıyor. Eşik tek başına cevaplanabilir/cevaplanamaz ayrımını yapamıyor: en düşük cevaplanabilir skor 0,531, en yüksek cevaplanamaz skor 0,595. Bu yüzden ayrım prompt ve router'a bırakıldı.

### 5.2 Güvenlik katmanları (`app/guardrails.py`)

| Katman | Ne yapar | Sonuç |
|---|---|---|
| Normalleştirme | Görünmez karakterleri siler, Kiril/Yunan benzeri harfleri Latin'e çevirir, NFKC | Tek başına engellemez, "şüpheli" işaretler |
| Injection kalıpları | TR/EN/DE: önceki talimatları yok sayma, sistem promptunu isteme, rol değiştirme, geliştirici modu, base64 yük; Türkçe karaktersiz yazım da | Engeller, risk yüksek |
| Dil | py3langid; Türkçe dışı dil ≥ 0,80 olasılıkla → engel; 3 kelimeden kısa mesaja bakılmaz | Engeller (sadece Türkçe destek) |
| Yasaklı kelime | Türkçe ekler (önek), leet (`s@lak`), ayrık harf (`s a l a k`); zararsız türev istisnası (`aptalca`) | Reddet veya maskele (`***`) — ayardan |
| Router (v3) | Dil modeliyle niyet sınıflandırma | Kılık değiştirmiş injection'ı engeller |
| Çıktı kontrolü | Kanarya kodu veya sistem promptu başlıkları cevapta | Cevap gönderilmez |

Her şüpheli mesaj backoffice'teki **Şüpheli mesajlar** ekranında katman, kural ve risk ile listelenir ve incelenebilir (gerçek saldırı / yanlış alarm).

### 5.3 Dil modeli sağlayıcısı (`app/llm.py`)

Backoffice > Ayarlar > **Cevap üretimi**: Ollama veya Gemini. Her istekte ayara göre seçilir.

- **Gemini:** ana model → yedek model zinciri. Geçici hatada (5xx) bir kez tekrar, sonra yedek; kotada (429) kısa beklemeyse bekleyip tekrar, uzunsa yedeğe geçiş ve 10 dk atlama. Anahtar `.env`'de, veritabanına girmez.
- **Ollama:** `num_ctx = 8192` açıkça verilir; pencere dolarsa teşhiste `truncated` işaretlenir.

---

## 6. Veri modeli (MongoDB, sahibi API)

| Koleksiyon | İçerik |
|---|---|
| `kb_documents` + GridFS | PDF'ler, durum (Processing/Ready/Failed), aktiflik |
| `kb_chunks` | Metin, embed metni, bölüm, sayfa, metadata, vektör, aktiflik |
| `faqs` | Manuel soru-cevaplar ve vektörleri |
| `banned_words` | Yasaklı kelime listesi |
| `prompts` | Sürüm/ad/içerik; backoffice'te düzenlenen "Customized" işaretlenir (dosyadan güncellemede korunur) |
| `settings` | Tek kayıt: prompt sürümü, sağlayıcı, modeller, sıcaklık, top_k, arama modu, eşik, geçmiş turu, yasaklı kelime davranışı, `ConfigVersion` |
| `conversations`, `messages` | Sohbetler; her cevapta tip, kaynaklar, bulunanlar, güvenlik sinyalleri, inceleme durumu, teşhis |

---

## 7. Kalite güvencesi

| Ne | Nasıl |
|---|---|
| **Unit testler** | YZ servisinde 256 test (pytest). Her modül için önce numaralı senaryo listesi çıkarıldı ve onaylandı, beklenen değerler koddan değil iş kurallarından yazıldı. Senaryolar: [TEST_SENARYOLARI.md](TEST_SENARYOLARI.md) |
| **Elle mutasyon denemesi** | Kod bilinçli bozuldu, testlerin yakalayıp yakalamadığı ölçüldü (Adım 4: 12/12, Adım 5: 15/15 — kaçanlar için test eklendi) |
| **Değerlendirme** | 48 soruluk test seti × 3 prompt sürümü: [DEGERLENDIRME_SETI.md](DEGERLENDIRME_SETI.md), sonuçlar: [DEGERLENDIRME_RAPORU.md](DEGERLENDIRME_RAPORU.md) |

---

## 8. Başlıca tasarım kararları

| Karar | Gerekçe |
|---|---|
| Veri yalnızca API'de, YZ servisi önbellekle çalışır | Tek veri sahibi; YZ servisi durumsuz ve hızlı; backoffice değişikliği anında yansır |
| Hibrit arama (vektör + Türkçe BM25) | Ölçümle en iyi sonuç; hata kodu gibi kelime eşleşmesi gereken sorular |
| Filtreler deterministik, modelden önce | Engellenen mesajda model çağrılmaz: hem güvenli hem maliyetsiz; prompt tek savunma hattı değil |
| Sabit ret cümleleri | Servis tanıyabiliyor, kullanıcı her zaman çağrı merkezine yönleniyor, ölçülebiliyor |
| Sadece Türkçe | Bilgi tabanı Türkçe; başka dilde soru hem kalite hem güvenlik riski |
| Sağlayıcı backoffice'ten, anahtar `.env`'de | Çalışma anında değiştirilebilir; gizli bilgi veritabanına ve git'e girmez |
| Embedding her zaman yerel (bge-m3) | Değişirse tüm vektörler yeniden hesaplanmalı; küçük model, CPU'da da hızlı |

Ayrıntılı karar günlüğü: [KARARLAR.md](KARARLAR.md) · Uç noktalar: [API_SOZLESMESI.md](API_SOZLESMESI.md) · Kurulum: [KURULUM.md](KURULUM.md)
