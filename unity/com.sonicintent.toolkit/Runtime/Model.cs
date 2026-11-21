// Data types shared by capture (Editor) and runtime. Field names match the Python side.
// Paper: Sec. 3.2.1 (bundle), Sec. 3.2.4 (AudioWorld manifest).
using System;
using System.Collections.Generic;
using UnityEngine;

namespace SonicIntent
{
    // ---------------------------------------------------------------- bundle (B_s)
    [Serializable] public class BoundsRec { public Vector3 center; public Vector3 size; }

    [Serializable]
    public class ObjectRec
    {
        public string id;          // scene GUID + hierarchy path (stable while hierarchy is unchanged)
        public string parent;
        public string name;
        public string path;        // root-relative hierarchy path, used to resolve bindings
        public Vector3 position;
        public Vector3 euler;
        public BoundsRec bounds;
        public List<string> materials = new List<string>();
        public List<string> components = new List<string>();
        public List<string> callbacks = new List<string>();   // supported hooks the object can emit
        public bool dynamic;       // Rigidbody / Animator / moved during preview
        public List<string> animation = new List<string>();  // Animator controller, state and clip names
    }

    [Serializable] public class RelationRec { public string type; public string a; public string b; public float value; public float t = -1; }

    [Serializable] public class PoseSample { public float t; public string id; public Vector3 p; public Vector3 v; }

    [Serializable]
    public class EventRec
    {
        public float t;            // preview clock (seconds since recording start)
        public string kind;        // collision | trigger | animation_phase
        public string a;           // emitting object id
        public string b;           // other participant (may be empty)
        public float intensity;    // normalized 0..1
        public Vector3 p;
        public string detail;
    }

    [Serializable] public class CameraRec { public Vector3 position; public Vector3 forward; public float fov; public int width; public int height; }

    [Serializable]
    public class ObservationRec
    {
        public string id;
        public string kind;        // overview | closeup | context | clip
        public string file;
        public List<string> targets = new List<string>();
        public List<string> visible = new List<string>();
        public CameraRec camera;
        public float t = -1;
        public float projected_size;
    }

    [Serializable] public class FrameRec { public float t; public string file; public CameraRec camera; public List<string> visible = new List<string>(); }
    [Serializable] public class FramesRec { public float fps; public string dir = "frames"; public List<FrameRec> items = new List<FrameRec>(); }
    [Serializable] public class LogRec { public float duration; public float sample_hz; public List<PoseSample> samples = new List<PoseSample>(); public List<EventRec> events = new List<EventRec>(); }
    [Serializable] public class SceneRec { public string name; public string path; public string guid; public string unity; public string captured_at; }

    [Serializable]
    public class Bundle
    {
        public string schema = "sonicintent.bundle/1";
        public SceneRec scene = new SceneRec();
        public List<ObjectRec> objects = new List<ObjectRec>();
        public List<RelationRec> relations = new List<RelationRec>();
        public LogRec log = new LogRec();
        public List<ObservationRec> observations = new List<ObservationRec>();
        public FramesRec frames = new FramesRec();
    }

    // ---------------------------------------------------------------- AudioWorld (W_s)
    [Serializable] public class Audibility { public float min_distance; public float max_distance; }
    [Serializable] public class LoopMeta { public int loop_start_sample; public int loop_end_sample; public float crossfade_s; }

    [Serializable]
    public class AssetEntry
    {
        public string asset_id, unit_id, file, role, anchor_id, template_id, rule_id;
        public List<string> participants = new List<string>();
        public Audibility audibility;
        public float duration_s; public int sample_rate; public int channels;
        public float onset_offset_s;     // one-shots only
        public LoopMeta loop;            // beds / loops only
        public int variant; public float intensity;
        public string sha256;
    }

    [Serializable] public class AnchorDef { public string id, type, object_id, path; public bool dynamic, follow; }
    [Serializable] public class TemplateDef { public string id, unit_id, role, variant_selection; public bool spatial, loop; }

    [Serializable]
    public class RuleDef
    {
        public string id, template_id, anchor_id, type, @event, object_id;
        public float min_intensity; public float cooldown_s; public int observed;
        public Audibility audibility;
    }

    [Serializable] public class Checks { public List<string> errors = new List<string>(); public List<string> warnings = new List<string>(); }

    [Serializable]
    public class Manifest
    {
        public string schema; public SceneRec scene; public string planner; public string generator;
        public List<AssetEntry> assets = new List<AssetEntry>();
        public List<AnchorDef> anchors = new List<AnchorDef>();
        public List<TemplateDef> templates = new List<TemplateDef>();
        public List<RuleDef> rules = new List<RuleDef>();
        public Checks checks = new Checks();
    }

    public static class Roles { public const string Bed = "bed", Loop = "loop", OneShot = "one_shot"; }

    public static class SIUtil
    {
        // FNV-1a 32-bit; identical to python sonicintent.io.stable_hash
        public static uint StableHash(string s)
        {
            uint h = 2166136261;
            foreach (var b in System.Text.Encoding.UTF8.GetBytes(s)) { h ^= b; h *= 16777619; }
            return h;
        }

        public static string HierarchyPath(Transform t)
        {
            var parts = new List<string>();
            for (var x = t; x != null; x = x.parent) parts.Add(x.name);
            parts.Reverse();
            return string.Join("/", parts);
        }

        public static string ObjectId(string sceneGuid, Transform t)
        {
            // GUID + hierarchy path, plus sibling index to separate same-named siblings
            var parts = new List<string>();
            for (var x = t; x != null; x = x.parent) parts.Add(x.name + "#" + x.GetSiblingIndex());
            parts.Reverse();
            return (sceneGuid ?? "scene").Substring(0, Math.Min(8, (sceneGuid ?? "scene").Length)) + ":" + string.Join("/", parts);
        }

        public static Transform FindByPath(string path)
        {
            if (string.IsNullOrEmpty(path)) return null;
            var parts = path.Split('/');
            foreach (var root in UnityEngine.SceneManagement.SceneManager.GetActiveScene().GetRootGameObjects())
            {
                if (root.name != parts[0]) continue;
                var t = root.transform;
                for (int i = 1; i < parts.Length && t != null; i++) t = t.Find(parts[i]);
                if (t != null) return t;
            }
            return null;
        }
    }
}
