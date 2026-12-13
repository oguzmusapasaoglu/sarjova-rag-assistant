using MongoDB.Driver;
using Sarjova.Api.Data;
using Sarjova.Api.Models;
using Sarjova.Api.Services;

namespace Sarjova.Api.Endpoints;

public sealed record EmbeddingUpdate(string Id, float[] Embedding);
public sealed record EmbeddingBackfillRequest(List<EmbeddingUpdate>? Chunks, List<EmbeddingUpdate>? Faqs);

/// <summary>
/// YZ servisinin kullandığı uç noktalar. YZ servisi Mongo'ya bağlanmaz; ihtiyacı olan her şeyi buradan
/// tek seferde alır (snapshot) ve belleğinde tutar. /internal/version ile değişiklik olup olmadığını kontrol eder.
/// Not: Bu uçlar dışarıya açılmamalıdır; nginx yalnızca /api yolunu yönlendirir.
/// </summary>
public static class InternalEndpoints
{
    public static void MapInternalEndpoints(this IEndpointRouteBuilder app)
    {
        var g = app.MapGroup("/internal").WithTags("Internal (YZ servisi)");

        g.MapGet("/version", async (ConfigService config, CancellationToken ct) =>
            Results.Ok(new { configVersion = (await config.GetAsync(ct)).ConfigVersion }))
            .WithSummary("Güncel yapılandırma sürümü");

        g.MapGet("/snapshot", async (MongoContext db, ConfigService config, CancellationToken ct) =>
        {
            var settings = await config.GetAsync(ct);

            var prompts = (await db.Prompts.Find(FilterDefinition<PromptTemplate>.Empty).ToListAsync(ct))
                .GroupBy(p => p.Version)
                .ToDictionary(gr => gr.Key, gr => gr.ToDictionary(p => p.Name, p => p.Content));

            var bannedWords = await db.BannedWords.Find(FilterDefinition<BannedWord>.Empty)
                .Project(x => x.Word).ToListAsync(ct);

            var chunks = await db.Chunks.Find(x => x.Active)
                .SortBy(x => x.SourceFile).ThenBy(x => x.Order).ToListAsync(ct);

            var faqs = await db.Faqs.Find(x => x.Active).ToListAsync(ct);

            return Results.Ok(new
            {
                configVersion = settings.ConfigVersion,
                settings = new
                {
                    settings.ActivePromptVersion,
                    llmProvider = settings.LlmProvider.ToString().ToLowerInvariant(),
                    settings.ChatModel,
                    settings.GeminiModel,
                    settings.GeminiFallbackModel,
                    settings.GroqModel,
                    settings.GroqFallbackModel,
                    settings.EmbedModel,
                    settings.Temperature,
                    settings.TopK,
                    retrievalMode = settings.RetrievalMode.ToString().ToLowerInvariant(),
                    settings.SimilarityThreshold,
                    settings.HistoryTurns,
                    bannedWordAction = settings.BannedWordAction.ToString().ToLowerInvariant(),
                },
                prompts,
                bannedWords,
                chunks = chunks.Select(c => new
                {
                    id = c.Id,
                    chunkId = c.ChunkKey,
                    c.DocTitle,
                    c.Section,
                    c.SourceFile,
                    c.Page,
                    c.Text,
                    c.EmbedText,
                    c.Embedding,
                }),
                faqs = faqs.Select(f => new
                {
                    id = f.Id,
                    chunkId = $"SSS#{f.Id[^6..]}",
                    f.Question,
                    f.Answer,
                    embedText = FaqService.EmbedText(f),
                    f.Embedding,
                }),
            });
        }).WithSummary("YZ servisinin önbelleğe aldığı tüm veriler");

        g.MapPost("/embeddings", async (EmbeddingBackfillRequest req, MongoContext db, CancellationToken ct) =>
        {
            // YZ servisi embedding'i eksik chunk/SSS bulursa hesaplayıp buraya geri yazar (bir sonraki açılışta tekrar hesaplamasın diye).
            // ConfigVersion artırılmaz: içerik değişmedi, sadece eksik vektör tamamlandı.
            var updated = 0;
            foreach (var u in req.Chunks ?? [])
                updated += (int)(await db.Chunks.UpdateOneAsync(x => x.Id == u.Id,
                    Builders<KbChunk>.Update.Set(x => x.Embedding, u.Embedding), cancellationToken: ct)).ModifiedCount;
            foreach (var u in req.Faqs ?? [])
                updated += (int)(await db.Faqs.UpdateOneAsync(x => x.Id == u.Id,
                    Builders<Faq>.Update.Set(x => x.Embedding, u.Embedding), cancellationToken: ct)).ModifiedCount;
            return Results.Ok(new { updated });
        }).WithSummary("Eksik embedding'leri geri yaz");
    }
}
