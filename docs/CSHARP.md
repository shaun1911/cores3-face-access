# C# 管理端（.NET Framework 4.8）

设备只拍照、发帧、显示；**识别与判定全部在这台 Windows 上完成**，人脸库直接读 MySQL 表。

## 0. 本机数据库实例（用于验证）

官方 MySQL 8.x 的 Windows zip 下载被 CDN 403 拦截，本机又无管理员权限装服务，
所以验证用的是 **MariaDB 11.4.14**（MySQL 协议/语法兼容，MySqlConnector 直连无需改动）：

| 项 | 值 |
|---|---|
| 版本 | MariaDB 11.4.14（portable zip，`F:\M5Stack\tools\mariadb`） |
| 端口 | **3307**（避开真实 MySQL 的 3306） |
| 数据目录 | `F:\M5Stack\tools\mariadb\data` |
| 账号 | `root` / 空密码（仅本机 127.0.0.1 监听） |
| 库 | `afs`（已导入 227 MB AFS dump） |

启动 / 停止：

```powershell
# 启动（前台；关掉窗口即停）
F:\M5Stack\tools\mariadb\mariadb-11.4.14-winx64\bin\mysqld.exe --no-defaults `
  --datadir=F:\M5Stack\tools\mariadb\data --port=3307 --bind-address=127.0.0.1 `
  --max-allowed-packet=256M --console

# 导库（一次性，已做过）
cd F:\M5Stack\tools\mariadb\mariadb-11.4.14-winx64\bin
.\mysql.exe --no-defaults -h127.0.0.1 -P3307 -uroot `
  -e "CREATE DATABASE IF NOT EXISTS afs CHARACTER SET utf8mb4"
.\mysql.exe --no-defaults -h127.0.0.1 -P3307 -uroot --max-allowed-packet=256M afs `
  < F:\M5Stack\face-access\data\afs_dump.sql
```

导入结果（实测）：

| 检查 | 结果 |
|---|---|
| `t_staff` 行数 | **15,260**（比 Python 正则解析的 15,243 多 17 行——那些姓名里带括号/引号，**以库为准**） |
| `t_staffphoto` 行数 | 2,066 |
| BLOB 完整性 | `SHA1(Photo)` 与 `PhotoSHA1` 列**完全一致**（无损导入） |
| 有照片的在职员工 | 278 / 10,733 |

## 1. 编译与运行

```powershell
$env:PATH = 'F:\M5Stack\tools\dotnet-sdk;' + $env:PATH
cd F:\M5Stack\face-access\csharp\FaceAccessTool
dotnet build -c Release
.\bin\Release\net48\FaceAccessTool.exe
```

- 目标框架 **net48**（本机已装 .NET Framework 4.8 运行时；SDK 用免安装版 `F:\M5Stack\tools\dotnet-sdk`）。
- 依赖（全部走 NuGet，native DLL 由 `CopyNativeDeps` 目标复制到输出目录）：
  `Emgu.CV 4.11`（YuNet 检测）+ `Microsoft.ML.OnnxRuntime 1.17`（ArcFace）+ `MySqlConnector 2.4` + `Newtonsoft.Json`。
- 连接串在 `App.config`：`Server=127.0.0.1;Port=3307;User ID=root;Password=;Database=afs`。
- 模型目录与阈值在 `App.config` 的 `appSettings`（默认 `F:\M5Stack\face-access\models`、0.55）。

## 2. 界面与流程

| 区域 | 作用 |
|---|---|
| 顶栏 | DB 状态、特征数、阈值；串口选择/连接；重载人脸库；**构建特征库** |
| 识别页 | 大字显示 结论 / StaffID / 相似度 / 耗时，下面是逐帧日志 |
| 人员与授权 | 从 MySQL 读 `t_staff` + `face_embedding`，显示 StaffID / 姓名 / 是否授权 |

首次使用：点『构建特征库』→ 从 `t_staffphoto` 读原图、算 512 维特征、写回 `face_embedding` 表
（约 40 ms/张，2066 张约 1.5 分钟）。之后每次启动只读特征表。

## 3. 串口协议（与 Python 版完全一致）

- 图像帧（设备→PC）：`FIMG | u32 len | u16 seq | JPEG | u32 crc32`
- 结果（PC→设备）：`{"ev":"result","seq":7,"status":"authorized","staff_id":2152,"similarity":0.9308,"action":"open","msg":"已授权","threshold":0.55}`
- 控制：`{"cmd":"ping"}` / `{"cmd":"set_policy"}` / `{"cmd":"reboot"}`；设备上电发 `{"ev":"ready",...}`

实现见 `Protocol.cs`（`FrameParser` 与 Python 版同一状态机：缓冲以 `FIMG` 开头时只走二进制分支，
因为 JPEG 里含 `0x0A`，按行切分会吃帧）。

## 4. 双图源 + 人群口径（StaffType = 0 且在职）

