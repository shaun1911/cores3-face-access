using System;
using System.IO.Ports;
using System.Linq;

namespace FaceAccessTool
{
    /// <summary>USB-CDC link. DTR/RTS stay low, otherwise the ESP32-S3 resets on open.</summary>
    internal sealed class SerialLink : IDisposable
    {
        private readonly SerialPort _port;

        public SerialLink(string name, int baud)
        {
            _port = new SerialPort(name, baud)
            {
                ReadTimeout = 200,
                WriteTimeout = 2000,
                DtrEnable = false,
                RtsEnable = false,
            };
            _port.Open();
        }

        public bool IsOpen { get { return _port.IsOpen; } }

        public byte[] ReadSome(int timeoutMs)
        {
            try
            {
                _port.ReadTimeout = timeoutMs;
                if (_port.BytesToRead > 0)
                {
                    var n = _port.BytesToRead;
                    var buf = new byte[n];
                    _port.Read(buf, 0, n);
                    return buf;
                }
                int b = _port.ReadByte();
                return b < 0 ? new byte[0] : new[] { (byte)b };
            }
            catch (TimeoutException)
            {
                return new byte[0];
            }
        }

        public void Write(byte[] data)
        {
            _port.Write(data, 0, data.Length);
        }

        public static string[] PortNames()
        {
            try { return SerialPort.GetPortNames().OrderBy(p => p).ToArray(); }
            catch { return new string[0]; }
        }

        public void Dispose()
        {
            try { if (_port.IsOpen) _port.Close(); } catch { }
            _port.Dispose();
        }
    }
}
