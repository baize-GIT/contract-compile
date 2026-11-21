// Paper Sec. 3.3.3: 12 features -> 16 ReLU -> 4 outputs (low/mid/high dB + audibility), 276 parameters.
// Weights are produced by python/sonicintent/transmission.py (NumPy Adam) and loaded from JSON.
using System;
using UnityEngine;

namespace SonicIntent
{
    [Serializable]
    public class TransmissionWeights
    {
        public string schema; public int @in; public int hidden; public int @out; public int n_params;
        public float[] mean; public float[] std; public float[] W1; public float[] b1; public float[] W2; public float[] b2;
    }

    public class TransmissionModel
    {
        public const int In = 12, Hid = 16, Out = 4;
        readonly TransmissionWeights w;
        readonly float[] z = new float[In], h = new float[Hid];

        public TransmissionModel(TransmissionWeights weights)
        {
            w = weights;
            if (w.@in != In || w.hidden != Hid || w.@out != Out || w.W1.Length != In * Hid || w.W2.Length != Hid * Out)
                throw new ArgumentException("transmission weights have the wrong shape");
        }

        public static TransmissionModel FromJson(string json) => new TransmissionModel(JsonUtility.FromJson<TransmissionWeights>(json));

        /// Returns low, mid, high (dB, <= 0 after clamping) and audibility probability.
        public Vector4 Predict(float[] f)
        {
            for (int i = 0; i < In; i++) z[i] = (f[i] - w.mean[i]) / Mathf.Max(w.std[i], 1e-5f);
            for (int j = 0; j < Hid; j++)
            {
                float s = w.b1[j];
                for (int i = 0; i < In; i++) s += w.W1[j * In + i] * z[i];
                h[j] = s > 0 ? s : 0;
            }
            var o = new float[Out];
            for (int k = 0; k < Out; k++)
            {
                float s = w.b2[k];
                for (int j = 0; j < Hid; j++) s += w.W2[k * Hid + j] * h[j];
                o[k] = s;
            }
            return new Vector4(Mathf.Min(0, o[0]), Mathf.Min(0, o[1]), Mathf.Min(0, o[2]), 1f / (1f + Mathf.Exp(-o[3])));
        }

        public static float DbToLinear(float db) => Mathf.Pow(10f, db / 20f);
    }
}
