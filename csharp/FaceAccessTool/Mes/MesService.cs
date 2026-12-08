using System;

namespace FaceAccessTool.Mes
{
    /// <summary>
    /// MES 使用策略（与业务时序绑定，由 MainForm 调用）：
    ///
    ///   · 站位信息（描述 / 线体）：应用启动、连接设备、手动点"刷新"时取一次并缓存；
    ///   · 机种（modeltype）：每开始一次人脸核验时重新取一次（工单可能换线）。
    ///
    /// 这样车间的换工单行为能被自然跟上，同时又不会每帧都去访问 MES。
    /// </summary>
    internal sealed class MesService : IDisposable
    {
        private readonly IMesClient _client;

        public MesService(IMesClient client)
        {
            _client = client;
        }

        public string Mode => _client.Mode;

        /// <summary>缓存的站位信息（启动时加载）。</summary>
        public MesStationInfo Station { get; private set; } = new MesStationInfo();

        /// <summary>最近一次核验用到的机种（每次核验刷新）。</summary>
        public MesModelInfo LastModel { get; private set; } = new MesModelInfo();

        /// <summary>加载/刷新站位信息（启动时调用一次）。</summary>
        public MesStationInfo RefreshStation(string stationNo)
        {
            Station = _client.GetStationInfo(stationNo);
            return Station;
        }

        /// <summary>每次开始人脸核验时调用：取一次当前活动工单的机种。</summary>
        public MesModelInfo FetchModel(string stationNo)
        {
            LastModel = _client.GetActiveModel(stationNo);
            return LastModel;
        }

        public void Dispose()
        {
            _client?.Dispose();
        }
    }
}
