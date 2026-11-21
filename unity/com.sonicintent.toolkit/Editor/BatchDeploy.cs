// Command-line deploy + validation:
//   Unity.exe -batchmode -quit -projectPath <p> -executeMethod SonicIntent.EditorTools.BatchDeploy.Run
//             -siScene <Assets/...unity> -siZip <AudioWorld.zip>
using System;
using System.Linq;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

namespace SonicIntent.EditorTools
{
    public static class BatchDeploy
    {
        static string Arg(string n) { var a = Environment.GetCommandLineArgs(); int i = Array.IndexOf(a, n); return i >= 0 && i + 1 < a.Length ? a[i + 1] : null; }

        public static void Run()
        {
            EditorSceneManager.OpenScene(Arg("-siScene"), OpenSceneMode.Single);
            var msg = AudioWorldImporter.ImportAndDeploy(Arg("-siZip"));
            Debug.Log("[SonicIntent] deploy: " + msg);
            var rt = UnityEngine.Object.FindFirstObjectByType<AudioWorldRuntime>();
            if (rt == null) { EditorApplication.Exit(2); return; }
            bool ok = rt.Instantiate();
            Debug.Log($"[SonicIntent] instantiate ok={ok} backend={rt.Backend.Name} errors=[{string.Join("; ", rt.Errors)}] warnings=[{string.Join("; ", rt.Warnings)}]");
            var listener = rt.listener;
            foreach (var h in UnityEngine.Object.FindObjectsByType<SISourceHost>(FindObjectsSortMode.None).OrderBy(h => h.anchorId))
            {
                string tx = "";
                if (h.role == Roles.Loop && listener != null && rt.transmissionWeights != null)
                {
                    var m = TransmissionModel.FromJson(rt.transmissionWeights.text);
                    var ev = TransmissionFeatures.Compute(h.transform.position, listener.position, listener, h.maxAudible, 0, h.target, ~0);
                    var y = m.Predict(ev.features);
                    tx = $" dist={Vector3.Distance(h.transform.position, listener.position):F1}m clear={ev.features[6]:F1} bands=({y.x:F0},{y.y:F0},{y.z:F0})dB aud={y.w:F2}";
                }
                Debug.Log($"[SonicIntent] host {h.anchorId,-38} {h.role,-5} -> {(h.target ? SIUtil.HierarchyPath(h.target) : "virtual")}{tx}");
            }
            // Instantiate() created hosts in the edit-mode scene for this check only; do not save them.
            EditorSceneManager.OpenScene(EditorSceneManager.GetActiveScene().path, OpenSceneMode.Single);
            EditorApplication.Exit(ok ? 0 : 3);
        }
    }
}
