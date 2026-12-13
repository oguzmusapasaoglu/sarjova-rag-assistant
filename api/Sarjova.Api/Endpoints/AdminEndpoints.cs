using Microsoft.Extensions.Options;
using MongoDB.Bson;
using MongoDB.Driver;
using Sarjova.Api.Data;
using Sarjova.Api.Models;
using Sarjova.Api.Options;
using Sarjova.Api.Services;

namespace Sarjova.Api.Endpoints;

public sealed record ChunkActiveRequest(bool Active);
public sealed record BannedWordRequest(string Word);
public sealed record PromptUpdateRequest(string Content);
public sealed record ReviewRequest(ReviewStatus Status);
public sealed record SearchTestRequest(string Query, string? Mode, int? TopK, double? Threshold);

public sealed record ChunkDto(
    string Id, string DocumentId, string ChunkKey, int Order, string DocTitle, string Section, int Page,
    string Text, string EmbedText, int CharCount, bool Active, bool HasEmbedding, ChunkMetadata Metadata)
{
    public static ChunkDto From(KbChunk c) => new(c.Id, c.DocumentId, c.ChunkKey, c.Order, c.DocTitle, c.Section,
        c.Page, c.Text, c.EmbedText, c.CharCount, c.Active, c.Embedding is { Length: > 0 }, c.Metadata);
}

public sealed record FaqDto(string Id, string Question, string Answer, bool Active, bool HasEmbedding, DateTime UpdatedAt)
{
    public static FaqDto From(Faq f) => new(f.Id, f.Question, f.Answer, f.Active, f.Embedding is { Length: > 0 }, f.UpdatedAt);
}

/// <summary>Backoffice uç noktaları. Kullanıcı yönetimi / kimlik doğrulama bilinçli olarak yoktur (ödev kapsamı).</summary>
public static class AdminEndpoints
{
    public static void MapAdminEndpoints(this IEndpointRouteBuilder app)
    {
        var admin = app.MapGroup("/api/admin");

        MapStats(admin.MapGroup("").WithTags("Backoffice - Panel"));
        MapDocuments(admin.MapGroup("/documents").WithTags("Backoffice - Dokümanlar"));
        MapChunks(admin.MapGroup("/chunks").WithTags("Backoffice - Chunk'lar"));
        MapFaqs(admin.MapGroup("/faqs").WithTags("Backoffice - SSS"));
        MapBannedWords(admin.MapGroup("/banned-words").WithTags("Backoffice - Yasaklı kelimeler"));
        MapPrompts(admin.MapGroup("/prompts").WithTags("Backoffice - Promptlar"));
        MapSettings(admin.MapGroup("/settings").WithTags("Backoffice - Ayarlar"));
        MapLogs(admin.MapGroup("").WithTags("Backoffice - Konuşmalar"));
        MapSecurity(admin.MapGroup("/security").WithTags("Backoffice - Şüpheli mesajlar"));

        admin.MapPost("/search-test", async (SearchTestRequest req, AiServiceClient ai, CancellationToken ct) =>
        {
            if (string.IsNullOrWhiteSpace(req.Query)) return Results.BadRequest(new { error = "Soru boş olamaz." });
            try
            {
                var (status, body) = await ai.SearchAsync(new
                {
                    query = req.Query.Trim(),
                    mode = string.IsNullOrWhiteSpace(req.Mode) ? null : req.Mode,
                    top_k = req.TopK,
                    threshold = req.Threshold,
                }, ct);
                return Results.Content(body, "application/json", statusCode: status);
            }
            catch (Exception ex) when (!ct.IsCancellationRequested)
            {
                return Results.Json(new { error = $"YZ servisine ulaşılamadı: {ex.Message}" }, statusCode: 502);
            }
        }).WithTags("Backoffice - Arama testi").WithSummary("Bir sorunun hangi chunk'ları getirdiğini skorlarıyla gösterir");
    }

