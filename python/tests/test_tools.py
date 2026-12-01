"""Tests for task-B tools: six cross checks, editability diff, propagation experiment (stdlib unittest).

    python -m unittest discover -s tests -v          (run from repro/python)
"""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python"))

from sonicintent.compiler.compile import compile_world  # noqa: E402
from sonicintent.plan import build_graph  # noqa: E402
from sonicintent.tools import crosscheck, editdiff, propagation  # noqa: E402

FX = ROOT / "contracts" / "fixtures" / "valid"
LOOP, ONE = "u01_fridge_hum", "u02_mug_knock"


def make_capture(dst: Path) -> Path:
    dst.mkdir(parents=True, exist_ok=True)
    for f in ("bundle.json", "audio_program.json", "scene_graph.json"):
        shutil.copyfile(FX / f, dst / f)
    (dst / "generated").mkdir(exist_ok=True)
    for f in (FX / "audioworld" / "audio").iterdir():
        shutil.copyfile(f, dst / "generated" / f.name)
    compile_world(dst, log=lambda *_: None)
    return dst


def rd(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def wr(o, p):
    Path(p).write_text(json.dumps(o, indent=2), encoding="utf-8")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="si_tools_"))
        self.cap = make_capture(self.tmp / "cap")
        self.pkg = self.cap / "audioworld"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


class CrossCheck(Base):
    def problems(self):
        return {r["id"]: r["problems"] for r in crosscheck.run(self.cap)["checks"]}

    def test_clean_package_passes_all_six(self):
        res = crosscheck.run(self.cap)
        self.assertTrue(res["passed"], [r for r in res["checks"] if not r["passed"]])
        self.assertEqual(len(res["checks"]), 6)

    def test_x3_anchor_moved_to_other_object(self):
        m = rd(self.pkg / "manifest.json")
        bundle = rd(self.cap / "bundle.json")
        table = next(o for o in bundle["objects"] if o["name"] == "Table")
        anc = next(a for a in m["anchors"] if a["id"] == f"anc_{LOOP}")
        anc["object_id"], anc["path"] = table["id"], table["path"]
        wr(m, self.pkg / "manifest.json")
        self.assertTrue(self.problems()["X3"])

    def test_x4_rule_range_differs_from_unit(self):
        m = rd(self.pkg / "manifest.json")
        next(r for r in m["rules"] if r["id"] == f"rule_{LOOP}")["audibility"]["max_distance"] = 99.0
        wr(m, self.pkg / "manifest.json")
        self.assertTrue(self.problems()["X4"])

    def test_x5_loop_bounds_shorter_than_file(self):
        m = rd(self.pkg / "manifest.json")
        a = next(a for a in m["assets"] if a["unit_id"] == LOOP)
        a["loop"]["loop_end_sample"] -= 100
        wr(m, self.pkg / "manifest.json")
        self.assertTrue(self.problems()["X5"])

    def test_x6_original_deleted(self):
        m = rd(self.pkg / "manifest.json")
        a = next(a for a in m["assets"] if a["unit_id"] == ONE)
        (self.pkg / a["provenance"]["original"]).unlink()
        self.assertTrue(self.problems()["X6"])

    def test_x2_unit_without_asset(self):
        p = rd(self.pkg / "audio_program.json")
        extra = json.loads(json.dumps(next(u for u in p["units"] if u["id"] == LOOP)))
        extra["id"] = "u09_extra_loop"
        p["units"].append(extra)
        wr(p, self.pkg / "audio_program.json")
        self.assertTrue(any("u09_extra_loop" in x for x in self.problems()["X2"]))


