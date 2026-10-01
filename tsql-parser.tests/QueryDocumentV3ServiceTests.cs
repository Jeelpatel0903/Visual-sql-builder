using Xunit;

public sealed class QueryDocumentV3ServiceTests
{
    private readonly QueryDocumentV3Service _service =
        new(new QueryDocumentService());

    [Fact]
    public void RepresentsComplexStructureWithNodeOwnedEditCapabilities()
    {
        const string sql = """
            WITH recent AS (
                SELECT Id, CustomerId, ROW_NUMBER() OVER (
                    PARTITION BY CustomerId ORDER BY CreatedAt DESC
                ) AS rn
                FROM dbo.Orders
            )
            SELECT CASE WHEN r.rn = 1 THEN r.Id END AS LatestId
            FROM (SELECT * FROM recent) AS r
            WHERE EXISTS (SELECT 1 FROM dbo.Customers c WHERE c.Id = r.CustomerId)
              AND (r.rn = 1 OR r.rn IS NULL)
            UNION ALL
            SELECT NULL FROM dbo.Archive;
            """;

        var parsed = _service.Parse(new QueryV3ParseRequest(
            sql,
            ConsistencyMode: "exact"
        ));

        Assert.True(parsed.Success);
        Assert.NotNull(parsed.Document);
        Assert.Contains(parsed.Document!.Nodes, item => item.Kind == "cte");
        Assert.Contains(parsed.Document.Nodes, item => item.Kind == "derived_table");
        Assert.Contains(parsed.Document.Nodes, item => item.Kind == "exists_subquery");
        Assert.Contains(parsed.Document.Nodes, item => item.Kind == "set_expression");
        Assert.Contains(parsed.Document.Nodes, item => item.Kind == "predicate_group");
        Assert.Contains(parsed.Document.Nodes, item => item.Kind == "case_expression");
        Assert.Contains(parsed.Document.Nodes, item => item.Kind == "window_function");
        Assert.Contains(
            parsed.Document.Nodes,
            item => item.Kind == "predicate_group"
                && item.Capability.Operations.Contains("replace_predicate")
        );
        Assert.Contains(
            parsed.Document.Nodes,
            item => item.Kind == "cte"
                && item.Capability.Operations.Contains("replace_cte_query")
        );
        Assert.Contains(
            parsed.Document.Nodes,
            item => item.Kind == "derived_table"
                && item.Capability.Operations.Contains("replace_derived_query")
                && !item.Capability.Operations.Contains("rename_alias")
        );
    }

    [Fact]
    public void RecursiveCteIsVisibleAndSourceLocked()
    {
        const string sql = """
            WITH numbers AS (
                SELECT 1 AS n
                UNION ALL
                SELECT n + 1 FROM numbers WHERE n < 10
            )
            SELECT n FROM numbers;
            """;

        var parsed = _service.Parse(new QueryV3ParseRequest(
            sql,
            ConsistencyMode: "exact"
        ));

        var cte = Assert.Single(
            parsed.Document!.Nodes,
            item => item.Kind == "cte"
        );
        Assert.True(cte.Recursive);
        Assert.Equal("source_locked", cte.Capability.Edit);
        Assert.Equal(
            "RECURSIVE_CTE_SOURCE_LOCKED",
            cte.Capability.ReasonCode
        );
    }

    [Fact]
    public void AppliesOnlyAdvertisedRootMinimalPatchAndReparses()
    {
        const string sql = "SELECT o.Id FROM dbo.Orders o;";
        var parsed = _service.Parse(new QueryV3ParseRequest(
            sql,
            ConsistencyMode: "exact"
        ));
        var root = Assert.Single(
            parsed.Document!.Nodes,
            item => item.Kind == "query_root"
        );

        var edited = _service.Edit(new QueryV3EditRequest(
            sql,
            parsed.SourceHash,
            QueryDocumentV3Service.DocumentVersion,
            QueryDocumentV3Service.AnalyzerVersion,
            root.Id,
            new QueryEditOperation("add_projection", "o.CreatedAt"),
            ConsistencyMode: "exact"
        ));

        Assert.True(edited.Success);
        Assert.True(edited.IntendedAstDeltaProven);
        Assert.Contains("o.CreatedAt", edited.Source);
        Assert.Single(edited.ChangedRanges);
        Assert.Equal(
            "parser_owned_minimal_patch_reparsed",
            edited.EquivalenceStatus
        );
    }

