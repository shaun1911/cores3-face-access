# 人脸门禁系统 · 规格（CoreS3 + 服务器比对）

> 决策已在 2026-12-08 的访谈里锁定，本文件是唯一方案源。任何改动先改这里。

## 1. 目标与边界

**目标**：CoreS3 作为门口终端 —— 拍到人脸、把脸交给服务器比对、按结果开闸或报警；
设备身份由管理员用桌面工具分配并下发。

**已锁定的四个决策**

| 决策 | 选择 | 理由 |
|---|---|---|
| 比对在哪跑 | **服务器**（设备只采集 + 显示 + 报警） | 已有 100–1000 人库；设备端 esp-who 的库是自增 ID、只能摄像头录入，接不上现有库 |
| 人脸库规模 | **100–1000 人** | 512 维浮点索引全量常驻内存约 2–16 MB，SQLite 足够，无需向量库 |
| 报警方式 | **本地声光**（屏幕红色警示 + 喇叭提示音） | 无网也要能报；服务器事件留作追溯 |
| 设备 ID 分配 | **PySide6 桌面工具**：串口读设备 → 服务器发 ID → 串口写回设备；工具负责把注册信息上传到 API 服务器 | 调试期可控，不需要在设备上做配网 UI |

**不在范围内**：手机 App、云端账号、活体检测、门锁继电器联动（预留接口但暂不实现）。

## 2. 架构（2026-12-08 修订：PC 本地识别，不使用服务器）

```
┌──────────────────────── PC (Windows) ────────────────────────┐
│  PySide6 管理应用  tool/main.py                              │
│    · 识别引擎  tool/recognizer.py  (YuNet + ArcFace/onnxruntime)│
│    · 人脸库    data/afs.db         (AFS dump 导入，2066 张脸)  │
│    · 串口线程  收图像帧 → 识别 → 回写 StaffID                 │
└───────────────────────────▲──────────────────────────────────┘
                            │ USB-CDC：二进制帧 + JSON 行
                            ▼
┌──────────────────────── CoreS3 ───────────────────────────────┐
│  摄像头 → 人脸检测 → JPEG → 推帧 → 等 result → 屏显/声光报警    │
└───────────────────────────────────────────────────────────────┘
```

**变更说明**：不再需要 HTTP 服务、设备注册、令牌、事件库。设备只连 PC。
`server/` 下的集中式实现保留作备选部署，本方案不使用；唯一共用的是 `data/afs.db`。
协议见 [PROTOCOL.md](PROTOCOL.md)。

识别流水线（PC 侧，已实测）：YuNet 检测 → 5 点对齐 112×112 → ArcFace 512 维 → 全库余弦。
2066 人库单次识别 **29 ms**，时延预算见 PROTOCOL §5。

## 3. HTTP 契约（集中式备选部署，本方案不使用）

统一前缀 `/v1`，JSON。管理台接口可带 `X-Admin-Token`（服务端设 `FACE_ADMIN_TOKEN` 时强制）。

### 3.1 设备注册（管理台调用）

```
POST /v1/devices/register
{ "serial": "CORE3-0001", "name": "前台-1", "rotate_token": true }

200 { "device_uid": "ceec04317c456aab", "device_token": "qhgUPmAF…", "serial": "CORE3-0001", "name": "前台-1" }
```

- `device_uid` 就是"设备 ID"，16 位 hex；
- `device_token` 只在注册/轮换时返回一次，服务端只存 `sha256`；
- 同一 `serial` 重复注册会轮换令牌（旧令牌立即失效），便于换机/泄密处置。

### 3.2 识别（设备调用）

```
POST /v1/recognize
X-Device-Uid: <uid>
X-Device-Token: <token>
Content-Type: multipart/form-data, 字段 image=<jpeg>
    或  application/json {"image_b64": "..."}   ← 固件侧更省事，二选一

200 {
  "request_id": "…",
  "status": "authorized" | "denied" | "unknown" | "no_face",
  "staff_id": 2152 | null,              ← 关键字段：AFS 的 StaffID
  "person_code": "2152" | null,         ← 同一值的文本形式（非数字 ID 用它）
  "person_name": "…" | null,            ← 仅用于显示，不参与任何匹配
  "similarity": 0.9302,
  "alarm": false,
  "action": "open" | "alarm" | "none",
  "message": "已授权"
}
```

**匹配只按人脸向量做，姓名不进任何计算**；库里 `persons.code` 存的就是 `StaffID`，
所以返回的 `staff_id` 就是 AFS 里对得上的那个 ID。同名无关、重名也不影响。

判定矩阵：

| 情况 | status | action | 设备表现 |
|---|---|---|---|
| 命中且 `authorized=1` | `authorized` | `open` | 绿色 + 短提示音 |
| 命中但 `authorized=0` | `denied` | `alarm` | 红色 + 报警音 + "未授权" |
| 未命中（相似度 < 阈值） | `unknown` | `alarm` | 红色 + 报警音 + "未登记" |
| 画面无人脸 | `no_face` | `none` | 保持待机 |

401 = 设备未注册 / 令牌错误（设备应提示重新分配）。