class EditDiff(Base):
    def variant(self, name, mutate_program=None, mutate_audio=None) -> Path:
        d = self.tmp / name
        shutil.copytree(self.cap, d)
        if mutate_program:
            p = rd(d / "audio_program.json")
            mutate_program(p)
            wr(p, d / "audio_program.json")
            wr(build_graph(rd(d / "bundle.json"), p["units"]), d / "scene_graph.json")
        if mutate_audio:
            mutate_audio(d / "generated")
        compile_world(d, log=lambda *_: None)
        return d

    def unit(self, p, uid):
        return next(u for u in p["units"] if u["id"] == uid)

    def test_identical_builds_have_no_changes(self):
        d = self.variant("same")
        r = editdiff.diff(editdiff.load(self.cap), editdiff.load(d))
        self.assertEqual(r["changes"], [])
        self.assertTrue(r["local"])

    def test_prompt_edit_is_timbre_only(self):
        d = self.variant("prompt", lambda p: self.unit(p, LOOP)["generation"].__setitem__("prompt", "old fridge rattling"))
        r = editdiff.diff(editdiff.load(self.cap), editdiff.load(d))
        self.assertEqual(r["units"][LOOP]["categories"], ["timbre"])
        self.assertEqual(r["edited_units"], [LOOP])

    def test_waveform_replacement_is_timbre_and_local(self):
        def swap(g):
            shutil.copyfile(g / "u00_room_tone__v0.wav", g / f"{LOOP}__v0.wav")
        d = self.variant("wave", mutate_audio=swap)
        r = editdiff.diff(editdiff.load(self.cap), editdiff.load(d))
        self.assertEqual(r["units"][LOOP]["categories"], ["timbre"])
        self.assertTrue(r["local"])
        self.assertIn("u00_room_tone", r["unchanged_units"])

    def test_rebind_is_binding_only(self):
        bundle = rd(self.cap / "bundle.json")
        table = next(o for o in bundle["objects"] if o["name"] == "Table")["id"]

        def rebind(p):
            u = self.unit(p, LOOP)
            u["source"]["object_id"] = table
            u["participants"] = [table]
        d = self.variant("rebind", rebind)
        r = editdiff.diff(editdiff.load(self.cap), editdiff.load(d))
        self.assertEqual(r["units"][LOOP]["categories"], ["binding"])
        self.assertNotIn("timbre", [c["category"] for c in r["changes"]])
        self.assertTrue(r["local"])

    def test_radius_and_trigger_categories(self):
        d = self.variant("rt", lambda p: (self.unit(p, LOOP)["audibility"].__setitem__("max_distance", 5.0),
                                          self.unit(p, ONE)["trigger"].__setitem__("cooldown_s", 0.3)))
        r = editdiff.diff(editdiff.load(self.cap), editdiff.load(d))
        self.assertEqual(r["units"][LOOP]["categories"], ["range"])
        self.assertEqual(r["units"][ONE]["categories"], ["trigger"])

    def test_unedited_unit_with_new_audio_is_not_local(self):
        # processing changes for an unedited unit (here: a different processed file) must be flagged
        d = self.variant("leak")
        m = rd(d / "audioworld" / "manifest.json")
        next(a for a in m["assets"] if a["unit_id"] == LOOP)["sha256"] = "0" * 16
        wr(m, d / "audioworld" / "manifest.json")
        r = editdiff.diff(editdiff.load(self.cap), editdiff.load(d))
        self.assertFalse(r["local"])
        self.assertEqual(r["unedited_but_changed"], [LOOP])

    def test_removed_unit_is_structure(self):
        d = self.variant("rm", lambda p: p.__setitem__("units", [u for u in p["units"] if u["id"] != ONE]))
        r = editdiff.diff(editdiff.load(self.cap), editdiff.load(d))
        self.assertEqual(r["units"][ONE]["categories"], ["structure"])


class Propagation(Base):
    def test_three_edits_are_local_and_correctly_classified(self):
        rec = propagation.run(self.cap, LOOP, self.tmp / "prop", None, None, None)
        by = {x["edit"]: x for x in rec["results"]}
        self.assertEqual(by["E-radius"]["categories"], ["range"])
        self.assertEqual(by["E-rebind"]["categories"], ["binding"])
        self.assertEqual(by["E-timbre"]["categories"], ["timbre"])
        for x in rec["results"]:
            self.assertTrue(x["local"], x["edit"])
            self.assertTrue(x["crosscheck_passed"], x["crosscheck_failures"])
            self.assertEqual(x["other_units_audio_changed"], [])
        self.assertEqual(by["E-radius"]["assets_with_new_audio"], 0)
        self.assertEqual(by["E-rebind"]["assets_with_new_audio"], 0)
        self.assertEqual(by["E-timbre"]["assets_with_new_audio"], 1)
        self.assertTrue((self.tmp / "prop" / "propagation_record.md").exists())

    def test_input_capture_is_not_modified(self):
        before = (self.cap / "audio_program.json").read_bytes()
        propagation.run(self.cap, LOOP, self.tmp / "prop2", 3.0, None, None)
        self.assertEqual((self.cap / "audio_program.json").read_bytes(), before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
