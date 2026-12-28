using System.Diagnostics;
using System.Security.Cryptography;
using System.Text.Json;

namespace AnvilBridge;

// Built privately on the target machine. The inventory must cover the complete staged folder.
internal static class Desktop
{
    private sealed record Binding(string Path, string Sha256);

    internal static async Task<int> LaunchAsync(string mode)
    {
        var root = AppContext.BaseDirectory;
        var python = JsonSerializer.Deserialize<Binding>(File.ReadAllBytes(Path.Combine(root, "python.json")),
            new JsonSerializerOptions { AllowDuplicateProperties = false, RespectRequiredConstructorParameters = true })
            ?? throw new InvalidDataException("Missing Python binding.");
        if (!Path.IsPathFullyQualified(python.Path) || python.Path.StartsWith(@"\\")
            || !Path.GetFileName(python.Path).Equals("python.exe", StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("Stage ANVIL with a local Python environment.");
        using var pin = File.OpenRead(python.Path);
        if (Convert.ToHexStringLower(SHA256.HashData(pin)) != python.Sha256)
            throw new InvalidDataException("The selected Python executable changed. Restage ANVIL.");
        bool live = mode == "--workbench";
        var start = new ProcessStartInfo(python.Path)
        {
            UseShellExecute = false, CreateNoWindow = true,
            WorkingDirectory = live ? Environment.CurrentDirectory : Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),
            RedirectStandardInput = live, RedirectStandardOutput = live || mode == "--probe",
            ArgumentList = { "-I", "-B", Path.Combine(root, "run_anvil.py") }
        };
        start.Environment.Remove("PYTHONHOME");
        start.Environment.Remove("PYTHONPATH");
        start.Environment["ANVIL_VALINOR_BRIDGE"] = Environment.ProcessPath!;
        start.Environment["PYTHONDONTWRITEBYTECODE"] = "1";
        if (live) start.ArgumentList.Add("--valinor-live");
        if (mode == "--probe") start.ArgumentList.Add("--check");
        using var process = Process.Start(start) ?? throw new IOException("Could not launch ANVIL.");
        if (live)
        {
            _ = Task.Run(async () =>
            {
                try { await Console.OpenStandardInput().CopyToAsync(process.StandardInput.BaseStream); }
                catch (IOException) { }
                finally { process.StandardInput.Close(); }
            });
            try { await process.StandardOutput.BaseStream.CopyToAsync(Console.OpenStandardOutput()); }
            catch (IOException) { process.StandardInput.Close(); }
        }
        if (mode == "--probe") await process.StandardOutput.BaseStream.CopyToAsync(Stream.Null);
        await process.WaitForExitAsync();
        if (mode == "--probe" && process.ExitCode == 0) Console.WriteLine($"{Program.Owner} {Program.Release}");
        return process.ExitCode;
    }
}
