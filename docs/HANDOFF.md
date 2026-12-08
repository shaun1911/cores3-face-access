# 交接文档（给接手的 DSH / 开发者）

> 读这份就够开工。深度细节按需跳转：`docs/INTEGRATION.md`（MES/许可 API 对接）、
> `docs/MIGRATION.md`（换电脑装环境）、`docs/SPEC.md`、`docs/PROTOCOL.md`、`docs/FIRMWARE.md`。

---

## 0. 一句话现状

M5Stack CoreS3 采集人脸 → Windows 管理端识别（AFS 库 402 人）→ 取 MES 站位/机种 →
按本站许可判定该员工能否在本站作业 → 结果回传设备（绿底 OK / 红底 NG）。

**管理端不在时设备自动待机**：8 s 收不到任何入站字节就停采集、黑屏显示 `STANDBY / PC offline`、
背光降到 15%；收到任意字节立即唤醒并回 `{"ev":"wake"}`。

**功能链路已打通并实测；固件版本 v2.0；剩 3 个已知问题（见 §7）。**

---

## 1. 环境（本机已验证的版本）

| 组件 | 位置 / 版本 |
|---|---|
| .NET SDK | `F:\M5Stack\tools\dotnet-sdk\dotnet.exe`（8.0.428），工程 TargetFramework=net48 |
| Python | 3.13.7；`numpy opencv-python pymysql pyserial pillow` |
| ESP-IDF | `F:\M5Stack\tools\esp-idf-6.1.1`（6.1.1），构建脚本 `F:\M5Stack\tools\cores3.ps1` |
| MariaDB | 便携版 `F:\M5Stack\tools\mariadb`，**端口 3307**，root 无密码，库 `afs2`（另有 `afs`） |
| MES SDK | `F:\M5Stack\MES_HAI_5.0.4.104\net462`（专有，不随仓库分发） |
| 仓库 | https://github.com/shaun1911/cores3-face-access （**公开**，main 分支） |
| 迁移包 | `F:\M5Stack\face-access\dist\*.zip`（源码 0.3MB / 资产 160MB，资产含数据库与 SDK，**禁止外传**） |

> 凭据：本机 Git Credential Manager 已缓存 GitHub 账号（`git credential fill` 可取用）。
> **不要**把 token 打印到终端或写进文件。
> 仓库是公开的：提交前先 `git status` 确认没有把 `data/`、模型、MES SDK 带进去。

---

## 2. 硬件

| 设备 | 标识 | 注意 |
|---|---|---|
| **CoreS3（本项目）** | MAC `7c:4f:ad:af:ae:8c`，**COM5** | 可以随便刷 |
| StackChan | MAC `7c:4f:ad:af:92:3c`，COM3 | **不要刷** |
| Chain Captain | MAC `c4:9e:7e:13:fb:d4`，COM4 | **不要刷** |

板子：ESP32-S3 rev v0.2 / 16MB flash / **8MB PSRAM（必须是 QUAD，写 OCT 会 boot loop）**。

串口是 USB-CDC，**同一时刻只能被一个程序占用**：管理端连着时，`tools/pc_listen.py`、
`tools/log_dump.py`、`esptool` 全部会报 "拒绝访问"。抓日志前先关管理端。

---

## 3. 数据流

```
CoreS3                         管理端（C#）                         外部
──────                         ────────────                        ────
相机 GC0308 320x240 RGB565
  │ JPEG(q80 ~8-11KB)
  │ FIMG 帧 + crc32
  └── USB-CDC 921600 ───────► 解析 → 正面门控 → ArcFace → 与 AFS 库比对
                                  │ 通过阈值/差距/投票
                                  ├─► 技能判定：本站许可缓存（或技能 API）
                                  │      站位描述 + StaffID + 姓名 + modeltype
                                  └──► 回 JSON：authorized / denied / unknown
                                          │
                               {ev:result, staff_id, name…}
  ◄─────────────────────────────┘
  LVGL：请看这里 / 识别中 / 通过 → 全屏绿 OK；无权限 → 全屏红 NG
```

