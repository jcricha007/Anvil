import json
import tkinter as tk
from tkinter import ttk

from test_coreweave_sandwich_zone import sandwich,SETUP


def test_menu_cancel_solve_and_review(sandwich, tmp_path, monkeypatch):
    from oxcart_coreweave.geometry_project import decode_project
    from oxcart_coreweave.geometry_workbench import GeometryWorkbench
    from oxcart_coreweave.panel_ui import panel_menu
    root = tk.Tk()
    root.withdraw()
    try:
        app = GeometryWorkbench(root)
        app.install_project(decode_project(sandwich()))
        app.dirty = True
        failures = []
        root.report_callback_exception = lambda *args:failures.append(args)
        menu = panel_menu(app,ttk.Frame(root))
        request = tmp_path/'request.json'
        folder = tmp_path/'analysis'
        request.write_text(json.dumps(dict(case='test',setup=dict(SETUP,nx=4),policy={})))
        monkeypatch.setattr('tkinter.filedialog.askopenfilename',lambda **kw:str(request))
        monkeypatch.setattr('tkinter.filedialog.asksaveasfilename',lambda **kw:str(folder))
        monkeypatch.setattr('tkinter.messagebox.askokcancel',lambda *args,**kw:False)
        menu.invoke(0)
        assert not folder.exists()
        monkeypatch.setattr('tkinter.messagebox.askokcancel',lambda *args,**kw:True)
        menu.invoke(0)
        assert not failures and (folder/'view.cwmap').is_file() and app.dirty, app.notice.get()
        monkeypatch.setattr('tkinter.filedialog.askdirectory',lambda **kw:str(folder))
        menu.invoke(1)
        assert not failures and any(isinstance(w,tk.Toplevel) and 'Recomputed' in w.title()
                                    for w in root.winfo_children()),app.notice.get()
    finally:
        root.destroy()
