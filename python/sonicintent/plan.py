"""Paper Sec. 3.2.2, VLM-based Sound-Event Identification.

Pi_identify(B_s) -> (P_s, G_s)

Two planners share the same output format:
  * RulePlanner  - no model calls. Maps object names/components to sound units with a keyword
                   table and only creates one-shots for callbacks actually observed in the
                   preview log. Used for the minimal-cost demo and as a fallback.
  * VLMPlanner   - OpenAI-compatible chat API (the paper uses a frozen Qwen3-VL). Reads
                   SONICINTENT_VLM_BASE_URL / _API_KEY / _MODEL from the environment.
                   Output is validated against the bundle and retried with the error list.

Both planners report candidates they could not classify, so omissions are visible for review
(paper Sec. 7.1: "make omitted sound events visible").
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import ROLES
from .io import load_json, save_json, slug, vec

# ----------------------------------------------------------------------------------------
# Keyword table for the rule planner. Each entry: (regex on object name/path, role, semantics,
# material cue, loudness class). The "loop" entries are persistent local sources; "impact"
# entries become one-shots only when a supported callback was observed for the object.
# ----------------------------------------------------------------------------------------
LOOP_RULES = [
    (r"fridge|refrigerator", "refrigerator compressor hum", "metal", "soft"),
    (r"faucet|tap", "water running from a kitchen faucet into a sink", "metal", "medium"),
    (r"clock", "wall clock ticking", "plastic", "soft"),
    (r"timer", "mechanical kitchen timer ticking", "plastic", "soft"),
    (r"range ?hood|extractor|vent ?fan|ceiling ?fan|fan", "electric fan whirring", "metal", "soft"),
    (r"microwave", "microwave oven humming while running", "metal", "soft"),
    (r"kettle", "electric kettle heating water and starting to boil", "metal", "medium"),
    (r"fountain", "water fountain splashing", "stone", "medium"),
    (r"radio", "old radio playing soft music at low volume", "plastic", "soft"),
    (r"tv|television", "muffled television chatter", "plastic", "soft"),
    (r"fire ?place|fire|stove ?fire|burner", "gas burner flame hissing", "metal", "soft"),
    (r"engine|car|cars|truck|bus|taxi|van|sedan|suv|vehicle|motorbike|motorcycle|scooter",
     "car engine idling", "metal", "medium"),
    (r"traffic ?light|signal|crosswalk|pedestrian ?light", "pedestrian crossing signal beeping", "plastic", "soft"),
    (r"ac ?unit|air ?con|aircon|hvac|condenser", "air conditioner outdoor unit humming", "metal", "soft"),
    (r"generator|transformer", "electrical transformer buzzing", "metal", "soft"),
    (r"construction|jackhammer|excavator|crane", "distant construction machinery", "metal", "medium"),
    (r"bird|pigeon|crow|sparrow", "birds chirping", "organic", "soft"),

    (r"flag|banner|awning", "fabric flapping in the wind", "fabric", "soft"),
    (r"sewer|drain|gutter", "water trickling into a storm drain", "water", "soft"),
    (r"train|tram|subway|metro", "train passing on rails", "metal", "loud"),
    (r"bell|church", "distant church bell", "metal", "medium"),
    (r"ferris|carousel|merry|coaster|ride", "amusement ride machinery rumbling", "metal", "medium"),
]
# Animal sounds only for objects that are animated (a static "Chicken_Timer" is a kitchen prop).
ANIMAL_RULE = (r"cow|sheep|chicken|hen|pig|horse|goat|dog|cat|bird", "farm animal vocalizing occasionally", "organic", "medium")
IMPACT_RULES = [
    (r"cups?|mugs?|glass(?:es)?|bottles?|jars?", "ceramic cup knocking on a hard surface", "ceramic"),
    (r"plates?|dish(?:es)?|bowls?", "ceramic plate clattering", "ceramic"),
    (r"pans?|pots?|kettle|lids?", "metal pan clanking", "metal"),
    (r"spoons?|forks?|knife|knives|cutlery", "metal cutlery clinking", "metal"),
    (r"chairs?|stools?", "wooden chair scraping and bumping on the floor", "wood"),
    (r"doors?|drawers?|cabinets?|cupboards?", "wooden cabinet door closing", "wood"),
    (r"trash ?cans?|bins?|dumpsters?", "metal trash can lid banging", "metal"),
    (r"cones?|barriers?|barrels?", "plastic traffic cone knocked over", "plastic"),
    (r"balls?", "rubber ball bouncing", "rubber"),
    (r"box(?:es)?|crates?|books?", "cardboard box thudding", "cardboard"),
    (r"cans?|tins?", "metal can clanking", "metal"),
]
# Animated actions (Animator state / clip name). With an observed animation_phase callback these
# become one-shots that fire once per animation loop; without one they become local loops so the
# action is still audible. Matched against the object's Animator state and clip names.
ACTION_RULES = [
    (r"cutting|chopping|chop", "knife chopping vegetables on a wooden cutting board", "wood", 0.6),
    (r"washing|rinse", "water running while washing vegetables in a sink", "water", 0.55),
    (r"cook using pan|frying|fry|saute", "food sizzling in a frying pan", "metal", 0.6),
    (r"cook using wok|wok", "stir-frying in a wok with metal spatula", "metal", 0.65),
    (r"grill", "meat sizzling on a grill", "metal", 0.6),
    (r"stir", "spoon stirring in a ceramic cup", "ceramic", 0.4),
    (r"eat|eating", "spoon scraping a bowl while eating", "ceramic", 0.35),
    (r"drinking|drink", "person sipping a drink and setting the cup down", "ceramic", 0.35),
    (r"pouring", "pouring water into a glass", "glass", 0.45),
    (r"blender", "kitchen blender running", "plastic", 0.7),
    (r"plating", "food being placed on a ceramic plate", "ceramic", 0.4),
    (r"pepper|salt|seasoning|sauces?", "pepper grinder twisting", "wood", 0.3),
]
# Words that make a name decorative even when it contains a sound keyword.
EXCLUDE = r"magnet|drawing|picture|frame|poster|sticker|label|trim|molding|proxy|lod\d|shadow|collider"

BED_BY_HINT = [
    (r"kitchen|room|house|indoor|interior|apartment|home", "quiet indoor kitchen room tone with faint appliance hum"),
    (r"city|urban|street|town|downtown|road|neighbo(u)?rhood|block|avenue|plaza|square",
     "distant city traffic ambience with occasional horns"),
    (r"farm|rural|field|barn", "open countryside ambience with wind and distant birds"),
    (r"park|amusement|fair|carnival", "busy amusement park crowd ambience"),
]
LOUD = {"soft": 0.35, "medium": 0.6, "loud": 0.85}
# Generation lengths. MMAudio is trained on 8 s; shorter clips cost proportionally less.
# One-shots are trimmed by the compiler anyway, so 2 s is enough for an impact.
BED_S, LOOP_S, ONESHOT_S = 8.0, 6.0, 2.0
MAX_PER_SEMANTICS = 6   # local units per (role, semantics); see _cap_repeats
EVENT_KINDS = ("collision", "trigger", "animation_phase")


@dataclass
class Plan:
    program: dict
    graph: dict
    report: dict


def _name(o: dict) -> str:
    """Object's own name and materials only. Parent path segments are excluded so children do
    not inherit a room name (e.g. every object under "Kitchen")."""
    mats = " ".join(m for m in o.get("materials", []) if not m.startswith("physic:"))
    return f" {o.get('name', '')} {mats} ".lower().replace("_", " ").replace("-", " ")


def _match(pat: str, text: str) -> bool:
    # whole-word match: "hen" must not match "kitchen", "tap" must not match "laptop"
    return re.search(rf"(?<![a-z])(?:{pat})(?![a-z])", text) is not None


def _bed_semantics(bundle: dict) -> str:
    hint = f"{bundle['scene'].get('name', '')} {bundle['scene'].get('path', '')}".lower()
    for pat, sem in BED_BY_HINT:
        if re.search(pat, hint):
            return sem
    return "quiet indoor room tone"


def _evidence_for(bundle: dict, oid: str, kind_order=("clip", "closeup", "context")) -> list[str]:
    obs = [o for o in bundle.get("observations", []) if oid in o.get("targets", [])]
    obs.sort(key=lambda o: kind_order.index(o["kind"]) if o["kind"] in kind_order else 9)
    return [o["id"] for o in obs[:3]]


def _audible_range(o: dict, loud: float) -> dict:
    size = float(np.linalg.norm(vec(o.get("bounds", {}).get("size"))))
    max_d = float(np.clip(6.0 + 25.0 * loud + 2.0 * size, 6.0, 40.0))
    return {"min_distance": 0.5, "max_distance": round(max_d, 1)}


def _intensity_from_events(evts: list[dict]) -> tuple[float, float]:
    vals = [float(e.get("intensity", 0.5)) for e in evts] or [0.5]
    return float(min(vals)), float(max(vals))


def serialize_unit(u: dict) -> str:
    """Deterministic serializer: unit fields -> MMAudio native text condition (paper Sec. 3.2.3).
    The paper's structured pathways (factorized conditioner, event canvas, emitter routing) are
    not reproduced; this text plus the evidence clip is everything MMAudio sees."""
    g = u["generation"]
    parts = [u["semantics"]]
    if g.get("material"):
        parts.append(f"{g['material']} material")
    role_txt = {"bed": "continuous ambient background", "loop": "steady continuous sound",
                "one_shot": "a single short isolated impact"}[u["role"]]
    parts.append(role_txt)
    lvl = g.get("intensity", 0.5)
    parts.append("quiet" if lvl < 0.4 else "moderate loudness" if lvl < 0.7 else "loud")
    parts.append("dry close recording, no reverb, no music, no speech")
    return ", ".join(parts)


class RulePlanner:
    name = "rule"

    def plan(self, bundle: dict) -> Plan:
        objs = {o["id"]: o for o in bundle["objects"]}
        events = bundle.get("log", {}).get("events", [])
        moving = {s["id"] for s in bundle.get("log", {}).get("samples", [])}
        units, unclassified, skipped = [], [], []
        used_impact: set[str] = set()

        units.append(self._unit("bed", _bed_semantics(bundle), [], {"type": "virtual"},
                                {"type": "always"}, {"min_distance": 0.0, "max_distance": 0.0},
                                [o["id"] for o in bundle.get("observations", []) if o["kind"] == "overview"][:2],
                                material=None, intensity=0.3, duration=BED_S))

        claimed: dict[str, set[str]] = {}   # object id -> semantics already assigned to it or an ancestor

        def ancestor_has(oid: str, sem: str) -> bool:
            p = oid
            while p:
                if sem in claimed.get(p, set()):
                    return True
                p = objs[p].get("parent") if p in objs else ""
            return False

        def claim(oid: str, sem: str):
            claimed.setdefault(oid, set()).add(sem)

        excluded = []
        for oid, o in objs.items():
            n = _name(o)
            evts = [e for e in events if e.get("a") == oid and e.get("kind") in EVENT_KINDS]
            matched = False
            if _match(EXCLUDE, n):
                excluded.append({"object_id": oid, "name": o.get("name"), "reason": "decorative name"})
                continue
            # animated actions: persistent activity bound to the animated character (local loop)
            anim_text = " " + " ".join(o.get("animation", [])).lower() + " " + n
            if "Animator" in o.get("components", []) and o.get("animation"):
                for pat, sem, mat, lvl in ACTION_RULES:
                    if _match(pat, anim_text) and not ancestor_has(oid, sem):
                        units.append(self._unit("loop", sem, [oid], {"type": "object", "object_id": oid},
                                                {"type": "always"}, _audible_range(o, lvl),
                                                _evidence_for(bundle, oid), material=mat, intensity=lvl,
                                                duration=BED_S))
                        units[-1]["generation"]["prompt"] = units[-1]["generation"]["prompt"].replace(
                            "steady continuous sound", "repeated continuous activity")
                        units[-1]["action"] = {"animation": o.get("animation", []),
                                               "observed_phases": sum(e["kind"] == "animation_phase" for e in evts)}
                        claim(oid, sem)
                        matched = True
                        break
                if matched:
                    continue
            loop_rules = LOOP_RULES + ([ANIMAL_RULE] if (o.get("dynamic") or "Animator" in o.get("components", [])) else [])
            for pat, sem, mat, loud in loop_rules:
                if _match(pat, n) and ancestor_has(oid, sem):
                    matched = True
                    break
                if _match(pat, n):
                    claim(oid, sem)
                    units.append(self._unit("loop", sem, [oid], {"type": "object", "object_id": oid},
                                            {"type": "always"}, _audible_range(o, LOUD[loud]),
                                            _evidence_for(bundle, oid), material=mat,
                                            intensity=LOUD[loud], duration=LOOP_S))
                    matched = True
                    break
            for pat, sem, mat in IMPACT_RULES:
                if not _match(pat, n):
                    continue
                matched = True
                kinds = sorted({e["kind"] for e in evts})
                if not kinds and ancestor_has(oid, "skip:" + sem):
                    break
                if not kinds:
                    claim(oid, "skip:" + sem)
                    skipped.append({"object_id": oid, "name": o.get("name"), "semantics": sem,
                                    "reason": "no supported callback observed in preview"})
                    break
                for kind in kinds:
                    k_evts = [e for e in evts if e["kind"] == kind]
                    lo, hi = _intensity_from_events(k_evts)
                    others = sorted({e.get("b") for e in k_evts if e.get("b")})
                    units.append(self._unit(
                        "one_shot", sem, [oid] + others, {"type": "object", "object_id": oid, "follow": True},
                        {"type": "event", "event": kind, "object_id": oid, "min_intensity": 0.05,
                         "cooldown_s": 0.08, "observed": len(k_evts)},
                        _audible_range(o, max(0.5, hi)), _evidence_for(bundle, oid), material=mat,
                        intensity=float(np.clip((lo + hi) / 2, 0.2, 0.9)), duration=ONESHOT_S))
                    used_impact.add(oid)
                break
            if not matched and (oid in moving or evts):
                unclassified.append({"object_id": oid, "name": o.get("name"),
                                     "observed_events": len(evts), "moving": oid in moving})

        units, capped = _cap_repeats(units, objs, MAX_PER_SEMANTICS)
        for i, u in enumerate(units):
            u["id"] = f"u{i:02d}_{slug(u['semantics'], 24)}"
        program = {"schema": "sonicintent.audio_program/1", "scene": bundle["scene"], "planner": self.name,
                   "units": units}
        return Plan(program, build_graph(bundle, units),
                    {"unclassified_candidates": unclassified, "skipped_without_event_hook": skipped,
                     "excluded_decorative": excluded, "capped_repeats": capped})

    @staticmethod
    def _unit(role, semantics, participants, source, trigger, audibility, evidence, *, material,
              intensity, duration):
        u = {"id": "", "semantics": semantics, "role": role, "participants": participants,
             "source": source, "trigger": trigger, "audibility": audibility, "evidence": evidence,
             "generation": {"material": material, "intensity": round(float(intensity), 2),
                            "duration": duration, "loopable": role != "one_shot",
                            "dry": True, "variants": 1},
             "provenance": "rule"}
        u["generation"]["prompt"] = serialize_unit(u)
        u["generation"]["negative"] = "music, speech, singing, reverb, noise hiss"
        return u


def _cap_repeats(units: list[dict], objs: dict, limit: int) -> tuple[list[dict], list[dict]]:
    """Keeps at most `limit` local units per (role, semantics). Outdoor scenes repeat props (parked
    cars, AC units) by the dozen; every copy as its own loop floods both the review sheet and the
    mixer. Kept: event-triggered units first, then the largest objects. Dropped ones are reported."""
    groups: dict[tuple, list[dict]] = {}
    for u in units:
        if u["role"] != "bed":
            groups.setdefault((u["role"], u["semantics"]), []).append(u)
    drop: set[int] = set()
    report = []
    for (role, sem), us in groups.items():
        if len(us) <= limit:
            continue
        def size(u):
            o = objs.get(u["source"].get("object_id"), {})
            s = o.get("bounds", {}).get("size", {})
            return (u["trigger"]["type"] == "event", s.get("x", 0) * s.get("y", 0) * s.get("z", 0))
        ranked = sorted(us, key=size, reverse=True)
        for u in ranked[limit:]:
            drop.add(id(u))
        report.append({"role": role, "semantics": sem, "kept": limit, "dropped": len(us) - limit,
                       "dropped_objects": [u["source"].get("object_id") for u in ranked[limit:]]})
    return [u for u in units if id(u) not in drop], report


def build_graph(bundle: dict, units: list[dict]) -> dict:
    """Scene-Event Sound Intent Graph G_s = (V_scene, V_source, V_event, V_zone, E)  (Eq. 2).
    Recorded edges are copied from R_s; inferred edges carry evidence references."""
    used = {p for u in units for p in u["participants"]}
    used |= {u["source"].get("object_id") for u in units if u["source"].get("object_id")}
    nodes = []
    for o in bundle["objects"]:
        if o["id"] in used:
            nodes.append({"id": f"scene:{o['id']}", "type": "scene", "object_id": o["id"], "name": o.get("name"),
                          "materials": o.get("materials", [])})
    edges = []
    for r in bundle.get("relations", []):
        if r.get("a") in used and r.get("b") in used:
            edges.append({"type": r["type"], "a": f"scene:{r['a']}", "b": f"scene:{r['b']}",
                          "basis": "recorded", "t": r.get("t")})
    for u in units:
        src = f"source:{u['id']}"
        nodes.append({"id": src, "type": "source", "unit_id": u["id"], "semantics": u["semantics"],
                      "role": u["role"]})
        for p in u["participants"]:
            edges.append({"type": "participates_in", "a": f"scene:{p}", "b": src, "basis": "inferred",
                          "evidence": u["evidence"]})
        if u["source"].get("object_id"):
            edges.append({"type": "located_at", "a": src, "b": f"scene:{u['source']['object_id']}",
                          "basis": "inferred", "evidence": u["evidence"]})
        if u["trigger"]["type"] == "event":
            ev = f"event:{u['trigger']['event']}:{u['trigger']['object_id']}"
            if not any(n["id"] == ev for n in nodes):
                nodes.append({"id": ev, "type": "event", "kind": u["trigger"]["event"],
                              "object_id": u["trigger"]["object_id"], "callback": "observed"})
            edges.append({"type": "triggers", "a": ev, "b": src, "basis": "recorded"})
    return {"schema": "sonicintent.scene_graph/1", "nodes": nodes, "edges": edges}


# ----------------------------------------------------------------------------------------
# VLM planner
# ----------------------------------------------------------------------------------------
VLM_INSTRUCTIONS = """You plan scene audio for an existing Unity VR scene.
Input: object records (id, name, materials, components, callbacks), observed preview events
(collision/trigger/animation_phase with object ids and times) and images of candidate objects.
Return JSON only: {"units": [...]} where each unit is
{"semantics": str, "role": "bed"|"loop"|"one_shot", "participants": [object ids],
 "source": {"type": "object", "object_id": id} or {"type": "virtual"},
 "trigger": {"type": "always"} or {"type": "event", "event": "collision"|"trigger"|"animation_phase", "object_id": id},
 "material": str|null, "intensity": 0..1, "evidence": [observation ids], "rationale": str}
