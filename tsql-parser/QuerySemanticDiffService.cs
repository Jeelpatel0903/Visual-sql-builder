using System.Text.RegularExpressions;

public sealed partial class QuerySemanticDiffService
{
    public QuerySemanticDiffResponse Diff(QuerySemanticDiffRequest request)
    {
        var service = new QueryDocumentService();
        var left = service.Parse(new QueryParseRequest(
            request.LeftSource,
            request.ServerMajorVersion,
            request.LeftConsistencyMode,
            DiscoverParameters: true
        ));
        var right = service.Parse(new QueryParseRequest(
            request.RightSource,
            request.ServerMajorVersion,
            request.RightConsistencyMode,
            DiscoverParameters: true
        ));
        var diagnostics = left.Diagnostics.Concat(right.Diagnostics).ToList();
        if (left.Document is null || right.Document is null)
        {
            return new QuerySemanticDiffResponse(
                QueryDocumentService.AnalyzerVersion,
                false,
                Array.Empty<QuerySemanticChange>(),
                0,
                1,
                "Semantic comparison is unresolved because one or both sources could not be parsed.",
                "unresolved",
                diagnostics
            );
        }
        if (left.SourceHash == right.SourceHash)
        {
            return new QuerySemanticDiffResponse(
                QueryDocumentService.AnalyzerVersion,
                true,
                Array.Empty<QuerySemanticChange>(),
                CountNodes(left.Document),
                0,
                "The exact source is identical.",
                "exact_source",
                diagnostics
            );
        }

        var changes = new List<QuerySemanticChange>();
        Compare(
            "source",
            left.Document.Nodes.Select(NodeIdentity).ToList(),
            right.Document.Nodes.Select(NodeIdentity).ToList(),
            changes
        );
        Compare(
            "join",
            left.Document.Joins.Select(JoinIdentity).ToList(),
            right.Document.Joins.Select(JoinIdentity).ToList(),
            changes
        );
        Compare(
            "projection",
            left.Document.Projections.Select(ProjectionIdentity).ToList(),
            right.Document.Projections.Select(ProjectionIdentity).ToList(),
            changes
        );
        Compare(
            "clause",
            left.Document.Clauses.Select(item => $"{item.Kind}:{Normalize(item.Text)}").ToList(),
            right.Document.Clauses.Select(item => $"{item.Kind}:{Normalize(item.Text)}").ToList(),
            changes
        );
        Compare(
            "parameter",
            left.Document.Parameters.Where(item => item.External)
                .Select(item => $"{item.CanonicalName}:{string.Join(",", item.Contexts)}").ToList(),
            right.Document.Parameters.Where(item => item.External)
                .Select(item => $"{item.CanonicalName}:{string.Join(",", item.Contexts)}").ToList(),
            changes
        );
        if (request.LeftConsistencyMode != request.RightConsistencyMode)
        {
            changes.Add(new QuerySemanticChange(
                "modified",
                "consistency_mode",
                request.LeftConsistencyMode,
                request.RightConsistencyMode,
                "statically_proven"
            ));
        }

        var leftWithoutAliases = left.Document.Nodes.Select(item =>
            $"{item.Type}:{item.Database}:{item.Schema}:{item.Table}"
        ).ToList();
        var rightWithoutAliases = right.Document.Nodes.Select(item =>
            $"{item.Type}:{item.Database}:{item.Schema}:{item.Table}"
        ).ToList();
        var aliasOrFormatOnly = changes.Count > 0
            && leftWithoutAliases.SequenceEqual(rightWithoutAliases)
            && left.Document.Joins.Select(JoinIdentity).SequenceEqual(
                right.Document.Joins.Select(JoinIdentity)
            )
            && left.Document.Projections.Select(ProjectionWithoutAlias).SequenceEqual(
                right.Document.Projections.Select(ProjectionWithoutAlias)
            )
            && left.Document.Clauses.Select(item => $"{item.Kind}:{Normalize(item.Text)}").SequenceEqual(
                right.Document.Clauses.Select(item => $"{item.Kind}:{Normalize(item.Text)}")
            )
            && request.LeftConsistencyMode == request.RightConsistencyMode;
        var equivalence = changes.Count == 0
            ? "no_supported_semantic_change_detected"
            : aliasOrFormatOnly
                ? "format_or_alias_only"
                : "structural_changes";
        var summary = changes.Count == 0
            ? "No supported semantic change was detected; unsupported equivalence is not claimed."
            : aliasOrFormatOnly
                ? "Only supported formatting or alias identities changed."
                : $"{changes.Count} supported structural change(s) were detected.";
        return new QuerySemanticDiffResponse(
            QueryDocumentService.AnalyzerVersion,
            true,
            changes,
            CountNodes(left.Document) + CountNodes(right.Document),
            0,
            summary,
            equivalence,
            diagnostics
        );
    }

    private static void Compare(
        string category,
        IReadOnlyList<string> left,
        IReadOnlyList<string> right,
        List<QuerySemanticChange> changes
    )
    {
        var maximum = Math.Max(left.Count, right.Count);
        for (var index = 0; index < maximum; index++)
        {
            var before = index < left.Count ? left[index] : null;
            var after = index < right.Count ? right[index] : null;
            if (before == after) continue;
            changes.Add(new QuerySemanticChange(
                before is null ? "added" : after is null ? "removed" : "modified",
                category,
                before,
                after,
                "statically_proven"
            ));
        }
    }

    private static int CountNodes(QueryDocument document) =>
        document.Nodes.Count + document.Joins.Count + document.Projections.Count
        + document.Clauses.Count + document.Parameters.Count;

    private static string NodeIdentity(QueryDocumentNode item) =>
        $"{item.Type}:{item.Database}:{item.Schema}:{item.Table}:{item.Alias}";

    private static string JoinIdentity(QueryDocumentJoin item) =>
        $"{item.JoinType}:{Normalize(item.Condition)}:{string.Join(",", item.Predicates.Select(
            predicate => $"{predicate.SourceColumn}{predicate.Operator}{predicate.TargetColumn}"
        ))}";

    private static string ProjectionIdentity(QueryDocumentProjection item) =>
        $"{Normalize(item.Expression)}:{item.OutputName}:{item.Alias}:{item.SourceColumn}";

    private static string ProjectionWithoutAlias(QueryDocumentProjection item) =>
        $"{Normalize(item.Expression)}:{item.SourceColumn}";

    private static string Normalize(string value) =>
        Whitespace().Replace(value.Trim(), " ").ToLowerInvariant();

    [GeneratedRegex(@"\s+")]
    private static partial Regex Whitespace();
}
