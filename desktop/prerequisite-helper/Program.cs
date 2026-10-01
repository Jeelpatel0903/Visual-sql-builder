using System.Diagnostics;
using System.Runtime.Versioning;
using Microsoft.Win32;

namespace VsbPrerequisiteHelper;

[SupportedOSPlatform("windows")]
internal static class Program
{
    private static readonly HashSet<int> SuccessCodes = [0, 1638, 3010];
    private static readonly Version MinimumOdbcVersion = new(18, 6, 2, 1);

    private static int Main(string[] args)
    {
        try
        {
            var options = Parse(args);
            if (!options.TryGetValue("vc", out var vcPath)
                || !options.TryGetValue("odbc", out var odbcPath))
            {
                Console.Error.WriteLine("Usage: --vc <vc_redist.exe> --odbc <msodbcsql.msi>");
                return 2;
            }
            RequireExistingFile(vcPath, "Visual C++ Redistributable");
            RequireExistingFile(odbcPath, "ODBC Driver installer");

            var rebootRequired = false;
            var vcCode = Run(vcPath, "/install /quiet /norestart");
            if (!SuccessCodes.Contains(vcCode))
            {
                Console.Error.WriteLine($"Visual C++ Redistributable failed with exit code {vcCode}.");
                return vcCode;
            }
            rebootRequired |= vcCode == 3010;

            if (!IsRequiredOdbc18Installed())
            {
                var odbcArguments = $"/i \"{odbcPath}\" /qn /norestart IACCEPTMSODBCSQLLICENSETERMS=YES";
                var odbcCode = Run(Path.Combine(Environment.SystemDirectory, "msiexec.exe"), odbcArguments);
                if (!SuccessCodes.Contains(odbcCode))
                {
                    Console.Error.WriteLine($"Microsoft ODBC Driver 18 failed with exit code {odbcCode}.");
                    return odbcCode;
                }
                rebootRequired |= odbcCode == 3010;
            }

            if (!IsRequiredOdbc18Installed())
            {
                Console.Error.WriteLine($"ODBC Driver {MinimumOdbcVersion} or newer did not register after installation.");
                return 3;
            }
            return rebootRequired ? 3010 : 0;
        }
        catch (Exception exception)
        {
            Console.Error.WriteLine(exception.Message);
            return 1;
        }
    }

    private static Dictionary<string, string> Parse(string[] args)
    {
        var values = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        for (var index = 0; index + 1 < args.Length; index += 2)
        {
            if (!args[index].StartsWith("--", StringComparison.Ordinal)) continue;
            values[args[index][2..]] = Path.GetFullPath(args[index + 1]);
        }
        return values;
    }

    private static void RequireExistingFile(string path, string label)
    {
        if (!File.Exists(path)) throw new FileNotFoundException($"{label} is missing.", path);
    }

    private static bool IsRequiredOdbc18Installed()
    {
        const string driversKeyPath = @"SOFTWARE\ODBC\ODBCINST.INI\ODBC Drivers";
        using var driversKey = Registry.LocalMachine.OpenSubKey(driversKeyPath, writable: false);
        if (!string.Equals(
                driversKey?.GetValue("ODBC Driver 18 for SQL Server")?.ToString(),
                "Installed",
                StringComparison.OrdinalIgnoreCase)) return false;

        const string driverKeyPath = @"SOFTWARE\ODBC\ODBCINST.INI\ODBC Driver 18 for SQL Server";
        using var driverKey = Registry.LocalMachine.OpenSubKey(driverKeyPath, writable: false);
        var driverPath = driverKey?.GetValue("Driver")?.ToString();
        if (string.IsNullOrWhiteSpace(driverPath) || !File.Exists(driverPath)) return false;
        var productVersion = FileVersionInfo.GetVersionInfo(driverPath).ProductVersion;
        return Version.TryParse(productVersion, out var installedVersion)
            && installedVersion >= MinimumOdbcVersion;
    }

    private static int Run(string executable, string arguments)
    {
        using var process = Process.Start(new ProcessStartInfo
        {
            FileName = executable,
            Arguments = arguments,
            UseShellExecute = false,
            CreateNoWindow = true,
            WindowStyle = ProcessWindowStyle.Hidden,
        }) ?? throw new InvalidOperationException($"Could not start {Path.GetFileName(executable)}.");
        process.WaitForExit();
        return process.ExitCode;
    }
}
