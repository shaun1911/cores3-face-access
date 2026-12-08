# Face-recognition access terminal with station-skill check

> A CoreS3 (ESP32-S3) terminal captures a face; a Windows admin tool recognises it,
> looks up the employee, asks MES for the station's model type, verifies the employee
> holds a **permit for that station**, and answers the terminal with a green **OK** or a
> red **NG**. The terminal only captures and displays — all recognition and networking
> happen on the PC.

<p>
<b>Stack</b>: ESP-IDF 6.1 · ESP-DL human_face_detect (MSR+MNP, int8) · GC0308 · LVGL 9 ·
.NET Framework 4.8 WinForms · YuNet + MobileFaceNet/ArcFace 512-d (ONNX Runtime) · MySQL/MariaDB
</p>

## 它解决什么问题

车间门禁只能证明"这个人是谁"，但真正要拦的是"**这个人能不能干这个站的活**"。
本项目的判定链是：

```
人脸 → StaffID → 站位描述 + 机种(modeltype) → 本站许可表 → 该员工是否具备当站技能
```

- 设备端：只拍照、只显示（黄字「请看这里」/ 竖排状态 / 整屏绿 OK / 整屏红 NG）
- 管理端：识别、MES 查询、许可判定、审计日志
- 管理端不在线时设备**自动待机**（停采集、黑屏、背光 15%），收到命令立即唤醒

## 架构

```
 CoreS3 (ESP32-S3)                    Windows admin tool                外部系统
 ─────────────────                    ──────────────────                ────────
 GC0308 320x240 RGB565
   │ JPEG q80 (~8-11 KB)
   │ "FIMG" | len | seq | jpeg | crc32
   └──── USB-CDC ──────────────────►  YuNet detect
                                       → 5-pt align 112x112
                                       → ArcFace 512-d
                                       → cosine vs local face DB
                                            │
                                            ├─► MES: 站位描述(启动一次)
                                            │        活动工单机种(每次核验)
                                            └─► 许可表: 本站许可(启动拉取)
                                                 → 该 StaffID 在名单且未过期？
   ◄──── JSON verdict ──────────────────────┘
   LVGL: 请看这里 / 识别中 / 绿 OK / 红 NG
```

## 目录

```
face-access/
├── csharp/
│   ├── FaceAccessTool.sln              Visual Studio solution (x64)
│   ├── run.ps1                         build + launch (correct output path)
│   └── FaceAccessTool/
│       ├── MainForm.cs                 当站核验 / 识别记录 / 本站许可 / 人员与授权 / 日志
│       ├── FaceEngine.cs               YuNet + ArcFace + 自定义相似变换
│       ├── Db.cs                       只读人脸库访问
│       ├── SerialLink.cs / Protocol.cs 串口链（FIMG 帧 / JSON 控制）
│       ├── Mes/                        MES 对接（Mock / Live）
│       └── Skill/                      许可判定（一次拉取 / 逐次 API）
├── firmware/
│   ├── core3_face_idf/                 ESP-IDF 工程（相机 + JPEG + USB-CDC + LVGL）
│   │   ├── main/main.c                 采集/发送/显示状态机 + 待机
│   │   ├── main/battery.c              AXP2101 电量
│   │   ├── main/face_detect.cpp        ESP-DL 人脸检测封装
│   │   └── main/font_*.c               lv_font_conv 生成的 CJK / OK-NG 字形
│   └── core3_face/core3_face.ino       Arduino 早期尝试（相机不可用，留档）
├── docs/                               SPEC / PROTOCOL / FIRMWARE / CSHARP / AFS-DATA
│                                       INTEGRATION（对接）/ MIGRATION（换机）/ HANDOFF（交接）
├── tools/                              标定与诊断脚本（阈值研究、日志抓取、待机验收）
├── tests/                              端到端与冒烟测试脚本（Python）
├── server/                             AFS 数据导入与离线评估脚本
└── tool/                               设备模拟器 / 协议小工具
```

## 关键设计

| 主题 | 做法 | 实测依据 |
|---|---|---|
| 识别 | YuNet 检测 → 5 点对齐 → MobileFaceNet(ArcFace) 512 维 → cosine | 本人 0.59–0.66 |
| 判定 | 绝对分 ≥ 0.45 **且** 与第二名差距 ≥ 0.13 **且** 最近 3 帧 2 帧命中 | 冒充者差距最大 0.109，本人 p10 = 0.113 |
| 正面门控 | 偏航 ≤ 0.18、脸宽 ≥ 70px、置信 ≥ 0.8、不切边 | 侧脸/远景不参与判定 |
| 许可 | 启动一次性拉"本站许可"，核验只查内存表 | 核验 0 次网络请求 |
| MES 时序 | 站位描述启动一次；modeltype 每次核验一次 | 换工单自然跟上 |
| 待机 | 管理端 3 s 心跳，8 s 无入站 → 停采集 + 黑屏 + 背光 15% | `tools/standby_test.py` 自动验收 |
| 设备 UI | 2×2「请看这里」/ 竖排状态 / 绿 OK / 红 NG | 中文用 3 个按需生成的字库（24.6 + 113.6 + 130.6 KB，只含用到的字形） |

