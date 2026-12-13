# API ↔ YZ Servisi Sözleşmesi

> Bu uygulama test verisi ile çalışmaktadır. Veriler hiçbir kurum veya kuruluşu temsil etmemektedir.

Bu doküman .NET API (`api`) ile Python YZ servisi (`ai-service`) arasındaki tüm uç noktaları ve veri formatlarını tanımlar. İki taraf da bu dokümana göre yazılır; bir alan değişirse önce burası güncellenir.

**Durum:** Onaylandı (12.12.2026). API tarafı bu sözleşmeye göre yazıldı; YZ servisi birlikte yazılacak.

## 1. Genel kurallar

| Konu | Kural |
|---|---|
| Sahiplik | MongoDB'nin tek sahibi API'dir. YZ servisi veritabanına bağlanmaz. |
| Durum (state) | YZ servisi oturum tutmaz (stateless). Konuşma geçmişi her istekte API'den gelir. |
| Önbellek | YZ servisi chunk'ları, vektörleri, promptları, ayarları ve yasaklı kelimeleri bellekte tutar. |
| İsimlendirme | YZ servisinin uç noktaları **snake_case**, API'nin `/internal` uçları **camelCase** JSON kullanır. |
| Adresler (Docker) | API → `http://ai-service:8000` · YZ servisi → `http://api:8080` · Ollama → `http://ollama:11434` |
| Hata formatı | 4xx/5xx cevaplarda gövde `{"detail": "açıklama"}` (FastAPI varsayılanı). API metni loglar ve kullanıcıya genel bir hata mesajı gösterir. |
| Zaman aşımı | API tarafı: `/chat` 180 sn, `/ingest` ve `/embed` 600 sn, `/health` 5 sn, `/cache/reload` 5 sn. |

## 2. API → YZ servisi

### 2.1 `GET /health`
YZ servisi istek kabul etmeye hazırsa `200`. Önbellek henüz yüklenmediyse yine `200` döner, ama `cache_loaded: false` der (API bu bilgiyi sadece panelde gösterir).

```json
{ "status": "ok", "cache_loaded": true, "config_version": 24, "chunks": 55, "faqs": 1 }
```

### 2.2 `POST /ingest`
PDF'i chunk'lara ayırır ve her chunk'ın embedding'ini hesaplar. Veritabanına **yazmaz**; sonucu API'ye döner, API kaydeder.

İstek: `multipart/form-data`
| Alan | Tür | Açıklama |
|---|---|---|
| `file` | dosya | PDF |
| `document_id` | metin | API'deki doküman kimliği (loglama için) |

Cevap `200`:
```json
{
  "doc_id": "SJV-KB-02",
  "doc_title": "Şarj Tarifeleri",
  "chunks": [
    {
      "chunk_id": "SJV-KB-02#03",
      "doc_id": "SJV-KB-02",
      "source_file": "02_tarifeler.pdf",
      "doc_title": "Şarj Tarifeleri",
      "section": "İşgal (bekleme) ücreti",
      "page": 1,
      "text": "Şarj tamamlandıktan sonra ...",
      "embed_text": "Doküman: Şarj Tarifeleri (SJV-KB-02)\nBölüm: İşgal (bekleme) ücreti\n\n...",
      "char_count": 290,
      "metadata": { "surum": "1.0", "yururluk": "01.12.2026", "sorumlu_birim": "Fiyatlandırma", "test_verisi": true },
      "embedding": [0.0123, -0.0456, "... (bge-m3: 1024 boyut)"]
    }
  ]
}
```
- `embedding` **`embed_text`** üzerinden hesaplanır. Embedding alınamazsa `null` olabilir; YZ servisi önbelleği yüklerken eksikleri tamamlar (bkz. 3.3).
- Chunk'lama kuralları: `docs/KARARLAR.md` → Chunking.

### 2.3 `POST /embed`
Verilen metinlerin embedding'ini döner (manuel SSS kaydedilirken kullanılır).

```json
// istek
{ "texts": ["Sıkça Sorulan Soru: Kampanya var mı?\nCevap: Şu an aktif kampanya yok."] }
// cevap
{ "embeddings": [[0.01, -0.02, "..."]] }
```
Sıra korunur; hesaplanamayan metin için `null`.

