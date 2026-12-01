"""Six cross checks over a compiled AudioWorld package, written as a self-check table.

    python -m sonicintent.tools.crosscheck <capture_dir> [--package <pkg>] [--json out.json] [--md out.md]

These are B's acceptance checks. X1 reuses the contract checker; X2-X6 add consistency rules that
answer "will A's runtime play exactly what C planned, from the files that are actually on disk?"

  X1 contract     all four documents pass schema + reference checks (E1-E6)
  X2 coverage     every unit has >=1 asset, every asset maps to one unit, roles and ids agree
  X3 binding      every asset's anchor is its unit's source object (id and hierarchy path)
  X4 trigger      every rule copies its unit's trigger and range; one-shots only on observed events
  X5 timing       sample rate, channels, duration, loop bounds and onset match the WAV on disk
  X6 provenance   original kept with matching hash, processed hash matches, steps recorded

Exit code 0 when all six pass. Compiler warnings are listed but do not fail a check.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import wave
from pathlib import Path

from ..contracts.check import check_documents

NAMES = {"X1": "契约校验", "X2": "单元覆盖", "X3": "对象绑定", "X4": "触发与范围",
         "X5": "时间元数据", "X6": "来源追溯"}


def _read(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def run(capture: Path, pkg: Path | None = None) -> dict:
    capture = Path(capture)
    pkg = Path(pkg) if pkg else capture / "audioworld"
    b = _read(capture / "bundle.json")
    p = _read(pkg / "audio_program.json")      # the program the package was built from
    g = _read(pkg / "scene_graph.json")
    m = _read(pkg / "manifest.json")
    out: dict[str, list[str]] = {k: [] for k in NAMES}

    rep = check_documents(bundle=b, program=p, graph=g, manifest=m, pkg_dir=pkg)
    out["X1"] = [f"{c} {d} {i.path}: {i.message}" for d, c, i in rep.errors]

    units = {u["id"]: u for u in p["units"]}
    objs = {o["id"]: o for o in b["objects"]}
    anchors = {a["id"]: a for a in m["anchors"]}
    rules = {r["id"]: r for r in m["rules"]}
    observed = {(e["kind"], e["a"]) for e in b["log"]["events"]}
    covered: dict[str, list[str]] = {}

    for a in m["assets"]:
        aid = a["asset_id"]
        u = units.get(a["unit_id"])
        covered.setdefault(a["unit_id"], []).append(aid)
        if u is None:
            out["X2"].append(f"{aid}: unit {a['unit_id']} not in program")
            continue
        if a["role"] != u["role"]:
            out["X2"].append(f"{aid}: role {a['role']} != unit role {u['role']}")
        if not aid.startswith(u["id"] + "__v"):
            out["X2"].append(f"{aid}: asset id does not derive from unit id")

        an = anchors.get(a["anchor_id"], {})
        if u["source"]["type"] == "virtual":
            if an.get("type") != "virtual":
                out["X3"].append(f"{aid}: virtual unit on a non-virtual anchor")
        else:
            sid = u["source"]["object_id"]
            if an.get("object_id") != sid:
                out["X3"].append(f"{aid}: anchor object {an.get('object_id')} != unit source {sid}")
            elif an.get("path") != objs.get(sid, {}).get("path"):
                out["X3"].append(f"{aid}: anchor path {an.get('path')} != bundle path {objs.get(sid, {}).get('path')}")

        r = rules.get(a["rule_id"], {})
        for k, v in u["trigger"].items():
            if r.get(k) != v:
                out["X4"].append(f"{aid}: rule.{k}={r.get(k)!r} but unit trigger.{k}={v!r}")
        if r.get("audibility") != u["audibility"]:
            out["X4"].append(f"{aid}: rule audibility {r.get('audibility')} != unit {u['audibility']}")
        if u["role"] == "one_shot" and (u["trigger"].get("event"), u["trigger"].get("object_id")) not in observed:
            out["X4"].append(f"{aid}: one-shot trigger never observed in the preview log")

        f = pkg / a["file"]
        try:
            with wave.open(str(f), "rb") as w:
                sr, n, ch = w.getframerate(), w.getnframes(), w.getnchannels()
        except (OSError, wave.Error, EOFError) as e:
            out["X5"].append(f"{aid}: cannot read {a['file']}: {e}")
        else:
            if sr != a["sample_rate"] or ch != a["channels"]:
                out["X5"].append(f"{aid}: file {sr} Hz/{ch} ch != manifest {a['sample_rate']} Hz/{a['channels']} ch")
            if abs(n / sr - a["duration_s"]) > 0.001:
                out["X5"].append(f"{aid}: file {n / sr:.4f}s != manifest {a['duration_s']}s")
            if a["role"] == "one_shot":
                on = a.get("onset_offset_s")
                if on is None or not 0 <= on < n / sr:
                    out["X5"].append(f"{aid}: onset {on} outside clip [0, {n / sr:.3f})")
            else:
                lp = a.get("loop") or {}
                if lp.get("loop_start_sample") != 0 or lp.get("loop_end_sample") != n:
                    out["X5"].append(f"{aid}: loop [{lp.get('loop_start_sample')},{lp.get('loop_end_sample')}) "
                                     f"!= file [0,{n})")
            if not _sha(f).startswith(a["sha256"]):
                out["X6"].append(f"{aid}: processed audio hash mismatch")

        pv = a.get("provenance", {})
        o = pkg / pv.get("original", "")
        if not pv.get("original") or not o.is_file():
            out["X6"].append(f"{aid}: original audio missing")
        elif pv.get("original_sha256") and not _sha(o).startswith(pv["original_sha256"]):
            out["X6"].append(f"{aid}: original audio hash mismatch")
        steps = pv.get("steps") or []
        if not steps or steps[0].get("op") != "input":
            out["X6"].append(f"{aid}: processing steps not recorded")

    for uid in sorted(set(units) - set(covered)):
        out["X2"].append(f"{uid}: no compiled asset")

    rows = [{"id": k, "name": NAMES[k], "passed": not v, "problems": v} for k, v in out.items()]
    return {"capture": str(capture), "package": str(pkg), "units": len(units), "assets": len(m["assets"]),
            "passed": all(r["passed"] for r in rows), "checks": rows,
            "warnings": m.get("checks", {}).get("warnings", [])}


def markdown(res: dict) -> str:
    s = ["# AudioWorld 六项交叉检查", "", f"包：`{res['package']}`", "",
         f"单元 {res['units']} 个，资产 {res['assets']} 个，结论：**{'全部通过' if res['passed'] else '未通过'}**", "",
         "| 编号 | 检查 | 结果 | 问题（最多 5 条） |", "|---|---|---|---|"]
    for r in res["checks"]:
        probs = "；".join(r["problems"][:5]).replace("|", "/") or "—"
        s.append(f"| {r['id']} | {r['name']} | {'通过' if r['passed'] else '未通过'} | {probs} |")
    s += ["", "编译警告（不影响通过，需要人工判断）：", ""]
    s += [f"- {w}" for w in res["warnings"]] or ["- 无"]
    return "\n".join(s) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Six cross checks over a compiled AudioWorld package.")
    ap.add_argument("capture_dir", type=Path)
    ap.add_argument("--package", type=Path, help="package dir (default: <capture_dir>/audioworld)")
    ap.add_argument("--json", type=Path)
    ap.add_argument("--md", type=Path)
    a = ap.parse_args(argv)
    res = run(a.capture_dir, a.package)
    for r in res["checks"]:
        print(f"{'PASS' if r['passed'] else 'FAIL'}  {r['id']} {r['name']}"
              + (f"  ({len(r['problems'])}) {r['problems'][0]}" if r["problems"] else ""))
    print(f"{'ALL 6 PASSED' if res['passed'] else 'FAILED'}: {res['units']} units, {res['assets']} assets, "
          f"{len(res['warnings'])} compiler warnings")
    if a.json:
        a.json.write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    if a.md:
        a.md.write_text(markdown(res), encoding="utf-8")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
