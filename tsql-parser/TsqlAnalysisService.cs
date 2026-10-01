using System.Text.RegularExpressions;
using Microsoft.SqlServer.TransactSql.ScriptDom;

public sealed class TsqlAnalysisService
{
    public const string AnalyzerVersion = "scriptdom-180.37.3-v2";

    public ParseResponse Parse(ParseRequest request)
    {
        var parser = CreateParser(request.ServerMajorVersion);
        using var reader = new StringReader(request.Source);
        var fragment = parser.Parse(reader, out var errors);
        if (errors.Count > 0)
        {
            var diagnostics = errors.Select(error => new ParsedDiagnostic(
                "PARSE_ERROR",
                "error",
                "object",
                error.Message,
                "Fix the reported T-SQL syntax before relying on lineage analysis.",
                new ParsedSpan(error.Line, error.Column, error.Line, error.Column + 1, error.Offset, 1)
            )).ToList();
            return new ParseResponse(
                AnalyzerVersion,
                false,
                Array.Empty<ParsedResultSet>(),
                Array.Empty<ParsedIntermediateTable>(),
                Array.Empty<ParsedNestedCall>(),
                diagnostics
            );
        }

        var collector = new ReturningStatementCollector(request.Source, request.ServerMajorVersion);
        fragment.Accept(collector);
        return new ParseResponse(
            AnalyzerVersion,
            true,
            collector.ResultSets,
            collector.IntermediateTables,
            collector.NestedCalls,
            collector.Diagnostics,
            collector.AnalysisScopes
        );
    }

    internal static TSqlParser CreateParser(int? majorVersion) => majorVersion switch
    {
        <= 10 => new TSql100Parser(true),
        11 => new TSql110Parser(true),
        12 => new TSql120Parser(true),
        13 => new TSql130Parser(true),
        14 => new TSql140Parser(true),
        15 => new TSql150Parser(true),
        16 => new TSql160Parser(true),
        17 or null => new TSql170Parser(true),
        _ => new TSql180Parser(true),
    };
}

internal sealed class ReturningStatementCollector : TSqlFragmentVisitor
{
    private readonly string _source;
    private readonly int? _serverMajorVersion;
    private readonly List<string> _path = new();
    private readonly Dictionary<string, string> _constantStrings = new(StringComparer.OrdinalIgnoreCase);
    private int _resultCounter;

    public List<ParsedResultSet> ResultSets { get; } = new();
    public List<ParsedIntermediateTable> IntermediateTables { get; } = new();
    public List<ParsedNestedCall> NestedCalls { get; } = new();
    public List<ParsedDiagnostic> Diagnostics { get; } = new();
    public List<ParsedScope> AnalysisScopes { get; } = new();

    public ReturningStatementCollector(string source, int? serverMajorVersion)
    {
        _source = source;
        _serverMajorVersion = serverMajorVersion;
    }

    public override void ExplicitVisit(IfStatement node)
    {
        var condition = Normalize(Text(node.Predicate));
        _path.Add($"IF {condition}");
        node.ThenStatement?.Accept(this);
        _path.RemoveAt(_path.Count - 1);

        if (node.ElseStatement is not null)
        {
            _path.Add($"ELSE of {condition}");
            node.ElseStatement.Accept(this);
            _path.RemoveAt(_path.Count - 1);
        }
    }

    public override void ExplicitVisit(WhileStatement node)
    {
        _path.Add($"WHILE {Normalize(Text(node.Predicate))}");
        node.Statement?.Accept(this);
        _path.RemoveAt(_path.Count - 1);
    }

    public override void ExplicitVisit(TryCatchStatement node)
    {
        _path.Add("TRY");
        node.TryStatements?.Accept(this);
        _path.RemoveAt(_path.Count - 1);
        _path.Add("CATCH");
        node.CatchStatements?.Accept(this);
        _path.RemoveAt(_path.Count - 1);
    }