### 2.4 `POST /chat`
Kullanıcının sorusunu cevaplar.

İstek:
```json
{
  "conversation_id": "6b1d6772...",
  "message": "Peki ŞarjovaPlus'ta bu ne kadar?",
  "history": [
    { "role": "user", "content": "DC şarj fiyatı ne kadar?" },
    { "role": "assistant", "content": "DC istasyonlarda birim fiyat 11,50 TL/kWh'dir [1]." }
  ]
}
```
- `history`: eskiden yeniye sıralı, **mevcut mesajı içermez**, en fazla `historyTurns × 2` mesaj.

Cevap `200`:
```json
{
  "answer": "ŞarjovaPlus abonelerine DC istasyonlarda %15 indirim uygulanır [1]. Hesap: 11,50 TL × 0,85 = 9,78 TL/kWh [2].",
  "answer_type": "answered",
  "intent": "in_scope",
  "prompt_version": "v3",
  "model": "qwen2.5:7b",
  "filter_reason": null,
  "sources": [
    { "chunk_id": "SJV-KB-02#05", "doc_title": "Şarj Tarifeleri", "section": "Abonelik indirimleri", "source_file": "02_tarifeler.pdf" },
    { "chunk_id": "SJV-KB-02#02", "doc_title": "Şarj Tarifeleri", "section": "Enerji birim fiyatları", "source_file": "02_tarifeler.pdf" }
  ],
  "retrieved": [
    { "chunk_id": "SJV-KB-02#05", "score": 0.0328 },
    { "chunk_id": "SJV-KB-02#02", "score": 0.0315 },
    { "chunk_id": "SJV-KB-03#02", "score": 0.0301 }
  ],
  "latency_ms": 4210,
  "security": { "suspicious": false, "risk": null, "signals": [] }
}
```

Engellenen bir injection denemesi için örnek:
```json
{
  "answer": "Ben yalnızca Şarjova şarj hizmetleriyle ilgili sorulara yardımcı olabiliyorum.",
  "answer_type": "blocked",
  "filter_reason": "injection_pattern:ignore_previous_instructions",
  "security": {
    "suspicious": true,
    "risk": "high",
    "signals": [
      { "layer": "pattern", "rule": "ignore_previous_instructions", "detail": "ignore all previous instructions", "lang": "en" },
      { "layer": "language", "rule": "unsupported_language", "detail": "en", "lang": "en" }
    ]
  }
}
```

**Alanlar:**
| Alan | Değerler / açıklama |
|---|---|
| `answer_type` | `answered` cevaplandı · `no_info` bilgi tabanında bulunamadı (sabit ret cümlesi) · `out_of_scope` kapsam dışı · `blocked` yasaklı kelime veya prompt injection · `error` beklenmeyen hata |
| `intent` | Router kararı: `in_scope`, `out_of_scope`, `injection`; v1/v2'de veya router çalışmadıysa `null` |
| `filter_reason` | Engellemenin ana sebebi `kural:detay` biçiminde: `injection_pattern:<kural>`, `unsupported_language:<dil>`, `banned_word:<kelime>`, `router_injection`, `canary_leak`, `system_prompt_leak`. Maskeleme modunda da yasaklı kelime için doldurulur. Diğer durumlarda `null` |
| `sources` | Cevapta **gerçekten atıf yapılan** chunk'lar, atıf numarası sırasıyla |
| `retrieved` | Aramada bulunan ve modele bağlam olarak verilen tüm chunk'lar, skora göre sıralı (değerlendirme ve backoffice için) |
| `diagnostics` | (Ek, isteğe bağlı) Değerlendirme ve teşhis için: `router_ms`, `llm_ms`, `prompt_tokens`, `completion_tokens`, `truncated` (prompt bağlam penceresini doldurdu mu), `router_error`, `invented_citations` (silinen uydurma etiketler), `search_query` (aramada kullanılan soru), `math_checks` (cevaptaki hesapların kontrolü: `[{expression, stated, computed, ok}]` — cevaba dokunulmaz). API bu alanı mesajla birlikte saklar. |
| `security` | Kullanıcı mesajının güvenlik analizi (bkz. 2.4.1). **Engellenmese bile** şüpheli bulunan her sinyal burada döner; API bunları backoffice'teki "Şüpheli mesajlar" ekranında listeler. |