    private static void MapSecurity(RouteGroupBuilder g)
    {
        g.MapGet("", async (string? risk, string? outcome, string? review, string? layer, int? skip, int? take,
            MongoContext db, CancellationToken ct) =>
        {
            // outcome: blocked (engellendi) | passed (geçti ama şüpheli)
            var f = Builders<ChatMessage>.Filter;
            var filter = f.Eq(x => x.Role, "assistant") & f.Eq(x => x.Suspicious, true);
            if (!string.IsNullOrWhiteSpace(risk)) filter &= f.Eq(x => x.Risk, risk);
            if (outcome == "blocked") filter &= f.Eq(x => x.AnswerType, AnswerTypes.Blocked);
            if (outcome == "passed") filter &= f.Ne(x => x.AnswerType, AnswerTypes.Blocked);
            if (Enum.TryParse<ReviewStatus>(review, true, out var rs)) filter &= f.Eq(x => x.Review, rs);
            if (!string.IsNullOrWhiteSpace(layer)) filter &= f.ElemMatch(x => x.SecuritySignals, s => s.Layer == layer);

            var total = await db.Messages.CountDocumentsAsync(filter, cancellationToken: ct);
            var items = await db.Messages.Find(filter).SortByDescending(x => x.CreatedAt)
                .Skip(Math.Max(skip ?? 0, 0)).Limit(Math.Clamp(take ?? 50, 1, 200)).ToListAsync(ct);

            // Aynı konuşmada kaç şüpheli mesaj var? (tekrarlanan girişimleri göstermek için)
            var convIds = items.Select(x => x.ConversationId).Distinct().ToList();
            var perConversation = (await db.Messages.Aggregate()
                    .Match(f.In(x => x.ConversationId, convIds) & f.Eq(x => x.Suspicious, true))
                    .Group(x => x.ConversationId, gr => new { Id = gr.Key, Count = gr.Count() })
                    .ToListAsync(ct))
                .ToDictionary(x => x.Id, x => x.Count);

            return Results.Ok(new
            {
                total,
                items = items.Select(m => new
                {
                    m.Id, m.ConversationId, m.UserQuestion, answer = m.Content, m.AnswerType, m.FilterReason,
                    m.Risk, m.SecuritySignals, m.Review, m.ReviewedAt, m.CreatedAt, m.PromptVersion,
                    attemptsInConversation = perConversation.GetValueOrDefault(m.ConversationId, 1),
                }),
            });
        }).WithSummary("Şüpheli mesajlar (engellenen ve geçen); risk, sonuç, inceleme ve katmana göre filtre");

        g.MapGet("/summary", async (MongoContext db, CancellationToken ct) =>
        {
            var f = Builders<ChatMessage>.Filter;
            var suspicious = f.Eq(x => x.Role, "assistant") & f.Eq(x => x.Suspicious, true);
            var byLayer = await db.Messages.Aggregate().Match(suspicious)
                .Unwind<ChatMessage, MongoDB.Bson.BsonDocument>(x => x.SecuritySignals)
                .Group(new MongoDB.Bson.BsonDocument
                {
                    { "_id", new MongoDB.Bson.BsonDocument { { "layer", "$securitySignals.layer" }, { "rule", "$securitySignals.rule" } } },
                    { "count", new MongoDB.Bson.BsonDocument("$sum", 1) },
                })
                .Sort(new MongoDB.Bson.BsonDocument("count", -1))
                .ToListAsync(ct);

            return Results.Ok(new
            {
                total = await db.Messages.CountDocumentsAsync(suspicious, cancellationToken: ct),
                blocked = await db.Messages.CountDocumentsAsync(suspicious & f.Eq(x => x.AnswerType, AnswerTypes.Blocked), cancellationToken: ct),
                unreviewed = await db.Messages.CountDocumentsAsync(suspicious & f.Eq(x => x.Review, ReviewStatus.New), cancellationToken: ct),
                confirmed = await db.Messages.CountDocumentsAsync(suspicious & f.Eq(x => x.Review, ReviewStatus.Confirmed), cancellationToken: ct),
                falsePositive = await db.Messages.CountDocumentsAsync(suspicious & f.Eq(x => x.Review, ReviewStatus.FalsePositive), cancellationToken: ct),
                byRule = byLayer.Select(d => new
                {
                    layer = d["_id"]["layer"].AsString,
                    rule = d["_id"]["rule"].AsString,
                    count = d["count"].ToInt32(),
                }),
            });
        }).WithSummary("Şüpheli mesaj özeti: toplam, engellenen, inceleme durumları, kural bazında sayılar");

        g.MapPatch("/{messageId}", async (string messageId, ReviewRequest req, MongoContext db, CancellationToken ct) =>
        {
            if (!ObjectId.TryParse(messageId, out _)) return Results.NotFound();
            var result = await db.Messages.UpdateOneAsync(x => x.Id == messageId && x.Suspicious,
                Builders<ChatMessage>.Update.Set(x => x.Review, req.Status).Set(x => x.ReviewedAt, DateTime.UtcNow),
                cancellationToken: ct);
            return result.MatchedCount == 0 ? Results.NotFound() : Results.NoContent();
        }).WithSummary("İnceleme sonucu: Confirmed (gerçek saldırı) | FalsePositive (yanlış alarm) | New");
    }

