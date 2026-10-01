public sealed record VisualCapability(
    string View,
    string Edit,
    IReadOnlyList<string> Operations,
    string ReasonCode,
    string Message,
    string EvidenceStatus
);

public sealed record QueryExpressionNodeV3(
    string Id,
    string? ParentId,
    string Kind,
    string Label,
    string ScopeId,
    bool Recursive,
    bool CorrelationResolved,
    ParsedSpan Span,
    VisualCapability Capability
);

public sealed record QueryDocumentV3(
    string SourceHash,
    int DocumentVersion,
    string? RootId,
    bool ReadOnly,
    bool Lossless,
    IReadOnlyList<QueryExpressionNodeV3> Nodes,
    QueryDocument? V2Fallback
);

public sealed record QueryDocumentV3Response(
    string AnalyzerVersion,
    bool Success,
    string SourceHash,
    QueryDocumentV3? Document,
    IReadOnlyList<QueryDocumentDiagnostic> Diagnostics
);

public sealed record QueryV3ParseRequest(
    string Source,
    int? ServerMajorVersion = null,
    string ConsistencyMode = "client_nolock"
);

public sealed record QueryV3EditRequest(
    string Source,
    string BaseSourceHash,
    int ExpectedDocumentVersion,
    string ExpectedAnalyzerVersion,
    string NodeId,
    QueryEditOperation Operation,
    int? ServerMajorVersion = null,
    string ConsistencyMode = "client_nolock"
);

public sealed record QueryV3EditResponse(
    string AnalyzerVersion,
    bool Success,
    string Source,
    string SourceHash,
    QueryDocumentV3? Document,
    IReadOnlyList<QueryDocumentDiagnostic> Diagnostics,
    IReadOnlyList<QueryChangedRange> ChangedRanges,
    bool IntendedAstDeltaProven,
    string EquivalenceStatus
);
