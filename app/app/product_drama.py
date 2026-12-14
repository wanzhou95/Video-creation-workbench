"""商品短剧工作室（2026-12-14 重构）：约 10 分钟故事性短剧 + 产品广告植入。

五步流程：①剧本来源（参考视频解析/灵感）→ ②商品植入改剧本 →
③按目标模型生成段提示词 → ④设定图 → ⑤逐段视频生成。

本模块是纯逻辑层：模型注册表、段提示词解析/校验、素材提取、段数规划、
参考视频解析（ffprobe/ffmpeg）、段生产 payload 与价格预览。
计费纪律与全站一致：预览不扣费，真实调用必须 confirm=true；
密钥只从 settings（.env）读，绝不落盘/进日志。
"""
from __future__ import annotations

import base64
import json
import math
import re
import shutil
import subprocess
import time
from pathlib import Path

# ---------------------------------------------------------------- 模型注册表
# 参数/计价来源：2026-12-14 官方文档核实（百炼 Wan3/HappyWan、火山方舟 Seedance）。
# Seedance 按 token 计费，price_per_second 为官方公式换算估算值（16:9、输入不含视频），
# 预览时必须标注「估算」。
VIDEO_MODELS: dict[str, dict] = {
    "wan3": {
        "label": "Wan3.0（万相）", "provider": "dashscope",
        "model_id": "wan3.0-video", "prime_model_id": "wan3.0-video-prime",
        "duration_min": 2, "duration_max": 30, "segment_seconds": 11.8,
        "ref_image_max": 10, "ref_word": "图", "native_audio": True,
        "resolutions": ["480P", "720P", "1080P"],
        "price_per_second": {"480P": 0.3, "720P": 0.6, "1080P": 1.2},
        "price_estimated": False, "return_last_frame": False,
    },
    "happywan": {
        "label": "HappyWan", "provider": "dashscope",
        "model_id": "happywan", "prime_model_id": "happywan-prime",
        "duration_min": 2, "duration_max": 45, "segment_seconds": 11.8,
        "ref_image_max": 50, "ref_word": "图", "native_audio": True,
        "resolutions": ["480P", "720P", "1080P"],
        "price_per_second": {"480P": 0.3, "720P": 0.6, "1080P": 1.2},
        "price_estimated": False, "return_last_frame": True,
    },
    "seedance": {
        "label": "Seedance 2.0（火山方舟）", "provider": "ark",
        "model_id": "doubao-seedance-2-0-260128", "prime_model_id": "",
        "duration_min": 4, "duration_max": 15, "segment_seconds": 11.8,
        "ref_image_max": 9, "ref_word": "图片", "native_audio": True,
        "resolutions": ["480P", "720P", "1080P"],
        "price_per_second": {"480P": 0.46, "720P": 0.99, "1080P": 2.48},
        "price_estimated": True, "return_last_frame": True,
    },
    "seedance-2.5": {
        "label": "Seedance 2.5（火山方舟）", "provider": "ark",
        "model_id": "doubao-seedance-2-5-260628", "prime_model_id": "",
        "duration_min": 4, "duration_max": 30, "segment_seconds": 11.8,
        "ref_image_max": 30, "ref_word": "图片", "native_audio": True,
        "resolutions": ["480P", "720P", "1080P"],
        "price_per_second": {"480P": 0.70, "720P": 1.51, "1080P": 3.75},
        "price_estimated": True, "return_last_frame": True,
    },
}

DEFAULT_TARGET_SECONDS = 600          # 默认目标时长 10 分钟
AD_WINDOW = (0.60, 0.70)              # 广告段落在全片 60%–70%
UNIVERSAL_NEGATIVE = (
    "No face distortion, no face swapping, no extra fingers, no twisted limbs, "
    "no clipping artifacts, no subtitles, no watermark, no brand logos, "
    "no text in frame, no low clarity, no noise, no childish cartoon look, "
    "no game-CG look, no exaggerated expressions, no slow motion, "
    "no character position changes, no costume changes, no scale drift"
)


