"""Optional Matplotlib views, reusable without Tk or a display server."""

import numpy as np
from matplotlib.figure import Figure
from matplotlib.tri import Triangulation
from matplotlib.ticker import ScalarFormatter

from .inspection import ELEMENT_COMPONENT_FIELDS
from .models import AnalysisCase, AnalysisResult
from .reporting import summarize_result, support_band_mask

RESULT_FIELDS = ("Mesh", "Displacement magnitude", "Displacement X", "Displacement Y",
                 "Von Mises stress", "Von Mises outside support band", *ELEMENT_COMPONENT_FIELDS)


def draw_case(figure: Figure, case: AnalysisCase, result: AnalysisResult | None = None,
              *, field="Mesh", deformation_scale=1.0, support_exclusion_distance_m=None, selected_element=None):
    if field == "Displacement":
        field = "Displacement magnitude"  # 0.1 caller compatibility
    if field not in RESULT_FIELDS:
        raise ValueError(f"Unknown result field: {field}")
    if not np.isfinite(deformation_scale) or deformation_scale < 0:
        raise ValueError("Deformation scale must be finite and nonnegative.")
    if selected_element is not None and (type(selected_element) is not int or not 0 <= selected_element < len(case.triangles)):
        raise ValueError("Selected element must be a valid zero-based element ID.")
    summary = summarize_result(case, result, support_exclusion_distance_m=support_exclusion_distance_m) if result else None
    figure.clear()
    ax = figure.add_subplot(111)
    xy = np.array(case.nodes)
    tri = np.array(case.triangles)
    view = xy
    if result is not None:
        view = xy + np.array(result.displacement_m)*deformation_scale
        ax.triplot(xy[:, 0], xy[:, 1], tri, color="#cbd5e1", linewidth=0.4, alpha=0.8)
        if field.startswith("Von Mises"):
            mask = support_band_mask(case, summary.support_exclusion_distance_m) if field.endswith("support band") else np.zeros(len(tri), dtype=bool)
            ax.tripcolor(Triangulation(*view.T, tri), facecolors=np.ones(len(tri)), cmap="Greys", vmin=0, vmax=2)
            if not mask.all():
                artist = ax.tripcolor(Triangulation(*view.T, tri, mask=mask), facecolors=np.array(result.element_von_mises_pa)/1e6,
                                      shading="flat", cmap="viridis")
                figure.colorbar(artist, ax=ax, label="Element von Mises [MPa]")
            else:
                ax.text(0.5, 0.9, "All elements are in the support band", transform=ax.transAxes, ha="center")
            peak = np.asarray(summary.global_peak_centroid_m) + np.asarray(result.displacement_m)[tri[summary.global_peak_element]].mean(axis=0)*deformation_scale
            ax.scatter(*peak, marker="x", color="#dc2626", s=45, label="Raw stress peak", zorder=5)
        elif field in ELEMENT_COMPONENT_FIELDS:
            attribute, component, factor, label = ELEMENT_COMPONENT_FIELDS[field]
            values = np.asarray(getattr(result, attribute))[:, component]*factor
            limit = max(float(np.max(np.abs(values))), 1e-12)
            artist = ax.tripcolor(Triangulation(*view.T, tri), facecolors=values,
                                 shading="flat", cmap="coolwarm", vmin=-limit, vmax=limit)
            figure.colorbar(artist, ax=ax, label=label)
        elif field.startswith("Displacement"):
            if field == "Displacement magnitude":
                values = np.linalg.norm(result.displacement_m, axis=1)*1000
                style = {"cmap": "viridis"}
                label = "Displacement magnitude [mm]"
            else:
                component = 0 if field.endswith("X") else 1
                values = np.asarray(result.displacement_m)[:, component]*1000
                limit = max(float(abs(values).max()), 1e-12)
                style = {"cmap": "coolwarm", "vmin": -limit, "vmax": limit}
                label = f"Signed u{'x' if component == 0 else 'y'} [mm]"
            artist = ax.tripcolor(Triangulation(*view.T, tri), values, shading="gouraud", **style)
            figure.colorbar(artist, ax=ax, label=label)
        ax.triplot(view[:, 0], view[:, 1], tri, color="#334155", linewidth=0.35)
        title = f"{field} · deformation ×{deformation_scale:g}"
    else:
        ax.triplot(xy[:, 0], xy[:, 1], tri, color="#334155", linewidth=0.5)
        title = "Mesh · undeformed"
    if selected_element is not None:
        points = view[tri[selected_element][[0, 1, 2, 0]]]
        ax.plot(*points.T, color="#f97316", linewidth=2.3, label=f"Element {selected_element}", zorder=6)
    fixed = sorted({c.node for c in case.constraints})
    ax.scatter(xy[fixed, 0], xy[fixed, 1], marker="s", s=16, color="#0f766e", label="Constrained nodes")
    forces = np.zeros_like(xy)
    for load in case.loads:
        forces[load.node] += (load.fx_n, load.fy_n)
    active = np.any(forces != 0, axis=1)
    if active.any():
        force_scale = np.linalg.norm(forces[active], axis=1).max()
        arrows = forces[active]/force_scale*np.ptp(xy, axis=0).max()*0.08
        ax.quiver(xy[active, 0], xy[active, 1], arrows[:, 0], arrows[:, 1],
                  angles="xy", scale_units="xy", scale=1, color="#dc2626", width=0.004)
    ax.set(title=title, xlabel="x [m]", ylabel="y [m]", aspect="equal")
    ax.margins(0.12)
    ax.legend(loc="upper right", fontsize=8)
    figure.tight_layout()
    return ax