    public override void ExplicitVisit(ExecuteStatement node)
    {
        if (TryGetLiteralSql(node, out var literalSql))
        {
            AddLiteralDynamicResults(node, literalSql);
            return;
        }

        if (node.ExecuteSpecification.ExecutableEntity is ExecutableStringList
            || IsSpExecuteSql(node.ExecuteSpecification.ExecutableEntity))
        {
            Diagnostics.Add(new ParsedDiagnostic(
                "DYNAMIC_SQL",
                "warning",
                "object",
                "Dynamic SQL can change result columns, tables, and joins at runtime.",
                "Keep the SQL text literal for static analysis or treat the affected path as unresolved.",
                Span(node)
            ));
        }
        else if (node.ExecuteSpecification.ExecutableEntity is ExecutableProcedureReference procedure
                 && procedure.ProcedureReference.ProcedureVariable is null)
        {
            var procedureName = string.Join(
                ".",
                procedure.ProcedureReference.ProcedureReference?.Name?.Identifiers
                    .Select(identifier => identifier.Value)
                    ?? Array.Empty<string>()
            );
            if (!string.IsNullOrWhiteSpace(procedureName))
            {
                NestedCalls.Add(new ParsedNestedCall(
                    procedureName,
                    _path.Count == 0 ? "Always" : string.Join(" > ", _path),
                    Span(node)
                ));
            }
            Diagnostics.Add(new ParsedDiagnostic(
                "NESTED_EXEC_NOT_EXPANDED",
                "warning",
                string.IsNullOrWhiteSpace(procedureName) ? "object" : $"exec:{procedureName}",
                string.IsNullOrWhiteSpace(procedureName)
                    ? "A nested procedure call may return additional runtime-dependent result sets."
                    : $"Nested procedure {procedureName} may return additional result sets that are not expanded in this analysis.",
                "Analyze the called procedure separately or remove it from the returning path before claiming complete coverage.",
                Span(node)
            ));
        }
        else
        {
            Diagnostics.Add(new ParsedDiagnostic(
                "DYNAMIC_EXEC_TARGET",
                "warning",
                "object",
                "The EXEC target is variable or otherwise late-bound.",
                "Use a static procedure name or literal SQL text before claiming complete result coverage.",
                Span(node)
            ));
        }
    }

    public override void ExplicitVisit(DeclareVariableStatement node)
    {
        foreach (var declaration in node.Declarations)
        {
            var name = declaration.VariableName.Value;
            var value = _path.Count == 0 ? ConstantString(declaration.Value) : null;
            if (value is null)
            {
                _constantStrings.Remove(name);
            }
            else
            {
                _constantStrings[name] = value;
            }
        }
    }

    public override void ExplicitVisit(SetVariableStatement node)
    {
        var name = node.Variable.Name;
        var value = _path.Count == 0 ? ConstantString(node.Expression) : null;
        if (value is null)
        {
            _constantStrings.Remove(name);
            return;
        }

        if (node.AssignmentKind is AssignmentKind.AddEquals or AssignmentKind.ConcatEquals)
        {
            if (_constantStrings.TryGetValue(name, out var current))
            {
                _constantStrings[name] = current + value;
            }
            else
            {
                _constantStrings.Remove(name);
            }
            return;
        }

        if (node.AssignmentKind == AssignmentKind.Equals)
        {
            _constantStrings[name] = value;
        }
        else
        {
            _constantStrings.Remove(name);
        }
    }

    private static bool IsSpExecuteSql(ExecutableEntity entity)
    {
        if (entity is not ExecutableProcedureReference procedure) return false;
        var identifiers = procedure.ProcedureReference.ProcedureReference?.Name?.Identifiers;
        var name = identifiers?.LastOrDefault()?.Value;
        if (!string.Equals(name, "sp_executesql", StringComparison.OrdinalIgnoreCase)) return false;
        return identifiers is null
            || identifiers.Count < 2
            || string.Equals(identifiers[^2].Value, "sys", StringComparison.OrdinalIgnoreCase);
    }

    private string? ConstantString(ScalarExpression? expression)
    {
        return expression switch
        {
            StringLiteral literal => literal.Value,
            VariableReference variable when _constantStrings.TryGetValue(variable.Name, out var value) => value,
            ParenthesisExpression parenthesis => ConstantString(parenthesis.Expression),
            BinaryExpression binary
                when binary.BinaryExpressionType is BinaryExpressionType.Add
                    or BinaryExpressionType.Concat
                => Combine(ConstantString(binary.FirstExpression), ConstantString(binary.SecondExpression)),
            _ => null,
        };
    }

    private static string? Combine(string? first, string? second) =>
        first is null || second is null ? null : first + second;

    private bool TryGetLiteralSql(ExecuteStatement node, out string sql)
    {
        sql = string.Empty;
        var entity = node.ExecuteSpecification.ExecutableEntity;
        if (entity is ExecutableStringList strings)
        {
            var parts = strings.Strings.Select(ConstantString).ToList();
            if (parts.Count == 0 || parts.Any(part => part is null)) return false;
            sql = string.Concat(parts!);
            return sql.Length > 0;
        }
        if (entity is ExecutableProcedureReference procedure && IsSpExecuteSql(entity))
        {
            var firstParameter = procedure.Parameters.FirstOrDefault()?.ParameterValue;
            var folded = ConstantString(firstParameter);
            if (folded is null) return false;
            sql = folded;
            return sql.Length > 0;
        }
        return false;
    }

