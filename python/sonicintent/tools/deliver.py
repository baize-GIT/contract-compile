"""Compile a capture and hand the result to the runtime as one verified delivery.

    python -m sonicintent.tools.deliver <capture_dir> [--out <deliveries_dir>] [--strict]

Steps:
  1. compile <capture_dir> (compiler v1, atomic) -> <capture_dir>/audioworld
  2. run the six cross checks; stop on any failure
  3. write AudioWorld_<scene>.zip into <out>/<scene>_<timestamp>/ together with
       crosscheck.md / crosscheck.json   B's acceptance record
       DELIVERY.json                     contract version, compiler config, git revision,
                                         per-file sha256 of the zip contents, counts by role
       RUNTIME_NOTES.md                  what A's importer needs to know about this package
  4. re-open the zip and verify every file against the recorded hashes

The ZIP layout is exactly what Unity's AudioWorldImporter expects: manifest.json at the root,
audio files under audio/. Nothing outside the package directory is included.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import subprocess
import sys
import zipfile
from pathlib import Path

from ..compiler.compile import compile_world
from ..compiler.config import DEFAULT
from ..contracts import CONTRACT_VERSION
from . import crosscheck

REPO = Path(__file__).resolve().parents[3]


def _git_rev() -> str:
    try:
        rev = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True, stderr=subprocess.DEVNULL).strip()
        dirty = subprocess.check_output(["git", "status", "--porcelain"], cwd=REPO, text=True, stderr=subprocess.DEVNULL).strip()
        return rev + ("+dirty" if dirty else "")
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def runtime_notes(m: dict) -> str:
    roles = {r: sum(a["role"] == r for a in m["assets"]) for r in ("bed", "loop", "one_shot")}
    objs = sorted({a["path"] for a in m["anchors"] if a["type"] == "object"})
    events = sorted({(r["event"], r["object_id"]) for r in m["rules"] if r["type"] == "event"})
    s = ["# 运行时接收说明", "",
         f"场景：{m['scene']['name']}（`{m['scene']['path']}`）", "",
         f"- 资产：{len(m['assets'])} 个，bed {roles['bed']} / loop {roles['loop']} / one_shot {roles['one_shot']}",
         f"- 音频：PCM16 WAV，采样率 {sorted({a['sample_rate'] for a in m['assets']})} Hz；局部声源为单声道",
         "- 导入：Unity 中 `Tools > SonicIntent > Import and deploy`，或批处理 `SonicIntent.EditorTools.BatchDeploy.Run`",
         "- 绑定按层级路径解析（anchor.path），场景层级改名或移动后需要重新采集或修改 program 再编译",
         "- loop / bed 的 loop_end_sample 等于文件样本数，可直接整段循环播放",
         "- one_shot 的 onset_offset_s 是处理后文件内首次发声的位置；调度时应提前这么多开始播放", "",
         f"## 需要在场景中存在的对象（{len(objs)}）", ""]
    s += [f"- `{p}`" for p in objs] or ["- 无（只有背景声）"]
    s += ["", f"## 一次性声音需要的事件（{len(events)}）", ""]
    s += [f"- `{k}` on `{o}`" for k, o in events] or ["- 无。本包没有一次性声音，动作同步不由本包验证。"]
    if m["checks"]["warnings"]:
        s += ["", "## 编译警告", ""] + [f"- {w}" for w in m["checks"]["warnings"]]
    return "\n".join(s) + "\n"


def deliver(capture: Path, out: Path, strict: bool = False, log=print) -> dict:
    capture = Path(capture)
    res = compile_world(capture, strict=strict, log=log)
    pkg = res["out"]
    chk = crosscheck.run(capture, pkg)
    if not chk["passed"]:
        bad = [f"{r['id']}: {r['problems'][0]}" for r in chk["checks"] if not r["passed"]]
        raise SystemExit("cross checks failed, nothing delivered:\n  " + "\n  ".join(bad))
    m = json.loads((pkg / "manifest.json").read_text(encoding="utf-8"))
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    name = m["scene"]["name"]
    dst = Path(out) / f"{name}_{stamp}"
    dst.mkdir(parents=True)
    zip_path = dst / f"AudioWorld_{name}.zip"
    files = sorted(f for f in pkg.rglob("*") if f.is_file())
    sums = {}
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            rel = f.relative_to(pkg).as_posix()
            z.write(f, rel)
            sums[rel] = hashlib.sha256(f.read_bytes()).hexdigest()
    with zipfile.ZipFile(zip_path) as z:
        if z.testzip() is not None:
            raise SystemExit("zip integrity check failed")
        for rel, h in sums.items():
            if hashlib.sha256(z.read(rel)).hexdigest() != h:
                raise SystemExit(f"zip content mismatch: {rel}")
    roles = {r: sum(a["role"] == r for a in m["assets"]) for r in ("bed", "loop", "one_shot")}
    info = {"delivered_at": dt.datetime.now().isoformat(timespec="seconds"), "scene": m["scene"],
            "contract": CONTRACT_VERSION, "compiler": "sonicintent.compiler v1", "git": _git_rev(),
            "config": DEFAULT.to_dict(), "capture_dir": str(capture), "assets": len(m["assets"]), "roles": roles,
            "warnings": m["checks"]["warnings"], "crosscheck": "6/6 passed",
            "zip": zip_path.name, "zip_sha256": hashlib.sha256(zip_path.read_bytes()).hexdigest(), "files": sums}
    (dst / "DELIVERY.json").write_text(json.dumps(info, indent=2, ensure_ascii=False), encoding="utf-8")
    (dst / "crosscheck.json").write_text(json.dumps(chk, indent=2, ensure_ascii=False), encoding="utf-8")
    (dst / "crosscheck.md").write_text(crosscheck.markdown(chk), encoding="utf-8")
    (dst / "RUNTIME_NOTES.md").write_text(runtime_notes(m), encoding="utf-8")
    log(f"[deliver] {len(m['assets'])} assets {roles}, 6/6 cross checks, zip verified -> {dst}")
    return {"dir": dst, "zip": zip_path, "info": info}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Compile, cross-check and package a capture for the runtime.")
    ap.add_argument("capture_dir", type=Path)
    ap.add_argument("--out", type=Path, default=Path("deliveries"))
    ap.add_argument("--strict", action="store_true", help="fail on compiler warnings")
    a = ap.parse_args(argv)
    try:
        deliver(a.capture_dir, a.out, a.strict)
    except SystemExit as e:
        if e.code and not isinstance(e.code, int):
            print(e.code, file=sys.stderr)
            return 1
        raise
    return 0


if __name__ == "__main__":
    sys.exit(main())
