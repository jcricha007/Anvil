"""Lazy workbench entry points for independently saved analysis tools."""
from importlib import import_module

TOOLS = {
    'pressure_history': ('Exchange', 'CFD pressure load histories', 'anvil.pressure_history_ui', 'PressureHistoryDialog'),
    'general_fsi': ('Exchange', '3D quasi-static FSI', 'anvil.general_fsi_ui', 'GeneralFSIDialog'),
    'laminate': ('Studies', 'Composite laminate sections', 'anvil.composite_laminate_ui', 'LaminateSectionDialog'),
    'layered_composite': ('Studies', 'Layered composite FE', 'anvil.layered_composite_ui', 'LayeredCompositeDialog'),
    'shell': ('Studies', 'Shell panels', 'anvil.shell_ui', 'ShellPanelDialog'),
    'airframe_shell': ('Studies', 'Curved and joined airframe shells', 'anvil.airframe_shell_ui', 'AirframeShellDialog'),
    'strength': ('Results', 'Strength assessment', 'anvil.strength_ui', 'StrengthAssessmentDialog'),
    'pressure_campaign': ('Exchange', 'Pressure load campaigns', 'anvil.pressure_campaign_ui', 'PressureCampaignDialog'),
    'pressure_campaign_run': ('Exchange', 'Run pressure load campaign', 'anvil.pressure_campaign_run_ui', 'PressureCampaignRunDialog'),
}


def open_tool(app, key):
    if app.busy:
        return
    _, _, module, name = TOOLS[key]
    dialog = getattr(import_module(module), name)(app)
    # The shared host waits for both a modal editor and any worker awaiting
    # cancellation. Opening these tools never declares a completed solid job.
    app._skyfall_pressure_dialog = dialog
    return dialog.exec()


def install_tools(app, menus):
    for key, (group, label, _, _) in TOOLS.items():
        action = menus[group].addAction(label)
        action.triggered.connect(lambda checked=False, name=key: open_tool(app, name))
        app.workflow_actions.append((group, action))
