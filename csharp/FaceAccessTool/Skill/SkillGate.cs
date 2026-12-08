using System;
using System.Collections.Generic;
using System.Configuration;
using System.Linq;

namespace FaceAccessTool.Skill
{
    /// <summary>
    /// 技能/许可判定门面。两种策略，二选一（App.config 的 SkillSource）：
    ///
    ///   Api     —— 每次核验都问一次外部接口（实时，依赖网络）
    ///   Permits —— 启动/刷新时一次性拉取"本站全部许可"，核验时本地比对（推荐）
    ///
    /// Permits 策略下核验不需要网络：许可拉取失败时保持上一份缓存并标记过期，
    /// 是否放行由 AllowVerifyWithStalePermits 控制（默认 false，即失败不放大门）。
    /// </summary>
    internal sealed class SkillGate : IDisposable
    {
        private readonly string _source;
        private readonly ISkillClient _api;
        private readonly IPermitSource _permitSource;
        private PermitSnapshot _permits;

        public SkillGate(string source, ISkillClient api, IPermitSource permitSource)
        {
            _source = string.IsNullOrWhiteSpace(source) ? "Api" : source.Trim();
            _api = api;
            _permitSource = permitSource;
        }

        public string Mode => UsesPermits ? "Permits(" + _permitSource.Mode + ")" : "Api(" + _api.Mode + ")";

        public bool UsesPermits => _source.Equals("Permits", StringComparison.OrdinalIgnoreCase);

        /// <summary>最近一次拉取的许可快照（界面"本站许可"页使用）。</summary>
        public PermitSnapshot Permits => _permits;

        /// <summary>一次性拉取本站全部许可。启动时调用一次，之后可手动刷新。</summary>
        public PermitSnapshot RefreshPermits(string stationNo, string stationDescription)
        {
            _permits = _permitSource.Load(stationNo, stationDescription);
            return _permits;
        }

        /// <summary>
        /// 判定某人是否可以在本站作业。Params 与技能接口约定保持一致，
        /// 便于两种策略互相替换而不改调用方。
        /// </summary>
        public SkillResult Evaluate(string stationDescription, long staffId, string staffName, string modelType)
        {
            if (!UsesPermits)
            {
                return _api.Check(stationDescription, staffId, staffName, modelType);
            }

            var snap = _permits;
            bool allowStale = string.Equals(ConfigurationManager.AppSettings["AllowVerifyWithStalePermits"],
                                            "true", StringComparison.OrdinalIgnoreCase);

            if (snap == null || snap.HasError)
            {
                // 没有可用许可数据：按配置决定放不放大门（默认不放）。
                if (!allowStale)
                {
                    return new SkillResult
                    {
                        HasError = true,
                        Mode = "Permits",
                        Message = "本站许可未加载成功" + (snap?.Error != null ? "：" + snap.Error : "")
                    };
                }
            }

            var now = DateTime.Now;
            var hit = snap?.Items?.FirstOrDefault(p => p.StaffId == staffId && p.EffectiveAt(now));
            return new SkillResult
            {
                Qualified = hit != null,
                Mode = "Permits",
                Code = 0,
                Message = hit != null
                    ? "在本站许可名单内" + (hit.ValidTo.HasValue ? "（有效至 " + hit.ValidTo.Value.ToString("yyyy-MM-dd") + "）" : "")
                    : "不在本站许可名单内",
                Raw = hit == null ? "" : hit.StaffId + "/" + hit.ValidTo
            };
        }

        /// <summary>按配置创建门面：SkillSource=Permits|Api。</summary>
        public static SkillGate Create()
        {
            var source = ConfigurationManager.AppSettings["SkillSource"] ?? "Permits";
            return new SkillGate(source, SkillClientFactory.CreateApi(), CreatePermitSource());
        }

        private static IPermitSource CreatePermitSource()
        {
            var url = (ConfigurationManager.AppSettings["PermitApiUrl"] ?? "").Trim();
            if (url.Length > 0)
            {
                int timeout = 5000;
                int.TryParse(ConfigurationManager.AppSettings["PermitTimeoutMs"], out timeout);
                return new PermitHttpSource(url, timeout <= 0 ? 5000 : timeout);
            }

            var file = (ConfigurationManager.AppSettings["PermitFilePath"] ?? "").Trim();
            if (file.Length > 0)
                return new PermitFileSource(file);

            return new PermitMockSource();
        }

        public void Dispose()
        {
            _api?.Dispose();
        }
    }
}
