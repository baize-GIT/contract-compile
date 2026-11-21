"""Static, read-only summary of a Unity .unity YAML file: GameObject names, component counts,
which objects carry Rigidbody / Collider / Animator / AudioSource / custom MonoBehaviours.
Prefab instances are listed by their source prefab path when it can be resolved from .meta GUIDs."""
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

CLASS = {1: "GameObject", 4: "Transform", 20: "Camera", 23: "MeshRenderer", 33: "MeshFilter", 54: "Rigidbody",
         64: "MeshCollider", 65: "BoxCollider", 82: "AudioSource", 81: "AudioListener", 95: "Animator",
         108: "Light", 111: "Animation", 114: "MonoBehaviour", 135: "SphereCollider", 136: "CapsuleCollider",
         137: "SkinnedMeshRenderer", 198: "ParticleSystem", 199: "ParticleSystemRenderer", 212: "SpriteRenderer",
         215: "ReflectionProbe", 1001: "PrefabInstance", 224: "RectTransform", 223: "Canvas", 143: "CharacterController",
         320: "PlayableDirector", 205: "LODGroup", 220: "LightProbeGroup", 104: "RenderSettings", 157: "LightmapSettings",
         196: "NavMeshSettings", 29: "OcclusionCullingSettings", 114514: "?"}


def guid_index(assets: Path):
    idx = {}
    for meta in assets.rglob("*.meta"):
        try:
            m = re.search(r"^guid: ([0-9a-f]{32})", meta.read_text(encoding="utf-8", errors="ignore"), re.M)
        except OSError:
            continue
        if m:
            idx[m.group(1)] = str(meta.with_suffix("").relative_to(assets.parent)).replace("\\", "/")
    return idx


def main(scene: str, assets: str):
    text = Path(scene).read_text(encoding="utf-8", errors="ignore")
    docs = re.split(r"^--- !u!(\d+) &(-?\d+)(?: stripped)?\s*$", text, flags=re.M)
    gidx = guid_index(Path(assets))
    names, comps_of, counts = {}, defaultdict(list), Counter()
    scripts = Counter(); prefab_src = Counter(); prefab_names = []
    for i in range(1, len(docs), 3):
        cid, fid, body = int(docs[i]), docs[i + 1], docs[i + 2]
        cname = CLASS.get(cid, f"class{cid}")
        counts[cname] += 1
        if cid == 1:
            m = re.search(r"m_Name: (.*)", body)
            names[fid] = m.group(1).strip() if m else "?"
        else:
            go = re.search(r"m_GameObject: \{fileID: (-?\d+)\}", body)
            if go:
                comps_of[go.group(1)].append(cname)
        if cid == 114:
            g = re.search(r"m_Script: \{fileID: -?\d+, guid: ([0-9a-f]{32})", body)
            if g:
                scripts[gidx.get(g.group(1), "external:" + g.group(1)[:8])] += 1
        if cid == 1001:
            g = re.search(r"m_SourcePrefab: \{fileID: -?\d+, guid: ([0-9a-f]{32})", body)
            if g:
                prefab_src[gidx.get(g.group(1), "external:" + g.group(1)[:8])] += 1
            for nm in re.findall(r"propertyPath: m_Name\s+value: (.*)", body):
                prefab_names.append(nm.strip())
    print(f"scene: {scene}")
    print("component counts:", dict(counts.most_common()))
    print("\nscripts used:", dict(scripts))
    print(f"\nprefab instances: {sum(prefab_src.values())} from {len(prefab_src)} prefabs")
    for p, n in prefab_src.most_common(60):
        print(f"  {n:3d}  {p}")
    print("\nprefab instance names (renamed):", sorted(set(prefab_names))[:80])
    interesting = {"Rigidbody", "Animator", "Animation", "AudioSource", "MonoBehaviour", "CharacterController",
                   "ParticleSystem", "PlayableDirector", "Camera", "Light"}
    print("\nscene-level GameObjects with interactive components:")
    for fid, cl in comps_of.items():
        s = sorted(set(cl) & interesting)
        if s:
            print(f"  {names.get(fid, '?'):40} {s}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
