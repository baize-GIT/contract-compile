// Stage II runtime (paper Sec. 3.3): instantiation, sound state update, rule engine, scheduling,
// transmission control and the log used for controlled replay (paper Sec. 6.1.3).
using System;
using System.Collections.Generic;
using System.IO;
using UnityEngine;

namespace SonicIntent
{
    public enum PlaybackPolicy { SonicIntent, AlwaysOnRadius, ViewFrustum }
    public enum LatePolicy { SkipToTransient, PlayFromStart, Drop }

    [DefaultExecutionOrder(-50)]
    public class AudioWorldRuntime : MonoBehaviour
    {
        [Header("Package")]
        [Tooltip("Folder containing manifest.json and audio/ (unzipped AudioWorld package)")]
        public string packageDir;
        public TextAsset transmissionWeights;
        public Transform listener;

        [Header("Policy (Task 2 comparisons keep everything else identical)")]
        public PlaybackPolicy policy = PlaybackPolicy.SonicIntent;
        public float radius = 10f;                  // RAD: one quarter of the scene diagonal
        public float hysteresis = 0.5f;
        public bool preferSteamAudio = true;

        [Header("Scheduling (paper Sec. 3.3.4)")]
        public double guardInterval = 0.02;         // seconds; not given in the paper
        public double deviceAvCorrection = 0.0;     // seconds, + = audio must start later
        public bool propagationDelay = false;
        public LatePolicy latePolicy = LatePolicy.SkipToTransient;
        public float transmissionHz = 10f;
        public int occluderMask = ~0;

        [Header("Logging")]
        public bool writeLog = true;

        public ISpatialBackend Backend { get; private set; }
        public Manifest Manifest { get; private set; }
        public readonly List<string> Errors = new List<string>();
        public readonly List<string> Warnings = new List<string>();

        readonly Dictionary<string, SISourceHost> hosts = new Dictionary<string, SISourceHost>();
        readonly Dictionary<string, List<(AssetEntry a, AudioClip c)>> clipsByTemplate = new Dictionary<string, List<(AssetEntry, AudioClip)>>();
        readonly Dictionary<string, TemplateDef> templates = new Dictionary<string, TemplateDef>();
        readonly List<RuleDef> eventRules = new List<RuleDef>();
        readonly Dictionary<string, double> lastFire = new Dictionary<string, double>();
        readonly Dictionary<string, AssetEntry> loopAsset = new Dictionary<string, AssetEntry>();
        TransmissionModel model;
        StreamWriter log;
        float nextTx;
        double dspMinusReal;
        bool ready;

        // ------------------------------------------------------------------ instantiation (3.3.1)
        void Start()
        {
            if (listener == null) listener = FindListener();
            if (!Instantiate()) { enabled = false; foreach (var e in Errors) Debug.LogError("[SonicIntent] " + e); return; }
            SIEvents.SceneKey = Manifest.scene != null ? Manifest.scene.guid : "scene";
            SIEvents.ClearCache();
            SIEvents.AttachAdapters();
            SIEvents.OnEvent += OnEvent;
            if (writeLog) OpenLog();
            ready = true;
            Debug.Log($"[SonicIntent] AudioWorld ready: {hosts.Count} hosts, {eventRules.Count} event rules, backend={Backend.Name}, policy={policy}");
        }

        void OnDestroy() { SIEvents.OnEvent -= OnEvent; log?.Dispose(); }

        /// The enabled AudioListener's transform; falls back to Camera.main, then any camera.
        public static Transform FindListener()
        {
            var al = FindFirstObjectByType<AudioListener>();
            if (al != null && al.enabled) return al.transform;
            if (Camera.main != null) return Camera.main.transform;
            var c = FindFirstObjectByType<Camera>();
            return c != null ? c.transform : null;
        }

