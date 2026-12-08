"""MES timing: station info once at startup, modeltype once per verification attempt."""
from pathlib import Path

p = Path(r"F:\M5Stack\face-access\csharp\FaceAccessTool\MainForm.cs")
t = p.read_text(encoding="utf-8")

# ---- fields ----
t = t.replace("        private Mes.IMesClient _mes;",
              "        private Mes.MesService _mes;          // 站位信息(启动一次) + 机种(每次核验一次)\n"
              "        private string _currentModelType = \"\";   // 本次核验用到的机种\n"
              "        private bool _inAttempt;               // 是否已进入一次核验（用于只取一次机种）", 1)
t = t.replace("        private Mes.MesSnapshot _mesSnapshot;\n", "")

# ---- init: create service + load station info once ----
t = t.replace("""                    _mes = Mes.MesClientFactory.Create();""",
              """                    _mes = new Mes.MesService(Mes.MesClientFactory.Create());""", 1)

t = t.replace("""                    Log("MES 模式: " + _mes.Mode + " · 技能接口模式: " + _skill.Mode);""",
              """                    Log("MES 模式: " + _mes.Mode + " · 技能接口模式: " + _skill.Mode);
                    // 站位信息：启动时取一次
                    var st = _mes.RefreshStation(Mes.MesClientFactory.StationInfoNo);
                    Invoke(new Action(() => ApplyStationInfo(st)));
                    Log(st.HasError ? "MES 站位信息失败: " + st.Error
                                    : "MES 站位信息: " + st.Description + " (" + st.StationNo + ")");""", 1)

# ---- connect: no longer queries MES (station info already loaded) ----
t = t.replace("""                SendPolicy();   // tell the device how long to pause after a pass
                Task.Run(() => QueryMes());   // station description + model type""",
              """                SendPolicy();   // tell the device how long to pause after a pass""", 1)

# ---- verification start: fetch modeltype once ----
t = t.replace("""                        var vec = _engine.Embed(img, pts);""",
              """                        // 每次开始一次核验时，刷新一次机种（工单可能已换线）
                        if (!_inAttempt)
                        {
                            _inAttempt = true;
                            if (_mes != null)
                            {
                                var mi = _mes.FetchModel(Mes.MesClientFactory.StationWorkOrderNo);
                                _currentModelType = mi.Valid ? mi.ModelType : "";
                                Log(mi.HasError ? "MES 机种失败: " + mi.Error
                                                : "本次核验 modeltype=" + mi.ModelType +
                                                  (mi.WorkOrder.Length > 0 ? " WO=" + mi.WorkOrder : ""));
                            }
                        }

                        var vec = _engine.Embed(img, pts);""", 1)

# ---- reset attempt flag when nobody / not frontal ----
t = t.replace("""                        status = "no_face";
                        msg = "非正面或太小";
                        verdict = insideFrame ? "等待正面" : "脸未完整入镜";""",
              """                        status = "no_face";
                        msg = "非正面或太小";
                        verdict = insideFrame ? "等待正面" : "脸未完整入镜";
                        _inAttempt = false;   // 下次进入正面帧时重新取机种""", 1)

t = t.replace("""                    status = "no_face"; msg = "画面里没有人脸";
                    verdict = "无人脸";""",
              """                    status = "no_face"; msg = "画面里没有人脸";
                    verdict = "无人脸";
                    _inAttempt = false;""", 1)

# ---- skill check uses cached station description + current modeltype ----
t = t.replace("""                var stationDesc = _mesSnapshot?.StationDescription ?? "";
                var modelType = _mesSnapshot?.ModelType ?? "";""",
              """                var stationDesc = _mes?.Station?.Description ?? "";
                var modelType = _currentModelType;""", 1)

t = t.replace("""            var modelText = _mesSnapshot?.ModelType ?? "";""",
              """            var modelText = _currentModelType;""", 1)

# ---- QueryMes: refresh station info (manual) ----
i_start = t.index("        private void QueryMes()")
i_end = t.index("        /// <summary>Render the name into RGB565", i_start)
new_q = '''        /// <summary>
        /// 手动刷新站位信息（描述/线体）。机种不在这里取：按约定每次核验开始时才取。
        /// </summary>
        private void QueryMes()
        {
            try
            {
                if (_mes == null) _mes = new Mes.MesService(Mes.MesClientFactory.Create());
                var stationNo = _tbStationInfo?.Text?.Trim() ?? Mes.MesClientFactory.StationInfoNo;
                var st = _mes.RefreshStation(stationNo);

                Log("MES(" + st.Mode + ") 站位=" + (st.Description.Length > 0 ? st.Description : "-") +
                    (st.HasError ? " | 错误=" + st.Error : ""));

                Invoke(new Action(() => ApplyStationInfo(st)));
            }
            catch (Exception ex)
            {
                Log("MES 查询失败: " + ex.Message);
            }
        }

        /// <summary>把站位信息刷到顶栏。</summary>
        private void ApplyStationInfo(Mes.MesStationInfo st)
        {
            if (st == null) return;
            _lbMes.Text = st.HasError
                ? "MES(" + st.Mode + ") 错误: " + st.Error
                : st.StationNo + " · " + st.Description + (st.LineName.Length > 0 ? " · " + st.LineName : "");
            _lbMes.ForeColor = st.HasError ? Color.FromArgb(0xC0, 0x39, 0x2B) : Color.FromArgb(0x1A, 0x7F, 0x37);
        }

'''
t = t[:i_start] + new_q + t[i_end:]

p.write_text(t, encoding="utf-8")
print("mes timing wired; _mesSnapshot refs:", t.count("_mesSnapshot"))
