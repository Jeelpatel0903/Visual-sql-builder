using System.Security.Cryptography;
using System.Text;
using Microsoft.SqlServer.TransactSql.ScriptDom;

/// <summary>
/// Conservative ScriptDOM-token formatter for Query Builder SQL.
///
/// Formatting only changes whitespace and optional keyword casing. Identifiers,
/// literals, hints, comments, variables, directives, and token order are copied
/// from ScriptDOM's token stream. The candidate is reparsed and its semantic
/// token inventory must match before it can be returned as successful.
/// </summary>
public sealed class QueryFormattingService
{
    private static readonly HashSet<string> ClauseKeywords = new(
        new[]
        {
            "FROM", "WHERE", "GROUP", "HAVING", "ORDER", "OFFSET", "FETCH",
            "UNION", "EXCEPT", "INTERSECT", "OPTION",
        },
        StringComparer.OrdinalIgnoreCase
    );

    private static readonly HashSet<string> JoinKeywords = new(
        new[] { "JOIN", "INNER", "LEFT", "RIGHT", "FULL", "CROSS", "OUTER" },
        StringComparer.OrdinalIgnoreCase
    );

    private static readonly HashSet<string> OperatorTokens = new(
        new[]
        {
            "=", "<", ">", "<=", ">=", "<>", "!=", "!<", "!>", "+", "-",
            "*", "/", "%", "&", "|", "^",
        },
        StringComparer.Ordinal
    );

    public QueryFormatResponse Format(QueryFormatRequest request)
    {
        if (request.Source.Length > 2_000_000)
        {
            return Failure(
                request.Source,
                "QUERY_FORMAT_SOURCE_TOO_LARGE",
                "Source exceeds the 2,000,000 character formatting limit."
            );
        }
        if (request.IndentSize is < 1 or > 8)
        {
            return Failure(
                request.Source,
                "QUERY_FORMAT_PROFILE_INVALID",
                "Indent size must be between 1 and 8."
            );
        }
        if (!new[] { "preserve", "upper", "lower" }.Contains(
                request.KeywordCase,
                StringComparer.OrdinalIgnoreCase
            ))
        {
            return Failure(
                request.Source,
                "QUERY_FORMAT_PROFILE_INVALID",
                "Keyword case must be preserve, upper, or lower."
            );
        }

        var queryService = new QueryDocumentService();
        var original = queryService.Parse(new QueryParseRequest(
            request.Source,
            request.ServerMajorVersion,
            request.ConsistencyMode
        ));
        if (!original.Success || original.Document is null)
        {
            return new QueryFormatResponse(
                QueryDocumentService.AnalyzerVersion,
                false,
                request.Source,
                Hash(request.Source),
                original.Document,
                original.Diagnostics,
                Array.Empty<QueryChangedRange>(),
                false,
                "parse_failed"
            );
        }

        var start = request.SelectionStart ?? 0;
        var length = request.SelectionLength ?? request.Source.Length;
        if (start < 0 || length < 0 || start > request.Source.Length - length)
        {
            return Failure(
                request.Source,
                "QUERY_FORMAT_SELECTION_INVALID",
                "The formatting selection is outside the SQL source."
            );
        }
        if (length == 0)
        {
            return new QueryFormatResponse(
                QueryDocumentService.AnalyzerVersion,
                true,
                request.Source,
                Hash(request.Source),
                original.Document,
                Array.Empty<QueryDocumentDiagnostic>(),
                Array.Empty<QueryChangedRange>(),
                true,
                "unchanged"
            );
        }

        var selected = request.Source.Substring(start, length);
        var formatted = FormatTokens(selected, request, out var tokenErrors);
        if (tokenErrors.Count > 0)
        {
            return new QueryFormatResponse(
                QueryDocumentService.AnalyzerVersion,
                false,
                request.Source,
                Hash(request.Source),
                original.Document,
                tokenErrors,
                Array.Empty<QueryChangedRange>(),
                false,
                "tokenization_failed"
            );
        }

        var candidate = string.Concat(
            request.Source.AsSpan(0, start),
            formatted,
            request.Source.AsSpan(start + length)
        );
        var candidateParsed = queryService.Parse(new QueryParseRequest(
            candidate,
            request.ServerMajorVersion,
            request.ConsistencyMode
        ));
        if (!candidateParsed.Success || candidateParsed.Document is null)
        {
            return new QueryFormatResponse(
                QueryDocumentService.AnalyzerVersion,
                false,
                request.Source,
                Hash(request.Source),
                original.Document,
                new[]
                {
                    new QueryDocumentDiagnostic(
                        "QUERY_FORMAT_REPARSE_FAILED",
                        "error",
                        true,
                        "The formatted candidate did not pass the existing query parser.",
                        "Keep the current source and format a smaller supported selection."
                    ),
                },
                Array.Empty<QueryChangedRange>(),
                false,
                "reparse_failed"
            );
        }

        var equivalent = EquivalentTokens(
            request.Source,
            candidate,
            request.ServerMajorVersion
        );
        if (!equivalent)
        {
            return new QueryFormatResponse(
                QueryDocumentService.AnalyzerVersion,
                false,
                request.Source,
                Hash(request.Source),
                original.Document,
                new[]
                {
                    new QueryDocumentDiagnostic(
                        "QUERY_FORMAT_EQUIVALENCE_FAILED",
                        "error",
                        true,
                        "Formatting would change a semantic token, comment, hint, literal, or directive.",
                        "Keep the current source; formatting was not applied."
                    ),
                },
                Array.Empty<QueryChangedRange>(),
                false,
                "token_mismatch"
            );
        }

        var ranges = candidate == request.Source
            ? Array.Empty<QueryChangedRange>()
            : new[] { new QueryChangedRange(start, length, formatted.Length) };
        return new QueryFormatResponse(
            QueryDocumentService.AnalyzerVersion,
            true,
            candidate,
            Hash(candidate),
            candidateParsed.Document,
            candidateParsed.Diagnostics,
            ranges,
            true,
            candidate == request.Source ? "unchanged" : "token_equivalent"
        );
    }

