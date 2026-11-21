"""Write contracts/schemas/*.schema.json from definitions.py.

    python -m sonicintent.contracts.export          # write
    python -m sonicintent.contracts.export --check  # exit 1 if the files on disk are stale
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .definitions import SCHEMAS

OUT = Path(__file__).resolve().parents[3] / "contracts" / "schemas"


def render(schema: dict) -> str:
    return json.dumps(schema, indent=2, ensure_ascii=False) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    stale = []
    for name, s in SCHEMAS.items():
        p = a.out / f"{name}.schema.json"
        text = render(s)
        if a.check:
            if not p.exists() or p.read_text(encoding="utf-8") != text:
                stale.append(p.name)
        else:
            p.write_text(text, encoding="utf-8", newline="\n")
            print(f"wrote {p}")
    if stale:
        print("stale schema files: " + ", ".join(stale), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
