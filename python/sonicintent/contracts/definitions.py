"""The four SonicIntent contracts, as JSON Schema (draft 2020-12) dicts.

  bundle    Candidate Sound-Producing Bundle B_s = (O_s, R_s, L_s, V_s)      paper 3.2.1
  program   Audio Program P_s = {U_k}                                         paper 3.2.2
  graph     Scene-Event Sound Intent Graph G_s = (V_scene,V_source,V_event,V_zone,E)   Eq. 2
  manifest  AudioWorld package W_s                                            paper 3.2.4

This module is the single source of truth: `python -m sonicintent.contracts.export` writes
`contracts/schemas/*.schema.json` from it, and the Unity side (Runtime/Model.cs) mirrors the
field names. Version: CONTRACT_VERSION; bump the minor for additive changes, the major for
breaking ones, and keep the `schema` const strings in sync.
"""
from __future__ import annotations

CONTRACT_VERSION = "1.0.0"
BASE = "https://sonicintent.local/contracts"

ROLES = ["bed", "loop", "one_shot"]
EVENT_KINDS = ["collision", "trigger", "animation_phase"]
OBS_KINDS = ["overview", "closeup", "context", "clip"]
RELATION_TYPES = ["child_of", "near", "contact"]
NODE_TYPES = ["scene", "source", "event", "zone"]
EDGE_TYPES = ["child_of", "near", "contact", "participates_in", "located_at", "triggers", "emits", "in_zone"]
# Object ids are "<scene guid prefix>:<name#sibling>/<name#sibling>/..." and may contain spaces
# (Unity names such as "Cube13 (1)"); only leading/trailing whitespace and empty ids are rejected.
ID = r"^\S(.*\S)?$"
UNIT_ID = r"^[A-Za-z0-9_\-.]+$"
ASSET_FILE = r"^audio/[^/\\]+\.wav$"

VEC3 = {"type": "object", "required": ["x", "y", "z"], "additionalProperties": False,
        "properties": {k: {"type": "number"} for k in "xyz"}}
NONNEG_VEC3 = {"type": "object", "required": ["x", "y", "z"], "additionalProperties": False,
               "properties": {k: {"type": "number", "minimum": 0} for k in "xyz"}}
SCENE = {
    "type": "object", "required": ["name", "path", "guid"], "additionalProperties": True,
    "properties": {"name": {"type": "string", "minLength": 1}, "path": {"type": "string"},
                   "guid": {"type": "string"}, "unity": {"type": "string"}, "captured_at": {"type": "string"}},
}
AUDIBILITY = {
    "type": "object", "required": ["min_distance", "max_distance"], "additionalProperties": False,
    "properties": {"min_distance": {"type": "number", "minimum": 0},
                   "max_distance": {"type": "number", "minimum": 0}},
}
CAMERA = {
    "type": "object", "additionalProperties": True,
    "properties": {"position": {"$ref": "#/$defs/vec3"}, "forward": {"$ref": "#/$defs/vec3"},
                   "fov": {"type": "number", "exclusiveMinimum": 0}, "width": {"type": "integer"},
                   "height": {"type": "integer"}},
}


def _doc(name: str, title: str, const: str, body: dict, defs: dict) -> dict:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": f"{BASE}/{name}.schema.json",
        "title": title,
        "x-contract-version": CONTRACT_VERSION,
        "type": "object",
        **body,
        "properties": {"schema": {"const": const}, **body["properties"]},
        "required": ["schema", *body["required"]],
        "$defs": {"vec3": VEC3, **defs},
    }


