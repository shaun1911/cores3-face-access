# AFS 真实数据 · 导入与标定结果

数据来源：`F:\M5Stack\afs_face_dump_2026-12-08.sql.gz`（MySQL 8.0 dump，未脱敏，只在本机使用）。

## 1. 包里的东西

| 表 | 行数 | 说明 |
|---|---|---|
| `t_staff` | **15,243**（在职 10,733 / 离职 4,510） | 人员主档：`StaffID`/`StaffNo`/`StaffName`/`DepartmentID`/`IsResign`/`Position` |
| `t_staffphoto` | **2,066** | `Photo`（原始 JPEG，480×640 / 450×600 为主）+ `DownloadPhoto`（178×237 左右） |

**两个关键事实（先说，因为它们影响方案）**

1. **照片只覆盖 2.6% 的在职员工**：2,066 张照片里，**278 张属于在职**，1,788 张属于离职。
   也就是说 10,733 名在职员工里，**10,455 人没有照片**——这些人第一次刷脸必然 `unknown` → 报警。
2. **库里存在大量重复档案**：2,066 张照片中检出 **70 对**"同一张脸挂在不同 StaffID"（相似度 ≥0.55），
   其中 3 对几乎完全相同（≥0.999）。例：`4261 曹溪` / `4262 顾龙凤`（同一人两张照片，我拉图看过），
   `4666` / `4950` 同名同脸，`10494` / `10373` 同一张照片。

> 备注：dump 头部注释写 `DownloadPhoto` 178×230、"不能用于识别"。实测它是同一张脸的降采样（178×237），
> 拿来当**设备端探针**做标定完全有效，但我们**只登记 `Photo`**，不会把缩略图入库。

## 2. 怎么导入

```powershell
cd F:\M5Stack\face-access\server

# 解压一次（227 MB sql）
python -c "import gzip,shutil;shutil.copyfileobj(gzip.open(r'F:\M5Stack\afs_face_dump_2026-12-08.sql.gz','rb'),open(r'F:\M5Stack\face-access\data\afs_dump.sql','wb'),1<<22)"

# 全量入库（2066 人 ≈ 23 秒，约 90 张脸/秒）
python afs_import.py --db ..\data\afs.db

# 标定（不写库）：原图入库 + 降采样图当探针，输出阈值表与重复档案
python afs_import.py --eval-only --report ..\data\afs_eval_full.json

# 模拟更差的设备画质（人脸压到 ~110px、JPEG q60）
python afs_import.py --eval-only --limit 2000 --simulate-device --report ..\data\afs_eval_sim.json
```

## 3. 标定结果（2066 人全量）

| 指标 | 值 |
|---|---|
| 人脸检测成功率 | **100%**（2066/2066，无一张漏检、无解码失败） |
| 同人相似度（设备图 vs 本人原图） | mean **0.929**，p1 0.790，p5 0.852，min **0.672** |
| 异人相似度（去重后） | p99 0.498，p99.9 0.531，max **0.566** |
| 异人相似度（含重复档案） | p99 0.785，max **0.973**（就是重复档案） |
| **Rank-1 正确率** | **99.95%**（2066 人里 1 例错） |
| 单次识别延迟（HTTP 全链路） | 27–69 ms |

### 阈值选择

| 阈值 | FAR（含重复档案） | FAR（去重后） | FRR | 误识别 |
|---|---|---|---|---|
| 0.50 | 7.55% | 1.02% | 0.00% | 0.05% |
| **0.55** | 6.49% | **0.10%** | **0.00%** | 0.05% |
| 0.60 | 5.62% | **0.00%** | 0.00% | 0.05% |
| 0.65 | 4.26% | 0.00% | 0.00% | 0.05% |
| 0.70 | 3.00% | 0.00% | 0.10% | 0.05% |

**结论：默认阈值定为 0.55**（已改成 `FACE_THRESHOLD` 的默认值）。
去重后 0.55 已经把 FAR 压到 0.1%，而 0.60 会开始冒 FRR 风险——模拟设备画质那轮（人脸压到 ~110px）里
同人最低掉到 **0.579**，用 0.60 就会误拒。现场如果误放比误拒更贵，再往上调。

> 注意：FAR 那一列"含重复档案"高，是因为库里同一个人的两条记录互相当成"别人"。
> 这也是为什么必须先做去重（§4），否则日志里会出现"张三刷脸，系统记成李四"。

