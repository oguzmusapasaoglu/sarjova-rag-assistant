using System.Text.Json.Serialization;
using Microsoft.AspNetCore.Http.Features;
using Microsoft.Extensions.Options;
using MongoDB.Driver;
using Scalar.AspNetCore;
using Sarjova.Api.Data;
using Sarjova.Api.Endpoints;
using Sarjova.Api.Options;
using Sarjova.Api.Services;

var builder = WebApplication.CreateBuilder(args);

builder.Services.Configure<MongoOptions>(builder.Configuration.GetSection(MongoOptions.Section));
builder.Services.Configure<AiServiceOptions>(builder.Configuration.GetSection(AiServiceOptions.Section));
builder.Services.Configure<SeedOptions>(builder.Configuration.GetSection(SeedOptions.Section));
builder.Services.Configure<AppInfoOptions>(builder.Configuration.GetSection(AppInfoOptions.Section));

var maxUploadBytes = builder.Configuration.GetValue($"{AppInfoOptions.Section}:MaxUploadMb", 20) * 1024L * 1024L;
builder.Services.Configure<FormOptions>(o => o.MultipartBodyLengthLimit = maxUploadBytes + 1024 * 1024);
builder.WebHost.ConfigureKestrel(k => k.Limits.MaxRequestBodySize = maxUploadBytes + 1024 * 1024);

builder.Services.ConfigureHttpJsonOptions(o =>
    o.SerializerOptions.Converters.Add(new JsonStringEnumConverter()));

builder.Services.AddSingleton<MongoContext>();
builder.Services.AddHttpClient<AiServiceClient>((sp, http) =>
{
    var opt = sp.GetRequiredService<IOptions<AiServiceOptions>>().Value;
    http.BaseAddress = new Uri(opt.BaseUrl);
    http.Timeout = Timeout.InfiniteTimeSpan; // istek bazında ayrı ayrı sınırlanıyor
});
builder.Services.AddScoped<ConfigService>();
builder.Services.AddScoped<DocumentService>();
builder.Services.AddScoped<FaqService>();
builder.Services.AddScoped<ChatService>();
builder.Services.AddHostedService<SeedService>();

builder.Services.AddCors(o => o.AddDefaultPolicy(p => p.AllowAnyOrigin().AllowAnyHeader().AllowAnyMethod()));
builder.Services.AddOpenApi();

var app = builder.Build();

app.UseCors();
app.MapOpenApi();
app.MapScalarApiReference("/docs", o => o.WithTitle("Şarjova RAG Asistanı API"));

app.MapGet("/", () => Results.Redirect("/docs")).ExcludeFromDescription();

app.MapGet("/api/health", async (MongoContext db, AiServiceClient ai, CancellationToken ct) =>
{
    var mongo = false;
    try
    {
        await db.Database.RunCommandAsync((Command<MongoDB.Bson.BsonDocument>)"{ping:1}", cancellationToken: ct);
        mongo = true;
    }
    catch { /* raporlanır */ }
    var aiOk = await ai.IsHealthyAsync(ct);
    var body = new { status = mongo ? "ok" : "degraded", mongo, aiService = aiOk };
    return mongo ? Results.Ok(body) : Results.Json(body, statusCode: 503);
}).WithTags("Sağlık");

app.MapChatEndpoints();
app.MapAdminEndpoints();
app.MapInternalEndpoints();

app.Run();