def model_spec(model: str) -> dict:
    spec = VIDEO_MODELS.get((model or "").strip().lower())
    if not spec:
        raise ValueError(f"未知目标视频模型: {model}（可用: {', '.join(VIDEO_MODELS)}）")
    return spec


def plan_segments(target_seconds: float, model: str = "wan3",
                  segment_seconds: float | None = None) -> dict:
    """目标时长 → 段数规划：段长默认 11.8s（范本规格），末段可短但不低于模型下限。"""
    spec = model_spec(model)
    seg = float(segment_seconds or spec["segment_seconds"])
    seg = min(max(seg, spec["duration_min"]), spec["duration_max"])
    target = max(float(target_seconds or DEFAULT_TARGET_SECONDS), seg)
    count = max(1, math.ceil(target / seg))
    durations = [round(seg, 1)] * count
    durations[-1] = round(target - seg * (count - 1), 1)
    if durations[-1] < spec["duration_min"] and count > 1:
        merged = durations[-2] + durations[-1]
        if merged <= spec["duration_max"]:
            durations = durations[:-2] + [round(merged, 1)]
            count -= 1
        else:
            durations[-1] = float(spec["duration_min"])
    ad_start = math.floor(count * AD_WINDOW[0]) + 1
    ad_end = max(ad_start, math.ceil(count * AD_WINDOW[1]))
    return {"model": model, "target_seconds": target, "segment_seconds": seg,
            "count": count, "durations": durations,
            "ad_segment_range": [ad_start, ad_end],
            "total_seconds": round(sum(durations), 1)}


def segment_price(model: str, duration: float, resolution: str = "720P") -> dict:
    spec = model_spec(model)
    res = (resolution or "720P").upper()
    unit = spec["price_per_second"].get(res)
    if unit is None:
        raise ValueError(f"{spec['label']} 不支持分辨率 {resolution}（可用: {spec['resolutions']}）")
    return {"model": model, "resolution": res, "duration": duration,
            "unit_price_per_second": unit, "cost": round(unit * float(duration), 2),
            "estimated": spec["price_estimated"]}


# ------------------------------------------------------------ 段提示词格式
_SEG_HEAD = re.compile(r"^##\s*段\s*(\d+)\s*[｜|]\s*(?:场\s*(\d+)\s*[｜|]\s*)?(.+?)\s*$", re.M)
_UPLOAD_LINE = re.compile(r"\*\*上传素材\*\*\s*[:：]\s*(.+)$", re.M)
_UPLOAD_ITEM = re.compile(r"(?:图|图片)\s*(\d+)\s*=\s*`([^`]+)`\s*[（(]([^）)]*)[）)]")
_SHOT_LINE = re.compile(r"分镜\s*(\d+)\s*[（(]\s*([\d.]+)\s*[-–~]\s*([\d.]+)\s*s\s*[）)]\s*[:：]\s*(.*)")
_CODE_BLOCK = re.compile(r"```[^\n]*\n(.*?)```", re.S)


def parse_segment_prompts(text: str) -> dict:
    """解析《视频提示词.md》：通用负向词 + 逐段（上传素材/代码块/分镜时间戳）。"""
    text = text or ""
    negative = ""
    m = re.search(r"通用负向词.*?\n\s*```[^\n]*\n(.*?)```", text, re.S)
    if m:
        negative = " ".join(m.group(1).split())
    heads = list(_SEG_HEAD.finditer(text))
    segments = []
    for i, h in enumerate(heads):
        body = text[h.end(): heads[i + 1].start() if i + 1 < len(heads) else len(text)]
        uploads = []
        um = _UPLOAD_LINE.search(body)
        if um:
            for n, fn, name in _UPLOAD_ITEM.findall(um.group(1)):
                uploads.append({"n": int(n), "file": fn.strip(), "name": name.strip()})
        cm = _CODE_BLOCK.search(body)
        prompt = cm.group(1).strip() if cm else ""
        shots = [{"n": int(n), "start": float(a), "end": float(b), "text": t.strip()}
                 for n, a, b, t in _SHOT_LINE.findall(prompt)]
        duration = round(max((s["end"] for s in shots), default=0.0), 1)
        title = h.group(3).strip()
        scene = title.split("·")[0].strip() if "·" in title else title
        segments.append({
            "index": int(h.group(1)), "scene_no": int(h.group(2)) if h.group(2) else None,
            "title": title, "scene": scene, "uploads": uploads,
            "prompt": prompt, "shots": shots, "duration": duration,
        })
    segments.sort(key=lambda s: s["index"])
    return {"negative": negative, "segments": segments,
            "total_seconds": round(sum(s["duration"] for s in segments), 1)}


