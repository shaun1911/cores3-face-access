using System;
using System.Collections.Generic;
using System.Configuration;
using System.Linq;
using System.Text;
using System.Threading.Tasks;

namespace FaceAccessTool.Mes
{
    /// <summary>
    /// 站位基础信息。应用启动后取一次并缓存（描述、线体、站位号）。
    /// </summary>
    internal sealed class MesStationInfo
    {
        public string StationNo { get; set; } = "";
        public string Description { get; set; } = "";
        public string LineName { get; set; } = "";
        public string Mode { get; set; } = "";
        public string Error { get; set; } = "";
        public DateTime FetchedAt { get; set; } = DateTime.Now;

        public bool HasError => !string.IsNullOrEmpty(Error);
        public bool Valid => Description.Length > 0;
    }

    /// <summary>
    /// 当前活动工单的机种信息。每开始一次人脸核验时取一次（不缓存）。
    /// </summary>
    internal sealed class MesModelInfo
    {
        public string StationNo { get; set; } = "";
        public string ModelType { get; set; } = "";
        public string ModelTypeDescription { get; set; } = "";
        public string WorkOrder { get; set; } = "";
        public string Mode { get; set; } = "";
        public string Error { get; set; } = "";
        public DateTime FetchedAt { get; set; } = DateTime.Now;

        public bool HasError => !string.IsNullOrEmpty(Error);
        public bool Valid => ModelType.Length > 0;
    }

    /// <summary>
    /// MES 接入点（预留）。
    ///
    /// 正式环境实现要点：
    /// 1. 引用 MES_HAI_5.0.4.104\net462 下的 MES_HAI.dll（构建时会拷到输出目录）；
    /// 2. 服务器配置由 MES 团队下发到 C:\ProgramData\MESApps\CIM\MES_HAI.xml，代码不要改路径；
    /// 3. 站位描述：Traceability.Login(station,"","") + Stations_ListInLine(station) 取 Station.Description；
    /// 4. 机种：Traceability.WorkOrder_GetActiveByStation(station) 取 WorkOrderDetail.ModelType。
    ///
    /// 两个站位号各自独立：站信息站位号、工单站位号（可能不是同一个站）。
    /// </summary>
    internal interface IMesClient : IDisposable
    {
        /// <summary>实现模式："Mock"（模拟）/ "Live"（真 MES）。</summary>
        string Mode { get; }

        /// <summary>取站位基础信息（启动时调用一次）。</summary>
        MesStationInfo GetStationInfo(string stationNo);

        /// <summary>取该站当前活动工单的机种（每次开始核验时调用一次）。</summary>
        MesModelInfo GetActiveModel(string stationNo);
    }

    /// <summary>
    /// 选择 MES 实现。App.config:
    ///   MesMode = Mock | Live        （默认 Mock，服务器不可达时用于开发）
    ///   MesStationInfoNo            站位信息站位号
    ///   MesStationWorkOrderNo       取工单机种的站位号
    /// </summary>
    internal static class MesClientFactory
    {
        public static IMesClient Create()
        {
            var mode = (ConfigurationManager.AppSettings["MesMode"] ?? "Mock").Trim();
            if (mode.Equals("Live", StringComparison.OrdinalIgnoreCase))
            {
                return new MesLiveClient();
            }
            return new MesMockClient();
        }

        public static string StationInfoNo =>
            ConfigurationManager.AppSettings["MesStationInfoNo"] ?? "ST01";

        public static string StationWorkOrderNo =>
            ConfigurationManager.AppSettings["MesStationWorkOrderNo"] ?? "ST02";
    }
}