def _study_y_range(ax):
    """Keep numerical noise from becoming a visually large convergence trend."""
    values = np.concatenate([np.asarray(line.get_ydata(), dtype=float) for line in ax.lines]) if ax.lines else np.array([])
    values = values[np.isfinite(values)]
    if values.size:
        low, high = float(values.min()), float(values.max())
        magnitude = max(abs(low), abs(high))
        if high-low <= magnitude*1e-9 or magnitude == 0:
            pad = magnitude*.02 if magnitude else 1e-6
            ax.set_ylim(low-pad, high+pad)
    formatter = ScalarFormatter(useOffset=False, useMathText=True)
    formatter.set_powerlimits((-4, 5))
    ax.yaxis.set_major_formatter(formatter)


def draw_study(figure: Figure, report):
    """Show response convergence separately from raw/filtered stress trends."""
    figure.clear()
    from .studies import METRIC_LABELS
    from .project_studies import PROJECT_METRIC_LABELS
    labels = {**METRIC_LABELS, **PROJECT_METRIC_LABELS}
    left, right = figure.subplots(1, 2)
    rows, metric = report.levels, report.request.metric
    x = [row.elements for row in rows]
    scale = 1 if metric == "strain_energy_j" else 1000
    unit = "J" if scale == 1 else "mm"
    left.plot(x, [getattr(row, metric)*scale for row in rows], "o-", color="#0f766e")
    left.set(ylabel=f"{labels[metric]} [{unit}]", title=f"Response · {report.stop_reason.replace('_', ' ')}")
    region = getattr(report.request, "monitor_edge_region", None)
    if region and metric.startswith("region_mean"):
        left.set_title(f"Response · {report.stop_reason.replace('_', ' ')}\nRegion: {region}", fontsize=10)
    right.plot(x, [row.global_max_von_mises_pa/1e6 for row in rows], "o-", label="Raw peak")
    right.plot(x, [row.away_from_supports_max_von_mises_pa/1e6 if row.away_from_supports_max_von_mises_pa is not None else np.nan for row in rows], "s--", label="Outside support band")
    right.set(ylabel="Element von Mises [MPa]", title=f"Stress · support band {report.request.support_exclusion_distance_m:g} m")
    solver = f"{rows[0].backend} {rows[0].backend_version}" if rows else report.request.backend
    figure.suptitle(f"Mesh study · {solver} · response tolerance does not certify stress", fontsize=10)
    if rows:
        right.legend(fontsize=8)
    for ax in (left, right):
        _study_y_range(ax)
        ax.set_xlabel("Triangles")
        if x:
            ax.set_xscale("log", base=4)
            ax.set_xticks(x, [f"{count:,}" for count in x])
        ax.grid(alpha=0.2)
    figure.tight_layout()
    return left, right


def draw_mesh(figure: Figure, mesh, region_kind=None, region_name=None):
    """Preview an unconstrained mesh and highlight a named region in SI units."""
    from .mesh import MeshDefinition
    mesh = MeshDefinition.model_validate(mesh.model_dump())
    figure.clear()
    ax = figure.add_subplot(111)
    xy, tri = np.asarray(mesh.nodes), np.asarray(mesh.triangles)
    ax.triplot(*xy.T, tri, color="#64748b", linewidth=0.6)
    if region_kind is not None:
        groups = {"nodes": mesh.node_regions, "edges": mesh.edge_regions, "elements": mesh.element_regions}
        members = groups[region_kind][region_name]
        if region_kind == "nodes":
            ax.scatter(*xy[members].T, color="#dc2626", s=28)
        elif region_kind == "edges":
            from matplotlib.collections import LineCollection
            ax.add_collection(LineCollection(xy[np.asarray(members)], colors="#dc2626", linewidths=3))
        else:
            ax.tripcolor(Triangulation(*xy.T, tri[members]), facecolors=np.ones(len(members)), color="#f59e0b", alpha=0.5)
    title = mesh.name if region_kind is None else f"{region_kind}: {region_name}"
    ax.set(title=title, xlabel="x [m]", ylabel="y [m]", aspect="equal")
    ax.margins(0.1)
    figure.tight_layout()
    return ax