---

## 4. 已实现 + 实测数据

| 能力 | 状态 | 证据 |
|---|---|---|
| 人脸识别（AFS 402 人 / 609 模板） | ✅ | 本人 sim 0.59–0.66、与第二名差距 0.19–0.28 |
| 判定规则 | ✅ | 绝对分≥0.45 **且** 差距≥0.13 **且** 最近 3 帧 2 帧命中 |
| 阈值依据 | ✅ | 278 个冒充者差距最大 0.109；本人 p10 = 0.113 |
| 正面门控 | ✅ | yaw≤0.18、脸宽≥70px、置信≥0.8、脸不切边 |
| MES 站位描述 | ✅ | 启动取一次：`Login` → `Stations_ListInLine` → `Station.Description` |
| MES 机种 | ✅ | 每次开始核验取一次：`WorkOrder_GetActiveByStation` → `ModelType` |
| 本站许可 | ✅ | 启动一次性拉取，核验本地查表（`SkillSource=Permits`） |
| 设备端 UI | ✅ | 黄色 2×2「请看这里」/ 竖排「识别中·通过」/ 绿 OK / 红 NG |
| 姓名显示 | ✅ | PC 渲染 300×56 RGB565 位图经 `FNAM` 帧推给设备（无需中文字体） |
| 通过后暂停采集 | ✅ | 默认 30 分钟，管理端可下发/立即恢复 |
| 固件协议 | ✅ | grab 60–180ms、send 1–45ms、回包 7–300ms、CRC 0 错 |

---

## 5. 代码地图

```
csharp/FaceAccessTool/
├── MainForm.cs          全部 UI + 业务编排（当站核验/识别记录/本站许可/人员/日志）
├── FaceEngine.cs        YuNet 检测（含 5 点）+ ArcFace 特征 + 自定义相似变换对齐
├── Db.cs                AFS 只读：Templates()/LoadEmbeddings()/StaffNames()/Authorizations()
├── Protocol.cs          FIMG 帧编解码、CRC32、EncodeResult、EncodeNameFrame
├── SerialLink.cs        串口读写 + 端口枚举
├── Mes/                 接口(IMesClient) + Live(真 MES_HAI) + Mock + MesService(时序)
└── Skill/               SkillGate(策略) + StationPermits(许可源 Http/File/Mock) + SkillClient(Api)

firmware/core3_face_idf/
├── main/main.c          相机/JPEG/USB/LVGL 主循环（约 700 行，含大量注释）
├── main/face_detect.cpp ESP-DL 封装（当前检出率为 0，见 §7）
├── main/font_cn.c       未识别到人脸/通过/中（10 字形）
├── main/font_big.c      请看这里（108px）
├── main/font_ok.c       OK / NG（150px）
├── partitions.csv       factory 6MB（ESP-DL 模型撑大后改的）
└── sdkconfig.defaults   QUAD PSRAM / 16MB flash / GC0308 / USB-CDC console
```

---

## 6. 常用命令

```powershell
# 编译管理端
dotnet build F:\M5Stack\face-access\csharp\FaceAccessTool.sln -c Release
# 运行（GUI 会被 Start-Process 拉起；看日志文件判断状态）
csharp\run.ps1                 # builds + launches bin\x64\Release\net48 (the only valid location)
Get-Content F:\M5Stack\face-access\csharp\FaceAccessTool\bin\x64\Release\net48\admin.log -Encoding UTF8

# 固件编译（约 2 分钟；原来的 cores3.ps1 已不存在，用 IDF 自带环境脚本）
cd F:\M5Stack\face-access\firmware\core3_face_idf
. F:\M5Stack\tools\idf-env.ps1 ; idf.py build

# 烧写（COM5；after hard-reset）
$py="C:\Users\sean8\.espressif\python_env\idf6.1_py3.13_env\Scripts\python.exe"
cd F:\M5Stack\face-access\firmware\core3_face_idf\build
& $py -m esptool --chip esp32s3 -p COM5 -b 460800 --before default-reset --after hard-reset write-flash `
  --flash-mode dio --flash-size 16MB --flash-freq 80m `
  0x0 bootloader\bootloader.bin 0x8000 partition_table\partition-table.bin 0x10000 core3_face_idf.bin

# 设备日志（先关管理端）
cd F:\M5Stack\face-access; python tools\log_dump.py COM5 10

# 待机验收（管理端关闭状态跑）：静默应 0 帧，ping 后应收到 wake 且帧恢复
python tools\standby_test.py COM5

# 数据库（便携版必须先启动，否则管理端识别不可用）
Start-Process 'F:\M5Stack\tools\mariadb\mariadb-11.4.14-winx64\bin\mysqld.exe' `
  -ArgumentList '--defaults-file=F:\M5Stack\tools\mariadb\data\my.ini','--port=3307','--console' -WindowStyle Hidden
