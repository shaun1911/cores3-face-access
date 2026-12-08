using System;
using System.Collections.Generic;
using System.Configuration;
using System.Linq;
using MySqlConnector;

namespace FaceAccessTool
{
    /// <summary>
    /// All MySQL access. Source tables stay read-only; embeddings live in our own
    /// face_embedding table with one row per (staff, template):
    ///   FaceIndex 0    = certificate photo  (t_staffphoto.Photo)
    ///   FaceIndex 1..4 = live captures      (t_staffface.FaceImage)
    /// Matching takes the maximum over a person's templates.
    /// </summary>
    internal sealed class Db : IDisposable
    {
        private readonly MySqlConnection _conn;

        public Db(string connString)
        {
            _conn = new MySqlConnection(connString);
            _conn.Open();
        }

        public static string DefaultConnectionString
        {
            get
            {
                var cfg = ConfigurationManager.ConnectionStrings["afs"];
                return cfg != null
                    ? cfg.ConnectionString
                    : "Server=127.0.0.1;Port=3307;User ID=root;Password=;Database=afs2;ConnectionTimeout=10";
            }
        }

        public void EnsureSchema()
        {
            const string sql = @"CREATE TABLE IF NOT EXISTS face_embedding (
                StaffID BIGINT NOT NULL,
                FaceIndex INT NOT NULL,
                Source VARCHAR(16) NOT NULL,
                Dim INT NOT NULL,
                Vec LONGBLOB NOT NULL,
                UpdatedAt DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (StaffID, FaceIndex)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;";
            using (var cmd = new MySqlCommand(sql, _conn)) cmd.ExecuteNonQuery();
        }

        public int PhotoCount()
        {
            using (var cmd = new MySqlCommand(
                "SELECT (SELECT COUNT(*) FROM t_staffphoto) + (SELECT COUNT(*) FROM t_staffface)", _conn))
                return Convert.ToInt32(cmd.ExecuteScalar());
        }

        public int EmbeddingCount()
        {
            EnsureSchema();
            using (var cmd = new MySqlCommand("SELECT COUNT(*) FROM face_embedding", _conn))
                return Convert.ToInt32(cmd.ExecuteScalar());
        }

        /// <summary>
        /// Every template to enrol: certificate photos + live captures, but only for
        /// ACTIVE EMPLOYEES (t_staff.StaffType = 0, IsResign = 0).
        /// StaffType 2 is the visitor/contractor population (10k rows) and has no
        /// photos; enrolling resigned staff only created duplicate-record mismatches
        /// (all 4 known "errors" were resigned records re-registered under a new ID).
        /// </summary>
        public IEnumerable<TemplateRow> Templates(int limit = 0)
        {
            var sql = @"
                SELECT x.StaffID, x.FaceIndex, x.Source, x.Img FROM (
                    SELECT p.StaffID, 0 AS FaceIndex, 'cert' AS Source, p.Photo AS Img,
                           p.CreationTime AS ts
                      FROM t_staffphoto p JOIN t_staff s ON s.StaffID = p.StaffID
                     WHERE p.Photo IS NOT NULL AND s.StaffType = 0 AND s.IsResign = 0
                    UNION ALL
                    SELECT f.StaffID, f.FaceIndex, 'live', f.FaceImage, f.CreationTime
                      FROM t_staffface f JOIN t_staff s ON s.StaffID = f.StaffID
                     WHERE f.FaceImage IS NOT NULL AND s.StaffType = 0 AND s.IsResign = 0
                ) x
                ORDER BY x.StaffID, x.FaceIndex";
            if (limit > 0) sql += " LIMIT " + limit;

            using (var cmd = new MySqlCommand(sql, _conn))
            using (var r = cmd.ExecuteReader())
            {
                while (r.Read())
                {
                    yield return new TemplateRow
                    {
                        StaffId = r.GetInt64(0),
                        FaceIndex = r.GetInt32(1),
                        Source = r.GetString(2),
                        Image = r.IsDBNull(3) ? null : (byte[])r.GetValue(3),
                    };
                }
            }
        }

