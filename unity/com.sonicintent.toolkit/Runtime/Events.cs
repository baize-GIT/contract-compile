// Paper Sec. 3.3.2: collision, trigger and animation-phase adapters translate supported callbacks
// into event tokens. The same adapters feed the preview recorder (Sec. 3.2.1, temporal log L_s).
using System;
using System.Collections.Generic;
using UnityEngine;

namespace SonicIntent
{
    public struct EventToken
    {
        public string kind;        // collision | trigger | animation_phase
        public string objectId;
        public string otherId;
        public Transform source;
        public Vector3 position;
        public float intensity;    // 0..1
        public double eventTime;   // Time.realtimeSinceStartupAsDouble at which the event is (or will be) heard
        public double reportTime;  // when the adapter reported it (eventTime - reportTime = advance notice)
        public string detail;
    }

    public static class SIEvents
    {
        public static event Action<EventToken> OnEvent;
        public static float CollisionFullScaleSpeed = 6f;   // m/s mapped to intensity 1
        static readonly Dictionary<Transform, string> s_ids = new Dictionary<Transform, string>();
        public static string SceneKey = "scene";

        public static string IdOf(Transform t)
        {
            if (t == null) return "";
            if (!s_ids.TryGetValue(t, out var id)) { id = SIUtil.ObjectId(SceneKey, t); s_ids[t] = id; }
            return id;
        }

        public static void ClearCache() => s_ids.Clear();
        public static void Raise(EventToken e) => OnEvent?.Invoke(e);

        /// Adds adapters to every collider / animator in the active scene.
        public static void AttachAdapters()
        {
            foreach (var c in UnityEngine.Object.FindObjectsByType<Collider>(FindObjectsInactive.Exclude, FindObjectsSortMode.None))
                if (!c.TryGetComponent<SICollisionAdapter>(out _)) c.gameObject.AddComponent<SICollisionAdapter>();
            foreach (var a in UnityEngine.Object.FindObjectsByType<Animator>(FindObjectsInactive.Exclude, FindObjectsSortMode.None))
                if (!a.TryGetComponent<SIAnimationPhaseAdapter>(out _)) a.gameObject.AddComponent<SIAnimationPhaseAdapter>();
        }
    }

    [DisallowMultipleComponent, AddComponentMenu("")]
    public class SICollisionAdapter : MonoBehaviour
    {
        public float minSpeed = 0.15f;

        void OnCollisionEnter(Collision c)
        {
            float speed = c.relativeVelocity.magnitude;
            if (speed < minSpeed) return;
            var now = Time.realtimeSinceStartupAsDouble;
            SIEvents.Raise(new EventToken
            {
                kind = "collision", objectId = SIEvents.IdOf(transform), otherId = SIEvents.IdOf(c.transform),
                source = transform, position = c.contactCount > 0 ? c.GetContact(0).point : transform.position,
                intensity = Mathf.Clamp01(speed / SIEvents.CollisionFullScaleSpeed), eventTime = now, reportTime = now,
                detail = c.gameObject.name,
            });
        }

        void OnTriggerEnter(Collider other)
        {
            var col = GetComponent<Collider>();
            if (col == null || !col.isTrigger) return;   // only the trigger volume reports
            var now = Time.realtimeSinceStartupAsDouble;
            SIEvents.Raise(new EventToken
            {
                kind = "trigger", objectId = SIEvents.IdOf(transform), otherId = SIEvents.IdOf(other.transform),
                source = transform, position = other.transform.position, intensity = 0.6f,
                eventTime = now, reportTime = now, detail = other.gameObject.name,
            });
        }
    }

    /// Emits one token per animation loop when the state's normalized time reaches a phase.
    /// Because the animation clock is predictable, the token is sent `lookahead` seconds early,
    /// which gives the scheduler advance notice for onset compensation (paper Sec. 3.3.4).
    [DisallowMultipleComponent, AddComponentMenu("")]
    public class SIAnimationPhaseAdapter : MonoBehaviour
    {
        [Range(0, 1)] public float[] phases = { 0f };
        public float lookahead = 0.25f;
        Animator m_anim;
        int m_lastState;
        readonly HashSet<long> m_fired = new HashSet<long>();   // (loop index, phase index): duplicate suppression

        void Awake() => m_anim = GetComponent<Animator>();

        void Update()
        {
            if (m_anim == null || !m_anim.isActiveAndEnabled || m_anim.runtimeAnimatorController == null) return;
            var st = m_anim.GetCurrentAnimatorStateInfo(0);
            if (st.fullPathHash != m_lastState) { m_fired.Clear(); m_lastState = st.fullPathHash; }
            float len = st.length / Mathf.Max(1e-3f, Mathf.Abs(st.speed * m_anim.speed));
            if (len <= 0.05f) return;
            float nt = st.normalizedTime;
            int loop = Mathf.FloorToInt(nt);
            float frac = nt - loop;
            for (int i = 0; i < phases.Length; i++)
            {
                float d = phases[i] - frac;
                int targetLoop = loop;
                if (d < 0) { d += 1f; targetLoop++; }
                float secondsAhead = d * len;
                long key = ((long)targetLoop << 8) | (uint)i;
                if (secondsAhead > lookahead || m_fired.Contains(key)) continue;
                if (!st.loop && targetLoop > 0) continue;
                m_fired.Add(key);
                var now = Time.realtimeSinceStartupAsDouble;
                SIEvents.Raise(new EventToken
                {
                    kind = "animation_phase", objectId = SIEvents.IdOf(transform), source = transform,
                    position = transform.position, intensity = 0.6f, eventTime = now + secondsAhead, reportTime = now,
                    detail = $"state={st.shortNameHash} phase={phases[i]:0.00} loop={targetLoop}",
                });
            }
            if (m_fired.Count > 64) m_fired.Clear();
        }
    }
}