# ------------------------------------------------------------------------------- bundle
BUNDLE = _doc("bundle", "Candidate Sound-Producing Bundle (B_s)", "sonicintent.bundle/1", {
    "required": ["scene", "objects", "relations", "log", "observations"],
    "additionalProperties": False,
    "properties": {
        "scene": SCENE,
        "objects": {"type": "array", "items": {"$ref": "#/$defs/object"}},
        "relations": {"type": "array", "items": {"$ref": "#/$defs/relation"}},
        "log": {"$ref": "#/$defs/log"},
        "observations": {"type": "array", "items": {"$ref": "#/$defs/observation"}},
        "frames": {"type": "object"},
    },
}, {
    "object": {
        "type": "object", "required": ["id", "name", "path", "position", "bounds"], "additionalProperties": False,
        "properties": {
            "id": {"type": "string", "pattern": ID}, "parent": {"type": "string"},
            "name": {"type": "string"}, "path": {"type": "string", "minLength": 1},
            "position": {"$ref": "#/$defs/vec3"}, "euler": {"$ref": "#/$defs/vec3"},
            "bounds": {"type": "object", "required": ["center", "size"], "additionalProperties": False,
                       "properties": {"center": {"$ref": "#/$defs/vec3"}, "size": NONNEG_VEC3}},
            "materials": {"type": "array", "items": {"type": "string"}},
            "components": {"type": "array", "items": {"type": "string"}},
            "callbacks": {"type": "array", "items": {"type": "string"}},
            "dynamic": {"type": "boolean"},
            "animation": {"type": "array", "items": {"type": "string"}},
        },
    },
    "relation": {
        "type": "object", "required": ["type", "a", "b"], "additionalProperties": False,
        "properties": {"type": {"enum": RELATION_TYPES}, "a": {"type": "string"}, "b": {"type": "string"},
                       "value": {"type": "number"}, "t": {"type": "number"}},
    },
    "log": {
        "type": "object", "required": ["samples", "events"], "additionalProperties": False,
        "properties": {
            "duration": {"type": "number", "minimum": 0}, "sample_hz": {"type": "number", "minimum": 0},
            "samples": {"type": "array", "items": {
                "type": "object", "required": ["t", "id", "p"], "additionalProperties": False,
                "properties": {"t": {"type": "number", "minimum": 0}, "id": {"type": "string"},
                               "p": {"$ref": "#/$defs/vec3"}, "v": {"$ref": "#/$defs/vec3"}}}},
            "events": {"type": "array", "items": {"$ref": "#/$defs/event"}},
        },
    },
    "event": {
        "type": "object", "required": ["t", "kind", "a", "intensity"], "additionalProperties": False,
        "properties": {"t": {"type": "number", "minimum": 0}, "kind": {"enum": EVENT_KINDS},
                       "a": {"type": "string", "minLength": 1}, "b": {"type": "string"},
                       "intensity": {"type": "number", "minimum": 0, "maximum": 1},
                       "p": {"$ref": "#/$defs/vec3"}, "detail": {"type": "string"}},
    },
    "observation": {
        "type": "object", "required": ["id", "kind", "file", "targets"], "additionalProperties": False,
        "properties": {"id": {"type": "string", "pattern": ID}, "kind": {"enum": OBS_KINDS},
                       "file": {"type": "string", "minLength": 1},
                       "targets": {"type": "array", "items": {"type": "string"}},
                       "visible": {"type": "array", "items": {"type": "string"}},
                       "camera": CAMERA, "t": {"type": "number"}, "t0": {"type": "number"}, "t1": {"type": "number"},
                       "projected_size": {"type": "number", "minimum": 0},
                       "target_visible_fraction": {"type": "number", "minimum": 0, "maximum": 1}},
    },
})

