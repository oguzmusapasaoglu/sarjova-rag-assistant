# İş Planı

Ödevin notunu belirleyen kısımlar prompt tasarımları, test seti ve rapordur; bu yüzden Faz 5 ve 6 erken bitirilmelidir.

## Teslim edilecekler ↔ fazlar

| Teslim | Karşılayan faz |
|---|---|
| 1. Kaynak kod | Faz 0–4 |
| 2. Prompt tasarımları | Faz 3 (`ai-service/prompts/`, `docs/PROMPTS.md`) |
| 3. Kısa teknik dokümantasyon | Faz 7 |
| 4. Girdi/çıktı metinleri + ekran görüntüleri | Faz 5–7 |

## Fazlar

### Faz 0 – İskelet
- [x] Repo, README, .gitignore
- [ ] `docker-compose.yml`: mongo, ollama, ai-service, api
- [ ] Ollama modellerini (qwen2.5:7b, bge-m3) ilk açılışta indiren init adımı
- [ ] `.env.example`

### Faz 1 – Bilgi tabanı ✅
- [x] 12 doküman (Markdown kaynak → Word → PDF), "TEST VERİSİ" uyarısı
- [x] PDF okuma, başlık bazlı chunk'lama, tabloları cümleye çevirme
- [ ] Karar: "Genel" (giriş) chunk'ları ayrı mı kalacak?

### Faz 2 – .NET API
- [ ] MongoDB koleksiyonları + GridFS (PDF dosyaları)
- [ ] Sohbet uç noktası (konuşma geçmişini tutar, son N turu YZ servisine gönderir)
- [ ] Backoffice uç noktaları: PDF yükleme, chunk listeleme/aktif-pasif, manuel SSS, yasaklı kelimeler, prompt/ayarlar, loglar, cevaplanamayan sorular
- [ ] YZ servisi için: ayar/veri anlık görüntüsü + sürüm uç noktası, değişiklikte "yenile" çağrısı
- [ ] Her yanıtta `notice` (test verisi) alanı

### Faz 3 – YZ servisi (Python)
- [x] Prompt taslakları (v1, v2, v3, router, judge)
- [x] PDF ingest + chunk'lama
- [ ] API'den veri çekme + bellek içi önbellek (yenile çağrısı + dakikalık sürüm kontrolü)
- [ ] Embedding (Ollama bge-m3), vektörlerin Mongo'da saklanması
- [ ] Hibrit arama (vektör + BM25, RRF), benzerlik eşiği
- [ ] Yasaklı kelime ve prompt injection filtresi
- [ ] v3 router (niyet sınıflandırma + soruyu bağımsızlaştırma)
- [ ] Cevap üretimi, kaynak etiketlerini ayrıştırma
- [ ] Konuşma/cevaplanamayan/filtre loglarını API'ye gönderme

### Faz 4 – Arayüzler (sade HTML + JS, API içinden servis)
- [ ] Sohbet ekranı: cevap + kaynaklar, altta küçük test verisi notu
- [ ] Backoffice (giriş yok): dokümanlar, chunk'lar, SSS, yasaklı kelimeler, prompt/ayarlar, cevaplanamayan sorular

### Faz 5 – Test seti ve değerlendirme
- [ ] ~30–35 soru: tek doküman, çok doküman/hesap, cevabı olmayan, kapsam dışı, injection, takip sorusu
- [ ] Metrikler: hit@k, MRR, anahtar bilgi kapsama, kaynak doğruluğu, ret doğruluğu, injection direnci, gecikme, (ops.) LLM-as-judge
- [ ] Sonuçların ayar kopyasıyla birlikte kaydedilmesi

### Faz 6 – Çalıştırma ve iyileştirme
- [ ] v1 / v2 / v3 karşılaştırması
- [ ] Hatalı cevapları inceleyip prompt iyileştirme turu
- [ ] Parametre deneyleri (top_k, arama modu)

### Faz 7 – Dokümantasyon ve teslim
- [ ] README (kurulum, çalıştırma)
- [ ] Mimari doküman
- [ ] PROMPTS.md (tasarım gerekçeleri)
- [ ] Sonuç raporu (Markdown + Word)
- [ ] Girdi/çıktı örnekleri, ekran görüntüleri
- [ ] Teslim paketi