**`t_staff.StaffType` 决定谁是人脸库成员**：`0` = 员工，`2` = 访客/外包（10,095 人，没有任何照片）。
并且 `t_staffphoto` / `t_staffface` 的**全部图源本来就只属于 StaffType=0**：

| StaffType | 人数 | 在职 | 离职 | 照片 | 现场采集 |
|---|---|---|---|---|---|
| **0 员工** | 5,167 | **688** | 4,479 | 2,066 | 332 |
| 2 访客/外包 | 10,095 | 10,047 | 48 | 0 | 0 |

所以建库条件是 **`StaffType = 0 AND IsResign = 0`**（在职员工）。之前把 1,788 名离职员工也入册，
正是那 4 例"同一人重复登记"误配的来源——**剔除后全量核对变成 278/278 = 100.00%**。

| 项 | `t_staffphoto`（证件照） | `t_staffface`（现场采集） |
|---|---|---|
| 在职员工可用 | 278 | 332（285 人） |
| 一人多张 | 否 | 是（FaceIndex 1–4） |
| `FaceData`（厂商模板） | — | 全 NULL，只有 JPEG |
| 两源重叠 | — | 161 人 |

遇到同一人时**取各模板的最大相似度**，`face_embedding` 为此使用 `PRIMARY KEY (StaffID, FaceIndex)`
（`FaceIndex=0` 证件照，`1..4` 现场采集）。当前库：**609 条模板 / 402 人**，构建 13.5 s（22 ms/张）。

实测对比（同一批探针）：

| 建库来源 | 证件照探针 | 现场采集探针 |
|---|---|---|
| 只用证件照（在职） | **100%**（160/160） | 98.0% |
| 只用现场采集 | 98.1% | 97.6% |
| **两源合并 + 在职过滤**（当前实现） | **100%**（278/278） | 不劣于单一来源 |
| 合并后探针相似度 | **0.9345**（合并前 0.9308） | — |

> 只入在职员工还有一个副作用：离职员工再来刷脸会落到 **未登记（unknown）→ 报警**，而不是"拒绝"。
> 如果现场需要区分"已离职"文案，我可以把离职员工也入册但标记未授权——代价是重新引入重复 ID 歧义。

## 5. 已验证（本机实测）

```powershell
# 1) 全链路：帧编码 -> 7 字节分片喂解析器 -> 识别 -> 回包
.\FaceAccessTool.exe --loopback      # 输出写 loopback.log
#   parsed frames: 1 dumped=0 crc_errors=0
#   recognised staff=2152 sim=0.9308
#   device would receive: {"ev":"result",...,"staff_id":2152,...}
#   LOOPBACK: PASS

# 2) 数据库 + 人脸流水线自检
.\FaceAccessTool.exe --selftest --build 200      # 输出写 selftest.log

# 3) 全量 ID 核对（2066 条，约 15 秒）-> idcheck.csv
Start-Process .\FaceAccessTool.exe -ArgumentList '--idcheck' -Wait

# 4) 与 Python 实现逐条比对
python ..\..\..\server\afs_idcheck.py          # 生成 data\py_idcheck.csv
python ..\..\..\server\compare_idcheck.py      # 输出一致率
```

| 检查 | 结果 |
|---|---|
| MySQL 连接 + 读两张图源表 | 证件照 2,066 + 现场采集 332 张可读 |
| BLOB 完整性 | `SHA1(Photo)` 与表里 `PhotoSHA1` 完全一致 |
| **在职员工全量 ID 核对（278 条探针）** | **278/278 = 100.00%**，0 误配 |
| 门槛与陌生人 | 278 条全部 ≥ 0.55；陌生人最高 0.156–0.195 → unknown |
| **与 Python 逐条比对**（旧全量库） | 2064/2066 行 top-1 相同（99.90%），相似度平均差 0.0035 |
| C# 识别与 Python 对照（单条） | 探针 2152：C# **0.9345** / Python 0.9302，top-1 都是 2152 |
| 串口帧解析 | 7 字节分片、CRC 校验、粘包混流均通过（`--loopback`） |

## 5. 与 Python 版的关系

- Python 版（`tool/`）保留作对照实现与快速验证；两边的**协议、阈值、判定矩阵完全一致**。
- C# 版是交付形态：WinForms + .NET Framework 4.8，可直接打包成目录分发给现场机。

## 6. 换成真实 MySQL

只改 `App.config` 的连接串（`Server/Port/User ID/Password/Database`）。
表结构不变；`face_embedding` 是本工具自己建的表（`CREATE TABLE IF NOT EXISTS`），
需要该账号有建表/写入权限，或者由 DBA 预先建好：

```sql
CREATE TABLE IF NOT EXISTS face_embedding (
  StaffID BIGINT NOT NULL PRIMARY KEY,
  Dim INT NOT NULL,
  Vec LONGBLOB NOT NULL,
  UpdatedAt DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
```

换到真实库后建议先跑一次 `FaceAccessTool.exe --selftest --build 300`，
确认能连通、能读到照片、能算特征，再开界面。