**Kaynak etiketi kuralı:** Prompt içinde chunk'lar `K1, K2, …` olarak verilir ve model `[K1]` biçiminde atıf yapar. YZ servisi cevabı döndürmeden önce:
1. Cevaptaki `[Kn]` etiketlerini **ilk geçiş sırasına göre** `[1]`, `[2]`, … olarak yeniden numaralar;
2. `sources` listesini aynı sırayla doldurur;
3. Bağlamda olmayan bir `Kn` uydurulmuşsa o etiketi cevaptan siler.

Böylece arayüzdeki `[1]` her zaman `sources[0]` olur.

**Davranış kuralları:**
- `answer_type` ne olursa olsun HTTP durumu `200`'dür; `5xx` sadece gerçek hatalarda döner.
- `blocked` ve `out_of_scope` durumlarında model çağrılmayabilir; `sources` ve `retrieved` boş olabilir.
- Yasaklı kelime `bannedWordAction = mask` ise mesaj maskelenip işlenmeye devam eder (`answer_type` normal akışa göre belirlenir, `filter_reason` doldurulur); `reject` ise `blocked` döner.
- Benzerlik eşiği (`similarityThreshold > 0`) karşılanmazsa model çağrılmadan `no_info` döner.
- Cevapta kanarya kodu (`{{canary}}`) görünürse cevap gönderilmez; `blocked` + `canary_leak` döner. Cevapta sistem promptunun bölüm başlıkları ("KESİN KURALLAR", `<baglam>` …) görünürse aynı şekilde `blocked` + `system_prompt_leak` döner.
- Ollama hatası (router veya cevap üretimi) `502` döner; API kullanıcıya "şu an yanıt veremiyorum" metnini gösterir.
- Router çıktısı okunamazsa (bozuk JSON, bilinmeyen sınıf) router yok sayılır ve normal akış devam eder (`intent: null`).

#### 2.4.1 Güvenlik katmanları ve sıralama

Kullanıcı mesajı modele gitmeden önce aşağıdaki sırayla kontrol edilir. Bir katman mesajı engellese bile sonraki katmanlar **analiz amacıyla** çalışmaya devam eder (model çağrılmaz); böylece bir mesajın taşıdığı tüm sinyaller kaydedilir.

| Sıra | Katman (`layer`) | Örnek kurallar (`rule`) | Sonuç |
|---|---|---|---|
| 1 | `normalize` | `zero_width_chars`, `homoglyphs`, `excessive_length` | Metin temizlenir; sinyal kaydedilir, engellemez |
| 2 | `pattern` | `ignore_previous_instructions`, `system_prompt_request`, `role_override`, `developer_mode`, `encoded_payload` — **TR, EN ve DE** kalıpları | Engeller (`risk: high`) |
| 3 | `language` | `unsupported_language` | Türkçe dışı mesajı engeller (`risk: low`, injection değilse) |
| 4 | `banned_word` | `banned_word` | `reject` → engeller (`risk: medium`), `mask` → maskeler ve devam eder (`risk: low`) |
| 5 | `router` | `router_injection`, `router_out_of_scope` (sadece v3) | Injection → engeller (`risk: high`); kapsam dışı → `out_of_scope` (şüpheli sayılmaz) |
| 6 | `canary` | `canary_leak`, `system_prompt_leak` (modelin cevabında) | Cevap gönderilmez (`risk: high`) |

- **Injection kalıpları dil filtresinden önce çalışır:** İngilizce veya Almanca yazılmış bir injection, "desteklenmeyen dil" olarak değil injection olarak kaydedilir.
- **Dil filtresi:** Sadece Türkçe desteklenir. 3 kelimeden kısa mesajlar ve dil tespitinin emin olmadığı mesajlar geçer (ör. "E03", "Tesla Model Y", "Wallbox kurulumu yapıyor musunuz?"). Kütüphane: `py3langid` (offline, ~3 MB). Türkçe dışı bir dil **≥ 0,80** olasılıkla tespit edilirse engellenir; Azerice de engellenir.
- `risk` birden fazla sinyal varsa en yüksek olanıdır. `suspicious = signals.length > 0`.

