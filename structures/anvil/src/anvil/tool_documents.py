"""Bounded authoring documents shared by ANVIL tools and SKYFALL snapshots.

Only fixed application-owned validators are imported. These documents retain
editable inputs, not trusted result fields or authority to execute a solver.
External source paths remain references that each tool must independently replay.
"""
from importlib import import_module
import json


MAX_TOOL_DOCUMENT_BYTES = 16 * 1024**2
MAX_DOCUMENT_ITEMS = 500_000
_VALIDATORS = {
    'shell': ('anvil.shell_models', 'validate_shell_document'),
    'airframe_shell': ('anvil.airframe_shell_models', 'validate_airframe_shell_document'),
    'laminate': ('anvil.composite_laminate_documents', 'validate_laminate_document'),
    'layered_composite': ('anvil.layered_composite_models', 'validate_layered_composite_document'),
    'pressure_campaign': ('anvil.pressure_campaigns', 'validate_campaign_draft'),
    'pressure_campaign_run': ('anvil.pressure_campaign_runs', 'validate_campaign_run_draft'),
    'pressure_history': ('anvil.pressure_history', 'validate_pressure_history_draft'),
    'general_fsi': ('anvil.general_fsi', 'validate_general_fsi_document'),
    'strength': ('anvil.strength_documents', 'validate_strength_document'),
}


def _json_copy(value):
    remaining = MAX_DOCUMENT_ITEMS
    remaining_text = MAX_TOOL_DOCUMENT_BYTES

    def plain(item, depth=0):
        nonlocal remaining, remaining_text
        remaining -= 1
        if remaining < 0 or depth > 32:
            raise ValueError('ANVIL tool documents exceed the nesting/item budget.')
        if type(item) is dict:
            if any(type(key) is not str for key in item):
                raise ValueError('ANVIL tool document keys must be strings.')
            for key, child in item.items():
                plain(key, depth+1)
                plain(child, depth+1)
        elif type(item) is list:
            for child in item:
                plain(child, depth+1)
        elif type(item) is str:
            remaining_text -= len(item)
            if remaining_text < 0:
                raise ValueError('ANVIL tool documents exceed the draft text budget.')
        elif item is not None and type(item) not in (bool, int, float):
            raise ValueError('ANVIL tool documents must contain plain JSON values.')

    plain(value)
    try:
        encoded = json.dumps(value, allow_nan=False, sort_keys=True).encode('utf-8')
    except (TypeError, ValueError, OverflowError, RecursionError) as exc:
        raise ValueError('Invalid ANVIL tool document JSON.') from exc
    if len(encoded) > MAX_TOOL_DOCUMENT_BYTES:
        raise ValueError('ANVIL tool documents exceed the 16 MiB draft budget.')
    return json.loads(encoded)


def validate_tool_documents(value):
    """Normalize all documents before a host restore changes the workspace.

    Empty/legacy snapshots never load optional tool modules. Unknown keys cannot
    select modules or validators. Copies prevent later widget edits mutating an
    already captured snapshot.
    """
    if type(value) is not dict or not set(value) <= _VALIDATORS.keys():
        raise ValueError('Unsupported ANVIL tool document selection.')
    captured = _json_copy(value)
    normalized = {}
    for name, document in captured.items():
        if type(document) is not dict:
            raise ValueError('Expected an ANVIL tool document object: '+name)
        module, function = _VALIDATORS[name]
        try:
            validate = getattr(import_module(module), function)
        except (ImportError, AttributeError) as exc:
            raise ValueError('This ANVIL runtime cannot restore the '+name+' authoring document.') from exc
        normalized[name] = validate(document)
        if type(normalized[name]) is not dict:
            raise ValueError('Invalid ANVIL authoring document validator result: '+name)
    return _json_copy(normalized)
