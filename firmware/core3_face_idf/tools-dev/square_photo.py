"""Move the photo below the person info and make it a square crop."""
from pathlib import Path

p = Path(r"F:\M5Stack\face-access\csharp\FaceAccessTool\MainForm.cs")
t = p.read_text(encoding="utf-8")

# ---------- layout: vertical stack (name / status / staff id / square photo) ----------
start = t.index("            // left: the person")
end = t.index("            // right: the verdict")
new_left = '''            // left: the person - name, status, id, then a square photo underneath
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
                Size = new Size(200, 200),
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

'''
t = t[:start] + new_left + t[end:]

# ---------- square crop in SaveFrame ----------
old = """                Mat src = bgr;
                Mat annotated = null;
                if (!box.IsEmpty)
                {
                    annotated = bgr.Clone();
                    CvInvoke.Rectangle(annotated, box, new Emgu.CV.Structure.MCvScalar(0, 255, 0), 2);
                    src = annotated;
                }"""
new = """                // Square crop centred on the face (head + a little shoulder), so the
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
                Mat src = annotated;"""
if old in t:
    t = t.replace(old, new, 1)
    print("square crop applied")
else:
    print("WARN: SaveFrame anchor not found")

# release the extra mats
t = t.replace("                CvInvoke.Imencode(\".jpg\", src);", "                CvInvoke.Imencode(\".jpg\", src);", 1)

p.write_text(t, encoding="utf-8")
print("layout rebuilt")
