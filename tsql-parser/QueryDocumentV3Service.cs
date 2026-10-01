using System.Security.Cryptography;
using System.Text;
using Microsoft.SqlServer.TransactSql.ScriptDom;

public sealed class QueryDocumentV3Service
{
    public const string AnalyzerVersion = "query-document-scriptdom-180.37.3-v3-span-edit-3";
    public const int DocumentVersion = 3;
    public const int MaxSourceLength = 2_000_000;
    public const int MaxDocumentNodes = 20_000;
    public const int MaxLexicalTokens = 100_000;
    public const int MaxExpressionOperators = 4_096;
    public const int MaxSyntacticNesting = 128;

    private readonly QueryDocumentService _v2;

    public QueryDocumentV3Service(QueryDocumentService v2)
    {
        _v2 = v2;
    }

    public QueryDocumentV3Response Parse(QueryV3ParseRequest request)
    {
        var sourceHash = Hash(request.Source);
        var boundsDiagnostic = ValidateSourceBounds(request.Source);
        if (boundsDiagnostic is not null)
        {
            return BoundedFailure(sourceHash, boundsDiagnostic, null);
        }
        var v2 = _v2.Parse(new QueryParseRequest(
            request.Source,
            request.ServerMajorVersion,
            request.ConsistencyMode
        ));
        IList<ParseError> errors;
        TSqlFragment fragment;
        using (var reader = new StringReader(request.Source))
        {
            fragment = new TSql160Parser(true).Parse(reader, out errors);
        }
        if (errors.Count > 0 || fragment is not TSqlScript script)
        {
            return new QueryDocumentV3Response(
                AnalyzerVersion,
                false,
                sourceHash,
                new QueryDocumentV3(
                    sourceHash,
                    DocumentVersion,
                    null,
                    false,
                    true,
                    Array.Empty<QueryExpressionNodeV3>(),
                    v2.Document
                ),
                v2.Diagnostics
            );
        }

        var collector = new StructureCollector(request.Source);
        fragment.Accept(collector);
        if (collector.ExceededNodeLimit)
        {
            return BoundedFailure(
                sourceHash,
                new QueryDocumentDiagnostic(
                    "V3_DOCUMENT_NODE_LIMIT",
                    "error",
                    true,
                    $"The query exceeds the {MaxDocumentNodes:N0}-node V3 visual document limit.",
                    "Reduce the query into smaller composable statements; the exact SQL remains unchanged."
                ),
                v2.Document
            );
        }
        var nodes = collector.Build(v2.Document);
        var root = nodes
            .Where(item => item.ParentId is null)
            .OrderByDescending(item => item.Span.Length)
            .FirstOrDefault();
        var document = new QueryDocumentV3(
            sourceHash,
            DocumentVersion,
            root?.Id,
            v2.Document?.ReadOnly == true,
            true,
            nodes,
            v2.Document
        );
        return new QueryDocumentV3Response(
            AnalyzerVersion,
            v2.Success && document.ReadOnly,
            sourceHash,
            document,
            v2.Diagnostics
        );
    }

    private static QueryDocumentV3Response BoundedFailure(
        string sourceHash,
        QueryDocumentDiagnostic diagnostic,
        QueryDocument? v2
    )
    {
        return new QueryDocumentV3Response(
            AnalyzerVersion,
            false,
            sourceHash,
            new QueryDocumentV3(
                sourceHash,
                DocumentVersion,
                null,
                false,
                false,
                Array.Empty<QueryExpressionNodeV3>(),
                v2
            ),
            new[] { diagnostic }
        );
    }

