using Xunit;

public sealed class QueryDocumentServiceTests
{
    private readonly QueryDocumentService _service = new();

    [Fact]
    public void ParsesReadOnlyJoinWithoutRewritingAndRequiresNolock()
    {
        const string sql = "-- preserve this comment\r\nSELECT o.Id, UPPER(c.Name) AS CustomerName\r\nFROM dbo.Orders AS o\r\nLEFT JOIN dbo.Customers AS c ON c.Id = o.CustomerId AND c.TenantId = o.TenantId;";

        var parsed = _service.Parse(new QueryParseRequest(sql));

        Assert.True(parsed.Success);
        Assert.Equal(QueryDocumentService.Hash(sql), parsed.SourceHash);
        Assert.NotNull(parsed.Document);
        Assert.True(parsed.Document!.ReadOnly);
        Assert.Equal(2, parsed.Document.Nodes.Count);
        Assert.Equal(2, parsed.Document.Projections.Count);
        var join = Assert.Single(parsed.Document.Joins);
        Assert.Equal("LEFT", join.JoinType);
        Assert.Equal("CustomerId", join.SourceColumn);
        Assert.Equal("Id", join.TargetColumn);
        Assert.Equal(2, join.Predicates.Count);
        Assert.Equal("CustomerId", join.Predicates[0].SourceColumn);
        Assert.Equal("TenantId", join.Predicates[1].SourceColumn);
        Assert.Contains(parsed.Diagnostics, item => item.Code == "JOIN_NOLOCK_REQUIRED" && item.Blocking);
    }

    [Fact]
    public void AppliesNolockOnlyToJoinedNamedSourcesAndPreservesOtherText()
    {
        const string sql = "SELECT o.Id\nFROM dbo.Orders o\nINNER JOIN dbo.Customers c WITH (INDEX(IX_Customers_Id)) ON c.Id = o.CustomerId\nLEFT JOIN dbo.Addresses a ON a.CustomerId = c.Id;";
        var hash = QueryDocumentService.Hash(sql);

        var edited = _service.Edit(new QueryEditRequest(
            sql,
            hash,
            new QueryEditOperation("apply_nolock")
        ));

        Assert.True(edited.Success);
        Assert.Contains("dbo.Orders o\n", edited.Source);
        Assert.Contains("dbo.Customers c WITH (INDEX(IX_Customers_Id), NOLOCK)", edited.Source);
        Assert.Contains("dbo.Addresses a WITH (NOLOCK)", edited.Source);
        Assert.DoesNotContain(edited.Diagnostics, item => item.Code == "JOIN_NOLOCK_REQUIRED");
        Assert.Equal(2, edited.ChangedRanges.Count);
    }

    [Fact]
    public void RejectsObjectDefinitionsInQueryBuilderEdits()
    {
        const string sql = "CREATE VIEW dbo.v AS WITH x AS (SELECT Id FROM dbo.Source) SELECT o.Id FROM dbo.Orders o LEFT JOIN dbo.Customers c ON c.Id = o.CustomerId LEFT JOIN x ON x.Id = o.Id;";
        var edited = _service.Edit(new QueryEditRequest(
            sql,
            QueryDocumentService.Hash(sql),
            new QueryEditOperation("apply_nolock")
        ));

        Assert.False(edited.Success);
        Assert.NotNull(edited.Document);
        Assert.False(edited.Document!.ReadOnly);
        Assert.Equal(sql, edited.Source);
        Assert.Contains(edited.Diagnostics, item => item.Code == "READ_ONLY_SELECT_REQUIRED");
        Assert.Empty(edited.ChangedRanges);
    }

    [Fact]
    public void AddsProjectionWithAMinimalSourcePatch()
    {
        const string sql = "SELECT o.Id\r\nFROM dbo.Orders AS o; -- trailing";
        var edited = _service.Edit(new QueryEditRequest(
            sql,
            QueryDocumentService.Hash(sql),
            new QueryEditOperation("add_projection", "o.OrderDate", "OrderedAt"),
            ConsistencyMode: "exact"
        ));

        Assert.True(edited.Success);
        Assert.Equal(
            "SELECT o.Id,\r\n    o.OrderDate AS [OrderedAt]\r\nFROM dbo.Orders AS o; -- trailing",
            edited.Source
        );
        Assert.Single(edited.ChangedRanges);
        Assert.Equal(2, edited.Document!.Projections.Count);
    }

