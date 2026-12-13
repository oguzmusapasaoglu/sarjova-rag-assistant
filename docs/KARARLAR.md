# Proje Kararları

Bu dosya, ödev boyunca birlikte aldığımız kararları kaydeder. Rapor yazılırken kaynak olarak kullanılır.

## 1. Senaryo
- Sektör: elektrikli araç şarj ağı. Kullanım senaryosu: müşteri destek asistanı (RAG).
- Şirket adı: **Şarjova** (kurgusal). İlk aday olan "VoltaYol", piyasadaki Volta Charging ve Volti markalarına benzediği için değiştirildi.
- Bilgi tabanı: 12 doküman (SJV-KB-01…12), Word + PDF. RAG'in kaynağı PDF dosyaları.
- Fiyatlar piyasa ortalamasına yakın tutuldu ve değiştirilmedi.

## 2. Test verisi uyarısı (ZORUNLU)
Tüm şirket bilgileri kurgusaldır. Telefon numarası (0850 000 86 58) bilerek gerçekçi bırakıldı; bu yüzden uyarı her yerde açıkça görünmelidir:
- [x] Her dokümanın başında sarı "TEST VERİSİ" uyarı kutusu, altbilgide "TEST VERİSİ" notu.
- [x] Uyarı kutusu chunk'lara alınmaz (arama sonuçlarını kirletmesin); her chunk'ın metadata'sında `test_verisi: true` bulunur.
- [x] `ai-service/app/config.py` içinde tek kaynak metin: `TEST_DATA_NOTICE`.
- [ ] Sohbet arayüzünde küçük, sade bir not (büyük bant DEĞİL): sayfanın altında veya üstünde tek satır,
      "Bu uygulama test verisi ile çalışmaktadır. Veriler hiçbir kurum veya kuruluşu temsil etmemektedir."
      Her zaman görünür, ama göze batmayan küçük yazı.
- [ ] API yanıtlarında `notice` alanı (Python servisi ve .NET API).
- [ ] README, rapor (Markdown + Word) ve ekran görüntülerinde uyarı görünür olmalı.

E-posta adresleri `.example` uzantılıdır (RFC 2606 ile dokümantasyon için ayrılmıştır, kimseye ait olamaz). Dokümanlarda adres, vergi no, MERSİS veya IBAN yoktur.