# ------------------------------------------------------------------------------- program
TRIGGER = {
    "oneOf": [
        {"type": "object", "required": ["type"], "additionalProperties": False,
         "properties": {"type": {"const": "always"}}},
        {"type": "object", "required": ["type", "event", "object_id"], "additionalProperties": False,
         "properties": {"type": {"const": "event"}, "event": {"enum": EVENT_KINDS},
                        "object_id": {"type": "string", "minLength": 1},
                        "min_intensity": {"type": "number", "minimum": 0, "maximum": 1},
                        "cooldown_s": {"type": "number", "minimum": 0},
                        "observed": {"type": "integer", "minimum": 0}}},
    ]
}
SOURCE = {
    "oneOf": [
        {"type": "object", "required": ["type"], "additionalProperties": False,
         "properties": {"type": {"const": "virtual"}}},
        {"type": "object", "required": ["type", "object_id"], "additionalProperties": False,
         "properties": {"type": {"const": "object"}, "object_id": {"type": "string", "minLength": 1},
                        "follow": {"type": "boolean"}}},
    ]
}
PROGRAM = _doc("program", "Audio Program (P_s)", "sonicintent.audio_program/1", {
    "required": ["scene", "planner", "units"],
    "additionalProperties": False,
    "properties": {
        "scene": SCENE,
        "planner": {"type": "string", "minLength": 1},
        "units": {"type": "array", "minItems": 1, "items": {"$ref": "#/$defs/unit"}},
        "review": {"type": "array", "items": {"type": "object"}},
    },
}, {
    "unit": {
        "type": "object",
        "required": ["id", "semantics", "role", "participants", "source", "trigger", "audibility", "evidence", "generation"],
        "additionalProperties": False,
        "properties": {
            "id": {"type": "string", "pattern": UNIT_ID},
            "semantics": {"type": "string", "minLength": 1},
            "role": {"enum": ROLES},
            "participants": {"type": "array", "items": {"type": "string"}, "uniqueItems": True},
            "source": SOURCE, "trigger": TRIGGER, "audibility": AUDIBILITY,
            "evidence": {"type": "array", "items": {"type": "string"}},
            "generation": {
                "type": "object", "required": ["intensity", "duration", "loopable", "dry", "variants", "prompt"],
                "additionalProperties": False,
                "properties": {"material": {"type": ["string", "null"]},
                               "intensity": {"type": "number", "minimum": 0, "maximum": 1},
                               "duration": {"type": "number", "exclusiveMinimum": 0, "maximum": 30},
                               "loopable": {"type": "boolean"}, "dry": {"type": "boolean"},
                               "variants": {"type": "integer", "minimum": 1, "maximum": 16},
                               "prompt": {"type": "string", "minLength": 1}, "negative": {"type": "string"}},
            },
            "provenance": {"enum": ["rule", "vlm", "manual"]},
            "rationale": {"type": "string"},
            "action": {"type": "object"},
        },
        # role-specific shape: one-shots are event-triggered and not loopable; beds/loops always-on
        "if": {"properties": {"role": {"const": "one_shot"}}},
        "then": {"properties": {"trigger": {"properties": {"type": {"const": "event"}}},
                                "generation": {"properties": {"loopable": {"const": False}}}}},
        "else": {"properties": {"trigger": {"properties": {"type": {"const": "always"}}},
                                "generation": {"properties": {"loopable": {"const": True}}}}},
    },
})

# ------------------------------------------------------------------------------- graph
GRAPH = _doc("graph", "Scene-Event Sound Intent Graph (G_s)", "sonicintent.scene_graph/1", {
    "required": ["nodes", "edges"],
    "additionalProperties": False,
    "properties": {
        "nodes": {"type": "array", "items": {"$ref": "#/$defs/node"}},
        "edges": {"type": "array", "items": {"$ref": "#/$defs/edge"}},
    },
}, {
    "node": {
        "type": "object", "required": ["id", "type"], "additionalProperties": True,
        "properties": {"id": {"type": "string", "pattern": r"^(scene|source|event|zone):.+"},
                       "type": {"enum": NODE_TYPES}, "object_id": {"type": "string"},
                       "unit_id": {"type": "string"}, "role": {"enum": ROLES}, "kind": {"enum": EVENT_KINDS}},
    },
    "edge": {
        "type": "object", "required": ["type", "a", "b", "basis"], "additionalProperties": False,
        "properties": {"type": {"enum": EDGE_TYPES}, "a": {"type": "string"}, "b": {"type": "string"},
                       "basis": {"enum": ["recorded", "inferred"]},
                       "evidence": {"type": "array", "items": {"type": "string"}},
                       "t": {"type": ["number", "null"]}},
        "if": {"properties": {"basis": {"const": "inferred"}}},
        "then": {"required": ["evidence"]},
    },
})

