using System;
using System.Collections.Generic;
using System.Configuration;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Emgu.CV;
using Emgu.CV.CvEnum;
using Newtonsoft.Json.Linq;

namespace FaceAccessTool
{
    internal sealed class MainForm : Form
    {
        private readonly string _conn = Db.DefaultConnectionString;
        private readonly string _models = ConfigurationManager.AppSettings["ModelDir"]
                                          ?? @"F:\M5Stack\face-access\models";
        private readonly double _threshold = double.Parse(
            ConfigurationManager.AppSettings["Threshold"] ?? "0.45");
        private readonly double _minGap = double.Parse(
            ConfigurationManager.AppSettings["MinGap"] ?? "0.13");
        private readonly int _confirmFrames = int.Parse(
            ConfigurationManager.AppSettings["ConfirmFrames"] ?? "2");
        private readonly List<long> _recent = new List<long>();
        private double _lastGap = -1;
        private double _lastTop2 = -1;
        private readonly double _frontalYaw = double.Parse(
            ConfigurationManager.AppSettings["FrontalYaw"] ?? "0.18");
        private readonly int _minFacePx = int.Parse(
            ConfigurationManager.AppSettings["MinFacePx"] ?? "70");
        private readonly float _minDetScore = float.Parse(
            ConfigurationManager.AppSettings["MinDetScore"] ?? "0.8");
        private readonly bool _saveFrames = (ConfigurationManager.AppSettings["SaveFrames"] ?? "true") == "true";