    private void AddLiteralDynamicResults(ExecuteStatement node, string sql)
    {
        var parsed = new TsqlAnalysisService().Parse(
            new ParseRequest(sql, "batch", "literal dynamic SQL", _serverMajorVersion)
        );
        if (!parsed.Success)
        {
            Diagnostics.Add(new ParsedDiagnostic(
                "DYNAMIC_SQL_LITERAL_PARSE_ERROR",
                "warning",
                "object",
                "Literal dynamic SQL was found but could not be parsed.",
                "Fix the literal SQL syntax or treat the affected path as unresolved.",
                Span(node)
            ));
            return;
        }

        var executeSpan = Span(node);
        foreach (var intermediate in parsed.IntermediateTables)
        {
            IntermediateTables.Add(intermediate with { Span = executeSpan });
        }
        foreach (var nestedCall in parsed.NestedCalls)
        {
            var outerPath = _path.Count == 0 ? "Always" : string.Join(" > ", _path);
            NestedCalls.Add(nestedCall with
            {
                Path = $"{outerPath} > literal dynamic SQL > {nestedCall.Path}",
                Span = executeSpan,
            });
        }
        foreach (var diagnostic in parsed.Diagnostics)
        {
            Diagnostics.Add(diagnostic with { Span = executeSpan });
        }
        foreach (var inner in parsed.ResultSets)
        {
            _resultCounter += 1;
            var resultId = $"result-{_resultCounter}";
            var scopeMap = inner.Scopes
                .Select((scope, index) => new { scope.Id, NewId = $"{resultId}-dynamic-scope-{index + 1}" })
                .ToDictionary(item => item.Id, item => item.NewId);
            var remappedScopes = inner.Scopes.Select((scope, scopeIndex) =>
            {
                var scopeId = scopeMap[scope.Id];
                var refs = scope.TableRefs.Select((reference, refIndex) => reference with
                {
                    Id = $"{scopeId}-ref-{refIndex + 1}",
                    SourceScopeId = reference.SourceScopeId is not null
                        && scopeMap.TryGetValue(reference.SourceScopeId, out var sourceId)
                            ? sourceId
                            : null,
                    Span = executeSpan,
                }).ToList();
                var joins = scope.Joins.Select((join, joinIndex) => join with
                {
                    Id = $"{scopeId}-join-{joinIndex + 1}",
                    ScopeId = scopeId,
                    Span = executeSpan,
                }).ToList();
                var projections = scope.Projections.Select(projection => projection with
                {
                    Span = executeSpan,
                }).ToList();
                return scope with
                {
                    Id = scopeId,
                    Projections = projections,
                    TableRefs = refs,
                    Joins = joins,
                    Span = executeSpan,
                };
            }).ToList();
            var outerPath = _path.Count == 0 ? "Always" : string.Join(" > ", _path);
            var path = $"{outerPath} > literal dynamic SQL";
            ResultSets.Add(new ParsedResultSet(
                resultId,
                _resultCounter,
                $"Result Set {_resultCounter} — literal dynamic SQL",
                path,
                inner.Statement,
                scopeMap[inner.RootScopeId],
                remappedScopes,
                executeSpan
            ));
        }
        Diagnostics.Add(new ParsedDiagnostic(
            "DYNAMIC_SQL_LITERAL_RESOLVED",
            "info",
            "object",
            $"Literal dynamic SQL was parsed into {parsed.ResultSets.Count} result set(s).",
            "Keep the SQL text constant to preserve static coverage.",
            executeSpan
        ));
    }

    public override void ExplicitVisit(CreateTableStatement node)
    {
        var name = string.Join(".", node.SchemaObjectName.Identifiers.Select(identifier => identifier.Value));
        var columns = node.Definition?.ColumnDefinitions
            .Select((column, index) => new ParsedIntermediateColumn(
                index + 1,
                column.ColumnIdentifier.Value,
                Normalize(Text(column.DataType))
            ))
            .ToList() ?? new List<ParsedIntermediateColumn>();
        IntermediateTables.Add(new ParsedIntermediateTable(name, "temp", columns, Span(node)));
    }

    public override void ExplicitVisit(DeclareTableVariableStatement node)
    {
        var columns = node.Body.Definition?.ColumnDefinitions
            .Select((column, index) => new ParsedIntermediateColumn(
                index + 1,
                column.ColumnIdentifier.Value,
                Normalize(Text(column.DataType))
            ))
            .ToList() ?? new List<ParsedIntermediateColumn>();
        IntermediateTables.Add(new ParsedIntermediateTable(
            node.Body.VariableName.Value,
            "table_var",
            columns,
            Span(node)
        ));
    }

