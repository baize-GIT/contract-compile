"""Fault injection: derives one broken fixture per case from `fixtures/valid/` and checks that
the checker reports the expected category (E1..E6) at the expected document.

    python contracts/fixtures/inject.py            # build cases into fixtures/invalid/ and run them
    python contracts/fixtures/inject.py --list

Each case changes exactly one thing. A case passes when the checker reports at least one
error of the expected category in the expected document. The valid set must report zero errors.
"""
from __future__ import annotations

import argparse
import copy
import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "python"))

from sonicintent.contracts.check import check_documents  # noqa: E402

VALID = HERE / "valid"
INVALID = HERE / "invalid"
DOCS = {"bundle": "bundle.json", "program": "audio_program.json", "graph": "scene_graph.json",
        "manifest": "audioworld/manifest.json"}
MUG = "fx000000:Kitchen#0/Table#1/Mug#0"
FRIDGE = "fx000000:Kitchen#0/Fridge#0"


def _unit(d, uid):
    return next(u for u in d["program"]["units"] if u["id"] == uid)


def _asset(d, uid):
    return next(a for a in d["manifest"]["assets"] if a["unit_id"] == uid)


# (case id, expected category, expected doc, description, mutator(docs, pkg_dir))
CASES = [
    # E1 schema
    ("e1_missing_required", "E1", "program", "unit lost its `role` field",
     lambda d, p: _unit(d, "u01_fridge_hum").pop("role")),
    ("e1_wrong_type", "E1", "bundle", "event intensity is a string",
     lambda d, p: d["bundle"]["log"]["events"][0].__setitem__("intensity", "loud")),
    ("e1_out_of_range", "E1", "manifest", "asset intensity 1.7 > 1",
     lambda d, p: _asset(d, "u01_fridge_hum").__setitem__("intensity", 1.7)),
    ("e1_bad_enum", "E1", "program", "role 'ambient' not in enum",
     lambda d, p: _unit(d, "u01_fridge_hum").__setitem__("role", "ambient")),
    ("e1_unknown_field", "E1", "manifest", "typo `onsetoffset` instead of `onset_offset_s`",
     lambda d, p: _asset(d, "u02_mug_knock").__setitem__("onsetoffset", 0.01)),
    ("e1_wrong_document", "E1", "graph", "graph file holds a program",
     lambda d, p: d.__setitem__("graph", copy.deepcopy(d["program"]))),
    # E2 dangling references
    ("e2_program_unknown_object", "E2", "program", "loop bound to an object not in the bundle",
     lambda d, p: _unit(d, "u01_fridge_hum")["source"].__setitem__("object_id", "fx000000:Kitchen#0/Oven#9")),
    ("e2_program_unknown_evidence", "E2", "program", "evidence id not among observations",
     lambda d, p: _unit(d, "u02_mug_knock")["evidence"].append("clip_9999")),
    ("e2_graph_edge_to_nothing", "E2", "graph", "edge endpoint is not a node",
     lambda d, p: d["graph"]["edges"].append({"type": "located_at", "a": "source:u01_fridge_hum",
                                               "b": "scene:fx000000:Ghost#0", "basis": "inferred", "evidence": ["cu_2"]})),
    ("e2_manifest_unknown_template", "E2", "manifest", "asset points at a template that does not exist",
     lambda d, p: _asset(d, "u01_fridge_hum").__setitem__("template_id", "tpl_missing")),
    ("e2_manifest_unit_dropped", "E2", "manifest", "program unit has no compiled asset",
     lambda d, p: d["manifest"].__setitem__("assets", [a for a in d["manifest"]["assets"] if a["unit_id"] != "u01_fridge_hum"])),
    # E3 duplicate ids
    ("e3_duplicate_unit", "E3", "program", "two units share an id",
     lambda d, p: d["program"]["units"].append(copy.deepcopy(_unit(d, "u01_fridge_hum")))),
    ("e3_duplicate_asset", "E3", "manifest", "two assets share an id",
     lambda d, p: d["manifest"]["assets"].append(copy.deepcopy(_asset(d, "u01_fridge_hum")))),
    ("e3_duplicate_object", "E3", "bundle", "two objects share an id",
     lambda d, p: d["bundle"]["objects"].append(copy.deepcopy(d["bundle"]["objects"][1]))),
    # E4 role rules
    ("e4_one_shot_always", "E4", "manifest", "one-shot asset bound to an always-on rule",
     lambda d, p: _asset(d, "u02_mug_knock").__setitem__("rule_id", "rule_u01_fridge_hum")),
    ("e4_bed_on_object", "E4", "program", "background bed given an object source",
     lambda d, p: _unit(d, "u00_room_tone").__setitem__("source", {"type": "object", "object_id": FRIDGE})),
    ("e4_role_mismatch", "E4", "manifest", "asset role differs from its unit role",
     lambda d, p: (_asset(d, "u01_fridge_hum").__setitem__("role", "bed"))),
    # E5 unobserved hooks
    ("e5_program_unobserved_kind", "E5", "program", "one-shot on `trigger`, only `collision` observed",
     lambda d, p: _unit(d, "u02_mug_knock")["trigger"].__setitem__("event", "trigger")),
    ("e5_manifest_unobserved_object", "E5", "manifest", "rule hook on the fridge, which never collided",
     lambda d, p: next(r for r in d["manifest"]["rules"] if r["id"] == "rule_u02_mug_knock").__setitem__("object_id", FRIDGE)),
    # E6 asset files
    ("e6_missing_file", "E6", "manifest", "audio file deleted from the package",
     lambda d, p: (p / "audio" / "u01_fridge_hum__v0.wav").unlink()),
    ("e6_corrupt_file", "E6", "manifest", "audio file truncated to a broken header",
     lambda d, p: (p / "audio" / "u01_fridge_hum__v0.wav").write_bytes(b"RIFF\x00\x00")),
    ("e6_metadata_mismatch", "E6", "manifest", "declared sample rate differs from the file",
     lambda d, p: _asset(d, "u01_fridge_hum").__setitem__("sample_rate", 48000)),
    ("e6_hash_mismatch", "E6", "manifest", "file edited after compilation",
     lambda d, p: _flip_byte(p / "audio" / "u00_room_tone__v0.wav")),
    ("e6_onset_after_end", "E6", "manifest", "onset offset beyond the clip end",
     lambda d, p: _asset(d, "u02_mug_knock").__setitem__("onset_offset_s", 5.0)),
]


