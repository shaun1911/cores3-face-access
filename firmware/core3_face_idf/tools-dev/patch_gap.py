"""Show top1/gap in the log + colour for the new 'verifying' state, and set the config."""
from pathlib import Path

form = Path(r"F:\M5Stack\face-access\csharp\FaceAccessTool\MainForm.cs")
t = form.read_text(encoding="utf-8")

old = '''                         " " + box.Width + "px";'''
new = '''                         " " + box.Width + "px gap=" +
                         (_lastGap >= 0 ? _lastGap.ToString("F3") : "-");'''
if old in t:
    t = t.replace(old, new, 1)
    print("detail line updated")
else:
    print("WARN: detail line not found")

old_col = 'status == "unknown" ? Color.DarkOrange : Color.Firebrick'
new_col = 'status == "verifying" ? Color.RoyalBlue :\n                                      status == "unknown" ? Color.DarkOrange : Color.Firebrick'
if old_col in t:
    t = t.replace(old_col, new_col, 1)
    print("colour updated")
else:
    print("WARN: colour not found")

form.write_text(t, encoding="utf-8")

cfg = Path(r"F:\M5Stack\face-access\csharp\FaceAccessTool\App.config")
c = cfg.read_text(encoding="utf-8")
c = c.replace('<add key="Threshold" value="0.70" />', '<add key="Threshold" value="0.45" />')
if "MinGap" not in c:
    c = c.replace('<!-- 正面门控',
                  '<add key="MinGap" value="0.13" />\n'
                  '    <add key="ConfirmFrames" value="2" />\n'
                  '    <!-- 正面门控', 1)
cfg.write_text(c, encoding="utf-8")
print("config:")
for line in c.splitlines():
    if any(k in line for k in ("Threshold", "MinGap", "ConfirmFrames")):
        print("  " + line.strip())