    public override void ExplicitVisit(InsertStatement node)
    {
        if (node.InsertSpecification.InsertSource is SelectInsertSource selectSource)
        {
            var insertTarget = node.InsertSpecification.Target is NamedTableReference namedTarget
                ? string.Join(".", namedTarget.SchemaObject.Identifiers.Select(identifier => identifier.Value))
                : null;
            AddStatementScopes(selectSource.Select, "insert", Span(node), insertTarget);
            CaptureInsertLineage(node.InsertSpecification, selectSource);
        }
        AddOutputResult(
            node,
            node.InsertSpecification.OutputClause,
            node.InsertSpecification.Target,
            null,
            null,
            "INSERT"
        );
    }

    private void CaptureInsertLineage(InsertSpecification insert, SelectInsertSource source)
    {
        if (insert.Target is not NamedTableReference target) return;
        var targetName = string.Join(".", target.SchemaObject.Identifiers.Select(identifier => identifier.Value));
        var tableIndex = IntermediateTables.FindLastIndex(table =>
            string.Equals(table.Name, targetName, StringComparison.OrdinalIgnoreCase));
        var query = FirstQuerySpecification(source.Select);
        if (tableIndex < 0 || query is null) return;
        var projections = query.SelectElements.OfType<SelectScalarExpression>().ToList();
        var targetColumns = insert.Columns.Select(column =>
            column.MultiPartIdentifier?.Identifiers.LastOrDefault()?.Value ?? string.Empty).ToList();
        var current = IntermediateTables[tableIndex];
        var updated = current.Columns.ToList();
        for (var index = 0; index < projections.Count; index++)
        {
            var name = index < targetColumns.Count && targetColumns[index].Length > 0
                ? targetColumns[index]
                : index < updated.Count ? updated[index].Name : $"Column {index + 1}";
            var existingIndex = updated.FindIndex(column => string.Equals(column.Name, name, StringComparison.OrdinalIgnoreCase));
            if (existingIndex < 0) continue;
            var visitor = new ColumnReferenceVisitor(_source);
            projections[index].Expression.Accept(visitor);
            updated[existingIndex] = updated[existingIndex] with
            {
                Expression = Normalize(Text(projections[index].Expression)),
                SourceColumns = visitor.Columns,
            };
        }
        IntermediateTables[tableIndex] = current with { Columns = updated };
    }

    public override void ExplicitVisit(UpdateStatement node)
    {
        AddDmlScope(node.UpdateSpecification.Target, node.UpdateSpecification.FromClause,
            node.UpdateSpecification.WhereClause?.SearchCondition, "update", Span(node));
        AddOutputResult(
            node,
            node.UpdateSpecification.OutputClause,
            node.UpdateSpecification.Target,
            node.UpdateSpecification.FromClause,
            node.UpdateSpecification.WhereClause?.SearchCondition,
            "UPDATE"
        );
    }

    public override void ExplicitVisit(DeleteStatement node)
    {
        AddDmlScope(node.DeleteSpecification.Target, node.DeleteSpecification.FromClause,
            node.DeleteSpecification.WhereClause?.SearchCondition, "delete", Span(node));
        AddOutputResult(
            node,
            node.DeleteSpecification.OutputClause,
            node.DeleteSpecification.Target,
            node.DeleteSpecification.FromClause,
            node.DeleteSpecification.WhereClause?.SearchCondition,
            "DELETE"
        );
    }

    public override void ExplicitVisit(MergeStatement node)
    {
        AddDmlScope(node.MergeSpecification.Target, null,
            node.MergeSpecification.SearchCondition, "merge", Span(node));
        AddOutputResult(
            node,
            node.MergeSpecification.OutputClause,
            node.MergeSpecification.Target,
            null,
            node.MergeSpecification.SearchCondition,
            "MERGE"
        );
    }

    private void AddOutputResult(
        TSqlStatement statement,
        OutputClause? outputClause,
        TableReference? target,
        FromClause? fromClause,
        BooleanExpression? filter,
        string verb
    )
    {
        if (outputClause is null || target is null || outputClause.SelectColumns.Count == 0) return;
        _resultCounter += 1;
        var resultId = $"result-{_resultCounter}";
        var scopeBuilder = new ScopeBuilder(_source, resultId);
        var rootScopeId = scopeBuilder.AnalyzeOutputClause(outputClause, target, fromClause, filter);
        var path = _path.Count == 0 ? "Always" : string.Join(" > ", _path);
        ResultSets.Add(new ParsedResultSet(
            resultId,
            _resultCounter,
            _path.Count == 0
                ? $"Result Set {_resultCounter} — {verb} OUTPUT"
                : $"Result Set {_resultCounter} — {_path[^1]} · {verb} OUTPUT",
            path,
            Normalize(Text(statement)),
            rootScopeId,
            scopeBuilder.Scopes,
            Span(statement)
        ));
    }

