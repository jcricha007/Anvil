using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using Valinor.Projects;

namespace AnvilBridge;

internal static partial class Program
{
    internal const string Owner = "anvil.fea";
    internal const string Release = "0.40.0";
    internal const string Format = "anvil-model/1";
    private const long MaxModel = 128L << 20;

    private sealed record Request(string Action, string? Project, string? Model, string? Output,
        string? Expected, string? ModelDigest, Guid? Document, Guid? Revision);

    private static bool Supported(Document document) =>
        document.Owner == Owner && document.Format == Format;

    private static string Digest(Stream input) =>
        Convert.ToHexStringLower(SHA256.HashData(input));

    private static object Run(Request job, string directory)
    {
        if (job.Action is "save-study" or "open-study")
            return Study(job, directory);
        bool listing = job.Action == "list";
        bool creating = job.Action == "create";
        bool extracting = job.Action == "extract";
        bool revising = job.Action == "revise";
        if ((!listing && !creating && !extracting && !revising && job.Action != "add")
            || (job.Revision != null && !listing && !extracting)
            || (job.Document != null) != (extracting || revising))
            throw new InvalidDataException("Invalid project action or document selection.");

        // Keep a Windows read lock through verification and staging of the new copy.
        using var source = creating ? null : File.OpenRead(job.Project!);
        var fingerprint = source == null ? null : Digest(source);
        if (source != null && (!listing || job.Expected != null) && job.Expected != fingerprint)
            throw new InvalidDataException("Project changed. Inspect the current file and select the document again.");

        var storage = new ChunkStore(directory);
        var state = creating
            ? ProjectState.New(Guid.NewGuid(), "ANVIL analysis")
            : Portable.Open(job.Project!, listing ? null : storage).Project;
        var documents = job.Revision == null ? state.Documents :
            (state.History.SingleOrDefault(r => r.Id == job.Revision)
                ?? throw new InvalidDataException("Unknown revision.")).Documents;
        if (listing)
            return new
            {
                project = state.Id, generation = state.Generation, snapshot = fingerprint, revision = job.Revision,
                history = state.History.Select(r => new { id = r.Id, name = r.Name, created = r.CreatedUtc }),
                documents = documents.Select(d => new
                {
                    id = d.Id, name = d.Name, owner = d.Owner, format = d.Format,
                    sequence = d.Sequence, bytes = d.Data.Bytes, sha256 = d.Data.Digest.ToLowerInvariant(),
                    supported = Supported(d) && d.Data.Bytes is > 0 and <= MaxModel
                })
            };

        var selected = documents.SingleOrDefault(d => d.Id == job.Document && Supported(d));
        if ((extracting || revising) && selected == null)
            throw new InvalidDataException("Select an ANVIL model with the supported owner and format.");
        if (extracting)
        {
            if (selected!.Data.Bytes is <= 0 or > MaxModel)
                throw new InvalidDataException("Model exceeds the transfer limit or is empty.");
            using var target = new FileStream(job.Output!, FileMode.CreateNew, FileAccess.Write, FileShare.None);
            storage.CopyTo(selected.Data, target);
            target.Flush(true);
            return new { document = selected.Id, sha256 = selected.Data.Digest.ToLowerInvariant() };
        }

        using var model = File.OpenRead(job.Model!);
        if (model.Length is <= 0 or > MaxModel || Digest(model) != job.ModelDigest)
            throw new InvalidDataException("Model changed since validation. Select the saved model again.");
        model.Position = 0;
        var content = storage.Put(model);
        var current = selected == null
            ? new Document(Guid.NewGuid(), Path.GetFileName(job.Model!), Owner, Format, Release, 0, content)
            : selected with { Data = content, Sequence = checked(selected.Sequence + 1), Producer = Release };
        Document[] next = revising
            ? documents.Select(d => d.Id == current.Id ? current : d).ToArray()
            : [.. documents, current];
        if (!creating)
        {
            var checkpoint = new Revision(Guid.NewGuid(), state.Parent, "Before ANVIL " + job.Action,
                DateTimeOffset.UtcNow, state.Documents);
            state = state with { History = [.. state.History, checkpoint], Parent = checkpoint.Id };
        }
        state = state with { Documents = next, Generation = checked(state.Generation + 1) };
        // VALINOR performs the independent reopen and content verification.
        Portable.WriteNew(job.Output!, Snapshot.Pin(state), storage);
        using var output = File.OpenRead(job.Output!);
        return new
        {
            snapshot = Digest(output), project = state.Id, document = current.Id,
            generation = state.Generation, sequence = current.Sequence,
            sha256 = current.Data.Digest.ToLowerInvariant()
        };
    }

    private static int Main(string[] args)
    {
        try
        {
            if (args is ["--probe" or "--workbench" or "--standalone"])
                return Desktop.LaunchAsync(args[0]).GetAwaiter().GetResult();
            if (args is ["--hosted" or "--review"])
            {
                Review.RunAsync(Console.OpenStandardInput(), Console.OpenStandardOutput()).GetAwaiter().GetResult();
                return 0;
            }
            if (args.Length != 0) throw new InvalidDataException("Unexpected arguments.");
            Console.InputEncoding = Console.OutputEncoding = new UTF8Encoding(false, true);
            var job = JsonSerializer.Deserialize<Request>(Console.ReadLine() ?? "", new JsonSerializerOptions
            {
                AllowDuplicateProperties = false, UnmappedMemberHandling = JsonUnmappedMemberHandling.Disallow,
                RespectNullableAnnotations = true, RespectRequiredConstructorParameters = true
            }) ?? throw new InvalidDataException("Missing transfer request.");
            var scratch = Directory.CreateTempSubdirectory("anvil-project-");
            try { Console.WriteLine(JsonSerializer.Serialize(Run(job, scratch.FullName))); }
            finally { scratch.Delete(true); }
            return 0;
        }
        catch (Exception error)
        {
            Console.Error.WriteLine(error.Message);
            return 1;
        }
    }
}
