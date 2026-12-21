"""商品短剧剧本与人物表层（架构拆分第4a步自 product_drama.py 搬出，只搬不改）。

①参考视频解析/商品简报、剧本格式规则/植入规划/结构校验、人物表
解析/缺口/视图/保存/造型提示词部件、人物表补生成。顶层 import
pd_duration/pd_segments 无循环；VIDEO_MODELS/segment_format_block/
asset_home/extract_assets/load_segments 五名回引保留函数内延迟
import 防循环，待后续步归位。_APPEAR_WORDS/_clauses/_clean_desc
随本步搬入，pd_assets（4b/4c）改从本模块 import，单向依赖。
product_drama.py 保留转发层 re-export 全部名字，调用方零改动。
"""
from __future__ import annotations

import base64
import json
import re
import shutil
import subprocess
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .pd_duration import (
    AD_WINDOW, COMPRESSION_CONFIRM_RATIO, DEFAULT_TARGET_SECONDS,
    SCRIPT_DURATION_TOLERANCE, _CLOCK_RANGE, _SCENE_HEAD_FULL,
    _fmt_clock, _line_speech_seconds, allocate_scene_budgets,
    effective_target_seconds, original_script_seconds,
    script_header_claimed_seconds, script_scene_blocks,
)
from .pd_segments import (
    extract_script_dialogues, normalize_dialogue, plan_segment_dialogues,
    segment_plan_brief,
)


def product_brief(cfg: dict, stage: str,
                  script_text: str | None = None,
                  orig_text: str | None = None) -> str:
    """商品短剧阶段简报：项目设置（时长/模型/产品/意见）注入两套生成。

    非新流程阶段返回空串，不影响民宿/漫剧/旧商品链。②必须传
    orig_text（①原剧本）：时长来源对照与每场预算按①实测分配，
    不能拿②旧稿自报时长当原时长（山珍海味975s被页眉660掩盖）。
    """
    from .pd_video import VIDEO_MODELS  # 延迟import防循环（拆分7a直引）
    from .product_drama import segment_format_block  # 自有定义待7b归位
    if stage not in ("script-source", "product-implant", "segment-prompts"):
        return ""
    cfg = cfg or {}
    target = float(cfg.get("target_seconds") or DEFAULT_TARGET_SECONDS)
    model = "seedance-2.5"  # 商品短剧固定，旧 target 回退

    prod = cfg.get("product") if isinstance(cfg.get("product"), dict) else {}
    _dur = effective_target_seconds(
        cfg, orig_text if stage == "product-implant" and orig_text
        else script_text)
    target = _dur["seconds"]
    lines = ["# 商品短剧设置（项目配置，硬约束）",
             f"- 目标时长：{target:.0f} 秒（约 {target / 60:.1f} 分钟；"
             f"{_dur['label']}）"
             + (f"；⚠{_dur['warning']}" if _dur["warning"] else ""),
             "- 图片只列文件名引用，禁止 read_file 读图片/视频/音频等"
             "二进制文件（会爆上下文烧费用）",
             f"- 目标视频模型：{VIDEO_MODELS[model]['label']}（{model}）"]
    ref = cfg.get("reference") if isinstance(cfg.get("reference"), dict) else {}
    if stage == "script-source":
        if ref.get("file"):
            dur = f"，原片时长 {float(ref['duration']):.0f} 秒" if ref.get("duration") else ""
            lines.append(f"- 剧本来源：参考视频 {ref['file']}{dur}；"
                         "解析材料在 输入/参考视频/解析.md；付费套生成时"
                         "另附全部关键帧图片（带时间戳）+ 本地转写台词全文，"
                         "尽量还原原剧本：台词原句保留、场次顺序不调、"
                         "不新增情节，不确定处标注待确认")
        if str(cfg.get("inspiration") or "").strip():
            lines.append(f"- 灵感/想法：{str(cfg['inspiration']).strip()}")
    if prod.get("name") or prod.get("selling_points") or prod.get("price"):
        lines.append("- 产品信息（逐字使用，不编造）："
                     f"名称「{prod.get('name') or ''}」；"
                     f"卖点「{prod.get('selling_points') or ''}」；"
                     f"价格「{prod.get('price') or ''}」；"
                     "包装以 输入/商品图/ 上传原图为准，不 AI 重画")
    if stage in ("script-source", "product-implant"):
        # ③可识别格式硬要求两套同注入：②产物必须能被③直接拆段
        lines.append("- " + SCRIPT_FORMAT_RULE)
        # 人物表硬要求两套同注入：④人物图靠它取年龄/造型/气质
        lines.append("- " + CHARACTER_TABLE_RULE
                     + ("②植入不得删除/删减人物表，涉及人物同步更新。"
                        if stage == "product-implant" else ""))
    if stage == "product-implant":
        # 时长预算硬约束：目标不是页眉宣称，是正文实测预算。旧指令
        # 只有「目标时长660秒」一行+修改意见原话，无原时长对照、
        # 无每场预算、无压缩改写要求，模型遂保留888s正文只在页眉
        # 自报660（2026-12-19 山珍海味）。现逐场分配写死。
        plan = implant_duration_plan(cfg, orig_text or "",
                                     script_text or "")
        orig_s = plan["original_seconds"]
        ratio = plan["compression_ratio"]
        lines.append(
            f"- 【时长预算·硬约束】①原剧本时长约{orig_s:.0f}秒，"
            f"②目标时长{target:.0f}秒（{_dur['label']}）"
            + (f"，需压缩改写约{ratio:.0%}：在②这一步就把剧本改写"
               "到目标时长，不是保留原时长正文再靠页眉/比例宣称达标"
               if ratio > 0 else "：正文实测须对齐目标时长")
            + "。保留剧情骨架/人物关系/关键台词质量，合并场次、"
              "精简重复台词、砍支线与空镜；改写台词仍自然完整，"
              "禁止加速语速凑时长（语速按情绪：平静5.6/喜悦6.2/"
              "急促6.0/口播6.0/悲伤4.6/迟疑4.8字每秒），禁止"
              "「成片按同比例压缩交付」式说法。③台词对账以改写后"
              "的②为准，不要求逐字覆盖①原台词；①关键剧情点"
              "（见下清单）逐条保留或合并，植入说明逐条标注去向。")
        budget = plan["budget"]
        if budget["scenes"]:
            rows = "；".join(
                f"场{s['scene']}「{s['title']}」原{s['original_seconds']:g}s"
                f"→预算{s['budget_seconds']:g}s"
                f"（{s['budget_start']:g}–{s['budget_end']:g}s）"
                for s in budget["scenes"])
            lines.append(
                f"- 每场时长预算（合计{budget['total_budget']:g}s="
                f"目标{target:.0f}s，场标题时间码与段落秒数按预算写，"
                f"单场超预算10%即打回只改该场）：{rows}。"
                f"广告植入场为场{budget['ad_scene']}，须落在全片"
                f"60%–70%（{budget['ad_window_seconds'][0]:g}–"
                f"{budget['ad_window_seconds'][1]:g}s）位置，前面至少"
                "2处铺垫【铺垫】，广告段标【广告植入】。")
        if plan["key_plot_points"]:
            pts = "；".join(
                f"原场{pt['scene']}「{pt['title']}」"
                for pt in plan["key_plot_points"])
            lines.append(f"- ①关键剧情点清单（逐条覆盖，合并场次在"
                         f"植入说明标注「原场N合并到场M」）：{pts}")
        _scene_plan = implant_scene_plan(cfg, orig_text or "", target)
        _plan_brief = implant_plan_brief(_scene_plan)
        if _plan_brief:
            lines.append(_plan_brief)
        lines.append(
            "- 页眉目标时长行不要自报合计：系统按正文实测（场标题"
            "跨度/段落秒数/台词字数÷情绪语速+动作反应）校验，"
            "估算与目标偏差>10%或页眉与实测不一致不标完成、打回"
            "只改超支场（write_file mode=replace_scene 逐场替换，"
            "达标场保留）；达标后页眉由系统实测生成。")
    if stage == "product-implant" and str(cfg.get("instruction") or "").strip():
        lines.append("- 剧本修改意见（最高优先级硬约束，改名全局一致）："
                     f"{str(cfg['instruction']).strip()}")
    if stage == "segment-prompts":
        lines.append("")
        lines.append(segment_format_block(model, target))
        _seg_plan = plan_segment_dialogues(script_text or "", target)
        _seg_brief = segment_plan_brief(_seg_plan)
        if _seg_brief:
            lines.append(_seg_brief)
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


def _transcribe(audio: Path) -> tuple[str, str, list[dict]]:
    """音频转写：SenseVoice 本地（见 transcribe.py）；未装如实标注，不编造。"""
    from . import transcribe as _tr
    try:
        segments, note = _tr.transcribe_audio(audio)
    except Exception as e:
        return "", f"未自动转写：{e}", []
    return _tr.format_transcript(segments), note, segments


