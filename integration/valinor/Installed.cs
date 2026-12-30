using System.Text.Json;
using Valinor.Projects;

namespace AnvilBridge;

internal static partial class Program
{
    private const string StudyFormat = "anvil-installed/1";
    private const string FileFormat = "anvil-installed-file/1";

    // Only GUIDs cross the filesystem boundary here. Native names are checked in Python.
    private static Dictionary<Guid, string> Attachments(Stream manifest)
    {
        if (manifest.Length is <= 0 or > 16777216) throw new InvalidDataException("Invalid manifest size.");
        using var json = JsonDocument.Parse(manifest, new JsonDocumentOptions { AllowDuplicateProperties = false });
        var root = json.RootElement;
        if (root.GetProperty("format").GetString() != StudyFormat)
            throw new InvalidDataException("Unsupported study format.");
        var files = new Dictionary<Guid, string>();
        foreach (var f in root.GetProperty("files").EnumerateArray())
        {
            var hash = f.GetProperty("sha256").GetString();
            var key = f.GetProperty("id").GetGuid();
            if (key == Guid.Empty || hash is not { Length: 64 } || !hash.All(char.IsAsciiHexDigitLower)
                || !files.TryAdd(key, hash)) throw new InvalidDataException("Invalid attachment identity.");
        }
        if (files.Count == 0) throw new InvalidDataException("Empty installed study.");
        return files;
    }

    private static object Study(Request job, string directory)
    {
        bool saving = job.Action == "save-study";
        if (job.Output is null || saving != (job.Model is not null) ||
            (saving && job.Revision != null) || (!saving && (job.Project == null || job.Document == null)))
            throw new InvalidDataException("Invalid installed study request.");
        using var source = job.Project == null ? null : File.OpenRead(job.Project);
        if ((source == null ? null : Digest(source)) != job.Expected)
            throw new InvalidDataException("Project changed. Inspect the current project again.");
        var storage = new ChunkStore(directory);
        var state = source == null ? ProjectState.New(Guid.NewGuid(), "ANVIL installed study")
                                   : Portable.Open(job.Project!, storage).Project;
        var docs = job.Revision == null ? state.Documents :
            (state.History.SingleOrDefault(r => r.Id == job.Revision)
              ?? throw new InvalidDataException("Unknown revision.")).Documents;
        var id = job.Document ?? Guid.NewGuid();
        var prior = docs.SingleOrDefault(d => d.Id == id && d.Owner == Owner && d.Format == StudyFormat);
        if (job.Document != null && prior == null) throw new InvalidDataException("Select an installed study.");
        var old = new HashSet<Guid>();
        var byId = docs.ToDictionary(d => d.Id);
        if (prior != null)
        {
            if (prior.Data.Bytes > 16777216) throw new InvalidDataException("Study manifest too large.");
            using var manifest = new MemoryStream();
            storage.CopyTo(prior.Data, manifest);
            manifest.Position = 0;
            foreach (var (key, hash) in Attachments(manifest))
            {
                if (!byId.TryGetValue(key, out var file) || file.Owner != Owner || file.Format != FileFormat ||
                    file.Name != $"{id:N}-{key:N}" || file.Data.Digest.ToLowerInvariant() != hash)
                    throw new InvalidDataException($"Missing or changed study attachment {key}.");
                old.Add(key);
                if (!saving)
                {
                    using var stream = File.Open(Path.Combine(job.Output, key.ToString("N")), FileMode.CreateNew);
                    storage.CopyTo(file.Data, stream);
                }
            }
            if (!saving)
            {
                using var output = File.Open(Path.Combine(job.Output, "manifest.json"), FileMode.CreateNew);
                manifest.Position = 0;
                manifest.CopyTo(output);
                return new { document = id, sha256 = prior.Data.Digest.ToLowerInvariant() };
            }
        }
        var next = docs.Where(d => d.Id != id && !old.Contains(d.Id)).ToList();
        using var input = File.OpenRead(job.Model!);
        if (Digest(input) != job.ModelDigest) throw new InvalidDataException("Study changed.");
        input.Position = 0;
        foreach (var (key, hash) in Attachments(input))
        {
            using var stream = File.OpenRead(Path.Combine(Path.GetDirectoryName(job.Model!)!, key.ToString("N")));
            var content = storage.Put(stream);
            if (content.Digest.ToLowerInvariant() != hash || byId.ContainsKey(key))
                throw new InvalidDataException($"Changed or duplicate attachment {key}.");
            next.Add(new Document(key, $"{id:N}-{key:N}", Owner, FileFormat, Release, 0, content));
        }
        input.Position = 0;
        var record = new Document(id, prior?.Name ?? "Installed assembly", Owner, StudyFormat, Release,
                                  checked((prior?.Sequence ?? -1) + 1), storage.Put(input));
        next.Add(record);
        if (source != null)
        {
            var revision = new Revision(Guid.NewGuid(), state.Parent, "Before ANVIL installation update",
                                        DateTimeOffset.UtcNow, state.Documents);
            state = state with { History = [.. state.History, revision], Parent = revision.Id };
        }
        state = state with { Documents = next.ToArray(), Generation = checked(state.Generation + 1) };
        Portable.WriteNew(job.Output, Snapshot.Pin(state), storage);
        using var saved = File.OpenRead(job.Output);
        return new { document = id, project = state.Id, snapshot = Digest(saved), sequence = record.Sequence,
                     sha256 = record.Data.Digest.ToLowerInvariant() };
    }
}
