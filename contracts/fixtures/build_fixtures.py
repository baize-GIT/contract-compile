"""Builds the canonical valid fixture set `fixtures/valid/` (stdlib only).

A tiny kitchen: one room, a fridge (loop), a mug that was seen hitting the table (one-shot),
a virtual room-tone bed. Three 16-bit mono WAVs are synthesized so asset checks can run.

    python contracts/fixtures/build_fixtures.py
"""
from __future__ import annotations

import hashlib
import json
import math
import struct
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "valid"
G = "fx000000"
SR = 44100


def oid(path: str) -> str:
    return f"{G}:{path}"


def write_wav(path: Path, seconds: float, kind: str) -> tuple[float, str]:
    n = int(SR * seconds)
    frames = bytearray()
    for i in range(n):
        t = i / SR
        if kind == "hum":
            x = 0.05 * math.sin(2 * math.pi * 60 * t) + 0.02 * math.sin(2 * math.pi * 120 * t)
        elif kind == "tone":
            x = 0.02 * math.sin(2 * math.pi * 200 * t) * (0.6 + 0.4 * math.sin(2 * math.pi * 0.5 * t))
        else:  # click: 10 ms pre-roll, 3 kHz decaying burst
            tt = t - 0.01
            x = 0.0 if tt < 0 else 0.6 * math.exp(-tt * 40) * math.sin(2 * math.pi * 3000 * tt)
        frames += struct.pack("<h", int(max(-1, min(1, x)) * 32767))
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes(bytes(frames))
    return n / SR, hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def v(x, y, z):
    return {"x": x, "y": y, "z": z}


