using System;
using System.Threading;

namespace FaceAccessTool.Mes
{
    /// <summary>
    /// 模拟 MES：开发机连不上 CIM 服务器时使用。
    /// 相同入参永远得到相同结果（便于复现），只用于跑通 UI / 策略 / 日志链路，
    /// 数据不代表真实工单，界面上会显示 "Mock"。
    /// </summary>
    internal sealed class MesMockClient : IMesClient
    {
        private static readonly string[] ModelTypes =
        {
            "M5C3-FACE-01", "M5C3-FACE-02", "M5C3-ACCESS-01", "M5C3-SE-01"
        };

        private static readonly string[] Descriptions =
        {
            "SIM·门禁门位（模拟）", "SIM·工位A（模拟）", "SIM·装配线1（模拟）", "SIM·测试位（模拟）"
        };

        private const int LatencyMs = 120;

        public string Mode => "Mock";

        /// <summary>模拟站位描述：启动时取一次。</summary>
        public MesStationInfo GetStationInfo(string stationNo)
        {
            Thread.Sleep(LatencyMs);
            int h = StableHash(stationNo);
            return new MesStationInfo
            {
                StationNo = stationNo ?? "",
                Description = (stationNo ?? "") + " " + Descriptions[h % Descriptions.Length],
                LineName = "LINE-" + (char)('A' + h % 4),
                Mode = Mode
            };
        }

        /// <summary>模拟活动工单机种：每次核验取一次。</summary>
        public MesModelInfo GetActiveModel(string stationNo)
        {
            Thread.Sleep(LatencyMs);
            int h = StableHash(stationNo);
            return new MesModelInfo
            {
                StationNo = stationNo ?? "",
                ModelType = ModelTypes[h % ModelTypes.Length],
                ModelTypeDescription = "模拟机种 " + (h % ModelTypes.Length + 1),
                WorkOrder = "WO-SIM-" + (1000 + h % 900),
                Mode = Mode
            };
        }

        private static int StableHash(string s)
        {
            if (string.IsNullOrEmpty(s)) return 0;
            int h = 17;
            foreach (char c in s) h = unchecked(h * 31 + c);
            return Math.Abs(h == int.MinValue ? 1 : h);
        }

        public void Dispose() { }
    }
}
