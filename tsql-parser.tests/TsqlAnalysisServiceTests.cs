using Xunit;

public sealed class TsqlAnalysisServiceTests
{
    private readonly TsqlAnalysisService _service = new();

    [Fact]
    public void ParsesControlPathsCompositeJoinsAndApplyWithoutFlatteningPredicates()
    {
        const string source = """
            CREATE PROCEDURE dbo.p @mode int AS
            BEGIN
              IF @mode = 1
                SELECT o.Id, c.Name, SUM(items.Amount) AS Total
                FROM dbo.Orders AS o
                LEFT JOIN dbo.Customers AS c
                  ON c.Id = o.CustomerId AND c.IsActive = 1
                OUTER APPLY dbo.GetItems(o.Id) AS items
                GROUP BY o.Id, c.Name;
              ELSE
                SELECT 0 AS Id;
            END
            """;

        var parsed = _service.Parse(new ParseRequest(source, "procedure", "dbo.p", 16));

        Assert.True(parsed.Success);
        Assert.Equal(2, parsed.ResultSets.Count);
        Assert.Contains("IF @mode = 1", parsed.ResultSets[0].Path);
        Assert.Contains("ELSE", parsed.ResultSets[1].Path);
        var joins = parsed.ResultSets[0].Scopes.SelectMany(scope => scope.Joins).ToList();
        Assert.Equal(2, joins.Count);
        Assert.Equal("LEFT OUTER JOIN", joins[0].JoinType);
        Assert.Equal("c.Id = o.CustomerId AND c.IsActive = 1", joins[0].Condition);
        Assert.Equal(3, joins[0].PredicateColumns.Count);
        Assert.Equal("OUTERAPPLY", joins[1].JoinType);
    }

    [Fact]
    public void ExcludesAssignmentsAndSelectIntoButReturnsIntermediateSchema()
    {
        const string source = """
            CREATE PROCEDURE dbo.p AS
            BEGIN
              DECLARE @count int;
              SELECT @count = COUNT(*) FROM dbo.Orders;
              CREATE TABLE #stage (Id int, Label nvarchar(50));
              SELECT o.Id, o.Label INTO #from_select FROM dbo.Orders o;
              SELECT * FROM #stage;
            END
            """;

        var parsed = _service.Parse(new ParseRequest(source, "procedure", "dbo.p", 16));

        Assert.True(parsed.Success);
        Assert.Single(parsed.ResultSets);
        Assert.Equal("*", parsed.ResultSets[0].Scopes.Single().Projections.Single().OutputName);
        Assert.Contains(parsed.IntermediateTables, table => table.Name == "#stage" && table.Columns.Count == 2);
        Assert.Contains(parsed.IntermediateTables, table => table.Name == "#from_select" && table.Columns.Count == 2);
    }

    [Fact]
    public void SurfacesDynamicAndNestedExecutionAsCoverageDiagnostics()
    {
        const string source = """
            CREATE PROCEDURE dbo.p @sql nvarchar(max) AS
            BEGIN
              EXEC sys.sp_executesql @sql;
              EXEC dbo.child;
            END
            """;

        var parsed = _service.Parse(new ParseRequest(source, "procedure", "dbo.p", 16));

        Assert.Contains(parsed.Diagnostics, diagnostic => diagnostic.Code == "DYNAMIC_SQL");
        Assert.Contains(parsed.Diagnostics, diagnostic => diagnostic.Code == "NESTED_EXEC_NOT_EXPANDED");
        Assert.Equal("dbo.child", Assert.Single(parsed.NestedCalls).Name);
    }

    [Fact]
    public void ParsesLiteralAndConstantFoldableDynamicSqlWithoutExecutingIt()
    {
        const string source = """
            CREATE PROCEDURE dbo.p AS
            BEGIN
              EXEC sys.sp_executesql N'SELECT o.Id FROM dbo.Orders AS o';
              EXEC(N'SELECT ' + N'1 AS ConstantValue');
            END
            """;

        var parsed = _service.Parse(new ParseRequest(source, "procedure", "dbo.p", 16));

        Assert.Equal(2, parsed.ResultSets.Count);
        Assert.Equal(new[] { "Id", "ConstantValue" }, parsed.ResultSets.SelectMany(
            result => result.Scopes
                .Where(scope => scope.Id == result.RootScopeId)
                .SelectMany(scope => scope.Projections)
                .Select(projection => projection.OutputName)
        ));
        Assert.Equal(2, parsed.Diagnostics.Count(diagnostic => diagnostic.Code == "DYNAMIC_SQL_LITERAL_RESOLVED"));
        Assert.DoesNotContain(parsed.Diagnostics, diagnostic => diagnostic.Code == "DYNAMIC_SQL");
    }

