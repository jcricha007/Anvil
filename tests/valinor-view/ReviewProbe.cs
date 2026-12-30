using System.Diagnostics;
using System.IO;
using System.Windows;
using Microsoft.Web.WebView2.Core;
using Valinor.Desktop;
using Valinor.Protocol;

// Local integration probe. Use a built bridge and a path-free structural example summary.
internal static class ReviewProbe
{
    private const string Owner = "anvil.fea";
    private const string Release = "0.40.0";

    [STAThread]
    private static int Main(string[] args)
    {
        if (args.Length != 1 || !Path.IsPathFullyQualified(args[0])) return 2;
        var summary = Console.In.ReadToEnd();
        var app = new Application { ShutdownMode = ShutdownMode.OnExplicitShutdown };
        app.Startup += async (_, _) =>
        {
            try
            {
                await ExerciseAsync(args[0], summary);
                Console.WriteLine("ANVIL hosted review passed");
                app.Shutdown(0);
            }
            catch (Exception error)
            {
                Console.Error.WriteLine(error);
                app.Shutdown(1);
            }
        };
        return app.Run();
    }

    private static async Task ExerciseAsync(string executable, string summary)
    {
        var root = Path.GetDirectoryName(executable)!;
        var start = new ProcessStartInfo(executable)
        {
            WorkingDirectory = root, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardInput = true, RedirectStandardOutput = true, ArgumentList = { "--hosted" }
        };
        using var worker = Process.Start(start) ?? throw new IOException("Could not start review worker.");
        var document = Guid.NewGuid();
        int number = 0;
        async Task SendAsync(string kind, Draft? value)
        {
            var id = kind == "Hello" ? Guid.Empty : document;
            var packet = new Packet(kind, ++number, id, 0, value, App: Owner, Release: Release);
            using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(8));
            await Wire.WriteAsync(worker.StandardInput.BaseStream, packet, timeout.Token);
            var reply = await Wire.ReadAsync(worker.StandardOutput.BaseStream, timeout.Token);
            if (reply != (packet with { Kind = kind == "Hello" ? "Ready" : "State" }))
                throw new InvalidDataException("Review acknowledgement mismatch.");
        }

        var profile = Directory.CreateTempSubdirectory("anvil-view-");
        var stopped = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
        CoreWebView2Environment? environment = null;
        try
        {
            Draft state = new(summary, 3, 12);
            await SendAsync("Hello", null);
            await SendAsync("OpenDocument", state);
            var options = new CoreWebView2EnvironmentOptions("--disable-background-networking --disable-component-update");
            environment = await CoreWebView2Environment.CreateAsync(null, profile.FullName, options)
                .WaitAsync(TimeSpan.FromSeconds(20));
            environment.BrowserProcessExited += (_, _) => stopped.TrySetResult(true);
            var faults = new List<string>();
            foreach (int width in new[] { 930, 375 })
            {
                using var view = new LocalNoteView();
                view.Faulted += faults.Add;
                view.Edited += _ => faults.Add("Unexpected content edit.");
                var window = new Window
                {
                    Content = view, ShowActivated = false, ShowInTaskbar = false, WindowStyle = WindowStyle.None,
                    Width = width, Height = 670, Left = -32000, Top = -32000
                };
                window.Show();
                try
                {
                    await view.LoadEditorAsync(environment, root, Owner, Console.Error.WriteLine);
                    await view.RestoreAsync(state);
                    if (await view.ReadAsync() != state) throw new InvalidDataException("State changed on restore.");
                    var ready = await view.ExecuteScriptAsync("""
                        document.getElementById('kind').textContent === 'Structural project' &&
                        document.getElementById('nodes').textContent === '403' &&
                        document.getElementById('cases').textContent === '4' &&
                        document.getElementById('note').readOnly &&
                        document.documentElement.scrollWidth <= window.innerWidth
                        """);
                    if (ready != "true") throw new InvalidDataException("Unexpected review content or overflow.");
                    await view.ResumeAsync();
                    var acceptedEdit = await view.ExecuteScriptAsync("""
                        const offset = note.value.indexOf('"sha256"');
                        note.setSelectionRange(offset, offset + 8);
                        note.scrollTop = 25;
                        note.dispatchEvent(new InputEvent('beforeinput', {cancelable:true, data:'x'}))
                        """);
                    if (acceptedEdit != "false") throw new InvalidDataException("View allowed a text change.");
                    state = await view.ReadAsync(freeze: true);
                    int expectedOffset = summary.IndexOf("\"sha256\"", StringComparison.Ordinal);
                    if (state.Text != summary || state.Start != expectedOffset || state.End != expectedOffset + 8
                        || state.Scroll < 1)
                        throw new InvalidDataException("Review lost selection or scroll position.");
                    await SendAsync("Checkpoint", state);
                    var cleared = await view.ExecuteScriptAsync("""
                        restore({Text:'{}',Start:0,End:0,Scroll:0}) === null &&
                        snapshot() === null && document.getElementById('review').hidden && !note.value
                        """);
                    if (cleared != "true") throw new InvalidDataException("Stale review after bad input.");
                }
                finally
                {
                    window.Content = null;
                    window.Close();
                }
            }
            if (faults.Count > 0) throw new InvalidDataException(string.Join(", ", faults));
        }
        finally
        {
            worker.StandardInput.Close();
            if (!worker.WaitForExit(1500)) worker.Kill();
            if (environment != null) await Task.WhenAny(stopped.Task, Task.Delay(7000));
            for (int attempt = 0; attempt < 50; attempt++)
            {
                try { profile.Delete(true); break; }
                catch (IOException) when (attempt < 49) { await Task.Delay(200); }
            }
        }
        if (worker.ExitCode != 0) throw new InvalidDataException("Worker did not exit cleanly.");
    }
}
