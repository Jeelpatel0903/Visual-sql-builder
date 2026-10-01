using Microsoft.SqlServer.TransactSql.ScriptDom;

internal static class PerformanceSignalDiscovery
{
    private const int MaxSignals = 100;

    public static IReadOnlyList<QueryPerformanceSignal> Discover(
        string source,
        TSqlScript script,
        List<QueryDocumentDiagnostic> diagnostics
    )
    {
        var visitor = new Visitor(source);
        script.Accept(visitor);
        if (visitor.Truncated)
        {
            diagnostics.Add(new QueryDocumentDiagnostic(
                "QUERY_PERFORMANCE_SIGNAL_LIMIT_EXCEEDED",
                "warning",
                false,
                $"Static performance signals are limited to {MaxSignals}.",
                "Review the first signals or simplify the query before analysis."
            ));
        }
        return visitor.Signals;
    }

    private sealed class Visitor : TSqlFragmentVisitor
    {
        private readonly string _source;
        public List<QueryPerformanceSignal> Signals { get; } = new();
        public bool Truncated { get; private set; }

        public Visitor(string source) => _source = source;

        public override void ExplicitVisit(LikePredicate node)
        {
            if (
                node.FirstExpression is ColumnReferenceExpression
                && node.SecondExpression is StringLiteral pattern
                && HasLeadingWildcard(pattern.Value, node.EscapeExpression)
            )
            {
                Add(new QueryPerformanceSignal(
                    "LEADING_WILDCARD_LITERAL",
                    "warning",
                    "A column LIKE predicate starts with a literal wildcard, so an ordinary B-tree prefix seek may be unavailable.",
                    "Keep contains/suffix semantics when required; otherwise review whether a prefix-search pattern is valid.",
                    SpanHelper.From(_source, node),
                    new[]
                    {
                        "Static structure does not prove the chosen execution plan or index availability.",
                        "Changing the pattern can change query meaning."
                    }
                ));
            }
            base.ExplicitVisit(node);
        }

        public override void ExplicitVisit(UnqualifiedJoin node)
        {
            if (
                node.UnqualifiedJoinType
                == Microsoft.SqlServer.TransactSql.ScriptDom.UnqualifiedJoinType.CrossJoin
            )
            {
                Add(new QueryPerformanceSignal(
                    "CROSS_JOIN",
                    "warning",
                    "A cross join can require work proportional to every left/right row combination before later filtering.",
                    "Confirm that a Cartesian product is intended; add a relationship predicate only when it preserves query meaning.",
                    SpanHelper.From(_source, node),
                    new[]
                    {
                        "Static structure does not observe source row counts or the chosen execution plan."
                    }
                ));
            }
            base.ExplicitVisit(node);
        }

        private void Add(QueryPerformanceSignal signal)
        {
            if (Signals.Count < MaxSignals)
                Signals.Add(signal);
            else
                Truncated = true;
        }

        private static bool HasLeadingWildcard(
            string value,
            ScalarExpression? escapeExpression
        )
        {
            if (string.IsNullOrEmpty(value))
                return false;
            if (escapeExpression is not null)
            {
                if (
                    escapeExpression is not StringLiteral escape
                    || string.IsNullOrEmpty(escape.Value)
                )
                    return false;
                if (value.StartsWith(escape.Value, StringComparison.Ordinal))
                    return false;
            }
            return value[0] is '%' or '_' or '[';
        }
    }
}
