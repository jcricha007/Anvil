"""Shared report and viewport projections. Keep original case fields independent."""
from html import escape
import math


def layers(data):
    result = data["results"]
    kind = data["study"]
    if kind == "modal_test":
        return {f'Test {p["test"]} / model {p["predicted_mode"]} relative motion': p["relative_motion"]
                for p in result["pairs"]}
    if kind == "feedback":
        return {"Assumed feedback / peak motion [mm]": result["motion_mm"]}
    if kind in ("loaded_sweep", "pulse"):
        peak = result["largest_sample"]
        label = f'{peak["hz"]:.6g} Hz' if kind == "loaded_sweep" else f'{peak["time_s"]:.6g} s'
        return {f'Dynamic / {label} / peak [mm]': peak["members_mm"]}
    if kind == "pressure_balance":
        return {f"Load audit / {key} motion [mm]": result[key]["member_motion_mm"]
                for key in ("mechanical", "pressure", "combined")}
    if kind in ("thermal", "environment"):
        members = result["final_members"]
        return {f"Thermal / final {title}": {n: r[key] for n, r in members.items()}
                for title, key in (("maximum [K]", "max_k"), ("motion [mm]", "motion_mm"),
                                   ("peak von Mises [Pa]", "peak_vm_pa"))}
    if kind == "vibration":
        peak = result["largest_sample"]
        return {f'Sweep / {peak["hz"]:.6g} Hz / peak [mm]': peak["members_mm"]}
    if kind == "campaign":
        maps = {"Envelope / member peak [MPa]": {n: v["stress_mpa"] for n, v in result["envelope"].items()},
                "Envelope / member motion [mm]": {n: v["motion_mm"] for n, v in result["envelope"].items()}}
        for row in result["cases"]:
            maps[f'Case {row["name"]} / member peak [MPa]'] = {
                n: v["stress_mpa"] for n, v in row["members"].items()}
        return maps
    if kind in ("modes", "buckling"):
        return {f"Mode {i} / relative member motion": r["relative_motion"]
                for i, r in enumerate(result["modes"], 1)}
    if kind == "routes":
        affected = {r["name"]: r["affected"] for r in result["single_losses"] if r["kind"] == "member"}
        return {"Members cut off by loss": affected} if affected else {}
    if kind in ("materials", "failure"):
        maps = {"Trial / member motion [mm]": result["motion_mm"]}
        if kind == "failure":
            maps["Ply / maximum utilization"] = {n: r["utilization"] for n, r in result["bindings"].items()}
        return maps
    if kind == "fatigue":
        return {"Fatigue / block damage": {result["member"]: result["damage"]}}
    if kind == "measurements":
        maximum = {}
        for r in result["readings"]:
            key = r["member"]
            maximum[key] = max(maximum.get(key, 0.), abs(r["error_mm"])/r["tolerance_mm"])
        return {"Measurement / error over tolerance": maximum}
    return {}


def display(key):
    return str(key).replace("_", " ")


def table(value):
    if isinstance(value, dict):
        entries = value.items()
    elif isinstance(value, list):
        entries = enumerate(value, 1)
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("Nonfinite report value.")
        return f"{value:.8g}"
    else:
        return escape("Unassessed" if value is None else str(value))
    return "<table>"+"".join("<tr><th>"+escape(display(key))+"</th><td>"+table(v)+"</td></tr>"
                              for key, v in entries)+"</table>"


def html(receipt):
    from .fitted_case import digest
    data = receipt["data"]
    if digest(data) != receipt["sha256"]:
        raise ValueError("Reopen the study. The result changed.")
    title = escape(data["study"].title())
    identity = {k: data[k] for k in ("pin", "report")}
    identity["study digest"] = receipt["sha256"]
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<title>ANVIL | {title}</title>
<style>
body{{font:15px/1.45 'Segoe UI',sans-serif;color:#182535;max-width:1120px;margin:3em auto;padding:0 1em}}
h1,h2{{color:#15536a}}h2{{border-top:2px solid #91c9d1;padding-top:.5em}}
table{{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}}
td,th{{padding:.35em .55em;text-align:left;vertical-align:top;border:1px solid #d3dce4;
overflow-wrap:anywhere;white-space:pre-wrap}}th{{width:26%;background:#f1f6fa}}
@media print{{body{{margin:0;font-size:10pt}}h2{{break-after:avoid}}}}
</style><main><h1>ANVIL / {title}</h1>
<p>Installed assembly review. Confirm constraints, material sources, load history and mesh convergence
before interpreting local values. Each trial uses the identified linear baseline independently.</p>
<h2>Review</h2><p>{escape(data.get("assumptions",""))}</p>{table(data["results"])}
<h2>Submitted inputs</h2>{table(data["inputs"])}
<h2>Retained identities</h2>{table(identity)}</main></html>"""