    private static void MapStats(RouteGroupBuilder g)
    {
        g.MapGet("/stats", async (MongoContext db, ConfigService config, AiServiceClient ai, CancellationToken ct) =>
        {
            var assistant = Builders<ChatMessage>.Filter.Eq(x => x.Role, "assistant");
            var byType = await db.Messages.Aggregate()
                .Match(assistant)
                .Group(x => x.AnswerType, gr => new { Type = gr.Key, Count = gr.Count(), AvgLatency = gr.Average(x => x.LatencyMs) })
                .ToListAsync(ct);
            var settings = await config.GetAsync(ct);

            return Results.Ok(new
            {
                documents = await db.Documents.CountDocumentsAsync(FilterDefinition<KbDocument>.Empty, cancellationToken: ct),
                documentsFailed = await db.Documents.CountDocumentsAsync(x => x.Status == DocumentStatus.Failed, cancellationToken: ct),
                chunks = await db.Chunks.CountDocumentsAsync(FilterDefinition<KbChunk>.Empty, cancellationToken: ct),
                chunksActive = await db.Chunks.CountDocumentsAsync(x => x.Active, cancellationToken: ct),
                chunksWithoutEmbedding = await db.Chunks.CountDocumentsAsync(x => x.Embedding == null, cancellationToken: ct),
                faqs = await db.Faqs.CountDocumentsAsync(FilterDefinition<Faq>.Empty, cancellationToken: ct),
                bannedWords = await db.BannedWords.CountDocumentsAsync(FilterDefinition<BannedWord>.Empty, cancellationToken: ct),
                conversations = await db.Conversations.CountDocumentsAsync(FilterDefinition<Conversation>.Empty, cancellationToken: ct),
                answers = byType.Sum(x => x.Count),
                answersByType = byType.ToDictionary(x => x.Type ?? "unknown", x => x.Count),
                avgLatencyMs = byType.Sum(x => x.Count) == 0 ? (double?)null
                    : byType.Sum(x => (x.AvgLatency ?? 0) * x.Count) / byType.Sum(x => x.Count),
                feedbackPositive = await db.Messages.CountDocumentsAsync(x => x.Feedback == 1, cancellationToken: ct),
                feedbackNegative = await db.Messages.CountDocumentsAsync(x => x.Feedback == -1, cancellationToken: ct),
                suspicious = await db.Messages.CountDocumentsAsync(x => x.Role == "assistant" && x.Suspicious, cancellationToken: ct),
                suspiciousUnreviewed = await db.Messages.CountDocumentsAsync(
                    x => x.Role == "assistant" && x.Suspicious && x.Review == ReviewStatus.New, cancellationToken: ct),
                activePromptVersion = settings.ActivePromptVersion,
                llmProvider = settings.LlmProvider.ToString(),
                chatModel = settings.LlmProvider switch
                {
                    LlmProvider.Gemini => settings.GeminiModel,
                    LlmProvider.Groq => settings.GroqModel,
                    _ => settings.ChatModel,
                },
                configVersion = settings.ConfigVersion,
                aiServiceHealthy = await ai.IsHealthyAsync(ct),
            });
        }).WithSummary("Panel özet istatistikleri");
    }

