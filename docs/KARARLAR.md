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
- **Arayüz:** Sade HTML + JavaScript, .NET API içinden servis edilir (varsayılan).

## 5. Backoffice kapsamı
PDF yükleme, chunk görüntüleme ve aktif/pasif, manuel SSS, yasaklı kelimeler, prompt sürümü ve parametreler, cevaplanamayan sorular listesi. Chunk metnini doğrudan düzenleme yok (kaynakla tutarsızlık yaratır; yerine manuel SSS).

## 6. Repo
GitHub: `oguzmusapasaoglu/sarjova-rag-assistant`. Değişiklikler ayrı dallarda yapılır ve pull request ile birleştirilir.

## 7. Sonraki adımlar (netleştirilecek)
- Kim neyi yazacak (Claude / Oğuz / Claude Code)
- Test seti ve metriklerin son hâli
