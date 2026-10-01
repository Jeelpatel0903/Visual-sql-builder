using System.Security.Cryptography;
using System.Text;
using Microsoft.SqlServer.TransactSql.ScriptDom;

public sealed class QueryDocumentService
{
    public const string AnalyzerVersion = "query-document-scriptdom-180.37.3-v2";
    public const int MaxSelectColumns = 4_096;

    private static readonly HashSet<TableHintKind> ConflictingNolockHints = new()
    {
        TableHintKind.HoldLock,
        TableHintKind.ReadCommitted,
        TableHintKind.ReadCommittedLock,
        TableHintKind.RepeatableRead,
        TableHintKind.Serializable,
        TableHintKind.Snapshot,
    };

    public QueryDocumentResponse Parse(QueryParseRequest request)
    {
        var analysis = Analyze(
            request.Source,
            request.ServerMajorVersion,
            request.ConsistencyMode,
            request.DiscoverParameters,
            request.DiscoverPerformance
        );
        return new QueryDocumentResponse(
            AnalyzerVersion,
            analysis.Document is not null && !analysis.Diagnostics.Any(item => item.Severity == "error"),
            Hash(request.Source),
            analysis.Document,
            analysis.Diagnostics
        );
    }

    public QueryEditResponse Edit(QueryEditRequest request)
    {
        var actualHash = Hash(request.Source);
        if (!string.Equals(actualHash, request.BaseSourceHash, StringComparison.OrdinalIgnoreCase))
        {
            return Failure(
                request.Source,
                "SOURCE_CHANGED",
                "The SQL changed after this edit was prepared.",
                "Apply the latest SQL to Visual and retry the edit."
            );
        }

        var operationType = request.Operation.Type.Trim().ToLowerInvariant();
        var analysis = Analyze(
            request.Source,
            request.ServerMajorVersion,
            request.ConsistencyMode,
            operationType == "rename_parameter",
            false
        );
        if (analysis.Document is null || analysis.Script is null || analysis.Select is null)
        {
            return new QueryEditResponse(
                AnalyzerVersion,
                false,
                request.Source,
                actualHash,
                analysis.Document,
                analysis.Diagnostics,
                Array.Empty<QueryChangedRange>()
            );
        }

        if (!analysis.Document.ReadOnly)
        {
            return Failure(
                request.Source,
                "QUERY_NOT_READ_ONLY",
                "Visual edits are disabled because this batch is not one read-only SELECT statement.",
                "Remove non-SELECT statements and apply the SQL again."
            );
        }

        return operationType switch
        {
            "add_projection" => AddProjection(request, analysis),
            "add_projections" => AddProjections(request, analysis),
            "remove_projection" => RemoveProjection(request, analysis),
            "remove_projections" => RemoveProjections(request, analysis),
            "apply_nolock" => ApplyNolock(request, analysis),
            "rename_parameter" => RenameParameter(request, analysis),
            _ => Failure(
                request.Source,
                "EDIT_NOT_SUPPORTED",
                $"Edit operation '{request.Operation.Type}' is not supported.",
                "Apply a supported visual edit or change the SQL directly."
            ),
        };
    }

    private QueryEditResponse RenameParameter(
        QueryEditRequest request,
        QueryAnalysis analysis
    )
    {
        var oldName = (
            request.Operation.ProjectionId ?? string.Empty
        ).Trim().TrimStart('@');
        var newName = (
            request.Operation.Expression ?? string.Empty
        ).Trim().TrimStart('@');
        if (
            oldName.Length == 0
            || newName.Length == 0
            || newName.Length > 128
            || !(newName[0] == '_' || char.IsLetter(newName[0]))
            || newName.Any(character =>
                character != '_' && !char.IsLetterOrDigit(character)
            )
        )
        {
            return Failure(
                request.Source,
                "PARAMETER_RENAME_INVALID",
                "Parameter rename requires an existing name and a valid replacement identifier.",
                "Use Unicode letters, digits, or underscore and begin with a letter or underscore."
            );
        }
        var target = analysis.Document!.Parameters.SingleOrDefault(
            item => string.Equals(
                item.CanonicalName,
                oldName,
                StringComparison.OrdinalIgnoreCase
            )
        );
        if (target is null || target.Occurrences.Count == 0)
        {
            return Failure(
                request.Source,
                "PARAMETER_NOT_FOUND",
                "The parser could not prove any occurrence of this parameter.",
                "Reparse the exact SQL and select a discovered parameter."
            );
        }
        if (analysis.Document.Parameters.Any(item =>
            item != target
            && string.Equals(
                item.CanonicalName,
                newName,
                StringComparison.OrdinalIgnoreCase
            )
        ))
        {
            return Failure(
                request.Source,
                "PARAMETER_RENAME_CONFLICT",
                "The replacement parameter name already exists in this query.",
                "Choose a unique local parameter name."
            );
        }
        var replacement = $"@{newName}";
        var ranges = target.Occurrences
            .Select(item => new QueryChangedRange(
                item.Span.StartOffset,
                item.Span.Length,
                replacement.Length
            ))
            .OrderBy(item => item.StartOffset)
            .ToArray();
        var updated = request.Source;
        foreach (var range in ranges.OrderByDescending(item => item.StartOffset))
        {
            updated = updated.Remove(range.StartOffset, range.OldLength)
                .Insert(range.StartOffset, replacement);
        }
        var reparsed = Parse(new QueryParseRequest(
            updated,
            request.ServerMajorVersion,
            request.ConsistencyMode,
            DiscoverParameters: true
        ));
        if (
            !reparsed.Success
            || reparsed.Document?.ReadOnly != true
            || reparsed.Document.Parameters.Any(item =>
                string.Equals(
                    item.CanonicalName,
                    oldName,
                    StringComparison.OrdinalIgnoreCase
                )
            )
        )
        {
            return Failure(
                request.Source,
                "PARAMETER_RENAME_REPARSE_FAILED",
                "The complete parameter occurrence set could not be renamed safely.",
                "The exact source was not changed."
            );
        }
        return new QueryEditResponse(
            AnalyzerVersion,
            true,
            updated,
            Hash(updated),
            reparsed.Document,
            reparsed.Diagnostics,
            ranges
        );
    }