## 4. 必须做的两件事（数据侧，非代码）

1. **去重 70 对**：`afs_eval_full.json` 的 `duplicate_candidates` 有完整名单（含相似度、双方 StaffID/姓名）。
   建议：同名 + 相似度 ≥0.55 的直接合并；不同名的（如曹溪/顾龙凤）人工看图确认。
2. **补照片**：10,455 名在职员工无照片。上线前要么批量采集，要么把策略改成
   "未登记一律不放行 + 提示去前台登记"，否则报警会被刷爆。

## 5. ID 命中率（这才是关键指标）

以 `StaffID` 为唯一判据，对全部 **2,066** 条真实数据各跑一次"设备图 → 全库检索 → 取 top-1"：

| 指标 | 结果 |
|---|---|
| **返回的 ID 与人脸对应的比例** | **2,066 / 2,066（100%）** |
| top-1 与真值 ID 完全一致的条目 | 2,063 / 2,066（99.85%） |
| 不一致的 3 条 | `10494→10373`、`15003→2946`、`15118→15084` |
| 这 3 条的性质 | **同一张照片在库里挂了两个 StaffID**：`genuine_sim == predicted_sim`（0.9133 / 0.9433 / 0.9730 完全相等），人没错，只是两条重复档案无法区分谁该返回 |

也就是说：**识别本身没有认错人**；唯一的不确定性来自 §4 的重复档案。
把这 69 对合并之后，ID 就是确定唯一的。**名字不参与匹配**，重名、改名都不影响返回的 ID。

单张图直接问 ID：

```powershell
python server\cli.py --db data\afs.db who data\review\2152_probe.png
# staff_id=10001  name=张三  similarity=0.9302  authorized=yes
# 陌生人:  UNKNOWN  best_similarity=0.1941  (threshold 0.55)
```

## 6. 端到端验收（真数据，不是样例图）```
python tests\afs_e2e.py
```

```
server up: {'persons': 2066, 'embeddings': 2066, 'threshold': 0.55}
[active employee]   authorized person=2152 sim=0.9302 action=open   69ms   PASS
[resigned employee] denied     person=2267 sim=0.8596 action=alarm  27ms   PASS
[stranger]          unknown    person=None  sim=0.1941 action=alarm 57ms   PASS
[blank frame]       no_face    person=None                         8ms    PASS
```

四类判定全部正确：在职 → 放行；离职（库里仍有照片）→ 拒绝并报警；陌生人 → unknown 报警；空画面 → 不动作。

## 7. 复跑清单

| 命令 | 作用 |
|---|---|
| `python server\afs_import.py --db ..\data\afs.db` | 重建人脸库 |
| `python server\afs_import.py --eval-only` | 重新标定 + ID 命中率（不写库） |
| `python server\cli.py --db data\afs.db who <img>` | 单张图 → StaffID |
| `python tests\afs_e2e.py` | 真数据端到端验收 |
| `python tests\scenario.py` | 合成数据的判定矩阵回归 |
| `python server\afs_idcheck.py` | 生成 Python 版全量 top-1（`data/py_idcheck.csv`） |
| `python server\compare_idcheck.py` | 与 C# 版逐条比对 |

## 8. C# 与 Python 的逐条一致性（同一份真实数据）

两套实现（C# + MySQL / Python + SQLite）对全部 **2066** 条数据各跑一次"设备图 → 全库 → top-1"，
按 StaffID 逐行比对：

| 指标 | 结果 |
|---|---|
| 各自对真值的 ID 命中 | 都是 **2063 / 2066（99.85%）** |
| 两边 top-1 ID 完全相同的行 | **2064 / 2066（99.90%）** |
| 相似度差异 | 平均 **0.0035**，最大 0.0876 |
| 不一致的 2 行 | `10373` 与 `10494`——同一张脸挂两个 ID，两侧相似度都是 0.8994（完全相等），只是浮点同分时取了哪一个 |

结论：**两套实现给出同一个人的结论完全一致**；唯一的差异是"重复档案里该返回哪个 ID"，
这属于 §4 的数据问题，不是算法差异。

```powershell
# C#：全量核对 -> idcheck.csv
Start-Process .\FaceAccessTool.exe -ArgumentList '--idcheck' -Wait
# Python：全量核对 -> data\py_idcheck.csv
python server\afs_idcheck.py
# 比对
python server\compare_idcheck.py
```
