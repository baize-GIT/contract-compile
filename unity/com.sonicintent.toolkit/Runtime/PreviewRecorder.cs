// Paper Sec. 3.2.1, preview execution: timestamped poses, component states and observed callback
// records form the temporal log L_s; low-resolution frames of the preview camera are kept with the
// Object-IDs visible in each frame so that event clips can be cut later (python sonicintent.clips).
// The visible-ID pass uses a ray grid instead of an ID render pass, so it works on any render pipeline.
using System.Collections.Generic;
using System.IO;
using UnityEngine;

namespace SonicIntent
{
    [AddComponentMenu("SonicIntent/Preview Recorder")]
    public class PreviewRecorder : MonoBehaviour
    {
        public string outputDir;
        public float duration = 30f;
        public float sampleHz = 10f;
        public bool recordFrames = true;
        public Vector2Int frameSize = new Vector2Int(384, 216);
        public Vector2Int visibilityGrid = new Vector2Int(24, 14);
        public float motionThreshold = 0.02f;   // m between samples to count as moving

        readonly LogRec log = new LogRec();
        readonly FramesRec frames = new FramesRec();
        readonly Dictionary<Transform, Vector3> last = new Dictionary<Transform, Vector3>();
        readonly HashSet<Transform> moved = new HashSet<Transform>();
        Transform[] tracked;
        double t0; float next; RenderTexture rt; Texture2D tex; Camera cam;
        public bool Done { get; private set; }

        void Start()
        {
            SIEvents.ClearCache();
            SIEvents.AttachAdapters();
            SIEvents.OnEvent += OnEvent;
            var list = new List<Transform>();
            foreach (var r in FindObjectsByType<Renderer>(FindObjectsInactive.Exclude, FindObjectsSortMode.None)) list.Add(r.transform);
            foreach (var r in FindObjectsByType<Rigidbody>(FindObjectsInactive.Exclude, FindObjectsSortMode.None)) list.Add(r.transform);
            foreach (var r in FindObjectsByType<Animator>(FindObjectsInactive.Exclude, FindObjectsSortMode.None)) list.Add(r.transform);
            tracked = new HashSet<Transform>(list).ToArrayFast();
            foreach (var t in tracked) last[t] = t.position;
            cam = Camera.main;
            if (recordFrames && cam != null)
            {
                rt = new RenderTexture(frameSize.x, frameSize.y, 24);
                tex = new Texture2D(frameSize.x, frameSize.y, TextureFormat.RGB24, false);
                Directory.CreateDirectory(Path.Combine(outputDir, "frames"));
            }
            t0 = Time.realtimeSinceStartupAsDouble;
            log.sample_hz = sampleHz; frames.fps = sampleHz;
            Debug.Log($"[SonicIntent] preview recording {duration}s, tracking {tracked.Length} transforms -> {outputDir}");
        }

        float Now => (float)(Time.realtimeSinceStartupAsDouble - t0);

        void OnEvent(EventToken e)
        {
            log.events.Add(new EventRec
            {
                t = (float)(e.eventTime - t0), kind = e.kind, a = e.objectId, b = e.otherId,
                intensity = e.intensity, p = e.position, detail = e.detail,
            });
        }

        void Update()
        {
            if (Done) return;
            float t = Now;
            if (t >= duration) { Finish(); return; }
            if (t < next) return;
            next = t + 1f / sampleHz;
            foreach (var tr in tracked)
            {
                if (tr == null) continue;
                var p = tr.position;
                var d = p - last[tr];
                if (d.magnitude > motionThreshold || moved.Contains(tr) && d.sqrMagnitude > 1e-8f)
                {
                    moved.Add(tr);
                    log.samples.Add(new PoseSample { t = t, id = SIEvents.IdOf(tr), p = p, v = d * sampleHz });
                }
                last[tr] = p;
            }
            if (rt != null) CaptureFrame(t);
        }

        void CaptureFrame(float t)
        {
            var prev = cam.targetTexture;
            cam.targetTexture = rt; cam.Render(); cam.targetTexture = prev;
            var a = RenderTexture.active; RenderTexture.active = rt;
            tex.ReadPixels(new Rect(0, 0, rt.width, rt.height), 0, 0); tex.Apply();
            RenderTexture.active = a;
            string file = $"f{frames.items.Count:000000}.png";
            File.WriteAllBytes(Path.Combine(outputDir, "frames", file), tex.EncodeToPNG());
            frames.items.Add(new FrameRec { t = t, file = file, camera = CamRec(cam), visible = VisibleIds(cam, visibilityGrid) });
        }

        public static CameraRec CamRec(Camera c) => new CameraRec
        { position = c.transform.position, forward = c.transform.forward, fov = c.fieldOfView, width = c.pixelWidth, height = c.pixelHeight };

        public static List<string> VisibleIds(Camera c, Vector2Int grid)
        {
            var ids = new HashSet<string>();
            for (int y = 0; y < grid.y; y++)
                for (int x = 0; x < grid.x; x++)
                {
                    var ray = c.ViewportPointToRay(new Vector3((x + 0.5f) / grid.x, (y + 0.5f) / grid.y, 0));
                    if (Physics.Raycast(ray, out var hit, c.farClipPlane, ~0, QueryTriggerInteraction.Ignore))
                        ids.Add(SIEvents.IdOf(hit.collider.transform));
                }
            return new List<string>(ids);
        }

        void Finish()
        {
            Done = true;
            SIEvents.OnEvent -= OnEvent;
            log.duration = Now;
            File.WriteAllText(Path.Combine(outputDir, "preview_log.json"), JsonUtility.ToJson(log));
            File.WriteAllText(Path.Combine(outputDir, "preview_frames.json"), JsonUtility.ToJson(frames));
            var movedIds = new List<string>(); foreach (var m in moved) if (m != null) movedIds.Add(SIEvents.IdOf(m));
            File.WriteAllText(Path.Combine(outputDir, "preview_moved.json"), JsonUtility.ToJson(new StringList { items = movedIds }));
            Debug.Log($"[SonicIntent] preview done: {log.events.Count} events, {log.samples.Count} pose samples, {frames.items.Count} frames");
#if UNITY_EDITOR
            UnityEditor.EditorApplication.isPlaying = false;
#endif
        }

        void OnDestroy() { SIEvents.OnEvent -= OnEvent; if (rt != null) rt.Release(); }
    }

    [System.Serializable] public class StringList { public List<string> items = new List<string>(); }

    static class ArrayExt
    {
        public static T[] ToArrayFast<T>(this HashSet<T> s) { var a = new T[s.Count]; s.CopyTo(a); return a; }
    }
}
