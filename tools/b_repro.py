"""One-click reproduction of task B on a new machine (no GPU, no Unity, no model download).

    python tools/b_repro.py                          # verify everything, write reports under out/b_repro/
    python tools/b_repro.py --kitchen <capture_dir>  # also re-run on a real capture (e.g. D:\\sonicintent\\runs\\kitchen)
    python tools/b_repro.py --pack                   # additionally build out/SonicIntent_B_<date>.zip

Needs Python >= 3.10 with numpy, scipy, soundfile, librosa, soxr, pyloudnorm
(`pip install -e python`). Contracts and checks use only the standard library.

What it runs, in order (stops at the first failure):
  1  environment report                         python + package versions
  2  schemas match definitions.py               contracts.export --check
  3  contract self-tests                        fixtures, 24 injected errors, review sheet
  4  unit tests                                 compiler + B tools (python/tests)
  5  compile the fixture                        compiler v1 -> audioworld/
  6  six cross checks on the fixture            tools.crosscheck
  7  three-edit propagation on the fixture      tools.propagation
  8  (optional) steps 5-7 on --kitchen, plus deliver
Writes out/b_repro/REPORT.md with every result and the environment.
"""
from __future__ import annotations

import argparse
import datetime as dt
import importlib.metadata as md
import json
import platform
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / "python"
OUT = ROOT / "out" / "b_repro"
sys.path.insert(0, str(PY))

PKGS = ["numpy", "scipy", "soundfile", "librosa", "soxr", "pyloudnorm"]
PACK = ["contracts", "python", "tools", "docs", "README.md", ".gitattributes", ".gitignore"]
PACK_SKIP = ("__pycache__", ".egg-info", "fixtures/invalid", ".pyc")


def sh(name: str, args: list[str], cwd: Path, log: list) -> bool:
    r = subprocess.run([sys.executable, *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"})
    out = (r.stdout + r.stderr).strip()
    tail = out.splitlines()[-1] if out else ""
    ok = r.returncode == 0
    log.append({"step": name, "ok": ok, "summary": tail, "output": out[-4000:]})
    print(f"{'PASS' if ok else 'FAIL'}  {name:42} {tail[:90]}")
    return ok


def env_report() -> dict:
    v = {}
    for p in PKGS:
        try:
            v[p] = md.version(p)
        except md.PackageNotFoundError:
            v[p] = None
    return {"python": sys.version.split()[0], "platform": platform.platform(), "packages": v}


def fixture_capture(dst: Path) -> Path:
    fx = ROOT / "contracts" / "fixtures" / "valid"
    if dst.exists():
        shutil.rmtree(dst)
    (dst / "generated").mkdir(parents=True)
    for f in ("bundle.json", "audio_program.json", "scene_graph.json"):
        shutil.copyfile(fx / f, dst / f)
    for f in (fx / "audioworld" / "audio").iterdir():
        shutil.copyfile(f, dst / "generated" / f.name)
    return dst


def pack(dst_dir: Path) -> Path:
    z = dst_dir / f"SonicIntent_B_{dt.date.today():%Y%m%d}.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        for item in PACK:
            p = ROOT / item
            files = [p] if p.is_file() else sorted(x for x in p.rglob("*") if x.is_file()) if p.exists() else []
            for f in files:
                rel = f.relative_to(ROOT).as_posix()
                if any(s in rel for s in PACK_SKIP):
                    continue
                zf.write(f, "SonicIntent_B/" + rel)
    return z


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="One-click reproduction of task B.")
    ap.add_argument("--kitchen", type=Path, help="real capture dir to re-run steps 5-7 on")
    ap.add_argument("--pack", action="store_true")
    a = ap.parse_args(argv)
    OUT.mkdir(parents=True, exist_ok=True)
    env = env_report()
    print(f"python {env['python']} on {env['platform']}")
    missing = [p for p, v in env["packages"].items() if v is None]
    if missing:
        print(f"FAIL  missing packages: {missing}. Run: pip install -e python")
        return 2
    log: list = []
    fx = fixture_capture(OUT / "fixture_capture")
    steps = [
        ("schemas match definitions.py", ["-m", "sonicintent.contracts.export", "--check"], PY),
        ("contract self-tests (24 injected errors)", [str(ROOT / "contracts/tests/run_all.py")], ROOT),
        ("unit tests: compiler + B tools", ["-m", "unittest", "discover", "-s", "tests"], PY),
        ("compile fixture", ["-m", "sonicintent.compiler.compile", str(fx), "--zip"], PY),
        ("six cross checks (fixture)", ["-m", "sonicintent.tools.crosscheck", str(fx),
                                        "--md", str(OUT / "crosscheck_fixture.md")], PY),
        ("three-edit propagation (fixture)", ["-m", "sonicintent.tools.propagation", str(fx),
                                              "--out", str(OUT / "propagation_fixture")], PY),
    ]
    if a.kitchen:
        k = Path(a.kitchen).resolve()
        steps += [
            ("compile kitchen", ["-m", "sonicintent.compiler.compile", str(k), "--zip"], PY),
            ("six cross checks (kitchen)", ["-m", "sonicintent.tools.crosscheck", str(k),
                                            "--md", str(OUT / "crosscheck_kitchen.md")], PY),
            ("three-edit propagation (kitchen)", ["-m", "sonicintent.tools.propagation", str(k),
                                                  "--out", str(OUT / "propagation_kitchen")], PY),
            ("deliver kitchen", ["-m", "sonicintent.tools.deliver", str(k), "--out", str(OUT / "deliveries")], PY),
        ]
    ok = all(sh(n, args, cwd, log) for n, args, cwd in steps)
    zip_path = pack(OUT) if (ok and a.pack) else None
    rep = ["# B 任务一键复现报告", "", f"- 时间：{dt.datetime.now():%Y-%m-%d %H:%M:%S}",
           f"- Python：{env['python']}（{env['platform']}）",
           "- 包版本：" + ", ".join(f"{k} {v}" for k, v in env["packages"].items()), "",
           "| 步骤 | 结果 | 摘要 |", "|---|---|---|"]
    rep += [f"| {x['step']} | {'通过' if x['ok'] else '失败'} | {x['summary'].replace('|', '/')[:120]} |" for x in log]
    rep += ["", f"结论：**{'全部通过' if ok else '有失败步骤，见 report.json'}**"]
    if zip_path:
        rep += ["", f"打包：`{zip_path}`"]
    (OUT / "REPORT.md").write_text("\n".join(rep) + "\n", encoding="utf-8")
    (OUT / "report.json").write_text(json.dumps({"env": env, "steps": log, "ok": ok}, indent=2, ensure_ascii=False),
                                     encoding="utf-8")
    print(("ALL PASS" if ok else "FAILED") + f"  report -> {OUT / 'REPORT.md'}" + (f"\npack -> {zip_path}" if zip_path else ""))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
