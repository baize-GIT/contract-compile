// Paper Sec. 3.3.3: five rays sample the source-listener corridor at 10 Hz.
// Corridor radius 0.35 m, at most 12 accepted hits per ray, max distance 120 m.
// Explicit acoustic annotations (SIAcousticMaterial) take precedence over name-based priors.
// Ray-level transmission priors are averaged in amplitude space.
using System.Collections.Generic;
using UnityEngine;

namespace SonicIntent
{
    /// Optional explicit annotation (overrides name-based material priors).
    public class SIAcousticMaterial : MonoBehaviour
    {
        public Vector3 transmission = new Vector3(0.1f, 0.05f, 0.03f);   // low/mid/high linear, per surface
    }

    public struct CorridorEvidence
    {
        public float[] features;     // 12, order documented in transmission.py
        public Vector3 rayT;         // amplitude-averaged per-band transmission prior
    }

    public static class TransmissionFeatures
    {
        public const int Rays = 5, MaxHits = 12;
        public const float Radius = 0.35f, MaxDistance = 120f;
        static readonly RaycastHit[] s_hits = new RaycastHit[MaxHits];

        // Steam Audio 4.8.1 default material transmission (low, mid, high)
        static readonly (string key, Vector3 t)[] Priors =
        {
            ("glass", new Vector3(0.06f, 0.044f, 0.011f)), ("ceramic", new Vector3(0.06f, 0.044f, 0.011f)),
            ("tile", new Vector3(0.06f, 0.044f, 0.011f)), ("concrete", new Vector3(0.015f, 0.002f, 0.001f)),
            ("carpet", new Vector3(0.02f, 0.005f, 0.003f)), ("fabric", new Vector3(0.02f, 0.005f, 0.003f)),
            ("wood", new Vector3(0.07f, 0.014f, 0.005f)), ("rock", new Vector3(0.015f, 0.002f, 0.001f)),
            ("stone", new Vector3(0.015f, 0.002f, 0.001f)), ("plaster", new Vector3(0.056f, 0.056f, 0.004f)),
            ("wall", new Vector3(0.056f, 0.056f, 0.004f)), ("gravel", new Vector3(0.031f, 0.012f, 0.008f)),
            ("metal", new Vector3(0.2f, 0.025f, 0.01f)), ("steel", new Vector3(0.2f, 0.025f, 0.01f)),
            ("brick", new Vector3(0.015f, 0.015f, 0.015f)),
        };
        static readonly Vector3 DefaultT = new Vector3(0.1f, 0.05f, 0.03f);
        static readonly Dictionary<Collider, (Vector3 t, string mat)> s_matCache = new Dictionary<Collider, (Vector3, string)>();

        static (Vector3 t, string mat) MaterialOf(Collider c)
        {
            if (s_matCache.TryGetValue(c, out var r)) return r;
            var ann = c.GetComponentInParent<SIAcousticMaterial>();
            if (ann != null) r = (ann.transmission, "annotated:" + ann.GetInstanceID());
            else
            {
                string n = c.name.ToLowerInvariant();
                var rend = c.GetComponent<Renderer>();
                if (rend != null && rend.sharedMaterial != null) n += " " + rend.sharedMaterial.name.ToLowerInvariant();
                r = (DefaultT, "default");
                foreach (var p in Priors) if (n.Contains(p.key)) { r = (p.t, p.key); break; }
            }
            s_matCache[c] = r;
            return r;
        }

        public static void ClearCache() => s_matCache.Clear();

        public static CorridorEvidence Compute(Vector3 src, Vector3 lis, Transform listener, float maxAudible,
                                               float radialVelocity, Transform ignoreSource, int layerMask)
        {
            var f = new float[12];
            Vector3 d = src - lis;
            float dist = d.magnitude;
            Vector3 dir = dist > 1e-4f ? d / dist : Vector3.forward;
            Vector3 local = listener != null ? listener.InverseTransformDirection(dir) : dir;
            f[0] = dist / Mathf.Max(0.1f, maxAudible);
            f[1] = radialVelocity;
            f[2] = local.x; f[3] = local.y; f[4] = local.z;

            // corridor offsets: centre + 4 points on a ring of radius 0.35 m perpendicular to the path
            Vector3 up = Mathf.Abs(Vector3.Dot(dir, Vector3.up)) > 0.95f ? Vector3.right : Vector3.up;
            Vector3 u = Vector3.Cross(dir, up).normalized, v = Vector3.Cross(dir, u);
            Vector3[] off = { Vector3.zero, u * Radius, -u * Radius, v * Radius, -v * Radius };

            int clear = 0, totalHits = 0, dynHits = 0; float firstHit = 1f, thickSum = 0; int thickN = 0;
            var mats = new HashSet<string>(); int saturated = 0;
            Vector3 tSum = Vector3.zero;
            float len = Mathf.Min(dist, MaxDistance);
            for (int r = 0; r < Rays; r++)
            {
                Vector3 o = lis + off[r];
                Vector3 rd = (src + off[r]) - o; float rl = Mathf.Min(rd.magnitude, MaxDistance);
                int n = Physics.RaycastNonAlloc(o, rd.normalized, s_hits, rl, layerMask, QueryTriggerInteraction.Ignore);
                Vector3 tRay = Vector3.one; int accepted = 0;
                System.Array.Sort(s_hits, 0, n, Comparer<RaycastHit>.Create((a, b) => a.distance.CompareTo(b.distance)));
                for (int i = 0; i < n; i++)
                {
                    var c = s_hits[i].collider;
                    if (ignoreSource != null && c.transform.IsChildOf(ignoreSource)) continue;
                    accepted++;
                    if (accepted == 1) firstHit = Mathf.Min(firstHit, s_hits[i].distance / Mathf.Max(1e-3f, len));
                    var (mt, mk) = MaterialOf(c); mats.Add(mk);
                    tRay = Vector3.Scale(tRay, mt);
                    if (c.attachedRigidbody != null && !c.attachedRigidbody.isKinematic) dynHits++;
                    // thickness: cast back from the far side to find the exit point
                    Vector3 far = s_hits[i].point + rd.normalized * 3f;
                    if (c.Raycast(new Ray(far, -rd.normalized), out var back, 3f))
                    { thickSum += Vector3.Distance(s_hits[i].point, back.point); thickN++; }
                }
                if (accepted == 0) clear++;
                if (n >= MaxHits) saturated++;
                totalHits += accepted;
                tSum += tRay;
            }
            f[5] = Physics.Linecast(lis, src, out var los, layerMask, QueryTriggerInteraction.Ignore) &&
                   !(ignoreSource != null && los.collider.transform.IsChildOf(ignoreSource)) ? 0f : 1f;
            f[6] = clear / (float)Rays;
            f[7] = totalHits / (float)(Rays * MaxHits);
            f[8] = dynHits / (float)(Rays * MaxHits);
            f[9] = firstHit;
            f[10] = thickN > 0 ? thickSum / thickN : 0f;
            f[11] = 0.5f * (saturated / (float)Rays) + 0.5f * Mathf.Min(1f, mats.Count / 11f);
            return new CorridorEvidence { features = f, rayT = tSum / Rays };
        }
    }
}
