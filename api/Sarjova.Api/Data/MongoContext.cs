using Microsoft.Extensions.Options;
using MongoDB.Bson;
using MongoDB.Bson.Serialization.Conventions;
using MongoDB.Driver;
using MongoDB.Driver.GridFS;
using Sarjova.Api.Models;
using Sarjova.Api.Options;

namespace Sarjova.Api.Data;

public sealed class MongoContext
{
    static MongoContext()
    {
        var pack = new ConventionPack
        {
            new CamelCaseElementNameConvention(),
            new IgnoreExtraElementsConvention(true),
            new EnumRepresentationConvention(BsonType.String),
        };
        ConventionRegistry.Register("sarjova", pack, _ => true);
    }

    public MongoContext(IOptions<MongoOptions> options)
    {
        var client = new MongoClient(options.Value.ConnectionString);
        Database = client.GetDatabase(options.Value.Database);
        Files = new GridFSBucket(Database, new GridFSBucketOptions { BucketName = "kb_files" });
    }

    public IMongoDatabase Database { get; }
    public GridFSBucket Files { get; }

    public IMongoCollection<KbDocument> Documents => Database.GetCollection<KbDocument>("kb_documents");
    public IMongoCollection<KbChunk> Chunks => Database.GetCollection<KbChunk>("kb_chunks");
    public IMongoCollection<Faq> Faqs => Database.GetCollection<Faq>("faqs");
    public IMongoCollection<BannedWord> BannedWords => Database.GetCollection<BannedWord>("banned_words");
    public IMongoCollection<PromptTemplate> Prompts => Database.GetCollection<PromptTemplate>("prompts");
    public IMongoCollection<AppSettings> Settings => Database.GetCollection<AppSettings>("settings");
    public IMongoCollection<Conversation> Conversations => Database.GetCollection<Conversation>("conversations");
    public IMongoCollection<ChatMessage> Messages => Database.GetCollection<ChatMessage>("messages");

    public async Task EnsureIndexesAsync(CancellationToken ct)
    {
        await Documents.Indexes.CreateOneAsync(
            new CreateIndexModel<KbDocument>(Builders<KbDocument>.IndexKeys.Ascending(x => x.FileName),
                new CreateIndexOptions { Unique = true }), cancellationToken: ct);

        await Chunks.Indexes.CreateManyAsync(
        [
            new CreateIndexModel<KbChunk>(Builders<KbChunk>.IndexKeys.Ascending(x => x.DocumentId).Ascending(x => x.Order)),
            new CreateIndexModel<KbChunk>(Builders<KbChunk>.IndexKeys.Ascending(x => x.ChunkKey)),
        ], ct);

        await BannedWords.Indexes.CreateOneAsync(
            new CreateIndexModel<BannedWord>(Builders<BannedWord>.IndexKeys.Ascending(x => x.Word),
                new CreateIndexOptions { Unique = true }), cancellationToken: ct);

        await Prompts.Indexes.CreateOneAsync(
            new CreateIndexModel<PromptTemplate>(Builders<PromptTemplate>.IndexKeys.Ascending(x => x.Version).Ascending(x => x.Name),
                new CreateIndexOptions { Unique = true }), cancellationToken: ct);

        await Messages.Indexes.CreateManyAsync(
        [
            new CreateIndexModel<ChatMessage>(Builders<ChatMessage>.IndexKeys.Ascending(x => x.ConversationId).Ascending(x => x.CreatedAt)),
            new CreateIndexModel<ChatMessage>(Builders<ChatMessage>.IndexKeys.Ascending(x => x.AnswerType).Descending(x => x.CreatedAt)),
            new CreateIndexModel<ChatMessage>(Builders<ChatMessage>.IndexKeys.Ascending(x => x.Suspicious).Descending(x => x.CreatedAt)),
        ], ct);

        await Conversations.Indexes.CreateOneAsync(
            new CreateIndexModel<Conversation>(Builders<Conversation>.IndexKeys.Descending(x => x.UpdatedAt)), cancellationToken: ct);
    }
}
