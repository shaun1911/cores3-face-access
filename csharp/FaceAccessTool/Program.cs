using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;

namespace FaceAccessTool
{
    internal static class Program
    {
        private const string DefaultModels = @"F:\M5Stack\face-access\models";

        /// <summary>
        /// Full ID check: every staff's device-size photo (probe) against the whole
        /// gallery, top-1 must equal their own StaffID. Writes idcheck.csv so the
        /// Python implementation can be diffed row by row.
        /// </summary>
        private static int IdCheck(string[] args)
        {
            var logPath = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "idcheck.log");
            Console.SetOut(new StreamWriter(logPath, false) { AutoFlush = true });
            Console.WriteLine("== idcheck " + DateTime.Now.ToString("s") + " ==");

            var models = ArgValue(args, "--models", DefaultModels);
            var conn = ArgValue(args, "--conn", Db.DefaultConnectionString);
            var outPath = ArgValue(args, "--out", Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "idcheck.csv"));
            int limit = int.Parse(ArgValue(args, "--limit", "0"));
            double threshold = double.Parse(ArgValue(args, "--threshold", "0.55"));

            using (var db = new Db(conn))
            using (var engine = new FaceEngine(models))
            {
                db.EnsureSchema();
                var gallery = db.LoadEmbeddings();
                Console.WriteLine("gallery: " + gallery.Count + " threshold: " + threshold);

                var rows = db.Photos(limit).ToList();
                Console.WriteLine("probes: " + rows.Count);

                int total = 0, ok = 0, above = 0, noface = 0;
                var sw = Stopwatch.StartNew();
                using (var w = new StreamWriter(outPath, false))
                {
                    w.WriteLine("staff_id,top1_id,similarity,ok,above_threshold");
                    foreach (var row in rows)
                    {
                        if (row.DownloadPhoto == null) continue;
                        using (var img = engine.Decode(row.DownloadPhoto))
                        {
                            if (img == null) { noface++; continue; }
                            Rectangle box; float sc;
                            var vec = engine.EmbedLargest(img, out box, out sc);
                            if (vec == null) { noface++; continue; }
                            long bestId; double bestSim;
                            Top1(gallery, vec, out bestId, out bestSim);
                            total++;
                            bool hit = bestId == row.StaffId;
                            bool over = bestSim >= threshold;
                            if (hit) ok++;
                            if (over) above++;
                            w.WriteLine(string.Format("{0},{1},{2:F4},{3},{4}",
                                row.StaffId, bestId, bestSim, hit ? 1 : 0, over ? 1 : 0));
                        }
                        if (total % 500 == 0 && total > 0)
                            Console.WriteLine("  " + total + " checked (" + sw.ElapsedMilliseconds / total + " ms each)");
                    }
                }
                Console.WriteLine("checked=" + total + " id_ok=" + ok +
                                  " (" + (100.0 * ok / Math.Max(total, 1)).ToString("F2") + "%)" +
                                  " above_threshold=" + above + " no_face=" + noface);
                Console.WriteLine("csv: " + outPath);
                Console.WriteLine(total > 0 && ok == total ? "IDCHECK: PASS" : "IDCHECK: " + (total - ok) + " mismatch");
                return ok == total ? 0 : 1;
            }
        }

        [STAThread]
        /// <summary>Talk to a real device: expect ready, send ping, expect pong.</summary>
        private static int DeviceProbe(string[] args)
        {
            var logPath = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "device.log");
            Console.SetOut(new StreamWriter(logPath, false) { AutoFlush = true });
            Console.WriteLine("== device probe " + DateTime.Now.ToString("s") + " ==");

            var port = ArgValue(args, "--device", "COM5");
            Console.WriteLine("port: " + port);

            bool ready = false, pong = false;
            using (var link = new SerialLink(port, 921600))
            {
                var parser = new FrameParser();
                var deadline = DateTime.Now.AddSeconds(5);
                while (DateTime.Now < deadline)
                {
                    var chunk = link.ReadSome(200);
                    if (chunk.Length == 0) continue;
                    foreach (var ev in parser.Feed(chunk))
                    {
                        var msg = ev as ControlMessage;
                        if (msg == null) continue;
                        var text = msg.Payload.ToString(Newtonsoft.Json.Formatting.None);
                        Console.WriteLine("  <- " + text);
                        if (text.Contains("\"ev\":\"ready\"")) ready = true;
                    }
                }

                Console.WriteLine("sending ping ...");
                link.Write(System.Text.Encoding.UTF8.GetBytes("{\"cmd\":\"ping\"}\n"));
                deadline = DateTime.Now.AddSeconds(3);
                while (DateTime.Now < deadline)
                {
                    var chunk = link.ReadSome(200);
                    if (chunk.Length == 0) continue;
                    foreach (var ev in parser.Feed(chunk))
                    {
                        var msg = ev as ControlMessage;
                        if (msg == null) continue;
                        var text = msg.Payload.ToString(Newtonsoft.Json.Formatting.None);
                        Console.WriteLine("  <- " + text);
                        if (text.Contains("\"ev\":\"pong\"")) pong = true;
                    }
                }
            }

            Console.WriteLine("ready=" + ready + " pong=" + pong);
            Console.WriteLine(ready && pong ? "DEVICE: PASS" : "DEVICE: FAIL");
            return ready && pong ? 0 : 1;
        }

        private static int Main(string[] args)
        {
            if (args.Contains("--selftest"))
                return SelfTest(args);
            if (args.Contains("--loopback"))
                return Loopback(args);
            if (args.Contains("--idcheck"))
                return IdCheck(args);
            if (args.Contains("--device"))
                return DeviceProbe(args);

            System.Windows.Forms.Application.EnableVisualStyles();
            System.Windows.Forms.Application.SetCompatibleTextRenderingDefault(false);
            System.Windows.Forms.Application.Run(new MainForm());
            return 0;
        }

        private static string ArgValue(string[] args, string name, string fallback)
        {
            for (int i = 0; i < args.Length - 1; i++)
                if (args[i] == name) return args[i + 1];
            return fallback;
        }

        private static int SelfTest(string[] args)
        {
            // WinExe has no console; send all Console output to a log file so the
            // self-test is inspectable when launched from Explorer as well.
            var logPath = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "selftest.log");
            Console.SetOut(new StreamWriter(logPath, false) { AutoFlush = true });
            Console.WriteLine("== selftest " + DateTime.Now.ToString("s") + " ==");
            var models = ArgValue(args, "--models", DefaultModels);
            var conn = ArgValue(args, "--conn", Db.DefaultConnectionString);
            int build = int.Parse(ArgValue(args, "--build", "0"));
            int limit = int.Parse(ArgValue(args, "--limit", "0"));
            bool ok = true;

            Console.WriteLine("models : " + models);
            Console.WriteLine("conn   : " + MaskPassword(conn));

            using (var db = new Db(conn))
            using (var engine = new FaceEngine(models))
            {
                db.EnsureSchema();
                Console.WriteLine("photos in DB: " + db.PhotoCount());

                Console.WriteLine("[probe] fetching one row...");
                var first = db.Photos(1).ToList();
                Console.WriteLine("[probe] rows=" + first.Count);
                if (first.Count > 0)
                {
                    Console.WriteLine("[probe] staff=" + first[0].StaffId + " bytes=" + first[0].Photo.Length);
                    var im = engine.Decode(first[0].Photo);
                    Console.WriteLine("[probe] decoded=" + (im == null ? "null" : im.Width + "x" + im.Height));
                    if (im != null)
                    {
                        Rectangle bb; float sc;
                        var v = engine.EmbedLargest(im, out bb, out sc);
                        Console.WriteLine("[probe] embedding=" + (v == null ? "null" : v.Length + " dims"));
                        im.Dispose();
                    }
                }

                if (build > 0)
                {
                    var sw = Stopwatch.StartNew();
                    int n = 0, failed = 0;
                    // Materialise first: the reader holds the connection, and we need
                    // the same connection for the embedding writes.
                    var rows = db.Templates(build).ToList();
                    foreach (var row in rows)
                    {
                        using (var img = engine.Decode(row.Image))
                        {
                            if (img == null) { failed++; continue; }
                            Rectangle box; float score;
                            var vec = engine.EmbedLargest(img, out box, out score);
                            if (vec == null) { failed++; continue; }
                            db.UpsertEmbedding(row.StaffId, row.FaceIndex, row.Source, vec);
                            n++;
                        }
                        if (n % 100 == 0 && n > 0)
                            Console.WriteLine("  built " + n + " (" + sw.ElapsedMilliseconds / Math.Max(n, 1) + " ms/face)");
                    }
                    Console.WriteLine("built " + n + " embeddings, failed " + failed +
                                      " in " + sw.ElapsedMilliseconds + " ms");
                }

                var gallery = db.LoadEmbeddings();
                Console.WriteLine("gallery: " + gallery.Count + " embeddings");
                if (gallery.Count == 0)
                {
                    Console.WriteLine("gallery empty - rerun with --build 200");
                    return 2;
                }

                // Probe: staff 2152's device-size photo (known identity)
                PhotoRow probe = null;
                foreach (var row in db.Photos(limit))
                {
                    if (row.DownloadPhoto == null || row.DownloadPhoto.Length == 0) continue;
                    probe = row;
                    if (row.StaffId == 2152) break;
                }
                if (probe == null)
                {
                    Console.WriteLine("no probe row with DownloadPhoto");
                    return 2;
                }

                using (var img = engine.Decode(probe.DownloadPhoto))
                {
                    Rectangle box; float score;
                    var vec = engine.EmbedLargest(img, out box, out score);
                    if (vec == null)
                    {
                        Console.WriteLine("FAIL: no face in probe");
                        return 1;
                    }
                    long bestId; double bestSim;
                    var found = Top1(gallery, vec, out bestId, out bestSim);
                    Console.WriteLine(string.Format("probe staff={0} -> top1={1} sim={2:F4} (expected {0})",
                        probe.StaffId, found ? bestId.ToString() : "none", bestSim));
                    ok &= found && bestId == probe.StaffId;
                }

                // Stranger check
                var strangerPath = @"F:\M5Stack\face-access\samples\obama.jpg";
                if (File.Exists(strangerPath))
                {
                    using (var img = engine.Decode(File.ReadAllBytes(strangerPath)))
                    {
                        Rectangle box; float score;
                        var vec = engine.EmbedLargest(img, out box, out score);
                        long bestId; double bestSim;
                        Top1(gallery, vec, out bestId, out bestSim);
                        Console.WriteLine(string.Format("stranger -> top1={0} sim={1:F4} (should be < 0.55)",
                            bestId, bestSim));
                        ok &= bestSim < 0.55;
                    }
                }

                Console.WriteLine(ok ? "SELFTEST: PASS" : "SELFTEST: FAIL");
                return ok ? 0 : 1;
            }
        }

        /// <summary>Proves the C# serial path without hardware: encode a frame, feed it
        /// through the parser in awkward chunks, recognise, and decode the reply.</summary>
        private static int Loopback(string[] args)
        {
            var logPath = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "loopback.log");
            Console.SetOut(new StreamWriter(logPath, false) { AutoFlush = true });
            Console.WriteLine("== loopback " + DateTime.Now.ToString("s") + " ==");

            var models = ArgValue(args, "--models", DefaultModels);
            var image = ArgValue(args, "--image", @"F:\M5Stack\face-access\data\review\2152_probe.png");
            var conn = ArgValue(args, "--conn", Db.DefaultConnectionString);
            bool ok = true;

            var jpeg = File.ReadAllBytes(image);
            Console.WriteLine("image: " + image + " (" + jpeg.Length + " B)");
            var frame = FrameParser.EncodeImage(jpeg, 7);
            Console.WriteLine("encoded frame: " + frame.Length + " B");

            var parser = new FrameParser();
            var events = new List<object>();
            for (int i = 0; i < frame.Length; i += 7)
            {
                int n = Math.Min(7, frame.Length - i);
                var chunk = new byte[n];
                Array.Copy(frame, i, chunk, 0, n);
                events.AddRange(parser.Feed(chunk));
            }
            var imgs = events.OfType<ImageFrame>().ToList();
            Console.WriteLine("parsed frames: " + imgs.Count + " dumped=" + parser.DroppedBytes +
                              " crc_errors=" + parser.CrcErrors);
            ok &= imgs.Count == 1 && imgs[0].Jpeg.Length == jpeg.Length && parser.DroppedBytes == 0;

            if (imgs.Count == 0) { Console.WriteLine("LOOPBACK: FAIL"); return 1; }

            using (var db = new Db(conn))
            using (var engine = new FaceEngine(models))
            {
                db.EnsureSchema();
                var gallery = db.LoadEmbeddings();
                Console.WriteLine("gallery: " + gallery.Count);

                using (var img = engine.Decode(imgs[0].Jpeg))
                {
                    Rectangle box; float sc;
                    var vec = engine.EmbedLargest(img, out box, out sc);
                    long id; double sim;
                    Top1(gallery, vec, out id, out sim);
                    Console.WriteLine(string.Format("recognised staff={0} sim={1:F4}", id, sim));
                    ok &= id == 2152 && sim >= 0.55;

                    var reply = FrameParser.EncodeResult(imgs[0].Seq, "authorized", id, sim, "open", "ok", 0.55);
                    Console.WriteLine("device would receive: " + System.Text.Encoding.UTF8.GetString(reply).Trim());
                }
            }

            Console.WriteLine(ok ? "LOOPBACK: PASS" : "LOOPBACK: FAIL");
            return ok ? 0 : 1;
        }

        private static bool Top1(Dictionary<long, List<float[]>> gallery, float[] vec,
                                 out long bestId, out double bestSim)
        {
            bestId = 0;
            bestSim = -1;
            bool found = false;
            foreach (var kv in gallery)
            {
                foreach (var t in kv.Value)
                {
                    double s = FaceEngine.Cosine(t, vec);
                    if (s > bestSim) { bestSim = s; bestId = kv.Key; found = true; }
                }
            }
            return found;
        }

        private static string MaskPassword(string conn)
        {
            return System.Text.RegularExpressions.Regex.Replace(conn, "(?i)(password=)[^;]*", "$1***");
        }
    }
}


