using Xunit;

public sealed class QuerySemanticDiffServiceTests
{
    private readonly QuerySemanticDiffService _service = new();

    [Fact]
    public void IdenticalSourceIsExact()
    {
        const string source = "SELECT o.Id FROM dbo.Orders AS o;";
        var result = _service.Diff(new QuerySemanticDiffRequest(source, source));
        Assert.True(result.Success);
        Assert.Equal("exact_source", result.EquivalenceStatus);
        Assert.Empty(result.SemanticChanges);
    }

    [Fact]
    public void StructuralChangeIsReportedWithoutEquivalenceClaim()
    {
        var result = _service.Diff(new QuerySemanticDiffRequest(
            "SELECT o.Id FROM dbo.Orders AS o;",
            "SELECT o.Id, o.Status FROM dbo.Orders AS o;"
        ));
        Assert.True(result.Success);
        Assert.Equal("structural_changes", result.EquivalenceStatus);
        Assert.Contains(result.SemanticChanges, item => item.Category == "projection");
    }

    [Fact]
    public void ParserFailureIsUnresolved()
    {
        var result = _service.Diff(new QuerySemanticDiffRequest(
            "SELECT 1;",
            "SELECT FROM;"
        ));
        Assert.False(result.Success);
        Assert.Equal("unresolved", result.EquivalenceStatus);
        Assert.True(result.UnresolvedNodes > 0);
    }
}