        public bool Instantiate()
        {
            if (Backend == null) Backend = SpatialBackends.Create(preferSteamAudio);
            var mf = Path.Combine(packageDir ?? "", "manifest.json");
            if (!File.Exists(mf)) { Errors.Add($"manifest not found: {mf}"); return false; }
            Manifest = JsonUtility.FromJson<Manifest>(File.ReadAllText(mf));
            if (Manifest.checks != null && Manifest.checks.errors.Count > 0) Errors.AddRange(Manifest.checks.errors);
            if (transmissionWeights != null) model = TransmissionModel.FromJson(transmissionWeights.text);
            else Warnings.Add("no transmission weights: loops play without band control");

            var seen = new HashSet<string>();
            foreach (var a in Manifest.assets) if (!seen.Add(a.asset_id)) Errors.Add($"duplicate asset id {a.asset_id}");
            foreach (var t in Manifest.templates) templates[t.id] = t;

            var root = new GameObject("SonicIntent AudioWorld").transform;
            root.SetParent(transform, false);
            foreach (var an in Manifest.anchors)
            {
                Transform target = null;
                if (an.type == "object")
                {
                    target = SIUtil.FindByPath(an.path);
                    if (target == null) { Errors.Add($"unresolved anchor {an.id}: {an.path}"); continue; }
                }
                var go = new GameObject(an.id);
                go.transform.SetParent(root, false);
                var h = go.AddComponent<SISourceHost>();
                h.anchorId = an.id; h.target = target; h.follow = an.follow || an.dynamic;
                h.ComputeOffset();
                if (target != null) go.transform.SetPositionAndRotation(target.TransformPoint(h.localOffset), target.rotation);
                hosts[an.id] = h;
            }

            foreach (var a in Manifest.assets)
            {
                if (!templates.ContainsKey(a.template_id)) { Errors.Add($"{a.asset_id}: unknown template {a.template_id}"); continue; }
                if (!hosts.ContainsKey(a.anchor_id)) continue; // reported above
                var clip = WavLoader.Load(Path.Combine(packageDir, a.file), a.asset_id, out var err);
                if (clip == null) { Errors.Add($"{a.asset_id}: {err}"); continue; }
                if (!clipsByTemplate.TryGetValue(a.template_id, out var list)) clipsByTemplate[a.template_id] = list = new List<(AssetEntry, AudioClip)>();
                list.Add((a, clip));
                var h = hosts[a.anchor_id];
                h.role = a.role;
                h.maxAudible = a.audibility != null && a.audibility.max_distance > 0 ? a.audibility.max_distance : 20f;
                h.minAudible = a.audibility != null ? Mathf.Max(0.1f, a.audibility.min_distance) : 0.5f;
            }
            foreach (var r in Manifest.rules)
            {
                if (!templates.TryGetValue(r.template_id, out var t)) { Errors.Add($"rule {r.id}: unknown template"); continue; }
                if (t.role == Roles.OneShot)
                {
                    if (r.type != "event" || string.IsNullOrEmpty(r.@event)) { Errors.Add($"rule {r.id}: one-shot without event hook"); continue; }
                    eventRules.Add(r);
                }
            }
            if (Errors.Count > 0) return false;

            // persistent sources: beds and loops are primed at their anchors (3.3.2)
            foreach (var kv in clipsByTemplate)
            {
                var t = templates[kv.Key];
                if (t.role == Roles.OneShot) continue;
                var (a, clip) = kv.Value[0];
                var h = hosts[a.anchor_id];
                var src = h.gameObject.AddComponent<AudioSource>();
                src.clip = clip; src.loop = true; src.playOnAwake = false; src.volume = 0f;
                if (t.role == Roles.Bed) Backend.SetupBed(src); else Backend.SetupLocal(src, h.minAudible, h.maxAudible);
                h.loopSource = src; h.baseVolume = 1f;
                loopAsset[h.anchorId] = a;
                // random start phase per anchor (stable), so identical loops do not phase-lock
                src.timeSamples = (int)(SIUtil.StableHash(h.anchorId) % (uint)Mathf.Max(1, clip.samples));
                src.Play();
            }
            return true;
        }

        // ------------------------------------------------------------------ sound state update (3.3.2)
        void Update()
        {
            if (!ready || listener == null) return;
            dspMinusReal = AudioSettings.dspTime - Time.realtimeSinceStartupAsDouble;
            float dt = Time.deltaTime;
            bool txTick = Time.time >= nextTx;
            if (txTick) nextTx = Time.time + 1f / Mathf.Max(1f, transmissionHz);
            if (!listener.TryGetComponent<Camera>(out var cam)) cam = Camera.main;
            var planes = cam != null ? GeometryUtility.CalculateFrustumPlanes(cam) : null;

            foreach (var h in hosts.Values)
            {
                h.SyncPose();
                var v = h.Velocity(dt);
                Vector3 d = h.transform.position - listener.position;
                h.distance = d.magnitude;
                h.listenerLocalDir = listener.InverseTransformDirection(d.normalized);
                h.radialVelocity = -Vector3.Dot(v, d.normalized);
                h.inRange = h.role == Roles.Bed || h.distance <= h.maxAudible;
                if (h.loopSource == null) continue;

                float gate = 1f;
                if (h.role == Roles.Loop)
                {
                    switch (policy)
                    {
                        case PlaybackPolicy.AlwaysOnRadius: gate = Hyst(h, h.distance <= radius); break;
                        case PlaybackPolicy.ViewFrustum: gate = Hyst(h, planes != null && GeometryUtility.TestPlanesAABB(planes, new Bounds(h.transform.position, Vector3.one * 0.5f))); break;
                        default: gate = 1f; break;   // SonicIntent: loop stays primed, contribution varies
                    }
                    if (policy == PlaybackPolicy.SonicIntent && model != null && txTick)
                    {
                        var ev = TransmissionFeatures.Compute(h.transform.position, listener.position, listener, h.maxAudible,
                                                              h.radialVelocity, h.target, occluderMask);
                        h.clearFraction = ev.features[6];
                        h.bandsDb = model.Predict(ev.features);
                        var g = new Vector3(TransmissionModel.DbToLinear(h.bandsDb.x), TransmissionModel.DbToLinear(h.bandsDb.y),
                                            TransmissionModel.DbToLinear(h.bandsDb.z));
                        Backend.ApplyBands(h.loopSource, g);
                        LogTx(h, ev);
                    }
                }
                // scheduled fades instead of hard starts/stops for persistent sources
                float targetVol = gate * h.baseVolume * h.bandGain;
                h.loopSource.volume = Mathf.MoveTowards(h.loopSource.volume, targetVol, dt / 0.3f);
            }
            if (txTick) LogFrame();
        }

