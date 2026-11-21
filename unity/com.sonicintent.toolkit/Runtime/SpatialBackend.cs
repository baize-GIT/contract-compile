// Paper Sec. 3.3.4: spatial processing (distance attenuation, occlusion/transmission, HRTF, reverb, mix).
// The backend is pluggable so that controlled comparisons keep identical rendering settings while
// only the playback policy changes (paper Sec. 6.1.2, Task 2).
using UnityEngine;

namespace SonicIntent
{
    public interface ISpatialBackend
    {
        string Name { get; }
        /// Configure an AudioSource for a localized host (loop or one-shot).
        void SetupLocal(AudioSource src, float minDistance, float maxDistance);
        /// Apply per-band transmission gains (linear 0..1) to a continuous local loop.
        void ApplyBands(AudioSource src, Vector3 bandGains);
        void SetupBed(AudioSource src);
    }

    /// Fallback without Steam Audio: Unity panning + one low-pass driven by the high/mid bands.
    public class UnityBackend : ISpatialBackend
    {
        public string Name => "unity-builtin";

        public void SetupLocal(AudioSource src, float minDistance, float maxDistance)
        {
            src.spatialBlend = 1f; src.rolloffMode = AudioRolloffMode.Logarithmic;
            src.minDistance = Mathf.Max(0.1f, minDistance); src.maxDistance = Mathf.Max(src.minDistance + 0.1f, maxDistance);
            src.dopplerLevel = 0f; src.spatialize = AudioSettings.GetSpatializerPluginName() != null &&
                                                    AudioSettings.GetSpatializerPluginName().Length > 0;
        }

        public void ApplyBands(AudioSource src, Vector3 g)
        {
            if (!src.TryGetComponent<AudioLowPassFilter>(out var lp)) lp = src.gameObject.AddComponent<AudioLowPassFilter>();
            float tilt = Mathf.Clamp01(g.z / Mathf.Max(1e-4f, g.x));
            lp.cutoffFrequency = Mathf.Lerp(800f, 22000f, Mathf.Sqrt(tilt));
            // volume is owned by the runtime fade; the band level is applied as a separate gain
            if (src.TryGetComponent<SISourceHost>(out var host)) host.bandGain = Mathf.Clamp01(0.4f * g.x + 0.6f * g.y);
        }

        public void SetupBed(AudioSource src) { src.spatialBlend = 0f; src.spatialize = false; }
    }

    public static class SpatialBackends
    {
        /// Set by the Steam Audio bridge assembly when it is compiled (STEAMAUDIO_ENABLED).
        public static System.Func<ISpatialBackend> SteamFactory;
        public static ISpatialBackend Create(bool preferSteam) =>
            preferSteam && SteamFactory != null ? SteamFactory() : new UnityBackend();
    }
}