    private QueryEditResponse AddProjections(QueryEditRequest request, QueryAnalysis analysis)
    {
        if (!analysis.Document!.SupportsVisualProjectionEdits || analysis.RootQuery is not QuerySpecification query)
        {
            return Failure(
                request.Source,
                "SET_PROJECTION_REQUIRES_ALL_BRANCHES",
                "Columns cannot be added to only one set-operation branch.",
                "Edit every UNION, INTERSECT, or EXCEPT branch in SQL mode."
            );
        }

        var expressions = (request.Operation.Expressions ?? Array.Empty<string>())
            .Select(item => item.Trim())
            .Where(item => item.Length > 0)
            .Distinct(StringComparer.OrdinalIgnoreCase)
            .ToList();
        if (expressions.Count == 0)
        {
            return Failure(
                request.Source,
                "EXPRESSIONS_REQUIRED",
                "No output columns were selected.",
                "Select at least one column before using Select all."
            );
        }
        if (expressions.Count > MaxSelectColumns
            || query.SelectElements.Count + expressions.Count > MaxSelectColumns)
        {
            return Failure(
                request.Source,
                "TOO_MANY_EXPRESSIONS",
                $"SQL Server supports at most {MaxSelectColumns:N0} columns in one SELECT statement.",
                $"Keep the final SELECT list at or below {MaxSelectColumns:N0} columns and retry."
            );
        }
        foreach (var expression in expressions)
        {
            if (!IsValidProjectionExpression(expression, request.ServerMajorVersion, out var expressionError))
            {
                return Failure(
                    request.Source,
                    "INVALID_EXPRESSION",
                    $"{expression}: {expressionError}",
                    "Fix the invalid column expression before adding the batch."
                );
            }
        }
        if (query.SelectElements.Count == 0)
        {
            return Failure(
                request.Source,
                "SELECT_LIST_NOT_FOUND",
                "The active SELECT list could not be located.",
                "Edit this query in SQL mode."
            );
        }

        var last = query.SelectElements[^1];
        var insertionOffset = last.StartOffset + last.FragmentLength;
        var newLine = DetectNewLine(request.Source);
        var insertion = string.Concat(expressions.Select(expression => $",{newLine}    {expression}"));
        var updated = request.Source.Insert(insertionOffset, insertion);
        return Success(updated, request, new QueryChangedRange(insertionOffset, 0, insertion.Length));
    }

    private QueryEditResponse AddProjection(QueryEditRequest request, QueryAnalysis analysis)
    {
        if (!analysis.Document!.SupportsVisualProjectionEdits || analysis.RootQuery is not QuerySpecification query)
        {
            return Failure(
                request.Source,
                "SET_PROJECTION_REQUIRES_ALL_BRANCHES",
                "A projection cannot be added to only one set-operation branch.",
                "Edit every UNION/INTERSECT/EXCEPT branch in SQL mode."
            );
        }

        var expression = request.Operation.Expression?.Trim() ?? string.Empty;
        if (expression.Length == 0)
        {
            return Failure(
                request.Source,
                "EXPRESSION_REQUIRED",
                "The output expression is empty.",
                "Choose a column or enter a valid scalar expression."
            );
        }
        if (!IsValidProjectionExpression(expression, request.ServerMajorVersion, out var expressionError))
        {
            return Failure(
                request.Source,
                "INVALID_EXPRESSION",
                expressionError,
                "Fix the expression before adding it to the SELECT list."
            );
        }
        if (query.SelectElements.Count == 0)
        {
            return Failure(
                request.Source,
                "SELECT_LIST_NOT_FOUND",
                "The active SELECT list could not be located.",
                "Edit this query in SQL mode."
            );
        }

        var alias = request.Operation.Alias?.Trim();
        if (!string.IsNullOrEmpty(alias))
        {
            expression += $" AS {QuoteIdentifier(alias)}";
        }
        var last = query.SelectElements[^1];
        var insertionOffset = last.StartOffset + last.FragmentLength;
        var insertion = $",{DetectNewLine(request.Source)}    {expression}";
        var updated = request.Source.Insert(insertionOffset, insertion);
        return Success(updated, request, new QueryChangedRange(insertionOffset, 0, insertion.Length));
    }

    private QueryEditResponse RemoveProjection(QueryEditRequest request, QueryAnalysis analysis)
    {
        var projectionId = request.Operation.ProjectionId?.Trim();
        return RemoveProjections(request, analysis, string.IsNullOrWhiteSpace(projectionId)
            ? Array.Empty<string>()
            : new[] { projectionId });
    }

    private QueryEditResponse RemoveProjections(QueryEditRequest request, QueryAnalysis analysis)
    {
        return RemoveProjections(request, analysis, request.Operation.ProjectionIds ?? Array.Empty<string>());
    }

