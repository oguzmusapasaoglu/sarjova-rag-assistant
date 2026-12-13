using MongoDB.Bson;
using MongoDB.Bson.Serialization.Attributes;

namespace Sarjova.Api.Models;

public abstract class Entity
{
    [BsonId]
    [BsonRepresentation(BsonType.ObjectId)]
    public string Id { get; set; } = ObjectId.GenerateNewId().ToString();
}

// ---------------------------------------------------------------------------
// Bilgi tabanı
// ---------------------------------------------------------------------------
public enum DocumentStatus { Processing, Ready, Failed }

/// <summary>Yüklenen PDF dokümanı. Dosyanın kendisi GridFS'te tutulur.</summary>
public sealed class KbDocument : Entity
{
    public string FileName { get; set; } = "";
    public string? Title { get; set; }
    public string? DocCode { get; set; }
    public string GridFsId { get; set; } = "";
    public long SizeBytes { get; set; }
    public DocumentStatus Status { get; set; } = DocumentStatus.Processing;
    public int ChunkCount { get; set; }
    public string? Error { get; set; }
    public string Source { get; set; } = "upload"; // upload | seed
    public DateTime UploadedAt { get; set; } = DateTime.UtcNow;
    public DateTime? ProcessedAt { get; set; }
}

public sealed class ChunkMetadata
{
    public string? Version { get; set; }
    public string? EffectiveDate { get; set; }
    public string? Owner { get; set; }
    public bool IsTestData { get; set; }
}

/// <summary>Dokümandan çıkarılan chunk ve embedding vektörü.</summary>
public sealed class KbChunk : Entity
{
    [BsonRepresentation(BsonType.ObjectId)]
    public string DocumentId { get; set; } = "";
    public string ChunkKey { get; set; } = "";      // ör. SJV-KB-02#03
    public int Order { get; set; }
    public string SourceFile { get; set; } = "";
    public string DocTitle { get; set; } = "";
    public string Section { get; set; } = "";
    public int Page { get; set; }
    public string Text { get; set; } = "";
    public string EmbedText { get; set; } = "";
    public int CharCount { get; set; }
    public float[]? Embedding { get; set; }
    public bool Active { get; set; } = true;
    public ChunkMetadata Metadata { get; set; } = new();
}

/// <summary>Backoffice'ten elle girilen soru-cevap. Aramaya ayrı bir kaynak olarak girer.</summary>
public sealed class Faq : Entity
{
    public string Question { get; set; } = "";
    public string Answer { get; set; } = "";
    public bool Active { get; set; } = true;
    public float[]? Embedding { get; set; }
    public DateTime CreatedAt { get; set; } = DateTime.UtcNow;
    public DateTime UpdatedAt { get; set; } = DateTime.UtcNow;
}

public sealed class BannedWord : Entity
{
    public string Word { get; set; } = "";
    public DateTime CreatedAt { get; set; } = DateTime.UtcNow;
}

// ---------------------------------------------------------------------------
// Prompt ve ayarlar
// ---------------------------------------------------------------------------

/// <summary>Bir prompt sürümüne (v1/v2/v3) ait şablon. Version "shared" ise tüm sürümler ortak kullanır (ör. judge).</summary>
public sealed class PromptTemplate : Entity
{
    public string Version { get; set; } = "";
    public string Name { get; set; } = "";       // system | answer | router | fewshot | judge
    public string Content { get; set; } = "";
    /// <summary>Backoffice'ten elle düzenlendi mi? Düzenlenmemiş şablonlar açılışta dosyadan güncellenir.</summary>
    public bool Customized { get; set; }
    public DateTime UpdatedAt { get; set; } = DateTime.UtcNow;
}

public enum BannedWordAction { Reject, Mask }

public enum RetrievalMode { Hybrid, Vector, Bm25 }

/// <summary>Cevap üretimini (router + cevap) yapan sağlayıcı. Embedding her durumda Ollama'dadır.</summary>
public enum LlmProvider { Ollama, Gemini, Groq }

/// <summary>Tek kayıtlık global ayar dokümanı. Her değişiklikte ConfigVersion artar.</summary>
public sealed class AppSettings
{
    public const string GlobalId = "global";

    [BsonId]
    public string Id { get; set; } = GlobalId;
    public string ActivePromptVersion { get; set; } = "v3";
    /// <summary>Cevap üretimi: Ollama (yerel, ChatModel) veya Gemini (bulut, GeminiModel). API anahtarı .env'de.</summary>
    public LlmProvider LlmProvider { get; set; } = LlmProvider.Ollama;
    public string ChatModel { get; set; } = "qwen2.5:7b";
    public string GeminiModel { get; set; } = "gemini-3.6-flash";
    /// <summary>Ana Gemini modeli yoğunsa (503) veya kotası dolduysa (429) kullanılır.</summary>
    public string GeminiFallbackModel { get; set; } = "gemini-3.8-flash";
    /// <summary>Groq (OpenAI uyumlu, ücretsiz katman). Limitler model başınadır; yedek model ayrı kota demektir.</summary>
    public string GroqModel { get; set; } = "openai/gpt-oss-120b";
    public string GroqFallbackModel { get; set; } = "openai/gpt-oss-20b";
    public string EmbedModel { get; set; } = "bge-m3";
    public double Temperature { get; set; } = 0.1;
    public int TopK { get; set; } = 4;
    public RetrievalMode RetrievalMode { get; set; } = RetrievalMode.Hybrid;
    public double SimilarityThreshold { get; set; } = 0.0;
    public int HistoryTurns { get; set; } = 3;
    public BannedWordAction BannedWordAction { get; set; } = BannedWordAction.Reject;
    public long ConfigVersion { get; set; } = 1;
    public DateTime UpdatedAt { get; set; } = DateTime.UtcNow;
}