        private static readonly string LogPath =
            Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "admin.log");
        private static readonly string FramesDir =
            ConfigurationManager.AppSettings["FramesDir"]
            ?? Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "frames");

        private Db _db;
        private FaceEngine _engine;
        private Dictionary<long, List<float[]>> _gallery = new Dictionary<long, List<float[]>>();
        private Dictionary<long, string> _names = new Dictionary<long, string>();
        private Dictionary<long, bool> _authorized = new Dictionary<long, bool>();
        private volatile bool _recognitionReady;   // DB + engine + gallery are usable
        private bool _loggedNotReady;
        private bool _mesInited;
        private System.Windows.Forms.Timer _dbRetry;

        private SerialLink _link;
        private System.Windows.Forms.Timer _heartbeat;   // keeps the device out of standby
        private Thread _worker;
        private volatile bool _running;

        private ComboBox _cbPort;
        private Button _btnRefreshPorts, _btnConnect, _btnPolicy;
        private NumericUpDown _numPause;
        private readonly int _pauseMinutes = int.Parse(
            ConfigurationManager.AppSettings["PauseMinutes"] ?? "30");

        // ---- MES ----
        private Mes.MesService _mes;          // 站位信息(启动一次) + 机种(每次核验一次)
        private string _currentModelType = "";   // 本次核验用到的机种
        private bool _inAttempt;               // 是否已进入一次核验（用于只取一次机种）
        private TextBox _tbStationInfo, _tbStationWo;
        private Button _btnMesQuery;
        private Label _lbMes, _lbModel;
        private Label _lbGallery, _lbStatus, _lbStaff, _lbSim, _lbName;
        private Label _lbSkill, _lbSkillDetail, _lbConn, _lbPermitInfo, _lbBatt;
        private DataGridView _gridPermits;
        private Skill.SkillGate _skill;
        private Skill.SkillResult _lastSkill;
        private string _lastLoggedStatus = "";
        private PictureBox _pic;
        private DataGridView _gridLog, _gridPersons;
        private TextBox _tbLog;

        public MainForm()
        {
            Text = "CoreS3 人脸门禁 · C# 管理端（.NET Framework 4.8）";
            Width = 1180;
            Height = 760;
            BuildUi();
            Shown += (s, e) => InitDb();
        }

        // ------------------------------------------------------------------ UI
        private static Font UiFont(float size, FontStyle style = FontStyle.Regular)
        {
            return new Font("Microsoft YaHei UI", size, style, GraphicsUnit.Point);
        }

        private static Label Caption(string text)
        {
            return new Label { Text = text, AutoSize = true, ForeColor = Color.FromArgb(0x66, 0x6C, 0x77), Margin = new Padding(0, 6, 6, 0) };
        }

        private GroupBox Card(string title)
        {
            return new GroupBox
            {
                Text = title,
                Dock = DockStyle.Fill,
                Font = UiFont(9F),
                ForeColor = Color.FromArgb(0x33, 0x3A, 0x44),
                Padding = new Padding(10, 8, 10, 10)
            };
        }

        private void BuildUi()
        {
            Font = UiFont(9F);
            BackColor = Color.FromArgb(0xF5, 0xF7, 0xFA);

            var root = new TableLayoutPanel { Dock = DockStyle.Fill, RowCount = 2, ColumnCount = 1, BackColor = Color.FromArgb(0xF5, 0xF7, 0xFA) };
            root.RowStyles.Add(new RowStyle(SizeType.Absolute, 118));
            root.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            Controls.Add(root);

            // ---------------- header: station + device, nothing else ----------------
            var header = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 1, Padding = new Padding(8, 6, 8, 0) };
            header.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 55));
            header.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 45));

            var stationBar = Card("站位 / 机种");
            var sFlow = new FlowLayoutPanel { Dock = DockStyle.Fill, WrapContents = false };
            _tbStationInfo = new TextBox { Width = 108, MaxLength = 32, Text = Mes.MesClientFactory.StationInfoNo, Font = new Font("Consolas", 11F) };
            _tbStationWo = new TextBox { Width = 108, MaxLength = 32, Text = Mes.MesClientFactory.StationWorkOrderNo, Font = new Font("Consolas", 11F) };
            _btnMesQuery = new Button { Text = "刷新", Width = 70, Height = 26 };
            _btnMesQuery.Click += (s, e) => Task.Run(() => QueryMes());
            _lbMes = new Label { Text = "未查询", AutoSize = true, Margin = new Padding(10, 7, 0, 0), Font = UiFont(10F), ForeColor = Color.FromArgb(0x33, 0x3A, 0x44) };
            sFlow.Controls.Add(Caption("描述站位"));
            sFlow.Controls.Add(_tbStationInfo);
            sFlow.Controls.Add(Caption("工单站位"));
            sFlow.Controls.Add(_tbStationWo);
            sFlow.Controls.Add(_btnMesQuery);
            sFlow.Controls.Add(_lbMes);
            stationBar.Controls.Add(sFlow);
            header.Controls.Add(stationBar, 0, 0);

            var deviceBar = Card("设备 / 策略");
            var dFlow = new FlowLayoutPanel { Dock = DockStyle.Fill, WrapContents = false };
            _cbPort = new ComboBox { Width = 90, DropDownStyle = ComboBoxStyle.DropDownList };
            _btnRefreshPorts = new Button { Text = "刷新", Width = 56, Height = 26 };
            _btnConnect = new Button { Text = "连接", Width = 70, Height = 26 };
            _numPause = new NumericUpDown { Minimum = 0, Maximum = 1440, Value = _pauseMinutes, Width = 60 };
            _btnPolicy = new Button { Text = "下发", Width = 56, Height = 26 };
            var btnResume = new Button { Text = "恢复", Width = 56, Height = 26 };
            _lbConn = new Label { Text = "未连接", AutoSize = true, Margin = new Padding(10, 7, 0, 0), Font = UiFont(10F), ForeColor = Color.Firebrick };

            _btnRefreshPorts.Click += (s, e) => RefreshPorts();
            _btnConnect.Click += (s, e) => ToggleConnect();
            _btnPolicy.Click += (s, e) => SendPolicy();
            btnResume.Click += (s, e) => SendResume();

            dFlow.Controls.Add(_cbPort);
            dFlow.Controls.Add(_btnRefreshPorts);
            dFlow.Controls.Add(_btnConnect);
            dFlow.Controls.Add(Caption("通过后暂停"));
            dFlow.Controls.Add(_numPause);
            dFlow.Controls.Add(Caption("分钟"));
            dFlow.Controls.Add(_btnPolicy);
            dFlow.Controls.Add(btnResume);
            dFlow.Controls.Add(_lbConn);
            _lbBatt = new Label { Text = "电量 —", AutoSize = true, Margin = new Padding(10, 7, 0, 0), Font = UiFont(10F), ForeColor = Color.FromArgb(0x33, 0x3A, 0x44) };
            dFlow.Controls.Add(_lbBatt);
            deviceBar.Controls.Add(dFlow);
            header.Controls.Add(deviceBar, 1, 0);
            root.Controls.Add(header, 0, 0);

            // ---------------- tabs ----------------
            var tabs = new TabControl { Dock = DockStyle.Fill, Font = UiFont(10F), Padding = new Point(14, 5) };
            tabs.TabPages.Add(BuildVerifyPage());
            tabs.TabPages.Add(BuildRecordsPage());
            tabs.TabPages.Add(BuildPermitsPage());
            tabs.TabPages.Add(BuildPeoplePage());
            tabs.TabPages.Add(BuildLogPage());
            root.Controls.Add(tabs, 0, 1);
        }

        /// <summary>Page 1: the only screen an operator needs - who is here, and may they work here.</summary>
        private TabPage BuildVerifyPage()
        {
            var page = new TabPage("当站核验") { BackColor = Color.White, Padding = new Padding(10) };

            var grid = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 1 };
            grid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 46));
            grid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 54));

            // left: the person - name, status, id, then a square photo underneath
            var personCard = Card("当站人员");
            var left = new TableLayoutPanel
            {
                Dock = DockStyle.Fill,
                ColumnCount = 1,
                RowCount = 4,
                Padding = new Padding(0)
            };
            left.RowStyles.Add(new RowStyle(SizeType.Absolute, 50));
            left.RowStyles.Add(new RowStyle(SizeType.Absolute, 28));
            left.RowStyles.Add(new RowStyle(SizeType.Absolute, 30));
            left.RowStyles.Add(new RowStyle(SizeType.Percent, 100));

            _lbName = new Label { Text = "—", AutoSize = true, Font = UiFont(24F, FontStyle.Bold), ForeColor = Color.FromArgb(0x1A, 0x7F, 0x37) };
            _lbStatus = new Label { Text = "等待", AutoSize = true, Font = UiFont(11F, FontStyle.Bold), ForeColor = Color.FromArgb(0x66, 0x6C, 0x77) };
            _lbStaff = new Label { Text = "StaffID —", AutoSize = true, Font = UiFont(13F, FontStyle.Bold), ForeColor = Color.FromArgb(0x24, 0x5B, 0xB8) };

            var photoHost = new Panel { Dock = DockStyle.Fill, BackColor = Color.Transparent };
            _pic = new PictureBox
            {
                Size = new Size(250, 250),
                SizeMode = PictureBoxSizeMode.Zoom,
                BackColor = Color.FromArgb(0x1E, 0x22, 0x28),
                Location = new Point(0, 4)
            };
            photoHost.Controls.Add(_pic);
            photoHost.Resize += (s, e) => { _pic.Left = Math.Max(0, (photoHost.Width - _pic.Width) / 2); };

            left.Controls.Add(_lbName, 0, 0);
            left.Controls.Add(_lbStatus, 0, 1);
            left.Controls.Add(_lbStaff, 0, 2);
            left.Controls.Add(photoHost, 0, 3);
            personCard.Controls.Add(left);
            grid.Controls.Add(personCard, 0, 0);

            // right: the verdict
            var verdictCard = Card("技能核验结论");
            var right = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 4 };
            right.RowStyles.Add(new RowStyle(SizeType.Absolute, 78));
            right.RowStyles.Add(new RowStyle(SizeType.Absolute, 30));
            right.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            right.RowStyles.Add(new RowStyle(SizeType.Absolute, 26));

            _lbSkill = new Label { Text = "等待核验", AutoSize = true, Font = UiFont(30F, FontStyle.Bold), ForeColor = Color.FromArgb(0x8A, 0x93, 0x9E) };
            _lbModel = new Label { Text = "机种：—", AutoSize = true, Font = UiFont(11F) };
            _lbSkillDetail = new Label { Text = "", AutoSize = true, Font = UiFont(9F), ForeColor = Color.FromArgb(0x66, 0x6C, 0x77) };
            _lbSim = new Label { Text = "", AutoSize = true, Font = UiFont(9F), ForeColor = Color.FromArgb(0x8A, 0x93, 0x9E) };

            right.Controls.Add(_lbSkill, 0, 0);
            right.Controls.Add(_lbModel, 0, 1);
            right.Controls.Add(_lbSkillDetail, 0, 2);
            right.Controls.Add(_lbSim, 0, 3);
            verdictCard.Controls.Add(right);
            grid.Controls.Add(verdictCard, 1, 0);

            page.Controls.Add(grid);
            return page;
        }

        private TabPage BuildRecordsPage()
        {
            var page = new TabPage("识别记录") { BackColor = Color.White, Padding = new Padding(10) };
            _gridLog = MakeGrid(new[] { "时间", "帧", "结论", "StaffID", "姓名", "技能核验", "相似度", "耗时ms" });
            page.Controls.Add(_gridLog);
            return page;
        }

        /// <summary>Page 3: the permit list pulled once for this station (no network during verification).</summary>
        private TabPage BuildPermitsPage()
        {
            var page = new TabPage("本站许可") { BackColor = Color.White, Padding = new Padding(10) };
            var lay = new TableLayoutPanel { Dock = DockStyle.Fill, RowCount = 2, ColumnCount = 1 };
            lay.RowStyles.Add(new RowStyle(SizeType.Absolute, 34));
            lay.RowStyles.Add(new RowStyle(SizeType.Percent, 100));

            var bar = new FlowLayoutPanel { Dock = DockStyle.Fill };
            var btn = new Button { Text = "从服务器重新拉取", Width = 140, Height = 26 };
            btn.Click += (s, e) => Task.Run(() => RefreshPermits(true));
            _lbPermitInfo = new Label { Text = "本站许可：未加载", AutoSize = true, Margin = new Padding(10, 7, 0, 0) };
            bar.Controls.Add(btn);
            bar.Controls.Add(_lbPermitInfo);
            lay.Controls.Add(bar, 0, 0);

            _gridPermits = MakeGrid(new[] { "StaffID", "姓名", "站位", "机种", "有效期至", "来源" });
            lay.Controls.Add(_gridPermits, 0, 1);
            page.Controls.Add(lay);
            return page;
        }

        private TabPage BuildPeoplePage()
        {
            var page = new TabPage("人员与授权") { BackColor = Color.White, Padding = new Padding(10) };
            var lay = new TableLayoutPanel { Dock = DockStyle.Fill, RowCount = 2, ColumnCount = 1 };
            lay.RowStyles.Add(new RowStyle(SizeType.Absolute, 34));
            lay.RowStyles.Add(new RowStyle(SizeType.Percent, 100));

            var bar = new FlowLayoutPanel { Dock = DockStyle.Fill };
            var reload = new Button { Text = "从数据库重载", Width = 120, Height = 26 };
            reload.Click += (s, e) => Task.Run(() => LoadGallery());
            var build = new Button { Text = "重建特征库", Width = 110, Height = 26 };
            build.Click += (s, e) => Task.Run(() => BuildEmbeddings(0));
            _lbGallery = new Label { Text = "人脸库：—", AutoSize = true, Margin = new Padding(10, 7, 0, 0) };
            bar.Controls.Add(reload);
            bar.Controls.Add(build);
            bar.Controls.Add(_lbGallery);
            lay.Controls.Add(bar, 0, 0);

            _gridPersons = MakeGrid(new[] { "StaffID", "工号", "姓名", "已授权", "模板数" });
            lay.Controls.Add(_gridPersons, 0, 1);
            page.Controls.Add(lay);
            return page;
        }

        private TabPage BuildLogPage()
        {
            var page = new TabPage("日志") { BackColor = Color.White, Padding = new Padding(10) };
            _tbLog = new TextBox
            {
                Dock = DockStyle.Fill,
                Multiline = true,
                ScrollBars = ScrollBars.Vertical,
                ReadOnly = true,
                BorderStyle = BorderStyle.None,
                Font = new Font("Consolas", 9F)
            };
            page.Controls.Add(_tbLog);
            return page;
        }

        private static DataGridView MakeGrid(string[] headers)
        {
            var g = new DataGridView
            {
                Dock = DockStyle.Fill,
                ReadOnly = true,
                AllowUserToAddRows = false,
                AutoSizeColumnsMode = DataGridViewAutoSizeColumnsMode.Fill,
                RowHeadersVisible = false,
                BorderStyle = BorderStyle.None,
                BackgroundColor = Color.White,
                GridColor = Color.FromArgb(0xE6, 0xEA, 0xEF),
                EnableHeadersVisualStyles = false,
                SelectionMode = DataGridViewSelectionMode.FullRowSelect
            };
            g.ColumnHeadersDefaultCellStyle.BackColor = Color.FromArgb(0xF2, 0xF4, 0xF7);
            g.ColumnHeadersDefaultCellStyle.ForeColor = Color.FromArgb(0x33, 0x3A, 0x44);
            g.ColumnHeadersDefaultCellStyle.Font = UiFont(9F, FontStyle.Bold);
            g.DefaultCellStyle.Font = UiFont(9F);
            g.DefaultCellStyle.SelectionBackColor = Color.FromArgb(0xE8, 0xF1, 0xFF);
            g.DefaultCellStyle.SelectionForeColor = Color.Black;
            g.Columns.Clear();
            foreach (var h in headers) g.Columns.Add(h, h);
            return g;
        }

        private void Log(string line)
        {
            if (InvokeRequired) { BeginInvoke(new Action(() => Log(line))); return; }
            var stamped = DateTime.Now.ToString("HH:mm:ss") + "  " + line;
            _tbLog.AppendText(stamped + Environment.NewLine);
            try { File.AppendAllText(LogPath, stamped + Environment.NewLine); } catch { }
        }

        // ---------------------------------------------------------------- data
        private void InitDb()
        {
            RefreshPorts();

            // The device link is INDEPENDENT of the database. Connect first and start
            // the heartbeat: if MySQL is down the terminal must still wake up and the
            // operator must see an explicit "recognition unavailable" instead of a
            // terminal that silently stays in standby.
            if (ConfigurationManager.AppSettings["AutoConnect"] == "true" && !_running)
                ToggleConnect();

            StartRecognitionWorker();
        }

        private void StartRecognitionWorker()
        {
            Task.Run(() =>
            {
                try
                {
                    InitRecognitionOnce();
                }
                catch (Exception ex)
                {
                    OnRecognitionFailed(ex);
                }
            });
        }

        /// <summary>DB + engine + gallery + MES/permits. Safe to call again after a failure.</summary>
        private void InitRecognitionOnce()
        {
            _db = new Db(_conn);
            _db.EnsureSchema();
            int photos = _db.PhotoCount();
            int embs = _db.EmbeddingCount();
            _engine = new FaceEngine(_models);

            if (!_mesInited)
            {
                _mesInited = true;
                _mes = new Mes.MesService(Mes.MesClientFactory.Create());
                _skill = Skill.SkillGate.Create();
                Log("MES 模式: " + _mes.Mode + " · 技能策略: " + _skill.Mode);
                var st = _mes.RefreshStation(Mes.MesClientFactory.StationInfoNo);
                Invoke(new Action(() => ApplyStationInfo(st)));
                Log(st.HasError ? "MES 站位信息失败: " + st.Error
                                : "MES 站位信息: " + st.Description + " (" + st.StationNo + ")");
                if (_skill.UsesPermits) RefreshPermits(false);
            }

            _recognitionReady = true;
            _loggedNotReady = false;
            Log("数据库连接成功，图源 " + photos + " 张，已有特征 " + embs + " 条");
            Log("正面门控：yaw < " + _frontalYaw.ToString("F2") +
                "，人脸宽 >= " + _minFacePx + "px，置信 >= " + _minDetScore.ToString("F2"));

            if (embs > 0) LoadGallery();
            else Log("特征库为空：点「构建特征库」生成（约 16ms/张）");
        }

        private void OnRecognitionFailed(Exception ex)
        {
            _recognitionReady = false;
            _engine = null;
            _db = null;
            Log("数据库/识别初始化失败: " + ex.Message);
            Log("设备连接与心跳不受影响（终端会保持唤醒）；20 秒后自动重试，或点「从数据库重载」");
            try
            {
                Invoke(new Action(() =>
                {
                    _lbGallery.Text = "数据库不可用，20 秒后自动重试";
                    _lbGallery.ForeColor = Color.Firebrick;
                }));
            }
            catch { /* window already closing */ }
            ScheduleRecognitionRetry();
        }

        private void ScheduleRecognitionRetry()
        {
            try
            {
                Invoke(new Action(() =>
                {
                    if (_dbRetry == null)
                    {
                        _dbRetry = new System.Windows.Forms.Timer { Interval = 20000 };
                        _dbRetry.Tick += (s, e) =>
                        {
                            _dbRetry.Stop();
                            StartRecognitionWorker();
                        };
                    }
                    _dbRetry.Start();
                }));
            }
            catch { /* window already closing */ }
        }

        private void BuildEmbeddings(int limit)
        {
            if (_db == null || _engine == null) { Log("数据库/模型未就绪"); return; }
            var sw = System.Diagnostics.Stopwatch.StartNew();
            int ok = 0, fail = 0;
            var rows = _db.Templates(limit).ToList();
            Log("开始构建特征库：" + rows.Count + " 张模板");
            foreach (var row in rows)
            {
                using (var img = _engine.Decode(row.Image))
                {
                    if (img == null) { fail++; continue; }
                    Rectangle box; float sc;
                    var vec = _engine.EmbedLargest(img, out box, out sc);
                    if (vec == null) { fail++; continue; }
                    _db.UpsertEmbedding(row.StaffId, row.FaceIndex, row.Source, vec);
                    ok++;
                }
            }
            Log("特征库完成：成功 " + ok + "，失败 " + fail + "，用时 " + sw.ElapsedMilliseconds + " ms");
            LoadGallery();
        }

        private void LoadGallery()
        {
            if (_db == null) return;
            var gallery = _db.LoadEmbeddings();
            var names = _db.StaffNames();
            var auth = _db.Authorizations();
            _gallery = gallery;
            _names = names;
            _authorized = auth;
            Invoke(new Action(() =>
            {
                _lbGallery.Text = "特征: " + gallery.Count + " 人 / 阈值 " + _threshold.ToString("F2");
                _lbGallery.ForeColor = Color.FromArgb(0x33, 0x3A, 0x44);
                FillPersons();
            }));
            Log("人脸库已加载：" + gallery.Count + " 人，模板共 " +
                gallery.Values.Sum(v => v.Count) + " 条");

            // (serial auto-connect now happens in InitDb, before the DB is touched)
        }

        private void FillPersons()
        {
            _gridPersons.Rows.Clear();
            foreach (var kv in _gallery.OrderBy(k => k.Key))
            {
                bool authorized;
                _authorized.TryGetValue(kv.Key, out authorized);
                string name;
                _names.TryGetValue(kv.Key, out name);
                _gridPersons.Rows.Add(kv.Key.ToString(), "", name ?? "",
                                      authorized ? "是" : "否", kv.Value.Count.ToString());
            }
        }

        // -------------------------------------------------------------- serial
        private void RefreshPorts()
        {
            _cbPort.Items.Clear();
            var names = SerialLink.PortNames();
            foreach (var p in names) _cbPort.Items.Add(p);
            if (_cbPort.Items.Count > 0)
            {
                var preferred = ConfigurationManager.AppSettings["Port"];
                var idx = preferred == null ? -1 : _cbPort.Items.IndexOf(preferred);
                _cbPort.SelectedIndex = idx >= 0 ? idx : 0;
            }
            Log("串口：" + string.Join(", ", names) + "（已选 " + _cbPort.Text + "）");
        }

        private void ToggleConnect()
        {
            if (_running) { StopWorker(); return; }
            if (_cbPort.SelectedItem == null) { Log("没有可用串口"); return; }
            try
            {
                _link = new SerialLink(_cbPort.SelectedItem.ToString(), 921600);
                _running = true;
                _worker = new Thread(WorkerLoop) { IsBackground = true };
                _worker.Start();
                _btnConnect.Text = "断开";
                _lbConn.Text = "已连接 " + _cbPort.SelectedItem;
                StartHeartbeat();
                _lbConn.ForeColor = Color.FromArgb(0x1A, 0x7F, 0x37);
                Log("已连接 " + _cbPort.SelectedItem + "，等待设备推图");
                SendPolicy();   // tell the device how long to pause after a pass
            }
            catch (Exception ex)
            {
                Log("串口打开失败: " + ex.Message);
            }
        }

        private void StopWorker()
        {
            _running = false;
            _worker = null;
            if (_link != null) { _link.Dispose(); _link = null; }
            StopHeartbeat();
            _btnConnect.Text = "连接";
            _lbConn.Text = "未连接";
            _lbConn.ForeColor = Color.Firebrick;
            Log("已断开");
        }

        private void WorkerLoop()
        {
            var parser = new FrameParser();
            while (_running)
            {
                try
                {
                    var chunk = _link.ReadSome(200);
                    if (chunk.Length == 0) continue;
                    foreach (var ev in parser.Feed(chunk))
                    {
                        var img = ev as ImageFrame;
                        if (img != null) { HandleImage(img); continue; }
                        var msg = ev as ControlMessage;
                        if (msg != null) HandleControl(msg.Payload);
                    }
                }
                catch (Exception ex)
                {
                    Log("串口读取中断: " + ex.Message);
                    break;
                }
            }
        }

        private void HandleControl(JObject payload)
        {
            var ev = payload.Value<string>("ev");
            if (ev == "ready")
                Log("设备就绪: fw=" + payload.Value<string>("fw") +
                    " serial=" + payload.Value<string>("serial"));
            else if (ev == "camera")
                Log("摄像头就绪: " + payload.Value<string>("format") +
                    " " + payload.Value<string>("w") + "x" + payload.Value<string>("h"));
            else if (ev == "wake")
                Log("设备已从待机唤醒");
            else if (ev == "pong")
            {
                // keepalive acknowledgement: intentionally silent
            }
            else if (ev == "batt")
            {
                int mv = payload.Value<int?>("mv") ?? 0;
                int pct = payload.Value<int?>("pct") ?? 0;
                bool chg = (payload.Value<int?>("chg") ?? 0) != 0;
                Invoke(new Action(() =>
                {
                    _lbBatt.Text = "电量 " + pct + "% · " + (mv / 1000.0).ToString("F2") + "V" +
                                   (chg ? " 充电中" : "");
                    _lbBatt.ForeColor = pct <= 15 ? Color.Firebrick : Color.FromArgb(0x1A, 0x7F, 0x37);
                }));
                Log("设备电量: " + pct + "% (" + mv + " mV)" + (chg ? " 充电中" : ""));
            }
            else if (ev == "policy")
                Log("设备已确认策略：通过后暂停 " + payload.Value<int>("pause_min") + " 分钟");
            else
                Log("设备消息: " + payload.ToString(Newtonsoft.Json.Formatting.None));
        }

        private void HandleImage(ImageFrame frame)
        {
            // Recognition unavailable (DB/model/gallery not ready): answer the frame so the
            // terminal keeps cycling instead of waiting for its 4 s timeout.
            if (!_recognitionReady || _engine == null || _gallery == null || _gallery.Count == 0)
            {
                if (!_loggedNotReady)
                {
                    _loggedNotReady = true;
                    Log("识别不可用（数据库/人脸库未就绪），已回包 unknown 让设备继续循环");
                }
                try
                {
                    _link?.Write(FrameParser.EncodeResult(frame.Seq, "unknown", null, null,
                                                          "none", "recognition not ready", _threshold));
                }
                catch { }
                try
                {
                    BeginInvoke(new Action(() =>
                    {
                        _lbStatus.Text = "识别不可用（数据库未就绪）";
                        _lbStatus.ForeColor = Color.Firebrick;
                    }));
                }
                catch { }
                return;
            }
            _loggedNotReady = false;
            var sw = System.Diagnostics.Stopwatch.StartNew();
            string status, action = "none", msg;
            long? staffId = null;
            double? sim = null;
            Rectangle box = Rectangle.Empty;
            PointF[] pts = null;
            float detScore = 0f;
            double yaw = 1.0;
            string verdict;

            using (var img = _engine.Decode(frame.Jpeg))
            {
                if (img == null)
                {
                    status = "bad_image"; msg = "图片解码失败";
                    verdict = "图片损坏";
                }
                else if (!_engine.DetectLargest(img, out box, out detScore, out pts))
                {
                    status = "no_face"; msg = "画面里没有人脸";
                    verdict = "无人脸";
                    _inAttempt = false;
                }
                else
                {
                    yaw = FaceEngine.Yaw(pts);
                    // 正面且完整入镜才判定：脸被画面切边时对齐会变形，识别必然不可靠
                    bool insideFrame = box.X > 6 && box.Y > 6 &&
                                       box.Right < img.Width - 6 && box.Bottom < img.Height - 6;
                    bool frontal = insideFrame && yaw <= _frontalYaw &&
                                   box.Width >= _minFacePx && detScore >= _minDetScore;
                    if (!frontal)
                    {
                        status = "no_face";
                        msg = "非正面或太小";
                        verdict = insideFrame ? "等待正面" : "脸未完整入镜";
                        _inAttempt = false;   // 下次进入正面帧时重新取机种
                    }
                    else
                    {
                        // 每次开始一次核验时，刷新一次机种（工单可能已换线）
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

                        var vec = _engine.Embed(img, pts);
                        // 收集每个人最高分，取第一名与第二名算差距
                        long bestId = 0;
                        double best = -1, second = -1;
                        foreach (var kv in _gallery)
                        {
                            double perPerson = -1;
                            foreach (var tpl in kv.Value)
                            {
                                double s = FaceEngine.Cosine(tpl, vec);
                                if (s > perPerson) perPerson = s;
                            }
                            if (perPerson > best)
                            {
                                second = best; best = perPerson; bestId = kv.Key;
                            }
                            else if (perPerson > second)
                            {
                                second = perPerson;
                            }
                        }
                        sim = Math.Round(best, 4);
                        double gap = best - second;
                        _lastGap = gap;
                        _lastTop2 = second;

                        // 绝对下限 + 与第二名的差距（冒充者的差距最大只有 0.109）
                        bool candidate = best >= _threshold && gap >= _minGap;

                        // 投票窗口：最近 3 次正面帧里命中 2 次即确认。
                        // 设备端约有一半的帧检不到脸，严格"连续"会被丢帧打断。
                        _recent.Add(candidate ? bestId : 0);
                        while (_recent.Count > 3) _recent.RemoveAt(0);
                        int hits = candidate ? _recent.Count(v => v == bestId) : 0;

                        if (candidate && hits >= _confirmFrames)
                        {
                            staffId = bestId;
                            _recent.Clear();
                            bool authorized;
                            _authorized.TryGetValue(bestId, out authorized);
                            status = authorized ? "authorized" : "denied";
                            action = authorized ? "open" : "alarm";
                            msg = authorized ? "已授权" : "未授权";
                            verdict = "通过";
                        }
                        else if (candidate)
                        {
                            status = "verifying"; action = "none"; msg = "确认中";
                            verdict = "确认中 " + hits + "/" + _confirmFrames;
                        }
                        else
                        {
                            status = "unknown"; action = "none"; msg = "未识别";
                            verdict = "未识别";
                        }
                    }

                    // 保存带框的画面，便于事后核对
                    if (_saveFrames) SaveFrame(frame, img, box);
                }
            }

            sw.Stop();
            // 姓名只来自数据库，工具不录入、不修改
            string personName = "";
            if (staffId.HasValue)
                _names.TryGetValue(staffId.Value, out personName);
            if (personName == null) personName = "";

            // ---- 技能核验：站位描述 + 人员ID + 姓名 + 机种 交给外部 API，用它的结论 ----
            Skill.SkillResult skill = null;
            if (status == "authorized" && staffId.HasValue)
            {
                var stationDesc = _mes?.Station?.Description ?? "";
                var modelType = _currentModelType;
                try
                {
                    skill = _skill.Evaluate(stationDesc, staffId.Value, personName, modelType);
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

            var reply = FrameParser.EncodeResult(frame.Seq, status, staffId, sim, action, msg, _threshold);
            try
            {
                _link.Write(reply);
                if (status == "authorized" && staffId.HasValue)
                    SendNameBanner(personName.Length == 0 ? staffId.Value.ToString() : personName);
            }
            catch (Exception ex) { Log("回写失败: " + ex.Message); }

            var staffText = staffId.HasValue ? staffId.Value.ToString() : "-";
            var simText = sim.HasValue ? sim.Value.ToString("F3") : "";
            var modelText = _currentModelType;
            var skillText = skill == null ? "-" :
                            (skill.HasError ? "核验失败" : (skill.Qualified ? "具备技能" : "不具备技能"));
            var skillMsg = skill?.Message ?? "";
            var skillMode = skill?.Mode ?? (_skill?.Mode ?? "");
            var skillErr = skill?.HasError == true;

            // event-level log: recognised person or a state change (not every empty frame)
            var eventText = (staffId.HasValue
                ? "[识别] " + (personName.Length > 0 ? personName : "?")
                : "[状态] " + verdict);
            if (staffId.HasValue || status != _lastLoggedStatus)
            {
                _lastLoggedStatus = status;
                Log(eventText + (staffId.HasValue ? " ID=" + staffId.Value : "") +
                    (skill == null ? "" : " | 技能=" + skillText +
                     (skill.HasError ? " 错误=" + skill.Message : "")) +
                    (sim.HasValue ? " sim=" + simText : "") +
                    " (" + sw.ElapsedMilliseconds + "ms)");
            }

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
            }));
        }

        /// <summary>Show the frame in the UI (with the detected face box) and keep it on disk.</summary>
        private void SaveFrame(ImageFrame frame, Mat bgr, Rectangle box)
        {
            Bitmap bmp = null;
            try
            {
                // Square crop centred on the face (head + a little shoulder), so the
                // preview is a clean 1:1 portrait instead of a letterboxed rectangle.
                int cx = box.IsEmpty ? bgr.Width / 2 : box.X + box.Width / 2;
                int cy = box.IsEmpty ? bgr.Height / 2 : box.Y + box.Height / 2;
                int side = box.IsEmpty ? Math.Min(bgr.Width, bgr.Height)
                                       : (int)(Math.Max(box.Width, box.Height) * 1.9);
                side = Math.Max(48, Math.Min(side, Math.Min(bgr.Width, bgr.Height)));
                int x0 = Math.Max(0, Math.Min(cx - side / 2, bgr.Width - side));
                int y0 = Math.Max(0, Math.Min(cy - side / 2, bgr.Height - side));

                Mat square = new Mat(bgr, new Rectangle(x0, y0, side, side));
                Mat annotated = square.Clone();
                if (!box.IsEmpty)
                {
                    var local = new Rectangle(box.X - x0, box.Y - y0, box.Width, box.Height);
                    CvInvoke.Rectangle(annotated, local, new Emgu.CV.Structure.MCvScalar(0, 255, 0), 2);
                }
                Mat src = annotated;

                byte[] buf = CvInvoke.Imencode(".jpg", src);
                if (annotated != null) annotated.Dispose();

                using (var ms = new MemoryStream(buf))
                using (var decoded = new Bitmap(Image.FromStream(ms)))
                {
                    bmp = new Bitmap(decoded);
                }

                Directory.CreateDirectory(FramesDir);
                bmp.Save(Path.Combine(FramesDir, $"frame_{frame.Seq:0000}.jpg"),
                         System.Drawing.Imaging.ImageFormat.Jpeg);

                var shown = new Bitmap(bmp);
                BeginInvoke(new Action(() =>
                {
                    var old = _pic.Image;
                    _pic.Image = shown;
                    if (old != null) old.Dispose();
                }));
            }
            catch (Exception ex)
            {
                Log("画面处理失败: " + ex.Message);
            }
            finally
            {
                bmp?.Dispose();
            }
        }

        



        /// <summary>
        /// The device goes to standby after 8 s without inbound traffic. A 3 s ping
        /// keeps it awake while this tool is running; when the tool closes, the
        /// device stops capturing and dims on its own.
        /// </summary>
        private void StartHeartbeat()
        {
            StopHeartbeat();
            _heartbeat = new System.Windows.Forms.Timer { Interval = 3000 };
            _heartbeat.Tick += (s, e) => SendRaw("{\"cmd\":\"ping\"}");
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
            try { _link.Write(System.Text.Encoding.UTF8.GetBytes(json + "\n")); }
            catch { /* device unplugged: the reader thread will report it */ }
        }

        /// <summary>Push the "pause after pass" policy to the device.</summary>
        private void SendPolicy()
        {
            if (_link == null) { Log("先连接设备"); return; }
            int minutes = (int)(_numPause?.Value ?? _pauseMinutes);
            var line = "{\"cmd\":\"policy\",\"pause_min\":" + minutes + "}\n";
            try
            {
                _link.Write(System.Text.Encoding.UTF8.GetBytes(line));
                Log("已下发策略：识别通过后暂停 " + minutes + " 分钟");
            }
            catch (Exception ex)
            {
                Log("策略下发失败: " + ex.Message);
            }
        }

        /// <summary>Cancel the post-pass pause immediately.</summary>
        private void SendResume()
        {
            if (_link == null) { Log("先连接设备"); return; }
            try
            {
                _link.Write(System.Text.Encoding.UTF8.GetBytes("{\"cmd\":\"resume\"}\n"));
                Log("已请求设备立即恢复扫描");
            }
            catch (Exception ex)
            {
                Log("恢复请求失败: " + ex.Message);
            }
        }

        /// <summary>Ask MES for the station description and the active work order's model type.</summary>
        /// <summary>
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

        /// <summary>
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

        /// <summary>把站位信息刷到顶栏。</summary>
        private void ApplyStationInfo(Mes.MesStationInfo st)
        {
            if (st == null) return;
            _lbMes.Text = st.HasError
                ? "MES(" + st.Mode + ") 错误: " + st.Error
                : st.StationNo + " · " + st.Description + (st.LineName.Length > 0 ? " · " + st.LineName : "");
            _lbMes.ForeColor = st.HasError ? Color.FromArgb(0xC0, 0x39, 0x2B) : Color.FromArgb(0x1A, 0x7F, 0x37);
        }

        /// <summary>Render the name into RGB565 and push it to the device (no CJK font on board).</summary>
        private void SendNameBanner(string text)
        {
            const int W = 300, H = 56;
            if (string.IsNullOrWhiteSpace(text)) return;
            try
            {
                using (var bmp = new Bitmap(W, H, System.Drawing.Imaging.PixelFormat.Format24bppRgb))
                using (var g = Graphics.FromImage(bmp))
                {
                    g.Clear(Color.FromArgb(0x10, 0x18, 0x20));
                    g.TextRenderingHint = System.Drawing.Text.TextRenderingHint.AntiAliasGridFit;
                    using (var f = new Font("Microsoft YaHei", 26, FontStyle.Bold, GraphicsUnit.Pixel))
                    using (var br = new SolidBrush(Color.FromArgb(0x9B, 0xFF, 0x9B)))
                    {
                        var sz = g.MeasureString(text, f);
                        g.DrawString(text, f, br, (W - sz.Width) / 2f, (H - sz.Height) / 2f);
                    }

                    var rgb = new byte[W * H * 2];
                    int i = 0;
                    for (int y = 0; y < H; y++)
                        for (int x = 0; x < W; x++)
                        {
                            var c = bmp.GetPixel(x, y);
                            ushort v = (ushort)(((c.R >> 3) << 11) | ((c.G >> 2) << 5) | (c.B >> 3));
                            rgb[i++] = (byte)(v & 0xFF);
                            rgb[i++] = (byte)(v >> 8);
                        }

                    _link.Write(FrameParser.EncodeNameFrame(rgb, W, H));
                }
            }
            catch (Exception ex)
            {
                Log("名字横幅发送失败: " + ex.Message);
            }
        }

        protected override void OnFormClosing(FormClosingEventArgs e)
        {
            _running = false;
            base.OnFormClosing(e);
        }
    }
}
