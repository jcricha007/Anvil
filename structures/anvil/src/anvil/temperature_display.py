"""Temperature colors only; native fields and physical checks are never rounded."""

import numpy as np


def temperature_plot_options(values, title):
    """Use one color below one part per billion of the Kelvin value.

    This is a display resolution, not a solver acceptance tolerance. Keep the
    actual range visible and leave the scalar array intact for probes/exports.
    """
    values = np.asarray(values, dtype=float)
    low, high = float(values.min()), float(values.max())
    span = high - low
    options = dict(scalars="temperature_k", preference="point", show_edges=True,
                   cmap="turbo", clim=(low, high), name="field",
                   scalar_bar_args={"title": title, "color": "white", "fmt": "%.12g"})
    if span <= 1e-9 * max(1.0, abs(low), abs(high)):
        middle = low + span / 2
        # A single swatch and one actual-value annotation avoid both a singular
        # lookup range and a color bar implying a gradient across roundoff.
        options.update(cmap=["#41b6c4"], n_colors=1, clim=(middle-.5, middle+.5),
                       annotations={middle: f"{middle:.9g}"})
        options["scalar_bar_args"]["n_labels"] = 0
        notice = f"Uniform at display precision: {middle:.9g} K; ΔT = {span:.6g} K."
    else:
        notice = f"Temperature range: {low:.12g}–{high:.12g} K; ΔT = {span:.6g} K."
    return options, notice