    private static QueryDocumentDiagnostic? ValidateSourceBounds(string source)
    {
        if (source.Length > MaxSourceLength)
        {
            return new QueryDocumentDiagnostic(
                "V3_SOURCE_LENGTH_LIMIT",
                "error",
                true,
                $"The query exceeds the {MaxSourceLength:N0}-character V3 analysis limit.",
                "Reduce the query size; the exact SQL remains unchanged."
            );
        }

        var tokens = 0;
        var nesting = 0;
        var caseNesting = 0;
        var expressionOperators = 0;
        for (var index = 0; index < source.Length;)
        {
            var current = source[index];
            if (char.IsWhiteSpace(current))
            {
                index += 1;
                continue;
            }
            if (
                current == '-'
                && index + 1 < source.Length
                && source[index + 1] == '-'
            )
            {
                index += 2;
                while (
                    index < source.Length
                    && source[index] is not '\r' and not '\n'
                )
                {
                    index += 1;
                }
                continue;
            }
            if (
                current == '/'
                && index + 1 < source.Length
                && source[index + 1] == '*'
            )
            {
                index += 2;
                var commentNesting = 1;
                while (index < source.Length && commentNesting > 0)
                {
                    if (
                        source[index] == '/'
                        && index + 1 < source.Length
                        && source[index + 1] == '*'
                    )
                    {
                        commentNesting += 1;
                        index += 2;
                    }
                    else if (
                        source[index] == '*'
                        && index + 1 < source.Length
                        && source[index + 1] == '/'
                    )
                    {
                        commentNesting -= 1;
                        index += 2;
                    }
                    else
                    {
                        index += 1;
                    }
                }
                continue;
            }

            tokens += 1;
            if (tokens > MaxLexicalTokens)
            {
                return new QueryDocumentDiagnostic(
                    "V3_SOURCE_COMPLEXITY_LIMIT",
                    "error",
                    true,
                    $"The query exceeds the {MaxLexicalTokens:N0}-token V3 analysis limit.",
                    "Reduce repeated expressions or split the query; the exact SQL remains unchanged."
                );
            }

            if (current == '(')
            {
                nesting += 1;
                if (nesting > MaxSyntacticNesting)
                {
                    return NestingDiagnostic();
                }
                index += 1;
                continue;
            }
            if (current == ')')
            {
                nesting = Math.Max(0, nesting - 1);
                index += 1;
                continue;
            }
            if (current is '\'' or '"' or '[')
            {
                var closing = current == '[' ? ']' : current;
                index += 1;
                while (index < source.Length)
                {
                    if (source[index] != closing)
                    {
                        index += 1;
                        continue;
                    }
                    if (
                        index + 1 < source.Length
                        && source[index + 1] == closing
                    )
                    {
                        index += 2;
                        continue;
                    }
                    index += 1;
                    break;
                }
                continue;
            }
            if (IsIdentifierCharacter(current))
            {
                var wordStart = index;
                index += 1;
                while (
                    index < source.Length
                    && IsIdentifierCharacter(source[index])
                )
                {
                    index += 1;
                }
                var word = source.AsSpan(wordStart, index - wordStart);
                if (word.Equals("CASE", StringComparison.OrdinalIgnoreCase))
                {
                    caseNesting += 1;
                    if (caseNesting > MaxSyntacticNesting)
                    {
                        return NestingDiagnostic();
                    }
                }
                else if (
                    word.Equals("END", StringComparison.OrdinalIgnoreCase)
                )
                {
                    caseNesting = Math.Max(0, caseNesting - 1);
                }
                if (
                    word.Equals("AND", StringComparison.OrdinalIgnoreCase)
                    || word.Equals("OR", StringComparison.OrdinalIgnoreCase)
                    || word.Equals("UNION", StringComparison.OrdinalIgnoreCase)
                    || word.Equals("EXCEPT", StringComparison.OrdinalIgnoreCase)
                    || word.Equals(
                        "INTERSECT",
                        StringComparison.OrdinalIgnoreCase
                    )
                )
                {
                    expressionOperators += 1;
                    if (expressionOperators > MaxExpressionOperators)
                    {
                        return OperatorDiagnostic();
                    }
                }
                continue;
            }
            if (current is '+' or '-' or '*' or '/' or '%' or '&' or '|' or '^')
            {
                expressionOperators += 1;
                if (expressionOperators > MaxExpressionOperators)
                {
                    return OperatorDiagnostic();
                }
            }
            index += 1;
            if (
                index < source.Length
                && IsTwoCharacterOperator(current, source[index])
            )
            {
                index += 1;
            }
        }
        return null;

        static QueryDocumentDiagnostic NestingDiagnostic()
        {
            return new QueryDocumentDiagnostic(
                "V3_SOURCE_NESTING_LIMIT",
                "error",
                true,
                $"The query exceeds the {MaxSyntacticNesting}-level V3 nesting limit.",
                "Flatten nested expressions or split the query; the exact SQL remains unchanged."
            );
        }

        static QueryDocumentDiagnostic OperatorDiagnostic()
        {
            return new QueryDocumentDiagnostic(
                "V3_SOURCE_OPERATOR_LIMIT",
                "error",
                true,
                $"The query exceeds the {MaxExpressionOperators:N0}-operator V3 expression limit.",
                "Reduce chained expressions or split the query; the exact SQL remains unchanged."
            );
        }
    }

