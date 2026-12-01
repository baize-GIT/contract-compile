"""Editability diff between two AudioWorld builds: tells a timbre edit from a binding edit.

    python -m sonicintent.tools.editdiff <old> <new> [--json out.json] [--md out.md]

<old>/<new> are package dirs (containing manifest.json) or capture dirs (containing audioworld/).

Each changed field is put in exactly one category:
  timbre     what it sounds like: semantics, prompt, negative, material, intensity, duration,
             variants, or the generator's original waveform (original_sha256)
  binding    who plays it: source object / type / follow, participants, anchor object / path / follow
  trigger    when it plays: trigger type / event / object, min_intensity, cooldown
  range      how far it is heard: audibility min / max distance
  structure  units or assets added / removed, role changed
  derived    results of processing that follow from the above: processed hash, duration, onset,
             loop bounds, loudness

A unit's categories are its changes minus "derived" (derived alone means "not edited by a person").
Locality: an edit is local when no un-edited unit shows any change. Exit code 1 when it is not.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

TIMBRE_GEN = ("prompt", "negative", "material", "intensity", "duration", "variants")
TRIGGER = ("type", "event", "object_id", "min_intensity", "cooldown_s")
DERIVED = ("duration_s", "onset_offset_s", "loop", "loudness_lufs")
CATS = ("timbre", "binding", "trigger", "range", "structure", "derived")
LABEL = {"timbre": "改音色", "binding": "改绑定", "trigger": "改触发", "range": "改传播范围",
         "structure": "增删/改角色", "derived": "派生变化"}


def pkg_dir(p: Path) -> Path:
    p = Path(p)
    return p if (p / "manifest.json").is_file() else p / "audioworld"


def load(p: Path) -> dict:
    pkg = pkg_dir(p)
    r = lambda n: json.loads((pkg / n).read_text(encoding="utf-8"))  # noqa: E731
    m = r("manifest.json")
    return {"pkg": pkg, "units": {u["id"]: u for u in r("audio_program.json")["units"]},
            "assets": {a["asset_id"]: a for a in m["assets"]},
            "anchors": {a["id"]: a for a in m["anchors"]}}


def _c(cat, unit, field, old, new):
    return {"unit": unit, "category": cat, "field": field, "old": old, "new": new}


def diff(old: dict, new: dict) -> dict:
    ch = []
    ou, nu = old["units"], new["units"]
    for uid in sorted(set(ou) - set(nu)):
        ch.append(_c("structure", uid, "unit", "present", "removed"))
    for uid in sorted(set(nu) - set(ou)):
        ch.append(_c("structure", uid, "unit", "absent", "added"))
    for uid in sorted(set(ou) & set(nu)):
        a, b = ou[uid], nu[uid]
        if a["role"] != b["role"]:
            ch.append(_c("structure", uid, "role", a["role"], b["role"]))
        if a["semantics"] != b["semantics"]:
            ch.append(_c("timbre", uid, "semantics", a["semantics"], b["semantics"]))
        for k in TIMBRE_GEN:
            if a["generation"].get(k) != b["generation"].get(k):
                ch.append(_c("timbre", uid, f"generation.{k}", a["generation"].get(k), b["generation"].get(k)))
        for k in ("type", "object_id", "follow"):
            if a["source"].get(k) != b["source"].get(k):
                ch.append(_c("binding", uid, f"source.{k}", a["source"].get(k), b["source"].get(k)))
        if sorted(a["participants"]) != sorted(b["participants"]):
            ch.append(_c("binding", uid, "participants", a["participants"], b["participants"]))
        for k in TRIGGER:
            if a["trigger"].get(k) != b["trigger"].get(k):
                ch.append(_c("trigger", uid, f"trigger.{k}", a["trigger"].get(k), b["trigger"].get(k)))
        for k in ("min_distance", "max_distance"):
            if a["audibility"].get(k) != b["audibility"].get(k):
                ch.append(_c("range", uid, f"audibility.{k}", a["audibility"].get(k), b["audibility"].get(k)))

    oa, na = old["assets"], new["assets"]
    for aid in sorted(set(oa) - set(na)):
        ch.append(_c("structure", oa[aid]["unit_id"], f"asset:{aid}", "present", "removed"))
    for aid in sorted(set(na) - set(oa)):
        ch.append(_c("structure", na[aid]["unit_id"], f"asset:{aid}", "absent", "added"))
    for aid in sorted(set(oa) & set(na)):
        a, b, uid = oa[aid], na[aid], na[aid]["unit_id"]
        if a["provenance"].get("original_sha256") != b["provenance"].get("original_sha256"):
            ch.append(_c("timbre", uid, f"{aid}.original_audio",
                         a["provenance"].get("original_sha256"), b["provenance"].get("original_sha256")))
        elif a["sha256"] != b["sha256"]:
            ch.append(_c("derived", uid, f"{aid}.processed_audio", a["sha256"], b["sha256"]))
        for k in DERIVED:
            if a.get(k) != b.get(k):
                ch.append(_c("derived", uid, f"{aid}.{k}", a.get(k), b.get(k)))
        x, y = old["anchors"].get(a["anchor_id"], {}), new["anchors"].get(b["anchor_id"], {})
        for k in ("object_id", "path", "follow"):
            if x.get(k) != y.get(k):
                ch.append(_c("binding", uid, f"anchor.{k}", x.get(k), y.get(k)))

    per: dict[str, set] = {}
    for c in ch:
        per.setdefault(c["unit"], set()).add(c["category"])
    units = {}
    for u, cats in sorted(per.items()):
        primary = sorted(cats - {"derived"}, key=CATS.index)
        units[u] = {"categories": primary or ["derived"], "edited": bool(primary),
                    "fields": [c["field"] for c in ch if c["unit"] == u]}
    leaks = [u for u, v in units.items() if not v["edited"]]
    return {"old": str(old["pkg"]), "new": str(new["pkg"]), "changes": ch, "units": units,
            "edited_units": [u for u, v in units.items() if v["edited"]],
            "unedited_but_changed": leaks, "local": not leaks,
            "unchanged_units": sorted((set(ou) & set(nu)) - set(per)),
            "summary": {k: sum(1 for c in ch if c["category"] == k) for k in CATS}}


def markdown(r: dict) -> str:
    s = ["# AudioWorld 修改差异", "", f"- 旧版：`{r['old']}`", f"- 新版：`{r['new']}`", "",
         "| 单元 | 修改类型 | 变化字段 |", "|---|---|---|"]
    for u, v in r["units"].items():
        s.append(f"| {u} | {'、'.join(LABEL[c] for c in v['categories'])} | {', '.join(v['fields'][:8])} |")
    s += ["", f"修改局部性：**{'局部，未编辑单元无任何变化' if r['local'] else '不局部：' + ', '.join(r['unedited_but_changed'])}**",
          f"未变化单元：{len(r['unchanged_units'])} 个", ""]
    s += [f"- {LABEL[k]}：{v} 处" for k, v in r["summary"].items()]
    return "\n".join(s) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Diff two AudioWorld builds by edit category.")
    ap.add_argument("old", type=Path)
    ap.add_argument("new", type=Path)
    ap.add_argument("--json", type=Path)
    ap.add_argument("--md", type=Path)
    a = ap.parse_args(argv)
    r = diff(load(a.old), load(a.new))
    for u, v in r["units"].items():
        print(f"{u:36} {'/'.join(v['categories']):22} {', '.join(v['fields'][:4])}")
    print(f"local={r['local']} unchanged={len(r['unchanged_units'])} "
          + " ".join(f"{k}={v}" for k, v in r["summary"].items()))
    if a.json:
        a.json.write_text(json.dumps(r, indent=2, ensure_ascii=False), encoding="utf-8")
    if a.md:
        a.md.write_text(markdown(r), encoding="utf-8")
    return 0 if r["local"] else 1


if __name__ == "__main__":
    sys.exit(main())
