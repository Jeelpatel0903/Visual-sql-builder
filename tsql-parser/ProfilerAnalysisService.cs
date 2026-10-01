using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using Microsoft.SqlServer.TransactSql.ScriptDom;

public sealed class ProfilerAnalysisService
{
    public const string AnalyzerVersion = "sp-profiler-scriptdom-1";

    public ProfilerAnalysisResponse Analyze(ProfilerAnalyzeRequest request)
    {
        var source = request.Source ?? string.Empty;
        using var reader = new StringReader(source);
        var parser = TsqlAnalysisService.CreateParser(request.ServerMajorVersion);
        var fragment = parser.Parse(reader, out var errors);
        var diagnostics = errors.Select(error => new ParsedDiagnostic(
            "TSQL_SYNTAX",
            "error",
            "source",
            error.Message,
            "Correct the SQL syntax before profiling.",
            new ParsedSpan(
                Math.Max(1, error.Line),
                Math.Max(1, error.Column),
                Math.Max(1, error.Line),
                Math.Max(1, error.Column),
                Math.Max(0, error.Offset),
                0
            )
        )).ToList();

        var script = fragment as TSqlScript;
        var definitions = script?.Batches
            .SelectMany(batch => batch.Statements)
            .Where(statement => statement is CreateProcedureStatement
                or AlterProcedureStatement
                or CreateOrAlterProcedureStatement)
            .ToList() ?? new List<TSqlStatement>();

        if (definitions.Count != 1)
        {
            diagnostics.Add(new ParsedDiagnostic(
                "PROFILER_REQUIRES_ONE_PROCEDURE",
                "error",
                "source",
                "Profiler source must contain exactly one CREATE, ALTER, or CREATE OR ALTER PROCEDURE definition.",
                "Remove unrelated batches and keep one stored procedure definition."
            ));
        }

        if (errors.Count > 0 || definitions.Count != 1)
        {
            return new ProfilerAnalysisResponse(
                AnalyzerVersion,
                false,
                request.ObjectName,
                Hash(source),
                false,
                false,
                null,
                Array.Empty<ProfilerOffsetMapEntry>(),
                Array.Empty<ProfilerParameterDefinition>(),
                Array.Empty<ProfilerStatementDefinition>(),
                diagnostics
            );
        }

        var definition = definitions[0];
        var body = Body(definition);
        if (body is null)
        {
            diagnostics.Add(new ParsedDiagnostic(
                "UNSUPPORTED_PROCEDURE_KIND",
                "error",
                "source",
                "Only Transact-SQL stored procedure definitions can be profiled.",
                "Use a Transact-SQL procedure without an EXTERNAL NAME body.",
                Span(source, definition)
            ));
            return new ProfilerAnalysisResponse(
                AnalyzerVersion, false, request.ObjectName, Hash(source), false,
                false, null, Array.Empty<ProfilerOffsetMapEntry>(),
                Array.Empty<ProfilerParameterDefinition>(),
                Array.Empty<ProfilerStatementDefinition>(), diagnostics
            );
        }

        var namedBody = body as ProcedureStatementBody;
        var objectName = Name(namedBody?.ProcedureReference?.Name) ?? request.ObjectName;
        var parameters = body.Parameters.Select(parameter => new ProfilerParameterDefinition(
            parameter.VariableName?.Value ?? "@parameter",
            Text(source, parameter.DataType),
            parameter.Value is not null,
            parameter.Value is null ? null : Text(source, parameter.Value),
            parameter.Modifier == ParameterModifier.Output,
            parameter.Modifier == ParameterModifier.ReadOnly,
            parameter.Value is null
        )).ToList();

        var collector = new ProfilerStatementCollector(source);
        body.StatementList?.Accept(collector);
        var statements = collector.Build();

        var headerText = Text(source, definition);
        var unsupported = new[]
        {
            (Pattern: @"\bWITH\s+ENCRYPTION\b", Code: "ENCRYPTED_DRAFT", Message: "WITH ENCRYPTION draft procedures cannot be mapped safely."),
            (Pattern: @"\bNATIVE_COMPILATION\b", Code: "NATIVE_DRAFT", Message: "Natively compiled draft procedures cannot run as temporary procedures."),
            (Pattern: @"\bEXECUTE\s+AS\b", Code: "EXECUTE_AS_DRAFT", Message: "EXECUTE AS changes the draft security context and is not supported."),
            (Pattern: @"\bEXTERNAL\s+NAME\b", Code: "CLR_DRAFT", Message: "CLR procedure definitions cannot run as temporary procedures.")
        };
        foreach (var item in unsupported)
        {
            if (!Regex.IsMatch(headerText, item.Pattern, RegexOptions.IgnoreCase | RegexOptions.CultureInvariant))
                continue;
            diagnostics.Add(new ParsedDiagnostic(
                item.Code,
                "error",
                "source",
                item.Message,
                "Profile the deployed procedure or remove the unsupported module option.",
                Span(source, definition)
            ));
        }

        if (collector.HasDynamicSql)
        {
            diagnostics.Add(new ParsedDiagnostic(
                "DYNAMIC_SQL_RUNTIME",
                "warning",
                "source",
                "Dynamic SQL can hide referenced objects and non-transactional effects until runtime.",
                "Review the generated SQL and use commit mode only in an approved environment."
            ));
        }
        if (collector.HasExternalEffect)
        {
            diagnostics.Add(new ParsedDiagnostic(
                "NON_TRANSACTIONAL_EFFECT",
                "warning",
                "source",
                "The procedure may invoke an operation that an enclosing rollback cannot undo.",
                "Use a non-production environment or an explicitly approved committed run."
            ));
        }
        if (collector.HasTransactionControl)
        {
            diagnostics.Add(new ParsedDiagnostic(
                "TRANSACTION_CONTROL",
                "warning",
                "source",
                "The procedure controls transactions and can invalidate an enclosing rollback.",
                "Use commit mode with explicit approval or remove transaction control from the test copy."
            ));
        }

        string? rewritten = null;
        IReadOnlyList<ProfilerOffsetMapEntry> offsetMap =
            Array.Empty<ProfilerOffsetMapEntry>();
        if (!string.IsNullOrWhiteSpace(request.TemporaryName)
            && Regex.IsMatch(request.TemporaryName, @"^#[A-Za-z0-9_]{1,110}$"))
        {
            var nameFragment = namedBody?.ProcedureReference?.Name;
            if (nameFragment is not null)
            {
                var selfCalls = new ProfilerSelfCallCollector(objectName);
                body.StatementList?.Accept(selfCalls);
                var rewrite = ReplaceFragments(
                    source,
                    new[] { nameFragment }.Concat(selfCalls.Names),
                    request.TemporaryName
                );
                rewritten = rewrite.Source;
                offsetMap = rewrite.OffsetMap;
                var shortName = objectName.Split('.').LastOrDefault() ?? objectName;
                if (collector.HasDynamicSql
                    && Regex.IsMatch(
                        source,
                        $@"['""][^'""]*\b{Regex.Escape(shortName)}\b[^'""]*['""]",
                        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant))
                {
                    diagnostics.Add(new ParsedDiagnostic(
                        "DYNAMIC_SELF_REFERENCE_DRAFT",
                        "error",
                        "source",
                        "A dynamic self-reference cannot be rewritten to the connection-local temporary procedure safely.",
                        "Deploy the draft in an approved non-production database and profile the catalog object."
                    ));
                }
            }
        }

        var success = diagnostics.All(item => !string.Equals(item.Severity, "error", StringComparison.OrdinalIgnoreCase));
        var rollbackAvailable = success && !collector.HasTransactionControl && !collector.HasExternalEffect && !collector.HasDynamicSql;
        return new ProfilerAnalysisResponse(
            AnalyzerVersion,
            success,
            objectName,
            Hash(source),
            statements.Any(item => item.Destructive),
            rollbackAvailable,
            rewritten,
            offsetMap,
            parameters,
            statements,
            diagnostics
        );
    }

