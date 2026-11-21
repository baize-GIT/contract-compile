// Toolkit window (paper Fig. 5): setup -> scan + capture -> preview -> (Python Stage I) -> import + deploy -> Play.
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

namespace SonicIntent.EditorTools
{
    public class SonicIntentWindow : EditorWindow
    {
        const string PrefCapture = "SonicIntent.CaptureDir", PrefPending = "SonicIntent.PendingPreview",
                     PrefDuration = "SonicIntent.PreviewDuration", PrefPkg = "SonicIntent.PackageZip";
        string captureDir; float previewDuration = 30f; string packageZip; Vector2 scroll; string status = "";

        [MenuItem("Tools/SonicIntent")]
        static void Open() => GetWindow<SonicIntentWindow>("SonicIntent");

        void OnEnable()
        {
            captureDir = EditorPrefs.GetString(PrefCapture, Path.GetFullPath(Path.Combine(Application.dataPath, "..", "SonicIntentCapture")));
            previewDuration = EditorPrefs.GetFloat(PrefDuration, 30f);
            packageZip = EditorPrefs.GetString(PrefPkg, "");
        }

        void OnGUI()
        {
            scroll = EditorGUILayout.BeginScrollView(scroll);
            EditorGUILayout.LabelField("① Setup", EditorStyles.boldLabel);
            if (GUILayout.Button("Apply default spatial-audio configuration")) ApplyAudioConfig();

            EditorGUILayout.Space();
            EditorGUILayout.LabelField("② Scan + capture (Stage I input)", EditorStyles.boldLabel);
            captureDir = EditorGUILayout.TextField("Capture folder", captureDir);
            previewDuration = EditorGUILayout.FloatField("Preview seconds", previewDuration);
            if (GUILayout.Button("Scan scene and capture stills")) { Save(); ScanAndCapture(); }
            if (GUILayout.Button("Run preview (enters Play Mode)")) { Save(); StartPreview(); }
            if (GUILayout.Button("Assemble bundle.json")) { Save(); AssembleBundle(captureDir); }
            EditorGUILayout.HelpBox("Then run Stage I in Python:\n  python -m sonicintent.pipeline \"" + captureDir + "\" --planner rule", MessageType.Info);

            EditorGUILayout.Space();
            EditorGUILayout.LabelField("③ Import + deploy AudioWorld", EditorStyles.boldLabel);
            packageZip = EditorGUILayout.TextField("Package ZIP", packageZip);
            if (GUILayout.Button("Browse…")) { var p = EditorUtility.OpenFilePanel("AudioWorld package", captureDir, "zip"); if (!string.IsNullOrEmpty(p)) packageZip = p; }
            if (GUILayout.Button("Import and deploy to scene")) { Save(); status = AudioWorldImporter.ImportAndDeploy(packageZip); }

            if (!string.IsNullOrEmpty(status)) EditorGUILayout.HelpBox(status, MessageType.None);
            EditorGUILayout.EndScrollView();
        }

        void Save()
        {
            EditorPrefs.SetString(PrefCapture, captureDir); EditorPrefs.SetFloat(PrefDuration, previewDuration);
            EditorPrefs.SetString(PrefPkg, packageZip ?? "");
        }

        // ------------------------------------------------------------------ ①
        static void ApplyAudioConfig()
        {
            var cfg = AudioSettings.GetConfiguration();
            cfg.sampleRate = 48000; cfg.dspBufferSize = 512; cfg.speakerMode = AudioSpeakerMode.Stereo;
            AudioSettings.Reset(cfg);
            var steam = AudioSettings.GetSpatializerPluginNames().FirstOrDefault(n => n.Contains("Steam"));
            if (steam != null) AudioSettings.SetSpatializerPluginName(steam);
            Debug.Log($"[SonicIntent] audio: 48 kHz, 512 buffer, spatializer={(steam ?? "none (Steam Audio not installed)")}");
        }

