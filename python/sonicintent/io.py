"""Shared helpers for the three JSON documents exchanged between Unity and Python.

bundle.json        Candidate Sound-Producing Bundle B_s = (O_s, R_s, L_s, V_s)   (Sec. 3.2.1)
audio_program.json Audio Program P_s = {U_k}                                     (Sec. 3.2.2)
scene_graph.json   Scene-Event Sound Intent Graph G_s                            (Sec. 3.2.2, Eq. 2)
manifest.json      AudioWorld package W_s                                         (Sec. 3.2.4)

Vectors use Unity's JsonUtility layout: {"x": .., "y": .., "z": ..}.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np


def load_json(path: str | Path) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(obj: dict, path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False, default=_np_default)
    return path


def _np_default(o):
    if isinstance(o, np.generic):
        return o.item()
    if isinstance(o, np.ndarray):
        return o.tolist()
    raise TypeError(f"not JSON serializable: {type(o).__name__}")


def vec(d: dict | None) -> np.ndarray:
    if not d:
        return np.zeros(3)
    return np.array([d.get("x", 0.0), d.get("y", 0.0), d.get("z", 0.0)], dtype=float)


def to_vec(a) -> dict:
    return {"x": float(a[0]), "y": float(a[1]), "z": float(a[2])}


def slug(text: str, maxlen: int = 40) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_").lower()
    return s[:maxlen] or "x"


def stable_hash(text: str) -> int:
    """FNV-1a 32-bit. Same function is used in Unity (RuleEngine) for variant seeds."""
    h = 2166136261
    for ch in text.encode("utf-8"):
        h ^= ch
        h = (h * 16777619) & 0xFFFFFFFF
    return h