## 3. Chunking
- Başlık bazlı (structure-aware) chunking; her bölüm başlığı bir chunk.
- Her chunk'ın başına "Doküman / Bölüm" bağlam başlığı eklenir.
- Tablolar satır satır "Sütun: değer" cümlelerine çevrilir.
- Maks 900 karakter; aşılırsa paragraf sınırından bölünür + 1 paragraf overlap.
- Açık konu: ilk başlıktan önceki giriş metinleri ("Genel" chunk'ları) ayrı mı kalsın, yoksa dokümanın tüm chunk'larına mı eklensin?

## 4. Mimari
- **Bileşenler:** Sohbet arayüzü, backoffice (giriş/kullanıcı yönetimi yok, basit), .NET API, Python YZ servisi, MongoDB, Ollama. Hepsi Docker Compose ile çalışır.
- **MongoDB'nin tek sahibi .NET API'dir.** PDF dosyaları (GridFS), chunk'lar ve embedding vektörleri, SSS, yasaklı kelimeler, promptlar, ayarlar, loglar ve test sonuçları orada tutulur.
- **YZ servisi Mongo'ya bağlanmaz;** ihtiyaç duyduğu her şeyi API'den alır ve bellekte önbelleğe alır (varsayılan, onay bekliyor).
- **Önbellek tazeleme:** Backoffice'te değişiklik olunca API, YZ servisine "yenile" çağrısı yapar; ayrıca dakikada bir sürüm kontrolü (varsayılan, onay bekliyor).
- **Konuşma geçmişi** .NET API'de tutulur; her sohbet isteğiyle son N tur YZ servisine gönderilir (YZ servisi stateless).
- **PDF yükleme:** Backoffice → API (GridFS) → YZ servisi chunk'lar ve embedding'i çıkarır → API'ye geri gönderir → Mongo.
- **Loglar:** Konuşma kayıtları, cevaplanamayan sorular, filtreye takılan mesajlar ve test sonuçları (ayar kopyasıyla) API'ye yazılır.
- **Arayüz:** Sade HTML + CSS + JavaScript (framework yok). Sohbet ekranı ve backoffice **ayrı bir web container'ında (nginx)** çalışır; nginx `/api` isteklerini API'ye yönlendirir, `/internal` dışarı açılmaz.
- **.NET:** .NET 10 LTS, tek proje Minimal API (`api/Sarjova.Api`), MongoDB.Driver 3.x, OpenAPI + Scalar (`/docs`).
- **Docker:** Her şey Docker Compose içinde, Ollama dahil (hocanın bilgisayarında Ollama kurulu olmayabilir). Modeller ilk açılışta `ollama-init` ile indirilir. NVIDIA GPU desteği isteğe bağlı `docker-compose.gpu.yml` ekiyle.
- **Seed:** API ilk açılışta indeksleri, varsayılan ayarları, promptları (`ai-service/prompts`), varsayılan yasaklı kelimeleri ve 12 PDF'i (`ai-service/knowledge_base`) kendiliğinden yükler. Hoca için tek komut: `docker compose up -d --build`.
- **İş bölümü:** YZ servisi (Python) Oğuz ile birlikte adım adım yazılır. .NET API, arayüzler ve Docker Claude'da. Şu an `ai-service/app/main.py` geçici bir iskelet: PDF chunk'lama gerçek, sohbet cevabı yer tutucu.
- **Çalışma akışı:** Önce Oğuz'un bilgisayarında (`C:\Dev\SarjovaRagAssistantSolutions`) ayağa kaldırılır, sonra GitHub'a push edilir.

## 5. Backoffice kapsamı
PDF yükleme, chunk görüntüleme ve aktif/pasif, manuel SSS, yasaklı kelimeler, prompt sürümü ve parametreler, cevaplanamayan sorular listesi. Chunk metnini doğrudan düzenleme yok (kaynakla tutarsızlık yaratır; yerine manuel SSS).

## 6. Repo
GitHub: `oguzmusapasaoglu/sarjova-rag-assistant`. Değişiklikler ayrı dallarda yapılır ve pull request ile birleştirilir.

## 7. Test yöntemi
Playmetric'teki yöntem: unit testler için önce numaralı senaryo listesi çıkarılır, Oğuz onaylar, testler sonra yazılır; beklenen değerler koddan değil iş kuralından (sözleşme, kararlar) gelir; test kalitesi mutation testing ile ölçülür (mutmut / Stryker.NET). Son kullanıcı testleri rol bazlı yolculuklardan ve "yaramazlıklardan" üretilir. Ayrıntılar: `docs/TEST_SENARYOLARI.md`.

## 8. Sonraki adımlar (netleştirilecek)
- API ↔ YZ servisi sözleşmesi (`docs/API_SOZLESMESI.md`) — API ve backoffice bittikten sonra yazılıp onaylanacak
- Test seti ve metriklerin son hâli

## Güvenlik filtreleri (Adım 4, 12.12.2026)
- **Dil tespiti:** py3langid (~3 MB). lingua (292 MB) test vakalarında aynı isabeti verdi ama imajı şişiriyordu.
- **Dil kuralı:** Sadece Türkçe. Türkçe dışı bir dil **≥ 0,80** olasılıkla tespit edilirse engellenir; 3 kelimeden kısa mesajlara dil kontrolü yapılmaz. **Azerice de engellenir.** Ret metni yalnızca Türkçe.
- **Injection:** Kalıplar TR/EN/DE; hangi dilde yazılırsa yazılsın önce injection kontrolü yapılır ve kayıt sebebi injection olur.
- **Engellemeyen anahtar kelimeler** ("prompt", "talimatların", "chatgpt", "LLM"): "geçti ama şüpheli", düşük risk.
- **Yasaklı kelime önek eşleşmesi** (4+ harf, Türkçe ekler için) korunur; zararsız türevler için istisna listesi: `aptalca`, `salakça` (`app/guardrails.py` → `BANNED_WORD_EXCEPTIONS`).

## Cevap üretimi (Adım 5, 12.12.2026)
- **Few-shot örnekleri** sistem mesajının içine değil, gerçek bir konuşma gibi kullanıcı/asistan mesaj çiftleri olarak verilir.
- **Router çıktısı okunamazsa** router yok sayılır, normal akış devam eder (kullanıcı cevapsız kalmaz).
- **Cevap modeline giden soru** kullanıcının (temizlenmiş) mesajıdır + geçmiş; router'ın bağımsız sorusu yalnızca aramada kullanılır.
- **Geçmişteki `[1]` atıfları** prompta konmadan silinir (modeli eski numaraları kullanmaya özendirmesin).
- **Bağlam penceresi** `num_ctx = 8192` açıkça verilir; pencere dolarsa `diagnostics.truncated = true`.
- **Çıktıda sistem promptu başlıkları** görünürse de cevap gönderilmez (`system_prompt_leak`).
- **Prompt seed:** Backoffice'ten elle düzenlenmemiş şablonlar açılışta dosyadan güncellenir; düzenlenenler (`Customized`) korunur.
- **Few-shot düzeltmesi:** Örnek 2'nin cevabında bağlamda olmayan bir cümle vardı (modele uydurmayı öğretiyordu), silindi.
- **Test sızıntısı kuralı:** Prompt örneklerinde test setindeki soruların sayıları/konuları kullanılmaz.
- **Zaman aşımı:** Ollama isteği başına 300 sn, API → YZ servisi 600 sn, nginx 630 sn. GPU'suz makinede ilk cevap (model yükleme dahil) 3 dk'yı aştı; GPU'da birkaç saniye.
- **Router "kapsam dışı" derse kapsam dışıdır** (13.12.2026): ikinci bir kontrol yapılmaz; cevap `out_of_scope` olarak kaydedilir ve backoffice "Kapsam dışı" ekranında görünür. Yanlış sınıflandırmalar değerlendirmede ölçülür.
- **Hesap kontrolü** (13.12.2026): Cevaptaki "a × b = c" işlemleri Python ile yeniden hesaplanır; sonuç yalnızca `diagnostics.math_checks`'e yazılır, cevap değiştirilmez. API bunu saklar (`Diagnostics.MathError`), backoffice konuşma detayında ✗ ile gösterir.

## Cevap üretimi sağlayıcısı: Ollama veya Gemini (13.12.2026)
- **Seçim backoffice > Ayarlar'dan** (kullanıcı kararı: env'den değil, uygulama ayarından): `LlmProvider` (Ollama | Gemini), `GeminiModel`, `GeminiFallbackModel`. Snapshot ile YZ servisine gider; yeniden başlatma gerekmez, değerlendirme betiği `--provider` ile değiştirebilir.
- **Gizli bilgi `.env`'de:** `GEMINI_API_KEY` (ve `GEMINI_THINKING_LEVEL`) veritabanına/backoffice'e konmaz, git'e girmez. Anahtar yokken Gemini seçilirse API ayarı kaydetmez (YZ servisi `/health` → `llm.gemini_key_configured`).
- **Sadece cevap üretimi değişir;** embedding her durumda Ollama'da (bge-m3) — embedding modeli değişirse tüm chunk vektörleri yeniden hesaplanmalı.
- **Sebep:** GPU'suz (veya GPU'yu container'a geçiremeyen) makinede qwen2.5:7b cevap başına dakikalar sürüyor; değerlendirme 144 soru. Pizza chatbot'taki Gemini yapısı alındı.
- **Gemini yapısı (pizza chatbot'tan sadeleştirildi):** `google-genai` SDK; ana → yedek model; 500/503/504 → aynı modelde bir tekrar, sonra yedek; 429 kısa bekleme (≤ 20 sn) → bekle ve tekrar, uzun (günlük kota) → beklemeden yedek ve model 10 dk atlanır; 400/401/403 → doğrudan hata. Gemini istemcisi ilk ihtiyaçta oluşturulur: anahtar olmasa da Ollama modunda servis çalışır.
- **`ollama-init`:** `.env`'de `PULL_CHAT_MODEL=false` ise 4,7 GB'lık sohbet modelini indirmez (sadece Gemini kullanılacaksa).
- **Cevaptaki `model` alanı** cevabı gerçekten üreten modeldir (yedek devreye girdiyse o görünür).
- **Değerlendirme:** Gemini'de sorular arası varsayılan 2 sn bekleme (ücretsiz katmanın dakikalık sınırı); LLM hakem Gemini modunda atlanır.
- Not: Gemini'ye giden içerik kurgusal test verisidir (Şarjova); gerçek kişi/kurum verisi yoktur.

## Groq sağlayıcısı (13.12.2026)
- Değerlendirme koşusunda Gemini'nin ücretsiz günlük kotası iki modelde de doldu (429 RESOURCE_EXHAUSTED); kota ertesi gün sıfırlanıyor. Pizza chatbot'taki yedek sağlayıcı **Groq** üçüncü seçenek olarak eklendi (backoffice > Ayarlar > Cevap üretimi).
- OpenAI uyumlu API, `openai/gpt-oss-120b` → yedek `openai/gpt-oss-20b` (kota model başına). `reasoning_effort: low`; JSON modu router için çalışıyor (doğrulandı).
- Ücretsiz katman: model başına dakikada 8.000 token, günde 1.000 istek. 429'daki bekleme ≤ 65 sn ise beklenip aynı modelle tekrar denenir (dakikalık pencere), daha uzunsa yedek modele geçilir.
- Anahtar `.env`'de (`GROQ_API_KEY`); anahtar yokken Groq seçilirse API kaydetmez.
- Değerlendirme betiği üst üste 3 hata alırsa durur (kota dolunca eksik sonuç üretmesin).
