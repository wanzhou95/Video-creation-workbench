"""拼接归一化：各镜宽高/方向不一致（Muse 画幅跟随首帧照片）时自动转码到项目画幅，
不再报「流复制拼接会花屏」让用户重新生产。tmp 小视频，不计费；无 ffmpeg 时 skip。"""
import json, subprocess, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from app import edit
from app.project import Project

BOARD = """# 分镜
## SHOT-EP001-01 · 竖版镜
- 时长：1
- 起点：坡道
- 动作：缓推
- 终点：海湾
### 首帧提示词
> slope
## SHOT-EP001-02 · 横版镜
- 时长：1
- 起点：露台
- 动作：横移
- 终点：远山
### 首帧提示词
> terrace
"""

pytestmark = pytest.mark.skipif(not edit.has_ffmpeg(), reason="无 ffmpeg")


def _make_clip(path: Path, size: str, with_audio: bool):
    cmd = [edit._exe("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error",
           "-f", "lavfi", "-i", f"testsrc=size={size}:rate=24:duration=1"]
    if with_audio:
        cmd += ["-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=1",
                "-map", "0:v", "-map", "1:a", "-c:a", "aac"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-shortest", str(path)]
    subprocess.run(cmd, check=True, capture_output=True, timeout=120)


@pytest.fixture()
def proj(tmp_path, monkeypatch):
    root = tmp_path / "demo"
    (root / "剧集" / "EP001" / "制作成果" / "视频").mkdir(parents=True)
    (root / "short-drama.json").write_text(json.dumps(
        {"title": "demo", "format": {"aspect_ratio": "16:9"}}), encoding="utf-8")
    (root / "剧集" / "EP001" / "分镜.md").write_text(BOARD, encoding="utf-8")
    from app.config import settings
    monkeypatch.setattr(settings, "app_data_dir", tmp_path / "data")
    monkeypatch.setattr(settings, "projects_root", tmp_path)
    return Project(root)


def test_target_size():
    assert edit._target_size("16:9") == (1280, 720)
    assert edit._target_size("9:16") == (720, 1280)
    assert edit._target_size("1:1") == (1280, 1280)
    assert edit._target_size("bad") == (720, 1280)


def test_needs_normalize_logic():
    def clip(w, h, fps=24, audio=True, sr=48000, codec="h264"):
        return {"video": {"codec": codec, "width": w, "height": h, "fps": fps,
                          "has_audio": audio, "sample_rate": sr}}
    assert not edit._needs_normalize([clip(1280, 720), clip(1280, 720)], (1280, 720))
    assert edit._needs_normalize([clip(832, 1104), clip(1104, 832)], (1280, 720))
    assert edit._needs_normalize([clip(832, 1104), clip(832, 1104)], (1280, 720))  # 画幅不符
    assert edit._needs_normalize([clip(1280, 720, audio=False), clip(1280, 720)], (1280, 720))


def test_concat_normalizes_mixed_orientation(proj):
    vdir = proj.ep_dir("EP001") / "制作成果" / "视频"
    _make_clip(vdir / "SHOT-EP001-01.mp4", "240x320", with_audio=True)   # 竖版+音频
    _make_clip(vdir / "SHOT-EP001-02.mp4", "320x240", with_audio=False)  # 横版无音频
    result = edit.edit_render(proj, "EP001")
    assert result["mode"] == "concat-normalize"
    assert result["normalized"] is True
    assert result["target_size"] == "1280x720"
    info = edit._probe(Path(result["output"]))
    assert (info["width"], info["height"], info["codec"]) == (1280, 720, "h264")
    assert info["has_audio"] and info["sample_rate"] == 48000
    assert abs(info["duration"] - 2.0) < 0.6


def test_video_task_carries_aspect_instruction(proj):
    from app import nodes
    task = nodes._create_muse_task(
        proj, ep="EP001", kind="video", mode="text_to_video", prompt="海湾空镜",
        node_type="segment", node_id="1-1", label="EP001 1-1",
        params={"duration": 5}, references=[], category="", name="",
        character="", look="")["task"]
    assert task["params"]["ratio"] == "16:9"
    assert task["aspect_ratio"] == "16:9"
    assert "画幅硬约束" in task["generation_instruction"]
    assert "16:9" in task["prompt"]


def _make_image(path: Path, size, color=(200, 30, 30)):
    from PIL import Image
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)


def test_first_frame_pad_blur_portrait_to_16x9(proj):
    """竖图登记照 + 16:9 项目 → 建任务时首帧预处理为 16:9，原图完整保留在中间。"""
    from PIL import Image
    from app import media, nodes
    src = proj.root / "输入" / "实景" / "portrait.jpg"
    _make_image(src, (360, 640))
    task = nodes._create_muse_task(
        proj, ep="EP001", kind="video", mode="first_frame", prompt="海湾空镜",
        node_type="segment", node_id="1-1", label="EP001 1-1",
        params={"duration": 5, "ratio": "16:9"},
        references=[{"path": "输入/实景/portrait.jpg", "role": "first_frame",
                     "ref": "REF-SCENE-01", "name": "坡道"}],
        category="", name="", character="", look="")["task"]
    ref = task["references"][0]
    assert ref["source_path"] == "输入/实景/portrait.jpg"
    assert ref["aspect_fit"] == "pad_blur"
    assert "制作成果/首帧" in ref["path"] and "16x9" in ref["path"]
    fitted = proj.root / ref["path"]
    with Image.open(fitted) as im:
        assert abs(im.width / im.height - 16 / 9) < 0.01
        # 原图完整居中：中心像素仍为原图红色（未裁切/未拉伸变形到中心外）
        r, g, b = im.convert("RGB").getpixel((im.width // 2, im.height // 2))
        assert r > 150 and g < 90 and b < 90
    assert task["aspect_ratio"] == "16:9"
    assert media.fit_image_to_aspect(src, "9:16", proj.root / "x.jpg") is None


def test_first_frame_matching_aspect_untouched(proj):
    """横图与项目画幅一致 → 不生成新图，references 仍指原图。"""
    from app import nodes
    src = proj.root / "输入" / "实景" / "wide.jpg"
    _make_image(src, (1280, 720))
    task = nodes._create_muse_task(
        proj, ep="EP001", kind="video", mode="first_frame", prompt="海湾空镜",
        node_type="segment", node_id="1-2", label="EP001 1-2",
        params={"duration": 5, "ratio": "16:9"},
        references=[{"path": "输入/实景/wide.jpg", "role": "first_frame"}],
        category="", name="", character="", look="")["task"]
    ref = task["references"][0]
    assert ref["path"] == "输入/实景/wide.jpg"
    assert "source_path" not in ref
    assert not (proj.ep_dir("EP001") / "制作成果" / "首帧").exists()