        // ------------------------------------------------------------------ ②
        void ScanAndCapture()
        {
            Directory.CreateDirectory(captureDir);
            var b = SceneScanner.Scan(out var byId);
            EditorUtility.DisplayProgressBar("SonicIntent", "Capturing stills…", 0.5f);
            try { SceneScanner.CaptureStills(b, byId, captureDir); }
            finally { EditorUtility.ClearProgressBar(); }
            File.WriteAllText(Path.Combine(captureDir, "scan.json"), JsonUtility.ToJson(b, true));
            status = $"Scanned {b.objects.Count} objects, {b.relations.Count} relations, {b.observations.Count} stills.\n" +
                     $"Objects with supported callbacks: {b.objects.Count(o => o.callbacks.Count > 0)}";
            Debug.Log("[SonicIntent] " + status);
        }

        void StartPreview()
        {
            if (!File.Exists(Path.Combine(captureDir, "scan.json"))) ScanAndCapture();
            EditorPrefs.SetBool(PrefPending, true);
            EditorApplication.isPlaying = true;
        }

        [InitializeOnLoadMethod]
        static void Hook()
        {
            EditorApplication.playModeStateChanged += s =>
            {
                if (!EditorPrefs.GetBool(PrefPending, false)) return;
                var dir = EditorPrefs.GetString(PrefCapture, "");
                if (s == PlayModeStateChange.EnteredPlayMode)
                {
                    var go = new GameObject("SonicIntentPreview");
                    var rec = go.AddComponent<PreviewRecorder>();
                    rec.outputDir = dir; rec.duration = EditorPrefs.GetFloat(PrefDuration, 30f);
                }
                else if (s == PlayModeStateChange.EnteredEditMode)
                {
                    EditorPrefs.SetBool(PrefPending, false);
                    if (File.Exists(Path.Combine(dir, "preview_log.json"))) AssembleBundle(dir);
                }
            };
        }

        /// B_s = (O_s, R_s, L_s, V_s): merges scan.json with the preview log, adds contact relations.
        public static void AssembleBundle(string dir)
        {
            var scanPath = Path.Combine(dir, "scan.json");
            if (!File.Exists(scanPath)) { Debug.LogError("[SonicIntent] scan.json missing; scan first"); return; }
            var b = JsonUtility.FromJson<Bundle>(File.ReadAllText(scanPath));
            var logPath = Path.Combine(dir, "preview_log.json");
            if (File.Exists(logPath)) b.log = JsonUtility.FromJson<LogRec>(File.ReadAllText(logPath));
            var frPath = Path.Combine(dir, "preview_frames.json");
            if (File.Exists(frPath)) b.frames = JsonUtility.FromJson<FramesRec>(File.ReadAllText(frPath));
            var mvPath = Path.Combine(dir, "preview_moved.json");
            var moved = File.Exists(mvPath) ? new HashSet<string>(JsonUtility.FromJson<StringList>(File.ReadAllText(mvPath)).items) : new HashSet<string>();
            var ids = new HashSet<string>(b.objects.Select(o => o.id));
            foreach (var o in b.objects) if (moved.Contains(o.id)) o.dynamic = true;
            foreach (var e in b.log.events)
                if (e.kind == "collision" && ids.Contains(e.a) && ids.Contains(e.b))
                    b.relations.Add(new RelationRec { type = "contact", a = e.a, b = e.b, value = e.intensity, t = e.t });
            int unknown = b.log.events.Count(e => !ids.Contains(e.a));
            File.WriteAllText(Path.Combine(dir, "bundle.json"), JsonUtility.ToJson(b, true));
            Debug.Log($"[SonicIntent] bundle.json: {b.objects.Count} objects, {b.log.events.Count} events " +
                      $"({string.Join(", ", b.log.events.GroupBy(e => e.kind).Select(g => g.Key + "=" + g.Count()))}), " +
                      $"{b.log.samples.Count} pose samples, {b.frames.items.Count} frames" +
                      (unknown > 0 ? $"; {unknown} events from objects outside the scan" : ""));
        }
    }
}
