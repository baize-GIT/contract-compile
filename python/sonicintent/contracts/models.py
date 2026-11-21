"""Typed models for the four contracts (stdlib dataclasses, no dependencies).

These are thin, read-oriented views used by tools that want attribute access and IDE help.
The JSON dicts remain the wire format; `from_dict` ignores unknown keys only where the schema
allows them, and `to_dict` round-trips. Validation is done by the schema + checker, not here.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from typing import Any, Literal, Optional

Role = Literal["bed", "loop", "one_shot"]
EventKind = Literal["collision", "trigger", "animation_phase"]


def _build(cls, d: dict):
    names = {f.name for f in fields(cls)}
    return cls(**{k: v for k, v in d.items() if k in names})


@dataclass
class Vec3:
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0


@dataclass
class Audibility:
    min_distance: float
    max_distance: float


# ----------------------------------------------------------------- bundle
@dataclass
class ObjectRec:
    id: str
    name: str
    path: str
    position: dict
    bounds: dict
    parent: str = ""
    euler: dict = field(default_factory=dict)
    materials: list[str] = field(default_factory=list)
    components: list[str] = field(default_factory=list)
    callbacks: list[str] = field(default_factory=list)
    dynamic: bool = False
    animation: list[str] = field(default_factory=list)


@dataclass
class EventRec:
    t: float
    kind: EventKind
    a: str
    intensity: float
    b: str = ""
    p: dict = field(default_factory=dict)
    detail: str = ""


@dataclass
class Bundle:
    scene: dict
    objects: list[ObjectRec]
    relations: list[dict]
    log: dict
    observations: list[dict]
    frames: dict = field(default_factory=dict)
    schema: str = "sonicintent.bundle/1"

    @classmethod
    def from_dict(cls, d: dict) -> "Bundle":
        b = _build(cls, d)
        b.objects = [_build(ObjectRec, o) for o in d["objects"]]
        return b

    def events(self) -> list[EventRec]:
        return [_build(EventRec, e) for e in self.log.get("events", [])]


# ----------------------------------------------------------------- program
@dataclass
class Generation:
    intensity: float
    duration: float
    loopable: bool
    dry: bool
    variants: int
    prompt: str
    material: Optional[str] = None
    negative: str = ""


@dataclass
class Unit:
    id: str
    semantics: str
    role: Role
    participants: list[str]
    source: dict
    trigger: dict
    audibility: dict
    evidence: list[str]
    generation: Generation
    provenance: str = "rule"
    rationale: str = ""
    action: dict = field(default_factory=dict)

    @property
    def source_object(self) -> Optional[str]:
        return self.source.get("object_id")


@dataclass
class AudioProgram:
    scene: dict
    planner: str
    units: list[Unit]
    review: list[dict] = field(default_factory=list)
    schema: str = "sonicintent.audio_program/1"

    @classmethod
    def from_dict(cls, d: dict) -> "AudioProgram":
        p = _build(cls, d)
        p.units = []
        for u in d["units"]:
            unit = _build(Unit, u)
            unit.generation = _build(Generation, u["generation"])
            p.units.append(unit)
        return p

    def to_dict(self) -> dict:
        d = asdict(self)
        if not d["review"]:
            d.pop("review")
        for u in d["units"]:
            for k in ("rationale", "action"):
                if not u[k]:
                    u.pop(k)
        return d


# ----------------------------------------------------------------- graph
@dataclass
class Node:
    id: str
    type: Literal["scene", "source", "event", "zone"]
    extra: dict = field(default_factory=dict)


@dataclass
class Edge:
    type: str
    a: str
    b: str
    basis: Literal["recorded", "inferred"]
    evidence: list[str] = field(default_factory=list)
    t: Optional[float] = None


@dataclass
class SceneGraph:
    nodes: list[Node]
    edges: list[Edge]
    schema: str = "sonicintent.scene_graph/1"

    @classmethod
    def from_dict(cls, d: dict) -> "SceneGraph":
        nodes = [Node(n["id"], n["type"], {k: v for k, v in n.items() if k not in ("id", "type")}) for n in d["nodes"]]
        return cls(nodes, [_build(Edge, e) for e in d["edges"]])


# ----------------------------------------------------------------- manifest
@dataclass
class Asset:
    asset_id: str
    unit_id: str
    file: str
    role: Role
    anchor_id: str
    template_id: str
    rule_id: str
    audibility: dict
    duration_s: float
    sample_rate: int
    channels: int
    variant: int
    intensity: float
    sha256: str
    provenance: dict
    participants: list[str] = field(default_factory=list)
    loudness_dbfs_rms: Optional[float] = None
    loudness_lufs: Optional[float] = None
    onset_offset_s: Optional[float] = None
    loop: Optional[dict] = None


@dataclass
class Manifest:
    scene: dict
    assets: list[Asset]
    anchors: list[dict]
    templates: list[dict]
    rules: list[dict]
    checks: dict
    planner: Optional[str] = None
    generator: str = ""
    zones: list = field(default_factory=list)
    schema: str = "sonicintent.audioworld/1"

    @classmethod
    def from_dict(cls, d: dict) -> "Manifest":
        m = _build(cls, d)
        m.assets = [_build(Asset, a) for a in d["assets"]]
        return m


MODELS: dict[str, Any] = {"bundle": Bundle, "program": AudioProgram, "graph": SceneGraph, "manifest": Manifest}