    private QueryEditResponse RemoveProjections(
        QueryEditRequest request,
        QueryAnalysis analysis,
        IReadOnlyCollection<string> requestedIds
    )
    {
        if (!analysis.Document!.SupportsVisualProjectionEdits || analysis.RootQuery is not QuerySpecification query)
        {
            return Failure(
                request.Source,
                "SET_PROJECTION_REQUIRES_ALL_BRANCHES",
                "A projection cannot be removed from only one set-operation branch.",
                "Edit every UNION/INTERSECT/EXCEPT branch in SQL mode."
            );
        }
        var ids = requestedIds
            .Select(id => id.Trim())
            .Where(id => id.Length > 0)
            .ToHashSet(StringComparer.Ordinal);
        if (ids.Count == 0)
        {
            return Failure(
                request.Source,
                "PROJECTION_IDS_REQUIRED",
                "No output columns were selected for removal.",
                "Apply the latest SQL and retry Deselect all."
            );
        }
        var indexed = query.SelectElements
            .Select((element, elementIndex) => new
            {
                Index = elementIndex,
                Id = $"projection-{elementIndex + 1}-{element.StartOffset}",
            })
            .ToList();
        var selectedIndexes = indexed
            .Where(item => ids.Contains(item.Id))
            .Select(item => item.Index)
            .OrderBy(index => index)
            .ToList();
        if (selectedIndexes.Count != ids.Count)
        {
            return Failure(
                request.Source,
                "PROJECTION_NOT_FOUND",
                "One or more selected output columns no longer exist in the applied SQL.",
                "Apply the latest SQL and retry the edit."
            );
        }
        if (selectedIndexes.Count >= query.SelectElements.Count)
        {
            return Failure(
                request.Source,
                "LAST_PROJECTION_REQUIRED",
                "At least one output column is required.",
                "Keep one output expression or add another column before deselecting this table."
            );
        }

        var ranges = new List<QueryChangedRange>();
        var groups = new List<(int Start, int End)>();
        foreach (var index in selectedIndexes)
        {
            if (groups.Count == 0 || index != groups[^1].End + 1)
                groups.Add((index, index));
            else
                groups[^1] = (groups[^1].Start, index);
        }
        foreach (var group in groups)
        {
            int start;
            int end;
            if (group.End < query.SelectElements.Count - 1)
            {
                var first = query.SelectElements[group.Start];
                var last = query.SelectElements[group.End];
                var next = query.SelectElements[group.End + 1];
                var searchStart = last.StartOffset + last.FragmentLength;
                var comma = request.Source.IndexOf(',', searchStart, next.StartOffset - searchStart);
                if (comma < 0) return ProjectionSeparatorFailure(request.Source);
                start = first.StartOffset;
                end = comma + 1;
            }
            else
            {
                var previous = query.SelectElements[group.Start - 1];
                var first = query.SelectElements[group.Start];
                var last = query.SelectElements[group.End];
                var searchStart = previous.StartOffset + previous.FragmentLength;
                var between = request.Source.Substring(searchStart, first.StartOffset - searchStart);
                var relativeComma = between.LastIndexOf(',');
                if (relativeComma < 0) return ProjectionSeparatorFailure(request.Source);
                start = searchStart + relativeComma;
                end = last.StartOffset + last.FragmentLength;
            }
            ranges.Add(new QueryChangedRange(start, end - start, 0));
        }
        var updated = request.Source;
        foreach (var range in ranges.OrderByDescending(item => item.StartOffset))
            updated = updated.Remove(range.StartOffset, range.OldLength);
        return Success(updated, request, ranges.OrderBy(item => item.StartOffset).ToArray());
    }

    private static QueryEditResponse ProjectionSeparatorFailure(string source) => Failure(
        source,
        "PROJECTION_SEPARATOR_NOT_FOUND",
        "The SELECT-list separator could not be patched safely.",
        "Remove these expressions in SQL mode."
    );

    private QueryEditResponse ApplyNolock(QueryEditRequest request, QueryAnalysis analysis)
    {
        var candidates = analysis.NolockSources
            .Where(source => source.IsJoined && source.IsEligible && !source.HasNolock)
            .ToList();
        return ApplyNolockCandidates(request, candidates);
    }

    private QueryEditResponse ApplyNolockCandidates(
        QueryEditRequest request,
        List<NolockSourceInfo> candidates
    )
    {
        if (candidates.Count == 0)
        {
            return Success(request.Source, request);
        }
        var conflict = candidates.FirstOrDefault(source => source.HasConflictingHint);
        if (conflict is not null)
        {
            return Failure(
                request.Source,
                "NOLOCK_HINT_CONFLICT",
                $"{conflict.DisplayName} already has an incompatible isolation table hint.",
                "Resolve the existing table hint in SQL mode before applying NOLOCK."
            );
        }

        var updated = request.Source;
        var ranges = new List<QueryChangedRange>();
        foreach (var source in candidates.OrderByDescending(item => item.Reference.StartOffset))
        {
            var reference = source.Reference;
            int insertionOffset;
            string insertion;
            if (reference.TableHints.Count == 0)
            {
                insertionOffset = reference.StartOffset + reference.FragmentLength;
                insertion = " WITH (NOLOCK)";
            }
            else
            {
                var lastHint = reference.TableHints[^1];
                var searchStart = lastHint.StartOffset + lastHint.FragmentLength;
                var referenceEnd = reference.StartOffset + reference.FragmentLength;
                var searchLength = Math.Max(0, referenceEnd - searchStart);
                var closeParen = searchLength == 0
                    ? -1
                    : request.Source.IndexOf(')', searchStart, searchLength);
                if (closeParen < 0)
                {
                    return Failure(
                        request.Source,
                        "TABLE_HINT_SPAN_INVALID",
                        $"The existing table hints for {source.DisplayName} could not be patched safely.",
                        "Add NOLOCK to this source in SQL mode."
                    );
                }
                insertionOffset = closeParen;
                insertion = ", NOLOCK";
            }
            updated = updated.Insert(insertionOffset, insertion);
            ranges.Add(new QueryChangedRange(insertionOffset, 0, insertion.Length));
        }
        return Success(updated, request, ranges.ToArray());
    }

