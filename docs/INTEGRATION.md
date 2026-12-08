# 对接说明（正式环境预留点）

本工程是一个标准 Windows 桌面应用（WinForms / .NET Framework 4.8）。

```
F:\M5Stack\face-access\csharp\
├── FaceAccessTool.sln               ← Visual Studio 打开这个
└── FaceAccessTool\
    ├── MainForm.cs                  主界面：当站核验 / 识别记录 / 人员与授权 / 日志
    ├── Db.cs                        AFS 数据库（只读人员与人脸特征）
    ├── FaceEngine.cs                人脸检测 + 特征提取
    ├── SerialLink.cs / Protocol.cs  与 CoreS3 的串口协议
    ├── Mes\                         ★ MES 对接（站位描述 / 活动工单机种）
    └── Skill\                       ★ 技能核验 API 对接
```

---

## 一、MES 对接

### 1. 依赖

引用 `MES_HAI_5.0.4.104\net462\MES_HAI.dll`（构建时自动拷到输出目录，另含
`MES.Tools.Identifiers.dll` / `LogLibrary.dll` / `log4net.dll`）。

SDK 路径可在构建时覆盖：

```powershell
dotnet build FaceAccessTool.sln -c Release -p:MesSdkDir="D:\somewhere\net462"
```

### 2. 服务器配置

MES_HAI 运行时读取 **`C:\ProgramData\MESApps\CIM\MES_HAI.xml`**（位置固定，由 MES 团队下发），
内含 CIM 服务器 IP/端口。工程不读也不改这个文件。

### 3. 两个站位号（各管一件事）

| 配置项 | 用途 | 调用 |
|---|---|---|
| `MesStationInfoNo` | 取**站位描述** | `Login` → `Stations_ListInLine(station)` → 按 `StationName` 匹配 → `Station.Description` / `LineName` |
| `MesStationWorkOrderNo` | 取**机种 modeltype** | `Login` → `WorkOrder_GetActiveByStation(station)` → `WorkOrderDetail.ModelType` / `ModelTypeDescription` / `WorkOrder.Name` |

`Login(station, "", "")` 的账号密码留空（设备站标准写法，供应商范例一致）。

### 4. 取值时序（重要）

| 时机 | 取什么 | 代码位置 |
|---|---|---|
| **应用启动**（数据库连上之后） | 站位信息（描述/线体），缓存 | `MainForm.InitDb` → `MesService.RefreshStation` |
| 手动点顶栏「刷新」 | 站位信息重新取一次 | `MainForm.QueryMes` |
| **每次开始一次人脸核验** | 机种 modeltype（工单可能换线） | `MainForm.HandleImage` → `MesService.FetchModel` |

"一次核验"的判定：从"没有可用正面脸"进入"有一张合格正面脸"的那一刻取一次，之后同一次核验内不重复取。
失败不重试、不阻塞识别：MES 出错只影响本次核验结论（技能核验会判失败，不放大门）。

### 5. 切换到正式环境

```xml
<add key="MesMode" value="Live" />
```

代码无需改动。`Mock` 模式下数据是模拟的，界面与日志都会标注 `Mock`。

---

## 二、技能/许可判定（两种策略，二选一）

配置 `SkillSource`：

| 值 | 含义 | 网络开销 |
|---|---|---|
| `Permits`（默认，推荐） | **启动时一次性拉取"本站全部许可"**，核验时只在内存查表 | 每人一次核验 0 次请求 |
| `Api` | 每次核验都调用一次外部接口 | 每次核验 1 次请求 |

### 2.1 Permits 策略（推荐）

拉取来源优先级：`PermitApiUrl` > `PermitFilePath` > 模拟。

```http
GET {PermitApiUrl}?station={站位号}
→ [
    { "staff_id": 10001, "staff_name": "张三", "station": "ST02",
      "model_type": "M5C3-FACE-01", "valid_from": null, "valid_to": "2026-12-31" }
  ]
```

也接受 `{"data":[...]}` / `{"items":[...]}` 包装；`staff_id` 必须 > 0；`valid_to` 为空表示长期有效。

本地比对规则：`StaffID 命中` 且 `当前时间在 valid_from~valid_to 内` → 具备技能。

失败策略：拉取失败时保留上一份缓存并记录错误；`AllowVerifyWithStalePermits=false`（默认）时
**无数据即不放行**，避免网络故障导致误开闸。

离线演练：`PermitFilePath` 指向一个 JSON 文件（格式同上）即可，不需要服务器。

### 2.2 Api 策略（实时逐次核验）

```
POST {SkillApiUrl}
{"station":"ST01 SIM·门禁门位","staff_id":10001,"staff_name":"张三","model_type":"M5C3-FACE-01"}

→ {"qualified": true, "message": "具备该站技能", "code": 0}
```

### 2.3 判定与设备表现（两种策略一致）

| 情况 | 结果 |
|---|---|
| 具备（`qualified=true` / 在许可名单且未过期） | 通过 → 设备全屏绿底 `OK` → 按策略暂停采集 |
| 不具备 | 拒绝 → 设备全屏红底 `NG` → 停 4 秒 |
| 接口超时 / 非 200 / 解析失败 / 许可未加载 | 判**核验失败**，不放行，界面与日志记录原因 |


---

## 三、配置项总表（App.config）

| 键 | 默认 | 说明 |
|---|---|---|
| `Port` / `AutoConnect` | COM5 / true | CoreS3 串口与自动连接 |
| `Threshold` / `MinGap` / `ConfirmFrames` | 0.45 / 0.13 / 2 | 人脸判定：绝对分 + 与第二名差距 + 最近 3 帧中 2 帧命中 |
| `FrontalYaw` / `MinFacePx` / `MinDetScore` | 0.18 / 70 / 0.8 | 正面门控（偏航角 / 人脸宽度 / 检测置信） |
| `PauseMinutes` | 30 | 识别通过后暂停采集的分钟数（下发到设备） |
| `MesMode` | Mock | `Mock` / `Live` |
| `MesStationInfoNo` / `MesStationWorkOrderNo` | ST01 / ST02 | 两个站位号（描述 / 工单） |
| `SkillApiUrl` / `SkillTimeoutMs` | 空 / 3000 | 技能核验接口 |
| `SaveFrames` / `FramesDir` | true / data\admin_frames | 是否保存画面与目录 |

---

## 四、后续可加的业务钩子（现在没做，位置已留好）

| 需求 | 挂载点 |
|---|---|
| 开门继电器 / 闸机 | `MainForm.HandleImage` 中 `status == "authorized"` 分支 |
| 记录留痕（谁、何时、哪个站、哪个机种、结论） | 同一分支里追加 `Db`/文件/HTTP 上报 |
| 换工单时刷新机种 | 已有：每次核验开始自动取一次 |
| 技能结果回传 MES | `Skill` 返回后按需调用 MES 的过站/记录接口 |
