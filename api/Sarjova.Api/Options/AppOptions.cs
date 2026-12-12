namespace Sarjova.Api.Options;

public sealed class MongoOptions
{
    public const string Section = "Mongo";
    public string ConnectionString { get; set; } = "mongodb://localhost:27017";
    public string Database { get; set; } = "sarjova";
}

public sealed class AiServiceOptions
{
    public const string Section = "AiService";
    public string BaseUrl { get; set; } = "http://localhost:8000";
    public int ChatTimeoutSeconds { get; set; } = 180;
    public int IngestTimeoutSeconds { get; set; } = 600;
}

public sealed class SeedOptions
{
    public const string Section = "Seed";
    public bool Enabled { get; set; } = true;
    /// <summary>Başlangıçta yüklenecek PDF'lerin klasörü.</summary>
    public string? KnowledgeBaseDir { get; set; }
    /// <summary>Başlangıçta yüklenecek prompt dosyalarının klasörü (alt klasör = sürüm).</summary>
    public string? PromptsDir { get; set; }
    /// <summary>YZ servisi hazır olana kadar en fazla kaç saniye beklensin.</summary>
    public int AiWaitSeconds { get; set; } = 900;
    public List<string> DefaultBannedWords { get; set; } = [];
}

public sealed class AppInfoOptions
{
    public const string Section = "App";
    public string TestDataNotice { get; set; } =
        "Bu uygulama test verisi ile çalışmaktadır. Veriler hiçbir kurum veya kuruluşu temsil etmemektedir.";
    public int MaxMessageLength { get; set; } = 1000;
    public int MaxUploadMb { get; set; } = 20;
}