### 3.3 管理接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/healthz` | 人数/人脸数/阈值/时间 |
| GET | `/v1/devices` | 设备列表（含 `last_seen_at`/`seen_count`） |
| POST | `/v1/devices/{uid}/token` | 轮换令牌并返回新令牌 |
| GET | `/v1/persons` | 人员 + 照片数 + 授权位 |
| POST | `/v1/persons` | 新建/更新人员 `{code,name,authorized,note}` |
| POST | `/v1/persons/{code}/authorized` | 开关授权 `{authorized: bool}` |
| POST | `/v1/persons/{code}/photos` | multipart `files` 多张，抽特征入库 |
| GET | `/v1/events?limit=50` | 识别事件（含相似度、设备、人员） |

## 4. 串口协议（管理台 ↔ 设备）

USB-Serial/JTAG，115200，**一行一个 JSON**，UTF-8，`\n` 结尾。设备启动日志是普通文本行，工具只解析以 `{` 开头的行。

| 方向 | 报文 |
|---|---|
| 工具 → 设备 | `{"cmd":"info"}` |
| 设备 → 工具 | `{"ok":true,"serial":"CORE3-0001","mac":"7c:4f:ad:…","fw":"3.0","uid":"<已存 uid 或空>","server":"<已存地址或空>"}` |
| 工具 → 设备 | `{"cmd":"provision","uid":"…","token":"…","server":"http://192.168.3.252:8765","wifi_ssid":"…","wifi_pass":"…"}` |
| 设备 → 工具 | `{"ok":true}`（写 NVS 成功后设备重启） |
| 工具 → 设备 | `{"cmd":"reboot"}` |

约束：
- `serial` 用芯片 MAC 派生（`esp_read_mac` → hex），保证唯一且工具能核对；
- `provision` 的 `uid/token/server` 必填，`wifi_*` 可空（空则沿用已存凭据）；
- 设备写 NVS 后回 `{"ok":true}` 再重启，工具据此外提示成功。

## 5. 数据模型（SQLite，`face-access/data/face_access.db`）

```sql
devices(uid PK, serial UNIQUE, name, token_sha256, created_at, last_seen_at, seen_count)
persons(id PK, code UNIQUE, name, authorized, note, created_at)
face_embeddings(id PK, person_id FK, embedding BLOB(512×f32), dim, source, created_at)
events(id PK, device_uid, person_id, similarity, decision, detail JSON, created_at)
```

一个人员可有多张脸（多角度），匹配取全库最大值；1000 人 × 3 张 = 3000 × 512 × 4B ≈ 6 MB。

## 6. 里程碑与验收

| 阶段 | 内容 | 验收证据 | 状态 |
|---|---|---|---|
| M1 | 服务端（注册/识别/授权/事件）+ 管理台骨架 | `tests/scenario.py` 四分支全 PASS；`tests/tool_smoke.py` PASS | ✅ 本机已过 |
| M2 | CoreS3 固件：拍照→JPEG→HTTP→屏显/报警；NVS 存 uid/token；串口 info/provision | 上机：刷入后工具能读写设备；模拟卡/真卡识别 | ⏳ 待裸 CoreS3 |
| M3 | 真实库导入 + 阈值标定 | 导入 100–1000 人，现场测 FAR/FRR，阈值落到 0.35–0.5 之间 | ⏳ 需要你的库导出 |
| M4 | 加固：HTTPS 或内网隔离、令牌轮换、断网降级（本地缓存最近授权名单 + 报警）、事件留存图片 | 断网仍能报警；令牌泄露可一键失效 | ⏳ |

## 7. 风险与对策

| 风险 | 影响 | 对策 |
|---|---|---|
| 现有 240×240 库**可能不是对齐人脸** | 特征质量差，相似度整体偏低 | 导入前跑一次"检测+对齐"批处理（`cli.py import` 已内置）；无脸/多脸的图人工复核 |
| 阈值一刀切 | 光照差时误拒、相似人员误通过 | M3 用真实样本画相似度分布再定阈值；服务器支持 `FACE_THRESHOLD` 环境变量热调 |
| GC0308 画质 + 广角 | 距离>1.2m 或侧脸失败率高 | 设备端限制识别距离（人脸框像素阈值）、屏上给"靠近一点"提示 |
| 网络抖动 | 识别请求失败 | 设备本地超时 3s → 显示"网络异常"；M4 加离线白名单缓存 |
| 单张照片即可通过（无活体） | 照片/手机屏可冒用 | 明确记为**已知限制**；需要时上双目活体或动作挑战（M5+） |
| 令牌以明文存设备 NVS | 物理拆机可读 | 内网部署 + 支持轮换；高安全场景上安全元件 |
| 人脸数据合规 | 法律风险 | 数据不出内网；事件人脸图留存期限与告知义务需你方确认 |

## 8. 未决（需要你提供）

1. ~~人脸库怎么给我~~ **已解决**：AFS dump 已收到并入库，标定见 [AFS-DATA.md](AFS-DATA.md)。
   剩余数据侧动作：① 去重 70 对重复档案；② 补 10,455 名在职员工的照片（当前仅 278 名在职有照片）。
2. **API 服务器是谁的**：用本仓库这套（FastAPI）还是你已有服务？已有的话按 §3 对齐字段即可，我把客户端指过去。
3. **授权位来源**：目前取 `t_staff.IsResign`（离职 → 未授权）。是否还要叠加人事/门禁系统的实时状态？
4. **报警到哪一步**：只本地声光，还是要同时推一条消息给你（企业微信/Telegram/邮件）？
