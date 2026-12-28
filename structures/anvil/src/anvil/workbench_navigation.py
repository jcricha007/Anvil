"""Small, desktop-independent decisions for the active-solid workflow."""
from dataclasses import dataclass


@dataclass(frozen=True)
class WorkflowStep:
    title: str
    detail: str
    action: str
    panel: str


def next_step(*, busy=False, has_mesh=False, surface_only=False, geometry_dirty=False,
              supports=0, loads=0, analysis="Static", has_results=False):
    if busy:
        return WorkflowStep("Analysis in progress", "You can cancel the active job below.", "Working…", "")
    if surface_only:
        return WorkflowStep("Create a volume mesh", "The imported surface is a preview. Mesh it before assigning supports.", "Open import tools", "Import and exchange")
    if not has_mesh or geometry_dirty:
        return WorkflowStep("Geometry and mesh", "Generate a volume mesh from the current geometry, or open an existing model.", "Prepare geometry", "Geometry and mesh")
    if has_results:
        return WorkflowStep("Review results", "Inspect fields and physical checks; export the selected result when ready.", "Review results", "results")
    if not supports:
        return WorkflowStep("Assign supports", "Select a face in the viewport or model tree, then constrain its motion.", "Set supports", "Material, supports and loads")
    if analysis == "Modal" and loads:
        return WorkflowStep("Prepare unloaded modes", "The modal workflow requires loads to be cleared while keeping supports.", "Review modal setup", "Analysis and mode shapes")
    if analysis != "Modal" and not loads:
        return WorkflowStep("Assign loads", "Select a face, choose force or inward pressure, then add the load.", "Set loads", "Material, supports and loads")
    return WorkflowStep("Inputs assigned", "Review material, analysis and solver settings. Native validation runs when solving.", "Review analysis", "Analysis and mode shapes")


def menu_group(label):
    if label.startswith(("Export", "Open model", "Save model", "Open checked run")):
        return "File"
    if label.startswith(("Review", "Harmonic archive")):
        return "Results"
    if "stud" in label.lower() or "sensitivity" in label.lower():
        return "Studies"
    return "Analysis"
