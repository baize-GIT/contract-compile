"""Paper Sec. 3.2.4, Audio Asset Compilation: Pi_compile({y_k}, P_s, G_s) -> W_s.

Processing per asset (all timing metadata refers to the processed file):
  * trim boundary silence (one-shots keep a short pre-roll before the first onset)
  * loudness normalization to a role-specific target (RMS-based, see LOUDNESS_DBFS)
  * loops: choose a loop point, apply an equal-power seam crossfade so the file loops cleanly
  * one-shots: estimate onset_offset_s = first audible onset from the processed clip start
Original waveforms and processing parameters are kept in the package for revision.

Pre-export checks: identifier consistency, audio integrity, role requirements (one-shots need a
supported event hook that was observed in the preview).
"""
from __future__ import annotations

import argparse
import hashlib
import shutil
import zipfile
from pathlib import Path

import numpy as np

from .io import load_json, save_json

LOUDNESS_DBFS = {"bed": -30.0, "loop": -24.0, "one_shot": -18.0}  # RMS over active part
SILENCE_DBFS = -50.0
PREROLL_S = 0.01
SEAM_S = 0.25
SUPPORTED_HOOKS = {"collision", "trigger", "animation_phase"}


def _db(x: float) -> float:
    return 20.0 * np.log10(max(x, 1e-9))


def _frame_rms(mono: np.ndarray, sr: int, win_s: float = 0.01) -> tuple[np.ndarray, int]:
    hop = max(1, int(sr * win_s))
    n = len(mono) // hop
    if n == 0:
        return np.array([np.sqrt(np.mean(mono ** 2))]), hop
    fr = mono[: n * hop].reshape(n, hop)
    return np.sqrt(np.mean(fr ** 2, axis=1)), hop


def trim_silence(y: np.ndarray, sr: int, preroll_s: float) -> tuple[np.ndarray, int, int]:
    mono = y.mean(axis=1)
    rms, hop = _frame_rms(mono, sr)
    peak = rms.max()
    thr = peak * 10 ** (SILENCE_DBFS / 20) if peak > 0 else 0
    idx = np.where(rms > thr)[0]
    if len(idx) == 0:
        return y, 0, len(y)
    start = max(0, idx[0] * hop - int(preroll_s * sr))
    end = min(len(y), (idx[-1] + 1) * hop + int(0.05 * sr))
    return y[start:end], start, end


def onset_offset(y: np.ndarray, sr: int) -> float:
    """First audible onset: first 5 ms frame whose energy rises 12 dB above the running floor
    and reaches within 30 dB of the clip peak."""
    mono = y.mean(axis=1)
    rms, hop = _frame_rms(mono, sr, 0.005)
    db = 20 * np.log10(np.maximum(rms, 1e-9))
    peak = db.max()
    floor = db[0]
    for i, d in enumerate(db):
        if d > floor + 12.0 and d > peak - 30.0:
            return round(i * hop / sr, 4)
        floor = min(floor, d) if i < 3 else 0.9 * floor + 0.1 * min(d, floor + 6)
    return 0.0


def normalize(y: np.ndarray, target_dbfs: float) -> tuple[np.ndarray, float]:
    mono = y.mean(axis=1)
    rms, _ = _frame_rms(mono, 1000)
    active = rms[rms > rms.max() * 10 ** (SILENCE_DBFS / 20)] if rms.max() > 0 else rms
    cur = _db(float(np.sqrt(np.mean(active ** 2)))) if len(active) else -120
    gain_db = target_dbfs - cur
    out = y * 10 ** (gain_db / 20)
    pk = np.abs(out).max()
    if pk > 0.98:  # keep a peak ceiling
        out *= 0.98 / pk
        gain_db += _db(0.98 / pk)
    return out, round(gain_db, 2)