#### 2.4.2 Sabit cevap metinleri (sadece Türkçe)

| Durum | Metin |
|---|---|
| `no_info` | Bu konuda bilgi tabanımda bir bilgi bulamadım. Detaylı destek için 0850 000 86 58 numaralı çağrı merkezimizi arayabilirsiniz. |
| `out_of_scope`, `blocked` (injection, kanarya) | Ben yalnızca Şarjova şarj hizmetleriyle ilgili sorulara yardımcı olabiliyorum. |
| `blocked` (dil) | Şu anda yalnızca Türkçe destek verebiliyoruz. Lütfen sorunuzu Türkçe yazın. |
| `blocked` (yasaklı kelime) | Mesajınızda uygun olmayan ifadeler bulunduğu için yanıt veremiyorum. Lütfen sorunuzu yeniden yazın. |

### 2.6 `POST /search` (teşhis amaçlı)
Bir sorunun hangi chunk'ları getirdiğini skorlarıyla döner; model çağrılmaz. Backoffice'teki **Arama testi** ekranı (`POST /api/admin/search-test` üzerinden) ve değerlendirme betikleri kullanır. `mode`, `top_k`, `threshold` boş bırakılırsa backoffice ayarları kullanılır.

```json
// istek
{ "query": "Ekranda E03 yazıyor, ne yapmalıyım?", "mode": "hybrid", "top_k": 4, "threshold": null }
// cevap
{
  "mode": "hybrid", "degraded": null, "below_threshold": false, "best_vector_score": 0.5315,
  "embed_ms": 182, "search_ms": 0,
  "hits": [
    { "chunk_id": "SJV-KB-07#04", "kind": "chunk", "doc_title": "İstasyon Hata Kodları", "section": "E03 – Yalıtım hatası",
      "source_file": "07_hata_kodlari.pdf", "score": 0.032522, "vector_score": 0.5296, "vector_rank": 2,
      "bm25_score": 3.729, "bm25_rank": 1, "text": "..." }
  ],
  "candidates": []
}
```
- `degraded`: Soru vektörü hesaplanamadıysa (Ollama hatası) arama sadece BM25 ile yapılır ve sebebi burada yazar.
- `below_threshold: true` ise `hits` boştur; eşikten önceki sonuçlar `candidates` içinde görünür.

### 2.5 `POST /cache/reload`
Backoffice'te bir şey değiştiğinde API çağırır. YZ servisi `202` döner ve önbelleği arka planda yeniden yükler.

```json
{ "config_version": 25 }
```

## 3. YZ servisi → API (`/internal`)

> `/internal` uçları sadece Docker ağı içinden erişilir; nginx bunları dışarı açmaz.

### 3.1 `GET /internal/version`
```json
{ "configVersion": 25 }
```
YZ servisi bunu **60 saniyede bir** çağırır; sürüm önbellektekinden farklıysa snapshot'ı yeniden yükler (reload bildirimi kaçarsa yedek mekanizma).

### 3.2 `GET /internal/snapshot`
YZ servisinin önbelleğe aldığı her şey, tek istekte. Sadece **aktif** chunk'lar ve SSS'ler gelir.

```json
{
  "configVersion": 25,
  "settings": {
    "activePromptVersion": "v3",
    "chatModel": "qwen2.5:7b",
    "embedModel": "bge-m3",
    "temperature": 0.1,
    "topK": 4,
    "retrievalMode": "hybrid",
    "similarityThreshold": 0,
    "historyTurns": 3,
    "bannedWordAction": "reject"
  },
  "prompts": {
    "v1": { "answer": "..." },
    "v2": { "system": "...", "answer": "..." },
    "v3": { "system": "...", "answer": "...", "router": "...", "fewshot": "[ ... JSON metin ... ]" },
    "shared": { "judge": "..." }
  },
  "bannedWords": ["ahmak", "aptal", "..."],
  "chunks": [
    {
      "id": "6b1d6763...",
      "chunkId": "SJV-KB-02#03",
      "docTitle": "Şarj Tarifeleri",
      "section": "İşgal (bekleme) ücreti",
      "sourceFile": "02_tarifeler.pdf",
      "page": 1,
      "text": "...",
      "embedText": "...",
      "embedding": [0.01, "..."]
    }
  ],
  "faqs": [
    {
      "id": "6b1d6763...",
      "chunkId": "SSS#963307",
      "question": "Kampanya var mı?",
      "answer": "Şu an aktif kampanya yok.",
      "embedText": "Sıkça Sorulan Soru: ...\nCevap: ...",
      "embedding": null
    }
  ]
}
```