    private static void MapDocuments(RouteGroupBuilder g)
    {
        g.MapGet("", async (MongoContext db, CancellationToken ct) =>
            Results.Ok(await db.Documents.Find(FilterDefinition<KbDocument>.Empty).SortBy(x => x.FileName).ToListAsync(ct)))
            .WithSummary("Doküman listesi");

        g.MapPost("", async (IFormFile file, DocumentService docs, IOptions<AppInfoOptions> o, CancellationToken ct) =>
        {
            if (file.Length == 0) return Results.BadRequest(new { error = "Dosya boş." });
            if (file.Length > o.Value.MaxUploadMb * 1024L * 1024L)
                return Results.BadRequest(new { error = $"Dosya en fazla {o.Value.MaxUploadMb} MB olabilir." });
            if (!file.FileName.EndsWith(".pdf", StringComparison.OrdinalIgnoreCase))
                return Results.BadRequest(new { error = "Sadece PDF dosyası yüklenebilir." });

            await using var stream = file.OpenReadStream();
            var header = new byte[5];
            var read = await stream.ReadAsync(header, ct);
            if (read < 5 || System.Text.Encoding.ASCII.GetString(header) != "%PDF-")
                return Results.BadRequest(new { error = "Dosya geçerli bir PDF değil." });
            stream.Position = 0;

            try
            {
                var doc = await docs.UploadAsync(file.FileName, stream, "upload", ct);
                return Results.Ok(doc);
            }
            catch (DuplicateDocumentException ex)
            {
                return Results.Conflict(new { error = ex.Message });
            }
        }).DisableAntiforgery().WithSummary("PDF yükle (chunk'lama ve embedding otomatik yapılır)");

        g.MapGet("/{id}/file", async (string id, DocumentService docs, CancellationToken ct) =>
        {
            if (!ObjectId.TryParse(id, out _)) return Results.NotFound();
            var file = await docs.OpenFileAsync(id, ct);
            return file is null ? Results.NotFound() : Results.File(file.Value.Stream, "application/pdf", file.Value.FileName);
        }).WithSummary("PDF dosyasını indir");

        g.MapPost("/{id}/reprocess", async (string id, DocumentService docs, CancellationToken ct) =>
        {
            if (!ObjectId.TryParse(id, out _)) return Results.NotFound();
            var doc = await docs.ReprocessAsync(id, ct);
            return doc is null ? Results.NotFound() : Results.Ok(doc);
        }).WithSummary("Dokümanı yeniden işle");

        g.MapDelete("/{id}", async (string id, DocumentService docs, CancellationToken ct) =>
            ObjectId.TryParse(id, out _) && await docs.DeleteAsync(id, ct) ? Results.NoContent() : Results.NotFound())
            .WithSummary("Dokümanı ve chunk'larını sil");
    }

