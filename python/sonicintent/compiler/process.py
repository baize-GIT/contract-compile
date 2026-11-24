"""Post-processing chain for one generated waveform (paper Sec. 3.2.4).

    load -> resample -> remove DC -> trim boundary silence -> [loop: seam] -> normalize LUFS
         -> true-peak ceiling -> [one-shot: fades, onset offset] -> [local: mono]

Each step appends a record to `steps`, so the manifest's provenance says exactly what was done.
All timing metadata refers to the processed signal that is written to the package.

CLI (process a single file, for listening tests):
    python -m sonicintent.compiler.process in.wav out.wav --role one_shot
"""
from __future__ import annotations

import argparse
import math
from dataclasses import dataclass, field
from pathlib import Path

import librosa
import numpy as np
import pyloudnorm as pyln
import soundfile as sf
from scipy.ndimage import minimum_filter1d
from scipy.signal import lfilter, resample_poly

from .config import DEFAULT, CompilerConfig

EPS = 1e-12


@dataclass
class Processed:
    y: np.ndarray                    # (samples, channels) float32
    sr: int
    steps: list[dict] = field(default_factory=list)
    lufs: float = float("-inf")
    rms_dbfs: float = float("-inf")
    true_peak_dbtp: float = float("-inf")
    onset_offset_s: float | None = None
    loop: dict | None = None

    @property
    def duration_s(self) -> float:
        return len(self.y) / self.sr


def db(x: float) -> float:
    return 20.0 * math.log10(max(float(x), EPS))


def load(path: str | Path) -> tuple[np.ndarray, int]:
    y, sr = sf.read(str(path), always_2d=True, dtype="float32")
    if not np.isfinite(y).all():
        raise ValueError(f"{path}: non-finite samples")
    return y, sr


# ----------------------------------------------------------------------------- measurements
def measure_lufs(y: np.ndarray, sr: int) -> tuple[float, str]:
    """Integrated loudness. Clips shorter than the 400 ms BS.1770 block use a proportionally
    shorter block (still K-weighted, still gated) so one-shots get a comparable number."""
    dur = len(y) / sr
    data = y[:, 0] if y.shape[1] == 1 else y
    if dur >= 0.4:
        return float(pyln.Meter(sr).integrated_loudness(data)), "bs1770"
    if dur >= 0.04:
        block = min(0.4, 0.5 * dur)
        return float(pyln.Meter(sr, block_size=block).integrated_loudness(data)), f"bs1770_block{block:.3f}s"
    rms = float(np.sqrt(np.mean(y.astype(np.float64) ** 2)))
    return db(rms) - 0.691, "rms_fallback"


def true_peak(y: np.ndarray) -> float:
    if len(y) == 0:
        return float("-inf")
    up = resample_poly(y.astype(np.float64), 4, 1, axis=0)
    return db(np.max(np.abs(up)))


def rms_dbfs(y: np.ndarray) -> float:
    return db(np.sqrt(np.mean(y.astype(np.float64) ** 2))) if len(y) else float("-inf")


# ----------------------------------------------------------------------------- steps
def resample(y: np.ndarray, sr: int, target: int) -> np.ndarray:
    if sr == target:
        return y
    return librosa.resample(y.T, orig_sr=sr, target_sr=target, res_type="soxr_hq").T.astype(np.float32)


def remove_dc(y: np.ndarray) -> tuple[np.ndarray, list[float]]:
    m = y.mean(axis=0)
    return (y - m).astype(np.float32), [round(float(x), 6) for x in m]


def trim(y: np.ndarray, sr: int, top_db: float, preroll_s: float, tail_s: float) -> tuple[np.ndarray, int, int]:
    mono = y.mean(axis=1)
    if not np.any(mono):
        return y, 0, len(y)
    _, (s, e) = librosa.effects.trim(mono, top_db=top_db, frame_length=512, hop_length=128)
    s = max(0, int(s) - int(round(preroll_s * sr)))
    e = min(len(y), int(e) + int(round(tail_s * sr)))
    return y[s:e], s, e


