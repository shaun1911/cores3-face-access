using System;
using System.Linq;

namespace FaceAccessTool.Mes
{
    /// <summary>
    /// 真实 MES 实现（MES_HAI 5.0.4.104 / net462）。
    ///
    /// 这是"正式环境"的唯一实现，开发机连不上 CIM 时请把 App.config 的 MesMode 设为 Mock。
    /// 所有调用都做了异常包裹：MES 挂掉只会让本次核验失败，不会崩管理端。
    /// </summary>
    internal sealed class MesLiveClient : IMesClient
    {
        private readonly object _gate = new object();
        private MES_HAI.Traceability _trace;

        public string Mode => "Live";

        /// <summary>懒加载：MES_HAI.Traceability 构造时会读取 C:\ProgramData\MESApps\CIM\MES_HAI.xml。</summary>
        private MES_HAI.Traceability Trace
        {
            get
            {
                if (_trace == null)
                {
                    _trace = new MES_HAI.Traceability();   // 构造参数可选（配置文件路径）
                }
                return _trace;
            }
        }

        /// <summary>登录指定站位；设备站账号密码可空。</summary>
        private bool Login(string stationNo, out string error)
        {
            error = "";
            try
            {
                var state = Trace.Login(stationNo, "", "");
                if (state != MES_HAI.Entity.Enums.ConnectionState.Logged)
                {
                    error = "登录失败(" + stationNo + "): " + state;
                    return false;
                }
                return true;
            }
            catch (Exception ex)
            {
                error = ex.GetType().Name + ": " + ex.Message;
                return false;
            }
        }

        /// <summary>
        /// 取站位描述：Stations_ListInLine 返回该站所在线体的所有站位，
        /// 再按 StationName 精确匹配拿到 Description。
        /// </summary>
        public MesStationInfo GetStationInfo(string stationNo)
        {
            var info = new MesStationInfo { StationNo = stationNo ?? "", Mode = Mode };
            if (string.IsNullOrWhiteSpace(stationNo))
            {
                info.Error = "站位号为空";
                return info;
            }

            lock (_gate)
            {
                try
                {
                    string err;
                    if (!Login(stationNo, out err)) { info.Error = err; return info; }

                    var stations = Trace.Stations_ListInLine(stationNo);
                    if (stations == null) { info.Error = "Stations_ListInLine 返回 null"; return info; }
                    if (stations.ErrorCode > 0) { info.Error = "Stations_ListInLine: " + stations.ErrorDescription; return info; }

                    var st = stations.List?.FirstOrDefault(
                        s => string.Equals(s.StationName, stationNo, StringComparison.OrdinalIgnoreCase));
                    if (st == null) { info.Error = "线体下找不到站位 " + stationNo; return info; }

                    info.Description = st.Description ?? "";
                    info.LineName = st.LineName ?? "";
                }
                catch (Exception ex)
                {
                    info.Error = ex.GetType().Name + ": " + ex.Message;
                }
            }
            return info;
        }

        /// <summary>取活动工单机种：WorkOrder_GetActiveByStation。</summary>
        public MesModelInfo GetActiveModel(string stationNo)
        {
            var model = new MesModelInfo { StationNo = stationNo ?? "", Mode = Mode };
            if (string.IsNullOrWhiteSpace(stationNo))
            {
                model.Error = "站位号为空";
                return model;
            }

            lock (_gate)
            {
                try
                {
                    string err;
                    if (!Login(stationNo, out err)) { model.Error = err; return model; }

                    var wo = Trace.WorkOrder_GetActiveByStation(stationNo);
                    if (wo == null) { model.Error = "WorkOrder_GetActiveByStation 返回 null"; return model; }
                    if (wo.ErrorCode > 0) { model.Error = "WorkOrder_GetActiveByStation: " + wo.ErrorDescription; return model; }

                    model.ModelType = wo.ModelType ?? "";
                    model.ModelTypeDescription = wo.ModelTypeDescription ?? "";
                    model.WorkOrder = wo.WorkOrder?.Name ?? "";
                }
                catch (Exception ex)
                {
                    model.Error = ex.GetType().Name + ": " + ex.Message;
                }
            }
            return model;
        }

        public void Dispose()
        {
            _trace = null;
        }
    }
}