def validate_segments(parsed: dict, model: str = "wan3") -> list[str]:
    """段提示词硬校验：编号连续、上传素材编号连续且不超模型参考图上限、
    分镜时间戳首尾相接、段时长在模型范围内、引用词与模型一致。"""
    spec = model_spec(model)
    errors: list[str] = []
    segs = parsed.get("segments") or []
    if not segs:
        return ["未解析到任何段（需「## 段 N｜场 M｜场景 · 标题」标题）"]
    for pos, s in enumerate(segs, 1):
        tag = f"段{s['index']}"
        if s["index"] != pos:
            errors.append(f"{tag}: 段号不连续（期望段{pos}）")
        if not s["uploads"]:
            errors.append(f"{tag}: 缺上传素材清单")
        ns = [u["n"] for u in s["uploads"]]
        if ns != list(range(1, len(ns) + 1)):
            errors.append(f"{tag}: 上传素材图号不连续 {ns}")
        if len(s["uploads"]) > spec["ref_image_max"]:
            errors.append(f"{tag}: 参考图 {len(s['uploads'])} 张超 {spec['label']} 上限 "
                          f"{spec['ref_image_max']} 张")
        files = [u["file"] for u in s["uploads"]]
        if len(set(files)) != len(files):
            errors.append(f"{tag}: 上传素材文件名重复")
        if not s["prompt"]:
            errors.append(f"{tag}: 缺提示词代码块")
            continue
        if not s["shots"]:
            errors.append(f"{tag}: 代码块内无「分镜N（起-止s）」时间戳")
            continue
        prev_end = 0.0
        for sh in s["shots"]:
            if abs(sh["start"] - prev_end) > 0.15:
                errors.append(f"{tag}分镜{sh['n']}: 起始 {sh['start']}s 与上一镜结束 "
                              f"{prev_end}s 不相接")
            if sh["end"] <= sh["start"]:
                errors.append(f"{tag}分镜{sh['n']}: 结束秒必须大于起始秒")
            prev_end = sh["end"]
        if not (spec["duration_min"] <= s["duration"] <= spec["duration_max"]):
            errors.append(f"{tag}: 段时长 {s['duration']}s 不在 {spec['label']} "
                          f"{spec['duration_min']}–{spec['duration_max']}s 范围")
        word = spec["ref_word"]
        for u in s["uploads"]:
            if f"{word}{u['n']}" not in s["prompt"] and f"{word} {u['n']}" not in s["prompt"]:
                errors.append(f"{tag}: 提示词未引用{word}{u['n']}（{u['name']}）")
    return errors


# ---------------------------------------------------------------- 素材提取
def asset_kind(filename: str, name: str = "") -> str:
    """按文件名约定判素材类别：s<数字>_ 场景首帧、<数字>_ 人物、
    _ref_product / 产品|包装 产品图、*_使用 产品使用图、其余道具。"""
    fn = Path(filename).name
    stem = Path(fn).stem
    if "使用" in stem or "使用" in name:
        return "product_use"
    if stem.startswith("_ref_product") or "包装" in name or "产品" in name:
        return "product"
    if re.match(r"s\d+_", stem):
        return "scene"
    if re.match(r"\d+_", stem):
        return "character"
    return "prop"