    [Fact]
    public void StaleOrSourceLockedEditFailsWithoutChangingSource()
    {
        const string sql = "SELECT Id FROM dbo.Orders WHERE Id = 1 OR Id = 2;";
        var parsed = _service.Parse(new QueryV3ParseRequest(
            sql,
            ConsistencyMode: "exact"
        ));
        var predicate = Assert.Single(
            parsed.Document!.Nodes,
            item => item.Kind == "predicate_group"
        );
        var edited = _service.Edit(new QueryV3EditRequest(
            sql,
            "0".PadLeft(64, '0'),
            QueryDocumentV3Service.DocumentVersion,
            QueryDocumentV3Service.AnalyzerVersion,
            predicate.Id,
            new QueryEditOperation("remove_projection", ProjectionId: "x"),
            ConsistencyMode: "exact"
        ));

        Assert.False(edited.Success);
        Assert.Equal(sql, edited.Source);
        Assert.Empty(edited.ChangedRanges);
        Assert.Contains(
            edited.Diagnostics,
            item => item.Code == "V3_SOURCE_CHANGED"
        );
    }

    [Fact]
    public void PredicateSpanEditPreservesUnrelatedSourceAndReparses()
    {
        const string sql = """
            SELECT CASE WHEN o.Id > 0 THEN o.Id ELSE 0 END AS Value /* keep */
            FROM dbo.Orders AS o
            WHERE (o.Id = 1 OR o.Id = 2) AND o.Name = N'unchanged';
            """;
        var parsed = _service.Parse(new QueryV3ParseRequest(
            sql,
            ConsistencyMode: "exact"
        ));
        var predicate = Assert.Single(
            parsed.Document!.Nodes,
            item => item.Kind == "predicate_group"
                && item.Label == "Or"
        );
        var edited = _service.Edit(new QueryV3EditRequest(
            sql,
            parsed.SourceHash,
            QueryDocumentV3Service.DocumentVersion,
            QueryDocumentV3Service.AnalyzerVersion,
            predicate.Id,
            new QueryEditOperation(
                "replace_predicate",
                "o.Id = 3 OR o.Id = 4"
            ),
            ConsistencyMode: "exact"
        ));

        Assert.True(edited.Success);
        Assert.True(edited.IntendedAstDeltaProven);
        Assert.Equal("parser_owned_target_span_reparsed", edited.EquivalenceStatus);
        Assert.Contains("/* keep */", edited.Source);
        Assert.Contains("o.Name = N'unchanged'", edited.Source);
        Assert.Contains("(o.Id = 3 OR o.Id = 4)", edited.Source);
        Assert.Single(edited.ChangedRanges);
    }

    [Fact]
    public void InvalidPropertyEditDoesNotChangeExactSource()
    {
        const string sql =
            "SELECT Id FROM dbo.Orders WHERE Id = 1 OR Id = 2;";
        var parsed = _service.Parse(new QueryV3ParseRequest(
            sql,
            ConsistencyMode: "exact"
        ));
        var predicate = Assert.Single(
            parsed.Document!.Nodes,
            item => item.Kind == "predicate_group"
        );
        var edited = _service.Edit(new QueryV3EditRequest(
            sql,
            parsed.SourceHash,
            QueryDocumentV3Service.DocumentVersion,
            QueryDocumentV3Service.AnalyzerVersion,
            predicate.Id,
            new QueryEditOperation("replace_predicate", "DROP TABLE dbo.X"),
            ConsistencyMode: "exact"
        ));

        Assert.False(edited.Success);
        Assert.Equal(sql, edited.Source);
        Assert.Empty(edited.ChangedRanges);
        Assert.Contains(
            edited.Diagnostics,
            item => item.Code == "V3_EXPRESSION_INVALID"
        );
    }