    public override void ExplicitVisit(SelectStatement node)
    {
        var first = FirstQuerySpecification(node.QueryExpression);
        if (first is null)
        {
            return;
        }

        var returningElements = first.SelectElements
            .Where(element => element is SelectScalarExpression or SelectStarExpression)
            .ToList();
        if (returningElements.Count == 0)
        {
            return;
        }

        if (node.Into is not null)
        {
            var intoName = string.Join(".", node.Into.Identifiers.Select(identifier => identifier.Value));
            var intoColumns = returningElements.Select((element, index) =>
            {
                if (element is SelectScalarExpression scalar)
                {
                    var outputName = scalar.ColumnName?.Value;
                    if (string.IsNullOrWhiteSpace(outputName) && scalar.Expression is ColumnReferenceExpression column)
                    {
                        outputName = column.MultiPartIdentifier?.Identifiers.LastOrDefault()?.Value;
                    }
                    var visitor = new ColumnReferenceVisitor(_source);
                    scalar.Expression.Accept(visitor);
                    return new ParsedIntermediateColumn(index + 1, outputName ?? $"Column {index + 1}", null,
                        Normalize(Text(scalar.Expression)), visitor.Columns);
                }
                return new ParsedIntermediateColumn(index + 1, "*", null, Normalize(Text(element)), Array.Empty<ParsedColumnToken>());
            }).ToList();
            IntermediateTables.Add(new ParsedIntermediateTable(intoName, "temp", intoColumns, Span(node)));
            AddStatementScopes(node.QueryExpression, "select_into", Span(node), intoName);
            return;
        }

        _resultCounter += 1;
        var resultId = $"result-{_resultCounter}";
        var scopeBuilder = new ScopeBuilder(_source, resultId);
        var cteScopes = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);

        if (node.WithCtesAndXmlNamespaces is not null)
        {
            foreach (var cte in node.WithCtesAndXmlNamespaces.CommonTableExpressions)
            {
                var cteScope = scopeBuilder.AnalyzeQueryExpression(
                    cte.QueryExpression,
                    "cte",
                    cte.ExpressionName.Value,
                    cteScopes
                );
                cteScopes[cte.ExpressionName.Value] = cteScope;
            }
        }

        var rootScopeId = scopeBuilder.AnalyzeQueryExpression(
            node.QueryExpression,
            "result",
            null,
            cteScopes
        );
        scopeBuilder.AttachOrderBy(node.QueryExpression?.OrderByClause, rootScopeId);

        var path = _path.Count == 0 ? "Always" : string.Join(" > ", _path);
        ResultSets.Add(new ParsedResultSet(
            resultId,
            _resultCounter,
            _path.Count == 0
                ? $"Result Set {_resultCounter}"
                : $"Result Set {_resultCounter} — {_path[^1]}",
            path,
            Normalize(Text(node)),
            rootScopeId,
            scopeBuilder.Scopes,
            Span(node)
        ));
        AnalysisScopes.AddRange(scopeBuilder.Scopes);
    }

    private void AddStatementScopes(QueryExpression query, string kind, ParsedSpan span, string? name = null)
    {
        var builder = new ScopeBuilder(_source, $"analysis-{AnalysisScopes.Count + 1}");
        builder.AnalyzeQueryExpression(query, kind, name,
            new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase));
        AnalysisScopes.AddRange(builder.Scopes);
    }

    private void AddDmlScope(TableReference? target, FromClause? fromClause,
        BooleanExpression? filter, string kind, ParsedSpan span)
    {
        if (target is null || fromClause is null) return;
        var builder = new ScopeBuilder(_source, $"analysis-{AnalysisScopes.Count + 1}");
        builder.AnalyzeOutputClause(new OutputClause(), target, fromClause, filter);
        AnalysisScopes.AddRange(builder.Scopes.Select(scope => scope with { Kind = kind }));
    }

    private static QuerySpecification? FirstQuerySpecification(QueryExpression? query) => query switch
    {
        QuerySpecification specification => specification,
        BinaryQueryExpression binary => FirstQuerySpecification(binary.FirstQueryExpression),
        QueryParenthesisExpression parenthesis => FirstQuerySpecification(parenthesis.QueryExpression),
        _ => null,
    };

    private string Text(TSqlFragment? fragment)
    {
        if (fragment is null || fragment.StartOffset < 0 || fragment.FragmentLength <= 0)
        {
            return string.Empty;
        }
        var length = Math.Min(fragment.FragmentLength, _source.Length - fragment.StartOffset);
        return length <= 0 ? string.Empty : _source.Substring(fragment.StartOffset, length);
    }

    private ParsedSpan Span(TSqlFragment fragment) => SpanHelper.From(_source, fragment);

    internal static string Normalize(string value) => Regex.Replace(value, @"\s+", " ").Trim();
}

