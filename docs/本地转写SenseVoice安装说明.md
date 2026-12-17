# aivideo 本地转写（SenseVoice）安装说明

用途：商品短剧①参考视频自动转写台词。本地离线运行，不花 API 钱，音频不出服务器。
适用：本机 Windows 开发、后续迁移云服务器（Linux）时照此安装。本说明在项目仓库 `docs/`，README 已链接，模型文件不进 git。

## 需要安装的内容（一次装好，长期使用）

| 内容 | 大小 | 说明 |
|---|---|---|
| sherpa-onnx（Python 包） | 约 30–50MB | 推理引擎，pip 安装，Windows/Linux 都有现成 wheel，不用编译 |
| SenseVoice-Small int8 模型 | 约 230MB | 台词转写模型（普通话/粤语/英语/日语/韩语，带标点） |
| Silero VAD 模型 | 约 2MB | 按停顿切语音段 |
| ffmpeg | 已有 | 抽音频/抽关键帧，项目现有依赖，云服务器需确认已装 |

不需要 GPU，CPU 即可。内存占用约 500MB 量级。14 分钟视频 CPU 转写约 30–60 秒。

## 1. 安装 sherpa-onnx

在项目虚拟环境里执行：

```bash
pip install sherpa-onnx   # 本机实装 2.0.4（2026-12-17）
```

云服务器同样命令（Python 3.10+）。若云服务器是无外网环境，需提前下载 wheel 包离线安装。

## 2. 下载模型文件

模型放项目 `app/models/` 目录（已加入 .gitignore，不进仓库；迁移服务器时需单独拷贝或重新下载）：

```
app/models/
  sense-voice/
    model.int8.onnx      # 约 230MB
    tokens.txt
  silero_vad.onnx        # 约 2MB
```

下载来源（页面一键安装自动完成，失败可重试；本机已按此装好并真跑转写验证）：
- SenseVoice-Small sherpa-onnx 版：k2-fsa/sherpa-onnx 官方模型发布（sherpa-onnx-sense-voice-zh-en-ja-ko-yue 系列）或 HuggingFace 对应仓库
- Silero VAD：sherpa-onnx 官方模型发布

注意：要用 **sherpa-onnx 专用打包版**模型（带 metadata 和 tokens.txt），FunASR 官方 ONNX 导出版 sherpa-onnx 加载不了。

## 3. 配置（可选环境变量）

默认路径即 `app/models/`，一般不用配置。需要改位置时在 `app/.env` 设置：

```
SENSEVOICE_MODEL_DIR=app/models/sense-voice
SILERO_VAD_PATH=app/models/silero_vad.onnx
```

## 4. 验证安装

```bash
python -c "import sherpa_onnx; print(sherpa_onnx.__version__)"
```

页面验证：打开商品短剧①，参考视频区应显示「本地转写已就绪」；上传参考视频后解析状态显示转写句数。未安装时页面显示「本地转写模型未安装」+ 一键安装按钮，不会静默失败。

## 5. 迁移云服务器清单

1. 代码：git 拉取（模型文件不在仓库里）。
2. Python 依赖：`pip install -r requirements.txt`（含 sherpa-onnx>=1.12）。
3. 模型文件：重新下载或从本机拷贝 `app/models/` 整个目录（约 232MB）。
4. ffmpeg：确认服务器已装（`ffmpeg -version`）。
5. `.env`：按本机配置重建（API key 等不在仓库，单独安全转移）。
6. 验证：跑第 4 节命令 + 页面上传一条短参考视频看转写是否出句。

云服务器建议：2 核 CPU / 4GB 内存起步可跑转写；并发转写多时按 CPU 核数排队，页面显示进度。