    private static ProcedureStatementBodyBase? Body(TSqlStatement statement) => statement switch
    {
        CreateProcedureStatement create => create,
        AlterProcedureStatement alter => alter,
        CreateOrAlterProcedureStatement createOrAlter => createOrAlter,
        _ => null
    };

    private static string? Name(SchemaObjectName? name) =>
        name is null ? null : string.Join(".", name.Identifiers.Select(item => item.Value));

    private static (
        string Source,
        IReadOnlyList<ProfilerOffsetMapEntry> OffsetMap
    ) ReplaceFragments(
        string source,
        IEnumerable<TSqlFragment> fragments,
        string replacement)
    {
        var selected = fragments
            .Where(item => item.StartOffset >= 0 && item.FragmentLength > 0)
            .DistinctBy(item => (item.StartOffset, item.FragmentLength))
            .OrderBy(item => item.StartOffset)
            .ToList();
        var rewritten = new StringBuilder(source.Length);
        var offsetMap = new List<ProfilerOffsetMapEntry>();
        var originalCursor = 0;
        foreach (var fragment in selected)
        {
            if (fragment.StartOffset < originalCursor)
                continue;
            var unchangedLength = fragment.StartOffset - originalCursor;
            if (unchangedLength > 0)
            {
                offsetMap.Add(new ProfilerOffsetMapEntry(
                    originalCursor,
                    unchangedLength,
                    rewritten.Length,
                    unchangedLength
                ));
                rewritten.Append(source, originalCursor, unchangedLength);
            }
            offsetMap.Add(new ProfilerOffsetMapEntry(
                fragment.StartOffset,
                fragment.FragmentLength,
                rewritten.Length,
                replacement.Length
            ));
            rewritten.Append(replacement);
            originalCursor = fragment.StartOffset + fragment.FragmentLength;
        }
        if (originalCursor < source.Length)
        {
            var tailLength = source.Length - originalCursor;
            offsetMap.Add(new ProfilerOffsetMapEntry(
                originalCursor,
                tailLength,
                rewritten.Length,
                tailLength
            ));
            rewritten.Append(source, originalCursor, tailLength);
        }
        return (rewritten.ToString(), offsetMap);
    }

