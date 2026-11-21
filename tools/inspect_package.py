"""Prints per-asset checks for a compiled AudioWorld package."""
import json
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

pkg = Path(sys.argv[1])
m = json.loads((pkg / "manifest.json").read_text(encoding="utf-8"))
for a in m["assets"]:
    y, sr = sf.read(pkg / a["file"], always_2d=True)
    rms = 20 * np.log10(np.sqrt((y ** 2).mean()) + 1e-9)
    seam = float(np.abs(y[0] - y[-1]).max())
    print(f"{a['asset_id'][:30]:30} {a['role']:8} dur={a['duration_s']:.2f}s ch={a['channels']} "
          f"rms={rms:.1f}dBFS onset={a.get('onset_offset_s', '-')} seam_jump={seam:.3f}")
print("rules:", [(r["id"][:24], r["type"], r.get("event")) for r in m["rules"]])
print("checks:", m["checks"])
