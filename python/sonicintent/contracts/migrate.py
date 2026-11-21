"""Bring documents produced before contract 1.0.0 up to the contract.

    python -m sonicintent.contracts.migrate <capture_dir>       # rewrites bundle.json in place (keeps .bak)

Changes applied to bundle.json:
  * parent -> nearest recorded ancestor (older scans pointed at filtered-out transforms)
  * child_of relations re-derived from the corrected parents
  * relations / events / observation targets whose endpoints are not recorded objects are dropped
    (they referred to filtered-out transforms) and counted in the summary
"""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path


def _ancestors(oid: str):
    """Object ids are '<guid>:a#0/b#1/c#2'; yields 'guid:a#0/b#1', 'guid:a#0'."""
    head, _, path = oid.partition(":")
    parts = path.split("/")
    for k in range(len(parts) - 1, 0, -1):
        yield f"{head}:{'/'.join(parts[:k])}"


def migrate_bundle(b: dict) -> dict:
    ids = {o["id"] for o in b["objects"]}
    fixed_parent = 0
    for o in b["objects"]:
        if o.get("parent") and o["parent"] not in ids:
            o["parent"] = next((a for a in _ancestors(o["id"]) if a in ids), "")
            fixed_parent += 1
    rel = [r for r in b.get("relations", []) if r["type"] != "child_of"]
    dropped_rel = sum(1 for r in rel if r["a"] not in ids or r["b"] not in ids)
    rel = [r for r in rel if r["a"] in ids and r["b"] in ids]
    rel = [{"type": "child_of", "a": o["id"], "b": o["parent"]} for o in b["objects"] if o.get("parent")] + rel
    b["relations"] = rel
    ev = b.get("log", {}).get("events", [])
    dropped_ev = sum(1 for e in ev if e["a"] not in ids)
    b["log"]["events"] = [e for e in ev if e["a"] in ids]
    for e in b["log"]["events"]:
        if e.get("b") and e["b"] not in ids:
            e["b"] = ""
    for o in b.get("observations", []):
        o["targets"] = [t for t in o.get("targets", []) if t in ids]
        if "visible" in o:
            o["visible"] = [t for t in o["visible"] if t in ids]
    return {"fixed_parent": fixed_parent, "dropped_relations": dropped_rel, "dropped_events": dropped_ev}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("capture_dir", type=Path)
    a = ap.parse_args(argv)
    p = a.capture_dir / "bundle.json"
    shutil.copyfile(p, p.with_suffix(".json.bak"))
    b = json.loads(p.read_text(encoding="utf-8"))
    s = migrate_bundle(b)
    p.write_text(json.dumps(b, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"migrated {p}: {s}")


if __name__ == "__main__":
    main()
