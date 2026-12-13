using MongoDB.Driver;
using Sarjova.Api.Data;
using Sarjova.Api.Models;

namespace Sarjova.Api.Services;

/// <summary>
/// Global ayarları okur/yazar ve YZ servisinin önbelleğini geçersiz kılar.
/// Bilgi tabanı, SSS, yasaklı kelime, prompt veya ayar değiştiğinde <see cref="BumpAsync"/> çağrılır:
/// ConfigVersion artar ve YZ servisine "yenile" bildirimi gider.
/// </summary>
public sealed class ConfigService(MongoContext db, AiServiceClient ai)
{
    public async Task<AppSettings> GetAsync(CancellationToken ct = default)
    {
        var settings = await db.Settings.Find(x => x.Id == AppSettings.GlobalId).FirstOrDefaultAsync(ct);
        if (settings is not null) return settings;

        settings = new AppSettings();
        await db.Settings.ReplaceOneAsync(x => x.Id == AppSettings.GlobalId, settings,
            new ReplaceOptions { IsUpsert = true }, ct);
        return settings;
    }

    public async Task<AppSettings> SaveAsync(AppSettings settings, CancellationToken ct = default)
    {
        var current = await GetAsync(ct);
        settings.Id = AppSettings.GlobalId;
        settings.ConfigVersion = current.ConfigVersion + 1;
        settings.UpdatedAt = DateTime.UtcNow;
        await db.Settings.ReplaceOneAsync(x => x.Id == AppSettings.GlobalId, settings,
            new ReplaceOptions { IsUpsert = true }, ct);
        _ = ai.NotifyReloadAsync(settings.ConfigVersion);
        return settings;
    }

    public async Task<long> BumpAsync(CancellationToken ct = default)
    {
        await GetAsync(ct); // kayıt yoksa oluştur
        var updated = await db.Settings.FindOneAndUpdateAsync(
            x => x.Id == AppSettings.GlobalId,
            Builders<AppSettings>.Update.Inc(x => x.ConfigVersion, 1).Set(x => x.UpdatedAt, DateTime.UtcNow),
            new FindOneAndUpdateOptions<AppSettings> { ReturnDocument = ReturnDocument.After }, ct);
        _ = ai.NotifyReloadAsync(updated.ConfigVersion);
        return updated.ConfigVersion;
    }
}
