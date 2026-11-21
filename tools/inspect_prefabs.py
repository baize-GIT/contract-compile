"""Read-only: for prefabs referenced by a scene, report whether they carry colliders, rigidbodies,
animators, audio sources or scripts; also list prefab instances whose name hints at a sound source
or an animated character, and what the scene's Animator controllers contain."""
import re
import sys
from collections import Counter
from pathlib import Path

KINDS = {54: "Rigidbody", 64: "MeshCollider", 65: "BoxCollider", 135: "SphereCollider", 136: "CapsuleCollider",
         95: "Animator", 111: "Animation", 82: "AudioSource", 114: "MonoBehaviour", 137: "SkinnedMeshRenderer"}
HINT = re.compile(r"fridge|refrig|faucet|tap|sink|stove|oven|microwave|kettle|clock|fan|hood|door|drawer|cabinet|"
                  r"mug|cup|glass|plate|bowl|pot|pan|knife|fork|spoon|chair|cutting|bathtub|shower|toilet|tv|radio|"
                  r"window|curtain|light ?bulb|lamp|cook|eat|cut|walk|idle|char|man|woman|chef", re.I)


def guid_index(assets: Path):
    idx = {}
    for meta in assets.rglob("*.meta"):
        m = re.search(r"^guid: ([0-9a-f]{32})", meta.read_text(encoding="utf-8", errors="ignore"), re.M)
        if m:
            idx[m.group(1)] = meta.with_suffix("")
    return idx


def comps(path: Path) -> Counter:
    c = Counter()
    try:
        for cid in re.findall(r"^--- !u!(\d+) &", path.read_text(encoding="utf-8", errors="ignore"), re.M):
            if int(cid) in KINDS:
                c[KINDS[int(cid)]] += 1
    except OSError:
        pass
    return c


def main(scene, assets):
    assets = Path(assets)
    gidx = guid_index(assets)
    text = Path(scene).read_text(encoding="utf-8", errors="ignore")
    blocks = re.split(r"^--- !u!1001 &-?\d+\s*$", text, flags=re.M)[1:]
    per_prefab = Counter(); prefab_comps = {}; named = []
    for b in blocks:
        b = b.split("--- !u!", 1)[0]
        g = re.search(r"m_SourcePrefab: \{fileID: -?\d+, guid: ([0-9a-f]{32})", b)
        if not g:
            continue
        p = gidx.get(g.group(1))
        key = str(p.relative_to(assets.parent)) if p else "external"
        per_prefab[key] += 1
        if p and key not in prefab_comps:
            prefab_comps[key] = comps(p) if p.suffix == ".prefab" else Counter({"(model:" + p.suffix + ")": 1})
        nm = re.findall(r"propertyPath: m_Name\s+value: (.*)", b)
        name = nm[0].strip() if nm else Path(key).stem
        added = re.findall(r"addedObject: \{fileID: -?\d+\}", b)
        named.append((name, key, len(added)))

    tot = Counter()
    for k, c in prefab_comps.items():
        for n, v in c.items():
            tot[n] += v * per_prefab[k]
    print("components inside referenced prefabs (weighted by instance count):", dict(tot))
    print("\nprefabs with physics / animation / audio / scripts:")
    for k, c in sorted(prefab_comps.items()):
        s = {n: v for n, v in c.items() if n in ("Rigidbody", "Animator", "Animation", "AudioSource", "MonoBehaviour", "SkinnedMeshRenderer")}
        if s:
            print(f"  {per_prefab[k]:3d}x {Path(k).name:45} {s}")
    print("\nsound-relevant instances by name:")
    hits = sorted({(n, Path(k).name) for n, k, _ in named if HINT.search(n) or HINT.search(k)})
    for n, k in hits:
        print(f"  {n:45} <- {k}")
    print("\nanimator controllers / anims in project (CookingAnimations):")
    for c in sorted((assets / "EEJANAI_Team").rglob("*.controller")):
        states = re.findall(r"m_Name: (.+)", c.read_text(encoding="utf-8", errors="ignore"))
        print(f"  {c.relative_to(assets)}: {sorted(set(s.strip() for s in states))[:8]}")
    for a in sorted((assets / "EEJANAI_Team").rglob("*.anim")):
        txt = a.read_text(encoding="utf-8", errors="ignore")
        ev = re.findall(r"functionName: (\S+)", txt)
        print(f"  {a.name:45} events={ev}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