    [Fact]
    public void SemanticNodeIdsIgnoreLeadingWhitespaceOffsets()
    {
        const string sql =
            "SELECT CASE WHEN Id > 0 THEN Id END FROM dbo.Orders;";
        var first = _service.Parse(new QueryV3ParseRequest(
            sql,
            ConsistencyMode: "exact"
        ));
        var second = _service.Parse(new QueryV3ParseRequest(
            "\r\n    " + sql,
            ConsistencyMode: "exact"
        ));
        var firstCase = Assert.Single(
            first.Document!.Nodes,
            item => item.Kind == "case_expression"
        );
        var secondCase = Assert.Single(
            second.Document!.Nodes,
            item => item.Kind == "case_expression"
        );
        Assert.Equal(firstCase.Id, secondCase.Id);
        Assert.NotEqual(
            firstCase.Span.StartOffset,
            secondCase.Span.StartOffset
        );
    }

    [Fact]
    public void RejectsExcessiveNestingBeforeBuildingAVisualDocument()
    {
        var sql = "SELECT "
            + new string('(', QueryDocumentV3Service.MaxSyntacticNesting + 1)
            + "1"
            + new string(')', QueryDocumentV3Service.MaxSyntacticNesting + 1)
            + ";";

        var parsed = _service.Parse(new QueryV3ParseRequest(
            sql,
            ConsistencyMode: "exact"
        ));

        Assert.False(parsed.Success);
        Assert.NotNull(parsed.Document);
        Assert.False(parsed.Document!.Lossless);
        Assert.Empty(parsed.Document.Nodes);
        Assert.Contains(
            parsed.Diagnostics,
            item => item.Code == "V3_SOURCE_NESTING_LIMIT"
        );
    }

    [Fact]
    public void RejectsExcessiveLexicalComplexityWithoutTruncation()
    {
        var sql = "SELECT "
            + string.Join(
                ",",
                Enumerable.Repeat(
                    "a",
                    QueryDocumentV3Service.MaxLexicalTokens / 2 + 1
                )
            )
            + ";";

        var parsed = _service.Parse(new QueryV3ParseRequest(
            sql,
            ConsistencyMode: "exact"
        ));

        Assert.False(parsed.Success);
        Assert.NotNull(parsed.Document);
        Assert.False(parsed.Document!.Lossless);
        Assert.Empty(parsed.Document.Nodes);
        Assert.Contains(
            parsed.Diagnostics,
            item => item.Code == "V3_SOURCE_COMPLEXITY_LIMIT"
        );
    }

    [Fact]
    public void RejectsLongOperatorChainsBeforeRecursiveAstTraversal()
    {
        var sql = "SELECT 1"
            + string.Concat(
                Enumerable.Repeat(
                    " + 1",
                    QueryDocumentV3Service.MaxExpressionOperators + 1
                )
            )
            + ";";

        var parsed = _service.Parse(new QueryV3ParseRequest(
            sql,
            ConsistencyMode: "exact"
        ));

        Assert.False(parsed.Success);
        Assert.Contains(
            parsed.Diagnostics,
            item => item.Code == "V3_SOURCE_OPERATOR_LIMIT"
        );
    }

    [Fact]
    public void BoundScannerIgnoresQuotedAndCommentedDelimiters()
    {
        var ignored = new string(
            '(',
            QueryDocumentV3Service.MaxSyntacticNesting + 1
        );
        var sql = $"""
            SELECT N'{ignored}' AS [((((value]]name], 1 /* {ignored} */;
            """;

        var parsed = _service.Parse(new QueryV3ParseRequest(
            sql,
            ConsistencyMode: "exact"
        ));

        Assert.True(parsed.Success);
        Assert.True(parsed.Document!.Lossless);
    }
}