def extract_assets(parsed: dict) -> list[dict]:
    """从全部段的上传素材提取唯一设定图清单（文件名=素材ID），记录出现段。"""
    by_file: dict[str, dict] = {}
    for s in parsed.get("segments") or []:
        for u in s["uploads"]:
            a = by_file.setdefault(u["file"], {
                "file": u["file"], "name": u["name"],
                "kind": asset_kind(u["file"], u["name"]), "segments": []})
            if s["index"] not in a["segments"]:
                a["segments"].append(s["index"])
    order = {"character": 0, "scene": 1, "prop": 2, "product": 3, "product_use": 4}
    return sorted(by_file.values(), key=lambda a: (order.get(a["kind"], 9), a["file"]))


def segment_format_block(model: str, target_seconds: float = DEFAULT_TARGET_SECONDS) -> str:
    """③段提示词生成硬格式（两套共用注入；按目标模型渲染引用词/上限/段长）。"""
    spec = model_spec(model)
    plan = plan_segments(target_seconds, model)
    word = spec["ref_word"]
    return f"""# 【硬格式·段提示词】目标模型 {spec['label']}，逐段套用以下结构，写完自检
全片约 {plan['count']} 段 × {plan['segment_seconds']} 秒 ≈ {plan['total_seconds']} 秒；
广告/产品段落在第 {plan['ad_segment_range'][0]}–{plan['ad_segment_range'][1]} 段（全片 60%–70%），
前面至少 2 处铺垫（人物职业/困境/道具伏笔与产品相关），广告段是剧情解法，之后剧情收尾。

文件头先写通用负向词（每段生成都带入，模型无独立负向字段）：
## 通用负向词（每段都带）
```
{UNIVERSAL_NEGATIVE}
```

每段格式（段号从 1 连续）：
## 段 1｜场 1｜<场景名> · <本段标题>
**上传素材**：{word} 1 = `s1_<场景名>.jpg`（场景首帧）、{word} 2 = `01_<人物名>.jpg`（<人物名>）
（参考图每段最多 {spec['ref_image_max']} 张；{word}1 固定场景首帧，其后按出场顺序排人物/道具/产品；
产品段把产品图排入清单，文件名 `_ref_product.png`（<产品名>包装），包装以用户上传原图为准不重画）

```
<整体描述：写实电影感短剧，场景，时间光线，色调。{plan['segment_seconds']} 秒，六个分镜，节奏…>
人物形象参考{word}2（<人物名>），场景参考{word}1。
分镜1（0-2s）：<景别，机位，画面动作，人物说："台词">
分镜2（2-3.9s）：…
分镜3（3.9-5.9s）：…
分镜4（5.9-7.9s）：…
分镜5（7.9-9.8s）：…
分镜6（9.8-{plan['segment_seconds']}s）：…
音效：<环境声/音效；BGM 说明>
风格：<胶片/色调/景深/情绪>
```

硬规则：
1. 分镜时间戳首尾相接不重叠、覆盖整段；每镜 1.8–2.2 秒、只承载一个动作或一句台词；
   台词写法 人物说："…"，单句尽量 ≤20 字，说话人必须与画面人物一致。
2. 上传素材清单里每张图必须在代码块中被引用（{word}N），引用顺序与清单一致；
   同一素材全片文件名不变（人物 01_<名>.jpg、场景 s<场号>_<场景名>.jpg、道具 <名>.jpg）。
3. 首帧/尾帧接力与参考图互斥：本格式一律用参考图模式，不要写首尾帧要求；
   连贯性靠场景首帧图 + 人物设定图 + 提示词写清承接状态。
4. 产品信息（名称/卖点/价格）逐字来自用户输入，不编造功效与价格；
   画面内不生成字幕/水印/品牌字样（包装文字以原图为准）。
5. 写完自检：段号连续、每段上传素材图号连续、参考图不超 {spec['ref_image_max']} 张、
   分镜时间戳相接、总时长≈目标时长；不合格逐段修正后再回写。
"""


