using System.Text.Json;
using System.Text.Json.Serialization;
using Valinor.Protocol;

namespace AnvilBridge;

// A hosted process receives a small review record. It never runs a transfer or follows a path.
internal static class Review
{
    private static readonly HashSet<string> Kinds = new(StringComparer.Ordinal)
    {
        "airframe_shell", "airframe_shell_draft", "beam_cantilever", "bonded_assembly", "bonded_bar",
        "composite_laminate_section", "contact_sensitivity", "displacement_static",
        "fenics_precice_thermal_reference", "flat_shell", "forced_dynamics", "forced_joint_study",
        "forced_mode_study", "forced_time_study", "frame2d", "harmonic_frequency_refinement",
        "harmonic_reconstruction", "harmonic_sensitivity", "laminate_editor_draft",
        "layered_composite_case", "mesh_project", "mesh_project_study", "modal_study",
        "moose_conduction", "moose_mesh_study", "nonlinear_study", "planar_contact",
        "planar_contact_mesh", "planar_geometry", "planar_mesh", "plane_stress", "plate_study",
        "pressure_surface", "prestressed_modal", "refined_box_mesh", "shell_draft", "shell_panel",
        "solid3d", "solid_eigen", "solid_geometry", "solid_mesh", "solid_nonlinear", "steady_thermal",
        "steady_thermal_solid", "strength_assessment", "structural_project", "thermal_bar",
        "thermoelastic_setup", "thermoelastic_solid", "transient_thermal_bar", "transient_thermal_solid",
        "transient_thermal_timestep_study", "workflow"
    };

    private sealed record Summary(string Schema, string Kind, int Bytes, string Sha256,
        int Nodes, int Elements, int Bodies, int Cases, int Supports, int Loads);

    private static void ValidateText(string text)
    {
        if (text.Length is < 1 or > 4096) throw new InvalidDataException("Invalid review length.");
        var data = JsonSerializer.Deserialize<Summary>(text, new JsonSerializerOptions
        {
            PropertyNamingPolicy = JsonNamingPolicy.CamelCase,
            UnmappedMemberHandling = JsonUnmappedMemberHandling.Disallow,
            AllowDuplicateProperties = false,
            RespectRequiredConstructorParameters = true,
            RespectNullableAnnotations = true,
            MaxDepth = 2
        });
        if (data is null || data.Schema != "anvil-review/1" || !Kinds.Contains(data.Kind)
            || data.Bytes is < 1 or > 134217728 || data.Sha256.Length != 64
            || !data.Sha256.All(char.IsAsciiHexDigitLower)
            || data.Nodes < 0 || data.Elements < 0 || data.Bodies < 0
            || data.Cases < 0 || data.Supports < 0 || data.Loads < 0)
            throw new InvalidDataException("Invalid ANVIL review.");
    }

    internal static async Task RunAsync(Stream input, Stream output)
    {
        int request = 0;
        Guid document = Guid.Empty;
        Draft? current = null;
        while (await Wire.ReadAsync(input, CancellationToken.None) is { } packet)
        {
            if (!packet.Matches(Program.Owner, Program.Release)
                || packet.Sequence != 0 || packet.Request != checked(++request))
                throw new InvalidDataException("Incompatible review session.");
            packet.Value?.Validate();
            switch (packet.Kind)
            {
                case "Hello" when request == 1 && packet.Document == Guid.Empty && packet.Value is null:
                    break;
                case "OpenDocument" when request == 2 && packet.Document != Guid.Empty && packet.Value != null:
                    ValidateText(packet.Value.Text);
                    document = packet.Document;
                    current = packet.Value;
                    break;
                case "Checkpoint" when current != null && packet.Document == document
                    && packet.Value?.Text == current.Text:
                    current = packet.Value;
                    break;
                case "Undo" when current != null && packet.Document == document && packet.Value is null:
                    break;
                default:
                    throw new InvalidDataException("Invalid request for a read-only ANVIL review.");
            }
            await Wire.WriteAsync(output, packet with
            {
                Kind = current == null ? "Ready" : "State", Value = current
            }, CancellationToken.None);
        }
    }
}
