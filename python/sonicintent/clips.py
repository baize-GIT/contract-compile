"""Paper Sec. 3.2.1, scene-event capture module (video part).

Unity's PreviewRecorder saves low-resolution frames of the preview camera together with
the Object-IDs visible in each frame. This module cuts short clips around observed event
times and motion intervals, keeps only clips in which the target is actually visible, and
adds them to V_s as observations of kind "clip". All times are on the preview log clock.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import tempfile
from pathlib import Path

from .io import load_json, save_json

CLIP_KINDS = ("collision", "trigger", "animation_phase")


def _windows(times: list[float], clip_len: float, pre: float) -> list[float]:
    starts: list[float] = []
    for t in sorted(times):
        if starts and t < starts[-1] + clip_len - pre:
            continue
        starts.append(max(0.0, t - pre))
    return starts


def _encode(frames: list[Path], fps: float, out: Path, ffmpeg: str) -> bool:
    with tempfile.TemporaryDirectory() as tmp:
        for i, f in enumerate(frames):
            shutil.copyfile(f, Path(tmp) / f"{i:06d}.png")
        cmd = [ffmpeg, "-y", "-loglevel", "error", "-framerate", f"{fps}", "-i", str(Path(tmp) / "%06d.png"),
               "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-pix_fmt", "yuv420p", "-c:v", "libx264", str(out)]
        return subprocess.run(cmd).returncode == 0


def make_clips(capture_dir: str | Path, clip_len: float = 4.0, pre: float = 1.0,
               min_visible: float = 0.3, max_per_object: int = 2) -> dict:
    capture_dir = Path(capture_dir)
    bundle = load_json(capture_dir / "bundle.json")
    frames = bundle.get("frames") or {}
    items = frames.get("items") or []
    ffmpeg = shutil.which("ffmpeg")
    if not items or not ffmpeg:
        print(f"[clips] skipped (frames={len(items)}, ffmpeg={'yes' if ffmpeg else 'no'})")
        return bundle

    fps = float(frames.get("fps", 10))
    frame_dir = capture_dir / frames.get("dir", "frames")
    out_dir = capture_dir / "clips"
    out_dir.mkdir(exist_ok=True)
    observations = [o for o in bundle.get("observations", []) if o.get("kind") != "clip"]

    times_per_obj: dict[str, list[float]] = {}
    for e in bundle.get("log", {}).get("events", []):
        if e.get("kind") in CLIP_KINDS:
            times_per_obj.setdefault(e["a"], []).append(float(e["t"]))
    for s in bundle.get("log", {}).get("samples", []):
        times_per_obj.setdefault(s["id"], [])
        if not times_per_obj[s["id"]]:
            times_per_obj[s["id"]].append(float(s["t"]))  # first recorded motion

    n = 0
    for oid, times in times_per_obj.items():
        for t0 in _windows(times, clip_len, pre)[:max_per_object]:
            sel = [it for it in items if t0 <= it["t"] < t0 + clip_len]
            if len(sel) < fps:
                continue
            visible_frac = sum(oid in it.get("visible", []) for it in sel) / len(sel)
            if visible_frac < min_visible:
                continue
            obs_id = f"clip_{n:04d}"
            out = out_dir / f"{obs_id}.mp4"
            if not _encode([frame_dir / it["file"] for it in sel], fps, out, ffmpeg):
                continue
            visible = sorted({v for it in sel for v in it.get("visible", [])})
            observations.append({
                "id": obs_id, "kind": "clip", "file": f"clips/{out.name}", "targets": [oid],
                "visible": visible, "t0": sel[0]["t"], "t1": sel[-1]["t"] + 1.0 / fps,
                "camera": sel[0].get("camera", {}), "target_visible_fraction": round(visible_frac, 3),
            })
            n += 1

    bundle["observations"] = observations
    save_json(bundle, capture_dir / "bundle.json")
    print(f"[clips] wrote {n} clips to {out_dir}")
    return bundle


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("capture_dir")
    ap.add_argument("--clip-len", type=float, default=4.0)
    a = ap.parse_args()
    make_clips(a.capture_dir, clip_len=a.clip_len)