Rules: exactly one bed with a virtual source; loops are persistent sounds of a single object;
one_shot units MUST use an event kind that was observed for that object in the preview events;
proximity, visibility or motion alone never justify a one_shot. Use only ids from the input."""


class VLMPlanner:
    name = "vlm"

    def __init__(self, max_images: int = 8, retries: int = 2):
        self.base = os.environ["SONICINTENT_VLM_BASE_URL"].rstrip("/")
        self.key = os.environ["SONICINTENT_VLM_API_KEY"]
        self.model = os.environ.get("SONICINTENT_VLM_MODEL", "qwen3-vl-plus")
        self.max_images, self.retries = max_images, retries

    def _call(self, messages: list[dict]) -> str:
        body = json.dumps({"model": self.model, "messages": messages, "temperature": 0.2,
                           "response_format": {"type": "json_object"}}).encode()
        req = urllib.request.Request(f"{self.base}/chat/completions", data=body,
                                     headers={"Content-Type": "application/json",
                                              "Authorization": f"Bearer {self.key}"})
        with urllib.request.urlopen(req, timeout=180) as r:
            return json.loads(r.read())["choices"][0]["message"]["content"]

    def plan(self, bundle: dict, capture_dir: Path) -> Plan:
        compact = {
            "scene": bundle["scene"],
            "objects": [{k: o.get(k) for k in ("id", "name", "materials", "components", "callbacks")}
                        for o in bundle["objects"]],
            "events": [{k: e.get(k) for k in ("t", "kind", "a", "b", "intensity")}
                       for e in bundle.get("log", {}).get("events", [])][:300],
            "observations": [{k: o.get(k) for k in ("id", "kind", "targets")} for o in bundle.get("observations", [])],
        }
        content = [{"type": "text", "text": json.dumps(compact, ensure_ascii=False)}]
        imgs = [o for o in bundle.get("observations", []) if o["kind"] in ("overview", "closeup")][: self.max_images]
        for o in imgs:
            b64 = base64.b64encode((capture_dir / o["file"]).read_bytes()).decode()
            content.append({"type": "text", "text": f"observation {o['id']} targets {o['targets']}"})
            content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})
        messages = [{"role": "system", "content": VLM_INSTRUCTIONS}, {"role": "user", "content": content}]
        errors: list[str] = []
        for _ in range(self.retries + 1):
            raw = self._call(messages)
            try:
                units = json.loads(raw)["units"]
                errors = validate_units(bundle, units)
            except (json.JSONDecodeError, KeyError, TypeError) as e:
                errors = [f"invalid JSON: {e}"]
            if not errors:
                break
            messages += [{"role": "assistant", "content": raw},
                         {"role": "user", "content": "Fix these problems and return the full JSON again:\n" + "\n".join(errors)}]
        if errors:
            raise RuntimeError("VLM plan failed validation: " + "; ".join(errors))
        out = []
        objs = {o["id"]: o for o in bundle["objects"]}
        for i, v in enumerate(units):
            oid = v["source"].get("object_id")
            loud = float(v.get("intensity", 0.5))
            u = RulePlanner._unit(v["role"], v["semantics"], v.get("participants", []), v["source"],
                                  v["trigger"], _audible_range(objs[oid], loud) if oid else
                                  {"min_distance": 0.0, "max_distance": 0.0}, v.get("evidence", []),
                                  material=v.get("material"), intensity=loud,
                                  duration={"bed": BED_S, "loop": LOOP_S}.get(v["role"], ONESHOT_S))
            u["provenance"], u["rationale"], u["id"] = "vlm", v.get("rationale", ""), f"u{i:02d}_{slug(v['semantics'], 24)}"
            if u["trigger"]["type"] == "event":
                u["trigger"].update({"min_intensity": 0.05, "cooldown_s": 0.08})
                u["source"]["follow"] = True
            out.append(u)
        program = {"schema": "sonicintent.audio_program/1", "scene": bundle["scene"], "planner": f"vlm:{self.model}",
                   "units": out}
        return Plan(program, build_graph(bundle, out), {"unclassified_candidates": [], "skipped_without_event_hook": []})


def validate_units(bundle: dict, units: list[dict]) -> list[str]:
    ids = {o["id"] for o in bundle["objects"]}
    obs = {o["id"] for o in bundle.get("observations", [])}
    observed = {(e["kind"], e["a"]) for e in bundle.get("log", {}).get("events", [])}
    errs, beds = [], 0
    for i, u in enumerate(units):
        tag = f"unit {i} ({u.get('semantics')})"
        if u.get("role") not in ROLES:
            errs.append(f"{tag}: role must be one of {ROLES}")
            continue
        beds += u["role"] == "bed"
        src = u.get("source", {})
        if src.get("type") == "object" and src.get("object_id") not in ids:
            errs.append(f"{tag}: unknown source object {src.get('object_id')}")
        if u["role"] != "bed" and src.get("type") != "object":
            errs.append(f"{tag}: loops and one-shots need an object source")
        for p in u.get("participants", []):
            if p not in ids:
                errs.append(f"{tag}: unknown participant {p}")
        for e in u.get("evidence", []):
            if e not in obs:
                errs.append(f"{tag}: unknown observation {e}")
        t = u.get("trigger", {})
        if u["role"] == "one_shot":
            if t.get("type") != "event" or (t.get("event"), t.get("object_id")) not in observed:
                errs.append(f"{tag}: one_shot trigger must match an observed event (kind, object_id)")
    if beds != 1:
        errs.append(f"expected exactly one bed, got {beds}")
    return errs


def run(capture_dir: str | Path, planner: str = "auto") -> Plan:
    capture_dir = Path(capture_dir)
    bundle = load_json(capture_dir / "bundle.json")
    use_vlm = planner == "vlm" or (planner == "auto" and os.environ.get("SONICINTENT_VLM_API_KEY"))
    plan = VLMPlanner().plan(bundle, capture_dir) if use_vlm else RulePlanner().plan(bundle)
    errs = validate_units(bundle, plan.program["units"])
    if errs:
        raise RuntimeError("; ".join(errs))
    save_json(plan.program, capture_dir / "audio_program.json")
    save_json(plan.graph, capture_dir / "scene_graph.json")
    save_json(plan.report, capture_dir / "plan_report.json")
    roles = {r: sum(u["role"] == r for u in plan.program["units"]) for r in ROLES}
    capped = sum(c["dropped"] for c in plan.report.get("capped_repeats", []))
    print(f"[plan] planner={plan.program['planner']} units={len(plan.program['units'])} {roles}; "
          f"unclassified={len(plan.report['unclassified_candidates'])} "
          f"skipped_no_hook={len(plan.report['skipped_without_event_hook'])}"
          + (f" capped_repeats={capped}" if capped else ""))
    return plan


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("capture_dir")
    ap.add_argument("--planner", choices=["auto", "rule", "vlm"], default="auto")
    a = ap.parse_args()
    run(a.capture_dir, a.planner)
