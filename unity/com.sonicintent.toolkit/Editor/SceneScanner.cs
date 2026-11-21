// Paper Sec. 3.2.1: object records O_s from the scene hierarchy, static relations R_s, and the
// still-image part of the capture set V_s (overviews, close-ups and contextual views).
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

namespace SonicIntent.EditorTools
{
    public static class SceneScanner
    {
        static readonly HashSet<string> SkipComponents = new HashSet<string> { "Transform", "MeshFilter" };

        public static Bundle Scan(out Dictionary<string, Transform> byId)
        {
            var scene = EditorSceneManager.GetActiveScene();
            var guid = AssetDatabase.AssetPathToGUID(scene.path);
            SIEvents.SceneKey = string.IsNullOrEmpty(guid) ? "scene" : guid;
            SIEvents.ClearCache();
            var b = new Bundle();
            b.scene = new SceneRec { name = scene.name, path = scene.path, guid = guid, unity = Application.unityVersion,
                                     captured_at = System.DateTime.Now.ToString("s") };
            byId = new Dictionary<string, Transform>();
            foreach (var root in scene.GetRootGameObjects())
                foreach (var t in root.GetComponentsInChildren<Transform>(false))
                {
                    if (t.GetComponent<SISourceHost>() != null || t.name.StartsWith("SonicIntent")) continue;
                    var rec = Record(t);
                    if (rec == null) continue;
                    b.objects.Add(rec); byId[rec.id] = t;
                }
            // Contract: `parent` is the nearest *recorded* ancestor (or empty). Transforms filtered out
            // above (empty groups, bones) are skipped so no parent pointer dangles.
            foreach (var o in b.objects)
            {
                var t = byId[o.id].parent;
                while (t != null && !byId.ContainsKey(SIEvents.IdOf(t))) t = t.parent;
                o.parent = t != null ? SIEvents.IdOf(t) : "";
            }
            AddStaticRelations(b, byId);
            return b;
        }

        static ObjectRec Record(Transform t)
        {
            var rends = t.GetComponents<Renderer>();
            var cols = t.GetComponents<Collider>();
            var comps = t.GetComponents<Component>().Where(c => c != null).Select(c => c.GetType().Name)
                         .Where(n => !SkipComponents.Contains(n)).Distinct().ToList();
            bool interesting = rends.Length > 0 || cols.Length > 0 || t.GetComponent<Animator>() || t.GetComponent<Rigidbody>() ||
                               t.GetComponent<AudioSource>() || comps.Any(n => n.EndsWith("Controller") || n.EndsWith("Behaviour"));
            if (!interesting) return null;

            var rec = new ObjectRec
            {
                id = SIEvents.IdOf(t), parent = t.parent ? SIEvents.IdOf(t.parent) : "", name = t.name,
                path = SIUtil.HierarchyPath(t), position = t.position, euler = t.eulerAngles, components = comps,
            };
            Bounds? bb = null;
            foreach (var r in rends) bb = bb.HasValue ? Enc(bb.Value, r.bounds) : r.bounds;
            foreach (var c in cols) bb = bb.HasValue ? Enc(bb.Value, c.bounds) : c.bounds;
            if (!bb.HasValue && t.GetComponent<Animator>() != null)
                foreach (var r in t.GetComponentsInChildren<Renderer>()) bb = bb.HasValue ? Enc(bb.Value, r.bounds) : r.bounds;
            var bv = bb ?? new Bounds(t.position, Vector3.zero);
            rec.bounds = new BoundsRec { center = bv.center, size = bv.size };
            foreach (var r in rends) foreach (var m in r.sharedMaterials) if (m) rec.materials.Add(m.name);
            foreach (var c in cols) if (c.sharedMaterial) rec.materials.Add("physic:" + c.sharedMaterial.name);
            rec.materials = rec.materials.Distinct().ToList();

            var rb = t.GetComponent<Rigidbody>();
            if (cols.Length > 0 && (rb != null || t.GetComponentInParent<Rigidbody>() != null)) rec.callbacks.Add("collision");
            if (cols.Any(c => c.isTrigger)) rec.callbacks.Add("trigger");
            if (t.GetComponent<Animator>() != null) rec.callbacks.Add("animation_phase");
            // user scripts that implement Unity collision messages
            foreach (var mb in t.GetComponents<MonoBehaviour>())
            {
                if (mb == null) continue;
                var ty = mb.GetType();
                if (ty.GetMethod("OnCollisionEnter", System.Reflection.BindingFlags.Instance | System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Public) != null)
                    rec.callbacks.Add("script:" + ty.Name + ".OnCollisionEnter");
                if (ty.GetMethod("OnTriggerEnter", System.Reflection.BindingFlags.Instance | System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Public) != null)
                    rec.callbacks.Add("script:" + ty.Name + ".OnTriggerEnter");
            }
            rec.callbacks = rec.callbacks.Distinct().ToList();
            var anim = t.GetComponent<Animator>();
            if (anim != null && anim.runtimeAnimatorController != null)
            {
                rec.animation.Add(anim.runtimeAnimatorController.name);
                foreach (var c in anim.runtimeAnimatorController.animationClips) if (c) rec.animation.Add(c.name);
                rec.animation = rec.animation.Distinct().ToList();
            }
            rec.dynamic = (rb != null && !rb.isKinematic) || t.GetComponent<Animator>() != null || !t.gameObject.isStatic && rb != null;
            return rec;
        }