def _flip_byte(path: Path):
    b = bytearray(path.read_bytes())
    b[-1] ^= 0xFF
    path.write_bytes(bytes(b))


def load_valid() -> dict:
    return {k: json.loads((VALID / v).read_text(encoding="utf-8")) for k, v in DOCS.items()}


def materialize(case_id: str, mutate) -> Path:
    out = INVALID / case_id
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(VALID, out)
    docs = load_valid()
    mutate(docs, out / "audioworld")
    for k, rel in DOCS.items():
        (out / rel).write_text(json.dumps(docs[k], indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return out


def run_dir(d: Path):
    docs = {k: json.loads((d / v).read_text(encoding="utf-8")) for k, v in DOCS.items()}
    return check_documents(pkg_dir=d / "audioworld", **docs)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args(argv)
    if a.list:
        for cid, cat, doc, desc, _ in CASES:
            print(f"{cat}  {doc:8} {cid:32} {desc}")
        return 0
    if not VALID.exists():
        print("fixtures/valid missing; run build_fixtures.py first", file=sys.stderr)
        return 2
    base = run_dir(VALID)
    ok = not base.errors
    print(f"valid set: {len(base.errors)} errors {'OK' if ok else 'FAIL'}")
    for line in base.lines():
        print("   ", line)
    caught_by_cat: dict[str, list[bool]] = {}
    for cid, cat, doc, desc, mut in CASES:
        rep = run_dir(materialize(cid, mut))
        hit = any(c == cat and dn == doc for dn, c, i in rep.errors)
        caught_by_cat.setdefault(cat, []).append(hit)
        first = next((f"{c} {dn} {i.path} {i.code}" for dn, c, i in rep.errors if c == cat and dn == doc),
                     (rep.lines()[:1] or ["no errors"])[0])
        print(f"{'PASS' if hit else 'MISS'}  {cat} {cid:32} -> {first}")
        ok &= hit
    print("summary: " + ", ".join(f"{c} {sum(v)}/{len(v)}" for c, v in sorted(caught_by_cat.items())))
    print("ALL CAUGHT" if ok else "SOME CASES MISSED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