    internal static string Text(string source, TSqlFragment? fragment)
    {
        if (fragment is null || fragment.StartOffset < 0 || fragment.FragmentLength <= 0)
            return string.Empty;
        var length = Math.Min(fragment.FragmentLength, source.Length - fragment.StartOffset);
        return length <= 0 ? string.Empty : source.Substring(fragment.StartOffset, length).Trim();
    }

    internal static ParsedSpan Span(string source, TSqlFragment fragment) =>
        SpanHelper.From(source, fragment);

    private static string Hash(string value) =>
        Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(value))).ToLowerInvariant();
}

internal sealed class ProfilerSelfCallCollector : TSqlFragmentVisitor
{
    private readonly string _fullName;
    private readonly string _shortName;
    public List<SchemaObjectName> Names { get; } = new();

    public ProfilerSelfCallCollector(string objectName)
    {
        _fullName = Normalize(objectName);
        _shortName = _fullName.Split('.').LastOrDefault() ?? _fullName;
    }

    public override void ExplicitVisit(ExecutableProcedureReference node)
    {
        var name = node.ProcedureReference?.ProcedureReference?.Name;
        if (name is null) return;
        var value = Normalize(string.Join(".", name.Identifiers.Select(item => item.Value)));
        if (value == _fullName || value == _shortName)
            Names.Add(name);
    }

    private static string Normalize(string value) =>
        value.Replace("[", string.Empty)
            .Replace("]", string.Empty)
            .Trim()
            .ToUpperInvariant();
}

