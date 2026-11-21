// Command-line entry points so Stage I capture can run without the editor UI:
//   Unity.exe -batchmode -quit -projectPath <p> -executeMethod SonicIntent.EditorTools.BatchCapture.Run
//             -siScene <Assets/...unity> -siOut <dir> [-siSeconds 20]
// Batch mode cannot enter Play Mode, so the preview is an edit-mode simulation: Animators are
// sampled with Animator.Update, physics with Physics.Simulate, and animation-phase / collision
// tokens are produced the same way the runtime adapters produce them.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

namespace SonicIntent.EditorTools
{
    public static class BatchCapture
    {
        static string Arg(string name, string def = null)
        {
            var a = Environment.GetCommandLineArgs();
            int i = Array.IndexOf(a, name);
            return i >= 0 && i + 1 < a.Length ? a[i + 1] : def;
        }

        public static void Run()
        {
            var scenePath = Arg("-siScene");
            var outDir = Arg("-siOut");
            float seconds = float.Parse(Arg("-siSeconds", "20"), System.Globalization.CultureInfo.InvariantCulture);
            int maxStills = int.Parse(Arg("-siMaxStills", "40"));
            EditorSceneManager.OpenScene(scenePath, OpenSceneMode.Single);
            Directory.CreateDirectory(outDir);

            var b = SceneScanner.Scan(out var byId);
            SceneScanner.CaptureStills(b, byId, outDir, maxStills);
            File.WriteAllText(Path.Combine(outDir, "scan.json"), JsonUtility.ToJson(b, true));
            Debug.Log($"[SonicIntent] scan: {b.objects.Count} objects, {b.relations.Count} relations, {b.observations.Count} stills, " +
                      $"{b.objects.Count(o => o.callbacks.Count > 0)} with callbacks, {b.objects.Count(o => o.animation.Count > 0)} animated");

            SimulatePreview(outDir, seconds);
            SonicIntentWindow.AssembleBundle(outDir);
        }

        static void SimulatePreview(string outDir, float seconds, float hz = 10f, float step = 0.02f)
        {
            var log = new LogRec { sample_hz = hz };
            var frames = new FramesRec { fps = hz };
            var frameDir = Path.Combine(outDir, "frames");
            Directory.CreateDirectory(frameDir);
            var lt = AudioWorldRuntime.FindListener();
            var cam = lt != null ? lt.GetComponent<Camera>() : null;
            RenderTexture rt = null; Texture2D tex = null;
            if (cam != null) { rt = new RenderTexture(384, 216, 24); tex = new Texture2D(384, 216, TextureFormat.RGB24, false); }

            var animators = UnityEngine.Object.FindObjectsByType<Animator>(FindObjectsInactive.Exclude, FindObjectsSortMode.None)
                                             .Where(a => a.runtimeAnimatorController != null).ToArray();
            var rbs = UnityEngine.Object.FindObjectsByType<Rigidbody>(FindObjectsInactive.Exclude, FindObjectsSortMode.None);
            var tracked = new HashSet<Transform>(animators.Select(a => a.transform).Concat(rbs.Select(r => r.transform)));
            var last = tracked.ToDictionary(t => t, t => t.position);
            var lastLoop = animators.ToDictionary(a => a, a => -1);
            foreach (var a in animators) { a.Rebind(); a.Update(0f); }

            var prevMode = Physics.simulationMode;
            Physics.simulationMode = SimulationMode.Script;
            float t = 0f, nextSample = 0f;
            try
            {
                while (t < seconds)
                {
                    foreach (var a in animators) a.Update(step);
                    if (rbs.Length > 0) Physics.Simulate(step);
                    t += step;
                    // animation phase 0 of each loop (same rule as SIAnimationPhaseAdapter)
                    foreach (var a in animators)
                    {
                        var st = a.GetCurrentAnimatorStateInfo(0);
                        int loop = Mathf.FloorToInt(st.normalizedTime);
                        if (loop != lastLoop[a])
                        {
                            lastLoop[a] = loop;
                            log.events.Add(new EventRec { t = t, kind = "animation_phase", a = SIEvents.IdOf(a.transform), intensity = 0.6f,
                                                          p = a.transform.position, detail = $"loop={loop} len={st.length:F2}" });
                        }
                    }
                    if (t < nextSample) continue;
                    nextSample = t + 1f / hz;
                    foreach (var tr in tracked)
                    {
                        var d = tr.position - last[tr];
                        if (d.magnitude > 0.005f)
                            log.samples.Add(new PoseSample { t = t, id = SIEvents.IdOf(tr), p = tr.position, v = d * hz });
                        last[tr] = tr.position;
                    }
                    if (cam != null)
                    {
                        cam.targetTexture = rt; cam.Render(); cam.targetTexture = null;
                        var prev = RenderTexture.active; RenderTexture.active = rt;
                        tex.ReadPixels(new Rect(0, 0, rt.width, rt.height), 0, 0); tex.Apply(); RenderTexture.active = prev;
                        string f = $"f{frames.items.Count:000000}.png";
                        File.WriteAllBytes(Path.Combine(frameDir, f), tex.EncodeToPNG());
                        frames.items.Add(new FrameRec { t = t, file = f, camera = PreviewRecorder.CamRec(cam),
                                                        visible = PreviewRecorder.VisibleIds(cam, new Vector2Int(24, 14)) });
                    }
                }
            }
            finally
            {
                Physics.simulationMode = prevMode;
                if (rt != null) rt.Release();
            }
            log.duration = t;
            File.WriteAllText(Path.Combine(outDir, "preview_log.json"), JsonUtility.ToJson(log));
            File.WriteAllText(Path.Combine(outDir, "preview_frames.json"), JsonUtility.ToJson(frames));
            File.WriteAllText(Path.Combine(outDir, "preview_moved.json"),
                              JsonUtility.ToJson(new StringList { items = tracked.Where(x => log.samples.Any(s => s.id == SIEvents.IdOf(x))).Select(x => SIEvents.IdOf(x)).ToList() }));
            Debug.Log($"[SonicIntent] simulated preview {t:F1}s: {animators.Length} animators, {rbs.Length} rigidbodies, " +
                      $"{log.events.Count} events, {log.samples.Count} pose samples, {frames.items.Count} frames");
        }
    }
}
