"""Builds a small synthetic kitchen bundle in the same format Unity writes, so Stage I can be
tested end to end before a real scene is available. Not used for any reported result."""
import json
import sys
from pathlib import Path

G = "fake0000"


def obj(name, path, pos, size, comps, cbs, mats, dynamic=False, parent=""):
    return {"id": f"{G}:{path}", "parent": parent, "name": name, "path": path.replace("#0", ""),
            "position": dict(zip("xyz", pos)), "euler": {"x": 0, "y": 0, "z": 0},
            "bounds": {"center": dict(zip("xyz", pos)), "size": dict(zip("xyz", size))},
            "materials": mats, "components": comps, "callbacks": cbs, "dynamic": dynamic}


def main(out):
    out = Path(out); (out / "images").mkdir(parents=True, exist_ok=True)
    objs = [
        obj("Kitchen", "Kitchen#0", (0, 1.4, 0), (6, 2.8, 5), ["MeshRenderer"], [], ["Plaster"]),
        obj("Fridge", "Kitchen#0/Fridge#0", (-2.5, 0.9, 1.5), (0.8, 1.8, 0.7), ["MeshRenderer", "BoxCollider"], [], ["Metal_White"]),
        obj("Faucet", "Kitchen#0/Sink#1/Faucet#0", (1.5, 1.05, 2.2), (0.1, 0.3, 0.2), ["MeshRenderer"], [], ["Chrome"]),
        obj("Mug", "Kitchen#0/Table#2/Mug#0", (0.2, 0.82, 0.0), (0.09, 0.1, 0.09),
            ["MeshRenderer", "Rigidbody", "CapsuleCollider"], ["collision"], ["Ceramic_Blue"], True),
        obj("Plate", "Kitchen#0/Table#2/Plate#1", (0.5, 0.78, 0.1), (0.25, 0.02, 0.25),
            ["MeshRenderer", "Rigidbody", "MeshCollider"], ["collision"], ["Ceramic_White"], True),
        obj("Chair", "Kitchen#0/Chair#3", (0.0, 0.45, -0.8), (0.5, 0.9, 0.5), ["MeshRenderer", "BoxCollider"], [], ["Wood"]),
    ]
    mug, plate = objs[3]["id"], objs[4]["id"]
    events = [{"t": 3.2, "kind": "collision", "a": mug, "b": objs[0]["id"], "intensity": 0.45, "p": {"x": .2, "y": .8, "z": 0}},
              {"t": 7.9, "kind": "collision", "a": mug, "b": objs[0]["id"], "intensity": 0.7, "p": {"x": .3, "y": .8, "z": 0}},
              {"t": 5.1, "kind": "collision", "a": plate, "b": mug, "intensity": 0.3, "p": {"x": .4, "y": .8, "z": .1}}]
    obs = [{"id": "ov_0", "kind": "overview", "file": "images/ov_0.png", "targets": [], "visible": []},
           {"id": "cu_1", "kind": "closeup", "file": "images/cu_1.png", "targets": [mug], "visible": [mug]}]
    b = {"schema": "sonicintent.bundle/1",
         "scene": {"name": "FakeKitchen", "path": "Assets/Scenes/FakeKitchen.unity", "guid": G, "unity": "test"},
         "objects": objs, "relations": [{"type": "contact", "a": mug, "b": objs[0]["id"], "value": .45, "t": 3.2}],
         "log": {"duration": 10, "sample_hz": 10,
                 "samples": [{"t": 3.0, "id": mug, "p": {"x": .2, "y": .9, "z": 0}, "v": {"x": 0, "y": -1, "z": 0}}],
                 "events": events},
         "observations": obs, "frames": {"fps": 10, "dir": "frames", "items": []}}
    (out / "bundle.json").write_text(json.dumps(b, indent=2), encoding="utf-8")
    print(out / "bundle.json")


if __name__ == "__main__":
    main(sys.argv[1])