# ------------------------------------------------------------------------------- manifest
MANIFEST = _doc("manifest", "AudioWorld package manifest (W_s)", "sonicintent.audioworld/1", {
    "required": ["scene", "assets", "anchors", "templates", "rules", "checks"],
    "additionalProperties": False,
    "properties": {
        "scene": SCENE, "planner": {"type": ["string", "null"]}, "generator": {"type": "string"},
        "assets": {"type": "array", "minItems": 1, "items": {"$ref": "#/$defs/asset"}},
        "anchors": {"type": "array", "items": {"$ref": "#/$defs/anchor"}},
        "templates": {"type": "array", "items": {"$ref": "#/$defs/template"}},
        "rules": {"type": "array", "items": {"$ref": "#/$defs/rule"}},
        "zones": {"type": "array", "maxItems": 0},
        "checks": {"type": "object", "required": ["errors", "warnings"], "additionalProperties": False,
                   "properties": {"errors": {"type": "array", "items": {"type": "string"}},
                                  "warnings": {"type": "array", "items": {"type": "string"}}}},
    },
}, {
    "asset": {
        "type": "object",
        "required": ["asset_id", "unit_id", "file", "role", "anchor_id", "template_id", "rule_id", "audibility",
                     "duration_s", "sample_rate", "channels", "variant", "intensity", "sha256", "provenance"],
        "additionalProperties": False,
        "properties": {
            "asset_id": {"type": "string", "pattern": r"^[A-Za-z0-9_\-.]+__v\d+$"}, "unit_id": {"type": "string"},
            "file": {"type": "string", "pattern": ASSET_FILE}, "role": {"enum": ROLES},
            "participants": {"type": "array", "items": {"type": "string"}},
            "anchor_id": {"type": "string"}, "template_id": {"type": "string"}, "rule_id": {"type": "string"},
            "audibility": AUDIBILITY,
            "duration_s": {"type": "number", "exclusiveMinimum": 0},
            "sample_rate": {"enum": [16000, 22050, 32000, 44100, 48000]},
            "channels": {"type": "integer", "minimum": 1, "maximum": 2},
            "loudness_dbfs_rms": {"type": "number", "maximum": 0},
            "loudness_lufs": {"type": "number", "maximum": 0},
            "variant": {"type": "integer", "minimum": 0}, "intensity": {"type": "number", "minimum": 0, "maximum": 1},
            "sha256": {"type": "string", "pattern": r"^[0-9a-f]{16,64}$"},
            "onset_offset_s": {"type": "number", "minimum": 0},
            "loop": {"type": ["object", "null"], "required": ["loop_start_sample", "loop_end_sample", "crossfade_s"],
                     "properties": {"loop_start_sample": {"type": "integer", "minimum": 0},
                                    "loop_end_sample": {"type": "integer", "minimum": 1},
                                    "crossfade_s": {"type": "number", "minimum": 0}}},
            "provenance": {"type": "object", "required": ["original", "steps"]},
        },
        "if": {"properties": {"role": {"const": "one_shot"}}},
        "then": {"required": ["onset_offset_s"]},
        "else": {"required": ["loop"]},
    },
    "anchor": {
        "type": "object", "required": ["id", "type"], "additionalProperties": False,
        "properties": {"id": {"type": "string"}, "type": {"enum": ["object", "virtual"]},
                       "object_id": {"type": "string"}, "path": {"type": "string"},
                       "dynamic": {"type": "boolean"}, "follow": {"type": "boolean"}},
        "if": {"properties": {"type": {"const": "object"}}},
        "then": {"required": ["object_id", "path"]},
    },
    "template": {
        "type": "object", "required": ["id", "unit_id", "role", "spatial", "loop"], "additionalProperties": False,
        "properties": {"id": {"type": "string"}, "unit_id": {"type": "string"}, "role": {"enum": ROLES},
                       "variant_selection": {"type": "string"}, "spatial": {"type": "boolean"},
                       "loop": {"type": "boolean"}},
    },
    "rule": {
        "type": "object", "required": ["id", "template_id", "anchor_id", "type", "audibility"],
        "additionalProperties": False,
        "properties": {"id": {"type": "string"}, "template_id": {"type": "string"}, "anchor_id": {"type": "string"},
                       "type": {"enum": ["always", "event"]}, "event": {"enum": EVENT_KINDS},
                       "object_id": {"type": "string"}, "min_intensity": {"type": "number", "minimum": 0},
                       "cooldown_s": {"type": "number", "minimum": 0}, "observed": {"type": "integer"},
                       "audibility": AUDIBILITY},
        "if": {"properties": {"type": {"const": "event"}}},
        "then": {"required": ["event", "object_id"]},
    },
})

SCHEMAS = {"bundle": BUNDLE, "program": PROGRAM, "graph": GRAPH, "manifest": MANIFEST}
# file name each contract is normally stored under inside a capture directory / package
FILENAMES = {"bundle": "bundle.json", "program": "audio_program.json", "graph": "scene_graph.json",
             "manifest": "manifest.json"}
SCHEMA_CONST = {k: v["properties"]["schema"]["const"] for k, v in SCHEMAS.items()}
