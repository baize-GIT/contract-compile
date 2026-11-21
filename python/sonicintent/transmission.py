"""Paper Sec. 3.3.3, Frequency-Band Transmission Parameter Inference.

Network: 12 standardized features -> 16 ReLU -> 4 linear (3 band gains in dB + audibility logit).
Parameters: 12*16 + 16 + 16*4 + 4 = 276 (matches the paper).
Training: NumPy Adam against a deterministic geometry-based teacher; split by continuous
trajectory segment.

Feature order (must match Unity TransmissionFeatures.cs):
 0 distance / max_audible_distance          6 clear-ray fraction
 1 radial velocity (m/s, + = approaching)    7 total hit density (hits / (rays*max_hits))
 2 listener-local dir x                      8 dynamic-obstacle hit density
 3 listener-local dir y                      9 first-hit position along path (1 = no hit)
 4 listener-local dir z                     10 mean obstacle thickness (m)
 5 line of sight (0/1)                      11 composite: 0.5*saturation + 0.5*material diversity

The teacher is not specified in the paper; the formula below is our choice and is documented
in the README. Per-material transmission priors come from Steam Audio's default materials.
Training data here is synthetic (random corridor evidence along random trajectories) until
real trajectories are logged from Unity; the Unity logger writes the same 12 features plus the
raw per-ray evidence, so `--from-log` retrains on scene data with the same teacher.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

IN, HID, OUT = 12, 16, 4
EPS_STD = 1e-5
# Steam Audio 4.8.1 default materials, transmission (low, mid, high), linear amplitude per surface
MATERIAL_T = {
    "default": (0.1, 0.05, 0.03), "glass": (0.06, 0.044, 0.011), "ceramic": (0.06, 0.044, 0.011),
    "concrete": (0.015, 0.002, 0.001), "carpet": (0.02, 0.005, 0.003), "wood": (0.07, 0.014, 0.005),
    "rock": (0.015, 0.002, 0.001), "plaster": (0.056, 0.056, 0.004), "gravel": (0.031, 0.012, 0.008),
    "metal": (0.2, 0.025, 0.01), "brick": (0.015, 0.015, 0.015),
}
MIN_DB = -60.0


# ------------------------------------------------------------------ teacher
def teacher(feat: np.ndarray, ray_T: np.ndarray, intensity: np.ndarray) -> np.ndarray:
    """feat: (N,12); ray_T: (N,3) per-sample transmission prior already averaged over rays in
    amplitude space (1 for clear rays); intensity: (N,) event/source intensity 0..1.
    Returns (N,4): low/mid/high dB and audibility probability."""
    d = feat[:, 0]
    thick = feat[:, 10]
    clear = feat[:, 6]
    T = np.clip(ray_T, 10 ** (MIN_DB / 20), 1.0)
    # thicker obstacles attenuate more, high band most (simple mass-law-like slope)
    thick_db = -np.outer(np.clip(thick, 0, 2.0), np.array([3.0, 6.0, 9.0]))
    band_db = 20 * np.log10(T) + thick_db * (1 - clear)[:, None]
    band_db = np.clip(band_db, MIN_DB, 0.0)
    # audibility: distance falloff, band level and source intensity
    level = 0.5 * band_db[:, 1] + 0.3 * band_db[:, 0] + 0.2 * band_db[:, 2]
    margin = (10 * np.log10(np.clip(intensity, 1e-3, 1)) + level) / 12.0 + 3.0 * (1 - d)
    aud = 1 / (1 + np.exp(-margin))
    aud = np.where(d >= 1.0, 0.0, aud)
    return np.concatenate([band_db, aud[:, None]], axis=1)


# ------------------------------------------------------------------ synthetic trajectories
def synth_dataset(n_segments: int = 400, seg_len: int = 60, seed: int = 0):
    rng = np.random.default_rng(seed)
    mats = list(MATERIAL_T)
    X, RT, I, seg = [], [], [], []
    for s in range(n_segments):
        max_d = rng.uniform(8, 40)
        d0, d1 = rng.uniform(0.02, 1.2, 2)
        n_walls = rng.integers(0, 3)
        wall_mats = rng.choice(mats, size=max(1, n_walls))
        wall_th = rng.uniform(0.05, 0.4, size=max(1, n_walls))
        dyn = rng.random() < 0.2
        az0, az1 = rng.uniform(-np.pi, np.pi, 2)
        inten = rng.uniform(0.2, 1.0)
        for k in range(seg_len):
            a = k / (seg_len - 1)
            dn = (1 - a) * d0 + a * d1
            az = (1 - a) * az0 + a * az1
            vrad = -(d1 - d0) * max_d / (seg_len / 10.0)
            # per-ray obstruction: walls block a fraction of the 5 rays that changes along the path
            block = np.clip(n_walls * (0.5 + 0.5 * np.sin(6 * a + s)), 0, n_walls)
            rays_hit = rng.binomial(5, min(1.0, block / max(1, n_walls)) if n_walls else 0.0)
            if dyn and rng.random() < 0.3:
                rays_hit = min(5, rays_hit + 1)
            clear = 1 - rays_hit / 5
            T_ray = []
            for r in range(5):
                if r < rays_hit:
                    t = np.ones(3)
                    for m in wall_mats[: max(1, n_walls)]:
                        t = t * np.array(MATERIAL_T[m])
                    T_ray.append(t)
                else:
                    T_ray.append(np.ones(3))
            T_avg = np.mean(T_ray, axis=0)  # amplitude-space average across rays
            hits = rays_hit * max(1, n_walls)
            f = np.array([
                dn, vrad, np.sin(az), rng.normal(0, 0.1), np.cos(az),
                float(rays_hit == 0), clear, hits / (5 * 12), (1.0 if dyn and rays_hit else 0.0) * rays_hit / (5 * 12),
                rng.uniform(0.2, 0.9) if rays_hit else 1.0,
                float(np.mean(wall_th)) if rays_hit else 0.0,
                0.5 * min(1.0, hits / 60) + 0.5 * (len(set(wall_mats)) / len(mats) if rays_hit else 0.0),
            ])
            X.append(f); RT.append(T_avg); I.append(inten); seg.append(s)
    X, RT, I, seg = map(np.asarray, (X, RT, I, seg))
    return X, teacher(X, RT, I), seg


# ------------------------------------------------------------------ network
class TransmissionMLP:
    def __init__(self, seed: int = 0):
        rng = np.random.default_rng(seed)
        self.W1 = rng.normal(0, np.sqrt(2 / IN), (IN, HID)); self.b1 = np.zeros(HID)
        self.W2 = rng.normal(0, np.sqrt(1 / HID), (HID, OUT)); self.b2 = np.zeros(OUT)
        self.mean = np.zeros(IN); self.std = np.ones(IN)

    @property
    def n_params(self) -> int:
        return self.W1.size + self.b1.size + self.W2.size + self.b2.size

    def _fwd(self, X):
        Z = (X - self.mean) / self.std
        H = np.maximum(0, Z @ self.W1 + self.b1)
        return Z, H, H @ self.W2 + self.b2

    def predict(self, X):
        _, _, O = self._fwd(np.atleast_2d(X))
        return np.concatenate([O[:, :3], 1 / (1 + np.exp(-O[:, 3:4]))], axis=1)

    def fit(self, X, Y, Xv, Yv, epochs=300, lr=3e-3, batch=256, seed=0, log=print):
        self.mean = X.mean(0); self.std = np.maximum(X.std(0), EPS_STD)
        params = [self.W1, self.b1, self.W2, self.b2]
        m = [np.zeros_like(p) for p in params]; v = [np.zeros_like(p) for p in params]
        b1_, b2_, t = 0.9, 0.999, 0
        rng = np.random.default_rng(seed)
        best, best_state = np.inf, None
        for ep in range(epochs):
            idx = rng.permutation(len(X))
            for i in range(0, len(X), batch):
                j = idx[i:i + batch]
                Z, H, O = self._fwd(X[j])
                # loss: MSE on dB (scaled by 1/20) + BCE on audibility
                p = 1 / (1 + np.exp(-O[:, 3]))
                dO = np.zeros_like(O)
                dO[:, :3] = 2 * (O[:, :3] - Y[j, :3]) / (20.0 ** 2) / len(j)
                dO[:, 3] = (p - Y[j, 3]) / len(j)
                gW2 = H.T @ dO; gb2 = dO.sum(0)
                dH = dO @ self.W2.T * (H > 0)
                gW1 = Z.T @ dH; gb1 = dH.sum(0)
                t += 1
                for k, (pp, g) in enumerate(zip(params, (gW1, gb1, gW2, gb2))):
                    m[k] = b1_ * m[k] + (1 - b1_) * g
                    v[k] = b2_ * v[k] + (1 - b2_) * g * g
                    pp -= lr * (m[k] / (1 - b1_ ** t)) / (np.sqrt(v[k] / (1 - b2_ ** t)) + 1e-8)
            if ep % 25 == 0 or ep == epochs - 1:
                mv = self.metrics(Xv, Yv)
                log(f"epoch {ep:4d}  val band MAE {mv['band_mae_db']:.2f} dB  aud BCE {mv['aud_bce']:.3f}")
                score = mv["band_mae_db"] + 10 * mv["aud_bce"]
                if score < best:
                    best, best_state = score, [p.copy() for p in params]
        if best_state:
            for p, b in zip(params, best_state):
                p[...] = b
        return self

    def metrics(self, X, Y):
        P = self.predict(X)
        p = np.clip(P[:, 3], 1e-6, 1 - 1e-6)
        return {"band_mae_db": float(np.abs(P[:, :3] - Y[:, :3]).mean()),
                "aud_bce": float(-(Y[:, 3] * np.log(p) + (1 - Y[:, 3]) * np.log(1 - p)).mean()),
                "aud_acc": float(((p > 0.5) == (Y[:, 3] > 0.5)).mean())}

    def to_json(self) -> dict:
        return {"schema": "sonicintent.transmission_mlp/1", "in": IN, "hidden": HID, "out": OUT,
                "n_params": self.n_params, "mean": self.mean.tolist(), "std": self.std.tolist(),
                "W1": self.W1.T.ravel().tolist(), "b1": self.b1.tolist(),   # W1 stored row-major [HID][IN]
                "W2": self.W2.T.ravel().tolist(), "b2": self.b2.tolist(),   # W2 stored row-major [OUT][HID]
                "outputs": ["low_db", "mid_db", "high_db", "audibility_logit"]}


def split_by_segment(seg, seed=0, frac=(0.7, 0.15)):
    u = np.random.default_rng(seed).permutation(np.unique(seg))
    a, b = int(len(u) * frac[0]), int(len(u) * (frac[0] + frac[1]))
    return np.isin(seg, u[:a]), np.isin(seg, u[a:b]), np.isin(seg, u[b:])


def load_unity_log(path: Path):
    """Rows written by Unity TransmissionLogger: {"seg", "f":[12], "rayT":[3], "intensity"}."""
    rows = [json.loads(l) for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]
    X = np.array([r["f"] for r in rows]); RT = np.array([r["rayT"] for r in rows])
    I = np.array([r.get("intensity", 0.6) for r in rows]); seg = np.array([r["seg"] for r in rows])
    return X, teacher(X, RT, I), seg


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="transmission_mlp.json")
    ap.add_argument("--from-log", help="Unity TransmissionLogger .jsonl (otherwise synthetic data)")
    ap.add_argument("--epochs", type=int, default=300)
    a = ap.parse_args()
    X, Y, seg = load_unity_log(Path(a.from_log)) if a.from_log else synth_dataset()
    tr, va, te = split_by_segment(seg)
    net = TransmissionMLP()
    assert net.n_params == 276, net.n_params
    net.fit(X[tr], Y[tr], X[va], Y[va], epochs=a.epochs)
    mt = net.metrics(X[te], Y[te])
    base = {"band_mae_db": float(np.abs(Y[te, :3] - Y[tr, :3].mean(0)).mean())}
    out = net.to_json()
    out["test"] = mt
    out["test_baseline_constant"] = base
    out["data"] = "unity_log" if a.from_log else "synthetic"
    Path(a.out).write_text(json.dumps(out), encoding="utf-8")
    print(f"params={net.n_params} test={mt} constant-baseline MAE={base['band_mae_db']:.2f} dB -> {a.out}")


if __name__ == "__main__":
    main()