    private static bool IsIdentifierCharacter(char value)
    {
        return char.IsLetterOrDigit(value)
            || value is '_' or '@' or '$' or '#' or '.';
    }

    private static bool IsTwoCharacterOperator(char left, char right)
    {
        return (left, right) is
            ('<', '=')
            or ('>', '=')
            or ('<', '>')
            or ('!', '=')
            or ('!', '<')
            or ('!', '>')
            or ('+', '=')
            or ('-', '=')
            or ('*', '=')
            or ('/', '=')
            or ('%', '=')
            or ('&', '=')
            or ('|', '=')
            or ('^', '=')
            or (':', ':');
    }

    public QueryV3EditResponse Edit(QueryV3EditRequest request)
    {
        var parsed = Parse(new QueryV3ParseRequest(
            request.Source,
            request.ServerMajorVersion,
            request.ConsistencyMode
        ));
        if (!string.Equals(
            request.ExpectedAnalyzerVersion,
            AnalyzerVersion,
            StringComparison.Ordinal
        ))
        {
            return Failure(
                request,
                parsed,
                "V3_ANALYZER_CHANGED",
                "The V3 analyzer changed after this edit was prepared.",
                "Reparse the exact source and prepare the edit again."
            );
        }
        if (
            request.ExpectedDocumentVersion != DocumentVersion
            || !string.Equals(
                request.BaseSourceHash,
                parsed.SourceHash,
                StringComparison.OrdinalIgnoreCase
            )
        )
        {
            return Failure(
                request,
                parsed,
                "V3_SOURCE_CHANGED",
                "The query document changed after this edit was prepared.",
                "Apply the latest source and retry."
            );
        }
        var node = parsed.Document?.Nodes.FirstOrDefault(
            item => item.Id == request.NodeId
        );
        if (
            node is null
            || node.Capability.Edit != "supported"
            || !node.Capability.Operations.Contains(
                request.Operation.Type,
                StringComparer.OrdinalIgnoreCase
            )
        )
        {
            return Failure(
                request,
                parsed,
                "V3_NODE_SOURCE_LOCKED",
                "This exact visual node does not advertise the requested edit capability.",
                "Edit the source directly or choose an operation listed for this node."
            );
        }

        var v3Operation = request.Operation.Type.Trim().ToLowerInvariant();
        if (v3Operation is
            "add_projection_scope"
            or "replace_predicate"
            or "replace_scalar_expression"
            or "replace_derived_query"
            or "rename_alias"
            or "replace_cte_query"
            or "replace_set_expression")
        {
            return EditNodePatch(request, parsed, node, v3Operation);
        }

        var edited = _v2.Edit(new QueryEditRequest(
            request.Source,
            request.BaseSourceHash,
            request.Operation,
            request.ServerMajorVersion,
            request.ConsistencyMode
        ));
        if (!edited.Success)
        {
            return new QueryV3EditResponse(
                AnalyzerVersion,
                false,
                edited.Source,
                edited.SourceHash,
                parsed.Document,
                edited.Diagnostics,
                edited.ChangedRanges,
                false,
                "unresolved"
            );
        }
        var reparsed = Parse(new QueryV3ParseRequest(
            edited.Source,
            request.ServerMajorVersion,
            request.ConsistencyMode
        ));
        return new QueryV3EditResponse(
            AnalyzerVersion,
            reparsed.Success,
            edited.Source,
            edited.SourceHash,
            reparsed.Document,
            reparsed.Diagnostics,
            edited.ChangedRanges,
            reparsed.Success,
            reparsed.Success
                ? "parser_owned_minimal_patch_reparsed"
                : "unresolved"
        );
    }

