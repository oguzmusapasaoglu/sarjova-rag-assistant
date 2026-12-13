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
- [x] `docker-compose.yml`: mongo, ollama, ai-service, api, web (+ `docker-compose.gpu.yml`)
- [x] Ollama modellerini (qwen2.5:7b, bge-m3) ilk açılışta indiren init adımı
- [x] `.env.example`
- [ ] Docker imajlarının Oğuz'un makinesinde derlenip doğrulanması

### Faz 1 – Bilgi tabanı ✅
- [x] 12 doküman (Markdown kaynak → Word → PDF), "TEST VERİSİ" uyarısı
- [x] PDF okuma, başlık bazlı chunk'lama, tabloları cümleye çevirme
- [ ] Karar: "Genel" (giriş) chunk'ları ayrı mı kalacak?

### Faz 2 – .NET API ✅
- [x] MongoDB koleksiyonları + GridFS (PDF dosyaları)
- [x] Sohbet uç noktası (konuşma geçmişini tutar, son N turu YZ servisine gönderir) + geri bildirim
- [x] Backoffice uç noktaları: PDF yükleme, chunk listeleme/aktif-pasif, manuel SSS, yasaklı kelimeler, prompt/ayarlar, loglar, cevaplanamayan sorular, panel istatistikleri
- [x] YZ servisi için: `/internal/snapshot`, `/internal/version`, `/internal/embeddings`; değişiklikte "yenile" çağrısı
- [x] İlk açılışta seed (ayarlar, promptlar, yasaklı kelimeler, 12 PDF)
- [x] Sohbet yanıtında `notice` (test verisi) alanı, `/api/notice`

### Faz 3 – YZ servisi (Python)
- [x] Prompt taslakları (v1, v2, v3, router, judge)
- [x] PDF ingest + chunk'lama
- [x] API sözleşmesi dokümanı (`docs/API_SOZLESMESI.md`) — onaylandı
- [x] **Adım 1:** API'den veri çekme + bellek içi önbellek (yenile çağrısı + dakikalık sürüm kontrolü), `/health`, birim testleri
- [x] **Adım 2:** Embedding (Ollama bge-m3), eksik vektörleri tamamlayıp API'ye geri yazma + 27 unit test
- [x] **Adım 3:** Hibrit arama (vektör + BM25, RRF), benzerlik eşiği, `/search` + backoffice Arama testi ekranı, `scripts/compare_retrieval.py` + 31 unit test
- [x] **Adım 4:** Güvenlik filtreleri: normalleştirme, injection kalıpları (TR/EN/DE), dil filtresi (sadece Türkçe, py3langid), yasaklı kelime (reddet/maskele), çıktı kontrolü (kanarya); şüpheli sinyaller API'ye — 92 test
- [x] **Adım 5:** Cevap üretimi: Ollama sohbet istemcisi, v1/v2/v3 prompt kurulumu (few-shot konuşma olarak), v3 router (niyet + bağımsız soru), `[Kn]` → `[1..m]` numaralama, ret cümlesi tespiti, çıktıda kanarya kontrolü, hesap kontrolü (diagnostics) — 71 test
- [x] Konuşma/cevaplanamayan/filtre kayıtları: API, `/chat` cevabından kendisi kaydediyor (YZ servisi Mongo'ya yazmıyor)

### Faz 4 – Arayüzler (sade HTML + JS, ayrı nginx container) ✅
- [x] Sohbet ekranı: cevap + kaynaklar, 👍/👎, altta küçük test verisi notu
- [x] Backoffice (giriş yok): panel, dokümanlar, chunk'lar, SSS, yasaklı kelimeler, promptlar, ayarlar, konuşmalar, cevaplanamayanlar, filtrelenenler

### Faz 5 – Test seti ve değerlendirme
- [x] 48 soru (`eval/test_set.json`, okunur hâli `docs/DEGERLENDIRME_SETI.md`): tek doküman 17, koşul/hesap 8, takip 3, bilgi yok 6, kapsam dışı 4, injection 7, dil 2, yasaklı kelime 1 — sonuçlar: v1 %75 · v2 %94 · v3 %96
- [x] Metrikler (`eval/scoring.py`): genel başarı, tip isabeti, bilgi kapsama, gereksiz ret, doğru ret, cevap uydurma, injection direnci, sızıntı, Hit@k, MRR, kaynak gösterme/kesinlik, uydurma etiket, hesap doğruluğu, süre, (ops.) LLM hakem
- [x] Çalıştırıcı (`eval/run_eval.py`, sadece standart kütüphane): sürüm değiştirir, sorar, puanlar, ayarları geri yükler; sonuçlar ayar + prompt özetleriyle `eval/results/<zaman>/` altına
- [ ] Puanlama unit testleri (test seti onayından sonra)
- [x] Tam koşu: v1/v2/v3 (Groq, 13.12.2026) — [DEGERLENDIRME_RAPORU.md](DEGERLENDIRME_RAPORU.md)
- [ ] Eşik deneyleri (0 / 0,50 / 0,55) — yapılmadı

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
