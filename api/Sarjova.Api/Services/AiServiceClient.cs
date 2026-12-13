using System.Net.Http.Headers;
using System.Text.Json.Serialization;
using Microsoft.Extensions.Options;
using Sarjova.Api.Options;

namespace Sarjova.Api.Services;

// YZ servisi (Python) ile konuşulan veri sözleşmesi. Python tarafı snake_case kullanır.
// Ayrıntılı sözleşme: docs/API_SOZLESMESI.md (YZ servisi fazında yazılacak).

public sealed record AiChunk(
    [property: JsonPropertyName("chunk_id")] string ChunkId,
    [property: JsonPropertyName("doc_id")] string DocId,
    [property: JsonPropertyName("source_file")] string SourceFile,
    [property: JsonPropertyName("doc_title")] string DocTitle,
    [property: JsonPropertyName("section")] string Section,
    [property: JsonPropertyName("page")] int Page,
    [property: JsonPropertyName("text")] string Text,
    [property: JsonPropertyName("embed_text")] string EmbedText,
    [property: JsonPropertyName("char_count")] int CharCount,
    [property: JsonPropertyName("metadata")] AiChunkMetadata? Metadata,
    [property: JsonPropertyName("embedding")] float[]? Embedding);

public sealed record AiChunkMetadata(
    [property: JsonPropertyName("surum")] string? Version,
    [property: JsonPropertyName("yururluk")] string? EffectiveDate,
    [property: JsonPropertyName("sorumlu_birim")] string? Owner,
    [property: JsonPropertyName("test_verisi")] bool IsTestData);

public sealed record AiIngestResponse(
    [property: JsonPropertyName("doc_id")] string? DocId,
    [property: JsonPropertyName("doc_title")] string? DocTitle,
    [property: JsonPropertyName("chunks")] List<AiChunk> Chunks);

public sealed record AiEmbedRequest([property: JsonPropertyName("texts")] List<string> Texts);

public sealed record AiEmbedResponse([property: JsonPropertyName("embeddings")] List<float[]?> Embeddings);

public sealed record AiHistoryItem(
    [property: JsonPropertyName("role")] string Role,
    [property: JsonPropertyName("content")] string Content);

public sealed record AiChatRequest(
    [property: JsonPropertyName("conversation_id")] string ConversationId,
    [property: JsonPropertyName("message")] string Message,
    [property: JsonPropertyName("history")] List<AiHistoryItem> History);

public sealed record AiSource(
    [property: JsonPropertyName("chunk_id")] string ChunkId,
    [property: JsonPropertyName("doc_title")] string? DocTitle,
    [property: JsonPropertyName("section")] string? Section,
    [property: JsonPropertyName("source_file")] string? SourceFile);

public sealed record AiRetrieved(
    [property: JsonPropertyName("chunk_id")] string ChunkId,
    [property: JsonPropertyName("score")] double Score);

public sealed record AiSecuritySignal(
    [property: JsonPropertyName("layer")] string Layer,
    [property: JsonPropertyName("rule")] string Rule,
    [property: JsonPropertyName("detail")] string? Detail,
    [property: JsonPropertyName("lang")] string? Lang);

public sealed record AiSecurity(
    [property: JsonPropertyName("suspicious")] bool Suspicious,
    [property: JsonPropertyName("risk")] string? Risk,
    [property: JsonPropertyName("signals")] List<AiSecuritySignal>? Signals);

public sealed record AiMathCheck(
    [property: JsonPropertyName("expression")] string Expression,
    [property: JsonPropertyName("stated")] double Stated,
    [property: JsonPropertyName("computed")] double Computed,
    [property: JsonPropertyName("ok")] bool Ok);

public sealed record AiDiagnostics(
    [property: JsonPropertyName("router_ms")] int? RouterMs,
    [property: JsonPropertyName("llm_ms")] int? LlmMs,
    [property: JsonPropertyName("prompt_tokens")] int? PromptTokens,
    [property: JsonPropertyName("completion_tokens")] int? CompletionTokens,
    [property: JsonPropertyName("truncated")] bool Truncated,
    [property: JsonPropertyName("router_error")] string? RouterError,
    [property: JsonPropertyName("invented_citations")] List<string>? InventedCitations,
    [property: JsonPropertyName("search_query")] string? SearchQuery,
    [property: JsonPropertyName("math_checks")] List<AiMathCheck>? MathChecks);

public sealed record AiChatResponse(
    [property: JsonPropertyName("answer")] string Answer,
    [property: JsonPropertyName("answer_type")] string AnswerType,
    [property: JsonPropertyName("intent")] string? Intent,
    [property: JsonPropertyName("prompt_version")] string? PromptVersion,
    [property: JsonPropertyName("model")] string? Model,
    [property: JsonPropertyName("filter_reason")] string? FilterReason,
    [property: JsonPropertyName("sources")] List<AiSource>? Sources,
    [property: JsonPropertyName("retrieved")] List<AiRetrieved>? Retrieved,
    [property: JsonPropertyName("latency_ms")] int? LatencyMs,
    [property: JsonPropertyName("security")] AiSecurity? Security = null,
    [property: JsonPropertyName("diagnostics")] AiDiagnostics? Diagnostics = null);

public sealed class AiServiceClient(HttpClient http, IOptions<AiServiceOptions> options, ILogger<AiServiceClient> logger)
{
    private readonly AiServiceOptions _opt = options.Value;

