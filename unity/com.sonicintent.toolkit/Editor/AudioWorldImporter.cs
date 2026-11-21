// Paper Sec. 3.3.1: validate the package, then deploy on a protected scene copy.
using System.IO;
using System.IO.Compression;
using System.Linq;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

namespace SonicIntent.EditorTools
{
    public static class AudioWorldImporter
    {
        public static string ImportAndDeploy(string zip)
        {
            if (string.IsNullOrEmpty(zip) || !File.Exists(zip)) return "Package ZIP not found.";
            var scene = EditorSceneManager.GetActiveScene();
            if (string.IsNullOrEmpty(scene.path)) return "Save the scene first.";

            var pkgName = Path.GetFileNameWithoutExtension(zip);
            var target = Path.GetFullPath(Path.Combine(Application.dataPath, "..", "SonicIntentPackages", pkgName));
            if (Directory.Exists(target)) Directory.Delete(target, true);
            ZipFile.ExtractToDirectory(zip, target);

            var m = JsonUtility.FromJson<Manifest>(File.ReadAllText(Path.Combine(target, "manifest.json")));
            var errs = Validate(m, target);
            if (errs.Length > 0) { foreach (var e in errs) Debug.LogError("[SonicIntent] " + e); return "Validation failed:\n" + string.Join("\n", errs); }

            // protected copy: <scene>_SonicIntent.unity, the original stays untouched
            var copyPath = Path.Combine(Path.GetDirectoryName(scene.path), scene.name + "_SonicIntent.unity").Replace('\\', '/');
            EditorSceneManager.SaveScene(scene);
            AssetDatabase.CopyAsset(scene.path, copyPath);
            var copy = EditorSceneManager.OpenScene(copyPath, OpenSceneMode.Single);

            foreach (var old in Object.FindObjectsByType<AudioWorldRuntime>(FindObjectsInactive.Include, FindObjectsSortMode.None)) Object.DestroyImmediate(old.gameObject);
            var go = new GameObject("SonicIntent");
            var rt = go.AddComponent<AudioWorldRuntime>();
            rt.packageDir = target;
            rt.transmissionWeights = AssetDatabase.FindAssets("transmission_mlp t:TextAsset")
                .Select(g => AssetDatabase.LoadAssetAtPath<TextAsset>(AssetDatabase.GUIDToAssetPath(g))).FirstOrDefault();
            rt.listener = AudioWorldRuntime.FindListener();
            EditorSceneManager.MarkSceneDirty(copy);
            EditorSceneManager.SaveScene(copy);
            var roles = m.assets.GroupBy(a => a.role).Select(g => $"{g.Key}={g.Count()}");
            return $"Deployed {m.assets.Count} assets ({string.Join(", ", roles)}) to {copyPath}.\n" +
                   $"Transmission weights: {(rt.transmissionWeights ? rt.transmissionWeights.name : "none")}. Press Play to preview.";
        }

        public static string[] Validate(Manifest m, string dir)
        {
            var e = new System.Collections.Generic.List<string>();
            if (m == null || m.schema != "sonicintent.audioworld/1") { e.Add("unknown manifest schema"); return e.ToArray(); }
            if (m.checks != null) e.AddRange(m.checks.errors);
            foreach (var g in m.assets.GroupBy(a => a.asset_id).Where(g => g.Count() > 1)) e.Add("duplicate asset id " + g.Key);
            var anchors = m.anchors.ToDictionary(a => a.id);
            var tpl = m.templates.ToDictionary(t => t.id);
            foreach (var a in m.assets)
            {
                if (!File.Exists(Path.Combine(dir, a.file))) e.Add($"{a.asset_id}: missing {a.file}");
                if (!tpl.ContainsKey(a.template_id)) e.Add($"{a.asset_id}: unknown template");
                if (!anchors.TryGetValue(a.anchor_id, out var an)) { e.Add($"{a.asset_id}: unknown anchor"); continue; }
                if (an.type != "virtual" && SIUtil.FindByPath(an.path) == null) e.Add($"{a.asset_id}: unresolved anchor path {an.path}");
                if (a.role == Roles.OneShot && !m.rules.Any(r => r.template_id == a.template_id && r.type == "event"))
                    e.Add($"{a.asset_id}: one-shot without event rule");
            }
            return e.Distinct().ToArray();
        }
    }
}
