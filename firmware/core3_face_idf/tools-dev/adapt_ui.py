"""Adapt the fields/logic to the new UI: new labels, no _lbDb/_lbHint, skill check wiring."""
from pathlib import Path

p = Path(r"F:\M5Stack\face-access\csharp\FaceAccessTool\MainForm.cs")
t = p.read_text(encoding="utf-8")

# ---- fields ----
t = t.replace(
    "        private Label _lbDb, _lbGallery, _lbStatus, _lbStaff, _lbSim, _lbMs, _lbHint, _lbName;",
    "        private Label _lbGallery, _lbStatus, _lbStaff, _lbSim, _lbName;\n"
    "        private Label _lbSkill, _lbSkillDetail, _lbConn;\n"
    "        private Skill.ISkillClient _skill;\n"
    "        private Skill.SkillResult _lastSkill;", 1)

t = t.replace("        private Button _btnRefreshPorts, _btnConnect, _btnBuild, _btnReload, _btnPolicy;",
              "        private Button _btnRefreshPorts, _btnConnect, _btnPolicy;", 1)

# ---- InitDb: drop the _lbDb assignment, init the skill client ----
t = t.replace("""                    Invoke(new Action(() =>
                    {
                        _lbDb.Text = "DB: ok, 图源 " + photos + " 张";
                        _lbGallery.Text = "特征: " + embs + " / 阈值 " + _threshold.ToString("F2");
                    }));""",
"""                    Invoke(new Action(() =>
                    {
                        _lbGallery.Text = "人脸库 " + embs + " 条 / 阈值 " + _threshold.ToString("F2");
                    }));""", 1)

t = t.replace("""                    _mes = Mes.MesClientFactory.Create();
                    Log("MES 模式: " + _mes.Mode + "（Simulation 数据不代表真实工单）");""",
"""                    _mes = Mes.MesClientFactory.Create();
                    _skill = Skill.SkillClientFactory.Create();
                    Log("MES 模式: " + _mes.Mode + " · 技能接口模式: " + _skill.Mode);""", 1)

# ---- ToggleConnect: connection label ----
t = t.replace('                _lbConnect_placeholder', '                _lbConn_placeholder')  # no-op guard
t = t.replace('                _btnConnect.Text = "断开";',
              '                _btnConnect.Text = "断开";\n'
              '                _lbConn.Text = "已连接 " + _cbPort.SelectedItem;\n'
              '                _lbConn.ForeColor = Color.FromArgb(0x1A, 0x7F, 0x37);', 1)
t = t.replace('            _btnConnect.Text = "连接";\n            Log("已断开");',
              '            _btnConnect.Text = "连接";\n'
              '            _lbConn.Text = "未连接";\n'
              '            _lbConn.ForeColor = Color.Firebrick;\n'
              '            Log("已断开");', 1)

p.write_text(t, encoding="utf-8")
print("fields/logic adapted; _lbDb refs:", t.count("_lbDb"), "_lbHint refs:", t.count("_lbHint"))
