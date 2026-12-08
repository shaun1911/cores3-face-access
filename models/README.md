# 模型文件（未随仓库分发）

管理端需要以下 ONNX 模型，放到本目录：

| 文件 | 用途 | 来源 |
|---|---|---|
| `yunet.onnx` | 人脸检测（OpenCV Zoo `face_detection_yunet_2023mar.onnx`，约 227 KB） | https://github.com/opencv/opencv_zoo |
| `w600k_mbf.onnx` | 人脸特征（ArcFace R100/MBF，512 维，约 13 MB） | InsightFace model zoo |

放置后 `App.config` 的 `ModelDir` 指向本目录（默认 `F:\M5Stack\face-access\models`）。

> 注意：模型权重各有自己的许可条款（InsightFace 模型通常仅限非商业研究）。
> 商用前请自行确认授权，仓库不代为分发。