        static Bounds Enc(Bounds a, Bounds b) { a.Encapsulate(b); return a; }

        static void AddStaticRelations(Bundle b, Dictionary<string, Transform> byId)
        {
            var recs = b.objects.ToDictionary(o => o.id);
            foreach (var o in b.objects)
                if (!string.IsNullOrEmpty(o.parent) && recs.ContainsKey(o.parent))
                    b.relations.Add(new RelationRec { type = "child_of", a = o.id, b = o.parent });
            // nearest neighbours by bounding-box distance (kept small: 3 per candidate object)
            var cand = b.objects.Where(o => o.callbacks.Count > 0 || o.dynamic).ToList();
            foreach (var o in cand)
            {
                var ob = new Bounds(o.bounds.center, o.bounds.size);
                foreach (var n in b.objects.Where(x => x.id != o.id)
                                           .Select(x => (x, d: BoxDist(ob, new Bounds(x.bounds.center, x.bounds.size))))
                                           .OrderBy(p => p.d).Take(3))
                    b.relations.Add(new RelationRec { type = "near", a = o.id, b = n.x.id, value = n.d });
            }
        }

        static float BoxDist(Bounds a, Bounds b)
        {
            var d = Vector3.Max(Vector3.zero, Vector3.Max(a.min - b.max, b.min - a.max));
            return d.magnitude;
        }

        // ------------------------------------------------------------------ still images
        public static void CaptureStills(Bundle b, Dictionary<string, Transform> byId, string outDir, int maxCandidates = 40)
        {
            var dir = Path.Combine(outDir, "images");
            Directory.CreateDirectory(dir);
            var camGo = new GameObject("SonicIntentCaptureCam") { hideFlags = HideFlags.HideAndDontSave };
            var cam = camGo.AddComponent<Camera>();
            cam.fieldOfView = 50; cam.nearClipPlane = 0.02f; cam.farClipPlane = 500;
            var main = Camera.main;
            if (main) { cam.clearFlags = main.clearFlags; cam.backgroundColor = main.backgroundColor; }
            var rt = new RenderTexture(512, 384, 24); var tex = new Texture2D(512, 384, TextureFormat.RGB24, false);
            int n = 0;
            try
            {
                // scene overviews: indoor scenes are enclosed, so the four views are taken from inside,
                // at eye height near each corner of the occupied area, looking across the room.
                // scene extent from object centres (robust to sky spheres / far planes): 5th-95th percentile
                var cs = b.objects.Where(o => o.bounds.size.magnitude < 200f).Select(o => o.bounds.center).ToList();
                if (cs.Count == 0) cs = b.objects.Select(o => o.bounds.center).ToList();
                float P(System.Func<Vector3, float> f, float q) { var v = cs.Select(f).OrderBy(x => x).ToList(); return v[Mathf.Clamp((int)(q * (v.Count - 1)), 0, v.Count - 1)]; }
                var lo = new Vector3(P(v => v.x, .05f), P(v => v.y, .05f), P(v => v.z, .05f));
                var hi = new Vector3(P(v => v.x, .95f), P(v => v.y, .95f), P(v => v.z, .95f));
                var sb = new Bounds((lo + hi) / 2, hi - lo);
                var main0 = Camera.main ?? Object.FindFirstObjectByType<Camera>();
                float eye = main0 != null ? main0.transform.position.y : sb.center.y;
                var anchor = main0 != null ? main0.transform.position : sb.center;
                for (int k = 0; k < 4; k++)
                {
                    // corner of the occupied area, pulled 30% toward the main camera so it stays inside
                    var corner = new Vector3(k % 2 == 0 ? sb.min.x : sb.max.x, eye, k < 2 ? sb.min.z : sb.max.z);
                    var p = Vector3.Lerp(corner, new Vector3(anchor.x, eye, anchor.z), 0.3f);
                    cam.transform.position = p; cam.transform.LookAt(new Vector3(sb.center.x, eye - 0.3f, sb.center.z));
                    Save(cam, rt, tex, dir, b, $"ov_{k}", "overview", new List<string>(), ref n);
                }
                // candidates: objects with motion/interaction components or supported callbacks
                var cands = b.objects.Where(o => o.callbacks.Count > 0 || o.dynamic ||
                                                 o.components.Any(c => c == "Animator" || c == "Rigidbody" || c == "AudioSource"))
                                     .OrderByDescending(o => o.callbacks.Count).Take(maxCandidates);
                foreach (var o in cands)
                {
                    if (!byId.TryGetValue(o.id, out var t)) continue;
                    var ob = new Bounds(o.bounds.center, o.bounds.size);
                    // animated characters: bounds from their (skinned) renderers, not the pivot
                    var rs = t.GetComponentsInChildren<Renderer>();
                    if (rs.Length > 0) { ob = rs[0].bounds; foreach (var rr in rs) ob.Encapsulate(rr.bounds); }
                    if (o.components.Contains("Camera")) continue;   // the viewer itself is not a sound source
                    float size = Mathf.Max(0.15f, ob.extents.magnitude);
                    // sample viewpoints, keep the best close-up and one context view
                    (Vector3 pos, float score)? best = null, ctx = null;
                    for (int k = 0; k < 12; k++)
                    {
                        float yaw = k * 30f, pitch = k % 2 == 0 ? 10f : 25f;
                        foreach (var dist in new[] { size * 2.2f, size * 5f })
                        {
                            var dirv = Quaternion.Euler(pitch, yaw, 0) * Vector3.forward;
                            var p = ob.center - dirv * dist;
                            p.y = Mathf.Max(p.y, ob.min.y + 0.3f);   // never below the object's floor
                            float vis = Visibility(p, ob, t);
                            if (vis <= 0) continue;
                            float score = vis * (dist < size * 4 ? 1f : 0.6f);
                            if (dist < size * 4) { if (best == null || score > best.Value.score) best = (p, score); }
                            else if (ctx == null || score > ctx.Value.score) ctx = (p, score);
                        }
                    }
                    if (best != null) { cam.transform.position = best.Value.pos; cam.transform.LookAt(ob.center); Save(cam, rt, tex, dir, b, $"cu_{n}", "closeup", new List<string> { o.id }, ref n, ProjectedSize(cam, ob)); }
                    if (ctx != null) { cam.transform.position = ctx.Value.pos; cam.transform.LookAt(ob.center); Save(cam, rt, tex, dir, b, $"cx_{n}", "context", new List<string> { o.id }, ref n, ProjectedSize(cam, ob)); }
                }
            }
            finally { Object.DestroyImmediate(camGo); rt.Release(); }
        }