def _write_reference_outputs(project_root: Path, result: dict) -> None:
    """解析产物落盘：解析.json/md + 转写台词.txt + 时间轴.md（同源）。"""
    out_dir = project_root / "输入" / "参考视频"
    out_dir.mkdir(parents=True, exist_ok=True)
    transcript = str(result.get("transcript") or "")
    if transcript:
        (out_dir / "转写台词.txt").write_text(transcript, encoding="utf-8")
    (out_dir / "解析.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    frame_rels = result.get("frames") or []
    stamps = result.get("frame_timestamps") or []
    md = [f"# 参考视频解析：{Path(str(result.get('file') or '')).name}", "",
          f"- 原片时长：{float(result.get('duration') or 0):.1f} 秒"
          f"（约 {float(result.get('duration') or 0) / 60:.1f} 分钟）",
          f"- 画幅：{result.get('width')}×{result.get('height')}",
          f"- 关键帧：{len(frame_rels)} 张（输入/参考视频/关键帧/，按时间顺序）",
          f"- 音频：{result.get('audio') or '无'}",
          f"- 转写：{result.get('transcript_note') or ''}", "",
          "## 关键帧清单", ""]
    for i, rel in enumerate(frame_rels):
        ts = stamps[i] if i < len(stamps) else None
        md.append(f"- {rel}" + (f"（{_fmt_clock(ts)}）" if ts is not None else ""))
    md += ["", "## 台词转写", "", transcript or
           "（无自动转写；还原剧本时结合关键帧，或先在①点「本地转写台词」/"
           "把字幕文本粘贴到 输入/参考视频/字幕.txt）", ""]
    (out_dir / "解析.md").write_text("\n".join(md), encoding="utf-8")
    # 时间轴：关键帧与台词段按时间交错，供人核对/模型参考
    events: list[tuple[float, str]] = []
    for i, rel in enumerate(frame_rels):
        ts = stamps[i] if i < len(stamps) else 0
        events.append((float(ts or 0),
                       f"[{_fmt_clock(float(ts or 0))}] 画面帧 {Path(rel).name}"))
    for seg in result.get("transcript_segments") or []:
        tags = "，".join(x for x in (seg.get("emotion"), seg.get("event")) if x)
        events.append((float(seg.get("start") or 0),
                       f"[{_fmt_clock(float(seg.get('start') or 0))}] 台词"
                       + (f"（{tags}）" if tags else "")
                       + f"：{seg.get('text') or ''}"))
    events.sort(key=lambda e: e[0])
    (out_dir / "时间轴.md").write_text(
        "# 参考视频时间轴（关键帧 + 台词）\n\n" + "\n".join(e[1] for e in events)
        + "\n", encoding="utf-8")


def transcribe_reference(project_root: Path) -> dict:
    """对已解析参考视频的音频.wav 补跑本地转写并更新落盘（不重抽帧）。"""
    out_dir = Path(project_root) / "输入" / "参考视频"
    meta_file = out_dir / "解析.json"
    if not meta_file.is_file():
        raise ValueError("还没有参考视频解析，先上传参考视频")
    result = json.loads(meta_file.read_text(encoding="utf-8"))
    audio = out_dir / "音频.wav"
    if not audio.is_file():
        raise ValueError("参考视频无音频文件（无音轨或解析不完整），无法转写")
    transcript, note, segments = _transcribe(audio)
    if not transcript:
        raise ValueError(note or "转写失败")
    result.update(transcript=transcript, transcript_note=note,
                  transcript_segments=segments, transcript_edited=False)
    _write_reference_outputs(Path(project_root), result)
    return result


def reference_transcript_text(project_root: Path, meta: dict) -> tuple[str, str]:
    """台词文本来源（优先级）：用户修订转写台词.txt > 解析转写 > 字幕.txt。

    返回 (文本, 来源说明)；无台词返回 ("", "")。
    """
    out_dir = Path(project_root) / "输入" / "参考视频"
    edited = out_dir / "转写台词.txt"
    if meta.get("transcript_edited") and edited.is_file():
        text = edited.read_text(encoding="utf-8", errors="replace").strip()
        if text:
            return text, "用户修订转写台词"
    if str(meta.get("transcript") or "").strip():
        return str(meta["transcript"]).strip(), "SenseVoice 本地转写"
    if edited.is_file():
        text = edited.read_text(encoding="utf-8", errors="replace").strip()
        if text:
            return text, "转写台词文件"
    sub = out_dir / "字幕.txt"
    if sub.is_file():
        text = sub.read_text(encoding="utf-8", errors="replace").strip()
        if text:
            return text, "用户粘贴字幕"
    return "", ""


def analyze_reference_video(project_root: Path, video_rel: str, *,
                            max_frames: int = 300, runner=None) -> dict:
    """参考视频 → 输入/参考视频/解析.md/json + 关键帧/ + 音频.wav + 台词。

    镜头切分用 ffmpeg scene 检测抽关键帧并用 showinfo 记真实时间戳；
    帧太少时按时长均匀补抽（时间戳等比）。音频 SenseVoice 本地转写
    （未装模型时如实标注，页面可一键安装后补转写）。产物供①还原剧本。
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
    # scene 检测抽帧（阈值 0.4）+ showinfo 解析每帧真实 pts 时间
    r = run([ffmpeg, "-y", "-i", str(video), "-vf",
             "select='gt(scene,0.4)',scale=640:-2,showinfo", "-vsync", "vfr",
             "-frames:v", str(max_frames), str(frames_dir / "f_%04d.jpg")])
    frames = sorted(frames_dir.glob("*.jpg"))
    stamps = [round(float(x), 1) for x in
              re.findall(r"pts_time:([0-9.]+)", r.stderr or "")]
    if len(frames) < 8:
        # 镜头变化少：按总时长均匀抽帧兜底，时间戳等比
        for old in frames:
            old.unlink()
        step = max(2.0, info["duration"] / max_frames)
        run([ffmpeg, "-y", "-i", str(video), "-vf",
             f"fps=1/{step:.1f},scale=640:-2",
             "-frames:v", str(max_frames), str(frames_dir / "f_%04d.jpg")])
        frames = sorted(frames_dir.glob("*.jpg"))
        stamps = [round(i * step, 1) for i in range(len(frames))]
    if len(stamps) != len(frames):
        # showinfo 解析数对不上时等比估算（发送时标注「约」）
        stamps = [round(info["duration"] * i / max(1, len(frames) - 1), 1)
                  if len(frames) > 1 else 0.0 for i in range(len(frames))]
        stamps_approx = True
    else:
        stamps_approx = False
    audio_rel = ""
    transcript, transcript_note, segments = "", "无音轨，未转写", []
    if info["has_audio"]:
        audio = out_dir / "音频.wav"
        r = run([ffmpeg, "-y", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000",
                 str(audio)])
        if r.returncode == 0 and audio.is_file():
            audio_rel = audio.relative_to(project_root).as_posix()
            transcript, transcript_note, segments = _transcribe(audio)
    frame_rels = [f.relative_to(project_root).as_posix() for f in frames]
    result = {"file": video_rel, "duration": info["duration"],
              "width": info["width"], "height": info["height"],
              "frames": frame_rels, "frame_timestamps": stamps,
              "frame_timestamps_approx": stamps_approx,
              "audio": audio_rel,
              "transcript": transcript, "transcript_note": transcript_note,
              "transcript_segments": segments, "transcript_edited": False,
              "analyzed_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    _write_reference_outputs(project_root, result)
    return result


# ①付费套真参考：全部关键帧图片 + 本地转写台词一起发 DeepSeek 看图还原。
# 用户定版（2026-12-17）：关键帧全发不采样，尽量还原原剧本。
# 原视频不上传：模型单视频≤50MB 且听不到台词；帧图+台词时间对齐更准。
FRAME_MAX = 300                        # 全发上限，超限明确提示不静默丢帧
FRAME_EST_TOKENS_EACH = 160            # detail=low 实测单图约 150 token，取整估算
FRAME_TOTAL_BYTES_MAX = 24 * 1024 * 1024   # base64 前总字节上限，远低于请求体 64MB


def reference_frame_plan(project_root: Path) -> dict:
    """①生成原剧本将发送计划（确认框与实际发送同源）：全帧+台词。

    无解析返回 exists=False；帧超 FRAME_MAX 时 over_limit=True，
    生成明确拦截请用户处理，不静默采样丢帧。
    """
    out_dir = Path(project_root) / "输入" / "参考视频"
    plan = {"exists": False, "duration": 0, "frames_total": 0, "count": 0,
            "frames": [], "over_limit": False,
            "has_subtitle": False, "has_transcript": False,
            "transcript_chars": 0, "transcript_lines": 0,
            "transcript_source": "",
            "est_image_tokens": 0, "est_text_tokens": 0,
            "est_cost_per_round": 0.0}
    meta_file = out_dir / "解析.json"
    if not meta_file.is_file():
        return plan
    try:
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
    except Exception:
        return plan
    frames = [rel for rel in (meta.get("frames") or [])
              if (Path(project_root) / rel).is_file()]
    if not frames:
        frames_dir = out_dir / "关键帧"
        if frames_dir.is_dir():
            frames = [p.relative_to(project_root).as_posix()
                      for p in sorted(frames_dir.glob("*.jpg"))]
    duration = float(meta.get("duration") or 0)
    stamps = meta.get("frame_timestamps") or []
    approx = bool(meta.get("frame_timestamps_approx")) or len(stamps) != len(frames)
    frame_items = []
    for i, rel in enumerate(frames):
        if i < len(stamps):
            ts = float(stamps[i])
        elif len(frames) > 1 and duration > 0:
            ts = duration * i / (len(frames) - 1)
        else:
            ts = 0.0
        frame_items.append({"path": rel, "timestamp": round(ts, 1),
                            "approx": approx})
    transcript, source = reference_transcript_text(project_root, meta)
    est_image = len(frames) * FRAME_EST_TOKENS_EACH
    est_text = int(len(transcript) * 0.8)
    plan.update(exists=True, duration=duration, frames_total=len(frames),
                count=len(frames), frames=frame_items,
                over_limit=len(frames) > FRAME_MAX,
                has_subtitle=bool(transcript),
                has_transcript=bool(transcript),
                transcript_chars=len(transcript),
                transcript_lines=transcript.count("\n") + 1 if transcript else 0,
                transcript_source=source,
                est_image_tokens=est_image, est_text_tokens=est_text,
                # 高峰输入价 ¥2/百万 token 估算（每轮重发，轮数另计）
                est_cost_per_round=round((est_image + est_text) * 2.0 / 1e6, 4))
    return plan


def _frame_data_url(path: Path) -> tuple[str, int]:
    """关键帧 → data URL。能用 PIL 时缩到宽≤512、JPEG q72 控体积。"""
    raw = path.read_bytes()
    try:
        import io as _io
        from PIL import Image
        img = Image.open(_io.BytesIO(raw)).convert("RGB")
        if img.width > 512:
            img = img.resize((512, max(1, round(img.height * 512 / img.width))))
        buf = _io.BytesIO()
        img.save(buf, format="JPEG", quality=72)
        raw = buf.getvalue()
    except Exception:
        pass    # 无 PIL/坏图：原样发送，下面的总量上限仍兜底
    return ("data:image/jpeg;base64," + base64.b64encode(raw).decode(),
            len(raw))


def reference_frame_content(project_root: Path, *,
                            target_seconds: float | None = None
                            ) -> tuple[list[dict], dict]:
    """拼①真参考消息 content：还原规则 + 台词全文 + [时间戳+图片] 全帧交错。

    无解析返回 ([], plan)。超限/读图失败明确抛 ValueError，不静默降级。
    """
    plan = reference_frame_plan(project_root)
    if not plan["exists"]:
        return [], plan
    if plan["over_limit"]:
        raise ValueError(
            f"参考视频关键帧 {plan['frames_total']} 张超过全发上限 "
            f"{FRAME_MAX} 张，未发送、已中止生成；请重新上传解析"
            "（新解析最多抽 300 帧）或联系管理员调上限，不会静默丢帧")
    meta = json.loads((Path(project_root) / "输入" / "参考视频" / "解析.json")
                      .read_text(encoding="utf-8"))
    transcript, source = reference_transcript_text(project_root, meta)
    duration = plan["duration"]
    if target_seconds and duration and target_seconds < duration * 0.9:
        length_rule = (f"目标时长 {target_seconds:.0f} 秒短于原片 "
                       f"{duration:.0f} 秒（用户主动选择压缩）：按剧情重要性"
                       "删减合并，保留关键台词与反转点，剧本开头注明压缩说明。")
    else:
        length_rule = (f"目标时长与原片一致（约 {duration:.0f} 秒）：按原片"
                       "场次顺序逐场还原，不合并场次、不调整剧情顺序、"
                       "不新增原片没有的情节、不压缩。")
    if transcript:
        dialogue = (f"台词以随附的{source}全文为准：逐句对应到场次和说话人，"
                    "原句保留，不得改写、不得编造转写里没有的台词；"
                    "情绪/事件标签用于标注台词情绪；说话人结合画面人物与"
                    "台词内容推断，不确定时标注「（说话人待确认）」。")
    else:
        dialogue = ("本次没有台词转写/字幕（本地转写未安装或失败）：台词只能"
                    "按画面情境推断，不得声称是原视频原台词，推断处标注"
                    "「（台词待确认）」。")
    parts: list[dict] = [{"type": "text", "text": (
        f"# 参考视频真参考材料（关键帧 {plan['count']} 张全发 + 台词文本）\n"
        f"原片时长约 {duration:.0f} 秒。目标是尽量还原原来的剧本：场景、"
        "人物长相与造型、动作、剧情顺序以关键帧画面为准，人物表造型以"
        f"画面实际穿着为准；{dialogue}{length_rule}"
        "画面/台词看不清听不清的细节不要编造，标注待确认。")}]
    if transcript:
        parts.append({"type": "text", "text":
                      f"# 台词全文（{source}，带时间戳）\n{transcript}"})
    total = 0
    for i, item in enumerate(plan["frames"], 1):
        ts = item["timestamp"]
        parts.append({"type": "text",
                      "text": f"[{_fmt_clock(ts)}{' 约' if item['approx'] else ''}"
                              f" · 第 {i}/{plan['count']} 帧]"})
        try:
            url, size = _frame_data_url(Path(project_root) / item["path"])
        except Exception as e:
            raise ValueError(f"关键帧读取失败（{item['path']}）：{e}，"
                             "未发送图片，已中止生成") from e
        total += size
        if total > FRAME_TOTAL_BYTES_MAX:
            raise ValueError(
                f"关键帧总体积超过 {FRAME_TOTAL_BYTES_MAX // 1024 // 1024}MB "
                "上限，未发送图片，已中止生成（可重新解析参考视频降低帧体积）")
        parts.append({"type": "image_url",
                      "image_url": {"url": url, "detail": "low"}})
    plan["total_bytes"] = total
    return parts, plan


# -------------------------------------------------- ③可识别剧本格式
# 用户 2026-12-18：①生成②时必须产出③可识别的格式。②曾写成 SC 镜头稿，
# ③段解析认不出、4s 又低于段下限，靠模型临场合并易丢结构。
# 故②格式写死 + 生成后结构校验打回。
SCRIPT_FORMAT_RULE = (
    "③可识别格式（硬要求，①②产物必须能被③直接拆段，不丢结构）："
    "文件头含剧名/目标时长/五列人物表/场景表/梗概；正文按幕/场组织——"
    "幕标题「### 第一幕 标题（0:00–2:50）」、场标题必须用"
    "「#### 第1场｜场名 0:00–1:10」或「### 场1｜场名｜0:00–1:10」"
    "（带起止时间码，全片时间码连续、总和对齐目标时长）；"
    "每场紧跟两行「**场景**｜内景/外景·地点·时间·氛围」与"
    "「**人物**｜出场人物（与人物表同名）」；场内按段落/镜头写动作与台词，"
    "每段标注时长（如【段落 12s】或镜头【SC001-1｜4s｜景别】均可），"
    "但必须注明③合并口径：相邻短镜头（<5s）合并成 5–28s 一段、"
    "同场同场景优先合并，合并后单段不超过 28s；"
    "对白统一「**人物名**：（语气/动作）台词」一行一句、台词逐字可取，"
    "旁白/画外音标注（旁白）/（画外音）；广告植入段标注「【广告植入】」、"
    "铺垫处标注「【铺垫】」。禁止只写散文梗概、禁止无场标题无时间码、"
    "禁止人物名与人物表不一致。"
)


def script_scene_numbers(text: str) -> list[int]:
    """正文场号（第N场/场N 标题行），顺序保留、去重。"""
    out: list[int] = []
    for m in re.finditer(r"(?m)^#{1,4}\s*(?:第\s*(\d+)\s*场|场\s*(\d+))\b",
                         text or ""):
        n = int(m.group(1) or m.group(2))
        if n not in out:
            out.append(n)
    return out


def script_body_stats(text: str) -> dict:
    """①②正文覆盖统计：场号/正文末时间码/【段落N｜Xs】段数与总秒。

    时间码只认场标题行——梗概/植入说明里规划的未来场次时间码
    （如写到14:20）不能掩盖正文只写到第5场5:56（山珍海味事故：
    全文扫时间码最大值，截断剧本被误判完整、标完成）。
    """
    text = text or ""
    heads = list(re.finditer(
        r"(?m)^#{1,4}\s*(?:第\s*(\d+)\s*场|场\s*(\d+))\b[^\n]*", text))
    ends = []
    for m in heads:
        tc = re.findall(r"[–—-]\s*(\d+)[:：](\d{2})", m.group(0))
        if tc:
            ends.append(int(tc[-1][0]) * 60 + int(tc[-1][1]))
    paras = re.findall(r"【段落\s*(\d+)\s*[｜|]\s*([\d.]+)\s*s", text)
    bare = re.findall(r"【段落\s*([\d.]+)\s*s", text)
    return {"scenes": script_scene_numbers(text),
            "body_end_seconds": max(ends) if ends else 0,
            "paragraph_count": len(paras) + len(bare),
            "paragraph_seconds": round(
                sum(float(x[1]) for x in paras)
                + sum(float(x) for x in bare), 1),
            "last_paragraph": int(paras[-1][0]) if paras else 0}


# -------------------------------------------------- ②时长预算（2026-12-19）
# 山珍海味事故：①原剧本11场标注975s、手动目标660s，②页眉模型自写
# 「目标660/全片0:00至11:00/合计660s」，正文场标题却到14:48、段落
# 合计888s，植入说明自认「成片按同比例压缩至11:00交付」。旧校验只查
# 覆盖不足（<80%目标），不查超支、不读页眉、不算台词估算，888s照样
# 标完成进③（③再膨胀到920s）。修复口径：②生成前按①各场权重分配
# 每场预算（合计=目标、广告场落60%–70%），指令明示改写压缩；产出
# 按正文实测（场标题跨度/段落秒数/台词字数÷情绪语速+动作反应）校验，
# 偏差>10%不标完成、只打回超支场 replace_scene；页眉由系统按实测
# 生成，模型自报与实测不一致明示打回。③台词对账基准是改写后的②，
# 不要求逐字覆盖①原台词；①完整性改查关键剧情点清单覆盖。


def key_plot_points(orig_text: str) -> list[dict]:
    """①关键剧情点清单（确定性提取，不新增付费调用）：逐场标题要点。

    ②改写压缩后以此清单查覆盖，替代逐句覆盖①原台词——台词可以
    改写精简，剧情骨架/关键转折不能丢。
    """
    points = []
    for b in script_scene_blocks(orig_text or ""):
        raw = re.sub(r"^(?:第\s*\d+\s*场|场\s*\d+)\s*[｜|:：]?\s*", "",
                     b["title"])
        raw = _CLOCK_RANGE.sub("", raw).strip(" ｜|")
        keywords = [k.strip() for k in re.split(r"[·・/、，,；;：:｜|]", raw)
                    if len(k.strip()) >= 2]
        points.append({"scene": b["scene"], "title": raw,
                       "keywords": keywords})
    return points


def key_plot_coverage(orig_text: str, script_text: str) -> dict:
    """关键剧情点覆盖：要点关键词出现在②正文，或植入说明清单逐条
    标注该场保留/合并去向，即算覆盖（合并场次不误报）。"""
    points = key_plot_points(orig_text)
    body = normalize_dialogue(script_text or "")
    missing = []
    for pt in points:
        hit = any(normalize_dialogue(k) in body for k in pt["keywords"])
        listed = bool(re.search(
            r"(?:原)?场\s*" + str(pt["scene"]) + r"\b[^；;\n]{0,20}"
            r"(?:保留|合并|→|->)", script_text or ""))
        if not hit and not listed:
            missing.append(pt)
    return {"total": len(points), "covered": len(points) - len(missing),
            "missing": missing, "points": points}


def script_duration_report(text: str, target_seconds: float = 0,
                           orig_text: str | None = None) -> dict:
    """②正文实测报告：逐场预算vs实际、总估算、页眉自报对照。

    complete 只认实测：估算与目标偏差≤10%且页眉自报与实测偏差
    ≤10%（无页眉自报不拦，系统生成页眉时补实测行）。
    """
    blocks = script_scene_blocks(text or "")
    target = float(target_seconds or 0)
    est_total = round(sum(b["estimated_seconds"] for b in blocks), 1)
    para_total = round(sum(b["paragraph_seconds"] for b in blocks), 1)
    span_total = round(sum(b["span_seconds"] for b in blocks), 1)
    # rows 建好后按系统标注口径重算合计（见下方 rows 循环后）
    claimed = script_header_claimed_seconds(text or "")
    budget = allocate_scene_budgets(orig_text or "", target) \
        if orig_text else {"scenes": [], "ad_scene": None,
                           "total_budget": 0.0,
                           "ad_window_seconds": [
                               round(target * AD_WINDOW[0], 1),
                               round(target * AD_WINDOW[1], 1)]}
    budget_by_scene = {s["scene"]: s for s in budget["scenes"]}
    # 段落秒数系统口径：台词字数在规划上限内时，段落/场跨度秒数
    # 由系统按逐场预算标注（模型自报段落合计710 vs 场跨度660
    # 不再判超支）；字数超上限的场保留实测、闸门打回只改该场。
    _caps = {}
    if orig_text:
        _caps = {x["scene"]: x["dialogue_char_cap"] for x in
                 implant_scene_plan({}, orig_text, target)["scenes"]}
    rows, over = [], []
    for b in blocks:
        bud = budget_by_scene.get(b["scene"], {})
        row = {**b, "budget_seconds": bud.get("budget_seconds"),
               "budget_start": bud.get("budget_start"),
               "budget_end": bud.get("budget_end")}
        _cap = _caps.get(b["scene"]) or 0
        if bud.get("budget_seconds") and _cap \
                and b["dialogue_chars"] <= _cap * 1.15:
            row["paragraph_seconds_model"] = b["paragraph_seconds"]
            row["paragraph_seconds"] = float(bud["budget_seconds"])
            row["span_seconds"] = float(bud["budget_seconds"])
            row["estimated_seconds"] = round(max(
                float(bud["budget_seconds"]),
                b["speak_seconds"] * 1.2), 1)
            row["system_normalized"] = True
        if bud.get("budget_seconds") and \
                b["estimated_seconds"] > bud["budget_seconds"] * 1.10:
            row["over_seconds"] = round(
                b["estimated_seconds"] - bud["budget_seconds"], 1)
            over.append(row)
        rows.append(row)
    if rows:
        est_total = round(sum(r["estimated_seconds"] for r in rows), 1)
        para_total = round(sum(r["paragraph_seconds"] for r in rows), 1)
        span_total = round(sum(r["span_seconds"] for r in rows), 1)
    deviation = round(est_total - target, 1) if target else 0.0
    within = bool(target and blocks and
                  abs(deviation) <= target * SCRIPT_DURATION_TOLERANCE)
    header_mismatch = bool(claimed and est_total and
                           abs(claimed - est_total)
                           > max(est_total, claimed)
                           * SCRIPT_DURATION_TOLERANCE)
    ad_start = None
    if est_total:
        cursor = 0.0
        for r in rows:
            if r["has_ad"]:
                ad_start = round(cursor / est_total, 3)
                break
            cursor += r["estimated_seconds"]
    return {
        "target_seconds": target, "estimated_seconds": est_total,
        "paragraph_seconds": para_total, "span_seconds": span_total,
        "dialogue_lines": sum(b["dialogue_lines"] for b in blocks),
        "dialogue_chars": sum(b["dialogue_chars"] for b in blocks),
        "speak_seconds": round(sum(b["speak_seconds"] for b in blocks), 1),
        "header_claimed_seconds": claimed,
        "header_mismatch": header_mismatch,
        "deviation_seconds": deviation,
        "deviation_ratio": round(deviation / target, 4) if target else None,
        "within_tolerance": within,
        "complete": bool(within and not header_mismatch),
        "scenes": rows, "over_scenes": over,
        "budget": budget, "ad_start_ratio": ad_start,
        "tolerance": SCRIPT_DURATION_TOLERANCE,
    }


def implant_duration_plan(cfg: dict, orig_text: str = "",
                          script_text: str = "") -> dict:
    """②确认框/简报同源计划：原时长、目标+来源、压缩比例、每场预算、
    现有②实测。压缩>30% needs_confirm=True（质量风险需用户确认）。"""
    cfg = cfg or {}
    dur = effective_target_seconds(cfg, orig_text or script_text or None)
    target = float(dur["seconds"])
    orig_seconds = original_script_seconds(orig_text) if orig_text else 0.0
    ratio = round(1 - target / orig_seconds, 4) \
        if orig_seconds and target < orig_seconds else 0.0
    plan = {
        "original_seconds": orig_seconds, "target_seconds": target,
        "duration_source": dur, "compression_ratio": ratio,
        "needs_confirm": ratio > COMPRESSION_CONFIRM_RATIO,
        "budget": allocate_scene_budgets(orig_text, target),
        "key_plot_points": key_plot_points(orig_text),
    }
    if script_text:
        plan["current"] = script_duration_report(
            script_text, target, orig_text or None)
    return plan


def implant_scene_plan(cfg: dict, orig_text: str = "",
                       target_seconds: float = 0) -> dict:
    """①→②确定性逐场规划（在807a2e2时长预算上深化）。

    每场：预算秒数/起止窗口、台词字数上限（按①该场台词密度等比
    缩放：原字数×目标/原时长，模型改写台词总量有硬顶、不靠段落
    秒数自报）、关键剧情点、广告/铺垫指定（广告场=预算落60%–70%
    的场，铺垫场=广告前第4/第2场，验证场=广告前一场）、产品
    注入清单。模型逐场照规划改写，段落秒数由系统按预算分配标注
    （normalize_script_paragraph_seconds），自检闸门只兜底。
    """
    cfg = cfg or {}
    dur = effective_target_seconds(cfg, orig_text or None)
    target = float(target_seconds or dur["seconds"])
    budget = allocate_scene_budgets(orig_text or "", target)
    orig_seconds = original_script_seconds(orig_text) if orig_text else 0.0
    ratio = (target / orig_seconds) if orig_seconds else 1.0
    blocks = {b["scene"]: b
              for b in script_scene_blocks(orig_text or "")}
    points = {pt["scene"]: pt for pt in key_plot_points(orig_text or "")}
    ad_scene = budget.get("ad_scene")
    setup_scenes = []
    if ad_scene:
        for back in (4, 2):
            if ad_scene - back >= 1:
                setup_scenes.append(ad_scene - back)
    prod = cfg.get("product") if isinstance(cfg.get("product"), dict) \
        else {}
    scenes = []
    for s in budget.get("scenes") or []:
        b = blocks.get(s["scene"], {})
        orig_chars = int(b.get("dialogue_chars") or 0)
        # 字数上限：等比缩放+15%余量；无原台词场给预算密度兜底
        cap = int(round(orig_chars * ratio * 1.15)) if orig_chars else \
            int(round(s["budget_seconds"] * 3))
        role = ("ad" if s["scene"] == ad_scene else
                "setup" if s["scene"] in setup_scenes else
                "verify" if ad_scene and s["scene"] == ad_scene - 1
                else "")
        scenes.append({**s, "dialogue_char_cap": cap,
                       "original_dialogue_chars": orig_chars,
                       "key_plot_point": (points.get(s["scene"]) or {})
                       .get("title", ""),
                       "role": role})
    return {"target_seconds": target, "original_seconds": orig_seconds,
            "compression_ratio": round(1 - ratio, 4) if ratio < 1 else 0.0,
            "scenes": scenes, "ad_scene": ad_scene,
            "setup_scenes": setup_scenes,
            "ad_window_seconds": budget.get("ad_window_seconds"),
            "product": {"name": prod.get("name") or "",
                        "selling_points": prod.get("selling_points") or "",
                        "price": prod.get("price") or ""},
            "characters": list(parse_character_table(
                orig_text or "").keys())}


def implant_plan_brief(plan: dict) -> str:
    """②逐场任务卡（注入简报）：逐场预算/字数上限/角色/剧情点。"""
    scenes = (plan or {}).get("scenes") or []
    if not scenes:
        return ""
    prod = plan.get("product") or {}
    rows = []
    for s in scenes:
        role_txt = {"ad": "【广告植入场：产品正面演示+口播+下单动作，"
                          "标【广告植入】，产品名/卖点/价格逐字出现】",
                    "setup": "【铺垫场：标【铺垫】，只埋产品相关道具/"
                             "困境/职业伏笔，不报价格不完整亮相】",
                    "verify": "【验证场：广告前验证卖点，可标【铺垫】】",
                    "": ""}[s.get("role") or ""]
        rows.append(
            f"- 场{s['scene']}「{s['title']}」预算{s['budget_seconds']:g}s"
            f"（{s['budget_start']:g}–{s['budget_end']:g}s）台词上限约"
            f"{s['dialogue_char_cap']}字（原{s['original_dialogue_chars']}字）"
            f"剧情点「{s['key_plot_point']}」{role_txt}")
    chars = "、".join(plan.get("characters") or [])
    return (
        "# 【系统逐场规划·硬约束】②逐场照任务卡改写（每批1场，"
        "落盘前系统按规划校验本场台词字数上限/广告铺垫标记，超限"
        "当场打回只重写本场）：段落秒数不用自己算合计——写"
        "【段落N｜Xs】占位即可，系统按本场预算与各段台词量确定性"
        "分配标注段落秒数与场标题起止，模型自报秒数不作达标依据；"
        "台词总量守字数上限（改写精简不加速语速），剧情点逐场保留。"
        + (f"\n产品注入清单（逐字）：名称「{prod.get('name')}」；"
           f"卖点「{prod.get('selling_points')}」；价格"
           f"「{prod.get('price')}」；广告场场{plan.get('ad_scene')}，"
           f"铺垫场{plan.get('setup_scenes')}，包装以商品图原图为准。"
           if prod.get("name") else "")
        + (f"\n人物表由系统汇总①名册：{chars}；②人物表逐人保留"
           "五列（群像可拆成员如村婶们→村婶甲/村婶乙），不得删人。"
           if chars else "")
        + "\n" + "\n".join(rows))


def normalize_script_paragraph_seconds(text: str,
                                       plan: dict) -> tuple[str, dict]:
    """段落秒数/场标题起止由系统按逐场预算确定性标注。

    每场段落秒数按各段权重（段内台词说话秒+2s动作基数）分配
    本场预算，合计严格=预算；场标题起止=预算窗口。台词字数超
    上限115%的场不标注（不掩盖超支，留给闸门打回只改该场）。
    返回 (新文本, {normalized_scenes, skipped_over_cap})。
    """
    scenes = {s["scene"]: s for s in (plan or {}).get("scenes") or []}
    if not scenes:
        return text, {"normalized_scenes": [], "skipped_over_cap": []}
    heads = list(_SCENE_HEAD_FULL.finditer(text or ""))
    if not heads:
        return text, {"normalized_scenes": [], "skipped_over_cap": []}
    out, normalized, skipped = [], [], []
    out.append(text[:heads[0].start()])
    for i, m in enumerate(heads):
        block = text[m.start():(heads[i + 1].start()
                                 if i + 1 < len(heads) else len(text))]
        scene = int(m.group(1) or m.group(2))
        card = scenes.get(scene)
        if not card:
            out.append(block)
            continue
        dialogues = extract_script_dialogues(block)
        chars = sum(len(d["normalized"]) for d in dialogues)
        if chars > card["dialogue_char_cap"] * 1.15 \
                and card["dialogue_char_cap"]:
            skipped.append(scene)
            out.append(block)
            continue
        # 段落权重：段内台词说话秒 + 动作基数2s
        para_re = re.compile(r"【段落\s*(\d+)\s*[｜|]\s*[\d.]+\s*s")
        marks = list(para_re.finditer(block))
        if marks:
            weights = []
            for j, pm in enumerate(marks):
                seg_text = block[pm.start():(marks[j + 1].start()
                                              if j + 1 < len(marks)
                                              else len(block))]
                speak = sum(_line_speech_seconds(d) for d in
                            extract_script_dialogues(seg_text))
                weights.append(speak + 2.0)
            total_w = sum(weights) or 1.0
            budget = float(card["budget_seconds"])
            secs = [max(1, round(budget * w / total_w)) for w in weights]
            secs[-1] += int(round(budget)) - sum(secs)
            if secs[-1] < 1:
                secs[-1] = 1
            it = iter(secs)
            block = para_re.sub(
                lambda pm: f"【段落{pm.group(1)}｜{next(it)}s", block)
        # 场标题起止=预算窗口
        head, sep, rest = block.partition("\n")
        rng = (f"{int(card['budget_start']) // 60}:"
               f"{int(card['budget_start']) % 60:02d}–"
               f"{int(card['budget_end']) // 60}:"
               f"{int(card['budget_end']) % 60:02d}")
        if _CLOCK_RANGE.search(head):
            head = _CLOCK_RANGE.sub(rng, head, count=1)
        else:
            head = head.rstrip() + f"｜{rng}"
        out.append(head + sep + rest)
        normalized.append(scene)
    return "".join(out), {"normalized_scenes": normalized,
                           "skipped_over_cap": skipped}


def validate_implant_batch_plan(batch_text: str, plan: dict) -> list[str]:
    """②批落盘前规划校验：本批场台词字数上限/广告铺垫标记。

    只校验批内出现的规划场；文件头/人物表批（无场标题）放行。
    超限当场打回只重写本场，不等整篇写完再 replace_scene 循环。
    """
    scenes = {s["scene"]: s for s in (plan or {}).get("scenes") or []}
    if not scenes:
        return []
    errs: list[str] = []
    for b in script_scene_blocks(batch_text or ""):
        card = scenes.get(b["scene"])
        if not card:
            continue
        cap = card["dialogue_char_cap"]
        if cap and b["dialogue_chars"] > cap * 1.15:
            errs.append(
                f"场{b['scene']} 台词{b['dialogue_chars']}字超规划上限"
                f"约{cap}字（预算{card['budget_seconds']:g}s），未落盘："
                "只重写本场精简重复台词/合并寒暄，保留剧情点"
                f"「{card['key_plot_point']}」，禁止加速语速、禁止删"
                "关键台词质量")
        if card.get("role") == "ad" and not b["has_ad"]:
            errs.append(
                f"场{b['scene']} 是规划广告植入场但缺【广告植入】标记，"
                "未落盘：补标记与产品正面演示/口播/下单动作后重写本场")
        if card.get("role") == "setup" and not b["has_setup"]:
            errs.append(
                f"场{b['scene']} 是规划铺垫场但缺【铺垫】标记，未落盘："
                "补产品相关道具/困境伏笔并标【铺垫】后重写本场")
    return errs


def system_duration_header(report: dict) -> str:
    """系统按正文实测生成的页眉时长行（替代模型自报）。"""
    return (f"**目标时长**：{report['target_seconds']:.0f} 秒"
            f"｜系统实测：正文估算 {report['estimated_seconds']:g}s"
            f"（场标题跨度合计 {report['span_seconds']:g}s、"
            f"段落秒数合计 {report['paragraph_seconds']:g}s、"
            f"台词 {report['dialogue_chars']} 字说话约 "
            f"{report['speak_seconds']:g}s+动作反应；"
            f"与目标偏差 {report['deviation_seconds']:+g}s，"
            "系统校验生成，非模型自报）")


def apply_system_duration_header(text: str, target_seconds: float,
                                 orig_text: str | None = None
                                 ) -> tuple[str, dict]:
    """把页眉目标时长行换成系统实测行；无该行则插到标题后。

    只在实测达标时由调用方落盘；不达标走打回，不用系统页眉
    掩盖超支正文。
    """
    report = script_duration_report(text or "", target_seconds, orig_text)
    line = system_duration_header(report)
    if re.search(r"(?m)^\*\*目标时长\*\*[^\n]*$", text or ""):
        new = re.sub(r"(?m)^\*\*目标时长\*\*[^\n]*$", line, text, count=1)
    else:
        lines = (text or "").splitlines()
        idx = 1 if lines and lines[0].startswith("#") else 0
        lines.insert(idx, line)
        new = "\n".join(lines) + "\n"
    return new, report


def replace_script_scene(text: str, new_block: str) -> tuple[str, int]:
    """只替换指定场：new_block 含一个场标题，替换正文同号场整块，
    其余场/页眉原样保留。返回 (新文本, 场号)；场号不存在抛错。"""
    heads = list(_SCENE_HEAD_FULL.finditer(new_block or ""))
    if len(heads) != 1:
        raise ValueError("replace_scene 内容必须恰好含一个场标题"
                         "（一次只改一场，超支多场分批替换）")
    scene_no = int(heads[0].group(1) or heads[0].group(2))
    old_heads = list(_SCENE_HEAD_FULL.finditer(text or ""))
    for i, m in enumerate(old_heads):
        if int(m.group(1) or m.group(2)) == scene_no:
            end = old_heads[i + 1].start() if i + 1 < len(old_heads) \
                else len(text)
            block = new_block.strip() + "\n\n"
            return text[:m.start()] + block + text[end:], scene_no
    raise ValueError(f"正文没有场{scene_no}，replace_scene 无可替换场次；"
                     "缺失场次用 append 续写")


def script_structure_errors(text: str, target_seconds: float = 0,
                            orig_text: str | None = None,
                            enforce_duration: bool = False) -> list[str]:
    """①②剧本③可识别结构校验：场次/场景人物行/人物表/时长总和。

    返回错误列表（空=合格），生成后打回模型修正，不合格不静默放行
    到③。enforce_duration=True（仅②植入版）：正文实测估算与目标
    偏差>10%、页眉自报与实测不一致、关键剧情点缺失一律判未完成；
    ①原剧本不启用（还原原片时长，压缩改写是②的职责）。"""
    text = text or ""
    errs: list[str] = []
    scene_heads = list(re.finditer(
        r"(?m)^#{1,4}\s*(?:第\s*\d+\s*场|场\s*\d+)\b[^\n]*", text))
    if not scene_heads:
        errs.append("③可识别格式不合格：没有可识别场标题（须用"
                    "「#### 第1场｜场名 0:00–1:10」或「### 场1｜场名｜0:00–1:10」），"
                    "③无法拆段；请 overwrite 补场次结构、正文保留")
        return errs
    missing_scene = missing_people = 0
    for i, m in enumerate(scene_heads):
        block = text[m.end():(scene_heads[i + 1].start()
                              if i + 1 < len(scene_heads) else len(text))]
        if not re.search(r"场景\s*[*]*\s*[｜|:：]", block):
            missing_scene += 1
        if not re.search(r"人物\s*[*]*\s*[｜|:：]", block):
            missing_people += 1
    if missing_scene or missing_people:
        errs.append(
            f"③可识别格式不合格：共 {len(scene_heads)} 场，"
            f"{missing_scene} 场缺「**场景**｜…」行、"
            f"{missing_people} 场缺「**人物**｜…」行，③拆段会丢场景/出镜名单；"
            "请 overwrite 给每场补齐两行、正文保留")
    chars = parse_character_table(text)
    if not chars:
        errs.append("③可识别格式不合格：文件头缺五列人物表"
                    "（人物|年龄|身份|造型|性格/功能），④人物图无依据；"
                    "请 overwrite 补人物表、正文保留")
    else:
        no_look = [n for n, c in chars.items()
                   if not str(c.get("look") or "").strip()]
        if no_look:
            errs.append("③可识别格式不合格：人物表缺造型列："
                        + "、".join(no_look[:8])
                        + "；请 overwrite 补造型（服装/发型/妆容/标志物）")
    stats = script_body_stats(text)
    scenes = stats["scenes"]
    gaps = [n for n in range(1, max(scenes) + 1) if n not in scenes] \
        if scenes else []
    if gaps:
        errs.append("场次缺失：正文场号缺 "
                    + "、".join(f"场{n}" for n in gaps)
                    + f"（已有场{scenes}），须 append 续写补齐缺失场次，"
                    "已有场次禁止重写")
    body_end = stats["body_end_seconds"]
    para_s = stats["paragraph_seconds"]
    covered = max(body_end, para_s)
    if target_seconds and covered and covered < target_seconds * 0.8:
        nxt = (max(scenes) + 1) if scenes else 1
        errs.append(
            f"场次时长覆盖不足：正文只到场{max(scenes) if scenes else 0}"
            f"（场标题末时间码 {body_end}s、【段落N】共 "
            f"{stats['paragraph_count']} 段合计 {para_s:g}s）/目标 "
            f"{target_seconds:.0f}s，缺约 {target_seconds - covered:.0f}s；"
            f"须 append 从场{nxt}续写后续场次/段落到目标时长"
            "（场标题带时间码、段落标【段落N｜Xs】），"
            "已有场次/段落原样保留禁止重写，梗概里规划的时间码不算正文覆盖")
    elif target_seconds and not body_end and not para_s:
        errs.append("③可识别格式不合格：场标题无起止时间码，"
                    "无法校验时长总和；请 overwrite 给每场补时间码"
                    "（如 0:00–1:10，全片连续对齐目标时长）")
    if enforce_duration and target_seconds:
        report = script_duration_report(text, target_seconds, orig_text)
        if report["header_mismatch"]:
            errs.append(
                f"页眉时长与正文实测不一致：页眉自报 "
                f"{report['header_claimed_seconds']:g}s，正文实测估算 "
                f"{report['estimated_seconds']:g}s（场标题跨度合计 "
                f"{report['span_seconds']:g}s、段落秒数合计 "
                f"{report['paragraph_seconds']:g}s、台词"
                f"{report['dialogue_chars']}字说话约"
                f"{report['speak_seconds']:g}s+动作反应）；页眉是模型"
                "自报不是系统校验结果，禁止用页眉宣称已达目标、禁止"
                "「成片按同比例压缩交付」式说法，必须改写正文到目标"
                "时长，达标后页眉由系统按实测生成")
        if not report["within_tolerance"] and report["scenes"]:
            per_scene = "；".join(
                f"场{r['scene']}预算{r['budget_seconds']:g}s/实际"
                f"{r['estimated_seconds']:g}s"
                if r.get("budget_seconds") else
                f"场{r['scene']}实际{r['estimated_seconds']:g}s"
                for r in report["scenes"])
            if report["deviation_seconds"] > 0:
                over = report["over_scenes"] or sorted(
                    report["scenes"],
                    key=lambda r: -r["estimated_seconds"])[:3]
                over_txt = "、".join(f"场{r['scene']}" for r in over)
                errs.append(
                    f"时长预算超支：②正文实测估算 "
                    f"{report['estimated_seconds']:g}s，目标 "
                    f"{target_seconds:.0f}s，超 "
                    f"{report['deviation_seconds']:g}s"
                    f"（{report['deviation_ratio']:+.0%}，偏差闸门±10%），"
                    f"不标完成。每场预算vs实际：{per_scene}。只改超支场"
                    f"（{over_txt}）：用 write_file mode=replace_scene "
                    "逐场替换超支场（合并场次/精简重复台词/砍支线空镜，"
                    "保留剧情骨架与关键台词质量，禁止加速语速凑时长、"
                    "禁止整篇重写、达标场原样保留），替换后场标题时间码"
                    "与段落秒数按新预算重排；轮次与费用熔断口径不变"
                    "（单阶段估算超¥5或单次输入超20万token暂停明示）")
            elif not any("覆盖不足" in e for e in errs):
                errs.append(
                    f"时长预算不足：②正文实测估算 "
                    f"{report['estimated_seconds']:g}s，目标 "
                    f"{target_seconds:.0f}s，差 "
                    f"{-report['deviation_seconds']:g}s"
                    f"（{report['deviation_ratio']:+.0%}，偏差闸门±10%），"
                    f"不标完成。每场预算vs实际：{per_scene}。只补不足场"
                    "（replace_scene 扩写该场或 append 缺失场次），"
                    "禁止拖慢语速/拉长空镜凑时长、禁止整篇重写")
        if orig_text and len(script_scene_blocks(orig_text)) >= 5:
            # 广告/铺垫/名册硬闸只对多场短剧（单场夹具/短片无
            # 60-70%广告位与2处铺垫可言，不误拦）
            _plan = implant_scene_plan({}, orig_text, target_seconds)
            _blocks = {b["scene"]: b
                       for b in script_scene_blocks(text)}
            _ad = _plan.get("ad_scene")
            if _ad and _ad in _blocks and not _blocks[_ad]["has_ad"]:
                errs.append(
                    f"广告植入场缺标记：规划广告场为场{_ad}"
                    f"（预算{_plan['scenes'][_ad - 1]['budget_start']:g}–"
                    f"{_plan['scenes'][_ad - 1]['budget_end']:g}s，落全片"
                    "60%–70%），正文该场缺【广告植入】标记/产品正面"
                    "演示，只改该场补齐")
            _setups = [n for n, b in _blocks.items()
                       if b["has_setup"] and (not _ad or n < _ad)]
            if _ad and len(_setups) < min(2, len(_plan.get("setup_scenes") or [])):
                errs.append(
                    f"铺垫不足：广告场场{_ad}之前只有{len(_setups)}处"
                    f"【铺垫】（规划铺垫场{_plan.get('setup_scenes')}），"
                    "须至少2处产品相关道具/困境/职业伏笔，只改铺垫场")
            _orig_chars = parse_character_table(orig_text)
            _new_chars = parse_character_table(text)
            _missing_chars = []
            for _name in _orig_chars:
                if _name in _new_chars:
                    continue
                if _name.endswith("们") and any(
                        n.startswith(_name[:-1]) for n in _new_chars):
                    continue  # 群像拆成员（村婶们→甲/乙）算保留
                if "/" in _name and all(
                        part in _new_chars
                        for part in _name.split("/")):
                    continue  # 医生/护士拆行算保留
                _missing_chars.append(_name)
            if _missing_chars:
                errs.append(
                    "人物表缺人：①名册中的"
                    + "、".join(_missing_chars)
                    + "未进②人物表（系统汇总名册逐人保留五列，"
                    "群像可拆成员），补人物表行后重写文件头")
            cov = key_plot_coverage(orig_text, text)
            if cov["missing"]:
                miss = "；".join(
                    f"原场{m['scene']}「{m['title']}」"
                    for m in cov["missing"])
                errs.append(
                    f"关键剧情点缺失：①共{cov['total']}个剧情点，②覆盖"
                    f"{cov['covered']}个，缺 {miss}。②可改写精简台词、"
                    "合并场次，但剧情骨架/关键转折不能丢；补回缺失剧情"
                    "点，或在植入说明关键剧情点清单逐条标注"
                    "「原场N保留/合并到场M」去向")
    return errs


# ------------------------------------------------------------ 人物表
# 根因（2026-12-16 用户核查）：①生成规则只写「文件头含人物表」，
# 没要求造型列，实测人物表只有年龄/身份/性格、无发型服装；②植入
# 规则没要求保留人物表；21212 更是只有③段提示词、无①②文档。
# ④人物图只能从段提示词捡零星线索，年龄发型靠模型随机。修复：
# ①②规则明确人物表五列+造型可生图；④优先读人物表再叠段线索；
# 缺表时卡面标注并可补生成人物表（独立文档，不覆盖剧本）。
# 质量标准按用户 2026-12-16 提供的人物表样例细化（示例匿名化，
# 样例人物不进应用数据）：身份写关系+隐藏信息，造型带服装状态与
# 标志物等生活质感细节，多造型分阶段绑场景，性格与剧情功能分开。
CHARACTER_TABLE_RULE = (
    "人物表（硬要求，文件头必含，Markdown 表格五列："
    "人物 | 年龄 | 身份 | 造型 | 性格/功能），每个出场人物一行，"
    "按下面质量标准写；人物表是④人物图生成依据，缺造型列视为不合格。\n"
    "·身份：写清与主角的关系、职业/社会身份与隐藏信息（如「某集团"
    "董事长继承人，隐瞒身份在自家工厂做普工（她自己也不知道）」"
    "「丈夫，爱赌博游手好闲」「之子，农村小学生」），身份决定气质与"
    "服装档次，不能只写「女主/男主/配角」。\n"
    "·造型：写到可直接生成人物图且带生活质感——服装款式+颜色+材质"
    "与状态（起球的深色卫衣、洗得发白的校服、脏球鞋、袖口常卷起）、"
    "发型（低马尾/头发盘起/短发利落）、妆容（几乎素颜/素颜/唇色转"
    "正红）、鞋、配饰与标志物（粗金链（假金）、手机壳发黄、黑框眼镜"
    "+黑色公文包、挂工牌+围裙袖套、脸蛋冻得通红、疤/胡须）；禁止"
    "只写「普通服装/日常打扮/穿着得体」这类空话。\n"
    "·造型只写基础造型常态：服装款式颜色、发型、妆容常态、鞋、"
    "标志配饰；场景临时状态不进造型列——淋雨打湿、衣角沾雨渍/沾泥、"
    "头发散乱、唇色/脸色苍白、哭花妆、受伤血迹、某场临时披的外套"
    "等只属于单场戏的状态，写进性格/功能备注或留给段提示词，"
    "否则人物图会生成湿漉漉/狼狈的样子，后续干燥场景全错；"
    "起球、洗得发白、脏球鞋、袖口常卷起这类长期生活质感是常态，保留。\n"
    "·多造型：身份/场景转变导致换装的分阶段写并标注场景，如「前期"
    "（工厂/家里）：素色针织衫+深色工装外套+直筒长裤+平底鞋，低马尾、"
    "几乎素颜；后期（公司）：深灰西装套装+白衬衫，头发盘起，极简耳钉，"
    "唇色转正红」，每套写完整、不要混写。\n"
    "·性格/功能：先写性格词，再用「；」隔开剧情功能，如「委屈痛苦、"
    "话少刀快；布置好最坏的结果」「懂事天真；护母，也是第一个用上"
    "产品的人」「唯唯诺诺、老实本分；产品的制作人」，性格决定表情"
    "气质，功能关联产品植入。")

_CHARACTER_DOCS = ("视频提示词.md", "原剧本.md", "剧本.md", "人物表.md")


def _split_looks(look: str) -> list[dict]:
    """造型列拆多套：前期/后期/造型1/造型2 分开，默认用第一套，
    不把两套造型混进同一张人物图。"""
    text = (look or "").strip()
    if not text:
        return []
    parts = re.split(r"(?=(?:换装前|换装后|变装前|变装后|童年|少年|青年|"
                     r"中年|老年|伪装|前期|后期|"
                     r"造型\s*[一二三四五六七八九十\d]+|"
                     r"初期|中期|末期)\s*[（(：:])", text)
    looks = []
    for part in parts:
        part = part.strip(" ；;，,")
        if not part:
            continue
        m = re.match(r"(换装前|换装后|变装前|变装后|童年|少年|青年|中年|老年|伪装|前期|后期|初期|中期|末期|造型\s*[一二三四五六七八九十\d]+)"
                     r"\s*(?:[（(]([^）)]*)[）)])?\s*[：:]?\s*(.*)$", part, re.S)
        if m and (m.group(3) or m.group(2)):
            label = m.group(1) + (f"（{m.group(2)}）" if m.group(2) else "")
            looks.append({"label": label,
                          "desc": (m.group(3) or "").strip(" ；;，,")})
        else:
            looks.append({"label": "", "desc": part})
    return [x for x in looks if x["desc"]] or [{"label": "", "desc": text}]


def _clean_cell(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").replace("<br>", "；")
                  .replace("<br/>", "；")).strip(" |")


def _register_character(out: dict, info: dict) -> None:
    """人物表登记：苏总（苏父）双键（苏总/苏父）+原名都可命中，
    同一 info 对象，视图按 id 去重不重复计人数。"""
    name = info.get("name") or ""
    keys = [name]
    m = re.match(r"^(.+?)[（(]([^）)]+)[）)]$", name)
    if m:
        keys += [m.group(1).strip(), m.group(2).strip()]
    for k in keys:
        if k:
            out[k] = info


def parse_character_table(text: str) -> dict:
    """解析人物表：兼容 Markdown 表格（人物/年龄/身份/造型/性格）、
    列表行「- 名：28 岁，身份。性格」、纯文本列（制表符/多空格分隔）。
    返回 {人物名: {name, age, identity, look, looks, personality, raw}}。
    只认真实文档内容，不编造。"""
    out: dict[str, dict] = {}
    lines = (text or "").splitlines()
    in_table = False
    header: list[str] = []
    for idx, raw_line in enumerate(lines):
        line = raw_line.strip()
        if line.startswith("#"):
            # 任何新标题都重置表头状态：剧本末尾「与原作逐场对应」
            # 等其他表格不能沿用人物表表头被误注册成人物
            # （2026-12-18 丝瓜抹布②：38 处假漏挂源于此）
            in_table = bool(re.search(r"人物表|角色表|人物设定", line))
            header = []
            continue
        # Markdown 表格行
        if line.startswith("|") and line.endswith("|"):
            cells = [_clean_cell(c) for c in line.strip("|").split("|")]
            if all(re.fullmatch(r":?-{2,}:?", c or "-") for c in cells):
                continue
            if any(k in "".join(cells) for k in ("人物", "角色")) and \
                    any(k in "".join(cells) for k in ("年龄", "造型", "身份")):
                header = cells
                in_table = True
                continue
            # 下一行是分隔行 = 本行是某张表的表头；非人物表表头
            # （逐场对应/场景表等）重置 header，其数据行不再按
            # 人物表登记（无标题分隔时同样防误注册）
            _nxt = next((ln.strip() for ln in lines[idx + 1:]
                         if ln.strip()), "")
            if _nxt.startswith("|") and _nxt.endswith("|") and all(
                    re.fullmatch(r":?-{2,}:?", c or "-")
                    for c in (_clean_cell(c)
                              for c in _nxt.strip("|").split("|"))):
                header = []
                continue
            if header and len(cells) >= 2 and cells[0]:
                row = dict(zip(header, cells))
                name = _clean_cell(row.get("人物") or row.get("角色")
                                   or cells[0]).strip("* ")
                if name and name not in ("人物", "角色"):
                    look = ""
                    for k, v in row.items():
                        if "造型" in k or "外貌" in k or "服装" in k:
                            look = v
                    _register_character(out, {
                        "name": name,
                        "age": _clean_cell(row.get("年龄", "")),
                        "identity": _clean_cell(row.get("身份", "")),
                        "look": look, "looks": _split_looks(look),
                        "personality": _clean_cell(
                            row.get("性格/功能") or row.get("性格")
                            or row.get("功能") or ""),
                        "raw": "；".join(c for c in cells[1:] if c)})
                continue
        # 纯文本列：制表符或 2+ 空格分隔，首列人名、次列年龄
        if in_table and ("\t" in raw_line or re.search(r"\S\s{2,}\S", line)):
            cells = [_clean_cell(c) for c in
                     re.split(r"\t+|\s{2,}", line) if c.strip()]
            if len(cells) >= 3 and re.search(r"\d", cells[1]):
                name = cells[0].strip("-* ")
                look = cells[3] if len(cells) > 3 else ""
                _register_character(out, {
                    "name": name, "age": cells[1],
                    "identity": cells[2] if len(cells) > 2 else "",
                    "look": look, "looks": _split_looks(look),
                    "personality": cells[4] if len(cells) > 4 else "",
                    "raw": "；".join(cells[1:])})
                continue
        # 列表行：- 名：28 岁，身份描述。性格…（造型可能混在描述里）
        if in_table:
            m = re.match(r"^[-*]\s*\*{0,2}([^：:，,]{1,12})\*{0,2}\s*[：:]\s*(.+)$",
                         line)
            if m:
                name, desc = m.group(1).strip(), m.group(2).strip()
                age_m = re.search(r"(\d{1,3})\s*岁", desc)
                look_clues = [c for c in _clauses(desc)
                              if any(w in c for w in _APPEAR_WORDS)
                              and "岁" not in c]
                look = "，".join(look_clues)
                _register_character(out, {
                    "name": name,
                    "age": (age_m.group(1) + "岁") if age_m else "",
                    "identity": desc, "look": look,
                    "looks": _split_looks(look), "personality": "",
                    "raw": desc})
    return out


def load_character_table(project_root: Path, ep: str = "EP001") -> dict:
    """合并各文档人物表：③<①原剧本<②植入剧本<人物表.md（补生成），
    后者覆盖同名人物；上传/粘贴剧本自带人物表同样生效。"""
    merged: dict[str, dict] = {}
    sources: list[str] = []
    ep_dir = project_root / "剧集" / ep
    for fname in _CHARACTER_DOCS:
        f = ep_dir / fname
        if not f.is_file():
            continue
        table = parse_character_table(
            f.read_text(encoding="utf-8", errors="replace"))
        if table:
            sources.append(fname)
            for name, info in table.items():
                merged[name] = {**info, "source": fname}
    return {"characters": merged, "sources": sources,
            "found": bool(merged)}


def character_table_gaps(characters: dict, char_assets) -> dict:
    """④人物资产 vs 人物表缺口：缺人 / 缺年龄 / 缺造型 / 缺分时期
    造型条目。表里有人但年龄/造型列为空同样算缺（2026-12-18
    丝瓜抹布：12 人五列齐全但年龄造型全空，旧条件只看缺人，
    补生成按钮不出现）。char_assets=[(人名, 造型标签)]。"""
    from . import pd_looks as _looks
    missing, miss_age, miss_look, miss_entries = [], [], [], []
    for base, tag in char_assets:
        if not base:
            continue
        info = _looks.character_info(characters, base)
        if not info:
            if base not in missing:
                missing.append(base)
            continue
        if not str(info.get("age") or "").strip() and base not in miss_age:
            miss_age.append(base)
        if not str(info.get("look") or "").strip():
            if base not in miss_look:
                miss_look.append(base)
        elif tag and tag not in {
                _looks.look_tag(x.get("label") or "")
                for x in info.get("looks") or []}:
            entry = f"{base}{tag}"
            if entry not in miss_entries:
                miss_entries.append(entry)
    incomplete = list(dict.fromkeys(miss_age + miss_look))
    return {"missing_characters": missing,
            "missing_age_characters": miss_age,
            "missing_look_characters": miss_look,
            "missing_look_entries": miss_entries,
            "incomplete_characters": incomplete,
            "needs_supplement": bool(missing or incomplete
                                     or miss_entries)}

# 人物表查看/编辑：来源优先级与④读取一致（人物表.md 最高）。
# 内嵌在①②剧本的只替换人物表区块，不动正文；写前备份历史，
# expected_mtime 防冲突。编辑免费，不走付费拦截。
_CHARACTER_SOURCE_ORDER = ("人物表.md", "剧本.md", "原剧本.md", "视频提示词.md")
_CHARACTER_SOURCE_LABEL = {"人物表.md": "人物表.md（独立）",
                           "剧本.md": "②剧本内嵌",
                           "原剧本.md": "①原剧本内嵌",
                           "视频提示词.md": "③段提示词内嵌"}


def _character_section_span(text: str):
    """定位人物表区块 (start,end,heading) 字符区间；无则 None。
    认「#…人物表/角色表/人物设定」标题区块（到下一标题为止），
    或无标题的五列 Markdown 表格（表头+分隔+数据行）。"""
    lines = (text or "").splitlines(keepends=True)
    offsets, pos = [], 0
    for ln in lines:
        offsets.append(pos)
        pos += len(ln)
    for i, ln in enumerate(lines):
        if ln.lstrip().startswith("#") and \
                re.search(r"人物表|角色表|人物设定", ln):
            end = len(text)
            for j in range(i + 1, len(lines)):
                if lines[j].lstrip().startswith("#"):
                    end = offsets[j]
                    break
            return offsets[i], end, ln.strip()
    for i, ln in enumerate(lines):
        s = ln.strip()
        if s.startswith("|") and "人物" in s and \
                any(k in s for k in ("年龄", "造型", "身份")):
            end = offsets[i] + len(ln)
            for j in range(i + 1, len(lines)):
                t = lines[j].strip()
                if t.startswith("|"):
                    end = offsets[j] + len(lines[j])
                else:
                    break
            return offsets[i], end, ""
    return None


def render_character_table(rows: list[dict]) -> str:
    """结构化行 → 五列 Markdown 表格（造型多阶段以；分行语义保留）。"""
    def cell(v):
        return re.sub(r"\s+", " ", str(v or "")).replace("|", "／").strip()
    out = ["| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |",
           "|---|---|---|---|---|"]
    for r in rows:
        out.append("| " + " | ".join(cell(r.get(k)) for k in
                   ("name", "age", "identity", "look", "personality")) + " |")
    return "\n".join(out) + "\n"


def _validate_character_rows(rows) -> tuple[list[dict], list[str]]:
    clean, warnings, seen = [], [], set()
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        row = {k: str(r.get(k) or "").strip() for k in
               ("name", "age", "identity", "look", "personality")}
        if not any(row.values()):
            continue
        if not row["name"]:
            raise ValueError("人物表有行没填人物名，请补上或删掉该行")
        if row["name"] in seen:
            raise ValueError(f"人物表里「{row['name']}」重复，请合并成一行")
        seen.add(row["name"])
        if not row["look"]:
            warnings.append(f"{row['name']} 缺造型（发型/服装），"
                            "人物图年龄发型服装可能随机")
        clean.append(row)
    if not clean:
        raise ValueError("人物表至少保留一位人物（全删请直接改剧本文档）")
    return clean, warnings


def character_table_view(p, ep: str = "EP001") -> dict:
    """人物表查看数据：主来源（与④优先级一致）+ 五列行 + 原文区块。
    解析不了也返回原文，不丢内容；缺表明确 found=False。"""
    ep_dir = p.root / "剧集" / ep
    merged = load_character_table(p.root, ep)
    for fname in _CHARACTER_SOURCE_ORDER:
        f = ep_dir / fname
        if not f.is_file():
            continue
        text = f.read_text(encoding="utf-8", errors="replace")
        span = _character_section_span(text)
        table = parse_character_table(text)
        if not span and not table:
            continue
        raw = text[span[0]:span[1]].strip() if span else ""
        rows = [{k: info.get(k, "") for k in
                 ("name", "age", "identity", "look", "personality")}
                for info in {id(v): v for v in table.values()}.values()]
        miss_age = [r["name"] for r in rows if not r["age"]]
        miss_look = [r["name"] for r in rows if not r["look"]]
        warnings = []
        for r in rows:
            lack = [x for x, empty in (("年龄", not r["age"]),
                                       ("造型", not r["look"])) if empty]
            if lack:
                warnings.append(f"{r['name']} 缺{'/'.join(lack)}列")
        return {"found": True, "parse_ok": bool(rows),
                "source": fname,
                "source_label": _CHARACTER_SOURCE_LABEL[fname],
                "sources": merged["sources"],
                "mtime": int(f.stat().st_mtime),
                "characters": rows, "count": len(rows),
                "raw": raw, "warnings": warnings,
                "missing_age_characters": miss_age,
                "missing_look_characters": miss_look,
                "incomplete_characters": list(
                    dict.fromkeys(miss_age + miss_look)),
                "needs_supplement": bool(miss_age or miss_look)}
    return {"found": False, "parse_ok": False, "source": "",
            "source_label": "", "sources": merged["sources"],
            "mtime": 0, "characters": [], "count": 0, "raw": "",
            "warnings": [], "missing_age_characters": [],
            "missing_look_characters": [], "incomplete_characters": [],
            "needs_supplement": True}


def _character_stale_state_path(project_root: Path, ep: str) -> Path:
    return project_root / "剧集" / ep / ".character-table-state.json"


def save_character_table(p, ep: str = "EP001", *, rows=None,
                         raw_markdown: str | None = None,
                         source: str | None = None,
                         expected_mtime: int | None = None) -> dict:
    """保存人物表：结构化行或 Markdown 原文二选一。
    写回主来源：独立人物表.md 直接写；内嵌①②③只替换人物表区块、
    正文不变；无表时新建独立人物表.md（不改剧本）。写前备份
    历史/<名>_vN.md；expected_mtime 不匹配抛冲突（路由层转 409）。
    保存后记录变更人物，④已有的人物图标过期提醒重新生成。"""
    from .product_drama import asset_home, extract_assets, load_segments  # 延迟import防循环：IO助手留product_drama（拆分4a）
    ep_dir = p.root / "剧集" / ep
    ep_dir.mkdir(parents=True, exist_ok=True)
    view = character_table_view(p, ep)
    fname = source or view["source"] or "人物表.md"
    if fname not in _CHARACTER_SOURCE_ORDER:
        raise ValueError(f"人物表来源不合法：{fname}")
    if raw_markdown is not None:
        parsed = parse_character_table(raw_markdown)
        if not parsed:
            raise ValueError("这份 Markdown 解析不出人物行（需五列："
                             "人物/年龄/身份/造型/性格），未保存")
        rows = [{k: info.get(k, "") for k in
                 ("name", "age", "identity", "look", "personality")}
                for info in {id(v): v for v in parsed.values()}.values()]
    clean, warnings = _validate_character_rows(rows)
    target = ep_dir / fname
    old_text = (target.read_text(encoding="utf-8", errors="replace")
                if target.is_file() else "")
    if target.is_file() and expected_mtime is not None and \
            int(target.stat().st_mtime) != int(expected_mtime):
        raise ValueError("保存冲突：人物表来源文档已被别处修改，"
                         "请关闭重新打开人物表再编辑")
    old_rows = {r["name"]: r for r in view["characters"]}
    changed = [r["name"] for r in clean
               if old_rows.get(r["name"]) != r]
    changed += [n for n in old_rows
                if n not in {r["name"] for r in clean}]
    table_md = render_character_table(clean)
    if fname == "人物表.md":
        notes = [ln.strip() for ln in old_text.splitlines()
                 if ln.strip().startswith("推断说明")]
        new_text = "# 人物表\n\n" + table_md
        if notes:
            new_text += "\n" + "\n".join(notes) + "\n"
    else:
        span = _character_section_span(old_text)
        if span:
            heading = span[2] or "## 人物表"
            block = heading + "\n\n" + table_md + "\n"
            new_text = old_text[:span[0]] + block + old_text[span[1]:]
        else:
            # 来源文档还没有人物表区块：插到文件头标题后，不动正文
            block = "## 人物表\n\n" + table_md + "\n"
            m = re.search(r"^# .*\n", old_text, re.M)
            at = m.end() if m else 0
            new_text = old_text[:at] + "\n" + block + old_text[at:]
    backup = ""
    if target.is_file():
        hist = ep_dir / "历史"
        hist.mkdir(parents=True, exist_ok=True)
        stem = Path(fname).stem
        n = len(list(hist.glob(f"{stem}_v*.md"))) + 1
        shutil.copyfile(target, hist / f"{stem}_v{n}.md")
        backup = f"剧集/{ep}/历史/{stem}_v{n}.md"
    target.write_text(new_text, encoding="utf-8")
    # 过期标记：变更人物已有设定图 → ④卡面提醒重新生成（不自动生成）
    home = asset_home(p.root, ep)
    stale = []
    try:
        for a in extract_assets(load_segments(p.root, ep)):
            if a["kind"] == "character" and a["name"] in changed and \
                    (home / a["file"]).is_file():
                stale.append(a["name"])
    except Exception:  # noqa: BLE001 无段提示词时不影响保存
        stale = []
    _character_stale_state_path(p.root, ep).write_text(json.dumps(
        {"updated_at": time.time(), "changed": changed,
         "source": fname}, ensure_ascii=False), encoding="utf-8")
    out = character_table_view(p, ep)
    out.update({"saved": True, "backup": backup, "warnings": warnings,
                "changed_characters": changed,
                "stale_characters": stale})
    return out


# 性格词 → 表情气质（④人物图只取性格定神态，剧情功能不进画面）
# 性格只转轻微气质，不转强表情：人物图默认中性表情（2026-12-16
# 「委屈痛苦」生成皱眉委屈脸，用户纠正），原始性格词不进提示词。
_TRAIT_EXPRESSIONS = (
    ("唯唯诺诺", "拘谨内敛的气质"), ("委屈痛苦", "沉静克制的气质"),
    ("话少刀快", "利落干练的气质"), ("爱赌博", "散漫随意的气质"),
    ("游手好闲", "散漫随意的气质"), ("邋里邋遢", "不修边幅"),
    ("懂事天真", "清澈懂事的气质"), ("老实本分", "憨厚拘谨的气质"),
    ("秉公办事", "严谨克制的气质"), ("爱比较", "外放的气质"),
    ("色厉内荏", "略显紧绷的气质"), ("心黑", "阴沉的气质"),
    ("好色", "油滑的气质"), ("温柔坚定", "温柔坚定的气质"),
    ("强势", "沉稳有气场"), ("只认合同", "公事公办的克制气质"))
_NEUTRAL_EXPRESSION = ("表情中性自然，眉眼放松，不皱眉、不哭、"
                       "不做夸张表情，三视图与人脸近景表情一致")
# 剧情功能词：性格/功能列「；」后与含这些词的子句不进画面
_FUNCTION_WORDS = ("产品", "用上", "制作人", "布置", "结果", "打脸",
                   "洗脑", "执行人", "继承", "合同", "房产证", "剧情",
                   "功能", "第一个", "最终", "后来", "结局", "护母")
# 身份列只取气质相关职业/人群词，隐藏信息不剧透进画面
_HIDDEN_IDENTITY_WORDS = ("隐瞒", "隐藏", "秘密", "不知道", "继承人",
                          "真实身份", "卧底", "假扮")
_IDENTITY_VISUAL_WORDS = ("农村小学生", "小学生", "中学生", "大学生",
                          "工厂职工", "工厂普工", "普工", "工人", "职工",
                          "董事长助理", "助理", "农民", "教师", "老师",
                          "医生", "护士", "司机", "摊主", "店员", "服务员",
                          "保安", "快递员", "外卖员", "厨师", "老板娘",
                          "老板", "经理", "村干部", "退休老人", "老人")


def _personality_expression(personality: str) -> str:
    """性格/功能列 → 气质表情片段：取「；」前性格词并转神态描述，
    剧情功能（如第一个用上产品的人）不塞进画面。"""
    trait = re.split(r"[；;]", personality or "")[0]
    clauses = [c.strip() for c in re.split(r"[，,、]", trait)
               if c.strip()
               and not any(w in c for w in _FUNCTION_WORDS)]
    if not clauses:
        return ""
    expr = [v for k, v in _TRAIT_EXPRESSIONS
            if any(k in c for c in clauses)]
    # 原始性格词（如委屈痛苦）不进提示词，只留轻微气质
    return "气质：" + "、".join(dict.fromkeys(expr)) if expr else ""


def _identity_visual(identity: str) -> str:
    """身份列 → 气质片段：只留职业/人群词，隐藏身份不进画面。"""
    text = re.sub(r"[（(][^）)]*[）)]", "", identity or "")
    clauses = [c for c in re.split(r"[，,；;。]", text)
               if c and not any(w in c for w in _HIDDEN_IDENTITY_WORDS)]
    hits = [w for w in _IDENTITY_VISUAL_WORDS
            if any(w in c for c in clauses)]
    hits = [h for h in hits
            if not any(h != o and h in o for o in hits)]
    return "身份气质：" + "、".join(hits[:2]) if hits else ""


# 场景临时状态词：单场戏状态（淋雨/狼狈/受伤），不进人物图基础造型；
# 起球/洗得发白/脏球鞋/袖口常卷起/脸蛋冻得通红是长期生活质感，保留。
_TRANSIENT_STATE_WORDS = ("打湿", "淋湿", "淋雨", "雨渍", "湿透", "滴水",
                          "沾泥", "泥点", "哭花", "泪痕", "血迹", "散乱",
                          "苍白")
_TRANSIENT_STRIP = (r"雨水打湿[^，,；;、]*", r"打湿[^，,；;、]*",
                    r"衣角沾雨渍", r"沾雨渍", r"沾泥", r"泥点",
                    r"但发型略显散乱", r"发型略显散乱", r"略显散乱", r"散乱",
                    r"唇色苍白", r"脸色苍白", r"苍白", r"哭花了?妆",
                    r"泪痕", r"淋湿", r"湿透", r"还在滴水", r"滴水")


def _strip_transient_state(desc: str) -> tuple[str, list]:
    """造型文本剔除场景临时状态，返回（常态造型， 剔除项）。

    补生成人物表可能把段提示词的单场状态（雨水打湿裙摆、衣角沾
    雨渍、低马尾散乱、唇色苍白）写进造型列；人物图按常态生成，
    临时状态留给段提示词表达。礼服裙+工装外套这类真实搭配保留。
    """
    removed = []

    def _paren(m):
        if any(w in m.group(0) for w in _TRANSIENT_STATE_WORDS):
            removed.append(m.group(0).strip("（）()"))
            return ""
        return m.group(0)

    text = re.sub(r"[（(][^）)]*[）)]", _paren, desc or "")
    clauses = []
    for clause in re.split(r"[，,；;]", text):
        cleaned = clause.strip()
        for pat in _TRANSIENT_STRIP:
            m = re.search(pat, cleaned)
            if m:
                removed.append(m.group(0))
                cleaned = re.sub(pat, "", cleaned).strip(" ，,、；;+")
        if any(w in cleaned for w in _TRANSIENT_STATE_WORDS):
            removed.append(cleaned)
            continue
        if len(cleaned) >= 2:
            clauses.append(cleaned)
    return "，".join(clauses), removed


def character_table_prompt_part(info: dict, look_index: int = 0) -> tuple[str, str]:
    """人物表 → 人物图提示词片段 + 提醒。

    造型列完整进提示词（服装状态/配饰标志物/发型妆容）；多造型默认
    第一套，提醒里列出其他造型全文可在确认框切换；性格转表情气质、
    剧情功能不进画面；身份只取气质词、隐藏信息不剧透。"""
    bits = []
    if info.get("age"):
        age = str(info["age"])
        bits.append(age if "岁" in age else f"{age}岁")
    looks = info.get("looks") or []
    note = ""
    if looks:
        first = looks[min(max(look_index, 0), len(looks) - 1)]
        label = f"本套造型{first['label']}" if first.get("label") else "造型"
        desc = re.sub(r"[（(]造型为推断[^）)]*[）)]", "", first["desc"])
        desc, removed = _strip_transient_state(desc)
        bits.append(f"{label}：{desc.strip(' ，,；;')}")
        if removed:
            note = ("已剔除场景临时状态（"
                    + "、".join(dict.fromkeys(removed))
                    + "），人物图按常态造型生成；临时状态由段提示词表达。")
        if len(looks) > 1 and look_index == 0:
            others = "；".join(
                f"{x['label'] or f'造型{i + 2}'}："
                + _strip_transient_state(re.sub(
                    r"[（(]造型为推断[^）)]*[）)]", "", x["desc"]))[0]
                for i, x in enumerate(looks[1:]))
            note = (note + f"人物表含多套造型，本图默认用"
                    f"{first['label'] or '第一套'}；其他造型可切换"
                    f"（把提示词默认造型段替换为对应段）：{others}")
    ident = _identity_visual(info.get("identity") or "")
    if ident:
        bits.append(ident)
    expr = _personality_expression(info.get("personality") or "")
    if not expr and info.get("identity"):
        # 列表行人物表性格混在身份描述里：剔除关系/年龄/职业词后取性格
        rest = "，".join(
            c for c in re.split(r"[，,；;。]", info["identity"])
            if c and "岁" not in c
            and not any(w in c for w in _IDENTITY_VISUAL_WORDS)
            and not any(w in c for w in ("丈夫", "妻子", "之子", "之女",
                                         "好友", "女主", "男主", "配角")))
        expr = _personality_expression(rest)
    if expr:
        bits.append(expr)
    return "；".join(bits), note


# 造型提示词部件小助手（拆分4a随pd_script搬入，原在资产簇内）：
# _APPEAR_WORDS 外观词表、_clean_desc/_clauses 描述清洗分句。
_APPEAR_WORDS = ("岁", "身高", "身材", "高挑", "清瘦", "微胖", "头发", "发梢",
                 "发型", "长发", "短发", "马尾", "盘发", "刘海", "眼镜",
                 "口红", "妆", "耳环", "珍珠", "项链", "手表", "穿", "大衣",
                 "外套", "裙", "西装", "衬衫", "夹克", "毛衣", "棉袄",
                 "制服", "工装", "鞋", "围巾", "帽", "胡须", "领带",
                 "起球", "发白", "卫衣", "运动裤", "球鞋", "校服",
                 "书包", "工牌", "围裙", "袖套", "金链", "手机壳",
                 "素颜", "唇色", "耳钉", "公文包", "胡子", "针织衫",
                 "裤", "卷起", "冻得通红", "油腻")


def _clean_desc(text: str) -> str:
    """去掉台词引文与图号引用，只留画面描述。"""
    t = re.sub(r"[^，。；：:]{0,12}说\s*[:：]\s*[\"“][^\"”]*[\"”]", "", text or "")
    t = re.sub(r"[\"“][^\"”]*[\"”]", "", t)
    t = re.sub(r"(?:人物形象参考|场景参考|参考)?\s*(?:图|图片)\s*\d+"
               r"(?:\s*[（(][^）)]*[）)])?", "", t)
    return re.sub(r"\s+", " ", t).strip(" ，,；;。")


def _clauses(text: str) -> list[str]:
    return [c.strip() for c in re.split(r"[，。；;]", _clean_desc(text))
            if len(c.strip()) >= 3]


def _pending_character_table_task(p, ep: str):
    """已有补生成人物表 Muse 任务排队/生成中则复用，不重复建
    （生成中状态可见、防连点重复任务）。"""
    task_dir = p.root / "剧集" / ep / ".muse-tasks"
    if not task_dir.is_dir():
        return None
    for f in sorted(task_dir.glob("*.json"), reverse=True):
        try:
            t = json.loads(f.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001 坏任务文件跳过
            continue
        if t.get("mode") == "character_table" and \
                t.get("status") in ("pending", "claimed", "generating"):
            return t.get("task_id")
    return None


def generate_character_table(p, ep: str = "EP001", *, suite: str | None = None,
                             confirm: bool = False, preview: bool = False,
                             client=None) -> dict:
    """已有项目缺人物表时补生成：读现有①②③文档，产出独立
    剧集/<ep>/人物表.md（不覆盖剧本），④人物图提示词自动优先读它。
    Muse 套建 ¥0 队列任务巡检回写；付费套走文本模型
    DeepSeek-V4.1-Flash（火山方舟，按 token 计费），preview 只报价、
    confirm 才调用，不擅自自动跑付费。"""
    from .product_drama import extract_assets, load_segments  # 延迟import防循环：IO助手留product_drama（拆分4a）
    from . import nodes
    suite = nodes.effective_suite(p, ep, suite)
    ep_dir = p.root / "剧集" / ep
    docs = [(fname, ep_dir / fname) for fname in
            ("原剧本.md", "剧本.md", "视频提示词.md")
            if (ep_dir / fname).is_file()
            and (ep_dir / fname).stat().st_size > 0]
    if not docs:
        raise ValueError("还没有①原剧本/②剧本/③段提示词，"
                         "先生成或上传剧本，再补生成人物表")
    # 已有补生成文件也作输入：再次补生成时保留其中已补内容，
    # 不因只读剧本把上次补的造型丢掉（点了仍未补齐的防线）
    supplement = ep_dir / "人物表.md"
    if supplement.is_file() and supplement.stat().st_size > 0:
        docs.append(("人物表.md", supplement))
    parsed = load_segments(p.root, ep)
    from . import pd_looks as _looks_g
    asset_names = [((a.get("character") or "") + (a.get("look_tag") or ""))
                   or a["name"]
                   for a in extract_assets(parsed)
                   if a["kind"] == "character"]
    existing = load_character_table(p.root, ep)
    # 覆盖范围 = ④资产人物 + 现有表全部人物（非资产人物如未出场
    # 配角也一并补齐，补生成文件成为主来源后不丢行）
    names = list(dict.fromkeys(asset_names))
    _covered = {_looks_g.normalize_character_name(n)[0] for n in names}
    for info in {id(v): v for v in existing["characters"].values()}.values():
        nm = info.get("name") or ""
        if nm and nm not in _covered:
            names.append(nm)
            _covered.add(nm)
    gaps = character_table_gaps(
        existing["characters"],
        [_looks_g.normalize_character_name(n) for n in asset_names])
    _table_rows = {id(v): v
                   for v in existing["characters"].values()}.values()
    incomplete = list(dict.fromkeys(
        gaps["incomplete_characters"]
        + [r["name"] for r in _table_rows
           if not str(r.get("age") or "").strip()
           or not str(r.get("look") or "").strip()]))
    stale_note = ("补齐后④人物图提示词带新年龄/造型，已生成的人物图"
                  "可能标过期、需重新生成（生图费用另计，不自动重生）")
    instruction = (
        "根据现有剧本文档补生成人物表，只输出 Markdown 人物表，"
        "不要解释、不要代码围栏。\n"
        + CHARACTER_TABLE_RULE + "\n"
        + ("必须覆盖这些人物及造型（④设定图清单，人名与清单一致、"
           "不要只写括号别名；每套造型在造型列用标签分开写，如"
           "前期（场景）：…；换装后（场景）：…）："
           + "、".join(dict.fromkeys(names)) + "\n" if names else "")
        + ("重点补齐缺年龄/造型的人物：" + "、".join(incomplete)
           + "（已有表格的身份/性格/功能逐字保留、已写明的年龄/"
             "造型不改写，只补缺失的年龄与造型）\n" if incomplete else "")
        + "已有文档写明的年龄/身份/隐藏信息/外貌逐字保留；文档没写明"
          "的造型按人物身份、年龄与剧情合理推断（服装状态/发型/妆容/"
          "配饰标志物齐全，禁止「普通服装」等空话），不编造与剧本矛盾"
          "的设定；同一造型服装必须多段交叉验证：多段描述一致才写为"
          "常态，段间不一致时以出现频次高/首现为准，不把单段场景细节"
          "（淋雨打湿、沾雨渍、头发散乱、唇色苍白、临时披外套等临时"
          "状态）当常态写进造型列；只有段提示词、没有剧本时尤其注意，"
          "段里多是单场状态。推断的人物在表格下方另起一行标注「推断"
          "说明：<人名>造型为推断，可改」，并逐项写明具体存疑点（如"
          "礼服裙+工装外套是否为常态搭配存疑、发型鞋款为推断）；同一"
          "人物全片造型一致，有造型变化分前期/后期并标注场景。\n"
        + "输入文档：" + "、".join(f"剧集/{ep}/{f}" for f, _ in docs))
    if preview:
        return {"preview": True, "suite": suite,
                "model": "Muse 队列" if suite == "muse"
                         else "DeepSeek-V4.1-Flash（火山方舟）",
                "estimated_cost": 0 if suite == "muse" else None,
                "cost_note": "Muse 套 ¥0，巡检生成回写人物表.md"
                             if suite == "muse" else
                             "付费文本模型按 token 计费（输入约¥1/百万、"
                             "输出约¥4/百万，闲时），一份人物表预计"
                             "几分钱；确认后才调用",
                "characters": list(dict.fromkeys(names)),
                "incomplete_characters": incomplete,
                "missing_characters": gaps["missing_characters"],
                "missing_look_entries": gaps["missing_look_entries"],
                "needs_supplement": bool(gaps["needs_supplement"]
                                         or incomplete),
                "stale_note": stale_note,
                "existing_sources": existing["sources"],
                "target": f"剧集/{ep}/人物表.md"}
    target = ep_dir / "人物表.md"
    if suite == "muse":
        pending = _pending_character_table_task(p, ep)
        if pending:
            return {"suite": "muse", "status": "muse_task",
                    "task_id": pending, "deduped": True,
                    "target": f"剧集/{ep}/人物表.md",
                    "note": "已有补生成人物表 Muse 任务在排队/生成中，"
                            "不重复建；巡检回写后刷新④查看"}
        task_id = f"MT-{datetime.now():%Y%m%d}-{uuid.uuid4().hex[:6]}"
        manifest = {
            "task_id": task_id, "suite": "muse", "kind": "text",
            "mode": "character_table", "project": p.root.name,
            "episode": ep,
            "node": {"type": "character_table", "id": "人物表",
                     "label": "补生成人物表"},
            "asset": None, "prompt": instruction, "negative_prompt": "",
            "params": {"character_table": True,
                       "incomplete_characters": incomplete,
                       "missing_look_entries":
                           gaps["missing_look_entries"]},
            "inputs": [{"path": f"剧集/{ep}/{f}", "role": "script",
                        "label": f} for f, _ in docs],
            "references": [],
            "dialogue_voice": True, "chain_prev": "", "blocked_by": "",
            "stale": False, "history": [],
            "target": {"path": f"剧集/{ep}/人物表.md", "version": 1},
            "status": "pending",
            "created_at": datetime.now(timezone.utc).astimezone()
                            .isoformat(timespec="seconds"),
            "result": None}
        task_dir = ep_dir / ".muse-tasks"
        task_dir.mkdir(parents=True, exist_ok=True)
        (task_dir / f"{task_id}.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8")
        return {"suite": "muse", "status": "muse_task",
                "task_id": task_id, "target": f"剧集/{ep}/人物表.md"}
    if not confirm:
        raise ValueError("付费文本生成人物表需 confirm=true（计费闸门）；"
                         "先 preview 看模型与费用口径")
    if client is None:
        from .config import settings
        from .llm import LLMClient
        client = LLMClient.from_settings(settings)
    material = []
    for fname, f in docs:
        material.append(f"# {fname}\n"
                        + f.read_text(encoding="utf-8",
                                      errors="replace")[:30000])
    try:
        client.cost_context = (p.root.name, ep, "character-table")
    except Exception:  # noqa: BLE001
        pass
    reply = client.chat(
        [{"role": "system", "content": "你是短剧编剧，只输出人物表。"},
         {"role": "user", "content": instruction + "\n\n"
          + "\n\n".join(material)}], tools=[])
    text = (reply.text or "").strip()
    text = re.sub(r"^```(?:markdown|md)?\s*|\s*```$", "", text).strip()
    if not parse_character_table(text):
        raise ValueError("文本模型返回的人物表无法解析，未写入；请重试")
    if target.is_file():
        hist = ep_dir / "历史"
        hist.mkdir(parents=True, exist_ok=True)
        n = len(list(hist.glob("人物表_v*.md"))) + 1
        shutil.copyfile(target, hist / f"人物表_v{n}.md")
    if not text.startswith("#"):
        text = "# 人物表\n\n" + text
    target.write_text(text + "\n", encoding="utf-8")
    parsed_table = parse_character_table(text)
    from . import pd_looks as _looks4
    missing_chars, missing_looks, missing_fields = [], [], []
    for raw_name in dict.fromkeys(names):
        base, tag = _looks4.normalize_character_name(raw_name)
        info = _looks4.character_info(parsed_table, base)
        if not info:
            if base and base not in missing_chars:
                missing_chars.append(base)
            continue
        lack = [x for x, empty in
                (("年龄", not str(info.get("age") or "").strip()),
                 ("造型", not str(info.get("look") or "").strip()))
                if empty]
        if lack and f"{base}缺{'/'.join(lack)}" not in missing_fields:
            missing_fields.append(f"{base}缺{'/'.join(lack)}")
        if tag and str(info.get("look") or "").strip() and tag not in {
                _looks4.look_tag(x.get("label") or "")
                for x in info.get("looks") or []}:
            missing_looks.append(f"{base}{tag}")
    warning = ""
    if missing_chars or missing_looks or missing_fields:
        warning = ("补生成人物表覆盖不全："
                   + ("缺人物 " + "、".join(missing_chars) + "；"
                      if missing_chars else "")
                   + ("缺造型条目 " + "、".join(missing_looks) + "；"
                      if missing_looks else "")
                   + ("、".join(missing_fields) + "；"
                      if missing_fields else "")
                   + "④仍会报缺，请再点补生成或手动编辑人物表补齐")
    return {"suite": "api", "status": "generated",
            "model": getattr(client, "used_label", ""),
            "usage": getattr(reply, "usage", {}),
            "target": f"剧集/{ep}/人物表.md",
            "characters": sorted({v.get("name") or k
                                   for k, v in parsed_table.items()}),
            "missing_characters": missing_chars,
            "missing_looks": missing_looks,
            "missing_fields": missing_fields,
            "stale_note": stale_note,
            "warning": warning}
