"""Build the city tester ZIP without downloading anything or including model weights.

    python tester/build_package.py [--out D:/sonicintent/deliveries] [--steam PATH]
"""
import argparse
import hashlib
import json
import subprocess
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_STEAM = Path("D:/sonicintent/unity_packages/steamaudio_unity_4.8.1/steamaudio_unity/unity/SteamAudio.unitypackage")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=ROOT.parent / "deliveries")
    ap.add_argument("--steam", type=Path, default=DEFAULT_STEAM)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    archive = args.out / f"SonicIntent_CityTester_{stamp}.zip"
    files = []
    for folder in ("python", "unity", "contracts", "tester"):
        for p in (ROOT / folder).rglob("*"):
            if not p.is_file():
                continue
            rel = p.relative_to(ROOT)
            if any(x in ("__pycache__", "invalid", ".git") or x.endswith(".egg-info") for x in rel.parts):
                continue
            if p.suffix in (".pyc", ".log") or p.name == "VERSION.txt":
                continue
            if rel.as_posix() in ("tester/测试说明.md", "tester/反馈表.md"):
                continue  # TEST_CITY.md / feedback.md are the maintained tester-facing copies
            files.append((p, rel.as_posix()))
    if args.steam.is_file():
        files.append((args.steam, "third_party/SteamAudio.unitypackage"))
        notice = args.steam.parents[1] / "THIRDPARTY.md"
        if notice.is_file():
            files.append((notice, "third_party/SteamAudio-THIRDPARTY.md"))
    files.append((ROOT / "tester" / "NOTICE.md", "third_party/NOTICE.md"))
    files.append((ROOT / "tester" / "FILE_GUIDE.md", "README.md"))
    try:
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    except (OSError, subprocess.CalledProcessError):
        revision = "unknown"
    sums = {rel: hashlib.sha256(p.read_bytes()).hexdigest() for p, rel in files}
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for p, rel in sorted(files, key=lambda pair: pair[1]):
            z.write(p, "SonicIntent_CityTester/" + rel)
        z.writestr("SonicIntent_CityTester/START_HERE.md",
                   "# City tester\n\nRead README.md for the file guide, then tester/TEST_CITY.md for instructions.\n"
                   "No model weights or city project are included.\n")
        z.writestr("SonicIntent_CityTester/tester/VERSION.txt", f"{revision}\nBuilt {stamp} from working tree\n")
        z.writestr("SonicIntent_CityTester/CONTENTS.sha256.json", json.dumps(sums, indent=2))
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
        for rel, digest in sums.items():
            assert hashlib.sha256(z.read("SonicIntent_CityTester/" + rel)).hexdigest() == digest
    archive.with_suffix(".zip.sha256").write_text(
        hashlib.sha256(archive.read_bytes()).hexdigest() + "  " + archive.name + "\n", encoding="ascii")
    print(f"{archive}\n{archive.stat().st_size / 1024**2:.1f} MB; {len(files)} files; integrity verified")


if __name__ == "__main__":
    main()
