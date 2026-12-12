using MongoDB.Driver;
using Sarjova.Api.Data;
using Sarjova.Api.Models;

namespace Sarjova.Api.Services;

public sealed record FaqInput(string Question, string Answer, bool Active = true);

/// <summary>Manuel SSS kayıtları. Kaydedilirken embedding'i YZ servisinden alınır;
/// YZ servisi o an erişilemezse embedding boş kalır ve YZ servisi yüklerken tamamlar.</summary>
public sealed class FaqService(MongoContext db, AiServiceClient ai, ConfigService config, ILogger<FaqService> logger)
{
    public Task<List<Faq>> ListAsync(CancellationToken ct) =>
        db.Faqs.Find(FilterDefinition<Faq>.Empty).SortByDescending(x => x.UpdatedAt).ToListAsync(ct);

    public async Task<Faq> CreateAsync(FaqInput input, CancellationToken ct)
    {
        var faq = new Faq { Question = input.Question.Trim(), Answer = input.Answer.Trim(), Active = input.Active };
        faq.Embedding = await TryEmbedAsync(faq, ct);
        await db.Faqs.InsertOneAsync(faq, cancellationToken: ct);
        await config.BumpAsync(ct);
        return faq;
    }

    public async Task<Faq?> UpdateAsync(string id, FaqInput input, CancellationToken ct)
    {
        var faq = await db.Faqs.Find(x => x.Id == id).FirstOrDefaultAsync(ct);
        if (faq is null) return null;

        var textChanged = faq.Question != input.Question.Trim() || faq.Answer != input.Answer.Trim();
        faq.Question = input.Question.Trim();
        faq.Answer = input.Answer.Trim();
        faq.Active = input.Active;
        faq.UpdatedAt = DateTime.UtcNow;
        if (textChanged || faq.Embedding is null)
            faq.Embedding = await TryEmbedAsync(faq, ct);

        await db.Faqs.ReplaceOneAsync(x => x.Id == id, faq, cancellationToken: ct);
        await config.BumpAsync(ct);
        return faq;
    }

    public async Task<bool> DeleteAsync(string id, CancellationToken ct)
    {
        var result = await db.Faqs.DeleteOneAsync(x => x.Id == id, ct);
        if (result.DeletedCount == 0) return false;
        await config.BumpAsync(ct);
        return true;
    }

    public static string EmbedText(Faq faq) => $"Sıkça Sorulan Soru: {faq.Question}\nCevap: {faq.Answer}";

    private async Task<float[]?> TryEmbedAsync(Faq faq, CancellationToken ct)
    {
        try
        {
            var result = await ai.EmbedAsync([EmbedText(faq)], ct);
            return result.FirstOrDefault();
        }
        catch (Exception ex)
        {
            logger.LogWarning("SSS embedding'i alınamadı, YZ servisi daha sonra tamamlayacak: {Message}", ex.Message);
            return null;
        }
    }
}