    [Fact]
    public void AddsMultipleProjectionsAtomicallyWithOneSourcePatch()
    {
        const string sql = "SELECT o.Id\r\nFROM dbo.Orders AS o;";
        var edited = _service.Edit(new QueryEditRequest(
            sql,
            QueryDocumentService.Hash(sql),
            new QueryEditOperation(
                "add_projections",
                Expressions: new[] { "o.OrderDate", "o.Total", "o.OrderDate" }
            ),
            ConsistencyMode: "exact"
        ));

        Assert.True(edited.Success);
        Assert.Equal(
            "SELECT o.Id,\r\n    o.OrderDate,\r\n    o.Total\r\nFROM dbo.Orders AS o;",
            edited.Source
        );
        Assert.Single(edited.ChangedRanges);
        Assert.Equal(3, edited.Document!.Projections.Count);
    }

    [Fact]
    public void SupportsTheSqlServerSelectColumnBoundaryForVisualProjectionEdits()
    {
        const string sql = "SELECT o.Id\nFROM dbo.Orders AS o;";
        var expressions = Enumerable.Range(1, QueryDocumentService.MaxSelectColumns - 1)
            .Select(index => $"o.Column{index:0000}")
            .ToArray();

        var edited = _service.Edit(new QueryEditRequest(
            sql,
            QueryDocumentService.Hash(sql),
            new QueryEditOperation("add_projections", Expressions: expressions),
            ConsistencyMode: "exact"
        ));

        Assert.True(edited.Success);
        Assert.Equal(QueryDocumentService.MaxSelectColumns, edited.Document!.Projections.Count);
        Assert.Contains("o.Column4095", edited.Source);
    }

    [Fact]
    public void RejectsAVisualEditThatWouldExceedTheSqlServerSelectColumnBoundary()
    {
        const string sql = "SELECT o.Id\nFROM dbo.Orders AS o;";
        var expressions = Enumerable.Range(1, QueryDocumentService.MaxSelectColumns)
            .Select(index => $"o.Column{index:0000}")
            .ToArray();

        var edited = _service.Edit(new QueryEditRequest(
            sql,
            QueryDocumentService.Hash(sql),
            new QueryEditOperation("add_projections", Expressions: expressions),
            ConsistencyMode: "exact"
        ));

        Assert.False(edited.Success);
        Assert.Equal(sql, edited.Source);
        Assert.Contains(edited.Diagnostics, item => item.Code == "TOO_MANY_EXPRESSIONS");
    }

    [Theory]
    [InlineData("SELECT * INTO dbo.Copy FROM dbo.Source;")]
    [InlineData("SELECT 1; DELETE FROM dbo.Source;")]
    [InlineData("WITH x AS (SELECT 1 AS Id) DELETE FROM dbo.Source;")]
    [InlineData("EXEC dbo.usp_DoWork;")]
    public void BlocksAnythingOutsideOneReadOnlySelect(string sql)
    {
        var parsed = _service.Parse(new QueryParseRequest(sql, ConsistencyMode: "exact"));

        Assert.False(parsed.Success);
        Assert.NotNull(parsed.Document);
        Assert.False(parsed.Document!.ReadOnly);
        Assert.Contains(parsed.Diagnostics, item => item.Blocking);
    }

    [Theory]
    [InlineData("SELECT NEXT VALUE FOR dbo.OrderSequence;")]
    [InlineData("SELECT * FROM RemoteServer.Sales.dbo.Orders;")]
    public void BlocksSelectFormsThatCanMutateOrLeaveTheApprovedServer(string sql)
    {
        var parsed = _service.Parse(new QueryParseRequest(sql, ConsistencyMode: "exact"));

        Assert.False(parsed.Success);
        Assert.False(parsed.Document!.ReadOnly);
        Assert.Contains(parsed.Diagnostics, item => item.Blocking);
    }

    [Fact]
    public void PreservesThreePartSourceDatabaseForCallerScopeValidation()
    {
        var parsed = _service.Parse(new QueryParseRequest(
            "SELECT o.Id FROM OtherDb.dbo.Orders AS o;",
            ConsistencyMode: "exact"
        ));

        var source = Assert.Single(parsed.Document!.Nodes);
        Assert.Equal("OtherDb", source.Database);
        Assert.Equal("dbo", source.Schema);
        Assert.Equal("Orders", source.Table);
    }