internal sealed class ProfilerStatementCollector : TSqlFragmentVisitor
{
    private readonly string _source;
    private readonly List<RawProfilerStatement> _items = new();
    public bool HasTransactionControl { get; private set; }
    public bool HasExternalEffect { get; private set; }
    public bool HasDynamicSql { get; private set; }

    public ProfilerStatementCollector(string source) => _source = source;

    public IReadOnlyList<ProfilerStatementDefinition> Build()
    {
        var ordered = _items
            .OrderBy(item => item.Fragment.StartOffset)
            .ThenByDescending(item => item.Fragment.FragmentLength)
            .ToList();
        var occurrences = new Dictionary<string, int>(StringComparer.Ordinal);
        var ids = new Dictionary<RawProfilerStatement, string>();
        foreach (var item in ordered)
        {
            var fingerprint = StableFingerprint(item);
            var ordinal = occurrences.GetValueOrDefault(fingerprint) + 1;
            occurrences[fingerprint] = ordinal;
            ids[item] = $"{fingerprint}-{ordinal}";
        }
        return ordered.Select(item =>
        {
            var parent = ordered
                .Where(candidate => !ReferenceEquals(candidate, item)
                    && candidate.Fragment.StartOffset <= item.Fragment.StartOffset
                    && candidate.Fragment.StartOffset + candidate.Fragment.FragmentLength
                       >= item.Fragment.StartOffset + item.Fragment.FragmentLength)
                .OrderBy(candidate => candidate.Fragment.FragmentLength)
                .FirstOrDefault();
            return new ProfilerStatementDefinition(
                ids[item],
                parent is null ? null : ids[parent],
                item.Kind,
                item.Label,
                ProfilerAnalysisService.Text(_source, item.Fragment),
                ProfilerAnalysisService.Span(_source, item.Fragment),
                item.Destructive,
                item.TransactionControl,
                item.ExternalEffect,
                item.Dynamic,
                item.References
            );
        }).ToList();
    }

    private string StableFingerprint(RawProfilerStatement item)
    {
        var normalized = Regex.Replace(
            ProfilerAnalysisService.Text(_source, item.Fragment),
            @"\s+",
            " "
        ).Trim().ToUpperInvariant();
        var raw = $"{item.Kind}\0{normalized}";
        return "stmt-" + Convert.ToHexString(
            SHA256.HashData(Encoding.UTF8.GetBytes(raw))
        ).ToLowerInvariant()[..20];
    }

    private void Add(
        TSqlStatement node,
        string kind,
        string label,
        bool destructive = false,
        bool transaction = false,
        bool external = false,
        bool dynamic = false)
    {
        var references = new ProfilerReferenceCollector();
        node.Accept(references);
        _items.Add(new RawProfilerStatement(
            node, kind, label, destructive, transaction, external, dynamic,
            references.References.OrderBy(value => value).ToList()
        ));
        HasTransactionControl |= transaction;
        HasExternalEffect |= external;
        HasDynamicSql |= dynamic;
    }

