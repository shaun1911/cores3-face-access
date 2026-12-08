using System;
using System.Collections.Generic;
using System.Configuration;
using System.IO;
using System.Linq;
using System.Net.Http;
using System.Text;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace FaceAccessTool.Skill
{
    /// <summary>本站的一条许可记录（某人可以在本站作业）。</summary>
    internal sealed class StationPermit
    {
        public long StaffId { get; set; }
        public string StaffName { get; set; } = "";
        public string StationNo { get; set; } = "";
        public string StationDescription { get; set; } = "";
        public string ModelType { get; set; } = "";
        public DateTime? ValidFrom { get; set; }
        public DateTime? ValidTo { get; set; }
        public string Source { get; set; } = "";

        /// <summary>当前时间是否在有效期内（无有效期视为长期有效）。</summary>
        public bool EffectiveAt(DateTime now)
        {
            if (ValidFrom.HasValue && now < ValidFrom.Value) return false;
            if (ValidTo.HasValue && now > ValidTo.Value) return false;
            return true;
        }
    }

    /// <summary>一次拉取的结果：本站全部许可 + 拉取时间 + 来源/错误。</summary>
    internal sealed class PermitSnapshot
    {
        public string StationNo { get; set; } = "";
        public string Mode { get; set; } = "";
        public DateTime LoadedAt { get; set; } = DateTime.Now;
        public List<StationPermit> Items { get; set; } = new List<StationPermit>();
        public string Error { get; set; } = "";
        public bool HasError => !string.IsNullOrEmpty(Error);
    }

    /// <summary>
    /// 许可数据来源（预留）：一次性把"归属于本站"的全部许可拉下来。
    /// 正式环境把 PermitApiUrl 指向你们的接口即可，返回数组见 docs/INTEGRATION.md。
    /// </summary>
    internal interface IPermitSource
    {
        string Mode { get; }
        PermitSnapshot Load(string stationNo, string stationDescription);
    }

    /// <summary>HTTP 拉取：GET {PermitApiUrl}?station={站点号}，返回许可数组。</summary>
    internal sealed class PermitHttpSource : IPermitSource
    {
        private static readonly HttpClient Http = new HttpClient();
        private readonly string _url;
        private readonly int _timeoutMs;

        public PermitHttpSource(string url, int timeoutMs)
        {
            _url = url;
            _timeoutMs = timeoutMs;
        }

        public string Mode => "Http";

        public PermitSnapshot Load(string stationNo, string stationDescription)
        {
            var snap = new PermitSnapshot { StationNo = stationNo, Mode = Mode };
            try
            {
                var url = _url + (_url.Contains("?") ? "&" : "?") + "station=" + Uri.EscapeDataString(stationNo ?? "");
                using (var cts = new System.Threading.CancellationTokenSource(_timeoutMs))
                using (var resp = Http.GetAsync(url, cts.Token).GetAwaiter().GetResult())
                {
                    var body = resp.Content.ReadAsStringAsync().GetAwaiter().GetResult();
                    if (!resp.IsSuccessStatusCode)
                    {
                        snap.Error = "HTTP " + (int)resp.StatusCode;
                        return snap;
                    }
                    snap.Items = ParseArray(body, stationNo, "Http");
                }
            }
            catch (Exception ex)
            {
                snap.Error = ex.GetType().Name + ": " + ex.Message;
            }
            return snap;
        }

        internal static List<StationPermit> ParseArray(string json, string stationNo, string source)
        {
            var token = JToken.Parse(json);
            var list = token is JArray arr ? arr :
                       token["data"] as JArray ?? token["items"] as JArray;
            if (list == null) return new List<StationPermit>();

            return list.Select(o => new StationPermit
            {
                StaffId = o.Value<long?>("staff_id") ?? o.Value<long?>("staffId") ?? 0,
                StaffName = o.Value<string>("staff_name") ?? o.Value<string>("staffName") ?? "",
                StationNo = o.Value<string>("station") ?? stationNo,
                StationDescription = o.Value<string>("station_description") ?? "",
                ModelType = o.Value<string>("model_type") ?? o.Value<string>("modelType") ?? "",
                ValidFrom = o.Value<DateTime?>("valid_from"),
                ValidTo = o.Value<DateTime?>("valid_to"),
                Source = source
            }).Where(p => p.StaffId > 0).ToList();
        }
    }

    /// <summary>本地 JSON 文件来源：用于离线演练/现场兜底（格式与 HTTP 返回一致）。</summary>
    internal sealed class PermitFileSource : IPermitSource
    {
        private readonly string _path;

        public PermitFileSource(string path)
        {
            _path = path;
        }

        public string Mode => "File";

        public PermitSnapshot Load(string stationNo, string stationDescription)
        {
            var snap = new PermitSnapshot { StationNo = stationNo, Mode = Mode };
            try
            {
                if (!File.Exists(_path))
                {
                    snap.Error = "许可文件不存在: " + _path;
                    return snap;
                }
                snap.Items = PermitHttpSource.ParseArray(File.ReadAllText(_path, Encoding.UTF8), stationNo, "File");
            }
            catch (Exception ex)
            {
                snap.Error = ex.GetType().Name + ": " + ex.Message;
            }
            return snap;
        }
    }

    /// <summary>模拟来源：按配置的 StaffID 列表造许可，方便在无服务器时演示通过与拒绝。</summary>
    internal sealed class PermitMockSource : IPermitSource
    {
        public string Mode => "Mock";

        public PermitSnapshot Load(string stationNo, string stationDescription)
        {
            var ids = (ConfigurationManager.AppSettings["PermitMockStaffIds"] ?? "")
                .Split(new[] { ',', ';', ' ' }, StringSplitOptions.RemoveEmptyEntries)
                .Select(s => long.TryParse(s.Trim(), out var v) ? v : 0)
                .Where(v => v > 0)
                .Distinct()
                .ToList();

            var snap = new PermitSnapshot { StationNo = stationNo, Mode = Mode };
            foreach (var id in ids)
            {
                snap.Items.Add(new StationPermit
                {
                    StaffId = id,
                    StationNo = stationNo,
                    StationDescription = stationDescription,
                    ValidTo = null,
                    Source = "Mock"
                });
            }
            return snap;
        }
    }
}
