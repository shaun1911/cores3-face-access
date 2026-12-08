"""Wire the external skill API into the decision, and refresh the new UI elements."""
from pathlib import Path

p = Path(r"F:\M5Stack\face-access\csharp\FaceAccessTool\MainForm.cs")
t = p.read_text(encoding="utf-8")

# 1) skill check before replying to the device
old = "            var reply = FrameParser.EncodeResult(frame.Seq, status, staffId, sim, action, msg, _threshold);"
new = '''            // ---- 技能核验：站位描述 + 人员ID + 姓名 + 机种 交给外部 API，用它的结论 ----
            Skill.SkillResult skill = null;
            if (status == "authorized" && staffId.HasValue)
            {
                var stationDesc = _mesSnapshot?.StationDescription ?? "";
                var modelType = _mesSnapshot?.ModelType ?? "";
                try
                {
                    skill = _skill.Check(stationDesc, staffId.Value, personName, modelType);
                }
                catch (Exception ex)
                {
                    skill = new Skill.SkillResult { HasError = true, Mode = _skill.Mode, Message = ex.Message };
                }
                _lastSkill = skill;

                if (skill.HasError)
                {
                    status = "denied"; action = "alarm"; msg = "技能核验失败"; verdict = "核验失败";
                }
                else if (!skill.Qualified)
                {
                    status = "denied"; action = "alarm"; msg = "不具备该站技能"; verdict = "不具备技能";
                }
                else
                {
                    verdict = "具备技能";
                }
            }

            var reply = FrameParser.EncodeResult(frame.Seq, status, staffId, sim, action, msg, _threshold);'''
if old in t:
    t = t.replace(old, new, 1)
    print("skill gate inserted")
else:
    print("WARN: reply anchor not found")

# 2) new UI refresh block
old_ui = '''            var staffText = staffId.HasValue ? staffId.Value.ToString() : "-";
            var simText = sim.HasValue ? sim.Value.ToString("F3") : "";
            BeginInvoke(new Action(() =>
            {
                _lbStatus.Text = verdict;
                _lbStatus.ForeColor = status == "authorized" ? Color.SeaGreen :
                                      status == "verifying" ? Color.RoyalBlue :
                                      status == "unknown" ? Color.DarkOrange : Color.Firebrick;
                _lbName.Text = personName.Length > 0 ? personName : "—";
                _lbStaff.Text = staffText == "-" ? "—" : staffText;
                _lbSim.Text = sim.HasValue ? sim.Value.ToString("F4") : "—";
                _lbMs.Text = sw.ElapsedMilliseconds + " ms";
                _lbHint.Text = detail;
                _gridLog.Rows.Insert(0, DateTime.Now.ToString("HH:mm:ss"), frame.Seq.ToString(),
                    frame.Jpeg.Length + "B", verdict, staffText, personName, simText,
                    sw.ElapsedMilliseconds.ToString());
                if (_gridLog.Rows.Count > 500) _gridLog.Rows.RemoveAt(500);
            }));'''
new_ui = '''            var staffText = staffId.HasValue ? staffId.Value.ToString() : "-";
            var simText = sim.HasValue ? sim.Value.ToString("F3") : "";
            var modelText = _mesSnapshot?.ModelType ?? "";
            var skillText = skill == null ? "-" :
                            (skill.HasError ? "核验失败" : (skill.Qualified ? "具备技能" : "不具备技能"));
            var skillMsg = skill?.Message ?? "";
            var skillMode = skill?.Mode ?? (_skill?.Mode ?? "");
            var skillErr = skill?.HasError == true;

            BeginInvoke(new Action(() =>
            {
                _lbStatus.Text = verdict + (sim.HasValue ? "   sim " + sim.Value.ToString("F3") : "");
                _lbStatus.ForeColor = status == "authorized" ? Color.FromArgb(0x1A, 0x7F, 0x37) :
                                      status == "verifying" ? Color.FromArgb(0x24, 0x5B, 0xB8) :
                                      status == "unknown" ? Color.FromArgb(0xB2, 0x6B, 0x00) :
                                      Color.FromArgb(0xC0, 0x39, 0x2B);

                _lbName.Text = personName.Length > 0 ? personName : "—";
                _lbStaff.Text = staffText == "-" ? "StaffID —" : "StaffID " + staffText;

                bool ok = skill != null && skill.Qualified && !skill.HasError;
                bool ng = skill != null && (skill.HasError || !skill.Qualified);
                _lbSkill.Text = skill == null ? "等待核验" : (ok ? "具备技能" : (skillErr ? "核验失败" : "不具备技能"));
                _lbSkill.ForeColor = ok ? Color.FromArgb(0x1A, 0x7F, 0x37) :
                                    ng ? Color.FromArgb(0xC0, 0x39, 0x2B) :
                                         Color.FromArgb(0x8A, 0x93, 0x9E);
                _lbModel.Text = "机种：" + (modelText.Length > 0 ? modelText : "—");
                _lbSkillDetail.Text = skill == null
                    ? "通过后自动向技能接口核验（站位描述 / 人员ID / 姓名 / 机种）"
                    : "接口 " + skillMode + "：" + skillMsg;
                _lbSim.Text = "帧 #" + frame.Seq + " · " + frame.Jpeg.Length + "B · " + sw.ElapsedMilliseconds + "ms";

                _gridLog.Rows.Insert(0, DateTime.Now.ToString("HH:mm:ss"), frame.Seq.ToString(),
                    verdict, staffText, personName, skillText, simText,
                    sw.ElapsedMilliseconds.ToString());
                if (_gridLog.Rows.Count > 500) _gridLog.Rows.RemoveAt(500);
            }));'''
if old_ui in t:
    t = t.replace(old_ui, new_ui, 1)
    print("UI refresh block replaced")
else:
    print("WARN: UI block not found")

# 3) people grid got a new 工号 column
t = t.replace('_gridPersons.Rows.Add(kv.Key.ToString(), name ?? "",\n                                      authorized ? "是" : "否", kv.Value.Count.ToString());',
              '_gridPersons.Rows.Add(kv.Key.ToString(), "", name ?? "",\n                                      authorized ? "是" : "否", kv.Value.Count.ToString());', 1)

# 4) verdict default text for no-face frames
t = t.replace('string status, action = "none", msg;', 'string status, action = "none", msg;', 1)

p.write_text(t, encoding="utf-8")
print("done")