    [Fact]
    public void EnforcesNolockAcrossSetBranchesAndNestedQueries()
    {
        const string sql = "SELECT a.Id FROM dbo.A a UNION ALL SELECT b.Id FROM dbo.B b JOIN dbo.C c ON c.Id = b.Id WHERE EXISTS (SELECT 1 FROM dbo.D d JOIN dbo.E e ON e.Id = d.Id);";

        var parsed = _service.Parse(new QueryParseRequest(sql));

        Assert.Equal(2, parsed.Diagnostics.Count(item => item.Code == "JOIN_NOLOCK_REQUIRED"));
    }

    [Fact]
    public void DoesNotRequireNolockOnAJoinedCteReference()
    {
        const string sql = "WITH cte AS (SELECT Id FROM dbo.A) SELECT a.Id FROM dbo.A a JOIN cte c ON c.Id = a.Id;";

        var parsed = _service.Parse(new QueryParseRequest(sql));

        Assert.DoesNotContain(parsed.Diagnostics, item => item.Code == "JOIN_NOLOCK_REQUIRED");
    }

    [Fact]
    public void RejectsProjectionTextThatContainsAnotherClauseOrStatement()
    {
        const string sql = "SELECT a.Id FROM dbo.A a;";

        var edited = _service.Edit(new QueryEditRequest(
            sql,
            QueryDocumentService.Hash(sql),
            new QueryEditOperation("add_projection", "1; DELETE FROM dbo.A"),
            ConsistencyMode: "exact"
        ));

        Assert.False(edited.Success);
        Assert.Equal(sql, edited.Source);
        Assert.Contains(edited.Diagnostics, item => item.Code == "INVALID_EXPRESSION");
    }

    [Fact]
    public void RejectsStaleEditsAndSetOperationProjectionChanges()
    {
        const string sql = "SELECT Id FROM dbo.A UNION ALL SELECT Id FROM dbo.B;";
        var stale = _service.Edit(new QueryEditRequest(
            sql,
            "not-the-current-hash",
            new QueryEditOperation("add_projection", "Name"),
            ConsistencyMode: "exact"
        ));
        Assert.False(stale.Success);
        Assert.Contains(stale.Diagnostics, item => item.Code == "SOURCE_CHANGED");

        var setEdit = _service.Edit(new QueryEditRequest(
            sql,
            QueryDocumentService.Hash(sql),
            new QueryEditOperation("add_projection", "Name"),
            ConsistencyMode: "exact"
        ));
        Assert.False(setEdit.Success);
        Assert.Contains(setEdit.Diagnostics, item => item.Code == "SET_PROJECTION_REQUIRES_ALL_BRANCHES");
        Assert.Equal(sql, setEdit.Source);
    }

    [Fact]
    public void ExactModeBlocksQueriesThatStillContainNolock()
    {
        const string sql = "SELECT a.Id FROM dbo.A a WITH (NOLOCK);";

        var parsed = _service.Parse(new QueryParseRequest(sql, ConsistencyMode: "exact"));

        Assert.True(parsed.Success);
        Assert.Contains(parsed.Diagnostics, item =>
            item.Code == "EXACT_MODE_NOLOCK_PRESENT" && item.Blocking
        );
    }

    [Fact]
    public void RemovesAnImportedProjectionWithoutReformattingTheQuery()
    {
        const string sql = "SELECT o.Id,\r\n    o.OrderDate,\r\n    o.Total AS Amount\r\nFROM dbo.Orders o;";
        var parsed = _service.Parse(new QueryParseRequest(sql, ConsistencyMode: "exact"));
        var projectionId = parsed.Document!.Projections[1].Id;

        var edited = _service.Edit(new QueryEditRequest(
            sql,
            parsed.SourceHash,
            new QueryEditOperation("remove_projection", ProjectionId: projectionId),
            ConsistencyMode: "exact"
        ));

        Assert.True(edited.Success);
        Assert.Equal(
            "SELECT o.Id,\r\n    \r\n    o.Total AS Amount\r\nFROM dbo.Orders o;",
            edited.Source
        );
        Assert.DoesNotContain("OrderDate", edited.Source);
        Assert.Equal(2, edited.Document!.Projections.Count);
    }

    [Fact]
    public void RemovesMultipleImportedProjectionsAtomically()
    {
        const string sql = "SELECT o.Id,\r\n    o.OrderDate,\r\n    o.Total,\r\n    o.Status\r\nFROM dbo.Orders o;";
        var parsed = _service.Parse(new QueryParseRequest(sql, ConsistencyMode: "exact"));
        var ids = new[] { parsed.Document!.Projections[1].Id, parsed.Document.Projections[2].Id };

        var edited = _service.Edit(new QueryEditRequest(
            sql,
            parsed.SourceHash,
            new QueryEditOperation("remove_projections", ProjectionIds: ids),
            ConsistencyMode: "exact"
        ));

        Assert.True(edited.Success);
        Assert.DoesNotContain("OrderDate", edited.Source);
        Assert.DoesNotContain("Total", edited.Source);
        Assert.Equal(2, edited.Document!.Projections.Count);
    }

