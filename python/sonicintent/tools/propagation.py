"""Edit-propagation experiment: apply three kinds of edit to one unit and record how far each spreads.

    python -m sonicintent.tools.propagation <capture_dir> [--unit UNIT_ID] [--out <dir>]
                                            [--radius 9.5] [--rebind OBJECT_ID] [--timbre-wav other.wav]

Works on copies under <out> (default <capture_dir>_propagation); the input capture is never modified.

Edits, each applied to a fresh copy of the baseline and compiled with the same compiler:
  E-radius   change audibility.max_distance of one unit          (paper Sec. 7.1: execution repair)
  E-rebind   move one unit's source to another object             (paper Sec. 7.1: "incorrect source location
                                                                   calls for revising its binding")
  E-timbre   replace one unit's generated waveform                (paper Sec. 7.1: "unsuitable timbre calls for
                                                                   replacing or regenerating an asset")

For every edit the record says which files changed, which units changed, which change categories
appeared (from editdiff), whether audio of any other unit changed, how many WAVs had to be
re-processed and whether all six cross checks still pass. "Spread" = the set of units whose
compiled output differs from the baseline; a local edit has spread == {edited unit}.

Note: the compiler v1 re-processes every asset on each build. Audio of untouched units must still
come out bit-identical (deterministic chain), which this experiment checks via hashes.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import shutil
import sys
import time
from pathlib import Path

from ..compiler.compile import compile_world
from ..plan import build_graph
from . import crosscheck, editdiff


def _read(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def _write(o: dict, p: Path) -> None:
    p.write_text(json.dumps(o, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _tree_hashes(pkg: Path) -> dict[str, str]:
    skip = {"compile_report.json", "index.html"}   # contain timestamps / absolute paths
    return {f.relative_to(pkg).as_posix(): hashlib.sha256(f.read_bytes()).hexdigest()
            for f in sorted(pkg.rglob("*")) if f.is_file() and f.name not in skip}


def _prepare(src: Path, dst: Path) -> Path:
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True)
    for n in ("bundle.json", "audio_program.json", "scene_graph.json"):
        shutil.copyfile(src / n, dst / n)
    gen_src = src / "generated" if (src / "generated").is_dir() else src / "audioworld" / "original"
    shutil.copytree(gen_src, dst / "generated")
    return dst


def _build(d: Path) -> tuple[float, dict]:
    t = time.perf_counter()
    compile_world(d, log=lambda *_: None)
    return round(time.perf_counter() - t, 2), _tree_hashes(d / "audioworld")


def _pick_rebind_target(bundle: dict, program: dict, unit: dict) -> str:
    used = {u["source"].get("object_id") for u in program["units"]}
    src = next(o for o in bundle["objects"] if o["id"] == unit["source"]["object_id"])
    cands = [o for o in bundle["objects"] if o["id"] not in used and o["id"] != src["id"]
             and o.get("components") and any(c.endswith("Renderer") for c in o["components"])]
    if not cands:
        raise SystemExit("no free object to rebind to; pass --rebind")
    sx, sy, sz = (src["position"][k] for k in "xyz")
    return min(cands, key=lambda o: (o["position"]["x"] - sx) ** 2 + (o["position"]["y"] - sy) ** 2
               + (o["position"]["z"] - sz) ** 2)["id"]


def run(capture: Path, unit_id: str | None, out: Path, radius: float | None, rebind: str | None,
        timbre_wav: Path | None) -> dict:
    capture = Path(capture)
    base = _prepare(capture, out / "baseline")
    bundle, program = _read(base / "bundle.json"), _read(base / "audio_program.json")
    loops = [u for u in program["units"] if u["role"] != "bed"]
    unit = next((u for u in program["units"] if u["id"] == unit_id), None) if unit_id else loops[0]
    if unit is None or unit["role"] == "bed":
        raise SystemExit(f"unit {unit_id!r} not found or is a bed; pick a local unit")
    uid = unit["id"]
    t0, h0 = _build(base)
    base_check = crosscheck.run(base)
    old = editdiff.load(base)

    def edit(name: str, mutate) -> dict:
        d = _prepare(capture, out / name)
        prog = _read(d / "audio_program.json")
        u = next(x for x in prog["units"] if x["id"] == uid)
        detail = mutate(d, prog, u)
        _write(prog, d / "audio_program.json")
        _write(build_graph(_read(d / "bundle.json"), prog["units"]), d / "scene_graph.json")
        t, h = _build(d)
        dif = editdiff.diff(old, editdiff.load(d))
        changed_files = sorted(k for k in set(h0) | set(h) if h0.get(k) != h.get(k))
        audio_changed = sorted(k for k in changed_files if k.startswith("audio/"))
        spread = sorted({c["unit"] for c in dif["changes"]})
        other_audio = [k for k in audio_changed if not k.split("/")[-1].startswith(uid + "__v")]
        chk = crosscheck.run(d)
        return {"edit": name, "detail": detail, "compile_s": t,
                "categories": dif["units"].get(uid, {}).get("categories", []),
                "changed_fields": dif["units"].get(uid, {}).get("fields", []),
                "spread_units": spread, "local": spread == [uid] and not other_audio,
                "changed_files": changed_files, "changed_audio_files": audio_changed,
                "other_units_audio_changed": other_audio,
                "assets_reprocessed": len([k for k in h if k.startswith("audio/")]),
                "assets_with_new_audio": len(audio_changed),
                "crosscheck_passed": chk["passed"],
                "crosscheck_failures": {r["id"]: r["problems"][:3] for r in chk["checks"] if not r["passed"]}}

    def m_radius(d, prog, u):
        old_r = u["audibility"]["max_distance"]
        u["audibility"]["max_distance"] = radius if radius is not None else round(old_r / 2, 1)
        return {"field": "audibility.max_distance", "from": old_r, "to": u["audibility"]["max_distance"]}

    def m_rebind(d, prog, u):
        target = rebind or _pick_rebind_target(bundle, prog, u)
        old_s = u["source"]["object_id"]
        u["source"]["object_id"] = target
        u["participants"] = [target if p == old_s else p for p in u["participants"]]
        names = {o["id"]: o["path"] for o in bundle["objects"]}
        return {"field": "source.object_id", "from": names.get(old_s, old_s), "to": names.get(target, target)}

    def m_timbre(d, prog, u):
        wavs = sorted((d / "generated").glob(f"{uid}__v*.wav"))
        if timbre_wav:
            src = Path(timbre_wav)
        else:
            src = next(f for f in sorted((d / "generated").glob("*.wav")) if not f.name.startswith(uid))
        shutil.copyfile(src, wavs[0])
        return {"field": "generated audio", "from": wavs[0].name, "to": f"content of {src.name}"}

    results = [edit("E-radius", m_radius), edit("E-rebind", m_rebind), edit("E-timbre", m_timbre)]
    rec = {"experiment": "edit propagation", "at": dt.datetime.now().isoformat(timespec="seconds"),
           "capture": str(capture), "unit": uid, "unit_role": unit["role"], "units_total": len(program["units"]),
           "baseline": {"compile_s": t0, "files": len(h0), "crosscheck_passed": base_check["passed"]},
           "results": results}
    _write(rec, out / "propagation_record.json")
    (out / "propagation_record.md").write_text(markdown(rec), encoding="utf-8")
    return rec


LAB = {"E-radius": "改传播半径", "E-rebind": "改绑定对象", "E-timbre": "改音色（替换波形）"}


def markdown(r: dict) -> str:
    s = ["# 三类修改的传播范围实验", "",
         f"- 时间：{r['at']}", f"- 采集目录：`{r['capture']}`",
         f"- 被修改单元：`{r['unit']}`（{r['unit_role']}），共 {r['units_total']} 个单元",
         f"- 基线：编译 {r['baseline']['compile_s']} s，六项检查{'通过' if r['baseline']['crosscheck_passed'] else '未通过'}", "",
         "| 修改 | 具体改动 | 影响类别 | 受影响单元 | 局部 | 变化音频 | 其他单元音频变化 | 六项检查 | 编译 s |",
         "|---|---|---|---|---|---|---|---|---|"]
    for x in r["results"]:
        d = x["detail"]
        s.append(f"| {LAB[x['edit']]} | {d['field']}: {d['from']} → {d['to']} | {', '.join(x['categories'])} | "
                 f"{len(x['spread_units'])} | {'是' if x['local'] else '否'} | {x['assets_with_new_audio']} | "
                 f"{len(x['other_units_audio_changed'])} | {'通过' if x['crosscheck_passed'] else '未通过'} | {x['compile_s']} |")
    s += ["", "## 变化文件", ""]
    for x in r["results"]:
        s.append(f"**{LAB[x['edit']]}**：" + ("、".join(f"`{f}`" for f in x["changed_files"]) or "无"))
        s.append("")
    s += ["## 读法", "",
          "- 受影响单元为 1 且其他单元音频变化为 0，表示修改只作用于目标单元。",
          "- 改传播半径和改绑定只应改动清单与关系图，不应改变任何音频文件。",
          "- 改音色只应改变该单元自己的音频与哈希，绑定与规则保持不变。",
          "- 编译器 v1 每次都会重新处理所有资产，未修改单元靠确定性处理得到逐字节相同的结果；增量编译是后续优化。",
          "- 本实验只说明数据与资产层面的传播范围，不代表 Unity 运行时听感或可听范围已被测量。"]
    return "\n".join(s) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Record how far radius / binding / timbre edits propagate.")
    ap.add_argument("capture_dir", type=Path)
    ap.add_argument("--unit")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--radius", type=float)
    ap.add_argument("--rebind", help="object id for the binding edit (default: nearest free renderer)")
    ap.add_argument("--timbre-wav", type=Path, help="wav for the timbre edit (default: another unit's wav)")
    a = ap.parse_args(argv)
    out = a.out or a.capture_dir.parent / (a.capture_dir.name + "_propagation")
    r = run(a.capture_dir, a.unit, out, a.radius, a.rebind, a.timbre_wav)
    for x in r["results"]:
        print(f"{x['edit']:9} categories={','.join(x['categories']):10} spread={len(x['spread_units'])} "
              f"local={x['local']} new_audio={x['assets_with_new_audio']} other_audio={len(x['other_units_audio_changed'])} "
              f"checks={'PASS' if x['crosscheck_passed'] else 'FAIL'}")
    print(f"record -> {out / 'propagation_record.md'}")
    return 0 if all(x["local"] and x["crosscheck_passed"] for x in r["results"]) else 1


if __name__ == "__main__":
    sys.exit(main())