internal sealed class ScopeBuilder
{
    private readonly string _source;
    private readonly string _resultId;
    private int _scopeCounter;
    private int _refCounter;
    private int _joinCounter;
    private readonly Dictionary<string, ParsedScope> _scopes = new();

    public IReadOnlyList<ParsedScope> Scopes => _scopes.Values.ToList();

    public ScopeBuilder(string source, string resultId)
    {
        _source = source;
        _resultId = resultId;
    }

    public string AnalyzeQueryExpression(
        QueryExpression query,
        string kind,
        string? name,
        IReadOnlyDictionary<string, string> cteScopes
    )
    {
        if (query is QueryParenthesisExpression parenthesis)
        {
            return AnalyzeQueryExpression(parenthesis.QueryExpression, kind, name, cteScopes);
        }

        if (query is BinaryQueryExpression binary)
        {
            var firstId = AnalyzeQueryExpression(binary.FirstQueryExpression, kind, name, cteScopes);
            AnalyzeQueryExpression(binary.SecondQueryExpression, "set_branch", null, cteScopes);
            return firstId;
        }

        if (query is not QuerySpecification specification)
        {
            var unsupportedId = NextScopeId();
            _scopes[unsupportedId] = new ParsedScope(
                unsupportedId, "unknown", name, Array.Empty<ParsedProjection>(),
                Array.Empty<ParsedTableRef>(), Array.Empty<ParsedJoin>(),
                Array.Empty<string>(), Array.Empty<string>(), Array.Empty<string>(),
                Array.Empty<string>(), SpanHelper.From(_source, query)
            );
            return unsupportedId;
        }

        var scopeId = NextScopeId();
        var tableRefs = new List<ParsedTableRef>();
        var joins = new List<ParsedJoin>();
        var relationNames = new List<string>();

        if (specification.FromClause is not null)
        {
            foreach (var tableReference in specification.FromClause.TableReferences)
            {
                var relation = AnalyzeTableReference(tableReference, scopeId, cteScopes, tableRefs, joins);
                if (relationNames.Count > 0)
                {
                    joins.Add(new ParsedJoin(
                        NextJoinId(), scopeId, "COMMA CROSS JOIN", relationNames[^1], relation.Display,
                        relation.Alias, string.Empty, Array.Empty<ParsedColumnToken>(),
                        SpanHelper.From(_source, tableReference)
                    ));
                }
                relationNames.Add(relation.Display);
            }
        }

        var projections = specification.SelectElements
            .Select((element, index) => Projection(element, index + 1))
            .Where(projection => projection is not null)
            .Cast<ParsedProjection>()
            .ToList();
        var filters = Clause(specification.WhereClause?.SearchCondition);
        var groupBy = specification.GroupByClause?.GroupingSpecifications
            .Select(TextNormalized)
            .Where(value => value.Length > 0)
            .ToList() ?? new List<string>();
        var having = Clause(specification.HavingClause?.SearchCondition);

        _scopes[scopeId] = new ParsedScope(
            scopeId,
            kind,
            name,
            projections,
            tableRefs,
            joins,
            filters,
            groupBy,
            having,
            Array.Empty<string>(),
            SpanHelper.From(_source, specification)
        );
        return scopeId;
    }

    public string AnalyzeOutputClause(
        OutputClause outputClause,
        TableReference target,
        FromClause? fromClause,
        BooleanExpression? filter
    )
    {
        var scopeId = NextScopeId();
        var refs = new List<ParsedTableRef>();
        var joins = new List<ParsedJoin>();
        var emptyCtes = new Dictionary<string, string>();
        AnalyzeTableReference(target, scopeId, emptyCtes, refs, joins);
        if (refs.Count > 0)
        {
            var targetRef = refs[0];
            refs.Add(targetRef with { Id = NextRefId(), Alias = "inserted" });
            refs.Add(targetRef with { Id = NextRefId(), Alias = "deleted" });
        }
        if (fromClause is not null)
        {
            foreach (var tableReference in fromClause.TableReferences)
            {
                AnalyzeTableReference(tableReference, scopeId, emptyCtes, refs, joins);
            }
        }
        var projections = outputClause.SelectColumns
            .Select((element, index) => Projection(element, index + 1))
            .Where(projection => projection is not null)
            .Cast<ParsedProjection>()
            .ToList();
        _scopes[scopeId] = new ParsedScope(
            scopeId,
            "output",
            null,
            projections,
            refs,
            joins,
            Clause(filter),
            Array.Empty<string>(),
            Array.Empty<string>(),
            Array.Empty<string>(),
            SpanHelper.From(_source, outputClause)
        );
        return scopeId;
    }

