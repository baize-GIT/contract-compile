// Loads PCM16 WAV files from the unzipped AudioWorld package at runtime, so a package can be
// swapped without re-importing assets (AudioWorld instantiation, paper Sec. 3.3.1).
using System;
using System.IO;
using UnityEngine;

namespace SonicIntent
{
    public static class WavLoader
    {
        public static AudioClip Load(string path, string name, out string error)
        {
            error = null;
            if (!File.Exists(path)) { error = "missing file " + path; return null; }
            try
            {
                var b = File.ReadAllBytes(path);
                if (b.Length < 44 || b[0] != 'R' || b[1] != 'I' || b[2] != 'F' || b[3] != 'F') { error = "not a RIFF file"; return null; }
                int pos = 12, channels = 0, rate = 0, bits = 0, dataPos = -1, dataLen = 0;
                while (pos + 8 <= b.Length)
                {
                    string id = System.Text.Encoding.ASCII.GetString(b, pos, 4);
                    int len = BitConverter.ToInt32(b, pos + 4);
                    if (id == "fmt ") { channels = BitConverter.ToInt16(b, pos + 10); rate = BitConverter.ToInt32(b, pos + 12); bits = BitConverter.ToInt16(b, pos + 22); }
                    else if (id == "data") { dataPos = pos + 8; dataLen = Math.Min(len, b.Length - dataPos); break; }
                    pos += 8 + len + (len & 1);
                }
                if (bits != 16 || dataPos < 0 || channels < 1) { error = $"unsupported wav (bits={bits}, ch={channels})"; return null; }
                int n = dataLen / 2;
                var f = new float[n];
                for (int i = 0; i < n; i++) f[i] = BitConverter.ToInt16(b, dataPos + 2 * i) / 32768f;
                var clip = AudioClip.Create(name, n / channels, channels, rate, false);
                clip.SetData(f, 0);
                return clip;
            }
            catch (Exception e) { error = e.Message; return null; }
        }
    }
}
