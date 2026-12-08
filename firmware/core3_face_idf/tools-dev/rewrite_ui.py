"""Rewrite the admin UI: clean header, tabbed pages, skill-verification as the hero page."""
from pathlib import Path

p = Path(r"F:\M5Stack\face-access\csharp\FaceAccessTool\MainForm.cs")
t = p.read_text(encoding="utf-8")

start = t.index("        private void BuildUi()")
end = t.index("        private void Log(string line)")

new_block = r'''        // ------------------------------------------------------------------ UI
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
            _tbStationInfo = new TextBox { Width = 78, Text = Mes.MesClientFactory.StationInfoNo, Font = UiFont(10F) };
            _tbStationWo = new TextBox { Width = 78, Text = Mes.MesClientFactory.StationWorkOrderNo, Font = UiFont(10F) };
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
            deviceBar.Controls.Add(dFlow);
            header.Controls.Add(deviceBar, 1, 0);
            root.Controls.Add(header, 0, 0);

            // ---------------- tabs ----------------
            var tabs = new TabControl { Dock = DockStyle.Fill, Font = UiFont(10F), Padding = new Point(14, 5) };
            tabs.TabPages.Add(BuildVerifyPage());
            tabs.TabPages.Add(BuildRecordsPage());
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

            // left: the person
            var personCard = Card("当站人员");
            var left = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 3 };
            left.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 62));
            left.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 38));
            left.RowStyles.Add(new RowStyle(SizeType.Absolute, 56));
            left.RowStyles.Add(new RowStyle(SizeType.Absolute, 34));
            left.RowStyles.Add(new RowStyle(SizeType.Percent, 100));

            _lbName = new Label { Text = "—", AutoSize = true, Font = UiFont(26F, FontStyle.Bold), ForeColor = Color.FromArgb(0x1A, 0x7F, 0x37) };
            _lbStaff = new Label { Text = "—", AutoSize = true, Font = UiFont(15F, FontStyle.Bold), ForeColor = Color.FromArgb(0x24, 0x5B, 0xB8) };
            _lbStatus = new Label { Text = "等待", AutoSize = true, Font = UiFont(12F, FontStyle.Bold), ForeColor = Color.FromArgb(0x66, 0x6C, 0x77) };
            left.Controls.Add(_lbName, 0, 0);
            left.Controls.Add(_lbStatus, 0, 1);
            left.Controls.Add(_lbStaff, 0, 2);

            _pic = new PictureBox
            {
                Dock = DockStyle.Fill,
                SizeMode = PictureBoxSizeMode.Zoom,
                BackColor = Color.FromArgb(0x1E, 0x22, 0x28),
                BorderStyle = BorderStyle.None
            };
            left.SetColumnSpan(_lbStatus, 1);
            left.Controls.Add(_pic, 1, 0);
            left.SetRowSpan(_pic, 3);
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

'''
t = t[:start] + new_block + t[end:]
p.write_text(t, encoding="utf-8")
print("BuildUi replaced; file lines:", t.count("\n") + 1)
