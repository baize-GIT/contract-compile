"""Deprecated: the prototype compiler was replaced by `sonicintent.compiler` (v1).

Kept as a shim so old commands keep working:
    python -m sonicintent.compile <capture_dir>   ==   python -m sonicintent.compiler.compile <capture_dir> --zip
"""
from __future__ import annotations

import sys
import warnings
from pathlib import Path

from .compiler.compile import compile_world as _compile_world
from .compiler.compile import main as _main


def compile_world(capture_dir, out_zip=None):
    warnings.warn("sonicintent.compile is deprecated; use sonicintent.compiler.compile", DeprecationWarning, stacklevel=2)
    return _compile_world(Path(capture_dir), make_zip=True)["zip"]


if __name__ == "__main__":
    sys.exit(_main([*sys.argv[1:], "--zip"]))
