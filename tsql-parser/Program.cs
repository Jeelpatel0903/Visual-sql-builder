using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Microsoft.AspNetCore.Http.Json;

var builder = WebApplication.CreateBuilder(args);
builder.Services.Configure<JsonOptions>(options =>
{
    options.SerializerOptions.PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower;
    options.SerializerOptions.DictionaryKeyPolicy = JsonNamingPolicy.SnakeCaseLower;
});
builder.Services.AddSingleton<TsqlAnalysisService>();
builder.Services.AddSingleton<QueryDocumentService>();
builder.Services.AddSingleton<QueryFormattingService>();
builder.Services.AddSingleton<QueryParameterBindingService>();
builder.Services.AddSingleton<QuerySemanticDiffService>();
builder.Services.AddSingleton<QueryDocumentV3Service>();
builder.Services.AddSingleton<ProfilerAnalysisService>();

var app = builder.Build();
app.MapGet("/health", () => Results.Ok(new { status = "ok", parser = TsqlAnalysisService.AnalyzerVersion }));
var desktopToken = Environment.GetEnvironmentVariable("VSB_PARSER_TOKEN");
if (!string.IsNullOrWhiteSpace(desktopToken))
{
    app.MapPost("/shutdown", (HttpRequest request, IHostApplicationLifetime lifetime) =>
    {
        var supplied = request.Headers["X-VSB-Parser-Token"].ToString();
        if (!FixedTimeEquals(supplied, desktopToken)) return Results.Unauthorized();
        lifetime.StopApplication();
        return Results.Ok(new { status = "stopping" });
    });
}
app.MapPost("/parse", (ParseRequest request, TsqlAnalysisService analyzer) =>
{
    if (string.IsNullOrWhiteSpace(request.Source))
    {
        return Results.BadRequest(new { detail = "Source is required." });
    }
    if (request.Source.Length > 2_000_000)
    {
        return Results.Json(
            new { detail = "Source exceeds the 2,000,000 character analysis limit." },
            statusCode: StatusCodes.Status413PayloadTooLarge
        );
    }

    return Results.Ok(analyzer.Parse(request));
});

app.MapPost("/query/parse", (QueryParseRequest request, QueryDocumentService service) =>
{
    if (request.Source.Length > 2_000_000)
    {
        return Results.Json(
            new { detail = "Source exceeds the 2,000,000 character analysis limit." },
            statusCode: StatusCodes.Status413PayloadTooLarge
        );
    }
    return Results.Ok(service.Parse(request));
});

app.MapPost("/query/edit", (QueryEditRequest request, QueryDocumentService service) =>
{
    if (request.Source.Length > 2_000_000)
    {
        return Results.Json(
            new { detail = "Source exceeds the 2,000,000 character edit limit." },
            statusCode: StatusCodes.Status413PayloadTooLarge
        );
    }
    var response = service.Edit(request);
    return response.Success
        ? Results.Ok(response)
        : Results.Json(response, statusCode: StatusCodes.Status422UnprocessableEntity);
});

app.MapPost("/query/format", (QueryFormatRequest request, QueryFormattingService service) =>
{
    if (request.Source.Length > 2_000_000)
    {
        return Results.Json(
            new { detail = "Source exceeds the 2,000,000 character formatting limit." },
            statusCode: StatusCodes.Status413PayloadTooLarge
        );
    }
    var response = service.Format(request);
    return response.Success
        ? Results.Ok(response)
        : Results.Json(response, statusCode: StatusCodes.Status422UnprocessableEntity);
});

app.MapPost("/query/parameters/bind", (
    QueryParameterBindRequest request,
    QueryParameterBindingService service
) =>
{
    if (request.Source.Length > 2_000_000)
    {
        return Results.Json(
            new { detail = "Source exceeds the 2,000,000 character parameter binding limit." },
            statusCode: StatusCodes.Status413PayloadTooLarge
        );
    }
    var response = service.Bind(request);
    return response.Success
        ? Results.Ok(response)
        : Results.Json(response, statusCode: StatusCodes.Status422UnprocessableEntity);
});

app.MapPost("/query/diff", (
    QuerySemanticDiffRequest request,
    QuerySemanticDiffService service
) =>
{
    if (
        request.LeftSource.Length > 2_000_000
        || request.RightSource.Length > 2_000_000
    )
    {
        return Results.Json(
            new { detail = "A source exceeds the 2,000,000 character semantic diff limit." },
            statusCode: StatusCodes.Status413PayloadTooLarge
        );
    }
    var response = service.Diff(request);
    return response.Success
        ? Results.Ok(response)
        : Results.Json(response, statusCode: StatusCodes.Status422UnprocessableEntity);
});

app.MapPost("/query/v3/parse", (
    QueryV3ParseRequest request,
    QueryDocumentV3Service service
) =>
{
    if (request.Source.Length > QueryDocumentV3Service.MaxSourceLength)
    {
        return Results.Json(
            new { detail = $"Source exceeds the {QueryDocumentV3Service.MaxSourceLength:N0} character V3 analysis limit." },
            statusCode: StatusCodes.Status413PayloadTooLarge
        );
    }
    return Results.Ok(service.Parse(request));
});

app.MapPost("/query/v3/edit", (
    QueryV3EditRequest request,
    QueryDocumentV3Service service
) =>
{
    if (request.Source.Length > QueryDocumentV3Service.MaxSourceLength)
    {
        return Results.Json(
            new { detail = $"Source exceeds the {QueryDocumentV3Service.MaxSourceLength:N0} character V3 edit limit." },
            statusCode: StatusCodes.Status413PayloadTooLarge
        );
    }
    var response = service.Edit(request);
    return response.Success
        ? Results.Ok(response)
        : Results.Json(
            response,
            statusCode: response.Diagnostics.Any(
                item => item.Code is "V3_SOURCE_CHANGED" or "V3_ANALYZER_CHANGED"
            )
                ? StatusCodes.Status409Conflict
                : StatusCodes.Status422UnprocessableEntity
        );
});

app.MapPost("/profile/analyze", (ProfilerAnalyzeRequest request, ProfilerAnalysisService service) =>
{
    if (string.IsNullOrWhiteSpace(request.Source))
    {
        return Results.BadRequest(new { detail = "Source is required." });
    }
    if (request.Source.Length > 2_000_000)
    {
        return Results.Json(
            new { detail = "Source exceeds the 2,000,000 character profiler limit." },
            statusCode: StatusCodes.Status413PayloadTooLarge
        );
    }
    var response = service.Analyze(request);
    return response.Success
        ? Results.Ok(response)
        : Results.Json(response, statusCode: StatusCodes.Status422UnprocessableEntity);
});

app.Run();

static bool FixedTimeEquals(string supplied, string expected)
{
    var suppliedBytes = Encoding.UTF8.GetBytes(supplied);
    var expectedBytes = Encoding.UTF8.GetBytes(expected);
    return suppliedBytes.Length == expectedBytes.Length
        && CryptographicOperations.FixedTimeEquals(suppliedBytes, expectedBytes);
}
