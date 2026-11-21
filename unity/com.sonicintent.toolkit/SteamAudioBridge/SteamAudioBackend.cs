// Steam Audio 4.8.1 backend. Transmission uses user-defined, frequency-dependent values so the
// network's band controls drive Steam Audio directly (paper Sec. 3.3.4). Occlusion is user-defined
// from the clear-ray fraction; distance attenuation and HRTF binaural rendering stay in Steam Audio.
using SteamAudio;
using UnityEngine;
using Vector3 = UnityEngine.Vector3;

namespace SonicIntent
{
    public class SteamAudioBackend : ISpatialBackend
    {
        public string Name => "steam-audio";

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.SubsystemRegistration)]
        static void Register() => SpatialBackends.SteamFactory = () => new SteamAudioBackend();

#if UNITY_EDITOR
        [UnityEditor.InitializeOnLoadMethod]
        static void RegisterInEditor() => Register();
#endif

        public void SetupLocal(AudioSource src, float minDistance, float maxDistance)
        {
            src.spatialBlend = 1f; src.spatialize = true; src.dopplerLevel = 0f;
            src.rolloffMode = AudioRolloffMode.Logarithmic;
            src.minDistance = Mathf.Max(0.1f, minDistance); src.maxDistance = Mathf.Max(src.minDistance + 0.1f, maxDistance);
            if (!src.TryGetComponent<SteamAudioSource>(out var sa)) sa = src.gameObject.AddComponent<SteamAudioSource>();
            sa.directBinaural = true;
            sa.distanceAttenuation = true;
            sa.distanceAttenuationInput = DistanceAttenuationInput.CurveDriven;   // uses the AudioSource rolloff
            sa.occlusion = false; sa.transmission = false; sa.reflections = false;
        }

        public void ApplyBands(AudioSource src, Vector3 g)
        {
            var sa = src.GetComponent<SteamAudioSource>();
            if (sa == null) return;
            // Steam Audio mixes direct = occlusion*dry + (1-occlusion)*transmission(dry).
            // The network already predicts the total per-band gain (clear rays included in its
            // amplitude average), so occlusion is pinned to 0 and transmission carries the full gain.
            sa.occlusion = true; sa.occlusionInput = OcclusionInput.UserDefined;
            sa.occlusionValue = 0f;
            sa.transmission = true; sa.transmissionInput = TransmissionInput.UserDefined;
            sa.transmissionType = TransmissionType.FrequencyDependent;
            sa.transmissionLow = g.x; sa.transmissionMid = g.y; sa.transmissionHigh = g.z;
        }

        public void SetupBed(AudioSource src) { src.spatialBlend = 0f; src.spatialize = false; }
    }
}