        readonly Dictionary<SISourceHost, float> gateState = new Dictionary<SISourceHost, float>();
        float Hyst(SISourceHost h, bool want)
        {
            gateState.TryGetValue(h, out var s);
            if (want) s = Mathf.Min(1, s + hysteresis); else s = Mathf.Max(0, s - hysteresis);
            gateState[h] = s;
            return s >= 0.5f ? 1f : 0f;
        }

        // ------------------------------------------------------------------ rule engine (3.3.2)
        void OnEvent(EventToken e)
        {
            if (!ready) return;
            LogEvent(e);
            if (policy != PlaybackPolicy.SonicIntent) return;   // baselines in Task 2 do not use event records
            foreach (var r in eventRules)
            {
                if (r.@event != e.kind || r.object_id != e.objectId) continue;
                if (e.intensity < r.min_intensity) { Trace("rejected", r, e, 0, "below min intensity"); continue; }
                lastFire.TryGetValue(r.id, out var lf);
                if (e.eventTime - lf < Math.Max(0.02, r.cooldown_s)) { Trace("rejected", r, e, 0, "cooldown"); continue; }
                if (!hosts.TryGetValue(r.anchor_id, out var h)) continue;
                float dist = Vector3.Distance(e.position, listener.position);
                if (r.audibility != null && r.audibility.max_distance > 0 && dist > r.audibility.max_distance)
                { Trace("rejected", r, e, 0, "out of audible range"); continue; }
                if (!clipsByTemplate.TryGetValue(r.template_id, out var list) || list.Count == 0) continue;
                var (asset, clip) = SelectVariant(list, e, r);
                lastFire[r.id] = e.eventTime;
                Schedule(h, asset, clip, e, dist, r);
            }
        }

        (AssetEntry, AudioClip) SelectVariant(List<(AssetEntry a, AudioClip c)> list, EventToken e, RuleDef r)
        {
            // intensity-compatible variants first, then a stable seed over the event
            float best = float.MaxValue; var cands = new List<int>();
            for (int i = 0; i < list.Count; i++)
            {
                float d = Mathf.Abs(list[i].a.intensity - e.intensity);
                if (d < best - 0.1f) { best = d; cands.Clear(); }
                if (d <= best + 0.1f) cands.Add(i);
            }
            uint seed = SIUtil.StableHash($"{r.id}:{e.eventTime:F3}");
            var k = cands[(int)(seed % (uint)cands.Count)];
            return list[k];
        }

        // ------------------------------------------------------------------ scheduling (3.3.4)
        void Schedule(SISourceHost h, AssetEntry a, AudioClip clip, EventToken e, float dist, RuleDef r)
        {
            var voice = h.GetVoice(Backend);
            voice.transform.position = h.follow ? h.transform.position : e.position;
            voice.clip = clip;
            double prop = propagationDelay ? dist / 343.0 : 0.0;
            double targetAudibleDsp = e.eventTime + dspMinusReal + prop + deviceAvCorrection;
            double startDsp = targetAudibleDsp - a.onset_offset_s;
            double nowDsp = AudioSettings.dspTime;
            double earliest = nowDsp + guardInterval;
            if (startDsp >= earliest)
            {
                voice.timeSamples = 0;
                voice.PlayScheduled(startDsp);
                Trace("accepted", r, e, 0, $"lead={(e.eventTime - e.reportTime):F3}s");
                return;
            }
            double late = earliest - startDsp;   // how much of the clip would already have elapsed
            switch (latePolicy)
            {
                case LatePolicy.SkipToTransient:
                    if (late <= a.onset_offset_s)
                    {   // skip leading material, alignment still feasible
                        voice.timeSamples = Mathf.Clamp((int)(late * clip.frequency), 0, clip.samples - 1);
                        voice.PlayScheduled(earliest);
                        Trace("skipped", r, e, 0, $"skipped {late:F3}s of pre-onset");
                    }
                    else
                    {   // start at the transient, residual lateness remains
                        voice.timeSamples = Mathf.Clamp((int)(a.onset_offset_s * clip.frequency), 0, clip.samples - 1);
                        voice.PlayScheduled(earliest);
                        Trace("late", r, e, late - a.onset_offset_s, "started at transient");
                    }
                    break;
                case LatePolicy.PlayFromStart:
                    voice.timeSamples = 0; voice.PlayScheduled(earliest);
                    Trace("late", r, e, late, "from start");
                    break;
                default:
                    Trace("dropped", r, e, late, "late-event policy drop");
                    break;
            }
        }