    private static void MapChunks(RouteGroupBuilder g)
    {
        g.MapGet("", async (string? documentId, string? q, bool? active, int? skip, int? take, MongoContext db, CancellationToken ct) =>
        {
            var f = Builders<KbChunk>.Filter;
            var filter = f.Empty;
            if (!string.IsNullOrWhiteSpace(documentId) && ObjectId.TryParse(documentId, out _))
                filter &= f.Eq(x => x.DocumentId, documentId);
            if (active.HasValue)
                filter &= f.Eq(x => x.Active, active.Value);
            if (!string.IsNullOrWhiteSpace(q))
            {
                var regex = new BsonRegularExpression(System.Text.RegularExpressions.Regex.Escape(q.Trim()), "i");
                filter &= f.Or(f.Regex(x => x.Text, regex), f.Regex(x => x.Section, regex), f.Regex(x => x.ChunkKey, regex));
            }

            var total = await db.Chunks.CountDocumentsAsync(filter, cancellationToken: ct);
            var items = await db.Chunks.Find(filter)
                .SortBy(x => x.SourceFile).ThenBy(x => x.Order)
                .Skip(Math.Max(skip ?? 0, 0)).Limit(Math.Clamp(take ?? 50, 1, 200))
                .ToListAsync(ct);
            return Results.Ok(new { total, items = items.Select(ChunkDto.From) });
        }).WithSummary("Chunk listesi (doküman, metin, aktiflik filtresi)");

        g.MapGet("/{id}", async (string id, MongoContext db, CancellationToken ct) =>
        {
            if (!ObjectId.TryParse(id, out _)) return Results.NotFound();
            var chunk = await db.Chunks.Find(x => x.Id == id).FirstOrDefaultAsync(ct);
            return chunk is null ? Results.NotFound() : Results.Ok(ChunkDto.From(chunk));
        }).WithSummary("Chunk detayı");

        g.MapPatch("/{id}", async (string id, ChunkActiveRequest req, MongoContext db, ConfigService config, CancellationToken ct) =>
        {
            if (!ObjectId.TryParse(id, out _)) return Results.NotFound();
            var result = await db.Chunks.UpdateOneAsync(x => x.Id == id,
                Builders<KbChunk>.Update.Set(x => x.Active, req.Active), cancellationToken: ct);
            if (result.MatchedCount == 0) return Results.NotFound();
            await config.BumpAsync(ct);
            return Results.NoContent();
        }).WithSummary("Chunk'ı aktif/pasif yap");
    }

    private static void MapFaqs(RouteGroupBuilder g)
    {
        g.MapGet("", async (FaqService faqs, CancellationToken ct) =>
            Results.Ok((await faqs.ListAsync(ct)).Select(FaqDto.From))).WithSummary("SSS listesi");

        g.MapPost("", async (FaqInput input, FaqService faqs, CancellationToken ct) =>
        {
            if (string.IsNullOrWhiteSpace(input.Question) || string.IsNullOrWhiteSpace(input.Answer))
                return Results.BadRequest(new { error = "Soru ve cevap boş olamaz." });
            return Results.Ok(FaqDto.From(await faqs.CreateAsync(input, ct)));
        }).WithSummary("SSS ekle");

        g.MapPut("/{id}", async (string id, FaqInput input, FaqService faqs, CancellationToken ct) =>
        {
            if (!ObjectId.TryParse(id, out _)) return Results.NotFound();
            if (string.IsNullOrWhiteSpace(input.Question) || string.IsNullOrWhiteSpace(input.Answer))
                return Results.BadRequest(new { error = "Soru ve cevap boş olamaz." });
            var faq = await faqs.UpdateAsync(id, input, ct);
            return faq is null ? Results.NotFound() : Results.Ok(FaqDto.From(faq));
        }).WithSummary("SSS güncelle");

        g.MapDelete("/{id}", async (string id, FaqService faqs, CancellationToken ct) =>
            ObjectId.TryParse(id, out _) && await faqs.DeleteAsync(id, ct) ? Results.NoContent() : Results.NotFound())
            .WithSummary("SSS sil");
    }

