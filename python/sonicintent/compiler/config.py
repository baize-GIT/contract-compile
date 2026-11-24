"""Compiler settings. Every value here is our choice; the paper (Sec. 3.2.4) names the steps
(trim boundary silence, normalize loudness, loop boundaries + seam crossfade, onset offset) but
gives no numbers. The full config is written to `compile_report.json` in each package.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass(frozen=True)
class RoleTarget:
    lufs: float            # BS.1770 integrated loudness target
    trim_top_db: float     # silence threshold relative to the clip peak
    preroll_s: float       # kept before the first non-silent sample
    tail_s: float          # kept after the last non-silent sample


@dataclass(frozen=True)
class CompilerConfig:
    sample_rate: int = 48000            # Unity project output rate; MMAudio produces 44.1 kHz
    peak_ceiling_dbtp: float = -1.0     # true peak (4x oversampled) after normalization
    max_limiter_db: float = 9.0         # transient reduction allowed before falling back to plain gain
    loop_crossfade_s: float = 0.25      # equal-power seam crossfade
    loop_search_s: float = 0.02         # loop end is moved by up to this much to best match the head
    oneshot_fade_in_s: float = 0.001
    oneshot_fade_out_s: float = 0.03
    min_duration_s: float = 0.05        # shorter processed clips are rejected
    late_onset_warn_s: float = 0.25     # one-shots whose first onset is later than this get a warning
    mono_for_local: bool = True         # loops and one-shots feed a point-source spatializer
    roles: dict = field(default_factory=lambda: {
        "bed": RoleTarget(lufs=-32.0, trim_top_db=60.0, preroll_s=0.0, tail_s=0.0),
        "loop": RoleTarget(lufs=-26.0, trim_top_db=60.0, preroll_s=0.0, tail_s=0.0),
        "one_shot": RoleTarget(lufs=-20.0, trim_top_db=50.0, preroll_s=0.01, tail_s=0.05),
    })

    def to_dict(self) -> dict:
        d = asdict(self)
        d["roles"] = {k: asdict(v) for k, v in self.roles.items()}
        return d


DEFAULT = CompilerConfig()