        // ------------------------------------------------------------------ logs (outside the playback path)
        void OpenLog()
        {
            var dir = Path.Combine(Application.persistentDataPath, "SonicIntentLogs");
            Directory.CreateDirectory(dir);
            var path = Path.Combine(dir, $"run_{DateTime.Now:yyyyMMdd_HHmmss}_{policy}.jsonl");
            log = new StreamWriter(path) { AutoFlush = false };
            Debug.Log("[SonicIntent] log: " + path);
        }

        void Trace(string status, RuleDef r, EventToken e, double residual, string note)
        {
            log?.WriteLine($"{{\"type\":\"sched\",\"t\":{Time.realtimeSinceStartupAsDouble:F4},\"status\":\"{status}\",\"rule\":\"{r.id}\",\"event\":\"{e.kind}\",\"obj\":\"{Esc(e.objectId)}\",\"event_time\":{e.eventTime:F4},\"lead\":{e.eventTime - e.reportTime:F4},\"residual\":{residual:F4},\"note\":\"{Esc(note)}\"}}");
        }

        void LogEvent(EventToken e) => log?.WriteLine($"{{\"type\":\"event\",\"t\":{e.reportTime:F4},\"kind\":\"{e.kind}\",\"obj\":\"{Esc(e.objectId)}\",\"other\":\"{Esc(e.otherId)}\",\"intensity\":{e.intensity:F3},\"event_time\":{e.eventTime:F4}}}");

        void LogTx(SISourceHost h, CorridorEvidence ev)
        {
            if (log == null) return;
            log.WriteLine($"{{\"type\":\"tx\",\"t\":{Time.realtimeSinceStartupAsDouble:F4},\"anchor\":\"{h.anchorId}\",\"f\":[{string.Join(",", Array.ConvertAll(ev.features, x => x.ToString("F4", System.Globalization.CultureInfo.InvariantCulture)))}],\"rayT\":[{ev.rayT.x:F5},{ev.rayT.y:F5},{ev.rayT.z:F5}],\"db\":[{h.bandsDb.x:F2},{h.bandsDb.y:F2},{h.bandsDb.z:F2}],\"aud\":{h.bandsDb.w:F3}}}");
        }

        void LogFrame()
        {
            if (log == null) return;
            var sb = new System.Text.StringBuilder();
            sb.Append($"{{\"type\":\"frame\",\"t\":{Time.realtimeSinceStartupAsDouble:F4},\"listener\":[{listener.position.x:F3},{listener.position.y:F3},{listener.position.z:F3}],\"fwd\":[{listener.forward.x:F3},{listener.forward.y:F3},{listener.forward.z:F3}],\"active\":[");
            bool first = true;
            foreach (var h in hosts.Values)
            {
                bool active = (h.loopSource != null && h.loopSource.volume > 0.05f && h.inRange) || AnyVoicePlaying(h);
                if (!active || h.role == Roles.Bed) continue;
                if (!first) sb.Append(','); first = false;
                var p = h.transform.position;
                sb.Append($"{{\"anchor\":\"{h.anchorId}\",\"role\":\"{h.role}\",\"p\":[{p.x:F3},{p.y:F3},{p.z:F3}]}}");
            }
            sb.Append("]}");
            log.WriteLine(sb.ToString());
        }

        static bool AnyVoicePlaying(SISourceHost h)
        {
            foreach (Transform c in h.transform) { var s = c.GetComponent<AudioSource>(); if (s != null && s.isPlaying) return true; }
            return false;
        }

        static string Esc(string s) => (s ?? "").Replace("\\", "\\\\").Replace("\"", "\\\"");

        void LateUpdate() { if (log != null && Time.frameCount % 30 == 0) log.Flush(); }
    }
}