    private static string FormatTokens(
        string source,
        QueryFormatRequest request,
        out IReadOnlyList<QueryDocumentDiagnostic> diagnostics
    )
    {
        var parser = TsqlAnalysisService.CreateParser(request.ServerMajorVersion);
        using var reader = new StringReader(source);
        var tokens = parser.GetTokenStream(reader, out var errors);
        if (errors.Count > 0)
        {
            diagnostics = errors.Select(error => new QueryDocumentDiagnostic(
                "QUERY_FORMAT_TOKEN_ERROR",
                "error",
                true,
                error.Message,
                "Fix the reported token before formatting.",
                new ParsedSpan(
                    error.Line,
                    error.Column,
                    error.Line,
                    error.Column + 1,
                    error.Offset,
                    1
                )
            )).ToList();
            return source;
        }

        diagnostics = Array.Empty<QueryDocumentDiagnostic>();
        var output = new StringBuilder(source.Length + Math.Min(source.Length / 4, 4096));
        var indent = 0;
        var parenthesisDepth = 0;
        var lineStart = true;
        string? previousText = null;
        string? previousKind = null;

        void Indent()
        {
            if (!lineStart) return;
            output.Append(' ', Math.Max(0, indent) * request.IndentSize);
            lineStart = false;
        }

        void Space()
        {
            if (lineStart || output.Length == 0) return;
            var last = output[^1];
            if (!char.IsWhiteSpace(last)) output.Append(' ');
        }

        void NewLine()
        {
            while (output.Length > 0 && output[^1] == ' ') output.Length -= 1;
            if (output.Length == 0 || output[^1] != '\n') output.Append('\n');
            lineStart = true;
        }

        foreach (var token in tokens)
        {
            var kind = token.TokenType.ToString();
            if (kind is "EndOfFile") break;
            if (kind.Contains("WhiteSpace", StringComparison.OrdinalIgnoreCase))
            {
                continue;
            }

            var text = token.Text ?? string.Empty;
            if (kind.Contains("Comment", StringComparison.OrdinalIgnoreCase))
            {
                if (!lineStart) Space();
                Indent();
                output.Append(text.TrimEnd('\r', '\n'));
                if (kind.Contains("SingleLine", StringComparison.OrdinalIgnoreCase))
                {
                    NewLine();
                }
                else
                {
                    Space();
                }
                previousText = text;
                previousKind = kind;
                continue;
            }

            var upper = text.ToUpperInvariant();
            if (upper == "END")
            {
                indent = Math.Max(0, indent - 1);
                if (!lineStart) NewLine();
            }
            var clauseBreak = request.NewLineBeforeClauses
                && parenthesisDepth == 0
                && (
                    ClauseKeywords.Contains(upper)
                    || (JoinKeywords.Contains(upper) && upper != "OUTER")
                );
            if (clauseBreak && output.Length > 0 && !lineStart)
            {
                NewLine();
            }
            if (upper is "WHEN" or "ELSE" && !lineStart)
            {
                NewLine();
            }

            if (text == ")")
            {
                parenthesisDepth = Math.Max(0, parenthesisDepth - 1);
                while (output.Length > 0 && output[^1] == ' ') output.Length -= 1;
                output.Append(text);
                lineStart = false;
            }
            else if (text == ".")
            {
                while (output.Length > 0 && output[^1] == ' ') output.Length -= 1;
                output.Append(text);
                lineStart = false;
            }
            else if (text == ",")
            {
                while (output.Length > 0 && output[^1] == ' ') output.Length -= 1;
                output.Append(text);
                if (request.NewLineAfterSelectComma && parenthesisDepth == 0)
                {
                    NewLine();
                }
                else
                {
                    Space();
                }
            }
            else if (text == ";")
            {
                while (output.Length > 0 && output[^1] == ' ') output.Length -= 1;
                output.Append(text);
                NewLine();
            }
            else
            {
                if (
                    text == "("
                    && previousText is not null
                    && new[] { "WITH", "IN", "VALUES", "OVER" }.Contains(
                        previousText,
                        StringComparer.OrdinalIgnoreCase
                    )
                )
                {
                    Space();
                }
                var needsSpace = output.Length > 0
                    && !lineStart
                    && previousText is not "(" and not "."
                    && text != "("
                    && !OperatorTokens.Contains(text)
                    && previousText is not null
                    && !OperatorTokens.Contains(previousText);
                if (OperatorTokens.Contains(text) || (
                        previousText is not null && OperatorTokens.Contains(previousText)
                    ))
                {
                    Space();
                }
                else if (needsSpace)
                {
                    Space();
                }
                Indent();
                output.Append(KeywordText(text, kind, request.KeywordCase));
                lineStart = false;
                if (text == "(")
                {
                    parenthesisDepth += 1;
                }
            }

            if (upper is "BEGIN" or "CASE")
            {
                indent += 1;
                NewLine();
            }
            else if (upper is "THEN" or "ELSE")
            {
                indent += 1;
                NewLine();
            }
            previousText = text;
            previousKind = kind;
        }

        _ = previousKind;
        return output.ToString().TrimEnd() + (
            source.EndsWith('\n') || source.EndsWith('\r') ? Environment.NewLine : string.Empty
        );
    }

