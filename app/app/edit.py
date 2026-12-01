"""剪辑（M0-0.6）：把已生产的镜头 mp4 按分镜顺序拼成一集成片。

M0 只做「拼一刀」：concat demuxer + 流复制（零转码、零画质损失、秒级完成），
产物落在 剧集/<EP>/制作成果/成片/<EP>.mp4。剪多余首尾（剪辑单.md）、字幕烧录、
响度统一是 vendor edit_tool.py 的完整职责（M1-1.10 再接）。
前置校验：所有镜头必须已出片，且编码/宽高一致（流复制拼接不允许混合参数）。
"""
from __future__ import annotations

import json
import shutil
import subprocess
import uuid
from pathlib import Path

from .config import settings
from .media import MediaError, parse_shots
from .project import Project

_FF_TIMEOUT = 600     # 流复制拼接秒级可完；超时视为异常
_PROBE_TIMEOUT = 60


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
        [_exe("ffprobe"), "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=codec_name,width,height:format=duration",
         "-of", "json", str(path)],
        capture_output=True, text=True, timeout=_PROBE_TIMEOUT,
        encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise MediaError(f"ffprobe 失败 {path.name}: {r.stderr.strip()[-200:]}")
    try:
        data = json.loads(r.stdout or "{}")
        st = (data.get("streams") or [{}])[0]
        dur = float((data.get("format") or {}).get("duration") or 0)
    except (json.JSONDecodeError, ValueError):
        st, dur = {}, 0.0
    if not st or not dur:
        raise MediaError(f"{path.name} 读不出视频信息（可能已损坏或不是 mp4）")
    return {"duration": dur, "codec": st.get("codec_name"),
            "width": st.get("width"), "height": st.get("height")}


def edit_preview(project: Project, ep: str = "EP001") -> dict:
    """拼接预览（只读）：分镜顺序 × 镜头 mp4 现状，缺哪几镜一目了然。不写任何文件。"""
    plans = parse_shots(project.ep_dir(ep))
    base = project.ep_dir(ep) / "制作成果"
    clips = []
    for pl in plans:
        f = base / "视频" / f"{pl.shot}.mp4"
        clip = {"shot": pl.shot, "title": pl.title, "seconds": pl.duration,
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
    """拼集成片：齐全性 → 参数一致性 → concat 流复制 → 时长复核 → 原子落盘。"""
    pv = edit_preview(project, ep)
    if pv["missing"]:
        raise MediaError(f"还有 {len(pv['missing'])} 镜未出片：{'、'.join(pv['missing'])}（先生产齐再拼接）")
    clips = pv["clips"]
    params = {(c["video"]["codec"], c["video"]["width"], c["video"]["height"]) for c in clips}
    if len(params) > 1:
        detail = "、".join(f"{c['shot']}={c['video']['width']}x{c['video']['height']}/{c['video']['codec']}"
                           for c in clips)
        raise MediaError(f"镜头编码/宽高不一致，流复制拼接会花屏：{detail}（请用同一分辨率重新生产）")

    tmp = settings.app_data_dir / "tmp" / f"concat-{uuid.uuid4().hex[:8]}"
    tmp.mkdir(parents=True, exist_ok=True)
    try:
        # concat 清单：绝对路径需 -safe 0；单引号包裹（路径不含单引号，项目目录已受控）
        lst = tmp / "list.txt"
        lines = []
        for c in clips:
            src = project.ep_dir(ep) / "制作成果" / "视频" / f"{c['shot']}.mp4"
            lines.append(f"file '{src.as_posix()}'")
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

        # 复核：成片时长应与各镜之和一致（浮点/封装误差容许 0.5s），不一致宁可报错也不交残片
        expect = sum(c["actual_seconds"] for c in clips)
        total = _probe(staging)["duration"]
        if abs(total - expect) > 0.5:
            raise MediaError(f"成片时长 {total:.2f}s 与镜头之和 {expect:.2f}s 偏差过大，结果不可信")

        final = project.ep_dir(ep) / "制作成果" / "成片" / f"{ep}.mp4"
        final.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(staging), str(final))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return {"output": str(final), "seconds": round(total, 2),
            "size": final.stat().st_size, "clips": [c["shot"] for c in clips]}
