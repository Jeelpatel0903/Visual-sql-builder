using Xunit;

public sealed class ProfilerAnalysisServiceTests
{
    private readonly ProfilerAnalysisService _service = new();

    [Fact]
    public void ReturnsTypedParametersStableStatementsAndControlHierarchy()
    {
        const string source = """
            CREATE OR ALTER PROCEDURE dbo.ProfileMe
              @tenant int,
              @label nvarchar(40) = N'default',
              @result decimal(18,2) OUTPUT
            AS
            BEGIN
              IF @tenant > 0
              BEGIN
                SELECT @label FROM dbo.Orders WHERE TenantId = @tenant;
                UPDATE dbo.Audit SET Seen = 1 WHERE TenantId = @tenant;
              END
            END
            """;

        var result = _service.Analyze(
            new ProfilerAnalyzeRequest(source, "dbo.ProfileMe", null, 16)
        );

        Assert.True(result.Success);
        Assert.Equal(3, result.Parameters.Count);
        Assert.True(result.Parameters[0].Required);
        Assert.True(result.Parameters[1].HasDefault);
        Assert.True(result.Parameters[2].IsOutput);
        Assert.Contains(result.Statements, statement => statement.Kind == "condition");
        Assert.Contains(result.Statements, statement =>
            statement.Kind == "query"
            && statement.ParentId is not null
            && statement.References.Contains("dbo.Orders"));
        Assert.Contains(result.Statements, statement =>
            statement.Kind == "update" && statement.Destructive);
        Assert.All(result.Statements, statement => Assert.StartsWith("stmt-", statement.Id));
        Assert.All(result.Statements, statement => Assert.True(statement.Span.Length > 0));
    }

    [Fact]
    public void RewritesDefinitionAndResolvableSelfCallsToTemporaryProcedure()
    {
        const string source = """
            CREATE PROCEDURE dbo.Recurse @value int AS
            BEGIN
              IF @value > 0
              BEGIN
                SET @value -= 1;
                EXEC dbo.Recurse @value = @value;
              END
            END
            """;

        var result = _service.Analyze(
            new ProfilerAnalyzeRequest(source, "dbo.Recurse", "#vsbp_0123456789", 16)
        );

        Assert.True(result.Success);
        Assert.NotNull(result.RewrittenSource);
        Assert.NotEmpty(result.OffsetMap);
        Assert.Equal(source.Length, result.OffsetMap.Sum(item => item.OriginalLength));
        Assert.DoesNotContain("dbo.Recurse", result.RewrittenSource);
        Assert.Equal(2, result.RewrittenSource!.Split("#vsbp_0123456789").Length - 1);
        Assert.Equal(source.IndexOf("IF"), result.Statements.Single(statement => statement.Kind == "condition").Span.StartOffset);
    }

    [Fact]
    public void RejectsDynamicSelfReferenceForDraftFidelity()
    {
        const string source = """
            CREATE PROCEDURE dbo.Recurse AS
            BEGIN
              EXEC(N'EXEC dbo.Recurse');
            END
            """;

        var result = _service.Analyze(
            new ProfilerAnalyzeRequest(source, "dbo.Recurse", "#vsbp_0123456789", 16)
        );

        Assert.False(result.Success);
        Assert.Contains(
            result.Diagnostics,
            diagnostic => diagnostic.Code == "DYNAMIC_SELF_REFERENCE_DRAFT"
        );
    }

    [Fact]
    public void RemovesRollbackGuaranteeForTransactionsDynamicSqlAndExternalEffects()
    {
        const string source = """
            CREATE PROCEDURE dbo.Unsafe @sql nvarchar(max) AS
            BEGIN
              BEGIN TRANSACTION;
              EXEC sys.sp_executesql @sql;
              EXEC msdb.dbo.sp_send_dbmail @profile_name = N'profile';
              COMMIT;
            END
            """;

        var result = _service.Analyze(
            new ProfilerAnalyzeRequest(source, "dbo.Unsafe", null, 16)
        );

        Assert.True(result.Success);
        Assert.False(result.RollbackAvailable);
        Assert.Contains(result.Statements, statement => statement.TransactionControl);
        Assert.Contains(result.Statements, statement => statement.Dynamic);
        Assert.Contains(result.Statements, statement => statement.ExternalEffect);
    }

    [Theory]
    [InlineData("WITH ENCRYPTION", "ENCRYPTED_DRAFT")]
    [InlineData("WITH NATIVE_COMPILATION, SCHEMABINDING", "NATIVE_DRAFT")]
    [InlineData("WITH EXECUTE AS OWNER", "EXECUTE_AS_DRAFT")]
    public void RejectsIncompatibleDraftModuleOptions(string option, string code)
    {
        var source = $"CREATE PROCEDURE dbo.p {option} AS BEGIN SELECT 1; END";

        var result = _service.Analyze(
            new ProfilerAnalyzeRequest(source, "dbo.p", "#vsbp_0123456789", 16)
        );

        Assert.False(result.Success);
        Assert.Contains(result.Diagnostics, diagnostic => diagnostic.Code == code);
    }

    [Fact]
    public void RequiresExactlyOneProcedureDefinition()
    {
        const string source = "SELECT 1; SELECT 2;";

        var result = _service.Analyze(
            new ProfilerAnalyzeRequest(source, "procedure", null, 16)
        );

        Assert.False(result.Success);
        Assert.Contains(
            result.Diagnostics,
            diagnostic => diagnostic.Code == "PROFILER_REQUIRES_ONE_PROCEDURE"
        );
    }
}