    public async Task<bool> IsHealthyAsync(CancellationToken ct)
    {
        try
        {
            using var cts = CancellationTokenSource.CreateLinkedTokenSource(ct);
            cts.CancelAfter(TimeSpan.FromSeconds(5));
            using var resp = await http.GetAsync("/health", cts.Token);
            return resp.IsSuccessStatusCode;
        }
        catch (Exception) when (!ct.IsCancellationRequested)
        {
            return false;
        }
    }

    /// <summary>YZ servisinde GEMINI_API_KEY tanımlı mı? Servise ulaşılamazsa null.</summary>
    public Task<bool?> GeminiKeyConfiguredAsync(CancellationToken ct) => KeyConfiguredAsync("gemini_key_configured", ct);

    /// <summary>YZ servisinde GROQ_API_KEY tanımlı mı? Servise ulaşılamazsa null.</summary>
    public Task<bool?> GroqKeyConfiguredAsync(CancellationToken ct) => KeyConfiguredAsync("groq_key_configured", ct);

    private async Task<bool?> KeyConfiguredAsync(string field, CancellationToken ct)
    {
        try
        {
            using var cts = CancellationTokenSource.CreateLinkedTokenSource(ct);
            cts.CancelAfter(TimeSpan.FromSeconds(5));
            using var resp = await http.GetAsync("/health", cts.Token);
            if (!resp.IsSuccessStatusCode) return null;
            using var doc = await System.Text.Json.JsonDocument.ParseAsync(await resp.Content.ReadAsStreamAsync(cts.Token), cancellationToken: cts.Token);
            return doc.RootElement.TryGetProperty("llm", out var llm) && llm.TryGetProperty(field, out var k)
                ? k.GetBoolean() : null;
        }
        catch (Exception) when (!ct.IsCancellationRequested)
        {
            return null;
        }
    }

    public async Task<AiIngestResponse> IngestAsync(string documentId, string fileName, Stream pdf, CancellationToken ct)
    {
        using var content = new MultipartFormDataContent();
        var file = new StreamContent(pdf);
        file.Headers.ContentType = new MediaTypeHeaderValue("application/pdf");
        content.Add(file, "file", fileName);
        content.Add(new StringContent(documentId), "document_id");

        using var cts = Timeout(ct, _opt.IngestTimeoutSeconds);
        using var resp = await http.PostAsync("/ingest", content, cts.Token);
        await EnsureSuccess(resp, "ingest", cts.Token);
        return (await resp.Content.ReadFromJsonAsync<AiIngestResponse>(cts.Token))!;
    }

    public async Task<List<float[]?>> EmbedAsync(List<string> texts, CancellationToken ct)
    {
        using var cts = Timeout(ct, _opt.IngestTimeoutSeconds);
        using var resp = await http.PostAsJsonAsync("/embed", new AiEmbedRequest(texts), cts.Token);
        await EnsureSuccess(resp, "embed", cts.Token);
        var body = await resp.Content.ReadFromJsonAsync<AiEmbedResponse>(cts.Token);
        return body?.Embeddings ?? [];
    }

    public async Task<AiChatResponse> ChatAsync(AiChatRequest request, CancellationToken ct)
    {
        using var cts = Timeout(ct, _opt.ChatTimeoutSeconds);
        using var resp = await http.PostAsJsonAsync("/chat", request, cts.Token);
        await EnsureSuccess(resp, "chat", cts.Token);
        return (await resp.Content.ReadFromJsonAsync<AiChatResponse>(cts.Token))!;
    }

    /// <summary>Teşhis amaçlı arama (YZ servisi /search). Cevap olduğu gibi (JSON metni) döndürülür.</summary>
    public async Task<(int Status, string Body)> SearchAsync(object request, CancellationToken ct)
    {
        using var cts = Timeout(ct, _opt.ChatTimeoutSeconds);
        using var resp = await http.PostAsJsonAsync("/search", request, cts.Token);
        return ((int)resp.StatusCode, await resp.Content.ReadAsStringAsync(cts.Token));
    }

    /// <summary>YZ servisine önbelleğini yenilemesini söyler. Hata olursa sadece loglar;
    /// YZ servisi zaten periyodik olarak sürüm kontrolü yapar.</summary>
    public async Task NotifyReloadAsync(long configVersion)
    {
        try
        {
            using var cts = new CancellationTokenSource(TimeSpan.FromSeconds(5));
            using var resp = await http.PostAsJsonAsync("/cache/reload", new { config_version = configVersion }, cts.Token);
            if (!resp.IsSuccessStatusCode)
                logger.LogWarning("YZ servisi reload çağrısı başarısız: {Status}", resp.StatusCode);
        }
        catch (Exception ex)
        {
            logger.LogWarning("YZ servisine reload bildirilemedi: {Message}", ex.Message);
        }
    }

    private static CancellationTokenSource Timeout(CancellationToken ct, int seconds)
    {
        var cts = CancellationTokenSource.CreateLinkedTokenSource(ct);
        cts.CancelAfter(TimeSpan.FromSeconds(seconds));
        return cts;
    }

    private static async Task EnsureSuccess(HttpResponseMessage resp, string op, CancellationToken ct)
    {
        if (resp.IsSuccessStatusCode) return;
        var body = await resp.Content.ReadAsStringAsync(ct);
        throw new AiServiceException($"YZ servisi '{op}' hatası ({(int)resp.StatusCode}): {Truncate(body, 500)}");
    }

    private static string Truncate(string s, int max) => s.Length <= max ? s : s[..max] + "…";
}

public sealed class AiServiceException(string message) : Exception(message);