    private QueryEditResponse Success(
        string source,
        QueryEditRequest request,
        params QueryChangedRange[] ranges
    )
    {
        var parsed = Parse(new QueryParseRequest(source, request.ServerMajorVersion, request.ConsistencyMode));
        return new QueryEditResponse(
            AnalyzerVersion,
            parsed.Success,
            source,
            parsed.SourceHash,
            parsed.Document,
            parsed.Diagnostics,
            ranges
        );
    }

    private static QueryEditResponse Failure(
        string source,
        string code,
        string message,
        string remediation
    ) => new(
        AnalyzerVersion,
        false,
        source,
        Hash(source),
        null,
        new[] { new QueryDocumentDiagnostic(code, "error", true, message, remediation) },
        Array.Empty<QueryChangedRange>()
    );

    private QueryAnalysis Analyze(
        string source,
        int? serverMajorVersion,
        string consistencyMode,
        bool discoverParameters,
        bool discoverPerformance
    )
    {
        var diagnostics = new List<QueryDocumentDiagnostic>();
        if (string.IsNullOrWhiteSpace(source))
        {
            diagnostics.Add(new QueryDocumentDiagnostic(
                "QUERY_EMPTY", "error", true, "SQL is empty.",
                "Enter one read-only SELECT statement."
            ));
            return new QueryAnalysis(null, null, null, null, Array.Empty<NolockSourceInfo>(), diagnostics);
        }

        var parser = TsqlAnalysisService.CreateParser(serverMajorVersion);
        using var reader = new StringReader(source);
        var fragment = parser.Parse(reader, out var errors);
        if (errors.Count > 0)
        {
            diagnostics.AddRange(errors.Select(error => new QueryDocumentDiagnostic(
                "PARSE_ERROR",
                "error",
                true,
                error.Message,
                "Fix the syntax at the reported location and apply the SQL again.",
                new ParsedSpan(error.Line, error.Column, error.Line, error.Column + 1, error.Offset, 1)
            )));
            return new QueryAnalysis(null, null, null, null, Array.Empty<NolockSourceInfo>(), diagnostics);
        }

        if (fragment is not TSqlScript script)
        {
            diagnostics.Add(new QueryDocumentDiagnostic(
                "SCRIPT_EXPECTED", "error", true, "The input is not a T-SQL script.",
                "Enter one read-only SELECT statement."
            ));
            return new QueryAnalysis(null, null, null, null, Array.Empty<NolockSourceInfo>(), diagnostics);
        }

        var statements = script.Batches.SelectMany(batch => batch.Statements).ToList();
        var select = statements.Count == 1 ? statements[0] as SelectStatement : null;
        var readOnly = select is not null;
        if (statements.Count != 1)
        {
            diagnostics.Add(new QueryDocumentDiagnostic(
                "SINGLE_SELECT_REQUIRED", "error", true,
                "Query Builder accepts exactly one statement per document.",
                "Keep one SELECT statement in this query document."
            ));
        }
        else if (select is null)
        {
            diagnostics.Add(new QueryDocumentDiagnostic(
                "READ_ONLY_SELECT_REQUIRED", "error", true,
                $"{statements[0].GetType().Name} is not allowed in Query Builder.",
                "Use a SELECT statement. Data-changing and executable statements are blocked.",
                SpanHelper.From(source, statements[0])
            ));
        }

        if (select is not null)
        {
            var safety = new QuerySafetyVisitor(source);
            select.Accept(safety);
            diagnostics.AddRange(safety.Diagnostics);
            readOnly = safety.Diagnostics.All(item => !item.Blocking);
        }

        var rootQuery = select?.QueryExpression;
        var activeQuery = FirstQuerySpecification(rootQuery);
        var supportsProjectionEdits = rootQuery is QuerySpecification;
        if (select is not null && activeQuery is null)
        {
            diagnostics.Add(new QueryDocumentDiagnostic(
                "VISUAL_SCOPE_UNRESOLVED", "warning", false,
                "The active SELECT scope could not be projected onto the canvas.",
                "The SQL remains preserved and editable in SQL mode.",
                SpanHelper.From(source, select)
            ));
        }
        if (select is not null && rootQuery is BinaryQueryExpression)
        {
            diagnostics.Add(new QueryDocumentDiagnostic(
                "SET_OPERATION_SOURCE_LOCKED", "warning", false,
                "Set-operation projections are source-locked until every branch is edited together.",
                "Use SQL mode to change UNION, INTERSECT, or EXCEPT output columns.",
                SpanHelper.From(source, rootQuery)
            ));
        }

        var collector = new QueryCanvasCollector(source, select);
        if (activeQuery is not null) collector.Collect(activeQuery);
        diagnostics.AddRange(collector.Diagnostics);

        var nolockPolicy = new NolockPolicyVisitor(select);
        select?.Accept(nolockPolicy);

        if (string.Equals(consistencyMode, "client_nolock", StringComparison.OrdinalIgnoreCase))
        {
            foreach (var sourceInfo in nolockPolicy.Sources.Where(item =>
                item.IsJoined && item.IsEligible && !item.HasNolock))
            {
                diagnostics.Add(new QueryDocumentDiagnostic(
                    sourceInfo.HasConflictingHint ? "NOLOCK_HINT_CONFLICT" : "JOIN_NOLOCK_REQUIRED",
                    sourceInfo.HasConflictingHint ? "error" : "warning",
                    true,
                    sourceInfo.HasConflictingHint
                        ? $"{sourceInfo.DisplayName} has a table hint that conflicts with NOLOCK."
                        : $"Joined source {sourceInfo.DisplayName} requires WITH (NOLOCK).",
                    sourceInfo.HasConflictingHint
                        ? "Resolve the isolation hint explicitly in SQL mode."
                        : "Apply the required NOLOCK fix before running this query.",
                    SpanHelper.From(source, sourceInfo.Reference)
                ));
            }
        }
        else if (string.Equals(consistencyMode, "exact", StringComparison.OrdinalIgnoreCase))
        {
            foreach (var sourceInfo in nolockPolicy.Sources.Where(item => item.HasNolock))
            {
                diagnostics.Add(new QueryDocumentDiagnostic(
                    "EXACT_MODE_NOLOCK_PRESENT",
                    "warning",
                    true,
                    $"{sourceInfo.DisplayName} still uses NOLOCK while Exact mode is selected.",
                    "Remove NOLOCK from the SQL or switch back to NOLOCK mode.",
                    SpanHelper.From(source, sourceInfo.Reference)
                ));
            }
        }

        var clauses = new List<QueryDocumentClause>();
        if (activeQuery?.WhereClause is not null)
            clauses.Add(new QueryDocumentClause("where", SafeText(source, activeQuery.WhereClause), SpanHelper.From(source, activeQuery.WhereClause)));
        if (activeQuery?.GroupByClause is not null)
            clauses.Add(new QueryDocumentClause("group_by", SafeText(source, activeQuery.GroupByClause), SpanHelper.From(source, activeQuery.GroupByClause)));
        if (activeQuery?.HavingClause is not null)
            clauses.Add(new QueryDocumentClause("having", SafeText(source, activeQuery.HavingClause), SpanHelper.From(source, activeQuery.HavingClause)));
        if (rootQuery?.OrderByClause is not null)
            clauses.Add(new QueryDocumentClause("order_by", SafeText(source, rootQuery.OrderByClause), SpanHelper.From(source, rootQuery.OrderByClause)));

        var parameters = discoverParameters && script is not null
            ? ParameterDiscovery.Discover(source, script, diagnostics)
            : Array.Empty<QueryParameterReference>();
        var performanceSignals = discoverPerformance && script is not null
            ? PerformanceSignalDiscovery.Discover(source, script, diagnostics)
            : Array.Empty<QueryPerformanceSignal>();
        var document = new QueryDocument(
            Hash(source),
            statements.Count == 1 ? statements[0].GetType().Name : "Batch",
            readOnly,
            true,
            supportsProjectionEdits,
            collector.Nodes,
            collector.Projections,
            collector.Joins,
            clauses,
            parameters,
            performanceSignals
        );
        return new QueryAnalysis(document, script, select, rootQuery, nolockPolicy.Sources, diagnostics);
    }

