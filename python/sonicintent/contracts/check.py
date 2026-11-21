"""Contract checker: schema validation of each document plus cross-document reference checks.

    python -m sonicintent.contracts.check <dir>                 # auto-detect the four files
    python -m sonicintent.contracts.check --bundle b.json --program p.json --graph g.json --manifest m.json
    python -m sonicintent.contracts.check <dir> --json report.json

Exit code 0 = no errors (warnings allowed), 1 = errors, 2 = usage / unreadable input.

Error categories (the six used by the fault-injection fixtures, see fixtures/inject.py):
  E1 schema       missing required field, wrong type, unknown field, value out of range/enum
  E2 dangling     an id referenced by one document does not exist where it should
  E3 duplicate    the same id defined twice within a document
  E4 role         role-specific rule broken (one-shot without event trigger, bed with object source, ...)
  E5 hook         one-shot bound to an event kind that was never observed for that object
  E6 asset        manifest asset file missing / unreadable / mismatching its declared metadata
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import wave
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .definitions import FILENAMES, SCHEMA_CONST, SCHEMAS
from .schema import Issue, validate

CATEGORY = {"schema": "E1", "dangling": "E2", "duplicate": "E3", "role": "E4", "hook": "E5", "asset": "E6"}


@dataclass
class Report:
    issues: list[tuple[str, str, Issue]] = field(default_factory=list)   # (doc, category, issue)
    checked: list[str] = field(default_factory=list)

    def add(self, doc: str, cat: str, path: str, code: str, msg: str, severity: str = "error"):
        self.issues.append((doc, CATEGORY[cat], Issue(path, code, msg, severity)))

    @property
    def errors(self):
        return [x for x in self.issues if x[2].severity == "error"]

    def categories(self) -> Counter:
        return Counter(c for _, c, i in self.issues if i.severity == "error")

    def lines(self) -> list[str]:
        return [f"{c} {d:8} {i}" for d, c, i in self.issues]

    def to_json(self) -> dict:
        return {"checked": self.checked, "error_count": len(self.errors),
                "categories": dict(self.categories()),
                "issues": [{"doc": d, "category": c, "severity": i.severity, "path": i.path,
                            "code": i.code, "message": i.message} for d, c, i in self.issues]}


def _dupes(items, key):
    c = Counter(key(x) for x in items)
    return [k for k, n in c.items() if n > 1]


def check_schema(doc: str, data: dict, rep: Report) -> None:
    for i in validate(data, SCHEMAS[doc]):
        rep.add(doc, "schema", i.path, i.code, i.message)


# ------------------------------------------------------------------ per-document semantics
def check_bundle(b: dict, rep: Report) -> None:
    objs = b.get("objects", [])
    ids = {o.get("id") for o in objs}
    for k in _dupes(objs, lambda o: o.get("id")):
        rep.add("bundle", "duplicate", "/objects", "duplicate_id", f"object id {k!r} defined more than once")
    for k in _dupes(b.get("observations", []), lambda o: o.get("id")):
        rep.add("bundle", "duplicate", "/observations", "duplicate_id", f"observation id {k!r} defined more than once")
    for i, o in enumerate(objs):
        if o.get("parent") and o["parent"] not in ids:
            rep.add("bundle", "dangling", f"/objects/{i}/parent", "unknown_object", f"parent {o['parent']!r} not in objects")
    for i, r in enumerate(b.get("relations", [])):
        for end in ("a", "b"):
            if r.get(end) not in ids:
                rep.add("bundle", "dangling", f"/relations/{i}/{end}", "unknown_object", f"{r.get(end)!r} not in objects")
    for i, e in enumerate(b.get("log", {}).get("events", [])):
        if e.get("a") not in ids:
            rep.add("bundle", "dangling", f"/log/events/{i}/a", "unknown_object", f"{e.get('a')!r} not in objects")
        if e.get("b") and e["b"] not in ids:
            rep.add("bundle", "dangling", f"/log/events/{i}/b", "unknown_object", f"{e['b']!r} not in objects", "warning")
    dur = b.get("log", {}).get("duration")
    if dur:
        for i, e in enumerate(b.get("log", {}).get("events", [])):
            if e.get("t", 0) > dur + 1e-3:
                rep.add("bundle", "schema", f"/log/events/{i}/t", "after_end", f"t={e['t']} > log duration {dur}")
    for i, o in enumerate(b.get("observations", [])):
        for t in o.get("targets", []):
            if t not in ids:
                rep.add("bundle", "dangling", f"/observations/{i}/targets", "unknown_object", f"target {t!r} not in objects")


def check_program(p: dict, rep: Report, bundle: dict | None) -> None:
    units = p.get("units", [])
    for k in _dupes(units, lambda u: u.get("id")):
        rep.add("program", "duplicate", "/units", "duplicate_id", f"unit id {k!r} defined more than once")
    beds = [i for i, u in enumerate(units) if u.get("role") == "bed"]
    if len(beds) > 1:
        rep.add("program", "role", "/units", "multiple_beds", f"{len(beds)} background beds (units {beds}); expected at most 1")
    for i, u in enumerate(units):
        role, src, trig = u.get("role"), u.get("source", {}), u.get("trigger", {})
        if role == "bed" and src.get("type") != "virtual":
            rep.add("program", "role", f"/units/{i}/source", "bed_not_virtual", "background bed must use a virtual source")
        if role in ("loop", "one_shot") and src.get("type") != "object":
            rep.add("program", "role", f"/units/{i}/source", "local_without_object", f"{role} needs an object source")
        if role == "one_shot" and trig.get("type") == "event" and src.get("object_id") and \
                trig.get("object_id") != src.get("object_id"):
            rep.add("program", "role", f"/units/{i}/trigger/object_id", "trigger_source_mismatch",
                    "one-shot must be triggered by its own source object", "warning")
        aud = u.get("audibility", {})
        if aud and aud.get("max_distance", 0) < aud.get("min_distance", 0):
            rep.add("program", "schema", f"/units/{i}/audibility", "range_inverted", "max_distance < min_distance")
        if role != "bed" and aud and aud.get("max_distance", 0) <= 0:
            rep.add("program", "role", f"/units/{i}/audibility/max_distance", "zero_range", "local source with no audible range")
    if bundle is None:
        return
    ids = {o["id"] for o in bundle.get("objects", [])}
    obs = {o["id"] for o in bundle.get("observations", [])}
    observed = {(e["kind"], e["a"]) for e in bundle.get("log", {}).get("events", [])}
    for i, u in enumerate(units):
        src, trig = u.get("source", {}), u.get("trigger", {})
        if src.get("object_id") and src["object_id"] not in ids:
            rep.add("program", "dangling", f"/units/{i}/source/object_id", "unknown_object", f"{src['object_id']!r} not in bundle")
        for j, x in enumerate(u.get("participants", [])):
            if x not in ids:
                rep.add("program", "dangling", f"/units/{i}/participants/{j}", "unknown_object", f"{x!r} not in bundle")
        for j, x in enumerate(u.get("evidence", [])):
            if x not in obs:
                rep.add("program", "dangling", f"/units/{i}/evidence/{j}", "unknown_observation", f"{x!r} not in bundle observations")
        if trig.get("type") == "event":
            if trig.get("object_id") not in ids:
                rep.add("program", "dangling", f"/units/{i}/trigger/object_id", "unknown_object", f"{trig.get('object_id')!r} not in bundle")
            elif (trig.get("event"), trig.get("object_id")) not in observed:
                rep.add("program", "hook", f"/units/{i}/trigger", "unobserved_hook",
                        f"{trig.get('event')} on {trig.get('object_id')} never observed in the preview log")


def check_graph(g: dict, rep: Report, program: dict | None, bundle: dict | None) -> None:
    nodes = g.get("nodes", [])
    for k in _dupes(nodes, lambda n: n.get("id")):
        rep.add("graph", "duplicate", "/nodes", "duplicate_id", f"node id {k!r} defined more than once")
    nid = {n.get("id") for n in nodes}
    for i, e in enumerate(g.get("edges", [])):
        for end in ("a", "b"):
            if e.get(end) not in nid:
                rep.add("graph", "dangling", f"/edges/{i}/{end}", "unknown_node", f"{e.get(end)!r} is not a node")
    for i, n in enumerate(nodes):
        prefix = n.get("id", "").split(":", 1)[0]
        if prefix and prefix != n.get("type"):
            rep.add("graph", "schema", f"/nodes/{i}/id", "prefix_type_mismatch", f"id prefix {prefix!r} != type {n.get('type')!r}")
    if bundle is not None:
        ids = {o["id"] for o in bundle.get("objects", [])}
        for i, n in enumerate(nodes):
            if n.get("type") in ("scene", "event") and n.get("object_id") and n["object_id"] not in ids:
                rep.add("graph", "dangling", f"/nodes/{i}/object_id", "unknown_object", f"{n['object_id']!r} not in bundle")
    if program is not None:
        uids = {u["id"] for u in program.get("units", [])}
        src_units = {n.get("unit_id") for n in nodes if n.get("type") == "source"}
        for i, n in enumerate(nodes):
            if n.get("type") == "source" and n.get("unit_id") not in uids:
                rep.add("graph", "dangling", f"/nodes/{i}/unit_id", "unknown_unit", f"{n.get('unit_id')!r} not in program")
        for u in sorted(uids - src_units):
            rep.add("graph", "dangling", "/nodes", "unit_without_source_node", f"program unit {u!r} has no source node")


def check_manifest(m: dict, rep: Report, program: dict | None, bundle: dict | None, pkg_dir: Path | None) -> None:
    assets, anchors, templates, rules = (m.get(k, []) for k in ("assets", "anchors", "templates", "rules"))
    for name, items, key in (("assets", assets, "asset_id"), ("anchors", anchors, "id"),
                             ("templates", templates, "id"), ("rules", rules, "id")):
        for k in _dupes(items, lambda x: x.get(key)):
            rep.add("manifest", "duplicate", f"/{name}", "duplicate_id", f"{key} {k!r} defined more than once")
    anc = {a.get("id"): a for a in anchors}
    tpl = {t.get("id"): t for t in templates}
    rul = {r.get("id"): r for r in rules}
    for i, a in enumerate(assets):
        for fld, table in (("anchor_id", anc), ("template_id", tpl), ("rule_id", rul)):
            if a.get(fld) not in table:
                rep.add("manifest", "dangling", f"/assets/{i}/{fld}", "unknown_ref", f"{a.get(fld)!r} not defined")
        t = tpl.get(a.get("template_id"))
        if t and t.get("role") != a.get("role"):
            rep.add("manifest", "role", f"/assets/{i}/role", "role_mismatch", f"asset role {a.get('role')} != template role {t.get('role')}")
        r = rul.get(a.get("rule_id"))
        if a.get("role") == "one_shot" and r and r.get("type") != "event":
            rep.add("manifest", "role", f"/assets/{i}/rule_id", "one_shot_without_event", "one-shot asset bound to an always-on rule")
        if a.get("role") in ("bed", "loop") and r and r.get("type") == "event":
            rep.add("manifest", "role", f"/assets/{i}/rule_id", "loop_on_event", f"{a.get('role')} asset bound to an event rule", "warning")
        an = anc.get(a.get("anchor_id"))
        if a.get("role") == "bed" and an and an.get("type") != "virtual":
            rep.add("manifest", "role", f"/assets/{i}/anchor_id", "bed_not_virtual", "bed asset must use a virtual anchor")
        if a.get("role") == "one_shot" and a.get("onset_offset_s") is not None and a.get("duration_s") is not None \
                and a["onset_offset_s"] >= a["duration_s"]:
            rep.add("manifest", "asset", f"/assets/{i}/onset_offset_s", "onset_after_end", "onset offset beyond clip end")
        lp = a.get("loop")
        if isinstance(lp, dict) and a.get("duration_s") and a.get("sample_rate"):
            n = round(a["duration_s"] * a["sample_rate"])
            if lp.get("loop_end_sample", 0) > n + 1 or lp.get("loop_start_sample", 0) >= lp.get("loop_end_sample", 0):
                rep.add("manifest", "asset", f"/assets/{i}/loop", "loop_out_of_range", f"loop [{lp.get('loop_start_sample')},{lp.get('loop_end_sample')}) vs {n} samples")
    for i, r in enumerate(rules):
        if r.get("template_id") not in tpl:
            rep.add("manifest", "dangling", f"/rules/{i}/template_id", "unknown_ref", f"{r.get('template_id')!r} not defined")
        if r.get("anchor_id") not in anc:
            rep.add("manifest", "dangling", f"/rules/{i}/anchor_id", "unknown_ref", f"{r.get('anchor_id')!r} not defined")
    used = {a.get("template_id") for a in assets}
    for t in templates:
        if t.get("id") not in used:
            rep.add("manifest", "dangling", "/templates", "template_without_asset", f"template {t.get('id')!r} has no asset", "warning")
    if m.get("checks", {}).get("errors"):
        rep.add("manifest", "schema", "/checks/errors", "compiler_errors", f"package carries {len(m['checks']['errors'])} compiler errors")

    if program is not None:
        uids = {u["id"]: u for u in program.get("units", [])}
        for i, a in enumerate(assets):
            u = uids.get(a.get("unit_id"))
            if u is None:
                rep.add("manifest", "dangling", f"/assets/{i}/unit_id", "unknown_unit", f"{a.get('unit_id')!r} not in program")
            elif u.get("role") != a.get("role"):
                rep.add("manifest", "role", f"/assets/{i}/role", "role_mismatch", f"asset role {a.get('role')} != unit role {u.get('role')}")
        covered = {a.get("unit_id") for a in assets}
        for u in sorted(set(uids) - covered):
            rep.add("manifest", "dangling", "/assets", "unit_without_asset", f"program unit {u!r} has no compiled asset")
    if bundle is not None:
        ids = {o["id"]: o for o in bundle.get("objects", [])}
        observed = {(e["kind"], e["a"]) for e in bundle.get("log", {}).get("events", [])}
        for i, an in enumerate(anchors):
            if an.get("type") == "object":
                o = ids.get(an.get("object_id"))
                if o is None:
                    rep.add("manifest", "dangling", f"/anchors/{i}/object_id", "unknown_object", f"{an.get('object_id')!r} not in bundle")
                elif an.get("path") != o.get("path"):
                    rep.add("manifest", "dangling", f"/anchors/{i}/path", "path_mismatch", f"anchor path {an.get('path')!r} != bundle path {o.get('path')!r}")
        for i, r in enumerate(rules):
            if r.get("type") == "event" and (r.get("event"), r.get("object_id")) not in observed:
                rep.add("manifest", "hook", f"/rules/{i}", "unobserved_hook", f"{r.get('event')} on {r.get('object_id')} never observed")

    if pkg_dir is not None:
        for i, a in enumerate(assets):
            f = pkg_dir / a.get("file", "")
            if not f.is_file():
                rep.add("manifest", "asset", f"/assets/{i}/file", "missing_file", f"{a.get('file')} not found in package")
                continue
            try:
                with wave.open(str(f), "rb") as w:
                    sr, ch, n = w.getframerate(), w.getnchannels(), w.getnframes()
            except (wave.Error, EOFError) as e:
                rep.add("manifest", "asset", f"/assets/{i}/file", "unreadable_audio", f"{a.get('file')}: {e}")
                continue
            if sr != a.get("sample_rate"):
                rep.add("manifest", "asset", f"/assets/{i}/sample_rate", "metadata_mismatch", f"file {sr} Hz != declared {a.get('sample_rate')}")
            if ch != a.get("channels"):
                rep.add("manifest", "asset", f"/assets/{i}/channels", "metadata_mismatch", f"file {ch} ch != declared {a.get('channels')}")
            if a.get("duration_s") and abs(n / sr - a["duration_s"]) > 0.01:
                rep.add("manifest", "asset", f"/assets/{i}/duration_s", "metadata_mismatch", f"file {n / sr:.3f}s != declared {a['duration_s']}")
            h = a.get("sha256", "")
            if h and not hashlib.sha256(f.read_bytes()).hexdigest().startswith(h):
                rep.add("manifest", "asset", f"/assets/{i}/sha256", "hash_mismatch", "file content changed after compilation")


# ------------------------------------------------------------------ entry points
def load(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def check_documents(bundle=None, program=None, graph=None, manifest=None, pkg_dir: Path | None = None) -> Report:
    rep = Report()
    docs = {"bundle": bundle, "program": program, "graph": graph, "manifest": manifest}
    for name, d in docs.items():
        if d is None:
            continue
        rep.checked.append(name)
        if d.get("schema") != SCHEMA_CONST[name]:
            rep.add(name, "schema", "/schema", "wrong_document",
                    f"expected {SCHEMA_CONST[name]!r}, got {d.get('schema')!r}")
            continue
        check_schema(name, d, rep)
    if bundle is not None and bundle.get("schema") == SCHEMA_CONST["bundle"]:
        check_bundle(bundle, rep)
    if program is not None and program.get("schema") == SCHEMA_CONST["program"]:
        check_program(program, rep, bundle)
    if graph is not None and graph.get("schema") == SCHEMA_CONST["graph"]:
        check_graph(graph, rep, program, bundle)
    if manifest is not None and manifest.get("schema") == SCHEMA_CONST["manifest"]:
        check_manifest(manifest, rep, program, bundle, pkg_dir)
    return rep


def find_documents(d: Path) -> dict[str, Path]:
    """Looks for the four files in d and in d/audioworld (the compiler's package dir)."""
    out = {}
    for name, fn in FILENAMES.items():
        for cand in (d / fn, d / "audioworld" / fn):
            if cand.is_file():
                out[name] = cand
                break
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Validate SonicIntent contract documents.")
    ap.add_argument("dir", nargs="?", type=Path, help="capture or package directory")
    for n in FILENAMES:
        ap.add_argument(f"--{n}", type=Path)
    ap.add_argument("--package", type=Path, help="package dir for asset file checks (default: manifest's dir)")
    ap.add_argument("--json", type=Path, help="write report JSON here")
    ap.add_argument("-q", "--quiet", action="store_true")
    a = ap.parse_args(argv)
    paths = find_documents(a.dir) if a.dir else {}
    for n in FILENAMES:
        if getattr(a, n):
            paths[n] = getattr(a, n)
    if not paths:
        ap.error("no documents found; give a directory or --bundle/--program/--graph/--manifest")
    try:
        docs = {n: load(p) for n, p in paths.items()}
    except (OSError, json.JSONDecodeError) as e:
        print(f"cannot read input: {e}", file=sys.stderr)
        return 2
    pkg = a.package or (paths["manifest"].parent if "manifest" in paths else None)
    rep = check_documents(pkg_dir=pkg, **docs)
    if not a.quiet:
        for line in rep.lines():
            print(line)
    cats = ", ".join(f"{k}={v}" for k, v in sorted(rep.categories().items())) or "none"
    warn = sum(1 for *_, i in rep.issues if i.severity == "warning")
    print(f"checked {', '.join(rep.checked)}: {len(rep.errors)} errors ({cats}), {warn} warnings")
    if a.json:
        a.json.write_text(json.dumps(rep.to_json(), indent=2, ensure_ascii=False), encoding="utf-8")
    return 1 if rep.errors else 0


if __name__ == "__main__":
    sys.exit(main())
