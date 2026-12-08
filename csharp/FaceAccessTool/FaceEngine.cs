using System;
using System.Drawing;
using System.IO;
using System.Linq;
using Emgu.CV;
using Emgu.CV.CvEnum;
using Microsoft.ML.OnnxRuntime;
using Microsoft.ML.OnnxRuntime.Tensors;

namespace FaceAccessTool
{
    /// <summary>YuNet detection + ArcFace embedding, with 5-point similarity alignment.</summary>
    internal sealed class FaceEngine : IDisposable
    {
        private static readonly float[,] ArcFaceDst =
        {
            { 38.2946f, 51.6963f },
            { 73.5318f, 51.5014f },
            { 56.0252f, 71.7366f },
            { 41.5493f, 92.3655f },
            { 70.7299f, 92.2041f },
        };

        private readonly FaceDetectorYN _detector;
        private readonly InferenceSession _rec;
        private readonly string _inputName;

        public FaceEngine(string modelDir)
        {
            var det = Path.Combine(modelDir, "yunet.onnx");
            var rec = Path.Combine(modelDir, "w600k_mbf.onnx");
            if (!File.Exists(det)) throw new FileNotFoundException("detector model", det);
            if (!File.Exists(rec)) throw new FileNotFoundException("recognition model", rec);

            _detector = new FaceDetectorYN(det, "", new Size(320, 320), 0.6f, 0.3f, 5000);
            _rec = new InferenceSession(rec);
            _inputName = _rec.InputMetadata.Keys.First();
        }

        public Mat Decode(byte[] jpeg)
        {
            if (jpeg == null || jpeg.Length == 0) return null;
            var dst = new Mat();
            try
            {
                CvInvoke.Imdecode(jpeg, ImreadModes.ColorBgr, dst);
                if (dst.IsEmpty) { dst.Dispose(); return null; }
                return dst;
            }
            catch
            {
                dst.Dispose();
                return null;
            }
        }

        /// <summary>Detect the largest face and its 5 landmarks (right eye, left eye, nose, mouth corners).</summary>
        public bool DetectLargest(Mat bgr, out Rectangle box, out float score, out PointF[] landmarks)
        {
            box = Rectangle.Empty;
            score = 0f;
            landmarks = null;
            if (bgr == null || bgr.IsEmpty) return false;

            _detector.InputSize = new Size(bgr.Width, bgr.Height);
            using (var faces = new Mat())
            {
                _detector.Detect(bgr, faces);
                if (faces.IsEmpty || faces.Rows == 0) return false;

                var data = (float[,])faces.GetData();
                int best = 0;
                float bestArea = -1f;
                for (int i = 0; i < data.GetLength(0); i++)
                {
                    float area = data[i, 2] * data[i, 3];
                    if (area > bestArea) { bestArea = area; best = i; }
                }

                float x = data[best, 0], y = data[best, 1];
                float w = data[best, 2], h = data[best, 3];
                score = data[best, 14];
                box = new Rectangle((int)Math.Max(0, x), (int)Math.Max(0, y), (int)w, (int)h);

                landmarks = new PointF[5];
                for (int k = 0; k < 5; k++)
                    landmarks[k] = new PointF(data[best, 4 + k * 2], data[best, 4 + k * 2 + 1]);
                return true;
            }
        }

        /// <summary>
        /// 0 = perfectly frontal, grows as the head turns. Uses the nose offset from the
        /// eye midpoint, normalised by the inter-eye distance.
        /// </summary>
        public static double Yaw(PointF[] pts)
        {
            if (pts == null || pts.Length < 5) return 1.0;
            double eyeDist = Math.Sqrt(Math.Pow(pts[1].X - pts[0].X, 2) + Math.Pow(pts[1].Y - pts[0].Y, 2));
            if (eyeDist <= 1) return 1.0;
            double midX = (pts[0].X + pts[1].X) / 2.0;
            return Math.Abs(pts[2].X - midX) / eyeDist;
        }

        /// <summary>Align to the 112x112 ArcFace template and embed.</summary>
        public float[] Embed(Mat bgr, PointF[] landmarks)
        {
            float a, b, tx, ty;
            if (!FitSimilarity(landmarks, out a, out b, out tx, out ty)) return null;
            return EmbedSimilarity(bgr, a, b, tx, ty);
        }

