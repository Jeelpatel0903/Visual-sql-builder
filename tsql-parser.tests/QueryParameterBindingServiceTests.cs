using Xunit;

public sealed class QueryParameterBindingServiceTests
{
    private readonly QueryParameterBindingService _service = new();

    [Fact]
    public void BindsRepeatedNamesInExactSourceOrder()
    {
        const string source = """
            SELECT *
            FROM dbo.Orders
            WHERE CreatedAt >= @FromDate
              AND Status = @Status
              AND UpdatedAt >= @fromdate;
            """;
        var response = _service.Bind(new QueryParameterBindRequest(
            source,
            new[]
            {
                new QueryParameterBindingDefinition("FromDate"),
                new QueryParameterBindingDefinition("@Status"),
            },
            ConsistencyMode: "exact"
        ));

        Assert.True(response.Success);
        Assert.DoesNotContain("@FromDate", response.ExecutableSource);
        Assert.Equal(3, response.ExecutableSource.Count(character => character == '?'));
        Assert.Equal(
            new[] { "fromdate", "status", "fromdate" },
            response.OrderedBindings.Select(item => item.CanonicalName)
        );
        Assert.True(response.SemanticEquivalence);
    }

    [Fact]
    public void ExpandsOnlyVerifiedInListParameters()
    {
        const string source = "SELECT * FROM dbo.Orders WHERE Status IN (@Statuses);";
        var response = _service.Bind(new QueryParameterBindRequest(
            source,
            new[] { new QueryParameterBindingDefinition("Statuses", "list", 3) }
        ));

        Assert.True(response.Success);
        Assert.Contains("IN (?, ?, ?)", response.ExecutableSource);
        Assert.Equal(new int?[] { 0, 1, 2 }, response.OrderedBindings.Select(item => item.ListIndex));
    }

    [Fact]
    public void BlocksListOutsideInAndEmptyList()
    {
        var outside = _service.Bind(new QueryParameterBindRequest(
            "SELECT * FROM dbo.Orders WHERE Status = @Statuses;",
            new[] { new QueryParameterBindingDefinition("Statuses", "list", 2) }
        ));
        var empty = _service.Bind(new QueryParameterBindRequest(
            "SELECT * FROM dbo.Orders WHERE Status IN (@Statuses);",
            new[] { new QueryParameterBindingDefinition("Statuses", "list", 0) }
        ));

        Assert.False(outside.Success);
        Assert.Contains(outside.Diagnostics, item => item.Code == "QUERY_PARAMETER_LIST_CONTEXT_UNSUPPORTED");
        Assert.False(empty.Success);
        Assert.Contains(empty.Diagnostics, item => item.Code == "QUERY_PARAMETER_EMPTY_LIST");
    }

    [Fact]
    public void NeverReplacesCommentsStringsOrSimilarNames()
    {
        const string source = """
            SELECT '@Id' AS Literal -- @Id
            FROM dbo.Orders
            WHERE Id = @Id AND ParentId = @Id2;
            """;
        var response = _service.Bind(new QueryParameterBindRequest(
            source,
            new[]
            {
                new QueryParameterBindingDefinition("Id"),
                new QueryParameterBindingDefinition("Id2"),
            }
        ));

        Assert.True(response.Success);
        Assert.Contains("'@Id'", response.ExecutableSource);
        Assert.Contains("-- @Id", response.ExecutableSource);
        Assert.Equal(2, response.ExecutableSource.Count(character => character == '?'));
    }
}
