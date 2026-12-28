"""Bounded raw strength drafts preserve incomplete allowables without evaluating them."""
import json

from .strength_models import SOURCE_KINDS

MAX_DRAFT_BYTES = 1024*1024


def validate_strength_document(value):
    if not isinstance(value, dict) or set(value) != {'schema_version', 'kind', 'source_kind', 'source_directory', 'request_text'}:
        raise ValueError('Invalid strength editor draft schema.')
    if value['schema_version'] != '1.0' or value['kind'] != 'strength_editor_draft' or value['source_kind'] not in SOURCE_KINDS:
        raise ValueError('Unsupported strength editor draft.')
    if (not isinstance(value['source_directory'], str) or len(value['source_directory']) > 4096
            or '\x00' in value['source_directory'] or not isinstance(value['request_text'], str)
            or len(value['request_text'].encode('utf-8')) > MAX_DRAFT_BYTES):
        raise ValueError('Strength draft exceeds path/text bounds.')
    return dict(value)


def empty_strength_document():
    return dict(schema_version='1.0', kind='strength_editor_draft', source_kind='solid',
                source_directory='', request_text='')


def document_from_request(request, directory):
    return validate_strength_document(dict(schema_version='1.0', kind='strength_editor_draft',
        source_kind=request.source_kind, source_directory=str(directory),
        request_text=json.dumps(request.model_dump(mode='json'), indent=2)))
