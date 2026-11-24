"""Compiler v1 tests on synthetic signals with known answers (stdlib unittest).

    python -m unittest discover -s tests -v          (run from repro/python)
"""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python"))

from sonicintent.compiler import process as P  # noqa: E402
from sonicintent.compiler.compile import compile_world  # noqa: E402
from sonicintent.compiler.config import DEFAULT  # noqa: E402
from sonicintent.contracts.check import check_documents  # noqa: E402

SR = 44100
rng = np.random.default_rng(0)


def tone(sec, f=220.0, amp=0.1):
    t = np.arange(int(sec * SR)) / SR
    return (amp * np.sin(2 * np.pi * f * t)).astype(np.float32)[:, None]


def click(at, sec=1.0, amp=0.5):
    y = np.zeros(int(sec * SR), np.float32)
    i = int(at * SR)
    n = int(0.08 * SR)
    t = np.arange(n) / SR
    y[i:i + n] = amp * np.exp(-t * 60) * np.sin(2 * np.pi * 2500 * t)
    return (y + 1e-4 * rng.standard_normal(len(y)).astype(np.float32))[:, None]


class Chain(unittest.TestCase):
    def test_resample_to_48k(self):
        p = P.process(tone(2.0), SR, "loop")
        self.assertEqual(p.sr, 48000)

    def test_loudness_targets_per_role(self):
        for role in ("bed", "loop"):
            p = P.process(tone(3.0, amp=0.05), SR, role)
            self.assertAlmostEqual(p.lufs, DEFAULT.roles[role].lufs, delta=0.3, msg=role)
        p = P.process(np.vstack([np.zeros((SR // 10, 1), np.float32), tone(0.6, f=800, amp=0.05)]), SR, "one_shot")
        self.assertAlmostEqual(p.lufs, DEFAULT.roles["one_shot"].lufs, delta=0.5)

    def test_true_peak_ceiling(self):
        y = click(0.2, amp=0.99) + tone(1.0, amp=0.02)
        for role in ("loop", "one_shot"):
            p = P.process(y, SR, role)
            self.assertLessEqual(p.true_peak_dbtp, DEFAULT.peak_ceiling_dbtp + 0.05, role)

    def test_limiter_keeps_loudness_of_impulsive_loops(self):
        # 4 clicks/s over a quiet bed: crest factor ~25 dB. A plain-gain ceiling would land ~10 dB
        # under target; the limiter should get within 3 dB.
        y = tone(4.0, amp=0.003)
        for k in range(16):
            y += click(0.1 + k * 0.25, sec=4.0, amp=0.5) - 1e-4 * 0
        p = P.process(y, SR, "loop")
        self.assertGreater(p.lufs, DEFAULT.roles["loop"].lufs - 3.0)
        self.assertLessEqual(p.true_peak_dbtp, DEFAULT.peak_ceiling_dbtp + 0.05)

    def test_boundary_silence_trimmed(self):
        y = np.vstack([np.zeros((SR, 1), np.float32), tone(1.0), np.zeros((SR, 1), np.float32)])
        p = P.process(y, SR, "loop")
        self.assertLess(p.duration_s, 1.2)

    def test_loop_seam_is_continuous(self):
        p = P.process(tone(3.0, f=123.4) + 0.01 * rng.standard_normal((3 * SR, 1)).astype(np.float32), SR, "loop")
        self.assertLess(p.loop["seam_jump"], 0.02)
        self.assertEqual(p.loop["loop_end_sample"], len(p.y))
        self.assertEqual(p.loop["loop_start_sample"], 0)

    def test_onset_offset_one_shot(self):
        for at in (0.0, 0.05, 0.3):
            y = np.vstack([np.zeros((int(0.5 * SR), 1), np.float32), click(at, sec=1.0)])
            p = P.process(y, SR, "one_shot")
            # after trimming, the onset sits right after the 10 ms pre-roll
            self.assertAlmostEqual(p.onset_offset_s, DEFAULT.roles["one_shot"].preroll_s, delta=0.012, msg=f"click at {at}")

    def test_onset_late_event_inside_noise(self):
        # a constant noise floor defeats trimming; the onset must still be the click, not t=0
        y = 0.01 * rng.standard_normal((SR, 1)).astype(np.float32)
        y += click(0.6, amp=0.8)
        p = P.process(y, SR, "one_shot")
        self.assertAlmostEqual(p.onset_offset_s, 0.6, delta=0.015)

    def test_stereo_bed_kept_local_downmixed(self):
        st = np.hstack([tone(2.0), tone(2.0, f=330)])
        self.assertEqual(P.process(st, SR, "bed").y.shape[1], 2)
        self.assertEqual(P.process(st, SR, "loop").y.shape[1], 1)

    def test_rejects_too_short(self):
        with self.assertRaises(ValueError):
            P.process(click(0.0, sec=0.03), SR, "one_shot")

    def test_written_file_matches_measurement(self):
        p = P.process(tone(2.0), SR, "loop")
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "x.wav"
            P.write(p, f)
            y, sr = sf.read(f, always_2d=True)
            self.assertEqual(sr, p.sr)
            self.assertEqual(len(y), len(p.y))
            self.assertAlmostEqual(P.measure_lufs(y.astype(np.float32), sr)[0], p.lufs, delta=0.05)


class Compile(unittest.TestCase):
    """Compiles the contract fixture set end to end."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cmp_"))
        src = ROOT / "contracts" / "fixtures" / "valid"
        for f in ("bundle.json", "audio_program.json", "scene_graph.json"):
            shutil.copyfile(src / f, self.tmp / f)
        (self.tmp / "generated").mkdir()
        for f in (src / "audioworld" / "audio").iterdir():
            shutil.copyfile(f, self.tmp / "generated" / f.name)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def docs(self):
        r = lambda n: json.loads((self.tmp / n).read_text(encoding="utf-8"))  # noqa: E731
        return r("bundle.json"), r("audio_program.json"), r("scene_graph.json"), r("audioworld/manifest.json")

    def test_package_passes_contract(self):
        res = compile_world(self.tmp, make_zip=True, log=lambda *_: None)
        b, p, g, m = self.docs()
        rep = check_documents(bundle=b, program=p, graph=g, manifest=m, pkg_dir=self.tmp / "audioworld")
        self.assertEqual(rep.errors, [], rep.lines())
        self.assertTrue(res["zip"].exists())
        self.assertEqual({a["role"] for a in m["assets"]}, {"bed", "loop", "one_shot"})
        for f in ("compile_report.json", "index.html", "audio_program.json", "scene_graph.json"):
            self.assertTrue((self.tmp / "audioworld" / f).exists(), f)

    def test_multiple_variants(self):
        g = self.tmp / "generated"
        shutil.copyfile(g / "u02_mug_knock__v0.wav", g / "u02_mug_knock__v1.wav")
        compile_world(self.tmp, log=lambda *_: None)
        m = self.docs()[3]
        self.assertEqual(sorted(a["asset_id"] for a in m["assets"] if a["unit_id"] == "u02_mug_knock"),
                         ["u02_mug_knock__v0", "u02_mug_knock__v1"])

    def test_missing_audio_fails_and_leaves_no_package(self):
        (self.tmp / "generated" / "u01_fridge_hum__v0.wav").unlink()
        with self.assertRaises(SystemExit):
            compile_world(self.tmp, log=lambda *_: None)
        self.assertFalse((self.tmp / "audioworld").exists())

    def test_invalid_program_refused_before_processing(self):
        p = json.loads((self.tmp / "audio_program.json").read_text(encoding="utf-8"))
        p["units"][1]["source"]["object_id"] = "fx000000:Nowhere#0"
        (self.tmp / "audio_program.json").write_text(json.dumps(p), encoding="utf-8")
        with self.assertRaises(SystemExit) as cm:
            compile_world(self.tmp, log=lambda *_: None)
        self.assertIn("violate the contract", str(cm.exception.code))

    def test_failed_recompile_keeps_previous_package(self):
        compile_world(self.tmp, log=lambda *_: None)
        before = (self.tmp / "audioworld" / "manifest.json").read_text(encoding="utf-8")
        (self.tmp / "generated" / "u00_room_tone__v0.wav").write_bytes(b"RIFF\x00")
        with self.assertRaises(Exception):
            compile_world(self.tmp, log=lambda *_: None)
        self.assertEqual((self.tmp / "audioworld" / "manifest.json").read_text(encoding="utf-8"), before)

    def test_deterministic(self):
        compile_world(self.tmp, log=lambda *_: None)
        h1 = [a["sha256"] for a in self.docs()[3]["assets"]]
        compile_world(self.tmp, log=lambda *_: None)
        h2 = [a["sha256"] for a in self.docs()[3]["assets"]]
        self.assertEqual(h1, h2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
