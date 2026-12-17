"""本地台词转写：SenseVoice-Small + sherpa-onnx（离线、CPU、零 API 费）。

商品短剧①参考视频解析用：音频.wav → VAD 切段 → SenseVoice 转写，
输出带时间戳台词段。模型文件在 app/models/（不进 git，见
docs/本地转写SenseVoice安装说明.md）；未安装时如实返回状态，
页面提供一键安装（下载官方 sherpa-onnx 发布包）。
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tarfile
import threading
import time
import urllib.request
import wave
from pathlib import Path

from .config import APP_DIR

# 官方发布（k2-fsa/sherpa-onnx asr-models）：int8 版带标点（use_itn=1）
MODEL_TAR_URL = ("https://github.com/k2-fsa/sherpa-onnx/releases/download/"
                 "asr-models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-"
                 "2024-07-17.tar.bz2")
MODEL_TAR_DIR = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17"
VAD_URL = ("https://github.com/k2-fsa/sherpa-onnx/releases/download/"
           "asr-models/silero_vad.onnx")
MODEL_NAME = "SenseVoice-Small int8（sherpa-onnx）"


def models_dir() -> Path:
    env = os.environ.get("SENSEVOICE_MODEL_DIR", "").strip()
    if env:
        p = Path(env)
        return p if p.is_absolute() else APP_DIR / p
    return APP_DIR / "models" / "sense-voice"


def vad_path() -> Path:
    env = os.environ.get("SILERO_VAD_PATH", "").strip()
    if env:
        p = Path(env)
        return p if p.is_absolute() else APP_DIR / p
    return APP_DIR / "models" / "silero_vad.onnx"


def _package_version() -> str:
    try:
        import sherpa_onnx
        return str(getattr(sherpa_onnx, "__version__", "") or "已安装")
    except Exception:
        return ""


_install_state: dict = {"installing": False, "progress": "", "error": ""}
_install_lock = threading.Lock()


def status() -> dict:
    """转写就绪状态（页面①参考视频区与确认框降级明示同源）。"""
    d = models_dir()
    model_ok = (d / "model.int8.onnx").is_file() and (d / "tokens.txt").is_file()
    vad_ok = vad_path().is_file()
    version = _package_version()
    return {"ready": bool(version and model_ok and vad_ok),
            "package": bool(version), "package_version": version,
            "model": model_ok, "vad": vad_ok,
            "model_dir": str(d), "model_name": MODEL_NAME,
            "installing": _install_state["installing"],
            "install_progress": _install_state["progress"],
            "install_error": _install_state["error"]}


def _download(url: str, dest: Path, label: str) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "aivideo"})
    with urllib.request.urlopen(req, timeout=120) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = r.read(1024 * 1024)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            mb = done / 1048576
            _install_state["progress"] = (
                f"下载{label} {mb:.0f}MB"
                + (f" / {total / 1048576:.0f}MB" if total else ""))
    tmp.replace(dest)


def install_models() -> dict:
    """一键安装：pip sherpa-onnx（如缺）+ 下载官方模型到 app/models/。

    同步执行（约 230MB，页面走后台线程+状态轮询）；失败抛 RuntimeError
    带原因，可重试，不装来历不明包。
    """
    with _install_lock:
        if _install_state["installing"]:
            return status()
        _install_state.update(installing=True, progress="准备安装…", error="")
    try:
        if not _package_version():
            _install_state["progress"] = "pip 安装 sherpa-onnx…"
            r = subprocess.run(
                [sys.executable, "-m", "pip", "install", "sherpa-onnx"],
                capture_output=True, text=True, timeout=900)
            if r.returncode != 0:
                raise RuntimeError("pip 安装 sherpa-onnx 失败："
                                   + (r.stderr or r.stdout)[-400:])
        d = models_dir()
        if not ((d / "model.int8.onnx").is_file()
                and (d / "tokens.txt").is_file()):
            tar_path = APP_DIR / "models" / f"{MODEL_TAR_DIR}.tar.bz2"
            _download(MODEL_TAR_URL, tar_path, "SenseVoice 模型")
            _install_state["progress"] = "解压 SenseVoice 模型…"
            d.mkdir(parents=True, exist_ok=True)
            with tarfile.open(tar_path, "r:bz2") as tf:
                for m in tf.getmembers():
                    name = Path(m.name).name
                    if name in ("model.int8.onnx", "tokens.txt") and m.isfile():
                        src = tf.extractfile(m)
                        if src is not None:
                            (d / name).write_bytes(src.read())
            tar_path.unlink(missing_ok=True)
            if not (d / "model.int8.onnx").is_file():
                raise RuntimeError("模型包解压后缺 model.int8.onnx，"
                                   "请重试或按安装说明手动放置")
        if not vad_path().is_file():
            _download(VAD_URL, vad_path(), "Silero VAD 模型")
        _install_state["progress"] = "安装完成"
        return status()
    except Exception as e:
        _install_state["error"] = str(e)
        _install_state["progress"] = ""
        raise RuntimeError(str(e)) from e
    finally:
        _install_state["installing"] = False


def install_models_async() -> dict:
    """后台安装（页面一键安装按钮）：立即返回状态，轮询 status 看进度。"""
    if _install_state["installing"]:
        return status()

    def _run():
        try:
            install_models()
        except Exception:
            pass            # 错误已记入 _install_state，页面明示

    threading.Thread(target=_run, daemon=True,
                     name="sensevoice-install").start()
    return status()


_TAG_RE = re.compile(r"<\|([^|>]+)\|>")
_LANGS = {"zh": "普通话", "yue": "粤语", "en": "英语", "ja": "日语",
          "ko": "韩语", "nospeech": ""}
_EMOTIONS = {"HAPPY": "开心", "SAD": "悲伤", "ANGRY": "愤怒",
             "NEUTRAL": "", "FEARFUL": "害怕", "DISGUSTED": "厌恶",
             "SURPRISED": "惊讶"}
_EVENTS = {"Speech": "", "BGM": "背景音乐", "Applause": "掌声",
           "Laughter": "笑声", "Cry": "哭声", "Sneeze": "喷嚏",
           "Breath": "呼吸声", "Cough": "咳嗽"}


def parse_sensevoice_text(raw: str) -> dict:
    """SenseVoice 原始输出 → {text, lang, emotion, event}。

    输出形如 <|zh|><|ANGRY|><|Speech|><|withitn|>台词…；标签能透出
    多少算多少，透不出的字段为空，不编造。
    """
    tags = _TAG_RE.findall(raw or "")
    text = _TAG_RE.sub("", raw or "").strip()
    lang = emotion = event = ""
    for t in tags:
        if t in _LANGS:
            lang = _LANGS[t]
        elif t in _EMOTIONS:
            emotion = _EMOTIONS[t]
        elif t in _EVENTS:
            event = _EVENTS[t]
    return {"text": text, "lang": lang, "emotion": emotion, "event": event}


def _read_wav(path: Path) -> tuple[list[float], int]:
    with wave.open(str(path), "rb") as w:
        rate, channels, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
        frames = w.readframes(w.getnframes())
    if width != 2:
        raise ValueError(f"音频位深 {width * 8}bit 不支持（需 16bit wav）")
    import array
    samples = array.array("h")
    samples.frombytes(frames)
    if channels > 1:
        samples = samples[::channels]
    return [s / 32768.0 for s in samples], rate


def transcribe_audio(audio: Path) -> tuple[list[dict], str]:
    """音频.wav → 台词段 [{start,end,text,emotion,event,lang}] + 说明。

    未就绪/失败抛 RuntimeError 带原因（调用方明示降级，不编造台词）。
    时间戳为 VAD 语音段起止（可靠口径），无说话人分离。
    """
    st = status()
    if not st["ready"]:
        missing = []
        if not st["package"]:
            missing.append("sherpa-onnx 包")
        if not st["model"]:
            missing.append("SenseVoice 模型")
        if not st["vad"]:
            missing.append("Silero VAD 模型")
        raise RuntimeError("本地转写未安装（缺" + "、".join(missing)
                           + "），点①参考视频区「一键安装本地转写模型」")
    import sherpa_onnx
    started = time.time()
    samples, rate = _read_wav(Path(audio))
    d = models_dir()
    recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
        model=str(d / "model.int8.onnx"), tokens=str(d / "tokens.txt"),
        num_threads=4, use_itn=True, language="auto")
    vad_cfg = sherpa_onnx.VadModelConfig()
    vad_cfg.silero_vad.model = str(vad_path())
    vad_cfg.silero_vad.threshold = 0.5
    vad_cfg.silero_vad.min_silence_duration = 0.5
    vad_cfg.silero_vad.min_speech_duration = 0.25
    vad_cfg.silero_vad.max_speech_duration = 30
    vad_cfg.sample_rate = rate
    vad = sherpa_onnx.VoiceActivityDetector(vad_cfg, buffer_size_in_seconds=120)
    window = vad_cfg.silero_vad.window_size
    segments: list[dict] = []

    def _decode(seg_samples, start_sample: int):
        stream = recognizer.create_stream()
        stream.accept_waveform(rate, seg_samples)
        recognizer.decode_stream(stream)
        parsed = parse_sensevoice_text(stream.result.text or "")
        if not parsed["text"]:
            return
        segments.append({
            "start": round(start_sample / rate, 1),
            "end": round((start_sample + len(seg_samples)) / rate, 1),
            **parsed})

    for i in range(0, len(samples), window):
        vad.accept_waveform(samples[i:i + window])
        while not vad.empty():
            seg = vad.front
            _decode(list(seg.samples), seg.start)
            vad.pop()
    vad.flush()
    while not vad.empty():
        seg = vad.front
        _decode(list(seg.samples), seg.start)
        vad.pop()
    segments.sort(key=lambda s: s["start"])
    langs = sorted({s["lang"] for s in segments if s["lang"]})
    note = (f"SenseVoice 本地转写 {len(segments)} 句"
            + (f"（{'/'.join(langs)}）" if langs else "")
            + f"，耗时 {time.time() - started:.0f} 秒")
    return segments, note


def _fmt_ts(sec: float) -> str:
    sec = max(0, int(round(sec)))
    return f"{sec // 60:02d}:{sec % 60:02d}"


def format_transcript(segments: list[dict]) -> str:
    """台词段 → 带时间戳文本（转写台词.txt / 发送给 DeepSeek 同源）。"""
    lines = []
    for s in segments:
        tags = "，".join(x for x in (s.get("emotion"), s.get("event")) if x)
        lines.append(f"[{_fmt_ts(s['start'])}-{_fmt_ts(s['end'])}]"
                     + (f"（{tags}）" if tags else "")
                     + f" {s['text']}")
    return "\n".join(lines)