def product_brief(cfg: dict, stage: str) -> str:
    """商品短剧阶段简报：项目设置（时长/模型/产品/意见）注入两套生成。

    非新流程阶段返回空串，不影响民宿/漫剧/旧商品链。
    """
    if stage not in ("script-source", "product-implant", "segment-prompts"):
        return ""
    cfg = cfg or {}
    target = float(cfg.get("target_seconds") or DEFAULT_TARGET_SECONDS)
    model = str(cfg.get("target_model") or "wan3")
    if model not in VIDEO_MODELS:
        model = "wan3"
    prod = cfg.get("product") if isinstance(cfg.get("product"), dict) else {}
    lines = ["# 商品短剧设置（项目配置，硬约束）",
             f"- 目标时长：{target:.0f} 秒（约 {target / 60:.1f} 分钟）",
             f"- 目标视频模型：{VIDEO_MODELS[model]['label']}（{model}）"]
    ref = cfg.get("reference") if isinstance(cfg.get("reference"), dict) else {}
    if stage == "script-source":
        if ref.get("file"):
            dur = f"，原片时长 {float(ref['duration']):.0f} 秒" if ref.get("duration") else ""
            lines.append(f"- 剧本来源：参考视频 {ref['file']}{dur}；"
                         "解析材料在 输入/参考视频/解析.md 与关键帧目录")
        if str(cfg.get("inspiration") or "").strip():
            lines.append(f"- 灵感/想法：{str(cfg['inspiration']).strip()}")
    if prod.get("name") or prod.get("selling_points") or prod.get("price"):
        lines.append("- 产品信息（逐字使用，不编造）："
                     f"名称「{prod.get('name') or ''}」；"
                     f"卖点「{prod.get('selling_points') or ''}」；"
                     f"价格「{prod.get('price') or ''}」；"
                     "包装以 输入/商品图/ 上传原图为准，不 AI 重画")
    if stage == "product-implant" and str(cfg.get("instruction") or "").strip():
        lines.append("- 剧本修改意见（最高优先级硬约束，改名全局一致）："
                     f"{str(cfg['instruction']).strip()}")
    if stage == "segment-prompts":
        lines.append("")
        lines.append(segment_format_block(model, target))
    return "\n".join(lines)


# ------------------------------------------------------------ 参考视频解析
def _ffmpeg_bin(name: str) -> str:
    """ffmpeg/ffprobe 定位：PATH 优先，其次项目 tools/ 下的 essentials build。"""
    found = shutil.which(name)
    if found:
        return found
    from .config import REPO_DIR, settings
    candidates = []
    if str(settings.ffmpeg_dir):
        candidates.append(Path(settings.ffmpeg_dir) / f"{name}.exe")
        candidates.append(Path(settings.ffmpeg_dir) / name)
    tools = REPO_DIR / "tools" / "ffmpeg"
    if tools.exists():
        candidates += sorted(tools.glob(f"*/bin/{name}.exe"))
        candidates += sorted(tools.glob(f"*/bin/{name}"))
    for c in candidates:
        if c.is_file():
            return str(c)
    return name


def _run(cmd: list[str], timeout: int = 600) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout)


def probe_video(path: Path, runner=None) -> dict:
    """ffprobe 读时长/画幅/帧率；失败抛 ValueError（不猜时长）。"""
    run = runner or _run
    r = run([_ffmpeg_bin("ffprobe"), "-v", "error", "-show_entries",
             "format=duration:stream=codec_type,width,height,r_frame_rate",
             "-of", "json", str(path)])
    if r.returncode != 0:
        raise ValueError(f"ffprobe 解析失败: {(r.stderr or '')[-300:]}")
    data = json.loads(r.stdout or "{}")
    duration = float((data.get("format") or {}).get("duration") or 0)
    video = next((s for s in data.get("streams") or []
                  if s.get("codec_type") == "video"), {})
    if duration <= 0:
        raise ValueError("参考视频时长读取失败（文件损坏或格式不支持）")
    return {"duration": round(duration, 1),
            "width": video.get("width"), "height": video.get("height"),
            "has_audio": any(s.get("codec_type") == "audio"
                             for s in data.get("streams") or [])}