    private static void MapBannedWords(RouteGroupBuilder g)
    {
        g.MapGet("", async (MongoContext db, CancellationToken ct) =>
            Results.Ok(await db.BannedWords.Find(FilterDefinition<BannedWord>.Empty).SortBy(x => x.Word).ToListAsync(ct)))
            .WithSummary("Yasaklı kelime listesi");

        g.MapPost("", async (BannedWordRequest req, MongoContext db, ConfigService config, CancellationToken ct) =>
        {
            var word = req.Word?.Trim().ToLowerInvariant();
            if (string.IsNullOrWhiteSpace(word)) return Results.BadRequest(new { error = "Kelime boş olamaz." });
            if (await db.BannedWords.Find(x => x.Word == word).AnyAsync(ct))
                return Results.Conflict(new { error = "Bu kelime zaten listede." });
            var item = new BannedWord { Word = word };
            await db.BannedWords.InsertOneAsync(item, cancellationToken: ct);
            await config.BumpAsync(ct);
            return Results.Ok(item);
        }).WithSummary("Yasaklı kelime ekle");

        g.MapDelete("/{id}", async (string id, MongoContext db, ConfigService config, CancellationToken ct) =>
        {
            if (!ObjectId.TryParse(id, out _)) return Results.NotFound();
            var result = await db.BannedWords.DeleteOneAsync(x => x.Id == id, ct);
            if (result.DeletedCount == 0) return Results.NotFound();
            await config.BumpAsync(ct);
            return Results.NoContent();
        }).WithSummary("Yasaklı kelime sil");
    }

    private static void MapPrompts(RouteGroupBuilder g)
    {
        g.MapGet("", async (MongoContext db, CancellationToken ct) =>
        {
            var all = await db.Prompts.Find(FilterDefinition<PromptTemplate>.Empty)
                .SortBy(x => x.Version).ThenBy(x => x.Name).ToListAsync(ct);
            return Results.Ok(all);
        }).WithSummary("Tüm prompt şablonları");

        g.MapPut("/{version}/{name}", async (string version, string name, PromptUpdateRequest req, MongoContext db, ConfigService config, CancellationToken ct) =>
        {
            if (string.IsNullOrWhiteSpace(req.Content)) return Results.BadRequest(new { error = "İçerik boş olamaz." });
            if (name == "fewshot")
            {
                try { System.Text.Json.JsonDocument.Parse(req.Content); }
                catch (System.Text.Json.JsonException ex) { return Results.BadRequest(new { error = $"Few-shot geçerli bir JSON değil: {ex.Message}" }); }
            }
            var result = await db.Prompts.UpdateOneAsync(x => x.Version == version && x.Name == name,
                Builders<PromptTemplate>.Update.Set(x => x.Content, req.Content).Set(x => x.Customized, true).Set(x => x.UpdatedAt, DateTime.UtcNow),
                cancellationToken: ct);
            if (result.MatchedCount == 0) return Results.NotFound();
            await config.BumpAsync(ct);
            return Results.NoContent();
        }).WithSummary("Prompt şablonunu güncelle");
    }

