using Xunit;

public sealed class QueryFormattingServiceTests
{
    private readonly QueryFormattingService _service = new();

    [Fact]
    public void FormatsReadOnlyQueryWithoutChangingSemanticTokens()
    {
        const string source = "select a.Id,a.Name from dbo.Accounts as a where a.Id>=10 order by a.Name;";

        var result = _service.Format(new QueryFormatRequest(
            source,
            KeywordCase: "upper"
        ));

        Assert.True(result.Success);
        Assert.True(result.TokenEquivalent);
        Assert.Equal("token_equivalent", result.EquivalenceStatus);
        Assert.Contains("SELECT", result.Source);
        Assert.Contains("\nFROM", result.Source);
        Assert.Contains("\nWHERE", result.Source);
        Assert.Contains("\nORDER", result.Source);
        Assert.Single(result.ChangedRanges);
    }

    [Fact]
    public void PreservesCommentsIdentifiersLiteralsAndHints()
    {
        const string source = """
            SELECT [Mixed Name], 'FROM -- literal' AS [Value] -- keep exactly
            FROM [dbo].[Orders] WITH (NOLOCK)
            WHERE [Status] = N'Open';
            """;

        var result = _service.Format(new QueryFormatRequest(source));

        Assert.True(result.Success);
        Assert.True(result.TokenEquivalent);
        Assert.Contains("-- keep exactly", result.Source);
        Assert.Contains("'FROM -- literal'", result.Source);
        Assert.Contains("[Mixed Name]", result.Source);
        Assert.Contains("WITH (NOLOCK)", result.Source);
    }

    [Fact]
    public void RejectsInvalidSelectionWithoutReturningChangedSource()
    {
        const string source = "SELECT 1;";

        var result = _service.Format(new QueryFormatRequest(
            source,
            SelectionStart: 50,
            SelectionLength: 1
        ));

        Assert.False(result.Success);
        Assert.False(result.TokenEquivalent);
        Assert.Equal(source, result.Source);
        Assert.Contains(
            result.Diagnostics,
            item => item.Code == "QUERY_FORMAT_SELECTION_INVALID"
        );
    }

    [Fact]
    public void BlocksSourceThatDoesNotPassQueryBuilderPolicy()
    {
        const string source = "DELETE FROM dbo.Accounts;";

        var result = _service.Format(new QueryFormatRequest(source));

        Assert.False(result.Success);
        Assert.Equal(source, result.Source);
        Assert.Empty(result.ChangedRanges);
    }
}
