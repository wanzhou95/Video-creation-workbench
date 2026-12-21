"""①付费套真参考：关键帧全发+台词同发 DeepSeek、确认框口径、兜底降级。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import llm as llm_mod
from app import pd_script
from app.llm import LLMClient, Reply
from app.tests._adapter_src import adapter_source

# 最小合法 JPEG（1x1），PIL 能打开
_JPEG = bytes.fromhex(
    "ffd8ffe000104a46494600010100000100010000ffdb004300030202030202030303"
    "0304030304050805050404050a070706080c0a0c0c0b0a0b0b0d0e12100d0e110e"
    "0b0b1016101113141515150c0f171816141812141514ffc000110800010001030111"
    "00021101031101ffc4001f0000010501010101010100000000000000000102030405"
    "060708090a0bffc400b5100002010303020403050504040000017d01020300041105"
    "12213141510613617122718191a1082342b1c11552d1f02433627282090a16171819"
    "1a25262728292a3435363738393a434445464748494a535455565758595a63646566"
    "6768696a737475767778797a838485868788898a92939495969798999aa2a3a4a5a6"
    "a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4c5c6c7c8c9cad2d3d4d5d6d7d8d9dae1e2e3"
    "e4e5e6e7e8e9eaf1f2f3f4f5f6f7f8f9faffda000c03010002110311003f00fbf"
    "d4a2803ffd9")


def _proj_with_frames(tmp_path, duration=850.2, n_frames=160, subtitle=""):
    root = tmp_path / "proj"
    d = root / "输入" / "参考视频" / "关键帧"
    d.mkdir(parents=True)
    rels = []
    for i in range(1, n_frames + 1):
        (d / f"f_{i:04d}.jpg").write_bytes(_JPEG)
        rels.append(f"输入/参考视频/关键帧/f_{i:04d}.jpg")
    (root / "输入" / "参考视频" / "解析.json").write_text(json.dumps(
        {"file": "输入/参考视频/ref.mp4", "duration": duration,
         "frames": rels, "transcript": ""}, ensure_ascii=False),
        encoding="utf-8")
    if subtitle:
        (root / "输入" / "参考视频" / "字幕.txt").write_text(
            subtitle, encoding="utf-8")
    return root


def test_plan_all_frames_14min(tmp_path):
    plan = pd_script.reference_frame_plan(_proj_with_frames(tmp_path))
    assert plan["count"] == 160                     # 全发不采样
    assert plan["frames_total"] == 160
    assert plan["over_limit"] is False
    ts = [f["timestamp"] for f in plan["frames"]]
    assert ts == sorted(ts) and ts[0] == 0 and abs(ts[-1] - 850.2) < 1
    assert plan["est_image_tokens"] == 160 * pd_script.FRAME_EST_TOKENS_EACH
    assert plan["has_transcript"] is False


def test_plan_over_limit_and_no_frames(tmp_path):
    plan = pd_script.reference_frame_plan(
        _proj_with_frames(tmp_path / "a", duration=7200, n_frames=301))
    assert plan["over_limit"] is True and plan["count"] == 301
    try:
        pd_script.reference_frame_content(tmp_path / "a" / "proj")
        assert False, "超限应明确拦截，不静默丢帧"
    except ValueError as e:
        assert "超过全发上限" in str(e)
    empty = tmp_path / "b"
    empty.mkdir()
    assert pd_script.reference_frame_plan(empty)["count"] == 0
    parts, plan2 = pd_script.reference_frame_content(empty)
    assert parts == [] and plan2["count"] == 0


def test_content_all_frames_low_detail_no_transcript(tmp_path):
    root = _proj_with_frames(tmp_path, duration=100, n_frames=10)
    parts, plan = pd_script.reference_frame_content(root)
    assert plan["count"] == 10
    images = [p for p in parts if p["type"] == "image_url"]
    assert len(images) == 10
    assert all(p["image_url"]["detail"] == "low" for p in images)
    assert all(p["image_url"]["url"].startswith("data:image/jpeg;base64,")
               for p in images)
    texts = [p["text"] for p in parts if p["type"] == "text"]
    assert any("[00:00 约" in t for t in texts)
    assert any("不得声称是原视频原台词" in t for t in texts)   # 无台词明示
    assert any("不合并场次" in t for t in texts)               # 还原规则


def test_content_with_transcript_and_subtitle(tmp_path):
    root = _proj_with_frames(tmp_path, duration=60, n_frames=6,
                             subtitle="主角：我回来了。")
    parts, plan = pd_script.reference_frame_content(root)
    assert plan["has_transcript"] is True
    assert plan["transcript_chars"] > 0
    texts = [p.get("text", "") for p in parts]
    assert any("原句保留" in t for t in texts)
    assert any("我回来了" in t for t in texts)                  # 台词全文同发


def test_content_shorter_target_notes_compression(tmp_path):
    root = _proj_with_frames(tmp_path, duration=850, n_frames=6,
                             subtitle="台词一句。")
    parts, _ = pd_script.reference_frame_content(root, target_seconds=600)
    assert any("用户主动选择压缩" in p.get("text", "") for p in parts)


def _client(monkeypatch):
    chans = [
        {"provider": "ark", "label": "DeepSeek（火山方舟）", "model": "m1",
         "base_url": "x", "api_key": "k", "extra_body": None,
         "supports_vision": True},
        {"provider": "legacy", "label": "硅基", "model": "m2",
         "base_url": "x", "api_key": "k", "extra_body": None},
    ]
    c = LLMClient(channels=chans)
    monkeypatch.setattr(llm_mod.time, "sleep", lambda *_: None)
    return c


_IMG_MSGS = [{"role": "user", "content": [
    {"type": "text", "text": "看图写剧本"},
    {"type": "image_url",
     "image_url": {"url": "data:image/jpeg;base64,AA", "detail": "low"}}]}]


def test_fallback_strips_images_and_flags(monkeypatch):
    c = _client(monkeypatch)
    seen = {}

    def fake_call(idx, messages, tools):
        seen[idx] = messages
        if idx == 0:
            err = Exception("boom")
            err.status_code = 500
            raise err
        return Reply(text="ok", usage={"prompt": 1, "completion": 1})

    monkeypatch.setattr(c, "_call", fake_call)
    assert c.chat(_IMG_MSGS, []).text == "ok"
    # 主通道收到图片，兜底收到剥图+明示降级
    assert any(p["type"] == "image_url"
               for p in seen[0][0]["content"])
    assert not any(p["type"] == "image_url"
                   for p in seen[1][0]["content"])
    assert any("降级纯文本" in p.get("text", "")
               for p in seen[1][0]["content"])
    assert c.used_degraded_vision is True


def test_primary_image_rejected_raises(monkeypatch):
    c = _client(monkeypatch)

    def fake_call(idx, messages, tools):
        err = Exception("image input not supported")
        err.status_code = 400
        raise err

    monkeypatch.setattr(c, "_call", fake_call)
    try:
        c.chat(_IMG_MSGS, [])
        assert False, "拒图应明确报错，不静默降级"
    except RuntimeError as e:
        assert "拒绝关键帧图片" in str(e)


def test_confirm_dialog_mentions_frames():
    js = adapter_source()
    assert "将发送全部关键帧" in js
    assert "无可用关键帧，本次纯文本生成" in js
    assert "查看/编辑转写台词" in js
    assert "一键安装本地转写模型" in js
    assert "frame_plan" in js