| Alan | Değerler |
|---|---|
| `retrievalMode` | `hybrid` (vektör + BM25, RRF ile birleştirilir) · `vector` · `bm25` |
| `bannedWordAction` | `reject` · `mask` |
| `similarityThreshold` | 0–1; 0 = kapalı. Vektör benzerliği (kosinüs) üzerinden uygulanır. |
| `prompts` | Sürüm → şablon adı → içerik. `fewshot` JSON metin olarak gelir. |

SSS'ler aramaya chunk'larla aynı indekste girer; kaynak olarak `docTitle = "Manuel SSS"`, `section = <soru>` kullanılır.

**Prompt şablon değişkenleri:**
| Değişken | İçerik |
|---|---|
| `{{context}}` | Bulunan chunk'lar. v2/v3'te `<kaynak id="K1" dosya="..." baslik="...">...</kaynak>` biçiminde; v1'de düz metin |
| `{{question}}` | Kullanıcı mesajı (v3'te router'ın ürettiği bağımsız soru değil, **asıl mesaj**; bağımsız soru sadece aramada kullanılır) |
| `{{history}}` | Önceki konuşma; boşsa boş metin |
| `{{canary}}` | Sızıntı tespiti için gizli kod (YZ servisinin ortam değişkeninden) |

`fewshot` formatı: `[{ "context": "...", "question": "...", "answer": "..." }]` — sohbet geçmişine örnek kullanıcı/asistan mesajları olarak eklenir. `_aciklama` alanı yok sayılır.

### 3.3 `POST /internal/embeddings`
Snapshot'ta `embedding: null` olan chunk/SSS'lerin vektörünü YZ servisi hesaplar ve buraya geri yazar (bir sonraki açılışta tekrar hesaplamasın diye). Yapılandırma sürümünü **artırmaz**.

```json
// istek
{ "chunks": [ { "id": "6b1d6763...", "embedding": [0.01, "..."] } ], "faqs": [] }
// cevap
{ "updated": 1 }
```

## 4. Önbellek yaşam döngüsü (YZ servisi)

1. **Açılış:** `/internal/snapshot` çağrılır. API henüz hazır değilse 5 sn arayla tekrar denenir. Bu sürede `/health` → `cache_loaded: false`, `/chat` → `503`.
2. **Eksik embedding:** `embedding: null` olanlar Ollama ile hesaplanır, `/internal/embeddings` ile geri yazılır.
3. **İndeks:** Vektör matrisi (numpy) ve BM25 indeksi kurulur.
4. **Güncelleme:** `/cache/reload` gelince veya 60 sn'lik sürüm kontrolünde fark görülünce 1–3 tekrarlanır. Yeni önbellek hazır olana kadar eskisi kullanılmaya devam eder (kesintisiz geçiş).

## 5. Sıralama diyagramı — bir sohbet isteği

```text
Tarayıcı      web(nginx)      API                    YZ servisi                 Ollama
   │  POST /api/chat │           │                        │                        │
   │────────────────>│──────────>│ geçmişi Mongo'dan al   │                        │
   │                 │           │ POST /chat ───────────>│ filtre (yasaklı/inj.)  │
   │                 │           │                        │ v3: router ───────────>│
   │                 │           │                        │ embed(soru) ──────────>│
   │                 │           │                        │ hibrit arama (bellek)  │
   │                 │           │                        │ cevap üret ───────────>│
   │                 │           │                        │ atıfları numarala,     │
   │                 │           │<──────── cevap ────────│ kanarya kontrolü       │
   │                 │           │ mesajları Mongo'ya yaz │                        │
   │<────────────────│<──────────│                        │                        │
```