// ---------------------------------------------------------------------------
// Konuşmalar ve loglar
// ---------------------------------------------------------------------------
public sealed class Conversation : Entity
{
    public string Title { get; set; } = "";
    public int MessageCount { get; set; }
    public DateTime CreatedAt { get; set; } = DateTime.UtcNow;
    public DateTime UpdatedAt { get; set; } = DateTime.UtcNow;
}

public static class AnswerTypes
{
    public const string Answered = "answered";
    public const string NoInfo = "no_info";
    public const string OutOfScope = "out_of_scope";
    public const string Blocked = "blocked";       // yasaklı kelime veya injection
    public const string Error = "error";
}

public sealed class SourceRef
{
    public string ChunkKey { get; set; } = "";
    public string DocTitle { get; set; } = "";
    public string Section { get; set; } = "";
    public string SourceFile { get; set; } = "";
}

public sealed class RetrievedRef
{
    public string ChunkKey { get; set; } = "";
    public double Score { get; set; }
}

/// <summary>Bir mesajda tespit edilen tek bir güvenlik sinyali.</summary>
public sealed class SecuritySignal
{
    /// <summary>Sinyali üreten katman: normalize | pattern | language | banned_word | router | canary | heuristic</summary>
    public string Layer { get; set; } = "";
    /// <summary>Kural adı, ör. ignore_previous_instructions, system_prompt_request, zero_width_chars</summary>
    public string Rule { get; set; } = "";
    /// <summary>Eşleşen metin parçası veya kısa açıklama</summary>
    public string? Detail { get; set; }
    /// <summary>Kuralın dili (tr, en, de) — biliniyorsa</summary>
    public string? Lang { get; set; }
}

public enum ReviewStatus { New, Confirmed, FalsePositive }

public static class RiskLevels
{
    public const string Low = "low";
    public const string Medium = "medium";
    public const string High = "high";
}

public sealed class ChatMessage : Entity
{
    [BsonRepresentation(BsonType.ObjectId)]
    public string ConversationId { get; set; } = "";
    public string Role { get; set; } = "user";   // user | assistant
    public string Content { get; set; } = "";
    public DateTime CreatedAt { get; set; } = DateTime.UtcNow;

    // Yalnızca asistan mesajlarında dolu
    public string? AnswerType { get; set; }
    public string? Intent { get; set; }
    public string? PromptVersion { get; set; }
    public string? Model { get; set; }
    public int? LatencyMs { get; set; }
    public string? FilterReason { get; set; }
    public List<SourceRef> Sources { get; set; } = [];
    public List<RetrievedRef> Retrieved { get; set; } = [];
    public int? Feedback { get; set; }           // 1 = beğendi, -1 = beğenmedi
    public string? UserQuestion { get; set; }    // raporlama kolaylığı için asistan mesajında soru da tutulur

    // Güvenlik (asistan mesajında; ilgili kullanıcı mesajının analizidir)
    public bool Suspicious { get; set; }
    public string? Risk { get; set; }            // low | medium | high
    public List<SecuritySignal> SecuritySignals { get; set; } = [];
    public ReviewStatus? Review { get; set; }    // backoffice incelemesi: New | Confirmed | FalsePositive
    public DateTime? ReviewedAt { get; set; }

    // Teşhis (YZ servisinin diagnostics alanı): süreler, token, arama sorusu, hesap kontrolü
    public AnswerDiagnostics? Diagnostics { get; set; }
}

public sealed class MathCheck
{
    public string Expression { get; set; } = "";
    public double Stated { get; set; }
    public double Computed { get; set; }
    public bool Ok { get; set; }
}

public sealed class AnswerDiagnostics
{
    public int? RouterMs { get; set; }
    public int? LlmMs { get; set; }
    public int? PromptTokens { get; set; }
    public int? CompletionTokens { get; set; }
    public bool Truncated { get; set; }
    public string? RouterError { get; set; }
    public List<string> InventedCitations { get; set; } = [];
    public string? SearchQuery { get; set; }
    public List<MathCheck> MathChecks { get; set; } = [];
    /// <summary>Hatalı hesap var mı (sorgu ve rapor kolaylığı için)</summary>
    public bool MathError { get; set; }
}
