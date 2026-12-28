"""UI-independent export of the checked translational participation table."""

import csv


def write_participation_csv(participation, path):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            [
                "mode",
                "frequency_hz",
                "axis",
                "unit_peak_generalized_mass_kg",
                "participation_sqrt_kg",
                "effective_mass_kg",
                "effective_mass_fraction",
                "cumulative_mass_fraction",
                "free_dof_reference_mass_kg",
                "physical_mesh_mass_kg",
                "convention",
            ]
        )
        for row in participation["modes"]:
            for i, axis in enumerate("XYZ"):
                writer.writerow(
                    [
                        row["mode"],
                        row["frequency_hz"],
                        axis,
                        row["unit_peak_generalized_mass_kg"],
                        *[
                            row[k][i]
                            for k in (
                                "participation_sqrt_kg",
                                "effective_mass_kg",
                                "effective_mass_fraction",
                                "cumulative_mass_fraction",
                            )
                        ],
                        participation["reference_mass_kg"][i],
                        participation["physical_mesh_mass_kg"],
                        participation["convention"],
                    ]
                )
