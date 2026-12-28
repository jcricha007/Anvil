"""Versioned exchange records for future Oxcart workflow hosts; no GUI or solver."""

from typing import Literal
from pathlib import Path
import hashlib, re
from pydantic import Field, model_validator
from .models import Record, CaseError

ArtifactKind = Literal[
    "cad_geometry",
    "surface_mesh",
    "volume_mesh",
    "analysis_result",
    "scalar_field",
    "vector_field",
]


class ExchangeArtifact(Record):
    schema_version: Literal["1.0"] = "1.0"
    producer: str = Field(default="anvil", min_length=1, max_length=80)
    kind: ArtifactKind
    units: Literal["SI"] = "SI"
    payload: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    media_type: str = "application/json"
    parents: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def valid(self):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", self.payload):
            raise ValueError("Exchange payload must be a simple archive filename.")
        if any(not re.fullmatch(r"[0-9a-f]{64}", v) for v in self.parents.values()):
            raise ValueError("Parent artifact hashes must be SHA-256 values.")
        return self

    def verify(self, root):
        path = Path(root) / self.payload
        if (
            path.is_symlink()
            or not path.is_file()
            or path.stat().st_size > 64 * 1024**2
        ):
            raise CaseError("Missing, linked or oversized exchange payload.")
        if hashlib.sha256(path.read_bytes()).hexdigest() != self.sha256:
            raise CaseError("Exchange artifact is stale or modified.")
        return path

    def stale_parents(self, current_hashes):
        """Host-supplied upstream hashes identify which dependencies changed."""
        return sorted(
            name
            for name, digest in self.parents.items()
            if current_hashes.get(name) != digest
        )


class WorkflowSystem(Record):
    id: str = Field(min_length=1, max_length=80)
    application: str = Field(min_length=1, max_length=80)
    analysis: str = Field(min_length=1, max_length=80)
    inputs: dict[str, ArtifactKind] = Field(default_factory=dict)
    outputs: dict[str, ArtifactKind] = Field(default_factory=dict)


class WorkflowLink(Record):
    source: str
    output: str
    target: str
    input: str


class WorkflowProject(Record):
    """Typed acyclic schematic definition; execution remains owned by each app."""

    schema_version: Literal["1.0"] = "1.0"
    name: str = "Oxcart analysis project"
    systems: list[WorkflowSystem] = Field(min_length=1, max_length=128)
    links: list[WorkflowLink] = Field(default_factory=list, max_length=512)

    @model_validator(mode="after")
    def valid(self):
        systems = {s.id: s for s in self.systems}
        if len(systems) != len(self.systems):
            raise ValueError("Duplicate workflow system ID.")
        graph = {k: set() for k in systems}
        assigned = set()
        for link in self.links:
            if link.source not in systems or link.target not in systems:
                raise ValueError("Unknown workflow system.")
            source = systems[link.source].outputs.get(link.output)
            target = systems[link.target].inputs.get(link.input)
            if source is None or source != target:
                raise ValueError("Workflow port types do not match.")
            slot = (link.target, link.input)
            if slot in assigned:
                raise ValueError("A workflow input can have only one source.")
            assigned.add(slot)
            graph[link.source].add(link.target)
        active, done = set(), set()

        def visit(node):
            if node in active:
                raise ValueError("Workflow schematic contains a cycle.")
            if node in done:
                return
            active.add(node)
            for child in graph[node]:
                visit(child)
            active.remove(node)
            done.add(node)

        for node in graph:
            visit(node)
        return self
