"""剪辑（M0-0.6 + M1-1.10）：
  - edit_preview: 只读预览（分镜顺序 × 镜头 mp4 现状）
  - edit_render: 优先 vendor edit_tool.py 的剪辑单.md 分支（字幕烧录 / loudnorm 响度 / 剪多余首尾），
                 没有剪辑单.md 时 fallback 到 M0-0.6 的 concat 流复制（零转码零损失）。
vendor 路径：parse_cut_list → render(burn_subtitles=True, delivery.loudness_lufs=-16, frame_size=9:16 等)
产物统一落在 剧集/<EP>/制作成果/成片/<EP>.mp4。
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

from .config import settings
from .media import MediaError, parse_shots
from .project import Project

_FF_TIMEOUT = 600
_PROBE_TIMEOUT = 60
_VENDOR_EDIT = settings.skills_root / "short-drama-edit" / "scripts" / "edit_tool.py"


def _exe(name: str) -> str:
    """ffmpeg/ffprobe 可执行文件：FFMPEG_DIR 优先（.env 指定），否则取 PATH。"""
    d = settings.ffmpeg_dir
    if str(d) and str(d) != ".":
        for suffix in (".exe", ""):                # Windows 优先 .exe，Linux 无后缀
            p = d / f"{name}{suffix}"
            if p.is_file():
                return str(p)
    found = shutil.which(name)
    if found:
        return found
    raise MediaError(f"找不到 {name}：请安装 ffmpeg 并配置 FFMPEG_DIR 或 PATH")


def has_ffmpeg() -> bool:
    try:
        _exe("ffmpeg")
        _exe("ffprobe")
        return True
    except MediaError:
        return False


def _probe(path: Path) -> dict:
    """ffprobe 单个 mp4：时长/编码/宽高。读不出 = 文件损坏，禁止进拼接。"""
    r = subprocess.run(
        [_exe("ffprobe"), "-v", "error",
         "-show_entries",
         "stream=codec_type,codec_name,width,height,avg_frame_rate,sample_rate,channels"
         ":format=duration",
         "-of", "json", str(path)],
        capture_output=True, text=True, timeout=_PROBE_TIMEOUT,
        encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise MediaError(f"ffprobe 失败 {path.name}: {r.stderr.strip()[-200:]}")
    try:
        data = json.loads(r.stdout or "{}")
        streams = data.get("streams") or []
        st = next((x for x in streams if x.get("codec_type") == "video"), {})
        au = next((x for x in streams if x.get("codec_type") == "audio"), None)
        dur = float((data.get("format") or {}).get("duration") or 0)
        fps = 0.0
        num, _, den = str(st.get("avg_frame_rate") or "0/1").partition("/")
        if float(den or 1):
            fps = float(num) / float(den or 1)
    except (json.JSONDecodeError, ValueError, ZeroDivisionError):
        st, au, dur, fps = {}, None, 0.0, 0.0
    if not st or not dur:
        raise MediaError(f"{path.name} 读不出视频信息（可能已损坏或不是 mp4）")
    return {"duration": dur, "codec": st.get("codec_name"),
            "width": st.get("width"), "height": st.get("height"),
            "fps": round(fps, 3), "has_audio": au is not None,
            "audio_codec": (au or {}).get("codec_name"),
            "sample_rate": int((au or {}).get("sample_rate") or 0)}


def edit_preview(project: Project, ep: str = "EP001") -> dict:
    """拼接预览（只读）：分镜顺序 × 镜头 mp4 现状，缺哪几镜一目了然。不写任何文件。"""
    plans = parse_shots(project.ep_dir(ep))
    base = project.ep_dir(ep) / "制作成果"
    clips = []
    from . import nodes as _nodes
    for pl in plans:
        f = _nodes.selected_clip_path(project, ep, pl.shot) or base / "视频" / f"{pl.shot}.mp4"
        clip = {"shot": pl.shot, "title": pl.title, "seconds": pl.duration,
                "path": f.relative_to(project.root).as_posix() if f.is_relative_to(project.root) else str(f),
                "selected_version": f.name if "视频" in f.parts and f.name.startswith("v") else None,
                "exists": f.is_file(), "size": f.stat().st_size if f.is_file() else 0}
        if f.is_file():
            try:
                info = _probe(f)
                clip.update(actual_seconds=round(info["duration"], 2), video=info)
            except MediaError as e:
                clip["exists"] = False
                clip["broken"] = str(e)
        clips.append(clip)
    ok = [c for c in clips if c["exists"]]
    return {
        "output": str(base / "成片" / f"{ep}.mp4"),
        "clips": clips,
        "clip_count": len(ok),
        "total_seconds": round(sum(c["actual_seconds"] for c in ok), 2),
        "missing": [c["shot"] for c in clips if not c["exists"]],
        "ready": bool(clips) and all(c["exists"] for c in clips),
        "ffmpeg_available": has_ffmpeg(),
    }


def edit_render(project: Project, ep: str = "EP001") -> dict:
    """拼集成片：有剪辑单.md → vendor edit_tool.py（字幕烧录 + loudnorm + 剪首尾）；
    没有剪辑单.md → concat 流复制 fallback（零转码零损失）。"""
    pv = edit_preview(project, ep)
    if pv["missing"]:
        raise MediaError(f"还有 {len(pv['missing'])} 镜未出片：{'、'.join(pv['missing'])}（先生产齐再拼接）")

    ep_dir = project.ep_dir(ep)
    cuts_md = ep_dir / "剪辑单.md"

    # vendor 路径：有剪辑单 且 vendor 模块可 import
    if cuts_md.exists() and _VENDOR_EDIT.exists():
        return _vendor_render(project, ep, cuts_md)
    # fallback：M0-0.6 concat 流复制
    return _concat_render(project, ep, pv)


def _vendor_render(project: Project, ep: str, cuts_md: Path) -> dict:
    """薄适配 vendor edit_tool.py：
    1) parse_cut_list(剪辑单.md) → (Delivery, list[Cut], unused)
    2) edit_tool.render(episode=剧集目录, project_root, cuts, delivery, burn_subtitles=True)
    vendor 自带 ffmpeg 字幕烧录 + loudnorm + 剪多余首尾 + 参数一致性校验。
    """
    sys.path.insert(0, str(_VENDOR_EDIT.parent))
    try:
        import edit_tool  # type: ignore
    except Exception as e:  # noqa: BLE001
        raise MediaError(f"vendor edit_tool.py 导入失败：{e}（请先 clone drama-skills）")

    delivery, cuts, unused = edit_tool.parse_cut_list(cuts_md)
    # 补默认：民宿 9:16 / 目标 LUFS -16 / 烧字幕
    if not delivery.burn_subtitles:
        delivery.burn_subtitles = True
    if delivery.loudness_lufs is None:
        delivery.loudness_lufs = -16.0
    cfg = json.loads(project.config_path.read_text(encoding="utf-8"))
    fmt = cfg.get("format", {})
    aspect = fmt.get("aspect_ratio", "9:16")
    if delivery.frame_size is None:
        delivery.frame_size = aspect

    ep_dir = project.ep_dir(ep)
    result = edit_tool.render(
        episode=ep_dir,
        project_root=project.root,
        cuts=cuts,
        delivery=delivery,
        burn_subtitles=delivery.burn_subtitles,
        renderer="ffmpeg",
    )
    output_path = Path(result.get("output") or ep_dir / "制作成果" / "成片" / f"{ep}.mp4")
    if not output_path.is_file():
        raise MediaError(f"vendor render 完成但没找到成片：{output_path}")

    # 复核时长
    info = _probe(output_path)
    return {"output": str(output_path), "seconds": round(info["duration"], 2),
            "size": output_path.stat().st_size, "mode": "vendor",
            "delivery": {"loudness_lufs": delivery.loudness_lufs, "burn_subtitles": delivery.burn_subtitles},
            "cuts_count": len(cuts), "unused_notes": unused}


def _target_size(aspect: str) -> tuple[int, int]:
    """项目画幅 → 拼接目标分辨率（长边 1280，偶数尺寸）。16:9→1280x720，9:16→720x1280。"""
    try:
        a, b = (float(x) for x in str(aspect).split(":"))
        if a <= 0 or b <= 0:
            raise ValueError
    except (ValueError, AttributeError):
        a, b = 9.0, 16.0
    long_side = 1280
    if a >= b:
        w, h = long_side, round(long_side * b / a)
    else:
        w, h = round(long_side * a / b), long_side
    return max(2, w - w % 2), max(2, h - h % 2)


def _project_aspect(project: Project) -> str:
    try:
        cfg = json.loads(project.config_path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return "9:16"
    return (cfg.get("format") or {}).get("aspect_ratio") or "9:16"


def _needs_normalize(clips: list[dict], target: tuple[int, int]) -> bool:
    """流复制快路径条件：各镜编码/宽高/fps/音频一致，且画幅与项目画幅一致。
    Muse 生成画幅跟随首帧照片方向（登记照片有竖有横），不一致时必须转码归一化，
    不能再让用户同一分辨率重新生产。"""
    params = {(c["video"]["codec"], c["video"]["width"], c["video"]["height"],
               round(c["video"].get("fps") or 0), c["video"].get("has_audio"),
               c["video"].get("sample_rate")) for c in clips}
    if len(params) > 1:
        return True
    v = clips[0]["video"]
    if v["codec"] != "h264" or not v["width"] or not v["height"]:
        return True
    want = target[0] / target[1]
    return abs(v["width"] / v["height"] - want) / want > 0.02


def _normalize_clip(src: Path, dst: Path, w: int, h: int, has_audio: bool) -> None:
    """单镜转码归一化：等比缩放 + 黑边填充到目标画幅（保内容不裁切），
    统一 30fps / h264 / yuv420p / AAC 48kHz 双声道；无音轨补静音。"""
    vf = (f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
          f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,fps=30,format=yuv420p")
    cmd = [_exe("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error", "-i", str(src)]
    if has_audio:
        cmd += ["-map", "0:v:0", "-map", "0:a:0"]
    else:
        cmd += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
                "-map", "0:v:0", "-map", "1:a:0", "-shortest"]
    cmd += ["-vf", vf, "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", str(dst)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=_FF_TIMEOUT,
                       encoding="utf-8", errors="replace")
    if r.returncode != 0 or not dst.is_file():
        raise MediaError(f"ffmpeg 归一化失败 {src.name}: {r.stderr.strip()[-300:]}")


def _concat_render(project: Project, ep: str, pv: dict) -> dict:
    """fallback（剪辑单.md 没写时走这里）：参数一致走 concat 流复制快路径；
    编码/宽高/fps/音频不一致或画幅与项目不符时，先逐镜转码归一化到项目画幅再拼接。"""
    clips = pv["clips"]
    aspect = _project_aspect(project)
    target = _target_size(aspect)
    normalize = _needs_normalize(clips, target)

    tmp = settings.app_data_dir / "tmp" / f"concat-{uuid.uuid4().hex[:8]}"
    tmp.mkdir(parents=True, exist_ok=True)
    try:
        lines = []
        for i, c in enumerate(clips):
            src = project.root / c["path"] if c.get("path") else project.ep_dir(ep) / "制作成果" / "视频" / f"{c['shot']}.mp4"
            if normalize:
                dst = tmp / f"norm-{i:03d}.mp4"
                _normalize_clip(src, dst, target[0], target[1],
                                bool(c["video"].get("has_audio")))
                src = dst
            lines.append(f"file '{src.as_posix()}'")
        lst = tmp / "list.txt"
        lst.write_text("\n".join(lines) + "\n", encoding="utf-8")
        staging = tmp / f"{ep}.mp4"
        r = subprocess.run(
            [_exe("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error",
             "-f", "concat", "-safe", "0", "-i", str(lst),
             "-c", "copy", "-movflags", "+faststart", str(staging)],
            capture_output=True, text=True, timeout=_FF_TIMEOUT,
            encoding="utf-8", errors="replace")
        if r.returncode != 0:
            raise MediaError(f"ffmpeg 拼接失败: {r.stderr.strip()[-300:]}")

        expect = sum(c["actual_seconds"] for c in clips)
        total = _probe(staging)["duration"]
        if abs(total - expect) > (1.0 if normalize else 0.5):
            raise MediaError(f"成片时长 {total:.2f}s 与镜头之和 {expect:.2f}s 偏差过大，结果不可信")

        final = project.ep_dir(ep) / "制作成果" / "成片" / f"{ep}.mp4"
        final.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(staging), str(final))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return {"output": str(final), "seconds": round(total, 2),
            "size": final.stat().st_size,
            "mode": "concat-normalize" if normalize else "concat",
            "normalized": normalize, "aspect": aspect,
            "target_size": f"{target[0]}x{target[1]}",
            "clips": [c["shot"] for c in clips]}
