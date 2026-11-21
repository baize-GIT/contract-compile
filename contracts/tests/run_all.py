"""Runs every contract self-test (stdlib only). Exit 0 when all pass.

    python contracts/tests/run_all.py [--kitchen D:\\sonicintent\\runs\\kitchen]
"""
import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PY = sys.executable


def step(name, args, cwd=ROOT):
    r = subprocess.run([PY, *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                       env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"})
    tail = (r.stdout.strip().splitlines() or [""])[-1]
    print(f"{'PASS' if r.returncode == 0 else 'FAIL'}  {name:34} {tail}")
    if r.returncode:
        print(r.stdout[-2000:], r.stderr[-2000:])
    return r.returncode == 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kitchen", type=Path)
    a = ap.parse_args()
    py = str(ROOT / "python")
    ok = True
    ok &= step("schemas up to date", ["-m", "sonicintent.contracts.export", "--check"], cwd=py)
    ok &= step("rebuild valid fixtures", [str(ROOT / "contracts/fixtures/build_fixtures.py")])
    ok &= step("valid fixtures: 0 errors", ["-m", "sonicintent.contracts.check", "-q",
                                            str(ROOT / "contracts/fixtures/valid")], cwd=py)
    ok &= step("fault injection E1-E6", [str(ROOT / "contracts/fixtures/inject.py")])
    ok &= step("review sheet", [str(ROOT / "contracts/tests/test_review.py")])
    if a.kitchen:
        ok &= step("kitchen run: 0 errors", ["-m", "sonicintent.contracts.check", "-q", str(a.kitchen)], cwd=py)
    print("ALL PASS" if ok else "FAILURES")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