    private QueryV3EditResponse EditNodePatch(
        QueryV3EditRequest request,
        QueryDocumentV3Response parsed,
        QueryExpressionNodeV3 node,
        string operation
    )
    {
        if (!TryParseScript(request.Source, out var script))
        {
            return Failure(
                request,
                parsed,
                "V3_SOURCE_PARSE_FAILED",
                "The exact source could not be reparsed for a span edit.",
                "Keep the SQL valid and retry."
            );
        }
        var targets = new EditTargetVisitor();
        script.Accept(targets);
        var expression = request.Operation.Expression?.Trim() ?? string.Empty;
        var start = node.Span.StartOffset;
        var length = node.Span.Length;
        string replacement;

        switch (operation)
        {
            case "replace_predicate":
                if (expression.Length == 0 || !ValidPredicate(expression))
                    return InvalidNodeExpression(
                        request, parsed, "a valid Boolean predicate"
                    );
                replacement = $"({expression})";
                break;

            case "replace_scalar_expression":
                if (expression.Length == 0 || !ValidScalar(expression))
                    return InvalidNodeExpression(
                        request, parsed, "one valid scalar expression"
                    );
                replacement = expression;
                break;

            case "replace_set_expression":
                expression = TrimStatementTerminator(expression);
                if (expression.Length == 0 || !ValidQuery(expression))
                    return InvalidNodeExpression(
                        request, parsed, "one read-only SELECT expression"
                    );
                replacement = expression;
                break;

            case "add_projection_scope":
            {
                var query = targets.QuerySpecifications.SingleOrDefault(
                    item => SameSpan(item, node)
                );
                if (
                    query is null
                    || query.SelectElements.Count == 0
                    || expression.Length == 0
                    || !ValidScalar(expression)
                )
                {
                    return InvalidNodeExpression(
                        request,
                        parsed,
                        "one scalar SELECT-list expression for this exact scope"
                    );
                }
                var alias = request.Operation.Alias?.Trim();
                if (!string.IsNullOrEmpty(alias))
                    expression += $" AS {QuoteIdentifier(alias)}";
                var last = query.SelectElements[^1];
                start = last.StartOffset + last.FragmentLength;
                length = 0;
                replacement = $",{DetectNewLine(request.Source)}    {expression}";
                break;
            }

            case "replace_derived_query":
            {
                expression = TrimStatementTerminator(expression);
                var derived = targets.DerivedTables.SingleOrDefault(
                    item => SameSpan(item, node)
                );
                if (
                    derived?.QueryExpression is null
                    || expression.Length == 0
                    || !ValidQuery(expression)
                )
                {
                    return InvalidNodeExpression(
                        request,
                        parsed,
                        "one read-only SELECT for this derived table"
                    );
                }
                start = derived.QueryExpression.StartOffset;
                length = derived.QueryExpression.FragmentLength;
                replacement = expression;
                break;
            }

            case "replace_cte_query":
            {
                expression = TrimStatementTerminator(expression);
                var cte = targets.Ctes.SingleOrDefault(
                    item => SameSpan(item, node)
                );
                if (
                    cte?.QueryExpression is null
                    || node.Recursive
                    || expression.Length == 0
                    || !ValidQuery(expression)
                )
                {
                    return InvalidNodeExpression(
                        request,
                        parsed,
                        "one non-recursive read-only SELECT for this CTE"
                    );
                }
                start = cte.QueryExpression.StartOffset;
                length = cte.QueryExpression.FragmentLength;
                replacement = expression;
                break;
            }

            case "rename_alias":
            {
                var derived = targets.DerivedTables.SingleOrDefault(
                    item => SameSpan(item, node)
                );
                var alias = request.Operation.Alias?.Trim() ?? string.Empty;
                if (
                    derived?.Alias is null
                    || alias.Length == 0
                    || alias.Length > 128
                )
                {
                    return Failure(
                        request,
                        parsed,
                        "V3_ALIAS_INVALID",
                        "A bounded derived-table alias is required.",
                        "Enter an alias between 1 and 128 characters."
                    );
                }
                start = derived.Alias.StartOffset;
                length = derived.Alias.FragmentLength;
                replacement = QuoteIdentifier(alias);
                break;
            }

            default:
                return Failure(
                    request,
                    parsed,
                    "V3_EDIT_NOT_SUPPORTED",
                    "The requested V3 span edit is not supported.",
                    "Choose an operation advertised by the exact node."
                );
        }

        if (
            start < 0
            || length < 0
            || start + length > request.Source.Length
            || request.Source.Length - length + replacement.Length > 2_000_000
        )
        {
            return Failure(
                request,
                parsed,
                "V3_PATCH_RANGE_INVALID",
                "The parser-owned source range is no longer valid.",
                "Reparse the exact source and retry."
            );
        }
        var updated = request.Source.Remove(start, length)
            .Insert(start, replacement);
        var reparsed = Parse(new QueryV3ParseRequest(
            updated,
            request.ServerMajorVersion,
            request.ConsistencyMode
        ));
        if (!reparsed.Success || reparsed.Document?.ReadOnly != true)
        {
            return Failure(
                request,
                parsed,
                "V3_PATCH_REPARSE_FAILED",
                "The proposed span edit did not reparse as one read-only SELECT.",
                "Revise the property value; the exact source was not changed."
            );
        }
        return new QueryV3EditResponse(
            AnalyzerVersion,
            true,
            updated,
            reparsed.SourceHash,
            reparsed.Document,
            reparsed.Diagnostics,
            new[] {
                new QueryChangedRange(start, length, replacement.Length)
            },
            true,
            "parser_owned_target_span_reparsed"
        );
    }