def make_loop(y: np.ndarray, sr: int, xfade_s: float, search_s: float) -> tuple[np.ndarray, dict]:
    """Seamless loop: the tail is folded onto the head with an equal-power crossfade. The cut
    point is shifted by up to `search_s` to where tail and head correlate best, which avoids
    comb filtering in the seam for tonal material."""
    n = int(round(xfade_s * sr))
    n = min(n, len(y) // 4)
    if n < 16:
        raise ValueError("clip too short to loop")
    mono = y.mean(axis=1).astype(np.float64)
    head = mono[:n]
    hn = np.linalg.norm(head) + EPS
    m = min(int(round(search_s * sr)), len(y) - 3 * n)
    best_k, best_c = 0, -np.inf
    step = max(1, m // 200) if m > 0 else 1
    for k in range(0, max(m, 0) + 1, step):
        tail = mono[len(mono) - n - k: len(mono) - k]
        c = float(np.dot(head, tail) / (hn * (np.linalg.norm(tail) + EPS)))
        if c > best_c:
            best_k, best_c = k, c
    z = y[: len(y) - best_k] if best_k else y
    t = np.linspace(0.0, np.pi / 2, n, dtype=np.float64)[:, None]
    seam = z[-n:] * np.cos(t) + z[:n] * np.sin(t)
    out = np.concatenate([seam, z[n:-n]], axis=0).astype(np.float32)
    jump = float(np.max(np.abs(out[0] - out[-1])))
    return out, {"loop_start_sample": 0, "loop_end_sample": int(len(out)), "crossfade_s": round(n / sr, 4),
                 "cut_shift_samples": int(best_k), "seam_correlation": round(best_c, 4),
                 "seam_jump": round(jump, 5)}


def normalize(y: np.ndarray, sr: int, target_lufs: float) -> tuple[np.ndarray, float, float, str]:
    before, method = measure_lufs(y, sr)
    if not math.isfinite(before):
        return y, before, 0.0, method
    gain_db = target_lufs - before
    return (y * 10 ** (gain_db / 20)).astype(np.float32), before, gain_db, method


def peak_ceiling(y: np.ndarray, sr: int, ceiling_dbtp: float, max_limit_db: float,
                 attack_s: float = 0.001, release_s: float = 0.08) -> tuple[np.ndarray, float, float, float]:
    """Keeps the true peak under the ceiling.

    Impulsive material (knife chops, ticks) has a crest factor far above the loudness target, so
    a plain gain reduction would lose many dB of loudness. Up to `max_limit_db` of reduction is
    done with a look-ahead peak limiter (gain follows a smoothed envelope of the 4x-oversampled
    peak), which only touches the transients; anything beyond that is removed with plain gain.
    Returns (signal, true peak before, limiter reduction dB, plain gain dB).
    """
    tp = true_peak(y)
    if tp <= ceiling_dbtp:
        return y, tp, 0.0, 0.0
    margin = 0.1
    over = tp - (ceiling_dbtp - margin)
    lim_db = min(over, max_limit_db)
    out = y.astype(np.float64)
    if lim_db > 0.05:
        # limiter threshold sits lim_db below the current peak; plain gain handles the rest
        thr = 10 ** ((tp - lim_db) / 20)
        up = np.abs(resample_poly(out, 4, 1, axis=0)).max(axis=1)
        n = len(out)
        env = np.pad(up, (0, max(0, 4 * n - len(up))))[: 4 * n].reshape(n, 4).max(axis=1)
        need = np.minimum(1.0, thr / np.maximum(env, EPS))
        # look-ahead attack: each sample takes the minimum gain needed within the next `la` samples
        la = max(1, int(round(attack_s * sr)))
        g = minimum_filter1d(need, size=2 * la + 1, mode="nearest", origin=0)
        # release: one-pole smoothing of the gain reduction (in dB), never less reduction than needed
        red = -20 * np.log10(np.maximum(g, EPS))
        rc = float(np.exp(-1.0 / max(1.0, release_s * sr)))
        sm = lfilter([1 - rc], [1, -rc], red)
        red = np.maximum(red, sm)
        out = out * (10 ** (-red / 20))[:, None]
    tp2 = true_peak(out)
    plain = (ceiling_dbtp - margin) - tp2 if tp2 > ceiling_dbtp - margin else 0.0
    if plain:
        out = out * 10 ** (plain / 20)
    limited = round(tp - tp2, 2) if lim_db > 0.05 else 0.0
    return out.astype(np.float32), tp, limited, round(plain, 2)


def fades(y: np.ndarray, sr: int, fin_s: float, fout_s: float) -> np.ndarray:
    y = y.copy()
    a = min(len(y) // 4, int(round(fin_s * sr)))
    b = min(len(y) // 4, int(round(fout_s * sr)))
    if a > 0:
        y[:a] *= np.linspace(0, 1, a, dtype=np.float32)[:, None]
    if b > 0:
        y[-b:] *= np.linspace(1, 0, b, dtype=np.float32)[:, None]
    return y


def onset_offset(y: np.ndarray, sr: int, within_db: float = 20.0, rise_db: float = 9.0) -> tuple[float, float | None]:
    """First audible onset from the clip start, in seconds.

    Envelope: 5 ms RMS frames in dB. The onset is the first frame that (a) is within `within_db`
    of the clip peak and (b) rose by at least `rise_db` over the preceding 30 ms, then is walked
    back to where the rise began. If the clip starts already loud (no rise anywhere), the first
    frame within `within_db` is used. librosa's backtracked spectral-flux onset is returned
    alongside as a cross-check only.
    """
    mono = y.mean(axis=1).astype(np.float64)
    hop = max(1, int(sr * 0.005))
    nf = len(mono) // hop
    if nf == 0:
        return 0.0, None
    fr = mono[: nf * hop].reshape(nf, hop)
    e = 20 * np.log10(np.sqrt(np.mean(fr ** 2, axis=1)) + EPS)
    peak = e.max()
    loud = np.where(e >= peak - within_db)[0]
    look = 6   # 30 ms
    on_frame = int(loud[0])
    for i in loud:
        lo = e[max(0, i - look): i].min() if i > 0 else e[0]
        if e[i] - lo >= rise_db:
            j = i
            while j > 0 and e[j - 1] < e[j] and e[j - 1] > lo + 1.0:
                j -= 1
            on_frame = j
            break
    on = on_frame * hop / sr
    lib = None
    try:
        o = librosa.onset.onset_detect(y=mono.astype(np.float32), sr=sr, hop_length=128, backtrack=True, units="time")
        lib = round(float(o[0]), 4) if len(o) else None
    except Exception:   # very short clips can fail inside librosa; the energy rule still applies
        lib = None
    return round(on, 4), lib


# ----------------------------------------------------------------------------- chain
def process(y: np.ndarray, sr: int, role: str, cfg: CompilerConfig = DEFAULT) -> Processed:
    tgt = cfg.roles[role]
    p = Processed(y=y, sr=sr)
    p.steps.append({"op": "input", "sample_rate": sr, "channels": int(y.shape[1]), "samples": int(len(y))})

    if sr != cfg.sample_rate:
        p.y = resample(p.y, sr, cfg.sample_rate)
        p.steps.append({"op": "resample", "from": sr, "to": cfg.sample_rate, "method": "soxr_hq"})
        p.sr = cfg.sample_rate

    p.y, dc = remove_dc(p.y)
    p.steps.append({"op": "remove_dc", "offset": dc})

    p.y, s, e = trim(p.y, p.sr, tgt.trim_top_db, tgt.preroll_s, tgt.tail_s)
    p.steps.append({"op": "trim", "start": s, "end": e, "top_db": tgt.trim_top_db,
                    "preroll_s": tgt.preroll_s, "tail_s": tgt.tail_s})

    if role != "one_shot":
        p.y, p.loop = make_loop(p.y, p.sr, cfg.loop_crossfade_s, cfg.loop_search_s)
        p.steps.append({"op": "loop_crossfade", **p.loop})

    if role != "bed" and cfg.mono_for_local and p.y.shape[1] > 1:
        p.y = p.y.mean(axis=1, keepdims=True)
        p.steps.append({"op": "downmix_mono"})

    p.y, before, gain, method = normalize(p.y, p.sr, tgt.lufs)
    p.steps.append({"op": "normalize_lufs", "target": tgt.lufs, "measured_before": round(before, 2),
                    "gain_db": round(gain, 2), "method": method})

    p.y, tp, lim, g = peak_ceiling(p.y, p.sr, cfg.peak_ceiling_dbtp, cfg.max_limiter_db)
    if lim or g:
        p.steps.append({"op": "peak_ceiling", "ceiling_dbtp": cfg.peak_ceiling_dbtp, "true_peak_before": round(tp, 2),
                        "limiter_reduction_db": lim, "gain_db": g})

    if role == "one_shot":
        p.y = fades(p.y, p.sr, cfg.oneshot_fade_in_s, cfg.oneshot_fade_out_s)
        p.steps.append({"op": "fades", "in_s": cfg.oneshot_fade_in_s, "out_s": cfg.oneshot_fade_out_s})
        p.onset_offset_s, lib = onset_offset(p.y, p.sr)
        p.steps.append({"op": "onset", "offset_s": p.onset_offset_s, "librosa_backtrack_s": lib})

    if p.duration_s < cfg.min_duration_s:
        raise ValueError(f"processed clip is {p.duration_s:.3f}s, shorter than {cfg.min_duration_s}s")
    # 16-bit quantization happens at write time; measure what will be written
    q = np.round(np.clip(p.y, -1, 32767 / 32768) * 32768) / 32768
    p.lufs, _ = measure_lufs(q, p.sr)
    p.rms_dbfs = rms_dbfs(q)
    p.true_peak_dbtp = true_peak(q)
    return p


def write(p: Processed, path: str | Path) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), np.clip(p.y, -1.0, 32767 / 32768), p.sr, subtype="PCM_16")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Run the post-processing chain on one file.")
    ap.add_argument("src", type=Path)
    ap.add_argument("dst", type=Path)
    ap.add_argument("--role", choices=["bed", "loop", "one_shot"], required=True)
    a = ap.parse_args(argv)
    y, sr = load(a.src)
    p = process(y, sr, a.role)
    write(p, a.dst)
    print(f"{a.dst}: {p.duration_s:.3f}s {p.sr} Hz, {p.lufs:.1f} LUFS, TP {p.true_peak_dbtp:.1f} dBTP"
          + (f", onset {p.onset_offset_s}s" if p.onset_offset_s is not None else "")
          + (f", seam jump {p.loop['seam_jump']}" if p.loop else ""))
    for s in p.steps:
        print("  ", s)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
