public sealed record QueryParseRequest(
    string Source,
    int? ServerMajorVersion = null,
    string ConsistencyMode = "client_nolock",
    bool DiscoverParameters = false,
    bool DiscoverPerformance = false
);

public sealed record QueryEditOperation(
    string Type,
    string? Expression = null,
    string? Alias = null,
    string? ProjectionId = null,
    IReadOnlyList<string>? Expressions = null,
    IReadOnlyList<string>? ProjectionIds = null
);

public sealed record QueryEditRequest(
    string Source,
    string BaseSourceHash,
    QueryEditOperation Operation,
    int? ServerMajorVersion = null,
    string ConsistencyMode = "client_nolock"
);

public sealed record QueryDocumentDiagnostic(
    string Code,
    string Severity,
    bool Blocking,
    string Message,
    string Remediation,
    ParsedSpan? Span = null
);

public sealed record QueryDocumentNode(
    string Id,
    string Type,
    string Schema,
    string Table,
    string? Alias,
    bool IsJoined,
    bool NolockEligible,
    bool HasNolock,
    IReadOnlyList<string> TableHints,
    ParsedSpan Span,
    string? Database = null
);

public sealed record QueryDocumentProjection(
    string Id,
    int Ordinal,
    string Expression,
    string OutputName,
    string? Alias,
    bool IsWildcard,
    string? SourceNodeId,
    string? SourceColumn,
    ParsedSpan Span
);

public sealed record QueryDocumentJoin(
    string Id,
    string JoinType,
    string SourceNode,
    string TargetNode,
    string Condition,
    string? SourceColumn,
    string? TargetColumn,
    IReadOnlyList<QueryJoinPredicate> Predicates,
    bool TargetHasNolock,
    ParsedSpan Span
);

public sealed record QueryJoinPredicate(
    string SourceColumn,
    string TargetColumn,
    string Operator = "="
);

public sealed record QueryDocumentClause(
    string Kind,
    string Text,
    ParsedSpan Span
);

public sealed record QueryParameterOccurrence(
    int Ordinal,
    ParsedSpan Span,
    string Context,
    bool AllowedContext
);

public sealed record QueryParameterReference(
    string Name,
    string CanonicalName,
    IReadOnlyList<QueryParameterOccurrence> Occurrences,
    IReadOnlyList<string> Contexts,
    bool External,
    bool AllowedContext
);

public sealed record QueryPerformanceSignal(
    string Code,
    string Severity,
    string Explanation,
    string Recommendation,
    ParsedSpan Span,
    IReadOnlyList<string> Limitations
);

public sealed record QueryDocument(
    string SourceHash,
    string StatementType,
    bool ReadOnly,
    bool Lossless,
    bool SupportsVisualProjectionEdits,
    IReadOnlyList<QueryDocumentNode> Nodes,
    IReadOnlyList<QueryDocumentProjection> Projections,
    IReadOnlyList<QueryDocumentJoin> Joins,
    IReadOnlyList<QueryDocumentClause> Clauses,
    IReadOnlyList<QueryParameterReference> Parameters,
    IReadOnlyList<QueryPerformanceSignal> PerformanceSignals
);

public sealed record QueryDocumentResponse(
    string AnalyzerVersion,
    bool Success,
    string SourceHash,
    QueryDocument? Document,
    IReadOnlyList<QueryDocumentDiagnostic> Diagnostics
);

public sealed record QueryChangedRange(
    int StartOffset,
    int OldLength,
    int NewLength
);

public sealed record QueryEditResponse(
    string AnalyzerVersion,
    bool Success,
    string Source,
    string SourceHash,
    QueryDocument? Document,
    IReadOnlyList<QueryDocumentDiagnostic> Diagnostics,
    IReadOnlyList<QueryChangedRange> ChangedRanges
);

public sealed record QueryFormatRequest(
    string Source,
    int? ServerMajorVersion = null,
    string ConsistencyMode = "client_nolock",
    int? SelectionStart = null,
    int? SelectionLength = null,
    string KeywordCase = "preserve",
    int IndentSize = 4,
    bool NewLineBeforeClauses = true,
    bool NewLineAfterSelectComma = true
);

public sealed record QueryFormatResponse(
    string AnalyzerVersion,
    bool Success,
    string Source,
    string SourceHash,
    QueryDocument? Document,
    IReadOnlyList<QueryDocumentDiagnostic> Diagnostics,
    IReadOnlyList<QueryChangedRange> ChangedRanges,
    bool TokenEquivalent,
    string EquivalenceStatus
);

public sealed record QueryParameterBindingDefinition(
    string Name,
    string Kind = "scalar",
    int ListLength = 1
);

public sealed record QueryParameterBindRequest(
    string Source,
    IReadOnlyList<QueryParameterBindingDefinition> Definitions,
    int? ServerMajorVersion = null,
    string ConsistencyMode = "client_nolock"
);

public sealed record QueryParameterOrderedBinding(
    int Position,
    string CanonicalName,
    int? ListIndex
);

public sealed record QueryParameterBindResponse(
    string AnalyzerVersion,
    bool Success,
    string SourceHash,
    string ExecutableSource,
    IReadOnlyList<QueryParameterOrderedBinding> OrderedBindings,
    IReadOnlyList<QueryChangedRange> ChangedRanges,
    IReadOnlyList<QueryDocumentDiagnostic> Diagnostics,
    bool SemanticEquivalence,
    string EquivalenceStatus
);

public sealed record QuerySemanticDiffRequest(
    string LeftSource,
    string RightSource,
    int? ServerMajorVersion = null,
    string LeftConsistencyMode = "exact",
    string RightConsistencyMode = "exact"
);

public sealed record QuerySemanticChange(
    string Kind,
    string Category,
    string? Before,
    string? After,
    string EvidenceStatus
);

public sealed record QuerySemanticDiffResponse(
    string AnalyzerVersion,
    bool Success,
    IReadOnlyList<QuerySemanticChange> SemanticChanges,
    int SupportedNodes,
    int UnresolvedNodes,
    string Summary,
    string EquivalenceStatus,
    IReadOnlyList<QueryDocumentDiagnostic> Diagnostics
);
