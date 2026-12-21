"""本地转写 SenseVoice：标签解析、台词格式化、未装明示、解析落盘。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import pd_script
from app import transcribe as tr


def test_parse_tags():
    out = tr.parse_sensevoice_text("<|zh|><|ANGRY|><|Speech|><|withitn|>你到底把钱藏哪了？")
    assert out == {"text": "你到底把钱藏哪了？", "lang": "普通话",
                   "emotion": "愤怒", "event": ""}
    out2 = tr.parse_sensevoice_text("<|yue|><|NEUTRAL|><|BGM|><|withitn|>唔好走")
    assert out2["lang"] == "粤语" and out2["event"] == "背景音乐"
    assert tr.parse_sensevoice_text("纯文本")["text"] == "纯文本"


def test_format_transcript():
    text = tr.format_transcript([
        {"start": 3.2, "end": 8.0, "text": "你把钱藏哪了？",
         "emotion": "愤怒", "event": "", "lang": "普通话"},
        {"start": 65, "end": 70, "text": "我没拿。", "emotion": "",
         "event": "", "lang": "普通话"}])
    assert text.splitlines()[0] == "[00:03-00:08]（愤怒） 你把钱藏哪了？"
    assert text.splitlines()[1] == "[01:05-01:10] 我没拿。"


def test_status_shape():
    st = tr.status()
    assert set(st) >= {"ready", "package", "model", "vad", "installing"}
    assert isinstance(st["ready"], bool)


def test_write_reference_outputs(tmp_path):
    root = tmp_path / "proj"
    (root / "输入" / "参考视频").mkdir(parents=True)
    result = {"file": "输入/参考视频/ref.mp4", "duration": 100.0,
              "width": 720, "height": 1280,
              "frames": ["输入/参考视频/关键帧/f_0001.jpg"],
              "frame_timestamps": [0.0], "frame_timestamps_approx": False,
              "audio": "输入/参考视频/音频.wav",
              "transcript": "[00:03-00:08] 你把钱藏哪了？",
              "transcript_note": "SenseVoice 本地转写 1 句",
              "transcript_segments": [{"start": 3, "end": 8,
                                       "text": "你把钱藏哪了？",
                                       "emotion": "愤怒", "event": "",
                                       "lang": "普通话"}],
              "transcript_edited": False}
    pd_script._write_reference_outputs(root, result)
    d = root / "输入" / "参考视频"
    assert (d / "转写台词.txt").read_text(encoding="utf-8").startswith("[00:03")
    timeline = (d / "时间轴.md").read_text(encoding="utf-8")
    assert "画面帧 f_0001.jpg" in timeline and "台词（愤怒）：你把钱藏哪了？" in timeline
    assert json.loads((d / "解析.json").read_text(encoding="utf-8"))["transcript"]
    # 台词来源优先级：用户修订 > 转写
    text, source = pd_script.reference_transcript_text(root, result)
    assert source == "SenseVoice 本地转写"
    (d / "转写台词.txt").write_text("[00:03] 修订台词", encoding="utf-8")
    result["transcript_edited"] = True
    text, source = pd_script.reference_transcript_text(root, result)
    assert text == "[00:03] 修订台词" and source == "用户修订转写台词"