    [Fact]
    public void RejectsRemovingEveryProjectionWithoutChangingSource()
    {
        const string sql = "SELECT o.Id, o.OrderDate FROM dbo.Orders o;";
        var parsed = _service.Parse(new QueryParseRequest(sql, ConsistencyMode: "exact"));
        var ids = parsed.Document!.Projections.Select(item => item.Id).ToArray();

        var edited = _service.Edit(new QueryEditRequest(
            sql,
            parsed.SourceHash,
            new QueryEditOperation("remove_projections", ProjectionIds: ids),
            ConsistencyMode: "exact"
        ));

        Assert.False(edited.Success);
        Assert.Equal(sql, edited.Source);
        Assert.Contains(edited.Diagnostics, item => item.Code == "LAST_PROJECTION_REQUIRED");
    }

    [Fact]
    public void DiscoversExternalParametersByAstOccurrenceAndCanonicalName()
    {
        const string sql = "SELECT @FromDate AS StartDate, '@Ignored' AS Literal, [@AlsoIgnored] FROM dbo.Events WHERE CreatedAt >= @fromdate AND Status = @Status;";

        var parsed = _service.Parse(new QueryParseRequest(
            sql,
            ConsistencyMode: "exact",
            DiscoverParameters: true
        ));

        Assert.True(parsed.Success);
        var parameters = parsed.Document!.Parameters;
        Assert.Equal(2, parameters.Count);
        var fromDate = parameters[0];
        Assert.Equal("@FromDate", fromDate.Name);
        Assert.Equal("fromdate", fromDate.CanonicalName);
        Assert.True(fromDate.External);
        Assert.True(fromDate.AllowedContext);
        Assert.Equal(new[] { "projection", "predicate" }, fromDate.Contexts);
        Assert.Equal(new[] { 0, 1 }, fromDate.Occurrences.Select(item => item.Ordinal));
        Assert.All(fromDate.Occurrences, occurrence =>
            Assert.Equal(
                sql.Substring(occurrence.Span.StartOffset, occurrence.Span.Length),
                occurrence.Ordinal == 0 ? "@FromDate" : "@fromdate"
            )
        );
        Assert.Equal("@Status", parameters[1].Name);
        Assert.Equal(2, parameters[1].Occurrences[0].Ordinal);
    }

    [Fact]
    public void DeclaredVariablesAreNotExternalParameters()
    {
        const string sql = "DECLARE @Local int = @External; SELECT @Local;";

        var parsed = _service.Parse(new QueryParseRequest(
            sql,
            ConsistencyMode: "exact",
            DiscoverParameters: true
        ));

        Assert.False(parsed.Success);
        Assert.Equal(2, parsed.Document!.Parameters.Count);
        var external = Assert.Single(parsed.Document.Parameters, item => item.External);
        Assert.Equal("external", external.CanonicalName);
        var local = Assert.Single(parsed.Document.Parameters, item => !item.External);
        Assert.Equal("local", local.CanonicalName);
    }

    [Fact]
    public void RejectsExternalVariablesUsedAsTableReferences()
    {
        const string sql = "SELECT value FROM @Rows;";

        var parsed = _service.Parse(new QueryParseRequest(
            sql,
            ConsistencyMode: "exact",
            DiscoverParameters: true
        ));

        var rows = Assert.Single(parsed.Document!.Parameters);
        Assert.Equal("rows", rows.CanonicalName);
        Assert.False(rows.AllowedContext);
        Assert.Equal("table_reference", rows.Contexts[0]);
        Assert.Contains(parsed.Diagnostics, item =>
            item.Code == "QUERY_PARAMETER_CONTEXT_UNSUPPORTED"
            && item.Blocking
            && item.Span?.StartOffset == sql.IndexOf("@Rows", StringComparison.Ordinal)
        );
    }

    [Fact]
    public void LeavesParameterDiscoveryEmptyUnlessExplicitlyRequested()
    {
        var parsed = _service.Parse(new QueryParseRequest(
            "SELECT @Value;",
            ConsistencyMode: "exact"
        ));

        Assert.Empty(parsed.Document!.Parameters);
    }