F:\M5Stack\tools\mariadb\mariadb-11.4.14-winx64\bin\mysql.exe --no-defaults -h 127.0.0.1 -P 3307 -u root afs2 -e "SELECT COUNT(*) FROM t_staff;"

# 阈值/判定研究（离线，读 data/admin_frames）
python tools\threshold_study.py
python tools\gap_rule_study.py
```

---

## 7. 已知问题（接手第一优先级）

### 7.1 屏幕闪烁（相机运行时）
- 现象：相机采集期间屏幕持续轻微闪烁；关掉相机（诊断固件 v0.7-diag）完全不闪。
- 已排除：LVGL 缓冲已在内部 RAM（BSP 默认 `buff_spiram=false`）、无人时零重绘（状态去重已加）。
- 结论方向：相机 DVP 采集/PSRAM 写入与显示刷新的资源争用或供电/EMI。
- 建议路线：① 空闲时完全关闭相机（触摸唤醒）；② 降低 XCLK/帧率验证是否减轻。
- 现状：**未解决**，但已缓解三层：① 管理端不在时自动待机（相机全停）；② 识别通过后暂停 30 分钟；③ 预览刷新节流为每 2 帧一次。
  现在只有"正在识别"的那几秒仍可能看到轻微闪烁。

### 7.2 端侧人脸检测返回 0（ESP-DL）
- 现象：`fd_detect()` 恒 0；同一帧 PC 的 YuNet 检出 0.93。
- 已排除：模型注册名（必须带 `.espdl`）、RGB565 BE/LE、RGB888 展开、16 字节对齐。
- 影响：`{"cmd":"gate"}` 的"没人脸不传输"目前默认关闭（`s_fd_gate=false`），设备仍每 2 秒推一帧。
- 建议路线：把设备端原始 RGB565 缓冲导出，离线用几种像素约定分别喂模型定位问题。

### 7.3 延迟 ~2 秒
- 原因：暗光下相机自动曝光把帧率压到 0.5–7 fps（`DQBUF` 等约 1.2s）。
- 已试：V4L2 控制项全空（该驱动未暴露曝光/增益），无法锁曝光。
- 缓解：加光；或下沉 `esp_cam_sensor` 改寄存器（成本高、噪点增加）。

---

## 8. 待办（按建议顺序）

1. **补许可自动刷新**：每 30 分钟 / 换工单（modeltype 变化时）自动重拉本站许可，压缩撤销时延。
2. **界面开关：模拟"不具备技能"**，方便演示红 NG 路径（现在只能改配置）。
3. 闪烁与端侧检测（§7.1 / §7.2）。
4. 真机联调：`SkillApiUrl` / `PermitApiUrl` 填真实地址；`MesMode=Live` + `MES_HAI.xml` 就位。
5. 业务钩子：开门继电器、留痕上报（挂载点见 `docs/INTEGRATION.md` §四）。

---

## 9. 踩坑清单（都是真踩过的，别重犯）

| 坑 | 现象 | 处理 |
|---|---|---|
| **PowerShell 改源码** | 中文注释被 `Get-Content/Set-Content` 往返变成乱码，甚至吞掉下一行 | 改文件只用 `edit`/`write` 工具或 Python 脚本；不要用 PS 做文本往返 |
| 串口独占 | 脚本报 PermissionError / 设备不在 | 先关管理端 |
| flash 偶发损坏 | 刷完启动 `Assert failed in verify_load_addresses` | 重新执行一次 `write-flash`（hash 校验会通过） |
| PSRAM 模式 | 无限重启 `octal_psram: chip not connected` | `CONFIG_SPIRAM_MODE_QUAD=y`，必须 |
| 分区太小 | ESP-DL 加入后 `app partition is too small` | 已改 `partitions.csv`：factory 6MB |
| 帧内打日志 | PC 解析 CRC 全错、收不到帧 | 帧头与负载之间绝对不能 `ESP_LOG` |
| 短写截断 | 8KB TX 缓冲塞不下 8.2KB 帧 | 已改 `write_all()` 分块 + 16KB TX 缓冲 |
| 中文显示 | LVGL 默认字体无汉字 | 用 `lv_font_conv` 只抽需要的字形（`font_cn.c` / `font_big.c` / `font_ok.c`） |
| 模型注册名 | `FbsLoader: Model ... is not found` | 名字必须与 `.espdl` 文件名完全一致，含后缀 |
| 管理端编译锁文件 | `MSB3027 文件锁定` | 先 `Stop-Process FaceAccessTool` 再 build |
| 串口号漂移 | COM5 变其他 | 顶栏刷新串口；`App.config` 的 `Port` |
| **管理端重开后设备不回** | 数据库没启动 → 旧版 `InitDb` 抛异常，后面的自动连串口从未执行 → 没有心跳 → 设备保持待机 | 已修：设备连接与数据库解耦（先连串口/心跳，识别初始化失败每 20 s 重试）；排查时先看 admin.log 有没有 `数据库/识别初始化失败` |
| 待机验收偶尔 `silent=False` | 端口缓冲里还有待机前未读走的帧 | `tools/standby_test.py` 已改为先丢弃 1.5 s 旧数据再计数 |
| `vTaskDelay(0)` 不切换任务 | 空闲时 IDLE 饿死、看门狗告警 | 让出 CPU 要用 `vTaskDelay(1)` 或 `taskYIELD()` |
| 串口写入非原子 | 读线程的 JSON 回包插进帧头与负载之间 → PC 端 CRC 错 | 所有写串口的地方共用一把 `s_tx_lock` |
| `git` 的 stderr 触发 PowerShell NativeCommandError | `idf.py build` 看起来失败，其实成功 | `cmd /c "idf.py build > build\build_last.log 2>&1"` 再看日志 |
| **构建 .sln 输出到 x64 子目录** | 改了代码却像没生效（在跑 `bin\Release` 的旧 exe） | 统一用 `csharp\run.ps1`，它只启动 `bin\x64\Release\net48` 并检查 exe 是否比源码新 |

---

## 10. 验收（接手后 10 分钟内可跑一遍）

1. `dotnet build csharp\FaceAccessTool.sln -c Release` → 成功
2. 启动 exe，日志出现：`数据库连接成功…` / `MES 站位信息: …` / `本站许可(…)：N 条`
3. 设备屏幕：黄色「请看这里」+ 右侧竖排「未识别到人脸」
4. 站到镜头前：界面显示姓名 + `具备技能`；设备全屏绿 OK，管理端 30 分钟内不再收帧
5. 把 `PermitMockStaffIds` 改成别的 StaffID → 再次刷脸 → 应显示 `不具备技能` + 红 NG
6. `MesMode=Live` 启动：日志应打印 `MES 站位信息: <真实>` 或明确的 `登录失败(...): NotLogged`（服务器不可达时不会崩）

---

## 11. 安全/合规红线

- 数据库（`data/*.sql`、`*.db`）含**员工姓名、工号、人脸照片**：禁止入库、禁止外传。
- `MES_HAI.dll` 等 MES 组件为**专有软件**：禁止二次分发。
- 人脸模型权重授权需自行确认（InsightFace 模型通常仅限非商业研究）。
- 仓库保持 **private**，除非确认可以公开。
