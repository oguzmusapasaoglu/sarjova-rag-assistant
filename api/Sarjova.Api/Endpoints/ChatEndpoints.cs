using Microsoft.Extensions.Options;
using Sarjova.Api.Options;
using Sarjova.Api.Services;

namespace Sarjova.Api.Endpoints;

public sealed record FeedbackRequest(int Value);

public static class ChatEndpoints
{
    public static void MapChatEndpoints(this IEndpointRouteBuilder app)
    {
        var group = app.MapGroup("/api").WithTags("Sohbet");

        group.MapGet("/notice", (IOptions<AppInfoOptions> o) => Results.Ok(new { notice = o.Value.TestDataNotice }))
            .WithSummary("Test verisi uyarı metni");

        group.MapPost("/chat", async (ChatRequest req, ChatService chat, IOptions<AppInfoOptions> o, CancellationToken ct) =>
        {
            if (string.IsNullOrWhiteSpace(req.Message))
                return Results.BadRequest(new { error = "Mesaj boş olamaz." });
            if (req.Message.Length > o.Value.MaxMessageLength)
                return Results.BadRequest(new { error = $"Mesaj en fazla {o.Value.MaxMessageLength} karakter olabilir." });
            return Results.Ok(await chat.SendAsync(req, ct));
        }).WithSummary("Asistana soru sor");

        group.MapGet("/chat/{conversationId}", async (string conversationId, ChatService chat, CancellationToken ct) =>
        {
            var messages = await chat.GetMessagesAsync(conversationId, ct);
            return Results.Ok(messages.Select(m => new
            {
                m.Id, m.Role, m.Content, m.CreatedAt, m.AnswerType, m.Feedback,
                sources = m.Sources.Select(s => new { s.ChunkKey, s.DocTitle, s.Section, s.SourceFile }),
            }));
        }).WithSummary("Konuşma geçmişi");

        group.MapPost("/chat/messages/{messageId}/feedback", async (string messageId, FeedbackRequest req, ChatService chat, CancellationToken ct) =>
            await chat.SetFeedbackAsync(messageId, req.Value, ct) ? Results.NoContent() : Results.NotFound())
            .WithSummary("Cevaba 👍 (1) / 👎 (-1) geri bildirimi");
    }
}