    [Fact]
    public void ParsesDynamicSqlStoredInProvablyConstantVariables()
    {
        const string source = """
            CREATE PROCEDURE dbo.p AS
            BEGIN
              DECLARE @sql nvarchar(max) = N'SELECT o.Id ';
              SET @sql = @sql + N'FROM dbo.Orders AS o';
              EXEC sys.sp_executesql @sql;
            END
            """;

        var parsed = _service.Parse(new ParseRequest(source, "procedure", "dbo.p", 16));

        var result = Assert.Single(parsed.ResultSets);
        Assert.Equal("Id", result.Scopes.Single(scope => scope.Id == result.RootScopeId).Projections.Single().OutputName);
        Assert.Contains(parsed.Diagnostics, diagnostic => diagnostic.Code == "DYNAMIC_SQL_LITERAL_RESOLVED");
        Assert.DoesNotContain(parsed.Diagnostics, diagnostic => diagnostic.Code == "DYNAMIC_SQL");
    }

    [Fact]
    public void TreatsDmlOutputAsReturningResultSet()
    {
        const string source = """
            CREATE PROCEDURE dbo.p AS
            UPDATE dbo.Orders
              SET Status = 'done'
              OUTPUT inserted.Id, deleted.Status AS PreviousStatus
              WHERE Id = 10;
            """;

        var parsed = _service.Parse(new ParseRequest(source, "procedure", "dbo.p", 16));

        var result = Assert.Single(parsed.ResultSets);
        Assert.Contains("UPDATE OUTPUT", result.Title);
        Assert.Equal(new[] { "Id", "PreviousStatus" }, result.Scopes.Single().Projections.Select(item => item.OutputName));
    }

    [Fact]
    public void PreservesCteDerivedAndSetOperationScopes()
    {
        const string source = """
            CREATE VIEW dbo.v AS
            WITH active_orders AS
            (
              SELECT o.Id, o.CustomerId FROM [dbo].[Orders] AS o WHERE o.IsActive = 1
            )
            SELECT d.* FROM (SELECT a.Id, a.CustomerId FROM active_orders AS a) AS d
            UNION ALL
            SELECT o.Id, o.CustomerId FROM dbo.ArchivedOrders AS o;
            """;

        var parsed = _service.Parse(new ParseRequest(source, "view", "dbo.v", 16));

        var result = Assert.Single(parsed.ResultSets);
        Assert.Contains(result.Scopes, scope => scope.Kind == "cte" && scope.Name == "active_orders");
        Assert.Contains(result.Scopes, scope => scope.Kind == "derived");
        Assert.Contains(result.Scopes, scope => scope.Kind == "set_branch");
        Assert.Contains(result.Scopes.SelectMany(scope => scope.Projections), projection => projection.IsWildcard);
    }

    [Fact]
    public void KeepsSelectIntoColumnLineageAndNonReturningJoinScope()
    {
        const string source = """
            CREATE PROCEDURE dbo.p AS
            BEGIN
              SELECT p.NumberOfPayslips INTO #FinalTableData
              FROM dbo.Payroll p LEFT JOIN dbo.Employee e ON e.Id = p.EmployeeId;
              SELECT f.NumberOfPayslips FROM #FinalTableData f;
            END
            """;

        var parsed = _service.Parse(new ParseRequest(source, "procedure", "dbo.p", 16));

        var temp = Assert.Single(parsed.IntermediateTables);
        var column = Assert.Single(temp.Columns);
        Assert.Equal("p.NumberOfPayslips", column.Expression);
        Assert.Equal("p", Assert.Single(column.SourceColumns!).Qualifier);
        var scope = Assert.Single(parsed.AnalysisScopes!, item => item.Kind == "select_into");
        Assert.Equal("#FinalTableData", scope.Name);
        Assert.Equal("LEFT OUTER JOIN", Assert.Single(scope.Joins).JoinType);
    }
}