        /// <summary>Probe material: the device-size certificate photo of each active employee.</summary>
        public IEnumerable<PhotoRow> Photos(int limit = 0)
        {
            var sql = @"SELECT p.StaffID, s.StaffName, s.IsResign, p.Photo, p.DownloadPhoto
                        FROM t_staffphoto p JOIN t_staff s ON s.StaffID = p.StaffID
                        WHERE p.Photo IS NOT NULL AND s.StaffType = 0 AND s.IsResign = 0
                        ORDER BY p.StaffID";
            if (limit > 0) sql += " LIMIT " + limit;
            using (var cmd = new MySqlCommand(sql, _conn))
            using (var r = cmd.ExecuteReader())
            {
                while (r.Read())
                {
                    yield return new PhotoRow
                    {
                        StaffId = r.GetInt64(0),
                        Name = r.IsDBNull(1) ? null : r.GetString(1),
                        Authorized = !r.IsDBNull(2) && r.GetInt32(2) == 0,
                        Photo = r.IsDBNull(3) ? null : (byte[])r.GetValue(3),
                        DownloadPhoto = r.IsDBNull(4) ? null : (byte[])r.GetValue(4),
                    };
                }
            }
        }

        public void UpsertEmbedding(long staffId, int faceIndex, string source, float[] vec)
        {
            var bytes = new byte[vec.Length * 4];
            Buffer.BlockCopy(vec, 0, bytes, 0, bytes.Length);
            const string sql = @"INSERT INTO face_embedding (StaffID, FaceIndex, Source, Dim, Vec, UpdatedAt)
                                 VALUES (@id, @idx, @src, @dim, @vec, NOW())
                                 ON DUPLICATE KEY UPDATE Source=@src, Dim=@dim, Vec=@vec, UpdatedAt=NOW()";
            using (var cmd = new MySqlCommand(sql, _conn))
            {
                cmd.Parameters.AddWithValue("@id", staffId);
                cmd.Parameters.AddWithValue("@idx", faceIndex);
                cmd.Parameters.AddWithValue("@src", source);
                cmd.Parameters.AddWithValue("@dim", vec.Length);
                cmd.Parameters.Add(new MySqlParameter("@vec", bytes));
                cmd.ExecuteNonQuery();
            }
        }

        /// <summary>Gallery: staff -> list of normalised templates.</summary>
        public Dictionary<long, List<float[]>> LoadEmbeddings()
        {
            EnsureSchema();
            var gallery = new Dictionary<long, List<float[]>>();
            using (var cmd = new MySqlCommand("SELECT StaffID, Vec FROM face_embedding ORDER BY StaffID, FaceIndex", _conn))
            using (var r = cmd.ExecuteReader())
            {
                while (r.Read())
                {
                    var id = r.GetInt64(0);
                    var raw = (byte[])r.GetValue(1);
                    var vec = new float[raw.Length / 4];
                    Buffer.BlockCopy(raw, 0, vec, 0, raw.Length);
                    if (!gallery.TryGetValue(id, out var list))
                    {
                        list = new List<float[]>();
                        gallery[id] = list;
                    }
                    list.Add(vec);
                }
            }
            return gallery;
        }

        /// <summary>StaffID -> name, for display only (never used in matching).</summary>
        public Dictionary<long, string> StaffNames()
        {
            var map = new Dictionary<long, string>();
            using (var cmd = new MySqlCommand("SELECT StaffID, StaffName FROM t_staff", _conn))
            using (var r = cmd.ExecuteReader())
                while (r.Read()) map[r.GetInt64(0)] = r.IsDBNull(1) ? "" : r.GetString(1);
            return map;
        }

        /// <summary>StaffID -> authorized (IsResign = 0).</summary>
        public Dictionary<long, bool> Authorizations()
        {
            var map = new Dictionary<long, bool>();
            using (var cmd = new MySqlCommand("SELECT StaffID, IsResign FROM t_staff", _conn))
            using (var r = cmd.ExecuteReader())
                while (r.Read()) map[r.GetInt64(0)] = !r.IsDBNull(1) && r.GetInt32(1) == 0;
            return map;
        }

        public void Dispose()
        {
            _conn.Dispose();
        }
    }

    internal sealed class PhotoRow
    {
        public long StaffId;
        public string Name;
        public bool Authorized;
        public byte[] Photo;
        public byte[] DownloadPhoto;
    }

    internal sealed class TemplateRow
    {
        public long StaffId;
        public int FaceIndex;
        public string Source;
        public byte[] Image;
    }
}
