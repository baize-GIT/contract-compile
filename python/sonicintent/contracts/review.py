"""Human review sheet for an Audio Program: one row per sound unit, marked accept / reject / edit.

    python -m sonicintent.contracts.review export <capture_dir> [--out review.csv]
    #   ... a reviewer fills the `decision` and `note` columns (Excel / WPS / any CSV editor) ...
    python -m sonicintent.contracts.review apply  <capture_dir> review.csv [--reviewer NAME]
    python -m sonicintent.contracts.review status <capture_dir> review.csv

decision values: accept | reject | edit | (blank = not yet reviewed)
  accept  keep the unit unchanged
  reject  drop the unit from the program (recorded in program.review with the note)
  edit    keep the unit, apply the edited cells of the columns marked [editable]

`apply` refuses to run while any row is blank unless --allow-pending is given, writes the
previous program to audio_program.json.bak, regenerates scene_graph.json, and re-runs the
contract checker so a bad edit cannot slip through. The CSV is UTF-8 with BOM so that Excel on
Chinese Windows opens it without mojibake.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import shutil
import sys
from pathlib import Path

DECISIONS = ("accept", "reject", "edit")
def _g(path):
    def get(u):
        x = u
        for k in path:
            x = x.get(k, "") if isinstance(x, dict) else ""
        return x
    return get


def _s(path, cast=str):
    def put(u, v):
        x = u
        for k in path[:-1]:
            x = x.setdefault(k, {})
        x[path[-1]] = cast(v)
    return put


# (column, getter, setter or None). Setter columns are editable when decision == edit.
COLUMNS = [
    ("unit_id", _g(["id"]), None),
    ("role", _g(["role"]), None),
    ("semantics", _g(["semantics"]), _s(["semantics"])),
    ("source_object", lambda u: u["source"].get("object_id", "virtual"), None),
    ("source_name", None, None),          # filled from the bundle
    ("trigger", lambda u: u["trigger"]["type"] if u["trigger"]["type"] == "always"
        else f"{u['trigger']['event']} x{u['trigger'].get('observed', '?')}", None),
    ("max_distance_m", _g(["audibility", "max_distance"]), _s(["audibility", "max_distance"], float)),
    ("intensity", _g(["generation", "intensity"]), _s(["generation", "intensity"], float)),
    ("prompt", _g(["generation", "prompt"]), _s(["generation", "prompt"])),
    ("evidence", lambda u: " ".join(u.get("evidence", [])), None),
    ("provenance", _g(["provenance"]), None),
    ("decision", lambda u: "", None),
    ("note", lambda u: "", None),
]
EDITABLE = [c for c, _, s in COLUMNS if s]
HEADER = [f"{c} [editable]" if c in EDITABLE else c for c, _, _ in COLUMNS]


def _load(d: Path):
    prog = json.loads((d / "audio_program.json").read_text(encoding="utf-8"))
    bpath = d / "bundle.json"
    bundle = json.loads(bpath.read_text(encoding="utf-8")) if bpath.exists() else None
    return prog, bundle


def export(d: Path, out: Path) -> Path:
    prog, bundle = _load(d)
    names = {o["id"]: o["path"] for o in (bundle or {}).get("objects", [])}
    with open(out, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(HEADER)
        for u in prog["units"]:
            row = []
            for col, get, _ in COLUMNS:
                if col == "source_name":
                    row.append(names.get(u["source"].get("object_id", ""), "virtual"))
                else:
                    row.append(get(u))
            w.writerow(row)
    print(f"wrote {out} ({len(prog['units'])} units). Fill `decision` with accept/reject/edit.")
    return out


def _read(csv_path: Path) -> list[dict]:
    with open(csv_path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    head = [h.replace(" [editable]", "").strip() for h in rows[0]]
    if head != [c for c, _, _ in COLUMNS]:
        raise SystemExit(f"unexpected header in {csv_path}; re-export the sheet")
    return [dict(zip(head, r)) for r in rows[1:] if any(c.strip() for c in r)]


def status(d: Path, csv_path: Path) -> dict:
    prog, _ = _load(d)
    rows = _read(csv_path)
    by = {r["unit_id"]: r for r in rows}
    counts = {"accept": 0, "reject": 0, "edit": 0, "pending": 0, "invalid": 0}
    problems = []
    for u in prog["units"]:
        r = by.get(u["id"])
        dec = (r or {}).get("decision", "").strip().lower()
        if not r:
            problems.append(f"{u['id']}: missing from sheet")
            counts["pending"] += 1
        elif not dec:
            counts["pending"] += 1
        elif dec not in DECISIONS:
            problems.append(f"{u['id']}: decision {dec!r} not in {DECISIONS}")
            counts["invalid"] += 1
        else:
            counts[dec] += 1
    for uid in set(by) - {u["id"] for u in prog["units"]}:
        problems.append(f"{uid}: in sheet but not in program")
    return {"counts": counts, "problems": problems}


def apply(d: Path, csv_path: Path, reviewer: str, allow_pending: bool = False) -> int:
    from ..plan import build_graph, serialize_unit
    from .check import check_documents

    st = status(d, csv_path)
    if st["problems"] or st["counts"]["invalid"]:
        print("\n".join(st["problems"]))
        return 1
    if st["counts"]["pending"] and not allow_pending:
        print(f"{st['counts']['pending']} units not yet reviewed; fill them or pass --allow-pending")
        return 1
    prog, bundle = _load(d)
    rows = {r["unit_id"]: r for r in _read(csv_path)}
    setters = {c: s for c, _, s in COLUMNS if s}
    kept, log = [], []
    for u in prog["units"]:
        r = rows.get(u["id"], {})
        dec = r.get("decision", "").strip().lower()
        if dec == "reject":
            log.append({"unit_id": u["id"], "decision": "reject", "note": r.get("note", "")})
            continue
        if dec == "edit":
            changed = {}
            for col, put in setters.items():
                cur = next(g for c, g, _ in COLUMNS if c == col)(u)
                new = r.get(col, "")
                if str(new).strip() != str(cur).strip():
                    try:
                        put(u, new)
                    except ValueError:
                        print(f"{u['id']}: {col}={new!r} is not a number")
                        return 1
                    changed[col] = {"from": cur, "to": new}
            if "prompt" not in changed and changed:
                u["generation"]["prompt"] = serialize_unit(u)   # keep prompt in sync with edited fields
            u["provenance"] = "manual" if changed else u.get("provenance", "rule")
            log.append({"unit_id": u["id"], "decision": "edit", "changed": changed, "note": r.get("note", "")})
        elif dec == "accept":
            log.append({"unit_id": u["id"], "decision": "accept", "note": r.get("note", "")})
        kept.append(u)
    shutil.copyfile(d / "audio_program.json", d / "audio_program.json.bak")
    prog["units"] = kept
    prog.setdefault("review", []).append({"reviewer": reviewer, "at": dt.datetime.now().isoformat(timespec="seconds"),
                                          "sheet": csv_path.name, "decisions": log})
    graph = build_graph(bundle, kept) if bundle else None
    rep = check_documents(bundle=bundle, program=prog, graph=graph)
    if rep.errors:
        print("edits break the contract; nothing written:")
        print("\n".join(rep.lines()))
        return 1
    (d / "audio_program.json").write_text(json.dumps(prog, indent=2, ensure_ascii=False), encoding="utf-8")
    if graph:
        (d / "scene_graph.json").write_text(json.dumps(graph, indent=2, ensure_ascii=False), encoding="utf-8")
    c = st["counts"]
    print(f"applied: accept={c['accept']} edit={c['edit']} reject={c['reject']} pending={c['pending']}; "
          f"{len(kept)} units remain; backup audio_program.json.bak")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export"); e.add_argument("dir", type=Path); e.add_argument("--out", type=Path)
    s = sub.add_parser("status"); s.add_argument("dir", type=Path); s.add_argument("sheet", type=Path)
    a = sub.add_parser("apply"); a.add_argument("dir", type=Path); a.add_argument("sheet", type=Path)
    a.add_argument("--reviewer", default="reviewer"); a.add_argument("--allow-pending", action="store_true")
    x = ap.parse_args(argv)
    if x.cmd == "export":
        export(x.dir, x.out or x.dir / "review.csv")
        return 0
    if x.cmd == "status":
        st = status(x.dir, x.sheet)
        print(st["counts"]); print("\n".join(st["problems"]))
        return 1 if st["problems"] else 0
    return apply(x.dir, x.sheet, x.reviewer, x.allow_pending)


if __name__ == "__main__":
    sys.exit(main())
