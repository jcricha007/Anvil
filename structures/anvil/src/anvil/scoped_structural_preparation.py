"""Pure-byte preparation of a new structural model on an unchanged accepted mesh.

No solver, deck renderer, remeshing, file access or inferred engineering choices.
Named selections and bonded interfaces are carried forward unchanged. Only the
explicit editable settings are replaced; native validation retains its semantics.
"""
from copy import deepcopy
from hashlib import sha256
import json

from .scoped_structural_inspection import _json, _project, _summary, MAX_FILE_BYTES

STRUCTURAL_PREPARATION_PROTOCOL = 1
MAX_SETTINGS_BYTES = 64 * 1024


def _encoded(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False).encode('utf-8')


def _editable(project):
    return dict(name=project.name, timeout_s=project.timeout_s,
        materials={body.name:body.material.model_dump(mode='json') for body in project.bodies},
        cases=[case.model_dump(mode='json') for case in project.cases])


def inspect_editable_project_bytes(raw, *, checkpoint=lambda:None):
    checkpoint(); project=_project(raw); checkpoint()
    settings=_editable(project)
    if len(_encoded(settings))>MAX_SETTINGS_BYTES:
        raise ValueError('Editable settings exceed 64 KiB preparation envelope')
    return dict(protocol=STRUCTURAL_PREPARATION_PROTOCOL,source_sha256=sha256(raw).hexdigest(),
        settings=settings,summary=_summary(project,raw),
        selections={name:dict(kind='nodes' if value.nodes else 'faces',count=len(value.nodes or value.faces))
                    for name,value in project.selections.items()},
        scope='SI linear elastic C3D10 model. Existing mesh, bodies, bonds and named selections are retained; no solver or engineering qualification.')


def prepare_structural_project_bytes(raw, settings, *, checkpoint=lambda:None):
    checkpoint(); source=_project(raw); checkpoint()
    if type(settings) is not dict:
        raise ValueError('Explicit structural settings object required')
    encoded=_encoded(settings)
    if not 0<len(encoded)<=MAX_SETTINGS_BYTES:
        raise ValueError('Editable settings exceed 64 KiB preparation envelope')
    settings=_json(encoded,project=True)
    if set(settings)!={'name','timeout_s','materials','cases'}:
        raise ValueError('Replace only explicit name, timeout, body materials and complete load cases')
    materials=settings['materials']
    if type(materials) is not dict or set(materials)!={body.name for body in source.bodies}:
        raise ValueError('Provide exactly one material for every unchanged body')
    # Copy validated structural data, never update the caller's mutable object.
    candidate=source.model_dump(mode='json')
    for body in candidate['bodies']:body['material']=deepcopy(materials[body['name']])
    candidate.update(name=settings['name'],timeout_s=settings['timeout_s'],cases=deepcopy(settings['cases']))
    output=_encoded(candidate)
    if len(output)>MAX_FILE_BYTES:raise ValueError('Prepared model exceeds byte budget')
    checkpoint(); prepared=_project(output); checkpoint()
    from .structural_projects import compile_case
    from .io import case_digest
    compiled=[]
    for case in prepared.cases:
        for factor in case.factors:
            checkpoint();request=compile_case(prepared,case,factor).require_excitation();checkpoint()
            compiled.append(dict(case=case.name,factor=factor,request_sha256=case_digest(request)))
    prepared_data=prepared.model_dump(mode='json');source_data=source.model_dump(mode='json')
    if any(prepared_data[k]!=source_data[k] for k in ('mesh','mesh_sha256','bonds','selections','units','kind','schema_version')):
        raise ValueError('Preparation changed immutable structural identity')
    if [(b.name,b.elements) for b in prepared.bodies]!=[(b.name,b.elements) for b in source.bodies]:
        raise ValueError('Preparation changed body membership')
    output=_encoded(prepared_data)
    if len(output)>MAX_FILE_BYTES:raise ValueError('Prepared model exceeds byte budget')
    checkpoint()
    return dict(protocol=STRUCTURAL_PREPARATION_PROTOCOL,source_sha256=sha256(raw).hexdigest(),
        project_bytes=output,project_bytes_sha256=sha256(output).hexdigest(),summary=_summary(prepared,output),
        compiled_cases=compiled,solver_executed=False,physical_qualification='not_assessed')
