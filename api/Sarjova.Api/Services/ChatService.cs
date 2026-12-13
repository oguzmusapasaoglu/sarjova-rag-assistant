using Microsoft.Extensions.Options;
using MongoDB.Driver;
using Sarjova.Api.Data;
using Sarjova.Api.Models;
using Sarjova.Api.Options;

namespace Sarjova.Api.Services;

public sealed record ChatRequest(string? ConversationId, string Message);

public sealed record ChatSourceDto(string ChunkKey, string DocTitle, string Section, string SourceFile);

public sealed record ChatResponse(
    string ConversationId,
    string MessageId,
    string Answer,
    string AnswerType,
    IReadOnlyList<ChatSourceDto> Sources,
    int? LatencyMs,
    string Notice);

/// <summary>
/// Sohbet akışı: konuşma geçmişini Mongo'dan alır, YZ servisine soruyu + son N turu gönderir,
/// her iki mesajı da kaydeder. YZ servisi stateless'tır; geçmişin sahibi API'dir.
/// </summary>
public sealed class ChatService(
    MongoContext db,
    AiServiceClient ai,
    ConfigService config,
    IOptions<AppInfoOptions> appOptions,
    ILogger<ChatService> logger)
{
    private const string ErrorAnswer =
        "Şu anda yanıt veremiyorum. Lütfen biraz sonra tekrar deneyin veya 0850 000 86 58 numaralı çağrı merkezimizi arayın.";

    public async Task<ChatResponse> SendAsync(ChatRequest request, CancellationToken ct)
    {
        var message = request.Message.Trim();
        var settings = await config.GetAsync(ct);
        var conversation = await GetOrCreateConversationAsync(request.ConversationId, message, ct);

        var history = await GetHistoryAsync(conversation.Id, settings.HistoryTurns, ct);

        var userMessage = new ChatMessage { ConversationId = conversation.Id, Role = "user", Content = message };
        await db.Messages.InsertOneAsync(userMessage, cancellationToken: ct);

        var assistant = new ChatMessage
        {
            ConversationId = conversation.Id,
            Role = "assistant",
            UserQuestion = message,
        };

        var started = DateTime.UtcNow;
        try
        {
            var result = await ai.ChatAsync(new AiChatRequest(conversation.Id, message, history), ct);
            assistant.Content = result.Answer;
            assistant.AnswerType = result.AnswerType;
            assistant.Intent = result.Intent;
            assistant.PromptVersion = result.PromptVersion;
            assistant.Model = result.Model;
            assistant.FilterReason = result.FilterReason;
            assistant.LatencyMs = result.LatencyMs ?? (int)(DateTime.UtcNow - started).TotalMilliseconds;
            assistant.Sources = (result.Sources ?? []).Select(s => new SourceRef
            {
                ChunkKey = s.ChunkId,
                DocTitle = s.DocTitle ?? "",
                Section = s.Section ?? "",
                SourceFile = s.SourceFile ?? "",
            }).ToList();
            assistant.Retrieved = (result.Retrieved ?? [])
                .Select(r => new RetrievedRef { ChunkKey = r.ChunkId, Score = r.Score }).ToList();
            ApplySecurity(assistant, result);
            assistant.Diagnostics = MapDiagnostics(result.Diagnostics);
        }
        catch (Exception ex) when (!ct.IsCancellationRequested)
        {
            logger.LogError(ex, "YZ servisi sohbet isteği başarısız");
            assistant.Content = ErrorAnswer;
            assistant.AnswerType = AnswerTypes.Error;
            assistant.FilterReason = ex.Message;
            assistant.LatencyMs = (int)(DateTime.UtcNow - started).TotalMilliseconds;
        }

        await db.Messages.InsertOneAsync(assistant, cancellationToken: ct);
        await db.Conversations.UpdateOneAsync(x => x.Id == conversation.Id,
            Builders<Conversation>.Update.Inc(x => x.MessageCount, 2).Set(x => x.UpdatedAt, DateTime.UtcNow),
            cancellationToken: ct);

        return new ChatResponse(
            conversation.Id,
            assistant.Id,
            assistant.Content,
            assistant.AnswerType ?? AnswerTypes.Error,
            assistant.Sources.Select(s => new ChatSourceDto(s.ChunkKey, s.DocTitle, s.Section, s.SourceFile)).ToList(),
            assistant.LatencyMs,
            appOptions.Value.TestDataNotice);
    }

    private static AnswerDiagnostics? MapDiagnostics(AiDiagnostics? d)
    {
        if (d is null) return null;
        var checks = (d.MathChecks ?? []).Select(c => new MathCheck
            { Expression = c.Expression, Stated = c.Stated, Computed = c.Computed, Ok = c.Ok }).ToList();
        return new AnswerDiagnostics
        {
            RouterMs = d.RouterMs, LlmMs = d.LlmMs, PromptTokens = d.PromptTokens, CompletionTokens = d.CompletionTokens,
            Truncated = d.Truncated, RouterError = d.RouterError, InventedCitations = d.InventedCitations ?? [],
            SearchQuery = d.SearchQuery, MathChecks = checks, MathError = checks.Any(c => !c.Ok),
        };
    }

    /// <summary>
    /// YZ servisinin güvenlik analizini mesaja işler. Engellenen bir mesaj için YZ servisi sinyal
    /// göndermemişse bile filter_reason'dan bir sinyal türetilir; böylece engellenen her mesaj
    /// backoffice'teki "Şüpheli mesajlar" listesine düşer.
    /// </summary>
    private static void ApplySecurity(ChatMessage assistant, AiChatResponse result)
    {
        var signals = (result.Security?.Signals ?? [])
            .Select(s => new SecuritySignal { Layer = s.Layer, Rule = s.Rule, Detail = s.Detail, Lang = s.Lang })
            .ToList();

        if (signals.Count == 0 && result.AnswerType == AnswerTypes.Blocked)
        {
            var reason = result.FilterReason ?? "unknown";
            var sep = reason.IndexOf(':');
            signals.Add(new SecuritySignal
            {
                Layer = "filter",
                Rule = sep > 0 ? reason[..sep] : reason,
                Detail = sep > 0 ? reason[(sep + 1)..] : null,
            });
        }

        assistant.Suspicious = (result.Security?.Suspicious ?? false) || signals.Count > 0;
        if (!assistant.Suspicious) return;

        assistant.SecuritySignals = signals;
        assistant.Risk = result.Security?.Risk
            ?? (result.AnswerType == AnswerTypes.Blocked ? RiskLevels.High : RiskLevels.Medium);
        assistant.Review = ReviewStatus.New;
    }

    public async Task<bool> SetFeedbackAsync(string messageId, int value, CancellationToken ct)
    {
        var result = await db.Messages.UpdateOneAsync(
            x => x.Id == messageId && x.Role == "assistant",
            Builders<ChatMessage>.Update.Set(x => x.Feedback, Math.Sign(value)), cancellationToken: ct);
        return result.MatchedCount > 0;
    }

    public Task<List<ChatMessage>> GetMessagesAsync(string conversationId, CancellationToken ct) =>
        db.Messages.Find(x => x.ConversationId == conversationId).SortBy(x => x.CreatedAt).ToListAsync(ct);

    private async Task<Conversation> GetOrCreateConversationAsync(string? id, string firstMessage, CancellationToken ct)
    {
        if (!string.IsNullOrWhiteSpace(id) && MongoDB.Bson.ObjectId.TryParse(id, out _))
        {
            var existing = await db.Conversations.Find(x => x.Id == id).FirstOrDefaultAsync(ct);
            if (existing is not null) return existing;
        }

        var conversation = new Conversation
        {
            Title = firstMessage.Length > 80 ? firstMessage[..80] + "…" : firstMessage,
        };
        await db.Conversations.InsertOneAsync(conversation, cancellationToken: ct);
        return conversation;
    }

    private async Task<List<AiHistoryItem>> GetHistoryAsync(string conversationId, int turns, CancellationToken ct)
    {
        if (turns <= 0) return [];
        var last = await db.Messages.Find(x => x.ConversationId == conversationId)
            .SortByDescending(x => x.CreatedAt)
            .Limit(turns * 2)
            .ToListAsync(ct);
        last.Reverse();
        return last.Select(m => new AiHistoryItem(m.Role, m.Content)).ToList();
    }
}