    public void AttachOrderBy(OrderByClause? clause, string scopeId)
    {
        if (clause is null || !_scopes.TryGetValue(scopeId, out var scope)) return;
        var orderBy = clause.OrderByElements.Select(TextNormalized).Where(value => value.Length > 0).ToList();
        _scopes[scopeId] = scope with { OrderBy = orderBy };
    }

    private RelationInfo AnalyzeTableReference(
        TableReference reference,
        string scopeId,
        IReadOnlyDictionary<string, string> cteScopes,
        List<ParsedTableRef> refs,
        List<ParsedJoin> joins
    )
    {
        switch (reference)
        {
            case QualifiedJoin qualified:
            {
                var left = AnalyzeTableReference(qualified.FirstTableReference, scopeId, cteScopes, refs, joins);
                var right = AnalyzeTableReference(qualified.SecondTableReference, scopeId, cteScopes, refs, joins);
                joins.Add(new ParsedJoin(
                    NextJoinId(), scopeId, JoinType(qualified), left.Display, right.Display, right.Alias,
                    TextNormalized(qualified.SearchCondition),
                    ColumnTokens(qualified.SearchCondition),
                    SpanHelper.From(_source, qualified)
                ));
                return new RelationInfo($"{left.Display} + {right.Display}", right.Alias);
            }
            case UnqualifiedJoin unqualified:
            {
                var left = AnalyzeTableReference(unqualified.FirstTableReference, scopeId, cteScopes, refs, joins);
                var right = AnalyzeTableReference(unqualified.SecondTableReference, scopeId, cteScopes, refs, joins);
                joins.Add(new ParsedJoin(
                    NextJoinId(), scopeId, unqualified.UnqualifiedJoinType.ToString().ToUpperInvariant(),
                    left.Display, right.Display, right.Alias, string.Empty,
                    Array.Empty<ParsedColumnToken>(), SpanHelper.From(_source, unqualified)
                ));
                return new RelationInfo($"{left.Display} + {right.Display}", right.Alias);
            }
            case JoinParenthesisTableReference parenthesis:
                return AnalyzeTableReference(parenthesis.Join, scopeId, cteScopes, refs, joins);
            case QueryDerivedTable derived:
            {
                var alias = derived.Alias?.Value ?? "derived";
                var childScope = AnalyzeQueryExpression(derived.QueryExpression, "derived", alias, cteScopes);
                refs.Add(new ParsedTableRef(
                    NextRefId(), alias, alias, "derived", childScope,
                    SpanHelper.From(_source, derived)
                ));
                return new RelationInfo(alias, alias);
            }
            case NamedTableReference named:
            {
                var rawName = string.Join(".", named.SchemaObject.Identifiers.Select(identifier => identifier.Value));
                var alias = named.Alias?.Value ?? named.SchemaObject.BaseIdentifier.Value;
                var sourceScope = cteScopes.TryGetValue(rawName, out var cteScope) ? cteScope : null;
                var kind = sourceScope is not null ? "cte" : rawName.StartsWith("#") ? "temp" : "table";
                refs.Add(new ParsedTableRef(
                    NextRefId(), rawName, alias, kind, sourceScope,
                    SpanHelper.From(_source, named)
                ));
                return new RelationInfo(rawName, alias);
            }
            case VariableTableReference variable:
            {
                var rawName = variable.Variable.Name;
                var alias = variable.Alias?.Value ?? rawName;
                refs.Add(new ParsedTableRef(
                    NextRefId(), rawName, alias, "table_var", null,
                    SpanHelper.From(_source, variable)
                ));
                return new RelationInfo(rawName, alias);
            }
            case SchemaObjectFunctionTableReference function:
            {
                var rawName = string.Join(".", function.SchemaObject.Identifiers.Select(identifier => identifier.Value));
                var alias = function.Alias?.Value ?? function.SchemaObject.BaseIdentifier.Value;
                refs.Add(new ParsedTableRef(
                    NextRefId(), rawName, alias, "function", null,
                    SpanHelper.From(_source, function)
                ));
                return new RelationInfo(rawName, alias);
            }
            default:
            {
                var raw = TextNormalized(reference);
                refs.Add(new ParsedTableRef(
                    NextRefId(), raw, raw, "unknown", null,
                    SpanHelper.From(_source, reference)
                ));
                return new RelationInfo(raw, raw);
            }
        }
    }

