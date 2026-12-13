using Microsoft.Extensions.Options;
using MongoDB.Driver;
using Sarjova.Api.Data;
using Sarjova.Api.Models;
using Sarjova.Api.Options;

namespace Sarjova.Api.Services;

/// <summary>
/// Uygulama ilk açıldığında veritabanını hazırlar; böylece `docker compose up` tek başına yeterli olur:
///  1. İndeksler
///  2. Varsayılan ayarlar (CHAT_MODEL / EMBED_MODEL ortam değişkenlerinden)
///  3. Prompt şablonları (prompts klasöründen, sadece koleksiyon boşsa)
///  4. Varsayılan yasaklı kelimeler (sadece koleksiyon boşsa)
///  5. Bilgi tabanı PDF'leri (YZ servisi hazır olunca, henüz yüklenmemiş olanlar)
/// Arka planda çalışır; API bu sırada isteklere cevap vermeye devam eder.
/// </summary>
public sealed class SeedService(
    IServiceScopeFactory scopes,
    IOptions<SeedOptions> seedOptions,
    IConfiguration configuration,
    ILogger<SeedService> logger) : BackgroundService
{
    private readonly SeedOptions _opt = seedOptions.Value;

    protected override async Task ExecuteAsync(CancellationToken ct)
    {
        try
        {
            using var scope = scopes.CreateScope();
            var db = scope.ServiceProvider.GetRequiredService<MongoContext>();

            await RetryAsync(() => db.EnsureIndexesAsync(ct), "MongoDB indeksleri", ct);
            if (!_opt.Enabled) return;

            await SeedSettingsAsync(db, ct);
            await SeedPromptsAsync(db, scope.ServiceProvider.GetRequiredService<ConfigService>(), ct);
            await SeedBannedWordsAsync(db, ct);
            await SeedDocumentsAsync(scope.ServiceProvider, ct);
        }
        catch (OperationCanceledException) when (ct.IsCancellationRequested) { }
        catch (Exception ex)
        {
            logger.LogError(ex, "Seed işlemi başarısız");
        }
    }

    private async Task SeedSettingsAsync(MongoContext db, CancellationToken ct)
    {
        if (await db.Settings.Find(x => x.Id == AppSettings.GlobalId).AnyAsync(ct)) return;
        var settings = new AppSettings
        {
            ChatModel = configuration["CHAT_MODEL"] ?? "qwen2.5:7b",
            EmbedModel = configuration["EMBED_MODEL"] ?? "bge-m3",
        };
        await db.Settings.InsertOneAsync(settings, cancellationToken: ct);
        logger.LogInformation("Varsayılan ayarlar oluşturuldu");
    }

    /// <summary>
    /// Prompt şablonlarını prompts klasöründen yükler. Yeni şablon eklenir; backoffice'ten elle düzenlenmemiş
    /// (Customized = false) şablonun içeriği dosyadan farklıysa güncellenir. Böylece repodaki prompt iyileştirmeleri
    /// mevcut veritabanına da ulaşır, ama kullanıcının backoffice'te yaptığı değişiklik ezilmez.
    /// </summary>
    private async Task SeedPromptsAsync(MongoContext db, ConfigService configService, CancellationToken ct)
    {
        if (string.IsNullOrWhiteSpace(_opt.PromptsDir) || !Directory.Exists(_opt.PromptsDir)) return;

        var existing = (await db.Prompts.Find(FilterDefinition<PromptTemplate>.Empty).ToListAsync(ct))
            .ToDictionary(x => (x.Version, x.Name));
        int added = 0, updated = 0;
        foreach (var file in Directory.EnumerateFiles(_opt.PromptsDir, "*.*", SearchOption.AllDirectories)
                     .Where(f => f.EndsWith(".txt") || f.EndsWith(".json")))
        {
            var relative = Path.GetRelativePath(_opt.PromptsDir, file);
            var dir = Path.GetDirectoryName(relative);
            var version = string.IsNullOrEmpty(dir) ? "shared" : dir;
            var name = Path.GetFileNameWithoutExtension(file);
            var content = await File.ReadAllTextAsync(file, ct);

            if (!existing.TryGetValue((version, name), out var current))
            {
                await db.Prompts.InsertOneAsync(new PromptTemplate { Version = version, Name = name, Content = content },
                    cancellationToken: ct);
                added++;
            }
            else if (!current.Customized && current.Content != content)
            {
                await db.Prompts.UpdateOneAsync(x => x.Id == current.Id,
                    Builders<PromptTemplate>.Update.Set(x => x.Content, content).Set(x => x.UpdatedAt, DateTime.UtcNow),
                    cancellationToken: ct);
                updated++;
            }
        }
        if (added + updated > 0)
        {
            logger.LogInformation("Prompt şablonları: {Added} eklendi, {Updated} dosyadan güncellendi", added, updated);
            await configService.BumpAsync(ct);
        }
    }

    private async Task SeedBannedWordsAsync(MongoContext db, CancellationToken ct)
    {
        if (_opt.DefaultBannedWords.Count == 0) return;
        if (await db.BannedWords.Find(FilterDefinition<BannedWord>.Empty).AnyAsync(ct)) return;
        await db.BannedWords.InsertManyAsync(
            _opt.DefaultBannedWords.Distinct().Select(w => new BannedWord { Word = w.Trim().ToLowerInvariant() }),
            cancellationToken: ct);
        logger.LogInformation("{Count} varsayılan yasaklı kelime yüklendi", _opt.DefaultBannedWords.Count);
    }

    private async Task SeedDocumentsAsync(IServiceProvider sp, CancellationToken ct)
    {
        var db = sp.GetRequiredService<MongoContext>();

        // 1) Klasörde olup henüz yüklenmemiş PDF'ler
        var pending = new List<string>();
        if (!string.IsNullOrWhiteSpace(_opt.KnowledgeBaseDir) && Directory.Exists(_opt.KnowledgeBaseDir))
        {
            var existing = (await db.Documents.Find(FilterDefinition<KbDocument>.Empty)
                .Project(x => x.FileName).ToListAsync(ct)).ToHashSet();
            pending = Directory.EnumerateFiles(_opt.KnowledgeBaseDir, "*.pdf")
                .Where(f => !existing.Contains(Path.GetFileName(f)))
                .OrderBy(f => f)
                .ToList();
        }

        // 2) Daha önce yüklenmiş ama işlenememiş (Failed) ya da işlenirken yarıda kalmış (Processing) dokümanlar.
        //    Örn. YZ servisi o sırada kapalıydı veya yeniden başladı. Dosya GridFS'te olduğu için yeniden işlenebilir.
        var unfinished = await db.Documents
            .Find(x => x.Status == DocumentStatus.Failed || x.Status == DocumentStatus.Processing)
            .Project(x => x.Id).ToListAsync(ct);

        if (pending.Count == 0 && unfinished.Count == 0) return;

        var ai = sp.GetRequiredService<AiServiceClient>();
        logger.LogInformation("{New} yeni, {Retry} yarım kalmış doküman işlenecek; YZ servisi bekleniyor…",
            pending.Count, unfinished.Count);
        var deadline = DateTime.UtcNow.AddSeconds(_opt.AiWaitSeconds);
        while (!await ai.IsHealthyAsync(ct))
        {
            if (DateTime.UtcNow > deadline)
            {
                logger.LogWarning("YZ servisi {Seconds} sn içinde hazır olmadı; dokümanlar backoffice'ten yüklenebilir", _opt.AiWaitSeconds);
                return;
            }
            await Task.Delay(TimeSpan.FromSeconds(5), ct);
        }

        var documents = sp.GetRequiredService<DocumentService>();
        foreach (var path in pending)
        {
            await using var stream = File.OpenRead(path);
            try
            {
                var doc = await documents.UploadAsync(Path.GetFileName(path), stream, "seed", ct);
                logger.LogInformation("Seed: {File} → {Status}", doc.FileName, doc.Status);
            }
            catch (DuplicateDocumentException) { }
        }

        foreach (var id in unfinished)
        {
            var doc = await documents.ReprocessAsync(id, ct);
            if (doc is not null)
                logger.LogInformation("Yeniden işlendi: {File} → {Status}", doc.FileName, doc.Status);
        }
    }

    private async Task RetryAsync(Func<Task> action, string what, CancellationToken ct)
    {
        for (var attempt = 1; ; attempt++)
        {
            try { await action(); return; }
            catch (Exception ex) when (attempt < 30 && !ct.IsCancellationRequested)
            {
                logger.LogWarning("{What} denemesi {Attempt} başarısız: {Message}", what, attempt, ex.Message);
                await Task.Delay(TimeSpan.FromSeconds(2), ct);
            }
        }
    }
}