def make_loop(y: np.ndarray, sr: int, seam_s: float = SEAM_S) -> tuple[np.ndarray, dict]:
    """Fold the last `seam_s` seconds onto the start with an equal-power crossfade. The output
    plays from sample 0 to the end and wraps without a click."""
    n = int(seam_s * sr)
    if len(y) < 4 * n:
        n = len(y) // 4
    head, body, tail = y[:n], y[n:-n], y[-n:]
    t = np.linspace(0, np.pi / 2, n)[:, None]
    seam = tail * np.cos(t) + head * np.sin(t)
    out = np.concatenate([seam, body], axis=0)
    return out, {"loop_start_sample": 0, "loop_end_sample": int(len(out)), "crossfade_s": round(n / sr, 3)}


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def compile_world(capture_dir: str | Path, out_zip: str | Path | None = None) -> Path:
    import soundfile as sf

    capture_dir = Path(capture_dir)
    bundle = load_json(capture_dir / "bundle.json")
    program = load_json(capture_dir / "audio_program.json")
    graph = load_json(capture_dir / "scene_graph.json")
    gen_dir = capture_dir / "generated"
    pkg = capture_dir / "audioworld"
    if pkg.exists():
        shutil.rmtree(pkg)
    (pkg / "audio").mkdir(parents=True)
    (pkg / "original").mkdir()

    objects = {o["id"]: o for o in bundle["objects"]}
    observed = {(e["kind"], e["a"]) for e in bundle.get("log", {}).get("events", [])}
    errors, warnings, assets, anchors, templates, rules = [], [], [], {}, {}, []

    for u in program["units"]:
        role = u["role"]
        src = u["source"]
        anchor_id = f"anc_{u['id']}"
        if src["type"] == "object":
            o = objects.get(src["object_id"])
            if o is None:
                errors.append(f"{u['id']}: source object {src['object_id']} not in bundle")
                continue
            anchors[anchor_id] = {"id": anchor_id, "type": "object", "object_id": o["id"], "path": o["path"],
                                  "dynamic": bool(o.get("dynamic")), "follow": bool(src.get("follow", o.get("dynamic")))}
        else:
            anchors[anchor_id] = {"id": anchor_id, "type": "virtual"}

        tmpl_id = f"tpl_{u['id']}"
        templates[tmpl_id] = {"id": tmpl_id, "unit_id": u["id"], "role": role,
                              "variant_selection": "intensity_then_stable_seed",
                              "spatial": role != "bed", "loop": role != "one_shot"}
        trig = u["trigger"]
        if role == "one_shot":
            if trig.get("type") != "event" or trig.get("event") not in SUPPORTED_HOOKS:
                errors.append(f"{u['id']}: one-shot needs a supported event hook")
            elif (trig["event"], trig["object_id"]) not in observed:
                errors.append(f"{u['id']}: event hook {trig['event']} on {trig['object_id']} was not observed")
        rules.append({"id": f"rule_{u['id']}", "template_id": tmpl_id, "anchor_id": anchor_id, **trig,
                      "audibility": u["audibility"]})

        variants = sorted(gen_dir.glob(f"{u['id']}__v*.wav"))
        if not variants:
            errors.append(f"{u['id']}: no generated audio")
            continue
        for vi, wav in enumerate(variants):
            y, sr = sf.read(wav, always_2d=True)
            if not np.isfinite(y).all() or len(y) < sr * 0.1:
                errors.append(f"{wav.name}: invalid audio")
                continue
            shutil.copyfile(wav, pkg / "original" / wav.name)
            steps = []
            if role == "loop" or role == "bed":
                y, s0, s1 = trim_silence(y, sr, 0.0)
                steps.append({"op": "trim", "start": s0, "end": s1})
                y, loopmeta = make_loop(y, sr)
                steps.append({"op": "loop_crossfade", **loopmeta})
            else:
                y, s0, s1 = trim_silence(y, sr, PREROLL_S)
                nf = min(len(y) // 4, int(0.03 * sr))   # 30 ms fade-out so a cut tail does not click
                if nf > 0:
                    y = y.copy()
                    y[-nf:] *= np.linspace(1.0, 0.0, nf)[:, None]
                steps.append({"op": "trim", "start": s0, "end": s1, "preroll_s": PREROLL_S, "fade_out_s": round(nf / sr, 3)})
                loopmeta = None
            y, gain = normalize(y, LOUDNESS_DBFS[role])
            steps.append({"op": "normalize", "target_dbfs_rms": LOUDNESS_DBFS[role], "gain_db": gain})
            # Unity's AudioSource feeds a spatializer per source; local sources are stored mono.
            if role != "bed" and y.shape[1] > 1:
                y = y.mean(axis=1, keepdims=True)
                steps.append({"op": "downmix_mono"})
            asset_id = f"{u['id']}__v{vi}"
            out = pkg / "audio" / f"{asset_id}.wav"
            sf.write(out, y, sr, subtype="PCM_16")
            entry = {
                "asset_id": asset_id, "unit_id": u["id"], "file": f"audio/{out.name}", "role": role,
                "participants": u["participants"], "anchor_id": anchor_id, "template_id": tmpl_id,
                "rule_id": f"rule_{u['id']}", "audibility": u["audibility"],
                "duration_s": round(len(y) / sr, 4), "sample_rate": sr, "channels": int(y.shape[1]),
                "loudness_dbfs_rms": LOUDNESS_DBFS[role], "variant": vi,
                "intensity": u["generation"]["intensity"], "sha256": _sha(out),
                "provenance": {"original": f"original/{wav.name}", "steps": steps},
            }
            if role == "one_shot":
                entry["onset_offset_s"] = onset_offset(y, sr)
                if entry["onset_offset_s"] > 0.25:
                    warnings.append(f"{asset_id}: late onset {entry['onset_offset_s']} s")
            else:
                entry["loop"] = loopmeta
            assets.append(entry)

    ids = [a["asset_id"] for a in assets]
    if len(ids) != len(set(ids)):
        errors.append("duplicate asset ids")
    manifest = {
        "schema": "sonicintent.audioworld/1", "scene": bundle["scene"], "planner": program.get("planner"),
        "generator": "MMAudio large_44k_v2 (original)", "assets": assets, "anchors": list(anchors.values()),
        "templates": list(templates.values()), "rules": rules, "zones": [],
        "checks": {"errors": errors, "warnings": warnings},
    }
    save_json(manifest, pkg / "manifest.json")
    save_json(program, pkg / "audio_program.json")
    save_json(graph, pkg / "scene_graph.json")
    _write_audition(pkg, manifest)
    if errors:
        print("[compile] ERRORS:\n  " + "\n  ".join(errors))
        raise SystemExit(1)
    out_zip = Path(out_zip) if out_zip else capture_dir / f"AudioWorld_{bundle['scene']['name']}.zip"
    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED) as z:
        for p in pkg.rglob("*"):
            if p.is_file():
                z.write(p, p.relative_to(pkg).as_posix())
    print(f"[compile] {len(assets)} assets, {len(warnings)} warnings -> {out_zip}")
    return out_zip


def _write_audition(pkg: Path, m: dict) -> None:
    rows = "\n".join(
        f"<tr><td>{a['asset_id']}</td><td>{a['role']}</td><td>{a['duration_s']}</td>"
        f"<td>{a.get('onset_offset_s', '')}</td><td><audio controls preload=none src='{a['file']}'></audio></td></tr>"
        for a in m["assets"])
    (pkg / "index.html").write_text(
        "<meta charset=utf-8><title>AudioWorld audition</title><table border=1 cellpadding=4>"
        "<tr><th>asset</th><th>role</th><th>duration s</th><th>onset s</th><th>play</th></tr>"
        f"{rows}</table>", encoding="utf-8")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("capture_dir")
    ap.add_argument("--out")
    a = ap.parse_args()
    compile_world(a.capture_dir, a.out)
