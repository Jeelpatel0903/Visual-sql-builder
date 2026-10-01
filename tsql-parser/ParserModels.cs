public sealed record ParseRequest(
    string Source,
    string ObjectKind = "procedure",
    string ObjectName = "object",
    int? ServerMajorVersion = null
);

public sealed record ParsedSpan(
    int StartLine,
    int StartColumn,
    int EndLine,
    int EndColumn,
    int StartOffset,
    int Length
);

public sealed record ParsedDiagnostic(
    string Code,
    string Severity,
    string Scope,
    string Message,
    string Remediation,
    ParsedSpan? Span = null
);

public sealed record ParsedColumnToken(
    string Raw,
    string? Qualifier,
    string Column
);

public sealed record ParsedProjection(
    int Ordinal,
    string OutputName,
    string Expression,
    bool IsWildcard,
    string? WildcardQualifier,
    IReadOnlyList<ParsedColumnToken> SourceColumns,
    ParsedSpan Span
);

public sealed record ParsedTableRef(
    string Id,
    string RawName,
    string Alias,
    string Kind,
    string? SourceScopeId,
    ParsedSpan Span
);

public sealed record ParsedJoin(
    string Id,
    string ScopeId,
    string JoinType,
    string LeftSource,
    string RightSource,
    string? RightAlias,
    string Condition,
    IReadOnlyList<ParsedColumnToken> PredicateColumns,
    ParsedSpan Span
);

public sealed record ParsedScope(
    string Id,
    string Kind,
    string? Name,
    IReadOnlyList<ParsedProjection> Projections,
    IReadOnlyList<ParsedTableRef> TableRefs,
    IReadOnlyList<ParsedJoin> Joins,
    IReadOnlyList<string> Filters,
    IReadOnlyList<string> GroupBy,
    IReadOnlyList<string> Having,
    IReadOnlyList<string> OrderBy,
    ParsedSpan Span
);

public sealed record ParsedIntermediateColumn(
    int Ordinal,
    string Name,
    string? DataType,
    string Expression = "",
    IReadOnlyList<ParsedColumnToken>? SourceColumns = null
);

public sealed record ParsedIntermediateTable(
    string Name,
    string Kind,
    IReadOnlyList<ParsedIntermediateColumn> Columns,
    ParsedSpan Span
);

public sealed record ParsedNestedCall(
    string Name,
    string Path,
    ParsedSpan Span
);

public sealed record ParsedResultSet(
    string Id,
    int Ordinal,
    string Title,
    string Path,
    string Statement,
    string RootScopeId,
    IReadOnlyList<ParsedScope> Scopes,
    ParsedSpan Span
);

public sealed record ParseResponse(
    string AnalyzerVersion,
    bool Success,
    IReadOnlyList<ParsedResultSet> ResultSets,
    IReadOnlyList<ParsedIntermediateTable> IntermediateTables,
    IReadOnlyList<ParsedNestedCall> NestedCalls,
    IReadOnlyList<ParsedDiagnostic> Diagnostics,
    IReadOnlyList<ParsedScope>? AnalysisScopes = null
);

public sealed record ProfilerAnalyzeRequest(
    string Source,
    string ObjectName = "procedure",
    string? TemporaryName = null,
    int? ServerMajorVersion = null
);

public sealed record ProfilerParameterDefinition(
    string Name,
    string DataType,
    bool HasDefault,
    string? Default,
    bool IsOutput,
    bool IsReadonly,
    bool Required
);

public sealed record ProfilerStatementDefinition(
    string Id,
    string? ParentId,
    string Kind,
    string Label,
    string Text,
    ParsedSpan Span,
    bool Destructive,
    bool TransactionControl,
    bool ExternalEffect,
    bool Dynamic,
    IReadOnlyList<string> References
);

public sealed record ProfilerOffsetMapEntry(
    int OriginalStart,
    int OriginalLength,
    int RewrittenStart,
    int RewrittenLength
);

public sealed record ProfilerAnalysisResponse(
    string AnalyzerVersion,
    bool Success,
    string ObjectName,
    string DefinitionHash,
    bool Destructive,
    bool RollbackAvailable,
    string? RewrittenSource,
    IReadOnlyList<ProfilerOffsetMapEntry> OffsetMap,
    IReadOnlyList<ProfilerParameterDefinition> Parameters,
    IReadOnlyList<ProfilerStatementDefinition> Statements,
    IReadOnlyList<ParsedDiagnostic> Diagnostics
);
