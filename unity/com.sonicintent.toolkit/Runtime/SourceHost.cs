// An independent audio host identified by an anchor ID (paper Sec. 3.3.1). Static hosts keep their
// initial pose; dynamic hosts follow their scene object. One host can play several one-shot voices.
using System.Collections.Generic;
using UnityEngine;

namespace SonicIntent
{
    [AddComponentMenu("")]
    public class SISourceHost : MonoBehaviour
    {
        public string anchorId;
        public string role;
        public Transform target;              // null for virtual anchors
        public bool follow;
        public float baseVolume = 1f;
        [System.NonSerialized] public float bandGain = 1f;   // used only by the Unity fallback backend
        public float maxAudible = 20f;
        public float minAudible = 0.5f;

        // state refreshed by SoundStateUpdate (paper Sec. 3.3.2)
        [System.NonSerialized] public float distance, radialVelocity, clearFraction = 1f;
        [System.NonSerialized] public Vector3 listenerLocalDir;
        [System.NonSerialized] public Vector4 bandsDb;      // last network output
        [System.NonSerialized] public bool inRange;

        public AudioSource loopSource;        // beds / loops
        readonly List<AudioSource> voices = new List<AudioSource>();
        Vector3 m_prevPos; bool m_hasPrev;

        public AudioSource GetVoice(ISpatialBackend backend)
        {
            foreach (var v in voices) if (!v.isPlaying) return v;
            if (voices.Count >= 4) return voices[0];   // polyphony limit per anchor
            var go = new GameObject($"voice{voices.Count}");
            go.transform.SetParent(transform, false);
            var src = go.AddComponent<AudioSource>();
            src.playOnAwake = false;
            backend.SetupLocal(src, minAudible, maxAudible);
            voices.Add(src);
            return src;
        }

        /// Emission point in the target's local space (renderer bounds centre), so that a character or
        /// appliance whose pivot sits on the floor emits from its body, not from the floor.
        public Vector3 localOffset;

        public void ComputeOffset()
        {
            if (target == null) return;
            var rs = target.GetComponentsInChildren<Renderer>();
            if (rs.Length == 0) { localOffset = Vector3.zero; return; }
            var b = rs[0].bounds;
            foreach (var r in rs) b.Encapsulate(r.bounds);
            localOffset = target.InverseTransformPoint(b.center);
        }

        public void SyncPose()
        {
            if (target != null && follow) transform.SetPositionAndRotation(target.TransformPoint(localOffset), target.rotation);
        }

        public Vector3 Velocity(float dt)
        {
            var p = transform.position;
            var v = m_hasPrev && dt > 0 ? (p - m_prevPos) / dt : Vector3.zero;
            m_prevPos = p; m_hasPrev = true;
            return v;
        }
    }
}
