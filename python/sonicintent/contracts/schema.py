"""Zero-dependency JSON Schema subset (draft 2020-12 keywords only) with path-precise errors.

Supported keywords: type, enum, const, required, properties, additionalProperties,
items, minItems, maxItems, uniqueItems, minimum, maximum, exclusiveMinimum, minLength,
pattern, $ref (local "#/$defs/..."), oneOf, anyOf, if/then/else.

Every error carries a JSON-pointer-like path ("/units/3/trigger/event") and a code, so the
checker report can list problems one per line. The same schema dicts are written to
`*.schema.json`, which any standard validator (e.g. jsonschema) also accepts.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

JSON_TYPES = {
    "object": dict, "array": list, "string": str, "boolean": bool, "null": type(None),
}


@dataclass(frozen=True)
class Issue:
    path: str
    code: str
    message: str
    severity: str = "error"   # error | warning

    def __str__(self) -> str:
        return f"[{self.severity}] {self.path or '/'}: {self.code}: {self.message}"


def _is_type(v, t: str) -> bool:
    if t == "integer":
        return isinstance(v, int) and not isinstance(v, bool)
    if t == "number":
        return isinstance(v, (int, float)) and not isinstance(v, bool)
    return isinstance(v, JSON_TYPES[t])


@dataclass
class Validator:
    root: dict
    issues: list[Issue] = field(default_factory=list)

    def resolve(self, ref: str) -> dict:
        if not ref.startswith("#/"):
            raise ValueError(f"only local refs are supported: {ref}")
        node = self.root
        for part in ref[2:].split("/"):
            node = node[part]
        return node

    def check(self, v, s: dict, path: str = "") -> bool:
        """Returns True when v conforms; appends issues to self.issues."""
        start = len(self.issues)
        if "$ref" in s:
            self.check(v, self.resolve(s["$ref"]), path)
            s = {k: x for k, x in s.items() if k != "$ref"}

        t = s.get("type")
        if t is not None:
            types = t if isinstance(t, list) else [t]
            if not any(_is_type(v, x) for x in types):
                self._err(path, "type", f"expected {'|'.join(types)}, got {type(v).__name__}")
                return False
        if "const" in s and v != s["const"]:
            self._err(path, "const", f"must be {s['const']!r}, got {v!r}")
        if "enum" in s and v not in s["enum"]:
            self._err(path, "enum", f"{v!r} not in {s['enum']}")

        if isinstance(v, (int, float)) and not isinstance(v, bool):
            if "minimum" in s and v < s["minimum"]:
                self._err(path, "minimum", f"{v} < {s['minimum']}")
            if "maximum" in s and v > s["maximum"]:
                self._err(path, "maximum", f"{v} > {s['maximum']}")
            if "exclusiveMinimum" in s and v <= s["exclusiveMinimum"]:
                self._err(path, "exclusiveMinimum", f"{v} <= {s['exclusiveMinimum']}")
        if isinstance(v, str):
            if "minLength" in s and len(v) < s["minLength"]:
                self._err(path, "minLength", f"length {len(v)} < {s['minLength']}")
            if "pattern" in s and not re.search(s["pattern"], v):
                self._err(path, "pattern", f"{v!r} does not match {s['pattern']}")

        if isinstance(v, dict):
            for k in s.get("required", []):
                if k not in v:
                    self._err(f"{path}/{k}", "required", "missing required field")
            props = s.get("properties", {})
            for k, x in v.items():
                if k in props:
                    self.check(x, props[k], f"{path}/{k}")
                else:
                    ap = s.get("additionalProperties", True)
                    if ap is False:
                        self._err(f"{path}/{k}", "additionalProperties", "unknown field")
                    elif isinstance(ap, dict):
                        self.check(x, ap, f"{path}/{k}")
        if isinstance(v, list):
            if "minItems" in s and len(v) < s["minItems"]:
                self._err(path, "minItems", f"{len(v)} items < {s['minItems']}")
            if "maxItems" in s and len(v) > s["maxItems"]:
                self._err(path, "maxItems", f"{len(v)} items > {s['maxItems']}")
            if s.get("uniqueItems"):
                seen = []
                for i, x in enumerate(v):
                    if x in seen:
                        self._err(f"{path}/{i}", "uniqueItems", f"duplicate item {x!r}")
                    seen.append(x)
            if "items" in s:
                for i, x in enumerate(v):
                    self.check(x, s["items"], f"{path}/{i}")

        for kw in ("oneOf", "anyOf"):
            if kw in s:
                passed, best = 0, None
                for sub in s[kw]:
                    trial = Validator(self.root)
                    trial.check(v, sub, path)
                    if not trial.issues:
                        passed += 1
                    elif best is None or len(trial.issues) < len(best):
                        best = trial.issues
                if passed == 0:
                    self.issues.extend(best or [Issue(path, kw, "no alternative matched")])
                elif kw == "oneOf" and passed > 1:
                    self._err(path, "oneOf", f"matched {passed} alternatives, expected exactly 1")

        if "if" in s:
            probe = Validator(self.root)
            probe.check(v, s["if"], path)
            branch = s.get("then") if not probe.issues else s.get("else")
            if branch:
                self.check(v, branch, path)
        return len(self.issues) == start

    def _err(self, path: str, code: str, msg: str) -> None:
        self.issues.append(Issue(path, code, msg))


def validate(instance, schema: dict) -> list[Issue]:
    v = Validator(schema)
    v.check(instance, schema)
    # de-duplicate identical issues produced by oneOf probing
    out, seen = [], set()
    for i in v.issues:
        if (i.path, i.code, i.message) not in seen:
            seen.add((i.path, i.code, i.message))
            out.append(i)
    return out
