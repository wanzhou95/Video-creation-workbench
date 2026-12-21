"""商品短剧重构③：参考视频解析（ffprobe/抽帧/解析文档落盘）。"""
import json
import subprocess
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import pd_script


def _fake_runner(cmd, timeout=600):
    joined = " ".join(cmd)
    if "ffprobe" in cmd[0]:
        out = json.dumps({"format": {"duration": "802.5"}, "streams": [
            {"codec_type": "video", "width": 1280, "height": 720},
            {"codec_type": "audio"}]})
        return subprocess.CompletedProcess(cmd, 0, out, "")
    if "scene" in joined:
        pat = Path(cmd[-1])
        for i in range(1, 13):
            (pat.parent / f"f_{i:04d}.jpg").write_bytes(b"\xff\xd8fake")
        return subprocess.CompletedProcess(cmd, 0, "", "")
    if cmd[-1].endswith(".wav"):
        Path(cmd[-1]).write_bytes(b"RIFFfake")
        return subprocess.CompletedProcess(cmd, 0, "", "")
    return subprocess.CompletedProcess(cmd, 0, "", "")


def test_analyze_reference_video(tmp_path):
    root = tmp_path / "proj"
    (root / "输入" / "参考视频").mkdir(parents=True)
    (root / "输入" / "参考视频" / "ref.mp4").write_bytes(b"fake")
    res = pd_script.analyze_reference_video(root, "输入/参考视频/ref.mp4",
                                     runner=_fake_runner)
    assert res["duration"] == 802.5
    assert len(res["frames"]) == 12
    assert res["audio"].endswith("音频.wav")
    md = (root / "输入" / "参考视频" / "解析.md").read_text(encoding="utf-8")
    assert "802.5" in md and "关键帧" in md
    saved = json.loads((root / "输入" / "参考视频" / "解析.json")
                       .read_text(encoding="utf-8"))
    assert saved["duration"] == 802.5


def test_probe_rejects_bad_file(tmp_path):
    def bad(cmd, timeout=600):
        return subprocess.CompletedProcess(cmd, 1, "", "Invalid data")
    try:
        pd_script.probe_video(tmp_path / "x.mp4", runner=bad)
        assert False, "应抛 ValueError"
    except ValueError:
        pass
