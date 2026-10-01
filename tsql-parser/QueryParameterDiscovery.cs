using Microsoft.SqlServer.TransactSql.ScriptDom;

internal static class ParameterDiscovery
{
    public const int MaxDefinitions = 256;
    public const int MaxOccurrences = 1_000;

    public static IReadOnlyList<QueryParameterReference> Discover(
        string source,
        TSqlScript script,
        List<QueryDocumentDiagnostic> diagnostics
    )
    {
        var declarations = new DeclaredVariableVisitor();
        script.Accept(declarations);

        var occurrences = new OccurrenceRegistry(source);
        script.Accept(new ReferenceVisitor(occurrences));
        script.Accept(new ContextVisitor(occurrences));

        var ordered = occurrences.Items.Values
            .OrderBy(item => item.Fragment.StartOffset)
            .ToList();
        var external = ordered
            .Where(item => !declarations.Names.Contains(CanonicalName(item.Name)))
            .ToList();
        var externalDefinitionCount = external
            .Select(item => CanonicalName(item.Name))
            .Distinct()
            .Count();
        var referenceCount = ordered
            .Select(item => CanonicalName(item.Name))
            .Distinct()
            .Count();
        if (externalDefinitionCount > MaxDefinitions)
        {
            diagnostics.Add(new QueryDocumentDiagnostic(
                "QUERY_PARAMETER_LIMIT_EXCEEDED",
                "error",
                true,
                $"A query can reference at most {MaxDefinitions} external parameters.",
                "Remove parameters or split the query into smaller reusable queries."
            ));
        }
        else if (referenceCount > MaxDefinitions)
        {
            diagnostics.Add(new QueryDocumentDiagnostic(
                "QUERY_PARAMETER_REFERENCE_LIMIT_EXCEEDED",
                "error",
                true,
                $"Discovery can return at most {MaxDefinitions} variable references.",
                "Remove declared variables or split the source before discovery."
            ));
        }
        if (external.Count > MaxOccurrences)
        {
            diagnostics.Add(new QueryDocumentDiagnostic(
                "QUERY_PARAMETER_OCCURRENCE_LIMIT_EXCEEDED",
                "error",
                true,
                $"A query can contain at most {MaxOccurrences} external parameter occurrences.",
                "Reduce repeated parameter references or split the query."
            ));
        }
        else if (ordered.Count > MaxOccurrences)
        {
            diagnostics.Add(new QueryDocumentDiagnostic(
                "QUERY_PARAMETER_REFERENCE_OCCURRENCE_LIMIT_EXCEEDED",
                "error",
                true,
                $"Discovery can return at most {MaxOccurrences} variable occurrences.",
                "Reduce declared-variable references or split the source."
            ));
        }

        var bounded = ordered.Take(MaxOccurrences).ToList();
        var globalOrdinals = bounded
            .Select((item, index) => (item.Fragment.StartOffset, Ordinal: index))
            .ToDictionary(item => item.StartOffset, item => item.Ordinal);
        var references = new List<QueryParameterReference>();
        foreach (var group in bounded.GroupBy(
            item => CanonicalName(item.Name),
            StringComparer.Ordinal
        ))
        {
            var items = group.OrderBy(item => item.Fragment.StartOffset).ToList();
            var isExternal = !declarations.Names.Contains(group.Key);
            var occurrenceModels = items.Select(item => new QueryParameterOccurrence(
                globalOrdinals[item.Fragment.StartOffset],
                SpanHelper.From(source, item.Fragment),
                item.Context,
                item.AllowedContext
            )).ToList();
            var allowed = items.All(item => item.AllowedContext);
            references.Add(new QueryParameterReference(
                items[0].Name,
                group.Key,
                occurrenceModels,
                items.Select(item => item.Context).ToList(),
                isExternal,
                allowed
            ));

            if (isExternal)
            {
                foreach (var item in items.Where(item => !item.AllowedContext))
                {
                    diagnostics.Add(new QueryDocumentDiagnostic(
                        "QUERY_PARAMETER_CONTEXT_UNSUPPORTED",
                        "error",
                        true,
                        $"Parameter {item.Name} is used in the unsupported {item.Context} context.",
                        "Use parameters only as scalar values; identifiers, table references, and assignment targets cannot be parameterized.",
                        SpanHelper.From(source, item.Fragment)
                    ));
                }
            }
        }
        return references
            .OrderBy(item => item.Occurrences[0].Ordinal)
            .Take(MaxDefinitions)
            .ToList();
    }

    private static string CanonicalName(string name) =>
        name.Trim().TrimStart('@').ToLowerInvariant();