    private static QuerySpecification? FirstQuerySpecification(QueryExpression? expression) => expression switch
    {
        QuerySpecification query => query,
        BinaryQueryExpression binary => FirstQuerySpecification(binary.FirstQueryExpression),
        QueryParenthesisExpression parenthesis => FirstQuerySpecification(parenthesis.QueryExpression),
        _ => null,
    };

    private static bool IsValidProjectionExpression(string expression, int? serverMajorVersion, out string error)
    {
        var parser = TsqlAnalysisService.CreateParser(serverMajorVersion);
        var source = $"SELECT {expression};";
        using var reader = new StringReader(source);
        var fragment = parser.Parse(reader, out var errors);
        if (errors.Count > 0)
        {
            error = errors[0].Message;
            return false;
        }
        var statements = (fragment as TSqlScript)?.Batches.SelectMany(batch => batch.Statements).ToList();
        var statement = statements is { Count: 1 } ? statements[0] as SelectStatement : null;
        var query = statement?.QueryExpression as QuerySpecification;
        if (statement is null || query is null || query.SelectElements.Count != 1
            || query.FromClause is not null || query.WhereClause is not null
            || query.GroupByClause is not null || query.HavingClause is not null)
        {
            error = "Enter exactly one scalar SELECT-list expression.";
            return false;
        }
        var safety = new QuerySafetyVisitor(source);
        statement.Accept(safety);
        var blocking = safety.Diagnostics.FirstOrDefault(item => item.Blocking);
        error = blocking?.Message ?? string.Empty;
        return blocking is null;
    }