    public override void ExplicitVisit(SelectStatement node) { Add(node, "query", "SELECT"); base.ExplicitVisit(node); }
    public override void ExplicitVisit(InsertStatement node) { Add(node, "insert", "INSERT", destructive: true); base.ExplicitVisit(node); }
    public override void ExplicitVisit(UpdateStatement node) { Add(node, "update", "UPDATE", destructive: true); base.ExplicitVisit(node); }
    public override void ExplicitVisit(DeleteStatement node) { Add(node, "delete", "DELETE", destructive: true); base.ExplicitVisit(node); }
    public override void ExplicitVisit(MergeStatement node) { Add(node, "merge", "MERGE", destructive: true); base.ExplicitVisit(node); }
    public override void ExplicitVisit(CreateTableStatement node) { Add(node, "temp_table", "CREATE TABLE", destructive: !ProfilerAnalysisService.Text(_source, node).Contains("#")); base.ExplicitVisit(node); }
    public override void ExplicitVisit(DropTableStatement node) { Add(node, "drop", "DROP TABLE", destructive: true); base.ExplicitVisit(node); }
    public override void ExplicitVisit(IfStatement node) { Add(node, "condition", "IF"); base.ExplicitVisit(node); }
    public override void ExplicitVisit(WhileStatement node) { Add(node, "loop", "WHILE"); base.ExplicitVisit(node); }
    public override void ExplicitVisit(TryCatchStatement node) { Add(node, "try_catch", "TRY / CATCH"); base.ExplicitVisit(node); }
    public override void ExplicitVisit(BeginTransactionStatement node) { Add(node, "transaction", "BEGIN TRANSACTION", destructive: true, transaction: true); base.ExplicitVisit(node); }
    public override void ExplicitVisit(CommitTransactionStatement node) { Add(node, "transaction", "COMMIT", destructive: true, transaction: true); base.ExplicitVisit(node); }
    public override void ExplicitVisit(RollbackTransactionStatement node) { Add(node, "transaction", "ROLLBACK", destructive: true, transaction: true); base.ExplicitVisit(node); }
    public override void ExplicitVisit(SetVariableStatement node) { Add(node, "assignment", "SET"); base.ExplicitVisit(node); }
    public override void ExplicitVisit(DeclareVariableStatement node) { Add(node, "declaration", "DECLARE"); base.ExplicitVisit(node); }
    public override void ExplicitVisit(ReturnStatement node) { Add(node, "return", "RETURN"); base.ExplicitVisit(node); }
    public override void ExplicitVisit(PrintStatement node) { Add(node, "message", "PRINT"); base.ExplicitVisit(node); }
    public override void ExplicitVisit(RaiseErrorStatement node) { Add(node, "error", "RAISERROR"); base.ExplicitVisit(node); }
    public override void ExplicitVisit(ThrowStatement node) { Add(node, "error", "THROW"); base.ExplicitVisit(node); }

    public override void ExplicitVisit(ExecuteStatement node)
    {
        var text = ProfilerAnalysisService.Text(_source, node);
        var dynamic = node.ExecuteSpecification?.ExecutableEntity is ExecutableStringList
            || Regex.IsMatch(text, @"\bsp_executesql\b", RegexOptions.IgnoreCase);
        var external = Regex.IsMatch(
            text,
            @"\b(xp_|sp_OA|sp_send_dbmail|sp_start_job|sp_send_dbmail|OPENROWSET|OPENDATASOURCE|BULK\s+INSERT)\b|(?:\[[^\]]+\]\.){3}",
            RegexOptions.IgnoreCase | RegexOptions.CultureInvariant
        );
        Add(node, dynamic ? "dynamic_sql" : "procedure_call", dynamic ? "Dynamic SQL" : "EXEC", external: external, dynamic: dynamic);
        base.ExplicitVisit(node);
    }

    private sealed record RawProfilerStatement(
        TSqlStatement Fragment,
        string Kind,
        string Label,
        bool Destructive,
        bool TransactionControl,
        bool ExternalEffect,
        bool Dynamic,
        IReadOnlyList<string> References
    );
}

internal sealed class ProfilerReferenceCollector : TSqlFragmentVisitor
{
    public HashSet<string> References { get; } = new(StringComparer.OrdinalIgnoreCase);

    public override void ExplicitVisit(NamedTableReference node)
    {
        var value = string.Join(".", node.SchemaObject.Identifiers.Select(item => item.Value));
        if (!string.IsNullOrWhiteSpace(value)) References.Add(value);
    }

    public override void ExplicitVisit(ExecutableProcedureReference node)
    {
        var name = node.ProcedureReference?.ProcedureReference?.Name;
        if (name is null) return;
        var value = string.Join(".", name.Identifiers.Select(item => item.Value));
        if (!string.IsNullOrWhiteSpace(value)) References.Add(value);
    }
}
