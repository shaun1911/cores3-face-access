"""Wire SkillGate: permits pulled once at startup, verified locally."""
from pathlib import Path

p = Path(r"F:\M5Stack\face-access\csharp\FaceAccessTool\MainForm.cs")
t = p.read_text(encoding="utf-8")

# init the gate
t = t.replace("                    _skill = Skill.SkillClientFactory.Create();",
              """                    _skill = Skill.SkillGate.Create();   // 许可策略：Permits(一次拉取) / Api(每次询问)""", 1)
t = t.replace('                    Log("MES 模式: " + _mes.Mode + " · 技能接口模式: " + _skill.Mode);',
              '                    Log("MES 模式: " + _mes.Mode + " · 技能策略: " + _skill.Mode);', 1)

# after station info is loaded, pull permits once
t = t.replace("""                    Log(st.HasError ? "MES 站位信息失败: " + st.Error
                                    : "MES 站位信息: " + st.Description + " (" + st.StationNo + ")");""",
              """                    Log(st.HasError ? "MES 站位信息失败: " + st.Error
                                    : "MES 站位信息: " + st.Description + " (" + st.StationNo + ")");

                    // 本站许可：启动时一次性拉取，之后核验全部本地比对
                    if (_skill != null && _skill.UsesPermits)
                        RefreshPermits(false);""", 1)

# evaluate via the gate
t = t.replace("                    skill = _skill.Check(stationDesc, staffId.Value, personName, modelType);",
              "                    skill = _skill.Evaluate(stationDesc, staffId.Value, personName, modelType);", 1)

# permit refresh + table fill
anchor = "        /// <summary>把站位信息刷到顶栏。</summary>"
add = '''        /// <summary>
        /// 一次性拉取"归属于本站"的全部许可。核验时只在内存里查表，不再访问服务器。
        /// </summary>
        private void RefreshPermits(bool forceLog)
        {
            if (_skill == null) return;
            var stationNo = _tbStationWo?.Text?.Trim() ?? Mes.MesClientFactory.StationWorkOrderNo;
            var stationDesc = _mes?.Station?.Description ?? "";

            var snap = _skill.RefreshPermits(stationNo, stationDesc);
            var count = snap?.Items?.Count ?? 0;
            Log("本站许可(" + (snap?.Mode ?? "-") + ") 站位 " + stationNo + "：" + count + " 条" +
                (snap != null && snap.HasError ? " | 错误=" + snap.Error : ""));

            Invoke(new Action(() =>
            {
                _lbPermitInfo.Text = snap == null || snap.HasError
                    ? "本站许可：加载失败 " + (snap?.Error ?? "")
                    : "本站许可：" + count + " 条 · 同步于 " + snap.LoadedAt.ToString("HH:mm:ss");
                _lbPermitInfo.ForeColor = snap == null || snap.HasError
                    ? Color.FromArgb(0xC0, 0x39, 0x2B) : Color.FromArgb(0x1A, 0x7F, 0x37);

                _gridPermits.Rows.Clear();
                foreach (var p in (snap?.Items ?? new System.Collections.Generic.List<Skill.StationPermit>())
                                  .OrderBy(x => x.StaffId))
                {
                    _gridPermits.Rows.Add(p.StaffId.ToString(),
                        _names.TryGetValue(p.StaffId, out var n) ? n : p.StaffName,
                        p.StationNo, p.ModelType,
                        p.ValidTo.HasValue ? p.ValidTo.Value.ToString("yyyy-MM-dd") : "长期",
                        p.Source);
                }
            }));
        }

'''
if anchor in t:
    t = t.replace(anchor, add + anchor, 1)
    print("permit refresh added")

p.write_text(t, encoding="utf-8")
print("gate wired:", "_skill.Evaluate" in t)