    private QueryV3EditResponse InvalidNodeExpression(
        QueryV3EditRequest request,
        QueryDocumentV3Response parsed,
        string expected
    )
    {
        return Failure(
            request,
            parsed,
            "V3_EXPRESSION_INVALID",
            $"This operation requires {expected}.",
            "Correct the expression; the exact source was not changed."
        );
    }

    private bool ValidQuery(string value)
    {
        var parsed = _v2.Parse(new QueryParseRequest(
            value,
            ConsistencyMode: "exact"
        ));
        if (!parsed.Success || parsed.Document?.ReadOnly != true)
            return false;
        return TryParseScript(value, out var script)
            && script.Batches.Count == 1
            && script.Batches[0].Statements.Count == 1
            && script.Batches[0].Statements[0] is SelectStatement;
    }

    private static bool ValidScalar(string value)
    {
        if (!TryParseScript($"SELECT {value};", out var script))
            return false;
        var select = script.Batches[0].Statements[0] as SelectStatement;
        return select?.QueryExpression is QuerySpecification query
            && query.SelectElements.Count == 1;
    }

    private static bool ValidPredicate(string value)
    {
        if (!TryParseScript($"SELECT 1 WHERE {value};", out var script))
            return false;
        var select = script.Batches[0].Statements[0] as SelectStatement;
        return select?.QueryExpression is QuerySpecification query
            && query.WhereClause?.SearchCondition is not null;
    }

    private static bool TryParseScript(
        string source,
        out TSqlScript script
    )
    {
        using var reader = new StringReader(source);
        var fragment = new TSql160Parser(true).Parse(
            reader, out IList<ParseError> errors
        );
        script = fragment as TSqlScript ?? new TSqlScript();
        return errors.Count == 0
            && fragment is TSqlScript
            && script.Batches.Count == 1
            && script.Batches[0].Statements.Count == 1;
    }

    private static bool SameSpan(
        TSqlFragment fragment,
        QueryExpressionNodeV3 node
    )
    {
        return fragment.StartOffset == node.Span.StartOffset
            && fragment.FragmentLength == node.Span.Length;
    }

    private static string TrimStatementTerminator(string value)
    {
        return value.Trim().TrimEnd(';').TrimEnd();
    }

