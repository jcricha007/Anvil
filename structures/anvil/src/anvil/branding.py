"""Owned ANVIL identity, isolated from other applications in the same host.

The logo is the approved FEA mesh option 03, exported unchanged by SKYFALL
PR486. Palette tokens interpret the requested black/orange/red/grey identity;
they are not analysis-result colors and do not change plot legends.
"""
from pathlib import Path

BACKGROUND = '#101010'
PANEL = '#202020'
INSET = '#151515'
TEXT = '#eeeeee'
MUTED = '#b8b8b8'
ACCENT = '#ffad66'
SELECTED = '#75331a'
BORDER = '#555555'
LOGO = Path(__file__).parent / 'resources' / 'branding' / 'anvil.png'
LOGO_SIZE = (258, 188)


def load_logo(master, width=120, height=88):
    """No dependency on SKYFALL, global image cache, or project asset paths."""
    import math
    import tkinter as tk
    try:
        source = tk.PhotoImage(master=master, file=str(LOGO))
        if (source.width(), source.height()) != LOGO_SIZE:
            return None
        factor = max(1, math.ceil(source.width() / width), math.ceil(source.height() / height))
        return source.subsample(factor)
    except (OSError, tk.TclError):
        return None


def apply_tk_brand(parent):
    """Style only this widget subtree, never switch the shared interpreter theme.

    Prefixing the existing style preserves its layout and state maps. Root
    options, global fonts and unrelated application widgets remain unchanged.
    """
    from tkinter import ttk, TclError
    style = ttk.Style(parent)
    classes = ('TFrame', 'TLabel', 'TLabelframe', 'TLabelframe.Label',
               'TButton', 'TCheckbutton', 'TRadiobutton', 'TEntry', 'TSpinbox',
               'TCombobox', 'TNotebook', 'TNotebook.Tab', 'Treeview', 'Treeview.Heading',
               'TPanedwindow', 'TScrollbar')
    for cls in classes:
        name = 'Anvil.' + cls
        style.configure(name, background=BACKGROUND, foreground=TEXT,
                        bordercolor=BORDER, lightcolor=BORDER, darkcolor=BORDER)
    for cls in ('TEntry', 'TSpinbox', 'TCombobox', 'Treeview'):
        style.configure('Anvil.' + cls, fieldbackground=INSET, insertcolor=TEXT)
        style.map('Anvil.' + cls, fieldbackground=[('disabled', PANEL), ('readonly', INSET)],
                  foreground=[('disabled', MUTED), ('readonly', TEXT)])
    for cls in ('TButton', 'TCheckbutton', 'TRadiobutton', 'TNotebook.Tab'):
        style.configure('Anvil.' + cls, background=PANEL, focuscolor=ACCENT)
        style.map('Anvil.' + cls, background=[('disabled', PANEL), ('pressed', SELECTED), ('selected', SELECTED), ('active', '#3b2c22')],
                  foreground=[('disabled', MUTED), ('active', ACCENT), ('selected', TEXT)])
    style.map('Anvil.Treeview', background=[('selected', SELECTED)], foreground=[('selected', TEXT)])
    style.configure('Anvil.TLabelframe.Label', foreground=ACCENT)

    # Native Windows elements ignore dark background tokens. Clone clam's
    # drawable elements into this application's namespace instead of switching
    # the interpreter theme (which would also restyle the host and siblings).
    def clone_layout(source, target):
        try:
            raw = style.tk.call('ttk::style', 'theme', 'settings', 'clam',
                                'ttk::style layout ' + source)
        except TclError:
            return

        def parse(raw):
            values = list(style.tk.splitlist(raw))
            result = []
            while values:
                element = values.pop(0)
                options = {}
                while values and str(values[0]).startswith('-'):
                    key, value = values[:2]
                    del values[:2]
                    options[str(key)[1:]] = parse(value) if key == '-children' else value
                owned = 'Anvil.' + str(element)
                if owned not in style.element_names():
                    style.element_create(owned, 'from', 'clam', element)
                result.append((owned, options))
            return result
        style.layout(target, parse(raw))

    for cls in classes:
        clone_layout(cls, 'Anvil.' + cls)
    # Tk prepends orientation before looking up these layouts.
    for cls in ('TScrollbar', 'TScale', 'TPanedwindow', 'TProgressbar'):
        for orientation in ('Horizontal', 'Vertical'):
            target = orientation + '.Anvil.' + cls
            clone_layout(orientation + '.' + cls, target)
            style.configure(target, background=PANEL, troughcolor=INSET,
                            bordercolor=BORDER, lightcolor=BORDER,
                            darkcolor=BORDER, arrowcolor=TEXT)

    def visit(widget):
        if isinstance(widget, ttk.Widget) and 'style' in widget.keys():
            current = str(widget.cget('style')) or widget.winfo_class()
            if not current.startswith('Anvil.'):
                name = 'Anvil.' + current
                if current not in classes:
                    clone_layout(widget.winfo_class(), name)
                    style.configure(name, background=BACKGROUND, foreground=TEXT)
                widget.configure(style=name)
        # Native Text widgets are not touched through interpreter-wide options.
        elif widget.winfo_class() == 'Text':
            widget.configure(background=INSET, foreground=TEXT, insertbackground=TEXT,
                             selectbackground=SELECTED, selectforeground=TEXT)
        for child in widget.winfo_children():
            visit(child)
    visit(parent)


QT_STYLESHEET = '''
QMainWindow,QWidget { background:#101010; color:#eeeeee; font-size:12px; }
QLineEdit,QComboBox,QDoubleSpinBox,QTreeWidget,QTableWidget,QTextEdit,QPlainTextEdit {
 background:#151515; border:1px solid #555555; padding:5px;
 alternate-background-color:#202020;
 selection-background-color:#75331a; selection-color:#eeeeee;
}
QPushButton { background:#29221d; border:1px solid #805236; padding:7px; }
QPushButton:hover { background:#49301f; }
QPushButton:focus,QLineEdit:focus,QComboBox:focus { border:2px solid #ffad66; }
QPushButton:disabled { color:#a5a5a5; border-color:#454545; }
QGroupBox { border:1px solid #555555; margin-top:12px; padding-top:12px; }
QGroupBox::title { subcontrol-origin:margin; left:10px; color:#ffad66; }
QToolBox::tab { background:#29221d; min-height:26px; padding:3px 8px; }
QToolBox::tab:selected { background:#75331a; }
QHeaderView::section { background:#29221d; padding:4px; }
QTreeView::item:selected { background:#75331a; color:#eeeeee; }
QToolBar { background:#202020; border:0; spacing:8px; padding:6px; }
QToolButton { background:#29221d; padding:7px 12px; border:1px solid #555555; }
QToolButton:hover,QToolButton:checked { background:#75331a; }
QFrame#workflowBanner { background:#202020; border:1px solid #555555; border-radius:6px; }
QFrame#workflowBanner QLabel { background:transparent; }
QLabel#workflowHeading { color:#ffad66; font-size:16px; font-weight:600; }
QTreeWidget#workflowList::item { padding:5px 2px; }
'''
