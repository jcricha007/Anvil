using System.Text.Json;
using Valinor.Projects;

// Exercise the actual host session implementation independently from the bridge.
// The caller supplies a disposable directory, verified input and a fresh output.
if (args.Length != 3) throw new ArgumentException("Specify scratch, input and new project paths.");
using var session = ProjectSession.Open(args[0], args[1]);
var bytes = new byte[ChunkStore.Size + 517];
new Random(42).NextBytes(bytes);
var attachment = new Document(Guid.NewGuid(), "block.dat", "demo.attachments", "attachment.raw/v1",
    "probe", 0, session.Store.Put(new MemoryStream(bytes)));
var foreign = new Document(Guid.NewGuid(), "same.json", "unrelated", "anvil-model/1",
    "probe", 0, session.Store.PutText("opaque"));
var future = foreign with { Id = Guid.NewGuid(), Owner = "anvil.fea", Format = "anvil-model/2" };
var invalid = foreign with { Id = Guid.NewGuid(), Owner = "anvil.fea" };
session.Edit(state => state with { Documents = [.. state.Documents, attachment, foreign, future, invalid] });
session.Save(args[2]);
var reopened = Portable.Open(args[2]).Project;
if (reopened.Id != session.State.Id || reopened.Documents.Length != session.State.Documents.Length)
    throw new InvalidDataException("The native save did not retain the mixed project.");
Console.WriteLine(JsonSerializer.Serialize(new { foreign.Id, future = future.Id, invalid = invalid.Id }));