    private static string KeywordText(string text, string kind, string keywordCase)
    {
        if (keywordCase.Equals("preserve", StringComparison.OrdinalIgnoreCase))
        {
            return text;
        }
        if (kind.Contains("Identifier", StringComparison.OrdinalIgnoreCase)
            || kind.Contains("Literal", StringComparison.OrdinalIgnoreCase)
            || kind.Contains("Variable", StringComparison.OrdinalIgnoreCase)
            || text.Any(character => !char.IsLetter(character)))
        {
            return text;
        }
        return keywordCase.Equals("upper", StringComparison.OrdinalIgnoreCase)
            ? text.ToUpperInvariant()
            : text.ToLowerInvariant();
    }

    private static bool EquivalentTokens(
        string left,
        string right,
        int? serverMajorVersion
    )
    {
        var leftTokens = SemanticTokens(left, serverMajorVersion);
        var rightTokens = SemanticTokens(right, serverMajorVersion);
        if (leftTokens is null || rightTokens is null || leftTokens.Count != rightTokens.Count)
        {
            return false;
        }
        for (var index = 0; index < leftTokens.Count; index++)
        {
            var first = leftTokens[index];
            var second = rightTokens[index];
            if (!string.Equals(first.Kind, second.Kind, StringComparison.Ordinal))
            {
                return false;
            }
            var keyword = !first.Kind.Contains("Identifier", StringComparison.OrdinalIgnoreCase)
                && !first.Kind.Contains("Literal", StringComparison.OrdinalIgnoreCase)
                && !first.Kind.Contains("Variable", StringComparison.OrdinalIgnoreCase)
                && first.Text.All(char.IsLetter);
            if (!(keyword
                    ? string.Equals(first.Text, second.Text, StringComparison.OrdinalIgnoreCase)
                    : string.Equals(first.Text, second.Text, StringComparison.Ordinal)))
            {
                return false;
            }
        }
        return true;
    }

    private static List<TokenIdentity>? SemanticTokens(string source, int? serverMajorVersion)
    {
        var parser = TsqlAnalysisService.CreateParser(serverMajorVersion);
        using var reader = new StringReader(source);
        var tokens = parser.GetTokenStream(reader, out var errors);
        if (errors.Count > 0) return null;
        return tokens
            .Where(token =>
            {
                var kind = token.TokenType.ToString();
                return kind != "EndOfFile"
                    && !kind.Contains("WhiteSpace", StringComparison.OrdinalIgnoreCase);
            })
            .Select(token => new TokenIdentity(
                token.TokenType.ToString(),
                token.Text ?? string.Empty
            ))
            .ToList();
    }

    private static QueryFormatResponse Failure(
        string source,
        string code,
        string message
    ) => new(
        QueryDocumentService.AnalyzerVersion,
        false,
        source,
        Hash(source),
        null,
        new[]
        {
            new QueryDocumentDiagnostic(
                code,
                "error",
                true,
                message,
                "Keep the current source and review the formatting request."
            ),
        },
        Array.Empty<QueryChangedRange>(),
        false,
        "blocked"
    );

    private static string Hash(string source) =>
        Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(source))).ToLowerInvariant();

    private sealed record TokenIdentity(string Kind, string Text);
}
