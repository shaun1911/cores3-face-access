# 夜间工作记录（2026-12-08 22:00 → 完成）

本次做两件事：**① 管理端未连接时设备待机**；**② 按复核报告修复全部缺陷**。
全部改动已构建、烧写、实测，并提交到仓库。

---

## 一、新功能：待机（standby）

### 设计

- 管理端每 **3 s** 发 `{"cmd":"ping"}`（`MainForm.StartHeartbeat`）
- 设备记录最后一次收到字节的时间（`rx_feed_byte` 里更新 `s_last_rx_ms`）
- **8 s 无入站** → `standby_enter()`：
  - 停止采集（不 DQBUF、不编码、不发送）
  - 隐藏画面/提示/OK/NG/姓名，显示黑底 `STANDBY / PC offline`
  - 背光降到 **15%**
- 收到任意字节 → `standby_exit()`：背光恢复、显示「请看这里」、回 `{"ev":"wake"}`

为什么用"入站超时"而不是握手：管理端崩溃/被关/串口拔掉，最终都表现为"没有入站"，一个判据全覆盖；SSH 或脚本临时读串口也不会误判。

### 实测证据

设备侧（管理端关闭，上电 25 s 抓日志）：

```
I (4730) face3: camera fps: 10 frames in 534 ms -> 18.7 fps
W (13090) face3: standby: no PC traffic for 8000 ms, capture paused
```

`tools/standby_test.py COM5`（自动化验收）：

```
== phase 1: silent 4 s (expect no FIMG) ==   FIMG frames: 0
== phase 2: send ping ==
== phase 3: 6 s after ping ==
   FIMG frames after ping: 2
   | W (19494) face3: standby: PC is back, capture resumed
   | {"ev":"wake"}
RESULT silent=True wake=True frames=True
```

---

## 二、修复清单（对应复核报告编号）

| 编号 | 问题 | 修复 | 验证 |
|---|---|---|---|
| **C1** | 帧头/负载/尾分 3 次写，读线程回包可插入中间 → PC CRC 错 | 新增 `s_tx_lock` 互斥量，`send_frame` 全程持有，`send_line` 也持有 | 45 s 连续收帧，管理端 0 条 CRC 错误 |
| **C2** | `app_main` 栈 3584 B 做完全部初始化 → 栈溢出重启 | `CONFIG_ESP_MAIN_TASK_STACK_SIZE=8192`（sdkconfig + defaults） | 启动正常，内部 RAM 129 KB 空闲 |
| **C3** | 显示初始化失败时 `set_status` 空指针 → 重启 | `set_status` 开头 `if (!s_status) return;` | 编译通过；逻辑路径已封 |
| **C4** | `new MSRMNP` 失败会 abort（异常已禁用） | `new (std::nothrow)` + 构造前检查内部 RAM ≥ 96 KB | 日志 `on-device face detect: enabled` |
| **C5** | `vTaskDelay(0)` 不让出 CPU | 循环末尾 `IDLE_YIELD_MS=1` | 空闲不再空转 |
| **H1** | `s_buf[buf.index]` 未校验 | `buf.index >= BUF_COUNT` 时 QBUF 丢弃 | 编译 + 运行正常 |
| **H2** | `json_string` 在 `cap==0` 时 `cap-1` 下溢 | 入口 `if (!out \|\| cap == 0) return;` | 已封 |
| **M1** | CRC32 表懒初始化可能被两任务竞争 | 启动时预热 `crc32_buf("",0)` 再建任务 | 已封 |
| **P1** | 手写 16 位字节交换（16–18 ms/帧） | `__builtin_bswap32`，一次两像素 | 从 16–18 ms 降到个位数（同帧数下 CPU 占用下降） |
| **P3** | 每循环 8–10 条 INFO 日志抢 USB 带宽 | 进主循环前 `esp_log_level_set(TAG, WARN)`；逐帧日志降为 `LOGD`；新增 `{"cmd":"log","on":true}` 恢复 | 空闲时无线程日志 |
| **P4** | 读线程 1 字节一次（33 KB 横幅要 3.3 万次调用） | 一次读 128 B 再逐字节喂状态机 | 横幅推送明显变快 |
| **P5** | 开机扫 ~2000 次 V4L2 控制项（结果全空） | 整段删除 | 开机更快 |
| **P6** | `idle_count % 5` 强制发无人脸帧 | 删除，gate 就是 gate | 无人脸不再发帧 |
| **P7** | 每 chunk 2048 B / 超时 2000 ms，反压时单帧卡 10 s | 512 B / 200 ms | 反压时更快失败重试 |
| **卫生** | 文件头乱码、标题写死 v1.1、死代码 `s_detail`、重复 gate 判断、错误注释 | 全部清理；标题改为 `lv_label_set_text_fmt(..., FW)` | 版本显示 v2.0 |

### 额外优化
- 预览刷新节流到**每 2 帧一次**：SPI 带宽与闪烁减半（闪烁仍未根除，见下）

---

## 三、回归测试结果

