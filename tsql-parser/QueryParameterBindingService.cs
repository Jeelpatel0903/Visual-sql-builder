using System.Security.Cryptography;
using System.Text;

public sealed class QueryParameterBindingService
{
    public const int MaxDefinitions = ParameterDiscovery.MaxDefinitions;
    public const int MaxMarkers = ParameterDiscovery.MaxOccurrences;

    public QueryParameterBindResponse Bind(QueryParameterBindRequest request)
    {
        var sourceHash = Hash(request.Source);
        var diagnostics = new List<QueryDocumentDiagnostic>();
        if (request.Definitions.Count > MaxDefinitions)
        {
            diagnostics.Add(Error(
                "QUERY_PARAMETER_LIMIT_EXCEEDED",
                $"A query can define at most {MaxDefinitions} parameters."
            ));
            return Failure(request, sourceHash, diagnostics);
        }

        var parsed = new QueryDocumentService().Parse(new QueryParseRequest(
            request.Source,
            request.ServerMajorVersion,
            request.ConsistencyMode,
            DiscoverParameters: true
        ));
        diagnostics.AddRange(parsed.Diagnostics);
        if (!parsed.Success || parsed.Document is null || !parsed.Document.ReadOnly)
            return Failure(request, sourceHash, diagnostics);

        var definitions = new Dictionary<string, QueryParameterBindingDefinition>(
            StringComparer.Ordinal
        );
        foreach (var definition in request.Definitions)
        {
            var canonical = CanonicalName(definition.Name);
            if (canonical.Length == 0)
            {
                diagnostics.Add(Error(
                    "QUERY_PARAMETER_NAME_INVALID",
                    "Every parameter definition requires a non-empty name."
                ));
                continue;
            }
            if (!definitions.TryAdd(canonical, definition))
            {
                diagnostics.Add(Error(
                    "QUERY_PARAMETER_DUPLICATE_DEFINITION",
                    $"Parameter @{canonical} is defined more than once."
                ));
            }
        }

        var external = parsed.Document.Parameters.Where(item => item.External).ToList();
        foreach (var reference in external)
        {
            if (!reference.AllowedContext)
            {
                diagnostics.Add(Error(
                    "QUERY_PARAMETER_CONTEXT_UNSUPPORTED",
                    $"Parameter {reference.Name} is used outside an allowed scalar context."
                ));
            }
            if (!definitions.ContainsKey(reference.CanonicalName))
            {
                diagnostics.Add(Error(
                    "QUERY_PARAMETER_DEFINITION_REQUIRED",
                    $"Parameter {reference.Name} requires a typed definition."
                ));
            }
        }
        foreach (var canonical in definitions.Keys)
        {
            if (!external.Any(item => item.CanonicalName == canonical))
            {
                diagnostics.Add(Error(
                    "QUERY_PARAMETER_UNUSED_DEFINITION",
                    $"Definition @{canonical} does not match an external reference."
                ));
            }
        }
        if (diagnostics.Any(item => item.Blocking))
            return Failure(request, sourceHash, diagnostics);

        var replacements = new List<Replacement>();
        var ordered = new List<(int SourceOrdinal, string CanonicalName, int? ListIndex)>();
        foreach (var reference in external)
        {
            var definition = definitions[reference.CanonicalName];
            var kind = definition.Kind.Trim().ToLowerInvariant();
            if (kind is not ("scalar" or "list"))
            {
                diagnostics.Add(Error(
                    "QUERY_PARAMETER_KIND_UNSUPPORTED",
                    $"Parameter {reference.Name} has unsupported kind '{definition.Kind}'."
                ));
                continue;
            }
            if (kind == "list")
            {
                if (reference.Contexts.Any(context => context != "in_list"))
                {
                    diagnostics.Add(Error(
                        "QUERY_PARAMETER_LIST_CONTEXT_UNSUPPORTED",
                        $"List parameter {reference.Name} is allowed only inside an IN or NOT IN value list."
                    ));
                    continue;
                }
                if (definition.ListLength < 1)
                {
                    diagnostics.Add(Error(
                        "QUERY_PARAMETER_EMPTY_LIST",
                        $"List parameter {reference.Name} is empty.",
                        "Choose an explicit empty-list policy before binding this query."
                    ));
                    continue;
                }
            }
            else if (definition.ListLength != 1)
            {
                diagnostics.Add(Error(
                    "QUERY_PARAMETER_SCALAR_LENGTH_INVALID",
                    $"Scalar parameter {reference.Name} must have list length 1."
                ));
                continue;
            }

            var markerCount = kind == "list" ? definition.ListLength : 1;
            foreach (var occurrence in reference.Occurrences)
            {
                replacements.Add(new Replacement(
                    occurrence.Ordinal,
                    occurrence.Span.StartOffset,
                    occurrence.Span.Length,
                    string.Join(", ", Enumerable.Repeat("?", markerCount))
                ));
                for (var listIndex = 0; listIndex < markerCount; listIndex++)
                {
                    ordered.Add((
                        occurrence.Ordinal * (MaxMarkers + 1) + listIndex,
                        reference.CanonicalName,
                        kind == "list" ? listIndex : null
                    ));
                }
            }
        }
        if (diagnostics.Any(item => item.Blocking))
            return Failure(request, sourceHash, diagnostics);
        if (ordered.Count > MaxMarkers)
        {
            diagnostics.Add(Error(
                "QUERY_PARAMETER_MARKER_LIMIT_EXCEEDED",
                $"Binding would produce {ordered.Count:N0} markers; the limit is {MaxMarkers:N0}."
            ));
            return Failure(request, sourceHash, diagnostics);
        }

        var executable = request.Source;
        var changedRanges = new List<QueryChangedRange>();
        foreach (var replacement in replacements.OrderByDescending(item => item.StartOffset))
        {
            executable = executable.Remove(replacement.StartOffset, replacement.Length)
                .Insert(replacement.StartOffset, replacement.Value);
            changedRanges.Add(new QueryChangedRange(
                replacement.StartOffset,
                replacement.Length,
                replacement.Value.Length
            ));
        }
        var orderedBindings = ordered
            .OrderBy(item => item.SourceOrdinal)
            .Select((item, position) => new QueryParameterOrderedBinding(
                position,
                item.CanonicalName,
                item.ListIndex
            ))
            .ToList();
        return new QueryParameterBindResponse(
            QueryDocumentService.AnalyzerVersion,
            true,
            sourceHash,
            executable,
            orderedBindings,
            changedRanges.OrderBy(item => item.StartOffset).ToList(),
            diagnostics,
            true,
            "scriptdom_external_parameter_occurrences"
        );
    }

    private static QueryParameterBindResponse Failure(
        QueryParameterBindRequest request,
        string sourceHash,
        IReadOnlyList<QueryDocumentDiagnostic> diagnostics
    ) => new(
        QueryDocumentService.AnalyzerVersion,
        false,
        sourceHash,
        request.Source,
        Array.Empty<QueryParameterOrderedBinding>(),
        Array.Empty<QueryChangedRange>(),
        diagnostics,
        false,
        "unresolved"
    );

    private static QueryDocumentDiagnostic Error(
        string code,
        string message,
        string remediation = "Review the typed parameter definitions and retry."
    ) => new(code, "error", true, message, remediation);

    private static string CanonicalName(string name) =>
        name.Trim().TrimStart('@').ToLowerInvariant();

    private static string Hash(string value) =>
        Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(value))).ToLowerInvariant();

    private sealed record Replacement(
        int Ordinal,
        int StartOffset,
        int Length,
        string Value
    );
}
