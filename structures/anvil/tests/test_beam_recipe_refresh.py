"""Loading one recipe should invalidate the old review once, not per field."""
import tkinter as tk
from types import SimpleNamespace
from unittest.mock import Mock

from anvil.beam_ui import BeamDialog
from anvil.beams import BeamCantilever


def test_recipe_restoration_notifies_after_all_fields_and_leaves_manual_edits_live():
    tcl = tk.Tcl()
    original = BeamCantilever()
    replacement = original.model_copy(update={'name': 'Synthetic beam', 'elements': 4})
    dialog = SimpleNamespace(
        busy=False, recipe=original, _restoring_recipe=False, show=Mock(),
        vars={key: tk.StringVar(master=tcl, value=value) for key, value in {
            'name': original.name, 'elements': str(original.elements),
            'width_m': str(original.section.width_m), 'executable': 'custom-path',
        }.items()},
    )
    dialog.inputs_changed = lambda *_: BeamDialog.inputs_changed(dialog)
    seen = []
    dialog.clear_review = lambda: seen.append(
        (dialog.recipe.name, dialog.vars['name'].get(), dialog.vars['elements'].get())
    )
    for var in dialog.vars.values():
        var.trace_add('write', dialog.inputs_changed)
    BeamDialog.set_recipe(dialog, replacement)
    assert seen == [('Synthetic beam', 'Synthetic beam', '4')]
    assert dialog.vars['executable'].get() == 'custom-path'
    dialog.vars['elements'].set('6')
    assert seen[-1] == ('Synthetic beam', 'Synthetic beam', '6')
    assert len(seen) == 2
