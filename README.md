# 人脸门禁 + 当站技能核验（CoreS3 + Windows 管理端）

M5Stack CoreS3 采集人脸 → Windows 管理端识别 → 查 AFS 人员 → 问 MES 站位/机种 →
一次性拉取本站许可 → 本地判定该员工是否具备**当站作业技能** → 结果回传设备（绿 OK / 红 NG）。

> 设备只负责拍照与显示；识别、判定、联网全部在管理端完成。
>
> **接手/换人开发请先读 [docs/HANDOFF.md](docs/HANDOFF.md)**（现状、实测数据、已知问题、踩坑清单、常用命令）。

## 目录

```
face-access/
├── csharp/
│   ├── FaceAccessTool.sln           Visual Studio 解决方案
│   └── FaceAccessTool/              管理端（WinForms / .NET Framework 4.8）
│       ├── MainForm.cs              当站核验 / 识别记录 / 本站许可 / 人员与授权 / 日志
│       ├── FaceEngine.cs            YuNet 检测 + ArcFace 特征
│       ├── Db.cs                    AFS 数据库（只读）
│       ├── SerialLink.cs / Protocol.cs   CoreS3 串口协议
│       ├── Mes/                     MES 对接（Mock / Live，站位信息 + 活动工单机种）
│       └── Skill/                   许可/技能判定（Permits 一次拉取 / Api 逐次询问）
├── firmware/
│   ├── core3_face_idf/              ESP-IDF 工程（CoreS3 相机 + JPEG + USB-CDC + LVGL）
│   └── core3_face/core3_face.ino    Arduino 早期尝试（相机不可用，留作记录）
├── docs/
│   ├── INTEGRATION.md               ★ 正式环境对接说明（MES / 许可 API / 配置总表）
│   ├── SPEC.md / FIRMWARE.md / PROTOCOL.md / CSHARP.md / AFS-DATA.md
└── tools/                           标定与诊断脚本（阈值研究、设备日志、画面分析）
```

## 关键设计

- **识别**：YuNet 检测 → 5 点对齐 → ArcFace(512d) → 与 AFS 证件照/现场照比 cosine
- **判定**：绝对分 ≥ 0.45 **且** 与第二名差距 ≥ 0.13 **且** 最近 3 帧中 2 帧命中
  （实测：本人 0.59~0.66 / 差 0.19~0.28；278 个冒充者差距从未超过 0.109）
- **正面门控**：偏航角 ≤ 0.18、人脸宽 ≥ 70px、置信 ≥ 0.8、脸不能切边
- **待机**：管理端 3 s 心跳；8 s 无入站自动停采集、黑屏 STANDBY、背光 15%，收到命令即唤醒
- **MES 时序**：站位描述启动取一次；`modeltype` 每次开始核验取一次
- **许可策略**：启动时一次性拉"本站许可"，核验只查内存表（`SkillSource=Permits`）

## 构建

```powershell
# 管理端（sln 是 x64，产物在 bin/x64/Release/net48，用 run.ps1 免得跑错旧 exe）
.\csharp\run.ps1

# 固件（需要 ESP-IDF 6.1.1）
cd firmware/core3_face_idf && idf.py -p COM5 build flash
```

## 仓库里**没有**的东西（按需自行获取）

| 内容 | 说明 |
|---|---|
| AFS 数据库与导出（`data/*.sql`、`*.db`） | 含员工姓名/工号/人脸照片，禁止入库 |
| 现场采集画面（`data/admin_frames` 等） | 同上 |
| `MES_HAI.dll` 及依赖 | 由 MES 团队下发，授权不允许二次分发 |
| 人脸模型 `models/*.onnx` | 见 `models/README.md`（授权需自行确认） |
| 固件构建产物、LVGL 组件 | `build/`、`managed_components/` 由构建生成 |

## 配置

全部在 `csharp/FaceAccessTool/App.config`，逐项说明见 [`docs/INTEGRATION.md`](docs/INTEGRATION.md)。
没有服务器时可以整条链路离线跑：`MesMode=Mock`、`SkillSource=Permits`、`PermitMockStaffIds=<你的StaffID>`。
