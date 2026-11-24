"""AudioWorld compiler v1 (paper Sec. 3.2.4): Pi_compile({y_k}, P_s, G_s) -> W_s.

    python -m sonicintent.compiler.compile <capture_dir> [--out <pkg_dir>] [--zip] [--strict]

Inputs (contract 1.0.0):
    <capture_dir>/bundle.json, audio_program.json, scene_graph.json
    <capture_dir>/generated/<unit_id>__v<k>.wav      generator output, one file per variant
    (falls back to <capture_dir>/audioworld/original/ when generated/ is absent)

Outputs:
    <pkg_dir>/manifest.json         asset table + anchors + templates + rules (manifest contract)
    <pkg_dir>/audio/<asset>.wav     processed PCM16 audio
    <pkg_dir>/original/<asset>.wav  untouched generator output (for revision)
    <pkg_dir>/audio_program.json, scene_graph.json   the inputs the package was built from
    <pkg_dir>/compile_report.json   config, per-asset measurements, warnings, check result
    <pkg_dir>/index.html            audition page
    <pkg_dir>.zip (with --zip)

The package is written to a temporary directory and only moved into place after the contract
checker reports zero errors, so a failed compile never leaves a half-written package behind.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import html
import json
import re
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

from ..contracts import CONTRACT_VERSION
from ..contracts.check import check_documents
from . import process as P
from .config import DEFAULT, CompilerConfig

VARIANT = re.compile(r"^(?P<unit>[A-Za-z0-9_\-.]+)__v(?P<k>\d+)\.(wav|flac)$")


def _read(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def _write(obj: dict, p: Path) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()[:16]


def find_variants(src_dirs: list[Path]) -> dict[str, list[tuple[int, Path]]]:
    out: dict[str, list[tuple[int, Path]]] = {}
    for d in src_dirs:
        if not d.is_dir():
            continue
        for f in sorted(d.iterdir()):
            m = VARIANT.match(f.name)
            if m:
                out.setdefault(m["unit"], [])
                if all(k != int(m["k"]) for k, _ in out[m["unit"]]):
                    out[m["unit"]].append((int(m["k"]), f))
        if out:
            break      # first directory that has any audio wins; no mixing of sources
    return {u: sorted(v) for u, v in out.items()}


def build_tables(program: dict, bundle: dict) -> tuple[list, list, list]:
    """Anchors, templates and rules derived from the Audio Program (shared across variants)."""
    objs = {o["id"]: o for o in bundle["objects"]}
    anchors, templates, rules = [], [], []
    for u in program["units"]:
        src, aid = u["source"], f"anc_{u['id']}"
        if src["type"] == "virtual":
            anchors.append({"id": aid, "type": "virtual"})
        else:
            o = objs[src["object_id"]]
            anchors.append({"id": aid, "type": "object", "object_id": o["id"], "path": o["path"],
                            "dynamic": bool(o.get("dynamic")), "follow": bool(src.get("follow", o.get("dynamic", False)))})
        templates.append({"id": f"tpl_{u['id']}", "unit_id": u["id"], "role": u["role"],
                          "variant_selection": "intensity_then_stable_seed",
                          "spatial": u["role"] != "bed", "loop": u["role"] != "one_shot"})
        rules.append({"id": f"rule_{u['id']}", "template_id": f"tpl_{u['id']}", "anchor_id": aid,
                      **u["trigger"], "audibility": u["audibility"]})
    return anchors, templates, rules


def compile_world(capture: Path, out: Path | None = None, cfg: CompilerConfig = DEFAULT,
                  make_zip: bool = False, strict: bool = False, log=print) -> dict:
    capture = Path(capture)
    bundle = _read(capture / "bundle.json")
    program = _read(capture / "audio_program.json")
    graph = _read(capture / "scene_graph.json")
    out = Path(out) if out else capture / "audioworld"

    # 1) inputs must satisfy the contract before anything is processed
    pre = check_documents(bundle=bundle, program=program, graph=graph)
    if pre.errors:
        raise SystemExit("input documents violate the contract:\n  " + "\n  ".join(pre.lines()))

    variants = find_variants([capture / "generated", capture / "audioworld" / "original"])
    missing = [u["id"] for u in program["units"] if u["id"] not in variants]
    if missing:
        raise SystemExit(f"no generated audio for units: {missing}")

    anchors, templates, rules = build_tables(program, bundle)
    stage = Path(tempfile.mkdtemp(prefix="aw_", dir=out.parent))
    (stage / "audio").mkdir()
    (stage / "original").mkdir()
    assets, report_assets, warnings = [], [], []
    try:
        for u in program["units"]:
            role = u["role"]
            for k, src in variants[u["id"]]:
                aid = f"{u['id']}__v{k}"
                y, sr = P.load(src)
                p = P.process(y, sr, role, cfg)
                dst = stage / "audio" / f"{aid}.wav"
                P.write(p, dst)
                orig = stage / "original" / f"{aid}{src.suffix}"
                shutil.copyfile(src, orig)
                tgt = cfg.roles[role].lufs
                entry = {
                    "asset_id": aid, "unit_id": u["id"], "file": f"audio/{aid}.wav", "role": role,
                    "participants": u["participants"], "anchor_id": f"anc_{u['id']}",
                    "template_id": f"tpl_{u['id']}", "rule_id": f"rule_{u['id']}",
                    "audibility": u["audibility"], "duration_s": round(p.duration_s, 4),
                    "sample_rate": p.sr, "channels": int(p.y.shape[1]),
                    "loudness_lufs": round(p.lufs, 2), "loudness_dbfs_rms": round(p.rms_dbfs, 2),
                    "variant": k, "intensity": u["generation"]["intensity"], "sha256": _sha(dst),
                    "provenance": {"original": f"original/{orig.name}", "original_sha256": _sha(orig), "steps": p.steps},
                }
                if role == "one_shot":
                    entry["onset_offset_s"] = p.onset_offset_s
                    if p.onset_offset_s > cfg.late_onset_warn_s:
                        warnings.append(f"{aid}: first onset at {p.onset_offset_s}s (> {cfg.late_onset_warn_s}s); "
                                        "needs that much advance notice to align")
                else:
                    entry["loop"] = {k2: p.loop[k2] for k2 in ("loop_start_sample", "loop_end_sample", "crossfade_s")}
                    if p.loop["seam_jump"] > 0.05:
                        warnings.append(f"{aid}: loop seam jump {p.loop['seam_jump']}")
                if abs(p.lufs - tgt) > 1.0:
                    warnings.append(f"{aid}: {p.lufs:.1f} LUFS vs target {tgt} (limited by the {cfg.peak_ceiling_dbtp} dBTP ceiling)"
                                    if any(s["op"] == "peak_ceiling" for s in p.steps)
                                    else f"{aid}: {p.lufs:.1f} LUFS vs target {tgt}")
                assets.append(entry)
                report_assets.append({"asset_id": aid, "source": str(src), "duration_s": entry["duration_s"],
                                      "lufs": entry["loudness_lufs"], "true_peak_dbtp": round(p.true_peak_dbtp, 2),
                                      "onset_offset_s": p.onset_offset_s,
                                      "seam_jump": p.loop["seam_jump"] if p.loop else None,
                                      "seam_correlation": p.loop["seam_correlation"] if p.loop else None})
                log(f"[compile] {aid:40} {role:8} {p.duration_s:6.2f}s {p.lufs:6.1f} LUFS"
                    + (f"  onset {p.onset_offset_s:.3f}s" if role == "one_shot" else f"  seam {p.loop['seam_jump']:.4f}"))

        manifest = {"schema": "sonicintent.audioworld/1", "scene": bundle["scene"], "planner": program.get("planner"),
                    "generator": _generator_name(capture), "assets": assets, "anchors": anchors,
                    "templates": templates, "rules": rules, "zones": [], "checks": {"errors": [], "warnings": warnings}}

        # 2) the package must satisfy the contract, including file / hash / metadata checks
        post = check_documents(bundle=bundle, program=program, graph=graph, manifest=manifest, pkg_dir=stage)
        manifest["checks"]["warnings"] = warnings + [str(i) for d, c, i in post.issues if i.severity == "warning"]
        if post.errors or (strict and manifest["checks"]["warnings"]):
            raise SystemExit("compiled package fails the contract:\n  " + "\n  ".join(post.lines() or manifest["checks"]["warnings"]))

        _write(manifest, stage / "manifest.json")
        _write(program, stage / "audio_program.json")
        _write(graph, stage / "scene_graph.json")
        _write({"compiler": "sonicintent.compiler v1", "contract": CONTRACT_VERSION,
                "compiled_at": dt.datetime.now().isoformat(timespec="seconds"), "capture_dir": str(capture),
                "config": cfg.to_dict(), "assets": report_assets, "warnings": manifest["checks"]["warnings"],
                "check": {"errors": 0, "warnings": len(manifest["checks"]["warnings"])}}, stage / "compile_report.json")
        _audition(stage, manifest)

        if out.exists():
            shutil.rmtree(out)
        stage.rename(out)
    finally:
        if stage.exists():
            shutil.rmtree(stage, ignore_errors=True)

    zip_path = None
    if make_zip:
        zip_path = out.parent / f"AudioWorld_{bundle['scene']['name']}.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
            for f in sorted(out.rglob("*")):
                if f.is_file():
                    z.write(f, f.relative_to(out).as_posix())
    roles = {r: sum(a["role"] == r for a in assets) for r in ("bed", "loop", "one_shot")}
    log(f"[compile] {len(assets)} assets {roles}, {len(manifest['checks']['warnings'])} warnings, 0 errors -> {out}"
        + (f"\n[compile] zip -> {zip_path}" if zip_path else ""))
    return {"out": out, "zip": zip_path, "assets": len(assets), "warnings": manifest["checks"]["warnings"]}


def _generator_name(capture: Path) -> str:
    gl = capture / "generated" / "generation_log.json"
    if gl.exists():
        try:
            return _read(gl).get("generator", "unknown")
        except json.JSONDecodeError:
            pass
    return "MMAudio large_44k_v2 (original)"


def _audition(pkg: Path, m: dict) -> None:
    rows = []
    for a in m["assets"]:
        extra = f"onset {a['onset_offset_s']}s" if a["role"] == "one_shot" else f"loop {a['loop']['loop_end_sample']} smp"
        loop_attr = " loop" if a["role"] != "one_shot" else ""
        rows.append(f"<tr><td>{html.escape(a['asset_id'])}</td><td>{a['role']}</td><td>{a['duration_s']}</td>"
                    f"<td>{a['loudness_lufs']}</td><td>{extra}</td>"
                    f"<td><audio controls preload=none{loop_attr} src='{a['file']}'></audio></td></tr>")
    warn = "".join(f"<li>{html.escape(w)}</li>" for w in m["checks"]["warnings"])
    (pkg / "index.html").write_text(
        "<!doctype html><meta charset=utf-8><title>AudioWorld audition</title>"
        "<style>body{font-family:sans-serif}td,th{padding:4px 8px;border-bottom:1px solid #ccc}</style>"
        f"<h3>{html.escape(m['scene']['name'])} — {len(m['assets'])} assets</h3>"
        "<table><tr><th>asset</th><th>role</th><th>s</th><th>LUFS</th><th></th><th>play (loops repeat)</th></tr>"
        + "".join(rows) + "</table>" + (f"<h4>warnings</h4><ul>{warn}</ul>" if warn else ""), encoding="utf-8")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Compile generated audio + Audio Program into an AudioWorld package.")
    ap.add_argument("capture_dir", type=Path)
    ap.add_argument("--out", type=Path, help="package dir (default: <capture_dir>/audioworld)")
    ap.add_argument("--zip", action="store_true")
    ap.add_argument("--strict", action="store_true", help="treat warnings as errors")
    a = ap.parse_args(argv)
    try:
        compile_world(a.capture_dir, a.out, make_zip=a.zip, strict=a.strict)
    except SystemExit as e:
        if e.code and not isinstance(e.code, int):
            print(e.code, file=sys.stderr)
            return 1
        raise
    return 0


if __name__ == "__main__":
    sys.exit(main())