    private static string QuoteIdentifier(string value) => $"[{value.Replace("]", "]]", StringComparison.Ordinal)}]";

    private static string DetectNewLine(string source) => source.Contains("\r\n", StringComparison.Ordinal) ? "\r\n" : "\n";

    internal static string SafeText(string source, TSqlFragment fragment)
    {
        var start = Math.Clamp(fragment.StartOffset, 0, source.Length);
        var length = Math.Clamp(fragment.FragmentLength, 0, source.Length - start);
        return source.Substring(start, length);
    }

    public static string Hash(string source) => Convert.ToHexString(
        SHA256.HashData(Encoding.UTF8.GetBytes(source))
    ).ToLowerInvariant();

    private sealed record QueryAnalysis(
        QueryDocument? Document,
        TSqlScript? Script,
        SelectStatement? Select,
        QueryExpression? RootQuery,
        IReadOnlyList<NolockSourceInfo> NolockSources,
        List<QueryDocumentDiagnostic> Diagnostics
    );

    private sealed record NolockSourceInfo(
        NamedTableReference Reference,
        string DisplayName,
        bool IsJoined,
        bool IsEligible,
        bool HasNolock,
        bool HasConflictingHint
    );

    internal sealed record SourceInfo(
        NamedTableReference Reference,
        string Id,
        string DisplayName,
        string MatchName,
        string? Alias,
        bool IsJoined,
        bool HasNolock,
        bool HasConflictingHint
    );

    private sealed class QuerySafetyVisitor : TSqlFragmentVisitor
    {
        private readonly string _source;
        public List<QueryDocumentDiagnostic> Diagnostics { get; } = new();

        public QuerySafetyVisitor(string source) => _source = source;

        public override void ExplicitVisit(SelectStatement node)
        {
            if (node.Into is not null)
            {
                Diagnostics.Add(new QueryDocumentDiagnostic(
                    "SELECT_INTO_BLOCKED", "error", true,
                    "SELECT INTO creates a table and is not read-only.",
                    "Remove the INTO target and return the rows directly.",
                    SpanHelper.From(_source, node.Into)
                ));
            }
            base.ExplicitVisit(node);
        }

        public override void ExplicitVisit(OpenRowsetTableReference node)
        {
            Diagnostics.Add(ExternalSourceDiagnostic(node));
            base.ExplicitVisit(node);
        }

        public override void ExplicitVisit(OpenQueryTableReference node)
        {
            Diagnostics.Add(ExternalSourceDiagnostic(node));
            base.ExplicitVisit(node);
        }

        public override void ExplicitVisit(NextValueForExpression node)
        {
            Diagnostics.Add(new QueryDocumentDiagnostic(
                "SEQUENCE_MUTATION_BLOCKED", "error", true,
                "NEXT VALUE FOR changes sequence state and is not read-only.",
                "Remove the sequence expression from Query Builder.",
                SpanHelper.From(_source, node)
            ));
            base.ExplicitVisit(node);
        }

        public override void ExplicitVisit(NamedTableReference node)
        {
            if (node.SchemaObject.Identifiers.Count >= 4)
            {
                Diagnostics.Add(new QueryDocumentDiagnostic(
                    "LINKED_SERVER_BLOCKED", "error", true,
                    "Four-part linked-server sources are disabled in Query Builder.",
                    "Use a local view approved by the database administrator.",
                    SpanHelper.From(_source, node)
                ));
            }
            base.ExplicitVisit(node);
        }

        private QueryDocumentDiagnostic ExternalSourceDiagnostic(TSqlFragment node) => new(
            "EXTERNAL_ROWSET_BLOCKED", "error", true,
            "External rowset access is disabled in Query Builder.",
            "Use a catalog table/view exposed through the connected read-only database.",
            SpanHelper.From(_source, node)
        );
    }

    private sealed class NolockPolicyVisitor : TSqlFragmentVisitor
    {
        private readonly HashSet<string> _cteNames;
        public List<NolockSourceInfo> Sources { get; } = new();

        public NolockPolicyVisitor(TSqlFragment? fragment)
        {
            var visitor = new CteNameVisitor();
            fragment?.Accept(visitor);
            _cteNames = visitor.Names;
        }

        private sealed class CteNameVisitor : TSqlFragmentVisitor
        {
            public HashSet<string> Names { get; } = new(StringComparer.OrdinalIgnoreCase);

            public override void ExplicitVisit(CommonTableExpression node)
            {
                Names.Add(node.ExpressionName.Value);
                base.ExplicitVisit(node);
            }
        }

        public override void ExplicitVisit(QuerySpecification node)
        {
            if (node.FromClause is not null)
            {
                for (var index = 0; index < node.FromClause.TableReferences.Count; index++)
                    Collect(node.FromClause.TableReferences[index], index > 0);
            }
            base.ExplicitVisit(node);
        }

        private void Collect(TableReference reference, bool joined)
        {
            switch (reference)
            {
                case NamedTableReference named:
                {
                    var identifiers = named.SchemaObject.Identifiers.Select(item => item.Value).ToList();
                    var table = identifiers.LastOrDefault() ?? QueryDocumentService.SafeText(string.Empty, named);
                    Sources.Add(new NolockSourceInfo(
                        named,
                        string.Join(".", identifiers),
                        joined,
                        !_cteNames.Contains(table) && !table.StartsWith('#'),
                        named.TableHints.Any(hint => hint.HintKind is TableHintKind.NoLock or TableHintKind.ReadUncommitted),
                        named.TableHints.Any(hint => ConflictingNolockHints.Contains(hint.HintKind))
                    ));
                    break;
                }
                case QualifiedJoin qualified:
                    Collect(qualified.FirstTableReference, joined);
                    Collect(qualified.SecondTableReference, true);
                    break;
                case UnqualifiedJoin unqualified:
                    Collect(unqualified.FirstTableReference, joined);
                    Collect(unqualified.SecondTableReference, true);
                    break;
                case JoinParenthesisTableReference parenthesis:
                    Collect(parenthesis.Join, joined);
                    break;
            }
        }
    }

    private sealed class QueryCanvasCollector
    {
        private readonly string _source;
        private readonly HashSet<string> _cteNames;
        private readonly Dictionary<string, SourceInfo> _sourcesByMatch = new(StringComparer.OrdinalIgnoreCase);
        private int _nodeCounter;
        private int _joinCounter;

        public List<QueryDocumentNode> Nodes { get; } = new();
        public List<QueryDocumentProjection> Projections { get; } = new();
        public List<QueryDocumentJoin> Joins { get; } = new();
        public List<SourceInfo> Sources { get; } = new();
        public List<QueryDocumentDiagnostic> Diagnostics { get; } = new();

        public QueryCanvasCollector(string source, SelectStatement? select)
        {
            _source = source;
            _cteNames = select?.WithCtesAndXmlNamespaces?.CommonTableExpressions
                .Select(cte => cte.ExpressionName.Value)
                .ToHashSet(StringComparer.OrdinalIgnoreCase)
                ?? new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        }

        public void Collect(QuerySpecification query)
        {
            if (query.FromClause is not null)
            {
                for (var index = 0; index < query.FromClause.TableReferences.Count; index++)
                {
                    var relation = CollectTable(query.FromClause.TableReferences[index], index > 0);
                    if (index > 0 && relation is not null && Nodes.Count > 1)
                    {
                        var previous = Nodes[^2];
                        Joins.Add(new QueryDocumentJoin(
                            $"join-{++_joinCounter}", "CROSS", previous.Id, relation.Id,
                            string.Empty, null, null, Array.Empty<QueryJoinPredicate>(), relation.HasNolock,
                            SpanHelper.From(_source, query.FromClause.TableReferences[index])
                        ));
                    }
                }
            }

            for (var index = 0; index < query.SelectElements.Count; index++)
            {
                var element = query.SelectElements[index];
                if (element is SelectStarExpression star)
                {
                    var qualifier = star.Qualifier is null
                        ? null
                        : string.Join(".", star.Qualifier.Identifiers.Select(identifier => identifier.Value));
                    var sourceInfo = ResolveSource(qualifier);
                    Projections.Add(new QueryDocumentProjection(
                        ProjectionId(element, index + 1), index + 1, SafeText(_source, star),
                        qualifier is null ? "*" : $"{qualifier}.*", null, true,
                        sourceInfo?.Id, "*", SpanHelper.From(_source, star)
                    ));
                    continue;
                }
                if (element is not SelectScalarExpression scalar) continue;
                var columns = new ColumnReferenceVisitor(_source);
                scalar.Expression.Accept(columns);
                var direct = columns.Columns.Count == 1 ? columns.Columns[0] : null;
                var source = ResolveSource(direct?.Qualifier);
                var alias = scalar.ColumnName?.Value;
                var outputName = alias
                    ?? (scalar.Expression as ColumnReferenceExpression)?.MultiPartIdentifier?.Identifiers.LastOrDefault()?.Value
                    ?? $"Column {index + 1}";
                Projections.Add(new QueryDocumentProjection(
                    ProjectionId(element, index + 1), index + 1,
                    SafeText(_source, scalar.Expression), outputName, alias, false,
                    source?.Id, direct?.Column, SpanHelper.From(_source, scalar)
                ));
            }
        }

        private SourceInfo? CollectTable(TableReference reference, bool joined)
        {
            switch (reference)
            {
                case NamedTableReference named:
                    return AddNamedSource(named, joined);
                case QualifiedJoin qualified:
                {
                    var left = CollectTable(qualified.FirstTableReference, joined);
                    var right = CollectTable(qualified.SecondTableReference, true);
                    if (left is not null && right is not null)
                    {
                        var columns = new ColumnReferenceVisitor(_source);
                        qualified.SearchCondition.Accept(columns);
                        var sourceColumn = columns.Columns.FirstOrDefault(item => Matches(left, item.Qualifier))?.Column;
                        var targetColumn = columns.Columns.FirstOrDefault(item => Matches(right, item.Qualifier))?.Column;
                        var predicates = EqualityPredicates(qualified.SearchCondition, left, right);
                        Joins.Add(new QueryDocumentJoin(
                            $"join-{++_joinCounter}", JoinType(qualified), left.Id, right.Id,
                            SafeText(_source, qualified.SearchCondition), sourceColumn, targetColumn,
                            predicates, right.HasNolock, SpanHelper.From(_source, qualified)
                        ));
                    }
                    return right ?? left;
                }
                case UnqualifiedJoin unqualified:
                {
                    var left = CollectTable(unqualified.FirstTableReference, joined);
                    var right = CollectTable(unqualified.SecondTableReference, true);
                    if (left is not null && right is not null)
                    {
                        Joins.Add(new QueryDocumentJoin(
                            $"join-{++_joinCounter}", UnqualifiedJoinType(unqualified), left.Id, right.Id,
                            string.Empty, null, null, Array.Empty<QueryJoinPredicate>(), right.HasNolock,
                            SpanHelper.From(_source, unqualified)
                        ));
                    }
                    return right ?? left;
                }
                case JoinParenthesisTableReference parenthesis:
                    return CollectTable(parenthesis.Join, joined);
                default:
                    Diagnostics.Add(new QueryDocumentDiagnostic(
                        "SOURCE_LOCKED", "warning", false,
                        $"{reference.GetType().Name} is preserved but not editable as a table card.",
                        "Use SQL mode to edit this source.",
                        SpanHelper.From(_source, reference)
                    ));
                    return null;
            }
        }

        private SourceInfo AddNamedSource(NamedTableReference named, bool joined)
        {
            var identifiers = named.SchemaObject.Identifiers.Select(identifier => identifier.Value).ToList();
            var table = identifiers.LastOrDefault() ?? SafeText(_source, named.SchemaObject);
            var schema = identifiers.Count >= 2 ? identifiers[^2] : "dbo";
            var alias = named.Alias?.Value;
            var matchName = alias ?? table;
            var id = $"n{++_nodeCounter}_{SanitizeId(matchName)}";
            var hints = named.TableHints.Select(hint => hint.HintKind.ToString()).ToList();
            var hasNolock = named.TableHints.Any(hint =>
                hint.HintKind is TableHintKind.NoLock or TableHintKind.ReadUncommitted
            );
            var conflicts = named.TableHints.Any(hint => ConflictingNolockHints.Contains(hint.HintKind));
            var info = new SourceInfo(
                named, id, string.Join(".", identifiers), matchName, alias,
                joined, hasNolock, conflicts
            );
            Sources.Add(info);
            _sourcesByMatch[matchName] = info;
            _sourcesByMatch[table] = info;
            Nodes.Add(new QueryDocumentNode(
                id,
                _cteNames.Contains(table) ? "cte" : table.StartsWith('#') ? "temp_table" : "table",
                schema,
                table,
                alias,
                joined,
                !_cteNames.Contains(table) && !table.StartsWith('#'),
                hasNolock,
                hints,
                SpanHelper.From(_source, named),
                identifiers.Count >= 3 ? identifiers[^3] : null
            ));
            return info;
        }

        private SourceInfo? ResolveSource(string? qualifier)
        {
            if (!string.IsNullOrWhiteSpace(qualifier) && _sourcesByMatch.TryGetValue(qualifier, out var source))
                return source;
            return Sources.Count == 1 ? Sources[0] : null;
        }

        private static bool Matches(SourceInfo source, string? qualifier) =>
            !string.IsNullOrWhiteSpace(qualifier)
            && (string.Equals(source.MatchName, qualifier, StringComparison.OrdinalIgnoreCase)
                || string.Equals(source.DisplayName, qualifier, StringComparison.OrdinalIgnoreCase));

        private static IReadOnlyList<QueryJoinPredicate> EqualityPredicates(
            BooleanExpression expression,
            SourceInfo source,
            SourceInfo target
        )
        {
            var predicates = new List<QueryJoinPredicate>();
            Collect(expression);
            return predicates;

            void Collect(BooleanExpression current)
            {
                if (current is BooleanParenthesisExpression parenthesis)
                {
                    Collect(parenthesis.Expression);
                    return;
                }
                if (current is BooleanBinaryExpression binary &&
                    binary.BinaryExpressionType == BooleanBinaryExpressionType.And)
                {
                    Collect(binary.FirstExpression);
                    Collect(binary.SecondExpression);
                    return;
                }
                if (current is not BooleanComparisonExpression comparison ||
                    comparison.ComparisonType != BooleanComparisonType.Equals ||
                    comparison.FirstExpression is not ColumnReferenceExpression first ||
                    comparison.SecondExpression is not ColumnReferenceExpression second)
                    return;

                var firstToken = ColumnToken(first);
                var secondToken = ColumnToken(second);
                if (firstToken is null || secondToken is null) return;
                if (Matches(source, firstToken.Value.Qualifier) && Matches(target, secondToken.Value.Qualifier))
                    predicates.Add(new QueryJoinPredicate(firstToken.Value.Column, secondToken.Value.Column));
                else if (Matches(source, secondToken.Value.Qualifier) && Matches(target, firstToken.Value.Qualifier))
                    predicates.Add(new QueryJoinPredicate(secondToken.Value.Column, firstToken.Value.Column));
            }

            static (string? Qualifier, string Column)? ColumnToken(ColumnReferenceExpression column)
            {
                var identifiers = column.MultiPartIdentifier?.Identifiers
                    .Select(identifier => identifier.Value)
                    .ToList();
                if (identifiers is null || identifiers.Count == 0) return null;
                return (
                    identifiers.Count > 1 ? string.Join(".", identifiers.Take(identifiers.Count - 1)) : null,
                    identifiers[^1]
                );
            }
        }

        private static string ProjectionId(TSqlFragment element, int ordinal) =>
            $"projection-{ordinal}-{element.StartOffset}";

        private static string SanitizeId(string value)
        {
            var chars = value.Select(character => char.IsLetterOrDigit(character) ? character : '_').ToArray();
            return new string(chars);
        }

        private static string JoinType(QualifiedJoin join) => join.QualifiedJoinType switch
        {
            QualifiedJoinType.LeftOuter => "LEFT",
            QualifiedJoinType.RightOuter => "RIGHT",
            QualifiedJoinType.FullOuter => "FULL",
            _ => "INNER",
        };

        private static string UnqualifiedJoinType(UnqualifiedJoin join) =>
            join.UnqualifiedJoinType switch
            {
                Microsoft.SqlServer.TransactSql.ScriptDom.UnqualifiedJoinType.CrossApply => "CROSS_APPLY",
                Microsoft.SqlServer.TransactSql.ScriptDom.UnqualifiedJoinType.OuterApply => "OUTER_APPLY",
                _ => "CROSS",
            };
    }
}