        static float Visibility(Vector3 eye, Bounds ob, Transform target)
        {
            int ok = 0;
            var pts = new[] { ob.center, ob.center + Vector3.up * ob.extents.y * 0.7f, ob.center + Vector3.right * ob.extents.x * 0.7f,
                              ob.center - Vector3.right * ob.extents.x * 0.7f, ob.center + Vector3.forward * ob.extents.z * 0.7f };
            foreach (var q in pts)
            {
                var d = q - eye;
                if (Physics.Raycast(eye, d.normalized, out var hit, d.magnitude + 0.05f, ~0, QueryTriggerInteraction.Ignore))
                { if (hit.collider.transform.IsChildOf(target) || target.IsChildOf(hit.collider.transform)) ok++; }
                else ok++;   // no collider in the way (target may lack a collider)
            }
            return ok / (float)pts.Length;
        }

        static float ProjectedSize(Camera c, Bounds ob)
        {
            var a = c.WorldToViewportPoint(ob.min); var z = c.WorldToViewportPoint(ob.max);
            return Mathf.Clamp01(Mathf.Abs(z.x - a.x) * Mathf.Abs(z.y - a.y));
        }

        static void Save(Camera cam, RenderTexture rt, Texture2D tex, string dir, Bundle b, string id, string kind,
                         List<string> targets, ref int n, float projected = 0)
        {
            cam.targetTexture = rt; cam.Render(); cam.targetTexture = null;
            var a = RenderTexture.active; RenderTexture.active = rt;
            tex.ReadPixels(new Rect(0, 0, rt.width, rt.height), 0, 0); tex.Apply(); RenderTexture.active = a;
            File.WriteAllBytes(Path.Combine(dir, id + ".png"), tex.EncodeToPNG());
            b.observations.Add(new ObservationRec
            {
                id = id, kind = kind, file = $"images/{id}.png", targets = targets,
                visible = PreviewRecorder.VisibleIds(cam, new Vector2Int(24, 18)), camera = PreviewRecorder.CamRec(cam),
                projected_size = projected,
            });
            n++;
        }
    }
}