    private static string QuoteIdentifier(string value)
    {
        return $"[{value.Replace("]", "]]", StringComparison.Ordinal)}]";
    }

    private static string DetectNewLine(string source)
    {
        return source.Contains("\r\n", StringComparison.Ordinal)
            ? "\r\n"
            : "\n";
    }

    private sealed class EditTargetVisitor : TSqlFragmentVisitor
    {
        public List<QuerySpecification> QuerySpecifications { get; } = new();
        public List<QueryDerivedTable> DerivedTables { get; } = new();
        public List<CommonTableExpression> Ctes { get; } = new();

        public override void ExplicitVisit(QuerySpecification node)
        {
            QuerySpecifications.Add(node);
            base.ExplicitVisit(node);
        }

        public override void ExplicitVisit(QueryDerivedTable node)
        {
            DerivedTables.Add(node);
            base.ExplicitVisit(node);
        }

        public override void ExplicitVisit(CommonTableExpression node)
        {
            Ctes.Add(node);
            base.ExplicitVisit(node);
        }
    }

    private static QueryV3EditResponse Failure(
        QueryV3EditRequest request,
        QueryDocumentV3Response parsed,
        string code,
        string message,
        string remediation
    )
    {
        return new QueryV3EditResponse(
            AnalyzerVersion,
            false,
            request.Source,
            parsed.SourceHash,
            parsed.Document,
            new[]
            {
                new QueryDocumentDiagnostic(
                    code,
                    "error",
                    true,
                    message,
                    remediation
                )
            },
            Array.Empty<QueryChangedRange>(),
            false,
            "unresolved"
        );
    }

    private static string Hash(string source)
    {
        return Convert.ToHexString(
            SHA256.HashData(Encoding.UTF8.GetBytes(source))
        ).ToLowerInvariant();
    }

    private sealed class StructureCollector : TSqlFragmentVisitor
    {
        private sealed record Candidate(
            TSqlFragment Fragment,
            string Kind,
            string Label,
            bool Recursive,
            bool CorrelationResolved
        );

        private readonly string _source;
        private readonly List<Candidate> _items = new();
        public bool ExceededNodeLimit { get; private set; }

        public StructureCollector(string source)
        {
            _source = source;
        }

        public override void ExplicitVisit(SelectStatement node)
        {
            Add(node.QueryExpression, "query_root", "Query");
            base.ExplicitVisit(node);
        }

        public override void ExplicitVisit(CommonTableExpression node)
        {
            var name = node.ExpressionName?.Value ?? "CTE";
            Add(
                node,
                "cte",
                name,
                IsRecursive(node, name),
                true
            );
            base.ExplicitVisit(node);
        }

        public override void ExplicitVisit(QuerySpecification node)
        {
            Add(node, "query_specification", "SELECT scope");
            base.ExplicitVisit(node);
        }

        public override void ExplicitVisit(BinaryQueryExpression node)
        {
            Add(
                node,
                "set_expression",
                node.BinaryQueryExpressionType.ToString()
            );
            base.ExplicitVisit(node);
        }

        public override void ExplicitVisit(QueryDerivedTable node)
        {
            Add(
                node,
                "derived_table",
                node.Alias?.Value ?? "Derived table"
            );
            base.ExplicitVisit(node);
        }

        public override void ExplicitVisit(ScalarSubquery node)
        {
            Add(
                node,
                "scalar_subquery",
                "Scalar subquery",
                false,
                false
            );
            base.ExplicitVisit(node);
        }

        public override void ExplicitVisit(ExistsPredicate node)
        {
            Add(node, "exists_subquery", "EXISTS");
            base.ExplicitVisit(node);
        }

        public override void ExplicitVisit(BooleanBinaryExpression node)
        {
            Add(
                node,
                "predicate_group",
                node.BinaryExpressionType.ToString()
            );
            base.ExplicitVisit(node);
        }

        public override void ExplicitVisit(BooleanNotExpression node)
        {
            Add(node, "predicate_group", "NOT");
            base.ExplicitVisit(node);
        }

        public override void ExplicitVisit(SearchedCaseExpression node)
        {
            Add(node, "case_expression", "Searched CASE");
            base.ExplicitVisit(node);
        }

        public override void ExplicitVisit(SimpleCaseExpression node)
        {
            Add(node, "case_expression", "Simple CASE");
            base.ExplicitVisit(node);
        }

        public override void ExplicitVisit(FunctionCall node)
        {
            if (node.OverClause is not null)
            {
                Add(
                    node,
                    "window_function",
                    node.FunctionName?.Value ?? "Window function"
                );
            }
            base.ExplicitVisit(node);
        }

        public override void ExplicitVisit(GroupByClause node)
        {
            if (node.GroupingSpecifications.Any(
                item => item is not ExpressionGroupingSpecification
            ))
            {
                Add(node, "advanced_grouping", "Advanced grouping");
            }
            base.ExplicitVisit(node);
        }

        private void Add(
            TSqlFragment? fragment,
            string kind,
            string label,
            bool recursive = false,
            bool correlationResolved = true
        )
        {
            if (
                fragment is null
                || fragment.StartOffset < 0
                || fragment.FragmentLength <= 0
            )
            {
                return;
            }
            if (_items.Count >= MaxDocumentNodes)
            {
                ExceededNodeLimit = true;
                return;
            }
            _items.Add(new Candidate(
                fragment,
                kind,
                label,
                recursive,
                correlationResolved
            ));
        }

        public IReadOnlyList<QueryExpressionNodeV3> Build(
            QueryDocument? v2
        )
        {
            var unique = _items
                .GroupBy(item => (
                    item.Fragment.StartOffset,
                    item.Fragment.FragmentLength,
                    item.Kind
                ))
                .Select(group => group.First())
                .ToList();
            var identities = new Dictionary<Candidate, string>();
            foreach (var group in unique.GroupBy(StableBaseId))
            {
                var occurrence = 0;
                foreach (var item in group.OrderBy(
                    candidate => candidate.Fragment.StartOffset
                ))
                {
                    occurrence += 1;
                    identities[item] = $"{group.Key}-{occurrence}";
                }
            }
            var parents = ResolveParents(unique);
            var result = new List<QueryExpressionNodeV3>();
            foreach (var item in unique)
            {
                var parent = parents[item];
                var capability = Capability(item, parent is null, v2);
                result.Add(new QueryExpressionNodeV3(
                    identities[item],
                    parent is null ? null : identities[parent],
                    item.Kind,
                    item.Label,
                    parent is null ? "root" : identities[parent],
                    item.Recursive,
                    item.CorrelationResolved,
                    Span(item.Fragment),
                    capability
                ));
            }
            return result
                .OrderBy(item => item.Span.StartOffset)
                .ThenByDescending(item => item.Span.Length)
                .ToList();
        }

        private static Dictionary<Candidate, Candidate?> ResolveParents(
            IReadOnlyList<Candidate> items
        )
        {
            var parents = new Dictionary<Candidate, Candidate?>();
            var open = new List<Candidate>();
            foreach (
                var item in items
                    .OrderBy(candidate => candidate.Fragment.StartOffset)
                    .ThenByDescending(
                        candidate => candidate.Fragment.FragmentLength
                    )
                    .ThenBy(candidate => candidate.Kind, StringComparer.Ordinal)
            )
            {
                while (
                    open.Count > 0
                    && !StrictlyContains(open[^1], item)
                )
                {
                    open.RemoveAt(open.Count - 1);
                }
                parents[item] = open.Count == 0 ? null : open[^1];
                open.Add(item);
            }
            return parents;
        }

        private static bool StrictlyContains(
            Candidate parent,
            Candidate child
        )
        {
            var parentStart = parent.Fragment.StartOffset;
            var childStart = child.Fragment.StartOffset;
            return parent.Fragment.FragmentLength
                    > child.Fragment.FragmentLength
                && parentStart <= childStart
                && parentStart + parent.Fragment.FragmentLength
                    >= childStart + child.Fragment.FragmentLength;
        }

        private static VisualCapability Capability(
            Candidate item,
            bool isRoot,
            QueryDocument? v2
        )
        {
            if (
                isRoot
                && item.Kind is "query_root" or "query_specification"
                && v2?.SupportsVisualProjectionEdits == true
            )
            {
                return new VisualCapability(
                    "supported",
                    "supported",
                    new[]
                    {
                        "add_projection",
                        "apply_nolock"
                    },
                    "V2_MINIMAL_PATCH_SUPPORTED",
                    "Parser-owned root projection and NOLOCK patches are available.",
                    "statically_proven"
                );
            }
            if (item.Kind == "cte" && !item.Recursive)
            {
                return new VisualCapability(
                    "supported",
                    "supported",
                    new[] { "replace_cte_query" },
                    "CTE_TARGET_SPAN_SUPPORTED",
                    "The parser can replace only this non-recursive CTE query span; Apply and database validation remain required.",
                    "statically_proven"
                );
            }
            if (item.Kind == "query_specification")
            {
                return new VisualCapability(
                    "supported",
                    "supported",
                    new[] { "add_projection_scope" },
                    "QUERY_SCOPE_SELECT_SPAN_SUPPORTED",
                    "A validated scalar expression can be inserted into this exact SELECT scope.",
                    "statically_proven"
                );
            }
            if (item.Kind is "predicate_group" or "exists_subquery")
            {
                return new VisualCapability(
                    "supported",
                    "supported",
                    new[] { "replace_predicate" },
                    "PREDICATE_TARGET_SPAN_SUPPORTED",
                    "The parser can replace this exact Boolean predicate group and reparse the full query.",
                    "statically_proven"
                );
            }
            if (item.Kind is "case_expression" or "window_function")
            {
                return new VisualCapability(
                    "supported",
                    "supported",
                    new[] { "replace_scalar_expression" },
                    "SCALAR_TARGET_SPAN_SUPPORTED",
                    "The parser can replace this exact scalar expression and reparse the full query.",
                    "statically_proven"
                );
            }
            if (item.Kind == "derived_table")
            {
                return new VisualCapability(
                    "supported",
                    "supported",
                    new[] { "replace_derived_query" },
                    "DERIVED_TABLE_SPANS_SUPPORTED",
                    "The inner query can be patched independently; alias refactors remain source-locked until occurrence coverage is proven.",
                    "statically_proven"
                );
            }
            if (item.Kind == "set_expression")
            {
                return new VisualCapability(
                    "supported",
                    "supported",
                    new[] { "replace_set_expression" },
                    "SET_EXPRESSION_TARGET_SPAN_SUPPORTED",
                    "The exact set-expression span can be replaced by one read-only SELECT expression.",
                    "statically_proven"
                );
            }
            return new VisualCapability(
                "supported",
                "source_locked",
                Array.Empty<string>(),
                item.Recursive
                    ? "RECURSIVE_CTE_SOURCE_LOCKED"
                    : "STRUCTURAL_EDIT_NOT_PROVEN",
                "This construct is visible but no safe property-level patch is approved for this exact node.",
                "statically_proven"
            );
        }

        private string StableBaseId(Candidate item)
        {
            var fragment = item.Fragment;
            var text = _source.Substring(
                fragment.StartOffset,
                Math.Min(
                    fragment.FragmentLength,
                    _source.Length - fragment.StartOffset
                )
            );
            var normalized = string.Concat(
                text.Where(character => !char.IsWhiteSpace(character))
            ).ToLowerInvariant();
            var input = $"{item.Kind}\0{item.Label.ToLowerInvariant()}\0{normalized}";
            var digest = Convert.ToHexString(
                SHA256.HashData(Encoding.UTF8.GetBytes(input))
            ).ToLowerInvariant();
            return $"v3-{item.Kind}-{digest[..20]}";
        }

        private static bool IsRecursive(
            CommonTableExpression node,
            string name
        )
        {
            var visitor = new NamedReferenceVisitor(name);
            node.QueryExpression.Accept(visitor);
            return visitor.Found;
        }

        private static ParsedSpan Span(TSqlFragment fragment)
        {
            var endLine = fragment.StartLine;
            var endColumn = fragment.StartColumn;
            if (
                fragment.ScriptTokenStream is not null
                && fragment.LastTokenIndex >= 0
                && fragment.LastTokenIndex
                    < fragment.ScriptTokenStream.Count
            )
            {
                var token = fragment.ScriptTokenStream[
                    fragment.LastTokenIndex
                ];
                endLine = token.Line;
                endColumn = token.Column + (token.Text?.Length ?? 0);
            }
            return new ParsedSpan(
                fragment.StartLine,
                fragment.StartColumn,
                endLine,
                endColumn,
                fragment.StartOffset,
                fragment.FragmentLength
            );
        }

        private sealed class NamedReferenceVisitor : TSqlFragmentVisitor
        {
            private readonly string _name;
            public bool Found { get; private set; }

            public NamedReferenceVisitor(string name)
            {
                _name = name;
            }

            public override void ExplicitVisit(NamedTableReference node)
            {
                if (
                    node.SchemaObject.Identifiers.Count == 1
                    && string.Equals(
                        node.SchemaObject.BaseIdentifier.Value,
                        _name,
                        StringComparison.OrdinalIgnoreCase
                    )
                )
                {
                    Found = true;
                }
                base.ExplicitVisit(node);
            }
        }
    }
}