    [Fact]
    public void KeepsSimilarlyNamedAndUnicodeParametersDistinct()
    {
        const string sql = "SELECT @Id, @ID, @Id2, @Δelta;";

        var parsed = _service.Parse(new QueryParseRequest(
            sql,
            ConsistencyMode: "exact",
            DiscoverParameters: true
        ));

        Assert.Equal(
            new[] { "id", "id2", "δelta" },
            parsed.Document!.Parameters.Select(item => item.CanonicalName)
        );
        Assert.Equal(2, parsed.Document.Parameters[0].Occurrences.Count);
    }

    [Fact]
    public void RejectsExternalVariablesUsedAsAssignmentTargets()
    {
        const string sql = "SELECT @Target = Value FROM dbo.Events;";

        var parsed = _service.Parse(new QueryParseRequest(
            sql,
            ConsistencyMode: "exact",
            DiscoverParameters: true
        ));

        var target = Assert.Single(parsed.Document!.Parameters);
        Assert.Equal("assignment_target", target.Contexts[0]);
        Assert.False(target.AllowedContext);
        Assert.Contains(parsed.Diagnostics, item =>
            item.Code == "QUERY_PARAMETER_CONTEXT_UNSUPPORTED" && item.Blocking
        );
    }

    [Fact]
    public void BoundsThePublicParameterReferenceModel()
    {
        var sql = "SELECT " + string.Join(
            ", ",
            Enumerable.Range(1, 257).Select(index => $"@Parameter{index}")
        ) + ";";

        var parsed = _service.Parse(new QueryParseRequest(
            sql,
            ConsistencyMode: "exact",
            DiscoverParameters: true
        ));

        Assert.Equal(256, parsed.Document!.Parameters.Count);
        Assert.Contains(parsed.Diagnostics, item =>
            item.Code == "QUERY_PARAMETER_LIMIT_EXCEEDED" && item.Blocking
        );
    }

    [Fact]
    public void DiscoversOnlyAstProvenLeadingWildcardPerformanceSignals()
    {
        const string sql = """
            SELECT Id
            FROM dbo.Customers
            CROSS JOIN dbo.Regions
            WHERE Name LIKE N'%smith'
               OR Code LIKE N'ABC%'
               OR Escaped LIKE N'\%literal' ESCAPE N'\';
            """;

        var parsed = _service.Parse(new QueryParseRequest(
            sql,
            ConsistencyMode: "exact",
            DiscoverPerformance: true
        ));

        Assert.Equal(2, parsed.Document!.PerformanceSignals.Count);
        var signal = Assert.Single(
            parsed.Document.PerformanceSignals,
            item => item.Code == "LEADING_WILDCARD_LITERAL"
        );
        Assert.Equal(
            "Name LIKE N'%smith'",
            sql.Substring(signal.Span.StartOffset, signal.Span.Length)
        );
        Assert.Contains("does not prove", signal.Limitations[0]);
        Assert.Contains(
            parsed.Document.PerformanceSignals,
            item => item.Code == "CROSS_JOIN"
        );
    }

    [Fact]
    public void LeavesPerformanceSignalsEmptyUnlessExplicitlyRequested()
    {
        var parsed = _service.Parse(new QueryParseRequest(
            "SELECT Id FROM dbo.Customers WHERE Name LIKE '%smith';",
            ConsistencyMode: "exact"
        ));

        Assert.Empty(parsed.Document!.PerformanceSignals);
    }

    [Fact]
    public void RenamesEveryAstParameterOccurrenceButNotTextLookalikes()
    {
        const string sql = """
            -- @Old remains a comment
            SELECT @Old, N'@Old' AS Literal
            FROM dbo.Orders
            WHERE Id = @old OR ParentId = @OLD;
            """;
        var sourceHash = Convert.ToHexString(
            System.Security.Cryptography.SHA256.HashData(
                System.Text.Encoding.UTF8.GetBytes(sql)
            )
        ).ToLowerInvariant();

        var edited = _service.Edit(new QueryEditRequest(
            sql,
            sourceHash,
            new QueryEditOperation(
                "rename_parameter",
                Expression: "NewId",
                ProjectionId: "Old"
            ),
            ConsistencyMode: "exact"
        ));

        Assert.True(edited.Success);
        Assert.Equal(3, edited.ChangedRanges.Count);
        Assert.Contains("-- @Old remains a comment", edited.Source);
        Assert.Contains("N'@Old' AS Literal", edited.Source);
        Assert.DoesNotContain("Id = @old", edited.Source);
        Assert.Contains("Id = @NewId", edited.Source);
    }
}
