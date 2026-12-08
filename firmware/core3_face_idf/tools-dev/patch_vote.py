"""Replace the strict consecutive counter with a 2-of-last-3 vote."""
from pathlib import Path

p = Path(r"F:\M5Stack\face-access\csharp\FaceAccessTool\MainForm.cs")
t = p.read_text(encoding="utf-8")

old = '''                        bool candidate = best >= _threshold && gap >= _minGap;
                        if (candidate)
                        {
                            if (_pendingId == bestId) _pendingCount++;
                            else { _pendingId = bestId; _pendingCount = 1; }
                        }
                        else
                        {
                            _pendingId = 0;
                            _pendingCount = 0;
                        }

                        if (candidate && _pendingCount >= _confirmFrames)
                        {
                            staffId = bestId;
                            _pendingId = 0;
                            _pendingCount = 0;'''
new = '''                        bool candidate = best >= _threshold && gap >= _minGap;

                        // 投票窗口：最近 3 次正面帧里命中 2 次即确认。
                        // 设备端约有一半的帧检不到脸，严格"连续"会被丢帧打断。
                        _recent.Add(candidate ? bestId : 0);
                        while (_recent.Count > 3) _recent.RemoveAt(0);
                        int hits = candidate ? _recent.Count(v => v == bestId) : 0;

                        if (candidate && hits >= _confirmFrames)
                        {
                            staffId = bestId;
                            _recent.Clear();'''
if old in t:
    t = t.replace(old, new, 1)
    print("vote logic applied")
else:
    print("WARN: pending block not found")

t = t.replace('''                        else if (candidate)
                        {
                            status = "verifying"; action = "none"; msg = "确认中";
                            verdict = "确认中 " + _pendingCount + "/" + _confirmFrames;
                        }''', '''                        else if (candidate)
                        {
                            status = "verifying"; action = "none"; msg = "确认中";
                            verdict = "确认中 " + hits + "/" + _confirmFrames;
                        }''')

t = t.replace('''        private long _pendingId;
        private int _pendingCount;''', '''        private readonly List<long> _recent = new List<long>();''')

p.write_text(t, encoding="utf-8")
print("_pending refs left:", t.count("_pending"))
