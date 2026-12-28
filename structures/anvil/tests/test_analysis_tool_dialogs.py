from types import SimpleNamespace
from anvil import analysis_tool_dialogs as tools


def test_lazy_tools_preserve_host_worker_tracking(monkeypatch):
    calls = []
    class Dialog:
        def __init__(self, parent): self.busy = True; self.parent = parent
        def exec(self): calls.append(self); return 7
    monkeypatch.setattr(tools, 'import_module', lambda name: SimpleNamespace(**{
        row[3]: Dialog for row in tools.TOOLS.values()}))
    app = SimpleNamespace(busy=False)
    for key in tools.TOOLS:
        assert tools.open_tool(app, key) == 7
        assert app._skyfall_pressure_dialog is calls[-1]
    count = len(calls)
    app.busy = True
    tools.open_tool(app, next(iter(tools.TOOLS)))
    assert len(calls) == count