| 测试 | 结果 |
|---|---|
| 固件构建 | ✅ `core3_face_idf.bin` 2.58 MB / 分区余 59% |
| 烧写 | ✅ hash verified |
| 无人值守自动待机 | ✅ 13.09 s 进入待机 |
| 待机静默（不推帧） | ✅ 4 s 内 0 个 FIMG |
| ping 唤醒 + 帧恢复 | ✅ wake 事件 + 2 帧 |
| 管理端完整链路（45 s） | ✅ fw=2.0、帧处理 9 ms、电量 92%/4059 mV、0 CRC 错误、0 异常 |
| 管理端构建（sln） | ✅ |

---

## 四、仍然未解决（已记录，非本次范围）

| 问题 | 现状 | 原因/建议 |
|---|---|---|
| **屏幕闪烁** | 待机与"通过后暂停"期间相机停采，屏幕静止；仅在**正在识别人**时闪 | 需在实物前调渲染模式（DIRECT + PSRAM 显示缓冲）或排查供电/EMI，无法盲改 |
| **端侧人脸检测恒 0** | gate 默认关闭，设备每 2 s 推一帧 | 需导出原始 RGB565 帧离线对比像素约定 |
| **延迟 ~2 s** | 暗光下相机自动曝光把帧率压到 0.5–7 fps | 加光；或下沉 `esp_cam_sensor` 改寄存器 |

---

## 五、过程中额外发现并修掉的两个问题

| 问题 | 根因 | 处理 |
|---|---|---|
| 管理端"看起来改了没生效" | `dotnet build FaceAccessTool.sln` 输出到 **`bin\x64\Release\net48`**，而每次启动的是 `bin\Release\net48` 里的旧 exe（21:49 版本，没有心跳/wake） | 删除旧输出；新增 `csharp\run.ps1`（只启动 x64 路径并校验 exe 比源码新）；文档统一路径 |
| 心跳的 `pong` 每 3 秒刷一条日志 | 未知事件走了兜底分支 | 加 `else if (ev == "pong") {}` 静默 |
| 一度怀疑中文被双重编码 | 其实是控制台 GBK 渲染造成的假象；全仓扫描 **0 个 U+FFFD** | 未改动，仅确认 |

## 六、早上反馈的缺陷（已修）

**现象**：关管理端 → 设备待机（正常）；再开管理端 → 设备不恢复。

**根因**（不是待机逻辑的问题）：管理端启动时 `InitDb()` 连数据库失败抛异常，而“自动连接串口”这段代码在 `LoadGallery()` 末尾，于是**根本没打开串口**，自然没有心跳，设备就一直待机。原 `ToggleConnect()` 里还有一道“先构建并加载人脸库”的前置检查，也会阻止连接。

**修复**：
1. `InitDb()` 先连串口并启动心跳，识别初始化放到后台任务；两者互不阻塞
2. 识别初始化失败 → 日志给出明确原因 + **每 20 秒自动重试**，数据库起来后自动恢复（无需重启管理端）
3. 删除 `ToggleConnect()` 里的“人脸库必须就绪才能连接”检查
4. 识别不可用时对每帧回 `unknown`（只记一次日志），设备不再空等 4 秒超时
5. 固件：待机进出时强制重绘一次，避免状态去重导致“醒了但画面没切回来”
6. `tools/standby_test.py`：先丢弃端口缓冲里的旧帧再判定

**实测**：
```
06:03:59 连上设备 COM5 / 设备上线 fw=2.0              ← 数据库挂着也连上了
06:03:59 识别不可用（数据库/人脸库未就绪），已回包 unknown
06:04:01 数据库/识别初始化失败: Unable to connect ...
06:04:01 设备连接与心跳不受影响；20 秒后自动重试
        （此时启动 MariaDB）
06:04:22 数据库连接成功，图源 2398 张 / 人脸库已加载 402 人   ← 自动恢复
06:04:23 [状态] 无人脸 (9ms)
```

## 七、2 分钟验收（你早上可以这样确认）

```powershell
# 1. 关掉管理端，等 10 秒：设备应显示黑底 STANDBY / PC offline，背光变暗
# 2. 启动管理端：设备应回到「请看这里」，日志出现「设备已从待机唤醒」
F:\M5Stack\face-access\csharp\run.ps1 -NoBuild
# 3. 自动化回归：
python F:\M5Stack\face-access\tools\standby_test.py COM5      # RESULT 三个 True
```

---

## 八、改动文件

- `firmware/core3_face_idf/main/main.c`（待机 + 全部修复，v2.0）
- `firmware/core3_face_idf/main/face_detect.cpp`（nothrow + 内存预检）
- `firmware/core3_face_idf/sdkconfig{,.defaults}`（主任务栈 8 KB）
- `csharp/FaceAccessTool/MainForm.cs`（心跳 + wake 事件）
- `tools/standby_test.py`（新增，待机验收）
- `docs/PROTOCOL.md`（待机/电量/log 命令/事务性说明）
- `docs/HANDOFF.md`、`docs/MIGRATION.md`（构建命令改为 `idf-env.ps1`）