        /// <summary>Detect + embed in one call (used by the builder and the offline checks).</summary>
        public float[] EmbedLargest(Mat bgr, out Rectangle box, out float score)
        {
            PointF[] pts;
            if (!DetectLargest(bgr, out box, out score, out pts)) return null;
            return Embed(bgr, pts);
        }

        private static bool FitSimilarity(PointF[] src, out float a, out float b, out float tx, out float ty)
        {
            var m = new double[4, 5];
            for (int k = 0; k < 5; k++)
            {
                double x = src[k].X, y = src[k].Y;
                double u = ArcFaceDst[k, 0], v = ArcFaceDst[k, 1];
                Add(m, new[] { x, -y, 1.0, 0.0 }, u);
                Add(m, new[] { y, x, 0.0, 1.0 }, v);
            }

            for (int col = 0; col < 4; col++)
            {
                int piv = col;
                for (int r = col + 1; r < 4; r++)
                    if (Math.Abs(m[r, col]) > Math.Abs(m[piv, col])) piv = r;
                if (Math.Abs(m[piv, col]) < 1e-9) { a = b = tx = ty = 0; return false; }
                if (piv != col)
                    for (int c = col; c < 5; c++) Swap(ref m[col, c], ref m[piv, c]);
                for (int r = 0; r < 4; r++)
                {
                    if (r == col) continue;
                    double f = m[r, col] / m[col, col];
                    for (int c = col; c < 5; c++) m[r, c] -= f * m[col, c];
                }
            }

            a = (float)(m[0, 4] / m[0, 0]);
            b = (float)(m[1, 4] / m[1, 1]);
            tx = (float)(m[2, 4] / m[2, 2]);
            ty = (float)(m[3, 4] / m[3, 3]);
            return true;
        }

        private static void Add(double[,] m, double[] row, double rhs)
        {
            for (int i = 0; i < 4; i++)
                for (int j = 0; j < 4; j++)
                    m[i, j] += row[i] * row[j];
            for (int i = 0; i < 4; i++) m[i, 4] += row[i] * rhs;
        }

        private static void Swap(ref double x, ref double y)
        {
            double t = x; x = y; y = t;
        }

        private float[] EmbedSimilarity(Mat bgr, float a, float b, float tx, float ty)
        {
            var px = (byte[,,])bgr.GetData();
            int h = px.GetLength(0), w = px.GetLength(1);
            float s2 = a * a + b * b;
            if (s2 < 1e-9f) return null;

            var tensor = new DenseTensor<float>(new[] { 1, 3, 112, 112 });
            for (int v = 0; v < 112; v++)
            {
                for (int u = 0; u < 112; u++)
                {
                    float du = u - tx, dv = v - ty;
                    float sx = (a * du + b * dv) / s2;
                    float sy = (-b * du + a * dv) / s2;
                    if (sx < 0 || sy < 0 || sx > w - 1.001f || sy > h - 1.001f) continue;

                    int x0 = (int)sx, y0 = (int)sy;
                    int x1 = Math.Min(x0 + 1, w - 1), y1 = Math.Min(y0 + 1, h - 1);
                    float fx = sx - x0, fy = sy - y0;

                    for (int c = 0; c < 3; c++)
                    {
                        float p00 = px[y0, x0, c], p10 = px[y0, x1, c];
                        float p01 = px[y1, x0, c], p11 = px[y1, x1, c];
                        float val = (p00 * (1 - fx) + p10 * fx) * (1 - fy) +
                                    (p01 * (1 - fx) + p11 * fx) * fy;
                        tensor[0, 2 - c, v, u] = (val - 127.5f) / 127.5f;
                    }
                }
            }

            using (var results = _rec.Run(new[] { NamedOnnxValue.CreateFromTensor(_inputName, tensor) }))
            {
                var vec = results.First().AsEnumerable<float>().ToArray();
                double norm = Math.Sqrt(vec.Sum(t => (double)t * t));
                if (norm <= 0) return vec;
                for (int i = 0; i < vec.Length; i++) vec[i] = (float)(vec[i] / norm);
                return vec;
            }
        }

        public static double Cosine(float[] x, float[] y)
        {
            double s = 0;
            for (int i = 0; i < x.Length; i++) s += x[i] * y[i];
            return Math.Max(-1.0, Math.Min(1.0, s));
        }

        public void Dispose()
        {
            _rec?.Dispose();
            _detector?.Dispose();
        }
    }
}
