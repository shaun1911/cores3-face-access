# CoreS3 固件（设备端）

设备只做四件事：**拍照 → 推 FIMG 帧 → 等 result → 屏显/蜂鸣**。识别全在 PC。

## 0. 这块板子的关键事实（实测）

| 项 | 值 |
|---|---|
| 端口 | COM5（USB-Serial/JTAG，VID:PID `303A:1001`） |
| 芯片 | ESP32-S3 rev v0.2，双核 240MHz |
| MAC | `7c:4f:ad:af:ae:8c`（与 StackChan `…:92:3c`、Chain Captain `c4:9e:…` 都不是同一块） |
| Flash | 16MB |
| PSRAM | **8MB，但必须用 QUAD 模式** |
| 出厂固件 | 原厂 factory 分区（刷机已覆盖） |

> **踩过的坑**：`sdkconfig.defaults` 里照 CoreS3 官方写成 `CONFIG_SPIRAM_MODE_OCT=y`（8 线 PSRAM），
> 结果板子无限重启：
> `E octal_psram: PSRAM chip is not connected, or wrong PSRAM line mode` / `Failed to init external RAM!`
> 改成 `CONFIG_SPIRAM_MODE_QUAD=y` 后正常：`esp_psram: Found 8MB PSRAM device / Speed: 80MHz`。

## 1. 工程

```
firmware/core3_face_idf/        ESP-IDF 6.1.1 + m5stack_core_s3 BSP 4.1.0 + esp_video 2.0.1
  main/main.c                   当前 v0.1：屏幕 + USB-CDC 协议（ready/ping/reboot）
  sdkconfig                     ★ SPIRAM_MODE_QUAD（不要再改回 OCT）
  managed_components/            已随工程固化，离线可编
```

## 2. 编译与刷写

```powershell
# 编译（工程路径必须显式给，cores3.ps1 默认指向 bsp_hello）
F:\M5Stack\tools\cores3.ps1 -Build -Project 'F:\M5Stack\face-access\firmware\core3_face_idf'

# 刷写
$py = "C:\Users\sean8\.espressif\python_env\idf6.1_py3.13_env\Scripts\python.exe"
cd F:\M5Stack\face-access\firmware\core3_face_idf\build
& $py -m esptool --chip esp32s3 -p COM5 -b 460800 --before default-reset --after hard-reset `
  write-flash --flash-mode dio --flash-size 16MB --flash-freq 80m `
  0x0 bootloader\bootloader.bin 0x8000 partition_table\partition-table.bin 0x10000 core3_face_idf.bin
```

镜像 616 KB，factory 分区 0x177000（60% 空闲）。

## 3. 验证（两条路都跑过）

```powershell
# PC 端 Python 探针
cd F:\M5Stack\face-access
python tools\probe_device.py --port COM5
#   <- {"ev":"ready","fw":"0.1","serial":"CORE3-AFAE8C","mac":"7c:4f:ad:af:ae:8c"}
#   sending ping ...
#   <- {"ev":"pong"}
#   RESULT: PASS

# C# 管理端
cd csharp\FaceAccessTool\bin\Release\net48
Start-Process .\FaceAccessTool.exe -ArgumentList '--device','COM5' -Wait
#   ready=True pong=True
#   DEVICE: PASS
```

## 4. 当前能力（v0.2，真机跑通）

| 能力 | 状态 |
|---|---|
| 屏幕显示（LVGL，BSP 驱动） | ✅ |
| USB-CDC 921600，发送 `ready`（含 fw/serial/mac） | ✅ |
| `{"cmd":"ping"}` → `{"ev":"pong"}` / `reboot` | ✅ |
| GC0308 采集 320×240 RGB565（esp_video `/dev/video2`） | ✅ 实测 `grab 61–100 ms` |
| JPEG 编码（esp_new_jpeg，quality 80，约 8–10 KB/帧） | ✅ |
| `FIMG` 帧推给 PC，等 `result` 回包 | ✅ 实测往返 **7–312 ms** |
| PC 识别 → 回 `staff_id` → 屏幕显示 PASS/DENIED/unknown | ✅（等一张人脸入镜） |

实测时序（PC 端 Python 识别器，2066 人库）：

```
grab 100 ms  ->  frame 8170 B  ->  PC 识别 6 ms  ->  设备收到 status='no_face' 用时 7 ms
```

## 5. 这一轮踩的坑（都已在代码里修掉）

| 现象 | 根因 | 修法 |
|---|---|---|
| 无限重启 `octal_psram: chip not connected` | 这块板是 **QUAD** PSRAM | `CONFIG_SPIRAM_MODE_QUAD=y` |
| `Guru Meditation (LoadProhibited)` 紧接显示初始化后 | 读串口任务在 `usb_serial_jtag_driver_install()` **之前**启动 | 先装驱动，再建任务 |
| PC 一帧都收不到（CRC 1 错、随后静默） | 8 KB TX 环形缓冲 < 8.2 KB 单帧，`write_bytes` 短写截断 | `write_all()` 分块写 + TX 缓冲 16384 |
| 帧解析失败 | 我在帧头与负载之间打了 `ESP_LOG`，日志文本插进了二进制流 | 帧内绝不打日志 |
| 设备每帧等满 4 秒超时 | 只在等结果期间读串口，抓图/编码期间到的回包丢失 | 独立 `usb_reader_task` + 二值信号量 |
| 回包匹配不上 | PC 端 `json.dumps` 默认在冒号后加空格 | PC 用紧凑分隔符；设备端改为宽松匹配 |

## 6. 下一步

1. **对着人脸测**：现在相机对着强光源，识别结果 `no_face` 属正常；把板子转过来对着人即可看到 `PASS / ID xxxx`。
2. 曝光/白平衡：GC0308 默认增益在强光下容易过曝，可在 `camera_open()` 里用 `VIDIOC_S_CTRL` 调 `V4L2_CID_EXPOSURE`。
3. 用 C# 管理端替代 Python 监听器（`--device` 已能握手，识别回路接上 `SerialWorker` 即可）。

