using System;
using System.Configuration;
using System.Net.Http;
using System.Text;
using System.Threading.Tasks;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace FaceAccessTool.Skill
{
    /// <summary>Result of the external skill/qualification API.</summary>
    internal sealed class SkillResult
    {
        public bool Qualified { get; set; }
        public string Message { get; set; } = "";
        public int Code { get; set; }
        public string Mode { get; set; } = "";        // Mock / Http / Error
        public bool HasError { get; set; }
        public string Raw { get; set; } = "";

        public string VerdictText => HasError ? "核验失败" : (Qualified ? "具备技能" : "不具备技能");
    }

    /// <summary>
    /// The skill decision is NOT made locally. We forward four fields to an external API:
    ///   station (站位描述), staff_id (人员ID), staff_name (人员姓名), model_type (机种)
    /// and use whatever verdict it returns.
    /// </summary>
    internal interface ISkillClient : IDisposable
    {
        string Mode { get; }
        SkillResult Check(string stationDescription, long staffId, string staffName, string modelType);
    }

    internal static class SkillClientFactory
    {
        /// <summary>创建“每次核验问一次接口”的实现（SkillSource=Api）。</summary>
        public static ISkillClient CreateApi()
        {
            var url = (ConfigurationManager.AppSettings["SkillApiUrl"] ?? "").Trim();
            if (url.Length > 0)
            {
                int timeout = 3000;
                int.TryParse(ConfigurationManager.AppSettings["SkillTimeoutMs"], out timeout);
                return new SkillHttpClient(url, timeout <= 0 ? 3000 : timeout);
            }

            bool qualified = !string.Equals(ConfigurationManager.AppSettings["SkillMockQualified"], "false",
                                            StringComparison.OrdinalIgnoreCase);
            int latency = 100;
            int.TryParse(ConfigurationManager.AppSettings["SkillMockLatencyMs"], out latency);
            return new SkillMockClient(qualified, latency <= 0 ? 100 : latency);
        }
    }

    /// <summary>Simulated skill API: returns the configured verdict after a short delay.</summary>
    internal sealed class SkillMockClient : ISkillClient
    {
        private readonly bool _qualified;
        private readonly int _latencyMs;

        public SkillMockClient(bool qualified, int latencyMs)
        {
            _qualified = qualified;
            _latencyMs = latencyMs;
        }

        public string Mode => "Mock";

        public SkillResult Check(string stationDescription, long staffId, string staffName, string modelType)
        {
            if (_latencyMs > 0) System.Threading.Thread.Sleep(_latencyMs);
            return new SkillResult
            {
                Qualified = _qualified,
                Code = 0,
                Message = _qualified ? "模拟：具备该站技能" : "模拟：不具备该站技能",
                Mode = Mode,
                Raw = JsonConvert.SerializeObject(new
                {
                    station = stationDescription,
                    staff_id = staffId,
                    staff_name = staffName,
                    model_type = modelType
                })
            };
        }

        public void Dispose() { }
    }

    /// <summary>POSTs the four fields as JSON and reads { qualified, message, code } back.</summary>
    internal sealed class SkillHttpClient : ISkillClient
    {
        private static readonly HttpClient Http = new HttpClient();
        private readonly string _url;
        private readonly int _timeoutMs;

        public SkillHttpClient(string url, int timeoutMs)
        {
            _url = url;
            _timeoutMs = timeoutMs;
        }

        public string Mode => "Http";

        public SkillResult Check(string stationDescription, long staffId, string staffName, string modelType)
        {
            var payload = JsonConvert.SerializeObject(new
            {
                station = stationDescription,
                staff_id = staffId,
                staff_name = staffName,
                model_type = modelType
            });

            try
            {
                using (var cts = new System.Threading.CancellationTokenSource(_timeoutMs))
                using (var content = new StringContent(payload, Encoding.UTF8, "application/json"))
                using (var resp = Http.PostAsync(_url, content, cts.Token).GetAwaiter().GetResult())
                {
                    var body = resp.Content.ReadAsStringAsync().GetAwaiter().GetResult();
                    if (!resp.IsSuccessStatusCode)
                    {
                        return new SkillResult
                        {
                            HasError = true,
                            Mode = Mode,
                            Raw = body,
                            Message = "HTTP " + (int)resp.StatusCode
                        };
                    }

                    var obj = JObject.Parse(body);
                    return new SkillResult
                    {
                        Qualified = obj.Value<bool?>("qualified") ?? false,
                        Message = obj.Value<string>("message") ?? "",
                        Code = obj.Value<int?>("code") ?? 0,
                        Mode = Mode,
                        Raw = body
                    };
                }
            }
            catch (Exception ex)
            {
                return new SkillResult
                {
                    HasError = true,
                    Mode = "Error",
                    Message = ex.GetType().Name + ": " + ex.Message,
                    Raw = payload
                };
            }
        }

        public void Dispose() { }
    }
}