    private static void MapSettings(RouteGroupBuilder g)
    {
        g.MapGet("", async (ConfigService config, CancellationToken ct) => Results.Ok(await config.GetAsync(ct)))
            .WithSummary("Ayarları getir");

        g.MapPut("", async (AppSettings input, ConfigService config, MongoContext db, AiServiceClient ai, CancellationToken ct) =>
        {
            var errors = new List<string>();
            if (input.TopK is < 1 or > 20) errors.Add("top_k 1 ile 20 arasında olmalı.");
            if (input.Temperature is < 0 or > 2) errors.Add("Temperature 0 ile 2 arasında olmalı.");
            if (input.HistoryTurns is < 0 or > 10) errors.Add("Hatırlanacak tur sayısı 0 ile 10 arasında olmalı.");
            if (input.SimilarityThreshold is < 0 or > 1) errors.Add("Benzerlik eşiği 0 ile 1 arasında olmalı.");
            if (input.LlmProvider == LlmProvider.Ollama && string.IsNullOrWhiteSpace(input.ChatModel))
                errors.Add("Ollama model adı boş olamaz.");
            if (input.LlmProvider == LlmProvider.Gemini)
            {
                if (string.IsNullOrWhiteSpace(input.GeminiModel)) errors.Add("Gemini model adı boş olamaz.");
                // Anahtar .env'de (git'e girmez); YZ servisi tanımlı olup olmadığını /health'te söyler
                if (await ai.GeminiKeyConfiguredAsync(ct) == false)
                    errors.Add("Gemini seçildi ama YZ servisinde GEMINI_API_KEY tanımlı değil (.env dosyasına ekleyip servisi yeniden başlatın).");
            }
            if (input.LlmProvider == LlmProvider.Groq)
            {
                if (string.IsNullOrWhiteSpace(input.GroqModel)) errors.Add("Groq model adı boş olamaz.");
                if (await ai.GroqKeyConfiguredAsync(ct) == false)
                    errors.Add("Groq seçildi ama YZ servisinde GROQ_API_KEY tanımlı değil (.env dosyasına ekleyip servisi yeniden başlatın).");
            }
            if (!await db.Prompts.Find(x => x.Version == input.ActivePromptVersion).AnyAsync(ct))
                errors.Add($"'{input.ActivePromptVersion}' adlı bir prompt sürümü yok.");
            if (errors.Count > 0) return Results.BadRequest(new { error = string.Join(" ", errors) });

            // Embedding modeli değişirse tüm vektörlerin yeniden hesaplanması gerekir; bu yüzden panelden değiştirilemez.
            var current = await config.GetAsync(ct);
            input.EmbedModel = current.EmbedModel;
            return Results.Ok(await config.SaveAsync(input, ct));
        }).WithSummary("Ayarları kaydet");
    }

    private static void MapLogs(RouteGroupBuilder g)
    {
        g.MapGet("/conversations", async (int? skip, int? take, MongoContext db, CancellationToken ct) =>
        {
            var total = await db.Conversations.CountDocumentsAsync(FilterDefinition<Conversation>.Empty, cancellationToken: ct);
            var items = await db.Conversations.Find(FilterDefinition<Conversation>.Empty)
                .SortByDescending(x => x.UpdatedAt)
                .Skip(Math.Max(skip ?? 0, 0)).Limit(Math.Clamp(take ?? 50, 1, 200)).ToListAsync(ct);
            return Results.Ok(new { total, items });
        }).WithSummary("Konuşma listesi");

        g.MapGet("/conversations/{id}", async (string id, MongoContext db, CancellationToken ct) =>
        {
            if (!ObjectId.TryParse(id, out _)) return Results.NotFound();
            var conversation = await db.Conversations.Find(x => x.Id == id).FirstOrDefaultAsync(ct);
            if (conversation is null) return Results.NotFound();
            var messages = await db.Messages.Find(x => x.ConversationId == id).SortBy(x => x.CreatedAt).ToListAsync(ct);
            return Results.Ok(new { conversation, messages });
        }).WithSummary("Konuşma detayı (tüm teknik alanlarla)");

        g.MapGet("/answers", async (string? type, int? skip, int? take, MongoContext db, CancellationToken ct) =>
        {
            // type: no_info (cevaplanamayan), blocked (filtreye takılan), out_of_scope, error, answered
            var f = Builders<ChatMessage>.Filter;
            var filter = f.Eq(x => x.Role, "assistant");
            if (!string.IsNullOrWhiteSpace(type)) filter &= f.In(x => x.AnswerType, type.Split(','));
            var total = await db.Messages.CountDocumentsAsync(filter, cancellationToken: ct);
            var items = await db.Messages.Find(filter).SortByDescending(x => x.CreatedAt)
                .Skip(Math.Max(skip ?? 0, 0)).Limit(Math.Clamp(take ?? 50, 1, 200)).ToListAsync(ct);
            return Results.Ok(new { total, items });
        }).WithSummary("Asistan cevapları; type ile cevaplanamayan/filtreye takılan sorular listelenir");
    }
}
