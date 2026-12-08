# 迁移到另一台电脑

目标：在新机器上把管理端 + 固件 + 数据/模型恢复到可继续开发的状态。

> 交接给其他人/其他 DSH 时，先读 [HANDOFF.md](HANDOFF.md)。
>
> 仓库里**没有**数据库、模型、MES SDK（见 README）。所以迁移包分两层：
> **代码层**（GitHub 上的源码）+ **本机资产层**（数据/模型/SDK，只在本机之间拷贝，**禁止上传**）。

---

## 一、新机器需要装的东西

| 组件 | 版本 | 用途 | 备注 |
|---|---|---|---|
| Windows | 10/11 x64 | — | 串口驱动随系统 |
| .NET SDK | **8.0.x** | 编译 WinForms / .NET Framework 4.8 工程 | 工程 `TargetFramework=net48`，SDK 8 可编译 |
| Python | **3.13** | 标定/诊断脚本（tools、server） | 需要 `numpy opencv-python pymysql pyserial pillow` |
| ESP-IDF | **6.1.1** | 编译 CoreS3 固件 | 装完跑 `idf.py --version` 校验 |
| MariaDB / MySQL | 11.4（本机用的便携版） | 存放 AFS 数据的验证库（端口 3307） | 也可用新机器已有 MySQL，改 `App.config` 连接串 |
| Git | 任意 | 拉仓库 | |
| Visual Studio | 2022（可选） | 打开 `FaceAccessTool.sln` | 只装 .NET 桌面开发即可 |

Python 依赖：

```powershell
pip install numpy opencv-python pymysql pyserial pillow
```

---

## 二、拷贝清单

### 1) 代码（从 GitHub 拉，或从迁移包里的 `source/`）

```powershell
git clone https://github.com/shaun1911/cores3-face-access.git face-access
```

### 2) 本机资产（**不在仓库里，必须单独拷贝**）

| 源路径（本机） | 目标路径（新机） | 说明 |
|---|---|---|
| `face-access\models\*.onnx` | `<新根>\models\` | yunet + w600k_mbf，约 15.6 MB |
| `face-access\data\afs_dump2.sql` | `<新根>\data\` | AFS 第二版数据（含人脸照片），导入后才有数据 |
| `MES_HAI_5.0.4.104\net462\*` | 任意路径 | MES SDK，约 6 MB；构建时用 `-p:MesSdkDir=...` 指向 |
| `C:\ProgramData\MESApps\CIM\MES_HAI.xml` | 同路径 | MES 服务器配置，由 MES 团队下发（有则拷，没有就先用 Mock） |
| 可选：`tools\mariadb`（928 MB） | 任意路径 | 不想装 MySQL 时直接用便携版 |

### 3) 固件工具链

ESP-IDF 装完后把 `cores3.ps1` 路径改一下（脚本里写死了 `F:\M5Stack\tools\esp-idf-6.1.1`）。

---

## 三、新机器上的恢复步骤

```powershell
# 1. 代码
git clone https://github.com/shaun1911/cores3-face-access.git F:\M5Stack\face-access
cd F:\M5Stack\face-access

# 2. 模型（把 *.onnx 放进 models\）
# 3. 数据库（用便携 MariaDB 举例；不先启动它管理端无法识别，但设备仍会保持唤醒）
Start-Process '<mariadb>\bin\mysqld.exe' -ArgumentList '--defaults-file=<mariadb>\data\my.ini','--port=3307' -WindowStyle Hidden
F:\tools\mariadb\bin\mysql.exe --no-defaults -h 127.0.0.1 -P 3307 -u root -e "CREATE DATABASE IF NOT EXISTS afs2 DEFAULT CHARSET utf8mb4"
F:\tools\mariadb\bin\mysql.exe --no-defaults -h 127.0.0.1 -P 3307 -u root afs2 < data\afs_dump2.sql

# 4. 改配置（关键：路径都是写死的 F:\M5Stack\...）
notepad csharp\FaceAccessTool\App.config
#   ModelDir                  -> 新机器 models 目录
#   FramesDir                 -> 新机器帧目录
#   ConnectionStrings/afs     -> 新机器 MySQL 地址/端口/库名
#   MesMode=Mock              -> 先保持 Mock，联网后再改 Live

# 5. 编译管理端
dotnet build csharp\FaceAccessTool.sln -c Release
#    输出在 csharp\FaceAccessTool\bin\x64\Release\net48\（sln 是 x64 平台）
#    用 csharp\run.ps1 启动，避免跑到 bin\Release 下的旧 exe
#   若 MES SDK 不在默认路径：
dotnet build csharp\FaceAccessTool.sln -c Release -p:MesSdkDir="D:\mes\net462"

# 6. 固件
cd firmware\core3_face_idf
idf.py set-target esp32s3
idf.py -p COM5 build flash monitor
```

---

## 四、验证迁移是否成功（4 步）

| 步骤 | 期望 |
|---|---|
| 1. 启动管理端 | 日志出现 `数据库连接成功，图源 N 张`、`MES 站位信息: ...`、`本站许可(...)：N 条` |
| 2. 设备连接 | 顶栏「设备/策略」显示 `已连接 COM5`，设备屏幕变「请看这里」 |
| 3. 站到镜头前 | 界面出现姓名 + `具备技能/不具备技能`；设备全屏绿 OK 或红 NG |
| 4. 换 MES 正式环境 | `MesMode=Live` 后启动，日志应显示 `MES 站位信息: <真实描述>`；失败会明确打印 `登录失败(...): NotLogged` |

---

## 五、迁移后常踩的坑

| 现象 | 原因 | 处理 |
|---|---|---|
| 启动报 `数据库连接失败` | 端口/库名不同（本机是 3307） | 改 `App.config` 连接串 |
| `格式错误：无法加载 MES_HAI` | SDK 没拷贝或路径不对 | `-p:MesSdkDir=` 指向 net462 目录 |
| 识别全部失败 | 模型没放或路径错 | 检查 `ModelDir` 下两个 onnx |
| 串口打不开 | 端口号变了（COM3/COM4/COM5） | 顶栏刷新串口后重连，或在 `App.config` 改 `Port` |
| 固件编译报 PSRAM 错误 | 新机器 sdkconfig 丢了 | `CONFIG_SPIRAM_MODE_QUAD=y`（这块板是 QUAD，写成 OCT 会 boot loop） |
| 刷写后反复重启 | flash 写入偶发损坏 | 重新执行一次 `write-flash` |
