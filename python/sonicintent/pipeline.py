"""One-command Stage I: capture dir -> AudioWorld zip.

    python -m sonicintent.pipeline <capture_dir> [--planner rule|vlm|auto] [--no-video]

Steps (paper Fig. 2, Stage I): clips (V_s) -> plan (P_s, G_s) -> generate (y_k) -> compile (W_s).
Generation is skipped for units that already have audio, so editing one unit in
audio_program.json and re-running regenerates only that unit after deleting its wav.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path

from . import clips, generate, plan
from .compiler.compile import compile_world


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("capture_dir")
    ap.add_argument("--planner", choices=["auto", "rule", "vlm"], default="auto")
    ap.add_argument("--no-video", action="store_true", help="text-only MMAudio (cheapest)")
    ap.add_argument("--skip-plan", action="store_true", help="keep an edited audio_program.json")
    ap.add_argument("--mmaudio-root", default=os.environ.get("MMAUDIO_ROOT", r"D:\sonicintent\MMAudio"))
    a = ap.parse_args()
    d = Path(a.capture_dir)
    if not a.no_video:
        clips.make_clips(d)
    if not a.skip_plan:
        plan.run(d, a.planner)
    generate.run(d, a.mmaudio_root, use_video=not a.no_video)
    compile_world(d, make_zip=True)


if __name__ == "__main__":
    main()