def build() -> dict:
    room, fridge, table, mug = oid("Kitchen#0"), oid("Kitchen#0/Fridge#0"), oid("Kitchen#0/Table#1"), oid("Kitchen#0/Table#1/Mug#0")
    scene = {"name": "FixtureKitchen", "path": "Assets/Scenes/FixtureKitchen.unity", "guid": G, "unity": "2022.3.62f3c1"}

    def obj(i, name, path, parent, pos, size, comps, cbs=(), mats=(), dyn=False):
        return {"id": i, "parent": parent, "name": name, "path": path, "position": v(*pos), "euler": v(0, 0, 0),
                "bounds": {"center": v(*pos), "size": v(*size)}, "materials": list(mats), "components": list(comps),
                "callbacks": list(cbs), "dynamic": dyn, "animation": []}

    bundle = {
        "schema": "sonicintent.bundle/1", "scene": scene,
        "objects": [
            obj(room, "Kitchen", "Kitchen", "", (0, 1.4, 0), (6, 2.8, 5), ["MeshRenderer"], mats=["Plaster"]),
            obj(fridge, "Fridge", "Kitchen/Fridge", room, (-2.5, 0.9, 1.5), (0.8, 1.8, 0.7), ["MeshRenderer", "BoxCollider"], mats=["Metal"]),
            obj(table, "Table", "Kitchen/Table", room, (0.5, 0.4, 0), (1.2, 0.8, 0.8), ["MeshRenderer", "BoxCollider"], mats=["Wood"]),
            obj(mug, "Mug", "Kitchen/Table/Mug", table, (0.5, 0.86, 0), (0.09, 0.1, 0.09),
                ["MeshRenderer", "Rigidbody", "CapsuleCollider"], ["collision"], ["Ceramic"], True),
        ],
        "relations": [{"type": "child_of", "a": fridge, "b": room}, {"type": "child_of", "a": table, "b": room},
                      {"type": "child_of", "a": mug, "b": table}, {"type": "near", "a": mug, "b": table, "value": 0.0},
                      {"type": "contact", "a": mug, "b": table, "value": 0.55, "t": 3.2}],
        "log": {"duration": 10.0, "sample_hz": 10.0,
                "samples": [{"t": 3.0, "id": mug, "p": v(0.5, 1.0, 0), "v": v(0, -1.2, 0)},
                            {"t": 3.1, "id": mug, "p": v(0.5, 0.9, 0), "v": v(0, -1.0, 0)}],
                "events": [{"t": 3.2, "kind": "collision", "a": mug, "b": table, "intensity": 0.55, "p": v(0.5, 0.82, 0)}]},
        "observations": [
            {"id": "ov_0", "kind": "overview", "file": "images/ov_0.png", "targets": [], "visible": [fridge, table, mug],
             "camera": {"position": v(2, 1.6, -2), "forward": v(-0.6, -0.2, 0.7), "fov": 50, "width": 512, "height": 384}},
            {"id": "cu_1", "kind": "closeup", "file": "images/cu_1.png", "targets": [mug], "visible": [mug, table]},
            {"id": "cu_2", "kind": "closeup", "file": "images/cu_2.png", "targets": [fridge], "visible": [fridge]},
        ],
    }

    def gen(prompt, inten, dur, loop):
        return {"material": None, "intensity": inten, "duration": dur, "loopable": loop, "dry": True, "variants": 1,
                "prompt": prompt, "negative": "music, speech"}

    units = [
        {"id": "u00_room_tone", "semantics": "quiet kitchen room tone", "role": "bed", "participants": [],
         "source": {"type": "virtual"}, "trigger": {"type": "always"}, "audibility": {"min_distance": 0, "max_distance": 0},
         "evidence": ["ov_0"], "generation": gen("quiet kitchen room tone, continuous ambient background", 0.3, 8.0, True),
         "provenance": "rule"},
        {"id": "u01_fridge_hum", "semantics": "refrigerator compressor hum", "role": "loop", "participants": [fridge],
         "source": {"type": "object", "object_id": fridge}, "trigger": {"type": "always"},
         "audibility": {"min_distance": 0.5, "max_distance": 18.0}, "evidence": ["cu_2"],
         "generation": {**gen("refrigerator compressor hum, metal material, steady", 0.35, 6.0, True), "material": "metal"},
         "provenance": "rule"},
        {"id": "u02_mug_knock", "semantics": "ceramic mug knocking on a wooden table", "role": "one_shot",
         "participants": [mug, table], "source": {"type": "object", "object_id": mug, "follow": True},
         "trigger": {"type": "event", "event": "collision", "object_id": mug, "min_intensity": 0.05, "cooldown_s": 0.08, "observed": 1},
         "audibility": {"min_distance": 0.5, "max_distance": 20.0}, "evidence": ["cu_1"],
         "generation": {**gen("ceramic mug knocking on a wooden table, single impact", 0.55, 2.0, False), "material": "ceramic"},
         "provenance": "rule"},
    ]
    program = {"schema": "sonicintent.audio_program/1", "scene": scene, "planner": "rule", "units": units}

    nodes = [{"id": f"scene:{x}", "type": "scene", "object_id": x} for x in (fridge, table, mug)]
    nodes += [{"id": f"source:{u['id']}", "type": "source", "unit_id": u["id"], "role": u["role"]} for u in units]
    nodes += [{"id": f"event:collision:{mug}", "type": "event", "kind": "collision", "object_id": mug}]
    edges = [
        {"type": "child_of", "a": f"scene:{mug}", "b": f"scene:{table}", "basis": "recorded"},
        {"type": "contact", "a": f"scene:{mug}", "b": f"scene:{table}", "basis": "recorded", "t": 3.2},
        {"type": "participates_in", "a": f"scene:{fridge}", "b": "source:u01_fridge_hum", "basis": "inferred", "evidence": ["cu_2"]},
        {"type": "located_at", "a": "source:u01_fridge_hum", "b": f"scene:{fridge}", "basis": "inferred", "evidence": ["cu_2"]},
        {"type": "participates_in", "a": f"scene:{mug}", "b": "source:u02_mug_knock", "basis": "inferred", "evidence": ["cu_1"]},
        {"type": "participates_in", "a": f"scene:{table}", "b": "source:u02_mug_knock", "basis": "inferred", "evidence": ["cu_1"]},
        {"type": "located_at", "a": "source:u02_mug_knock", "b": f"scene:{mug}", "basis": "inferred", "evidence": ["cu_1"]},
        {"type": "triggers", "a": f"event:collision:{mug}", "b": "source:u02_mug_knock", "basis": "recorded"},
    ]
    graph = {"schema": "sonicintent.scene_graph/1", "nodes": nodes, "edges": edges}

    pkg = OUT / "audioworld"
    specs = {"u00_room_tone": ("tone", 7.76), "u01_fridge_hum": ("hum", 5.76), "u02_mug_knock": ("click", 0.25)}
    assets, anchors, templates, rules = [], [], [], []
    for u in units:
        kind, dur = specs[u["id"]]
        aid = f"{u['id']}__v0"
        d, h = write_wav(pkg / "audio" / f"{aid}.wav", dur, kind)
        anc = f"anc_{u['id']}"
        if u["source"]["type"] == "virtual":
            anchors.append({"id": anc, "type": "virtual"})
        else:
            o = next(x for x in bundle["objects"] if x["id"] == u["source"]["object_id"])
            anchors.append({"id": anc, "type": "object", "object_id": o["id"], "path": o["path"],
                            "dynamic": o["dynamic"], "follow": bool(u["source"].get("follow", o["dynamic"]))})
        templates.append({"id": f"tpl_{u['id']}", "unit_id": u["id"], "role": u["role"],
                          "variant_selection": "intensity_then_stable_seed", "spatial": u["role"] != "bed",
                          "loop": u["role"] != "one_shot"})
        rules.append({"id": f"rule_{u['id']}", "template_id": f"tpl_{u['id']}", "anchor_id": anc, **u["trigger"],
                      "audibility": u["audibility"]})
        a = {"asset_id": aid, "unit_id": u["id"], "file": f"audio/{aid}.wav", "role": u["role"],
             "participants": u["participants"], "anchor_id": anc, "template_id": f"tpl_{u['id']}",
             "rule_id": f"rule_{u['id']}", "audibility": u["audibility"], "duration_s": round(d, 4), "sample_rate": SR,
             "channels": 1, "loudness_dbfs_rms": {"bed": -30.0, "loop": -24.0, "one_shot": -18.0}[u["role"]], "variant": 0,
             "intensity": u["generation"]["intensity"], "sha256": h,
             "provenance": {"original": f"original/{aid}.wav", "steps": [{"op": "synthetic_fixture"}]}}
        if u["role"] == "one_shot":
            a["onset_offset_s"] = 0.01
        else:
            a["loop"] = {"loop_start_sample": 0, "loop_end_sample": int(round(d * SR)), "crossfade_s": 0.25}
        assets.append(a)
    manifest = {"schema": "sonicintent.audioworld/1", "scene": scene, "planner": "rule", "generator": "fixture",
                "assets": assets, "anchors": anchors, "templates": templates, "rules": rules, "zones": [],
                "checks": {"errors": [], "warnings": []}}
    return {"bundle.json": bundle, "audio_program.json": program, "scene_graph.json": graph,
            "audioworld/manifest.json": manifest}


def main():
    docs = build()
    for rel, d in docs.items():
        p = OUT / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(d, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote valid fixtures to {OUT}")


if __name__ == "__main__":
    main()
