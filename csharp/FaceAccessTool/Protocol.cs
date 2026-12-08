using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Text;
using Newtonsoft.Json.Linq;

namespace FaceAccessTool
{
    /// <summary>
    /// Serial framing, mirroring tool/link_proto.py:
    ///   image  (device->PC): "FIMG" | u32 len | u16 seq | jpeg | u32 crc32
    ///   control/result (both ways): one JSON object per line
    /// The parser swiches to binary mode as soon as the buffer starts with the
    /// magic - JPEG payloads contain 0x0A and must never be line-split.
    /// </summary>
    internal sealed class FrameParser
    {
        private static readonly byte[] Magic = { (byte)'F', (byte)'I', (byte)'M', (byte)'G' };
        private readonly MemoryStream _buf = new MemoryStream();
        public long DroppedBytes;
        public int CrcErrors;

        public List<object> Feed(byte[] chunk)
        {
            _buf.Write(chunk, 0, chunk.Length);
            var output = new List<object>();
            while (true)
            {
                var data = _buf.ToArray();
                if (StartsWithMagic(data))
                {
                    var frame = TryBinary(data, output);
                    if (frame == null) break;          // wait for more bytes
                    continue;
                }
                bool progressed;
                if (TryLine(data, output, out progressed)) continue;
                if (progressed) continue;
                break;
            }
            return output;
        }

        private bool StartsWithMagic(byte[] d)
        {
            if (d.Length < 4) return false;
            for (int i = 0; i < 4; i++) if (d[i] != Magic[i]) return false;
            return true;
        }

        private object TryBinary(byte[] d, List<object> output)
        {
            if (d.Length < 10) return null;
            int len = BitConverter.ToInt32(d, 4);
            int seq = BitConverter.ToUInt16(d, 8);
            if (len <= 0 || len > 512 * 1024)
            {
                Shift(1); DroppedBytes++;
                return null;
            }
            int total = 10 + len + 4;
            if (d.Length < total) return null;

            var payload = new byte[len];
            Array.Copy(d, 10, payload, 0, len);
            uint crc = BitConverter.ToUInt32(d, 10 + len);
            Shift(total);
            if (Crc32(payload) != crc) { CrcErrors++; return null; }
            var img = new ImageFrame { Seq = seq, Jpeg = payload };
            output.Add(img);
            return img;
        }

        private bool TryLine(byte[] d, List<object> output, out bool progressed)
        {
            progressed = false;
            int nl = Array.IndexOf(d, (byte)'\n');
            if (nl < 0)
            {
                if (d.Length > 8192) { _buf.SetLength(0); DroppedBytes += d.Length; progressed = true; }
                return false;
            }
            var line = Encoding.UTF8.GetString(d, 0, nl).Trim();
            Shift(nl + 1);
            progressed = true;
            if (!line.StartsWith("{")) return true;
            try { output.Add(new ControlMessage { Payload = JObject.Parse(line) }); }
            catch { /* ignore malformed */ }
            return true;
        }

        private void Shift(int n)
        {
            var d = _buf.ToArray();
            _buf.SetLength(0);
            _buf.Write(d, n, d.Length - n);
        }

        public static byte[] EncodeImage(byte[] jpeg, int seq)
        {
            var outBuf = new byte[10 + jpeg.Length + 4];
            Array.Copy(Magic, 0, outBuf, 0, 4);
            BitConverter.GetBytes(jpeg.Length).CopyTo(outBuf, 4);
            BitConverter.GetBytes((ushort)seq).CopyTo(outBuf, 8);
            Array.Copy(jpeg, 0, outBuf, 10, jpeg.Length);
            BitConverter.GetBytes(Crc32(jpeg)).CopyTo(outBuf, 10 + jpeg.Length);
            return outBuf;
        }

        public static byte[] EncodeResult(int seq, string status, long? staffId, double? sim,
                                          string action, string msg, double threshold)
        {
            var o = new JObject
            {
                ["ev"] = "result",
                ["seq"] = seq,
                ["status"] = status,
                ["staff_id"] = staffId.HasValue ? (JToken)staffId.Value : JValue.CreateNull(),
                ["similarity"] = sim.HasValue ? (JToken)Math.Round(sim.Value, 4) : JValue.CreateNull(),
                ["action"] = action,
                ["msg"] = msg,
                ["threshold"] = Math.Round(threshold, 2),
            };
            return Encoding.UTF8.GetBytes(o.ToString(Newtonsoft.Json.Formatting.None) + "\n");
        }

        /// <summary>PC -> device: name banner as raw RGB565 (no CJK font needed on the board).</summary>
        public static byte[] EncodeNameFrame(byte[] rgb565, int w, int h)
        {
            var outBuf = new byte[4 + 8 + rgb565.Length + 4];
            outBuf[0] = (byte)'F'; outBuf[1] = (byte)'N'; outBuf[2] = (byte)'A'; outBuf[3] = (byte)'M';
            BitConverter.GetBytes(rgb565.Length).CopyTo(outBuf, 4);
            BitConverter.GetBytes((ushort)w).CopyTo(outBuf, 8);
            BitConverter.GetBytes((ushort)h).CopyTo(outBuf, 10);
            Array.Copy(rgb565, 0, outBuf, 12, rgb565.Length);
            BitConverter.GetBytes(Crc32(rgb565)).CopyTo(outBuf, 12 + rgb565.Length);
            return outBuf;
        }

        public static uint Crc32(byte[] data)
        {
            uint[] table = CrcTable.Value;
            uint crc = 0xFFFFFFFF;
            foreach (byte b in data) crc = table[(crc ^ b) & 0xFF] ^ (crc >> 8);
            return crc ^ 0xFFFFFFFF;
        }

        private static readonly Lazy<uint[]> CrcTable = new Lazy<uint[]>(() =>
        {
            var t = new uint[256];
            for (uint i = 0; i < 256; i++)
            {
                uint c = i;
                for (int k = 0; k < 8; k++) c = (c & 1) != 0 ? 0xEDB88320 ^ (c >> 1) : c >> 1;
                t[i] = c;
            }
            return t;
        });
    }

    internal sealed class ImageFrame
    {
        public int Seq;
        public byte[] Jpeg;
    }

    internal sealed class ControlMessage
    {
        public JObject Payload;
    }
}
