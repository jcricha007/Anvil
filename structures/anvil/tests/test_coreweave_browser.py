import tkinter as tk
from tkinter import ttk
from anvil.composite_laminate_archives import save_laminate_run
from anvil.coreweave_review import review
from test_coreweave_review import skin


def test_open_without_changing_selection(skin, tmp_path, monkeypatch):
    from oxcart_coreweave.study_ui import browser
    from oxcart_coreweave.analysis_study import Study
    index = tmp_path/'study.cwstudy'
    folder = save_laminate_run(skin, tmp_path)
    study = Study(index)
    study.add(folder, review(folder), 'First')
    study.save()
    original = index.read_bytes()
    app = tk.Tk()
    app.withdraw()
    try:
        shown = []
        monkeypatch.setattr('tkinter.filedialog.askopenfilename',lambda **kw:'')
        assert browser(app, review, None) is None
        monkeypatch.setattr('tkinter.filedialog.askopenfilename',lambda **kw:str(index))
        view = browser(app, review, lambda *args: shown.append(args))
        children = view.winfo_children()
        next(w for w in children if isinstance(w, tk.Listbox)).selection_set(0)
        next(w for w in children if isinstance(w, ttk.Button) and w['text']=='Open').invoke()
        assert shown[0][0][1]['selected'] and index.read_bytes() == original
    finally:
        app.destroy()