    private ParsedProjection? Projection(SelectElement element, int ordinal)
    {
        if (element is SelectStarExpression star)
        {
            var qualifier = star.Qualifier is null
                ? null
                : string.Join(".", star.Qualifier.Identifiers.Select(identifier => identifier.Value));
            return new ParsedProjection(
                ordinal,
                qualifier is null ? "*" : $"{qualifier}.*",
                TextNormalized(star),
                true,
                qualifier,
                Array.Empty<ParsedColumnToken>(),
                SpanHelper.From(_source, star)
            );
        }

        if (element is not SelectScalarExpression scalar) return null;
        var expression = TextNormalized(scalar.Expression);
        var outputName = scalar.ColumnName?.Value;
        if (string.IsNullOrWhiteSpace(outputName) && scalar.Expression is ColumnReferenceExpression column)
        {
            outputName = column.MultiPartIdentifier?.Identifiers.LastOrDefault()?.Value;
        }
        outputName ??= $"Column {ordinal}";
        return new ParsedProjection(
            ordinal,
            outputName,
            expression,
            false,
            null,
            ColumnTokens(scalar.Expression),
            SpanHelper.From(_source, scalar)
        );
    }

    private IReadOnlyList<ParsedColumnToken> ColumnTokens(TSqlFragment? fragment)
    {
        if (fragment is null) return Array.Empty<ParsedColumnToken>();
        var visitor = new ColumnReferenceVisitor(_source);
        fragment.Accept(visitor);
        return visitor.Columns;
    }

    private List<string> Clause(TSqlFragment? fragment)
    {
        var value = fragment is null ? string.Empty : TextNormalized(fragment);
        return value.Length == 0 ? new List<string>() : new List<string> { value };
    }

    private string TextNormalized(TSqlFragment fragment)
    {
        if (fragment.StartOffset < 0 || fragment.FragmentLength <= 0) return string.Empty;
        var length = Math.Min(fragment.FragmentLength, _source.Length - fragment.StartOffset);
        return length <= 0
            ? string.Empty
            : ReturningStatementCollector.Normalize(_source.Substring(fragment.StartOffset, length));
    }

    private static string JoinType(QualifiedJoin join)
    {
        var baseType = join.QualifiedJoinType switch
        {
            QualifiedJoinType.LeftOuter => "LEFT OUTER JOIN",
            QualifiedJoinType.RightOuter => "RIGHT OUTER JOIN",
            QualifiedJoinType.FullOuter => "FULL OUTER JOIN",
            _ => "INNER JOIN",
        };
        return baseType;
    }

    private string NextScopeId() => $"{_resultId}-scope-{++_scopeCounter}";
    private string NextRefId() => $"{_resultId}-ref-{++_refCounter}";
    private string NextJoinId() => $"{_resultId}-join-{++_joinCounter}";

    private sealed record RelationInfo(string Display, string? Alias);
}

internal sealed class ColumnReferenceVisitor : TSqlFragmentVisitor
{
    private readonly string _source;
    private readonly HashSet<string> _seen = new(StringComparer.OrdinalIgnoreCase);
    public List<ParsedColumnToken> Columns { get; } = new();

    public ColumnReferenceVisitor(string source) => _source = source;

    public override void ExplicitVisit(ColumnReferenceExpression node)
    {
        var identifiers = node.MultiPartIdentifier?.Identifiers.Select(identifier => identifier.Value).ToList()
            ?? new List<string>();
        if (identifiers.Count == 0) return;
        var column = identifiers[^1];
        var qualifier = identifiers.Count > 1 ? string.Join(".", identifiers.Take(identifiers.Count - 1)) : null;
        var raw = node.StartOffset >= 0 && node.FragmentLength > 0
            ? _source.Substring(node.StartOffset, Math.Min(node.FragmentLength, _source.Length - node.StartOffset))
            : string.Join(".", identifiers);
        var key = $"{qualifier}|{column}|{raw}";
        if (_seen.Add(key)) Columns.Add(new ParsedColumnToken(raw, qualifier, column));
    }
}

internal static class SpanHelper
{
    public static ParsedSpan From(string source, TSqlFragment fragment)
    {
        var start = Math.Clamp(fragment.StartOffset, 0, source.Length);
        var length = Math.Clamp(fragment.FragmentLength, 0, source.Length - start);
        var endLine = fragment.StartLine;
        var endColumn = fragment.StartColumn;
        for (var index = start; index < start + length; index++)
        {
            if (source[index] == '\n')
            {
                endLine += 1;
                endColumn = 1;
            }
            else
            {
                endColumn += 1;
            }
        }
        return new ParsedSpan(
            fragment.StartLine,
            fragment.StartColumn,
            endLine,
            endColumn,
            start,
            length
        );
    }
}