def _transcribe(audio: Path) -> tuple[str, str]:
    """音频转写：装了 faster-whisper 才跑；没装如实标注，不装包不编造。"""
    try:
        from faster_whisper import WhisperModel
    except Exception:
        return "", "未安装 faster-whisper，未自动转写；可粘贴字幕文本到 输入/参考视频/字幕.txt，剧本还原会一并读取"
    model = WhisperModel("small", device="cpu", compute_type="int8")
    segments, _info = model.transcribe(str(audio), language="zh")
    lines = [f"[{s.start:07.1f}s] {s.text.strip()}" for s in segments if s.text.strip()]
    return "\n".join(lines), "faster-whisper small 本地转写"


def analyze_reference_video(project_root: Path, video_rel: str, *,
                            max_frames: int = 160, runner=None) -> dict:
    """参考视频 → 输入/参考视频/解析.md + 解析.json + 关键帧/ + 音频.wav。

    镜头切分用 ffmpeg scene 检测抽关键帧；帧太少时按时长均匀补抽。
    转写可选（见 _transcribe）。产物供①剧本来源阶段还原完整剧本。
    """
    run = runner or _run
    video = (project_root / video_rel).resolve()
    if not video.is_file():
        raise ValueError(f"参考视频不存在: {video_rel}")
    info = probe_video(video, runner=runner)
    out_dir = project_root / "输入" / "参考视频"
    frames_dir = out_dir / "关键帧"
    frames_dir.mkdir(parents=True, exist_ok=True)
    for old in frames_dir.glob("*.jpg"):
        old.unlink()
    ffmpeg = _ffmpeg_bin("ffmpeg")
    # scene 检测抽帧（阈值 0.4），文件名带时间戳便于还原场次顺序
    r = run([ffmpeg, "-y", "-i", str(video), "-vf",
             "select='gt(scene,0.4)',scale=640:-2", "-vsync", "vfr",
             "-frames:v", str(max_frames), str(frames_dir / "f_%04d.jpg")])
    frames = sorted(frames_dir.glob("*.jpg"))
    if len(frames) < 8:
        # 镜头变化少：按总时长均匀抽约每 10 秒一帧兜底
        for old in frames:
            old.unlink()
        step = max(2.0, info["duration"] / max_frames)
        run([ffmpeg, "-y", "-i", str(video), "-vf", f"fps=1/{step:.1f},scale=640:-2",
             "-frames:v", str(max_frames), str(frames_dir / "f_%04d.jpg")])
        frames = sorted(frames_dir.glob("*.jpg"))
    audio_rel = ""
    transcript, transcript_note = "", "无音轨，未转写"
    if info["has_audio"]:
        audio = out_dir / "音频.wav"
        r = run([ffmpeg, "-y", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000",
                 str(audio)])
        if r.returncode == 0 and audio.is_file():
            audio_rel = audio.relative_to(project_root).as_posix()
            transcript, transcript_note = _transcribe(audio)
    frame_rels = [f.relative_to(project_root).as_posix() for f in frames]
    result = {"file": video_rel, "duration": info["duration"],
              "width": info["width"], "height": info["height"],
              "frames": frame_rels, "audio": audio_rel,
              "transcript": transcript, "transcript_note": transcript_note,
              "analyzed_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    (out_dir / "解析.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    md = [f"# 参考视频解析：{Path(video_rel).name}", "",
          f"- 原片时长：{info['duration']:.1f} 秒（约 {info['duration'] / 60:.1f} 分钟）",
          f"- 画幅：{info['width']}×{info['height']}",
          f"- 关键帧：{len(frame_rels)} 张（输入/参考视频/关键帧/，按时间顺序）",
          f"- 音频：{audio_rel or '无'}",
          f"- 转写：{transcript_note}", "",
          "## 关键帧清单", ""]
    md += [f"- {rel}" for rel in frame_rels]
    md += ["", "## 台词转写", "", transcript or "（无自动转写；还原剧本时结合关键帧，"
           "或先把字幕文本粘贴到 输入/参考视频/字幕.txt）", ""]
    (out_dir / "解析.md").write_text("\n".join(md), encoding="utf-8")
    return result
