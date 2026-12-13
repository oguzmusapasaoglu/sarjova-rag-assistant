using MongoDB.Bson;
using MongoDB.Driver;
using Sarjova.Api.Data;
using Sarjova.Api.Models;

namespace Sarjova.Api.Services;

public sealed class DuplicateDocumentException(string fileName)
    : Exception($"'{fileName}' adlı bir doküman zaten yüklü. Önce silin veya yeniden işleyin.");

/// <summary>
/// PDF yükleme akışı: dosya GridFS'e kaydedilir → YZ servisi chunk'ları ve embedding'leri çıkarır →
/// chunk'lar Mongo'ya yazılır → YZ servisine önbellek yenileme bildirimi gider.
/// </summary>
public sealed class DocumentService(MongoContext db, AiServiceClient ai, ConfigService config, ILogger<DocumentService> logger)
{
    public async Task<KbDocument> UploadAsync(string fileName, Stream content, string source, CancellationToken ct)
    {
        fileName = Path.GetFileName(fileName);
        if (await db.Documents.Find(x => x.FileName == fileName).AnyAsync(ct))
            throw new DuplicateDocumentException(fileName);

        using var buffer = new MemoryStream();
        await content.CopyToAsync(buffer, ct);
        buffer.Position = 0;

        var gridFsId = await db.Files.UploadFromStreamAsync(fileName, buffer, cancellationToken: ct);
        var doc = new KbDocument
        {
            FileName = fileName,
            GridFsId = gridFsId.ToString(),
            SizeBytes = buffer.Length,
            Source = source,
        };
        await db.Documents.InsertOneAsync(doc, cancellationToken: ct);

        buffer.Position = 0;
        return await ProcessAsync(doc, buffer, ct);
    }

    public async Task<KbDocument?> ReprocessAsync(string id, CancellationToken ct)
    {
        var doc = await db.Documents.Find(x => x.Id == id).FirstOrDefaultAsync(ct);
        if (doc is null) return null;

        using var buffer = new MemoryStream();
        await db.Files.DownloadToStreamAsync(ObjectId.Parse(doc.GridFsId), buffer, cancellationToken: ct);
        buffer.Position = 0;
        return await ProcessAsync(doc, buffer, ct);
    }

    public async Task<bool> DeleteAsync(string id, CancellationToken ct)
    {
        var doc = await db.Documents.Find(x => x.Id == id).FirstOrDefaultAsync(ct);
        if (doc is null) return false;

        await db.Chunks.DeleteManyAsync(x => x.DocumentId == id, ct);
        try { await db.Files.DeleteAsync(ObjectId.Parse(doc.GridFsId), ct); }
        catch (Exception ex) { logger.LogWarning("GridFS dosyası silinemedi: {Message}", ex.Message); }
        await db.Documents.DeleteOneAsync(x => x.Id == id, ct);
        await config.BumpAsync(ct);
        return true;
    }

    public async Task<(Stream Stream, string FileName)?> OpenFileAsync(string id, CancellationToken ct)
    {
        var doc = await db.Documents.Find(x => x.Id == id).FirstOrDefaultAsync(ct);
        if (doc is null) return null;
        var stream = await db.Files.OpenDownloadStreamAsync(ObjectId.Parse(doc.GridFsId), cancellationToken: ct);
        return (stream, doc.FileName);
    }

    private async Task<KbDocument> ProcessAsync(KbDocument doc, Stream pdf, CancellationToken ct)
    {
        await SetStatus(doc, DocumentStatus.Processing, null, ct);
        try
        {
            var result = await ai.IngestAsync(doc.Id, doc.FileName, pdf, ct);

            var chunks = result.Chunks.Select((c, i) => new KbChunk
            {
                DocumentId = doc.Id,
                ChunkKey = c.ChunkId,
                Order = i,
                SourceFile = c.SourceFile,
                DocTitle = c.DocTitle,
                Section = c.Section,
                Page = c.Page,
                Text = c.Text,
                EmbedText = c.EmbedText,
                CharCount = c.CharCount,
                Embedding = c.Embedding,
                Metadata = new ChunkMetadata
                {
                    Version = c.Metadata?.Version,
                    EffectiveDate = c.Metadata?.EffectiveDate,
                    Owner = c.Metadata?.Owner,
                    IsTestData = c.Metadata?.IsTestData ?? false,
                },
            }).ToList();

            // Yeniden işlemede önceki chunk'ların aktif/pasif durumu korunur
            var previouslyInactive = (await db.Chunks.Find(x => x.DocumentId == doc.Id && !x.Active)
                    .Project(x => x.ChunkKey).ToListAsync(ct)).ToHashSet();
            foreach (var c in chunks.Where(c => previouslyInactive.Contains(c.ChunkKey)))
                c.Active = false;

            await db.Chunks.DeleteManyAsync(x => x.DocumentId == doc.Id, ct);
            if (chunks.Count > 0)
                await db.Chunks.InsertManyAsync(chunks, cancellationToken: ct);

            doc.Title = result.DocTitle;
            doc.DocCode = result.DocId;
            doc.ChunkCount = chunks.Count;
            doc.ProcessedAt = DateTime.UtcNow;
            await SetStatus(doc, DocumentStatus.Ready, null, ct);
            await config.BumpAsync(ct);
            logger.LogInformation("{File} işlendi: {Count} chunk", doc.FileName, chunks.Count);
        }
        catch (Exception ex) when (ex is not OperationCanceledException || !ct.IsCancellationRequested)
        {
            logger.LogError(ex, "{File} işlenemedi", doc.FileName);
            await SetStatus(doc, DocumentStatus.Failed, ex.Message, ct);
        }
        return doc;
    }

    private async Task SetStatus(KbDocument doc, DocumentStatus status, string? error, CancellationToken ct)
    {
        doc.Status = status;
        doc.Error = error;
        await db.Documents.ReplaceOneAsync(x => x.Id == doc.Id, doc, cancellationToken: ct);
    }
}
