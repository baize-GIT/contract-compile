"""End-to-end test of the review sheet on a copy of a capture dir (stdlib only).

    python contracts/tests/test_review.py [capture_dir]     # default: contracts/fixtures/valid
"""
import csv
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python"))
from sonicintent.contracts import review  # noqa: E402


def fill(sheet: Path, decide):
    with open(sheet, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    head = [h.replace(" [editable]", "") for h in rows[0]]
    out = [rows[0]]
    for r in rows[1:]:
        d = dict(zip(head, r))
        decide(d)
        out.append([d[h] for h in head])
    with open(sheet, "w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows(out)


def main(src: Path) -> int:
    tmp = Path(tempfile.mkdtemp(prefix="si_review_"))
    d = tmp / "cap"
    shutil.copytree(src, d)
    sheet = review.export(d, d / "review.csv")
    units = json.loads((d / "audio_program.json").read_text(encoding="utf-8"))["units"]
    loop = next(u for u in units if u["role"] == "loop")
    others = [u for u in units if u["id"] != loop["id"]]
    reject_id = others[-1]["id"]
    ok = True

    # 1) pending rows block apply
    rc = review.apply(d, sheet, "tester")
    ok &= rc == 1
    print(f"{'PASS' if rc == 1 else 'FAIL'} pending rows are refused")

    # 2) a non-numeric edit is refused and nothing is written
    def bad(r):
        r["decision"] = "edit" if r["unit_id"] == loop["id"] else "accept"
        if r["unit_id"] == loop["id"]:
            r["max_distance_m"] = "far"
    fill(sheet, bad)
    before = (d / "audio_program.json").read_text(encoding="utf-8")
    rc = review.apply(d, sheet, "tester")
    same = (d / "audio_program.json").read_text(encoding="utf-8") == before
    ok &= rc == 1 and same
    print(f"{'PASS' if rc == 1 and same else 'FAIL'} non-numeric edit refused, program untouched")

    # 3) an edit that breaks the contract (intensity 1.5) is refused
    def over(r):
        r["decision"] = "edit" if r["unit_id"] == loop["id"] else "accept"
        if r["unit_id"] == loop["id"]:
            r["max_distance_m"] = str(loop["audibility"]["max_distance"])
            r["intensity"] = "1.5"
    fill(sheet, over)
    rc = review.apply(d, sheet, "tester")
    same = (d / "audio_program.json").read_text(encoding="utf-8") == before
    ok &= rc == 1 and same
    print(f"{'PASS' if rc == 1 and same else 'FAIL'} contract-breaking edit refused by checker")

    # 4) accept / edit / reject
    def good(r):
        if r["unit_id"] == loop["id"]:
            r["decision"], r["max_distance_m"], r["intensity"], r["note"] = "edit", "9.5", str(loop["generation"]["intensity"]), "too loud in the hall"
        elif r["unit_id"] == reject_id:
            r["decision"], r["note"] = "reject", "not a sound source"
        else:
            r["decision"] = "accept"
    fill(sheet, good)
    rc = review.apply(d, sheet, "tester")
    prog = json.loads((d / "audio_program.json").read_text(encoding="utf-8"))
    ids = [u["id"] for u in prog["units"]]
    edited = next(u for u in prog["units"] if u["id"] == loop["id"])
    checks = [
        ("apply succeeds", rc == 0),
        ("rejected unit removed", reject_id not in ids),
        ("unit count", len(ids) == len(units) - 1),
        ("edit applied", edited["audibility"]["max_distance"] == 9.5),
        ("edited unit marked manual", edited["provenance"] == "manual"),
        ("review log recorded", prog["review"][-1]["reviewer"] == "tester"
         and any(x["decision"] == "reject" and x["note"] == "not a sound source" for x in prog["review"][-1]["decisions"])),
        ("backup written", (d / "audio_program.json.bak").exists()),
        ("graph regenerated without rejected unit", f"source:{reject_id}" not in
         {n["id"] for n in json.loads((d / "scene_graph.json").read_text(encoding="utf-8"))["nodes"]}),
    ]
    for name, c in checks:
        print(f"{'PASS' if c else 'FAIL'} {name}")
        ok &= c
    shutil.rmtree(tmp, ignore_errors=True)
    print("ALL PASS" if ok else "FAILURES")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "contracts" / "fixtures" / "valid"))
