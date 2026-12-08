"""Admin app: heartbeat so the device knows the tool is still there (standby wake)."""
from pathlib import Path

p = Path(r"F:\M5Stack\face-access\csharp\FaceAccessTool\MainForm.cs")
t = p.read_text(encoding="utf-8")
ok, fail = [], []


def sub(old, new, tag):
    global t
    if old not in t:
        fail.append(tag)
        return
    t = t.replace(old, new, 1)
    ok.append(tag)


# --- field ---
sub("        private SerialLink _link;",
    "        private SerialLink _link;\n"
    "        private System.Windows.Forms.Timer _heartbeat;   // keeps the device out of standby",
    "field")

# --- start on connect ---
sub('                _lbConn.Text = "已连接 " + _cbPort.SelectedItem;',
    '                _lbConn.Text = "已连接 " + _cbPort.SelectedItem;\n'
    '                StartHeartbeat();',
    "start-on-connect")

# --- stop on disconnect ---
sub('            _btnConnect.Text = "连接";',
    '            StopHeartbeat();\n            _btnConnect.Text = "连接";',
    "stop-on-disconnect")

# --- heartbeat methods (before SendPolicy) ---
sub("        /// <summary>Push the \"pause after pass\" policy to the device.</summary>",
    '''        /// <summary>
        /// The device goes to standby after 8 s without inbound traffic. A 3 s ping
        /// keeps it awake while this tool is running; when the tool closes, the
        /// device stops capturing and dims on its own.
        /// </summary>
        private void StartHeartbeat()
        {
            StopHeartbeat();
            _heartbeat = new System.Windows.Forms.Timer { Interval = 3000 };
            _heartbeat.Tick += (s, e) => SendRaw("{\\"cmd\\":\\"ping\\"}");
            _heartbeat.Start();
        }

        private void StopHeartbeat()
        {
            if (_heartbeat == null) return;
            _heartbeat.Stop();
            _heartbeat.Dispose();
            _heartbeat = null;
        }

        /// <summary>Best-effort single JSON line to the device.</summary>
        private void SendRaw(string json)
        {
            if (_link == null) return;
            try { _link.Write(System.Text.Encoding.UTF8.GetBytes(json + "\\n")); }
            catch { /* device unplugged: the reader thread will report it */ }
        }

        /// <summary>Push the "pause after pass" policy to the device.</summary>''',
    "heartbeat-methods")

# --- handle the wake event ---
sub('            else if (ev == "batt")',
    '''            else if (ev == "wake")
                Log("设备已从待机唤醒");
            else if (ev == "batt")''',
    "wake-event")

p.write_text(t, encoding="utf-8")
print("ok:", ok)
print("missed:", fail)