协议细节见 [`docs/PROTOCOL.md`](docs/PROTOCOL.md)，对接与配置见
[`docs/INTEGRATION.md`](docs/INTEGRATION.md)，换机/交接见
[`docs/MIGRATION.md`](docs/MIGRATION.md) 与 [`docs/HANDOFF.md`](docs/HANDOFF.md)。

## 构建

**管理端**（.NET SDK 8 可编 net48 工程；产物在 `bin/x64/Release/net48`）

```powershell
.\csharp\run.ps1                # 构建并启动（推荐）
```

**硬件**：M5Stack CoreS3（ESP32-S3 rev v0.2 / 16 MB flash / **8 MB QUAD PSRAM** /
GC0308 摄像头 / ILI9342C 320×240 / AXP2101 电源管理）+ 电池底座（可选，用于读电量）

**固件**（ESP-IDF 6.1.1；需要 `espressif/m5stack_core_s3` 4.1.0、`esp_video` 2.0.1、
`esp_new_jpeg` 1.0.2、`esp-dl` 3.3.16、`human_face_detect` 0.5.3、LVGL 9.6）

```powershell
cd firmware/core3_face_idf
# 若 MES SDK 不在默认路径：-p:MesSdkDir=... 只影响管理端
idf.py set-target esp32s3
idf.py -p COM5 build flash monitor
```

烧写要点：PSRAM 必须是 `CONFIG_SPIRAM_MODE_QUAD`（写成 OCT 会无限重启）；
ESP-DL 模型会把固件推到 ~2.5 MB，所以 `partitions.csv` 的 app 分区是 6 MB。

## 配置

全部集中在 `csharp/FaceAccessTool/App.config`，逐项说明见 `docs/INTEGRATION.md`。
没有服务器时可以整条链路离线跑：

```xml
<add key="MesMode" value="Mock" />            <!-- 站位/机种用模拟数据 -->
<add key="SkillSource" value="Permits" />     <!-- 许可名单在本地判定 -->
<add key="PermitMockStaffIds" value="10001" /> <!-- 演示用 StaffID -->
```

## 仓库里**没有**的东西

| 内容 | 原因 |
|---|---|
| 数据库与导出（`data/*.sql`、`*.db`） | 含员工姓名 / 工号 / 人脸照片，属个人信息，不入库 |
| 现场采集画面（`data/admin_frames` 等） | 同上 |
| 厂商 MES SDK（`MES_HAI*.dll` 等） | 第三方专有软件，不允许再分发；需向供应商获取 |
| 人脸模型 `models/*.onnx` | 权重授权需自行确认，见 [`models/README.md`](models/README.md) |
| 固件构建产物 / 依赖组件 | `build/`、`managed_components/` 由构建生成 |

## 已知限制

| 问题 | 现状 |
|---|---|
| 屏幕闪烁 | 仅在"正在识别人"的几秒内可见；待机与通过后暂停期间相机全停，屏幕静止。需在实物前试 LVGL DIRECT 渲染模式 |
| 端侧人脸检测 | ESP-DL 在设备上返回 0（PC 端同一帧检出 0.93），故 "无人脸不传输" 默认关闭 |
| 延迟 | 暗光下相机自动曝光把帧率压到 0.5–7 fps，单帧延迟可到 ~2 s |
| 识别鲁棒性 | 许可判定依赖名单新鲜度；撤销最快在下次拉取时生效 |

## 合规与隐私

- 本仓库**不含**任何真人照片或员工数据；`data/`、`samples/` 均在 `.gitignore` 中。
- 实际部署涉及人脸生物特征，请按当地个人信息保护法规取得告知与同意，并限制数据留存。

## 许可证

本仓库的源代码与文档采用 **Apache License 2.0** 授权，全文见 [`LICENSE`](LICENSE)。

```
Copyright 2026 the cores3-face-access authors

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at
    http://www.apache.org/licenses/LICENSE-2.0
```

**Apache-2.0 只覆盖本仓库自己的代码**。以下第三方内容各有自己的许可，
分发构建产物前请逐项确认，清单见 [`NOTICE`](NOTICE)：

| 内容 | 许可 | 注意 |
|---|---|---|
| Emgu.CV（管理端依赖） | **GPL-3.0 或商业授权** | 分发 exe 需遵守 GPL-3.0 或购买 Emgu 商业授权 |
| MobileFaceNet/ArcFace 权重 | InsightFace 模型库条款 | 通常仅限非商业研究，商用需替换或另行授权 |
| 固件内嵌中日字形（SimHei / Arial 子集） | 商业字体 | 量产前建议换成 Noto Sans SC / 思源黑体 |
| MES_HAI SDK | 供应商专有 | 不在本仓库内，禁止再分发 |

`License: Apache-2.0` — see [`NOTICE`](NOTICE) for third-party terms.