    private sealed class DeclaredVariableVisitor : TSqlFragmentVisitor
    {
        public HashSet<string> Names { get; } = new(StringComparer.Ordinal);

        public override void ExplicitVisit(DeclareVariableElement node)
        {
            Names.Add(CanonicalName(node.VariableName.Value));
            base.ExplicitVisit(node);
        }

        public override void ExplicitVisit(DeclareTableVariableBody node)
        {
            Names.Add(CanonicalName(node.VariableName.Value));
            base.ExplicitVisit(node);
        }

        public override void ExplicitVisit(ProcedureParameter node)
        {
            Names.Add(CanonicalName(node.VariableName.Value));
            base.ExplicitVisit(node);
        }
    }

    private sealed record RawOccurrence(
        string Name,
        TSqlFragment Fragment,
        string Context,
        bool AllowedContext,
        int Priority
    );

    private sealed class OccurrenceRegistry
    {
        public string Source { get; }
        public Dictionary<int, RawOccurrence> Items { get; } = new();

        public OccurrenceRegistry(string source) => Source = source;

        public void Add(
            VariableReference? variable,
            string context,
            bool allowedContext,
            int priority
        )
        {
            if (variable is null || string.IsNullOrWhiteSpace(variable.Name)) return;
            if (!Items.TryGetValue(variable.StartOffset, out var existing)
                || priority > existing.Priority)
            {
                Items[variable.StartOffset] = new RawOccurrence(
                    variable.Name,
                    variable,
                    context,
                    allowedContext,
                    priority
                );
            }
        }
    }

    private sealed class ReferenceVisitor : TSqlFragmentVisitor
    {
        private readonly OccurrenceRegistry _registry;

        public ReferenceVisitor(OccurrenceRegistry registry) => _registry = registry;

        public override void ExplicitVisit(VariableReference node)
        {
            _registry.Add(node, "scalar_expression", true, 0);
            base.ExplicitVisit(node);
        }
    }

    private sealed class ContextVisitor : TSqlFragmentVisitor
    {
        private readonly OccurrenceRegistry _registry;

        public ContextVisitor(OccurrenceRegistry registry) => _registry = registry;

        public override void ExplicitVisit(SelectScalarExpression node)
        {
            Mark(node.Expression, "projection", true, 10);
            base.ExplicitVisit(node);
        }

        public override void ExplicitVisit(BooleanComparisonExpression node)
        {
            Mark(node.FirstExpression, "predicate", true, 20);
            Mark(node.SecondExpression, "predicate", true, 20);
            base.ExplicitVisit(node);
        }

        public override void ExplicitVisit(ExpressionWithSortOrder node)
        {
            Mark(node.Expression, "order_by", true, 30);
            base.ExplicitVisit(node);
        }

        public override void ExplicitVisit(TopRowFilter node)
        {
            Mark(node.Expression, "top", true, 40);
            base.ExplicitVisit(node);
        }

        public override void ExplicitVisit(OffsetClause node)
        {
            Mark(node.OffsetExpression, "offset_fetch", true, 40);
            Mark(node.FetchExpression, "offset_fetch", true, 40);
            base.ExplicitVisit(node);
        }

        public override void ExplicitVisit(InPredicate node)
        {
            foreach (var value in node.Values)
                Mark(value, "in_list", true, 50);
            base.ExplicitVisit(node);
        }

        public override void ExplicitVisit(VariableTableReference node)
        {
            _registry.Add(node.Variable, "table_reference", false, 100);
            base.ExplicitVisit(node);
        }

        public override void ExplicitVisit(SelectSetVariable node)
        {
            _registry.Add(node.Variable, "assignment_target", false, 100);
            base.ExplicitVisit(node);
        }

        public override void ExplicitVisit(SetVariableStatement node)
        {
            _registry.Add(node.Variable, "assignment_target", false, 100);
            base.ExplicitVisit(node);
        }

        private void Mark(
            TSqlFragment? fragment,
            string context,
            bool allowedContext,
            int priority
        )
        {
            if (fragment is null) return;
            fragment.Accept(new ContextMarker(_registry, context, allowedContext, priority));
        }
    }

    private sealed class ContextMarker : TSqlFragmentVisitor
    {
        private readonly OccurrenceRegistry _registry;
        private readonly string _context;
        private readonly bool _allowedContext;
        private readonly int _priority;

        public ContextMarker(
            OccurrenceRegistry registry,
            string context,
            bool allowedContext,
            int priority
        )
        {
            _registry = registry;
            _context = context;
            _allowedContext = allowedContext;
            _priority = priority;
        }

        public override void ExplicitVisit(VariableReference node)
        {
            _registry.Add(node, _context, _allowedContext, _priority);
            base.ExplicitVisit(node);
        }
    }
}
